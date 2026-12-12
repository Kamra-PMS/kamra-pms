"""Tax-exempt guests, companies and stays: a diplomat, an SEZ unit or a
government body in India, an exempt organisation elsewhere.

The guest or company profile carries the exemption and its reason (the
certificate number). A new stay takes it from its company, else its guest,
and each bill of the stay takes it from the stay. An exempt bill charges no
tax: a line keeps the rate it would carry in `tax_exempted_rate` and bills
0%, so lifting the exemption puts the tax back on the same lines. Levies
stay (they are lines of their own); only the tax on them goes. This works on
the tax rate every country pack posts (`gst_rate`), so it is the same in
every country.

Only kamra.api.set_tax_exempt changes it, which needs Folio: exempt_tax
(Hotel Admin and Finance by default, set in Role Permission Manager)."""

import frappe
from frappe import _
from frappe.utils import cint, flt

FIELDS = ("tax_exempt", "tax_exempt_reason")
PERM = ("Folio", "exempt_tax")


def _state(doc) -> tuple:
	return cint(doc.get("tax_exempt")), (doc.get("tax_exempt_reason") or "").strip()


def guard(doc) -> None:
	"""Called from validate. A new stay or bill takes the exemption from
	what it belongs to, a new profile starts without one, and afterwards it
	changes only through set_tax_exempt (it sets flags.tax_exempt_change)."""
	if doc.flags.get("tax_exempt_change"):
		return
	if doc.is_new():
		exempt, reason = _default_for(doc)
		doc.tax_exempt, doc.tax_exempt_reason = exempt, reason
		return
	before = doc.get_doc_before_save()
	if before and _state(before) != _state(doc):
		frappe.throw(_("Tax exemption is changed with its own button, which needs "
		               "the right to exempt tax and a reason."), frappe.PermissionError)


def _default_for(doc) -> tuple:
	if doc.doctype == "Reservation":
		for dt, name in (("Corporate Account", doc.get("company")), ("Guest", doc.get("guest"))):
			row = name and frappe.db.get_value(dt, name, FIELDS, as_dict=True)
			if row and cint(row.tax_exempt):
				return 1, row.tax_exempt_reason
	elif doc.doctype == "Folio" and doc.get("reservation") and doc.get("folio_type") != "Group":
		# ponytail: a group master bill collects every room's charges, so it
		# does not follow one room's exemption
		row = frappe.db.get_value("Reservation", doc.reservation, FIELDS, as_dict=True)
		if row and cint(row.tax_exempt):
			return 1, row.tax_exempt_reason
	return 0, None


def _rerate(row, exempt: bool) -> bool:
	"""Bill one line at 0% (keeping its rate) or at its kept rate again."""
	if exempt and flt(row.gst_rate):
		row.tax_exempted_rate, row.gst_rate = row.gst_rate, 0
		return True
	if not exempt and flt(row.get("tax_exempted_rate")):
		row.gst_rate, row.tax_exempted_rate = row.tax_exempted_rate, 0
		return True
	return False


def bill_new_lines(folio) -> None:
	"""Called from Folio.validate: a line posted to an exempt bill bills 0%,
	one moved onto a taxed bill takes its kept rate back. A void's or a
	correction's reversal books back at the tax of the line it reverses, so
	the pair always nets to nothing."""
	old = None if folio.is_new() else folio.get_doc_before_save()
	known = {c.name for c in old.charges} if old else set()
	by_name = {c.name: c for c in folio.charges if c.name}
	exempt = bool(cint(folio.get("tax_exempt")))
	changed = False
	for c in folio.charges:
		if c.name and c.name in known:
			continue
		reverses = c.get("reversal_of") or (c.get("corrects_row") if flt(c.amount) < 0 else None)
		src = by_name.get(reverses) if reverses else None
		if src is not None:
			changed |= (flt(c.gst_rate), flt(c.get("tax_exempted_rate"))) != (
				flt(src.gst_rate), flt(src.get("tax_exempted_rate")))
			c.gst_rate, c.tax_exempted_rate = src.gst_rate, src.get("tax_exempted_rate")
			continue
		changed |= _rerate(c, exempt)
	if changed:
		from kamra.folio import _recalculate
		_recalculate(folio)


def stay_totals(res) -> None:
	"""Called at the end of Reservation.validate: an exempt stay's totals
	carry no tax. The quote's tax waits in exempt_tax_amount and comes back
	when the exemption is lifted."""
	from kamra.ledger import booked_total
	if cint(res.get("tax_exempt")):
		if flt(res.tax_amount):
			res.exempt_tax_amount = flt(res.tax_amount)
			res.tax_amount = 0
			res.amount_after_tax = booked_total(res.property, flt(res.amount_before_tax))
	elif flt(res.get("exempt_tax_amount")):
		res.tax_amount = flt(res.exempt_tax_amount)
		res.exempt_tax_amount = 0
		res.amount_after_tax = booked_total(
			res.property, round(flt(res.amount_before_tax) + flt(res.tax_amount), 3))


def set_folio(folio_name: str, exempt: bool, reason: str | None) -> int:
	"""Make one open bill exempt, or taxed again: every line is re-rated in
	place (posting dates and nights stay as they are) and the Guest ledger
	takes the difference on each line, dated today. Returns the lines
	re-rated."""
	from kamra.folio import _recalculate
	from kamra.ledger import write_ledger_entry
	folio = frappe.get_doc("Folio", folio_name)
	if folio.status == "Closed":
		frappe.throw(_("Bill {0} is invoiced. Cancel the invoice first, or issue a "
		               "credit note.").format(folio.name))
	before = {c.name: flt(c.total) for c in folio.charges}
	folio.tax_exempt = 1 if exempt else 0
	folio.tax_exempt_reason = reason if exempt else None
	rows = [c for c in folio.charges if _rerate(c, exempt)]
	_recalculate(folio)
	folio.flags.tax_exempt_change = True
	folio.save(ignore_permissions=True)
	note = (_("Tax exempt: {0}") if exempt else _("Tax charged again: {0}")).format(reason or "")
	for c in rows:
		diff = round(flt(c.total) - before[c.name], 6)
		first = frappe.db.get_value(
			"Folio Ledger Entry",
			{"source_doctype": "Folio Charge", "source_name": c.name, "folio": folio.name},
			["name", "ledger", "transaction_code"], as_dict=True, order_by="creation asc")
		if first and diff:  # a line that never reached the ledger takes nothing
			write_ledger_entry(
				property=folio.property, folio=folio.name, ledger=first.ledger or "Guest",
				debit=diff if diff > 0 else 0, credit=-diff if diff < 0 else 0,
				description=note, transaction_code=first.transaction_code,
				reversal_of=first.name, source_doctype="Folio Charge", source_name=c.name)
	return len(rows)
