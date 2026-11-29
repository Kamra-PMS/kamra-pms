"""Signed guest proof and relay authentication for the TTLock guest PIN bridge.

Pure module: no Frappe import, no network, no secrets in output.
Wire format is shared with travigo-api `stay/roomaccess`; keep both in sync.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json

PROOF_VERSION = "v1"
MAX_PROOF_BYTES = 8192
MIN_SECRET_BYTES = 32
RELAY_MAX_SKEW_SECONDS = 300


class ProofDenied(Exception):
	"""Fixed reason only; never carries the proof, secret or claims."""


def _b64(data: bytes) -> str:
	return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
	return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _mac(secret: str, message: str) -> str:
	return _b64(hmac.new(secret.encode("utf-8"), message.encode("ascii"), hashlib.sha256).digest())


def _usable_secret(secret: str) -> bool:
	return isinstance(secret, str) and len(secret.encode("utf-8")) >= MIN_SECRET_BYTES


def sign_proof(claims: dict, secret: str) -> str:
	if not _usable_secret(secret):
		raise ProofDenied("verified_delivery_unavailable")
	body = _b64(json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("utf-8"))
	signing = f"{PROOF_VERSION}.{body}"
	return f"{signing}.{_mac(secret, signing)}"


def verify_proof(proof: str, secret: str, *, now_ms: int) -> dict:
	if not _usable_secret(secret):
		raise ProofDenied("verified_delivery_unavailable")
	if not isinstance(proof, str) or not proof or len(proof) > MAX_PROOF_BYTES:
		raise ProofDenied("guest_not_verified")
	parts = proof.split(".")
	if len(parts) != 3 or parts[0] != PROOF_VERSION:
		raise ProofDenied("guest_not_verified")
	signing = f"{parts[0]}.{parts[1]}"
	if not hmac.compare_digest(_mac(secret, signing), parts[2]):
		raise ProofDenied("guest_not_verified")
	try:
		claims = json.loads(_unb64(parts[1]).decode("utf-8"))
	except (ValueError, TypeError, UnicodeDecodeError):
		raise ProofDenied("guest_not_verified") from None
	if not isinstance(claims, dict):
		raise ProofDenied("guest_not_verified")
	expires = claims.get("expires_ms")
	if not isinstance(expires, int) or isinstance(expires, bool) or expires <= now_ms:
		raise ProofDenied("guest_not_verified")
	claims["verified"] = True
	return claims


def relay_signature(body: bytes, secret: str, timestamp: str) -> str:
	if not _usable_secret(secret):
		raise ProofDenied("verified_delivery_unavailable")
	message = timestamp.encode("ascii") + b"." + body
	return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
