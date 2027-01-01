# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class MealPlan(Document):
	def validate(self):
		from kamra.tax_split import clean_split
		from kamra.package import clean_components
		self.tax_split = clean_split(self.tax_split, self.property)
		self.package_components = clean_components(self.get("package_components"), self.property)
