"""Immutable raw apartment meter observations, scoped to actual unit occupancy.

Readings and deltas are quantities, never tariffs, charges or payments. A move
starts a new unit baseline; renewal of the same occupancy retains its baseline.
Meter replacement/reset is deliberately unsupported: a decreasing read fails.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation, localcontext

import frappe
from frappe import _
from frappe.utils import getdate, now_datetime

from kamra.apartment_schedule import _date
from kamra.authz import require_perm
from kamra.apartment_access import assert_property_access


DOCTYPE = "Apartment Meter Reading"
KINDS = ("initial", "period", "final")
PRECISION = Decimal("0.001")
MAX_READING = Decimal("999999999999.999")
_ACTION = ContextVar("kamra_apartment_meter_action", default=None)
_FIELDS = [
	"name", "lease", "property", "room", "room_block", "segment_start", "reading_date",
	"kind", "water", "electricity", "reference", "recorded_by", "recorded_at",
	"idempotency_key", "request_hash", "reading_key",
]


def _quantity(value, label):
	if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
		raise ValueError(f"{label} must be a non-negative meter reading with at most three decimals.")
	try:
		number = Decimal(str(value))
	except (InvalidOperation, ValueError):
		raise ValueError(f"{label} must be a valid meter reading.") from None
	if not number.is_finite() or number < 0 or number > MAX_READING:
		raise ValueError(f"{label} must be between 0 and {MAX_READING}.")
	with localcontext() as context:
		context.prec = 32
		try:
			normalized = number.quantize(PRECISION)
		except InvalidOperation:
			raise ValueError(f"{label} must have at most three decimals.") from None
		if normalized != number:
			raise ValueError(f"{label} must have at most three decimals.")
	return format(normalized.copy_abs(), ".3f")


def _text(value, label, limit=140, *, required=False):
	if value is None and not required:
		return ""
	if not isinstance(value, str) or len(value.strip()) > limit or (required and not value.strip()):
		raise ValueError(f"{label} must contain {'1 to ' if required else 'at most '}{limit} characters.")
	return value.strip()


def _digest(value):
	return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
		ensure_ascii=True).encode()).hexdigest()


def _segment_at(segments, reading_date, kind):
	day = _date(reading_date, "reading_date").isoformat()
	if day > str(getdate()):
		raise ValueError("Meter readings cannot be recorded for future dates.")
	if kind not in KINDS:
		raise ValueError("kind must be initial, period or final.")
	matches = []
	for segment in segments:
		start = _date(segment["from_date"], "occupancy start").isoformat()
		end = _date(segment["to_date"], "occupancy end").isoformat()
		if end <= start:
			continue
		if ((kind == "initial" and day == start) or (kind == "final" and day == end)
				or (kind == "period" and start <= day < end)):
			matches.append(segment)
	if len(matches) != 1:
		raise ValueError("Reading date must match one actual occupancy segment: initial at move-in, "
			"final at move-out, or period during occupied dates. Use initial/final on a move date.")
	return matches[0], day


def _group(row):
	return row["room"], str(row["segment_start"])


def _check_neighbors(rows, candidate):
	"""Permit a late observation only if both its neighbors remain monotonic."""
	same = sorted((row for row in rows if _group(row) == _group(candidate)),
		key=lambda row: str(row["reading_date"]))
	day = str(candidate["reading_date"])
	for row in same:
		if str(row["reading_date"]) == day:
			raise ValueError("A meter reading already exists for this unit occupancy and date.")
		for field in ("water", "electricity"):
			previous = Decimal(str(row[field]))
			current = Decimal(candidate[field])
			if ((str(row["reading_date"]) < day and current < previous)
					or (str(row["reading_date"]) > day and current > previous)):
				raise ValueError("Meter readings cannot decrease. Meter resets or replacements are not supported.")


@contextmanager
def _action(key):
	token = _ACTION.set(key)
	try:
		yield
	finally:
		_ACTION.reset(token)


def _occupancies(doc):
	from kamra.apartment import lease_segments
	return _actual_segments(doc, lease_segments(doc))


def _actual_segments(doc, segments):
	"""Tenant meter occupancy ends at move-out; a cleaning hold can last longer."""
	close_date = doc.get("close_date") if doc.get("status") in ("Handover Pending", "Closed") else None
	if not close_date:
		return segments
	end = _date(str(close_date), "close_date").isoformat()
	return [dict(segment, to_date=min(str(segment["to_date"]), end)) for segment in segments]


def _rows(lease, property, *, for_update=False):
	if for_update:
		# A locking/current read is needed even after taking the Property lock:
		# an outer MariaDB transaction may already hold an older snapshot.
		return frappe.db.get_values(DOCTYPE, {"lease": lease, "property": property},
			_FIELDS, as_dict=True, order_by="reading_date asc, creation asc, name asc", for_update=True)
	return frappe.get_all(DOCTYPE, filters={"lease": lease, "property": property},
		fields=_FIELDS, order_by="reading_date asc, creation asc, name asc")


def _result(doc, rows=None):
	from kamra.apartment import _room
	assert_property_access(doc.property)
	segments = _occupancies(doc)
	rows = rows if rows is not None else _rows(doc.name, doc.property)
	previous, latest, readings, rooms = {}, {}, [], {}
	ends = {(s["room"], str(s["from_date"])): str(s["to_date"]) for s in segments}
	for source in sorted(rows, key=lambda row: (str(row["reading_date"]), str(row["name"]))):
		row = dict(source)
		if row["property"] != doc.property or row["lease"] != doc.name:
			frappe.throw(_("Meter reading scope does not match its lease."), frappe.PermissionError)
		if row["room"] not in rooms:
			rooms[row["room"]] = _room(doc.property, row["room"]).room_number
		row["room_number"] = rooms[row["room"]]
		for field in ("reading_date", "segment_start", "recorded_at"):
			row[field] = str(row[field])
		for field in ("water", "electricity"):
			row[field] = _quantity(row[field], field)
		group = _group(row)
		prior = previous.get(group)
		row["previous_reading"] = prior["name"] if prior else None
		for field in ("water", "electricity"):
			with localcontext() as context:
				context.prec = 32
				row[field + "_delta"] = format(Decimal(row[field]) - Decimal(prior[field]), ".3f") if prior else None
		previous[group] = row
		latest[group] = {key: row[key] for key in (
			"room", "room_number", "segment_start", "reading_date", "kind", "water", "electricity",
			"water_delta", "electricity_delta")}
		latest[group]["segment_end"] = ends.get(group)
		for field in ("idempotency_key", "request_hash", "reading_key"):
			row.pop(field, None)
		readings.append(row)
	return {"readings": readings, "latest_deltas": list(latest.values())}


@frappe.whitelist()
@require_perm("Apartment Lease", "read", scope={"lease": "Apartment Lease"})
def list_readings(lease: str):
	doc = frappe.get_doc("Apartment Lease", lease)
	assert_property_access(doc.property)
	return _result(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "write", scope={"lease": "Apartment Lease"})
def record_reading(lease: str, reading_date: str, water, electricity, kind="period",
		reference=None, idempotency_key=None):
	from kamra.apartment import _atomic, _locked_lease, _room
	try:
		request_key = _text(idempotency_key, "Request key", 128, required=True)
		if len(request_key) < 8:
			raise ValueError("Request key must contain at least 8 characters.")
		values = {"reading_date": _date(reading_date, "reading_date").isoformat(), "kind": kind,
			"water": _quantity(water, "Water"), "electricity": _quantity(electricity, "Electricity"),
			"reference": _text(reference, "Reference", 140)}
		if kind not in KINDS:
			raise ValueError("kind must be initial, period or final.")
	except (ValueError, TypeError) as exc:
		frappe.throw(str(exc))
	with _atomic():
		doc = _locked_lease(lease)
		key = _digest([doc.name, request_key])
		request_hash = _digest([doc.name, values])
		rows = _rows(doc.name, doc.property, for_update=True)
		prior = next((row for row in rows if row["idempotency_key"] == key), None)
		if prior:
			if prior["request_hash"] != request_hash:
				frappe.throw(_("This request key was already used for different meter readings."))
			return _result(doc, rows)
		try:
			segment, day = _segment_at(_occupancies(doc), values["reading_date"], kind)
			values.update(lease=doc.name, property=doc.property, room=segment["room"],
				room_block=segment.get("room_block") or segment.get("name"),
				segment_start=str(segment["from_date"]))
			_check_neighbors(rows, values)
		except (ValueError, TypeError) as exc:
			frappe.throw(str(exc))
		_room(doc.property, values["room"], for_update=True)
		reading = frappe.get_doc({"doctype": DOCTYPE, **values,
			"idempotency_key": key, "request_hash": request_hash,
			"reading_key": _digest([doc.name, values["room"], values["segment_start"], day]),
			"recorded_by": frappe.session.user, "recorded_at": now_datetime()})
		with _action(key):
			reading.flags.apartment_meter_action = key
			reading.insert(ignore_permissions=True)
		return _result(doc, _rows(doc.name, doc.property, for_update=True))


def validate_reading(doc):
	"""Block generic REST writes, changes, forged flags and foreign unit links."""
	from kamra.apartment import _locked_lease, _room
	if (not doc.is_new() or not _ACTION.get()
			or getattr(doc.flags, "apartment_meter_action", None) != _ACTION.get()
			or doc.idempotency_key != _ACTION.get()):
		frappe.throw(_("Meter readings are immutable. Record a new reading through the Apartment screen."),
			frappe.PermissionError)
	if not frappe.has_permission("Apartment Lease", "write", ignore_share_permissions=True):
		frappe.throw(_("Not permitted to manage apartment meter readings."), frappe.PermissionError)
	lease = _locked_lease(doc.lease)
	if doc.property != lease.property:
		frappe.throw(_("Meter reading property must match its lease."), frappe.PermissionError)
	_room(lease.property, doc.room, for_update=True)
	try:
		segment, day = _segment_at(_occupancies(lease), doc.reading_date, doc.kind)
		if (doc.room != segment["room"] or str(doc.segment_start) != str(segment["from_date"])
				or doc.room_block != (segment.get("room_block") or segment.get("name"))):
			raise ValueError("Meter reading unit must match actual occupancy on this date.")
		for field in ("water", "electricity"):
			setattr(doc, field, _quantity(doc.get(field), field))
		_check_neighbors(_rows(lease.name, lease.property, for_update=True), doc.as_dict())
		if doc.reading_key != _digest([lease.name, doc.room, str(doc.segment_start), day]):
			raise ValueError("Meter reading identity does not match its occupancy.")
	except (ValueError, TypeError) as exc:
		frappe.throw(str(exc))
	if not doc.recorded_by or doc.recorded_by != frappe.session.user or not doc.recorded_at:
		frappe.throw(_("Meter reading actor and timestamp are required."), frappe.PermissionError)


def _is_blank(value):
	return value is None or (isinstance(value, str) and not value.strip())


def _natural_room_key(row):
	number = str(row.get("room_number") or row.get("name") or "")
	parts = []
	buf = ""
	is_digit = None
	for ch in number:
		d = ch.isdigit()
		if is_digit is not None and d != is_digit:
			parts.append((0, int(buf)) if is_digit else (1, buf.lower()))
			buf = ""
		buf += ch
		is_digit = d
	if buf:
		parts.append((0, int(buf)) if is_digit else (1, buf.lower()))
	return parts, str(row.get("name") or "")


def _match_room_occupancy(leases, day):
	matches = {}
	for lease in leases:
		for segment in _occupancies(lease):
			start = _date(segment["from_date"], "occupancy start").isoformat()
			end = _date(segment["to_date"], "occupancy end").isoformat()
			if end <= start:
				continue
			room = segment["room"]
			kind = None
			if day == start:
				kind = "initial"
			elif day == end:
				kind = "final"
			elif start < day < end:
				kind = "period"
			if kind:
				matches.setdefault(room, []).append((lease, segment, kind))
	return matches


def _building_leases(property: str, day: str):
	"""Load property leases in one query (no per-lease get_doc N+1) and skip
	leases whose start date is strictly after `day`."""
	rows = frappe.get_all(
		"Apartment Lease",
		filters={"property": property},
		fields=["name", "property", "room", "status", "start_date", "end_date", "occupancy_segments"],
	)
	leases = []
	for row in rows:
		start_date = row.get("start_date")
		if start_date and str(start_date) > day:
			continue
		if row.get("occupancy_segments") is not None:
			leases.append(row)
		else:
			# Fallback for legacy/synthetic fixtures that attach segments only on full doc
			leases.append(frappe.get_doc("Apartment Lease", row["name"]))
	return leases


@frappe.whitelist()
@require_perm("Apartment Lease", "read", scope={"property": "Property"})
def list_building_meters(property: str, reading_date: str):
	assert_property_access(property)
	try:
		day = _date(reading_date, "reading_date").isoformat()
	except (ValueError, TypeError) as exc:
		frappe.throw(str(exc))
	rooms = frappe.get_all(
		"Room",
		filters={"property": property},
		fields=["name", "room_number", "floor", "room_type"],
		order_by="room_number asc, name asc",
	)
	rooms = sorted(rooms, key=_natural_room_key)
	leases = _building_leases(property, day)
	occupancy_map = _match_room_occupancy(leases, day)
	matched_leases = sorted({
		candidates[0][0].name
		for candidates in occupancy_map.values()
		if len(candidates) == 1
	})
	if matched_leases:
		all_readings = frappe.get_all(
			DOCTYPE,
			filters={
				"property": property,
				"lease": ["in", matched_leases],
				"reading_date": ["<=", day],
			},
			fields=_FIELDS,
			order_by="reading_date asc, creation asc, name asc",
		)
	else:
		all_readings = []
	by_group = {}
	for row in all_readings:
		key = (row["lease"], row["room"], str(row["segment_start"]))
		by_group.setdefault(key, []).append(row)
	output = []
	for room in rooms:
		room_name = room["name"]
		candidates = occupancy_map.get(room_name) or []
		matched = candidates[0] if len(candidates) == 1 else None
		lease_name = matched[0].name if matched else None
		segment_start = str(matched[1]["from_date"]) if matched else None
		kind = matched[2] if matched else None
		existing = None
		previous = None
		if matched:
			group_rows = by_group.get((lease_name, room_name, segment_start), [])
			for row in group_rows:
				rday = str(row["reading_date"])
				if rday == day:
					existing = row
				elif rday < day:
					previous = row
		output.append({
			"room": room_name,
			"room_number": room.get("room_number") or room_name,
			"floor": room.get("floor") or "",
			"lease": lease_name,
			"kind": existing["kind"] if existing else kind,
			"water": _quantity(existing["water"], "water") if existing else None,
			"electricity": _quantity(existing["electricity"], "electricity") if existing else None,
			"reading_name": existing["name"] if existing else None,
			"previous_water": _quantity(previous["water"], "water") if previous else None,
			"previous_electricity": _quantity(previous["electricity"], "electricity") if previous else None,
			"previous_date": str(previous["reading_date"]) if previous else None,
		})
	return {
		"property": property,
		"reading_date": day,
		"can_manage": bool(frappe.has_permission("Apartment Lease", "write", ignore_share_permissions=True)),
		"rooms": output,
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "write", scope={"property": "Property"})
def record_building_readings(property: str, reading_date: str, entries):
	from kamra.apartment import _room
	assert_property_access(property)
	try:
		day = _date(reading_date, "reading_date").isoformat()
	except (ValueError, TypeError) as exc:
		frappe.throw(str(exc))
	if isinstance(entries, str):
		try:
			entries = json.loads(entries)
		except ValueError:
			frappe.throw(_("Invalid meter entries payload."))
	if not isinstance(entries, list):
		frappe.throw(_("Entries must be a list."))
	leases = _building_leases(property, day)
	occupancy_map = _match_room_occupancy(leases, day)
	results = []
	saved_count = 0
	skipped_count = 0
	error_count = 0
	for item in entries:
		if not isinstance(item, dict):
			error_count += 1
			results.append({"room": None, "status": "error", "error": "Invalid entry."})
			continue
		room_name = item.get("room")
		water = item.get("water")
		electricity = item.get("electricity")
		if _is_blank(water) and _is_blank(electricity):
			skipped_count += 1
			results.append({"room": room_name, "status": "skipped"})
			continue
		if _is_blank(water) or _is_blank(electricity):
			error_count += 1
			results.append({
				"room": room_name,
				"status": "error",
				"error": "Enter both water and electricity meter readings.",
			})
			continue
		try:
			_room(property, room_name)
			candidates = occupancy_map.get(room_name) or []
			if len(candidates) != 1:
				raise ValueError("No single active occupancy for this room on the selected date.")
			lease_doc, _seg, default_kind = candidates[0]
			kind = item.get("kind") or default_kind
			res = record_reading(
				lease=lease_doc.name,
				reading_date=day,
				water=water,
				electricity=electricity,
				kind=kind,
				reference=item.get("reference"),
				idempotency_key=item.get("idempotency_key"),
			)
			saved_row = next(
				(r for r in res["readings"] if r["room"] == room_name and r["reading_date"] == day),
				None,
			)
			saved_count += 1
			results.append({
				"room": room_name,
				"lease": lease_doc.name,
				"status": "saved",
				"water": saved_row["water"] if saved_row else _quantity(water, "Water"),
				"electricity": saved_row["electricity"] if saved_row else _quantity(electricity, "Electricity"),
				"reading_name": saved_row["name"] if saved_row else None,
			})
		except Exception as exc:
			error_count += 1
			results.append({
				"room": room_name,
				"status": "error",
				"error": str(exc),
			})
	return {
		"property": property,
		"reading_date": day,
		"saved_count": saved_count,
		"skipped_count": skipped_count,
		"error_count": error_count,
		"results": results,
	}


def assert_occupancy_change(lease, segments):
	"""Prevent a release/move from stranding already recorded observations.

	Call under the lease/property lock, before saving the changed occupancy.
	Final readings at the exclusive end are retained; renewal can extend it.
	"""
	segments = _actual_segments(lease, segments)
	for row in _rows(lease.name, lease.property, for_update=True):
		valid = any(row["room"] == segment["room"]
			and str(row["segment_start"]) == str(segment["from_date"])
			and str(segment["from_date"]) <= str(row["reading_date"]) <= str(segment["to_date"])
			and str(segment["from_date"]) < str(segment["to_date"])
			for segment in segments)
		if not valid:
			frappe.throw(_("Occupancy cannot exclude an immutable meter reading. Review the reading dates first."))
