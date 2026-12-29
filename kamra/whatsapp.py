"""WhatsApp over Meta's Cloud API - bring your own number, no gateway.

The open-source half of Kamra's WhatsApp story (the managed gateway and
the HeyKoala AI concierge are connected services). A hotel creates a
Channel Provider Connection with provider "Meta Business":

    external_account_id -> the Cloud API phone number ID
    credentials         -> the permanent access token (Password field)
    webhook_secret      -> the webhook verify token you choose
    tpl_*               -> names of templates approved in Meta Business
                           Manager (WhatsApp requires a template to
                           initiate; free-form replies are allowed inside
                           the 24-hour session a guest opens by writing)

Every send and every inbound guest message is logged as a WhatsApp
Message row, so the desk sees one thread per guest. Inbound messages
from in-house guests raise a Service Ticket - the same queue the desk
already works.

Design notes: sends are best-effort and never block or fail the calling
flow (a booking must not fail because Meta is down); notify_* helpers
are enqueued from controllers only when an active connection exists, so
sites without WhatsApp pay zero overhead. Sends go through
kamra.messaging, whose built-in "meta" provider calls _post_graph, so the
eval harness can still intercept every Meta round trip.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from itertools import islice

import frappe
from frappe import _

from kamra.activity import log_row
from kamra.authz import require_perm

GRAPH_BASE = "https://graph.facebook.com/v19.0"


def _conn(property: str):
	"""The active Meta Business WhatsApp connection for a property."""
	name = frappe.db.get_value(
		"Channel Provider Connection",
		{"property": property, "channel": "WhatsApp",
		 "provider": "Meta Business", "active": 1})
	return frappe.get_doc("Channel Provider Connection", name) if name else None


def _post_graph(conn, payload: dict) -> tuple[bool, str]:
	"""One Meta Cloud API call. Split out so tests can intercept."""
	import requests

	token = conn.get_password("credentials", raise_exception=False)
	if not (token and conn.external_account_id):
		return False, "connection missing token or phone number ID"
	try:
		res = requests.post(
			f"{GRAPH_BASE}/{conn.external_account_id}/messages",
			json=payload,
			headers={"Authorization": f"Bearer {token}"},
			timeout=8,
		)
		if 200 <= res.status_code < 300:
			mid = ""
			try:
				mid = res.json()["messages"][0]["id"]
			except Exception:
				pass  # Graph can succeed without a message id; delivery still counts
			return True, mid
		return False, f"HTTP {res.status_code}: {res.text[:300]}"
	except Exception as exc:
		return False, str(exc)[:300]


def _send(conn, payload: dict) -> tuple[bool, str]:
	"""Through the property's WhatsApp provider; Meta until another is chosen."""
	from kamra.messaging import provider
	return provider("whatsapp").send(conn, payload)


def _log(property, conn, direction, to_number, from_number, message_type,
         content, template_name=None, guest=None, reservation=None,
         status="Queued", meta_message_id=None, error=None) -> str:
	doc = frappe.get_doc({
		"doctype": "WhatsApp Message",
		"property": property,
		"connection": conn.name if conn else None,
		"direction": direction,
		"to_number": to_number,
		"from_number": from_number,
		"message_type": message_type,
		"template_name": template_name,
		"content": (content or "")[:1000],
		"guest": guest,
		"reservation": reservation,
		"status": status,
		"meta_message_id": meta_message_id,
		"error": error,
	})
	doc.insert(ignore_permissions=True)
	return doc.name


def send_text(property: str, to: str, body: str, *,
              guest=None, reservation=None) -> dict:
	"""Free-form session message (valid inside a guest's 24h window)."""
	conn = _conn(property)
	if not conn:
		return {"sent": False, "reason": "no_meta_connection"}
	payload = {"messaging_product": "whatsapp", "to": to,
	           "type": "text", "text": {"body": body[:4000]}}
	ok, detail = _send(conn, payload)
	_log(property, conn, "Outbound", to, conn.phone_number, "Text", body,
	     guest=guest, reservation=reservation,
	     status="Sent" if ok else "Failed",
	     meta_message_id=detail if ok else None,
	     error=None if ok else detail)
	return {"sent": ok, "detail": detail}


def send_template(property: str, to: str, template: str, args: list, *,
                  guest=None, reservation=None, lang=None,
                  marketing: bool = False) -> dict:
	"""Template message - the only way WhatsApp lets a business initiate.

	marketing=True marks a promotional template (Meta category MARKETING):
	it goes only to a guest who opted in. Service templates (booking,
	check-in link, payment) are unaffected."""
	if marketing and not frappe.db.get_value(
			"Guest", guest or {"phone": ("in", [to, f"+{to}"])}, "marketing_consent"):
		return {"sent": False, "reason": "no_marketing_consent"}
	conn = _conn(property)
	if not conn:
		return {"sent": False, "reason": "no_meta_connection"}
	payload = {
		"messaging_product": "whatsapp", "to": to, "type": "template",
		"template": {
			"name": template,
			"language": {"code": lang or conn.get("meta_language") or "en"},
			"components": [{
				"type": "body",
				"parameters": [{"type": "text", "text": str(a)} for a in args],
			}] if args else [],
		},
	}
	ok, detail = _send(conn, payload)
	_log(property, conn, "Outbound", to, conn.phone_number, "Template",
	     " · ".join(str(a) for a in args), template_name=template,
	     guest=guest, reservation=reservation,
	     status="Sent" if ok else "Failed",
	     meta_message_id=detail if ok else None,
	     error=None if ok else detail)
	return {"sent": ok, "detail": detail}


# ---------------------------------------------------------------------------
# Guest-journey notifications (best-effort, enqueued from controllers)
# ---------------------------------------------------------------------------


def has_connection(property: str) -> bool:
	return bool(frappe.db.exists(
		"Channel Provider Connection",
		{"property": property, "channel": "WhatsApp",
		 "provider": "Meta Business", "active": 1}))


def notify_booking_confirmed(reservation: str, phone: str | None = None) -> dict:
	"""Booking confirmation template + the self check-in link, to `phone`
	(default: the guest's). Sent by kamra.guest_messages.

	Template args (design your Meta template around them):
	    {{1}} guest name  {{2}} property  {{3}} check-in  {{4}} check-out
	"""
	res = frappe.get_doc("Reservation", reservation)
	conn = _conn(res.property)
	if not conn:
		return {"sent": False, "reason": "no_meta_connection"}
	phone = phone or frappe.db.get_value("Guest", res.guest, "phone")
	if not phone:
		return {"sent": False, "reason": "guest_has_no_phone"}
	template = conn.get("tpl_booking_confirmation")
	if not template:
		return {"sent": False, "reason": "no_template_configured"}
	prop_name = frappe.db.get_value("Property", res.property, "property_name")
	out = send_template(
		res.property, phone, template,
		[res.guest_name or "Guest", prop_name or res.property,
		 str(res.check_in_date), str(res.check_out_date)],
		guest=res.guest, reservation=res.name)
	# follow with the self check-in link when that template exists too
	tpl_pre = conn.get("tpl_precheckin")
	if out.get("sent") and tpl_pre and res.get("precheckin_token"):
		link = f"{frappe.utils.get_url()}/kamra/checkin/{res.precheckin_token}"
		send_template(res.property, phone, tpl_pre,
		              [res.guest_name or "Guest", link],
		              guest=res.guest, reservation=res.name)
	return out


# charges that are the stay itself, or not money the guest spent: no alert
# (a card surcharge comes with a payment the guest made at the desk)
NO_ALERT_CHARGES = {"Room", "Meal Plan", "Room Levy", "Extra Guests", "Discount",
                    "Allowance", "Opening Balance", "Card Surcharge"}
ROOM_CHARGE_ALERT_GAP = 600  # seconds: at most one alert per bill in this window


def queue_room_charge_alert(folio, charge) -> bool:
	"""After a charge is posted to a guest's bill (restaurant, laundry,
	minibar, the desk): queue a WhatsApp alert, sent after the posting
	commits. Off unless the property turns on room_charge_whatsapp and the
	connection names tpl_room_charge. Skips company and group bills, room
	nights (the night audit never comes here), zero and negative lines, and
	stays not in house; at most one alert per bill every 10 minutes (the
	next one carries the running balance), claimed when the job runs. Never raises: posting a charge
	must not fail over a message. True when queued."""
	try:
		charge = charge if isinstance(charge, dict) else charge.as_dict()
		if (folio.get("folio_type") or "Guest") not in ("Guest", "Extra") \
				or charge.get("charge_type") in NO_ALERT_CHARGES \
				or float(charge.get("amount") or 0) <= 0:
			return False
		from kamra.settings import get_setting
		if not get_setting(folio.property, "room_charge_whatsapp"):
			return False
		conn = _conn(folio.property)
		if not (conn and conn.get("tpl_room_charge")):
			return False
		reservation = charge.get("reservation") or folio.get("reservation")
		if not reservation or frappe.db.get_value(
				"Reservation", reservation, "status") != "Checked In":
			return False
		# the 10-minute throttle is claimed by the job, after the posting
		# commits: a rolled-back posting never uses up the window
		frappe.enqueue("kamra.whatsapp.send_room_charge_alert", queue="short",
		               enqueue_after_commit=True, folio=folio.name,
		               reservation=reservation,
		               amount=float(charge.get("total") or 0) or float(charge.get("amount") or 0),
		               description=charge.get("description") or charge.get("charge_type") or "")
		return True
	except Exception:
		frappe.log_error(title="WhatsApp room charge alert not queued")
		return False


def send_room_charge_alert(folio: str, reservation: str, amount: float,
                           description: str) -> dict:
	"""The queued half of queue_room_charge_alert. Template args:
	    {{1}} guest name  {{2}} amount  {{3}} what and where  {{4}} balance"""
	cache = frappe.cache()
	# ponytail: throttle, not batch - a charge inside the window shows up
	# only in the next alert's balance
	if not cache.set(cache.make_key(f"kamra_wa_room_charge:{folio}"), 1,
	                 nx=True, ex=ROOM_CHARGE_ALERT_GAP):
		return {"sent": False, "reason": "throttled"}
	f = frappe.db.get_value("Folio", folio, ["property", "guest", "balance"], as_dict=True)
	res = frappe.db.get_value("Reservation", reservation, ["guest", "guest_name"], as_dict=True)
	if not (f and res):
		return {"sent": False, "reason": "gone"}
	guest = f.guest or res.guest
	phone = frappe.db.get_value("Guest", guest, "phone") if guest else None
	if not phone:
		return {"sent": False, "reason": "guest_has_no_phone"}
	conn = _conn(f.property)
	if not (conn and conn.get("tpl_room_charge")):
		return {"sent": False, "reason": "no_template_configured"}
	from kamra.localization import amount_text, pack_for
	symbol = pack_for(f.property).locale(
		frappe.get_cached_doc("Property", f.property)).get("currency_symbol", "")
	return send_template(
		f.property, phone, conn.tpl_room_charge,
		[res.guest_name or "Guest", f"{symbol}{amount_text(f.property, amount)}",
		 (description or "")[:120], f"{symbol}{amount_text(f.property, f.balance)}"],
		guest=guest, reservation=reservation)


@frappe.whitelist()
def send_payment_request(reservation: str, amount, note: str = "") -> dict:
	"""Desk-triggered: ask the guest for an advance/balance over WhatsApp.

	Template args: {{1}} guest name  {{2}} amount  {{3}} note/link.
	"""
	from kamra.authz import assert_record_access

	frappe.only_for(("Front Desk", "Finance", "Hotel Admin",
	                 "System Manager", "Administrator"))
	assert_record_access("Reservation", reservation)
	res = frappe.get_doc("Reservation", reservation)
	conn = _conn(res.property)
	if not conn or not conn.get("tpl_payment_request"):
		frappe.throw("No WhatsApp payment template configured for this "
		             "property. Set it on the Meta Business connection.")
	phone = frappe.db.get_value("Guest", res.guest, "phone")
	if not phone:
		frappe.throw("This guest has no phone number on file.")
	link = None if note else _payment_link(res, amount)
	out = send_template(
		res.property, phone, conn.tpl_payment_request,
		[res.guest_name or "Guest", str(amount), note or link or "at the front desk"],
		guest=res.guest, reservation=res.name)
	if link:
		out["payment_link"] = link
	return out


def _payment_link(res, amount) -> str | None:
	"""A pay-online link for the guest's open bill, so the message carries
	it without the desk copying one in. None where the property has no
	payment gateway (the guest is asked to pay at the desk instead)."""
	folio = frappe.db.get_value("Folio", {"reservation": res.name, "folio_type": "Guest",
	                                      "status": "Open"}, "name")
	if not folio:
		return None
	# a test-mode gateway makes a fake link a guest cannot pay
	if frappe.db.get_value("Payment Gateway Settings",
	                       {"property": res.property, "enabled": 1}, "test_mode"):
		return None
	try:
		from kamra.payments import create_payment_link
		return (create_payment_link(folio, amount) or {}).get("url")
	except frappe.ValidationError:
		# no gateway here: the guest is asked to pay at the desk
		frappe.clear_messages()
		return None
	except Exception:
		# the gateway is down: the message still goes, with the desk wording
		frappe.log_error(title="WhatsApp payment link failed")
		frappe.clear_messages()
		return None


@frappe.whitelist(methods=["POST"])
@require_perm("Guest", "handle_guests", scope={"guest": "Guest"})
def send_marketing(property: str, guest: str, template: str, args=None) -> dict:
	"""A promotional template to one guest, refused without their consent."""
	if isinstance(args, str):
		args = frappe.parse_json(args)
	phone = frappe.db.get_value("Guest", guest, "phone")
	if not phone:
		frappe.throw(_("This guest has no phone number on file."))
	out = send_template(property, phone, template, args or [], guest=guest, marketing=True)
	if out.get("reason") == "no_marketing_consent":
		frappe.throw(_("This guest has not agreed to marketing messages."),
		             frappe.PermissionError)
	return out


# Whole-message reply keywords and the language to confirm in
OPT_OUT_WORDS = {"stop": "en", "unsubscribe": "en", "baja": "es", "alto": "es",
                 "إلغاء": "ar", "الغاء": "ar", "توقف": "ar", "parar": "pt", "sair": "pt"}
OPT_IN_WORDS = {"start": "en"}


def _consent_keyword(conn, number: str, text: str) -> bool:
	"""STOP-style replies withdraw marketing consent, START grants it. The
	guest gets one confirmation when it changed. True = it was a keyword."""
	from kamra.privacy import set_marketing_consent

	word = " ".join(text.split()).strip(".!¡?¿ ").casefold()
	lang = OPT_IN_WORDS.get(word) or OPT_OUT_WORDS.get(word)
	if not lang:
		return False
	opt_in = word in OPT_IN_WORDS
	bare = number.lstrip("+")
	changed = [g for g in frappe.get_all("Guest", pluck="name",
	                                     filters={"phone": ("in", [bare, f"+{bare}"])})
	           if set_marketing_consent(g, opt_in, "WhatsApp Keyword", conn.property)]
	if changed:
		hotel = frappe.db.get_value("Property", conn.property, "property_name") or conn.property
		msg = _("You will get offers from {0} on WhatsApp. Reply STOP at any time to opt out.",
		        lang=lang) if opt_in else _(
			"You will no longer get offers from {0}. Booking and stay messages continue. "
			"Reply START to opt in again.", lang=lang)
		send_text(conn.property, number, msg.format(hotel), guest=changed[0])
	return True


# ---------------------------------------------------------------------------
# Inbound webhook (Meta calls this)
# ---------------------------------------------------------------------------


@frappe.whitelist(allow_guest=True)
def webhook(**kwargs):
	"""Meta Cloud API webhook: GET = verification, POST = messages.

	Point Meta at /api/method/kamra.whatsapp.webhook and subscribe to
	'messages'. The verify token is the connection's webhook_secret.
	"""
	from werkzeug.wrappers import Response

	if frappe.request and frappe.request.method == "GET":
		token = frappe.form_dict.get("hub.verify_token")
		challenge = frappe.form_dict.get("hub.challenge") or ""
		ok = token and frappe.db.exists(
			"Channel Provider Connection",
			{"channel": "WhatsApp", "provider": "Meta Business", "active": 1})
		if ok:
			for name in frappe.get_all(
				"Channel Provider Connection",
				filters={"channel": "WhatsApp", "provider": "Meta Business",
				         "active": 1}, pluck="name"):
				secret = frappe.get_doc(
					"Channel Provider Connection", name
				).get_password("webhook_secret", raise_exception=False)
				if secret and hmac.compare_digest(secret, token):
					return Response(challenge, status=200)
		return Response("verify token mismatch", status=403)

	raw = frappe.request.data or b"{}"
	signature = frappe.get_request_header("X-Hub-Signature-256") or ""
	# who signed it, once and before anything else: the body is the caller's
	# and can name thousands of changes
	signers = _signers(raw, signature)
	if not signers:
		return {"ok": True}
	body = {}
	try:
		body = json.loads(raw)
	except Exception:
		pass  # malformed webhook JSON: acknowledge and skip handling
	if not isinstance(body, dict):
		body = {}
	changes = (change for entry in body.get("entry") or [] if isinstance(entry, dict)
	           for change in entry.get("changes") or [] if isinstance(change, dict))
	for change in islice(changes, MAX_CHANGES):
		value = change.get("value") or {}
		# an app secret brings in only the messages of the numbers it belongs to
		conn = signers.get(str((value.get("metadata") or {}).get("phone_number_id") or ""))
		if conn:
			_handle_inbound(value, conn)
	return {"ok": True}


# Meta sends at most 1000 changes a call and small bodies; anything bigger is
# not Meta and is dropped before the signature is computed
MAX_CHANGES = 1000
MAX_BODY = 1024 * 1024
_REJECTED = "kamra_whatsapp_signature_rejected"


def _signers(raw: bytes, signature: str) -> dict:
	"""{phone_number_id: connection} for the active Meta connections whose app
	secret signed this raw body (X-Hub-Signature-256: sha256=<hex>); several
	numbers can share one Meta app. Two queries whatever the body holds; a
	connection without an app secret signs nothing."""
	if not signature.startswith("sha256=") or len(raw) > MAX_BODY:
		return {}
	conns = frappe.get_all(
		"Channel Provider Connection",
		filters={"channel": "WhatsApp", "provider": "Meta Business", "active": 1},
		fields=["name", "external_account_id"])
	if not conns:
		return {}
	from frappe.utils.password import Auth, decrypt

	doctype = "Channel Provider Connection"
	stored = dict(
		frappe.qb.from_(Auth).select(Auth.name, Auth.password)
		.where((Auth.doctype == doctype) & (Auth.fieldname == "app_secret")
		       & (Auth.encrypted == 1) & Auth.name.isin([c.name for c in conns]))
		.run())
	signed = {}
	for conn in conns:
		if not stored.get(conn.name) or not conn.external_account_id:
			continue
		try:
			secret = decrypt(stored[conn.name], key=f"{doctype}.{conn.name}.app_secret")
		except frappe.ValidationError:
			continue
		expected = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
		if hmac.compare_digest(signature.encode(), expected.encode()):
			signed[conn.external_account_id] = conn
	if signed:
		return signed
	# a wrong app secret shows here; anyone can call, so once an hour
	if not frappe.cache.get_value(_REJECTED):
		frappe.cache.set_value(_REJECTED, 1, expires_in_sec=3600)
		frappe.log_error(title="WhatsApp webhook signature rejected",
		                 message=f"connections={', '.join(c.name for c in conns)}")
	return {}


def _handle_inbound(value: dict, signer=None) -> None:
	"""One webhook 'value' block: store messages, ticket in-house guests.
	`signer` is the connection that signed the webhook (webhook())."""
	from kamra.agents_channels import _resolve_caller

	phone_id = ((value.get("metadata") or {}).get("phone_number_id") or "")
	if not phone_id:
		return
	conn_name = signer.name if signer else frappe.db.get_value(
		"Channel Provider Connection",
		{"external_account_id": phone_id, "channel": "WhatsApp",
		 "provider": "Meta Business", "active": 1})
	if not conn_name:
		return
	conn = frappe.get_doc("Channel Provider Connection", conn_name)

	for msg in value.get("messages") or []:
		from_number = msg.get("from") or ""
		text = ((msg.get("text") or {}).get("body")
		        or msg.get("type") or "")[:1000]
		# Meta sends E.164 without the plus - try both forms
		guest, reservation = _resolve_caller(from_number, conn.property)
		if not guest and from_number and not from_number.startswith("+"):
			guest, reservation = _resolve_caller(f"+{from_number}",
			                                     conn.property)
		_log(conn.property, conn, "Inbound", conn.phone_number, from_number,
		     "Text", text, guest=guest, reservation=reservation,
		     status="Received", meta_message_id=msg.get("id"))
		if _consent_keyword(conn, from_number, text):
			continue  # an opt-out or opt-in, not a service request
		if reservation and text:
			# in-house guest wrote in - put it on the desk's queue
			frappe.get_doc({
				"doctype": "Service Ticket",
				"property": conn.property,
				"subject": f"WhatsApp: {text[:80]}",
				"description": f"From {from_number} "
				               f"(reservation {reservation}):\n\n{text}",
				"category": "Front Desk",
				"priority": "Medium",
				"reservation": reservation,
				"source": "WhatsApp",
			}).insert(ignore_permissions=True)


# ---------------------------------------------------------------------------
# Desk conversations (the CRM-style chat view)
# ---------------------------------------------------------------------------


@frappe.whitelist()
@require_perm("WhatsApp Message", "reply_messages")
def threads(property: str):
	"""One row per guest number: who, the last message, when. The desk's
	inbox - modeled on Frappe CRM's WhatsApp tab, but per hotel."""
	rows = frappe.get_all(
		"WhatsApp Message", filters={"property": property},
		fields=["name", "direction", "to_number", "from_number", "content",
		        "guest", "reservation", "status", "template_name", "creation"],
		order_by="creation desc", limit=500)
	out, seen = [], set()
	for r in rows:
		number = r.from_number if r.direction == "Inbound" else r.to_number
		if not number or number in seen:
			continue
		seen.add(number)
		guest_name = (frappe.db.get_value("Guest", r.guest, "full_name")
		              if r.guest else None)
		out.append({
			"number": number,
			"guest": r.guest,
			"guest_name": guest_name or number,
			"reservation": r.reservation,
			"last_message": r.content,
			"last_direction": r.direction,
			"last_status": r.status,
			"last_at": str(r.creation),
		})
	return out


@frappe.whitelist()
@require_perm("WhatsApp Message", "reply_messages")
def thread(property: str, number: str):
	"""Full conversation with one number, oldest first, plus whether the
	24-hour session window is open (a guest message in the last day)."""
	rows = frappe.get_all(
		"WhatsApp Message",
		filters={"property": property},
		or_filters=[["to_number", "=", number], ["from_number", "=", number]],
		fields=["name", "direction", "message_type", "template_name",
		        "content", "status", "error", "creation", "guest",
		        "reservation"],
		order_by="creation asc", limit=200)
	from frappe.utils import add_to_date, get_datetime, now_datetime
	last_in = [r.creation for r in rows if r.direction == "Inbound"]
	session_open = bool(last_in) and get_datetime(max(last_in)) > \
		add_to_date(now_datetime(), hours=-24)
	return {
		"messages": [{**r, "creation": str(r.creation)} for r in rows],
		"session_open": session_open,
	}


@frappe.whitelist(methods=["POST"])
@require_perm("WhatsApp Message", "reply_messages")
def reply(property: str, number: str, text: str):
	"""Desk reply into the guest's session window."""
	if not (text or "").strip():
		frappe.throw("Nothing to send.")
	guest = frappe.db.get_value("Guest", {"phone": number}) or \
		frappe.db.get_value("Guest", {"phone": f"+{number}"})
	out = send_text(property, number, text.strip(), guest=guest)
	if not out.get("sent"):
		frappe.throw(
			"WhatsApp did not accept the message"
			+ (f": {out.get('detail')}" if out.get("detail")
			   else f" ({out.get('reason')})")
			+ ". Outside the 24-hour window only template messages "
			  "deliver - the guest writing to you reopens it.")
	# the text stays on the conversation
	log_row("whatsapp_reply", *(("Guest", guest) if guest else (None, None)), property,
	        "WhatsApp message sent to a guest")
	return out



