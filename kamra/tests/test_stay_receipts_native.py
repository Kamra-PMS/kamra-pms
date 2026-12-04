"""Verified receipt entrypoints against canonical folio writers on isolated CI only."""

import uuid
from datetime import datetime, timezone
from unittest.mock import patch

import frappe
from werkzeug.test import EnvironBuilder

from kamra import service_accounts
from kamra.tests import test_stay_booking_native as booking_native


class StayReceiptNativeTest(booking_native.StayBookingNativeTest):
	def setUp(self):
		super().setUp()
		self.stack.enter_context(patch.dict(frappe.conf, {"stay_connector_receipts_enabled": 1}))
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated receipt fixture
		result = service_accounts.create_service_account(
			self.code + " receipts", ["stay.catalog", "stay.bookings", "stay.receipts"], [self.home]
		)
		self.writer = result["user"]
		self.users.append(self.writer)
		frappe.set_user(self.writer)  # nosemgrep: frappe-setuser -- scoped synthetic writer
		self.source_id = str(uuid.uuid4())
		self.occurred = datetime.now(timezone.utc).isoformat()

	def receipt_command(self, action="post", **changes):
		from frappe.handler import execute_cmd

		values = dict(
			property=self.home,
			correlation_key=self.correlation,
			stay_order_reference=self.order_reference,
			source_kind="settlement",
			source_id=self.source_id,
			amount_minor=self.amount,
			currency="THB",
			evidence_digest="a" * 64,
			source_occurred_at=self.occurred,
			receiver="property",
			method="bank_transfer",
			source_status="paid",
		)
		values.update(changes)
		command = "kamra.stay_receipts." + action
		old_request, old_form = getattr(frappe.local, "request", None), frappe.local.form_dict
		frappe.local.request = EnvironBuilder(
			method="GET" if action == "receipt" else "POST", path="/api/method/" + command
		).get_request()
		frappe.local.form_dict = frappe._dict(values)
		try:
			service_accounts.enforce_scope()
			return execute_cmd(command)
		finally:
			frappe.local.request, frappe.local.form_dict = old_request, old_form

	def refund(self, amount, source=None, **changes):
		return self.receipt_command(
			source_kind="refund",
			source_id=source or str(uuid.uuid4()),
			amount_minor=amount,
			source_status="completed",
			original_source_id=self.source_id,
			**changes,
		)

	def test_distinct_installments_replay_and_explicit_confirmation(self):
		frappe.db.set_value("Property", self.home, "booking_payment_mode", "Full online")
		frappe.clear_document_cache("Property", self.home)
		initial = self.hold()
		half = self.amount // 2
		first = self.receipt_command(amount_minor=half)
		self.assertEqual(
			first,
			{
				**self.receipt_command(amount_minor=half),
				"checked_at": first["checked_at"],
				"expires_at": first["expires_at"],
			},
		)
		with self.assertRaises(frappe.ValidationError):
			self.booking_command("confirm")
		self.receipt_command(source_id=str(uuid.uuid4()), amount_minor=self.amount - half)
		state = self.booking_command("booking", method="GET")
		self.assertEqual(state["status"], "Held")
		self.assertEqual(state["advance_paid_minor"], self.amount)
		self.assertEqual(self.booking_command("confirm")["status"], "Confirmed")
		self.assertEqual(frappe.db.count("Folio Payment", {"parent": first["folio"]}), 2)
		self.assertEqual(frappe.db.count("Reservation"), self.money_counts["Reservation"] + 1)
		self.assertEqual(frappe.db.get_value("Folio", first["folio"], "reservation"), initial["reservation"])
		self.http.assert_not_called()
		self.mail.assert_not_called()

	def test_changed_source_cross_property_and_unrelated_sale_reject(self):
		self.hold()
		self.receipt_command()
		for changes in (
			{"amount_minor": self.amount - 1},
			{"stay_order_reference": str(uuid.uuid4())},
			{"correlation_key": str(uuid.uuid4())},
		):
			with self.assertRaises((frappe.ValidationError, frappe.DoesNotExistError)):
				self.receipt_command(**changes)
		with self.assertRaises(frappe.PermissionError):
			self.receipt_command(property=self.foreign)
		self.assertEqual(service_accounts.scope_roles(["stay.receipts"]), {"Kamra Service Account"})

	def test_completed_partial_refunds_and_cancel_replay(self):
		self.hold()
		paid = self.receipt_command()
		self.booking_command("confirm")
		self.booking_command("cancel")
		source = str(uuid.uuid4())
		half = self.amount // 2
		first = self.refund(half, source)
		self.assertEqual(self.refund(half, source)["payment_row"], first["payment_row"])
		self.refund(self.amount - half)
		self.assertEqual(frappe.db.get_value("Folio", paid["folio"], "payments_total"), 0)
		self.assertEqual(self.booking_command("booking", method="GET")["advance_paid_minor"], 0)
		with self.assertRaises(frappe.ValidationError):
			self.refund(1)
		self.assertEqual(frappe.db.count("Folio Payment", {"parent": paid["folio"]}), 3)
		self.assertEqual(frappe.db.get_value("Folio", paid["folio"], "status"), "Open")

	def test_atomic_evidence_and_ledger_failure_retry(self):
		initial = self.hold()
		before = frappe.db.count("Folio Payment")
		with patch(
			"kamra.kamra.doctype.stay_receipt.stay_receipt.StayReceipt.before_insert",
			side_effect=ValueError("fixture evidence failure"),
		):
			with self.assertRaises(ValueError):
				self.receipt_command()
		self.assertEqual(frappe.db.count("Folio Payment"), before)
		self.assertEqual(frappe.db.get_value("Reservation", initial["reservation"], "advance_paid"), 0)
		with patch("kamra.ledger.record_payment_ledger", side_effect=ValueError("fixture ledger failure")):
			with self.assertRaises(frappe.ValidationError):
				self.receipt_command()
		self.assertEqual(frappe.db.count("Folio Payment"), before)
		self.receipt_command()
		self.assertEqual(frappe.db.count("Folio Payment"), before + 1)

	def test_default_off_scope_and_unverified_input_reject(self):
		self.hold()
		self.assertTrue(self.command("connection")["capabilities"]["receipts"])
		with patch.dict(frappe.conf, {"stay_connector_receipts_enabled": 0}):
			self.assertFalse(self.command("connection")["capabilities"]["receipts"])
			with self.assertRaises(frappe.PermissionError):
				self.receipt_command()
		for changes in (
			{"receiver": "stay"},
			{"method": "gateway"},
			{"source_status": "pending"},
			{"currency": "USD"},
			{"evidence_digest": ""},
			{"source_occurred_at": ""},
		):
			with self.assertRaises(frappe.ValidationError):
				self.receipt_command(**changes)
		frappe.set_user(self.user)  # nosemgrep: frappe-setuser -- catalog-only negative fixture
		with self.assertRaises(frappe.PermissionError):
			self.receipt_command()

	def test_cancellation_policy_fee_and_closed_bill_refund_guard(self):
		frappe.db.set_value(
			"Property", self.home, {"free_cancel_days": 20, "cancellation_fee": "First Night"}
		)
		frappe.clear_document_cache("Property", self.home)
		self.hold()
		paid = self.receipt_command()
		self.booking_command("confirm")
		cancelled = self.booking_command("cancel")
		self.assertGreater(cancelled["cancellation_fee_minor"], 0)
		with self.assertRaises(frappe.ValidationError):
			self.refund(self.amount)
		# The canonical folio includes cancellation tax; the policy fee alone
		# is not a refundable-balance calculation.
		due_back = round(-float(frappe.db.get_value("Folio", paid["folio"], "balance")) * 100)
		self.assertLessEqual(due_back, self.amount - cancelled["cancellation_fee_minor"])
		self.assertGreater(due_back, 0)
		self.refund(due_back)
		frappe.db.set_value(
			"Folio", paid["folio"], {"status": "Closed", "invoice_number": "SYNTHETIC-ISSUED"}
		)
		count = frappe.db.count("Folio Payment", {"parent": paid["folio"]})
		with self.assertRaises(frappe.ValidationError):
			self.refund(1)
		self.assertEqual(frappe.db.count("Folio Payment", {"parent": paid["folio"]}), count)
		self.assertEqual(frappe.db.get_value("Folio", paid["folio"], "invoice_number"), "SYNTHETIC-ISSUED")
