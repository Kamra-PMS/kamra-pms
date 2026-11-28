# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from kamra.authz import assert_property_access
from kamra.monthly_quota import assert_monthly_quota_inventory
from kamra.occupancy import lock_property


class MonthlyRoomQuota(Document):
	def validate(self):
		assert_property_access(self.property)
		lock_property(self.property)
		old = self.get_doc_before_save()
		if old and old.property != self.property:
			frappe.throw(_("A monthly quota cannot be moved to another property."), frappe.PermissionError)
		if getdate(self.to_date) <= getdate(self.from_date):
			frappe.throw(_("The quota 'To' date must be after its 'From' date."))
		if int(self.quota_rooms or 0) < 0:
			frappe.throw(_("Quota rooms cannot be negative."))
		if self.status not in ("Active", "Released"):
			frappe.throw(_("Invalid monthly quota status."))
		rt_prop = frappe.db.get_value("Room Type", self.room_type, "property", for_update=True)
		if rt_prop != self.property:
			frappe.throw(_("Select a room type at this property."), frappe.PermissionError)
		if self.status == "Active":
			assert_monthly_quota_inventory(self)
