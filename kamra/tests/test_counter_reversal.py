"""Rollback-only canonical Counter cancellation/refund compatibility checks."""

import os
from decimal import Decimal
from unittest.mock import patch

import frappe

from kamra import api, cashier, counter_reversal
from kamra.tests import test_counter_income as baseline
from kamra.tests.audit_fixtures import ensure_user


class TestCounterReversal(baseline.TestCounterIncome):
	def setUp(self):
		if (
			frappe.local.site != os.environ.get("KAMRA_STAY_CONNECTOR_TEST_SITE")
			or frappe.conf.db_host != "fixture-db"
			or not frappe.conf.mute_emails
			or not frappe.conf.pause_scheduler
		):
			raise RuntimeError("Explicit isolated Counter test site required")
		super().setUp()
		self._stack.enter_context(
			patch("requests.sessions.Session.request", side_effect=AssertionError("external HTTP forbidden"))
		)
		self._stack.enter_context(patch("frappe.sendmail", side_effect=AssertionError("email forbidden")))

	def cancelled(self):
		result = self.bill(amount="10.50")
		cashier.open_session(baseline.PROP_A, opening_float=0)
		self.pay(result["folio"], "4.00", key="counter-first")
		self.pay(result["folio"], "7.24", key="counter-second")
		counter_reversal.cancel_counter_bill(result["folio"], "Synthetic cancelled service")
		return frappe.get_doc("Folio", result["folio"])

	def test_cancel_and_distinct_partial_refunds_replay_without_room(self):
		before = frappe.db.count("Reservation")
		doc = self.cancelled()
		self.assertEqual(len(doc.charges), 2)
		self.assertEqual(Decimal(str(doc.balance)), Decimal("-11.24"))
		first = counter_reversal.cancel_counter_bill(doc.name, "Synthetic cancelled service")
		self.assertEqual(first["idempotent_replay"], 1)
		for amount, key in (("2.00", "return-1"), ("2.00", "return-2")):
			result = counter_reversal.refund_counter_payment(
				doc.name, doc.payments[0].name, amount, "Synthetic returned funds", key
			)
			repeat = counter_reversal.refund_counter_payment(
				doc.name, doc.payments[0].name, amount, "Synthetic returned funds", key
			)
			self.assertEqual(result["refund"], repeat["refund"])
		counter_reversal.refund_counter_payment(
			doc.name, doc.payments[1].name, "7.24", "Synthetic returned funds", "return-3"
		)
		current = frappe.get_doc("Folio", doc.name)
		self.assertEqual((len(current.charges), len(current.payments)), (2, 5))
		self.assertEqual(Decimal(str(current.balance)), Decimal(0))
		self.assertEqual(self.net(doc.name), Decimal(0))
		self.assertFalse(current.invoice_number)
		self.assertEqual(frappe.db.count("Reservation"), before)
		with self.assertRaises(frappe.ValidationError):
			counter_reversal.refund_counter_payment(
				doc.name, doc.payments[0].name, "2.01", "Synthetic returned funds", "return-1"
			)
		with self.assertRaises(frappe.ValidationError):
			counter_reversal.refund_counter_payment(
				doc.name, doc.payments[0].name, "0.01", "Synthetic returned funds", "return-4"
			)
		with self.assertRaises(frappe.ValidationError):
			counter_reversal.cancel_counter_bill(doc.name, "Changed cancellation")

	def test_direct_counter_void_and_refund_are_not_a_permission_bypass(self):
		result = self.bill()
		doc = frappe.get_doc("Folio", result["folio"])
		with self.assertRaises(frappe.PermissionError):
			api.void_folio_charge(doc.name, doc.charges[0].name, "Unscoped correction")
		cashier.open_session(baseline.PROP_A, opening_float=0)
		self.pay(doc.name, "107.00")
		counter_reversal.cancel_counter_bill(doc.name, "Synthetic cancel")
		current = frappe.get_doc("Folio", doc.name)
		with self.assertRaises(frappe.PermissionError):
			api.refund_folio_payment(
				doc.name,
				amount=10,
				mode="Cash",
				reason="Unscoped refund",
				payment_row=current.payments[0].name,
				idempotency_key="unscoped",
			)
		self.assertEqual(len(frappe.get_doc("Folio", doc.name).payments), 1)
		with self.assertRaises(frappe.ValidationError):
			current.charges[1].amount = -1
			current.save(ignore_permissions=True)

	def test_counter_reversal_keeps_issued_invoice_and_property_boundaries(self):
		result = self.bill()
		cashier.open_session(baseline.PROP_A, opening_float=0)
		self.pay(result["folio"], "107.00")
		api.close_folio(result["folio"])
		before = frappe.get_doc("Folio", result["folio"])
		with self.assertRaises(frappe.ValidationError):
			counter_reversal.cancel_counter_bill(before.name, "Issued bill")
		current = frappe.get_doc("Folio", before.name)
		self.assertEqual(current.invoice_number, before.invoice_number)
		self.assertEqual(len(current.charges), 1)
		other = self.bill(idempotency_key="open-other")
		user = ensure_user("ut-counter-reversal-housekeeping@example.com", ["Housekeeping"])
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- synthetic unauthorized actor
		with self.assertRaises(frappe.PermissionError):
			counter_reversal.cancel_counter_bill(other["folio"], "Unauthorized")

	def test_counter_reversal_rolls_back_missing_charge_or_refund_ledger(self):
		result = self.bill()
		with (
			patch("kamra.ledger.record_charge_ledger", return_value=None),
			self.assertRaises(frappe.ValidationError),
		):
			counter_reversal.cancel_counter_bill(result["folio"], "Missing ledger")
		self.assertEqual(len(frappe.get_doc("Folio", result["folio"]).charges), 1)
		cashier.open_session(baseline.PROP_A, opening_float=0)
		self.pay(result["folio"], "107.00")
		counter_reversal.cancel_counter_bill(result["folio"], "Synthetic cancel")
		doc = frappe.get_doc("Folio", result["folio"])
		count = frappe.db.count("Cashier Transaction", {"property": baseline.PROP_A})
		with (
			patch("kamra.ledger.record_payment_ledger", return_value=None),
			self.assertRaises(frappe.ValidationError),
		):
			counter_reversal.refund_counter_payment(
				doc.name, doc.payments[0].name, "10.00", "Missing ledger", "missing-ledger"
			)
		self.assertEqual(len(frappe.get_doc("Folio", doc.name).payments), 1)
		self.assertEqual(frappe.db.count("Cashier Transaction", {"property": baseline.PROP_A}), count)
