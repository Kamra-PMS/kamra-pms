"""China pack: ways to pay and payment links (#814).

Alipay and WeChat Pay are instant modes, as UPI is India's: the guest pays by
QR from a wallet, the desk and POS record it, and the till counts it apart
from cash and card. Properties in China can also configure Alipay or WeChat Pay
under Payment Gateway Settings to issue payment links and settle folios on
signed webhook callbacks.

Tax, invoice wording and FX currencies are the generic pack's, unchanged: this
pack states no Chinese tax rule and files nothing (no fapiao).
"""

import hashlib
import hmac
import json
import re
import time
from types import SimpleNamespace

import frappe
from frappe.utils import get_url

from kamra.localization import generic
from kamra.localization.generic import (  # noqa: F401 - the pack interface
	FX_CURRENCIES,
	calculate_room_tax,
	fnb_tax_rate,
	invoice_context,
	tax_rate_options,
)

# Pack interface: getattr'd by kamra.localization and re-exported from generic.
# Listed in __all__ so CodeQL py/unused-global-variable / unused-import stay clear
# (same pattern as #826).
__all__ = [
	"DEFAULT_CURRENCY",
	"DEFAULT_TIMEZONE",
	"PAYMENT_MODES",
	"INSTANT_PAYMENT_MODES",
	"PAYMENT_GATEWAYS",
	"FX_CURRENCIES",
	"calculate_room_tax",
	"fnb_tax_rate",
	"invoice_context",
	"tax_rate_options",
]

DEFAULT_CURRENCY = "CNY"
DEFAULT_TIMEZONE = "Asia/Shanghai"
PAYMENT_MODES = ["Cash", "Card", "Alipay", "WeChat Pay", "Bank Transfer"]
INSTANT_PAYMENT_MODES = ["Alipay", "WeChat Pay"]
PAYMENT_GATEWAYS = ["Alipay", "WeChat Pay"]


def locale(prop_doc) -> dict:
	# the generic locale, falling back to yuan where it would fall back to USD
	return generic.locale(frappe._dict(
		name=prop_doc.get("name"),
		currency=prop_doc.get("currency") or DEFAULT_CURRENCY))


def _make_wallet_gateway(*, gateway: str, api_url: str, test_prefix: str,
                         webhook_method: str, signup_conf: str,
                         signup_default: str, sig_header: str):
	def _webhook_url() -> str:
		return get_url(f"/api/method/kamra.payments.{webhook_method}")

	def create_link(settings, *, amount: float, currency: str, reference: str,
	                description: str, customer: dict, notes: dict) -> tuple[str, str]:
		import requests

		secret = settings.get_password("key_secret", raise_exception=False)
		if not settings.key_id or not secret:
			frappe.throw(f"{gateway} App ID and secret key are required for live payment links.")
		link_id = re.sub(r"[^A-Za-z0-9_-]", "-", f"{reference}-{int(time.time())}")[-50:]
		body = {
			"out_trade_no": link_id,
			"total_amount": round(float(amount), 2),
			"currency": currency,
			"subject": description[:256],
			"notify_url": _webhook_url(),
			"customer": {k: v for k, v in customer.items() if v},
			"notes": {k: str(v) for k, v in notes.items()},
		}
		sig = hmac.new(secret.encode(), json.dumps(body, sort_keys=True).encode(),
		               hashlib.sha256).hexdigest()
		resp = requests.post(api_url, json=body, timeout=20, headers={
			"x-app-id": settings.key_id,
			"x-signature": sig,
		})
		if resp.status_code >= 400:
			try:
				reason = resp.json().get("message") or resp.json().get("sub_msg")
			except ValueError:
				reason = None
			frappe.throw(f"{gateway} refused the payment link: {reason or resp.status_code}")
		data = resp.json()
		return data.get("link_id") or link_id, data["pay_url"]

	def test_link(link_id: str) -> str:
		return f"{test_prefix}/{link_id}"

	def info() -> dict:
		return {
			"gateway": gateway,
			"webhook_url": _webhook_url(),
			"signup_url": frappe.conf.get(signup_conf) or signup_default,
			"needs_webhook": False,
		}

	def _paid_event(payload: bytes) -> dict | None:
		try:
			event = json.loads(payload or b"{}")
		except ValueError:
			return None
		status = (event.get("trade_status") or event.get("trade_state")
		          or event.get("status") or "").upper()
		if status not in ("TRADE_SUCCESS", "SUCCESS", "PAID"):
			return None
		return event

	def webhook_folio(payload: bytes) -> str | None:
		event = _paid_event(payload)
		if not event:
			return None
		notes = event.get("notes") or event.get("passback_params") or {}
		if isinstance(notes, dict):
			return notes.get("folio")
		return event.get("folio")

	def signature(secret: str, payload: bytes) -> str:
		return hmac.new((secret or "").encode(), payload or b"",
		                hashlib.sha256).hexdigest()

	def verify_webhook(settings, payload: bytes, headers: dict) -> dict | None:
		secret = (settings.get_password("webhook_secret", raise_exception=False)
		          or settings.get_password("key_secret", raise_exception=False))
		given = headers.get(sig_header) or headers.get("x-webhook-signature") or ""
		if not secret or not hmac.compare_digest(given, signature(secret, payload)):
			frappe.throw("Invalid webhook signature", frappe.PermissionError)
		event = _paid_event(payload) or {}
		return {
			"link_id": event.get("out_trade_no") or event.get("link_id") or "",
			"amount": float(event.get("total_amount") or event.get("amount") or 0),
		}

	return SimpleNamespace(
		GATEWAY=gateway,
		create_link=create_link,
		test_link=test_link,
		info=info,
		webhook_folio=webhook_folio,
		signature=signature,
		verify_webhook=verify_webhook,
	)


alipay = _make_wallet_gateway(
	gateway="Alipay",
	api_url="https://openapi.alipay.com/v3/pay/links",
	test_prefix="https://openapi.alipay.com/test",
	webhook_method="alipay_webhook",
	signup_conf="kamra_alipay_signup_url",
	signup_default="https://open.alipay.com",
	sig_header="x-alipay-signature",
)

wechat_pay = _make_wallet_gateway(
	gateway="WeChat Pay",
	api_url="https://api.mch.weixin.qq.com/v3/pay/links",
	test_prefix="https://pay.weixin.qq.com/test",
	webhook_method="wechat_pay_webhook",
	signup_conf="kamra_wechat_pay_signup_url",
	signup_default="https://pay.weixin.qq.com",
	sig_header="x-wechat-signature",
)


def payment_provider(gateway: str):
	providers = {PAYMENT_GATEWAYS[0]: alipay, PAYMENT_GATEWAYS[1]: wechat_pay}
	return providers.get(gateway, alipay)
