"""City tax beyond the flat amount (#730): a different amount per room type,
children exempt by age, and an exemption set or lifted after booking."""

from __future__ import annotations

import frappe

from kamra import folio as folio_mod
from kamra.api import set_levy_exempt
from kamra.pricing import quote
from kamra.tests.audit_fixtures import (
	TODAY,
	AuditTestCase,
	d,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

PROP = "UT City Tax Tiers"


class CityTaxTiersTestCase(AuditTestCase):
	properties = (PROP,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP, country="Germany", currency="EUR", business_date=TODAY)
		self.rt = make_room_type(PROP, "STD", base_price=100, free_child_age=2,
		                         children_capacity=2)
		make_room(PROP, self.rt, "101")
		self.suite = make_room_type(PROP, "STE", base_price=200, room_levy_amount=5)
		make_room(PROP, self.suite, "201")

	def levy(self, basis="Per person per night", amount=3, age=0):
		frappe.db.set_value("Property", PROP, {
			"room_levy_basis": basis, "room_levy_amount": amount, "room_levy_percent": 0,
			"room_levy_child_exempt_age": age, "room_levy_taxable": 0,
			"rates_include_levy": 0, "rates_include_tax": 0})
		frappe.clear_document_cache("Property", PROP)

	def levy_lines(self, res):
		return [float(a) for a in frappe.get_all(
			"Folio Charge", filters={"reservation": res.name, "charge_type": "Room Levy"},
			order_by="creation asc", pluck="amount")]

	def bill(self, res, nights):
		res = frappe.get_doc("Reservation", res.name)
		folio_mod.open_folio(res)
		for i in range(nights):
			folio_mod.post_room_night(res, d(i))
		return res

	def test_a_room_type_has_its_own_amount(self):
		self.levy("Per night", 3)
		q = lambda rt: quote(PROP, rt, d(0), d(2), 2, 0, check_restrictions=False)["room_levy"]  # noqa: E731
		self.assertEqual(q(self.rt), 6.0)  # no amount of its own: the property's
		self.assertEqual(q(self.suite), 10.0)
		res = self.bill(make_reservation(PROP, self.suite, d(0), d(2)), 2)
		self.assertEqual(self.levy_lines(res), [5.0, 5.0])

	def test_children_over_the_exempt_age_pay(self):
		self.levy(age=10)
		occupants = [{"full_name": "Kid", "age": 8}, {"full_name": "Teen", "age": 12}]
		res = make_reservation(PROP, self.rt, d(0), d(1), children=2, occupants=occupants)
		self.assertEqual(res.billable_children(), 2)
		self.assertEqual(res.levy_free_children(), 1)
		q = quote(PROP, self.rt, d(0), d(1), 2, 2, check_restrictions=False, levy_free_children=1)
		self.assertEqual(q["room_levy"], 9.0)  # 2 adults + the teen
		self.assertEqual(self.levy_lines(self.bill(res, 1)), [9.0])  # the bill is the quote

	def test_unset_age_changes_nothing(self):
		self.levy(age=0)
		occupants = [{"full_name": "Kid", "age": 8}]
		res = make_reservation(PROP, self.rt, d(0), d(1), children=1, occupants=occupants)
		self.assertEqual(res.levy_free_children(), 0)
		self.assertNotIn("levy_free_children", res.quote_inputs())
		self.assertEqual(self.levy_lines(self.bill(res, 1)), [9.0])

	def test_exempt_after_booking_voids_and_lifting_posts_again(self):
		self.levy()
		res = self.bill(make_reservation(PROP, self.rt, d(0), d(3)), 2)
		self.assertEqual(self.levy_lines(res), [6.0, 6.0])
		with self.assertRaises(frappe.ValidationError):
			set_levy_exempt(res.name, 1)  # no reason
		out = set_levy_exempt(res.name, 1, "business traveller")
		self.assertEqual(out["voided"], 2)
		self.assertEqual(sum(self.levy_lines(res)), 0)  # lines and their reversals net out
		res = frappe.get_doc("Reservation", res.name)
		folio_mod.post_room_night(res, d(2))
		self.assertEqual(sum(self.levy_lines(res)), 0)  # the next night is exempt too
		self.assertEqual(set_levy_exempt(res.name, 0, "no longer")["posted"], 3)  # nights 0-2
		self.assertEqual(sum(self.levy_lines(res)), 18.0)
