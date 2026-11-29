"""Write-time inventory guards using current reads and interval breakpoints.

Every writer first locks the same Property row. Capacity is checked only where
an occupancy/count can change, including open-ended Apartment blocks: no date
range is silently truncated or expanded into millions of nightly queries.
"""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import getdate, nowdate

from kamra.authz import assert_property_access
from kamra.reservation_state import LIVE_STATUSES


class InventoryRefused(frappe.ValidationError):
	pass


def _refuse(message):
	frappe.throw(_(message), title=_("Inventory unavailable"), exc=InventoryRefused)


def lock_property(property):
	from kamra.kamra.doctype.reservation.reservation import lock_property_for_inventory
	assert_property_access(property)
	lock_property_for_inventory(property)


def _period(row, start="check_in_date", end="check_out_date", *, reservation=False, actual_occupancy=False):
	lo, hi = getdate(row[start]), getdate(row[end])
	if reservation:
		try:
			hi = max(hi, lo + timedelta(days=1))
			if actual_occupancy and row.get("status") == "Checked In":
				hi = max(hi, getdate(nowdate()) + timedelta(days=1))
		except OverflowError:
			_refuse("The occupied night exceeds the supported calendar range.")
	elif row.get("apartment_lease") and row.get("lease_status") == "Active":
		today = getdate(nowdate())
		if lo <= today:
			try:
				hi = max(hi, today + timedelta(days=1))
			except OverflowError:
				_refuse("The occupied night exceeds the supported calendar range.")
	return lo, hi


def _covers(row, day, start="check_in_date", end="check_out_date", *, reservation=False):
	lo, hi = _period(row, start, end, reservation=reservation)
	return lo <= day < hi


def _nightly(value):
	if not value:
		return {}
	try:
		value = frappe.parse_json(value) if isinstance(value, str) else value
		if not isinstance(value, dict):
			raise ValueError
		result = {}
		for day, count in value.items():
			if isinstance(count, bool) or int(count) != float(count) or int(count) < 0:
				raise ValueError
			result[str(getdate(day))] = int(count)
		return result
	except (ValueError, TypeError, OverflowError):
		_refuse("A group block has invalid nightly counts; correct the block before changing inventory.")


def _snapshot(property, start, end):
	"""All data that influences a decision is re-read after the Property lock."""
	params = {"property": property, "start": str(start), "end": str(end), "today": nowdate()}
	prop = frappe.db.sql(
		"SELECT name, overbooking_pct FROM `tabProperty` WHERE name = %(property)s FOR UPDATE",
		params, as_dict=True,
	)
	if not prop:
		_refuse("Property not found.")
	types = frappe.db.sql(
		"""SELECT name, property, room_category, overbooking_pct FROM `tabRoom Type`
		   WHERE property = %(property)s ORDER BY name FOR UPDATE""", params, as_dict=True)
	rooms = frappe.db.sql(
		"""SELECT name, property, room_type, housekeeping_status FROM `tabRoom`
		   WHERE property = %(property)s ORDER BY name FOR UPDATE""", params, as_dict=True)
	if getattr(frappe.db, "table_exists", None) and frappe.db.table_exists("Apartment Lease"):
		blocks = frappe.db.sql(
			"""SELECT b.name, b.property, b.room, b.from_date, b.to_date, b.block_status,
			          b.apartment_lease, l.status AS lease_status
			   FROM `tabRoom Block` b
			   LEFT JOIN `tabApartment Lease` l ON l.name = b.apartment_lease
			   WHERE b.property = %(property)s AND b.block_status = 'Active'
			     AND b.from_date < %(end)s
			     AND GREATEST(b.to_date,
			           CASE WHEN l.status = 'Active' AND b.from_date <= %(today)s
			                THEN DATE_ADD(%(today)s, INTERVAL 1 DAY)
			                ELSE b.to_date END) > %(start)s
			   ORDER BY b.name FOR UPDATE""",
			params, as_dict=True)
	else:
		blocks = frappe.db.sql(
			"""SELECT name, property, room, from_date, to_date, block_status, apartment_lease FROM `tabRoom Block`
			   WHERE property = %(property)s AND block_status = 'Active'
			     AND from_date < %(end)s AND to_date > %(start)s ORDER BY name FOR UPDATE""",
			params, as_dict=True)
	bookings = frappe.db.sql(
		"""SELECT name, property, room_type, room, sellable_unit, group_booking,
		          status, check_in_date, check_out_date FROM `tabReservation`
		   WHERE property = %(property)s
		     AND status IN ('Confirmed','Checked In','Held','Pending Payment','Checked Out')
		     AND check_in_date < %(end)s
		     AND GREATEST(check_out_date, DATE_ADD(check_in_date, INTERVAL 1 DAY),
		           CASE WHEN status = 'Checked In' THEN DATE_ADD(%(today)s, INTERVAL 1 DAY)
		                ELSE check_out_date END) > %(start)s ORDER BY name FOR UPDATE""",
		params, as_dict=True)
	groups = frappe.db.sql(
		"""SELECT name, property, status, check_in_date, check_out_date, cutoff_date, released_on
		   FROM `tabGroup Booking` WHERE property = %(property)s
		     AND status = 'Confirmed' AND check_in_date < %(end)s
		     AND GREATEST(check_out_date, DATE_ADD(check_in_date, INTERVAL 1 DAY)) > %(start)s
		   ORDER BY name FOR UPDATE""", params, as_dict=True)
	group_blocks = frappe.db.sql(
		"""SELECT b.name, b.parent, b.room_type, b.rooms_blocked, b.nightly_counts
		   FROM `tabGroup Room Block` b INNER JOIN `tabGroup Booking` g ON g.name = b.parent
		   WHERE g.property = %(property)s AND g.status = 'Confirmed'
		     AND g.check_in_date < %(end)s
		     AND GREATEST(g.check_out_date, DATE_ADD(g.check_in_date, INTERVAL 1 DAY)) > %(start)s
		   ORDER BY b.name FOR UPDATE""", params, as_dict=True)
	units, links = [], []
	if frappe.db.exists("DocType", "Sellable Unit"):
		units = frappe.db.sql(
			"""SELECT name, property, room_type, unit_kind, competition_group
			   FROM `tabSellable Unit` WHERE property = %(property)s AND is_active = 1
			   ORDER BY name FOR UPDATE""", params, as_dict=True)
		links = frappe.db.sql(
			"""SELECT l.parent, l.room, r.property AS room_property FROM `tabSellable Unit Room` l
			   INNER JOIN `tabSellable Unit` u ON u.name = l.parent
			   LEFT JOIN `tabRoom` r ON r.name = l.room
			   WHERE u.property = %(property)s AND u.is_active = 1 ORDER BY l.name FOR UPDATE""",
			params, as_dict=True)
	if any(link.room_property != property for link in links):
		_refuse("A sellable unit contains a room at another property; correct the unit setup.")
	monthly_quotas = []
	if getattr(frappe.db, "table_exists", None) and frappe.db.table_exists("Monthly Room Quota"):
		monthly_quotas = frappe.db.sql(
			"""SELECT name, property, room_type, quota_rooms, from_date, to_date, status
			   FROM `tabMonthly Room Quota` WHERE property = %(property)s AND status = 'Active'
			     AND from_date < %(end)s AND to_date > %(start)s ORDER BY name FOR UPDATE""",
			params, as_dict=True)
	return {
		"property": property, "overbooking_pct": prop[0].overbooking_pct,
		"types": {row.name: row for row in types}, "rooms": {row.name: row for row in rooms},
		"blocks": blocks, "bookings": bookings, "groups": groups, "group_blocks": group_blocks,
		"units": {row.name: row for row in units}, "links": links,
		"monthly_quotas": monthly_quotas,
	}


def _unit_rooms(state, unit):
	explicit = {row.room for row in state["links"] if row.parent == unit["name"]}
	if explicit:
		return explicit
	if unit["unit_kind"] == "whole_property":
		siblings = {u["name"] for u in state["units"].values()
			if u["competition_group"] == unit["competition_group"] and u["unit_kind"] != "whole_property"}
		member_rooms = {row.room for row in state["links"] if row.parent in siblings}
		if member_rooms:
			return member_rooms
		return _implicit_rooms(state, unit["room_type"]) or set(state["rooms"])
	return set()


def _implicit_rooms(state, room_type):
	own = {name for name, row in state["rooms"].items() if row["room_type"] == room_type}
	if own:
		return own
	if state["types"].get(room_type, {}).get("room_category") == "Villa":
		return {name for name, row in state["rooms"].items()
			if state["types"].get(row["room_type"], {}).get("room_category") != "Villa"}
	return set()


def _critical_units(state, room_type):
	return [u for u in state["units"].values()
		if u["room_type"] == room_type and u["unit_kind"] in ("whole_property", "composite")]


def _consumed_rooms(state, booking):
	selected = booking.get("sellable_unit")
	if selected:
		unit = state["units"].get(selected)
		if not unit or unit["room_type"] != booking["room_type"]:
			_refuse("The selected sellable unit must be active and belong to this property's room type.")
		return _unit_rooms(state, unit) | ({booking["room"]} if booking.get("room") else set())
	if booking.get("room"):
		return {booking["room"]}
	units = _critical_units(state, booking["room_type"])
	if units:
		# An unassigned composite cannot silently borrow another listing's rooms.
		return set().union(*(_unit_rooms(state, u) for u in units))
	if not any(row["room_type"] == booking["room_type"] for row in state["rooms"].values()):
		return _implicit_rooms(state, booking["room_type"])
	return set()


def _points(state, start, end, extra=()):
	points = {start, end, *extra}
	for row in state["bookings"]:
		points.update(_period(row, reservation=True))
	for row in state["blocks"]:
		points.update(_period(row, "from_date", "to_date"))
	for row in state.get("monthly_quotas") or []:
		points.update(_period(row, "from_date", "to_date"))
	for row in state["groups"]:
		points.update(_period(row, reservation=True))
	for row in state["group_blocks"]:
		for day in _nightly(row.get("nightly_counts")):
			value = getdate(day)
			points.add(value)
			if value < getdate("9999-12-31"):
				points.add(value + timedelta(days=1))
	return sorted(point for point in points if start <= point <= end)


def _active_groups(state, day, for_group=None):
	today = getdate(nowdate())
	for group in state["groups"]:
		if (group["status"] != "Confirmed" or group.get("released_on")
				or group["name"] == for_group or not _covers(group, day, reservation=True)):
			continue
		if group.get("cutoff_date") and getdate(group["cutoff_date"]) < today:
			continue
		yield group


def _holds(state, room_type, day, for_group=None):
	total = 0
	for group in _active_groups(state, day, for_group):
		for block in state["group_blocks"]:
			if block["parent"] != group["name"] or block["room_type"] != room_type:
				continue
			held = _nightly(block.get("nightly_counts")).get(str(day), int(block.get("rooms_blocked") or 0))
			picked = sum(1 for row in state["bookings"]
				if row.get("group_booking") == group["name"] and row["room_type"] == room_type
				and _covers(row, day, reservation=True))
			total += max(0, held - picked)
	return total


def _monthly_holds(state, room_type, day):
	quotas = state.get("monthly_quotas") or []
	if not quotas:
		return 0
	from kamra.monthly_quota import unassigned_monthly_hold_on_day
	return unassigned_monthly_hold_on_day(quotas, state["blocks"], state["rooms"], room_type, day)


def _capacity(state, room_type, day, *, exclude=None, blocked=True):
	"""Physical capacity after blocks/OOO and another listing's room consumption."""
	unavailable = set()
	out_of_order = set()
	if blocked:
		out_of_order = {name for name, room in state["rooms"].items()
			if room.get("housekeeping_status") == "Out of Order"}
		unavailable.update(row["room"] for row in state["blocks"]
			if _covers(row, day, "from_date", "to_date"))
	for row in state["bookings"]:
		if (row["name"] != exclude and row["status"] in LIVE_STATUSES and row["room_type"] != room_type
				and _covers(row, day, reservation=True)):
			unavailable.update(_consumed_rooms(state, row))
	# An unpicked entire-place/composite group also owns its member-room pool.
	for rt in state["types"]:
		if rt != room_type and _holds(state, rt, day):
			units = _critical_units(state, rt)
			if units:
				unavailable.update(set().union(*(_unit_rooms(state, u) for u in units)))
			elif not any(r["room_type"] == rt for r in state["rooms"].values()):
				unavailable.update(_implicit_rooms(state, rt))
	units = _critical_units(state, room_type)
	if units:
		available = 0
		for unit in units:
			footprint = _unit_rooms(state, unit)
			implicit_villa = (unit["unit_kind"] == "whole_property"
				and state["types"].get(room_type, {}).get("room_category") == "Villa"
				and not any(row["room_type"] == room_type for row in state["rooms"].values())
				and not any(link.parent == unit["name"] for link in state["links"]))
			if implicit_villa:
				# The legacy villa fallback occupies only operational member rooms.
				# Explicit Room Blocks still veto the whole listing, including leases.
				available += bool(footprint - out_of_order) and not (footprint & unavailable)
			else:
				available += bool(footprint) and not (footprint & (unavailable | out_of_order))
		return available
	own = {name for name, row in state["rooms"].items() if row["room_type"] == room_type}
	if own:
		return len(own - (unavailable | out_of_order))
	implicit = _implicit_rooms(state, room_type)
	return int(bool(implicit - out_of_order) and not (implicit & unavailable)) if implicit else None


def _demand(state, room_type, day, exclude=None):
	return sum(1 for row in state["bookings"]
		if row["name"] != exclude and row["room_type"] == room_type and row["status"] in LIVE_STATUSES
		and _covers(row, day, reservation=True))


def _scope_doc(doc, *, lock=True):
	assert_property_access(doc.property)
	old = doc.get_doc_before_save()
	if old and old.property != doc.property:
		assert_property_access(old.property)
		_refuse("An inventory record cannot be moved to another property.")
	if lock:
		lock_property(doc.property)


def assert_reservation_inventory(doc):
	if doc.status not in LIVE_STATUSES:
		_scope_doc(doc, lock=False)
		return
	_scope_doc(doc)
	frappe.db.get_value("Room Type", doc.room_type, "name", for_update=True)
	start, end = _period({"check_in_date": doc.check_in_date, "check_out_date": doc.check_out_date,
		"status": doc.status}, reservation=True)
	state = _snapshot(doc.property, start, end)
	rt = state["types"].get(doc.room_type)
	if not rt:
		_refuse("The room type must belong to this property.")
	if doc.room and (doc.room not in state["rooms"] or state["rooms"][doc.room]["room_type"] != doc.room_type):
		_refuse("The assigned room must belong to this property's room type.")
	old = doc.get_doc_before_save()
	if (doc.room and state["rooms"][doc.room].get("housekeeping_status") == "Out of Order"
			and not (old and old.status in LIVE_STATUSES and old.room == doc.room)):
		_refuse("An out-of-order room cannot receive a new room assignment.")
	candidate = {"room": doc.room, "room_type": doc.room_type, "sellable_unit": doc.get("sellable_unit")}
	footprint = _consumed_rooms(state, candidate)
	for block in state["blocks"]:
		if block["room"] in footprint:
			_refuse("The selected room or sellable unit is held by an active Room Block.")
	for row in state["bookings"]:
		if row["name"] != doc.name and row["status"] in LIVE_STATUSES:
			row_start, row_end = _period(row, reservation=True)
			if row_start < end and row_end > start and footprint and footprint & _consumed_rooms(state, row):
				_refuse("This room or sellable unit overlaps another live reservation.")
	old_period = None
	if old and old.status in LIVE_STATUSES and old.room_type == doc.room_type:
		old_period = _period({"check_in_date": old.check_in_date, "check_out_date": old.check_out_date,
			"status": old.status}, reservation=True)
	extra = old_period or ()
	for day in _points(state, start, end, extra=extra)[:-1]:
		already_held = old_period and old_period[0] <= day < old_period[1]
		capacity = _capacity(state, doc.room_type, day, exclude=doc.name, blocked=not already_held)
		if capacity is None:
			continue  # preserve setup-time unassigned bookings before inventory exists
		pct = float(rt.get("overbooking_pct") or state["overbooking_pct"] or 0)
		if _critical_units(state, doc.room_type) or not any(
			r["room_type"] == doc.room_type for r in state["rooms"].values()
		):
			pct = 0  # one exclusive composite / entire-place unit cannot be sold twice
		limit = int(capacity * (1 + pct / 100))
		hold = _holds(state, doc.room_type, day, doc.group_booking)
		mhold = _monthly_holds(state, doc.room_type, day)
		if _demand(state, doc.room_type, day, doc.name) + hold + mhold + 1 > limit:
			if mhold:
				_refuse("The room type has no remaining capacity: rooms are reserved under a flexible monthly quota.")
			if hold:
				_refuse("The room type has no remaining capacity: rooms are held for group blocks until their cutoff.")
			if not already_held and capacity < (_capacity(state, doc.room_type, day,
					exclude=doc.name, blocked=False) or 0):
				_refuse("The room type has no remaining sellable capacity: rooms are out of order or blocked.")
			_refuse("The room type has no remaining capacity after active room and group blocks.")


def assert_room_block_inventory(doc, extra_blocks=None):
	_scope_doc(doc)
	start, end = getdate(doc.from_date), getdate(doc.to_date)
	state = _snapshot(doc.property, start, end)
	if any(row.get("property", doc.property) != doc.property or row["room"] not in state["rooms"]
			for row in extra_blocks or []):
		_refuse("Every preview block must belong to this property.")
	state["blocks"].extend(dict(row) for row in extra_blocks or []
		if row.get("block_status", "Active") == "Active"
		and getdate(row["from_date"]) < getdate(doc.to_date)
		and getdate(row["to_date"]) > getdate(doc.from_date))
	room = state["rooms"].get(doc.room)
	if not room or room["room_type"] not in state["types"]:
		_refuse("Select a room and room type at this property.")
	if doc.block_status != "Active":
		return
	for row in state["blocks"]:
		if row["name"] != doc.name and row["room"] == doc.room:
			_refuse("The room already has an overlapping active Room Block.")
	for row in state["bookings"]:
		row_start, row_end = _period(row, reservation=True, actual_occupancy=True)
		if (row["status"] in LIVE_STATUSES and row_start < end and row_end > start
				and doc.room in _consumed_rooms(state, row)):
			_refuse("The room is already booked by a live reservation or entire-place booking.")
	state["blocks"] = [row for row in state["blocks"] if row["name"] != doc.name]
	state["blocks"].append({"name": doc.name, "room": doc.room, "from_date": doc.from_date,
		"to_date": doc.to_date, "block_status": "Active", "apartment_lease": doc.get("apartment_lease")})
	impacted = {room["room_type"]}
	for rt in state["types"]:
		units = _critical_units(state, rt)
		if (units and any(doc.room in _unit_rooms(state, unit) for unit in units)
				or not units and doc.room in _implicit_rooms(state, rt)):
			impacted.add(rt)
	for day in _points(state, start, end)[:-1]:
		for rt in impacted:
			capacity = _capacity(state, rt, day)
			if capacity is not None and _demand(state, rt, day) + _holds(state, rt, day) + _monthly_holds(state, rt, day) > capacity:
				_refuse("This room block would displace existing reservations, monthly quotas, or confirmed group holds.")


def assert_group_inventory(doc):
	_scope_doc(doc)
	if doc.status != "Confirmed" or doc.get("released_on"):
		return
	start, end = getdate(doc.check_in_date), getdate(doc.check_out_date)
	if end < start:
		_refuse("Group check-out cannot precede check-in.")
	try:
		end = max(end, start + timedelta(days=1))
	except OverflowError:
		_refuse("The group night exceeds the supported calendar range.")
	state = _snapshot(doc.property, start, end)
	group_name = doc.name or "__candidate_group__"
	state["groups"] = [row for row in state["groups"] if row["name"] != group_name]
	group = {field: doc.get(field) for field in (
		"name", "property", "status", "check_in_date", "check_out_date", "cutoff_date", "released_on")}
	group["name"] = group_name
	state["groups"].append(group)
	state["group_blocks"] = [row for row in state["group_blocks"] if row["parent"] != group_name]
	seen = set()
	for block in doc.blocks:
		if block.room_type not in state["types"] or block.room_type in seen:
			_refuse("Each group room type must belong to this property and occur only once.")
		if int(block.rooms_blocked or 0) < 0:
			_refuse("Group room counts cannot be negative.")
		seen.add(block.room_type)
		state["group_blocks"].append({"parent": group_name, "room_type": block.room_type,
			"rooms_blocked": block.rooms_blocked, "nightly_counts": block.get("nightly_counts")})
	for day in _points(state, start, end)[:-1]:
		for rt in seen:
			capacity = _capacity(state, rt, day)
			if capacity is not None and _demand(state, rt, day) + _holds(state, rt, day) + _monthly_holds(state, rt, day) > capacity:
				_refuse("The group would consume rooms already reserved, held for monthly quota, or blocked.")
