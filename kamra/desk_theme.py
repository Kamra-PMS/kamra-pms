"""Hybrid is a native Desk theme; all other preferences remain Frappe-owned."""

import frappe


def ensure_hybrid_theme_option():
	"""Allow Hybrid and default future users to it; never rewrite preferences."""
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	field = frappe.get_meta("User").get_field("desk_theme")
	options = (field.options or "").splitlines()
	if "Hybrid" not in options:
		make_property_setter("User", "desk_theme", "options", "\n".join([*options, "Hybrid"]), "Text")
	if field.default != "Hybrid":
		make_property_setter("User", "desk_theme", "default", "Hybrid", "Text")


def apply_default_theme(context):
	"""Resolve truly unset native Desk preferences before the initial HTML paint.

	Native session boot has already collapsed null/empty values to Light, so
	read the raw preference here. Saved Light/Automatic may be old defaults
	or deliberate choices: preserve every saved value rather than guessing.
	"""
	if context.get("path") != "desk" or context.get("template") != "www/desk.html":
		return
	boot = context.get("boot")
	if not isinstance(boot, dict):
		return
	user = frappe.session.user
	if not user or user == "Guest":
		return
	if frappe.db.get_value("User", user, "desk_theme") not in (None, ""):
		return

	context["desk_theme"] = "Hybrid"
	# Boot may come from the session cache; change this response only.
	context["boot"] = {**boot, "desk_theme": "Hybrid"}


@frappe.whitelist()
def switch_theme(theme):
	"""Save Hybrid for the authenticated caller; delegate all native values."""
	if theme == "Hybrid":
		frappe.db.set_value("User", frappe.session.user, "desk_theme", "Hybrid")
		return

	from frappe.core.doctype.user.user import switch_theme as native_switch_theme

	return native_switch_theme(theme)
