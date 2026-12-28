# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class AIAssistantSettings(Document):
	def validate(self):
		if self.has_value_changed("base_url"):
			from kamra.assistant import check_base_url
			check_base_url(self.base_url)
			self.keep_key_with_its_provider()

	def keep_key_with_its_provider(self):
		"""A saved key belongs to the provider it was saved for. Changing the
		provider and leaving the key blank would send it to the new one."""
		from kamra.assistant_privacy import same_provider
		before = self.get_doc_before_save()
		if (before and self.is_dummy_password(self.api_key or "")
				and not same_provider(before.base_url, self.base_url)):
			frappe.throw(_("Paste the new provider's API key too. The saved key "
			               "belongs to the old provider and is not sent to another one."))
