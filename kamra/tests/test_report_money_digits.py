"""Books, reports, exports and messages show money in the currency's decimals.

A dinar hotel's reports add up to the fils it billed. Two-decimal currencies
read as before.
"""

from __future__ import annotations

import frappe
from frappe.utils import add_days, nowdate

from kamra import (
	accounting,
	api,
	audit_report,
	books,
	cashier,
	night_audit,
	pos,
	sop,
	webhooks,
)
from kamra import folio as folio_mod
from kamra.channel_manager import set_ota_commission
from kamra.localization import words
from kamra.settings import clear_cache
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

PROP = "UT Report Fils"
OUTLET = "UT Report Cafe"


class ReportDigitsBase:
	currency: str
	owed: float
	text: str  # `owed` as a message writes it
	spoken: str

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP, currency=self.currency, country="Kuwait",
		              business_date=TODAY)
		frappe.db.delete("Property Setting", {"property": PROP})
		clear_cache(PROP)
		self.rt = make_room_type(PROP, "STD", base_price=1000)
		self.room = make_room(PROP, self.rt, "101")

	def tearDown(self):
		super().tearDown()
		clear_cache(PROP)

	def stay(self):
		res = make_reservation(PROP, self.rt, d(-1), d(1), status="Checked In",
		                       room=self.room)
		folio = guest_folio(res.name) or folio_mod.open_folio(
			frappe.get_doc("Reservation", res.name))
		api.add_folio_charge(folio, "Misc", "UT bill", self.owed, gst_rate=0)
		return res, folio

	def same(self, got):
		self.assertAlmostEqual(float(got), self.owed, places=6)

	def test_night_audit_lists_the_exact_balance(self):
		_res, folio = self.stay()
		rows = night_audit.check_high_balance(PROP)
		rows = rows["items"] if isinstance(rows, dict) else rows
		if rows:  # only bills over the property's threshold are listed
			self.same(rows[0]["balance"])
		departments = audit_report.departments(PROP, TODAY, TODAY)
		self.same(sum(x["amount"] for x in departments))

	def test_the_till_cash_the_books_show_is_exact(self):
		_res, folio = self.stay()
		cashier.open_session(PROP, opening_float=0)
		api.add_folio_payment(folio, "Cash", self.owed)
		self.same(books.till_cash(PROP))

	def test_an_exported_invoice_is_exact(self):
		res, folio = self.stay()
		api.add_folio_payment(folio, "Bank Transfer", self.owed)
		frappe.db.set_value("Reservation", res.name, "status", "Checked Out")
		api.close_folio(folio)
		out = accounting.export_invoices(PROP, add_days(nowdate(), -1),
		                               add_days(nowdate(), 1))
		self.same(out["totals"]["grand_total"])
		self.same(out["totals"]["taxable"])
		self.same(out["rows"][0]["lines"][0]["total"])

	def test_outlet_sales_are_exact(self):
		outlet = frappe.db.get_value(
			"POS Outlet", {"property": PROP, "outlet_name": OUTLET}
		) or frappe.get_doc({
			"doctype": "POS Outlet", "property": PROP, "outlet_name": OUTLET,
			"outlet_type": "Restaurant", "gst_rate": 0,
		}).insert(ignore_permissions=True).name
		item = frappe.get_doc({
			"doctype": "Menu Item", "property": PROP, "outlet": outlet,
			"item_name": f"UT {frappe.generate_hash(length=6)}", "category": "Food",
			"price": self.owed, "is_veg": 1, "available": 1, "prep_station": "Kitchen",
		}).insert(ignore_permissions=True).name
		cashier.open_session(PROP, opening_float=0)
		order = pos.create_order(outlet, [{"menu_item": item, "qty": 1}],
		                         table_no="T1")["order"]
		pos.pay_order(order, "Cash")
		self.same(pos.orders_list(outlet)["totals"]["sales"])
		self.same(pos.outlet_dashboard(outlet)["gross_sales"])

	def test_a_webhook_carries_the_exact_amount(self):
		self.same(webhooks._money(self.owed, PROP))

	def test_the_channel_commission_is_exact(self):
		res, _folio = self.stay()
		doc = frappe.get_doc("Reservation", res.name)
		doc.db_set("amount_before_tax", self.owed * 10)
		set_ota_commission(doc, 10)
		self.same(frappe.db.get_value("Reservation", res.name, "commission_amount"))

	# five thousandths: five fils to a dinar, half a cent (nothing) to a dollar

	def test_a_few_fils_left_after_check_out_are_flagged(self):
		res, folio = self.stay()
		frappe.db.set_value("Folio", folio, "balance", 0.005)
		frappe.db.set_value("Reservation", res.name, "status", "Checked Out")
		found = night_audit.check_departed_balances(PROP)["items"]
		self.assertEqual(len(found), 1 if self.digits > 2 else 0)

	def test_a_few_fils_of_advance_show_in_the_deposit_ledger(self):
		res = make_reservation(PROP, self.rt, d(0), d(1), status="Confirmed")
		folio = folio_mod.open_folio(res)
		api.add_folio_payment(folio, "Cash", 0.005, kind="Advance")
		found = night_audit._deposit_ledger(PROP, TODAY)["items"]
		self.assertEqual(len(found), 1 if self.digits > 2 else 0)

	def test_a_no_show_credit_of_a_few_fils_is_raised(self):
		res, folio = self.stay()
		frappe.db.set_value("Reservation", res.name, "status", "No Show")
		frappe.db.set_value("Folio", folio, "balance", -0.005)
		found = night_audit.no_show_credits(PROP)
		self.assertEqual(len(found), 1 if self.digits > 2 else 0)

	def test_a_playbook_asked_for_without_the_digits_uses_the_propertys(self):
		out = sop.get_sop(PROP, "deposit", {"deposit": {
			"expected": self.owed, "due": self.owed, "paid": 0, "can_take": True}})
		tips = " ".join(s["tip"] for s in out["steps"])
		self.assertIn(self.text, tips)

	def test_the_desk_playbook_writes_the_exact_amount(self):
		self.assertEqual(sop.format_money("", self.owed, self.digits), self.text)

	def test_the_amount_in_words_keeps_every_decimal(self):
		self.assertEqual(words.amount_in_words(self.owed, self.currency), self.spoken)


class TestReportDigitsUSD(ReportDigitsBase, AuditTestCase):
	currency, owed, digits, text = "USD", 12.34, 2, "12.34"
	spoken = "Dollars Twelve and Thirty Four Cents Only"
	properties = (PROP,)


class TestReportDigitsKWD(ReportDigitsBase, AuditTestCase):
	currency, owed, digits, text = "KWD", 12.345, 3, "12.345"
	spoken = "KWD Twelve point 345 Only"
	properties = (PROP,)
