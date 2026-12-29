"""The pricing engine reads each night's occupancy prices, the room type a
derived one follows and the night's season once per call, not once per night,
and the prices stay the same to the cent.

`unwrap(fn)` is the same function without the per-call cache (every
lookup read per night, as before), so each check prices both ways.
"""

from __future__ import annotations

from inspect import unwrap
from unittest.mock import patch

import frappe

from kamra import pricing, rates
from kamra.tests.audit_fixtures import TODAY, AuditTestCase, d, make_property, make_room_type

P = "UT Pricing Queries"


class counting:
	"""Every SQL statement run inside the block."""

	def __enter__(self):
		self.sql = []
		real = frappe.db.sql

		def sql(query, *a, **kw):
			self.sql.append(str(query))
			return real(query, *a, **kw)

		self._patch = patch.object(frappe.db, "sql", side_effect=sql)
		self._patch.start()
		return self

	def __exit__(self, *exc):
		self._patch.stop()

	def on(self, table: str) -> int:
		return sum(1 for q in self.sql if f"`tab{table}`" in q)


class PricingQueryCountTestCase(AuditTestCase):
	properties = (P,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.business_date", "kamra.pricing")
		make_property(P, business_date=TODAY)
		for dt in ("Season", "Rate Restriction", "Booking Window Discount", "Long Stay Discount",
		           "Rate Guardrail", "Hurdle Rate", "Night Occupancy Price"):
			frappe.db.delete(dt, {"property": P})
		self.std = make_room_type(P, "QSTD", base_price=1000, base_occupancy=2,
		                          single_occupancy_price=800, extra_adult_price=300, max_adults=3)
		self.dlx = make_room_type(P, "QDLX", base_price=1, parent_room_type=self.std,
		                          derived_adjustment_type="Percent", derived_adjustment_value=20,
		                          max_adults=3)
		self.vil = make_room_type(P, "QVIL", base_price=3000, base_occupancy=2,
		                          extra_adult_price=500, max_adults=3)
		frappe.get_doc({"doctype": "Season", "property": P, "season_name": "UT peak",
		                "room_type": self.std, "start_date": d(10), "end_date": d(15),
		                "adjustment_type": "Percent", "adjustment_value": 10,
		                "priority": 10}).insert()
		self.occ(self.std, (3, 4, 12), 700, 450)
		self.occ(self.dlx, (7,), 950, 0)  # the derived type's own night: the link gives way
		self.occ(self.vil, (20, 21), 0, 650)

	def occ(self, rt, days, single, extra):
		rates.set_night_occupancy(P, [{"room_type": rt, "date": d(i)} for i in days],
		                          single_occupancy_price=single, extra_adult_price=extra)

	def quotes(self, fn):
		return {(code, adults): fn(P, rt, d(1), d(31), adults, 0)["room_total"]
		        for code, rt in (("std", self.std), ("dlx", self.dlx), ("vil", self.vil))
		        for adults in (1, 2, 3)}

	def test_a_30_night_quote_costs_the_same_with_far_fewer_queries(self):
		self.quotes(pricing.quote)  # warm Frappe's own caches, so both runs start alike
		with counting() as before:
			old = self.quotes(unwrap(pricing.quote))
		with counting() as after:
			new = self.quotes(pricing.quote)
		print(f"\n30-night quote x9: {len(before.sql)} -> {len(after.sql)} queries "
		      f"(Night Occupancy Price {before.on('Night Occupancy Price')} -> "
		      f"{after.on('Night Occupancy Price')}, Season {before.on('Season')} -> "
		      f"{after.on('Season')})")
		self.assertEqual(new, old)
		# the room totals on develop before the cache, to the cent
		self.assertEqual(new, EXPECTED_QUOTES)
		# 9 quotes x 30 nights read one Night Occupancy Price row each, and the
		# derived type its parent's too (and more where a night's extra guests are
		# split out); now one read per room type per quote
		self.assertGreaterEqual(before.on("Night Occupancy Price"), 9 * 30 + 3 * 30 - 3)
		self.assertLessEqual(after.on("Night Occupancy Price"), 9 + 3)
		# and one Season read per night (two for the derived type): now one per
		# quote, beside the one read of the stay's seasons each quote made already
		self.assertLessEqual(after.on("Season"), 9 + 9)
		self.assertLess(len(after.sql), len(before.sql) / 2)

	def test_the_rate_calendar_is_the_same_with_far_fewer_queries(self):
		rates.rate_calendar(P, d(1), 14)  # warm Frappe's own caches
		with counting() as before:
			old = unwrap(rates.rate_calendar)(P, d(1), 14)
		with counting() as after:
			new = rates.rate_calendar(P, d(1), 14)
		print(f"\n14-day Rate calendar: {len(before.sql)} -> {len(after.sql)} queries "
		      f"(Night Occupancy Price {before.on('Night Occupancy Price')} -> "
		      f"{after.on('Night Occupancy Price')}, Season {before.on('Season')} -> "
		      f"{after.on('Season')})")
		self.assertEqual(new, old)
		self.assertLess(after.on("Night Occupancy Price"), before.on("Night Occupancy Price"))
		self.assertLessEqual(after.on("Night Occupancy Price"), 3)
		self.assertLessEqual(after.on("Season"), 1)
		self.assertLess(len(after.sql), len(before.sql))

	def test_a_price_saved_after_a_quote_is_read_by_the_next(self):
		first = pricing.quote(P, self.std, d(5), d(6), 1, 0)["room_total"]
		self.occ(self.std, (5,), 650, 0)
		self.assertEqual(pricing.quote(P, self.std, d(5), d(6), 1, 0)["room_total"], 650)
		self.assertNotEqual(first, 650)
		self.assertIsNone(getattr(frappe.local, "kamra_price_cache", None))

	def test_a_price_saved_inside_a_priced_call_is_read_by_the_rest_of_it(self):
		@pricing.price_cache
		def save_between():
			first = pricing.quote(P, self.std, d(5), d(6), 1, 0)["room_total"]
			self.occ(self.std, (5,), 650, 0)
			return first, pricing.quote(P, self.std, d(5), d(6), 1, 0)["room_total"]

		self.assertEqual(save_between(), (800, 650))


# 30 nights from TODAY + 1, read on develop before the cache
EXPECTED_QUOTES = {
	("std", 1): 24170.0, ("std", 2): 30600.0, ("std", 3): 40245.0,
	("dlx", 1): 28994.0, ("dlx", 2): 36720.0, ("dlx", 3): 47934.0,
	("vil", 1): 90000.0, ("vil", 2): 90000.0, ("vil", 3): 105300.0,
}
