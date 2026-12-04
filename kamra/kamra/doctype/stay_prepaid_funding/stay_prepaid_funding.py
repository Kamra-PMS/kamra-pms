"""Immutable reference to an existing canonical folio payment, not another ledger."""

from hashlib import sha256

import frappe
from frappe.model.document import Document


class StayPrepaidFunding(Document):
	def autoname(self):
		from kamra.stay_receipts import _name

		self.name = _name(self.property, self.account_user, self.source_kind, self.source_id)

	def before_insert(self):
		self.source_key = sha256(
			(self.property + "\0" + self.source_kind + "\0" + self.source_id).encode()
		).hexdigest()
		from kamra.stay_prepaid import _WRITE_TOKEN

		if frappe.flags.get("stay_prepaid_write_token") is not _WRITE_TOKEN:
			frappe.throw(
				"Stay prepaid fundings can only be recorded by their scoped service.", frappe.PermissionError
			)

	def validate(self):
		if not self.is_new():
			frappe.throw("Stay prepaid funding evidence is immutable.", frappe.PermissionError)

	def on_trash(self):
		frappe.throw("Stay prepaid funding evidence must be retained.", frappe.PermissionError)

	def before_rename(self, *args, **kwargs):
		frappe.throw("Stay prepaid funding evidence must be retained.", frappe.PermissionError)
