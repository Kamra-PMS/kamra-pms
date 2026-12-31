# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class BanquetServiceItem(Document):
	def validate(self):
		from kamra.tax_split import clean_split
		self.tax_split = clean_split(self.get("tax_split"), self.property)
