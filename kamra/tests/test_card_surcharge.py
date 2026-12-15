"""Surcharge on a card issued overseas (#947).

A property sets a percent (and the tax on it). A card payment marked
overseas posts a Card Surcharge line and records amount + surcharge; the
bill's balance falls by the amount only. Voiding the payment voids the
surcharge with it; a refund leaves it.
"""

from __future__ import annotations

import frappe

from kamra import api, card_surcharge, cashier, settings
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	ensure_user,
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
		self.res = res.name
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

	def test_refunding_the_payment_offers_only_the_base_while_the_surcharge_stands(self):
		api.add_folio_payment(self.folio, "Cash", _balance(self.folio) + 500)
		self.pay(1000, overseas_card=1)  # 1,035.40 on the card; in credit 1,500
		pay = _payments(self.folio)[-1]
		with self.assertRaisesRegex(frappe.ValidationError, "left to refund"):
			api.refund_folio_payment(self.folio, 1035.4, payment_row=pay.name, reason="too much")
		api.refund_folio_payment(self.folio, 600, payment_row=pay.name, reason="part")
		# the rest offered is the base left, not the surcharge
		api.refund_folio_payment(self.folio, payment_row=pay.name, reason="the rest")
		refunds = [round(float(p.amount), 2) for p in _payments(self.folio) if p.refund_of == pay.name]
		self.assertEqual(refunds, [-600.0, -400.0])
		with self.assertRaisesRegex(frappe.ValidationError, "refunded in full"):
			api.refund_folio_payment(self.folio, 1, payment_row=pay.name, reason="again")
		self.assertEqual(len(_charges(self.folio)), 1)
		self.assertAlmostEqual(_balance(self.folio), -500.0, places=2)

	# -- the line leaves only with its payment --------------------------------

	def _line(self):
		self.pay(1000, overseas_card=1)
		return _charges(self.folio)[0].name

	def test_the_surcharge_line_cannot_be_voided_on_its_own(self):
		line = self._line()
		with self.assertRaisesRegex(frappe.ValidationError, "goes with its card payment"):
			api.void_folio_charge(self.folio, line, reason="by hand")
		self.assertEqual(len(_charges(self.folio)), 1)

	def test_the_surcharge_line_cannot_be_moved_to_another_bill(self):
		line = self._line()
		extra = api.split_folio(self.res, "Extra")["folio"]
		with self.assertRaisesRegex(frappe.ValidationError, "goes with its card payment"):
			api.transfer_folio_charge(self.folio, line, extra)
		with self.assertRaisesRegex(frappe.ValidationError, "goes with its card payment"):
			api.transfer_folio_charges(self.folio, [line], to_folio=extra)
		self.assertEqual(len(_charges(self.folio)), 1)
		self.assertEqual(_charges(extra), [])

	def test_the_surcharge_line_cannot_be_split(self):
		line = self._line()
		extra = api.split_folio(self.res, "Extra")["folio"]
		with self.assertRaisesRegex(frappe.ValidationError, "goes with its card payment"):
			api.split_folio_charge(self.folio, line, extra, percent=50)
		self.assertEqual(_charges(extra), [])

	# -- what the card machine is keyed equals what is recorded ---------------

	def test_a_tax_exempt_bill_carries_the_surcharge_with_no_tax(self):
		api.set_tax_exempt("Reservation", self.res, 1, reason="SEZ unit")
		q = card_surcharge.payment_quote(self.folio, 1000)
		self.assertEqual((q["surcharge"], q["tax"], q["total"]), (30, 0, 1030))
		self.pay(1000, overseas_card=1)
		line = _charges(self.folio)[0]
		self.assertEqual((float(line.gst_amount), float(line.total)), (0.0, 30.0))
		self.assertEqual(float(_payments(self.folio)[-1].amount), q["total"])

	def test_half_a_cent_rounds_up_as_the_quote_does(self):
		q = card_surcharge.payment_quote(self.folio, 175)  # 5.25 + tax 0.945
		self.assertEqual((q["surcharge"], q["tax"], q["total"]), (5.25, 0.95, 181.2))
		self.pay(175, overseas_card=1)
		self.assertEqual(float(_payments(self.folio)[-1].amount), 181.2)

	def _yen(self, rounding: int):
		frappe.db.set_value("Property", PROP_A, "currency", "JPY")
		frappe.clear_document_cache("Property", PROP_A)
		settings.save_settings(PROP_A, "finance", {"round_bill_total": rounding})

	def test_a_currency_without_decimals_keys_whole_units(self):
		self._yen(1)
		q = card_surcharge.payment_quote(self.folio, 1234)  # 37.02 + tax 6.66
		self.assertEqual((q["surcharge"], q["tax"], q["total"]), (37, 7, 1278))
		self.pay(1234, overseas_card=1)
		self.assertEqual(float(_charges(self.folio)[0].amount), 37.0)
		self.assertEqual(float(_payments(self.folio)[-1].amount), 1278.0)

	def test_a_currency_without_decimals_keeps_cents_when_bills_are_not_rounded(self):
		self._yen(0)
		q = card_surcharge.payment_quote(self.folio, 1234)
		self.assertEqual((q["surcharge"], q["tax"], q["total"]), (37.02, 6.66, 1277.68))
		self.pay(1234, overseas_card=1)
		self.assertEqual(float(_payments(self.folio)[-1].amount), 1277.68)

	def test_the_percent_never_passes_the_ceiling(self):
		set_setting(PROP_A, "card_surcharge_percent", 25)
		q = card_surcharge.payment_quote(self.folio, 1000)
		self.assertEqual((q["percent"], q["surcharge"]), (card_surcharge.MAX_PERCENT, 100))

	# -- other paths ------------------------------------------------------------

	def test_an_advance_carries_no_surcharge(self):
		with self.assertRaisesRegex(frappe.ValidationError, "payment against the bill"):
			self.pay(1000, kind="Advance", overseas_card=1)
		self.assertEqual(_charges(self.folio), [])
		self.assertEqual(_payments(self.folio), [])

	def test_a_closed_bill_takes_no_surcharge(self):
		frappe.db.set_value("Folio", self.folio, "status", "Closed")
		with self.assertRaisesRegex(frappe.ValidationError, "closed"):
			self.pay(1000, overseas_card=1)
		self.assertEqual(_charges(self.folio), [])
		self.assertEqual(_payments(self.folio), [])

	def test_a_retry_with_the_same_key_posts_one_surcharge(self):
		self.pay(1000, overseas_card=1, idempotency_key="cs-retry-1")
		out = self.pay(1000, overseas_card=1, idempotency_key="cs-retry-1")
		self.assertEqual(out.get("idempotent_replay"), 1)
		self.assertEqual(len(_charges(self.folio)), 1)
		self.assertEqual(len(_payments(self.folio)), 1)

	def test_a_refused_row_in_a_split_payment_keeps_no_surcharge(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Only a card payment"):
			api.add_folio_payments([
				{"folio": self.folio, "mode": "Card", "amount": 1000, "reference": "S-1",
				 "card_network": "Visa", "overseas_card": 1},
				{"folio": self.folio, "mode": "Cash", "amount": 500, "overseas_card": 1},
			])
		self.assertEqual(_charges(self.folio), [])
		self.assertEqual(_payments(self.folio), [])

	def test_the_quote_needs_the_right_to_bill(self):
		frappe.set_user(ensure_user("cs-housekeeping@example.com", ["Housekeeping"]))  # nosemgrep: frappe-setuser -- acting as the persona
		with self.assertRaises(frappe.PermissionError):
			card_surcharge.payment_quote(self.folio, 1000)

	def test_mcp_record_payment_takes_overseas_card(self):
		from kamra.mcp_tools import BY_NAME, call_tool
		call_tool(BY_NAME["record_payment"], {
			"folio": self.folio, "mode": "Card", "amount": 1000, "reference": "MCP-1",
			"card_network": "Visa", "overseas_card": 1}, PROP_A)
		self.assertEqual([float(c.amount) for c in _charges(self.folio)], [30.0])
		self.assertAlmostEqual(float(_payments(self.folio)[-1].amount), 1035.4, places=2)
