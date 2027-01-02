"""A percent rate plan can move the meal too ("Discount also applies to meals").
Off, the plan moves the room only, as it always did. On, the same percent moves
the meal everywhere the plan is sold: quote, locked nights, total and bill."""

from __future__ import annotations

import frappe
from frappe.utils import flt

from kamra import api, extra_bed
from kamra.folio import post_remaining_nights
from kamra.pricing import quote
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	guest_folio,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)


class RatePlanMealsCase(AuditTestCase):
	"""A room at 330,000 and a breakfast at 50,000 a guest, with 10% tax and a
	10% levy inside both."""

	properties = (PROP_A,)
	PROP = {"country": "Indonesia", "currency": "IDR", "rates_include_tax": 1, "rates_include_levy": 1,
	        "room_levy_percent": 10, "room_levy_taxable": 1, "levy_room_only": 0}
	ROOM, MEAL = 330000, 50000

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger", "kamra.api")
		make_property(PROP_A, **{"business_date": TODAY, **self.PROP})
		self.rt = make_room_type(PROP_A, "RPM", base_price=self.ROOM, adults_capacity=3,
		                         children_capacity=2, extra_adult_price=0)
		self.room = make_room(PROP_A, self.rt, "RPM1")
		self.cp = frappe.get_doc({
			"doctype": "Meal Plan", "property": PROP_A, "code": "CP", "label": "Breakfast",
			"price_per_adult": self.MEAL, "price_per_child": self.MEAL,
		}).insert(ignore_permissions=True).name

	def plan(self, code="NR", value=-10, meals=1, **kw):
		return frappe.get_doc({
			"doctype": "Rate Plan", "property": PROP_A, "rate_plan_name": code, "code": code,
			"modifier_type": "Percent", "modifier_value": value, "modifier_on_meals": meals,
			**kw}).insert(ignore_permissions=True).name

	def total(self, plan=None, nights=1, **kw):
		return quote(PROP_A, self.rt, d(1), d(1 + nights), 2, kw.pop("children", 0),
		             self.cp, plan, **kw)["amount_after_tax"]

	def stay(self, plan, first=TODAY, last=None, **kw):
		return make_reservation(PROP_A, self.rt, first, last or d(2), room=self.room,
		                        **{"auto_price": 1, "meal_plan": self.cp, "rate_plan": plan, **kw})

	def fresh(self, res):
		return frappe.get_doc("Reservation", res.name)

	def bill(self, res):
		"""{charge type: what the guest pays for it}, levies with what they sit on."""
		post_remaining_nights(self.fresh(res))
		return frappe.get_doc("Folio", guest_folio(res.name))

	def assert_bill_is(self, res, total):
		folio = self.bill(res)
		self.assertAlmostEqual(flt(self.fresh(res).amount_after_tax), total, delta=0.02)
		self.assertAlmostEqual(sum(flt(c.total) for c in folio.charges)
		                       + flt(folio.rounding_adjustment), total, delta=0.02)
		return folio


class TestRatePlanMeals(RatePlanMealsCase):
	def test_off_discounts_the_room_only(self):
		self.assertAlmostEqual(self.total(self.plan(meals=0)), 297000 + 100000, places=2)

	def test_on_discounts_the_meal_by_the_same_percent(self):
		self.assertAlmostEqual(self.total(self.plan()), 297000 + 90000, places=2)

	def test_a_percent_rise_lifts_the_meal_too(self):
		self.assertAlmostEqual(self.total(self.plan("UP", 10)), 363000 + 110000, places=2)

	def test_no_plan_and_a_plan_at_zero_keep_the_full_meal(self):
		self.assertAlmostEqual(self.total(), 430000, places=2)
		self.assertAlmostEqual(self.total(self.plan("BAR", 0)), 430000, places=2)

	def test_a_child_eats_at_the_discounted_child_price(self):
		self.assertAlmostEqual(self.total(self.plan(), children=1), 297000 + 135000, places=2)

	def test_an_agreed_rate_leaves_plan_and_meal_alone(self):
		self.assertAlmostEqual(self.total(self.plan(), agreed_rate=250000), 350000, places=2)

	def test_only_a_percent_plan_keeps_the_tick(self):
		for kind, value in (("Amount", -10000), ("Absolute", 200000)):
			plan = self.plan(kind[:3].upper(), value, modifier_type=kind)
			self.assertFalse(frappe.db.get_value("Rate Plan", plan, "modifier_on_meals"))
		own = self.plan("OWN", -10, own_prices=1)
		self.assertFalse(frappe.db.get_value("Rate Plan", own, "modifier_on_meals"))

	def test_an_hourly_day_stay_keeps_the_full_meal(self):
		# its hours set the room price, not the percent: nothing to follow
		plan = self.plan("HR", -10, billing_basis="Hourly", hourly_rate=50000, min_hours=2)
		res = self.stay(plan, last=TODAY, is_day_use=1, planned_check_in_time="10:00",
		                planned_check_out_time="14:00")
		api.check_in(res.name)
		folio = self.bill(res)  # the room goes by the hours used, so only the meal is compared
		self.assertAlmostEqual(sum(flt(c.total) for c in folio.charges if c.charge_type == "Meal Plan"
		                           or "Breakfast" in (c.description or "")), 100000, places=1)

	def test_the_bill_shows_the_discounted_meal(self):
		res = self.stay(self.plan(), last=d(1))
		api.check_in(res.name)
		folio = self.assert_bill_is(res, 387000)
		meal = [c for c in folio.charges if c.charge_type == "Meal Plan"]
		self.assertEqual(len(meal), 1)
		levy = [c for c in folio.charges if c.charge_type == "Room Levy" and "Breakfast" in c.description]
		self.assertAlmostEqual(flt(meal[0].total) + sum(flt(c.total) for c in levy), 90000, delta=0.02)

	def test_a_stay_with_no_locked_nights_bills_the_same(self):
		res = self.stay(self.plan(), last=d(1))
		api.check_in(res.name)
		frappe.db.delete("Reservation Night Rate", {"parent": res.name})
		self.assert_bill_is(res, 387000)

	def test_extra_nights_cost_the_same_as_the_booked_ones(self):
		res = self.stay(self.plan(), last=d(1))
		seen = api.amend_stay_preview(res.name, TODAY, d(2))
		api.amend_stay(res.name, TODAY, d(2), confirm_price=1)
		self.assertAlmostEqual(flt(seen["new_amount"]), 2 * 387000, delta=0.02)
		api.check_in(res.name)
		self.assert_bill_is(res, 2 * 387000)

	def test_a_night_added_to_a_price_held_whole_has_the_discounted_meal(self):
		res = self.stay(self.plan(), last=d(1))
		frappe.db.set_value("Reservation", res.name, {"auto_price": 0})
		doc = self.fresh(res)
		doc.check_out_date = d(2)
		doc.save()
		self.assertAlmostEqual(flt(self.fresh(res).amount_after_tax), 2 * 387000, delta=0.02)

	def test_one_more_guest_pays_one_discounted_meal(self):
		res = self.stay(self.plan(), last=d(1))
		seen = extra_bed.guests_preview(res.name, 3, 0)
		self.assertAlmostEqual(seen["difference"], 45000, delta=0.02)
		extra_bed.set_guests(res.name, 3, 0, 0, seen["new_amount"])
		api.check_in(res.name)
		self.assert_bill_is(res, 387000 + 45000)

	def test_ticking_it_later_leaves_booked_stays_alone(self):
		plan = self.plan(meals=0)
		res = self.stay(plan, last=d(1))
		doc = frappe.get_doc("Rate Plan", plan)
		doc.modifier_on_meals = 1
		doc.save()
		doc = self.fresh(res)
		doc.special_requests = "High floor"
		doc.save()
		api.check_in(res.name)
		self.assert_bill_is(res, 397000)


class TestPricesBeforeTax(RatePlanMealsCase):
	PROP = {"country": "Indonesia", "currency": "IDR", "rates_include_tax": 0,
	        "rates_include_levy": 0, "room_levy_percent": 0}

	def test_the_meal_before_tax_is_ten_percent_less(self):
		def meal(plan):
			return quote(PROP_A, self.rt, d(1), d(2), 2, 0, self.cp, plan)["meal_total"]
		self.assertEqual(meal(self.plan(meals=0)), 100000)
		self.assertEqual(meal(self.plan("NRM")), 90000)


class TestThreeDecimals(RatePlanMealsCase):
	PROP = {"country": "Kuwait", "currency": "KWD", "rates_include_tax": 1, "rates_include_levy": 1,
	        "room_levy_percent": 10, "room_levy_taxable": 1, "levy_room_only": 0}
	ROOM, MEAL = 33.335, 5.125

	def test_bill_and_total_agree_to_the_fils(self):
		res = self.stay(self.plan(value=-15), last=d(3))
		api.check_in(res.name)
		folio = self.bill(res)
		want = 3 * 0.85 * (33.335 + 2 * 5.125)
		self.assertAlmostEqual(flt(self.fresh(res).amount_after_tax), want, delta=0.0011)
		self.assertAlmostEqual(sum(flt(c.total) for c in folio.charges) + flt(folio.rounding_adjustment),
		                       want, delta=0.0021)
