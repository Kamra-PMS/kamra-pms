"""Bring sites that edited Reservation in Role Permission Manager in line with
reservation.json: their Custom DocPerms replace the JSON perms.

- Housekeeping reads bookings (select + read only), so it can prepare rooms;
  the property setting hk_sees_bookings (on by default) decides whether it
  sees any (kamra.authz.property_query_conditions).
- The guest's ID scan, signature, key cards and check-in link moved to
  permlevel 1: the roles that handle stays get that level here too, or they
  would stop seeing them.

Safe to run again: it sets the same values and adds a row only when missing."""

import frappe

LEVEL_ONE = ("System Manager", "Hotel Admin", "Front Desk", "Kamra Agent")


def execute():
	if not frappe.db.exists("Custom DocPerm", {"parent": "Reservation"}):
		return
	for name in frappe.get_all("Custom DocPerm", pluck="name", filters={
			"parent": "Reservation", "permlevel": 0,
			"role": ("in", ("Housekeeping", "Housekeeping Supervisor"))}):
		frappe.db.set_value("Custom DocPerm", name, {
			"select": 1, "read": 1, "report": 0, "export": 0, "print": 0, "email": 0,
			"share": 0, "write": 0, "create": 0, "delete": 0})
	for role in LEVEL_ONE:
		if not frappe.db.exists("Custom DocPerm", {"parent": "Reservation", "role": role, "permlevel": 1}):
			frappe.get_doc({"doctype": "Custom DocPerm", "parent": "Reservation", "parenttype": "DocType",
			                "parentfield": "permissions", "role": role, "permlevel": 1,
			                "read": 1, "write": 1}).insert(ignore_permissions=True)
	frappe.clear_cache(doctype="Reservation")
