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
		self.assertEqual(pack.calls, [("invoice_issued", PROP_A, {"tax_rate": 15})])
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
