# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from kamra.booking_sources import on_travel_agent_change


class TravelAgent(Document):
	def on_update(self):
		on_travel_agent_change(self)

	def on_trash(self):
		on_travel_agent_change(self, "on_trash")
