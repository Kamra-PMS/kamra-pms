"""A meal-plan line can carry two tax rates and stay one line."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra.folio import post_room_night
from kamra.tax_split import effective_rate, parse_split, split_tax


SPLIT = '[{"share":70,"rate":7},{"share":30,"rate":19}]'


class TestTaxSplit(IntegrationTestCase):
	def test_breakfast_split_tax_on_twenty(self):
		parts = parse_split(SPLIT)
		# €20 paid: €14 at 7% holds €0.916 tax, €6 at 19% holds €0.958
		net = 14 / 1.07 + 6 / 1.19
		self.assertAlmostEqual(float(split_tax(net, parts)), 20 - net, places=5)
		self.assertAlmostEqual(net * (1 + float(effective_rate(parts)) / 100), 20, places=6)

	def test_shares_must_add_up(self):
		with self.assertRaises(ValueError):
			parse_split('[{"share":70,"rate":7},{"share":20,"rate":19}]')

	def test_a_split_meal_plan_posts_one_line_and_both_rates(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		prop = frappe.get_doc({
			"doctype": "Property",
			"property_name": "TEST SPLIT " + frappe.generate_hash(length=6),
			"country": "Germany", "currency": "EUR",
			"rates_include_tax": 1,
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
		# Germany sells the split as a package: two invoice lines, one per rate
		self.assertEqual(len(meals), 2)
		self.assertAlmostEqual(sum(float(c.total) for c in meals), 20, places=2)
		from kamra.api import folio_invoice
		inv = folio_invoice(folio_name)
		rates = {row["rate"]: row for row in inv["tax_summary"]}
		self.assertIn(7.0, rates)
		self.assertIn(19.0, rates)
		# the room night is also 7% in Germany; the breakfast adds its 70% share
		room_taxable = sum(float(c.amount or 0) for c in folio.charges
		                   if c.charge_type == "Room")
		food = next(c for c in meals if float(c.gst_rate) == 7)
		drinks = next(c for c in meals if float(c.gst_rate) == 19)
		self.assertAlmostEqual(rates[7.0]["taxable"], room_taxable + float(food.amount), places=2)
		self.assertAlmostEqual(rates[19.0]["taxable"], float(drinks.amount), places=2)

	def german_stay(self, inclusive=1, **prop):
		"""A two-night booking with a €20 breakfast on a plan with no split set."""
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		p = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST DE " + frappe.generate_hash(length=8),
			"country": "Germany", "currency": "EUR",
			"rates_include_tax": inclusive, **prop}).insert(ignore_permissions=True).name
		rt = frappe.get_doc({"doctype": "Room Type", "property": p, "room_type_code": "STD",
			"room_type_name": "Standard", "base_price": 107, "adults_capacity": 2,
		}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": p, "room_type": rt,
			"room_number": "101"}).insert(ignore_permissions=True)
		plan = frappe.get_doc({"doctype": "Meal Plan", "property": p, "code": "CP",
			"label": "Breakfast", "price_per_adult": 20}).insert(ignore_permissions=True).name
		from kamra.api import create_booking
		self.nights = [str(add_days(nowdate(), n)) for n in (3, 4)]
		name = create_booking(p, rt, self.nights[0], str(add_days(nowdate(), 5)),
			"German Guest", adults=1, meal_plan=plan)["reservation"]
		return frappe.get_doc("Reservation", name)

	def meals(self, res, *nights):
		for night in nights:
			post_room_night(frappe.get_doc("Reservation", res.name), night)
		folio = frappe.get_doc("Folio", {"reservation": res.name})
		return folio, [c for c in folio.charges if c.charge_type == "Meal Plan"]

	def test_a_german_breakfast_is_split_without_any_setting(self):
		res = self.german_stay()
		folio, lines = self.meals(res, *self.nights)
		self.assertEqual(len(lines), 4)
		for night in self.nights:
			night_lines = [c for c in lines if str(c.posting_date) == night]
			self.assertEqual(len(night_lines), 2)
			self.assertAlmostEqual(sum(c.total for c in night_lines), 20, places=2)
		# what was booked is what is billed
		self.assertAlmostEqual(res.amount_after_tax, 254, places=2)
		self.assertAlmostEqual(sum(c.total for c in folio.charges), 254, places=2)
		from kamra.accounting import _lines_by_code
		from kamra.api import folio_invoice
		inv = folio_invoice(folio.name)
		export = _lines_by_code(inv, [], {})
		self.assertEqual({round(r["rate"], 4) for r in export}, {7.0, 19.0})
		self.assertAlmostEqual(sum(r["total"] for r in export), 254, places=1)

	def test_a_later_plan_change_leaves_the_booking_alone(self):
		res = self.german_stay()
		plan = frappe.get_doc("Meal Plan", res.meal_plan)
		plan.tax_split = '[{"share":100,"rate":7}]'
		plan.save(ignore_permissions=True)
		_folio, lines = self.meals(res, self.nights[0])
		self.assertAlmostEqual(sum(c.total for c in lines), 20, places=2)
		self.assertAlmostEqual(round(sum(c.gst_amount for c in lines), 2), 1.87, places=2)

	def test_no_tax_hotel_and_exempt_guest_pay_no_breakfast_tax(self):
		_folio, lines = self.meals(self.german_stay(no_tax=1), self.nights[0])
		self.assertTrue(all(c.gst_amount == 0 for c in lines))
		res = self.german_stay()
		folio, _lines = self.meals(res, self.nights[0])
		from kamra.tax_exempt import set_folio
		set_folio(folio.name, True, "Embassy")
		folio.reload()
		self.assertEqual(folio.tax_total, 0)
		set_folio(folio.name, False, None)
		folio.reload()
		meal_tax = sum(c.gst_amount for c in folio.charges if c.charge_type == "Meal Plan")
		self.assertAlmostEqual(round(meal_tax, 2), 1.87, places=2)

	def test_a_corrected_breakfast_stays_split(self):
		from kamra.api import correct_folio_charge, folio_invoice
		folio, lines = self.meals(self.german_stay(), self.nights[0])
		correct_folio_charge(folio.name, lines[0].name, amount=10, reason="One child less")
		folio.reload()
		self.assertAlmostEqual(float(folio.charges[-1].gst_rate), float(lines[0].gst_rate), places=2)
		rates = {r["rate"] for r in folio_invoice(folio.name)["tax_summary"]}
		self.assertEqual(rates, {7.0, 19.0})

	def test_open_nights_of_an_old_booking_move_to_the_split_once(self):
		from kamra.patches.v50.split_german_meal_nights import execute
		for inclusive in (1, 0):
			with self.subTest(inclusive=inclusive), \
					patch("kamra.localization.germany.MEAL_TAX_SPLIT", None), \
					patch("kamra.localization.germany.MEAL_PACKAGE", None):
				res = self.german_stay(inclusive)
				_folio, lines = self.meals(res, self.nights[0])
				was = res.amount_after_tax
				self.assertAlmostEqual(lines[0].gst_rate, 7)
			execute()
			execute()
			from kamra.patches.v51.lock_meal_packages import execute as lock_packages
			lock_packages()
			res.reload()
			folio, lines = self.meals(res, self.nights[1])
			first = [c for c in lines if str(c.posting_date) == self.nights[0]]
			later = [c for c in lines if str(c.posting_date) == self.nights[1]]
			self.assertAlmostEqual(first[0].gst_rate, 7)  # billed before: as it was
			self.assertEqual(len(later), 2)
			self.assertAlmostEqual(sum(c.total for c in folio.charges),
			                       res.amount_after_tax, places=2)
			if inclusive:
				self.assertAlmostEqual(res.amount_after_tax, was, places=2)
				self.assertAlmostEqual(sum(c.total for c in later), 20, places=2)
			else:
				# tax on top: the package taxes drinks at 19%, so the open
				# night can cost more than a night billed at the food rate
				self.assertNotAlmostEqual(res.amount_after_tax, was, places=2)
			have = {str(r.stay_date): r for r in res.night_rates}
			self.assertTrue(res._total_follows_nights(list(have), have))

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
