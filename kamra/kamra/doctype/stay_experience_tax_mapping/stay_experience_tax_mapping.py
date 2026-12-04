import frappe
from frappe.model.document import Document


class StayExperienceTaxMapping(Document):
	def autoname(self):
		self.name = self.experience

	def validate(self):
		from kamra.stay_charges import assert_mapping_writer

		assert_mapping_writer()
		old = self.get_doc_before_save()
		if old and any(
			self.get(k) != old.get(k) for k in ("property", "account_user", "snapshot", "experience")
		):
			frappe.throw("Stay add-on classification ownership is immutable.")
		if old and int(self.revision) <= int(old.revision):
			frappe.throw("A changed classification requires a new revision.")

	def on_trash(self):
		frappe.throw("Retain Stay add-on classification history.", frappe.PermissionError)

	def before_rename(self, *args, **kwargs):
		frappe.throw("Stay classification identity is immutable.", frappe.PermissionError)
