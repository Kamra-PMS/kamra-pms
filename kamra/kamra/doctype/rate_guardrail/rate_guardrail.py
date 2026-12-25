# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class RateGuardrail(Document):
	def validate(self):
		if self.get("days_of_week"):
			from kamra.pricing import canonical_days_of_week
			self.days_of_week = canonical_days_of_week(self.days_of_week)
