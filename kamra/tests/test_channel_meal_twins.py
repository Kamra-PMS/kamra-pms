"""A channel booking with its meal on a line of its own is the same money as one
on a single line, whatever happens to the stay. Each test does the same thing to
two bookings of the same total: one on a rate plan whose meal plan Kamra knows,
one on a rate plan it does not (one line, as before)."""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.utils import flt

from kamra import api, checkout
from kamra import channel_manager as cm
from kamra.folio import open_folio, policy_fee, post_remaining_nights, post_room_night
from kamra.settings import clear_cache
from kamra.tests.audit_fixtures import PROP_A, TODAY, d, make_room
from kamra.tests.test_channel_meal_bookings import ChannelBookingCase

LINKED, PLAIN = "rp-cp", "rp-plain"


class TwinCase(ChannelBookingCase):
	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.checkout")
		for n in range(4, 13):
			make_room(PROP_A, self.rt, f"RPM{n}")
		self.addCleanup(clear_cache, PROP_A)

	def twins(self, *nights, **kw):
		"""(with a meal line, without) of the same stay."""
		self.pair = getattr(self, "pair", 0) + 1
		out = [self.send(self.line(*nights, rate=rate), ref=f"TW-{self.pair}-{rate}", **kw)
		       for rate in (LINKED, PLAIN)]
		self.assertTrue(out[0].meal_plan)
		self.assertFalse(out[1].meal_plan)
		return out

	def house(self, res, room):
		"""Checked in to `room`, with a folio."""
		res = self.fresh(res)
		res.room, res.status = room, "Checked In"
		frappe.flags.kamra_status_transition = True
		try:
			res.save(ignore_permissions=True)
		finally:
			frappe.flags.kamra_status_transition = False
		open_folio(res)
		return self.fresh(res)

	def in_house(self, *nights, **kw):
		rooms = frappe.get_all("Room", {"property": PROP_A, "room_type": self.rt}, pluck="name", order_by="name")
		return [self.house(r, room) for r, room in zip(self.twins(*nights, **kw), rooms, strict=False)]

	def paid(self, res, kind=None):
		"""What the stay's bills come to, tax included; only the `kind` bill
		("Guest", "Company") when given."""
		folios = frappe.get_all("Folio", {"reservation": res.name, **({"folio_type": kind} if kind else {})}, pluck="name")
		return round(sum(sum(flt(c.total) for c in f.charges) + flt(f.rounding_adjustment)
		                 for f in (frappe.get_doc("Folio", n) for n in folios)), 2)

	def assert_same(self, a, b, what):
		self.assertAlmostEqual(a, b, delta=0.05, msg=what)


class TestSameMoney(TwinCase):
	def test_the_commission(self):
		with patch.object(cm, "channel_commission_pcts", return_value={"Booking.com": 15}):
			meal, plain = self.twins(430000, 400000)
		self.assertGreater(flt(plain.commission_amount), 0)
		self.assert_same(flt(meal.commission_amount), flt(plain.commission_amount), "commission")

	def test_the_fee_of_a_no_show_or_late_cancellation(self):
		meal, plain = self.twins(430000, 400000)
		for basis in ("First Night", "Full Stay"):
			with self.subTest(basis=basis):
				self.assert_same(policy_fee(meal, basis), policy_fee(plain, basis), basis)

	def leaves_early(self, policy):
		meal, plain = self.in_house(430000, 400000, 450000)
		fees = []
		with patch("kamra.checkout.nowdate", return_value=d(1)), \
				patch("kamra.business_date.get_business_date", return_value=d(1)):
			for res in (meal, plain):
				post_room_night(res, TODAY)
				fees.append(checkout.early_departure_plan(res)["fees"][policy])
				checkout.apply_early_departure(res.name, "flight moved", policy)
				post_remaining_nights(self.fresh(res))
		self.assert_same(*fees, "fee")
		self.assert_same(flt(self.fresh(meal).amount_after_tax), flt(self.fresh(plain).amount_after_tax), "booking")
		self.assert_same(self.paid(meal), self.paid(plain), "bill")

	def test_leaving_early_with_no_charge(self):
		self.leaves_early("None")

	def test_leaving_early_with_one_night_charged(self):
		self.leaves_early("One Night")

	def test_leaving_early_with_every_night_charged(self):
		self.leaves_early("All Nights")


class TestWhoPays(TwinCase):
	"""The channel collected the meal with the room: whoever pays the room pays it."""

	def account(self, *rules, **fields):
		return frappe.get_doc({
			"doctype": "Corporate Account", "company_name": "UT Channel " + frappe.generate_hash(length=6),
			"credit_allowed": 1, "billing_rules": [{"charge_type": c, "pay_by": p} for c, p in rules],
			**fields}).insert(ignore_permissions=True).name

	RULES = ((), (("Room", "Company"),), (("Room", "Company"), ("Meal Plan", "Company")),
	         (("Room", "Company"), ("Meal Plan", "Guest")), (("Food & Beverage", "Company"),))

	def test_a_company_set_before_check_in(self):
		for rules in self.RULES:
			with self.subTest(rules=rules):
				company = self.account(*rules)
				meal, plain = self.twins(430000, 400000)
				for res in (meal, plain):
					res.db_set("company", company)
					open_folio(self.fresh(res))
					post_remaining_nights(self.fresh(res))
				for kind in ("Guest", "Company"):
					self.assert_same(self.paid(meal, kind), self.paid(plain, kind), kind)

	def test_a_company_changed_in_house(self):
		for rules in self.RULES:
			with self.subTest(rules=rules):
				company = self.account(*rules)
				meal, plain = self.twins(430000, 400000)
				for res in (meal, plain):
					open_folio(self.fresh(res))
					post_remaining_nights(self.fresh(res))
					api.change_stay_company(res.name, "the OTA pays", company)
				for kind in ("Guest", "Company"):
					self.assert_same(self.paid(meal, kind), self.paid(plain, kind), kind)
				for res in (meal, plain):
					api.change_stay_company(res.name, "no, the guest does", None, move="guest")
				self.assert_same(self.paid(meal, "Guest"), 830000, "back to the guest")

	def test_a_breakfast_the_desk_sold_follows_its_own_rule(self):
		"""Not in the channel's price: the guest pays it, as before."""
		company = self.account(("Room", "Company"))
		res = self.send(self.line(330000, rate="rp-ep"))
		from kamra import extra_bed
		res = self.fresh(res)
		res.meal_plan, res.company = self.cp, company
		res.night_rates[0].meal_amount = 41322.314
		res.save(ignore_permissions=True)
		open_folio(self.fresh(res))
		post_remaining_nights(self.fresh(res))
		self.assertGreater(self.paid(res, "Guest"), 0)


class TestChangedByTheChannelInHouse(TwinCase):
	def test_a_night_more_while_the_first_is_on_the_bill(self):
		meal, plain = self.in_house(430000)
		for res, rate in ((meal, LINKED), (plain, PLAIN)):
			post_room_night(res, TODAY)
			self.send(self.line(430000, 400000, rate=rate), ref=res.ota_ref, status="modified")
			post_remaining_nights(self.fresh(res))
		self.assert_same(flt(self.fresh(meal).amount_after_tax), flt(self.fresh(plain).amount_after_tax), "booking")
		self.assert_same(self.paid(meal), self.paid(plain), "bill")
		self.assert_same(self.paid(meal), 830000, "bill")

	def test_a_new_price_for_a_night_on_the_bill(self):
		meal, plain = self.in_house(430000, 430000)
		for res, rate in ((meal, LINKED), (plain, PLAIN)):
			post_room_night(res, TODAY)
			self.send(self.line(400000, 400000, rate=rate), ref=res.ota_ref, status="modified")
			post_remaining_nights(self.fresh(res))
		self.assert_same(self.paid(meal), self.paid(plain), "bill")

	def test_no_second_breakfast_for_a_night_billed_as_one_price(self):
		"""The hotel links the meal plan, or the channel sends the booking again,
		while last night is on the bill with its breakfast inside the room line."""
		res = self.in_house(430000)[1]
		post_room_night(res, TODAY)
		mapping = frappe.get_doc("Channel Room Mapping", {"connection": self.conn.name, "external_rate_id": PLAIN})
		mapping.meal_plan_code = "CP"
		mapping.save()
		self.send(self.line(430000, 430000, rate=PLAIN), ref=res.ota_ref, status="modified")
		self.assert_billed(res, 760000, 100000)

	def test_nor_after_the_desk_took_the_plan_off(self):
		res = self.in_house(430000)[0]
		res.meal_plan = None
		res.save(ignore_permissions=True)
		post_room_night(self.fresh(res), TODAY)
		self.send(self.line(430000, 430000), ref=res.ota_ref, status="modified")
		self.assert_billed(res, 760000, 100000)


class TestSecondThoughts(TwinCase):
	"""A click taken back leaves the booking as it was."""

	def set_plan(self, res, plan):
		res = self.fresh(res)
		res.meal_plan = plan
		res.save(ignore_permissions=True)
		return self.fresh(res)

	def test_a_meal_plan_taken_off_and_put_back(self):
		res = self.send(self.line(430000, 400000))
		rows = [(flt(r.rate), flt(r.meal_amount)) for r in res.night_rates]
		for off in (None, self.ep()):
			with self.subTest(off=off):
				res = self.set_plan(res, off)
				self.assertEqual([flt(r.meal_amount) for r in res.night_rates], [0, 0])
				res = self.set_plan(res, self.cp)
				for got, want in zip([(flt(r.rate), flt(r.meal_amount)) for r in res.night_rates], rows, strict=True):
					self.assertAlmostEqual(got[0], want[0], delta=0.01)
					self.assertAlmostEqual(got[1], want[1], delta=0.01)
		self.assert_billed(res, 630000, 200000)

	def ep(self):
		return frappe.db.get_value("Meal Plan", {"property": PROP_A, "code": "EP"})

	def test_a_night_more_after_the_plan_was_taken_off(self):
		"""The nights on the bill keep their breakfast, and the total follows the
		new night all the same."""
		res = self.in_house(430000, 430000)[0]
		for n in (0, 1):
			post_room_night(self.fresh(res), d(n))
		self.set_plan(res, None)
		api.amend_stay(res.name, d(0), d(3), confirm_price=1)
		self.assertAlmostEqual(flt(self.fresh(res).amount_after_tax), 860000 + 330000, delta=0.02)
		self.assert_billed(res, 990000, 200000)
		api.amend_stay(res.name, d(0), d(4), confirm_price=1)
		api.amend_stay(res.name, d(0), d(3), confirm_price=1)
		self.assertAlmostEqual(flt(self.fresh(res).amount_after_tax), 860000 + 330000, delta=0.02)

	def test_a_plan_added_to_a_room_only_booking_changes_no_price(self):
		res = self.set_plan(self.send(self.line(330000, rate="rp-ep")), self.cp)
		self.assert_billed(res, 330000, 0)

	def test_a_booking_the_hotel_prices_itself_is_no_longer_the_channels(self):
		res = self.fresh(self.send(self.line(430000)))
		self.assertTrue(res.meal_in_channel_price)
		res.auto_price = 1
		res.save(ignore_permissions=True)
		self.assertFalse(self.fresh(res).meal_in_channel_price)

	def test_a_breakfast_the_desk_sold_is_not_taken_out_of_a_new_channel_price(self):
		res = self.send(self.line(330000, rate="rp-plain"))
		res = self.set_plan(res, self.cp)
		frappe.db.set_value("Reservation Night Rate", res.night_rates[0].name, "meal_amount", 41322.314)
		res = self.send(self.line(350000, rate="rp-plain"), status="modified")
		self.assert_billed(res, 350000, 0)
