"""Experiences: tours, excursions, classes, cooking lessons and transfers
that run at set times with a number of places (builds on #877).

The Experience price list stays what it was: an experience with no sessions
still sells as a plain add-on on a folio, at booking and on the guest's
check-in link (kamra.api.post_addon, kamra.folio.addon_row). An Experience
Session is one date and time it runs, with its places, guide or outside
operator and meeting point. An Experience Booking holds places on a session
for a hotel guest (a reservation) or a walk-in.

Money follows Recreation: a hotel guest's booking is charged to the room
when they turn up (the bill adds its own tax and levy); a walk-in pays the
same tax a guest's bill would add, on top of the price, into the till.
Cancelling inside the free window costs nothing; later, or not coming,
costs the experience's fee percent.
"""

from __future__ import annotations

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_datetime, getdate, now_datetime, nowdate

from kamra.activity import log_row
from kamra.authz import require_perm

HOLDS_PLACE = ("Pending", "Confirmed", "Checked In", "Completed")
OPEN = ("Pending", "Confirmed")
MAX_PARTY = 50
MAX_REPEAT = 200


def _digits(property: str) -> int:
	from kamra.ledger import calc_digits

	return calc_digits(property)


def _experience(name: str, property: str | None = None):
	exp = frappe.db.get_value(
		"Experience",
		name,
		[
			"name",
			"property",
			"experience_name",
			"price",
			"gst_rate",
			"posts_as",
			"disabled",
			"capacity_default",
			"child_price",
			"children_free",
			"cancel_hours",
			"no_show_fee_percent",
			"operator_commission_percent",
			"show_on_booking_page",
		],
		as_dict=True,
	)
	if not exp or exp.disabled or (property and exp.property != property):
		frappe.throw(_("That experience is not offered at this property."))
	if exp.posts_as == "Credit":
		frappe.throw(_("A credit add-on cannot run as sessions."))
	return exp


def _taken(session: str) -> int:
	return cint(
		frappe.db.sql(
			"""select coalesce(sum(ifnull(adults, 0) + ifnull(children, 0)), 0)
		   from `tabExperience Booking` where session = %s and status in %s""",
			(session, HOLDS_PLACE),
		)[0][0]
	)


def _refresh_full(session: str) -> None:
	"""Full when no place is left, Scheduled again when one frees up."""
	sess = frappe.db.get_value("Experience Session", session, ["capacity", "status"], as_dict=True)
	if sess.status not in ("Scheduled", "Full"):
		return
	status = "Full" if _taken(session) >= cint(sess.capacity) else "Scheduled"
	if status != sess.status:
		frappe.db.set_value("Experience Session", session, "status", status)


def price(exp, adults: int, children: int, digits: int) -> float:
	"""Adults at the price; children at the child price, the adult price
	when none is set, or nothing when children go free."""
	child = (
		0
		if cint(exp.children_free)
		else (flt(exp.child_price) if flt(exp.child_price) > 0 else flt(exp.price))
	)
	return flt(flt(exp.price) * cint(adults) + child * cint(children), digits)


def _range(day, days) -> tuple[str, str]:
	start = getdate(day or nowdate())
	end = add_days(start, min(max(cint(days), 1), 31) - 1)
	return f"{start} 00:00:00", f"{end} 23:59:59"


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------


@frappe.whitelist()
@require_perm("Experience Booking", "read")
def schedule(
	property: str, day: str | None = None, days: int = 1, experience: str | None = None
) -> list[dict]:
	"""Sessions from `day` for `days` days (7 for a week), with places
	taken and left."""
	filters = {"property": property, "starts_at": ["between", list(_range(day, days))]}
	if experience:
		filters["experience"] = experience
	rows = frappe.get_all(
		"Experience Session",
		filters=filters,
		fields=[
			"name",
			"experience",
			"experience_name",
			"starts_at",
			"ends_at",
			"capacity",
			"guide",
			"operator",
			"meeting_point",
			"status",
			"note",
		],
		order_by="starts_at asc",
	)
	for r in rows:
		r["taken"] = _taken(r.name)
		r["left"] = max(cint(r.capacity) - r["taken"], 0)
	return rows


@frappe.whitelist(methods=["POST"])
@require_perm(
	"Experience Session", "create", scope={"experience": "Experience", "name": "Experience Session"}
)
def save_session(
	property: str,
	experience: str,
	starts_at: str,
	ends_at: str | None = None,
	capacity: int | None = None,
	guide: str | None = None,
	operator: str | None = None,
	meeting_point: str | None = None,
	note: str | None = None,
	name: str | None = None,
	status: str | None = None,
	repeat_days: str | list | None = None,
	repeat_until: str | None = None,
) -> dict:
	"""Add a session, or change one (`name`). `repeat_days` (0 Monday to 6
	Sunday) with `repeat_until` adds the same time on those weekdays up to
	that date. A session ends an hour after it starts unless `ends_at` says."""
	exp = _experience(experience, property)
	start = get_datetime(starts_at)
	end = get_datetime(ends_at) if ends_at else start + timedelta(hours=1)
	if end <= start:
		frappe.throw(_("A session must end after it starts."))
	places = cint(capacity) or cint(exp.capacity_default) or 1
	if places < 1:
		frappe.throw(_("A session needs at least one place."))
	fields = {
		"capacity": places,
		"guide": (guide or "").strip() or None,
		"operator": (operator or "").strip() or None,
		"meeting_point": (meeting_point or "").strip() or None,
		"note": (note or "").strip() or None,
	}
	if name:
		doc = frappe.get_doc("Experience Session", name, for_update=True)
		if doc.property != property:
			frappe.throw(_("That session is not at this property."))
		taken = _taken(doc.name)
		if places < taken:
			frappe.throw(_("{0} places are already booked.").format(taken))
		if status == "Cancelled" and frappe.db.exists(
			"Experience Booking", {"session": doc.name, "status": ["in", OPEN]}
		):
			frappe.throw(_("Cancel or move its bookings first."))
		doc.update({**fields, "starts_at": start, "ends_at": end})
		if status in ("Scheduled", "Cancelled", "Done"):
			doc.status = status
		doc.save()
		_refresh_full(doc.name)
		return {"sessions": [doc.name]}
	starts = [start]
	if repeat_days and repeat_until:
		weekdays = {
			cint(d) for d in (frappe.parse_json(repeat_days) if isinstance(repeat_days, str) else repeat_days)
		}
		last, day = getdate(repeat_until), getdate(start) + timedelta(days=1)
		while day <= last and len(starts) < MAX_REPEAT:
			if day.weekday() in weekdays:
				starts.append(start + timedelta(days=(day - getdate(start)).days))
			day += timedelta(days=1)
	made = []
	for s in starts:
		made.append(
			frappe.get_doc(
				{
					"doctype": "Experience Session",
					"property": property,
					"experience": exp.name,
					"experience_name": exp.experience_name,
					"starts_at": s,
					"ends_at": s + (end - start),
					"status": "Scheduled",
					**fields,
				}
			)
			.insert()
			.name
		)
	return {"sessions": made}


@frappe.whitelist(methods=["POST"])
@require_perm("Experience Booking", "write", scope={"session": "Experience Session"})
def finish_session(session: str) -> dict:
	"""The session ran: whoever checked in is Completed, the rest No Show
	(with the fee, as cancel does)."""
	doc = frappe.get_doc("Experience Session", session, for_update=True)
	for b in frappe.get_all("Experience Booking", filters={"session": session}, fields=["name", "status"]):
		if b.status == "Checked In":
			frappe.db.set_value("Experience Booking", b.name, "status", "Completed")
		elif b.status in OPEN:
			_cancel(frappe.get_doc("Experience Booking", b.name), no_show=True)
	doc.status = "Done"
	doc.save()
	return {"name": doc.name, "status": doc.status}


# ---------------------------------------------------------------------------
# Bookings
# ---------------------------------------------------------------------------


def book_session(
	session: str,
	adults: int = 1,
	children: int = 0,
	reservation: str | None = None,
	who: str | None = None,
	phone: str | None = None,
	source: str = "Desk",
):
	"""Hold places on a session, refused past its capacity. Not whitelisted:
	`book` (desk), the guest's check-in link and the agent call it."""
	frappe.db.get_value("Experience Session", session, "name", for_update=True)
	sess = frappe.db.get_value(
		"Experience Session",
		session,
		["name", "property", "experience", "starts_at", "capacity", "status"],
		as_dict=True,
	)
	if not sess:
		frappe.throw(_("That session does not exist."))
	if sess.status in ("Cancelled", "Done"):
		frappe.throw(_("That session is {0}.").format(_(sess.status).lower()))
	if get_datetime(sess.starts_at) <= now_datetime():
		frappe.throw(_("That session has already started."))
	adults, children = cint(adults), cint(children)
	party = adults + children
	if adults < 0 or children < 0 or party < 1:
		frappe.throw(_("Book at least one person."))
	if party > MAX_PARTY:
		frappe.throw(_("Book at most {0} people at once.").format(MAX_PARTY))
	left = cint(sess.capacity) - _taken(sess.name)
	if party > left:
		frappe.throw(_("Only {0} places are left on that session.").format(max(left, 0)))
	exp = _experience(sess.experience, sess.property)
	digits = _digits(sess.property)
	amount = price(exp, adults, children, digits)
	tax = rounding = 0.0
	if reservation:
		res = frappe.db.get_value(
			"Reservation", reservation, ["property", "status", "guest_name"], as_dict=True
		)
		if not res or res.property != sess.property or res.status not in ("Confirmed", "Checked In"):
			frappe.throw(_("That booking is not staying at this property."))
		who = who or res.guest_name
		payment = "Charge to room"
	else:
		who = (who or "").strip()
		if not who:
			frappe.throw(_("The guest's name is required."))
		payment = "Unpaid"
		if amount > 0:
			from kamra.recreation import bill_tax

			tax, rounding = bill_tax(sess.property, "Misc", exp.experience_name, amount, flt(exp.gst_rate))
	doc = frappe.get_doc(
		{
			"doctype": "Experience Booking",
			"property": sess.property,
			"session": sess.name,
			"experience": exp.name,
			"experience_name": exp.experience_name,
			"starts_at": sess.starts_at,
			"reservation": reservation,
			"who": who,
			"phone": (phone or "").strip() or None,
			"adults": adults,
			"children": children,
			"status": "Confirmed",
			"payment": payment,
			"amount": amount,
			"tax": tax,
			"rounding": rounding,
			"source": source,
		}
	).insert()
	_refresh_full(sess.name)
	return doc


def _row(doc) -> dict:
	return {
		k: doc.get(k)
		for k in (
			"name",
			"session",
			"experience",
			"experience_name",
			"starts_at",
			"reservation",
			"who",
			"adults",
			"children",
			"status",
			"payment",
			"payment_mode",
			"amount",
			"tax",
			"rounding",
			"cancel_fee",
			"refunded",
			"posted",
		)
	}


@frappe.whitelist(methods=["POST"])
@require_perm(
	"Experience Booking", "create", scope={"session": "Experience Session", "reservation": "Reservation"}
)
def book(
	session: str,
	adults: int = 1,
	children: int = 0,
	reservation: str | None = None,
	who: str | None = None,
	phone: str | None = None,
	pay_now: int = 0,
	mode: str = "Cash",
) -> dict:
	"""Book a hotel guest (charged to the room when they come) or a walk-in
	(`pay_now` takes the money now, by `mode`)."""
	doc = book_session(session, adults, children, reservation, who, phone)
	if cint(pay_now) and not reservation:
		_take_cash(doc, mode)
	_log(doc, "experience_booked", " and paid" if doc.payment == "Paid" else "")
	return _row(doc)


def _total(doc) -> float:
	return flt(flt(doc.amount) + flt(doc.tax) + flt(doc.rounding), _digits(doc.property))


def _take_cash(doc, mode: str, amount: float | None = None) -> None:
	from kamra.recreation import _take

	_take(doc.property, _total(doc) if amount is None else amount, mode or "Cash", f"Experience {doc.name}")
	doc.db_set({"payment": "Paid", "payment_mode": mode or "Cash"})


def _post_to_bill(doc, amount: float, label: str) -> None:
	"""A charge on the hotel guest's bill, priced and taxed like an add-on."""
	from kamra.api import _check_charge_amount_and_tax, _post_folio_charge
	from kamra.folio import open_folio

	res = frappe.get_doc("Reservation", doc.reservation)
	if res.status != "Checked In":
		frappe.throw(_("Check the guest in to the hotel first, then charge the room."))
	gst = flt(frappe.db.get_value("Experience", doc.experience, "gst_rate"))
	_check_charge_amount_and_tax(doc.property, amount, gst)
	_post_folio_charge(
		open_folio(res), "Misc", label, amount, gst, reservation=res.name, levy=1, rate_is_final=True
	)


def _log(doc, action: str, more: str = "") -> None:
	from kamra.localization import money_text
	log_row(action, "Experience Booking", doc.name, doc.property,
	        f"{doc.who}: {_label(doc)}, {cint(doc.adults) + cint(doc.children)} guest(s), "
	        f"{money_text(doc.property, _total(doc))}{more}")


def _label(doc) -> str:
	party = cint(doc.adults) + cint(doc.children)
	return doc.experience_name if party == 1 else f"{doc.experience_name} x {party}"


@frappe.whitelist(methods=["POST"])
@require_perm("Experience Booking", "write", scope={"booking": "Experience Booking"})
def confirm(booking: str) -> dict:
	doc = frappe.get_doc("Experience Booking", booking, for_update=True)
	if doc.status != "Pending":
		frappe.throw(_("That booking is already {0}.").format(_(doc.status).lower()))
	doc.db_set("status", "Confirmed")
	_log(doc, "experience_confirmed")
	return _row(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("Experience Booking", "write", scope={"booking": "Experience Booking"})
def pay(booking: str, mode: str = "Cash") -> dict:
	"""A walk-in pays: the booking, or after a late cancellation the fee."""
	doc = frappe.get_doc("Experience Booking", booking, for_update=True)
	if doc.payment != "Unpaid":
		frappe.throw(_("That booking is already settled ({0}).").format(_(doc.payment)))
	if doc.status in ("Cancelled", "No Show"):
		if flt(doc.cancel_fee) <= 0:
			frappe.throw(_("Nothing is owed on that booking."))
		_take_cash(doc, mode, flt(doc.cancel_fee))
	else:
		_take_cash(doc, mode)
	_log(doc, "experience_paid", f" by {doc.payment_mode}")
	return _row(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("Experience Booking", "write", scope={"booking": "Experience Booking"})
def check_in(booking: str, mode: str = "Cash") -> dict:
	"""They came. A hotel guest's booking goes on the room bill now; a
	walk-in who has not paid pays now, by `mode`."""
	doc = frappe.get_doc("Experience Booking", booking, for_update=True)
	if doc.status not in OPEN:
		frappe.throw(_("That booking is already {0}.").format(_(doc.status).lower()))
	if doc.payment == "Charge to room" and not doc.posted and flt(doc.amount) > 0:
		_post_to_bill(doc, flt(doc.amount), _label(doc))
		doc.db_set("posted", 1)
	elif doc.payment == "Unpaid" and _total(doc) > 0:
		_take_cash(doc, mode)
	doc.db_set("status", "Checked In")
	return _row(doc)


def _cancel(doc, no_show: bool) -> None:
	exp = frappe.db.get_value(
		"Experience", doc.experience, ["cancel_hours", "no_show_fee_percent"], as_dict=True
	)
	hours_left = (get_datetime(doc.starts_at) - now_datetime()).total_seconds() / 3600
	late = no_show or hours_left < cint(exp.cancel_hours) or hours_left <= 0
	pct = flt(exp.no_show_fee_percent) if late else 0
	digits = _digits(doc.property)
	if doc.payment == "Charge to room":
		fee = flt(flt(doc.amount) * pct / 100, digits)
		# a guest not yet in-house has no open bill: the fee stays on the booking
		if fee > 0 and frappe.db.get_value("Reservation", doc.reservation, "status") == "Checked In":
			_post_to_bill(doc, fee, _("Cancellation fee: {0}").format(doc.experience_name))
			doc.db_set("posted", 1)
	else:
		fee = flt(_total(doc) * pct / 100, digits)
		if doc.payment == "Paid":
			refund = flt(_total(doc) - fee, digits)
			if refund > 0:
				from kamra.cashier import record_cashier_txn, tills_required

				if tills_required(doc.property):
					record_cashier_txn(
						doc.property,
						"Refund",
						doc.payment_mode or "Cash",
						refund,
						reference=f"Experience {doc.name}",
					)
				doc.db_set("refunded", refund)
	doc.db_set({"status": "No Show" if no_show else "Cancelled", "cancel_fee": fee})
	_refresh_full(doc.session)


@frappe.whitelist(methods=["POST"])
@require_perm("Experience Booking", "write", scope={"booking": "Experience Booking"})
def cancel(booking: str, no_show: int = 0) -> dict:
	"""Cancel, free inside the experience's window. Later, or a no-show,
	costs its fee percent: on the room bill for a hotel guest, kept from a
	walk-in's payment (the rest refunded) or owed by an unpaid walk-in."""
	doc = frappe.get_doc("Experience Booking", booking, for_update=True)
	if doc.status not in OPEN:
		frappe.throw(_("That booking is already {0}.").format(_(doc.status).lower()))
	_cancel(doc, bool(cint(no_show)))
	_log(doc, "experience_cancelled", f": {doc.status}")
	return _row(doc)


@frappe.whitelist()
@require_perm("Experience Booking", "read")
def bookings(
	property: str,
	day: str | None = None,
	days: int = 1,
	status: str | None = None,
	session: str | None = None,
) -> list[dict]:
	filters = {"property": property, "starts_at": ["between", list(_range(day, days))]}
	if status:
		filters["status"] = status
	if session:
		filters["session"] = session
	return frappe.get_all(
		"Experience Booking",
		filters=filters,
		fields=[
			"name",
			"session",
			"experience",
			"experience_name",
			"starts_at",
			"reservation",
			"who",
			"adults",
			"children",
			"status",
			"payment",
			"payment_mode",
			"amount",
			"tax",
			"rounding",
			"cancel_fee",
			"refunded",
			"posted",
			"source",
		],
		order_by="starts_at asc, creation asc",
	)


# ---------------------------------------------------------------------------
# Today and the report
# ---------------------------------------------------------------------------


def _earned(b) -> float:
	"""What a booking brought in: the price once they came or paid, the fee
	when cancelled late. Tax is the government's, not revenue."""
	if b.status in ("Cancelled", "No Show"):
		if b.payment == "Charge to room":
			return flt(b.cancel_fee)
		# a walk-in's fee includes tax: take the price share of it
		gross = flt(b.amount) + flt(b.tax) + flt(b.rounding)
		return flt(b.cancel_fee) * flt(b.amount) / gross if gross else 0.0
	if b.status in ("Checked In", "Completed") or b.payment == "Paid":
		return flt(b.amount)
	return 0.0


@frappe.whitelist()
@require_perm("Experience Booking", "read")
def overview(property: str) -> dict:
	"""Today: sessions, places booked and left, bookings and revenue."""
	sessions = schedule(property)
	return {
		"sessions": len(sessions),
		"booked": sum(s["taken"] for s in sessions),
		"left": sum(s["left"] for s in sessions if s.status in ("Scheduled", "Full")),
		"bookings": frappe.db.count(
			"Experience Booking",
			{
				"property": property,
				"starts_at": ["between", list(_range(None, 1))],
				"status": ["in", HOLDS_PLACE],
			},
		),
		"revenue": report(property)["total"],
		"upcoming": sessions,
	}


@frappe.whitelist()
@require_perm("Experience Booking", "read")
def report(property: str, from_date: str | None = None, to_date: str | None = None) -> dict:
	"""Revenue by experience and by operator, and what each operator is
	owed after the hotel keeps its commission."""
	start = getdate(from_date or nowdate())
	end = getdate(to_date or start)
	digits = _digits(property)
	rows = frappe.db.sql(
		"""select b.experience, b.experience_name, b.status, b.payment, b.amount, b.tax,
		          b.rounding, b.cancel_fee, b.adults, b.children, s.operator,
		          e.operator_commission_percent as commission
		   from `tabExperience Booking` b
		   join `tabExperience Session` s on s.name = b.session
		   join `tabExperience` e on e.name = b.experience
		   where b.property = %s and b.starts_at between %s and %s""",
		(property, f"{start} 00:00:00", f"{end} 23:59:59"),
		as_dict=True,
	)
	by_exp: dict[str, dict] = {}
	by_op: dict[str, dict] = {}
	for r in rows:
		earned = _earned(r)
		e = by_exp.setdefault(
			r.experience,
			{
				"experience": r.experience,
				"name": r.experience_name,
				"bookings": 0,
				"people": 0,
				"revenue": 0.0,
			},
		)
		e["revenue"] += earned
		if r.status in ("Checked In", "Completed"):
			e["bookings"] += 1
			e["people"] += cint(r.adults) + cint(r.children)
		if r.operator:
			o = by_op.setdefault(
				r.operator, {"operator": r.operator, "revenue": 0.0, "commission": 0.0, "owed": 0.0}
			)
			kept = earned * flt(r.commission) / 100
			o["revenue"] += earned
			o["commission"] += kept
			o["owed"] += earned - kept
	for group in (by_exp.values(), by_op.values()):
		for g in group:
			for k in ("revenue", "commission", "owed"):
				if k in g:
					g[k] = flt(g[k], digits)
	return {
		"from": str(start),
		"to": str(end),
		"experiences": sorted(by_exp.values(), key=lambda g: -g["revenue"]),
		"operators": sorted(by_op.values(), key=lambda g: -g["revenue"]),
		"total": flt(sum(g["revenue"] for g in by_exp.values()), digits),
	}


# ---------------------------------------------------------------------------
# The guest's check-in link (kamra.public_api)
# ---------------------------------------------------------------------------


def public_sessions(property: str, days: int = 14) -> list[dict]:
	"""Sessions in the next `days` days of experiences shown on the booking
	page, with places left."""
	shown = frappe.get_all(
		"Experience", filters={"property": property, "disabled": 0, "show_on_booking_page": 1}, pluck="name"
	)
	if not shown:
		return []
	rows = frappe.get_all(
		"Experience Session",
		filters={
			"property": property,
			"experience": ["in", shown],
			"status": "Scheduled",
			"starts_at": ["between", [now_datetime(), add_days(now_datetime(), days)]],
		},
		fields=["name", "experience", "experience_name", "starts_at", "ends_at", "capacity", "meeting_point"],
		order_by="starts_at asc",
		limit=100,
	)
	out = []
	for r in rows:
		left = cint(r.capacity) - _taken(r.name)
		if left > 0:
			out.append(
				{
					k: r[k]
					for k in (
						"name",
						"experience",
						"experience_name",
						"starts_at",
						"ends_at",
						"meeting_point",
					)
				}
				| {"left": left}
			)
	return out
