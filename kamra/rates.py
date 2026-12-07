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

import frappe
from frappe import _
from frappe.utils import add_days, date_diff, getdate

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
	from kamra.pricing import (_dec, active_season, apply_season, demand_adjust,
	                           forecast_occupancy, is_calendar_season, occupancy_rate,
	                           package_covering_date)
	bar = occupancy_rate(rt, adults, children, date, allow_small_group=small_ok)
	season = active_season(property, date, rt.name)
	after_season = apply_season(season, bar)
	occ = forecast_occupancy(property, date) if occupancy is None else occupancy
	# a night priced in the Rate calendar is final: the busy-house rule leaves it alone
	calendar = is_calendar_season(season)
	final, tier = ((after_season, None) if calendar else
	               demand_adjust(property, rt.name, date, after_season, occupancy=occ))
	pkg = package_covering_date(property, date, rt.name)
	return {
		"date": str(date),
		"bar": float(_dec(bar)),
		"season": _season_label(season) if season else None,
		"calendar_price": calendar,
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
		"occupancy": occ,
		"rate": float(_dec(final)),
	}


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


# -- typing a night's price in the Rate calendar -------------------------------
#
# A revenue manager clicks a night and types the price the room should sell for
# that night. It is kept as a one-night Absolute Season named
# "<CALENDAR_SEASON_PREFIX><room code> · <date>", so the quote, the booking page
# and the channel push read it like any season. The number is the room's own
# price, typed the way the property shows its prices: with the tax and the levy
# inside it or before it, by the property's settings. A night priced this way is
# final: busy-house and long-stay rules leave it alone (pricing.is_calendar_night).

# above the seasons a hotel makes for itself (typically 10 to 100), so a price
# typed for one night is the price of that night
CALENDAR_SEASON_PRIORITY = 1000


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


def _calendar_season(property: str, room_type: str, day: str) -> tuple[str, str | None]:
	"""(the season's name for this night, the Season record if it exists)."""
	from kamra.pricing import CALENDAR_SEASON_PREFIX
	code = frappe.db.get_value("Room Type", room_type, "room_type_code") or room_type
	name = f"{CALENDAR_SEASON_PREFIX}{code} · {day}"
	return name, frappe.db.get_value(
		"Season", {"property": property, "room_type": room_type, "season_name": name})


@frappe.whitelist(methods=["POST"])
@require_perm("Rate Plan", "set_rates")
def set_night_price(property: str, room_type: str, date: str, price) -> dict:
	"""Price one room type's night as typed (a Season named for the night; typing
	again changes it). The same limits as a price typed on New booking: above
	zero, at most 2 decimals, below the ceiling. `applies` says whether this
	season is the one pricing the night: a hotel season of the same room type
	with a higher priority still wins."""
	from kamra.booking_refs import resolve_room_type
	from kamra.localization import money_text
	from kamra.pricing import is_calendar_night, normalize_night_prices
	from kamra.savings import log_action
	from kamra.webhooks import emit_rate_overridden

	room_type = resolve_room_type(property, room_type)
	day = _night(date)
	rate = float(normalize_night_prices([{"date": day, "price": price}], day, add_days(day, 1))[day])
	name, existing = _calendar_season(property, room_type, day)
	fields = {"adjustment_type": "Absolute", "adjustment_value": rate,
	          "priority": CALENDAR_SEASON_PRIORITY, "start_date": day, "end_date": day,
	          "days_of_week": None, "disabled": 0}
	# the caller was checked above, as in set_room_rate
	if existing:
		season = frappe.get_doc("Season", existing)
		season.update(fields)
		season.save(ignore_permissions=True)
	else:
		season = frappe.get_doc({"doctype": "Season", "property": property, "room_type": room_type,
		                         "season_name": name, **fields}).insert(ignore_permissions=True)
	# no link to the Season in the log: a linked Season could never be deleted again
	log_action("set_night_price", property=property,
	           rationale=f"Set {name} to {money_text(property, rate)}")
	emit_rate_overridden(property, {
		"scope": "room_type", "season": season.name, "room_type": room_type, "rate": rate,
		"start_date": day, "end_date": day, "days_of_week": None, "reason": None})
	return {"season": season.name, "rate": rate,
	        "applies": is_calendar_night(property, day, room_type)}


@frappe.whitelist(methods=["POST"])
@require_perm("Rate Plan", "set_rates")
def clear_night_price(property: str, room_type: str, date: str) -> dict:
	"""Take a night back to what its room type's price and the hotel's own
	seasons say: removes the Season set_night_price made, and only that."""
	from kamra.booking_refs import resolve_room_type
	from kamra.savings import log_action

	room_type = resolve_room_type(property, room_type)
	name, existing = _calendar_season(property, room_type, _night(date))
	if existing:
		frappe.delete_doc("Season", existing, ignore_permissions=True)
		log_action("clear_night_price", property=property, rationale=f"Cleared {name}")
	return {"cleared": bool(existing)}
