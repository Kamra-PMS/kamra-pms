"""Explicit channel room membership, independent of the closed quota pilot.

Legacy connections return ``None`` from read helpers. An explicit pool never
borrows rooms outside its persisted allocation. All decisions use the common
Property lock and current reads; the request owns commit/rollback.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta

import frappe
from frappe.utils import getdate, nowdate

from kamra.inventory_lock import lock_before_save
from kamra.occupancy import InventoryRefused, _consumed_rooms, _period, _snapshot
from kamra.reservation_state import LIVE_STATUSES


LEGACY = "Legacy Room Type"
EXPLICIT = "Explicit Daily Rooms"
ALLOCATION_DOCTYPE = "Channel Daily Room Allocation"
_TRUSTED = ContextVar("kamra_channel_pool_assignment", default=None)
_TOKEN = object()
_PROVENANCE = ("channel_allocation_connection", "channel_allocation_room_type")


def _refuse(message):
	frappe.throw(message, exc=InventoryRefused)


def _connection(conn):
	"""Ignore caller-supplied membership and load a persisted current policy."""
	name = conn if isinstance(conn, str) else conn.get("name")
	if not name:
		_refuse("A saved channel connection is required.")
	hint_row = frappe.db.get_value("Channel Manager Connection", name,
		["property", "inventory_scope"], as_dict=True)
	if not hint_row:
		_refuse("The channel connection does not exist.")
	# Callers on legacy connections retain the original nonlocking read path.
	# An explicit decision below is always reloaded after the Property lock.
	if _scope(hint_row) == LEGACY:
		return dict(hint_row, name=name)
	property = hint_row.get("property")
	hint = frappe._dict(doctype="Channel Manager Connection", name=name, property=property)
	lock_before_save(hint)
	rows = frappe.db.sql("""SELECT name, property, inventory_scope
		FROM `tabChannel Manager Connection` WHERE name=%s FOR UPDATE""", (name,), as_dict=True)
	if not rows or rows[0].get("property") != property:
		_refuse("The channel connection changed; reload before allocating rooms.")
	row = dict(rows[0])
	row["daily_room_allocations"] = frappe.db.sql("""SELECT room_type, room
		FROM `tabChannel Daily Room Allocation`
		WHERE parent=%s AND parenttype='Channel Manager Connection'
		  AND parentfield='daily_room_allocations' ORDER BY name FOR UPDATE""", (name,), as_dict=True)
	return row


def _scope(conn):
	scope = conn.get("inventory_scope") or LEGACY
	if scope not in (LEGACY, EXPLICIT):
		_refuse("Unknown channel inventory scope.")
	return scope


def _leased_rooms(property, names):
	if not names:
		return set()
	leased = set()
	if frappe.db.exists("DocType", "Apartment Lease"):
		leased.update(r["room"] for r in frappe.db.sql("""SELECT room FROM `tabApartment Lease`
			WHERE property=%s AND room IN %s AND status IN ('Active','Handover Pending')
			ORDER BY name FOR UPDATE""", (property, tuple(names)), as_dict=True))
	if frappe.db.exists("DocType", "Room Block") and frappe.db.has_column("Room Block", "apartment_lease"):
		leased.update(r["room"] for r in frappe.db.sql("""SELECT room FROM `tabRoom Block`
			WHERE property=%s AND room IN %s AND block_status='Active'
			  AND COALESCE(apartment_lease,'')!='' ORDER BY name FOR UPDATE""",
			(property, tuple(names)), as_dict=True))
	return leased


def _validated_members(conn, *, check_leases=False):
	if _scope(conn) == LEGACY:
		return None
	property = conn.get("property")
	rows = conn.get("daily_room_allocations") or []
	if not rows:
		_refuse("Explicit Daily Rooms requires at least one allocated room.")
	members, seen = {}, set()
	for row in rows:
		room, room_type = row.get("room"), row.get("room_type")
		if not room or not room_type or room in seen:
			_refuse("Channel allocations require unique rooms and a room type for each room.")
		seen.add(room)
		rt = frappe.db.get_value("Room Type", room_type,
			["property", "disabled", "room_category", "overbooking_pct"], as_dict=True, for_update=True)
		r = frappe.db.get_value("Room", room,
			["property", "room_type", "rental_mode"], as_dict=True, for_update=True)
		if not rt or rt.get("property") != property or rt.get("disabled"):
			_refuse("The allocated room type must be enabled at this property.")
		if not r or r.get("property") != property or r.get("room_type") != room_type:
			_refuse("Every allocated room must belong to this property's mapped room type.")
		if r.get("rental_mode") != "Daily":
			_refuse("Only rooms explicitly classified Daily can enter a channel allocation.")
		if rt.get("room_category") == "Villa" or float(rt.get("overbooking_pct") or 0) != 0:
			_refuse("Explicit channel allocations do not support villas or overbooking.")
		members.setdefault(room_type, []).append(room)
	other = frappe.db.sql("""SELECT a.room FROM `tabChannel Daily Room Allocation` a
		INNER JOIN `tabChannel Manager Connection` c ON c.name=a.parent
		WHERE a.room IN %s AND a.parent!=%s AND a.parenttype='Channel Manager Connection'
		  AND a.parentfield='daily_room_allocations' AND c.inventory_scope='Explicit Daily Rooms'
		ORDER BY a.parent, a.name FOR UPDATE""", (tuple(sorted(seen)), conn.get("name") or ""), as_dict=True)
	if other:
		_refuse("A physical room cannot belong to two independent channel allocations, even while a connection is off.")
	if check_leases and _leased_rooms(property, sorted(seen)):
		_refuse("A room with an active or future Apartment lease or pending handover cannot enter a daily channel allocation.")
	return {rt: sorted(names) for rt, names in members.items()}


def _safe_state(state):
	if float(state.get("overbooking_pct") or 0) != 0:
		_refuse("Explicit channel allocations do not support property overbooking.")
	if any(rt.get("room_category") == "Villa" for rt in state["types"].values()):
		_refuse("Explicit channel allocations do not support villa competition.")
	if any(unit.get("unit_kind") != "individual" for unit in state["units"].values()):
		_refuse("Explicit channel allocations support individual sellable units only.")
	for unit in state["units"].values():
		links = [r for r in state["links"] if r.get("parent") == unit["name"]]
		if len(links) != 1 or links[0].get("room") not in state["rooms"]:
			_refuse("An individual sellable unit must have exactly one valid room.")
		if state["rooms"][links[0]["room"]].get("room_type") != unit.get("room_type"):
			_refuse("An individual sellable unit must match its physical room type.")
	if state["groups"] or state["group_blocks"]:
		_refuse("Explicit channel allocations do not support overlapping group blocks.")


def validate_connection_pool(doc):
	"""Validate pending configuration; persistent helpers never use this payload."""
	lock_before_save(doc)
	members = _validated_members(doc, check_leases=True)
	if members is None:
		return
	property = doc.get("property")
	mappings = frappe.db.sql("""SELECT room_type FROM `tabChannel Room Mapping`
		WHERE connection=%s ORDER BY name FOR UPDATE""", (doc.get("name") or "",), as_dict=True)
	if set(members) - {row.get("room_type") for row in mappings}:
		_refuse("Every allocated room type requires an existing channel room mapping.")
	state = _snapshot(property, getdate(nowdate()), getdate("9999-12-31"))
	_safe_state(state)
	return members


def daily_members(conn, rt):
	current = _connection(conn)
	members = _validated_members(current)
	if members is None:
		return None
	if rt not in members:
		_refuse("This room type has no explicit daily channel allocation.")
	return members[rt]


def selected_types(conn):
	members = _validated_members(_connection(conn))
	return None if members is None else set(members)


def _interval(check_in, check_out):
	try:
		if not check_in or not check_out:
			raise ValueError
		start, end = getdate(check_in), getdate(check_out)
		if end < start:
			raise ValueError
		if end == start:
			end = start + timedelta(days=1)
	except (ValueError, TypeError, OverflowError):
		_refuse("A valid channel allocation stay interval is required.")
	return start, end


def _available(state, members, rt, start, end, exclude_res=None):
	"""Stable whole-stay candidates with conservative roomless demand debit."""
	_safe_state(state)
	free = {name for name in members if name in state["rooms"]
		and state["rooms"][name].get("housekeeping_status") != "Out of Order"}
	for block in state["blocks"]:
		lo, hi = _period(block, "from_date", "to_date")
		if block.get("block_status") == "Active" and lo < end and hi > start:
			free.discard(block["room"])
	rows = []
	for booking in state["bookings"]:
		if booking.get("name") == exclude_res or booking.get("status") not in LIVE_STATUSES:
			continue
		lo, hi = _period(booking, reservation=True, actual_occupancy=True)
		if lo < end and hi > start:
			rows.append((booking, lo, hi))
			free.difference_update(_consumed_rooms(state, booking))
	# Reserve enough capacity for every same-type roomless stay even if its
	# channel/purpose is unknown. Never assume it belongs outside this pool.
	points = {start, end}
	for _, lo, hi in rows:
		points.update((max(start, lo), min(end, hi)))
	roomless = max((sum(1 for row, lo, hi in rows
		if row.get("room_type") == rt and not row.get("room")
		and not _consumed_rooms(state, row) and lo <= day < hi)
		for day in sorted(points)[:-1]), default=0)
	ordered = sorted(free)
	return ordered[:max(0, len(ordered) - roomless)]


def pool_free_rooms(conn, rt, ci, co, exclude_res=None):
	current = _connection(conn)
	members = _validated_members(current)
	if members is None:
		return None
	if rt not in members:
		_refuse("This room type has no explicit daily channel allocation.")
	start, end = _interval(ci, co)
	state = _snapshot(current["property"], start, end)
	return _available(state, members[rt], rt, start, end, exclude_res)


def pool_availability(conn, rt, day):
	start, end = _interval(day, day)
	rooms = pool_free_rooms(conn, rt, start, end)
	return None if rooms is None else len(rooms)


def assign_pool_room(conn, rt, ci, co, exclude_res=None):
	rooms = pool_free_rooms(conn, rt, ci, co, exclude_res=exclude_res)
	if rooms is None:
		return None
	if not rooms:
		_refuse("No allocated daily room is free for the complete channel stay.")
	return rooms[0]


@contextmanager
def trusted_pool_assignment(doc):
	"""Internal inbound authority; a JSON flags value cannot reproduce identity."""
	token = _TRUSTED.set((doc, _TOKEN))
	try:
		yield
	finally:
		_TRUSTED.reset(token)


def _trusted(doc):
	value = _TRUSTED.get()
	return value is not None and value[0] is doc and value[1] is _TOKEN


def validate_reservation_pool(doc, method=None):
	old = doc.get_doc_before_save()
	connection, room_type = (doc.get(k) for k in _PROVENANCE)
	previous = tuple(old.get(k) for k in _PROVENANCE) if old else (None, None)
	if any(previous) and (connection, room_type) != previous:
		_refuse("Channel room allocation provenance is immutable.")
	if bool(connection) != bool(room_type):
		_refuse("Channel room allocation provenance must include connection and room type.")
	if connection and not any(previous) and not _trusted(doc):
		_refuse("Only the channel inbound workflow may set room allocation provenance.")
	current = None
	if connection:
		# Refuse a foreign dependency before acquiring a second property's
		# lock while this reservation's Property/document are already locked.
		if frappe.db.get_value("Channel Manager Connection", connection, "property") != doc.get("property"):
			_refuse("The reservation's channel allocation must belong to this property.")
		current = _connection(connection)
		if current.get("property") != doc.get("property") or _scope(current) != EXPLICIT:
			_refuse("The reservation's channel allocation must remain explicit at this property.")
		if room_type != doc.get("room_type") or doc.get("inventory_purpose") not in (None, "", "Nightly"):
			_refuse("A channel allocation cannot change room type or become Resident inventory.")
	if doc.get("status") not in LIVE_STATUSES:
		return
	# Explicit Monthly classification is never a caller-controlled Resident
	# escape hatch. Existing unchanged assignments can finish their lifecycle.
	if doc.get("room"):
		mode = frappe.db.get_value("Room", doc.get("room"), "rental_mode", for_update=True)
		if mode == "Monthly" and not (old and old.get("status") in LIVE_STATUSES
			and old.get("room") == doc.get("room")
			and old.get("check_in_date") == doc.get("check_in_date")
			and old.get("check_out_date") == doc.get("check_out_date")):
			_refuse("Monthly rooms cannot receive new daily reservations; use Apartment leases.")
	if not connection:
		return
	if not doc.get("room"):
		_refuse("An inventory-holding channel stay requires an allocated physical room.")
	members = _validated_members(current)
	if doc.get("room") not in (members or {}).get(room_type, []):
		_refuse("The assigned room must remain a member of its daily channel allocation.")
	# Continuing/reducing an already-held assignment consumes no new capacity.
	# New unassigned demand must not retroactively evict an accepted stay.
	if old and old.get("status") in LIVE_STATUSES and old.get("room") == doc.get("room"):
		before = _interval(old.get("check_in_date"), old.get("check_out_date"))
		after = _interval(doc.get("check_in_date"), doc.get("check_out_date"))
		if before[0] <= after[0] and after[1] <= before[1]:
			return
	rooms = pool_free_rooms(connection, room_type, doc.get("check_in_date"),
		doc.get("check_out_date"), exclude_res=doc.get("name"))
	if doc.get("room") not in (rooms or []):
		_refuse("The assigned room is not free in this reservation's daily channel allocation.")


def _room_allocations(room):
	return frappe.db.sql("""SELECT a.parent, c.property, a.room_type FROM `tabChannel Daily Room Allocation` a
		INNER JOIN `tabChannel Manager Connection` c ON c.name=a.parent
		WHERE a.room=%s AND a.parenttype='Channel Manager Connection'
		  AND a.parentfield='daily_room_allocations' ORDER BY a.parent, a.name FOR UPDATE""",
		(room,), as_dict=True)


def validate_room_pool_change(doc, method=None):
	mode = doc.get("rental_mode") or "Unspecified"
	if mode not in ("Unspecified", "Daily", "Monthly"):
		_refuse("Unknown room rental mode.")
	old = doc.get_doc_before_save()
	keys = ("property", "room_type", "rental_mode")
	changed = not old or any((old.get(k) or ("Unspecified" if k == "rental_mode" else None))
		!= (doc.get(k) or ("Unspecified" if k == "rental_mode" else None)) for k in keys)
	if not changed:
		return
	lock_before_save(doc)
	if frappe.db.get_value("Room Type", doc.get("room_type"), "property", for_update=True) != doc.get("property"):
		_refuse("The room type must belong to the room's property.")
	if doc.get("name") and _room_allocations(doc.get("name")):
		_refuse("An allocated channel room cannot change property, room type or rental mode, even while its connection is off.")
	if old and any(old.get(key) != doc.get(key) for key in ("property", "room_type")):
		# The old/new Property locks are already held. An occupied physical
		# room cannot escape its old property's lease/block by being reparented.
		room = doc.get("name")
		occupied = frappe.db.sql("""SELECT name FROM `tabRoom Block`
			WHERE room=%s AND block_status='Active' ORDER BY name FOR UPDATE""", (room,), as_dict=True)
		if frappe.db.exists("DocType", "Apartment Lease"):
			occupied += frappe.db.sql("""SELECT name FROM `tabApartment Lease`
				WHERE room=%s AND status IN ('Active','Handover Pending')
				ORDER BY name FOR UPDATE""", (room,), as_dict=True)
		occupied += frappe.db.sql("""SELECT name FROM `tabReservation` WHERE room=%s
			AND status IN ('Confirmed','Checked In','Held','Pending Payment')
			ORDER BY name FOR UPDATE""", (room,), as_dict=True)
		if occupied:
			_refuse("A room with an active block, Apartment lease or live reservation cannot change property or room type.")
	if old and mode == "Monthly" and (old.get("rental_mode") or "Unspecified") != "Monthly":
		rows = frappe.db.sql("""SELECT name FROM `tabReservation` WHERE room=%s
			AND status IN ('Confirmed','Checked In','Held','Pending Payment')
			AND (check_out_date>%s OR status='Checked In') ORDER BY name FOR UPDATE""",
			(doc.get("name"), nowdate()), as_dict=True)
		if rows:
			_refuse("A room holding a live daily reservation cannot be reclassified Monthly.")


def validate_apartment_pool_change(doc, method=None):
	old = doc.get_doc_before_save()
	if old and old.get("room") == doc.get("room"):
		return
	lock_before_save(doc)
	if doc.get("room") and _room_allocations(doc.get("room")):
		_refuse("A room allocated for channel daily sale cannot receive an Apartment lease or room move.")


def guard_allocated_room_identity(doc, *args, **kwargs):
	"""Renaming/deleting selected physical inventory requires removing its allocation first."""
	lock_before_save(doc)
	if doc.get("name") and _room_allocations(doc.get("name")):
		_refuse("An allocated channel room cannot be deleted, renamed or merged.")
