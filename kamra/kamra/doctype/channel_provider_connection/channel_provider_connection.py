import frappe
from frappe.model.document import Document


class ChannelProviderConnection(Document):
	def validate(self):
		if self.outbound_send_url and (self.is_new() or self.has_value_changed("outbound_send_url")):
			# messages and the stored credentials are posted there: public https only
			from kamra.webhooks import validate_target_url
			self.outbound_send_url = validate_target_url(self.outbound_send_url)
		# Enforce one active connection per (property, channel). Two live voice
		# lines on the same property would confuse inbound routing.
		if self.active:
			existing = frappe.get_all(
				"Channel Provider Connection",
				filters={
					"property": self.property,
					"channel": self.channel,
					"active": 1,
					"name": ["!=", self.name],
				},
				pluck="name",
				limit=1,
			)
			if existing:
				frappe.throw(
					f"Another active {self.channel} connection already exists "
					f"for {self.property}: {existing[0]}. Deactivate it first."
				)
			if (self.channel == "WhatsApp" and self.provider == "Meta Business"
					and not self.get("app_secret")):
				frappe.msgprint(
					"Set the Meta App Secret: inbound WhatsApp messages are "
					"rejected until it is configured.",
					indicator="orange", alert=True)
