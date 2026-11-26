"""Synthetic, rollback-only claims through the installed server entry points.

Run with bench --site <isolated-test-site> run-tests --app kamra
--module kamra.tests.test_ota_finance_claims. No bank, OTA or accounting
transmission is invoked by these workflows.
"""

from __future__ import annotations

import json
from decimal import Decimal
from unittest.mock import patch

import frappe

from kamra import api, cashier, folio as folio_mod, ledger, ota_finance, payables
from kamra.ota_finance_money import amount, money
from kamra.tests.audit_fixtures import (
	TODAY,
	YESTERDAY,
	AuditTestCase,
	ensure_user,
	guest_folio,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

PROP_A, PROP_B = "UT OTA Claim A", "UT OTA Claim B"
FINANCE, DESK = "ut-ota-finance@example.com", "ut-ota-desk@example.com"


class TestOtaFinanceClaims(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger", "kamra.payables")
		# A supported zero-tax room configuration isolates the financial
		# controls: India Fixed honors tax_percent=0; Thailand treats zero
		# as unset and applies its standard7%. Home currency remains THB.
		make_property(PROP_A, business_date=TODAY, country="India", currency="THB", gst_mode="Fixed")
		make_property(PROP_B, business_date=TODAY, country="India", currency="THB", gst_mode="Fixed")
		self.rt = make_room_type(PROP_A, "OTAFC", base_price=1000, tax_percent=0)
		self.room = make_room(PROP_A, self.rt, "OTAFC101")
		self.res = make_reservation(
			PROP_A, self.rt, YESTERDAY, TODAY, status="Checked In", room=self.room,
			source="OTA", channel="Agoda", ota_ref="UT-AGODA-CLAIM-1000", is_pay_at_hotel=0,
		)
		self.folio = guest_folio(self.res.name)
		self.assertTrue(folio_mod.post_room_night(self.res, YESTERDAY))
		self.assertEqual(amount(frappe.get_doc("Folio", self.folio).grand_total), "1000.00")

	def claim(self, **overrides):
		payload = {
			"property": PROP_A, "folio": self.folio, "collection_mode": "Agoda Collect",
			"gross_amount": "1000.00", "commission_amount": "150.00", "commission_mode": "Deducted",
			"source_ref": self.res.ota_ref, "evidence": "Synthetic collection agreement: 1000 less 150 commission.",
			"idempotency_key": "ut-ota-claim-1",
		}
		payload.update(overrides)
		return ota_finance.create_claim(**payload)

	def ledger_balance(self, ledger: str, folio: str | None = None) -> Decimal:
		rows = frappe.get_all("Folio Ledger Entry", filters={
			"property": PROP_A, "folio": folio or self.folio, "ledger": ledger,
		}, fields=["debit", "credit"])
		return sum((money(r.debit) - money(r.credit) for r in rows), Decimal(0))

	def test_expected_payout_is_ar_not_cash_or_new_revenue(self):
		cash_before = frappe.db.count("Cashier Transaction", {"property": PROP_A})
		charge_before = frappe.db.count("Folio Charge", {"parent": self.folio})
		claim = self.claim()
		self.assertEqual(claim["expected_amount"], "850.00")
		self.assertEqual(claim["outstanding_amount"], "850.00")
		self.assertEqual(claim["bank_allocated_amount"], "0.00")
		# Exercise the ordinary app's legacy summary fallback too: expected
		# money must stay out of cash even when no cashier session exists.
		self.assertEqual(amount(api.cash_summary(PROP_A)["grand_total"]), "0.00")
		self.assertEqual(self.ledger_balance("Guest"), Decimal("0.00"))
		self.assertEqual(self.ledger_balance("AR"), Decimal("850.00"))
		self.assertEqual(frappe.db.count("Cashier Transaction", {"property": PROP_A}), cash_before)
		self.assertEqual(frappe.db.count("Folio Charge", {"parent": self.folio}), charge_before)
		doc = frappe.get_doc("Folio", self.folio)
		self.assertEqual(amount(doc.balance), "0.00")
		self.assertEqual([(p.mode, amount(p.amount)) for p in doc.payments], [("OTA Prepaid", "1000.00")])
		self.assertEqual(json.loads(frappe.get_doc("OTA Finance Claim", claim["name"]).payment_ref)["name"], doc.payments[0].name)
		self.assertFalse(claim["vendor_bill"])

	def test_retry_and_key_conflict_never_duplicate_receivable(self):
		first = self.claim()
		count = frappe.db.count("Folio Ledger Entry", {"folio": self.folio})
		again = self.claim()
		self.assertEqual(again["name"], first["name"])
		self.assertEqual(again["idempotent_replay"], 1)
		self.assertEqual(frappe.db.count("Folio Ledger Entry", {"folio": self.folio}), count)
		with self.assertRaisesRegex(frappe.ValidationError, "different claim payload"):
			self.claim(commission_amount="151.00")
		with self.assertRaisesRegex(frappe.ValidationError, "already has"):
			self.claim(idempotency_key="ut-ota-second-press")
		self.assertEqual(self.ledger_balance("AR"), Decimal("850.00"))

	def test_failed_ledger_post_rolls_back_the_non_cash_folio_projection(self):
		with patch("kamra.ledger.write_ledger_entry", side_effect=RuntimeError("synthetic ledger failure")):
			with self.assertRaisesRegex(RuntimeError, "synthetic ledger failure"):
				self.claim()
		self.assertEqual(len(frappe.get_doc("Folio", self.folio).payments), 0)
		self.assertEqual(amount(frappe.get_doc("Folio", self.folio).balance), "1000.00")
		self.assertFalse(frappe.db.exists("OTA Finance Claim", {"folio": self.folio}))
		self.assertEqual(self.ledger_balance("AR"), Decimal("0.00"))

	def test_property_collect_retains_guest_due_and_reuses_vendor_bill(self):
		res = frappe.get_doc("Reservation", self.res.name)
		res.is_pay_at_hotel = 1
		res.save(ignore_permissions=True)
		vendor = payables.save_vendor(PROP_A, "UT Agoda Commission", expense_category="Commissions & Marketing")["vendor"]
		with patch("kamra.erpnext_bridge.after_vendor_bill_change") as transmit:
			claim = self.claim(collection_mode="Property Collect", commission_mode="Separate", vendor=vendor)
			transmit.assert_not_called()
		self.assertEqual(claim["expected_amount"], "0.00")
		self.assertEqual(claim["status"], "Property Collect")
		self.assertEqual(self.ledger_balance("AR"), Decimal("0.00"))
		self.assertEqual(amount(frappe.get_doc("Folio", self.folio).balance), "1000.00")
		bill = frappe.get_doc("Vendor Bill", claim["vendor_bill"])
		self.assertEqual((bill.status, amount(bill.total)), ("Awaiting Approval", "150.00"))
		self.assertEqual(bill.bill_number, claim["name"])
		self.assertEqual(len(frappe.get_doc("Folio", self.folio).payments), 0)

	def test_models_refs_precision_and_currency_are_review_gates(self):
		for overrides in (
			{"source_ref": "wrong-original-reference"},
			{"collection_mode": "Unknown"},
			{"collection_mode": "Property Collect"},
			{"gross_amount": "999.99"},
			{"gross_amount": "1000.001"},
			{"commission_amount": "NaN"},
			{"commission_amount": "1e2"},
			{"commission_mode": "None"},
		):
			with self.subTest(overrides=overrides), self.assertRaises(frappe.ValidationError):
				self.claim(**overrides)
		frappe.db.set_value("Property", PROP_A, "currency", "JPY")
		with self.assertRaisesRegex(frappe.ValidationError, "two-decimal"):
			self.claim()
		self.assertFalse(frappe.db.exists("OTA Finance Claim", {"folio": self.folio}))

	def test_claimed_charge_and_transfer_cannot_be_voided_or_edited(self):
		claim = self.claim()
		doc = frappe.get_doc("Folio", self.folio)
		doc.charges[0].description = "changed source"
		with self.assertRaisesRegex(frappe.ValidationError, "immutable"):
			doc.save(ignore_permissions=True)
		doc = frappe.get_doc("Folio", self.folio)
		doc.payments[0].amount = 999
		with self.assertRaisesRegex(frappe.ValidationError, "immutable"):
			doc.save(ignore_permissions=True)
		doc = frappe.get_doc("OTA Finance Claim", claim["name"])
		doc.evidence = "silently replace evidence"
		with self.assertRaises(frappe.PermissionError):
			doc.save(ignore_permissions=True)
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("OTA Finance Claim", claim["name"], ignore_permissions=True)

	def test_generic_claimed_folio_save_cannot_append_another_room_receipt(self):
		self.claim()
		for kind in ("Payment", "Advance", "Refund"):
			with self.subTest(kind=kind):
				doc = frappe.get_doc("Folio", self.folio)
				doc.append("payments", {
					"posting_date": TODAY, "payment_kind": kind, "mode": "Cash",
					"amount": 1000, "currency": "THB",
				})
				folio_mod._recalculate(doc)
				with self.assertRaisesRegex(frappe.ValidationError, "additional receipts"):
					doc.save(ignore_permissions=True)
		self.assertEqual(len(frappe.get_doc("Folio", self.folio).payments), 1)
		self.assertEqual(amount(frappe.get_doc("Folio", self.folio).balance), "0.00")

	def test_generic_unclaimed_folio_save_cannot_receive_agoda_room_cash(self):
		doc = frappe.get_doc("Folio", self.folio)
		doc.append("payments", {
			"posting_date": TODAY, "payment_kind": "Payment", "mode": "Cash",
			"amount": 1000, "currency": "THB",
		})
		folio_mod._recalculate(doc)
		with self.assertRaisesRegex(frappe.ValidationError, "direct folio save"):
			doc.save(ignore_permissions=True)
		self.assertEqual(len(frappe.get_doc("Folio", self.folio).payments), 0)
		# The authorized claim can still make its private noncash transfer.
		self.assertEqual(self.claim()["expected_amount"], "850.00")

	def test_unchanged_legacy_cash_row_can_save_but_cannot_be_increased(self):
		# Prepare a historical receipt through the real Property Collect
		# entrypoint, then model old imported collection metadata changing.
		frappe.db.set_value("Reservation", self.res.name, "is_pay_at_hotel", 1)
		cashier.open_session(PROP_A, opening_float=0)
		api.add_folio_payment(self.folio, "Cash", 100, idempotency_key="legacy-receipt")
		frappe.db.set_value("Reservation", self.res.name, "is_pay_at_hotel", 0)
		doc = frappe.get_doc("Folio", self.folio)
		doc.save(ignore_permissions=True)
		self.assertEqual(amount(frappe.get_doc("Folio", self.folio).payments[0].amount), "100.00")
		doc = frappe.get_doc("Folio", self.folio)
		doc.payments[0].amount = 200
		folio_mod._recalculate(doc)
		with self.assertRaisesRegex(frappe.ValidationError, "direct folio save"):
			doc.save(ignore_permissions=True)

	def test_generic_claimed_folio_header_totals_cannot_be_tampered_with(self):
		self.claim()
		for field in ("charges_total", "tax_total", "grand_total", "payments_total", "balance"):
			with self.subTest(field=field):
				doc = frappe.get_doc("Folio", self.folio)
				doc.set(field, float(doc.get(field) or 0) + 1)
				with self.assertRaisesRegex(frappe.ValidationError, "Header amounts and balances"):
					doc.save(ignore_permissions=True)

	def test_property_currency_change_cannot_create_another_claim_on_old_currency_sources(self):
		self.claim()
		frappe.db.set_value("Property", PROP_A, "currency", "USD")
		with self.assertRaisesRegex(frappe.ValidationError, "source currency.*home currency"):
			self.claim(idempotency_key="after-currency-change")

	def test_generic_claimed_folio_save_cannot_create_a_guest_cash_refund(self):
		self.claim()
		doc = frappe.get_doc("Folio", self.folio)
		doc.append("payments", {
			"posting_date": TODAY, "payment_kind": "Refund", "mode": "Cash",
			"amount": -500, "currency": "THB",
		})
		folio_mod._recalculate(doc)
		with self.assertRaisesRegex(frappe.ValidationError, "authorized Deposit refund"):
			doc.save(ignore_permissions=True)
		self.assertEqual(len(frappe.get_doc("Folio", self.folio).payments), 1)
		self.assertEqual(amount(frappe.get_doc("Folio", self.folio).balance), "0.00")

	def test_deposit_collected_before_claim_remains_held_until_original_refund(self):
		cashier.open_session(PROP_A, opening_float=0)
		api.collect_security_deposit(self.res.name, 500, mode="Cash", idempotency_key="ut-before-claim-deposit")
		cash_count = frappe.db.count("Cashier Transaction", {"property": PROP_A})
		charge_count = frappe.db.count("Folio Charge", {"parent": self.folio})
		self.assertEqual(self.ledger_balance("Guest"), Decimal("1000.00"))
		self.assertEqual(self.ledger_balance("Deposit"), Decimal("-500.00"))
		self.assertEqual(amount(frappe.get_doc("Folio", self.folio).balance), "500.00")
		self.claim()
		self.assertEqual(self.ledger_balance("Guest"), Decimal("0.00"))
		self.assertEqual(self.ledger_balance("Deposit"), Decimal("-500.00"))
		self.assertEqual(self.ledger_balance("AR"), Decimal("850.00"))
		self.assertEqual(amount(frappe.get_doc("Folio", self.folio).balance, signed=True), "-500.00")
		self.assertEqual(frappe.db.count("Cashier Transaction", {"property": PROP_A}), cash_count)
		self.assertEqual(frappe.db.count("Folio Charge", {"parent": self.folio}), charge_count)
		self.assertEqual(amount(api.cash_summary(PROP_A)["grand_total"]), "500.00")
		api.refund_security_deposit(self.res.name, 500, mode="Cash", note="Synthetic deposit return")
		self.assertEqual(self.ledger_balance("Deposit"), Decimal("0.00"))
		self.assertEqual(self.ledger_balance("AR"), Decimal("850.00"))
		self.assertEqual(amount(frappe.get_doc("Folio", self.folio).balance), "0.00")
		self.assertEqual(amount(api.cash_summary(PROP_A)["grand_total"]), "0.00")

	def test_refunded_deposit_history_before_room_posting_does_not_block_claim(self):
		room = make_room(PROP_A, self.rt, "OTAFC102")
		res = make_reservation(PROP_A, self.rt, YESTERDAY, TODAY, status="Checked In", room=room,
		                       source="OTA", channel="Agoda", ota_ref="UT-AGODA-REFUNDED-DEP", is_pay_at_hotel=0)
		folio = guest_folio(res.name)
		cashier.open_session(PROP_A, opening_float=0)
		api.collect_security_deposit(res.name, 500, mode="Cash", idempotency_key="ut-early-refunded-deposit")
		api.refund_security_deposit(res.name, 500, mode="Cash", note="Synthetic pre-posting refund")
		folio_mod.post_room_night(res, YESTERDAY)
		claim = self.claim(folio=folio, source_ref=res.ota_ref, idempotency_key="ut-after-refunded-deposit")
		self.assertEqual(claim["expected_amount"], "850.00")
		self.assertEqual(self.ledger_balance("Guest", folio), Decimal("0.00"))
		self.assertEqual(self.ledger_balance("Deposit", folio), Decimal("0.00"))
		self.assertEqual(self.ledger_balance("AR", folio), Decimal("850.00"))

	def test_original_security_deposit_refund_writer_keeps_ledger_and_claim_intact(self):
		self.claim()
		cashier.open_session(PROP_A, opening_float=0)
		api.collect_security_deposit(self.res.name, 500, mode="Cash", idempotency_key="ut-ota-real-deposit")
		api.refund_security_deposit(self.res.name, 250, mode="Cash", note="Synthetic partial refund")
		self.assertEqual(self.ledger_balance("AR"), Decimal("850.00"))
		self.assertEqual(self.ledger_balance("Guest"), Decimal("0.00"))
		self.assertEqual(self.ledger_balance("Deposit"), Decimal("-250.00"))
		self.assertEqual(amount(frappe.get_doc("Folio", self.folio).balance, signed=True), "-250.00")
		# A later authorized refund appends new immutable evidence rather
		# than changing the first refund; its Deposit balance stays capped.
		api.refund_security_deposit(self.res.name, 250, mode="Cash", note="Synthetic remainder refund")
		self.assertEqual(self.ledger_balance("Deposit"), Decimal("0.00"))
		self.assertEqual(amount(frappe.get_doc("Folio", self.folio).balance), "0.00")
		self.assertEqual(self.ledger_balance("AR"), Decimal("850.00"))
		self.assertEqual(amount(api.cash_summary(PROP_A)["grand_total"]), "0.00")

	def test_ordinary_api_cannot_receive_room_twice_after_reservation_flag_changes(self):
		self.claim()
		# Simulate a legacy/import writer changing the editable reservation
		# flag. Immutable claim evidence remains authoritative for receipts.
		frappe.db.set_value("Reservation", self.res.name, "is_pay_at_hotel", 1)
		with self.assertRaisesRegex(frappe.ValidationError, "Do not receive"):
			api.add_folio_payment(self.folio, "Cash", 1000, idempotency_key="duplicate-room")
		self.assertEqual(self.ledger_balance("AR"), Decimal("850.00"))

	def test_separate_guest_extras_can_be_received_through_normal_api(self):
		self.claim()
		extra = api.split_folio(self.res.name)["folio"]
		api.add_folio_charge(extra, "Laundry", "Synthetic guest extra", 100, gst_rate=0)
		cashier.open_session(PROP_A, opening_float=0)
		api.add_folio_payment(extra, "Cash", 100, idempotency_key="ut-guest-extra")
		self.assertEqual(amount(frappe.get_doc("Folio", extra).balance), "0.00")
		with self.assertRaisesRegex(frappe.ValidationError, "Do not receive"):
			api.add_folio_payment(self.folio, "Cash", 100, idempotency_key="ut-room-again")
		self.assertEqual(self.ledger_balance("AR"), Decimal("850.00"))


	def test_claimed_booking_cannot_post_room_revenue_on_another_folio(self):
		self.claim()
		extra = api.split_folio(self.res.name)["folio"]
		with self.assertRaisesRegex(frappe.ValidationError, "already has an OTA claim"):
			api.add_folio_charge(extra, "Room", "Synthetic duplicate room charge", 1000, gst_rate=0)
		self.assertEqual(amount(frappe.get_doc("Folio", extra).grand_total), "0.00")

	def test_claimed_bill_corrections_are_blocked_before_register_or_ar_change(self):
		self.claim()
		folio_count = frappe.db.count("Folio", {"property": PROP_A})
		with self.assertRaisesRegex(frappe.ValidationError, "source of an OTA Finance claim"):
			api.part_settle_folio(self.folio)
		self.assertEqual(frappe.db.get_value("Folio", self.folio, "status"), "Open")
		self.assertEqual(frappe.db.count("Folio", {"property": PROP_A}), folio_count)
		folio_mod.close_folio(self.folio)
		before = {doctype: frappe.db.count(doctype, {"property": PROP_A}) for doctype in
		          ("Credit Note", "Cancelled Invoice", "City Ledger Entry", "Folio Ledger Entry")}
		for action in (lambda: ledger.issue_credit_note(self.folio, 10, "Synthetic room correction"),
		               lambda: api.cancel_invoice(self.folio, "Synthetic invoice cancellation")):
			with self.assertRaisesRegex(frappe.ValidationError, "source of an OTA Finance claim"):
				action()
		self.assertEqual(frappe.db.get_value("Folio", self.folio, "status"), "Closed")
		for doctype, count in before.items():
			self.assertEqual(frappe.db.count(doctype, {"property": PROP_A}), count)
		self.assertEqual(self.ledger_balance("AR"), Decimal("850.00"))

	def test_separate_unclaimed_guest_extra_keeps_ordinary_interim_invoice_and_cancellation(self):
		self.claim()
		extra = api.split_folio(self.res.name)["folio"]
		api.add_folio_charge(extra, "Laundry", "Synthetic separate extra", 100, gst_rate=0)
		cashier.open_session(PROP_A, opening_float=0)
		api.add_folio_payment(extra, "Cash", 100, idempotency_key="ut-extra-correction-control")
		settled = api.part_settle_folio(extra)
		self.assertEqual(settled["closed_folio"], extra)
		self.assertEqual(frappe.db.get_value("Folio", extra, "status"), "Closed")
		api.cancel_invoice(extra, "Synthetic ordinary extra invoice cancellation")
		self.assertEqual(frappe.db.get_value("Folio", extra, "status"), "Open")
		self.assertEqual(self.ledger_balance("AR"), Decimal("850.00"))

	def test_role_and_property_scopes_apply_to_normal_endpoints(self):
		ensure_user(FINANCE, ["Finance"])
		ensure_user(DESK, ["Front Desk"])
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- synthetic test actor
		with self.assertRaises(frappe.PermissionError):
			self.claim()
		with self.assertRaises(frappe.PermissionError):
			ota_finance.list_claims(PROP_A)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- synthetic test setup
		frappe.db.delete("User Permission", {"user": FINANCE})
		frappe.get_doc({"doctype": "User Permission", "user": FINANCE,
		                "allow": "Property", "for_value": PROP_B}).insert(ignore_permissions=True)
		frappe.clear_cache(user=FINANCE)
		frappe.set_user(FINANCE)  # nosemgrep: frappe-setuser -- synthetic restricted actor
		with self.assertRaises(frappe.PermissionError):
			self.claim()
		with self.assertRaises(frappe.PermissionError):
			ota_finance.preview_claim(PROP_A, self.folio)
		with self.assertRaises(frappe.PermissionError):
			self.claim(property=PROP_B)

	def test_exact_money_rejects_unsupported_input_without_rounding(self):
		self.assertEqual(amount(Decimal("0.01") + Decimal("0.02")), "0.03")
		self.assertEqual(amount("-1.25", signed=True), "-1.25")
		for value in (True, None, "NaN", "Infinity", "1e2", "1,000", "1.001", " 1.00", "1000000000.00", "-0.01"):
			with self.subTest(value=value), self.assertRaises(frappe.ValidationError):
				money(value)
