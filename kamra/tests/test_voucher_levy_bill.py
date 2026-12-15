"""A voucher discount must reach the room levy on the bill, as it does in the quote.

The quote takes a voucher off the room and then charges the levy (service
charge, city tax) on what is left, so a 15% voucher on a 330,000 room with a
10% levy and 10% tax quotes 330,000 x 0.85 = 280,500. The bill used to post
one "Booking discount (voucher)" line for the room alone and the full levy
night by night, so it came to 285,000: the guest paid the quote and check-out
then asked for the 4,500 difference (15% of the levy and its tax).

These tests book through `create_booking`, check the guest in (which opens the
folio) and post every night, then compare the bill with the booked total. A
check-out refuses a balance of 0.01 or more, so the two must agree to the cent.
They run for 0, 2 and 3 decimal currencies, every tax / levy setting and both
kinds of voucher.
"""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, nowdate

from kamra.api import create_booking
from kamra.folio import open_folio, post_room_night, void_charge
from kamra.tests.audit_fixtures import bill_rounding

NIGHTS = 3
# (country, currency, room price, breakfast per adult): 0, 2 and 3 decimals
HOTELS = (
	("Indonesia", "IDR", 330000, 90750),
	("Japan", "JPY", 11000, 2200),
	("India", "INR", 3000, 700),
	("United Arab Emirates", "AED", 300, 45.5),
	("Kuwait", "KWD", 45.125, 12.375),
)
# (rates include tax, rates include the levy, levy %, levy taxable)
SETTINGS = (
	(1, 1, 10, 1),   # the displayed price holds tax and the levy
	(1, 0, 10, 1),
	(0, 0, 10, 1),
	(0, 1, 10, 1),
	(1, 1, 10, 0),   # a levy that is not taxed
	(1, 0, 0, 1),    # no levy: nothing to change
)
# the voucher: (type, value as a share of the room price)
VOUCHERS = (("Percent", 15), ("Percent", 10), ("Amount", 0.15))


def free_short_code():
	"""A random code no property holds: this suite makes hundreds of hotels,
	so two random six-character codes can meet."""
	while True:
		code = frappe.generate_hash(length=6).upper()
		if not frappe.db.exists("Property", {"short_code": code}):
			return code


class TestVoucherLevyBill(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		self.dates = [str(add_days(nowdate(), 10 + i)) for i in range(NIGHTS + 1)]

	def hotel(self, country, currency, room, tax_in, levy_in, levy, levy_taxable, meal=0):
		prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST VOUCHER LEVY " + frappe.generate_hash(length=8),
			"short_code": free_short_code(),
			"country": country, "currency": currency,
			"rates_include_tax": tax_in, "rates_include_levy": levy_in,
			"room_levy_percent": levy, "room_levy_taxable": levy_taxable,
		}).insert(ignore_permissions=True).name
		rt = frappe.get_doc({"doctype": "Room Type", "property": prop, "room_type_code": "STD",
			"room_type_name": "Standard", "base_price": room, "tax_percent": 10,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": prop, "room_type": rt,
			"room_number": "101"}).insert(ignore_permissions=True)
		mp = None
		if meal:
			mp = frappe.get_doc({"doctype": "Meal Plan", "property": prop, "code": "CP",
				"label": "Breakfast", "price_per_adult": meal,
				"price_per_child": 0}).insert(ignore_permissions=True).name
		return prop, rt, mp

	def voucher(self, prop, kind, value, room):
		amount = value if kind == "Percent" else round(room * value, 3)
		return frappe.get_doc({"doctype": "Discount Voucher", "property": prop,
			"voucher_code": "MEMBER", "discount_type": kind, "value": amount,
			"max_uses": 0}).insert(ignore_permissions=True).voucher_code

	def stay(self, prop, rt, mp, code, exempt=0, changed_to=None, billed_first=0):
		"""Book, check the guest in (opens the folio), post every night.
		changed_to: the levy exemption box as it is set after `billed_first` nights."""
		name = create_booking(prop, rt, self.dates[0], self.dates[-1], "Member Guest",
		                      adults=2, meal_plan=mp, voucher_code=code,
		                      levy_exempt=exempt)["reservation"]
		res = frappe.get_doc("Reservation", name)
		open_folio(res)
		for i, night in enumerate(self.dates[:-1]):
			if changed_to is not None and i == billed_first:
				doc = frappe.get_doc("Reservation", name)
				doc.levy_exempt = changed_to
				doc.save(ignore_permissions=True)
			post_room_night(frappe.get_doc("Reservation", name), night)
		res.reload()
		folio = frappe.db.get_value("Folio", {"reservation": name, "folio_type": "Guest"})
		# the booking discount line carries no reservation, so read the folio's lines
		lines = frappe.get_all("Folio Charge", filters={"parent": folio},
		                       fields=["charge_type", "description", "amount", "total"])
		return res, sum(flt(r.total) for r in lines) + bill_rounding(name=folio), lines

	def test_the_bill_equals_the_booked_total_with_a_voucher(self):
		for country, currency, room, meal in HOTELS:
			for tax_in, levy_in, levy, taxable in SETTINGS:
				for kind, value in VOUCHERS:
					with self.subTest(currency=currency, tax_in=tax_in, levy_in=levy_in,
					                  levy=levy, taxable=taxable, voucher=f"{kind} {value}"):
						prop, rt, _mp = self.hotel(country, currency, room, tax_in, levy_in,
						                           levy, taxable)
						res, billed, _lines = self.stay(prop, rt, None,
						                                self.voucher(prop, kind, value, room))
						self.assertGreater(flt(res.discount_amount), 0)
						# a check-out refuses a balance of 0.01 or more; a levy added on top
						# is posted in whole cents a night at a time (as with no voucher)
						delta = 0.011 * NIGHTS if (levy and not levy_in) else 0.009
						self.assertAlmostEqual(billed, flt(res.amount_after_tax), delta=delta)

	def test_the_bill_equals_the_booked_total_with_a_voucher_and_breakfast(self):
		"""The voucher takes its share off the room and the meal plan together;
		only the room's share carries a levy."""
		for country, currency, room, meal in HOTELS:
			for kind, value in VOUCHERS:
				with self.subTest(currency=currency, voucher=f"{kind} {value}"):
					prop, rt, mp = self.hotel(country, currency, room, 1, 1, 10, 1, meal)
					res, billed, _lines = self.stay(prop, rt, mp,
					                                self.voucher(prop, kind, value, room))
					self.assertAlmostEqual(billed, flt(res.amount_after_tax), delta=0.009)

	def test_the_levy_of_a_discounted_room(self):
		"""330,000 with the 10% levy and 10% tax inside, 15% off: the quote and
		the bill are both 280,500 a night, not 285,000 on the bill."""
		prop, rt, _mp = self.hotel("Indonesia", "IDR", 330000, 1, 1, 10, 1)
		res, billed, lines = self.stay(prop, rt, None, self.voucher(prop, "Percent", 15, 330000))
		self.assertAlmostEqual(flt(res.amount_after_tax), 280500 * NIGHTS, delta=0.009)
		self.assertAlmostEqual(billed, 280500 * NIGHTS, delta=0.009,
		                       msg=str([(r.charge_type, r.description, r.amount) for r in lines]))
		self.assertTrue([r for r in lines if r.charge_type == "Discount"
		                 and "levy" in (r.description or "").lower()])

	def test_an_exempt_stay_gets_no_levy_discount(self):
		"""An exempt stay bills no levy, so the voucher has none to take a share of."""
		for country, currency, room, meal in HOTELS:
			for tax_in, levy_in, levy, taxable in SETTINGS:
				for kind, value in VOUCHERS:
					with self.subTest(currency=currency, tax_in=tax_in, levy_in=levy_in,
					                  levy=levy, taxable=taxable, voucher=f"{kind} {value}"):
						prop, rt, _mp = self.hotel(country, currency, room, tax_in, levy_in,
						                           levy, taxable)
						res, billed, lines = self.stay(
							prop, rt, None, self.voucher(prop, kind, value, room), exempt=1)
						self.assertFalse([r for r in lines if "levy" in (r.description or "").lower()])
						self.assertAlmostEqual(billed, flt(res.amount_after_tax), delta=0.009)

	def test_the_exemption_changed_after_check_in(self):
		"""The voucher's share of the levy follows the nights that carry one."""
		for country, currency, room, meal in HOTELS:
			for tax_in, levy_in in ((1, 1), (1, 0)):
				for kind, value in VOUCHERS:
					for ticked in (1, 0):
						for billed_first in (0, 1):
							with self.subTest(currency=currency, levy_in=levy_in, ticked=ticked,
							                  voucher=f"{kind} {value}", billed_first=billed_first):
								prop, rt, mp = self.hotel(country, currency, room, tax_in, levy_in,
								                          10, 1, meal)
								res, billed, _lines = self.stay(
									prop, rt, mp, self.voucher(prop, kind, value, room),
									exempt=1 - ticked, changed_to=ticked, billed_first=billed_first)
								# once a night is billed the booked total is built from figures
								# rounded to 2 decimals, with or without a voucher
								delta = (0.011 * NIGHTS if not levy_in
								         else 0.022 if billed_first else 0.009)
								self.assertAlmostEqual(billed, flt(res.amount_after_tax), delta=delta)

	def test_each_night_with_a_levy_gets_the_voucher_on_it(self):
		"""15% off 330,000: a night is 255,000 without the levy, 280,500 with it,
		whichever side of the billed night the exemption changes."""
		for ticked, levied in ((1, 1), (0, 2)):
			with self.subTest(ticked=ticked):
				prop, rt, _mp = self.hotel("Indonesia", "IDR", 330000, 1, 1, 10, 1)
				res, billed, _lines = self.stay(
					prop, rt, None, self.voucher(prop, "Percent", 15, 330000),
					exempt=1 - ticked, changed_to=ticked, billed_first=1)
				expected = 255000 * NIGHTS + 25500 * levied
				self.assertAlmostEqual(flt(res.amount_after_tax), expected, delta=0.009)
				self.assertAlmostEqual(billed, expected, delta=0.009)

	def test_a_voided_levy_line_is_not_taken_for_an_exemption(self):
		"""The desk voids a night's levy and the stay is saved again with the
		exemption untouched: the total still agrees with the bill."""
		prop, rt, _mp = self.hotel("Indonesia", "IDR", 330000, 1, 1, 10, 1)
		twin = frappe.get_doc({"doctype": "Room Type", "property": prop, "room_type_code": "TWN",
			"room_type_name": "Twin", "base_price": 330000, "tax_percent": 10,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": prop, "room_type": twin,
			"room_number": "201"}).insert(ignore_permissions=True)
		name = create_booking(prop, rt, self.dates[0], self.dates[-1], "Member Guest", adults=2,
		                      voucher_code=self.voucher(prop, "Percent", 15, 330000))["reservation"]
		folio = open_folio(frappe.get_doc("Reservation", name))
		post_room_night(frappe.get_doc("Reservation", name), self.dates[0])
		levy = frappe.db.get_value("Folio Charge", {"parent": folio, "charge_type": "Room Levy"})
		void_charge(folio, levy, "posted by mistake")
		doc = frappe.get_doc("Reservation", name)
		doc.room_type, doc.room = twin, None
		doc.save(ignore_permissions=True)
		for night in self.dates[1:-1]:
			post_room_night(frappe.get_doc("Reservation", name), night)
		billed = sum(flt(r.total) for r in frappe.get_all(
			"Folio Charge", filters={"parent": folio}, fields=["total"])) + bill_rounding(name=folio)
		self.assertAlmostEqual(
			billed, flt(frappe.db.get_value("Reservation", name, "amount_after_tax")), delta=0.009)

	def test_a_fixed_levy_is_not_discounted(self):
		"""A per-person levy is a fixed fee, not a share of the room price: the
		voucher leaves it alone and bill and quote still agree."""
		prop, rt, _mp = self.hotel("Indonesia", "IDR", 330000, 1, 0, 0, 1)
		frappe.db.set_value("Property", prop, {"room_levy_basis": "Per person per night",
		                                        "room_levy_amount": 5000})
		frappe.clear_document_cache("Property", prop)
		res, billed, lines = self.stay(prop, rt, None, self.voucher(prop, "Percent", 15, 330000))
		self.assertAlmostEqual(billed, flt(res.amount_after_tax), delta=0.009)
		self.assertFalse([r for r in lines if r.charge_type == "Discount"
		                  and "levy" in (r.description or "").lower()])

	def test_no_voucher_and_no_levy_post_no_levy_discount(self):
		prop, rt, _mp = self.hotel("Indonesia", "IDR", 330000, 1, 1, 10, 1)
		res, billed, lines = self.stay(prop, rt, None, None)
		self.assertAlmostEqual(billed, flt(res.amount_after_tax), delta=0.009)
		self.assertFalse([r for r in lines if r.charge_type == "Discount"])
		prop, rt, _mp = self.hotel("Indonesia", "IDR", 330000, 1, 0, 0, 1)
		_res, _billed, lines = self.stay(prop, rt, None, self.voucher(prop, "Percent", 15, 330000))
		self.assertFalse([r for r in lines if "levy" in (r.description or "").lower()])

	def test_a_percent_voucher_follows_a_stay_priced_again_after_check_in(self):
		"""#842. The discount lines were posted once, when the folio opened. One
		night is billed, then the guest moves to a dearer room type: 15% of the
		new price is more than the 15% on the bill, and the bill has to follow."""
		for country, currency, room, meal in HOTELS:
			for kind, value in VOUCHERS:
				with self.subTest(currency=currency, voucher=f"{kind} {value}"):
					prop, rt, mp = self.hotel(country, currency, room, 1, 1, 10, 1, meal)
					suite = frappe.get_doc({"doctype": "Room Type", "property": prop,
						"room_type_code": "STE", "room_type_name": "Suite",
						"base_price": room * 2, "tax_percent": 10,
						"adults_capacity": 2}).insert(ignore_permissions=True).name
					frappe.get_doc({"doctype": "Room", "property": prop, "room_type": suite,
						"room_number": "301"}).insert(ignore_permissions=True)
					name = create_booking(prop, rt, self.dates[0], self.dates[-1], "Member Guest",
					                      adults=2, meal_plan=mp,
					                      voucher_code=self.voucher(prop, kind, value, room))["reservation"]
					folio = open_folio(frappe.get_doc("Reservation", name))
					post_room_night(frappe.get_doc("Reservation", name), self.dates[0])
					before = flt(frappe.db.get_value("Reservation", name, "discount_amount"))
					doc = frappe.get_doc("Reservation", name)
					doc.room_type, doc.room = suite, None
					doc.save(ignore_permissions=True)
					for night in self.dates[1:-1]:
						post_room_night(frappe.get_doc("Reservation", name), night)
					doc.reload()
					if kind == "Percent":
						self.assertGreater(flt(doc.discount_amount), before)
					lines = frappe.get_all("Folio Charge", filters={"parent": folio},
					                       fields=["charge_type", "description", "amount", "total"])
					billed = sum(flt(r.total) for r in lines) + bill_rounding(name=folio)
					# the room and meal line(s) carry all of the booking's discount
					self.assertAlmostEqual(
						-sum(flt(r.amount) for r in lines if r.description == "Booking discount (voucher)"),
						flt(doc.discount_amount), delta=0.009)
					# built from figures rounded to 2 decimals once a night is billed.
					# Where the bill is a whole number of the currency that 0.02 can
					# fall either side of a half (JPY: 66,325.49 against 66,325.51)
					delta = 1 if currency in ("IDR", "JPY") else 0.022
					self.assertAlmostEqual(billed, flt(doc.amount_after_tax), delta=delta,
					                       msg=str([(r.charge_type, r.description, r.amount) for r in lines]))

	def test_a_voucher_taken_off_after_check_in_leaves_the_bill(self):
		prop, rt, _mp = self.hotel("Indonesia", "IDR", 330000, 1, 1, 10, 1)
		name = create_booking(prop, rt, self.dates[0], self.dates[-1], "Member Guest", adults=2,
		                      voucher_code=self.voucher(prop, "Percent", 15, 330000))["reservation"]
		folio = open_folio(frappe.get_doc("Reservation", name))
		doc = frappe.get_doc("Reservation", name)
		doc.voucher = None
		doc.save(ignore_permissions=True)
		self.assertEqual(flt(doc.discount_amount), 0)
		for night in self.dates[:-1]:
			post_room_night(frappe.get_doc("Reservation", name), night)
		lines = frappe.get_all("Folio Charge", filters={"parent": folio},
		                       fields=["charge_type", "amount", "total"])
		self.assertAlmostEqual(sum(flt(r.amount) for r in lines if r.charge_type == "Discount"), 0,
		                       delta=0.009)
		self.assertAlmostEqual(sum(flt(r.total) for r in lines) + bill_rounding(name=folio),
		                       330000 * NIGHTS, delta=0.009)
