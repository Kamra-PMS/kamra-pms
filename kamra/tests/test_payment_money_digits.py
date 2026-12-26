"""Every way money is paid, refunded or checked keeps the currency's decimals.

A hotel in dinars owes and pays in fils; a few fils short is not paid, and a
few fils over is too much. Two-decimal currencies behave as before.
"""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from kamra import api, checkin, deposit, ledger, printing, public_api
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

	def test_a_website_booking_answers_with_its_exact_total(self):
		room = make_room(PROP, self.rt, "102")
		self.assertTrue(room)
		frappe.db.set_value("Property", PROP, "booking_engine_enabled", 1)
		frappe.db.set_value("Room Type", self.rt, "base_price", self.owed)
		frappe.clear_document_cache("Property", PROP)
		frappe.clear_document_cache("Room Type", self.rt)
		frappe.cache().delete_value("kamra:rate_limit:book_rooms:127.0.0.1")
		res = public_api.book(
			property=PROP, check_in_date=add_days(nowdate(), 5),
			check_out_date=add_days(nowdate(), 6), guest_name="Fils Guest",
			phone="+96550000001",
			rooms=[{"room_type": self.rt, "adults": 1, "children": 0}] * 2)
		stored = sum(float(frappe.db.get_value("Reservation", r, "amount_after_tax"))
		             for r in res["reservations"])
		self.assertAlmostEqual(res["amount_after_tax"], stored, places=6)
		self.assertAlmostEqual(
			res["balance_at_hotel"], res["amount_after_tax"] - res["advance_due"],
			places=6)

	def test_an_advance_still_held_is_exact(self):
		res, folio = self.stay(status="Confirmed")
		api.add_folio_payment(folio, "Cash", self.owed, kind="Advance")
		row = frappe.get_doc("Folio", folio).payments[-1].name
		self.assertAlmostEqual(ledger._advance_held(folio, row), self.owed, places=6)

	def test_a_cancellation_percentage_is_exact(self):
		stay = frappe._dict(property=PROP, amount_before_tax=self.owed * 2)
		self.assertAlmostEqual(folio_mod.percent_fee(stay, 50), self.owed, places=6)

	def test_a_discount_can_take_the_whole_open_balance(self):
		doc = frappe._dict(property=PROP, balance=self.owed)
		lines = [{"amount": self.owed * 3, "gst_rate": 0}]
		capped = api._cap_discount_to_open_balance(doc, lines)
		self.assertAlmostEqual(capped[0]["amount"], self.owed, places=6)

	def test_the_statement_runs_to_the_exact_balance(self):
		rows = api._folio_statement([{
			"posting_date": TODAY, "row": "a", "charge_type": "Misc",
			"description": "x", "transaction_code": None, "gl_code": None,
			"total": self.owed, "gst_amount": 0}], [], self.digits)
		self.assertAlmostEqual(rows[-1]["balance"], self.owed, places=6)

	def test_the_printed_bill_shows_the_fils(self):
		ticket = {"kind": "Bill", "money_digits": self.digits, "property_name": "x",
		          "items": [{"item_name": "Tea", "qty": 1, "amount": self.owed}],
		          "subtotal": self.owed, "total": self.owed, "grand_total": self.owed}
		self.assertIn(f"{self.owed:.{self.digits}f}".encode(), printing.escpos(ticket))

	def test_a_payment_term_asks_for_the_exact_share(self):
		term = frappe._dict(percent=50, amount=0, status="Received", due_date=None)
		booking = frappe._dict(property=PROP, grand_total=self.owed * 2,
		                       payment_terms=[term])
		from kamra.kamra.doctype.venue_booking.venue_booking import VenueBooking
		VenueBooking._payment_terms(booking)
		self.assertAlmostEqual(term.amount, self.owed, places=6)

	def test_what_a_stay_owes_is_exact(self):
		res, _folio = self.stay(self.owed)
		due = api._stay_balances([res.name])[res.name]
		self.assertAlmostEqual(due["due"], self.owed, places=6)

	def test_a_one_night_fee_is_exact(self):
		res, _folio = self.stay(status="Confirmed")
		# the night's rate is priced elsewhere; the preview must not cut it
		with patch("kamra.folio.policy_fee", return_value=self.owed):
			self.assertAlmostEqual(
				api.cancellation_preview(res.name)["one_night_fee"], self.owed, places=6)


class TestPayDigitsUSD(PayDigitsBase, AuditTestCase):
	currency, owed, step = "USD", 12.34, 0.01
	digits = 2
	properties = (PROP,)


class TestPayDigitsKWD(PayDigitsBase, AuditTestCase):
	currency, owed, step = "KWD", 12.345, 0.001
	digits = 3
	properties = (PROP,)
