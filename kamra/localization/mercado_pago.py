"""Mercado Pago payment links (Checkout Pro), on the property's own account.

Not one country's gateway: any Latin American pack can offer it. A link is a
"preference"; it carries its own notification_url
(kamra.payments.mercado_pago_webhook).

A notification only says "payment 123 changed": no amount and no folio. So
the folio rides on the notification_url, and the payment is read back from
Mercado Pago with the property's own access token. What was paid, and for
which folio, comes from that answer and never from the call itself.

Settings: key_secret is the Access Token, webhook_secret the application's
webhook secret signature. key_id is not used. Test credentials go to the
same API.
"""

import hashlib
import hmac
import json
import re
from urllib.parse import urlencode

import frappe
from frappe.utils import flt, get_url

GATEWAY = "Mercado Pago"
API = "https://api.mercadopago.com"
# site config kamra_mercado_pago_signup_url points it elsewhere
SIGNUP_URL = "https://www.mercadopago.com"


def _webhook_url() -> str:
	return get_url("/api/method/kamra.payments.mercado_pago_webhook")


def _token(settings) -> str:
	token = settings.get_password("key_secret", raise_exception=False)
	if not token:
		frappe.throw(frappe._("The Mercado Pago access token is required for live payment links."))
	return token


def _reason(resp) -> str:
	try:
		return resp.json().get("message") or str(resp.status_code)
	except (ValueError, AttributeError):
		return str(resp.status_code)


def create_link(settings, *, amount: float, currency: str, reference: str,
                description: str, customer: dict, notes: dict) -> tuple[str, str]:
	"""Returns (preference id, checkout url)."""
	import requests

	token = _token(settings)
	if not settings.get_password("webhook_secret", raise_exception=False):
		frappe.throw(frappe._("Add the Mercado Pago webhook secret in Settings, Payments first: "
		                      "without it a paid link cannot be posted to the bill."))
	webhook = _webhook_url()
	# Mercado Pago refuses to notify http or localhost: the guest would pay
	# and the bill would never know
	if not webhook.startswith("https://"):
		frappe.throw(frappe._("Mercado Pago can only report payments to a public https address. "
		                      "This site is at {0}.").format(get_url()))
	body = {
		"items": [{
			"id": reference,
			"title": description[:250],
			"quantity": 1,
			"unit_price": round(float(amount), 2),
			"currency_id": currency,
		}],
		"payer": {k: v for k, v in {
			"name": customer.get("name"), "email": customer.get("email")}.items() if v},
		# letters, digits, - and _ only, 64 at most: for the hotel to search by
		"external_reference": re.sub(r"[^A-Za-z0-9_-]", "-", reference)[:64],
		# copied onto the payment; verify_webhook matches the folio against it
		"metadata": notes,
		# source_news=webhooks: no legacy IPN calls, which are not signed
		"notification_url": f"{webhook}?" + urlencode(
			{"source_news": "webhooks", "ref": notes["folio"]}),
	}
	resp = requests.post(f"{API}/checkout/preferences", json=body, timeout=20,
	                     headers={"Authorization": f"Bearer {token}"})
	if resp.status_code >= 400:
		frappe.throw(frappe._("Mercado Pago refused the payment link: {0}").format(_reason(resp)))
	data = resp.json()
	return data["id"], data["init_point"]


def test_link(link_id: str) -> str:
	return f"https://www.mercadopago.com/checkout/test/{link_id}"


def info() -> dict:
	return {
		"gateway": GATEWAY,
		"webhook_url": _webhook_url(),
		"signup_url": frappe.conf.get("kamra_mercado_pago_signup_url") or SIGNUP_URL,
		"needs_webhook": True,
	}


def webhook_request(payload: bytes, query: dict) -> bytes:
	"""The folio and the payment id are on the URL, not only in the body:
	fold the two together for the steps below."""
	try:
		event = json.loads(payload or b"{}")
	except ValueError:
		event = {}
	if not isinstance(event, dict):
		event = {}
	data = event.get("data") if isinstance(event.get("data"), dict) else {}
	return json.dumps({
		"type": query.get("type") or event.get("type"),
		"payment": str(query.get("data.id") or data.get("id") or ""),
		"folio": query.get("ref"),
	}).encode()


def _event(payload: bytes) -> dict | None:
	event = json.loads(payload or b"{}")
	# the id goes into a URL below: digits only
	if event.get("type") != "payment" or not re.fullmatch(r"[0-9]{1,30}", event.get("payment") or ""):
		return None
	return event


def webhook_folio(payload: bytes) -> str | None:
	return (_event(payload) or {}).get("folio")


def signature(secret: str, payment: str, request_id: str, ts: str) -> str:
	"""Hex HMAC-SHA256 of Mercado Pago's manifest; a missing request id is
	left out (same rule as their SDK's WebhookSignatureValidator)."""
	manifest = f"id:{payment};" + (f"request-id:{request_id};" if request_id else "") + f"ts:{ts};"
	return hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()


def verify_webhook(settings, payload: bytes, headers: dict) -> dict | None:
	"""Check the signature, then read the payment itself. None when it is
	not an approved payment for this folio. A failed read raises, so Mercado
	Pago sends the notification again."""
	import requests

	event = _event(payload)
	if not event:
		return None
	secret = settings.get_password("webhook_secret", raise_exception=False)
	parts = dict(p.strip().split("=", 1) for p in (headers.get("x-signature") or "").split(",")
	             if "=" in p)
	expected = signature(secret or "", event["payment"], headers.get("x-request-id") or "",
	                     parts.get("ts") or "")
	if not secret or not hmac.compare_digest((parts.get("v1") or "").encode(), expected.encode()):
		frappe.throw("Invalid webhook signature", frappe.PermissionError)

	resp = requests.get(f"{API}/v1/payments/{event['payment']}", timeout=15,
	                    headers={"Authorization": f"Bearer {_token(settings)}"})
	if resp.status_code >= 400:
		frappe.throw(f"Mercado Pago payment {event['payment']} could not be read: {_reason(resp)}")
	paid = resp.json()
	# cash (Rapipago, Pago Fácil) starts as pending; it notifies again when paid
	if paid.get("status") != "approved":
		return None
	currency = frappe.db.get_value("Property", settings.property, "currency") or ""
	# the signature does not cover ?ref=, so the payment must name the same folio
	if (paid.get("metadata") or {}).get("folio") != event["folio"] \
			or (paid.get("currency_id") or "").upper() != currency.upper():
		frappe.log_error(
			title="Mercado Pago payment not posted",
			message=f"Payment {event['payment']} does not match {event['folio']} "
			        f"({paid.get('transaction_amount')} {paid.get('currency_id')}). "
			        "Check it in Mercado Pago and post it by hand if it is the hotel's.")
		return None
	# the payment's own id, not the link's: a link paid twice is money twice
	return {"link_id": f"MP-{event['payment']}", "amount": flt(paid.get("transaction_amount"))}
