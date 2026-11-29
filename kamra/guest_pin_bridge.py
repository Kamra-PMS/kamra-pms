"""Verified guest PIN bridge (`kamra_guest_pin_bridge`).

Kamra verifies the signed guest proof issued by travigo-api and asks travigo-api
to resolve the guest channel and to take the PIN for one-time release. The PIN
is sent only over HTTPS to the configured relay, signed with a timestamped HMAC,
and is never logged or returned to a caller. Any uncertainty fails closed.
"""

from __future__ import annotations

import json
import time

import frappe
import requests

from kamra.guest_pin_proof import (
	ProofDenied,
	relay_signature,
	verify_proof,
)
from kamra.ttlock_policy import PinDenied

RELAY_TIMEOUT_SECONDS = 10


def _now_ms() -> int:
	return int(time.time() * 1000)


def _relay_config() -> tuple[str, str]:
	url = str(frappe.conf.get("kamra_guest_access_relay_url") or "").rstrip("/")
	secret = str(frappe.conf.get("kamra_guest_access_secret") or "")
	if not url.startswith("https://") or len(secret.encode("utf-8")) < 32:
		raise PinDenied("verified_delivery_unavailable")
	return url, secret


def _post(path: str, payload: dict) -> dict | None:
	url, secret = _relay_config()
	body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
	timestamp = str(int(time.time()))
	headers = {
		"Content-Type": "application/json",
		"X-Kamra-Relay-Timestamp": timestamp,
		"X-Kamra-Relay-Signature": relay_signature(body, secret, timestamp),
	}
	try:
		response = requests.post(
			f"{url}/{path}",
			data=body,
			headers=headers,
			timeout=RELAY_TIMEOUT_SECONDS,
			allow_redirects=False,
		)
	except requests.RequestException:
		return None
	if response.status_code != 200:
		return None
	try:
		data = response.json()
	except ValueError:
		return None
	return data if isinstance(data, dict) else None


class GuestPinBridge:
	def verify(self, *, proof: str, service_user: str) -> dict:
		_, secret = _relay_config()
		try:
			claims = verify_proof(proof, secret, now_ms=_now_ms())
		except ProofDenied:
			raise PinDenied("guest_not_verified") from None
		if claims.get("service_user") != service_user:
			raise PinDenied("guest_not_verified")
		return claims

	def resolve(self, *, company: str, binding_ref: str, service_user: str) -> dict:
		data = _post(
			"resolve",
			{"company": company, "binding_ref": binding_ref, "service_user": service_user},
		)
		if not data or not isinstance(data.get("claims"), dict):
			raise PinDenied("guest_not_verified")
		return data["claims"]

	def deliver(self, *, company: str, binding_ref: str, pin: str, idempotency_key: str) -> bool:
		data = _post(
			"deliver",
			{"company": company, "binding_ref": binding_ref, "pin": pin, "idempotency_key": idempotency_key},
		)
		return data is not None and data.get("accepted") is True


def factory() -> GuestPinBridge:
	return GuestPinBridge()
