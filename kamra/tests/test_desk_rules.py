"""Front desk rules: the fee choice on a cancellation or a no-show, the
check-in block while the night audit is overdue, and Today's new bookings /
cancellations / no-shows counts."""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from kamra import api, night_audit, reports
from kamra.folio import policy_fee
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	ensure_user,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)
from kamra.tests.test_billing_approvals_split import set_pin, set_setting

DESK = "ut.deskrules.desk@test.local"
BOSS = "ut.deskrules.boss@test.local"


def fee_lines(reservation: str) -> list:
	return frappe.get_all(
		"Folio Charge",
		filters={"reservation": reservation},
		fields=["description", "charge_type", "amount"])


class CancelOptionsTestCase(AuditTestCase):
	def setUp(self):
		super().setUp()
		# strict: any cancellation inside 30 days costs the whole stay
		make_property(PROP_A, free_cancel_days=30, cancellation_fee="Full Stay")
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)

	def tearDown(self):
		make_property(PROP_A)
		super().tearDown()

	def stay(self):
		# the fee window is measured from the real date
		return make_reservation(PROP_A, self.rt, add_days(nowdate(), 5),
		                        add_days(nowdate(), 8), amount_before_tax=3000,
		                        amount_after_tax=3360)

	def test_policy_is_the_default(self):
		res = self.stay()
		out = api.cancel_reservation(res.name)
		self.assertEqual(out["fee_option"], "policy")
		self.assertAlmostEqual(out["fee"], 3000)

	def test_one_night_charges_the_first_night_only(self):
		res = self.stay()
		night = policy_fee(res, "First Night")
		self.assertTrue(0 < night < 3000)
		self.assertAlmostEqual(api.cancellation_preview(res.name)["one_night_fee"], night)
		out = api.cancel_reservation(res.name, fee_option="one_night")
		self.assertAlmostEqual(out["fee"], night)
		self.assertEqual([c.description for c in fee_lines(res.name)],
		                 ["Cancellation fee (one night)"])

	def test_one_night_applies_outside_the_window_too(self):
		make_property(PROP_A, free_cancel_days=0, cancellation_fee="Full Stay")
		res = self.stay()
		self.assertAlmostEqual(api.cancel_reservation(res.name)["fee"], 0)
		res2 = self.stay()
		out = api.cancel_reservation(res2.name, fee_option="one_night")
		self.assertAlmostEqual(out["fee"], policy_fee(res2, "First Night"))

	def test_none_waives_like_waive_fee(self):
		res = self.stay()
		out = api.cancel_reservation(res.name, fee_option="none")
		self.assertEqual(out["fee"], 0)
		self.assertTrue(out["waived"])
		self.assertEqual(fee_lines(res.name), [])
		# the old flag still means the same
		res2 = self.stay()
		self.assertEqual(api.cancel_reservation(res2.name, waive_fee=1)["fee_option"], "none")

	def test_unknown_option_is_refused(self):
		res = self.stay()
		with self.assertRaises(frappe.ValidationError):
			api.cancel_reservation(res.name, fee_option="half")
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "status"), "Confirmed")


class NoShowOptionsTestCase(AuditTestCase):
	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.checkin")
		make_property(PROP_A, business_date=TODAY, no_show_charge="Full Stay")
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)

	def tearDown(self):
		make_property(PROP_A)
		super().tearDown()

	def arrival(self):
		return make_reservation(PROP_A, self.rt, TODAY, d(3),
		                        amount_before_tax=3000, amount_after_tax=3360)

	def test_policy_by_default(self):
		res = self.arrival()
		out = night_audit.eod_mark_no_show(res.name)
		self.assertAlmostEqual(out["fee_amount"], 3000)

	def test_one_night(self):
		res = self.arrival()
		pre = night_audit.no_show_preview(res.name)
		out = night_audit.eod_mark_no_show(res.name, reason="Agreed on the phone",
		                                   fee_option="one_night")
		self.assertAlmostEqual(out["fee_amount"], pre["one_night_amount"])
		self.assertTrue(0 < out["fee_amount"] < 3000)
		self.assertEqual(fee_lines(res.name)[0].description, "No-show charge (First Night)")

	def test_charge_nothing_needs_a_reason(self):
		res = self.arrival()
		with self.assertRaises(frappe.ValidationError):
			night_audit.eod_mark_no_show(res.name, fee_option="none")
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "status"), "Confirmed")
		out = night_audit.eod_mark_no_show(res.name, reason="Flight cancelled",
		                                   fee_option="none")
		self.assertEqual(out["fee_amount"], 0)
		self.assertIn("Flight cancelled", out["outcome"])
		self.assertEqual(fee_lines(res.name), [])

	def test_keep_first_night_posts_a_room_night_not_a_fee(self):
		res = self.arrival()
		pre = night_audit.no_show_preview(res.name)
		out = night_audit.eod_mark_no_show(res.name, reason="Guest asked",
		                                   nights="keep_first", fee_option="policy")
		self.assertAlmostEqual(out["fee_amount"], pre["one_night_amount"])
		lines = fee_lines(res.name)
		self.assertEqual([(c.description, c.charge_type) for c in lines],
		                 [("No show - first night kept", "Room")])
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "status"), "No Show")


class CheckInAuditBlockTestCase(AuditTestCase):
	def setUp(self):
		super().setUp()
		ensure_user(DESK, ["Front Desk"])
		ensure_user(BOSS, ["Hotel Admin"])
		set_pin(BOSS, "2468")
		self.today = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
		self.bd = str((self.today - timedelta(days=1)).date())
		make_property(PROP_A, business_date=self.bd)
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)
		self.room = make_room(PROP_A, self.rt, "101")
		self._stack.enter_context(patch("kamra.folio.audit_clock",
		                                return_value=self.today))

	def tearDown(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test teardown back to admin
		set_setting(PROP_A, "block_check_in_audit_pending", 1)
		make_property(PROP_A)
		super().tearDown()

	def arrival(self, **kw):
		return make_reservation(PROP_A, self.rt, self.bd, add_days(self.bd, 2),
		                        room=self.room, **kw)

	def status(self, res):
		return frappe.db.get_value("Reservation", res.name, "status")

	def test_desk_is_blocked_after_the_audit_time(self):
		res = self.arrival()
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- acting as the desk
		with self.assertRaisesRegex(frappe.ValidationError, "night audit"):
			api.check_in(res.name)
		self.assertEqual(self.status(res), "Confirmed")

	def test_not_blocked_before_the_audit_time(self):
		res = self.arrival()
		self._stack.enter_context(patch(
			"kamra.folio.audit_clock", return_value=self.today.replace(hour=1)))
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- acting as the desk
		api.check_in(res.name)
		self.assertEqual(self.status(res), "Checked In")

	def test_a_supervisor_pin_lifts_the_block_and_is_logged(self):
		res = self.arrival()
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- acting as the desk
		with self.assertRaises(frappe.ValidationError):
			api.check_in(res.name, supervisor=BOSS, supervisor_pin="0000")
		api.check_in(res.name, supervisor=BOSS, supervisor_pin="2468")
		self.assertEqual(self.status(res), "Checked In")
		self.assertTrue(frappe.db.exists("Agent Action Log", {
			"action_type": "check_in_audit_override", "reference_name": res.name}))

	def test_the_setting_turns_it_off(self):
		set_setting(PROP_A, "block_check_in_audit_pending", 0)
		res = self.arrival()
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- acting as the desk
		api.check_in(res.name)
		self.assertEqual(self.status(res), "Checked In")

	def test_walk_ins_are_never_blocked(self):
		res = self.arrival(source="Walk-in")
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- acting as the desk
		api.check_in(res.name)
		self.assertEqual(self.status(res), "Checked In")


class TodayCountsTestCase(AuditTestCase):
	def setUp(self):
		super().setUp()
		make_property(PROP_A)
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)

	def test_new_bookings_and_cancellations_today(self):
		day = nowdate()
		before = reports.movement_counts(PROP_A, day, day)
		res = make_reservation(PROP_A, self.rt, add_days(day, 40), add_days(day, 41))
		make_reservation(PROP_A, self.rt, add_days(day, 50), add_days(day, 51))
		api.cancel_reservation(res.name)
		after = reports.movement_counts(PROP_A, day, day)
		self.assertEqual(after["new_bookings"] - before["new_bookings"], 2)
		self.assertEqual(after["cancellations"] - before["cancellations"], 1)
