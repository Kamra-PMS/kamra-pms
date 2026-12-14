"""The forecast checker: what Mistral returns is clamped or refused, never shown raw."""

import frappe
from frappe.tests.utils import FrappeTestCase

from kamra.forecast import check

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
