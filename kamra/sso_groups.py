"""A sign-in provider's groups decide a person's Kamra roles and properties.

Set on the provider's Social Login Key: a tick, the name of the claim that
carries the groups, and a table of group -> role at a property. With the tick
on, every sign-in through that key replaces what the person may do by what
their groups give; groups that give nothing are refused and change nothing.

Roles come from the table alone. A name the provider sends is only looked up
in it, never used as a role.
"""

from urllib.parse import urlsplit

import frappe
from frappe import _

from kamra.sso import Refused, _address
from kamra.staff import _user_properties, role_names, set_properties, set_roles

OWNER_ROLE = "Owner"
INTEGRATION_ROLES = {"POS Integrator", "PBX Integrator", "Kamra Service Account"}
NEVER_GIVEN = {"System Manager", OWNER_ROLE} | INTEGRATION_ROLES
# an account holding one of these signs in as if the tick were off, so a wrong
# table can't lock IT out or change what an integration may do
LEFT_ALONE = {"Administrator", "System Manager"} | INTEGRATION_ROLES
GOOGLE_HOST = "accounts.google.com"


def mappable_roles() -> set[str]:
	"""The roles a group may give: Staff & access's own list, the hotel's custom
	roles included, without IT, unit owners and integrations."""
	return set(role_names()) - NEVER_GIVEN


# --- saving the key ----------------------------------------------------------------

def check_key(doc, method=None) -> None:
	"""A key whose groups decide says everything it means: in Kamra no property
	is every property, so a blank must never pass for one."""
	for row in doc.get("kamra_group_access") or []:
		row.group = (row.group or "").strip()
	doc.kamra_groups_claim = (doc.get("kamra_groups_claim") or "").strip()
	if not doc.get("kamra_map_groups"):
		return
	if urlsplit(_address(doc, "authorize_url")).hostname == GOOGLE_HOST:
		frappe.throw(_("Google does not send a person's groups when they sign in, so they can't decide roles here."))
	if not doc.kamra_groups_claim:
		frappe.throw(_("Fill in what the groups are sent as."))
	if not doc.get("kamra_group_access"):
		frappe.throw(_("Add at least one group, or nobody could sign in."))
	allowed = mappable_roles()
	for row in doc.kamra_group_access:
		if not row.group:
			frappe.throw(_("Row {0}: fill in the group.").format(row.idx))
		if row.role not in allowed:
			frappe.throw(_("Row {0}: a group can't give the role {1}. Choose one of: {2}.").format(
				row.idx, row.role, ", ".join(sorted(allowed))))
		if bool(row.property) == bool(row.all_properties):
			frappe.throw(_("Row {0}: choose a property, or tick All properties.").format(row.idx))


# --- signing in --------------------------------------------------------------------

def decides(provider: str) -> bool:
	return bool(frappe.db.get_value("Social Login Key", provider, "kamra_map_groups"))


def _sent_groups(claims: dict, claim: str) -> set[str]:
	# Microsoft names the claim here instead of sending it when the list is too long
	if claim not in claims and (claims.get("hasgroups") or claim in (claims.get("_claim_names") or {})):
		raise Refused(_("You are in too many groups for your sign-in provider to send them. "
		                "Ask your administrator to use app roles instead."))
	sent = claims.get(claim)
	if isinstance(sent, str):
		sent = [sent]
	if not isinstance(sent, list):
		raise Refused(_("Your sign-in provider did not send any groups for you, "
		                "so Kamra cannot tell what you may do. Ask your administrator."))
	return {group for group in sent if isinstance(group, str)}


def access_for(provider: str, user: str, claims: dict) -> tuple[set[str], set[str] | None] | None:
	"""(roles, properties) this person's groups give, properties None for all of
	them. None when groups don't decide for this person. Refused when they give
	nothing."""
	key = frappe.get_doc("Social Login Key", provider)
	if not key.get("kamra_map_groups"):
		return None
	held = set(frappe.get_roles(user))
	if held & LEFT_ALONE or held & set(role_names()) == {OWNER_ROLE}:
		return None
	# as on Staff & access: a guest's website account is not staff, and a group
	# doesn't make it so
	if not held & set(role_names()) and frappe.db.get_value("User", user, "user_type") != "System User":
		raise Refused(_("No Kamra account matches this email address. Ask your administrator to add you."))
	groups = _sent_groups(claims, key.kamra_groups_claim)
	# asked again: a hotel's own role can gain rights outside Kamra after the save
	allowed = mappable_roles()
	rows = [row for row in key.kamra_group_access
	        if row.group in groups and row.role in allowed and (row.property or row.all_properties)]
	if not rows:
		raise Refused(_("None of your groups give access to Kamra. Ask your administrator."))
	everywhere = any(row.all_properties for row in rows)
	return {row.role for row in rows}, None if everywhere else {row.property for row in rows}


def apply(user: str, provider: str, claims: dict) -> None:
	"""on_social_login: write what the groups give, before the session opens.
	Works it out itself, so it holds on any way into Frappe's sign-in."""
	access = access_for(provider, user, claims)
	if access is None:
		return
	roles, properties = access
	doc = frappe.get_doc("User", user)
	staff_roles = set(role_names()) - {OWNER_ROLE}  # owner logins are kept by kamra.owners
	held = {r.role for r in doc.roles} & staff_roles
	limits = _user_properties(user)  # None for every property
	if held == roles and limits == (sorted(properties) if properties else None) and not doc.role_profiles:
		return
	before = {"roles": sorted(held), "properties": limits,
	          "role_profiles": [r.role_profile for r in doc.role_profiles]}
	# Frappe rebuilds the roles from a profile on every save: the groups take its place
	doc.set("role_profiles", [])
	set_roles(doc, roles, replacing=staff_roles)
	doc.flags.ignore_permissions = True
	doc.save()
	set_properties(user, properties)

	from kamra.savings import log_action
	label = frappe.db.get_value("Social Login Key", provider, "provider_name") or provider
	log_action("staff_changed", "User", user, property=min(properties) if properties else None,
	           rationale=f"Changed access for {doc.full_name} ({user}): groups from {label}",
	           before_snapshot=before,
	           after_snapshot={"roles": sorted(roles),
	                           "properties": sorted(properties) if properties else None})
