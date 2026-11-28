"""Offline inventory-contract tests; no Frappe site, provider or tenant data."""

import copy
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from datetime import date
from unittest.mock import patch


class Row(dict):
	__getattr__ = dict.get
	__setattr__ = dict.__setitem__


class Doc(Row):
	def get_doc_before_save(self):
		return self.get("_old")

	def is_new(self):
		return not self.get("_old")


def getdate(value=None):
	if value is None:
		return date(2026, 11, 28)
	return value if isinstance(value, date) else date.fromisoformat(str(value))


class Database:
	def __init__(self):
		self.connections = {"C": Row(name="C", property="P", inventory_scope="Explicit Daily Rooms")}
		self.properties = {"P": Row(name="P", overbooking_pct=0)}
		self.allocations = {"C": [Row(room_type="T", room="D1"), Row(room_type="T", room="D2")]}
		self.types = {"T": Row(name="T", property="P", disabled=0, room_category="Private", overbooking_pct=0)}
		self.rooms = {n: Row(name=n, property="P", room_type="T", rental_mode=m,
			housekeeping_status="Clean") for n, m in (("D1", "Daily"), ("D2", "Daily"), ("M", "Monthly"), ("U", "Unspecified"))}
		self.reservations = []
		self.blocks, self.leases, self.groups, self.group_blocks = [], [], [], []
		self.units, self.links = [], []
		self.mappings = {"C": [Row(room_type="T")]}
		self.property_overbooking = 0
		self.reads = []

	def has_column(self, *args):
		return True

	def exists(self, doctype, value):
		if doctype == "DocType":
			return True
		return bool(self.get_value(doctype, value, "name"))

	def get_value(self, doctype, filters, fields, as_dict=False, for_update=False):
		self.reads.append((doctype, bool(for_update)))
		data = {"Property": self.properties,
			"Channel Manager Connection": self.connections, "Room": self.rooms,
			"Room Type": self.types, "Reservation": {r["name"]: r for r in self.reservations},
			"Apartment Lease": {r["name"]: r for r in self.leases}}.get(doctype, {})
		if isinstance(filters, dict):
			row = next((r for r in data.values() if all(r.get(k) == v for k, v in filters.items())), None)
		else:
			row = data.get(filters)
		if row is None:
			return None
		if isinstance(fields, str):
			return row.get(fields)
		result = Row({key: row.get(key) for key in fields})
		return result if as_dict else tuple(result.values())

	def sql(self, query, params=None, as_dict=False):
		q = " ".join(query.split())
		self.reads.append((q, "FOR UPDATE" in q))
		if "FROM `tabChannel Daily Room Allocation` a" in q:
			rows = []
			for conn, members in self.allocations.items():
				for member in members:
					if "a.parent!=" in q:
						if member["room"] in params[0] and conn != params[1] and self.connections[conn].inventory_scope == "Explicit Daily Rooms":
							rows.append(Row(room=member["room"]))
					elif member["room"] == params[0]:
						rows.append(Row(parent=conn, property=self.connections[conn].property, room_type=member["room_type"]))
			return copy.deepcopy(rows)
		if "FROM `tabChannel Daily Room Allocation`" in q:
			return copy.deepcopy(self.allocations.get(params[0], []))
		if "FROM `tabChannel Manager Connection`" in q:
			row = self.connections.get(params[0])
			return [copy.deepcopy(row)] if row else []
		if "FROM `tabChannel Room Mapping`" in q:
			return copy.deepcopy(self.mappings.get(params[0], []))
		if "FROM `tabApartment Lease`" in q:
			if "WHERE room=%s" in q:
				return [copy.deepcopy(r) for r in self.leases if r.room == params[0] and r.status in ("Active", "Handover Pending")]
			return [copy.deepcopy(r) for r in self.leases if r.property == params[0]
				and r.room in params[1] and r.status in ("Active", "Handover Pending")]
		if "FROM `tabProperty`" in q:
			return [Row(name="P", overbooking_pct=self.property_overbooking)]
		if "FROM `tabRoom Type`" in q:
			return [copy.deepcopy(r) for r in self.types.values() if r.property == params["property"]]
		if "FROM `tabRoom`" in q:
			return [copy.deepcopy(r) for r in self.rooms.values() if r.property == params["property"]]
		if "FROM `tabRoom Block`" in q:
			if "WHERE room=%s" in q:
				return [copy.deepcopy(r) for r in self.blocks if r.room == params[0] and r.block_status == "Active"]
			if "COALESCE(apartment_lease" in q:
				return [copy.deepcopy(r) for r in self.blocks if r.property == params[0] and r.room in params[1]
					and r.block_status == "Active" and r.get("apartment_lease")]
			return copy.deepcopy(self.blocks)
		if "FROM `tabReservation`" in q:
			if "WHERE room=%s" in q:
				return [r for r in self.reservations if r.get("room") == params[0] and r.status in ("Confirmed", "Checked In", "Held", "Pending Payment")]
			return copy.deepcopy(self.reservations)
		if "FROM `tabGroup Room Block`" in q:
			return copy.deepcopy(self.group_blocks)
		if "FROM `tabGroup Booking`" in q:
			return copy.deepcopy(self.groups)
		if "FROM `tabSellable Unit Room`" in q:
			return copy.deepcopy(self.links)
		if "FROM `tabSellable Unit`" in q:
			return copy.deepcopy(self.units)
		raise AssertionError("Unexpected SQL: " + q)


class PoolTests(unittest.TestCase):
	def setUp(self):
		self.db = Database()
		frappe = types.ModuleType("frappe")
		frappe.db = self.db
		frappe.ValidationError = type("ValidationError", (Exception,), {})
		frappe._dict = Row
		frappe._ = lambda value: value
		def throw(message, exc=None, **kwargs):
			raise (exc or frappe.ValidationError)(message)
		frappe.throw = throw
		utils = types.ModuleType("frappe.utils")
		utils.getdate, utils.nowdate = getdate, lambda: "2026-11-28"
		authz = types.ModuleType("kamra.authz")
		authz.assert_property_access = lambda value: None
		self.modules = patch.dict(sys.modules, {"frappe": frappe, "frappe.utils": utils, "kamra.authz": authz})
		self.modules.start()
		self.addCleanup(self.modules.stop)
		self.root = Path(__file__).resolve().parents[1]
		for name in ("reservation_state", "inventory_lock", "occupancy", "channel_room_pool"):
			full = "kamra." + name
			spec = importlib.util.spec_from_file_location(full, self.root / (name + ".py"))
			module = importlib.util.module_from_spec(spec)
			sys.modules[full] = module
			spec.loader.exec_module(module)
			if name == "channel_room_pool":
				self.pool = module
		self.refused = self.pool.InventoryRefused

	def booking(self, name="B", room="D1", status="Confirmed", start="2026-12-01", end="2026-12-03", **kwargs):
		return Row(name=name, property="P", room_type="T", room=room, status=status,
			check_in_date=start, check_out_date=end, **kwargs)

	def block(self, room="D1", start="2026-12-01", end="2026-12-03", **kwargs):
		row = Row(name="K", property="P", room=room, from_date=start, to_date=end, block_status="Active")
		row.update(kwargs)
		return row

	def config(self):
		return Doc(doctype="Channel Manager Connection", name="C", property="P", inventory_scope="Explicit Daily Rooms",
			daily_room_allocations=copy.deepcopy(self.db.allocations["C"]))

	def stay(self, old=None, **kwargs):
		row = self.booking(name="R", room="D1")
		row.update(doctype="Reservation", channel_allocation_connection="C", channel_allocation_room_type="T", inventory_purpose="Nightly", _old=old)
		row.update(kwargs)
		return Doc(row)

	def test_legacy_is_exact_nonlocking_no_child_fallback(self):
		self.db.connections["C"].inventory_scope = "Legacy Room Type"
		for name, args in (("daily_members", ("C", "T")), ("selected_types", ("C",)),
			("pool_free_rooms", ("C", "T", "bad", "bad")), ("pool_availability", ("C", "T", "2026-12-01"))):
			self.assertIsNone(getattr(self.pool, name)(*args))
		self.assertFalse(any(lock for _, lock in self.db.reads))

	def test_current_persistent_members_ignore_caller_payload(self):
		self.assertEqual(self.pool.daily_members(Row(name="C", property="OTHER", daily_room_allocations=[]), "T"), ["D1", "D2"])
		self.assertEqual(self.pool.selected_types("C"), {"T"})

	def test_property_lock_precedes_current_connection_and_child_reads(self):
		self.pool.daily_members("C", "T")
		locks = [table for table, locked in self.db.reads if locked]
		self.assertEqual(locks[0], "Property")
		self.assertTrue(any("Channel Daily Room Allocation" in name for name in locks))

	def test_missing_stay_dates_refused_instead_of_defaulting_to_today(self):
		for ci, co in ((None, "2026-12-02"), ("2026-12-01", None), ("", "")):
			with self.subTest(ci=ci, co=co), self.assertRaises(self.refused):
				self.pool.pool_free_rooms("C", "T", ci, co)

	def test_unselected_monthly_and_unspecified_never_enter_pool(self):
		self.assertEqual(self.pool.pool_free_rooms("C", "T", "2026-12-01", "2026-12-03"), ["D1", "D2"])
		for mode in ("Monthly", "Unspecified", ""):
			self.db.rooms["D1"].rental_mode = mode
			with self.subTest(mode=mode), self.assertRaises(self.refused):
				self.pool.daily_members("C", "T")

	def test_empty_duplicate_foreign_and_wrong_type_members_refused(self):
		for rows in ([], [Row(room="D1", room_type="T")] * 2,
			[Row(room="MISSING", room_type="T")], [Row(room="D1", room_type="OTHER")]):
			self.db.allocations["C"] = rows
			with self.subTest(rows=rows), self.assertRaises(self.refused):
				self.pool.daily_members("C", "T")

	def test_foreign_room_property_refused(self):
		self.db.rooms["D1"].property = "OTHER"
		with self.assertRaises(self.refused):
			self.pool.daily_members("C", "T")

	def test_unmapped_selected_type_refused_on_configuration(self):
		self.db.mappings["C"] = []
		with self.assertRaisesRegex(self.refused, "existing channel room mapping"):
			self.pool.validate_connection_pool(self.config())

	def test_shared_room_across_inactive_independent_connections_refused(self):
		self.db.connections["OTHER"] = Row(name="OTHER", property="P", inventory_scope="Explicit Daily Rooms", active=0)
		self.db.allocations["OTHER"] = [Row(room="D1", room_type="T")]
		with self.assertRaisesRegex(self.refused, "two independent"):
			self.pool.daily_members("C", "T")

	def test_future_lease_prevents_new_configuration_not_static_count(self):
		self.db.leases = [Row(name="L", room="D1", property="P", status="Active", start_date="2028-11-28")]
		with self.assertRaisesRegex(self.refused, "future Apartment"):
			self.pool.validate_connection_pool(self.config())
		self.assertEqual(len(self.pool.daily_members("C", "T")), 2)

	def test_owned_pending_handover_block_prevents_configuration(self):
		self.db.blocks = [self.block(end="9999-12-31", apartment_lease="L")]
		with self.assertRaisesRegex(self.refused, "pending handover"):
			self.pool.validate_connection_pool(self.config())

	def test_blocked_member_debits_availability_not_static_allocation(self):
		self.db.blocks = [self.block(apartment_lease="L", end="9999-12-31")]
		self.assertEqual(self.pool.daily_members("C", "T"), ["D1", "D2"])
		self.assertEqual(self.pool.pool_availability("C", "T", "2026-12-01"), 1)
		self.assertEqual(self.db.blocks[0].to_date, "9999-12-31")

	def test_half_open_block_boundary_and_long_horizon(self):
		self.db.blocks = [self.block(start="2026-11-28", end="2028-11-28")]
		self.assertEqual(self.pool.pool_free_rooms("C", "T", "2028-11-27", "2028-11-28"), ["D2"])
		self.assertEqual(self.pool.pool_free_rooms("C", "T", "2028-11-28", "2030-11-28"), ["D1", "D2"])

	def test_out_of_order_is_temporary_availability_only(self):
		self.db.rooms["D1"].housekeeping_status = "Out of Order"
		self.assertEqual(self.pool.pool_availability("C", "T", "2026-12-01"), 1)
		self.assertEqual(len(self.pool.daily_members("C", "T")), 2)

	def test_all_live_statuses_debit_and_noninventory_statuses_do_not(self):
		for status in ("Confirmed", "Held", "Pending Payment", "Checked In", "Requested", "Waitlist", "Cancelled", "Checked Out"):
			self.db.reservations = [self.booking(status=status)]
			with self.subTest(status=status):
				self.assertEqual(self.pool.pool_availability("C", "T", "2026-12-01"), 1 if status in self.pool.LIVE_STATUSES else 2)

	def test_assigned_plus_unassigned_demand_conservatively_fills_pool(self):
		self.db.reservations = [self.booking(), self.booking(name="U", room=None)]
		self.assertEqual(self.pool.pool_free_rooms("C", "T", "2026-12-01", "2026-12-03"), [])

	def test_nonoverlapping_unassigned_stays_debit_peak_not_sum(self):
		self.db.reservations = [self.booking(name="A", room=None, end="2026-12-02"),
			self.booking(name="B", room=None, start="2026-12-02")]
		self.assertEqual(len(self.pool.pool_free_rooms("C", "T", "2026-12-01", "2026-12-03")), 1)

	def test_expired_checked_in_still_occupies_current_night(self):
		self.db.reservations = [self.booking(status="Checked In", start="2026-11-20", end="2026-11-21")]
		self.assertEqual(self.pool.pool_availability("C", "T", "2026-11-28"), 1)

	def test_day_use_occupies_one_night_and_overflow_refused(self):
		self.db.reservations = [self.booking(start="2026-12-01", end="2026-12-01")]
		self.assertEqual(self.pool.pool_availability("C", "T", "2026-12-01"), 1)
		with self.assertRaises(self.refused):
			self.pool.pool_availability("C", "T", "9999-12-31")

	def test_fragmentation_never_falls_back_to_unmapped_room(self):
		self.db.reservations = [self.booking(room="D1", end="2026-12-02"),
			self.booking(name="B2", room="D2", start="2026-12-02")]
		self.assertEqual(self.pool.pool_availability("C", "T", "2026-12-01"), 1)
		self.assertEqual(self.pool.pool_availability("C", "T", "2026-12-02"), 1)
		with self.assertRaisesRegex(self.refused, "complete channel stay"):
			self.pool.assign_pool_room("C", "T", "2026-12-01", "2026-12-03")

	def test_exclude_current_for_retry_but_another_accepted_claim_consumes(self):
		self.db.reservations = [self.booking()]
		self.assertEqual(self.pool.assign_pool_room("C", "T", "2026-12-01", "2026-12-03", exclude_res="B"), "D1")
		self.assertEqual(self.pool.assign_pool_room("C", "T", "2026-12-01", "2026-12-03"), "D2")
		self.db.reservations.append(self.booking(name="B2", room="D2"))
		with self.assertRaises(self.refused):
			self.pool.assign_pool_room("C", "T", "2026-12-01", "2026-12-03")

	def test_unsupported_groups_villa_composite_and_overbooking_fail_closed(self):
		for kind in ("groups", "villa", "composite", "overbooking"):
			state = dict(property="P", overbooking_pct=0, types={"T": Row(room_category="Private")},
				rooms=self.db.rooms, units={}, links=[], groups=[], group_blocks=[])
			if kind == "groups": state["groups"] = [Row(name="G")]
			if kind == "villa": state["types"]["T"].room_category = "Villa"
			if kind == "composite": state["units"] = {"S": Row(unit_kind="composite")}
			if kind == "overbooking": state["overbooking_pct"] = 10
			with self.subTest(kind=kind), self.assertRaises(self.refused):
				self.pool._safe_state(state)

	def test_forged_flag_and_provenance_denied(self):
		stay = self.stay(flags=Row(channel_pool_assignment=True))
		with self.assertRaisesRegex(self.refused, "Only the channel inbound"):
			self.pool.validate_reservation_pool(stay)

	def test_trusted_context_scoped_to_exact_document_and_unwinds(self):
		stay = self.stay()
		with self.pool.trusted_pool_assignment(stay):
			self.pool.validate_reservation_pool(stay)
			with self.assertRaises(self.refused):
				self.pool.validate_reservation_pool(self.stay())
		with self.assertRaises(self.refused):
			self.pool.validate_reservation_pool(stay)

	def test_requested_has_no_room_but_cannot_confirm_roomless(self):
		stay = self.stay(status="Requested", room=None)
		with self.pool.trusted_pool_assignment(stay):
			self.pool.validate_reservation_pool(stay)
		old = copy.deepcopy(stay)
		stay._old, stay.status = old, "Confirmed"
		with self.assertRaisesRegex(self.refused, "physical room"):
			self.pool.validate_reservation_pool(stay)

	def test_foreign_provenance_refused_before_locking_another_property_even_requested(self):
		stay = self.stay(status="Requested", room=None, property="OTHER")
		with self.pool.trusted_pool_assignment(stay), self.assertRaisesRegex(self.refused, "belong to this property"):
			self.pool.validate_reservation_pool(stay)
		self.assertFalse(any(locked for _, locked in self.db.reads))

	def test_existing_provenance_cannot_be_cleared_or_rebound(self):
		old = self.stay()
		for connection, rt in ((None, None), ("OTHER", "T"), ("C", "OTHER")):
			stay = self.stay(old=old, channel_allocation_connection=connection, channel_allocation_room_type=rt)
			with self.subTest(connection=connection, rt=rt), self.assertRaisesRegex(self.refused, "immutable"):
				with self.pool.trusted_pool_assignment(stay):
					self.pool.validate_reservation_pool(stay)

	def test_outside_member_and_resident_flag_do_not_bypass(self):
		for kwargs in ({"room": "U"}, {"inventory_purpose": "Resident"}, {"room_type": "OTHER"}):
			stay = self.stay(**kwargs)
			with self.subTest(kwargs=kwargs), self.assertRaises(self.refused):
				with self.pool.trusted_pool_assignment(stay):
					self.pool.validate_reservation_pool(stay)

	def test_unchanged_or_shortened_live_stay_not_evicted_by_later_roomless_demand(self):
		old = self.stay()
		self.db.reservations = [self.booking(name="U1", room=None), self.booking(name="U2", room=None)]
		for end in ("2026-12-02", "2026-12-03"):
			self.pool.validate_reservation_pool(self.stay(old=old, check_out_date=end))

	def test_allocated_room_class_type_delete_rename_changes_refused_when_connection_off(self):
		self.db.connections["C"].active = 0
		old = Doc(doctype="Room", **self.db.rooms["D1"])
		room = Doc(old, _old=old, rental_mode="Monthly")
		with self.assertRaisesRegex(self.refused, "even while its connection is off"):
			self.pool.validate_room_pool_change(room)
		with self.assertRaisesRegex(self.refused, "deleted, renamed or merged"):
			self.pool.guard_allocated_room_identity(old)

	def test_apartment_create_or_move_into_allocated_room_refused(self):
		lease = Doc(doctype="Apartment Lease", property="P", room="D1")
		with self.assertRaisesRegex(self.refused, "cannot receive an Apartment"):
			self.pool.validate_apartment_pool_change(lease)
		lease._old = Row(property="P", room="M")
		with self.assertRaises(self.refused):
			self.pool.validate_apartment_pool_change(lease)
		lease.room = "M"
		self.pool.validate_apartment_pool_change(lease)

	def test_unallocated_room_cannot_escape_live_occupancy_by_type_or_property_change(self):
		self.db.types["T2"] = Row(name="T2", property="P")
		self.db.types["FOREIGN"] = Row(name="FOREIGN", property="Q")
		self.db.properties["Q"] = Row(name="Q")
		old = Doc(doctype="Room", **self.db.rooms["M"])
		for activity in ("block", "lease", "booking"):
			self.db.blocks, self.db.leases, self.db.reservations = [], [], []
			if activity == "block": self.db.blocks = [self.block(room="M", end="2028-11-28")]
			if activity == "lease": self.db.leases = [Row(name="L", property="P", room="M", status="Active")]
			if activity == "booking": self.db.reservations = [self.booking(room="M")]
			for prop, rt in (("P", "T2"), ("Q", "FOREIGN")):
				room = Doc(old, _old=old, property=prop, room_type=rt)
				with self.subTest(activity=activity, prop=prop), self.assertRaisesRegex(self.refused, "cannot change property or room type"):
					self.pool.validate_room_pool_change(room)

	def test_unoccupied_legacy_room_identity_change_remains_available(self):
		self.db.types["T2"] = Row(name="T2", property="P")
		old = Doc(doctype="Room", **self.db.rooms["M"])
		self.db.blocks = [self.block(room="M", block_status="Released")]
		self.db.leases = [Row(name="L", room="M", property="P", status="Closed")]
		self.db.reservations = [self.booking(room="M", status="Cancelled")]
		self.pool.validate_room_pool_change(Doc(old, _old=old, room_type="T2"))

	def test_monthly_room_rejects_new_manual_nightly_even_with_resident_flag(self):
		stay = self.stay(room="M", channel_allocation_connection=None, channel_allocation_room_type=None, inventory_purpose="Resident")
		with self.assertRaisesRegex(self.refused, "Monthly rooms"):
			self.pool.validate_reservation_pool(stay)


if __name__ == "__main__":
	unittest.main()
