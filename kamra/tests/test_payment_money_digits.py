"""Every way money is paid, refunded or checked keeps the currency's decimals.

A hotel in dinars owes and pays in fils; a few fils short is not paid, and a
few fils over is too much. Two-decimal currencies behave as before.
"""

from __future__ import annotations

import frappe

from kamra import api, checkin, deposit, public_api
from kamra import banquet_ops as ops
from kamra import folio as folio_mod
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

PROP = "UT Pay Fils"


class PayDigitsBase:
	currency: str
	owed: float  # a bill in this currency's own money
	step: float  # its smallest unit kept in a calculation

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

	def stay(self, amount=None, status="Checked In"):
		res = make_reservation(PROP, self.rt, d(-1), d(1), status=status,
		                       room=self.room)
		folio = guest_folio(res.name) or folio_mod.open_folio(
			frappe.get_doc("Reservation", res.name))
		if amount:
			api.add_folio_charge(folio, "Misc", "UT bill", amount, gst_rate=0)
		return res, folio

	def balance(self, folio):
		return float(frappe.db.get_value("Folio", folio, "balance"))

	def advance_paid(self, res):
		return float(frappe.db.get_value("Reservation", res.name, "advance_paid") or 0)

	def test_a_voided_advance_leaves_the_exact_advance(self):
		res, folio = self.stay(status="Confirmed")  # the advance is still held
		for amount in (self.owed, self.owed):
			api.add_folio_payment(folio, "Cash", amount, kind="Advance")
		frappe.db.set_value("Reservation", res.name, "advance_paid",
		                    round(self.owed * 2, 3))
		row = frappe.get_doc("Folio", folio).payments[-1].name
		api.void_folio_payment(folio, row, reason="typed twice")
		self.assertAlmostEqual(self.advance_paid(res), self.owed, places=6)

	def test_the_guest_sees_exactly_what_is_due(self):
		res, _folio = self.stay(self.owed)
		# the two nights not yet on the bill are due too
		nights = 2100
		self.assertAlmostEqual(
			public_api._guest_bill(res)["balance_due"], round(nights + self.owed, 3),
			places=6)

	def test_a_link_one_step_over_the_balance_is_refused(self):
		_res, folio = self.stay(self.owed)
		with self.assertRaisesRegex(frappe.ValidationError, "more than the balance"):
			api.folio_payment_link(folio, amount=round(self.owed + 2 * self.step, 3))

	def test_a_refund_one_step_over_what_is_due_is_refused(self):
		_res, folio = self.stay(self.owed)
		api.add_folio_payment(folio, "Cash", round(self.owed * 2, 3))
		with self.assertRaisesRegex(frappe.ValidationError, "due back"):
			api.refund_folio_payment(
				folio, amount=round(self.owed + 2 * self.step, 3), mode="Cash",
				reason="over")

	def test_a_no_show_credit_is_exact(self):
		res, folio = self.stay()
		api.add_folio_payment(folio, "Cash", self.owed)
		self.assertAlmostEqual(folio_mod.no_show_credit(res.name), self.owed, places=6)

	def test_an_allowance_takes_off_exactly_what_was_typed(self):
		_res, folio = self.stay(self.owed)
		api.post_allowance(folio, self.owed, reason="Service complaint")
		self.assertAlmostEqual(self.balance(folio), 0, places=6)

	def test_a_bill_still_owing_a_step_gets_no_interim_invoice(self):
		_res, folio = self.stay(self.owed)
		api.add_folio_payment(folio, "Cash", round(self.owed - 4 * self.step, 3))
		with self.assertRaisesRegex(frappe.ValidationError, "Settle the balance"):
			folio_mod.part_settle(folio)

	def test_a_bill_still_owing_a_few_steps_cannot_be_closed(self):
		_res, folio = self.stay(self.owed)
		api.add_folio_payment(folio, "Cash", round(self.owed - 5 * self.step, 3))
		with self.assertRaisesRegex(frappe.ValidationError, "still owed"):
			folio_mod.close_folio(folio)

	def test_a_deposit_a_few_steps_short_is_not_collected(self):
		res, _folio = self.stay()
		frappe.get_doc({"doctype": "Property Setting", "property": PROP,
		                "setting_key": "security_deposit_amount",
		                "value": str(self.owed)}).insert(ignore_permissions=True)
		clear_cache(PROP)
		frappe.db.set_value("Property", PROP, "security_deposit_amount", self.owed)
		frappe.clear_document_cache("Property", PROP)
		short = round(self.owed - 5 * self.step, 3)
		deposit.collect_deposit(res.name, short)
		self.assertFalse(deposit.deposit_satisfied(res.name))
		self.assertAlmostEqual(
			deposit.deposit_state(res.name)["due"], 5 * self.step, places=6)


class TestPayDigitsUSD(PayDigitsBase, AuditTestCase):
	currency, owed, step = "USD", 12.34, 0.01
	properties = (PROP,)


class TestPayDigitsKWD(PayDigitsBase, AuditTestCase):
	currency, owed, step = "KWD", 12.345, 0.001
	properties = (PROP,)
