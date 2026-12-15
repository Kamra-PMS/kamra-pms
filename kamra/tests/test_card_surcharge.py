"""Surcharge on a card issued overseas (#947).

A property sets a percent (and the tax on it). A card payment marked
overseas posts a Card Surcharge line and records amount + surcharge; the
bill's balance falls by the amount only. Voiding the payment voids the
surcharge with it; a refund leaves it.
"""

from __future__ import annotations

import frappe

from kamra import api, card_surcharge, cashier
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
from kamra.tests.test_billing_approvals_split import set_setting


def _charges(folio: str) -> list:
	return frappe.get_all("Folio Charge", filters={"parent": folio, "charge_type": "Card Surcharge"},
	                      fields=["name", "amount", "gst_rate", "gst_amount", "total",
	                              "idempotency_key", "reversal_of", "description"],
	                      order_by="idx")


def _payments(folio: str) -> list:
	return frappe.get_all("Folio Payment", filters={"parent": folio},
	                      fields=["name", "mode", "amount", "payment_kind", "refund_of"],
	                      order_by="idx")


def _balance(folio: str) -> float:
	return round(float(frappe.db.get_value("Folio", folio, "balance") or 0), 2)


class TestCardSurcharge(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date")
		make_property(PROP_A, business_date=TODAY)
		rt = make_room_type(PROP_A, "STD", base_price=1000)
		room = make_room(PROP_A, rt, "101")
		res = make_reservation(PROP_A, rt, d(-1), d(1), status="Checked In", room=room)
		self.folio = guest_folio(res.name)
		api.add_folio_charge(self.folio, "Misc", "Dinner hall hire", 5000)
		cashier.open_session(PROP_A, 0)
		set_setting(PROP_A, "card_surcharge_percent", 3)
		set_setting(PROP_A, "card_surcharge_tax_rate", 18)

	def pay(self, amount=1000, mode="Card", **kw):
		return api.add_folio_payment(self.folio, mode, amount, reference="SLIP-1",
		                             card_network="Visa", card_last4="4242", **kw)

	# -- the quote --------------------------------------------------------

	def test_quote_works_out_surcharge_tax_and_total(self):
		q = card_surcharge.payment_quote(self.folio, 1000)
		self.assertTrue(q["enabled"])
		self.assertEqual((q["percent"], q["surcharge"], q["tax"], q["total"]), (3, 30, 5.4, 1035.4))

	def test_quote_is_off_without_a_percent(self):
		set_setting(PROP_A, "card_surcharge_percent", 0)
		q = card_surcharge.payment_quote(self.folio, 1000)
		self.assertFalse(q["enabled"])
		self.assertEqual(q["surcharge"], 0)

	# -- recording the payment --------------------------------------------

	def test_overseas_card_posts_the_surcharge_and_charges_amount_plus_surcharge(self):
		before = _balance(self.folio)
		self.pay(1000, overseas_card=1)
		lines = _charges(self.folio)
		self.assertEqual(len(lines), 1)
		self.assertEqual(float(lines[0].amount), 30.0)
		self.assertEqual(float(lines[0].gst_rate), 18.0)
		self.assertAlmostEqual(float(lines[0].total), 35.4, places=2)
		self.assertIn("3%", lines[0].description)
		self.assertIn("Visa ..4242", lines[0].description)
		pay = _payments(self.folio)[-1]
		self.assertAlmostEqual(float(pay.amount), 1035.4, places=2)
		# the line is tied to its payment
		self.assertEqual(lines[0].idempotency_key, f"card-surcharge:{pay.name}")
		# the bill falls by what went against it, not by the surcharge
		self.assertAlmostEqual(before - _balance(self.folio), 1000.0, places=2)

	def test_the_till_gets_what_the_card_machine_charged(self):
		self.pay(1000, overseas_card=1)
		till = frappe.db.sql("""SELECT SUM(amount) FROM `tabCashier Transaction`
		                        WHERE folio=%s AND kind='Payment'""", self.folio)[0][0]
		self.assertAlmostEqual(float(till), 1035.4, places=2)

	def test_a_card_not_marked_overseas_carries_nothing(self):
		self.pay(1000)
		self.assertEqual(_charges(self.folio), [])
		self.assertEqual(float(_payments(self.folio)[-1].amount), 1000.0)

	def test_only_a_card_payment_can_carry_it(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Only a card payment"):
			api.add_folio_payment(self.folio, "Cash", 1000, overseas_card=1)
		self.assertEqual(_charges(self.folio), [])
		self.assertEqual(_payments(self.folio), [])

	def test_a_security_deposit_carries_no_surcharge(self):
		with self.assertRaisesRegex(frappe.ValidationError, "security deposit"):
			self.pay(1000, kind="Security Deposit", overseas_card=1)
		self.assertEqual(_charges(self.folio), [])

	def test_refused_when_the_property_has_no_surcharge(self):
		set_setting(PROP_A, "card_surcharge_percent", 0)
		with self.assertRaisesRegex(frappe.ValidationError, "no card surcharge"):
			self.pay(1000, overseas_card=1)
		self.assertEqual(_payments(self.folio), [])

	def test_no_tax_when_the_tax_rate_is_zero(self):
		set_setting(PROP_A, "card_surcharge_tax_rate", 0)
		self.pay(2000, overseas_card=1)
		line = _charges(self.folio)[0]
		self.assertEqual((float(line.amount), float(line.total)), (60.0, 60.0))
		self.assertEqual(float(_payments(self.folio)[-1].amount), 2060.0)

	def test_part_payments_each_carry_their_own_surcharge(self):
		self.pay(1000, overseas_card=1)
		self.pay(500, overseas_card=1)
		self.assertEqual([float(c.amount) for c in _charges(self.folio)], [30.0, 15.0])
		self.assertEqual([round(float(p.amount), 2) for p in _payments(self.folio)], [1035.4, 517.7])

	def test_split_payment_line_passes_overseas_through(self):
		api.add_folio_payments([
			{"folio": self.folio, "mode": "Cash", "amount": 1000},
			{"folio": self.folio, "mode": "Card", "amount": 1000, "reference": "S-2",
			 "card_network": "Mastercard", "overseas_card": 1},
		])
		self.assertEqual(len(_charges(self.folio)), 1)
		self.assertEqual([round(float(p.amount), 2) for p in _payments(self.folio)], [1000.0, 1035.4])

	def test_the_desk_cannot_post_a_surcharge_by_hand(self):
		with self.assertRaisesRegex(frappe.ValidationError, "added by Kamra"):
			api.add_folio_charge(self.folio, "Card Surcharge", "by hand", 30)

	# -- void and refund ----------------------------------------------------

	def test_voiding_the_payment_voids_its_surcharge(self):
		before = _balance(self.folio)
		self.pay(1000, overseas_card=1)
		pay = _payments(self.folio)[-1]
		api.void_folio_payment(self.folio, pay.name, reason="typed on the wrong bill")
		lines = _charges(self.folio)
		self.assertEqual(len(lines), 2)  # the line and its reversal
		self.assertEqual(lines[1].reversal_of, lines[0].name)
		self.assertAlmostEqual(_balance(self.folio), before, places=2)
		self.assertEqual(card_surcharge.surcharge_rows(frappe.get_doc("Folio", self.folio), pay.name), [])

	def test_a_refund_leaves_the_surcharge(self):
		owed = _balance(self.folio)
		self.pay(owed + 1000, overseas_card=1)  # paid 1000 too much
		self.assertAlmostEqual(_balance(self.folio), -1000.0, places=2)
		api.refund_folio_payment(self.folio, 1000, "Card", reason="overpaid")
		self.assertAlmostEqual(_balance(self.folio), 0.0, places=2)
		lines = _charges(self.folio)
		self.assertEqual(len(lines), 1)
		self.assertFalse(lines[0].reversal_of)
