# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from kamra.authz import assert_property_access
from kamra.occupancy import assert_room_block_inventory, lock_property


class RoomBlock(Document):
	def validate(self):
		assert_property_access(self.property)
		lock_property(self.property)
		old = self.get_doc_before_save()
		if old and old.property != self.property:
			frappe.throw(_("A room block cannot be moved to another property."), frappe.PermissionError)
		self.validate_lease_ownership(old)
		if getdate(self.to_date) <= getdate(self.from_date):
			frappe.throw(_("The block's 'To' date must be after its 'From' date."))
		if self.block_status not in ("Active", "Released"):
			frappe.throw(_("Invalid room block status."))
		self.validate_room_property()
		assert_room_block_inventory(self)

	def validate_lease_ownership(self, old=None):
		old = old or self.get_doc_before_save()
		previous = old.get("apartment_lease") if old else None
		current = self.get("apartment_lease")
		if old and previous != current:
			frappe.throw(_("A room block's lease ownership cannot be changed."), frappe.PermissionError)
		if current or previous:
			from kamra.apartment import apartment_action_allowed
			if not apartment_action_allowed(self):
				frappe.throw(_("Manage a lease-owned block through Apartment."), frappe.PermissionError)

	def validate_room_property(self):
		room_prop = frappe.db.get_value("Room", self.room, "property", for_update=True)
		if room_prop != self.property:
			frappe.throw(_("Select a room at this property."), frappe.PermissionError)

	def validate_no_reservation_clash(self):
		"""Compatibility entry point; enforce all inventory consumers, not only assigned stays."""
		assert_room_block_inventory(self)

	def on_trash(self):
		assert_property_access(self.property)
		lock_property(self.property)
		owner = frappe.db.get_value("Room Block", self.name, "apartment_lease", for_update=True)
		if owner:
			frappe.throw(_("Lease room blocks are retained for occupancy history."), frappe.PermissionError)
