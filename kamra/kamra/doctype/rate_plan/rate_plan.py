# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class RatePlan(Document):
	def validate(self):
		# only a percent can move a price per guest: an amount or a fixed price
		# is for the room, and a plan with its own nights has no modifier
		if self.get("own_prices") or self.modifier_type != "Percent":
			self.modifier_on_meals = 0
