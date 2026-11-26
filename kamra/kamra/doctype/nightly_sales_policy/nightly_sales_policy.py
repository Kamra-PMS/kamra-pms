from frappe.model.document import Document


class NightlySalesPolicy(Document):
	def validate(self):
		from kamra.nightly_quota import validate_policy
		validate_policy(self)

	def on_trash(self):
		from kamra.nightly_quota import guard_policy_delete
		guard_policy_delete(self)
