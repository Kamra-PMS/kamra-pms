"""Immutable reviewed allocation. Money posts through kamra.ledger."""

import frappe
from frappe.model.document import Document

from kamra.ota_finance_money import assert_managed


class OTAFinanceAllocation(Document):
	def validate(self):
		assert_managed(self, immutable=True)
		if self.status != "Posted" or not self.get("ledger_ref"):
			frappe.throw("An allocation must carry its posted ledger reference.")

	def on_trash(self):
		frappe.throw("Allocation evidence cannot be deleted; enter reviewed correcting evidence.", frappe.PermissionError)

	def before_rename(self, *args, **kwargs):
		frappe.throw("Allocation source references cannot be renamed.", frappe.PermissionError)
