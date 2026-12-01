"""Pure-Python unit tests for Item 3 (Daily Receipts) and Item 8 (Daily Cashbook & Closing)."""

from __future__ import annotations

import unittest

from kamra.daily_cashbook import aggregate_cashbook_days, aggregate_daily_receipts


class TestDailyReceiptsAndCashbook(unittest.TestCase):
	def test_partial_payment_deposit_refund_ota_and_dedup(self):
		# Bill 1,000; guest paid 300 cash -> receipts=300, bill_balance=700 (not in receipts)
		# Plus 500 security deposit (separate), 100 refund (separate), 2,000 OTA Prepaid (excluded)
		# Plus duplicate Folio Payment row for the same 300 cash -> must NOT double count!
		cashier_rows = [
			{
				"name": "CT-1",
				"kind": "Payment",
				"payment_kind": "Payment",
				"mode": "Cash",
				"amount": 300.0,
				"business_date": "2026-12-01",
				"folio": "FOL-1",
				"posted_by": "desk@hotel.test",
			},
			{
				"name": "CT-2",
				"kind": "Payment",
				"payment_kind": "Security Deposit",
				"mode": "Cash",
				"amount": 500.0,
				"business_date": "2026-12-01",
				"folio": "FOL-1",
			},
			{
				"name": "CT-3",
				"kind": "Refund",
				"payment_kind": "Refund",
				"mode": "Bank Transfer",
				"amount": -100.0,
				"business_date": "2026-12-01",
				"folio": "FOL-2",
			},
			{
				"name": "CT-4",
				"kind": "Payment",
				"payment_kind": "Payment",
				"mode": "OTA Prepaid",
				"amount": 2000.0,
				"business_date": "2026-12-01",
				"folio": "FOL-3",
			},
			{
				"name": "CT-VOID",
				"kind": "Payment",
				"payment_kind": "Payment",
				"mode": "Cash",
				"amount": 999.0,
				"business_date": "2026-12-01",
				"folio": "FOL-1",
				"voided": True,
			},
		]
		folio_payment_rows = [
			# Same payment as CT-1: must be deduplicated!
			{
				"name": "FP-1",
				"folio": "FOL-1",
				"mode": "Cash",
				"kind": "Payment",
				"amount": 300.0,
				"posting_date": "2026-12-01",
			},
			# Legacy payment with no Cashier Transaction: included once
			{
				"name": "FP-LEGACY",
				"folio": "FOL-4",
				"mode": "Card",
				"kind": "Payment",
				"amount": 450.0,
				"posting_date": "2026-12-01",
			},
		]
		folio_info = {
			"FOL-1": {"guest_name": "Somchai", "reservation": "RES-1", "grand_total": 1000.0, "balance": 700.0},
			"FOL-2": {"guest_name": "Suda", "reservation": "RES-2", "grand_total": 500.0, "balance": 0.0},
			"FOL-3": {"guest_name": "Agoda Guest", "reservation": "RES-3", "grand_total": 2000.0, "balance": 0.0},
			"FOL-4": {"guest_name": "Narin", "reservation": "RES-4", "grand_total": 450.0, "balance": 0.0},
		}

		res = aggregate_daily_receipts(cashier_rows, folio_payment_rows, folio_info)
		s = res["summary"]
		# 300 (Cash) + 450 (Card legacy) = 750; NOT 1050 (no dedup bug), NOT +700 unpaid, NOT +500 deposit, NOT +2000 OTA
		self.assertEqual(s["receipts_total"], 750.0)
		self.assertEqual(s["security_deposits_total"], 500.0)
		self.assertEqual(s["refunds_total"], 100.0)
		self.assertEqual(s["net_operating_receipts"], 650.0)
		self.assertEqual(s["excluded_noncash_total"], 2000.0)

		# Partial payment bill context preserved without inflating receipts
		fol1_item = next(i for i in res["items"] if i["folio"] == "FOL-1")
		self.assertEqual(fol1_item["amount"], 300.0)
		self.assertEqual(fol1_item["bill_total"], 1000.0)
		self.assertEqual(fol1_item["bill_balance"], 700.0)
		self.assertEqual(fol1_item["payer_name"], "Somchai")

	def test_cashbook_multiday_open_shift_no_data_and_no_opening_double_count(self):
		cashier_rows = [
			{"name": "CT-D1", "kind": "Payment", "mode": "Cash", "amount": 850.0, "business_date": "2026-12-01", "folio": "F1"},
			{"name": "CT-D1-CARD", "kind": "Payment", "mode": "Card", "amount": 1200.0, "business_date": "2026-12-01", "folio": "F2"},
			{"name": "CT-D1-PO", "kind": "Paid Out", "mode": "Cash", "amount": -50.0, "business_date": "2026-12-01", "session": "S1"},
			{"name": "CT-D2", "kind": "Payment", "mode": "Cash", "amount": 400.0, "business_date": "2026-12-02", "folio": "F3"},
		]
		sessions = [
			# Day 1 closed session: opening 1000, cash 850, paid_out 50 -> expected 1800, counted 1790, variance -10
			{
				"name": "S1",
				"cashier_id": "DESK-1",
				"status": "Closed",
				"business_date": "2026-12-01",
				"opened_at": "2026-12-01 08:00:00",
				"opening_float": 1000.0,
				"system_cash": 850.0,
				"system_card": 1200.0,
				"paid_outs": 50.0,
				"drops": 0.0,
				"petty_cash": 0.0,
				"expected_cash": 1800.0,
				"counted_cash": 1790.0,
			},
			# Day 2 open session: MUST NOT show expected_cash as counted_cash!
			{
				"name": "S2",
				"cashier_id": "DESK-1",
				"status": "Open",
				"business_date": "2026-12-02",
				"opened_at": "2026-12-02 08:00:00",
				"opening_float": 1790.0,
				"system_cash": 400.0,
				"paid_outs": 0.0,
				"drops": 0.0,
				"petty_cash": 0.0,
				"expected_cash": 2190.0,
				"counted_cash": None,
			},
		]

		# 3-day range: Day 1 closed, Day 2 open, Day 3 no session data at all
		res = aggregate_cashbook_days("2026-12-01", "2026-12-03", cashier_rows, [], {}, sessions)
		self.assertEqual(len(res["days"]), 3)

		d1, d2, d3 = res["days"]
		# Day 1: cash drawer only uses Cash (1800 expected, NOT 1800+1200 card!)
		self.assertTrue(d1["cash_drawer"]["has_data"])
		self.assertEqual(d1["cash_drawer"]["opening_cash"], 1000.0)
		self.assertEqual(d1["cash_drawer"]["expected_cash"], 1800.0)
		self.assertEqual(d1["cash_drawer"]["counted_cash"], 1790.0)
		self.assertEqual(d1["cash_drawer"]["variance"], -10.0)

		# Day 2: open shift -> counted_cash and variance MUST be None (not expected_cash!)
		self.assertTrue(d2["cash_drawer"]["has_data"])
		self.assertEqual(d2["cash_drawer"]["expected_cash"], 2190.0)
		self.assertIsNone(d2["cash_drawer"]["counted_cash"])
		self.assertIsNone(d2["cash_drawer"]["variance"])
		self.assertFalse(d2["cash_drawer"]["all_closed"])

		# Day 3: no shift data -> has_data=False and None (NOT 0!)
		self.assertFalse(d3["cash_drawer"]["has_data"])
		self.assertIsNone(d3["cash_drawer"]["opening_cash"])
		self.assertIsNone(d3["cash_drawer"]["expected_cash"])
		self.assertIsNone(d3["cash_drawer"]["counted_cash"])

		# Period opening cash is Day 1's opening float (1000), NEVER 1000 + 1790!
		pt = res["period_totals"]
		self.assertEqual(pt["cash_drawer"]["opening_cash"], 1000.0)
		self.assertEqual(pt["cash_drawer"]["closing_expected_cash"], 2190.0)
		self.assertIsNone(pt["cash_drawer"]["closing_counted_cash"])
		self.assertEqual(pt["receipts_total"], 2450.0)
		self.assertEqual(pt["outflows_total"], 50.0)


if __name__ == "__main__":
	unittest.main()
