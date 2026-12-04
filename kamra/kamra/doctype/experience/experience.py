import frappe
from frappe.model.document import Document


class Experience(Document):
	def autoname(self):
		if self.get("stay_snapshot"):
			from hashlib import sha256

			self.name = sha256((self.stay_snapshot + "\0" + self.stay_source_id).encode()).hexdigest()

	def validate(self):
		old = self.get_doc_before_save()
		managed = self.get("stay_snapshot") or (old and old.get("stay_snapshot"))
		if managed or self.get("stay_source") or self.get("stay_source_id"):
			from kamra.stay_experiences import assert_writer

			assert_writer()
			if (
				not self.get("stay_snapshot")
				or self.price
				or self.gst_rate
				or not self.disabled
				or self.show_on_booking_page
			):
				frappe.throw("Stay Experiences are read-only source references; sell them through Stay.")
			if old and any(
				self.get(k) != old.get(k) for k in ("property", "stay_snapshot", "stay_source_id")
			):
				frappe.throw("Stay Experience ownership cannot be changed.")

	def on_trash(self):
		if self.get("stay_snapshot"):
			frappe.throw("Retire this add-on in Stay and sync; retain its reference.", frappe.PermissionError)

	def before_rename(self, old, new, merge=False):
		if self.get("stay_snapshot"):
			frappe.throw("Stay Experience identity is immutable.", frappe.PermissionError)
