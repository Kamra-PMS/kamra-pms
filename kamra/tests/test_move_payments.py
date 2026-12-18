"""Moving payments between the bills of a stay or group.

Charge lines could already move to another bill; the money could not, so a
room whose lines had gone to the group bill was left in credit and could not
be closed. A payment now moves as itself: same row, date, method and till
record, with its folio-ledger postings carried to the other bill.
"""

from __future__ import annotations

from unittest.mock import patch

import frappe

from kamra import api, cashier, checkout, deposit, ledger, payments
from kamra.folio import close_folio as folio_close
from kamra.folio import open_folio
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


def rows(folio: str) -> list:
	return frappe.get_all(
		"Folio Payment", filters={"parent": folio},
		fields=["name", "mode", "amount", "payment_kind", "refund_of", "reference",
		        "posting_date"], order_by="idx")


def lines(folio: str) -> list:
	return frappe.get_all("Folio Charge", filters={"parent": folio}, pluck="name",
	                      order_by="idx")


def balance(folio: str) -> float:
	return round(float(frappe.db.get_value("Folio", folio, "balance") or 0), 3)


def ledger_net(folio: str, name: str) -> float:
	"""What the folio ledger holds under one ledger name for a folio."""
	return round(float(frappe.db.sql(
		"""SELECT COALESCE(SUM(debit - credit), 0) FROM `tabFolio Ledger Entry`
		   WHERE folio = %s AND ledger = %s""", (folio, name))[0][0] or 0), 3)


class MovePaymentsTestCase(AuditTestCase):
	"""A group of three rooms: room 101 is the main room."""

	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_A, business_date=TODAY)
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)
		self.rooms = [make_room(PROP_A, self.rt, n) for n in ("101", "102", "103")]
		cashier.open_session(PROP_A, 0)
		self.gb = frappe.get_doc({
			"doctype": "Group Booking", "property": PROP_A, "group_name": "UT Movers",
			"check_in_date": d(-1), "check_out_date": d(2),
			"status": "Confirmed"}).insert(ignore_permissions=True)
		self.stays = [make_reservation(PROP_A, self.rt, d(-1), d(2), status="Checked In",
		                               room=room, group_booking=self.gb.name)
		              for room in self.rooms]
		self.gb.db_set({"master_reservation": self.stays[0].name,
		                "master_pays": "Room only"})
		self.child = guest_folio(self.stays[1].name)
		self.bill = api.group_master_folio(self.gb.name)["folio"]

	# -- helpers ------------------------------------------------------------

	def charge(self, folio, amount=1000, what="Dinner"):
		api.add_folio_charge(folio, "Misc", what, amount)
		return lines(folio)[-1]

	def pay(self, folio, amount, mode="Cash", **kw):
		api.add_folio_payment(folio, mode, amount, **kw)
		return rows(folio)[-1].name

	def move(self, src, dst, payments, charges=None, **kw):
		return api.transfer_folio_charges(src, charges or [], dst,
		                                  payment_rows=payments, **kw)

	def assert_books(self):
		check = ledger.folio_reconciliation(PROP_A)
		self.assertTrue(check["in_balance"], check["folios"])

	def takings(self):
		return cashier.collections(PROP_A, TODAY, TODAY)


class TestMoveMoney(MovePaymentsTestCase):
	def test_the_room_bill_empties_onto_the_group_bill(self):
		line = self.charge(self.child)
		total = balance(self.child)
		pay = self.pay(self.child, total, reference="R-1")
		before = self.takings()
		out = self.move(self.child, self.bill, [pay], charges=[line])
		self.assertEqual((out["moved"], out["payments_moved"]), (1, 1))
		self.assertEqual((rows(self.child), lines(self.child), balance(self.child)),
		                 ([], [], 0))
		[moved] = rows(self.bill)
		self.assertEqual(
			(moved.name, moved.mode, moved.amount, moved.reference, str(moved.posting_date)),
			(pay, "Cash", total, "R-1", TODAY))
		self.assertEqual(balance(self.bill), 0)
		self.assertEqual(ledger_net(self.child, "Guest"), 0)
		self.assertEqual(self.takings(), before)
		self.assert_books()

	def test_money_alone_moves_and_the_room_owes_again(self):
		self.charge(self.child)
		total = balance(self.child)
		pay = self.pay(self.child, 500)
		self.move(self.child, self.bill, [pay])
		self.assertEqual((balance(self.child), balance(self.bill)), (total, -500))
		self.assert_books()

	def test_a_refund_travels_with_its_payment(self):
		pay = self.pay(self.child, 1000)
		api.refund_folio_payment(self.child, 200, reason="Overpaid", payment_row=pay)
		out = self.move(self.child, self.bill, [pay])
		self.assertEqual(out["payments_moved"], 2)
		self.assertEqual((rows(self.child), balance(self.child), balance(self.bill)),
		                 ([], 0, -800))
		self.assert_books()

	def test_ticking_the_refund_takes_its_payment_too(self):
		pay = self.pay(self.child, 1000)
		api.refund_folio_payment(self.child, 200, reason="Overpaid", payment_row=pay)
		self.move(self.child, self.bill, [rows(self.child)[-1].name])
		self.assertEqual((rows(self.child), balance(self.bill)), ([], -800))

	def test_a_refund_tied_to_no_payment_moves_on_its_own(self):
		self.pay(self.child, 1000)
		api.refund_folio_payment(self.child, 200, "Cash", "Overpaid")
		refund = rows(self.child)[-1].name
		self.assertEqual(self.move(self.child, self.bill, [refund])["payments_moved"], 1)
		self.assertEqual((balance(self.child), balance(self.bill)), (-1000, 200))
		self.assert_books()

	def test_a_voided_payment_stays_where_it_was_posted(self):
		pay = self.pay(self.child, 1000)
		api.void_folio_payment(self.child, pay, reason="Typed twice")
		for row in rows(self.child):
			with self.subTest(amount=row.amount):
				with self.assertRaisesRegex(frappe.ValidationError, "voided"):
					self.move(self.child, self.bill, [row.name])

	def test_a_three_decimal_amount_moves_whole(self):
		frappe.db.set_value("Property", PROP_A, "currency", "KWD")
		frappe.clear_document_cache("Property", PROP_A)
		pay = self.pay(self.child, 12.345)
		self.move(self.child, self.bill, [pay])
		self.assertEqual((balance(self.child), balance(self.bill)), (0, -12.345))
		self.assertEqual(ledger_net(self.bill, "Guest"), -12.345)

	def test_money_moves_back_from_the_group_bill_to_any_room(self):
		pay = self.pay(self.bill, 700)
		other = guest_folio(self.stays[2].name)
		self.move(self.bill, other, [pay])
		self.assertEqual((balance(self.bill), balance(other)), (0, -700))
		self.assert_books()

	def test_a_replay_with_the_same_key_moves_nothing_twice(self):
		pay = self.pay(self.child, 300)
		self.move(self.child, self.bill, [pay], idempotency_key="once")
		again = self.move(self.child, self.bill, [pay], idempotency_key="once")
		self.assertTrue(again["idempotent_replay"])
		self.assertEqual(balance(self.bill), -300)


class TestMoveRefused(MovePaymentsTestCase):
	def refused(self, message, *args, **kw):
		with self.assertRaisesRegex(Exception, message):
			self.move(*args, **kw)

	def test_not_to_a_bill_of_another_stay(self):
		room = make_room(PROP_A, self.rt, "201")
		other = guest_folio(make_reservation(PROP_A, self.rt, d(-1), d(2),
		                                     status="Checked In", room=room).name)
		pay = self.pay(self.child, 300)
		self.refused("different stays", self.child, other, [pay])

	def test_not_onto_a_closed_bill(self):
		extra = api.split_folio(self.stays[1].name, "Extra")["folio"]
		api.close_folio(extra)
		pay = self.pay(self.child, 300)
		self.refused("open", self.child, extra, [pay])

	def test_not_to_another_stay_by_reservation(self):
		pay = self.pay(self.child, 300)
		with self.assertRaisesRegex(frappe.ValidationError, "stay or group"):
			api.transfer_folio_charges(self.child, [], to_reservation=self.stays[2].name,
			                           reason="UT", payment_rows=[pay])

	def test_not_a_payment_that_is_not_on_the_bill(self):
		self.refused("not found", self.child, self.bill, ["nope"])

	def test_not_by_an_agent(self):
		pay = self.pay(self.child, 300)
		with patch("kamra.credit._is_agent", return_value=True):
			self.refused("agent", self.child, self.bill, [pay])
		self.assertEqual(balance(self.child), -300)

	def test_a_bad_line_leaves_the_money_where_it_was(self):
		pay = self.pay(self.child, 300)
		self.refused("not found", self.child, self.bill, [pay], charges=["nope"])
		self.assertEqual(([r.name for r in rows(self.child)], balance(self.bill)),
		                 ([pay], 0))
		self.assert_books()


def held(res: str):
	row = frappe.db.get_value(
		"Security Deposit", {"reservation": res},
		["collected_amount", "withheld_amount", "refunded_amount", "balance"],
		as_dict=True)
	return (row.collected_amount, row.withheld_amount, row.refunded_amount, row.balance)


class TestMoveDeposit(MovePaymentsTestCase):
	"""Room 102's deposit, moved off its bill."""

	def collect(self, amount, stay=1):
		deposit.collect_deposit(self.stays[stay].name, amount, mode="Cash")
		return rows(guest_folio(self.stays[stay].name))[-1].name

	def places(self, stay=1):
		return [(p["folio"], p["amount"], p["own"])
		        for p in deposit.deposit_state(self.stays[stay].name)["held_on"]]

	def test_it_stays_a_security_deposit_on_the_group_bill(self):
		pay = self.collect(500)
		self.move(self.child, self.bill, [pay])
		[moved] = rows(self.bill)
		self.assertEqual((moved.name, moved.payment_kind, moved.amount),
		                 (pay, "Security Deposit", 500))
		self.assertEqual(held(self.stays[1].name), (500, 0, 0, 500))
		self.assertEqual(self.places(), [(self.bill, 500, False)])
		self.assertEqual((balance(self.child), balance(self.bill)), (0, -500))
		self.assertEqual((ledger_net(self.child, "Deposit"), ledger_net(self.bill, "Deposit")),
		                 (0, -500))
		self.assert_books()
		state = deposit.deposit_state(self.stays[1].name)
		self.assertEqual((state["folio"], state["held"], state["folio_credit"]),
		                 (self.bill, 500, 500))
		self.assertEqual([h["kind"] for h in state["history"]], ["Collected"])
		labels = [p["deposit_of"] for p in api.folio_invoice(self.bill)["payments"]]
		self.assertEqual(labels, [f"102 · {self.stays[1].guest_name}"])
		# the group's main room has no claim on it
		self.assertEqual(self.places(stay=0), [])

	def use_currency(self, code):
		def put(value):
			frappe.db.set_value("Property", PROP_A, "currency", value)
			frappe.clear_document_cache("Property", PROP_A)
		self.addCleanup(put, frappe.db.get_value("Property", PROP_A, "currency"))
		put(code)

	def refusal(self, fn, *args, **kwargs):
		with self.assertRaises(frappe.ValidationError) as caught:
			fn(*args, **kwargs)
		return str(caught.exception)

	def settle(self, folio):
		"""Bring a bill's balance to nothing, so only a held deposit keeps it open."""
		due = balance(folio)
		if due > 0:
			self.pay(folio, due)
		elif due < 0:
			self.charge(folio, -due, "Balancing")

	def moved_deposit_in(self, code, amount, damage, shown, left):
		self.use_currency(code)
		stay = self.stays[1].name
		self.move(self.child, self.bill, [self.collect(amount)])
		self.assertEqual(self.places(), [(self.bill, amount, False)])
		self.assertIn(shown, self.refusal(
			api._assert_settled, frappe.get_doc("Reservation", stay)))
		blocker = [b["message"] for b in api.checkout_context(stay)["blockers"]
		           if b["code"] == "deposit_held"]
		self.assertIn(shown, blocker[0])
		self.charge(self.bill, amount)
		self.settle(self.bill)
		self.assertIn(shown, self.refusal(folio_close, self.bill))
		deposit.withhold_deposit(stay, damage, "Broken glass")
		self.settle(self.bill)
		self.assertIn(left, self.refusal(folio_close, self.bill))
		deposit.refund_deposit(stay)
		self.assertEqual(self.places(), [])
		self.settle(self.bill)
		folio_close(self.bill)
		self.assert_books()

	def test_a_moved_deposit_with_no_decimals(self):
		self.moved_deposit_in("IDR", 200000, 50000, "200,000 ", "150,000 ")

	def test_a_moved_deposit_with_two_decimals(self):
		self.moved_deposit_in("USD", 125.50, 25.25, "125.50 ", "100.25 ")

	def test_a_moved_deposit_with_three_decimals(self):
		self.moved_deposit_in("KWD", 12.345, 2.125, "12.345 ", "10.220 ")

	def test_the_bills_own_refund_stops_at_the_third_decimal(self):
		self.use_currency("KWD")
		self.pay(self.bill, 5)
		self.move(self.child, self.bill, [self.collect(12.345)])
		# 5.003 is three fils more than the bill's own money
		self.assertIn("12.345", self.refusal(api.refund_folio_payment, self.bill, 5.003,
		                                     mode="Cash", reason="Overpaid"))

	def test_it_is_refunded_even_while_the_group_bill_still_owes(self):
		self.charge(self.bill, 2000)
		owed = balance(self.bill)
		self.move(self.child, self.bill, [self.collect(500)])
		deposit.refund_deposit(self.stays[1].name)
		self.assertEqual(balance(self.bill), owed)
		self.assertEqual(held(self.stays[1].name), (500, 0, 500, 0))
		self.assertEqual(ledger_net(self.bill, "Deposit"), 0)
		self.assertEqual([h["kind"] for h in
		                  deposit.deposit_state(self.stays[1].name)["history"]],
		                 ["Collected", "Refunded"])
		self.assert_books()

	def test_damage_is_charged_to_the_bill_holding_it(self):
		self.move(self.child, self.bill, [self.collect(500)])
		deposit.withhold_deposit(self.stays[1].name, 200, "Broken glass")
		[damage] = frappe.get_doc("Folio", self.bill).charges
		self.assertEqual((damage.reservation, damage.amount), (self.stays[1].name, 200))
		self.assertEqual(held(self.stays[1].name), (500, 200, 0, 300))
		self.assertEqual((balance(self.child), balance(self.bill)), (0, -300))
		deposit.refund_deposit(self.stays[1].name)
		self.assertEqual(balance(self.bill), 0)
		self.assert_books()

	def test_damage_already_kept_goes_with_the_deposit(self):
		pay = self.collect(500)
		deposit.withhold_deposit(self.stays[1].name, 200, "Broken glass")
		out = self.move(self.child, self.bill, [pay])
		self.assertEqual((out["moved"], out["payments_moved"]), (1, 1))
		self.assertEqual((lines(self.child), rows(self.child), balance(self.child)),
		                 ([], [], 0))
		self.assertEqual(balance(self.bill), -300)
		self.assertEqual(held(self.stays[1].name), (500, 200, 0, 300))
		self.assertEqual(
			(ledger_net(self.child, "Deposit"), ledger_net(self.child, "Guest")), (0, 0))
		self.assertEqual(self.places(), [(self.bill, 300, False)])
		self.assert_books()

	def test_what_was_given_back_goes_with_the_deposit(self):
		pay = self.collect(500)
		deposit.refund_deposit(self.stays[1].name, 100)
		out = self.move(self.child, self.bill, [pay])
		self.assertEqual(out["payments_moved"], 2)
		self.assertEqual((rows(self.child), balance(self.child), balance(self.bill)),
		                 ([], 0, -400))
		self.assertEqual(held(self.stays[1].name), (500, 0, 100, 400))
		self.assertEqual(self.places(), [(self.bill, 400, False)])
		self.assert_books()

	def test_back_on_its_own_bill_it_is_as_it_was(self):
		pay = self.collect(500)
		self.move(self.child, self.bill, [pay])
		self.move(self.bill, self.child, [pay])
		self.assertEqual(self.places(), [(self.child, 500, True)])
		self.assertEqual((balance(self.child), balance(self.bill)), (-500, 0))
		self.assert_books()

	def test_on_another_rooms_bill_it_is_that_rooms_deposit(self):
		pay = self.collect(500)
		other = guest_folio(self.stays[2].name)
		self.move(self.child, self.bill, [pay])
		self.move(self.bill, other, [pay])
		self.assertEqual(held(self.stays[1].name), (0, 0, 0, 0))
		self.assertEqual(held(self.stays[2].name), (500, 0, 0, 500))
		self.assertEqual(self.places(stay=2), [(other, 500, True)])
		self.assertEqual(self.places(), [])
		deposit.refund_deposit(self.stays[2].name)
		self.assertEqual(balance(other), 0)
		self.assert_books()

	def test_all_of_a_stays_deposit_moves_together(self):
		self.collect(200)
		second = self.collect(300)
		self.assertEqual(self.move(self.child, self.bill, [second])["payments_moved"], 2)
		self.assertEqual(balance(self.bill), -500)

	def test_each_rooms_deposit_moves_by_itself_off_the_group_bill(self):
		first = self.collect(200)
		second = self.collect(300, stay=2)
		self.move(self.child, self.bill, [first])
		self.move(guest_folio(self.stays[2].name), self.bill, [second])
		out = self.move(self.bill, self.child, [first])
		self.assertEqual(out["payments_moved"], 1)
		self.assertEqual([r.name for r in rows(self.bill)], [second])
		self.assertEqual(self.places(stay=2), [(self.bill, 300, False)])

	def test_the_room_cannot_check_out_while_it_is_on_the_group_bill(self):
		self.move(self.child, self.bill, [self.collect(500)])
		context = checkout.checkout_context(self.stays[1].name)
		self.assertIn("deposit_held", [b["code"] for b in context["blockers"]])
		self.assertIn(("deposit", self.bill, 500),
		              [(r["kind"], r["folio"], r["amount"]) for r in context["refunds"]])
		with self.assertRaisesRegex(frappe.ValidationError, "security deposit"):
			api._assert_settled(frappe.get_doc("Reservation", self.stays[1].name))

	def test_the_group_bill_cannot_close_while_it_holds_one(self):
		self.move(self.child, self.bill, [self.collect(500)])
		self.charge(self.bill, 500)
		if balance(self.bill) > 0:
			self.pay(self.bill, balance(self.bill))
		elif balance(self.bill) < 0:
			self.charge(self.bill, -balance(self.bill), "Balancing")
		with self.assertRaisesRegex(frappe.ValidationError, "security deposit"):
			folio_close(self.bill)

	def test_the_check_in_cannot_be_reversed_while_part_is_held_elsewhere(self):
		pay = self.collect(500)
		deposit.withhold_deposit(self.stays[1].name, 200, "Broken glass")
		self.move(self.child, self.bill, [pay])
		stay = frappe.get_doc("Reservation", self.stays[1].name)
		stay.db_set("checked_in_at", f"{TODAY} 10:00:00")
		self.assertIn("security deposit", api._reverse_check_in_blocker(stay))

	def test_the_bills_own_refund_cannot_give_it_back(self):
		self.move(self.child, self.bill, [self.collect(500)])
		with self.assertRaisesRegex(frappe.ValidationError, "security deposit"):
			api.refund_folio_payment(self.bill, 500, mode="Cash", reason="UT")


class TestMoveAdvance(MovePaymentsTestCase):
	def arriving(self, number):
		room = make_room(PROP_A, self.rt, number)
		return make_reservation(PROP_A, self.rt, TODAY, d(2), room=room,
		                        group_booking=self.gb.name)

	def paid_ahead(self, res):
		return frappe.db.get_value("Reservation", res.name, "advance_paid")

	def test_an_advance_follows_to_the_other_booking_and_applies_at_check_in(self):
		a, b = self.arriving("201"), self.arriving("202")
		src = api.record_advance(a.name, 600, mode="Cash")["folio"]
		dst = open_folio(b)
		self.move(src, dst, [rows(src)[0].name])
		self.assertEqual((self.paid_ahead(a), self.paid_ahead(b)), (0, 600))
		self.assertEqual((ledger_net(src, "Deposit"), ledger_net(dst, "Deposit")), (0, -600))
		b.reload()
		b.status = "Checked In"
		b.save(ignore_permissions=True)
		self.assertEqual((ledger_net(dst, "Deposit"), ledger_net(dst, "Guest")), (0, -600))
		self.assert_books()

	def test_an_advance_moved_onto_an_in_house_bill_applies_at_once(self):
		a = self.arriving("201")
		src = api.record_advance(a.name, 600, mode="Cash")["folio"]
		self.move(src, self.bill, [rows(src)[0].name])
		self.assertEqual(self.paid_ahead(a), 0)
		self.assertEqual((ledger_net(self.bill, "Deposit"), ledger_net(self.bill, "Guest")),
		                 (0, -600))
		self.assert_books()

	def test_moving_between_a_stays_own_bills_keeps_what_it_paid_ahead(self):
		a = self.arriving("201")
		src = api.record_advance(a.name, 600, mode="Cash")["folio"]
		extra = api.split_folio(a.name, "Extra")["folio"]
		self.move(src, extra, [rows(src)[0].name])
		self.assertEqual(self.paid_ahead(a), 600)

	def test_an_advance_the_booking_never_counted_takes_nothing_off(self):
		a = self.arriving("201")
		src = api.record_advance(a.name, 600, mode="Cash")["folio"]
		uncounted = self.pay(src, 100, kind="Advance")
		self.move(src, self.bill, [uncounted])
		self.assertEqual(self.paid_ahead(a), 600)


class TestMoveCardAndLinkMoney(MovePaymentsTestCase):
	def test_a_card_surcharge_goes_with_its_payment(self):
		set_setting(PROP_A, "card_surcharge_percent", 3)
		dinner = self.charge(self.child)
		pay = self.pay(self.child, 1000, mode="Card", overseas_card=1,
		               card_network="Visa", card_last4="4242")
		self.move(self.child, self.bill, [pay])
		self.assertEqual(lines(self.child), [dinner])
		[fee] = lines(self.bill)
		self.assertEqual(frappe.db.get_value("Folio Charge", fee, "idempotency_key"),
		                 f"card-surcharge:{pay}")
		self.assertEqual(balance(self.bill), -1000)
		self.assert_books()
		# still tied: voiding the payment takes the surcharge with it
		api.void_folio_payment(self.bill, pay, reason="UT")
		self.assertEqual(balance(self.bill), 0)

	def test_a_repeated_payment_link_notice_is_not_posted_again(self):
		self.assertTrue(payments.settle_payment_link(self.child, "plink_UT1", 500))
		self.move(self.child, self.bill, [rows(self.child)[0].name])
		self.assertFalse(payments.settle_payment_link(self.child, "plink_UT1", 500))
		self.assertEqual((len(rows(self.bill)), rows(self.child)), (1, []))


COMPANY = "UT Movers Corp"


def company(name: str = COMPANY) -> str:
	existing = frappe.db.get_value("Corporate Account", {"company_name": name})
	if existing:
		return existing
	return frappe.get_doc({"doctype": "Corporate Account", "company_name": name,
	                       "credit_allowed": 1}).insert(ignore_permissions=True).name


class TestMoveCompanyMoney(MovePaymentsTestCase):
	def billed(self, amount=1000, name=COMPANY):
		"""A room line moved to a company's account: (line, payment row, account, total)."""
		line = self.charge(self.child, amount)
		total = balance(self.child)
		out = ledger.city_ledger_transfer(self.child, company(name))
		return line, rows(self.child)[-1].name, out["account"], total

	def open_bills(self, account):
		return {r["folio"]: (r["billed"], r["paid"], r["outstanding"])
		        for r in ledger.city_ledger_open_folios(account)}

	def owed(self, account):
		return frappe.db.get_value("City Ledger Account", account, "balance")

	def test_the_company_bill_follows_the_money(self):
		line, pay, account, total = self.billed()
		owed = self.owed(account)
		self.move(self.child, self.bill, [pay], charges=[line])
		self.assertEqual((rows(self.child), balance(self.child), balance(self.bill)), ([], 0, 0))
		self.assertEqual(self.open_bills(account), {self.bill: (total, 0, total)})
		self.assertEqual(self.owed(account), owed)
		self.assertEqual((ledger_net(self.child, "AR"), ledger_net(self.bill, "AR")),
		                 (0, total))
		self.assert_books()

	def test_what_the_company_already_paid_moves_too_and_can_still_be_reversed(self):
		line, pay, account, total = self.billed()
		paid = ledger.city_ledger_settle(account, 400)["payment"]
		self.move(self.child, self.bill, [pay], charges=[line])
		self.assertEqual(self.open_bills(account), {self.bill: (total, 400, total - 400)})
		ledger.reverse_city_ledger_payment(paid, reason="UT bounced")
		self.assertEqual(self.open_bills(account), {self.bill: (total, 0, total)})

	def test_not_onto_a_bill_owed_by_another_company(self):
		self.charge(self.bill, 500)
		ledger.city_ledger_transfer(self.bill, company("UT Other Corp"))
		_line, pay, _account, _total = self.billed()
		with self.assertRaisesRegex(frappe.ValidationError, "another company"):
			self.move(self.child, self.bill, [pay])


class TestBillScreen(MovePaymentsTestCase):
	def test_each_payment_says_what_it_moves_with(self):
		pay = self.pay(self.child, 1000)
		api.refund_folio_payment(self.child, 200, reason="Overpaid", payment_row=pay)
		refund = rows(self.child)[-1].name
		wrong = self.pay(self.child, 50)
		api.void_folio_payment(self.child, wrong, reason="UT")
		void = rows(self.child)[-1].name
		got = {p["row"]: p["move_group"] for p in api.folio_invoice(self.child)["payments"]}
		self.assertEqual(got, {pay: f"row:{pay}", refund: f"row:{pay}",
		                       wrong: None, void: None})

	def test_the_group_bill_can_reach_every_rooms_open_bill(self):
		out = api.reservation_folios(self.stays[0].name, group_rooms=1)
		others = {r.name: (r.room_number, r.other_room) for r in out if r.get("other_room")}
		self.assertEqual(others, {self.child: ("102", 1),
		                          guest_folio(self.stays[2].name): ("103", 1)})

	def test_a_rooms_own_list_of_bills_is_as_before(self):
		out = api.reservation_folios(self.stays[1].name)
		self.assertEqual([r.name for r in out], [self.child, self.bill])
