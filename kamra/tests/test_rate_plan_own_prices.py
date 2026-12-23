"""A rate plan with its own nightly prices (#957, Channex certification).

The quote, the Rate calendar and the Channex outbox must agree on a plan's
price, and a BAR change must not move a plan that keeps its own. Also case
7: a restriction update carries every restriction field of the day."""

from decimal import Decimal

import frappe
from frappe.tests import IntegrationTestCase

from kamra.tests.test_channex_outbox import _AriWorkerMixin, day


class RatePlanOwnPricesTestCase(_AriWorkerMixin, IntegrationTestCase):
	def test_quote_calendar_and_outbox_agree_on_the_plans_own_price(self):
		from kamra.pricing import quote
		from kamra.rates import rate_calendar, set_night_prices
		self.own_bb()
		set_night_prices(self.property, [{"room_type": self.double, "date": day(5)}], price=111,
		                 rate_plan=self.bb)
		self.season(self.double, 5, value=150)  # BAR's own season leaves BB alone
		q = lambda plan: quote(self.property, self.double, day(5), day(6), adults=2,  # noqa: E731
		                       rate_plan=plan, check_restrictions=False)["room_total"]
		self.assertEqual(q(self.bb), 111)
		self.assertEqual(q(None), 150)
		cal = rate_calendar(self.property, from_date=day(5), days=1, rate_plan=self.bb)
		double = next(r for r in cal["room_types"] if r["room_type"] == self.double)
		self.assertEqual(double["nights"][0]["rate"], 111)
		self.assertEqual([p["name"] for p in cal["own_price_plans"]], [self.bb])
		self.assertEqual(self.ari._plan_night_rate(self.property, self.double, self.bb, day(5)),
		                 Decimal("111.00"))
		self.flush()
		values = sorted((v["rate_plan_id"], v["rate"]) for v in self.fake.posts("restrictions")[0])
		self.assertEqual(values, [("rp-double-bar", "150.00"), ("rp-double-bb", "111.00")])

	def test_a_plan_that_follows_the_room_type_takes_no_price_of_its_own(self):
		from kamra.rates import set_night_prices
		with self.assertRaises(frappe.ValidationError):
			set_night_prices(self.property, [{"room_type": self.twin, "date": day(5)}], price=99,
			                 rate_plan=self.bb)
		with self.assertRaises(frappe.ValidationError):
			self.season(self.twin, 5, value=99, rate_plan=self.bb)

	def test_cert_07_a_restriction_change_sends_every_restriction_field(self):
		"""Case 7: CTA on, max stay 4 over 10 days -> each day goes with CTA,
		CTD, min stay (1, as already sent), max stay and stop-sell, no rate."""
		rule = {"doctype": "Rate Restriction", "property": self.property, "room_type": self.twin}
		frappe.get_doc(dict(rule, restriction_name="Old", start_date=day(35), end_date=day(35),
		                    min_nights=2)).insert(ignore_permissions=True)
		self.baseline(self.BASELINE_DAYS)
		frappe.get_doc(dict(rule, restriction_name="Case 7", start_date=day(1), end_date=day(10),
		                    closed_to_arrival=1, max_nights=4, min_nights=1)).insert(ignore_permissions=True)
		self.flush()
		posts = self.fake.posts("restrictions")
		self.assertEqual(len(posts), 1)
		bar = [v for v in posts[0] if v["rate_plan_id"] == "rp-twin-bar"]
		self.assertEqual(bar, [{"property_id": "cx-test", "rate_plan_id": "rp-twin-bar",
		                        "date_from": day(1), "date_to": day(10), "stop_sell": False,
		                        "min_stay_arrival": 1, "max_stay": 4, "closed_to_arrival": True,
		                        "closed_to_departure": False}])
