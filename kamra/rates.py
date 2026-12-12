"""Seeing the rate: what a room costs on a date, and why.

Kamra prices a night in layers, all in code (kamra/pricing.py):

  BAR            the room type's base price for the guests (best available
                 rate, before anything else moves it)
  + season       a Season that covers the date (percent, amount or absolute)
  + demand       a Hurdle Rate tier when the house fills past a threshold
  = the night's rate
  + rate plan    a Rate Plan then scales the whole stay (corporate, package)
  - voucher      a Discount Voucher comes off the stay

This module only *explains* those layers for the screens (the rate calendar
and the booking dialog). It never decides a price: the numbers come from the
same pricing functions the quote uses, so what is shown is what is charged."""

from __future__ import annotations

import hashlib

import frappe
from frappe import _
from frappe.utils import add_days, date_diff, flt, getdate

from kamra.authz import assert_property_access, require_perm

RATE_ROLES = ("Front Desk", "Revenue Manager", "Hotel Admin", "Kamra Agent")


def _season_label(s) -> dict:
	unit = {"Percent": "%", "Amount": "", "Absolute": ""}.get(s.adjustment_type, "")
	sign = "+" if (s.adjustment_type != "Absolute" and float(s.adjustment_value or 0) >= 0) else ""
	text = (f"{sign}{float(s.adjustment_value):g}{unit}" if s.adjustment_type != "Absolute"
	        else f"set to {float(s.adjustment_value):g}")
	return {"name": s.name, "label": s.season_name, "change": text,
	        "type": s.adjustment_type, "value": float(s.adjustment_value or 0),
	        "applies_to": s.room_type or None}


def explain_night(property: str, rt, date, adults: int = 2, children: int = 0,
                  occupancy: float | None = None, small_ok: bool = True) -> dict:
	"""One night, layer by layer. `rt` is the Room Type document."""
	from kamra.pricing import (_dec, active_season, demand_adjust, forecast_occupancy,
	                           is_calendar_season, is_final_price, occupancy_rate,
	                           package_covering_date, seasoned_rate)
	bar = occupancy_rate(rt, adults, children, date, allow_small_group=small_ok)
	season = active_season(property, date, rt.name)
	after_season = seasoned_rate(season, rt, adults, children, date, allow_small_group=small_ok)
	occ = forecast_occupancy(property, date) if occupancy is None else occupancy
	raised, busy = demand_adjust(property, rt.name, date, after_season, occupancy=occ)
	# a price typed in the Rate calendar is final: the busy-house rule leaves it alone
	final, tier = (after_season, None) if is_final_price(season) else (raised, busy)
	pkg = package_covering_date(property, date, rt.name)
	return {
		"date": str(date),
		"bar": float(_dec(bar)),
		"season": _season_label(season) if season else None,
		# set here (a typed price or a percentage), so it can be taken back here
		"calendar_price": is_calendar_season(season),
		"package": {
			"name": pkg.name,
			"label": pkg.package_name,
			"flyer_image": pkg.flyer_image or None,
			"ota_strategy": pkg.ota_strategy,
			"ota_rate": float(pkg.ota_daily_rate or 0),
			"package_nights": int(getattr(pkg, "package_nights", None) or getattr(pkg, "minimum_nights", None) or 1),
			"min_nights": int(getattr(pkg, "package_nights", None) or getattr(pkg, "minimum_nights", None) or 1),
			"extra_night_percent": float(getattr(pkg, "extra_night_percent", 0) or 100),
			"extra_night_price": float(getattr(pkg, "extra_night_price", 0) or 0),
		} if pkg else None,
		"after_season": float(_dec(after_season)),
		"demand": ({"premium_pct": tier["premium_pct"], "min_rate": tier["min_rate"],
		            "from_occupancy": tier["occupancy_from"]} if tier else None),
		# the rule a percentage set on this night would meet, also under a typed price
		"busy_house": ({"premium_pct": busy["premium_pct"], "min_rate": busy["min_rate"]}
		               if busy else None),
		"occupancy": occ,
		"rate": float(_dec(final)),
	}


def _levy_on_top(property: str) -> bool:
	"""Does the hotel charge a room levy that its prices do not already hold?"""
	from kamra.pricing import levy_is_percent, rates_include_levy

	if rates_include_levy(property):
		return False
	prop = frappe.get_cached_doc("Property", property)
	if levy_is_percent(prop):
		return flt(prop.get("room_levy_percent")) > 0
	# a fixed levy (city tax): the property's amount, or a room type's own
	return flt(prop.get("room_levy_amount")) > 0 or bool(frappe.db.exists(
		"Room Type", {"property": property, "disabled": 0, "room_levy_amount": (">", 0)}))


@frappe.whitelist()
@require_perm("Rate Plan", "view_rates")
def rate_calendar(property: str, from_date: str | None = None, days: int = 14,
                  adults: int = 2, children: int = 0):
	"""Every room type's rate for each of the next `days` dates, with what
	moved it. A room type's own days are read with the same functions the
	quote uses; nothing here sets a price."""
	assert_property_access(property)
	from kamra.pricing import (
		forecast_occupancy,
		rates_include_levy,
		rates_include_tax,
		restriction_rules,
		rules_on,
		small_group_allows_stay,
	)
	start = getdate(from_date) if from_date else getdate(frappe.utils.nowdate())
	days = max(1, min(int(days or 14), 31))
	dates = [add_days(start, i) for i in range(days)]
	occ = {str(d): forecast_occupancy(property, d) for d in dates}
	rows = []
	for rt in frappe.get_all("Room Type", filters={"property": property, "disabled": 0},
	                         pluck="name", order_by="base_price asc"):
		doc = frappe.get_doc("Room Type", rt)
		rules = restriction_rules(property, rt, None, dates[0], dates[-1], any_plan=True)
		nights = []
		for d in dates:
			small_ok = small_group_allows_stay(doc, d, add_days(d, 1))
			night = explain_night(property, doc, d, int(adults), int(children),
			                      occupancy=occ[str(d)], small_ok=small_ok)
			# every plan's Rate Restrictions on this date (#530); blank plan = all
			night["restrictions"] = [{
				"name": r.restriction_name, "rate_plan": r.rate_plan or None,
				"min_nights": int(r.min_nights or 0), "max_nights": int(r.max_nights or 0),
				"closed_to_arrival": bool(r.closed_to_arrival),
				"closed_to_departure": bool(r.closed_to_departure),
				"stop_sell": bool(r.stop_sell)} for r in rules_on(rules, d)]
			nights.append(night)
		rows.append({"room_type": doc.name, "code": doc.room_type_code,
		             "name": doc.room_type_name, "base_price": float(doc.base_price or 0),
		             "nights": nights})
	return {"from": str(start), "days": days, "tax_inclusive": bool(rates_include_tax(property)),
	        "levy_inclusive": bool(rates_include_levy(property)),
	        "levy_on_top": _levy_on_top(property),
	        "adults": int(adults), "room_types": rows,
	        # the screen shows its price editor to whoever may set room rates
	        "can_edit": _can_set_rates()}


@frappe.whitelist()
@require_perm("Rate Plan", "view_rates")
def rate_options(property: str, room_type: str, check_in_date: str, check_out_date: str,
                 adults: int = 2, children: int = 0, meal_plan: str | None = None,
                 voucher_code: str | None = None):
	"""For the booking dialog: this stay night by night (BAR, season,
	demand), the whole stay under each active rate plan against the plain
	rate, and what the voucher would do. Each total is a real quote."""
	assert_property_access(property)
	from kamra.pricing import quote, small_group_allows_stay, validate_voucher
	rt = frappe.get_doc("Room Type", room_type)
	if rt.property != property:
		frappe.throw(_("That room type is not at this property."))
	nights = date_diff(check_out_date, check_in_date)
	if nights < 0:
		frappe.throw(_("Check-out cannot be before check-in."))
	small_ok = small_group_allows_stay(rt, check_in_date, check_out_date)
	night_rows = [explain_night(property, rt, add_days(check_in_date, i), int(adults), int(children),
	                            small_ok=small_ok) for i in range(max(nights, 1))]

	def total(rate_plan=None, voucher=None):
		q = quote(property, room_type, check_in_date, check_out_date, int(adults), int(children),
		          meal_plan or None, rate_plan, voucher, check_voucher_limits=False,
		          check_restrictions=False)
		return {"room_total": q["room_total"], "amount_after_tax": q["amount_after_tax"],
		        "discount": q.get("discount", 0)}

	from kamra.pricing import stay_restriction_error
	plain = total()
	plain["restriction"] = stay_restriction_error(property, room_type, None,
	                                              check_in_date, check_out_date)
	plans = []
	for rp in frappe.get_all("Rate Plan", filters={"property": property, "disabled": 0},
	                         fields=["name", "rate_plan_name", "code", "modifier_type",
	                                 "modifier_value", "is_default"], order_by="rate_plan_name"):
		t = total(rp.name)
		plans.append({
			"name": rp.name, "label": rp.rate_plan_name, "code": rp.code,
			"modifier": f"{rp.modifier_type} {float(rp.modifier_value or 0):g}",
			"room_total": t["room_total"], "amount_after_tax": t["amount_after_tax"],
			"vs_plain": round(t["room_total"] - plain["room_total"], 2),
			# a plan whose stay restrictions this stay breaks: the booking refuses it
			"restriction": stay_restriction_error(property, room_type, rp.name,
			                                      check_in_date, check_out_date),
		})
	voucher = None
	if (voucher_code or "").strip():
		code = voucher_code.strip().upper()
		try:
			v = validate_voucher(property, code, max(nights, 1))
			t = total(None, code)
			voucher = {"code": code, "valid": True, "discount": t["discount"],
			           "kind": v.discount_type, "value": float(v.value or 0)}
		except frappe.ValidationError as e:
			voucher = {"code": code, "valid": False, "reason": str(e)}
	from kamra.pricing import rates_include_levy, rates_include_tax
	return {"nights": night_rows, "plain": plain, "plans": plans, "voucher": voucher,
	        # the basis of every nightly figure above (and of a typed night price)
	        "tax_inclusive": bool(rates_include_tax(property)),
	        "levy_inclusive": bool(rates_include_levy(property))}


# -- pricing nights in the Rate calendar ---------------------------------------
#
# A revenue manager clicks a night and types the price the room should sell for
# that night, or a percentage. Either is kept as a one-night Season named
# "<CALENDAR_SEASON_PREFIX><room code> · <date>" (pricing.is_calendar_season),
# so the quote, the booking page and the channel push read it like any season.
#
# A typed price is an Absolute season: the room's own price, typed the way the
# property shows its prices (tax and levy inside it or before it), with extra
# adults and children on top (pricing.seasoned_rate), and final: busy-house and
# long-stay rules leave it alone (pricing.is_final_price). A percentage is a
# Percent season and behaves as every Percent season does: of the BAR, in place
# of any other season on the night, with nothing rounded, and busy-house and
# long-stay rules still applying.
#
# Both have to fit the Rate Guardrails, as set_room_rate does, and a typed price
# also the busy house's minimum.

# what the calendar can send in one go, and how long past nights are kept
MAX_NIGHTS_PER_SAVE = 400
CALENDAR_SEASON_KEEP_DAYS = 90


def _can_set_rates() -> bool:
	"""Whoever holds Rate Plan "set_rates" (Role Permission Manager): the same
	people who may set room rates through set_room_rate."""
	return bool(frappe.has_permission("Rate Plan", "set_rates", ignore_share_permissions=True))


def _night(date) -> str:
	try:
		day = getdate(date) if date else None
	except Exception:
		day = None
	if not day:
		frappe.throw(_("{0} is not a valid night.").format(date), frappe.ValidationError)
	return str(day)


def _room_code(room_type: str) -> str:
	return frappe.db.get_value("Room Type", room_type, "room_type_code") or room_type


def _calendar_rows(filters: dict) -> list:
	"""The Seasons matching `filters` that the calendar wrote."""
	from kamra.pricing import CALENDAR_SEASON_PREFIX, CALENDAR_SEASON_PRIORITY, is_calendar_season

	rows = frappe.get_all(
		"Season",
		filters={**filters, "priority": CALENDAR_SEASON_PRIORITY,
		         "season_name": ("like", f"{CALENDAR_SEASON_PREFIX}%")},
		fields=["name", "season_name", "room_type", "start_date", "end_date", "priority"],
		order_by="creation asc")
	return [r for r in rows if is_calendar_season(r)]


def _calendar_seasons(property: str, room_type: str, day: str) -> list:
	"""One night's calendar Seasons: none, or one (more only if two were made
	before one night could hold a single one)."""
	return _calendar_rows({"property": property, "room_type": room_type,
	                       "start_date": day, "end_date": day})


def _new_season_id(room_type: str, day: str) -> str | None:
	"""The record id of a night's calendar Season. It follows from the room type
	and the night, so the database itself lets a night have only one, however
	many people save at once. None (an ordinary id) if somebody has since turned
	that record into a season of their own."""
	key = hashlib.sha256(f"{room_type}\n{day}".encode()).hexdigest()[:16]
	wanted = f"SEA-CAL-{key}"
	return None if frappe.db.exists("Season", wanted) else wanted


def _write_season(property: str, room_type: str, day: str, fields: dict) -> str:
	"""Create or change the night's calendar Season; returns its record id."""
	from kamra.pricing import CALENDAR_SEASON_PREFIX

	found = _calendar_seasons(property, room_type, day)
	try:
		# the caller was checked above, as in set_room_rate
		if found:
			season = frappe.get_doc("Season", found[0].name)
			season.update(fields)
			season.save(ignore_permissions=True)
			for extra in found[1:]:
				frappe.delete_doc("Season", extra.name, ignore_permissions=True)
		else:
			season = frappe.get_doc({
				"doctype": "Season", "property": property, "room_type": room_type,
				"season_name": f"{CALENDAR_SEASON_PREFIX}{_room_code(room_type)} · {day}",
				**fields,
			}).insert(ignore_permissions=True, set_name=_new_season_id(room_type, day))
	except (frappe.DuplicateEntryError, frappe.QueryDeadlockError, frappe.TimestampMismatchError):
		frappe.clear_messages()
		frappe.throw(_("Somebody else is pricing this night. Try again."), frappe.ValidationError)
	return season.name


def _save_season(property: str, room_type: str, day: str, kind: str, value: float) -> dict:
	"""Write one night's calendar Season: `kind` "Absolute" (the typed price) or
	"Percent". The value is already checked, the room type resolved and the
	caller allowed to set rates. `rate` is what the night sells for now."""
	from kamra.localization import money_text
	from kamra.pricing import CALENDAR_SEASON_PRIORITY, is_calendar_night, small_group_allows_stay
	from kamra.savings import log_action
	from kamra.webhooks import emit_rate_overridden

	season = _write_season(property, room_type, day, {
		"adjustment_type": kind, "adjustment_value": value,
		"priority": CALENDAR_SEASON_PRIORITY, "start_date": day, "end_date": day,
		"days_of_week": None, "disabled": 0})
	# read the night back as the calendar does, for its default party of two
	doc = frappe.get_doc("Room Type", room_type)
	night = explain_night(property, doc, getdate(day),
	                      small_ok=small_group_allows_stay(doc, getdate(day), add_days(day, 1)))
	if kind == "Percent":
		price, change = night["after_season"], f"{value:+g}%"
	else:
		price, change = value, money_text(property, value)
	# no link to the Season in the log: a linked Season could never be deleted again
	name = frappe.db.get_value("Season", season, "season_name")
	log_action("set_night_price", property=property, rationale=f"Set {name} to {change}")
	emit_rate_overridden(property, {
		"scope": "room_type", "season": season, "room_type": room_type, "rate": price,
		"start_date": day, "end_date": day, "days_of_week": None, "reason": None})
	return {"season": season, "rate": night["rate"],
	        "applies": is_calendar_night(property, day, room_type)}


def _clear_night(property: str, room_type: str, day: str) -> bool:
	from kamra.savings import log_action

	found = _calendar_seasons(property, room_type, day)
	for season in found:
		frappe.delete_doc("Season", season.name, ignore_permissions=True)
	if found:
		log_action("clear_night_price", property=property,
		           rationale=f"Cleared {found[0].season_name}")
	return bool(found)


def _checked_price(day: str, price) -> float:
	"""The limits of a price typed on New booking: above zero, at most 2
	decimals, below the ceiling."""
	from kamra.pricing import normalize_night_prices

	return float(normalize_night_prices([{"date": day, "price": price}], day, add_days(day, 1))[day])


def _picked_nights(property: str, nights) -> list[tuple[str, str]]:
	"""[{room_type, date}, ...] (a JSON string works too) as (room type, night)
	pairs, each once, in the order given. Anything else is refused whole."""
	from kamra.booking_refs import resolve_room_type

	if isinstance(nights, str):
		try:
			nights = frappe.parse_json(nights)
		except Exception:
			nights = None
	if (not isinstance(nights, (list, tuple)) or not nights
	        or not all(isinstance(n, dict) and set(n) == {"room_type", "date"} for n in nights)):
		frappe.throw(_("nights must be a list of {room_type, date}."), frappe.ValidationError)
	if len(nights) > MAX_NIGHTS_PER_SAVE:
		frappe.throw(_("Price at most {0} nights at once.").format(MAX_NIGHTS_PER_SAVE),
		             frappe.ValidationError)
	room_types: dict = {}
	picked: dict = {}
	for n in nights:
		given = n["room_type"]
		if given not in room_types:
			room_types[given] = resolve_room_type(property, given)
		picked[(room_types[given], _night(n["date"]))] = None
	return list(picked)


def _assert_priceable_dates(property: str, picked: list) -> None:
	"""A price is set from the business date as far ahead as the channel push
	reaches."""
	from kamra.business_date import get_business_date
	from kamra.channel_ari import ARI_HORIZON_DAYS

	first = getdate(get_business_date(property))
	last = getdate(add_days(first, ARI_HORIZON_DAYS - 1))
	if any(not first <= getdate(day) <= last for _rt, day in picked):
		frappe.throw(_("Only nights from {0} to {1} can be priced.").format(first, last),
		             frappe.ValidationError)


def _assert_allowed_rates(property: str, picked: list, changes: list) -> None:
	"""Refuse what set_room_rate would refuse: a rate outside the Rate
	Guardrails, or a typed one under the busy house's minimum. A percentage has
	to fit the rails both as the season's own price and as the night then sells,
	for two adults; the busy-house rule itself keeps it above its minimum."""
	from kamra.api import _assert_above_hurdle, _assert_within_guardrails, _room_guardrails
	from kamra.pricing import (_dec, demand_adjust, occupancy_rate,
	                           small_group_allows_stay)

	rails: dict = {}
	room_docs: dict = {}
	for (room_type, day), (kind, value) in zip(picked, changes):
		if room_type not in rails:
			rails[room_type] = _room_guardrails(property, room_type)
			room_docs[room_type] = frappe.get_doc("Room Type", room_type)
		rt = room_docs[room_type]
		if kind == "Percent":
			if not rails[room_type]:
				continue
			bar = occupancy_rate(rt, 2, 0, getdate(day), allow_small_group=small_group_allows_stay(
				rt, getdate(day), add_days(day, 1)))
			price = bar * (1 + _dec(value) / 100)
			selling, _tier = demand_adjust(property, room_type, day, price)
			amounts = (float(price), float(selling))
		else:
			amounts = (value,)
		for amount in amounts:
			_assert_within_guardrails(rails[room_type], room_type, amount, day, day, property,
			                          night=f"{rt.room_type_code} {day}")
		if kind != "Percent":
			_assert_above_hurdle(property, room_type, day, value)


def _percent(value):
	"""A raise (or, below zero, a cut) in percent, as a Decimal."""
	from decimal import Decimal

	try:
		percent = None if isinstance(value, bool) else Decimal(str(value).strip())
	except Exception:
		percent = None
	if percent is None or not percent.is_finite() or not percent or not -100 < percent <= 1000:
		frappe.throw(_("Give a percentage between -100 and 1000, other than zero."),
		             frappe.ValidationError)
	return percent


@frappe.whitelist(methods=["POST"])
@require_perm("Rate Plan", "set_rates")
def set_night_prices(property: str, nights, price=None, percent=None) -> dict:
	"""Price one or many nights, each [{room_type, date}], with a Season named
	for the night (setting it again changes it): either one `price` for all of
	them, with the limits of a price typed on New booking (above zero, at most 2
	decimals, below the ceiling), or a `percent` that goes on each night as a
	Percent season, taken from its BAR. At most 400 nights, from the business
	date up to 500 days ahead, inside the Rate Guardrails (and, for a price, the
	hurdle minimum). Every night is checked before any is written. `applies`
	says whether that season is the one pricing the night: a hotel season of the
	same room type with a higher priority still wins."""
	picked = _picked_nights(property, nights)
	if (price in (None, "")) == (percent in (None, "")):
		frappe.throw(_("Give a price or a percentage, one of the two."), frappe.ValidationError)
	if percent in (None, ""):
		changes = [("Absolute", _checked_price(day, price)) for _rt, day in picked]
	else:
		changes = [("Percent", float(_percent(percent)))] * len(picked)
	_assert_priceable_dates(property, picked)
	_assert_allowed_rates(property, picked, changes)
	saved = []
	for (room_type, day), (kind, value) in zip(picked, changes):
		out = _save_season(property, room_type, day, kind, value)
		saved.append({"room_type": room_type, "date": day, "rate": out["rate"],
		              "applies": out["applies"]})
	return {"nights": saved}


@frappe.whitelist(methods=["POST"])
@require_perm("Rate Plan", "set_rates")
def clear_night_prices(property: str, nights) -> dict:
	"""Take nights back to what the room type's price and the hotel's own
	seasons say: removes the Seasons set_night_prices made, and only those.
	`cleared` counts the nights."""
	return {"cleared": sum(_clear_night(property, room_type, day)
	                       for room_type, day in _picked_nights(property, nights))}


def expire_past_night_prices() -> int:
	"""Daily (hooks.py): remove the Seasons the calendar made for nights more
	than CALENDAR_SEASON_KEEP_DAYS before the business date, so they do not pile
	up. A hotel's own seasons are never touched. A night an open stay of that
	room type still covers is kept: a stay booked before rates were locked is
	priced from the season when it is billed."""
	from kamra.business_date import get_business_date

	removed = 0
	for property in frappe.get_all("Property", pluck="name"):
		before = add_days(get_business_date(property), -CALENDAR_SEASON_KEEP_DAYS)
		for season in _calendar_rows({"property": property, "end_date": ("<", before)}):
			if frappe.db.exists("Reservation", {
				"property": property, "room_type": season.room_type,
				"status": ("in", ["Confirmed", "Checked In"]),
				"check_in_date": ("<=", season.start_date),
				"check_out_date": (">=", season.start_date),
			}):
				continue
			frappe.delete_doc("Season", season.name, ignore_permissions=True)
			removed += 1
	return removed


SIMULATE_MAX_DAYS = 31


@frappe.whitelist()
@require_perm("Hurdle Rate", "manage_hurdles")
def simulate_demand(property: str, room_type: str, from_date: str,
                    to_date: str | None = None) -> dict:
	"""Try the busy-house rules (Hurdle Rate tiers) without saving anything:
	for each date, the room type's rate for two adults before the rules,
	the price at 0% occupancy and at each tier's threshold, and the price at
	the occupancy on the books today. The prices come from the same
	demand_adjust the quote uses. A price typed in the Rate calendar is
	final, so the rules leave it alone (`typed_price`)."""
	from kamra.pricing import (_dec, active_season, demand_adjust, forecast_occupancy,
	                           is_final_price, seasoned_rate)
	rt = frappe.get_doc("Room Type", room_type)
	if rt.property != property:
		frappe.throw(_("This room type belongs to another property."), frappe.PermissionError)
	start, end = getdate(from_date), getdate(to_date or from_date)
	days = date_diff(end, start) + 1
	if days < 1:
		frappe.throw(_("The end date is before the start date."))
	if days > SIMULATE_MAX_DAYS:
		frappe.throw(_("Pick {0} days or fewer.").format(SIMULATE_MAX_DAYS))
	thresholds = frappe.get_all(
		"Hurdle Rate", filters={"property": property, "disabled": 0,
		                        "room_type": ("in", [room_type, "", None])},
		pluck="occupancy_from")
	levels = sorted({0.0, *(float(x) for x in thresholds)})

	def price(day, base, final, occ):
		return round(float(base if final else demand_adjust(
			property, room_type, day, base, occupancy=occ)[0]), 2)

	rows = []
	for i in range(days):
		day = add_days(start, i)
		season = active_season(property, day, room_type)
		base = _dec(seasoned_rate(season, rt, 2, 0, day))
		final = is_final_price(season)
		occ = forecast_occupancy(property, day)
		rows.append({"date": str(day), "base": round(float(base), 2), "typed_price": final,
		             "occupancy": occ, "price": price(day, base, final, occ),
		             "prices": [price(day, base, final, lvl) for lvl in levels]})
	return {"property": property, "room_type": room_type, "levels": levels, "days": rows}
