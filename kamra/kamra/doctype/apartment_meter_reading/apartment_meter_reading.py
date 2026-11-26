import frappe
from frappe import _
from frappe.model.document import Document


class ApartmentMeterReading(Document):
	def validate(self):
		from kamra.apartment_meters import validate_reading
		validate_reading(self)

	def on_trash(self):
		frappe.throw(_("Meter readings are retained for audit and cannot be deleted."), frappe.PermissionError)

	def before_rename(self, *args, **kwargs):
		frappe.throw(_("Meter readings cannot be renamed."), frappe.PermissionError)
