"""Web push: a notification that reaches a phone or tablet with the screen off.

Standard web push, with no new library: the message is encrypted for the one
phone (RFC 8291) and signed with the site's own key (VAPID, RFC 8292) using
cryptography and PyJWT, which Frappe already has. The key pair comes from the
site's encryption key, so there is nothing new to store or back up. Only the
push services browsers really use are called."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from urllib.parse import urlsplit

import frappe
import jwt
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from frappe import _
from frappe.utils import cint
from frappe.utils.password import delete_all_passwords_for, get_decrypted_password, get_encryption_key

from kamra.authz import require_perm, restricted_properties

DOCTYPE = "Kamra Push Subscription"
# a person's newest browsers; turning alerts on for one more turns off the one used longest ago
MAX_PER_USER = 5
# what a browser can ring for, each a tick on its one row
ROOMS, KITCHEN = "for_rooms", "for_kitchen"
# Chrome and Android, Firefox, Safari and iPhone, Edge. A site can add more
# with kamra_push_hosts in its config.
HOSTS = ("fcm.googleapis.com", "push.services.mozilla.com", "push.apple.com",
         "notify.windows.com")
_P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


def _b64(raw: bytes) -> str:
	return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
	return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _point(key) -> bytes:
	return key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def _derive(length: int, secret: bytes, salt: bytes, info: bytes) -> bytes:
	return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)


def _key() -> ec.EllipticCurvePrivateKey:
	"""The site's signing key, the same every time."""
	seed = hmac.new(get_encryption_key().encode(), b"kamra web push vapid", hashlib.sha256).digest()
	return ec.derive_private_key(int.from_bytes(seed, "big") % (_P256_ORDER - 1) + 1, ec.SECP256R1())


def public_key() -> str:
	return _b64(_point(_key()))


def encrypt(payload: bytes, p256dh: str, auth: str, *, salt: bytes | None = None,
            sender: ec.EllipticCurvePrivateKey | None = None) -> bytes:
	"""RFC 8291: `payload`, readable only by the phone that made these keys.
	`salt` and `sender` are new each time; a test passes the RFC's."""
	receiver = _unb64(p256dh)
	sender = sender or ec.generate_private_key(ec.SECP256R1())
	salt = salt or os.urandom(16)
	public = _point(sender)
	shared = sender.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), receiver))
	ikm = _derive(32, shared, _unb64(auth), b"WebPush: info\x00" + receiver + public)
	key = _derive(16, ikm, salt, b"Content-Encoding: aes128gcm\x00")
	nonce = _derive(12, ikm, salt, b"Content-Encoding: nonce\x00")
	sealed = AESGCM(key).encrypt(nonce, payload + b"\x02", None)  # 0x02: the last record
	return salt + (4096).to_bytes(4, "big") + bytes([len(public)]) + public + sealed


def vapid_header(endpoint: str) -> str:
	"""Who is sending, signed, for the push service `endpoint` belongs to."""
	parts = urlsplit(endpoint)
	site = frappe.utils.get_url()
	token = jwt.encode({
		"aud": f"{parts.scheme}://{parts.netloc}",
		"exp": int(time.time()) + 12 * 3600,
		"sub": site if site.startswith("https://") else "https://github.com/Kamra-PMS/kamra-pms",
	}, _key(), algorithm="ES256")
	return f"vapid t={token}, k={public_key()}"


def allowed_endpoint(url: str) -> bool:
	"""A push service's https address. The browser hands us the address, so a
	signed-in user could name any other: those are refused."""
	if not url or len(url) > 1000 or "\\" in url or any(c.isspace() for c in url):
		return False
	try:
		parts = urlsplit(url)
		port = parts.port
	except ValueError:
		return False
	if parts.scheme != "https" or parts.username or parts.password or port not in (None, 443):
		return False
	host = (parts.hostname or "").lower()
	return any(host == known or host.endswith("." + known)
	           for known in (*HOSTS, *(frappe.conf.get("kamra_push_hosts") or [])))


def _post(url: str, data: bytes, headers: dict) -> int:
	from kamra.webhooks import safe_post
	return safe_post(url, data=data, headers=headers, timeout=10, allow_redirects=False).status_code


def send(sub: dict, message: dict, topic: str | None = None) -> bool:
	"""One message to one phone. Never raises: a phone the service has
	forgotten is dropped, anything else is logged and left for the next try."""
	if not allowed_endpoint(sub["endpoint"]):
		return False
	try:
		headers = {
			"Authorization": vapid_header(sub["endpoint"]),
			"Content-Encoding": "aes128gcm",
			"Content-Type": "application/octet-stream",
			"TTL": "120",
			"Urgency": "high",
		}
		if topic:
			# an unreachable phone gets the newest one only, not a pile
			headers["Topic"] = _b64(hashlib.sha256(topic.encode()).digest())[:32]
		secret = get_decrypted_password(DOCTYPE, sub["name"], "auth_secret")
		body = encrypt(json.dumps(message).encode(), sub["p256dh"], secret)
		status = _post(sub["endpoint"], body, headers)
	except Exception:
		frappe.log_error(title="Phone alert not sent")
		return False
	if status in (404, 410):
		_drop({"name": sub["name"]})
		return False
	if status >= 300:
		frappe.log_error(title=f"Phone alert refused by the push service ({status})")
		return False
	return True


def _name(endpoint: str) -> str:
	return hashlib.sha256(endpoint.encode()).hexdigest()


def _readable(p256dh: str, auth: str) -> bool:
	try:
		ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _unb64(p256dh))
		return len(_unb64(auth)) == 16
	except ValueError:
		return False


def _drop(filters: dict) -> None:
	"""Take phones out, and the secrets kept for them."""
	for name in frappe.get_all(DOCTYPE, filters=filters, pluck="name", limit_page_length=0):
		delete_all_passwords_for(DOCTYPE, name)
		frappe.db.delete(DOCTYPE, {"name": name})


def _keep_newest(user: str) -> None:
	"""A person's MAX_PER_USER newest browsers stay (every kind of alert counts);
	opening the app on one makes it the newest again."""
	names = frappe.get_all(DOCTYPE, filters={"user": user}, pluck="name",
	                       order_by="modified desc, creation desc", limit_page_length=0)
	if len(names) > MAX_PER_USER:
		_drop({"name": ("in", names[MAX_PER_USER:])})


def forget_user(doc, method=None) -> None:
	"""A deleted account's phones go with it, or their link would refuse the delete."""
	_drop({"user": doc.name})


def _may(user: str, property: str, perm: tuple) -> bool:
	if not cint(frappe.db.get_value("User", user, "enabled")):
		return False
	allowed = restricted_properties(user)  # None: not limited to any
	if allowed is not None and property not in allowed:
		return False
	return frappe.has_permission(*perm, user=user, ignore_share_permissions=True)


def devices(kind: str, property: str, perm: tuple, user: str | None = None) -> list:
	"""Browsers to ring for `kind`: turned on for it by someone who holds
	`perm` (doctype, permission type) at this property; only `user`'s if given."""
	subs = frappe.get_all(DOCTYPE, filters={kind: 1, **({"user": user} if user else {})},
	                      fields=["name", "user", "endpoint", "p256dh"], limit_page_length=0)
	may = {who: _may(who, property, perm) for who in {s.user for s in subs}}
	return [s for s in subs if may[s.user]]


def _save(endpoint: str, p256dh: str, auth: str, kind: str | None = None):
	"""The one row for this browser: whoever is signed in on it now, with
	`kind` added to what it rings for. Turning a kind on for a browser that was
	someone else's replaces their row, so nothing they chose carries over;
	`keep` (no kind) only moves it to whoever signed in, with its choices."""
	if not allowed_endpoint(endpoint):
		frappe.throw(_("Kamra does not know this phone's alert service."))
	if not _readable(p256dh, auth):
		frappe.throw(_("This phone's alert keys could not be read."))
	name = _name(endpoint)
	doc = frappe.get_doc(DOCTYPE, name) if frappe.db.exists(DOCTYPE, name) else None
	if doc and kind and doc.user != frappe.session.user:
		_drop({"name": name})
		doc = None
	if doc is None:
		# the fields' defaults are for rows made before the kitchen had alerts
		doc = frappe.new_doc(DOCTYPE).update({ROOMS: 0, KITCHEN: 0})
	doc.update({"user": frappe.session.user, "endpoint": endpoint, "p256dh": p256dh, "auth_secret": auth})
	if kind:
		doc.set(kind, 1)
	doc.save(ignore_permissions=True)
	_keep_newest(frappe.session.user)
	return doc


@frappe.whitelist()
@require_perm("Housekeeping Task", "do_housekeeping")
def status(property: str) -> dict:
	"""Whether this property alerts phones, and the key to subscribe with."""
	from kamra import room_alerts
	return {"enabled": room_alerts.enabled(property), "key": public_key()}


@frappe.whitelist(methods=["POST"])
@require_perm("Housekeeping Task", "do_housekeeping")
def subscribe(endpoint: str, p256dh: str, auth: str) -> dict:
	"""This phone wants room check alerts, for whoever is signed in on it now."""
	_save(endpoint, p256dh, auth, ROOMS)
	return {"ok": True}


@frappe.whitelist()
@require_perm("POS Order", "take_orders")
def kitchen_status(property: str) -> dict:
	"""Whether this property alerts the kitchen, and the key to subscribe with."""
	from kamra import kitchen_alerts
	return {"enabled": kitchen_alerts.enabled(property), "key": public_key()}


@frappe.whitelist(methods=["POST"])
@require_perm("POS Order", "take_orders")
def kitchen_subscribe(endpoint: str, p256dh: str, auth: str) -> dict:
	"""This device wants new-order alerts, for whoever is signed in on it now."""
	_save(endpoint, p256dh, auth, KITCHEN)
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def keep(endpoint: str, p256dh: str, auth: str) -> dict:
	"""A browser with alerts already on says who is signed in on it now, and
	learns what it rings for. Turns nothing on."""
	if not (frappe.has_permission("Housekeeping Task", "do_housekeeping")
	        or frappe.has_permission("POS Order", "take_orders")):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	doc = _save(endpoint, p256dh, auth) if frappe.db.exists(DOCTYPE, _name(endpoint)) else None
	return {"rooms": bool(doc and doc.for_rooms), "kitchen": bool(doc and doc.for_kitchen)}


@frappe.whitelist(methods=["POST"])
def unsubscribe(endpoint: str) -> dict:
	"""This browser wants no alerts at all any more. Only your own."""
	_drop({"name": _name(endpoint), "user": frappe.session.user})
	return {"ok": True}
