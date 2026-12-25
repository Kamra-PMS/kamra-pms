"""Two-step sign-in: a password, then a code from an authenticator app, or
a fresh code by email at every sign-in (the hotel picks).

Frappe does the hard part (frappe/twofactor.py): a secret per user, the
codes, the lockout after wrong ones, and the first QR code, which goes to
the person's email. This file is the three things a hotel needs on top:

- see whether it is on, and for which roles
- switch it on or off (IT only), refused while the site cannot send email,
  because the first QR code arrives by email and staff would be locked out
- let a Hotel Admin reset one person who lost their phone

Known limits, left for later:
- Frappe asks for the code at every sign-in: no "trust this device".
- No printed recovery codes: a lost phone needs an admin reset.
- API keys, service accounts and MCP tokens never use the password form,
  so they are not affected.
- Administrator never needs a code: it is the way back in. Newer Frappe
  (v16.50) asks it for one when any role it holds is switched on, so
  _keep_admin_exempt takes those roles off its role list. Its powers do not
  change: Frappe gives Administrator every role whatever the list says.
"""

import json

import frappe
from frappe.utils import cint

from kamra.authz import IT_ADMIN, require_it_admin, require_perm
from kamra.staff import IT_ONLY, ROLES, role_names

# POS Integrator is a service account; Owner portal users sign in rarely and
# have no desk to keep a phone at: a hotel can still switch either on.
DEFAULT_OFF = ("POS Integrator", "Owner", "Housekeeping")
# Email: nothing to install, a new 6-digit code each sign-in. Weaker than an
# app (a stolen mailbox opens both), but it stops a guessed or reused password.
METHODS = ("OTP App", "Email")


def _method() -> str:
	m = frappe.db.get_single_value("System Settings", "two_factor_method")
	return m if m in METHODS else "OTP App"


def code_by_email() -> bool:
	"""Whether the code step sends a code by email (for the sign-in screen)."""
	return _is_on() and _method() == "Email"


def _is_on() -> bool:
	return bool(cint(frappe.db.get_single_value("System Settings", "enable_two_factor_auth")))


def _roles_on() -> list[str]:
	names = role_names()
	on = set(frappe.get_all("Role", filters={"name": ("in", names), "two_factor_auth": 1}, pluck="name"))
	return [r for r in names if r in on]


def _keep_admin_exempt():
	"""Frappe decides two-step from the roles on the User record, and
	frappe.get_roles("Administrator") returns every role regardless, so
	removing the switched-on roles from Administrator's record changes only
	the code prompt."""
	on = frappe.get_all("Role", filters={"two_factor_auth": 1}, pluck="name")
	if on:
		frappe.db.delete("Has Role", {"parent": "Administrator", "parenttype": "User", "role": ("in", on)})
		frappe.clear_cache(user="Administrator")


def _can_send() -> bool:
	from kamra.scripts.provision import mail_ready
	return bool(mail_ready()["can_send"])


@frappe.whitelist()
@require_perm("Property", "configure")
def two_step_status() -> dict:
	labels = {r: label for r, label, _d in ROLES}
	on = _is_on()
	roles_on = set(_roles_on()) if on else set()
	return {
		"enabled": on,
		"method": _method(),
		"roles": [{"role": r, "label": labels.get(r, r), "on": r in roles_on,
		           "suggested": r not in DEFAULT_OFF} for r in role_names()],
		"can_send_email": _can_send(),
		"can_change": bool(set(IT_ADMIN) & set(frappe.get_roles())),
	}


@frappe.whitelist(methods=["POST"])
@require_it_admin
def set_two_step(enabled, roles=None, method: str = "OTP App") -> dict:
	"""Switch two-step sign-in on for these roles (and off for every other
	Kamra role), or off altogether. method: "OTP App" or "Email"."""
	enabled = bool(cint(enabled))
	if isinstance(roles, str):
		roles = json.loads(roles or "[]")
	names = role_names()
	roles = [r for r in (roles or []) if r in names]
	if method not in METHODS:
		frappe.throw("Choose an authenticator app or email.")
	if enabled and not roles:
		frappe.throw("Choose at least one role.")
	if enabled and not _can_send():
		frappe.throw("Set up outgoing email first. The set-up link or the sign-in code arrives by email, "
		             "so without it nobody could sign in.")
	before = {"enabled": _is_on(), "roles": _roles_on(), "method": _method()}

	settings = frappe.get_doc("System Settings")
	settings.enable_two_factor_auth = 1 if enabled else 0
	if enabled:
		settings.two_factor_method = method
		settings.otp_issuer_name = (frappe.db.get_value("Property", {}, "property_name", order_by="creation asc")
		                            or "Kamra")[:60]
	settings.flags.ignore_mandatory = True
	settings.save(ignore_permissions=True)
	# Frappe switches it on for the "All" role, which is everyone who can sign
	# in: owners, housekeeping, anyone left out on purpose. Roles decide here.
	for r in (*names, "All"):
		want = 1 if (enabled and r in roles) else 0
		if cint(frappe.db.get_value("Role", r, "two_factor_auth")) != want:
			frappe.db.set_value("Role", r, "two_factor_auth", want)
	_keep_admin_exempt()
	frappe.clear_cache()

	from kamra.savings import log_action
	log_action("set_two_step", "System Settings", "System Settings", None,
	           rationale=f"Two-step sign-in {'on' if enabled else 'off'} by {frappe.session.user}",
	           before_snapshot=before, after_snapshot={"enabled": enabled, "roles": roles, "method": method})
	return two_step_status()


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def reset_two_step(user: str) -> dict:
	"""A lost or new phone: forget the person's authenticator, so their next
	sign-in emails a fresh set-up link. Frappe's own reset is for System
	Managers only; a Hotel Admin needs it at 2am."""
	from frappe.twofactor import clear_default

	if not user or user == "Administrator" or not frappe.db.exists("User", user):
		frappe.throw("Choose a staff member.")
	if not _is_on():
		frappe.throw("Two-step sign-in is off.")
	caller_is_it = bool(set(IT_ADMIN) & set(frappe.get_roles()))
	if user != frappe.session.user and not caller_is_it and set(IT_ONLY) & set(frappe.get_roles(user)):
		frappe.throw("Only IT can reset an IT administrator.", frappe.PermissionError)
	# a Hotel Admin limited to some properties resets only people inside them (as save_staff)
	from kamra.authz import restricted_properties
	from kamra.staff import _user_properties
	mine = restricted_properties()
	if mine is not None and user != frappe.session.user:
		theirs = _user_properties(user)
		if theirs is None or any(p not in mine for p in theirs):
			frappe.throw("This person has access beyond your properties - ask IT.", frappe.PermissionError)
	clear_default(user + "_otplogin")
	clear_default(user + "_otpsecret")
	from frappe.sessions import clear_sessions
	clear_sessions(user=user, keep_current=(user == frappe.session.user), force=True)

	from kamra.savings import log_action
	log_action("reset_two_step", "User", user, None,
	           rationale=f"Two-step sign-in reset for {user} by {frappe.session.user}")
	try:
		frappe.sendmail(
			recipients=frappe.db.get_value("User", user, "email"),
			subject="Your two-step sign-in was reset",
			message="<p>Your authenticator app was removed from your Kamra account by "
			        f"{frappe.utils.escape_html(frappe.session.user)}. The next time you sign in, "
			        "we email you a link to set it up again.</p>"
			        "<p>If you did not ask for this, tell your manager now.</p>")
	except Exception:
		frappe.log_error(title="Two-step reset: notice email failed")
	return {"ok": True, "user": user}


DEFAULT_DONE = "kamra_two_step_default_done"


def enable_default() -> dict:
	"""Kamra Cloud, at set-up and at every update: two-step on, codes by email
	(owner, 25 Dec 2026: hotel staff do not install apps), for every role but
	DEFAULT_OFF. Once per site: a hotel that later switches it off or picks the
	app keeps its choice. Skipped, and tried again next time, while the site
	cannot send email.
	`bench --site <site> execute kamra.security.enable_default`"""
	if frappe.db.get_default(DEFAULT_DONE):
		return {"enabled": _is_on(), "skipped": "already applied once"}
	if _is_on():                                     # the hotel switched it on itself
		frappe.db.set_default(DEFAULT_DONE, "1")
		return two_step_status()
	if not _can_send():
		return {"enabled": False, "skipped": "outgoing email not set up"}
	out = set_two_step(1, [r for r in role_names() if r not in DEFAULT_OFF], method="Email")
	frappe.db.set_default(DEFAULT_DONE, "1")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- called by bench execute at Cloud set-up and update, which does not commit
	return out

