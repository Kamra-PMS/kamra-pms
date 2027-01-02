import frappe
from frappe.model.document import Document


class ChannelManagerConnection(Document):
	def on_update(self):
		# staff may just have added the Messages & Reviews app: read again now
		from kamra.guest_inbox import _no_app_key
		frappe.cache.delete_value(_no_app_key(self.name))

	def validate(self):
		if self.endpoint and (self.is_new() or self.has_value_changed("endpoint")):
			# the stored API key is sent there: configure only, public https only
			if not self.is_new() and not self.flags.ignore_permissions and \
					not frappe.has_permission(self.doctype, "configure",
					                          ignore_share_permissions=True):
				frappe.throw("Changing the API endpoint needs the configure permission.",
				             frappe.PermissionError)
			from kamra.webhooks import validate_target_url
			self.endpoint = validate_target_url(self.endpoint)
		# Inbound webhooks are refused until the connection can authenticate
		# them - say so up front instead of letting bookings silently bounce.
		# Nestiz's is registered by Kamra (channels.nestiz.create_rooms), and its
		# bookings are polled without one.
		if not self.active or self.provider == "Nestiz":
			return
		if self.provider == "AioSell":
			missing = not (self.api_username and self.api_key)
			what = "API username and API key"
		else:
			missing = not self.webhook_secret
			what = "webhook secret"
		if missing:
			frappe.msgprint(
				f"Set the {what}: inbound bookings from {self.provider} are "
				"rejected until it is configured.",
				indicator="orange", alert=True)
