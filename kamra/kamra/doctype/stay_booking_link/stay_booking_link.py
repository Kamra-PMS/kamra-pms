"""Immutable correlation written only by the canonical Stay booking operation."""
import frappe
from frappe.model.document import Document


class StayBookingLink(Document):
    def autoname(self):
        from kamra.stay_booking import _name
        self.name = _name(self.property, self.correlation_key)

    def before_insert(self):
        from kamra.stay_booking import _WRITE_TOKEN
        if frappe.flags.get("stay_booking_write_token") is not _WRITE_TOKEN:
            frappe.throw("Stay correlation can only be created by its booking operation.", frappe.PermissionError)

    def validate(self):
        if not self.is_new():
            frappe.throw("Stay booking correlation is immutable.", frappe.PermissionError)

    def on_trash(self):
        frappe.throw("Stay booking correlation must be retained.", frappe.PermissionError)
