"""Unit tests for decoupled apartment move-out, inspection, and deposit settlement."""

from __future__ import annotations

import unittest

from kamra.apartment_moveout import (
	compute_refund_due_date,
	compute_settlement,
	recommended_notice_days,
)


class TestApartmentMoveOut(unittest.TestCase):
	def test_notice_days_long_vs_short_lease(self):
		self.assertEqual(recommended_notice_days("2026-01-01", "2026-07-01"), 30)
		self.assertEqual(recommended_notice_days("2026-01-01", "2026-02-01"), 7)

	def test_positive_net_immediate_and_scheduled_refunds(self):
		for days, expected_due in [(0, "2026-11-30"), (1, "2026-12-01"), (7, "2026-12-07"), (30, "2026-12-30")]:
			res = compute_settlement("10000.00", "2500.00", refund_due_days=days, base_date="2026-11-30")
			self.assertEqual(res["outcome"], "refund")
			self.assertEqual(res["settlement_status"], "PendingRefund")
			self.assertEqual(res["net_amount"], "7500.00")
			self.assertEqual(res["refund_amount"], "7500.00")
			self.assertEqual(res["shortfall_amount"], "0.00")
			self.assertEqual(res["refund_due_days"], days)
			self.assertEqual(res["refund_due_date"], expected_due)
			self.assertTrue(res["creates_transaction"])

	def test_invalid_refund_due_days_rejected(self):
		with self.assertRaises(ValueError):
			compute_refund_due_date("2026-11-30", 14)

	def test_zero_net_settles_without_transaction(self):
		res = compute_settlement("5000.00", "5000.00", base_date="2026-11-30")
		self.assertEqual(res["outcome"], "zero")
		self.assertEqual(res["settlement_status"], "Settled")
		self.assertEqual(res["net_amount"], "0.00")
		self.assertEqual(res["refund_amount"], "0.00")
		self.assertEqual(res["shortfall_amount"], "0.00")
		self.assertFalse(res["creates_transaction"])

	def test_negative_net_collects_shortfall_only(self):
		res = compute_settlement("5000.00", "6800.50", base_date="2026-11-30")
		self.assertEqual(res["outcome"], "collect")
		self.assertEqual(res["settlement_status"], "PendingPayment")
		self.assertEqual(res["net_amount"], "-1800.50")
		self.assertEqual(res["refund_amount"], "0.00")
		self.assertEqual(res["shortfall_amount"], "1800.50")
		self.assertTrue(res["creates_transaction"])

	def test_pending_review_holds_settlement_until_confirmed(self):
		res = compute_settlement("5000.00", "1200.00", pending_review=True, base_date="2026-11-30")
		self.assertEqual(res["outcome"], "pending_review")
		self.assertEqual(res["settlement_status"], "PendingReview")
		self.assertFalse(res["creates_transaction"])


if __name__ == "__main__":
	unittest.main()
