"""The fiscal event register (#1120): every money moment a country pack
e-invoices goes through one door, is recorded once, and keeps its failure
for a retry instead of losing it in the error log."""

from __future__ import annotations

from unittest.mock import patch

import frappe

from kamra import folio as folio_mod
from kamra import localization as loc
from kamra.localization import fiscal, generic
from kamra.tests.audit_fixtures import (
	PROP_A,
	PROP_B,
	TODAY,
	AuditTestCase,
	d,
	guest_folio,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

SOURCE = ("Property", PROP_A)


class Pack:
	"""A country pack that e-invoices every event, counting its calls."""

	def __init__(self, result="doc", fail=None):
		self.calls = []
		self.result = result
		self.fail = fail

	def on_fiscal_event(self, event, source_doctype, source_name, context):
		self.calls.append((event, source_name, context))
		if self.fail:
			# a half-written document, which the failure must take back
			frappe.db.set_value("Property", PROP_A, "city", "UT Half Written")
			raise self.fail
		return frappe.get_doc(*SOURCE) if self.result == "doc" else None


def rows(**filters):
	return frappe.get_all(fiscal.DOCTYPE, filters={"property": PROP_A, **filters},
	                      fields=["name", "event", "status", "attempts", "reference",
	                              "fiscal_doctype", "fiscal_name", "last_error",
	                              "department"])


def emit(pack, event="invoice_issued", reference="INV-1", **context):
	return loc.emit_fiscal_event(pack, event, *SOURCE, property=PROP_A,
	                             reference=reference, department="Front Office",
	                             **context)


class FiscalEventRegisterTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		make_property(PROP_A, business_date=TODAY, city="UT City")

	def test_a_country_without_e_invoicing_writes_nothing(self):
		self.assertIsNone(emit(generic))
		self.assertEqual(rows(), [])

	def test_the_document_is_linked_and_never_made_twice(self):
		pack = Pack()
		first = emit(pack)
		again = emit(pack)
		self.assertEqual(len(pack.calls), 1)
		self.assertEqual((first.doctype, first.name), (again.doctype, again.name))
		[row] = rows()
		self.assertEqual((row.status, row.attempts, row.fiscal_doctype, row.fiscal_name,
		                  row.department), ("Done", 1, *SOURCE, "Front Office"))

	def test_each_invoice_number_is_its_own_event(self):
		pack = Pack()
		emit(pack, reference="INV-1")
		emit(pack, reference="INV-2")
		self.assertEqual(sorted(r.reference for r in rows()), ["INV-1", "INV-2"])

	def test_the_older_hooks_still_work(self):
		got = []

		class Legacy:
			def on_invoice_cancelled(self, folio, number, reason):
				got.append((folio, number, reason))

		emit(Legacy(), "invoice_cancelled", invoice_number="INV-1", reason="UT wrong")
		self.assertEqual(got, [(PROP_A, "INV-1", "UT wrong")])
		self.assertEqual(rows()[0].status, "Skipped")

	def test_a_pack_can_choose_its_events(self):
		pack = Pack()
		pack.FISCAL_EVENTS = ("pos_refund",)
		self.assertFalse(loc.handles_fiscal_event(pack, "invoice_issued"))
		self.assertIsNone(emit(pack))
		self.assertEqual((pack.calls, rows()), ([], []))

	def test_nothing_to_issue_is_skipped_and_runs_again(self):
		pack = Pack(result=None)
		emit(pack)
		emit(pack)
		self.assertEqual(len(pack.calls), 2)
		[row] = rows()
		self.assertEqual((row.status, row.attempts), ("Skipped", 2))

	def test_a_failure_is_kept_and_the_desk_carries_on(self):
		self.assertIsNone(emit(Pack(fail=ValueError("UT authority down"))))
		[row] = rows()
		self.assertEqual((row.status, row.attempts), ("Failed", 1))
		self.assertIn("UT authority down", row.last_error)
		# what the pack half wrote is gone; the register row is not
		self.assertEqual(frappe.db.get_value("Property", PROP_A, "city"), "UT City")

	def test_a_failed_event_can_be_retried(self):
		emit(Pack(fail=ValueError("UT authority down")), tax_rate=15)
		[row] = rows()
		pack = Pack()
		with patch("kamra.localization.pack_for", return_value=pack):
			doc = fiscal.retry_fiscal_event(row.name)
		self.assertEqual(doc.name, PROP_A)
		self.assertEqual(pack.calls, [
			("invoice_issued", PROP_A, {"tax_rate": 15, "reference": "INV-1"})])
		[row] = rows()
		self.assertEqual((row.status, row.attempts, row.last_error), ("Done", 2, None))

	def test_a_country_can_refuse_the_bill_when_its_document_fails(self):
		pack = Pack(fail=ValueError("UT no fiscal printer"))
		pack.FISCAL_FAILURE_POLICY = "block"
		with self.assertRaisesRegex(ValueError, "UT no fiscal printer"):
			emit(pack)

	def test_an_unknown_event_is_refused(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Unknown fiscal event"):
			emit(Pack(), "lunch_eaten")


class SaudiFolioTestCase(AuditTestCase):
	"""ZATCA through the register: the folio's invoice and the credit note
	that cancels it each get a row linked to their ZATCA Invoice."""

	properties = (PROP_B,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_B, business_date=TODAY, country="Saudi Arabia", currency="SAR")
		frappe.db.delete("Property Setting", {"property": PROP_B})
		from kamra.tests.test_billing_approvals_split import set_setting
		set_setting(PROP_B, "use_cashier_tills", 0)
		rt = make_room_type(PROP_B, "STD", base_price=1000)
		res = make_reservation(PROP_B, rt, d(-1), d(1), status="Checked In",
		                       room=make_room(PROP_B, rt, "101"))
		folio_mod.post_room_night(res, d(-1))
		self.folio = guest_folio(res.name)

	def events(self):
		return frappe.get_all(
			fiscal.DOCTYPE, filters={"source_doctype": "Folio", "source_name": self.folio},
			fields=["event", "status", "reference", "fiscal_doctype", "fiscal_number",
			        "department"], order_by="creation asc")

	def test_a_register_insert_failure_does_not_block_closing_the_folio(self):
		from kamra import api
		api.add_folio_payment(self.folio, "Cash",
		                      float(frappe.db.get_value("Folio", self.folio, "balance")))
		real_insert = frappe.model.document.Document.insert

		def insert(doc, *args, **kwargs):
			if doc.doctype == fiscal.DOCTYPE:
				raise frappe.DuplicateEntryError("UT event_key")
			return real_insert(doc, *args, **kwargs)

		with patch.object(frappe.model.document.Document, "insert", insert):
			number = folio_mod.close_folio(self.folio)
		self.assertTrue(number)
		self.assertEqual(frappe.db.get_value("Folio", self.folio, "status"), "Closed")
		self.assertEqual(self.events(), [])

	def test_invoice_and_credit_note_are_registered(self):
		from kamra import api
		api.add_folio_payment(self.folio, "Cash",
		                      float(frappe.db.get_value("Folio", self.folio, "balance")))
		number = folio_mod.close_folio(self.folio)
		# the same invoice told again: nothing new is issued
		loc.emit_fiscal_event(loc.pack_for(PROP_B), "invoice_issued", "Folio", self.folio,
		                      property=PROP_B, reference=number)
		folio_mod.cancel_invoice(self.folio, "UT wrong guest")
		self.assertEqual(
			[tuple(e.values()) for e in self.events()],
			[("invoice_issued", "Done", number, "ZATCA Invoice", number, "Front Office"),
			 ("invoice_cancelled", "Done", number, "ZATCA Invoice", f"CN-{number}",
			  "Front Office")])
		self.assertEqual(frappe.db.count("ZATCA Invoice", {"source_name": self.folio}), 2)


class Recording:
	"""The generic pack, plus an on_fiscal_event that only records: every
	tax, payment mode and label stays what the property would get."""

	def __init__(self):
		self.calls = []

	def __getattr__(self, name):
		return getattr(generic, name)

	def on_fiscal_event(self, event, source_doctype, source_name, context):
		self.calls.append((event, source_doctype, source_name, context))


class SourcesTestCase(AuditTestCase):
	"""Each money moment outside folios and outlets reaches the pack once,
	from the module that took the money."""

	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger",
		        "kamra.recreation")
		from kamra.tests.test_recreation import patch_now
		self._stack.enter_context(patch_now())
		make_property(PROP_A, business_date=TODAY)
		frappe.db.delete("Property Setting", {"property": PROP_A})
		from kamra.tests.test_billing_approvals_split import set_setting
		set_setting(PROP_A, "use_cashier_tills", 0)
		self.pack = Recording()
		self._stack.enter_context(patch("kamra.localization.pack_for", return_value=self.pack))

	def events(self, event):
		return [c for c in self.pack.calls if c[0] == event]

	def registered(self, event):
		return frappe.get_all(fiscal.DOCTYPE, filters={"event": event},
		                      fields=["source_doctype", "source_name", "reference",
		                              "department", "status"])

	def test_a_room_advance_before_arrival(self):
		from kamra import api
		rt = make_room_type(PROP_A, "STD", base_price=1000)
		res = make_reservation(PROP_A, rt, d(3), d(5), status="Confirmed")
		api.record_advance(res.name, 700, "Cash")
		[(_, dt, folio, ctx)] = self.events("advance_received")
		self.assertEqual((dt, folio), ("Folio", guest_folio(res.name)))
		self.assertEqual((ctx["amount"], ctx["mode"], ctx["reservation"]),
		                 (700, "Cash", res.name))
		[row] = self.registered("advance_received")
		self.assertEqual(row.department, "Front Office")
		self.assertEqual(frappe.db.get_value("Folio Payment", row.reference, "payment_kind"),
		                 "Advance")

	def test_an_advance_paid_through_a_link_once_however_often_the_gateway_calls(self):
		from kamra.folio import open_folio
		from kamra.payments import settle_payment_link
		rt = make_room_type(PROP_A, "STD", base_price=1000)
		res = make_reservation(PROP_A, rt, d(3), d(5), status="Confirmed")
		folio = open_folio(res)
		self.assertTrue(settle_payment_link(folio, "UT-plink-1", 400))
		self.assertFalse(settle_payment_link(folio, "UT-plink-1", 400))
		[(_, _, name, ctx)] = self.events("advance_received")
		self.assertEqual((name, ctx["amount"], ctx["mode"]), (folio, 400, "Payment Link"))

	def recreation(self, category="Gym"):
		from kamra import recreation
		fac = frappe.get_doc({
			"doctype": "Recreation Facility", "property": PROP_A,
			"facility_name": f"UT {category}", "category": category, "capacity": 5,
			"access": "Both", "price": 200, "status": "Open",
		}).insert(ignore_permissions=True)
		plan = frappe.get_doc({
			"doctype": "Recreation Plan", "property": PROP_A,
			"plan_name": "UT Month", "period": "Month", "price": 3000,
		}).insert(ignore_permissions=True)
		who = recreation.register_customer(PROP_A, "UT Walk In")["name"]
		return recreation, fac, plan, who

	def test_a_membership_sold_and_renewed(self):
		recreation, _, plan, who = self.recreation()
		sold = recreation.sell_membership(who, plan.name, starts_on=TODAY, paid=1)
		recreation.renew_membership(sold["name"], paid=1, mode="Card")
		calls = self.events("membership_sold")
		self.assertEqual([(c[3]["amount"], c[3]["mode"], c[3]["renewal"]) for c in calls],
		                 [(3000, "Cash", False), (3000, "Card", True)])
		self.assertEqual({r.department for r in self.registered("membership_sold")},
		                 {"Recreation"})

	def test_an_unpaid_membership_is_not_an_event(self):
		recreation, _, plan, who = self.recreation()
		recreation.sell_membership(who, plan.name, starts_on=TODAY, paid=0)
		self.assertEqual(self.events("membership_sold"), [])

	def test_a_free_membership_is_not_an_event(self):
		recreation, _, plan, who = self.recreation()
		plan.db_set("price", 0)
		recreation.sell_membership(who, plan.name, starts_on=TODAY, paid=1)
		self.assertEqual(self.events("membership_sold"), [])

	def test_money_back_on_a_bill_but_not_a_security_deposit(self):
		from kamra import api
		rt = make_room_type(PROP_A, "STD", base_price=1000)
		res = make_reservation(PROP_A, rt, d(3), d(5), status="Confirmed")
		api.record_advance(res.name, 700, "Cash")
		folio = frappe.get_doc("Folio", guest_folio(res.name))
		self.assertEqual(self.events("advance_received")[0][3]["reservation_status"],
		                 "Confirmed")
		api.refund_folio_payment(folio.name, 200, "Cash", reason="UT part",
		                         payment_row=folio.payments[0].name)
		api.record_advance(res.name, 90, "Cash")
		row = frappe.get_doc("Folio", folio.name).payments[-1].name
		api.void_folio_payment(folio.name, row, reason="UT twice")
		self.assertEqual([(c[3]["amount"], c[3]["refund_of"])
		                  for c in self.events("payment_refunded")],
		                 [(200, folio.payments[0].name), (90, row)])

	def test_a_spa_visit_paid_at_the_desk(self):
		recreation, spa, _, who = self.recreation("Spa")
		visit = recreation.check_in(spa.name, customer=who)
		[(_, dt, name, ctx)] = self.events("service_sold")
		self.assertEqual((dt, name, ctx["amount"], ctx["facility"]),
		                 ("Recreation Visit", visit["name"], 200, spa.name))
		self.assertEqual(self.registered("service_sold")[0].department, "Spa")

	def test_a_guest_visit_on_the_folio_is_not_an_event(self):
		recreation, gym, _, _ = self.recreation()
		rt = make_room_type(PROP_A, "STD", base_price=1000)
		stay = make_reservation(PROP_A, rt, TODAY, d(2), status="Checked In",
		                        room=make_room(PROP_A, rt, "G1"))
		self.assertEqual(recreation.check_in(gym.name, reservation=stay.name)["payment_mode"],
		                 "Folio")
		self.assertEqual(self.events("service_sold"), [])


class BanquetSourcesTestCase(AuditTestCase):
	def setUp(self):
		super().setUp()
		from kamra.tests.fixtures import PROPERTY, build
		self.properties = (PROPERTY,)
		frappe.local.lang = frappe.local.lang or "en"
		self.f = build()
		self.pack = Recording()
		self._stack.enter_context(patch("kamra.localization.pack_for", return_value=self.pack))

	def test_each_receipt_but_the_security_deposit(self):
		from kamra import banquet as bq
		from kamra.tests.fixtures import enquiry
		fn = enquiry(self.f)
		bq.set_status(fn, "Confirmed")
		bq.record_receipt(fn, 20000, kind="Advance", mode="Cash")
		bq.record_receipt(fn, 9000, kind="Security Deposit", mode="Cash")
		bq.record_receipt(fn, 10000, kind="Payment", mode="Cash")
		bq.record_receipt(fn, 5000, kind="Refund", mode="Cash")
		from kamra.banquet_ops import LINK_PREFIX, settle_term_link
		for _again in range(2):  # the gateway calls twice
			settle_term_link(f"{LINK_PREFIX}{fn}:none", "UT-plink-2", 700)
		self.assertEqual(
			[(c[0], c[2], c[3]["kind"], c[3]["amount"]) for c in self.pack.calls],
			[("banquet_payment", fn, "Advance", 20000),
			 ("banquet_payment", fn, "Payment", 10000),
			 ("banquet_refund", fn, "Refund", 5000),
			 ("banquet_payment", fn, "Advance", 700)])
		rows = frappe.get_all(fiscal.DOCTYPE, filters={"source_name": fn},
		                      fields=["reference", "department"])
		self.assertEqual(len({r.reference for r in rows}), 4)  # one per receipt row
		self.assertEqual({r.department for r in rows}, {"Banquet"})
