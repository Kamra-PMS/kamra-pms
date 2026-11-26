import frappe
from frappe import _
from frappe.model.document import Document


class ApartmentWorkOrder(Document):
	def validate(self):
		from kamra.apartment_work_orders import validate_order
		validate_order(self)

	def on_trash(self):
		frappe.throw(_("Work orders are retained for audit and cannot be deleted."), frappe.PermissionError)

	def before_rename(self, *args, **kwargs):
		frappe.throw(_("Work orders cannot be renamed."), frappe.PermissionError)
