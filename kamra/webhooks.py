"""Outbound webhooks - tell an integrator's system when something happens.

A hotel (Hotel Admin) subscribes an HTTPS endpoint, per property, to a list
of events. Kamra then POSTs a small signed JSON envelope for each event:

    {"id": "evt_...", "event": "reservation.created", "api_version": 1,
     "created_at": "2026-10-19T12:00:00", "property": "...", "data": {...}}

Delivery
    The event is written to the delivery log (Outbound Webhook Delivery)
    inside the same transaction as the change that caused it, and sent by a
    background job after commit - a rolled-back booking never notifies
    anyone, and a slow receiver never slows the desk. A non-2xx answer or a
    network error is retried with backoff (1m, 5m, 30m, 2h, 6h); the log
    keeps status, response code and attempts, and staff can resend.

Signature
    X-Kamra-Timestamp: unix seconds
    X-Kamra-Signature: sha256=HEX(HMAC_SHA256(secret, f"{timestamp}.{body}"))
    The receiver recomputes it over the raw body and rejects old timestamps.

Safety (see GHSA-5hcx for the history)
    - only HTTPS, never a private / loopback / link-local / internal
      address - checked when the URL is saved AND again before every send
      (DNS can change), redirects are not followed;
    - a payload carries only the record of the subscription's own property,
      and never guest contact details, ID documents or tokens;
    - the secret is stored encrypted, shown once, and never logged.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import secrets
import socket
import time
import uuid
from urllib.parse import urlsplit

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, now_datetime

from kamra.authz import require_perm

WEBHOOK = "Outbound Webhook"
DELIVERY = "Outbound Webhook Delivery"

API_VERSION = 1

EVENTS: dict[str, str] = {
	"reservation.created": "A booking was made (any source: desk, booking engine, OTA, agent).",
	"reservation.modified": "A booking's dates, room, room type, party, rate, plan or status changed.",
	"reservation.cancelled": "A booking was cancelled.",
	"guest.checked_in": "A stay was checked in.",
	"guest.checked_out": "A stay was checked out.",
	"folio.posted": "A charge was posted to a guest, company or group folio.",
	"night_audit.closed": "The night audit closed a business date.",
	"folio.charge_voided": "A charge line was voided off an open folio, with a reason.",
	"folio.discount_applied": "A discount or allowance posted to a folio (one event per line).",
	"folio.refunded": "Money was refunded on a folio (advances, deposits and over-payments).",
	"rate.overridden": "A rate was typed in by hand: a stay's nightly rate, or a room type's rate for dates.",
	"approval.requested": "Something waits for a manager's approval (an allowance or discount above the line).",
	"approval.decided": "A manager approved or rejected a pending request.",
	"deposit.received": "An advance or a security deposit was taken.",
	"deposit.refunded": "An advance still held for an arrival, or a security deposit, was refunded.",
	"ar.bill_created": "A bill was moved to a company's city ledger (AR) account.",
	"ar.payment_recorded": "A company's payment was recorded against its AR account.",
	"ar.payment_reversed": "A company's payment was reversed (a bounced cheque, the wrong account) and the bills it paid are owed again.",
	"cashier.session_closed": "A cashier counted the drawer and closed the till.",
	"group.block_released": "A group's cutoff passed and its unpicked rooms went back on sale.",
}
# a test event the settings screen sends to one endpoint; not subscribable
PING = "ping"

# seconds to wait before retry n (after attempt n failed)
BACKOFF = (60, 300, 1800, 7200, 21600)
MAX_ATTEMPTS = len(BACKOFF) + 1
TIMEOUT = 10  # seconds per attempt
SIGNATURE_PREFIX = "sha256="

# Reservation fields whose change is a reservation.modified
WATCHED = ("status", "check_in_date", "check_out_date", "room", "room_type",
           "sellable_unit", "adults", "children", "amount_after_tax",
           "meal_plan", "rate_plan", "guest_name", "company", "group_booking")


# ---------------------------------------------------------------------------
# signing and URL safety
# ---------------------------------------------------------------------------

def new_secret() -> str:
	return "whsec_" + secrets.token_urlsafe(32)


def sign(secret: str, timestamp: str | int, body: bytes | str) -> str:
	"""The X-Kamra-Signature value for a body sent at `timestamp`."""
	if isinstance(body, str):
		body = body.encode()
	msg = str(timestamp).encode() + b"." + body
	return SIGNATURE_PREFIX + hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


def verify(secret: str, timestamp: str | int, body: bytes | str, signature: str,
           tolerance: int = 300, now: float | None = None) -> bool:
	"""Reference verifier - the same check a receiver should run."""
	try:
		age = abs((now if now is not None else time.time()) - int(timestamp))
	except (TypeError, ValueError):
		return False
	if age > tolerance:
		return False
	return hmac.compare_digest(sign(secret, timestamp, body), signature or "")


# Cloud metadata services (AWS, GCP and Azure at 169.254.169.254, AWS's
# IPv6 one, Azure's host agent, Alibaba, Oracle): refused even where a
# private address is allowed
METADATA = frozenset(ipaddress.ip_address(a) for a in (
	"169.254.169.254", "fd00:ec2::254", "168.63.129.16", "100.100.100.200", "192.0.0.192"))
# what private_ok lets through: the private ranges a device on the
# hotel's own network has
PRIVATE = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"))


def _ip_blocked(addr: str, private_ok: bool = False) -> bool:
	"""Anything that isn't a plain public unicast address: private ranges,
	loopback, link-local (cloud metadata at 169.254.169.254), CGNAT,
	multicast, reserved, unspecified - and IPv4 hidden inside IPv6.
	private_ok lets the private ranges through (a device on the hotel's own
	network); loopback, link-local and cloud metadata stay refused."""
	try:
		ip = ipaddress.ip_address(addr.split("%", 1)[0])
	except ValueError:
		return True
	if ip.version == 6 and ip.ipv4_mapped:
		ip = ip.ipv4_mapped
	if ip in METADATA or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
		return True
	if private_ok and any(ip in net for net in PRIVATE):
		return False
	return not ip.is_global


def _allow_http() -> bool:
	return bool(frappe.conf.get("developer_mode")
	            or cint(frappe.conf.get("kamra_webhooks_allow_http")))


def _allow_private() -> bool:
	# local testing only (a receiver on the dev box); never set in production
	return bool(cint(frappe.conf.get("kamra_webhooks_allow_private")))


def _guarded_adapter(private_ok: bool = False):
	"""A requests adapter that checks the address it actually connected to
	against the same blocklist (_ip_blocked, with private_ok), before
	anything is sent. validate_target_url looked at one DNS answer; the
	connect resolves again, so a short-TTL host could rebind to an internal
	address in between. TLS still checks the certificate against the
	hostname."""
	from requests.adapters import HTTPAdapter
	from urllib3.connection import HTTPConnection, HTTPSConnection
	from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
	from urllib3.exceptions import NewConnectionError

	class Checked:
		def _new_conn(self):
			sock = super()._new_conn()
			if _ip_blocked(sock.getpeername()[0], private_ok):
				sock.close()
				raise NewConnectionError(
					self, "Refused: the host resolved to a private or internal address.")
			return sock

	pools = {
		"http": type("Pool", (HTTPConnectionPool,), {
			"ConnectionCls": type("Conn", (Checked, HTTPConnection), {})}),
		"https": type("Pool", (HTTPSConnectionPool,), {
			"ConnectionCls": type("Conn", (Checked, HTTPSConnection), {})}),
	}

	class Adapter(HTTPAdapter):
		def init_poolmanager(self, *args, **kwargs):
			super().init_poolmanager(*args, **kwargs)
			self.poolmanager.pool_classes_by_scheme = pools

	return Adapter()


def safe_request(method: str, url: str, private_ok: bool = False, **kwargs):
	"""requests.request for a URL that passed validate_target_url, refusing a
	connect that lands on a non-public address (DNS rebinding). private_ok
	lets a private address through (a device on the hotel's own network,
	kamra.pbx); loopback, link-local and cloud metadata stay refused."""
	import requests
	if _allow_private():
		return requests.request(method, url, **kwargs)
	with requests.Session() as s:
		# a proxy from HTTP(S)_PROXY would be what we connect to, not the
		# target: the guard can't see the real address, so no proxies here
		s.trust_env = False
		adapter = _guarded_adapter(private_ok)
		s.mount("http://", adapter)
		s.mount("https://", adapter)
		return s.request(method, url, **kwargs)


def safe_post(url: str, **kwargs):
	return safe_request("POST", url, **kwargs)


def validate_target_url(url: str | None) -> str:
	"""Refuse a URL that could be used to reach the server's own network
	(SSRF): non-HTTPS (except in developer mode), credentials in the URL,
	and any host that resolves to a non-public address. Returns the URL."""
	url = (url or "").strip()
	if not url:
		frappe.throw(_("Enter the endpoint URL."))
	if len(url) > 500:
		frappe.throw(_("The URL is too long."))
	try:
		parts = urlsplit(url)
		port = parts.port
	except ValueError:
		frappe.throw(_("That is not a valid URL."))
	scheme = (parts.scheme or "").lower()
	if scheme != "https" and not (scheme == "http" and _allow_http()):
		frappe.throw(_("Webhook URLs must use https://."))
	if parts.username or parts.password:
		frappe.throw(_("Don't put credentials in the URL - verify the signature instead."))
	host = (parts.hostname or "").strip(".").lower()
	if not host:
		frappe.throw(_("The URL has no host."))
	if _allow_private():
		return url
	if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
		frappe.throw(_("Webhooks can't be sent to internal hosts."))
	try:
		infos = socket.getaddrinfo(host, port or (443 if scheme == "https" else 80),
		                           proto=socket.IPPROTO_TCP)
	except (socket.gaierror, UnicodeError):
		frappe.throw(_("The host {0} can't be resolved.").format(host))
	addrs = {info[4][0] for info in infos}
	if not addrs or any(_ip_blocked(a) for a in addrs):
		frappe.throw(_("Webhooks can't be sent to private, loopback or internal addresses."))
	return url


def normalise_events(events) -> list[str]:
	"""A list (or newline / comma separated text) of known event names."""
	if isinstance(events, str):
		if events.strip().startswith("["):
			events = json.loads(events)
		else:
			events = events.replace(",", "\n").splitlines()
	out = []
	for e in events or []:
		e = str(e).strip()
		if not e:
			continue
		if e not in EVENTS:
			frappe.throw(_("Unknown event {0}. Use one of: {1}.").format(
				e, ", ".join(EVENTS)))
		if e not in out:
			out.append(e)
	if not out:
		frappe.throw(_("Pick at least one event."))
	return out


# ---------------------------------------------------------------------------
# emitting
# ---------------------------------------------------------------------------

def _muted() -> bool:
	f = frappe.flags
	return bool(f.in_install or f.in_migrate or f.in_patch or f.in_import
	            or f.kamra_mute_webhooks)


def _subscribers(property: str, event: str) -> list[str]:
	rows = frappe.get_all(WEBHOOK, filters={"property": property, "active": 1},
	                      fields=["name", "events"])
	return [r.name for r in rows
	        if event in (r.events or "").split("\n")]


def _queue(webhook: str, property: str, event: str, data: dict) -> str:
	envelope = {
		"id": "evt_" + uuid.uuid4().hex,
		"event": event,
		"api_version": API_VERSION,
		"created_at": now_datetime().isoformat(timespec="seconds"),
		"property": property,
		"data": data,
	}
	d = frappe.get_doc({
		"doctype": DELIVERY,
		"property": property,
		"webhook": webhook,
		"event": event,
		"event_id": envelope["id"],
		"status": "Pending",
		"attempts": 0,
		# stored exactly as sent, so every retry carries the same bytes
		"payload": json.dumps(envelope, default=str, separators=(",", ":")),
	})
	d.insert(ignore_permissions=True)
	_enqueue(d.name)
	return d.name


def _enqueue(delivery: str):
	frappe.enqueue("kamra.webhooks.deliver", queue="short", delivery=delivery,
	               enqueue_after_commit=True,
	               job_id=f"kamra-webhook-{delivery}", deduplicate=True)


def emit(event: str, property: str | None, data: dict) -> list[str]:
	"""Queue `event` for every active subscription of `property`. Never
	raises: a webhook problem must not undo a booking or a charge."""
	if event not in EVENTS or not property or _muted():
		return []
	try:
		return [_queue(name, property, event, data)
		        for name in _subscribers(property, event)]
	except Exception:
		frappe.log_error(title=f"Webhook emit failed: {event}")
		return []


# ---------------------------------------------------------------------------
# payloads - only the record itself, never contact details or IDs
# ---------------------------------------------------------------------------

def _s(v):
	return str(v) if v not in (None, "") else None


def reservation_payload(doc) -> dict:
	room_number = (frappe.db.get_value("Room", doc.room, "room_number")
	               if doc.get("room") else None)
	return {
		"reservation": doc.name,
		"status": doc.status,
		"source": doc.get("source"),
		"channel": doc.get("channel"),
		"ota_ref": doc.get("ota_ref"),
		"guest_name": doc.get("guest_name"),
		"room_type": doc.get("room_type"),
		"room": doc.get("room"),
		"room_number": room_number,
		"check_in_date": _s(doc.get("check_in_date")),
		"check_out_date": _s(doc.get("check_out_date")),
		"nights": cint(doc.get("nights")),
		"adults": cint(doc.get("adults")),
		"children": cint(doc.get("children")),
		"meal_plan": doc.get("meal_plan"),
		"rate_plan": doc.get("rate_plan"),
		"amount_after_tax": float(doc.get("amount_after_tax") or 0),
		"currency": frappe.db.get_value("Property", doc.property, "currency"),
		"company": doc.get("company"),
		"group_booking": doc.get("group_booking"),
		"actual_check_in": _s(doc.get("actual_check_in")),
		"actual_check_out": _s(doc.get("actual_check_out")),
		"cancellation_number": doc.get("cancellation_number"),
	}


def on_reservation_insert(doc, method=None):
	emit("reservation.created", doc.property, reservation_payload(doc))


def on_reservation_update(doc, method=None):
	prev = doc.get_doc_before_save()
	if not prev:  # an insert - after_insert already said "created"
		return
	changes = {f: [_s(prev.get(f)), _s(doc.get(f))] for f in WATCHED
	           if _s(prev.get(f)) != _s(doc.get(f))}
	if not changes:
		return
	event = "reservation.modified"
	if "status" in changes:
		event = {"Cancelled": "reservation.cancelled",
		         "Checked In": "guest.checked_in",
		         "Checked Out": "guest.checked_out"}.get(doc.status, event)
	data = reservation_payload(doc)
	data["changes"] = changes
	emit(event, doc.property, data)


def emit_folio_posted(folio, charge) -> list[str]:
	"""folio.posted for one charge line just saved on `folio`."""
	charge = charge if isinstance(charge, dict) else charge.as_dict()
	return emit("folio.posted", folio.property, {
		"folio": folio.name,
		"folio_type": folio.get("folio_type"),
		"reservation": charge.get("reservation") or folio.get("reservation"),
		"charge": {
			"row": charge.get("name"),
			"posting_date": _s(charge.get("posting_date")),
			"charge_type": charge.get("charge_type"),
			"description": charge.get("description"),
			"amount": float(charge.get("amount") or 0),
			"tax_rate": float(charge.get("gst_rate") or 0),
			"is_alcohol": cint(charge.get("is_alcohol")),
		},
		"balance": float(folio.get("balance") or 0),
	})


def emit_night_audit_closed(property: str, result: dict) -> list[str]:
	keys = ("audit", "status", "business_date", "next_business_date",
	        "room_charges_posted", "amount_posted", "no_shows_flagged",
	        "exceptions")
	return emit("night_audit.closed", property,
	            {k: _s(result.get(k)) if k.endswith("date") else result.get(k)
	             for k in keys})


def _money(v, property: str | None) -> float:
	from kamra.ledger import calc_digits
	return round(float(v or 0), calc_digits(property))


def _currency(property: str):
	return frappe.db.get_value("Property", property, "currency")


def emit_charge_voided(folio, removed: dict, reason: str) -> list[str]:
	"""folio.charge_voided - `removed` is the line as it was."""
	return emit("folio.charge_voided", folio.property, {
		"folio": folio.name, "folio_type": folio.get("folio_type"),
		"reservation": removed.get("reservation") or folio.get("reservation"),
		"charge": {"row": removed.get("row"),
		           "posting_date": _s(removed.get("posting_date")),
		           "charge_type": removed.get("charge_type"),
		           "description": removed.get("description"),
		           "amount": _money(removed.get("amount"), folio.get("property")),
		           "tax_rate": float(removed.get("gst_rate") or 0)},
		"reason": reason, "currency": _currency(folio.property),
		"balance": _money(folio.get("balance"), folio.get("property")),
	})


def emit_discount_applied(folio: str, amount, gst_rate, reason: str, serial: str,
                          approved_by: str | None,
                          allowance_request: str | None) -> list[str]:
	"""folio.discount_applied for one allowance line (kamra.api._post_allowance,
	the writer behind discounts, promo codes and allowances)."""
	f = frappe.db.get_value("Folio", folio, ["property", "folio_type", "reservation",
	                                         "balance"], as_dict=True)
	return emit("folio.discount_applied", f.property, {
		"folio": folio, "folio_type": f.folio_type, "reservation": f.reservation,
		"amount": _money(amount, f.property), "tax_rate": float(gst_rate or 0),
		"reason": reason, "serial": serial, "approved_by": approved_by,
		"allowance_request": allowance_request,
		"currency": _currency(f.property), "balance": _money(f.balance, f.property),
	})


def _payment(folio, row) -> dict:
	row = row if isinstance(row, dict) else row.as_dict()
	return {
		"folio": folio.name, "folio_type": folio.get("folio_type"),
		"reservation": folio.get("reservation"),
		"payment": {"row": row.get("name"), "kind": row.get("payment_kind"),
		            "mode": row.get("mode"),
		            "posting_date": _s(row.get("posting_date")),
		            "amount": _money(abs(float(row.get("amount") or 0)), folio.get("property")),
		            "reference": row.get("reference")},
		"currency": _currency(folio.property),
		"balance": _money(folio.get("balance"), folio.get("property")),
	}


def emit_payment(event: str, folio, row) -> list[str]:
	"""folio.refunded, deposit.received or deposit.refunded for one payment
	row just saved on `folio` (amount is always positive in the payload)."""
	return emit(event, folio.property, _payment(folio, row))


def emit_rate_overridden(property: str, data: dict) -> list[str]:
	return emit("rate.overridden", property,
	            {**data, "currency": _currency(property)})


def emit_approval(event: str, req) -> list[str]:
	"""approval.requested / approval.decided for an Allowance Request."""
	return emit(event, req.property, {
		"approval": req.name,
		"type": "write_off" if req.get("kind") == "Write Off" else "allowance", "status": req.status,
		"folio": req.folio, "reservation": req.get("reservation"),
		"amount": _money(req.amount, req.get("property")), "tax_rate": float(req.get("gst_rate") or 0),
		"reason": req.get("reason"), "reason_code": req.get("reason_code"),
		"requested_by": req.get("requested_by"), "channel": req.get("channel"),
		"decided_by": req.get("decided_by"),
		"decision_note": req.get("decision_note") or None,
		"serial": req.get("serial") or None,
		"currency": _currency(req.property),
	})


def emit_ar(event: str, property: str, data: dict) -> list[str]:
	"""ar.bill_created / ar.payment_recorded / ar.payment_reversed."""
	return emit(event, property, {**data, "currency": _currency(property)})


def emit_session_closed(sess) -> list[str]:
	return emit("cashier.session_closed", sess.property, {
		"session": sess.name, "business_date": _s(sess.get("business_date")),
		"user": sess.get("user"), "closed_by": sess.get("closed_by"),
		"opened_at": _s(sess.get("opened_at")), "closed_at": _s(sess.get("closed_at")),
		"opening_float": _money(sess.get("opening_float"), sess.get("property")),
		"expected_cash": _money(sess.get("expected_cash"), sess.get("property")),
		"counted_cash": _money(sess.get("counted_cash"), sess.get("property")),
		"variance": _money(sess.get("variance"), sess.get("property")),
		"variance_status": sess.get("variance_status") or None,
		"currency": _currency(sess.property),
	})


def emit_group_block_released(group, rows: list[dict]) -> list[str]:
	return emit("group.block_released", group.property, {
		"group_booking": group.name, "group_name": group.get("group_name"),
		"check_in_date": _s(group.get("check_in_date")),
		"check_out_date": _s(group.get("check_out_date")),
		"cutoff_date": _s(group.get("cutoff_date")),
		"rooms_released": sum(r["rooms_released"] for r in rows),
		"blocks": rows,
	})


# ---------------------------------------------------------------------------
# delivering
# ---------------------------------------------------------------------------

def _fail_or_retry(d, error: str | None, retry: bool):
	d.last_error = (error or "")[:500] or None
	if retry and cint(d.attempts) < MAX_ATTEMPTS:
		d.status = "Retrying"
		d.next_retry_at = add_to_date(now_datetime(),
		                              seconds=BACKOFF[cint(d.attempts) - 1])
	else:
		d.status = "Failed"
		d.next_retry_at = None


def deliver(delivery: str) -> dict:
	"""Send one delivery now (the background job). Updates the log row and
	the webhook's last status; schedules a retry on failure."""
	import requests

	d = frappe.get_doc(DELIVERY, delivery)
	if d.status == "Delivered":
		return {"status": d.status, "response_code": d.response_code}
	hook = frappe.db.get_value(WEBHOOK, d.webhook,
	                           ["name", "url", "active", "property"], as_dict=True)
	if not hook or not hook.active or hook.property != d.property:
		_fail_or_retry(d, "Webhook is inactive or was removed.", retry=False)
		d.save(ignore_permissions=True)
		return {"status": d.status, "response_code": None}

	from frappe.utils.password import get_decrypted_password
	secret = get_decrypted_password(WEBHOOK, hook.name, "secret",
	                                raise_exception=False)
	d.attempts = cint(d.attempts) + 1
	code = None
	error = None
	retry = True
	start = time.monotonic()
	try:
		url = validate_target_url(hook.url)  # again: DNS may have changed
		if not secret:
			raise frappe.ValidationError("Webhook has no signing secret - rotate it.")
		body = (d.payload or "{}").encode()
		ts = str(int(time.time()))
		resp = safe_post(url, data=body, timeout=TIMEOUT, allow_redirects=False,
		                     headers={
			"Content-Type": "application/json",
			"User-Agent": "Kamra-Webhooks/1",
			"X-Kamra-Event": d.event,
			"X-Kamra-Event-Id": d.event_id,
			"X-Kamra-Delivery": d.name,
			"X-Kamra-Timestamp": ts,
			"X-Kamra-Signature": sign(secret, ts, body),
		})
		code = resp.status_code
		if not 200 <= code < 300:
			error = f"HTTP {code}: {(resp.text or '')[:300]}"
	except frappe.ValidationError as e:
		error, retry = str(e), False  # a refused URL won't fix itself
	except requests.RequestException as e:
		error = f"{type(e).__name__}: {str(e)[:300]}"
	d.duration_ms = int((time.monotonic() - start) * 1000)
	d.response_code = code
	if error is None:
		d.status = "Delivered"
		d.delivered_at = now_datetime()
		d.next_retry_at = None
		d.last_error = None
	else:
		_fail_or_retry(d, error, retry)
	d.save(ignore_permissions=True)

	failures = 0 if d.status == "Delivered" else cint(
		frappe.db.get_value(WEBHOOK, hook.name, "consecutive_failures")) + 1
	frappe.db.set_value(WEBHOOK, hook.name, {
		"last_status": f"{d.status} ({code})" if code else d.status,
		"last_delivery_on": now_datetime(),
		"consecutive_failures": failures,
	}, update_modified=False)
	return {"status": d.status, "response_code": code, "attempts": d.attempts,
	        "error": d.last_error}


def retry_due():
	"""Scheduler (every minute): re-queue retries that are due, and any
	Pending row whose job was lost (a worker restart) for 10+ minutes."""
	now = now_datetime()
	due = frappe.get_all(DELIVERY, filters={"status": "Retrying",
	                                        "next_retry_at": ("<=", now)},
	                     pluck="name", limit=200, order_by="next_retry_at asc")
	stale = frappe.get_all(DELIVERY, filters={
		"status": "Pending", "attempts": 0,
		"creation": ("<", add_to_date(now, minutes=-10))},
		pluck="name", limit=200, order_by="creation asc")
	for name in due + stale:
		frappe.enqueue("kamra.webhooks.deliver", queue="short", delivery=name,
		               job_id=f"kamra-webhook-{name}", deduplicate=True)
	return len(due) + len(stale)


# ---------------------------------------------------------------------------
# managing subscriptions (Hotel Admin / System Manager)
# ---------------------------------------------------------------------------

_SCOPE = {"name": WEBHOOK, "webhook": WEBHOOK, "delivery": DELIVERY}


def _own(doctype: str, name: str, property: str | None = None):
	doc = frappe.get_doc(doctype, name)
	if property and doc.property != property:
		frappe.throw(_("That webhook belongs to another property."),
		             frappe.PermissionError)
	return doc


def _row(doc) -> dict:
	return {
		"name": doc.name, "property": doc.property, "label": doc.label,
		"url": doc.url, "active": cint(doc.active),
		"events": [e for e in (doc.events or "").split("\n") if e],
		"has_secret": bool(doc.get("secret")),
		"last_status": doc.get("last_status"),
		"last_delivery_on": _s(doc.get("last_delivery_on")),
		"consecutive_failures": cint(doc.get("consecutive_failures")),
	}


def _log(action: str, name: str, property: str, rationale: str):
	from kamra.savings import log_action
	log_action(action, WEBHOOK, name, property, rationale=rationale)


@frappe.whitelist()
@require_perm("Outbound Webhook", "configure")
def webhook_events() -> list:
	"""The events a webhook can subscribe to."""
	return [{"event": k, "description": v} for k, v in EVENTS.items()]


@frappe.whitelist()
@require_perm("Outbound Webhook", "configure")
def list_webhooks(property: str) -> list:
	"""This property's webhook subscriptions (never the secrets)."""
	return [_row(frappe.get_doc(WEBHOOK, n)) for n in frappe.get_all(
		WEBHOOK, filters={"property": property}, pluck="name",
		order_by="creation asc")]


@frappe.whitelist(methods=["POST"])
@require_perm("Outbound Webhook", "configure", scope=_SCOPE)
def save_webhook(property: str, url: str, events, label: str | None = None,
                 active: int = 1, name: str | None = None) -> dict:
	"""Create or update a subscription. A new one gets a signing secret,
	returned once in `secret` - store it on the receiving side now."""
	secret = None
	if name:
		doc = _own(WEBHOOK, name, property)
	else:
		doc = frappe.new_doc(WEBHOOK)
		doc.property = property
		secret = new_secret()
		doc.secret = secret
	doc.url = url
	doc.events = "\n".join(normalise_events(events))
	doc.label = (label or "").strip()[:140] or None
	doc.active = 1 if cint(active) else 0
	doc.save(ignore_permissions=True)  # role + property checked above
	_log("webhook_saved", doc.name, property,
	     f"{'Created' if secret else 'Updated'} webhook {doc.label or ''} "
	     f"-> {doc.url} ({', '.join(doc.events.split(chr(10)))})")
	return {**_row(doc), "secret": secret}


@frappe.whitelist(methods=["POST"])
@require_perm("Outbound Webhook", "configure", scope=_SCOPE)
def rotate_webhook_secret(name: str, property: str | None = None) -> dict:
	"""Issue a new signing secret (returned once); the old one stops working."""
	doc = _own(WEBHOOK, name, property)
	secret = new_secret()
	doc.secret = secret
	doc.save(ignore_permissions=True)
	_log("webhook_secret_rotated", doc.name, doc.property,
	     f"Signing secret rotated for {doc.url}")
	return {"name": doc.name, "secret": secret}


@frappe.whitelist(methods=["POST"])
@require_perm("Outbound Webhook", "configure", scope=_SCOPE)
def delete_webhook(name: str, property: str | None = None) -> dict:
	"""Remove a subscription and its delivery log."""
	doc = _own(WEBHOOK, name, property)
	frappe.db.delete(DELIVERY, {"webhook": doc.name})
	frappe.delete_doc(WEBHOOK, doc.name, ignore_permissions=True)
	_log("webhook_deleted", doc.name, doc.property, f"Webhook to {doc.url} removed")
	return {"ok": True}


@frappe.whitelist()
@require_perm("Outbound Webhook", "configure", scope=_SCOPE)
def webhook_deliveries(property: str, webhook: str | None = None,
                       status: str | None = None, limit: int = 50) -> list:
	"""The delivery log, newest first."""
	filters = {"property": property}
	if webhook:
		filters["webhook"] = webhook
	if status:
		filters["status"] = status
	return frappe.get_all(DELIVERY, filters=filters, fields=[
		"name", "webhook", "event", "event_id", "status", "attempts",
		"response_code", "duration_ms", "last_error", "next_retry_at",
		"delivered_at", "creation"],
		order_by="creation desc", limit=max(1, min(cint(limit) or 50, 200)))


@frappe.whitelist()
@require_perm("Outbound Webhook", "configure", scope=_SCOPE)
def delivery_detail(delivery: str) -> dict:
	"""One delivery with the exact payload that was (or will be) sent."""
	d = frappe.get_doc(DELIVERY, delivery)
	return {k: _s(d.get(k)) if k in ("next_retry_at", "delivered_at", "creation") else d.get(k)
	        for k in ("name", "webhook", "event", "event_id", "status",
	                  "attempts", "response_code", "duration_ms", "last_error",
	                  "next_retry_at", "delivered_at", "creation", "payload")}


@frappe.whitelist(methods=["POST"])
@require_perm("Outbound Webhook", "configure", scope=_SCOPE)
def resend_delivery(delivery: str) -> dict:
	"""Send a delivery again now - same event id, so the receiver can tell
	it is the same event."""
	d = frappe.get_doc(DELIVERY, delivery)
	d.status = "Pending"
	d.next_retry_at = None
	d.save(ignore_permissions=True)
	_log("webhook_resent", d.webhook, d.property, f"Resent {d.event} ({d.event_id})")
	_enqueue(d.name)
	return {"name": d.name, "status": d.status}


@frappe.whitelist(methods=["POST"])
@require_perm("Outbound Webhook", "configure", scope=_SCOPE)
def send_test_event(name: str, property: str | None = None) -> dict:
	"""Send a signed `ping` to one endpoint right now and report the result."""
	doc = _own(WEBHOOK, name, property)
	if not doc.active:
		frappe.throw(_("Switch the webhook on first."))
	envelope_data = {"message": "Test event from Kamra - your endpoint is reachable.",
	                 "webhook": doc.name}
	d = frappe.get_doc({
		"doctype": DELIVERY, "property": doc.property, "webhook": doc.name,
		"event": PING, "event_id": "evt_" + uuid.uuid4().hex, "status": "Pending",
		"attempts": 0,
	})
	d.payload = json.dumps({"id": d.event_id, "event": PING, "api_version": API_VERSION,
	                        "created_at": now_datetime().isoformat(timespec="seconds"),
	                        "property": doc.property, "data": envelope_data},
	                       separators=(",", ":"))
	d.insert(ignore_permissions=True)
	out = deliver(d.name)
	if out["status"] == "Retrying":  # a test is one shot - don't keep retrying it
		frappe.db.set_value(DELIVERY, d.name, {"status": "Failed", "next_retry_at": None})
		out["status"] = "Failed"
		code = out.get("response_code")
		frappe.db.set_value(WEBHOOK, doc.name, "last_status",
		                    f"Failed ({code})" if code else "Failed",
		                    update_modified=False)
	return {"delivery": d.name, **out}
