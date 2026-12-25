"""Staff single sign-on on Kamra's own screens, and password sign-in turned off.

Frappe does the OAuth 2 / OpenID Connect exchange (Social Login Key). Kamra
offers those providers on its sign-in screens, and makes System Settings >
Disable Username/Password Login cover the password-link path too: Frappe
checks it on the sign-in form only, so a reset link still signed a person in.

Frappe signs in whichever user's email the provider names, and trusts every
callback it is sent. Kamra stands in for each callback (see "the way back")
so that only these get in: a sign-in started in the same browser, for an
email the provider confirms (or a Microsoft tenant named in the key), that
already belongs to a user. Nobody gets an account by signing in.
"""

import hmac
import re
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe import _
from frappe.core.doctype.user import user as frappe_user
from frappe.integrations.oauth2_logins import decoder_compat
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, oauth
from frappe.utils.password import get_decrypted_password


COOKIE = "kamra_sso"  # what the browser holds between the button and the way back
ATTEMPT_SECONDS = 10 * 60  # as long as Frappe keeps an attempt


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


# --- which keys may sign people in --------------------------------------------
# A Microsoft key that names no tenant of its own (/common, /organizations,
# /consumers) lets people from any tenant, or any personal account, in, and
# Microsoft's email claim is not checked by anyone. One named tenant is.

MICROSOFT_HOSTS = ("login.microsoftonline.com", "login.microsoft.com", "login.windows.net")
# the last is the tenant every personal Microsoft account belongs to, named by ID
ANY_TENANT = ("common", "organizations", "consumers", "9188040d-6c67-4c5b-b112-36a304b66dad")
GUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")


def _address(row, field: str) -> str:
	"""A key's address in full: Frappe adds the base address unless the path is one."""
	url = row.get(field) or ""
	return url if urlsplit(url).netloc else (row.base_url or "").rstrip("/") + "/" + url.lstrip("/")


def _tenant(row) -> str | None:
	"""A Microsoft key's tenant ("" when it names none, or two); None for any other provider."""
	named = set()
	for field in ("authorize_url", "access_token_url"):
		url = urlsplit(_address(row, field))
		if url.hostname in MICROSOFT_HOSTS:
			named.add(url.path.strip("/").split("/")[0].lower())
	return None if not named else (named.pop() if len(named) == 1 else "")


def _one_tenant_only(row) -> bool:
	tenant = _tenant(row)
	return tenant is None or (tenant != "" and tenant not in ANY_TENANT)


def _ready_keys() -> list:
	"""Keys ready to use: the same test Frappe's own /login page applies, and
	not a Microsoft key that lets in every tenant."""
	out = []
	for row in frappe.get_all("Social Login Key", filters={"enable_social_login": 1},
	                          fields=["name", "provider_name", "client_id", "base_url",
	                                  "authorize_url", "access_token_url", "icon"],
	                          order_by="name"):
		secret = get_decrypted_password("Social Login Key", row.name, "client_secret",
		                                raise_exception=False)
		if row.client_id and row.base_url and secret and _one_tenant_only(row):
			out.append(row)
	return out


def _providers() -> list[dict]:
	return [{"name": row.name, "label": row.provider_name or row.name, "icon": _icon(row)}
	        for row in _ready_keys()]


def no_sign_ups(doc, method=None) -> None:
	"""Saving a key: signing in never makes an account, whatever it was set to
	(a blank "Sign ups" would follow the website's own setting)."""
	doc.sign_ups = "Deny"


def _other_ways() -> bool:
	"""Sign-in ways with no button here, which Frappe's /login page still offers
	with passwords off."""
	return bool(cint(frappe.get_system_settings("login_with_email_link"))
	            or cint(frappe.db.get_single_value("LDAP Settings", "enabled")))


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=1200, seconds=60 * 60)  # a whole hotel can share one address
def options() -> dict:
	"""What the sign-in screens may offer. Names only, never keys."""
	from kamra.security import code_by_email
	return {"password_login": not password_login_off(), "providers": _providers(),
	        "other_ways": _other_ways(), "code_by_email": code_by_email()}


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
	url = oauth.get_oauth2_authorize_url(provider, _return_path(redirect_to))
	# This browser is the one that started it: the way back must bring the same
	# word, or someone else's attempt could sign this browser in as them.
	frappe.local.cookie_manager.set_cookie(COOKIE, parse_qs(urlsplit(url).query)["state"][0],
	                                       max_age=ATTEMPT_SECONDS, httponly=True, samesite="Lax")
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = url


# --- the way back ---------------------------------------------------------------
# Frappe has one address per provider for the provider to send the browser
# back to. These stand in for each (hooks.override_whitelisted_methods), so
# the stock /login page is held to the same rules.

class Refused(Exception):
	"""A sign-in that stops here; the message is for the person."""


def _check_browser(state: str) -> None:
	mine = frappe.request.cookies.get(COOKIE) if frappe.request else None
	if not (state and mine and hmac.compare_digest(mine.encode(), state.encode())):
		raise Refused(_("This sign-in was not started in this browser, or it has run out of time. "
		                "Please start again from Kamra's sign-in screen."))


def _confirmed(info: dict) -> bool:
	"""The provider says the address is confirmed, and nothing it sends says otherwise.
	OpenID Connect providers say `email_verified`; Frappe's ready-made Google key
	reads Google's older address, which says `verified_email`."""
	says = [info[k] for k in ("email_verified", "verified_email") if k in info]
	return bool(says) and all(v is True for v in says)


IT_ROLES = {"System Manager", "Administrator"}


def _check_person(row, info: dict) -> None:
	email = (oauth.get_email(info) or "").strip().lower()
	tenant = _tenant(row)
	if tenant is None:
		if not _confirmed(info):
			raise Refused(_("Your sign-in provider has not confirmed this email address, "
			                "so Kamra cannot sign you in with it."))
	# Microsoft's userinfo address (the guide's setup) sends no `tid`: there the
	# key's own tenant address is what keeps other tenants out; an ID token says it
	elif GUID.fullmatch(tenant) and "tid" in info and str(info["tid"] or "").lower() != tenant:
		raise Refused(_("This account does not belong to the organization this Kamra site is set up for."))
	if not (email and frappe.db.exists("User", email)):
		raise Refused(_("No Kamra account matches this email address. Ask your administrator to add you."))
	# a Microsoft address is whatever the tenant's own admins typed in, so it
	# can't be the only thing standing in front of an IT account
	if tenant is not None and IT_ROLES & set(frappe.get_roles(email)):
		raise Refused(_("IT accounts sign in with their password and two-step check, "
		                "not with a Microsoft work account."))


def _keep_to_kamra(state: str) -> None:
	"""Wherever the attempt was told to land, it lands on one of Kamra's screens."""
	key = f"{oauth.OAUTH_LOGIN_FLOW_CACHE_PREFIX}:{state}"
	back = frappe.cache.get_value(key)
	if back is not None:
		frappe.cache.set_value(key, _return_path(back), expires_in_sec=ATTEMPT_SECONDS)


def _sign_in(provider: str | None, code: str, state: str, id_token: bool, decoder) -> None:
	from kamra import sso_groups  # it needs Refused from here
	try:
		row = next((r for r in _ready_keys() if r.name == provider), None)
		if not row:
			raise Refused(_("That sign-in option is not available."))
		_check_browser(state)
		# Microsoft's userinfo address never sends groups; the ID token does
		id_token = id_token or (_tenant(row) is not None and sso_groups.decides(provider))
		info = oauth.get_info_via_oauth(provider, code, decoder, id_token=id_token)
		_check_person(row, info)
		# before Frappe writes anything; its on_social_login hook gives the access
		sso_groups.access_for(provider, oauth.get_email(info).strip().lower(), info)
		_keep_to_kamra(state)
		oauth.login_oauth_user(info, provider=provider, state=state)
	except Refused as refused:
		oauth.consume_oauth_state(state)
		frappe.local.cookie_manager.delete_cookie(COOKIE)
		frappe.respond_as_web_page(_("Sign-in refused"), str(refused), http_status_code=403,
		                           indicator_color="red")
		return
	frappe.local.cookie_manager.delete_cookie(COOKIE)


def _callback(provider: str | None, *, id_token: bool = False, decoder=decoder_compat):
	@frappe.whitelist(allow_guest=True)
	@rate_limit(limit=300, seconds=60 * 60)
	def callback(code: str, state: str):
		name = provider
		if name is None:  # Frappe's "custom" callback: the key is the last part of the address
			path = frappe.request.path[1:].split("/") if frappe.request else []
			name = path[3] if len(path) == 4 else None
		_sign_in(name, code, state, id_token, decoder)

	return callback


login_via_google = _callback("google")
login_via_github = _callback("github", decoder=None)
login_via_facebook = _callback("facebook")
login_via_frappe = _callback("frappe")
login_via_office365 = _callback("office_365", id_token=True)
login_via_salesforce = _callback("salesforce")
login_via_fairlogin = _callback("fairlogin")
login_via_keycloak = _callback("keycloak")
custom = _callback(None)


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
