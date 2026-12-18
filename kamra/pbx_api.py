"""What a phone system reports to Kamra (kamra.pbx). Called by the phone
system's service user - an API key for a user with only the PBX Integrator
role and access to the property - as the POS interface's (kamra.pos_interface):

    POST /api/method/kamra.pbx_api.call_finished   a finished call: priced, posted to the stay
    POST /api/method/kamra.pbx_api.wakeup_result   one wake-up attempt's result
    POST /api/method/kamra.pbx_api.emergency       an emergency number was dialled
    POST /api/method/kamra.pbx_api.set_dnd         do not disturb set or cleared at the room
    POST /api/method/kamra.pbx_api.resync_request  the phone system started: give it everything again

Every report is safe to send twice: a call is keyed by the phone system's
call id (Asterisk's linkedid), an emergency call by the same, a wake-up by
its own id.
"""

from __future__ import annotations

import hashlib

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, get_datetime

from kamra import pbx
from kamra.authz import act_as, require_perm

CALL = "Phone Call"
EMERGENCY = "Phone Emergency Call"
INTEGRATOR = "PBX Integrator"


def _name(prefix: str, property: str, key: str) -> str:
	return prefix + hashlib.sha256(f"{property}\n{key}".encode()).hexdigest()[:24]


def _extension(property: str, extension: str):
	return frappe.db.get_value(pbx.EXTENSION, {"property": property, "extension": str(extension or "")},
	                           ["name", "kind", "room", "reservation", "guest_name"], as_dict=True)


def _now(property: str):
	from kamra.no_show import property_now
	return property_now(property)


def stay_at(property: str, ext, started):
	"""The stay that was in the room when the call started: the one the
	extension holds, else the stay whose check-in and check-out bracket it."""
	if not ext or not ext.room:
		return None
	fields = ["name", "status", "room", "guest_name", "actual_check_in", "actual_check_out",
	          "room_charges_allowed"]
	if ext.reservation:
		res = frappe.db.get_value("Reservation", ext.reservation, fields, as_dict=True)
		if res and res.actual_check_in and get_datetime(res.actual_check_in) <= started:
			return res
	rows = frappe.get_all("Reservation", filters={
		"property": property, "room": ext.room, "status": ("in", ("Checked In", "Checked Out")),
		"actual_check_in": ("<=", started)}, fields=fields, order_by="actual_check_in desc", limit=3)
	for res in rows:
		if not res.actual_check_out or get_datetime(res.actual_check_out) >= started:
			return res
	return None


def _rates(property: str):
	from kamra.pbx_rates import Rate
	rows = frappe.get_all("Phone Rate", filters={"property": property, "enabled": 1}, fields=[
		"name", "label", "prefix", "zone", "line", "min_length", "max_length", "connection_fee",
		"initial_seconds", "initial_cost", "step_seconds", "step_price", "minimum_charge", "priority"])
	return [Rate(**{k: (r[k] if r[k] is not None else Rate.__dataclass_fields__[k].default) for k in r})
	        for r in rows]


def price_call(property: str, number: str, answered_seconds: int, line: str | None = None) -> dict:
	"""{digits, zone, rate, rate_label, amount} for a number and answered time."""
	from kamra.ledger import home_digits
	from kamra.pbx_rates import match, price, read_number
	from kamra.phone import region_for
	num = read_number(number, region_for(property))
	rate = match(_rates(property), num, line)
	amount = price(rate, answered_seconds, home_digits(property)) if rate else 0
	return {"digits": num.digits, "zone": num.zone, "country": num.country,
	        "rate": rate.name if rate else None, "rate_label": rate.label if rate else None,
	        "amount": flt(amount)}


def _describe(digits: str, seconds: int) -> str:
	mins, secs = divmod(max(cint(seconds), 0), 60)
	shown = f"+{digits}" if len(digits) > 8 else digits
	return f"Phone call {shown} ({mins}:{secs:02d})"


def post_call(call) -> None:
	"""Post a priced call to its stay, or leave it for a duty manager when
	the bill can't take it. Never raises: the call is recorded either way."""
	if call.status != "To post":
		return
	res = frappe.db.get_value("Reservation", call.reservation, ["status", "room_charges_allowed"], as_dict=True)
	blocked = res and res.room_charges_allowed is not None and not cint(res.room_charges_allowed)
	if not res or res.status != "Checked In" or blocked:
		why = (_("Room charges were blocked at check-in.") if blocked
		       else _("The guest's bill was closed when the call came in."))
		if pbx.setting(call.property, "phone_closed_bill", "Duty manager decides") == "Waive":
			call.db_set({"status": "Waived", "status_note": why + " " + _("Waived by the setting.")})
			return
		call.db_set({"status": "Waiting", "status_note": why})
		from kamra.notifications import record
		record(call.property, "phones", f"Call charge waiting for a decision: {call.amount} ({call.guest_name or ''})",
		       doctype=CALL, name=call.name, route="/phones/calls")
		return
	from kamra.api import post_stay_charge
	from kamra.install import AGENT_EMAIL
	tax = flt(pbx.setting(call.property, "phone_tax_rate", 0))
	try:
		with act_as(AGENT_EMAIL):
			out = post_stay_charge(call.reservation, "Telephone", _describe(call.digits, call.answered_seconds),
			                       flt(call.amount), gst_rate=tax)
	except Exception as exc:
		frappe.log_error(title=f"Phone call {call.name} not posted")
		call.db_set({"status": "Failed", "status_note": str(exc)[:400]})
		return
	call.db_set({"status": "Posted", "folio": out.get("folio"), "status_note": ""})


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Call", "report_events")
def call_finished(property: str, linkedid: str, extension: str, number: str, answered_seconds: int = 0,
                  started_at: str | None = None, line: str | None = None, direction: str = "Outgoing",
                  disposition: str = "") -> dict:
	"""A finished call. Outgoing answered calls from a room with a stay are
	priced and posted; the rest are recorded only."""
	linkedid = str(linkedid or "").strip()[:140]
	if not linkedid:
		frappe.throw(_("linkedid is required."))
	name = _name("PC-", property, linkedid)
	if frappe.db.exists(CALL, name):
		return _call_result(frappe.get_doc(CALL, name), duplicate=True)
	ext = _extension(property, extension)
	started = get_datetime(started_at) if started_at else _now(property)
	seconds = max(cint(answered_seconds), 0)
	stay = stay_at(property, ext, started) if ext and ext.kind == "Room" else None
	priced = price_call(property, number, seconds, line)
	outgoing = direction == "Outgoing"
	status, note = "Not charged", ""
	if not outgoing:
		note = _("Not an outgoing call.")
	elif not seconds:
		note = _("Not answered.")
	elif not stay:
		note = _("No guest in the room.") if ext and ext.kind == "Room" else _("Not a guest room.")
	elif not priced["rate"]:
		note = _("No rate for this number.")
	elif priced["amount"] <= 0:
		note = _("Free under its rate.")
	else:
		status = "To post"
	call = frappe.get_doc({
		"doctype": CALL, "name": name, "property": property, "linkedid": linkedid,
		"extension": str(extension or "")[:20], "room": ext.room if ext else None,
		"reservation": stay.name if stay else None, "guest_name": stay.guest_name if stay else None,
		"direction": direction if direction in ("Outgoing", "Incoming", "Internal") else "Outgoing",
		"digits": priced["digits"][:40], "zone": priced["zone"], "rate": priced["rate"], "line": (line or "")[:40],
		"started_at": started, "answered_seconds": seconds, "disposition": (disposition or "")[:40],
		"amount": priced["amount"] if status == "To post" else 0, "status": status, "status_note": note,
	})
	try:
		call.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		frappe.db.rollback()
		return _call_result(frappe.get_doc(CALL, name), duplicate=True)
	post_call(call)
	return _call_result(call.reload())


def _call_result(call, duplicate: bool = False) -> dict:
	return {"ok": True, "duplicate": duplicate, "call": call.name, "status": call.status,
	        "amount": flt(call.amount), "reservation": call.reservation, "folio": call.folio}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Call", "report_events")
def wakeup_result(property: str, wakeup: str, result: str, note: str = "") -> dict:
	"""One wake-up attempt: answered, busy, no_answer or failed."""
	if frappe.db.get_value(pbx.WAKEUP, wakeup, "property") != property:
		frappe.throw(_("No such wake-up call here."), frappe.DoesNotExistError)
	if result not in pbx.WAKEUP_RESULTS:
		frappe.throw(_("result must be one of {0}.").format(", ".join(pbx.WAKEUP_RESULTS)))
	w = pbx.record_result(wakeup, result, (note or "")[:300])
	return {"ok": True, "wakeup": w.name, "status": w.status}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Call", "report_events")
def emergency(property: str, extension: str, number: str, linkedid: str | None = None,
              started_at: str | None = None) -> dict:
	"""An emergency number was dialled. The phone system has already put
	the call through; this tells the staff, with the room and guest. A
	report sent again is the same alert: keyed by the call id (linkedid),
	else by the extension, number and the phone system's own start time;
	with neither, the same extension and number within two minutes is
	the same call."""
	key = str(linkedid or "").strip()
	if not key and started_at:
		key = f"{extension}-{number}-{started_at}"
	if not key:
		since = add_to_date(_now(property), minutes=-2)
		recent = frappe.db.get_value(EMERGENCY, {"property": property, "extension": str(extension or "")[:20],
		                                         "number": str(number or "")[:20], "started_at": (">=", since)},
		                             "name")
		if recent:
			return {"ok": True, "duplicate": True, "emergency": recent}
		key = f"{extension}-{number}-{frappe.generate_hash(length=12)}"
	name = _name("PE-", property, key)
	if frappe.db.exists(EMERGENCY, name):
		return {"ok": True, "duplicate": True, "emergency": name}
	ext = _extension(property, extension)
	started = get_datetime(started_at) if started_at else _now(property)
	stay = stay_at(property, ext, started) if ext and ext.kind == "Room" else None
	doc = frappe.get_doc({
		"doctype": EMERGENCY, "name": name, "property": property, "linkedid": key[:140],
		"extension": str(extension or "")[:20], "room": ext.room if ext else None,
		"reservation": stay.name if stay else None, "guest_name": stay.guest_name if stay else None,
		"number": str(number or "")[:20], "started_at": started,
	})
	try:
		doc.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		frappe.db.rollback()
		return {"ok": True, "duplicate": True, "emergency": name}
	from kamra.notifications import record, room_no
	where = f"room {room_no(doc.room)}" if doc.room else f"extension {doc.extension}"
	record(property, "phones", f"EMERGENCY call to {doc.number} from {where}", doctype=EMERGENCY, name=name,
	       route="/phones/emergency")
	from kamra.savings import log_action
	log_action("phone_emergency", EMERGENCY, name, property, rationale=f"{doc.number} from {where}", channel="Voice")
	return {"ok": True, "duplicate": False, "emergency": name}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Call", "report_events")
def set_dnd(property: str, extension: str, on: int = 1) -> dict:
	"""Do not disturb set (1) or cleared (0) at a room's phone."""
	ext = _extension(property, extension)
	if not ext or ext.kind != "Room" or not ext.reservation:
		frappe.throw(_("Extension {0} is not a room with a guest.").format(extension))
	frappe.db.set_value(pbx.EXTENSION, ext.name, "dnd", 1 if cint(on) else 0)
	pbx.enqueue_room(property, ext.room)
	return {"ok": True, "extension": str(extension), "dnd": 1 if cint(on) else 0}


@frappe.whitelist(methods=["POST"])
@require_perm("Phone Call", "report_events")
def resync_request(property: str) -> dict:
	"""The phone system has just started and lost what Kamra gave it: queue a
	resync (kamra.pbx.resync) so the rooms, departments and rules are back
	within a minute, without waiting for the ten-minute check."""
	if not frappe.db.exists(pbx.SYSTEM, {"property": property, "enabled": 1}):
		frappe.throw(_("No phone system is set up here."))
	frappe.enqueue("kamra.pbx.resync", queue="short", property=property, enqueue_after_commit=True,
	               job_id=f"kamra-pbx-resync-{property}", deduplicate=True)
	return {"ok": True, "queued": True}
