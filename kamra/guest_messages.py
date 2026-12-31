"""Automatic guest messages through the stay, by email and WhatsApp.

Four messages: the booking confirmation, a pre-arrival message with the self
check-in link, a welcome at check-in, and a thank-you at check-out with the
invoice attached. Each is switched on per property and per channel, and its
subject and text are edited, in Settings -> Front Desk -> Guest messages.

- Confirmation: queued when a booking becomes Confirmed (Reservation).
- Pre-arrival: the 09:00 pass in kamra.prearrival.
- Payment request and its reminder: the 09:00 pass in
  kamra.payments.run_payment_requests, with a link for what is still owed.
- Check-in and check-out: run_stay_messages, every 15 minutes, for stays
  checked in or out in the last day. Check-out waits 10 minutes so the desk
  has closed the bills and the invoice numbers exist.

Each stay, message and channel is sent at most once: a Stay Message row with
a unique key is written before the send, so a second run, a retry or a second
worker stops there. A failed send is recorded and not retried.

These are service messages about a booking, not marketing: a guest who
replied STOP still gets them (see whatsapp._consent_keyword). Who gets them
follows the stay's contact preference: the guest, the booker or both. The
only booker email Kamra keeps is the one typed on the booking page when the
matched profile had none (booked_by_email), so most booker-only stays get
WhatsApp only.

WhatsApp on Meta's Cloud API may only start a chat with an approved template,
so there the template named on the WhatsApp connection is sent with fixed
arguments; the property's own text goes by email and by other WhatsApp
providers (a gateway that takes free text).
"""

import re

import frappe
from frappe.utils import add_to_date, escape_html, get_url, now_datetime, validate_email_address

from kamra.settings import get_setting

CHANNELS = ("Email", "WhatsApp")
# event -> the settings key part: msg_<part>_email, msg_<part>_subject, ...
EVENTS = {"Confirmation": "confirmation", "Pre-arrival": "prearrival",
          "Check-in": "checkin", "Check-out": "checkout",
          # the reminder is the same message, sent once more
          "Payment request": "payreq", "Payment reminder": "payreq"}
PAYMENT_EVENTS = ("Payment request", "Payment reminder")
# event -> the Meta template field on Channel Provider Connection
META_TEMPLATE = {"Confirmation": "tpl_booking_confirmation", "Pre-arrival": "tpl_precheckin",
                 "Check-in": "tpl_checkin_welcome", "Check-out": "tpl_checkout_thanks",
                 "Payment request": "tpl_payment_request",
                 "Payment reminder": "tpl_payment_request"}


def _switch(event: str, channel: str) -> str:
	# the pre-arrival WhatsApp switch predates this module
	if event == "Pre-arrival" and channel == "WhatsApp":
		return "auto_send_checkin_links"
	return f"msg_{EVENTS[event]}_{channel.lower()}"


def channels(prop: str, event: str) -> list[str]:
	"""The channels this message goes on at this property: switched on, and
	something to send with (for WhatsApp, a connected line; on Meta, the
	template named too)."""
	out = []
	for ch in CHANNELS:
		if not int(get_setting(prop, _switch(event, ch)) or 0):
			continue
		if ch == "Email":
			from kamra.booking_requests import _email_ready
			if not _email_ready():
				continue
		if ch == "WhatsApp":
			from kamra.whatsapp import _conn
			conn = _conn(prop)
			if conn and not conn.get(META_TEMPLATE[event]):
				continue
			if not conn and not frappe.db.exists(
					"Channel Provider Connection",
					{"property": prop, "channel": "WhatsApp", "active": 1}):
				continue
		out.append(ch)
	return out


def queue_confirmation(res) -> None:
	"""Called when a booking becomes Confirmed. Enqueued so a booking never
	waits on SMTP or Meta; nothing at all when no channel is on."""
	if channels(res.property, "Confirmation"):
		frappe.enqueue("kamra.guest_messages.send_event", reservation=res.name,
		               event="Confirmation", queue="short", enqueue_after_commit=True)


def send_event(reservation: str, event: str) -> dict:
	res = frappe.get_doc("Reservation", reservation)
	return {ch: send(res, event, ch) for ch in channels(res.property, event)}


def run_stay_messages() -> dict:
	"""Every 15 minutes: welcome guests checked in, and thank guests checked
	out, in the last day."""
	now = now_datetime()
	since = add_to_date(now, days=-1)
	sent = 0
	for prop in frappe.get_all("Property", filters={"disabled": 0}, pluck="name"):
		# ponytail: 10 minutes for the desk to close the bills after check-out;
		# a bill closed later goes without its invoice
		for event, status, field, until in (
				("Check-in", "Checked In", "actual_check_in", now),
				("Check-out", "Checked Out", "actual_check_out", add_to_date(now, minutes=-10))):
			chans = channels(prop, event)
			if not chans:
				continue
			for name in frappe.get_all("Reservation", pluck="name", filters={
					"property": prop, "status": status, field: ("between", [since, until])}):
				sent += send_all(name, event, chans)
	return {"processed": sent}


def send_all(reservation: str, event: str, chans: list[str]) -> int:
	"""Send one message on each channel; a failure is logged and does not
	stop the run. Returns how many went out."""
	n = 0
	for ch in chans:
		try:
			res = frappe.get_doc("Reservation", reservation)
			if send(res, event, ch) == "Sent":
				n += 1
		except Exception:
			frappe.log_error(f"{event} {ch} message failed for {reservation}", "Guest messages")
		# the send can't be taken back, so its record must not be either
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- keeps the once-only record of a message that already went out
	return n


def send(res, event: str, channel: str) -> str | None:
	"""Send one message and record it. 'Sent' or 'Failed'; None when it went
	before or there is nobody to send it to."""
	to = recipients(res, channel)
	if not to:
		return None
	key = f"{res.name}:{event}:{channel}"
	if frappe.db.exists("Stay Message", {"dedupe_key": key}):
		return None
	ctx = context(res, event)
	subject, text = render(res.property, event, ctx)
	log = frappe.get_doc({"doctype": "Stay Message", "property": res.property,
	                      "reservation": res.name, "event": event, "channel": channel,
	                      "dedupe_key": key})
	try:
		log.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		return None  # a parallel run has it
	try:
		if channel == "Email":
			ok, error = _email(res, event, to, subject, text), None
		else:
			ok, error = _whatsapp(res, event, to, text, ctx)
	except Exception as exc:
		ok, error = False, str(exc)
	status = "Sent" if ok else "Failed"
	log.db_set({"status": status, "error": None if ok else str(error or "")[:500]})
	return status


def mark_sent(res, event: str, channel: str) -> None:
	"""Record a message as sent by another path (express check-out already
	sent the invoice), so the automatic one does not go twice."""
	key = f"{res.name}:{event}:{channel}"
	if frappe.db.exists("Stay Message", {"dedupe_key": key}):
		return
	try:
		frappe.get_doc({"doctype": "Stay Message", "property": res.property,
		                "reservation": res.name, "event": event, "channel": channel,
		                "dedupe_key": key, "status": "Sent"}).insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		pass  # a parallel run has it


def recipients(res, channel: str) -> list[str]:
	pref = res.get("contact_preference") or "Guest"
	g = frappe.db.get_value("Guest", res.guest, ["phone", "email"], as_dict=True) \
		if res.guest else None
	g = g or frappe._dict()
	if channel == "Email":
		email = (g.email or "").strip() if pref != "Booker" else ""
		# the address typed on the booking page when the profile it matched
		# had none: for this stay only, never stored on the profile
		email = email or (res.get("booked_by_email") or "").strip()
		return [email] if email and validate_email_address(email) else []
	phones = []
	if pref != "Booker" and g.phone:
		phones.append(g.phone)
	if pref != "Guest" and res.get("booked_by_phone"):
		phones.append(res.booked_by_phone)
	return list(dict.fromkeys(phones))


def context(res, event: str) -> dict:
	"""The values for the placeholders."""
	token = res.get("precheckin_token")
	if not token:
		token = frappe.generate_hash(length=32)
		frappe.db.set_value("Reservation", res.name, "precheckin_token", token)
	room = frappe.db.get_value("Room", res.room, "room_number") if res.room else ""
	pay = {}
	if event in PAYMENT_EVENTS:
		from kamra.payments import balance_link
		pay = balance_link(res)
	return {
		**pay,
		"guest_name": res.guest_name or "",
		"property_name": frappe.db.get_value("Property", res.property, "property_name") or res.property,
		"booking_ref": res.name,
		"check_in": str(res.check_in_date or ""),
		"check_out": str(res.check_out_date or ""),
		"room": room or res.room or "",
		"checkin_link": f"{get_url()}/kamra/checkin/{token}",
		"invoice_number": ", ".join(f.invoice_number for f in _invoices(res)) if event == "Check-out" else "",
	}


def render(prop: str, event: str, ctx: dict) -> tuple[str, str]:
	"""The property's subject and text with {placeholders} filled in. An
	unknown placeholder is left as typed."""
	part = EVENTS[event]

	def fill(s):
		return re.sub(r"\{(\w+)\}", lambda m: str(ctx.get(m[1], m[0])), s or "")
	return (fill(get_setting(prop, f"msg_{part}_subject")),
	        fill(get_setting(prop, f"msg_{part}_text")))


def _invoices(res) -> list:
	return frappe.get_all("Folio", filters={"reservation": res.name, "status": "Closed",
	                                        "invoice_number": ("is", "set")},
	                      fields=["name", "invoice_number"], order_by="creation asc")


def _email(res, event: str, to: list[str], subject: str, text: str) -> bool:
	def para(p):
		html = escape_html(p.strip()).replace("\n", "<br>")
		return "<p>" + re.sub(r"(https?://[^\s<]+)", r'<a href="\1">\1</a>', html) + "</p>"
	attachments = None
	if event == "Check-out":
		attachments = [{"fname": f"{f.invoice_number}.html",
		                "fcontent": invoice_html(f.name).encode("utf-8")} for f in _invoices(res)]
	frappe.sendmail(
		recipients=to, subject=subject,
		message='<div dir="auto">' + "".join(para(p) for p in text.split("\n\n") if p.strip()) + "</div>",
		reply_to=frappe.db.get_value("Property", res.property, "email") or None,
		reference_doctype="Reservation", reference_name=res.name,
		attachments=attachments or None)
	return True


def _whatsapp(res, event: str, to: list[str], text: str, ctx: dict) -> tuple[bool, str | None]:
	from kamra import whatsapp
	conn = whatsapp._conn(res.property)
	outs = []
	for phone in to:
		if not conn:  # a gateway takes the property's own text
			from kamra.agents_channels import send_outbound
			outs.append(send_outbound(res.property, "WhatsApp", phone, text) or {})
		elif event == "Confirmation":  # template + the check-in link, as before
			outs.append(whatsapp.notify_booking_confirmed(res.name, phone))
		else:
			args = {"Pre-arrival": [ctx["guest_name"], ctx["checkin_link"]],
			        "Check-in": [ctx["guest_name"], ctx["property_name"], ctx["room"] or "-"],
			        "Check-out": [ctx["guest_name"], ctx["property_name"],
			                      ctx["invoice_number"] or "-"]}.get(event) \
				or [ctx["guest_name"], ctx.get("amount_due", ""), ctx.get("payment_link", "")]
			outs.append(whatsapp.send_template(
				res.property, phone, conn.get(META_TEMPLATE[event]), args,
				guest=res.guest, reservation=res.name))
	ok = any(o.get("sent") for o in outs)
	return ok, None if ok else (outs[0].get("reason") or outs[0].get("detail"))


def invoice_html(folio: str) -> str:
	"""A closed bill as a page to attach: lines, payments and the total."""
	from kamra.credit import _symbol
	from kamra.custom_reports import _page_html, _table_html
	from kamra.localization import amount_text
	f = frappe.get_doc("Folio", folio)
	sym = _symbol(f.property)

	def money(v):
		return f"{sym}{amount_text(f.property, v)}"
	lines = {"columns": [{"id": i, "label": label} for i, label in (
		("date", "Date"), ("description", "Description"), ("amount", "Amount"),
		("tax", "Tax"), ("total", "Total"))],
		"rows": [{"date": str(c.posting_date), "description": c.description or c.charge_type,
		          "amount": money(c.amount), "tax": money(c.gst_amount),
		          "total": money(c.total)} for c in f.charges]
		+ [{"description": frappe._("Total"), "total": money(f.grand_total)}]}
	paid = {"columns": [{"id": i, "label": label} for i, label in (
		("date", "Date"), ("mode", "Mode"), ("amount", "Amount"))],
		"rows": [{"date": str(p.posting_date), "mode": p.mode, "amount": money(p.amount)}
		         for p in f.payments]}
	p = frappe.db.get_value("Property", f.property, ["property_name", "legal_name", "gstin"],
	                        as_dict=True)
	meta = " · ".join(x for x in (p.legal_name or p.property_name, p.gstin, f.guest_name,
	                              str(f.closed_on or "")[:10]) if x)
	return _page_html(frappe._("Invoice {0}").format(f.invoice_number), meta,
	                  _table_html(lines) + f"<h2>{frappe._('Payments')}</h2>" + _table_html(paid))
