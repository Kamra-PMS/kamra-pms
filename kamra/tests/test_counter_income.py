"""Counter income through normal installed PMS entry points, rollback fixtures."""

from __future__ import annotations

import json
from decimal import Decimal
from unittest.mock import patch

import frappe

from kamra import api, cashier, counter_income, ledger
from kamra.ota_finance_money import money
from kamra.tests.audit_fixtures import TODAY, AuditTestCase, ensure_user, make_property

PROP_A, PROP_B = "UT Counter Income A", "UT Counter Income B"


class TestCounterIncome(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		for prop in self.properties:
			make_property(prop, business_date=TODAY, country="Thailand", currency="THB")
		self.laundry = self.code("UTCI-LAUNDRY", description="Laundry income", charge_type="Laundry", default_tax_rate=7)
		self.parking = self.code("UTCI-PARKING", description="Parking income", charge_type="Misc", default_tax_rate=0)

	def code(self, name, **fields):
		payload = {"code": name, "description": name, "property": PROP_A, "txn_type": "Revenue",
		           "revenue_group": "Other", "charge_type": "Misc", "default_tax_rate": 0,
		           "disabled": 0, "gl_code": "UT-INCIDENTAL", **fields}
		if frappe.db.exists("Transaction Code", name):
			doc = frappe.get_doc("Transaction Code", name)
			doc.update(payload)
			doc.save(ignore_permissions=True)
		else:
			doc = frappe.get_doc({"doctype": "Transaction Code", **payload}).insert(ignore_permissions=True)
		return doc.name

	def bill(self, **overrides):
		payload = {"property": PROP_A, "description": "Wash bag one", "amount": "100.00",
		           "income_category": self.laundry, "idempotency_key": "ut-counter-bill-1"}
		payload.update(overrides)
		return counter_income.create_counter_bill(**payload)

	def net(self, folio):
		rows = frappe.get_all("Folio Ledger Entry", filters={"folio": folio, "ledger": "Guest"}, fields=["debit", "credit"])
		return sum((Decimal(str(row.debit)) - Decimal(str(row.credit)) for row in rows), Decimal(0))

	def pay(self, folio, amount, key="ut-counter-receipt-1", **kwargs):
		return api.add_folio_payment(folio, "Cash", amount, idempotency_key=key, **kwargs)

	def test_creation_posts_one_existing_guest_charge_and_no_receipt(self):
		cash_before = frappe.db.count("Cashier Transaction", {"property": PROP_A})
		ar_before = frappe.db.count("City Ledger Entry", {"property": PROP_A})
		result = self.bill(bill_to_name="Synthetic counter customer")
		self.assertEqual((result["amount"], result["tax_amount"], result["grand_total"]), ("100.00", "7.00", "107.00"))
		self.assertFalse(result["receipt_recorded"])
		doc = frappe.get_doc("Folio", result["folio"])
		self.assertEqual((doc.folio_type, doc.status, len(doc.charges), len(doc.payments)), ("Counter", "Open", 1, 0))
		self.assertFalse(doc.reservation)
		self.assertEqual(self.net(doc.name), Decimal("107.00"))
		self.assertEqual(doc.charges[0].transaction_code, self.laundry)
		self.assertEqual(doc.charges[0].gl_code, "UT-INCIDENTAL")
		self.assertEqual(frappe.db.count("Cashier Transaction", {"property": PROP_A}), cash_before)
		self.assertEqual(frappe.db.count("City Ledger Entry", {"property": PROP_A}), ar_before)
		self.assertEqual(json.loads(doc.counter_source)["category_label"], "Laundry income")

	def test_create_retry_is_durable_and_conflicting_key_is_rejected(self):
		first = self.bill()
		again = self.bill()
		self.assertEqual(first["folio"], again["folio"])
		self.assertEqual(again["idempotent_replay"], 1)
		self.assertEqual(frappe.db.count("Folio Ledger Entry", {"folio": first["folio"]}), 1)
		with self.assertRaisesRegex(frappe.ValidationError, "different bill payload"):
			self.bill(amount="101.00")

	def test_fractional_cent_tax_rounds_half_up_on_create_partial_pay_and_close(self):
		result = self.bill(amount="10.50")
		self.assertEqual((result["tax_amount"], result["grand_total"]), ("0.74", "11.24"))
		cashier.open_session(PROP_A, opening_float=0)
		part = self.pay(result["folio"], "4.00")
		self.assertEqual(Decimal(str(part["balance"])), Decimal("7.24"))
		self.pay(result["folio"], "7.24", key="ut-counter-receipt-2")
		self.assertEqual(self.net(result["folio"]), Decimal("0.00"))
		closed = api.close_folio(result["folio"])
		self.assertTrue(closed["invoice_number"])
		doc = frappe.get_doc("Folio", result["folio"])
		self.assertEqual((Decimal(str(doc.grand_total)), Decimal(str(doc.balance))), (Decimal("11.24"), Decimal("0.00")))
		self.assertEqual(Decimal(str(doc.charges[0].gst_amount)), Decimal("0.74"))

	def test_non_tie_fractional_tax_stays_exact(self):
		result = self.bill(amount="100.01")
		self.assertEqual((result["tax_amount"], result["grand_total"]), ("7.00", "107.01"))
		cashier.open_session(PROP_A, opening_float=0)
		paid = self.pay(result["folio"], "107.01")
		self.assertEqual(Decimal(str(paid["balance"])), Decimal("0.00"))
		self.assertEqual(self.net(result["folio"]), Decimal("0.00"))

	def test_existing_parking_category_preserves_original_misc_code_without_inventing_one(self):
		count = frappe.db.count("Transaction Code")
		result = self.bill(description="Parking ticket A", income_category=self.parking, amount="50.00")
		self.assertEqual((result["charge_type"], result["grand_total"]), ("Misc", "50.00"))
		self.assertEqual(frappe.db.count("Transaction Code"), count)
		self.assertEqual(frappe.get_doc("Folio", result["folio"]).charges[0].transaction_code, self.parking)

	def test_categories_are_active_scoped_incidental_revenue_only(self):
		bad = []
		bad.append(self.code("UTCI-ROOM", charge_type="Room", revenue_group="Rooms"))
		bad.append(self.code("UTCI-PAYMENT", txn_type="Payment"))
		bad.append(self.code("UTCI-ADJUST", txn_type="Adjustment"))
		bad.append(self.code("UTCI-DISABLED", disabled=1))
		bad.append(self.code("UTCI-OTHER", property=PROP_B))
		global_code = self.code("UTCI-GLOBAL", property=None)
		names = {row["name"] for row in counter_income.counter_income_categories(PROP_A)["rows"]}
		self.assertTrue({self.laundry, self.parking, global_code} <= names)
		self.assertFalse(set(bad) & names)
		for code in bad:
			with self.subTest(code=code), self.assertRaises(frappe.ValidationError):
				self.bill(income_category=code, idempotency_key="bad-" + code)

	def test_invalid_money_free_text_tax_and_unknown_category_are_blocked(self):
		for value in ("NaN", "Infinity", "1e2", "1.001", "0.00", "-1", "1000000000.00"):
			with self.subTest(amount=value), self.assertRaises(frappe.ValidationError):
				self.bill(amount=value)
		for changes in ({"description": "bad\nline"}, {"description": "x" * 141}, {"tax_rate": "6.00"}, {"bill_to_name": "bad\x00name"}):
			with self.subTest(changes=changes), self.assertRaises(frappe.ValidationError):
				self.bill(**changes)
		with self.assertRaises(frappe.DoesNotExistError):
			self.bill(income_category="UTCI-NOT-A-CATEGORY")

	def test_receipts_require_positive_exact_home_currency_payment_and_key(self):
		result = self.bill()
		cashier.open_session(PROP_A, opening_float=0)
		for options in ({"kind": "Advance"}, {"kind": "Security Deposit"}, {"currency": "USD"}):
			with self.subTest(options=options), self.assertRaises(frappe.ValidationError):
				self.pay(result["folio"], "10.00", **options)
		for value in ("NaN", "1e1", "1.001", "108.00"):
			with self.subTest(amount=value), self.assertRaises(frappe.ValidationError):
				self.pay(result["folio"], value)
		with self.assertRaises(frappe.ValidationError):
			self.pay(result["folio"], "10.00", key=None)
		for mode in ("OTA Prepaid", "Company Credit", "Foreign Cash"):
			with self.subTest(mode=mode), self.assertRaises(frappe.ValidationError):
				api.add_folio_payment(result["folio"], mode, "10.00", idempotency_key="bad-mode")
		self.assertEqual(len(frappe.get_doc("Folio", result["folio"]).payments), 0)

	def test_receipt_retry_compares_mode_amount_reference_and_currency(self):
		result = self.bill()
		cashier.open_session(PROP_A, opening_float=0)
		self.pay(result["folio"], "50.00", reference="Synthetic receipt A")
		replay = self.pay(result["folio"], "50.00", reference="Synthetic receipt A")
		self.assertEqual(replay["idempotent_replay"], 1)
		for changes in ({"amount": "51.00"}, {"reference": "Synthetic receipt B"}, {"mode": "Bank Transfer"}, {"currency": "USD"}):
			payload = {"folio": result["folio"], "mode": "Cash", "amount": "50.00", "reference": "Synthetic receipt A", "idempotency_key": "ut-counter-receipt-1", **changes}
			with self.subTest(changes=changes), self.assertRaises(frappe.ValidationError):
				api.add_folio_payment(**payload)
		self.assertEqual(len(frappe.get_doc("Folio", result["folio"]).payments), 1)
		self.assertEqual(self.net(result["folio"]), Decimal("57.00"))

	def test_current_counter_child_replay_survives_a_stale_payment_key_lookup(self):
		result = self.bill()
		cashier.open_session(PROP_A, opening_float=0)
		self.pay(result["folio"], "50.00", reference="Synthetic race receipt")
		cash_before = frappe.db.count("Cashier Transaction", {"property": PROP_A})
		ledger_before = frappe.db.count("Folio Ledger Entry", {"folio": result["folio"]})
		# Model the old REPEATABLE READ snapshot missing a committed child
		# receipt before the parent FOR UPDATE read reloads current children.
		with patch.object(api, "_paid_with_key", return_value=None):
			replayed = self.pay(result["folio"], "50.00", reference="Synthetic race receipt")
			self.assertEqual(replayed["idempotent_replay"], 1)
			with self.assertRaisesRegex(frappe.ValidationError, "different payment payload"):
				self.pay(result["folio"], "51.00", reference="Synthetic race receipt")
		self.assertEqual(len(frappe.get_doc("Folio", result["folio"]).payments), 1)
		self.assertEqual(frappe.db.count("Cashier Transaction", {"property": PROP_A}), cash_before)
		self.assertEqual(frappe.db.count("Folio Ledger Entry", {"folio": result["folio"]}), ledger_before)
		self.assertEqual(self.net(result["folio"]), Decimal("57.00"))

	def test_stale_key_lookup_replay_does_not_recollect_a_fully_paid_counter_bill(self):
		result = self.bill()
		cashier.open_session(PROP_A, opening_float=0)
		self.pay(result["folio"], "107.00")
		with patch.object(api, "_paid_with_key", return_value=None):
			replayed = self.pay(result["folio"], "107.00")
		self.assertEqual(replayed["idempotent_replay"], 1)
		self.assertEqual(len(frappe.get_doc("Folio", result["folio"]).payments), 1)
		self.assertEqual(self.net(result["folio"]), Decimal("0.00"))

	def test_counter_corrections_are_rejected_before_notes_registers_or_ar_change(self):
		result = self.bill()
		cashier.open_session(PROP_A, opening_float=0)
		self.pay(result["folio"], "107.00")
		folio_count = frappe.db.count("Folio", {"property": PROP_A})
		with self.assertRaisesRegex(frappe.ValidationError, "Counter bill corrections require Finance review"):
			api.part_settle_folio(result["folio"])
		self.assertEqual(frappe.db.get_value("Folio", result["folio"], "status"), "Open")
		self.assertEqual(frappe.db.count("Folio", {"property": PROP_A}), folio_count)
		api.close_folio(result["folio"])
		before = {doctype: frappe.db.count(doctype, {"property": PROP_A}) for doctype in
		          ("Credit Note", "Cancelled Invoice", "City Ledger Entry", "Folio Ledger Entry")}
		for action in (lambda: ledger.issue_credit_note(result["folio"], 10, "Synthetic correction"),
		               lambda: api.cancel_invoice(result["folio"], "Synthetic cancellation")):
			with self.assertRaisesRegex(frappe.ValidationError, "Counter bill corrections require Finance review"):
				action()
		self.assertEqual(frappe.db.get_value("Folio", result["folio"], "status"), "Closed")
		for doctype, count in before.items():
			self.assertEqual(frappe.db.count(doctype, {"property": PROP_A}), count)
		self.assertEqual(self.net(result["folio"]), Decimal("0.00"))

	def test_direct_resource_source_or_receipt_forgery_is_rejected(self):
		result = self.bill()
		for field, value in (("counter_source", "{}"), ("bill_to_name", "Changed buyer"), ("folio_type", "Guest")):
			doc = frappe.get_doc("Folio", result["folio"])
			doc.set(field, value)
			with self.assertRaises(frappe.ValidationError):
				doc.save(ignore_permissions=True)
		doc = frappe.get_doc("Folio", result["folio"])
		doc.charges[0].amount = 1
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)
		doc = frappe.get_doc("Folio", result["folio"])
		doc.append("payments", {"posting_date": TODAY, "payment_kind": "Payment", "mode": "Cash", "amount": 107, "currency": "THB"})
		doc.flags.counter_income_receipt_folio = doc.name
		with self.assertRaises(frappe.PermissionError):
			doc.save(ignore_permissions=True)

	def test_creation_rolls_back_when_established_ledger_writer_fails(self):
		with patch("kamra.ledger.record_charge_ledger", side_effect=RuntimeError("synthetic charge ledger failure")):
			with self.assertRaisesRegex(frappe.ValidationError, "ledger evidence is incomplete"):
				self.bill()
		self.assertFalse(frappe.db.exists("Folio", {"property": PROP_A, "folio_type": "Counter"}))

	def test_normal_receipt_rolls_back_folio_cashier_and_ledger_on_failure(self):
		result = self.bill()
		cashier.open_session(PROP_A, opening_float=0)
		before = frappe.db.count("Cashier Transaction", {"property": PROP_A})
		with patch("kamra.ledger.record_payment_ledger", side_effect=RuntimeError("synthetic payment ledger failure")):
			with self.assertRaisesRegex(RuntimeError, "synthetic payment ledger failure"):
				self.pay(result["folio"], "50.00")
		self.assertEqual(len(frappe.get_doc("Folio", result["folio"]).payments), 0)
		self.assertEqual(frappe.db.count("Cashier Transaction", {"property": PROP_A}), before)
		self.assertEqual(self.net(result["folio"]), Decimal("107.00"))

	def test_roles_and_property_scope_follow_existing_folio_bill_permissions(self):
		finance = ensure_user("ut-counter-finance@example.com", ["Finance"])
		housekeeping = ensure_user("ut-counter-housekeeping@example.com", ["Housekeeping"])
		frappe.set_user(housekeeping)  # nosemgrep: frappe-setuser -- synthetic actor
		with self.assertRaises(frappe.PermissionError):
			self.bill()
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- synthetic setup
		frappe.get_doc({"doctype": "User Permission", "user": finance, "allow": "Property", "for_value": PROP_B}).insert(ignore_permissions=True)
		frappe.clear_cache(user=finance)
		frappe.set_user(finance)  # nosemgrep: frappe-setuser -- synthetic restricted actor
		with self.assertRaises(frappe.PermissionError):
			self.bill()
