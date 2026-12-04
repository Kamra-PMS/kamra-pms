"""A fixed room levy: city tax per person per night or per night (#730).

Much of Europe charges city tax as a fixed amount per person and night,
sometimes only for the first N nights, with children or business travellers
exempt. The levy keeps its % mode; these pin the fixed modes on the quote
and on the folio lines the night audit posts.
"""

from __future__ import annotations

import frappe

from kamra import folio as folio_mod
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

PROP = "UT City Tax"


class CityTaxTestCase(AuditTestCase):
	properties = (PROP,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP, country="Germany", currency="EUR", business_date=TODAY)
		self.rt = make_room_type(PROP, "STD", base_price=100)
		self.room = make_room(PROP, self.rt, "101")

	def levy(self, basis, amount=3, max_nights=0, children_exempt=0, pct=0):
		frappe.db.set_value("Property", PROP, {
			"room_levy_basis": basis, "room_levy_amount": amount,
			"room_levy_percent": pct, "room_levy_max_nights": max_nights,
			"room_levy_children_exempt": children_exempt, "room_levy_taxable": 0,
			"rates_include_levy": 1, "rates_include_tax": 0})
		frappe.clear_document_cache("Property", PROP)

	def quoted(self, nights, adults=2, children=0, **kw):
		return quote(PROP, self.rt, d(0), d(nights), adults, children,
		             check_restrictions=False, **kw)["room_levy"]

	def posted(self, nights, **fields):
		res = make_reservation(PROP, self.rt, d(0), d(nights), **fields)
		folio_mod.open_folio(res)
		for i in range(nights):
			folio_mod.post_room_night(res, d(i))
		return [float(a) for a in frappe.get_all(
			"Folio Charge", filters={"reservation": res.name, "charge_type": "Room Levy"},
			order_by="posting_date asc", pluck="amount")]

	def test_per_person_per_night(self):
		self.levy("Per person per night")
		self.assertEqual(self.quoted(3), 18.0)  # 2 people x 3 nights x 3
		self.assertEqual(self.posted(3), [6.0, 6.0, 6.0])

	def test_children_count_unless_exempt(self):
		self.levy("Per person per night")
		self.assertEqual(self.quoted(1, adults=2, children=1), 9.0)
		self.levy("Per person per night", children_exempt=1)
		self.assertEqual(self.quoted(1, adults=2, children=1), 6.0)

	def test_per_night_ignores_the_party(self):
		self.levy("Per night", amount=5)
		self.assertEqual(self.quoted(2, adults=3), 10.0)
		self.assertEqual(self.posted(2), [5.0, 5.0])

	def test_max_nights(self):
		self.levy("Per night", amount=5, max_nights=2)
		self.assertEqual(self.quoted(4), 10.0)
		self.assertEqual(self.posted(4), [5.0, 5.0])

	def test_exempt_stay(self):
		self.levy("Per person per night")
		self.assertEqual(self.quoted(2, levy_exempt=True), 0.0)
		self.assertEqual(self.posted(2, levy_exempt=1), [])

	def test_fixed_levy_is_never_inside_the_rate(self):
		"""rates_include_levy only means something for a % levy: a fixed one
		is added on top and the room price stays as typed."""
		self.levy("Per night", amount=5, pct=10)
		q = quote(PROP, self.rt, d(0), d(1), 2, 0, check_restrictions=False)
		self.assertEqual(q["room_levy"], 5.0)
		self.assertEqual(round(q["amount_before_tax"], 2), 105.0)

	def test_percent_levy_unchanged(self):
		self.levy("Percent of room rate", pct=10)
		frappe.db.set_value("Property", PROP, "rates_include_levy", 0)
		frappe.clear_document_cache("Property", PROP)
		self.assertEqual(self.posted(1), [10.0])

	def test_infants_pay_no_per_person_levy_on_the_bill(self):
		"""The folio counts children the way the quote does: infants are free."""
		self.levy("Per person per night", 3)
		self.assertEqual(self.quoted(1, adults=2, children=1), 9.0)
		res = make_reservation(PROP, self.rt, d(0), d(1), adults=2, children=2, infants=1)
		self.assertEqual(res.billable_children(), 1)
		folio_mod.open_folio(res)
		folio_mod.post_room_night(res, d(0))
		self.assertEqual([float(a) for a in frappe.get_all(
			"Folio Charge", filters={"reservation": res.name, "charge_type": "Room Levy"},
			pluck="amount")], [9.0])
