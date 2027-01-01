"""Where bookings come from: the list a Hotel Admin keeps in Settings >
Booking sources and the desk picks from in "Booked via".

Two types. An OTA goes on the booking as source "OTA" with the site in
`channel`, as before. A direct source (WhatsApp, Email...) stays a direct
booking: its name goes in `direct_source`, never in `channel`, because a
channel is what makes a booking an OTA's (kamra.no_show.is_ota_booking)."""

from __future__ import annotations

import re

import frappe
from frappe.utils import flt

# "Direct" is the form's own first choice and Walk-in its own button; the
# others are what Kamra writes itself
RESERVED = {"direct", "walkin", "ota", "manual", "aiagent", "pms", "other"}

# A direct source that Kamra already has a word for uses it, so the report
# has one line for the website whether the booking page or the desk made it
_NATIVE = {"website": "Website", "phone": "Phone"}


def site_key(name: str | None) -> str:
	"""One key per name, however it is spelled: "Booking.com" = "bookingcom"."""
	return re.sub(r"[\W_]+", "", (name or "").lower())


def native_source(name: str | None) -> str:
	"""Reservation.source for a direct source ("Direct website" is the website)."""
	return _NATIVE.get(site_key(name).removeprefix("direct"), "Manual")


def booked(row) -> bool:
	"""Does any booking carry this source?"""
	if row.source_type == "OTA":
		return bool(frappe.db.exists("Reservation", {"source": "OTA", "channel": row.source_name}))
	return bool(frappe.db.exists("Reservation", {"direct_source": row.source_name}))


def rows() -> list[dict]:
	return frappe.get_all("Booking Source", fields=["source_name", "source_type", "commission_pct", "ar_account", "disabled",
	                                                "payment_request", "payment_request_pct"],
	                      order_by="source_name asc")


def names(source_type: str) -> list[str]:
	"""What "Booked via" offers of one type. The common OTAs come first."""
	from kamra.channel_manager import OTA_CHANNELS
	order = {n: i for i, n in enumerate(OTA_CHANNELS)}
	shown = [r.source_name for r in rows() if r.source_type == source_type and not r.disabled]
	return sorted(shown, key=lambda n: (order.get(n, len(order)), n.lower()))


def find(name: str | None) -> dict | None:
	key = site_key(name)
	return next((r for r in rows() if site_key(r.source_name) == key), None) if key else None


def split(booked_via: str | None) -> tuple[str | None, str | None]:
	"""`booked_via` as (OTA site, direct source); at most one is set. A name
	that is not in the list is an OTA site, as it was before there was a list."""
	from kamra.channel_manager import canonical_channel
	row = find(booked_via)
	if row and row.source_type == "Direct":
		return None, row.source_name
	return canonical_channel(booked_via), None


def label(res) -> str | None:
	"""The source a person reads in a list or report: WhatsApp, not Manual."""
	if res.get("direct_source") and res.get("source") == "Manual":
		return res.get("direct_source")
	return res.get("source")


def relabel(bookings: list) -> list:
	"""Rows read with `direct_source`: put the name staff picked in `source`."""
	for r in bookings:
		r["source"] = label(r)
	return bookings


def ensure_ota(name: str | None, commission_pct: float = 0) -> None:
	"""A site a booking arrived from joins the list, so staff and reports
	find it there. One that is there already is left as it is, hidden or not."""
	if not name or site_key(name) in RESERVED or find(name):
		return
	try:
		frappe.get_doc({"doctype": "Booking Source", "source_name": name, "source_type": "OTA",
		                "commission_pct": min(max(flt(commission_pct), 0), 100)}).insert(
			ignore_permissions=True, ignore_if_duplicate=True)
	except frappe.ValidationError:
		# another booking just added it; the list never refuses a booking
		frappe.clear_last_message()


def link_account(site: str | None, account: str) -> None:
	"""Link an OTA that has no AR account yet; one picked by hand stays."""
	row = find(site)
	if row and row.source_type == "OTA" and not row.ar_account:
		doc = frappe.get_doc("Booking Source", {"source_name": row.source_name})
		doc.ar_account = account
		doc.save(ignore_permissions=True)


def on_travel_agent_change(doc, method=None) -> None:
	"""An OTA's commission is one number, on its Travel Agent record too."""
	if doc.agent_type != "OTA":
		return
	from kamra.channel_manager import canonical_channel
	pct = 0 if doc.disabled or method == "on_trash" else min(max(flt(doc.commission_pct), 0), 100)
	name = canonical_channel(doc.agent_name)
	row = find(name)
	if not row:
		if method != "on_trash" and not doc.disabled:
			ensure_ota(name, pct)
		return
	if row.source_type == "OTA" and flt(row.commission_pct) != pct:
		source = frappe.get_doc("Booking Source", {"source_name": row.source_name})
		source.commission_pct = pct
		source.flags.from_travel_agent = True
		source.save(ignore_permissions=True)


def seed() -> None:
	"""The list as "Booked via" already was: the common OTAs and every site a
	booking came from, each with its commission and the AR account that has
	its name. Safe to run again."""
	from kamra.channel_manager import OTA_CHANNELS, canonical_channel
	pcts = {canonical_channel(a.agent_name): a.commission_pct for a in frappe.get_all(
		"Travel Agent", filters={"agent_type": "OTA", "disabled": 0},
		fields=["agent_name", "commission_pct"])}
	used = frappe.get_all("Reservation", filters={"source": "OTA", "channel": ["is", "set"]},
	                      pluck="channel", distinct=True)
	for name in [*OTA_CHANNELS, *sorted({*used, *pcts} - set(OTA_CHANNELS))]:
		ensure_ota(name, pcts.get(name) or 0)
	from kamra.checkin import _ota_account_for
	for row in rows():
		account = row.source_type == "OTA" and not row.ar_account and _ota_account_for(row.source_name)[0]
		if account:
			link_account(row.source_name, account)
