"""Bookings from a channel whose rate plan includes a meal plan. The guest owes
the channel's total, always; the meal comes out of it on a line of its own."""

from __future__ import annotations

import frappe
from frappe.utils import flt

from kamra import extra_bed
from kamra import channel_manager as cm
from kamra.channels import provider_for
from kamra.folio import open_folio
from kamra.tests.audit_fixtures import PROP_A, d, make_room
from kamra.tests.test_billing_approvals_split import set_setting
from kamra.tests.test_channel_meal_plans import ChannelMealsCase

INCLUDED = "Breakfast is included in the room rate."


class ChannelBookingCase(ChannelMealsCase):
	def setUp(self):
		super().setUp()
		for n in (2, 3):
			make_room(PROP_A, self.rt, f"RPM{n}")
		frappe.get_doc({"doctype": "Meal Plan", "property": PROP_A, "code": "EP"}).insert()
		self.map("rp-cp")
		self.map("rp-ep", meal="EP")
		self.map("rp-plain", meal=None)

	def line(self, *days, rate="rp-cp", adults=2, children=0, meta=None):
		"""One room line as Channex sends it, its nights from today."""
		return {"room_type_id": "rt-1", "rate_plan_id": rate, "meta": meta or {},
		        "occupancy": {"adults": adults, "children": children, "infants": 0},
		        "checkin_date": d(0), "checkout_date": d(len(days)),
		        "days": {d(i): f"{v:.3f}" for i, v in enumerate(days)}}

	def send(self, *rooms, status="new", ref="BDC-1", **kw):
		nights = max(len(r["days"]) for r in rooms) if rooms else 1
		payload = {"status": status, "ota_reservation_code": ref, "ota_name": "Booking.com",
		           "arrival_date": d(0), "departure_date": d(nights), "currency": self.PROP["currency"],
		           "customer": {"name": "Feed", "surname": "Guest"}, "rooms": list(rooms), **kw}
		cm._apply_booking(self.conn, provider_for("Channex").parse_webhook(self.conn, payload))
		return self.booking(ref)

	def booking(self, ref="BDC-1"):
		name = frappe.db.get_value("Reservation", {"property": PROP_A, "ota_ref": ref})
		return frappe.get_doc("Reservation", name) if name else None

	def billed(self, res):
		"""(room, meal) the guest pays, per the folio, after checking the folio
		comes to the booking's total."""
		open_folio(self.fresh(res))
		folio = self.bill(res)
		meal = [c for c in folio.charges if c.charge_type == "Meal Plan"
		        or (c.charge_type == "Room Levy" and "Breakfast" in (c.description or ""))]
		total = sum(flt(c.total) for c in folio.charges)
		self.assertAlmostEqual(total + flt(folio.rounding_adjustment),
		                       flt(self.fresh(res).amount_after_tax), delta=self.CENT)
		eaten = sum(flt(c.total) for c in meal)
		return round(total - eaten, 4), round(eaten, 4)

	CENT = 0.02

	def assert_billed(self, res, room, meal):
		got = self.billed(res)
		self.assertAlmostEqual(got[0], room, delta=self.CENT)
		self.assertAlmostEqual(got[1], meal, delta=self.CENT)


class TestBookingIn(ChannelBookingCase):
	def test_two_guests(self):
		res = self.send(self.line(430000))
		self.assertEqual((res.meal_plan, flt(res.amount_after_tax)), (self.cp, 430000))
		self.assert_billed(res, 330000, 100000)

	def test_one_guest(self):
		self.assert_billed(self.send(self.line(380000, adults=1)), 330000, 50000)

	def test_a_child_eats_at_the_child_price(self):
		self.assert_billed(self.send(self.line(430000, children=1)), 280000, 150000)

	def test_room_only_has_no_meal_line(self):
		res = self.send(self.line(330000, rate="rp-ep"))
		self.assertEqual(frappe.db.get_value("Meal Plan", res.meal_plan, "code"), "EP")
		self.assert_billed(res, 330000, 0)

	def test_every_night_keeps_its_own_price(self):
		res = self.send(self.line(430000, 400000, 480000))
		self.assertEqual(flt(res.amount_after_tax), 1310000)
		rooms = [round(flt(r.rate) * 1.21, 2) for r in res.night_rates]
		self.assertEqual(rooms, [330000, 300000, 380000])
		self.assert_billed(res, 1010000, 300000)

	def test_each_room_of_a_booking_has_its_own_plan(self):
		self.send(self.line(430000), self.line(330000, rate="rp-ep"), self.line(380000, adults=1))
		for ref, room, meal in (("BDC-1", 330000, 100000), ("BDC-1-1", 330000, 0), ("BDC-1-2", 330000, 50000)):
			with self.subTest(ref=ref):
				self.assert_billed(self.booking(ref), room, meal)

	def test_a_derived_rate_plan_is_found_by_its_parent(self):
		for rate in (None, "an-occupancy-option"):
			with self.subTest(rate=rate):
				res = self.send(self.line(430000, rate=rate, meta={"parent_rate_plan_id": "rp-cp"}),
				                ref=f"BDC-{rate}")
				self.assert_billed(res, 330000, 100000)


class TestDiscountedByTheChannel(ChannelBookingCase):
	def share(self):
		set_setting(PROP_A, "ota_discount_meals", "Share the discount")
		from kamra.settings import clear_cache
		clear_cache(PROP_A)

	def test_the_breakfast_price_is_kept(self):
		self.assert_billed(self.send(self.line(400000)), 300000, 100000)

	def test_or_the_discount_is_shared(self):
		self.share()
		self.assert_billed(self.send(self.line(400000)), 306976.74, 93023.26)

	def test_sharing_never_raises_the_meal(self):
		self.share()
		self.assert_billed(self.send(self.line(473000)), 373000, 100000)

	def test_sharing_changes_new_bookings_only(self):
		res = self.send(self.line(400000))
		self.share()
		self.assert_billed(res, 300000, 100000)

	def test_a_price_below_the_meal_still_leaves_a_room_price(self):
		room, meal = self.billed(self.send(self.line(80000)))
		self.assertAlmostEqual(room + meal, 80000, delta=0.02)
		self.assertAlmostEqual(meal, 80000 * 100 / 430, delta=0.02)

	def test_a_guest_added_later_pays_one_breakfast(self):
		self.share()
		res = self.send(self.line(400000))
		seen = extra_bed.guests_preview(res.name, 3, 0)
		self.assertAlmostEqual(seen["difference"], 50000, delta=0.02)
		extra_bed.set_guests(res.name, 3, 0, 0, seen["new_amount"])
		self.assert_billed(res, 306976.74, 143023.26)


class TestRatePlans(ChannelBookingCase):
	def setUp(self):
		super().setUp()
		self.nr = self.plan(meals=0)
		self.nrm = self.plan("NRM")
		self.map("rp-nr", plan=self.nr)
		self.map("rp-nrm", plan=self.nrm)

	def test_a_discount_on_the_room_only(self):
		res = self.send(self.line(397000, rate="rp-nr"))
		self.assertEqual((res.rate_plan, res.meal_plan), (self.nr, self.cp))
		self.assert_billed(res, 297000, 100000)

	def test_a_discount_on_the_meal_too(self):
		res = self.send(self.line(387000, rate="rp-nrm"))
		self.assertEqual(res.rate_plan, self.nrm)
		self.assert_billed(res, 297000, 90000)

	def test_a_shared_channel_discount_starts_from_the_plans_own_prices(self):
		TestDiscountedByTheChannel.share(self)
		self.assert_billed(self.send(self.line(348300, rate="rp-nrm")), 267300, 81000)

	def test_what_was_sent_comes_back_as_sold(self):
		for rate, room, meal in (("rp-cp", 330000, 100000), ("rp-nr", 297000, 100000),
		                         ("rp-nrm", 297000, 90000)):
			with self.subTest(rate=rate):
				res = self.send(self.line(self.price(rate), rate=rate), ref=rate)
				self.assert_billed(res, room, meal)

	def test_a_night_added_at_the_hotel_costs_the_plans_price(self):
		res = self.send(self.line(387000, rate="rp-nrm"))
		res.check_out_date = d(2)
		res.save()
		self.assertAlmostEqual(flt(self.fresh(res).amount_after_tax), 2 * 387000, delta=0.02)
		self.assert_billed(res, 594000, 180000)

	def test_a_rate_plans_own_minimum_stay_never_refuses_a_channel_booking(self):
		frappe.get_doc({"doctype": "Rate Restriction", "property": PROP_A, "restriction_name": "3 nights",
		                "rate_plan": self.nr, "start_date": d(-5), "end_date": d(30),
		                "min_nights": 3}).insert()
		self.assertEqual(self.send(self.line(397000, rate="rp-nr")).status, "Confirmed")


class TestNotLinked(ChannelBookingCase):
	def test_the_total_is_kept_and_staff_are_told_what_the_channel_said(self):
		res = self.send(self.line(430000, rate="unknown", meta={"meal_plan": INCLUDED}), notes="Late arrival")
		self.assertFalse(res.meal_plan or res.rate_plan)
		self.assertIn("Late arrival", res.special_requests)
		self.assertIn(INCLUDED, res.special_requests)
		self.assert_billed(res, 430000, 0)

	def test_a_mapping_with_no_meal_plan_chosen_tells_staff_too(self):
		res = self.send(self.line(430000, rate="rp-plain", meta={"meal_plan": INCLUDED}))
		self.assertIn(INCLUDED, res.special_requests)
		self.assert_billed(res, 430000, 0)

	def test_no_note_when_linked_or_when_the_channel_says_nothing(self):
		linked = self.send(self.line(430000, meta={"meal_plan": INCLUDED}))
		silent = self.send(self.line(430000, rate="unknown"), ref="BDC-2")
		odd = self.send(self.line(430000, rate="unknown", meta={"meal_plan": {"x": 1}}), ref="BDC-3")
		self.assertEqual([r.special_requests for r in (linked, silent, odd)], [None] * 3)

	def test_a_meal_plan_staff_add_by_hand_is_not_taken_out_of_the_total(self):
		"""As before: a hotel that links nothing sees nothing change."""
		res = self.send(self.line(430000, rate="rp-plain"))
		res.meal_plan = self.cp
		res.save()
		self.send(self.line(440000, rate="rp-plain"), status="modified")
		res = self.booking()
		self.assertEqual(res.meal_plan, self.cp)
		self.assert_billed(res, 440000, 0)


class TestChanges(ChannelBookingCase):
	def test_fewer_guests(self):
		self.send(self.line(430000))
		res = self.send(self.line(380000, adults=1), status="modified")
		self.assertEqual(flt(res.amount_after_tax), 380000)
		self.assert_billed(res, 330000, 50000)

	def test_more_nights(self):
		self.send(self.line(430000))
		res = self.send(self.line(430000, 430000), status="modified")
		self.assert_billed(res, 660000, 200000)

	def test_breakfast_dropped_and_added(self):
		self.send(self.line(430000))
		res = self.send(self.line(330000, rate="rp-ep"), status="modified")
		self.assertEqual(frappe.db.get_value("Meal Plan", res.meal_plan, "code"), "EP")
		self.assertEqual([flt(r.meal_amount) for r in res.night_rates], [0])
		res = self.send(self.line(430000), status="modified")
		self.assert_billed(res, 330000, 100000)

	def test_a_change_that_names_no_known_rate_plan_keeps_the_meals(self):
		self.send(self.line(430000))
		res = self.send(self.line(400000, rate=None), status="modified")
		self.assertEqual(res.meal_plan, self.cp)
		self.assert_billed(res, 300000, 100000)

	def test_a_cancellation(self):
		self.send(self.line(430000), self.line(380000, adults=1))
		self.send(status="cancelled")
		self.assertEqual({self.booking(r).status for r in ("BDC-1", "BDC-1-1")}, {"Cancelled"})


class TestMealPlanChangedByHand(ChannelBookingCase):
	"""Staff choose another meal plan on the booking: the guest still owes the
	channel's total, so the room takes what the meals give up."""

	def change(self, meal_plan, total=430000):
		res = self.send(self.line(total, total))
		res.meal_plan = meal_plan
		res.save()
		self.assertEqual(flt(self.fresh(res).amount_after_tax), 2 * total)
		return res

	def test_taken_off(self):
		self.assert_billed(self.change(None), 860000, 0)

	def test_room_only(self):
		self.assert_billed(self.change(frappe.db.get_value("Meal Plan", {"property": PROP_A, "code": "EP"})),
		                   860000, 0)

	def test_a_dearer_plan(self):
		half_board = frappe.get_doc({"doctype": "Meal Plan", "property": PROP_A, "code": "MAP",
		                             "label": "Breakfast and dinner", "price_per_adult": 120000}).insert().name
		self.assert_billed(self.change(half_board), 380000, 480000)

	def test_nights_on_the_bill_keep_theirs(self):
		from kamra.folio import post_room_night
		res = self.send(self.line(430000, 430000))
		open_folio(res)
		post_room_night(res, d(0))
		res = self.fresh(res)
		res.meal_plan = None
		res.save()
		self.assertAlmostEqual(flt(self.fresh(res).night_rates[0].meal_amount) * 1.21, 100000, delta=0.02)
		self.assert_billed(res, 760000, 100000)


class TestLevyExempt(ChannelBookingCase):
	def test_an_exempt_guest_still_owes_the_channels_total(self):
		res = self.send(self.line(430000))
		res.levy_exempt, res.levy_exempt_reason = 1, "Long stay"
		res.save()
		self.assertEqual(flt(self.fresh(res).amount_after_tax), 430000)
		open_folio(self.fresh(res))
		folio = self.bill(res)
		self.assertFalse([c for c in folio.charges if c.charge_type == "Room Levy"])
		self.assertAlmostEqual(sum(flt(c.total) for c in folio.charges), 430000, delta=0.02)


class TestThreeDecimalMoney(ChannelBookingCase):
	PROP = {"country": "Kuwait", "currency": "KWD", "rates_include_tax": 1, "rates_include_levy": 1,
	        "room_levy_percent": 10, "room_levy_taxable": 1, "levy_room_only": 0}
	ROOM, MEAL, CENT = 33.335, 5.125, 0.0021

	def test_the_bill_is_the_channels_total_to_the_fils(self):
		res = self.send(self.line(43.585, 40.001, 41.007))
		self.assertAlmostEqual(flt(res.amount_after_tax), 124.593, places=3)
		self.assert_billed(res, 124.593 - 30.75, 30.75)


class TestNoDecimalMoney(ChannelBookingCase):
	PROP = {"country": "Uganda", "currency": "UGX", "rates_include_tax": 1, "rates_include_levy": 0,
	        "room_levy_percent": 0}
	ROOM, MEAL, CENT = 100001, 10003, 1.01

	def test_the_bill_is_the_channels_total(self):
		self.assert_billed(self.send(self.line(120007, 110001, 99999)), 330007 - 60018, 60018)


class TestLevyOnTopOfThePrice(ChannelBookingCase):
	"""The levy is not in the hotel's prices: the channel's total has none, and
	the folio adds it, as it does for a booking with no meal."""
	PROP = {"country": "Indonesia", "currency": "IDR", "rates_include_tax": 1, "rates_include_levy": 0,
	        "room_levy_percent": 10, "room_levy_taxable": 1, "levy_room_only": 0}

	def test_the_meal_moves_nothing(self):
		totals = []
		for rate in ("rp-cp", "rp-ep"):
			res = self.send(self.line(430000, rate=rate), ref=rate)
			open_folio(res)
			totals.append(round(sum(flt(c.total) for c in self.bill(res).charges), 2))
		self.assertAlmostEqual(totals[0], 473000, delta=0.02)
		self.assertAlmostEqual(totals[0], totals[1], delta=0.02)


class TestAioSell(ChannelBookingCase):
	PROVIDER = "AioSell"

	def test_its_rate_plan_code_links_the_meal(self):
		payload = {"action": "book", "hotelCode": "cx-meals", "channel": "Goibibo", "bookingId": "AIO-1",
		           "checkin": d(0), "checkout": d(1), "guest": {"firstName": "Ota", "lastName": "Guest"},
		           "amount": {"amountAfterTax": 430000, "currency": "IDR"},
		           "rooms": [{"roomCode": "rt-1", "rateplanCode": "rp-cp", "occupancy": {"adults": 2},
		                      "prices": [{"date": d(0), "sellRate": 390909.09, "tax": 39090.91}]}]}
		cm._apply_booking(self.conn, provider_for("AioSell").parse_webhook(self.conn, payload))
		res = self.booking("AIO-1")
		self.assertEqual(res.meal_plan, self.cp)
		self.assert_billed(res, 330000, 100000)
