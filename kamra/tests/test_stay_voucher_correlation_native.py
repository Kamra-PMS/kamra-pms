"""Voucher identities never imply prepaid money or completed entitlement use."""

import uuid
from unittest.mock import patch

import frappe

from kamra.tests import test_stay_receipts_native as receipt_native
from kamra.tests.audit_fixtures import make_room


class StayVoucherCorrelationNativeTest(receipt_native.StayReceiptNativeTest):
	def test_redemptions_share_original_sale_but_not_reservation(self):
		first_key, second_key = str(uuid.uuid4()), str(uuid.uuid4())
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated capacity fixture
		make_room(self.home, self.room_type, "102")
		frappe.set_user(self.writer)  # nosemgrep: frappe-setuser -- scoped writer
		with patch.dict(frappe.conf, {"stay_connector_vouchers_enabled": 1}):
			first = self.hold(stay_redemption_reference=first_key)
			self.assertEqual(
				self.hold(stay_redemption_reference=first_key)["reservation"], first["reservation"]
			)
			second_correlation = str(uuid.uuid4())
			second = self.hold(correlation_key=second_correlation, stay_redemption_reference=second_key)
			self.assertNotEqual(first["reservation"], second["reservation"])
			self.assertEqual(first["stay_order_reference"], second["stay_order_reference"])
			self.assertEqual(first["stay_redemption_reference"], first_key)
			self.assertEqual(second["stay_redemption_reference"], second_key)
		self.assertEqual(self.booking_command("release")["status"], "Cancelled")
		self.assertEqual(
			self.booking_command("release", correlation_key=second_correlation)["status"], "Cancelled"
		)
		self.assertEqual(self.quote()["rooms_left"], 2)

	def test_redemption_cannot_rebind_to_new_correlation_or_sale(self):
		key = str(uuid.uuid4())
		with patch.dict(frappe.conf, {"stay_connector_vouchers_enabled": 1}):
			first = self.hold(stay_redemption_reference=key)
			self.booking_command("release")
			for order in (self.order_reference, str(uuid.uuid4())):
				with self.assertRaises(frappe.UniqueValidationError):
					self.hold(
						correlation_key=str(uuid.uuid4()),
						stay_order_reference=order,
						stay_redemption_reference=key,
					)
			with self.assertRaises(frappe.ValidationError):
				self.hold(stay_redemption_reference=str(uuid.uuid4()))
			self.assertEqual(self.hold(stay_redemption_reference=key)["reservation"], first["reservation"])
		self.assertEqual(frappe.db.count("Reservation"), self.money_counts["Reservation"] + 1)

	def test_voucher_identity_requires_opt_in_and_scope(self):
		key = str(uuid.uuid4())
		with patch.dict(frappe.conf, {"stay_connector_vouchers_enabled": 0}):
			with self.assertRaises(frappe.PermissionError):
				self.hold(stay_redemption_reference=key)
		with patch.dict(frappe.conf, {"stay_connector_vouchers_enabled": 1}):
			with self.assertRaises(frappe.ValidationError):
				self.hold(stay_redemption_reference="voucher-code-must-not-be-sent")
			with self.assertRaises(frappe.PermissionError):
				self.hold(property=self.foreign, stay_redemption_reference=key)
		self.assertEqual(frappe.db.count("Reservation"), self.money_counts["Reservation"])

	def test_voucher_hold_cannot_fake_a_second_collection_or_confirm(self):
		with patch.dict(frappe.conf, {"stay_connector_vouchers_enabled": 1}):
			first = self.hold(stay_redemption_reference=str(uuid.uuid4()))
		self.assertEqual(first["advance_due_minor"], 0)
		with self.assertRaises(frappe.ValidationError):
			self.receipt_command()
		with self.assertRaises(frappe.ValidationError):
			self.booking_command("confirm")
		self.assertEqual(self.booking_command("booking", method="GET")["status"], "Held")
		self.assertEqual(self.booking_command("release")["status"], "Cancelled")
		self.assertEqual(frappe.db.count("Folio Payment"), self.money_counts["Folio Payment"])
		self.http.assert_not_called()
		self.mail.assert_not_called()
