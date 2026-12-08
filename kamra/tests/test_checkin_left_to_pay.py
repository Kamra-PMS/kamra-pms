"""Check-in, "Who pays": "Left to pay" is what the guest still owes for the
stay. Before any night is on the bill, the bill's own balance is only the money
paid in (a negative figure), so the stay's total has to be counted."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, nowdate

from kamra import api
from kamra.checkin import _billing
from kamra.deposit import collect_deposit
from kamra.folio import open_folio, post_remaining_nights, post_room_night

ROOM = 4000.0
# (country, currency, room price, down payment): 0, 2 and 3 decimals
HOTELS = (
	("Japan", "JPY", 11000, 3000),
	("India", "INR", 3000, 1000),
	("Indonesia", "IDR", 389000, 100000),
	("Kuwait", "KWD", 45.125, 10.5),
)
# how the property prices its rooms, levies included
SETTINGS = (
	{},
	{"rates_include_tax": 1},
	{"room_levy_percent": 10, "room_levy_taxable": 1},
	{"rates_include_tax": 1, "rates_include_levy": 1, "room_levy_percent": 10,
	 "room_levy_taxable": 1},
)


class TestCheckinLeftToPay(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		self.prop, self.rt = self.hotel()

	def hotel(self, room_price=ROOM, **fields):
		prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST LEFT " + frappe.generate_hash(length=8), **fields}
		).insert(ignore_permissions=True).name
		rt = frappe.get_doc({"doctype": "Room Type", "property": prop,
			"room_type_code": "TWN", "room_type_name": "Twin", "base_price": room_price,
			"tax_percent": 10, "adults_capacity": 2}).insert(ignore_permissions=True).name
		for n in ("101", "102"):
			frappe.get_doc({"doctype": "Room", "property": prop, "room_type": rt,
				"room_number": n, "housekeeping_status": "Clean"}).insert(ignore_permissions=True)
		return prop, rt

	def set_property(self, **fields):
		frappe.db.set_value("Property", self.prop, fields)
		frappe.clear_document_cache("Property", self.prop)

	def book(self, nights=1, prop=None, rt=None, **kw):
		return api.create_booking(prop or self.prop, rt or self.rt, nowdate(),
		                          str(add_days(nowdate(), nights)), "Down Payment Guest",
		                          adults=2, **kw)["reservation"]

	def who_pays(self, res):
		b = _billing(frappe.get_doc("Reservation", res))
		return flt(b["advance_paid"]), flt(b["balance_due"])

	def total(self, res):
		return flt(frappe.db.get_value("Reservation", res, "amount_after_tax"))

	def folio_balance(self, res):
		return flt(frappe.db.get_value(
			"Folio", {"reservation": res, "folio_type": "Guest"}, "balance"))

	def bill_at_check_out(self, res):
		post_remaining_nights(frappe.get_doc("Reservation", res))
		return self.folio_balance(res)

	def sell_extra(self):
		return frappe.get_doc({"doctype": "Experience", "property": self.prop,
			"experience_name": "Airport pickup", "price": 750, "gst_rate": 12}
		).insert(ignore_permissions=True).name

	def voucher(self):
		frappe.get_doc({"doctype": "Discount Voucher", "property": self.prop,
			"voucher_code": "LEFT10", "discount_type": "Percent", "value": 10}
		).insert(ignore_permissions=True)
		return "LEFT10"

	def assertMoney(self, got, paid, left):
		self.assertAlmostEqual(got[0], paid, delta=0.0005)
		self.assertAlmostEqual(got[1], left, delta=0.0005)

	def test_nothing_paid(self):
		res = self.book()
		self.assertGreaterEqual(self.total(res), ROOM)
		self.assertMoney(self.who_pays(res), 0, self.total(res))

	def test_after_a_down_payment(self):
		res = self.book()
		api.record_advance(res, 1000)
		self.assertMoney(self.who_pays(res), 1000, self.total(res) - 1000)

	def test_a_payment_taken_on_the_bill_counts_too(self):
		res = self.book()
		api.record_advance(res, 1000)
		api.add_folio_payment(open_folio(frappe.get_doc("Reservation", res)), "Cash", 500)
		self.assertMoney(self.who_pays(res), 1500, self.total(res) - 1500)

	def test_extras_already_on_the_bill_are_owed_as_well(self):
		res = self.book()
		api.record_advance(res, 1000)
		api.add_folio_charge(open_folio(frappe.get_doc("Reservation", res)),
		                     "Laundry", "Pressing", 500, gst_rate=12)
		self.assertMoney(self.who_pays(res), 1000, self.total(res) + 560 - 1000)

	def test_extras_chosen_at_booking_are_owed_on_top(self):
		res = self.book(addons=[{"experience": self.sell_extra(), "qty": 1}])
		self.assertMoney(self.who_pays(res), 0, self.total(res) + 840)
		api.record_advance(res, 1000)
		self.assertMoney(self.who_pays(res), 1000, self.total(res) + 840 - 1000)

	def test_a_security_deposit_does_not_pay_the_room(self):
		res = self.book()
		api.record_advance(res, 1000)
		collect_deposit(res, 2000)
		self.assertMoney(self.who_pays(res), 1000, self.total(res) - 1000)

	def test_paid_more_than_the_stay(self):
		res = self.book()
		api.record_advance(res, 6000)
		self.assertMoney(self.who_pays(res), 6000, 0)

	def test_just_checked_in_with_no_night_billed_yet(self):
		res = self.book()
		api.record_advance(res, 1000)
		api.check_in(res, room=frappe.db.get_value("Reservation", res, "room"))
		self.assertMoney(self.who_pays(res), 1000, self.total(res) - 1000)

	def test_once_a_night_is_billed_the_bill_speaks(self):
		res = self.book()
		api.record_advance(res, 1000)
		api.check_in(res, room=frappe.db.get_value("Reservation", res, "room"))
		post_room_night(frappe.get_doc("Reservation", res), nowdate())
		self.assertMoney(self.who_pays(res), 1000, self.folio_balance(res))

	def test_a_company_stay_is_left_to_the_guest_only_where_the_company_does_not_pay(self):
		company = frappe.get_doc({"doctype": "Corporate Account",
			"company_name": "Left To Pay Co " + frappe.generate_hash(length=6)}
		).insert(ignore_permissions=True).name
		res = self.book(company=company)
		open_folio(frappe.get_doc("Reservation", res))
		# not on credit and no rules: the company pays nothing, the stay is the guest's
		self.assertMoney(self.who_pays(res), 0, self.total(res))
		# on credit it pays the room: nothing is left for the guest to pay
		frappe.db.set_value("Corporate Account", company, "credit_allowed", 1)
		self.assertMoney(self.who_pays(res), 0, 0)
		self.assertAlmostEqual(self.who_pays(res)[1], self.bill_at_check_out(res), delta=0.0005)

	def test_a_cancelled_stay_is_not_asked_for_its_nights(self):
		res = self.book()
		api.record_advance(res, 1000)
		api.cancel_reservation(res, waive_fee=1)
		self.assertMoney(self.who_pays(res), flt(frappe.db.get_value(
			"Reservation", res, "advance_paid")), self.folio_balance(res))

	# one-time fees and discounts are in the stay's total and also go on the bill
	# as soon as it opens: count them once

	def test_a_cleaning_fee_is_counted_once(self):
		self.set_property(cleaning_fee=500)
		res = self.book()
		api.record_advance(res, 1000)
		self.assertMoney(self.who_pays(res), 1000, self.total(res) - 1000)

	def test_pets_are_counted_once(self):
		self.set_property(pets_allowed=1, pet_charge=500)
		res = self.book(pets=1)
		api.record_advance(res, 1000)
		self.assertMoney(self.who_pays(res), 1000, self.total(res) - 1000)

	def test_a_voucher_is_taken_off_once(self):
		res = self.book(voucher_code=self.voucher())
		api.record_advance(res, 1000)
		self.assertMoney(self.who_pays(res), 1000, self.total(res) - 1000)

	def test_left_to_pay_is_what_check_out_collects(self):
		self.set_property(pets_allowed=1, pet_charge=500, cleaning_fee=400)
		res = self.book(3, voucher_code=self.voucher(), pets=1,
		                addons=[{"experience": self.sell_extra(), "qty": 2}])
		api.record_advance(res, 1000)
		shown = self.who_pays(res)[1]
		self.assertAlmostEqual(shown, self.bill_at_check_out(res), delta=0.0005)

	def test_any_currency_and_price_setup(self):
		for country, currency, price, advance in HOTELS:
			for settings in SETTINGS:
				with self.subTest(currency=currency, **settings):
					prop, rt = self.hotel(price, country=country, currency=currency, **settings)
					res = self.book(2, prop, rt)
					api.record_advance(res, advance)
					shown = self.who_pays(res)[1]
					self.assertGreater(shown, 0)
					self.assertAlmostEqual(shown, self.bill_at_check_out(res), delta=0.0005)

	def test_a_city_tax_per_person_and_a_stay_exempt_from_it(self):
		self.set_property(room_levy_basis="Per person per night", room_levy_amount=150)
		for exempt in (0, 1):
			with self.subTest(levy_exempt=exempt):
				res = self.book(2, levy_exempt=exempt)
				api.record_advance(res, 1000)
				self.assertMoney(self.who_pays(res), 1000, self.total(res) - 1000)

	def test_asking_changes_nothing_on_the_bill(self):
		res = self.book(2)
		self.who_pays(res)
		self.assertFalse(frappe.db.exists("Folio", {"reservation": res}))
		api.record_advance(res, 1000)
		folio = open_folio(frappe.get_doc("Reservation", res))
		before = frappe.db.count("Folio Charge", {"parent": folio})
		self.who_pays(res)
		self.assertEqual(frappe.db.count("Folio Charge", {"parent": folio}), before)
