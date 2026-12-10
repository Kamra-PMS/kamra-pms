# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

"""iCal calendar sync with Airbnb, Vrbo, Booking.com and any site that
gives or takes an .ics link. One iCal Feed per listing and site.

Export: /api/method/kamra.ical.feed?token=... lists the nights the room
type cannot be sold, from the same availability engine the channel manager
pushes (`channel_manager.ari_snapshot`). The site imports it and closes
those nights.

Import: every 15 minutes Kamra reads the site's own link. A booking becomes
a Reservation (source OTA, the site as channel) through the normal save, so
it obeys the capacity and double-booking rules; one Kamra cannot place is
kept as Requested for the desk, like a channel-manager overbooking. The
calendar carries no price: the nights are locked at 0, because the guest
paid the site. A booking gone from the calendar is released without a fee.

iCal is slow by design (sites re-read a link every few hours), so it
narrows the double-booking window but never closes it. A channel manager
closes it.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timezone

import frappe
from frappe.utils import add_days, getdate, now_datetime, nowdate

EXPORT_DAYS = 365
MAX_BYTES = 2 * 1024 * 1024
ACTIVE = ("Confirmed", "Requested")

# Events that only close dates. Airbnb writes "Airbnb (Not available)" for
# host blocks and for dates it imported from other calendars (our own export
# among them), Vrbo "Blocked", Kamra "Not available": never bookings.
_BLOCK_ONLY = re.compile(r"^\s*(airbnb \(not available\)|blocked|not available)\s*$", re.I)
# Booking.com writes "CLOSED - Not available" for a booking and for a closed
# date alike. Imported only when Kamra still has a room on every night;
# otherwise it is our own export coming back.
_AMBIGUOUS = re.compile(r"closed|not available|unavailable|blocked", re.I)


# ---------------------------------------------------------------- parsing

def _unescape(v: str) -> str:
	return (v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",")
	        .replace("\\;", ";").replace("\\\\", "\\")).strip()


def _date(v: str) -> date | None:
	v = (v or "").strip()
	if not re.match(r"^\d{8}", v):
		return None
	return date(int(v[:4]), int(v[4:6]), int(v[6:8]))


def parse(text: str) -> list[dict]:
	"""VEVENTs as {uid, summary, description, start, end} with dates only.
	A time on DTSTART/DTEND is dropped: a stay is a set of nights."""
	lines: list[str] = []
	for raw in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
		if raw[:1] in (" ", "\t") and lines:
			lines[-1] += raw[1:]   # folded line
		else:
			lines.append(raw)
	events, cur = [], None
	for line in lines:
		if line.strip().upper() == "BEGIN:VEVENT":
			cur = {}
		elif line.strip().upper() == "END:VEVENT":
			if cur and cur.get("start") and cur.get("status") != "CANCELLED":
				cur.setdefault("end", add_days(cur["start"], 1))
				if cur["end"] > cur["start"]:
					cur.setdefault("uid", f"{cur['start']}-{cur['end']}")
					events.append(cur)
			cur = None
		elif cur is not None and ":" in line:
			key, _, val = line.partition(":")
			name = key.split(";")[0].strip().upper()
			if name == "DTSTART":
				cur["start"] = _date(val)
			elif name == "DTEND":
				d = _date(val)
				if d:
					cur["end"] = d
			elif name == "STATUS":
				cur["status"] = val.strip().upper()
			elif name in ("UID", "SUMMARY", "DESCRIPTION"):
				cur[name.lower()] = _unescape(val)
	return events


def kind(summary: str | None) -> str:
	"""block (ignore), ambiguous (import only if it fits) or booking."""
	s = summary or ""
	if _BLOCK_ONLY.match(s):
		return "block"
	if _AMBIGUOUS.search(s):
		return "ambiguous"
	return "booking"


def render(name: str, ranges: list[tuple]) -> str:
	"""A VCALENDAR with one all-day event per closed range [start, end)."""
	stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
	out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Kamra PMS//iCal//EN",
	       "CALSCALE:GREGORIAN", "METHOD:PUBLISH"]
	for start, end in ranges:
		s, e = getdate(start).strftime("%Y%m%d"), getdate(end).strftime("%Y%m%d")
		out += ["BEGIN:VEVENT", f"UID:{name}-{s}-{e}@kamrapms", f"DTSTAMP:{stamp}",
		        f"DTSTART;VALUE=DATE:{s}", f"DTEND;VALUE=DATE:{e}",
		        "SUMMARY:Not available", "END:VEVENT"]
	out.append("END:VCALENDAR")
	return "\r\n".join(out) + "\r\n"


# ---------------------------------------------------------------- export

def _nights(property: str, room_type: str, days: int, start=None) -> list[dict]:
	"""{date, available} per night, from the engine the channel manager pushes."""
	from kamra.channel_manager import ari_snapshot

	rows = ari_snapshot(property, None, days, start=start, with_rates=False,
	                    mappings=[frappe._dict(room_type=room_type, external_room_id="",
	                                           external_rate_id="")])
	return rows[0]["days"] if rows else []


def closed_ranges(property: str, room_type: str, days: int = EXPORT_DAYS) -> list[tuple]:
	"""[start, end) runs of nights with nothing left to sell."""
	nights = _nights(property, room_type, days)
	ranges, start = [], None
	for n in nights:
		if n["available"] <= 0 and start is None:
			start = n["date"]
		elif n["available"] > 0 and start is not None:
			ranges.append((start, n["date"]))
			start = None
	if start is not None:
		ranges.append((start, str(add_days(nights[-1]["date"], 1))))
	return ranges


@frappe.whitelist(allow_guest=True, methods=["GET"])
def feed(token: str | None = None):
	"""The export link. The token is the only key: anyone holding the link
	sees which nights are closed, never who booked them."""
	from werkzeug.wrappers import Response

	row = frappe.db.get_value(
		"iCal Feed", {"export_token": token or "-", "active": 1},
		["name", "property", "room_type"], as_dict=True) if token and len(token) >= 20 else None
	if not row:
		return Response("Not found", status=404, mimetype="text/plain")
	body = render(row.name, closed_ranges(row.property, row.room_type))
	return Response(body, mimetype="text/calendar",
	                headers={"Content-Disposition": f'inline; filename="{row.name}.ics"',
	                         "Cache-Control": "no-store"})


# ---------------------------------------------------------------- import

def fetch(url: str) -> str:
	"""GET a calendar link: public addresses only (every connect is checked,
	redirects included), 20 s, 2 MB."""
	import requests

	from kamra.webhooks import _allow_private, _guarded_adapter, validate_target_url

	url = validate_target_url(url)
	with requests.Session() as s:
		if not _allow_private():
			adapter = _guarded_adapter()
			s.mount("http://", adapter)
			s.mount("https://", adapter)
		r = s.get(url, timeout=20, stream=True, headers={"User-Agent": "Kamra-iCal/1.0"})
		r.raise_for_status()
		body = b""
		for chunk in r.iter_content(65536):
			body += chunk
			if len(body) > MAX_BYTES:
				raise ValueError("The calendar is larger than 2 MB.")
	return body.decode("utf-8", errors="replace")


def _ref(feed_name: str, uid: str) -> str:
	return f"{feed_name}-{hashlib.sha256(uid.encode()).hexdigest()[:12]}"


def _has_room_every_night(property: str, room_type: str, start, end) -> bool:
	days = (getdate(end) - getdate(start)).days
	return all(n["available"] > 0 for n in _nights(property, room_type, days, start=start))


def _zero_nights(start, end) -> list[dict]:
	d, rows = getdate(start), []
	while d < getdate(end):
		rows.append({"stay_date": str(d), "rate": 0, "gst_rate": 0,
		             "meal_amount": 0, "demand_premium_pct": 0})
		d = add_days(d, 1)
	return rows


def _book(feed, e: dict, ref: str, channel: str) -> str:
	from kamra.channel_manager import _find_or_create_guest
	from kamra.kamra.doctype.reservation.reservation import InventoryRefused
	from kamra.savings import log_action

	note = "\n".join(s for s in (
		f"From the {channel} calendar. The calendar carries no price or guest "
		"details: add them from the site's own booking.",
		e.get("summary"), e.get("description")) if s)[:2000]

	def make(status, extra=""):
		doc = frappe.get_doc({
			"doctype": "Reservation", "property": feed.property,
			"guest": _find_or_create_guest(f"{channel} guest", "", "", property=feed.property),
			"room_type": feed.room_type, "check_in_date": str(e["start"]),
			"check_out_date": str(e["end"]), "adults": 1, "children": 0,
			"source": "OTA", "status": status, "channel": channel, "ota_ref": ref,
			"special_requests": "\n".join(s for s in (extra, note) if s),
			"auto_price": 0, "amount_after_tax": 0,
		})
		doc.set("night_rates", _zero_nights(e["start"], e["end"]))
		doc.flags.allow_past_check_in = True   # a stay already under way
		doc.insert(ignore_permissions=True)
		return doc.name

	frappe.db.savepoint("ical_book")
	try:
		name, result = make("Confirmed"), "booked"
	except InventoryRefused:
		frappe.db.rollback(save_point="ical_book")
		name, result = make("Requested", f"{channel} overbooking — resolve"), "overbooked"
	log_action("channel.booking", "Reservation", name, feed.property, minutes_saved=4,
	           rationale=f"{channel} booking {e['start']} to {e['end']} via iCal", channel="API")
	return result


def _move(name: str, e: dict, channel: str) -> str:
	"""The guest changed dates on the site. New dates that do not fit are
	kept as Requested for the desk, like a new overbooking; otherwise the
	same failed move would be retried every 15 minutes with no one told."""
	from kamra.kamra.doctype.reservation.reservation import InventoryRefused

	def apply(requested: bool):
		doc = frappe.get_doc("Reservation", name)
		doc.check_in_date, doc.check_out_date = str(e["start"]), str(e["end"])
		doc.set("night_rates", _zero_nights(e["start"], e["end"]))
		doc.flags.allow_past_check_in = True
		old = frappe.flags.kamra_status_transition
		try:
			if requested:
				doc.status = "Requested"
				doc.special_requests = "\n".join(s for s in (
					f"{channel} date change to {e['start']} – {e['end']} does not fit — resolve",
					doc.special_requests) if s)
				frappe.flags.kamra_status_transition = True
			doc.save(ignore_permissions=True)
		finally:
			frappe.flags.kamra_status_transition = old

	frappe.db.savepoint("ical_move")
	try:
		apply(False)
		return "moved"
	except InventoryRefused:
		frappe.db.rollback(save_point="ical_move")
		apply(True)
		return "overbooked"


def sync_feed(name: str) -> dict:
	"""Read one feed's import link and bring Kamra in line with it."""
	from kamra.channel_manager import _release, canonical_channel

	# One sync per feed at a time: "Sync now" during the 15-minute run would
	# otherwise read the same calendar twice and book each new stay twice.
	# The row lock holds until _status commits.
	frappe.db.sql("select name from `tabiCal Feed` where name=%s for update", name)
	feed = frappe.get_doc("iCal Feed", name)
	if not feed.active or not feed.import_url:
		return {"skipped": True}
	channel = canonical_channel(feed.channel) or "OTA"
	counts = {"booked": 0, "overbooked": 0, "moved": 0, "released": 0, "skipped": 0, "failed": 0}
	try:
		text = fetch(feed.import_url)
		if "BEGIN:VCALENDAR" not in text.upper():
			raise ValueError("The link did not return a calendar.")
	except Exception as exc:
		_status(feed, f"Could not read the link: {str(exc)[:300]}")
		return {"error": str(exc)}

	today = getdate(nowdate())
	events = [e for e in parse(text) if e["end"] > today]
	prefix = f"{feed.name}-"
	mine = {r.ota_ref: r for r in frappe.get_all(
		"Reservation", filters={"property": feed.property, "ota_ref": ["like", prefix + "%"]},
		fields=["name", "status", "ota_ref", "check_in_date", "check_out_date"])}
	seen = set()
	for e in events:
		ref = _ref(feed.name, e["uid"])
		seen.add(ref)
		have = mine.get(ref)
		frappe.db.savepoint("ical_event")
		try:
			if have:
				if have.status in ACTIVE and (getdate(have.check_in_date), getdate(have.check_out_date)) != (e["start"], e["end"]):
					counts[_move(have.name, e, channel)] += 1
				continue
			k = kind(e.get("summary"))
			if k == "block" or (k == "ambiguous" and not _has_room_every_night(
					feed.property, feed.room_type, e["start"], e["end"])):
				counts["skipped"] += 1
				continue
			counts[_book(feed, e, ref, channel)] += 1
		except Exception:
			frappe.db.rollback(save_point="ical_event")
			counts["failed"] += 1
			frappe.log_error(title=f"iCal import failed: {feed.name} {e['start']} to {e['end']}")

	gone = [r for ref, r in mine.items() if ref not in seen and r.status in ACTIVE
	        and getdate(r.check_out_date) > today]
	if gone and not events:
		# An empty calendar is far more often a site hiccup than every booking
		# cancelled at once: keep them and say so.
		_status(feed, f"The calendar came back empty; {len(gone)} booking(s) kept. "
		              "If they really were cancelled, release them at the desk.")
		return counts
	for r in gone:
		_release(frappe.get_doc("Reservation", r.name), "Other",
		         f"Removed from the {channel} calendar")
		counts["released"] += 1

	_status(feed, ", ".join(f"{v} {k}" for k, v in counts.items() if v) or "Up to date")
	return counts


def _status(feed, msg: str):
	feed.db_set({"last_sync": now_datetime(), "last_status": msg[:1000]}, update_modified=False)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- scheduler job; each feed's result is kept even if a later feed fails


@frappe.whitelist(methods=["POST"])
def sync_now(feed: str) -> dict:
	frappe.get_doc("iCal Feed", feed).check_permission("write")
	return sync_feed(feed)


def sync_all():
	"""Scheduler: every active feed with an import link."""
	for name in frappe.get_all("iCal Feed", filters={"active": 1, "import_url": ["is", "set"]},
	                           pluck="name"):
		try:
			sync_feed(name)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"iCal sync failed: {name}")
