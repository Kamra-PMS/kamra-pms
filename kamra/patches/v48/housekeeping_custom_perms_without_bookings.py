"""Housekeeping no longer reads bookings (reservation.json): its screens only
need the permission to follow instructions. Sites that edited Reservation in
Role Permission Manager carry Custom DocPerms that replace the JSON perms, so
take the reading out there too."""

import frappe


def execute():
	for name in frappe.get_all("Custom DocPerm", pluck="name", filters={
			"parent": "Reservation", "permlevel": 0,
			"role": ("in", ("Housekeeping", "Housekeeping Supervisor"))}):
		frappe.db.set_value("Custom DocPerm", name, {
			"select": 1, "read": 0, "report": 0, "export": 0, "print": 0, "email": 0,
			"share": 0, "write": 0, "create": 0, "delete": 0})
	frappe.clear_cache(doctype="Reservation")
