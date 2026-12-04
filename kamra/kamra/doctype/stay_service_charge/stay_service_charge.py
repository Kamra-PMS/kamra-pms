"""Immutable Stay order-line reference to a canonical standalone supply."""

import frappe
from frappe.model.document import Document


class StayServiceCharge(Document):
	def autoname(self):
		from kamra.stay_service_charges import _name

		self.name = _name(self.property, self.charge_key)

	def before_insert(self):
		from kamra.stay_service_charges import _WRITE_TOKEN

		if frappe.flags.get("stay_service_charge_token") is not _WRITE_TOKEN:
			frappe.throw("Stay service charges require their scoped service.", frappe.PermissionError)

	def validate(self):
		if not self.is_new():
			frappe.throw("Stay service charge evidence is immutable.", frappe.PermissionError)

	def on_trash(self):
		frappe.throw("Stay service charge evidence must be retained.", frappe.PermissionError)

	def before_rename(self, *args, **kwargs):
		frappe.throw("Stay service charge evidence must be retained.", frappe.PermissionError)
