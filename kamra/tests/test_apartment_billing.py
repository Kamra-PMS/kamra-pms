"""Exercise the real AR bridge with synthetic books and no Frappe / DB / network.

The doubles assert delegation to the existing invoice / receipt primitives;
these tests do not claim native MariaDB or fiscal-document verification.
"""

import copy
import importlib.util
import json
import sys
import types
import unittest
from datetime import date, datetime
from decimal import Decimal
from functools import wraps
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class Refused(Exception):
	pass


class Denied(Refused):
	pass


class Row(dict):
	def __getattr__(self, key):
		return self.get(key)

	def __setattr__(self, key, value):
		self[key] = value


class NewDoc(Row):
	def is_new(self):
		return not self.get("saved")

	def insert(self, ignore_permissions=False):
		self.env.module.validate_billing_document(self)
		self.name = "PROVENANCE-" + str(len(self.env.tables[self.doctype]) + 1)
		self.saved = True
		self.env.tables[self.doctype].append(Row({key: value for key, value in self.items() if key != "env"}))
		if self.env.fail_provenance:
			raise Refused("Synthetic provenance failure")
		return self


class DB:
	def __init__(self, env):
		self.env, self.points, self.queries = env, {}, []

	def savepoint(self, point):
		self.points[point] = copy.deepcopy((self.env.tables, self.env.books, self.env.docs))

	def rollback(self, save_point):
		self.env.tables, self.env.books, self.env.docs = copy.deepcopy(self.points[save_point])

	def sql(self, query, args, as_dict=False):
		self.queries.append(query)
		if "tabCity Ledger Entry" in query:
			assert "FOR UPDATE" in query
			rows = list(self.env.docs["City Ledger Entry"].values())
			if "WHERE folio =" in query:
				return [row for row in rows if row.get("folio") == args[0] and row.kind == "Invoice"]
			property, account, kind, reference = args
			return [row for row in rows if (row.property, row.account, row.kind, row.reference) == (property, account, kind, reference)]
		for doctype in self.env.tables:
			if "tab" + doctype in query:
				assert "FOR UPDATE" in query
				return [Row(row) for row in self.env.tables[doctype] if row.lease == args[0]]
		raise AssertionError("Unexpected SQL")

	def get_value(self, doctype, name, field, **kwargs):
		rows = self.env.tables.get(doctype, list(self.env.docs.get(doctype, {}).values()))
		if isinstance(name, dict):
			row = next((row for row in rows if all(row.get(key) == value for key, value in name.items())), None)
		else:
			row = self.env.docs.get(doctype, {}).get(name)
		if isinstance(field, list):
			return Row({key: row.get(key) for key in field}) if row else None
		return row.get(field) if row else None


class Environment:
	def __init__(self):
		self.roles = {"Finance"}
		self.assigned_roles = set()
		self.allowed = {"P1"}
		self.permissions = {("Apartment Lease", "read"), ("Apartment Lease", "write"), ("Folio", "bill"),
			("City Ledger Account", "manage_accounts"), ("City Ledger Account", "settle_account"), ("City Ledger Account", "view_account")}
		self.agent = False
		self.fail_provenance = False
		self.pending = False
		self.wrong_parts = False
		self.wrong_property = False
		self.calls = []
		self.tables = {"Apartment Billing Binding": [], "Apartment Billing Operation": []}
		self.books = {}
		self.docs = {
			"Apartment Lease": {
				"L1": Row(name="L1", property="P1", tenant_name="Synthetic tenant", start_date="2026-01-31", end_date="2028-01-31", effective_end_date="2028-01-31", billing_interval_months=1, monthly_rent="1000.00", status="Active"),
				"L2": Row(name="L2", property="P1", tenant_name="Second synthetic", start_date="2026-02-01", end_date="2027-02-01", effective_end_date="2027-02-01", billing_interval_months=1, monthly_rent="500.00", status="Active"),
				"L3": Row(name="L3", property="P2", start_date="2026-01-01", end_date="2027-01-01", effective_end_date="2027-01-01", billing_interval_months=1, monthly_rent="2000.00"),
			},
			"City Ledger Account": {
				"A1": Row(name="A1", property="P1", company="PAYER1", disabled=0, restricted=0),
				"A2": Row(name="A2", property="P1", company="PAYER2", disabled=0, restricted=0),
				"A3": Row(name="A3", property="P2", company="PAYER3", disabled=0, restricted=0),
			}, "Folio": {}, "City Ledger Entry": {},
		}
		self.db = DB(self)
		frappe = types.ModuleType("frappe")
		frappe._ = lambda value: value
		frappe.PermissionError = Denied
		frappe.session = Row(user="synthetic-staff@example.invalid")
		self.session = frappe.session
		frappe.db = self.db
		frappe.throw = lambda message, exc=Refused: (_ for _ in ()).throw(exc(message))
		frappe.whitelist = lambda *args, **kwargs: lambda fn: fn
		frappe.get_doc = self.get_doc
		frappe.get_all = self.get_all
		frappe.get_roles = lambda *args: self.roles
		frappe.has_permission = lambda doctype, permission, **kwargs: (doctype, permission) in self.permissions
		utils = types.ModuleType("frappe.utils")
		utils.getdate = lambda value: value if isinstance(value, date) else date.fromisoformat(str(value))
		utils.now_datetime = lambda: datetime(2026, 11, 26, 10, 0)
		authz = types.ModuleType("kamra.authz")
		authz.require_perm = self.require_perm
		access = types.ModuleType("kamra.apartment_access")
		access.assert_property_access = self.property
		access.business_roles = lambda *args, **kwargs: self.assigned_roles if self.session.user == "Administrator" else self.roles
		access.can_approve = lambda kind, property, **kwargs: property in self.allowed and bool(access.business_roles() & {"Finance", "Hotel Admin"})
		access.assert_approval = self.approval
		apartment = types.ModuleType("kamra.apartment")
		apartment._locked_lease = lambda lease: self.get_doc("Apartment Lease", lease, for_update=True)
		credit = types.ModuleType("kamra.credit")
		credit._is_agent = lambda: self.agent
		ledger = types.ModuleType("kamra.ledger")
		ledger._lock_account = lambda account: self.calls.append(("lock_account", account))
		ledger.locked_account_figures = lambda account: {"open_items": [dict(row) for row in self.books.values() if row["account"] == account]}
		ledger.payment_bills = self.payment_bills
		ledger.city_ledger_settle = self.settle
		receivables = types.ModuleType("kamra.receivables")
		receivables.create_ar_invoice = self.invoice
		self.imports = {"frappe": frappe, "frappe.utils": utils, "kamra.authz": authz,
			"kamra.apartment_access": access, "kamra.apartment": apartment,
			"kamra.credit": credit, "kamra.ledger": ledger, "kamra.receivables": receivables}
		with patch.dict(sys.modules, self.imports):
			spec = importlib.util.spec_from_file_location("_apartment_billing_tested", ROOT / "apartment_billing.py")
			self.module = importlib.util.module_from_spec(spec)
			spec.loader.exec_module(self.module)
		self.module._config = lambda doc: {"currency": "THB", "business_date": "2026-11-26", "tax_rates": ["0", "7"], "payment_modes": ["Cash", "Card", "Bank Transfer"], "revenue_categories": [{"charge_type": key, "label": key} for key in ("Room", "Laundry", "Misc")]}

	def property(self, property):
		if property not in self.allowed:
			raise Denied("Property denied")

	def approval(self, kind, property):
		self.property(property)
		roles = self.assigned_roles if self.session.user == "Administrator" else self.roles
		if not roles & {"Finance", "Hotel Admin"}:
			raise Denied("Financial approval denied")

	def require_perm(self, doctype, permission, scope=None):
		assert (doctype, permission) == ("Apartment Lease", "read")
		assert scope in (None, {"lease": "Apartment Lease"})
		def decorate(fn):
			@wraps(fn)
			def guarded(*args, **kwargs):
				if (doctype, permission) not in self.permissions:
					raise Denied("Lease permission denied")
				return fn(*args, **kwargs)
			return guarded
		return decorate

	def get_all(self, doctype, filters, **kwargs):
		if doctype == "Has Role":
			return list(self.assigned_roles)
		rows = self.tables.get(doctype, list(self.docs.get(doctype, {}).values()))
		return [Row(row) for row in rows if all(row.get(key) == value for key, value in filters.items())]

	def get_doc(self, doctype, name=None, **kwargs):
		if isinstance(doctype, dict):
			if doctype["doctype"] not in self.tables:
				raise AssertionError("The bridge may create provenance only")
			return NewDoc(doctype, env=self)
		row = self.docs[doctype][name]
		if doctype == "Apartment Lease":
			self.property(row.property)
		return row

	def invoice(self, account, lines, reference=None):
		self.calls.append(("create_ar_invoice", account, copy.deepcopy(lines)))
		if str(lines[0]["gst_rate"]) not in ("0", "7", "7.0"):
			raise Refused("Invalid existing tax rate")
		folio = "F" + str(len(self.books) + 1)
		amount = Decimal(str(lines[0]["amount"])) * (Decimal(1) + Decimal(str(lines[0]["gst_rate"])) / 100)
		total = amount.quantize(Decimal("0.01"))
		property = "P2" if self.wrong_property else self.docs["City Ledger Account"][account].property
		self.docs["Folio"][folio] = Row(name=folio, property=property, folio_type="Account")
		entry = "INVOICE-" + folio
		self.docs["City Ledger Entry"][entry] = Row(name=entry, kind="Invoice", folio=folio, account=account, property=property, reference=reference)
		self.books[folio] = Row(folio=folio, account=account, invoice_number="INV-" + folio, due_date="2026-01-31", billed=str(total), paid="0.00", outstanding=str(total))
		return {"folio": folio, "total": str(total)}

	def settle(self, account, amount, **kwargs):
		self.calls.append(("city_ledger_settle", account, amount, kwargs))
		if kwargs["received_on"] > "2026-11-26":
			raise Refused("Existing business date guard")
		if self.pending:
			return {"pending": True, "request": "REQUEST-SYNTHETIC"}
		name = "PAY-" + str(sum(row.kind == "Payment" for row in self.docs["City Ledger Entry"].values()) + 1)
		parts = copy.deepcopy(kwargs["allocations"])
		if self.wrong_parts:
			parts = [{"folio": "OTHER", "amount": amount}]
		self.docs["City Ledger Entry"][name] = Row(name=name, property="P1", account=account, kind="Payment", credit=amount, debit=0,
			reference=kwargs["reference"], received_on=kwargs["received_on"], posting_date="2026-11-26", parts=parts)
		for row in parts:
			if row["folio"] not in self.books:
				continue
			bill = self.books[row["folio"]]
			bill["paid"] = str(Decimal(bill["paid"]) + Decimal(row["amount"]))
			bill["outstanding"] = str(Decimal(bill["billed"]) - Decimal(bill["paid"]))
		return {"payment": name, "unapplied": 0}

	def payment_bills(self, account, names):
		return {name: self.docs["City Ledger Entry"][name].get("parts", []) for name in names}

	def call(self, method, *args, **kwargs):
		with patch.dict(sys.modules, self.imports):
			return getattr(self.module, method)(*args, **kwargs)

	def bind(self, lease="L1", account="A1"):
		return self.call("bind_account", lease, account, "Finance confirmed the synthetic payer", confirmed_payer=1)

	def rent(self, start="2026-01-31", key="rent-request-1", **kwargs):
		return self.call("post_rent_bill", "L1", start, kwargs.get("gst_rate", "0"), kwargs.get("reason", "Issue scheduled rent"), key)

	def receipt(self, amount="500.00", parts=None, key="receipt-request-1", reference="external-receipt-1", **kwargs):
		return self.call("record_receipt", "L1", amount, kwargs.get("mode", "Cash"), reference,
			kwargs.get("received_on", "2026-11-26"), parts or [{"folio": "F1", "amount": amount}], key)


class ApartmentBillingTestCase(unittest.TestCase):
	def setUp(self):
		self.env = Environment()

	def test_unlinked_status_is_explicit_and_money_actions_fail_closed(self):
		out = self.env.call("billing_status", "L1")
		self.assertFalse(out["linked"])
		self.assertFalse(out["can_post"])
		self.assertEqual(len(out["planned_schedule"]), 24)
		with self.assertRaises(Refused): self.env.rent()
		self.assertFalse(self.env.books)

	def test_finance_binding_requires_explicit_confirmation(self):
		with self.assertRaises(Refused): self.env.call("bind_account", "L1", "A1", "Confirmed payer")
		self.assertTrue(self.env.bind()["linked"])
		self.assertTrue(self.env.bind()["idempotent_replay"])
		self.assertEqual(len(self.env.tables["Apartment Billing Binding"]), 1)

	def test_front_and_system_manager_cannot_approve_financial_binding(self):
		for role in ("Front Desk", "System Manager"):
			self.env.roles = {role}
			with self.assertRaises(Denied): self.env.bind()

	def test_every_role_is_property_scoped(self):
		for role in ("Finance", "Hotel Admin", "Front Desk", "System Manager"):
			self.env.roles = {role}
			with self.assertRaises(Denied): self.env.call("billing_status", "L3")
		self.env.roles = {"Finance"}
		with self.assertRaises(Denied): self.env.bind(account="A3")

	def test_one_account_per_lease_and_one_lease_per_account(self):
		self.env.bind()
		with self.assertRaises(Refused): self.env.bind(account="A2")
		with self.assertRaises(Refused): self.env.bind(lease="L2", account="A1")

	def test_disabled_and_restricted_accounts_are_rejected(self):
		for flag in ("disabled", "restricted"):
			self.env.docs["City Ledger Account"]["A1"][flag] = 1
			with self.assertRaises(Denied): self.env.bind()
			self.env.docs["City Ledger Account"]["A1"][flag] = 0

	def test_rent_uses_current_server_period_and_existing_invoice_writer(self):
		self.env.bind()
		out = self.env.rent(gst_rate="7")
		self.assertEqual(out["bills"][0]["total"], "1070.00")
		self.assertEqual(out["bills"][0]["period_end"], "2026-02-28")
		self.assertTrue(any(call[0] == "create_ar_invoice" for call in self.env.calls))
		self.assertFalse(out["receipts"])

	def test_rent_retry_is_replay_and_changed_key_facts_are_rejected(self):
		self.env.bind(); self.env.rent()
		self.assertTrue(self.env.rent()["idempotent_replay"])
		with self.assertRaises(Refused): self.env.rent(gst_rate="7")
		self.assertEqual(len(self.env.books), 1)

	def test_period_cannot_be_reposted_with_new_key_or_changed_renewal(self):
		self.env.bind(); self.env.rent()
		with self.assertRaises(Refused): self.env.rent(key="fresh-rent-key")
		self.env.docs["Apartment Lease"]["L1"].effective_end_date = "2026-02-14"
		with self.assertRaises(Refused): self.env.rent(key="changed-period-key")
		self.assertEqual(len(self.env.books), 1)

	def test_invalid_period_or_tax_never_leaves_financial_rows(self):
		self.env.bind()
		for kwargs in ({"start": "2026-02-01"}, {"gst_rate": "999"}):
			with self.assertRaises(Refused): self.env.rent(**kwargs)
		self.assertFalse(self.env.books)

	def test_adhoc_name_and_category_use_existing_invoice_and_deduplicate_reference(self):
		self.env.bind()
		args = ("L1", "Parking for tenant", "Misc", "80.00", "0", "parking-001", "Staff confirmed charge", "adhoc-key-1")
		out = self.env.call("post_charge", *args)
		self.assertEqual(out["bills"][0]["description"], "Parking for tenant")
		self.assertTrue(self.env.call("post_charge", *args)["idempotent_replay"])
		with self.assertRaises(Refused): self.env.call("post_charge", *args[:-1], "fresh-adhoc-key")

	def test_adhoc_opening_balance_and_unknown_category_are_refused(self):
		self.env.bind()
		for category in ("Opening Balance", "Invented Revenue", "Allowance"):
			with self.assertRaises(Refused):
				self.env.call("post_charge", "L1", "Synthetic", category, "1", "0", "ref", "reason", "request")

	def test_partial_then_multi_bill_payment_uses_existing_receipt_once(self):
		self.env.bind(); self.env.rent(); self.env.rent("2026-02-28", "rent-request-2")
		out = self.env.receipt()
		self.assertEqual(out["bills"][0]["outstanding"], "500.00")
		self.assertEqual(out["receipts"][0]["payment"], "PAY-1")
		self.assertIn("City+Ledger+Entry", out["receipts"][0]["existing_document_url"])
		out = self.env.receipt("1000", [{"folio": "F1", "amount": "500"}, {"folio": "F2", "amount": "500"}], "receipt-request-2", "external-receipt-2")
		self.assertEqual([bill["outstanding"] for bill in out["bills"]], ["0.00", "500.00"])

	def test_fully_paid_receipt_retry_is_idempotent_before_new_balance_check(self):
		self.env.bind(); self.env.rent()
		self.env.receipt("1000")
		out = self.env.receipt("1000")
		self.assertTrue(out["idempotent_replay"])
		self.assertEqual(len(out["receipts"]), 1)
		with self.assertRaises(Refused): self.env.receipt("999")

	def test_same_external_receipt_with_new_key_is_rejected(self):
		self.env.bind(); self.env.rent(); self.env.receipt()
		with self.assertRaises(Refused): self.env.receipt(key="fresh-receipt-key")

	def test_preexisting_finance_receipt_without_apartment_provenance_is_not_recorded_twice(self):
		self.env.bind(); self.env.rent()
		self.env.docs["City Ledger Entry"]["EXTERNAL-PAYMENT"] = Row(name="EXTERNAL-PAYMENT", kind="Payment", account="A1", property="P1", reference="external-receipt-1", credit="100", debit=0)
		with self.assertRaisesRegex(Refused, "already exists"):
			self.env.receipt()
		self.assertFalse(any(call[0] == "city_ledger_settle" for call in self.env.calls))
		self.assertIn("EXTERNAL-PAYMENT", self.env.docs["City Ledger Entry"])

	def test_preexisting_finance_invoice_reference_is_not_posted_twice(self):
		self.env.bind()
		self.env.docs["City Ledger Entry"]["EXTERNAL-INVOICE"] = Row(name="EXTERNAL-INVOICE", kind="Invoice", account="A1", property="P1", reference="charge-001", folio="EXTERNAL-FOLIO")
		with self.assertRaisesRegex(Refused, "already exists"):
			self.env.call("post_charge", "L1", "Parking", "Misc", "80", "0", "charge-001", "Confirmed", "new-key")
		self.assertFalse(any(call[0] == "create_ar_invoice" for call in self.env.calls))

	def test_transferred_or_foreign_folio_finance_ownership_fails_closed(self):
		self.env.bind(); self.env.rent()
		self.env.docs["City Ledger Entry"]["TRANSFER-IN"] = Row(name="TRANSFER-IN", kind="Invoice", folio="F1", account="A2", property="P1")
		with self.assertRaises(Denied): self.env.call("billing_status", "L1")
		with self.assertRaises(Denied): self.env.receipt()
		self.env.docs["City Ledger Entry"].pop("TRANSFER-IN")
		self.env.docs["Folio"]["F1"].property = "P2"
		with self.assertRaises(Denied): self.env.call("billing_status", "L1")

	def test_receipt_rejects_overpayment_unallocated_cash_duplicates_and_foreign_bill(self):
		self.env.bind(); self.env.rent()
		cases = [("1001", [{"folio": "F1", "amount": "1001"}]),
			("500", [{"folio": "F1", "amount": "400"}]),
			("500", [{"folio": "F1", "amount": "250"}, {"folio": "F1", "amount": "250"}]),
			("500", [{"folio": "NOT-THIS-LEASE", "amount": "500"}])]
		for amount, parts in cases:
			with self.assertRaises(Refused): self.env.receipt(amount, parts)
		self.assertFalse(any(call[0] == "city_ledger_settle" for call in self.env.calls))

	def test_receipt_rejects_invalid_amount_mode_date_and_missing_reference(self):
		self.env.bind(); self.env.rent()
		for amount in ("NaN", "Infinity", "-1", "0", "1.001", True):
			with self.assertRaises(Refused): self.env.receipt(amount)
		for kwargs in ({"mode": "Bank API"}, {"received_on": "2026-02-30"}, {"received_on": "2026-11-27"}, {"reference": ""}):
			with self.assertRaises(Refused): self.env.receipt(**kwargs)

	def test_staff_ar_permissions_and_agent_flow_never_become_approval(self):
		self.env.bind()
		self.env.permissions.remove(("City Ledger Account", "settle_account"))
		with self.assertRaises(Denied): self.env.rent()
		self.env.permissions.add(("City Ledger Account", "settle_account"))
		self.env.agent = True
		with self.assertRaises(Denied): self.env.rent()

	def test_lease_read_alone_does_not_unlock_existing_financial_books(self):
		self.env.bind(); self.env.rent()
		self.env.permissions.remove(("City Ledger Account", "view_account"))
		with self.assertRaises(Denied): self.env.call("billing_status", "L1")
		with self.assertRaises(Denied): self.env.receipt()

	def test_read_only_lease_cannot_post_or_bind_even_with_finance_permissions(self):
		self.env.permissions.remove(("Apartment Lease", "write"))
		with self.assertRaises(Denied): self.env.bind()
		with self.assertRaises(Denied): self.env.rent()

	def test_system_manager_alone_has_no_implicit_apartment_financial_writer(self):
		self.env.bind()
		self.env.roles = {"System Manager"}
		self.assertFalse(self.env.call("billing_status", "L1")["can_post"])
		with self.assertRaises(Denied): self.env.rent()

	def test_administrator_synthetic_all_roles_do_not_grant_implicit_money_actions(self):
		self.env.bind()
		self.env.session.user = "Administrator"
		self.env.roles = {"Administrator", "System Manager", "Finance", "Front Desk", "Hotel Admin"}
		self.assertFalse(self.env.call("billing_status", "L1")["can_post"])
		self.assertFalse(self.env.call("billing_status", "L1")["can_bind"])
		with self.assertRaises(Denied): self.env.rent()
		with self.assertRaises(Denied): self.env.bind(lease="L2", account="A2")
		self.env.assigned_roles = {"Finance"}
		self.assertTrue(self.env.call("billing_status", "L1")["can_post"])

	def test_front_native_data_entry_is_separate_from_financial_approval(self):
		self.env.bind()
		self.env.roles = {"Front Desk"}
		self.assertFalse(self.env.call("billing_status", "L1")["can_bind"])
		with self.assertRaises(Denied): self.env.bind(lease="L2", account="A2")
		self.env.rent()
		self.env.receipt("100")
		self.env.permissions.remove(("City Ledger Account", "settle_account"))
		self.assertFalse(self.env.call("billing_status", "L1")["can_receive"])
		with self.assertRaises(Denied): self.env.receipt("100", key="second", reference="second-external")

	def test_primitive_pending_or_wrong_allocations_roll_back(self):
		self.env.bind(); self.env.rent()
		for flag in ("pending", "wrong_parts"):
			setattr(self.env, flag, True)
			with self.assertRaises(Refused): self.env.receipt()
			setattr(self.env, flag, False)
		self.assertEqual(self.env.books["F1"]["outstanding"], "1000.00")
		self.assertFalse(any(row.kind == "Payment" for row in self.env.docs["City Ledger Entry"].values()))

	def test_provenance_failure_rolls_back_existing_invoice_and_payment(self):
		self.env.bind(); self.env.fail_provenance = True
		with self.assertRaises(Refused): self.env.rent()
		self.assertFalse(self.env.books)
		self.env.fail_provenance = False; self.env.rent(); self.env.fail_provenance = True
		with self.assertRaises(Refused): self.env.receipt()
		self.assertEqual(self.env.books["F1"]["outstanding"], "1000.00")

	def test_wrong_property_primitive_output_is_rejected_and_rolled_back(self):
		self.env.bind(); self.env.wrong_property = True
		with self.assertRaises(Refused): self.env.rent()
		self.assertFalse(self.env.books)

	def test_current_reads_used_for_request_and_link_ownership(self):
		self.env.bind(); self.env.rent(); self.env.receipt()
		self.assertTrue(self.env.db.queries)
		self.assertTrue(all("FOR UPDATE" in query for query in self.env.db.queries))

	def test_immutable_provenance_cannot_be_created_changed_or_deleted_directly(self):
		self.env.bind()
		for saved in (False, True):
			doc = NewDoc(doctype="Apartment Billing Binding", lease="L1", property="P1", saved=saved)
			with self.assertRaises(Denied): self.env.module.validate_billing_document(doc)
		with self.assertRaises(Denied): self.env.module.refuse_billing_change()

	def test_billing_schemas_have_unique_provenance_but_no_direct_writer_permissions(self):
		for slug in ("apartment_billing_binding", "apartment_billing_operation"):
			data = json.loads((ROOT / "kamra/doctype" / slug / (slug + ".json")).read_text())
			self.assertFalse(data["allow_rename"])
			self.assertTrue(all(not row.get(key) for row in data["permissions"] for key in ("create", "write", "delete")))
			self.assertTrue(all(field.get("read_only") for field in data["fields"]))

	def test_financial_attention_counts_posted_partial_overdue_but_not_plans_or_paid(self):
		out = self.env.call("financial_attention", "P1")
		self.assertTrue(out["available"])
		self.assertEqual(out["outstanding"], "0.00")
		self.assertEqual(out["unlinked_lease_count"], 2)
		self.env.bind(); self.env.rent(); self.env.rent("2026-02-28", "rent-request-2")
		self.env.receipt("1000")
		self.env.receipt("100", [{"folio": "F2", "amount": "100"}], "receipt-request-2", "external-receipt-2")
		out = self.env.call("financial_attention", "P1")
		self.assertTrue(out["available"])
		self.assertEqual(out["unpaid_invoice_count"], 1)
		self.assertEqual(out["overdue_invoice_count"], 1)
		self.assertEqual((out["outstanding"], out["overdue"]), ("900.00", "900.00"))
		self.assertEqual(out["items"], [{"lease": "L1", "folio": "F2", "invoice_number": "INV-F2",
			"due_date": "2026-01-31", "outstanding": "900.00", "currency": "THB", "is_overdue": True}])
		self.assertEqual(out["unlinked_lease_count"], 1)
		self.env.books["F2"].due_date = "2026-11-26"
		out = self.env.call("financial_attention", "P1")
		self.assertEqual(out["overdue"], "0.00")
		self.assertEqual(out["outstanding"], "900.00")

	def test_financial_attention_without_ar_view_has_no_money_and_crossproperty_is_denied(self):
		self.env.bind(); self.env.rent()
		self.env.permissions.remove(("City Ledger Account", "view_account"))
		out = self.env.call("financial_attention", "P1")
		self.assertFalse(out["available"])
		self.assertIsNone(out["outstanding"])
		self.assertIsNone(out["unpaid_invoice_count"])
		self.assertIsNone(out["items"])
		with self.assertRaises(Denied): self.env.call("financial_attention", "P2")

	def test_financial_attention_never_returns_partial_totals_for_broken_ownership(self):
		self.env.bind(); self.env.rent()
		self.env.docs["Folio"]["F1"].property = "P2"
		out = self.env.call("financial_attention", "P1")
		self.assertFalse(out["available"])
		self.assertIsNone(out["outstanding"])
		self.assertIsNone(out["overdue"])
		self.assertIsNone(out["items"])


if __name__ == "__main__":
	unittest.main()
