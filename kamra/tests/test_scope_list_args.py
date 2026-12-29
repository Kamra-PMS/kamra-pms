"""Record names inside list arguments are scope-checked like single ones: a
user limited to property A reaches none of B's folios or ingredients by
putting the name in a list, in any shape the endpoint would still read."""

from __future__ import annotations

from unittest.mock import patch

import frappe

from kamra import authz, banquet, inventory
from kamra import folio as folio_mod
from kamra.ledger import batch_post_charge
from kamra.tests.audit_fixtures import (
	PROP_A,
	PROP_B,
	TODAY,
	AuditTestCase,
	d,
	ensure_user,
	guest_folio,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)
from kamra.tests.test_billing_approvals_split import set_setting

DESK = "ut.scopelist.desk@test.local"
FNB = "ut.scopelist.fnb@test.local"


class ScopeListArgsTestCase(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		for p in (PROP_A, PROP_B):
			make_property(p, business_date=TODAY)
			set_setting(p, "use_cashier_tills", 0)
		self.outlet = frappe.get_doc({
			"doctype": "POS Outlet", "property": PROP_A, "outlet_name": "UT Scope Cafe",
			"outlet_type": "Restaurant", "gst_rate": 5}).insert(ignore_permissions=True).name
		self.ing_b = frappe.get_doc({
			"doctype": "Ingredient", "property": PROP_B, "ingredient_name": "UT Scope Saffron",
			"uom": "g", "cost_per_unit": 5000}).insert(ignore_permissions=True).name

	def as_limited(self, email, role):
		ensure_user(email, [role])
		frappe.get_doc({"doctype": "User Permission", "user": email, "allow": "Property",
		                "for_value": PROP_A}).insert(ignore_permissions=True)
		frappe.clear_cache(user=email)
		frappe.set_user(email)  # nosemgrep: frappe-setuser -- the user under test

	def test_values_reads_every_shape_the_endpoints_read(self):
		self.assertEqual(authz._values(' \n["F-1", "F-2"]'), ["F-1", "F-2"])
		self.assertEqual(authz._values("F-1"), ["F-1"])
		self.assertEqual(authz._values(None), [])
		for bad in ('[{"name": "F-1"}]', [{"name": "F-1"}], ' {"name": "F-1"}', [["F-1"]], [True]):
			with self.subTest(bad=bad), self.assertRaises(frappe.PermissionError):
				authz._values(bad)

	def test_batch_charge_reaches_no_folio_of_another_property(self):
		rt = make_room_type(PROP_B, "STD")
		res = make_reservation(PROP_B, rt, d(-1), d(1), status="Checked In",
		                       room=make_room(PROP_B, rt, "901"))
		folio_mod.post_remaining_nights(res)
		folio_b = guest_folio(res.name)
		before = frappe.db.count("Folio Charge", {"parent": folio_b})
		self.as_limited(DESK, "Front Desk")
		for folios in (f'["{folio_b}"]', f' ["{folio_b}"]', f'\n["{folio_b}"]',
		               f'[{{"name": "{folio_b}"}}]', [{"name": folio_b}]):
			with self.subTest(folios=folios), self.assertRaises(frappe.PermissionError):
				batch_post_charge(folios, "Minibar", 1)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		self.assertEqual(frappe.db.count("Folio Charge", {"parent": folio_b}), before)

	def test_banquet_dish_takes_no_ingredient_of_another_property(self):
		self.as_limited(DESK, "Front Desk")
		with self.assertRaisesRegex(frappe.ValidationError, "another property"):
			banquet.save_dish(PROP_A, "UT Probe", recipe=[{"ingredient": self.ing_b, "qty": 2}])

	def test_menu_item_recipe_takes_no_ingredient_of_another_property(self):
		with self.assertRaisesRegex(frappe.ValidationError, "another property"):
			frappe.get_doc({
				"doctype": "Menu Item", "property": PROP_A, "outlet": self.outlet,
				"item_name": "UT Scope Tea", "price": 20,
				"recipe": [{"ingredient": self.ing_b, "qty": 1}]}).insert(ignore_permissions=True)

	def test_stock_rows_take_no_ingredient_of_another_property(self):
		self.as_limited(FNB, "F&B Manager")
		row = {"ingredient": self.ing_b, "qty": 1, "cost_per_unit": 1}
		with self.assertRaisesRegex(frappe.ValidationError, "another property"):
			inventory.receive_stock(PROP_A, self.outlet, [row])
		with self.assertRaisesRegex(frappe.ValidationError, "another property"):
			inventory.adjust_stock(PROP_A, self.outlet,
			                       [{"ingredient": self.ing_b, "counted_qty": 5}], note="count")
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		self.assertEqual(frappe.db.get_value("Ingredient", self.ing_b, "cost_per_unit"), 5000)
		self.assertFalse(frappe.db.exists("Ingredient Stock", {"ingredient": self.ing_b}))

	def test_a_function_and_a_menu_take_no_dish_of_another_property(self):
		def new(doctype, prop, **values):
			return frappe.get_doc({"doctype": doctype, "property": prop, **values}).insert(
				ignore_permissions=True)
		dish_a = new("Banquet Dish", PROP_A, dish_name="UT Scope Soup A").name
		dish_b = new("Banquet Dish", PROP_B, dish_name="UT Scope Soup B").name
		menu = new("Banquet Menu", PROP_A, menu_name="UT Scope Menu", rate_per_pax=500)
		menu_b = new("Banquet Menu", PROP_B, menu_name="UT Scope Menu B", rate_per_pax=500).name
		venue = new("Venue", PROP_A, venue_name="UT Scope Hall", capacity=50).name
		fn = new("Venue Booking", PROP_A, venue=venue, customer_name="UT Scope", event_date=d(5),
		         event_type="Conference", attendees=10).name
		self.assertEqual(banquet.compose_menu(fn, menu.name, [{"dish": dish_a, "course": "Main"}])["chosen"], 1)
		with self.assertRaises(frappe.PermissionError):
			banquet.compose_menu(fn, menu.name, [{"dish": dish_b, "course": "Main"}])
		with self.assertRaisesRegex(frappe.ValidationError, "another property"):
			banquet.compose_menu(fn, menu_b, [])
		menu.append("dish_options", {"course": "Main", "dish": dish_b})
		with self.assertRaises(frappe.PermissionError):
			menu.save(ignore_permissions=True)

	def test_a_plain_edit_books_no_guest_of_another_property(self):
		rt_a, rt_b = make_room_type(PROP_A, "STD"), make_room_type(PROP_B, "STD")
		make_room(PROP_A, rt_a, "801")
		theirs = make_reservation(PROP_B, rt_b, d(1), d(2)).guest
		ours = make_reservation(PROP_A, rt_a, d(1), d(2))
		self.as_limited(DESK, "Front Desk")
		with patch.object(authz, "generic_edit", return_value=True):
			doc = frappe.get_doc({
				"doctype": "Reservation", "property": PROP_A, "room_type": rt_a, "guest": theirs,
				"check_in_date": d(3), "check_out_date": d(4), "adults": 1})
			with self.assertRaises(frappe.PermissionError):
				doc.insert()
			doc = frappe.get_doc("Reservation", ours.name)
			doc.guest = theirs
			with self.assertRaises(frappe.PermissionError):
				doc.save()
			doc = frappe.get_doc("Reservation", ours.name)
			doc.special_requests = "Late arrival"
			doc.save()
		self.assertFalse(authz.can_see_guest(theirs))
