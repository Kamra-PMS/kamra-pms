"""How many guests the meal plan is for: a stay of three can have two
breakfasts. The price, the nights it locks and the bill follow that number."""

from __future__ import annotations

import frappe
from frappe.utils import flt

from kamra import api, extra_bed
from kamra.folio import post_room_night
from kamra.tests.audit_fixtures import PROP_A, TODAY, d, make_reservation, make_room, make_room_type
from kamra.tests import test_extra_bed

MEAL, KID = 100, 40


class MealGuestsCase(test_extra_bed.TestRequest.__base__):  # the case itself is deleted there
	def setUp(self):
		super().setUp()
		self.cp = self.plan("CP", "Breakfast Included", MEAL, KID)
		self.ep = self.plan("EP", "Room Only", 0, 0)
		self.rooms = iter([self.r1, self.r2] + [make_room(PROP_A, self.rt, f"X{n:02d}") for n in range(3, 16)])

	def plan(self, code, label, adult, child):
		have = frappe.db.get_value("Meal Plan", {"property": PROP_A, "code": code})
		doc = frappe.get_doc("Meal Plan", have) if have else frappe.new_doc("Meal Plan")
		doc.update({"property": PROP_A, "code": code, "label": label, "disabled": 0,
		            "price_per_adult": adult, "price_per_child": child})
		doc.save(ignore_permissions=True)
		return doc.name

	def book(self, first=TODAY, last=None, **kw):
		return make_reservation(PROP_A, self.rt, first, last or d(3), room=next(self.rooms),
		                        **{"auto_price": 1, "adults": 2, "meal_plan": self.cp, **kw})

	def total(self, res):
		return flt(self.fresh(res).amount_after_tax)

	def change(self, res, adults, children=0, beds=0, meals=None):
		seen = extra_bed.guests_preview(res.name, adults, children, meals)
		out = extra_bed.set_guests(res.name, adults, children, beds, seen["new_amount"], meals)
		self.assertAlmostEqual(out["amount_after_tax"], seen["new_amount"], delta=0.011)
		return seen

	def bill(self, res):
		from kamra.folio import post_remaining_nights
		post_remaining_nights(self.fresh(res))
		return frappe.get_all("Folio Charge", filters={"reservation": res.name}, order_by="posting_date",
		                      fields=["amount", "gst_rate", "charge_type", "posting_date", "description"])

	def assert_bill_is_the_total(self, res):
		rows = self.bill(res)
		self.assertAlmostEqual(sum(flt(r.amount) * (1 + flt(r.gst_rate) / 100) for r in rows),
		                       self.total(res), delta=1.01)
		return [r for r in rows if r.charge_type == "Meal Plan"]

	def one(self, res):
		"""What one guest's meal adds to a night, as this property shows it."""
		two = self.book(first=d(20), last=d(21))
		none = self.book(first=d(20), last=d(21), meal_plan=None)
		return (self.total(two) - self.total(none)) / 2


class TestNewBooking(MealGuestsCase):
	def test_the_quote_counts_only_who_eats(self):
		def meals(n):
			return api.get_quote(PROP_A, self.rt, TODAY, d(1), adults=3, meal_plan=self.cp,
			                     meal_guests=n)["meal_total"]
		self.assertAlmostEqual(meals(2), meals(0) * 2 / 3, places=4)
		self.assertAlmostEqual(meals(1), meals(0) / 3, places=4)

	def test_booking_keeps_the_number_and_bills_it(self):
		out = api.create_booking(PROP_A, self.rt, TODAY, d(2), guest_name="Meal Two", adults=3,
		                         meal_plan=self.cp, stay_details={"extra_beds": 1, "meal_guests": 2})
		res = frappe.get_doc("Reservation", out["reservation"])
		self.assertEqual(res.meal_guests, 2)
		q = api.get_quote(PROP_A, self.rt, TODAY, d(2), adults=3, meal_plan=self.cp, meal_guests=2)
		self.assertAlmostEqual(flt(res.amount_after_tax), q["amount_after_tax"], delta=0.02)
		if not res.room:
			api.assign_room(res.name, self.r1)
		api.check_in(res.name)
		lines = self.assert_bill_is_the_total(res)
		self.assertEqual(len(lines), 2)
		self.assertIn("× 2", lines[0].description)

	def test_a_walk_in_keeps_the_number(self):
		out = api.walk_in(PROP_A, self.rt, self.r1, d(1), guest_name="Walk Two", adults=3, extra_beds=1,
		                  meal_plan=self.cp, meal_guests=2, id_type="Passport", id_number="X1234567")
		res = frappe.get_doc("Reservation", out["reservation"])
		self.assertEqual((res.meal_guests, res.extra_beds), (2, 1))

	def test_each_room_of_a_group_keeps_its_own(self):
		out = api.create_group_booking(PROP_A, "Meal Group", TODAY, d(2), guest_name="Group Meal", rooms=[
			{"room_type": self.rt, "adults": 3, "meal_plan": self.cp, "meal_guests": 1},
			{"room_type": self.rt, "adults": 2, "meal_plan": self.cp}])
		got = {r.adults: r.meal_guests for r in frappe.get_all(
			"Reservation", filters={"name": ("in", out["created"])}, fields=["adults", "meal_guests"])}
		self.assertEqual(got, {3: 1, 2: 0})

	def test_everyone_is_kept_as_everyone(self):
		for kw in ({"adults": 2, "meal_guests": 2}, {"adults": 2, "meal_guests": 7},
		           {"adults": 3, "meal_guests": 2, "meal_plan": None}, {"meal_guests": -1}):
			self.assertEqual(self.book(first=d(5), last=d(6), **kw).meal_guests, 0, kw)

	def test_adults_eat_before_children(self):
		both = self.book(first=d(5), last=d(6), adults=2, children=1)
		two = self.book(first=d(7), last=d(8), adults=2, children=1, meal_guests=2)
		adults = self.book(first=d(9), last=d(10), adults=2)
		self.assertAlmostEqual(flt(two.night_rates[0].meal_amount), flt(adults.night_rates[0].meal_amount), places=4)
		self.assertAlmostEqual(flt(both.night_rates[0].meal_amount),
		                       flt(two.night_rates[0].meal_amount) * (2 * MEAL + KID) / (2 * MEAL), places=4)

	def test_an_old_booking_is_not_priced_again(self):
		res = self.book()
		self.assertNotIn("meal_guests", res.quote_inputs())


class TestChangeGuests(MealGuestsCase):
	EXTRA = 250

	def whole(self, res):
		"""Sold at one price for the stay, as an OTA booking or an imported one."""
		frappe.db.set_value("Reservation", res.name, "auto_price", 0)
		return res

	def test_the_third_guest_eats_too_unless_told(self):
		for first, whole in ((d(4), False), (d(8), True)):
			with self.subTest(whole=whole):
				last = frappe.utils.add_days(first, 2)
				res = self.book(first=first, last=last)
				bare = self.book(first=first, last=last, meal_plan=None)
				if whole:
					self.whole(res), self.whole(bare)
				bed = self.change(bare, 3, beds=1)["difference"]
				one = self.one(res)
				before = self.total(res)
				self.change(res, 3, beds=1)
				self.assertAlmostEqual(self.total(res), before + bed + 2 * one, delta=0.05)
				# one guest skips breakfast: only the bed is left on top
				self.change(res, 3, beds=1, meals=2)
				self.assertAlmostEqual(self.total(res), before + bed, delta=0.05)
				self.assertEqual(self.fresh(res).meal_guests, 2)
				# and back to everyone
				self.change(res, 3, beds=1, meals=3)
				self.assertAlmostEqual(self.total(res), before + bed + 2 * one, delta=0.05)
				self.assertEqual(self.fresh(res).meal_guests, 0)

	def test_a_plan_off_sale_stays_on_its_booking(self):
		res = self.book(meal_plan=self.cp)
		frappe.db.set_value("Meal Plan", self.cp, "disabled", 1)
		try:
			self.change(res, 3, meals=2)
			res.reload()
			self.assertEqual((res.meal_plan, res.meal_guests), (self.cp, 2))
			self.assertIn(self.cp, [p["name"] for p in extra_bed.state(res)["meal_plans"]])
			other = self.book(meal_plan=self.ep)
			self.assertNotIn(self.cp, [p["name"] for p in extra_bed.state(other)["meal_plans"]])
		finally:
			frappe.db.set_value("Meal Plan", self.cp, "disabled", 0)

	def test_the_bill_follows_for_both_kinds(self):
		for whole in (False, True):
			with self.subTest(whole=whole):
				res = self.book()
				if whole:
					self.whole(res)
				self.change(res, 3, beds=1, meals=2)
				api.check_in(res.name)
				lines = self.assert_bill_is_the_total(res)
				self.assertEqual(len(lines), 3)
				self.assertTrue(all("× 2" in r.description for r in lines), lines)

	def test_an_ota_price_with_breakfast_inside_adds_one_only(self):
		"""The OTA's total holds the two breakfasts: the night is locked with no
		meal of its own, so a third guest adds one breakfast, not three."""
		from kamra.channel_manager import lock_channel_rates
		res = self.book(first=d(4), last=d(6))
		one = self.one(res)
		doc = self.fresh(res)
		doc.auto_price = 0
		doc.amount_after_tax = 2000
		lock_channel_rates(doc, 2000)
		doc.save()
		bare = self.whole(self.book(first=d(4), last=d(6), meal_plan=None))
		bed = self.change(bare, 3, beds=1)["difference"]
		self.change(res, 3, beds=1)
		self.assertAlmostEqual(self.total(res), 2000 + bed + 2 * one, delta=0.05)

	def test_breakfast_added_to_a_room_only_booking(self):
		for plan in (None, self.ep):
			with self.subTest(plan=plan):
				res = self.book(first=d(4), last=d(6), adults=3, meal_plan=plan)
				before, one = self.total(res), self.one(res)
				self.change(res, 3, meals=1)
				now = self.fresh(res)
				self.assertEqual((now.meal_plan, now.meal_guests), (self.cp, 1))
				self.assertAlmostEqual(self.total(res), before + 2 * one, delta=0.05)

	def test_none_wanted_goes_back_to_room_only(self):
		res = self.book(first=d(4), last=d(6))
		bare = self.book(first=d(4), last=d(6), meal_plan=None)
		self.change(res, 2, meals=0)
		self.assertEqual(self.fresh(res).meal_plan, self.ep)
		self.assertAlmostEqual(self.total(res), self.total(bare), delta=0.05)

	def test_mid_stay_only_the_nights_to_come_change(self):
		for whole in (False, True):
			with self.subTest(whole=whole):
				res = self.book(first=d(-2), last=d(2), adults=3, status="Checked In")
				for n in (d(-2), d(-1)):
					post_room_night(self.fresh(res), n)
				if whole:
					self.whole(res)
				before, one = self.total(res), self.one(res)
				self.assertEqual(self.change(res, 3, meals=2)["kept_nights"], 2)
				self.assertAlmostEqual(self.total(res), before - 2 * one, delta=0.05)
				lines = self.assert_bill_is_the_total(res)
				a = [flt(r.amount) for r in lines]
				self.assertEqual(len(a), 4)
				self.assertAlmostEqual(a[2], a[0] * 2 / 3, places=4)
				self.assertAlmostEqual(a[1], a[0], places=4)

	def test_more_nights_keep_the_number(self):
		for whole in (False, True):
			with self.subTest(whole=whole):
				res = self.book(first=d(4), last=d(6), adults=3, meal_guests=2)
				if whole:
					self.whole(res)
				doc = self.fresh(res)
				doc.check_out_date = d(7)
				doc.save()
				meals = {round(flt(r.meal_amount), 4) for r in self.fresh(res).night_rates}
				self.assertEqual(len(meals), 1, meals)

	def test_refusals(self):
		res = self.book(first=d(4), last=d(6))
		for n, say in ((3, "more"), (-1, "zero or more")):
			with self.assertRaisesRegex(frappe.ValidationError, say):
				extra_bed.guests_preview(res.name, 2, 0, n)

	def test_the_screen_is_told_who_eats(self):
		res = self.book(first=d(4), last=d(6), adults=3, meal_guests=2)
		s = extra_bed.state(self.fresh(res))
		self.assertEqual((s["meals"], s["meal_plan"]), (2, self.cp))
		self.assertEqual([p["name"] for p in s["meal_plans"]], [self.cp])
		self.assertEqual(extra_bed.state(self.book(first=d(7), last=d(8)))["meals"], 2)
		self.assertEqual(extra_bed.state(self.book(first=d(9), last=d(10), meal_plan=self.ep))["meals"], 0)


class TestOddCases(MealGuestsCase):
	"""However the stay was priced and whenever the number changes: the booked
	total, the nights and the bill agree."""

	def meal_lines(self, res):
		return {str(r.posting_date): flt(r.amount) for r in frappe.get_all(
			"Folio Charge", filters={"reservation": res.name, "charge_type": "Meal Plan"},
			fields=["posting_date", "amount"])}

	def voucher(self):
		name = frappe.db.get_value("Discount Voucher", {"property": PROP_A, "voucher_code": "UTMEAL10"})
		return name or frappe.get_doc({
			"doctype": "Discount Voucher", "property": PROP_A, "voucher_code": "UTMEAL10",
			"discount_type": "Percent", "value": 10}).insert(ignore_permissions=True).name

	def sold(self, how, **kw):
		"""One stay of four nights from two days ago, its price set by `how`."""
		if how == "voucher":
			kw["voucher"] = self.voucher()
		res = self.book(first=d(-2), last=d(2), **kw)
		if how == "typed":
			typed = [{"date": d(n), "price": 900} for n in (-2, -1, 0, 1)]
			api.set_stay_prices(res.name, typed, api.stay_prices_preview(res.name, typed)["new_amount"])
		if how == "whole":
			frappe.db.set_value("Reservation", res.name, "auto_price", 0)
		if how == "ota":
			from kamra.channel_manager import lock_channel_rates
			doc = self.fresh(res)
			doc.auto_price, doc.amount_after_tax = 0, 8000
			lock_channel_rates(doc, 8000)
			doc.save()
		return res

	def test_total_nights_and_bill_agree_however_it_was_sold(self):
		per = flt(self.book(first=d(20), last=d(21)).night_rates[0].meal_amount) / 2
		for how in ("card", "typed", "voucher", "whole", "ota"):
			for billed in (0, 2):
				for path in ((3, 2), (3, 1), (2, 1), (3, 0), (3, 3), (2, 0)):
					with self.subTest(how=how, billed=billed, path=path):
						res = self.sold(how)
						frappe.db.set_value("Reservation", res.name, "status", "Checked In")
						for n in (d(-2), d(-1))[:billed]:
							post_room_night(self.fresh(res), n)
						was = [flt(r.meal_amount) for r in self.fresh(res).night_rates]
						adults, eat = path
						self.change(res, adults, meals=eat)
						now = self.fresh(res)
						got = [flt(r.meal_amount) for r in sorted(now.night_rates, key=lambda r: str(r.stay_date))]
						want = [w if i < billed else max(0, w + (eat - 2) * per) for i, w in enumerate(was)]
						for a, b in zip(got, want, strict=True):
							self.assertAlmostEqual(a, b, places=4)
						self.bill(res)
						folio = frappe.get_doc("Folio", {"reservation": res.name, "folio_type": "Guest"})
						# a voucher's share of the meals carries no tax on the bill, with
						# or without this number: only its room part comes to the total
						slack = 0.1 * sum(got) * 0.05 * 1.1 if how == "voucher" else 0
						self.assertAlmostEqual(flt(folio.grand_total), flt(now.amount_after_tax), delta=1.01 + slack)
						frappe.db.set_value("Reservation", res.name, "status", "Checked Out")
						self.rooms = iter([res.room, *self.rooms])

	def test_no_room_only_plan_mid_stay(self):
		"""The hotel sells no plan at 0: breakfast taken off leaves no plan, and
		the nights already billed keep theirs."""
		frappe.db.set_value("Meal Plan", self.ep, "disabled", 1)
		for whole in (False, True):
			with self.subTest(whole=whole):
				res = self.book(first=d(-2), last=d(2), status="Checked In")
				for n in (d(-2), d(-1)):
					post_room_night(self.fresh(res), n)
				if whole:
					frappe.db.set_value("Reservation", res.name, "auto_price", 0)
				self.change(res, 2, meals=0)
				self.assertFalse(self.fresh(res).meal_plan)
				self.assertEqual(len(self.assert_bill_is_the_total(res)), 2)

	def test_a_free_breakfast_plan_is_not_room_only(self):
		self.plan("MAP", "Half board, on the house", 0, 0)
		res = self.book(first=d(4), last=d(6))
		self.change(res, 2, meals=0)
		self.assertEqual(self.fresh(res).meal_plan, self.ep)

	def test_breakfast_from_tonight_on(self):
		for whole in (False, True):
			with self.subTest(whole=whole):
				res = self.book(first=d(-2), last=d(2), status="Checked In", meal_plan=self.ep)
				for n in (d(-2), d(-1)):
					post_room_night(self.fresh(res), n)
				if whole:
					frappe.db.set_value("Reservation", res.name, "auto_price", 0)
				before = self.total(res)
				self.change(res, 2, meals=1)
				self.assertAlmostEqual(self.total(res), before + 2 * self.one(res), delta=0.05)
				self.assertEqual(len(self.assert_bill_is_the_total(res)), 2)

	def test_another_plan_for_the_same_number(self):
		full = self.plan("AP", "Full Board", 3 * MEAL, 3 * KID)
		res = self.book(first=d(4), last=d(6), adults=3, meal_guests=2)
		seen = extra_bed.guests_preview(res.name, 3, 0, 2, full)
		extra_bed.set_guests(res.name, 3, 0, 0, seen["new_amount"], 2, full)
		now = self.fresh(res)
		self.assertEqual((now.meal_plan, now.meal_guests), (full, 2))
		self.assertAlmostEqual(seen["difference"], 2 * 2 * 2 * self.one(res), delta=0.05)
		with self.assertRaisesRegex(frappe.ValidationError, "meal plan of this property"):
			extra_bed.guests_preview(res.name, 3, 0, 2, self.ep)

	def test_a_later_price_moves_only_the_added_breakfast(self):
		res = self.book(first=d(4), last=d(6))
		frappe.db.set_value("Meal Plan", self.cp, "price_per_adult", 2 * MEAL)
		frappe.clear_document_cache("Meal Plan", self.cp)
		self.change(res, 3, meals=3)
		api.check_in(res.name) if str(res.check_in_date) == TODAY else None
		self.assert_bill_is_the_total(res)

	def test_more_eaters_than_guests_is_everyone(self):
		"""A quote asked for 5 breakfasts for 2 guests prices what is saved: 2."""
		def meals(**kw):
			return api.get_quote(PROP_A, self.rt, d(4), d(5), meal_plan=self.cp, **kw)["meal_total"]
		self.assertAlmostEqual(meals(adults=2, meal_guests=5), meals(adults=2), places=6)
		self.assertAlmostEqual(meals(adults=2, children=1, meal_guests=-3), meals(adults=2, children=1), places=6)

	def test_guests_leaving_settle_the_number(self):
		res = self.book(first=d(4), last=d(6), adults=3, meal_guests=2)
		self.change(res, 2)
		self.assertEqual(self.fresh(res).meal_guests, 0)  # both who are left eat
		res = self.book(first=d(7), last=d(9), adults=3, meal_guests=1)
		self.change(res, 2)
		self.assertEqual(self.fresh(res).meal_guests, 1)

	def test_dates_and_room_type_keep_the_number(self):
		other = make_room_type(PROP_A, "XC", base_price=1500)
		frappe.db.set_value("Room Type", other, {"adults_capacity": 3, "base_occupancy": 2, "extra_adult_price": 250})
		frappe.clear_document_cache("Room Type", other)
		res = self.book(first=d(4), last=d(6), adults=3, meal_guests=2)
		per = flt(res.night_rates[0].meal_amount)
		doc = self.fresh(res)
		doc.check_in_date, doc.check_out_date = d(10), d(13)
		doc.save()
		doc = self.fresh(res)
		doc.room_type, doc.room = other, None
		doc.save()
		now = self.fresh(res)
		self.assertEqual(now.meal_guests, 2)
		self.assertEqual([round(flt(r.meal_amount), 4) for r in now.night_rates], [round(per, 4)] * 3)

	def test_a_waitlisted_booking_keeps_the_number(self):
		out = api.create_booking(PROP_A, self.rt, d(4), d(6), guest_name="Wait Two", adults=3,
		                         meal_plan=self.cp, waitlist=1, stay_details={"meal_guests": 2})
		self.assertEqual(frappe.db.get_value("Reservation", out["reservation"], "meal_guests"), 2)

	def test_a_request_from_the_browser_sends_text(self):
		res = self.book(first=d(4), last=d(6))
		seen = extra_bed.guests_preview(res.name, "3", "0", "2")
		extra_bed.set_guests(res.name, "3", "0", "0", str(seen["new_amount"]), "2")
		self.assertEqual(self.fresh(res).meal_guests, 2)
		self.assertEqual(extra_bed.guests_preview(res.name, 3, 0, "")["difference"], 0)


class TestGermanSplit(MealGuestsCase):
	"""Breakfast taxed at two rates on one line (70% at 7%, 30% at 19%)."""
	PROP = {"rates_include_tax": 1}

	def test_a_change_mid_stay_keeps_total_and_bill_equal(self):
		frappe.db.set_value("Meal Plan", self.cp, "tax_split", '[{"share":70,"rate":5},{"share":30,"rate":18}]')
		frappe.clear_document_cache("Meal Plan", self.cp)
		for whole in (False, True):
			for adults, eat in ((3, 1), (3, 3), (2, 1)):
				with self.subTest(whole=whole, adults=adults, eat=eat):
					res = self.book(first=d(-2), last=d(2), status="Checked In")
					for n in (d(-2), d(-1)):
						post_room_night(self.fresh(res), n)
					if whole:
						frappe.db.set_value("Reservation", res.name, "auto_price", 0)
					self.change(res, adults, meals=eat)
					self.bill(res)
					folio = frappe.get_doc("Folio", {"reservation": res.name})
					self.assertAlmostEqual(sum(flt(c.total) for c in folio.charges), self.total(res), delta=0.06)


class CurrencyBase:
	"""To the smallest unit the currency keeps: the quote, the booking, the bill."""
	currency: str
	room: float
	extra: float
	meal: float
	digits: int

	def setUp(self):
		self.PROP = {"currency": self.currency, "rates_include_tax": 1}
		super().setUp()
		frappe.db.set_value("Room Type", self.rt, {"base_price": self.room, "extra_adult_price": self.extra})
		frappe.clear_document_cache("Room Type", self.rt)
		frappe.db.set_value("Meal Plan", self.cp, "price_per_adult", self.meal)
		frappe.clear_document_cache("Meal Plan", self.cp)

	def test_two_of_three_eat(self):
		nights = [{"date": n, "price": self.room} for n in (TODAY, d(1))]
		want = round(2 * (self.room + self.extra + 2 * self.meal), self.digits)
		q = api.get_quote(PROP_A, self.rt, TODAY, d(2), 3, 0, meal_plan=self.cp, night_prices=nights, meal_guests=2)
		self.assertAlmostEqual(q["amount_after_tax"], want, places=6)
		new = api.create_booking(PROP_A, self.rt, TODAY, d(2), guest_name="Currency", adults=3, room=self.r1,
		                         meal_plan=self.cp, night_prices=nights, stay_details={"meal_guests": 2})["reservation"]
		later = api.create_booking(PROP_A, self.rt, TODAY, d(2), guest_name="Currency later", adults=2, room=self.r2,
		                           meal_plan=self.cp, night_prices=nights)["reservation"]
		self.change(frappe._dict(name=later), 3, meals=2)
		from kamra.folio import post_remaining_nights
		for name in (new, later):
			with self.subTest(name=name):
				self.assertAlmostEqual(self.total(frappe._dict(name=name)), want, places=6)
				api.check_in(name)
				post_remaining_nights(frappe.get_doc("Reservation", name))
				out = api.folio_invoice(frappe.db.get_value("Folio", {"reservation": name}))
				self.assertAlmostEqual(sum(flt(r["total"]) for r in out["lines"]), want, places=self.digits)
				meals = [r for r in out["lines"] if r["charge_type"] == "Meal Plan"]
				self.assertAlmostEqual(sum(flt(r["total"]) for r in meals), 4 * self.meal, places=self.digits)


class TestCurrencyUGX(CurrencyBase, MealGuestsCase):
	currency, room, extra, meal, digits = "UGX", 330001, 125001, 15001, 0


class TestCurrencyUSD(CurrencyBase, MealGuestsCase):
	currency, room, extra, meal, digits = "USD", 99.99, 24.95, 12.35, 2


class TestCurrencyKWD(CurrencyBase, MealGuestsCase):
	currency, room, extra, meal, digits = "KWD", 33.33, 7.255, 1.755, 3


INSIDE = {"rates_include_tax": 1, "rates_include_levy": 1, "room_levy_percent": 10,
          "room_levy_taxable": 1, "levy_room_only": 0}


class TestNewBookingLevyInside(TestNewBooking):
	PROP = INSIDE


class TestChangeGuestsLevyInside(TestChangeGuests):
	"""Tax and service inside every price, as at the hotel."""
	PROP = INSIDE

	def test_the_guest_pays_exactly_the_price_set(self):
		res = self.book(first=d(4), last=d(5))
		self.assertAlmostEqual(self.change(res, 3, beds=1)["difference"], self.EXTRA + MEAL, delta=1.01)
		self.assertAlmostEqual(self.change(res, 3, beds=1, meals=2)["difference"], -MEAL, delta=1.01)


class TestOddCasesLevyInside(TestOddCases):
	PROP = INSIDE


del MealGuestsCase
