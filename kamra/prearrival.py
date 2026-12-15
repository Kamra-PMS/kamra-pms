"""Pre-arrival self check-in outreach: a plain automation (not an agent).

For properties that switch on the pre-arrival message (Settings -> Front
Desk -> Guest messages, by WhatsApp, email or both), each day this looks at
who is arriving in the next couple of days and hasn't started their self
check-in, and sends them their link - so they reach the desk already
registered and signed. A channel with nothing to send with (no WhatsApp line,
no outgoing email) is skipped, and an arrival is only marked once its link
has really gone out. Each arrival gets it once per channel
(kamra.guest_messages). Staff can always send the link by hand from the
arrivals board too."""

import frappe


def run_prearrival_outreach(horizon_days: int | None = None):
	"""Daily pass across every active property that opted in. Each property
	picks how far ahead to look (Settings -> Front Desk)."""
	from frappe.utils import add_days, nowdate

	from kamra.guest_messages import channels, send_all
	from kamra.settings import get_setting

	today = nowdate()
	sent = 0
	for prop in frappe.get_all("Property", filters={"disabled": 0}, pluck="name"):
		chans = channels(prop, "Pre-arrival")
		if not chans:
			continue
		days = horizon_days if horizon_days is not None else int(
			get_setting(prop, "prearrival_horizon_days"))
		horizon = add_days(today, days)
		arrivals = frappe.get_all(
			"Reservation",
			filters={"property": prop, "status": "Confirmed",
			         "check_in_date": ("between", [today, horizon]),
			         "precheckin_status": ("not in", ["Submitted", "Verified"]),
			         "precheckin_link_sent": ("is", "not set")},
			pluck="name")
		for r in arrivals:
			if send_all(r, "Pre-arrival", chans):
				frappe.db.set_value("Reservation", r, "precheckin_link_sent",
				                    frappe.utils.now_datetime())
				sent += 1
	return {"processed": sent}
