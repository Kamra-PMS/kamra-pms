"""A property's own ways to pay (#814): picked at the desk, posted as Other
(non-cash in the till) with the method's name kept on the payment."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra import api
from kamra.folio import open_folio
from kamra.localization import other_payment_methods
from kamra.tests.test_assign_room_setting import set_setting


class TestOtherPaymentMethods(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		self.prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST PAYM " + frappe.generate_hash(length=8),
			"country": "China", "currency": "CNY"}).insert(ignore_permissions=True).name
		rt = frappe.get_doc({"doctype": "Room Type", "property": self.prop,
			"room_type_code": "STD", "room_type_name": "Standard", "base_price": 500,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": self.prop, "room_type": rt,
			"room_number": "101", "housekeeping_status": "Clean"}).insert(ignore_permissions=True)
		res = api.create_booking(self.prop, rt, nowdate(), str(add_days(nowdate(), 1)),
		                         "Pay Guest", adults=1)["reservation"]
		self.folio = open_folio(frappe.get_doc("Reservation", res))
		from kamra.cashier import open_session
		open_session(self.prop, 0)

	def test_names_are_cleaned_and_real_modes_dropped(self):
		set_setting(self.prop, "other_payment_methods",
		            "Alipay via  Lakala\n\nCash\nAlipay via Lakala\nWeChat Pay\nSumUp")
		self.assertEqual(other_payment_methods(self.prop), ["Alipay via Lakala", "SumUp"])

	def test_a_payment_posts_as_other_with_the_name(self):
		set_setting(self.prop, "other_payment_methods", "Alipay via Lakala")
		api.add_folio_payment(self.folio, "Alipay via Lakala", 100, reference="T-1")
		pay = frappe.get_doc("Folio", self.folio).payments[-1]
		self.assertEqual(pay.mode, "Other")
		self.assertEqual(pay.reference, "Alipay via Lakala · T-1")
		self.assertIn("Alipay via Lakala", api.property_locale(self.prop)["other_payment_methods"])

	def test_an_unlisted_name_is_still_refused(self):
		with self.assertRaises(frappe.ValidationError):
			api.add_folio_payment(self.folio, "Made Up Pay", 100)
