"""Physical-room preference for a new confirmed Beds24 stay.

Selection and insert share the Property inventory lock and transaction. This
only chooses a room; the normal Reservation validators still admit the sale.
"""

import frappe
from frappe.utils import getdate

from kamra.occupancy import _consumed_rooms, _critical_units, _period, _snapshot, lock_property
from kamra.reservation_state import LIVE_STATUSES
from kamra.turnover import READY_STATUSES


def _calendar(property, rooms, start):
	"""Current reads of neighbouring stays/blocks; no arbitrary date horizon."""
	params = {"property": property, "rooms": tuple(sorted(rooms)), "start": str(start)}
	blocks = frappe.db.sql(
		"""SELECT b.name, b.room, b.from_date, b.to_date, b.apartment_lease, l.status AS lease_status
		   FROM `tabRoom Block` b LEFT JOIN `tabApartment Lease` l ON l.name = b.apartment_lease
		   WHERE b.property = %(property)s AND b.room IN %(rooms)s AND b.block_status = 'Active'
		   ORDER BY b.name FOR UPDATE""",
		params,
		as_dict=True,
	)
	bookings = frappe.db.sql(
		"""SELECT name, room, status, check_in_date, check_out_date FROM `tabReservation`
		   WHERE property = %(property)s AND room IN %(rooms)s
		     AND (status IN ('Confirmed', 'Checked In', 'Held', 'Pending Payment')
		        OR (status = 'Checked Out' AND check_out_date <= %(start)s))
		   ORDER BY name FOR UPDATE""",
		params,
		as_dict=True,
	)
	periods = {room: [] for room in rooms}
	for row in bookings:
		periods[row.room].append(_period(row, reservation=True, actual_occupancy=True))
	for row in blocks:
		periods[row.room].append(_period(row, "from_date", "to_date"))
	return periods


def _score(room, periods, start, end):
	before = max((hi for _, hi in periods if hi <= start), default=None)
	after = min((lo for lo, _ in periods if lo >= end), default=None)
	gaps = ((start - before).days if before else None, (after - end).days if after else None)
	# Ready first, then the tightest bounded calendar window. An open side
	# ranks after a bounded one; equal windows prefer fewer residual gaps.
	return (
		room.get("housekeeping_status") not in READY_STATUSES,
		sum(gap is None for gap in gaps),
		sum(gap or 0 for gap in gaps),
		sum(gap != 0 for gap in gaps),
		room["name"],
	)


def best_fit_room(doc):
	"""Choose a full-stay room, or retain the existing unassigned fallback.

	Dirty rooms are eligible, with readiness a preference only. Composite /
	whole-property listings retain their existing unassigned footprint: one
	physical-room assignment must never shrink the inventory they consume.
	"""
	lock_property(doc.property)
	if frappe.db.get_value("Room Type", doc.room_type, "property", for_update=True) != doc.property:
		frappe.throw("The room type must belong to this property.", frappe.PermissionError)
	start, end = getdate(doc.check_in_date), getdate(doc.check_out_date)
	state = _snapshot(doc.property, start, end)
	if _critical_units(state, doc.room_type):
		return None
	rooms = {
		name: room
		for name, room in state["rooms"].items()
		if room["room_type"] == doc.room_type and room.get("housekeeping_status") != "Out of Order"
	}
	for block in state["blocks"]:
		lo, hi = _period(block, "from_date", "to_date")
		if lo < end and hi > start:
			rooms.pop(block["room"], None)
	for booking in state["bookings"]:
		lo, hi = _period(booking, reservation=True, actual_occupancy=True)
		if booking["status"] in LIVE_STATUSES and lo < end and hi > start:
			for room in _consumed_rooms(state, booking):
				rooms.pop(room, None)
	from kamra.nightly_quota import eligible_rooms, enabled

	if enabled(doc.property):
		eligible = eligible_rooms(doc.property, doc.room_type, doc.check_in_date, doc.check_out_date)
		rooms = {name: room for name, room in rooms.items() if name in eligible}
	if not rooms:
		return None
	calendar = _calendar(doc.property, rooms, start)
	# Re-check the calendar, including a checked-in guest's overdue departure.
	free = [
		room for name, room in rooms.items() if not any(lo < end and hi > start for lo, hi in calendar[name])
	]
	return (
		min(free, key=lambda room: _score(room, calendar[room["name"]], start, end))["name"] if free else None
	)
