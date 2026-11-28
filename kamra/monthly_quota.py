# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import add_days, cint, getdate, now_datetime, nowdate

from kamra.authz import assert_property_access, require_perm

DOCTYPE = "Monthly Room Quota"


def _table_exists() -> bool:
	try:
		return bool(frappe.db.table_exists(DOCTYPE))
	except Exception:
		return False


def _covers(row, day) -> bool:
	return getdate(row["from_date"]) <= day < getdate(row["to_date"])


def quota_total_on_day(quotas, room_type: str, day) -> int:
	d = getdate(day)
	total = 0
	for q in quotas or []:
		if q.get("status", "Active") != "Active":
			continue
		if q.get("room_type") != room_type:
			continue
		if _covers(q, d):
			total += max(0, int(q.get("quota_rooms") or 0))
	return total


def assigned_monthly_on_day(blocks, rooms_by_name, room_type: str, day) -> int:
	d = getdate(day)
	assigned = set()
	for block in blocks or []:
		if block.get("block_status", "Active") != "Active":
			continue
		if not block.get("apartment_lease"):
			continue
		room = rooms_by_name.get(block.get("room"))
		if not room or room.get("room_type") != room_type:
			continue
		if _covers(block, d):
			assigned.add(block["room"])
	return len(assigned)


def unassigned_monthly_hold_on_day(quotas, blocks, rooms_by_name, room_type: str, day) -> int:
	quota = quota_total_on_day(quotas, room_type, day)
	if quota <= 0:
		return 0
	assigned = assigned_monthly_on_day(blocks, rooms_by_name, room_type, day)
	return max(0, quota - assigned)


def monthly_hold_by_night(property: str, room_type: str, dates) -> dict[str, int]:
	if not dates or not _table_exists():
		return {}
	start = min(getdate(d) for d in dates)
	end = add_days(max(getdate(d) for d in dates), 1)
	quotas = frappe.get_all(
		DOCTYPE,
		filters={
			"property": property,
			"room_type": room_type,
			"status": "Active",
			"from_date": ("<", str(end)),
			"to_date": (">", str(start)),
		},
		fields=["name", "room_type", "quota_rooms", "from_date", "to_date", "status"],
	)
	if not quotas:
		return {}
	rooms = frappe.get_all(
		"Room",
		filters={"property": property, "room_type": room_type},
		fields=["name", "room_type"],
	)
	rooms_by_name = {r["name"]: r for r in rooms}
	room_names = list(rooms_by_name.keys())
	blocks = []
	if room_names:
		blocks = frappe.get_all(
			"Room Block",
			filters={
				"property": property,
				"room": ("in", room_names),
				"block_status": "Active",
				"apartment_lease": ("is", "set"),
				"from_date": ("<", str(end)),
				"to_date": (">", str(start)),
			},
			fields=["name", "room", "from_date", "to_date", "block_status", "apartment_lease"],
		)
	out = {}
	for d in dates:
		hold = unassigned_monthly_hold_on_day(quotas, blocks, rooms_by_name, room_type, d)
		if hold:
			out[str(getdate(d))] = hold
	return out


def max_monthly_hold(property: str, room_type: str, check_in_date, check_out_date) -> int:
	start, end = getdate(check_in_date), getdate(check_out_date)
	if end <= start:
		end = add_days(start, 1)
	dates = []
	cur = start
	while cur < end:
		dates.append(cur)
		cur = add_days(cur, 1)
	holds = monthly_hold_by_night(property, room_type, dates)
	return max(holds.values(), default=0)


def assert_monthly_quota_inventory(doc):
	from kamra.occupancy import _capacity, _demand, _holds, _points, _refuse, _snapshot, lock_property

	assert_property_access(doc.property)
	lock_property(doc.property)
	start, end = getdate(doc.from_date), getdate(doc.to_date)
	if end <= start:
		_refuse("The quota 'To' date must be after its 'From' date.")
	state = _snapshot(doc.property, start, end)
	if doc.room_type not in state["types"]:
		_refuse("Select a room type at this property.")
	qname = doc.name or "__candidate_monthly_quota__"
	state["monthly_quotas"] = [q for q in state.get("monthly_quotas", []) if q.get("name") != qname]
	if doc.status == "Active" and int(doc.quota_rooms or 0) > 0:
		state["monthly_quotas"].append({
			"name": qname,
			"property": doc.property,
			"room_type": doc.room_type,
			"quota_rooms": int(doc.quota_rooms or 0),
			"from_date": str(start),
			"to_date": str(end),
			"status": "Active",
		})
	for day in _points(state, start, end)[:-1]:
		capacity = _capacity(state, doc.room_type, day)
		if capacity is None:
			continue
		hold = _holds(state, doc.room_type, day)
		mhold = unassigned_monthly_hold_on_day(
			state.get("monthly_quotas", []),
			state["blocks"],
			state["rooms"],
			doc.room_type,
			day,
		)
		if _demand(state, doc.room_type, day) + hold + mhold > capacity:
			_refuse(
				"Monthly quota exceeds available room capacity for this room type and date range."
			)


@frappe.whitelist()
@require_perm("Room", "view_tape")
def list_monthly_quotas(property: str, start_date: str | None = None,
                        end_date: str | None = None, active_only: int = 1):
	assert_property_access(property)
	if not _table_exists():
		return []
	filters = {"property": property}
	if cint(active_only):
		filters["status"] = "Active"
	if start_date and end_date:
		filters["from_date"] = ("<", str(getdate(end_date)))
		filters["to_date"] = (">", str(getdate(start_date)))
	rows = frappe.get_all(
		DOCTYPE,
		filters=filters,
		fields=["name", "property", "room_type", "quota_rooms", "from_date", "to_date", "status", "note"],
		order_by="from_date asc, creation asc",
	)
	rt_names = {
		rt.name: rt.room_type_name
		for rt in frappe.get_all("Room Type", filters={"property": property}, fields=["name", "room_type_name"])
	}
	for r in rows:
		r["room_type_name"] = rt_names.get(r["room_type"], r["room_type"])
		r["from_date"] = str(r["from_date"])
		r["to_date"] = str(r["to_date"])
	return rows


@frappe.whitelist(methods=["POST"])
@require_perm("Room Block", "manage_blocks")
def save_monthly_quota(property: str, room_type: str, quota_rooms: int,
                       from_date: str, to_date: str, note: str | None = None,
                       name: str | None = None):
	assert_property_access(property)
	qty = cint(quota_rooms)
	if qty < 0:
		frappe.throw(_("Quota rooms cannot be negative."))
	if name:
		doc = frappe.get_doc(DOCTYPE, name)
		assert_property_access(doc.property)
		doc.room_type = room_type
		doc.quota_rooms = qty
		doc.from_date = str(getdate(from_date))
		doc.to_date = str(getdate(to_date))
		doc.note = note or ""
		doc.status = "Active"
		doc.save()
	else:
		doc = frappe.get_doc({
			"doctype": DOCTYPE,
			"property": property,
			"room_type": room_type,
			"quota_rooms": qty,
			"from_date": str(getdate(from_date)),
			"to_date": str(getdate(to_date)),
			"status": "Active",
			"note": note or "",
		})
		doc.insert()
	return {
		"name": doc.name,
		"property": doc.property,
		"room_type": doc.room_type,
		"quota_rooms": int(doc.quota_rooms),
		"from_date": str(doc.from_date),
		"to_date": str(doc.to_date),
		"status": doc.status,
		"note": doc.note or "",
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Room Block", "manage_blocks")
def release_monthly_quota(name: str):
	doc = frappe.get_doc(DOCTYPE, name)
	assert_property_access(doc.property)
	doc.status = "Released"
	doc.released_by = frappe.session.user
	doc.released_on = now_datetime()
	doc.save()
	return {"ok": True, "name": doc.name, "status": doc.status}
