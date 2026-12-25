"""Kamra's built-in engines (#555), one for each risk tier.

Each one reads what the screens read and acts through the function staff
call for the same change. None of them computes a price of its own: the
rate engine moves a night by a fixed step from the price pricing.py gives it,
inside the property's Rate Guardrails, and set_night_prices checks the rails
and the hurdle again before anything is written."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate, nowdate

from kamra.engines.base import Engine, Recommendation, source

# --------------------------------------------------------------- room allocation


def _allocation_confidence(p: dict) -> float:
	"""Sure when there was one fitting room and nothing to weigh; a VIP's
	room is a judgement call; otherwise each alternative left out lowers it."""
	if not p["needs_review"]:
		return 0.95
	if p["vip"]:
		return 0.6
	return round(max(0.6, 0.9 - 0.02 * p["alternatives"]), 2)


def allocation_recommend(property: str) -> list[Recommendation]:
	from kamra.allocation import suggest_allocation
	from kamra.business_date import get_business_date

	day = get_business_date(property)
	plan = suggest_allocation(property, day)
	return [
		Recommendation(
			subject=p["reservation"],
			confidence=_allocation_confidence(p),
			reason=_("Room {0} for {1}: {2}.").format(
				p["room_number"] or p["suggested_room"], p["guest_name"], p["why"]
			),
			action={"reservation": p["reservation"], "room": p["suggested_room"], "why": p["why"]},
			source_rows=[source("Reservation", p["reservation"]), source("Room", p["suggested_room"])],
			inputs={
				"date": str(day),
				"vip": p["vip"],
				"alternatives": p["alternatives"],
				"requests": p["prefs"],
				"needs_review": p["needs_review"],
			},
		)
		for p in plan["proposals"]
	]


def allocation_apply(property: str, action: dict) -> dict:
	from kamra.allocation import apply_allocation

	out = apply_allocation(property, [action])
	if out["skipped"]:
		frappe.throw(out["skipped"][0]["reason"])
	return {"outcome": out["executed"][0], "reverse": None}


# ------------------------------------------------------------------ demand rate

RATE_HORIZON = 14  # nights ahead, from the business date
HIGH_OCCUPANCY = 80.0  # at or above: raise
LOW_OCCUPANCY = 30.0  # at or below, inside LOW_WINDOW: lower
LOW_WINDOW = 7  # a cut far out only gives rooms away early
RATE_STEP = 0.10  # one step, up or down


def _rate_for_night(
	property: str, room_type, day, days_out: int, night: dict, rails: list
) -> Recommendation | None:
	"""One step up for a filling night, one down for an empty one close in,
	held inside the night's rail. Nights already priced by a person or by a
	rule (a season, a typed price, a hurdle tier, a package) are left alone."""
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	from kamra.localization import money_text
	from kamra.pricing import rail_for_day

	if night["season"] or night["demand"] or night["package"]:
		return None
	occ, current = flt(night["occupancy"]), flt(night["rate"])
	if current <= 0:
		return None
	if occ >= HIGH_OCCUPANCY:
		direction, strength = 1, (occ - HIGH_OCCUPANCY) / (100 - HIGH_OCCUPANCY)
	elif occ <= LOW_OCCUPANCY and days_out < LOW_WINDOW:
		direction, strength = -1, (LOW_OCCUPANCY - occ) / LOW_OCCUPANCY
	else:
		return None
	target = current * (1 + direction * RATE_STEP)
	rail = rail_for_day(rails, room_type.name, getdate(day).strftime("%a").lower())
	if rail:
		target = max(target, flt(rail.floor_price))
		if flt(rail.ceiling_price):
			target = min(target, flt(rail.ceiling_price))
	target = round(target, digits)
	if abs(target - current) < 0.01 * current:
		return None  # the rail leaves no room to move
	closeness = 1 - days_out / RATE_HORIZON
	rows = [source("Property", property), source("Room Type", room_type.name)]
	if rail:
		rows.append(source("Rate Guardrail", rail.name))
	return Recommendation(
		subject=f"{room_type.name}:{day}",
		confidence=round(0.5 + 0.3 * min(1.0, strength) + 0.2 * closeness, 2),
		hold=not rail,  # no Rate Guardrail bounds this night: a person decides
		reason=_("{0} is {1}% full on {2}: {3} {4} from {5} to {6}.").format(
			property,
			f"{occ:g}",
			day,
			_("raise") if direction > 0 else _("lower"),
			room_type.room_type_name,
			money_text(property, current),
			money_text(property, target),
		),
		action={"room_type": room_type.name, "date": str(day), "price": target},
		source_rows=rows,
		inputs={
			"occupancy": occ,
			"current_rate": current,
			"bar": night["bar"],
			"days_out": days_out,
			"guardrail": rail.name if rail else None,
		},
	)


def rate_recommend(property: str) -> list[Recommendation]:
	from kamra.api import _room_guardrails
	from kamra.business_date import get_business_date
	from kamra.pricing import forecast_occupancy
	from kamra.rates import explain_night

	start = getdate(get_business_date(property))
	days = [add_days(start, i) for i in range(RATE_HORIZON)]
	occupancy = {day: forecast_occupancy(property, day) for day in days}
	out = []
	for name in frappe.get_all(
		"Room Type", filters={"property": property, "disabled": 0}, pluck="name", order_by="name"
	):
		room_type = frappe.get_doc("Room Type", name)
		rails = _room_guardrails(property, name)
		for i, day in enumerate(days):
			night = explain_night(property, room_type, day, occupancy=occupancy[day])
			rec = _rate_for_night(property, room_type, day, i, night, rails)
			if rec:
				out.append(rec)
	return out


def rate_apply(property: str, action: dict) -> dict:
	from kamra.rates import set_night_prices

	night = {"room_type": action["room_type"], "date": action["date"]}
	out = set_night_prices(property, [night], price=action["price"])
	return {"outcome": out["nights"][0], "reverse": {**night, "price": action["price"]}}


def rate_reverse(property: str, payload: dict) -> dict:
	"""Take the night back to its own price - only while it still carries the
	engine's price: a price someone typed since is theirs."""
	from kamra.ledger import calc_digits, cent_tol
	digits = calc_digits(property)
	from kamra.rates import _calendar_seasons, clear_night_prices

	found = _calendar_seasons(property, payload["room_type"], payload["date"])
	held = found and frappe.db.get_value(
		"Season", found[0].name, ["adjustment_type", "adjustment_value"], as_dict=True
	)
	if (
		not held
		or held.adjustment_type != "Absolute"
		or abs(flt(held.adjustment_value) - flt(payload["price"])) > cent_tol(0.005, digits)
	):
		frappe.throw(_("The price of this night was changed after the engine set it; it is left as it is."))
	night = {"room_type": payload["room_type"], "date": payload["date"]}
	return clear_night_prices(property, [night])


# ------------------------------------------------------------- win-back message


def winback_recommend(property: str) -> list[Recommendation]:
	"""Past guests due a come-back message, at properties that don't already
	send them (Settings, Front Desk, thank-you and come-back messages)."""
	from kamra.guest_outreach import _channel, _stays, _winback_due
	from kamra.settings import get_setting

	if get_setting(property, "guest_outreach") != "Off":
		return []
	months = int(get_setting(property, "winback_months") or 6)
	out = []
	for r in _winback_due(property, nowdate(), months):
		if frappe.db.exists("Guest Outreach", {"dedupe_key": f"Win-back:{r.guest}:{r.stay_date}"}):
			continue
		g = frappe.db.get_value(
			"Guest",
			r.guest,
			["full_name", "phone", "email", "marketing_consent", "blacklisted"],
			as_dict=True,
		)
		if not g or not g.marketing_consent or g.blacklisted:
			continue
		channel, _to = _channel(property, "Win-back", g)
		if not channel:
			continue
		stays = _stays(property, r.guest)
		out.append(
			Recommendation(
				subject=r.guest,
				confidence=0.8 if stays > 1 else 0.6,
				reason=_(
					"{0} last stayed on {1} and agreed to hear from the hotel: "
					"send the come-back message by {2}."
				).format(g.full_name or r.guest, r.stay_date, channel),
				action={"guest": r.guest, "reservation": r.reservation, "stay_date": str(r.stay_date)},
				source_rows=[source("Guest", r.guest), source("Reservation", r.reservation)],
				inputs={"stays": stays, "channel": channel, "winback_months": months},
			)
		)
	return out


def winback_apply(property: str, action: dict) -> dict:
	"""Only ever run for a person who approved it (a guest-facing engine
	never acts on its own): the draft is made and sent through the review
	list's own approve, under that person's rights."""
	from kamra.guest_outreach import approve_outreach, queue

	name = queue(property, "Win-back", frappe._dict(action), send=False)
	if not name:
		frappe.throw(_("The message was not made: it exists already, or the guest withdrew consent."))
	out = approve_outreach(name)
	if not out["ok"]:
		frappe.throw(_("The message was not sent: {0}").format(out.get("error") or ""))
	return {"outcome": {"outreach": name, "status": out["status"]}, "reverse": None}


# ------------------------------------------------------ revenue advisors (#557)
# Advice only: every recommendation waits for a person, and approving it
# records that they acted on it. The numbers come from kamra.revenue_advice.


def advice_noted(property: str, action: dict) -> dict:
	return {"outcome": {"noted_by": frappe.session.user, **action}, "reverse": None}


def cancellation_recommend(property: str) -> list[Recommendation]:
	from kamra.revenue_advice import HIGH_RISK, cancellation_scores

	return [
		Recommendation(
			subject=s["reservation"],
			confidence=s["risk"],
			reason=_("{0} ({1}): {2} Ask for a deposit or reconfirm.").format(
				s["guest_name"] or s["reservation"], s["check_in_date"], s["reason"]),
			action={"reservation": s["reservation"], "advice": "deposit_or_reconfirm"},
			source_rows=[source("Reservation", s["reservation"])],
			inputs={"risk": s["risk"], "factors": s["factors"]},
			hold=True,
		)
		for s in cancellation_scores(property, 14)["stays"]
		if s["risk"] >= HIGH_RISK
	]


def overbooking_recommend(property: str) -> list[Recommendation]:
	from kamra.revenue_advice import overbooking_plan

	plan = overbooking_plan(property, 30)
	conf = 0.8 if plan["calibration"]["calibrated"] else 0.5
	return [
		Recommendation(
			subject=f"{property}:{n['date']}",
			confidence=conf,
			reason=n["reason"],
			action={"date": n["date"], "sell_over": n["advice"]},
			source_rows=[source("Property", property)],
			inputs={k: n[k] for k in ("rooms", "on_books", "expected_lost", "safe_over", "limit")},
			hold=True,
		)
		for n in plan["nights"]
		if n["advice"] > 0
	]


def group_recommend(property: str) -> list[Recommendation]:
	from kamra.revenue_advice import group_plan

	plan = group_plan(property)
	conf = 0.75 if plan["calibration"]["calibrated"] else 0.5
	return [
		Recommendation(
			subject=f"{b['group']}:{b['room_type']}",
			confidence=conf,
			reason=f"{b['group_name'] or b['group']}: {b['reason']}",
			action={"group": b["group"], "room_type": b["room_type"], "release": b["release"]},
			source_rows=[source("Group Booking", b["group"])],
			inputs={k: b[k] for k in ("blocked", "picked_up", "expected_final", "cutoff_date")},
			hold=True,
		)
		for b in plan["blocks"]
		if b["release"] > 0
	]


def chase_recommend(property: str) -> list[Recommendation]:
	from kamra.revenue_advice import chase_plan

	top = [a for a in chase_plan(property)["accounts"] if a["overdue"] > 0][:10]
	return [
		Recommendation(
			subject=a["account"],
			confidence=round(a["score"] / 100, 2),
			reason=_("Chase {0} ({1} of 10): {2}").format(a["company"], i + 1, a["reason"]),
			action={"account": a["account"], "advice": "chase"},
			source_rows=[source("City Ledger Account", a["account"])],
			inputs={"score": a["score"], "factors": a["factors"], "overdue": a["overdue"]},
			hold=True,
		)
		for i, a in enumerate(top)
	]


ENGINES: dict[str, Engine] = {
	e.id: e
	for e in (
		Engine(
			"room_allocation",
			"Room allocation",
			"ops",
			"Gives today's arrivals without a room the room that fits their requests best.",
			allocation_recommend,
			allocation_apply,
		),
		Engine(
			"demand_rate",
			"Demand pricing",
			"money",
			f"Moves a night's price {RATE_STEP:.0%} up when the house is {HIGH_OCCUPANCY:g}% full, "
			f"or down when it is under {LOW_OCCUPANCY:g}% full within {LOW_WINDOW} days, "
			"inside the Rate Guardrails.",
			rate_recommend,
			rate_apply,
			rate_reverse,
		),
		Engine(
			"winback_draft",
			"Come-back messages",
			"guest",
			"Drafts the come-back message to past guests who agreed to hear from the hotel. "
			"Always waits for a person to send it.",
			winback_recommend,
			winback_apply,
		),
		Engine(
			"cancellation_risk",
			"Cancellation risk",
			"ops",
			"Flags stays in the next 14 days likely to cancel, from lead time, channel, deposit, "
			"guest history and stay length. Advice only.",
			cancellation_recommend,
			advice_noted,
		),
		Engine(
			"overbooking_level",
			"Overbooking level",
			"money",
			"Per night, the rooms it is safe to sell over capacity from cancellation and no-show "
			"history, never past the property's overbooking allowance. Advice only.",
			overbooking_recommend,
			advice_noted,
		),
		Engine(
			"group_pickup",
			"Group pickup",
			"ops",
			"Forecasts each group block's final pickup and the rooms to release before its cutoff. "
			"Advice only.",
			group_recommend,
			advice_noted,
		),
		Engine(
			"receivables_chase",
			"Receivables chase order",
			"ops",
			"Ranks overdue company bills by amount, age, credit used and payment habit. Advice only.",
			chase_recommend,
			advice_noted,
		),
	)
}
