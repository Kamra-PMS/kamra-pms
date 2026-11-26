"""Immutable source import with one permanent, audited review decision."""

import frappe
from frappe.model.document import Document

from kamra.ota_finance_money import assert_managed


class OTAStatementImport(Document):
	def validate(self):
		assert_managed(self)
		if self.is_new():
			if self.status != "Pending Review" or self.get("reviewed_by"):
				frappe.throw("New statement imports must await review.")
			return
		old = self.get_doc_before_save()
		if not old or old.status != "Pending Review" or self.status not in ("Approved", "Rejected"):
			frappe.throw("Statement review decisions are immutable.")
		review = {"status", "reviewed_by", "reviewed_at", "reviewed_business_date", "review_note"}
		for df in self.meta.fields:
			if df.fieldname not in review and self.get(df.fieldname) != old.get(df.fieldname):
				frappe.throw("Original statement import references are immutable.")
		if not all(self.get(field) for field in review):
			frappe.throw("A review requires its decision, reviewer, business date, timestamp and note.")

	def on_trash(self):
		frappe.throw("Statement source evidence cannot be deleted.", frappe.PermissionError)

	def before_rename(self, *args, **kwargs):
		frappe.throw("Statement source references cannot be renamed.", frappe.PermissionError)
