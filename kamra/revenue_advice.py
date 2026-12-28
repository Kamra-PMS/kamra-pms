"""Four advisors for revenue and finance (#557): cancellation risk per stay,
a safe overbooking level per night, group pickup and release advice, and
the order to chase company bills in.

Each one only reads. Every score comes with the factors behind it, and with
`calibration`: whether the numbers come from the property's own history or,
until it has enough, from standard starting values - and how much history
it has. They run as built-in engines too (kamra.engines.builtin), always
held for a person: the advice is the action.

The math lives in plain functions (odds, safe_overbooking, expected_pickup,
chase_points) so it can be checked without a site."""

from __future__ import annotations

import math

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate

from kamra.authz import require_perm
from kamra.business_date import get_business_date
from kamra.reservation_state import LIVE_STATUSES

HISTORY_DAYS = 365
MIN_STAYS = 50  # finished stays before cancellation and no-show rates are the property's own
MIN_GROUPS = 5  # finished groups before the pickup rate is the property's own
SMOOTHING = 10  # a small bucket leans this many stays' worth toward the house rate
DEFAULT_CANCEL_RATE = 0.15
DEFAULT_NO_SHOW_RATE = 0.03
DEFAULT_PICKUP = 0.8
SAFETY_Z = 1.28  # overbook only what would be washed out 9 times in 10
HIGH_RISK = 0.35  # from here the cancellation engine asks for a person to act

# Starting effects (relative risk) until the property's history replaces them
DEFAULT_EFFECTS = {
	"lead_time": {"0-7 days": 0.5, "8-30 days": 0.9, "31-90 days": 1.2, "over 90 days": 1.5},
	"channel": {"OTA": 1.6, "Walk-in": 0.2, "Phone": 0.8},
	"deposit": {"paid": 0.5, "none": 1.3},
	"guest": {"returning": 0.6, "first stay": 1.1},
	"stay_length": {"1 night": 1.1, "2-4 nights": 1.0, "5+ nights": 0.9},
}
FINISHED = ("Checked Out", "Checked In", "Cancelled", "No Show")


# ------------------------------------------------------------------ pure math


def odds(base: float, effects: list[float]) -> float:
	"""The base rate moved by each effect on the odds, so it stays in 0..1."""
	base = min(max(base, 0.001), 0.999)
	o = base / (1 - base)
	for e in effects:
		o *= e
	return min(max(round(o / (1 + o), 3), 0.001), 0.99)  # a score never claims certainty


def safe_overbooking(losses: list[float]) -> int:
	"""How many rooms over capacity can be sold when each booked stay is lost
	(cancelled or no-show) with its own chance: the expected wash less a
	safety margin. ponytail: normal approximation, fine from a dozen stays
	up; below that it rounds to 0, which is the safe answer."""
	mean = sum(losses)
	sd = math.sqrt(sum(p * (1 - p) for p in losses))
	return max(0, math.floor(mean - SAFETY_Z * sd))


def expected_pickup(blocked: int, picked: int, rate: float, days_to_arrival: int) -> int:
	"""Rooms a block is expected to end with: its pickup rate, never less
	than what is already picked up; from the day before arrival, what is
	picked up is what it ends with."""
	if days_to_arrival <= 1:
		return picked
	return max(picked, round(blocked * rate))


def chase_points(overdue: float, largest: float, aged: float, used: float | None,
                 days_since_paid: int | None) -> dict:
	"""0-100 to chase a company bill, out of four parts:
	amount (40) - its overdue against the largest overdue at the property,
	age (30) - the overdue's weighted age, 120 days and over counts in full,
	credit (15) - the balance against the credit limit,
	payment habit (15) - days since it last paid, 90 and over (or never) in full."""
	parts = {
		"amount": 40 * (overdue / largest if largest > 0 else 0),
		"age": 30 * min(1.0, aged / 120),
		"credit": 15 * min(1.0, used) if used is not None else 0,
		"payment_habit": 15 * (1.0 if days_since_paid is None else min(1.0, days_since_paid / 90)),
	}
	return {k: round(v, 1) for k, v in parts.items()}


# ------------------------------------------------------------ cancellation


def _lead_bucket(days: int) -> str:
	return ("0-7 days" if days <= 7 else "8-30 days" if days <= 30
	        else "31-90 days" if days <= 90 else "over 90 days")


def _features(r, returning: bool) -> dict:
	lead = (getdate(r.check_in_date) - getdate(r.creation)).days
	nights = max(1, (getdate(r.check_out_date) - getdate(r.check_in_date)).days)
	return {
		"lead_time": _lead_bucket(max(0, lead)),
		"channel": r.source or "Manual",
		"deposit": "paid" if flt(r.advance_paid) > 0 else "none",
		"guest": "returning" if returning else "first stay",
		"stay_length": "1 night" if nights == 1 else "2-4 nights" if nights <= 4 else "5+ nights",
	}


def _past_stays(property: str) -> dict[str, list]:
	"""{guest: check-in dates of the stays they finished here}"""
	out: dict[str, list] = {}
	for r in frappe.get_all("Reservation", filters={"property": property, "status": "Checked Out"},
	                        fields=["guest", "check_in_date"]):
		out.setdefault(r.guest, []).append(getdate(r.check_in_date))
	return out


def _returning(stays: dict, guest, before) -> bool:
	return any(d < getdate(before) for d in stays.get(guest, ()))


def calibration(property: str) -> dict:
	"""The property's cancellation and no-show rates and each factor's effect,
	from the stays due to arrive in the last year - or the starting values
	while it has fewer than MIN_STAYS of them."""
	today = getdate(get_business_date(property))
	rows = frappe.get_all(
		"Reservation",
		filters={"property": property, "status": ("in", FINISHED),
		         "check_in_date": ("between", [add_days(today, -HISTORY_DAYS), add_days(today, -1)])},
		fields=["name", "guest", "status", "source", "advance_paid", "creation",
		        "check_in_date", "check_out_date"])
	n = len(rows)
	if n < MIN_STAYS:
		return {"calibrated": False, "history": n, "needed": MIN_STAYS,
		        "cancel_rate": DEFAULT_CANCEL_RATE, "no_show_rate": DEFAULT_NO_SHOW_RATE,
		        "effects": DEFAULT_EFFECTS,
		        "note": _("Standard starting values: the property has {0} finished stays in the "
		                  "last year and needs {1} to use its own.").format(n, MIN_STAYS)}
	stays = _past_stays(property)
	cancelled = [r.status == "Cancelled" for r in rows]
	base = sum(cancelled) / n
	arrived = [r for r in rows if r.status != "Cancelled"]
	no_show = sum(r.status == "No Show" for r in arrived) / len(arrived) if arrived else 0
	counts: dict[str, dict[str, list[int]]] = {}
	for r, c in zip(rows, cancelled, strict=True):
		for factor, value in _features(r, _returning(stays, r.guest, r.check_in_date)).items():
			cell = counts.setdefault(factor, {}).setdefault(value, [0, 0])
			cell[0] += c
			cell[1] += 1
	effects = {
		factor: {value: round(((k + SMOOTHING * base) / (m + SMOOTHING)) / base, 2) if base else 1.0
		         for value, (k, m) in values.items()}
		for factor, values in counts.items()
	}
	return {"calibrated": True, "history": n, "needed": MIN_STAYS,
	        "cancel_rate": round(base, 3), "no_show_rate": round(no_show, 3), "effects": effects,
	        "note": _("From the property's own {0} stays due in the last year.").format(n)}


def _score(r, cal: dict, stays: dict) -> dict:
	feats = _features(r, _returning(stays, r.guest, r.check_in_date))
	factors = [{"factor": f, "value": v, "effect": cal["effects"].get(f, {}).get(v, 1.0)}
	           for f, v in feats.items()]
	p = odds(cal["cancel_rate"], [x["effect"] for x in factors])
	top = sorted(factors, key=lambda x: -abs(math.log(x["effect"] or 1)))[:2]
	reason = _("{0}% chance to cancel ({1}% for the house): {2}.").format(
		round(p * 100), round(cal["cancel_rate"] * 100),
		", ".join(f"{x['factor'].replace('_', ' ')} {x['value']} x{x['effect']:g}" for x in top))
	return {"reservation": r.name, "guest_name": r.guest_name, "check_in_date": str(r.check_in_date),
	        "check_out_date": str(r.check_out_date), "room_type": r.room_type,
	        "risk": p, "factors": factors, "reason": reason}


def _upcoming(property: str, start, end) -> list:
	return frappe.get_all(
		"Reservation",
		filters={"property": property, "status": ("in", ["Confirmed", "Held", "Pending Payment"]),
		         "check_in_date": ("between", [start, end])},
		fields=["name", "guest", "guest_name", "source", "advance_paid", "creation",
		        "check_in_date", "check_out_date", "room_type"],
		order_by="check_in_date")


def cancellation_scores(property: str, days: int = 30) -> dict:
	today = getdate(get_business_date(property))
	cal = calibration(property)
	stays = _past_stays(property)
	rows = [_score(r, cal, stays) for r in _upcoming(property, today, add_days(today, cint(days)))]
	rows.sort(key=lambda x: -x["risk"])
	return {"stays": rows, "calibration": cal}


# ------------------------------------------------------------- overbooking


def overbooking_plan(property: str, days: int = 30) -> dict:
	"""Per night: rooms, stays on the books, how many could still be lost, the
	rooms it is safe to sell over capacity, and the property's own limit."""
	today = getdate(get_business_date(property))
	nights = [add_days(today, i) for i in range(cint(days))]
	cal = calibration(property)
	stays = _past_stays(property)
	capacity = frappe.db.count("Room", {"property": property})
	pct = flt(frappe.db.get_value("Property", property, "overbooking_pct"))
	limit = int(capacity * pct / 100)
	live = frappe.get_all(
		"Reservation",
		filters={"property": property, "status": ("in", list(LIVE_STATUSES)),
		         "check_in_date": ("<=", nights[-1]), "check_out_date": (">", nights[0])},
		fields=["name", "guest", "guest_name", "status", "source", "advance_paid", "creation",
		        "check_in_date", "check_out_date", "room_type"])
	loss = {}
	for r in live:
		# a guest in house is not lost; one still to come may cancel or not turn up
		loss[r.name] = 0.0 if r.status == "Checked In" else round(
			1 - (1 - _score(r, cal, stays)["risk"]) * (1 - cal["no_show_rate"]), 3)
	out = []
	for night in nights:
		on = [r for r in live if getdate(r.check_in_date) <= night < getdate(r.check_out_date)]
		losses = [loss[r.name] for r in on]
		safe = safe_overbooking(losses)
		advice = min(safe, limit)
		out.append({
			"date": str(night), "rooms": capacity, "on_books": len(on),
			"expected_lost": round(sum(losses), 1), "safe_over": safe, "limit": limit,
			"advice": advice,
			"reason": _("{0} of {1} rooms booked; about {2} of them may cancel or not turn up: "
			            "sell up to {3} over (limit {4}).").format(
				len(on), capacity, f"{sum(losses):.1f}", advice, limit),
		})
	return {"nights": out, "overbooking_pct": pct, "calibration": cal}


# ------------------------------------------------------------ group pickup


def _block_size(row) -> int:
	from kamra.group_blocks import parse_nightly

	nightly = parse_nightly(row.nightly_counts)
	return max(nightly.values()) if nightly else cint(row.rooms_blocked)


def _picked(group: str, room_type: str | None = None) -> int:
	filters = {"group_booking": group, "status": ("in", [*LIVE_STATUSES, "Checked Out"])}
	if room_type:
		filters["room_type"] = room_type
	return frappe.db.count("Reservation", filters)


def pickup_rate(property: str) -> dict:
	"""The share of their blocks past groups ended up using."""
	today = getdate(get_business_date(property))
	ratios = []
	for g in frappe.get_all("Group Booking", filters={
			"property": property, "status": ("!=", "Cancelled"),
			"check_out_date": ("between", [add_days(today, -2 * HISTORY_DAYS), today])}, pluck="name"):
		blocked = sum(_block_size(r) for r in frappe.get_all(
			"Group Room Block", filters={"parent": g}, fields=["rooms_blocked", "nightly_counts"]))
		if blocked:
			ratios.append(min(1.0, _picked(g) / blocked))
	if len(ratios) < MIN_GROUPS:
		return {"calibrated": False, "history": len(ratios), "needed": MIN_GROUPS,
		        "pickup_rate": DEFAULT_PICKUP,
		        "note": _("Standard starting value: the property has {0} finished groups and needs "
		                  "{1} to use its own.").format(len(ratios), MIN_GROUPS)}
	rate = round(sum(ratios) / len(ratios), 3)
	return {"calibrated": True, "history": len(ratios), "needed": MIN_GROUPS, "pickup_rate": rate,
	        "note": _("Past {0} groups used {1}% of their blocks.").format(len(ratios), round(rate * 100))}


def group_plan(property: str) -> dict:
	from kamra.group_blocks import effective_cutoff

	today = getdate(get_business_date(property))
	cal = pickup_rate(property)
	fields = ["name", "group_name", "check_in_date", "cutoff_date"]
	has_released = frappe.db.has_column("Group Booking", "released_on")
	out = []
	for g in frappe.get_all("Group Booking", filters={
			"property": property, "status": "Confirmed", "check_in_date": (">=", today)},
			fields=[*fields, "released_on"] if has_released else fields, order_by="check_in_date"):
		if g.get("released_on"):
			continue
		cutoff = effective_cutoff(g.cutoff_date, g.check_in_date)
		days_out = (getdate(g.check_in_date) - today).days
		for row in frappe.get_all("Group Room Block", filters={"parent": g.name},
		                          fields=["room_type", "rooms_blocked", "nightly_counts"]):
			blocked = _block_size(row)
			if not blocked:
				continue
			picked = _picked(g.name, row.room_type)
			final = expected_pickup(blocked, picked, cal["pickup_rate"], days_out)
			release = max(0, blocked - final) if cutoff >= today else 0
			out.append({
				"group": g.name, "group_name": g.group_name, "room_type": row.room_type,
				"check_in_date": str(g.check_in_date), "cutoff_date": str(cutoff),
				"blocked": blocked, "picked_up": picked, "expected_final": final, "release": release,
				"reason": _("{0} of {1} picked up; expected to end at {2} ({3}% pickup): "
				            "release {4} before {5}.").format(
					picked, blocked, final, round(cal["pickup_rate"] * 100), release, cutoff)
				if release else _("{0} of {1} picked up; expected to end at {2}: keep the block.").format(
					picked, blocked, final),
			})
	return {"blocks": out, "calibration": cal}


# -------------------------------------------------------- receivables chase

AGE_DAYS = {"d1_30": 15, "d31_60": 45, "d61_90": 75, "d90p": 120}


def chase_plan(property: str) -> dict:
	from kamra.ledger import _account_position, _age_buckets, _netted, calc_digits
	from kamra.localization import money_text

	today = getdate(get_business_date(property))
	digits = calc_digits(property)
	accounts = []
	for a in frappe.get_all("City Ledger Account", filters={"property": property, "disabled": 0},
	                        fields=["name", "company", "credit_limit"]):
		pos = _account_position(a.name)
		balance = flt(pos["open_balance"]) - flt(pos["unapplied_credit"])
		if balance <= 0:
			continue
		# a disputed bill is not chased, as for payment reminders and the overdue
		# credit block; it is still owed, so it stays in the balance and credit used
		late = _age_buckets(
			[{**r, "outstanding": amt} for r, amt in _netted(pos["open_items"], pos["unapplied_credit"], digits)
			 if not r.get("disputed")], 0, today, digits)
		accounts.append((a, late, flt(pos["disputed"]), balance))
	largest = max([flt(late["overdue"]) for _a, late, _d, _b in accounts] or [0])
	# a reversed payment (a bounced cheque) and its reversal are not payments
	paid = {r.account: r for r in frappe.db.sql(
		"""SELECT account, MAX(posting_date) AS last, COUNT(*) AS n FROM `tabCity Ledger Entry`
		   WHERE property = %(property)s AND kind = 'Payment' AND posting_date >= %(since)s
		     AND credit > 0
		     AND name NOT IN (SELECT reverses FROM `tabCity Ledger Entry`
		                      WHERE property = %(property)s AND IFNULL(reverses, '') != '')
		   GROUP BY account""",
		{"property": property, "since": add_days(today, -HISTORY_DAYS)}, as_dict=True)}
	out = []
	for a, late, disputed, balance in accounts:
		overdue = flt(late["overdue"])
		aged = sum(flt(late[k]) * d for k, d in AGE_DAYS.items()) / overdue if overdue else 0
		used = balance / flt(a.credit_limit) if flt(a.credit_limit) else None
		p = paid.get(a.name)
		since = (today - getdate(p.last)).days if p else None
		parts = chase_points(overdue, largest, aged, used, since)
		out.append({
			"account": a.name, "company": a.company, "balance": balance, "overdue": overdue,
			"disputed": disputed,
			"average_days_overdue": round(aged), "credit_limit": flt(a.credit_limit),
			"credit_used": round(used, 2) if used is not None else None,
			"payments_last_year": cint(p.n) if p else 0, "days_since_payment": since,
			"score": round(sum(parts.values())), "factors": parts,
			"payment_history": _("{0} payments in the last year").format(p.n) if p and p.n >= 3
			else _("Too few payments in the last year to judge how it pays"),
			"reason": _("{0} overdue, about {1} days late; {2}; {3}.").format(
				money_text(property, overdue), round(aged),
				_("{0}% of its credit limit").format(round(used * 100)) if used is not None
				else _("no credit limit"),
				_("last paid {0} days ago").format(since) if since is not None
				else _("no payment in the last year"))
			+ (" " + _("{0} in dispute, not counted as overdue.").format(money_text(property, disputed))
			   if disputed else ""),
		})
	out.sort(key=lambda x: (-x["score"], -x["overdue"]))
	return {"accounts": out, "calibration": {
		"calibrated": True, "history": len(paid), "needed": 3,
		"note": _("Fixed weights: amount 40, age 30, credit used 15, payment habit 15. "
		          "Payment habit is read per company from its last year of payments.")}}


# ------------------------------------------------------------------ the API


@frappe.whitelist()
@require_perm("Property", "view_flash")
def cancellation_risk(property: str, days: int = 30) -> dict:
	"""Stays due to arrive in the next `days`, most likely to cancel first,
	each with its chance and the factors behind it."""
	return cancellation_scores(property, min(cint(days) or 30, 365))


@frappe.whitelist()
@require_perm("Property", "view_flash")
def overbooking_levels(property: str, days: int = 30) -> dict:
	"""Per night: the rooms it is safe to sell over capacity, from the stays
	on the books and how often stays like them are lost. Advice only."""
	return overbooking_plan(property, min(cint(days) or 30, 365))


@frappe.whitelist()
@require_perm("Property", "view_flash")
def group_pickup(property: str) -> dict:
	"""Per group block still to arrive: picked up, expected final pickup, and
	the rooms to release before the cutoff."""
	return group_plan(property)


@frappe.whitelist()
@require_perm("City Ledger Entry", "view_ledgers")
def receivables_chase(property: str) -> dict:
	"""Company bills in the order to chase them, each with its score parts."""
	return chase_plan(property)
