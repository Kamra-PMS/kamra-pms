"""Roles in Kamra's own Settings: what each role may do, without opening Desk.

Nothing new is stored. A role is a Frappe Role and a tick is a Permission
Type on a Kamra record (see authz.require_perm), kept in Custom DocPerm,
exactly what Role Permission Manager writes. This is that screen with a
hotel's words on it, for the 140 or so things Kamra checks.

Who: a Hotel Admin can look. Only IT changes what a role may do
(kamra/tests/test_rbac.py holds that line), and nobody edits System
Manager or Administrator, which can always do everything.
"""

import frappe
from frappe.utils import cint

from kamra.authz import IT_ADMIN, require_it_admin, require_perm
from kamra.staff import IT_ONLY, ROLES, custom_roles, role_names

AGENT_ROLE = "Kamra Agent"
LOCKED = (*IT_ONLY, "Administrator")
_ANCHOR = "Property"      # a new role gets one empty rule here so Staff & access lists it


def _editable_roles() -> tuple:
	return tuple(r for r in role_names() if r not in LOCKED) + (AGENT_ROLE,)


def _catalogue() -> list:
	"""Every (record, permission) Kamra checks, on Kamra's own records."""
	ours = set(frappe.get_all("DocType", filters={"module": "Kamra"}, pluck="name"))
	rows = frappe.get_all("Permission Type", fields=["doc_type", "perm_type"],
	                      order_by="doc_type asc, perm_type asc")
	return [r for r in rows if r.doc_type in ours]


def _label(ptype: str) -> str:
	return ptype.replace("_", " ").capitalize()


def _granted(doctype: str, standard: bool = False) -> dict:
	"""role -> the permission types it holds on `doctype` at level 0."""
	source = "DocPerm" if standard or not frappe.db.exists("Custom DocPerm", {"parent": doctype}) \
		else "Custom DocPerm"
	out: dict[str, set] = {}
	for row in frappe.get_all(source, filters={"parent": doctype, "permlevel": 0}, fields=["*"]):
		out.setdefault(row.role, set()).update(k for k, v in row.items() if v == 1)
	return out


def _check_role(role: str):
	if role not in _editable_roles():
		frappe.throw("That role cannot be changed here.")


def _log(action: str, role: str, rationale: str, before=None, after=None):
	from kamra.savings import log_action
	log_action(action, "Role", role, None, rationale=f"{rationale}, by {frappe.session.user}",
	           before_snapshot=before, after_snapshot=after)


@frappe.whitelist()
@require_perm("Property", "configure")
def role_overview() -> dict:
	labels = {r: (label, desc) for r, label, desc in ROLES}
	custom = set(custom_roles())
	holders: dict[str, int] = {}
	for h in frappe.get_all("Has Role", filters={"parenttype": "User", "role": ("in", _editable_roles() + LOCKED)},
	                        fields=["role", "parent"]):
		if h.parent not in ("Administrator", "Guest"):
			holders[h.role] = holders.get(h.role, 0) + 1
	rows = []
	for r in (*role_names(), AGENT_ROLE):
		if r == "Administrator":
			continue
		label, desc = labels.get(r, (r, ""))
		if r == AGENT_ROLE:
			label, desc = "Kamra Agent (AI)", ("What the AI agent may do when it works on its own. "
			                                   "It never approves or overrides money, whatever is ticked.")
		rows.append({"role": r, "label": label, "description": desc, "custom": r in custom,
		             "people": holders.get(r, 0), "locked": r in LOCKED})
	return {"roles": rows, "can_edit": bool(set(IT_ADMIN) & set(frappe.get_roles()))}


@frappe.whitelist()
@require_perm("Property", "configure")
def role_permissions(role: str) -> list:
	"""The ticks for one role, grouped by record."""
	if role not in _editable_roles() + LOCKED:
		frappe.throw("Unknown role.")
	groups: dict[str, list] = {}
	now, std = {}, {}
	for pt in _catalogue():
		dt = pt.doc_type
		if dt not in now:
			now[dt], std[dt] = _granted(dt), _granted(dt, standard=True)
		groups.setdefault(dt, []).append({
			"ptype": pt.perm_type, "label": _label(pt.perm_type),
			"on": role in LOCKED or pt.perm_type in now[dt].get(role, ()),
			"default": pt.perm_type in std[dt].get(role, ())})
	return [{"doctype": dt, "items": items} for dt, items in groups.items()]


def _set(doctype: str, role: str, ptype: str, allow: bool):
	from frappe.permissions import setup_custom_perms

	setup_custom_perms(doctype)        # first change to a record copies Kamra's defaults, as Desk does
	row = frappe.db.get_value("Custom DocPerm", {"parent": doctype, "role": role, "permlevel": 0, "if_owner": 0})
	if row:
		frappe.db.set_value("Custom DocPerm", row, ptype, 1 if allow else 0)
	elif allow:
		frappe.get_doc({"doctype": "Custom DocPerm", "parent": doctype, "parenttype": "DocType",
		                "parentfield": "permissions", "role": role, "permlevel": 0,
		                # Frappe wants one basic right per rule: select only lets the role pick the record in a list
		                "select": 1, ptype: 1}).insert(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
@require_it_admin
def set_role_permission(role: str, doctype: str, ptype: str, allow) -> dict:
	_check_role(role)
	if not any(p.doc_type == doctype and p.perm_type == ptype for p in _catalogue()):
		frappe.throw("Unknown permission.")
	allow = bool(cint(allow))
	_set(doctype, role, ptype, allow)
	frappe.clear_cache(doctype=doctype)
	_log("set_role_permission", role, f"{doctype}: {_label(ptype)} {'given to' if allow else 'taken from'} {role}")
	return {"ok": True, "on": allow}


@frappe.whitelist(methods=["POST"])
@require_it_admin
def create_role(role_name: str, copy_from: str | None = None) -> dict:
	"""A hotel's own role, empty or starting as a copy of another. Either
	way two-step sign-in covers it as it covers the role it came from (an
	empty one: as soon as two-step is on), so moving someone onto it never
	drops their code."""
	from kamra.security import _is_on
	from kamra.staff import clone_role, new_role_name

	name = new_role_name(role_name)
	if copy_from:
		# a copy takes the source's whole rules, read and write included, the
		# same way Staff & access copies a role
		_check_role(copy_from)
		out = clone_role(None, copy_from, name)
		_log("create_role", name, f"Role {name} created as a copy of {copy_from}")
		return {"ok": True, "role": name, "copied": out["rules"]}
	frappe.get_doc({"doctype": "Role", "role_name": name, "desk_access": 1,
	                "two_factor_auth": 1 if _is_on() else 0}).insert(ignore_permissions=True)
	from frappe.permissions import setup_custom_perms
	setup_custom_perms(_ANCHOR)
	if not frappe.db.exists("Custom DocPerm", {"parent": _ANCHOR, "role": name, "permlevel": 0}):
		frappe.get_doc({"doctype": "Custom DocPerm", "parent": _ANCHOR, "parenttype": "DocType",
		                "parentfield": "permissions", "role": name, "permlevel": 0, "select": 1,
		                }).insert(ignore_permissions=True)
	frappe.clear_cache()
	_log("create_role", name, f"Role {name} created")
	return {"ok": True, "role": name, "copied": 0}


@frappe.whitelist(methods=["POST"])
@require_it_admin
def reset_role(role: str) -> dict:
	"""Put one role back to what Kamra ships. Other roles are not touched."""
	_check_role(role)
	changed = 0
	for pt in _catalogue():
		want = pt.perm_type in _granted(pt.doc_type, standard=True).get(role, ())
		if (pt.perm_type in _granted(pt.doc_type).get(role, ())) != want:
			_set(pt.doc_type, role, pt.perm_type, want)
			changed += 1
	frappe.clear_cache()
	_log("reset_role", role, f"{role} put back to Kamra's defaults ({changed} changes)")
	return {"ok": True, "changed": changed}


@frappe.whitelist(methods=["POST"])
@require_it_admin
def delete_role(role: str) -> dict:
	"""Only a hotel's own role, and only when nobody holds it."""
	if role not in custom_roles():
		frappe.throw("Only a role you created can be deleted.")
	if frappe.db.exists("Has Role", {"role": role, "parenttype": "User"}):
		frappe.throw("People still have this role. Remove it from them on Staff & access first.")
	for row in frappe.get_all("Custom DocPerm", filters={"role": role}, pluck="name"):
		frappe.delete_doc("Custom DocPerm", row, ignore_permissions=True, force=True)
	frappe.delete_doc("Role", role, ignore_permissions=True, force=True)
	frappe.clear_cache()
	_log("delete_role", role, f"Role {role} deleted")
	return {"ok": True}
