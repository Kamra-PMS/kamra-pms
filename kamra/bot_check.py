"""Optional bot check for public bookings (#1085).

A provider verifies a browser token on the server before `public_api.book`
creates a reservation. Turnstile is the first provider; another can be
added to PROVIDERS later. The secret is stored encrypted and is never
returned to the browser. Searches, staff bookings, OTA imports and
channel managers do not call this.
"""

from __future__ import annotations

import json
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import frappe
from frappe import _

SECRET_DOCTYPE = "Property"
SECRET_FIELD = "bot_check_secret"
TOKEN_MAX = 2048
SITEVERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
ACTION = "booking"


def public_config(property: str) -> dict:
	"""What the booking page may know: never the secret."""
	from kamra.settings import get_setting
	enabled = bool(get_setting(property, "bot_check_enabled"))
	site_key = (get_setting(property, "bot_check_site_key") or "").strip()
	mode = get_setting(property, "bot_check_mode") or "Managed"
	provider = get_setting(property, "bot_check_provider") or "Turnstile"
	if not enabled or not site_key or not _secret(property):
		return {"enabled": False}
	return {
		"enabled": True,
		"provider": provider,
		"site_key": site_key,
		"mode": mode if mode in ("Managed", "Invisible") else "Managed",
	}


def require_public_booking(property: str, token: str | None) -> None:
	"""Refuse a guest booking when the property asks for a bot check and
	the token is missing or rejected. Staff and API-key callers skip it.
	A replay of a booking that already exists is checked by the caller
	before this runs."""
	if frappe.session.user not in (None, "", "Guest"):
		return
	from kamra.settings import get_setting
	if not get_setting(property, "bot_check_enabled"):
		return
	cfg = public_config(property)
	if not cfg.get("enabled"):
		# switched on without both keys: the page shows no check, so none can be asked for
		_fail(property, "not-configured")
		return
	token = (token or "").strip()
	if not token or len(token) > TOKEN_MAX:
		_fail(property, "missing")
		frappe.throw(_("Please complete the booking check and try again."))
	name = PROVIDERS.get(cfg.get("provider") or "Turnstile")
	provider = globals().get(name) if name else None
	if not provider:
		_fail(property, "unknown-provider")
		frappe.throw(_("Please complete the booking check and try again."))
	ok, reason = provider(property, token)
	if not ok:
		_fail(property, reason)
		frappe.throw(_("Please complete the booking check and try again."))


def set_secret(property: str, secret: str) -> None:
	from frappe.utils.password import set_encrypted_password
	set_encrypted_password(SECRET_DOCTYPE, property, secret, SECRET_FIELD)


def secret_is_set(property: str) -> bool:
	return bool(_secret(property))


def _secret(property: str) -> str:
	from frappe.utils.password import get_decrypted_password
	try:
		return get_decrypted_password(
			SECRET_DOCTYPE, property, SECRET_FIELD, raise_exception=False) or ""
	except Exception:
		return ""


def _fail(property: str, reason: str) -> None:
	# property and reason only: never the token or the guest
	frappe.logger("kamra.bot_check").warning(
		"public booking check failed property=%s reason=%s", property, reason)


def _request_host() -> str:
	host = ""
	try:
		host = (frappe.get_request_header("Host") or "").split(":")[0].strip().lower()
	except Exception:
		host = ""
	return host


def _allowed_hosts(property: str) -> set[str]:
	from kamra.settings import get_setting, parse_list
	hosts = {h.lower() for h in parse_list(get_setting(property, "bot_check_hosts"))}
	here = _request_host()
	if here:
		hosts.add(here)
	return hosts


def _verify_turnstile(property: str, token: str) -> tuple[bool, str]:
	secret = _secret(property)
	if not secret:
		return False, "not-configured"
	body = urlencode({
		"secret": secret,
		"response": token,
		"remoteip": getattr(frappe.local, "request_ip", None) or "",
	}).encode()
	req = Request(SITEVERIFY, data=body, method="POST",
	              headers={"Content-Type": "application/x-www-form-urlencoded"})
	try:
		with urlopen(req, timeout=10) as resp:  # nosemgrep: frappe-security-file-traversal -- fixed Cloudflare URL
			raw = resp.read()
	except (URLError, TimeoutError, OSError):
		return False, "unreachable"
	try:
		result = json.loads(raw.decode() or "{}")
	except ValueError:
		return False, "bad-response"
	if not result.get("success"):
		codes = result.get("error-codes") or []
		if "timeout-or-duplicate" in codes:
			return False, "expired"
		return False, "rejected"
	action = result.get("action") or ""
	if action and action != ACTION:
		return False, "action"
	host = (result.get("hostname") or "").strip().lower()
	allowed = _allowed_hosts(property)
	if allowed and host and host not in allowed:
		return False, "hostname"
	return True, "ok"


# values are function names so a test can replace the verifier on this module
PROVIDERS = {
	"Turnstile": "_verify_turnstile",
}
