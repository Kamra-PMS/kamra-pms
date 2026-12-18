"""Guest email inbox: the hotel's own mailbox (reservations@...) in the
Guest inbox, next to the channel messages (the email channel of Chatwoot,
on Frappe's own mail).

A hotel admin connects the mailbox in Settings -> Email inbox. That makes
(or adopts) one Frappe Email Account for the property, linked by the
Property Setting `guest_email_account`. Frappe fetches it over IMAP and
stores each email as a Communication; link_inbound ties a received one to
the guest (Guest.email) and the stay: the in-house one, else the next
upcoming, else the latest past one at that property. A reply in a thread
keeps the stay of the email it answers (Frappe's in_reply_to threading).
Unknown senders still show, one conversation per address.

Staff reply from Kamra; the reply is a sent Communication through the same
account, so it goes out from the hotel's own address.

Guest email is untrusted: only plain text leaves here (the SPA renders it
as text), and attachments are not shown in v1.
"""

from __future__ import annotations

import json
import re

import frappe
from frappe import _
from frappe.core.utils import html_to_plain_text
from frappe.utils import cint, escape_html, getdate, nowdate, parse_addr, validate_email_address

from kamra.authz import IT_ADMIN, require_perm
from kamra.settings import clear_cache, read_kv, write_kv

KEY = "guest_email_account"


def account_of(property: str | None) -> str | None:
	"""The property's guest mailbox (an Email Account name), if connected."""
	name = read_kv(property, KEY) if property else None
	return name if name and frappe.db.exists("Email Account", name) else None


def property_of(account: str | None) -> str | None:
	"""The property whose guest mailbox `account` is."""
	if not account:
		return None
	rows = frappe.get_all("Property Setting", filters={"setting_key": KEY, "value": json.dumps(account)},
	                      pluck="property", limit=1)
	return rows[0] if rows else None


def _account_doc(property: str):
	name = account_of(property)
	if not name:
		frappe.throw(_("No guest mailbox is connected for this property. A hotel admin connects one in Settings → Email inbox."))
	return frappe.get_doc("Email Account", name)


# ---------------------------------------------------------------------------
# Who wrote: the guest and the stay
# ---------------------------------------------------------------------------

def match_sender(property: str, sender: str | None) -> tuple[str | None, str | None]:
	"""(guest, reservation) for an email address at a property. The stay is
	the in-house one, else the next upcoming, else the latest past one."""
	email = (parse_addr(sender or "")[1] or "").strip()
	if not email:
		return None, None
	guests = frappe.get_all("Guest", filters={"email": email}, pluck="name")
	if not guests:
		return None, None
	stays = frappe.get_all("Reservation", fields=["name", "guest", "status", "check_in_date", "check_out_date"],
	                       filters={"property": property, "guest": ("in", guests),
	                                "status": ("not in", ("Cancelled", "No Show"))})
	today = getdate(nowdate())
	in_house = [s for s in stays if s.status == "Checked In"]
	upcoming = [s for s in stays if s.status != "Checked Out" and s not in in_house
	            and s.check_in_date and getdate(s.check_in_date) >= today]
	if in_house:
		pick = max(in_house, key=lambda s: getdate(s.check_in_date))
	elif upcoming:
		pick = min(upcoming, key=lambda s: getdate(s.check_in_date))
	elif stays:
		pick = max(stays, key=lambda s: getdate(s.check_out_date or s.check_in_date))
	else:
		return guests[0], None
	return pick.guest, pick.name


def link_inbound(doc, method=None):
	"""Communication before_insert: a guest email received in a property
	mailbox gets its guest (timeline link) and stay (reference). One that
	already answers a thread on a stay keeps it."""
	if (doc.sent_or_received != "Received" or doc.communication_medium != "Email"
			or not doc.email_account or doc.reference_doctype not in (None, "", "Communication")):
		return
	property = property_of(doc.email_account)
	if not property:
		return
	guest, reservation = match_sender(property, doc.sender)
	if reservation:
		doc.reference_doctype, doc.reference_name = "Reservation", reservation
	if guest:
		doc.add_link("Guest", guest)


# ---------------------------------------------------------------------------
# Settings: connect, test, disconnect (hotel admins)
# ---------------------------------------------------------------------------

def _status(property: str) -> dict:
	"""The mailbox as the settings page shows it. Never the password."""
	name = account_of(property)
	if not name:
		return {"connected": False}
	a = frappe.db.get_value("Email Account", name, [
		"email_id", "email_server", "incoming_port", "use_ssl", "smtp_server", "smtp_port",
		"enable_incoming", "enable_outgoing", "no_failed"], as_dict=True)
	last = frappe.get_all("Communication", filters={"email_account": name, "sent_or_received": "Received"},
	                      pluck="communication_date", order_by="communication_date desc, creation desc", limit=1)
	err = frappe.get_all("Error Log", filters={"reference_doctype": "Email Account", "reference_name": name},
	                     fields=["error", "creation"], order_by="creation desc", limit=1)
	error = None
	if err and (not last or err[0].creation > last[0]):
		lines = (err[0].error or "").strip().splitlines()
		error = {"message": (lines[-1] if lines else "")[:300], "at": str(err[0].creation)}
	return {"connected": True, "email_id": a.email_id, "imap_host": a.email_server,
	        "imap_port": cint(a.incoming_port) or None, "imap_ssl": bool(a.use_ssl),
	        "smtp_host": a.smtp_server, "smtp_port": cint(a.smtp_port) or None,
	        "enabled": bool(a.enable_incoming), "can_reply": bool(a.enable_outgoing),
	        "failed_attempts": cint(a.no_failed),
	        "last_received_at": str(last[0]) if last else None, "last_error": error}


@frappe.whitelist()
@require_perm("Property", "configure")
def mailbox(property: str) -> dict:
	"""The property's guest mailbox: address, servers, on/off, when mail last
	came in and the last fetch error. The password is never returned."""
	return _status(property)


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def save_mailbox(property: str, email_id: str, imap_host: str, password: str | None = None,
                 imap_port: int = 993, imap_ssl: int = 1, smtp_host: str | None = None,
                 smtp_port: int = 587, enabled: int = 1) -> dict:
	"""Connect (or change) the property's guest mailbox. Frappe tests the IMAP
	and SMTP login on save and refuses one that fails. A blank password keeps
	the stored one; SMTP host blank means the IMAP host."""
	email_id = (email_id or "").strip().lower()
	if not validate_email_address(email_id):
		frappe.throw(_("Enter the mailbox's email address."))
	imap_host = (imap_host or "").strip()
	if not imap_host:
		frappe.throw(_("Enter the IMAP server, e.g. imap.gmail.com."))
	same = frappe.db.get_value("Email Account", {"email_id": email_id})
	owner = property_of(same)
	if same and owner not in (None, property):
		frappe.throw(_("{0} is already the guest mailbox of another property.").format(email_id))
	# a mailbox set up outside Kamra (the site's own sending account, say) is
	# IT's: only IT may turn it into a guest mailbox and change its servers
	if same and owner is None and not set(IT_ADMIN) & set(frappe.get_roles()):
		frappe.throw(_("{0} is already set up on this site. Ask IT to connect it, "
		               "or use another address.").format(email_id), frappe.PermissionError)
	name = account_of(property) or same
	doc = frappe.get_doc("Email Account", name) if name else frappe.new_doc("Email Account")
	if doc.is_new():
		doc.email_account_name = email_id
	smtp_port = cint(smtp_port) or 587
	doc.update({
		"email_id": email_id, "auth_method": "Basic", "awaiting_password": 0,
		"enable_incoming": cint(enabled), "use_imap": 1, "email_server": imap_host,
		"incoming_port": str(cint(imap_port) or 993), "use_ssl": cint(imap_ssl),
		"enable_outgoing": 1, "smtp_server": (smtp_host or "").strip() or imap_host,
		"smtp_port": str(smtp_port), "use_ssl_for_outgoing": int(smtp_port == 465),
		"use_tls": int(smtp_port != 465), "always_use_account_email_id_as_sender": 1,
		# guests live in Guest: no Frappe Contact copy of every sender
		"create_contact": 0,
	})
	if not doc.imap_folder:
		doc.append("imap_folder", {"folder_name": "INBOX"})
	if password:
		doc.password = password
	elif doc.is_new():
		frappe.throw(_("Enter the mailbox password (an app password for Gmail or Microsoft 365)."))
	doc.save(ignore_permissions=True)
	write_kv(property, KEY, doc.name)
	clear_cache(property)
	from kamra.savings import log_action
	log_action("guest_email.connect", "Email Account", doc.name, property,
	           rationale=f"Guest mailbox {email_id} {'on' if cint(enabled) else 'off'}")
	return _status(property)


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def test_mailbox(property: str) -> dict:
	"""Log in to the mailbox's IMAP and SMTP servers now: ok, or the error."""
	doc = _account_doc(property)
	try:
		doc.flags.validate_imap_pop_connection = True
		doc.get_incoming_server(in_receive=False)  # logs in, then out
		doc.validate_smtp_conn()
	except Exception as exc:
		frappe.clear_messages()
		return {"ok": False, "error": html_to_plain_text(str(exc)).strip()[:300] or _("Could not log in.")}
	return {"ok": True, "error": None}


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def disconnect_mailbox(property: str) -> dict:
	"""Stop reading the mailbox for this property. The Email Account is kept
	(with incoming off), since it may also send other mail; emails already
	in Kamra stay."""
	name = account_of(property)
	if name:
		frappe.db.set_value("Email Account", name, "enable_incoming", 0)
		frappe.db.delete("Property Setting", {"property": property, "setting_key": KEY})
		clear_cache(property)
		from kamra.savings import log_action
		log_action("guest_email.disconnect", "Email Account", name, property,
		           rationale="Guest mailbox disconnected")
	return {"connected": False}


# ---------------------------------------------------------------------------
# The guest inbox: threads, messages, reply (whoever answers channel messages)
# ---------------------------------------------------------------------------

FIELDS = ["name", "sender", "sender_full_name", "recipients", "subject", "content", "text_content",
          "sent_or_received", "communication_date", "reference_doctype", "reference_name", "has_attachment"]


def _text(r) -> str:
	"""The email as plain text: never HTML to the browser."""
	return (r.text_content or html_to_plain_text(r.content or "")).strip()


def _preview(r) -> str:
	return re.sub(r"\s+", " ", _text(r))[:160]


def _address(r) -> str:
	"""The guest's side of an email: who sent it, or whom it went to."""
	raw = r.sender if r.sent_or_received == "Received" else (r.recipients or "").split(",")[0]
	return (parse_addr(raw or "")[1] or "").strip().lower()


def _stay(r) -> str | None:
	return r.reference_name if r.reference_doctype == "Reservation" else None


def _thread(account: str, reservation: str | None, address: str | None) -> list:
	"""A conversation, newest first: a stay's emails, or an unlinked address's."""
	if reservation:
		return frappe.get_all("Communication", fields=FIELDS, order_by="communication_date desc, creation desc", limit=500,
		                      filters={"email_account": account, "communication_medium": "Email",
		                               "reference_doctype": "Reservation", "reference_name": reservation})
	address = (address or "").strip().lower()
	if not address:
		frappe.throw(_("Give a reservation, or an email address."))
	rows = frappe.get_all("Communication", fields=FIELDS, order_by="communication_date desc, creation desc", limit=500,
	                      filters={"email_account": account, "communication_medium": "Email"},
	                      or_filters={"sender": address, "recipients": ("like", f"%{address}%")})
	return [r for r in rows if not _stay(r) and _address(r) == address]


@frappe.whitelist()
@require_perm("OTA Message", "read")
def email_threads(property: str) -> list[dict]:
	"""One row per stay (or per unknown sender) with guest email in the
	property's mailbox: guest, subject, the last email as text, and when."""
	account = account_of(property)
	if not account:
		return []
	rows = frappe.get_all("Communication", fields=FIELDS, order_by="communication_date desc, creation desc", limit=1000,
	                      filters={"email_account": account, "communication_medium": "Email"})
	out, seen = [], set()
	for r in rows:
		res, addr = _stay(r), _address(r)
		key = res or addr
		if not key or key in seen:
			continue
		seen.add(key)
		stay = frappe.db.get_value("Reservation", res, ["guest_name", "check_in_date"], as_dict=True) if res else None
		name = (stay and stay.guest_name) or (r.sent_or_received == "Received" and r.sender_full_name) or addr
		out.append({"medium": "Email", "reservation": res, "address": None if res else addr, "thread_id": None,
		            "guest_name": name, "channel": _("Email"), "subject": r.subject or "",
		            "check_in_date": str(stay.check_in_date) if stay and stay.check_in_date else None,
		            "last_message": _preview(r),
		            "last_direction": "Inbound" if r.sent_or_received == "Received" else "Outbound",
		            "last_at": str(r.communication_date)})
	return out


@frappe.whitelist()
@require_perm("OTA Message", "read")
def email_messages(property: str, reservation: str | None = None, address: str | None = None) -> list[dict]:
	"""A conversation's emails, oldest first, as plain text."""
	rows = _thread(_account_doc(property).name, reservation, address)
	return [{"name": r.name, "direction": "Inbound" if r.sent_or_received == "Received" else "Outbound",
	         "sender": r.sender_full_name or r.sender, "subject": r.subject or "", "content": _text(r),
	         "status": r.sent_or_received, "error": None, "has_attachment": bool(r.has_attachment),
	         "sent_at": str(r.communication_date)} for r in reversed(rows)]


@frappe.whitelist(methods=["POST"])
@require_perm("OTA Message", "write")
def send_email_reply(property: str, text: str, reservation: str | None = None,
                     address: str | None = None) -> dict:
	"""Reply to the guest from the property's mailbox. Recorded as a sent
	Communication on the stay (or the address's thread)."""
	text = (text or "").strip()
	if not text:
		frappe.throw(_("Nothing to send."))
	account = _account_doc(property)
	if not account.enable_outgoing:
		frappe.throw(_("This mailbox cannot send. A hotel admin sets its SMTP server in Settings → Email inbox."))
	if reservation and frappe.db.get_value("Reservation", reservation, "property") != property:
		frappe.throw(_("This stay is not at this property."))
	rows = _thread(account.name, reservation, address)
	last_in = next((r for r in rows if r.sent_or_received == "Received"), None)
	to = (last_in and parse_addr(last_in.sender)[1]) or address
	if not to and reservation:
		to = frappe.db.get_value("Guest", frappe.db.get_value("Reservation", reservation, "guest"), "email")
	if not to:
		frappe.throw(_("No email address to reply to."))
	subject = (rows[0].subject if rows else "") or _("Your stay at {0}").format(
		frappe.db.get_value("Property", property, "property_name") or property)
	if not subject.lower().startswith("re:"):
		subject = f"Re: {subject}"
	from frappe.core.doctype.communication.email import make
	out = make(doctype="Reservation" if reservation else None, name=reservation, subject=subject,
	           content=escape_html(text).replace("\n", "<br>"), sender=account.email_id,
	           recipients=to, in_reply_to=last_in.name if last_in else None)
	# send through this mailbox, not whichever account Frappe would match
	comm = frappe.get_doc("Communication", out["name"])
	comm.db_set("email_account", account.name)
	comm.send_email()
	from kamra.savings import log_action
	log_action("guest_email.reply", "Communication", out["name"], property, minutes_saved=2,
	           rationale=f"Email reply to the guest from {account.email_id}")
	return {"message": out["name"], "sent": True}
