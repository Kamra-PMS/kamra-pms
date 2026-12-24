# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class PhoneRate(Document):
	def validate(self):
		self.prefix = (self.prefix or "").strip().lstrip("+")
		if self.prefix and not self.prefix.isdigit():
			frappe.throw(_("A prefix is digits only."))
		for field in ("connection_fee", "initial_seconds", "initial_cost", "step_seconds", "step_price",
		              "minimum_charge", "min_length", "max_length"):
			if (self.get(field) or 0) < 0:
				frappe.throw(_("{0} can't be below zero.").format(_(self.meta.get_label(field))))
