"""The chase order's score (#557), without a site: every expected figure is
worked out by hand next to it."""

from __future__ import annotations

import random
import unittest

from kamra.chase_order import Account, Bill, limit_used, rank_accounts, usual_days_late


def account(name, *bills, limit=None, exposure=None, paid=(), currency="USD"):
	owed = sum(b.amount for b in bills) if exposure is None else exposure
	return Account(name, name, currency, list(bills), limit, owed, list(paid))


def four_companies():
	return [
		account("Alder", Bill(10000, -20), limit=50000),  # not due for 20 days
		account("Birch", Bill(4000, 100), limit=4000),  # limit used up
		account("Cedar", Bill(5000, 10), limit=20000),
		account("Dune", Bill(6000, 120, disputed=True), limit=20000),
	]


def ranked(*accounts, digits=2):
	return {r["account"]: r for r in rank_accounts(list(accounts), digits)["ranked"]}


def order(*accounts):
	return [r["account"] for r in rank_accounts(list(accounts))["ranked"]]


class ChaseOrderScore(unittest.TestCase):
	def test_the_four_companies(self):
		out = rank_accounts(four_companies())
		self.assertEqual(
			[(r["rank"], r["account"], r["score"]) for r in out["ranked"]],
			[(1, "Birch", 9600), (2, "Cedar", 6125)],
		)
		birch, cedar = out["ranked"]
		# days late 4,000 x 90% (100 days, counted to 90); limit 4,000 x 50% x 4,000/4,000
		self.assertEqual(
			birch["parts"], {"overdue": 4000, "days_late": 3600, "credit_limit": 2000, "payment_history": 0}
		)
		# days late 5,000 x 10%; limit 5,000 x 50% x 5,000/20,000
		self.assertEqual(
			cedar["parts"], {"overdue": 5000, "days_late": 500, "credit_limit": 625, "payment_history": 0}
		)
		self.assertEqual((birch["enough_history"], birch["usual_days_late"]), (False, None))
		self.assertEqual(
			out["disputed"],
			[
				{
					"account": "Dune",
					"company": "Dune",
					"disputed": 6000,
					"disputed_overdue": 6000,
					"disputed_bills": 1,
					"days_late": 120,
				}
			],
		)

	def test_input_order_does_not_matter(self):
		want = rank_accounts(four_companies())
		for seed in range(10):
			shuffled = four_companies()
			random.Random(seed).shuffle(shuffled)
			self.assertEqual(rank_accounts(shuffled), want)

	def test_ties_go_to_the_larger_overdue_then_the_later_bill_then_the_name(self):
		# 1,000 x (1 + 50%) = 1,500 and 1,200 x (1 + 25%) = 1,500
		self.assertEqual(order(account("A", Bill(1000, 50)), account("B", Bill(1200, 25))), ["B", "A"])
		# days count to 90 in the score, so 95 and 200 days score the same
		self.assertEqual(order(account("A", Bill(1000, 95)), account("B", Bill(1000, 200))), ["B", "A"])
		self.assertEqual(order(account("B", Bill(1000, 5)), account("A", Bill(1000, 5))), ["A", "B"])

	def test_no_limit_is_not_a_limit_of_zero(self):
		rows = ranked(account("None set", Bill(1000, 10)), account("Zero", Bill(1000, 10), limit=0))
		# 1,000 + 100, and on a limit of 0 also 1,000 x 50% x 100%
		self.assertEqual((rows["None set"]["score"], rows["Zero"]["score"]), (1100, 1600))
		self.assertIsNone(rows["None set"]["limit_used_percent"])
		self.assertEqual(rows["Zero"]["limit_used_percent"], 100)
		self.assertEqual(limit_used(0, 0), 0)

	def test_over_the_limit_counts_as_all_of_it_and_shows_how_far(self):
		row = ranked(account("A", Bill(1000, 10), limit=2000, exposure=3000))["A"]
		self.assertEqual((row["parts"]["credit_limit"], row["limit_used_percent"]), (500, 150))

	def test_an_account_in_credit_uses_none_of_its_limit(self):
		self.assertEqual(limit_used(2000, -300), 0)

	def test_many_small_bills_each_count_their_own_days(self):
		# 40 bills of 50, half 10 days late and half 60:
		# 2,000 + 1,000 x 10% + 1,000 x 60% = 2,700
		small = [Bill(50, 10 if i % 2 else 60) for i in range(40)]
		row = ranked(account("Small", *small))["Small"]
		self.assertEqual((row["overdue"], row["parts"]["days_late"], row["score"]), (2000, 700, 2700))
		self.assertEqual((row["overdue_bills"], row["days_late"]), (40, 60))
		# one bill of 2,000 at 20 days is 2,400: below them
		self.assertEqual(order(account("Big", Bill(2000, 20)), account("Small", *small)), ["Small", "Big"])

	def test_a_bill_is_late_from_the_day_after_it_is_due(self):
		self.assertEqual(ranked(account("A", Bill(100, 0))), {})
		self.assertEqual(ranked(account("A", Bill(100, 1)))["A"]["score"], 101)

	def test_disputed_and_undisputed_bills_of_one_company_are_kept_apart(self):
		out = rank_accounts([account("A", Bill(1000, 10), Bill(700, 40, True), Bill(300, -5, True))])
		self.assertEqual((out["ranked"][0]["overdue"], out["ranked"][0]["score"]), (1000, 1100))
		self.assertEqual(
			(out["disputed"][0]["disputed"], out["disputed"][0]["disputed_overdue"]), (1000, 700)
		)

	def test_history_needs_five_paid_bills(self):
		four = ranked(account("A", Bill(1000, 10), paid=[30, 30, 30, 30]))["A"]
		self.assertEqual((four["score"], four["enough_history"], four["paid_bills"]), (1100, False, 4))
		five = ranked(account("A", Bill(1000, 10), paid=[30, 30, 30, 30, 30]))["A"]
		# 1,000 + 100 + 1,000 x 30%
		self.assertEqual((five["score"], five["enough_history"], five["paid_bills"]), (1400, True, 5))

	def test_enough_history_of_paying_on_time_adds_nothing_but_is_said(self):
		row = ranked(account("A", Bill(1000, 10), paid=[-9, 0, -1, 0, -3]))["A"]
		self.assertEqual((row["score"], row["enough_history"], row["usual_days_late"]), (1100, True, 0))

	def test_usual_days_late(self):
		self.assertEqual(usual_days_late([0, 0, 0, 0, 300]), 0)  # one bad bill
		self.assertEqual(usual_days_late([-40, 10, -40, 20, 30, 40]), 15)  # 0 0 10 20 30 40
		# the latest 12 only: over all 37 bills the middle one would be 90
		self.assertEqual(usual_days_late([2] * 12 + [90] * 25), 2)

	def test_history_counts_to_fifty_days(self):
		row = ranked(account("A", Bill(1000, 10), paid=[80] * 5))["A"]
		self.assertEqual((row["parts"]["payment_history"], row["usual_days_late"]), (500, 80))

	def test_another_company_never_changes_how_two_compare(self):
		_, birch, cedar, _ = four_companies()
		self.assertEqual(order(birch, cedar, account("Huge", Bill(900000, 80))), ["Huge", "Birch", "Cedar"])

	def test_the_parts_add_up_in_the_currencys_decimals(self):
		row = ranked(account("KWD", Bill(12.345, 7), limit=100, currency="KWD"), digits=3)["KWD"]
		# 12.345 x 7% = 0.864; 12.345 x 50% x 12.345% = 0.762; 12.345 + 0.864 + 0.762
		self.assertEqual(
			row["parts"], {"overdue": 12.345, "days_late": 0.864, "credit_limit": 0.762, "payment_history": 0}
		)
		self.assertEqual(row["score"], 13.971)

	def test_currencies_are_never_ranked_together(self):
		with self.assertRaises(ValueError):
			rank_accounts(
				[account("A", Bill(5000, 10), currency="USD"), account("B", Bill(5000, 10), currency="IDR")]
			)

	def test_nothing_to_chase(self):
		self.assertEqual(rank_accounts([]), {"ranked": [], "disputed": []})


if __name__ == "__main__":
	unittest.main()
