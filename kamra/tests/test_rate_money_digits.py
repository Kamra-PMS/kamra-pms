"""A room night priced before tax keeps the currency's own decimals.

A room at 12.345 dinars is billed 12.345, not 12.35. Two-decimal currencies
keep the rates they had.
"""

from __future__ import annotations

from kamra import api
from kamra.pricing import room_rate_digits
from kamra.tests.audit_fixtures import (
	TODAY,
	AuditTestCase,
	d,
	make_property,
	make_room,
	make_room_type,
)
import frappe

PROP = "UT Rate Fils"


class RateDigitsBase:
	currency: str
	price: float
	digits: int

	def setUp(self):
		super().setUp()
		make_property(PROP, currency=self.currency, country="Kuwait",
		              business_date=TODAY)
		self.rt = make_room_type(PROP, "STD", base_price=self.price)
		frappe.db.set_value("Room Type", self.rt, "base_price", self.price)
		frappe.clear_document_cache("Room Type", self.rt)
		make_room(PROP, self.rt, "101")

	def test_a_stay_is_quoted_and_billed_at_the_rate(self):
		self.assertEqual(room_rate_digits(PROP), self.digits)
		q = api.get_quote(PROP, self.rt, d(3), d(5), adults=1, children=0)
		self.assertAlmostEqual(float(q["amount_before_tax"]), self.price * 2, places=6)


class TestRateDigitsUSD(RateDigitsBase, AuditTestCase):
	currency, price, digits = "USD", 12.34, 2
	properties = (PROP,)


class TestRateDigitsKWD(RateDigitsBase, AuditTestCase):
	currency, price, digits = "KWD", 12.345, 3
	properties = (PROP,)
