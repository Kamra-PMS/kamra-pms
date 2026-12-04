"""Immutable sale-to-reservation allocation references; money stays in the canonical ledger."""

import frappe
from frappe.model.document import Document


class StayPrepaidAllocation(Document):
	def autoname(self):
		from kamra.stay_vouchers import _name

		self.name = _name(self.property, self.allocation_id)

	def before_insert(self):
		from kamra.stay_vouchers import _WRITE_TOKEN

		if frappe.flags.get("stay_voucher_write_token") is not _WRITE_TOKEN:
			frappe.throw("Voucher allocations require the scoped service.", frappe.PermissionError)

	def validate(self):
		if not self.is_new():
			frappe.throw("Voucher allocation evidence is immutable.", frappe.PermissionError)

	def on_trash(self):
		frappe.throw("Voucher allocation evidence must be retained.", frappe.PermissionError)

	def before_rename(self, *args, **kwargs):
		frappe.throw("Voucher allocation evidence must be retained.", frappe.PermissionError)
