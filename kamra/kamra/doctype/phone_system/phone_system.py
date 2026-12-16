# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class PhoneSystem(Document):
	def validate(self):
		from kamra.pbx import registered_adapters
		if (self.adapter or "none") not in registered_adapters():
			frappe.throw(_("Unknown phone system: {0}.").format(self.adapter))
