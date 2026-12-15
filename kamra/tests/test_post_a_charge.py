"""Posting a charge by hand: a charge only ever adds to a bill, so one typed as
"Discount" is refused (it put the discount on top of what the guest owes)."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, nowdate

from kamra import api
from kamra.folio import open_folio


class TestPostACharge(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		self.prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST CHARGE " + frappe.generate_hash(length=8),
			"country": "Indonesia", "currency": "IDR"}).insert(ignore_permissions=True).name
		rt = frappe.get_doc({"doctype": "Room Type", "property": self.prop,
			"room_type_code": "SPQ", "room_type_name": "Superior Queen", "base_price": 330000,
			"tax_percent": 10, "adults_capacity": 2}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": self.prop, "room_type": rt,
			"room_number": "201", "housekeeping_status": "Clean"}).insert(ignore_permissions=True)
		self.res = api.create_booking(self.prop, rt, nowdate(), str(add_days(nowdate(), 1)),
		                              "Charge Guest", adults=2)["reservation"]
		self.folio = open_folio(frappe.get_doc("Reservation", self.res))

	def balance(self):
		return flt(frappe.db.get_value("Folio", self.folio, "balance"))

	def test_a_discount_cannot_be_posted_as_a_charge(self):
		before = self.balance()
		with self.assertRaisesRegex(frappe.ValidationError, "allowance"):
			api.add_folio_charge(self.folio, "Discount", "Promo", 50000, gst_rate=10)
		self.assertEqual(self.balance(), before)

	def test_nor_through_the_stay(self):
		before = self.balance()
		with self.assertRaisesRegex(frappe.ValidationError, "allowance"):
			api.post_stay_charge(self.res, "Discount", "Promo", 50000, gst_rate=10)
		self.assertEqual(self.balance(), before)

	def test_other_charges_post_as_before(self):
		before = self.balance()
		api.add_folio_charge(self.folio, "Laundry", "Pressing", 50000, gst_rate=10)
		api.post_stay_charge(self.res, "Misc", "Lost key", 100000)
		self.assertAlmostEqual(self.balance() - before, 155000, delta=0.01)

	def test_a_tax_inclusive_charge_takes_the_tax_out(self):
		# #879: 55,000 with 10% in it is 50,000 plus 5,000 tax, not 60,500
		before = self.balance()
		api.add_folio_charge(self.folio, "Laundry", "Pressing", 55000,
		                     gst_rate=10, tax_inclusive=1)
		self.assertAlmostEqual(self.balance() - before, 55000, delta=0.01)
		row = frappe.get_doc("Folio", self.folio).charges[-1]
		self.assertAlmostEqual(flt(row.amount), 50000, delta=0.01)
		self.assertAlmostEqual(flt(row.total), 55000, delta=0.01)
