"""Revenue advisors (#557): the math, and the scores on real records."""

from __future__ import annotations

import frappe

from kamra import ledger, receivables
from kamra import revenue_advice as ra
from kamra.engines.builtin import chase_recommend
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


class ChaseTestCase(AuditTestCase):
	"""The chase order on real bills, payments, reversals and disputes. The
	points in the comments are worked out by hand: amount + age + credit used
	+ payment habit."""

	properties = (PROP,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP, business_date=TODAY)

	def company(self, name, limit=0):
		corp = frappe.get_doc({"doctype": "Corporate Account", "company_name": f"UT Chase {name}",
		                       "credit_allowed": 1}).insert(ignore_permissions=True).name
		account = ledger._ar_account(PROP, corp)
		frappe.db.set_value("City Ledger Account", account, "credit_limit", limit)
		return account

	def bill(self, account, amount, days_late):
		folio = receivables.create_ar_invoice(account, [{
			"charge_type": "Misc", "description": "UT chase", "amount": amount, "gst_rate": 0}])["folio"]
		frappe.db.set_value("City Ledger Entry", {"account": account, "folio": folio, "kind": "Invoice"},
		                    {"invoice_date": d(-days_late), "due_date": d(-days_late)})
		return folio

	def pay(self, account, folio, amount, days_ago=0, unapplied=0):
		self.business_date(d(-days_ago))
		payment = ledger.city_ledger_settle(account, amount + unapplied, "Cheque",
		                                    allocations=[{"folio": folio, "amount": amount}])["payment"]
		self.business_date(TODAY)
		return payment

	def business_date(self, day):
		frappe.db.set_value("Property", PROP, "business_date", day)
		frappe.clear_document_cache("Property", PROP)

	def bounce(self, payment):
		ledger.reverse_city_ledger_payment(payment, "returned unpaid", reason_code="REV-BOUNCE")

	def rows(self):
		return {r["account"]: r for r in ra.receivables_chase(PROP)["accounts"]}

	def scores(self):
		return [(r["account"], r["score"]) for r in ra.receivables_chase(PROP)["accounts"]]

	def three_companies(self):
		birch, cedar, dune = (self.company("Birch", 4000), self.company("Cedar", 20000),
		                      self.company("Dune", 24000))
		self.bill(birch, 4000, 100)
		self.bill(cedar, 5000, 10)
		return birch, cedar, dune, self.bill(dune, 6000, 120)

	def test_undisputed_companies_score_on_everything_overdue(self):
		birch, cedar, dune, _folio = self.three_companies()
		# Dune 40 + 30 + 3.8 + 15, Birch 26.7 + 30 + 15 + 15, Cedar 33.3 + 3.8 + 3.8 + 15
		self.assertEqual(self.scores(), [(dune, 89), (birch, 87), (cedar, 56)])
		row = self.rows()[dune]
		self.assertEqual((row["overdue"], row["average_days_overdue"]), (6000, 120))
		self.assertNotIn("dispute", row["reason"])

	def test_a_company_whose_bills_are_all_disputed_is_not_chased(self):
		birch, cedar, dune, folio = self.three_companies()
		ledger.set_city_ledger_dispute(dune, folio, 1, "rate not as contracted")
		# the largest amount to chase is now Cedar's 5,000:
		# Birch 32 + 30 + 15 + 15, Cedar 40 + 3.8 + 3.8 + 15, Dune 0 + 0 + 3.8 + 15
		self.assertEqual(self.scores(), [(birch, 92), (cedar, 63), (dune, 19)])
		row = self.rows()[dune]
		self.assertEqual((row["overdue"], row["disputed"], row["average_days_overdue"]), (0, 6000, 0))
		# still owed, so it still uses the credit limit, as in the credit check
		self.assertEqual((row["balance"], row["credit_used"]), (6000, 0.25))
		self.assertRegex(row["reason"], r"6,000.* in dispute, not counted as overdue\.$")
		self.assertEqual([r.subject for r in chase_recommend(PROP)], [birch, cedar])
		ledger.set_city_ledger_dispute(dune, folio, 0)
		self.assertEqual(self.scores(), [(dune, 89), (birch, 87), (cedar, 56)])

	def test_a_partly_disputed_company_is_chased_for_the_rest(self):
		acct = self.company("Elm", 9000)
		self.bill(acct, 1000, 10)
		for amount, days_late in ((3000, 40), (500, -20)):
			ledger.set_city_ledger_dispute(acct, self.bill(acct, amount, days_late), 1, "wrong rate")
		row = self.rows()[acct]
		self.assertEqual((row["overdue"], row["average_days_overdue"]), (1000, 15))
		self.assertEqual((row["disputed"], row["balance"]), (3500, 4500))
		# 40 + 30 x 15/120 + 15 x 4,500/9,000 + 15
		self.assertEqual(row["factors"], {"amount": 40, "age": 3.8, "credit": 7.5, "payment_habit": 15})
		self.assertEqual([r.subject for r in chase_recommend(PROP)], [acct])

	def test_money_paid_ahead_comes_off_the_oldest_bill_disputed_or_not(self):
		acct = self.company("Fir")
		oldest = self.bill(acct, 800, 50)
		paid = self.bill(acct, 500, 40)
		self.bill(acct, 1000, 10)
		self.pay(acct, paid, 500, unapplied=200)
		ledger.set_city_ledger_dispute(acct, oldest, 1, "wrong rate")
		row = self.rows()[acct]
		self.assertEqual((row["overdue"], row["balance"]), (1000, 1600))
		self.assertEqual(row["disputed"], 600)
		pos = ledger._account_position(acct)  # the same figure the credit check uses
		self.assertEqual(row["overdue"], ledger.overdue_past_grace(
			pos["open_items"], pos["unapplied_credit"], 0, TODAY)[0])

	def test_a_payment_that_stands_counts(self):
		acct = self.company("Gorse")
		self.bill(acct, 100, 30)
		self.pay(acct, self.bill(acct, 100, 30), 100)
		row = self.rows()[acct]
		# 40 + 3.8 + 0 + 0
		self.assertEqual((row["score"], row["payments_last_year"], row["days_since_payment"]), (44, 1, 0))

	def test_a_bounced_payment_leaves_the_company_as_it_was(self):
		acct = self.company("Hazel")
		folio = self.bill(acct, 100, 30)
		before = self.rows()[acct]
		# 40 + 3.8 + 0 + 15
		self.assertEqual((before["score"], before["payments_last_year"]), (59, 0))
		self.bounce(self.pay(acct, folio, 100))
		self.assertEqual(self.rows()[acct], before)

	def test_a_bounced_payment_does_not_hide_the_last_good_one(self):
		acct = self.company("Iris")
		self.pay(acct, self.bill(acct, 100, 60), 100, days_ago=30)
		self.bounce(self.pay(acct, self.bill(acct, 100, 30), 100))
		row = self.rows()[acct]
		# 40 + 3.8 + 0 + 15 x 30/90
		self.assertEqual((row["score"], row["payments_last_year"], row["days_since_payment"]), (49, 1, 30))

	def test_a_payment_reversed_in_a_later_year_does_not_count(self):
		# 400 days: paid before the last year, reversed in it. 80: paid in the
		# last calendar year, reversed in this one.
		for name, days_ago in (("Juniper", 400), ("Kale", 80)):
			with self.subTest(name):
				acct = self.company(name)
				payment = self.pay(acct, self.bill(acct, 100, days_ago + 10), 100, days_ago=days_ago)
				self.bounce(payment)
				row = self.rows()[acct]
				self.assertEqual((row["payments_last_year"], row["days_since_payment"]), (0, None))
				self.assertEqual(row["factors"]["payment_habit"], 15)
