"""Immutable normalized row from one preserved manual statement."""

import frappe
from frappe.model.document import Document

from kamra.ota_finance_money import assert_managed


class OTAStatementRow(Document):
	def validate(self):
		assert_managed(self, immutable=True)

	def on_trash(self):
		frappe.throw("Statement row evidence cannot be deleted.", frappe.PermissionError)

	def before_rename(self, *args, **kwargs):
		frappe.throw("Statement row references cannot be renamed.", frappe.PermissionError)
