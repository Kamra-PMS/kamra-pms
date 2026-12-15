# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class BanquetDish(Document):
	def validate(self):
		# the recipe costs the dish from these ingredients: this property's only
		from kamra.inventory import check_recipe
		check_recipe(self)
