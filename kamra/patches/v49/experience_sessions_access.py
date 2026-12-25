"""Experience sessions and bookings are new record types. Their JSON gives
the roles that use Experience and Recreation today the same access, so a
standard site needs nothing. A site that edited Experience or Recreation
Facility in Role Permission Manager may have given another role access:
that role gets read on the new types too, so nobody loses sight of what
they could see. Safe to run again."""

from __future__ import annotations

import frappe

FROM = ("Experience", "Recreation Facility")
TO = ("Experience Session", "Experience Booking")


def execute():
	readers = set(
		frappe.get_all(
			"Custom DocPerm", filters={"parent": ["in", FROM], "read": 1, "permlevel": 0}, pluck="role"
		)
	)
	for doctype in TO:
		have = set(frappe.get_all("DocPerm", filters={"parent": doctype, "read": 1}, pluck="role")) | set(
			frappe.get_all("Custom DocPerm", filters={"parent": doctype, "read": 1}, pluck="role")
		)
		for role in sorted(readers - have):
			from frappe.permissions import add_permission

			add_permission(doctype, role, 0, "read")
			print(f"experience_sessions_access: {doctype} read for {role}")
