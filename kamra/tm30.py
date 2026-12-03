"""Property-scoped TM30 review and manual workbook export. No filing.

Reads existing stays without copying personal data to a new register. Only
access counts and opaque source references are written to the activity audit.
"""

from zoneinfo import ZoneInfo

import frappe
from frappe.utils import now_datetime

from kamra import tm30_policy as policy
from kamra.authz import require_perm


def _deny(code, permission=False):
	frappe.throw(code, frappe.PermissionError if permission else frappe.ValidationError)


def _scope(property, sensitive=False):
	# Set even on validation failures. This service never uses the offline cache.
	if getattr(frappe.local, "response_headers", None) is None:
		frappe.local.response_headers = {}
	frappe.local.response_headers.update({"Cache-Control": "no-store, private", "Pragma": "no-cache"})
	if not frappe.session.user or frappe.session.user == "Guest":
		_deny("tm30_access_denied", True)
	from frappe.core.doctype.user_permission.user_permission import get_user_permissions

	allowed = {p.get("doc") for p in get_user_permissions(frappe.session.user).get("Property", [])}
	# Explicit scope is required even if legacy strict_property_scope is off.
	# No implicit site-admin bypass and no role or User Permission changes.
	if not isinstance(property, str) or not property or property not in allowed:
		_deny("tm30_property_denied", True)
	if not frappe.has_permission("Reservation", "view_stays", ignore_share_permissions=True):
		_deny("tm30_access_denied", True)
	if sensitive and not frappe.has_permission("Guest", "verify_id", ignore_share_permissions=True):
		_deny("tm30_sensitive_denied", True)
	prop = frappe.get_doc("Property", property)
	if prop.country != "Thailand":
		_deny("tm30_thailand_only")
	return prop


def _range(start_date, end_date):
	try:
		return policy.dates(start_date, end_date)
	except (ValueError, TypeError):
		_deny("tm30_invalid_range")


def _zone():
	zone = frappe.db.get_single_value("System Settings", "time_zone") or "UTC"
	try:
		ZoneInfo(zone)
	except (ValueError, KeyError, TypeError):
		_deny("tm30_timezone_invalid")
	return zone


def _audit(action, property, count=0, reference=None):
	from kamra.savings import log_action

	recorded = log_action(
		action,
		"Property",
		property,
		property,
		rationale=f"TM30 review; count={int(count)}" + (f"; source={reference}" if reference else ""),
	)
	if not recorded:
		_deny("tm30_audit_unavailable")


def _countries():
	# This master supports conservative review classification only. It is NOT
	# an Immigration codebook and cannot open the government export gate.
	return {
		str(v).strip().casefold()
		for c in frappe.get_all("Country", fields=["name", "code"])
		for v in (c.name, c.code)
		if v and str(v).strip().casefold() not in policy.THAI
	}


def _rows(
	prop, res, start, end, countries, zone, now, full=False, excluded=None, official=False, confirmations=None
):
	if res.property != prop.name:
		_deny("tm30_property_denied", True)
	if res.status not in ("Checked In", "Checked Out"):
		return []
	try:
		checked_in = policy.instant(res.actual_check_in, zone)
	except (ValueError, TypeError):
		return []
	if checked_in > now:
		return []
	discarded = bool(res.get("id_document_discarded")) or (
		res.status == "Checked Out" and prop.get("id_retention") == "Verify & Discard"
	)
	sources = []
	if res.guest:
		# Only the registered staying guest; never booked_by_* or booking pax.
		guest = {} if discarded else frappe.get_doc("Guest", res.guest)
		sources.append(("primary", guest, checked_in))
	for person in res.get("occupants") or []:
		if (
			person.get("parent") != res.name
			or person.get("parenttype") != "Reservation"
			or person.get("parentfield") != "occupants"
		):
			_deny("tm30_source_invalid")
		try:
			arrival = policy.instant(person.get("arrived_at"), zone)
			if arrival < checked_in or (
				person.get("left_at") and policy.instant(person.left_at, zone) < arrival
			):
				continue
		except (ValueError, TypeError):
			continue  # no date/arrival invented from the booking or another person
		sources.append((person.name, person, arrival))
	rows = []
	for key, person, arrival in sources:
		if arrival > now or not start <= arrival.date() <= end:
			continue
		reason = policy.exclusion_reason(person, countries, discarded=discarded)
		if reason:
			if excluded is not None:
				excluded[reason] += 1
			continue
		item = policy.row(
			prop.name,
			res.name,
			key,
			person,
			arrival,
			res.get("room") or "",
			countries,
			discarded=discarded,
			full=full,
		)
		if item:
			if official:
				from kamra.tm30_official import candidate, confirm_person, source_revision

				departure = person.get("left_at") or res.get("actual_check_out")
				departure = policy.instant(departure, zone).date() if departure else None
				revision = source_revision(item["key"], res.get("modified"), person.get("modified"))
				confirmation = (confirmations or {}).get(item["key"])
				try:
					prepared = confirm_person(person, confirmation, revision)
				except ValueError:
					_deny("tm30_confirmation_invalid")
				values, errors = candidate(prepared, countries, departure)
				item = {
					"values": values,
					"errors": errors,
					"key": item["key"],
					"confirmation": {
						"key": item["key"],
						"revision": revision,
						"reservation": res.name,
						"room": res.get("room") or "",
						"name": item["name"],
						"passport": policy.mask(item["passport"]),
						"needs_name": not policy.clean(person.get("first_name")),
						"needs_gender": person.get("gender") not in ("Male", "Female", "M", "F"),
					},
				}
			rows.append(item)
	return rows


@frappe.whitelist(methods=["POST"])
@require_perm("Guest", "handle_guests")
def get_review(property: str, start_date: str, end_date: str):
	"""Masked review candidates, not a filing list or proof of notification.

	Requires Guest.handle_guests, Reservation.view_stays and an explicit
	Property User Permission. Bangkok calendar dates; at most 31 days.
	"""
	prop = _scope(property)
	start, end = _range(start_date, end_date)
	zone = _zone()
	first, last = policy.boundaries(start, end, zone)
	names = frappe.db.sql(
		"""SELECT DISTINCT r.name FROM `tabReservation` r
        LEFT JOIN `tabStay Occupant` o ON o.parent=r.name
          AND o.parenttype='Reservation' AND o.parentfield='occupants'
        WHERE r.property=%s AND r.status IN ('Checked In', 'Checked Out')
          AND r.actual_check_in IS NOT NULL
          AND ((r.actual_check_in >= %s AND r.actual_check_in < %s)
            OR (o.arrived_at >= %s AND o.arrived_at < %s))
        ORDER BY r.name LIMIT 501""",
		(property, first, last, first, last),
		as_dict=True,
	)
	if len(names) > 500:
		_deny("tm30_range_too_large")
	countries, now = _countries(), policy.instant(now_datetime(), zone)
	rows = []
	excluded = policy.exclusion_counts()
	for entry in names:
		rows.extend(
			_rows(
				prop,
				frappe.get_doc("Reservation", entry.name),
				start,
				end,
				countries,
				zone,
				now,
				excluded=excluded,
			)
		)
		if len(rows) + sum(excluded.values()) > 1000:
			_deny("tm30_range_too_large")
	_audit("tm30_review_read", property, len(rows))
	return {
		"property": property,
		"start_date": start_date,
		"end_date": end_date,
		"timezone": "Asia/Bangkok",
		"rows": rows,
		"excluded_counts": excluded,
		"export_gate": policy.export_gate(),
		"can_view_sensitive": bool(
			frappe.has_permission("Guest", "verify_id", ignore_share_permissions=True)
		),
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Guest", "handle_guests")
def get_person(property: str, reservation: str, key: str, start_date: str, end_date: str):
	"""One current source for sensitive review; Guest.verify_id is also required.

	No arbitrary guest ID lookup. Revalidates the stay, property, person,
	arrival, date window and retention before returning minimal details.
	"""
	prop = _scope(property, sensitive=True)
	start, end = _range(start_date, end_date)
	# Check ownership before loading the record or its guest/child rows.
	if (
		not isinstance(reservation, str)
		or frappe.db.get_value("Reservation", reservation, "property") != property
	):
		_deny("tm30_source_unavailable", True)
	zone = _zone()
	rows = _rows(
		prop,
		frappe.get_doc("Reservation", reservation),
		start,
		end,
		_countries(),
		zone,
		policy.instant(now_datetime(), zone),
		full=True,
	)
	found = next((r for r in rows if r["key"] == key), None)
	if not found:
		_deny("tm30_source_unavailable")
	_audit("tm30_sensitive_read", property, 1, found["key"])
	return found


def _official_data(property, start_date, end_date, confirmations=None):
	prop = _scope(property, sensitive=True)
	from kamra.tm30_official import parse_confirmations

	try:
		confirmations = parse_confirmations(confirmations)
	except (ValueError, TypeError):
		_deny("tm30_confirmation_invalid")
	start, end = _range(start_date, end_date)
	if start != end:
		_deny("tm30_official_one_arrival_day")
	zone = _zone()
	first, last = policy.boundaries(start, end, zone)
	names = frappe.db.sql(
		"""SELECT DISTINCT r.name FROM `tabReservation` r
        LEFT JOIN `tabStay Occupant` o ON o.parent=r.name
          AND o.parenttype='Reservation' AND o.parentfield='occupants'
        WHERE r.property=%s AND r.status IN ('Checked In', 'Checked Out')
          AND r.actual_check_in IS NOT NULL
          AND ((r.actual_check_in >= %s AND r.actual_check_in < %s)
            OR (o.arrived_at >= %s AND o.arrived_at < %s))
        ORDER BY r.name LIMIT 501""",
		(property, first, last, first, last),
		as_dict=True,
	)
	if len(names) > 500:
		_deny("tm30_range_too_large")
	countries, now = _countries(), policy.instant(now_datetime(), zone)
	rows, excluded, incomplete = [], policy.exclusion_counts(), {}
	people_count = 0
	requests, matched = [], set()
	for entry in names:
		items = _rows(
			prop,
			frappe.get_doc("Reservation", entry.name),
			start,
			end,
			countries,
			zone,
			now,
			full=True,
			excluded=excluded,
			official=True,
			confirmations=confirmations,
		)
		people_count += len(items)
		for item in items:
			matched.add(item["key"])
			if item["errors"]:
				if item["confirmation"]["needs_name"] or item["confirmation"]["needs_gender"]:
					requests.append(item["confirmation"])
				for reason in item["errors"]:
					incomplete[reason] = incomplete.get(reason, 0) + 1
			else:
				rows.append(item["values"])
		if people_count + sum(excluded.values()) > 1000:
			_deny("tm30_range_too_large")
	if set(confirmations) - matched:
		_deny("tm30_confirmation_invalid")
	return rows, excluded, incomplete, requests


@frappe.whitelist(methods=["POST"])
@require_perm("Guest", "handle_guests")
def official_preflight(property: str, start_date: str, end_date: str, confirmations=None):
	"""Aggregate readiness for one Bangkok arrival day; requires identity permission."""
	rows, excluded, incomplete, requests = _official_data(property, start_date, end_date, confirmations)
	_audit("tm30_official_preflight", property, len(rows))
	return {
		"ready_count": len(rows),
		"confirmation_requests": requests,
		"excluded_counts": excluded,
		"incomplete_counts": incomplete,
		"allowed": bool(rows) and not incomplete,
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Guest", "handle_guests")
def export_official(property: str, start_date: str = "", end_date: str = "", confirmations=None):
	"""Generate verified-template BIFF8 XLS for manual staff upload, never submission.

	Requires explicit property and identity permissions. Revalidates one arrival
	day and blocks incomplete eligible guests before auditing and returning bytes.
	"""
	from kamra.tm30_official import parse_confirmations, workbook

	rows, _excluded, incomplete, _requests = _official_data(property, start_date, end_date, confirmations)
	if incomplete or not rows:
		_audit("tm30_official_blocked", property, len(rows))
		_deny("tm30_official_incomplete")
	if confirmations:
		_audit("tm30_official_confirmed", property, len(parse_confirmations(confirmations)))
	_audit("tm30_official_export", property, len(rows))
	content = workbook(rows)
	frappe.response["filename"] = f"tm30-upload-{_safe_filename_part(property)}-{start_date}.xls"
	frappe.response["filecontent"] = content
	frappe.response["type"] = "binary"
	frappe.response["content_type"] = "application/vnd.ms-excel"


_FORMULA_PREFIX = ("=", "+", "-", "@", "\t", "\r", "\n", "＝", "＋", "－", "＠")  # noqa: RUF001 - deliberately guard fullwidth formula prefixes


def _safe_excel_text(value) -> str:
	text = "" if value is None else str(value)
	if text and text.lstrip().startswith(_FORMULA_PREFIX):
		return "'" + text
	return text


def _safe_filename_part(value) -> str:
	import re

	cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "").strip()).strip("._-")
	return cleaned or "property"


@frappe.whitelist(methods=["POST"])
@require_perm("Guest", "handle_guests")
def export_excel(property: str, start_date: str, end_date: str):
	from io import BytesIO

	from openpyxl import Workbook
	from openpyxl.styles import Font, PatternFill

	prop = _scope(property)
	start, end = _range(start_date, end_date)
	zone = _zone()
	first, last = policy.boundaries(start, end, zone)
	names = frappe.db.sql(
		"""SELECT DISTINCT r.name FROM `tabReservation` r
        LEFT JOIN `tabStay Occupant` o ON o.parent=r.name
          AND o.parenttype='Reservation' AND o.parentfield='occupants'
        WHERE r.property=%s AND r.status IN ('Checked In', 'Checked Out')
          AND r.actual_check_in IS NOT NULL
          AND ((r.actual_check_in >= %s AND r.actual_check_in < %s)
            OR (o.arrived_at >= %s AND o.arrived_at < %s))
        ORDER BY r.name LIMIT 501""",
		(property, first, last, first, last),
		as_dict=True,
	)
	if len(names) > 500:
		_deny("tm30_range_too_large")
	full = False
	if frappe.has_permission("Guest", "verify_id", ignore_share_permissions=True):
		full = True
	countries, now = _countries(), policy.instant(now_datetime(), zone)
	rows = []
	for entry in names:
		rows.extend(
			_rows(
				prop, frappe.get_doc("Reservation", entry.name), start, end, countries, zone, now, full=full
			)
		)
		if len(rows) > 1000:
			_deny("tm30_range_too_large")
	_audit("tm30_excel_export", property, len(rows))

	wb = Workbook()
	ws = wb.active
	ws.title = "TM30"
	headers = [
		"Room",
		"Reservation",
		"Full Name",
		"Passport Number",
		"Nationality",
		"Nationality Status",
		"Arrival (ICT)",
		"Issues",
	]
	for col, header in enumerate(headers, 1):
		cell = ws.cell(row=1, column=col, value=header)
		cell.font = Font(name="Arial", bold=True, color="FFFFFF")
		cell.fill = PatternFill("solid", fgColor="0F766E")

	for row_idx, item in enumerate(rows, 2):
		ws.cell(row=row_idx, column=1, value=_safe_excel_text(item.get("room") or ""))
		ws.cell(row=row_idx, column=2, value=_safe_excel_text(item.get("reservation") or ""))
		ws.cell(row=row_idx, column=3, value=_safe_excel_text(item.get("name") or ""))
		passport_cell = ws.cell(row=row_idx, column=4, value=_safe_excel_text(item.get("passport") or ""))
		passport_cell.number_format = "@"
		ws.cell(row=row_idx, column=5, value=_safe_excel_text(item.get("nationality") or ""))
		ws.cell(row=row_idx, column=6, value=_safe_excel_text(item.get("nationality_state") or ""))
		ws.cell(row=row_idx, column=7, value=_safe_excel_text(item.get("arrived_at") or ""))
		ws.cell(row=row_idx, column=8, value=_safe_excel_text(", ".join(item.get("issues") or [])))

	widths = (12, 22, 28, 20, 18, 18, 26, 36)
	for idx, width in enumerate(widths, 1):
		ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = width

	buf = BytesIO()
	wb.save(buf)
	safe_prop = _safe_filename_part(property)
	frappe.response["filename"] = f"tm30-{safe_prop}-{start_date}-to-{end_date}.xlsx"
	frappe.response["filecontent"] = buf.getvalue()
	frappe.response["type"] = "binary"
