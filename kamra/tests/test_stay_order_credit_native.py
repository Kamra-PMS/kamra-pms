"""Installed scoped mixed-order room credit; synthetic data only."""

import uuid
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime
from werkzeug.test import EnvironBuilder

from kamra import service_accounts
from kamra.tests import test_stay_prepaid_native as funding_native


class StayOrderCreditNativeTest(funding_native.StayPrepaidNativeTest):
	def setUp(self):
		super().setUp()
		self.stack.enter_context(patch.dict(frappe.conf, {"stay_connector_vouchers_enabled": 1}))
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated order credit fixture
		self.writer = service_accounts.create_service_account(
			self.code + " order credit",
			["stay.catalog", "stay.bookings", "stay.receipts", "stay.prepaid", "stay.vouchers"],
			[self.home],
		)["user"]
		self.users.append(self.writer)
		frappe.set_user(self.writer)  # nosemgrep: frappe-setuser -- least-privilege order credit fixture
		self.allocation_id = str(uuid.uuid4())

	def dispatch(self, command, values):
		from frappe.handler import execute_cmd

		command = "kamra." + command
		old_request, old_form = getattr(frappe.local, "request", None), frappe.local.form_dict
		frappe.local.request = EnvironBuilder(
			method="GET" if command.endswith((".allocation", ".allocations")) else "POST",
			path="/api/method/" + command,
		).get_request()
		frappe.local.form_dict = frappe._dict(values)
		try:
			service_accounts.enforce_scope()
			return execute_cmd(command)
		finally:
			frappe.local.request, frappe.local.form_dict = old_request, old_form

	def credit(self, action="allocate", **changes):
		values = dict(
			property=self.home,
			allocation_id=self.allocation_id,
			correlation_key=self.correlation,
			stay_order_reference=self.order_reference,
			source_id=self.source_id,
			amount_minor=self.amount,
			currency="THB",
		)
		values.update(changes)
		return self.dispatch("stay_order_credit." + action, values)

	def voucher(self, action, **changes):
		values = dict(
			property=self.home,
			allocation_id=str(uuid.uuid4()),
			correlation_key=self.correlation,
			stay_order_reference=self.order_reference,
			stay_redemption_reference=str(uuid.uuid4()),
			source_id=self.source_id,
			funding_order_reference=self.order_reference,
			purpose="voucher",
			amount_minor=self.amount,
			currency="THB",
		)
		values.update(changes)
		return self.dispatch("stay_vouchers." + action, values)

	def release_credit(self, amount, key=None, original=None):
		return self.credit(
			action="release",
			allocation_id=key or str(uuid.uuid4()),
			original_allocation_id=original or self.allocation_id,
			amount_minor=amount,
		)

	def test_allocate_once_moves_room_share_without_second_collection(self):
		funded = self.prepaid(amount_minor=self.amount + 5000)
		held = self.hold()
		allocated = self.credit()
		self.assertEqual(allocated["reservation"], held["reservation"])
		self.assertEqual(allocated["purpose"], "order")
		self.assertEqual(allocated["source_id"], self.source_id)
		self.assertEqual(allocated["funding_order_reference"], self.order_reference)
		self.assertEqual(allocated["amount_minor"], self.amount)
		self.assertEqual(allocated["original_allocation_id"], "")
		self.assertNotIn("stay_redemption_reference", allocated)
		self.assertEqual(self.credit()["transfer"], allocated["transfer"])
		self.assertEqual(
			frappe.db.get_value("Reservation", held["reservation"], "advance_paid"), self.amount / 100
		)
		for _ in range(2):
			self.assertEqual(self.booking_command("confirm")["status"], "Confirmed")
		self.assertEqual(self.credit()["transfer"], allocated["transfer"])
		self.assertEqual(frappe.db.get_value("Folio", funded["folio"], "balance"), -50)
		self.assertEqual(frappe.db.count("Folio Payment"), self.money_counts["Folio Payment"] + 1)
		self.assertEqual(frappe.db.count("Reservation"), self.money_counts["Reservation"] + 1)
		from kamra.ledger import folio_reconciliation

		self.assertTrue(folio_reconciliation(self.home)["in_balance"])
		self.http.assert_not_called()
		self.mail.assert_not_called()

	def test_concurrent_duplicate_checkout_requests_post_one_transfer(self):
		self.prepaid(amount_minor=self.amount)
		held = self.hold()
		transfers = frappe.db.count("Prepaid Credit Transfer")
		results = [self.credit() for _ in range(3)]
		self.assertEqual(len({row["transfer"] for row in results}), 1)
		with self.assertRaisesRegex(frappe.ValidationError, "canonical room amount"):
			self.credit(allocation_id=str(uuid.uuid4()))
		self.assertEqual(frappe.db.count("Prepaid Credit Transfer"), transfers + 1)
		self.assertEqual(
			frappe.db.get_value("Reservation", held["reservation"], "advance_paid"), self.amount / 100
		)
		self.assertEqual(len(self.credit(action="allocations")["allocations"]), 1)

	def test_changed_replay_and_expired_hold_fail_closed(self):
		self.prepaid(amount_minor=self.amount)
		other = str(uuid.uuid4())
		self.prepaid(source_id=other, amount_minor=1000)
		held = self.hold()
		first = self.credit(amount_minor=100000)
		for change in ({"amount_minor": 99999}, {"source_id": other, "amount_minor": 100000}):
			with self.assertRaisesRegex(frappe.ValidationError, "request changed"):
				self.credit(**change)
		key = str(uuid.uuid4())
		self.release_credit(1000, key)
		with self.assertRaisesRegex(frappe.ValidationError, "request changed"):
			self.release_credit(999, key)
		frappe.db.set_value(
			"Reservation", held["reservation"], "hold_expires_on", add_to_date(now_datetime(), minutes=-1)
		)
		with self.assertRaises(frappe.ValidationError):
			self.credit(allocation_id=str(uuid.uuid4()), amount_minor=1000)
		self.assertEqual(self.credit(amount_minor=100000)["transfer"], first["transfer"])

	def test_funding_from_other_order_scope_and_flags_reject(self):
		other_order, alien = str(uuid.uuid4()), str(uuid.uuid4())
		self.prepaid(stay_order_reference=other_order, source_id=alien, amount_minor=self.amount)
		self.hold()
		with self.assertRaises(frappe.ValidationError):
			self.credit(source_id=alien)
		with self.assertRaises(frappe.ValidationError):
			self.credit(stay_order_reference=other_order, source_id=alien)
		with self.assertRaises(frappe.DoesNotExistError):
			self.credit(source_id=str(uuid.uuid4()))
		self.prepaid(amount_minor=self.amount)
		for flag in (
			"stay_connector_receipts_enabled",
			"stay_connector_prepaid_enabled",
			"prepaid_folio_credit_enabled",
		):
			with patch.dict(frappe.conf, {flag: 0}):
				with self.assertRaises(frappe.PermissionError):
					self.credit()
				self.assertEqual(self.credit(action="allocations")["allocations"], [])
		with self.assertRaises(frappe.PermissionError):
			self.credit(property=self.foreign)
		self.assertEqual(frappe.db.count("Stay Prepaid Allocation", {"property": self.home}), 0)
		frappe.set_user(self.user)  # nosemgrep: frappe-setuser -- catalog-only negative fixture
		with self.assertRaises(frappe.PermissionError):
			self.credit()
		self.assertEqual(service_accounts.scope_roles(["stay.receipts"]), {"Kamra Service Account"})

	def test_voucher_redemption_link_and_voucher_scope_are_rejected(self):
		self.prepaid(amount_minor=self.amount)
		redemption = str(uuid.uuid4())
		self.hold(stay_redemption_reference=redemption)
		with self.assertRaises(frappe.ValidationError):
			self.credit()
		with self.assertRaises(frappe.ValidationError):
			self.credit(action="allocations")
		self.booking_command("release")
		self.correlation = str(uuid.uuid4())
		self.hold()
		original = self.credit()
		with self.assertRaises(frappe.ValidationError):
			self.voucher("allocate", purpose="order")
		with self.assertRaises(frappe.ValidationError):
			self.voucher("release", original_allocation_id=self.allocation_id)
		with self.assertRaises(frappe.DoesNotExistError):
			self.voucher("allocation", allocation_id=self.allocation_id)
		with self.assertRaises(frappe.ValidationError):
			self.voucher("allocations")
		history = self.credit(action="allocations")["allocations"]
		self.assertEqual([row["transfer"] for row in history], [original["transfer"]])

	def test_release_after_cancel_returns_only_unused_credit(self):
		frappe.db.set_value(
			"Property", self.home, {"free_cancel_days": 20, "cancellation_fee": "First Night"}
		)
		frappe.clear_document_cache("Property", self.home)
		funded = self.prepaid(amount_minor=self.amount + 5000)
		held = self.hold()
		self.credit()
		self.booking_command("confirm")
		with self.assertRaises(frappe.ValidationError):
			self.release_credit(1)
		cancelled = self.booking_command("cancel")
		self.assertGreater(cancelled["cancellation_fee_minor"], 0)
		with self.assertRaises(frappe.ValidationError):
			self.release_credit(self.amount)
		folio = frappe.db.get_value(
			"Folio", {"reservation": held["reservation"], "folio_type": "Guest"}, "name"
		)
		unused = round(-float(frappe.db.get_value("Folio", folio, "balance")) * 100)
		self.assertGreater(unused, 0)
		self.assertLess(unused, self.amount)
		key = str(uuid.uuid4())
		released = self.release_credit(unused, key)
		self.assertEqual(released["amount_minor"], -unused)
		self.assertEqual(released["original_allocation_id"], self.allocation_id)
		self.assertEqual(self.release_credit(unused, key)["transfer"], released["transfer"])
		self.prepaid_refund(unused + 5000)
		self.assertEqual(frappe.db.get_value("Folio", funded["folio"], "balance"), 0)
		self.assertEqual(frappe.db.get_value("Folio", folio, "balance"), 0)
		self.assertEqual(frappe.db.count("Folio Payment"), self.money_counts["Folio Payment"] + 2)

	def test_complete_history_including_empty_and_released_hold(self):
		funded = self.prepaid(amount_minor=self.amount)
		held = self.hold()
		empty = self.credit(action="allocations")
		self.assertTrue(empty["complete"])
		self.assertEqual(empty["allocations"], [])
		self.assertEqual(empty["reservation"], held["reservation"])
		self.assertEqual(empty["net_allocated_minor"], 0)
		self.assertEqual(empty["room_amount_minor"], self.amount)
		self.assertNotIn("stay_redemption_reference", empty)
		original = self.credit()
		self.assertEqual(
			self.credit(action="allocations")["allocations"][0]["transfer"], original["transfer"]
		)
		with self.assertRaises(frappe.ValidationError):
			self.booking_command("release")
		key = str(uuid.uuid4())
		first = self.release_credit(self.amount, key)
		self.assertEqual(first["amount_minor"], -self.amount)
		self.assertEqual(self.release_credit(self.amount, key)["transfer"], first["transfer"])
		with self.assertRaises(frappe.ValidationError):
			self.release_credit(1)
		self.assertEqual(self.booking_command("release")["status"], "Cancelled")
		view = self.credit(action="allocations")
		self.assertTrue(view["complete"])
		self.assertEqual([row["amount_minor"] for row in view["allocations"]], [self.amount, -self.amount])
		self.assertEqual(view["net_allocated_minor"], 0)
		with self.assertRaises(frappe.PermissionError):
			self.credit(action="allocations", property=self.foreign)
		with self.assertRaises(frappe.DoesNotExistError):
			self.credit(action="allocations", correlation_key=str(uuid.uuid4()))
		self.prepaid_refund(self.amount)
		self.assertEqual(frappe.db.get_value("Folio", funded["folio"], "balance"), 0)
		self.assertEqual(self.quote()["rooms_left"], 1)

	def test_net_order_credit_is_capped_at_room_amount(self):
		funded = self.prepaid(amount_minor=self.amount + 50000)
		held = self.hold()
		self.credit(amount_minor=self.amount - 1000)
		with self.assertRaisesRegex(frappe.ValidationError, "canonical room amount"):
			self.credit(allocation_id=str(uuid.uuid4()), amount_minor=2000)
		self.credit(allocation_id=str(uuid.uuid4()), amount_minor=1000)
		with self.assertRaisesRegex(frappe.ValidationError, "canonical room amount"):
			self.credit(allocation_id=str(uuid.uuid4()), amount_minor=1)
		self.release_credit(500)
		self.credit(allocation_id=str(uuid.uuid4()), amount_minor=500)
		with self.assertRaisesRegex(frappe.ValidationError, "canonical room amount"):
			self.credit(allocation_id=str(uuid.uuid4()), amount_minor=1)
		view = self.credit(action="allocations")
		self.assertEqual(view["net_allocated_minor"], self.amount)
		self.assertEqual(len(view["allocations"]), 4)
		self.assertEqual(
			frappe.db.get_value("Reservation", held["reservation"], "advance_paid"), self.amount / 100
		)
		self.assertEqual(frappe.db.get_value("Folio", funded["folio"], "balance"), -500)
		self.assertEqual(self.booking_command("confirm")["status"], "Confirmed")
