"""Synthetic raw-meter contract tests; no database, network or financial records.

The fake store exercises service calls, immutable-event guards and rollback.
Native Frappe permissions, SQL locks and DocType install require site tests.
"""

import copy
import importlib.util
import inspect
import json
import sys
import types
import unittest
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal, localcontext
from functools import wraps
from pathlib import Path
from unittest.mock import patch


class Refused(Exception):
	pass


class Row(dict):
	def __getattr__(self, name):
		return self.get(name)

	def __setattr__(self, name, value):
		self[name] = value


class ReadingDocument:
	def __init__(self, owner, values, new=True):
		self.__dict__.update(values)
		self._owner, self._new = owner, new
		self.flags = types.SimpleNamespace()

	def get(self, name):
		return self.__dict__.get(name)

	def is_new(self):
		return self._new

	def as_dict(self):
		return {k: v for k, v in self.__dict__.items() if not k.startswith("_") and k != "flags"}

	def insert(self, **kwargs):
		self._owner.api.validate_reading(self)
		if self._owner.fail_insert:
			raise Refused("Synthetic insert failure")
		self.name = "READ-" + str(len(self._owner.readings) + 1)
		self._owner.readings.append(self.as_dict())
		self._new = False
		return self


class ApartmentMeterTests(unittest.TestCase):
	def setUp(self):
		self.readings, self.events = [], []
		self.allowed = {"P"}
		self.can_write, self.fail_insert = True, False
		self.lease = Row(name="LEASE-1", property="P", room="101", status="Active",
			segments=[dict(room="101", from_date="2026-01-01", to_date="2026-12-01", room_block="B1")])
		self.frappe = types.ModuleType("frappe")
		self.frappe._ = lambda text: text
		self.frappe.PermissionError = Refused
		self.frappe.throw = self.refuse
		self.frappe.whitelist = lambda **kw: lambda fn: fn
		self.frappe.has_permission = lambda dt, ptype, **kw: ptype == "read" or self.can_write
		self.frappe.session = types.SimpleNamespace(user="staff@example.test")
		self.frappe.get_doc = self.get_doc
		self.frappe.get_all = self.get_all
		self.frappe.db = types.SimpleNamespace(get_values=self.current_readings)
		utils = types.ModuleType("frappe.utils")
		utils.getdate = lambda value=None: date.fromisoformat(value) if value else date(2026, 11, 26)
		utils.now_datetime = lambda: datetime(2026, 11, 26, 12)
		authz = types.ModuleType("kamra.authz")
		authz.assert_property_access = self.scope
		authz.require_perm = self.permission
		access = types.ModuleType("kamra.apartment_access")
		access.assert_property_access = self.scope
		apartment = types.ModuleType("kamra.apartment")
		apartment._atomic = self.atomic
		apartment._locked_lease = self.locked_lease
		apartment._room = self.room
		apartment.lease_segments = lambda doc: copy.deepcopy(doc.segments)
		self.modules = patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": utils,
			"kamra.authz": authz, "kamra.apartment": apartment, "kamra.apartment_access": access})
		self.modules.start()
		self.addCleanup(self.modules.stop)
		spec = importlib.util.spec_from_file_location("synthetic_apartment_meters",
			Path(__file__).parents[1] / "apartment_meters.py")
		self.api = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(self.api)

	@staticmethod
	def refuse(message, *args, **kwargs):
		raise Refused(message)

	def scope(self, property):
		if property not in self.allowed:
			raise Refused("Property denied")

	def permission(self, doctype, ptype, scope=None):
		def decorate(fn):
			@wraps(fn)
			def call(*args, **kwargs):
				if ptype == "write" and not self.can_write:
					raise Refused("Write denied")
				values = inspect.signature(fn).bind(*args, **kwargs).arguments
				if values.get("lease") != self.lease.name:
					raise Refused("Lease denied")
				self.scope(self.lease.property)
				return fn(*args, **kwargs)
			call._kamra_perm = (doctype, ptype)
			return call
		return decorate

	@contextmanager
	def atomic(self):
		before = copy.deepcopy(self.readings)
		try:
			yield
		except Exception:
			self.readings = before
			self.events.append("rollback")
			raise

	def locked_lease(self, lease):
		self.scope(self.lease.property)
		if lease != self.lease.name:
			raise Refused("Lease denied")
		self.events.append("lease_property_lock")
		return self.lease

	def room(self, property, room, **kwargs):
		self.scope(property)
		if room not in ("101", "102"):
			raise Refused("Room property denied")
		return Row(name=room, room_number=room, property=property)

	def get_doc(self, doctype, name=None, **kwargs):
		if isinstance(doctype, dict):
			self.assertEqual(doctype["doctype"], "Apartment Meter Reading")
			return ReadingDocument(self, copy.deepcopy(doctype))
		self.assertEqual(doctype, "Apartment Lease")
		self.assertEqual(name, self.lease.name)
		return self.lease

	def get_all(self, doctype, *, filters, fields, **kwargs):
		self.assertEqual(doctype, "Apartment Meter Reading")
		self.assertEqual(filters, {"lease": self.lease.name, "property": self.lease.property})
		self.events.append("readings_read")
		return [Row({key: row.get(key) for key in fields}) for row in copy.deepcopy(self.readings)
			if all(row.get(k) == value for k, value in filters.items())]

	def current_readings(self, doctype, filters, fields, *, for_update=False, **kwargs):
		self.assertTrue(for_update)
		self.events.append("current_meter_read")
		return self.get_all(doctype, filters=filters, fields=fields)

	def record(self, reading_date="2026-01-01", water="100", electricity="1000", kind="initial", **kwargs):
		values = dict(lease=self.lease.name, reading_date=reading_date, water=water,
			electricity=electricity, kind=kind, reference="Synthetic meter photo", idempotency_key="key-" + reading_date)
		values.update(kwargs)
		return self.api.record_reading(**values)

	def test_initial_and_period_values_and_deltas_are_decimal_quantities(self):
		initial = self.record()
		self.assertIsNone(initial["readings"][0]["water_delta"])
		result = self.record("2026-02-01", "105.125", "1010.500", "period")
		self.assertEqual(result["latest_deltas"][0]["water_delta"], "5.125")
		self.assertEqual(result["latest_deltas"][0]["electricity_delta"], "10.500")
		self.assertEqual(result["readings"][-1]["previous_reading"], "READ-1")
		self.assertEqual(result["readings"][-1]["recorded_by"], "staff@example.test")
		self.assertFalse(set(result["readings"][-1]) & {"request_hash", "idempotency_key", "reading_key"})

	def test_only_one_raw_event_doctype_is_written(self):
		self.record()
		self.assertEqual(len(self.readings), 1)
		self.assertEqual(self.readings[0]["doctype"], "Apartment Meter Reading")
		self.assertFalse(set(self.readings[0]) & {"amount", "tariff", "folio", "invoice", "payment"})
		self.assertEqual(self.events[0], "lease_property_lock")
		self.assertLess(self.events.index("lease_property_lock"), self.events.index("current_meter_read"))

	def test_idempotency_replay_reuses_event_and_changed_payload_refuses(self):
		first = self.record()
		self.assertEqual(self.record(), first)
		self.assertEqual(len(self.readings), 1)
		with self.assertRaisesRegex(Refused, "different meter readings"):
			self.record(water="101")
		self.assertEqual(len(self.readings), 1)

	def test_same_date_other_key_and_kind_is_not_a_second_read(self):
		self.record()
		with self.assertRaisesRegex(Refused, "already exists"):
			self.record(kind="period", idempotency_key="another-request")

	def test_decreasing_water_or_electricity_and_reset_refused(self):
		self.record()
		for water, power in (("99.999", "1001"), ("101", "999.999"), ("0", "0")):
			with self.subTest(water=water), self.assertRaisesRegex(Refused, "cannot decrease"):
				self.record("2026-02-01", water, power, "period")
		self.assertEqual(len(self.readings), 1)

	def test_backdated_observation_checks_both_neighbors_and_recomputes_deltas(self):
		self.record()
		self.record("2026-03-01", "120", "1020", "period")
		with self.assertRaisesRegex(Refused, "cannot decrease"):
			self.record("2026-02-01", "121", "1021", "period")
		result = self.record("2026-02-01", "110", "1010", "period")
		self.assertEqual([row["water_delta"] for row in result["readings"]], [None, "10.000", "10.000"])

	def test_move_final_old_unit_and_initial_new_unit_have_independent_baselines(self):
		self.lease.segments = [
			dict(room="101", from_date="2026-01-01", to_date="2026-03-01", room_block="B1"),
			dict(room="102", from_date="2026-03-01", to_date="2026-12-01", room_block="B2")]
		self.record()
		out = self.record("2026-03-01", "120", "1020", "final")
		self.assertEqual(out["readings"][-1]["room"], "101")
		out = self.record("2026-03-01", "5", "50", "initial", idempotency_key="move-new-initial")
		self.assertEqual(len(out["latest_deltas"]), 2)
		self.assertEqual(out["readings"][-1]["room"], "102")
		self.assertIsNone(out["readings"][-1]["water_delta"])
		self.assertEqual(out["latest_deltas"][0]["water_delta"], "20.000")

	def test_renewal_same_lease_and_unit_keeps_baseline(self):
		self.record()
		self.lease.segments[0]["to_date"] = "2028-01-01"
		out = self.record("2026-11-26", "130", "1030", "period")
		self.assertEqual(len(out["latest_deltas"]), 1)
		self.assertEqual(out["latest_deltas"][0]["water_delta"], "30.000")

	def test_historical_read_after_closed_preserves_lease_identity(self):
		self.lease.status = "Closed"
		self.lease.segments[0]["to_date"] = "2026-02-01"
		self.record()
		out = self.record("2026-02-01", "110", "1010", "final")
		self.assertEqual(out["readings"][-1]["lease"], self.lease.name)

	def test_final_is_moveout_not_later_cleaning_hold(self):
		self.lease.status = "Handover Pending"
		self.lease.close_date = "2026-02-01"
		self.lease.segments[0]["to_date"] = "9999-12-31"
		self.record()
		out = self.record("2026-02-01", "110", "1010", "final")
		self.assertEqual(out["latest_deltas"][0]["segment_end"], "2026-02-01")
		with self.assertRaisesRegex(Refused, "actual occupancy"):
			self.record("2026-02-02", "111", "1011", "period")
		self.lease.status = "Closed"
		self.lease.segments[0]["to_date"] = "2026-02-04"
		self.assertEqual(self.api.list_readings(self.lease.name)["latest_deltas"][0]["segment_end"], "2026-02-01")

	def test_reading_dates_and_kinds_must_match_actual_occupancy(self):
		for day, kind in (("2025-12-31", "period"), ("2026-02-01", "initial"),
			("2026-02-01", "final"), ("2026-12-01", "period"), ("2026-01-01", "reset"),
			("2026-11-27", "period"), ("2026-1-01", "initial"), ("2026-02-30", "period")):
			with self.subTest(day=day, kind=kind), self.assertRaises(Refused):
				self.record(day, kind=kind)
		self.assertEqual(self.readings, [])

	def test_missing_or_ambiguous_unit_occupancy_refuses(self):
		self.lease.segments.append(dict(self.lease.segments[0], room="102", room_block="B2"))
		with self.assertRaisesRegex(Refused, "one actual occupancy"):
			self.record()

	def test_invalid_quantities_are_refused_without_rounding(self):
		for value in ("-0.001", "1.0001", "NaN", "Infinity", True, "", None, [], "1000000000000"):
			with self.subTest(value=value), self.assertRaises(Refused):
				self.record(water=value)
		self.assertEqual(self.readings, [])

	def test_decimal_context_and_negative_zero_do_not_change_storage(self):
		with localcontext() as context:
			context.prec = 6
			result = self.record(water=Decimal("-0.000"), electricity="999999999999.999")
		self.assertEqual(result["readings"][0]["water"], "0.000")
		self.assertEqual(result["readings"][0]["electricity"], "999999999999.999")

	def test_cross_property_foreign_lease_and_read_only_user_refused(self):
		self.allowed = set()
		for operation in (lambda: self.record(), lambda: self.api.list_readings(self.lease.name)):
			with self.assertRaisesRegex(Refused, "Property denied"):
				operation()
		self.allowed = {"P"}
		with self.assertRaisesRegex(Refused, "Lease denied"):
			self.record(lease="FOREIGN")
		self.can_write = False
		with self.assertRaisesRegex(Refused, "Write denied"):
			self.record()
		self.assertEqual(self.api.list_readings(self.lease.name), {"readings": [], "latest_deltas": []})

	def test_foreign_room_in_occupancy_history_cannot_receive_a_reading(self):
		self.lease.segments[0]["room"] = "FOREIGN-ROOM"
		with self.assertRaisesRegex(Refused, "Room property denied"):
			self.record()
		self.assertEqual(self.readings, [])

	def test_context_guard_refuses_forged_flags_and_existing_document(self):
		self.record()
		doc = ReadingDocument(self, self.readings[0], new=False)
		doc.flags.apartment_meter_action = doc.idempotency_key
		with self.api._action(doc.idempotency_key), self.assertRaisesRegex(Refused, "immutable"):
			self.api.validate_reading(doc)
		doc._new = True
		with self.assertRaisesRegex(Refused, "immutable"):
			self.api.validate_reading(doc)

	def test_insert_failure_rolls_back_and_resets_private_context(self):
		self.fail_insert = True
		with self.assertRaisesRegex(Refused, "insert failure"):
			self.record()
		self.assertEqual(self.readings, [])
		self.assertIsNone(self.api._ACTION.get())
		self.assertIn("rollback", self.events)

	def test_occupancy_change_cannot_strand_reading_but_can_extend_renewal(self):
		self.record()
		self.record("2026-02-01", "110", "1010", "period")
		with self.assertRaisesRegex(Refused, "exclude an immutable"):
			self.api.assert_occupancy_change(self.lease, [dict(self.lease.segments[0], to_date="2026-01-31")])
		self.api.assert_occupancy_change(self.lease, [dict(self.lease.segments[0], to_date="2029-01-01")])

	def test_schema_has_raw_quantities_unique_keys_and_no_delete_permission(self):
		path = Path(__file__).parents[1] / "kamra/doctype/apartment_meter_reading/apartment_meter_reading.json"
		schema = json.loads(path.read_text())
		fields = {field["fieldname"]: field for field in schema["fields"]}
		self.assertEqual(fields["water"]["fieldtype"], "Data")
		self.assertTrue(fields["reading_key"]["unique"])
		self.assertTrue(fields["idempotency_key"]["unique"])
		self.assertTrue(all(not row.get("delete") and not row.get("write") for row in schema["permissions"]))
		self.assertFalse(set(fields) & {"amount", "rate", "tariff", "folio", "invoice", "payment"})


class BuildingMeterTests(unittest.TestCase):
	def setUp(self):
		self.readings = []
		self.allowed = {"BLDG-A"}
		self.can_write, self.fail_insert = True, False
		self.rooms = [
			Row(name=f"BLDG-A-{101 + i}", room_number=str(101 + i), property="BLDG-A", floor=str((i // 10) + 1), room_type="STD")
			for i in range(38)
		]
		self.leases = {
			f"LEASE-{101 + i}": Row(
				name=f"LEASE-{101 + i}",
				property="BLDG-A",
				room=f"BLDG-A-{101 + i}",
				status="Active",
				segments=[dict(room=f"BLDG-A-{101 + i}", from_date="2026-01-01", to_date="2026-12-31", room_block=f"B-{101 + i}")],
			)
			for i in range(38)
		}
		self.frappe = types.ModuleType("frappe")
		self.frappe._ = lambda text: text
		self.frappe.PermissionError = Refused
		self.frappe.throw = self.refuse
		self.frappe.whitelist = lambda **kw: lambda fn: fn
		self.frappe.has_permission = lambda dt, ptype, **kw: ptype == "read" or self.can_write
		self.frappe.session = types.SimpleNamespace(user="staff@example.test")
		self.frappe.get_doc = self.get_doc
		self.frappe.get_all = self.get_all
		self.frappe.db = types.SimpleNamespace(get_values=self.current_readings)
		utils = types.ModuleType("frappe.utils")
		utils.getdate = lambda value=None: date.fromisoformat(value) if value else date(2026, 11, 26)
		utils.now_datetime = lambda: datetime(2026, 11, 26, 12)
		authz = types.ModuleType("kamra.authz")
		authz.assert_property_access = self.scope
		authz.require_perm = self.permission
		access = types.ModuleType("kamra.apartment_access")
		access.assert_property_access = self.scope
		apartment = types.ModuleType("kamra.apartment")
		apartment._atomic = self.atomic
		apartment._locked_lease = self.locked_lease
		apartment._room = self.room
		apartment.lease_segments = lambda doc: copy.deepcopy(doc.segments)
		self.modules = patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": utils,
			"kamra.authz": authz, "kamra.apartment": apartment, "kamra.apartment_access": access})
		self.modules.start()
		self.addCleanup(self.modules.stop)
		spec = importlib.util.spec_from_file_location("synthetic_building_meters",
			Path(__file__).parents[1] / "apartment_meters.py")
		self.api = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(self.api)

	@staticmethod
	def refuse(message, *args, **kwargs):
		raise Refused(message)

	def scope(self, property):
		if property not in self.allowed:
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
				elif "lease" in values:
					lease = self.leases.get(values["lease"])
					if not lease:
						raise Refused("Lease denied")
					self.scope(lease.property)
				return fn(*args, **kwargs)
			return call
		return decorate

	@contextmanager
	def atomic(self):
		before = copy.deepcopy(self.readings)
		try:
			yield
		except Exception:
			self.readings = before
			raise

	def locked_lease(self, lease):
		doc = self.leases.get(lease)
		if not doc:
			raise Refused("Lease denied")
		self.scope(doc.property)
		return doc

	def room(self, property, room, **kwargs):
		self.scope(property)
		for row in self.rooms:
			if row.name == room and row.property == property:
				return row
		raise Refused("Room property denied")

	def get_doc(self, doctype, name=None, **kwargs):
		if isinstance(doctype, dict):
			return ReadingDocument(self, copy.deepcopy(doctype))
		if doctype == "Apartment Lease":
			doc = self.leases.get(name)
			if not doc:
				raise Refused("Lease denied")
			return doc
		raise Refused("Unknown doctype")

	@staticmethod
	def _match_filter(row, key, expected):
		actual = row.get(key)
		if isinstance(expected, (list, tuple)) and len(expected) == 2:
			op, val = expected
			if op == "in":
				return actual in val
			if op == "<=":
				return str(actual) <= str(val)
		return actual == expected

	def get_all(self, doctype, *, filters, fields, **kwargs):
		if doctype == "Room":
			return [Row({k: r.get(k) for k in fields}) for r in self.rooms if all(self._match_filter(r, fk, fv) for fk, fv in filters.items())]
		if doctype == "Apartment Lease":
			return [Row({k: l.get(k) for k in fields}) for l in self.leases.values() if all(self._match_filter(l, fk, fv) for fk, fv in filters.items())]
		if doctype == "Apartment Meter Reading":
			return [Row({k: row.get(k) for k in fields}) for row in copy.deepcopy(self.readings)
				if all(self._match_filter(row, fk, fv) for fk, fv in filters.items())]
		return []

	def current_readings(self, doctype, filters, fields, *, for_update=False, **kwargs):
		return self.get_all(doctype, filters=filters, fields=fields)

	def test_38_rooms_building_matches_room_detail_services(self):
		listing = self.api.list_building_meters("BLDG-A", "2026-01-01")
		self.assertEqual(len(listing["rooms"]), 38)
		entries = [
			{
				"room": f"BLDG-A-{101 + i}",
				"water": f"{10 + i}.{i:03d}",
				"electricity": f"{100 + i * 3}.500",
				"idempotency_key": f"bulk-2026-01-01-{101 + i}",
			}
			for i in range(38)
		]
		res = self.api.record_building_readings("BLDG-A", "2026-01-01", entries)
		self.assertEqual(res["saved_count"], 38)
		self.assertEqual(res["error_count"], 0)
		self.assertEqual(len(self.readings), 38)

		reloaded = self.api.list_building_meters("BLDG-A", "2026-01-01")
		self.assertEqual(len(reloaded["rooms"]), 38)
		for i, row in enumerate(reloaded["rooms"]):
			expected_water = f"{10 + i}.{i:03d}"
			expected_elec = f"{100 + i * 3}.500"
			self.assertEqual(row["water"], expected_water)
			self.assertEqual(row["electricity"], expected_elec)
			detail = self.api.list_readings(f"LEASE-{101 + i}")
			self.assertEqual(len(detail["readings"]), 1)
			self.assertEqual(detail["readings"][0]["room"], f"BLDG-A-{101 + i}")
			self.assertEqual(detail["readings"][0]["water"], expected_water)
			self.assertEqual(detail["readings"][0]["electricity"], expected_elec)

	def test_single_room_blank_zero_and_duplicate_save(self):
		entries = [
			{"room": "BLDG-A-101", "water": "0", "electricity": "0", "idempotency_key": "k-101-zero"},
			{"room": "BLDG-A-102", "water": "", "electricity": "", "idempotency_key": "k-102-blank"},
			{"room": "BLDG-A-103", "water": None, "electricity": None, "idempotency_key": "k-103-none"},
		]
		first = self.api.record_building_readings("BLDG-A", "2026-01-01", entries)
		self.assertEqual(first["saved_count"], 1)
		self.assertEqual(first["skipped_count"], 2)
		self.assertEqual(first["error_count"], 0)
		self.assertEqual(len(self.readings), 1)
		detail = self.api.list_readings("LEASE-101")
		self.assertEqual(detail["readings"][0]["water"], "0.000")
		self.assertEqual(detail["readings"][0]["electricity"], "0.000")

		replay = self.api.record_building_readings("BLDG-A", "2026-01-01", [entries[0]])
		self.assertEqual(replay["saved_count"], 1)
		self.assertEqual(len(self.readings), 1)

	def test_row_errors_and_retry_only_failed_without_duplicates(self):
		self.api.record_building_readings("BLDG-A", "2026-01-01", [
			{"room": "BLDG-A-101", "water": "50", "electricity": "500", "idempotency_key": "init-101"},
			{"room": "BLDG-A-102", "water": "60", "electricity": "600", "idempotency_key": "init-102"},
		])
		batch = [
			{"room": "BLDG-A-101", "water": "40", "electricity": "510", "idempotency_key": "p-101-bad"},
			{"room": "BLDG-A-102", "water": "65", "electricity": "620", "idempotency_key": "p-102-ok"},
			{"room": "BLDG-A-103", "water": "10", "electricity": "", "idempotency_key": "p-103-half"},
		]
		res = self.api.record_building_readings("BLDG-A", "2026-02-01", batch)
		self.assertEqual(res["saved_count"], 1)
		self.assertEqual(res["error_count"], 2)
		by_room = {r["room"]: r for r in res["results"]}
		self.assertEqual(by_room["BLDG-A-102"]["status"], "saved")
		self.assertEqual(by_room["BLDG-A-101"]["status"], "error")
		self.assertIn("cannot decrease", by_room["BLDG-A-101"]["error"])
		self.assertEqual(by_room["BLDG-A-103"]["status"], "error")

		retry = self.api.record_building_readings("BLDG-A", "2026-02-01", [
			{"room": "BLDG-A-101", "water": "55", "electricity": "510", "idempotency_key": "p-101-fixed"},
		])
		self.assertEqual(retry["saved_count"], 1)
		self.assertEqual(retry["error_count"], 0)
		self.assertEqual(len(self.readings), 4)

	def test_building_and_room_permissions(self):
		self.allowed = set()
		with self.assertRaisesRegex(Refused, "Property denied"):
			self.api.list_building_meters("BLDG-A", "2026-01-01")
		self.allowed = {"BLDG-A"}
		self.can_write = False
		with self.assertRaisesRegex(Refused, "Write denied"):
			self.api.record_building_readings("BLDG-A", "2026-01-01", [])
		self.can_write = True
		res = self.api.record_building_readings("BLDG-A", "2026-01-01", [
			{"room": "FOREIGN-999", "water": "10", "electricity": "20", "idempotency_key": "foreign-1"},
		])
		self.assertEqual(res["error_count"], 1)
		self.assertIn("Room property denied", res["results"][0]["error"])

	def test_list_building_meters_avoids_n_plus_1_get_doc_and_scopes_readings(self):
		# Populate occupancy_segments directly on lease rows as real Frappe DB returns
		for lease in self.leases.values():
			lease["occupancy_segments"] = json.dumps(lease["segments"])
		# Also add a future lease that must be skipped
		self.leases["LEASE-FUTURE"] = Row(
			name="LEASE-FUTURE",
			property="BLDG-A",
			room="BLDG-A-101",
			status="Active",
			start_date="2026-06-01",
			occupancy_segments=json.dumps([dict(room="BLDG-A-101", from_date="2026-06-01", to_date="2026-12-01", room_block="B-FUT")]),
		)
		get_doc_calls = []
		orig_get_doc = self.frappe.get_doc
		def tracked_get_doc(doctype, name=None, **kw):
			if doctype == "Apartment Lease":
				get_doc_calls.append(name)
			return orig_get_doc(doctype, name, **kw)
		self.frappe.get_doc = tracked_get_doc
		sys.modules["kamra.apartment"].lease_segments = lambda doc: json.loads(doc["occupancy_segments"])
		listing = self.api.list_building_meters("BLDG-A", "2026-01-01")
		self.assertEqual(len(listing["rooms"]), 38)
		self.assertEqual(get_doc_calls, [])


if __name__ == "__main__":
	unittest.main()
