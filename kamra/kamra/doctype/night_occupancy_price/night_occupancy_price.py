# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class NightOccupancyPrice(Document):
	def validate(self):
		if flt(self.single_occupancy_price) < 0 or flt(self.extra_adult_price) < 0:
			frappe.throw(_("A price can't be below zero."))
		if frappe.db.get_value("Room Type", self.room_type, "property") != self.property:
			frappe.throw(_("That {0} is not at this property.").format(_("Room Type")))
