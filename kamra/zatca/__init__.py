"""ZATCA (FATOORA) e-invoicing for Saudi properties.

Phase 1 - generation - is complete: every invoice, credit note and paid
restaurant bill gets a UUID, a per-property invoice counter (ICV), the
previous invoice's hash (PIH), a UBL 2.1 XML, its ZATCA hash, and the TLV
QR printed on the bill. Records are append-only (ZATCA Invoice); a
cancelled invoice is answered with a credit note, never deleted.
Where the property turned it on, an advance gets its own invoice (type 386)
when the money comes in, and the final invoice takes it off again.

Phase 2 - integration - is groundwork: the XML, hash chain and settings
(environment, EGS serial, CSID, private key) are what onboarding, XAdES
signing and the reporting / clearance APIs build on. Until an EGS unit is
onboarded the records stay "Generated".

The core never imports this module directly: the Saudi localization pack
calls it from its invoice hooks.
"""

import base64
import io
import uuid as uuidlib

import frappe
from frappe import _
from frappe.utils import now_datetime, nowdate
from lxml import etree

from kamra.zatca import tlv, ubl

SETTINGS = "ZATCA Settings"
RECORD = "ZATCA Invoice"

# Folio / POS payment modes → UN/ECE 4461 payment means codes
PAYMENT_MEANS = {"Cash": "10", "Card": "48", "Bank Transfer": "42",
                 "Payment Link": "48", "Company Credit": "30"}


# ── settings ─────────────────────────────────────────────────────────────

def settings_for(property: str):
	"""The property's ZATCA settings, created from the property record the
	first time they are needed - a Saudi site issues compliant QR codes
	from its first invoice without anyone opening a settings page."""
	name = frappe.db.get_value(SETTINGS, {"property": property})
	if name:
		return frappe.get_doc(SETTINGS, name)
	p = frappe.get_cached_doc("Property", property)
	doc = frappe.get_doc({
		"doctype": SETTINGS,
		"property": property,
		"enabled": 1,
		"seller_name": p.get("legal_name") or p.property_name,
		"vat_number": p.get("gstin"),
		"city_name": p.get("city"),
		"postal_code": p.get("pincode"),
		"street_name": p.get("address_line"),
	})
	doc.insert(ignore_permissions=True)
	return doc


def readiness(s) -> list[str]:
	"""What is missing for a valid e-invoice - shown in Settings, never a
	reason to stop the desk closing a bill."""
	missing = []
	vat = (s.vat_number or "").strip()
	if not (len(vat) == 15 and vat.isdigit() and vat[0] == "3" and vat[-1] == "3"):
		missing.append(_("VAT number (15 digits, starting and ending with 3)"))
	if not (s.seller_name or "").strip():
		missing.append(_("Seller name"))
	for field, label in (("cr_number", _("Commercial Registration")),
	                     ("street_name", _("Street")),
	                     ("district", _("District")),
	                     ("city_name", _("City"))):
		if not (s.get(field) or "").strip():
			missing.append(label)
	if not ((s.building_number or "").isdigit() and len(s.building_number) == 4):
		missing.append(_("Building number (4 digits)"))
	if not ((s.postal_code or "").isdigit() and len(s.postal_code) == 5):
		missing.append(_("Postal code (5 digits)"))
	return missing


def _seller(s) -> dict:
	return {
		"name": s.seller_name, "vat": s.vat_number, "crn": s.cr_number,
		"street": s.street_name, "building": s.building_number,
		"district": s.district, "city": s.city_name,
		"postal": s.postal_code, "additional": s.additional_number,
		"country": "SA",
	}


# ── issuing ──────────────────────────────────────────────────────────────

def issue(property: str, number: str, lines: list[dict], *,
          source_doctype: str, source_name: str,
          kind: str = "Simplified", doc_type: str = "Invoice",
          buyer: dict | None = None, delivery_date: str | None = None,
          payment_mode: str | None = None,
          billing_reference: str | None = None,
          reason: str | None = None, source_row: str | None = None,
          advances: list[dict] | None = None):
	"""Append one document to the property's invoice chain. Idempotent
	per (source, number, type): re-closing never forks the chain."""
	existing = frappe.db.get_value(RECORD, {
		"property": property, "invoice_number": number,
		"document_type": doc_type})
	if existing:
		return frappe.get_doc(RECORD, existing)
	s = settings_for(property)
	if not s.enabled:
		return None
	# serialise the chain: ICV and PIH must be strictly sequential
	frappe.db.sql("SELECT name FROM `tabZATCA Settings` WHERE name=%s FOR UPDATE",
	              s.name)
	last_icv, last_hash = frappe.db.get_value(
		SETTINGS, s.name, ["last_icv", "last_invoice_hash"])
	currency = frappe.get_cached_value("Property", property, "currency") or "SAR"
	inv = {
		"number": number, "uuid": str(uuidlib.uuid4()),
		"icv": int(last_icv or 0) + 1,
		"pih": last_hash or ubl.FIRST_PIH,
		"issue_dt": now_datetime(), "kind": kind, "type": doc_type,
		"currency": currency, "billing_reference": billing_reference,
		"reason": reason, "seller": _seller(s), "buyer": buyer,
		"delivery_date": delivery_date,
		"payment_means": PAYMENT_MEANS.get(payment_mode or "", "10"),
		"lines": lines, "advances": advances,
	}
	totals = ubl.compute(inv)
	inv["qr"] = tlv.phase1_qr(
		s.seller_name or "", s.vat_number or "",
		inv["issue_dt"].strftime("%Y-%m-%dT%H:%M:%S"),
		f"{totals['tax_inclusive']:.2f}", f"{totals['vat_total']:.2f}")
	xml, totals = ubl.build(inv)
	digest = ubl.invoice_hash(xml)
	rec = frappe.get_doc({
		"doctype": RECORD, "property": property,
		"document_type": doc_type, "invoice_kind": kind,
		"invoice_number": number, "billing_reference": billing_reference,
		"source_doctype": source_doctype, "source_name": source_name,
		"source_row": source_row, "issued_on": inv["issue_dt"], "status": "Generated",
		"currency": currency,
		"tax_exclusive": float(totals["tax_exclusive"]),
		"vat_total": float(totals["vat_total"]),
		"tax_inclusive": float(totals["tax_inclusive"]),
		"uuid": inv["uuid"], "icv": inv["icv"],
		"invoice_hash": digest, "previous_hash": inv["pih"],
		"qr": inv["qr"], "reason": reason, "xml": xml,
	}).insert(ignore_permissions=True)
	frappe.db.set_value(SETTINGS, s.name, {
		"last_icv": inv["icv"], "last_invoice_hash": digest,
	}, update_modified=False)
	return rec


# ── adapters ─────────────────────────────────────────────────────────────

def _folio_lines(folio) -> list[dict]:
	return [{
		"name": c.description or c.charge_type or "Charge",
		"qty": 1,
		# a line's quantity and rate are folded into its net amount: ZATCA
		# checks net = price x qty, and hotel lines carry the night count
		# in the description already
		"net": float(c.amount or 0),
		"rate": float(c.gst_rate or 0),
	} for c in folio.charges]


def _folio_buyer(folio) -> tuple[str, dict]:
	from kamra.folio import invoice_company
	company = invoice_company(folio)
	if company:
		c = frappe.db.get_value("Corporate Account", company,
		                        ["company_name", "gstin"], as_dict=True) or {}
		if c.get("gstin"):
			# a VAT-registered buyer gets a standard (B2B) tax invoice
			return "Standard", {"name": c.company_name, "vat": c.gstin}
		return "Simplified", {"name": c.get("company_name")}
	return "Simplified", {"name": folio.get("bill_to_name") or (folio.reservation and frappe.db.get_value(
		"Reservation", folio.reservation, "guest_name"))}


def issue_for_folio(folio_name: str):
	folio = frappe.get_doc("Folio", folio_name)
	if not folio.invoice_number:
		return None
	kind, buyer = _folio_buyer(folio)
	mode = folio.payments[0].mode if folio.get("payments") else None
	checkout = frappe.db.get_value("Reservation", folio.reservation,
	                               "check_out_date")
	lines = _folio_lines(folio)
	return issue(folio.property, folio.invoice_number, lines,
	             source_doctype="Folio", source_name=folio.name,
	             kind=kind, buyer=buyer, payment_mode=mode,
	             delivery_date=str(checkout) if checkout else None,
	             advances=_take_off_advances(folio, lines))


def credit_note_for_folio(folio_name: str, invoice_number: str, reason: str):
	"""ZATCA has no cancel: a voided invoice is reversed by a credit note
	for the same lines, referencing it."""
	original = frappe.db.get_value(RECORD, {
		"invoice_number": invoice_number, "document_type": "Invoice"},
		["invoice_kind", "xml"], as_dict=True)
	if not original:
		return None  # issued before ZATCA was on - nothing to reverse
	folio = frappe.get_doc("Folio", folio_name)
	# the buyer the invoice states, whoever the bill would name by now
	buyer = _stated_buyer(original.xml)
	return issue(folio.property, f"CN-{invoice_number}", _folio_lines(folio),
	             source_doctype="Folio", source_name=folio.name,
	             kind=original.invoice_kind, doc_type="Credit Note",
	             buyer=buyer, billing_reference=invoice_number,
	             reason=reason or "Invoice cancelled",
	             # what it had taken off comes back with it: the advance
	             # invoices stand, for the bill that replaces this one
	             advances=_stated_advances(original.xml))


# ── advances ─────────────────────────────────────────────────────────────
#
# VAT falls due on an advance when it is received, so it gets an invoice of
# its own (type 386). Two rules keep the same money from being taxed twice:
#
#   - advance invoices never stand for more than the money still held: a
#     refund or a void is answered with a credit note (_credit_excess)
#   - the final invoice takes off what they stand for, up to what it bills at
#     the same VAT rate; the rest is credited (_take_off_advances)
#
# An advance invoice names the payment it was made for (source_row). That row
# keeps its name when the payment moves to another bill, so the invoice
# follows the money.

ADVANCE = "Advance Invoice"


def issue_for_folio_advance(folio_name: str, payment_row: str, rate: float):
	"""The invoice for one advance on a room bill. Works from the bill as it
	is now, so a retry never invoices money since refunded, or already on a
	final invoice."""
	name = frappe.db.get_value("Folio Payment", payment_row, "parent")
	folio = name and frappe.get_doc("Folio", name)
	if not folio or folio.status == "Closed":
		return None
	kind, buyer = _folio_buyer(folio)
	mode = next(p.mode for p in folio.payments if p.name == payment_row)
	return _issue_advance(folio.property, payment_row, _money_by_row(folio)[payment_row],
	                      rate, "Folio", folio.name, kind, buyer, mode)


def issue_for_banquet_receipt(function: str, receipt: str, rate: float):
	doc = frappe.get_doc("Venue Booking", function)
	row = next((r for r in doc.receipts if r.name == receipt), None)
	if not row or _billed(doc):
		return None
	buyer = {"name": doc.billing_name or doc.customer_name}
	if doc.gstin:
		buyer["vat"] = doc.gstin
	return _issue_advance(doc.property, row.name, float(row.amount), rate,
	                      "Venue Booking", doc.name,
	                      "Standard" if doc.gstin else "Simplified", buyer, row.mode)


def _billed(function) -> bool:
	"""The function's final invoice is out: money after it pays that invoice."""
	return bool(function.folio) and frappe.db.get_value(
		"Folio", function.folio, "status") == "Closed"


def _issue_advance(property: str, row: str, amount: float, rate: float,
                   source_doctype: str, source_name: str, kind: str,
                   buyer: dict | None, mode: str | None):
	if amount <= 0 or rate <= 0 or not settings_for(property).invoice_advances:
		return None
	made = frappe.db.get_value(RECORD, {"document_type": ADVANCE, "source_row": row})
	if made:
		return frappe.get_doc(RECORD, made)
	from frappe.model.naming import make_autoname
	code = "".join(w[0] for w in property.split())[:3].upper()
	return issue(property, make_autoname(f"ADV-{code}-.YY.-.#####"),
	             [{"name": "Advance payment", "qty": 1, "rate": rate,
	               "net": amount / (1 + rate / 100)}],
	             source_doctype=source_doctype, source_name=source_name,
	             source_row=row, kind=kind, doc_type=ADVANCE, buyer=buyer,
	             payment_mode=mode, delivery_date=nowdate())


def credit_refunded_advances(folio_name: str, reason: str | None = None):
	"""After money went back on an open bill."""
	folio = frappe.get_doc("Folio", folio_name)
	own = _money_by_row(folio)
	return _credit_excess(_standing(own), _money_held(folio), own, reason)


def credit_refunded_receipts(function: str, reason: str | None = None):
	"""After money went back on a function."""
	doc = frappe.get_doc("Venue Booking", function)
	if _billed(doc):
		return None
	return _credit_excess(_standing([r.name for r in doc.receipts]),
	                      float(doc.advance_received or 0), {}, reason)


def _money_by_row(folio) -> dict[str, float]:
	"""What is left of each payment on a bill, by the row its advance invoice
	names: the payment's own, or the function's receipt it was copied from
	(kamra.banquet._bill_key)."""
	left = {}
	for p in folio.payments:
		if float(p.amount or 0) <= 0:
			continue
		key = (p.idempotency_key or "").split(":")
		row = key[2] if key[0] == "banquet" and len(key) > 2 else p.name
		left[row] = round(float(p.amount) + sum(
			float(r.amount or 0) for r in folio.payments if r.refund_of == p.name), 2)
	return left


def _money_held(folio) -> float:
	"""Money received on a bill and not given back, leaving out security
	deposits and what a company was billed."""
	from kamra.payment_moves import _deposit_refunds
	apart = _deposit_refunds(folio)
	return sum(float(p.amount or 0) for p in folio.payments
	           if p.payment_kind != "Security Deposit" and p.name not in apart
	           and p.mode != "Company Credit")


def _standing(rows) -> list:
	"""The advance invoices made for these payments, oldest first, with what
	their credit notes have left of each (net, gross)."""
	out = []
	for a in frappe.get_all(
			RECORD, filters={"document_type": ADVANCE, "source_row": ("in", list(rows) or [""])},
			fields=["*"], order_by="icv asc"):
		notes = frappe.get_all(
			RECORD, filters={"property": a.property, "document_type": "Credit Note",
			                 "billing_reference": a.invoice_number},
			fields=["tax_exclusive", "tax_inclusive"])
		a.net = round(a.tax_exclusive - sum(n.tax_exclusive for n in notes), 2)
		a.gross = round(a.tax_inclusive - sum(n.tax_inclusive for n in notes), 2)
		a.notes = len(notes)
		a.rate = _stated_rate(a.xml)
		if a.net > 0:
			out.append(a)
	return out


def _credit_advance(a, gross: float, reason: str | None):
	"""Give back `gross` of an advance invoice, and lower what it stands for."""
	net = a.net if gross >= a.gross else min(a.net, round(gross / (1 + a.rate / 100), 2))
	if net <= 0:
		return None
	note = issue(a.property, f"CN-{a.invoice_number}-{a.notes + 1}",
	             [{"name": "Advance payment", "qty": 1, "net": net, "rate": a.rate}],
	             source_doctype=a.source_doctype, source_name=a.source_name,
	             source_row=a.source_row, kind=a.invoice_kind, doc_type="Credit Note",
	             buyer=_stated_buyer(a.xml), billing_reference=a.invoice_number,
	             reason=reason or "Advance returned")
	if note:
		a.net = round(a.net - note.tax_exclusive, 2)
		a.gross = round(a.gross - note.tax_inclusive, 2)
		a.notes += 1
	return note


def _slack(advances: list) -> float:
	"""What rounding alone can put between advance invoices and the money: the
	bill's own tolerance, and a halala for each invoice (net plus 15% cannot
	reach every amount)."""
	from kamra.ledger import settle_tolerance
	return settle_tolerance(advances[0].property) + 0.01 * len(advances)


def _credit_excess(advances: list, held: float, own: dict, reason: str | None):
	"""Credit what advance invoices state above the money still held: first the
	payments that were themselves refunded, then the newest. Money taken
	without an advance invoice counts as given back before any that had one.
	Returns the last credit note."""
	note = None
	for refunded_only in (True, False):
		for a in reversed(advances):
			excess = round(sum(x.gross for x in advances) - held, 2)
			if excess <= _slack(advances):
				return note
			if refunded_only:
				excess = min(excess, round(a.gross - own.get(a.source_row, a.gross), 2))
			if excess > 0:
				note = _credit_advance(a, min(excess, a.gross), reason) or note
	return note


def _take_off_advances(folio, lines: list[dict]) -> list[dict]:
	"""The advances a final invoice takes off, one entry per VAT rate."""
	own = _money_by_row(folio)
	advances = _standing(own)
	if not advances:
		return []
	_credit_excess(advances, _money_held(folio), own, None)
	billed = {float(s["rate"]): float(s["taxable"] + s["tax"])
	          for s in ubl.compute({"lines": lines})["subtotals"]}
	by_rate = {}
	for a in advances:
		room = max(billed.get(a.rate, 0), 0)
		if a.gross > room + _slack(advances):
			# paid ahead for something this bill does not charge VAT on
			_credit_advance(a, round(a.gross - room, 2), "Advance above the final invoice")
		if a.net <= 0:
			continue
		billed[a.rate] = room - a.gross
		entry = by_rate.setdefault(a.rate, {"rate": a.rate, "taxable": 0.0, "refs": []})
		entry["taxable"] = round(entry["taxable"] + a.net, 2)
		entry["refs"].append({"number": a.invoice_number, "uuid": a.uuid,
		                      "date": a.issued_on.strftime("%Y-%m-%d"),
		                      "time": a.issued_on.strftime("%H:%M:%S")})
	return list(by_rate.values())


def _stated_advances(xml: str) -> list[dict]:
	"""The advances an issued invoice took off, as _take_off_advances gave them."""
	root = etree.fromstring(xml.encode("utf-8"))
	return [{
		"rate": float(line.findtext(f".//{ubl.CAC}TaxSubtotal//{ubl.CBC}Percent")),
		"taxable": float(line.findtext(f".//{ubl.CAC}TaxSubtotal/{ubl.CBC}TaxableAmount")),
		"refs": [{"number": r.findtext(f"{ubl.CBC}ID"), "uuid": r.findtext(f"{ubl.CBC}UUID"),
		          "date": r.findtext(f"{ubl.CBC}IssueDate"),
		          "time": r.findtext(f"{ubl.CBC}IssueTime")}
		         for r in line.findall(f"{ubl.CAC}DocumentReference")],
	} for line in root.findall(f"{ubl.CAC}InvoiceLine")
		if line.find(f"{ubl.CAC}DocumentReference") is not None]


def issue_for_pos_order(order_name: str, vat_rate: float):
	o = frappe.get_doc("POS Order", order_name)
	lines = [{"name": it.item_name, "qty": float(it.qty or 1),
	          "net": float(it.amount or 0), "rate": vat_rate}
	         for it in o.items if not it.voided]
	if float(o.discount_amount or 0):
		lines.append({"name": "Discount", "qty": 1,
		              "net": -float(o.discount_amount), "rate": vat_rate})
	return issue(o.property, o.name, lines,
	             source_doctype="POS Order", source_name=o.name,
	             buyer={"name": o.customer_name} if o.customer_name else None,
	             payment_mode=o.payment_mode)


def _stated_buyer(xml: str) -> dict:
	"""Name and VAT number of the buyer on an issued invoice."""
	root = etree.fromstring(xml.encode("utf-8"))
	party = f".//{ubl.CAC}AccountingCustomerParty/{ubl.CAC}Party/"
	stated = {
		"name": root.findtext(f"{party}{ubl.CAC}PartyLegalEntity/{ubl.CBC}RegistrationName"),
		"vat": root.findtext(f"{party}{ubl.CAC}PartyTaxScheme/{ubl.CBC}CompanyID"),
	}
	return {key: value for key, value in stated.items() if value}


def _stated_rate(xml: str) -> float:
	"""The VAT percent on a till invoice (all its lines carry the outlet's)."""
	root = etree.fromstring(xml.encode("utf-8"))
	return float(root.findtext(f".//{ubl.CBC}Percent") or 0)


def credit_note_for_pos_refund(refund_name: str):
	"""One credit note per POS refund, built like the till's invoice: the
	refunded items and their share of the discount, and no levy (the invoice
	leaves it out) - so the notes on a bill never exceed its invoice."""
	r = frappe.get_doc("POS Refund", refund_name)
	o = frappe.get_doc("POS Order", r.pos_order)
	invoice = frappe.db.get_value(
		RECORD, {"property": r.property, "invoice_number": o.name, "document_type": "Invoice"},
		"xml")
	if not invoice:
		return None  # paid before ZATCA was on - nothing to reverse
	# the rate the invoice states, whatever the outlet charges by now. It cannot
	# be worked back from the totals: 0.98 VAT on 6.50 would read as 15.08%
	rate = _stated_rate(invoice)
	net = round(float(r.amount or 0) - float(r.tax_amount or 0) - float(r.levy_amount or 0), 2)
	sold = {it.name: it for it in o.items}
	lines = [{"name": x.item_name, "qty": float(x.qty or 1), "rate": rate,
	          "net": round(float(sold[x.order_item].amount or 0) * float(x.qty or 0)
	                       / float(sold[x.order_item].qty or 1), 2)}
	         for x in r.lines if x.order_item in sold]
	diff = round(net - sum(x["net"] for x in lines), 2)
	if not lines:
		lines = [{"name": "Refund", "qty": 1, "net": net, "rate": rate}]
	elif diff < 0:
		lines.append({"name": "Discount", "qty": 1, "net": diff, "rate": rate})
	elif diff:
		lines[-1]["net"] = round(lines[-1]["net"] + diff, 2)
	number = frappe.db.count("POS Refund", {"pos_order": o.name})
	return issue(r.property, f"{o.name}-R{number}", lines,
	             source_doctype="POS Refund", source_name=r.name,
	             doc_type="Credit Note", billing_reference=o.name,
	             reason=frappe.db.get_value("Reason Code", r.reason_code, "description"),
	             buyer={"name": o.customer_name} if o.customer_name else None,
	             payment_mode=r.mode)


# ── what the printed bill needs ──────────────────────────────────────────

def qr_svg_data_uri(payload: str) -> str:
	import pyqrcode
	buf = io.BytesIO()
	pyqrcode.create(payload, error="M", encoding="utf-8").svg(
		buf, scale=3, quiet_zone=2, xmldecl=False, svgns=True)
	return "data:image/svg+xml;base64," + base64.b64encode(
		buf.getvalue()).decode("ascii")


TITLES = {
	("Invoice", "Simplified"): ("Simplified Tax Invoice", "فاتورة ضريبية مبسطة"),
	("Invoice", "Standard"): ("Tax Invoice", "فاتورة ضريبية"),
	("Credit Note", "Simplified"): ("Simplified Credit Note", "إشعار دائن مبسط"),
	("Credit Note", "Standard"): ("Credit Note", "إشعار دائن"),
}


def print_block(source_doctype: str, source_name: str,
                number: str | None = None) -> dict | None:
	"""QR image, bilingual title and chain ids for a printed bill."""
	filters = {"source_doctype": source_doctype, "source_name": source_name,
	           "document_type": "Invoice"}
	if number:
		filters["invoice_number"] = number
	rec = frappe.db.get_value(
		RECORD, filters,
		["invoice_kind", "document_type", "qr", "uuid", "icv", "status",
		 "invoice_hash", "tax_inclusive", "vat_total"],
		as_dict=True, order_by="creation desc")
	if not rec:
		return None
	en, ar = TITLES[(rec.document_type, rec.invoice_kind)]
	return {
		"title": en, "title_ar": ar, "kind": rec.invoice_kind,
		"qr": rec.qr, "qr_image": qr_svg_data_uri(rec.qr),
		"uuid": rec.uuid, "icv": rec.icv, "status": rec.status,
		"hash": rec.invoice_hash,
		"tax_inclusive": rec.tax_inclusive, "vat_total": rec.vat_total,
	}
