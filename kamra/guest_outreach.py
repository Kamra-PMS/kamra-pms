"""Post-stay thank-you and win-back (come-back) messages to past guests (#539).

A plain daily automation, like pre-arrival outreach (kamra.prearrival):
- Post-stay: the day after departure (a day late is still sent if a run was
  missed).
- Win-back: `winback_months` after the guest's last stay here, unless they
  are already booked again.

Only guests who agreed to marketing (Guest.marketing_consent) get either;
consent is checked again when a draft is approved. One Guest Outreach row per
guest, kind and stay (a unique key), so running again never sends twice.
The property picks the mode in Settings -> Front Desk: Off, "Draft for
review" (rows wait in the review list on Guests for staff to send or
discard) or "Send". WhatsApp when the connection names the template, else
email. Wording is translated into the property's guest language and differs
for first-time and repeat guests.
"""

import frappe
from frappe import _
from frappe.utils import add_days, add_months, escape_html, getdate, nowdate

from kamra.activity import log_row
from kamra.authz import require_perm

KINDS = ("Post-stay", "Win-back")
TEMPLATE_FIELD = {"Post-stay": "tpl_post_stay", "Win-back": "tpl_winback"}

# (subject, body) by kind and repeat guest; {0} property, {1} guest first name
WORDING = {
	("Post-stay", False): (
		"Thank you for staying at {0}",
		"Thank you for staying with us at {0}. We hope you enjoyed your stay "
		"and would love to welcome you again."),
	("Post-stay", True): (
		"Thank you for coming back to {0}",
		"Thank you for coming back to {0}. It is always a pleasure to have you "
		"with us, and we look forward to your next visit."),
	("Win-back", False): (
		"We would love to see you again at {0}",
		"It has been a while since your stay at {0}. We would love to welcome "
		"you back."),
	("Win-back", True): (
		"We miss you at {0}",
		"It has been a while since your last visit to {0}. You are one of our "
		"returning guests, and we would love to welcome you back soon."),
}


def _tr(text: str, lang: str) -> str:
	return _(text, lang=lang) if lang and lang != "en" else text


def _language(prop) -> str:
	return (prop.get("booking_language") or "en").split("-")[0]


def wording(kind: str, repeat: bool, prop_name: str, lang: str) -> tuple[str, str]:
	subject, body = WORDING[(kind, bool(repeat))]
	return _tr(subject, lang).format(prop_name), _tr(body, lang).format(prop_name)


def run_guest_outreach(today: str | None = None) -> dict:
	"""Daily pass over every property that turned the messages on."""
	from kamra.settings import get_setting
	today = today or nowdate()
	made = 0
	for prop in frappe.get_all("Property", filters={"disabled": 0}, pluck="name"):
		mode = get_setting(prop, "guest_outreach")
		if mode not in ("Draft for review", "Send"):
			continue
		months = int(get_setting(prop, "winback_months") or 6)
		for kind, rows in (("Post-stay", _post_stay_due(prop, today)),
		                   ("Win-back", _winback_due(prop, today, months))):
			for row in rows:
				try:
					if queue(prop, kind, row, send=mode == "Send"):
						made += 1
				except Exception:
					frappe.log_error(f"Guest outreach failed for {row.guest}", "Guest outreach")
	return {"processed": made}


def _post_stay_due(prop: str, today: str) -> list:
	# ponytail: two-day window so a missed run still thanks the guest; the
	# unique key stops a second message
	return frappe.db.sql(
		"""SELECT guest, MAX(name) AS reservation, MAX(check_out_date) AS stay_date
		   FROM `tabReservation`
		   WHERE property = %s AND status = 'Checked Out'
		     AND check_out_date BETWEEN %s AND %s AND IFNULL(guest, '') != ''
		   GROUP BY guest""",
		(prop, add_days(today, -2), add_days(today, -1)), as_dict=True)


def _winback_due(prop: str, today: str, months: int) -> list:
	cutoff = add_months(getdate(today), -months)
	return frappe.db.sql(
		"""SELECT r.guest, MAX(r.name) AS reservation, MAX(r.check_out_date) AS stay_date
		   FROM `tabReservation` r
		   WHERE r.property = %(p)s AND r.status = 'Checked Out'
		     AND IFNULL(r.guest, '') != ''
		     AND NOT EXISTS (SELECT 1 FROM `tabReservation` n
		                     WHERE n.guest = r.guest AND n.property = r.property
		                       AND n.status IN ('Confirmed', 'Checked In'))
		   GROUP BY r.guest
		   HAVING MAX(r.check_out_date) BETWEEN %(lo)s AND %(hi)s""",
		{"p": prop, "lo": add_days(cutoff, -7), "hi": cutoff}, as_dict=True)


def _stays(prop: str, guest: str) -> int:
	return frappe.db.count("Reservation", {"property": prop, "guest": guest,
	                                       "status": "Checked Out"})


def queue(prop: str, kind: str, row, send: bool) -> str | None:
	"""Make the one Guest Outreach row for this guest, kind and stay, and
	send it in Send mode. None when it exists already, the guest has not
	agreed to marketing, or there is nothing to reach them on."""
	key = f"{kind}:{row.guest}:{row.stay_date}"
	if frappe.db.exists("Guest Outreach", {"dedupe_key": key}):
		return None
	g = frappe.db.get_value("Guest", row.guest,
	                        ["first_name", "full_name", "phone", "email",
	                         "marketing_consent", "blacklisted"], as_dict=True)
	if not g or not g.marketing_consent or g.blacklisted:
		return None
	channel, recipient = _channel(prop, kind, g)
	if not channel:
		return None
	p = frappe.db.get_value("Property", prop, ["property_name", "booking_language"],
	                        as_dict=True)
	lang = _language(p)
	# the stay this is about counts: two stays here make a repeat guest
	repeat = _stays(prop, row.guest) > 1
	subject, message = wording(kind, repeat, p.property_name or prop, lang)
	doc = frappe.get_doc({
		"doctype": "Guest Outreach", "property": prop, "guest": row.guest,
		"reservation": row.reservation, "kind": kind, "repeat_guest": int(repeat),
		"status": "Draft", "channel": channel, "recipient": recipient,
		"language": lang, "dedupe_key": key, "subject": subject, "message": message,
	})
	try:
		doc.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		return None  # a parallel run made it first
	if send:
		deliver(doc)
	return doc.name


def _channel(prop: str, kind: str, g) -> tuple[str | None, str | None]:
	from kamra.whatsapp import _conn
	conn = _conn(prop) if g.phone else None
	if conn and conn.get(TEMPLATE_FIELD[kind]):
		return "WhatsApp", g.phone
	if g.email:
		return "Email", g.email
	return None, None


def deliver(doc) -> bool:
	"""Send one outreach row and record the outcome. Refused (Failed) when
	the guest withdrew consent after it was drafted."""
	from frappe.utils import now_datetime
	ok, error = False, None
	if not frappe.db.get_value("Guest", doc.guest, "marketing_consent"):
		error = "no_marketing_consent"
	elif doc.channel == "WhatsApp":
		from kamra.whatsapp import _conn, send_template
		conn = _conn(doc.property)
		tpl = conn and conn.get(TEMPLATE_FIELD[doc.kind])
		if not tpl:
			error = "no_template_configured"
		else:
			first = frappe.db.get_value("Guest", doc.guest, "first_name") or ""
			name = frappe.db.get_value("Property", doc.property, "property_name")
			out = send_template(doc.property, doc.recipient, tpl,
			                    [first, name or doc.property, doc.message],
			                    guest=doc.guest, reservation=doc.reservation,
			                    lang=doc.language, marketing=True)
			ok, error = bool(out.get("sent")), out.get("reason") or out.get("detail")
	else:
		ok, error = _email(doc), None
		if not ok:
			error = "email_failed"
	doc.status = "Sent" if ok else "Failed"
	doc.sent_at = now_datetime() if ok else None
	doc.error = None if ok else str(error or "")[:500]
	doc.save(ignore_permissions=True)
	return ok


def _email(doc) -> bool:
	lang = doc.language or "en"
	p = frappe.db.get_value("Property", doc.property, ["property_name", "email"], as_dict=True)
	name = p.property_name or doc.property
	first = frappe.db.get_value("Guest", doc.guest, "first_name") or ""
	paras = [_tr("Hello {0},", lang).format(first), doc.message, name,
	         _tr("You get this because you agreed to hear from {0}. Reply to "
	             "this email to stop.", lang).format(name)]
	try:
		frappe.sendmail(
			recipients=[doc.recipient], subject=doc.subject, reply_to=p.email or None,
			message=f'<div dir="{"rtl" if lang == "ar" else "ltr"}">'
			        + "".join(f"<p>{escape_html(x)}</p>" for x in paras) + "</div>",
			reference_doctype="Guest Outreach", reference_name=doc.name)
		return True
	except Exception:
		frappe.log_error(f"Guest outreach email failed for {doc.name}", "Guest outreach")
		return False


# --------------------------------------------------------------- review list

@frappe.whitelist()
@require_perm("Guest", "handle_guests")
def outreach_drafts(property: str) -> list[dict]:
	"""Messages waiting for staff to send or discard (Draft for review)."""
	rows = frappe.get_all(
		"Guest Outreach",
		filters={"property": property, "status": "Draft"},
		fields=["name", "guest", "kind", "repeat_guest", "channel", "recipient",
		        "subject", "message", "creation"],
		order_by="creation asc", limit=200)
	names = dict(frappe.get_all("Guest", filters={"name": ("in", [r.guest for r in rows])},
	                            fields=["name", "full_name"], as_list=True)) if rows else {}
	for r in rows:
		r.guest_name = names.get(r.guest) or r.guest
	return rows


def _draft(outreach: str):
	doc = frappe.get_doc("Guest Outreach", outreach)
	if doc.status != "Draft":
		frappe.throw(_("This message is no longer a draft."))
	return doc


@frappe.whitelist(methods=["POST"])
@require_perm("Guest", "handle_guests", scope={"outreach": "Guest Outreach"})
def approve_outreach(outreach: str) -> dict:
	"""Staff approve a draft: it is sent now, and who approved is kept."""
	doc = _draft(outreach)
	doc.approved_by = frappe.session.user
	ok = deliver(doc)
	log_row("outreach_approved", doc.doctype, doc.name, doc.get("property"), f"Message to a guest approved: {doc.status}")
	return {"ok": ok, "status": doc.status, "error": doc.error}


@frappe.whitelist(methods=["POST"])
@require_perm("Guest", "handle_guests", scope={"outreach": "Guest Outreach"})
def discard_outreach(outreach: str) -> dict:
	"""Drop a draft. It stays on record, so the guest is not asked again for
	this stay."""
	doc = _draft(outreach)
	doc.status = "Discarded"
	doc.approved_by = frappe.session.user
	doc.save(ignore_permissions=True)
	log_row("outreach_discarded", doc.doctype, doc.name, doc.get("property"), "Message to a guest not sent")
	return {"ok": True, "status": doc.status}
