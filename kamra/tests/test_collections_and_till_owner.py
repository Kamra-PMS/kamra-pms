"""GHSA-m3w7-4fpm-qgxr.

F1: collections count every receipt, whether or not a till was open:
folio payments, banquet receipts and city ledger payments, refunds netted,
internal moves left out so nothing counts twice.

F2: a payment goes on the caller's own till (or, for an agent acting for a
person, that person's), never on another cashier's; with none it is recorded
off-till."""

from __future__ import annotations

import frappe

from kamra import api, cashier
from kamra.authz import act_as
from kamra.tests.audit_fixtures import (
	PROP_A, TODAY, AuditTestCase, d, ensure_user, guest_folio, make_property,
	make_reservation, make_room, make_room_type,
)

CASHIER = "ut.collect.cashier@test.local"
OTHER = "ut.collect.other@test.local"
AGENT = "ut.collect.agent@test.local"


class CollectionsTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_A, business_date=TODAY, require_cashier_pin=0)
		ensure_user(CASHIER, ["Front Desk"])
		ensure_user(OTHER, ["Front Desk"])
		ensure_user(AGENT, ["Kamra Agent"])
		rt = make_room_type(PROP_A, "COL", base_price=1000)
		room = make_room(PROP_A, rt, "COL101")
		self.res = make_reservation(PROP_A, rt, d(-1), d(2), status="Checked In", room=room)
		self.folio = guest_folio(self.res.name)

	def as_user(self, user):
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- the persona under test

	def open_till(self, user):
		self.as_user(user)
		name = cashier.open_session(PROP_A, 100)["name"]
		self.as_user("Administrator")
		return name

	def summary(self):
		return cashier.cash_summary_v2(PROP_A, TODAY)

	def mode_total(self, summary, mode):
		return sum(m["total"] for m in summary["modes"] if m["mode"] == mode)


class TillOwnerTestCase(CollectionsTestCase):
	"""F2: whose till a payment goes on."""

	def test_administrator_never_lands_on_another_cashiers_till(self):
		theirs = self.open_till(CASHIER)
		api.add_folio_payment(self.folio, "Bank Transfer", 2125)
		self.assertFalse(frappe.db.count("Cashier Transaction", {"session": theirs}))
		pay = frappe.get_doc("Folio", self.folio).payments[-1]
		session = frappe.db.get_value(
			"Folio Ledger Entry",
			{"source_doctype": "Folio Payment", "source_name": pay.name}, "session")
		self.assertFalse(session)
		s = self.summary()
		self.assertEqual(s["grand_total"], 2125)
		self.assertEqual(s["not_at_till"], 2125)
		self.assertEqual(s["at_till"], 0)

	def test_administrator_uses_its_own_till(self):
		self.open_till(CASHIER)
		mine = self.open_till("Administrator")
		self.assertEqual(cashier.require_open_session(PROP_A), mine)
		api.add_folio_payment(self.folio, "Cash", 300)
		self.assertEqual(frappe.db.count("Cashier Transaction", {"session": mine}), 1)
		s = self.summary()
		self.assertEqual((s["at_till"], s["not_at_till"]), (300, 0))

	def test_agent_with_nobody_behind_it_takes_no_till(self):
		self.open_till(CASHIER)
		self.as_user(AGENT)
		self.assertIsNone(cashier.require_open_session(PROP_A))
		# a paid-out only makes sense against a till: refused, not silently lost
		with self.assertRaises(frappe.ValidationError):
			cashier.require_open_session(PROP_A, till_only=True)

	def test_agent_acting_for_a_person_takes_that_persons_till(self):
		theirs = self.open_till(CASHIER)
		self.open_till(OTHER)  # opened last: the old rule picked this one
		self.as_user(CASHIER)
		with act_as(AGENT):
			self.assertEqual(cashier.require_open_session(PROP_A), theirs)
		self.assertIsNone(frappe.flags.kamra_on_behalf_of)

	def test_a_person_without_a_till_is_still_refused(self):
		self.open_till(OTHER)
		self.as_user(CASHIER)
		with self.assertRaises(frappe.ValidationError):
			cashier.require_open_session(PROP_A)


class CollectionsSourcesTestCase(CollectionsTestCase):
	"""F1: what collections counts."""

	def test_on_and_off_till_payments_both_count_by_mode(self):
		self.open_till("Administrator")
		api.add_folio_payment(self.folio, "Cash", 500)
		frappe.db.set_value("Cashier Session", {"user": "Administrator", "status": "Open",
		                                        "property": PROP_A}, "status", "Closed")
		api.add_folio_payment(self.folio, "Bank Transfer", 700)
		s = self.summary()
		self.assertEqual(s["grand_total"], 1200)
		self.assertEqual((s["at_till"], s["not_at_till"]), (500, 700))
		self.assertEqual(self.mode_total(s, "Cash"), 500)
		self.assertEqual(self.mode_total(s, "Bank Transfer"), 700)
		self.assertEqual(s["by_source"]["folio"], 1200)
		# old shape kept
		for key in ("date", "modes", "grand_total", "card_networks", "source"):
			self.assertIn(key, s)

	def test_refunds_net(self):
		api.add_folio_payment(self.folio, "Card", 300, card_network="Visa")
		api.refund_folio_payment(self.folio, amount=100, mode="Card", reason="UT refund")
		s = self.summary()
		self.assertEqual(self.mode_total(s, "Card"), 200)
		self.assertEqual(sum(n["total"] for n in s["card_networks"]), 200)

	def test_advance_applied_to_the_stay_counts_once(self):
		# an advance from a guest in house moves Deposit -> Guest ledger
		api.add_folio_payment(self.folio, "UPI", 400, kind="Advance")
		self.assertEqual(self.summary()["grand_total"], 400)

	def test_banquet_receipts_count_and_their_bill_copy_does_not(self):
		vb = frappe.get_doc({"doctype": "Venue Booking", "property": PROP_A,
		                     "status": "Confirmed", "event_date": TODAY}
		                    ).insert(ignore_permissions=True, ignore_mandatory=True)
		for kind, amount in (("Advance", 1380), ("Refund", 80)):
			frappe.get_doc({"doctype": "Banquet Receipt", "parent": vb.name,
			                "parenttype": "Venue Booking", "parentfield": "receipts",
			                "receipt_date": TODAY, "kind": kind, "mode": "Bank Transfer",
			                "amount": amount}).db_insert()
		# the same money carried onto the function's bill
		frappe.get_doc({"doctype": "Folio Payment", "parent": self.folio,
		                "parenttype": "Folio", "parentfield": "payments",
		                "posting_date": TODAY, "payment_kind": "Payment",
		                "mode": "Bank Transfer", "amount": 1380,
		                "idempotency_key": f"banquet:{vb.name}:x"}).db_insert()
		s = self.summary()
		self.assertEqual(s["grand_total"], 1300)
		self.assertEqual(s["by_source"]["banquet"], 1300)
		self.assertEqual(s["by_source"]["folio"], 0)

	def test_city_ledger_payments_count_and_the_transfer_does_not(self):
		acc = frappe.get_doc({"doctype": "City Ledger Account", "property": PROP_A,
		                      "company": "UT Collect Co"}).insert(
			ignore_permissions=True, ignore_links=True)

		def entry(**kw):
			return frappe.get_doc({"doctype": "City Ledger Entry", "account": acc.name,
			                       "property": PROP_A, "posting_date": TODAY,
			                       "kind": "Payment", "debit": 0, "credit": 0, **kw}
			                      ).insert(ignore_permissions=True)
		entry(credit=900, notes="Bank Transfer · UTR1")
		wrong = entry(credit=250, notes="Cheque · 0001")
		entry(debit=250, reverses=wrong.name, notes="Reversed: bounced")
		# the bill moved to the company: not money in
		frappe.get_doc({"doctype": "Folio Payment", "parent": self.folio,
		                "parenttype": "Folio", "parentfield": "payments",
		                "posting_date": TODAY, "payment_kind": "Payment",
		                "mode": "Company Credit", "amount": 900,
		                "reference": f"city-ledger:{acc.name}"}).db_insert()
		s = self.summary()
		self.assertEqual(s["grand_total"], 900)
		self.assertEqual(s["by_source"]["city_ledger"], 900)
		self.assertEqual(self.mode_total(s, "Bank Transfer"), 900)
		self.assertEqual(self.mode_total(s, "Cheque"), 0)
		self.assertEqual(self.mode_total(s, "Company Credit"), 0)

	def test_recreation_desk_receipts_count_once(self):
		at = f"{TODAY} 10:00:00"

		def row(doctype, name, **kw):
			frappe.get_doc({"doctype": doctype, "name": name, "property": PROP_A,
			                "creation": at, "modified": at, **kw}).db_insert()

		# taken with no till: only the recreation record has it
		row("Recreation Membership", "UT-COL-RM1", paid=1, payment_mode="UPI", amount=600)
		row("Recreation Visit", "UT-COL-RV1", payment_mode="Cash", paid_by="Card",
		    amount=250, started_at=at)
		# billed to a company: not money in
		row("Recreation Membership", "UT-COL-RM2", paid=1, payment_mode="Company account",
		    amount=900, company="UT Collect Co")
		# taken at a till: the till row counts it, the membership doesn't again
		row("Recreation Membership", "UT-COL-RM3", paid=1, payment_mode="Cash", amount=400)
		frappe.get_doc({"doctype": "Cashier Transaction", "name": "UT-COL-CT1",
		                "property": PROP_A, "kind": "Payment", "mode": "Cash",
		                "amount": 400, "business_date": TODAY,
		                "reference": "Membership UT-COL-RM3"}).db_insert()
		s = self.summary()
		self.assertEqual(s["by_source"]["recreation"], 850)
		self.assertEqual(s["by_source"]["till"], 400)
		self.assertEqual(s["grand_total"], 1250)
		self.assertEqual(self.mode_total(s, "UPI"), 600)
		self.assertEqual(self.mode_total(s, "Card"), 250)
		self.assertEqual(self.mode_total(s, "Company account"), 0)


class ChargeSessionTagTestCase(CollectionsTestCase):
	"""A batch-posted charge carries the poster's own till, if any."""

	def _post(self):
		from kamra import ledger
		ledger.batch_post_charge([self.folio], "Misc", 75, description="UT batch")
		charge = frappe.get_doc("Folio", self.folio).charges[-1]
		return frappe.db.get_value("Folio Ledger Entry", {
			"source_doctype": "Folio Charge", "source_name": charge.name}, "session")

	def test_tagged_with_the_posters_till(self):
		mine = self.open_till("Administrator")
		self.assertEqual(self._post(), mine)

	def test_posted_untagged_without_a_till(self):
		self.open_till(CASHIER)
		self.as_user(OTHER)   # tills are required and OTHER has none: no refusal
		self.assertFalse(self._post())

	def test_a_real_error_is_not_swallowed(self):
		from unittest.mock import patch
		with patch("kamra.cashier._open_session_names", side_effect=RuntimeError("db gone")), \
				self.assertRaises(RuntimeError):
			self._post()
