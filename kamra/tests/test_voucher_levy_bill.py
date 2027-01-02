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

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, nowdate

from kamra.api import create_booking
from kamra.folio import open_folio, post_room_night, sync_voucher_discount, void_charge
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
# the room and the meal plan taxed at two rates: (country, currency, room price,
# breakfast per adult, the plan's own tax split, the hotel's own fields)
TWO_RATES = (
	("India", "INR", 9000, 350, None, {}),  # 18% and 5%
	("Germany", "EUR", 120, 15, None, {}),  # 10% and the country's 70/30 at 7% and 19%
	("Japan", "JPY", 11000, 2200,           # 10% and 60/40 at 5% and 10%
	 '[{"share":60,"rate":5},{"share":40,"rate":10}]', {"gst_rate_low": 10}),
	("Kuwait", "KWD", 45.125, 12.375,       # the meal is the dearer one: 5% and 15%
	 '[{"share":100,"rate":15}]', {"gst_rate_low": 5}),
)
ON_THE_ROOM = "Booking discount (voucher)"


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
		# refreshes for open screens wait for a commit that never comes here, and
		# Frappe looks through all that wait on each save: every booking gets slower
		self.enterContext(patch("frappe.publish_realtime"))
		self.dates = [str(add_days(nowdate(), 10 + i)) for i in range(NIGHTS + 1)]

	def hotel(self, country, currency, room, tax_in, levy_in, levy, levy_taxable, meal=0,
	          split=None, **fields):
		prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST VOUCHER LEVY " + frappe.generate_hash(length=8),
			"short_code": free_short_code(),
			"country": country, "currency": currency,
			"rates_include_tax": tax_in, "rates_include_levy": levy_in,
			"room_levy_percent": levy, "room_levy_taxable": levy_taxable, **fields,
		}).insert(ignore_permissions=True).name
		rt = frappe.get_doc({"doctype": "Room Type", "property": prop, "room_type_code": "STD",
			"room_type_name": "Standard", "base_price": room, "tax_percent": 10,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": prop, "room_type": rt,
			"room_number": "101"}).insert(ignore_permissions=True)
		mp = None
		if meal:
			mp = frappe.get_doc({"doctype": "Meal Plan", "property": prop, "code": "CP",
				"label": "Breakfast", "price_per_adult": meal, "tax_split": split,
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

	# a room and a meal plan taxed at two rates: the voucher is taken off both,
	# each part with its own tax, as the quote does. A booking takes a while, so
	# these go over every setting, country and voucher, not each with each

	def two_rates(self, settings=(0, 0, 0, 1), rates=TWO_RATES):
		"""(name, hotel, room type, meal plan, room price) of a hotel for each row."""
		for country, currency, room, meal, split, fields in rates:
			prop, rt, mp = self.hotel(country, currency, room, *settings, meal, split, **fields)
			yield currency, prop, rt, mp, room

	def checked_in(self, prop, rt, mp, code):
		"""A booking with its folio open and no night billed yet."""
		name = create_booking(prop, rt, self.dates[0], self.dates[-1], "Member Guest", adults=2,
		                      meal_plan=mp, voucher_code=code)["reservation"]
		return name, open_folio(frappe.get_doc("Reservation", name))

	def as_billed_before(self, name, folio):
		"""Put the folio's voucher back to what older versions posted: one line for
		the room and meals, one for the levy, all at the first night's tax."""
		doc = frappe.get_doc("Folio", folio)
		for on_levy in (False, True):
			mine = [c for c in doc.charges if c.charge_type == "Discount"
			        and c.description.startswith(ON_THE_ROOM + " on ") == on_levy]
			if mine:
				mine[0].amount = mine[0].rate = sum(flt(c.amount) for c in mine)
				if not (on_levy and not flt(mine[0].gst_rate)):  # a levy can be untaxed
					mine[0].gst_rate = flt(frappe.db.get_value(
						"Reservation Night Rate", {"parent": name}, "gst_rate", order_by="stay_date"))
				for c in mine[1:]:
					doc.charges.remove(c)
		doc.save(ignore_permissions=True)

	def change(self, name, **fields):
		doc = frappe.get_doc("Reservation", name)
		doc.update(fields)
		doc.save(ignore_permissions=True)

	def bill_rest(self, name, folio):
		"""Post every night not billed yet; (booking, bill total, bill lines)."""
		res = frappe.get_doc("Reservation", name)
		night = str(res.check_in_date)
		while night < str(res.check_out_date):
			post_room_night(frappe.get_doc("Reservation", name), night)
			night = str(add_days(night, 1))
		return res, *self.bill(folio)

	def bill(self, folio):
		lines = frappe.get_all("Folio Charge", filters={"parent": folio}, order_by="idx",
		                       fields=["charge_type", "description", "amount", "gst_rate",
		                               "gst_amount", "total", "tax_split"])
		return sum(flt(r.total) for r in lines) + bill_rounding(name=folio), lines

	def off_room_and_meals(self, lines):
		"""What the bill's voucher lines take off the room and the meals."""
		return -sum(flt(r.amount) for r in lines if r.charge_type == "Discount"
		            and not r.description.startswith(ON_THE_ROOM + " on "))

	def assertBilled(self, res, billed, lines, currency, delta=0.022):
		"""The bill is the booked total, and holds the booking's discount once."""
		# built from figures rounded to 2 decimals once a night is billed; a yen
		# bill is a whole number, so that can fall either side of a half
		self.assertAlmostEqual(
			billed, flt(res.amount_after_tax), delta=1 if currency == "JPY" else delta,
			msg=str([(r.charge_type, r.description, r.amount, r.gst_rate) for r in lines]))
		self.assertAlmostEqual(self.off_room_and_meals(lines), flt(res.discount_amount), delta=0.009)

	def test_a_voucher_on_a_room_and_a_meal_taxed_at_two_rates(self):
		cases = [(settings, room_only) for settings in SETTINGS
		         for room_only in ((1, 0) if settings[2] else (1,))]  # 0: the meals carry the levy too
		for i, (settings, room_only) in enumerate(cases):
			for j in (i, i + 1):
				country, currency, room, meal, split, fields = TWO_RATES[j % len(TWO_RATES)]
				kind, value = VOUCHERS[(i + j) % len(VOUCHERS)]
				with self.subTest(currency=currency, settings=settings, room_only=room_only,
				                  voucher=f"{kind} {value}"):
					prop, rt, mp = self.hotel(country, currency, room, *settings, meal, split,
					                          levy_room_only=room_only, **fields)
					res, billed, _lines = self.stay(prop, rt, mp, self.voucher(prop, kind, value, room))
					self.assertGreater(flt(res.discount_amount), 0)
					# a levy on top is posted in whole cents, for the room and the meals
					_tax_in, levy_in, levy, _taxable = settings
					delta = 0.011 * NIGHTS * 2 if (levy and not levy_in) else 0.009
					self.assertAlmostEqual(billed, flt(res.amount_after_tax), delta=delta)

	def test_each_part_of_the_voucher_has_its_own_tax(self):
		"""India, 3 nights at 9,000 (18%) with breakfast at 700 (5%), 10% off:
		24,300 x 1.18 + 1,890 x 1.05 = 30,658.50, not 30,631.20."""
		prop, rt, mp = self.hotel("India", "INR", 9000, 0, 0, 0, 1, 350)
		name, folio = self.checked_in(prop, rt, mp, self.voucher(prop, "Percent", 10, 9000))
		res, billed, lines = self.bill_rest(name, folio)
		self.assertEqual(
			sorted((flt(r.amount), flt(r.gst_rate)) for r in lines if r.charge_type == "Discount"),
			[(-2700, 18), (-210, 5)])
		self.assertAlmostEqual(flt(res.amount_after_tax) - bill_rounding(name=folio), 30658.5,
		                       delta=0.009)
		self.assertAlmostEqual(billed, flt(res.amount_after_tax), delta=0.009)

	def test_a_split_meal_keeps_its_split_on_the_voucher(self):
		"""Germany: the discount on a breakfast at 7% and 19% comes off both
		rates of the invoice's tax summary, in the breakfast's own proportion."""
		from kamra.api import folio_invoice
		prop, rt, mp = self.hotel("Germany", "EUR", 120, 1, 0, 0, 1, 15)
		name, folio = self.checked_in(prop, rt, mp, self.voucher(prop, "Percent", 10, 120))
		self.bill_rest(name, folio)
		rates = {r["rate"]: r["taxable"] for r in folio_invoice(folio)["tax_summary"]}
		paid = 30 * NIGHTS * 0.9
		self.assertEqual(set(rates), {7, 10, 19})
		self.assertAlmostEqual(rates[10], 120 * NIGHTS * 0.9 / 1.1, delta=0.011)
		self.assertAlmostEqual(rates[7], paid * 0.7 / 1.07, delta=0.011)
		self.assertAlmostEqual(rates[19], paid * 0.3 / 1.19, delta=0.011)

	def test_a_room_and_a_meal_taxed_alike_keep_one_line(self):
		prop, rt, mp = self.hotel("India", "INR", 3000, 0, 0, 0, 1, 350)  # both 5%
		name, folio = self.checked_in(prop, rt, mp, self.voucher(prop, "Percent", 10, 3000))
		res, billed, lines = self.bill_rest(name, folio)
		self.assertEqual([(r.description, flt(r.amount), flt(r.gst_rate)) for r in lines
		                  if r.charge_type == "Discount"], [(ON_THE_ROOM, -1110, 5)])
		self.assertAlmostEqual(billed, flt(res.amount_after_tax), delta=0.009)

	def test_a_bill_opened_before_the_split_follows_the_next_change(self):
		"""A guest in house when the hotel updates has the whole voucher on one
		line at the room's tax. The next time the stay is priced, the bill takes
		the difference once and comes to the booked total."""
		longer = {"check_out_date": str(add_days(self.dates[-1], 1))}
		for i, what in enumerate(("longer", "dearer", "exempt")):
			for before in (True, False):  # the old line, the new ones
				for j, (currency, prop, rt, mp, room) in enumerate(self.two_rates((1, 1, 10, 1))):
					kind, value = VOUCHERS[(i + j) % len(VOUCHERS)]
					with self.subTest(currency=currency, voucher=f"{kind} {value}", what=what,
					                  before=before):
						suite = self.suite(prop, room * 1.5)
						name, folio = self.checked_in(prop, rt, mp, self.voucher(prop, kind, value, room))
						if before:
							self.as_billed_before(name, folio)
						post_room_night(frappe.get_doc("Reservation", name), self.dates[0])
						self.change(name, **{"longer": longer, "exempt": {"levy_exempt": 1},
						                     "dearer": {"room_type": suite, "room": None}}[what])
						res, billed, lines = self.bill_rest(name, folio)
						self.assertBilled(res, billed, lines, currency)
						# saved again, and priced again with nothing new: no more lines
						self.change(name, special_requests="Late arrival")
						sync_voucher_discount(frappe.get_doc("Reservation", name))
						self.assertEqual(self.bill(folio), (billed, lines))

	def suite(self, prop, price):
		name = frappe.get_doc({"doctype": "Room Type", "property": prop,
			"room_type_code": "STE", "room_type_name": "Suite", "base_price": price,
			"tax_percent": 10, "adults_capacity": 2}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": prop, "room_type": name,
			"room_number": "301"}).insert(ignore_permissions=True)
		return name

	def test_an_old_bill_is_left_alone_until_the_stay_changes(self):
		prop, rt, mp = self.hotel("India", "INR", 9000, 0, 0, 0, 1, 350)
		name, folio = self.checked_in(prop, rt, mp, self.voucher(prop, "Percent", 10, 9000))
		self.as_billed_before(name, folio)
		self.change(name, special_requests="Late arrival")
		_res, _billed, lines = self.bill_rest(name, folio)
		self.assertEqual([(flt(r.amount), flt(r.gst_rate)) for r in lines
		                  if r.charge_type == "Discount"], [(-2910, 18)])

	def test_a_stay_booked_before_its_nights_were_locked(self):
		"""No night rates on the booking: the meals' tax is the plan's own."""
		for currency, prop, rt, mp, room in self.two_rates():
			with self.subTest(currency=currency):
				name = create_booking(prop, rt, self.dates[0], self.dates[-1], "Member Guest",
				                      adults=2, meal_plan=mp,
				                      voucher_code=self.voucher(prop, "Percent", 10, room))["reservation"]
				frappe.db.delete("Reservation Night Rate", {"parent": name})
				frappe.clear_document_cache("Reservation", name)
				res, billed, lines = self.bill_rest(name, open_folio(frappe.get_doc("Reservation", name)))
				self.assertBilled(res, billed, lines, currency)

	def test_without_a_quote_the_discount_stays_one_line(self):
		"""The meals' share is not known: the whole discount keeps the room's tax."""
		prop, rt, mp = self.hotel("India", "INR", 9000, 0, 0, 10, 1, 350)
		name = create_booking(prop, rt, self.dates[0], self.dates[-1], "Member Guest", adults=2,
		                      meal_plan=mp, voucher_code=self.voucher(prop, "Percent", 10, 9000),
		                      )["reservation"]
		frappe.db.set_value("Reservation", name, "quote_snapshot", None)
		_total, lines = self.bill(open_folio(frappe.get_doc("Reservation", name)))
		self.assertEqual([(r.description, flt(r.amount), flt(r.gst_rate)) for r in lines],
		                 [(ON_THE_ROOM, -2910, 18)])

	def test_an_old_stay_without_a_quote_or_nights_keeps_its_levy_share(self):
		prop, rt, _mp = self.hotel("India", "INR", 9000, 0, 0, 10, 1)
		name = create_booking(prop, rt, self.dates[0], self.dates[-1], "Member Guest", adults=2,
		                      voucher_code=self.voucher(prop, "Percent", 10, 9000))["reservation"]
		frappe.db.delete("Reservation Night Rate", {"parent": name})
		frappe.db.set_value("Reservation", name, "quote_snapshot", None)
		lines = self.bill(open_folio(frappe.get_doc("Reservation", name)))[1]
		self.assertEqual([(flt(r.amount), flt(r.gst_rate)) for r in lines], [(-2700, 18), (-270, 18)])

	def test_the_room_moves_to_a_tax_the_meals_do_not_have(self):
		"""India: a room at 6,000 is taxed 5% like the breakfast, so the voucher is
		one line; one at 9,000 is taxed 18%. Moved before a night is billed."""
		for kind, value in VOUCHERS:
			with self.subTest(voucher=f"{kind} {value}"):
				prop, rt, mp = self.hotel("India", "INR", 6000, 0, 0, 0, 1, 350)
				suite = self.suite(prop, 9000)
				name, folio = self.checked_in(prop, rt, mp, self.voucher(prop, kind, value, 6000))
				self.change(name, room_type=suite, room=None)
				res, billed, lines = self.bill_rest(name, folio)
				self.assertBilled(res, billed, lines, "INR", delta=0.009)

	def test_the_meal_plan_is_dropped_after_check_in(self):
		"""The voucher's share of the meals goes back at the tax it was posted at."""
		for i, (currency, prop, rt, mp, room) in enumerate(self.two_rates()):
			kind, value = VOUCHERS[i % len(VOUCHERS)]
			with self.subTest(currency=currency, voucher=f"{kind} {value}"):
				name, folio = self.checked_in(prop, rt, mp, self.voucher(prop, kind, value, room))
				self.change(name, meal_plan=None)
				res, billed, lines = self.bill_rest(name, folio)
				self.assertBilled(res, billed, lines, currency)

	def test_the_voucher_is_taken_off_a_stay_with_meals(self):
		for before in (True, False):
			for currency, prop, rt, mp, room in self.two_rates():
				with self.subTest(currency=currency, before=before):
					name, folio = self.checked_in(prop, rt, mp, self.voucher(prop, "Percent", 15, room))
					if before:
						self.as_billed_before(name, folio)
					self.change(name, voucher=None)
					res, billed, lines = self.bill_rest(name, folio)
					self.assertEqual(flt(res.discount_amount), 0)
					self.assertBilled(res, billed, lines, currency)

	def test_a_tax_exempt_guest(self):
		"""The lines of an exempt bill keep the tax they would carry: a longer
		stay posts the difference once, and the tax comes back right."""
		from kamra.tax_exempt import set_folio
		for currency, prop, rt, mp, room in self.two_rates():
			with self.subTest(currency=currency):
				name, folio = self.checked_in(prop, rt, mp, self.voucher(prop, "Percent", 10, room))
				set_folio(folio, True, "Embassy")
				self.change(name, check_out_date=str(add_days(self.dates[-1], 1)))
				res, _billed, lines = self.bill_rest(name, folio)
				self.assertEqual(sum(flt(r.gst_amount) for r in lines), 0)
				self.assertEqual(len([r for r in lines if r.charge_type == "Discount"]), 4)
				set_folio(folio, False, None)
				self.assertBilled(res, *self.bill(folio), currency)

	# room nights at more than one tax rate: India taxes a night at up to 7,500 at
	# 5% and a dearer one at 18%. In another currency the hotel sets the threshold

	def mixed_nights(self, settings=(0, 0, 0, 1), dear=1, case=0):
		"""(currency, hotel, room type, meal plan, room price) of two hotels, the
		`case`-th and the next, with a dearer night (the `dear`-th) at 18% among
		nights at 5%."""
		hotels = (("INR", 1, 350), ("INR", 1, 0), ("JPY", 1, 350), ("KWD", 0.01, 0))
		for currency, unit, meal in (hotels[case % 4], hotels[(case + 1) % 4]):
			prop, rt, mp = self.hotel("India", currency, 6000 * unit, *settings, meal,
			                          gst_slab_threshold=7500 * unit)
			frappe.get_doc({"doctype": "Season", "property": prop, "season_name": "Festival",
				"start_date": self.dates[dear], "end_date": self.dates[dear],
				"adjustment_type": "Percent", "adjustment_value": 50}).insert(ignore_permissions=True)
			yield currency, prop, rt, mp, 6000 * unit

	def voucher_taxes(self, lines, on_levy=False):
		"""{tax %: amount} of the bill's voucher lines."""
		out = {}
		for r in lines:
			if r.charge_type == "Discount" and r.description.startswith(ON_THE_ROOM + " on ") == on_levy:
				out[flt(r.gst_rate)] = round(out.get(flt(r.gst_rate), 0) + flt(r.amount), 6)
		return {tax: amount for tax, amount in out.items() if amount}

	def test_room_nights_at_two_tax_rates(self):
		# dear: the first night's tax is the dearer one, or not
		cases = [(settings, dear) for settings in SETTINGS for dear in (0, 1)]
		for i, (settings, dear) in enumerate(cases):
			for j, (currency, prop, rt, mp, room) in enumerate(self.mixed_nights(settings, dear, i)):
				kind, value = VOUCHERS[1 + (i // 4 + j) % 2]
				with self.subTest(currency=currency, settings=settings, dear=dear, meal=bool(mp),
				                  voucher=f"{kind} {value}"):
					name, folio = self.checked_in(prop, rt, mp, self.voucher(prop, kind, value, room))
					res, billed, lines = self.bill_rest(name, folio)
					self.assertBilled(res, billed, lines, currency, delta=0.011 * NIGHTS * 2)

	def test_each_room_tax_gets_its_part_of_the_voucher(self):
		"""6,000 + 9,000 + 6,000 with breakfast at 700, a 10% levy and 10% off: the
		breakfast is taxed like the 6,000 nights, so their line holds it too."""
		_currency, prop, rt, mp, room = next(self.mixed_nights((0, 0, 10, 1)))
		name, folio = self.checked_in(prop, rt, mp, self.voucher(prop, "Percent", 10, room))
		_res, _billed, lines = self.bill_rest(name, folio)
		self.assertEqual(self.voucher_taxes(lines), {5: -1410, 18: -900})
		self.assertEqual(self.voucher_taxes(lines, on_levy=True), {5: -120, 18: -90})
		self.assertEqual(len([r for r in lines if r.charge_type == "Discount"]), 4)

	def test_the_room_moves_to_another_tax_rate(self):
		"""The booked total takes the voucher off at the new room's tax, also for a
		night billed before the move. What is on the bill at the old tax goes back."""
		_15, percent, amount = VOUCHERS
		for first, then, meal, nights, levy, (kind, value) in (
			(6000, 9000, 0, 0, 0, percent), (6000, 9000, 0, 1, 10, amount),
			(6000, 9000, 350, 0, 10, amount), (6000, 9000, 350, 1, 0, percent),
			(9000, 6000, 0, 0, 10, percent), (9000, 6000, 0, 1, 0, amount),
			(9000, 6000, 350, 0, 0, amount), (9000, 6000, 350, 1, 10, percent),
		):
			with self.subTest(levy=levy, first=first, meal=meal, billed=nights,
			                  voucher=f"{kind} {value}"):
				prop, rt, mp = self.hotel("India", "INR", first, 0, 0, levy, 1, meal)
				suite = self.suite(prop, then)
				name, folio = self.checked_in(prop, rt, mp, self.voucher(prop, kind, value, first))
				for night in self.dates[:nights]:
					post_room_night(frappe.get_doc("Reservation", name), night)
				self.change(name, room_type=suite, room=None)
				res, billed, lines = self.bill_rest(name, folio)
				self.assertBilled(res, billed, lines, "INR", delta=0.011 * NIGHTS)
				meals = {5} if meal else set()
				self.assertEqual(set(self.voucher_taxes(lines)) - meals,
				                 {18 if then == 9000 else 5} - meals)

	def test_mixed_nights_on_a_bill_opened_before(self):
		"""One line at the first night's tax: left alone until the stay is priced
		again, then put right once."""
		longer = {"check_out_date": str(add_days(self.dates[-1], 1))}
		cases = [(fields, before, nights) for fields in (longer, {"levy_exempt": 1})
		         for before in (True, False) for nights in (0, 2)]
		for i, (fields, before, nights) in enumerate(cases):
			for j, (currency, prop, rt, mp, room) in enumerate(
				self.mixed_nights((1, 1, 10, 1), case=i // 2 + i)):
				kind, value = VOUCHERS[2 * ((i // 2 + j) % 2)]
				with self.subTest(currency=currency, changed=fields, before=before, billed=nights,
				                  meal=bool(mp), voucher=f"{kind} {value}"):
					name, folio = self.checked_in(prop, rt, mp, self.voucher(prop, kind, value, room))
					if before:
						self.as_billed_before(name, folio)
					for night in self.dates[:nights]:
						post_room_night(frappe.get_doc("Reservation", name), night)
					self.change(name, special_requests="Late arrival")
					count = len(self.bill(folio)[1])
					self.change(name, **fields)
					self.assertGreater(len(self.bill(folio)[1]), count)
					res, billed, lines = self.bill_rest(name, folio)
					self.assertBilled(res, billed, lines, currency)
					sync_voucher_discount(frappe.get_doc("Reservation", name))
					self.assertEqual(self.bill(folio), (billed, lines))

	def test_a_tax_with_three_decimals_is_not_posted_twice(self):
		"""A billed night's tax is read back at 2 decimals (13.875 as 13.88). A
		longer stay adds to the voucher, and takes nothing back."""
		prop, rt, _mp = self.hotel("United Arab Emirates", "AED", 300, 0, 0, 0, 1)
		frappe.db.set_value("Room Type", rt, "tax_percent", 13.875)
		name, folio = self.checked_in(prop, rt, None, self.voucher(prop, "Percent", 10, 300))
		post_room_night(frappe.get_doc("Reservation", name), self.dates[0])
		for more, posted_at in ((1, 13.88), (2, 13.875)):  # as an older version posted it
			self.change(name, check_out_date=str(add_days(self.dates[-1], more)))
			lines = [r for r in self.bill(folio)[1] if r.charge_type == "Discount"]
			self.assertEqual([flt(r.amount) for r in lines], [-90] + [-30] * more)
			self.assertEqual(flt(lines[-1].gst_rate), 13.875)
			doc = frappe.get_doc("Folio", folio)
			doc.charges[-1].gst_rate = posted_at
			doc.save(ignore_permissions=True)

	def test_an_old_stay_with_a_three_decimal_tax_is_settled_once(self):
		"""No quote to read: the billed night says 13.88 and the others 13.875. It
		is one tax, so checking the bill again posts nothing."""
		prop, rt, _mp = self.hotel("United Arab Emirates", "AED", 300, 0, 0, 10, 1)
		frappe.db.set_value("Room Type", rt, "tax_percent", 13.875)
		name, folio = self.checked_in(prop, rt, None, self.voucher(prop, "Percent", 10, 300))
		post_room_night(frappe.get_doc("Reservation", name), self.dates[0])
		self.change(name, check_out_date=str(add_days(self.dates[-1], 1)))
		taxes = {flt(r.gst_rate) for r in frappe.get_doc("Reservation", name).night_rates}
		self.assertEqual(taxes, {13.88, 13.875})
		frappe.db.set_value("Reservation", name, "quote_snapshot", None)
		before = self.bill(folio)
		sync_voucher_discount(frappe.get_doc("Reservation", name))
		self.assertEqual(self.bill(folio), before)

	def test_a_tax_exemption_lifted_after_a_night_is_billed(self):
		"""A night billed on an exempt bill reads 0% tax. A longer stay must not
		take that for the room's tax: the voucher's tax comes back whole."""
		for room, taxes in ((3000, {5: -1480}), (9000, {18: -3600, 5: -280})):
			with self.subTest(room=room):
				prop, rt, mp = self.hotel("India", "INR", room, 0, 0, 0, 1, 350)
				name, folio = self.checked_in(prop, rt, mp, self.voucher(prop, "Percent", 10, room))
				from kamra.tax_exempt import set_folio
				set_folio(folio, True, "Embassy")
				post_room_night(frappe.get_doc("Reservation", name), self.dates[0])
				self.change(name, check_out_date=str(add_days(self.dates[-1], 1)))
				set_folio(folio, False, None)
				self.assertEqual(self.voucher_taxes(self.bill(folio)[1]), taxes)
