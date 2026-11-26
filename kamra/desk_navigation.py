"""Presentation-only Desk navigation. Never grants access or changes routes.

Business users work in the PMS; ordinary setup starts with Company/Property.
System Manager is also used for setup, so technical navigation requires an
explicit site-config user allowlist in addition to that existing role.
"""

import frappe


def boot_session(bootinfo):
	"""Add a UI policy; keep every native permission and routing payload intact."""
	if frappe.conf.get("kamra_desk_navigation_enabled", 1) in (0, "0", False):
		return

	user = frappe.session.user
	if user in ("Administrator", "Guest"):
		return

	roles = set(frappe.get_roles())
	is_setup = "System Manager" in roles
	technical_users = frappe.conf.get("kamra_desk_technical_users", [])
	# A malformed string/dict must never act as substring membership.
	if (is_setup and isinstance(technical_users, list)
			and all(isinstance(name, str) for name in technical_users)
			and user in technical_users):
		return

	links = [{"label": "TravigoPMS", "url": "/"}]
	if is_setup:
		readable = bootinfo.get("user", {}).get("can_read", [])
		for doctype, url in (
			("PMS Company", "/desk/kamra/pms-company"),
			("Property", "/desk/kamra/property"),
		):
			# Match existing router metadata AND server permission. Row scope and
			# create/write checks still run normally when the route is opened.
			if doctype in readable and frappe.has_permission(doctype, "read"):
				links.append({"label": doctype, "url": url})

	bootinfo["kamra_desk_navigation"] = {
		"mode": "setup" if is_setup else "product",
		"links": links,
	}
