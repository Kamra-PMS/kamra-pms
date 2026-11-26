"""Synthetic migration/portal tests: no Frappe site, SQL, network or money writer."""

import copy
import hashlib
import importlib.util
import json
import sys
import types
import unittest
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from unittest.mock import patch


class Invalid(Exception):
	pass


class Denied(Invalid):
	pass


class Row(dict):
	def __getattr__(self, key):
		return self.get(key)


def digest(value):
	return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class Environment:
	def __init__(self):
		self.property = "P"
		self.roles = {"Front Desk", "Finance"}
		self.rooms = {"101": "P", "102": "P", "foreign": "Q"}
		self.leases, self.deposits, self.meters, self.logs = {}, {}, {}, []
		self.blocks, self.queries, self.calls = [], [], []
		self.fail_meter_room = None
		self.lock_callback = None
		self.financial_result = {"available": False, "unlinked_lease_count": 0,
			"outstanding": None, "overdue": None, "unpaid_invoice_count": None, "overdue_invoice_count": None,
			"source": "existing_posted_city_ledger", "currency": None, "reason": "AR viewing permission is required.", "items": None}
		frappe = types.ModuleType("frappe")
		frappe._ = lambda value: value
		frappe.session = Row(user="staff@example.invalid")
		frappe.ValidationError, frappe.PermissionError = Invalid, Denied
		frappe.throw = lambda message, exc=Invalid: (_ for _ in ()).throw(exc(message))
		frappe.whitelist = lambda *a, **k: lambda fn: fn
		frappe.get_doc = self.get_doc
		frappe.get_all = self.get_all
		frappe.db = types.SimpleNamespace(get_value=self.get_value,
			sql=lambda *a, **k: (_ for _ in ()).throw(AssertionError("Migration must not use raw SQL")))
		utils = types.ModuleType("frappe.utils")
		utils.nowdate = lambda: "2026-11-26"
		utils.getdate = lambda value: value if isinstance(value, date) else date.fromisoformat(value)
		access = types.ModuleType("kamra.apartment_access")
		access.assert_property_access = self.check_property
		access.assert_approval = self.check_approval
		authz = types.ModuleType("kamra.authz")
		authz.require_perm = self.require_perm
		apartment = types.ModuleType("kamra.apartment")
		apartment._atomic, apartment.create_lease = self.atomic, self.create_lease
		apartment.lock_property_for_inventory, apartment._room = self.lock, self.room
		apartment.OPEN_END = "9999-12-31"
		apartment._request = self.request
		occupancy = types.ModuleType("kamra.occupancy")
		occupancy.assert_room_block_inventory = self.guard
		deposit = types.ModuleType("kamra.apartment_deposit")
		deposit.record_deposit_event = self.deposit
		meters = types.ModuleType("kamra.apartment_meters")
		meters.record_reading = self.meter
		meters._quantity = self.quantity
		savings = types.ModuleType("kamra.savings")
		savings.log_action = lambda *a, **k: self.logs.append((a, k)) or "synthetic-audit"
		billing = types.ModuleType("kamra.apartment_billing")
		billing.financial_attention = lambda property: self.check_property(property) or copy.deepcopy(self.financial_result)
		self.modules = {"frappe": frappe, "frappe.utils": utils, "kamra.apartment_access": access,
			"kamra.authz": authz, "kamra.apartment": apartment, "kamra.occupancy": occupancy,
			"kamra.apartment_deposit": deposit, "kamra.apartment_meters": meters, "kamra.savings": savings,
			"kamra.apartment_billing": billing}
		self.api, self.portal = self.load("apartment_import"), self.load("apartment_portal")

	def load(self, name):
		with patch.dict(sys.modules, self.modules):
			spec = importlib.util.spec_from_file_location("_synthetic_" + name, Path(__file__).parents[1] / (name + ".py"))
			module = importlib.util.module_from_spec(spec)
			spec.loader.exec_module(module)
			return module

	def check_property(self, property):
		if property != self.property:
			raise Denied("Property denied")

	def check_approval(self, kind, property):
		self.check_property(property)
		if kind != "finance" or not self.roles & {"Finance", "Hotel Admin"}:
			raise Denied("Explicit finance approval required")

	def require_perm(self, doctype, permission, **kwargs):
		def decorate(fn):
			def wrapped(*a, **k):
				if not self.roles:
					raise Denied("Anonymous denied")
				return fn(*a, **k)
			return wrapped
		return decorate

	def get_doc(self, doctype, name=None):
		if isinstance(doctype, dict):
			if doctype.get("doctype") != "Room Block":
				raise AssertionError("Preview must not instantiate a financial document")
			return Row(doctype)
		if doctype != "Property" or name not in ("P", "Q"):
			raise Invalid("Missing Property")
		return Row(name=name)

	def get_value(self, doctype, filters, fields, *, as_dict, for_update):
		self.queries.append((doctype, filters, for_update))
		if doctype != "Apartment Lease" or not for_update:
			raise AssertionError("Expected a current scoped lease-idempotency read")
		return next((row for row in self.leases.values() if all(row.get(k) == v for k, v in filters.items())), None)

	def get_all(self, doctype, *, filters, fields, **kwargs):
		if doctype != "Apartment Lease":
			raise AssertionError("Unexpected portal data source")
		self.queries.append((doctype, filters, False))
		return [Row({key: row.get(key) for key in fields}) for row in self.leases.values()
			if row.property == filters["property"] and row.status in filters["status"][1]]

	def lock(self, property):
		self.calls.append(("property_lock", property))
		if self.lock_callback:
			callback, self.lock_callback = self.lock_callback, None
			callback()

	def room(self, property, room, **kwargs):
		if self.rooms.get(room) != property:
			raise Denied("Room must belong to this property")
		return Row(name=room)

	def guard(self, doc, extra_blocks=None):
		if any(row["room"] == doc.room for row in [*self.blocks, *(extra_blocks or [])]):
			raise Invalid("Overlapping room block")
		# Two new blocks together displace a synthetic unassigned booking.
		if getattr(self, "unassigned_last_room", False) and extra_blocks:
			raise Invalid("Combined blocks displace an existing unassigned booking")

	@contextmanager
	def atomic(self):
		state = copy.deepcopy((self.leases, self.deposits, self.meters, self.logs))
		try:
			yield
		except Exception:
			self.leases, self.deposits, self.meters, self.logs = state
			raise

	def request(self, *args):
		return {}, digest(args)

	def create_lease(self, property, room, tenant_name, start, end, interval, rent, key):
		self.calls.append(("create", room))
		hashed = hashlib.sha256((property + "\0" + key).encode()).hexdigest()
		prior = next((row for row in self.leases.values() if row.idempotency_key == hashed), None)
		if prior:
			return prior
		name = "lease-" + str(len(self.leases) + 1)
		row = Row(name=name, property=property, room=room, tenant_name=tenant_name, end_date=end,
			status="Active", room_block="block-" + name, idempotency_key=hashed,
			request_hash=self.request(property, room, tenant_name, start, end, interval, rent)[1])
		self.leases[name] = row
		return row

	def deposit(self, lease, kind, amount, reference, reason, key):
		value = (lease, kind, amount, reference, reason)
		if key in self.deposits and self.deposits[key] != value:
			raise Invalid("Deposit key changed")
		self.deposits[key] = value

	def meter(self, lease, day, water, electricity, **kwargs):
		if self.leases[lease].room == self.fail_meter_room:
			raise Invalid("Synthetic meter failure")
		key = kwargs["idempotency_key"]
		value = (lease, day, water, electricity, kwargs["kind"])
		if key in self.meters and self.meters[key] != value:
			raise Invalid("Meter key changed")
		self.meters[key] = value

	def quantity(self, value, field):
		from decimal import Decimal
		if value is None or Decimal(str(value)) < 0:
			raise ValueError("Both nonnegative meter readings are required")
		return format(Decimal(str(value)), ".3f")

	def row(self, room="101", external="source-101", **kwargs):
		return {"external_id": external, "room": room, "tenant_name": "Synthetic Tenant",
			"start_date": "2026-01-01", "end_date": "2028-01-01", "billing_interval_months": 6,
			"monthly_rent": "10000.00", **kwargs}

	def preview(self, rows, reconciliation=None):
		with patch.dict(sys.modules, self.modules):
			return self.api.preview_import("P", rows, reconciliation or {"rows": len(rows), "deposit_total": "0", "opening_due_total": "0"})

	def apply(self, rows, preview, reconciliation=None):
		with patch.dict(sys.modules, self.modules):
			return self.api.apply_import("P", rows, preview["fingerprint"], reconciliation or preview["reconciliation"])


class ApartmentImportTests(unittest.TestCase):
	def setUp(self):
		self.env = Environment()

	def test_preview_is_read_only_and_reconciles_normalized_values(self):
		e = self.env
		out = e.preview([e.row()])
		self.assertTrue(out["can_apply"])
		self.assertEqual(out["totals"], {"rows": 1, "deposit_total": "0.00", "opening_due_total": "0.00"})
		self.assertEqual((e.leases, e.deposits, e.meters, e.logs), ({}, {}, {}, []))
		self.assertFalse(any(call[0] == "create" for call in e.calls))

	def test_unknown_fields_duplicates_and_cross_property_rooms_are_blocked(self):
		e = self.env
		for rows in ([e.row(ignored_payment=10)], [e.row(), e.row("102")],
				[e.row(), e.row(external="another")], [e.row(room="foreign")]):
			with self.subTest(rows=rows):
				self.assertFalse(e.preview(rows)["can_apply"])

	def test_nonzero_opening_due_blocks_entire_batch_without_partial_apply(self):
		e = self.env
		rows = [e.row(opening_due="100.00")]
		out = e.preview(rows, {"rows": 1, "deposit_total": "0", "opening_due_total": "100"})
		self.assertIn("unsupported_opening_due", [err["code"] for err in out["errors"]])
		with self.assertRaises(Invalid):
			e.apply(rows, out)
		self.assertEqual(e.leases, {})

	def test_bad_source_reconciliation_prevents_apply(self):
		e = self.env
		for expected in (None, {"rows": 2, "deposit_total": 0, "opening_due_total": 0},
				{"rows": 1, "deposit_total": 1, "opening_due_total": 0}):
			with patch.dict(sys.modules, e.modules):
				out = e.api.preview_import("P", [e.row()], expected)
			self.assertFalse(out["can_apply"])

	def test_supported_lease_deposit_and_meter_facts_are_duplicate_safe(self):
		e = self.env
		rows = [e.row(deposit_received="5000", deposit_reference="opening-held-proof",
			baseline_date="2026-11-01", water="1.2", electricity="3.456", meter_reference="meter-photo")]
		out = e.preview(rows, {"rows": 1, "deposit_total": "5000", "opening_due_total": 0})
		self.assertTrue(out["can_apply"])
		first, replay = e.apply(rows, out), e.apply(rows, out)
		self.assertEqual(first["applied"], replay["applied"])
		self.assertEqual((len(e.leases), len(e.deposits), len(e.meters)), (1, 1, 1))
		self.assertFalse(first["financial_posting"])
		self.assertFalse(first["tenant_accounts_created"])

	def test_changed_payload_or_new_occupancy_invalidates_apply(self):
		e = self.env
		rows = [e.row()]
		out = e.preview(rows)
		with self.assertRaisesRegex(Invalid, "changed"):
			e.apply([e.row(monthly_rent="11000")], out)
		e.lock_callback = lambda: e.blocks.append({"room": "101"})
		with self.assertRaisesRegex(Invalid, "validation errors"):
			e.apply(rows, out)
		self.assertEqual(e.leases, {})

	def test_imported_external_id_cannot_change_contract_facts(self):
		e = self.env
		rows = [e.row()]
		e.apply(rows, e.preview(rows))
		out = e.preview([e.row(monthly_rent="11000")])
		self.assertFalse(out["can_apply"])
		self.assertIn("different contract facts", out["errors"][0]["message"])

	def test_accumulated_preview_blocks_cannot_displace_unassigned_bookings(self):
		e = self.env
		e.unassigned_last_room = True
		out = e.preview([e.row(), e.row("102", "source-102")])
		self.assertFalse(out["can_apply"])
		self.assertIn("Combined blocks", out["errors"][0]["message"])

	def test_late_writer_failure_rolls_back_all_lease_and_opening_facts(self):
		e = self.env
		rows = [e.row(), e.row("102", "source-102", baseline_date="2026-01-01", water=1,
			electricity=2, meter_reference="meter-proof")]
		out = e.preview(rows)
		e.fail_meter_room = "102"
		with self.assertRaisesRegex(Invalid, "Synthetic meter failure"):
			e.apply(rows, out)
		self.assertEqual((e.leases, e.deposits, e.meters, e.logs), ({}, {}, {}, []))

	def test_front_desk_or_system_manager_without_finance_approval_cannot_apply(self):
		e = self.env
		rows = [e.row()]
		out = e.preview(rows)
		for roles in ({"Front Desk"}, {"System Manager"}):
			e.roles = roles
			with self.assertRaises(Denied):
				e.apply(rows, out)
		self.assertEqual(e.leases, {})

	def test_missing_import_audit_rolls_back_all_opening_facts(self):
		e = self.env
		rows = [e.row()]
		out = e.preview(rows)
		e.modules["kamra.savings"].log_action = lambda *a, **k: None
		with self.assertRaisesRegex(Invalid, "audit"):
			e.apply(rows, out)
		self.assertEqual(e.leases, {})


class ApartmentPortalTests(unittest.TestCase):
	def setUp(self):
		self.env = Environment()

	def test_portal_always_reports_missing_verified_identity_and_object_auth(self):
		out = self.env.portal.capabilities("P")
		for key in ("portal_available", "tenant_identity_configured", "lease_object_authorization_configured",
			"public_links_available", "payment_actions_available"):
			self.assertFalse(out[key])

	def test_staff_attention_contains_expiry_handover_facts_not_invented_arrears(self):
		e = self.env
		for name, end, status, property in (("near", "2026-12-26", "Active", "P"),
				("far", "2026-12-27", "Active", "P"), ("expired", "2026-11-25", "Active", "P"),
				("handover", "2027-01-01", "Handover Pending", "P"), ("foreign", "2026-11-27", "Active", "Q")):
			e.leases[name] = Row(name=name, room="101", end_date=end, status=status, property=property)
		with patch.dict(sys.modules, e.modules):
			out = e.portal.attention("P")
		self.assertEqual({r["lease"]: r["kind"] for r in out["items"]},
			{"near": "expiry_near", "expired": "contract_expired", "handover": "handover_pending"})
		self.assertFalse(out["unpaid_status_available"])
		self.assertIsNone(out["unpaid_status"]["outstanding"])
		self.assertFalse(out["messages_sent"])

	def test_attention_exposes_only_actual_bound_posted_unpaid_bills(self):
		e = self.env
		e.financial_result.update(available=True, unlinked_lease_count=1, outstanding="900.00",
			overdue="700.00", unpaid_invoice_count=2, overdue_invoice_count=1, currency="THB", reason="",
			items=[{"lease": "L1", "folio": "AR1", "invoice_number": "INV1", "due_date": "2026-11-01",
				"outstanding": "700.00", "currency": "THB", "is_overdue": True},
				{"lease": "L2", "folio": "AR2", "invoice_number": "INV2", "due_date": "2026-12-01",
				"outstanding": "200.00", "currency": "THB", "is_overdue": False}])
		with patch.dict(sys.modules, e.modules):
			out = e.portal.attention("P")
		self.assertTrue(out["unpaid_status_available"])
		self.assertEqual(out["unpaid_status"], e.financial_result)
		self.assertEqual(out["unpaid_status"]["items"][0]["due_date"], "2026-11-01")
		self.assertEqual(out["unpaid_status"]["unlinked_lease_count"], 1)

	def test_attention_fully_paid_canonical_books_report_real_zero_without_plan_inference(self):
		e = self.env
		e.financial_result.update(available=True, outstanding="0.00", overdue="0.00",
			unpaid_invoice_count=0, overdue_invoice_count=0, currency="THB", reason="", items=[])
		with patch.dict(sys.modules, e.modules):
			out = e.portal.attention("P")
		self.assertTrue(out["unpaid_status_available"])
		self.assertEqual((out["unpaid_status"]["outstanding"], out["unpaid_status"]["items"]), ("0.00", []))

	def test_attention_without_ar_read_does_not_report_unknown_debt_as_zero(self):
		e = self.env
		e.roles = {"Front Desk"}
		e.financial_result["unlinked_lease_count"] = 2
		with patch.dict(sys.modules, e.modules):
			out = e.portal.attention("P")
		self.assertFalse(out["unpaid_status_available"])
		for field in ("outstanding", "overdue", "unpaid_invoice_count", "overdue_invoice_count", "items"):
			self.assertIsNone(out["unpaid_status"][field])
		self.assertEqual(out["unpaid_status"]["unlinked_lease_count"], 2)
		self.assertIn("permission", out["unpaid_status_reason"])

	def test_attention_broken_books_never_show_partial_totals_or_items(self):
		e = self.env
		e.financial_result.update(available=False, outstanding="200.00", overdue="100.00", unpaid_invoice_count=1,
			overdue_invoice_count=1, items=[{"folio": "partial"}], reason="Books need reconciliation.")
		with patch.dict(sys.modules, e.modules):
			out = e.portal.attention("P")
		self.assertFalse(out["unpaid_status_available"])
		self.assertEqual(out["unpaid_status_reason"], "Books need reconciliation.")
		for field in ("outstanding", "overdue", "unpaid_invoice_count", "overdue_invoice_count", "items"):
			self.assertIsNone(out["unpaid_status"][field])

	def test_attention_financial_reader_failure_keeps_expiry_feed_but_hides_money(self):
		e = self.env
		e.leases["near"] = Row(name="near", room="101", end_date="2026-12-01", status="Active", property="P")
		e.modules["kamra.apartment_billing"].financial_attention = lambda property: (_ for _ in ()).throw(Invalid("Broken books"))
		with patch.dict(sys.modules, e.modules):
			out = e.portal.attention("P")
		self.assertEqual(out["items"][0]["lease"], "near")
		self.assertFalse(out["unpaid_status_available"])
		self.assertIsNone(out["unpaid_status"]["items"])

	def test_portal_and_attention_reject_other_property_and_anonymous_requests(self):
		e = self.env
		for method in (e.portal.capabilities, e.portal.attention):
			with self.assertRaises(Denied):
				method("Q")
		e.roles = set()
		with self.assertRaises(Denied):
			e.portal.capabilities("P")


if __name__ == "__main__":
	unittest.main()
