import frappe
from frappe import _
from frappe.model.document import Document


class ApartmentWorkEvidence(Document):
	def validate(self):
		from kamra.apartment_work_orders import validate_evidence
		validate_evidence(self)

	def on_trash(self):
		frappe.throw(_("Work evidence is retained for audit and cannot be deleted."), frappe.PermissionError)

	def before_rename(self, *args, **kwargs):
		frappe.throw(_("Work evidence cannot be renamed."), frappe.PermissionError)
