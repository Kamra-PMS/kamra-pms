from frappe.model.document import Document


class TTLockConnection(Document):
	def validate(self):
		from kamra.ttlock_settings import validate

		validate(self)

	def on_trash(self):
		import frappe

		from kamra.ttlock import STATE, TERMINAL

		if frappe.db.exists(STATE, {"connection": self.name, "status": ["not in", TERMINAL]}):
			frappe.throw("Resolve outstanding guest credentials before deleting this connection.")
