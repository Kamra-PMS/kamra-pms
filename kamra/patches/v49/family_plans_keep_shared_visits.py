"""Family plans sold before "Visit Limit Per" existed shared one visit
count. Keep them that way: every plan covering 2 or more people at the
time of this patch counts for the "Whole family". New plans default to
"Each person". Runs once per site (a default marks it done), so a plan a
manager later switches to "Each person" is not changed back."""

from __future__ import annotations

import frappe

DONE = "kamra_family_plans_keep_shared_visits"


def execute():
	if frappe.db.get_default(DONE):
		return
	frappe.db.sql(
		"""update `tabRecreation Plan` set visit_limit_per = 'Whole family'
		   where ifnull(members_allowed, 0) > 1""")
	frappe.db.set_default(DONE, "1")
