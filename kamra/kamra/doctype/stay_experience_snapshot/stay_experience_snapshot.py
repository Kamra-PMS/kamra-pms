import frappe
from frappe.model.document import Document


class StayExperienceSnapshot(Document):
	def autoname(self):
		from hashlib import sha256

		self.name = sha256(self.property.encode()).hexdigest()

	def validate(self):
		from kamra.stay_experiences import assert_writer

		assert_writer()
		old = self.get_doc_before_save()
		if old and any(
			self.get(k) != old.get(k) for k in ("property", "source_scope", "account_user", "currency")
		):
			frappe.throw("Stay catalog ownership is immutable.")

	def on_trash(self):
		frappe.throw("Retain Stay catalog ownership and replay evidence.", frappe.PermissionError)
