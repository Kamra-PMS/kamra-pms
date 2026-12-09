# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_url


class iCalFeed(Document):
	def before_insert(self):
		self.export_token = frappe.generate_hash(length=32)

	def validate(self):
		if frappe.db.get_value("Room Type", self.room_type, "property") != self.property:
			frappe.throw(_("That room type belongs to another property."))
		url = (self.import_url or "").strip()
		if url.lower().startswith("webcal://"):
			url = "https://" + url[len("webcal://"):]
		self.import_url = url
		if url and (self.is_new() or self.has_value_changed("import_url")):
			from kamra.webhooks import validate_target_url
			self.import_url = validate_target_url(url)
		self.export_url = get_url(f"/api/method/kamra.ical.feed?token={self.export_token}")
