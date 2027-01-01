"""A package posts as separate component lines whose gross adds to the package."""

import json

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra.api import create_booking, folio_invoice
from kamra.folio import open_folio, post_room_night, void_charge
from kamra.package import allocate_gross, parse_components, split_nets
from kamra.localization import germany


PACKAGE = germany.MEAL_PACKAGE


class TestMealPackage(IntegrationTestCase):
	def test_twenty_euro_breakfast_matches_the_german_example(self):
		parts = parse_components(PACKAGE)
		grosses = allocate_gross(20, parts, 2)
		self.assertEqual([float(g) for g in grosses], [14.0, 6.0])
		nets = split_nets(grosses, parts, True)
		self.assertAlmostEqual(float(nets[0][0]), 13.084112, places=5)
		self.assertAlmostEqual(float(nets[1][0]), 5.042017, places=5)
		self.assertAlmostEqual(round(float(nets[0][0]), 2), 13.08, places=2)
		self.assertAlmostEqual(round(float(nets[1][0]), 2), 5.04, places=2)
		food_vat = round(14 - 13.08, 2)
		drink_vat = round(6 - 5.04, 2)
		self.assertEqual(food_vat, 0.92)
		self.assertEqual(drink_vat, 0.96)

	def test_odd_gross_never_loses_a_cent(self):
		parts = parse_components(PACKAGE)
		for total in (19.99, 7.00, 0.01, 33.33, 100.05):
			grosses = allocate_gross(total, parts, 2)
			self.assertAlmostEqual(sum(float(g) for g in grosses), total, places=2)

	def german_hotel(self, **prop):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		p = frappe.get_doc({
			"doctype": "Property",
			"property_name": "TEST PKG " + frappe.generate_hash(length=8),
			"country": "Germany", "currency": "EUR",
			"rates_include_tax": 1, **prop,
		}).insert(ignore_permissions=True).name
		rt = frappe.get_doc({
			"doctype": "Room Type", "property": p, "room_type_code": "STD",
			"room_type_name": "Standard", "base_price": 107, "adults_capacity": 2,
		}).insert(ignore_permissions=True).name
		room = frappe.get_doc({
			"doctype": "Room", "property": p, "room_type": rt, "room_number": "101",
		}).insert(ignore_permissions=True).name
		plan = frappe.get_doc({
			"doctype": "Meal Plan", "property": p, "code": "CP",
			"label": "Breakfast", "price_per_adult": 20,
		}).insert(ignore_permissions=True).name
		return p, rt, room, plan

	def book(self, prop, rt, room, plan, meal=True):
		ci = str(add_days(nowdate(), 3))
		co = str(add_days(nowdate(), 4))
		name = create_booking(
			property=prop, room_type=rt, check_in_date=ci, check_out_date=co,
			guest_name="Package Guest", adults=1,
			meal_plan=plan if meal else None, room=room,
		)["reservation"]
		return frappe.get_doc("Reservation", name), ci

	def meals(self, res, night):
		post_room_night(frappe.get_doc("Reservation", res.name), night)
		folio = frappe.get_doc("Folio", {"reservation": res.name})
		return folio, [c for c in folio.charges if c.charge_type == "Meal Plan"
		               and not c.get("reversal_of")]

	def test_included_breakfast_posts_two_invoice_lines(self):
		prop, rt, room, plan = self.german_hotel()
		res, night = self.book(prop, rt, room, plan)
		folio, lines = self.meals(res, night)
		self.assertEqual(len(lines), 2)
		by_rate = {float(c.gst_rate): c for c in lines}
		self.assertIn(7.0, by_rate)
		self.assertIn(19.0, by_rate)
		self.assertAlmostEqual(float(by_rate[7.0].total), 14.0, places=2)
		self.assertAlmostEqual(float(by_rate[19.0].total), 6.0, places=2)
		self.assertAlmostEqual(round(float(by_rate[7.0].amount), 2), 13.08, places=2)
		self.assertAlmostEqual(round(float(by_rate[19.0].amount), 2), 5.04, places=2)
		self.assertTrue(lines[0].package_key)
		self.assertEqual(lines[0].package_key, lines[1].package_key)
		inv = folio_invoice(folio.name)
		descs = [row["description"] for row in inv["lines"]
		         if row["charge_type"] == "Meal Plan"]
		self.assertTrue(any("Food" in d for d in descs), descs)
		self.assertTrue(any("Beverages" in d for d in descs), descs)
		rates = {row["rate"] for row in inv["tax_summary"]}
		self.assertIn(7.0, rates)
		self.assertIn(19.0, rates)
		# room stays its own line at 7%; breakfast is not hidden inside it
		rooms = [c for c in folio.charges if c.charge_type == "Room"]
		self.assertEqual(len(rooms), 1)
		self.assertAlmostEqual(float(rooms[0].gst_rate), 7.0, places=2)

	def test_india_meal_plan_stays_one_line(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		p = frappe.get_doc({
			"doctype": "Property",
			"property_name": "TEST IN PKG " + frappe.generate_hash(length=6),
			"country": "India", "currency": "INR",
		}).insert(ignore_permissions=True).name
		rt = frappe.get_doc({
			"doctype": "Room Type", "property": p, "room_type_code": "STD",
			"room_type_name": "Standard", "base_price": 3000, "adults_capacity": 2,
		}).insert(ignore_permissions=True).name
		room = frappe.get_doc({
			"doctype": "Room", "property": p, "room_type": rt, "room_number": "101",
		}).insert(ignore_permissions=True).name
		plan = frappe.get_doc({
			"doctype": "Meal Plan", "property": p, "code": "CP",
			"label": "Breakfast", "price_per_adult": 400,
		}).insert(ignore_permissions=True).name
		res, night = self.book(p, rt, room, plan)
		_folio, lines = self.meals(res, night)
		self.assertEqual(len(lines), 1)
		self.assertFalse(lines[0].get("package_key"))

	def test_adding_breakfast_later_posts_the_package(self):
		prop, rt, room, plan = self.german_hotel()
		res, night = self.book(prop, rt, room, plan, meal=False)
		open_folio(res)
		res.meal_plan = plan
		res.save(ignore_permissions=True)
		_folio, lines = self.meals(res, night)
		self.assertEqual(len(lines), 2)
		self.assertAlmostEqual(sum(float(c.total) for c in lines), 20.0, places=2)

	def test_voiding_one_component_voids_the_package(self):
		prop, rt, room, plan = self.german_hotel()
		res, night = self.book(prop, rt, room, plan)
		folio, lines = self.meals(res, night)
		void_charge(folio.name, lines[0].name, "Breakfast cancelled")
		folio.reload()
		live = [c for c in folio.charges if c.charge_type == "Meal Plan"
		        and not c.get("reversal_of")
		        and not any(v.reversal_of == c.name for v in folio.charges)]
		self.assertEqual(live, [])
		self.assertAlmostEqual(
			sum(float(c.total) for c in folio.charges if c.charge_type == "Meal Plan"),
			0.0, places=2)

	def test_removing_breakfast_before_the_night_posts_nothing(self):
		prop, rt, room, plan = self.german_hotel()
		res, night = self.book(prop, rt, room, plan)
		open_folio(res)
		res.meal_plan = None
		res.save(ignore_permissions=True)
		_folio, lines = self.meals(res, night)
		self.assertEqual(lines, [])

	def test_hotel_can_change_the_split(self):
		prop, rt, room, plan = self.german_hotel()
		doc = frappe.get_doc("Meal Plan", plan)
		doc.package_components = json.dumps([
			{"label": "Food", "share": 80, "rate": 7},
			{"label": "Beverages", "share": 20, "rate": 19},
		])
		doc.save(ignore_permissions=True)
		res, night = self.book(prop, rt, room, plan)
		_folio, lines = self.meals(res, night)
		by_rate = {float(c.gst_rate): c for c in lines}
		self.assertAlmostEqual(float(by_rate[7.0].total), 16.0, places=2)
		self.assertAlmostEqual(float(by_rate[19.0].total), 4.0, places=2)

	def test_pos_breakfast_package_posts_two_lines(self):
		from kamra import pos
		prop, rt, room, plan = self.german_hotel()
		outlet = frappe.get_doc({
			"doctype": "POS Outlet", "property": prop, "outlet_name": "Breakfast",
			"outlet_type": "Restaurant", "gst_rate": 7, "prices_include_tax": 1,
		}).insert(ignore_permissions=True).name
		item = frappe.get_doc({
			"doctype": "Menu Item", "property": prop, "outlet": outlet,
			"item_name": "Breakfast", "category": "Food", "price": 20,
			"available": 1, "package_components": PACKAGE,
		}).insert(ignore_permissions=True).name
		order = pos.create_order(outlet, [{"menu_item": item, "qty": 1}])
		doc = frappe.get_doc("POS Order", order["order"])
		live = [it for it in doc.items if not it.voided]
		self.assertEqual(len(live), 2)
		self.assertEqual({it.item_name for it in live},
		                 {"Food", "Beverages"})
		self.assertTrue(live[0].package_key)
		self.assertEqual(live[0].package_key, live[1].package_key)
		self.assertAlmostEqual(pos.bill_data(doc.name)["grand_total"], 20.0, places=1)
		pos.void_item(doc.name, live[0].name, "Guest cancelled breakfast")
		doc.reload()
		self.assertTrue(all(it.voided for it in doc.items))
