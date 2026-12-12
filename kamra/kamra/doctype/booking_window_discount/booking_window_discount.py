# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt


class BookingWindowDiscount(Document):
	def validate(self):
		if cint(self.days) < (1 if self.rule == "Early bird" else 0):
			frappe.throw(_("Days before arrival is at least 1 for an early-bird discount, 0 for last minute."))
		if flt(self.value) <= 0 or (self.discount_type == "Percent" and flt(self.value) >= 100):
			frappe.throw(_("The discount is more than 0, and under 100%."))
		if self.room_type and frappe.db.get_value("Room Type", self.room_type, "property") != self.property:
			frappe.throw(_("That room type is not at this property."))
