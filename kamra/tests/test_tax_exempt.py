"""A tax-exempt guest or company (a diplomat, an SEZ unit, an exempt body):
their stay starts exempt, its bills charge no tax and say why, lifting the
exemption puts the tax back, and the Guest ledger follows every change."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, nowdate

from kamra.api import create_booking, set_tax_exempt
from kamra.authz import perm_roles
from kamra.folio import post_room_night, void_charge

TAX = 12


class TestTaxExempt(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		self.prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST TAXEX " + frappe.generate_hash(length=8),
			"country": "India", "currency": "INR", "gst_mode": "Fixed",
			"rates_include_tax": 0}).insert(ignore_permissions=True).name
		self.rt = frappe.get_doc({"doctype": "Room Type", "property": self.prop,
			"room_type_code": "STD", "room_type_name": "Standard", "base_price": 3000,
			"tax_percent": TAX, "adults_capacity": 2}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": self.prop, "room_type": self.rt,
			"room_number": "101"}).insert(ignore_permissions=True)

	def day(self, i):
		return str(add_days(nowdate(), i))

	def book(self, **kw):
		name = create_booking(self.prop, self.rt, self.day(0), self.day(2), "Embassy Guest",
		                      **kw)["reservation"]
		return frappe.get_doc("Reservation", name)

	def folio(self, res):
		return frappe.get_doc("Folio", {"reservation": res.name, "folio_type": "Guest"})

	def ledger_net(self, folio):
		return flt(frappe.db.sql(
			"""SELECT COALESCE(SUM(debit - credit), 0) FROM `tabFolio Ledger Entry`
			   WHERE folio = %s AND source_doctype = 'Folio Charge'""", folio)[0][0])

	def assert_ledger_matches(self, folio):
		self.assertAlmostEqual(self.ledger_net(folio.name),
		                       sum(flt(c.total) for c in folio.charges), places=2)

	def test_company_exemption_flows_to_the_stay_and_its_bill(self):
		company = frappe.get_doc({"doctype": "Corporate Account",
			"company_name": "TEST SEZ " + frappe.generate_hash(length=6)}).insert().name
		set_tax_exempt("Corporate Account", company, 1, "SEZ LUT ARN AD290000000001")
		res = self.book(company=company)
		self.assertEqual(res.tax_exempt, 1)
		self.assertEqual(res.tax_exempt_reason, "SEZ LUT ARN AD290000000001")
		self.assertEqual(flt(res.tax_amount), 0)
		self.assertAlmostEqual(flt(res.amount_after_tax), flt(res.amount_before_tax), places=2)

		post_room_night(res, self.day(0))
		folio = self.folio(res)
		self.assertEqual(folio.tax_exempt, 1)
		self.assertEqual(folio.tax_exempt_reason, "SEZ LUT ARN AD290000000001")
		room = next(c for c in folio.charges if c.charge_type == "Room")
		self.assertEqual(flt(room.gst_rate), 0)
		self.assertEqual(flt(room.tax_exempted_rate), TAX)
		self.assertEqual(flt(folio.tax_total), 0)
		self.assert_ledger_matches(folio)

	def test_lifting_and_granting_on_a_stay_rerates_the_bill(self):
		res = self.book()
		self.assertEqual(res.tax_exempt, 0)
		taxed_total = flt(res.amount_after_tax)
		post_room_night(res, self.day(0))
		folio = self.folio(res)
		room = next(c for c in folio.charges if c.charge_type == "Room")
		self.assertEqual(flt(room.gst_rate), TAX)

		out = set_tax_exempt("Reservation", res.name, 1, "Diplomat, MEA card 1234")
		self.assertEqual(out["lines"], 1)
		folio.reload()
		self.assertEqual(flt(folio.tax_total), 0)
		self.assertEqual(folio.tax_exempt_reason, "Diplomat, MEA card 1234")
		self.assert_ledger_matches(folio)
		res.reload()
		self.assertEqual(flt(res.tax_amount), 0)

		# a charge posted while exempt bills 0%; its void books back alike
		post_room_night(res, self.day(1))
		folio.reload()
		second = [c for c in folio.charges if c.charge_type == "Room"][-1]
		self.assertEqual(flt(second.gst_rate), 0)
		void_charge(folio.name, second.name, "wrong night")
		folio.reload()
		reversal = folio.charges[-1]
		self.assertEqual(flt(reversal.tax_exempted_rate), TAX)

		set_tax_exempt("Reservation", res.name, 0, "Card expired")
		folio.reload()
		self.assertEqual(folio.tax_exempt, 0)
		self.assertIsNone(folio.tax_exempt_reason)
		# every line is taxed again; the voided pair still nets to nothing
		self.assertTrue(all(flt(c.gst_rate) == TAX for c in folio.charges))
		self.assertAlmostEqual(flt(folio.tax_total), flt(room.amount) * TAX / 100, places=2)
		self.assert_ledger_matches(folio)
		res.reload()
		self.assertAlmostEqual(flt(res.amount_after_tax), taxed_total, places=2)

	def test_only_the_endpoint_changes_it(self):
		guest = frappe.get_doc({"doctype": "Guest", "first_name": "Plain",
		                        "tax_exempt": 1, "tax_exempt_reason": "typed"}).insert()
		self.assertEqual(guest.tax_exempt, 0)  # a new profile starts without
		guest.tax_exempt = 1
		with self.assertRaises(frappe.PermissionError):
			guest.save()
		with self.assertRaises(frappe.ValidationError):
			set_tax_exempt("Guest", guest.name, 1, "  ")  # a reason is required
		set_tax_exempt("Guest", guest.name, 1, "UN laissez-passer 77")
		self.assertEqual(frappe.db.get_value("Guest", guest.name, "tax_exempt"), 1)
		res = self.book(guest=guest.name)
		self.assertEqual(res.tax_exempt, 1)

	def test_desk_users_cannot_toggle_it(self):
		roles = perm_roles("Folio", "exempt_tax")
		self.assertIn("Hotel Admin", roles)
		self.assertIn("Finance", roles)
		self.assertNotIn("Front Desk", roles)
