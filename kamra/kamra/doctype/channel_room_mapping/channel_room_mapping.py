import frappe
from frappe import _
from frappe.model.document import Document


class ChannelRoomMapping(Document):
	def validate(self):
		from kamra.beds24_tenant import assert_mapping_scope
		assert_mapping_scope(self)
		from kamra.channel_room_pool_config import guard_mapping_change
		guard_mapping_change(self)
		# a connection pushes one property's inventory: its mappings may only
		# name that property's room types
		if not (self.connection and self.room_type):
			return
		if frappe.db.get_value("Channel Manager Connection", self.connection, "provider") == "Beds24":
			from kamra.channels.beds24 import Beds24Error, _integer, _price_identity
			try:
				room_id = _integer(self.external_room_id)
				if self.external_rate_id and _price_identity(self.external_rate_id)[0] != room_id:
					frappe.throw(_("The Beds24 daily price must belong to the mapped room."))
			except Beds24Error:
				frappe.throw(_("Use a positive Beds24 room ID and a daily price ID such as 763272:price1."))
		conn_prop = frappe.db.get_value(
			"Channel Manager Connection", self.connection, "property")
		rt_prop = frappe.db.get_value("Room Type", self.room_type, "property")
		if conn_prop and rt_prop and conn_prop != rt_prop:
			frappe.throw(_("Room type {0} belongs to {1}, not to this "
			               "connection's property {2}.").format(
				self.room_type, rt_prop, conn_prop))
		# a provider rate plan sells one Kamra plan: two mappings with the same
		# id would price it twice
		if self.external_rate_id and frappe.db.exists("Channel Room Mapping", {
				"connection": self.connection, "external_rate_id": self.external_rate_id,
				"name": ("!=", self.name or "")}):
			frappe.throw(_("Provider rate plan {0} is already mapped on this connection.").format(
				self.external_rate_id))
		if self.rate_plan and conn_prop:
			plan_prop = frappe.db.get_value("Rate Plan", self.rate_plan, "property")
			if plan_prop and plan_prop != conn_prop:
				frappe.throw(_("Rate plan {0} belongs to {1}, not to this connection's property {2}.").format(
					self.rate_plan, plan_prop, conn_prop))

	def on_trash(self):
		from kamra.channel_room_pool_config import guard_mapping_change
		guard_mapping_change(self, "on_trash")
		from kamra.beds24_tenant import assert_mapping_scope
		assert_mapping_scope(self)
