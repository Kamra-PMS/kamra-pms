"""Folio tabs (notes, documents, audit) and add-ons from the catalogue that
post as a charge or as a credit (a minus line with its tax reversed)."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, nowdate

from kamra import api, folio_tabs
from kamra.folio import open_folio
from kamra.tests.test_billing_approvals_split import set_setting


class TestFolioTabs(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		self.prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST TABS " + frappe.generate_hash(length=8),
			"country": "Indonesia", "currency": "IDR"}).insert(ignore_permissions=True).name
		frappe.db.set_value("Property", self.prop, "require_cashier_pin", 0)
		set_setting(self.prop, "allowance_approval", "Off")
		rt = frappe.get_doc({"doctype": "Room Type", "property": self.prop,
			"room_type_code": "SPQ", "room_type_name": "Superior Queen", "base_price": 330000,
			"tax_percent": 10, "adults_capacity": 2}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": self.prop, "room_type": rt,
			"room_number": "201", "housekeeping_status": "Clean"}).insert(ignore_permissions=True)
		self.rt = rt
		self.res = api.create_booking(self.prop, rt, nowdate(), str(add_days(nowdate(), 1)),
		                              "Tabs Guest", adults=2)["reservation"]
		self.folio = open_folio(frappe.get_doc("Reservation", self.res))
		self.credit = self._addon("Spa voucher", 100000, "Credit")
		self.charge = self._addon("Sunset tour", 50000, "Charge")

	def _addon(self, name, price, posts_as):
		return frappe.get_doc({"doctype": "Experience", "property": self.prop,
			"experience_name": name, "price": price, "gst_rate": 10,
			"posts_as": posts_as, "show_on_booking_page": 1}).insert(ignore_permissions=True)

	def balance(self):
		return flt(frappe.db.get_value("Folio", self.folio, "balance"))

	def test_credit_addon_posts_a_minus_line_with_its_tax_reversed(self):
		before = self.balance()
		out = api.post_addon(self.folio, self.credit.name, qty=2)
		self.assertTrue(out.get("serial"))  # an allowance, with its voucher serial
		line = frappe.get_doc("Folio", self.folio).charges[-1]
		self.assertEqual(line.charge_type, "Allowance")
		self.assertEqual(flt(line.amount), -200000)
		self.assertEqual(flt(line.gst_rate), 10)
		self.assertEqual(flt(line.gst_amount), -20000)
		self.assertAlmostEqual(before - self.balance(), 220000, delta=0.01)

	def test_credit_goes_through_the_allowance_approval(self):
		set_setting(self.prop, "allowance_approval", "Hotel Admin")
		set_setting(self.prop, "allowance_approval_above", 100)
		before = self.balance()
		# a manager's own credit above the line is signed with their PIN
		with self.assertRaisesRegex(frappe.ValidationError, "PIN"):
			api.post_addon(self.folio, self.credit.name)
		self.assertEqual(self.balance(), before)

	def test_charge_addon_posts_a_plus_line(self):
		before = self.balance()
		api.post_addon(self.folio, self.charge.name)
		line = frappe.get_doc("Folio", self.folio).charges[-1]
		self.assertEqual((line.charge_type, flt(line.amount)), ("Misc", 50000))
		self.assertAlmostEqual(self.balance() - before, 55000, delta=0.01)

	def test_credit_needs_the_billing_permission(self):
		user = "tabs-auditor@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "Aud",
			                "send_welcome_email": 0,
			                "roles": [{"role": "Night Auditor"}]}).insert(ignore_permissions=True)
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- test fixture
		try:
			with self.assertRaises(frappe.PermissionError):
				api.post_addon(self.folio, self.credit.name)
		finally:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture

	def test_credit_is_never_sold_at_booking(self):
		self.assertEqual(self.credit.show_on_booking_page, 0)
		offered = [e["name"] for e in api.booking_options(self.prop)["experiences"]]
		self.assertIn(self.charge.name, offered)
		self.assertNotIn(self.credit.name, offered)
		res = api.create_booking(self.prop, self.rt, str(add_days(nowdate(), 3)),
		                         str(add_days(nowdate(), 4)), "Addon Guest", adults=1,
		                         addons=[{"experience": self.credit.name, "qty": 1}])
		self.assertFalse(frappe.get_doc("Reservation", res["reservation"]).addons)

	def test_addon_of_another_property_is_refused(self):
		other = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST TABS O " + frappe.generate_hash(length=8),
			"country": "Indonesia", "currency": "IDR"}).insert(ignore_permissions=True).name
		x = frappe.get_doc({"doctype": "Experience", "property": other,
			"experience_name": "Elsewhere", "price": 1, "gst_rate": 10,
			"posts_as": "Credit"}).insert(ignore_permissions=True)
		with self.assertRaisesRegex(frappe.ValidationError, "not offered"):
			api.post_addon(self.folio, x.name)

	def test_notes_documents_and_audit(self):
		folio_tabs.add_folio_note(self.folio, "Company PO <42> to follow")
		frappe.get_doc({"doctype": "File", "file_name": "po.txt", "content": b"PO 42",
		                "is_private": 1, "attached_to_doctype": "Folio",
		                "attached_to_name": self.folio}).insert(ignore_permissions=True)
		api.add_folio_charge(self.folio, "Laundry", "Pressing", 50000, gst_rate=10)
		tabs = folio_tabs.folio_tabs(self.folio)
		self.assertEqual(tabs["notes"][0]["note"], "Company PO <42> to follow")
		self.assertTrue(tabs["notes"][0]["by"])
		self.assertEqual(tabs["documents"][0]["file_name"], "po.txt")
		whats = [e["what"] for e in tabs["audit"]]
		self.assertIn("post_charge", whats)
		# the logged charge is not listed twice from the folio's saved changes
		self.assertFalse(any(e["what"] == "line_posted" and "Pressing" in e["detail"]
		                     for e in tabs["audit"]))
