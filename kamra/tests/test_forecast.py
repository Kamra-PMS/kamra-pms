"""The forecast checker: what Mistral returns is clamped or refused, never shown raw."""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days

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


TODAY = "2027-01-01"  # a Friday
ROOMS = 20


def nights(first, last, sold=16):
	"""`sold` of the 20 rooms, at 1,000 each, every night from `first` to `last` days ago."""
	return {str(add_days(TODAY, -n)): {"sold": sold, "rev": sold * 1000} for n in range(last, first + 1)}


def forecast(history, booked=0, ahead=0):
	"""(low, mid, high, room revenue) for the night `ahead` days from today."""
	d = str(add_days(TODAY, ahead))
	[n] = baseline(history, [d], {d: booked}, ROOMS, TODAY)["days"]
	return n["occupancy_low"], n["occupancy_pct"], n["occupancy_high"], n["room_revenue"]


class TestBaselineHistory(FrappeTestCase):
	"""Nights from before the first recorded sale are unknown, not empty."""

	def test_three_weeks_at_80_percent_forecast_80(self):
		# not (80 + 80 + 80 + 6 x 0) / 9 = 26.7
		for ahead in (0, 6, 7, 29, 89):
			with self.subTest(ahead=ahead):
				self.assertEqual(forecast(nights(21, 1), ahead=ahead), (80, 80, 80, 16000))

	def test_ten_weeks_at_80_percent_forecast_80(self):
		# not (8 x 80 + 0) / 9 = 71.1: only the night a year back is missing
		self.assertEqual(forecast(nights(70, 1)), (80, 80, 80, 16000))

	def test_the_range_comes_from_the_nights_there_are(self):
		history = nights(21, 1)
		history["2026-12-11"] = {"sold": 12, "rev": 12000}
		history["2026-12-25"] = {"sold": 20, "rev": 20000}
		# Fridays at 60, 80 and 100
		self.assertEqual(forecast(history)[:3], (60, 80, 100))

	def test_an_empty_night_inside_the_history_still_counts(self):
		history = nights(70, 1)
		del history["2026-12-18"]
		# (7 x 80 + 0) / 8
		self.assertEqual(forecast(history), (0, 70, 80, 14000))

	def test_the_first_night_itself_counts(self):
		# Fridays: 40 on the first night, then 80 and 80
		history = {**nights(20, 1), **nights(21, 21, sold=8)}
		self.assertEqual(forecast(history)[:3], (40, 66.7, 80))

	def test_a_row_without_a_room_sold_does_not_start_the_history(self):
		history = {**nights(21, 1), **nights(60, 60, sold=0)}
		self.assertEqual(forecast(history), (80, 80, 80, 16000))

	def test_a_full_year_is_forecast_as_before(self):
		history = nights(400, 1)
		history["2026-01-02"] = {"sold": 8, "rev": 8000}  # the same Friday last year
		# (8 x 80 + 40) / 9
		self.assertEqual(forecast(history)[:3], (40, 75.6, 80))
		del history["2026-01-02"]  # empty that night: (8 x 80 + 0) / 9
		self.assertEqual(forecast(history)[:3], (0, 71.1, 80))

	def test_booked_rooms_stay_the_floor(self):
		self.assertEqual(forecast(nights(21, 1), booked=18), (90, 90, 90, 18000))
		self.assertEqual(forecast(nights(21, 1), booked=5), (80, 80, 80, 16000))

	def test_nothing_to_compare_forecasts_what_is_booked(self):
		self.assertEqual(forecast({}), (0, 0, 0, 0))
		self.assertEqual(forecast({}, booked=5), (25, 25, 25, 0))
		# open for two nights, a Wednesday and a Thursday: no Friday yet
		self.assertEqual(forecast(nights(2, 1), booked=5), (25, 25, 25, 5000))
