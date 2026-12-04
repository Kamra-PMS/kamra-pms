"""Canonical prepaid transfers on disposable installed PMS, without providers."""

import uuid
from unittest.mock import patch

import frappe

from kamra import prepaid_credit
from kamra.authz import act_as
from kamra.public_api import GUEST_AGENT
from kamra.tests import test_stay_booking_native as booking_native


class PrepaidCreditNativeTest(booking_native.StayBookingNativeTest):
	def fixture(self):
		self.stack.enter_context(patch.dict(frappe.conf, {"prepaid_folio_credit_enabled": 1}))
		held = self.hold()
		with act_as(GUEST_AGENT):
			from kamra.api import add_folio_payment
			from kamra.folio import open_folio

			source = frappe.get_doc(
				dict(doctype="Folio", property=self.home, folio_type="Account", status="Open")
			)
			source.insert(ignore_permissions=True)
			add_folio_payment(
				source.name, "Bank Transfer", 1000, kind="Advance", idempotency_key=str(uuid.uuid4())
			)
			source.reload()
			target = open_folio(frappe.get_doc("Reservation", held["reservation"]))
		self.source, self.target, self.payment = source.name, target, source.payments[0].name
		self.reservation = held["reservation"]
		return dict(
			property=self.home,
			source_folio=self.source,
			source_payment=self.payment,
			target_folio=self.target,
			amount_minor=60000,
			currency="THB",
			idempotency_key=str(uuid.uuid4()),
		)

	def apply(self, values):
		with act_as(GUEST_AGENT):
			return prepaid_credit.transfer(**values)

	def test_partial_allocations_replay_and_one_collection(self):
		values = self.fixture()
		payments = frappe.db.count("Folio Payment")
		cashier = frappe.db.count("Cashier Transaction")
		first = self.apply(values)
		self.assertEqual(self.apply(values)["name"], first["name"])
		self.apply({**values, "amount_minor": 30000, "idempotency_key": str(uuid.uuid4())})
		self.assertEqual(frappe.db.count("Folio Payment"), payments)
		self.assertEqual(frappe.db.count("Cashier Transaction"), cashier)
		self.assertEqual(frappe.db.get_value("Folio", self.source, "balance"), -100)
		self.assertEqual(frappe.db.get_value("Folio", self.target, "payments_total"), 900)
		self.assertEqual(frappe.db.get_value("Folio", self.target, "prepaid_credit_total"), 900)
		self.assertEqual(frappe.db.get_value("Reservation", self.reservation, "advance_paid"), 900)
		from kamra.ledger import folio_reconciliation

		self.assertTrue(folio_reconciliation(self.home)["in_balance"])
		with self.assertRaises(frappe.ValidationError):
			self.apply({**values, "amount_minor": 60001})
		with self.assertRaises(frappe.ValidationError):
			self.apply({**values, "amount_minor": 10001, "idempotency_key": str(uuid.uuid4())})
		self.http.assert_not_called()
		self.mail.assert_not_called()

	def test_release_is_append_only_and_cannot_over_release(self):
		values = self.fixture()
		original = self.apply(values)
		release = {
			**values,
			"amount_minor": 20000,
			"idempotency_key": str(uuid.uuid4()),
			"reversal_of": original["name"],
		}
		first = self.apply(release)
		self.assertEqual(self.apply(release)["name"], first["name"])
		self.assertEqual(frappe.db.get_value("Folio", self.source, "balance"), -600)
		self.assertEqual(frappe.db.get_value("Folio", self.target, "balance"), -400)
		self.assertEqual(frappe.db.get_value("Reservation", self.reservation, "advance_paid"), 400)
		self.assertEqual(
			frappe.db.get_value("Prepaid Credit Transfer", original["name"], "amount_minor"), 60000
		)
		with self.assertRaises(frappe.ValidationError):
			self.apply({**release, "amount_minor": 40001, "idempotency_key": str(uuid.uuid4())})
		from kamra.ledger import folio_reconciliation

		self.assertTrue(folio_reconciliation(self.home)["in_balance"])

	def test_refund_only_unallocated_original_funds(self):
		values = self.fixture()
		self.apply(values)
		from kamra.api import refund_folio_payment

		with act_as(GUEST_AGENT):
			refund_folio_payment(
				self.source,
				amount=100,
				mode="Bank Transfer",
				reason="Synthetic completed refund",
				payment_row=self.payment,
				idempotency_key=str(uuid.uuid4()),
			)
			with self.assertRaises(frappe.ValidationError):
				refund_folio_payment(
					self.source,
					amount=301,
					mode="Bank Transfer",
					reason="Synthetic rejected refund",
					payment_row=self.payment,
					idempotency_key=str(uuid.uuid4()),
				)
		with self.assertRaises(frappe.ValidationError):
			self.apply({**values, "amount_minor": 30001, "idempotency_key": str(uuid.uuid4())})
		self.apply({**values, "amount_minor": 30000, "idempotency_key": str(uuid.uuid4())})
		from kamra.ledger import folio_reconciliation

		self.assertTrue(folio_reconciliation(self.home)["in_balance"])
		self.assertEqual(frappe.db.get_value("Folio", self.source, "balance"), 0)

	def test_default_off_foreign_currency_and_issued_folio_guards(self):
		values = self.fixture()
		with patch.dict(frappe.conf, {"prepaid_folio_credit_enabled": 0}):
			with self.assertRaises(frappe.PermissionError):
				self.apply(values)
		with self.assertRaises(frappe.PermissionError):
			self.apply({**values, "property": self.foreign})
		for changes in (
			{"currency": "USD"},
			{"amount_minor": 1.5},
			{"amount_minor": True},
			{"source_payment": "unrelated"},
		):
			with self.assertRaises(frappe.ValidationError):
				self.apply({**values, **changes})
		frappe.db.set_value("Folio", self.target, "status", "Closed")
		with self.assertRaises(frappe.ValidationError):
			self.apply(values)
		self.assertNotIn(prepaid_credit.transfer, frappe.whitelisted)

	def test_atomic_ledger_failure_and_immutable_sources(self):
		values = self.fixture()
		count = frappe.db.count("Prepaid Credit Transfer")
		ledger = frappe.db.count("Folio Ledger Entry")
		with patch("kamra.ledger.write_ledger_entry", side_effect=ValueError("synthetic ledger fault")):
			with self.assertRaises(ValueError):
				self.apply(values)
		self.assertEqual(frappe.db.count("Prepaid Credit Transfer"), count)
		self.assertEqual(frappe.db.count("Folio Ledger Entry"), ledger)
		self.assertEqual(frappe.db.get_value("Reservation", self.reservation, "advance_paid"), 0)
		posted = self.apply(values)
		doc = frappe.get_doc("Prepaid Credit Transfer", posted["name"])
		with self.assertRaises(frappe.PermissionError):
			doc.save(ignore_permissions=True)
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc(doc.doctype, doc.name, ignore_permissions=True)
		source = frappe.get_doc("Folio", self.source)
		source.payments[0].amount = 2000
		with self.assertRaises(frappe.PermissionError):
			source.save(ignore_permissions=True)
		target = frappe.get_doc("Folio", self.target)
		target.has_prepaid_credit = 0
		with self.assertRaises(frappe.PermissionError):
			target.save(ignore_permissions=True)

	def test_checkin_transfer_is_idempotent_without_new_payment(self):
		values = self.fixture()
		first = self.apply(values)
		self.apply(
			{
				**values,
				"amount_minor": 10000,
				"idempotency_key": str(uuid.uuid4()),
				"reversal_of": first["name"],
			}
		)
		payments = frappe.db.count("Folio Payment")
		from kamra.ledger import folio_reconciliation, transfer_advances_to_guest

		with act_as(GUEST_AGENT):
			self.assertEqual(transfer_advances_to_guest(self.reservation), 500)
			self.assertEqual(transfer_advances_to_guest(self.reservation), 0)
		self.assertEqual(frappe.db.count("Folio Payment"), payments)
		deposit = frappe.db.sql(
			"SELECT SUM(credit-debit) FROM `tabFolio Ledger Entry` WHERE folio=%s AND ledger='Deposit'",
			(self.target,),
		)[0][0]
		with self.assertRaises(frappe.ValidationError):
			self.apply(
				{
					**values,
					"amount_minor": 10000,
					"idempotency_key": str(uuid.uuid4()),
					"reversal_of": first["name"],
				}
			)
		self.assertEqual(deposit, 0)
		self.assertTrue(folio_reconciliation(self.home)["in_balance"])
