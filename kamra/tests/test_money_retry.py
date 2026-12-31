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
