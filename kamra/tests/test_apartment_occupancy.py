"""Synthetic tests for actual inventory controllers; no database or network.

Current-read timing is simulated at the Property-lock boundary. These tests do
not claim to prove MariaDB transaction isolation; opt-in site tests live in
test_apartment.py and cover the same document hooks against a disposable site.
"""

import copy
import importlib.util
import json
import sys
import types
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch


class Refused(Exception):
	pass


class Denied(Refused):
	pass


class Row(dict):
	def __getattr__(self, name):
		return self.get(name)


class Document:
	def __init__(self, **values):
		self.__dict__.update(values)
		self.flags = Row()

	def __getattr__(self, key):
		return None

	def get(self, key):
		return self.__dict__.get(key)

	def get_doc_before_save(self):
		return self.get("_old")


class Store:
	def __init__(self):
		self.property = Row(name="P", overbooking_pct=0)
		self.types = [Row(name="RT", property="P", room_category="Room", overbooking_pct=0)]
		self.rooms = [Row(name="101", property="P", room_type="RT", housekeeping_status="Ready")]
		self.blocks, self.bookings, self.groups, self.group_blocks, self.units, self.links = [], [], [], [], [], []
		self.events = []
		self.on_lock = None
		self.snapshots = {}
		self.scope = {"P"}

	def lock(self, prop):
		self.events.append(("lock", prop))
		if self.on_lock:
			fn, self.on_lock = self.on_lock, None
			fn()

	def allowed(self, prop):
		if prop not in self.scope:
			raise Denied("Property denied")

	def get_value(self, dt, name, fields, as_dict=False, for_update=False):
		self.events.append(("get", dt, name, for_update))
		rows = {"Property": [self.property], "Room": self.rooms, "Room Type": self.types,
			"Room Block": self.blocks, "Reservation": self.bookings}[dt]
		row = next((row for row in rows if row["name"] == name), None)
		if not row:
			return None
		if isinstance(fields, str):
			return row.get(fields)
		values = Row({field: row.get(field) for field in fields})
		return values if as_dict else tuple(values.values())

	def sql(self, sql, params, as_dict=False):
		assert "FOR UPDATE" in sql, "Inventory decision used a stale/plain read"
		assert "%(property)s" in sql, "Unscoped inventory SQL"
		assert self.events and any(event[0] == "lock" for event in self.events), "Read before Property lock"
		self.events.append(("sql", sql))
		prop = params["property"]
		start, end = date.fromisoformat(params["start"]), date.fromisoformat(params["end"])
		def overlap(row, a, b, reservation=False):
			lo, hi = date.fromisoformat(str(row[a])), date.fromisoformat(str(row[b]))
			if reservation:
				hi = max(hi, lo + timedelta(days=1))
				if row.get("status") == "Checked In":
					hi = max(hi, date(2027, 1, 2))
			return lo < end and hi > start
		if "FROM `tabProperty`" in sql:
			rows = [self.property] if prop == self.property.name else []
		elif "FROM `tabRoom Type`" in sql:
			rows = [r for r in self.types if r.property == prop]
		elif "FROM `tabRoom Block`" in sql:
			rows = [r for r in self.blocks if r.property == prop and r.block_status == "Active"
				and (overlap(r, "from_date", "to_date") or (
					r.get("apartment_lease") and r.get("lease_status") == "Active"
					and date.fromisoformat(str(r["from_date"])) <= date(2027, 1, 1)
					and date.fromisoformat(str(r["from_date"])) < end
					and date(2027, 1, 2) > start))]
		elif "FROM `tabRoom`" in sql:
			rows = [r for r in self.rooms if r.property == prop]
		elif "FROM `tabReservation`" in sql:
			rows = [r for r in self.bookings if r.property == prop
				and r.status in ("Confirmed", "Checked In", "Held", "Pending Payment", "Checked Out")
				and overlap(r, "check_in_date", "check_out_date", True)]
		elif "FROM `tabGroup Room Block`" in sql:
			names = {r.name for r in self.groups if r.property == prop and r.status == "Confirmed"
				and overlap(r, "check_in_date", "check_out_date", True)}
			rows = [r for r in self.group_blocks if r.parent in names]
		elif "FROM `tabGroup Booking`" in sql:
			rows = [r for r in self.groups if r.property == prop and r.status == "Confirmed"
				and overlap(r, "check_in_date", "check_out_date", True)]
		elif "FROM `tabSellable Unit Room`" in sql:
			names = {u.name for u in self.units if u.property == prop}
			rows = [r for r in self.links if r.parent in names]
		elif "FROM `tabSellable Unit`" in sql:
			rows = [r for r in self.units if r.property == prop]
		else:
			raise AssertionError(sql)
		return copy.deepcopy(rows)

	def exists(self, dt, name):
		return dt == "DocType" and name == "Sellable Unit" and bool(self.units)

	def savepoint(self, point):
		self.snapshots[point] = copy.deepcopy(self.bookings)

	def rollback(self, *, save_point):
		self.bookings = self.snapshots[save_point]
		self.events.append(("rollback", save_point))

	def commit(self):
		self.events.append(("synthetic_commit",))

	def get_doc(self, dt, name, **kwargs):
		assert dt == "Reservation"
		row = copy.deepcopy(next(row for row in self.bookings if row.name == name))
		store = self
		class Stay(Document):
			def save(self, **kwargs):
				store.api.assert_reservation_inventory(self)
				store.bookings = [r for r in store.bookings if r.name != self.name]
				store.bookings.append(Row({k: v for k, v in self.__dict__.items() if not k.startswith("_") and k != "flags"}))
		return Stay(**row, _old=copy.deepcopy(row))


class OccupancyTests(unittest.TestCase):
	def setUp(self):
		self.store = Store()
		self.action = False
		frappe = types.ModuleType("frappe")
		frappe.db = self.store
		frappe.ValidationError = Refused
		frappe.PermissionError = Denied
		frappe._ = lambda value: value
		frappe.parse_json = json.loads
		frappe.get_doc = self.store.get_doc
		frappe.whitelist = lambda **kw: lambda fn: fn
		def throw(message, *args, exc=None, **kwargs):
			raise (exc or (args[0] if args else Refused))(message)
		frappe.throw = throw
		utils = types.ModuleType("frappe.utils")
		utils.getdate = lambda value=None: value if type(value) is date else date.fromisoformat(str(value or "2027-01-01"))
		utils.nowdate = lambda: "2027-01-01"
		utils.today = utils.nowdate
		utils.now_datetime = lambda: datetime(2027, 1, 1)
		utils.date_diff = lambda end, start: (utils.getdate(end) - utils.getdate(start)).days
		utils.add_days = lambda value, n: utils.getdate(value) + timedelta(days=n)
		utils.cint = lambda value: int(value or 0)
		utils.flt = lambda value, *args: float(value or 0)
		utils.formatdate = str
		authz = types.ModuleType("kamra.authz")
		authz.assert_property_access = self.store.allowed
		authz.require_perm = lambda *a, **kw: lambda fn: fn
		model = types.ModuleType("frappe.model.document")
		model.Document = Document
		locker = types.ModuleType("kamra.kamra.doctype.reservation.reservation")
		locker.lock_property_for_inventory = self.store.lock
		apartment = types.ModuleType("kamra.apartment")
		apartment.apartment_action_allowed = lambda doc: self.action
		preview = types.ModuleType("kamra.api")
		preview.available_rooms = lambda *a, **kw: [Row(name="101")]
		log = types.ModuleType("kamra.savings")
		log.log_action = lambda *a, **kw: None
		self.modules = patch.dict(sys.modules, {
			"frappe": frappe, "frappe.utils": utils, "frappe.model.document": model,
			"kamra.authz": authz, "kamra.kamra.doctype.reservation.reservation": locker,
			"kamra.apartment": apartment, "kamra.api": preview, "kamra.savings": log,
		})
		self.modules.start()
		self.addCleanup(self.modules.stop)
		self.api = self.load("occupancy.py")
		self.module_patch = patch.dict(sys.modules, {"kamra.occupancy": self.api})
		self.module_patch.start()
		self.addCleanup(self.module_patch.stop)
		self.store.api = self.api
		self.block_class = self.load("kamra/doctype/room_block/room_block.py").RoomBlock
		self.reservation_module = self.load("kamra/doctype/reservation/reservation.py")
		self.reservation_class = self.reservation_module.Reservation
		self.group_class = self.load("kamra/doctype/group_booking/group_booking.py").GroupBooking

	def load(self, path):
		spec = importlib.util.spec_from_file_location("_synthetic_" + path.replace("/", "_").replace(".", "_"),
			Path(__file__).parents[1] / path)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
		return module

	def booking(self, **values):
		data = dict(name="BOOK", property="P", room_type="RT", room=None, sellable_unit=None,
			group_booking=None, status="Confirmed", check_in_date="2028-06-01", check_out_date="2028-06-02")
		data.update(values)
		return Row(data)

	def block(self, **values):
		data = dict(name="BLOCK", property="P", room="101", from_date="2027-01-01",
			to_date="9999-12-31", block_status="Active", apartment_lease=None)
		data.update(values)
		return Row(data)

	def doc(self, values, cls=Document):
		return cls(**dict(values))

	def second_room(self):
		self.store.rooms.append(Row(name="102", property="P", room_type="RT", housekeeping_status="Ready"))

	def group(self, **changes):
		data = dict(name="GROUP", property="P", status="Confirmed", check_in_date="2028-06-01",
			check_out_date="2028-06-02", cutoff_date="2028-05-01", released_on=None)
		data.update(changes)
		return Row(data)

	def villa(self):
		self.store.types.append(Row(name="VILLA", property="P", room_category="Villa", overbooking_pct=0))

	def unit(self, name, kind, rt, rooms, group="shared"):
		self.store.units.append(Row(name=name, property="P", room_type=rt, unit_kind=kind, competition_group=group))
		self.store.links.extend(Row(parent=name, room=room, room_property="P") for room in rooms)

	def test_block_sees_all_four_live_statuses(self):
		for status in ("Confirmed", "Checked In", "Held", "Pending Payment"):
			with self.subTest(status=status):
				self.store.bookings = [self.booking(room="101", status=status)]
				with self.assertRaisesRegex(self.api.InventoryRefused, "already booked"):
					self.doc(self.block(), self.block_class).validate()

	def test_owner_facing_block_refusal_does_not_reveal_guest_identity(self):
		self.store.bookings = [self.booking(room="101", guest_name="Private Synthetic Guest")]
		with self.assertRaisesRegex(self.api.InventoryRefused, "already booked") as caught:
			self.doc(self.block(), self.block_class).validate()
		self.assertNotIn("Private Synthetic Guest", str(caught.exception))

	def test_released_blocks_and_non_inventory_bookings_do_not_hold(self):
		self.store.blocks = [self.block(block_status="Released")]
		self.api.assert_reservation_inventory(self.doc(self.booking(room="101")))
		self.store.bookings = [self.booking(room="101", status="Requested")]
		self.doc(self.block(), self.block_class).validate()

	def test_assigned_booking_blocked_even_when_other_type_capacity_remains(self):
		self.second_room()
		self.store.blocks = [self.block()]
		with self.assertRaises(self.api.InventoryRefused):
			self.doc(self.booking(room="101"), self.reservation_class).validate_type_capacity()
		self.doc(self.booking(room="102"), self.reservation_class).validate_type_capacity()

	def test_unassigned_booking_refused_after_night_366(self):
		self.store.blocks = [self.block()]
		with self.assertRaises(self.api.InventoryRefused):
			self.api.assert_reservation_inventory(self.doc(self.booking()))

	def test_move_cleaning_hold_blocks_old_and_current_unit_until_specific_release(self):
		self.second_room()
		self.store.blocks = [self.block(name="VACATED", room="101"), self.block(name="CURRENT", room="102")]
		for room in ("101", "102", None):
			with self.subTest(room=room), self.assertRaises(self.api.InventoryRefused):
				self.api.assert_reservation_inventory(self.doc(self.booking(room=room,
					check_in_date="9000-01-01", check_out_date="9000-01-02")))
		self.store.blocks[0]["to_date"] = "2027-03-02"  # authorized old-unit readiness only
		self.api.assert_reservation_inventory(self.doc(self.booking(room="101")))
		with self.assertRaises(self.api.InventoryRefused):
			self.api.assert_reservation_inventory(self.doc(self.booking(room="102")))

	def test_block_must_preserve_unassigned_capacity(self):
		self.store.bookings = [self.booking()]
		with self.assertRaises(self.api.InventoryRefused):
			self.doc(self.block(), self.block_class).validate()
		self.second_room()
		self.doc(self.block(), self.block_class).validate()

	def test_overlapping_blocks_refused_but_adjacency_allowed(self):
		self.store.blocks = [self.block(name="OLD", from_date="2027-01-01", to_date="2027-02-01")]
		with self.assertRaises(self.api.InventoryRefused):
			self.doc(self.block(from_date="2027-01-31"), self.block_class).validate()
		self.doc(self.block(from_date="2027-02-01"), self.block_class).validate()

	def test_updating_block_excludes_itself(self):
		block = self.block()
		self.store.blocks = [block]
		self.doc(dict(block, _old=copy.deepcopy(block)), self.block_class).validate()

	def test_zero_night_booking_consumes_arrival_night(self):
		self.store.blocks = [self.block(from_date="2028-06-01", to_date="2028-06-02")]
		with self.assertRaises(self.api.InventoryRefused):
			self.api.assert_reservation_inventory(self.doc(self.booking(check_out_date="2028-06-01")))
		self.api.assert_reservation_inventory(self.doc(self.booking(check_in_date="2028-06-02", check_out_date="2028-06-03")))

	def test_day_use_beyond_calendar_range_is_explicit_inventory_refusal(self):
		with self.assertRaisesRegex(self.api.InventoryRefused, "calendar range"):
			self.api._period(self.booking(check_in_date="9999-12-31", check_out_date="9999-12-31"), reservation=True)

	def test_property_scope_and_cross_property_room_refused(self):
		with self.assertRaises(Denied):
			self.api.assert_reservation_inventory(self.doc(self.booking(property="Q")))
		with self.assertRaises(Denied):
			self.doc(self.block(room="Q101"), self.block_class).validate()
		with self.assertRaises(Refused):
			self.doc(self.booking(property="Q", _old=self.booking()), self.reservation_class).validate_room_belongs_to_type()

	def test_group_hold_prevents_last_room_block(self):
		self.store.groups = [self.group()]
		self.store.group_blocks = [Row(parent="GROUP", room_type="RT", rooms_blocked=1, nightly_counts=None)]
		with self.assertRaises(self.api.InventoryRefused):
			self.doc(self.block(), self.block_class).validate()

	def test_expired_or_released_group_does_not_hold(self):
		self.store.groups = [self.group(cutoff_date="2026-12-31")]
		self.store.group_blocks = [Row(parent="GROUP", room_type="RT", rooms_blocked=1, nightly_counts=None)]
		self.doc(self.block(), self.block_class).validate()
		self.store.groups = [self.group(released_on="2027-01-01")]
		self.doc(self.block(), self.block_class).validate()

	def test_picked_group_room_is_not_counted_twice(self):
		self.second_room()
		self.store.groups = [self.group()]
		self.store.group_blocks = [Row(parent="GROUP", room_type="RT", rooms_blocked=1, nightly_counts=None)]
		self.store.bookings = [self.booking(group_booking="GROUP")]
		self.doc(self.block(), self.block_class).validate()

	def test_group_confirmation_cannot_take_lease_blocked_unit(self):
		self.store.blocks = [self.block()]
		doc = self.doc(dict(self.group(), blocks=[Row(room_type="RT", rooms_blocked=1, nightly_counts=None, block_rate=0)]), self.group_class)
		with self.assertRaises(self.api.InventoryRefused):
			doc.validate()

	def test_day_use_group_hold_consumes_its_arrival_day(self):
		self.store.groups = [self.group(check_out_date="2028-06-01")]
		self.store.group_blocks = [Row(parent="GROUP", room_type="RT", rooms_blocked=1, nightly_counts=None)]
		with self.assertRaises(self.api.InventoryRefused):
			self.doc(self.block(), self.block_class).validate()

	def test_new_assignment_cannot_move_into_out_of_order_room(self):
		self.second_room()
		self.store.rooms[0]["housekeeping_status"] = "Out of Order"
		old = self.booking(room="102")
		self.store.bookings = [old]
		with self.assertRaises(self.api.InventoryRefused):
			self.api.assert_reservation_inventory(self.doc(dict(old, room="101", _old=old)))

	def test_group_nightly_counts_are_checked_at_actual_boundary(self):
		self.second_room()
		self.store.bookings = [self.booking()]
		self.store.groups = [self.group(check_in_date="2028-01-01", check_out_date="2029-01-01")]
		self.store.group_blocks = [Row(parent="GROUP", room_type="RT", rooms_blocked=0,
			nightly_counts=json.dumps({"2028-06-01": 1}))]
		with self.assertRaises(self.api.InventoryRefused):
			self.doc(self.block(), self.block_class).validate()

	def test_open_ended_guard_uses_bounded_queries_and_breakpoints(self):
		self.store.bookings = [self.booking(check_in_date="9000-01-01", check_out_date="9000-01-02")]
		self.second_room()
		self.doc(self.block(), self.block_class).validate()
		queries = [event for event in self.store.events if event[0] == "sql"]
		self.assertLessEqual(len(queries), 9)
		state = self.api._snapshot("P", date(2027, 1, 1), date(9999, 12, 31))
		self.assertEqual(len(self.api._points(state, date(2027, 1, 1), date(9999, 12, 31))), 4)

	def test_reservation_committed_while_block_waits_is_seen(self):
		self.store.on_lock = lambda: self.store.bookings.append(self.booking(room="101"))
		with self.assertRaises(self.api.InventoryRefused):
			self.doc(self.block(), self.block_class).validate()
		events = self.store.events
		self.assertEqual(events[0], ("lock", "P"))
		self.assertTrue(all("FOR UPDATE" in event[1] for event in events if event[0] == "sql"))

	def test_block_committed_while_booking_waits_is_seen(self):
		self.store.on_lock = lambda: self.store.blocks.append(self.block())
		with self.assertRaises(self.api.InventoryRefused):
			self.doc(self.booking(), self.reservation_class).validate_type_capacity()

	def test_departure_day_can_be_booked_but_actual_occupant_prevents_room_block(self):
		self.store.bookings = [self.booking(name="DEPARTING", room="101", status="Checked In",
			check_in_date="2026-12-31", check_out_date="2027-01-01")]
		self.api.assert_reservation_inventory(self.doc(self.booking(name="ARRIVING", room="101",
			check_in_date="2027-01-01", check_out_date="2027-01-02")))
		with self.assertRaises(self.api.InventoryRefused):
			self.doc(self.block(from_date="2027-01-01", to_date="2027-01-02"), self.block_class).validate()

	def test_implicit_villa_can_omit_ooo_member_but_any_explicit_block_still_vetoes(self):
		self.second_room()
		self.villa()
		self.store.rooms[1]["housekeeping_status"] = "Out of Order"
		for siu in (False, True):
			with self.subTest(siu=siu):
				if siu:
					self.unit("WHOLE", "whole_property", "VILLA", [])
				self.store.blocks = []
				self.api.assert_reservation_inventory(self.doc(self.booking(room_type="VILLA")))
				for room in ("101", "102"):
					self.store.blocks = [self.block(room=room)]
					with self.assertRaises(self.api.InventoryRefused):
						self.api.assert_reservation_inventory(self.doc(self.booking(room_type="VILLA")))

	def test_explicit_composite_still_requires_all_linked_rooms_to_be_operational(self):
		self.second_room()
		self.store.types.append(Row(name="COMBO", property="P", room_category="Room", overbooking_pct=0))
		self.unit("COMPOSITE", "composite", "COMBO", ["101", "102"])
		self.store.rooms[1]["housekeeping_status"] = "Out of Order"
		with self.assertRaises(self.api.InventoryRefused):
			self.api.assert_reservation_inventory(self.doc(self.booking(room_type="COMBO", sellable_unit="COMPOSITE")))

	def test_group_and_ooo_capacity_refusals_keep_the_existing_operator_reasons(self):
		self.store.groups = [self.group()]
		self.store.group_blocks = [Row(parent="GROUP", room_type="RT", rooms_blocked=1, nightly_counts=None)]
		with self.assertRaisesRegex(self.api.InventoryRefused, "held for group blocks"):
			self.api.assert_reservation_inventory(self.doc(self.booking()))
		self.store.groups, self.store.group_blocks = [], []
		self.store.rooms[0]["housekeeping_status"] = "Out of Order"
		with self.assertRaisesRegex(self.api.InventoryRefused, "out of order or blocked"):
			self.api.assert_reservation_inventory(self.doc(self.booking()))

	def test_existing_unassigned_nights_can_be_edited_after_ooo_then_extended_to_free_night(self):
		self.second_room()
		self.store.rooms.append(Row(name="103", property="P", room_type="RT", housekeeping_status="Out of Order"))
		self.store.rooms[0]["housekeeping_status"] = "Out of Order"
		long = self.booking(name="LONG", check_in_date="2028-06-01", check_out_date="2028-06-03")
		short = self.booking(name="SHORT", check_in_date="2028-06-01", check_out_date="2028-06-02")
		self.store.bookings = [long, short]
		self.api.assert_reservation_inventory(self.doc(dict(short, _old=copy.deepcopy(short))))
		shortened = dict(long, check_out_date="2028-06-02")
		self.api.assert_reservation_inventory(self.doc(dict(shortened, _old=copy.deepcopy(long))))
		self.store.bookings = [Row(shortened), short]
		self.api.assert_reservation_inventory(self.doc(dict(short, check_out_date="2028-06-03", _old=copy.deepcopy(short))))

	def test_same_type_room_move_rechecks_physical_block(self):
		self.second_room()
		old = self.booking(room="102")
		self.store.bookings = [old]
		self.store.blocks = [self.block()]
		doc = self.doc(dict(old, room="101", _old=old), self.reservation_class)
		with self.assertRaises(self.api.InventoryRefused):
			doc.validate_type_capacity()

	def test_lease_blocks_whole_villa_and_villa_booking_blocks_lease(self):
		self.villa()
		self.store.blocks = [self.block()]
		with self.assertRaises(self.api.InventoryRefused):
			self.api.assert_reservation_inventory(self.doc(self.booking(room_type="VILLA")))
		self.store.blocks = []
		self.store.bookings = [self.booking(room_type="VILLA")]
		with self.assertRaises(self.api.InventoryRefused):
			self.doc(self.block(), self.block_class).validate()

	def test_composite_and_whole_siu_footprints_conflict_with_blocks(self):
		self.store.types.append(Row(name="COMBO", property="P", room_category="Room", overbooking_pct=0))
		self.unit("COMPOSITE", "composite", "COMBO", ["101"])
		self.store.blocks = [self.block()]
		with self.assertRaises(self.api.InventoryRefused):
			self.api.assert_reservation_inventory(self.doc(self.booking(room_type="COMBO", sellable_unit="COMPOSITE")))
		self.store.blocks = []
		self.store.bookings = [self.booking(room_type="COMBO", sellable_unit="COMPOSITE")]
		with self.assertRaises(self.api.InventoryRefused):
			self.doc(self.block(), self.block_class).validate()

	def test_cross_property_siu_link_fails_closed(self):
		self.unit("WHOLE", "whole_property", "RT", ["101"])
		self.store.links[0]["room_property"] = "Q"
		with self.assertRaises(self.api.InventoryRefused):
			self.doc(self.block(), self.block_class).validate()

	def test_lease_owned_block_cannot_be_edited_detached_or_deleted(self):
		block = self.block(apartment_lease="LEASE")
		self.store.blocks = [block]
		with self.assertRaises(Denied):
			self.doc(dict(block, _old=block), self.block_class).validate()
		self.action = True
		with self.assertRaises(Denied):
			self.doc(dict(block, apartment_lease=None, _old=block), self.block_class).validate()
		with self.assertRaises(Denied):
			self.doc(block, self.block_class).on_trash()
		self.doc(dict(block, _old=block), self.block_class).validate()

	def test_cumulative_import_preview_cannot_remove_all_sold_capacity(self):
		self.second_room()
		self.store.bookings = [self.booking()]
		first = self.block(name="PREVIEW1", room="101")
		self.api.assert_room_block_inventory(self.doc(first))
		with self.assertRaises(self.api.InventoryRefused):
			self.api.assert_room_block_inventory(self.doc(self.block(name="PREVIEW2", room="102")), extra_blocks=[first])

	def test_original_inventory_exception_is_shared_with_channel_handlers(self):
		self.assertIs(self.reservation_module.InventoryRefused, self.api.InventoryRefused)

	def test_allocation_stale_preview_cannot_assign_lease_room(self):
		self.second_room()
		self.store.bookings = [self.booking()]
		self.store.blocks = [self.block()]
		allocation = self.load("allocation.py")
		# This existing occupancy fixture has no pilot policy; retain the actual
		# controller save and its stale-preview refusal in the default branch.
		with patch("kamra.nightly_quota.enabled", return_value=False):
			result = allocation.apply_allocation("P", [{"reservation": "BOOK", "room": "101"}])
		self.assertEqual(result["executed"], [])
		self.assertEqual(len(result["skipped"]), 1)
		self.assertIsNone(self.store.bookings[0].room)
		self.assertTrue(any(event[0] == "rollback" for event in self.store.events))

	def test_non_inventory_status_has_no_inventory_queries(self):
		self.api.assert_reservation_inventory(self.doc(self.booking(status="Requested")))
		self.assertFalse(any(event[0] == "sql" for event in self.store.events))

	def test_overdue_unclosed_lease_blocks_daily_sale_until_closed(self):
		self.store.blocks = [self.block(
			from_date="2026-12-01", to_date="2026-12-31",
			apartment_lease="LEASE", lease_status="Active",
		)]
		with self.assertRaises(self.api.InventoryRefused):
			self.api.assert_reservation_inventory(
				self.doc(self.booking(room="101", check_in_date="2027-01-01", check_out_date="2027-01-02"))
			)
		self.store.blocks[0]["lease_status"] = "Handover Pending"
		self.api.assert_reservation_inventory(
			self.doc(self.booking(room="101", check_in_date="2027-01-01", check_out_date="2027-01-02"))
		)


if __name__ == "__main__":
	unittest.main()
