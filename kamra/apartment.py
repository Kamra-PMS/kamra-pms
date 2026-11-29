"""Apartment contracts and occupancy segments; billing plans never post money.

A lease's current Room Block is deliberately open ended until physical handover.
Reservation and Room Block controllers serialize inventory using the Property lock.
"""

import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from decimal import Decimal
from uuid import uuid4

import frappe
from frappe import _
from frappe.utils import getdate, now_datetime, nowdate

from kamra.apartment_schedule import plan_schedule, term_end
from kamra.authz import require_perm
from kamra.apartment_access import assert_property_access
from kamra.kamra.doctype.reservation.reservation import lock_property_for_inventory


OPEN_END = "9999-12-31"
_ACTIONS = frozenset({"create", "renew", "move", "close", "handover", "unit_handover"})
_ACTION = ContextVar("kamra_apartment_action", default=None)
_IDENTITY_FIELDS = (
	"property", "tenant_name", "start_date", "original_start_date", "original_end_date",
	"billing_interval_months", "monthly_rent", "idempotency_key", "request_hash",
)
_SUMMARY_FIELDS = [
	"name", "property", "room", "tenant_name", "start_date", "end_date",
	"original_start_date", "original_end_date", "effective_end_date",
	"billing_interval_months", "monthly_rent", "status", "room_block",
	"close_date", "close_reason", "closed_by", "closed_on",
	"ready_date", "ready_reason", "ready_by", "ready_on",
]


def apartment_action_allowed(doc) -> bool:
	"""A REST payload's flags alone cannot authorize a managed document write."""
	action = _ACTION.get()
	return bool(action in _ACTIONS and getattr(doc.flags, "apartment_action", None) == action)


@contextmanager
def _action(action: str):
	if action not in _ACTIONS:
		frappe.throw(_("Invalid apartment lifecycle action."))
	token = _ACTION.set(action)
	try:
		yield
	finally:
		_ACTION.reset(token)


@contextmanager
def _atomic():
	"""Roll back this operation even when an internal caller catches its error."""
	point = "apartment_" + uuid4().hex
	frappe.db.savepoint(point)
	try:
		yield
	except Exception:
		frappe.db.rollback(save_point=point)
		raise


def _property(property: str):
	if not isinstance(property, str) or not property.strip():
		frappe.throw(_("Select a property."))
	assert_property_access(property)
	return frappe.get_doc("Property", property)


def _room(property: str, room: str, *, for_update=False):
	row = frappe.db.get_value(
		"Room", room, ["name", "property", "room_number", "room_type"],
		as_dict=True, for_update=for_update,
	)
	if not row or row.property != property:
		frappe.throw(_("Select a room at this property."), frappe.PermissionError)
	if frappe.db.get_value("Room Type", row.room_type, "property", for_update=for_update) != property:
		frappe.throw(_("The room type must belong to this property."), frappe.PermissionError)
	return row


def _iso(value, label="Date"):
	try:
		if not isinstance(value, str) or len(value) != 10:
			raise ValueError("ISO date required")
		parsed = date.fromisoformat(value)
		if parsed.isoformat() != value:
			raise ValueError("ISO date required")
	except (ValueError, TypeError):
		frappe.throw(_("{0} must be a valid YYYY-MM-DD date.").format(label))
	return value


def _plan(start_date, end_date, billing_interval_months, monthly_rent, term_months=None):
	try:
		if term_months not in (None, ""):
			end_date = term_end(start_date, term_months)
		result = plan_schedule(start_date, end_date, billing_interval_months, monthly_rent)
	except (ValueError, TypeError, OverflowError) as exc:
		frappe.throw(str(exc))
	result = dict(result)
	result["schedule"] = result.pop("rows")
	if term_months not in (None, ""):
		result["term_end"] = end_date
	return result


def _text(value, label, limit=140):
	if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
		frappe.throw(_("{0} is required and must be at most {1} characters.").format(label, limit))
	return value.strip()


def _request(property, room, tenant_name, start_date, end_date, interval, rent):
	plan = _plan(start_date, end_date, interval, rent)
	if plan["monthly_rent"] is None:
		frappe.throw(_("Monthly rent is required."))
	values = {
		"property": property, "room": room, "tenant_name": _text(tenant_name, _("Tenant name")),
		"start_date": plan["start_date"], "end_date": plan["end_date"],
		"billing_interval_months": plan["billing_interval_months"], "monthly_rent": plan["monthly_rent"],
	}
	encoded = json.dumps(values, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
	return values, hashlib.sha256(encoded.encode()).hexdigest()


def _locked_lease(lease):
	property = frappe.db.get_value("Apartment Lease", lease, "property")
	if not property:
		frappe.throw(_("Apartment lease not found."), frappe.DoesNotExistError)
	assert_property_access(property)
	lock_property_for_inventory(property)
	doc = frappe.get_doc("Apartment Lease", lease, for_update=True)
	assert_property_access(doc.property)
	if doc.property != property:
		frappe.throw(_("The lease property changed. Reload and try again."))
	return doc


def _json_rows(value):
	try:
		rows = json.loads(value) if isinstance(value, str) else value or []
	except (TypeError, ValueError):
		frappe.throw(_("Apartment history is invalid."))
	if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
		frappe.throw(_("Apartment history is invalid."))
	return [dict(row) for row in rows]


def lease_segments(doc):
	"""Physical-room segments, with exclusive ends; OPEN_END means handover pending."""
	return _json_rows(doc.get("occupancy_segments"))


def _store_rows(doc, field, rows):
	doc.set(field, json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=True))


def _history(doc):
	return _json_rows(doc.get("history"))


def _event(doc, action, reason, **facts):
	history = _history(doc)
	history.append({
		"action": action, "reason": reason, "recorded_by": frappe.session.user,
		"recorded_at": str(now_datetime()), **facts,
	})
	_store_rows(doc, "history", history)


def _last_matches(doc, action, reason, **facts):
	events = _history(doc)
	return bool(events and events[-1]["action"] == action and events[-1]["reason"] == reason
		and all(events[-1].get(key) == value for key, value in facts.items()))


def _summary(doc):
	row = {field: doc.get(field) for field in _SUMMARY_FIELDS}
	for field in ("start_date", "end_date", "original_start_date", "original_end_date",
			"effective_end_date", "close_date", "ready_date"):
		row[field] = str(getdate(row[field])) if row.get(field) else None
	for field in ("closed_on", "ready_on"):
		row[field] = str(row[field]) if row.get(field) else None
	row["billing_interval_months"] = int(row["billing_interval_months"])
	room = _room(doc.property, doc.room)
	row.update(room_number=room.room_number, room_type=room.room_type)
	row["monthly_rent"] = plan_schedule(
		row["start_date"], row["end_date"], row["billing_interval_months"], row["monthly_rent"],
	)["monthly_rent"]
	row["holds_until_handover"] = row["status"] != "Closed"
	return row


def _detail(doc):
	row = _summary(doc)
	end = min(row["end_date"], row["effective_end_date"] or row["end_date"])
	if end <= row["start_date"]:
		row.update(schedule=[], schedule_total="0.00")
	else:
		plan = _plan(row["start_date"], end, row["billing_interval_months"], row["monthly_rent"])
		row.update(schedule=plan["schedule"], schedule_total=plan["total"])
	row["history"] = _history(doc)
	row["occupancy_segments"] = lease_segments(doc)
	row["pending_unit_handovers"] = [segment for segment in row["occupancy_segments"][:-1]
		if segment.get("handover_status") == "Pending"]
	row["planning_only"] = True
	row["occupancy_warning"] = (
		"Room remains unavailable until handover is confirmed ready for sale."
		if row["holds_until_handover"] else ""
	)
	return row


def _owned_block(doc, segment):
	block = frappe.get_doc("Room Block", segment["room_block"], for_update=True)
	if (block.apartment_lease, block.property, block.room) != (doc.name, doc.property, segment["room"]):
		frappe.throw(_("The lease room block does not match this contract."))
	return block


def _finish_segment(doc, segment, end, *, record_occupancy_end=True):
	"""Keep historical occupied dates; an empty segment releases its whole block."""
	block = _owned_block(doc, segment)
	block.flags.apartment_action = _ACTION.get()
	if end <= segment["from_date"]:
		block.block_status = "Released"
		block.released_by = frappe.session.user
		block.released_on = now_datetime()
	else:
		block.to_date = end
	block.save(ignore_permissions=True)
	if record_occupancy_end:
		segment["to_date"] = end


def _mark_ready(segment, ready_date, reason):
	segment.update(handover_status="Ready", ready_date=ready_date, ready_reason=reason,
		ready_by=frappe.session.user, ready_on=str(now_datetime()))


def _assert_meter_segments(doc, segments):
	from kamra.apartment_meters import assert_occupancy_change
	assert_occupancy_change(doc, segments)


def _save(doc):
	doc.flags.apartment_action = _ACTION.get()
	doc.save(ignore_permissions=True)
	return _detail(doc)


@frappe.whitelist()
@require_perm("Apartment Lease", "read")
def options(property: str):
	prop = _property(property)
	from kamra.localization import default_currency, pack_for
	pack = pack_for(property)
	locale = pack.locale(prop)
	return {
		"rooms": frappe.get_all("Room", filters={"property": property},
			fields=["name", "room_number", "room_type"], order_by="room_number asc"),
		"currency": prop.currency or default_currency(pack),
		"currency_symbol": locale.get("currency_symbol") or prop.currency or default_currency(pack),
		"can_manage": bool(frappe.has_permission("Apartment Lease", "write", ignore_share_permissions=True)),
		"today": nowdate(),
	}


@frappe.whitelist()
@require_perm("Apartment Lease", "read")
def list_leases(property: str):
	_property(property)
	rows = frappe.get_all("Apartment Lease", filters={"property": property},
		fields=_SUMMARY_FIELDS, order_by="start_date desc, creation desc")
	return [_summary(row) for row in rows]


@frappe.whitelist()
@require_perm("Apartment Lease", "read", scope={"lease": "Apartment Lease"})
def get_lease(lease: str):
	doc = frappe.get_doc("Apartment Lease", lease)
	assert_property_access(doc.property)
	return _detail(doc)


@frappe.whitelist()
@require_perm("Apartment Lease", "read")
def preview_schedule(property: str, start_date: str, end_date: str | None = None,
		billing_interval_months=1, monthly_rent=None, term_months=None):
	_property(property)
	return _plan(start_date, end_date, billing_interval_months, monthly_rent, term_months)


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "write")
def create_lease(property: str, room: str, tenant_name: str, start_date: str,
		end_date: str, billing_interval_months, monthly_rent, idempotency_key: str):
	_property(property)
	key = _text(idempotency_key, _("Request key"), 128)
	if len(key) < 8:
		frappe.throw(_("Request key must contain at least 8 characters."))
	values, request_hash = _request(
		property, room, tenant_name, start_date, end_date, billing_interval_months, monthly_rent,
	)
	key = hashlib.sha256((property + "\0" + key).encode()).hexdigest()
	with _atomic(), _action("create"):
		lock_property_for_inventory(property)
		_room(property, room, for_update=True)
		prior = frappe.db.sql(
			"""SELECT name, request_hash FROM `tabApartment Lease`
			   WHERE property = %s AND idempotency_key = %s FOR UPDATE""",
			(property, key), as_dict=True,
		)
		if prior:
			if prior[0].request_hash != request_hash:
				frappe.throw(_("This request key was already used for a different lease."))
			return _detail(frappe.get_doc("Apartment Lease", prior[0].name, for_update=True))
		doc = frappe.get_doc({
			"doctype": "Apartment Lease", **values, "status": "Active",
			"original_start_date": values["start_date"], "original_end_date": values["end_date"],
			"effective_end_date": values["end_date"], "idempotency_key": key, "request_hash": request_hash,
		})
		_event(doc, "create", "Lease created", room=room, start_date=values["start_date"], end_date=values["end_date"])
		doc.flags.apartment_action = "create"
		doc.insert(ignore_permissions=True)
		block = frappe.get_doc({
			"doctype": "Room Block", "property": property, "room": room,
			"from_date": values["start_date"], "to_date": values["end_date"], "block_status": "Active",
			"reason": "Other", "note": "Apartment lease " + doc.name,
			"apartment_lease": doc.name,
		})
		block.flags.apartment_action = "create"
		block.insert(ignore_permissions=True)
		doc.room_block = block.name
		_store_rows(doc, "occupancy_segments", [{
			"room": room, "from_date": values["start_date"], "to_date": values["end_date"],
			"room_block": block.name, "handover_status": "Current",
		}])
		return _save(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "write", scope={"lease": "Apartment Lease"})
def renew_lease(lease: str, end_date: str, reason: str):
	end_date = _iso(end_date, _("Contract end"))
	reason = _text(reason, _("Renewal reason"), 1000)
	with _atomic(), _action("renew"):
		doc = _locked_lease(lease)
		if doc.status != "Active":
			frappe.throw(_("Only an active lease can be renewed."))
		if str(getdate(doc.end_date)) == end_date and _last_matches(doc, "renew", reason, end_date=end_date):
			return _detail(doc)
		if end_date <= str(getdate(doc.end_date)):
			frappe.throw(_("A renewal must extend the contract end date."))
		_plan(str(getdate(doc.start_date)), end_date, doc.billing_interval_months, doc.monthly_rent)
		before = str(getdate(doc.end_date))
		doc.end_date = end_date
		doc.effective_end_date = end_date
		segments = lease_segments(doc)
		block = _owned_block(doc, segments[-1])
		block.to_date = end_date
		block.flags.apartment_action = "renew"
		block.save(ignore_permissions=True)
		segments[-1]["to_date"] = end_date
		_store_rows(doc, "occupancy_segments", segments)
		_event(doc, "renew", reason, previous_end_date=before, end_date=end_date)
		return _save(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "write", scope={"lease": "Apartment Lease"})
def move_lease(lease: str, room: str, move_date: str, reason: str):
	move_date = _iso(move_date, _("Move date"))
	reason = _text(reason, _("Move reason"), 1000)
	with _atomic(), _action("move"):
		doc = _locked_lease(lease)
		if doc.status != "Active" or move_date != nowdate():
			frappe.throw(_("Only an active lease can be moved, on today's date."))
		segments = lease_segments(doc)
		if doc.room == room:
			if _last_matches(doc, "move", reason, room=room, move_date=move_date):
				return _detail(doc)
			frappe.throw(_("Select a different room."))
		if move_date < segments[-1]["from_date"]:
			frappe.throw(_("Move date cannot precede the current room occupancy."))
		_room(doc.property, room, for_update=True)
		old_room = doc.room
		_owned_block(doc, segments[-1])
		lease_end = str(getdate(doc.end_date))
		segments[-1].update(to_date=move_date, handover_status="Pending", vacated_on=str(now_datetime()))
		segments.append({"room": room, "from_date": move_date, "to_date": lease_end,
			"room_block": None, "handover_status": "Current"})
		_assert_meter_segments(doc, segments)
		block = frappe.get_doc({
			"doctype": "Room Block", "property": doc.property, "room": room,
			"from_date": move_date, "to_date": lease_end, "block_status": "Active", "reason": "Other",
			"note": "Apartment lease " + doc.name, "apartment_lease": doc.name,
		})
		block.flags.apartment_action = "move"
		block.insert(ignore_permissions=True)
		segments[-1]["room_block"] = block.name
		doc.room, doc.room_block = room, block.name
		_store_rows(doc, "occupancy_segments", segments)
		_event(doc, "move", reason, previous_room=old_room, room=room, move_date=move_date)
		return _save(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "write", scope={"lease": "Apartment Lease", "room_block": "Room Block"})
def handover_unit(lease: str, room_block: str, ready_date: str, reason: str):
	"""Release only one vacated unit, after its own work and physical inspection."""
	ready_date = _iso(ready_date, _("Ready-for-sale date"))
	reason = _text(reason, _("Unit handover reason"), 1000)
	with _atomic(), _action("unit_handover"):
		doc = _locked_lease(lease)
		segments = lease_segments(doc)
		segment = next((row for row in segments[:-1] if row["room_block"] == room_block), None)
		if not segment:
			frappe.throw(_("Select a vacated unit from this lease's occupancy history."))
		if segment.get("handover_status") == "Ready":
			if segment.get("ready_date") == ready_date and segment.get("ready_reason") == reason:
				return _detail(doc)
			frappe.throw(_("A completed unit handover cannot be changed."))
		if doc.status not in ("Active", "Handover Pending") or segment.get("handover_status") != "Pending":
			frappe.throw(_("This unit is not awaiting handover."))
		if ready_date < segment["to_date"] or ready_date > nowdate():
			frappe.throw(_("Unit ready date must be on or after move-out and not in the future."))
		_room(doc.property, segment["room"], for_update=True)
		from kamra.apartment_work_orders import assert_unit_handover_ready
		assert_unit_handover_ready(doc, segment["room"], segment.get("vacated_on"))
		if frappe.db.get_value("Room", segment["room"], "housekeeping_status", for_update=True) == "Out of Order":
			frappe.throw(_("The room is Out of Order. Resolve it through housekeeping before handover."))
		_finish_segment(doc, segment, ready_date, record_occupancy_end=False)
		_mark_ready(segment, ready_date, reason)
		_store_rows(doc, "occupancy_segments", segments)
		_event(doc, "unit_handover", reason, room_block=room_block, room=segment["room"], ready_date=ready_date)
		return _save(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "write", scope={"lease": "Apartment Lease"})
def close_lease(lease: str, close_date: str, reason: str):
	close_date = _iso(close_date, _("Close date"))
	reason = _text(reason, _("Close reason"), 1000)
	with _atomic(), _action("close"):
		doc = _locked_lease(lease)
		if doc.status != "Active":
			if str(doc.get("close_date") or "") == close_date and doc.close_reason == reason:
				return _detail(doc)
			frappe.throw(_("This lease has already been closed for handover."))
		if close_date > nowdate():
			frappe.throw(_("Record close only after the tenant has moved out."))
		segments = lease_segments(doc)
		if len(segments) > 1 and close_date < segments[-1]["from_date"]:
			frappe.throw(_("Close date cannot precede the latest room move."))
		doc.status = "Handover Pending"
		doc.close_date, doc.close_reason = close_date, reason
		doc.closed_by, doc.closed_on = frappe.session.user, now_datetime()
		doc.effective_end_date = close_date
		_assert_meter_segments(doc, segments)
		_event(doc, "close", reason, close_date=close_date, room=doc.room)
		return _save(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "write", scope={"lease": "Apartment Lease"})
def handover_lease(lease: str, ready_date: str, reason: str):
	ready_date = _iso(ready_date, _("Ready-for-sale date"))
	reason = _text(reason, _("Handover reason"), 1000)
	with _atomic(), _action("handover"):
		doc = _locked_lease(lease)
		if doc.status == "Closed":
			if str(doc.get("ready_date") or "") == ready_date and doc.ready_reason == reason:
				return _detail(doc)
			frappe.throw(_("A completed handover cannot be changed."))
		if doc.status != "Handover Pending":
			frappe.throw(_("Close the lease before recording handover."))
		if ready_date < str(getdate(doc.close_date)) or ready_date > nowdate():
			frappe.throw(_("Ready-for-sale date must be on or after close and not in the future."))
		segments = lease_segments(doc)
		if any(segment.get("handover_status") != "Ready" for segment in segments[:-1]):
			frappe.throw(_("Inspect and hand over every previously vacated unit before completing this lease."))
		from kamra.apartment_work_orders import assert_handover_ready
		assert_handover_ready(doc)
		if frappe.db.get_value("Room", doc.room, "housekeeping_status", for_update=True) == "Out of Order":
			frappe.throw(_("The room is Out of Order. Resolve it through housekeeping before handover."))
		segments[-1]["to_date"] = ready_date
		_assert_meter_segments(doc, segments)
		_finish_segment(doc, segments[-1], ready_date)
		_mark_ready(segments[-1], ready_date, reason)
		_store_rows(doc, "occupancy_segments", segments)
		doc.status = "Closed"
		doc.ready_date, doc.ready_reason = ready_date, reason
		doc.ready_by, doc.ready_on = frappe.session.user, now_datetime()
		_event(doc, "handover", reason, ready_date=ready_date, room=doc.room)
		return _save(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "write", scope={"lease": "Apartment Lease"})
def release_lease(lease: str, release_date: str, reason: str):
	"""Compatibility action: request close; only handover returns the room to sale."""
	return close_lease(lease, release_date, reason)


def _validate_projection(doc):
	segments = lease_segments(doc)
	if not segments:
		frappe.throw(_("An apartment lease must own an occupancy segment."))
	if (segments[-1]["room"], segments[-1]["room_block"]) != (doc.room, doc.room_block):
		frappe.throw(_("The current room must match the last occupancy segment."))
	if segments[0]["from_date"] != str(getdate(doc.start_date)):
		frappe.throw(_("Occupancy must start with the contract."))
	for i, segment in enumerate(segments):
		if i and segment["from_date"] != segments[i - 1]["to_date"]:
			frappe.throw(_("Room occupancy segments must be contiguous."))
		_room(doc.property, segment["room"], for_update=True)
		block = _owned_block(doc, segment)
		state = segment.get("handover_status")
		if state not in ("Current", "Pending", "Ready"):
			frappe.throw(_("Invalid unit handover status."))
		if i < len(segments) - 1 and (state == "Current" or not segment.get("vacated_on")):
			frappe.throw(_("A vacated unit must retain its move-out audit."))
		lease_end = str(getdate(doc.end_date))
		if state == "Ready":
			if not all(segment.get(field) for field in ("ready_date", "ready_reason", "ready_by", "ready_on")):
				frappe.throw(_("Unit handover audit must be retained."))
			if segment["ready_date"] < segment["to_date"]:
				frappe.throw(_("Unit readiness cannot precede its occupied period."))
			empty = segment["ready_date"] <= segment["from_date"]
			expected_status = "Released" if empty else "Active"
			expected_end = lease_end if empty else segment["ready_date"]
		else:
			expected_status, expected_end = "Active", lease_end
		if (str(getdate(block.from_date)), str(getdate(block.to_date)), block.block_status) != (
			segment["from_date"], expected_end, expected_status
		):
			frappe.throw(_("The occupancy dates and room block must stay synchronized."))
	lease_end = str(getdate(doc.end_date))
	if doc.status != "Closed" and (segments[-1]["to_date"] != lease_end
			or segments[-1].get("handover_status") != "Current"):
		frappe.throw(_("The current room stays held until contract end."))
	if doc.status == "Closed" and segments[-1]["to_date"] != str(getdate(doc.ready_date)):
		frappe.throw(_("The final occupancy end must match completed handover."))
	if doc.status == "Closed" and any(segment.get("handover_status") != "Ready" for segment in segments):
		frappe.throw(_("Every occupied unit must be inspected and handed over before the lease is closed."))


def _validate_segment_history(old, doc, action, linking):
	before, after = lease_segments(old), lease_segments(doc)
	if linking:
		return
	if action == "renew":
		valid = (len(after) == len(before) and after[:-1] == before[:-1]
			and after[-1] == dict(before[-1], to_date=str(getdate(doc.end_date))))
	elif action == "move":
		valid = len(after) == len(before) + 1 and after[:-2] == before[:-1]
		if valid:
			expected = dict(before[-1], to_date=after[-1]["from_date"], handover_status="Pending",
				vacated_on=after[-2].get("vacated_on"))
			valid = (after[-2] == expected and bool(after[-2].get("vacated_on"))
				and after[-1]["to_date"] == str(getdate(doc.end_date)) and after[-1].get("handover_status") == "Current")
	elif action == "handover":
		valid = len(after) == len(before) and after[:-1] == before[:-1]
		if valid:
			ready = {field: after[-1].get(field) for field in (
				"handover_status", "ready_date", "ready_reason", "ready_by", "ready_on")}
			valid = after[-1] == dict(before[-1], to_date=str(getdate(doc.ready_date)), **ready)
	elif action == "unit_handover":
		changed = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
		valid = len(before) == len(after) and len(changed) == 1 and changed[0] < len(before) - 1
		if valid:
			i = changed[0]
			ready = {field: after[i].get(field) for field in (
				"handover_status", "ready_date", "ready_reason", "ready_by", "ready_on")}
			valid = (before[i].get("handover_status") == "Pending" and ready["handover_status"] == "Ready"
				and after[i] == dict(before[i], **ready))
	else:
		valid = before == after
	if not valid:
		frappe.throw(_("Room occupancy history cannot be rewritten."))


def validate_lease(doc):
	"""DocType guard: immutable history and allowed lifecycle transitions."""
	if not apartment_action_allowed(doc):
		frappe.throw(_("Use the Apartment screen to manage a lease."), frappe.PermissionError)
	assert_property_access(doc.property)
	if not frappe.has_permission("Apartment Lease", "write", ignore_share_permissions=True):
		frappe.throw(_("Not permitted to manage apartment leases."), frappe.PermissionError)
	lock_property_for_inventory(doc.property)
	_room(doc.property, doc.room, for_update=True)
	_request(doc.property, doc.room, doc.tenant_name, str(getdate(doc.start_date)),
		str(getdate(doc.end_date)), doc.billing_interval_months, doc.monthly_rent)
	old = doc.get_doc_before_save()
	action = _ACTION.get()
	events = _history(doc)
	if not old:
		if action != "create" or doc.status != "Active" or len(events) != 1 or events[0]["action"] != "create":
			frappe.throw(_("Create a lease through the Apartment screen."))
		if (str(getdate(doc.original_start_date)), str(getdate(doc.original_end_date))) != (
			str(getdate(doc.start_date)), str(getdate(doc.end_date))
		):
			frappe.throw(_("The original contract dates must be retained."))
	else:
		for field in _IDENTITY_FIELDS:
			if field == "monthly_rent":
				changed = Decimal(str(old.get(field))) != Decimal(str(doc.get(field)))
			else:
				changed = str(old.get(field) or "") != str(doc.get(field) or "")
			if changed:
				frappe.throw(_("Contract identity is immutable; use renewal or room move."))
		before_events = _json_rows(old.get("history"))
		linking = action == "create" and not old.get("room_block") and bool(doc.room_block)
		if not linking and (
			len(events) != len(before_events) + 1 or events[:-1] != before_events or events[-1]["action"] != action
		):
			frappe.throw(_("Lease history is append-only."))
		if linking and events != before_events:
			frappe.throw(_("Lease history cannot be changed."))
		_validate_segment_history(old, doc, action, linking)
		if old.status == "Closed":
			frappe.throw(_("A closed lease cannot be changed or reactivated."))
		if doc.room != old.room and action != "move":
			frappe.throw(_("Change rooms through the lease move action."))
		if str(getdate(doc.end_date)) != str(getdate(old.end_date)) and action != "renew":
			frappe.throw(_("Change contract end through lease renewal."))
		transitions = {
			"create": ("Active", "Active"), "renew": ("Active", "Active"),
			"move": ("Active", "Active"), "close": ("Active", "Handover Pending"),
			"handover": ("Handover Pending", "Closed"),
		}
		if action == "unit_handover" and old.status in ("Active", "Handover Pending"):
			transitions[action] = (old.status, old.status)
		if (old.status, doc.status) != transitions.get(action):
			frappe.throw(_("Invalid apartment lease transition."))
	if doc.status == "Active":
		if str(getdate(doc.effective_end_date)) != str(getdate(doc.end_date)):
			frappe.throw(_("An active lease must retain its current contract end."))
		if any(doc.get(field) for field in ("close_date", "close_reason", "closed_by", "closed_on",
				"ready_date", "ready_reason", "ready_by", "ready_on")):
			frappe.throw(_("An active lease cannot have close audit data."))
	elif doc.status in ("Handover Pending", "Closed"):
		if not all(doc.get(field) for field in ("close_date", "close_reason", "closed_by", "closed_on")):
			frappe.throw(_("The close audit must be retained."))
		if str(getdate(doc.effective_end_date)) != str(getdate(doc.close_date)):
			frappe.throw(_("The close date must match the effective contract end."))
		if old and old.status == "Handover Pending":
			for field in ("close_date", "close_reason", "closed_by", "closed_on", "effective_end_date"):
				if str(old.get(field) or "") != str(doc.get(field) or ""):
					frappe.throw(_("The close audit is immutable."))
		if doc.status == "Closed" and not all(doc.get(field) for field in (
			"ready_date", "ready_reason", "ready_by", "ready_on"
		)):
			frappe.throw(_("The handover audit must be retained."))
	else:
		frappe.throw(_("Invalid apartment lease status."))
	if doc.room_block:
		_validate_projection(doc)
	elif old or action != "create":
		frappe.throw(_("An apartment lease must own a room block."))
