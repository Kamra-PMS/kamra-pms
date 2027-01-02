"""Room enquiries: a guest asked about dates and a room but has not booked.

An enquiry keeps the guest's details and what they asked for, and never
holds the room - unlike an enquiry hold (status Held), anyone may still
sell it. Instead:

- New booking asks first: `enquiry_clashes` lists the open enquiries a
  booking would take the room from, and the desk ticks "Book it anyway";
- whatever books it (the desk, the booking page, a channel, a room move),
  `on_reservation_change` marks the enquiry "Room given away", so the desk
  knows to call the guest;
- the desk books the enquiry itself from the Enquiries list
  (`mark_enquiry_booked`) or drops it (`drop_enquiry`);
- an enquiry whose arrival date has passed expires (`expire_past_enquiries`).

The Enquiries list also shows the enquiry holds (`_holds`), as "On hold": the
desk saves both from New booking and looks for both in one place.

An enquiry names a room type and, optionally, a room. One with a room is
taken when that room is booked for an overlapping night; one without is
taken when the type has no room left for its dates.
"""

import frappe
from frappe import _
from frappe.utils import cint, getdate, now_datetime

from kamra.activity import log_row, quiet, room_number
from kamra.authz import assert_property_access, require_perm

OPEN = "Open"
GIVEN_AWAY = "Room given away"
BOOKED = "Booked"
DROPPED = "Dropped"
EXPIRED = "Expired"
ON_HOLD = "On hold"  # listed only: a Reservation with status Held
SOURCES = ("Phone", "Walk-in", "Email", "WhatsApp", "Website", "Other")
# stays that take a room: a booking, a guest in house, a hold, an online
# booking waiting for its payment
HOLDS_A_ROOM = ("Confirmed", "Checked In", "Held", "Pending Payment")


def _clean(value, limit: int) -> str | None:
	return (value or "").strip()[:limit] or None


def _overlapping(property: str, check_in_date, check_out_date, **filters) -> list:
	"""Open enquiries with a night inside [check_in, check_out)."""
	return frappe.get_all(
		"Room Enquiry",
		filters={"property": property, "status": OPEN,
		         "check_in_date": ("<", str(check_out_date)),
		         "check_out_date": (">", str(check_in_date)), **filters},
		fields=["name", "guest_name", "phone", "room_type", "room",
		        "check_in_date", "check_out_date", "adults", "children"],
		order_by="creation asc")


def _free(property: str, room_type: str, check_in_date, check_out_date) -> int:
	from kamra.siu.availability import free_to_sell
	return free_to_sell(property, room_type, str(check_in_date), str(check_out_date))


def _room_numbers(names) -> dict:
	names = [n for n in set(names) if n]
	if not names:
		return {}
	return {r.name: r.room_number for r in frappe.get_all(
		"Room", filters={"name": ("in", names)}, fields=["name", "room_number"])}


@frappe.whitelist(methods=["POST"])
@require_perm("Room Enquiry", "create")
def save_enquiry(property: str, guest_name: str, room_type: str,
                 check_in_date: str, check_out_date: str, phone: str | None = None,
                 email: str | None = None, room: str | None = None,
                 adults: int = 2, children: int = 0, source: str = "Phone",
                 note: str | None = None) -> dict:
	"""Keep a guest's enquiry without holding the room. The room stays on
	sale; New booking warns whoever books it (see enquiry_clashes)."""
	from kamra.business_date import get_business_date

	assert_property_access(property)
	guest_name = _clean(guest_name, 140)
	phone, email = _clean(phone, 40), _clean(email, 140)
	if not guest_name:
		frappe.throw(_("Give the guest's name."))
	if not phone and not email:
		frappe.throw(_("Give a phone number or an email, so the guest can be called back."))
	if getdate(check_out_date) <= getdate(check_in_date):
		frappe.throw(_("Check-out must be after check-in."))
	if getdate(check_in_date) < getdate(get_business_date(property)):
		frappe.throw(_("The arrival date has passed."))
	if frappe.db.get_value("Room Type", room_type, "property") != property:
		frappe.throw(_("Room type {0} is not at this property.").format(room_type))
	if room:
		r = frappe.db.get_value("Room", room, ["property", "room_type"], as_dict=True)
		if not r or r.property != property:
			frappe.throw(_("Room {0} is not at this property.").format(room_number(room)))
		if r.room_type != room_type:
			frappe.throw(_("Room {0} is not a {1}.").format(room_number(room), room_type))
	if cint(adults) < 1 or cint(children) < 0:
		frappe.throw(_("An enquiry needs at least one adult."))
	doc = frappe.get_doc({
		"doctype": "Room Enquiry", "property": property, "status": OPEN,
		"guest_name": guest_name, "phone": phone, "email": email,
		"source": source if source in SOURCES else "Other",
		"room_type": room_type, "room": room or None,
		"check_in_date": check_in_date, "check_out_date": check_out_date,
		"adults": cint(adults), "children": cint(children),
		"note": _clean(note, 500),
	}).insert(ignore_permissions=True)  # permission checked above
	return {"ok": True, "enquiry": doc.name}


@frappe.whitelist()
@require_perm("Room Enquiry", "read")
def enquiry_clashes(property: str, room_type: str, check_in_date: str,
                    check_out_date: str, room: str | None = None,
                    exclude: str | None = None) -> dict:
	"""Open enquiries a booking of this room type (and room, when one is
	picked) for these dates would take the room from. Read before booking:
	the desk may still book, the enquiry is then marked Room given away.

	- an enquiry for the picked room clashes;
	- otherwise enquiries of the type clash only when the type has no more
	  rooms free than there are enquiries waiting for it. With no room
	  picked, Kamra may give any free room, so enquiries for a room count too.
	`exclude` leaves out the enquiry being booked itself."""
	assert_property_access(property)
	if not room_type or not check_in_date or not check_out_date \
			or getdate(check_out_date) <= getdate(check_in_date):
		return {"clashes": [], "free": None}
	rows = [e for e in _overlapping(property, check_in_date, check_out_date,
	                                room_type=room_type) if e.name != exclude]
	if not rows:
		return {"clashes": [], "free": None}
	clashes = []
	if room:
		clashes += [dict(e, reason="room") for e in rows if e.room == room]
		waiting = [e for e in rows if not e.room]
	else:
		waiting = rows
	free = None
	if waiting:
		free = _free(property, room_type, check_in_date, check_out_date)
		if free <= len(waiting):
			clashes += [dict(e, reason="type") for e in waiting]
	numbers = _room_numbers(e.get("room") for e in clashes)
	for e in clashes:
		e["room_number"] = numbers.get(e.get("room"))
		e["check_in_date"], e["check_out_date"] = str(e["check_in_date"]), str(e["check_out_date"])
	return {"clashes": clashes, "free": free}


def _holds(property: str) -> list:
	"""The enquiry holds (reservations with status Held) as rows of the
	Enquiries list. `name` is the reservation."""
	from kamra.api import _hold_seconds_left

	if not frappe.has_permission("Reservation", "read"):
		return []
	rows = frappe.get_all(
		"Reservation", filters={"property": property, "status": "Held"},
		fields=["name", "status", "guest", "guest_name", "booked_by_phone as phone",
		        "booked_by_email as email", "source", "room_type", "room",
		        "check_in_date", "check_out_date", "adults", "children",
		        "special_requests as note", "hold_expires_on", "creation", "owner"],
		order_by="check_in_date asc, creation asc", limit=500)
	guests = {g.name: g for g in frappe.get_all(
		"Guest", filters={"name": ("in", [r.guest for r in rows])},
		fields=["name", "phone", "email"])} if rows else {}
	for r in rows:
		r["hold_seconds_left"] = _hold_seconds_left(r)
		g = guests.get(r.pop("guest")) or {}
		r["phone"], r["email"] = r.phone or g.get("phone"), r.email or g.get("email")
		r["status"] = ON_HOLD
		r.pop("hold_expires_on")
	return rows


@frappe.whitelist()
@require_perm("Room Enquiry", "read")
def list_enquiries(property: str, status: str = OPEN) -> list:
	"""The property's enquiries, soonest arrival first: Open (default), one
	other status, or "all". A given-away one says who got the room.

	Open and "all" include the enquiry holds, and "On hold" lists only them:
	`name` is then the reservation, and `hold_seconds_left` says when the room
	goes back on sale."""
	assert_property_access(property)
	filters = {"property": property}
	if status != "all":
		filters["status"] = status
	rows = [] if status == ON_HOLD else frappe.get_all(
		"Room Enquiry", filters=filters,
		fields=["name", "status", "guest_name", "phone", "email", "source",
		        "room_type", "room", "check_in_date", "check_out_date", "adults",
		        "children", "note", "given_away_to", "booked_as", "drop_reason",
		        "creation", "owner"],
		order_by="check_in_date asc, creation asc", limit=500)
	if status in (OPEN, ON_HOLD, "all"):
		rows = sorted(rows + _holds(property), key=lambda r: (r.check_in_date, r.creation))
	numbers = _room_numbers(r.room for r in rows)
	types = {t.name: t.room_type_name for t in frappe.get_all(
		"Room Type", filters={"property": property}, fields=["name", "room_type_name"])}
	given = {r.name: r for r in frappe.get_all(
		"Reservation", filters={"name": ("in", [r.given_away_to for r in rows if r.given_away_to])},
		fields=["name", "guest_name", "room"])} if any(r.given_away_to for r in rows) else {}
	numbers.update(_room_numbers(g.room for g in given.values()))
	for r in rows:
		r["room_number"] = numbers.get(r.room)
		r["room_type_name"] = types.get(r.room_type, r.room_type)
		g = given.get(r.given_away_to)
		r["given_away"] = {"reservation": g.name, "guest_name": g.guest_name,
		                   "room_number": numbers.get(g.room)} if g else None
		for k in ("check_in_date", "check_out_date", "creation"):
			r[k] = str(r[k])
	return rows


@frappe.whitelist(methods=["POST"])
@require_perm("Room Enquiry", "write", scope={"enquiry": "Room Enquiry"})
def drop_enquiry(enquiry: str, reason: str | None = None) -> dict:
	"""The guest won't book (or can't be reached): close the enquiry."""
	doc = frappe.get_doc("Room Enquiry", enquiry)
	assert_property_access(doc.property)
	if doc.status not in (OPEN, GIVEN_AWAY):
		frappe.throw(_("This enquiry is already {0}.").format(_(doc.status)))
	doc.update({"status": DROPPED, "drop_reason": _clean(reason, 500),
	            "closed_by": frappe.session.user, "closed_on": now_datetime()})
	with quiet():
		doc.save(ignore_permissions=True)
	log_row("room_enquiry_dropped", "Room Enquiry", doc.name, doc.property, doc.guest_name, reason)
	return {"ok": True, "status": doc.status}


@frappe.whitelist(methods=["POST"])
@require_perm("Room Enquiry", "write", scope={"enquiry": "Room Enquiry", "reservation": "Reservation"})
def mark_enquiry_booked(enquiry: str, reservation: str) -> dict:
	"""The guest booked: link the enquiry to their reservation. Called after
	New booking saves a booking or a hold opened from the enquiry; saving it
	may already have marked it Room given away to that same reservation. A
	hold that is released or runs out opens the enquiry again (_reopen)."""
	doc = frappe.get_doc("Room Enquiry", enquiry)
	assert_property_access(doc.property)
	res = frappe.db.get_value("Reservation", reservation, ["property"], as_dict=True)
	if not res or res.property != doc.property:
		frappe.throw(_("Reservation {0} is not at this property.").format(reservation))
	if doc.status == BOOKED and doc.booked_as == reservation:
		return {"ok": True, "status": doc.status}
	if doc.status not in (OPEN, GIVEN_AWAY) or (
			doc.status == GIVEN_AWAY and doc.given_away_to != reservation):
		frappe.throw(_("This enquiry is already {0}.").format(_(doc.status)))
	doc.update({"status": BOOKED, "booked_as": reservation, "given_away_to": None,
	            "closed_by": frappe.session.user, "closed_on": now_datetime()})
	with quiet():
		doc.save(ignore_permissions=True)
	log_row("room_enquiry_booked", "Room Enquiry", doc.name, doc.property,
	        f"{doc.guest_name}: became {reservation}")
	return {"ok": True, "status": doc.status}


def on_reservation_change(doc, method=None):
	"""A stay took a room: mark the open enquiries it took it from as Room
	given away. A hold that ends without a booking opens its enquiry again.
	Never breaks the booking - a failure is only logged."""
	before = doc.get_doc_before_save()
	if doc.status == "Cancelled" and before and before.status == "Held":
		_reopen(doc.name)
		return
	if doc.status not in HOLDS_A_ROOM or not doc.room_type \
			or not doc.check_in_date or not doc.check_out_date:
		return
	try:
		_give_away(doc)
	except Exception:
		frappe.log_error(title="Room enquiry check failed",
		                 reference_doctype="Reservation", reference_name=doc.name)


def _reopen(reservation: str) -> None:
	"""The guest never confirmed the hold: they are an open enquiry again, so
	the desk can still call them. A past arrival expires as usual."""
	frappe.db.set_value("Room Enquiry", {"booked_as": reservation, "status": BOOKED}, {
		"status": OPEN, "booked_as": None, "closed_by": None, "closed_on": None})


def _give_away(doc) -> None:
	check_out = doc.check_out_date
	if getdate(check_out) <= getdate(doc.check_in_date):  # day use: its one night
		from frappe.utils import add_days
		check_out = add_days(doc.check_in_date, 1)
	# an enquiry's room is always of its room type (save_enquiry checks)
	for e in _overlapping(doc.property, doc.check_in_date, check_out,
	                      room_type=doc.room_type):
		if e.room:
			taken = e.room == doc.room
		else:
			taken = _free(doc.property, e.room_type, e.check_in_date, e.check_out_date) <= 0
		if taken:
			frappe.db.set_value("Room Enquiry", e.name, {
				"status": GIVEN_AWAY, "given_away_to": doc.name,
				"closed_on": now_datetime()})


def expire_past_enquiries() -> int:
	"""Daily: open or given-away enquiries whose arrival date has passed are
	closed as Expired, so the list holds only what can still be booked."""
	from kamra.business_date import get_business_date
	done = 0
	for property in frappe.get_all("Room Enquiry", filters={"status": ("in", (OPEN, GIVEN_AWAY))},
	                               pluck="property", distinct=True):
		today = get_business_date(property)
		for name in frappe.get_all("Room Enquiry", filters={
				"property": property, "status": ("in", (OPEN, GIVEN_AWAY)),
				"check_in_date": ("<", today)}, pluck="name"):
			frappe.db.set_value("Room Enquiry", name, {"status": EXPIRED,
			                                           "closed_on": now_datetime()})
			done += 1
	# the scheduler commits at the end of the job
	return done
