"""Kamra's pricing engine.

Deterministic by design: agents and humans both get quotes from this module;
no LLM ever computes money. Resolution order per night:
  season-adjusted occupancy rate -> long-stay discount -> early-bird or
  last-minute discount (both above the guardrail floor)
  -> rate-plan modifier -> meal plan -> voucher discount -> tax.
"""

import functools
import re
import unicodedata
from decimal import Decimal

import frappe
from frappe import _
from frappe.utils import add_days, cint, date_diff, flt, getdate, nowdate

from kamra.localization import default_currency, pack_for


def _dec(v) -> Decimal:
	return Decimal(str(v or 0))


def pet_charge_amount(prop, pets: int, nights: int) -> Decimal:
	"""What the property charges for this many pets over the stay, before
	tax. Per stay by default - most homestays charge once per pet, not per
	night - with Per night for the ones that price it like a room."""
	pets = max(0, cint(pets))
	if not pets:
		return Decimal(0)
	if not cint(prop.get("pets_allowed")):
		frappe.throw("This property does not accept pets.")
	amount = _dec(prop.get("pet_charge")) * pets
	if (prop.get("pet_charge_basis") or "Per stay") == "Per night":
		amount *= max(cint(nights), 1)
	return amount


def small_group_allows_stay(rt, check_in, check_out) -> bool:
	"""Does the small-group rate survive this particular stay?

	Properties that price small parties per head usually mean it midweek
	only, and treat a stay that touches a weekend as a weekend stay
	throughout - you cannot have two nights of a villa at the per-head rate
	because the first one happened to be a Thursday. `small_group_whole_stay`
	says so: every night has to fall on a small-group day, or the rate is off
	for the whole booking.

	Off (the default), each night is judged on its own, which is what a
	property wanting a simple midweek discount expects.
	"""
	if not rt.get("small_group_whole_stay"):
		return True
	days = rt.get("small_group_days")
	if not days:
		return True
	nights = max(1, int(date_diff(check_out, check_in) or 0))
	return all(
		days_cover(days, getdate(add_days(check_in, i)).strftime("%a").lower())
		for i in range(nights)
	)


def _small_group_rate(rt, adults: int, date=None) -> Decimal | None:
	"""Per-person rate for a party smaller than the room type's small-group
	threshold, or None when the rule does not apply.

	Whole-place lets (villas, homestays) often price a small midweek party
	per head rather than charging the full house rate - "under 5 guests, 4,000
	each". Kamra's standard model only ever ADDS for guests beyond base
	occupancy, so without this a party of three pays the eight-person rate.

	`small_group_days` scopes the rule to the days it applies on (blank = every
	day), which is what keeps a midweek-only rule from undercutting the weekend
	house rate. With no date in hand the rule is treated as day-agnostic.
	"""
	threshold = int(rt.get("small_group_max_adults") or 0)
	per_adult = _dec(rt.get("small_group_price_per_adult"))
	if not threshold or not per_adult or adults >= threshold:
		return None
	if date is not None and not days_cover(
			rt.get("small_group_days"), getdate(date).strftime("%a").lower()):
		return None
	return adults * per_adult


def _extra_adult_charge(rt, adults: int) -> Decimal:
	"""What guests beyond the base occupancy add, up to the room's capacity.

	The rate card only covers the room as sold - base occupancy plus the
	extra adults it can take. Anyone beyond the stated capacity is there by
	arrangement, on a mattress on the floor, and what they cost is agreed
	with the guest rather than read off a rate card. That amount lives on the
	booking (`over_capacity_charge`), so the engine stops at capacity and does
	not invent a price for people it was never asked about.
	"""
	base = int(rt.base_occupancy or 2)
	cap = int(rt.get("adults_capacity") or 0)
	billable = min(adults, cap) if cap else adults
	extra = max(0, billable - base)
	return extra * _dec(rt.extra_adult_price)


def occupancy_rate(rt, adults: int, children: int, date=None,
                   allow_small_group: bool = True) -> Decimal:
	"""Nightly room rate for a party, from Room Type occupancy pricing.

	`date` is optional and only used by the small-group rule, so every existing
	caller keeps its behaviour; pass the night being priced to honour
	`small_group_days`. `allow_small_group=False` switches that rate off for
	the whole stay - see small_group_allows_stay().
	"""
	adults = max(1, int(adults or 1))
	children = int(children or 0)

	# Where children fill the base occupancy alongside adults, they also
	# decide whether the party is a small group: four adults and two children
	# are six guests, not a party of four with two extras.
	counts_children = bool(rt.get("children_within_base_occupancy"))
	guests = adults + children if counts_children else adults
	small = _small_group_rate(rt, guests, date) if allow_small_group else None
	if small is not None and counts_children:
		return small  # every guest, child or adult, is in the per-head price
	if small is not None:
		rate = small
	elif adults == 1 and rt.single_occupancy_price:
		rate = _dec(rt.single_occupancy_price)
	else:
		rate = _dec(rt.base_price)
		rate += _extra_adult_charge(rt, adults)

	# children between free_child_age and child_age_limit pay child_price;
	# the API treats older children as adults upstream.
	rate += _child_charge(rt, adults, children, priced_per_head=small is not None)
	return rate


def _child_charge(rt, adults: int, children: int,
                  priced_per_head: bool = False) -> Decimal:
	"""What the children in a party add to the nightly rate.

	By default every child is charged, which suits a room sold per person.
	A whole-place let is different: the rate buys the house up to its base
	occupancy, so a family of six adults and two children in a house that
	sleeps eight has already paid for all eight - charging the children again
	bills the same beds twice. `children_within_base_occupancy` switches to
	that reading, where children fill the base occupancy alongside adults and
	only the guests beyond it are charged.

	A small-group rate is already per head, so every child is charged there
	whichever way the flag is set.
	"""
	per_child = _dec(rt.child_price)
	if not children or not per_child:
		return Decimal(0)
	if priced_per_head or not rt.get("children_within_base_occupancy"):
		return children * per_child
	base = int(rt.base_occupancy or 2)
	# adults take the base occupancy first; children fill what is left
	free_seats = max(0, base - adults)
	return max(0, children - free_seats) * per_child


def party_by_age(rt, adults: int, child_ages) -> tuple[int, int, int]:
	"""Split a party's children by the room type's age bands.

	Returns (adults, children, infants). A child at or under `free_child_age`
	is an infant: free, and not counted toward the price tier or the room's
	capacity. Above `child_age_limit` a child is charged as an adult.
	"""
	free_age = rt.get("free_child_age")
	free_age = 5 if free_age is None else int(free_age)
	limit = rt.get("child_age_limit")
	limit = 11 if limit is None else int(limit)
	ages = [int(a) for a in (child_ages or []) if str(a).strip() != ""]
	infants = sum(1 for a in ages if a <= free_age)
	older = sum(1 for a in ages if a > limit)
	return (int(adults or 0) + older, len(ages) - infants - older, infants)


def capacity_overflow(cap, adults: int, children: int,
                      extra_guests: int = 0) -> tuple[int, int]:
	"""(guests above what the room sleeps, extra guests it may take).

	Guests above capacity arrive either as extra guests on top of a full room
	or, from older bookings and API callers, counted inside adults or
	children - never both, so the two are not added.

	`max_total_occupants` (when set) caps adults + children together, so a
	room that sleeps 6 adults or 6 children still refuses 6 + 1 (#342).
	"""
	cap_a = int(cap.get("adults_capacity") or 0)
	cap_c = int(cap.get("children_capacity") or 0)
	overflow = ((max(0, int(adults or 0) - cap_a) if cap_a else 0)
	            + (max(0, int(children or 0) - cap_c) if cap_c else 0))
	max_total = int(cap.get("max_total_occupants") or 0)
	if max_total:
		total = int(adults or 0) + int(children or 0)
		overflow = max(overflow, max(0, total - max_total))
	return max(int(extra_guests or 0), overflow), int(cap.get("max_extra_beds") or 0)


def forecast_occupancy(property: str, date,
                       exclude: str | None = None) -> float:
	"""Property occupancy for a future date: live reservations covering that
	night over sellable rooms. This is the demand signal hurdle tiers key on.

	`exclude` leaves one reservation out - re-quoting a saved booking must
	not count the booking itself, or an amendment would price against a
	house the original booking never saw."""
	total = frappe.db.count("Room", {"property": property})
	if not total:
		return 0.0
	sold = frappe.db.sql(
		"""SELECT COUNT(*) FROM `tabReservation`
		   WHERE property = %(p)s AND status IN ('Confirmed', 'Checked In')
		     AND name != %(x)s
		     AND check_in_date <= %(d)s
		     AND GREATEST(check_out_date,
		                  DATE_ADD(check_in_date, INTERVAL 1 DAY)) > %(d)s""",
		{"p": property, "d": str(date), "x": exclude or ""})[0][0]
	return round(sold / total * 100, 1)


def demand_tier(property: str, room_type: str, date,
                occupancy: float | None = None) -> dict | None:
	"""The active hurdle tier for a date: the highest occupancy threshold the
	forecast has crossed (room-type-specific rows beat property-wide ones).
	Returns {occupancy, occupancy_from, premium_pct, min_rate} or None."""
	occ = forecast_occupancy(property, date) if occupancy is None else occupancy
	rows = frappe.get_all(
		"Hurdle Rate",
		filters={"property": property, "disabled": 0,
		         "occupancy_from": ("<=", occ),
		         "room_type": ("in", [room_type, "", None])},
		fields=["room_type", "occupancy_from", "premium_pct", "min_rate"],
		order_by="occupancy_from desc")
	if not rows:
		return None
	specific = [r for r in rows if r.room_type == room_type]
	t = specific[0] if specific else rows[0]
	return {"occupancy": occ, "occupancy_from": float(t.occupancy_from),
	        "premium_pct": float(t.premium_pct or 0),
	        "min_rate": float(t.min_rate or 0)}


def demand_adjust(property: str, room_type: str, date, rate: Decimal,
                  occupancy: float | None = None) -> tuple[Decimal, dict | None]:
	"""Apply the active demand tier: premium % on top of the season rate,
	then the hurdle floor - the rate never sells below the tier's minimum."""
	tier = demand_tier(property, room_type, date, occupancy)
	if not tier:
		return rate, None
	rate = rate * (Decimal(1) + _dec(tier["premium_pct"]) / Decimal(100))
	if tier["min_rate"] and rate < _dec(tier["min_rate"]):
		rate = _dec(tier["min_rate"])
	return rate, tier


_CANONICAL_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_WEEKDAY_ALIASES = {
	"mon": "mon", "monday": "mon", "lun": "mon", "lunes": "mon",
	"seg": "mon", "segunda": "mon", "segunda-feira": "mon", "segunda feira": "mon", "2a": "mon",
	"tue": "tue", "tues": "tue", "tuesday": "tue", "mar": "tue", "martes": "tue",
	"ter": "tue", "terca": "tue", "terca-feira": "tue", "terca feira": "tue", "3a": "tue",
	"wed": "wed", "wednesday": "wed", "mie": "wed", "mier": "wed", "miercoles": "wed",
	"qua": "wed", "quarta": "wed", "quarta-feira": "wed", "quarta feira": "wed", "4a": "wed",
	"thu": "thu", "thur": "thu", "thurs": "thu", "thursday": "thu", "jue": "thu", "jueves": "thu",
	"qui": "thu", "quinta": "thu", "quinta-feira": "thu", "quinta feira": "thu", "5a": "thu",
	"fri": "fri", "friday": "fri", "vie": "fri", "viernes": "fri",
	"sex": "fri", "sexta": "fri", "sexta-feira": "fri", "sexta feira": "fri", "6a": "fri",
	"sat": "sat", "saturday": "sat", "sab": "sat", "sabado": "sat",
	"sun": "sun", "sunday": "sun", "dom": "sun", "domingo": "sun",
}
_WEEKEND_ALIASES = {"weekend", "weekends", "fin de semana", "fines de semana", "fim de semana", "fds"}
_WEEKDAY_GROUP_ALIASES = {
	"weekday", "weekdays", "entre semana", "dia de semana", "dias de semana",
	"dias uteis", "dia util", "dias habiles", "dia habil",
}
_ALL_DAYS_ALIASES = {"all", "every day", "everyday", "todos", "todas", "todos los dias", "todos os dias", "*"}


def _strip_accents(value: str) -> str:
	return unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii")


def _resolve_days_set(days_of_week: str | None) -> set[str] | None:
	"""Parse a day list into canonical 3-letter English abbreviations, or None when it covers every day."""
	if not days_of_week or not str(days_of_week).strip():
		return None
	tokens = [t for t in re.split(r"[,;/|]+", str(days_of_week)) if t.strip()]
	if not tokens:
		return None
	matched: set[str] = set()
	for raw_tok in tokens:
		tok = " ".join(_strip_accents(raw_tok).strip().lower().split())
		if not tok:
			continue
		if tok in _ALL_DAYS_ALIASES:
			return None
		if tok in _WEEKEND_ALIASES:
			matched.update(("sat", "sun"))
		elif tok in _WEEKDAY_GROUP_ALIASES:
			matched.update(("mon", "tue", "wed", "thu", "fri"))
		elif tok in _WEEKDAY_ALIASES:
			matched.add(_WEEKDAY_ALIASES[tok])
		elif "-" not in tok and len(tok) >= 3 and tok[:3] in _WEEKDAY_ALIASES:
			matched.add(_WEEKDAY_ALIASES[tok[:3]])
		else:
			matched.add(tok[:3])
	if not matched or all(d in matched for d in _CANONICAL_DAYS):
		return None
	return matched


def expand_day_ranges(days_of_week: str | None) -> str | None:
	"""Rewrite day ranges as day lists: "mon-fri" -> "mon, tue, wed, thu, fri",
	"fri-mon" wraps through the weekend. Returns None when a token is
	neither a known day name nor a range of two. Used to repair lists saved
	before ranges were refused (#1024)."""
	out = []
	for raw in re.split(r"[,;/|]+", str(days_of_week or "")):
		tok = " ".join(_strip_accents(raw).lower().split())
		if not tok or tok in _ALL_DAYS_ALIASES or tok in _WEEKEND_ALIASES \
				or tok in _WEEKDAY_GROUP_ALIASES or tok in _WEEKDAY_ALIASES:
			out.append(raw.strip())
			continue
		# try each hyphen as the split, so "segunda-feira-sexta-feira" works
		ends = next(((_WEEKDAY_ALIASES[a], _WEEKDAY_ALIASES[b])
		             for i, ch in enumerate(tok) if ch == "-"
		             for a, b in [(tok[:i].strip(), tok[i + 1:].strip())]
		             if a in _WEEKDAY_ALIASES and b in _WEEKDAY_ALIASES), None)
		if not ends:
			return None
		i, j = _CANONICAL_DAYS.index(ends[0]), _CANONICAL_DAYS.index(ends[1])
		out += [_CANONICAL_DAYS[(i + k) % 7] for k in range((j - i) % 7 + 1)]
	return ", ".join(t for t in out if t)


def canonical_days_of_week(days_of_week: str | None) -> str:
	"""Normalize a day-of-week selector (EN/ES/PT/shorthands) into canonical 'mon, tue' or '' (every day)."""
	for raw in re.split(r"[,;/|]+", str(days_of_week or "")):
		tok = " ".join(_strip_accents(raw).lower().split())
		# "mon-fri" would be saved as Monday alone, by its first three letters
		if tok and not (tok in _ALL_DAYS_ALIASES or tok in _WEEKEND_ALIASES
		                or tok in _WEEKDAY_GROUP_ALIASES or tok in _WEEKDAY_ALIASES
		                or ("-" not in tok and tok[:3] in _WEEKDAY_ALIASES)):
			frappe.throw(f"Days of week: '{raw.strip()}' is not a day. List each day, "
			             "for example 'mon, tue, wed'.")
	resolved = _resolve_days_set(days_of_week)
	return ", ".join(d for d in _CANONICAL_DAYS if d in resolved) if resolved else ""


def days_cover(days_of_week: str | None, day_abbr: str) -> bool:
	"""Does a comma-separated day list cover this weekday?

	A blank list runs every day; otherwise the weekday has to be listed, with
	the weekend/weekday shorthands and EN/ES/PT names expanded. Shared by
	seasons, rate guardrails and small-group pricing so all three read a day
	list the same way - note that "weekend" means Sat+Sun, so a property
	whose weekend is Fri+Sat spells the days out.
	"""
	resolved = _resolve_days_set(days_of_week)
	if resolved is None:
		return True
	day_key = _strip_accents(str(day_abbr or "")).strip().lower()
	day_key = _WEEKDAY_ALIASES.get(day_key, day_key[:3])
	return day_key in resolved


def rail_for_day(guardrails, room_type: str | None, day_abbr: str):
	"""The rate guardrail that governs this weekday, or None. The most
	specific rail wins: room-type + days, then room-type, then
	property-wide + days, then property-wide."""
	ranked = [((1 if g.room_type == room_type else 0,
	            1 if g.days_of_week else 0), g)
	          for g in guardrails if days_cover(g.days_of_week, day_abbr)]
	return max(ranked, key=lambda x: x[0])[1] if ranked else None


def long_stay_rule(property: str, room_type: str, nights: int):
	"""The Long Stay Discount a stay of `nights` earns, or None.

	The highest tier the stay reaches wins (7+ nights 10% and 28+ nights
	25%: a 30-night stay gets 25%); at the same tier a room-type rule beats
	a house-wide one."""
	if nights < 1:
		return None
	rules = frappe.get_all(
		"Long Stay Discount",
		filters={"property": property, "disabled": 0,
		         "min_nights": ("<=", nights),
		         "room_type": ("in", [room_type, "", None])},
		fields=["name", "min_nights", "discount_percent", "room_type"])
	if not rules:
		return None
	return max(rules, key=lambda r: (int(r.min_nights or 0),
	                                 1 if r.room_type else 0))


# Booking Window Discount.rule
EARLY_BIRD, LAST_MINUTE = "Early bird", "Last minute"


def booking_window_rules(property: str, room_type: str, check_in, booked_on=None) -> list:
	"""The early-bird and last-minute discounts a booking made on `booked_on`
	(today when None) for an arrival on `check_in` earns. Early bird: booked
	at least `days` days before arrival; last minute: at most `days` days
	before. Room-type rules replace house-wide ones, as for long stays."""
	lead = date_diff(check_in, booked_on or nowdate())
	rules = [r for r in frappe.get_all(
		"Booking Window Discount",
		filters={"property": property, "disabled": 0,
		         "room_type": ("in", [room_type, "", None])},
		fields=["name", "rule", "days", "discount_type", "value", "room_type"])
		if (lead >= cint(r.days) if r.rule == EARLY_BIRD else 0 <= lead <= cint(r.days))]
	return [r for r in rules if r.room_type] or rules


def booking_window_rate(rules: list, rate: Decimal):
	"""(the lowest price `rules` give a night at `rate`, the rule giving it);
	(rate, None) when none lowers it. Percent comes off the rate; Amount comes
	off each night. Never below zero."""
	best = (rate, None)
	for r in rules:
		v = _dec(r.value)
		off = rate * (Decimal(1) - v / Decimal(100)) if r.discount_type == "Percent" else rate - v
		off = max(off, Decimal(0))
		if off < best[0]:
			best = (off, r)
	return best


def _season_covers_day(season, day_abbr: str) -> bool:
	return days_cover(season.days_of_week, day_abbr)


# Lookups the engine repeats for every night (the night's occupancy prices,
# its season, the room type a derived one follows) are read once for a whole
# quote, Rate calendar or ARI push: a function that loops over nights is
# wrapped in price_cache. Only for the length of that call, so a price saved
# after it (or between two calls) is always read fresh.
PRICE_CACHE_DAYS = 92  # nights read at once, from the first one asked for


def price_cache(fn):
	@functools.wraps(fn)
	def wrapper(*args, **kwargs):
		if _price_cache() is not None:
			return fn(*args, **kwargs)  # inside another priced call: share its reads
		frappe.local.kamra_price_cache = {}
		try:
			return fn(*args, **kwargs)
		finally:
			frappe.local.kamra_price_cache = None
	return wrapper


def _price_cache() -> dict | None:
	return getattr(frappe.local, "kamra_price_cache", None)


def forget_prices(*_args) -> None:
	"""Drop what the current priced call has read (a price was just saved)."""
	cache = _price_cache()
	if cache:
		cache.clear()


def _window_rows(key, day, load) -> list:
	"""`load(first, last)`'s rows for the PRICE_CACHE_DAYS nights from `day`,
	read once per price_cache call while `day` stays inside them."""
	cache = _price_cache()
	hit = cache.get(key)
	if not hit or not hit[0] <= day <= hit[1]:
		hit = cache[key] = (day, add_days(day, PRICE_CACHE_DAYS), load(day, add_days(day, PRICE_CACHE_DAYS)))
	return hit[2]


SEASON_FIELDS = ["name", "season_name", "adjustment_type", "adjustment_value",
                 "extra_adult_price", "child_price", "days_of_week",
                 "room_type", "rate_plan", "priority", "start_date", "end_date"]


def own_price_plan(rate_plan: str | None) -> str | None:
	"""`rate_plan` when it keeps its own nightly prices (Rate Plan
	own_prices), else None: a plan that follows the room type's price."""
	if rate_plan and frappe.db.get_value("Rate Plan", rate_plan, "own_prices"):
		return rate_plan
	return None


def active_season(property: str, date, room_type: str | None = None,
                  rate_plan: str | None = None):
	"""The season that prices `date` for this room type, or None.

	`rate_plan` (own_price_plan) reads only that plan's own seasons; without
	it only the seasons of no plan count, so a plan's own prices never move
	the room type's.

	A season that names a room type moves only that room type's rate; one
	with the field left blank is house-wide - "blank = all", as the Seasons
	form says. The room-type season wins over a house-wide one and priority
	breaks the tie inside each group, the same most-specific-wins rule the
	rate guardrails use. Called without a room_type only house-wide seasons
	apply, so one room type's rate can never be charged for another.
	"""
	day = getdate(date)
	if _price_cache() is None:
		seasons = frappe.get_all(
			"Season",
			filters={
				"property": property,
				"disabled": 0,
				"start_date": ("<=", date),
				"end_date": (">=", date),
				"room_type": ("in", [room_type, "", None]),
				"rate_plan": rate_plan or ("is", "not set"),
			},
			fields=SEASON_FIELDS,
			order_by="priority desc",
		)
	else:
		# every season of the house touching the window, filtered here the way
		# the query above filters (kept in its priority order)
		seasons = [s for s in _window_rows(("season", property), day, lambda lo, hi: frappe.get_all(
			"Season", filters={"property": property, "disabled": 0,
			                   "start_date": ("<=", hi), "end_date": (">=", lo)},
			fields=SEASON_FIELDS, order_by="priority desc"))
			if getdate(s.start_date) <= day <= getdate(s.end_date)
			and (s.room_type or None) in (room_type or None, None)
			and (s.rate_plan or None) == (rate_plan or None)]
	if not seasons:
		return None

	day_abbr = day.strftime("%a").lower()
	todays = [s for s in seasons if _season_covers_day(s, day_abbr)]
	if not todays:
		return None

	# most specific wins, then priority - `todays` is already priority desc,
	# so max() keeps the highest-priority season within each group
	return max(todays, key=lambda x: (1 if x.room_type else 0,
	                                  float(x.priority or 0)))


# A night set in the Rate calendar (kamra.rates.set_night_prices) is a one-night
# Season of one room type, named "<prefix><room code> · <night>". Its shape is
# the only mark, so it never needs a field.
CALENDAR_SEASON_PREFIX = "Calendar · "
# above the seasons a hotel makes for itself (typically 10 to 100), so a price
# typed for one night is the price of that night
CALENDAR_SEASON_PRIORITY = 1000


def is_calendar_season(season) -> bool:
	"""Is this Season one the Rate calendar wrote? It has to look like one all
	over: one room type, one night, the calendar's priority and the night at the
	end of its name. A hotel's own season that merely starts with the prefix is
	an ordinary season, and so is a calendar season somebody has since changed
	by hand. The room code in the name is not compared, so renaming a room code
	leaves its nights as they were."""
	if not season or not season.room_type or cint(season.priority) != CALENDAR_SEASON_PRIORITY:
		return False
	night, name = str(season.start_date), str(season.season_name or "")
	return (str(season.end_date) == night and name.startswith(CALENDAR_SEASON_PREFIX)
	        and name.endswith(f" · {night}"))


def is_final_price(season) -> bool:
	"""A price typed in the Rate calendar is final: no busy-house premium or
	minimum, no long-stay discount. A percentage set there is an ordinary
	Percent season, so both still apply to it."""
	return is_calendar_season(season) and season.adjustment_type == "Absolute"


def is_calendar_night(property: str, date, room_type: str | None = None,
                      rate_plan: str | None = None) -> bool:
	"""Is this night priced by the Rate calendar? Only when its Season is the
	one that prices it (a hotel's own season with a higher priority for the
	room type wins, as it does over any other season)."""
	return is_calendar_season(active_season(property, date, room_type, rate_plan))


def seasoned_rate(season, rt, adults: int, children: int, date=None,
                  allow_small_group: bool = True) -> Decimal:
	"""A party's rate for a night under `season` (as active_season returns it),
	before busy-house and long-stay rules.

	A price typed in the Rate calendar is the price of the room as sold, so
	adults beyond its base occupancy and children pay their own price on top of
	it. Every other season moves, or replaces, the party's occupancy rate.

	A room type that follows another (parent_room_type) sells at the other's
	rate for the same party and night, moved by its difference
	(derived_price), unless a season, calendar price or night occupancy price
	of its own covers the night: that overrides the link for its dates."""
	set_here = night_occupancy(rt, date) if date is not None else {}
	parent = rt.get("parent_room_type")
	if parent and date is not None and not set_here and not (season and season.room_type == rt.name):
		cache = _price_cache()
		prt = cache.get(("room type", parent)) if cache is not None else None
		if prt is None:
			prt = frappe.get_doc("Room Type", parent)
			if cache is not None:
				cache[("room type", parent)] = prt
		return derived_price(rt, seasoned_rate(
			active_season(prt.property, date, parent), prt, adults, children, date,
			allow_small_group=allow_small_group))
	rt = with_night_occupancy(rt, set_here)
	if is_final_price(season):
		adults = max(1, int(adults or 1))
		# a one-guest price set for this very night beats the typed room price
		room = (_dec(set_here["single_occupancy_price"])
		        if adults == 1 and "single_occupancy_price" in set_here
		        else _dec(season.adjustment_value))
		return (room + _extra_adult_charge(rt, adults)
		        + _child_charge(rt, adults, int(children or 0)))

	def _season_val(field: str) -> Decimal:
		if not season:
			return Decimal(0)
		raw = season.get(field) if hasattr(season, "get") else getattr(season, field, 0)
		return max(Decimal(0), _dec(raw))

	season_extra_adult = Decimal(0) if "extra_adult_price" in set_here else _season_val("extra_adult_price")
	season_child = _season_val("child_price")
	if season_extra_adult > 0 or season_child > 0:
		adults_n = max(1, int(adults or 1))
		children_n = int(children or 0)
		overrides_zero: dict = {}
		if season_extra_adult > 0:
			overrides_zero["extra_adult_price"] = 0
		if season_child > 0:
			overrides_zero["child_price"] = 0
		rt_base = with_night_occupancy(rt, overrides_zero)
		base_total = apply_season(
			season,
			occupancy_rate(rt_base, adults_n, children_n, date,
			               allow_small_group=allow_small_group),
		)
		counts_children = bool(rt.get("children_within_base_occupancy"))
		guests = adults_n + children_n if counts_children else adults_n
		small_priced = allow_small_group and _small_group_rate(rt, guests, date) is not None
		if season_extra_adult > 0 and not small_priced and not (adults_n == 1 and rt.get("single_occupancy_price")):
			base_total += _extra_adult_charge(
				with_night_occupancy(rt, {"extra_adult_price": season_extra_adult}),
				adults_n,
			)
		if season_child > 0 and not (small_priced and counts_children):
			base_total += _child_charge(
				with_night_occupancy(rt, {"child_price": season_child}),
				adults_n,
				children_n,
				priced_per_head=small_priced,
			)
		return base_total

	return apply_season(season, occupancy_rate(rt, adults, children, date,
	                                           allow_small_group=allow_small_group))


# Occupancy prices set for one night in the Rate calendar (Night Occupancy
# Price): the one-guest price and the price per extra adult replace the room
# type's own for that night. Blank (0) keeps the room type's.
OCCUPANCY_FIELDS = ("single_occupancy_price", "extra_adult_price")


def night_occupancy(rt, date) -> dict:
	"""The occupancy prices set for this room type on this night only:
	{field: price} for the ones set, {} when none is."""
	name = rt.get("name")
	if not name:
		return {}
	day = getdate(date)
	if _price_cache() is None:
		row = frappe.db.get_value("Night Occupancy Price", {"room_type": name, "date": day},
		                          OCCUPANCY_FIELDS, as_dict=True)
	else:
		row = next((r for r in _window_rows(("night occupancy", name), day, lambda lo, hi: frappe.get_all(
			"Night Occupancy Price", filters={"room_type": name, "date": ("between", [lo, hi])},
			fields=["date", *OCCUPANCY_FIELDS], order_by="date"))
			if getdate(r.date) == day), None)
	return {f: row[f] for f in OCCUPANCY_FIELDS if flt(row[f])} if row else {}


def with_night_occupancy(rt, set_here: dict):
	"""`rt` with the night's occupancy prices (night_occupancy) on it."""
	if not set_here:
		return rt
	out = frappe._dict(rt.as_dict() if hasattr(rt, "as_dict") else rt)
	out.update(set_here)
	return out


def derived_price(rt, parent_price) -> Decimal:
	"""A derived room type's price from the price of the room type it follows:
	plus or minus a percentage or an amount, never below zero."""
	v = _dec(rt.get("derived_adjustment_value"))
	price = _dec(parent_price)
	if rt.get("derived_adjustment_type") == "Amount":
		return max(Decimal(0), price + v)
	return max(Decimal(0), price * (Decimal(1) + v / Decimal(100)))


def season_adjust(property: str, date, base: Decimal,
                  room_type: str | None = None) -> Decimal:
	"""Apply the active season covering `date` for this room type."""
	return apply_season(active_season(property, date, room_type), base)


def apply_season(s, base: Decimal) -> Decimal:
	"""`base` moved by the season `s` (as active_season returns it); `base`
	itself when there is none."""
	if not s:
		return base
	v = _dec(s.adjustment_value)
	if s.adjustment_type == "Percent":
		return base * (Decimal(1) + v / Decimal(100))
	if s.adjustment_type == "Amount":
		return base + v
	return v  # Absolute


def active_holiday_package(property: str, check_in, check_out,
                           room_type: str | None = None):
	"""The active Holiday Package that prices this stay, or None.

	A stay qualifies for a holiday package when:
	1. Stay dates fall within package bounds (start_date <= check_in, last_night <= end_date).
	2. Stay meets or exceeds package minimum_nights.
	3. Room-type specific package beats house-wide, priority breaks ties.
	"""
	from frappe.utils import add_days, date_diff, getdate

	nights = max(1, int(date_diff(check_out, check_in) or 0))
	last_night = add_days(check_in, nights - 1)

	packages = frappe.get_all(
		"Holiday Package",
		filters={
			"property": property,
			"disabled": 0,
			"start_date": ("<=", last_night),
			"end_date": (">=", check_in),
			"room_type": ("in", [room_type, "", None]),
		},
		fields=["name", "package_name", "room_type", "start_date", "end_date",
		        "package_nights", "minimum_nights", "extra_night_percent", "extra_night_price",
		        "price_1_pax", "price_2_pax", "price_3_pax",
		        "price_4_pax", "price_5_pax", "extra_adult_price", "child_price",
		        "flyer_image", "ota_strategy", "ota_daily_rate", "advance_percent",
		        "non_refundable", "inclusions", "priority"],
		order_by="priority desc",
	)
	if not packages:
		return None

	valid = []
	for p in packages:
		# If any night of the stay falls within the package window [start_date, end_date], the package applies
		if getdate(check_in) <= getdate(p.end_date) and getdate(last_night) >= getdate(p.start_date):
			valid.append(p)

	if not valid:
		return None

	return max(valid, key=lambda x: (1 if x.room_type else 0, float(x.priority or 0)))


def package_covering_date(property: str, date, room_type: str | None = None):
	"""The Holiday Package covering this single date, or None."""
	packages = frappe.get_all(
		"Holiday Package",
		filters={
			"property": property,
			"disabled": 0,
			"start_date": ("<=", date),
			"end_date": (">=", date),
			"room_type": ("in", [room_type, "", None]),
		},
		fields=["name", "package_name", "room_type", "start_date", "end_date",
		        "package_nights", "minimum_nights", "extra_night_percent", "extra_night_price",
		        "price_1_pax", "price_2_pax", "price_3_pax",
		        "price_4_pax", "price_5_pax", "extra_adult_price", "child_price",
		        "flyer_image", "ota_strategy", "ota_daily_rate", "priority"],
		order_by="priority desc",
	)
	if not packages:
		return None
	return max(packages, key=lambda x: (1 if x.room_type else 0, float(x.priority or 0)))


def room_gst_rate(property: str, room_type_doc, nightly_rate: Decimal,
                  nights: int = 0) -> Decimal:
	"""Room-night tax rate, resolved by the property's localization pack
	(India = GST slab/fixed; other countries = their own). Kept named
	room_gst_rate for its many callers; the logic lives in the pack.
	`nights` is the stay's length where the caller knows it: a pack may
	exempt a long stay (US permanent residents)."""
	from kamra.localization import charges_no_tax, long_stay_exempt, pack_for
	pack = pack_for(property)
	if charges_no_tax(property) or long_stay_exempt(pack, property, nights):
		return Decimal(0)
	return pack.calculate_room_tax(property, room_type_doc, nightly_rate)


def rates_include_tax(property: str) -> bool:
	return bool(frappe.get_cached_doc("Property", property).get("rates_include_tax"))


LEVY_PERCENT = "Percent of room rate"


def levy_is_percent(prop) -> bool:
	"""The levy is a % of the room rate (the default), not a fixed amount."""
	return (prop.get("room_levy_basis") or LEVY_PERCENT) == LEVY_PERCENT


def levy_people(prop, adults, children, free_children=0) -> int:
	"""Who a per-person levy counts: the adults, and the children who are not
	exempt - all of them, or those over the property's exempt age
	(`free_children` of the billable `children` are at or under it)."""
	people = max(cint(adults), 0)
	if not cint(prop.get("room_levy_children_exempt")):
		people += max(cint(children) - max(cint(free_children), 0), 0)
	return people


def fixed_levy_night(prop, adults, children, exempt=False, room_type=None,
                     free_children=0) -> Decimal:
	"""One night of a fixed levy (city tax per person or per room night),
	before tax. 0 when the levy is a % or the stay is exempt. A room type with
	its own levy amount (a category the city taxes differently) replaces the
	property's."""
	if exempt or levy_is_percent(prop):
		return Decimal(0)
	amount = _dec(prop.get("room_levy_amount"))
	if room_type:
		own = _dec(frappe.db.get_value("Room Type", room_type, "room_levy_amount"))
		if own > 0:
			amount = own
	if prop.get("room_levy_basis") == "Per person per night":
		amount *= levy_people(prop, adults, children, free_children)
	return amount


def fixed_levy_nights(prop, nights: int) -> int:
	"""How many of the stay's nights a fixed levy is charged for: all of
	them, or the first `room_levy_max_nights` (e.g. 21 in Duesseldorf)."""
	cap = cint(prop.get("room_levy_max_nights"))
	return min(nights, cap) if cap > 0 else nights


def rates_include_levy(property: str) -> bool:
	"""Do the displayed room prices already contain the room levy? Off - and
	meaningless - when the property charges no levy, or a fixed one."""
	prop = frappe.get_cached_doc("Property", property)
	return (bool(prop.get("rates_include_levy")) and levy_is_percent(prop)
	        and _dec(prop.get("room_levy_percent")) > 0)


def levy_extras_percent(prop) -> Decimal:
	"""The % an extra carries: none for a fixed levy (city tax per person or
	per night), whatever is left in the percent field."""
	return _dec(prop.get("room_levy_percent")) if levy_is_percent(prop) else Decimal(0)


def levy_on_extras(property: str) -> bool:
	"""Is "Levy applies to room only" switched off, so extras carry the levy
	too? Unset counts as on, and a property with no levy has nothing to add."""
	prop = frappe.get_cached_doc("Property", property)
	only = prop.get("levy_room_only")
	return only is not None and not cint(only) and levy_extras_percent(prop) > 0


def extra_reading(property: str, carries_levy: bool | None = None) -> dict:
	"""How an extra's price is read now: whether it carries the levy, and what
	is already inside the figure. A quote keeps this, so a later change of
	settings does not re-price what a stay was quoted. `carries_levy` holds a
	stay to whether its extras carried the levy when it was sold."""
	extras = levy_on_extras(property) if carries_levy is None else carries_levy
	return {"levy_on_extras": extras, "tax_included": rates_include_tax(property),
	        "levy_included": extras and rates_include_levy(property)}


def listed_reading(property: str) -> dict:
	"""How a price typed on a bill or taken from a price list (laundry, an
	add-on) is read. Tax goes on top of it: "Levy applies to room only" adds
	or leaves out the levy and never changes what such a price means for tax.
	"Displayed rates include the levy" still says whether the levy already
	sits inside it."""
	return {**extra_reading(property), "tax_included": False}


def extra_net(property: str, price, gst, reading: dict | None = None) -> Decimal:
	"""The amount before tax (and levy) of an extra priced at `price`, as
	`reading` says what is inside it: the tax, and the levy where extras carry
	one. Without a reading, as the property's quotes read an extra."""
	reading = reading or extra_reading(property)
	tax = _dec(gst) / Decimal(100) if reading["tax_included"] else Decimal(0)
	factor = Decimal(1) + tax
	if reading["levy_on_extras"] and reading["levy_included"]:
		prop = frappe.get_cached_doc("Property", property)
		pct = levy_extras_percent(prop) / Decimal(100)
		if reading["tax_included"] and not levy_is_taxed(property):
			factor += pct
		else:
			factor *= Decimal(1) + pct
	return _dec(price) / factor


def extra_total(property: str, price, gst, reading: dict) -> Decimal:
	"""What the guest pays for an extra priced `price` that carries the levy."""
	net = extra_net(property, price, gst, reading)
	pct = levy_extras_percent(frappe.get_cached_doc("Property", property))
	tax = Decimal(1) + _dec(gst) / Decimal(100)
	levy = net * pct / Decimal(100)
	return net * tax + levy * (tax if levy_is_taxed(property) else Decimal(1))


def levy_for_screen(property: str) -> str | None:
	"""The levy's name where staff may choose it on an extra (the switch is
	off); None otherwise."""
	if not levy_on_extras(property):
		return None
	return frappe.get_cached_value("Property", property, "room_levy_label") or "Levy"


def offered_extras(property: str, experiences: list) -> list:
	"""Add-ons for a booking screen. Where extras carry the levy, each also says
	what the guest pays for one (`levy_gross`), and what a stay exempt from the
	levy pays (`exempt_gross`)."""
	reading = listed_reading(property)
	if reading["levy_on_extras"]:
		for extra in experiences:
			extra["levy_gross"] = float(extra_total(
				property, extra.get("price") or 0, extra.get("gst_rate") or 0, reading))
			gst = extra.get("gst_rate") or 0
			extra["exempt_gross"] = float(extra_net(
				property, extra.get("price") or 0, gst, reading) * (1 + _dec(gst) / 100))
	return experiences


def levy_is_taxed(property: str) -> bool:
	value = frappe.get_cached_doc("Property", property).get("room_levy_taxable")
	return bool(cint(value if value is not None else 1))


def room_rate_digits(property: str) -> int:
	"""Decimals a stored room-night rate keeps.

	A price shown to the guest with the tax (and / or the levy) inside it is
	split by division, and the pieces only add back up to the shown price when
	the pre-tax rate keeps 6 decimals (100 with 10% tax inside is 90.909091;
	stored as 90.91 it bills 100.001). A property that shows prices before tax
	and levy keeps the currency's decimals (kamra.ledger.calc_digits): cents,
	or thousandths for a dinar."""
	from kamra.ledger import calc_digits
	if rates_include_tax(property) or rates_include_levy(property):
		return 6
	return calc_digits(property)


def rate_plan_meal_factor(rate_plan: str | None) -> Decimal:
	"""What a rate plan multiplies the meal plan price by: its percent when
	"Discount also applies to meals" is ticked, 1 otherwise."""
	if not rate_plan:
		return Decimal(1)
	rp = frappe.get_cached_doc("Rate Plan", rate_plan)
	if not cint(rp.get("modifier_on_meals")) or rp.get("own_prices") \
			or rp.modifier_type != "Percent":
		return Decimal(1)
	return max(Decimal(0), Decimal(1) + _dec(rp.modifier_value) / Decimal(100))


def meal_night_net(property: str, plan, adults, children,
                   reading: dict | None = None, rate_plan: str | None = None) -> Decimal:
	"""One night of a meal plan before tax (and levy) - what the quote adds up,
	the booking locks and the folio bills. `plan` is the Meal Plan (or its two
	prices), read like any extra (`extra_net`). `rate_plan`: the plan that
	priced the room, when one did (`rate_plan_meal_factor`)."""
	price = (int(adults or 0) * _dec(plan.get("price_per_adult"))
	         + int(children or 0) * _dec(plan.get("price_per_child")))
	price *= rate_plan_meal_factor(rate_plan)
	from kamra.tax_split import meal_rate, meal_split
	return extra_net(property, price, meal_rate(property, meal_split(property, plan)), reading)


def levy_digits(property: str) -> int:
	"""Decimals a posted levy line keeps: 6 only when the levy sits inside the
	displayed price, where it has to add back to that price exactly. Otherwise
	it is a charge on top of the price, in the decimals a calculation keeps for
	the currency (kamra.ledger.calc_digits): cents, or thousandths for a dinar."""
	from kamra.ledger import calc_digits
	return 6 if rates_include_levy(property) else calc_digits(property)


def room_net_rate(property: str, room_type_doc, displayed, over_cap=0, *,
                  tax_included: bool | None = None,
                  bed_holds_levy: bool | None = None,
                  nights: int = 0) -> tuple[Decimal, Decimal]:
	"""(pre-tax room rate, tax %) for one displayed room price.

	The one place a displayed price is split. What the desk types is what the
	guest is shown, and it may contain the room levy and / or the room tax
	(Settings: Displayed rates include tax / the levy). The levy comes out
	first, then the tax, because the levy is a % of the pre-tax rate and the
	tax is a % of the rate plus the levy (unless the levy is untaxed):

	    levy taxed:     price = net x (1 + levy) x (1 + tax)
	    levy untaxed:   price = net x (1 + tax + levy)

	The tax slab reads the price without the levy, the same basis it reads
	when only tax is included. `over_cap` is the night's agreed extra-bed
	amount: it bills as its own line but counts toward the slab. With neither
	included the price is the rate and nothing else changes.
	`tax_included` overrides the property's setting for a price that is
	always tax-inclusive (an OTA's total). `nights` is the stay's length,
	for a pack that exempts a long stay."""
	displayed, over_cap = _dec(displayed), _dec(over_cap)
	taxed = rates_include_tax(property) if tax_included is None else tax_included
	prop = frappe.get_cached_doc("Property", property)
	levy = (_dec(prop.get("room_levy_percent")) / Decimal(100)
	        if rates_include_levy(property) else Decimal(0))
	if not levy:
		gst = room_gst_rate(property, room_type_doc, displayed + over_cap, nights)
		return (displayed / (Decimal(1) + gst / Decimal(100)) if taxed else displayed), gst
	levy_taxed = cint(prop.get("room_levy_taxable")
	                  if prop.get("room_levy_taxable") is not None else 1)
	# an extra-bed amount that carries the levy holds it too: the slab reads it without
	if bed_holds_levy is None:
		bed_holds_levy = levy_on_extras(property)
	if not taxed or levy_taxed:
		without_levy = displayed / (Decimal(1) + levy)
		bed = over_cap / (Decimal(1) + levy) if bed_holds_levy else over_cap
		gst = room_gst_rate(property, room_type_doc, without_levy + bed, nights)
		return (without_levy / (Decimal(1) + gst / Decimal(100)) if taxed else without_levy), gst
	# tax and an untaxed levy are both inside: the slab reads net x (1 + tax),
	# which depends on the tax it picks, so let the two settle
	gst = room_gst_rate(property, room_type_doc, displayed + over_cap, nights)
	for _round in range(4):
		net = displayed / (Decimal(1) + gst / Decimal(100) + levy)
		bed = over_cap
		if bed_holds_levy:
			bed *= (Decimal(1) + gst / Decimal(100)) / (Decimal(1) + gst / Decimal(100) + levy)
		again = room_gst_rate(property, room_type_doc,
		                      net * (Decimal(1) + gst / Decimal(100)) + bed, nights)
		if again == gst:
			break
		gst = again
	return displayed / (Decimal(1) + gst / Decimal(100) + levy), gst


def room_displayed_rate(property: str, net, gst, *,
                        tax_included: bool | None = None) -> Decimal:
	"""The price a guest is shown for a pre-tax room rate: room_net_rate
	backwards, for the places that need the displayed figure from a net one."""
	net, gst = _dec(net), _dec(gst)
	taxed = rates_include_tax(property) if tax_included is None else tax_included
	prop = frappe.get_cached_doc("Property", property)
	levy = (_dec(prop.get("room_levy_percent")) / Decimal(100)
	        if rates_include_levy(property) else Decimal(0))
	tax = Decimal(1) + gst / Decimal(100)
	if not levy:
		return net * tax if taxed else net
	if not taxed:
		return net * (Decimal(1) + levy)
	levy_taxed = cint(prop.get("room_levy_taxable")
	                  if prop.get("room_levy_taxable") is not None else 1)
	if levy_taxed:
		return net * (Decimal(1) + levy) * tax
	return net * (tax + levy)


def above_base(rt, adults: int, children: int) -> bool:
	"""More guests than the room's own price covers."""
	return max(1, int(adults or 1)) + int(children or 0) > int(rt.base_occupancy or 2)


def base_party(rt, adults: int, children: int) -> tuple[int, int]:
	"""The part of the party the room's own price covers: adults first."""
	base = int(rt.base_occupancy or 2)
	few = min(max(1, int(adults or 1)), base)
	return few, min(int(children or 0), base - few)


def extra_guests_amount(season, rt, adults: int, children: int, date,
                        allow_small_group: bool = True) -> Decimal:
	"""What the rate card asks for the guests above the base occupancy on a
	night, as shown to the guest. 0 where the party is priced per head."""
	adults, children = max(1, int(adults or 1)), int(children or 0)
	if not above_base(rt, adults, children):
		return Decimal(0)
	full = seasoned_rate(season, rt, adults, children, date, allow_small_group=False)
	if allow_small_group and seasoned_rate(season, rt, adults, children, date) != full:
		return Decimal(0)  # priced per head: nobody is extra
	return max(Decimal(0), full - seasoned_rate(
		season, rt, *base_party(rt, adults, children), date, allow_small_group=False))


def extra_guests_share(season, rt, adults: int, children: int, date, figure=None,
                       allow_small_group: bool = True) -> Decimal:
	"""The share (0 to 1) of a night's price that the guests above the base
	occupancy pay, by the rate card. `figure` is the price the night was sold
	at, as shown (a typed price, an OTA's); without it, the card's own."""
	extra = extra_guests_amount(season, rt, adults, children, date, allow_small_group)
	if not extra:
		return Decimal(0)
	sold = _dec(figure) or seasoned_rate(season, rt, adults, children, date,
	                                     allow_small_group=False)
	return extra / sold if 0 < extra < sold else Decimal(0)


def stay_season_rules(property: str, check_in, check_out,
                      room_type: str | None = None,
                      skip_package_minimum: bool = False) -> dict:
	"""The strictest season rules a stay runs into.

	Peak dates carry more than a price: New Year wants a two-night minimum,
	December wants no refunds. Those live on the Season that already prices
	the date, so one record covers the whole rule rather than a separate
	calendar nobody remembers to update.

	skip_package_minimum: a manager-overridden booking drops only the
	holiday package's minimum stay; its payment terms still apply.

	Returns the longest minimum stay any covered night asks for, whether any
	of them is non-refundable or wants full payment on booking, whether one
	switches the small-group rate off, and the holiday the stay touches.
	"""
	nights = max(1, int(date_diff(check_out, check_in) or 0))
	seasons = frappe.get_all(
		"Season",
		filters={"property": property, "disabled": 0,
		         "start_date": ("<=", add_days(check_in, nights - 1)),
		         "end_date": (">=", check_in),
		         "room_type": ("in", [room_type, "", None])},
		fields=["season_name", "start_date", "end_date", "days_of_week",
		        "minimum_nights", "non_refundable", "full_payment",
		        "no_small_group", "is_holiday", "advance_percent"])
	min_nights, non_refundable, named = 0, False, None
	advance_pct, advance_season = 0.0, None
	full_payment = no_small_group = False
	holiday = None
	for i in range(nights):
		date = add_days(check_in, i)
		day_abbr = getdate(date).strftime("%a").lower()
		for s in seasons:
			if not (getdate(s.start_date) <= getdate(date) <= getdate(s.end_date)):
				continue
			if not days_cover(s.days_of_week, day_abbr):
				continue
			if int(s.minimum_nights or 0) > min_nights:
				min_nights, named = int(s.minimum_nights), s.season_name
			if s.non_refundable:
				non_refundable = True
			full_payment = full_payment or bool(s.full_payment)
			if float(s.advance_percent or 0) > advance_pct:
				advance_pct = float(s.advance_percent)
				advance_season = s.season_name
			no_small_group = no_small_group or bool(s.no_small_group)
			if s.is_holiday and not holiday:
				holiday = s.season_name

	pkg = active_holiday_package(property, check_in, check_out, room_type)
	if pkg:
		pkg_nights = int(getattr(pkg, "package_nights", None) or getattr(pkg, "minimum_nights", None) or 1)
		if pkg_nights > min_nights and not skip_package_minimum:
			min_nights, named = pkg_nights, pkg.package_name
		if pkg.non_refundable:
			non_refundable = True
		if float(pkg.advance_percent or 0) > advance_pct:
			advance_pct = float(pkg.advance_percent)
			advance_season = pkg.package_name
		holiday = pkg.package_name

	return {"minimum_nights": min_nights, "non_refundable": non_refundable,
	        "season": named, "nights": nights, "full_payment": full_payment,
	        "no_small_group": no_small_group, "is_holiday": bool(holiday),
	        "holiday": holiday, "advance_percent": advance_pct,
	        "advance_season": advance_season,
	        "package": pkg.package_name if pkg else None}


# ── Stay restrictions (Rate Restriction, #530) ──────────────────────────────
# Per rate plan, room type and dates, with a day list for day-of-week
# overrides. Overlapping rules take the strictest value. Min / max nights
# and closed to arrival read the arrival date (Channex min_stay_arrival),
# closed to departure the departure date, stop-sell every night stayed.

def restriction_rules(property: str, room_type: str | None, rate_plan: str | None,
                      start, end, any_plan: bool = False) -> list:
	"""The enabled Rate Restrictions touching [start, end] for this room type
	and plan (blank fields on a rule mean every type / every plan).
	any_plan: every plan's rules (the rate calendar lists them all)."""
	filters = {"property": property, "disabled": 0,
	           "start_date": ("<=", end), "end_date": (">=", start)}
	if room_type:
		filters["room_type"] = ("in", [room_type, "", None])
	if not any_plan:
		filters["rate_plan"] = ("in", [rate_plan or "", "", None])
	return frappe.get_all(
		"Rate Restriction", filters=filters,
		fields=["name", "restriction_name", "rate_plan", "room_type", "start_date",
		        "end_date", "days_of_week", "min_nights", "max_nights",
		        "closed_to_arrival", "closed_to_departure", "stop_sell",
		        "cut_off_hours", "max_advance_days"])


def rules_on(rules: list, date) -> list:
	day = getdate(date)
	abbr = day.strftime("%a").lower()
	return [r for r in rules if getdate(r.start_date) <= day <= getdate(r.end_date)
	        and days_cover(r.days_of_week, abbr)]


def day_restrictions(rules: list, date) -> dict:
	"""The strictest of the rules on one date. max_nights and
	max_advance_days 0 = no maximum."""
	on = rules_on(rules, date)
	maxes = [cint(r.max_nights) for r in on if cint(r.max_nights)]
	advance = [cint(r.max_advance_days) for r in on if cint(r.max_advance_days)]
	return {"min_nights": max([cint(r.min_nights) for r in on], default=0),
	        "max_nights": min(maxes, default=0),
	        "cut_off_hours": max([cint(r.cut_off_hours) for r in on], default=0),
	        "max_advance_days": min(advance, default=0),
	        "closed_to_arrival": any(r.closed_to_arrival for r in on),
	        "closed_to_departure": any(r.closed_to_departure for r in on),
	        "stop_sell": any(r.stop_sell for r in on)}


def desk_caller() -> bool:
	"""A member of staff booking in the browser (the desk): a signed-in
	session with no API key or token, not an agent tool call and not the
	booking page. The desk may book inside a cut-off or past the max advance,
	with a warning; the booking page, API keys and agents may not."""
	if frappe.session.user in ("", "Guest") or frappe.flags.kamra_public_booking:
		return False
	if getattr(frappe.flags, "kamra_agent_call", None):
		return False
	if not getattr(frappe.local, "request", None):
		return False  # scheduler, console, tests: no person at the desk
	return not frappe.get_request_header("Authorization")


def lead_time_error(property: str, rules: list, check_in) -> str | None:
	"""Why a booking made now for an arrival on `check_in` breaks the
	cut-off or the max advance of `rules`, or None. The cut-off counts hours
	to the property's check-in time on the arrival date, the max advance days
	from the property's today."""
	from datetime import datetime, time, timedelta

	from kamra.no_show import property_now

	day = day_restrictions(rules, check_in)
	cut, ahead = day["cut_off_hours"], day["max_advance_days"]
	if not (cut or ahead):
		return None
	now = property_now(property)
	arrival = getdate(check_in)
	if ahead and (arrival - now.date()).days > ahead:
		return _("Bookings for {0} open {1} days before arrival.").format(arrival, ahead)
	if cut:
		at = frappe.db.get_value("Property", property, "checkin_time") or "00:00:00"
		if isinstance(at, timedelta):
			at = (datetime.min + at).time()
		elif not isinstance(at, time):
			at = datetime.strptime(str(at).split(".")[0], "%H:%M:%S").time()
		if datetime.combine(arrival, at) - now < timedelta(hours=cut):
			return _("Bookings for {0} close {1} hours before arrival.").format(arrival, cut)
	return None


def stay_restriction_error(property: str, room_type: str, rate_plan: str | None,
                           check_in, check_out, lead_time: bool = True) -> str | None:
	"""Why this stay breaks a restriction, or None when it doesn't.
	lead_time=False leaves out the cut-off and max advance (a stay already
	booked that only changes); the desk is never refused by them
	(desk_caller, lead_time_warning)."""
	nights = date_diff(check_out, check_in)
	if nights <= 0:
		return None  # ponytail: day use is not restricted; add when a property asks
	rules = restriction_rules(property, room_type, rate_plan, check_in, check_out)
	if not rules:
		return None
	if lead_time and not desk_caller():
		why = lead_time_error(property, rules, check_in)
		if why:
			return why
	for i in range(nights):
		d = add_days(check_in, i)
		if day_restrictions(rules, d)["stop_sell"]:
			return _("{0} is closed for sale on {1}.").format(
				rate_plan or _("This room type"), d)
	arrival = day_restrictions(rules, check_in)
	if arrival["closed_to_arrival"]:
		return _("Arrivals are closed on {0}.").format(check_in)
	if arrival["min_nights"] > nights:
		return _("A stay arriving on {0} needs at least {1} nights.").format(
			check_in, arrival["min_nights"])
	if arrival["max_nights"] and nights > arrival["max_nights"]:
		return _("A stay arriving on {0} can be at most {1} nights.").format(
			check_in, arrival["max_nights"])
	if day_restrictions(rules, check_out)["closed_to_departure"]:
		return _("Departures are closed on {0}.").format(check_out)
	return None


def assert_stay_restrictions(property: str, room_type: str, rate_plan: str | None,
                             check_in, check_out, lead_time: bool = True) -> None:
	why = stay_restriction_error(property, room_type, rate_plan, check_in, check_out,
	                             lead_time=lead_time)
	if why:
		frappe.throw(why, title=_("Stay restriction"))


def lead_time_warning(property: str, room_type: str, rate_plan: str | None,
                      check_in, check_out) -> str | None:
	"""For the desk: the cut-off or max advance this stay breaks. The desk
	may still book it (desk_caller); everyone else is refused."""
	if not desk_caller() or date_diff(check_out, check_in) <= 0:
		return None
	rules = restriction_rules(property, room_type, rate_plan, check_in, check_in)
	return lead_time_error(property, rules, check_in) if rules else None


def advance_percent(property: str, stay_rules: dict) -> tuple[float, str | None]:
	"""The advance % a booking owes and the season that set it.

	A season on the stay's dates with an advance % sets it (the highest
	one when the stay crosses seasons, as the other season rules take the
	strictest); otherwise the property's usual "Deposit expected at
	booking". (pct, season name or None)."""
	season = float(stay_rules.get("advance_percent") or 0)
	if season > 0:
		return season, stay_rules.get("advance_season")
	return float(frappe.get_cached_value("Property", property,
	                                     "deposit_pct") or 0), None


def advance_digits(currency: str | None) -> int:
	"""Decimals an advance is kept in: two, or the currency's own where it has
	more (a dinar's fils). Never fewer than two: a bill can carry cents even
	where the screens show whole money, and an advance rounded below its bill
	would leave it unsettled."""
	from kamra.ledger import currency_digits
	return max(2, currency_digits(currency))


def advance_round(value, currency: str | None) -> float:
	"""An advance figure in its currency's advance decimals. At two it rounds
	as advances always have: a bill ending in half a cent can't be settled in
	cents whichever way that goes (#753). Beyond two, half up."""
	digits = advance_digits(currency)
	if digits == 2:
		return round(float(value or 0), 2)
	from kamra.ledger import round_to
	return round_to(value, digits)


def advance_amount(property: str | None, total, pct: float | None = None) -> float:
	"""An advance figure at this hotel: pct% of total, or total itself."""
	from kamra.ledger import home_currency
	currency = home_currency(property) if property else None
	value = total
	if pct is not None and advance_digits(currency) == 2:
		# the float arithmetic advances have always used: an exact product
		# would move some half cents by one
		value = float(total or 0) * pct / 100
	elif pct is not None:
		value = Decimal(str(total or 0)) * Decimal(str(pct)) / 100
	return advance_round(value, currency)


def validate_voucher(property: str, voucher_code: str, nights: int,
                     check_limits: bool = True):
	"""Return the voucher doc if valid, else throw with a guest-readable reason.

	check_limits=False skips the active flag, validity dates and use limit.
	Re-pricing a booking that already holds the voucher passes it: the
	booking was accepted when it was made, and its own use would otherwise
	count against the limit (or the voucher would have expired since)."""
	name = frappe.db.get_value(
		"Discount Voucher",
		{"property": property, "voucher_code": voucher_code.strip().upper()},
	)
	if not name:
		frappe.throw(f"Voucher '{voucher_code}' does not exist.")
	v = frappe.get_doc("Discount Voucher", name)
	if check_limits:
		today = getdate(nowdate())
		if v.disabled:
			frappe.throw(f"Voucher {v.voucher_code} is no longer active.")
		if v.valid_from and getdate(v.valid_from) > today:
			frappe.throw(f"Voucher {v.voucher_code} starts on {v.valid_from}.")
		if v.valid_to and getdate(v.valid_to) < today:
			frappe.throw(f"Voucher {v.voucher_code} expired on {v.valid_to}.")
		if v.max_uses and (v.times_used or 0) >= v.max_uses:
			frappe.throw(f"Voucher {v.voucher_code} has been fully redeemed.")
	if nights < (v.min_nights or 1):
		frappe.throw(
			f"Voucher {v.voucher_code} needs a stay of at least "
			f"{v.min_nights} nights."
		)
	return v


def consume_voucher_use(voucher: str) -> None:
	"""Count one redemption, under a lock, and refuse a code that is used up.

	The check in validate_voucher is only the friendly early answer. Two
	bookings can both pass it. This update runs in the same transaction as
	the booking and only increments while the code is still under its cap
	(max_uses 0 means unlimited).
	"""
	row = frappe.db.sql(
		"""SELECT voucher_code, IFNULL(max_uses, 0), IFNULL(times_used, 0)
		   FROM `tabDiscount Voucher` WHERE name = %s FOR UPDATE""",
		voucher)
	if not row:
		frappe.throw(f"Voucher '{voucher}' does not exist.")
	code, max_uses, times_used = row[0][0], int(row[0][1] or 0), int(row[0][2] or 0)
	if max_uses and times_used >= max_uses:
		frappe.throw(f"Voucher {code} has been fully redeemed.")
	frappe.db.sql(
		"""UPDATE `tabDiscount Voucher`
		   SET times_used = COALESCE(times_used, 0) + 1
		   WHERE name = %s
		     AND (IFNULL(max_uses, 0) = 0 OR COALESCE(times_used, 0) < max_uses)""",
		voucher)


def apply_rate_plan(rate_plan: str | None, room_total: Decimal) -> Decimal:
	"""The stay's room total after its rate plan's modifier.

	The plan works on the whole stay's (season- and occupancy-priced) room
	total: Percent scales it, Amount adds to it, Absolute replaces it. The
	quote calls this, and so does the folio when it posts a night, so a
	booking and its room nights can never disagree about the plan.
	"""
	room_total = _dec(room_total)
	if not rate_plan:
		return room_total
	rp = frappe.get_doc("Rate Plan", rate_plan)
	if rp.get("own_prices"):
		return room_total  # its nights are already its own prices (active_season)
	v = _dec(rp.modifier_value)
	if rp.modifier_type == "Percent":
		return room_total * (Decimal(1) + v / Decimal(100))
	if rp.modifier_type == "Amount":
		return room_total + v
	if rp.modifier_type == "Absolute":
		return v
	return room_total


def rate_plan_factor(rate_plan: str | None, room_total: Decimal) -> Decimal:
	"""What each night of a stay is multiplied by under its rate plan.

	The quote applies the plan to the stay total and scales the room tax by
	the same ratio, which spreads the plan over the nights in proportion to
	their rates. A night's share of the planned total is therefore its rate
	times this factor - the folio uses it so each posted room night is
	exactly the night the guest was quoted."""
	room_total = _dec(room_total)
	if not rate_plan or not room_total:
		return Decimal(1)
	return apply_rate_plan(rate_plan, room_total) / room_total


def negotiated_rate_plan(property: str, company: str | None) -> str | None:
	"""The rate plan a company negotiated, as it applies at *property*.

	Corporate Accounts are chain-wide but rate plans belong to a property:
	the company's plan applies when it is this property's (and enabled);
	at a sister property the plan with the same code stands in for it.
	None when the company has no plan, or none fits here."""
	if not company:
		return None
	plan = frappe.db.get_value("Corporate Account", company,
	                           "negotiated_rate_plan")
	if not plan:
		return None
	rp = frappe.db.get_value("Rate Plan", plan,
	                         ["name", "property", "code", "disabled"],
	                         as_dict=True)
	if not rp:
		return None
	if rp.property == property:
		return None if rp.disabled else rp.name
	if rp.code:
		return frappe.db.get_value(
			"Rate Plan", {"property": property, "code": rp.code, "disabled": 0},
			"name")
	return None


# A typed nightly price is a sanity-checked figure, not a free-for-all: the
# bound is far above any real room rate in any currency but stops a stray
# digit string (or an overflow probe) from reaching the ledger.
MAX_NIGHT_PRICE = Decimal("100000000")


def refuse_with_night_prices(what: str):
	"""Nights priced by hand and `what` both set the room price: say so."""
	frappe.throw(
		_("Nightly prices typed by hand cannot be combined with {0}. "
		  "Clear the typed prices, or remove {0}.").format(what),
		title=_("Prices typed by hand"))


def normalize_night_prices(night_prices, check_in_date, check_out_date) -> dict:
	"""Validate the nightly prices a desk typed: [{date, price}, ...] (a JSON
	string works too). Returns {"YYYY-MM-DD": Decimal} - empty when none were
	typed. Nothing is coerced or dropped: a malformed payload, a date outside
	the stay, a repeated date, or a price that is not a finite number above
	zero (with at most 2 decimals) is refused with the reason."""
	if night_prices in (None, "", [], {}):
		return {}
	if isinstance(night_prices, str):
		try:
			night_prices = frappe.parse_json(night_prices)
		except Exception:
			frappe.throw(_("night_prices must be a list of {date, price}."))
	if not isinstance(night_prices, (list, tuple)):
		frappe.throw(_("night_prices must be a list of {date, price}."))
	# a day-use stay is billed as one night, on its date
	first = getdate(check_in_date)
	last = max(getdate(check_out_date), getdate(add_days(first, 1)))
	out: dict = {}
	for row in night_prices:
		if not isinstance(row, dict) or set(row) != {"date", "price"}:
			frappe.throw(_("Each night price must be exactly {date, price}."))
		try:
			day = getdate(row["date"])
		except Exception:
			day = None
		if not day or not isinstance(row["date"], str):
			frappe.throw(_("{0} is not a valid night.").format(row["date"]))
		if not first <= day < last:
			frappe.throw(_("{0} is not a night of this stay ({1} to {2}).").format(
				day, first, last))
		if str(day) in out:
			frappe.throw(_("The night {0} is priced twice.").format(day))
		raw = row["price"]
		if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
			frappe.throw(_("The price for {0} must be a number.").format(day))
		try:
			price = Decimal(str(raw).strip())
		except Exception:
			frappe.throw(_("The price for {0} must be a number.").format(day))
		if not price.is_finite() or price <= 0:
			frappe.throw(_("The price for {0} must be above zero.").format(day))
		if price > MAX_NIGHT_PRICE:
			frappe.throw(_("The price for {0} is above the highest price Kamra accepts ({1}).").format(
				day, f"{MAX_NIGHT_PRICE:,.0f}"))
		if price.as_tuple().exponent < -2:
			frappe.throw(_("The price for {0} can have at most 2 decimals.").format(day))
		out[str(day)] = price
	return out


@price_cache
def quote(
	property: str,
	room_type: str,
	check_in_date: str,
	check_out_date: str,
	adults: int = 2,
	children: int = 0,
	meal_plan: str | None = None,
	rate_plan: str | None = None,
	voucher_code: str | None = None,
	check_voucher_limits: bool = True,
	over_capacity_charge: float = 0,
	exclude_reservation: str | None = None,
	pets: int = 0,
	company: str | None = None,
	agreed_rate: float = 0,
	check_in_time: str | None = None,
	check_out_time: str | None = None,
	night_prices=None,
	check_restrictions: bool = True,
	extras_carry_levy: bool | None = None,
	levy_exempt: bool = False,
	levy_free_children: int = 0,
	voucher_cap: float = 0,
	booked_on=None,
	booking_window: bool = True,
	override_package: bool = False,
	extra_on_top: bool = False,
) -> dict:
	"""`extra_on_top`: a typed night price or an agreed rate is the room's own,
	and the guests above the base occupancy pay the rate card's extra adult /
	child price on top. Without it (bookings made before) it covers the party.

	`voucher_cap` is this stay's share of a flat voucher that one booking
	spreads over several rooms; 0 means the whole voucher. A percentage
	voucher ignores it.

	`booked_on` is the day the booking is made, for early-bird and last-minute
	discounts (today when None: a booking priced again keeps its own day).
	booking_window=False leaves them out (the channel push: a rate sent to an
	OTA has no booking day)."""
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	# a stay for a company is priced on the plan the company negotiated,
	# unless the caller named a plan of its own
	company_plan = False
	if not rate_plan and company:
		rate_plan = negotiated_rate_plan(property, company)
		company_plan = bool(rate_plan)
	nights = date_diff(check_out_date, check_in_date)
	day_use = nights == 0
	if nights < 0:
		frappe.throw("Check-out cannot be before check-in.")
	# the desk, the booking engine and agents all quote here; the channel
	# sync and stays already on the books pass False
	if check_restrictions:
		assert_stay_restrictions(property, room_type, rate_plan,
		                         check_in_date, check_out_date)

	rt = frappe.get_doc("Room Type", room_type)
	inclusive = rates_include_tax(property)
	levy_inside = rates_include_levy(property)
	# how extras (extra beds, meals, fees) are priced, kept on the quote
	reading = extra_reading(property, extras_carry_levy)
	bed_levy = reading["levy_on_extras"]
	small_ok = small_group_allows_stay(rt, check_in_date, check_out_date)
	# holiday dates can charge a small party the house rate, as a weekend does
	stay_rules = stay_season_rules(
		property, check_in_date, check_out_date, room_type,
		skip_package_minimum=bool(override_package),
	)
	if stay_rules["no_small_group"]:
		small_ok = False

	nightly = []
	room_total = Decimal(0)
	room_tax = Decimal(0)
	# a plan with its own nightly prices reads its own seasons, not the room type's
	own_plan = None if agreed_rate else own_price_plan(rate_plan)
	# Guests above the room's capacity, at the price agreed on this booking:
	# gathered per night so each night is taxed at its own rate.
	night_over_cap = _dec(over_capacity_charge)
	over_cap = Decimal(0)
	over_cap_tax = Decimal(0)
	occ_cache: dict = {}
	# long-stay discount: off each night's rate before tax, so the nights
	# locked on the booking (and billed by the folio) already carry it. A
	# desk-agreed rate is a price a person set and is left alone.
	los = None if agreed_rate else long_stay_rule(property, room_type, nights)
	los_pct = _dec(los.discount_percent) if los else Decimal(0)
	# early-bird / last-minute: off each night after the long-stay discount,
	# under the same floors; a desk-agreed or typed price is left alone
	window = (booking_window_rules(property, room_type, check_in_date, booked_on)
	          if booking_window and not agreed_rate else [])
	rails = frappe.get_all(
		"Rate Guardrail",
		filters={"property": property, "disabled": 0,
		         "room_type": ("in", [room_type, "", None])},
		fields=["name", "room_type", "floor_price", "days_of_week"]) if los or window else []
	los_saved = Decimal(0)
	window_saved = Decimal(0)
	window_rule = None
	# the nights' floors (net of tax) on a long-stay discounted stay: the
	# rate plan and a voucher stack on top and must not undercut them either
	los_floor = Decimal(0)
	day_use_meta = None

	raw_pkg = active_holiday_package(property, check_in_date, check_out_date, room_type)
	pkg = None if (agreed_rate or override_package) else raw_pkg

	# Nights the desk priced by hand. Anything that would also move the room
	# price is refused rather than quietly dropped or stacked on the typed
	# figure: the guest was told that exact price.
	typed = normalize_night_prices(night_prices, check_in_date, check_out_date)
	if typed:
		refused = (
			(voucher_code, _("a voucher")),
			(rate_plan and not company_plan, _("a rate plan")),
			(company_plan, _("the company's negotiated rate plan")),
			(agreed_rate, _("an agreed rate")),
			(los, _("the long-stay discount")),
			(pkg, _("a holiday package")),
		)
		for hit, what in refused:
			if hit:
				refuse_with_night_prices(what)
	if pkg:
		pkg_doc = frappe.get_doc("Holiday Package", pkg.name)
		pkg_nights = int(getattr(pkg, "package_nights", None) or getattr(pkg, "minimum_nights", None) or 1)
		billable_nights = max(nights, 1)

		# The package base covers up to pkg_nights
		pkg_base_rate = pkg_doc.package_price_for(adults, children, nights=pkg_nights)
		stay_dates = [add_days(check_in_date, i) for i in range(billable_nights)]

		if billable_nights <= pkg_nights:
			base_per_night = (pkg_base_rate / Decimal(billable_nights)).quantize(Decimal(1).scaleb(-digits))
			accum = Decimal(0)
			for i, d in enumerate(stay_dates):
				rate = (pkg_base_rate - accum) if i == billable_nights - 1 else base_per_night
				accum += rate

				rate, gst = room_net_rate(property, rt, rate, night_over_cap,
					bed_holds_levy=bed_levy, nights=nights)
				if night_over_cap:
					net = extra_net(property, night_over_cap, gst, reading)
					over_cap += net
					over_cap_tax += net * gst / Decimal(100)

				nightly.append({
					"date": str(d),
					"rate": float(rate),
					"gst_rate": float(gst),
					"demand_premium_pct": 0,
					"package": pkg.package_name,
					"occupancy": 0
				})
				room_total += rate
				room_tax += rate * gst / Decimal(100)
		else:
			# Identify which dates are package dates (prefer inside [start_date, end_date])
			inside_pkg = [d for d in stay_dates if getdate(pkg.start_date) <= getdate(d) <= getdate(pkg.end_date)]
			outside_pkg = [d for d in stay_dates if not (getdate(pkg.start_date) <= getdate(d) <= getdate(pkg.end_date))]

			# Sort outside_pkg by proximity to package window
			def _dist(d):
				dt = getdate(d)
				if dt < getdate(pkg.start_date):
					return (getdate(pkg.start_date) - dt).days
				return (dt - getdate(pkg.end_date)).days
			outside_pkg.sort(key=_dist)

			if len(inside_pkg) >= pkg_nights:
				pkg_dates_set = set(inside_pkg[:pkg_nights])
			else:
				needed = pkg_nights - len(inside_pkg)
				pkg_dates_set = set(inside_pkg + outside_pkg[:needed])

			package_daily = (pkg_base_rate / Decimal(pkg_nights)).quantize(Decimal(1).scaleb(-digits))
			fixed_extra = _dec(getattr(pkg, "extra_night_price", 0))
			pct_raw = getattr(pkg, "extra_night_percent", None)
			pct_extra = float(pct_raw) if (pct_raw is not None and pct_raw != "") else 100.0

			if fixed_extra > 0:
				extra_night_rate = fixed_extra
			else:
				extra_night_rate = (package_daily * Decimal(str(pct_extra)) / Decimal(100)).quantize(Decimal(1).scaleb(-digits))

			base_per_night = package_daily
			accum = Decimal(0)
			pkg_count = len(pkg_dates_set)
			pkg_i = 0

			for d in stay_dates:
				if d in pkg_dates_set:
					pkg_i += 1
					rate = (pkg_base_rate - accum) if pkg_i == pkg_count else base_per_night
					accum += rate
					label = pkg.package_name
				else:
					rate = extra_night_rate
					label = f"{pkg.package_name} (Diária Adicional)"

				rate, gst = room_net_rate(property, rt, rate, night_over_cap,
					bed_holds_levy=bed_levy, nights=nights)
				if night_over_cap:
					net = extra_net(property, night_over_cap, gst, reading)
					over_cap += net
					over_cap_tax += net * gst / Decimal(100)

				nightly.append({
					"date": str(d),
					"rate": float(rate),
					"gst_rate": float(gst),
					"demand_premium_pct": 0,
					"package": label,
					"occupancy": 0
				})
				room_total += rate
				room_tax += rate * gst / Decimal(100)
	else:
		# a day-use stay bills one "night" on the check-in date
		for i in range(max(nights, 1)):
			date = add_days(check_in_date, i)
			season = active_season(property, date, room_type, own_plan)
			rate = seasoned_rate(season, rt, adults, children, date,
			                     allow_small_group=small_ok)
			# demand pricing: when the house fills past a hurdle tier, the
			# premium applies and the tier's floor holds - decided here, in
			# code, never by the caller
			if str(date) not in occ_cache:
				occ_cache[str(date)] = forecast_occupancy(
					property, date, exclude=exclude_reservation)
			# a price typed in the Rate calendar is final: no busy-house
			# premium or floor, no long-stay discount (is_final_price)
			final = is_final_price(season)
			rate, tier = ((rate, None) if final else demand_adjust(
				property, room_type, date, rate, occupancy=occ_cache[str(date)]))
			share_figure = None  # the card's own price
			hand = typed.get(str(date))
			on_top = extra_guests_amount(season, rt, adults, children, date, small_ok) \
				if extra_on_top and (agreed_rate or hand is not None) else Decimal(0)
			if agreed_rate:
				# a rate the desk agreed replaces the card and the premium
				rate, tier = _dec(agreed_rate) + on_top, None
				share_figure = rate
			if hand is not None:
				# a night the desk priced: replaces the card, the season and
				# any demand premium. In a tax-inclusive property the typed
				# figure is gross, and the slab / back-out below read it the
				# way they read the card.
				rate, tier = hand + on_top, None
				share_figure = rate
			if (los_pct or window) and not final and hand is None:
				# never below the owner's floor or the hurdle tier's minimum for
				# this night (a rate already under them is not raised by them)
				rail = rail_for_day(rails, room_type,
				                    getdate(date).strftime("%a").lower())
				floor = max(_dec(rail.floor_price) if rail else Decimal(0),
				            _dec(tier["min_rate"]) if tier else Decimal(0))
				floor = min(rate, floor)
				los_off = max(rate * (Decimal(1) - los_pct / Decimal(100)), floor)
				off, won = booking_window_rate(window, los_off)
				off = max(off, floor)
				net_off, _gst_off = room_net_rate(property, rt, off, night_over_cap,
					bed_holds_levy=bed_levy, nights=nights)
				# what a displayed amount is worth before tax (and levy) on this night
				share = net_off / off if (inclusive or levy_inside) and off else Decimal(1)
				los_saved += (rate - los_off) * share
				window_saved += (los_off - off) * share
				if won and off < los_off and not window_rule:
					window_rule = won
				los_floor += floor * share
				rate = off
			# The agreed amount for extra beds counts toward the slab even though
			# it bills as its own line: GST reads what the unit fetches for the
			# day, not the occupancy its rate card started from. A room at 7,000
			# with 2,000 of extra beds is a 9,000 night, so 18%, not 5%.
			# the configured price is what the guest is shown: back the levy
			# and / or the tax out of it to get the taxable room rate
			rate, gst = room_net_rate(property, rt, rate, night_over_cap,
					bed_holds_levy=bed_levy, nights=nights)
			if night_over_cap:
				net = extra_net(property, night_over_cap, gst, reading)
				over_cap += net
				over_cap_tax += net * gst / Decimal(100)
			# an agreed or typed price without `extra_on_top` covers the whole party
			extra_part = Decimal(0) if (agreed_rate or hand is not None) and not extra_on_top else rate * extra_guests_share(
				season, rt, adults, children, date, share_figure, small_ok)
			nightly.append({"date": str(date), "rate": float(rate),
			                **({"extra_guest_rate": float(extra_part)} if extra_part else {}),
			                "gst_rate": float(gst),
			                "demand_premium_pct": tier["premium_pct"] if tier else 0,
			                "occupancy": occ_cache[str(date)],
			                **({"hand_set": True, "typed_price": float(hand)}
			                   if hand is not None else {})})
			room_total += rate
			room_tax += rate * gst / Decimal(100)

	# Hourly / block day-use: replace the one nightly rate with hours/blocks
	# from the planned slot. Overnight stays and Nightly day-use plans are
	# untouched. An agreed desk rate still wins.
	if day_use and not agreed_rate:
		from kamra.day_use import quote_day_use_amount
		# Gross nightly (before tax back-out) as the Full-day overstay stand-in.
		nightly_gross = room_displayed_rate(
			property, room_total, nightly[0]["gst_rate"] if nightly else 0)
		day_use_meta = quote_day_use_amount(
			property, rate_plan, check_in_time, check_out_time, nightly_gross)
		if day_use_meta:
			gross = _dec(day_use_meta["amount"])
			rate, gst = room_net_rate(property, rt, gross, night_over_cap,
					bed_holds_levy=bed_levy, nights=nights)
			nightly[0] = {
				"date": str(check_in_date), "rate": float(rate),
				"gst_rate": float(gst),
				"demand_premium_pct": 0,
				"occupancy": occ_cache.get(str(check_in_date), 0),
				"billing_basis": day_use_meta["billing_basis"],
				"units": day_use_meta["units"],
				"unit_rate": float(
					rate / _dec(day_use_meta["units"])
					if day_use_meta["units"] else rate),
				"hours": day_use_meta["hours"],
			}
			room_total = rate
			room_tax = rate * gst / Decimal(100)
			# Hourly/block plans own the room total; nightly modifiers do not
			# stack on top (Absolute would wipe the hour math).
			rate_plan_applied = True
		else:
			rate_plan_applied = False
	else:
		rate_plan_applied = False

	# the plan that moves this stay's room price, and its meals when it says so
	room_plan = rate_plan if not agreed_rate and not rate_plan_applied else None
	if room_plan:
		old_room_total = room_total
		room_total = max(apply_rate_plan(rate_plan, room_total), los_floor)
		if old_room_total:
			room_tax *= room_total / old_room_total
			los_saved *= room_total / old_room_total
			window_saved *= room_total / old_room_total

	from kamra.folio import _fnb_gst
	FNB_GST = _fnb_gst(property)

	billable_nights = max(nights, 1)
	meal_total = Decimal(0)
	if meal_plan:
		mp = frappe.get_doc("Meal Plan", meal_plan)
		meal_total = billable_nights * meal_night_net(property, mp, adults, children,
		                                              reading, room_plan)
	if meal_plan:
		from kamra.tax_split import meal_rate, meal_split
		FNB_GST = meal_rate(property, meal_split(property, mp))
	meal_tax = meal_total * _dec(FNB_GST) / Decimal(100)

	subtotal = room_total + meal_total

	discount = Decimal(0)
	voucher_name = None
	if voucher_code:
		v = validate_voucher(property, voucher_code, max(nights, 1),
		                     check_limits=check_voucher_limits)
		voucher_name = v.name
		if v.discount_type == "Percent":
			discount = subtotal * _dec(v.value) / Decimal(100)
		else:
			discount = min(_dec(v.value), subtotal)
			if flt(voucher_cap) > 0:
				discount = min(discount, _dec(voucher_cap))
		# ponytail: the floor guard covers long-stay stays only; a voucher
		# or rate plan alone keeps its old behaviour
		discount = min(discount, max(Decimal(0), subtotal - los_floor))

	taxable = subtotal - discount
	# discount reduces tax proportionally across the blended rate
	gross_tax = room_tax + meal_tax
	tax = gross_tax * (taxable / subtotal) if subtotal else Decimal(0)

	# Cleaning fee (ADR-008): separate line; taxable at room GST when enabled.
	prop = frappe.get_cached_doc("Property", property)
	cleaning = _dec(prop.get("cleaning_fee") or 0)
	cleaning_tax = Decimal(0)
	if cleaning > 0:
		# Use the stay's average room GST as the cleaning tax rate.
		avg_gst = (room_tax / room_total * Decimal(100)) if room_total else Decimal(0)
		if not cint(prop.get("cleaning_fee_taxable")
		            if prop.get("cleaning_fee_taxable") is not None else 1):
			avg_gst = Decimal(0)
		cleaning = extra_net(property, cleaning, avg_gst, reading)
		cleaning_tax = cleaning * avg_gst / Decimal(100)
		tax += cleaning_tax
		total_base = taxable + cleaning
	else:
		total_base = taxable

	# The extra beds bill as their own line rather than buried in the room
	# rate: the guest is told what the house costs and what the extra beds
	# cost, and the desk agreed the second number separately. A rate plan or
	# a discount does not touch it - it is a figure a person agreed.
	if over_cap > 0:
		tax += over_cap_tax
		total_base += over_cap

	# Pets: their own line, taxed at the stay's room GST like the cleaning
	# fee. A voucher discounts the stay, not the pet charge.
	pets = max(0, cint(pets))
	pet_fee = pet_charge_amount(prop, pets, billable_nights)
	pet_tax = Decimal(0)
	if pet_fee > 0:
		avg_gst = (room_tax / room_total * Decimal(100)) if room_total else Decimal(0)
		pet_fee = extra_net(property, pet_fee, avg_gst, reading)
		pet_tax = pet_fee * avg_gst / Decimal(100)
		tax += pet_tax
		total_base += pet_fee

	# Room levy (municipality fee, city / tourism tax): a % of the room rate
	# net of discount, posted per night as its own folio line
	# - or a fixed amount per person or per room night (city tax), which a
	# discount does not touch
	levy_pct = _dec(prop.get("room_levy_percent") or 0) if levy_is_percent(prop) else Decimal(0)
	levy = levy_tax = Decimal(0)
	if levy_pct > 0 and room_total and not levy_exempt:
		room_net = room_total * (taxable / subtotal) if subtotal else room_total
		levy = room_net * levy_pct / Decimal(100)
	elif room_total:
		levy = fixed_levy_night(
			prop, adults, children, levy_exempt, room_type, levy_free_children
		) * fixed_levy_nights(prop, billable_nights)
	if levy:
		if cint(prop.get("room_levy_taxable") if prop.get("room_levy_taxable") is not None else 1):
			avg_gst = room_tax / room_total * Decimal(100)
			levy_tax = levy * avg_gst / Decimal(100)
		tax += levy_tax
		total_base += levy

	# "Levy applies to room only" switched off: the extras carry it too, each
	# on its price before any voucher, billed as a line of its own
	extras_levy = extras_levy_tax = Decimal(0)
	if reading["levy_on_extras"] and not levy_exempt:
		for amount, amount_tax in ((over_cap, over_cap_tax), (meal_total, meal_tax),
		                           (cleaning, cleaning_tax), (pet_fee, pet_tax)):
			extras_levy += amount * levy_pct / Decimal(100)
			if levy_is_taxed(property):
				extras_levy_tax += amount_tax * levy_pct / Decimal(100)
		tax += extras_levy_tax
		total_base += extras_levy

	# the total the bill will ask for (kamra.ledger.rounding_for, as the folio):
	# the difference sits outside the tax
	from kamra.ledger import rounding_for
	rounding = rounding_for(property, total_base + tax)
	total = total_base + tax + rounding
	effective_pct = float(tax / total_base * 100) if total_base else 0

	deposit_required = float(prop.get("security_deposit_amount") or 0)

	room_label = "Room nights"
	if day_use_meta:
		room_label = day_use_meta.get("description") or "Day use"
	line_items = [
		{
			"component": "accommodation",
			"description": room_label,
			"amount": float(room_total),
			"tax_amount": float(room_tax * (taxable / subtotal) if subtotal else 0),
			"tax_rate": float(room_tax / room_total * 100) if room_total else 0,
			"is_tax_inclusive": bool(inclusive),
			"nights_applied": billable_nights,
		},
	]
	if los_saved > 0:
		# already inside the room nights above: shown, not subtracted again
		line_items[0]["description"] = (
			f"Room nights, long stay {float(los_pct):g}% off")
		line_items[0]["long_stay_discount"] = round(float(los_saved), digits)
	if window_saved > 0:
		line_items[0]["description"] += (
			", early booking" if window_rule.rule == EARLY_BIRD else ", last minute")
		line_items[0]["booking_window_discount"] = round(float(window_saved), digits)
	if meal_total:
		line_items.append({
			"component": "meal_plan",
			"description": "Meal plan",
			"amount": float(meal_total),
			"tax_amount": float(meal_tax * (taxable / subtotal) if subtotal else 0),
			"nights_applied": billable_nights,
		})
	if over_cap > 0:
		line_items.append({
			"component": "over_capacity",
			"description": "Extra guests by arrangement",
			"amount": float(over_cap),
			"tax_amount": float(over_cap_tax),
			"tax_rate": float(over_cap_tax / over_cap * 100) if over_cap else 0,
			"is_tax_inclusive": bool(inclusive),
			"nights_applied": billable_nights,
		})
	if cleaning > 0:
		line_items.append({
			"component": "cleaning_fee",
			"description": "Cleaning fee",
			"amount": float(cleaning),
			"tax_amount": float(cleaning_tax),
			"nights_applied": 0,
		})
	if pet_fee > 0:
		line_items.append({
			"component": "pet_charge",
			"description": f"Pets × {pets}",
			"amount": float(pet_fee),
			"tax_amount": float(pet_tax),
			"nights_applied": billable_nights
				if prop.get("pet_charge_basis") == "Per night" else 0,
		})
	if levy:
		line_items.append({
			"component": "room_levy",
			"description": prop.get("room_levy_label") or "Room levy",
			"amount": float(levy),
			"tax_amount": float(levy_tax),
			"nights_applied": billable_nights if levy_is_percent(prop)
				else fixed_levy_nights(prop, billable_nights),
		})
	if extras_levy:
		line_items.append({
			"component": "extras_levy",
			"description": _("{0} on extras").format(
				prop.get("room_levy_label") or "Levy"),
			"amount": float(extras_levy),
			"tax_amount": float(extras_levy_tax),
			"nights_applied": billable_nights,
		})
	if discount:
		line_items.append({
			"component": "promotion",
			"description": "Discount",
			"amount": -float(discount),
			"tax_amount": 0.0,
			"nights_applied": billable_nights,
		})

	adv_pct, adv_season = advance_percent(property, stay_rules)

	from frappe.utils import now_datetime
	out = {
		"nights": nights,
		"day_use": day_use,
		"nightly": nightly,
		"room_total": float(room_total),
		"meal_total": float(meal_total),
		"cleaning_fee": float(cleaning),
		"over_capacity_total": float(over_cap),
		"pets": pets,
		"pet_charge": float(pet_fee),
		"room_levy": float(levy),
		"extras_levy": float(extras_levy),
		"levy_label": prop.get("room_levy_label")
		              or ("Levy" if reading["levy_on_extras"] else "Room levy"),
		# how this quote read its extras: the folio bills them the same way
		**reading,
		"discount": float(discount),
		"voucher": voucher_name,
		# the long-stay discount already taken off the room nights
		"long_stay": {"rule": los.name, "min_nights": int(los.min_nights),
		              "percent": float(los_pct),
		              "amount": round(float(los_saved), digits)}
		if los_saved > 0 else None,
		# the early-bird or last-minute discount already in the room nights
		"booking_window": {"rule": window_rule.name, "kind": window_rule.rule,
		                   "days": cint(window_rule.days),
		                   "discount_type": window_rule.discount_type,
		                   "value": float(window_rule.value or 0),
		                   "amount": round(float(window_saved), digits)}
		if window_saved > 0 else None,
		# what the booking should secure in advance: the % its dates ask
		# for (a season's advance %, else the property's usual deposit %)
		"advance": {"percent": adv_pct, "season": adv_season,
		            "amount": advance_amount(property, float(total), adv_pct)},
		"package": {
			"name": pkg.name,
			"package_name": pkg.package_name,
			"start_date": str(pkg.start_date),
			"end_date": str(pkg.end_date),
			"package_nights": pkg_nights,
			"extra_night_percent": pct_extra if "pct_extra" in locals() else float(getattr(pkg, "extra_night_percent", 0) or 100),
			"extra_night_price": float(extra_night_rate if "extra_night_rate" in locals() else (getattr(pkg, "extra_night_price", 0) or 0)),
			"inclusions": pkg.inclusions or "",
			"flyer_image": pkg.flyer_image or None,
			"ota_strategy": pkg.ota_strategy,
			"ota_daily_rate": float(pkg.ota_daily_rate or 0)
		} if pkg else None,
		"holiday_package_rule": {
			"name": raw_pkg.name,
			"package_name": raw_pkg.package_name,
			"start_date": str(raw_pkg.start_date),
			"end_date": str(raw_pkg.end_date),
			"package_nights": int(getattr(raw_pkg, "package_nights", None) or getattr(raw_pkg, "minimum_nights", None) or 1),
			"requires_override": bool(
				not day_use and nights < int(getattr(raw_pkg, "package_nights", None) or getattr(raw_pkg, "minimum_nights", None) or 1)
			),
		} if raw_pkg else None,
		"rate_plan": rate_plan or None,
		"amount_before_tax": float(total_base),
		"tax_percent": round(effective_pct, 2),
		"tax_amount": float(tax),
		"rounding_adjustment": float(rounding),
		"amount_after_tax": float(total),
		"line_items": line_items,
		"totals": {
			"subtotal": float(subtotal + cleaning + pet_fee + levy + extras_levy),
			"discount": float(discount),
			"tax": float(tax),
			"total": float(total),
			"deposit_required": deposit_required,
		},
		"currency": prop.get("currency") or default_currency(pack_for(property)),
		"quote_version": 1,
		# the date rules this stay runs into, so a booking page or an agent
		# can say why a stay needs two nights or full payment
		"stay_rules": {k: stay_rules[k] for k in (
			"minimum_nights", "season", "non_refundable", "full_payment",
			"is_holiday", "holiday", "advance_percent", "advance_season")},
		"is_holiday": stay_rules["is_holiday"],
		"quoted_at": str(now_datetime()),
		# the desk books inside a cut-off or past the max advance with this warning
		"restriction_warning": lead_time_warning(
			property, room_type, rate_plan, check_in_date, check_out_date)
			if check_restrictions else None,
	}
	if day_use_meta:
		out["day_use_billing"] = {
			"billing_basis": day_use_meta["billing_basis"],
			"units": day_use_meta["units"],
			"hours": day_use_meta["hours"],
			"unit_rate": day_use_meta["unit_rate"],
			"full_day": bool(day_use_meta.get("full_day")),
			"description": day_use_meta.get("description"),
		}
	return out
