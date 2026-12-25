"""The till takes, records and counts money in the currency's own decimals.

A restaurant in dinars (KWD, BHD, OMR, JOD) charges fils: a bill of 12.345 is
paid as 12.345, and the drawer holding it closes with nothing over or short.
Whole-unit and two-decimal currencies get the figures they got before.
"""

from __future__ import annotations

import frappe

from kamra import cashier, pos
from kamra.settings import clear_cache
from kamra.tests.audit_fixtures import PROP_A, TODAY, AuditTestCase, make_property

OUTLET = "UT Fils Cafe"


class TillDigitsBase:
	currency: str
	calc: int  # decimals a calculation keeps
	price: float  # a menu price as this currency writes it
	tax_price: float

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		# a country whose pack names no notes and coins: any value counts
		make_property(PROP_A, currency=self.currency, country="Kuwait",
		              business_date=TODAY)
		frappe.db.delete("Property Setting", {"property": PROP_A})
		clear_cache(PROP_A)
		self.outlet = frappe.db.get_value(
			"POS Outlet", {"property": PROP_A, "outlet_name": OUTLET}
		) or frappe.get_doc({
			"doctype": "POS Outlet", "property": PROP_A, "outlet_name": OUTLET,
			"outlet_type": "Restaurant", "gst_rate": 0,
		}).insert(ignore_permissions=True).name

	def tearDown(self):
		super().tearDown()
		clear_cache(PROP_A)

	def order(self, price, tax=0):
		frappe.db.set_value("POS Outlet", self.outlet, "gst_rate", tax)
		item = frappe.get_doc({
			"doctype": "Menu Item", "property": PROP_A, "outlet": self.outlet,
			"item_name": f"UT {frappe.generate_hash(length=6)}", "category": "Food",
			"price": price, "is_veg": 1, "available": 1, "prep_station": "Kitchen",
		}).insert(ignore_permissions=True).name
		return pos.create_order(self.outlet, [{"menu_item": item, "qty": 1}],
		                        table_no="T1")["order"]

	def till(self):
		return cashier.open_session(PROP_A, opening_float=0)["name"]

	def paid(self, order):
		return tuple(float(v or 0) for v in frappe.db.get_value(
			"POS Order", order, ["paid_amount", "paid_tax"]))

	def taken(self, order):
		return float(frappe.db.get_value(
			"Cashier Transaction", {"pos_order": order, "kind": "Payment"}, "amount"))

	def r(self, value):
		return round(value, self.calc)

	def test_a_bill_is_paid_exactly(self):
		self.till()
		order = self.order(self.price)
		self.assertEqual(pos.bill_data(order)["money_digits"], self.calc)
		pos.pay_order(order, "Cash")
		self.assertEqual(self.paid(order)[0], self.price)
		self.assertEqual(self.taken(order), self.price)

	def test_the_tax_on_a_bill_keeps_its_decimals(self):
		# unrounded bill totals: with rounding on, the tax line carries it
		frappe.get_doc({"doctype": "Property Setting", "property": PROP_A,
		                "setting_key": "round_bill_total", "value": "false"}
		               ).insert(ignore_permissions=True)
		clear_cache(PROP_A)
		self.till()
		price = self.tax_price  # its 10% is no half, whichever way it rounds
		order = self.order(price, tax=10)
		tax = self.r(price / 10)
		total = self.r(price + tax)
		self.assertAlmostEqual(pos.bill_data(order)["grand_total"], total, places=6)
		pos.pay_order(order, "Cash")
		self.assertAlmostEqual(self.paid(order)[0], total, places=6)
		self.assertAlmostEqual(self.paid(order)[1], tax, places=6)

	def test_the_drawer_closes_even(self):
		till = self.till()
		for _n in range(2):
			pos.pay_order(self.order(self.price), "Cash")
		due = self.r(self.price * 2)
		report = cashier.session_report(till)
		cash = next(m for m in report["by_method"] if m["mode"] == "Cash")
		self.assertAlmostEqual(cash["receipts"], due, places=6)
		self.assertAlmostEqual(cash["system"], due, places=6)
		closed = cashier.close_session(till, counted_cash=due)
		self.assertAlmostEqual(float(closed["variance"]), 0, places=6)
		cash = next(m for m in cashier.session_report(till)["by_method"] if m["mode"] == "Cash")
		self.assertAlmostEqual(cash["variance"], 0, places=6)

	def test_a_small_payment_reaches_the_stored_till_total(self):
		till = self.till()
		pos.pay_order(self.order(10), "Cash")
		cashier.current_session(PROP_A)
		pos.pay_order(self.order(0.003), "Cash")
		cashier.current_session(PROP_A)
		self.assertAlmostEqual(
			float(frappe.db.get_value("Cashier Session", till, "expected_cash")),
			self.r(10 + self.r(0.003)), places=6)


class TestTillDigitsUGX(TillDigitsBase, AuditTestCase):
	currency, calc, price = "UGX", 2, 12000
	tax_price = 12000
	properties = (PROP_A,)


class TestTillDigitsUSD(TillDigitsBase, AuditTestCase):
	currency, calc, price = "USD", 2, 12.35
	tax_price = 12.34
	properties = (PROP_A,)


class TestTillDigitsKWD(TillDigitsBase, AuditTestCase):
	currency, calc, price = "KWD", 3, 12.345
	tax_price = 12.346
	properties = (PROP_A,)

	def test_a_count_by_note_keeps_the_fils(self):
		rows = cashier.cash_count_rows(PROP_A, {"0.005": 1, "0.25": 1})
		self.assertEqual(sum(r["amount"] for r in rows), 0.255)

	def test_a_count_a_few_fils_from_the_total_is_refused(self):
		till = self.till()
		with self.assertRaisesRegex(frappe.ValidationError, "count by note"):
			cashier.close_session(till, counted_cash=0.253, cash_count={"0.25": 1})
