"""A booking priced as a whole (an OTA's "Sold for" total) whose dates change:
the booking says what the folio will bill. A night it gains is priced at that
day's rate and added to the total, after the new price is confirmed; a night it
gives up comes off. The nights it was sold keep the price they were sold at."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, nowdate

from kamra import api
from kamra.api import PriceConfirmationRequired
from kamra.channel_manager import lock_channel_rates
from kamra.folio import post_room_night
from kamra.tests.audit_fixtures import bill_rounding

ROOM = 400000
SOLD = 770000  # what the OTA sold two nights for, everything included
BREAKFAST = 60000
EXTRA = 100000  # an extra guest, per night


class TestWholePriceDates(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		self.day = [str(add_days(nowdate(), i)) for i in range(40)]

	def hotel(self, country="Indonesia", currency="IDR", room=ROOM,
	          tax_in=1, levy_in=1, levy=10, levy_taxed=1, tax=10, **fields):
		prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST WHOLE " + frappe.generate_hash(length=8),
			"country": country, "currency": currency,
			"rates_include_tax": tax_in, "rates_include_levy": levy_in,
			"room_levy_label": "Service charge", "room_levy_percent": levy,
			"room_levy_taxable": levy_taxed, **fields}).insert(ignore_permissions=True).name
		rt = frappe.get_doc({"doctype": "Room Type", "property": prop, "room_type_code": "DLX",
			"room_type_name": "Deluxe", "base_price": room, "tax_percent": tax,
			"adults_capacity": 2, "max_extra_beds": 1}).insert(ignore_permissions=True).name
		for n in ("101", "102", "103"):
			frappe.get_doc({"doctype": "Room", "property": prop, "room_type": rt,
				"room_number": n}).insert(ignore_permissions=True)
		return prop, rt

	def breakfast(self, prop):
		return frappe.get_doc({"doctype": "Meal Plan", "property": prop, "code": "CP",
			"label": "Breakfast Included", "price_per_adult": BREAKFAST,
			"price_per_child": BREAKFAST}).insert(ignore_permissions=True).name

	def sold(self, prop, rt, first=10, nights=2, total=SOLD, **kw):
		"""A booking keyed in from an OTA's email with its "Sold for" total."""
		name = api.create_booking(
			prop, rt, self.day[first], self.day[first + nights], "Ota Guest",
			adults=2, booked_via="Agoda", ota_total=total, **kw)["reservation"]
		return frappe.get_doc("Reservation", name)

	def reload(self, res):
		return frappe.get_doc("Reservation", res.name)

	def billed(self, res):
		"""Post every night of the stay, then add up what the bill holds."""
		res = self.reload(res)
		night = str(res.check_in_date)
		while night < str(res.check_out_date):
			post_room_night(self.reload(res), night)
			night = str(add_days(night, 1))
		return sum(flt(r.total) for r in frappe.get_all(
			"Folio Charge", filters={"reservation": res.name}, fields=["total"])) \
			+ bill_rounding(reservation=res.name)

	def billed_for(self, res):
		"""What the locked nights come to, without posting them."""
		from kamra.pricing import room_displayed_rate
		return sum(float(room_displayed_rate(res.property, r.rate, r.gst_rate))
		           for r in res.night_rates)

	def total(self, res):
		return flt(self.reload(res).amount_after_tax)

	def amend(self, res, first, last):
		return api.amend_stay(res.name, self.day[first], self.day[last], confirm_price=1)

	def test_an_added_night_is_shown_confirmed_and_added_to_the_total(self):
		prop, rt = self.hotel()
		res = self.sold(prop, rt)
		self.assertAlmostEqual(self.billed_for(res), SOLD, delta=0.5)

		preview = api.amend_stay_preview(res.name, self.day[10], self.day[13])
		self.assertTrue(preview["needs_confirmation"])
		self.assertAlmostEqual(preview["current_amount"], SOLD, delta=0.01)
		self.assertAlmostEqual(preview["new_amount"], SOLD + ROOM, delta=0.01)
		self.assertAlmostEqual(preview["difference"], ROOM, delta=0.01)
		self.assertRaises(PriceConfirmationRequired, api.amend_stay,
		                  res.name, self.day[10], self.day[13])

		out = self.amend(res, 10, 13)
		self.assertAlmostEqual(flt(out["amount_after_tax"]), SOLD + ROOM, delta=0.01)
		after = self.reload(res)
		self.assertEqual(after.auto_price, 0)
		rates = {str(r.stay_date): flt(r.rate) for r in after.night_rates}
		self.assertEqual(sorted(rates), self.day[10:13])
		for night in res.night_rates:  # the nights the OTA sold keep their price
			self.assertAlmostEqual(rates[str(night.stay_date)], flt(night.rate), places=4)
		self.assertAlmostEqual(self.billed(res), SOLD + ROOM, delta=0.5)

	def test_the_added_night_keeps_the_price_the_guest_was_told(self):
		prop, rt = self.hotel()
		res = self.sold(prop, rt)
		self.amend(res, 10, 13)
		frappe.db.set_value("Room Type", rt, "base_price", 500000)
		frappe.clear_document_cache("Room Type", rt)
		self.assertAlmostEqual(self.billed(res), SOLD + ROOM, delta=0.5)

	def test_a_night_given_up_comes_off_and_comes_back_as_sold(self):
		prop, rt = self.hotel()
		res = self.sold(prop, rt)
		preview = api.amend_stay_preview(res.name, self.day[10], self.day[11])
		self.assertTrue(preview["needs_confirmation"])
		self.assertAlmostEqual(preview["new_amount"], SOLD / 2, delta=0.01)
		self.amend(res, 10, 11)
		self.assertAlmostEqual(self.total(res), SOLD / 2, delta=0.01)
		# the room's price moves in between: the sold night still comes back as sold
		frappe.db.set_value("Room Type", rt, "base_price", 500000)
		frappe.clear_document_cache("Room Type", rt)
		self.amend(res, 10, 12)
		self.assertAlmostEqual(self.total(res), SOLD, delta=0.01)
		self.assertAlmostEqual(self.billed(res), SOLD, delta=0.5)

	def test_an_earlier_arrival_adds_that_night(self):
		prop, rt = self.hotel()
		res = self.sold(prop, rt)
		preview = api.amend_stay_preview(res.name, self.day[9], self.day[12])
		self.assertAlmostEqual(preview["new_amount"], SOLD + ROOM, delta=0.01)
		self.amend(res, 9, 12)
		self.assertAlmostEqual(self.total(res), SOLD + ROOM, delta=0.01)
		self.assertAlmostEqual(self.billed(res), SOLD + ROOM, delta=0.5)

	def test_moved_dates_swap_the_nights(self):
		prop, rt = self.hotel()
		res = self.sold(prop, rt)
		self.amend(res, 11, 13)  # gives up the first night, gains one
		self.assertAlmostEqual(self.total(res), SOLD / 2 + ROOM, delta=0.01)
		self.assertAlmostEqual(self.billed(res), SOLD / 2 + ROOM, delta=0.5)

	def test_early_check_in_asks_for_the_new_price(self):
		prop, rt = self.hotel()
		res = self.sold(prop, rt, first=1)
		preview = api.amend_stay_preview(res.name, self.day[1], self.day[3], early_arrival=1)
		self.assertTrue(preview["needs_confirmation"])
		self.assertAlmostEqual(preview["new_amount"], SOLD + ROOM, delta=0.01)
		room = self.reload(res).room
		self.assertRaises(PriceConfirmationRequired, api.check_in, res.name,
		                  room=room, early_arrival=1)
		api.check_in(res.name, room=room, early_arrival=1, confirm_price=1)
		after = self.reload(res)
		self.assertEqual((after.status, str(after.check_in_date)), ("Checked In", self.day[0]))
		self.assertAlmostEqual(flt(after.amount_after_tax), SOLD + ROOM, delta=0.01)
		self.assertAlmostEqual(self.billed(res), SOLD + ROOM, delta=0.5)

	def test_the_added_night_has_its_breakfast(self):
		prop, rt = self.hotel()
		res = self.sold(prop, rt, total=870000, meal_plan=self.breakfast(prop))
		self.amend(res, 10, 13)
		expected = 870000 + ROOM + 2 * BREAKFAST
		self.assertAlmostEqual(self.total(res), expected, delta=0.01)
		self.assertAlmostEqual(self.billed(res), expected, delta=0.5)

	def test_the_added_night_has_its_extra_guest(self):
		prop, rt = self.hotel()
		res = self.sold(prop, rt, over_capacity_guests=1, over_capacity_charge=EXTRA,
		                over_capacity_reason="Agreed at the desk")
		before = self.total(res)
		self.amend(res, 10, 13)
		self.assertAlmostEqual(self.total(res), before + ROOM + EXTRA, delta=0.01)
		self.amend(res, 10, 12)
		self.assertAlmostEqual(self.total(res), before, delta=0.01)

	def test_a_night_already_billed_stays_in_the_total(self):
		prop, rt = self.hotel()
		res = self.sold(prop, rt, first=0)
		api.check_in(res.name, room=self.reload(res).room)
		post_room_night(self.reload(res), self.day[0])
		post_room_night(self.reload(res), self.day[1])
		# both sold nights are on the bill: dropping one leaves its line, and its money
		self.amend(res, 0, 1)
		self.assertAlmostEqual(self.total(res), SOLD, delta=0.01)
		self.amend(res, 0, 2)
		self.assertAlmostEqual(self.total(res), SOLD, delta=0.01)

	def test_a_change_that_brings_its_own_total_is_left_alone(self):
		"""A channel's modify sends the whole new price and its nights with it."""
		prop, rt = self.hotel()
		for first, last, total in ((10, 13, 1100000), (11, 13, SOLD)):
			res = self.sold(prop, rt)
			res.check_in_date, res.check_out_date = self.day[first], self.day[last]
			res.amount_after_tax = total
			lock_channel_rates(res, total)
			res.save(ignore_permissions=True)
			self.assertAlmostEqual(self.total(res), total, delta=0.01)
			self.assertAlmostEqual(self.billed(res), total, delta=0.5)

	def test_a_hotel_can_keep_the_total_as_sold(self):
		"""With the setting off, new dates leave a whole-price total alone and
		nothing asks the desk to confirm a new price."""
		prop, rt = self.hotel(whole_price_follows_dates=0)
		res = self.sold(prop, rt)
		preview = api.amend_stay_preview(res.name, self.day[10], self.day[13])
		self.assertFalse(preview["needs_confirmation"])
		out = api.amend_stay(res.name, self.day[10], self.day[13])
		self.assertAlmostEqual(flt(out["amount_after_tax"]), SOLD, delta=0.01)
		self.assertEqual(len(self.reload(res).night_rates), 2)

	def test_a_save_without_a_date_change_keeps_the_total(self):
		prop, rt = self.hotel()
		res = self.sold(prop, rt)
		frappe.db.set_value("Room Type", rt, "base_price", 500000)
		frappe.clear_document_cache("Room Type", rt)
		res = self.reload(res)
		res.special_requests = "High floor"
		res.save(ignore_permissions=True)
		self.assertAlmostEqual(self.total(res), SOLD, delta=0.01)
		self.assertEqual(len(self.reload(res).night_rates), 2)

	def test_the_added_night_is_billed_as_the_folio_priced_it_before(self):
		"""Only the booking total and the question are new: the money billed for an
		added night is what the folio charged for it all along, rate plan included."""
		from kamra.folio import _nightly_room_rate
		prop, rt = self.hotel()
		plan = frappe.get_doc({"doctype": "Rate Plan", "property": prop, "code": "PLUS",
			"rate_plan_name": "Plus a flat amount", "modifier_type": "Amount",
			"modifier_value": 90000}).insert(ignore_permissions=True).name
		res = self.sold(prop, rt, rate_plan=plan)
		unlocked = self.reload(res)
		unlocked.check_out_date = self.day[13]
		fallback = _nightly_room_rate(unlocked, self.day[12])  # nothing locked yet
		self.amend(res, 10, 13)
		added = {str(r.stay_date): flt(r.rate) for r in self.reload(res).night_rates}[self.day[12]]
		self.assertAlmostEqual(added, fallback, places=4)
		self.assertAlmostEqual(self.billed(res), self.total(res), delta=0.5)

	def test_a_booking_shortened_before_this_change_is_not_charged_twice(self):
		prop, rt = self.hotel()
		res = self.sold(prop, rt, nights=3, total=1130000)
		# how it was left before: the departure moved, the total and the three nights stayed
		frappe.db.set_value("Reservation", res.name, "check_out_date", self.day[12])
		preview = api.amend_stay_preview(res.name, self.day[10], self.day[13])
		self.assertAlmostEqual(preview["new_amount"], 1130000, delta=0.01)
		self.amend(res, 10, 13)
		self.assertAlmostEqual(self.total(res), 1130000, delta=0.01)

	def test_a_total_that_is_not_the_sum_of_its_nights_is_left_alone(self):
		prop, rt = self.hotel()
		res = self.sold(prop, rt)
		frappe.db.set_value("Reservation", res.name, "amount_after_tax", 500000)
		for first, last in ((10, 11), (10, 13)):
			preview = api.amend_stay_preview(res.name, self.day[first], self.day[last])
			self.assertFalse(preview["needs_confirmation"])
			self.amend(res, first, last)
			self.assertAlmostEqual(self.total(res), 500000, delta=0.01)

	def test_a_three_decimal_currency_keeps_its_third_decimal(self):
		prop, rt = self.hotel("Kuwait", "KWD", 45.125)
		res = self.sold(prop, rt, total=80.376)
		preview = api.amend_stay_preview(res.name, self.day[10], self.day[13])
		self.assertAlmostEqual(preview["new_amount"], 125.501, delta=0.0005)
		self.amend(res, 10, 13)
		self.assertAlmostEqual(self.total(res), 125.501, delta=0.0005)

	def test_the_booking_page_lists_only_the_nights_of_the_stay(self):
		prop, rt = self.hotel()
		res = self.sold(prop, rt)
		self.amend(res, 11, 13)  # the first night's price is kept for later, not listed
		stay = self.day[11:13]
		detail = api.reservation_detail(res.name)
		self.assertEqual([n["date"] for n in detail["night_rates"]], stay)
		self.assertEqual([n["date"] for n in api.stay_rates(res.name)["nights"]], stay)

	def test_every_currency_and_tax_setting_bills_what_the_booking_says(self):
		hotels = (("Indonesia", "IDR", 389000, 750000), ("Japan", "JPY", 11000, 20000),
		          ("India", "INR", 3000, 5001), ("Kuwait", "KWD", 45.125, 80.375))
		settings = ((1, 1, 10, 1), (1, 1, 10, 0), (1, 0, 10, 1), (0, 1, 10, 1),
		            (0, 0, 10, 1), (1, 0, 0, 1), (0, 0, 0, 1))
		for country, currency, room, sold in hotels:
			for tax_in, levy_in, levy, levy_taxed in settings:
				with self.subTest(currency=currency, tax_in=tax_in, levy_in=levy_in,
				                  levy=levy, levy_taxed=levy_taxed):
					prop, rt = self.hotel(country, currency, room, tax_in, levy_in,
					                      levy, levy_taxed)
					res = self.sold(prop, rt, total=sold)
					# with the levy outside the shown prices, Kamra bills it on top
					# of an OTA total: that gap is there before any date changes
					on_top = 0 if levy_in else sum(
						flt(r.rate) * levy / 100 * (1 + flt(r.gst_rate) / 100)
						for r in res.night_rates)
					night = api.get_quote(prop, rt, self.day[12], self.day[13],
					                      adults=2)["amount_after_tax"]
					self.amend(res, 10, 13)
					self.assertAlmostEqual(self.total(res), sold + night, delta=0.011)
					# a levy added on top is posted in whole cents, a night at a time
					self.assertAlmostEqual(self.billed(res), self.total(res) + on_top,
					                       delta=0.05)

	# a city tax is billed per night on top of an OTA's total: an added night
	# brings its own, up to the most nights the city charges

	def city(self, max_nights=0, **fields):
		prop, rt = self.hotel("Germany", "EUR", 100, tax_in=1, levy_in=0, levy=0,
		                      levy_taxed=0, tax=7, room_levy_basis="Per person per night",
		                      room_levy_amount=3, room_levy_max_nights=max_nights, **fields)
		return prop, rt

	def test_a_city_tax_comes_with_the_added_night(self):
		prop, rt = self.city()
		res = self.sold(prop, rt, total=190)
		self.amend(res, 10, 13)
		self.assertAlmostEqual(self.total(res), 190 + 100 + 6, delta=0.01)
		self.amend(res, 10, 12)
		self.assertAlmostEqual(self.total(res), 190, delta=0.01)
		# never below what the remaining night was sold at
		self.amend(res, 10, 11)
		self.assertAlmostEqual(self.total(res), 95, delta=0.01)
		# both nights gained now bring their city tax, the one night still held
		# from the sale has it on top, as before
		self.amend(res, 10, 13)
		self.assertAlmostEqual(self.total(res), 95 + (95 + 6) + (100 + 6), delta=0.01)
		self.assertAlmostEqual(self.billed(res), self.total(res) + 6, delta=0.05)

	def test_no_city_tax_past_the_most_nights_it_is_charged_for(self):
		prop, rt = self.city(max_nights=2)
		res = self.sold(prop, rt, total=190)
		self.amend(res, 10, 13)
		self.assertAlmostEqual(self.total(res), 190 + 100, delta=0.01)
		self.assertAlmostEqual(self.billed(res), self.total(res) + 2 * 6, delta=0.05)

	def test_a_typed_amount_that_holds_the_city_tax(self):
		"""A total that already is the whole quote stays the whole quote."""
		for max_nights in (0, 2):
			with self.subTest(max_nights=max_nights):
				prop, rt = self.city(max_nights)
				res = api.create_booking(prop, rt, self.day[10], self.day[12], "Typed Guest",
				                         adults=2)["reservation"]
				frappe.db.set_value("Reservation", res, "auto_price", 0)
				res = frappe.get_doc("Reservation", res)
				for last in (14, 11, 12):
					quote = api.get_quote(prop, rt, self.day[10], self.day[last], adults=2)
					self.amend(res, 10, last)
					self.assertAlmostEqual(self.total(res), quote["amount_after_tax"], delta=0.01)
				self.assertAlmostEqual(self.billed(res), self.total(res), delta=0.05)

	def test_a_levy_exempt_stay_gains_no_levy(self):
		prop, rt = self.hotel(levy_in=0)
		res = api.create_booking(prop, rt, self.day[10], self.day[12], "Exempt Guest",
		                         adults=2, levy_exempt=1)["reservation"]
		frappe.db.set_value("Reservation", res, "auto_price", 0)
		res = frappe.get_doc("Reservation", res)
		quote = api.get_quote(prop, rt, self.day[10], self.day[13], adults=2, levy_exempt=1)
		self.amend(res, 10, 13)
		self.assertAlmostEqual(self.total(res), quote["amount_after_tax"], delta=0.02)

	# leaving early shortens the stay and charges the unused nights separately:
	# the booking keeps the nights stayed, and the bill is the charge on top

	def test_leaving_early(self):
		night = SOLD / 2
		# "All Nights" bills the unused night again, without its 10% service charge
		for fee, charge in (("All Nights", night / 1.1), ("None", 0)):
			with self.subTest(fee=fee):
				prop, rt = self.hotel()
				res = self.sold(prop, rt, first=0)
				api.check_in(res.name, room=self.reload(res).room)
				api.early_departure(res.name, "Flight moved", fee=fee)
				self.assertAlmostEqual(self.total(res), night, delta=0.01)
				post_room_night(self.reload(res), self.day[0])
				lines = frappe.get_all("Folio Charge", filters={"reservation": res.name},
				                       fields=["amount", "gst_rate"])
				money = sum(flt(r.amount) * (1 + flt(r.gst_rate) / 100) for r in lines)
				self.assertAlmostEqual(money, night + charge, delta=0.5)
