"""Advice for revenue staff from the property's own history (#557).

Three read-only answers, no model and no price:

- `cancellation_risk`: which bookings are likely to fall through;
- `overbooking_level`: how many rooms over capacity a night can carry;
- `group_pickup_forecast`: how much of a block a group will still fill.

All of them compare like with like: a booking 5 days before arrival is held
against past bookings as they stood 5 days before theirs. What happened to a
past booking later (a cancellation, a refund) is its outcome, never a clue.
Each answer carries its reasons, and `calibrated` is false when the property
has too little history to say anything."""

from __future__ import annotations

from collections import Counter
from math import exp, floor, log, sqrt

import frappe
from frappe import _
from frappe.utils import add_days, cint, date_diff, flt, getdate

from kamra.authz import require_perm
from kamra.business_date import get_business_date
from kamra.reservation_state import HOLD_EXPIRY_NOTE, LIVE_STATUSES

HISTORY_DAYS = 365  # past arrivals to learn from
MIN_BOOKINGS = 50  # past bookings at the same point before arrival
PRIOR_WEIGHT = 20  # bookings the property's own rate counts for in a small group
# the factors overlap (a long lead is often an OTA booking with no deposit),
# so each moves the score half as far as it would alone. That errs a little
# low, the safe side for overbooking
FACTOR_WEIGHT = 0.5
CLEAR_DIFFERENCE = 0.02  # a factor is worth naming from 2 points either way
MAX_DAYS = 60

GROUP_HISTORY_DAYS = 730
MIN_GROUPS = 5

# (first day, last day) of each band; None = no upper end
LEAD_BANDS = ((0, 1), (2, 7), (8, 30), (31, 90), (91, None))
NIGHT_BANDS = ((1, 1), (2, 3), (4, 7), (8, None))


def _band(value: int, bands: tuple) -> str:
	for low, high in bands:
		if high is None or value <= high:
			return f"{low}+" if high is None else str(low) if low == high else f"{low}-{high}"


def _window(days, default: int = 14) -> int:
	return min(max(cint(days) or default, 1), MAX_DAYS)


# ------------------------------------------------------- bookings as they stood


def _made(r) -> object:
	return getdate(r.creation)


def _on_books(r, day) -> bool:
	"""Was the booking made, and not yet cancelled, at the end of `day`?"""
	if _made(r) > day:
		return False
	return r.status != "Cancelled" or getdate(r.cancelled_on) > day


def _never_booked(stays: list) -> set[str]:
	"""The cancelled stays that were still a waitlist place, a request or a hold
	when they ended. The guest never had a room to give up. The status they had
	is only in the change log."""
	gone = [r.name for r in stays if r.status == "Cancelled"]
	out = set()
	for v in frappe.get_all(
		"Version",
		filters={
			"ref_doctype": "Reservation",
			"docname": ("in", gone or [""]),
			"data": ("like", '%"Cancelled"%'),
		},
		fields=["docname", "data"],
	):
		for field, old, new in frappe.parse_json(v.data).get("changed") or []:
			if (field, new) == ("status", "Cancelled") and old not in ("Confirmed", "Checked In"):
				out.add(v.docname)
	return out


def _outcome_known(r, never_booked: set[str]) -> bool:
	"""Leaves out what would teach the wrong lesson: a stay that was never
	confirmed, a hold nobody secured, a duplicate, and an old cancellation with
	no date (it can't be placed in time)."""
	if r.status != "Cancelled":
		return True
	return bool(
		r.cancelled_on
		and r.name not in never_booked
		and not r.hold_expires_on
		and r.cancellation_note != HOLD_EXPIRY_NOTE
		and r.cancellation_reason != "Duplicate booking"
	)


class _History:
	"""One property's past bookings, and what they say about one still to come."""

	def __init__(self, property: str):
		self.today = getdate(get_business_date(property))
		since = add_days(self.today, -HISTORY_DAYS)
		past = frappe.get_all(
			"Reservation",
			filters={
				"property": property,
				"status": ("in", ["Checked In", "Checked Out", "Cancelled", "No Show"]),
				"check_in_date": ("between", [since, add_days(self.today, -1)]),
			},
			fields=[
				"name",
				"guest",
				"status",
				"creation",
				"cancelled_on",
				"cancellation_reason",
				"cancellation_note",
				"hold_expires_on",
				"check_in_date",
				"check_out_date",
				"channel",
				"source",
			],
		)
		never_booked = _never_booked(past)
		self.past = [r for r in past if _outcome_known(r, never_booked)]
		self.by_guest: dict[str, list] = {}
		for r in self.past:
			self.by_guest.setdefault(r.guest, []).append(r)
		# Reservation.advance_paid is what is held now: a refund lowers it, so
		# every refunded cancellation would look as if it never paid. The
		# dated payment lines say what had been paid on the day.
		self.paid: dict[str, list] = {}
		for p in frappe.db.sql(
			"""SELECT f.reservation, p.posting_date, p.amount
			   FROM `tabFolio Payment` p
			   JOIN `tabFolio` f ON f.name = p.parent AND p.parenttype = 'Folio'
			   JOIN `tabReservation` r ON r.name = f.reservation
			   WHERE r.property = %s AND r.check_in_date >= %s
			     AND p.payment_kind != 'Security Deposit'
			     AND IFNULL(p.deposit_reservation, '') = ''""",
			(property, since),
			as_dict=True,
		):
			self.paid.setdefault(p.reservation, []).append(p)
		self._tables: dict[int, dict] = {}

	def _guest_record(self, r, day) -> str:
		"""What the guest's earlier bookings had come to by `day`."""
		stayed = False
		for b in self.by_guest.get(r.guest, ()):
			if b.name == r.name or getdate(b.check_in_date) >= getdate(r.check_in_date):
				continue
			if b.status == "Cancelled":
				if getdate(b.cancelled_on) <= day:
					return "lost"
			elif b.status == "No Show":
				if getdate(b.check_in_date) < day:
					return "lost"
			elif getdate(b.check_in_date) <= day:
				stayed = True
		return "stayed" if stayed else "new"

	def factors(self, r, day) -> dict[str, str]:
		"""The booking's factors as they were at the end of `day`."""
		paid = sum(flt(p.amount) for p in self.paid.get(r.name, ()) if getdate(p.posting_date) <= day)
		return {
			"lead_time": _band(date_diff(r.check_in_date, _made(r)), LEAD_BANDS),
			"channel": r.channel or r.source or "",
			# to the fil: a sum of floats can leave a hair after a full refund
			"deposit": "paid" if round(paid, 3) > 0 else "none",
			"guest_history": self._guest_record(r, day),
			"stay_length": _band(date_diff(r.check_out_date, r.check_in_date), NIGHT_BANDS),
		}

	def table(self, days_out: int) -> dict:
		"""How the past bookings still on the books `days_out` days before
		arrival ended: {bookings, lost, rate, factors: {(factor, value): [n, lost]}}."""
		if days_out not in self._tables:
			seen = lost = 0
			factors: dict[tuple, list] = {}
			for r in self.past:
				day = add_days(getdate(r.check_in_date), -days_out)
				if not _on_books(r, day):
					continue
				gone = r.status in ("Cancelled", "No Show")
				seen, lost = seen + 1, lost + gone
				for key in self.factors(r, day).items():
					cell = factors.setdefault(key, [0, 0])
					cell[0] += 1
					cell[1] += gone
			self._tables[days_out] = {
				"bookings": seen,
				"lost": lost,
				# never exactly 0 or 1: no history makes a booking certain
				"rate": (lost + 0.5) / (seen + 1),
				"factors": factors,
			}
		return self._tables[days_out]

	def score(self, r) -> dict:
		"""{score, usual, bookings, calibrated, factors} for one booking to come.
		`score` is the chance, 0 to 1, that it is cancelled or never shows up."""
		days_out = max(date_diff(r.check_in_date, self.today), 0)
		table = self.table(days_out)
		usual, calibrated = table["rate"], table["bookings"] >= MIN_BOOKINGS
		factors, shift = [], 0.0
		for key, value in self.factors(r, self.today).items():
			seen, lost = table["factors"].get((key, value), (0, 0))
			rate = (lost + PRIOR_WEIGHT * usual) / (seen + PRIOR_WEIGHT)
			shift += _odds(rate) - _odds(usual)
			moved = rate - usual
			factors.append(
				{
					"factor": key,
					"value": value,
					"bookings": seen,
					"lost": lost,
					"effect": "none"
					if not calibrated or abs(moved) < CLEAR_DIFFERENCE
					else "raises"
					if moved > 0
					else "lowers",
				}
			)
		return {
			"days_to_arrival": days_out,
			"calibrated": calibrated,
			"score": 1 / (1 + exp(-_odds(usual) - FACTOR_WEIGHT * shift)) if calibrated else None,
			"usual": usual if calibrated else None,
			"bookings": table["bookings"],
			"factors": factors,
		}

	def cautious(self, s: dict) -> float | None:
		"""A score one standard error of the property's rate lower. A short
		history can put that rate too high for every booking at once, and a
		guest without a room would pay for it."""
		if not s["calibrated"]:
			return None
		table = self.table(s["days_to_arrival"])
		lost, kept = table["lost"] + 0.5, table["bookings"] - table["lost"] + 0.5
		return 1 / (1 + exp(sqrt(1 / lost + 1 / kept) - _odds(s["score"])))


def _odds(p: float) -> float:
	return log(p / (1 - p))


# ------------------------------------------------------------ cancellation risk


def _factor_text(f: dict) -> str:
	value = f["value"]
	return {
		"lead_time": lambda: _("booked {0} days ahead").format(value),
		"channel": lambda: _("booked through {0}").format(value or _("no channel")),
		"deposit": lambda: _("deposit paid") if value == "paid" else _("no deposit"),
		"guest_history": lambda: {
			"lost": _("guest cancelled or did not show before"),
			"stayed": _("guest stayed before"),
			"new": _("first booking of this guest"),
		}[value],
		"stay_length": lambda: _("a stay of {0} nights").format(value),
	}[f["factor"]]()


def _too_little(found: int, needed: int) -> str:
	return _("Not enough history: {0} of the {1} past bookings needed at this point before arrival.").format(
		found, needed
	)


def _risk_reason(s: dict) -> str:
	if not s["calibrated"]:
		return _too_little(s["bookings"], MIN_BOOKINGS)
	parts = [
		_("{0}% of {1} past bookings were lost from {2} days before arrival.").format(
			round(s["usual"] * 100), s["bookings"], s["days_to_arrival"]
		)
	]
	for effect, label in (("raises", _("Raises the risk")), ("lowers", _("Lowers the risk"))):
		named = [
			_("{0} ({1} of {2} lost)").format(_factor_text(f), f["lost"], f["bookings"])
			for f in s["factors"]
			if f["effect"] == effect
		]
		if named:
			parts.append(f"{label}: {', '.join(named)}.")
	return " ".join(parts)


@frappe.whitelist()
@require_perm("Reservation", "view_stays")
def cancellation_risk(property: str, days: int = 14, reservation: str | None = None) -> dict:
	"""How likely each confirmed booking is to be cancelled or not show up,
	most likely first: arrivals of the next `days` days (up to 60), or one
	`reservation`. The score (0 to 100) comes from what happened to the
	property's bookings of the last year that stood at the same point before
	arrival, by lead time, channel, deposit, guest history and stay length.
	`calibrated` is false, and the score empty, below 50 such bookings.
	Read-only."""
	history = _History(property)
	filters = {"property": property, "status": "Confirmed"}
	if reservation:
		filters["name"] = reservation
		filters["check_in_date"] = (">=", history.today)
	else:
		last = add_days(history.today, _window(days) - 1)
		filters["check_in_date"] = ("between", [history.today, last])
	rows = []
	for r in frappe.get_all(
		"Reservation",
		filters=filters,
		fields=[
			"name",
			"guest",
			"guest_name",
			"creation",
			"check_in_date",
			"check_out_date",
			"room_type",
			"channel",
			"source",
			"group_booking",
		],
		order_by="check_in_date asc, name asc",
	):
		s = history.score(r)
		rows.append(
			{
				"reservation": r.name,
				"guest_name": r.guest_name,
				"room_type": r.room_type,
				"check_in_date": str(r.check_in_date),
				"check_out_date": str(r.check_out_date),
				"group_booking": r.group_booking,
				**s,
				"score": None if s["score"] is None else round(s["score"] * 100),
				"usual": None if s["usual"] is None else round(s["usual"] * 100),
				"reason": _risk_reason(s),
			}
		)
	if reservation and not rows:
		frappe.throw(
			_("{0} is not a confirmed booking still to arrive at this property.").format(reservation)
		)
	rows.sort(key=lambda r: -(r["score"] or 0))
	return {"as_of": str(history.today), "min_bookings": MIN_BOOKINGS, "bookings": rows}


# ------------------------------------------------------------ overbooking level


def rooms_likely_lost(chances: list[float], walk_risk: float) -> int:
	"""The most bookings that drop out in all but `walk_risk` of cases, when
	each drops out on its own with the given chance."""
	spread = [1.0]  # spread[k]: the chance that exactly k drop out
	for p in chances:
		spread = [
			(spread[k] if k < len(spread) else 0) * (1 - p) + (spread[k - 1] * p if k else 0)
			for k in range(len(spread) + 1)
		]
	rooms, fewer = 0, 0.0
	while rooms < len(chances):
		fewer += spread[rooms]
		if fewer > walk_risk:
			break
		rooms += 1
	return rooms


def _level_reason(n: dict, walk_risk: float) -> str:
	if n["unscored"]:
		return _("Not enough history for {0} of {1} bookings: they count as certain to arrive.").format(
			n["unscored"], n["on_books"]
		)
	text = _(
		"Rooms on the books: {0}. Expected to drop out: {1}, and in all but {3}% of cases at least {2}."
	).format(n["on_books"], n["expected_lost"], n["likely_lost"], f"{walk_risk:g}")
	if n["likely_lost"] > n["allowance"]:
		text += " " + _("The overbooking allowance caps it at {0}.").format(n["allowance"])
	return text


@frappe.whitelist()
@require_perm("Property", "view_performance")
def overbooking_level(property: str, days: int = 14, walk_risk: float = 5) -> dict:
	"""How many rooms over capacity each room type can safely sell, for each of
	the next `days` nights (up to 60). `safe_over` is the number of bookings on
	the books that history says will drop out in all but `walk_risk` percent of
	cases (1 to 20), never above the property's overbooking allowance;
	`likely_lost` is the same number before that cap. A short history makes both
	lower: each chance is first cut by one standard error of the property's rate.
	Guests in house, holds, and rooms booked together (a group, an itinerary,
	one guest with several rooms) count as certain to come.
	Advice only: it changes no allowance and no availability. Read-only."""
	from kamra.group_blocks import block_hold_by_night
	from kamra.kamra.doctype.reservation.reservation import (
		countable_rooms,
		overbooking_allowance,
		rooms_out_of_sale,
	)

	walk_risk = flt(walk_risk)
	if not 1 <= walk_risk <= 20:
		frappe.throw(_("walk_risk is a percentage from 1 to 20."))
	history = _History(property)
	nights = [str(add_days(history.today, i)) for i in range(_window(days))]
	stays: dict[str, list] = {}
	for r in frappe.get_all(
		"Reservation",
		filters={
			"property": property,
			"status": ("in", list(LIVE_STATUSES)),
			"check_in_date": ("<=", nights[-1]),
			"check_out_date": (">=", nights[0]),
		},
		fields=[
			"name",
			"guest",
			"status",
			"creation",
			"check_in_date",
			"check_out_date",
			"room_type",
			"channel",
			"source",
			"group_booking",
			"itinerary",
		],
	):
		# rooms booked together fall through together, so they are no cushion
		alone = r.status == "Confirmed" and not r.group_booking and not r.itinerary
		r.chance = r.low = 0.0
		if alone and getdate(r.check_in_date) >= history.today:
			s = history.score(r)
			r.chance, r.low = s["score"], history.cautious(s)  # None: not enough history
		stays.setdefault(r.room_type, []).append(r)
	out = []
	for rt in frappe.get_all(
		"Room Type",
		filters={"property": property, "disabled": 0},
		fields=["name", "room_type_name"],
		order_by="room_type_name asc, name asc",
	):
		total = countable_rooms(property, rt.name)
		if not total:
			continue
		pct = overbooking_allowance(property, rt.name)
		out_of_sale = rooms_out_of_sale(rt.name, nights)
		held = block_hold_by_night(property, rt.name, nights)
		for night in nights:
			rooms = total - out_of_sale[night]
			here = [r for r in stays.get(rt.name, ()) if _covers(r, night)]
			guests = Counter(r.guest for r in here)
			loose = [r for r in here if r.chance and guests[r.guest] == 1]
			row = {
				"date": night,
				"room_type": rt.name,
				"room_type_name": rt.room_type_name,
				"rooms": rooms,
				"on_books": len(here),
				"held_for_groups": held.get(night, 0),
				"unscored": sum(1 for r in here if r.chance is None),
				"expected_lost": round(sum(r.chance for r in loose), 1),
				"likely_lost": rooms_likely_lost([r.low for r in loose], walk_risk / 100),
				# as Reservation.validate_type_capacity counts it
				"allowance": int(rooms * (1 + pct / 100)) - rooms,
			}
			row["calibrated"] = not row["unscored"]
			row["safe_over"] = min(row["likely_lost"], row["allowance"])
			row["reason"] = _level_reason(row, walk_risk)
			out.append(row)
	return {"as_of": str(history.today), "walk_risk": walk_risk, "nights": out}


def _covers(r, night) -> bool:
	"""A stay holds its nights; a day-use stay holds its date."""
	first, night = getdate(r.check_in_date), getdate(night)
	return first <= night and (night < getdate(r.check_out_date) or night == first)


# -------------------------------------------------------- group pickup forecast


def _block_nights(group, block) -> dict[str, int]:
	from kamra.group_blocks import group_nights, parse_nightly

	nightly = parse_nightly(block.nightly_counts)
	return {
		n: nightly.get(n, cint(block.rooms_blocked))
		for n in group_nights(group.check_in_date, group.check_out_date)
	}


def _picked(blocked: dict[str, int], stays: list, day) -> int:
	"""Room nights of the block taken by the stays on the books at the end of `day`."""
	standing = [r for r in stays if _on_books(r, day)]
	return sum(min(rooms, sum(1 for r in standing if _covers(r, n))) for n, rooms in blocked.items())


def _groups(property: str, upcoming: bool, today) -> list:
	"""Confirmed groups with their blocks: those whose cutoff is still to come,
	or those of the last two years whose cutoff has passed."""
	from kamra.group_blocks import effective_cutoff

	since = today if upcoming else add_days(today, -GROUP_HISTORY_DAYS)
	groups = frappe.get_all(
		"Group Booking",
		filters={"property": property, "status": "Confirmed", "check_in_date": (">=", since)},
		fields=[
			"name",
			"group_name",
			"creation",
			"cutoff_date",
			"check_in_date",
			"check_out_date",
			"released_on",
		],
		order_by="check_in_date asc, name asc",
	)
	blocks: dict[str, list] = {}
	for b in frappe.get_all(
		"Group Room Block",
		filters={"parenttype": "Group Booking", "parent": ("in", [g.name for g in groups] or [""])},
		fields=["parent", "room_type", "rooms_blocked", "nightly_counts"],
		order_by="parent asc, idx asc",
	):
		blocks.setdefault(b.parent, []).append(b)
	out = []
	for g in groups:
		g.cutoff = effective_cutoff(g.cutoff_date, g.check_in_date)
		g.blocks = blocks.get(g.name, [])
		still_open = g.cutoff >= today and not g.released_on
		if g.blocks and (still_open if upcoming else g.cutoff < today):
			out.append(g)
	return out


def _late_pickup(past: list, stays: dict, days_out: int) -> tuple[int, float]:
	"""(past groups, the share of their rooms still open `days_out` days before
	the cutoff that was picked up by the cutoff)."""
	groups = still_open = later = 0
	for g in past:
		day = add_days(g.cutoff, -days_out)
		if getdate(g.creation) > day:
			continue
		groups += 1
		for b in g.blocks:
			blocked = _block_nights(g, b)
			mine = stays.get((g.name, b.room_type), [])
			then = _picked(blocked, mine, day)
			still_open += sum(blocked.values()) - then
			later += _picked(blocked, mine, g.cutoff) - then
	if not still_open:  # every block was already full by then
		return groups, 1.0
	return groups, min(max(later / still_open, 0.0), 1.0)


def _pickup_reason(f: dict) -> str:
	text = _("{0} of {1} room nights picked up, {2} days before the cutoff.").format(
		f["picked_up"], f["blocked"], f["days_to_cutoff"]
	)
	if not f["calibrated"]:
		return (
			text
			+ " "
			+ _("Not enough history: {0} of the {1} past groups needed.").format(f["past_groups"], MIN_GROUPS)
		)
	text += " " + _(
		"From this point {0} past groups filled {1}% of what was still open: expect {2} room nights."
	).format(f["past_groups"], f["late_pickup"], f["expected"])
	if f["release_rooms"]:
		text += " " + _("Rooms that can go back to sale before the cutoff: {0}.").format(f["release_rooms"])
	return text


@frappe.whitelist()
@require_perm("Property", "view_performance")
def group_pickup_forecast(property: str, group_booking: str | None = None) -> dict:
	"""How much of each confirmed group's block will be picked up by its cutoff,
	and how many rooms can go back to sale before then. For every block still
	held (or one `group_booking`): room nights blocked and picked up, the number
	expected at the cutoff, and `release_rooms`, open on every night of the
	block and not expected to fill. Learns from the property's confirmed groups
	of the last two years, as they stood the same number of days before their
	cutoff; `calibrated` is false, with no forecast, below 5 of them. Releases
	nothing. Read-only."""
	from kamra.group_blocks import unpicked_by_night

	today = getdate(get_business_date(property))
	upcoming = _groups(property, True, today)
	if group_booking:
		upcoming = [g for g in upcoming if g.name == group_booking]
		if not upcoming:
			frappe.throw(_("{0} holds no block at this property.").format(group_booking))
	past = _groups(property, False, today)
	stays: dict[tuple, list] = {}
	found = frappe.get_all(
		"Reservation",
		filters={
			"group_booking": ("in", [g.name for g in past] or [""]),
			"status": ("in", [*LIVE_STATUSES, "Checked Out", "No Show", "Cancelled"]),
		},
		fields=[
			"name",
			"group_booking",
			"room_type",
			"status",
			"creation",
			"cancelled_on",
			"cancellation_reason",
			"cancellation_note",
			"hold_expires_on",
			"check_in_date",
			"check_out_date",
		],
	)
	never_booked = _never_booked(found)
	for r in found:
		if _outcome_known(r, never_booked):
			stays.setdefault((r.group_booking, r.room_type), []).append(r)
	names = dict(
		frappe.get_all(
			"Room Type", filters={"property": property}, fields=["name", "room_type_name"], as_list=True
		)
	)
	out = []
	for g in upcoming:
		days_out = date_diff(g.cutoff, today)
		groups, share = _late_pickup(past, stays, days_out)
		calibrated = groups >= MIN_GROUPS
		for b in g.blocks:
			blocked = {n: rooms for n, rooms in _block_nights(g, b).items() if rooms}
			if not blocked:
				continue
			left = unpicked_by_night(g.name, b.room_type)
			still_open = sum(left[n] for n in blocked)
			total = sum(blocked.values())
			row = {
				"group_booking": g.name,
				"group_name": g.group_name,
				"room_type": b.room_type,
				"room_type_name": names.get(b.room_type, b.room_type),
				"check_in_date": str(g.check_in_date),
				"cutoff_date": str(g.cutoff),
				"days_to_cutoff": days_out,
				"calibrated": calibrated,
				"past_groups": groups,
				"blocked": total,
				"picked_up": total - still_open,
				"late_pickup": round(share * 100) if calibrated else None,
				"expected": round(total - still_open + share * still_open) if calibrated else None,
				"release_rooms": floor(min(left[n] for n in blocked) * (1 - share) + 1e-9)
				if calibrated
				else 0,
			}
			row["reason"] = _pickup_reason(row)
			out.append(row)
	return {"as_of": str(today), "min_groups": MIN_GROUPS, "blocks": out}
