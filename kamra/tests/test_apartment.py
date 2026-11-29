"""Contract/API checks with synthetic storage, plus opt-in Frappe integration.

The synthetic suite runs without a Frappe site and never opens a DB or network
connection. It verifies service transaction boundaries, not MariaDB lock behavior.
"""

import copy
import importlib.util
import inspect
import json
import os
import sys
import types
import unittest
from datetime import date, datetime
from functools import wraps
from pathlib import Path
from unittest.mock import patch


class Refused(Exception):
	pass


class Row(dict):
	def __getattr__(self, key):
		return self.get(key)


class SyntheticStore:
	def __init__(self):
		self.records = {
			("Property", "P"): {"name": "P", "doctype": "Property", "currency": "THB"},
			("Property", "Q"): {"name": "Q", "doctype": "Property", "currency": "USD"},
			("Room Type", "RT"): {"name": "RT", "property": "P"},
			("Room Type", "QT"): {"name": "QT", "property": "Q"},
			("Room", "101"): {"name": "101", "property": "P", "room_number": "101", "room_type": "RT"},
			("Room", "102"): {"name": "102", "property": "P", "room_number": "102", "room_type": "RT"},
			("Room", "201"): {"name": "201", "property": "Q", "room_number": "201", "room_type": "QT"},
		}
		self.events = []
		self.savepoints = {}
		self.counter = 0
		self.fail_block = False
		self.module = None

	def savepoint(self, point):
		self.savepoints[point] = copy.deepcopy(self.records)
		self.events.append(("savepoint", point))

	def rollback(self, *, save_point):
		self.records = self.savepoints[save_point]
		self.events.append(("rollback", save_point))

	def get_value(self, doctype, name, fields, as_dict=False, for_update=False):
		if for_update:
			self.events.append(("current_read", doctype, name))
		row = self.records.get((doctype, name))
		if not row:
			return None
		if isinstance(fields, str):
			return row.get(fields)
		values = Row({field: row.get(field) for field in fields})
		return values if as_dict else tuple(values.values())

	def sql(self, statement, values, as_dict=False):
		if "tabApartment Lease" not in statement or "FOR UPDATE" not in statement:
			raise AssertionError("Unexpected SQL in synthetic suite")
		self.events.append(("idempotency_read", values))
		return [Row(copy.deepcopy(row)) for (dt, _), row in self.records.items()
			if dt == "Apartment Lease" and (row["property"], row["idempotency_key"]) == values]

	def get_all(self, doctype, *, filters, fields, order_by=None):
		return [Row({field: row.get(field) for field in fields})
			for (dt, _), row in self.records.items()
			if dt == doctype and all(row.get(k) == v for k, v in filters.items())]

	def get_doc(self, doctype, name=None, *, for_update=False):
		if isinstance(doctype, dict):
			return SyntheticDocument(self, copy.deepcopy(doctype))
		if for_update:
			self.events.append(("current_doc", doctype, name))
		row = self.records.get((doctype, name))
		if not row:
			raise Refused("Not found")
		return SyntheticDocument(self, {"doctype": doctype, **copy.deepcopy(row)})


class SyntheticDocument:
	def __init__(self, store, values):
		self.__dict__.update(values)
		self._store = store
		self.flags = Row()

	def get(self, key):
		return self.__dict__.get(key)

	def set(self, key, value):
		setattr(self, key, value)

	def __getattr__(self, key):
		return None

	def get_doc_before_save(self):
		old = self._store.records.get((self.doctype, self.name))
		return Row(copy.deepcopy(old)) if old else None

	def _persist(self):
		if self.doctype == "Apartment Lease":
			self._store.module.validate_lease(self)
		elif self.doctype == "Room Block":
			if not self._store.module.apartment_action_allowed(self):
				raise Refused("No internal action")
			if self._store.fail_block:
				raise Refused("Synthetic inventory refusal")
		self._store.records[(self.doctype, self.name)] = {
			key: copy.deepcopy(value) for key, value in self.__dict__.items()
			if key != "flags" and not key.startswith("_")
		}
		return self

	def insert(self, **kwargs):
		self._store.counter += 1
		self.name = ("LEASE" if self.doctype == "Apartment Lease" else "BLOCK") + str(self._store.counter)
		return self._persist()

	def save(self, **kwargs):
		return self._persist()


class ApartmentSyntheticTests(unittest.TestCase):
	def setUp(self):
		self.store = SyntheticStore()
		self.allowed = {"P"}
		self.can_write = True
		frappe = types.ModuleType("frappe")
		frappe.db = self.store
		frappe.get_doc = self.store.get_doc
		frappe.get_all = self.store.get_all
		frappe.session = Row(user="synthetic@example.test")
		frappe.PermissionError = Refused
		frappe.DoesNotExistError = Refused
		frappe._ = lambda value: value
		frappe.has_permission = lambda dt, ptype, **kw: ptype == "read" or self.can_write
		frappe.throw = lambda message, *args, **kw: self.refuse(message)
		frappe.whitelist = lambda **kw: lambda fn: fn
		utils = types.ModuleType("frappe.utils")
		utils.getdate = lambda value: value if type(value) is date else date.fromisoformat(str(value))
		utils.now_datetime = lambda: datetime(2026, 11, 26, 12)
		self.today = "2026-11-26"
		utils.nowdate = lambda: self.today
		authz = types.ModuleType("kamra.authz")
		authz.assert_property_access = self.scope
		authz.require_perm = self.permission
		reservation = types.ModuleType("kamra.kamra.doctype.reservation.reservation")
		reservation.lock_property_for_inventory = lambda prop: self.store.events.append(("property_lock", prop))
		localization = types.ModuleType("kamra.localization")
		localization.default_currency = lambda pack: "THB"
		localization.pack_for = lambda prop: Row(locale=lambda doc: {"currency_symbol": "฿"})
		meters = types.ModuleType("kamra.apartment_meters")
		meters.assert_occupancy_change = lambda doc, segments: None
		access = types.ModuleType("kamra.apartment_access")
		access.assert_property_access = self.scope
		work_orders = types.ModuleType("kamra.apartment_work_orders")
		work_orders.assert_handover_ready = lambda doc: None
		work_orders.assert_unit_handover_ready = lambda doc, room, vacated_on: None
		self.modules = patch.dict(sys.modules, {
			"frappe": frappe, "frappe.utils": utils, "kamra.authz": authz,
			"kamra.kamra.doctype.reservation.reservation": reservation,
			"kamra.localization": localization,
			"kamra.apartment_meters": meters,
			"kamra.apartment_access": access, "kamra.apartment_work_orders": work_orders,
		})
		self.modules.start()
		self.addCleanup(self.modules.stop)
		spec = importlib.util.spec_from_file_location("synthetic_apartment", Path(__file__).parents[1] / "apartment.py")
		self.api = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(self.api)
		self.store.module = self.api

	def refuse(self, message):
		raise Refused(message)

	def scope(self, prop):
		if prop not in self.allowed:
			raise Refused("Property denied")

	def permission(self, doctype, ptype, scope=None):
		def decorate(fn):
			@wraps(fn)
			def call(*args, **kwargs):
				if ptype == "write" and not self.can_write:
					raise Refused("Write denied")
				values = inspect.signature(fn).bind(*args, **kwargs).arguments
				if "property" in values:
					self.scope(values["property"])
				for arg, dt in (scope or {}).items():
					if arg in values:
						self.scope(self.store.get_value(dt, values[arg], "property"))
				return fn(*args, **kwargs)
			call._kamra_perm = (doctype, ptype)
			return call
		return decorate

	def create(self, **changes):
		values = dict(property="P", room="101", tenant_name="Synthetic Tenant",
			start_date="2027-01-31", end_date="2029-01-31", billing_interval_months=6,
			monthly_rent="10000.00", idempotency_key="synthetic-request-1")
		values.update(changes)
		return self.api.create_lease(**values)

	def test_two_year_contract_owns_one_block_and_six_month_plan(self):
		lease = self.create()
		self.assertEqual(len(lease["schedule"]), 4)
		self.assertEqual(lease["schedule_total"], "240000.00")
		self.assertEqual(lease["effective_end_date"], "2029-01-31")
		block = self.store.records[("Room Block", lease["room_block"])]
		self.assertEqual((block["apartment_lease"], block["from_date"], block["to_date"]),
			(lease["name"], "2027-01-31", "2029-01-31"))
		self.assertEqual({dt for dt, _ in self.store.records} - {"Property", "Room", "Room Type"},
			{"Apartment Lease", "Room Block"})

	def test_create_replay_reuses_lease_and_block(self):
		first, second = self.create(), self.create()
		self.assertEqual(first["name"], second["name"])
		self.assertEqual(sum(dt == "Apartment Lease" for dt, _ in self.store.records), 1)
		self.assertEqual(sum(dt == "Room Block" for dt, _ in self.store.records), 1)
		with self.assertRaisesRegex(Refused, "different lease"):
			self.create(tenant_name="Changed payload")

	def test_explicit_zero_rent_has_zero_planned_total(self):
		lease = self.create(monthly_rent="0.00")
		self.assertEqual(lease["monthly_rent"], "0.00")
		self.assertEqual(lease["schedule_total"], "0.00")

	def test_property_lock_precedes_idempotency_and_room_current_reads(self):
		self.create()
		events = self.store.events
		lock = events.index(("property_lock", "P"))
		self.assertLess(lock, next(i for i, e in enumerate(events) if e[0] == "idempotency_read"))
		self.assertLess(lock, events.index(("current_read", "Room", "101")))

	def test_room_block_failure_rolls_back_inserted_lease(self):
		before = copy.deepcopy(self.store.records)
		self.store.fail_block = True
		with self.assertRaisesRegex(Refused, "inventory refusal"):
			self.create()
		self.assertEqual(self.store.records, before)
		self.assertTrue(any(e[0] == "rollback" for e in self.store.events))
		self.assertIsNone(self.api._ACTION.get())

	def test_preview_presets_use_server_end_and_keep_cadence_independent(self):
		plan = self.api.preview_schedule("P", "2027-01-31", "2027-02-01", 12, "10000", 18)
		self.assertEqual(plan["term_end"], "2028-07-31")
		self.assertEqual(len(plan["schedule"]), 2)
		self.assertEqual(plan["total"], "180000.00")
		self.assertFalse(any(dt == "Apartment Lease" for dt, _ in self.store.records))

	def test_cross_property_room_and_lease_access_refused(self):
		with self.assertRaisesRegex(Refused, "this property"):
			self.create(room="201")
		lease = self.create()
		self.allowed = {"Q"}
		with self.assertRaises(Refused):
			self.api.get_lease(lease["name"])
		with self.assertRaises(Refused):
			self.api.release_lease(lease["name"], "2027-05-01", "Move out")

	def test_revenue_can_read_and_preview_but_cannot_create_or_release(self):
		lease = self.create()
		self.can_write = False
		self.assertFalse(self.api.options("P")["can_manage"])
		self.assertEqual(self.api.get_lease(lease["name"])["name"], lease["name"])
		self.assertEqual(len(self.api.list_leases("P")), 1)
		with self.assertRaises(Refused):
			self.create(idempotency_key="read-only-request")
		with self.assertRaises(Refused):
			self.api.release_lease(lease["name"], "2027-05-01", "Move out")

	def test_close_keeps_block_and_handover_returns_room_with_immutable_audit(self):
		lease = self.create()
		self.today = "2027-05-02"
		released = self.api.close_lease(lease["name"], "2027-05-01", "Tenant moved out")
		self.assertEqual(released["status"], "Handover Pending")
		self.assertEqual(released["end_date"], "2029-01-31")
		self.assertEqual(released["effective_end_date"], "2027-05-01")
		block = self.store.records[("Room Block", lease["room_block"])]
		self.assertEqual((block["block_status"], block["to_date"]), ("Active", "2029-01-31"))
		self.assertEqual(released["closed_by"], "synthetic@example.test")
		self.assertEqual(self.api.release_lease(lease["name"], "2027-05-01", "Tenant moved out"), released)
		with self.assertRaisesRegex(Refused, "already been closed"):
			self.api.release_lease(lease["name"], "2027-06-01", "Another date")
		with self.assertRaisesRegex(Refused, "already been closed"):
			self.api.release_lease(lease["name"], "2027-05-01", "Changed reason")
		closed = self.api.handover_lease(lease["name"], "2027-05-02", "Clean and ready")
		self.assertEqual(closed["status"], "Closed")
		self.assertEqual(closed["occupancy_segments"][-1]["to_date"], "2027-05-02")
		self.assertFalse(closed["holds_until_handover"])
		self.assertEqual(self.create()["status"], "Closed")
		self.assertEqual(self.api.handover_lease(lease["name"], "2027-05-02", "Clean and ready"), closed)
		with self.assertRaises(Refused):
			self.api.handover_lease(lease["name"], "2027-05-01", "Changed handover")

	def test_release_before_start_returns_no_schedule_and_releases_block(self):
		lease = self.create()
		self.today = "2027-01-30"
		released = self.api.release_lease(lease["name"], "2027-01-30", "Cancelled before move in")
		self.assertEqual(released["schedule"], [])
		self.assertEqual(released["schedule_total"], "0.00")
		self.api.handover_lease(lease["name"], "2027-01-30", "Never occupied; ready")
		block = self.store.records[("Room Block", lease["room_block"])]
		self.assertEqual((block["block_status"], block["to_date"]), ("Released", "2029-01-31"))

	def test_release_rejects_extension_and_non_iso_dates_without_writes(self):
		lease = self.create()
		before = copy.deepcopy(self.store.records)
		for value in ("2030-01-01", "20270131", "31/01/2027", "", None):
			with self.subTest(value=value), self.assertRaises(Refused):
				self.api.release_lease(lease["name"], value, "Synthetic release")
		self.assertEqual(self.store.records, before)

	def test_renew_preserves_identity_original_dates_block_and_initial_request_replay(self):
		lease = self.create()
		renewed = self.api.renew_lease(lease["name"], "2030-01-31", "Extend for another year")
		self.assertEqual(renewed["name"], lease["name"])
		self.assertEqual(renewed["original_end_date"], "2029-01-31")
		self.assertEqual(renewed["end_date"], "2030-01-31")
		self.assertEqual(renewed["room_block"], lease["room_block"])
		self.assertEqual(renewed["schedule_total"], "360000.00")
		self.assertEqual([event["action"] for event in renewed["history"]], ["create", "renew"])
		self.assertEqual(self.api.renew_lease(lease["name"], "2030-01-31", "Extend for another year"), renewed)
		self.assertEqual(self.create()["end_date"], "2030-01-31")
		with self.assertRaisesRegex(Refused, "must extend"):
			self.api.renew_lease(lease["name"], "2029-12-01", "Shorten silently")

	def test_move_preserves_one_lease_and_complete_room_segments(self):
		lease = self.create()
		self.today = "2027-03-01"
		moved = self.api.move_lease(lease["name"], "102", self.today, "Tenant changed unit")
		self.assertEqual((moved["name"], moved["room"]), (lease["name"], "102"))
		self.assertEqual(len(moved["occupancy_segments"]), 2)
		old, current = moved["occupancy_segments"]
		self.assertEqual((old["room"], old["from_date"], old["to_date"]),
			("101", "2027-01-31", "2027-03-01"))
		self.assertEqual((current["room"], current["from_date"], current["to_date"]),
			("102", "2027-03-01", "2029-01-31"))
		self.assertEqual(self.store.records[("Room Block", old["room_block"])]["to_date"], "2029-01-31")
		self.assertEqual(old["handover_status"], "Pending")
		self.assertEqual(len(moved["pending_unit_handovers"]), 1)
		self.assertEqual(moved["schedule_total"], lease["schedule_total"])
		self.assertEqual(self.api.move_lease(lease["name"], "102", self.today, "Tenant changed unit"), moved)
		self.assertEqual(sum(dt == "Apartment Lease" for dt, _ in self.store.records), 1)

	def moved_lease(self):
		lease = self.create()
		self.today = "2027-03-01"
		moved = self.api.move_lease(lease["name"], "102", self.today, "Actual unit move")
		return moved, moved["occupancy_segments"][0]

	def test_vacated_unit_requires_separate_handover_while_new_unit_remains_held(self):
		moved, old = self.moved_lease()
		self.today = "2027-03-02"
		self.store.events = []
		ready = self.api.handover_unit(moved["name"], old["room_block"], self.today, "Old unit inspected ready")
		prior, current = ready["occupancy_segments"]
		self.assertEqual(prior["to_date"], "2027-03-01")  # actual meter occupancy is unchanged
		self.assertEqual((prior["handover_status"], prior["ready_date"]), ("Ready", "2027-03-02"))
		self.assertEqual(self.store.records[("Room Block", prior["room_block"])]["to_date"], "2027-03-02")
		self.assertEqual(self.store.records[("Room Block", current["room_block"])]["to_date"], "2029-01-31")
		self.assertEqual((ready["status"], ready["room"]), ("Active", "102"))
		self.assertEqual(ready["pending_unit_handovers"], [])
		self.assertEqual([event["action"] for event in ready["history"]], ["create", "move", "unit_handover"])
		events = self.store.events
		self.assertLess(events.index(("property_lock", "P")), events.index(("current_doc", "Room Block", old["room_block"])))
		self.assertEqual(self.api.handover_unit(moved["name"], old["room_block"], self.today, "Old unit inspected ready"), ready)
		with self.assertRaisesRegex(Refused, "cannot be changed"):
			self.api.handover_unit(moved["name"], old["room_block"], self.today, "Rewrite completed audit")

	def test_unresolved_work_or_ooo_cannot_release_vacated_unit(self):
		moved, old = self.moved_lease()
		before = copy.deepcopy(self.store.records)
		with patch.object(sys.modules["kamra.apartment_work_orders"], "assert_unit_handover_ready",
				side_effect=Refused("Old unit cleaning inspection is incomplete")):
			with self.assertRaisesRegex(Refused, "inspection"):
				self.api.handover_unit(moved["name"], old["room_block"], self.today, "Try release")
		self.assertEqual(self.store.records, before)
		self.store.records[("Room", "101")]["housekeeping_status"] = "Out of Order"
		before = copy.deepcopy(self.store.records)
		with self.assertRaisesRegex(Refused, "Out of Order"):
			self.api.handover_unit(moved["name"], old["room_block"], self.today, "Cleaning inspected")
		self.assertEqual(self.store.records, before)

	def test_unit_handover_cannot_target_current_unit_or_change_scope(self):
		moved, old = self.moved_lease()
		with self.assertRaisesRegex(Refused, "vacated unit"):
			self.api.handover_unit(moved["name"], moved["room_block"], self.today, "Do not release current unit")
		self.can_write = False
		with self.assertRaises(Refused):
			self.api.handover_unit(moved["name"], old["room_block"], self.today, "Read only")
		self.can_write, self.allowed = True, {"Q"}
		with self.assertRaises(Refused):
			self.api.handover_unit(moved["name"], old["room_block"], self.today, "Foreign property")

	def test_unit_handover_cannot_target_another_lease_block_at_same_property(self):
		moved, _ = self.moved_lease()
		self.store.records[("Room", "103")] = dict(name="103", property="P", room_number="103", room_type="RT")
		other = self.create(room="103", idempotency_key="another-lease-request")
		before = copy.deepcopy(self.store.records)
		with self.assertRaisesRegex(Refused, "vacated unit"):
			self.api.handover_unit(moved["name"], other["room_block"], self.today, "Foreign lease block")
		self.assertEqual(self.store.records, before)

	def test_unit_ready_date_cannot_precede_move_or_be_in_future(self):
		moved, old = self.moved_lease()
		before = copy.deepcopy(self.store.records)
		for day in ("2027-02-28", "2027-03-02"):
			with self.assertRaises(Refused):
				self.api.handover_unit(moved["name"], old["room_block"], day, "Invalid readiness date")
		self.assertEqual(self.store.records, before)

	def test_final_handover_cannot_silently_free_pending_old_units(self):
		moved, old = self.moved_lease()
		self.api.close_lease(moved["name"], self.today, "Tenant vacated current unit")
		before = copy.deepcopy(self.store.records)
		with self.assertRaisesRegex(Refused, "previously vacated"):
			self.api.handover_lease(moved["name"], self.today, "Try final release")
		self.assertEqual(self.store.records, before)
		self.api.handover_unit(moved["name"], old["room_block"], self.today, "Old unit inspected ready")
		closed = self.api.handover_lease(moved["name"], self.today, "Current unit inspected ready")
		self.assertEqual(closed["status"], "Closed")
		self.assertTrue(all(row["handover_status"] == "Ready" for row in closed["occupancy_segments"]))

	def test_failed_move_restores_old_hold_and_contract(self):
		lease = self.create()
		self.today = "2027-03-01"
		before = copy.deepcopy(self.store.records)
		self.store.fail_block = True
		with self.assertRaises(Refused):
			self.api.move_lease(lease["name"], "102", self.today, "Target unit unavailable")
		self.assertEqual(self.store.records, before)

	def test_move_today_only_and_closed_contract_cannot_move_or_renew(self):
		lease = self.create()
		self.today = "2027-03-01"
		for day in ("2027-02-28", "2027-03-02"):
			with self.assertRaises(Refused):
				self.api.move_lease(lease["name"], "102", day, "Not an actual move today")
		self.api.close_lease(lease["name"], self.today, "Moved out")
		with self.assertRaises(Refused):
			self.api.move_lease(lease["name"], "102", self.today, "Move after close")
		with self.assertRaises(Refused):
			self.api.renew_lease(lease["name"], "2030-01-31", "Renew after close")

	def test_handover_requires_close_and_actual_ready_date(self):
		lease = self.create()
		self.today = "2027-03-01"
		with self.assertRaises(Refused):
			self.api.handover_lease(lease["name"], self.today, "Skip moveout")
		self.api.close_lease(lease["name"], self.today, "Moved out")
		for day in ("2027-02-28", "2027-03-02"):
			with self.assertRaises(Refused):
				self.api.handover_lease(lease["name"], day, "Invalid ready date")
		self.assertEqual(self.store.records[("Room Block", lease["room_block"])]["to_date"], "2029-01-31")

	def test_unresolved_work_or_missing_inspection_keeps_handover_hold(self):
		lease = self.create()
		self.today = "2027-03-01"
		self.api.close_lease(lease["name"], self.today, "Moved out")
		before = copy.deepcopy(self.store.records)
		with patch.object(sys.modules["kamra.apartment_work_orders"], "assert_handover_ready",
				side_effect=Refused("Cleaning inspection is incomplete")):
			with self.assertRaisesRegex(Refused, "inspection"):
				self.api.handover_lease(lease["name"], self.today, "Try to return unit")
		self.assertEqual(self.store.records, before)

	def test_out_of_order_room_keeps_hold_after_completed_cleaning(self):
		lease = self.create()
		self.today = "2027-03-01"
		self.api.close_lease(lease["name"], self.today, "Moved out")
		self.store.records[("Room", "101")]["housekeeping_status"] = "Out of Order"
		before = copy.deepcopy(self.store.records)
		with self.assertRaisesRegex(Refused, "Out of Order"):
			self.api.handover_lease(lease["name"], self.today, "Cleaning inspected")
		self.assertEqual(self.store.records, before)
		self.assertEqual(self.store.records[("Room Block", lease["room_block"])]["to_date"], "2029-01-31")

	def test_meter_refusal_rolls_back_close_and_retains_room_hold(self):
		lease = self.create()
		self.today = "2027-03-01"
		before = copy.deepcopy(self.store.records)
		with patch.object(self.api, "_assert_meter_segments", side_effect=Refused("Existing reading after moveout")):
			with self.assertRaises(Refused):
				self.api.close_lease(lease["name"], self.today, "Invalid moveout history")
		self.assertEqual(self.store.records, before)

	def test_untrusted_flags_do_not_authorize_generic_document_save(self):
		lease = self.create()
		doc = self.store.get_doc("Apartment Lease", lease["name"])
		doc.flags.apartment_action = "release"
		with self.assertRaisesRegex(Refused, "Apartment screen"):
			doc.save()
		self.assertFalse(self.api.apartment_action_allowed(doc))

	def test_contract_identity_cannot_move_even_during_internal_action(self):
		lease = self.create()
		doc = self.store.get_doc("Apartment Lease", lease["name"])
		doc.tenant_name = "Mutated tenant"
		doc.flags.apartment_action = "close"
		with self.api._action("close"), self.assertRaisesRegex(Refused, "immutable"):
			doc.save()

	def test_schema_keeps_lease_unshareable_and_non_deletable(self):
		path = Path(__file__).parents[1] / "kamra/doctype/apartment_lease/apartment_lease.json"
		meta = json.loads(path.read_text())
		self.assertFalse(meta["allow_rename"])
		for permission in meta["permissions"]:
			self.assertFalse(permission.get("delete"))
			self.assertFalse(permission.get("share"))
		self.assertEqual(next(p for p in meta["permissions"] if p["role"] == "Revenue Manager").get("write"), None)


try:
	import frappe as site_frappe
	from frappe.tests import IntegrationTestCase
	from frappe.utils import add_days, nowdate
	_SITE_AVAILABLE = True
except ImportError:
	IntegrationTestCase = unittest.TestCase
	_SITE_AVAILABLE = False


def _disposable_site_enabled():
	if not _SITE_AVAILABLE:
		return False
	site = str(getattr(site_frappe.local, "site", "") or "")
	return bool(site and os.environ.get("KAMRA_APARTMENT_TEST_SITE") == site
		and (site.startswith("test_") or site.endswith(".test"))
		and site_frappe.conf.get("allow_tests"))


@unittest.skipUnless(_disposable_site_enabled(),
	"Requires explicit KAMRA_APARTMENT_TEST_SITE matching a test_* or *.test site with allow_tests enabled")
class ApartmentIntegrationTests(IntegrationTestCase):
	"""Run with bench on a disposable test site, never against tenant data."""
	def setUp(self):
		site_frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- synthetic test fixture
		self.property = site_frappe.get_doc({"doctype": "Property",
			"property_name": "TEST Apartment " + site_frappe.generate_hash(length=8)}).insert(ignore_permissions=True).name
		self.room_type = site_frappe.get_doc({"doctype": "Room Type", "property": self.property,
			"room_type_code": "APT", "room_type_name": "Apartment", "base_price": 1000}).insert(ignore_permissions=True).name
		self.room = site_frappe.get_doc({"doctype": "Room", "property": self.property,
			"room_type": self.room_type, "room_number": "101"}).insert(ignore_permissions=True).name
		self.start = add_days(nowdate(), 30)
		self.end = add_days(self.start, 730)
		self.user = "test-apartment-" + site_frappe.generate_hash(length=8) + "@apartment.test"
		site_frappe.get_doc({"doctype": "User", "email": self.user, "first_name": "TEST Apartment Staff",
			"enabled": 1, "user_type": "System User", "send_welcome_email": 0,
			"roles": [{"role": "Hotel Admin"}]}).insert(ignore_permissions=True)
		site_frappe.get_doc({"doctype": "User Permission", "user": self.user, "allow": "Property",
			"for_value": self.property, "apply_to_all_doctypes": 1}).insert(ignore_permissions=True)
		site_frappe.set_user(self.user)  # nosemgrep: frappe-setuser -- explicitly property-granted synthetic staff

	def inspected_cleaning(self, lease, room=None):
		from kamra.apartment_work_orders import (
			approve_order, assign_order, create_order, inspect_order, update_order,
		)
		result = create_order(lease, "cleaning", "TEST move-out cleaning", "TEST disposable-site fixture",
			idempotency_key="test-cleaning-" + site_frappe.generate_hash(length=16), room=room)
		order = next(row["name"] for row in result["orders"] if row["status"] == "PendingApproval")
		approve_order(order, "approve", "TEST office review")
		assign_order(order, self.user)
		update_order(order, "InProgress", "TEST synthetic work started")
		update_order(order, "ReadyForInspection", "TEST synthetic work completed", "TEST disposable-site evidence")
		inspect_order(order, "close", "TEST staff inspection passed")

	def lease(self):
		from kamra.apartment import create_lease
		return create_lease(self.property, self.room, "TEST Apartment Tenant", self.start,
			self.end, 6, "10000.00", "test-apartment-" + site_frappe.generate_hash(length=16))

	def reservation(self, *, room=None, offset=500, status="Confirmed"):
		guest = site_frappe.get_doc({"doctype": "Guest", "first_name": "TEST Apartment Guest"}).insert(ignore_permissions=True)
		return site_frappe.get_doc({"doctype": "Reservation", "property": self.property,
			"room_type": self.room_type, "room": room, "guest": guest.name,
			"check_in_date": add_days(self.start, offset), "check_out_date": add_days(self.start, offset + 1),
			"adults": 1, "status": status})

	def test_long_lease_blocks_assigned_and_unassigned_daily_bookings_after_night_366(self):
		self.lease()
		from kamra.api import available_rooms
		day = add_days(self.start, 500)
		self.assertEqual(available_rooms(self.property, self.room_type, day, day), [])
		with patch("kamra.siu.availability.has_active_sius", return_value=False):
			self.assertEqual(available_rooms(self.property, self.room_type, day, day), [])
		for room in (None, self.room):
			with self.subTest(room=room), self.assertRaises(site_frappe.ValidationError):
				self.reservation(room=room).insert(ignore_permissions=True)

	def test_unassigned_booking_prevents_taking_the_last_unit_after_night_366(self):
		self.reservation().insert(ignore_permissions=True)
		with self.assertRaises(site_frappe.ValidationError):
			self.lease()
		self.assertFalse(site_frappe.db.exists("Apartment Lease", {"property": self.property}))

	def test_generic_owned_block_release_and_lease_deletion_are_refused(self):
		lease = self.lease()
		block = site_frappe.get_doc("Room Block", lease["room_block"])
		block.block_status = "Released"
		with self.assertRaises(site_frappe.PermissionError):
			block.save(ignore_permissions=True)
		with self.assertRaises(site_frappe.PermissionError):
			site_frappe.delete_doc("Apartment Lease", lease["name"], ignore_permissions=True)

	def test_contract_end_returns_unit_to_daily_sale_without_handover(self):
		self.lease()
		self.reservation(room=self.room, offset=800).insert(ignore_permissions=True)

	def test_handover_end_boundary_returns_unit_to_daily_sale(self):
		from kamra.apartment import close_lease, handover_lease
		lease = self.lease()
		end = add_days(self.start, 500)
		with patch("kamra.apartment.nowdate", return_value=end):
			close_lease(lease["name"], end, "TEST synthetic move out")
			with self.assertRaises(site_frappe.ValidationError):
				self.reservation(room=self.room, offset=500).insert(ignore_permissions=True)
			with self.assertRaises(site_frappe.ValidationError):
				handover_lease(lease["name"], end, "TEST inspection missing")
			self.inspected_cleaning(lease["name"])
			handover_lease(lease["name"], end, "TEST synthetic room ready")
		self.reservation(room=self.room, offset=500).insert(ignore_permissions=True)
		with self.assertRaises(site_frappe.ValidationError):
			self.reservation(room=self.room, offset=499).insert(ignore_permissions=True)

	def test_room_block_rejects_overlap_and_pending_payment_bookings(self):
		self.reservation(room=self.room, status="Pending Payment").insert(ignore_permissions=True)
		with self.assertRaises(site_frappe.ValidationError):
			site_frappe.get_doc({"doctype": "Room Block", "property": self.property,
				"room": self.room, "from_date": self.start, "to_date": "9999-12-31",
				"reason": "Other", "block_status": "Active"}).insert(ignore_permissions=True)

	def test_group_hold_cannot_be_confirmed_over_a_lease(self):
		self.lease()
		with self.assertRaises(site_frappe.ValidationError):
			site_frappe.get_doc({"doctype": "Group Booking", "property": self.property,
				"group_name": "TEST blocked group", "status": "Confirmed",
				"check_in_date": add_days(self.start, 500), "check_out_date": add_days(self.start, 501),
				"blocks": [{"room_type": self.room_type, "rooms_blocked": 1, "block_rate": 0}]
			}).insert(ignore_permissions=True)

	def test_zero_monthly_rent_is_valid_without_financial_postings(self):
		from kamra.apartment import create_lease
		lease = create_lease(self.property, self.room, "TEST Zero Rent", self.start, self.end,
			1, "0.00", "test-zero-rent-" + site_frappe.generate_hash(length=16))
		self.assertEqual(lease["monthly_rent"], "0.00")
		self.assertEqual(lease["schedule_total"], "0.00")

	def test_room_move_retains_old_unit_until_its_inspected_handover(self):
		from kamra.apartment import handover_unit, move_lease
		from kamra.api import available_rooms
		new_room = site_frappe.get_doc({"doctype": "Room", "property": self.property,
			"room_type": self.room_type, "room_number": "102"}).insert(ignore_permissions=True).name
		lease = self.lease()
		move_date = add_days(self.start, 50)
		with patch("kamra.apartment.nowdate", return_value=move_date):
			moved = move_lease(lease["name"], new_room, move_date, "TEST actual room move")
			old = moved["occupancy_segments"][0]
			self.assertEqual(str(site_frappe.db.get_value("Room Block", old["room_block"], "to_date")), str(self.end))
			self.assertTrue(available_rooms(self.property, self.room_type, add_days(self.end, 10), add_days(self.end, 11)))
			with self.assertRaises(site_frappe.ValidationError):
				self.reservation(room=new_room, offset=500).insert(ignore_permissions=True)
			with self.assertRaises(site_frappe.ValidationError):
				self.reservation(room=self.room, offset=500).insert(ignore_permissions=True)
			with self.assertRaises(site_frappe.ValidationError):
				handover_unit(lease["name"], old["room_block"], move_date, "TEST inspection missing")
			self.inspected_cleaning(lease["name"], room=self.room)
			handover_unit(lease["name"], old["room_block"], move_date, "TEST old unit ready")
		self.reservation(room=self.room, offset=500).insert(ignore_permissions=True)
		with self.assertRaises(site_frappe.ValidationError):
			self.reservation(room=new_room, offset=500).insert(ignore_permissions=True)


if __name__ == "__main__":
	unittest.main()
