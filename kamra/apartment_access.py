"""Apartment business authorization is explicit and property scoped.

These rules do not grant roles, bypass audits, or depend on the optional legacy
strict-property switch. Staff need a Property User Permission for this module.
"""

import frappe


OPERATIONS_APPROVERS = frozenset({"Hotel Admin", "Finance", "Front Desk"})
FINANCE_APPROVERS = frozenset({"Hotel Admin", "Finance"})


def business_roles(user=None):
	"""Administrator's synthesized all-role set is not a business assignment."""
	user = user or frappe.session.user
	if user == "Administrator":
		return set(frappe.get_all("Has Role", filters={"parent": user, "parenttype": "User"},
			pluck="role", limit_page_length=0))
	return set(frappe.get_roles(user))


def permitted_properties(user=None):
	from frappe.core.doctype.user_permission.user_permission import get_user_permissions

	user = user or frappe.session.user
	if not user or user == "Guest":
		return set()
	return {row.get("doc") for row in get_user_permissions(user).get("Property", [])
			if row.get("doc")}


def assert_property_access(property):
	if not property or property not in permitted_properties():
		frappe.throw("Apartment access requires permission for this property.", frappe.PermissionError)


def property_query_conditions(user=None, doctype=None):
	allowed = permitted_properties(user)
	if not doctype or not allowed:
		return "1=0"
	props = ", ".join(frappe.db.escape(value) for value in sorted(allowed))
	return f"`tab{doctype}`.`property` IN ({props})"


def property_has_permission(doc, ptype=None, user=None, debug=False):
	return doc.get("property") in permitted_properties(user)


def can_approve(kind, property, user=None):
	user = user or frappe.session.user
	roles = business_roles(user)
	allowed_roles = OPERATIONS_APPROVERS if kind == "operations" else FINANCE_APPROVERS if kind == "finance" else frozenset()
	return bool(roles & allowed_roles) and property in permitted_properties(user)


def assert_approval(kind, property):
	assert_property_access(property)
	if not can_approve(kind, property):
		frappe.throw(f"You cannot approve {kind} for this property.", frappe.PermissionError)
