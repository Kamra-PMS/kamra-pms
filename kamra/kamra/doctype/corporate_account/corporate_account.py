# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class CorporateAccount(Document):
	def validate(self):
		from kamra import tax_exempt
		tax_exempt.guard(self)
