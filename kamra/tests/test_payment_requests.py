"""Automatic payment requests before arrival (kamra.payments)."""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from kamra import api, payments
from kamra.folio import open_folio
from kamra.settings import clear_cache, write_kv
from kamra.tests.audit_fixtures import (
	PROP_A,
	AuditTestCase,
	make_guest,
	make_property,
	make_reservation,
	make_room_type,
)


def setting(key, value):
	write_kv(PROP_A, key, value)
	clear_cache(PROP_A)


class TestPaymentRequests(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		make_property(PROP_A, email="desk@ut-audit.example")
		frappe.db.delete("Channel Provider Connection", {"property": PROP_A})
		frappe.db.delete("Payment Gateway Settings", {"property": PROP_A})
		for like in ("msg_%", "payreq_%"):
			frappe.db.delete("Property Setting", {"property": PROP_A, "setting_key": ("like", like)})
		clear_cache(PROP_A)
		frappe.get_doc({"doctype": "Payment Gateway Settings", "property": PROP_A,
		                "gateway": "Razorpay", "enabled": 1, "test_mode": 0,
		                "webhook_secret": "ut-whsec", "key_secret": "ut-sec"}
		               ).insert(ignore_permissions=True)
		self.rt = make_room_type(PROP_A)
		self.guest = make_guest(email="guest@ut-audit.example", phone="+919800000081")
		self.res = self.booking(2)
		self._stack.enter_context(patch("kamra.booking_requests._email_ready", return_value=True))
		self.mail = self._stack.enter_context(patch("frappe.sendmail"))
		self.link = self._stack.enter_context(patch(
			"kamra.payments.create_payment_link", return_value={"url": "https://pay.example/l1"}))

	def tearDown(self):
		super().tearDown()
		clear_cache(PROP_A)

	def booking(self, days, **fields):
		arrive = add_days(nowdate(), days)
		return make_reservation(PROP_A, self.rt, arrive, add_days(arrive, 2), guest=self.guest, **fields)

	def sent_to(self, res):
		return [c for c in self.mail.call_args_list
		        if c.kwargs.get("reference_name") == res.name]

	def test_off_unless_turned_on(self):
		payments.run_payment_requests()
		self.mail.assert_not_called()

	def test_asks_once_with_the_link_and_logs_it_on_the_booking(self):
		setting("msg_payreq_email", 1)
		payments.run_payment_requests()
		sent = self.sent_to(self.res)
		self.assertEqual(len(sent), 1)
		self.assertIn("https://pay.example/l1", sent[0].kwargs["message"])
		self.assertTrue(frappe.db.exists("Agent Action Log", {
			"action_type": "payment_request", "reference_name": self.res.name}))
		self.assertEqual([r["event"] for r in api._deposit_state(self.res)["requested"]],
		                 ["Payment request"])
		payments.run_payment_requests()
		self.assertEqual(len(self.sent_to(self.res)), 1)

	def test_far_off_cancelled_ota_prepaid_and_small_balances_are_skipped(self):
		setting("msg_payreq_email", 1)
		far = self.booking(10)
		cancelled = self.booking(1)
		frappe.db.set_value("Reservation", cancelled.name, "status", "Cancelled")
		ota = self.booking(1, source="OTA", ota_ref="UT-OTA-1", is_pay_at_hotel=0)
		payments.run_payment_requests()
		for r in (far, cancelled, ota):
			self.assertEqual(self.sent_to(r), [], r.name)
		self.assertEqual(len(self.sent_to(self.res)), 1)
		setting("payreq_min_amount", 10 ** 9)
		other = self.booking(1)
		payments.run_payment_requests()
		self.assertEqual(self.sent_to(other), [])

	def test_no_deposit_only_skips_a_booking_that_paid_one(self):
		setting("msg_payreq_email", 1)
		setting("payreq_bookings", "Bookings with no deposit")
		frappe.db.set_value("Reservation", self.res.name, "advance_paid", 100)
		payments.run_payment_requests()
		self.assertEqual(self.sent_to(self.res), [])

	def test_one_reminder_when_still_unpaid(self):
		setting("msg_payreq_email", 1)
		payments.run_payment_requests()
		setting("payreq_reminder_days", 2)
		payments.run_payment_requests()
		payments.run_payment_requests()
		self.assertEqual(len(self.sent_to(self.res)), 2)
		self.assertEqual(sorted(r["event"] for r in payments.payment_requests_sent(self.res.name)),
		                 ["Payment reminder", "Payment request"])

	def test_a_test_mode_gateway_sends_nothing(self):
		setting("msg_payreq_email", 1)
		frappe.db.set_value("Payment Gateway Settings", {"property": PROP_A}, "test_mode", 1)
		payments.run_payment_requests()
		self.mail.assert_not_called()

	def source(self, name, **fields):
		doc = frappe.get_doc({"doctype": "Booking Source", "source_name": name, "source_type": "Direct",
		                      **fields}).insert(ignore_permissions=True)
		self.addCleanup(frappe.delete_doc, "Booking Source", doc.name, force=True, ignore_permissions=True)
		return doc

	def test_the_share_asked_for_is_the_propertys_or_the_sources_own(self):
		self.source("UT Half", payment_request="Ask for a share", payment_request_pct=50)
		self.source("UT Never", payment_request="Do not ask")
		self.source("UT Plain")
		setting("payreq_pct", 20)
		total = float(self.res.amount_after_tax)
		for name, share in (("UT Half", .5), ("UT Never", 0), ("UT Plain", .2)):
			res = self.booking(2, source="Manual", direct_source=name)
			self.assertAlmostEqual(payments.owed_before_arrival(res), total * share, 2, name)
		setting("payreq_pct", 100)
		self.assertAlmostEqual(payments.owed_before_arrival(self.res), total, 2)

	def test_a_share_already_paid_is_not_asked_for_again(self):
		setting("payreq_pct", 20)
		setting("msg_payreq_email", 1)
		api.record_advance(self.res.name, float(self.res.amount_after_tax) * .3, mode="UPI", reference="UT1")
		self.assertEqual(payments.owed_before_arrival(frappe.get_doc("Reservation", self.res.name)), 0)
		payments.run_payment_requests()
		self.assertEqual(self.sent_to(self.res), [])

	def test_a_paid_link_is_never_sent_again(self):
		res = self.booking(2)
		folio = open_folio(res)
		due = payments.owed_before_arrival(res)
		frappe.db.set_value("Folio", folio, {"payment_link_id": "plink_ut", "payment_link_amount": due,
		                                     "payment_link_url": "https://pay.example/old"})
		self.assertEqual(payments.balance_link(res)["payment_link"], "https://pay.example/old")
		with patch("frappe.db.exists", return_value=True):
			self.assertEqual(payments.balance_link(res)["payment_link"], "https://pay.example/l1")

	def test_a_source_that_asks_for_a_share_needs_one(self):
		with self.assertRaises(frappe.ValidationError):
			self.source("UT Empty", payment_request="Ask for a share")
