# Copyright (c) 2026, Kamra and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class RoomAssetCount(Document):
	def validate(self):
		"""Written only through kamra.room_assets (it sets the flag), so the
		room sheet and its counts keep one write path."""
		if not self.flags.kamra_room_assets:
			frappe.throw(_("Change room assets from the Room Assets screen."),
			             frappe.PermissionError)
