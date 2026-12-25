"""Revenue advisors (#557): the math, and the scores on real records."""

from __future__ import annotations

import frappe

from kamra import revenue_advice as ra
from kamra.tests.audit_fixtures import (
	TODAY,
	AuditTestCase,
	d,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

PROP = "UT Advice"


class MathTestCase(AuditTestCase):
	properties = ()

	def test_odds_stay_between_0_and_1_and_move_with_the_effects(self):
		self.assertAlmostEqual(ra.odds(0.15, []), 0.15, places=3)
		self.assertGreater(ra.odds(0.15, [1.6, 1.5]), 0.15)
		self.assertLess(ra.odds(0.15, [0.5, 0.5]), 0.15)
		self.assertLess(ra.odds(0.9, [10, 10, 10]), 1)

	def test_safe_overbooking_keeps_a_margin(self):
		self.assertEqual(ra.safe_overbooking([]), 0)
		self.assertEqual(ra.safe_overbooking([0.1] * 5), 0)  # too few stays to bet on
		safe = ra.safe_overbooking([0.2] * 100)  # about 20 expected lost
		self.assertTrue(10 <= safe < 20, safe)

	def test_expected_pickup_never_below_picked(self):
		self.assertEqual(ra.expected_pickup(20, 5, 0.8, 30), 16)
		self.assertEqual(ra.expected_pickup(20, 18, 0.8, 30), 18)
		self.assertEqual(ra.expected_pickup(20, 5, 0.8, 1), 5)

	def test_chase_points_add_up_to_100_at_worst(self):
		worst = ra.chase_points(1000, 1000, 200, 2.0, None)
		self.assertEqual(sum(worst.values()), 100)
		self.assertEqual(sum(ra.chase_points(0, 1000, 0, None, 0).values()), 0)


class AdviceTestCase(AuditTestCase):
	properties = (PROP,)

	def setUp(self):
		super().setUp()
		make_property(PROP, business_date=TODAY, overbooking_pct=10)
		self.rt = make_room_type(PROP, "STD", base_price=1000)
		for n in range(10):
			make_room(PROP, self.rt, f"1{n:02d}")

	def test_scores_explain_themselves_and_say_they_are_not_calibrated(self):
		make_reservation(PROP, self.rt, d(3), d(4), source="OTA")
		out = ra.cancellation_scores(PROP)
		self.assertFalse(out["calibration"]["calibrated"])
		self.assertIn("needs", out["calibration"]["note"])
		stay = out["stays"][0]
		self.assertEqual({f["factor"] for f in stay["factors"]},
		                 {"lead_time", "channel", "deposit", "guest", "stay_length"})
		self.assertTrue(0 < stay["risk"] < 1 and stay["reason"])

	def test_calibrates_from_the_property_own_history(self):
		for i in range(ra.MIN_STAYS):
			stay = make_reservation(PROP, self.rt, d(-100 + i), d(-99 + i))
			frappe.db.set_value("Reservation", stay.name, "status",
			                    "Cancelled" if i % 2 else "Checked Out")
		cal = ra.calibration(PROP)
		self.assertTrue(cal["calibrated"])
		self.assertAlmostEqual(cal["cancel_rate"], 0.5, places=2)

	def test_overbooking_advice_never_passes_the_limit(self):
		for _ in range(10):
			make_reservation(PROP, self.rt, d(1), d(2))
		night = ra.overbooking_plan(PROP, 3)["nights"][1]
		self.assertEqual(night["on_books"], 10)
		self.assertLessEqual(night["advice"], night["limit"])
		self.assertEqual(night["limit"], 1)
