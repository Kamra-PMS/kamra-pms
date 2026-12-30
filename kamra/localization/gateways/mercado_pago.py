"""Mercado Pago payment links (Checkout Pro, Orders API), on the property's
own account.

Not one country's gateway: any Latin American pack can offer it. A link is an
"order". Mercado Pago reports it to the one address set in the application's
Webhooks page, for every hotel and every other system on that account. So:

- which hotels: those whose webhook secret signed the notification. Hotels on
  one account share the secret, so there can be several;
- which folio: the order's external_reference, stamped by this site, so an
  order somebody else made on the account is never posted here. It must be a
  folio of one of those hotels (parse_payment_webhook checks);
- how much: read back from Mercado Pago with the hotel's access token, never
  taken from the notification.

Settings: key_secret is the Access Token, webhook_secret the application's
secret signature. key_id is not used. Test credentials go to the same API.
"""

import hashlib
import hmac
import json
import re
import uuid

import frappe
from frappe.utils import flt, get_url

GATEWAY = "Mercado Pago"
API = "https://api.mercadopago.com/v1/orders"
# site config kamra_mercado_pago_signup_url points it elsewhere
SIGNUP_URL = "https://www.mercadopago.com"
# Mercado Pago closes an unpaid order after a day unless told otherwise: too
# short for a deposit link sent by email
LINK_LIFETIME = "P30D"


def _webhook_url() -> str:
	return get_url("/api/method/kamra.payments.mercado_pago_webhook")


def _auth(settings) -> dict:
	token = settings.get_password("key_secret", raise_exception=False)
	if not token:
		frappe.throw(frappe._("The Mercado Pago access token is required for live payment links."))
	return {"Authorization": f"Bearer {token}"}


def _reason(resp) -> str:
	try:
		body = resp.json()
		errors = body.get("errors") or [body]
		return "; ".join(str(e.get("message") or e.get("code")) for e in errors)
	except (ValueError, AttributeError, TypeError):
		return str(resp.status_code)


def _stamp(ref: str) -> str:
	from frappe.utils.password import get_encryption_key
	return hmac.new(get_encryption_key().encode(), f"mercado-pago:{ref}".encode(),
	                hashlib.sha256).hexdigest()[:12]


def external_reference(folio: str) -> str:
	"""The folio (or "VB:<function>:<term>") in the characters Mercado Pago
	allows - letters, digits, - and _ - plus this site's stamp."""
	ref = re.sub(r"[^A-Za-z0-9-]",
	             lambda m: "".join(f"_{b:02X}" for b in m.group().encode()), folio)
	return f"{ref}-{_stamp(ref)}"


def folio_of(reference: str | None) -> str | None:
	"""The folio back from external_reference; None when this site did not
	make the order."""
	ref, _sep, stamp = (reference or "").rpartition("-")
	if not ref or not hmac.compare_digest(stamp.encode(), _stamp(ref).encode()):
		return None
	return re.sub(rb"_([0-9A-F]{2})", lambda m: bytes([int(m.group(1), 16)]), ref.encode()).decode()


def create_link(settings, *, amount: float, currency: str, reference: str,
                description: str, customer: dict, notes: dict) -> tuple[str, str]:
	"""Returns (order id, checkout url)."""
	import requests

	auth = _auth(settings)
	if not settings.get_password("webhook_secret", raise_exception=False):
		frappe.throw(frappe._("Add the Mercado Pago webhook secret in Settings, Payments first: "
		                      "without it a paid link cannot be posted to the bill."))
	# Mercado Pago does not notify http or localhost: the guest would pay and
	# the bill would never know
	if not _webhook_url().startswith("https://"):
		frappe.throw(frappe._("Mercado Pago can only report payments to a public https address. "
		                      "This site is at {0}.").format(get_url()))
	if not customer.get("email"):
		frappe.throw(frappe._("Mercado Pago needs the guest's email to make a payment link. "
		                      "Add it to the guest profile."))
	total = f"{float(amount):.2f}"
	body = {
		"type": "online",
		"processing_mode": "manual",
		"external_reference": external_reference(notes["folio"]),
		"total_amount": total,
		"items": [{"title": description[:150], "quantity": 1, "unit_price": total}],
		"payer": {"email": customer["email"],
		          **({"first_name": customer["name"]} if customer.get("name") else {})},
		"expiration_time": LINK_LIFETIME,
	}
	try:
		resp = requests.post(API, timeout=20, json=body,
		                     headers={**auth, "X-Idempotency-Key": str(uuid.uuid4())})
	except requests.RequestException:
		frappe.throw(frappe._("Mercado Pago could not be reached, please try again."))
	if resp.status_code >= 400:
		frappe.throw(frappe._("Mercado Pago refused the payment link: {0}").format(_reason(resp)))
	order = resp.json()
	# an order has no currency of its own, it takes the account's: 100 dollars
	# would go out as 100 pesos. The link is never handed over.
	if (order.get("currency") or "").upper() != currency:
		frappe.throw(frappe._("This Mercado Pago account charges in {0}, but the bill is in {1}.")
		             .format(order.get("currency") or "?", currency))
	return order["id"], order["checkout_url"]


def test_link(link_id: str) -> str:
	return f"https://www.mercadopago.com/checkout/test/{link_id}"


def info() -> dict:
	return {
		"gateway": GATEWAY,
		"webhook_url": _webhook_url(),
		"signup_url": frappe.conf.get("kamra_mercado_pago_signup_url") or SIGNUP_URL,
		"needs_webhook": True,
	}


def signature(secret: str, order: str, request_id: str, ts: str) -> str:
	"""Hex HMAC-SHA256 of Mercado Pago's manifest; a missing request id is
	left out (same rule as their SDK's WebhookSignatureValidator)."""
	manifest = f"id:{order};" + (f"request-id:{request_id};" if request_id else "") + f"ts:{ts};"
	return hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()


def _signed_by(order: str, headers: dict) -> list:
	"""Every enabled settings whose webhook secret signed this notification:
	one hotel's, or several that share an account. None raises."""
	parts = dict(p.strip().split("=", 1) for p in (headers.get("x-signature") or "").split(",")
	             if "=" in p)
	given = (parts.get("v1") or "").encode()
	signed = []
	for name in frappe.get_all("Payment Gateway Settings", {"gateway": GATEWAY, "enabled": 1},
	                           pluck="name", order_by="creation asc"):
		settings = frappe.get_doc("Payment Gateway Settings", name)
		secret = settings.get_password("webhook_secret", raise_exception=False)
		# their SDK signs the id as received, their older guide in lower case
		for oid in (order, order.lower()) if secret else ():
			expected = signature(secret, oid, headers.get("x-request-id") or "", parts.get("ts") or "")
			if hmac.compare_digest(given, expected.encode()):
				signed.append(settings)
				break
	if not signed:
		frappe.throw("Invalid webhook signature", frappe.PermissionError)
	return signed


def read_webhook(payload: bytes, headers: dict, query: dict) -> dict | None:
	"""{folio, link_id, amount, signed_for} of a paid order this site made, else
	None. signed_for is the properties whose secret signed the notification: the
	caller posts only to a folio of one of them. A bad signature raises; so does
	a failed read, and Mercado Pago then sends the notification again."""
	import requests

	try:
		event = json.loads(payload or b"{}")
	except ValueError:
		event = {}
	event = event if isinstance(event, dict) else {}
	data = event.get("data") if isinstance(event.get("data"), dict) else {}
	order_id = str(query.get("data.id") or data.get("id") or "")
	# the id goes into a URL below
	if not str(query.get("type") or event.get("type") or "").startswith("order") \
			or not re.fullmatch(r"[A-Za-z0-9]{1,64}", order_id):
		return None
	signed = _signed_by(order_id, headers)

	# one secret is one application, so any of these hotels can read the order
	resp = requests.get(f"{API}/{order_id}", headers=_auth(signed[0]), timeout=15)
	if resp.status_code >= 400:
		frappe.throw(f"Mercado Pago order {order_id} could not be read: {_reason(resp)}")
	order = resp.json()
	folio = folio_of(order.get("external_reference"))
	# cash (Rapipago, Pago Fácil) is not processed until the guest pays it;
	# Mercado Pago notifies again then. The status_detail is not looked at:
	# partially_refunded normally follows an accredited notice that has posted,
	# and the same link id posts once. Refunds are recorded by hand
	if not folio or order.get("status") != "processed":
		return None
	# interest the guest pays the bank for instalments is not the hotel's money
	amount = min(flt(order.get("total_paid_amount")), flt(order.get("total_amount")))
	return {"folio": folio, "link_id": f"MP-{order_id}", "amount": amount,
	        "currency": (order.get("currency") or "").upper(),
	        "part_refunded": order.get("status_detail") == "partially_refunded",
	        "signed_for": {s.property for s in signed}}
