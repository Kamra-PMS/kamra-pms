"""Immutable source evidence. Financial effects use kamra.ledger."""

import frappe
from frappe.model.document import Document

from kamra.ota_finance_money import assert_managed


class OTAFinanceClaim(Document):
	def validate(self):
		assert_managed(self, immutable=True)

	def on_trash(self):
		frappe.throw("OTA claim source evidence cannot be deleted.", frappe.PermissionError)

	def before_rename(self, *args, **kwargs):
		frappe.throw("OTA claim source references cannot be renamed.", frappe.PermissionError)
