"""The forecast checker: what Mistral returns is clamped or refused, never shown raw."""

import frappe
from frappe.tests.utils import FrappeTestCase

from kamra.forecast import baseline, check

DATES = ["2027-01-01", "2027-01-02"]


class TestForecastCheck(FrappeTestCase):
	def test_clamps_to_booked_floor_and_100(self):
		raw = {
			"days": [
				{
					"date": "2027-01-01",
					"occupancy_pct": 10,
					"occupancy_low": 5,
					"occupancy_high": 20,
					"room_revenue": -50,
				},
				{
					"date": "2027-01-02",
					"occupancy_pct": 130,
					"occupancy_low": 90,
					"occupancy_high": 140,
					"room_revenue": 9000,
				},
			],
			"summary": "ok",
		}
		out = check(raw, DATES, {"2027-01-01": 5, "2027-01-02": 0}, 20)["days"]
		self.assertEqual(out[0]["on_books_pct"], 25.0)
		self.assertEqual((out[0]["occupancy_low"], out[0]["occupancy_pct"]), (25.0, 25.0))
		self.assertEqual(out[0]["room_revenue"], 0)
		self.assertEqual((out[1]["occupancy_pct"], out[1]["occupancy_high"]), (100.0, 100.0))
		self.assertLessEqual(out[1]["occupancy_low"], out[1]["occupancy_pct"])

	def test_refuses_missing_dates(self):
		with self.assertRaises(frappe.ValidationError):
			check({"days": [{"date": "2027-01-01", "occupancy_pct": 50}]}, DATES, {}, 10)

	def test_baseline_floor_and_range(self):
		today = "2027-01-01"
		horizon = ["2027-01-01", "2027-01-02", "2027-01-03"]
		# A busy history (more sold than rooms on one night) and a quiet one.
		history = {"2026-12-25": {"sold": 30, "rev": 30000}, "2026-12-26": {"sold": 2, "rev": 2000}}
		booked = {"2027-01-01": 3, "2027-01-02": 15, "2027-01-03": 0}
		out = baseline(history, horizon, booked, 20, today)["days"]
		self.assertEqual([n["date"] for n in out], horizon)
		for n in out:
			self.assertGreaterEqual(n["occupancy_low"], n["on_books_pct"])
			self.assertLessEqual(n["occupancy_low"], n["occupancy_pct"])
			self.assertLessEqual(n["occupancy_pct"], n["occupancy_high"])
			self.assertGreaterEqual(n["occupancy_low"], 0)
			self.assertLessEqual(n["occupancy_high"], 100)
			self.assertGreaterEqual(n["room_revenue"], 0)
