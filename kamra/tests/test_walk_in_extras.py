"""A walk-in saves the party the desk was quoted for: the extra guests agreed
above the room's capacity (and their charge) and the pets."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, nowdate

from kamra import api


class TestWalkInExtras(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		self.tomorrow = str(add_days(nowdate(), 1))
		self.prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST WALK " + frappe.generate_hash(length=8),
			"pets_allowed": 1, "pet_charge": 300,
			"pet_charge_basis": "Per night"}).insert(ignore_permissions=True).name
		self.rt = frappe.get_doc({"doctype": "Room Type", "property": self.prop,
			"room_type_code": "TWN", "room_type_name": "Twin", "base_price": 4000,
			"tax_percent": 10, "adults_capacity": 2, "max_extra_beds": 1}
		).insert(ignore_permissions=True).name
		self.room = frappe.get_doc({"doctype": "Room", "property": self.prop,
			"room_type": self.rt, "room_number": "101",
			"housekeeping_status": "Clean"}).insert(ignore_permissions=True).name

	def quote(self, **party):
		return api.get_quote(self.prop, self.rt, nowdate(), self.tomorrow, adults=2, **party)

	def walk_in(self, **party):
		return api.walk_in(self.prop, self.rt, self.room, self.tomorrow, "Walk In Guest",
		                   adults=2, defer_check_in=1, **party)

	def test_the_extra_guest_and_its_charge_are_booked(self):
		quote = self.quote(over_capacity_charge=800)
		self.assertGreater(quote["amount_after_tax"], self.quote()["amount_after_tax"])
		out = self.walk_in(over_capacity_guests=1, over_capacity_charge=800,
		                   over_capacity_reason="Extra bed agreed at the desk")
		res = frappe.get_doc("Reservation", out["reservation"])
		self.assertEqual((res.over_capacity_guests, flt(res.over_capacity_charge)), (1, 800))
		self.assertEqual(res.over_capacity_reason, "Extra bed agreed at the desk")
		self.assertAlmostEqual(flt(res.amount_after_tax), quote["amount_after_tax"], delta=0.01)
		self.assertAlmostEqual(flt(out["amount_after_tax"]), quote["amount_after_tax"], delta=0.01)

	def test_pets_are_booked(self):
		quote = self.quote(pets=1)
		self.assertGreater(quote["amount_after_tax"], self.quote()["amount_after_tax"])
		out = self.walk_in(pets=1)
		res = frappe.get_doc("Reservation", out["reservation"])
		self.assertEqual(res.pets, 1)
		self.assertAlmostEqual(flt(res.amount_after_tax), quote["amount_after_tax"], delta=0.01)

	def test_an_exempt_stay_is_saved_exempt(self):
		frappe.db.set_value("Property", self.prop, "room_levy_percent", 10)
		frappe.clear_document_cache("Property", self.prop)
		exempt = self.quote(levy_exempt=1)["amount_after_tax"]
		self.assertLess(exempt, self.quote()["amount_after_tax"])
		res = frappe.get_doc("Reservation", self.walk_in(levy_exempt=1)["reservation"])
		self.assertEqual(res.levy_exempt, 1)
		self.assertAlmostEqual(flt(res.amount_after_tax), exempt, delta=0.01)
