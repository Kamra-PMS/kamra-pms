# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class AIAssistantSettings(Document):
	def validate(self):
		if self.has_value_changed("base_url"):
			from kamra.assistant import check_base_url
			check_base_url(self.base_url)
