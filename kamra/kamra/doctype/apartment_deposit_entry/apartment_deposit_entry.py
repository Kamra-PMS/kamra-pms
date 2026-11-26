import frappe
from frappe import _
from frappe.model.document import Document


class ApartmentDepositEntry(Document):
	def validate(self):
		from kamra.apartment_deposit import validate_deposit_entry
		validate_deposit_entry(self)

	def on_trash(self):
		frappe.throw(_("Deposit facts are retained for audit and cannot be deleted."), frappe.PermissionError)

	def before_rename(self, *args, **kwargs):
		frappe.throw(_("Deposit facts cannot be renamed."), frappe.PermissionError)
