"""Guest reviews and OTA guest messages (#537), read and answered through the
channel manager.

Reviews (Guest Review) and messages (OTA Message) come in two ways: the
connection's webhook (kamra.channel_manager.webhook routes `message`,
`inquiry` and `review` events here) and a pull every 15 minutes, so a lost
webhook loses nothing. Each is linked to the stay by the OTA's booking
reference (Reservation.ota_ref).

Staff answer from Kamra and the answer goes back through the channel manager.
A review reply starts as a draft built from templates (draft_reply): it is
never sent until a person sends it with send_review_reply, and the Kamra
Agent cannot send one at all.

An adapter takes part by implementing fetch_reviews / reply_review /
fetch_threads / fetch_thread / fetch_messages / fetch_attachment /
send_message / booking_reference / parse_inbox_webhook
(kamra.channels.channex). The others answer "not supported".
"""

from __future__ import annotations

import json
import re

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_datetime, getdate, now_datetime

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


def _webhook_key(connection: str) -> str:
	return f"kamra:ota_inbox_webhook:{connection}"


def _pulled_key(connection: str) -> str:
	return f"kamra:ota_inbox_pulled:{connection}"


def _ring(property: str, subject: str, *, reservation: str | None = None, doctype: str | None = None,
          name: str | None = None, tab: str | None = None) -> None:
	"""A line in the bell that opens the conversation, or the reviews."""
	from kamra.notifications import record
	query = f"?tab={tab}" if tab else f"?stay={reservation}" if reservation else ""
	record(property, "front-desk", subject, doctype=doctype, name=name, route="/channel-inbox" + query)


@frappe.whitelist()
@require_perm("OTA Message", "read")
def inbox_support(property: str) -> list[dict]:
	"""Per channel-manager connection: whether its reviews and messages reach
	Kamra, and the last error reading them (a 403 from Channex means the
	Messages & Reviews app is not on the property)."""
	out = []
	for c in frappe.get_all("Channel Manager Connection", filters={"property": property},
	                        fields=["name", "provider", "active"]):
		err = frappe.cache.get_value(_error_key(c.name))
		out.append({"connection": c.name, "provider": c.provider, "active": c.active,
		            "reviews": _supports(c.provider, "reviews"),
		            "messages": _supports(c.provider, "messages"),
		            "error": _staff_error(err) if err else err})
	return out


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
	refused = r.get("reply_error") and doc.reply_status != "Failed"
	if r.get("reply_error"):
		doc.draft = doc.draft or doc.reply or r.get("reply")
		doc.reply_status, doc.reply_error = "Failed", _staff_error(r["reply_error"])
	elif r.get("replied") and r.get("reply"):
		doc.reply, doc.reply_status, doc.reply_error = r["reply"], "Replied", None
	doc.save(ignore_permissions=True)
	who = doc.guest_name or "a guest"
	if refused:
		_ring(conn.property, f"Review reply refused by {doc.source or 'the channel'} - {who}",
		      doctype=doc.doctype, name=doc.name, tab="reviews")
	# not the back catalogue a first read brings in
	elif not name and doc.received_at and get_datetime(doc.received_at) > add_days(now_datetime(), -2):
		_ring(conn.property, f"New review from {who} ({doc.source or 'channel'})",
		      doctype=doc.doctype, name=doc.name, tab="reviews")
	return doc.name


def _update_unlinked(conn, thread_id: str, values: dict, **filters) -> None:
	"""Set values on the conversation's messages that have no stay yet."""
	frappe.db.set_value("OTA Message", {"connection": conn.name, "thread_id": thread_id,
	                                    "reservation": ("is", "not set"), **filters}, values)


def _known_thread(conn, provider, thread_id: str | None) -> dict:
	"""Guest, site and booking of a conversation: from a message already
	stored, else asked from the provider (its webhook does not carry them)."""
	if not thread_id:
		return {}
	row = frappe.db.get_value("OTA Message", {"connection": conn.name, "thread_id": thread_id,
	                                          "guest_name": ("is", "set")},
	                          ["guest_name", "channel", "booking_id"], as_dict=True)
	if row:
		return row
	try:
		return provider.fetch_thread(conn, thread_id)
	except Exception:
		frappe.log_error(title=f"OTA conversation lookup failed: {conn.name} / {thread_id}")
		return {}


def _link_thread(conn, provider, thread_id: str, booking_id: str) -> None:
	"""The conversation got a booking: its earlier messages go to the stay.
	When the booking is not in Kamra yet, the pull tries again (_catch_up)."""
	if not frappe.db.exists("OTA Message", {"connection": conn.name, "thread_id": thread_id,
	                                        "reservation": ("is", "not set")}):
		return
	reservation, guest = _stay_for_booking(conn, provider, booking_id)
	if reservation:
		_update_unlinked(conn, thread_id, {"reservation": reservation, "guest": guest, "booking_id": booking_id})
	else:
		_update_unlinked(conn, thread_id, {"booking_id": booking_id}, booking_id=("is", "not set"))


def _catch_up(conn, provider, thread: dict, rows: list) -> None:
	"""Bring a conversation's stored messages without a stay (`rows`) up to
	date with the provider's list. A booking Kamra does not find is looked
	up for two days, not on every pull forever."""
	since = add_days(now_datetime(), -2)
	if thread["booking_id"] and any(not r.booking_id or r.modified > since for r in rows):
		_link_thread(conn, provider, thread["thread_id"], thread["booking_id"])
	# stored before Kamra kept the name; not one the privacy clean-up blanked
	if thread["guest_name"] and any(not r.guest_name and r.content not in ("", "[erased]") for r in rows):
		from kamra.channel_manager import canonical_channel
		_update_unlinked(conn, thread["thread_id"], {"guest_name": thread["guest_name"],
		                                             "channel": canonical_channel(thread["channel"])})


def _staff_error(value) -> str:
	"""The title of a Channex error, for the inbox and stored failure reasons."""
	from kamra.channels.channex import human_error
	return human_error(value)[:200]


def _is_enquiry(m: dict) -> bool:
	"""An Airbnb enquiry notice: the site's system message, or the inquiry webhook."""
	return (m.get("sender") or "").lower() == "system" and (
		(m.get("content") or "").strip().lower() == "inquiry" or bool(m.get("details")))


def _stored_enquiry(conn, thread_id: str | None):
	if not thread_id:
		return None
	for row in frappe.get_all("OTA Message", filters={
			"connection": conn.name, "thread_id": thread_id, "sender": "system"},
			fields=["name", "external_id", "details", "content"]):
		if (row.content or "").strip().lower() == "inquiry" or row.details:
			return row
	return None


def store_message(conn, m: dict, provider=None, thread: dict | None = None) -> str | None:
	"""Insert one normalized message once (by its provider id); its name.
	`thread` is its conversation, when the caller has it."""
	if not m.get("external_id") or frappe.db.exists(
			"OTA Message", {"connection": conn.name, "external_id": m["external_id"]}):
		return None
	# the inquiry webhook and the system message are the same enquiry
	if _is_enquiry(m):
		known = _stored_enquiry(conn, m.get("thread_id"))
		if known:
			updates = {}
			if str(known.external_id or "").startswith("inquiry:") and not str(m["external_id"]).startswith("inquiry:"):
				updates["external_id"] = m["external_id"]
			if m.get("details") and not known.details:
				updates["details"] = json.dumps(m["details"], ensure_ascii=False)
			if updates:
				frappe.db.set_value("OTA Message", known.name, updates)
			return None
	provider = provider or provider_for(conn.provider)
	tid, booking = m.get("thread_id"), m.get("booking_id")
	reservation, guest = _stay_for_booking(conn, provider, booking)
	if not reservation:
		thread = thread or _known_thread(conn, provider, tid)
		if thread.get("booking_id") and thread["booking_id"] != booking:
			booking = thread["booking_id"]
			reservation, guest = _stay_for_booking(conn, provider, booking)
	if reservation and tid:  # what the guest wrote before booking joins the stay
		_update_unlinked(conn, tid, {"reservation": reservation, "guest": guest, "booking_id": booking})
	thread = thread or {}
	# property is our own send (Channex returns those as sender "property").
	# guest, system (enquiry) and agent (Airbnb Support) are inbound.
	sender = (m.get("sender") or "guest").lower()
	inbound = sender != "property"
	from kamra.channel_manager import canonical_channel
	row = frappe.get_doc({
		"doctype": "OTA Message", "property": conn.property, "connection": conn.name,
		"reservation": reservation, "guest": guest,
		"direction": "Inbound" if inbound else "Outbound",
		"sender": sender, "status": "Received" if inbound else "Sent",
		"sent_at": _when(m.get("sent_at")), "content": m.get("content") or "",
		"attachments": json.dumps(m["attachments"]) if m.get("attachments") else None,
		"details": json.dumps(m["details"], ensure_ascii=False) if m.get("details") else None,
		"guest_name": m.get("guest_name") or thread.get("guest_name"),
		"channel": canonical_channel(thread.get("channel")),
		"external_id": m["external_id"], "thread_id": m.get("thread_id"),
		"booking_id": booking,
	}).insert(ignore_permissions=True)
	if inbound and get_datetime(row.sent_at) > add_days(now_datetime(), -1):
		if sender == "agent":
			who = "Airbnb Support"
		else:
			who = row.guest_name or (guest and frappe.db.get_value("Guest", guest, "full_name")) or "a guest"
		_ring(conn.property, f"New message from {who}" + (f" ({row.channel})" if row.channel else ""),
		      reservation=reservation, doctype=row.doctype, name=row.name)
	return row.name


def _message_refused(conn, item: dict) -> None:
	"""The channel accepted our message and the booking site then refused it."""
	row = frappe.db.get_value("OTA Message", {"connection": conn.name, "external_id": item["external_id"],
	                                          "direction": "Outbound", "status": ("!=", "Failed")},
	                          ["name", "reservation", "booking_id"], as_dict=True)
	if not row:
		return
	frappe.db.set_value("OTA Message", row.name, {
		"status": "Failed", "error": _staff_error(item["error"]) or "The booking site did not take the message."})
	_ring(conn.property, f"Message to the guest was not delivered ({row.reservation or row.booking_id or row.name})",
	      reservation=row.reservation, doctype="OTA Message", name=row.name)


# ---------------------------------------------------------------------------
# Pull (every 15 minutes) and webhook
# ---------------------------------------------------------------------------

def pull_all_inbox() -> None:
	"""Scheduler: queue one read per channel-manager account that has an inbox.
	A connection without the paid Messages & Reviews app is tried once a day,
	and one whose webhook is delivering is checked hourly, not every 15
	minutes."""
	from frappe.utils.password import get_decrypted_password

	accounts: dict = {}
	for c in frappe.get_all("Channel Manager Connection", filters={"active": 1},
	                        fields=["name", "provider", "endpoint"]):
		if frappe.cache.get_value(_no_app_key(c.name)):
			continue
		if _supports(c.provider, "reviews") or _supports(c.provider, "messages"):
			key = get_decrypted_password("Channel Manager Connection", c.name, "api_key",
			                             raise_exception=False)
			accounts.setdefault((c.provider, c.endpoint, key), []).append(c.name)
	for names in accounts.values():
		if all(frappe.cache.get_value(_webhook_key(n)) and frappe.cache.get_value(_pulled_key(n))
		       for n in names):
			continue
		frappe.enqueue("kamra.guest_inbox.pull_account", queue="long", connections=names,
		               job_id=f"ota_inbox::{names[0]}", deduplicate=True)


def pull_account(connections: list[str]) -> None:
	"""The connections that share one API key: the provider's account-wide
	lists are read once and sorted out per property."""
	frappe.flags.channel_lists = {}
	try:
		for name in connections:
			pull_inbox(name)
	finally:
		frappe.flags.channel_lists = None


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
				   WHERE connection = %s AND thread_id IS NOT NULL
				     AND external_id IS NOT NULL AND external_id != '' GROUP BY thread_id""", connection)}
			unlinked = {}
			for r in frappe.get_all("OTA Message", filters={"connection": connection, "thread_id": ("is", "set"),
			                                                "reservation": ("is", "not set")},
			                        fields=["thread_id", "booking_id", "guest_name", "content", "modified"]):
				unlinked.setdefault(r.thread_id, []).append(r)
			for thread in provider.fetch_threads(conn):
				tid = thread["thread_id"]
				if tid in unlinked:
					_catch_up(conn, provider, thread, unlinked[tid])
				if thread["count"] is not None and cint(thread["count"]) <= known.get(tid, 0):
					continue  # nothing new in it
				for m in provider.fetch_messages(conn, thread):
					counts["messages"] += bool(store_message(conn, m, provider, thread))
	except Exception as exc:
		status = getattr(exc, "status", None)
		if status == 403:
			# a normal state for a paid add-on: the screen shows it, the Error Log does not
			error = _("The Messages & Reviews app is not enabled for this property on Channex.")
			frappe.cache.set_value(_no_app_key(connection), 1, expires_in_sec=24 * 3600)
		else:
			error = _staff_error(getattr(exc, "detail", "") or exc)
			frappe.log_error(title=f"OTA inbox pull failed: {connection}")
	frappe.cache.set_value(_error_key(connection), error)
	frappe.cache.set_value(_pulled_key(connection), 1, expires_in_sec=55 * 60)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- background worker keeps what it stored before an error
	return {**counts, "error": error}


def route_webhook(conn, provider, payload) -> bool:
	"""channel_manager.webhook: True when the payload is a review or message
	event, queued for apply_inbox_event (it may look the booking up)."""
	if not hasattr(provider, "parse_inbox_webhook") or not provider.parse_inbox_webhook(conn, payload):
		return False
	# it only comes with the app: stop waiting a day after a 403
	frappe.cache.delete_value(_no_app_key(conn.name))
	frappe.cache.set_value(_webhook_key(conn.name), 1, expires_in_sec=24 * 3600)
	frappe.enqueue("kamra.guest_inbox.apply_inbox_event", queue="short",
	               enqueue_after_commit=True, connection=conn.name, payload=payload)
	return True


def apply_inbox_event(connection: str, payload: dict) -> None:
	conn = frappe.get_doc("Channel Manager Connection", connection)
	provider = provider_for(conn.provider)
	parsed = provider.parse_inbox_webhook(conn, payload)
	if parsed:
		kind, item = parsed
		if kind == "thread":
			return _link_thread(conn, provider, item["thread_id"], item["booking_id"])
		if kind == "failed":
			return _message_refused(conn, item)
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
	return [{**r, "reply_error": _staff_error(r.reply_error) if r.reply_error else r.reply_error}
	        for r in frappe.get_all("Guest Review", filters=filters, fields=REVIEW_FIELDS,
	                                order_by="received_at desc", limit=min(cint(limit) or 100, 500))]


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
		            "reply_error": _staff_error(getattr(exc, "detail", "") or exc)})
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
def message_threads(property: str | None = None, all_properties: int = 0) -> list[dict]:
	"""One row per stay with channel messages: guest, channel, the last
	message and when. Messages not yet linked to a stay are grouped by thread.
	all_properties=1 lists every property the user may see."""
	if cint(all_properties):
		from kamra.authz import restricted_properties
		allowed = restricted_properties()
		filters = {} if allowed is None else {"property": ("in", list(allowed) or [""])}
	elif property:
		filters = {"property": property}
	else:
		frappe.throw(_("Give a property."))
	rows = frappe.get_all("OTA Message", filters=filters,
	                      fields=["property", "reservation", "thread_id", "direction", "sender", "content",
	                              "sent_at", "guest_name", "channel", "attachments"],
	                      order_by="sent_at desc", limit=1000)
	# our own answers carry no name: take it from any message of the conversation
	who = {r.thread_id: r for r in rows if r.guest_name}
	out, seen = [], set()
	for r in rows:
		key = r.reservation or r.thread_id
		if not key or key in seen:
			continue
		seen.add(key)
		res = frappe.db.get_value("Reservation", r.reservation, ["guest_name", "channel", "check_in_date"],
		                          as_dict=True) if r.reservation else None
		known = who.get(r.thread_id) or {}
		out.append({"property": r.property, "reservation": r.reservation, "thread_id": None if r.reservation else r.thread_id,
		            "guest_name": (res and res.guest_name) or known.get("guest_name") or "",
		            "channel": (res and res.channel) or known.get("channel") or "",
		            "check_in_date": str(res.check_in_date) if res and res.check_in_date else None,
		            "last_message": r.content, "last_direction": r.direction, "last_at": str(r.sent_at),
		            "last_sender": r.sender, "has_attachment": bool(r.attachments)})
	return out


def _first_message_route(reservation: str) -> dict | None:
	"""Where a first message to this stay's guest would go: the channel booking
	id kept when the booking arrived, and a connection that carries messages."""
	res = frappe.db.get_value("Reservation", reservation,
	                          ["property", "guest", "guest_name", "channel", "check_in_date",
	                           "channel_booking_id"], as_dict=True)
	if not res or not res.channel_booking_id:
		return None
	# ponytail: a property with two message-capable connections takes the first;
	# keep the connection on the stay if a hotel ever runs two
	for c in frappe.get_all("Channel Manager Connection", filters={"property": res.property, "active": 1},
	                        fields=["name", "provider"], order_by="creation"):
		if _supports(c.provider, "messages"):
			return {**res, "connection": c.name, "booking_id": res.channel_booking_id, "thread_id": None}
	return None


@frappe.whitelist()
@require_perm("OTA Message", "read")
def conversation(reservation: str) -> dict | None:
	"""The conversation row of a stay, also before anyone has written; None
	when the stay has no channel to write to."""
	res = frappe.db.get_value("Reservation", reservation,
	                          ["property", "guest_name", "channel", "check_in_date"], as_dict=True)
	if not res or not (frappe.db.exists("OTA Message", {"reservation": reservation})
	                   or _first_message_route(reservation)):
		return None
	return {"property": res.property, "reservation": reservation, "thread_id": None,
	        "guest_name": res.guest_name or "", "channel": res.channel or "",
	        "check_in_date": str(res.check_in_date), "last_message": "", "last_direction": "Outbound",
	        "last_at": "", "last_sender": None, "has_attachment": False}


@frappe.whitelist()
@require_perm("OTA Message", "read")
def reservation_messages(reservation: str | None = None, thread_id: str | None = None,
                         property: str | None = None) -> list[dict]:
	"""A stay's channel messages, oldest first (or one unlinked thread's).
	`attachments` is how many files a message has (message_attachment reads
	them); `details` is what an enquiry asks for (dates, guests, payout); a
	message whose sender is `system` comes from the site, not from a person;
	`agent` is Airbnb Support, not a reply from this hotel."""
	if reservation:
		filters = {"reservation": reservation}
	elif thread_id and property:
		filters = {"thread_id": thread_id, "property": property}
	else:
		frappe.throw(_("Give a reservation, or a thread and its property."))
	return [{**r, "sent_at": str(r.sent_at), "attachments": len(json.loads(r.attachments or "[]")),
	         "details": json.loads(r.details or "null"),
	         "error": _staff_error(r.error) if r.error else r.error} for r in frappe.get_all(
		"OTA Message", filters=filters, order_by="sent_at asc, creation asc", limit=500,
		fields=["name", "direction", "sender", "status", "content", "error", "sent_at",
		        "attachments", "details"])]


# shown in the page; anything else is only ever offered as a download
_IMAGES = {"image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp"}


@frappe.whitelist(methods=["GET"])
@require_perm("OTA Message", "read", scope={"message": "OTA Message"})
def message_attachment(message: str, n: int = 0) -> None:
	"""One file of a channel message (n counts from 0), read from the channel
	manager when it is opened. Kamra keeps the link, not a copy."""
	doc = frappe.get_doc("OTA Message", message)
	links = json.loads(doc.attachments or "[]")
	if not 0 <= cint(n) < len(links):
		frappe.throw(_("This message has no such attachment."), frappe.DoesNotExistError)
	conn = _connection(doc.connection, "messages")
	try:
		data, kind = provider_for(conn.provider).fetch_attachment(conn, links[cint(n)])
	except Exception as exc:
		frappe.throw(_("The attachment could not be read from the channel: {0}").format(
			_staff_error(getattr(exc, "detail", "") or exc)))
	image = _IMAGES.get(kind)
	frappe.response.update({
		"type": "download", "filecontent": data,
		"filename": f"{doc.name}-{cint(n) + 1}" + (f".{image}" if image else ""),
		"content_type": kind if image else "application/octet-stream",
		"display_content_as": "inline" if image else "attachment"})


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
	first = not last and reservation and _first_message_route(reservation)
	if first:
		last = [frappe._dict(first)]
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
		row.status, row.error = "Failed", _staff_error(getattr(exc, "detail", "") or exc)
	row.insert(ignore_permissions=True)
	if row.status == "Failed":
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- keep the failed message on the thread past the error
		frappe.throw(_("The channel did not take the message: {0}").format(row.error))
	# what was written stays on the conversation
	log_row("guest_message_sent", *(("Reservation", reservation) if reservation else ("OTA Message", row.name)),
	        row.property, f"Message sent to the guest of booking {row.booking_id or reservation}")
	return {"message": row.name, "sent": True}
