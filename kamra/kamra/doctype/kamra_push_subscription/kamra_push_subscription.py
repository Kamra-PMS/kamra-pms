# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import hashlib

from frappe.model.document import Document


class KamraPushSubscription(Document):
	def autoname(self):
		# one row per phone: the address is too long to be a name
		self.name = hashlib.sha256(self.endpoint.encode()).hexdigest()
