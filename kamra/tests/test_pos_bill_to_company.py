"""A restaurant bill settled to a company's account (city ledger).

pos.bill_to_company: the bill goes on an Account folio, moves to the
company's receivables with credit control, and closes with an invoice that
names the company. cancel_order takes it back off with a credit note while
the company has paid none of it. A supervisor approves both; an agent can't.
"""

from __future__ import annotations

from unittest.mock import patch

import frappe

from kamra import credit, ledger, pos
from kamra.tests import test_credit_control as cc
from kamra.tests import test_folio_leaks as leaks
from kamra.settings import clear_cache
from kamra.tests.audit_fixtures import PROP_A, TODAY, AuditTestCase, make_property


def _open(account):
	return {r["folio"]: r for r in ledger.city_ledger_open_folios(account)}


class POSBillToCompanyTestCase(AuditTestCase):
	properties = (PROP_A,)
	terms = cc.CreditControlTestCase.terms
	outlet = leaks.FolioLeaksTestCase.outlet

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_A, business_date=TODAY)
		frappe.db.delete("Property Setting", {"property": PROP_A})
		clear_cache(PROP_A)
		if not frappe.db.exists("Corporate Account", cc.COMPANY):
			frappe.get_doc({"doctype": "Corporate Account",
			                "company_name": cc.COMPANY}).insert(ignore_permissions=True)
		frappe.db.set_value("Corporate Account", cc.COMPANY, "credit_allowed", 1)
		self.company = cc.COMPANY
		self.account = ledger._ar_account(PROP_A, self.company)
		frappe.db.set_value("City Ledger Account", self.account,
		                    {"credit_limit": 0, "restricted": 0, "disabled": 0})

	def tearDown(self):
		super().tearDown()
		clear_cache(PROP_A)

	def order(self, qty=1):
		outlet, dosa, _gin = self.outlet()
		self.outlet_name = outlet
		return pos.create_order(outlet, [{"menu_item": dosa, "qty": qty}],
		                        table_no="T1")["order"]

	def test_bill_goes_on_the_company_account(self):
		order = self.order()  # 200 + 5% tax
		out = pos.bill_to_company(order, self.account)
		self.assertAlmostEqual(out["total"], 210, 2)
		doc = frappe.get_doc("POS Order", order)
		self.assertEqual((doc.status, doc.posted_to_folio, doc.paid), ("Delivered", 1, 0))
		folio = frappe.get_doc("Folio", out["folio"])
		self.assertEqual((folio.folio_type, folio.status), ("Account", "Closed"))
		self.assertEqual(folio.invoice_number, out["invoice_number"])
		# on the company's receivables, its statement reference is the bill
		item = _open(self.account)[out["folio"]]
		self.assertAlmostEqual(item["outstanding"], 210, 2)
		self.assertEqual(frappe.db.get_value(
			"City Ledger Entry", {"folio": out["folio"], "kind": "Invoice"}, "reference"), order)
		self.assertAlmostEqual(cc._balance(out["folio"]), 0, 2)
		self.assertAlmostEqual(leaks._net(out["folio"], "Guest"), 0, 2)
		self.assertAlmostEqual(leaks._net(out["folio"], "AR"), 210, 2)
		self.assertAlmostEqual(float(frappe.db.get_value(
			"City Ledger Account", self.account, "balance")), 210, 2)
		# the printed bill and the till name the company
		bill = pos.bill_data(order)
		self.assertEqual(bill["bill_to"]["company"], self.company)
		self.assertEqual(bill["bill_to"]["invoice_number"], out["invoice_number"])
		self.assertAlmostEqual(bill["grand_total"], 210, 2)
		self.assertEqual(pos.order_detail(order)["state"], "company")
		listed = pos.orders_list(self.outlet_name)
		self.assertEqual(listed["counts"]["company"], 1)
		self.assertAlmostEqual(listed["totals"]["by_mode"]["Company"], 200, 2)
		# closed: no second settle, no refund at the till
		with self.assertRaises(frappe.ValidationError):
			pos.bill_to_company(order, self.account)
		with self.assertRaises(frappe.ValidationError):
			pos.pay_order(order, "Cash")

	def test_credit_control_blocks_and_leaves_the_bill_open(self):
		cc.set_setting(PROP_A, "credit_control", "Block")
		self.terms(limit=100)
		order = self.order()
		with self.assertRaises(credit.CreditBlocked):
			pos.bill_to_company(order, self.account)
		doc = frappe.get_doc("POS Order", order)
		self.assertEqual((doc.status, doc.posted_to_folio), ("Placed", 0))
		self.assertFalse(_open(self.account))
		self.assertFalse(frappe.db.exists("Folio", {"property": PROP_A,
		                                            "folio_type": "Account"}))
		out = pos.bill_to_company(order, self.account,
		                          credit_override_reason="GM approved")
		self.assertAlmostEqual(_open(self.account)[out["folio"]]["outstanding"], 210, 2)

	def test_refusals(self):
		order = self.order()
		with patch("kamra.pos._agent_call", return_value=True), \
				self.assertRaises(pos.SupervisorRequired):
			pos.bill_to_company(order, self.account)
		with patch("kamra.authz.is_supervisor", return_value=False), \
				patch("kamra.pos._agent_call", return_value=False), \
				self.assertRaisesRegex(pos.SupervisorRequired, "SUPERVISOR_REQUIRED"):
			pos.bill_to_company(order, self.account)
		frappe.db.set_value("City Ledger Account", self.account,
		                    {"restricted": 1, "restricted_reason": "Disputed"})
		with self.assertRaisesRegex(frappe.ValidationError, "restricted"):
			pos.bill_to_company(order, self.account)
		self.assertNotIn(self.account, [r.account for r in pos.company_accounts(PROP_A)])
		frappe.db.set_value("City Ledger Account", self.account, "restricted", 0)
		self.assertIn(self.account, [r.account for r in pos.company_accounts(PROP_A)])
		self.assertEqual(frappe.db.get_value("POS Order", order, "status"), "Placed")

	def test_cancel_takes_it_off_the_account(self):
		order = self.order(qty=2)  # 400 + 20
		out = pos.bill_to_company(order, self.account)
		with patch("kamra.pos._agent_call", return_value=True), \
				self.assertRaises(pos.SupervisorRequired):
			pos.cancel_order(order, reason="Wrong company")
		res = pos.cancel_order(order, reason="Wrong company")
		self.assertAlmostEqual(res["credited"], 420, 2)
		self.assertEqual(frappe.db.get_value("POS Order", order, "status"), "Cancelled")
		self.assertAlmostEqual(_open(self.account)[out["folio"]]["outstanding"], 0, 2)
		self.assertAlmostEqual(leaks._net(out["folio"], "AR"), 0, 2)
		self.assertAlmostEqual(float(frappe.db.get_value(
			"City Ledger Account", self.account, "balance")), 0, 2)
		self.assertTrue(frappe.db.exists("Credit Note", {"folio": out["folio"]}))
		self.assertEqual(pos.order_detail(order)["state"], "cancelled")
		with self.assertRaises(frappe.ValidationError):
			pos.cancel_order(order, reason="again")

	def test_cancel_refused_once_the_company_paid(self):
		order = self.order()
		out = pos.bill_to_company(order, self.account)
		ledger.city_ledger_settle(self.account, 100)
		with self.assertRaisesRegex(frappe.ValidationError, "Receivables"):
			pos.cancel_order(order, reason="Wrong company")
		self.assertAlmostEqual(_open(self.account)[out["folio"]]["outstanding"], 110, 2)
		self.assertEqual(frappe.db.get_value("POS Order", order, "status"), "Delivered")
