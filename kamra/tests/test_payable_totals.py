"""A bill is a total somebody can pay (#753).

The folio rounds its total to the currency's smallest unit (nearest, half up)
and shows the difference as a Rounding line outside the tax base. Folds in
the whole-unit cases of #743 (leishen8806): a 10 JPY charge at 5% closes when
fully collected, and tax inside the price does not get worse.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

import frappe

from kamra import api
from kamra import folio as folio_mod
from kamra import ledger, pos
from kamra.pricing import quote
from kamra.tests.audit_fixtures import (
	TODAY,
	AuditTestCase,
	d,
	guest_folio,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

PROP = "UT Payable Totals"


def bill(amounts, rate, paid=0, status="Open"):
	"""A folio in memory: charges at one tax rate, one payment."""
	return frappe._dict(
		property=PROP, status=status,
		charges=[frappe._dict(amount=a, gst_rate=rate, gst_amount=0, total=0)
		         for a in amounts],
		payments=[frappe._dict(amount=paid)] if paid else [])


class PayableTotalsTestCase(AuditTestCase):
	properties = (PROP,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")

	def prop(self, currency):
		make_property(PROP, currency=currency, business_date=TODAY)

	def total(self, currency, amounts, rate, paid=0):
		self.prop(currency)
		f = bill(amounts, rate, paid)
		folio_mod._recalculate(f)
		return f

	# the issue's table ----------------------------------------------------

	def test_idr_night_plus_tax(self):
		f = self.total("IDR", [333333], 10, paid=366666)
		self.assertEqual(f.grand_total, 366666)
		self.assertAlmostEqual(f.rounding_adjustment, -0.3, places=6)
		self.assertAlmostEqual(f.tax_total, 33333.3, places=6)  # tax untouched
		self.assertEqual(f.balance, 0)

	def test_jpy_night_plus_tax_rounds_up(self):
		f = self.total("JPY", [9999], 5, paid=10499)
		self.assertEqual(f.grand_total, 10499)
		self.assertAlmostEqual(f.rounding_adjustment, 0.05, places=6)
		self.assertEqual(f.balance, 0)

	def test_743_ten_yen_at_five_percent(self):
		f = self.total("JPY", [10], 5, paid=11)  # 10.5 half up
		self.assertEqual((f.grand_total, f.balance), (11, 0))
		self.assertEqual(f.tax_total, 0.5)

	def test_kwd_keeps_three_decimals(self):
		f = self.total("KWD", [45.125], 5, paid=47.381)
		self.assertEqual(f.grand_total, 47.381)
		self.assertEqual(f.balance, 0)

	def test_usd_sub_cent_noise_goes(self):
		f = self.total("USD", [100.1, 136.2025], 0, paid=236.30)
		self.assertEqual(f.grand_total, 236.30)
		self.assertEqual(f.balance, 0)

	def test_two_decimal_exact_bill_unchanged(self):
		f = self.total("USD", [50], 5)
		self.assertEqual((f.grand_total, f.rounding_adjustment), (52.5, 0))

	# tax inside the price must not get worse -------------------------------

	def test_tax_inside_price_bills_as_entered(self):
		for price in (10000, 12000, 11000):
			f = self.total("JPY", [round(price / 1.1, 6)], 10, paid=price)
			self.assertEqual(f.grand_total, price)
			self.assertEqual(f.balance, 0, price)

	# the off switch, and invoices that are already issued --------------------

	def test_off_switch_keeps_every_decimal(self):
		self.prop("IDR")
		with patch("kamra.settings.get_setting", return_value=0):
			f = bill([333333], 10)
			folio_mod._recalculate(f)
		self.assertEqual(f.rounding_adjustment, 0)
		self.assertAlmostEqual(f.grand_total, 366666.3, places=6)

	def test_closed_folio_is_never_re_rounded(self):
		self.prop("JPY")
		f = bill([10], 5, status="Closed")
		folio_mod._recalculate(f)
		self.assertEqual((f.rounding_adjustment, f.grand_total), (0, 10.5))

	# one meaning of "settled" -------------------------------------------------

	def test_settle_tolerance(self):
		self.prop("USD")
		self.assertEqual(ledger.settle_tolerance(PROP), 0.01)
		self.prop("JPY")
		self.assertEqual(ledger.settle_tolerance(PROP), 0.5)

	# POS: the bill's tax carries the rounding ---------------------------------

	def test_pos_bill_is_payable(self):
		self.prop("IDR")
		real = frappe.db.get_value

		def get_value(doctype, *a, **kw):
			return 10 if doctype == "POS Outlet" else real(doctype, *a, **kw)

		order = frappe._dict(property=PROP, outlet="X", nc=0, order_total=82727.28)
		with patch.object(frappe.db, "get_value", side_effect=get_value):
			rate, tax = pos._bill_tax(order)
		self.assertEqual(rate, 10)
		self.assertEqual(round(82727.28 + tax, 2), 91000)

	# on a real folio: closes, and the ledger balances -----------------------

	def test_folio_closes_and_ledger_balances(self):
		self.prop("JPY")
		rt = make_room_type(PROP, "STD", base_price=100)
		room = make_room(PROP, rt, "101")
		res = make_reservation(PROP, rt, d(-1), d(1), status="Checked In", room=room)
		folio = guest_folio(res.name)
		api.add_folio_charge(folio, "Laundry", "UT rounding", 10, gst_rate=5)
		doc = frappe.get_doc("Folio", folio)
		self.assertEqual(doc.rounding_adjustment, 0.5)
		self.assertEqual(doc.tax_total, 0.5)
		api.add_folio_payment(folio, "Cash", doc.balance)
		self.assertTrue(folio_mod.close_folio(folio).startswith("INV-"))
		doc.reload()
		self.assertEqual(doc.balance, 0)
		net = frappe.db.sql(
			"""SELECT COALESCE(SUM(debit - credit), 0) FROM `tabFolio Ledger Entry`
			   WHERE folio = %s AND ledger = 'Guest'""", folio)[0][0]
		self.assertAlmostEqual(float(net), 0, places=6)
		code = ledger.ROUNDING_CODE[0]
		self.assertTrue(frappe.db.exists(
			"Folio Ledger Entry", {"folio": folio, "transaction_code": code}))
		self.assertEqual(Decimal(str(doc.rounding_adjustment)), Decimal("0.5"))

	# the booked total is the bill total ----------------------------------------

	def test_quote_and_booking_total_what_the_folio_totals(self):
		self.prop("JPY")
		rt = make_room_type(PROP, "STD", base_price=9999)
		q = quote(PROP, rt, d(0), d(1), 2, 0, check_restrictions=False)
		self.assertEqual(q["amount_after_tax"], round(q["amount_after_tax"]))
		self.assertAlmostEqual(
			q["amount_after_tax"] - q["rounding_adjustment"],
			q["amount_before_tax"] + q["tax_amount"], places=6)
		f = bill([q["amount_before_tax"]], 0)
		f.charges.append(frappe._dict(amount=q["tax_amount"], gst_rate=0))
		folio_mod._recalculate(f)
		self.assertEqual(f.grand_total, q["amount_after_tax"])

	def test_off_switch_leaves_the_booked_total(self):
		self.prop("IDR")
		with patch("kamra.settings.get_setting", return_value=0):
			self.assertEqual(ledger.booked_total(PROP, 601.818), 601.818)
			self.assertEqual(ledger.settle_tolerance(PROP), 0.01)
			self.assertEqual(ledger.rounding_slack(PROP), 0)
