import frappe
from frappe import _
from frappe.model.document import Document


class ApartmentLease(Document):
	def validate(self):
		from kamra.apartment import validate_lease
		validate_lease(self)
		from kamra.channel_room_pool import validate_apartment_pool_change
		validate_apartment_pool_change(self)

	def on_trash(self):
		frappe.throw(_("Apartment leases are retained for audit and cannot be deleted."), frappe.PermissionError)

	def before_rename(self, *args, **kwargs):
		frappe.throw(_("Apartment leases cannot be renamed."), frappe.PermissionError)
