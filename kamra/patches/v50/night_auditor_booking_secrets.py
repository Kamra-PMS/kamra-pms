"""Night Auditor checks guests in, so a site that edited Reservation in Role
Permission Manager still needs permlevel 1 read. Companion ID numbers move
to that level with this release."""

import frappe


def execute():
	if not frappe.db.exists("Custom DocPerm", {"parent": "Reservation"}):
		return
	if not frappe.db.exists("Custom DocPerm", {
			"parent": "Reservation", "role": "Night Auditor", "permlevel": 1}):
		frappe.get_doc({
			"doctype": "Custom DocPerm", "parent": "Reservation", "parenttype": "DocType",
			"parentfield": "permissions", "role": "Night Auditor", "permlevel": 1,
			"read": 1, "write": 1,
		}).insert(ignore_permissions=True)
	frappe.clear_cache(doctype="Reservation")
