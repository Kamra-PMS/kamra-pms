"""The desk's side of hotel phones (kamra.pbx): what the Phones screens show
and the changes staff make there. Every endpoint is property-scoped and
checked against a Permission Type, so a hotel decides who may do what:

    Phone Extension: view_phones (board, room panel, wake-ups, extensions),
                     handle_room_phones (call permission, do not disturb,
                     message waiting, wake-ups), manage_phones (extensions,
                     the Phone System connection, resync)
    Phone Call:      view_calls (the call log), settle_calls (charge or waive
                     a call whose bill was closed; full numbers)
    Phone Rate:      manage_rates (the rate table)
    Phone Emergency Call: view_emergencies (the alerts and their log)
"""

from __future__ import annotations

import secrets

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime

from kamra import pbx
from kamra.activity import noted
from kamra.authz import IT_ADMIN, act_as, require_perm
from kamra.pbx_api import CALL, EMERGENCY, post_call, price_call
from kamra.pbx_rates import ZONES, masked

RATE = "Phone Rate"
REPEATS = ("Once", "Daily until check-out")


def _same_property(doctype: str, name: str, property: str):
	if not name or frappe.db.get_value(doctype, name, "property") != property:
		frappe.throw(_("No such {0} here.").format(_(doctype)), frappe.DoesNotExistError)


def _log(action: str, doctype: str, name: str, property: str, note: str):
	from kamra.savings import log_action
	log_action(action, doctype, name, property, rationale=note[:1000], channel="Desk")


def _room_extension(property: str, room: str):
	name = frappe.db.get_value(pbx.EXTENSION, {"property": property, "kind": "Room", "room": room}, "name")
	if not name:
		frappe.throw(_("Room {0} has no phone extension yet (Phones, Extensions).").format(pbx._room_number(room)))
	return frappe.get_doc(pbx.EXTENSION, name)


def _now(property: str):
	from kamra.no_show import property_now
	return property_now(property)


def _can(doctype: str, ptype: str) -> bool:
	return bool(frappe.has_permission(doctype, ptype, ignore_share_permissions=True))


# --- the board and the room panel ----------------------------------------------------------------

@frappe.whitelist()
@require_perm("Phone Extension", "view_phones")
def board(property: str) -> dict:
	"""Every room with a phone: the stay, permission, do not disturb, message
	waiting, the next wake-up call (and a failed one), whether the room's
	devices are online and on a call, and the last apply's result."""
	rows = frappe.get_all(pbx.EXTENSION, filters={"property": property, "kind": "Room"}, fields=[
		"name", "extension", "room", "enabled", "reservation", "guest_name", "call_permission", "dnd",
		"message_waiting", "apply_ok", "apply_message", "last_applied_at"], order_by="extension asc")
	rooms = {r.name: r for r in frappe.get_all("Room", filters={"property": property},
	                                           fields=["name", "room_number", "room_type", "occupancy_status"])}
	wakeups = {}
	for w in frappe.get_all(pbx.WAKEUP, filters={"property": property, "status": ("in", pbx.OPEN_WAKEUP)},
	                        fields=["room", "reservation", "next_attempt_at"], order_by="next_attempt_at asc"):
		wakeups.setdefault(w.reservation, w.next_attempt_at)
	alerts = set(frappe.get_all(pbx.WAKEUP, filters={"property": property, "alert": 1}, pluck="reservation"))
	waiting = set(frappe.get_all(CALL, filters={"property": property, "status": "Waiting"}, pluck="room"))
	live = pbx.get_adapter(property).status(property) if pbx.system_for(property) else {}
	out = []
	for r in rows:
		room = rooms.get(r.room) or {}
		state = live.get(r.extension) or {}
		out.append({
			**r, "room_number": room.get("room_number") or r.room, "room_type": room.get("room_type"),
			"occupied": bool(r.reservation), "next_wakeup": wakeups.get(r.reservation) if r.reservation else None,
			"wakeup_alert": bool(r.reservation and r.reservation in alerts), "call_waiting": r.room in waiting,
			"online": state.get("online"), "in_call": state.get("in_call"),
		})
	system = pbx.system_for(property)
	return {"rooms": out, "levels": pbx.LEVELS,
	        "system": {"adapter": system.adapter if system else pbx.DEFAULT_ADAPTER,
	                   "connected": bool(system), "last_sync_at": system.last_sync_at if system else None,
	                   "last_sync_ok": bool(system.last_sync_ok) if system else None},
	        "rooms_without_phone": len([n for n in rooms if n not in {r.room for r in rows}])}


@frappe.whitelist()
@require_perm("Phone Extension", "view_phones")
def room_phone(property: str, room: str) -> dict:
	"""The room panel: the extension and its stay, the stay's wake-up calls
	and this stay's calls."""
	_same_property("Room", room, property)
	ext = _room_extension(property, room)
	wakeups = calls = []
	if ext.reservation:
		wakeups = frappe.get_all(pbx.WAKEUP, filters={"reservation": ext.reservation}, fields=[
			"name", "wake_at", "repeat", "status", "attempts", "max_attempts", "next_attempt_at", "result_note",
			"alert", "source", "note"], order_by="wake_at desc", limit=20)
		calls = _calls({"reservation": ext.reservation}, 50)
	return {"extension": {k: ext.get(k) for k in (
		"name", "extension", "room", "reservation", "guest_name", "call_permission", "dnd", "message_waiting",
		"apply_ok", "apply_message", "last_applied_at", "enabled")},
		"room_number": pbx._room_number(room), "levels": pbx.LEVELS, "wakeups": wakeups, "calls": calls}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Extension", "handle_room_phones")
def set_room_phone(property: str, room: str, call_permission: str | None = None, dnd: int | None = None,
                   message_waiting: int | None = None) -> dict:
	"""Change a stay's call permission, do not disturb or message waiting,
	and give the phone system the room at once."""
	_same_property("Room", room, property)
	ext = _room_extension(property, room)
	if not ext.reservation:
		frappe.throw(_("Room {0} has no guest: its phone stays internal only.").format(pbx._room_number(room)))
	changes = {}
	if call_permission is not None:
		if call_permission not in pbx.LEVELS:
			frappe.throw(_("Call permission must be one of {0}.").format(", ".join(pbx.LEVELS)))
		changes["call_permission"] = call_permission
	if dnd is not None:
		changes["dnd"] = 1 if cint(dnd) else 0
	if message_waiting is not None:
		changes["message_waiting"] = 1 if cint(message_waiting) else 0
	if changes:
		frappe.db.set_value(pbx.EXTENSION, ext.name, changes)
		_log("phone_room", pbx.EXTENSION, ext.name, property,
		     f"Room {pbx._room_number(room)}: " + ", ".join(f"{k} {v}" for k, v in changes.items()))
	result = pbx.sync_room(property, room)
	return {"ok": bool(result and result.ok), "message": result.message if result else ""}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Extension", "handle_room_phones")
def resync_room(property: str, room: str) -> dict:
	_same_property("Room", room, property)
	result = pbx.sync_room(property, room)
	return {"ok": bool(result and result.ok), "message": result.message if result else ""}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Extension", "manage_phones")
def resync(property: str) -> dict:
	"""Give the phone system everything again."""
	out = pbx.resync(property)
	_log("phone_resync", pbx.SYSTEM, property, property, f"{out['applied']} applied, {len(out['failed'])} failed")
	return out


# --- wake-up calls -------------------------------------------------------------------------------

@frappe.whitelist()
@require_perm("Phone Extension", "view_phones")
def wakeups(property: str, view: str = "open", limit: int = 200) -> list:
	"""open: pending and calling, and failed ones nobody has handled; history: the rest."""
	fields = ["name", "reservation", "room", "extension", "guest_name", "wake_at", "repeat", "status", "attempts",
	          "max_attempts", "next_attempt_at", "last_attempt_at", "result_note", "alert", "source", "note",
	          "owner", "handled_by", "handled_at"]
	if view == "history":
		filters = {"property": property, "status": ("not in", pbx.OPEN_WAKEUP), "alert": 0}
		rows = frappe.get_all(pbx.WAKEUP, filters=filters, fields=fields, order_by="wake_at desc",
		                      limit=min(cint(limit) or 200, 500))
	else:
		rows = frappe.get_all(pbx.WAKEUP, filters={"property": property, "status": ("in", pbx.OPEN_WAKEUP)},
		                      fields=fields, order_by="next_attempt_at asc")
		rows = frappe.get_all(pbx.WAKEUP, filters={"property": property, "alert": 1}, fields=fields,
		                      order_by="wake_at asc") + rows
	for r in rows:
		r["room_number"] = pbx._room_number(r.room) if r.room else None
	return rows


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Extension", "handle_room_phones")
def add_wakeup(property: str, reservation: str, wake_at: str, repeat: str = "Once", note: str = "",
               source: str = "Desk") -> dict:
	"""Book a wake-up call for a stay at the property's own time."""
	res = frappe.db.get_value("Reservation", reservation, ["property", "status", "room", "guest_name",
	                                                     "check_out_date"], as_dict=True)
	if not res or res.property != property:
		frappe.throw(_("No such stay here."), frappe.DoesNotExistError)
	if res.status not in ("Checked In", "Confirmed"):
		frappe.throw(_("A wake-up call is for a stay that is in house or arriving."))
	when = get_datetime(wake_at)
	if when <= _now(property):
		frappe.throw(_("The wake-up time has passed."))
	if repeat not in REPEATS:
		frappe.throw(_("Repeat must be one of {0}.").format(", ".join(REPEATS)))
	doc = frappe.get_doc({
		"doctype": pbx.WAKEUP, "property": property, "reservation": reservation, "room": res.room,
		"guest_name": res.guest_name, "wake_at": when, "next_attempt_at": when, "repeat": repeat,
		"status": "Pending", "attempts": 0,
		"max_attempts": cint(pbx.setting(property, "phone_wakeup_attempts", 3)) or 3,
		"retry_minutes": cint(pbx.setting(property, "phone_wakeup_retry_minutes", 5)) or 5,
		"source": source if source in ("Desk", "Guest", "Phone", "API") else "Desk", "note": (note or "")[:200],
	}).insert(ignore_permissions=True)
	_log("phone_wakeup_set", pbx.WAKEUP, doc.name, property, f"{res.guest_name}: {when}{noted(note)}")
	return {"ok": True, "wakeup": doc.name}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Extension", "handle_room_phones")
def cancel_wakeup(property: str, wakeup: str) -> dict:
	_same_property(pbx.WAKEUP, wakeup, property)
	status = frappe.db.get_value(pbx.WAKEUP, wakeup, "status")
	if status not in pbx.OPEN_WAKEUP:
		frappe.throw(_("This wake-up call is already {0}.").format(_(status)))
	frappe.db.set_value(pbx.WAKEUP, wakeup, {"status": "Cancelled", "alert": 0,
	                                         "result_note": _("Cancelled by {0}.").format(frappe.session.user)})
	_log("phone_wakeup_cancel", pbx.WAKEUP, wakeup, property, "cancelled")
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Extension", "handle_room_phones")
def mark_handled(property: str, wakeup: str, note: str = "") -> dict:
	"""A missed wake-up call someone has dealt with (called or knocked)."""
	_same_property(pbx.WAKEUP, wakeup, property)
	frappe.db.set_value(pbx.WAKEUP, wakeup, {"alert": 0, "handled_by": frappe.session.user,
	                                         "handled_at": frappe.utils.now_datetime(),
	                                         "handled_note": (note or "")[:200]})
	_log("phone_wakeup_handled", pbx.WAKEUP, wakeup, property, note or "handled")
	return {"ok": True}


# --- calls and charges ---------------------------------------------------------------------------

def _calls(filters: dict, limit: int) -> list:
	full = _can(CALL, "settle_calls")
	rows = frappe.get_all(CALL, filters=filters, fields=[
		"name", "started_at", "extension", "room", "reservation", "guest_name", "direction", "digits", "zone",
		"rate", "line", "answered_seconds", "amount", "status", "status_note", "folio", "settled_by"],
		order_by="started_at desc", limit=limit)
	for r in rows:
		r["number"] = r.digits if full else masked(r.digits or "")
		r.pop("digits", None)
		r["room_number"] = pbx._room_number(r.room) if r.room else None
	return rows


@frappe.whitelist()
@require_perm("Phone Call", "view_calls")
def calls(property: str, status: str | None = None, room: str | None = None, date_from: str | None = None,
          date_to: str | None = None, limit: int = 300) -> list:
	"""The call log, newest first. Numbers show their last four digits
	hidden unless the user may settle calls."""
	filters = {"property": property}
	if status:
		filters["status"] = status
	if room:
		filters["room"] = room
	if date_from and date_to:
		filters["started_at"] = ("between", (date_from, f"{date_to} 23:59:59"))
	elif date_from:
		filters["started_at"] = (">=", date_from)
	return _calls(filters, min(cint(limit) or 300, 1000))


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Call", "settle_calls")
def settle_call(property: str, phone_call: str, action: str, note: str = "") -> dict:
	"""A call left waiting (its bill was closed) or failed: charge it - to
	the stay's open bill, or to an extra bill on the stay when the guest has
	left - or waive it. Either way with the decision's reason."""
	_same_property(CALL, phone_call, property)
	# one settle at a time: a second click waits here, then finds it posted
	frappe.db.get_value(CALL, phone_call, "name", for_update=True)
	call = frappe.get_doc(CALL, phone_call)
	if call.status not in ("Waiting", "Failed"):
		frappe.throw(_("This call is {0}; only a waiting or failed call can be settled.").format(_(call.status)))
	if action == "waive":
		if not (note or "").strip():
			frappe.throw(_("Say why the call is waived."))
		call.db_set({"status": "Waived", "status_note": note[:300], "settled_by": frappe.session.user})
		_log("phone_call_waive", CALL, call.name, property, note)
		return {"ok": True, "status": "Waived"}
	if action != "charge":
		frappe.throw(_("Action must be charge or waive."))
	status = frappe.db.get_value("Reservation", call.reservation, "status")
	if status == "Checked In":
		call.db_set("status", "To post")
		post_call(call.reload())
	else:
		_charge_after_departure(call)
	call.reload()
	call.db_set("settled_by", frappe.session.user)
	_log("phone_call_charge", CALL, call.name, property, f"{call.status} {call.amount} {note}".strip())
	return {"ok": call.status == "Posted", "status": call.status, "folio": call.folio,
	        "message": call.status_note}


def _charge_after_departure(call):
	from kamra.api import _check_charge_amount_and_tax, _post_folio_charge, _resolve_charge_gst
	from kamra.folio import split_folio
	from kamra.install import AGENT_EMAIL
	from kamra.pbx_api import _describe
	tax = flt(pbx.setting(call.property, "phone_tax_rate", 0))
	description = _describe(call.digits, call.answered_seconds)
	try:
		with act_as(AGENT_EMAIL):
			_check_charge_amount_and_tax(call.property, flt(call.amount), tax)
			folio = split_folio(call.reservation, "Extra")
			gst = _resolve_charge_gst(call.property, "Telephone", description, 0, tax)
			_post_folio_charge(folio, "Telephone", description, flt(call.amount), gst, reservation=call.reservation)
	except Exception as exc:
		frappe.log_error(title=f"Phone call {call.name} not charged after departure")
		call.db_set({"status": "Failed", "status_note": str(exc)[:400]})
		return
	call.db_set({"status": "Posted", "folio": folio, "status_note": _("Charged to an extra bill after departure.")})


# --- rates ---------------------------------------------------------------------------------------

RATE_FIELDS = ("label", "prefix", "zone", "line", "min_length", "max_length", "connection_fee", "initial_seconds",
               "initial_cost", "step_seconds", "step_price", "minimum_charge", "priority", "enabled")


@frappe.whitelist()
@require_perm("Phone Rate", "manage_rates")
def rates(property: str) -> dict:
	return {"rates": frappe.get_all(RATE, filters={"property": property}, fields=["name", *RATE_FIELDS],
	                                order_by="priority desc, prefix desc, label asc"), "zones": ZONES}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Rate", "manage_rates")
def save_rate(property: str, values, phone_rate: str | None = None) -> dict:
	values = frappe.parse_json(values) or {}
	if phone_rate:
		_same_property(RATE, phone_rate, property)
		doc = frappe.get_doc(RATE, phone_rate)
	else:
		doc = frappe.new_doc(RATE)
		doc.property = property
	doc.update({k: values[k] for k in RATE_FIELDS if k in values})
	if doc.prefix and not str(doc.prefix).isdigit():
		frappe.throw(_("A prefix is digits only, in the international form without + (44 for the UK)."))
	if doc.zone and doc.zone not in ZONES:
		frappe.throw(_("Zone must be one of {0}.").format(", ".join(ZONES)))
	doc.save(ignore_permissions=True)
	_log("phone_rate", RATE, doc.name, property, f"{doc.label}: saved")
	return {"ok": True, "phone_rate": doc.name}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Rate", "manage_rates")
def delete_rate(property: str, phone_rate: str) -> dict:
	_same_property(RATE, phone_rate, property)
	label = frappe.db.get_value(RATE, phone_rate, "label")
	if frappe.db.exists(CALL, {"rate": phone_rate}):
		frappe.db.set_value(RATE, phone_rate, "enabled", 0)
		_log("phone_rate", RATE, phone_rate, property, f"{label}: switched off (calls were priced with it)")
		return {"ok": True, "switched_off": True}
	frappe.delete_doc(RATE, phone_rate, ignore_permissions=True)
	_log("phone_rate", RATE, phone_rate, property, f"{label}: deleted")
	return {"ok": True, "switched_off": False}


@frappe.whitelist()
@require_perm("Phone Rate", "manage_rates")
def test_number(property: str, number: str, seconds: int = 60, line: str | None = None) -> dict:
	"""What a number is (zone, country), which rate it gets and what a call
	of `seconds` answered seconds costs."""
	return price_call(property, number, cint(seconds), line)


# --- extensions ----------------------------------------------------------------------------------

EXT_FIELDS = ("extension", "kind", "label", "room", "user", "enabled", "call_permission", "ring_strategy")


@frappe.whitelist()
@require_perm("Phone Extension", "view_phones")
def extensions(property: str) -> list:
	rows = frappe.get_all(pbx.EXTENSION, filters={"property": property}, fields=[
		"name", *EXT_FIELDS, "guest_name", "apply_ok", "apply_message", "last_applied_at"], order_by="extension asc")
	members = {}
	for m in frappe.get_all("Phone Extension Member", filters={"parenttype": pbx.EXTENSION,
	                                                         "parent": ("in", [r.name for r in rows] or [""])},
	                        fields=["parent", "extension"], order_by="idx asc"):
		members.setdefault(m.parent, []).append(m.extension)
	for r in rows:
		r["members"] = members.get(r.name, [])
		r["room_number"] = pbx._room_number(r.room) if r.room else None
	return rows


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Extension", "manage_phones")
def save_extension(property: str, values, phone_extension: str | None = None) -> dict:
	"""Make or change an extension. A room or staff extension gets a SIP
	password made by Kamra the first time."""
	values = frappe.parse_json(values) or {}
	if phone_extension:
		_same_property(pbx.EXTENSION, phone_extension, property)
		doc = frappe.get_doc(pbx.EXTENSION, phone_extension)
	else:
		doc = frappe.new_doc(pbx.EXTENSION)
		doc.property = property
	doc.update({k: values[k] for k in EXT_FIELDS if k in values})
	if "members" in values:
		doc.set("members", [{"extension": str(m)} for m in (values.get("members") or []) if str(m).strip()])
	if doc.room:
		_same_property("Room", doc.room, property)
	if doc.kind in ("Room", "Staff") and not doc.get_password("sip_password", raise_exception=False):
		doc.sip_password = secrets.token_urlsafe(18)
	doc.save(ignore_permissions=True)
	_log("phone_extension", pbx.EXTENSION, doc.name, property, f"{doc.kind} {doc.extension}: saved")
	return {"ok": True, "phone_extension": doc.name}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Extension", "manage_phones")
def room_extensions(property: str) -> dict:
	"""An extension for every room that has none: its number is the room
	number when that is digits only."""
	have = set(frappe.get_all(pbx.EXTENSION, filters={"property": property, "kind": "Room"}, pluck="room"))
	taken = set(frappe.get_all(pbx.EXTENSION, filters={"property": property}, pluck="extension"))
	made, skipped = [], []
	for room in frappe.get_all("Room", filters={"property": property}, fields=["name", "room_number"],
	                           order_by="room_number asc"):
		number = str(room.room_number or "").strip()
		if room.name in have:
			continue
		if not number.isdigit() or number in taken:
			skipped.append(number or room.name)
			continue
		doc = frappe.get_doc({"doctype": pbx.EXTENSION, "property": property, "extension": number,
		                      "kind": "Room", "room": room.name, "enabled": 1,
		                      "call_permission": pbx.VACANT, "sip_password": secrets.token_urlsafe(18)})
		doc.insert(ignore_permissions=True)
		taken.add(number)
		made.append(number)
	_log("phone_extension", pbx.SYSTEM, property, property, f"room extensions made: {len(made)}")
	return {"made": made, "skipped": skipped}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Extension", "manage_phones")
def delete_extension(property: str, phone_extension: str) -> dict:
	_same_property(pbx.EXTENSION, phone_extension, property)
	ext = frappe.get_doc(pbx.EXTENSION, phone_extension)
	if ext.kind == "Room" and ext.reservation:
		frappe.throw(_("Room {0} has a guest: switch its phone off after check-out.").format(ext.extension))
	result = pbx._call(property, "Remove extension", lambda a: a.remove_extension(property, ext.extension))
	frappe.delete_doc(pbx.EXTENSION, phone_extension, ignore_permissions=True)
	_log("phone_extension", pbx.EXTENSION, phone_extension, property, f"{ext.extension}: deleted")
	return {"ok": result.ok, "message": result.message}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Extension", "manage_phones")
def extension_secret(property: str, phone_extension: str, new: int = 0) -> dict:
	"""The SIP password, to set up a device (a new one first with new=1,
	which signs every device of the extension out). Logged."""
	_same_property(pbx.EXTENSION, phone_extension, property)
	doc = frappe.get_doc(pbx.EXTENSION, phone_extension)
	if doc.kind not in ("Room", "Staff"):
		frappe.throw(_("Only a room or staff extension has a password."))
	if cint(new) or not doc.get_password("sip_password", raise_exception=False):
		doc.sip_password = secrets.token_urlsafe(18)
		doc.save(ignore_permissions=True)
	_log("phone_secret", pbx.EXTENSION, doc.name, property, f"{doc.extension}: password {'renewed' if cint(new) else 'shown'}")
	return {"extension": doc.extension, "password": doc.get_password("sip_password")}


# --- emergency calls -----------------------------------------------------------------------------

@frappe.whitelist()
@require_perm("Phone Emergency Call", "view_emergencies")
def emergencies(property: str, open_only: int = 0, limit: int = 200) -> list:
	filters = {"property": property}
	if cint(open_only):
		filters["acknowledged_by"] = ("is", "not set")
	rows = frappe.get_all(EMERGENCY, filters=filters, fields=[
		"name", "started_at", "extension", "room", "reservation", "guest_name", "number", "acknowledged_by",
		"acknowledged_at", "note"], order_by="started_at desc", limit=min(cint(limit) or 200, 500))
	for r in rows:
		r["room_number"] = pbx._room_number(r.room) if r.room else None
	return rows


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Emergency Call", "view_emergencies")
def acknowledge(property: str, emergency_call: str, note: str = "") -> dict:
	_same_property(EMERGENCY, emergency_call, property)
	if frappe.db.get_value(EMERGENCY, emergency_call, "acknowledged_by"):
		return {"ok": True, "already": True}
	frappe.db.set_value(EMERGENCY, emergency_call, {"acknowledged_by": frappe.session.user,
	                                                 "acknowledged_at": frappe.utils.now_datetime(),
	                                                 "note": (note or "")[:300]})
	_log("phone_emergency_ack", EMERGENCY, emergency_call, property, note or "acknowledged")
	return {"ok": True, "already": False}


# --- the connection ------------------------------------------------------------------------------

SYSTEM_FIELDS = ("adapter", "enabled", "url", "username", "endpoint_options")
# where Kamra connects and what every phone is given: IT's (permlevel 1)
IT_FIELDS = ("url", "endpoint_options")


def _is_it() -> bool:
	return bool(set(IT_ADMIN) & set(frappe.get_roles()))


@frappe.whitelist()
@require_perm("Phone Extension", "manage_phones")
def phone_system(property: str) -> dict:
	name = frappe.db.get_value(pbx.SYSTEM, {"property": property}, "name")
	doc = frappe.get_doc(pbx.SYSTEM, name) if name else None
	adapters = [{"key": k, "label": c.label} for k, c in pbx.registered_adapters().items()]
	values = {k: doc.get(k) for k in (*SYSTEM_FIELDS, "last_sync_at", "last_sync_ok", "last_error")} if doc else {}
	values["has_password"] = bool(doc and doc.get_password("password", raise_exception=False))
	return {"system": values, "adapters": adapters, "exists": bool(doc), "can_change_connection": _is_it()}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Extension", "manage_phones")
def save_phone_system(property: str, values) -> dict:
	"""The property's phone system: which connector, its address and login.
	A blank password keeps the one stored. The address and the phone
	options are IT's (System Manager): Kamra connects there from its own
	server, and the options reach every phone."""
	values = frappe.parse_json(values) or {}
	name = frappe.db.get_value(pbx.SYSTEM, {"property": property}, "name")
	doc = frappe.get_doc(pbx.SYSTEM, name) if name else frappe.get_doc({"doctype": pbx.SYSTEM, "property": property})
	if not _is_it() and any(k in values and (values[k] or "") != (doc.get(k) or "") for k in IT_FIELDS):
		frappe.throw(_("Only IT (System Manager) can change the phone system's address and phone options."),
		             frappe.PermissionError)
	adapter = values.get("adapter", doc.adapter or pbx.DEFAULT_ADAPTER)
	if adapter not in pbx.registered_adapters():
		frappe.throw(_("Unknown phone system: {0}.").format(adapter))
	doc.update({k: values[k] for k in SYSTEM_FIELDS if k in values})
	if values.get("password"):
		doc.password = values["password"]
	doc.save(ignore_permissions=True)
	_log("phone_system", pbx.SYSTEM, doc.name, property, f"{doc.adapter}, enabled {doc.enabled}")
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Extension", "manage_phones")
def test_phone_system(property: str) -> dict:
	result = pbx._call(property, "Test", lambda a: a.health(property))
	return {"ok": result.ok, "message": result.message}


@frappe.whitelist()
@require_perm("Phone Extension", "view_phones")
def stays_in_house(property: str, query: str = "") -> list:
	"""In-house and arriving stays for the wake-up form's picker."""
	filters = {"property": property, "status": ("in", ("Checked In", "Confirmed"))}
	or_filters = {"guest_name": ("like", f"%{query}%"), "name": ("like", f"%{query}%")} if query else None
	rows = frappe.get_all("Reservation", filters=filters, or_filters=or_filters,
	                      fields=["name", "guest_name", "room", "status", "check_out_date"], limit=30,
	                      order_by="room asc")
	for r in rows:
		r["room_number"] = pbx._room_number(r.room) if r.room else None
	return rows
