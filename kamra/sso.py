"""Staff single sign-on on Kamra's own screens, and password sign-in turned off.

Frappe does the OAuth 2 / OpenID Connect exchange (Social Login Key). Kamra
offers those providers on its sign-in screens, and makes System Settings >
Disable Username/Password Login cover the password-link path too: Frappe
checks it on the sign-in form only, so a reset link still signed a person in.
"""

from urllib.parse import urlsplit

import frappe
from frappe import _
from frappe.core.doctype.user import user as frappe_user
from frappe.rate_limiter import rate_limit
from frappe.utils import cint
from frappe.utils.oauth import get_oauth2_authorize_url
from frappe.utils.password import get_decrypted_password


def password_login_off() -> bool:
	return bool(cint(frappe.get_system_settings("disable_user_pass_login")))


# A button's picture when the key itself has none, matched on where the browser
# is sent so that it survives a renamed provider.
HOST_ICONS = {
	"login.microsoftonline.com": "/assets/kamra/microsoft.svg",
	"accounts.google.com": "/assets/frappe/icons/social/google.svg",
}


def _icon(row) -> str:
	"""The provider's picture, or "" for the screen's own key icon."""
	if (row.icon or "").startswith(("/", "http://", "https://")):
		return row.icon  # set by Frappe for its ready-made choices, or by the hotel
	host = urlsplit(row.authorize_url or "").hostname or urlsplit(row.base_url or "").hostname
	return HOST_ICONS.get(host, "")


def _providers() -> list[dict]:
	"""Providers ready to use: the same test Frappe's own /login page applies."""
	out = []
	for row in frappe.get_all("Social Login Key", filters={"enable_social_login": 1},
	                          fields=["name", "provider_name", "client_id", "base_url",
	                                  "authorize_url", "icon"],
	                          order_by="name"):
		secret = get_decrypted_password("Social Login Key", row.name, "client_secret",
		                                raise_exception=False)
		if row.client_id and row.base_url and secret:
			out.append({"name": row.name, "label": row.provider_name or row.name, "icon": _icon(row)})
	return out


def _other_ways() -> bool:
	"""Sign-in ways with no button here, which Frappe's /login page still offers
	with passwords off."""
	return bool(cint(frappe.get_system_settings("login_with_email_link"))
	            or cint(frappe.db.get_single_value("LDAP Settings", "enabled")))


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=1200, seconds=60 * 60)  # a whole hotel can share one address
def options() -> dict:
	"""What the sign-in screens may offer. Names only, never keys."""
	return {"password_login": not password_login_off(), "providers": _providers(),
	        "other_ways": _other_ways()}


def _return_path(redirect_to: str | None) -> str:
	"""Where to land afterwards: one of Kamra's own screens, never elsewhere."""
	path = redirect_to or ""
	ours = path == "/kamra" or path.startswith(("/kamra/", "/kamra?"))
	return path if ours and not any(c in path for c in "\\\r\n") else "/kamra"


@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=300, seconds=60 * 60)
def start(provider: str, redirect_to: str | None = None):
	"""Send the browser to the provider. The attempt is made at the click, not
	when the screen loads: Frappe lets it live for ten minutes."""
	if provider not in {p["name"] for p in _providers()}:
		frappe.throw(_("That sign-in option is not available."), frappe.DoesNotExistError)
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = get_oauth2_authorize_url(provider,
	                                                             _return_path(redirect_to))


# --- password sign-in turned off ------------------------------------------
# Both stand in for Frappe's methods (hooks.override_whitelisted_methods).

def _refuse_when_password_login_is_off():
	if password_login_off():
		frappe.throw(_("Password sign-in is turned off on this site."), frappe.PermissionError)


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=300, seconds=60 * 60)
def update_password(new_password: str, logout_all_sessions: int = 0, key: str | None = None,
                    old_password: str | None = None):
	_refuse_when_password_login_is_off()
	return frappe_user.update_password(new_password=new_password,
	                                   logout_all_sessions=logout_all_sessions,
	                                   key=key, old_password=old_password)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def reset_password(user: str):
	_refuse_when_password_login_is_off()
	return frappe_user.reset_password(user=user)
