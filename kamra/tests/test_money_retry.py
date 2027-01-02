"""Pressing a money button again after a lost reply posts it once: the same
idempotency_key answers with what was already saved."""

from __future__ import annotations

import frappe

from kamra import api, cashier, deposit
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


class MoneyRetryTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_A, business_date=TODAY)
		self.till = cashier.open_session(PROP_A, 500)["name"]

	def entries(self, kind):
		return frappe.db.count("Cashier Transaction", {"session": self.till, "kind": kind})

	def test_till_entries_post_once_per_key(self):
		for _ in range(2):
			cashier.post_paid_out(PROP_A, 40, "Taxi", idempotency_key="paid-1")
			cashier.cash_drop(PROP_A, 25, "safe", idempotency_key="drop-1")
			voucher = cashier.post_petty_cash(
				PROP_A, 15, "Shop", "Miscellaneous", "Tea", idempotency_key="petty-1")["voucher"]
		self.assertEqual(self.entries("Paid Out"), 1)
		self.assertEqual(self.entries("Drop"), 1)
		self.assertEqual(self.entries("Petty Cash"), 1)
		self.assertTrue(voucher)
		# another key is another entry, and no key behaves as before
		cashier.post_paid_out(PROP_A, 40, "Taxi", idempotency_key="paid-2")
		cashier.post_paid_out(PROP_A, 40, "Taxi")
		cashier.post_paid_out(PROP_A, 40, "Taxi")
		self.assertEqual(self.entries("Paid Out"), 4)

	def test_a_bank_deposit_posts_once_per_key(self):
		office, other = (cashier.save_terminal(PROP_A, name, kind="Cash Office")["name"]
		                 for name in ("Safe", "Back Safe"))
		for safe in (office, other):
			cashier.cash_drop(PROP_A, 100, to_terminal=safe)
			cashier.receive_transfer(frappe.db.get_value(
				"Cash Transfer", {"to_terminal": safe, "status": "Pending"}))

		def banked():
			return frappe.db.count("Cash Transfer", {"from_terminal": office, "kind": "Bank Deposit"})

		# the whole safe: a retry must answer, not say the safe is short
		first = cashier.bank_deposit(office, 100, idempotency_key="bank-1")
		again = cashier.bank_deposit(office, 100, idempotency_key="bank-1")
		self.assertEqual(again["transfer"], first["transfer"])
		self.assertEqual(again["safe"]["balance"], 0)
		self.assertEqual(banked(), 1)
		# the same key never stands for another amount or another safe
		for safe, amount in ((office, 60), (other, 100)):
			with self.assertRaises(frappe.ValidationError) as reused:
				cashier.bank_deposit(safe, amount, idempotency_key="bank-1")
			self.assertIn("already used", str(reused.exception))
		self.assertEqual(banked(), 1)
		self.assertEqual(cashier._safe_balance(other)["balance"], 100)
		# two deposits of one amount are two deposits, with their own keys or none
		cashier.bank_deposit(other, 30, idempotency_key="bank-2")
		cashier.bank_deposit(other, 30, idempotency_key="bank-3")
		cashier.bank_deposit(other, 20)
		cashier.bank_deposit(other, 20)
		self.assertEqual(cashier._safe_balance(other)["balance"], 0)

	def test_a_folio_refund_from_check_out_posts_once_per_key(self):
		rt = make_room_type(PROP_A, "STD", base_price=1000)
		stay = make_reservation(PROP_A, rt, d(-1), d(2), status="Checked In",
		                        room=make_room(PROP_A, rt, "102"))
		folio = guest_folio(stay.name)
		api.add_folio_payment(folio, 80, "Cash")

		def refunds():
			return frappe.db.count("Folio Payment", {"parent": folio, "amount": ("<", 0)})

		for _ in range(2):
			api.refund_folio_payment(folio, 20, "Cash", "Overpaid", idempotency_key="out-1")
		self.assertEqual(refunds(), 1)
		api.refund_folio_payment(folio, 20, "Cash", "Overpaid", idempotency_key="out-2")
		self.assertEqual(refunds(), 2)

	def test_a_part_deposit_refund_posts_once_per_key(self):
		rt = make_room_type(PROP_A, "STD", base_price=1000)
		stay = make_reservation(PROP_A, rt, d(-1), d(2), status="Checked In",
		                        room=make_room(PROP_A, rt, "101"))
		folio = guest_folio(stay.name)
		deposit.collect_deposit(stay.name, 100, mode="Cash")
		for _ in range(2):
			api.refund_security_deposit(stay.name, 40, idempotency_key="dep-1")
		refunds = frappe.get_all("Folio Payment", {"parent": folio, "amount": ("<", 0)})
		self.assertEqual(len(refunds), 1)
		self.assertEqual(deposit.deposit_state(stay.name)["held"], 60)
