import frappe
from frappe.model.document import Document


class PMSCompany(Document):
	def validate(self):
		if frappe.session.user != "Administrator" and "System Manager" not in frappe.get_roles():
			frappe.throw("Only an IT administrator can manage PMS Companies.", frappe.PermissionError)
		self.company_name = (self.company_name or "").strip()
		self.company_code = (self.company_code or "").strip().upper()
		if not self.company_name or not self.company_code:
			frappe.throw("Set the Company name and code.")
