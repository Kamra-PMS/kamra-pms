# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


# what only Kamra's posting code writes
_MONEY_FIELDS = ("status", "invoice_number", "charges_total", "tax_total",
                 "rounding_adjustment", "grand_total", "payments_total", "balance")


def _rows(doc, table):
	return [(r.name, r.get("charge_type") or r.get("mode"), round(float(r.amount or 0), 6),
	         float(r.get("gst_rate") or 0), r.get("reversal_of"))
	        for r in (doc.get(table) or [])] if doc else []


class Folio(Document):
	def validate(self):
		self.guard_client_edit()
		self.guard_closed()
		from kamra import tax_exempt
		tax_exempt.guard(self)
		tax_exempt.bill_new_lines(self)
		self.stamp_payment_currency()
		from kamra.ledger import stamp_gl_codes
		stamp_gl_codes(self)

	def on_update(self):
		from kamra.ledger import sync_rounding_ledger
		sync_rounding_ledger(self)

	def stamp_payment_currency(self):
		"""Every payment row carries the property's currency unless a writer
		set one (FX rows do). One guard here covers all writers (#341)."""
		missing = [p for p in self.payments if not p.currency]
		if missing:
			from kamra.localization import default_currency, pack_for
			cur = (frappe.get_cached_value("Property", self.property, "currency")
			       or default_currency(pack_for(self.property)))
			for p in missing:
				p.currency = cur

	def guard_client_edit(self):
		"""A charge, a payment, a void and a close each go through their own
		endpoint: the cashier PIN, the open till, the reason and the ledger
		entry live there. An edit of the record itself (Desk, /api/resource,
		frappe.client) would skip all of it and mark a bill paid with no money
		taken, so it may not touch the money on the bill."""
		from kamra.authz import generic_edit
		if not generic_edit():
			return
		# a new bill is held to a blank one: no closed or invoiced bill out of thin air
		old = (None if self.is_new() else self.get_doc_before_save()) or frappe.new_doc("Folio")
		# `or 0`: 100 from a client and 100.0 from the database are the same
		changed = any(_rows(self, t) != _rows(old, t) for t in ("charges", "payments")) \
			or any((self.get(f) or 0) != (old.get(f) or 0) for f in _MONEY_FIELDS)
		if changed:
			frappe.throw(_("Charges and payments are posted from the bill's own screen, "
			               "not by editing the record."), frappe.PermissionError)

	def guard_closed(self):
		"""Once the GST invoice number is assigned the bill is frozen:
		no reopening, no renumbering, no touching charge lines — only
		settling payments may still be recorded. Adjustments belong on a
		new folio (credit note territory), not inside an issued invoice.

		The one sanctioned way through: kamra.folio.cancel_invoice, which
		first books the number into the Cancelled Invoice register (the
		sequence never loses a bill) and sets this flag for its own save."""
		from kamra.ledger import calc_digits
		digits = calc_digits(self.property)
		if getattr(frappe.flags, "kamra_invoice_cancel", False):
			return
		if self.is_new():
			return
		old = self.get_doc_before_save()
		if not old or old.status != "Closed":
			return
		if self.status != "Closed" or 				self.invoice_number != old.invoice_number:
			frappe.throw(_("A closed folio cannot be reopened or renumbered."))

		def sig(rows):
			return [(r.charge_type, str(r.posting_date),
			         round(float(r.amount or 0), digits),
			         float(r.gst_rate or 0)) for r in rows]
		if sig(self.charges) != sig(old.charges):
			frappe.throw(_(
				"Invoice {0} is issued — its charges are frozen. Post "
				"adjustments on a new folio.").format(old.invoice_number))
		if len(self.payments) < len(old.payments):
			frappe.throw(_("Payments cannot be removed from a closed folio."))
