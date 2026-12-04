"""A stay marked exempt from the room levy (#775) is quoted without it, so
the bill must not post it either - and neither a later re-price nor an online
agency's price may take it out a second time."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, nowdate

from kamra.api import create_booking, get_quote
from kamra.folio import post_room_night
from kamra.tests.audit_fixtures import bill_rounding

# (country, currency, room price): 0, 2 and 3 decimals
HOTELS = (
	("Indonesia", "IDR", 330000),
	("Japan", "JPY", 11000),
	("India", "INR", 3000),
	("Kuwait", "KWD", 45.125),
)
# (rates include tax, rates include the levy)
SETTINGS = ((1, 1), (1, 0), (0, 0), (0, 1))
LEVY = 10
# an online agency's total for two nights
AGENCY = {"IDR": 750000, "JPY": 25000, "INR": 6800, "KWD": 102.5}
# a fixed levy (city tax) per night or per person
CITY_TAX = {"IDR": 5000, "JPY": 200, "INR": 150, "KWD": 0.5}


class TestLevyExempt(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"

	def day(self, i):
		return str(add_days(nowdate(), 10 + i))

	def hotel(self, country="Indonesia", currency="IDR", room=330000, tax_in=1, levy_in=1):
		prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST EXEMPT " + frappe.generate_hash(length=8),
			"country": country, "currency": currency,
			"rates_include_tax": tax_in, "rates_include_levy": levy_in,
			"room_levy_percent": LEVY, "room_levy_taxable": 1}).insert(ignore_permissions=True).name
		rt = frappe.get_doc({"doctype": "Room Type", "property": prop, "room_type_code": "STD",
			"room_type_name": "Standard", "base_price": room, "tax_percent": 10,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": prop, "room_type": rt,
			"room_number": "101"}).insert(ignore_permissions=True)
		return prop, rt

	def fixed_levy(self, prop, currency, basis, **more):
		frappe.db.set_value("Property", prop, {"room_levy_basis": basis,
			"room_levy_amount": CITY_TAX[currency], **more})
		frappe.clear_document_cache("Property", prop)

	def book(self, prop, rt, nights=2, adults=2, **kw):
		name = create_booking(prop, rt, self.day(0), self.day(nights), "Exempt Guest",
		                      adults=adults, **kw)["reservation"]
		return frappe.get_doc("Reservation", name)

	def agency(self, prop, rt, total, exempt):
		return self.book(prop, rt, levy_exempt=exempt, booked_via="Booking.com",
		                 ota_total=total)

	def night_rates(self, res):
		return [flt(r.rate) for r in frappe.get_doc("Reservation", res.name).night_rates]

	def post(self, res, *nights):
		for i in nights:
			post_room_night(frappe.get_doc("Reservation", res.name), self.day(i))

	def change(self, res, **values):
		doc = frappe.get_doc("Reservation", res.name)
		doc.update(values)
		doc.save(ignore_permissions=True)

	def bill(self, res):
		"""(everything billed, how many levy lines)"""
		lines = frappe.get_all("Folio Charge", filters={"reservation": res.name},
		                       fields=["charge_type", "total"])
		return (sum(flt(r.total) for r in lines) + bill_rounding(reservation=res.name),
		        sum(1 for r in lines if r.charge_type == "Room Levy"))

	def booked_total(self, res):
		return flt(frappe.db.get_value("Reservation", res.name, "amount_after_tax"))

	def test_the_bill_of_an_exempt_stay_is_its_quote(self):
		for country, currency, room in HOTELS:
			for tax_in, levy_in in SETTINGS:
				with self.subTest(currency=currency, tax_in=tax_in, levy_in=levy_in):
					prop, rt = self.hotel(country, currency, room, tax_in, levy_in)
					quoted = get_quote(prop, rt, self.day(0), self.day(2), adults=2,
					                   levy_exempt=1)["amount_after_tax"]
					res = self.book(prop, rt, levy_exempt=1)
					self.post(res, 0, 1)
					billed, levy_lines = self.bill(res)
					self.assertEqual(levy_lines, 0)
					self.assertAlmostEqual(billed, quoted, delta=0.022)
					self.assertAlmostEqual(billed, self.booked_total(res), delta=0.022)

	def test_a_stay_that_is_not_exempt_still_pays_it(self):
		prop, rt = self.hotel()
		res = self.book(prop, rt)
		self.post(res, 0, 1)
		billed, levy_lines = self.bill(res)
		self.assertEqual(levy_lines, 2)
		self.assertAlmostEqual(billed, 660000, delta=0.022)

	def test_the_levy_comes_out_of_a_typed_price_too(self):
		prop, rt = self.hotel()
		prices = [{"date": self.day(i), "price": 220000} for i in (0, 1)]
		res = self.book(prop, rt, levy_exempt=1, night_prices=prices)
		self.post(res, 0, 1)
		billed, levy_lines = self.bill(res)
		self.assertEqual(levy_lines, 0)
		self.assertAlmostEqual(billed, 400000, delta=0.022)  # 220000 / 1.1, twice
		self.assertAlmostEqual(billed, self.booked_total(res), delta=0.022)

	def test_extending_after_a_night_is_billed(self):
		for tax_in, levy_in in SETTINGS:
			with self.subTest(tax_in=tax_in, levy_in=levy_in):
				prop, rt = self.hotel(tax_in=tax_in, levy_in=levy_in)
				res = self.book(prop, rt, levy_exempt=1)
				self.post(res, 0)
				self.change(res, check_out_date=self.day(3))
				self.post(res, 1, 2)
				billed, levy_lines = self.bill(res)
				self.assertEqual(levy_lines, 0)
				self.assertAlmostEqual(self.booked_total(res), billed, delta=0.033)

	def test_ticked_after_a_night_was_billed(self):
		"""The levy already on the bill stays in the booking's total."""
		fixed = {"room_levy_basis": "Per night", "room_levy_amount": 5000}
		for levy_in, basis in ((1, {}), (0, {}), (0, fixed)):
			with self.subTest(levy_in=levy_in, fixed=bool(basis)):
				prop, rt = self.hotel(levy_in=levy_in)
				if basis:
					frappe.db.set_value("Property", prop, basis)
					frappe.clear_document_cache("Property", prop)
				res = self.book(prop, rt)
				self.post(res, 0)
				self.change(res, levy_exempt=1)
				self.post(res, 1)
				billed, levy_lines = self.bill(res)
				self.assertEqual(levy_lines, 1)
				self.assertAlmostEqual(self.booked_total(res), billed, delta=0.022)

	def test_unticked_after_a_night_was_billed(self):
		for levy_in in (1, 0):
			with self.subTest(levy_in=levy_in):
				prop, rt = self.hotel(levy_in=levy_in)
				res = self.book(prop, rt, levy_exempt=1)
				self.post(res, 0)
				self.change(res, levy_exempt=0)
				self.post(res, 1)
				billed, levy_lines = self.bill(res)
				self.assertEqual(levy_lines, 1)
				self.assertAlmostEqual(self.booked_total(res), billed, delta=0.022)

	def test_an_online_agency_price_is_billed_in_full(self):
		for tax_in, levy_in in SETTINGS:
			with self.subTest(tax_in=tax_in, levy_in=levy_in):
				prop, rt = self.hotel(tax_in=tax_in, levy_in=levy_in)
				res = self.book(prop, rt, levy_exempt=1, booked_via="Booking.com",
				                ota_total=750000)
				self.post(res, 0, 1)
				billed, levy_lines = self.bill(res)
				self.assertEqual(levy_lines, 0)
				self.assertAlmostEqual(billed, 750000, delta=0.022)
				self.assertAlmostEqual(self.booked_total(res), 750000, delta=0.022)

	def test_the_box_changed_later_on_an_agency_booking(self):
		"""It bills what a booking made that way bills. With the levy inside the
		rates, that is the agency's total either way."""
		for country, currency, room in HOTELS:
			total = AGENCY[currency]
			for tax_in, levy_in, levy_taxed in ((1, 1, 1), (1, 1, 0), (0, 1, 1),
			                                    (1, 0, 1), (0, 0, 1)):
				for ticked in (1, 0):
					with self.subTest(currency=currency, tax_in=tax_in, levy_in=levy_in,
					                  levy_taxed=levy_taxed, ticked=ticked):
						bills = []
						for booked_as in (ticked, 1 - ticked):
							prop, rt = self.hotel(country, currency, room, tax_in, levy_in)
							frappe.db.set_value("Property", prop, "room_levy_taxable", levy_taxed)
							frappe.clear_document_cache("Property", prop)
							res = self.agency(prop, rt, total, booked_as)
							if booked_as != ticked:
								self.change(res, levy_exempt=ticked)
							self.post(res, 0, 1)
							billed, levy_lines = self.bill(res)
							self.assertEqual(levy_lines, 0 if ticked else 2)
							self.assertAlmostEqual(self.booked_total(res), total, delta=0.0015)
							bills.append(billed)
						self.assertAlmostEqual(bills[1], bills[0], delta=0.0015)
						if levy_in:
							self.assertAlmostEqual(bills[1], total, delta=0.0015)

	def test_the_box_changed_on_an_agency_booking_with_a_night_billed(self):
		for ticked in (1, 0):
			with self.subTest(ticked=ticked):
				prop, rt = self.hotel()
				res = self.agency(prop, rt, 750000, 1 - ticked)
				self.post(res, 0)
				self.change(res, levy_exempt=ticked)
				self.post(res, 1)
				billed, levy_lines = self.bill(res)
				self.assertEqual(levy_lines, 1)
				self.assertAlmostEqual(billed, 750000, delta=0.022)
				self.assertAlmostEqual(self.booked_total(res), 750000, delta=0.022)

	def test_the_box_ticked_and_unticked_leaves_an_agency_booking_as_it_was(self):
		prop, rt = self.hotel()
		res = self.agency(prop, rt, 750000, 0)
		before = self.night_rates(res)
		self.change(res, special_requests="Late arrival")
		self.assertEqual(self.night_rates(res), before)
		self.change(res, levy_exempt=1)
		self.change(res, levy_exempt=0)
		for rate, was in zip(self.night_rates(res), before, strict=True):
			self.assertAlmostEqual(rate, was, delta=0.0001)

	def test_unticked_after_a_night_was_billed_with_a_fixed_levy(self):
		"""The night billed without the city tax stays without it, in the total too."""
		for country, currency, room in HOTELS:
			for basis in ("Per night", "Per person per night"):
				for cap in (0, 2):  # nights the city taxes
					with self.subTest(currency=currency, basis=basis, cap=cap):
						prop, rt = self.hotel(country, currency, room, 1, 0)
						self.fixed_levy(prop, currency, basis, room_levy_max_nights=cap)
						res = self.book(prop, rt, nights=3, levy_exempt=1)
						self.post(res, 0)
						self.change(res, levy_exempt=0)
						self.post(res, 1, 2)
						billed, levy_lines = self.bill(res)
						self.assertEqual(levy_lines, 1 if cap else 2)
						self.assertAlmostEqual(self.booked_total(res), billed, delta=0.022)

	def test_the_party_changes_after_a_night_was_billed(self):
		"""A per-person city tax already billed stays as billed, in the total too."""
		for country, currency, room in HOTELS:
			for cap in (0, 2):
				for was, now in ((2, 1), (1, 2)):
					with self.subTest(currency=currency, cap=cap, was=was, now=now):
						prop, rt = self.hotel(country, currency, room, 1, 0)
						self.fixed_levy(prop, currency, "Per person per night",
						                room_levy_max_nights=cap)
						res = self.book(prop, rt, nights=3, adults=was)
						self.post(res, 0)
						self.change(res, adults=now)
						self.post(res, 1, 2)
						billed, levy_lines = self.bill(res)
						self.assertEqual(levy_lines, cap or 3)
						self.assertAlmostEqual(self.booked_total(res), billed, delta=0.022)
