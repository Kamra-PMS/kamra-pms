"""Run real Apartment deposit functions with isolated synthetic Frappe doubles.

No Frappe site, database, tenant data, network, or financial writer is used.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import sys
import types
import unittest
from datetime import datetime
from functools import wraps
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class ValidationError(Exception):
	pass


class PermissionDenied(ValidationError):
	pass


class MissingDocument(ValidationError):
	pass


class Row(dict):
	def __getattr__(self, name):
		try:
			return self[name]
		except KeyError:
			raise AttributeError(name) from None

	def __setattr__(self, name, value):
		self[name] = value


class FakeDB:
	def __init__(self, env):
		self.env = env
		self.points = {}
		self.queries = []

	def get_value(self, doctype, name, field):
		if doctype != "Apartment Lease" or field != "property":
			raise AssertionError("Unexpected database access")
		return self.env.leases.get(name, {}).get(field)

	def savepoint(self, point):
		self.points[point] = copy.deepcopy(self.env.events)

	def rollback(self, save_point):
		self.env.events = self.points[save_point]

	def sql(self, query, args, as_dict=False):
		self.queries.append(query)
		if "tabApartment Deposit Entry" not in query or "FOR UPDATE" not in query:
			raise AssertionError("Writer must make a current locking read of deposit facts")
		return [Row(row) for row in self.env.events if row.lease == args[0]]


class FakeEntry(Row):
	def is_new(self):
		return not self.get("_saved", False)

	def insert(self, ignore_permissions=False):
		self.env.module.validate_deposit_entry(self)
		self.name = "ADE-" + str(len(self.env.events) + 1)
		self._saved = True
		self.env.events.append(Row({k: v for k, v in self.items() if k not in ("env", "_saved")}))
		if self.env.fail_after_insert:
			raise ValidationError("Synthetic insert failure")
		return self


class Environment:
	def __init__(self):
		self.events = []
		self.leases = {
			"L1": Row(name="L1", property="P1", room="101", status="Active"),
			"L2": Row(name="L2", property="P1", room="102", status="Active"),
			"L3": Row(name="L3", property="P2", room="201", status="Active"),
		}
		self.allowed_properties = {"P1"}
		self.roles = ["Hotel Admin"]
		self.can_read = True
		self.can_write = True
		self.fail_after_insert = False
		self.on_locked_lease = None
		self.locked_leases = []
		self.db = FakeDB(self)
		self.frappe = types.ModuleType("frappe")
		self.frappe._ = lambda value: value
		self.frappe.PermissionError = PermissionDenied
		self.frappe.DoesNotExistError = MissingDocument
		self.frappe.session = Row(user="staff@example.invalid")
		self.frappe.get_roles = lambda user=None: self.roles
		self.frappe.db = self.db
		self.frappe.throw = self.throw
		self.frappe.get_doc = self.get_doc
		self.frappe.get_all = self.get_all
		self.frappe.has_permission = lambda *args, **kwargs: self.can_write
		self.frappe.whitelist = lambda *args, **kwargs: lambda fn: fn
		utils = types.ModuleType("frappe.utils")
		utils.now_datetime = lambda: datetime(2026, 11, 26, 10, 30, 0)
		authz = types.ModuleType("kamra.authz")
		authz.assert_property_access = self.assert_property_access
		authz.require_perm = self.require_perm
		permissions = types.ModuleType("frappe.core.doctype.user_permission.user_permission")
		permissions.get_user_permissions = lambda user: {
			"Property": [{"doc": property} for property in self.allowed_properties],
		}
		self.imports = {"frappe": self.frappe, "frappe.utils": utils, "kamra.authz": authz,
			"frappe.core.doctype.user_permission.user_permission": permissions}
		with patch.dict(sys.modules, self.imports):
			spec = importlib.util.spec_from_file_location("_apartment_deposit_access_tested", ROOT / "apartment_access.py")
			access = importlib.util.module_from_spec(spec)
			spec.loader.exec_module(access)
			self.imports["kamra.apartment_access"] = access
		with patch.dict(sys.modules, self.imports):
			spec = importlib.util.spec_from_file_location("_apartment_deposit_tested", ROOT / "apartment_deposit.py")
			self.module = importlib.util.module_from_spec(spec)
			spec.loader.exec_module(self.module)
		read = self.module.deposit_position
		@wraps(read)
		def scoped_read(*args, **kwargs):
			with patch.dict(sys.modules, self.imports):
				return read(*args, **kwargs)
		self.module.deposit_position = scoped_read

	@staticmethod
	def throw(message, exc=ValidationError):
		raise exc(message)

	def assert_property_access(self, property):
		if property not in self.allowed_properties:
			raise PermissionDenied("Property denied")

	def require_perm(self, doctype, permission, scope=None):
		if doctype != "Apartment Lease" or scope != {"lease": "Apartment Lease"}:
			raise AssertionError("Apartment deposit endpoints must use scoped lease permissions")
		def decorate(fn):
			@wraps(fn)
			def wrapped(*args, **kwargs):
				if not (self.can_write if permission == "write" else self.can_read):
					raise PermissionDenied("Lease permission denied")
				return fn(*args, **kwargs)
			return wrapped
		return decorate

	def get_doc(self, doctype, name=None, for_update=False):
		if isinstance(doctype, dict):
			if doctype.get("doctype") != "Apartment Deposit Entry":
				raise AssertionError("No financial documents may be created")
			return FakeEntry(doctype, env=self)
		if doctype != "Apartment Lease":
			raise AssertionError("No financial writer may be accessed")
		if name not in self.leases:
			raise MissingDocument(name)
		if for_update:
			self.locked_leases.append(name)
			if self.on_locked_lease:
				callback, self.on_locked_lease = self.on_locked_lease, None
				callback()
		return self.leases[name]

	def get_all(self, doctype, filters, **kwargs):
		if doctype != "Apartment Deposit Entry":
			raise AssertionError("Unexpected document query")
		return [Row(row) for row in self.events if row.lease == filters["lease"]]

	def record(self, kind="Receipt", amount="1000.00", key="request-0001", lease="L1", **kwargs):
		with patch.dict(sys.modules, self.imports):
			return self.module.record_deposit_event(
				lease, kind, amount, kwargs.pop("reference", "proof-" + key),
				kwargs.pop("reason", "Staff confirmed external transaction"), key, **kwargs)


class ApartmentDepositTestCase(unittest.TestCase):
	def setUp(self):
		self.env = Environment()

	def test_receipt_and_all_closing_deductions_remain_separate(self):
		self.env.record()
		self.env.record("Withheld", "100", "damage-001", reason="Broken lamp", evidence="photo:lamp")
		self.env.record("Applied", "200", "applied-01", reason="Agreed final utility balance")
		out = self.env.record("RefundConfirmed", "300", "refund-001", reference="bank-proof-300")
		self.assertEqual({k: out[k] for k in ("received", "withheld", "applied", "refunded", "held")},
		                 dict(received="1000.00", withheld="100.00", applied="200.00", refunded="300.00", held="400.00"))
		self.assertTrue(out["nonposting"])
		self.assertEqual(out["events"][1]["reason"], "Broken lamp")
		self.assertEqual(out["events"][1]["evidence"], "photo:lamp")
		self.assertEqual(out["events"][-1]["reference"], "bank-proof-300")
		self.assertEqual(out["events"][-1]["recorded_by"], "staff@example.invalid")

	def test_empty_position_has_explicit_zero_money_strings(self):
		out = self.env.module.deposit_position("L1")
		self.assertEqual(out["received"], "0.00")
		self.assertEqual(out["held"], "0.00")
		self.assertEqual(out["events"], [])

	def test_partial_then_full_refund_reaches_zero_without_negative_values(self):
		self.env.record()
		self.assertEqual(self.env.record("RefundConfirmed", 400, "refund-400")["held"], "600.00")
		out = self.env.record("RefundConfirmed", 600, "refund-600")
		self.assertEqual((out["refunded"], out["held"]), ("1000.00", "0.00"))
		with self.assertRaisesRegex(ValidationError, "exceeds"):
			self.env.record("RefundConfirmed", "0.01", "refund-over")

	def test_over_withheld_applied_or_refunded_never_inserts(self):
		self.env.record()
		for kind in ("Withheld", "Applied", "RefundConfirmed"):
			with self.subTest(kind=kind), self.assertRaisesRegex(ValidationError, "exceeds"):
				self.env.record(kind, "1000.01", "over-" + kind)
		self.assertEqual(len(self.env.events), 1)

	def test_fully_applied_or_withheld_money_cannot_be_refunded(self):
		for kind in ("Applied", "Withheld"):
			with self.subTest(kind=kind):
				self.setUp()
				self.env.record()
				out = self.env.record(kind, 1000, "deduct-001")
				self.assertEqual(out["held"], "0.00")
				with self.assertRaises(ValidationError):
					self.env.record("RefundConfirmed", 1, "refund-over")

	def test_exact_retry_returns_original_event_without_duplicate(self):
		first = self.env.record(amount="1000.0")
		replay = self.env.record(amount=1000)
		self.assertEqual(replay["recorded_event"], first["recorded_event"])
		self.assertTrue(replay["idempotent_replay"])
		self.assertEqual(len(self.env.events), 1)

	def test_same_key_different_payload_is_rejected(self):
		self.env.record()
		for changes in ({"amount": 999}, {"kind": "RefundConfirmed"}, {"reference": "another-proof"},
		                {"reason": "Different explanation"}, {"evidence": "different-photo"}):
			with self.subTest(changes=changes), self.assertRaisesRegex(ValidationError, "different deposit fact"):
				self.env.record(**changes)
		self.assertEqual(len(self.env.events), 1)

	def test_new_key_cannot_record_same_external_fact_twice(self):
		self.env.record(reference="external-proof-1")
		for changes in ({"amount": "1000"}, {"amount": "500", "reason": "Changed amount"}):
			with self.subTest(changes=changes), self.assertRaisesRegex(ValidationError, "reference already"):
				self.env.record(key="new-key-002", reference="external-proof-1", **changes)
		self.assertEqual(len(self.env.events), 1)

	def test_request_key_is_scoped_to_lease_and_history_stays_with_lease(self):
		self.env.record()
		self.env.record(lease="L2")
		self.assertNotEqual(self.env.events[0].idempotency_key, self.env.events[1].idempotency_key)
		self.env.leases["L1"].room = "999"
		self.env.leases["L1"].end_date = "2028-11-26"
		self.assertEqual(self.env.module.deposit_position("L1")["received"], "1000.00")

	def test_closed_lease_allows_final_refund_but_no_new_receipt(self):
		self.env.record()
		for status in ("Handover Pending", "Closed"):
			self.env.leases["L1"].status = status
			with self.subTest(status=status), self.assertRaises(ValidationError):
				self.env.record(key="new-" + status)
		out = self.env.record("RefundConfirmed", 1000, "refund-closed")
		self.assertEqual(out["held"], "0.00")
		# A receipt retry after close still resolves the already saved fact.
		self.assertTrue(self.env.record()["idempotent_replay"])

	def test_cross_property_and_read_write_permissions_are_enforced(self):
		with self.assertRaises(PermissionDenied):
			self.env.module.deposit_position("L3")
		with self.assertRaises(PermissionDenied):
			self.env.record(lease="L3")
		self.env.can_write = False
		with self.assertRaises(PermissionDenied):
			self.env.record()
		self.assertFalse(self.env.module.deposit_position("L1")["can_manage"])
		self.env.can_read = False
		with self.assertRaises(PermissionDenied):
			self.env.module.deposit_position("L1")
		self.assertEqual(self.env.events, [])

	def test_reference_reason_event_amount_and_key_are_validated(self):
		for changes in ({"reference": " "}, {"reason": ""}, {"kind": "Refund"}, {"amount": 0},
		                {"amount": -1}, {"amount": "NaN"}, {"amount": "Infinity"},
		                {"amount": "1.001"}, {"amount": True}, {"key": "short"},
		                {"evidence": "x" * 1001}, {"amount": "1000000000000"}):
			with self.subTest(changes=changes), self.assertRaises(ValidationError):
				self.env.record(**changes)
		self.assertEqual(self.env.events, [])

	def test_locked_history_read_sees_a_fact_arriving_while_waiting(self):
		other = Row(name="ADE-concurrent", lease="L1", property="P1", event_type="Receipt", amount="100.00",
			reference="proof-concurrent", reason="Another confirmed receipt", evidence=None,
			recorded_by="other@example.invalid", recorded_at="2026-11-26 10:29:00",
			idempotency_key="another-key", request_hash="another-hash")
		self.env.on_locked_lease = lambda: self.env.events.append(other)
		out = self.env.record("RefundConfirmed", 100, "after-wait")
		self.assertEqual((out["received"], out["refunded"], out["held"]), ("100.00", "100.00", "0.00"))
		self.assertEqual(self.env.locked_leases, ["L1"])
		self.assertTrue(all("FOR UPDATE" in query for query in self.env.db.queries))

	def test_failed_insert_rolls_back_and_clears_private_writer_context(self):
		self.env.fail_after_insert = True
		with self.assertRaisesRegex(ValidationError, "Synthetic insert failure"):
			self.env.record()
		self.assertEqual(self.env.events, [])
		self.assertIsNone(self.env.module._EVENT_WRITE.get())

	def test_generic_create_and_every_update_are_rejected_even_with_forged_flags(self):
		doc = FakeEntry(lease="L1", property="P1", event_type="Receipt", amount="1000.00",
			reference="proof", reason="reason", flags=Row(apartment_deposit_create=True), env=self.env)
		with self.assertRaises(PermissionDenied):
			self.env.module.validate_deposit_entry(doc)
		self.env.record()
		doc._saved = True
		with self.assertRaises(PermissionDenied):
			self.env.module.validate_deposit_entry(doc)

	def test_controller_prevents_delete_and_rename(self):
		doc_module = types.ModuleType("frappe.model.document")
		doc_module.Document = object
		with patch.dict(sys.modules, {**self.env.imports, "frappe.model.document": doc_module}):
			spec = importlib.util.spec_from_file_location("_apartment_deposit_controller_tested",
				ROOT / "kamra/doctype/apartment_deposit_entry/apartment_deposit_entry.py")
			module = importlib.util.module_from_spec(spec)
			spec.loader.exec_module(module)
			controller = module.ApartmentDepositEntry()
			with self.assertRaises(PermissionDenied):
				controller.on_trash()
			with self.assertRaises(PermissionDenied):
				controller.before_rename("old", "new")

	def test_schema_has_no_direct_create_write_or_delete_permission(self):
		schema = json.loads((ROOT / "kamra/doctype/apartment_deposit_entry/apartment_deposit_entry.json").read_text())
		self.assertTrue(next(p for p in schema["permissions"] if p["role"] == "Finance")["read"])
		for permission in schema["permissions"]:
			for action in ("create", "write", "delete", "submit", "cancel"):
				self.assertFalse(permission.get(action))
		self.assertTrue(next(f for f in schema["fields"] if f["fieldname"] == "idempotency_key")["unique"])

	def test_front_records_receipt_but_cannot_approve_deductions_or_refunds(self):
		self.env.roles = ["Front Desk"]
		out = self.env.record()
		self.assertEqual(out["allowed_event_types"], ["Receipt"])
		self.assertFalse(out["can_approve_finance"])
		for kind in ("Withheld", "Applied", "RefundConfirmed"):
			with self.subTest(kind=kind), self.assertRaises(PermissionDenied):
				self.env.record(kind, 1, "front-" + kind)
		self.assertEqual(len(self.env.events), 1)

	def test_finance_and_hotel_admin_approve_only_with_explicit_property_grant(self):
		for role in ("Finance", "Hotel Admin"):
			with self.subTest(role=role):
				self.env = Environment()
				self.env.roles = [role]
				out = self.env.record()
				self.assertEqual(out["allowed_event_types"], list(self.env.module.EVENT_TYPES))
				self.assertTrue(out["can_approve_finance"])
				for index, kind in enumerate(("Withheld", "Applied", "RefundConfirmed")):
					self.env.record(kind, 1, "approved-" + str(index))
				self.env.allowed_properties = set()
				with self.assertRaises(PermissionDenied):
					self.env.record("RefundConfirmed", 1, "no-property-grant")

	def test_every_role_is_denied_cross_property_and_it_alone_has_no_finance_approval(self):
		for role in ("Front Desk", "Finance", "Hotel Admin", "System Manager", "Revenue Manager"):
			with self.subTest(role=role):
				self.env = Environment()
				self.env.record()
				self.env.roles = [role]
				with self.assertRaises(PermissionDenied):
					self.env.module.deposit_position("L3")
				with self.assertRaises(PermissionDenied):
					self.env.record("RefundConfirmed", 1, "cross-property", lease="L3")
				if role not in ("Finance", "Hotel Admin"):
					self.assertFalse(self.env.module.deposit_position("L1")["can_approve_finance"])
					with self.assertRaises(PermissionDenied):
						self.env.record("RefundConfirmed", 1, "not-finance")

	def test_closed_lease_capabilities_allow_only_finance_closing_facts(self):
		self.env.record()
		self.env.leases["L1"].status = "Closed"
		self.assertEqual(self.env.module.deposit_position("L1")["allowed_event_types"],
		                 ["Withheld", "Applied", "RefundConfirmed"])
		self.env.roles = ["Front Desk"]
		self.assertEqual(self.env.module.deposit_position("L1")["allowed_event_types"], [])

	def test_it_only_role_cannot_record_even_receipt_with_native_write_and_property(self):
		self.env.roles = ["System Manager"]
		out = self.env.module.deposit_position("L1")
		self.assertFalse(out["can_manage"])
		self.assertEqual(out["allowed_event_types"], [])
		with self.assertRaises(PermissionDenied):
			self.env.record()
		self.assertEqual(self.env.events, [])


if __name__ == "__main__":
	unittest.main()
