"""A meal-plan line can carry two tax rates and stay one line."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra.folio import post_room_night
from kamra.tax_split import effective_rate, parse_split, split_tax


SPLIT = '[{"share":70,"rate":7},{"share":30,"rate":19}]'


class TestTaxSplit(IntegrationTestCase):
	def test_breakfast_split_tax_on_twenty(self):
		parts = parse_split(SPLIT)
		# €20 net: €14 at 7% = €0.98, €6 at 19% = €1.14, tax €2.12
		self.assertEqual(float(split_tax(20, parts)), 2.12)
		self.assertAlmostEqual(float(effective_rate(parts)), 10.6)

	def test_shares_must_add_up(self):
		with self.assertRaises(ValueError):
			parse_split('[{"share":70,"rate":7},{"share":20,"rate":19}]')

	def test_a_split_meal_plan_posts_one_line_and_both_rates(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		prop = frappe.get_doc({
			"doctype": "Property",
			"property_name": "TEST SPLIT " + frappe.generate_hash(length=6),
			"country": "Germany", "currency": "EUR",
		}).insert(ignore_permissions=True).name
		rt = frappe.get_doc({
			"doctype": "Room Type", "property": prop, "room_type_code": "STD",
			"room_type_name": "Standard", "base_price": 100, "adults_capacity": 2,
		}).insert(ignore_permissions=True).name
		frappe.get_doc({
			"doctype": "Room", "property": prop, "room_type": rt, "room_number": "101",
		}).insert(ignore_permissions=True)
		plan = frappe.get_doc({
			"doctype": "Meal Plan", "property": prop, "code": "CP",
			"label": "Breakfast", "price_per_adult": 20, "tax_split": SPLIT,
		}).insert(ignore_permissions=True)
		ci = str(add_days(nowdate(), 3))
		co = str(add_days(nowdate(), 4))
		from kamra.api import create_booking
		booked = create_booking(
			property=prop, room_type=rt, check_in_date=ci, check_out_date=co,
			guest_name="Split Guest", adults=1, meal_plan=plan.name,
			room=frappe.db.get_value("Room", {"property": prop, "room_number": "101"}),
		)
		res_name = booked["reservation"]
		from kamra.folio import open_folio
		res = frappe.get_doc("Reservation", res_name)
		folio_name = open_folio(res)
		post_room_night(res, ci)
		folio = frappe.get_doc("Folio", folio_name)
		meals = [c for c in folio.charges if c.charge_type == "Meal Plan"]
		self.assertEqual(len(meals), 1)
		self.assertEqual(meals[0].tax_split, plan.tax_split)
		self.assertAlmostEqual(float(meals[0].amount), 20, places=2)
		self.assertAlmostEqual(float(meals[0].gst_amount), 2.12, places=2)
		from kamra.api import folio_invoice
		inv = folio_invoice(folio_name)
		rates = {row["rate"]: row for row in inv["tax_summary"]}
		self.assertIn(7.0, rates)
		self.assertIn(19.0, rates)
		# the room night is also 7% in Germany; the breakfast adds its 70% share
		room_taxable = sum(float(c.amount or 0) for c in folio.charges
		                   if c.charge_type == "Room")
		self.assertAlmostEqual(rates[7.0]["taxable"], room_taxable + 14, places=2)
		self.assertAlmostEqual(rates[19.0]["taxable"], 6, places=2)

	def test_india_still_names_cgst_and_sgst(self):
		from kamra.localization.india import tax_split
		parts = tax_split(frappe._dict(state="Karnataka"), "07AAAAA0000A1Z5")
		self.assertEqual([label for label, _share in parts], ["cgst", "sgst"])

	def test_a_field_row_does_not_treat_items_as_the_order_lines(self):
		"""Checkout passes a get_all row. On that row .items is the dict method."""
		from kamra.pos import _bill_lines
		row = frappe._dict(name="", order_total=200, nc=0)
		self.assertTrue(callable(row.items))
		self.assertEqual(_bill_lines(row), [])
