# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class MealPlan(Document):
	def validate(self):
		before = self.get_doc_before_save()
		if before and before.code != self.code:
			self.refuse_while_sold_on_a_channel(before.code)
		from kamra.tax_split import clean_split
		self.tax_split = clean_split(self.tax_split, self.property)

	def on_trash(self):
		self.refuse_while_sold_on_a_channel(self.code)

	def refuse_while_sold_on_a_channel(self, code):
		"""The mappings name the plan by its code: without it the channel's rate
		plan would have no price to send."""
		connections = frappe.get_all("Channel Manager Connection",
			filters={"property": self.property}, pluck="name")
		if connections and frappe.db.exists("Channel Room Mapping", {
				"connection": ("in", connections), "meal_plan_code": code}):
			frappe.throw(_("{0} is sold on a channel. Choose another meal plan in OTA Room Mappings first.").format(code))
