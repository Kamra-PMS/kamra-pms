"""Exchange rates, cashiers, reason and transaction codes, and the till and
deposit records are written by Kamra's own endpoints, which check the
action's permission (doctype JSON). Sites that edited these doctypes in Role
Permission Manager carry Custom DocPerms that replace the JSON perms, so take
the same writes out there. Safe to run again."""

from __future__ import annotations

import frappe

# doctype -> roles that lose create/write/delete (None: every role but System Manager)
STRIP = {
	"Exchange Rate": ("Front Desk", "Kamra Agent"),
	"Cashier": ("Front Desk", "Finance", "Kamra Agent"),
	"Reason Code": ("Front Desk", "Kamra Agent"),
	"Transaction Code": ("Front Desk", "Kamra Agent"),
	"Exchange Transaction": None,
	"Petty Cash Voucher": None,
	"Security Deposit": None,
	"Cash Transfer": None,
}


def execute():
	for doctype, roles in STRIP.items():
		# the deploy log shows what was taken away, before it is
		role_filter = ["in", roles] if roles else ["!=", "System Manager"]
		for row in frappe.get_all(
				"Custom DocPerm",
				filters={"parent": doctype, "role": role_filter},
				or_filters={"write": 1, "create": 1, "delete": 1},
				fields=["name", "role", "permlevel", "write", "create", "delete"]):
			print(f"money_writes_out_of_custom_docperms: {doctype} / {row.role} "
			      f"(level {row.permlevel}): write {row.write}, create {row.create}, "
			      f"delete {row['delete']} -> 0 [{row.name}]")
		if roles:
			frappe.db.sql(
				"""UPDATE `tabCustom DocPerm` SET `write` = 0, `create` = 0, `delete` = 0
				WHERE parent = %(doctype)s AND role IN %(roles)s""",
				{"doctype": doctype, "roles": roles})
		else:
			frappe.db.sql(
				"""UPDATE `tabCustom DocPerm` SET `write` = 0, `create` = 0, `delete` = 0
				WHERE parent = %(doctype)s AND role != 'System Manager'""",
				{"doctype": doctype})
		frappe.clear_cache(doctype=doctype)
