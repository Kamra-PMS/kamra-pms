# Copyright (c) 2026, Koala AI Solutions and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class KamraConnectSettings(Document):
	def validate(self):
		# The server sends the stored Connect key to hub_url, so only IT may repoint it.
		if self.has_value_changed("hub_url") and not frappe.flags.in_install:
			from kamra.authz import IT_ADMIN

			if not set(IT_ADMIN) & set(frappe.get_roles()):
				frappe.throw(_("Only IT can change the Kamra Connect hub address."), frappe.PermissionError)
