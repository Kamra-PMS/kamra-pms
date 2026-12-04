"""A room move with "Keep current price": a later change of dates keeps that
price for the nights already booked, and only the added nights are priced by the
new room's rate card."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, nowdate

from kamra import api
from kamra.folio import open_folio, post_remaining_nights, post_room_night

# (country, currency, booked room, better room, suite): 0, 2 and 3 decimals
HOTELS = (
	("Japan", "JPY", 11000, 15000, 22000),
	("India", "INR", 3000, 4500, 6000),
	("Indonesia", "IDR", 330000, 389000, 500000),
	("Kuwait", "KWD", 30.0, 45.0, 60.0),
)
# how the property prices its rooms, levies included
SETTINGS = (
	{},
	{"rates_include_tax": 1},
	{"room_levy_percent": 10, "room_levy_taxable": 1},
	{"rates_include_tax": 1, "rates_include_levy": 1, "room_levy_percent": 10,
	 "room_levy_taxable": 1},
)
STANDARD, DELUXE, SUITE = 3000.0, 4500.0, 6000.0


class TestMoveKeepsPrice(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		self.ci = str(add_days(nowdate(), 5))
		self.hotel()

	def hotel(self, prices=(STANDARD, DELUXE, SUITE), **fields):
		self.prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST KEEP " + frappe.generate_hash(length=8), **fields}
		).insert(ignore_permissions=True).name
		self.types, self.rooms = {}, {}
		for code, price, numbers in zip(("STD", "DLX", "STE"), prices,
		                                (("101", "102"), ("201", "202"), ("301",))):
			rt = frappe.get_doc({"doctype": "Room Type", "property": self.prop,
				"room_type_code": code, "room_type_name": code, "base_price": price,
				"tax_percent": 10, "adults_capacity": 2}).insert(ignore_permissions=True).name
			self.types[code] = rt
			for n in numbers:
				self.rooms[n] = frappe.get_doc({"doctype": "Room", "property": self.prop,
					"room_type": rt, "room_number": n, "housekeeping_status": "Clean"}
				).insert(ignore_permissions=True).name

	def day(self, n):
		return str(add_days(self.ci, n))

	def book(self, nights=3, **kw):
		return api.create_booking(self.prop, self.types["STD"], self.ci, self.day(nights),
		                          "Moved Guest", adults=2, **kw)["reservation"]

	def total(self, res):
		return flt(frappe.db.get_value("Reservation", res, "amount_after_tax"))

	def move(self, res, room, mode="source", **kw):
		api.move_reservation(res, self.rooms[room], reason="test", confirm_price=1,
		                     rate_mode=mode, **kw)

	def stay(self, res, nights):
		"""New check-out: what the preview says, then what is saved."""
		shown = api.amend_stay_preview(res, self.ci, self.day(nights))["new_amount"]
		api.amend_stay(res, self.ci, self.day(nights), confirm_price=1)
		self.assertAlmostEqual(self.total(res), shown, delta=0.011)
		return self.total(res)

	def rates(self, res):
		"""Each night's locked room rate, in date order."""
		doc = frappe.get_doc("Reservation", res)
		return [flt(n.rate, 3) for n in
		        sorted(doc.night_rates, key=lambda n: str(n.stay_date))]

	def change(self, res, **fields):
		doc = frappe.get_doc("Reservation", res)
		doc.update(fields)
		doc.save()

	def bill(self, res):
		"""The whole stay on the folio, as check-out posts it."""
		doc = frappe.get_doc("Reservation", res)
		post_remaining_nights(doc)
		return flt(frappe.db.get_value(
			"Folio", {"reservation": res, "folio_type": "Guest"}, "balance"))

	def test_extending_keeps_the_nights_already_booked(self):
		res = self.book()
		booked, total = self.rates(res), self.total(res)
		self.move(res, "201")
		self.assertAlmostEqual(self.total(res), total, delta=0.011)
		longer = self.stay(res, 4)
		self.assertEqual(self.rates(res)[:3], booked)
		self.assertAlmostEqual(self.rates(res)[3], DELUXE, delta=0.011)
		self.assertAlmostEqual(longer, self.bill(res), delta=0.011)

	def test_a_second_extension_keeps_them_too(self):
		res = self.book(2)
		booked = self.rates(res)
		self.move(res, "201")
		self.stay(res, 3)
		self.stay(res, 4)
		self.assertEqual(self.rates(res)[:2], booked)
		self.assertEqual(self.rates(res)[2:], [DELUXE, DELUXE])

	def test_shortening_keeps_the_price(self):
		res = self.book()
		total = self.total(res)
		self.move(res, "201")
		self.assertAlmostEqual(self.stay(res, 2), total * 2 / 3, delta=0.011)

	def test_a_meal_plan_change_keeps_the_room_price(self):
		meals = frappe.get_doc({"doctype": "Meal Plan", "property": self.prop,
			"meal_plan_name": "Breakfast", "code": "CP", "price_per_adult": 200}
		).insert(ignore_permissions=True).name
		res = self.book(meal_plan=meals)
		booked = self.rates(res)
		self.move(res, "201")
		self.change(res, meal_plan=None)
		self.assertEqual(self.rates(res), booked)

	def test_a_billed_night_and_the_open_ones_both_keep_it(self):
		res = self.book()
		booked = self.rates(res)
		self.move(res, "201")
		doc = frappe.get_doc("Reservation", res)
		open_folio(doc)
		post_room_night(doc, self.ci)
		longer = self.stay(res, 4)
		self.assertEqual(self.rates(res), [*booked, DELUXE])
		self.assertAlmostEqual(longer, self.bill(res), delta=0.011)

	def test_moving_within_the_new_type_does_not_end_it(self):
		res = self.book()
		booked = self.rates(res)
		self.move(res, "201")
		self.move(res, "202", mode="destination")
		self.stay(res, 4)
		self.assertEqual(self.rates(res), [*booked, DELUXE])

	def test_moving_on_at_the_new_rooms_rate_ends_it(self):
		res = self.book()
		self.move(res, "201")
		self.move(res, "301", mode="destination")
		self.move(res, "202", mode="destination")
		self.stay(res, 4)
		self.assertEqual(self.rates(res), [DELUXE] * 4)

	def test_a_new_agreed_rate_ends_it(self):
		res = self.book()
		self.move(res, "201")
		self.move(res, "301", mode="custom", agreed_rate=5000)
		self.stay(res, 4)
		self.assertEqual(len(set(self.rates(res))), 1)

	def test_a_price_typed_for_a_night_still_wins(self):
		res = self.book()
		booked = self.rates(res)
		self.move(res, "201")
		typed = [{"date": self.day(1), "price": 3600}]
		shown = api.stay_prices_preview(res, typed)
		api.set_stay_prices(res, typed, expected_total=shown["new_amount"])
		rates = self.rates(res)
		self.assertEqual([rates[0], rates[2]], [booked[0], booked[2]])
		self.assertNotEqual(rates[1], booked[1])

	def test_a_stay_that_never_moved_re_prices_as_before(self):
		res = self.book()
		frappe.db.set_value("Room Type", self.types["STD"], "base_price", 3600)
		frappe.clear_document_cache("Room Type", self.types["STD"])
		self.stay(res, 4)
		self.assertEqual(self.rates(res), [3600] * 4)

	# the kept price is for what was moved: anything else that changes what is
	# sold is priced as it always was

	def test_a_change_of_party_re_prices_as_before(self):
		res = self.book()
		self.move(res, "201")
		self.change(res, adults=1)
		self.assertEqual(self.rates(res), [DELUXE] * 3)

	def test_once_re_priced_the_kept_price_does_not_come_back(self):
		res = self.book()
		self.move(res, "201")
		self.change(res, room_type=self.types["STE"], room=self.rooms["301"])
		self.change(res, room_type=self.types["DLX"], room=self.rooms["201"])
		self.assertEqual(self.rates(res), [DELUXE] * 3)

	def test_a_discount_plan_applied_later_is_not_ignored(self):
		res = self.book()
		self.move(res, "201")
		plan = frappe.get_doc({"doctype": "Rate Plan", "property": self.prop,
			"rate_plan_name": "Ten Off", "code": "TEN", "modifier_type": "Percent",
			"modifier_value": -10}).insert(ignore_permissions=True).name
		self.change(res, rate_plan=plan)
		self.assertEqual(self.rates(res), [DELUXE * 0.9] * 3)

	def test_pets_leave_the_room_price_alone(self):
		frappe.db.set_value("Property", self.prop, {"pets_allowed": 1, "pet_charge": 500})
		frappe.clear_document_cache("Property", self.prop)
		res = self.book()
		booked, total = self.rates(res), self.total(res)
		self.move(res, "201")
		self.change(res, pets=1)
		self.assertEqual(self.rates(res), booked)
		self.assertGreater(self.total(res), total)

	def test_a_levy_exempt_stay_keeps_the_price_without_the_levy(self):
		self.hotel(room_levy_percent=10, room_levy_taxable=1)
		res = self.book(levy_exempt=1)
		booked, total = self.rates(res), self.total(res)
		self.move(res, "201")
		longer = self.stay(res, 4)
		self.assertEqual(self.rates(res)[:3], booked)
		night = total / 3  # no levy in it
		self.assertAlmostEqual(longer, 3 * night + night * DELUXE / STANDARD, delta=0.011)

	def test_exempting_the_stay_later_keeps_the_room_price(self):
		self.hotel(room_levy_percent=10, room_levy_taxable=1)
		res = self.book()
		booked, total = self.rates(res), self.total(res)
		self.move(res, "201")
		self.change(res, levy_exempt=1)
		self.assertEqual(self.rates(res), booked)
		self.assertAlmostEqual(self.total(res), total / 1.1, delta=0.011)

	def test_any_currency_and_price_setup(self):
		for country, currency, std, dlx, ste in HOTELS:
			for settings in SETTINGS:
				with self.subTest(currency=currency, **settings):
					self.hotel((std, dlx, ste), country=country, currency=currency, **settings)
					res = self.book()
					booked, total = self.rates(res), self.total(res)
					self.move(res, "201")
					self.assertAlmostEqual(self.total(res), total, delta=0.011)
					longer = self.stay(res, 4)
					self.assertEqual(self.rates(res)[:3], booked)
					self.assertGreater(self.rates(res)[3], booked[0])
					self.assertAlmostEqual(longer, self.bill(res), delta=0.011)
