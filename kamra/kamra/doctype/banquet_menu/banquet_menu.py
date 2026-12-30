# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


def assert_dishes_of(property: str, dishes) -> None:
	"""A dish shows its name, kitchen and cost wherever it is used: only
	dishes of `property` may be."""
	for dish in {d for d in dishes if d}:
		if frappe.db.get_value("Banquet Dish", dish, "property") != property:
			frappe.throw(_("That dish belongs to another property."), frappe.PermissionError)


class BanquetMenu(Document):
	def validate(self):
		from kamra.tax_split import clean_split
		self.tax_split = clean_split(self.get("tax_split"), self.property)
		old = None if self.is_new() else self.get_doc_before_save()
		kept = {d.dish for d in old.dish_options} if old and old.property == self.property else set()
		assert_dishes_of(self.property, {d.dish for d in self.dish_options} - kept)
