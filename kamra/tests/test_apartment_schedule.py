"""Synthetic date/money boundary tests; no Frappe, database or network."""

from __future__ import annotations

import unittest
from datetime import date, datetime
from decimal import Decimal, localcontext

from kamra.apartment_schedule import MAX_MONTHLY_RENT, plan_schedule, term_end


class ApartmentScheduleTestCase(unittest.TestCase):
	def test_flexible_month_terms_have_no_one_year_cap(self):
		for months, expected in ((1, "2026-02-10"), (6, "2026-07-10"),
		                         (12, "2027-01-10"), (18, "2027-07-10"),
		                         (24, "2028-01-10"), (25, "2028-02-10")):
			with self.subTest(months=months):
				self.assertEqual(term_end("2026-01-10", months), expected)

	def test_end_of_month_is_anchored_to_original_start(self):
		out = plan_schedule("2025-01-31", "2025-05-31", 1, "1000")
		self.assertEqual([r["period_end"] for r in out["rows"]],
		                 ["2025-02-28", "2025-03-31", "2025-04-30", "2025-05-31"])
		self.assertEqual(out["total"], "4000.00")
		self.assertEqual(term_end("2025-01-31", 1), "2025-02-28")
		self.assertEqual(term_end("2025-01-31", 2), "2025-03-31")

	def test_leap_day_anniversaries_recover_in_next_leap_year(self):
		self.assertEqual(term_end("2024-02-29", 12), "2025-02-28")
		self.assertEqual(term_end("2024-02-29", 48), "2028-02-29")
		out = plan_schedule("2024-02-29", "2028-02-29", 12, Decimal("2900.00"))
		self.assertEqual([r["period_end"] for r in out["rows"]],
		                 ["2025-02-28", "2026-02-28", "2027-02-28", "2028-02-29"])
		self.assertEqual(out["total"], "139200.00")

	def test_contract_length_and_billing_cadence_are_independent(self):
		for cadence, count, amount in ((1, 24, "1000.00"), (6, 4, "6000.00"),
		                               (12, 2, "12000.00")):
			with self.subTest(cadence=cadence):
				out = plan_schedule("2026-01-31", term_end("2026-01-31", 24), cadence, "1000")
				self.assertEqual(len(out["rows"]), count)
				self.assertEqual({r["amount"] for r in out["rows"]}, {amount})
				self.assertEqual(out["total"], "24000.00")

	def test_fifty_year_schedule_is_supported(self):
		out = plan_schedule("2000-02-29", "2050-02-28", 1, "10.00")
		self.assertEqual(len(out["rows"]), 600)
		self.assertEqual(out["rows"][-1]["period_end"], "2050-02-28")
		self.assertIn("2024-02-29", [r["period_start"] for r in out["rows"]])
		self.assertEqual(out["total"], "6000.00")

	def test_custom_end_prorates_actual_anniversary_month_days(self):
		out = plan_schedule("2026-02-10", "2026-04-25", 1, "3100")
		self.assertEqual([r["amount"] for r in out["rows"]], ["3100.00", "3100.00", "1550.00"])
		self.assertEqual(out["total"], "7750.00")
		self.assertEqual(out["proration_basis"], "anniversary_month_actual_days")

	def test_clamped_month_partial_period_uses_next_original_anniversary(self):
		out = plan_schedule("2025-01-31", "2025-03-15", 1, "3100")
		self.assertEqual([r["amount"] for r in out["rows"]], ["3100.00", "1500.00"])
		self.assertEqual(out["total"], "4600.00")

	def test_partial_half_year_contains_full_month_plus_partial_month(self):
		out = plan_schedule("2026-01-31", "2026-09-15", 6, "1000")
		self.assertEqual([r["amount"] for r in out["rows"]], ["6000.00", "1500.00"])
		self.assertEqual(out["total"], "7500.00")

	def test_partial_year_following_leap_day_uses_anniversary_days(self):
		out = plan_schedule("2024-02-29", "2025-03-15", 12, "2900")
		self.assertEqual([r["amount"] for r in out["rows"]], ["34800.00", "1500.00"])

	def test_half_cent_is_rounded_half_up_per_bill(self):
		out = plan_schedule("2026-04-01", "2026-04-16", 1, "1.01")
		self.assertEqual(out["rows"][0]["amount"], "0.51")
		self.assertEqual(out["total"], "0.51")

	def test_no_rent_returns_dates_without_monetary_estimates(self):
		out = plan_schedule(date(2026, 1, 31), date(2026, 3, 15), "1")
		self.assertIsNone(out["monthly_rent"])
		self.assertIsNone(out["total"])
		self.assertTrue(all(r["amount"] is None for r in out["rows"]))

	def test_zero_rent_and_negative_zero_are_valid(self):
		for rent in (0, "0.00", Decimal("-0.00")):
			with self.subTest(rent=rent):
				out = plan_schedule("2026-01-01", "2026-02-01", 1, rent)
				self.assertEqual(out["total"], "0.00")
				self.assertEqual(out["monthly_rent"], "0.00")

	def test_rows_are_contiguous_exclusive_and_due_at_period_start(self):
		out = plan_schedule("2024-01-31", "2026-08-17", 6, "99.99")
		previous_end = out["start_date"]
		for row in out["rows"]:
			self.assertEqual(row["period_start"], previous_end)
			self.assertEqual(row["due_date"], row["period_start"])
			self.assertLess(row["period_start"], row["period_end"])
			previous_end = row["period_end"]
		self.assertEqual(previous_end, out["end_date"])
		self.assertEqual(sum(Decimal(r["amount"]) for r in out["rows"]), Decimal(out["total"]))

	def test_input_rent_types_have_same_decimal_output(self):
		for rent in ("12.30", 12.3, Decimal("12.300")):
			with self.subTest(rent=rent):
				self.assertEqual(plan_schedule("2026-01-01", "2026-02-01", 1, rent)["total"], "12.30")

	def test_decimal_context_does_not_change_estimates(self):
		with localcontext() as context:
			context.prec = 6
			out = plan_schedule("2026-01-01", "2076-01-01", 12, MAX_MONTHLY_RENT)
			self.assertEqual(context.prec, 6)
		self.assertEqual(out["total"], "599999999999994.00")

	def test_invalid_dates_and_datetime_are_rejected(self):
		for value in ("2026-02-29", "2026-2-01", "20260101", "2026-01-01T00:00:00", "", None,
		              datetime(2026, 1, 1), 20260101):
			with self.subTest(value=value), self.assertRaises(ValueError):
				term_end(value, 1)
		for start, end in (("2026-01-01", "2026-01-01"), ("2026-02-01", "2026-01-31")):
			with self.subTest(start=start, end=end), self.assertRaises(ValueError):
				plan_schedule(start, end)

	def test_invalid_terms_and_cadences_are_rejected_without_truncation(self):
		for months in (0, -1, True, 1.0, "1.5", "0", " 1", "", None):
			with self.subTest(months=months), self.assertRaises(ValueError):
				term_end("2026-01-01", months)
		for cadence in (0, 2, 3, 18, -6, True, 6.0, "6.0", "", None):
			with self.subTest(cadence=cadence), self.assertRaises(ValueError):
				plan_schedule("2026-01-01", "2028-01-01", cadence)

	def test_invalid_money_is_rejected_instead_of_rounded_or_clipped(self):
		for rent in (-1, "-0.01", "1.234", "NaN", "sNaN", "Infinity", float("inf"),
		             float("nan"), True, "", "abc", [], "1000000000000.00"):
			with self.subTest(rent=rent), self.assertRaises(ValueError):
				plan_schedule("2026-01-01", "2026-02-01", 1, rent)

	def test_calendar_range_bound_is_explicit(self):
		with self.assertRaisesRegex(ValueError, "calendar range"):
			term_end("9999-12-01", 1)
		with self.assertRaisesRegex(ValueError, "calendar range"):
			plan_schedule("9999-12-01", "9999-12-31", 1, "10")
		# Date-only planning can still describe this valid exclusive range.
		out = plan_schedule("9999-12-01", "9999-12-31")
		self.assertEqual(out["rows"][0]["period_end"], "9999-12-31")


if __name__ == "__main__":
	unittest.main()
