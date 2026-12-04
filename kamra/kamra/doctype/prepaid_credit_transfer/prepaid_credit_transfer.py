"""Immutable links between existing folios; money stays on the folio ledger."""

import frappe
from frappe.model.document import Document


class PrepaidCreditTransfer(Document):
	def before_insert(self):
		from kamra.prepaid_credit import _WRITE_TOKEN

		if frappe.flags.get("prepaid_credit_write_token") is not _WRITE_TOKEN:
			frappe.throw("Use the canonical prepaid allocation service.", frappe.PermissionError)

	def validate(self):
		if not self.is_new():
			frappe.throw("Prepaid allocation references are immutable.", frappe.PermissionError)

	def on_trash(self):
		frappe.throw("Prepaid allocation references must be retained.", frappe.PermissionError)

	def before_rename(self, *args, **kwargs):
		frappe.throw("Prepaid allocation references must be retained.", frappe.PermissionError)
