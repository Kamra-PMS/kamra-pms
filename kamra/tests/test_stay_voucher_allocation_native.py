"""Installed scoped voucher funding/confirmation; synthetic data only."""

import uuid
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime
from werkzeug.test import EnvironBuilder

from kamra import service_accounts
from kamra.tests import test_stay_prepaid_native as funding_native
from kamra.tests.audit_fixtures import make_room


class StayVoucherAllocationNativeTest(funding_native.StayPrepaidNativeTest):
	def setUp(self):
		super().setUp()
		self.stack.enter_context(patch.dict(frappe.conf, {"stay_connector_vouchers_enabled": 1}))
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated voucher allocation fixture
		self.writer = service_accounts.create_service_account(
			self.code + " vouchers",
			["stay.catalog", "stay.bookings", "stay.receipts", "stay.prepaid", "stay.vouchers"],
			[self.home],
		)["user"]
		self.users.append(self.writer)
		frappe.set_user(self.writer)  # nosemgrep: frappe-setuser -- least-privilege voucher fixture
		self.redemption = str(uuid.uuid4())
		self.allocation_id = str(uuid.uuid4())

	def allocation(self, action="allocate", **changes):
		from frappe.handler import execute_cmd

		values = dict(
			property=self.home,
			allocation_id=self.allocation_id,
			correlation_key=self.correlation,
			stay_order_reference=self.order_reference,
			stay_redemption_reference=self.redemption,
			source_id=self.source_id,
			funding_order_reference=self.order_reference,
			purpose="voucher",
			amount_minor=100000,
			currency="THB",
		)
		values.update(changes)
		command = "kamra.stay_vouchers." + action
		old_request, old_form = getattr(frappe.local, "request", None), frappe.local.form_dict
		frappe.local.request = EnvironBuilder(
			method="GET" if action in ("allocation", "allocations") else "POST", path="/api/method/" + command
		).get_request()
		frappe.local.form_dict = frappe._dict(values)
		try:
			service_accounts.enforce_scope()
			return execute_cmd(command)
		finally:
			frappe.local.request, frappe.local.form_dict = old_request, old_form

	def test_credit_plus_verified_topup_required_before_confirmation(self):
		self.prepaid()
		held = self.hold(stay_redemption_reference=self.redemption)
		allocated = self.allocation()
		self.assertEqual(allocated["reservation"], held["reservation"])
		self.assertEqual(allocated["source_id"], self.source_id)
		self.assertEqual(allocated["original_allocation_id"], "")
		self.assertEqual(self.allocation()["transfer"], allocated["transfer"])
		self.assertEqual(self.allocation(action="allocation")["transfer"], allocated["transfer"])
		with self.assertRaises(frappe.ValidationError):
			self.booking_command("confirm")
		topup, source = str(uuid.uuid4()), str(uuid.uuid4())
		gap = self.amount - 100000
		with self.assertRaises(frappe.ValidationError):
			self.prepaid(
				stay_order_reference=topup, source_id=source, amount_minor=gap, source_status="pending"
			)
		with self.assertRaises(frappe.DoesNotExistError):
			self.allocation(
				allocation_id=str(uuid.uuid4()),
				purpose="top_up",
				source_id=source,
				funding_order_reference=topup,
				amount_minor=gap,
			)
		self.prepaid(stay_order_reference=topup, source_id=source, amount_minor=gap)
		self.allocation(
			allocation_id=str(uuid.uuid4()),
			purpose="top_up",
			source_id=source,
			funding_order_reference=topup,
			amount_minor=gap,
		)
		for _ in range(2):
			self.assertEqual(self.booking_command("confirm")["status"], "Confirmed")
		self.assertEqual(frappe.db.count("Folio Payment"), self.money_counts["Folio Payment"] + 2)
		self.assertEqual(
			frappe.db.get_value("Reservation", held["reservation"], "amount_after_tax"), self.amount / 100
		)
		self.http.assert_not_called()
		self.mail.assert_not_called()

	def test_lower_quote_retains_original_pool_credit_without_repricing(self):
		funded = self.prepaid(amount_minor=self.amount + 12345)
		self.hold(stay_redemption_reference=self.redemption)
		self.allocation(amount_minor=self.amount)
		self.assertEqual(self.booking_command("confirm")["status"], "Confirmed")
		self.assertEqual(frappe.db.get_value("Folio", funded["folio"], "balance"), -123.45)
		self.assertEqual(frappe.db.count("Folio Payment"), self.money_counts["Folio Payment"] + 1)

	def test_release_replay_then_release_hold_and_completed_refund(self):
		funded = self.prepaid()
		self.hold(stay_redemption_reference=self.redemption)
		self.allocation()
		with self.assertRaises(frappe.ValidationError):
			self.booking_command("release")
		with self.assertRaises(frappe.ValidationError):
			self.prepaid_refund(1)
		release = str(uuid.uuid4())
		args = dict(allocation_id=release, original_allocation_id=self.allocation_id, amount_minor=100000)
		first = self.allocation(action="release", **args)
		self.assertEqual(first["amount_minor"], -100000)
		self.assertEqual(first["original_allocation_id"], self.allocation_id)
		self.assertEqual(first["source_id"], self.source_id)
		self.assertEqual(self.allocation(action="release", **args)["transfer"], first["transfer"])
		with self.assertRaises(frappe.ValidationError):
			self.allocation(
				action="release",
				allocation_id=str(uuid.uuid4()),
				original_allocation_id=self.allocation_id,
				amount_minor=1,
			)
		self.assertEqual(self.booking_command("release")["status"], "Cancelled")
		self.prepaid_refund(100000)
		self.assertEqual(frappe.db.get_value("Folio", funded["folio"], "balance"), 0)
		self.assertEqual(frappe.db.count("Folio Payment"), self.money_counts["Folio Payment"] + 2)
		self.assertEqual(self.quote()["rooms_left"], 1)

	def test_unrelated_same_attributes_and_changed_sale_cannot_use_credit(self):
		self.prepaid()
		ordinary = self.hold()
		with self.assertRaises(frappe.ValidationError):
			self.allocation()
		self.booking_command("release")
		self.correlation = str(uuid.uuid4())
		held = self.hold(stay_redemption_reference=self.redemption)
		self.assertNotEqual(held["reservation"], ordinary["reservation"])
		for change in (
			{"stay_order_reference": str(uuid.uuid4())},
			{"stay_redemption_reference": str(uuid.uuid4())},
			{"funding_order_reference": str(uuid.uuid4())},
			{"purpose": "top_up"},
		):
			with self.assertRaises(frappe.ValidationError):
				self.allocation(**change)
		first = self.allocation()
		with self.assertRaises(frappe.ValidationError):
			self.allocation(amount_minor=99999)
		self.assertEqual(first["stay_redemption_reference"], self.redemption)

	def test_scope_foreign_property_opt_in_and_expired_hold_reject(self):
		self.prepaid()
		held = self.hold(stay_redemption_reference=self.redemption)
		with self.assertRaises(frappe.PermissionError):
			self.allocation(property=self.foreign)
		for flag in (
			"stay_connector_vouchers_enabled",
			"stay_connector_prepaid_enabled",
			"prepaid_folio_credit_enabled",
		):
			with patch.dict(frappe.conf, {flag: 0}):
				with self.assertRaises(frappe.PermissionError):
					self.allocation()
		frappe.db.set_value(
			"Reservation", held["reservation"], "hold_expires_on", add_to_date(now_datetime(), minutes=-1)
		)
		with self.assertRaises(frappe.ValidationError):
			self.allocation()
		frappe.set_user(self.user)  # nosemgrep: frappe-setuser -- catalog-only negative fixture
		with self.assertRaises(frappe.PermissionError):
			self.allocation()
		self.assertEqual(service_accounts.scope_roles(["stay.vouchers"]), {"Kamra Service Account"})

	def test_failed_allocation_journal_rolls_back_credit_and_retry(self):
		funded = self.prepaid()
		held = self.hold(stay_redemption_reference=self.redemption)
		with patch(
			"kamra.kamra.doctype.stay_prepaid_allocation.stay_prepaid_allocation.StayPrepaidAllocation.before_insert",
			side_effect=ValueError("synthetic journal failure"),
		):
			with self.assertRaises(ValueError):
				self.allocation()
		self.assertEqual(frappe.db.get_value("Folio", funded["folio"], "balance"), -1000)
		self.assertEqual(frappe.db.get_value("Reservation", held["reservation"], "advance_paid"), 0)
		self.allocation()
		self.assertEqual(frappe.db.get_value("Reservation", held["reservation"], "advance_paid"), 1000)

	def test_topup_cannot_rebind_to_another_redemption(self):
		self.prepaid()
		self.hold(stay_redemption_reference=self.redemption)
		self.allocation()
		topup, source, key = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
		self.prepaid(stay_order_reference=topup, source_id=source, amount_minor=1000)
		self.allocation(
			allocation_id=key,
			purpose="top_up",
			source_id=source,
			funding_order_reference=topup,
			amount_minor=1000,
		)
		self.allocation(
			action="release", allocation_id=str(uuid.uuid4()), original_allocation_id=key, amount_minor=1000
		)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated additional room
		make_room(self.home, self.room_type, "102")
		frappe.set_user(self.writer)  # nosemgrep: frappe-setuser -- scoped caller
		self.correlation, self.redemption = str(uuid.uuid4()), str(uuid.uuid4())
		self.hold(stay_redemption_reference=self.redemption)
		with self.assertRaises(frappe.ValidationError):
			self.allocation(
				allocation_id=str(uuid.uuid4()),
				purpose="top_up",
				source_id=source,
				funding_order_reference=topup,
				amount_minor=1000,
			)

	def test_staff_advance_alone_cannot_confirm_and_journal_is_immutable(self):
		self.prepaid()
		held = self.hold(stay_redemption_reference=self.redemption)
		self.allocation()
		frappe.db.set_value("Reservation", held["reservation"], "advance_paid", self.amount / 100)
		with self.assertRaises(frappe.ValidationError):
			self.booking_command("confirm")
		from kamra.stay_vouchers import _name

		doc = frappe.get_doc("Stay Prepaid Allocation", _name(self.home, self.allocation_id))
		with self.assertRaises(frappe.PermissionError):
			doc.save(ignore_permissions=True)
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc(doc.doctype, doc.name, ignore_permissions=True)

	def test_cancel_retains_canonical_fee_and_only_unused_credit_releases(self):
		frappe.db.set_value(
			"Property", self.home, {"free_cancel_days": 20, "cancellation_fee": "First Night"}
		)
		frappe.clear_document_cache("Property", self.home)
		self.prepaid(amount_minor=self.amount)
		held = self.hold(stay_redemption_reference=self.redemption)
		self.allocation(amount_minor=self.amount)
		self.booking_command("confirm")
		with self.assertRaises(frappe.ValidationError):
			self.allocation(
				action="release",
				allocation_id=str(uuid.uuid4()),
				original_allocation_id=self.allocation_id,
				amount_minor=1,
			)
		cancelled = self.booking_command("cancel")
		self.assertGreater(cancelled["cancellation_fee_minor"], 0)
		with self.assertRaises(frappe.ValidationError):
			self.allocation(
				action="release",
				allocation_id=str(uuid.uuid4()),
				original_allocation_id=self.allocation_id,
				amount_minor=self.amount,
			)
		folio = frappe.db.get_value(
			"Folio", {"reservation": held["reservation"], "folio_type": "Guest"}, "name"
		)
		unused = round(-float(frappe.db.get_value("Folio", folio, "balance")) * 100)
		self.assertGreater(unused, 0)
		self.assertLess(unused, self.amount)
		self.allocation(
			action="release",
			allocation_id=str(uuid.uuid4()),
			original_allocation_id=self.allocation_id,
			amount_minor=unused,
		)
		self.prepaid_refund(unused)
		self.assertEqual(frappe.db.get_value("Folio", folio, "balance"), 0)
		self.assertEqual(frappe.db.count("Folio Payment"), self.money_counts["Folio Payment"] + 2)

	def test_complete_allocation_read_recovers_missing_and_released_acknowledgements(self):
		held = self.hold(stay_redemption_reference=self.redemption)
		empty = self.allocation(action="allocations")
		self.assertTrue(empty["complete"])
		self.assertEqual(empty["reservation"], held["reservation"])
		self.assertEqual(empty["stay_redemption_reference"], self.redemption)
		self.assertEqual(empty["allocations"], [])
		self.prepaid()
		original = self.allocation()
		self.assertEqual(
			self.allocation(action="allocations")["allocations"][0]["transfer"], original["transfer"]
		)
		inverse = self.allocation(
			action="release",
			allocation_id=str(uuid.uuid4()),
			original_allocation_id=self.allocation_id,
			amount_minor=100000,
		)
		self.booking_command("release")
		view = self.allocation(action="allocations")
		self.assertEqual(len(view["allocations"]), 2)
		self.assertEqual(sum(row["amount_minor"] for row in view["allocations"]), 0)
		self.assertIn(inverse["transfer"], [row["transfer"] for row in view["allocations"]])
		with self.assertRaises(frappe.PermissionError):
			self.allocation(action="allocations", property=self.foreign)
		with self.assertRaises(frappe.DoesNotExistError):
			self.allocation(action="allocations", correlation_key=str(uuid.uuid4()))
		self.http.assert_not_called()
		self.mail.assert_not_called()
