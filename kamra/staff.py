"""Staff & access - who can sign in, with which roles, at which properties.

Replaces sending a GM to Frappe Desk's User list. The rules a hotel needs
and Desk doesn't know about:

- A Hotel Admin manages business roles only. System Manager (IT) is
  granted, removed and edited by IT alone.
- A Hotel Admin limited to some properties can only hand out access to
  those, and can't make anyone unrestricted.
- Nobody can lock themselves out: no self-deactivation, no dropping your
  own admin role.
- Only Kamra's roles are touched; anything else on the user stays.

Property access is Frappe User Permissions on Property - the same thing
`authz.restricted_properties` enforces on every endpoint.
"""

import json

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import validate_email_address

from kamra.authz import IT_ADMIN, require_perm, restricted_properties
from kamra.sso import password_login_off

ROLES = (
	("Hotel Admin", "Hotel Admin",
	 "Runs the property: every app, all settings, staff and access."),
	("Front Desk", "Front Desk",
	 "Bookings, check-in and out, guests, folios and the cashier till."),
	("Revenue Manager", "Revenue",
	 "Rates, seasons, guardrails, channels, the booking engine and banquet sales."),
	("Finance", "Finance",
	 "Billing, ledgers, night audit, exports, tax and cashier controls."),
	("Night Auditor", "Night Auditor",
	 "End of Day: arrivals, departures, cashier closure, room and tax posting, the audit pack."),
	("F&B Manager", "F&B Manager",
	 "Outlets, the menu, waiters and tables, the kitchen display, F&B reports and approving POS voids."),
	("Housekeeping Supervisor", "Housekeeping Supervisor",
	 "The room board, inspections, task deadlines and laundry pricing."),
	("Housekeeping", "Housekeeping",
	 "Their own tasks, room status and lost & found - usually on the phone app."),
	("POS Integrator", "POS integration",
	 "A service account for a third-party POS: finds in-house rooms and posts room charges, nothing else."),
	("PBX Integrator", "Phone system integration",
	 "A service account for the hotel's phone system: reports calls, wake-up results, emergency calls and "
	 "do not disturb, nothing else."),
	("System Manager", "IT administrator",
	 "Site administration: developer keys, new properties, every setting."),
	("Owner", "Unit owner",
	 "Their own units only: occupancy, bookings and revenue. Guest contact stays off unless an admin turns it on."),
)
ROLE_NAMES = tuple(r for r, _l, _d in ROLES)
_NOT_CUSTOM = (*ROLE_NAMES, "Administrator", "Guest", "All", "Desk User", "Script Manager",
               "Kamra Agent", "Kamra Service Account", "MCP Read", "MCP Manage")


def custom_roles() -> list[str]:
	"""The hotel's own roles: any Role created in Desk that Role Permission
	Manager has given a permission on a Kamra doctype."""
	kamra_dts = frappe.get_all("DocType", filters={"module": "Kamra"}, pluck="name")
	roles = set(frappe.get_all("Custom DocPerm", filters={"parent": ("in", kamra_dts)},
	                           pluck="role", distinct=True))
	enabled = set(frappe.get_all("Role", filters={"disabled": 0}, pluck="name"))
	# a role that also carries rights outside Kamra (another app's role, or
	# one IT gave Desk powers) is IT's to hand out, not a Hotel Admin's
	outside = {"parent": ("not in", kamra_dts), "role": ("in", list(roles) or [""])}
	wider = set(frappe.get_all("DocPerm", filters=outside, pluck="role", distinct=True)) | \
		set(frappe.get_all("Custom DocPerm", filters=outside, pluck="role", distinct=True))
	return sorted((roles & enabled) - wider - set(_NOT_CUSTOM))


def role_names() -> tuple:
	"""Built-in roles, then the hotel's own (see custom_roles)."""
	return ROLE_NAMES + tuple(custom_roles())
IT_ONLY = ("System Manager",)


def new_role_name(raw: str | None) -> str:
	"""A name for a hotel's own role, or a refusal. Plain letters, numbers,
	spaces, & and -, and never a Frappe or Kamra role name in any case:
	some are created only when first needed (Kamra Service Account) and
	endpoints trust them by name."""
	name = " ".join((raw or "").split())
	if not 2 <= len(name) <= 60 or not all(c.isascii() and (c.isalnum() or c in " &-") for c in name):
		frappe.throw(_("Use 2 to 60 letters, numbers and spaces for the role name."))
	# ponytail: every Role name in memory, fine for a few hundred roles
	taken = {r.lower() for r in (*_NOT_CUSTOM, *frappe.get_all("Role", pluck="name"))}
	if name.lower() in taken:
		frappe.throw(_("A role called {0} already exists.").format(name))
	return name
NEVER_LISTED = ("Administrator", "Guest")


def _caller_is_it() -> bool:
	return bool(set(IT_ADMIN) & set(frappe.get_roles()))


def _visible_to(user_props: set | None, prop: str) -> bool:
	return user_props is None or prop in user_props


def _user_properties(user: str) -> list | None:
	rows = frappe.get_all("User Permission",
	                      filters={"user": user, "allow": "Property"},
	                      pluck="for_value")
	return sorted(rows) if rows else None


def set_roles(user, roles, replacing) -> None:
	"""Give this User document `roles` in place of the ones in `replacing`;
	any other role on it stays. The caller saves."""
	keep = [r.role for r in user.roles if r.role not in replacing]
	user.set("roles", [{"role": r} for r in (*keep, *roles)])


def set_properties(email: str, properties) -> None:
	"""Limit a person to these properties; None (or none) is every property."""
	existing = frappe.get_all("User Permission",
	                          filters={"user": email, "allow": "Property"},
	                          fields=["name", "for_value"])
	target = set(properties or [])
	for row in existing:
		if row.for_value not in target:
			frappe.delete_doc("User Permission", row.name, ignore_permissions=True, force=True)
	have = {row.for_value for row in existing}
	for p in sorted(target - have):
		frappe.get_doc({"doctype": "User Permission", "user": email, "allow": "Property",
		                "for_value": p, "apply_to_all_doctypes": 1}).insert(ignore_permissions=True)


@frappe.whitelist()
@require_perm("Property", "configure")
def staff_roles() -> list:
	"""The roles a person can hold, and whether the caller may hand each out."""
	from kamra.authz import perm_roles
	from kamra.guest_contact import PERM
	it = _caller_is_it()
	contact = perm_roles(*PERM)
	return [{"role": r, "label": label, "description": desc,
	         "assignable": it or r not in IT_ONLY, "sees_contact": r in contact}
	        for r, label, desc in ROLES] + [
		{"role": r, "label": r, "assignable": True, "custom": True, "sees_contact": r in contact,
		 "description": _("Your own role. What it may do is set in Role Permission Manager.")}
		for r in custom_roles()]


@frappe.whitelist()
@require_perm("Property", "configure")
def list_staff(property: str) -> list:
	"""Everyone with a Kamra role who can reach this property."""
	it = _caller_is_it()
	me = frappe.session.user
	names = role_names()
	holders = frappe.get_all("Has Role",
	                         filters={"role": ("in", names), "parenttype": "User"},
	                         fields=["parent", "role"])
	by_user: dict[str, list] = {}
	for h in holders:
		if h.parent not in NEVER_LISTED:
			by_user.setdefault(h.parent, []).append(h.role)
	if not by_user:
		return []
	users = frappe.get_all(
		"User",
		filters={"name": ("in", list(by_user)), "user_type": "System User"},
		fields=["name", "full_name", "email", "enabled", "last_login",
		        "last_active", "user_image", "kamra_job_title"],
		order_by="enabled desc, full_name asc")
	perms: dict[str, list] = {}
	for p in frappe.get_all("User Permission",
	                        filters={"user": ("in", list(by_user)), "allow": "Property"},
	                        fields=["user", "for_value"]):
		perms.setdefault(p.user, []).append(p.for_value)
	pins = {p.name: p.must_reset for p in frappe.get_all(
		"Cashier PIN", filters={"name": ("in", list(by_user))}, fields=["name", "must_reset"])}

	out = []
	for u in users:
		props = sorted(perms[u.name]) if u.name in perms else None
		if not _visible_to(set(props) if props is not None else None, property):
			continue
		roles = [r for r in names if r in by_user[u.name]]
		is_it_user = any(r in IT_ONLY for r in roles)
		out.append({
			"user": u.name, "full_name": u.full_name or "", "email": u.email or u.name,
			"job_title": u.kamra_job_title or "",
			"enabled": u.enabled, "roles": roles, "properties": props,
			"last_login": str(u.last_login) if u.last_login else None,
			"last_active": str(u.last_active) if u.last_active else None,
			"user_image": u.user_image,
			"pin": ("reset" if pins[u.name] else "set") if u.name in pins else "none",
			"is_self": u.name == me,
			"editable": u.name != me and (it or not is_it_user),
		})
	return out


def _parse_list(val) -> list | None:
	if val in (None, "", "all"):
		return None
	if isinstance(val, str):
		val = json.loads(val)
	return [v for v in val if v]


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
@rate_limit(limit=120, seconds=3600)
def save_staff(property: str, email: str, full_name: str, roles, properties=None,
               enabled=1, send_welcome=0, job_title=None) -> dict:
	"""Add a person, or change an existing person's roles, property access,
	job title and whether they can sign in. Your own record: name only."""
	it = _caller_is_it()
	me = frappe.session.user
	email = (email or "").strip().lower()
	full_name = (full_name or "").strip()
	if not validate_email_address(email):
		frappe.throw(_("Enter a valid email address."))
	if not full_name:
		frappe.throw(_("Enter their name."))
	if email in [n.lower() for n in NEVER_LISTED]:
		frappe.throw(_("That account can't be managed here."), frappe.PermissionError)

	want_roles = _parse_list(roles) or []
	kamra_roles = role_names()
	unknown = [r for r in want_roles if r not in kamra_roles]
	if unknown:
		frappe.throw(_("Unknown role: {0}").format(", ".join(unknown)))
	if not want_roles:
		frappe.throw(_("Pick at least one role."))
	want_props = _parse_list(properties)
	on = str(enabled).lower() in ("1", "true")

	# --- what the caller may grant ------------------------------------------
	mine = restricted_properties()
	if mine is not None:
		# None and an empty list both mean unrestricted: name at least one
		if not want_props:
			frappe.throw(_("You can only give access to your own properties."),
			             frappe.PermissionError)
		outside = [p for p in want_props if p not in mine]
		if outside:
			frappe.throw(_("You don't have access to {0}.").format(", ".join(outside)),
			             frappe.PermissionError)
	for p in want_props or []:
		if not frappe.db.exists("Property", p):
			frappe.throw(_("Unknown property: {0}").format(p))

	exists = frappe.db.exists("User", email)
	before = {"roles": [], "properties": None, "enabled": None}
	if exists:
		user = frappe.get_doc("User", email)
		if user.user_type != "System User":
			frappe.throw(_("{0} is a guest account, not staff.").format(email))
		held = [r.role for r in user.roles]
		if not it and any(r in IT_ONLY for r in held):
			frappe.throw(_("Only IT can change an IT administrator."), frappe.PermissionError)
		cur_props = _user_properties(email)
		if mine is not None and (cur_props is None or any(p not in mine for p in cur_props)):
			frappe.throw(_("This person has access beyond your properties - ask IT."),
			             frappe.PermissionError)
		before = {"roles": [r for r in kamra_roles if r in held],
		          "properties": cur_props, "enabled": user.enabled}
		if email == me.lower() and (
				set(want_roles) != set(before["roles"])
				or (sorted(want_props) if want_props is not None else None) != cur_props
				or on != bool(user.enabled)):
			frappe.throw(_("You can't change your own access - ask another admin."),
			             frappe.PermissionError)
		if email == me.lower() and job_title is not None \
				and str(job_title).strip()[:140] != (user.kamra_job_title or ""):
			frappe.throw(_("You can't change your own job title - ask another admin."),
			             frappe.PermissionError)
	else:
		held = []
		user = frappe.get_doc({
			"doctype": "User", "email": email, "first_name": full_name,
			"user_type": "System User", "send_welcome_email": 0, "enabled": 1,
		})

	if not it:
		gained = set(want_roles) - set(held)
		lost = (set(held) & set(kamra_roles)) - set(want_roles)
		if (gained | lost) & set(IT_ONLY):
			frappe.throw(_("Only IT can grant or remove the IT administrator role."),
			             frappe.PermissionError)
		# a role given Property: Configure without being a Hotel Admin
		# manages staff, but can't hand out (or take away) more than it holds
		mine_roles = set(frappe.get_roles())
		if "Hotel Admin" not in mine_roles and (gained | lost) - mine_roles:
			frappe.throw(_("Only a Hotel Admin can grant or remove {0}.").format(
				", ".join(sorted((gained | lost) - mine_roles))), frappe.PermissionError)
		# job titles print on vouchers: a Hotel Admin's call (owner decision)
		if "Hotel Admin" not in mine_roles and job_title is not None \
				and str(job_title).strip()[:140] != (user.get("kamra_job_title") or ""):
			frappe.throw(_("Only a Hotel Admin can set a job title."), frappe.PermissionError)

	# --- write ----------------------------------------------------------------
	names = full_name.split(" ", 1)
	user.first_name = names[0]
	user.last_name = names[1] if len(names) > 1 else ""
	user.enabled = 1 if on else 0
	if job_title is not None:
		user.kamra_job_title = str(job_title).strip()[:140]
	set_roles(user, want_roles, replacing=kamra_roles)
	user.flags.ignore_permissions = True
	if exists:
		user.save()
	else:
		user.insert()

	set_properties(email, want_props)

	# the welcome mail is a set-your-password link: none where passwords are off
	if not exists and str(send_welcome).lower() in ("1", "true") and not password_login_off():
		user.send_welcome_mail_to_user()

	after = {"roles": want_roles, "properties": want_props, "enabled": user.enabled}
	from kamra.savings import log_action
	log_action("staff_added" if not exists else "staff_changed", "User", email,
	           property=property,
	           rationale=f"{'Added' if not exists else 'Changed access for'} {full_name} <{email}>",
	           before_snapshot=before if exists else None, after_snapshot=after)
	return {"ok": True, "user": email, "created": not exists}


@frappe.whitelist()
@require_perm("Property", "configure")
def role_matrix() -> dict:
	"""Per role, the settings pages it may change (admins: all of them)."""
	from kamra.authz import ADMIN
	from kamra.settings import MODULES
	out = {}
	for r in ROLE_NAMES:
		out[r] = [m.id for m in MODULES if r in ADMIN or r in m.editors]
	return out


# what a copied row must not carry over from the source role's row
_ROW_META = {"name", "owner", "creation", "modified", "modified_by", "parent", "parenttype",
             "parentfield", "idx", "docstatus", "doctype", "role"}


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
@rate_limit(limit=30, seconds=3600)
def clone_role(property: str, source: str, role_name: str, view_contact=1) -> dict:
	"""A new role that may do on Kamra's doctypes what `source` may, with or
	without seeing guest phone and email (Guest: View Contact). Written as
	Role Permission Manager rules, so IT changes it there like any role."""
	from frappe.permissions import get_all_perms, setup_custom_perms
	from frappe.utils import cint

	from kamra.guest_contact import PERM
	if source not in role_names() or (source in IT_ONLY and not _caller_is_it()):
		frappe.throw(_("{0} can't be copied.").format(source), frappe.PermissionError)
	name = new_role_name(role_name)
	see = cint(view_contact)
	kamra_dts = set(frappe.get_all("DocType", filters={"module": "Kamra"}, pluck="name"))
	rows = [p for p in get_all_perms(source) if p.parent in kamra_dts]
	# two-step follows the source too: a copy must not be a way around it
	desk, two_step = frappe.db.get_value("Role", source, ["desk_access", "two_factor_auth"])
	frappe.get_doc({"doctype": "Role", "role_name": name, "desk_access": desk,
	                "two_factor_auth": two_step}).insert(ignore_permissions=True)
	if see and not any(p.parent == PERM[0] and not cint(p.permlevel) for p in rows):
		rows.append(frappe._dict(parent=PERM[0], permlevel=0, select=1))
	for p in rows:
		# the doctype's own rules become custom ones first, as Role
		# Permission Manager does on its first edit
		setup_custom_perms(p.parent)
		row = {k: v for k, v in p.items() if k not in _ROW_META}
		if p.parent == PERM[0] and not cint(p.permlevel):
			row[PERM[1]] = see
		frappe.get_doc({"doctype": "Custom DocPerm", "parent": p.parent, "parenttype": "DocType",
		                "parentfield": "permissions", "role": name, **row}
		               ).insert(ignore_permissions=True)
	frappe.clear_cache()
	from kamra.savings import log_action
	log_action("role_cloned", "Role", name, property=property,
	           rationale=f"{name} copied from {source}"
	                     + ("" if see else ", guest phone and email hidden"))
	return {"ok": True, "role": name, "rules": len(rows)}
