# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from kamra.demo_guard import refuse_ai_change

DEFAULT_BASE = "https://api.openai.com/v1"


class AIAssistantSettings(Document):
	def validate(self):
		refuse_ai_change()
		if self.has_value_changed("base_url"):
			from kamra.assistant import check_base_url
			check_base_url(self.base_url)
			self._keep_key_with_its_provider()

	def on_trash(self):
		refuse_ai_change()

	def _keep_key_with_its_provider(self):
		"""A saved key goes to the provider it was saved for, never to a new
		address: whoever can edit this form cannot read the key, and must not be
		able to have it sent to a server of their own."""
		before = self.get_doc_before_save()
		if not before or not self.api_key or not self.is_dummy_password(self.api_key):
			return      # new row, key cleared, or a new key pasted with the address
		if (self.base_url or DEFAULT_BASE).rstrip("/") != (before.base_url or DEFAULT_BASE).rstrip("/"):
			frappe.throw(_("Paste the API key for the new provider. The saved key is only sent to the provider it was saved for."))
