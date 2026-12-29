"""Razorpay in one click (India): the hotel signs in to Razorpay and approves
Kamra, with no keys to copy. The money still goes to the hotel's own account.

Kamra's hub (hub.kamrapms.com, or site config kamra_razorpay_connect_hub) does
the OAuth part, because Kamra's OAuth client secret must never sit on a hotel's
server; that is how a self-hosted, open-source Kamra gets the same button. The
hub hands the tokens over server to server, once, against a verifier only this
site holds (kamra_hub.razorpay_connect has the whole flow), and forwards the
account's payment events here, signed with this hotel's own webhook secret, so
kamra.payments.razorpay_webhook checks them as it always has.

Stored on Payment Gateway Settings: key_id = public token, key_secret = access
token (90 days), refresh_token (180 days), renewed through the hub well before
either runs out.
"""

import hashlib
import secrets
from urllib.parse import urlencode

import frappe
from frappe.utils import add_to_date, get_datetime, get_url, now_datetime
from frappe.utils.password import remove_encrypted_password

from kamra.authz import require_perm
from kamra.connect.client import DEFAULT_HUB, _error_message

MODE = "Razorpay connect"
DOCTYPE = "Payment Gateway Settings"
PENDING = "kamra_rzp_connect:"
PENDING_SECONDS = 1800
RENEW_DAYS = 14
SETTINGS_PAGE = "/kamra/settings/payments"


def hub() -> str:
	return (frappe.conf.get("kamra_razorpay_connect_hub") or DEFAULT_HUB).rstrip("/")


def _hub_post(method: str, body: dict) -> dict:
	import requests

	r = requests.post(f"{hub()}/api/method/kamra_hub.razorpay_connect.{method}", json=body, timeout=20)
	if r.status_code >= 400:
		frappe.throw(frappe._("Razorpay connect: {0}").format(_error_message(r)))
	return (r.json() or {}).get("message") or {}


def _offered(property: str) -> bool:
	from kamra import localization as loc

	return "Razorpay" in loc.payment_gateways(loc.pack_for(property))


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def start(property: str) -> dict:
	"""Where to send the admin: the hub, then Razorpay's consent page."""
	if not _offered(property):
		frappe.throw(frappe._("Razorpay is not offered for this property's country."))
	nonce, verifier = secrets.token_urlsafe(16), secrets.token_urlsafe(32)
	frappe.cache.set_value(PENDING + nonce, {"property": property, "user": frappe.session.user,
	                                         "verifier": verifier}, expires_in_sec=PENDING_SECONDS)
	return {"url": f"{hub()}/api/method/kamra_hub.razorpay_connect.start?" + urlencode({
		"site": get_url(), "nonce": nonce, "challenge": hashlib.sha256(verifier.encode()).hexdigest()})}


@frappe.whitelist(methods=["GET"])
def finish(nonce: str = "", handoff: str = "", error: str = ""):
	"""Back from Razorpay through the hub. Only the admin who pressed Connect, on
	this site, can finish: the nonce was theirs and the verifier never left here."""
	pending = frappe.cache.get_value(PENDING + (nonce or "")) if nonce else None
	frappe.cache.delete_value(PENDING + (nonce or ""))
	if not pending or pending.get("user") != frappe.session.user:
		frappe.throw(frappe._("This Razorpay connection has expired. Press Connect Razorpay again."),
		             frappe.PermissionError)
	outcome = "cancelled"
	if handoff and not error:
		tokens = _hub_post("redeem", {"handoff": handoff, "site": get_url(), "verifier": pending["verifier"]})
		save(pending["property"], tokens)
		outcome = "connected"
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = get_url(f"{SETTINGS_PAGE}?razorpay={outcome}")


def save(property: str, t: dict):
	name = frappe.db.get_value(DOCTYPE, {"property": property})
	doc = frappe.get_doc(DOCTYPE, name) if name else frappe.new_doc(DOCTYPE)
	doc.update({"property": property, "gateway": "Razorpay", "enabled": 1, "test_mode": 0, "connection": MODE,
	            "key_id": t["public_token"], "key_secret": t["access_token"], "refresh_token": t["refresh_token"],
	            "token_expires": add_to_date(now_datetime(), seconds=int(t.get("expires_in") or 0))})
	if t.get("razorpay_account_id"):
		doc.razorpay_account = t["razorpay_account_id"]
	if t.get("webhook_secret"):           # given at connect; a renewal keeps the one we have
		doc.webhook_secret = t["webhook_secret"]
	doc.save(ignore_permissions=True)
	return doc


def renew(settings):
	"""A new token pair through the hub; the old refresh token stops working."""
	t = _hub_post("refresh", {"refresh_token": settings.get_password("refresh_token", raise_exception=False) or ""})
	save(settings.property, t)
	settings.reload()


def request_auth(settings) -> dict:
	"""requests keyword arguments for a Razorpay API call on this property's account."""
	if settings.get("connection") != MODE:
		secret = settings.get_password("key_secret", raise_exception=False)
		if not settings.key_id or not secret:
			frappe.throw("Razorpay key ID and secret are required for live payment links.")
		return {"auth": (settings.key_id, secret)}
	if not settings.token_expires or get_datetime(settings.token_expires) <= add_to_date(now_datetime(), days=RENEW_DAYS):
		renew(settings)
	return {"headers": {"Authorization": f"Bearer {settings.get_password('key_secret')}"}}


def renew_expiring():
	"""Scheduler, daily: keep every connection alive even when no link is made
	for months (a refresh token unused for 180 days is gone)."""
	for name in frappe.get_all(DOCTYPE, filters={"connection": MODE, "token_expires": ["<=", add_to_date(
			now_datetime(), days=RENEW_DAYS)]}, pluck="name"):
		try:
			renew(frappe.get_doc(DOCTYPE, name))
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- scheduler job, one property at a time
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Razorpay connect: could not renew {name}")


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def disconnect(property: str) -> dict:
	"""Razorpay forgets Kamra's access; the property stops taking links until it
	connects again or enters keys."""
	name = frappe.db.get_value(DOCTYPE, {"property": property, "connection": MODE})
	if not name:
		return {"ok": True}
	doc = frappe.get_doc(DOCTYPE, name)
	try:
		_hub_post("revoke", {"token": doc.get_password("key_secret", raise_exception=False) or ""})
	except Exception:
		frappe.clear_messages()
		frappe.log_error(title=f"Razorpay connect: revoke failed for {name}")   # still disconnected here
	for f in ("key_secret", "refresh_token", "webhook_secret"):
		remove_encrypted_password(DOCTYPE, name, f)
	doc.reload()
	doc.update({"connection": "API keys", "enabled": 0, "key_id": "", "razorpay_account": "", "token_expires": None})
	doc.save(ignore_permissions=True)
	return {"ok": True}
