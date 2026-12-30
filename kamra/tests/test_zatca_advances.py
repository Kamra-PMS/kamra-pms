"""Saudi advances: an invoice (type 386) when the money comes in, a credit note
when it goes back, and the final invoice takes off what still stands. The one
rule behind every test: the VAT on all the documents of a stay adds up to the
VAT on what was sold, once."""

from __future__ import annotations

import frappe
from lxml import etree

from kamra import api, zatca
from kamra import folio as folio_mod
from kamra.localization import fiscal
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	make_property,
	make_reservation,
	make_room_type,
)
from kamra.zatca import ubl


def docs(property=PROP_A):
	return frappe.get_all(
		"ZATCA Invoice", filters={"property": property}, order_by="icv asc",
		fields=["document_type", "invoice_number", "billing_reference", "tax_inclusive",
		        "vat_total", "tax_exclusive", "xml", "icv", "previous_hash", "invoice_hash"])


def shape(property=PROP_A):
	return [(r.document_type, round(r.tax_inclusive, 2)) for r in docs(property)]


def stated(xml):
	"""(prepaid, payable, [(rate, taxable, tax, [invoice numbers])])"""
	root = etree.fromstring(xml.encode())
	total = root.find(f"{ubl.CAC}LegalMonetaryTotal")
	lines = [ln for ln in root.findall(f"{ubl.CAC}InvoiceLine")
	         if ln.find(f"{ubl.CAC}DocumentReference") is not None]
	return (float(total.findtext(f"{ubl.CBC}PrepaidAmount")),
	        float(total.findtext(f"{ubl.CBC}PayableAmount")),
	        [(float(ln.findtext(f".//{ubl.CAC}TaxSubtotal//{ubl.CBC}Percent")),
	          float(ln.findtext(f".//{ubl.CAC}TaxSubtotal/{ubl.CBC}TaxableAmount")),
	          float(ln.findtext(f".//{ubl.CAC}TaxSubtotal/{ubl.CBC}TaxAmount")),
	          [r.findtext(f"{ubl.CBC}ID") for r in ln.findall(f"{ubl.CAC}DocumentReference")])
	         for ln in lines])


def vat_due(property=PROP_A):
	"""VAT over every document: invoices add, credit notes take away, and an
	advance taken off (or given back by a credit note) counts the other way."""
	due = 0.0
	for r in docs(property):
		sign = -1 if r.document_type == "Credit Note" else 1
		due += sign * (r.vat_total - sum(a[2] for a in stated(r.xml)[2]))
	return round(due, 2)


class RoomAdvanceTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_A, business_date=TODAY, country="Saudi Arabia", currency="SAR",
		              gstin="310122393500003")
		from kamra.tests.test_billing_approvals_split import set_setting
		frappe.db.delete("Property Setting", {"property": PROP_A})
		set_setting(PROP_A, "use_cashier_tills", 0)
		frappe.db.delete("ZATCA Invoice", {"property": PROP_A})
		frappe.db.delete("ZATCA Settings", {"property": PROP_A})
		self.settings = zatca.settings_for(PROP_A)
		self.settings.db_set("invoice_advances", 1)
		rt = make_room_type(PROP_A, "UTSA", base_price=1000, tax_percent=15)
		self.res = make_reservation(PROP_A, rt, d(3), d(4), status="Confirmed")
		self.folio = folio_mod.open_folio(self.res)

	def advance(self, amount, mode="Cash"):
		api.record_advance(self.res.name, amount, mode)
		return frappe.get_doc("Folio", self.folio).payments[-1].name

	def charge(self, amount, rate=15, folio=None):
		api._post_folio_charge(folio or self.folio, "Misc", "UT stay", amount,
		                       gst_rate=rate, rate_is_final=True)

	def settle(self, folio=None):
		folio = folio or self.folio
		due = float(frappe.db.get_value("Folio", folio, "balance"))
		if due > 0:
			api.add_folio_payment(folio, "Cash", due)
		elif due < 0:
			api.refund_folio_payment(folio, -due, "Cash", reason="UT over paid")
		number = folio_mod.close_folio(folio)
		self.assertEqual(frappe.get_all(fiscal.DOCTYPE, filters={
			"property": PROP_A, "status": "Failed"}, pluck="last_error"), [])
		return number

	def test_off_until_the_property_turns_it_on(self):
		self.settings.db_set("invoice_advances", 0)
		self.advance(575)
		self.charge(1000)
		self.settle()
		self.assertEqual(shape(), [("Invoice", 1150)])
		self.assertEqual(stated(docs()[0].xml), (0, 1150, []))

	def test_the_final_invoice_takes_the_advance_off(self):
		self.advance(345)
		self.charge(1000)
		self.settle()
		advance, final = docs()
		self.assertEqual((advance.document_type, advance.tax_exclusive, advance.vat_total),
		                 ("Advance Invoice", 300, 45))
		self.assertIn(">386<", advance.xml)
		self.assertIn(">388<", final.xml)
		# the whole sale is stated, and only the rest is payable
		self.assertEqual((final.tax_inclusive, final.vat_total), (1150, 150))
		self.assertEqual(stated(final.xml),
		                 (345, 805, [(15, 300, 45, [advance.invoice_number])]))
		self.assertEqual(final.previous_hash, advance.invoice_hash)
		self.assertEqual(vat_due(), 150)

	def test_several_advances_share_one_line_per_rate(self):
		self.advance(230)
		self.advance(345, "Card")
		self.charge(1000)
		self.settle()
		a, b, final = docs()
		self.assertEqual(stated(final.xml), (575, 575, [
			(15, 500, 75, [a.invoice_number, b.invoice_number])]))
		self.assertEqual(vat_due(), 150)

	def test_a_halala_of_rounding_is_not_credited(self):
		# 100.05 cannot be split into a net and 15% in whole halalas
		for _i in range(6):
			self.advance(100.05)
		self.charge(522)
		self.settle()
		self.assertNotIn("Credit Note", [r.document_type for r in docs()])
		self.assertAlmostEqual(stated(docs()[-1].xml)[1], 0, delta=0.07)

	def test_a_void_credits_the_advance_that_was_voided(self):
		row = self.advance(230)
		self.advance(345)
		api.void_folio_payment(self.folio, row, reason="UT typed twice")
		first, _second, note = docs()
		self.assertEqual((note.document_type, note.billing_reference, note.tax_inclusive),
		                 ("Credit Note", first.invoice_number, 230))
		self.charge(1000)
		self.settle()
		self.assertEqual(stated(docs()[-1].xml)[0], 345)
		self.assertEqual(vat_due(), 150)

	def test_refunds_in_parts_then_in_full(self):
		row = self.advance(575)
		api.refund_folio_payment(self.folio, 115, "Cash", reason="UT part", payment_row=row)
		api.refund_folio_payment(self.folio, 460, "Cash", reason="UT rest")
		self.assertEqual(shape(), [("Advance Invoice", 575), ("Credit Note", 115),
		                           ("Credit Note", 460)])
		self.assertEqual(len({r.invoice_number for r in docs()}), 3)
		self.assertEqual(vat_due(), 0)

	def test_a_refund_of_money_never_invoiced_credits_nothing(self):
		self.advance(575)
		self.charge(500)
		api.add_folio_payment(self.folio, "Cash", 100)
		self.settle()  # gives the 100 back first
		self.assertEqual(shape(), [("Advance Invoice", 575), ("Invoice", 575)])
		self.assertEqual(stated(docs()[-1].xml)[:2], (575, 0))

	def test_an_advance_above_the_bill(self):
		self.advance(1150)
		self.charge(500)
		self.settle()
		self.assertEqual(shape(), [("Advance Invoice", 1150), ("Credit Note", 575),
		                           ("Invoice", 575)])
		self.assertEqual(vat_due(), 75)

	def test_what_the_bill_charges_without_vat_is_not_taken_off(self):
		# the municipality fee carries no VAT, but the advance was invoiced with it
		self.advance(1250)
		self.charge(1000)
		self.charge(100, rate=0)
		self.settle()
		final = docs()[-1]
		self.assertEqual(stated(final.xml)[:2], (1150, 100))
		self.assertEqual(vat_due(), 150)

	def test_a_cancelled_invoice_gives_the_advance_back_to_the_next_one(self):
		self.advance(345)
		self.charge(1000)
		number = self.settle()
		folio_mod.cancel_invoice(self.folio, "UT wrong name")
		note = docs()[-1]
		self.assertEqual(note.billing_reference, number)
		self.assertEqual(stated(note.xml)[:2], (345, 805))
		self.assertEqual(vat_due(), 45)  # only the advance stands
		self.charge(200)
		self.settle()
		self.assertEqual(stated(docs()[-1].xml)[:2], (345, 1035))
		self.assertEqual(vat_due(), 180)

	def test_the_invoice_follows_an_advance_moved_to_another_bill(self):
		from kamra import payment_moves
		row = self.advance(345)
		other = folio_mod.split_folio(self.res.name)
		src, dst = frappe.get_doc("Folio", self.folio), frappe.get_doc("Folio", other)
		payment_moves.move(src, dst, payment_moves.expand(src, [row]))
		self.charge(1000, folio=other)
		self.settle(other)
		self.assertEqual(stated(docs()[-1].xml)[:2], (345, 805))

	def test_a_late_retry_never_invoices_what_the_final_invoice_has(self):
		from unittest.mock import patch
		with patch("kamra.zatca._issue_advance", side_effect=ValueError("UT down")):
			self.advance(345)
		self.charge(1000)
		self.assertEqual(shape(), [])
		api.add_folio_payment(self.folio, "Cash", 805)
		folio_mod.close_folio(self.folio)
		[failed] = frappe.get_all(fiscal.DOCTYPE, filters={
			"property": PROP_A, "event": "advance_received", "status": "Failed"}, pluck="name")
		self.assertIsNone(fiscal.retry_fiscal_event(failed))
		self.assertEqual(shape(), [("Invoice", 1150)])

	def test_no_vat_no_advance_invoice(self):
		frappe.db.set_value("Property", PROP_A, "no_tax", 1)
		frappe.clear_document_cache("Property", PROP_A)
		self.advance(345)
		self.assertEqual(shape(), [])


class BanquetAdvanceTestCase(AuditTestCase):
	def setUp(self):
		super().setUp()
		from kamra.tests.fixtures import PROPERTY, build, enquiry
		self.properties = (PROPERTY,)
		self.prop = PROPERTY
		frappe.local.lang = frappe.local.lang or "en"
		self.f = build()
		frappe.db.set_value("Property", PROPERTY, {
			"country": "Saudi Arabia", "currency": "SAR", "gstin": "310122393500003"})
		frappe.clear_document_cache("Property", PROPERTY)
		frappe.db.delete("ZATCA Invoice", {"property": PROPERTY})
		frappe.db.delete("ZATCA Settings", {"property": PROPERTY})
		zatca.settings_for(PROPERTY).db_set("invoice_advances", 1)
		from kamra import banquet as bq
		self.bq = bq
		self.fn = enquiry(self.f)
		bq.set_status(self.fn, "Confirmed")

	def test_desk_link_deposit_and_refund(self):
		from kamra.banquet_ops import LINK_PREFIX, settle_term_link
		self.bq.record_receipt(self.fn, 23000, kind="Advance", mode="Cash")
		self.bq.record_receipt(self.fn, 5000, kind="Security Deposit", mode="Cash")
		ref = f"{LINK_PREFIX}{self.fn}:none"
		self.assertTrue(settle_term_link(ref, "UT-plink-9", 11500))
		self.assertFalse(settle_term_link(ref, "UT-plink-9", 11500))
		self.bq.record_receipt(self.fn, 1150, kind="Refund", mode="Cash")
		self.assertEqual(shape(self.prop), [
			("Advance Invoice", 23000), ("Advance Invoice", 11500), ("Credit Note", 1150)])

	def test_the_functions_bill_takes_its_receipts_off(self):
		self.bq.record_receipt(self.fn, 23000, kind="Advance", mode="Cash")
		doc = frappe.get_doc("Venue Booking", self.fn)
		folio = frappe.get_doc({
			"doctype": "Folio", "property": self.prop, "folio_type": "Extra",
			"status": "Open"}).insert(ignore_permissions=True)
		row = folio.append("payments", {
			"posting_date": TODAY, "payment_kind": "Payment", "mode": "Cash", "amount": 23000,
			"idempotency_key": self.bq._bill_key(doc, doc.receipts[-1].name)})
		self.assertEqual(list(zatca._money_by_row(folio)), [doc.receipts[-1].name])
		self.assertEqual(row.amount, 23000)
		off = zatca._take_off_advances(folio, [{"name": "Hall", "net": 100000, "rate": 15}])
		self.assertEqual([(a["rate"], a["taxable"]) for a in off], [(15, 20000)])
