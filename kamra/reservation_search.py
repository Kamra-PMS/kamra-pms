"""Generic, deterministic reservation and guest search & reference resolution.

Supports lookup by:
- Reservation ID (``RES-...``) - exact fast path with property access check
- Guest name / booker name (accent-insensitive, multi-token, alphabetic-only typo tolerance)
- Government ID: CPF, CNPJ, DNI, passport, visa number (``id_number``, ``visa_number``) - punctuation-insensitive, exact full match ONLY (no substring or fuzzy matching)
- Phone (``phone``, ``booked_by_phone``) and email - only when the caller holds Guest: View Contact (``can_view_contact``)
- OTA booking reference (``ota_ref``), room number / room docname

Sensitive document numbers (``guest_id_number``, ``guest_visa_number``) are
stripped from returned rows and error messages so roles without document
access and AI providers never receive full IDs.
"""

from __future__ import annotations

import datetime as dt
import difflib
import re
import unicodedata
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.utils import getdate, nowdate

# SQL expression stripping common punctuation from IDs and phone numbers so
# "123.456.789-00" and "12345678900" (or "+55 (86) 98195-9483" and "5586981959483")
# match symmetrically without mutating stored data.
_SQL_STRIP_EXPR = (
	"LOWER(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE("
	"COALESCE({col}, ''), '.', ''), '-', ''), '/', ''), ' ', ''), '+', ''), '(', ''), ')', ''))"
)

_MIN_ID_LEN = 4
_MIN_FUZZY_TOKEN_LEN = 4
_FUZZY_RATIO_THRESHOLD = 0.78
_FALLBACK_LIMIT = 400
_SENSITIVE_DOC_KEYS = ("guest_id_number", "guest_visa_number")
_CONTACT_KEYS = ("guest_phone", "guest_email", "booked_by_phone")


def _can_view_contact() -> bool:
	try:
		from kamra.guest_contact import can_view_contact
		return bool(can_view_contact())
	except Exception:
		return False


def strip_accents(text: str | None) -> str:
	"""Fold Unicode accents, lowercase, and collapse whitespace."""
	if not text:
		return ""
	decomposed = unicodedata.normalize("NFKD", str(text))
	without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
	return " ".join(without_marks.lower().split())


def normalize_identifier(text: str | None) -> str:
	"""Strip punctuation and accents leaving lowercase alphanumeric characters only."""
	return re.sub(r"[^a-z0-9]", "", strip_accents(text))


def sql_normalized_expr(col: str) -> str:
	"""Return a safe SQL expression matching ``normalize_identifier`` on punctuation."""
	# col is always a hard-coded internal SQL column reference, never user input.
	return _SQL_STRIP_EXPR.format(col=col)


def _date_ordinal(value) -> int:
	if not value:
		return 0
	try:
		return getdate(value).toordinal()
	except Exception:
		try:
			return dt.date.fromisoformat(str(value)[:10]).toordinal()
		except Exception:
			return 0


def _alpha_words(text: str | None) -> list[str]:
	cleaned = strip_accents(text)
	return [w for w in re.split(r"[^a-z]+", cleaned) if w]


def _has_digit(text: str) -> bool:
	return any(ch.isdigit() for ch in text)


def _strip_sensitive_fields(row: dict, *, include_contact: bool) -> dict:
	"""Remove document numbers always, and contact fields when caller lacks view_contact."""
	out = dict(row)
	for key in _SENSITIVE_DOC_KEYS:
		out.pop(key, None)
	if not include_contact:
		for key in _CONTACT_KEYS:
			out.pop(key, None)
	return out


def score_reservation_match(query: str, row: dict, *, include_contact: bool = True) -> int:
	"""Return deterministic relevance score (0 = no match, 100 = exact ref/ID)."""
	q_raw = str(query or "").strip()
	if not q_raw:
		return 0
	q_low = q_raw.lower()
	q_clean = strip_accents(q_raw)
	q_norm = normalize_identifier(q_raw)

	res_name = str(row.get("name") or "")
	guest_id = str(row.get("guest") or "")
	guest_name = str(row.get("guest_name") or "")
	booked_by_name = str(row.get("booked_by_name") or "")
	room = str(row.get("room") or "")
	room_number = str(row.get("room_number") or "")
	ota_ref = str(row.get("ota_ref") or "")
	guest_email = str(row.get("guest_email") or "") if include_contact else ""
	guest_phone = str(row.get("guest_phone") or "") if include_contact else ""
	booked_by_phone = str(row.get("booked_by_phone") or "") if include_contact else ""
	id_number = str(row.get("guest_id_number") or "")
	visa_number = str(row.get("guest_visa_number") or "")

	# 100: exact match on unique/direct identifiers, room, or full document number
	direct_fields = [res_name, ota_ref, room, room_number, guest_id]
	if include_contact:
		direct_fields.append(guest_email)
	for field in direct_fields:
		if field and field.strip().lower() == q_low:
			return 100
	if len(q_norm) >= _MIN_ID_LEN:
		exact_norm_fields = [id_number, visa_number, ota_ref, res_name]
		if include_contact:
			exact_norm_fields.extend((guest_phone, booked_by_phone))
		for field in exact_norm_fields:
			f_norm = normalize_identifier(field)
			if f_norm and f_norm == q_norm:
				return 100

	# 90: substring match on OTA ref, RES code, guest ID, and (when permitted) phone.
	# Document numbers (id_number, visa_number) NEVER match partially or fuzzily.
	if len(q_norm) >= _MIN_ID_LEN and _has_digit(q_norm):
		sub_fields = [ota_ref, res_name, guest_id]
		if include_contact:
			sub_fields.extend((guest_phone, booked_by_phone))
		for field in sub_fields:
			f_norm = normalize_identifier(field)
			if f_norm and q_norm in f_norm:
				return 90

	# 85: exact accent-folded name match
	if q_clean and (strip_accents(guest_name) == q_clean or strip_accents(booked_by_name) == q_clean):
		return 85

	# 80: every whitespace token appears as substring across searchable text fields
	if len(q_clean) >= 2:
		hay_fields = [guest_name, booked_by_name, room_number, res_name, ota_ref, guest_id]
		if include_contact:
			hay_fields.append(guest_email)
		haystack = " ".join(strip_accents(f) for f in hay_fields if f)
		tokens = q_clean.split()
		if tokens and all(tok in haystack for tok in tokens):
			return 80

	# 70: alphabetic-only typo tolerance on guest/booker name tokens (never on digits/IDs)
	tokens = q_clean.split()
	if tokens and all(tok.isalpha() and len(tok) >= _MIN_FUZZY_TOKEN_LEN for tok in tokens):
		name_words = _alpha_words(guest_name) + _alpha_words(booked_by_name)
		if name_words:
			all_match = True
			for tok in tokens:
				best = max(
					(difflib.SequenceMatcher(None, tok, w).ratio() for w in name_words),
					default=0.0,
				)
				if best < _FUZZY_RATIO_THRESHOLD:
					all_match = False
					break
			if all_match:
				return 70

	return 0


def score_guest_match(query: str, row: dict, *, include_contact: bool = True) -> int:
	"""Return deterministic relevance score for a Guest profile row (0 = no match)."""
	q_raw = str(query or "").strip()
	if not q_raw:
		return 0
	q_low = q_raw.lower()
	q_clean = strip_accents(q_raw)
	q_norm = normalize_identifier(q_raw)

	g_name = str(row.get("name") or "")
	full_name = str(row.get("full_name") or "")
	phone = str(row.get("phone") or "") if include_contact else ""
	email = str(row.get("email") or "") if include_contact else ""
	id_number = str(row.get("id_number") or "")
	visa_number = str(row.get("visa_number") or "")

	direct_fields = [g_name]
	if include_contact:
		direct_fields.append(email)
	for field in direct_fields:
		if field and field.strip().lower() == q_low:
			return 100
	if len(q_norm) >= _MIN_ID_LEN:
		exact_norm_fields = [id_number, visa_number, g_name]
		if include_contact:
			exact_norm_fields.append(phone)
		for field in exact_norm_fields:
			f_norm = normalize_identifier(field)
			if f_norm and f_norm == q_norm:
				return 100
	# Document numbers match strictly as exact full values; never substring.
	if len(q_norm) >= _MIN_ID_LEN and _has_digit(q_norm):
		sub_fields = [g_name]
		if include_contact:
			sub_fields.append(phone)
		for field in sub_fields:
			f_norm = normalize_identifier(field)
			if f_norm and q_norm in f_norm:
				return 90
	if q_clean and strip_accents(full_name) == q_clean:
		return 85
	if len(q_clean) >= 2:
		hay_fields = [full_name, g_name]
		if include_contact:
			hay_fields.append(email)
		haystack = " ".join(strip_accents(f) for f in hay_fields if f)
		tokens = q_clean.split()
		if tokens and all(tok in haystack for tok in tokens):
			return 80
	tokens = q_clean.split()
	if tokens and all(tok.isalpha() and len(tok) >= _MIN_FUZZY_TOKEN_LEN for tok in tokens):
		words = _alpha_words(full_name)
		if words and all(
			max((difflib.SequenceMatcher(None, tok, w).ratio() for w in words), default=0.0) >= _FUZZY_RATIO_THRESHOLD
			for tok in tokens
		):
			return 70
	return 0


_RES_SELECT = """
	SELECT
		r.name, r.guest, r.guest_name, r.room, rm.room_number, r.room_type,
		r.status, r.check_in_date, r.check_out_date, r.nights, r.adults, r.children,
		r.amount_after_tax, r.advance_paid, r.ota_ref, r.booked_by_name, r.booked_by_phone,
		g.phone AS guest_phone, g.email AS guest_email,
		g.id_type AS guest_id_type, g.id_number AS guest_id_number,
		g.visa_number AS guest_visa_number
	FROM `tabReservation` r
	LEFT JOIN `tabGuest` g ON g.name = r.guest
	LEFT JOIN `tabRoom` rm ON rm.name = r.room
"""


def _status_clause(status: str | None, statuses: tuple[str, ...] | list[str] | None, params: dict) -> str:
	if status:
		params["status"] = status
		return " AND r.status = %(status)s"
	if statuses:
		params["statuses"] = tuple(statuses)
		return " AND r.status IN %(statuses)s"
	return ""


def _search_reservations_scored(
	property: str,
	query: str | None = None,
	status: str | None = None,
	limit: int = 20,
	*,
	statuses: tuple[str, ...] | list[str] | None = None,
) -> list[tuple[int, dict]]:
	"""Internal search returning ``(score, sanitized_row)`` pairs so callers
	retain exact-ID match scores without exposing raw document numbers."""
	lim = max(1, int(limit or 20))
	allow_contact = _can_view_contact()
	params: dict = {"property": property, "limit": lim}
	status_sql = _status_clause(status, statuses, params)

	q_raw = str(query or "").strip()
	if not q_raw:
		rows = frappe.db.sql(  # nosemgrep: frappe-sql-format-injection -- values are parameterized; status_sql is a constant clause
			f"{_RES_SELECT} WHERE r.property = %(property)s{status_sql} "
			"ORDER BY r.check_in_date DESC LIMIT %(limit)s",
			params,
			as_dict=True,
		)
		return [(0, _strip_sensitive_fields(r, include_contact=allow_contact)) for r in rows]

	# Stage 1: SQL fast path across direct reservation, room, exact document ID,
	# and (when permitted) contact fields.
	s1_params = dict(params)
	s1_params["q"] = f"%{q_raw}%"
	or_clauses = [
		"r.name LIKE %(q)s",
		"r.guest_name LIKE %(q)s",
		"r.room LIKE %(q)s",
		"rm.room_number LIKE %(q)s",
		"r.ota_ref LIKE %(q)s",
		"r.booked_by_name LIKE %(q)s",
		"g.full_name LIKE %(q)s",
	]
	if allow_contact:
		or_clauses.extend((
			"r.booked_by_phone LIKE %(q)s",
			"g.phone LIKE %(q)s",
			"g.email LIKE %(q)s",
		))
	norm_q = normalize_identifier(q_raw)
	if len(norm_q) >= _MIN_ID_LEN:
		# Document numbers match ONLY on full exact normalized equality.
		s1_params["norm_q_exact"] = norm_q
		or_clauses.append(f"{sql_normalized_expr('g.id_number')} = %(norm_q_exact)s")
		or_clauses.append(f"{sql_normalized_expr('g.visa_number')} = %(norm_q_exact)s")
		s1_params["norm_q"] = f"%{norm_q}%"
		or_clauses.append(f"{sql_normalized_expr('r.ota_ref')} LIKE %(norm_q)s")
		if allow_contact:
			or_clauses.append(f"{sql_normalized_expr('g.phone')} LIKE %(norm_q)s")
			or_clauses.append(f"{sql_normalized_expr('r.booked_by_phone')} LIKE %(norm_q)s")

	where_or = " OR ".join(or_clauses)
	stage1 = frappe.db.sql(  # nosemgrep: frappe-sql-format-injection -- values are parameterized; interpolated clauses are internal constants
		f"{_RES_SELECT} WHERE r.property = %(property)s{status_sql} AND ({where_or}) "
		"ORDER BY r.check_in_date DESC LIMIT %(limit)s",
		s1_params,
		as_dict=True,
	)

	merged: dict[str, dict] = {row["name"]: row for row in stage1}

	# Stage 2: accent-insensitive, multi-token, and alphabetic-only typo fallback.
	if len(merged) < lim:
		fb_params: dict = {"property": property, "fb_limit": _FALLBACK_LIMIT}
		fb_status_sql = _status_clause(status, statuses, fb_params)
		if status or statuses:
			date_scope = ""
		else:
			date_scope = (
				" AND (r.status IN ('Confirmed', 'Checked In', 'Waitlist') "
				"OR r.check_in_date >= DATE_SUB(CURDATE(), INTERVAL 90 DAY))"
			)
		fallback_rows = frappe.db.sql(  # nosemgrep: frappe-sql-format-injection -- values are parameterized; interpolated clauses are internal constants
			f"{_RES_SELECT} WHERE r.property = %(property)s{fb_status_sql}{date_scope} "
			"ORDER BY r.check_in_date DESC LIMIT %(fb_limit)s",
			fb_params,
			as_dict=True,
		)
		for row in fallback_rows:
			merged.setdefault(row["name"], row)

	scored: list[tuple[int, int, dict]] = []
	for row in merged.values():
		sc = score_reservation_match(q_raw, row, include_contact=allow_contact)
		if sc > 0:
			scored.append((
				sc,
				_date_ordinal(row.get("check_in_date")),
				_strip_sensitive_fields(row, include_contact=allow_contact),
			))

	scored.sort(key=lambda item: (-item[0], -item[1]))
	return [(item[0], item[2]) for item in scored[:lim]]


def search_reservations(
	property: str,
	query: str | None = None,
	status: str | None = None,
	limit: int = 20,
	*,
	statuses: tuple[str, ...] | list[str] | None = None,
) -> list[dict]:
	"""Search reservations in ``property`` by ID, name (accent/typo-tolerant),
	exact full CPF/government ID or visa number, OTA ref, room number, and
	(when permitted) phone or email. Raw document numbers are never returned."""
	return [
		row for _score, row in _search_reservations_scored(
			property, query=query, status=status, limit=limit, statuses=statuses
		)
	]


def _resolve_property_context(property: str | None = None) -> str | None:
	"""Resolve active property from explicit arg, X-Kamra-Property header,
	user's single permitted property, or the site's only Property."""
	if property and str(property).strip():
		return str(property).strip()
	try:
		if getattr(frappe.local, "request", None):
			header = unquote((frappe.get_request_header("X-Kamra-Property") or "").strip()).strip()
			if header:
				return header
	except Exception:
		pass
	try:
		from kamra.authz import restricted_properties
		allowed = restricted_properties(frappe.session.user)
		if allowed and len(allowed) == 1:
			return next(iter(allowed))
	except Exception:
		pass
	try:
		props = frappe.get_all("Property", fields=["name"], limit=2)
		if len(props) == 1:
			return props[0]["name"]
	except Exception:
		pass
	return None


def _format_candidate_line(c: dict) -> str:
	room = c.get("room_number") or (str(c.get("room") or "").split("-")[-1] if c.get("room") else "unassigned")
	return (
		f"{c.get('name')} - {c.get('guest_name') or 'Guest'} "
		f"(Room {room}, {c.get('check_in_date')} -> {c.get('check_out_date')}, "
		f"{c.get('status')})"
	)


def resolve_reservation_ref(
	ref: str,
	property: str | None = None,
	*,
	preferred_statuses: tuple[str, ...] = (),
	prefer_today: bool = False,
) -> str:
	"""Resolve a reservation reference (exact ``RES-...`` ID, guest name,
	exact full CPF/ID, OTA ref, room number, or permitted contact) to a single
	Reservation docname.

	Raises ``DoesNotExistError`` when no match exists, ``PermissionError`` when
	the caller lacks access to the booking's property, or ``ValidationError``
	when matches exist in another status, a stronger match exists outside the
	preferred status, or multiple candidates match ambiguously.
	"""
	raw = str(ref or "").strip()
	if not raw:
		frappe.throw(_("Reservation reference is required."), frappe.DoesNotExistError)

	from kamra.authz import assert_property_access, assert_record_access

	# Fast path: exact Reservation docname (checked against caller's property access).
	if frappe.db.exists("Reservation", raw):
		assert_record_access("Reservation", raw)
		if property and str(property).strip():
			res_prop = frappe.db.get_value("Reservation", raw, "property")
			if res_prop and res_prop != str(property).strip():
				frappe.throw(
					_("Reservation {0} does not belong to {1}.").format(raw, str(property).strip()),
					frappe.PermissionError,
				)
		return raw

	prop = _resolve_property_context(property)
	if not prop:
		frappe.throw(_("Reservation {0} not found.").format(raw), frappe.DoesNotExistError)

	assert_property_access(prop)

	if preferred_statuses:
		scored = _search_reservations_scored(prop, query=raw, statuses=preferred_statuses, limit=20)
		if not scored:
			other = _search_reservations_scored(prop, query=raw, limit=6)
			if not other:
				frappe.throw(
					_("No reservation found matching '{0}' in {1}.").format(raw, prop),
					frappe.DoesNotExistError,
				)
			summary = "; ".join(_format_candidate_line(c) for _sc, c in other[:5])
			wanted = ", ".join(preferred_statuses)
			frappe.throw(
				_("Found reservation(s) matching '{0}', but none with status ({1}): {2}").format(
					raw, wanted, summary
				)
			)
		# Guard against choosing a weak fuzzy match in the preferred status
		# (e.g. Mario Silva in house) when a stronger match exists in another
		# status (e.g. Maria Silva Confirmed).
		if scored[0][0] < 80:
			all_scored = _search_reservations_scored(prop, query=raw, limit=20)
			stronger = [(sc, c) for sc, c in all_scored if sc >= 80]
			if stronger:
				summary = "; ".join(_format_candidate_line(c) for _sc, c in stronger[:5])
				wanted = ", ".join(preferred_statuses)
				frappe.throw(
					_("Found closer reservation match(es) for '{0}' outside status ({1}): {2}").format(
						raw, wanted, summary
					)
				)
	else:
		scored = _search_reservations_scored(prop, query=raw, limit=20)
		if not scored:
			frappe.throw(
				_("No reservation found matching '{0}' in {1}.").format(raw, prop),
				frappe.DoesNotExistError,
			)

	if len(scored) > 1 and prefer_today:
		try:
			from kamra.business_date import get_business_date
			biz_date = str(get_business_date(prop))
		except Exception:
			biz_date = str(nowdate())
		today_hits = [(sc, c) for sc, c in scored if str(c.get("check_in_date")) == biz_date]
		if len(today_hits) == 1:
			chosen = today_hits[0][1]["name"]
			assert_record_access("Reservation", chosen)
			return chosen
		if len(today_hits) > 1:
			scored = today_hits

	if len(scored) > 1:
		top_score = scored[0][0]
		second_score = scored[1][0]
		if top_score >= 85 and second_score < 80:
			chosen = scored[0][1]["name"]
			assert_record_access("Reservation", chosen)
			return chosen
		summary = "; ".join(_format_candidate_line(c) for _sc, c in scored[:6])
		frappe.throw(
			_("Multiple reservations match '{0}'. Please specify the reservation ID or room number: {1}").format(
				raw, summary
			)
		)

	chosen = scored[0][1]["name"]
	assert_record_access("Reservation", chosen)
	return chosen
