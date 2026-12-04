"""Verified prepaid receipt entrypoints on disposable installed PMS only."""

import uuid
from unittest.mock import patch

import frappe
from werkzeug.test import EnvironBuilder

from kamra import service_accounts
from kamra.authz import act_as
from kamra.public_api import GUEST_AGENT
from kamra.tests import test_stay_receipts_native as receipt_native


class StayPrepaidNativeTest(receipt_native.StayReceiptNativeTest):
	def setUp(self):
		super().setUp()
		self.stack.enter_context(
			patch.dict(frappe.conf, {"stay_connector_prepaid_enabled": 1, "prepaid_folio_credit_enabled": 1})
		)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- disposable funding fixture
		self.writer = service_accounts.create_service_account(
			self.code + " prepaid",
			["stay.catalog", "stay.bookings", "stay.receipts", "stay.prepaid"],
			[self.home],
		)["user"]
		self.users.append(self.writer)
		frappe.set_user(self.writer)  # nosemgrep: frappe-setuser -- least-privilege synthetic caller

	def prepaid(self, action="post", **changes):
		from frappe.handler import execute_cmd

		values = dict(
			property=self.home,
			stay_order_reference=self.order_reference,
			source_kind="settlement",
			source_id=self.source_id,
			amount_minor=100000,
			currency="THB",
			evidence_digest="b" * 64,
			source_occurred_at=self.occurred,
			receiver="property",
			method="bank_transfer",
			source_status="paid",
		)
		values.update(changes)
		command = "kamra.stay_prepaid." + action
		old_request, old_form = getattr(frappe.local, "request", None), frappe.local.form_dict
		frappe.local.request = EnvironBuilder(
			method="GET" if action == "funding" else "POST", path="/api/method/" + command
		).get_request()
		frappe.local.form_dict = frappe._dict(values)
		try:
			service_accounts.enforce_scope()
			return execute_cmd(command)
		finally:
			frappe.local.request, frappe.local.form_dict = old_request, old_form

	def prepaid_refund(self, amount, source=None, **changes):
		return self.prepaid(
			source_kind="refund",
			source_id=source or str(uuid.uuid4()),
			amount_minor=amount,
			source_status="completed",
			original_source_id=self.source_id,
			**changes,
		)

	def test_prepaid_sale_replay_installments_and_refunds_have_no_room(self):
		reservations, guests = frappe.db.count("Reservation"), frappe.db.count("Guest")
		first = self.prepaid()
		self.assertEqual(self.prepaid()["payment_row"], first["payment_row"])
		self.assertEqual(self.prepaid(action="funding")["payment_row"], first["payment_row"])
		second = self.prepaid(source_id=str(uuid.uuid4()), amount_minor=20000)
		self.assertNotEqual(first["folio"], second["folio"])
		refund_id = str(uuid.uuid4())
		refunded = self.prepaid_refund(25000, refund_id)
		self.assertEqual(self.prepaid_refund(25000, refund_id)["payment_row"], refunded["payment_row"])
		self.assertEqual(frappe.db.get_value("Folio", first["folio"], "balance"), -750)
		self.assertEqual(frappe.db.count("Reservation"), reservations)
		self.assertEqual(frappe.db.count("Guest"), guests)
		self.assertFalse(frappe.db.get_value("Folio", first["folio"], "invoice_number"))
		from kamra.ledger import folio_reconciliation

		self.assertTrue(folio_reconciliation(self.home)["in_balance"])
		self.http.assert_not_called()
		self.mail.assert_not_called()

	def test_prepaid_funding_scope_gate_and_independent_source_guards(self):
		for flag in ("stay_connector_prepaid_enabled", "prepaid_folio_credit_enabled"):
			with patch.dict(frappe.conf, {flag: 0}):
				with self.assertRaises(frappe.PermissionError):
					self.prepaid()
		for changes in (
			{"method": "gateway"},
			{"receiver": "stay"},
			{"source_status": "pending"},
			{"currency": "USD"},
			{"evidence_digest": ""},
			{"source_occurred_at": ""},
		):
			with self.assertRaises(frappe.ValidationError):
				self.prepaid(**changes)
		with self.assertRaises(frappe.PermissionError):
			self.prepaid(property=self.foreign)
		frappe.set_user(self.user)  # nosemgrep: frappe-setuser -- catalog-only negative fixture
		with self.assertRaises(frappe.PermissionError):
			self.prepaid()
		self.assertEqual(service_accounts.scope_roles(["stay.prepaid"]), {"Kamra Service Account"})

	def test_prepaid_source_cannot_also_post_an_ordinary_room_receipt(self):
		self.hold()
		self.receipt_command()
		with self.assertRaises(frappe.ValidationError):
			self.prepaid(amount_minor=self.amount)
		other = str(uuid.uuid4())
		self.prepaid(source_id=other, amount_minor=10000)
		with self.assertRaises(frappe.ValidationError):
			self.receipt_command(source_id=other, amount_minor=10000)
		with self.assertRaises(frappe.ValidationError):
			self.prepaid(source_id=other, stay_order_reference=str(uuid.uuid4()), amount_minor=10000)

	def test_prepaid_source_cannot_rebind_to_another_service_account(self):
		self.prepaid()
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- synthetic second authorized key
		other = service_accounts.create_service_account(
			self.code + " replacement", ["stay.prepaid"], [self.home]
		)["user"]
		self.users.append(other)
		frappe.set_user(other)  # nosemgrep: frappe-setuser -- authorized but unrelated service identity
		with self.assertRaises(frappe.PermissionError):
			self.prepaid()

	def test_prepaid_allocation_limits_completed_source_refunds(self):
		funded = self.prepaid()
		held = self.hold()
		from kamra.folio import open_folio
		from kamra.prepaid_credit import transfer

		with act_as(GUEST_AGENT):
			target = open_folio(frappe.get_doc("Reservation", held["reservation"]))
			transfer(
				property=self.home,
				source_folio=funded["folio"],
				source_payment=funded["payment_row"],
				target_folio=target,
				amount_minor=60000,
				currency="THB",
				idempotency_key=str(uuid.uuid4()),
			)
		self.prepaid_refund(40000)
		with self.assertRaises(frappe.ValidationError):
			self.prepaid_refund(1)
		with self.assertRaises(frappe.ValidationError):
			self.prepaid_refund(1, stay_order_reference=str(uuid.uuid4()))
		self.assertEqual(frappe.db.get_value("Folio", funded["folio"], "balance"), 0)
		self.assertEqual(frappe.db.get_value("Folio", target, "prepaid_credit_total"), 600)

	def test_prepaid_source_atomicity_and_unbound_staff_refund_rejection(self):
		before = frappe.db.count("Folio Payment")
		with patch("kamra.ledger.record_payment_ledger", side_effect=ValueError("synthetic ledger failure")):
			with self.assertRaises(frappe.ValidationError):
				self.prepaid()
		self.assertEqual(frappe.db.count("Folio Payment"), before)
		funded = self.prepaid()
		from kamra.api import refund_folio_payment

		with act_as(GUEST_AGENT):
			with self.assertRaises(frappe.PermissionError):
				refund_folio_payment(
					funded["folio"],
					amount=100,
					mode="Bank Transfer",
					reason="Unbound synthetic refund",
					payment_row=funded["payment_row"],
					idempotency_key=str(uuid.uuid4()),
				)
		self.assertEqual(frappe.db.count("Folio Payment"), before + 1)
		from kamra.stay_receipts import _name

		doc = frappe.get_doc(
			"Stay Prepaid Funding", _name(self.home, self.writer, "settlement", self.source_id)
		)
		with self.assertRaises(frappe.PermissionError):
			doc.save(ignore_permissions=True)
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc(doc.doctype, doc.name, ignore_permissions=True)
