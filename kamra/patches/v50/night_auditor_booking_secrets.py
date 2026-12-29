"""Night Auditor checks guests in, so a site that edited Reservation in Role
Permission Manager still needs permlevel 1 read. Companion ID numbers move
to that level with this release."""

import frappe


def execute():
	if not frappe.db.exists("Custom DocPerm", {"parent": "Reservation"}):
		return
	roles = {"Night Auditor"}
	if frappe.db.has_column("Custom DocPerm", "handle_stays"):
		# a role copied from Front Desk before level 1 existed: without it, its
		# next edit of the guest list would blank every companion's ID
		roles.update(frappe.get_all("Custom DocPerm", filters={
			"parent": "Reservation", "permlevel": 0, "write": 1, "handle_stays": 1}, pluck="role"))
	for role in sorted(roles):
		if frappe.db.exists("Custom DocPerm", {
				"parent": "Reservation", "role": role, "permlevel": 1}):
			continue
		frappe.get_doc({
			"doctype": "Custom DocPerm", "parent": "Reservation", "parenttype": "DocType",
			"parentfield": "permissions", "role": role, "permlevel": 1,
			"read": 1, "write": 1,
		}).insert(ignore_permissions=True)
	frappe.clear_cache(doctype="Reservation")
