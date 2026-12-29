"""Guest reviews and OTA guest messages (#537), read and answered through the
channel manager.

Reviews (Guest Review) and messages (OTA Message) come in two ways: the
connection's webhook (kamra.channel_manager.webhook routes `message` and
`review` events here) and a pull every 15 minutes, so a lost webhook loses
nothing. Each is linked to the stay by the OTA's booking reference
(Reservation.ota_ref).

Staff answer from Kamra and the answer goes back through the channel manager.
A review reply starts as a draft built from templates (draft_reply): it is
never sent until a person sends it with send_review_reply, and the Kamra
Agent cannot send one at all.

An adapter takes part by implementing fetch_reviews / reply_review /
fetch_messages / send_message / booking_reference / parse_inbox_webhook
(kamra.channels.channex). The others answer "not supported".
"""

from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, now_datetime

from kamra.activity import log_row
from kamra.authz import require_perm
from kamra.channels import provider_for

STYLES = ("formal", "friendly", "casual")


# ---------------------------------------------------------------------------
# Which connections can do what
# ---------------------------------------------------------------------------

def _supports(provider: str | None, what: str) -> bool:
	fn = {"reviews": "fetch_reviews", "messages": "fetch_messages"}[what]
	try:
		return hasattr(provider_for(provider), fn)
	except Exception:
		return False


def _error_key(connection: str) -> str:
	return f"kamra:ota_inbox_error:{connection}"


def _no_app_key(connection: str) -> str:
	return f"kamra:ota_inbox_no_app:{connection}"


@frappe.whitelist()
@require_perm("OTA Message", "read")
def inbox_support(property: str) -> list[dict]:
	"""Per channel-manager connection: whether its reviews and messages reach
	Kamra, and the last error reading them (a 403 from Channex means the
	Messages & Reviews app is not on the property)."""
	return [{"connection": c.name, "provider": c.provider, "active": c.active,
	         "reviews": _supports(c.provider, "reviews"),
	         "messages": _supports(c.provider, "messages"),
	         "error": frappe.cache.get_value(_error_key(c.name))}
	        for c in frappe.get_all("Channel Manager Connection", filters={"property": property},
	                                fields=["name", "provider", "active"])]


def _connection(name: str, what: str):
	conn = frappe.get_doc("Channel Manager Connection", name)
	if not _supports(conn.provider, what):
		frappe.throw(_("{0} does not offer guest {1} to Kamra.").format(conn.provider, _(what)))
	return conn


# ---------------------------------------------------------------------------
# Storing what the channel manager gives
# ---------------------------------------------------------------------------

def _when(value):
	"""A provider timestamp ("2026-12-01T10:00:00Z") as a naive system-time
	datetime; now when it is missing. Channex sends some times without an
	offset ("2021-07-28T04:25:15.000000"): those are UTC, like its webhooks."""
	if not value:
		return now_datetime()
	from zoneinfo import ZoneInfo

	from frappe.utils import get_datetime, get_system_timezone
	dt = get_datetime(value)
	if not dt.tzinfo:
		dt = dt.replace(tzinfo=ZoneInfo("UTC"))
	return dt.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)


def _stay(property: str, ota_code: str | None) -> tuple[str | None, str | None]:
	"""(reservation, guest) of the OTA booking reference: the bare reference
	(a multi-room booking's first room) before its "-<n>" lines."""
	if not ota_code:
		return None, None
	from kamra.channel_manager import _reservations_for_booking
	rows = _reservations_for_booking(property, str(ota_code))
	if not rows:
		return None, None
	rows.sort(key=lambda r: (r.ota_ref != ota_code, r.status == "Cancelled", r.ota_ref))
	return rows[0].name, frappe.db.get_value("Reservation", rows[0].name, "guest")


def _stay_for_booking(conn, provider, booking_id: str | None) -> tuple[str | None, str | None]:
	"""The stay of a channel-manager booking id: from a message already
	linked through it, else the booking's OTA reference from the provider."""
	if not booking_id:
		return None, None
	known = frappe.db.get_value("OTA Message", {"connection": conn.name, "booking_id": booking_id,
	                                            "reservation": ("is", "set")}, ["reservation", "guest"])
	if known:
		return known[0], known[1]
	try:
		return _stay(conn.property, provider.booking_reference(conn, booking_id))
	except Exception:
		frappe.log_error(title=f"OTA booking lookup failed: {conn.name} / {booking_id}")
		return None, None


def store_review(conn, r: dict, provider=None) -> str | None:
	"""Insert or update one normalized review; its name. A staff draft is
	kept; a reply made on the channel itself is taken in."""
	if not r.get("external_id"):
		return None
	name = frappe.db.get_value("Guest Review", {"connection": conn.name, "external_id": r["external_id"]})
	doc = frappe.get_doc("Guest Review", name) if name else frappe.new_doc("Guest Review")
	reservation, guest = _stay(conn.property, r.get("ota_reservation_id"))
	if not reservation and not doc.reservation and r.get("booking_id"):
		reservation, guest = _stay_for_booking(conn, provider or provider_for(conn.provider), r["booking_id"])
	doc.update({"property": conn.property, "connection": conn.name, "external_id": r["external_id"],
	            "source": r.get("source") or doc.source, "content": r.get("content") or doc.content,
	            "guest_name": r.get("guest_name") or doc.guest_name,
	            "ota_reservation_id": r.get("ota_reservation_id") or doc.ota_reservation_id,
	            "received_at": _when(r.get("received_at")) if r.get("received_at") else doc.received_at or now_datetime()})
	if r.get("score") is not None:
		doc.score = flt(r["score"])
	if reservation:
		doc.reservation, doc.guest = reservation, guest
	if r.get("replied") and r.get("reply"):
		doc.reply, doc.reply_status = r["reply"], "Replied"
	doc.save(ignore_permissions=True)
	return doc.name


def store_message(conn, m: dict, provider=None) -> str | None:
	"""Insert one normalized message once (by its provider id); its name."""
	if not m.get("external_id") or frappe.db.exists(
			"OTA Message", {"connection": conn.name, "external_id": m["external_id"]}):
		return None
	reservation, guest = _stay_for_booking(conn, provider or provider_for(conn.provider), m.get("booking_id"))
	inbound = m.get("sender") == "guest"
	return frappe.get_doc({
		"doctype": "OTA Message", "property": conn.property, "connection": conn.name,
		"reservation": reservation, "guest": guest,
		"direction": "Inbound" if inbound else "Outbound",
		"sender": m.get("sender"), "status": "Received" if inbound else "Sent",
		"sent_at": _when(m.get("sent_at")), "content": m.get("content") or "",
		"external_id": m["external_id"], "thread_id": m.get("thread_id"),
		"booking_id": m.get("booking_id"),
	}).insert(ignore_permissions=True).name


# ---------------------------------------------------------------------------
# Pull (every 15 minutes) and webhook
# ---------------------------------------------------------------------------

def pull_all_inbox() -> None:
	"""Scheduler: queue a read of each active connection that has an inbox.
	A connection without the paid Messages & Reviews app is tried once a day."""
	for c in frappe.get_all("Channel Manager Connection", filters={"active": 1}, fields=["name", "provider"]):
		if frappe.cache.get_value(_no_app_key(c.name)):
			continue
		if _supports(c.provider, "reviews") or _supports(c.provider, "messages"):
			frappe.enqueue("kamra.guest_inbox.pull_inbox", queue="short", connection=c.name,
			               job_id=f"ota_inbox::{c.name}", deduplicate=True)


def pull_inbox(connection: str) -> dict:
	"""Read the connection's reviews and new messages and store them."""
	conn = frappe.get_doc("Channel Manager Connection", connection)
	provider = provider_for(conn.provider)
	counts, error = {"reviews": 0, "messages": 0}, None
	try:
		if hasattr(provider, "fetch_reviews"):
			for r in provider.fetch_reviews(conn):
				counts["reviews"] += bool(store_review(conn, r, provider))
		if hasattr(provider, "fetch_messages"):
			known = {t: n for t, n in frappe.db.sql(
				"""SELECT thread_id, COUNT(*) FROM `tabOTA Message`
				   WHERE connection = %s AND thread_id IS NOT NULL GROUP BY thread_id""", connection)}
			for m in provider.fetch_messages(conn, known):
				counts["messages"] += bool(store_message(conn, m, provider))
	except Exception as exc:
		status = getattr(exc, "status", None)
		if status == 403:
			# a normal state for a paid add-on: the screen shows it, the Error Log does not
			error = _("The Messages & Reviews app is not enabled for this property on Channex.")
			frappe.cache.set_value(_no_app_key(connection), 1, expires_in_sec=24 * 3600)
		else:
			error = str(getattr(exc, "detail", "") or exc)[:200]
			frappe.log_error(title=f"OTA inbox pull failed: {connection}")
	frappe.cache.set_value(_error_key(connection), error)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- background worker keeps what it stored before an error
	return {**counts, "error": error}


def route_webhook(conn, provider, payload) -> bool:
	"""channel_manager.webhook: True when the payload is a review or message
	event, queued for apply_inbox_event (it may look the booking up)."""
	if not hasattr(provider, "parse_inbox_webhook") or not provider.parse_inbox_webhook(conn, payload):
		return False
	frappe.enqueue("kamra.guest_inbox.apply_inbox_event", queue="short",
	               enqueue_after_commit=True, connection=conn.name, payload=payload)
	return True


def apply_inbox_event(connection: str, payload: dict) -> None:
	conn = frappe.get_doc("Channel Manager Connection", connection)
	provider = provider_for(conn.provider)
	parsed = provider.parse_inbox_webhook(conn, payload)
	if parsed:
		kind, item = parsed
		(store_review if kind == "review" else store_message)(conn, item, provider)


# ---------------------------------------------------------------------------
# Reply drafts: templates, never sent on their own
# ---------------------------------------------------------------------------

# ponytail: keyword rules, English only; a language model can replace
# _topics when drafts need more than a starting point
TOPICS = {
	"cleanliness": ("the cleanliness", ("clean", "dirty", "dust", "dusty", "smell", "smelly", "spotless", "hygiene", "stain", "stains")),
	"staff": ("our team", ("staff", "service", "reception", "receptionist", "friendly", "rude", "helpful", "team", "manager")),
	"food": ("the food", ("breakfast", "food", "restaurant", "meal", "meals", "dinner", "lunch", "buffet")),
	"location": ("the location", ("location", "located", "walk", "walking", "near", "nearby", "view")),
	"room": ("your room", ("room", "bed", "beds", "bathroom", "shower", "spacious", "comfortable", "small")),
	"noise": ("the noise", ("noise", "noisy", "loud", "quiet")),
	"wifi": ("the Wi-Fi", ("wifi", "wi-fi", "internet")),
	"value": ("the value for money", ("price", "value", "expensive", "worth", "overpriced")),
	"check-in": ("check-in", ("check-in", "checkin", "check in", "waiting", "queue")),
}

STYLE_TEXT = {
	"formal": ("Dear {name},", "Thank you for taking the time to review your stay at {property}.",
	           "We look forward to welcoming you again.\n\nKind regards,\n{property}"),
	"friendly": ("Hi {name},", "Thank you so much for your review of your stay with us at {property}!",
	             "We hope to see you again soon.\n\nWarm wishes,\nThe {property} team"),
	"casual": ("Hey {name}!", "Thanks for the review!", "Come back any time!\n\nCheers,\n{property}"),
}


def _topics(text: str) -> list[str]:
	low = (text or "").lower()
	return [key for key, (_label, words) in TOPICS.items()
	        if any(re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", low) for w in words)]


def _tone(score) -> str:
	if score is None or score == "":
		return "mixed"
	score = flt(score)
	return "positive" if score >= 8 else "mixed" if score >= 6 else "negative"


def _join(items: list[str]) -> str:
	return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def draft_reply(review, style: str = "friendly") -> str:
	"""A reply draft: the style's greeting and close, a line for the tone the
	score sets, the topics found in the text, and the stay it was about."""
	style = style if style in STYLES else "friendly"
	hello, thanks, bye = STYLE_TEXT[style]
	property_name = frappe.db.get_value("Property", review.property, "property_name") or review.property
	name = (review.guest_name or "").split(" ")[0]
	if not name and review.guest:
		name = frappe.db.get_value("Guest", review.guest, "first_name") or ""
	name = name or ("Guest" if style == "formal" else "there")
	labels = [TOPICS[k][0] for k in _topics(review.content)]
	tone = _tone(review.score)
	if tone == "positive":
		body = f"We are delighted you enjoyed {_join(labels)}." if labels else "We are delighted you enjoyed your stay."
	elif tone == "mixed":
		body = (f"We are glad parts of your stay went well, and we have noted your comments about {_join(labels)}."
		        if labels else "We have noted your comments and shared them with the team.")
	else:
		body = ((f"We are sorry that {_join(labels)} did not meet your expectations." if labels
		         else "We are sorry your stay did not meet your expectations.")
		        + " We have shared your comments with the team so we can put this right.")
	stay = ""
	if review.reservation:
		res = frappe.db.get_value("Reservation", review.reservation,
		                          ["room_type", "check_in_date", "check_out_date"], as_dict=True)
		if res and res.check_in_date:
			month = getdate(res.check_in_date).strftime("%B %Y")
			if tone == "negative":
				stay = f"Thank you for staying with us in {month}."
			else:
				room = frappe.db.get_value("Room Type", res.room_type, "room_type_name") if res.room_type else None
				nights = max(cint(frappe.utils.date_diff(res.check_out_date, res.check_in_date)), 1)
				stay = (f"It was a pleasure having you in our {room} for {nights} "
				        f"night{'s' if nights > 1 else ''} in {month}." if room
				        else f"It was a pleasure having you with us in {month}.")
	lines = [hello.format(name=name), " ".join(s for s in (thanks.format(property=property_name), body, stay) if s),
	         bye.format(property=property_name)]
	return "\n\n".join(lines)


# ---------------------------------------------------------------------------
# Endpoints: reviews
# ---------------------------------------------------------------------------

REVIEW_FIELDS = ["name", "connection", "source", "score", "content", "guest_name", "received_at",
                 "reservation", "guest", "reply_status", "draft", "draft_style", "reply",
                 "replied_by", "replied_at", "reply_error"]


@frappe.whitelist()
@require_perm("Guest Review", "read")
def reviews(property: str, reply_status: str | None = None, reservation: str | None = None,
            limit: int = 100) -> list[dict]:
	"""The property's guest reviews, newest first: source, score (out of 10),
	text, the linked stay, the reply status, the draft and the reply sent."""
	filters = {"property": property}
	if reply_status:
		filters["reply_status"] = reply_status
	if reservation:
		filters["reservation"] = reservation
	return frappe.get_all("Guest Review", filters=filters, fields=REVIEW_FIELDS,
	                      order_by="received_at desc", limit=min(cint(limit) or 100, 500))


def _review_doc(review: str):
	return frappe.get_doc("Guest Review", review)


@frappe.whitelist(methods=["POST"])
@require_perm("Guest Review", "write", scope={"review": "Guest Review"})
def draft_review_reply(review: str, style: str = "friendly") -> dict:
	"""Make (or remake) the reply draft in a style: formal, friendly or
	casual. Saved on the review for staff to edit; nothing is sent."""
	if style not in STYLES:
		frappe.throw(_("Style must be formal, friendly or casual."))
	doc = _review_doc(review)
	if doc.reply_status == "Replied":
		frappe.throw(_("This review already has a reply."))
	doc.draft, doc.draft_style, doc.reply_status = draft_reply(doc, style), style, "Draft"
	doc.save(ignore_permissions=True)
	return {"review": doc.name, "draft": doc.draft, "style": style, "sent": False}


@frappe.whitelist(methods=["POST"])
@require_perm("Guest Review", "write", scope={"review": "Guest Review"})
def save_review_draft(review: str, text: str) -> dict:
	"""Keep staff's edits to the draft without sending it."""
	doc = _review_doc(review)
	if doc.reply_status == "Replied":
		frappe.throw(_("This review already has a reply."))
	doc.draft, doc.reply_status = (text or "").strip(), "Draft"
	doc.save(ignore_permissions=True)
	log_row("review_reply_drafted", doc.doctype, doc.name, doc.get("property"), "Draft reply to a guest review saved")
	return {"review": doc.name, "draft": doc.draft, "sent": False}


@frappe.whitelist(methods=["POST"])
@require_perm("Guest Review", "write", scope={"review": "Guest Review"})
def send_review_reply(review: str, text: str) -> dict:
	"""Staff approve the reply and send it: `text` is the reply as they
	approved it (the edited draft). It goes back through the channel
	manager. The Kamra Agent may draft but never send."""
	if frappe.session.user != "Administrator" and "Kamra Agent" in frappe.get_roles():
		frappe.throw(_("A review reply needs a person's approval: staff send it."), frappe.PermissionError)
	text = (text or "").strip()
	if not text:
		frappe.throw(_("Nothing to send."))
	doc = _review_doc(review)
	if doc.reply_status == "Replied":
		frappe.throw(_("This review already has a reply."))
	conn = _connection(doc.connection, "reviews")
	try:
		provider_for(conn.provider).reply_review(conn, doc.external_id, text)
	except Exception as exc:
		doc.db_set({"reply_status": "Failed", "draft": text,
		            "reply_error": str(getattr(exc, "detail", "") or exc)[:200]})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- keep the failed state and the staff's text past the error
		frappe.throw(_("The channel did not take the reply: {0}").format(doc.reply_error))
	doc.update({"reply": text, "draft": text, "reply_status": "Replied", "reply_error": None,
	            "replied_by": frappe.session.user, "replied_at": now_datetime()})
	doc.save(ignore_permissions=True)
	from kamra.savings import log_action
	log_action("review.reply", "Guest Review", doc.name, doc.property, minutes_saved=3,
	           rationale=f"Reply to a {doc.source or 'channel'} review sent through {conn.provider}")
	return {"review": doc.name, "sent": True}


# ---------------------------------------------------------------------------
# Endpoints: guest messages
# ---------------------------------------------------------------------------

@frappe.whitelist()
@require_perm("OTA Message", "read")
def message_threads(property: str) -> list[dict]:
	"""One row per stay with channel messages: guest, channel, the last
	message and when. Messages not yet linked to a stay are grouped by thread."""
	rows = frappe.get_all("OTA Message", filters={"property": property},
	                      fields=["reservation", "thread_id", "direction", "content", "sent_at", "guest"],
	                      order_by="sent_at desc", limit=1000)
	out, seen = [], set()
	for r in rows:
		key = r.reservation or r.thread_id
		if not key or key in seen:
			continue
		seen.add(key)
		res = frappe.db.get_value("Reservation", r.reservation, ["guest_name", "channel", "check_in_date"],
		                          as_dict=True) if r.reservation else None
		out.append({"reservation": r.reservation, "thread_id": None if r.reservation else r.thread_id,
		            "guest_name": (res and res.guest_name) or "", "channel": (res and res.channel) or "",
		            "check_in_date": str(res.check_in_date) if res and res.check_in_date else None,
		            "last_message": r.content, "last_direction": r.direction, "last_at": str(r.sent_at)})
	return out


@frappe.whitelist()
@require_perm("OTA Message", "read")
def reservation_messages(reservation: str | None = None, thread_id: str | None = None,
                         property: str | None = None) -> list[dict]:
	"""A stay's channel messages, oldest first (or one unlinked thread's)."""
	if reservation:
		filters = {"reservation": reservation}
	elif thread_id and property:
		filters = {"thread_id": thread_id, "property": property}
	else:
		frappe.throw(_("Give a reservation, or a thread and its property."))
	return [{**r, "sent_at": str(r.sent_at)} for r in frappe.get_all(
		"OTA Message", filters=filters, order_by="sent_at asc, creation asc", limit=500,
		fields=["name", "direction", "sender", "status", "content", "error", "sent_at"])]


@frappe.whitelist(methods=["POST"])
@require_perm("OTA Message", "write")
def send_reservation_message(text: str, reservation: str | None = None, thread_id: str | None = None,
                             property: str | None = None) -> dict:
	"""Send a message to the guest through the channel the booking came
	from (its thread, or the booking when the guest has not written yet)."""
	text = (text or "").strip()
	if not text:
		frappe.throw(_("Nothing to send."))
	if reservation:
		last = frappe.get_all("OTA Message", filters={"reservation": reservation},
		                      fields=["connection", "thread_id", "booking_id", "guest", "property"],
		                      order_by="sent_at desc", limit=1)
	elif thread_id and property:
		last = frappe.get_all("OTA Message", filters={"thread_id": thread_id, "property": property},
		                      fields=["connection", "thread_id", "booking_id", "guest", "property"], limit=1)
	else:
		frappe.throw(_("Give a reservation, or a thread and its property."))
	if not last:
		frappe.throw(_("This stay has no channel conversation yet: the guest's channel manager has not "
		               "sent one, or the booking did not come through a channel manager that supports messages."))
	last = last[0]
	conn = _connection(last.connection, "messages")
	row = frappe.get_doc({"doctype": "OTA Message", "property": last.property, "connection": conn.name,
	                      "reservation": reservation, "guest": last.guest, "direction": "Outbound",
	                      "sender": "property", "status": "Sent", "sent_at": now_datetime(),
	                      "content": text, "thread_id": last.thread_id, "booking_id": last.booking_id})
	try:
		sent = provider_for(conn.provider).send_message(conn, text, thread_id=last.thread_id,
		                                                booking_id=last.booking_id)
		row.external_id = sent.get("external_id") or None
		row.thread_id = sent.get("thread_id") or row.thread_id
	except Exception as exc:
		row.status, row.error = "Failed", str(getattr(exc, "detail", "") or exc)[:200]
	row.insert(ignore_permissions=True)
	if row.status == "Failed":
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- keep the failed message on the thread past the error
		frappe.throw(_("The channel did not take the message: {0}").format(row.error))
	# what was written stays on the conversation
	log_row("guest_message_sent", *(("Reservation", reservation) if reservation else ("OTA Message", row.name)),
	        row.property, f"Message sent to the guest of booking {row.booking_id or reservation}")
	return {"message": row.name, "sent": True}
