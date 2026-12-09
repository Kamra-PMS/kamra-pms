"""A company with its own billing rules: whoever pays the room pays the room's
own levy (and a correction of the room's rate). An extra's levy stays with its
extra, and tax is on each line, so it goes where the line goes."""

import frappe
from frappe.utils import flt

from kamra.api import change_stay_company, create_booking, post_stay_charge
from kamra.checkout import checkout_context
from kamra.folio import RATE_ADJUSTMENT, post_rate_lines, post_room_night, target_folio
from kamra.tests.test_levy_extras import BillCase

# (country, currency, room, a typed charge): 0, 2 and 3 decimals
HOTELS = (
	("Indonesia", "IDR", 330000, 100000),
	("Japan", "JPY", 12100, 1100),
	("India", "INR", 3630, 450),
	("Kuwait", "KWD", 45.375, 7.865),
)


def company(*rules, pay_by="Company"):
	return frappe.get_doc({
		"doctype": "Corporate Account",
		"company_name": "TEST ROOM LEVY CO " + frappe.generate_hash(length=6),
		"credit_allowed": 1,
		"billing_rules": [{"charge_type": c, "pay_by": pay_by} for c in rules],
	}).insert(ignore_permissions=True).name


class CompanyCase(BillCase):
	def stay(self, corp, country="Indonesia", currency="IDR", room=330000, group=False):
		prop, rt, _mp = self.hotel(country, currency, room)
		res = frappe.get_doc("Reservation", create_booking(
			prop, rt, self.dates[0], self.dates[1], "Company Guest", adults=2)["reservation"])
		if group:
			gb = frappe.get_doc({
				"doctype": "Group Booking", "property": prop, "company": corp,
				"group_name": "TEST ROOM LEVY " + frappe.generate_hash(length=6),
				"check_in_date": self.dates[0], "check_out_date": self.dates[1],
			}).insert(ignore_permissions=True).name
			res.db_set("group_booking", gb)
		elif corp:
			res.db_set("company", corp)
		res.db_set("status", "Checked In")
		return frappe.get_doc("Reservation", res.name)

	def split(self, res):
		"""{bill type: what it holds, tax included}, on every bill of the stay."""
		out = {}
		for row in frappe.db.sql(
				"""SELECT f.folio_type, fc.total FROM `tabFolio Charge` fc
				   JOIN `tabFolio` f ON fc.parent = f.name
				   WHERE fc.reservation = %(r)s OR f.reservation = %(r)s""",
				{"r": res.name}, as_dict=True):
			out[row.folio_type] = out.get(row.folio_type, 0) + flt(row.total)
		return out

	def assert_split(self, res, **want):
		got = self.split(res)
		for bill, amount in want.items():
			self.assertAlmostEqual(got.get(bill.title(), 0), amount, delta=0.02, msg=got)

	def night_and_food(self, res, food):
		post_room_night(frappe.get_doc("Reservation", res.name), self.dates[0])
		post_stay_charge(res.name, "Food & Beverage", "Lunch", food, levy=1)


class TestCompanyPaysRoom(CompanyCase):
	def test_the_rooms_levy_and_tax_follow_the_room(self):
		for country, currency, room, food in HOTELS:
			with self.subTest(currency=currency):
				res = self.stay(company("Room"), country, currency, room)
				self.night_and_food(res, food)
				# the food, with its own levy and tax, stays with the guest
				prop_food = self.split(res)["Guest"]
				self.assert_split(res, company=room, guest=prop_food)
				self.assertEqual(
					{(r.charge_type, frappe.db.get_value("Folio", r.parent, "folio_type"))
					 for r in self.lines(res)},
					{("Room", "Company"), ("Room Levy", "Company"),
					 ("Food & Beverage", "Guest"), ("Room Levy", "Guest")})

	def test_the_worked_example(self):
		res = self.stay(company("Room"))
		self.night_and_food(res, 100000)
		self.assert_split(res, company=330000, guest=110000)

	def test_an_extras_levy_follows_the_extra_to_the_company(self):
		res = self.stay(company("Food & Beverage"))
		self.night_and_food(res, 100000)
		# the room and its levy stay with the guest
		self.assert_split(res, company=110000, guest=330000)

	def test_a_rule_sending_the_room_to_the_guest_keeps_the_levy_there(self):
		res = self.stay(company("Room", pay_by="Guest"))
		self.night_and_food(res, 100000)
		self.assert_split(res, company=0, guest=440000)

	def test_a_company_group_bills_the_levy_with_the_room(self):
		res = self.stay(company("Room"), group=True)
		self.night_and_food(res, 100000)
		self.assert_split(res, group=330000, guest=110000)

	def test_changing_the_company_moves_the_levy_with_the_room(self):
		res = self.stay(None)
		self.night_and_food(res, 100000)
		change_stay_company(res.name, "Company will pay", company=company("Room"))
		self.assert_split(res, company=330000, guest=110000)
		change_stay_company(res.name, "Guest pays", company=None)
		self.assert_split(res, company=0, guest=440000)

	def test_a_rate_correction_stays_with_the_room(self):
		res = self.stay(None)
		post_room_night(res, self.dates[0])
		folio = self.lines(res, charge_type="Room")[0].parent
		post_rate_lines(res, [{"night": self.dates[0], "folio": folio, "amount": -10000,
		                       "gst_rate": 10, "description": "Rate change"}])
		change_stay_company(res.name, "Company will pay", company=company("Room"))
		self.assertEqual(
			{frappe.db.get_value("Folio", r.parent, "folio_type")
			 for r in self.lines(res, charge_type=RATE_ADJUSTMENT)}, {"Company"})
		self.assert_split(res, company=319000, guest=0)

	def test_check_out_previews_the_levy_on_the_company_bill(self):
		res = self.stay(company("Room"))
		split = checkout_context(res.name)["bill_split"]
		self.assertAlmostEqual(split["company_pays"], 330000, delta=0.02)
		self.assertAlmostEqual(split["guest_pays"], 0, delta=0.02)

	def test_only_the_rooms_own_lines_ride_on_the_room_rule(self):
		res = self.stay(company("Room"))
		for charge_type in ("Early Departure", "Cleaning Fee", "Meal Plan"):
			with self.subTest(charge_type=charge_type):
				self.assertEqual(frappe.db.get_value(
					"Folio", target_folio(res, charge_type), "folio_type"), "Guest")


class TestCreditCompanyWithoutRules(CompanyCase):
	"""No billing rules of its own: the property's default (room and F&B)
	decides, and the room's levy is part of the room."""

	def test_the_company_pays_the_room_the_food_and_their_levies(self):
		for country, currency, room, food in HOTELS:
			with self.subTest(currency=currency):
				res = self.stay(company(), country, currency, room)
				self.night_and_food(res, food)
				self.assertEqual(
					{(r.charge_type, frappe.db.get_value("Folio", r.parent, "folio_type"))
					 for r in self.lines(res)},
					{("Room", "Company"), ("Room Levy", "Company"),
					 ("Food & Beverage", "Company")})
				self.assert_split(res, company=self.billed(res), guest=0)

	def test_the_rest_of_the_default_is_unchanged(self):
		res = self.stay(company())
		for charge_type, bill in (
				("Room", "Company"), ("Room Levy", "Company"), ("Rate Adjustment", "Company"),
				("Meal Plan", "Company"), ("Early Departure", "Company"),
				("Cleaning Fee", "Company"), ("Extra Guests", "Company"),
				("Laundry", "Guest"), ("Minibar", "Guest"), ("Misc", "Guest")):
			with self.subTest(charge_type=charge_type):
				self.assertEqual(frappe.db.get_value(
					"Folio", target_folio(res, charge_type), "folio_type"), bill)
