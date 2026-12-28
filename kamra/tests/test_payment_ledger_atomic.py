"""A payment, a refund, a charge and its ledger posting are one write.

If the Folio Ledger Entry cannot be written, the folio row and the till
entry go too and the caller gets the error: the folio and the ledger never
disagree. And folio_reconciliation checks each payment row has its own
posting, so a payment and its refund that both missed the ledger (they net
to nothing) are still reported.
"""

from __future__ import annotations

from unittest.mock import patch

import frappe

from kamra import api, ledger
from kamra import folio as folio_mod
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	guest_folio,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)


def _boom(*args, **kwargs):
	raise RuntimeError("UT ledger down")


class PaymentLedgerAtomicTestCase(AuditTestCase):
	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_A, business_date=TODAY)
		rt = make_room_type(PROP_A, "STD", base_price=1000)
		res = make_reservation(PROP_A, rt, d(-1), d(2), status="Checked In",
		                       room=make_room(PROP_A, rt, "101"))
		self.folio = guest_folio(res.name)
		api.add_folio_charge(self.folio, "Laundry", "UT laundry", 500, gst_rate=0)

	def ledger_net(self):
		return float(frappe.db.sql(
			"""SELECT COALESCE(SUM(debit - credit), 0) FROM `tabFolio Ledger Entry`
			   WHERE folio = %s AND ledger IN ('Guest', 'Deposit')""",
			self.folio)[0][0])

	def assert_in_step(self, payments: int):
		self.assertEqual(frappe.db.count("Folio Payment", {"parent": self.folio}), payments)
		bal = float(frappe.db.get_value("Folio", self.folio, "balance"))
		self.assertAlmostEqual(self.ledger_net(), bal, places=2)
		self.assertTrue(ledger.folio_reconciliation(PROP_A)["in_balance"])

	def test_failed_ledger_write_records_no_payment(self):
		tills = frappe.db.count("Cashier Transaction", {"folio": self.folio})
		with patch("kamra.ledger.write_ledger_entry", side_effect=_boom), \
				self.assertRaisesRegex(RuntimeError, "UT ledger down"):
			api.add_folio_payment(self.folio, "Cash", 200)
		self.assert_in_step(payments=0)
		self.assertEqual(frappe.db.count("Cashier Transaction", {"folio": self.folio}), tills)
		self.assertAlmostEqual(
			float(frappe.db.get_value("Folio", self.folio, "balance")), 500, places=2)

	def test_failed_ledger_write_records_no_refund(self):
		api.add_folio_payment(self.folio, "Cash", 600)  # 100 over
		with patch("kamra.ledger.write_ledger_entry", side_effect=_boom), \
				self.assertRaisesRegex(RuntimeError, "UT ledger down"):
			api.refund_folio_payment(self.folio, 100, "Cash", reason="UT over-collected")
		self.assert_in_step(payments=1)
		self.assertAlmostEqual(
			float(frappe.db.get_value("Folio", self.folio, "balance")), -100, places=2)

	def test_failed_ledger_write_records_no_charge(self):
		with patch("kamra.ledger.write_ledger_entry", side_effect=_boom), \
				self.assertRaisesRegex(RuntimeError, "UT ledger down"):
			api.add_folio_charge(self.folio, "Laundry", "UT second", 300, gst_rate=0)
		self.assertEqual(frappe.db.count("Folio Charge", {"parent": self.folio}), 1)
		self.assertAlmostEqual(
			float(frappe.db.get_value("Folio", self.folio, "balance")), 500, places=2)
		self.assert_in_step(payments=0)

	def test_reconciliation_reports_a_missing_payment_and_refund_pair(self):
		# both rows written past the ledger: they cancel out, so the folio
		# still nets to what the ledger says
		doc = frappe.get_doc("Folio", self.folio)
		for kind, amount in (("Payment", 300), ("Refund", -300)):
			doc.append("payments", {"posting_date": TODAY, "payment_kind": kind,
			                        "mode": "Cash", "amount": amount})
		folio_mod._recalculate(doc)
		doc.save(ignore_permissions=True)
		self.assertAlmostEqual(self.ledger_net(), float(doc.balance), places=2)
		rec = ledger.folio_reconciliation(PROP_A)
		self.assertFalse(rec["in_balance"])
		self.assertEqual(rec["folios_out"], 0)
		self.assertEqual(rec["unposted_payments"], 2)
		self.assertEqual({p["payment"] for p in rec["payments"]},
		                 {p.name for p in doc.payments})
		self.assertFalse(ledger.ledger_balances(PROP_A)["in_balance"])
