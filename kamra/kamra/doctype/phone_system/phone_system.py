# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class PhoneSystem(Document):
	def validate(self):
		from kamra.pbx import registered_adapters, url_problem
		adapter = registered_adapters().get(self.adapter or "none")
		if not adapter:
			frappe.throw(_("Unknown phone system: {0}.").format(self.adapter))
		if self.url and (problem := url_problem(self.url)):
			frappe.throw(problem)
		adapter.check_system(self)
