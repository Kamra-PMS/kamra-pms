"""Whitelisted API for the Kamra front-desk UI.

Every endpoint here is also, by design, an agent tool: the same governed
surface serves the React console today and the MCP layer next.
"""

import json
import math
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, formatdate, get_datetime, getdate, now_datetime, nowdate

from kamra.activity import log_row, noted, picked, room_number
from kamra.activity import record as record_change
from kamra.authz import act_as, assert_property_access, require_it_admin, require_perm, require_roles
from kamra.csrf import session_csrf_token
from kamra.day_use import hhmm
from kamra.install import AGENT_EMAIL
from kamra.pricing import price_cache

# The apps a property actually runs. The launcher and the sidebar read
# this so a serviced-apartment operator never sees an empty restaurant.
ALL_MODULES = ("front-desk", "housekeeping", "operations", "fnb", "events",
               "revenue", "finance", "booking-engine", "admin")
# switched on by a property that uses them, never by the "empty = all" default:
# hotel phones need a phone system (kamra.pbx)
OPT_IN_MODULES = ("phones",)
# Kamra Cloud's plan page: the owner types their email and gets a sign-in link
CLOUD_ACCOUNT_URL = "https://cloud.kamrapms.com/account"


def _plan_module_names(raw) -> set:
	"""site_config may store a comma-separated string (the hub) or a JSON list."""
	parts = raw if isinstance(raw, (list, tuple, set)) else str(raw).split(",")
	return {str(m).strip() for m in parts if str(m).strip()}


def plan_modules() -> set | None:
	"""The modules this site's Kamra Cloud plan covers, or None for no cap
	(self-hosted). The hub writes site_config kamra_allowed_modules when it
	makes the site and on every plan change. Front desk and admin always run."""
	raw = frappe.conf.get("kamra_allowed_modules")
	if not raw:
		return None
	return _plan_module_names(raw) | {"front-desk", "admin"}


def running_modules(property: str) -> list:
	"""What the property switched on (empty = all), within its plan. Every
	module gate reads this, so a module outside the plan is off everywhere."""
	raw = frappe.db.get_value("Property", property, "enabled_modules")
	picked = [m.strip() for m in (raw or "").split(",") if m.strip()] or list(ALL_MODULES)
	cap = plan_modules()
	return [m for m in picked if cap is None or m in cap]


def sync_plan_modules():
	"""After an upgrade, switch on what the plan newly covers (every few
	minutes, scheduler). The first run only records the plan, so a module a
	hotel switched off stays off; a downgrade hides modules but keeps them saved."""
	cap = plan_modules()
	if cap is None:
		return
	seen = frappe.db.get_default("kamra_plan_modules_seen")
	now = ",".join(sorted(cap))
	if seen == now:
		return
	if seen is not None:
		added = cap - set(seen.split(","))
		for name, raw in frappe.get_all("Property", fields=["name", "enabled_modules"], as_list=True):
			picked = {m.strip() for m in (raw or "").split(",") if m.strip()}
			if picked and added - picked:   # empty = all: nothing to add
				frappe.db.set_value("Property", name, "enabled_modules", ",".join(sorted(picked | added)))
	frappe.db.set_default("kamra_plan_modules_seen", now)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- scheduler job outside the request cycle; persists the switched-on modules


@frappe.whitelist()
def plan_lock() -> dict:
	"""For the launcher and Settings: the plan's modules (None = no cap), the
	modules it leaves locked, and where the owner unlocks them."""
	cap = plan_modules()
	# Phones is opt-in (not in ALL_MODULES) but still a Cloud-plan module:
	# omitted from the plan means locked, same as F&B or Finance.
	lockable = ALL_MODULES + OPT_IN_MODULES
	return {"modules": sorted(cap) if cap is not None else None,
	        "locked": [m for m in lockable if cap is not None and m not in cap],
	        "unlock_url": frappe.conf.get("kamra_cloud_account_url") or CLOUD_ACCOUNT_URL}


@frappe.whitelist()
@require_perm("Property", "view_modules")
def enabled_modules(property: str) -> list:
	"""Which parts of Kamra this property runs. Empty setting = all of
	them, so an existing property keeps working untouched. Capped at the
	Kamra Cloud plan (plan_modules)."""
	return running_modules(property)


@frappe.whitelist()
@require_perm("Property", "view_modules")
def hotel_mode(property: str) -> str:
	"""Simple (a short menu for a small hotel) or Advanced (the full menu).
	It only shapes the menu and Today: access and data stay the same.
	Changed in Settings, Property."""
	from kamra.settings import get_setting
	return get_setting(property, "hotel_mode")


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def set_enabled_modules(property: str, modules) -> dict:
	"""Turn parts of the product on or off for one property."""
	if isinstance(modules, str):
		modules = [m.strip() for m in modules.split(",")]
	unknown = [m for m in modules if m and m not in ALL_MODULES + OPT_IN_MODULES]
	if unknown:
		frappe.throw(_("Unknown module(s): {0}").format(", ".join(unknown)))
	cap = plan_modules()
	locked = [m for m in modules if m and cap is not None and m not in cap]
	if locked:
		frappe.throw(_("Not in your Kamra Cloud plan: {0}. Unlock it from your Kamra Cloud account.").format(", ".join(locked)))
	# Front desk is the product. Admin holds Settings, Rooms and Room
	# Types - switch it off and you lose the only screen that could switch
	# it back on, and the ability to add a room at all. Neither is optional.
	picked = sorted({m for m in modules if m} | {"front-desk", "admin"})
	frappe.db.set_value("Property", property, "enabled_modules",
	                    ",".join(picked))
	return {"ok": True, "modules": picked}


@frappe.whitelist(allow_guest=True, methods=["GET"])
def csrf_token():
	"""The session's current CSRF token. An open tab asks for it when its
	page-load token went stale because someone signed in or out in another
	tab (Frappe rotates the token on login). None for a guest. A GET, like
	the boot page that already carries the token, and readable only by the
	same origin."""
	if frappe.session.user == "Guest":
		return None
	return session_csrf_token()


@frappe.whitelist(allow_guest=True)
def whoami():
	"""Current user + roles - drives which modules the UI shows.

	allow_guest so the SPA's initial "am I logged in?" probe returns
	{user: "Guest"} cleanly instead of a 403 in the console.
	"""
	user = frappe.session.user
	out = {
		"user": user,
		"full_name": frappe.db.get_value("User", user, "full_name") or user,
		"roles": frappe.get_roles(user),
	}
	if user != "Guest":
		out["can"] = my_permissions()
	return out


def my_permissions() -> dict:
	"""{doctype: [permission types]} the signed-in user holds on Kamra's
	doctypes - Frappe's role permissions, as Role Permission Manager has
	them. The SPA draws apps (Property: app_*), menus and buttons from it."""
	from frappe.permissions import get_role_permissions
	out = {}
	for dt in frappe.get_all("DocType", filters={"module": "Kamra", "istable": 0}, pluck="name"):
		perms = get_role_permissions(frappe.get_meta(dt))
		held = sorted(k for k, v in perms.items()
		              if v == 1 and k not in ("has_if_owner_enabled", "if_owner"))
		if held:
			out[dt] = held
	return out


@frappe.whitelist()
@require_it_admin
def developer_info():
	"""REST base URL + whether the current user already has an API key.

	Drives the on-site Developers page. The secret itself is never returned
	here - Frappe stores it hashed; it's only shown once, at generation time.
	"""
	user = frappe.session.user
	return {
		"user": user,
		"has_key": bool(frappe.db.get_value("User", user, "api_key")),
		"base_url": frappe.utils.get_url(),
	}


@frappe.whitelist(methods=["POST"])
@require_it_admin
def generate_api_key():
	"""Generate (or rotate) the current user's REST API key + secret.

	Self-service: acts only on the signed-in user, so any authenticated staff
	member can mint a key scoped to their own roles. The secret is returned
	once here and stored hashed thereafter.
	"""
	user = frappe.session.user
	if user == "Guest":
		frappe.throw("Sign in to generate an API key.")
	from kamra.mcp_http import CONNECTOR_KEY_PREFIX
	doc = frappe.get_doc("User", user)
	api_secret = frappe.generate_hash(length=15)
	# a personal MCP connector key works on /mcp only: replace it
	if not doc.api_key or doc.api_key.startswith(CONNECTOR_KEY_PREFIX):
		doc.api_key = frappe.generate_hash(length=15)
	doc.api_secret = api_secret
	doc.save(ignore_permissions=True)
	log_row("api_key_issued", "User", user, None, "A new API key; the old one stopped working")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return {"api_key": doc.api_key, "api_secret": api_secret}


# What a public upload may be called. /files/ is served inline from the PMS
# origin by extension, so an .html or .SVG name would run script there.
_IMAGE_EXTS = frozenset(("jpg", "jpeg", "png", "webp", "gif", "heic", "heif"))
_VIDEO_EXTS = frozenset(("mp4", "mov", "webm", "m4v", "3gp", "avi"))


def _check_upload_ext(filename: str | None, allowed: frozenset) -> None:
	import os
	ext = os.path.splitext(filename or "")[1].lstrip(".").lower()
	if ext not in allowed:
		frappe.throw(_("This file type can't be uploaded. Use one of: {0}.")
		             .format(", ".join(sorted(allowed))))


@frappe.whitelist()
@require_perm("Property", "upload_images")
def upload_room_image():
	"""Uploads an image file for room types / properties to public files."""
	req = getattr(frappe.local, "request", None)
	files = getattr(req, "files", {}) if req else {}
	if "file" not in files:
		frappe.throw("No file uploaded.")
	file = files["file"]
	filename = file.filename
	_check_upload_ext(filename, _IMAGE_EXTS)
	content = file.stream.read()

	from frappe.utils.file_manager import save_file
	saved = save_file(filename, content, None, None, is_private=0)
	return {"file_url": saved.file_url}


def _room_guardrails(property: str, room_type: str) -> list:
	"""The active rails that can govern this room type: its own and the
	property-wide ones."""
	return frappe.get_all(
		"Rate Guardrail",
		filters={"property": property, "disabled": 0,
		         "room_type": ("in", [room_type, "", None])},
		fields=["name", "room_type", "floor_price", "ceiling_price",
		        "days_of_week"],
	)


def _assert_above_hurdle(property: str, room_type: str, day, rate: float) -> None:
	"""The hurdle is the DYNAMIC floor: when a demand tier is active for the
	night, a rate set by hand can't undercut its minimum sell rate."""
	from kamra.localization import money_text
	from kamra.pricing import demand_tier

	tier = demand_tier(property, room_type, day)
	if tier and tier["min_rate"] and rate < tier["min_rate"]:
		frappe.throw(
			f"Blocked by the hurdle rate: occupancy for {day} is "
			f"{tier['occupancy']:.0f}%, so the minimum sell rate is "
			f"{money_text(property, tier['min_rate'])} - "
			f"{money_text(property, rate)} undercuts it."
		)


def _assert_within_guardrails(guardrails, room_type, rate: float,
                              start_date, end_date, property: str | None = None,
                              night: str | None = None,
                              days_of_week: str | None = None) -> list:
	"""Refuse a rate that breaks the owner's rails on any covered day in the range,
	and return the rails that were actually applied. The refusal shows money in
	`property`'s currency and names `night` when the caller prices night by night.

	Rails can be scoped to days of the week, so a property can hold a hard
	weekend floor while still allowing a midweek discount. The most specific
	rail wins for each day: room-type + days, then room-type, then
	property-wide + days, then property-wide.
	"""
	applied: list = []
	if not guardrails:
		return applied
	from frappe.utils import add_days, date_diff

	from kamra.localization import money_text
	from kamra.pricing import days_cover, rail_for_day

	span = min(int(date_diff(end_date, start_date)) + 1, 92)
	checked: set = set()
	for i in range(span):
		day = add_days(start_date, i)
		day_abbr = getdate(day).strftime("%a").lower()
		if days_of_week and not days_cover(days_of_week, day_abbr):
			continue
		if day_abbr in checked:
			continue  # the rails repeat weekly; one check per weekday is enough
		checked.add(day_abbr)
		rail = rail_for_day(guardrails, room_type, day_abbr)
		if not rail:
			continue
		if rail.name not in applied:
			applied.append(rail.name)
		scope = f" on {day_abbr.title()}" if rail.days_of_week else ""
		if night:
			scope = f" for {night}"
		if rate < float(rail.floor_price):
			frappe.throw(
				f"Blocked by guardrail {rail.name}: {money_text(property, rate)} is below "
				f"the floor of {money_text(property, rail.floor_price)}{scope}."
			)
		if rate > float(rail.ceiling_price):
			frappe.throw(
				f"Blocked by guardrail {rail.name}: {money_text(property, rate)} is above "
				f"the ceiling of {money_text(property, rail.ceiling_price)}{scope}."
			)
	return applied


# set_room_rate names the seasons it writes with this prefix, and only ever
# updates or removes seasons that carry it: a season made by hand is the owner's
_RATE_SET_PREFIX = "Rate set "

_CANONICAL_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_WEEKDAY_ALIASES = {
	"mon": "Mon", "monday": "Mon", "lun": "Mon", "lunes": "Mon",
	"seg": "Mon", "segunda": "Mon", "segunda-feira": "Mon", "segunda feira": "Mon", "2a": "Mon",
	"tue": "Tue", "tues": "Tue", "tuesday": "Tue", "mar": "Tue", "martes": "Tue",
	"ter": "Tue", "terca": "Tue", "terca-feira": "Tue", "terca feira": "Tue", "3a": "Tue",
	"wed": "Wed", "wednesday": "Wed", "mie": "Wed", "mier": "Wed", "miercoles": "Wed",
	"qua": "Wed", "quarta": "Wed", "quarta-feira": "Wed", "quarta feira": "Wed", "4a": "Wed",
	"thu": "Thu", "thur": "Thu", "thurs": "Thu", "thursday": "Thu", "jue": "Thu", "jueves": "Thu",
	"qui": "Thu", "quinta": "Thu", "quinta-feira": "Thu", "quinta feira": "Thu", "5a": "Thu",
	"fri": "Fri", "friday": "Fri", "vie": "Fri", "viernes": "Fri",
	"sex": "Fri", "sexta": "Fri", "sexta-feira": "Fri", "sexta feira": "Fri", "6a": "Fri",
	"sat": "Sat", "saturday": "Sat", "sab": "Sat", "sabado": "Sat",
	"sun": "Sun", "sunday": "Sun", "dom": "Sun", "domingo": "Sun",
}
_WEEKEND_ALIASES = {"weekend", "weekends", "fin de semana", "fines de semana", "fim de semana", "fds"}
_WEEKDAY_GROUP_ALIASES = {
	"weekday", "weekdays", "entre semana", "dia de semana", "dias de semana",
	"dias uteis", "dia util", "dias habiles", "dia habil",
}
_ALL_DAYS_ALIASES = {"all", "every day", "everyday", "todos", "todas", "todos los dias", "todos os dias", "*"}
_ALL_ROOM_TYPES_ALIASES = {
	"", "all", "todos", "todas", "all room types", "todos los cuartos",
	"todos os quartos", "todas las habitaciones", "todas as acomodacoes", "*",
}


def _strip_accents(value: str) -> str:
	import unicodedata
	return unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii")


def _normalize_days_of_week(days_of_week: list | tuple | set | str | None, *, strict: bool = True) -> str | None:
	"""Canonicalize weekday selectors to sorted English abbreviations ('Mon,Tue,Wed') or None (all days).

	Treats empty, '*', 'all', or all 7 days equivalently as None so deduplication
	matches regardless of order, language (EN/ES/PT), or shorthand ('weekend' == 'Sat,Sun').
	"""
	if days_of_week is None:
		return None
	if isinstance(days_of_week, str):
		raw = days_of_week.strip()
		if not raw:
			return None
		if raw.startswith("[") and raw.endswith("]"):
			try:
				parsed = json.loads(raw)
				if isinstance(parsed, list):
					days_of_week = parsed
			except ValueError:
				pass  # not JSON: read it as a comma list below
	if isinstance(days_of_week, (list, tuple, set)):
		tokens = [str(item) for item in days_of_week if item is not None and str(item).strip()]
	else:
		import re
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
			matched.update(("Sat", "Sun"))
		elif tok in _WEEKDAY_GROUP_ALIASES:
			matched.update(("Mon", "Tue", "Wed", "Thu", "Fri"))
		elif tok in _WEEKDAY_ALIASES:
			matched.add(_WEEKDAY_ALIASES[tok])
		elif "-" not in tok and len(tok) >= 3 and tok[:3] in _WEEKDAY_ALIASES:
			matched.add(_WEEKDAY_ALIASES[tok[:3]])
		elif strict and "-" in tok:
			# "Mon-Fri" would otherwise read as Monday alone, by its first three letters
			frappe.throw(
				f"Day ranges like '{raw_tok}' are not supported. List each day, "
				"for example 'Mon,Tue,Wed,Thu,Fri', or use 'weekday' / 'weekend'."
			)
		elif strict:
			frappe.throw(
				f"Invalid day of week '{raw_tok}'. Use Mon..Sun (or ES/PT equivalents), 'weekday', or 'weekend'."
			)
		else:
			return ",".join(t.strip() for t in tokens)

	if not matched or len(matched) == len(_CANONICAL_WEEKDAYS):
		return None
	return ",".join(d for d in _CANONICAL_WEEKDAYS if d in matched)


def _normalize_optional_room_type(property: str, room_type: str | None) -> str | None:
	if room_type is None:
		return None
	cleaned = " ".join(_strip_accents(str(room_type)).strip().lower().split())
	if cleaned in _ALL_ROOM_TYPES_ALIASES:
		return None
	from kamra.booking_refs import resolve_room_type
	# settings (hurdle rates, packages) may still name a disabled type
	return resolve_room_type(property, room_type, allow_disabled=True)


@frappe.whitelist()
@require_perm("Rate Plan", "set_rates")
def set_room_rate(property: str, room_type: str, start_date: str,
                  end_date: str, rate: float, reason: str = "",
                  agent: str | None = None, days_of_week: list | str | None = None):
	"""Set the nightly rate for a room type over a date range - bounded by
	the owner's Rate Guardrails (PRD FR-30). This is the Revenue Agent's
	write tool: it can never price outside the rails.

	Upserts the active Absolute Season this tool wrote earlier for the exact
	same (property, room_type, start_date, end_date, canonical days_of_week) so
	repeated adjustments do not accumulate duplicate rules. A season made by
	hand on the same dates is left as it is.
	"""
	from frappe.utils import add_days, date_diff, getdate
	from kamra.booking_refs import resolve_room_type

	room_type = resolve_room_type(property, room_type)
	rate = float(rate)
	if rate <= 0:
		frappe.throw("Rate must be greater than zero.")

	d_start = getdate(start_date)
	d_end = getdate(end_date)
	if d_end < d_start:
		frappe.throw(f"Invalid date range: end_date ({end_date}) cannot be before start_date ({start_date}).")
	start_iso = str(d_start)
	end_iso = str(d_end)

	days_str = _normalize_days_of_week(days_of_week, strict=True)

	rails_applied = _assert_within_guardrails(
		_room_guardrails(property, room_type), room_type, rate, start_iso, end_iso,
		property, days_of_week=days_str)

	# the hurdle is checked for each covered night in the range
	from kamra.localization import money_text
	from kamra.pricing import days_cover
	for i in range(min(int(date_diff(end_iso, start_iso)) + 1, 92)):
		day = add_days(start_iso, i)
		if days_str and not days_cover(days_str, getdate(day).strftime("%a").lower()):
			continue
		_assert_above_hurdle(property, room_type, day, rate)

	season_name_suffix = f" {days_str}" if days_str else ""
	desired_season_name = f"{_RATE_SET_PREFIX}{room_type.split('-')[-1]} {start_iso}→{end_iso}{season_name_suffix}"

	# two first calls at once would both find nothing and both insert; the
	# property row is the lock they queue on
	frappe.db.get_value("Property", property, "name", for_update=True)

	existing_rows = frappe.get_all(
		"Season",
		filters={
			"property": property,
			"room_type": room_type,
			"season_name": ("like", _RATE_SET_PREFIX + "%"),
			"start_date": start_iso,
			"end_date": end_iso,
			"disabled": 0,
			"adjustment_type": "Absolute",
		},
		fields=["name", "days_of_week", "adjustment_value", "priority"],
		order_by="priority desc, modified desc",
	)
	matches = [
		r for r in existing_rows
		if _normalize_days_of_week(r.get("days_of_week"), strict=False) == days_str
	]

	previous_rate = None
	was_updated = False
	removed_duplicates: list[str] = []

	if matches:
		season = frappe.get_doc("Season", matches[0]["name"])
		previous_rate = float(season.adjustment_value) if season.adjustment_value is not None else None
		season.season_name = desired_season_name
		season.adjustment_type = "Absolute"
		season.adjustment_value = rate
		season.priority = max(int(season.priority or 0), 100)
		season.days_of_week = days_str
		season.save(ignore_permissions=True)
		was_updated = True
		for dup in matches[1:]:
			frappe.delete_doc("Season", dup["name"], ignore_permissions=True)
			removed_duplicates.append(dup["name"])
	else:
		season = frappe.get_doc({
			"doctype": "Season",
			"property": property,
			"season_name": desired_season_name,
			# scope it to the room type the caller priced - a blank room_type
			# would set this rate for every room type in the house
			"room_type": room_type,
			"start_date": start_iso,
			"end_date": end_iso,
			"adjustment_type": "Absolute",
			"adjustment_value": rate,
			"priority": 100,
			"days_of_week": days_str,
		})
		# require_perm already gated the caller; Kamra Agent (owner path via
		# act_as) has no Season DocPerm
		season.insert(ignore_permissions=True)

	from kamra.savings import log_action
	log_action("set_room_rate", "Season", season.name, property,
	           minutes_saved=6, rationale=reason or (
	               f"{'Updated' if was_updated else 'Set'} {room_type.split('-')[-1]} rate "
	               f"{money_text(property, round(rate))} "
	               f"for {start_iso}→{end_iso}{season_name_suffix}"))
	from kamra.webhooks import emit_rate_overridden
	emit_rate_overridden(property, {
		"scope": "room_type", "season": season.name, "room_type": room_type,
		"rate": rate, "previous_rate": previous_rate, "updated": was_updated,
		"start_date": start_iso, "end_date": end_iso,
		"days_of_week": days_str or None, "reason": (reason or "").strip() or None})
	return {
		"season": season.name,
		"rate": rate,
		"previous_rate": previous_rate,
		"updated": was_updated,
		"duplicates_removed": removed_duplicates,
		"days_of_week": days_str,
		"guardrail_checked": rails_applied[0] if rails_applied else None,
		"guardrails_checked": rails_applied,
	}


def _norm_package_text(text: str) -> str:
	"""Normalize package names for accent/case/prefix-insensitive matching."""
	import re
	import unicodedata

	raw = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii").lower()
	raw = re.sub(r"[^a-z0-9\s]", " ", raw)
	raw = re.sub(r"\s+", " ", raw).strip()
	for prefix in ("pacote de ", "pacote ", "paquete de ", "paquete ", "holiday package ", "package "):
		if raw.startswith(prefix):
			raw = raw[len(prefix):].strip()
	return raw


def _serialize_holiday_package(row: dict) -> dict:
	return {
		"name": row.get("name"),
		"package_name": row.get("package_name"),
		"property": row.get("property"),
		"room_type": row.get("room_type") or None,
		"start_date": str(row.get("start_date") or ""),
		"end_date": str(row.get("end_date") or ""),
		"package_nights": int(row.get("package_nights") or row.get("minimum_nights") or 1),
		"price_1_pax": float(row.get("price_1_pax") or 0),
		"price_2_pax": float(row.get("price_2_pax") or 0),
		"price_3_pax": float(row.get("price_3_pax") or 0),
		"price_4_pax": float(row.get("price_4_pax") or 0),
		"price_5_pax": float(row.get("price_5_pax") or 0),
		"extra_adult_price": float(row.get("extra_adult_price") or 0),
		"child_price": float(row.get("child_price") or 0),
		"extra_night_percent": float(row.get("extra_night_percent") or 0),
		"extra_night_price": float(row.get("extra_night_price") or 0),
		"ota_strategy": row.get("ota_strategy") or "None",
		"ota_daily_rate": float(row.get("ota_daily_rate") or 0),
		"advance_percent": float(row.get("advance_percent") or 0),
		"non_refundable": bool(row.get("non_refundable")),
		"inclusions": row.get("inclusions") or "",
		"priority": int(row.get("priority") or 0),
		"disabled": bool(row.get("disabled")),
	}


def _resolve_holiday_package_doc(property: str, package: str):
	"""Resolve a Holiday Package document by ID, exact/substring normalized name, or high fuzzy similarity."""
	import difflib

	pkg_ref = str(package or "").strip()
	if not pkg_ref:
		frappe.throw("Holiday Package name or ID is required.")

	owner_prop = frappe.db.get_value("Holiday Package", pkg_ref, "property")
	if owner_prop:
		if owner_prop != property:
			frappe.throw("Holiday Package does not belong to this property.", frappe.PermissionError)
		return frappe.get_doc("Holiday Package", pkg_ref)

	rows = frappe.get_all(
		"Holiday Package",
		filters={"property": property},
		fields=["name", "package_name", "disabled"],
		order_by="disabled asc, priority desc, start_date asc",
	)
	if not rows:
		frappe.throw(f"No Holiday Packages configured for property '{property}'.")

	q_norm = _norm_package_text(pkg_ref)
	exact = [r for r in rows if _norm_package_text(r.get("package_name") or "") == q_norm]
	if len(exact) == 1:
		return frappe.get_doc("Holiday Package", exact[0]["name"])
	if len(exact) > 1:
		active = [r for r in exact if not r.get("disabled")]
		if len(active) == 1:
			return frappe.get_doc("Holiday Package", active[0]["name"])
		frappe.throw(f"Multiple Holiday Packages match '{package}': {[r['name'] for r in exact]}. Specify the package ID.")

	sub = [
		r for r in rows
		if q_norm and (
			q_norm in _norm_package_text(r.get("package_name") or "")
			or _norm_package_text(r.get("package_name") or "") in q_norm
		)
	]
	if len(sub) == 1:
		return frappe.get_doc("Holiday Package", sub[0]["name"])

	scored = []
	for r in rows:
		cand = _norm_package_text(r.get("package_name") or "")
		if not cand:
			continue
		score = difflib.SequenceMatcher(None, q_norm, cand).ratio()
		if score >= 0.72:
			scored.append((score, r))
	scored.sort(key=lambda x: x[0], reverse=True)
	if not (len(scored) == 1 or (len(scored) > 1 and (scored[0][0] - scored[1][0]) >= 0.12)):
		available = ", ".join(f"{r['name']} ({r['package_name']})" for r in rows)
		frappe.throw(f"Holiday Package '{package}' not found for '{property}'. Available packages: {available}")
	return frappe.get_doc("Holiday Package", scored[0][1]["name"])


@frappe.whitelist()
@require_perm("Rate Plan", "view_rates")
def list_holiday_packages(property: str, include_disabled: int | bool = False):
	"""List Holiday Packages configured for a property (rates by occupancy, dates, nights, terms)."""
	filters = {"property": property}
	if not int(bool(include_disabled)):
		filters["disabled"] = 0
	rows = frappe.get_all(
		"Holiday Package",
		filters=filters,
		fields=[
			"name", "package_name", "property", "room_type", "start_date", "end_date",
			"package_nights", "minimum_nights", "price_1_pax", "price_2_pax",
			"price_3_pax", "price_4_pax", "price_5_pax", "extra_adult_price",
			"child_price", "extra_night_percent", "extra_night_price",
			"ota_strategy", "ota_daily_rate", "advance_percent",
			"non_refundable", "inclusions", "priority", "disabled",
		],
		order_by="start_date asc, priority desc",
	)
	return {
		"property": property,
		"count": len(rows),
		"packages": [_serialize_holiday_package(r) for r in rows],
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Rate Plan", "set_rates")
def create_holiday_package(
	property: str,
	package_name: str,
	start_date: str,
	end_date: str,
	price_2_pax: float,
	package_nights: int | None = None,
	room_type: str | None = None,
	price_1_pax: float | None = None,
	price_3_pax: float | None = None,
	price_4_pax: float | None = None,
	price_5_pax: float | None = None,
	extra_adult_price: float | None = None,
	child_price: float | None = None,
	extra_night_percent: float | None = None,
	extra_night_price: float | None = None,
	ota_strategy: str | None = None,
	ota_daily_rate: float | None = None,
	advance_percent: float | None = None,
	non_refundable: int | bool | None = None,
	inclusions: str | None = None,
	priority: int | None = None,
	disabled: int | bool | None = None,
	allow_duplicate_name: int | bool | None = False,
	reason: str = "",
):
	"""Create a new Holiday Package for a property (e.g. Semana Santa, Carnaval, Reveillon)."""
	from frappe.utils import getdate

	def _parse_bool(val, default: int) -> int:
		if val is None or val == "":
			return default
		if isinstance(val, str):
			return 1 if val.strip().lower() in ("1", "true", "yes", "sim", "si") else 0
		return 1 if bool(val) else 0

	pkg_name = str(package_name or "").strip()
	sd_raw = str(start_date or "").strip()
	ed_raw = str(end_date or "").strip()
	if not pkg_name:
		frappe.throw("Holiday Package name is required.")
	if not sd_raw or not ed_raw:
		frappe.throw("Both start_date and end_date (YYYY-MM-DD) are required.")

	sd = getdate(sd_raw)
	ed = getdate(ed_raw)
	if sd > ed:
		frappe.throw("Start Date cannot be after End Date.")

	if price_2_pax is None or price_2_pax == "" or float(price_2_pax) <= 0:
		frappe.throw("Package Rate 2 Pax (Base) must be greater than zero.")

	nights = int(package_nights) if (package_nights is not None and package_nights != "") else max(1, (ed - sd).days + 1)
	if nights < 1:
		frappe.throw("Package Nights must be at least 1.")

	resolved_rt = _normalize_optional_room_type(property, room_type)

	existing_rows = frappe.get_all(
		"Holiday Package",
		filters={"property": property, "disabled": 0},
		fields=[
			"name", "package_name", "property", "room_type", "start_date", "end_date",
			"package_nights", "minimum_nights", "price_1_pax", "price_2_pax",
			"price_3_pax", "price_4_pax", "price_5_pax", "extra_adult_price",
			"child_price", "extra_night_percent", "extra_night_price",
			"ota_strategy", "ota_daily_rate", "advance_percent",
			"non_refundable", "inclusions", "priority", "disabled",
		],
		order_by="start_date asc, priority desc",
	)
	target_norm = _norm_package_text(pkg_name)
	same_name_rows = [
		row for row in existing_rows
		if _norm_package_text(row.get("package_name") or "") == target_norm
	]
	for row in same_name_rows:
		if (
			(row.get("room_type") or None) == (resolved_rt or None)
			and str(row.get("start_date") or "") == str(sd)
			and str(row.get("end_date") or "") == str(ed)
		):
			frappe.throw(
				f"Holiday Package '{pkg_name}' ({row['name']}) already exists for {sd}..{ed}. "
				"Use update_holiday_package to modify it."
			)

	if same_name_rows and not _parse_bool(allow_duplicate_name, 0):
		return {
			"created": False,
			"conflict": True,
			"conflict_type": "duplicate_package_name",
			"package_name": pkg_name,
			"property": property,
			"existing_packages": [_serialize_holiday_package(r) for r in same_name_rows],
			"message": (
				f"Active Holiday Package(s) named '{pkg_name}' already exist for '{property}' "
				f"({', '.join(r['name'] for r in same_name_rows)}). "
				"Ask the user whether to edit an existing package (update_holiday_package with its ID) "
				"or create a new one anyway (create_holiday_package with allow_duplicate_name=true)."
			),
		}

	strategy = str(ota_strategy).strip() if (ota_strategy is not None and str(ota_strategy).strip()) else "Markup"
	if strategy not in ("Markup", "Stop Sell", "None"):
		frappe.throw(f"Invalid ota_strategy '{strategy}'. Must be one of: Markup, Stop Sell, None.")

	ext_pct = float(extra_night_percent) if (extra_night_percent is not None and extra_night_percent != "") else 100.0
	adv_pct = float(advance_percent) if (advance_percent is not None and advance_percent != "") else 50.0
	if ext_pct < 0:
		frappe.throw("extra_night_percent cannot be negative.")
	if adv_pct < 0 or adv_pct > 100:
		frappe.throw("advance_percent must be between 0 and 100.")

	doc_fields: dict = {
		"doctype": "Holiday Package",
		"property": property,
		"package_name": pkg_name,
		"start_date": str(sd),
		"end_date": str(ed),
		"package_nights": nights,
		"minimum_nights": nights,
		"price_2_pax": float(price_2_pax),
		"ota_strategy": strategy,
		"extra_night_percent": ext_pct,
		"advance_percent": adv_pct,
		"non_refundable": _parse_bool(non_refundable, 1),
		"priority": int(priority) if (priority is not None and priority != "") else 20,
		"disabled": _parse_bool(disabled, 0),
	}
	if resolved_rt:
		doc_fields["room_type"] = resolved_rt
	for opt_num_field, opt_val in (
		("price_1_pax", price_1_pax),
		("price_3_pax", price_3_pax),
		("price_4_pax", price_4_pax),
		("price_5_pax", price_5_pax),
		("extra_adult_price", extra_adult_price),
		("child_price", child_price),
		("extra_night_price", extra_night_price),
		("ota_daily_rate", ota_daily_rate),
	):
		if opt_val is not None and opt_val != "":
			num_val = float(opt_val)
			if num_val < 0:
				frappe.throw(f"{opt_num_field} cannot be negative.")
			doc_fields[opt_num_field] = num_val
	if inclusions is not None and str(inclusions).strip():
		doc_fields["inclusions"] = str(inclusions).strip()

	doc = frappe.get_doc(doc_fields)
	doc.insert(ignore_permissions=True)

	from kamra.savings import log_action
	log_action(
		"create_holiday_package",
		"Holiday Package",
		doc.name,
		property,
		minutes_saved=10,
		rationale=(reason or "").strip() or f"Created package {doc.package_name} ({doc.start_date}..{doc.end_date})",
	)
	return {
		"created": True,
		"package": doc.name,
		"package_name": doc.package_name,
		"property": property,
		"details": _serialize_holiday_package(doc.as_dict()),
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Rate Plan", "set_rates")
def update_holiday_package(
	property: str,
	package: str,
	price_1_pax: float | None = None,
	price_2_pax: float | None = None,
	price_3_pax: float | None = None,
	price_4_pax: float | None = None,
	price_5_pax: float | None = None,
	extra_adult_price: float | None = None,
	child_price: float | None = None,
	package_nights: int | None = None,
	extra_night_percent: float | None = None,
	extra_night_price: float | None = None,
	ota_daily_rate: float | None = None,
	advance_percent: float | None = None,
	start_date: str | None = None,
	end_date: str | None = None,
	inclusions: str | None = None,
	disabled: int | bool | None = None,
	reason: str = "",
):
	"""Update rates, duration, dates, or terms of an existing Holiday Package (e.g. PKG-00013 / Revellion)."""
	from frappe.utils import getdate

	doc = _resolve_holiday_package_doc(property, package)
	before = _serialize_holiday_package(doc.as_dict())

	numeric_float_fields = {
		"price_1_pax": price_1_pax,
		"price_2_pax": price_2_pax,
		"price_3_pax": price_3_pax,
		"price_4_pax": price_4_pax,
		"price_5_pax": price_5_pax,
		"extra_adult_price": extra_adult_price,
		"child_price": child_price,
		"extra_night_percent": extra_night_percent,
		"extra_night_price": extra_night_price,
		"ota_daily_rate": ota_daily_rate,
		"advance_percent": advance_percent,
	}

	changed: dict[str, dict] = {}
	for field, val in numeric_float_fields.items():
		if val is not None and val != "":
			new_val = float(val)
			if new_val < 0:
				frappe.throw(f"{field} cannot be negative.")
			if field == "advance_percent" and new_val > 100:
				frappe.throw("advance_percent must be between 0 and 100.")
			old_val = float(doc.get(field) or 0)
			doc.set(field, new_val)
			changed[field] = {"before": old_val, "after": new_val}

	if package_nights is not None and package_nights != "":
		new_nights = int(package_nights)
		if new_nights < 1:
			frappe.throw("package_nights must be at least 1.")
		old_nights = int(doc.get("package_nights") or doc.get("minimum_nights") or 1)
		doc.package_nights = new_nights
		doc.minimum_nights = new_nights
		changed["package_nights"] = {"before": old_nights, "after": new_nights}

	if start_date is not None and str(start_date).strip():
		old_sd = str(doc.start_date or "")
		doc.start_date = str(getdate(str(start_date).strip()))
		changed["start_date"] = {"before": old_sd, "after": doc.start_date}

	if end_date is not None and str(end_date).strip():
		old_ed = str(doc.end_date or "")
		doc.end_date = str(getdate(str(end_date).strip()))
		changed["end_date"] = {"before": old_ed, "after": doc.end_date}

	if doc.start_date and doc.end_date and getdate(doc.end_date) < getdate(doc.start_date):
		frappe.throw(f"Invalid date range: end_date ({doc.end_date}) cannot be before start_date ({doc.start_date}).")

	if inclusions is not None:
		old_inc = str(doc.get("inclusions") or "")
		doc.inclusions = str(inclusions)
		changed["inclusions"] = {"before": old_inc, "after": doc.inclusions}

	if disabled is not None and disabled != "":
		new_dis = 1 if (str(disabled).lower() in ("1", "true", "yes") if isinstance(disabled, str) else bool(disabled)) else 0
		old_dis = int(bool(doc.get("disabled")))
		doc.disabled = new_dis
		changed["disabled"] = {"before": bool(old_dis), "after": bool(new_dis)}

	if not changed:
		frappe.throw("No Holiday Package fields were provided to update.")

	doc.save(ignore_permissions=True)
	after = _serialize_holiday_package(doc.as_dict())

	from kamra.savings import log_action
	summary = ", ".join(f"{k}: {v['before']}->{v['after']}" for k, v in changed.items())
	log_action(
		"update_holiday_package",
		"Holiday Package",
		doc.name,
		property,
		minutes_saved=5,
		rationale=(reason or "").strip() or f"Updated package {doc.package_name} ({summary})",
	)
	return {
		"updated": True,
		"package": doc.name,
		"package_name": doc.package_name,
		"property": property,
		"changed_fields": changed,
		"before": before,
		"after": after,
	}


@frappe.whitelist()
@require_perm("Rate Plan", "configure")
def owner_briefing(property: str, date: str | None = None):
	"""Deterministic numbers for the owner's morning briefing (PRD FR-70).
	An LLM turns this into prose; it never invents the figures."""
	from frappe.utils import getdate

	date = date or nowdate()
	yesterday = add_days(date, -1)

	rooms_total = frappe.db.count("Room", {"property": property})
	occupied = frappe.db.count(
		"Reservation", {"property": property, "status": "Checked In"}
	)
	arrivals = frappe.db.count(
		"Reservation",
		{"property": property, "status": "Confirmed", "check_in_date": date},
	)
	departures = frappe.db.count(
		"Reservation",
		{"property": property, "status": "Checked In", "check_out_date": date},
	)

	# yesterday's room revenue + rooms sold from posted folio charges
	from kamra.folio import STANDS_ON_ITS_DATE
	rev, rooms_sold = frappe.db.sql(
		"""
		SELECT COALESCE(SUM(fc.amount), 0),
		       COUNT(DISTINCT CASE WHEN fc.charge_type = 'Room' AND """ + STANDS_ON_ITS_DATE + """
		                           THEN f.name END)
		FROM `tabFolio Charge` fc
		JOIN `tabFolio` f ON fc.parent = f.name
		WHERE f.property = %(property)s
		  AND fc.posting_date = %(date)s
		  AND fc.charge_type IN ('Room', 'Meal Plan', 'Rate Adjustment')
		""",
		{"property": property, "date": yesterday},
	)[0]
	room_revenue = float(rev or 0)
	rooms_sold = int(rooms_sold or 0)

	occupancy_pct = round(occupied / rooms_total * 100, 1) if rooms_total else 0
	adr = round(room_revenue / rooms_sold, 0) if rooms_sold else 0
	revpar = round(room_revenue / rooms_total, 0) if rooms_total else 0

	open_tickets = frappe.get_all(
		"Service Ticket",
		filters={"property": property,
		         "status": ("in", ["Open", "In Progress"])},
		fields=["name", "subject", "priority", "due_by"],
	)

	minutes = frappe.db.sql(
		"""
		SELECT COALESCE(SUM(minutes_saved), 0) FROM `tabAgent Action Log`
		WHERE property = %(property)s AND DATE(creation) = %(date)s
		""",
		{"property": property, "date": yesterday},
	)[0][0]

	audit = frappe.db.get_value(
		"Night Audit Run", {"property": property, "business_date": yesterday,
		                    "status": ("!=", "Draft")},
		["name", "room_charges_posted", "no_shows_flagged"], as_dict=True,
	)

	next_7 = availability_calendar(property, date, 7)
	pickup = [
		{"date": c["date"],
		 "rooms_available": sum(
			 rt["cells"][i]["available"] for rt in next_7["room_types"]
		 )}
		for i, c in enumerate(next_7["room_types"][0]["cells"])
	] if next_7["room_types"] else []

	return {
		"date": str(getdate(date)),
		"occupancy_pct": occupancy_pct,
		"rooms_occupied": occupied,
		"rooms_total": rooms_total,
		"arrivals_today": arrivals,
		"departures_today": departures,
		"yesterday": {
			"room_revenue": room_revenue, "adr": adr, "revpar": revpar,
			"night_audit": audit,
			"agent_minutes_saved": float(minutes or 0),
		},
		"open_tickets": open_tickets,
		"next_7_days_availability": pickup,
	}


def _apply_country_defaults(p: dict):
	"""The country picks the pack; the pack knows the currency and clock.
	Explicit values from the caller always win."""
	country = (p.get("country") or "").strip()
	if not country:
		return
	p["country"] = country
	from kamra.localization import pack_for_country
	pack = pack_for_country(country)
	cur = p.get("currency") or getattr(pack, "DEFAULT_CURRENCY", None)
	if cur and frappe.db.exists("Currency", cur):
		p["currency"] = cur
		frappe.db.set_value("Currency", cur, "enabled", 1)
	elif p.get("currency"):
		frappe.throw(f"Unknown currency {p['currency']}.")
	if not p.get("timezone") and getattr(pack, "DEFAULT_TIMEZONE", None):
		p["timezone"] = pack.DEFAULT_TIMEZONE
	# a flat-VAT pack's rate seeds the property rate, which otherwise
	# defaults to India's 18 (packs that read gst_rate_low then see their own)
	if p.get("gst_rate_low") in (None, "") and getattr(pack, "DEFAULT_VAT", None):
		p["gst_rate_low"] = float(pack.DEFAULT_VAT)
	# the levy's name follows the country; its % is the operator's to set,
	# unless the pack names a customary one (Singapore's 10% service charge)
	if not p.get("room_levy_label") and getattr(pack, "ROOM_LEVY_LABEL", None):
		p["room_levy_label"] = pack.ROOM_LEVY_LABEL
	if p.get("room_levy_percent") in (None, "") and getattr(pack, "ROOM_LEVY_PERCENT", None):
		p["room_levy_percent"] = float(pack.ROOM_LEVY_PERCENT)


def default_floor(room_number: str) -> str:
	"""Best-guess floor for a room the wizard creates without one.

	Hotel numbering puts the floor before the last two digits (101 -> 1,
	1205 -> 12). Floor 0 and anything that isn't hotel numbering (1, G01,
	"Room 3", "Villa A") is a small place's ground floor.
	"""
	n = str(room_number or "").strip()
	if n.isdigit() and len(n) >= 3 and int(n[:-2]):
		return str(int(n[:-2]))
	return "Ground"


@frappe.whitelist()
def setup_property(payload):
	"""One-call property onboarding - the wizard's submit button and the
	migration agent's tool. payload = {property:{property_name, city,
	gstin?, phone?, ...}, room_types:[{code,name,base_price,adults?,
	extra_adult_price?,tax_percent?}], rooms:[{room_type_code,
	numbers:["101","102"]}], meal_plans:[{code,label?,price_per_adult}],
	mode?: "Simple"|"Advanced" (Advanced when left out)}"""
	if isinstance(payload, str):
		payload = json.loads(payload)
	frappe.only_for(("System Manager", "Hotel Admin"))

	p = payload["property"]
	from kamra.property_presets import apply_kind_defaults, skip_meal_plans
	apply_kind_defaults(p)
	_apply_country_defaults(p)
	# Inventory topology: rooms (hotel / multi-unit) or whole_property (entire place).
	topology = (payload.get("inventory_topology") or "rooms").strip()
	if topology not in ("rooms", "whole_property"):
		frappe.throw(f"Unknown inventory_topology '{topology}'")

	from kamra.settings import HOTEL_MODES, clear_cache, write_kv
	hotel_mode = payload.get("mode")
	if hotel_mode and hotel_mode not in HOTEL_MODES:
		frappe.throw(_("Unknown mode: {0}").format(hotel_mode))

	if frappe.db.exists("Property", p["property_name"]):
		frappe.throw(f"Property '{p['property_name']}' already exists.")

	prop = frappe.get_doc({"doctype": "Property", **p})
	prop.insert()
	# property scope is enforced: a creator pinned to their first property
	# must not lose sight of the one they just added
	from kamra.authz import restricted_properties
	if restricted_properties() is not None:
		frappe.get_doc({
			"doctype": "User Permission", "user": frappe.session.user,
			"allow": "Property", "for_value": prop.name,
			"apply_to_all_doctypes": 1,
		}).insert(ignore_permissions=True)
	try:
		from kamra.property_presets import KIND_STR, normalize_kind
		from kamra.turnover import ensure_default_profile
		ensure_default_profile(
			prop.name,
			str_defaults=normalize_kind(prop.property_kind) == KIND_STR,
		)
	except Exception:
		frappe.log_error(title="Turnover Profile ensure after setup_property")

	# What the owner switched on (guided setup). Empty keeps the default:
	# every module, exactly as before.
	picked_modules = payload.get("modules")
	if hotel_mode:
		write_kv(prop.name, "hotel_mode", hotel_mode)
		clear_cache(prop.name)
	if hotel_mode == "Simple" and not picked_modules:
		# no restaurant, banquets or request desk until they are switched on
		from kamra.property_presets import STR_MODULES
		picked_modules = STR_MODULES
	if picked_modules:
		unknown = [m for m in picked_modules if m not in ALL_MODULES]
		if unknown:
			frappe.throw(_("Unknown module(s): {0}").format(", ".join(unknown)))
		prop.db_set("enabled_modules", ",".join(
			sorted(set(picked_modules) | {"front-desk", "admin"})))
	wants = [w for w in (payload.get("wants") or []) if w in ("channel-manager", "whatsapp")]
	if wants:
		prop.db_set("setup_wants", ",".join(wants))
	pos_made = {}
	if payload.get("pos"):
		from kamra.onboarding import create_pos_setup
		pos_made = create_pos_setup(prop.name, payload["pos"])

	rt_by_code = {}
	weekends_created = 0
	for rt in payload.get("room_types", []):
		# Entire-place listings use Villa so the SIU backfill creates a
		# whole_property sellable unit (ADR-001 / ADR-002).
		category = rt.get("room_category", "Private")
		if topology == "whole_property":
			category = "Villa"
		doc = frappe.get_doc({
			"doctype": "Room Type",
			"property": prop.name,
			"room_type_code": rt["code"],
			"room_type_name": rt["name"],
			"base_price": rt["base_price"],
			"base_occupancy": rt.get("base_occupancy", 2),
			"extra_adult_price": rt.get("extra_adult_price", 0),
			"adults_capacity": rt.get("adults", 2),
			"children_capacity": rt.get("children", 1),
			"room_category": category,
			"air_conditioning": rt.get("air_conditioning", ""),
			"free_child_age": rt.get("free_child_age", 0),
			# unset = the country pack's standard rate, not an Indian slab
			"tax_percent": rt.get("tax_percent"),
		})
		doc.insert()
		rt_by_code[rt["code"]] = doc.name

		# Auto-create a Season for weekend (Fri+Sat) pricing if provided
		weekend_price = rt.get("weekend_price")
		if weekend_price and float(weekend_price) > 0:
			import datetime
			year_end = str(datetime.date.today().replace(year=datetime.date.today().year + 2))
			frappe.get_doc({
				"doctype": "Season",
				"property": prop.name,
				"season_name": f"{rt['name']} Weekend",
				"room_type": doc.name,
				"start_date": str(datetime.date.today()),
				"end_date": year_end,
				"adjustment_type": "Absolute",
				"adjustment_value": float(weekend_price),
				"days_of_week": "fri, sat",
				"priority": 100,
			}).insert()
			weekends_created += 1

	rooms_created = 0
	for spec in payload.get("rooms", []):
		rt_name = rt_by_code.get(spec["room_type_code"])
		if not rt_name:
			frappe.throw(f"Unknown room type code {spec['room_type_code']}")
		for num in spec["numbers"]:
			num = str(num).strip()
			frappe.get_doc({
				"doctype": "Room", "property": prop.name,
				"room_number": num, "room_type": rt_name,
				# the Today room board groups by floor - never leave it blank
				"floor": str(spec.get("floor") or "").strip() or default_floor(num),
			}).insert()
			rooms_created += 1

	# Entire-place with no physical rooms: still create a whole_property SIU
	# via Room Type Villa sync / backfill.
	meal_plans_created = 0
	if not skip_meal_plans(prop.property_kind):
		for mp in payload.get("meal_plans", []):
			frappe.get_doc({
				"doctype": "Meal Plan", "property": prop.name,
				"code": mp["code"], "label": mp.get("label"),
				"price_per_adult": mp.get("price_per_adult", 0),
				"price_per_child": mp.get("price_per_child", 0),
				"is_default": mp.get("is_default", 0),
			}).insert()
			meal_plans_created += 1

	from kamra.savings import log_action
	log_action("setup_property", "Property", prop.name, prop.name,
	           minutes_saved=45,
	           rationale=f"Onboarded {prop.name} ({prop.property_kind}): "
	                     f"{len(rt_by_code)} room types, {rooms_created} rooms",
	           channel="API")
	# Ensure Sellable Units exist for the new inventory (ADR-001).
	siu_stats = {}
	try:
		from kamra.siu.units import backfill_property
		siu_stats = backfill_property(prop.name)
	except Exception:
		frappe.log_error(title="Sellable Unit backfill after setup_property")
	return {"property": prop.name, "room_types": len(rt_by_code),
	        "rooms": rooms_created,
	        "meal_plans": meal_plans_created,
	        "property_kind": prop.property_kind,
	        "inventory_topology": topology,
	        "pos": pos_made,
	        "sellable_units": siu_stats}



@frappe.whitelist()
def import_bookings(property: str, bookings):
	"""Bulk booking import - the switch-over tool. Each row: {guest_name,
	phone?, room_type_code, check_in, check_out, adults?, children?,
	amount_after_tax?, channel?, status?}. Rows with a fixed amount keep
	it (auto_price off); others are priced by the engine."""
	if isinstance(bookings, str):
		bookings = json.loads(bookings)
	frappe.only_for(("System Manager", "Hotel Admin"))
	from kamra.authz import assert_property_access
	assert_property_access(property)

	created, errors = [], []
	for i, row in enumerate(bookings):
		try:
			rt = frappe.db.get_value(
				"Room Type",
				{"property": property, "room_type_code": row["room_type_code"]},
			)
			if not rt:
				raise frappe.ValidationError(
					f"unknown room type code {row['room_type_code']}")
			guest = _find_or_create_guest(row["guest_name"], row.get("phone"),
			                              property, where="an import")
			doc = frappe.get_doc({
				"doctype": "Reservation",
				"property": property,
				"guest": guest,
				"room_type": rt,
				"check_in_date": row["check_in"],
				"check_out_date": row["check_out"],
				"adults": row.get("adults", 2),
				"children": row.get("children", 0),
				"source": "PMS",
				"channel": row.get("channel"),
				"auto_price": 0 if row.get("amount_after_tax") else 1,
			})
			if row.get("amount_after_tax"):
				doc.amount_after_tax = row["amount_after_tax"]
			doc.insert()
			if row.get("status") in ("Checked In", "Cancelled"):
				doc.status = row["status"]
				doc.save()
			created.append(doc.name)
		except Exception as e:
			errors.append({"row": i + 1,
			               "guest": row.get("guest_name"),
			               "error": str(e)[:160]})

	from kamra.savings import log_action
	log_action("import_bookings", "Property", property, property,
	           minutes_saved=2 * len(created),
	           rationale=f"Imported {len(created)} bookings "
	                     f"({len(errors)} skipped)",
	           channel="API")
	return {"created": len(created), "reservations": created[:50],
	        "errors": errors}


def _pack_tax_id_label(prop) -> str:
	from kamra.localization import pack_for
	return pack_for(prop.name).locale(prop).get("tax_id_label") or "Tax ID"


def _pack_tax_label(property: str) -> str:
	from kamra.localization import pack_for
	prop = frappe.get_cached_doc("Property", property)
	return pack_for(property).locale(prop).get("tax_label") or "Tax"


def _stay_money(res):
	"""The GRC's money line: what the stay owes and what's been taken -
	advances and held deposits called out separately."""
	from kamra.deposit import held_on
	folio = frappe.db.get_value(
		"Folio", {"reservation": res.name, "folio_type": "Guest"},
		["name", "grand_total", "payments_total", "balance"], as_dict=True)
	if not folio:
		return None
	rows = frappe.get_all(
		"Folio Payment", filters={"parent": folio.name},
		fields=["payment_kind", "amount"])
	def ksum(kind):
		return sum(float(r.amount or 0) for r in rows
		           if (r.payment_kind or "Payment") == kind)
	return {
		"folio": folio.name,
		"grand_total": float(folio.grand_total or 0),
		"paid_total": float(folio.payments_total or 0),
		"balance": float(folio.balance or 0),
		"advance": ksum("Advance"),
		"deposit_held": ksum("Security Deposit") + ksum("Refund") + sum(
			x.amount for x in held_on(res.name) if x.folio != folio.name),
		"refunded": -ksum("Refund"),
	}


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def registration_card(reservation: str):
	"""Everything the printed GRC (guest registration card) needs."""
	from kamra.foreign_guests import report as foreign_report
	res = frappe.get_doc("Reservation", reservation)
	guest = frappe.get_doc("Guest", res.guest)
	prop = frappe.get_doc("Property", res.property)
	return {
		"property": {
			"property_name": prop.property_name,
			"logo_url": prop.get("logo_url"),
			"address": ", ".join(filter(None, [  # nosemgrep: frappe-no-functional-code -- filter(None, ...) drops empty address parts; equivalent to a comprehension
				prop.address_line, prop.city, prop.state, prop.pincode])),
			"gstin": prop.gstin, "phone": prop.phone, "email": prop.email,
			"tax_id_label": _pack_tax_id_label(prop),
			# the card falls back to these and keeps five characters, so a
			# 09:00 standard time has to be "09:00", not "9:00:"
			"checkin_time": hhmm(prop.checkin_time) or "",
			"checkout_time": hhmm(prop.checkout_time) or "",
		},
		"money": _stay_money(res),
		"readiness": {
			"id_on_file": bool(guest.get("id_file") or guest.get("id_number")),
			"address_on_file": bool(guest.get("address_proof_file")),
			# the main guest is on the register too: companions alone made a
			# full room read "1 of 2"
			"occupants": 1 + len(res.get("occupants") or []),
			"pax": int(res.adults or 0) + int(res.children or 0),
			"precheckin_status": res.get("precheckin_status") or "Not sent",
			"signed": bool(res.get("precheckin_signature")),
		},
		"signature": res.get("precheckin_signature") or None,
		"tax_label": _pack_tax_label(res.property),
		"reservation": {
			"room_id": res.room,
			"room_number": frappe.db.get_value("Room", res.room, "room_number")
			               if res.room else None,
			"room_type_name": frappe.db.get_value(
				"Room Type", res.room_type, "room_type_name")
			                  if res.room_type else None,
			"actual_check_in": str(res.actual_check_in) if res.get("actual_check_in") else None,
			"actual_check_out": str(res.actual_check_out) if res.get("actual_check_out") else None,
			"checked_in_at": str(res.checked_in_at) if res.get("checked_in_at") else None,
			"name": res.name, "status": res.status,
			"room": (res.room or "").split("-")[-1],
			"room_type": res.room_type.split("-")[-1],
			"check_in_date": str(res.check_in_date),
			"check_out_date": str(res.check_out_date),
			# the times agreed for this booking; the card falls back to the
			# property's standard times when none were set
			"planned_check_in_time": hhmm(res.planned_check_in_time)
			                         if res.get("planned_check_in_time") else None,
			"planned_check_out_time": hhmm(res.planned_check_out_time)
			                          if res.get("planned_check_out_time") else None,
			"nights": res.nights, "adults": res.adults,
			"children": res.children, "is_day_use": res.get("is_day_use"),
			"rate_total": float(res.amount_after_tax or 0),
			"advance_paid": float(res.advance_paid or 0),
			"company": res.get("company"),
			"booked_by_name": res.get("booked_by_name"),
			"source": res.source, "eta": res.get("eta"),
			"special_requests": res.special_requests,
			"precheckin_status": res.get("precheckin_status"),
		},
		"guest": _registration_guest(res, guest),
		# India: Form III. None for a stay with no foreign guest
		"foreign_report": foreign_report(res),
		"occupants": [
			{"row": o.name, "full_name": o.full_name, "age": o.age or None,
			 "guest_stated_age": o.get("guest_stated_age") or None,
			 "gender": o.gender, "nationality": o.nationality,
			 "id_type": o.id_type, "id_number": o.id_number,
			 "phone": o.phone, "id_file": o.get("id_file"),
			 "date_of_birth": str(o.date_of_birth) if o.get("date_of_birth") else None,
			 "address": _joined_address(o), "signature": o.get("signature") or None,
			 "arrived_at": _dt(o.get("arrived_at")), "left_at": _dt(o.get("left_at"))}
			for o in (res.get("occupants") or [])
		],
	}


def _joined_address(doc) -> str:
	"""A guest's or an occupant's address on one line."""
	return ", ".join(str(doc.get(k)) for k in ("address_line", "city", "postcode", "country")
	                 if doc.get(k))


def _stay_precheckin_details(res) -> dict:
	"""Answers typed on a link that does not own the Guest profile."""
	if not res.get("precheckin_details"):
		return {}
	try:
		return frappe.parse_json(res.precheckin_details) or {}
	except ValueError:
		return {}


def _registration_guest(res, guest) -> dict:
	"""The GRC guest block. A matched returning profile is left untouched, so
	the stay-only pre-check-in answers are shown here for the desk to check."""
	out = {
		"full_name": guest.full_name, "phone": guest.phone,
		"email": guest.email, "nationality": guest.nationality,
		"id_type": guest.id_type, "id_number": guest.id_number,
		"visa_type": guest.get("visa_type"), "visa_number": guest.get("visa_number"),
		"id_file": guest.get("id_file"),
		"address_proof_file": guest.get("address_proof_file"),
		"guest_id": guest.name,
		"gender": guest.get("gender"),
		"date_of_birth": str(guest.date_of_birth) if guest.get("date_of_birth") else None,
		"address": _joined_address(guest),
	}
	mine = _stay_precheckin_details(res)
	if not mine:
		return out
	for key in ("nationality", "id_type", "id_number", "gender", "visa_type", "visa_number"):
		if mine.get(key):
			out[key] = mine[key]
	if mine.get("date_of_birth"):
		out["date_of_birth"] = str(mine["date_of_birth"])
	addr = _joined_address(mine)
	if addr:
		out["address"] = addr
	return out


@frappe.whitelist()
@require_perm("Cashier Session", "view_cash_summary")
def cash_summary(property: str, date: str | None = None,
                 to_date: str | None = None):
	"""Collections: what the system says came in, per payment mode, taken
	at a till or not (cashier.cash_summary_v2)."""
	from kamra.cashier import cash_summary_v2
	return cash_summary_v2(property, date, to_date)


_DEPOSIT_STATUSES = ("Confirmed", "Pending Payment", "Held")


def _confirm_status(res):
	"""Held / Pending Payment → Confirmed: money has secured the booking."""
	if res.status not in ("Pending Payment", "Held"):
		return
	frappe.flags.kamra_status_transition = True
	try:
		res.status = "Confirmed"
		res.hold_expires_on = None
		res.save(ignore_permissions=True)
	finally:
		frappe.flags.kamra_status_transition = False
	res.reload()


def booking_advance_percent(res) -> float:
	"""The advance % this booking owes: the season % its dates asked for
	when it was priced (kept in its quote snapshot, so a later change to
	the season never re-bills it), else the property's deposit %."""
	snap = res.get("quote_snapshot")
	if snap is None and res.get("name"):
		snap = frappe.db.get_value("Reservation", res.name, "quote_snapshot")
	if snap:
		try:
			rules = (json.loads(snap) if isinstance(snap, str) else snap
			         ).get("stay_rules") or {}
			if float(rules.get("advance_percent") or 0) > 0:
				return float(rules["advance_percent"])
		except (ValueError, TypeError, AttributeError):
			pass  # unreadable snapshot: the property's usual %
	return float(frappe.get_cached_value("Property", res.property,
	                                     "deposit_pct") or 0)


def _deposit_state(res) -> dict:
	"""What the booking should have secured it with (its advance %, the
	figure the quote promised), what has come in before arrival, and any
	link already out with the guest."""
	from kamra.payments import payment_requests_sent
	from kamra.pricing import advance_amount
	total = float(res.amount_after_tax or 0)
	pct = booking_advance_percent(res)
	expected = advance_amount(res.property, total, pct)
	paid = float(res.advance_paid or 0)
	link = frappe.db.get_value(
		"Folio", {"reservation": res.name, "folio_type": "Guest"},
		["payment_link_url", "payment_link_amount"], as_dict=True) or {}
	return {
		"pct": pct, "expected": expected, "paid": paid,
		"due": max(0.0, advance_amount(res.property, expected - paid)),
		"link_url": link.get("payment_link_url"),
		"link_amount": float(link.get("payment_link_amount") or 0) or None,
		"can_take": res.status in _DEPOSIT_STATUSES,
		# the automatic payment requests the guest was sent (kamra.payments)
		"requested": payment_requests_sent(res.name) if res.get("name") else [],
	}


def _security_deposit_state(res) -> dict | None:
	try:
		from kamra.deposit import deposit_state
		return deposit_state(res)
	except Exception:
		frappe.log_error(title="security deposit state failed")
		return None


def _paid_with_key(key: str, *, reservation: str | None = None,
                   folio: str | None = None) -> str | None:
	"""The folio a payment with this idempotency key already landed on -
	scoped to one booking's folios, or to one folio."""
	return (frappe.db.sql(
		"""SELECT f.name FROM `tabFolio Payment` fp
		   JOIN `tabFolio` f ON f.name = fp.parent
		   WHERE fp.idempotency_key = %(key)s AND fp.parenttype = 'Folio'
		     AND (f.name = %(folio)s OR f.reservation = %(res)s) LIMIT 1""",
		{"key": key, "folio": folio or "", "res": reservation or ""})
		or [[None]])[0][0]


def _deposit_reservation(reservation: str):
	res = frappe.get_doc("Reservation", reservation)
	from kamra.crs import assert_property_access
	assert_property_access(res.property)
	if res.status not in _DEPOSIT_STATUSES:
		frappe.throw(_("A deposit is taken before arrival - this booking is "
		               "{0}. Take in-house payments on the folio.").format(
			res.status))
	return res


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def record_advance(reservation: str, amount: float, mode: str = "Cash",
                   reference: str | None = None, pin: str | None = None,
                   idempotency_key: str | None = None,
                   card_network: str | None = None,
                   card_last4: str | None = None):
	"""Take a deposit / advance on a booking before arrival (#114). Opens
	the guest folio early so the money sits on the stay from day one and
	the balance at check-in is right; recorded through add_folio_payment,
	so the till, cashier PIN and ledger see it like any other payment.
	A Held / Pending Payment booking is confirmed by it.

	Pass idempotency_key (one per "Take advance" press): a retry with the
	same key returns the first result instead of posting again."""
	# one advance at a time per booking: the lock serializes a double
	# submit, so advance_paid and the key check below see the first post.
	# The property first, in the order every booking save takes them (#985)
	from kamra.kamra.doctype.reservation.reservation import lock_property_for_inventory
	lock_property_for_inventory(frappe.db.get_value("Reservation", reservation, "property"))
	frappe.db.get_value("Reservation", reservation, "name", for_update=True)
	key = (idempotency_key or "").strip() or None
	if key:
		res = frappe.get_doc("Reservation", reservation)
		from kamra.crs import assert_property_access
		assert_property_access(res.property)
		folio = _paid_with_key(key, reservation=res.name)
		if folio:
			return {"folio": folio, "status": res.status,
			        "deposit": _deposit_state(res), "idempotent_replay": 1}
	res = _deposit_reservation(reservation)
	amount = float(amount or 0)
	if amount <= 0:
		frappe.throw(_("Enter the deposit amount."))
	from kamra.localization import pack_for, payment_modes
	modes = payment_modes(pack_for(res.property))
	if mode not in modes:
		frappe.throw(_("Pick a payment mode: {0}.").format(", ".join(modes)))
	# money guards before any write: a locked till refuses cleanly
	from kamra.authz import require_cashier_pin
	from kamra.cashier import require_open_session
	require_cashier_pin(res.property, pin)
	require_open_session(res.property)

	_confirm_status(res)
	from kamra.folio import open_folio
	folio = open_folio(res)
	add_folio_payment(folio, mode, amount,
	                  reference=reference or f"deposit:{res.name}", pin=pin,
	                  kind="Advance", idempotency_key=key,
	                  card_network=card_network, card_last4=card_last4)
	frappe.db.set_value("Reservation", res.name, "advance_paid",
	                    float(res.advance_paid or 0) + amount)
	res.reload()
	from kamra.savings import log_action
	log_action("record_advance", "Folio", folio, res.property,
	           rationale=f"{mode} deposit {amount:,.0f} on {res.name}")
	return {"folio": folio, "status": res.status,
	        "deposit": _deposit_state(res)}


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def deposit_payment_link(reservation: str, amount: float | None = None):
	"""A payment link for the booking deposit - the deposit still due by
	default, or any amount the desk agrees with the guest. Paid through the
	gateway, it posts to the folio as an Advance (settle_payment_link)."""
	res = _deposit_reservation(reservation)
	amount = float(amount or 0) or _deposit_state(res)["due"]
	if amount <= 0:
		frappe.throw(_("No deposit is due - enter the amount to request."))
	from kamra.folio import open_folio
	from kamra.ledger import home_currency
	from kamra.payments import create_payment_link
	from kamra.pricing import advance_digits
	link = create_payment_link(open_folio(res), amount=amount,
	                           purpose="Booking deposit")
	digits = advance_digits(home_currency(res.property))
	prop = frappe.get_cached_value("Property", res.property, "property_name")
	link["message"] = _(
		"Hello {guest}, please pay the deposit of {cur} {amount} to secure "
		"your booking {ref} at {property} ({checkin} → {checkout}): {url}"
	).format(guest=res.guest_name, cur=link["currency"],
	         amount=f"{amount:,.{digits}f}", ref=res.name, property=prop,
	         checkin=res.check_in_date, checkout=res.check_out_date,
	         url=link["url"])
	link["deposit"] = _deposit_state(res)
	return link


@frappe.whitelist(methods=["POST"])
@require_perm("Security Deposit", "refund_deposit")
def simulate_payment_link(reservation: str):
	"""Test mode only: act as the gateway and mark the outstanding link
	paid - for demos and training, never on a live gateway."""
	res = frappe.get_doc("Reservation", reservation)
	from kamra.crs import assert_property_access
	assert_property_access(res.property)
	from kamra.payments import _settings, settle_payment_link
	if not _settings(res.property).test_mode:
		frappe.throw(_("Only available while the payment gateway is in test mode."))
	f = frappe.db.get_value(
		"Folio", {"reservation": res.name, "folio_type": "Guest"},
		["name", "payment_link_id", "payment_link_amount"], as_dict=True)
	if not f or not f.payment_link_id:
		frappe.throw(_("No payment link has been sent for this booking."))
	posted = settle_payment_link(f.name, f.payment_link_id,
	                             float(f.payment_link_amount or 0))
	res.reload()
	return {"posted": posted, "status": res.status,
	        "deposit": _deposit_state(res)}


@frappe.whitelist()
@require_perm("Folio", "bill")
def security_deposit(reservation: str):
	"""The stay's refundable security (damage) deposit: policy amount, what
	is held, withheld and refunded, its history and which actions are open."""
	from kamra.deposit import _reservation, deposit_state
	return deposit_state(_reservation(reservation))


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def collect_security_deposit(reservation: str, amount: float,
                             mode: str = "Cash", reference: str | None = None,
                             pin: str | None = None,
                             idempotency_key: str | None = None):
	"""Take a refundable security deposit (villas: the damage deposit). Lands
	on the guest folio as a Security Deposit payment and in the Deposit
	ledger - a liability held for the guest, never revenue. Cashier PIN and
	open till as for any payment.

	Pass idempotency_key (one per Collect press): a retry with the same key
	returns the first result instead of posting again."""
	from kamra.deposit import collect_deposit
	return collect_deposit(reservation, amount, mode=mode, reference=reference,
	                       pin=pin, idempotency_key=idempotency_key)


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def waive_security_deposit(reservation: str, reason: str):
	"""Waive the property's security deposit for this stay (reason required).
	Refused once money has been taken - refund it instead."""
	from kamra.deposit import waive_deposit
	return waive_deposit(reservation, reason)


@frappe.whitelist(methods=["POST"])
@require_perm("Security Deposit", "refund_deposit")
def withhold_security_deposit(reservation: str, amount: float, reason: str,
                              evidence: str | None = None,
                              pin: str | None = None):
	"""Keep all or part of the held deposit against damage (reason required).
	The withheld part posts as a damage charge on the guest folio and moves
	from the Deposit ledger to the Guest ledger to pay it."""
	from kamra.deposit import withhold_deposit
	return withhold_deposit(reservation, amount, reason, evidence, pin=pin)


@frappe.whitelist(methods=["POST"])
@require_perm("Security Deposit", "refund_deposit")
def refund_security_deposit(reservation: str, amount: float | None = None,
                            mode: str | None = None, note: str | None = None,
                            pin: str | None = None,
                            idempotency_key: str | None = None):
	"""Refund what is still held (all of it by default) through the folio
	refund path - till, folio and a Deposit-ledger debit. Cashier PIN."""
	from kamra.deposit import refund_deposit
	return refund_deposit(reservation, amount, mode=mode, note=note, pin=pin,
	                      idempotency_key=idempotency_key)


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def release_access_instructions(reservation: str, force: int = 0):
	from kamra.access import release_access
	return release_access(reservation, force=int(force or 0))


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def confirm_pending_reservation(reservation: str, reprice: int | None = None):
	"""Mark Held / Pending Payment / Requested as Confirmed (host or payment).

	A Held enquiry is priced again first. If today's price differs from the
	held one and `reprice` is not given, nothing changes: the answer has
	price_changed=1 with held_total and current_total, and the desk calls
	again with reprice=1 (book at today's price) or reprice=0 (keep the
	held price). A hand-priced or OTA-priced hold is never re-priced."""
	res = frappe.get_doc("Reservation", reservation)
	if res.status not in ("Held", "Pending Payment", "Requested", "Waitlist"):
		frappe.throw(f"Cannot confirm from status {res.status}.")
	was = res.status
	if res.status == "Held" and res.get("auto_price") and res.room_type:
		q = res.requote()
		held, now = flt(res.amount_after_tax), flt(q["amount_after_tax"])
		from kamra.ledger import calc_digits, cent_tol
		if abs(now - held) >= cent_tol(0.01, calc_digits(res.property)):
			if reprice in (None, ""):
				return {"reservation": res.name, "status": res.status,
				        "price_changed": 1, "held_total": held, "current_total": now}
			if cint(reprice):
				res.apply_quote(q, res.rate_lock_key_for(res.quote_inputs()))
	frappe.flags.kamra_status_transition = True
	try:
		res.status = "Confirmed"
		res.hold_expires_on = None
		res.save(ignore_permissions=True)
	finally:
		frappe.flags.kamra_status_transition = False
	try:
		from kamra.deposit import ensure_deposit_for_reservation
		ensure_deposit_for_reservation(res)
	except Exception:
		frappe.log_error(title="Security deposit ensure on confirm failed")
	from kamra.localization import money_text
	log_row("confirm_reservation", "Reservation", res.name, res.property,
	        f"{res.guest_name}: {was} → Confirmed, total {money_text(res.property, res.amount_after_tax)}")
	return {"reservation": res.name, "status": res.status}


@frappe.whitelist()
@require_perm("Folio", "bill")
def folio_payment_link(folio: str, amount: float | None = None):
	"""A link for the folio's balance, or for part of it (a deposit, one
	night): amount must be more than zero and no more than the balance."""
	from kamra.ledger import calc_digits, cent_tol
	from kamra.payments import create_payment_link
	if amount in (None, ""):
		return create_payment_link(folio)
	try:
		amount = float(amount)
	except (TypeError, ValueError):
		frappe.throw(_("Enter the amount for the link."))
	balance = float(frappe.db.get_value("Folio", folio, "balance") or 0)
	if not (math.isfinite(amount) and amount > 0):
		frappe.throw(_("The link amount must be more than zero."))
	prop = frappe.db.get_value("Folio", folio, "property")
	if amount > balance + cent_tol(0.005, calc_digits(prop)):
		from kamra.localization import money_text
		frappe.throw(_("The link can't ask for more than the balance of {0}.").format(
			money_text(prop, max(balance, 0))))
	return create_payment_link(folio, amount=amount)


@frappe.whitelist()
@require_perm("Housekeeping Task", "do_housekeeping")
def hk_queue(property: str):
	"""The housekeeper's phone view: prioritized task queue + room board.
	Checkout cleans for rooms with an arrival today jump the queue."""
	today = nowdate()
	arriving_rooms = set(frappe.get_all(
		"Reservation",
		filters={"property": property, "status": "Confirmed",
		         "check_in_date": today, "room": ("is", "set")},
		pluck="room",
	))

	tasks = frappe.get_all(
		"Housekeeping Task",
		filters={"property": property,
		         "status": ("in", ["Pending", "In Progress"])},
		fields=["name", "room", "task_type", "priority", "status", "notes",
		        "assigned_to_user", "assignment_status", "due_by", "creation",
		        "property", "clean_task", "checklist_done", "extra_beds"],
		order_by="creation asc",
	)
	from kamra.housekeeping import task_checklist
	for t in tasks:
		# the steps to tick; on an inspection, what the attendant ticked
		t["checklist"] = task_checklist(t)
		del t["checklist_done"]
	me = frappe.session.user
	now_dt = now_datetime()
	prio_rank = {"Urgent": 0, "High": 1, "Medium": 2, "Low": 3}
	for t in tasks:
		t["arrival_today"] = t.room in arriving_rooms
		t["room_number"] = (t.room or "").split("-")[-1]
		t["mine"] = bool(t.assigned_to_user) and t.assigned_to_user == me
		t["claimable"] = not t.assigned_to_user
		t["overdue"] = bool(t.due_by and get_datetime(t.due_by) < now_dt)
	tasks.sort(key=lambda t: (
		t.task_type != "Room Check",  # a guest is waiting at the desk
		not t["arrival_today"],
		0 if t.task_type == "Checkout Clean" else 1,
		prio_rank.get(t.priority, 9),
		str(t.creation),
	))

	rooms = frappe.get_all(
		"Room",
		filters={"property": property},
		fields=["name", "room_number", "floor", "housekeeping_status",
		        "occupancy_status"],
		order_by="room_number asc",
	)

	# guest context the housekeeper needs on the floor: who's in the room or
	# arriving, whether they're a VIP, their requests and arrival timing
	ctx = {}
	stays = frappe.get_all(
		"Reservation",
		filters={"property": property, "room": ("is", "set"),
		         "status": ("in", ["Confirmed", "Checked In"]),
		         "check_in_date": ("<=", today), "check_out_date": (">=", today)},
		fields=["room", "guest", "guest_name", "status", "special_requests",
		        "eta", "check_in_date", "check_out_date"],
	) + frappe.get_all(
		"Reservation",
		filters={"property": property, "room": ("is", "set"),
		         "status": "Confirmed", "check_in_date": today},
		fields=["room", "guest", "guest_name", "status", "special_requests",
		        "eta", "check_in_date", "check_out_date"],
	)
	vips = set(frappe.get_all(
		"Guest", filters={"name": ("in", [s.guest for s in stays if s.guest]), "vip": 1},
		pluck="name")) if stays else set()
	for s in stays:
		c = ctx.setdefault(s.room, {})
		if s.guest in vips:
			c["vip"] = 1
		if s.special_requests:
			c["special_requests"] = s.special_requests
		if str(s.check_in_date) == today:
			c["arrival_today"] = 1
			c["eta"] = str(s.eta or "")
			c["arriving_guest"] = s.guest_name
		if str(s.check_out_date) == today:
			c["departure_today"] = 1
		if s.status == "Checked In":
			c["in_house_guest"] = s.guest_name

	for r in rooms:
		r["arrival_today"] = r.name in arriving_rooms
		r.update(ctx.get(r.name, {}))
	# tasks carry the same context so a card can show the VIP star inline
	for t in tasks:
		c = ctx.get(t.room, {})
		t["vip"] = c.get("vip", 0)
		t["special_requests"] = t.get("special_requests") or c.get("special_requests")
		t["eta"] = c.get("eta")

	# completion media (proof-of-clean photos/videos) attached to each task
	task_names = [t.name for t in tasks]
	media = {}
	if task_names:
		for f in frappe.get_all(
			"File",
			filters={"attached_to_doctype": "Housekeeping Task",
			         "attached_to_name": ("in", task_names)},
			fields=["attached_to_name", "file_url"], order_by="creation asc"):
			media.setdefault(f.attached_to_name, []).append(f.file_url)
	for t in tasks:
		t["media"] = media.get(t.name, [])

	return {"date": today, "tasks": tasks, "rooms": rooms}


@frappe.whitelist()
@require_perm("Housekeeping Task", "do_housekeeping")
def hk_update_task(task: str, status: str, expected: str | None = None):
	"""Start or complete a housekeeping task from the phone.

	`expected` is the status the phone last saw - sent by a change queued
	during an outage (#228). If the task moved on meanwhile it is refused,
	never applied over someone else's change.

	An Inspection is completed by passing it: Done on an inspection is taken
	as Verified, which moves the room to Ready (inspection required by the
	turnover profile) or Inspected - never back to plain Clean. Verifying -
	an inspection or anyone's clean - is a supervisor's call, the same rule
	set_housekeeping_status applies to Inspected / Ready."""
	if status not in ("In Progress", "Done", "Verified"):
		frappe.throw("Status must be In Progress, Done or Verified.")
	doc = frappe.get_doc("Housekeeping Task", task)
	_offline_conflict(_("Task {0}").format(task), expected, doc.status, status)
	if doc.task_type == "Inspection" and status == "Done":
		status = "Verified"
	if status == "Verified" and not _is_room_supervisor():
		frappe.throw(_("Only a housekeeping supervisor can pass an inspection "
		               "or verify a clean."), frappe.PermissionError)
	if status == "Done" and doc.task_type != "Inspection":
		from kamra.housekeeping import assert_checklist_done
		assert_checklist_done(doc)
	doc.status = status
	doc.save()
	if status in ("Done", "Verified"):
		from kamra.savings import log_action
		log_action("housekeeping_done", "Housekeeping Task", doc.name,
		           doc.property, minutes_saved=3,
		           rationale=f"{doc.task_type} for {doc.room} closed from mobile",
		           channel="API")
	return {"ok": True, "task": doc.name, "status": doc.status}


@frappe.whitelist(methods=["POST"])
@require_perm("Housekeeping Task", "do_housekeeping")
def hk_upload_media(task: str):
	"""Attach a completion photo/video (proof of clean) to a housekeeping task.

	Uploaded from the housekeeper's phone while the room is being serviced. Stored
	private and attached to the task, so it stays with the record after the task
	closes and drops out of the live queue; the viewers read it through the
	session (File permission follows the task's, per property)."""
	if not frappe.db.exists("Housekeeping Task", task):
		frappe.throw("Task not found.")
	req = getattr(frappe.local, "request", None)
	files = getattr(req, "files", {}) if req else {}
	if "file" not in files:
		frappe.throw("No file uploaded.")
	f = files["file"]
	_check_upload_ext(f.filename, _IMAGE_EXTS | _VIDEO_EXTS)
	content = f.stream.read()
	if len(content) > 25 * 1024 * 1024:
		frappe.throw("File is too large - keep photos/videos under 25 MB.")
	# endpoint-gated (Kamra authorizes on the route, not the doctype), so the
	# File is created ignore_permissions and attached to the task.
	import os
	ext = os.path.splitext(f.filename)[1].lower()  # checked just above
	saved = frappe.get_doc({
		"doctype": "File",
		# our own name: the phone's file name is not shown or trusted
		"file_name": f"hk-{task}-{frappe.generate_hash(length=8)}{ext}",
		"content": content,
		"attached_to_doctype": "Housekeeping Task",
		"attached_to_name": task,
		"is_private": 1,
	}).insert(ignore_permissions=True)
	from kamra.savings import log_action
	log_action("hk_media_upload", "Housekeeping Task", task,
	           frappe.db.get_value("Housekeeping Task", task, "property"),
	           rationale=f"Completion media added to {task}", channel="API")
	return {"file_url": saved.file_url, "file_name": saved.file_name}


@frappe.whitelist(methods=["POST"])
@require_perm("Housekeeping Task", "do_housekeeping")
def hk_delete_media(task: str, file_url: str):
	"""Remove a completion photo/video from a housekeeping task."""
	name = frappe.db.get_value("File", {
		"attached_to_doctype": "Housekeeping Task",
		"attached_to_name": task,
		"file_url": file_url,
	})
	if not name:
		frappe.throw("That file is not attached to this task.")
	frappe.delete_doc("File", name, ignore_permissions=True)
	log_row("hk_media_removed", "Housekeeping Task", task,
	        frappe.db.get_value("Housekeeping Task", task, "property"), "Photo or video removed")
	return {"ok": True}


@frappe.whitelist()
@require_perm("Housekeeping Task", "do_housekeeping")
def hk_task_media(task: str):
	"""Completion photos/videos attached to one housekeeping task (newest first)."""
	return frappe.get_all(
		"File",
		filters={"attached_to_doctype": "Housekeeping Task",
		         "attached_to_name": task},
		fields=["file_url"], order_by="creation desc", pluck="file_url")


@frappe.whitelist()
@require_perm("Room", "update_rooms")
def hk_room_media(room: str):
	"""Photos/videos from the room's LATEST cleaning only - so the front desk
	sees just the most recent clean, not older cycles. Lets reception confirm a
	room is genuinely guest-ready."""
	tasks = frappe.get_all("Housekeeping Task", filters={"room": room}, pluck="name")
	if not tasks:
		return []
	# the newest attached file marks the most recent cleaning that has media
	latest = frappe.get_all(
		"File",
		filters={"attached_to_doctype": "Housekeeping Task",
		         "attached_to_name": ("in", tasks)},
		fields=["attached_to_name"], order_by="creation desc", limit=1)
	if not latest:
		return []
	return frappe.get_all(
		"File",
		filters={"attached_to_doctype": "Housekeeping Task",
		         "attached_to_name": latest[0].attached_to_name},
		fields=["file_url"], order_by="creation asc", pluck="file_url")


def _hk_staff(property: str) -> list[dict]:
	"""Enabled staff who can work housekeeping tasks at this property: a
	Housekeeping or Housekeeping Supervisor role, and no property
	restriction that leaves this one out."""
	holders = set(frappe.get_all(
		"Has Role",
		filters={"role": ("in", ["Housekeeping", "Housekeeping Supervisor"]),
		         "parenttype": "User",
		         "parent": ("not in", ["Administrator", "Guest"])},
		pluck="parent"))
	if not holders:
		return []
	restricted: dict[str, set] = {}
	for p in frappe.get_all("User Permission",
	                        filters={"user": ("in", list(holders)), "allow": "Property"},
	                        fields=["user", "for_value"]):
		restricted.setdefault(p.user, set()).add(p.for_value)
	users = frappe.get_all(
		"User", filters={"name": ("in", list(holders)), "enabled": 1},
		fields=["name", "full_name"], order_by="full_name asc")
	return [{"user": u.name, "full_name": u.full_name or u.name}
	        for u in users
	        if u.name not in restricted or property in restricted[u.name]]


@frappe.whitelist()
@require_perm("Housekeeping Task", "supervise")
def hk_staff(property: str):
	"""Who a supervisor can hand a housekeeping task to at this property."""
	from kamra.crs import assert_property_access
	assert_property_access(property)
	return _hk_staff(property)


@frappe.whitelist(methods=["POST"])
@require_perm("Housekeeping Task", "do_housekeeping")
def hk_assign_task(task: str, user: str):
	"""A supervisor hands a task to a specific housekeeper (awaits accept).
	Attendants take work from the pool with hk_claim_task; handing a task to
	someone else is the supervisor's (or desk's) call, and only to a
	housekeeper who can work this property."""
	if not _is_room_supervisor():
		frappe.throw(_("Only a housekeeping supervisor can assign tasks."),
		             frappe.PermissionError)
	doc = frappe.get_doc("Housekeeping Task", task)
	if doc.status not in ("Pending", "In Progress"):
		frappe.throw(_("Task {0} is already {1}.").format(doc.name, doc.status))
	if user not in {s["user"] for s in _hk_staff(doc.property)}:
		frappe.throw(_("{0} is not housekeeping staff at this property.").format(user))
	doc.assigned_to_user = user
	doc.assignment_status = "Assigned"
	doc.save()
	from kamra.savings import log_action
	log_action("hk_assign", "Housekeeping Task", doc.name, doc.property,
	           rationale=f"{doc.task_type} {doc.room} → {user}")
	return {"ok": True, "assignment_status": "Assigned", "assigned_to_user": user}


@frappe.whitelist(methods=["POST"])
@require_perm("Housekeeping Task", "do_housekeeping")
def hk_claim_task(task: str):
	"""A housekeeper takes an unassigned task from the pool for themselves."""
	doc = frappe.get_doc("Housekeeping Task", task)
	if doc.assigned_to_user and doc.assigned_to_user != frappe.session.user:
		frappe.throw(f"Already taken by {doc.assigned_to_user}.")
	doc.assigned_to_user = frappe.session.user
	doc.assignment_status = "Accepted"
	doc.save()
	log_row("hk_claim", "Housekeeping Task", doc.name, doc.property,
	        f"{frappe.session.user} took {doc.task_type}, room {room_number(doc.room)}")
	return {"ok": True, "assignment_status": "Accepted"}


@frappe.whitelist(methods=["POST"])
@require_perm("Housekeeping Task", "do_housekeeping")
def hk_accept_task(task: str):
	"""The assigned housekeeper accepts the task handed to them."""
	doc = frappe.get_doc("Housekeeping Task", task)
	doc.assignment_status = "Accepted"
	if not doc.assigned_to_user:
		doc.assigned_to_user = frappe.session.user
	doc.save()
	log_row("hk_accept", "Housekeeping Task", doc.name, doc.property,
	        f"{frappe.session.user} accepted {doc.task_type}, room {room_number(doc.room)}")
	return {"ok": True, "assignment_status": "Accepted"}


@frappe.whitelist(methods=["POST"])
@require_perm("Housekeeping Task", "do_housekeeping")
def hk_reject_task(task: str, reason: str = ""):
	"""Decline a task - it drops back into the pool for someone else,
	keeping the reason on record."""
	doc = frappe.get_doc("Housekeeping Task", task)
	who = doc.assigned_to_user or frappe.session.user
	doc.assigned_to_user = None
	doc.assignment_status = "Unassigned"
	doc.reject_reason = f"{who}: {reason}" if reason else who
	doc.save()
	if doc.task_type == "Room Check":
		# back in the pool for everyone: a fresh ten alerts. Handing the room to someone,
		# or a supervisor clearing the assignment, never does this.
		from kamra import room_alerts
		room_alerts.reset(doc.name)
	from kamra.savings import log_action
	log_action("hk_reject", "Housekeeping Task", doc.name, doc.property,
	           rationale=f"{who} declined {doc.task_type} {doc.room}: {reason}")
	return {"ok": True, "assignment_status": "Unassigned"}


@frappe.whitelist(methods=["POST"])
@require_perm("Room", "update_rooms")
def hk_log_item(property: str, item_description: str, condition: str = "Found",
                room: str | None = None):
	"""A floor housekeeper logs a lost/found/missing/damaged item from the
	phone. Lands in the Lost & Found register for the desk to reconcile."""
	doc = frappe.get_doc({
		"doctype": "Lost And Found Item",
		"property": property,
		"item_description": item_description,
		"condition": condition,
		"found_in_room": room or None,
		"found_on": nowdate(),
		"found_by": frappe.session.user,
		"status": "In Storage",
	}).insert()
	from kamra.savings import log_action
	log_action("lost_found_logged", "Lost And Found Item", doc.name, property,
	           rationale=f"{condition}: {item_description}"
	                     + (f" in {room}" if room else ""))
	return {"ok": True, "name": doc.name}


@frappe.whitelist(methods=["POST"])
@require_perm("Room", "update_rooms")
def hk_post_consumable(room: str, charge_type: str, description: str,
                       amount: float):
	"""Housekeeping posts what they find in the room - minibar consumption or
	laundry - onto the in-house guest's folio. Scoped to those two types so
	the floor can't touch discounts, allowances or room charges."""
	if charge_type not in ("Minibar", "Laundry"):
		frappe.throw("Housekeeping can only post Minibar or Laundry.")
	if float(amount) <= 0:
		frappe.throw("Amount must be positive.")
	res = frappe.db.get_value(
		"Reservation",
		{"room": room, "status": "Checked In"},
		["name", "property"], as_dict=True)
	if not res:
		frappe.throw("No checked-in guest in that room to bill.")
	from kamra.pos import assert_room_charges_allowed
	assert_room_charges_allowed(res.name)
	# post through the governed agent user (same pattern as public bookings):
	# the housekeeper is authorized above and scoped to two charge types, and
	# GST is still resolved server-side. Attribution is stamped below.
	# laundry is a taxable service at the country pack's services rate (the
	# same rate a Laundry Order bills at); minibar resolves to the F&B rate
	# inside post_stay_charge
	gst_rate = 0
	if charge_type == "Laundry":
		from kamra.localization import pack_for, services_tax_rate
		gst_rate = services_tax_rate(pack_for(res.property), res.property)
	with act_as(AGENT_EMAIL):
		out = post_stay_charge(res.name, charge_type, description, float(amount),
		                       gst_rate=gst_rate, levy=1)
	from kamra.savings import log_action
	from kamra.localization import money_text
	log_action("hk_charge", "Folio", out.get("folio"), res.property,
	           rationale=f"{charge_type} {money_text(res.property, amount)} "
	                     f"to {room} ({description})")
	return {"ok": True, "folio": out.get("folio"), "balance": out.get("balance")}


@frappe.whitelist()
@require_perm("Service Ticket", "handle_requests")
def create_ticket(property: str, subject: str, category: str,
                  priority: str = "Medium", room: str | None = None,
                  reservation: str | None = None, guest: str | None = None,
                  description: str | None = None, source: str = "Manual",
                  rooms: list | str | None = None):
	"""Create a guest-request ticket. This is also the agent tool for
	'guest wants towels / AC is broken' - PRD FR-42.

	rooms: more rooms with the same problem (a floor's Wi-Fi, say). Each
	room gets its own ticket, all linked to the first one."""
	if isinstance(rooms, str):
		rooms = (frappe.parse_json(rooms) if rooms.strip().startswith("[")
		         else [r.strip() for r in rooms.split(",")])
	listed = list(dict.fromkeys(r for r in [room, *(rooms or [])] if r)) or [None]
	created = []
	for each in listed:
		created.append(frappe.get_doc({
			"doctype": "Service Ticket",
			"property": property,
			"subject": subject,
			"category": category,
			"priority": priority,
			"room": each,
			"linked_to": created[0].name if created else None,
			"reservation": reservation or None,
			"guest": guest or None,
			"description": description,
			"source": source,
		}).insert())
	doc = created[0]
	if source in ("AI Agent", "WhatsApp", "Voice", "QR"):
		from kamra.savings import log_action
		log_action("create_ticket", "Service Ticket", doc.name, property,
		           minutes_saved=4,
		           rationale=f"Captured request without staff: {subject}",
		           agent_name="Concierge",
		           # the ticket source names who raised it; the log channel
		           # names how it reached Kamra (an AI agent is API)
		           channel=({"AI Agent": agent_channel() or "API", "QR": "API"}
		                    .get(source, source)))
	out = {"ticket": doc.name, "due_by": str(doc.due_by)}
	if len(created) > 1:
		out["tickets"] = [d.name for d in created]
	return out


@frappe.whitelist()
@require_perm("Service Ticket", "handle_requests")
def tickets_list(property: str, show_closed: int = 0):
	filters = {"property": property}
	if not int(show_closed):
		filters["status"] = ("in", ["Open", "In Progress"])
	rows = frappe.get_all(
		"Service Ticket",
		filters=filters,
		fields=["name", "subject", "category", "priority", "status", "source",
		        "room", "guest_name", "due_by", "resolved_on", "breached",
		        "assigned_to_user", "creation"],
		order_by="creation desc",
		limit=200,
	)
	now = str(frappe.utils.now_datetime())
	for r in rows:
		r["overdue"] = bool(
			r.status in ("Open", "In Progress")
			and r.due_by and str(r.due_by) < now
		)
	return rows


@frappe.whitelist()
@require_perm("Service Ticket", "handle_requests")
def advance_ticket(ticket: str, status: str, resolution_note: str | None = None):
	allowed = {"In Progress", "Resolved", "Closed", "Cancelled"}
	if status not in allowed:
		frappe.throw(f"Status must be one of {sorted(allowed)}")
	doc = frappe.get_doc("Service Ticket", ticket)
	was, doc.status = doc.status, status
	if resolution_note:
		doc.resolution_note = resolution_note
	doc.save()
	if status not in ("Resolved", was):  # resolving writes its own row
		log_row("ticket_status", "Service Ticket", doc.name, doc.property,
		        f"{doc.subject}: {was} → {status}", resolution_note)
	return {"ticket": doc.name, "status": doc.status,
	        "breached": bool(doc.breached)}


@frappe.whitelist()
@require_perm("Folio", "view_folio")
def get_folio(reservation: str, property: str | None = None):
	"""Folio for a reservation - opens one if the guest is checked in."""
	from kamra.reservation_search import resolve_reservation_ref
	reservation = resolve_reservation_ref(
		reservation,
		property=property,
		preferred_statuses=("Checked In", "Confirmed", "Checked Out"),
	)
	name = frappe.db.get_value(
		"Folio", {"reservation": reservation, "folio_type": "Guest"}
	)
	if not name:
		res = frappe.get_doc("Reservation", reservation)
		if res.status not in ("Checked In", "Checked Out"):
			return None
		from kamra.folio import open_folio
		name = open_folio(res)
	folio = frappe.get_doc("Folio", name)
	return folio.as_dict()


@frappe.whitelist()
@require_perm("Folio", "bill")
def add_folio_charge(folio: str, charge_type: str, description: str,
                     amount: float, gst_rate: float = 0,
                     posting_date: str | None = None, is_alcohol: int = 0,
                     reservation: str | None = None,
                     levy: int | None = None, tax_inclusive: int = 0):
	"""Post a charge typed at the desk. tax_inclusive=1 reads `amount` as the
	price with the tax in it and takes the tax out; 0 adds the tax on top."""
	_refuse_opening_balance(charge_type)
	_refuse_discount_charge(charge_type)
	from kamra.card_surcharge import refuse_by_hand
	refuse_by_hand(charge_type)
	# check what the caller sent, before the hotel's own rules pick a rate
	_check_charge_amount_and_tax(
		frappe.db.get_value("Folio", folio, "property"), amount, gst_rate)
	return _post_folio_charge(folio, charge_type, description, amount,
	                          gst_rate, posting_date, is_alcohol, reservation,
	                          levy=None if levy is None else cint(levy),
	                          tax_inclusive=bool(cint(tax_inclusive)))


def _refuse_discount_charge(charge_type: str):
	"""A charge posted by hand is a positive amount, so one typed as
	"Discount" put the discount on top of what the guest owes. (Kamra's own
	voucher line is a minus line, written without these endpoints.)"""
	if charge_type == "Discount":
		frappe.throw(_("A discount can't be posted as a charge: it would add to "
		               "the bill. Use Give a discount, or pass an allowance."))


def _refuse_opening_balance(charge_type: str):
	"""An opening balance is carried over by the go-live import only - a
	hand-posted one would look like an old-system balance to the audit."""
	if charge_type == "Opening Balance":
		frappe.throw("Opening balances are posted by the go-live import "
		             "only (Go-live import screen).")
	if charge_type == "Rate Adjustment":
		frappe.throw("Rate adjustments are posted by Kamra when a stay's rate "
		             "changes. Post an allowance to give money back.")


def _post_folio_charge(folio: str, charge_type: str, description: str,
                       amount: float, gst_rate: float = 0,
                       posting_date: str | None = None, is_alcohol: int = 0,
                       reservation: str | None = None, levy: int | None = None,
                       rate_is_final: bool = False, key: str | None = None,
                       tax_inclusive: bool = False):
	"""Put one charge on a bill. Not whitelisted and does no amount or rate
	check: a caller that takes an amount or rate from outside calls
	_check_charge_amount_and_tax on it first. Code that posts rates the
	hotel itself decided (the agent's post_stay_charge, banquet billing)
	calls this directly.

	`levy` matters where extras carry the levy: 1 adds the charge's levy line,
	taking the levy out of the amount first when displayed rates include it.
	0 and None post the amount as it is, with no levy (None: charges with their
	own service charge, deposits, penalties). Tax goes on top either way.

	`rate_is_final` keeps `gst_rate` as given, 0 included: for a line already
	taxed on the document it comes from. `key` is stored on the line.
	`tax_inclusive` reads `amount` as the price with the tax in it."""
	_refuse_opening_balance(charge_type)
	doc = frappe.get_doc("Folio", folio)
	if doc.status == "Closed":
		frappe.throw("Folio is closed.")
	if int(is_alcohol or 0) and doc.folio_type in ("Company", "Group"):
		frappe.throw("Alcohol cannot be billed to a company folio - "
		             "post it to the guest folio.")
	# tax is the hotel's rule, not the caller's guess - without this an
	# F&B/minibar charge posted without a rate lands on the bill untaxed
	if not rate_is_final:
		gst_rate = _resolve_charge_gst(doc.property, charge_type, description,
		                               int(is_alcohol or 0), float(gst_rate or 0))
	from kamra.business_date import assert_transaction_date
	from kamra.ledger import code_for_charge_type, record_charge_ledger
	bd = assert_transaction_date(doc.property, posting_date, label="Posting date")
	code = code_for_charge_type(charge_type)
	line = {
		"posting_date": bd,
		"charge_type": charge_type,
		"transaction_code": code,
		"reservation": reservation or doc.reservation,
		"description": description,
		"qty": 1,
		"rate": float(amount),
		"amount": float(amount),
		"gst_rate": float(gst_rate),
		"is_alcohol": 1 if int(is_alcohol or 0) else 0,
		"idempotency_key": key,
	}
	from kamra.folio import _recalculate, add_extra_lines
	new_lines = add_extra_lines(doc, line, levy, tax_included=tax_inclusive)
	# the charge lines and their ledger postings land together or not at all
	sp = "charge_" + frappe.generate_hash(length=8)
	frappe.db.savepoint(sp)
	_recalculate(doc)
	doc.save()
	charge = doc.charges[-new_lines]
	try:
		for row in doc.charges[-new_lines:]:
			record_charge_ledger(doc, row.as_dict())
	except frappe.QueryDeadlockError:
		raise  # the savepoint went with the whole transaction
	except Exception:
		frappe.db.rollback(save_point=sp)
		raise
	from kamra.localization import money_text
	from kamra.savings import log_action
	log_action("post_charge", "Folio", doc.name, doc.property,
	           rationale=f"{charge_type}: {description} "
	                     f"{money_text(doc.property, amount)}")
	from kamra.webhooks import emit_folio_posted
	rows = doc.charges[-new_lines:]
	for row in rows:
		emit_folio_posted(doc, row)
	from kamra.whatsapp import queue_room_charge_alert
	# the guest is told the whole charge, levy included
	alert = charge.as_dict()
	alert["total"] = sum(flt(row.total) for row in rows)
	queue_room_charge_alert(doc, alert)
	return doc.as_dict()




# foreign money arrives as notes or a wire; a card terminal charges home currency
FX_PAYMENT_MODES = ("Cash", "Bank Transfer")


def _pin_guard(folio: str, pin=None):
	from kamra.authz import require_cashier_pin
	require_cashier_pin(frappe.db.get_value("Folio", folio, "property"), pin)

@frappe.whitelist()
@require_perm("Folio", "bill")
def add_folio_payment(folio: str, mode: str, amount: float,
                      reference: str | None = None, pin: str | None = None,
                      kind: str = "Payment", currency: str | None = None,
                      idempotency_key: str | None = None,
                      card_network: str | None = None,
                      card_last4: str | None = None,
                      overseas_card: int = 0):
	"""Record money received on the stay ledger. kind labels WHY it came
	in - Payment (against the bill), Advance (collected before/at
	check-in) or Security Deposit (held, refundable). Refunds go through
	refund_folio_payment so they can never be entered by accident.

	currency: leave out (or pass the home currency) for a normal payment.
	A foreign code means `amount` is the foreign money received (cash or a
	bank transfer); the server converts it at today's buy rate, posts the
	home amount and keeps the foreign amount and rate on the row.
	A retry with the same idempotency_key returns the folio without
	posting again.

	card_network / card_last4: for a Card payment, the network from the card
	machine slip (Visa, RuPay, ...) and optionally the last 4 digits. Kept on
	the payment and the till entry so collections can be split by network.

	overseas_card=1 on a Card payment (kind Payment) adds the property's card
	surcharge (kamra.card_surcharge): `amount` is what goes against the bill,
	the surcharge posts as its own Card Surcharge line, and the payment is
	recorded as amount + surcharge + its tax, what payment_quote showed and
	the card machine charged."""
	if kind not in ("Payment", "Advance", "Security Deposit"):
		frappe.throw("kind must be Payment, Advance or Security Deposit.")
	if float(amount) <= 0:
		frappe.throw("Amount must be positive.")
	_pin_guard(folio, pin)
	key = (idempotency_key or "").strip() or None
	if key:
		# serialize posts on this folio so a double submit sees the first
		frappe.db.get_value("Folio", folio, "name", for_update=True)
		if _paid_with_key(key, folio=folio):
			out = frappe.get_doc("Folio", folio).as_dict()
			out["idempotent_replay"] = 1
			return out
	doc = frappe.get_doc("Folio", folio)
	from kamra.localization import assert_payment_mode
	from kamra.localization import resolve_payment_mode
	mode, reference = resolve_payment_mode(doc.property, mode, reference)
	assert_payment_mode(doc.property, mode)
	from kamra.card_network import clean as clean_card
	card_network, card_last4 = clean_card(mode, card_network, card_last4)
	from kamra.business_date import get_business_date
	from kamra.cashier import record_cashier_txn, require_open_session
	from kamra.ledger import (
		calc_digits,
		currency_digits,
		fx_to_home,
		home_currency,
		payment_rate,
		round_to,
	)
	bd = get_business_date(doc.property)
	# Property currency — never leave Folio Payment on the INR schema default (#341)
	currency_home = home_currency(doc.property)
	fx = None
	foreign = bool(currency and currency.strip().upper() != currency_home)
	if mode == "Foreign Cash":
		if not foreign:
			frappe.throw("Foreign Cash needs the currency of the notes received.")
		mode = "Cash"
	if foreign:
		if mode not in FX_PAYMENT_MODES:
			frappe.throw("Foreign currency is taken as Cash or Bank Transfer "
			             "only. A card is charged in the hotel's currency.")
		if kind == "Security Deposit":
			frappe.throw("Take a security deposit in the hotel's currency: "
			             "it is refunded in that currency.")
		r = payment_rate(doc.property, currency)
		# the foreign money keeps its own currency's decimals (cents at least),
		# the home amount the hotel's
		fx_digits = max(2, currency_digits(r["currency"]))
		fx = {"currency": r["currency"], "fx_amount": round_to(amount, fx_digits),
		      "exchange_rate": r["rate"]}
		amount = fx_to_home(fx["fx_amount"], r["rate"], calc_digits(doc.property))
		if amount <= 0:
			frappe.throw("Amount must be positive.")
	currency = currency_home
	if fx and mode == "Cash":
		# foreign notes are not home cash: their own mode on the folio and
		# the till, so reports agree and the drawer count stays home cash
		mode = "Foreign Cash"
	# the caller's own till; None is an off-till payment (an agent identity
	# with no till, or a property without tills), counted by collections
	sess = require_open_session(doc.property)
	# the folio row, the till and the ledger land together or not at all
	sp = "pay_" + frappe.generate_hash(length=8)
	frappe.db.savepoint(sp)
	surcharge_row = None
	if cint(overseas_card):
		from kamra import card_surcharge
		q = card_surcharge.check_payment(doc, mode, kind, float(amount))
		surcharge_row = card_surcharge.post_surcharge(doc.name, q, card_network, card_last4)
		# what the form showed and the card machine charged, already rounded
		# (in Decimal) to the currency's decimals
		amount = q["total"]
		doc = frappe.get_doc("Folio", folio)  # the bill now carries the surcharge line
	doc.append("payments", {
		"posting_date": bd,
		"payment_kind": kind,
		"mode": mode,
		"amount": float(amount),
		"reference": reference,
		"card_network": card_network,
		"card_last4": card_last4,
		"currency": currency,
		**(fx or {}),  # an FX row keeps the foreign currency, amount and rate
		"idempotency_key": key,
	})
	from kamra.folio import _recalculate
	_recalculate(doc)
	doc.save()
	pay = doc.payments[-1]
	if surcharge_row:
		from kamra.card_surcharge import link_to_payment
		link_to_payment(surcharge_row, pay.name)
	fx_note = (f"{fx['currency']} {fx['fx_amount']:,.{fx_digits}f} @ {fx['exchange_rate']}"
	           if fx else None)
	record_cashier_txn(
		doc.property, "Payment", mode, float(amount),
		folio=doc.name, reference=reference, notes=fx_note, session=sess,
		card_network=card_network, card_last4=card_last4)
	from kamra.ledger import record_payment_ledger
	try:
		record_payment_ledger(doc, pay.as_dict(), session=sess)
	except frappe.QueryDeadlockError:
		raise  # the savepoint went with the whole transaction
	except Exception:
		frappe.db.rollback(save_point=sp)
		raise
	if kind in ("Advance", "Security Deposit"):
		from kamra.webhooks import emit_payment
		emit_payment("deposit.received", doc, pay)
	if kind == "Advance" and float(amount) > 0:
		# money ahead of the bill: some countries invoice it now
		from kamra import localization as loc
		loc.emit_fiscal_event(
			loc.pack_for(doc.property), "advance_received", "Folio", doc.name,
			property=doc.property, reference=pay.name, department="Front Office",
			amount=float(amount), mode=mode, reservation=doc.reservation,
			reservation_status=doc.reservation and frappe.db.get_value(
				"Reservation", doc.reservation, "status"))
	if kind == "Advance" and doc.reservation and frappe.db.get_value(
			"Reservation", doc.reservation, "status") == "Checked In":
		# an advance taken from a guest already in house pays the stay
		from kamra.ledger import transfer_advances_to_guest
		transfer_advances_to_guest(doc.reservation)
	if kind == "Security Deposit" and doc.reservation and \
	   (doc.folio_type or "Guest") == "Guest":
		# keep the stay's Security Deposit record in step, whichever screen
		# took the money (the deposit panel or the folio's own payment form)
		from kamra.deposit import record_collected
		record_collected(doc.reservation, float(amount), mode)
	elif kind != "Security Deposit":
		# who took which money, for the activity log (a deposit logs its own)
		from kamra.localization import money_text
		from kamra.savings import log_action
		log_action("folio_payment", "Folio", doc.name, doc.property,
		           rationale=f"{kind} {money_text(doc.property, amount)} by {mode}"
		                     + (f" ({fx_note})" if fx_note else "")
		                     + (f" ({reference})" if reference else ""))
	return doc.as_dict()


MAX_SPLIT_LINES = 20


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def add_folio_payments(payments, pin: str | None = None):
	"""Record several payments in one request: one guest settling a bill
	part by cash, part by card, part by UPI.

	`payments` is a list of {folio, mode, amount, reference?, kind?,
	idempotency_key?, card_network?, card_last4?, overseas_card?}. Each row is posted exactly as add_folio_payment
	posts it (till, ledger, activity log), and all rows share one
	transaction, so if any row is refused none is kept and the folio is
	never left half-paid. Returns the folios touched and how many rows
	were posted."""
	if isinstance(payments, str):
		payments = json.loads(payments)
	if not isinstance(payments, list) or not payments:
		frappe.throw("Give at least one payment.")
	if len(payments) > MAX_SPLIT_LINES:
		frappe.throw(f"At most {MAX_SPLIT_LINES} payments at a time.")
	for i, row in enumerate(payments, 1):
		if not isinstance(row, dict) or not row.get("folio") or not row.get("mode"):
			frappe.throw(f"Payment {i}: a folio and a mode are needed.")
		if float(row.get("amount") or 0) <= 0:
			frappe.throw(f"Payment {i}: the amount must be positive.")
	folios: list[str] = []
	# a savepoint, so a refused row undoes the rows before it even when the
	# caller keeps the transaction open (a request would roll back anyway)
	frappe.db.savepoint("split_payment")
	try:
		for row in payments:
			add_folio_payment(
				row["folio"], row["mode"], float(row["amount"]),
				reference=(row.get("reference") or "").strip() or None,
				pin=pin, kind=row.get("kind") or "Payment",
				currency=row.get("currency"),
				idempotency_key=row.get("idempotency_key"),
				card_network=row.get("card_network"),
				card_last4=row.get("card_last4"),
				overseas_card=cint(row.get("overseas_card")),
			)
			if row["folio"] not in folios:
				folios.append(row["folio"])
	except Exception:
		frappe.db.rollback(save_point="split_payment")
		raise
	return {"posted": len(payments), "folios": folios}


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def refund_folio_payment(folio: str, amount: float | None = None,
                         mode: str | None = None, reason: str = "",
                         pin: str | None = None,
                         reason_code: str | None = None,
                         supervisor_pin: str | None = None,
                         payment_row: str | None = None,
                         idempotency_key: str | None = None,
                         supervisor: str | None = None):
	"""Give money back on an open folio - a held security deposit at
	checkout, or an over-collected advance. Stored as a negative ledger
	row so every balance still sums exactly; a reason is mandatory.

	payment_row refunds against one payment line: mode defaults to that
	payment's mode (pass Cash to give cash back instead) and amount to what
	is left of it. A retry with the same idempotency_key returns the first
	refund instead of paying out twice. A Cash refund above the cashier's
	limit (Cashier.max_cash_refund) needs a supervisor: one signed in, or one
	who approves on the spot (supervisor + supervisor_pin)."""
	key = (idempotency_key or "").strip() or None
	if key:
		# serialize refunds on this folio so a double submit sees the first
		frappe.db.get_value("Folio", folio, "name", for_update=True)
		if _paid_with_key(key, folio=folio):
			return {"ok": True, "idempotent_replay": 1,
			        "balance": frappe.db.get_value("Folio", folio, "balance")}
	if payment_row:
		doc = frappe.get_doc("Folio", folio)
		pay = next((p for p in doc.payments if p.name == payment_row), None)
		if not pay or float(pay.amount or 0) <= 0:
			frappe.throw(_("That payment is not on this folio."))
		if pay.payment_kind == "Security Deposit":
			frappe.throw(_("A security deposit is refunded from the stay's "
			               "deposit (refund_deposit), not from the bill."))
		# an overseas card's surcharge stays while it stands: the bank keeps its fee
		from kamra.card_surcharge import standing
		from kamra.ledger import calc_digits, cent_tol, round_to
		d = calc_digits(doc.property)
		left = round_to(float(pay.amount) - standing(doc, payment_row) + sum(
			float(p.amount or 0) for p in doc.payments
			if p.get("refund_of") == payment_row), d)
		if left <= 0:
			frappe.throw(_("This payment is already refunded in full."))
		if amount in (None, ""):
			amount = left
		if float(amount) > left + cent_tol(0.005, d):
			from kamra.localization import money_text
			frappe.throw(_("Only {0} of this payment is left to refund.").format(
				money_text(doc.property, left)))
		mode = mode or ("Cash" if pay.mode == "Foreign Cash" else pay.mode)
	if amount in (None, "") or not mode:
		frappe.throw(_("Give the amount and the mode to refund."))
	return _refund_folio_payment(folio, amount, mode, reason, pin=pin,
	                             reason_code=reason_code,
	                             supervisor_pin=supervisor_pin,
	                             refund_of=payment_row, idempotency_key=key,
	                             supervisor=supervisor)


def _check_cash_refund_limit(property: str, amount: float,
                             supervisor: str | None, supervisor_pin) -> None:
	"""A Cash refund above the caller's limit (their Cashier record, else the
	property's max_cash_refund setting) needs a supervisor: the caller, or
	one who approves on the spot with their own PIN."""
	from kamra.ledger import calc_digits, cent_tol
	from kamra.authz import is_supervisor, verify_supervisor
	from kamra.cashier import _cashier_for_user
	from kamra.settings import get_setting
	cashier = _cashier_for_user(property)
	limit = flt(frappe.db.get_value("Cashier", cashier, "max_cash_refund")
	            if cashier else get_setting(property, "max_cash_refund"))
	# ponytail: 0 means no limit, like the other money limits in Settings
	if not limit or float(amount) <= limit + cent_tol(0.005, calc_digits(property)) or is_supervisor():
		return
	if not supervisor:
		from kamra.localization import money_text
		frappe.throw(_("SUPERVISOR_REQUIRED: a cash refund above {0} needs a "
		               "supervisor's approval.").format(money_text(property, limit)),
		             frappe.PermissionError)
	verify_supervisor(property, supervisor, supervisor_pin)


def _refund_folio_payment(folio: str, amount: float, mode: str, reason: str,
                          pin: str | None = None,
                          reason_code: str | None = None,
                          supervisor_pin: str | None = None,
                          ledger: str | None = None,
                          refund_of: str | None = None,
                          idempotency_key: str | None = None,
                          supervisor: str | None = None,
                          deposit_reservation: str | None = None):
	"""The one refund writer (folio row, till, ledger). Not whitelisted:
	ledger lets a security-deposit refund release the Deposit ledger -
	callers that pass it have already checked the deposit's balance.

	A pre-arrival Advance still sitting in Deposit is refunded there too
	(#343), not onto Guest, and Reservation.advance_paid is reduced."""
	from kamra.ledger import calc_digits, cent_tol
	if float(amount) <= 0:
		frappe.throw("Refund amount must be positive.")
	if not (reason or "").strip() and not reason_code:
		frappe.throw("A refund reason is required.")
	_pin_guard(folio, pin)
	doc = frappe.get_doc("Folio", folio)
	from kamra.localization import resolve_payment_mode
	mode, reason = resolve_payment_mode(doc.property, mode, reason)
	if doc.status == "Closed":
		frappe.throw("This folio is closed - refunds need a credit note "
		             "via allowance on a new folio.")
	from kamra.ledger import require_reason
	reason_text = require_reason(
		"Refund", reason_code, reason or "",
		supervisor_pin=supervisor_pin, property=doc.property)
	received = sum(float(p.amount or 0) for p in doc.payments
	               if float(p.amount or 0) > 0)
	refunded = -sum(float(p.amount or 0) for p in doc.payments
	                if float(p.amount or 0) < 0)
	if float(amount) > received - refunded:
		from kamra.localization import money_text
		frappe.throw(f"Only {money_text(doc.property, received - refunded)} was collected on "
		             "this folio - can't refund more than that.")
	# money goes back only when the guest is in credit; a guest who still
	# owes settles first. A security deposit release (ledger set) has its
	# own balance check in kamra.deposit.
	if not ledger and float(amount) > -float(doc.balance or 0) + cent_tol(
			0.005, calc_digits(doc.property)):
		from kamra.localization import money_text
		if float(doc.balance or 0) >= 0:
			frappe.throw(_("The guest owes {0} - nothing is due back to refund.").format(
				money_text(doc.property, doc.balance)))
		frappe.throw(_("Only {0} is due back to the guest - can't refund more than that.").format(
			money_text(doc.property, -float(doc.balance))))
	# a deposit moved here from a room is that room's, not this bill's to give back
	if not ledger:
		from kamra.deposit import kept_on
		kept = kept_on(doc.name)
		from kamra.checkout import group_bill_text
		from kamra.ledger import home_digits
		# half the smallest unit, so three-decimal currencies give nothing extra
		slack = 0.5 * 10 ** -max(home_digits(doc.property), 2)
		if kept and float(amount) > -float(doc.balance or 0) - kept + slack:
			frappe.throw(_("{0} held on this bill is a security deposit. Give it back "
			               "from that stay's deposit.").format(group_bill_text(doc.property, kept)))
	# a security deposit release (ledger set) gives back money held for
	# this stay; every other cash refund is capped per cashier
	if mode in ("Cash", "Foreign Cash") and not ledger:
		_check_cash_refund_limit(doc.property, amount, supervisor, supervisor_pin)
	# Pre-arrival advance: release Deposit liability, not Guest (#343)
	release_advance = False
	if not ledger:
		ledger = _prearrival_advance_refund_ledger(doc)
		release_advance = ledger == "Deposit"
	from kamra.business_date import get_business_date
	from kamra.cashier import record_cashier_txn, require_open_session
	bd = get_business_date(doc.property)
	from kamra.localization import default_currency, pack_for
	currency = (frappe.get_cached_value("Property", doc.property, "currency")
	            or default_currency(pack_for(doc.property)))
	# the caller's own till; None is an off-till payment (an agent identity
	# with no till, or a property without tills), counted by collections
	sess = require_open_session(doc.property)
	# a card refund keeps the card network (and last 4) of the payment it undoes, so the
	# by-network collections net out instead of showing Visa +100 and "Not recorded" -100
	card_network = card_last4 = None
	if mode == "Card":
		if refund_of:
			orig = next((p for p in doc.payments if p.name == refund_of), None)
			if orig and orig.mode == "Card":
				card_network, card_last4 = orig.get("card_network"), orig.get("card_last4")
		else:
			# a refund not tied to one payment line (the folio screen's Refund box): keep the
			# network when every card payment on the folio used the same one, otherwise leave it
			# unrecorded rather than guess
			cards = [p for p in doc.payments if p.mode == "Card" and float(p.amount or 0) > 0]
			nets = {p.get("card_network") for p in cards}
			if cards and len(nets) == 1 and None not in nets and "" not in nets:
				last = cards[-1]
				card_network = last.get("card_network")
				card_last4 = last.get("card_last4") if len({p.get("card_last4") for p in cards}) == 1 else None
	doc.append("payments", {
		"posting_date": bd,
		"payment_kind": "Refund",
		"mode": mode,
		"amount": -float(amount),
		"reference": str(reason_text)[:140],
		"card_network": card_network,
		"card_last4": card_last4,
		"currency": currency,
		"refund_of": refund_of,
		"idempotency_key": idempotency_key,
		"deposit_reservation": deposit_reservation,
	})
	# the folio row, the till and the ledger land together or not at all
	sp = "refund_" + frappe.generate_hash(length=8)
	frappe.db.savepoint(sp)
	from kamra.folio import _recalculate
	_recalculate(doc)
	doc.save()
	pay = doc.payments[-1]
	record_cashier_txn(
		doc.property, "Refund", mode, -float(amount),
		folio=doc.name, reference=str(reason_text)[:140], session=sess,
		card_network=card_network, card_last4=card_last4)
	from kamra.ledger import record_payment_ledger
	try:
		record_payment_ledger(doc, pay.as_dict(), session=sess, ledger=ledger)
	except frappe.QueryDeadlockError:
		raise  # the savepoint went with the whole transaction
	except Exception:
		frappe.db.rollback(save_point=sp)
		raise
	from kamra.webhooks import emit_payment
	emit_payment("folio.refunded", doc, pay)
	if ledger == "Deposit":  # a security deposit, or an advance still held
		emit_payment("deposit.refunded", doc, pay)
	if release_advance and doc.reservation:
		paid = float(frappe.db.get_value(
			"Reservation", doc.reservation, "advance_paid") or 0)
		frappe.db.set_value(
			"Reservation", doc.reservation, "advance_paid",
			max(0.0, round(paid - float(amount), calc_digits(doc.property))))
	if release_advance or ledger != "Deposit":  # not a security deposit
		_tell_pack_refunded(doc, pay, refund_of)
	if ledger != "Deposit":  # a deposit refund logs itself (kamra.deposit)
		from kamra.localization import money_text
		from kamra.savings import log_action
		log_action("folio_refund", "Folio", doc.name, doc.property,
		           rationale=f"Refund {money_text(doc.property, amount)} by {mode}: "
		                     f"{picked(reason_code, reason)}")
	elif release_advance:
		from kamra.localization import money_text
		from kamra.savings import log_action
		log_action("folio_refund", "Folio", doc.name, doc.property,
		           rationale=f"Advance refund {money_text(doc.property, amount)} "
		                     f"by {mode}: {picked(reason_code, reason)}")
	return {"ok": True, "balance": doc.balance, "refund": pay.name}


def _prearrival_advance_refund_ledger(doc) -> str | None:
	"""Deposit when a pre-arrival Advance is still held there; else None
	(record_payment_ledger defaults Refund → Guest)."""
	if not doc.reservation:
		return None
	status = frappe.db.get_value("Reservation", doc.reservation, "status")
	if status not in ("Confirmed", "Held", "Pending Payment", "Waitlist"):
		return None
	held = float(frappe.db.sql(
		"""SELECT COALESCE(SUM(credit - debit), 0)
		   FROM `tabFolio Ledger Entry`
		   WHERE folio = %s AND ledger = 'Deposit'""",
		(doc.name,))[0][0] or 0)
	return "Deposit" if held > 0 else None


# money a gateway captured goes back through the gateway (a refund); money
# moved from a company account is reversed on that account
_UNVOIDABLE_MODES = {"Payment Link": "It was captured online by the payment gateway",
                     "Company Credit": "It moved the bill to a company account"}


def _approve_payment_void(property: str, supervisor: str | None, pin) -> str:
	"""Who approves a void: a supervisor signed in (their own PIN where the
	property asks for PINs), or one who approves on the spot with their user
	and PIN - the POS refund rule (pos_refunds._approve) with the folio's
	approve right. Never an AI agent."""
	from kamra.authz import APPROVE, is_supervisor, verify_supervisor
	from kamra.credit import _is_agent
	from kamra.pos_refunds import _asks_pins
	if _is_agent():
		frappe.throw(_("An AI agent can never void a payment."), frappe.PermissionError)
	user = frappe.session.user
	if (supervisor or "").strip() in ("", user) and is_supervisor(user):
		if not _asks_pins(property):
			return user
		supervisor = user
	return verify_supervisor(property, supervisor, pin, APPROVE)


@frappe.whitelist()
@require_perm("Folio", "bill")
def payment_void_approvers(folio: str):
	"""What the Void payment box asks for: whether the signed-in user approves
	for themselves, and the supervisors who can approve on the spot."""
	from kamra.authz import APPROVE, is_supervisor, supervisors_for
	from kamra.credit import _is_agent
	from kamra.pos_refunds import _asks_pins
	prop = frappe.db.get_value("Folio", folio, "property")
	assert_property_access(prop)
	return {"can_approve": not _is_agent() and is_supervisor(),
	        "pin_required": _asks_pins(prop),
	        "has_pin": bool(frappe.db.exists(
	            "Cashier PIN", {"name": frappe.session.user, "must_reset": 0})),
	        "approvers": supervisors_for(prop, APPROVE)}


def _tell_pack_refunded(doc, row, refund_of: str | None) -> None:
	"""Money went back on an open folio: a country that invoiced it when it
	came in has a credit note to issue."""
	from kamra import localization as loc
	loc.emit_fiscal_event(
		loc.pack_for(doc.property), "payment_refunded", "Folio", doc.name,
		property=doc.property, reference=row.name, department="Front Office",
		amount=-float(row.amount), mode=row.mode, refund_of=refund_of,
		reason=row.reference)


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def void_folio_payment(folio: str, payment_row: str, reason: str = "",
                       pin: str | None = None, supervisor: str | None = None,
                       supervisor_pin: str | None = None):
	"""Take back a payment posted in error (wrong folio, wrong amount, typed
	twice) on the business day it was posted. The payment line stays and a
	line of the opposite sign follows it (same kind and mode, linked through
	refund_of, reference "VOID: reason"), so the folio, the till and the
	ledger net to zero. A supervisor approves; the reason is required and
	logged. After night audit, or for money a gateway captured, refund it."""
	from kamra.ledger import calc_digits, cent_tol
	from kamra.business_date import get_business_date
	from kamra.localization import money_text
	why = (reason or "").strip()
	if not why:
		frappe.throw(_("A void needs a reason - it goes on the record."))
	_pin_guard(folio, pin)
	frappe.db.get_value("Folio", folio, "name", for_update=True)
	doc = frappe.get_doc("Folio", folio)
	if doc.status == "Closed":
		frappe.throw(_("This folio is settled - refund the payment instead."))
	pay = next((p for p in doc.payments if p.name == payment_row), None)
	if not pay or float(pay.amount or 0) <= 0 or pay.payment_kind == "Refund":
		frappe.throw(_("That payment is not on this folio."))
	if pay.payment_kind == "Security Deposit":
		frappe.throw(_("A security deposit is given back from the stay's deposit, not voided."))
	if pay.mode in _UNVOIDABLE_MODES:
		frappe.throw(_("{0} - it can't be voided. Refund it instead.").format(
			_(_UNVOIDABLE_MODES[pay.mode])))
	if any(p.get("refund_of") == pay.name for p in doc.payments):
		frappe.throw(_("This payment was already voided or partly refunded. Refund what is left."))
	bd = get_business_date(doc.property)
	if str(pay.posting_date) != str(bd):
		frappe.throw(_("Night audit has closed the day this payment was posted "
		               "({0}). Refund it instead.").format(pay.posting_date))
	approver = _approve_payment_void(doc.property, supervisor, supervisor_pin)
	amount = float(pay.amount)
	from kamra.ledger import _advance_held
	# an advance still held as a deposit comes out of Deposit; one already
	# applied to the stay (checked in) comes out of the guest's ledger
	ledger = "Deposit" if pay.payment_kind == "Advance" and \
		_advance_held(doc.name, pay.name) >= amount - cent_tol(
			0.005, calc_digits(doc.property)) else "Guest"
	from kamra.cashier import record_cashier_txn, require_open_session
	# the caller's own till; None is an off-till payment (an agent identity
	# with no till, or a property without tills), counted by collections
	sess = require_open_session(doc.property)
	ref = f"VOID: {why}"[:140]
	doc.append("payments", {
		"posting_date": bd,
		"payment_kind": pay.payment_kind,
		"mode": pay.mode,
		"amount": -amount,
		"reference": ref,
		"card_network": pay.get("card_network"),
		"card_last4": pay.get("card_last4"),
		"currency": pay.get("currency"),
		"fx_amount": -float(pay.get("fx_amount") or 0) or None,
		"exchange_rate": pay.get("exchange_rate"),
		"refund_of": pay.name,
	})
	from kamra.folio import _recalculate
	_recalculate(doc)
	doc.save()
	row = doc.payments[-1]
	record_cashier_txn(
		doc.property, "Payment", pay.mode, -amount, folio=doc.name,
		reference=ref, session=sess,
		card_network=pay.get("card_network"), card_last4=pay.get("card_last4"))
	from kamra.ledger import record_payment_ledger
	record_payment_ledger(doc, row.as_dict(), session=sess, ledger=ledger)
	if pay.payment_kind == "Advance" and doc.reservation and ledger == "Deposit":
		paid = float(frappe.db.get_value("Reservation", doc.reservation, "advance_paid") or 0)
		frappe.db.set_value("Reservation", doc.reservation, "advance_paid",
		                    max(0.0, round(paid - amount, calc_digits(doc.property))))
	_tell_pack_refunded(doc, row, pay.name)
	# an overseas card's surcharge goes with its payment
	from kamra.card_surcharge import void_with_payment
	if void_with_payment(doc.name, pay.name, why):
		doc.reload()
	from kamra.savings import log_action
	log_action("void_payment", "Folio", doc.name, doc.property,
	           rationale=f"Voided {pay.payment_kind} {money_text(doc.property, amount)} "
	                     f"by {pay.mode} ({pay.name}): {why[:500]}",
	           approver=approver)
	return {"ok": True, "balance": doc.balance, "void": row.name, "approved_by": approver}


def _check_actual_times(res, updates: dict) -> bool:
	"""Refuse a corrected arrival/departure that could not have happened.
	True when the arrival is earlier than the Check-in press: allowed only
	with a reason and the cashier PIN (set_actual_times asks for both)."""
	from datetime import timedelta

	def shown(dt) -> str:
		return get_datetime(dt).strftime("%Y-%m-%d %H:%M")

	# the edit box works in minutes: allow the minute Check-in was pressed
	# and the current minute
	now = now_datetime().replace(second=0, microsecond=0) + timedelta(minutes=1)
	arrival = updates.get("actual_check_in")
	early = False
	if arrival:
		if res.status not in ("Checked In", "Checked Out"):
			frappe.throw(_("The arrival time can only be corrected after check-in."))
		if arrival >= now:
			frappe.throw(_("The arrival time can't be in the future."))
		pressed = res.checked_in_at
		early = bool(pressed) and arrival < get_datetime(pressed).replace(second=0, microsecond=0)
		earliest = get_datetime(add_days(res.check_in_date, -1))
		if early and arrival < earliest:
			frappe.throw(_("The arrival time can't be before {0}, the day before the booked arrival.")
			             .format(shown(earliest)))
	departure = updates.get("actual_check_out")
	if departure:
		if res.status != "Checked Out":
			frappe.throw(_("The departure time can only be corrected after checkout."))
		if departure >= now:
			frappe.throw(_("The departure time can't be in the future."))
		start = arrival or res.actual_check_in
		if start and departure < get_datetime(start):
			frappe.throw(_("The departure time can't be earlier than the arrival ({0}).")
			             .format(shown(start)))
	elif arrival and res.actual_check_out and arrival > get_datetime(res.actual_check_out):
		frappe.throw(_("The arrival time can't be later than the departure ({0}).")
		             .format(shown(res.actual_check_out)))
	return early


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def set_actual_times(reservation: str, actual_check_in: str | None = None,
                     actual_check_out: str | None = None,
                     reason: str | None = None, pin: str | None = None):
	"""Correct the recorded arrival/departure moments - early check-ins
	and late checkouts should show what actually happened, not just when
	the button was pressed. Early/late charges stay explicit folio lines.

	Guarded: arrival only on a stay that has checked in and never in the
	future. An arrival earlier than the moment Check-in was pressed (the
	guest came at 09:00, the desk pressed Check-in at 12:15) needs a
	written `reason` and the cashier PIN (`pin`, where the property asks
	for one), and still can't be before the day before the booked arrival;
	the reason goes to the action log. Departure only after checkout, not
	in the future, and its only lower bound is the arrival: there is no
	"Check-out pressed" floor, by design, since a late press never hides
	an earlier departure the way a late Check-in hides an early arrival.
	Day-use hours are billed from the booked time, so neither moves the bill."""
	from frappe.utils import get_datetime
	updates = {}
	if actual_check_in:
		updates["actual_check_in"] = get_datetime(actual_check_in)
	if actual_check_out:
		updates["actual_check_out"] = get_datetime(actual_check_out)
	if not updates:
		frappe.throw("Nothing to update.")
	res = frappe.db.get_value(
		"Reservation", reservation,
		["property", "guest_name", "status", "checked_in_at", "check_in_date",
		 "actual_check_in", "actual_check_out"], as_dict=True)
	if not res:
		frappe.throw(_("Reservation {0} not found.").format(reservation),
		             frappe.DoesNotExistError)
	assert_property_access(res.property)
	reason = (reason or "").strip()
	if _check_actual_times(res, updates):
		if not reason:
			frappe.throw(_("The arrival is earlier than the check-in ({0}): say why.")
			             .format(get_datetime(res.checked_in_at).strftime("%Y-%m-%d %H:%M")))
		from kamra.authz import require_cashier_pin
		# whatever the property's PIN setting: backdating needs a named person
		require_cashier_pin(res.property, pin, always=True)
	frappe.db.set_value("Reservation", reservation, updates)
	from kamra.savings import log_action
	log_action("set_actual_times", "Reservation", reservation, res.property,
	           rationale=(f"Actual times corrected for {res.guest_name}: "
	                      + ", ".join(f"{k}={v}" for k, v in updates.items())
	                      + noted(reason, "Earlier than the check-in")))
	return {"ok": True, **{k: str(v) for k, v in updates.items()}}


_FNB_WORDS = ("food", "dinner", "lunch", "breakfast", "meal", "restaurant",
              "f&b", "fnb", "beverage", "snack", "room service", "cafe",
              "kitchen", "buffet", "minibar", "mini bar")


def _check_charge_amount_and_tax(property: str, amount, gst_rate):
	"""A posted charge is a positive amount taxed at one of the country
	pack's rates. Reductions go through allowances and voids, not through a
	minus charge, and an unknown rate would put made-up tax on the bill."""
	try:
		amount = float(amount)
	except (TypeError, ValueError):
		frappe.throw("Charge amount must be a number.")
	if not math.isfinite(amount):
		frappe.throw("Charge amount must be a number.")
	if not amount > 0:
		frappe.throw("Charge amount must be more than zero. To reduce a "
		             "bill, post an allowance or void the charge.")
	from kamra.localization import pack_for
	allowed = [float(r) for r in pack_for(property).tax_rate_options(property)]
	if float(gst_rate or 0) not in allowed:
		frappe.throw("Tax rate {0}% is not allowed. Use one of: {1}.".format(
			f"{float(gst_rate or 0):g}",
			", ".join(f"{r:g}" for r in allowed)))


def _resolve_charge_gst(property: str, charge_type: str, description: str,
                        is_alcohol: int, provided: float) -> float:
	"""The tax rate a charge actually carries, decided server-side so a caller
	(human or agent) cannot mis-tax it. Food & beverage uses the F&B rate from
	the localization pack; alcohol its own rate; a taxi with no rate the
	services rate; otherwise the given rate."""
	text = f"{charge_type} {description}".lower()
	if is_alcohol:
		return float(provided) if provided else 18.0
	if any(w in text for w in _FNB_WORDS):
		from kamra.folio import _fnb_gst
		return float(_fnb_gst(property))
	# a taxi is a taxable guest service: the desk form sends no rate
	if charge_type == "Taxi" and not provided:
		from kamra.localization import pack_for, services_tax_rate
		return services_tax_rate(pack_for(property), property)
	return float(provided or 0)


@frappe.whitelist()
@require_perm("Folio", "bill")
def void_folio_charge(folio: str, charge_row: str, reason: str = "",
                      pin: str | None = None,
                      reason_code: str | None = None,
                      supervisor_pin: str | None = None):
	"""Remove a wrong charge line from an open folio (the bill-correction
	path): the line stays and a signed reversal line with the reason and
	user follows it (folio.void_charge). PIN-guarded like other money
	actions for humans; agents are accountable through the action log."""
	_pin_guard(folio, pin)
	prop = frappe.db.get_value("Folio", folio, "property")
	from kamra.ledger import require_reason
	reason_text = require_reason(
		"Void", reason_code, reason or "",
		supervisor_pin=supervisor_pin, property=prop)
	from kamra.folio import void_charge
	# the bill's line keeps the picked reason; what was typed beside it is
	# for staff, so it goes to the activity log
	more = {"log_reason": picked(reason_code, reason)} if reason_code else {}
	return void_charge(folio, charge_row, str(reason_text), **more)


# lines a correction may not touch: a room night and its levy change through
# the stay's rate (Kamra posts the rate adjustment), the rest are adjustments
_UNCORRECTABLE = ("Room", "Room Levy", "Rate Adjustment", "Allowance",
                  "Discount", "Opening Balance", "Card Surcharge")


@frappe.whitelist(methods=["POST"])
@require_roles("Finance", "Front Desk", "Kamra Agent")
def correct_folio_charge(folio: str, charge_row: str, reason: str = "",
                         amount: float | None = None,
                         gst_rate: float | None = None,
                         charge_type: str | None = None,
                         description: str | None = None,
                         pin: str | None = None,
                         reason_code: str | None = None,
                         supervisor_pin: str | None = None,
                         idempotency_key: str | None = None):
	"""Correct a posted line on an open folio without editing it: a reversal
	of the original and a repost with the right amount, tax rate or charge
	type, both linked to the original (corrects_row). Same roles, PIN and
	Void reason codes as void_folio_charge. A retry with the same
	idempotency_key returns the first correction."""
	key = (idempotency_key or "").strip() or None
	frappe.db.get_value("Folio", folio, "name", for_update=True)
	doc = frappe.get_doc("Folio", folio)
	from kamra.ledger import calc_digits
	digits = calc_digits(doc.property)
	if key:
		done = [c for c in doc.charges if c.get("idempotency_key") == key]
		if done:
			if done[0].corrects_row != charge_row:
				frappe.throw(_("This idempotency_key was already used for "
				               "another correction."))
			return {"ok": True, "idempotent_replay": 1, "folio": doc.name,
			        "reversal": done[0].name, "repost": done[-1].name,
			        "balance": doc.balance}
	_pin_guard(folio, pin)
	if doc.status == "Closed":
		frappe.throw(_("This folio is settled - issue a credit note, or "
		               "cancel the invoice first."))
	orig = next((c for c in doc.charges if c.name == charge_row), None)
	if not orig:
		frappe.throw(_("That charge line is not on this folio."))
	if orig.corrects_row:
		frappe.throw(_("This line is itself a correction. Correct the "
		               "reposted line instead."))
	if any(c.corrects_row == orig.name for c in doc.charges):
		frappe.throw(_("This line was already corrected. Correct the "
		               "reposted line instead."))
	if orig.charge_type in _UNCORRECTABLE or float(orig.amount or 0) <= 0:
		frappe.throw(_("A {0} line can't be corrected here. Room nights change "
		               "through the stay's rate; reverse an allowance or "
		               "discount with a charge.").format(_(orig.charge_type)))
	from kamra.ledger import _original_charge_entry, record_charge_ledger, require_reason
	reason_text = str(require_reason(
		"Void", reason_code, reason or "",
		supervisor_pin=supervisor_pin, property=doc.property))
	new_type = charge_type or orig.charge_type
	new_desc = (description or "").strip() or orig.description
	new_amount = float(orig.amount) if amount in (None, "") else float(amount)
	_refuse_opening_balance(new_type)
	if new_type in _UNCORRECTABLE:
		frappe.throw(_("A correction can't repost as {0}.").format(_(new_type)))
	is_alcohol = int(orig.is_alcohol or 0)
	if is_alcohol and doc.folio_type in ("Company", "Group"):
		frappe.throw(_("Alcohol cannot be billed to a company folio."))
	rate_in = float(orig.gst_rate or 0) if gst_rate in (None, "") else float(gst_rate)
	# a line split across rates stays split unless its type or tax is changed
	from kamra.tax_split import effective_rate, line_split
	parts = line_split({"tax_split": orig.get("tax_split")})
	split = orig.tax_split if parts and new_type == orig.charge_type \
		and abs(rate_in - float(orig.gst_rate or 0)) < 0.001 else None
	_check_charge_amount_and_tax(doc.property, new_amount,
	                             float(parts[0]["rate"]) if split else rate_in)
	new_rate = float(effective_rate(parts)) if split else _resolve_charge_gst(
		doc.property, new_type, new_desc, is_alcohol, rate_in)
	if (new_type, new_desc, round(new_amount, digits), round(new_rate, 6)) == (
			orig.charge_type, orig.description, round(float(orig.amount), digits),
			round(float(orig.gst_rate or 0), 6)):
		frappe.throw(_("Nothing to correct: the line already has these values."))
	# an extra's levy follows a changed amount, tax or type, not a rewording
	levies = []
	if (new_type, round(new_amount, 6), round(new_rate, 6)) != (
			orig.charge_type, round(float(orig.amount), 6), round(float(orig.gst_rate or 0), 6)):
		from kamra.folio import levy_partners
		levies = levy_partners(doc, orig)
	from kamra.business_date import get_business_date
	bd = get_business_date(doc.property)
	# the key moves to the replacement: the replaced line and its reversal
	# bill nothing, so they must not take a levy with them any more
	link = orig.get("levy_link")
	orig.levy_link = None
	common = {"posting_date": bd, "stay_date": orig.stay_date,
	          "reservation": orig.reservation, "is_alcohol": is_alcohol,
	          "corrects_row": orig.name, "idempotency_key": key, "qty": 1}
	# the reversal books back at the codes the original was posted with
	doc.append("charges", {
		**common, "charge_type": orig.charge_type,
		"transaction_code": orig.transaction_code, "gl_code": orig.gl_code,
		"description": f"Reversal: {orig.description}"[:140],
		"rate": -float(orig.amount), "amount": -float(orig.amount),
		"gst_rate": float(orig.gst_rate or 0), "tax_split": orig.get("tax_split"),
	})
	doc.append("charges", {
		**common, "charge_type": new_type, "description": new_desc,
		"rate": new_amount, "amount": new_amount, "gst_rate": new_rate,
		"tax_split": split,
		"levy_link": link,
	})
	from kamra.folio import _recalculate
	_recalculate(doc)
	doc.save(ignore_permissions=True)
	rev, rep = doc.charges[-2], doc.charges[-1]
	first = _original_charge_entry(doc.name, orig.name)
	record_charge_ledger(doc, rev.as_dict(), reversal_of=first.name if first else None)
	record_charge_ledger(doc, rep.as_dict())
	if levies:
		from kamra.folio import repost_levy, void_charge
		for levy in levies:
			void_charge(doc.name, levy.name, reason_text[:100], record=False)
			repost_levy(doc.name, levy, orig, rep)
		doc.reload()
	from kamra.webhooks import emit_folio_posted
	emit_folio_posted(doc, rev)
	emit_folio_posted(doc, rep)
	from kamra.localization import money_text
	from kamra.savings import log_action
	log_action("correct_charge", "Folio", doc.name, doc.property,
	           rationale=f"Corrected {orig.charge_type} {orig.description} "
	                     f"{money_text(doc.property, orig.amount)} to {new_type} "
	                     f"{money_text(doc.property, new_amount)} at {new_rate:g}%: "
	                     f"{picked(reason_code, reason)}",
	           before_snapshot={"row": orig.name, "charge_type": orig.charge_type,
	                            "amount": orig.amount, "gst_rate": orig.gst_rate},
	           after_snapshot={"reversal": rev.name, "repost": rep.name})
	return {"ok": True, "folio": doc.name, "reversal": rev.name,
	        "repost": rep.name, "balance": doc.balance}


@frappe.whitelist()
@require_perm("Folio", "bill")
def post_stay_charge(reservation: str, charge_type: str, description: str,
                     amount: float, gst_rate: float = 0, is_alcohol: int = 0,
                     levy: int | None = None):
	"""Post a charge to a stay letting the billing rules pick the folio -
	corporate room/meals land on the Company folio, alcohol and anything
	unruled lands on the guest. The agent-facing way to post charges."""
	res = frappe.get_doc("Reservation", reservation)
	if res.status not in ("Confirmed", "Checked In", "Checked Out"):
		frappe.throw("Reservation is not active.")
	from kamra.folio import target_folio
	is_alcohol = 1 if int(is_alcohol or 0) else 0
	_refuse_discount_charge(charge_type)
	from kamra.card_surcharge import refuse_by_hand
	refuse_by_hand(charge_type)
	# check what the caller sent, not the rate the hotel picks below
	_check_charge_amount_and_tax(res.property, amount, gst_rate)
	# GST is decided by the hotel's tax rules, not by the caller's guess:
	# food & beverage carries the F&B rate (5% in India), not 12/18.
	gst_rate = _resolve_charge_gst(res.property, charge_type, description,
	                               is_alcohol, gst_rate)
	folio_name = target_folio(res, charge_type, is_alcohol)
	out = _post_folio_charge(folio_name, charge_type, description, amount,
	                         gst_rate, is_alcohol=is_alcohol,
	                         reservation=res.name,
	                         levy=None if levy is None else cint(levy))
	return {"folio": folio_name, "folio_type": out.get("folio_type"),
	        "balance": out.get("balance")}


@frappe.whitelist()
@require_perm("Folio", "bill")
def set_billing_rules(company: str, rules):
	"""Replace a company's billing rules. rules = [{charge_type, pay_by}]."""
	if isinstance(rules, str):
		rules = frappe.parse_json(rules)
	doc = frappe.get_doc("Corporate Account", company)
	doc.set("billing_rules", [])
	for r in rules or []:
		doc.append("billing_rules", {
			"charge_type": r.get("charge_type"),
			"pay_by": r.get("pay_by") or "Company",
		})
	doc.save()
	return {"company": company, "rules": len(doc.billing_rules)}


@frappe.whitelist()
@require_perm("Folio", "bill")
def get_billing_rules(company: str):
	doc = frappe.get_doc("Corporate Account", company)
	return [{"charge_type": r.charge_type, "pay_by": r.pay_by}
	        for r in (doc.get("billing_rules") or [])]


@frappe.whitelist()
@require_perm("Folio", "bill")
def company_billing_default(company: str, property: str | None = None):
	"""What this company pays when it has no billing rules: the property's
	`default_company_billing` for a credit company, nothing otherwise.
	`charge_types` is None when every charge type (except liquor) is covered."""
	from kamra.folio import COMPANY_BILLING_DEFAULTS, default_company_billing
	if property:
		from kamra.crs import assert_property_access
		assert_property_access(property)
	doc = frappe.get_doc("Corporate Account", company)
	has_rules = bool(doc.get("billing_rules"))
	label = default_company_billing(property)
	covered = COMPANY_BILLING_DEFAULTS[label]
	return {
		"company": company,
		"credit_allowed": bool(doc.credit_allowed),
		"has_rules": has_rules,
		"default": label,
		"charge_types": None if covered is None else sorted(covered),
		"applies": bool(doc.credit_allowed) and not has_rules,
	}


def split_names(names) -> list[str]:
	"""Names from a list, or one string separated by ; , or new lines."""
	if isinstance(names, str):
		import re
		names = re.split(r"[;,\n]", names)
	out = []
	for n in names or []:
		n = (n or "").strip()[:140]
		if n and n.lower() not in {x.lower() for x in out}:
			out.append(n)
	return out


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def add_occupant_names(reservation: str, names):
	"""Add the other people staying to the stay's occupant register by name
	(at booking, before anyone's ID is seen). Names already on the register
	are left as they are; age and ID are filled at check-in."""
	doc = frappe.get_doc("Reservation", reservation)
	have = {(o.full_name or "").strip().lower() for o in doc.get("occupants") or []}
	have.add((doc.guest_name or "").strip().lower())
	added = []
	for n in split_names(names)[:20]:
		if n.lower() not in have:
			doc.append("occupants", {"full_name": n})
			have.add(n.lower())
			added.append(n)
	if added:
		doc.save()
		log_row("guest_list_changed", "Reservation", doc.name, doc.property, f"Added {', '.join(added)}")
	return {"reservation": reservation, "added": len(added)}


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def update_occupants(reservation: str, occupants):
	"""Replace the stay's occupant register.
	occupants = [{full_name, age, gender, nationality, id_type, id_number, phone,
	              arrived_at, left_at}]
	Guests sharing a room can arrive and leave at different times: see
	_occupant_times for how arrived_at / left_at are kept.
	A child keeps name and age only: no phone, and ID details only where the
	country's register needs them (see localization.minor_id_kept)."""
	if isinstance(occupants, str):
		occupants = frappe.parse_json(occupants)
	doc = frappe.get_doc("Reservation", reservation)
	from kamra.localization import is_minor, minor_id_kept, pack_for, store_id_number, validate_id_type
	pack = pack_for(doc.property)
	# scans survive edits even when the client sends stale rows: carry the
	# stored id_file for any row that comes back without one
	existing_scans = {o.name: o.get("id_file")
	                  for o in (doc.get("occupants") or [])}
	existing_types = {o.name: o.get("id_type")
	                  for o in (doc.get("occupants") or [])}
	stated_ages = {o.name: o.get("guest_stated_age")
	               for o in (doc.get("occupants") or [])}
	existing_photos = {o.name: o.get("photo")
	                   for o in (doc.get("occupants") or [])}
	carried = ("full_name", "age", "gender", "nationality", "id_type", "id_number", "phone",
	           "date_of_birth", "address_line", "city", "postcode", "country", "signature",
	           "visa_type", "visa_number")
	existing_rows = {o.name: {k: o.get(k) for k in carried}
	                 for o in (doc.get("occupants") or [])}
	# who arrived (or left) when: kept for rows the client sends back without
	# it; a guest added to a stay already in house arrived now
	existing_times = {o.name: (o.get("arrived_at"), o.get("left_at"))
	                  for o in (doc.get("occupants") or [])}
	# a client that replaces the list without row ids (an agent) still
	# keeps each guest's times: match by name
	times_by_name = {(o.full_name or "").strip().casefold(): existing_times[o.name]
	                 for o in (doc.get("occupants") or [])}
	# and so does the mark of a row the guest listed in online check-in
	listed_online = {o.name: o.get("from_precheckin") for o in (doc.get("occupants") or [])}
	online_by_name = {(o.full_name or "").strip().casefold(): o.get("from_precheckin")
	                  for o in (doc.get("occupants") or [])}
	in_house_now = now_datetime().replace(microsecond=0) \
		if doc.status == "Checked In" else None
	names_before = [o.full_name for o in doc.get("occupants") or []]
	doc.set("occupants", [])
	stale_scans, minors_trimmed = [], 0
	for o in occupants or []:
		# a saved row keeps what the client left out, and the stored ID
		# number when the client only has the masked one (check-in shows it so)
		prev = existing_rows.get(o.get("row")) or {}
		o = {**prev, **{k: v for k, v in o.items() if v is not None}}
		stored = store_id_number(pack, o.get("id_type"), o.get("id_number"))
		if stored is not None:
			o["id_number"] = stored
		elif "•" in str(o.get("id_number") or ""):
			if not prev:
				# a masked number for a row that is gone: saving it would wipe the ID
				frappe.throw(_("The guest list changed since you opened it. Reload and save again."))
			o["id_number"] = prev.get("id_number") or ""
		if not (o.get("full_name") or "").strip():
			continue
		# blank until someone says: never the property's own country (#1056)
		nationality = o.get("nationality") or ""
		row = {
			"full_name": o["full_name"].strip(),
			"age": o.get("age") or None,
			"gender": o.get("gender") or "",
			"nationality": nationality,
			"id_type": o.get("id_type") or "",
			"id_number": (o.get("id_number") or "").strip(),
			"phone": o.get("phone") or "",
			"date_of_birth": o.get("date_of_birth") or None,
			**{k: o.get(k) or "" for k in ("address_line", "city", "postcode", "country")},
			# written on the foreign guest form only, never by this list
			"visa_type": prev.get("visa_type") or "", "visa_number": prev.get("visa_number") or "",
			# signed by the guest online: the desk never writes it
			"signature": prev.get("signature") or None,
			# an uploaded ID survives a register edit
			"id_file": o.get("id_file")
			           or existing_scans.get(o.get("row")) or None,
			"guest_stated_age": stated_ages.get(o.get("row")) or None,
			"photo": existing_photos.get(o.get("row")) or None,
			"from_precheckin": listed_online[o["row"]] if o.get("row") in listed_online
			                   else online_by_name.get(o["full_name"].strip().casefold()) or 0,
		}
		row.update(_occupant_times(
			o, existing_times.get(o.get("row"))
			or times_by_name.get(row["full_name"].casefold()), in_house_now))
		if is_minor(pack, row["age"]):
			# a child's phone is never needed; ID only where the register asks
			trim = {"phone": ""} if minor_id_kept(pack, nationality) else \
			       {"phone": "", "id_type": "", "id_number": "", "id_file": None,
			        "visa_type": "", "visa_number": ""}
			if any(row[k] for k in trim):
				minors_trimmed += 1
				if row["id_file"] and "id_file" in trim:
					stale_scans.append(row["id_file"])
			row.update(trim)
		if row["id_type"] and row["id_type"] != existing_types.get(o.get("row")):
			validate_id_type(doc.property, row["id_type"])
		doc.append("occupants", row)
	doc.save()
	names = [o.full_name for o in doc.occupants]
	bits = [f"added {n}" for n in names if n not in names_before] \
		+ [f"removed {n}" for n in names_before if n not in names]
	log_row("guest_list_changed", "Reservation", doc.name, doc.property,
	        ", ".join(bits) or "Details of the guests in the room updated")
	# a row taken off the register takes its ID scan and photo with it
	kept = {o.get("id_file") for o in doc.occupants} | {o.get("photo") for o in doc.occupants}
	stale_scans += [url for url in list(existing_scans.values()) + list(existing_photos.values())
	                if url and url not in kept]
	if stale_scans:
		from kamra.privacy import _delete_files
		for url in set(stale_scans):
			_delete_files("Reservation", reservation, url=url)
	return {"reservation": reservation, "occupants": len(doc.occupants),
	        "minors_trimmed": minors_trimmed,
	        "rows": [
	            {"row": o.name, "full_name": o.full_name, "age": o.age or None,
	             "gender": o.gender, "nationality": o.nationality,
	             "id_type": o.id_type, "id_number": o.id_number,
	             "phone": o.phone, "id_file": o.get("id_file"),
	             "photo": o.get("photo"),
	             "arrived_at": _dt(o.get("arrived_at")),
	             "left_at": _dt(o.get("left_at"))}
	            for o in doc.occupants]}


def _dt(v) -> str | None:
	return str(v)[:19] if v else None


def _occupant_times(o: dict, existing, in_house_now) -> dict:
	"""arrived_at / left_at for one register row. A value the client sends
	wins (the desk's "arrived now", or a corrected time; an empty one clears
	it); a row sent back without the key keeps what it had; a new row on a
	stay already in house arrived now."""
	had_in, had_out = existing or (None, None)
	out = {}
	for key, had in (("arrived_at", had_in), ("left_at", had_out)):
		out[key] = (get_datetime(o[key]) if o.get(key) else None) if key in o else had
	if out["arrived_at"] is None and existing is None:
		out["arrived_at"] = in_house_now
	if out["arrived_at"] and out["left_at"] and out["left_at"] < out["arrived_at"]:
		frappe.throw(_("{0} cannot leave before they arrived.").format(
			o.get("full_name") or _("A guest")))
	return out


@frappe.whitelist()
@require_perm("Folio", "bill")
def split_folio(reservation: str, folio_type: str = "Extra"):
	from kamra.folio import split_folio as _split
	had = set(frappe.get_all("Folio", {"reservation": reservation}, pluck="name"))
	folio = _split(reservation, folio_type)
	if folio not in had:  # an empty one already open is handed back
		log_row("folio_opened", "Folio", folio, None, f"{folio_type} bill opened for {reservation}")
	return {"folio": folio}


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def delete_folio(folio: str):
	"""Remove an empty split/extra folio created by mistake.

	Guards: never the primary Guest folio, and only when it carries no
	charges and no payments - money is never dropped this way.
	"""
	doc = frappe.get_doc("Folio", folio)
	if doc.folio_type == "Guest":
		frappe.throw("The primary guest folio can't be deleted.")
	if doc.get("charges") or doc.get("payments"):
		frappe.throw(
			"This folio has charges or payments - move them to another folio first."
		)
	if doc.docstatus == 1:
		doc.cancel()
	frappe.delete_doc("Folio", folio, ignore_permissions=True, force=True)
	# on the booking: the bill is gone
	log_row("folio_deleted", *(("Reservation", doc.reservation) if doc.reservation else (None, None)),
	        doc.property, f"Empty {doc.folio_type} bill {folio} deleted")
	return {"deleted": folio}


@frappe.whitelist()
@require_perm("Folio", "bill")
def transfer_folio_charge(from_folio: str, charge_row: str, to_folio: str):
	from kamra.folio import transfer_charge
	transfer_charge(from_folio, charge_row, to_folio)
	from kamra.savings import log_action
	log_action("transfer_charge", "Folio", to_folio,
	           rationale=f"Moved charge {charge_row} {from_folio} → {to_folio}")
	return {"ok": True}


@frappe.whitelist()
@require_perm("Folio", "bill")
def transfer_folio_charges(from_folio: str, charge_rows=None, to_folio: str | None = None,
                           to_company: int = 0, to_reservation: str | None = None,
                           reason: str | None = None,
                           idempotency_key: str | None = None,
                           payment_rows=None, pin: str | None = None):
	"""Move charge lines and payments off one open folio, ledger and all. Give
	one target: to_folio (another folio of the same stay or group), to_company=1
	(the stay's Company folio, opened if needed) or to_reservation (the open
	Guest folio of another in-house stay here; Finance or Hotel Admin, with a
	reason; charge lines only). payment_rows are Folio Payment row names; each
	takes with it the rows that belong to it, like its refunds. All move or
	none. A retry with the same idempotency_key returns the first move."""
	charge_rows, payment_rows = (
		list(dict.fromkeys((frappe.parse_json(v) if isinstance(v, str) else v) or []))
		for v in (charge_rows, payment_rows))
	if not charge_rows and not payment_rows:
		frappe.throw(_("Pick the charges to move."))
	if payment_rows:
		from kamra.credit import _is_agent
		if _is_agent():
			frappe.throw(_("An AI agent can't move payments. Ask the front desk."),
			             frappe.PermissionError)
		_pin_guard(from_folio, pin)
	key = (idempotency_key or "").strip() or None
	frappe.db.get_value("Folio", from_folio, "name", for_update=True)
	if key:
		done = frappe.get_all("Folio Charge", pluck="parent", filters={
			"parenttype": "Folio", "idempotency_key": key})
		if done:
			return {"ok": True, "idempotent_replay": 1, "moved": len(done),
			        "to_folio": done[0]}
	if sum((bool(to_folio), bool(cint(to_company)), bool(to_reservation))) != 1:
		frappe.throw(_("Give one target: to_folio, to_company or to_reservation."))
	from kamra import payment_moves
	from kamra.card_surcharge import surcharge_rows
	from kamra.folio import _assert_same_stay, move_charges, open_company_folio
	src = frappe.get_doc("Folio", from_folio)
	new_res = None
	if to_folio:
		dst = frappe.get_doc("Folio", to_folio)
		_assert_same_stay(src, dst)
	elif cint(to_company):
		res = src.reservation and frappe.get_doc("Reservation", src.reservation)
		if not res or not res.company:
			frappe.throw(_("This stay bills to no company. Set one with "
			               "change_stay_company first."))
		dst = frappe.get_doc("Folio", open_company_folio(res))
	else:
		if payment_rows:
			frappe.throw(_("Payments move only between the bills of one stay or group."))
		if not (set(frappe.get_roles()) & {"Finance", "Hotel Admin", "System Manager"}) \
				and frappe.session.user != "Administrator":
			frappe.throw(_("Moving charges to another stay needs Finance or "
			               "Hotel Admin."), frappe.PermissionError)
		if not (reason or "").strip():
			frappe.throw(_("Give a reason to move charges to another stay."))
		res = frappe.db.get_value("Reservation", to_reservation,
		                          ["name", "property", "status"], as_dict=True)
		if not res or res.property != src.property:
			frappe.throw(_("That stay is not at this property."))
		if res.status != "Checked In":
			frappe.throw(_("Charges move only to a stay that is checked in."))
		if res.name == src.reservation:
			frappe.throw(_("That is the same stay. Use to_folio."))
		target = frappe.db.get_value("Folio", {
			"reservation": res.name, "folio_type": "Guest", "status": "Open"})
		if not target:
			frappe.throw(_("That stay has no open guest folio."))
		dst = frappe.get_doc("Folio", target)
		new_res = res.name
	if key and payment_rows and frappe.db.count("Folio Payment", {
			"parent": dst.name, "name": ("in", payment_rows)}) == len(payment_rows) \
			and not any(c.name in charge_rows for c in src.charges):
		return {"ok": True, "idempotent_replay": 1, "moved": 0, "to_folio": dst.name}
	if dst.name == src.name:
		frappe.throw(_("Pick a different folio to move the charges to."))
	frappe.db.get_value("Folio", dst.name, "name", for_update=True)
	payments, moved = [], []
	# a savepoint: a refused line must not leave the money half moved
	frappe.db.savepoint("move_bill_items")
	try:
		if payment_rows:
			if "Closed" in (src.status, dst.status):
				frappe.throw(_("Both folios must be open to move payments."))
			payments = payment_moves.expand(src, payment_rows)
			# an overseas card's surcharge line goes with its payment, and the
			# damage a deposit paid goes with the deposit
			charge_rows += [c.name for p in payments for c in surcharge_rows(src, p.name)
			                if c.name not in charge_rows]
			charge_rows += [c.name for c in payment_moves.damage_lines(src, payments)
			                if c.name not in charge_rows]
			payment_moves.move(src, dst, payments)
			src, dst = (frappe.get_doc("Folio", n) for n in (src.name, dst.name))
		if charge_rows:
			moved = move_charges(src, dst, charge_rows, reservation=new_res, key=key,
			                     with_payments={p.name for p in payments})
	except Exception:
		frappe.db.rollback(save_point="move_bill_items")
		raise
	from kamra.checkout import group_bill_text
	from kamra.savings import log_action
	what = [f"{len(moved)} charges"] if moved else []
	if payments:
		total = sum(flt(p.amount) for p in payments)
		what.append(f"{len(payments)} payments ({group_bill_text(src.property, total)})")
	log_action("transfer_charges" if moved else "transfer_payments", "Folio", dst.name,
	           src.property,
	           rationale=f"Moved {' and '.join(what)} {src.name} → {dst.name}"
	                     + (f": {reason.strip()}" if (reason or "").strip() else ""))
	return {"ok": True, "moved": len(moved), "payments_moved": len(payments),
	        "to_folio": dst.name}


@frappe.whitelist()
@require_perm("Folio", "bill")
def split_folio_charge(from_folio: str, charge_row: str, to_folio: str,
                       percent: float | None = None,
                       amount: float | None = None):
	"""Split one charge line between two folios - by percent or amount."""
	from kamra.folio import split_charge
	out = split_charge(from_folio, charge_row, to_folio,
	                   percent=float(percent) if percent else None,
	                   amount=float(amount) if amount else None)
	from kamra.savings import log_action
	from kamra.localization import money_text
	log_action("split_charge", "Folio", to_folio,
	           rationale=f"Split {money_text(frappe.db.get_value('Folio', to_folio, 'property'), out['moved'])} of {charge_row} "
	                     f"{from_folio} → {to_folio}")
	return out


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def open_guest_bills(reservation: str, names=None):
	"""A separate bill for each guest sharing the room: one Extra folio per
	other occupant (or per name given), invoiced in that guest's name. The
	main guest keeps the Guest folio."""
	if isinstance(names, str):
		names = frappe.parse_json(names) if names.strip().startswith("[") \
			else [n for n in names.split(",")]
	from kamra.folio import open_guest_bills as _open
	out = _open(reservation, names)
	from kamra.savings import log_action
	log_action("open_guest_bills", "Reservation", reservation,
	           frappe.db.get_value("Reservation", reservation, "property"),
	           rationale="Separate bills for " + ", ".join(b["name"] for b in out))
	return {"bills": out}


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def share_folio_charges(from_folio: str, charge_rows, to_folios,
                        shares=None):
	"""Share charge lines (room nights) between the guests' bills: evenly,
	or by a percent per other bill (`shares`); the source keeps the rest."""
	charge_rows, to_folios, shares = (
		frappe.parse_json(v) if isinstance(v, str) else v
		for v in (charge_rows, to_folios, shares))
	from kamra.folio import share_charges
	out = share_charges(from_folio, charge_rows or [], to_folios or [],
	                    shares or None)
	from kamra.savings import log_action
	log_action("split_charge", "Folio", from_folio,
	           rationale=f"Shared {out['lines']} charges from {from_folio} "
	                     f"with {', '.join(to_folios)}")
	return out


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def change_stay_company(reservation: str, reason: str,
                        company: str | None = None, move: str = "rules",
                        override_reason: str | None = None):
	"""Change (or remove) the company a stay bills to, mid-stay or at
	check-out. Charges posted from now on route by the new company's
	billing rules. Charges already posted move too: `move="rules"` puts
	each line where the new company's rules send it (company bill or the
	guest's), `move="guest"` sends everything on the company bill back to
	the guest. Refused once a bill was issued to the old company. Credit
	control runs for the new company. The rate stays as booked; who and
	why go on the record."""
	from kamra.credit import credit_applies, enforce_company_credit
	from kamra.folio import (_company_pays, open_company_folio, transfer_charges,
	                         with_levy_partners)
	res = frappe.get_doc("Reservation", reservation)
	if res.status in ("Checked Out", "Cancelled", "No Show"):
		frappe.throw(_("This stay is {0}; its company can't change now.").format(
			_(res.status).lower()))
	if not (reason or "").strip():
		frappe.throw(_("Say why the company changes - it goes on the record."))
	if move not in ("rules", "guest"):
		frappe.throw(_("move must be rules or guest."))
	company = (company or "").strip() or None
	old = res.company or None
	if company == old:
		frappe.throw(_("The stay already bills to that company."))
	if company and not frappe.db.exists("Corporate Account",
	                                    {"name": company, "disabled": 0}):
		frappe.throw(_("Pick an active company."))
	company_folios = frappe.get_all(
		"Folio", filters={"reservation": res.name, "folio_type": "Company"},
		fields=["name", "status", "invoice_number", "payments_total"])
	for f in company_folios:
		if f.status == "Closed":
			frappe.throw(_("Invoice {0} was already issued to the old company. "
			               "Cancel that invoice first, then change the company.")
			             .format(f.invoice_number or f.name))
		if flt(f.payments_total):
			frappe.throw(_("The company bill {0} already has payments or was "
			               "moved to the city ledger. Settle that with the old "
			               "company first.").format(f.name))
	booking_type = res.booking_type
	if company and booking_type == "Individual":
		booking_type = "Corporate"
	elif not company and booking_type == "Corporate":
		booking_type = "Individual"
	# db_set, not save: a company change must not re-price the stay
	res.db_set({"company": company, "booking_type": booking_type})

	def company_pays(c) -> bool:
		return bool(company) and not c.is_alcohol and _company_pays(
			company, c.charge_type, res.property)

	moved = 0
	guest = frappe.db.get_value(
		"Folio", {"reservation": res.name, "folio_type": "Guest",
		          "status": "Open"})
	for f in company_folios:
		doc = frappe.get_doc("Folio", f.name)
		# rules: an allowance stays with the bill it wrote down
		# an extra's levy goes wherever its charge goes, not by its own rule
		back = with_levy_partners(doc, [
			c.name for c in doc.charges
			if not (c.charge_type == "Room Levy" and c.levy_link)
			and (move == "guest" or not company
			     or (c.charge_type != "Allowance" and not company_pays(c)))])
		# an allowance wrote down the charges on this bill and has no link to
		# one line: it follows the charges that leave, in proportion
		allowances = [c for c in doc.charges
		              if c.charge_type == "Allowance" and c.name not in back]
		out_total = sum(flt(c.amount) for c in doc.charges if c.name in back)
		kept_total = sum(flt(c.amount) for c in doc.charges
		                 if c.charge_type != "Allowance" and c.name not in back)
		if allowances and out_total > 0 and kept_total <= 0:
			back += [c.name for c in allowances]
			allowances = []
		if back:
			if not guest:
				frappe.throw(_("The guest has no open folio to take these charges."))
			transfer_charges(doc.name, back, guest)
			moved += len(back)
		if out_total > 0:
			from kamra.folio import split_charge
			share = out_total / (out_total + kept_total)
			for a in allowances:
				from kamra.ledger import calc_digits
				digits = calc_digits(doc.property)
				part = round(abs(flt(a.amount)) * share, digits)
				if 0 < part < abs(flt(a.amount)):
					split_charge(doc.name, a.name, guest, amount=part, credit=True)
					moved += 1
	# a group stay's routing is the group's: only its own company bill moves
	if move == "rules" and company and guest and not res.get("group_booking"):
		gdoc = frappe.get_doc("Folio", guest)
		inbound = [c.name for c in gdoc.charges
		           if c.charge_type != "Allowance" and company_pays(c)
		           and not (c.charge_type == "Room Levy" and c.levy_link)]
		if inbound:
			transfer_charges(guest, inbound, open_company_folio(res))
			moved += len(inbound)
	credit = None
	if company and credit_applies(company):
		cf = frappe.db.get_value("Folio", {"reservation": res.name,
		                                   "folio_type": "Company",
		                                   "status": "Open"},
		                         ["name", "balance"], as_dict=True)
		credit = enforce_company_credit(
			company, res.property, flt(cf.balance) if cf else 0,
			override_reason=override_reason, context=_("company change"),
			reference_doctype="Reservation", reference_name=res.name,
			exclude_folios=[cf.name] if cf else None)
	from kamra.savings import log_action

	def label(c):
		return (frappe.db.get_value("Corporate Account", c, "company_name") or c) \
			if c else "no company"
	log_action("change_company", "Reservation", res.name, res.property,
	           rationale=f"Company {label(old)} -> {label(company)}: "
	                     f"{reason.strip()[:500]}. {moved} charge lines moved.",
	           channel=agent_channel() or "Desk",
	           before_snapshot={"company": old},
	           after_snapshot={"company": company, "move": move, "moved": moved})
	return {"ok": True, "reservation": res.name, "company": company,
	        "previous_company": old, "moved": moved,
	        "credit_warning": (credit or {}).get("warning")}


_FOLIO_LIST_FIELDS = ["name", "folio_type", "status", "invoice_number",
                      "grand_total", "payments_total", "balance",
                      "bill_to_name"]


@frappe.whitelist()
@require_perm("Folio", "bill")
def reservation_folios(reservation: str, group_rooms: int = 0):
	"""All folios of a stay (guest + splits) with balances - plus the
	group master folio when the stay belongs to a group, so charges can
	be moved between a guest's bill and the company's consolidated one.
	group_rooms=1 adds the open folios of the group's other rooms, each
	marked other_room with its room_number and guest_name, so the group's
	bill can send lines and payments to any room."""
	rows = frappe.get_all(
		"Folio",
		filters={"reservation": reservation},
		fields=_FOLIO_LIST_FIELDS,
		order_by="creation asc",
	)
	stay_company, group = frappe.db.get_value(
		"Reservation", reservation, ["company", "group_booking"]) or (None, None)
	if group:
		seen = {r.name for r in rows}
		rows += [m for m in frappe.get_all(
			"Folio",
			filters={"group_booking": group, "folio_type": "Group"},
			fields=_FOLIO_LIST_FIELDS,
		) if m.name not in seen]
	# name the company each company bill goes to, as get_folio bills it: a
	# group member billed to its own company also sees the group's bill
	group_company = group and frappe.db.get_value("Group Booking", group, "company")
	for r in rows:
		if r.folio_type == "Company":
			r["company"] = stay_company
		elif r.folio_type == "Group":
			r["company"] = group_company or stay_company
	if group and cint(group_rooms):
		rows += _other_room_folios(group, reservation)
	return rows


def _other_room_folios(group_booking: str, reservation: str) -> list:
	rooms = {r.name: r for r in frappe.get_all(
		"Reservation", fields=["name", "guest_name", "room"],
		filters={"group_booking": group_booking, "name": ("!=", reservation)})}
	if not rooms:
		return []
	numbers = dict(frappe.get_all(
		"Room", filters={"name": ("in", [r.room for r in rooms.values() if r.room])},
		fields=["name", "room_number"], as_list=True))
	rows = frappe.get_all(
		"Folio", fields=_FOLIO_LIST_FIELDS + ["reservation"],
		filters={"reservation": ("in", list(rooms)), "status": "Open",
		         "folio_type": ("!=", "Group")})
	for r in rows:
		stay = rooms[r.pop("reservation")]
		r.update(other_room=1, room_number=numbers.get(stay.room), guest_name=stay.guest_name)
	return sorted(rows, key=lambda r: (r.room_number or "", r.name))


@frappe.whitelist()
@require_perm("Group Booking", "bill_group")
def group_master_folio(group_booking: str):
	"""Get-or-create the group's consolidated company folio."""
	from kamra.folio import open_group_folio
	had = set(frappe.get_all("Folio", {"group_booking": group_booking, "folio_type": "Group"}, pluck="name"))
	folio = open_group_folio(group_booking)
	if folio not in had:
		log_row("folio_opened", "Folio", folio, None, f"Group bill opened for {group_booking}")
	return {"folio": folio}


@frappe.whitelist()
@require_perm("Group Booking", "bill_group")
def group_folios(group_booking: str):
	"""The whole group's billing picture: the master folio plus every
	member reservation's folios, with balances."""
	master = frappe.get_all(
		"Folio", filters={"group_booking": group_booking,
		                  "folio_type": "Group"},
		fields=_FOLIO_LIST_FIELDS)
	members = frappe.get_all(
		"Reservation",
		filters={"group_booking": group_booking},
		fields=["name", "guest_name", "room", "status"],
		order_by="creation asc")
	for m in members:
		m["folios"] = [f for f in frappe.get_all(
			"Folio", filters={"reservation": m.name},
			fields=_FOLIO_LIST_FIELDS) if f.folio_type != "Group"]
	return {"master": master[0] if master else None, "members": members}


@frappe.whitelist(methods=["POST"])
@require_perm("Group Booking", "manage_group")
def set_group_master(group_booking: str, reservation: str):
	"""Make this room the group's main room: its guest pays for the group.
	An open group bill moves with it (re-anchored to the new main room)."""
	gb = frappe.get_doc("Group Booking", group_booking)
	from kamra.authz import assert_property_access
	assert_property_access(gb.property)
	if frappe.db.get_value("Reservation", reservation, "group_booking") != gb.name:
		frappe.throw(_("That reservation is not part of this group."))
	updates = {"master_reservation": reservation}
	if not gb.get("master_pays") or gb.master_pays.startswith("Nothing"):
		updates["master_pays"] = "Room only"
	gb.db_set(updates)
	bill = frappe.db.get_value(
		"Folio", {"group_booking": gb.name, "folio_type": "Group",
		          "status": "Open"})
	if bill:
		frappe.db.set_value("Folio", bill, {
			"reservation": reservation,
			"guest": frappe.db.get_value("Reservation", reservation, "guest")})
	from kamra.savings import log_action
	log_action("group_master", "Group Booking", gb.name, gb.property,
	           rationale=f"Main room set to {reservation}")
	return {"ok": True, "master_reservation": reservation, "master_folio": bill}


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "plan_stays")
def set_pays_own_charges(reservation: str, value: int = 1):
	"""Opt a group room out of the main room's bill (or back in). Affects new
	charges only; move lines already posted with transfer_folio_charges."""
	res = frappe.get_doc("Reservation", reservation)
	from kamra.authz import assert_property_access
	assert_property_access(res.property)
	if not res.get("group_booking"):
		frappe.throw(_("Only a room of a group booking can pay its own charges."))
	value = 1 if int(value or 0) else 0
	if cint(res.get("pays_own_charges")) != value:
		log_row("pays_own_charges", "Reservation", res.name, res.property,
		        f"{res.guest_name}: new charges go to " + ("the room's own bill" if value else "the main room's bill"))
	res.db_set("pays_own_charges", value)
	return {"ok": True, "reservation": res.name, "pays_own_charges": value}


@frappe.whitelist(methods=["POST"])
@require_perm("Group Booking", "bill_group")
def settle_group_bill(group_booking: str, mode: str | None = None,
                      amount: float | None = None, to_city_ledger: int = 0,
                      reference: str | None = None, pin: str | None = None,
                      credit_override_reason: str | None = None,
                      card_network: str | None = None,
                      card_last4: str | None = None):
	"""Settle the group's master bill: take a payment on it (`mode`, and
	`amount`, default the whole balance) or, for a group whose company has
	credit, move the balance to the city ledger. The bill closes (and is
	invoiced) once nothing is left on it. Allowed while rooms are still in
	house: the reply warns, and their later charges open a new group bill."""
	from kamra.ledger import calc_digits, payable_balance
	gb = frappe.get_doc("Group Booking", group_booking)
	from kamra.authz import assert_property_access
	assert_property_access(gb.property)
	folio = frappe.db.get_value(
		"Folio", {"group_booking": gb.name, "folio_type": "Group",
		          "status": "Open"})
	if not folio:
		frappe.throw(_("This group has no open group bill."))
	digits = calc_digits(gb.property)
	balance = round(payable_balance(
		gb.property, frappe.db.get_value("Folio", folio, "balance")), digits)
	if int(to_city_ledger or 0):
		if not gb.company:
			frappe.throw(_("Only a company group can go to the city ledger."))
		from kamra.ledger import city_ledger_transfer
		city_ledger_transfer(folio, gb.company, pin=pin,
		                     credit_override_reason=credit_override_reason)
	elif balance > 0:
		if not mode:
			frappe.throw(_("Choose how the group bill is paid."))
		add_folio_payment(folio, mode, flt(amount) or balance,
		                  reference=reference, pin=pin,
		                  card_network=card_network, card_last4=card_last4)
	balance = round(payable_balance(
		gb.property, frappe.db.get_value("Folio", folio, "balance")), digits)
	out = {"folio": folio, "balance": balance, "closed": False}
	from kamra.ledger import settle_tolerance
	if abs(balance) <= settle_tolerance(gb.property):
		out["invoice_number"] = close_folio(folio, pin=pin)["invoice_number"]
		out["closed"] = True
	in_house = frappe.db.count("Reservation", {"group_booking": gb.name,
	                                           "status": "Checked In"})
	if in_house and out["closed"]:
		out["warning"] = _("{0} room(s) of the group are still in house. "
		                   "Their new charges open a new group bill.").format(in_house)
	return out


@frappe.whitelist()
@require_perm("Folio", "bill")
def close_folio(folio: str, pin: str | None = None):
	"""Close a settled folio and issue its invoice number.

	The Guest folio of a stay that is still checked in stays open, so
	tonight's charges and the night audit have a bill to post to. Invoice
	what is already paid with part_settle_folio (Settle & continue stay).
	Any other folio, including a company folio, can still close while the
	guest is in house.
	"""
	_pin_guard(folio, pin)
	row = frappe.db.get_value(
		"Folio", folio, ["property", "folio_type", "reservation", "status"], as_dict=True)
	prop = row.property if row else None
	# closing an in-house guest's own bill leaves nothing open for tonight's
	# charges, and the night audit then fails on the frozen bill
	if row and row.status != "Closed" and (row.folio_type or "Guest") == "Guest" \
			and row.reservation and frappe.db.get_value(
				"Reservation", row.reservation, "status") == "Checked In":
		frappe.throw(_("The guest is still in house, so their bill stays open for "
		               "tonight's charges. To invoice what is paid so far, use "
		               "Settle & continue stay."))
	from kamra.cashier import require_open_session
	require_open_session(prop)
	from kamra.folio import close_folio as _close
	was_open = frappe.db.get_value("Folio", folio, "status") != "Closed"
	invoice_number = _close(folio)
	if was_open:
		from kamra.savings import log_action
		log_action("close_folio", "Folio", folio, prop,
		           rationale=f"Folio closed, invoice {invoice_number}")
	return {"invoice_number": invoice_number}


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def post_allowance(folio: str, amount: float, reason: str = "",
                   gst_rate: float = 0, pin: str | None = None,
                   reason_code: str | None = None):
	"""Write off part of a bill against a specific folio, with a reason.

	When the property wants a manager's approval (Settings, Finance:
	allowance_approval / allowance_approval_above) or the reason code needs
	a supervisor, the allowance does not touch the folio yet: it becomes a
	Pending Allowance Request ({"pending": True, "request": ...}) that a
	manager approves on the spot with their PIN, or later from the list
	(decide_allowance). A manager's own allowance posts at once, signed
	with their own PIN (`pin`) whatever the property's cashier PIN setting.
	AI agents can ask, never approve. Every allowance that posts gets a
	voucher serial (allowance_voucher)."""
	from kamra.ledger import calc_digits
	from kamra.localization import money_text
	_pin_guard(folio, pin)
	doc = frappe.get_doc("Folio", folio)
	if doc.status == "Closed":
		frappe.throw(_("This folio is settled - pass the allowance on the "
		               "guest's open folio, or cancel the invoice first."))
	amount = round(abs(flt(amount)), calc_digits(doc.property))
	if not amount:
		frappe.throw(_("Allowance amount is required."))
	text = _allowance_reason(reason_code, reason)
	_check_allowance_tax(doc.name, gst_rate)
	if _allowance_needs_approval(doc.property, amount, reason_code):
		from kamra.approval_hook import handler
		from kamra.credit import _is_agent
		# a connected app deciding allowances (approval_hook): even a
		# manager's own allowance waits for it
		if _is_agent() or not _may_approve_allowance(doc.property) \
				or handler(doc.property, "allowance"):
			req = frappe.get_doc({
				"doctype": "Allowance Request", "property": doc.property,
				"folio": doc.name, "reservation": doc.reservation,
				"amount": amount, "gst_rate": flt(gst_rate),
				"reason_code": reason_code or None, "reason": text,
				"status": "Pending", "requested_by": frappe.session.user,
				"requested_on": now_datetime(),
				"channel": agent_channel() or "Desk",
			}).insert(ignore_permissions=True)
			from kamra.webhooks import emit_approval
			emit_approval("approval.requested", req)
			from kamra.savings import log_action
			log_action("allowance_requested", "Folio", doc.name, doc.property,
			           rationale=f"Asked for an allowance of "
			                     f"{money_text(doc.property, amount)}: {text}",
			           channel=agent_channel() or "Desk",
			           approval_status="Pending")
			return {"ok": True, "pending": True, "request": req.name,
			        "folio": folio}
		# a manager's own allowance: they are the approval, and sign it
		# with their PIN like the paper voucher
		from kamra.authz import verify_supervisor
		approver = verify_supervisor(doc.property, frappe.session.user, pin)
		serial = _post_allowance(doc.name, amount, text, gst_rate, approver,
		                         reason_code=reason_code)
		return {"ok": True, "folio": folio, "approved_by": approver,
		        "serial": serial}
	serial = _post_allowance(doc.name, amount, text, gst_rate,
	                         reason_code=reason_code)
	return {"ok": True, "folio": folio, "serial": serial}


@frappe.whitelist()
@require_perm("Folio", "view_folio")
def addon_catalogue(folio: str):
	"""The property's add-ons (Experience) the desk can put on this folio:
	a Charge adds to the bill, a Credit comes off it (post_addon)."""
	prop = frappe.db.get_value("Folio", folio, "property")
	return frappe.get_all(
		"Experience", filters={"property": prop, "disabled": 0},
		fields=["name", "experience_name", "price", "gst_rate", "posts_as"],
		order_by="experience_name asc")


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def post_addon(folio: str, experience: str, qty: float = 1,
               pin: str | None = None, reason_code: str | None = None):
	"""Put an add-on from the catalogue on an open folio, `qty` of them.
	A Charge add-on posts like a hand-posted extra (tax on top, the levy
	where extras carry it). A Credit add-on (a voucher or package credit)
	is an allowance of the same price: a minus line that reverses tax at
	the add-on's rate, under the property's allowance approval, PIN and
	voucher serial, exactly as Pass an allowance."""
	exp = frappe.db.get_value(
		"Experience", experience,
		["property", "experience_name", "price", "gst_rate", "posts_as", "disabled"],
		as_dict=True)
	doc = frappe.get_doc("Folio", folio)
	from kamra.ledger import calc_digits
	digits = calc_digits(doc.property)
	if not exp or exp.disabled or exp.property != doc.property:
		frappe.throw(_("That add-on is not offered at this property."))
	qty = flt(qty)
	if qty <= 0 or qty != int(qty):
		frappe.throw(_("Quantity must be a whole number above zero."))
	amount = round(flt(exp.price) * qty, digits)
	name = exp.experience_name if qty == 1 else f"{exp.experience_name} x {int(qty)}"
	if exp.posts_as == "Credit":
		return post_allowance(folio, amount, reason=name, gst_rate=flt(exp.gst_rate),
		                      pin=pin, reason_code=reason_code)
	_check_charge_amount_and_tax(doc.property, amount, exp.gst_rate)
	_post_folio_charge(folio, "Misc", name, amount, flt(exp.gst_rate),
	                   levy=1, rate_is_final=True)
	return {"ok": True, "folio": folio}


def _discount_lines(doc, kind: str, value: float, basis: str) -> list[dict]:
	"""What a discount takes off the room nights on the bill, one line per
	tax rate (the allowance reverses tax at the rate of the nights it
	reduces). Percent is the same per night or for the stay; an Amount is
	either for the stay (spread over the rates by value) or per room night."""
	from kamra.ledger import calc_digits, cent_tol
	digits = calc_digits(doc.property)
	groups: dict[float, dict] = {}
	from kamra.folio import voided_rows
	voided = voided_rows(doc)
	for c in doc.charges:
		if c.charge_type != "Room" or flt(c.amount) <= 0 or c.name in voided:
			continue
		g = groups.setdefault(flt(c.gst_rate), {"base": 0.0, "nights": 0})
		g["base"] += flt(c.amount)
		g["nights"] += 1
	if not groups:
		frappe.throw(_("There are no room nights on this bill yet. A discount "
		               "comes off posted nights: give it after night audit or "
		               "at check-out."))
	base = sum(g["base"] for g in groups.values())
	value = flt(value)
	if value <= 0:
		frappe.throw(_("Enter a discount above zero."))
	if kind == "Percent":
		if value > 100:
			frappe.throw(_("A discount can't be more than 100%."))
		want = {r: g["base"] * value / 100 for r, g in groups.items()}
	elif basis == "Night":
		want = {r: value * g["nights"] for r, g in groups.items()}
	else:
		want = {r: value * g["base"] / base for r, g in groups.items()}
	lines = [{"gst_rate": r, "amount": round(a, digits), "nights": groups[r]["nights"],
	          "base": round(groups[r]["base"], digits)} for r, a in want.items() if round(a, digits) > 0]
	if sum(ln["amount"] for ln in lines) > base + cent_tol(0.005, digits):
		from kamra.localization import money_text
		frappe.throw(_("The discount is more than the room nights on the bill ({0}).")
		             .format(money_text(doc.property, base)))
	return lines


def _discount_tax_inclusive(lines: list[dict], digits: int = 2) -> float:
	"""How much an allowance set of lines takes off the folio balance
	(base + the tax those lines reverse)."""
	return round(sum(flt(ln["amount"]) * (1 + flt(ln["gst_rate"]) / 100)
	                 for ln in lines), digits)


def _cap_discount_to_open_balance(doc, lines: list[dict]) -> list[dict]:
	"""Refuse a discount on a settled open folio, and never let one push
	the balance below zero. The room-night base cap in `_discount_lines`
	still applies first; this is a second guard against the open balance
	(tax-inclusive), so a fully paid folio cannot take a discount."""
	balance = flt(doc.balance)
	if balance <= 0:
		frappe.throw(_("This folio has no open balance. Use a refund or "
		               "credit note instead."))
	from kamra.ledger import calc_digits, cent_tol
	digits = calc_digits(doc.property)
	slack = cent_tol(0.005, digits)
	impact = _discount_tax_inclusive(lines, digits)
	if impact <= balance + slack:
		return lines
	# Scale each line's pre-tax amount so the tax-inclusive total fits.
	# Lines share one scale so the mix of GST rates stays proportional.
	scale = balance / impact if impact else 0
	capped = []
	for ln in lines:
		amount = round(flt(ln["amount"]) * scale, digits)
		if amount > 0:
			capped.append({**ln, "amount": amount})
	if not capped or _discount_tax_inclusive(capped, digits) <= 0:
		frappe.throw(_("This folio has no open balance. Use a refund or "
		               "credit note instead."))
	# Fix residual rounding so we never exceed the open balance.
	while capped and _discount_tax_inclusive(capped, digits) > balance + slack:
		capped[-1]["amount"] = round(flt(capped[-1]["amount"]) - 10 ** -digits, digits)
		if capped[-1]["amount"] <= 0:
			capped.pop()
	if not capped:
		frappe.throw(_("This folio has no open balance. Use a refund or "
		               "credit note instead."))
	return capped


@frappe.whitelist(methods=["POST"])
@require_roles("Finance", "Front Desk", "Kamra Agent")
def post_discount(folio: str, value: float = 0, kind: str = "Percent",
                  basis: str = "Stay", reason: str = "",
                  reason_code: str | None = None, pin: str | None = None,
                  voucher_code: str | None = None, preview: int = 0):
	"""Give a discount on the room nights already on the bill: a percent, or
	an amount for the whole stay or per room night. A promo code
	(voucher_code, a Discount Voucher) sets the kind and value instead.

	It posts as an allowance, so the property's allowance approval, the
	voucher serial and the allowance report all apply: above the approval
	line the desk only asks and a manager approves. preview=1 returns the
	lines without posting."""
	from kamra.localization import money_text
	doc = frappe.get_doc("Folio", folio)
	from kamra.ledger import calc_digits
	digits = calc_digits(doc.property)
	if doc.status == "Closed":
		frappe.throw(_("This folio is settled - give the discount on the guest's "
		               "open folio, or cancel the invoice first."))
	if kind not in ("Percent", "Amount") or basis not in ("Stay", "Night"):
		frappe.throw(_("Pick a percent or an amount, per night or for the stay."))
	label = ""
	if (voucher_code or "").strip():
		from kamra.folio import voided_rows
		from kamra.pricing import validate_voucher
		voided = voided_rows(doc)
		nights = sum(1 for c in doc.charges if c.charge_type == "Room" and not c.get("extra_bed")
		             and not c.get("reversal_of") and c.name not in voided)
		v = validate_voucher(doc.property, voucher_code, max(nights, 1))
		if any(v.voucher_code in (c.description or "") for c in doc.charges
		       if c.charge_type == "Allowance") or (
			doc.reservation and frappe.db.get_value(
				"Reservation", doc.reservation, "voucher") == v.name):
			frappe.throw(_("Promo code {0} is already on this stay.").format(v.voucher_code))
		kind = "Percent" if v.discount_type == "Percent" else "Amount"
		value, basis = flt(v.value), "Stay"
		label = _("Promo code {0}").format(v.voucher_code)
	lines = _cap_discount_to_open_balance(doc, _discount_lines(doc, kind, value, basis))
	total = sum(ln["amount"] for ln in lines)
	if not label:
		label = (_("Discount {0}%").format(f"{flt(value):g}") if kind == "Percent"
		         else _("Discount {0} per night").format(money_text(doc.property, value))
		         if basis == "Night" else _("Discount"))
	if cint(preview):
		return {"lines": lines, "total": round(total, digits), "label": label}
	note = (reason or "").strip()
	if not (note or reason_code or (voucher_code or "").strip()):
		frappe.throw(_("A discount needs a reason - it goes on the record."))
	# post_allowance puts the reason code's text in front of this
	text = f"{label}: {note}" if note else label
	results = [post_allowance(folio, ln["amount"], reason=text,
	                          gst_rate=ln["gst_rate"], pin=pin,
	                          reason_code=reason_code)
	           for ln in lines]
	if (voucher_code or "").strip():
		from kamra.pricing import consume_voucher_use
		consume_voucher_use(v.name)
	return {"ok": True, "folio": folio, "total": round(total, digits),
	        "pending": any(r.get("pending") for r in results), "results": results}


_ALLOWANCE_APPROVERS = {
	"Hotel Admin": ("Hotel Admin",),
	"Hotel Admin or Finance": ("Hotel Admin", "Finance"),
}


def _allowance_approver_roles(prop: str) -> tuple:
	"""Roles that approve an allowance here. With the setting Off, only a
	supervisor reason code asks, and the usual supervisor roles decide."""
	from kamra.settings import get_setting
	return _ALLOWANCE_APPROVERS.get(get_setting(prop, "allowance_approval"),
	                                ("Hotel Admin", "Finance"))


def _may_approve_allowance(prop: str, user: str | None = None) -> bool:
	user = user or frappe.session.user
	return user == "Administrator" or bool(
		set(_allowance_approver_roles(prop) + ("System Manager",))
		& set(frappe.get_roles(user)))


def _check_allowance_tax(folio: str, gst_rate) -> None:
	"""An allowance reverses tax at a rate the bill can carry: one of the
	country pack's rates, or a rate already on this folio's charges. A
	made-up rate would write off far more than the approval check saw."""
	from kamra.localization import pack_for
	prop = frappe.db.get_value("Folio", folio, "property")
	allowed = {0.0} | {flt(r) for r in pack_for(prop).tax_rate_options(prop)}
	allowed |= {flt(r) for r in frappe.get_all(
		"Folio Charge", filters={"parent": folio, "parenttype": "Folio",
		                         "amount": (">", 0)},
		pluck="gst_rate", distinct=True)}
	if flt(gst_rate) not in allowed:
		frappe.throw(_("Tax rate {0}% is not allowed. Use one of: {1}.").format(
			f"{flt(gst_rate):g}", ", ".join(f"{r:g}" for r in sorted(allowed))))


def _allowance_needs_approval(prop: str, amount: float,
                              reason_code: str | None) -> bool:
	from kamra.settings import get_setting
	if reason_code and frappe.db.get_value("Reason Code", reason_code,
	                                       "requires_supervisor"):
		return True
	if get_setting(prop, "allowance_approval") not in _ALLOWANCE_APPROVERS:
		return False
	return amount > flt(get_setting(prop, "allowance_approval_above"))


def _allowance_reason(reason_code: str | None, reason: str) -> str:
	"""The text that goes on the bill and the record: the reason code's
	description (an Adjust code), then the desk's note."""
	note = (reason or "").strip()
	if reason_code:
		from kamra.ledger import ensure_default_reason_codes
		ensure_default_reason_codes()
		row = frappe.db.get_value("Reason Code", reason_code,
		                          ["category", "description", "disabled"],
		                          as_dict=True)
		if not row or row.disabled:
			frappe.throw(_("That reason code is not in use."))
		if row.category != "Adjust":
			frappe.throw(_("Pick an Adjust reason code for an allowance."))
		return f"{row.description}: {note}" if note else row.description
	if not note:
		frappe.throw(_("An allowance needs a reason - it goes on the record."))
	return note


def _allowance_serial(prop: str) -> str:
	"""The next voucher number: ALW-<property short code>-<YY>-#####, one
	series per short code, taken only when an allowance posts. A changed
	short code starts a new series; the old one is never reused."""
	from frappe.model.naming import make_autoname
	from kamra.kamra.doctype.property.property import default_short_code
	code = (frappe.db.get_value("Property", prop, "short_code")
	        or default_short_code(prop, exclude=prop))
	return make_autoname(f"ALW-{code}-.YY.-.#####")


def _post_allowance(folio: str, amount: float, text: str, gst_rate,
                    approver: str | None = None,
                    requested_by: str | None = None, req=None,
                    reason_code: str | None = None) -> str:
	"""The one allowance writer behind the desk, approvals and agents.
	Every allowance that posts gets a voucher serial, kept on the bill line
	and on its Allowance Request: the approved request (`req`, the caller
	saves it), or an Approved one written here for an allowance that
	posted straight away. Returns the serial."""
	_check_allowance_tax(folio, gst_rate)  # also guards approval of an older request
	prop = frappe.db.get_value("Folio", folio, "property")
	serial = _allowance_serial(prop)
	from kamra.folio import post_allowance as _allow
	_allow(folio, amount, text, flt(gst_rate), approver=approver,
	       requested_by=requested_by, serial=serial)
	if req is None:
		now = now_datetime()
		req = frappe.get_doc({
			"doctype": "Allowance Request", "property": prop, "folio": folio,
			"reservation": frappe.db.get_value("Folio", folio, "reservation"),
			"amount": amount, "gst_rate": flt(gst_rate),
			"reason_code": reason_code or None, "reason": text,
			"status": "Approved", "requested_by": frappe.session.user,
			"requested_on": now, "channel": agent_channel() or "Desk",
			"decided_by": approver, "decided_on": now if approver else None,
			"serial": serial})
		req.flags.kamra_decision = True
		req.insert(ignore_permissions=True)
	else:
		req.serial = serial
	from kamra.webhooks import emit_discount_applied
	emit_discount_applied(folio, amount, gst_rate, text, serial, approver, req.name)
	from kamra.savings import log_action
	from kamra.localization import money_text
	log_action("allowance", "Folio", folio,
	           rationale=f"Allowance {serial} {money_text(prop, amount)}: {text}",
	           approver=approver)
	return serial


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "handle_allowances")
def decide_allowance(allowance_request: str, approve: int = 1,
                     note: str = "", pin: str | None = None,
                     supervisor: str | None = None,
                     supervisor_pin: str | None = None):
	"""Approve or reject a pending allowance. The approver is the signed-in
	manager, or, on the spot at the desk, a manager who picks their name
	and types their own PIN (supervisor + supervisor_pin). Approving posts
	it on the folio; a rejection needs a note and is kept with who and why.
	AI agents never decide."""
	from kamra.credit import _is_agent
	from kamra.localization import money_text
	if _is_agent():
		frappe.throw(_("An AI agent can't approve or reject an allowance. "
		               "Ask a manager."), frappe.PermissionError)
	req = frappe.get_doc("Allowance Request", allowance_request, for_update=True)
	if req.status != "Pending":
		frappe.throw(_("This allowance was already {0}.").format(
			_(req.status).lower()))
	from kamra.approval_hook import handler, is_app, refuse
	app = handler(req.property, "allowance")
	if app:
		# a connected app decides allowances here (approval_hook.decide)
		if not is_app(app):
			refuse(app)
		approver = app.user
	else:
		approver = (supervisor or "").strip() or frappe.session.user
		if cint(approve) and approver == req.requested_by:
			frappe.throw(_("You asked for this allowance; another manager approves it."),
			             frappe.PermissionError)
		if not _may_approve_allowance(req.property, approver):
			frappe.throw(_("{0} can't approve allowances here. It needs: {1}.").format(
				approver, ", ".join(_(r) for r in _allowance_approver_roles(req.property))),
				frappe.PermissionError)
		if supervisor or cint(approve):
			# an approval is signed with the manager's own PIN every time, even
			# when they are the one signed in and the property's cashier PIN is off
			from kamra.authz import verify_supervisor
			verify_supervisor(req.property, approver,
			                  supervisor_pin if supervisor else (pin or supervisor_pin))
		else:
			_pin_guard(req.folio, pin)
	note = (note or "").strip()
	if cint(approve) and req.get("kind") == "Write Off":
		# a bad-debt write-off on a company's account (#522): the bill is
		# settled by design, so no open-folio check; post_write_off rechecks
		# what the bill owes now
		from kamra.receivables import post_write_off
		post_write_off(req.city_ledger_account, req.folio, flt(req.amount),
		               req.reason, approver)
		req.status = "Approved"
	elif cint(approve):
		if frappe.db.get_value("Folio", req.folio, "status") == "Closed":
			frappe.throw(_("This folio is settled now. Reject this request and "
			               "pass the allowance on the guest's open folio."))
		_post_allowance(req.folio, flt(req.amount), req.reason, req.gst_rate,
		                approver, requested_by=req.requested_by, req=req)
		req.status = "Approved"
	else:
		if not note:
			frappe.throw(_("Say why the allowance is rejected - it goes on the record."))
		req.status = "Rejected"
		from kamra.savings import log_action
		log_action("allowance_rejected", "Folio", req.folio, req.property,
		           rationale=f"Rejected {money_text(req.property, req.amount)} "
		                     f"({req.reason}) asked by {req.requested_by}: {note}",
		           approver=approver, approval_status="Rejected")
	req.decided_by = approver
	req.decided_on = now_datetime()
	req.decision_note = note
	req.flags.kamra_decision = True
	req.save(ignore_permissions=True)
	from kamra.webhooks import emit_approval
	emit_approval("approval.decided", req)
	return {"ok": True, "request": req.name, "status": req.status,
	        "decided_by": approver, "serial": req.serial}


@frappe.whitelist()
@require_perm("Folio", "bill")
def allowance_requests(property: str, status: str = "Pending",
                       folio: str | None = None,
                       city_ledger_account: str | None = None):
	"""Allowances waiting for a manager (or decided ones, by status), with
	the stay they are for. can_decide says if the caller may approve."""
	assert_property_access(property)
	filters = {"property": property}
	if status:
		filters["status"] = status
	if folio:
		filters["folio"] = folio
	if city_ledger_account:
		filters["city_ledger_account"] = city_ledger_account
	rows = frappe.get_all(
		"Allowance Request", filters=filters,
		fields=["name", "serial", "kind", "city_ledger_account", "folio",
		        "reservation", "amount", "gst_rate",
		        "reason_code", "reason", "status", "requested_by",
		        "requested_on", "channel", "decided_by", "decided_on",
		        "decision_note"],
		order_by="requested_on desc", limit_page_length=200)
	stays = {r.name: r for r in frappe.get_all(
		"Reservation",
		filters={"name": ["in", list({r.reservation for r in rows if r.reservation}) or [""]]},
		fields=["name", "guest_name", "room"])}
	folios = {f.name: f for f in frappe.get_all(
		"Folio", filters={"name": ["in", list({r.folio for r in rows}) or [""]]},
		fields=["name", "status", "bill_to_name"])}
	people = {u.name: u for u in frappe.get_all(
		"User", filters={"name": ["in", list({r.decided_by for r in rows if r.decided_by}) or [""]]},
		fields=["name", "full_name", "kamra_job_title"])}
	for r in rows:
		s = stays.get(r.reservation) or {}
		f = folios.get(r.folio) or {}
		u = people.get(r.decided_by) or {}
		r.update(guest_name=s.get("guest_name"), room=s.get("room"),
		         folio_status=f.get("status"),
		         bill_to_name=f.get("bill_to_name"),
		         decided_by_name=u.get("full_name"),
		         decided_by_title=u.get("kamra_job_title"))
	from kamra.credit import _is_agent
	return {"requests": rows,
	        "can_decide": not _is_agent() and _may_approve_allowance(property)}


@frappe.whitelist()
@require_perm("Folio", "handle_allowances")
def allowance_voucher(allowance_request: str):
	"""The printable allowance voucher for a posted allowance, by request
	name or serial: who asked, the manager who approved it with their PIN,
	and what it took off the bill. Rejected or waiting requests have none."""
	name = frappe.db.get_value("Allowance Request",
	                           {"serial": allowance_request}) or allowance_request
	if not frappe.db.exists("Allowance Request", name):
		frappe.throw(_("No such allowance."), frappe.DoesNotExistError)
	req = frappe.get_doc("Allowance Request", name)
	assert_property_access(req.property)
	if req.status != "Approved" or not req.serial:
		frappe.throw(_("Only a posted allowance has a voucher."))
	prop = frappe.get_doc("Property", req.property)
	stay = frappe.db.get_value("Reservation", req.reservation,
	                           ["guest_name", "room"], as_dict=True) or {}
	line = frappe.db.get_value(
		"Folio Charge", {"parent": req.folio, "allowance_serial": req.serial},
		["amount", "gst_amount", "total"], as_dict=True) or {}
	from frappe.utils import get_fullname
	approver_roles = frappe.get_roles(req.decided_by) if req.decided_by else []
	role = next((r for r in _allowance_approver_roles(req.property)
	             + ("System Manager",) if r in approver_roles), None)
	title = (frappe.db.get_value("User", req.decided_by, "kamra_job_title")
	         if req.decided_by else None)
	return {
		"property": {
			"property_name": prop.property_name,
			"address": ", ".join(p for p in (prop.address_line, prop.city,
			                                 prop.state, prop.pincode) if p),
			"phone": prop.phone,
		},
		"name": req.name, "serial": req.serial,
		"posted_on": str(req.decided_on or req.modified),
		"folio": req.folio,
		"bill_to_name": frappe.db.get_value("Folio", req.folio, "bill_to_name"),
		"reservation": req.reservation,
		"guest_name": stay.get("guest_name"),
		"room": frappe.db.get_value("Room", stay.get("room"), "room_number")
		if stay.get("room") else None,
		"amount": flt(req.amount), "gst_rate": flt(req.gst_rate),
		"tax": abs(flt(line.get("gst_amount"))),
		"total": abs(flt(line.get("total"))) or flt(req.amount),
		"reason_code": req.reason_code, "reason": req.reason,
		"requested_by": req.requested_by,
		"requested_by_name": get_fullname(req.requested_by),
		"requested_on": str(req.requested_on or ""),
		"channel": req.channel,
		"approved_by": req.decided_by,
		"approved_by_name": get_fullname(req.decided_by) if req.decided_by else None,
		"approved_by_role": role,
		# the staff job title from Staff & access, or the role when unset
		"approved_by_title": title or role,
		# every approval since vouchers began is signed with the PIN
		"approved_with_pin": bool(req.decided_by),
		"approved_on": str(req.decided_on or ""),
	}


@frappe.whitelist()
@require_perm("Folio", "handle_allowances")
def allowance_approvers(property: str):
	"""Managers who can approve an allowance on the spot here (role from
	the property setting, cashier PIN set). Names only."""
	assert_property_access(property)
	from kamra.authz import supervisors_for
	return supervisors_for(property, roles=_allowance_approver_roles(property))


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def part_settle_folio(folio: str, pin: str | None = None):
	"""Interim invoice mid-stay: freeze the paid folio, open a fresh one."""
	_pin_guard(folio, pin)
	from kamra.folio import part_settle as _settle
	out = _settle(folio)
	log_row("part_settle", "Folio", folio, None,
	        f"Interim invoice {out['invoice_number']}; the stay goes on with {out['new_folio']}")
	return out


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def cancel_invoice(folio: str, reason: str, pin: str | None = None):
	"""Void an invoice into the register and reopen the folio for correction."""
	_pin_guard(folio, pin)
	from kamra.folio import cancel_invoice as _cancel
	out = _cancel(folio, reason)
	from kamra.savings import log_action
	log_action("cancel_invoice", "Folio", folio,
	           rationale=f"Invoice {out['cancelled']} cancelled: {reason}")
	return out


def _deposit_labels(doc) -> dict:
	"""{reservation: "room · guest"} for the deposit lines on this bill that
	belong to a stay whose own guest bill this isn't."""
	stays = {p.get("deposit_reservation") for p in doc.payments} - {None, ""}
	if (doc.folio_type or "Guest") == "Guest":
		stays.discard(doc.reservation)
	out = {}
	for stay in stays:
		res = frappe.db.get_value("Reservation", stay, ["room", "guest_name"], as_dict=True)
		if not res:
			continue
		number = res.room and frappe.db.get_value("Room", res.room, "room_number")
		out[stay] = " · ".join(x for x in (number, res.guest_name) if x)
	return out


@frappe.whitelist()
@require_perm("Folio", "bill")
def folio_invoice(folio: str):
	"""Everything the bill needs to print itself.

	A tax invoice is a legal document, not a screenshot of a table: the
	service code belongs on each LINE (a room night, a restaurant cover
	and a laundry bag are three different supplies), the tax has to be
	named the way the country names it, the total has to appear in words,
	and the guest wants a summary by what they bought before they read
	forty lines. All of that is assembled here so every surface that
	prints a bill - the folio screen, a PDF, an email - agrees.

	Statement fields (stable for integrations):

	- `lines`: each charge line: row, posting_date, stay_date,
	  charge_type, description, qty, rate, amount (pre-tax), gst_rate,
	  gst_amount, total, service_code, transaction_code, gl_code (as
	  posted), corrects_row (a correction's original line), reservation,
	  is_alcohol, auto_posted, extra_bed (1 on the extra bed's part of a
	  room night and on the levy on it)
	- `payments`: row, posting_date, payment_kind, mode, amount (refunds
	  negative), reference, currency, fx_amount, exchange_rate,
	  transaction_code, gl_code, refund_of (the payment a refund is against),
	  move_group (payments sharing one move to another bill together; null
	  for one that stays), deposit_of (the room and guest a security deposit
	  line belongs to, when this bill isn't theirs; else null)
	- `statement`: lines and payments in date order: date, row, kind
	  (Charge or the payment kind), charge_type, description, reference,
	  method, transaction_code, gl_code, charges, credits, tax, balance
	  (running)
	- `tax_summary`: per rate, taxable, total_tax and the country's parts
	- `levy_total`: null where the bill carries no levy, else rows (the levy
	  lines), totals (label, percent, amount, on) and subtotal
	- `levy_combined`: this person reads bills with each levy as one total
	- `allocations`: company payments that cleared this bill: payment,
	  account, posting_date, reference, amount
	- `folio`, `bill_to`, `guest`, `stay`, `property`, `document`
	"""
	from kamra import localization as loc

	from kamra.bill_levy import combined_for_user, levy_totals
	from kamra.pricing import levy_for_screen, rates_include_tax
	from kamra.ledger import calc_digits
	doc = frappe.get_doc("Folio", folio)
	prop = frappe.get_doc("Property", doc.property)
	# an Account folio (raised on a company's AR account) has no stay
	res = frappe.get_doc("Reservation", doc.reservation) if doc.reservation else None
	pack = loc.pack_for(doc.property)
	_loc_ctx = pack.invoice_context(prop)

	# B2B: corporate bookings carry the buyer's GSTIN on the invoice.
	from kamra.folio import invoice_company
	bill_to = None
	bill_company = invoice_company(doc)
	if bill_company:
		company = frappe.db.get_value(
			"Corporate Account", bill_company, ["company_name", "gstin"], as_dict=True)
		if company:
			bill_to = {"name": company.company_name, "gstin": company.gstin}

	if doc.get("bill_to_name"):
		bill_to = {"name": doc.bill_to_name, "gstin": None}
	buyer_tax_id = (bill_to or {}).get("gstin")
	split = loc.tax_split(pack, prop, buyer_tax_id)

	# per-line service codes + a summary of what was actually bought
	from kamra.tax_split import line_split, split_parts
	lines, by_rate, by_head = [], {}, {}
	for c in doc.charges:
		code = loc.service_code_for(pack, prop, c.charge_type)
		lines.append({
			"row": c.name, "posting_date": str(c.posting_date),
			"charge_type": c.charge_type, "description": c.description,
			"qty": c.qty, "rate": c.rate, "amount": c.amount,
			"gst_rate": c.gst_rate, "gst_amount": c.gst_amount,
			"total": c.total, "is_alcohol": c.is_alcohol,
			"auto_posted": c.auto_posted,
			"service_code": (code or {}).get("value"),
			"transaction_code": c.get("transaction_code"),
			"gl_code": c.get("gl_code"),
			"corrects_row": c.get("corrects_row"),
			"reservation": c.get("reservation"),
			"stay_date": str(c.stay_date) if c.get("stay_date") else None,
			"extra_bed": int(c.get("extra_bed") or 0),
			"tax_split": c.get("tax_split"),
			"tax_exempted_rate": c.get("tax_exempted_rate"),
		})
		parts = line_split(c)
		if parts:
			for rate, taxable, tax in split_parts(c.amount or 0, parts):
				slot = by_rate.setdefault(float(rate), {"taxable": 0.0, "tax": 0.0})
				slot["taxable"] += float(taxable)
				slot["tax"] += float(tax)
		else:
			key = float(c.gst_rate or 0)
			slot = by_rate.setdefault(key, {"taxable": 0.0, "tax": 0.0})
			slot["taxable"] += float(c.amount or 0)
			slot["tax"] += float(c.gst_amount or 0)
		# the guest's bill calls an allowance what it is to them: a discount
		head_name = "Discount" if c.charge_type == "Allowance" else (c.charge_type or "Other")
		if c.get("extra_bed") and c.charge_type == "Room":
			head_name = "Extra bed"
		head = by_head.setdefault(
			head_name,
			{"head": head_name, "amount": 0.0, "tax": 0.0,
			 "total": 0.0, "lines": 0, "service_code": (code or {}).get("value")})
		head["amount"] += float(c.amount or 0)
		head["tax"] += float(c.gst_amount or 0)
		head["total"] += float(c.total or 0)
		head["lines"] += 1

	settled = bool(doc.invoice_number)
	is_frozen = settled or doc.status == "Closed"
	# what the tax authority requires ON the bill (ZATCA: QR + Arabic title)
	statutory = loc.invoice_print_block(
		pack, "Folio", doc.name, doc.invoice_number) if settled else None
	from kamra import payment_moves
	moves_with = payment_moves.groups(doc)
	deposit_of = _deposit_labels(doc)
	payments = [{
		"row": p.name, "posting_date": str(p.posting_date),
		"move_group": moves_with[p.name],
		"deposit_of": deposit_of.get(p.get("deposit_reservation")),
		"payment_kind": p.payment_kind, "mode": p.mode,
		"amount": p.amount, "reference": p.reference,
		"currency": p.currency, "fx_amount": p.get("fx_amount"),
		"exchange_rate": p.get("exchange_rate"),
		"transaction_code": p.get("transaction_code"),
		"gl_code": p.get("gl_code"), "refund_of": p.get("refund_of"),
	} for p in doc.payments]
	return {
		"folio": doc.as_dict(),
		"lines": lines,
		"payments": payments,
		"statement": _folio_statement(lines, payments, calc_digits(doc.property)),
		"allocations": _folio_allocations(doc.name),
		"bill_to": bill_to,
		"statutory": statutory,
		"document": {
			# a bill before settlement is provisional and must say so - the
			# invoice number only exists once the folio closes
			"title": (statutory or {}).get("title") or (
				_(loc.invoice_title(pack)) if settled else _("Provisional Bill")),
			"title_local": (statutory or {}).get("title_ar"),
			"is_final": settled,
			"number": doc.invoice_number or doc.name,
			"date": str(doc.closed_on or "")[:10] or nowdate(),
			"amount_in_words": loc.amount_in_words(pack, prop, doc.grand_total),
			"footer": _loc_ctx.get("footer"),
			# the hotel's own lines under the statutory one - CIN, bank
			# details for a transfer
			"invoice_footer": prop.get("invoice_footer"),
			"service_code_label": (_loc_ctx.get("service_code") or {}).get(
				"label", "SAC"),
		},
		"property": {
			"name": prop.property_name, "legal_name": prop.legal_name,
			"logo_url": prop.get("logo_url"),
			"address_line": prop.address_line, "city": prop.city,
			"state": prop.state, "pincode": prop.pincode,
			"address": ", ".join(filter(None, [prop.address_line, prop.city,  # nosemgrep: frappe-no-functional-code -- filter(None, ...) drops empty address parts; equivalent to a comprehension
			                                   prop.state, prop.pincode])),
			"gstin": prop.gstin, "phone": prop.phone, "email": prop.email,
			"website": prop.get("website"),
			# country pack owns the service code + place-of-supply rule
			"sac": _loc_ctx["sac"],
			"place_of_supply": _loc_ctx["place_of_supply"],
			"tax_label": _loc_ctx["tax_label"],
			"tax_id_label": _loc_ctx["tax_id_label"],
			"tax_note": loc.invoice_tax_note(pack),
		},
		"guest": _invoice_guest(res, frozen_name=doc.guest_name if is_frozen else None) if res else {"name": doc.guest_name},
		"stay": {"reservation": None, "company": bill_company} if not res else {
			"reservation": res.name,
			"check_in": str(res.check_in_date),
			"check_out": str(res.check_out_date),
			"arrival": str(res.get("actual_check_in") or "") or None,
			"departure": str(res.get("actual_check_out") or "") or None,
			"nights": res.nights, "room": res.room,
			"room_type": res.room_type,
			"adults": res.adults, "children": res.children,
			"pax": int(res.adults or 0) + int(res.children or 0),
			"meal_plan": res.get("meal_plan"),
			"company": res.company,
			"group_booking": res.get("group_booking"),
			"booked_by_name": res.get("booked_by_name"),
			"booked_by_phone": res.get("booked_by_phone"),
			"contact_preference": res.get("contact_preference"),
		},
		# the levy added up, for the switch on the bill
		"levy_total": levy_totals(doc, prop),
		"levy_combined": combined_for_user(),
		# where staff choose the levy on a charge they post
		"levy": levy_for_screen(doc.property),
		# a charge typed at the desk starts as the property quotes its rates
		"rates_include_tax": rates_include_tax(doc.property),
		"summary_by_head": sorted(by_head.values(), key=lambda h: -h["total"]),
		"tax_summary": [
			{"rate": rate, "taxable": v["taxable"], "total_tax": v["tax"],
			 "parts": [{"label": label.upper(),
			            "rate": round(rate * float(share), 4),
			            "amount": v["tax"] * float(share)}
			           for label, share in loc.tax_parts(pack, prop, buyer_tax_id, rate)]}
			for rate, v in sorted(by_rate.items())
		],
		# kept for callers written against the pre-v2 shape
		"gst_summary": [
			{"rate": rate, "taxable": v["taxable"],
			 "cgst": v["tax"] * float(split[0][1]),
			 "sgst": v["tax"] * float(split[-1][1]),
			 "total_tax": v["tax"]}
			for rate, v in sorted(by_rate.items())
		],
	}


def _folio_statement(lines: list, payments: list,
                     digits: int = 2) -> list[dict]:
	"""Charges and payments in date order with a running balance: charges
	(with tax) and refunds in `charges`, payments, allowances and reversals
	in `credits`."""
	rows = []
	for ln in lines:
		total = round(float(ln["total"] or 0), digits)
		rows.append((ln["posting_date"], 0, {
			"date": ln["posting_date"], "row": ln["row"], "kind": "Charge",
			"charge_type": ln["charge_type"], "description": ln["description"],
			"reference": ln.get("corrects_row"), "method": None,
			"transaction_code": ln["transaction_code"], "gl_code": ln["gl_code"],
			"charges": max(total, 0), "credits": max(-total, 0),
			"tax": round(float(ln["gst_amount"] or 0), digits)}))
	for p in payments:
		amt = round(float(p["amount"] or 0), digits)
		rows.append((p["posting_date"], 1, {
			"date": p["posting_date"], "row": p["row"], "kind": p["payment_kind"],
			"charge_type": None, "description": f"{p['payment_kind']} {p['mode'] or ''}".strip(),
			"reference": p["reference"], "method": p["mode"],
			"transaction_code": p["transaction_code"], "gl_code": p["gl_code"],
			"charges": max(-amt, 0), "credits": max(amt, 0), "tax": 0.0}))
	balance, out = 0.0, []
	for _d, _o, r in sorted(rows, key=lambda x: (x[0], x[1])):
		balance = round(balance + r["charges"] - r["credits"], digits)
		out.append({**r, "balance": balance})
	return out


def _folio_allocations(folio: str) -> list[dict]:
	"""Company payments (city ledger) that cleared this bill, and how much
	of each."""
	from kamra.ledger import calc_digits, cent_tol
	digits = calc_digits(frappe.db.get_value("Folio", folio, "property"))
	by_payment: dict[str, float] = {}
	for e in frappe.get_all("Folio Ledger Entry", filters={
			"folio": folio, "source_doctype": "City Ledger Entry"},
			fields=["source_name", "credit", "debit"]):
		by_payment[e.source_name] = by_payment.get(e.source_name, 0.0) + \
			float(e.credit or 0) - float(e.debit or 0)
	if not by_payment:
		return []
	cle = {c.name: c for c in frappe.get_all(
		"City Ledger Entry", filters={"name": ("in", list(by_payment)), "kind": "Payment"},
		fields=["name", "account", "posting_date", "reference"])}
	return [{"payment": n, "account": cle[n].account,
	         "posting_date": str(cle[n].posting_date),
	         "reference": cle[n].reference, "amount": round(a, digits)}
	        for n, a in by_payment.items() if n in cle and abs(a) > cent_tol(0.005, digits)]


def _invoice_guest(res, frozen_name: str | None = None) -> dict:
	"""Who the bill is addressed to, as the guest register knows them -
	nationality included, because a foreign guest's invoice needs it and
	so does the police report."""
	g = frappe.db.get_value(
		"Guest", res.guest,
		["full_name", "phone", "email", "nationality", "address_line",
		 "city", "id_type", "id_number"], as_dict=True) or {}
	return {
		"guest_id": res.guest,
		"name": frozen_name or g.get("full_name") or res.guest_name,
		"phone": g.get("phone"), "email": g.get("email"),
		"nationality": g.get("nationality"),
		"address": ", ".join(filter(None, [g.get("address_line"), g.get("city")])),  # nosemgrep: frappe-no-functional-code -- drops empty address parts
		"id_type": g.get("id_type"),
	}


@frappe.whitelist()
@require_perm("Night Audit Run", "run_audit")
def run_night_audit(property: str, business_date: str | None = None,
                    acknowledge=None, note: str | None = None):
	"""Close the current business date. Refused while a blocking pre-check
	(kamra.night_audit.night_audit_precheck) has items, unless each is
	listed in `acknowledge` (check keys) with a `note` giving the reason."""
	# Night audit is a front-desk / night-auditor ritual, not admin-only.
	from kamra.folio import run_night_audit as _run
	from kamra.night_audit import record_run
	return record_run(property, "Manual", lambda: _run(
		property, business_date, acknowledge=acknowledge, note=note, mode="manual"))


@frappe.whitelist()
@require_perm("Night Audit Run", "configure")
def gstr1_rows(from_date: str, to_date: str, property: str | None = None):
	"""Invoice-level rows for a GSTR-1 style export (v0: B2C summary).
	Filter by property - each GSTIN files its own return. The return is the
	India pack's: a property elsewhere is refused, and without a property
	only the user's India properties are included."""
	from kamra import localization as loc
	if property:
		return loc.tax_return_rows(loc.pack_for(property), property,
		                           from_date, to_date)
	scope = _property_scope()
	names = scope[1] if scope else frappe.get_all("Property", pluck="name")
	india = loc.pack_for_country("India")
	return loc.tax_return_rows(india, [p for p in names if loc.pack_for(p) is india],
	                           from_date, to_date)


@frappe.whitelist()
@require_perm("Guest", "handle_guests")
def guests_with_stats(search: str | None = None):
	"""Guest list with stay stats - the CRM index. Searches by name
	(accent/typo-tolerant), guest ID, exact full CPF/government ID or visa
	number, and (when permitted) phone or email. Raw document numbers are not
	returned."""
	from kamra.authz import guest_scope_sql
	from kamra.guest_contact import can_view_contact
	from kamra.reservation_search import (
		normalize_identifier,
		score_guest_match,
		sql_normalized_expr,
		strip_accents,
	)
	allow_contact = bool(can_view_contact())
	scope_sql, params = guest_scope_sql("g")
	base_where = f"WHERE {scope_sql}"
	where = base_where
	join_scope = (" AND r.property IN %(scope_properties)s"
	              if "scope_properties" in params else "")
	q_raw = str(search or "").strip()
	if q_raw:
		params["q"] = f"%{q_raw}%"
		or_clauses = [
			"g.full_name LIKE %(q)s",
			"g.name LIKE %(q)s",
		]
		if allow_contact:
			or_clauses.extend(("g.phone LIKE %(q)s", "g.email LIKE %(q)s"))
		norm_q = normalize_identifier(q_raw)
		if len(norm_q) >= 4:
			params["norm_q_exact"] = norm_q
			or_clauses.append(f"{sql_normalized_expr('g.id_number')} = %(norm_q_exact)s")
			or_clauses.append(f"{sql_normalized_expr('g.visa_number')} = %(norm_q_exact)s")
			if allow_contact:
				params["norm_q"] = f"%{norm_q}%"
				or_clauses.append(f"{sql_normalized_expr('g.phone')} LIKE %(norm_q)s")
		where += f" AND ({' OR '.join(or_clauses)})"
	rows = frappe.db.sql(  # nosemgrep: frappe-sql-format-injection -- values are parameterized; interpolated text is a constant or whitelisted identifier, not user input
		f"""
		SELECT
			g.name, g.full_name, g.phone, g.email, g.vip,
			COUNT(r.name) AS bookings,
			SUM(CASE WHEN r.status IN ('Checked In','Checked Out') THEN 1 ELSE 0 END) AS stays,
			-- a no-show or cancellation never stayed: no nights, value or last stay
			COALESCE(SUM(CASE WHEN r.status NOT IN ('Cancelled','No Show') THEN r.nights ELSE 0 END), 0) AS nights,
			COALESCE(SUM(CASE WHEN r.status NOT IN ('Cancelled','No Show') THEN r.amount_after_tax ELSE 0 END), 0) AS lifetime_value,
			MAX(CASE WHEN r.status IN ('Checked In','Checked Out') THEN r.check_in_date END) AS last_stay
		FROM `tabGuest` g
		LEFT JOIN `tabReservation` r ON r.guest = g.name{join_scope}
		{where}
		GROUP BY g.name
		ORDER BY lifetime_value DESC, g.modified DESC
		LIMIT 200
		""",
		params,
		as_dict=True,
	)
	if not rows and q_raw:
		q_clean = strip_accents(q_raw)
		tokens = q_clean.split()
		if tokens and all(t.isalpha() and len(t) >= 4 for t in tokens):
			fb_params = {k: v for k, v in params.items() if k not in ("q", "norm_q", "norm_q_exact")}
			candidates = frappe.db.sql(  # nosemgrep: frappe-sql-format-injection -- values are parameterized; interpolated scope clause is constant from authz
				f"""
				SELECT
					g.name, g.full_name, g.phone, g.email, g.vip,
					COUNT(r.name) AS bookings,
					SUM(CASE WHEN r.status IN ('Checked In','Checked Out') THEN 1 ELSE 0 END) AS stays,
					COALESCE(SUM(CASE WHEN r.status != 'Cancelled' THEN r.nights ELSE 0 END), 0) AS nights,
					COALESCE(SUM(CASE WHEN r.status != 'Cancelled' THEN r.amount_after_tax ELSE 0 END), 0) AS lifetime_value,
					MAX(r.check_in_date) AS last_stay
				FROM `tabGuest` g
				LEFT JOIN `tabReservation` r ON r.guest = g.name{join_scope}
				{base_where}
				GROUP BY g.name
				ORDER BY lifetime_value DESC, g.modified DESC
				LIMIT 400
				""",
				fb_params,
				as_dict=True,
			)
			scored = [(score_guest_match(q_raw, g, include_contact=allow_contact), g) for g in candidates]
			scored = [item for item in scored if item[0] > 0]
			scored.sort(key=lambda item: -item[0])
			rows = [item[1] for item in scored[:50]]
	return rows


@frappe.whitelist()
@require_perm("Guest", "handle_guests")
def guest_search(q: str):
	"""Typeahead for attaching a booking to an existing profile (name, guest ID,
	exact full CPF/government ID or visa number, and permitted phone/email)."""
	q = (q or "").strip()
	if len(q) < 2:
		return []
	from kamra.authz import guest_scope_sql
	from kamra.guest_contact import can_view_contact
	from kamra.reservation_search import normalize_identifier, sql_normalized_expr
	allow_contact = bool(can_view_contact())
	scope_sql, params = guest_scope_sql("g")
	params["q"] = f"%{q}%"
	or_clauses = [
		"g.full_name LIKE %(q)s",
		"g.name LIKE %(q)s",
	]
	if allow_contact:
		or_clauses.extend(("g.phone LIKE %(q)s", "g.email LIKE %(q)s"))
	norm_q = normalize_identifier(q)
	if len(norm_q) >= 4:
		params["norm_q_exact"] = norm_q
		or_clauses.append(f"{sql_normalized_expr('g.id_number')} = %(norm_q_exact)s")
		or_clauses.append(f"{sql_normalized_expr('g.visa_number')} = %(norm_q_exact)s")
		if allow_contact:
			params["norm_q"] = f"%{norm_q}%"
			or_clauses.append(f"{sql_normalized_expr('g.phone')} LIKE %(norm_q)s")
	return frappe.db.sql(  # nosemgrep: frappe-sql-format-injection -- values are parameterized; interpolated clauses are internal constants
		f"""
		SELECT g.name, g.full_name, g.phone, g.email, g.vip, g.blacklisted,
		       g.blacklist_reason,
		       COUNT(r.name) AS stays, MAX(r.check_in_date) AS last_stay
		FROM `tabGuest` g
		LEFT JOIN `tabReservation` r
		       ON r.guest = g.name AND r.status IN ('Checked In', 'Checked Out')
		WHERE ({' OR '.join(or_clauses)}) AND {scope_sql}
		GROUP BY g.name
		ORDER BY stays DESC, g.modified DESC
		LIMIT 8
		""",
		params, as_dict=True,
	)


@frappe.whitelist()
@require_perm("Guest", "handle_guests")
def guest_alert(guest: str | None = None, phone: str | None = None):
	"""Is the guest a booking would attach to blacklisted? The desk asks
	before booking so the warning shows up front, not as a refusal at the
	end. The chosen profile, else the profile with this phone number (which
	create_booking reuses only when the typed name matches too)."""
	from kamra import phone as phone_mod
	name = guest
	if not name and phone:
		# a blacklisted profile on this number first: it is the one a booking meets
		listed = _blacklisted_by_phone(phone)
		name = listed[0].name if listed else frappe.db.get_value(
			"Guest", {"phone": phone_mod.matching(phone)})
	if not name:
		return {"guest": None, "blacklisted": 0, "blacklist_reason": None}
	g = frappe.db.get_value(
		"Guest", name, ["name", "full_name", "blacklisted", "blacklist_reason"],
		as_dict=True)
	if not g:
		return {"guest": None, "blacklisted": 0, "blacklist_reason": None}
	from kamra.authz import can_see_guest
	visible = can_see_guest(g.name)
	return {
		"guest": g.name if visible else None,
		"full_name": g.full_name if visible else None,
		"blacklisted": 1 if g.blacklisted else 0,
		"blacklist_reason": g.blacklist_reason if visible else None,
		"can_override": 1 if _is_admin() else 0,
	}


def _is_admin() -> bool:
	from kamra.authz import ADMIN
	return bool(set(ADMIN) & set(frappe.get_roles()))


@frappe.whitelist(methods=["POST"])
@require_perm("Guest", "configure", scope={"guest": "Guest"})
def set_guest_blacklist(guest: str, blacklisted: int, reason: str):
	"""Blacklist a guest, or lift it. Hotel Admin only; a reason is required
	either way and lands in the activity log with the before/after."""
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("A reason is required."))
	flag = 1 if cint(blacklisted) else 0
	before = frappe.db.get_value(
		"Guest", guest, ["blacklisted", "blacklist_reason"], as_dict=True)
	if before is None:
		frappe.throw(_("Guest profile {0} not found.").format(guest))
	frappe.db.set_value("Guest", guest, {
		"blacklisted": flag,
		# the standing reason is the one that put them on the list
		"blacklist_reason": reason[:500] if flag else None,
	})
	last_property = frappe.db.get_value(
		"Reservation", {"guest": guest}, "property", order_by="creation desc")
	from kamra.savings import log_action
	log_action(
		action_type="guest_blacklisted" if flag else "guest_blacklist_removed",
		reference_doctype="Guest",
		reference_name=guest,
		property=last_property,
		rationale=reason,
		before_snapshot={"blacklisted": cint(before.blacklisted),
		                 "blacklist_reason": before.blacklist_reason},
		after_snapshot={"blacklisted": flag,
		                "blacklist_reason": reason if flag else None},
	)
	return {"guest": guest, "blacklisted": flag,
	        "blacklist_reason": reason if flag else None}


@frappe.whitelist()
@require_perm("Guest", "configure", scope={"source": "Guest", "target": "Guest"})
def merge_guests(source: str, target: str):
	"""Merge a duplicate profile into the surviving one: every record, log
	entry and file that hangs from it is repointed, missing details are copied
	over, and the duplicate is deleted. Money is untouched - folios keep their
	lines and totals."""
	from frappe.model.rename_doc import (
		get_link_fields,
		rename_dynamic_links,
		update_attachments,
		update_link_field_values,
	)

	if source == target:
		frappe.throw("Pick two different profiles to merge.")
	# every field that points at a Guest, custom fields included: the delete
	# below refuses a profile anything still names, so no hand-kept list
	links = get_link_fields("Guest")
	tables = [(f["parent"], f["fieldname"]) for f in links if not f["issingle"]]
	# the merge repoints both guests' records chain-wide, so a property-limited
	# caller may merge only guests with no records at another property (the
	# scope check above passes on one shared property)
	from kamra.authz import restricted_properties
	allowed = restricted_properties()
	if allowed is not None:
		guests = ("in", [source, target])
		named = [(doctype, {field: guests}) for doctype, field in tables]
		named.append(("Agent Action Log",
		              {"reference_doctype": "Guest", "reference_name": guests}))
		props = set()
		for doctype, filters in named:
			if frappe.get_meta(doctype).has_field("property"):
				props |= set(frappe.get_all(doctype, filters=filters,
				                            pluck="property", distinct=True))
		if props - allowed - {None, ""}:
			frappe.throw(_("One of these guests also has records at a property you "
			               "don't manage. Ask an admin with access to every property "
			               "to merge them."), frappe.PermissionError)
	src = frappe.get_doc("Guest", source)
	dst = frappe.get_doc("Guest", target)

	moved = {}
	for doctype, field in tables:
		rows = frappe.db.count(doctype, {field: source})
		if rows:
			moved[doctype] = moved.get(doctype, 0) + rows
	# the same three steps Frappe's own merge takes
	update_link_field_values(links, source, target, "Guest")
	# a dynamic-link map kept from before this guest had a log entry would miss
	# it (Frappe 16.50 keeps one for the whole process), so build it afresh
	frappe.local.dynamic_link_map = None
	rename_dynamic_links("Guest", source, target)  # activity log, comments
	update_attachments("Guest", source, target)  # ID scans and photos
	# denormalized guest_name on stays and bills follows the survivor
	for doctype in ("Reservation", "Folio"):
		frappe.db.sql(  # nosemgrep: frappe-sql-format-injection -- values are parameterized; interpolated text is a constant or whitelisted identifier, not user input
			f"UPDATE `tab{doctype}` SET guest_name = %s WHERE guest = %s",
			(dst.full_name, target))

	# fill the survivor's blanks from the duplicate; strictest flags win
	for field in ("phone", "email", "id_type", "id_number", "nationality",
	              "address_line", "city", "guest_notes",
	              "id_file", "address_proof_file", "photo", "visa_file"):
		if not dst.get(field) and src.get(field):
			dst.set(field, src.get(field))
	if src.vip:
		dst.vip = 1
	if src.blacklisted:
		dst.blacklisted = 1
		dst.blacklist_reason = dst.blacklist_reason or src.blacklist_reason
	dst.save(ignore_permissions=True)
	# a later opt-out on the duplicate stands; a merge never turns consent on
	if (dst.marketing_consent and not src.marketing_consent and src.marketing_consent_date
			and (not dst.marketing_consent_date
			     or src.marketing_consent_date > dst.marketing_consent_date)):
		from kamra.privacy import set_marketing_consent
		set_marketing_consent(target, 0, src.marketing_consent_source or "Desk")
	frappe.delete_doc("Guest", source, ignore_permissions=True)

	from kamra.savings import log_action
	log_action("merge_guests", "Guest", target,
	           rationale=f"Merged {source} into {target}: "
	                     + ", ".join(f"{k}×{v}" for k, v in moved.items()))
	return {"target": target, "moved": moved}


# The documents of ONE booking that name its guest, repointed when the booking
# changes guest. A WhatsApp message stays with the person it was sent to.
_BOOKING_GUEST_DOCS = ("Folio", "Security Deposit", "Service Ticket", "POS Order",
                       "Recreation Visit")
_GUEST_CHANGE_CLOSED = ("Checked In", "Checked Out", "Cancelled", "No Show")


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def change_booking_guest(reservation: str, guest: str | None = None,
                         guest_name: str | None = None, phone: str | None = None,
                         reason: str | None = None,
                         blacklist_override_reason: str | None = None) -> dict:
	"""A different person turns up for a booking made under someone else's
	name or number: move the booking to them, before check-in.

	Pass `guest` (an existing profile) or `guest_name` + `phone` (a new
	person). A new name and phone that match an existing profile reuse it, as
	a booking does; otherwise a new profile is made. (A typed number that is
	blacklisted is refused, without naming the profile to someone who may not
	see it; a Hotel Admin's reason books the name typed.) The booking, and its own
	folio, deposits, tickets and orders, now name the new guest and nothing
	else changes: the old profile and its other stays are untouched, folio
	lines and totals stay, the ID documents and photos stay with the old
	profile, and WhatsApp messages already sent stay with the person they went
	to. A pre-check-in link or form the old guest already used is cleared, and
	so is the ID scan they uploaded for this booking (the file is deleted), so
	their link stops working and the new guest starts again. People they listed
	in online check-in are removed from the stay, unless the desk has since
	confirmed one (an age, an ID scan or a photo).

	Refused once the guest has checked in, checked out or the booking is
	cancelled, and for a blacklisted guest unless a Hotel Admin gives a
	reason (`blacklist_override_reason`). The change is commented on the
	booking and logged."""
	from kamra.authz import can_see_guest, hidden_blacklist_message
	from kamra.crs import assert_property_access
	from kamra.savings import log_action
	res = frappe.get_doc("Reservation", reservation)
	assert_property_access(res.property)
	if res.status in _GUEST_CHANGE_CLOSED:
		frappe.throw(_("The guest can only be changed before check-in. This booking is {0}.")
		             .format(_(res.status)))
	old = res.guest
	profiles_before = frappe.db.count("Guest")
	if guest:
		if not frappe.db.exists("Guest", guest):
			frappe.throw(_("Guest {0} was not found.").format(guest))
		new = guest
	else:
		name = (guest_name or "").strip()
		if not name:
			frappe.throw(_("Type the new guest's name, or pick an existing guest."))
		new = _guest_for_booking(name, phone, res.property, blacklist_override_reason)
	if new == old:
		frappe.throw(_("That is already the guest on this booking."))
	flagged, why = frappe.db.get_value("Guest", new, ["blacklisted", "blacklist_reason"]) or (0, None)
	if flagged:
		if not (blacklist_override_reason or "").strip():
			frappe.throw(
				_("Guest {0} is blacklisted{1}. Only a Hotel Admin can book a "
				  "blacklisted guest, with a reason.").format(
					frappe.db.get_value("Guest", new, "full_name"), f" - {why}" if why else "")
				if can_see_guest(new) else hidden_blacklist_message(),
				title=_("Blacklisted guest"))
		_blacklist_gate(new, res.property, blacklist_override_reason)

	was = (res.guest_name, frappe.db.get_value("Guest", old, "phone") if old else None)
	now = frappe.db.get_value("Guest", new, ["full_name", "phone"], as_dict=True)
	res.guest, res.guest_name = new, now.full_name
	# a link or form the old guest already used must not carry over to the new one
	# (db_set: few roles write these two on the form, and the history every
	# reader of the booking gets must not hold them)
	if res.get("precheckin_token"):
		res.db_set("precheckin_token", frappe.generate_hash(length=32), update_modified=False)
	if res.get("precheckin_status") in ("Submitted", "Verified"):
		res.db_set("precheckin_signature", None, update_modified=False)
		res.update({"precheckin_status": "Not Started", "precheckin_on": None,
		            "precheckin_consent": 0,
		            "precheckin_verified_by": None, "precheckin_verified_on": None})
	# the old guest's stay-only answers and booker email must not follow the
	# new person: the card, the next check-in link and the pre-arrival mail
	# would otherwise still name the first guest. db_set, like the token:
	# a save would copy the passport number and email into the booking history.
	if res.get("precheckin_details"):
		res.db_set("precheckin_details", None, update_modified=False)
	if res.get("foreign_guest_details"):
		res.db_set("foreign_guest_details", None, update_modified=False)
	if res.get("booked_by_email"):
		res.db_set("booked_by_email", None, update_modified=False)
	res.precheckin_link_sent = None
	# the people the old guest listed in online check-in leave with them, unless
	# the desk has since confirmed one at the counter (an age, an ID scan or a
	# photo): that person is here, and an age also decides who stays free
	def only_listed_online(o):
		return o.get("from_precheckin") and not (o.age or o.get("id_file") or o.get("photo"))
	left = [o for o in res.get("occupants") or [] if only_listed_online(o)]
	if left:
		res.set("occupants", [o for o in res.get("occupants") if not only_listed_online(o)])
	res.save()

	# the ID scan the old guest uploaded for this booking leaves with them: the
	# file and its fields (the scan hangs off the booking, so it would otherwise
	# stay on the new person's stay)
	from kamra.id_documents import DOC_FIELD, _existing, discard_id_document
	if res.get(DOC_FIELD) or _existing(res.name):
		discard_id_document(res.name)
		if _existing(res.name):  # discard_id_document logs and carries on; here the move must not
			frappe.throw(_("The old guest's ID scan could not be removed, so the guest was not "
			               "changed. Try again."))
		# not "discarded after verification": the new guest has no scan yet
		frappe.db.set_value("Reservation", res.name, {
			"id_document_source": None, "id_document_on": None, "id_document_discarded": 0,
		}, update_modified=False)

	moved = {}
	for doctype in _BOOKING_GUEST_DOCS if old else ():
		meta = frappe.get_meta(doctype)
		if not (meta.has_field("guest") and meta.has_field("reservation")):
			continue
		values = {"guest": new}
		if meta.has_field("guest_name"):
			values["guest_name"] = now.full_name
		rows = frappe.get_all(doctype, filters={"reservation": res.name, "guest": old}, pluck="name")
		for row in rows:
			frappe.db.set_value(doctype, row, values, update_modified=False)
		if rows:
			moved[doctype] = len(rows)

	def who(name, number):
		# the note and the log are read by any role, so the number is masked
		from kamra.guest_contact import mask_value
		return f"{name} ({mask_value(number)})" if number else (name or "-")
	text = _("Guest changed from {0} to {1}.").format(who(*was), who(now.full_name, now.phone))
	if left:
		text += " " + _("People listed in online check-in and removed: {0}.").format(len(left))
	note = (reason or "").strip()
	res.add_comment("Comment", text + (f" {_('Reason')}: {note}" if note else ""))
	log_action("change_booking_guest", "Reservation", res.name, res.property,
	           rationale=f"{who(*was)} -> {who(now.full_name, now.phone)}"
	                     + (f"; {note}" if note else "")
	                     + ("; moved " + ", ".join(f"{k}x{v}" for k, v in moved.items()) if moved else "")
	                     + (f"; removed {len(left)} listed in online check-in" if left else ""))
	return {"ok": True, "guest": new, "guest_name": now.full_name,
	        "new_profile": frappe.db.count("Guest") > profiles_before, "moved": moved,
	        "removed_occupants": len(left)}


@frappe.whitelist(methods=["POST"])
@require_perm("Guest", "handle_guests")
def update_guest_name(guest_name: str, reservation: str | None = None,
                      guest: str | None = None, reason: str | None = None) -> dict:
	"""Correct or update a guest's name in place on an existing profile.

	Unlike ``change_booking_guest`` (which transfers a booking to a different
	person before check-in), this edits the same Guest record without creating
	a duplicate profile, wiping pre-check-in links/ID scans/companions, or
	requiring check-in not to have happened. Open linked reservations, open
	un-invoiced folios and other active records caching ``guest_name`` are
	synced within the reservation's property (or the caller's accessible
	properties on the guest-only path); closed or invoiced folios and past
	stays are left untouched.
	"""
	from kamra.authz import can_see_guest
	from kamra.crs import assert_property_access
	from kamra.kamra.doctype.guest.guest import sync_guest_name, validate_guest_name
	from kamra.savings import log_action

	cleaned = validate_guest_name(guest_name)
	if not reservation and not guest:
		frappe.throw(_("Provide a reservation or a guest profile."))

	res = None
	guest_id = None
	prop = None
	sync_properties = None
	try:
		if reservation:
			res = frappe.get_doc("Reservation", reservation)
			assert_property_access(res.property)
			if not res.guest:
				frappe.throw(_("This reservation has no linked guest profile."))
			if guest and guest != res.guest:
				frappe.throw(_("Guest {0} does not match reservation {1}.").format(guest, reservation))
			guest_id = res.guest
			prop = res.property
			sync_properties = {res.property} if res.property else None
		else:
			if not frappe.db.exists("Guest", guest):
				frappe.throw(_("Guest {0} was not found.").format(guest))
			if not can_see_guest(guest):
				frappe.throw(_("You do not have access to this guest profile."), frappe.PermissionError)
			guest_id = guest
			prop = frappe.db.get_value(
				"Reservation", {"guest": guest_id}, "property", order_by="modified desc"
			)

		guest_doc = frappe.get_doc("Guest", guest_id)
		previous_name = (guest_doc.full_name or "").strip()
		if previous_name == cleaned:
			synced = sync_guest_name(
				guest_doc.name,
				cleaned,
				properties=sync_properties,
				previous_name=previous_name,
			)
			return {
				"ok": True,
				"guest": guest_doc.name,
				"guest_name": cleaned,
				"previous_name": previous_name,
				"changed": False,
				"synced": synced,
			}

		parts = cleaned.split(" ", 1)
		guest_doc.first_name = parts[0]
		guest_doc.last_name = parts[1] if len(parts) > 1 else ""
		guest_doc.full_name = cleaned
		guest_doc.flags.skip_guest_name_sync = True
		guest_doc.save(ignore_permissions=True)

		synced = sync_guest_name(
			guest_doc.name,
			cleaned,
			properties=sync_properties,
			previous_name=previous_name,
		)

		note = (reason or "").strip()
		comment_text = _("Guest name updated from {0} to {1}.").format(previous_name or "-", cleaned)
		if note:
			comment_text += f" {_('Reason')}: {note}"
		guest_doc.add_comment("Comment", comment_text)
		if res is not None:
			res.add_comment("Comment", comment_text)

		log_action(
			"update_guest_name",
			"Reservation" if res is not None else "Guest",
			res.name if res is not None else guest_doc.name,
			prop,
			rationale=f"{previous_name or '-'} -> {cleaned}"
			+ (f"; {note}" if note else "")
			+ ("; synced " + ", ".join(f"{k}x{v}" for k, v in synced.items()) if synced else ""),
		)
		return {
			"ok": True,
			"guest": guest_doc.name,
			"guest_name": guest_doc.full_name,
			"previous_name": previous_name,
			"changed": True,
			"synced": synced,
		}
	except (frappe.ValidationError, frappe.PermissionError):
		raise
	except Exception:
		frappe.log_error(
			title="Kamra: update_guest_name failed",
			message=f"reservation={reservation!r}, guest={guest_id or guest!r}, property={prop!r}",
		)
		raise


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def change_booking_source(reservation: str, booked_via: str | None = None,
                          ota_ref: str | None = None, reason: str | None = None) -> dict:
	"""The booking was keyed in under the wrong site, or as direct when it came
	through one: correct where it came from, before check-in.

	Pass `booked_via` (a name from Settings > Booking sources) and, for a
	booking site, its `ota_ref`; or neither for a plain direct booking. Only
	the source, the site, its reference and the site's commission change. The
	price, the bill and who pays stay as they were (`company` in the answer
	lets the desk check who pays).

	Refused from check-in on, for a booking the channel manager brought in (its
	changes and cancellations are matched on what it sent), and for a reference
	another booking already holds. The change is commented on the booking and
	logged."""
	from kamra.booking_sources import ensure_ota, native_source, split
	from kamra.channel_manager import channel_commission_pcts, set_ota_commission
	from kamra.crs import assert_property_access
	from kamra.no_show import is_ota_booking
	from kamra.savings import log_action

	res = frappe.get_doc("Reservation", reservation)
	assert_property_access(res.property)
	if res.status in _GUEST_CHANGE_CLOSED:
		frappe.throw(_("The booking source can only be changed before check-in. This booking is {0}.")
		             .format(_(res.status)))
	if frappe.db.exists("Agent Action Log", {"action_type": "channel.booking",
			"reference_doctype": "Reservation", "reference_name": res.name}):
		frappe.throw(_("This booking came in through your channel manager, so its source "
		               "cannot be changed here."))

	via, direct = split(booked_via)
	ref = ((ota_ref or "").strip() or None) if via else None
	source, channel = res.source, res.channel or None
	picked = res.direct_source or None
	if via:
		source, channel = "OTA", via
	elif direct:
		source, channel = native_source(direct), None
	elif is_ota_booking(res):
		# direct after all. A phone or walk-in booking keeps saying so
		source, channel = ("Manual" if res.source == "OTA" else res.source), None
	elif picked:
		source = "Manual"
	if (source, channel, direct, ref) == (res.source, res.channel or None, picked, res.ota_ref or None):
		frappe.throw(_("That is already how this booking is recorded."))
	if ref and ref != res.ota_ref:
		_refuse_taken_ota_ref(res.property, ref, res.group_booking)

	def who(site, where_from, number, direct_name=None):
		label = site or direct_name or (_("Direct") if where_from == "Manual" else _(where_from))
		return f"{label} ({number})" if number else label
	was = who(res.channel, res.source, res.ota_ref, picked)
	now = who(channel, source, ref, direct)

	# a travel agent's commission is their own; a site's goes with the site
	site_changed = channel != (res.channel or None) and not res.travel_agent
	res.source, res.channel, res.ota_ref = source, channel, ref
	res.direct_source = direct
	if site_changed:
		res.commission_amount = 0
	res.flags.keep_price = True  # where it came from is not what was sold
	res.save()
	if channel:
		ensure_ota(channel)
	if site_changed and channel:
		set_ota_commission(res, channel_commission_pcts().get(channel))

	text = _("Booking source changed from {0} to {1}.").format(was, now)
	note = (reason or "").strip()
	res.add_comment("Comment", text + (f" {_('Reason')}: {note}" if note else ""))
	log_action("change_booking_source", "Reservation", res.name, res.property,
	           rationale=f"{was} -> {now}" + (f"; {note}" if note else ""))
	others = frappe.db.count("Reservation", {
		"group_booking": res.group_booking, "name": ("!=", res.name),
		"status": ("!=", "Cancelled")}) if res.group_booking else 0
	return {"source": res.source, "channel": res.channel, "ota_ref": res.ota_ref,
	        "direct_source": res.direct_source,
	        "commission_amount": float(res.commission_amount or 0),
	        "company": res.company, "other_rooms": others}


@frappe.whitelist()
@require_perm("Guest", "configure", scope={"guest": "Guest"})
def anonymize_guest(guest: str):
	"""Right to erasure (DPDP s.12): see kamra.privacy.erase_guest. Stays
	and bills stay for the books. Irreversible."""
	from kamra.privacy import erase_guest

	return erase_guest(guest, reason="request")


@frappe.whitelist()
@require_perm("Guest", "handle_guests", scope={"guest": "Guest"})
def guest_journey(guest: str):
	"""One guest's full story: profile, stats, chronological timeline.
	This is the CRM detail view - and the context an AI concierge loads
	before speaking to a returning guest."""
	from kamra.guest_documents import guest_documents

	doc = frappe.get_doc("Guest", guest)

	filters = {"guest": guest}
	scope = _property_scope()
	if scope:  # a restricted user sees only the stays at their properties
		filters["property"] = scope
	reservations = frappe.get_all(
		"Reservation",
		filters=filters,
		fields=[
			"name", "status", "source", "direct_source", "channel", "room", "room_type",
			"check_in_date", "check_out_date", "nights", "adults", "children",
			"amount_after_tax", "discount_amount", "special_requests",
			"booking_type", "company", "creation",
			"actual_check_in", "actual_check_out", "property",
		],
		order_by="check_in_date desc",
	)

	live = [r for r in reservations if r.status != "Cancelled"]
	stats = {
		"bookings": len(reservations),
		"stays": sum(1 for r in reservations if r.status in ("Checked In", "Checked Out")),
		"nights": sum(r.nights or 0 for r in live),
		"lifetime_value": float(sum(r.amount_after_tax or 0 for r in live)),
		"first_seen": str(min((r.creation for r in reservations), default="")),
	}

	from kamra.booking_sources import label as source_label
	timeline = []
	for r in reservations:
		timeline.append({
			"ts": str(r.creation),
			"type": "booking",
			"title": f"Booked {r.room_type.split('-')[-1] if r.room_type else ''}"
			         f" · {r.nights} night{'s' if (r.nights or 0) != 1 else ''}",
			"detail": f"{r.check_in_date} → {r.check_out_date}"
			          f" · via {r.channel or source_label(r)}"
			          + (f" · {r.company}" if r.company else ""),
			"amount": float(r.amount_after_tax or 0),
			"reference": r.name,
		})
		if r.actual_check_in:
			timeline.append({
				"ts": str(r.actual_check_in), "type": "check_in",
				"title": f"Checked in · Room {r.room.split('-')[-1] if r.room else '-'}",
				"detail": r.special_requests or "", "reference": r.name,
			})
		if r.actual_check_out:
			timeline.append({
				"ts": str(r.actual_check_out), "type": "check_out",
				"title": "Checked out",
				"detail": f"Folio {_currency_symbol(r.property)}"
				          f"{float(r.amount_after_tax or 0):,.0f}",
				"reference": r.name,
			})
		if r.status == "Cancelled":
			timeline.append({
				"ts": str(r.creation), "type": "cancelled",
				"title": "Booking cancelled", "detail": r.name,
				"reference": r.name,
			})

	# agent touches on this guest's reservations
	res_names = [r.name for r in reservations]
	if res_names:
		for log in frappe.get_all(
			"Agent Action Log",
			filters={
				"reference_doctype": "Reservation",
				"reference_name": ("in", res_names),
			},
			fields=["creation", "agent_name", "actor", "action_type",
			        "rationale", "minutes_saved", "action_channel"],
			order_by="creation desc",
			limit=50,
		):
			# a person at the desk is the actor and leaves agent_name empty
			who = log.agent_name or (
				frappe.utils.get_fullname(log.actor) if log.actor else "") \
				or "Staff"
			what = (log.action_type or "").replace("_", " ")
			timeline.append({
				"ts": str(log.creation), "type": "agent",
				"title": f"{who} · {what[:1].upper()}{what[1:]}",
				"detail": log.rationale or "",
				"channel": log.action_channel,
			})

	timeline.sort(key=lambda e: e["ts"], reverse=True)

	return {
		"guest": {
			"name": doc.name, "full_name": doc.full_name,
			"first_name": doc.first_name, "phone": doc.phone,
			"email": doc.email, "vip": doc.vip,
			"nationality": doc.nationality, "id_type": doc.id_type,
			"id_number": doc.id_number,
			"id_place_of_issue": doc.get("id_place_of_issue"),
			"id_issue_date": str(doc.get("id_issue_date") or "") or None,
			"id_expiry_date": str(doc.get("id_expiry_date") or "") or None,
			"blacklisted": doc.get("blacklisted"),
			"blacklist_reason": doc.get("blacklist_reason"),
			"tax_exempt": doc.get("tax_exempt") or 0,
			"tax_exempt_reason": doc.get("tax_exempt_reason"),
			"marketing_consent": doc.get("marketing_consent") or 0,
			"marketing_consent_date": doc.get("marketing_consent_date"),
			"marketing_consent_source": doc.get("marketing_consent_source"),
			"address": ", ".join(filter(None, [  # nosemgrep: frappe-no-functional-code -- filter(None, ...) drops empty address parts; equivalent to a comprehension
				doc.get("address_line"), doc.get("city")])),
			"notes": doc.guest_notes,
		},
		"stats": stats,
		"documents": guest_documents(guest, scope),
		"reservations": reservations,
		"timeline": timeline,
	}


def _currency_symbol(property: str | None) -> str:
	"""The property's currency symbol from its country pack."""
	if not property:
		return ""
	from kamra.localization import pack_for
	return pack_for(property).locale(
		frappe.get_cached_doc("Property", property)).get("currency_symbol", "")


def _property_scope():
	"""Filter value for a call that left `property` out: the user's own
	properties when they're restricted, else None (no filter)."""
	from kamra.authz import restricted_properties
	allowed = restricted_properties()
	return ("in", sorted(allowed)) if allowed is not None else None


@frappe.whitelist()
def my_properties():
	"""Properties the current user may work with. frappe.get_list applies
	User Permissions, so a property-restricted user sees only theirs."""
	return frappe.get_list(
		"Property",
		filters={"disabled": 0},
		fields=["name", "property_name", "city"],
		order_by="property_name asc",
	)


def _stay_balances(names: list) -> dict:
	"""What each stay costs, has paid and still owes - one rule set shared
	by the Today board and the reservation drawer so they never disagree.

	Only the Guest folio counts (summed, so a part-settled stay with a fresh
	folio still adds up). The group master is the company's bill and Extra /
	Company folios are routed elsewhere, so neither is this guest's balance.

	- Checked In / Checked Out / No Show / Cancelled with a Guest folio: the
	  folio is the bill.
	- No Show / Cancelled with no folio: nothing is owed; any advance taken
	  is a refund due.
	- Confirmed with an early deposit folio: the booking total is the bill,
	  the folio holds what was paid.
	- Confirmed with no folio: the booking-time advance is all we know."""
	names = list({n for n in names if n})
	if not names:
		return {}
	resv = {r.name: r for r in frappe.get_all(
		"Reservation", filters={"name": ("in", names)},
		fields=["name", "status", "amount_after_tax", "advance_paid",
		        "check_out_date"])}
	folios = _guest_folio_sums(names)
	# A guest due out has nights the night audit has not posted yet;
	# check-out posts them before it counts what is owed, so the board prices
	# them the same way (without writing) rather than show a balance that
	# check-out then refuses.
	today = getdate(nowdate())
	due_out = [n for n, r in resv.items() if r.status == "Checked In"
	           and r.check_out_date and getdate(r.check_out_date) <= today]
	if due_out:
		folios.update(_checkout_projection(due_out))
	out = {}
	from kamra.ledger import calc_digits
	digits = calc_digits(frappe.db.get_value("Reservation", names[0], "property"))
	for name, res in resv.items():
		folio = folios.get(name)
		total_booked = float(res.amount_after_tax or 0)
		adv = float(res.advance_paid or 0)
		ended = res.status in ("No Show", "Cancelled")
		if folio and (ended or res.status in ("Checked In", "Checked Out")):
			m = {"total": float(folio.total), "paid": float(folio.paid),
			     "due": float(folio.due), "has_folio": True, "source": "folio"}
		elif ended:
			m = {"total": 0.0, "paid": adv, "due": 0.0, "has_folio": False,
			     "source": "none"}
			if adv > 0:
				m["refund_due"] = adv
		elif folio:
			paid = float(folio.paid)
			m = {"total": total_booked, "paid": paid,
			     "due": max(0.0, round(total_booked - paid, digits)),
			     "has_folio": True, "source": "booking"}
		else:
			m = {"total": total_booked, "paid": adv,
			     "due": max(0.0, round(total_booked - adv, digits)),
			     "has_folio": False, "source": "booking"}
		out[name] = m
	return out


def _guest_folio_sums(names: list) -> dict:
	"""Guest-folio total / paid / balance per reservation."""
	if not names:
		return {}
	return {row.reservation: row for row in frappe.db.sql(
		"""
		SELECT reservation,
		       COALESCE(SUM(grand_total), 0) AS total,
		       COALESCE(SUM(payments_total), 0) AS paid,
		       COALESCE(SUM(balance), 0) AS due
		FROM `tabFolio`
		WHERE reservation IN %(names)s AND folio_type = 'Guest'
		GROUP BY reservation
		""",
		{"names": list(names)}, as_dict=True,
	)}


def _checkout_projection(names: list, docs: dict | None = None) -> dict:
	"""Guest-folio sums as they will stand at check-out: every remaining
	night priced by the same code check-out posts with, onto loaded copies
	of the guest folios, with nothing written (project_remaining_nights) -
	the tape and the Today board call this on every load. A stay that needs
	a write to get there, and a booking about to be saved with new prices
	(`docs`), are posted and rolled back instead (_posted_projection).
	Falls back to the posted figures on any error."""
	if docs:
		return _posted_projection(names, docs)
	from kamra.folio import project_remaining_nights
	held, by_posting = {}, []
	try:
		for name in names:
			projected = project_remaining_nights(frappe.get_doc("Reservation", name))
			if projected is None:
				by_posting.append(name)
			else:
				held.update(projected)
	except Exception:
		frappe.log_error(title="Kamra: check-out balance projection")
		return {}
	read = [n for n in names if n not in by_posting]
	out = {}
	for row in frappe.db.sql(
		"""
		SELECT name, reservation, grand_total, payments_total, balance
		FROM `tabFolio`
		WHERE reservation IN %(names)s AND folio_type = 'Guest'
		""", {"names": read or [""]}, as_dict=True,
	):
		f = held.get(row.name) or row
		acc = out.setdefault(row.reservation, frappe._dict(
			reservation=row.reservation, total=0.0, paid=0.0, due=0.0))
		# the database keeps 9 places
		acc.total += round(float(f.grand_total or 0), 9)
		acc.paid += round(float(f.payments_total or 0), 9)
		acc.due += round(float(f.balance or 0), 9)
	if by_posting:
		out.update(_posted_projection(by_posting))
	return out


def _posted_projection(names: list, docs: dict | None = None) -> dict:
	"""_checkout_projection by writing: the remaining nights posted by
	post_remaining_nights inside a savepoint that is rolled back. Nothing is
	kept - not the charges, the ledger lines, nor the realtime pings their
	saves queue. Falls back to the posted figures on any error."""
	from kamra.folio import post_rate_lines, post_remaining_nights

	db = frappe.db
	queues = (db.before_commit, db.after_commit, db.after_rollback)
	saved = [list(q._functions) for q in queues]
	had_log = hasattr(frappe.local, "_realtime_log")
	saved_log = list(getattr(frappe.local, "_realtime_log", None) or [])
	sp = "kamra_checkout_projection"
	db.savepoint(sp)
	try:
		for name in names:
			# `docs` carries a booking as it is about to be saved (new nightly prices),
			# with the lines that save would post for nights already billed
			doc = docs[name] if docs and name in docs else frappe.get_doc("Reservation", name)
			lines = doc.flags.get("rate_change_lines")
			if lines:
				post_rate_lines(doc, lines)
			post_remaining_nights(doc)
		return _guest_folio_sums(names)
	except Exception:
		frappe.log_error(title="Kamra: check-out balance projection")
		return {}
	finally:
		db.rollback(save_point=sp)
		for q, fns in zip(queues, saved):
			q._functions.clear()
			q._functions.extend(fns)
		if had_log:
			frappe.local._realtime_log = saved_log
		elif hasattr(frappe.local, "_realtime_log"):
			del frappe.local._realtime_log


def _stay_balance(reservation: str) -> dict:
	"""_stay_balances for one booking."""
	return _stay_balances([reservation]).get(reservation) or {
		"total": 0.0, "paid": 0.0, "due": 0.0, "has_folio": False,
		"source": "none"}


def _sends_precheckin_link() -> bool:
	"""Whether the user may have a guest's self check-in link, which opens
	their data without a login: whoever may send it (send_precheckin_link)."""
	return bool(frappe.has_permission("Reservation", "handle_stays", ignore_share_permissions=True))


@frappe.whitelist()
@require_perm("Property", "view_snapshot")
def front_desk_snapshot(property: str | None = None, date: str | None = None):
	"""Everything the front desk needs for one day, in one call."""
	from kamra.business_date import get_business_date
	date = date or nowdate()

	res_filters = {"check_in_date": date, "status": "Confirmed"}
	dep_filters = {"check_out_date": date, "status": "Checked In"}
	inh_filters = {"status": "Checked In"}
	room_filters = {}
	scope = property or _property_scope()
	if scope:
		for flt in (res_filters, dep_filters, inh_filters, room_filters):
			flt["property"] = scope

	res_fields = [
		"name", "guest_name", "room_type", "room", "status", "source",
		"check_in_date", "check_out_date", "nights", "adults", "children",
		"special_requests", "channel", "precheckin_status", "eta",
		"precheckin_token", "booked_by_name", "booked_by_phone",
		"booker_relation", "contact_preference", "company", "direct_source",
	]

	arrivals = frappe.get_all(
		"Reservation", filters=res_filters, fields=res_fields,
		order_by="creation asc",
	)
	departures = frappe.get_all(
		"Reservation", filters=dep_filters, fields=res_fields,
		order_by="creation asc",
	)
	in_house = frappe.get_all(
		"Reservation", filters=inh_filters, fields=res_fields,
		order_by="room asc",
	)

	# payment state per stay - the same rules as the reservation drawer
	from kamra.booking_sources import relabel
	all_rows = relabel(arrivals + departures + in_house)
	money = _stay_balances([r.name for r in all_rows])
	link = _sends_precheckin_link()
	for r in all_rows:
		if not link:
			r["precheckin_token"] = None
		m = money.get(r.name) or {}
		r["paid_total"] = m.get("paid", 0.0)
		r["balance_due"] = m.get("due", 0.0)
	rooms = frappe.get_all(
		"Room",
		filters=room_filters,
		fields=[
			"name", "room_number", "room_type", "floor",
			"housekeeping_status", "occupancy_status",
		],
		order_by="room_number asc",
	)
	# a room held out of service today (Room Blocks), as the full board shows it
	block_filters = {"block_status": "Active", "from_date": ("<=", date), "to_date": (">", date)}
	if scope:
		block_filters["property"] = scope
	blocks = {}
	for b in frappe.get_all("Room Block", filters=block_filters,
	                        fields=["room", "reason", "to_date"], order_by="from_date asc"):
		blocks.setdefault(b.room, b)
	for r in rooms:
		b = blocks.get(r.name)
		r["block"] = {"reason": b.reason, "to_date": str(b.to_date)} if b else None

	minutes = frappe.db.sql(
		"""
		SELECT COALESCE(SUM(minutes_saved), 0)
		FROM `tabAgent Action Log`
		WHERE DATE(creation) >= %(since)s
		""",
		{"since": add_days(date, -30)},
	)[0][0]

	return {
		"date": date,
		# an arrival due on or before it can be marked a no-show at the desk
		"business_date": str(get_business_date(property)) if property else None,
		"arrivals": arrivals,
		"departures": departures,
		"in_house": in_house,
		"rooms": rooms,
		"minutes_saved_30d": float(minutes or 0),
	}


@frappe.whitelist()
@require_perm("Reservation", "view_stays")
def find_reservations(property: str, query: str | None = None,
                      status: str | None = None, limit: int = 20):
	"""Search reservations by reservation ID, guest name (accent/typo-tolerant),
	exact full CPF/government ID or visa number, OTA booking ref, room number,
	and (when permitted) phone or email - optionally filtered by status. Raw
	document numbers are never returned."""
	from kamra.reservation_search import search_reservations
	return search_reservations(property, query=query, status=status, limit=limit)


@frappe.whitelist()
@require_perm("Folio", "find_invoices")
def find_invoices(property: str, query: str | None = None, limit: int = 8):
	"""Resolve an invoice number (or partial) to its folio and stay, so the
	command palette can jump straight from 'INV-KDP-26-00042' to the bill."""
	q = (query or "").strip()
	if not q:
		return []
	rows = frappe.get_all(
		"Folio",
		filters={"property": property, "invoice_number": ["like", f"%{q}%"]},
		fields=["name", "invoice_number", "reservation", "guest",
		        "guest_name", "grand_total", "status", "folio_type"],
		order_by="modified desc",
		limit=int(limit or 8),
	)
	return rows


STAY_INSTRUCTION_FOR = ("Front Desk", "Housekeeping", "F&B", "Concierge",
                         "Transport", "Maintenance", "Security")


def _stay_instruction_rows(reservation: str) -> list:
	return frappe.get_all(
		"Stay Instruction",
		filters={"parent": reservation, "parenttype": "Reservation",
		         "parentfield": "instructions"},
		fields=["name", "department", "instruction", "status", "done_by",
		        "done_on", "owner", "creation"],
		order_by="idx asc")


@frappe.whitelist()
@require_perm("Reservation", "follow_instructions")
def stay_instructions(reservation: str):
	"""The special instructions on a stay (a VIP amenity, a 6am wake-up, a
	no-feather pillow) - each for one department, Open until someone marks
	it Done."""
	if not frappe.db.exists("Reservation", reservation):
		frappe.throw(_("Reservation {0} not found.").format(reservation),
		             frappe.DoesNotExistError)
	return _stay_instruction_rows(reservation)


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def add_stay_instruction(reservation: str, department: str, instruction: str):
	"""Add an instruction to a stay for one department. Written as its own
	child row so it never re-saves (and re-validates) the whole booking."""
	instruction = (instruction or "").strip()
	if not instruction:
		frappe.throw(_("Write the instruction."))
	if department not in STAY_INSTRUCTION_FOR:
		frappe.throw(_("Instruction must be for one of: {0}.").format(
			", ".join(STAY_INSTRUCTION_FOR)))
	res = frappe.db.get_value("Reservation", reservation,
	                          ["name", "property", "status"], as_dict=True)
	if not res:
		frappe.throw(_("Reservation {0} not found.").format(reservation),
		             frappe.DoesNotExistError)
	if res.status in ("Cancelled", "Checked Out", "No Show"):
		frappe.throw(_("This stay is {0} - no new instructions.").format(res.status))
	idx = (frappe.db.sql(
		"""SELECT MAX(idx) FROM `tabStay Instruction`
		WHERE parent=%s AND parenttype='Reservation' AND parentfield='instructions'""",
		reservation)[0][0] or 0) + 1
	row = frappe.get_doc({
		"doctype": "Stay Instruction", "parent": reservation,
		"parenttype": "Reservation", "parentfield": "instructions",
		"idx": idx, "department": department,
		"instruction": instruction[:1000], "status": "Open",
	})
	row.db_insert()
	from kamra.savings import log_action
	log_action("stay_instruction", "Reservation", reservation, res.property,
	           rationale=f"{department}: {instruction[:500]}")
	return _stay_instruction_rows(reservation)


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "follow_instructions")
def set_stay_instruction_status(reservation: str, row: str, status: str):
	"""Mark one instruction Done (stamping who and when), or reopen it."""
	if status not in ("Open", "Done"):
		frappe.throw(_("Status must be Open or Done."))
	if not frappe.db.exists("Stay Instruction", {
			"name": row, "parent": reservation, "parenttype": "Reservation"}):
		frappe.throw(_("That instruction is not on this stay."))
	done = status == "Done"
	text = frappe.db.get_value("Stay Instruction", row, "instruction") or ""
	frappe.db.set_value("Stay Instruction", row, {
		"status": status,
		"done_by": frappe.session.user if done else None,
		"done_on": now_datetime() if done else None,
	})
	from kamra.savings import log_action
	log_action("stay_instruction", "Reservation", reservation,
	           frappe.db.get_value("Reservation", reservation, "property"),
	           rationale=f"{status}: {text[:500]}")
	return _stay_instruction_rows(reservation)


def _checkin_backfill(res) -> list[dict]:
	"""Soft-required check-in steps still open (Checked In or Confirmed).
	Empty when nothing applies or everything is done / skipped."""
	if res.status not in ("Confirmed", "Checked In"):
		return []
	from kamra.checkin import evaluate, soft_pending
	steps, _ctx = evaluate(res)
	return [{"step": s["step_key"], "title": s["title"], "tip": s.get("tip") or ""}
	        for s in soft_pending(steps)]


@frappe.whitelist()
@require_perm("Reservation", "view_stays")
def reservation_detail(reservation: str, property: str | None = None):
	"""Everything about one booking in a single call - stay, money, guest,
	booker and the actions currently available. Powers the reservation drawer."""
	from kamra.business_date import get_business_date
	from kamra.extra_bed import state as guest_state
	from kamra.kamra.doctype.reservation.reservation import uses_member_rooms
	from kamra.reservation_search import resolve_reservation_ref
	reservation = resolve_reservation_ref(
		reservation,
		property=property,
		preferred_statuses=("Checked In", "Confirmed"),
	)
	res = frappe.get_doc("Reservation", reservation)
	# Revenue Manager and Finance open the booking, not the guests' personal answers
	private = 1 in res.get_permlevel_access("read")

	# guest identity + stay history
	guest = None
	if res.guest:
		g = frappe.db.get_value(
			"Guest", res.guest,
			["name", "full_name", "phone", "email", "vip", "blacklisted"],
			as_dict=True,
		)
		if g:
			g["stays"] = frappe.db.count("Reservation", {
				"guest": res.guest, "status": ("in", ["Checked In", "Checked Out"])})
			g["last_stay"] = frappe.db.get_value(
				"Reservation", {"guest": res.guest, "status": "Checked Out",
				                "name": ("!=", res.name)},
				"check_out_date", order_by="check_out_date desc")
			guest = g

	money = _stay_balance(res.name)
	# the drawer's "Open folio" link - the newest guest folio (a
	# part-settled stay has several; the fresh one is the open one)
	folio = frappe.db.get_value(
		"Folio", {"reservation": reservation, "folio_type": "Guest"},
		["name"], as_dict=True, order_by="creation desc")

	booker = None
	if res.booked_by_name:
		booker = {
			"name": res.booked_by_name, "phone": res.booked_by_phone,
			"relation": res.booker_relation,
			"contact_preference": res.contact_preference,
		}

	cancellation = None
	if res.get("cancellation_number") or res.status == "Cancelled":
		cancellation = {
			"reason": res.get("cancellation_reason"),
			"note": res.get("cancellation_note"),
			"number": res.get("cancellation_number"),
			"fee": float(res.get("cancellation_fee") or 0),
			"cancelled_on": res.get("cancelled_on"),
		}

	# a stay in a group: the desk can check the whole group in from here
	group = None
	if res.get("group_booking"):
		group = {
			"name": res.group_booking,
			"group_name": frappe.db.get_value("Group Booking", res.group_booking, "group_name"),
			"rooms": frappe.db.count("Reservation", {
				"group_booking": res.group_booking,
				"status": ("in", ["Confirmed", "Checked In", "Checked Out"])}),
			"to_check_in": frappe.db.count("Reservation", {
				"group_booking": res.group_booking, "status": "Confirmed"}),
		}

	return {
		"name": res.name,
		"group": group,
		"status": res.status,
		# Held / Pending Payment: seconds until expire_holds releases it
		"hold_seconds_left": _hold_seconds_left(res),
		"source": res.source,
		"direct_source": res.get("direct_source"),
		"channel": res.channel,
		"ota_ref": res.get("ota_ref"),
		"can_message": bool(res.get("channel_booking_id")),
		"booking_type": res.booking_type,
		"property": res.property,
		"check_in_date": res.check_in_date,
		"check_out_date": res.check_out_date,
		"nights": res.nights,
		# a day-use stay is sold by its hours, so the screen shows them
		"is_day_use": cint(res.get("is_day_use")),
		"planned_check_in_time": hhmm(res.get("planned_check_in_time")),
		"planned_check_out_time": hhmm(res.get("planned_check_out_time")),
		"adults": res.adults,
		"children": res.children,
		"room": res.room,
		"room_number": frappe.db.get_value("Room", res.room, "room_number") if res.room else None,
		"room_type": res.room_type,
		"room_type_name": frappe.db.get_value(
			"Room Type", res.room_type, "room_type_name") if res.room_type else None,
		# the plan's label ("Breakfast"), not its internal ID
		"meal_plan_name": (frappe.db.get_value(
			"Meal Plan", res.meal_plan, "label") or res.meal_plan)
			if res.meal_plan else None,
		"meal_plan": res.meal_plan,
		"guest_count": guest_state(res),
		"rate_plan": res.rate_plan,
		"special_requests": res.special_requests,
		"eta": res.eta,
		"late_arrival": int(res.get("late_arrival") or 0),
		# who is in the room and when each arrived / left (names only here;
		# IDs stay on the registration card)
		"occupants": [{"full_name": o.full_name, "arrived_at": _dt(o.get("arrived_at")),
		               "left_at": _dt(o.get("left_at")),
		               "age": o.age or o.get("guest_stated_age") or None,
		               "gender": o.gender or None, "nationality": o.nationality or None,
		               "date_of_birth": str(o.date_of_birth) if private and o.get("date_of_birth") else None,
		               "country": (private and o.get("country")) or None,
		               "signed": bool(o.get("signature"))}
		              for o in (res.get("occupants") or [])],
		"booked_check_out_date": str(res.get("booked_check_out_date") or "") or None,
		"early_departure_reason": res.get("early_departure_reason"),
		# the nightly rates confirmed at booking - what the folio bills
		"night_rates": [
			{"date": str(n.stay_date), "rate": float(n.rate or 0),
			 "demand_premium_pct": float(n.demand_premium_pct or 0)}
			for n in res.stay_night_rows()],  # see Reservation.whole_price_change
		"precheckin_status": res.precheckin_status,
		"precheckin_token": res.get("precheckin_token") if _sends_precheckin_link() else None,
		# the scan itself is never in this payload - id_document is only the
		# private path, fetched separately through id_document_image so one
		# role gate governs who ever sees the picture
		"id_document": res.get("id_document"),
		"id_document_source": res.get("id_document_source"),
		"id_document_on": str(res.get("id_document_on") or "") or None,
		"id_document_discarded": res.get("id_document_discarded") or 0,
		"precheckin_verified_by": res.get("precheckin_verified_by"),
		"precheckin_verified_on": str(res.get("precheckin_verified_on") or "") or None,
		# typed at self check-in on a stay booked on a matched profile: kept
		# off the profile (public_api._link_owns_profile), checked here
		"precheckin_details": frappe.parse_json(res.get("precheckin_details") or "null") if private else None,
		"amount_after_tax": float(res.amount_after_tax or 0),
		"advance_paid": float(res.advance_paid or 0),
		"company": res.company,
		"travel_agent": res.travel_agent,
		"folio_name": folio.name if folio else None,
		"money": money,
		"deposit": _deposit_state(res),
		"security_deposit": _security_deposit_state(res),
		"guest": guest,
		"booker": booker,
		"cancellation": cancellation,
		"actions": {
			"can_check_in": res.status == "Confirmed" and (
				bool(res.room) or uses_member_rooms(res.property, res.room_type)),
			"can_check_out": res.status == "Checked In",
			"can_cancel": res.status in ("Confirmed", "Checked In"),
			# an arrival due on or before the business date (eod_mark_no_show)
			"can_no_show": res.status == "Confirmed"
			and getdate(res.check_in_date) <= getdate(get_business_date(res.property)),
			"can_amend": res.status in ("Confirmed", "Checked In"),
			# undo checkout: same business day only (reinstate_checkout)
			"can_reinstate": res.status == "Checked Out" and bool(res.get("check_out_business_date"))
			and str(res.check_out_business_date) == str(get_business_date(res.property)),
			# undo check-in: same business day, nothing on the bill (reverse_check_in)
			"can_reverse_check_in": res.status == "Checked In"
			and not _reverse_check_in_blocker(res),
		},
		# Warnings are NOT capabilities, and they live apart on purpose. A
		# missing ID must never appear in `actions` - the guest is standing
		# at the desk with a physical card, and no arrival gets blocked over
		# an upload that didn't happen. The desk sees it and decides.
		"warnings": {
			"id_document_missing": not res.get("id_document")
			and not res.get("id_document_discarded"),
			"id_unverified": res.precheckin_status == "Submitted",
		},
		"checkin_backfill": _checkin_backfill(res),
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def upload_id_document(reservation: str, data: str):
	"""Capture the guest's ID at the counter, when they never uploaded one.

	Same storage as the guest path, different gate: there the token proves
	ownership, here @require_roles does. This exists so that "never block
	check-in" has somewhere to go - the desk flags a missing document, then
	fixes it in the same breath instead of turning the guest away."""
	from kamra.id_documents import store_id_document

	res = frappe.get_doc("Reservation", reservation)
	store_id_document(res, data, source="Desk")
	from kamra.savings import log_action
	log_action("id_document_capture", "Reservation", res.name, res.property,
	           minutes_saved=1,
	           rationale=f"ID captured at the desk for {res.guest_name}")
	return {"ok": True}


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def id_document_image(reservation: str):
	"""The ID scan as a data URL, for the desk to eyeball.

	Why not just point an <img> at the /private/files/ URL: Frappe would
	authorise that through File.has_permission -> the Reservation's own
	doctype permissions. On a site whose Custom DocPerm rows omit Front Desk
	(as ours do - any custom perm on a doctype REPLACES all its standard
	perms), that check says no, and the desk gets a broken image while a
	Hotel Admin sees it. Kamra's authorization has always lived on the
	endpoint rather than the doctype (see authz.py), so the image is served
	the same way as everything else here: one gate, one rule, works for
	every role the app actually grants.
	"""
	import base64

	url = frappe.db.get_value("Reservation", reservation, "id_document")
	if not url:
		frappe.throw("No ID document on this booking.")
	name = frappe.db.get_value("File", {
		"attached_to_doctype": "Reservation", "attached_to_name": reservation,
		"attached_to_field": "id_document",
	})
	if not name:
		frappe.throw("That ID document is no longer stored.")
	content = frappe.get_doc("File", name).get_content()
	return {
		"data": "data:image/jpeg;base64," + base64.b64encode(content).decode(),
		"captured_on": str(frappe.db.get_value("Reservation", reservation,
		                                       "id_document_on") or ""),
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def remove_id_document(reservation: str):
	"""Delete the booking's ID scan for good: the wrong card, or a picture
	that should not be kept. The booking then has no ID picture, as if none
	had been taken. Also needs Guest: delete_id_picture."""
	from kamra.guest_documents import check_may_delete_id
	from kamra.id_documents import DOC_FIELD, _existing, discard_id_document

	check_may_delete_id()
	res = frappe.get_doc("Reservation", reservation)
	if not (res.get(DOC_FIELD) or _existing(res.name)):
		return {"ok": True}
	discard_id_document(res.name)
	if _existing(res.name):  # discard_id_document logs and carries on; here it must not
		frappe.throw(_("The picture could not be deleted. Try again."))
	# deleted by hand, not "discarded at checkout"
	frappe.db.set_value("Reservation", res.name, {
		"id_document_source": None, "id_document_on": None, "id_document_discarded": 0,
	}, update_modified=False)
	from kamra.savings import log_action
	log_action("id_document_delete", "Reservation", res.name, res.property,
	           rationale=f"ID picture of {res.guest_name} deleted")
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def verify_precheckin(reservation: str):
	"""The desk has held the document against the human and agrees.

	This is the write that finally makes precheckin_status="Verified" real -
	the enum has existed since pre-arrival check-in shipped and no code path
	ever set it. precheckin_submit already refuses to touch a Verified
	booking, so the guest is locked out of rewriting a checked card the
	moment this lands; that guard was clearly written for this."""
	res = frappe.get_doc("Reservation", reservation)
	if res.precheckin_status != "Submitted":
		frappe.throw("Only a submitted pre-check-in can be verified.")
	frappe.db.set_value("Reservation", res.name, {
		"precheckin_status": "Verified",
		"precheckin_verified_by": frappe.session.user,
		"precheckin_verified_on": frappe.utils.now_datetime(),
	})
	from kamra.savings import log_action
	log_action("verify_precheckin", "Reservation", res.name, res.property,
	           minutes_saved=2,
	           rationale=f"Desk verified {res.guest_name}'s ID against the document")
	return {"ok": True, "status": "Verified"}


@frappe.whitelist()
@require_perm("Reservation", "check_in_out")
def checkin_context(reservation: str):
	"""Everything the check-in flow needs in one round trip: how complete
	the guest's registration is, the assigned room - or the allocator's
	suggestion plus every room the desk may hand over instead."""
	res = frappe.get_doc("Reservation", reservation)
	guest = frappe.get_doc("Guest", res.guest) if res.guest else None

	room_assigned = None
	if res.room:
		room_assigned = frappe.db.get_value(
			"Room", res.room,
			["name", "room_number", "housekeeping_status"], as_dict=True)

	# a whole villa with no Room of its own takes the property's member
	# rooms at check-in, so the desk checks it in as one unit. A villa type
	# with its own rooms gets the normal picker (one unit per stay).
	from kamra.kamra.doctype.reservation.reservation import (
		entire_place_rooms, uses_member_rooms)
	entire_place = None
	if not res.room and uses_member_rooms(res.property, res.room_type):
		entire_place = {"rooms": [
			r.room_number or r.name
			for r in entire_place_rooms(res.property, res.room_type)]}

	suggestion = None
	rooms = []
	if not res.room and not entire_place and res.status == "Confirmed":
		rooms = [
			{"name": r["name"], "room_number": r["room_number"],
			 "housekeeping_status": r["housekeeping_status"]}
			for r in available_rooms(res.property, res.room_type,
			                         res.check_in_date, res.check_out_date,
			                         group_booking=res.group_booking,
			                         ready_now=1)]
		from kamra.allocation import suggest_allocation
		for p_ in suggest_allocation(
				res.property, str(res.check_in_date))["proposals"]:
			if p_["reservation"] == res.name:
				suggestion = {
					"room": p_["suggested_room"],
					"room_number": p_["room_number"],
					"why": p_["why"],
					"needs_review": p_["needs_review"],
				}
				break

	return {
		"reservation": {
			"name": res.name, "status": res.status,
			"guest": res.guest, "guest_name": res.guest_name,
			"room_type": res.room_type,
			"room_type_name": frappe.db.get_value(
				"Room Type", res.room_type, "room_type_name"),
			"check_in_date": str(res.check_in_date),
			"check_out_date": str(res.check_out_date),
			"adults": res.adults, "children": res.children,
			"planned_check_in_time": str(res.get("planned_check_in_time") or ""),
			"vip": frappe.db.get_value("Guest", res.guest, "vip")
			       if res.guest else 0,
		},
		"readiness": {
			"phone": bool(guest and guest.get("phone")),
			"email": bool(guest and guest.get("email")),
			"id_on_file": bool(guest and guest.get("id_file")),
			"address_on_file": bool(guest and guest.get("address_proof_file")),
			"precheckin_status": res.get("precheckin_status") or "Not sent",
			"link_sent": bool(res.get("precheckin_link_sent")),
		},
		"room_assigned": room_assigned,
		"entire_place": entire_place,
		"suggestion": suggestion,
		"rooms": rooms,
	}


@frappe.whitelist()
@require_perm("Reservation", "check_in_out")
def check_in(reservation: str, room: str | None = None,
             early_arrival: int = 0, confirm_price: int = 0,
             supervisor: str | None = None, supervisor_pin: str | None = None):
	"""Check the guest in: the last step of the guided check-in.

	Hard gate: a room must be assigned (or passed here). Soft-required
	steps (ID, deposit, registration card, …) may still be open — the desk
	is warned and finishes them later. kamra.checkin.check_in_readiness
	lists hard blockers and pending backfill. Records who checked the guest
	in and when; a connected door-lock system then makes the keys recorded
	in the Keys step.

	A stay booked to arrive after today is refused (EarlyArrival) unless
	early_arrival=1: the arrival then moves to today, the nights it was
	booked for keep their booked rate and the extra nights take today's
	price. A stay with a voucher, an Amount or Absolute rate plan, or a
	holiday package is re-quoted for all nights. Call amend_stay_preview
	with early_arrival=1 first and pass confirm_price=1 when the total
	changes. A fixed price stay (an OTA total, a hand-set amount) keeps that
	price and adds the extra nights at today's price. One with no nightly
	rates of its own, or a day-use stay, cannot arrive early here.

	While the night audit is overdue (the last business day still open
	after the audit time) check-in is refused unless a
	supervisor approves: the caller, or supervisor + supervisor_pin. The
	property setting block_check_in_audit_pending turns this off."""
	doc = frappe.get_doc("Reservation", reservation)
	from kamra.checkin import (
		after_check_in,
		assert_audit_closed,
		assert_ready,
		early_arrival_to,
		evaluate,
		soft_pending,
	)
	moved_from = None
	audit_approver = None
	if doc.status == "Confirmed":
		audit_approver = assert_audit_closed(doc, supervisor, supervisor_pin)
		target = early_arrival_to(doc)
		if target:
			if not cint(early_arrival):
				frappe.throw(_("{0} is booked to arrive on {1}. Checking in now moves the "
				               "arrival to {2} and bills the extra night(s).").format(
				             doc.guest_name, formatdate(doc.check_in_date), formatdate(target)),
				             exc=EarlyArrival, title=_("Early arrival"))
			moved_from = str(doc.check_in_date)
			# moves check_in_date on the doc and re-quotes; the save below writes it
			preview = _early_arrival_preview(doc)
			if not preview["reprices"]:
				frappe.throw(_("This booking has a fixed price, so the extra night(s) "
				               "can't be priced here. Book them as a separate stay, or "
				               "have the price changed first."))
			_require_price_confirmation(preview, confirm_price, doc.property)
		if cint(doc.get("is_day_use")):
			_day_use_slot_open(doc)
		assert_ready(doc, room=room)
	if room:
		doc.room = room
	doc.status = "Checked In"
	doc.save(ignore_permissions=True)
	from kamra.savings import log_action
	if doc.room:
		where = frappe.db.get_value("Room", doc.room, "room_number") or doc.room
	else:
		where = "the whole villa"
	log_action("check_in", "Reservation", doc.name, doc.property,
	           rationale=f"{doc.guest_name} into {where}")
	if moved_from:
		log_action("early_arrival", "Reservation", doc.name, doc.property,
		           rationale=f"arrival {moved_from} -> {doc.check_in_date}")
	if audit_approver:
		from kamra.business_date import get_business_date
		log_action("check_in_audit_override", "Reservation", doc.name, doc.property,
		           rationale=f"checked in with the night audit for "
		                     f"{get_business_date(doc.property)} still open; "
		                     f"approved by {audit_approver}")
	out = {"ok": True, "reservation": doc.name, "room": doc.room,
	       "checked_in_by": frappe.session.user}
	steps, _ctx = evaluate(doc)
	pending = soft_pending(steps)
	if pending:
		out["pending_backfill"] = [
			{"step": s["step_key"], "title": s["title"]} for s in pending]
	keys = after_check_in(doc)
	if keys:
		out["keys"] = keys
	return out


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def walk_in(property: str, room_type: str, room: str, check_out_date: str,
            guest_name: str, phone: str | None = None,
            guest: str | None = None, adults: int = 2, children: int = 0,
            meal_plan: str | None = None, voucher_code: str | None = None,
            company: str | None = None, id_type: str | None = None,
            rate_plan: str | None = None,
            id_number: str | None = None, nationality: str | None = None,
            payment_mode: str | None = None, payment_amount: float = 0,
            payment_reference: str | None = None, pin: str | None = None,
            idempotency_key: str | None = None,
            payment_card_network: str | None = None,
            payment_card_last4: str | None = None,
            check_in_time: str | None = None,
            check_out_time: str | None = None,
            blacklist_override_reason: str | None = None,
            credit_override_reason: str | None = None,
            defer_check_in: int = 0,
            booked_via: str | None = None,
            ota_ref: str | None = None,
            ota_total: float = 0,
            ota_commission_pct: float | None = None,
            night_prices=None,
            over_capacity_reason: str | None = None,
            over_capacity_guests: int = 0,
            over_capacity_charge: float = 0,
            pets: int = 0,
            levy_exempt: int = 0,
            extra_beds: int = 0):
	"""Walk-in in one step: book, register the ID, check into the chosen
	room and take the money - the counter flow that used to be four screens.

	defer_check_in=1 books, assigns the room and takes the money (as an
	advance) but leaves the stay Confirmed, so the desk finishes it in the
	guided check-in. Without it, check_in runs now (room is enough; other
	soft-required steps stay as backfill). The walk-in records the steps it
	does itself (room, who pays, the ID when given).

	It is the same writers chained (create_booking → check_in →
	add_folio_payment), inside one request, so it is all-or-nothing: a
	refused PIN or a room that just sold rolls the booking back too.
	Arrival is always today (calendar, like every new booking - a lagging
	night audit must not turn walk-ins away); a future stay is a normal
	booking, not a walk-in.

	An OTA guest who books and arrives the same day is a walk-in booked
	via that site: booked_via / ota_ref / ota_total / ota_commission_pct
	work as in create_booking (the stay's source is then OTA). night_prices
	books nights at the desk's own prices, as in create_booking, and so do
	the extra guests by arrangement (over_capacity_*), pets and an exempt
	stay (levy_exempt): the stay saved is the one the desk was quoted.
	extra_beds asks housekeeping for that many beds (kamra.extra_bed)."""
	from kamra.crs import assert_property_access
	from kamra.localization import pack_for, payment_modes, validate_id_type
	assert_property_access(property)

	amount = float(payment_amount or 0)
	if amount < 0:
		frappe.throw(_("Payment amount cannot be negative."))
	modes = payment_modes(pack_for(property))
	if amount and payment_mode not in modes:
		frappe.throw(_("Pick a payment mode: {0}.").format(", ".join(modes)))
	validate_id_type(property, id_type)

	check_in_date = nowdate()
	# a same-day check-out is a day-use walk-in (hourly), never the past
	if str(check_out_date) < check_in_date:
		frappe.throw(_("Check-out must be today (day use) or later ({0}).")
		             .format(check_in_date))

	r = frappe.db.get_value("Room", room, ["property", "room_type"],
	                        as_dict=True)
	if not r or r.property != property or r.room_type != room_type:
		frappe.throw(_("Room {0} is not a {1} room here.").format(
			room, room_type))

	# Money guards first, so a locked till refuses before anything is booked
	# rather than after the guest already holds a key.
	if amount:
		from kamra.authz import require_cashier_pin
		from kamra.cashier import require_open_session
		require_cashier_pin(property, pin)
		require_open_session(property)

	booked = create_booking(
		property=property, room_type=room_type,
		check_in_date=check_in_date, check_out_date=check_out_date,
		guest_name=guest_name, phone=phone, guest=guest,
		adults=adults, children=children, meal_plan=meal_plan,
		rate_plan=rate_plan,
		voucher_code=voucher_code, company=company,
		booking_type="Corporate" if company else "Individual",
		source="Walk-in", room=room, assign_room=0,
		idempotency_key=idempotency_key,
		check_in_time=check_in_time, check_out_time=check_out_time,
		blacklist_override_reason=blacklist_override_reason,
		credit_override_reason=credit_override_reason,
		booked_via=booked_via, ota_ref=ota_ref, ota_total=ota_total,
		ota_commission_pct=ota_commission_pct, night_prices=night_prices,
		over_capacity_reason=over_capacity_reason,
		over_capacity_guests=over_capacity_guests,
		over_capacity_charge=over_capacity_charge, pets=pets,
		levy_exempt=levy_exempt,
		stay_details={"extra_beds": cint(extra_beds)} if cint(extra_beds) > 0 else None)
	reservation = booked["reservation"]
	folio_filter = {"reservation": reservation, "folio_type": "Guest"}

	if booked.get("idempotent_replay"):
		# a double-tap on the button: report what the first tap did
		return {
			"reservation": reservation, "room": booked["room"],
			"room_number": frappe.db.get_value(
				"Room", booked["room"], "room_number"),
			"folio": frappe.db.get_value("Folio", folio_filter),
			"idempotent_replay": 1,
		}

	id_fields = {k: v for k, v in (("id_type", id_type),
	                               ("id_number", (id_number or "").strip()),
	                               ("nationality", nationality)) if v}
	if id_fields:
		frappe.db.set_value("Guest", booked["guest"], id_fields)

	# what the walk-in counter did itself, recorded under this operator
	from kamra.checkin import record_step
	res_doc = frappe.get_doc("Reservation", reservation)
	record_step(res_doc, "billing_check", "done", note="Walk-in",
	            payer="Company" if company else "Guest")
	if id_fields.get("id_number"):
		record_step(res_doc, "guest_ids", "done", note="Walk-in ID")

	if cint(defer_check_in):
		folio = None
		if amount:
			folio = record_advance(reservation, amount, mode=payment_mode,
			                       reference=payment_reference, pin=pin)["folio"]
		return {
			"reservation": reservation, "room": room,
			"room_number": frappe.db.get_value("Room", room, "room_number"),
			"folio": folio or frappe.db.get_value("Folio", folio_filter),
			"checked_in": 0,
			"amount_after_tax": booked.get("amount_after_tax"),
			"paid": amount,
			**({"credit_warning": booked["credit_warning"]}
			   if booked.get("credit_warning") else {}),
		}

	check_in(reservation, room)
	folio = frappe.db.get_value("Folio", folio_filter)

	if amount:
		add_folio_payment(folio, payment_mode, amount,
		                  reference=payment_reference, pin=pin,
		                  kind="Advance", card_network=payment_card_network,
		                  card_last4=payment_card_last4)

	return {
		"reservation": reservation,
		"room": room,
		"room_number": frappe.db.get_value("Room", room, "room_number"),
		"folio": folio,
		"amount_after_tax": booked.get("amount_after_tax"),
		"paid": amount,
		**({"credit_warning": booked["credit_warning"]}
		   if booked.get("credit_warning") else {}),
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def upload_occupant_id(reservation: str, row: str, image: str, kind: str = "id"):
	"""ID document (kind "id") or face photo (kind "photo") for one
	occupant on the stay register. Same security pipeline as every ID
	image: decoded, re-encoded through PIL (the sanitisation boundary),
	stored private, attached to the reservation so checkout retention
	rules find it. Checkout discards the ID, never the photo."""
	from kamra.id_documents import _decode, _sanitise

	if kind not in ("id", "photo"):
		frappe.throw("kind must be 'id' or 'photo'.")
	res = frappe.get_doc("Reservation", reservation)
	match = [o for o in (res.get("occupants") or []) if o.name == row]
	if not match:
		frappe.throw("No such occupant row on this stay.")
	occ = match[0]
	from kamra.localization import adult_age, is_minor, minor_id_kept, pack_for
	pack = pack_for(res.property)
	if is_minor(pack, occ.age or None) and not minor_id_kept(pack, occ.nationality):
		frappe.throw(f"Registration law needs only the name and age of a guest under "
		             f"{adult_age(pack)}; their ID and photo are not kept.")
	if kind == "photo":
		content = _sanitise(_decode(image))
		old_photo = occ.get("photo")
		fdoc = frappe.get_doc({
			"doctype": "File",
			"file_name": f"occupant-photo-{res.name}-{occ.idx}.jpg",
			"attached_to_doctype": "Reservation",
			"attached_to_name": res.name,
			"is_private": 1,
			"content": content,
		}).insert(ignore_permissions=True)
		frappe.db.set_value("Stay Occupant", occ.name, "photo", fdoc.file_url,
		                    update_modified=False)
		if old_photo:  # only once the new one is safely stored
			from kamra.privacy import _delete_files
			_delete_files("Reservation", res.name, url=old_photo)
		from kamra.savings import log_action
		log_action("occupant_photo_capture", "Reservation", res.name, res.property,
		           rationale=f"Photo taken for occupant {occ.full_name}")
		return {"ok": True, "file": fdoc.file_url, "row": occ.name}
	content = _sanitise(_decode(image))
	old_scan = _occupant_picture(res.name, occ.name, "id")[2]
	fdoc = frappe.get_doc({
		"doctype": "File",
		"file_name": f"occupant-id-{res.name}-{occ.idx}.jpg",
		"attached_to_doctype": "Reservation",
		"attached_to_name": res.name,
		"is_private": 1,
		"content": content,
	}).insert(ignore_permissions=True)
	frappe.db.set_value("Stay Occupant", occ.name, "id_file", fdoc.file_url,
	                    update_modified=False)
	if old_scan:  # only once the new one is safely stored
		frappe.delete_doc("File", old_scan, force=True, ignore_permissions=True,
		                  delete_permanently=True)
	from kamra.savings import log_action
	log_action("occupant_id_capture", "Reservation", res.name, res.property,
	           rationale=f"ID captured for occupant {occ.full_name}")
	return {"ok": True, "file": fdoc.file_url, "row": occ.name}


def _occupant_picture(reservation: str, row: str, kind: str):
	"""(occupant, field, File name or None) for one picture on the register."""
	if kind not in ("id", "photo"):
		frappe.throw("kind must be 'id' or 'photo'.")
	field = "id_file" if kind == "id" else "photo"
	occ = frappe.db.get_value("Stay Occupant",
	                          {"name": row, "parent": reservation, "parenttype": "Reservation"},
	                          ["name", "full_name", field], as_dict=True)
	if not occ:
		frappe.throw("No such occupant row on this stay.")
	# the main guest's scan carries attached_to_field; an identical picture
	# shares its URL, so leave that row alone
	name = occ.get(field) and frappe.db.get_value("File", {
		"attached_to_doctype": "Reservation", "attached_to_name": reservation,
		"attached_to_field": ("is", "not set"), "file_url": occ.get(field)})
	return occ, field, name


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def occupant_picture(reservation: str, row: str, kind: str = "id"):
	"""One occupant's ID picture or photo as a data URL, for the desk to
	check. Served here for the same reason as id_document_image."""
	import base64

	_occ, _field, name = _occupant_picture(reservation, row, kind)
	if not name:
		frappe.throw(_("Nothing on file."))
	content = frappe.get_doc("File", name).get_content()
	return {"data": "data:image/jpeg;base64," + base64.b64encode(content).decode()}


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def remove_occupant_picture(reservation: str, row: str, kind: str = "id"):
	"""Delete one occupant's ID picture or photo for good. What was typed
	about them stays. An ID picture also needs Guest: delete_id_picture."""
	from kamra.guest_documents import check_may_delete_id

	occ, field, name = _occupant_picture(reservation, row, kind)
	if kind == "id":
		check_may_delete_id()
	if not occ.get(field):
		return {"ok": True}
	if name:
		frappe.delete_doc("File", name, force=True, ignore_permissions=True,
		                  delete_permanently=True)
	frappe.db.set_value("Stay Occupant", occ.name, field, None, update_modified=False)
	from kamra.savings import log_action
	log_action(f"occupant_{kind}_delete", "Reservation", reservation,
	           frappe.db.get_value("Reservation", reservation, "property"),
	           rationale=f"{'ID picture' if kind == 'id' else 'Photo'} of occupant {occ.full_name} deleted")
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
@require_perm("Guest", "handle_guests", scope={"guest": "Guest"})
def upload_guest_document(guest: str, kind: str, image: str):
	"""The desk captures or replaces a guest's document while preparing
	the GRC - walk-ins, or a newer copy over last visit's. kind is 'id'
	or 'address'; stored privately, one current copy per slot."""
	if kind not in ("id", "address"):
		frappe.throw("kind must be 'id' or 'address'.")
	if not frappe.db.exists("Guest", guest):
		frappe.throw("Guest not found.")
	field = "id_file" if kind == "id" else "address_proof_file"
	from kamra.public_api import _save_id_image
	url = _save_id_image(guest, image, field)
	frappe.db.set_value("Guest", guest, field, url, update_modified=False)
	log_row("guest_file_saved", "Guest", guest, None, "ID scan" if kind == "id" else "Proof of address")
	return {"ok": True, "file": url}


def _mask_id(value: str | None) -> str | None:
	"""'987654321012' → '••••••••1012' - enough for the register audit
	trail without holding the full number."""
	if not value or len(value) <= 4 or value.startswith("•"):
		return value
	return "•" * (len(value) - 4) + value[-4:]


def _mask_stay_numbers(res, keep=lambda nationality: False, profile: bool = True):
	"""Cut the ID and visa numbers of everyone on the stay to their last 4
	digits, except those `keep` says must stay. profile=False leaves the
	guest's own profile alone."""
	mine = frappe.parse_json(res.get("precheckin_details") or "{}") or {}
	guest_row = frappe.db.get_value(
		"Guest", res.guest, ["nationality", "id_number", "visa_number"], as_dict=True) or {}
	targets = [("Stay Occupant", o.name, o, o.nationality) for o in res.get("occupants") or []]
	if profile:
		targets.append(("Guest", res.guest, guest_row, guest_row.get("nationality")))
	for doctype, name, row, nationality in targets:
		masked = {k: _mask_id(row.get(k)) for k in ("id_number", "visa_number") if row.get(k)}
		if masked and not keep(nationality):
			frappe.db.set_value(doctype, name, masked, update_modified=False)
	masked = {k: _mask_id(mine[k]) for k in ("id_number", "visa_number") if mine.get(k)}
	if masked and not keep(mine.get("nationality") or guest_row.get("nationality")):
		frappe.db.set_value("Reservation", res.name, "precheckin_details",
		                    frappe.as_json({**mine, **masked}, indent=None), update_modified=False)


def _scrub_stay_ids(res):
	"""Verify & Discard retention: after checkout, keep only the last 4
	digits of every ID collected for the stay - and the ID scan itself leaves
	with the guest. Where the law keeps a foreign guest's numbers (India: a
	year), those are masked when that ends (foreign_guests.mask_old_numbers).

	The scan has to go with the number. Masking the digits while a full
	photograph of the same Aadhaar sits on disk would make the whole setting
	a lie."""
	if frappe.db.get_value("Property", res.property, "id_retention") \
			!= "Verify & Discard":
		return
	from kamra.foreign_guests import keeps_number
	_mask_stay_numbers(res, keep=lambda nationality: keeps_number(res.property, nationality))
	for o in res.get("occupants") or []:
		if o.get("id_file"):
			# occupant scans leave with the party, like every other ID
			for f in frappe.get_all("File", filters={
					"attached_to_doctype": "Reservation",
					"attached_to_name": res.name,
					"file_url": o.id_file}, pluck="name"):
				frappe.delete_doc("File", f, force=True,
				                  ignore_permissions=True)
			frappe.db.set_value("Stay Occupant", o.name, "id_file", None,
			                    update_modified=False)
	from kamra.id_documents import discard_id_document
	discard_id_document(res.name)  # logs and moves on; never breaks checkout
	from kamra.version_privacy import scrub_doc_versions
	scrub_doc_versions("Reservation", res.name)
	if res.guest:
		scrub_doc_versions("Guest", res.guest)
	# the document photos are part of the same promise: verified, discarded
	# (visa_file too — a photo attached on the Guest form must leave as well)
	for field in ("id_file", "address_proof_file", "visa_file"):
		if frappe.db.get_value("Guest", res.guest, field):
			for f in frappe.get_all("File", filters={
					"attached_to_doctype": "Guest",
					"attached_to_name": res.guest,
					"attached_to_field": field}, pluck="name"):
				frappe.delete_doc("File", f, force=True,
				                  ignore_permissions=True)
			frappe.db.set_value("Guest", res.guest, field, None,
			                    update_modified=False)


def cancellation_tier_for(property: str, days_before: int) -> dict | None:
	"""The tier covering a cancellation this many days before arrival.

	Tiers are bands keyed by the days remaining: 7/0%, 3/50%, 0/100% reads
	as free beyond a week, half between three and seven days, nothing back
	inside three. The band with the highest `days_before` at or below the
	days remaining wins. A property with no tiers keeps the single-window
	policy, so nothing changes for anyone who has not set them up.
	"""
	rows = frappe.get_all(
		"Cancellation Tier",
		# a child table is addressed by all three: parent alone would pick up
		# rows from any other doctype that grows a Cancellation Tier table,
		# and quietly change what a guest is charged
		filters={"parenttype": "Property", "parentfield": "cancellation_tiers",
		         "parent": property},
		fields=["days_before", "charge_pct", "label"],
		order_by="days_before desc")
	if not rows:
		return None
	for t in rows:
		if int(days_before) >= int(t.days_before or 0):
			return {"days_before": int(t.days_before or 0),
			        "charge_pct": float(t.charge_pct or 0),
			        "label": t.label}
	# earlier than every band (a late cancellation on a policy whose lowest
	# band is above zero): the strictest one applies
	last = rows[-1]
	return {"days_before": int(last.days_before or 0),
	        "charge_pct": float(last.charge_pct or 0), "label": last.label}


def _cancellation_terms(res):
	"""Policy + fee estimate for a reservation, before anyone commits."""
	from frappe.utils import date_diff

	from kamra.folio import percent_fee, policy_fee

	policy = frappe.db.get_value(
		"Property", res.property,
		["free_cancel_days", "cancellation_fee"], as_dict=True)
	days_before = date_diff(res.check_in_date, nowdate())

	from kamra.pricing import stay_season_rules

	rules = stay_season_rules(res.property, res.check_in_date,
	                          res.check_out_date, res.room_type)
	if rules["non_refundable"]:
		# Peak dates are sold on the understanding that they are not given
		# back; no band of the policy applies.
		return {
			"days_before_arrival": days_before,
			"free_cancel_days": int(policy.free_cancel_days or 0),
			"inside_window": True,
			"fee_basis": "100% of stay",
			"tier": {"days_before": days_before, "charge_pct": 100.0,
			         "label": rules["season"] or "Non-refundable dates"},
			"non_refundable_season": rules["season"],
			"estimated_fee": percent_fee(res, 100),
		}

	tier = cancellation_tier_for(res.property, days_before)
	if tier:
		pct = tier["charge_pct"]
		return {
			"days_before_arrival": days_before,
			"free_cancel_days": int(policy.free_cancel_days or 0),
			"inside_window": pct > 0,
			"fee_basis": f"{pct:g}% of stay",
			"tier": tier,
			"estimated_fee": percent_fee(res, pct) if pct else 0.0,
		}

	inside_window = days_before < int(policy.free_cancel_days or 0)
	basis = policy.cancellation_fee or "None"
	fee = policy_fee(res, basis) if inside_window and basis != "None" else 0.0
	return {
		"days_before_arrival": days_before,
		"free_cancel_days": int(policy.free_cancel_days or 0),
		"inside_window": inside_window,
		"fee_basis": basis,
		"tier": None,
		"estimated_fee": fee,
	}


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def cancellation_preview(reservation: str):
	"""What cancelling right now would cost - shown before confirming."""
	from kamra.folio import policy_fee
	from kamra.ledger import calc_digits
	res = frappe.get_doc("Reservation", reservation)
	# what "Charge one night" would post (pre-tax), for the fee choice
	return {**_cancellation_terms(res),
	        "one_night_fee": round(policy_fee(res, "First Night"),
		                       calc_digits(res.property))}


# what the desk charges on a cancellation or a no-show: the property's
# policy, one night (the booked first-night rate), or nothing
FEE_OPTIONS = ("policy", "one_night", "none")


def fee_option_of(fee_option: str | None, waive_fee=0) -> str:
	"""The fee choice from the new `fee_option` or the old waive_fee flag."""
	opt = (fee_option or "").strip() or ("none" if cint(waive_fee) else "policy")
	if opt not in FEE_OPTIONS:
		frappe.throw(_("Pick a fee option: {0}.").format(", ".join(FEE_OPTIONS)))
	return opt


CANCEL_REASONS = ["Guest request", "Change of plans", "Duplicate booking",
                  "Payment failed", "Weather / travel disruption",
                  "Booked elsewhere", "Other"]


def _do_cancel(res, reason: str = "Guest request", note: str | None = None,
               waive_fee: int = 0, issue_credit_note: int = 0,
               unpaid_hold: bool = False, fee_option: str | None = None) -> dict:
	"""Shared cancel path for desk API and OTA channel manager.

	`unpaid_hold`: a Held / Pending Payment booking the guest never secured.
	It is released with no fee - the policy is for confirmed stays.
	`fee_option`: "policy" (default), "one_night" (the booked first night,
	whatever the policy says) or "none" (the same as waive_fee=1)."""
	from frappe.model.naming import make_autoname

	from kamra.folio import post_policy_fee

	if reason not in CANCEL_REASONS:
		reason = "Other"
	opt = fee_option_of(fee_option, waive_fee)
	terms = _cancellation_terms(res)

	summary = (f"Cancel {res.name} · {reason}"
	           + (f" · {note.strip()}" if (note or "").strip() else "")
	           + (" · unpaid hold released" if unpaid_hold and opt == "policy"
	              else " · fee waived" if opt == "none"
	              else " · one night charged" if opt == "one_night" else ""))

	fee = 0.0
	if opt == "one_night":
		fee = post_policy_fee(res, "First Night", "Cancellation fee (one night)")
	elif opt == "policy" and not unpaid_hold and terms["inside_window"] \
			and terms["fee_basis"] != "None":
		tier = terms.get("tier")
		fee = post_policy_fee(
			res, terms["fee_basis"],
			f"Cancellation fee ({terms['fee_basis']})",
			pct=tier["charge_pct"] if tier else None)

	res.status = "Cancelled"
	res.cancellation_reason = reason
	res.cancellation_note = note or ""
	res.cancellation_number = make_autoname("CXL-.YYYY.-.#####")
	res.cancellation_fee = fee
	res.cancelled_on = frappe.utils.now_datetime()
	frappe.flags.kamra_cancelling = True
	try:
		# ignore_permissions: both callers are pre-authorized — the desk wrapper
		# via @require_roles, the OTA webhook worker as a trusted internal caller
		# (it runs as Guest). Validation (villa lockout etc.) still runs.
		res.save(ignore_permissions=True)
	finally:
		frappe.flags.kamra_cancelling = False

	voucher_code = None
	if int(issue_credit_note or 0) == 1:
		credit_amount = max(0.0, float(res.advance_paid or 0) - fee)
		if credit_amount > 0:
			import secrets
			import string
			# a credit note is money: the code must not be guessable
			code_suffix = ''.join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(6))
			voucher_code = f"CN-{res.name.split('-')[-1]}-{code_suffix}"

			from frappe.utils import add_days, today
			voucher = frappe.get_doc({
				"doctype": "Discount Voucher",
				"property": res.property,
				"voucher_code": voucher_code,
				"discount_type": "Amount",
				"value": credit_amount,
				"valid_from": today(),
				"valid_to": add_days(today(), 180),
				"max_uses": 1,
				"disabled": 0
			})
			voucher.insert(ignore_permissions=True)

	from kamra.savings import log_action
	log_action("cancel_reservation", "Reservation", res.name, res.property,
	           minutes_saved=8, rationale=summary)

	return {"reservation": res.name,
	        "cancellation_number": res.cancellation_number,
	        "fee": fee, "waived": opt == "none", "fee_option": opt,
	        "credit_note_voucher": voucher_code}


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def cancel_reservation(reservation: str, reason: str = "Guest request",
                       note: str | None = None, waive_fee: int = 0,
                       agent: str | None = None, issue_credit_note: int = 0,
                       fee_option: str | None = None):
	"""Cancel a booking, applying the property's cancellation policy:
	free outside the window, else the configured fee lands on the folio.
	Issues a cancellation number the guest can hold on to. Pass
	waive_fee=1 to cancel graciously (logged). fee_option picks the
	charge explicitly: "policy" (default), "one_night" (the booked first
	night, inside or outside the window) or "none" (waived, logged).

	A Held or Pending Payment booking (the advance was never paid) is
	released at no fee, so the room goes back on sale at once instead of
	waiting for the hold to expire.

	The cancellation is recorded in the action log.
	"""
	res = frappe.get_doc("Reservation", reservation)
	unpaid_hold = res.status in ("Held", "Pending Payment")
	if res.status != "Confirmed" and not unpaid_hold:
		frappe.throw("Only confirmed, held or pending-payment bookings can be "
		             "cancelled - checked-in stays check out.")
	return _do_cancel(res, reason=reason, note=note, waive_fee=waive_fee,
	                  issue_credit_note=issue_credit_note,
	                  unpaid_hold=unpaid_hold, fee_option=fee_option)


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def cancellation_letter(reservation: str):
	"""Everything the printable cancellation confirmation needs."""
	res = frappe.get_doc("Reservation", reservation)
	if res.status != "Cancelled":
		frappe.throw("This reservation is not cancelled.")
	prop = frappe.get_doc("Property", res.property)
	guest = frappe.get_doc("Guest", res.guest)
	return {
		"property": {
			"property_name": prop.property_name,
			"logo_url": prop.get("logo_url"),
			"address": ", ".join(filter(None, [  # nosemgrep: frappe-no-functional-code -- filter(None, ...) drops empty address parts; equivalent to a comprehension
				prop.address_line, prop.city, prop.state, prop.pincode])),
			"phone": prop.phone, "email": prop.email,
		},
		"guest": {"full_name": guest.full_name, "phone": guest.phone,
		          "email": guest.email},
		"reservation": {
			"name": res.name,
			"room_type": (res.room_type or "").split("-")[-1],
			"check_in_date": str(res.check_in_date),
			"check_out_date": str(res.check_out_date),
			"nights": res.nights,
			"amount_after_tax": float(res.amount_after_tax or 0),
			"cancellation_number": res.cancellation_number,
			"cancellation_reason": res.cancellation_reason,
			"cancellation_fee": float(res.cancellation_fee or 0),
			"cancelled_on": str(res.cancelled_on or ""),
			"advance_paid": float(res.advance_paid or 0),
		},
	}


def _assert_settled(doc, credit_override_reason: str | None = None,
                    group_bill_override_reason: str | None = None) -> list[dict]:
	"""A guest never departs owing money, or owed it (issue #132).

	Every night is posted first, because night audit may not have run for the
	last one. Only what the company pays moves to the city ledger: the stay's
	Company folio, or the group master when the group's company has credit.
	The guest's own folios (Guest, Extra) - liquor, extras, anything the
	billing rules left on the guest - are the guest's to settle, so a balance
	there refuses the check-out. Closed folios count too: a bill closed with
	money still on it is still owed. frappe.flags.allow_unsettled_checkout is
	for seed and test scripts only - no endpoint sets it.

	The last room of a group in house also carries the group's bill (the
	Group folio): collected on it, or moved to the city ledger when the
	group's company has credit. A manager (Group Booking: override_group_bill)
	can let the group leave with it unpaid, with a reason that is logged;
	an AI agent never can.

	Before anything moves, the property's credit control (kamra.credit)
	checks each company once for everything the stay bills to it. Returns
	the checks that warned or were overridden, for the desk to show.
	"""
	if frappe.flags.allow_unsettled_checkout:
		return []
	from kamra.checkout import settlement_position
	from kamra.folio import post_remaining_nights
	from kamra.localization import amount_digits, pack_for

	post_remaining_nights(doc)
	symbol = pack_for(doc.property).locale(
		frappe.get_cached_doc("Property", doc.property)).get("currency_symbol", "")
	# the one judgement of what is owed either way, shared with the desk's
	# check-out sheet (checkout_context)
	position = settlement_position(doc.name, for_update=True)
	owed, refund = position["owed"], position["refund_due"]
	to_city_ledger = [(f, c) for f, c, _b in position["to_city_ledger"]]
	if owed:
		frappe.throw(_("Cannot check out: {0}{1:,.{digits}f} is still owed. Collect payment "
		               "or transfer it to the city ledger before departure.").format(
			symbol, owed, digits=amount_digits(doc.property, owed)),
		             title=_("Settle before check-out"))
	if refund:
		frappe.throw(_("Cannot check out: the guest is owed {0}{1:,.{digits}f}. Issue the "
		               "refund before departure.").format(
			symbol, refund, digits=amount_digits(doc.property, refund)),
		             title=_("Settle before check-out"))
	from kamra.deposit import held_on
	for place in held_on(doc.name):
		if not place.own:
			from kamra.checkout import group_bill_text
			frappe.throw(_("Cannot check out: {0} of the security deposit is still held "
			               "on {1}. Refund it, or keep it for damage, before departure.")
			             .format(group_bill_text(doc.property, place.amount), place.folio),
			             title=_("Settle before check-out"))
	if position["group_bill"] and position["group_bill"]["owed"]:
		_assert_group_bill_released(doc, position["group_bill"],
		                            group_bill_override_reason)
	# nothing moves until the guest's side is settled - and the company's
	# credit is checked once for everything the stay bills to it
	from kamra.credit import enforce_company_credit
	by_company: dict[str, list[str]] = {}
	for folio, company in to_city_ledger:
		by_company.setdefault(company, []).append(folio)
	credit = []
	for company, folios in by_company.items():
		amount = sum(float(frappe.db.get_value("Folio", f, "balance") or 0)
		             for f in folios)
		res = enforce_company_credit(
			company, doc.property, amount,
			override_reason=credit_override_reason,
			context="check-out", reference_doctype="Reservation",
			reference_name=doc.name, exclude_folios=folios)
		if not res["ok"]:
			credit.append(res)
	from kamra.ledger import transfer_to_city_ledger
	for folio, company in to_city_ledger:
		transfer_to_city_ledger(folio, company, credit_check=False)
	return credit



def _assert_group_bill_released(doc, group: dict, reason: str | None) -> None:
	"""The last room of a group can't leave while the group bill is owed,
	unless a manager lets the group go: the reason is required, logged with
	who and how much, and never accepted from an AI agent."""
	from kamra.checkout import can_release_unpaid_group, group_bill_text
	owed = group["owed"]
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(
			_("Cannot check out: {0} is the last room of {1} in house and the group bill "
			  "still has {2} to pay. Collect it on the group bill before departure. "
			  "A Hotel Admin can let the group leave with a reason.").format(
				doc.guest_name, group["group_name"], group_bill_text(doc.property, owed)),
			title=_("Settle the group bill"))
	from kamra.credit import _is_agent
	if _is_agent():
		frappe.throw(_("An AI agent can't let a group leave with its bill unpaid. "
		               "Ask a Hotel Admin."), frappe.PermissionError)
	if not can_release_unpaid_group():
		frappe.throw(_("Only a Hotel Admin (or a role given the right to override the "
		               "group bill) can let a group leave with its bill unpaid."),
		             frappe.PermissionError)
	from kamra.savings import log_action
	user = frappe.session.user
	from kamra.localization import amount_text
	log_action("group_bill_override", "Reservation", doc.name, doc.property,
	           rationale=f"{group['group_name']}: {doc.guest_name} left as the last room "
	                     f"with {amount_text(doc.property, owed)} unpaid on the group bill "
	                     f"({', '.join(g['name'] for g in group['folios'])}). "
	                     f"Overridden by {user}: {reason[:500]}",
	           approver=user, channel=agent_channel() or "Desk",
	           after_snapshot={"amount": owed, "reason": reason[:500], "by": user,
	                           "group_booking": group["group_booking"]})


@frappe.whitelist()
@require_perm("Folio", "view_folio")
def checkout_context(reservation: str, property: str | None = None):
	"""Everything the guided check-out needs in one round trip, without
	changing anything: each folio with its lines and invoice, as it will
	stand once check-out posts the remaining nights (worked out inside a
	savepoint that is always rolled back), bills not on the folio yet (open
	restaurant orders, laundry), a late check-out, what the guest owes
	(`collect`) or is owed (`refunds`: a held security deposit first, through
	its own refund path), what moves to the city ledger and its credit
	check, whether a cashier PIN and an open till are needed, every refusal
	check-out would give (`blockers`, each tied to its step) and the
	property's check-out SOP. check_out judges the balances with the same
	helper (kamra.checkout.settlement_position), so the two never disagree.
	Safe to call again and again: opening the sheet writes nothing."""
	from kamra.checkout import checkout_context as _context
	from kamra.reservation_search import resolve_reservation_ref
	from kamra.sop import _template_steps, evaluate_sop_steps, next_tip

	reservation = resolve_reservation_ref(
		reservation,
		property=property,
		preferred_statuses=("Checked In",),
	)
	ctx = _context(reservation)
	prop = frappe.db.get_value("Reservation", reservation, "property")
	meta, steps = _template_steps(prop, "checkout")
	evaluated = evaluate_sop_steps("checkout", steps, ctx) if meta else []
	ctx["sop"] = {
		"name": meta.get("name") if meta else None,
		"key": "checkout",
		"title": (meta or {}).get("title") or "Checkout",
		"steps": evaluated,
		"next_tip": next_tip(evaluated),
	}
	return ctx


def _reverse_check_in_blocker(doc) -> str | None:
	"""Why this stay's check-in can't be reversed now, or None (OPERA's
	Reverse Check In: checked in today, zero balance, nothing posted)."""
	from kamra.business_date import get_business_date
	if doc.status != "Checked In":
		return _("Only a checked-in stay can have its check-in reversed.")
	at = doc.get("checked_in_at")
	if not at or str(getdate(at)) != str(get_business_date(doc.property)):
		return _("The night audit has run since this check-in, so it can't be "
		         "reversed. Check the guest out instead.")
	folios = frappe.get_all("Folio", filters={"reservation": doc.name}, pluck="name")
	if folios and (frappe.db.exists("Folio Charge", {"parent": ("in", folios)})
	               or frappe.db.exists("Folio Payment", {"parent": ("in", folios)})):
		return _("A charge or payment is on the bill: void it, or check the guest out.")
	# an authorization holds the deposit with no payment on the bill
	from kamra.deposit import held_on  # money can be on another bill, part used
	if frappe.db.exists("Security Deposit", {"reservation": doc.name,
	                                         "status": ("in", ("Collected", "Held"))}) \
			or held_on(doc.name):
		return _("A security deposit is held for this stay: release or refund it "
		         "first, or check the guest out.")
	return None


@frappe.whitelist(methods=["POST"])
@require_roles("Front Desk")
def reverse_check_in(reservation: str, reason: str, pin: str | None = None):
	"""Undo a check-in made by mistake (wrong guest, wrong room), the same
	business day and before anything is posted or paid. The stay goes back
	to Confirmed (arrival) with its room; the room is released and marked
	Dirty so housekeeping inspects it before it is sold again. From there
	the desk checks the guest in again or cancels the booking."""
	from kamra.authz import require_cashier_pin
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Say why the check-in is being reversed."))
	doc = frappe.get_doc("Reservation", reservation)
	blocker = _reverse_check_in_blocker(doc)
	if blocker:
		frappe.throw(blocker)
	require_cashier_pin(doc.property, pin)
	rooms = doc._occupied_rooms(checking_in=False)
	doc.status = "Confirmed"
	frappe.flags.kamra_status_transition = True
	try:
		doc.save()
	finally:
		frappe.flags.kamra_status_transition = False
	doc.db_set({"actual_check_in": None, "checked_in_at": None, "checked_in_by": None},
	           update_modified=False)
	# nobody is in house: the next check-in stamps everyone's arrival again
	for occ in doc.get("occupants") or []:
		if occ.get("arrived_at"):
			occ.db_set("arrived_at", None, update_modified=False)
	for room in rooms:
		if frappe.db.get_value("Room", room, "housekeeping_status") == "Out of Order":
			frappe.db.set_value("Room", room, "occupancy_status", "Vacant")
		else:
			frappe.db.set_value("Room", room, {"occupancy_status": "Vacant",
			                                   "housekeeping_status": "Dirty"})
	key_result = _revoke_stay_keys(doc, rooms)
	from kamra.savings import log_action
	log_action("reverse_check_in", "Reservation", doc.name, doc.property,
	           rationale=f"{doc.guest_name}: {reason}")
	return {"ok": True, "reservation": doc.name, "status": doc.status,
	        "key_result": key_result}


def _revoke_stay_keys(doc, rooms: list[str]) -> dict | None:
	"""Cancel the stay's keys for every room it held on a connected lock
	system (door_lock revoke_keys). The manual adapter has nothing to call:
	the desk collects the cards. A connector failure is shown, never raised."""
	from kamra.door_lock import get_adapter
	adapter = None
	try:
		adapter = get_adapter(doc.property)
		if adapter.key == "manual" or not adapter.supports_revoke or not rooms:
			return None
		results = [adapter.revoke_keys(doc.property, doc.name, room) for room in rooms]
	except Exception:
		key = adapter.key if adapter else None
		frappe.log_error(title=f"Door lock {key} revoke_keys failed")
		return {"ok": False, "adapter": key, "manual": False,
		        "message": _("The lock system did not answer. Cancel the keys at the encoder.")}
	ok = all(r.ok for r in results)
	message = next((r.message for r in results if not r.ok), results[-1].message)
	from kamra.savings import log_action
	log_action("revoke_keys", "Reservation", doc.name, doc.property,
	           rationale=f"check-in reversed, keys for {', '.join(rooms)} via "
	                     f"{adapter.key}: {'ok' if ok else 'failed'}")
	return {"ok": ok, "adapter": adapter.key,
	        "manual": any(r.manual for r in results), "message": message}


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "reinstate_checkout")
def reinstate_checkout(reservation: str, reason: str, pin: str | None = None):
	"""Undo a checkout made by mistake, the same business day: before the
	night audit runs. Each bill closed at checkout has its invoice
	cancelled the auditable way (the number goes to the Cancelled Invoice
	register; where the country needs it, a credit note is issued), a
	company bill comes back off the company's account, and the guest is
	in house again in the same room. Refused once the night audit has run,
	when someone else is in the room, or when the company has paid."""
	from kamra.authz import require_cashier_pin
	from kamra.folio import cancel_invoice
	from kamra.ledger import reverse_city_ledger_transfer

	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Say why the checkout is being undone."))
	doc = frappe.get_doc("Reservation", reservation)
	from kamra.ledger import calc_digits
	digits = calc_digits(doc.property)
	if doc.status != "Checked Out":
		frappe.throw(_("Only a checked-out stay can be reinstated."))
	require_cashier_pin(doc.property, pin)
	from kamra.business_date import get_business_date
	from kamra.kamra.doctype.reservation.reservation import villa_lockout_bookings
	bd = get_business_date(doc.property)
	out_bd = doc.get("check_out_business_date")
	if not out_bd or str(out_bd) != str(bd):
		frappe.throw(_("The night audit has run since this checkout, so it can't "
		              "be undone. Make a new booking, or ask Finance to correct the bills."))
	# the room may already be re-let: a guest in house, or today's arrival
	# given it. The overlap guard on save misses a stay that ended today.
	rooms = doc._occupied_rooms(checking_in=False)
	taken = rooms and frappe.db.sql(
		"""SELECT name FROM `tabReservation` WHERE name != %s AND room IN %s
		   AND (status = 'Checked In'
		        OR (status IN ('Confirmed', 'Held') AND check_in_date <= %s))
		   LIMIT 1""", (doc.name, tuple(rooms), bd), as_dict=True)
	taken = taken or villa_lockout_bookings(doc.property, doc.room_type, bd,
	                                        add_days(bd, 1), exclude=doc.name, limit=1)
	if taken:
		frappe.throw(_("The room has been given to {0} since the checkout, so it "
		              "can't be undone. Move that stay first, or make a new booking.").format(
			taken[0].name))
	# only the bills this checkout closed (since the last night audit) or
	# left open; a bill settled earlier in the stay keeps its invoice and
	# its company account entry
	day_start = frappe.db.get_value(
		"Night Audit Run", {"property": doc.property, "status": ("!=", "Draft")},
		"creation", order_by="creation desc")
	folios = [f for f in frappe.get_all(
		"Folio", filters={"reservation": doc.name},
		fields=["name", "status", "invoice_number", "closed_on"])
		if f.status != "Closed" or not day_start
		or (f.closed_on and get_datetime(f.closed_on) >= get_datetime(day_start))]
	cancelled, brought_back = [], 0.0
	for f in folios:
		if f.status == "Closed" and f.invoice_number:
			cancelled.append(cancel_invoice(f.name, f"Checkout reinstated: {reason}")["cancelled"])
	for f in folios:
		brought_back += reverse_city_ledger_transfer(f.name, reason)
	doc.status = "Checked In"
	frappe.flags.kamra_status_transition = True
	try:
		doc.save(ignore_permissions=True)
	finally:
		frappe.flags.kamra_status_transition = False
	from kamra.savings import log_action
	log_action("reinstate_checkout", "Reservation", doc.name, doc.property,
	           rationale=f"{doc.guest_name}: {reason}"
	                     + (f"; invoices cancelled {', '.join(cancelled)}" if cancelled else ""))
	warnings = []
	if frappe.db.get_value("Security Deposit", {"reservation": doc.name, "status": "Withheld"}):
		warnings.append(_("The security deposit was applied to the bill at checkout and "
		                  "stays applied. Take a new deposit if the guest needs one."))
	if frappe.db.get_value("Property", doc.property, "id_retention") == "Verify & Discard":
		warnings.append(_("The guest's ID was discarded at checkout. Capture it again "
		                  "in the check-in steps."))
	return {"ok": True, "reservation": doc.name, "status": doc.status,
	        "cancelled_invoices": cancelled, "from_city_ledger": round(brought_back, digits),
	        "warnings": warnings}


@contextmanager
def _in_turn_with_the_group(group_booking: str | None):
	"""Check-outs of one group run one at a time, so two last rooms leaving
	together can't each count the other as staying. The lock is held until the
	request ends and is taken before anything else of the stay is locked."""
	if not group_booking:
		yield
		return
	try:
		frappe.db.get_value("Group Booking", group_booking, "name", for_update=True)
		yield
	except frappe.QueryDeadlockError:
		# MariaDB refuses a locking read of a row that changed after this
		# request began (another room, a payment): pressing again sees it
		frappe.throw(_("The group's rooms or bill changed while this check-out was "
		               "running. Check out again."), title=_("Check out again"))


@frappe.whitelist()
@require_perm("Reservation", "check_in_out")
def check_out(reservation: str, credit_override_reason: str | None = None,
              early_reason: str | None = None, early_fee: str | None = None,
              group_bill_override_reason: str | None = None,
              room_check_skip_reason: str | None = None):
	"""Check a guest out. What the company pays moves to the city ledger,
	after the property's credit control: a warning comes back in
	`credit_warnings`; a block refuses (CREDIT_BLOCKED) unless Finance or a
	Hotel Admin passes `credit_override_reason` (logged). Agents can't
	override.

	The last room of a group in house is refused while the group bill has a
	balance: collect it on the group bill (a company with credit has it moved
	to the city ledger). A Hotel Admin can let the group leave by passing
	`group_bill_override_reason` (logged). Agents can't override.

	Leaving before the booked date: pass `early_reason` and the stay is
	first shortened to today with the property's early-departure charge
	(early_departure, below). Without it, a property whose charge is not
	"All Nights" refuses, so unused nights are never billed by accident;
	under "All Nights" every booked night is billed as before."""
	doc = frappe.get_doc("Reservation", reservation)
	from kamra.checkout import apply_early_departure, early_departure_plan
	from kamra.room_assets import assert_room_checked, close_room_checks
	skipped_check = assert_room_checked(doc, room_check_skip_reason)
	with _in_turn_with_the_group(doc.group_booking):
		if (early_reason or "").strip():
			apply_early_departure(doc.name, early_reason, early_fee)
			doc = frappe.get_doc("Reservation", reservation)
		else:
			plan = early_departure_plan(doc)
			if plan and plan["policy"] != "All Nights":
				frappe.throw(
					_("{0} is leaving {1} night(s) early (booked to {2}). Give the reason "
					  "(early_reason) so the stay is shortened and the property's early "
					  "departure charge ({3}) applies.").format(
						doc.guest_name, plan["unused_nights"], plan["booked_check_out"],
						_(plan["policy"])),
					title=_("Leaving early"))
		from kamra.checkout import assert_no_open_bills
		assert_no_open_bills(doc)
		credit = _assert_settled(doc, credit_override_reason, group_bill_override_reason)
	# a held security deposit that the settled bill used up is recorded as
	# applied, so the Deposit ledger doesn't keep a departed guest's money
	from kamra.deposit import apply_held_to_bill
	apply_held_to_bill(doc)
	doc.status = "Checked Out"
	doc.flags.kamra_check_out = True  # passed the checks above (Reservation.validate)
	doc.save()
	_scrub_stay_ids(doc)
	close_room_checks(doc.name)
	from kamra.savings import log_action
	if skipped_check:
		log_action("room_check_skipped", "Reservation", doc.name, doc.property,
		           rationale=room_check_skip_reason.strip())
	log_action("check_out", "Reservation", doc.name, doc.property,
	           rationale=f"{doc.guest_name} departed")
	out = {"ok": True, "reservation": doc.name}
	if credit:
		out["credit_warnings"] = [
			{"company": c["company"], "reasons": c["reasons"],
			 "overridden": bool(c.get("overridden"))} for c in credit]
	return out


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def early_departure(reservation: str, reason: str, fee: str | None = None):
	"""A guest in house is leaving before the booked date: shorten the stay
	to today through the amend path (availability, channel manager and
	price follow), post the property's early-departure charge for the
	unused nights (None / One Night / All Nights) and log the reason. Then
	settle and check out as usual. `fee` other than the property's policy
	needs Finance or a Hotel Admin. checkout_context shows the plan
	(`early_departure`) before anything changes."""
	from kamra.crs import assert_property_access
	assert_property_access(frappe.db.get_value("Reservation", reservation, "property"))
	from kamra.checkout import apply_early_departure
	return apply_early_departure(reservation, reason, fee)


HK_SUPERVISOR = "Housekeeping Supervisor"
# who oversees rooms: the supervisor, the desk, and the property's admins
_ROOM_SUPERVISORS = {HK_SUPERVISOR, "Front Desk", "Hotel Admin",
                     "System Manager", "Kamra Agent"}
# what an attendant may set by hand; passing a room (Inspected / Ready) or
# taking it out of order is a supervisor's call
_ATTENDANT_STATUSES = {"Clean", "Dirty"}


def _offline_conflict(what: str, expected: str | None, current: str | None,
                      wanted: str) -> None:
	"""A change made offline carries the status it was made from. Someone
	else changed it meanwhile (and not already to the same thing): refuse,
	so the later change on the server is never overwritten."""
	if expected is None or (current or "") == expected or current == wanted:
		return
	frappe.throw(_("{0} is {1} now (it was {2} when you changed it offline), so "
	               "your change to {3} was not applied.").format(
		what, _(current or "-"), _(expected or "-"), _(wanted)))


def _is_room_supervisor() -> bool:
	return frappe.session.user == "Administrator" or \
		bool(_ROOM_SUPERVISORS & set(frappe.get_roles()))


@frappe.whitelist(methods=["POST"])
@require_perm("Room", "update_rooms")
def set_housekeeping_status(room: str, status: str, expected: str | None = None):
	"""Change a room's housekeeping status - role, property and DocPerm
	checked (#99): an attendant can mark Clean / Dirty, only a supervisor
	can pass a room or take it out of order, nobody can touch a room of a
	property they aren't assigned to, and removing Write on Room in the
	role permissions actually removes the ability. `expected` (a change
	queued offline, #228): refused if the room's status moved on since."""
	allowed = {"Clean", "Dirty", "Inspected", "Ready", "Out of Order"}
	if status not in allowed:
		frappe.throw(f"Invalid status. Use one of {sorted(allowed)}")
	r = frappe.db.get_value("Room", room, ["property", "housekeeping_status"],
	                        as_dict=True)
	if not r:
		frappe.throw(_("Room {0} not found.").format(room), frappe.DoesNotExistError)
	from kamra.crs import assert_property_access
	assert_property_access(r.property)
	frappe.has_permission("Room", "write", doc=room, throw=True)
	if status not in _ATTENDANT_STATUSES and not _is_room_supervisor():
		frappe.throw(
			_("Only a housekeeping supervisor can set a room to {0}.").format(status),
			frappe.PermissionError)
	_offline_conflict(_("Room {0}").format(room), expected, r.housekeeping_status, status)
	if status == r.housekeeping_status:
		return {"ok": True, "room": room, "status": status}
	frappe.db.set_value("Room", room, "housekeeping_status", status)
	from kamra.savings import log_action
	log_action("room_status", "Room", room, r.property,
	           rationale=f"{r.housekeeping_status or '-'} → {status}")
	if status == "Out of Order":
		# set_value skips the Room hooks, so the bell is told here
		from kamra.notifications import room_out_of_order
		room_out_of_order(r.property, room)
	# set_value skips the Room hooks, so open boards are told here too
	from kamra.realtime import notify
	notify(frappe._dict(doctype="Room", name=room, property=r.property))
	return {"ok": True, "room": room, "status": status}


@require_perm("Housekeeping Task", "do_housekeeping")
def _hk_unassign_task(task: str) -> None:
	"""A supervisor takes a task back into the pool (bulk 'clear assignment')."""
	if not _is_room_supervisor():
		frappe.throw(_("Only a housekeeping supervisor can assign tasks."),
		             frappe.PermissionError)
	doc = frappe.get_doc("Housekeeping Task", task)
	if not doc.assigned_to_user:
		return
	who = doc.assigned_to_user
	doc.assigned_to_user = None
	doc.assignment_status = "Unassigned"
	doc.save()
	from kamra.savings import log_action
	log_action("hk_unassign", "Housekeeping Task", doc.name, doc.property,
	           rationale=f"{doc.task_type} {doc.room} ✕ {who}")


HK_BULK_MAX = 500


@frappe.whitelist(methods=["POST"])
@require_perm("Room", "update_rooms")
def hk_bulk_update(rooms, action: str, status: str | None = None, user: str | None = None):
	"""Many rooms at once from the Housekeeping Board. action: `status` (set
	every room to `status`), `assign` (hand each room's open task to `user`)
	or `unassign` (clear who has each room's open task). Every room goes
	through the single-room rules (set_housekeeping_status, hk_assign_task)
	in its own savepoint, so a refused room does not stop the others: the
	result lists the rooms done and, per room, why the rest were not."""
	if isinstance(rooms, str):
		rooms = frappe.parse_json(rooms)
	rooms = list(dict.fromkeys(r for r in (rooms or []) if isinstance(r, str)))
	if not rooms:
		frappe.throw(_("Choose at least one room."))
	if len(rooms) > HK_BULK_MAX:
		frappe.throw(_("Up to {0} rooms at a time.").format(HK_BULK_MAX))
	if action not in ("status", "assign", "unassign"):
		frappe.throw(_("Unknown action {0}. Use status, assign or unassign.").format(action))
	if action == "status" and not status:
		frappe.throw(_("Choose a status."))
	if action == "assign" and not user:
		frappe.throw(_("Choose a housekeeper."))

	done, failed = [], []
	for room in rooms:
		frappe.db.savepoint("hk_bulk")
		try:
			if action == "status":
				set_housekeeping_status(room, status)
			else:
				prop = frappe.db.get_value("Room", room, "property")
				if not prop:
					frappe.throw(_("Room {0} not found.").format(room), frappe.DoesNotExistError)
				assert_property_access(prop)
				open_ = frappe.get_all(
					"Housekeeping Task", fields=["name", "task_type"], order_by="creation asc",
					filters={"room": room, "status": ("in", ["Pending", "In Progress"])})
				# the task the board shows
				task = min(open_, key=lambda t: t.task_type == "Extra Bed").name if open_ else None
				if not task:
					frappe.throw(_("Room {0} has no open housekeeping task.").format(room))
				if action == "assign":
					hk_assign_task(task, user)
				else:
					_hk_unassign_task(task)
			done.append(room)
		except (frappe.ValidationError, frappe.PermissionError) as e:
			frappe.db.rollback(save_point="hk_bulk")
			frappe.clear_messages()
			failed.append({"room": room, "error": str(e) or e.__class__.__name__})
	return {"ok": not failed, "done": done, "failed": failed}


@frappe.whitelist()
@require_perm("Room", "view_board")
def room_board(property: str):
	"""Every room at a glance for the housekeeping supervisor: status,
	occupancy, who is in it, and its open task - the board the desk has,
	inside the Housekeeping module (#99)."""
	from kamra.crs import assert_property_access
	assert_property_access(property)
	rooms = frappe.get_all(
		"Room", filters={"property": property},
		fields=["name", "room_number", "room_type", "floor",
		        "housekeeping_status", "occupancy_status"],
		order_by="room_number asc",
	)
	in_house = {
		r.room: r for r in frappe.get_all(
			"Reservation",
			filters={"property": property, "status": "Checked In",
			         "room": ("is", "set")},
			fields=["room", "guest_name", "check_out_date", "is_day_use",
			        "planned_check_out_time", "status"])}
	tasks = {}
	for t in frappe.get_all(
			"Housekeeping Task",
			filters={"property": property,
			         "status": ("in", ["Pending", "In Progress"])},
			fields=["name", "room", "task_type", "status", "priority",
			        "assigned_to_user", "due_by"],
			order_by="creation asc"):
		# a bed to bring never hides the room's clean
		if t.room not in tasks or tasks[t.room].task_type == "Extra Bed":
			tasks[t.room] = t
	names = {u.name: u.full_name for u in frappe.get_all(
		"User", filters={"name": ("in", list({t.assigned_to_user for t in
		                                      tasks.values() if t.assigned_to_user}))},
		fields=["name", "full_name"])} if tasks else {}
	# a room held out of service today (Room Blocks), as the Room Board shows it
	from kamra.business_date import get_business_date
	today = getdate(get_business_date(property))
	blocks = {}
	for b in frappe.get_all(
			"Room Block",
			filters={"property": property, "block_status": "Active",
			         "from_date": ("<=", today), "to_date": (">", today)},
			fields=["room", "reason", "to_date"], order_by="from_date asc"):
		blocks.setdefault(b.room, b)
	for r in rooms:
		stay = in_house.get(r.name)
		r["guest_name"] = stay.guest_name if stay else None
		b = blocks.get(r.name)
		r["block"] = {"reason": b.reason, "to_date": str(b.to_date)} if b else None
		# Day-use is due only once its planned ETD has passed; overnight
		# stays stay date-based (checkout date ≤ today).
		from kamra.day_use import is_due_out as _is_due_out
		r["due_out"] = bool(stay and _is_due_out(stay))
		# a day-use room turns the same day: housekeeping plans on its slot
		r["day_use"] = bool(stay and stay.is_day_use)
		r["etd"] = hhmm(stay.planned_check_out_time) \
			if stay and stay.planned_check_out_time else None
		t = tasks.get(r.name)
		r["task"] = {
			"name": t.name, "type": t.task_type, "status": t.status,
			"priority": t.priority,
			"assignee": names.get(t.assigned_to_user) or t.assigned_to_user,
		} if t else None
	from kamra.floors import floors_for
	room_types = [{"name": t.name, "room_type_name": t.room_type_name} for t in frappe.get_all(
		"Room Type", filters={"property": property}, fields=["name", "room_type_name"],
		order_by="room_type_name asc")]
	from kamra.turnover import requires_inspection
	return {"rooms": rooms, "can_supervise": _is_room_supervisor(),
	        "floors": floors_for(property), "room_types": room_types,
	        "requires_inspection": requires_inspection(property)}


@frappe.whitelist()
@require_perm("Room", "view_tape")
@price_cache
def availability_calendar(property: str, start_date: str | None = None, days: int = 14):
	"""Per room-type, per date: rooms available and the 2-adult rate.
	Powers the calendar view and, later, the agent's availability tool."""
	from kamra.group_blocks import block_hold_by_night
	from kamra.kamra.doctype.reservation.reservation import villa_locked_nights
	from kamra.pricing import active_season, seasoned_rate
	from kamra.siu.availability import (capacity_by_night, has_active_sius,
	                                    unsold_by_night)

	start = start_date or nowdate()
	days = min(int(days), 31)
	dates = [add_days(start, i) for i in range(days)]

	room_types = frappe.get_all(
		"Room Type",
		filters={"property": property, "disabled": 0},
		fields=["name", "room_type_name", "base_price"],
		order_by="base_price asc",
	)
	from frappe.utils import getdate

	end = add_days(start, days)
	rows = []
	for rt in room_types:
		rt_doc = frappe.get_doc("Room Type", rt.name)

		def _display_rate(date, rt_doc=rt_doc, rt_name=rt.name):
			"""The 2-adult shelf rate for one night. Priced per night rather
			than once for the range, so a day-scoped rule (small-group
			pricing, a weekend season) shows on the right columns."""
			return float(seasoned_rate(
				active_season(property, date, rt_name), rt_doc, 2, 0, date))

		# nights the villa <-> room lockout or a group block takes off sale
		locked = villa_locked_nights(property, rt.name, start, end)
		held = block_hold_by_night(property, rt.name, dates)
		if has_active_sius(property, rt.name):
			caps = capacity_by_night(property, rt.name, start, end)
			total = max(caps) if caps else 0
			cells = []
			for i, date in enumerate(dates):
				cap = caps[i] if i < len(caps) else 0
				cells.append({
					"date": str(date),
					"available": 0 if str(date) in locked
					else max(0, cap - held.get(str(date), 0)),
					"rate": _display_rate(date),
				})
		else:
			total = frappe.db.count(
				"Room",
				{"property": property, "room_type": rt.name},
			)
			bookings = frappe.get_all(
				"Reservation",
				filters={
					"room_type": rt.name,
					"status": ("in", ["Confirmed", "Checked In"]),
					"check_in_date": ("<", end),
					"check_out_date": (">", start),
				},
				fields=["check_in_date", "check_out_date"],
			)
			cells = []
			for date in dates:
				d = getdate(date)
				taken = sum(
					1 for b in bookings
					if getdate(b.check_in_date) <= d < getdate(b.check_out_date)
				)
				cells.append({
					"date": str(date),
					"available": 0 if str(date) in locked
					else max(0, total - taken - held.get(str(date), 0)),
					"rate": _display_rate(date),
				})
		# stays with no room number take no physical room, but are sold
		unsold = unsold_by_night(property, rt.name, dates)
		if unsold is not None:
			for cell, left in zip(cells, unsold):
				cell["available"] = min(cell["available"], left)
		rows.append({
			"room_type": rt.name,
			"room_type_name": rt.room_type_name,
			"total_rooms": total,
			"cells": cells,
		})
	return {"start": str(start), "days": days, "dates": [str(d) for d in dates],
	        "room_types": rows}


def _hold_seconds_left(res) -> int | None:
	"""Seconds until an unconfirmed hold lapses (the client counts down from
	it, so server and browser clocks never have to agree)."""
	if res.status not in ("Held", "Pending Payment") or not res.get("hold_expires_on"):
		return None
	return max(0, int((get_datetime(res.hold_expires_on) - now_datetime()).total_seconds()))


@frappe.whitelist()
@require_perm("Room", "view_tape")
def tape_chart(property: str, start_date: str | None = None, days: int = 14):
	"""Rooms × dates grid with reservation bars - the front desk's home."""
	from frappe.utils import getdate

	start = getdate(start_date or nowdate())
	days = min(int(days), 31)
	end = add_days(start, days)

	rooms = frappe.get_all(
		"Room", filters={"property": property},
		fields=["name", "room_number", "room_type", "housekeeping_status",
		        "occupancy_status", "floor"],
		order_by="room_type asc, room_number asc",
	)
	# room-type labels (accordion headers show the name, not the Link id)
	rt_names = {
		rt.name: rt.room_type_name for rt in frappe.get_all(
			"Room Type", filters={"property": property},
			fields=["name", "room_type_name"])}
	for r in rooms:
		r["room_type_name"] = rt_names.get(r.room_type, r.room_type)
	bookings = frappe.get_all(
		"Reservation",
		filters={
			"property": property, "room": ("is", "set"),
			"status": ("in", ["Confirmed", "Checked In", "Held", "Pending Payment"]),
			"check_in_date": ("<", end), "check_out_date": (">=", start),
		},
		fields=["name", "room", "guest", "guest_name", "status",
		        "check_in_date", "check_out_date", "is_day_use", "adults",
		        "planned_check_in_time", "planned_check_out_time",
		        "precheckin_status", "source", "booking_type", "company",
		        "travel_agent", "group_booking", "hold_expires_on", "direct_source"],
	)
	from kamra.booking_sources import relabel
	relabel(bookings)
	# a stay that left on the first day is gone from the chart; a day-use stay
	# on that day checks out the same day and is still on it
	bookings = [b for b in bookings
	            if b.is_day_use or getdate(b.check_out_date) > start]
	# VIP flag rides in from the guest profile (one lookup per distinct guest)
	guests = {b.guest for b in bookings if b.guest}
	vip = set(frappe.get_all(
		"Guest", filters={"name": ("in", list(guests)), "vip": 1},
		pluck="name")) if guests else set()
	by_room = {}
	for b in bookings:
		b["vip"] = 1 if b.guest in vip else 0
		b["hold_seconds_left"] = _hold_seconds_left(b)
		b.pop("hold_expires_on", None)
		by_room.setdefault(b.room, []).append(b)
	# rooms held out of sale (house use, VIP, maintenance) draw as bands too
	blocks = frappe.get_all(
		"Room Block",
		filters={
			"property": property, "block_status": "Active",
			"from_date": ("<", end), "to_date": (">", start),
		},
		fields=["name", "room", "reason", "from_date", "to_date", "note"],
	)
	blocks_by_room = {}
	for k in blocks:
		blocks_by_room.setdefault(k.room, []).append(k)
	for r in rooms:
		r["bookings"] = by_room.get(r.name, [])
		r["blocks"] = blocks_by_room.get(r.name, [])

	# changeover conflicts: same room turns over today and the incoming
	# guest lands before (or within the hk buffer of) the outgoing one
	conflicts = []
	for r in rooms:
		by_date_out = {str(b.check_out_date): b for b in r["bookings"]
		               if b.planned_check_out_time}
		for b in r["bookings"]:
			out = by_date_out.get(str(b.check_in_date))
			if not out or out.name == b.name or not b.planned_check_in_time:
				continue
			eta = hhmm(b.planned_check_in_time)
			etd = hhmm(out.planned_check_out_time)
			# both have to be clock times: None <= "10:00" raises
			if eta and etd and eta <= etd:
				conflicts.append({
					"room": r.name, "room_number": r.room_number,
					"date": str(b.check_in_date),
					"out_res": out.name, "out_guest": out.guest_name,
					"etd": etd,
					"in_res": b.name, "in_guest": b.guest_name,
					"eta": eta,
				})

	# The bars and the stay panel keep the first five characters of these.
	# Done after the conflict scan: a midnight timedelta is falsy, and the
	# scan still treats that as "no time".
	for b in bookings:
		b["planned_check_in_time"] = hhmm(b.planned_check_in_time)
		b["planned_check_out_time"] = hhmm(b.planned_check_out_time)
	_add_tape_balances(bookings)

	# the day-by-day house position: sold vs capacity vs the overbooking
	# ceiling, plus the demand tier the pricing engine is applying
	from kamra.pricing import demand_tier, forecast_occupancy
	prop_ob = float(frappe.get_cached_doc("Property", property)
	                .get("overbooking_pct") or 0)
	capacity = len(rooms)
	position = []
	for i in range(days):
		d = str(add_days(start, i))
		occ = forecast_occupancy(property, d)
		sold = round(occ * capacity / 100) if capacity else 0
		tier = demand_tier(property, "", d, occupancy=occ)
		position.append({
			"date": d, "sold": sold, "capacity": capacity,
			"occupancy": occ,
			"limit": int(capacity * (1 + prop_ob / 100)),
			"overbooked": sold > capacity,
			"premium_pct": tier["premium_pct"] if tier else 0,
			"min_rate": tier["min_rate"] if tier else 0,
		})

	return {
		"start": str(start), "days": days,
		"dates": [str(add_days(start, i)) for i in range(days)],
		"rooms": rooms,
		"position": position,
		"conflicts": conflicts,
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def send_precheckin_link(reservation: str, channel: str = "WhatsApp"):
	"""Send the guest their self check-in link (mints a token if needed). Sends
	over a connected channel when there is one; otherwise returns the link for
	the desk to share. Marks when it went out so the arrivals board can show it;
	a link nobody was sent is not marked."""
	res = frappe.db.get_value(
		"Reservation", reservation,
		["name", "property", "guest", "guest_name", "precheckin_token"],
		as_dict=True)
	if not res:
		frappe.throw("Reservation not found.")
	if not res.precheckin_token:
		res.precheckin_token = frappe.generate_hash(length=32)
		frappe.db.set_value("Reservation", reservation, "precheckin_token",
		                    res.precheckin_token)

	link = f"{frappe.utils.get_url()}/kamra/checkin/{res.precheckin_token}"
	phone = frappe.db.get_value("Guest", res.guest, "phone") if res.guest else None
	sent = False
	if phone:
		try:
			from kamra.agents_channels import send_outbound
			# send_outbound reports a dropped message ({"sent": False}) rather
			# than raising, e.g. when no channel is connected
			out = send_outbound(res.property, channel, phone,
			                    f"Hi {res.guest_name}, check in early and skip the "
			                    f"front-desk queue for your stay: {link}")
			sent = bool(out and out.get("sent"))
		except Exception:
			sent = False  # no live channel; fall back to returning the link

	if sent:
		frappe.db.set_value("Reservation", reservation, "precheckin_link_sent",
		                    frappe.utils.now_datetime())
	from kamra.savings import log_action
	log_action("send_precheckin_link", "Reservation", reservation, res.property,
	           minutes_saved=2,
	           rationale=f"Self check-in link {'sent via ' + channel if sent else 'generated'}")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return {"ok": True, "link": link, "sent": sent,
	        "channel": channel if sent else None}


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def set_stay_times(reservation: str, eta: str | None = None,
                   etd: str | None = None):
	"""Set the planned arrival (ETA) and departure (ETD) times for any stay.
	These drive the hotel-position view on the tape chart: back-to-back
	rooms conflict when the incoming guest lands before the outgoing one
	leaves, and the day's arrival flow is planned around them.

	On a day-use stay the times also re-price an hourly or block rate plan
	(same write path as booking — Reservation.save → apply_pricing)."""
	doc = frappe.get_doc("Reservation", reservation)
	eta, etd = _stay_slot(str(doc.check_in_date), str(doc.check_out_date),
	                      eta, etd)
	log_row("set_stay_times", "Reservation", doc.name, doc.property,
	        f"{doc.guest_name}: arrival {str(eta)[:5] if eta else 'not set'}, "
	        f"departure {str(etd)[:5] if etd else 'not set'}")
	if cint(doc.is_day_use):
		# an in-house guest's hours already started; a booking's must not be gone
		if doc.status != "Checked In":
			_slot_not_past(doc.property, doc.check_in_date, eta, etd)
		doc.planned_check_in_time = eta or None
		doc.planned_check_out_time = etd or None
		doc.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
		return {"ok": True, "amount_after_tax": float(doc.amount_after_tax or 0)}
	frappe.db.set_value("Reservation", reservation, {
		"planned_check_in_time": eta or None,
		"planned_check_out_time": etd or None,
	})
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def set_day_use_times(reservation: str, from_time: str, to_time: str):
	"""Set planned check-in/out times for a day-use booking (drives the hourly
	tape view)."""
	return set_stay_times(reservation, from_time, to_time)


OCCUPANCY_ON_BOOKS_MAX_NIGHTS = 90


@frappe.whitelist()
@require_roles("Revenue Manager")
def occupancy_on_books(property: str, start_date: str, end_date: str | None = None):
	"""Occupancy on the books per night, start_date to end_date (both
	nights included, at most 90): confirmed and in-house reservations over
	all rooms, as pricing's hurdle tiers see it. Rooms on the books, not a
	forecast."""
	from kamra.pricing import forecast_occupancy
	start = getdate(start_date)
	end = getdate(end_date or start_date)
	nights = (end - start).days + 1
	if nights < 1:
		frappe.throw(_("The end date is before the start date."))
	if nights > OCCUPANCY_ON_BOOKS_MAX_NIGHTS:
		frappe.throw(_("Ask for {0} nights or fewer at a time.").format(
			OCCUPANCY_ON_BOOKS_MAX_NIGHTS))
	# ponytail: one count query per night, fine at 90 nights; one grouped
	# query if the cap ever goes up
	return {
		"property": property,
		"rooms": frappe.db.count("Room", {"property": property}),
		"nights": [{"date": str(d), "occupancy_pct": forecast_occupancy(property, d)}
		           for d in (add_days(start, i) for i in range(nights))],
	}


@frappe.whitelist()
@require_perm("Property", "view_briefing")
def position_briefing(property: str, date: str | None = None):
	"""The GM / front-desk position briefing - what Kamra Agent reads out
	at the morning meeting: today's occupancy against the overbooking
	ceiling, arrivals with ETAs, departures with ETDs and balances,
	back-to-back conflicts, the demand tier pricing is applying, and a
	7-day outlook."""
	from frappe.utils import getdate

	from kamra.pricing import demand_tier, forecast_occupancy

	d = str(getdate(date or nowdate()))
	prop = frappe.get_cached_doc("Property", property)
	capacity = frappe.db.count("Room", {"property": property})
	ob_pct = float(prop.get("overbooking_pct") or 0)

	arrivals = frappe.get_all(
		"Reservation",
		filters={"property": property, "check_in_date": d,
		         "status": "Confirmed"},
		fields=["name", "guest_name", "room", "room_type",
		        "planned_check_in_time", "adults", "children",
		        "precheckin_status", "company", "group_booking"],
		order_by="planned_check_in_time asc")
	departures = frappe.get_all(
		"Reservation",
		filters={"property": property, "check_out_date": d,
		         "status": "Checked In"},
		fields=["name", "guest_name", "room",
		        "planned_check_out_time"],
		order_by="planned_check_out_time asc")
	for a in arrivals:
		a["eta"] = hhmm(a.planned_check_in_time) if a.planned_check_in_time else None
		a["planned_check_in_time"] = a["eta"]
		a["room_no"] = (a.room or "").split("-")[-1] or None
	for dep in departures:
		dep["etd"] = hhmm(dep.planned_check_out_time) if dep.planned_check_out_time else None
		dep["planned_check_out_time"] = dep["etd"]
		dep["room_no"] = (dep.room or "").split("-")[-1]
	# what check-out will ask for, unposted nights included
	dep_money = _stay_balances([dep.name for dep in departures])
	for dep in departures:
		dep["balance_due"] = (dep_money.get(dep.name) or {}).get("due", 0.0)

	# back-to-back: departure and arrival share a room today and the times cross
	conflicts = []
	dep_by_room = {x.room: x for x in departures if x.room and x.etd}
	for a in arrivals:
		out = dep_by_room.get(a.room)
		if out and a["eta"] and a["eta"] <= out["etd"]:
			conflicts.append({
				"room_no": out["room_no"], "out_guest": out.guest_name,
				"etd": out["etd"], "in_guest": a.guest_name, "eta": a["eta"]})

	outlook = []
	for i in range(7):
		day = str(add_days(d, i))
		occ = forecast_occupancy(property, day)
		tier = demand_tier(property, "", day, occupancy=occ)
		outlook.append({"date": day, "occupancy": occ,
		                "premium_pct": tier["premium_pct"] if tier else 0,
		                "min_rate": tier["min_rate"] if tier else 0})

	occ_today = outlook[0]["occupancy"]
	out = {
		"date": d,
		"occupancy": occ_today,
		"sold": round(occ_today * capacity / 100) if capacity else 0,
		"capacity": capacity,
		"overbooking_pct": ob_pct,
		"overbooking_limit": int(capacity * (1 + ob_pct / 100)),
		"arrivals": arrivals,
		"departures": departures,
		"changeover_conflicts": conflicts,
		"demand_tier": ({"premium_pct": outlook[0]["premium_pct"],
		                 "min_rate": outlook[0]["min_rate"]}
		                if outlook[0]["premium_pct"] or outlook[0]["min_rate"]
		                else None),
		"outlook": outlook,
	}
	# the front desk sees no occupancy or rates, as on the dashboard
	# (kamra.dashboards.FIGURE_ROLES); balances due stay, the desk collects them
	from kamra.dashboards import sees_figures
	if not sees_figures():
		for k in ("occupancy", "sold", "overbooking_pct", "overbooking_limit",
		          "demand_tier", "outlook"):
			out.pop(k)
		out["figures_hidden"] = True
	return out


# Demand tiers are a revenue control: the revenue manager sets them (the
# Settings -> Revenue card), the desk and finance keep the access they had.
HURDLE_ROLES = ("Front Desk", "Finance", "Revenue Manager", "Kamra Agent")


@frappe.whitelist()
@require_perm("Hurdle Rate", "manage_hurdles")
def hurdle_rates(property: str):
	"""The demand tiers: at each occupancy threshold, the premium applied
	and the minimum sell rate enforced. A row with a room type applies to
	that type only and beats the property-wide row at the same threshold."""
	rows = frappe.get_all(
		"Hurdle Rate", filters={"property": property, "disabled": 0},
		fields=["name", "room_type", "occupancy_from", "premium_pct",
		        "min_rate"],
		order_by="occupancy_from asc")
	names = {r.room_type for r in rows if r.room_type}
	labels = dict(frappe.get_all(
		"Room Type", filters={"name": ("in", list(names))},
		fields=["name", "room_type_name"], as_list=True)) if names else {}
	for r in rows:
		r["room_type_name"] = labels.get(r.room_type) if r.room_type else None
	return rows


@frappe.whitelist(methods=["POST"])
@require_perm("Hurdle Rate", "manage_hurdles", scope={"name": "Hurdle Rate"})
def save_hurdle_rate(property: str, occupancy_from: float,
                     premium_pct: float = 0, min_rate: float = 0,
                     room_type: str | None = None, name: str | None = None):
	occ = float(occupancy_from)
	prem = float(premium_pct or 0)
	mrate = float(min_rate or 0)
	if not (0 <= occ <= 100):
		frappe.throw("Occupancy threshold must be between 0 and 100.")
	if prem < 0 or mrate < 0:
		frappe.throw("Premium and hurdle must not be negative.")

	room_type = _normalize_optional_room_type(property, room_type)

	was_updated = False
	previous = None
	removed_duplicates: list[str] = []

	if name:
		doc = frappe.get_doc("Hurdle Rate", name)
		# a name from another property must not be rewritten into this one
		if doc.property != property:
			frappe.throw("Hurdle Rate does not belong to this property.", frappe.PermissionError)
		previous = {
			"occupancy_from": float(doc.occupancy_from or 0),
			"premium_pct": float(doc.premium_pct or 0),
			"min_rate": float(doc.min_rate or 0),
			"room_type": doc.room_type or None,
		}
		was_updated = True
	else:
		existing = frappe.get_all(
			"Hurdle Rate",
			filters={"property": property, "disabled": 0},
			fields=["name", "room_type", "occupancy_from", "premium_pct", "min_rate"],
			order_by="modified desc",
		)
		matches = [
			r for r in existing
			if (r.get("room_type") or None) == (room_type or None)
			and abs(float(r.get("occupancy_from") or 0) - occ) < 1e-6
		]
		if matches:
			doc = frappe.get_doc("Hurdle Rate", matches[0]["name"])
			previous = {
				"occupancy_from": float(doc.occupancy_from or 0),
				"premium_pct": float(doc.premium_pct or 0),
				"min_rate": float(doc.min_rate or 0),
				"room_type": doc.room_type or None,
			}
			was_updated = True
			for dup in matches[1:]:
				frappe.delete_doc("Hurdle Rate", dup["name"], ignore_permissions=True)
				removed_duplicates.append(dup["name"])
		else:
			doc = frappe.new_doc("Hurdle Rate")

	doc.update({
		"property": property,
		"room_type": room_type or None,
		"occupancy_from": occ,
		"premium_pct": prem,
		"min_rate": mrate,
	})
	# the permission gate above is the guard; Revenue Manager has no DocPerm
	doc.save(ignore_permissions=True)
	return {
		"ok": True,
		"name": doc.name,
		"updated": was_updated,
		"previous": previous,
		"occupancy_from": occ,
		"premium_pct": prem,
		"min_rate": mrate,
		"room_type": room_type or None,
		"duplicates_removed": removed_duplicates,
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Hurdle Rate", "manage_hurdles", scope={"name": "Hurdle Rate"})
def delete_hurdle_rate(name: str | None = None, property: str | None = None,
                       occupancy_from: float | None = None, room_type: str | None = None):
	if name:
		if property:
			doc_prop = frappe.db.get_value("Hurdle Rate", name, "property")
			if doc_prop and doc_prop != property:
				frappe.throw("Hurdle Rate does not belong to this property.", frappe.PermissionError)
		frappe.delete_doc("Hurdle Rate", name, ignore_permissions=True)
		return {"ok": True, "deleted": [name]}

	if not property or occupancy_from is None:
		frappe.throw("Provide either 'name' or 'occupancy_from' to delete a hurdle rate.")

	occ = float(occupancy_from)
	norm_rt = _normalize_optional_room_type(property, room_type)
	existing = frappe.get_all(
		"Hurdle Rate",
		filters={"property": property, "disabled": 0},
		fields=["name", "room_type", "occupancy_from"],
	)
	matches = [
		r["name"] for r in existing
		if (r.get("room_type") or None) == (norm_rt or None)
		and abs(float(r.get("occupancy_from") or 0) - occ) < 1e-6
	]
	if not matches:
		frappe.throw(
			f"No active hurdle rate found for occupancy >= {occ:g}%"
			+ (f" and room_type '{norm_rt}'." if norm_rt else " (all room types).")
		)
	for rec_name in matches:
		frappe.delete_doc("Hurdle Rate", rec_name, ignore_permissions=True)
	return {"ok": True, "deleted": matches}


def _add_tape_balances(bookings: list) -> None:
	"""Paid and still owed on each tape bar, for the stay panel - the same
	figures as the Today board. Left out for a user who doesn't handle
	money (housekeeping can open the tape too)."""
	from kamra.rooms import _MONEY_ROLES, _can
	if not _can(_MONEY_ROLES):
		return
	money = _stay_balances([b.name for b in bookings])
	for b in bookings:
		m = money.get(b.name) or {}
		b["paid_total"] = m.get("paid", 0.0)
		b["balance_due"] = m.get("due", 0.0)


@frappe.whitelist()
@require_perm("Room", "view_tape")
def tape_chart_hourly(property: str, date: str | None = None):
	"""Single-day, rooms x hours. Day-use bookings sit at their planned times;
	an overnight stay covering this day shows as a full-width occupied band."""
	from frappe.utils import getdate

	d = getdate(date or nowdate())
	prop = frappe.get_cached_doc("Property", property)

	def _hour(v, default):
		try:
			return int(str(v).split(":")[0])
		except (ValueError, AttributeError):
			return default

	start_h = _hour(prop.get("hourly_view_start"), 6)
	end_h = _hour(prop.get("hourly_view_end"), 23) or 23
	if end_h <= start_h:
		start_h, end_h = 6, 23

	rooms = frappe.get_all(
		"Room", filters={"property": property},
		fields=["name", "room_number", "room_type", "housekeeping_status",
		        "occupancy_status"],
		order_by="room_type asc, room_number asc")
	rt_names = {rt.name: rt.room_type_name for rt in frappe.get_all(
		"Room Type", filters={"property": property},
		fields=["name", "room_type_name"])}
	for r in rooms:
		r["room_type_name"] = rt_names.get(r.room_type, r.room_type)

	from kamra.reservation_state import LIVE_STATUSES
	rows = frappe.get_all(
		"Reservation",
		filters={"property": property, "room": ("is", "set"),
		         "status": ("in", list(LIVE_STATUSES)),
		         "check_in_date": ("<=", str(d)),
		         "check_out_date": (">=", str(d))},
		fields=["name", "room", "guest", "guest_name", "status", "is_day_use",
		        "check_in_date", "check_out_date", "planned_check_in_time",
		        "planned_check_out_time", "source", "booking_type", "company",
		        "group_booking", "travel_agent", "direct_source"])
	from kamra.booking_sources import relabel
	relabel(rows)
	vipset = set(frappe.get_all(
		"Guest", filters={"name": ("in", [r.guest for r in rows if r.guest] or [""]),
		                  "vip": 1}, pluck="name"))
	by_room = {}
	for b in rows:
		b["vip"] = 1 if b.guest in vipset else 0
		# overnight (multi-day) stay that includes today -> full band, no times
		b["overnight"] = 0 if b.is_day_use else 1
		if b.is_day_use:
			def _hhmm(t, fallback):
				if not t:
					return fallback
				parts = str(t).split(":")
				return f"{int(parts[0]):02d}:{parts[1] if len(parts) > 1 else '00'}"
			b["from_hour"] = _hhmm(b.planned_check_in_time, "10:00")
			b["to_hour"] = _hhmm(b.planned_check_out_time, "18:00")
		by_room.setdefault(b.room, []).append(b)
	_add_tape_balances(rows)
	for r in rooms:
		r["bookings"] = by_room.get(r.name, [])
	return {"date": str(d), "start_hour": start_h, "end_hour": end_h,
	        "rooms": rooms}


@frappe.whitelist()
@require_perm("Venue Booking", "manage_functions")
def venue_calendar(property: str, start_date: str | None = None, days: int = 14):
	"""Venues × dates with their bookings - the banquet/function diary. Shows
	each venue's schedule so you can see availability and spot conflicts."""
	from frappe.utils import getdate

	start = getdate(start_date or nowdate())
	days = min(int(days), 31)
	end = add_days(start, days)
	venues = frappe.get_all(
		"Venue", filters={"property": property, "disabled": 0},
		fields=["name", "venue_name", "capacity", "base_price"],
		order_by="venue_name asc")
	bookings = frappe.get_all(
		"Venue Booking",
		filters={"property": property,
		         "event_date": ("between", [str(start), str(add_days(end, -1))])},
		fields=["name", "venue", "event_type", "status", "event_date",
		        "start_time", "end_time", "customer_name", "attendees",
		        "quoted_amount", "advance_received"],
		order_by="event_date asc, start_time asc")
	by_venue = {}
	for b in bookings:
		b["start_time"] = str(b.start_time or "")[:5]
		b["end_time"] = str(b.end_time or "")[:5]
		b["event_date"] = str(b.event_date)
		by_venue.setdefault(b.venue, []).append(b)
	for v in venues:
		v["bookings"] = by_venue.get(v.name, [])
	return {
		"start": str(start), "days": days,
		"dates": [str(add_days(start, i)) for i in range(days)],
		"venues": venues,
	}


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def move_reservation(reservation: str, new_room: str,
                     reason: str | None = None, confirm_price: int = 0,
                     rate_mode: str = "destination",
                     agreed_rate: float | None = None):
	"""Room move / upgrade - mid-stay or before arrival. Overlap guard re-runs.
	One writer for the tape chart, the reservation drawer and the GRC (#113).

	The new room may be a DIFFERENT room type (e.g. Standard -> Suite): the
	reservation's room type follows the room it moves into, so upgrades and
	downgrades are allowed. If the booking auto-prices, the new type's rate
	is quoted and locked - shown first by room_move_preview, and refused
	unless confirm_price=1 when it changes the bill. A same-type move keeps
	the locked nightly rates; a manually-priced booking keeps its amount.

	rate_mode: "destination" (the new type's rate, above), "source" (keep
	what the guest pays now; later changes of dates or meals keep the room
	price of the nights already booked, and added nights take the new type's
	rate) or "custom" (agreed_rate per night; Revenue Manager / admins only).

	Also gives a room to a stay without one, or to a Held / Pending Payment
	stay. When the room is taken the move is refused and the error answer
	carries `free_rooms`: rooms free for the stay's dates, same type first
	(free_rooms_instead)."""
	doc = frappe.get_doc("Reservation", reservation)
	from kamra.crs import assert_property_access
	assert_property_access(doc.property)
	# an enquiry or payment hold keeps its room too, so it can be given one
	if doc.status not in ("Confirmed", "Checked In", "Held", "Pending Payment"):
		frappe.throw("Only active reservations can be moved.")
	if frappe.db.get_value("Room", new_room, "property") != doc.property:
		frappe.throw(_("Room {0} is not in this property.").format(new_room))
	old_room = doc.room
	old_type = doc.room_type
	old_amount = float(doc.amount_after_tax or 0)
	new_type = frappe.db.get_value("Room", new_room, "room_type")
	_require_price_confirmation(
		_move_price(doc, new_type, rate_mode, agreed_rate), confirm_price, doc.property)
	doc.room = new_room
	if rate_mode == "source":
		# keep what the guest pays: re-key the lock so the save keeps the rates
		doc.rate_lock_key = doc.rate_lock_key_for(doc.quote_inputs())
		if new_type != old_type:
			doc.price_kept_for = doc.sold_as_key()  # later changes keep them
	from kamra.kamra.doctype.reservation.reservation import InventoryRefused
	try:
		doc.save()
	except InventoryRefused:
		# the room is taken: answer with the rooms that are free instead
		frappe.response["free_rooms"] = free_rooms_instead(doc.name)
		raise
	if doc.status == "Checked In" and old_room and old_room != new_room:
		frappe.db.set_value("Room", old_room,
		                    {"occupancy_status": "Vacant",
		                     "housekeeping_status": "Dirty"})
		frappe.db.set_value("Room", new_room, "occupancy_status", "Occupied")
	if old_room and old_room != new_room:
		# an open restaurant bill already belongs to this stay (it posts to
		# the stay's folio); its room follows so the outlet shows the new one
		for order in frappe.get_all("POS Order", pluck="name", filters={
				"reservation": doc.name, "room": old_room,
				"status": ("not in", ["Delivered", "Cancelled"])}):
			frappe.db.set_value("POS Order", order, "room", new_room)
		# so does a room check the desk asked for before check-out
		from kamra.room_assets import follow_room_move
		follow_room_move(doc)
	from kamra.localization import amount_text
	from kamra.savings import log_action
	note = f"{old_room} → {new_room}"
	if new_type and new_type != old_type:
		note += f" · {old_type} → {new_type}"
	from kamra.ledger import calc_digits, cent_tol
	digits = calc_digits(doc.property)
	if abs(float(doc.amount_after_tax or 0) - old_amount) >= cent_tol(0.01, digits):
		note += (f" · re-priced {amount_text(doc.property, old_amount)} → "
		         f"{amount_text(doc.property, doc.amount_after_tax)} (confirmed)")
	if rate_mode != "destination":
		note += f" · rate: {rate_mode}"
	if rate_mode == "custom":
		from kamra.webhooks import emit_rate_overridden
		emit_rate_overridden(doc.property, {
			"scope": "stay", "reservation": doc.name, "room_type": doc.room_type,
			"room": doc.room, "rate": float(agreed_rate or 0),
			"start_date": str(doc.check_in_date), "end_date": str(doc.check_out_date),
			"previous_amount": round(old_amount, digits),
			"amount_after_tax": round(float(doc.amount_after_tax or 0), digits),
			"reason": (reason or "").strip() or None})
	if (reason or "").strip():
		note += f" · {reason.strip()[:500]}"
	log_action("room_move", "Reservation", doc.name, doc.property, rationale=note)
	return {"ok": True, "room": doc.room, "room_type": doc.room_type,
	        "amount_after_tax": float(doc.amount_after_tax or 0)}


def _can_set_rate() -> bool:
	# the same people who may set room rates (set_room_rate)
	return _is_admin() or "Revenue Manager" in frappe.get_roles()


def _check_night_prices(property: str, room_type: str, check_in_date: str,
                        check_out_date: str, night_prices, *,
                        voucher_code: str | None = None,
                        rate_plan: str | None = None,
                        company: str | None = None, ota_total: float = 0,
                        group_booking: str | None = None) -> dict:
	"""Gate for nights a desk priced by hand ({"YYYY-MM-DD": Decimal}, empty
	when none were typed). Refuses - with the reason, never silently - a payload
	that is malformed, a caller without the right to set rates, or a booking
	whose price something else already decides: a voucher, a rate plan (its
	own or the company's negotiated one), an OTA total or a group block rate."""
	from kamra.pricing import negotiated_rate_plan, normalize_night_prices, refuse_with_night_prices
	typed = normalize_night_prices(night_prices, check_in_date, check_out_date)
	if not typed:
		return {}
	if not _can_set_rate():
		frappe.throw(_("Only a Revenue Manager or Hotel Admin can set nightly prices."),
		             frappe.PermissionError)
	if voucher_code:
		refuse_with_night_prices(_("a voucher"))
	if rate_plan:
		refuse_with_night_prices(_("a rate plan"))
	if negotiated_rate_plan(property, company):
		refuse_with_night_prices(_("the company's negotiated rate plan"))
	if flt(ota_total) > 0:
		refuse_with_night_prices(_("an OTA total, which already sets the price"))
	from kamra.group_blocks import group_rate
	if group_rate(group_booking, room_type) > 0:
		refuse_with_night_prices(_("the group's block rate"))
	return typed


def _record_night_prices(doc, typed: dict, before: dict | None = None) -> None:
	"""Leave the trail for a booking priced night by night: a comment on the
	reservation, the action log, and the rate.overridden webhook (scope night).
	`before` ({date: price it had}) is given when a saved stay is re-priced."""
	from kamra.ledger import calc_digits
	digits = calc_digits(doc.property)
	from kamra.localization import money_text
	from kamra.savings import log_action
	from kamra.webhooks import emit_rate_overridden
	def shown(amount) -> str:  # the property's own currency, as the action log shows it
		return money_text(doc.property, float(amount))
	typed_text = ", ".join(f"{d} {shown(p)}" for d, p in sorted(typed.items()))
	if before:
		changed = ", ".join(f"{d} {shown(before[d])} → {shown(p)}"
		                    for d, p in sorted(typed.items()) if d in before)
		doc.add_comment("Comment", _("Nightly prices changed: {0}. The other nights keep their price.")
		                .format(changed))
	else:
		doc.add_comment("Comment", _("Hand-set nightly prices: {0}. The other nights are at the rate card.")
		                .format(typed_text))
	log_action(
		"set_night_prices", "Reservation", doc.name, doc.property,
		rationale=(f"{'Re-priced nights' if before else 'Hand-set nightly prices'} on {doc.room_type} "
		           f"{doc.check_in_date}→{doc.check_out_date}: "
		           + ", ".join(f"{d} {money_text(doc.property, float(p))}"
		                       for d, p in sorted(typed.items()))
		           + f"; total {money_text(doc.property, doc.amount_after_tax)}"))
	emit_rate_overridden(doc.property, {
		"scope": "night", "reservation": doc.name, "room_type": doc.room_type,
		"room": doc.room, "start_date": str(doc.check_in_date),
		"end_date": str(doc.check_out_date),
		"nights": [{"date": d, "price": float(p)} for d, p in sorted(typed.items())],
		"amount_after_tax": round(float(doc.amount_after_tax or 0), digits),
		"reason": None})


def _require_night_prices_right() -> None:
	"""Typing a night's price is for the people who set room rates."""
	if not _can_set_rate():
		frappe.throw(_("Only a Revenue Manager or Hotel Admin can set nightly prices."),
		             frappe.PermissionError)


def _stay_prices_blocker(res) -> str | None:
	"""Why the nights of a saved booking cannot be priced by hand (None when
	they can): what already refuses typed nights on a new booking, and the
	states a saved booking can be in. A long-stay discount or a holiday
	package is only known once the stay is quoted, so the save refuses those
	with their own reason."""
	from kamra.group_blocks import group_rate
	from kamra.pricing import negotiated_rate_plan
	if res.status not in ("Confirmed", "Checked In"):
		return _("Prices can be changed on a confirmed or in-house booking only.")
	if not res.get("night_rates"):
		return _("This booking has no nightly rates to change.")
	if not cint(res.get("auto_price")) and not any(
			flt(r.get("hand_price")) > 0 for r in res.night_rates):
		return _("This booking is priced as a whole (an OTA total, or an amount typed "
		         "by the desk), not night by night.")
	for found, what in (
		(res.get("voucher"), _("a voucher")),
		(res.get("rate_plan"), _("a rate plan")),
		(negotiated_rate_plan(res.property, res.get("company")),
		 _("the company's negotiated rate plan")),
		(flt(res.get("agreed_rate")) > 0, _("an agreed rate")),
		(group_rate(res.get("group_booking"), res.room_type) > 0, _("the group's block rate")),
	):
		if found:
			return _("This booking has {0}, so its nights cannot be priced one by one.").format(what)
	return None


def _night_price(res, row) -> float:
	"""What the guest pays for a locked night, in the basis the rates screen
	shows (tax and the levy inside when the property's rates include them):
	the figure the desk typed, else the locked rate put back together."""
	from kamra.ledger import calc_digits
	digits = calc_digits(res.property)
	if flt(row.get("hand_price")) > 0:
		return flt(row.hand_price)
	from kamra.pricing import room_displayed_rate
	return round(float(round(room_displayed_rate(res.property, row.rate, row.gst_rate), digits))
	             - _night_extra(res, row), digits)


def _night_extra(res, row) -> float:
	"""The part of a locked night's price that the guests above the room's base
	occupancy pay on top of `_night_price`, in the same basis."""
	if not cint(res.get("extra_guest_on_top")):
		return 0.0  # sold at one price for the whole party
	from kamra.folio import extra_guests_part
	from kamra.ledger import calc_digits
	from kamra.pricing import room_displayed_rate
	return float(round(room_displayed_rate(
		res.property, extra_guests_part(res, str(row.stay_date), flt(row.rate)), row.gst_rate),
		calc_digits(res.property)))


@frappe.whitelist()
@require_perm("Reservation", "view_stays")
def stay_rates(reservation: str) -> dict:
	"""The nights of a booking for the desk's price box on the reservation
	page: what the guest pays for each night now (`price`, tax and the levy
	inside when the property's rates include them), the rate card's price for
	that date today (`rate`), whether the night is already on the bill
	(`posted`: its price is closed) and whether the desk typed it (`hand_set`).
	Guests above the room's base occupancy pay on top of `price` and `rate`:
	`extra` now, `extra_typed` once a price is typed for the night.
	`editable` is false, with `why_not`, when something else sets the
	booking's price; `can_set` says whether the caller may change it (a
	Revenue Manager or Hotel Admin, as on a new booking). Not an agent tool."""
	from kamra.crs import assert_property_access
	from kamra.folio import charged_nights
	from kamra.pricing import rates_include_levy, rates_include_tax, room_rate_digits
	res = frappe.get_doc("Reservation", reservation)
	assert_property_access(res.property)
	if not _can_set_rate():
		# the page shows the box to people who may set prices only: for anyone else
		# skip the rate-card quote below, which would run on every page load
		return {"reservation": res.name, "status": res.status, "can_set": False,
		        "editable": False, "why_not": None,
		        "tax_inclusive": rates_include_tax(res.property),
		        "levy_inclusive": rates_include_levy(res.property), "nights": []}
	charged = charged_nights(res.name, room_rate_digits(res.property))
	res.charge_extra_guests_on_top(convert=True)  # shown, not saved: as a price change would
	card: dict = {}
	try:  # only a hint beside each night: the booking's own prices show without it
		from kamra.rates import rate_options
		opts = rate_options(res.property, res.room_type, str(res.check_in_date),
		                    str(res.check_out_date), adults=res.adults,
		                    children=res.billable_children(), meal_plan=res.get("meal_plan"))
		on_top = cint(res.get("extra_guest_on_top"))
		card = {str(n["date"]): n["room_rate" if on_top else "rate"] for n in opts.get("nights") or []}
	except frappe.ValidationError:
		# rate card is optional chrome next to each night; keep the booking's
		# own prices when the quote refuses (closed dates, stop-sell, …)
		pass
	nights = []
	for r in sorted(res.stay_night_rows(), key=lambda x: str(x.stay_date)):
		d, price = str(r.stay_date), _night_price(res, r)
		nights.append({"date": d, "price": price, "rate": card.get(d, price),
		               "extra": _night_extra(res, r),
		               "extra_typed": res.card_extra(d) if cint(res.get("extra_guest_on_top")) else 0.0,
		               "posted": d in charged, "hand_set": flt(r.get("hand_price")) > 0})
	why = _stay_prices_blocker(res)
	return {"reservation": res.name, "status": res.status,
	        "can_set": _can_set_rate(), "editable": not why, "why_not": why,
	        "tax_inclusive": rates_include_tax(res.property),
	        "levy_inclusive": rates_include_levy(res.property), "nights": nights}


def _price_stay_nights(res, night_prices) -> tuple[dict, dict]:
	"""Put the desk's new nightly prices on a saved booking, in memory: the
	typed nights take the typed price and every other night that is not on the
	bill yet keeps the rate it was booked at (without that the re-quote would
	give it today's rate card). Nights already on the bill are never typed -
	the property's rate-change policy holds them. A night sent at the price it
	already has is not a change and is left out; with no change at all the
	booking is not touched. Returns the changed nights and the price each had
	before."""
	from kamra.ledger import calc_digits, cent_tol
	digits = calc_digits(res.property)
	from kamra.folio import charged_nights
	from kamra.pricing import normalize_night_prices, room_rate_digits
	why = _stay_prices_blocker(res)
	if why:
		frappe.throw(why, title=_("Prices cannot be changed"))
	typed = normalize_night_prices(night_prices, res.check_in_date, res.check_out_date)
	if not typed:
		frappe.throw(_("Send the nights to change as [{date, price}]."))
	charged = charged_nights(res.name, room_rate_digits(res.property))
	res.charge_extra_guests_on_top(convert=True)
	rows = {str(r.stay_date): r for r in res.night_rates}
	for d in sorted(typed):
		if d not in rows:
			frappe.throw(_("{0} is not a night of this booking.").format(d))
	before = {d: _night_price(res, rows[d]) for d in typed}
	typed = {d: p for d, p in typed.items() if abs(float(p) - before[d]) >= cent_tol(0.005, digits)}
	before = {d: before[d] for d in typed}
	for d in sorted(typed):
		if d in charged:
			frappe.throw(_("The night of {0} is already on the bill, so its price cannot be "
			               "changed here.").format(d))
	if not typed:
		return typed, before
	res.flags.hold_nights = {d for d, r in rows.items()
	                         if d not in typed and d not in charged and flt(r.hand_price) <= 0}
	for d, price in typed.items():
		rows[d].hand_price = float(price)
	res.auto_price = 0
	return typed, before


@frappe.whitelist()
@require_perm("Reservation", "plan_stays")
def stay_prices_preview(reservation: str, night_prices=None) -> dict:
	"""What new nightly prices ([{date, price}], the nights to change) would do
	to a booking's bill, before anything changes: the current and new totals
	and the new nightly rates, priced by the same code the save runs, plus
	what the guest has paid so far (`paid`) and what they will still owe after
	the change (`new_balance`, below zero when they are in credit; for an
	in-house guest it is the guest folio's balance at check-out, extras
	included, and null when that cannot be worked out). Nights not listed keep
	their rate. set_stay_prices wants the new total back as expected_total. A
	Revenue Manager or Hotel Admin only. Not an agent tool."""
	from kamra.crs import assert_property_access
	_require_night_prices_right()
	res = frappe.get_doc("Reservation", reservation)
	assert_property_access(res.property)
	typed, _before = _price_stay_nights(res, night_prices)
	out = _reprice_preview(res) if typed else _unchanged_price(res)
	out["paid"], out["new_balance"] = _stay_balance_after(res, out)
	return out


@frappe.whitelist()
@require_perm("Reservation", "plan_stays")
def set_stay_prices(reservation: str, night_prices=None, expected_total=None) -> dict:
	"""Change the price of some nights of a confirmed or in-house booking
	([{date, price}], tax included when the property's rates include tax, as
	in create_booking). The nights listed take the typed price; every other
	night keeps the rate it was booked at. A night already on the bill cannot
	be changed here. The change is logged and commented on the booking. Call
	stay_prices_preview first, show the new total, and pass it as
	expected_total: the save is refused when the new total is not the one that
	was shown (someone else changed the booking in between), and a change in
	the total without it is refused too. A Revenue Manager or Hotel Admin
	only. Not an agent tool."""
	from kamra.crs import assert_property_access
	_require_night_prices_right()
	res = frappe.get_doc("Reservation", reservation)
	assert_property_access(res.property)
	typed, before = _price_stay_nights(res, night_prices)
	old_amount = float(res.amount_after_tax or 0)
	_require_shown_total(res.property, _reprice_preview(res) if typed else _unchanged_price(res),
	                     expected_total)
	if typed:  # nothing to save, comment or log when every night keeps its price
		res.save(ignore_permissions=True)  # the role was checked above; a Revenue Manager has no write
		_record_night_prices(res, typed, before)
	return {"ok": True, "previous_amount": old_amount,
	        "amount_after_tax": float(res.amount_after_tax or 0)}


# what correct_stay_money may set; the rest of a booking's money has its own endpoint
_CORRECTABLE_MONEY = ("amount_before_tax", "tax_amount", "amount_after_tax", "auto_price",
                      "cancellation_fee", "over_capacity_charge")


@frappe.whitelist()
@require_perm("Reservation", "plan_stays")
def correct_stay_money(reservation: str, fields=None, reason: str | None = None) -> dict:
	"""Correct a wrong amount on a booking in any status: fields is
	{fieldname: value} out of amount_before_tax, tax_amount, amount_after_tax,
	auto_price, cancellation_fee and over_capacity_charge. A booking that is
	still priced by the engine (auto_price 1) keeps its locked amounts until
	what is sold changes; send auto_price 0 with the amounts to hold them. The
	reason is required; the old and new values are commented on the booking
	and logged. This replaces editing the record in Desk. A Revenue Manager or
	Hotel Admin only. Not an agent tool."""
	from kamra.localization import money_text
	from kamra.savings import log_action
	if not _can_set_rate():
		frappe.throw(_("Only a Revenue Manager or Hotel Admin can correct a booking's amounts."),
		             frappe.PermissionError)
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Give a reason for the correction."))
	if isinstance(fields, str):
		fields = frappe.parse_json(fields)
	if not isinstance(fields, dict) or not fields:
		frappe.throw(_("Send the amounts to correct."))
	unknown = set(fields) - set(_CORRECTABLE_MONEY)
	if unknown:
		frappe.throw(_("These cannot be corrected here: {0}").format(", ".join(sorted(unknown))))
	res = frappe.get_doc("Reservation", reservation)
	assert_property_access(res.property)
	before = {f: res.get(f) for f in fields}
	for f, v in fields.items():
		if f == "auto_price":
			res.auto_price = 1 if cint(v) else 0
		elif flt(v) < 0:
			frappe.throw(_("{0} cannot be below zero.").format(f))
		else:
			res.set(f, flt(v))
	res.flags.money_correction = True
	res.save(ignore_permissions=True)  # the rate right was checked above
	after = {f: res.get(f) for f in fields}

	def shown(f, v):
		return str(cint(v)) if f == "auto_price" else money_text(res.property, flt(v))
	changes = ", ".join(f"{f} {shown(f, before[f])} → {shown(f, after[f])}" for f in fields)
	res.add_comment("Comment", _("Amounts corrected: {0}. Reason: {1}").format(changes, reason))
	log_action("correct_stay_money", "Reservation", res.name, res.property,
	           rationale=f"{changes} · {reason[:500]}",
	           before_snapshot=before, after_snapshot=after)
	return {"ok": True, "before": before, "after": after}


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def remove_stay_addon(reservation: str, row: str, reason: str | None = None) -> dict:
	"""Take an add-on (an experience chosen at booking) off a booking before it
	reaches the bill. An add-on already posted to the folio stays: correct it
	on the bill. The reason is required; the removal is commented and logged."""
	from kamra.savings import log_action
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Give a reason for removing the add-on."))
	res = frappe.get_doc("Reservation", reservation)
	assert_property_access(res.property)
	addon = next((a for a in res.get("addons") or [] if a.name == row), None)
	if not addon:
		frappe.throw(_("This add-on is not on the booking."))
	if cint(addon.posted):  # folio._post_addons marks a row posted once it is on the bill
		frappe.throw(_("This add-on is already on the bill; correct it there."))
	what = f"{addon.description or addon.experience} x {flt(addon.qty) or 1} ({flt(addon.amount)})"
	res.remove(addon)
	res.save(ignore_permissions=True)  # handle_stays was checked above
	res.add_comment("Comment", _("Add-on removed: {0}. Reason: {1}").format(what, reason))
	log_action("remove_stay_addon", "Reservation", res.name, res.property,
	           rationale=f"{what} · {reason[:500]}")
	return {"ok": True}


def _unchanged_price(res) -> dict:
	"""The preview of a request that changes no night's price."""
	current = float(res.amount_after_tax or 0)
	return {"current_amount": current, "new_amount": current, "difference": 0.0,
	        "auto_price": bool(res.get("auto_price")), "reprices": False,
	        "needs_confirmation": False, "nights": []}


def _require_shown_total(property: str, preview: dict, expected_total) -> None:
	"""A re-priced stay is saved against the total the user was shown: refused
	when the new total is not that figure, or when it changes and no figure was
	sent."""
	from kamra.ledger import calc_digits, cent_tol
	from kamra.localization import money_text
	if expected_total in (None, ""):
		if preview["needs_confirmation"]:
			frappe.throw(
				_("This change re-prices the stay from {0} to {1}. Show the guest the new "
				  "total, then save it with expected_total.").format(
					money_text(property, preview["current_amount"]),
					money_text(property, preview["new_amount"])),
				exc=PriceConfirmationRequired, title=_("Confirm the new price"))
	elif abs(flt(expected_total) - preview["new_amount"]) >= cent_tol(
			0.01, calc_digits(property)):
		frappe.throw(
			_("The new total is {0}, not the {1} you were shown. The booking may have "
			  "changed in the meantime: look at the new price and save again.").format(
				money_text(property, preview["new_amount"]),
				money_text(property, flt(expected_total))),
			exc=PriceConfirmationRequired, title=_("Confirm the new price"))


def _stay_balance_after(res, preview: dict) -> tuple[float, float | None]:
	"""What the guest has paid on a stay, and what they will still owe once its
	new prices are saved (below zero: in credit).

	An in-house stay's bill is its guest folio, so the second figure is that
	folio as it will stand at check-out at the new prices: the extras already on
	it are in, so is any credit the save posts for a billed night, and nights
	billed to a company or group folio are not. The remaining nights are posted
	inside a savepoint that is rolled back (None when that fails). Before arrival the booking total is the bill: the new total less the
	folio's payments, else the advance. `res` carries the new prices and is
	changed in memory only."""
	from kamra.ledger import calc_digits
	digits = calc_digits(res.property)
	folio = _guest_folio_sums([res.name]).get(res.name)
	paid = float(folio.paid) if folio else float(res.get("advance_paid") or 0)
	if not (folio and res.status == "Checked In"):
		return round(paid, digits), round(preview["new_amount"] - paid, digits)
	if preview["reprices"]:  # put the nights the save would lock on the doc
		rows = res.quote_night_rows(res.requote())
		res.flags.rate_change_lines = res.hold_charged_nights(rows)["lines"]
		res.set("night_rates", rows)
	after = _checkout_projection([res.name], docs={res.name: res}).get(res.name)
	return round(paid, digits), round(float(after.due), digits) if after else None


def _move_price(res, new_type: str | None, rate_mode: str,
                agreed_rate: float | None) -> dict:
	"""Price preview for a room move. Leaves res holding the move's price
	inputs (room type, agreed rate) for the save that follows."""
	if rate_mode not in ("destination", "source", "custom"):
		frappe.throw(_("Unknown rate option: {0}").format(rate_mode))
	changes = {} if not new_type or new_type == res.room_type else {"room_type": new_type}
	# a move to another price ends an earlier "Keep current price"
	if rate_mode == "custom" or (changes and rate_mode == "destination"):
		res.price_kept_for = None
	if rate_mode == "source":
		pv = _reprice_preview(res, **changes)
		pv.update(new_amount=pv["current_amount"], difference=0.0,
		          needs_confirmation=False, reprices=False)
		return pv
	if rate_mode == "custom":
		if not _can_set_rate():
			frappe.throw(_("Only a Revenue Manager or Hotel Admin can enter a new rate."),
			             frappe.PermissionError)
		if float(agreed_rate or 0) <= 0:
			frappe.throw(_("Enter the new nightly rate."))
		if not res.get("auto_price"):
			frappe.throw(_("This booking is priced by hand; change its amount instead."))
		changes["agreed_rate"] = float(agreed_rate)
	else:
		changes["agreed_rate"] = 0  # the destination's own rate card
	return _reprice_preview(res, **changes)


class PriceConfirmationRequired(frappe.ValidationError):
	"""An amendment would change what the guest pays; the caller has to see
	the new price (the *_preview endpoint) and pass confirm_price=1."""


class EarlyArrival(frappe.ValidationError):
	"""check_in on a stay booked to arrive after today; the caller passes
	early_arrival=1 to move the arrival to today and bill the extra nights."""


def _reprice_preview(res, **changes) -> dict:
	"""What saving these changes would do to the bill - priced by the same
	code the save runs (Reservation.requote), the booking itself left out of
	the house's occupancy. Nothing is written.

	A booking priced by hand as a whole (auto_price off: an OTA total,
	a typed amount) keeps that price for its nights; new dates add or take off
	the nights that changed (Reservation.whole_price_change). One whose price
	inputs do not change keeps its locked nightly rates."""
	current = float(res.amount_after_tax or 0)
	old_key = res.get("rate_lock_key")
	was_in, was_out = res.check_in_date, res.check_out_date
	res.charge_extra_guests_on_top()  # as the save does, before anything changes
	for k, v in changes.items():
		res.set(k, v)
	out = {"current_amount": current, "new_amount": current,
	       "difference": 0.0, "auto_price": bool(res.get("auto_price")),
	       "reprices": False, "needs_confirmation": False, "nights": []}
	# a stay with hand-set nights is re-priced around them (the save does it
	# in Reservation.keep_hand_set_nights)
	hand = any(flt(r.get("hand_price")) > 0 for r in res.get("night_rates") or [])
	from kamra.ledger import calc_digits, cent_tol
	digits = calc_digits(res.property)
	least = cent_tol(0.01, digits)
	if not res.room_type:
		return out
	if not res.get("auto_price") and not hand:
		change = res.whole_price_change(was_in, was_out)
		if change:
			from kamra.ledger import booked_total
			new = booked_total(res.property,
			                   round(current + change["base"] + change["tax"], 3))
			out.update({
				"new_amount": new, "difference": round(new - current, 3),
				"reprices": True, "needs_confirmation": abs(new - current) >= least,
				"nights": [{"date": str(r.stay_date), "rate": r.rate,
				            "demand_premium_pct": r.demand_premium_pct}
				           for r in change["nights"]],
			})
		return out
	inputs = res.quote_inputs()
	if res.get("night_rates") and old_key == res.rate_lock_key_for(inputs):
		return out  # same stay, same locked rates
	q = res.requote()
	# the same nights the save locks: charged nights held by the policy
	rows = res.quote_night_rows(q)
	hold = res.hold_charged_nights(rows)
	from kamra.ledger import booked_total, rounding_on
	# as the save totals it (apply_quote)
	new = float(q["amount_after_tax"])
	if hold["base"] or hold["tax"] or not rounding_on(res.property):
		new = booked_total(res.property, round(
			new - flt(q.get("rounding_adjustment")) + hold["base"] + hold["tax"], digits))
	out.update({
		"new_amount": new,
		"difference": round(new - current, digits),
		"reprices": True,
		"needs_confirmation": abs(new - current) >= least,
		"nights": [{"date": str(r["stay_date"]), "rate": r["rate"],
		            "demand_premium_pct": r["demand_premium_pct"]}
		           for r in rows],
	})
	if hold["nights"]:
		out["charged_nights"] = _charged_nights_summary(hold, digits)
	return out


def _early_arrival_preview(doc) -> dict:
	"""Move an early arrival to today on the doc and price it: nights it was
	booked for keep their booked rate and the added nights take today's
	quote. A voucher, an Amount or Absolute rate plan, or a holiday package
	is priced on the whole stay, so those stays re-quote every night."""
	from kamra.checkin import early_arrival_to
	target = early_arrival_to(doc)
	if not target:
		frappe.throw(_("This booking is not arriving early."))
	if str(doc.check_out_date) == str(doc.check_in_date):
		frappe.throw(_("A day-use booking can't arrive early; change its date first."))
	from kamra.pricing import active_holiday_package
	plan = doc.rate_plan and frappe.db.get_value("Rate Plan", doc.rate_plan, "modifier_type")
	package = not flt(doc.get("agreed_rate")) and any(
		active_holiday_package(doc.property, ci, doc.check_out_date, doc.room_type)
		for ci in (doc.check_in_date, target))
	if not doc.voucher and plan in (None, "", "Percent") and not package:
		doc.flags.keep_booked_nights = True
	return _reprice_preview(doc, check_in_date=target)


def _charged_nights_summary(hold: dict, digits: int = 2) -> dict:
	"""What a rate change does to the nights already on the folio, for a
	preview: the policy, each night touched, what stays above the new price
	(kept nights - the desk may give it back as an allowance) and the
	credit lines Kamra posts (tax included)."""
	lines = hold["lines"]
	return {
		"policy": hold["policy"],
		"nights": hold["nights"],
		"kept_difference": round(hold["base"] + hold["tax"], digits),
		"credit_total": round(sum(
			l["amount"] * (1 + l["gst_rate"] / 100) for l in lines), digits),
	}


def _require_price_confirmation(preview: dict, confirm_price, property: str | None = None) -> None:
	if preview["needs_confirmation"] and not cint(confirm_price):
		from kamra.localization import amount_text
		frappe.throw(
			_("This change re-prices the stay from {0} to {1}. Show the guest "
			  "the new price, then confirm it (confirm_price=1).").format(
				amount_text(property, preview["current_amount"]),
				amount_text(property, preview["new_amount"])),
			exc=PriceConfirmationRequired, title=_("Confirm the new price"))


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def room_move_preview(reservation: str, new_room: str,
                      rate_mode: str = "destination",
                      agreed_rate: float | None = None):
	"""What a move would do to the bill before the desk confirms it: a
	same-type swap keeps the price (and the locked nightly rates); an
	upgrade / downgrade on an auto-priced booking is re-quoted at the new
	type's rate by the pricing engine, and move_reservation then needs
	confirm_price=1."""
	res = frappe.get_doc("Reservation", reservation)
	from kamra.crs import assert_property_access
	assert_property_access(res.property)
	new_type = frappe.db.get_value("Room", new_room, "room_type")
	same_type = new_type == res.room_type
	pv = _move_price(res, new_type, rate_mode, agreed_rate)
	return {
		"same_type": same_type,
		"new_room_type": new_type,
		"new_room_type_name": frappe.db.get_value(
			"Room Type", new_type, "room_type_name") if new_type else None,
		"current_amount": pv["current_amount"],
		"new_amount": pv["new_amount"],
		"difference": pv["difference"],
		"needs_confirmation": pv["needs_confirmation"],
		"nights": pv["nights"],
		"auto_price": pv["auto_price"],
		"in_house": res.status == "Checked In",
		"can_set_rate": _can_set_rate(),
	}


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def movable_rooms(reservation: str, check_in_date: str | None = None,
                  check_out_date: str | None = None):
	"""Every room the booking could move into - across ALL room types, so the
	front desk can upgrade (Standard -> Suite) as well as swap same-type. Each
	room is flagged free/occupied for the dates and carries its type name; the
	booking's current type is listed first."""
	res = frappe.get_doc("Reservation", reservation)
	ci = check_in_date or res.check_in_date
	co = check_out_date or res.check_out_date
	from kamra.crs import assert_property_access
	assert_property_access(res.property)
	rooms = frappe.get_all(
		"Room", filters={"property": res.property},
		fields=["name", "room_number", "room_type", "floor",
		        "housekeeping_status"], order_by="room_number")
	# availability is computed per type; union the free rooms across every type
	types = {r.room_type for r in rooms}
	free = set()
	for rt in types:
		free |= {r.name for r in _available_rooms_raw(res.property, rt, ci, co)}
	if getdate(ci) <= getdate(nowdate()):
		# a guest still checked in holds the room until they check out,
		# whatever their departure date says (as available_rooms ready_now)
		free -= in_house_rooms(res.property)
	type_name = {
		t: (frappe.db.get_value("Room Type", t, "room_type_name") or t)
		for t in types
	}
	out = [
		{"name": r.name, "room_number": r.room_number,
		 "room_type": r.room_type, "floor": r.floor,
		 "housekeeping_status": r.housekeeping_status,
		 "current": r.name == res.room,
		 "room_type_name": type_name.get(r.room_type, r.room_type),
		 # the guest's own current room counts as available to them
		 "free": r.name in free or r.name == res.room,
		 "same_type": r.room_type == res.room_type}
		for r in rooms
	]
	# current type first, then the rest - so a same-type swap is the default and
	# upgrades/downgrades follow
	out.sort(key=lambda r: (not r["same_type"], r["room_type_name"], r["room_number"]))
	return out


def free_rooms_instead(reservation: str) -> list[dict]:
	"""Rooms free for the stay's dates when the room asked for is taken:
	its own room type first, then the other types (movable_rooms' order).
	move_reservation sends them back as `free_rooms` with its refusal."""
	return [{k: r[k] for k in ("name", "room_number", "room_type",
	                           "room_type_name", "same_type")}
	        for r in movable_rooms(reservation) if r["free"] and not r["current"]]


@frappe.whitelist()
@require_perm("Room", "view_tape")
def tape_chart_waiting(property: str, start_date: str | None = None, days: int = 14):
	"""Stays in the tape chart's dates that still wait for the desk: confirmed
	stays with no room, and enquiry holds (Held) and Pending Payment stays,
	with or without a room. The desk gives one a room with move_reservation."""
	start = getdate(start_date or nowdate())
	end = add_days(start, min(cint(days) or 14, 31))
	rows = frappe.get_all(
		"Reservation",
		filters={"property": property,
		         "status": ("in", ["Confirmed", "Held", "Pending Payment"]),
		         "check_in_date": ("<", end), "check_out_date": (">=", start)},
		or_filters={"room": ("is", "not set"),
		            "status": ("in", ["Held", "Pending Payment"])},
		fields=["name", "guest_name", "status", "room", "room_type",
		        "check_in_date", "check_out_date", "is_day_use", "hold_expires_on"],
		order_by="check_in_date asc, name asc")
	rt = {r.name: r.room_type_name for r in frappe.get_all(
		"Room Type", filters={"property": property}, fields=["name", "room_type_name"])}
	nums = {r.name: r.room_number for r in frappe.get_all(
		"Room", filters={"property": property}, fields=["name", "room_number"])}
	for r in rows:
		r["room_type_name"] = rt.get(r.room_type, r.room_type)
		r["room_number"] = nums.get(r.room) if r.room else None
		r["hold_expires_on"] = str(r.hold_expires_on) if r.hold_expires_on else None
	return rows


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def amend_stay_preview(reservation: str, check_in_date: str, check_out_date: str,
                       early_arrival: int = 0):
	"""What new dates would do to the bill, before anything changes: the
	current and new totals and the new nightly rates, priced by the engine
	from today's rules. amend_stay needs confirm_price=1 when the total
	changes. For a stay in house, `charged_nights` says what the property's
	rate-change policy does to nights already on the folio: kept at their
	charged rate (kept_difference is what the desk may give back as an
	allowance) or credited (credit_total, posted by Kamra).

	early_arrival=1 previews check_in(early_arrival=1) instead: the arrival
	moves to today and the passed dates are not used."""
	doc = frappe.get_doc("Reservation", reservation)
	from kamra.crs import assert_property_access
	assert_property_access(doc.property)
	if cint(early_arrival):
		return _early_arrival_preview(doc)
	return _reprice_preview(doc, check_in_date=check_in_date,
	                        check_out_date=check_out_date)


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def amend_stay(reservation: str, check_in_date: str, check_out_date: str,
               confirm_price: int = 0):
	"""Extend / shorten a stay; the overlap guard validates the new window.

	An auto-priced stay is re-quoted for its new dates and its nightly
	rates re-locked. A stay priced as a whole (an OTA total, a typed amount)
	keeps that price: a night it gains is added at that day's rate and a
	night it gives up comes off. Either way that changes what the guest pays,
	so call amend_stay_preview first, show the new price, and pass
	confirm_price=1; without it a change in the total is refused. Nights
	already charged are never re-priced in place: the property's rate-change
	policy keeps them or credits them (Reservation.hold_charged_nights)."""
	doc = frappe.get_doc("Reservation", reservation)
	from kamra.crs import assert_property_access
	assert_property_access(doc.property)
	return _amend_dates(doc, check_in_date, check_out_date, confirm_price)


def _amend_dates(doc, check_in_date: str, check_out_date: str,
                 confirm_price: int = 0, note: str = "") -> dict:
	"""amend_stay's writer, for callers that already checked access (the
	early check-out shortens a stay through it)."""
	if doc.status not in ("Confirmed", "Checked In"):
		frappe.throw("Only active reservations can be amended.")
	if cint(doc.get("is_day_use")) and doc.status == "Confirmed":
		# a day-use slot moved to today must not land in hours already gone
		_slot_not_past(doc.property, check_in_date, doc.planned_check_in_time,
		               doc.planned_check_out_time)
	old = f"{doc.check_in_date}→{doc.check_out_date}"
	old_amount = float(doc.amount_after_tax or 0)
	_require_price_confirmation(
		_reprice_preview(doc, check_in_date=check_in_date,
		                 check_out_date=check_out_date), confirm_price, doc.property)
	doc.save()
	from kamra.localization import amount_text
	from kamra.savings import log_action
	log_action("amend_stay", "Reservation", doc.name, doc.property,
	           rationale=f"{old} → {check_in_date}→{check_out_date}; "
	                     f"total {amount_text(doc.property, old_amount)} → "
	                     f"{amount_text(doc.property, doc.amount_after_tax)}"
	                     + (" (new price confirmed)" if cint(confirm_price) else "")
	                     + (f"; {note}" if note else ""))
	return {"ok": True, "nights": doc.nights,
	        "previous_amount": old_amount,
	        "amount_after_tax": doc.amount_after_tax}


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def set_levy_exempt(reservation: str, exempt: int, reason: str = "", dry_run: int = 0):
	"""Mark an existing stay exempt from the room levy (city tax), or lift it,
	after booking. The stay is re-quoted without / with the levy, and the levy
	lines already on the bill follow: marking it exempt voids each posted levy
	line (a reversal line with the reason, as any void), lifting it posts the
	levy on the nights billed without it. A reason is required and goes on
	the record. Voiding posted lines needs the right to correct charges, and
	is refused when a line sits on an invoiced folio (post an allowance
	there). dry_run=1 only lists the posted lines."""
	doc = frappe.get_doc("Reservation", reservation)
	from kamra.crs import assert_property_access
	assert_property_access(doc.property)
	if doc.status not in ("Confirmed", "Checked In"):
		frappe.throw(_("Only an active stay can be made exempt or liable."))
	want = 1 if cint(exempt) else 0
	if cint(doc.get("levy_exempt")) == want:
		return {"ok": True, "changed": False}
	from kamra.folio import post_missing_levy, posted_levy_lines, void_charge
	lines = posted_levy_lines(doc.name) if want else []
	if cint(dry_run):
		return {"ok": True, "changed": False, "levy_lines": lines}
	if not (reason or "").strip():
		frappe.throw(_("A change of exemption needs a reason. It goes on the record."))
	if lines:
		if not frappe.has_permission("Folio", "correct_charges"):
			frappe.throw(_("Taking the levy off nights already billed needs the right "
			               "to correct charges."), frappe.PermissionError)
		if any(r.status == "Closed" for r in lines):
			frappe.throw(_("A levy line is on an invoiced folio. Post an allowance "
			               "there, or cancel the invoice first."))
	for r in lines:
		void_charge(r.folio, r.row, f"City tax exemption: {reason.strip()}")
	doc.levy_exempt = want
	posted = 0 if want else post_missing_levy(doc)
	doc.save()
	from kamra.savings import log_action
	log_action("set_levy_exempt", "Reservation", doc.name, doc.property,
	           rationale=f"{'Exempt from' if want else 'Liable for'} the room levy: "
	                     f"{reason.strip()}; {len(lines)} line(s) voided, {posted} posted")
	return {"ok": True, "changed": True, "voided": len(lines), "posted": posted,
	        "amount_after_tax": doc.amount_after_tax}


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "exempt_tax")
def set_tax_exempt(doctype: str, name: str, exempt: int, reason: str = ""):
	"""Mark a guest, a company (Corporate Account) or a stay (Reservation)
	exempt from tax, or lift it: a diplomat, an SEZ unit or a government body,
	an exempt organisation. The reason (or certificate number) is required
	both ways; an exemption's reason prints on the invoice.

	A guest or company's exemption is what their new stays start with; a stay
	already booked is changed on its own. On a stay, every open bill follows
	at once: each line bills 0% (or its rate again) and the Guest ledger takes
	the difference. An invoiced bill keeps its tax: cancel the invoice first.
	Levies stay; only tax goes. Needs Folio: exempt_tax (Hotel Admin and
	Finance by default)."""
	from kamra import tax_exempt
	from kamra.authz import assert_guest_access
	if doctype not in ("Guest", "Corporate Account", "Reservation"):
		frappe.throw(_("Only a guest, a company or a stay can be tax exempt."))
	reason = (reason or "").strip()[:140]
	if not reason:
		frappe.throw(_("A change of tax exemption needs a reason or the certificate "
		               "number. It goes on the record."))
	want = 1 if cint(exempt) else 0
	if not frappe.db.exists(doctype, name):
		frappe.throw(_("{0} {1} not found.").format(_(doctype), name))
	doc = frappe.get_doc(doctype, name)
	prop = doc.get("property")
	if doctype == "Reservation":
		assert_property_access(prop)
	elif doctype == "Guest":
		assert_guest_access(name)
	if cint(doc.get("tax_exempt")) == want and (not want or doc.tax_exempt_reason == reason):
		return {"ok": True, "changed": False}
	lines = 0
	if doctype == "Reservation":
		if doc.status not in ("Confirmed", "Checked In"):
			frappe.throw(_("Only an active stay can be made tax exempt or taxed again."))
		for folio in frappe.get_all("Folio", pluck="name", filters={
				"reservation": doc.name, "status": "Open", "folio_type": ["!=", "Group"]}):
			lines += tax_exempt.set_folio(folio, bool(want), reason)
		doc.tax_exempt, doc.tax_exempt_reason = want, reason if want else None
		doc.flags.tax_exempt_change = True
		doc.save(ignore_permissions=True)
	else:
		frappe.db.set_value(doctype, name, {"tax_exempt": want,
		                                    "tax_exempt_reason": reason if want else None})
	from kamra.savings import log_action
	log_action("set_tax_exempt", doctype, name, prop,
	           rationale=f"{'Tax exempt' if want else 'Taxed again'}: {reason}"
	                     + (f"; {lines} bill line(s) re-rated" if lines else ""))
	return {"ok": True, "changed": True, "lines": lines,
	        "amount_after_tax": doc.get("amount_after_tax")}


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "correct_charges")
def correct_charged_nights(reservation: str, reason: str | None = None,
                           pin: str | None = None,
                           supervisor: str | None = None, dry_run: int = 0):
	"""Correct the rate of nights already charged, for a hotel that fixed a
	wrong tariff: each charged night whose rate differs from today's quote
	is reversed and posted again at that rate (both lines dated the business
	date, the night named in the description, each taxed at its own rate);
	nights still to come take the rate directly. Posted lines are never
	edited. Only when the property's rate-change policy is Correct
	back-dated rates; needs a reason and the PIN of the Finance / Hotel
	Admin user approving it (supervisor, default the caller). dry_run=1
	lists the nights without changing anything. Not an agent tool."""
	doc = frappe.get_doc("Reservation", reservation)
	from kamra.crs import assert_property_access
	assert_property_access(doc.property)
	from kamra.settings import get_setting
	if get_setting(doc.property, "charged_night_rate_change") != "Correct back-dated rates":
		frappe.throw(_("Correcting charged nights is off. Choose Correct back-dated "
		               "rates under Settings, Stay policies, Rate changes in house."))
	if not doc.get("auto_price") or not doc.room_type:
		frappe.throw(_("This stay is priced by hand; its rates are not re-quoted."))
	if doc.status not in ("Checked In", "Checked Out"):
		frappe.throw(_("Only a stay with charged nights can be corrected."))
	hold = doc.hold_charged_nights(doc.quote_night_rows(doc.requote()), correct=True)
	corrected = [n for n in hold["nights"] if n["action"] == "corrected"]
	summary = {"nights": corrected, "lines": len(hold["lines"]),
	           "current_amount": float(doc.amount_after_tax or 0)}
	if cint(dry_run):
		return summary
	if not corrected:
		frappe.throw(_("Every charged night already has the current rate."))
	if not (reason or "").strip():
		frappe.throw(_("A correction needs a reason. It goes on the record."))
	from kamra.authz import verify_supervisor
	approver = verify_supervisor(doc.property, supervisor or frappe.session.user, pin)
	# a folio correction: the approver must also hold Folio "correct_charges"
	# (defaults Finance, Hotel Admin), whatever else a site lets approve
	if not frappe.has_permission("Folio", "correct_charges", user=approver,
	                             ignore_share_permissions=True):
		frappe.throw(_("{0} cannot approve this. A rate correction needs a "
		               "Finance or Hotel Admin user.").format(approver),
		             frappe.PermissionError)
	doc.flags.correct_charged_nights = True
	doc.rate_lock_key = None  # re-quote, so the save runs the correction
	# Finance has no write on Reservation; the gate is this endpoint
	doc.save(ignore_permissions=True)
	from kamra.localization import amount_text
	from kamra.savings import log_action
	log_action("correct_charged_nights", "Reservation", doc.name, doc.property,
	           rationale=f"{reason.strip()}; approved by {approver}; "
	                     + ", ".join(f"{n['date']} {amount_text(doc.property, n['charged'])} to "
	                                 f"{amount_text(doc.property, n['new'])}"
	                                 for n in corrected)
	                     + f"; total {amount_text(doc.property, summary['current_amount'])} to "
	                       f"{amount_text(doc.property, doc.amount_after_tax)}")
	return {**summary, "ok": True, "amount_after_tax": doc.amount_after_tax}


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def set_late_arrival(reservation: str, late_arrival: int = 1,
                     eta: str | None = None):
	"""Flag (or unflag) a confirmed arrival as arriving late, optionally with
	the ETA the guest gave. With the property's late-arrival protection on,
	the night audit holds a flagged arrival as Due In instead of marking it
	a no-show; the next audit decides."""
	doc = frappe.get_doc("Reservation", reservation)
	from kamra.crs import assert_property_access
	assert_property_access(doc.property)
	if doc.status != "Confirmed":
		frappe.throw(_("Only an arrival that has not checked in can be flagged late."))
	values = {"late_arrival": 1 if cint(late_arrival) else 0}
	if eta is not None:
		values["eta"] = (eta or "").strip()[:60] or None
	frappe.db.set_value("Reservation", doc.name, values)
	from kamra.savings import log_action
	log_action("late_arrival", "Reservation", doc.name, doc.property,
	           rationale=(f"{doc.name} flagged late arrival"
	                      if values["late_arrival"] else
	                      f"{doc.name} late-arrival flag cleared")
	                     + (f" · ETA {values['eta']}" if values.get("eta") else ""))
	return {"ok": True, **values}


@frappe.whitelist()
@require_perm("Rate Plan", "quote")
def booking_options(property: str):
	"""Everything the booking form needs to render its dropdowns."""
	from kamra.booking_sources import names as source_names
	from kamra.channel_manager import channel_commission_pcts
	from kamra.pricing import offered_extras
	return {
		"room_types": frappe.get_all(
			"Room Type", filters={"property": property, "disabled": 0},
			fields=["name", "room_type_code", "room_type_name", "base_price",
			        "adults_capacity", "children_capacity", "max_total_occupants",
			        "room_category", "max_extra_beds", "base_occupancy"],
			# cheapest first; name breaks ties so the dialog default is stable (#549)
			order_by="base_price asc, room_type_name asc",
		),
		"meal_plans": frappe.get_all(
			"Meal Plan", filters={"property": property, "disabled": 0},
			fields=["name", "code", "label", "price_per_adult", "is_default"],
			order_by="price_per_adult asc",
		),
		"rate_plans": frappe.get_all(
			"Rate Plan", filters={"property": property, "disabled": 0},
			fields=["name", "rate_plan_name", "code", "is_default"],
		),
		"companies": frappe.get_all(
			"Corporate Account", filters={"disabled": 0},
			fields=["name", "company_name", "negotiated_rate_plan"],
		),
		"travel_agents": frappe.get_all(
			"Travel Agent", filters={"disabled": 0},
			fields=["name", "agent_name", "commission_pct"],
			order_by="agent_name asc",
		),
		# a credit add-on is given on the folio, as an allowance (post_addon)
		"experiences": offered_extras(property, [e for e in frappe.get_all(
			"Experience", filters={"property": property, "disabled": 0},
			fields=["name", "experience_name", "category", "price",
			        "gst_rate", "posts_as"],
			order_by="price asc",
		) if e.pop("posts_as") != "Credit"]),
		"property": _booking_property_policy(property),
		# "Booked via": what Settings > Booking sources shows to staff
		"direct_sources": source_names("Direct"),
		"ota_channels": source_names("OTA"),
		"ota_commission": channel_commission_pcts(),
		# who may type a night's price on the booking screen (night_prices)
		"can_set_rate": _can_set_rate(),
	}


def _refuse_taken_ota_ref(property: str, ota_ref: str | None,
                          group_booking: str | None = None) -> None:
	"""One OTA reference books once. The rooms of one multi-room booking
	share it (same group booking); any other booking with it is refused."""
	if not ota_ref:
		return
	from kamra.kamra.doctype.reservation.reservation import lock_property_for_inventory
	lock_property_for_inventory(property)
	rows = frappe.db.sql(
		"""SELECT name, group_booking FROM `tabReservation`
		   WHERE property = %s AND ota_ref = %s AND status != 'Cancelled'
		   FOR UPDATE""",
		(property, ota_ref), as_dict=True)
	for r in rows:
		if not group_booking or r.group_booking != group_booking:
			frappe.throw(_("OTA booking {0} is already reservation {1}.").format(
				ota_ref, r.name))


def _booking_property_policy(property: str) -> dict:
	"""Property policy fields for the booking dialog — never null strings."""
	prop = frappe.db.get_value(
		"Property", property,
		["sell_message", "free_cancel_days", "cancellation_fee",
		 "no_show_charge", "deposit_pct", "country", "pets_allowed",
		 "pet_charge", "pet_charge_basis", "checkin_time", "checkout_time",
		 "room_levy_basis", "room_levy_percent", "room_levy_amount", "room_levy_label"],
		as_dict=True,
	) or {}
	# the desk can exempt one stay from the levy (city tax) when there is one
	fixed = (prop.pop("room_levy_basis", None) or "Percent of room rate") != "Percent of room rate"
	levy = prop.pop("room_levy_amount", 0) if fixed else prop.get("room_levy_percent")
	prop.pop("room_levy_percent", None)
	prop["has_levy"] = int(float(levy or 0) > 0)
	prop["room_levy_label"] = prop.get("room_levy_label") or "Room levy"
	# the property's standard times: the booking dialog offers them as the
	# arrival and departure time of an overnight stay
	prop["checkin_time"] = str(prop.get("checkin_time") or "14:00")[:5]
	prop["checkout_time"] = str(prop.get("checkout_time") or "11:00")[:5]
	prop["pets_allowed"] = int(prop.get("pets_allowed") or 0)
	prop["pet_charge"] = float(prop.get("pet_charge") or 0)
	prop["pet_charge_basis"] = prop.get("pet_charge_basis") or "Per stay"
	prop["cancellation_fee"] = prop.get("cancellation_fee") or "None"
	prop["no_show_charge"] = prop.get("no_show_charge") or "None"
	prop["free_cancel_days"] = int(prop.get("free_cancel_days") or 0)
	prop["deposit_pct"] = float(prop.get("deposit_pct") or 0)
	prop["sell_message"] = prop.get("sell_message") or ""
	# a hotel that sells no hourly stays hides the Day use choice
	from kamra.settings import get_setting
	prop["offer_day_use"] = 1 if get_setting(property, "offer_day_use") else 0
	prop["desk_hold_hours"] = flt(get_setting(property, "desk_hold_hours"))
	prop["extra_bed_ticked"] = 1 if get_setting(property, "extra_bed_ticked") else 0
	# drives the dial-code prefix on guest phone inputs
	prop["country"] = prop.get("country") or "India"
	return prop


@frappe.whitelist()
@require_perm("Rate Plan", "quote")
def get_quote(property: str, room_type: str, check_in_date: str,
              check_out_date: str, adults: int = 2, children: int = 0,
              meal_plan: str | None = None, rate_plan: str | None = None,
              voucher_code: str | None = None,
              over_capacity_charge: float = 0, pets: int = 0,
              company: str | None = None,
              check_in_time: str | None = None,
              check_out_time: str | None = None,
              night_prices=None, levy_exempt: int = 0,
              agreed_rate: float | None = None,
              override_package: int | bool = 0):
	"""Price a stay. With a company and no rate plan, the company's
	negotiated plan applies - the same plan create_booking stores.
	check_in_time / check_out_time price an hourly or block day-use plan.

	night_prices ([{date, price}], a Revenue Manager / Hotel Admin only)
	prices those nights at the typed figure - tax included when the
	property's rates include tax - and the rest at the rate card. A voucher,
	rate plan, long-stay discount or holiday package with typed nights is
	refused."""
	from kamra.booking_refs import (resolve_meal_plan, resolve_rate_plan,
	                                resolve_room_type)
	from kamra.pricing import quote

	# agents name things the way staff do ("Deluxe", "breakfast"); resolve
	# to IDs at this property or refuse with the valid options
	room_type = resolve_room_type(property, room_type)
	meal_plan = resolve_meal_plan(property, meal_plan)
	rate_plan = resolve_rate_plan(property, rate_plan)
	override_pkg_flag = (
		override_package.strip().lower() in ("1", "true", "yes", "sim", "si")
		if isinstance(override_package, str)
		else bool(override_package)
	)
	agreed_val = None
	if agreed_rate not in (None, ""):
		try:
			agreed_val = float(agreed_rate)
		except (TypeError, ValueError):
			frappe.throw(_("agreed_rate must be a valid positive number."))
		if agreed_val < 0:
			frappe.throw(_("agreed_rate cannot be negative."))
	if (agreed_val is not None and agreed_val > 0) or override_pkg_flag:
		if not _can_set_rate():
			frappe.throw(
				_("Only a Revenue Manager or Hotel Admin can override a closed holiday package or set an agreed nightly rate."),
				frappe.PermissionError,
			)
	typed = _check_night_prices(
		property, room_type, check_in_date, check_out_date, night_prices,
		voucher_code=voucher_code, rate_plan=rate_plan, company=company)
	from kamra.settings import get_setting
	q = quote(property, room_type, check_in_date, check_out_date,
	          int(adults), int(children), meal_plan or None,
	          rate_plan or None, voucher_code or None,
	          over_capacity_charge=float(over_capacity_charge or 0),
	          pets=int(pets or 0), company=company or None,
	          check_in_time=check_in_time or None,
	          check_out_time=check_out_time or None,
	          night_prices=[{"date": d, "price": str(p)} for d, p in typed.items()],
	          levy_exempt=bool(int(levy_exempt or 0)),
	          agreed_rate=agreed_val if (agreed_val and agreed_val > 0) else None,
	          override_package=override_pkg_flag, extra_on_top=bool(get_setting(property, "extra_guests_on_top")))
	if isinstance(q, dict):
		q["cancellation"] = cancellation_outlook(
			property, room_type, check_in_date, check_out_date)
	return q


def _fee_label(basis: str) -> str:
	"""'First Night' -> 'the first night'; '50% of stay' -> '50% of the stay'."""
	if "%" in basis:
		return basis.replace("of stay", "of the stay")
	return f"the {basis.lower()}"


def cancellation_outlook(property: str, room_type: str, check_in_date: str,
                         check_out_date: str) -> dict:
	"""The cancellation terms a quote can promise, decided by the same rules
	cancellation_preview applies when someone actually cancels (season,
	tiers, then the single free window) - evaluated from today, so a window
	that has already closed is never offered as a future date.

	free_now: cancelling today costs nothing. free_until: the last date that
	is still free (None while free_now means free right up to arrival)."""
	from frappe.utils import add_days, date_diff

	from kamra.pricing import stay_season_rules

	days_now = date_diff(check_in_date, nowdate())
	rules = stay_season_rules(property, check_in_date, check_out_date,
	                          room_type)
	if rules["non_refundable"]:
		return {"free_now": False, "free_until": None,
		        "fee_basis": "100% of stay",
		        "fee_label": _fee_label("100% of stay"),
		        "non_refundable_season": rules["season"]
		        or "Non-refundable dates"}

	def charge(d: int) -> tuple[bool, str]:
		"""(charged?, basis) for a cancellation d days before arrival -
		the branch _cancellation_terms takes."""
		tier = cancellation_tier_for(property, d)
		if tier:
			return tier["charge_pct"] > 0, f"{tier['charge_pct']:g}% of stay"
		policy = frappe.db.get_value(
			"Property", property, ["free_cancel_days", "cancellation_fee"],
			as_dict=True)
		basis = policy.cancellation_fee or "None"
		inside = d < int(policy.free_cancel_days or 0)
		return inside and basis != "None", basis

	charged_now, basis_now = charge(days_now)
	if charged_now:
		return {"free_now": False, "free_until": None,
		        "fee_basis": basis_now, "fee_label": _fee_label(basis_now),
		        "non_refundable_season": None}

	# free today: walk towards arrival to the first day that costs. Charges
	# only change where a tier band starts or where the free window ends,
	# so those are the only days worth asking about.
	free_days = int(frappe.db.get_value(
		"Property", property, "free_cancel_days") or 0)
	tiers = frappe.get_all(
		"Cancellation Tier",
		filters={"parenttype": "Property", "parentfield": "cancellation_tiers",
		         "parent": property},
		pluck="days_before")
	edges = {int(t or 0) - 1 for t in tiers} | {free_days - 1, -1}
	for d in sorted((e for e in edges if e < days_now), reverse=True):
		charged, basis = charge(d)
		if charged:
			last_free = add_days(check_in_date, -(d + 1))
			return {"free_now": True, "free_until": str(last_free),
			        "fee_basis": basis, "fee_label": _fee_label(basis),
			        "non_refundable_season": None}
	return {"free_now": True, "free_until": None, "fee_basis": "None",
	        "fee_label": "", "non_refundable_season": None}


def _phone_for(raw: str | None, property: str | None) -> str:
	"""A phone read with the property's country (kamra.phone): E.164, or as
	typed when it can't be read. Blank stays blank."""
	from kamra import phone as phone_mod
	return phone_mod.for_property(raw, property)[0]


def _find_or_create_guest(guest_name: str, phone: str | None,
                          property: str | None = None, where: str = "a booking"):
	# read with the property's country (#468). A local number is stored as
	# E.164; one already written with + is kept as written. A number that
	# can't be read is kept as typed and flagged - never refused.
	from kamra import phone as phone_mod
	typed = (phone or "").strip()
	phone, problem = phone_mod.for_property(typed, property)
	if phone:
		# a profile saved before numbers were normalised, or stored as
		# E.164, still matches a spaced or local writing of the same number
		existing = frappe.db.get_value("Guest", {"phone": phone_mod.matching(typed, property)})
		if existing:
			return existing
	parts = guest_name.strip().split(" ", 1)
	# nationality stays empty until someone types it (#1056)
	guest = frappe.get_doc({
		"doctype": "Guest",
		"first_name": parts[0],
		"last_name": parts[1] if len(parts) > 1 else "",
		"phone": phone or None,
	}).insert(ignore_permissions=True)
	phone_mod.flag(problem, "Guest", guest.name, property, where)
	return guest.name


def _guest_for_row(guest_name: str, phone: str | None, property: str | None = None) -> str:
	"""The guest for one name typed on a rooming list. A shared phone (one
	number for a family or an office) never replaces the typed name: the
	existing guest is used only when the name matches too."""
	from kamra import phone as phone_mod
	typed = (phone or "").strip()
	phone = phone_mod.for_property(typed, property)[0]
	if phone:
		found = phone_mod.matching(typed, property)
		same = frappe.db.get_value(
			"Guest", {"phone": found, "full_name": guest_name.strip()}, "name")
		if same:
			return same
		if frappe.db.exists("Guest", {"phone": found}):
			parts = guest_name.strip().split(" ", 1)
			# nationality stays empty until someone types it (#1056)
			return frappe.get_doc({
				"doctype": "Guest", "first_name": parts[0],
				"last_name": parts[1] if len(parts) > 1 else "",
				"phone": phone,
			}).insert(ignore_permissions=True).name
	return _find_or_create_guest(guest_name, phone, property)


def _blacklisted_by_phone(phone: str | None, property: str | None = None) -> list:
	"""The blacklisted profiles a typed number belongs to, oldest first."""
	if not (phone or "").strip():
		return []
	from kamra import phone as phone_mod
	return frappe.get_all(
		"Guest", filters={"phone": phone_mod.matching(phone, property), "blacklisted": 1},
		fields=["name", "full_name"], order_by="creation asc")


def _retry_series_race(property: str, make):
	"""make(), on a fresh transaction again when a booking at the same moment
	took the next number of a naming series first (MariaDB error 1020, #344,
	#1043). The error has already rolled the whole transaction back, so the
	inventory lock is taken again before the next try."""
	from kamra.kamra.doctype.reservation.reservation import lock_property_for_inventory
	for _try in range(2):
		try:
			return make()
		except frappe.QueryDeadlockError:
			frappe.db.rollback()
			lock_property_for_inventory(property)
	return make()   # the third try: its error goes to the caller


def _guest_for_booking(guest_name: str, phone: str | None, property: str,
                       override_reason: str | None = None) -> str:
	"""The profile a typed name and number book under. A blacklisted number
	still meets its blacklist: without an override the listed profile comes
	back and the caller refuses it. With a Hotel Admin's reason the person is
	booked under the name typed; the listed profile is used only when the name
	is theirs."""
	listed = _blacklisted_by_phone(phone, property)
	if not listed:
		return _guest_for_row(guest_name, phone, property)
	typed = (guest_name or "").strip().casefold()
	theirs = next((g.name for g in listed if (g.full_name or "").strip().casefold() == typed), None)
	if theirs:
		return theirs
	if not (override_reason or "").strip():
		return listed[0].name
	_blacklist_gate(listed[0].name, property, override_reason)  # Hotel Admin only; logged
	return _guest_for_row(guest_name, phone, property)


def _blacklist_gate(guest: str, property: str, override_reason: str | None):
	"""A blacklisted guest is refused unless a Hotel Admin confirms with a
	reason. The override is scoped to this guest for this request only and
	is logged; Reservation.validate_blacklist still refuses everyone else."""
	flagged, reason = frappe.db.get_value(
		"Guest", guest, ["blacklisted", "blacklist_reason"]) or (0, None)
	if not flagged:
		return
	override_reason = (override_reason or "").strip()
	if not override_reason:
		return  # validate_blacklist refuses with the standing reason
	if not _is_admin():
		frappe.throw(_("Only a Hotel Admin can book a blacklisted guest."),
		             frappe.PermissionError)
	frappe.flags.kamra_blacklist_override = guest
	# Front Desk can read this hotel's activity feed. If the listed profile
	# has only stayed elsewhere, keep their standing reason out of the log —
	# same rule as the refusal text when the desk cannot see the guest.
	stays = set(frappe.get_all("Reservation", filters={"guest": guest},
	                           pluck="property", distinct=True))
	standing = reason if (not stays or property in stays) else None
	from kamra.savings import log_action
	log_action(
		action_type="blacklist_override",
		reference_doctype="Guest",
		reference_name=guest,
		property=property,
		rationale=(
			f"Booked despite blacklist ({standing}): {override_reason}"
			if standing else
			f"Booked despite blacklist: {override_reason}"
		),
	)


# How long an identical agent booking counts as a retry of the first one.
from kamra.reservation_state import AGENT_DUPLICATE_WINDOW_MINUTES  # noqa: E402


def agent_channel() -> str | None:
	"""The channel of the agent tool call running now ("MCP" from the MCP
	registry, "Chat" from the in-app copilot), or None for a human caller.

	frappe.flags.kamra_agent_call holds the channel name; a bare True (an
	older caller) still counts as an agent call, logged as "API"."""
	flag = getattr(frappe.flags, "kamra_agent_call", None)
	if not flag:
		return None
	return flag if isinstance(flag, str) else "API"


def _booked_text(doc, guest_name: str | None) -> str:
	"""The activity log's line for a new booking: what was sold, and at what price."""
	from kamra.booking_sources import label as source_label
	from kamra.localization import money_text
	room = frappe.db.get_value("Room", doc.room, "room_number") if doc.room else None
	voucher = frappe.db.get_value("Discount Voucher", doc.voucher, "voucher_code") if doc.voucher else None
	return " · ".join(filter(None, [
		f"Booked {doc.room_type} {doc.check_in_date}→{doc.check_out_date} for {guest_name or doc.guest_name}",
		room and f"room {room}", money_text(doc.property, doc.amount_after_tax),
		doc.source and f"source {source_label(doc)}", voucher and f"voucher {voucher}",
		doc.company and f"company {doc.company}", doc.status != "Confirmed" and doc.status,
		doc.over_capacity_reason and f"over capacity: {doc.over_capacity_reason}"]))


def _booking_result(doc) -> dict:
	"""create_booking's response for a reservation document."""
	return {
		"reservation": doc.name,
		"room": doc.room,
		"guest": doc.guest,
		"amount_after_tax": doc.amount_after_tax,
		"discount": doc.discount_amount,
		"status": doc.status,
	}


def _booking_replay(reservation: str) -> dict:
	"""create_booking's response for a booking that already exists."""
	out = _booking_result(frappe.get_doc("Reservation", reservation))
	out["idempotent_replay"] = 1
	return out


def _collapse(value) -> str:
	"""Trimmed, inner whitespace collapsed - how two spellings of one name
	are compared."""
	return " ".join(str(value or "").split())


def _assert_key_matches(reservation: str, key: str, room_type: str,
                        check_in_date: str, check_out_date: str, *,
                        guest: str | None, guest_name: str | None,
                        phone: str | None) -> None:
	"""An idempotency_key replays only the booking it was first used for.
	The same key on a different stay or guest is a caller bug: refuse it
	rather than hand back someone else's reservation as a success."""
	r = frappe.db.get_value(
		"Reservation", reservation,
		["room_type", "check_in_date", "check_out_date", "guest", "guest_name",
		 "property"],
		as_dict=True)
	same_stay = (r.room_type == room_type
	             and getdate(r.check_in_date) == getdate(check_in_date)
	             and getdate(r.check_out_date) == getdate(check_out_date))
	if guest:
		same_guest = r.guest == guest
	else:
		# the stored name comes from the guest profile; a phone match covers
		# a profile found by phone under a different spelling. Compare the
		# canonical number: storage keeps a leading + as written and stores
		# a local number as E.164.
		from kamra import phone as phone_mod
		stored = frappe.db.get_value("Guest", r.guest, "phone") if r.guest else None
		region = phone_mod.region_for(r.property)
		same_guest = (
			_collapse(r.guest_name).casefold() == _collapse(guest_name).casefold()
			or bool(phone and str(phone).strip() and stored and
			        phone_mod.canonical(stored, region)
			        == phone_mod.canonical(phone, region)))
	if not (same_stay and same_guest):
		frappe.throw(
			_("This idempotency_key ({0}) was already used for a different "
			  "booking ({1}: {2}, {3} to {4}, {5}). Use a new key for a new "
			  "booking.").format(key, reservation, r.room_type,
			                     r.check_in_date, r.check_out_date,
			                     r.guest_name or r.guest),
			title=_("Idempotency key already used"))


def _recent_agent_duplicate(property: str, room_type: str, check_in_date: str,
                            check_out_date: str, *, guest: str | None,
                            guest_name: str | None, phone: str | None,
                            meal_plan: str | None, rate_plan: str | None,
                            adults: int, children: int,
                            waitlist: int = 0) -> str | None:
	"""A reservation identical to this one (same guest, property, room type,
	dates, meal plan, rate plan and party size) created within the duplicate
	window - or None. Only live stays count (a waitlist call matches only
	Waitlist stays): an Inquiry or a cancelled booking is not a retry.

	The guest is matched by profile when given, else by phone, else by the
	name (trimmed, whitespace collapsed; the column collation ignores case):
	without a phone every call creates a new guest profile, so the profile
	alone can't catch a retry."""
	from frappe.utils import add_to_date

	from kamra.reservation_state import LIVE_STATUSES

	since = add_to_date(now_datetime(), minutes=-AGENT_DUPLICATE_WINDOW_MINUTES)
	conds = ["r.property = %(property)s", "r.room_type = %(room_type)s",
	         "r.check_in_date = %(ci)s", "r.check_out_date = %(co)s",
	         "r.creation >= %(since)s",
	         "IFNULL(r.meal_plan, '') = %(meal_plan)s",
	         "IFNULL(r.rate_plan, '') = %(rate_plan)s",
	         "r.adults = %(adults)s", "r.children = %(children)s"]
	values = {"property": property, "room_type": room_type,
	          "ci": getdate(check_in_date), "co": getdate(check_out_date),
	          "since": since, "meal_plan": meal_plan or "",
	          "rate_plan": rate_plan or "", "adults": int(adults or 0),
	          "children": int(children or 0)}
	if waitlist:
		conds.append("r.status = 'Waitlist'")
	else:
		conds.append("r.status IN %(live)s")
		values["live"] = LIVE_STATUSES
	if guest:
		conds.append("r.guest = %(guest)s")
		values["guest"] = guest
	elif phone and str(phone).strip():
		# storage keeps a leading + as written and stores a local number as
		# E.164, so a retry matches every form of that number
		from kamra import phone as phone_mod
		conds.append("g.phone IN %(phones)s")
		values["phones"] = tuple(phone_mod.matching(phone, property)[1])
	elif _collapse(guest_name):
		conds.append(
			"REGEXP_REPLACE(TRIM(r.guest_name), '[[:space:]]+', ' ') = %(gname)s")
		values["gname"] = _collapse(guest_name)
	else:
		return None
	rows = frappe.db.sql(  # nosemgrep: frappe-sql-format-injection -- conds holds only fixed SQL fragments written above; every value is bound through `values`
		f"""SELECT r.name FROM `tabReservation` r
		JOIN `tabGuest` g ON g.name = r.guest
		WHERE {' AND '.join(conds)}
		ORDER BY r.creation DESC LIMIT 1""",
		values,
	)
	return rows[0][0] if rows else None


def _stay_slot(check_in_date, check_out_date, t_in=None, t_out=None):
	"""Normalise a booking's planned times to HH:MM:SS (or None). A day-use
	slot must end after it starts - the room is only the guest's for those
	hours."""
	def norm(v):
		if not v:
			return None
		parts = str(v).strip().split(":")
		try:
			h, m = int(parts[0]), int(parts[1] if len(parts) > 1 else 0)
		except ValueError:
			frappe.throw(_("Times are HH:MM, e.g. 10:00."))
		if not (0 <= h <= 23 and 0 <= m <= 59):
			frappe.throw(_("Times are HH:MM, e.g. 10:00."))
		return f"{h:02d}:{m:02d}:00"
	t_in, t_out = norm(t_in), norm(t_out)
	if str(check_in_date) == str(check_out_date) and t_in and t_out \
			and t_out <= t_in:
		frappe.throw(_("A day-use slot must end after it starts."))
	return t_in, t_out


def _slot_not_past(property: str, check_in_date, t_in=None, t_out=None):
	"""A day-use slot booked for today can't start in a half hour that has
	already gone (a walk-in at 15:10 may still take 15:00), nor end before
	now. Times are the property's own clock. Other dates are left to the
	past-date check."""
	from kamra.no_show import property_now
	now = property_now(property)
	if str(getdate(check_in_date)) != str(now.date()):
		return
	floor = f"{now.hour:02d}:{30 if now.minute >= 30 else 0:02d}"
	start = hhmm(t_in)
	if start and start < floor:
		frappe.throw(_("{0} has already passed today. Pick {1} or later.")
		             .format(start, floor), title=_("Time already passed"))
	end = hhmm(t_out)
	if end and end <= now.strftime("%H:%M"):
		frappe.throw(_("The slot ends at {0}, which has already passed today.")
		             .format(end), title=_("Time already passed"))


def _day_use_slot_open(doc):
	"""Checking in to a day-use slot that ended today is refused: the hours
	are changed first, so the price follows the time the guest really has."""
	from kamra.no_show import property_now
	now = property_now(doc.property)
	end = hhmm(doc.get("planned_check_out_time"))
	if str(getdate(doc.check_in_date)) == str(now.date()) and end \
			and end <= now.strftime("%H:%M"):
		frappe.throw(_("This day-use slot ended at {0}. Change its hours before "
		               "checking the guest in.").format(end),
		             title=_("Time already passed"))


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def create_booking(property: str, room_type: str, check_in_date: str,
                   check_out_date: str, guest_name: str,
                   phone: str | None = None, adults: int = 2,
                   children: int = 0, meal_plan: str | None = None,
                   rate_plan: str | None = None,
                   voucher_code: str | None = None,
                   booking_type: str = "Individual",
                   company: str | None = None,
                   group_booking: str | None = None,
                   source: str = "Manual", assign_room: int = 1,
                   travel_agent: str | None = None,
                   booked_by_name: str | None = None,
                   booked_by_phone: str | None = None,
                   booker_relation: str | None = None,
                   contact_preference: str | None = None,
                   guest: str | None = None,
                   waitlist: int = 0,
                   addons=None,
                   guest_category: str | None = None,
                   stay_details=None,
                   instructions=None,
                   room: str | None = None,
                   status: str | None = None,
                   idempotency_key: str | None = None,
                   hold_expires_on: str | None = None,
                   hold_hours: float | None = None,
                   over_capacity_reason: str | None = None,
                   over_capacity_guests: int = 0,
                   over_capacity_charge: float = 0,
                   check_in_time: str | None = None,
                   check_out_time: str | None = None,
                   blacklist_override_reason: str | None = None,
                   pets: int = 0,
                   levy_exempt: int = 0,
                   credit_override_reason: str | None = None,
                   booked_via: str | None = None,
                   ota_ref: str | None = None,
                   ota_total: float = 0,
                   ota_commission_pct: float | None = None,
                   marketing_consent: int = 0,
                   market_segment: str | None = None,
                   night_prices=None,
                   agreed_rate: float | None = None,
                   override_package: int | bool = 0,
                   package_override_reason: str | None = None):
	"""One-call booking: attach to an existing guest profile when given,
	else reuse a profile whose phone and full name both match (a
	blacklisted phone always resolves to its profile) / create one.
	Optional auto room assignment,
	voucher applied, price computed by the engine.

	waitlist=1 parks the stay with no room and status Waitlist - for dates
	that are sold out or restricted; promote it later when a room frees.

	status / idempotency_key / hold_expires_on support Instant public booking
	(ADR-006 / ADR-007). Desk callers leave them unset → Confirmed.

	status="Held" is a desk enquiry hold: it keeps the room until
	hold_expires_on, then kamra.reservation_state.expire_holds releases it
	like a cancel. hold_hours sets that time (default: the property's
	desk_hold_hours setting). Confirm it with confirm_pending_reservation,
	release it with cancel_reservation (no fee).

	Day use: check_out_date == check_in_date books a same-day stay, priced
	by the quote engine (one billable date). check_in_time / check_out_time
	(HH:MM) are its slot - they place it on the hourly tape and tell
	housekeeping when the room turns; on an overnight stay they are the
	ETA / ETD.

	A stay billed to a company on credit runs the property's credit control
	(kamra.credit) for its amount: a warning comes back as `credit_warning`;
	a block refuses (CREDIT_BLOCKED) unless Finance or a Hotel Admin passes
	`credit_override_reason`, which is logged. Agents can't override.

	night_prices ([{date, price}]) books those nights at the figure the desk
	agreed (tax included when the property's rates include tax) and the rest
	at the rate card; the booking is then priced by hand (auto_price off),
	each typed night is locked in night_rates and logged. Only a Revenue
	Manager or Hotel Admin may; a voucher, rate plan, company plan, OTA
	total or group block rate with typed nights is refused."""
	from kamra.crs import assert_property_access
	from kamra.kamra.doctype.reservation.reservation import lock_property_for_inventory
	from kamra.reservation_state import find_by_idempotency, lock_sius_for_booking
	assert_property_access(property)
	# a direct source (WhatsApp...) is no OTA: no reference, price or commission
	from kamra.booking_sources import native_source, split
	booked_via, direct_source = split(booked_via)
	if direct_source:
		ota_ref, ota_total, ota_commission_pct = None, 0, None
	# Before the free-room read and the stay insert, so a second booking
	# waits and then sees this one.
	lock_property_for_inventory(property)
	check_in_time, check_out_time = _stay_slot(
		check_in_date, check_out_date, check_in_time, check_out_time)
	if str(check_in_date) == str(check_out_date):
		_slot_not_past(property, check_in_date, check_in_time, check_out_time)

	# names ("Deluxe", "Breakfast") or codes resolve to this property's IDs;
	# unknown / ambiguous values are refused with the valid options
	from kamra.booking_refs import (resolve_meal_plan, resolve_rate_plan,
	                                resolve_room_type)
	room_type = resolve_room_type(property, room_type)
	meal_plan = resolve_meal_plan(property, meal_plan)
	rate_plan = resolve_rate_plan(property, rate_plan)
	# refused here, before the guest or any inventory is touched
	typed = _check_night_prices(
		property, room_type, check_in_date, check_out_date, night_prices,
		voucher_code=voucher_code, rate_plan=rate_plan, company=company,
		ota_total=ota_total if booked_via else 0, group_booking=group_booking)

	# "MCP" / "Chat" while an agent tool call runs; its bookings are AI Agent
	# bookings whichever agent surface made them
	channel = agent_channel()
	if channel and source == "Manual":
		source = "AI Agent"
	if direct_source and source == "Manual":
		source = native_source(direct_source)

	# Booked via an OTA and keyed in from its email: tag the site and its
	# reference, and keep the price the OTA charged (as a channel manager
	# booking does). One reference books once. The OTA's commission is its
	# default % (Settings > Booking sources) unless the desk says.
	from kamra.channel_manager import (channel_commission_pcts,
	                                   lock_channel_rates, set_ota_commission)
	via = booked_via
	ota_ref = (ota_ref or "").strip() or None
	if via:
		source = "OTA"
		if ota_commission_pct in (None, ""):
			ota_commission_pct = channel_commission_pcts().get(via)
	_refuse_taken_ota_ref(property, ota_ref, group_booking)

	key = (idempotency_key or "").strip() or None
	if key:
		existing = find_by_idempotency(property, key)
		if existing:
			_assert_key_matches(existing, key, room_type, check_in_date,
			                    check_out_date, guest=guest,
			                    guest_name=guest_name, phone=phone)
			return _booking_replay(existing)

	# An agent that retries a tool call (timeout, lost response, a model
	# that repeats itself) must not book the guest twice. Without a key,
	# an identical agent booking made moments ago is returned instead of a
	# second one. Desk bookings (several identical rooms for one party) are
	# never subject to this guard, nor are group pickups: several identical
	# rooms for one party is what a block is, and the block bounds it.
	if not key and not group_booking and (channel or source == "AI Agent"):
		recent = _recent_agent_duplicate(
			property, room_type, check_in_date, check_out_date,
			guest=guest, guest_name=guest_name, phone=phone,
			meal_plan=meal_plan, rate_plan=rate_plan,
			adults=int(adults or 0), children=int(children or 0),
			waitlist=int(waitlist or 0))
		if recent:
			from kamra.savings import log_action
			log_action(
				"agent_duplicate_booking_blocked", "Reservation", recent,
				property,
				rationale=(f"Identical booking for {guest_name} ({room_type} "
				           f"{check_in_date}→{check_out_date}) was already made "
				           f"in the last {AGENT_DUPLICATE_WINDOW_MINUTES} minutes; "
				           f"returned {recent} instead of booking again"),
				channel=channel or "API")
			out = _booking_replay(recent)
			out["duplicate_of_recent"] = 1
			out["note"] = (
				f"An identical booking ({recent}) was made in the last "
				f"{AGENT_DUPLICATE_WINDOW_MINUTES} minutes, so no new "
				"reservation was created. To book another identical room on "
				"purpose, call again with a new idempotency_key.")
			return out

	if guest:
		if not frappe.db.exists("Guest", guest):
			frappe.throw(f"Guest profile {guest} not found.")
	else:
		# a phone already on another profile never replaces the typed name,
		# but a blacklisted profile's number still meets its blacklist
		guest = _retry_series_race(property, lambda: _guest_for_booking(
			guest_name, phone, property, blacklist_override_reason))
	_blacklist_gate(guest, property, blacklist_override_reason)
	if guest_category:
		frappe.db.set_value("Guest", guest, "guest_category", guest_category)
		if guest_category == "VIP":
			frappe.db.set_value("Guest", guest, "vip", 1)

	voucher = None
	if voucher_code:
		from frappe.utils import date_diff

		from kamra.pricing import validate_voucher
		voucher = validate_voucher(
			property, voucher_code,
			date_diff(check_out_date, check_in_date),
		).name

	# a property can turn room assignment at booking off (Settings > Front Desk);
	# a room the caller named (a walk-in) is still honoured
	from kamra.settings import get_setting
	if not get_setting(property, "assign_room_on_booking"):
		assign_room = 0
	if check_in_date == check_out_date and not get_setting(property, "offer_day_use"):
		frappe.throw(_("This hotel does not sell day-use stays. Book at least one night."))
	if status == "Held" and not hold_expires_on and not int(waitlist or 0):
		hours = flt(hold_hours) if hold_hours not in (None, "") \
			else flt(get_setting(property, "desk_hold_hours"))
		if not 0 < hours <= 720:
			frappe.throw(_("Hold an enquiry for more than 0 and at most 720 hours."))
		from kamra.reservation_state import hold_expiry
		hold_expires_on = hold_expiry(int(hours * 60))

	if not room and int(assign_room) and not int(waitlist or 0):
		# Serialize hybrid / SIU capacity before reading free rooms (ADR-007).
		lock_sius_for_booking(property, room_type)
		# a group pickup books against its own block, not general inventory
		free = available_rooms(property, room_type, check_in_date,
		                       check_out_date, group_booking=group_booking)
		if free and getdate(check_in_date) <= getdate(nowdate()):
			# arriving today: hand out a room nobody is still checked in to
			# before one whose guest departs today but has not left yet
			occupied = in_house_rooms(property)
			free = sorted(free, key=lambda r: r["name"] in occupied)
		# SIU path returns plain dicts; legacy SQL returns frappe._dict.
		room = free[0]["name"] if free else None
	elif not int(waitlist or 0):
		lock_sius_for_booking(property, room_type)

	doc = frappe.get_doc({
		"doctype": "Reservation",
		"property": property,
		"guest": guest,
		"room_type": room_type,
		"room": room,
		"check_in_date": check_in_date,
		"check_out_date": check_out_date,
		"adults": int(adults),
		"children": int(children),
		"pets": max(0, int(pets or 0)),
		"levy_exempt": 1 if int(levy_exempt or 0) else 0,
		"meal_plan": meal_plan or None,
		"rate_plan": rate_plan or None,
		"voucher": voucher,
		"booking_type": booking_type,
		# corporate business defaults to the Corporate segment
		"market_segment": market_segment or ("Corporate" if company else None),
		"company": company or None,
		"group_booking": group_booking or None,
		"source": source,
		"direct_source": direct_source if source != "Walk-in" else None,
		"is_day_use": 1 if check_in_date == check_out_date else 0,
		"planned_check_in_time": check_in_time,
		"planned_check_out_time": check_out_time,
		"travel_agent": travel_agent or None,
		"booked_by_name": booked_by_name or None,
		# read with the property's country, like the guest's (#468); a CRS
		# leg copying an older itinerary's booker phone is read here too
		"booked_by_phone": _phone_for(booked_by_phone, property) or None,
		"booker_relation": booker_relation or None,
		"contact_preference": contact_preference
			or ("Booker" if booked_by_name else "Guest"),
		"auto_price": 1,
		"idempotency_key": key,
		"hold_expires_on": hold_expires_on or None,
	})
	if int(waitlist or 0):
		doc.status = "Waitlist"
	elif status:
		doc.status = status
	if via:
		doc.channel, doc.ota_ref = via, ota_ref
		if float(ota_total or 0) > 0:
			doc.auto_price = 0
			doc.amount_after_tax = float(ota_total)
			lock_channel_rates(doc, float(ota_total))
	elif doc.get("group_booking"):
		# a room picked up from a block bills the group's negotiated rate,
		# priced by the engine like any agreed rate
		from kamra.group_blocks import group_rate
		doc.agreed_rate = group_rate(doc.group_booking, doc.room_type)

	override_pkg_flag = (
		override_package.strip().lower() in ("1", "true", "yes", "sim", "si")
		if isinstance(override_package, str)
		else bool(override_package)
	)
	agreed_val = None
	if agreed_rate not in (None, ""):
		try:
			agreed_val = float(agreed_rate)
		except (TypeError, ValueError):
			frappe.throw(_("agreed_rate must be a valid positive number."))
		if agreed_val < 0:
			frappe.throw(_("agreed_rate cannot be negative."))
	if (agreed_val is not None and agreed_val > 0) or override_pkg_flag:
		if not _can_set_rate():
			frappe.throw(
				_("Only a Revenue Manager or Hotel Admin can override a closed holiday package or set an agreed nightly rate."),
				frappe.PermissionError,
			)
	if agreed_val and not override_pkg_flag:
		# the rate is only taken as part of the logged package override
		frappe.throw(_("agreed_rate is only accepted with override_package."))
	package_override_reason = (package_override_reason or "").strip()
	if override_pkg_flag and not package_override_reason:
		frappe.throw(_("A reason is required to override a closed holiday package."))
	if agreed_val is not None and agreed_val > 0 and not via and not doc.get("group_booking"):
		if typed:
			frappe.throw(_("agreed_rate cannot be combined with night_prices."))
		doc.agreed_rate = agreed_val
	if override_pkg_flag:
		if flt(doc.get("agreed_rate")) <= 0 and not typed:
			frappe.throw(_("Overriding a closed holiday package requires a positive nightly rate (agreed_rate or night_prices)."))
		doc.package_override = 1

	# Booking a party above the room's capacity is a decision someone makes
	# by arrangement; the reason is what records who agreed it, and the
	# reservation refuses without one.
	if (over_capacity_reason or "").strip():
		doc.over_capacity_reason = over_capacity_reason.strip()
	if over_capacity_guests:
		doc.over_capacity_guests = int(over_capacity_guests)
	if over_capacity_charge:
		doc.over_capacity_charge = float(over_capacity_charge)

	# The desk's nightly prices: Reservation.keep_hand_set_nights prices the
	# booking with them in this first save (typed nights at the typed price,
	# the rest at the rate card) and locks the nights.
	if typed:
		doc.auto_price = 0
		doc.set("night_rates", [{"stay_date": d, "hand_price": float(p)}
		                        for d, p in sorted(typed.items())])

	# extras chosen at booking - priced from the Experience, posted to the
	# folio the moment it opens
	if isinstance(addons, str):
		addons = frappe.parse_json(addons)
	from kamra.folio import addon_row
	for a in addons or []:
		row = addon_row(property, a.get("experience"), float(a.get("qty") or 1))
		if row:
			doc.append("addons", row)

	# Arrival, transport, purpose and service flags - the details a real
	# front desk collects. Whitelisted so a caller can't set arbitrary fields.
	_STAY_KEYS = {
		"arrival_mode", "arrival_ref", "arrival_datetime", "pickup_required",
		"pickup_note", "departure_mode", "departure_ref", "departure_datetime",
		"drop_required", "drop_note", "purpose", "extra_beds", "infants",
		"valet_parking", "early_checkin", "late_checkout",
		"needs_accessible", "needs_connecting",
	}
	if isinstance(stay_details, str):
		stay_details = frappe.parse_json(stay_details)
	for k, v in (stay_details or {}).items():
		if k in _STAY_KEYS and v not in (None, ""):
			doc.set(k, v)

	# Special instructions, each routed to the team that acts on it.
	if isinstance(instructions, str):
		instructions = frappe.parse_json(instructions)
	for ins in instructions or []:
		if ins.get("instruction"):
			doc.append("instructions", {
				"department": ins.get("department") or "Front Desk",
				"instruction": ins["instruction"],
			})
	# One-tap service flags become instructions for the right department, so
	# a pickup or a valet request reaches the people who fulfil it.
	for flag, dept, text in (
		("pickup_required", "Transport", "Airport / station pickup"),
		("drop_required", "Transport", "Airport / station drop"),
		("valet_parking", "Concierge", "Valet parking"),
		("early_checkin", "Front Desk", "Early check-in requested"),
		("late_checkout", "Front Desk", "Late check-out requested"),
	):
		if doc.get(flag):
			note = text
			if flag == "pickup_required" and doc.get("arrival_ref"):
				note = f"{text} · {doc.arrival_ref}"
			doc.append("instructions", {
				"department": dept, "instruction": note, "status": "Open",
			})

	# A company on credit: check its credit for this stay. The booking is
	# priced on insert, so it is checked straight after, inside a savepoint
	# that a refusal rolls back (a group loop that catches the error must
	# not keep the room).
	from kamra.credit import credit_applies, credit_policy
	gate_credit = (credit_applies(company) and doc.status != "Waitlist"
	               and credit_policy(property) != "off")
	# Concurrent bookings race on tabSeries (RES-YYYY-#####); retry instead
	# of returning HTTP 500 QueryDeadlockError (#344).
	credit = None
	for attempt in (1, 2, 3):
		try:
			if gate_credit:
				frappe.db.savepoint("kamra_credit_gate")
			doc.insert(ignore_permissions=False)
			if gate_credit:
				from kamra.credit import enforce_company_credit
				try:
					credit = enforce_company_credit(
						company, property, float(doc.amount_after_tax or 0),
						override_reason=credit_override_reason,
						context="booking", reference_doctype="Reservation",
						reference_name=doc.name)
				except Exception:
					frappe.db.rollback(save_point="kamra_credit_gate")
					raise
			break
		except frappe.DuplicateEntryError:
			existing = None
			if getattr(doc, "ota_live_key", None):
				existing = frappe.db.get_value(
					"Reservation", {"ota_live_key": doc.ota_live_key}, "name")
			if existing:
				frappe.throw(_("OTA booking {0} is already reservation {1}.").format(
					ota_ref or doc.ota_ref, existing))
			raise
		except frappe.QueryDeadlockError:
			frappe.db.rollback()
			if attempt == 3:
				raise
			# the rollback let go of the inventory lock
			lock_property_for_inventory(property)
			# Guest may have been created in the rolled-back transaction
			if not frappe.db.exists("Guest", guest):
				guest = _retry_series_race(
					property, lambda: _guest_for_row(guest_name, phone, property))
			payload = doc.as_dict()
			payload.pop("name", None)
			payload["guest"] = guest
			doc = frappe.get_doc(payload)
	if via:
		set_ota_commission(doc, ota_commission_pct)
	if typed:
		_record_night_prices(doc, typed)

	from kamra.savings import log_action
	if override_pkg_flag:
		reason_txt = package_override_reason
		rate_summary = (
			f"agreed nightly rate {float(doc.agreed_rate):,.2f}"
			if flt(doc.get("agreed_rate")) > 0
			else "custom nightly prices"
		)
		audit_note = f"Closed holiday package overridden ({rate_summary}). Reason: {reason_txt}"
		doc.add_comment("Comment", audit_note)
		log_action(
			action_type="package_override",
			reference_doctype="Reservation",
			reference_name=doc.name,
			property=property,
			minutes_saved=0,
			rationale=audit_note,
			channel=channel or ("API" if source == "AI Agent" else "Desk"),
		)
	log_action(
		action_type="create_reservation",
		reference_doctype="Reservation",
		reference_name=doc.name,
		property=property,
		minutes_saved=8 if source == "AI Agent" else 0,
		rationale=_booked_text(doc, guest_name),
		channel=channel or ("API" if source == "AI Agent" else "Desk"),
	)
	if cint(marketing_consent):
		from kamra.privacy import set_marketing_consent
		set_marketing_consent(doc.guest, 1, "Desk", property)
	out = _booking_result(doc)
	# the desk booked inside a cut-off or past the max advance: allowed, said
	# and logged (pricing.desk_caller); anyone else was refused on insert
	from kamra.pricing import lead_time_warning
	lead = None if via else lead_time_warning(
		property, room_type, doc.rate_plan, check_in_date, check_out_date)
	if lead:
		out["restriction_warning"] = lead
		log_action("lead_time_override", "Reservation", doc.name, property,
		           rationale=f"Booked at the desk despite: {lead}", channel="Desk")
	if credit and not credit["ok"]:
		out["credit_warning"] = {
			"company": company, "reasons": credit["reasons"],
			"overridden": bool(credit.get("overridden"))}
	return out


@frappe.whitelist()
@require_perm("Reservation", "plan_stays")
def waitlist(property: str):
	"""All waitlisted stays for the property, by arrival date."""
	return frappe.get_all(
		"Reservation",
		filters={"property": property, "status": "Waitlist"},
		fields=["name", "guest_name", "room_type", "check_in_date",
		        "check_out_date", "nights", "adults", "children",
		        "amount_after_tax"],
		order_by="check_in_date asc")


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def promote_waitlist(reservation: str):
	"""Promote a waitlisted stay to Confirmed when a room is free for its
	dates. Assigns the first free room; the overlap guard validates it."""
	doc = frappe.get_doc("Reservation", reservation)
	if doc.status != "Waitlist":
		frappe.throw("Only waitlisted reservations can be promoted.")
	from kamra.kamra.doctype.reservation.reservation import uses_member_rooms
	# a whole villa with no rooms of its own is confirmed without one: saving
	# runs the same capacity and villa lockout checks as any booking
	if not uses_member_rooms(doc.property, doc.room_type):
		free = available_rooms(doc.property, doc.room_type,
		                       doc.check_in_date, doc.check_out_date)
		if not free:
			frappe.throw("Still no room free for those dates.")
		doc.room = free[0]["name"]
	doc.status = "Confirmed"
	doc.save()
	from kamra.savings import log_action
	log_action("waitlist_promote", "Reservation", doc.name, doc.property,
	           rationale="Promoted from waitlist"
	           + (f" into {doc.room}" if doc.room else ""))
	return {"ok": True, "reservation": doc.name, "room": doc.room}


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def change_waitlist_room_type(reservation: str, room_type: str, keep_rate: int = 1):
	"""Move a waitlisted stay to another room type (an upgrade, or a type that
	has rooms) before it is promoted. keep_rate=1 holds the rates it was
	booked at, such as an OTA's contracted price; keep_rate=0 prices it
	again for the new type. Only a Waitlist stay: a confirmed one moves
	through Move room, which checks the price with the desk first. (#974)"""
	from kamra.authz import assert_property_access
	from kamra.savings import log_action
	doc = frappe.get_doc("Reservation", reservation)
	assert_property_access(doc.property)
	if doc.status != "Waitlist":
		frappe.throw(_("Only a waitlisted reservation can change its room type here."))
	rt = frappe.db.get_value("Room Type", room_type, ["property", "disabled"], as_dict=True)
	if not rt or rt.property != doc.property or cint(rt.disabled):
		frappe.throw(_("Room type {0} is not an active room type of this property.")
		             .format(room_type))
	old = doc.room_type
	if old == room_type:
		return {"ok": True, "reservation": doc.name, "room_type": old}
	doc.room_type = room_type
	doc.room = None  # a room of the old type no longer fits
	if cint(keep_rate) and doc.get("auto_price"):
		# lock the booked rates to the new type, so later saves keep them too
		doc.rate_lock_key = doc.rate_lock_key_for(doc.quote_inputs())
	doc.save()
	log_action("waitlist_room_type", "Reservation", doc.name, doc.property,
	           rationale=f"Room type {old} -> {room_type}, "
	                     + ("rate kept" if cint(keep_rate) else "priced again"))
	return {"ok": True, "reservation": doc.name, "room_type": doc.room_type,
	        "amount_after_tax": doc.amount_after_tax}


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def waitlist_ready(property: str):
	"""Waitlisted stays that CAN now be accommodated - a room is free for
	their dates. This is the signal the voice/WhatsApp agent watches so it
	can proactively reach the guest the moment a room opens."""
	from kamra.siu.availability import free_to_sell

	ready = []
	for r in frappe.get_all(
			"Reservation",
			filters={"property": property, "status": "Waitlist"},
			fields=["name", "guest", "guest_name", "room_type",
			        "check_in_date", "check_out_date", "nights",
			        "adults", "children", "amount_after_tax"]):
		free = free_to_sell(property, r.room_type,
		                    r.check_in_date, r.check_out_date)
		if free:
			r["rooms_free"] = free
			r["phone"] = frappe.db.get_value(
				"Guest", r.guest, "phone") if r.guest else None
			ready.append(r)
	return ready


@frappe.whitelist()
@require_perm("Group Booking", "book_group")
def create_group_booking(property: str, group_name: str, check_in_date: str,
                         check_out_date: str, rooms: str | list,
                         guest_name: str, phone: str | None = None,
                         company: str | None = None,
                         meal_plan: str | None = None,
                         rate_plan: str | None = None,
                         booked_via: str | None = None,
                         ota_ref: str | None = None,
                         ota_total: float = 0,
                         ota_commission_pct: float | None = None,
                         group_type: str | None = None,
                         master_index: int | None = None,
                         master_pays: str | None = None,
                         stay_details=None):
	"""Create a Group Booking plus one reservation per requested room.
	`stay_details` (as in create_booking, e.g. needs_connecting) goes on
	every room.
	`rooms` = [{"room_type": <name>, "count": 2, "room": <optional>,
	"guest_name": <optional>, "night_prices": <optional>, "extra_beds":
	<optional, beds each room needs>}, ...] (JSON string ok). A row's `night_prices` ([{date, price}], as in create_booking) price
	that row's rooms night by night; every row keeps its own.

	`master_index` picks the main room (the index of the room as expanded
	by count, default the first): its guest pays what `master_pays` covers
	(a key of folio.COMPANY_BILLING_DEFAULTS, default "Room only") for every
	room on one group bill. If that room could not be booked, the next one
	made is the main room. Pass neither to keep a plain group.

	Booked via an OTA (see create_booking): every room carries the site and
	the one OTA reference, and the sold total (`ota_total`, tax included) is
	split across the rooms in proportion to their rate-card prices, each
	room locked to its share."""
	if isinstance(rooms, str):
		rooms = json.loads(rooms)
	lines = [spec for spec in rooms for _n in range(int(spec.get("count", 1)))]
	from kamra.folio import COMPANY_BILLING_DEFAULTS
	with_master = master_index is not None or bool(master_pays)
	if master_pays and master_pays not in COMPANY_BILLING_DEFAULTS:
		frappe.throw(_("master_pays must be one of: {0}").format(
			", ".join(COMPANY_BILLING_DEFAULTS)))

	from kamra.booking_sources import split
	if split(booked_via)[1]:  # a direct source has no OTA reference or price
		ota_ref, ota_total = None, 0
	ota_ref = (ota_ref or "").strip() or None
	_refuse_taken_ota_ref(property, ota_ref)  # before the group is made
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	shares = [0.0] * len(lines)
	total = float(ota_total or 0) if booked_via else 0
	if total > 0 and lines:
		weights = [float(get_quote(
			property, spec["room_type"], check_in_date, check_out_date,
			adults=int(spec.get("adults", 2)),
			children=int(spec.get("children", 0)),
			meal_plan=spec.get("meal_plan") or meal_plan, rate_plan=rate_plan,
			company=company).get("amount_after_tax") or 0) for spec in lines]
		if not sum(weights):
			weights = [1.0] * len(lines)
		for i, w in enumerate(weights):
			shares[i] = round(total * w / sum(weights), digits)
		shares[-1] = round(total - sum(shares[:-1]), digits)  # rounding

	# Nights a room was priced by hand are checked for every room before the
	# group is made: a refusal must stop the booking, not show up later as a
	# room skipped from the group.
	for spec in lines:
		if spec.get("night_prices"):
			from kamra.booking_refs import resolve_room_type
			from kamra.pricing import quote as price_quote
			rt = resolve_room_type(property, spec["room_type"])
			typed = _check_night_prices(
				property, rt, check_in_date, check_out_date,
				spec["night_prices"], rate_plan=rate_plan, company=company,
				ota_total=total)
			price_quote(property, rt, check_in_date, check_out_date,
			            int(spec.get("adults", 2)), int(spec.get("children", 0)),
			            company=company or None, night_prices=[
			                {"date": d, "price": str(p)} for d, p in typed.items()])

	group = frappe.get_doc({
		"doctype": "Group Booking",
		"property": property,
		"group_name": group_name,
		"company": company or None,
		"group_type": group_type or None,
		"check_in_date": check_in_date,
		"check_out_date": check_out_date,
		"status": "Confirmed",
	}).insert(ignore_permissions=False)

	details = frappe.parse_json(stay_details) if stay_details else {}
	created, skipped = [], []
	main = None
	for i, (spec, share) in enumerate(zip(lines, shares, strict=True)):
		try:
			res = create_booking(
				property=property,
				room_type=spec["room_type"],
				room=spec.get("room"),
				check_in_date=check_in_date,
				check_out_date=check_out_date,
				guest_name=spec.get("guest_name") or guest_name,
				phone=spec.get("phone") or phone,
				adults=int(spec.get("adults", 2)),
				children=int(spec.get("children", 0)),
				meal_plan=spec.get("meal_plan") or meal_plan,
				rate_plan=rate_plan,
				booking_type="Corporate" if company else "Group",
				company=company,
				group_booking=group.name,
				booked_via=booked_via,
				ota_ref=ota_ref,
				ota_total=share,
				ota_commission_pct=ota_commission_pct,
				night_prices=spec.get("night_prices"),
				stay_details={**details, "extra_beds": cint(spec["extra_beds"])}
				if cint(spec.get("extra_beds")) > 0 else stay_details,
			)
			created.append(res["reservation"])
			if main is None and i >= int(master_index or 0):
				main = res["reservation"]
		except Exception as e:
			skipped.append({"room_type": spec["room_type"], "reason": str(e)})

	if not created:
		# no room could be booked: leave no empty group behind
		frappe.delete_doc("Group Booking", group.name, ignore_permissions=True, force=True)
		frappe.clear_messages()
		frappe.throw(_("No room could be booked, so the group was not created. {0}").format(
			"; ".join(dict.fromkeys(s["reason"] for s in skipped))))
	if with_master and created:
		group.db_set({"master_reservation": main or created[0],
		              "master_pays": master_pays or "Room only"})
	return {"group_booking": group.name, "created": created, "skipped": skipped,
	        "master_reservation": group.get("master_reservation")}


@frappe.whitelist(methods=["GET"])
@require_perm("Group Booking", "rooming_template")
def rooming_list_template(property: str):
	"""An Excel rooming list for the group booking screen to paste or
	upload: Name, Phone, Room type (a dropdown of this property's room
	types) and Other guests, with a sheet explaining how to fill it."""
	from io import BytesIO

	from openpyxl import Workbook
	from openpyxl.styles import Font, PatternFill
	from openpyxl.worksheet.datavalidation import DataValidation

	from kamra.crs import assert_property_access
	assert_property_access(property)
	types = frappe.get_all("Room Type", filters={"property": property},
	                       pluck="room_type_name", order_by="room_type_name asc")
	wb = Workbook()
	ws = wb.active
	ws.title = "Rooming List"
	headers = ["Name", "Phone", "Room type", "Other guests"]
	for c, h in enumerate(headers, 1):
		cell = ws.cell(row=1, column=c, value=h)
		cell.font = Font(name="Arial", bold=True, color="FFFFFF")
		cell.fill = PatternFill("solid", fgColor="0F766E")
	for r in range(2, 202):
		ws.cell(row=r, column=2).number_format = "@"  # keep +91... as typed
	for col, width in zip("ABCD", (30, 18, 18, 40), strict=True):
		ws.column_dimensions[col].width = width
	ws.freeze_panes = "A2"
	if types:
		# a range, not an inline list: no length limit, and commas are safe
		lists = wb.create_sheet("Lists")
		for i, room_type in enumerate(types, 1):
			lists.cell(row=i, column=1, value=room_type)
		lists.sheet_state = "hidden"
		dv = DataValidation(type="list", formula1=f"Lists!$A$1:$A${len(types)}",
		                    allow_blank=True)
		dv.add("C2:C201")
		ws.add_data_validation(dv)
	help_ws = wb.create_sheet("How to use")
	for i, line in enumerate([
		"One guest per row: the guest the room is booked for.",
		"Name is required. Phone, Room type and Other guests are optional.",
		"Room type: pick from the list. Empty = any room of the group.",
		"Other guests: everyone else staying in that room, separated by ; (e.g. Ravi Rao; Meera Rao).",
		"Do not add the main guest - they are already room 1.",
		"In Kamra: copy the rows (with the header) and use Paste from Excel,",
		"or File > Save As > CSV and use Upload CSV.",
	], 1):
		help_ws.cell(row=i, column=1, value=line).font = Font(name="Arial")
	help_ws.column_dimensions["A"].width = 95
	buf = BytesIO()
	wb.save(buf)
	frappe.response["filename"] = "rooming-list-template.xlsx"
	frappe.response["filecontent"] = buf.getvalue()
	frappe.response["type"] = "binary"


@frappe.whitelist(methods=["POST"])
@require_perm("Group Booking", "book_group")
def create_group_with_rooming_list(property: str, group_name: str,
                                   check_in_date: str, check_out_date: str,
                                   blocks, guests=None,
                                   phone: str | None = None,
                                   company: str | None = None,
                                   group_type: str | None = None,
                                   cutoff_date: str | None = None,
                                   master_index: int | None = None,
                                   master_pays: str | None = None,
                                   attrition_pct: float = 0,
                                   deposit_due: float = 0,
                                   quotation_only: int = 0):
	"""The desk's group flow: group -> room blocks -> rooming list ->
	reservations. A Confirmed group holds `blocks` ([{room_type,
	rooms_blocked, block_rate, nightly_counts}]) off sale - nightly_counts
	({"YYYY-MM-DD": rooms}) when the number differs night to night, and
	block_rate the negotiated rate its rooms are billed. Each `guests` row
	({room_type, guest_name, phone, others, check_in_date, check_out_date})
	is booked now against that hold, on the group's dates or its own nights
	inside them. Blocked rooms with no guest stay held until the cutoff.

	`master_index` is the guests row whose room pays `master_pays` for the
	group (omit both, or pass `company`, for a company-paid group).
	`quotation_only` saves an Open group (a proposal): nothing is held or
	booked until the block is confirmed. Everything is checked before the
	group is made, so a refusal leaves nothing behind."""
	import json as _json

	from kamra.booking_refs import resolve_room_type
	from kamra.folio import COMPANY_BILLING_DEFAULTS
	from kamra.group_blocks import group_nights, parse_nightly
	from kamra.siu.availability import free_to_sell

	blocks = frappe.parse_json(blocks) if isinstance(blocks, str) else (blocks or [])
	guests = frappe.parse_json(guests) if isinstance(guests, str) else (guests or [])
	quote_only = bool(cint(quotation_only))
	if quote_only:
		guests = []
	if getdate(check_in_date) < getdate(nowdate()):
		frappe.throw(_("Check-in {0} has already passed. Pick today or a later date.")
		             .format(check_in_date))
	if getdate(check_out_date) <= getdate(check_in_date):
		frappe.throw(_("Departure must be after arrival."))
	if master_pays and master_pays not in COMPANY_BILLING_DEFAULTS:
		frappe.throw(_("master_pays must be one of: {0}").format(
			", ".join(COMPANY_BILLING_DEFAULTS)))
	if not 0 <= flt(attrition_pct) <= 100:
		frappe.throw(_("Allowed shortfall must be between 0 and 100%."))

	nights = group_nights(check_in_date, check_out_date)
	counts: dict[str, dict[str, int]] = {}  # room type -> night -> rooms
	rates: dict[str, float] = {}
	for b in blocks:
		rt = resolve_room_type(property, b.get("room_type"))
		flat = cint(b.get("rooms_blocked"))
		nightly = parse_nightly(b.get("nightly_counts") or b.get("nightly"))
		row = counts.setdefault(rt, {d: 0 for d in nights})
		for d in nights:
			row[d] += nightly.get(d, flat) if nightly else flat
		if flt(b.get("block_rate")) > 0:
			rates[rt] = flt(b.get("block_rate"))
	counts = {rt: c for rt, c in counts.items() if any(c.values())}
	if not counts:
		frappe.throw(_("Block at least one room."))
	if rates and not _can_set_rate():
		frappe.throw(_("Only a Revenue Manager or Hotel Admin can set a group rate."),
		             frappe.PermissionError)

	short = []
	for rt, by_night in (counts.items() if not quote_only else []):
		if len(set(by_night.values())) == 1:
			n = by_night[nights[0]]
			free = free_to_sell(property, rt, check_in_date, check_out_date)
			if free < n:
				short.append(_("{0}: {1} blocked, {2} free").format(rt, n, free))
			continue
		for d, n in by_night.items():
			night_end = str(add_days(d, 1))
			free = free_to_sell(property, rt, d, night_end) if n else 0
			if free < n:
				short.append(_("{0} on {1}: {2} blocked, {3} free").format(rt, d, n, free))
	if short:
		frappe.throw(_("Not enough rooms for these dates. {0}").format("; ".join(short)))

	used: dict[str, dict[str, int]] = {rt: {d: 0 for d in nights} for rt in counts}
	for gst in guests:
		gst["room_type"] = resolve_room_type(property, gst.get("room_type"))
		if not (gst.get("guest_name") or "").strip():
			frappe.throw(_("Every rooming list row needs a guest name."))
		gci = str(getdate(gst.get("check_in_date") or check_in_date))
		gco = str(getdate(gst.get("check_out_date") or check_out_date))
		if not (getdate(check_in_date) <= getdate(gci) < getdate(gco) <= getdate(check_out_date)):
			frappe.throw(_("{0}: the stay must be inside the group's dates.").format(gst["guest_name"]))
		gst["check_in_date"], gst["check_out_date"] = gci, gco
		if gst["room_type"] not in counts:
			frappe.throw(_("No rooms blocked for {0}.").format(gst["room_type"]))
		for d in group_nights(gci, gco):
			used[gst["room_type"]][d] += 1
			if used[gst["room_type"]][d] > counts[gst["room_type"]][d]:
				frappe.throw(_("More guests than blocked rooms for {0} on {1}.")
				             .format(gst["room_type"], d))
	with_master = not company and (master_index is not None or bool(master_pays))
	if with_master and not guests and not quote_only:
		frappe.throw(_("Name the main room's guest in the rooming list."))

	blocked = {rt: max(c.values()) for rt, c in counts.items()}
	group = frappe.get_doc({
		"doctype": "Group Booking",
		"property": property,
		"group_name": group_name,
		"company": company or None,
		"group_type": group_type or None,
		"check_in_date": check_in_date,
		"check_out_date": check_out_date,
		"cutoff_date": cutoff_date or None,
		"attrition_pct": flt(attrition_pct),
		"deposit_due": flt(deposit_due),
		"status": "Open" if quote_only else "Confirmed",
		"blocks": [{
			"room_type": rt, "rooms_blocked": blocked[rt],
			"block_rate": rates.get(rt, 0),
			"nightly_counts": _json.dumps(c) if len(set(c.values())) > 1 else None,
		} for rt, c in counts.items()],
	}).insert(ignore_permissions=False)

	created, skipped, warnings = [], [], []
	main = None
	for i, gst in enumerate(guests):
		others = split_names(gst.get("others"))
		capacity = cint(frappe.get_cached_value("Room Type", gst["room_type"], "adults_capacity")) or 2
		name = gst["guest_name"].strip()
		row_phone = gst.get("phone") or (phone if i == cint(master_index) else None)
		sp = f"kamra_group_guest_{i}"
		frappe.db.savepoint(sp)
		try:
			res = create_booking(
				property=property, room_type=gst["room_type"],
				check_in_date=gst["check_in_date"], check_out_date=gst["check_out_date"],
				guest_name=name, phone=row_phone,
				guest=_guest_for_row(name, row_phone, property),
				# the guest and the others named with them, as far as the room sleeps
				adults=cint(gst.get("adults")) or min(1 + len(others), capacity),
				children=cint(gst.get("children")),
				booking_type="Corporate" if company else "Group",
				company=company, group_booking=group.name, source="Manual")
		except Exception as e:
			frappe.db.rollback(save_point=sp)
			frappe.clear_messages()
			skipped.append({"room_type": gst["room_type"], "guest_name": name, "reason": str(e)})
			continue
		created.append(res["reservation"])
		if main is None and i >= cint(master_index):
			main = res["reservation"]
		if others:
			# the room is booked: a failure here is a note, not a skipped room
			sp_names = f"kamra_group_names_{i}"
			frappe.db.savepoint(sp_names)
			try:
				add_occupant_names(res["reservation"], others)
			except Exception as e:
				frappe.db.rollback(save_point=sp_names)
				frappe.clear_messages()
				warnings.append({"reservation": res["reservation"], "guest_name": name,
				                 "reason": str(e)})

	if with_master and created:
		group.db_set({"master_reservation": main or created[0],
		              "master_pays": master_pays or "Room only"})
	elif with_master and quote_only:
		group.db_set("master_pays", master_pays or "Room only")
	from kamra.savings import log_action
	log_action("group_created", "Group Booking", group.name, property,
	           rationale=(f"{group_name}: quotation for {sum(blocked.values())} rooms"
	                      if quote_only else
	                      f"{group_name}: {sum(blocked.values())} rooms blocked, "
	                      f"{len(created)} named on the rooming list"),
	           channel=agent_channel() or "Desk")
	return {"group_booking": group.name, "status": group.status,
	        "created": created, "skipped": skipped, "warnings": warnings,
	        "blocked": sum(blocked.values()),
	        "held": 0 if quote_only else max(0, sum(blocked.values()) - len(created)),
	        "cutoff_date": str(group.cutoff_date or ""),
	        "master_reservation": group.get("master_reservation")}


def _block_hold(property: str, room_type: str, check_in_date: str,
                check_out_date: str, for_group: str | None = None) -> int:
	"""Rooms held by confirmed group blocks overlapping the window that
	haven't been picked up yet (kamra.group_blocks). A block stops holding
	once its cutoff passes; the scheduler then writes the release record.
	The group's own pickups see their held rooms, not a shortage."""
	from kamra.group_blocks import block_hold
	return block_hold(property, room_type, check_in_date, check_out_date,
	                  for_group=for_group)


@frappe.whitelist()
@require_perm("Room", "view_availability")
def inventory_availability(property: str, check_in_date: str, check_out_date: str,
                           room_type: str | None = None, siu: str | None = None,
                           include_reasons: int = 0):
	"""Sellable Unit availability (ADR-003). Prefer this over ad-hoc room SQL."""
	from kamra.siu.availability import availability as avail
	return avail(
		property,
		siu=siu or None,
		room_type=room_type or None,
		check_in_date=check_in_date,
		check_out_date=check_out_date,
		include_reasons=bool(int(include_reasons or 0)),
	)


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def available_rooms(property: str, room_type: str, check_in_date: str,
                    check_out_date: str, group_booking: str | None = None,
                    ready_now: int = 0, accessible: int = 0):
	"""Rooms of a type with no overlapping live reservation - the same
	logic the double-booking guard enforces, exposed as a query. Confirmed
	group blocks hold their unsold rooms out of general sale; pass the
	group to book against its own block.

	A stay may start on another's departure date, so a room whose guest
	departs today is "free" for a booking. Pass ready_now=1 when the guest
	is being put in the room now (check-in, walk-in, allocation for today):
	a room whose occupant is still Checked In is then left out until they
	check out - the same rule Reservation.validate_room_vacant enforces.

	accessible=1 keeps only rooms marked Accessible (#536)."""
	# Prefer Sellable Unit availability when SIUs exist for this type
	# (ADR-003). Fall back to legacy Room SQL during migration.
	rooms = None
	from kamra.siu.availability import has_active_sius
	if has_active_sius(property, room_type):
		from kamra.siu.availability import available_rooms_via_siu
		rooms = available_rooms_via_siu(
			property, room_type, check_in_date, check_out_date
		)
	if rooms is None:
		rooms = _available_rooms_raw(property, room_type, check_in_date,
		                             check_out_date)
	if int(ready_now or 0) and getdate(check_in_date) <= getdate(nowdate()):
		occupied = in_house_rooms(property)
		rooms = [r for r in (rooms or []) if r["name"] not in occupied]
	hold = _block_hold(property, room_type, check_in_date, check_out_date,
	                   for_group=group_booking)
	if hold:
		rooms = rooms[:max(0, len(rooms) - hold)]
	if int(accessible or 0):
		ok = set(frappe.get_all("Room", pluck="name",
		                        filters={"property": property, "accessible": 1}))
		rooms = [r for r in rooms or [] if r["name"] in ok]
	# Always frappe._dict so callers can use row["name"] or row.name.
	return [frappe._dict(r) for r in (rooms or [])]


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def rooms_to_sell(property: str, check_in_date: str, check_out_date: str,
                  ready_now: int = 0):
	"""For each room type on sale, how many stays can still be sold for these
	dates by the rules saving a booking applies. Stays with no room number
	count, so a figure can be lower than the rooms available_rooms lists.
	`without_room` is true when no room can be given for the whole stay but a
	booking without a room number would still be accepted. Pass ready_now=1
	for a guest taking the room now."""
	from kamra.kamra.doctype.reservation.reservation import uses_member_rooms
	from kamra.siu.availability import can_save_without_room, free_to_sell

	if getdate(check_out_date) < getdate(check_in_date):
		frappe.throw(_("Check-out cannot be before check-in."))
	out = {}
	for room_type in frappe.get_all(
			"Room Type", filters={"property": property, "disabled": 0},
			pluck="name"):
		free = free_to_sell(property, room_type, check_in_date, check_out_date,
		                    ready_now=cint(ready_now))
		# a guest taking a room now needs one: a whole villa with no rooms of
		# its own can be booked, but has none to hand over
		if cint(ready_now) and uses_member_rooms(property, room_type):
			free = 0
		out[room_type] = {
			"free": free,
			"without_room": not free and can_save_without_room(
				property, room_type, check_in_date, check_out_date),
		}
	return out


def in_house_rooms(property: str) -> set[str]:
	"""Rooms a guest is checked in to right now, whatever their departure
	date says - they stay occupied until the guest checks out."""
	return set(frappe.get_all(
		"Reservation",
		filters={"property": property, "status": "Checked In",
		         "room": ("is", "set"),
		         "check_in_date": ("<=", nowdate())},
		pluck="room"))


def _available_rooms_raw(property: str, room_type: str, check_in_date: str,
                         check_out_date: str):
	# villa <-> room lockout: a booked whole villa takes its member rooms off
	# sale and any booked member room takes the villa off sale - the same
	# query validate_villa_lockout refuses a booking on
	from kamra.kamra.doctype.reservation.reservation import villa_lockout_conflict
	if villa_lockout_conflict(property, room_type, check_in_date, check_out_date):
		return []
	return frappe.db.sql(
		"""
		SELECT r.name, r.room_number, r.housekeeping_status
		FROM `tabRoom` r
		WHERE r.property = %(property)s
		  AND r.room_type = %(room_type)s
		  AND r.housekeeping_status != 'Out of Order'
		  AND NOT EXISTS (
			SELECT 1 FROM `tabReservation` b
			WHERE b.room = r.name
			  AND b.status IN ('Confirmed', 'Checked In', 'Held', 'Pending Payment')
			  AND b.check_in_date < GREATEST(%(check_out)s,
			                                 DATE_ADD(%(check_in)s, INTERVAL 1 DAY))
			  AND GREATEST(b.check_out_date,
			               DATE_ADD(b.check_in_date, INTERVAL 1 DAY)) > %(check_in)s
		  )
		  AND NOT EXISTS (
			SELECT 1 FROM `tabRoom Block` k
			WHERE k.room = r.name
			  AND k.block_status = 'Active'
			  AND k.from_date < %(check_out)s
			  AND k.to_date > %(check_in)s
		  )
		ORDER BY r.room_number
		""",
		{
			"property": property,
			"room_type": room_type,
			"check_in": check_in_date,
			"check_out": check_out_date,
		},
		as_dict=True,
	)


@frappe.whitelist()
@require_perm("Room Block", "manage_blocks")
def room_blocks(property: str, active_only: int = 1):
	"""Rooms held out of sale (house use, VIP, maintenance)."""
	filters = {"property": property}
	if int(active_only or 0):
		filters["block_status"] = "Active"
	rows = frappe.get_all(
		"Room Block", filters=filters,
		fields=["name", "room", "reason", "from_date", "to_date",
		        "block_status", "note", "released_by", "released_on"],
		order_by="from_date asc",
	)
	nums = {r.name: r.room_number for r in frappe.get_all(
		"Room", filters={"property": property},
		fields=["name", "room_number"])}
	for r in rows:
		r["room_number"] = nums.get(r.room, r.room)
	return rows


@frappe.whitelist(methods=["POST"])
@require_perm("Room Block", "manage_blocks")
def create_room_block(property: str, room: str, from_date: str,
                      to_date: str, reason: str = "House Use",
                      note: str | None = None):
	"""Hold a room out of sale for a date range. Refused if the room is
	already booked in that window (move the guest first)."""
	doc = frappe.get_doc({
		"doctype": "Room Block",
		"property": property,
		"room": room,
		"from_date": from_date,
		"to_date": to_date,
		"reason": reason,
		"note": note or None,
		"block_status": "Active",
	})
	doc.insert(ignore_permissions=True)
	from kamra.savings import log_action
	log_action("room_block", "Room Block", doc.name, property,
	           rationale=f"{reason}: {room} {from_date}→{to_date}"
	                     + (f" · {note.strip()}" if (note or "").strip() else ""))
	return {"name": doc.name}


@frappe.whitelist(methods=["POST"])
@require_perm("Room Block", "manage_blocks", scope={"name": "Room Block"})
def release_room_block(name: str):
	"""Free a held room before its end date (the room returns to sale)."""
	doc = frappe.get_doc("Room Block", name)
	doc.block_status = "Released"
	doc.released_by = frappe.session.user
	doc.released_on = frappe.utils.now_datetime()
	doc.save(ignore_permissions=True)
	from kamra.savings import log_action
	log_action("room_unblock", "Room Block", doc.name, doc.property,
	           rationale=f"released {doc.room}")
	return {"name": doc.name, "block_status": "Released"}


@frappe.whitelist()
@require_perm("Cashier Session", "use_pin")
def cashier_pin_status(property: str):
	"""Does this property demand a PIN on money actions, and does the
	signed-in user have one set yet? Includes unlock / lockout state."""
	from kamra.authz import cashier_unlock_status
	return cashier_unlock_status(property)


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "use_pin")
def set_cashier_pin(pin: str, current_pin: str | None = None):
	"""Set or change your own cashier PIN (4-8 digits). Changing an existing
	PIN needs the current one — unless must_reset was set by an admin."""
	pin = str(pin or "").strip()
	if not pin.isdigit() or not (4 <= len(pin) <= 8):
		frappe.throw("The PIN must be 4 to 8 digits.")
	user = frappe.session.user
	if frappe.db.exists("Cashier PIN", user):
		doc = frappe.get_doc("Cashier PIN", user)
		if not doc.get("must_reset"):
			if not current_pin:
				frappe.throw("Your current PIN is needed to change it.")
			# counted like any PIN check, so this is no way round the lockout
			from kamra.authz import _check_user_pin
			_check_user_pin(user, current_pin, None)
			doc = frappe.get_doc("Cashier PIN", user)  # the check may have saved it
		doc.pin = pin
		doc.must_reset = 0
		doc.pin_attempts = 0
		doc.locked_until = None
		doc.save(ignore_permissions=True)
	else:
		frappe.get_doc({"doctype": "Cashier PIN", "user": user,
		                "pin": pin, "must_reset": 0}).insert(
			ignore_permissions=True)
	frappe.cache.delete_value(f"kamra_cashier_unlock:{user}")
	frappe.cache.delete_value(f"kamra_supervisor_pin_fails:{user}")
	log_row("cashier_pin_set", "User", user, None, "Set a new cashier PIN of their own")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "configure")
def reset_cashier_pin(user: str):
	"""Admin reset: wipe the user's PIN and force re-enrollment."""
	if not user:
		frappe.throw("user is required.")
	if frappe.db.exists("Cashier PIN", user):
		frappe.delete_doc("Cashier PIN", user, ignore_permissions=True,
		                  force=True)
	# Leave a must_reset stub so status can surface the flag, OR just
	# rely on PIN_NOT_SET. Create a stub with must_reset for clarity.
	frappe.get_doc({
		"doctype": "Cashier PIN",
		"user": user,
		"pin": "0000",  # replaced on enroll; blocked by must_reset
		"must_reset": 1,
		"pin_attempts": 0,
	}).insert(ignore_permissions=True)
	frappe.cache.delete_value(f"kamra_cashier_unlock:{user}")
	frappe.cache.delete_value(f"kamra_supervisor_pin_fails:{user}")
	try:
		from kamra.savings import log_action
		log_action("reset_cashier_pin", "Cashier PIN", user, None,
		           rationale=f"PIN reset for {user} by {frappe.session.user}")
	except Exception:
		# the reset itself succeeded; losing its audit line must be visible
		frappe.log_error(title="Cashier PIN reset: action log write failed")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return {"ok": True, "user": user, "must_reset": True}


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "use_pin")
def verify_cashier_pin(property: str, pin: str, always: int = 0):
	"""PinPad unlock: validate PIN and open a 15-minute sliding window.
	always=1 checks it even where the property doesn't require the PIN."""
	from kamra.authz import unlock_cashier_session
	return unlock_cashier_session(property, pin, always=bool(cint(always)))


# ---------------------------------------------------------------------------
# MICE: group room blocks + pickup (Group Rooms Control)
# ---------------------------------------------------------------------------

def _block_prices(property: str, check_in_date: str, check_out_date: str,
                  blocks) -> dict:
	"""What a room block costs: per room type, its rooms per night × the
	night's rate (the group rate when set, else the rate-card price for 2
	adults, room only) plus room tax. The same numbers drive the booking
	screen, the group's totals and the quotation."""
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	from decimal import Decimal

	from kamra.booking_refs import resolve_room_type
	from kamra.group_blocks import group_nights, parse_nightly
	from kamra.pricing import quote, room_gst_rate
	from kamra.settings import get_setting
	on_top = bool(get_setting(property, "extra_guests_on_top"))
	nights = group_nights(check_in_date, check_out_date)
	rows, before, tax, levy = [], 0.0, 0.0, 0.0
	for b in blocks or []:
		rt = resolve_room_type(property, b.get("room_type"))
		nightly = parse_nightly(b.get("nightly_counts") or b.get("nightly"))
		flat = cint(b.get("rooms_blocked"))
		counts = {d: nightly.get(d, flat) if nightly else flat for d in nights}
		if not any(counts.values()):
			continue
		rate = flt(b.get("block_rate"))
		rt_doc = frappe.get_cached_doc("Room Type", rt)
		try:
			q = quote(property, rt, check_in_date, check_out_date,
			          min(2, cint(rt_doc.adults_capacity) or 2), 0, agreed_rate=rate,
			          extra_on_top=on_top)
			per = {str(getdate(n["date"])): float(n["rate"]) for n in q["nightly"]}
			room_total = sum(per.values())
			# levy and tax per unit of room rate, as the engine worked them out
			levied = flt(q.get("room_levy")) + flt(q.get("extras_levy"))
			levy_share = levied / room_total if room_total else 0
			tax_share = (flt(q["amount_after_tax"]) - flt(q.get("rounding_adjustment"))
			             - room_total - levied) \
				/ room_total if room_total else 0
		except frappe.ValidationError:
			# a closed or restricted date: show the card price, tax at its slab
			base = rate or flt(rt_doc.base_price)
			per = {d: base for d in nights}
			levy_share = 0
			tax_share = float(room_gst_rate(property, rt_doc, Decimal(str(base)))) / 100
		row_before = sum(n * per.get(d, 0) for d, n in counts.items())
		row_tax = row_before * tax_share
		row_levy = row_before * levy_share
		room_nights = sum(counts.values())
		rows.append({
			"room_type": rt, "room_type_name": rt_doc.room_type_name,
			"rooms": max(counts.values()), "nightly": counts if nightly else {},
			"room_nights": room_nights, "group_rate": rate > 0,
			"rate": round(row_before / room_nights, digits) if room_nights else 0,
			"before_tax": round(row_before, digits), "tax": round(row_tax, digits),
			"levy": round(row_levy, digits),
			"total": round(row_before + row_tax + row_levy, digits),
		})
		before += row_before
		tax += row_tax
		levy += row_levy
	return {"rows": rows, "nights": len(nights), "before_tax": round(before, digits),
	        "tax": round(tax, digits), "levy": round(levy, digits),
	        "total": round(before + tax + levy, digits)}


@frappe.whitelist()
@require_perm("Group Booking", "manage_group")
def group_price_preview(property: str, check_in_date: str, check_out_date: str,
                        blocks):
	"""The price of a block before it is booked (New group booking)."""
	from kamra.crs import assert_property_access
	assert_property_access(property)
	blocks = frappe.parse_json(blocks) if isinstance(blocks, str) else blocks
	return {**_block_prices(property, check_in_date, check_out_date, blocks),
	        "can_set_rate": _can_set_rate()}


@frappe.whitelist()
@require_perm("Group Booking", "manage_group")
def group_quotation(group_booking: str):
	"""The group's quotation / proforma: the hotel, the group, its rooms per
	type and night with the rate and tax, the total, the deposit asked and
	the terms (cutoff, allowed shortfall, who pays). Nothing is posted."""
	from kamra.crs import assert_property_access
	from kamra.group_blocks import effective_cutoff
	gb = frappe.get_doc("Group Booking", group_booking)
	assert_property_access(gb.property)
	prop = frappe.get_doc("Property", gb.property)
	from kamra.localization import pack_for
	ctx = pack_for(gb.property).invoice_context(prop) or {}
	prices = _block_prices(gb.property, str(gb.check_in_date), str(gb.check_out_date), [
		{"room_type": b.room_type, "rooms_blocked": b.rooms_blocked,
		 "block_rate": b.block_rate, "nightly_counts": b.get("nightly_counts")}
		for b in gb.blocks])
	contact = None
	if gb.get("master_reservation"):
		contact = frappe.db.get_value("Reservation", gb.master_reservation, "guest_name")
	return {
		"property": {
			"property_name": prop.property_name, "logo_url": prop.get("logo_url"),
			"address": ", ".join(x for x in (prop.get("address_line"), prop.get("city"),
			                                 prop.get("state"), prop.get("pincode")) if x),
			"phone": prop.get("phone"), "email": prop.get("email"),
			"website": prop.get("website"), "tax_id": prop.get("gstin"),
			"tax_id_label": ctx.get("tax_id_label") or "Tax ID",
			"tax_label": ctx.get("tax_label") or "Tax",
			"currency": prop.get("currency"),
		},
		"group": {
			"name": gb.name, "group_name": gb.group_name, "group_type": gb.get("group_type"),
			"status": gb.status, "company": gb.company and frappe.db.get_value(
				"Corporate Account", gb.company, "company_name") or gb.company,
			"contact": contact, "master_pays": gb.get("master_pays"),
			"check_in_date": str(gb.check_in_date), "check_out_date": str(gb.check_out_date),
			"cutoff_date": str(effective_cutoff(gb.cutoff_date, gb.check_in_date)),
			"attrition_pct": flt(gb.get("attrition_pct")),
			"deposit_due": flt(gb.get("deposit_due")),
		},
		"prices": prices,
		"issued_on": nowdate(),
	}


def _group_money(gb, prices: dict, rooming: list) -> dict:
	"""The group's room money: what the block is worth, what the named
	rooms are booked at, the advance on the group bill, everything paid so
	far on the group's bills, and what is still to pay - the open balances
	on those bills, plus the booked room nights not charged yet."""
	live = [r for r in rooming if r.status in ("Confirmed", "Checked In", "Checked Out")]
	booked = sum(flt(r.amount_after_tax) for r in live)
	group_folios = frappe.get_all(
		"Folio", filters={"group_booking": gb.name, "folio_type": "Group"},
		fields=["name", "payments_total", "balance"])
	member_folios = frappe.get_all(
		"Folio", filters={"reservation": ("in", [r.name for r in live] or [""]),
		                  "folio_type": ("!=", "Group")},
		fields=["name", "payments_total", "balance"])
	folios = [f.name for f in group_folios + member_folios]
	posted = flt(frappe.db.sql(
		"""SELECT COALESCE(SUM(fc.total), 0) FROM `tabFolio Charge` fc
		   WHERE fc.parent IN %(f)s
		     AND (fc.charge_type IN ('Room', 'Meal Plan', 'Extra Guests')
		          OR (fc.charge_type = 'Room Levy' AND (IFNULL(fc.levy_link, '') = ''
		              OR EXISTS (SELECT 1 FROM `tabFolio Charge` c
		                         WHERE c.levy_link = fc.levy_link
		                           AND c.charge_type IN ('Room', 'Meal Plan', 'Extra Guests')))))""",
		{"f": folios or [""]})[0][0])
	open_balances = sum(flt(f.balance) for f in group_folios + member_folios)
	# the advance alone: a settlement on the same bill is not a deposit
	deposits = flt(frappe.db.sql(
		"""SELECT COALESCE(SUM(amount), 0) FROM `tabFolio Payment`
		   WHERE parent IN %(f)s AND payment_kind = 'Advance'""",
		{"f": [f.name for f in group_folios] or [""]})[0][0])
	paid = sum(flt(f.payments_total) for f in group_folios + member_folios)
	from kamra.ledger import calc_digits
	digits = calc_digits(gb.property)
	return {"block_value": prices["total"], "booked": round(booked, digits),
	        "deposits": round(deposits, digits), "paid": round(paid, digits),
	        "deposit_due": flt(gb.get("deposit_due")),
	        "due": round(max(0.0, open_balances + max(0.0, booked - posted)), digits)}


def _group_attrition(gb, prices: dict) -> dict:
	"""How much of the block the group has picked up, in room-nights, and
	the fee its allowed shortfall (attrition %) permits for the rest."""
	from kamra.ledger import calc_digits
	digits = calc_digits(gb.property)
	from kamra.group_blocks import effective_cutoff, unpicked_by_night
	blocked = sum(r["room_nights"] for r in prices["rows"])
	held = sum(sum(unpicked_by_night(gb.name, r["room_type"]).values())
	           for r in prices["rows"])
	picked = max(0, blocked - held)
	allowed = flt(gb.get("attrition_pct"))
	short = max(0.0, blocked * (1 - allowed / 100) - picked)
	per_rn = prices["total"] / blocked if blocked else 0
	days = (effective_cutoff(gb.cutoff_date, gb.check_in_date) - getdate(nowdate())).days
	pct = round(picked / blocked * 100, 1) if blocked else 100.0
	return {"blocked_room_nights": blocked, "picked_room_nights": picked,
	        "pickup_pct": pct, "allowed_pct": allowed,
	        "shortfall_room_nights": round(short, 1),
	        "fee_estimate": round(short * per_rn, digits),
	        "days_to_cutoff": days,
	        # a warning matters until the group arrives, not after it has stayed
	        "warn": bool(blocked) and gb.status == "Confirmed"
	        and getdate(nowdate()) <= getdate(gb.check_in_date)
	        and pct < 100 - allowed and days <= 7}


@frappe.whitelist()
@require_perm("Group Booking", "manage_group")
def group_detail(group_booking: str):
	"""Everything Group Rooms Control needs: the block, per-type pickup,
	the rooming list, the tied event and the master folio."""
	from kamra.group_blocks import _unpicked, effective_cutoff, parse_nightly
	gb = frappe.get_doc("Group Booking", group_booking)
	released_on = frappe.db.get_value("Group Booking", gb.name, "released_on") \
		if frappe.db.has_column("Group Booking", "released_on") else None
	pickup = []
	for b in gb.blocks:
		picked = frappe.db.count("Reservation", {
			"group_booking": gb.name, "room_type": b.room_type,
			"status": ("in", ["Confirmed", "Checked In", "Checked Out"])})
		pickup.append({
			"room_type": b.room_type,
			"rooms_blocked": b.rooms_blocked,
			"block_rate": b.block_rate,
			"nightly_counts": parse_nightly(b.get("nightly_counts")),
			"picked_up": picked,
			"remaining": _unpicked(gb.name, b.room_type),
			"rooms_released": int(b.get("rooms_released") or 0) if released_on else 0,
		})
	prices = _block_prices(gb.property, str(gb.check_in_date), str(gb.check_out_date), [
		{"room_type": b.room_type, "rooms_blocked": b.rooms_blocked,
		 "block_rate": b.block_rate, "nightly_counts": b.get("nightly_counts")}
		for b in gb.blocks])
	rooming = frappe.get_all(
		"Reservation",
		filters={"group_booking": gb.name},
		fields=["name", "guest", "guest_name", "room_type", "room", "status",
		        "check_in_date", "check_out_date", "pays_own_charges", "amount_after_tax"],
		order_by="creation asc")
	numbers = dict(frappe.get_all(
		"Room", filters={"name": ("in", [r.room for r in rooming if r.room])},
		fields=["name", "room_number"], as_list=True)) if rooming else {}
	phones = dict(frappe.get_all(
		"Guest", filters={"name": ("in", [r.guest for r in rooming] or [""])},
		fields=["name", "phone"], as_list=True))
	# each room's own bill (extras, and the room when it pays its own):
	# what that guest still owes at check-out
	own = {}
	for f in frappe.get_all("Folio", filters={
			"reservation": ("in", [r.name for r in rooming] or [""]),
			"folio_type": ("!=", "Group")}, fields=["reservation", "balance"]):
		own[f.reservation] = own.get(f.reservation, 0) + flt(f.balance)
	type_names = dict(frappe.get_all(
		"Room Type", filters={"property": gb.property},
		fields=["name", "room_type_name"], as_list=True))
	for p in pickup:
		p["room_type_name"] = type_names.get(p["room_type"], p["room_type"])
	from kamra.ledger import calc_digits
	digits = calc_digits(gb.property)
	for r in rooming:
		r["room_number"] = numbers.get(r.room)
		r["is_master"] = r.name == gb.get("master_reservation")
		r["phone"] = phones.get(r.guest)
		r["room_type_name"] = type_names.get(r.room_type, r.room_type)
		r["own_balance"] = round(own.get(r.name, 0), digits)
		r["amount"] = flt(r.amount_after_tax)
	event = None
	if gb.get("event"):
		event = frappe.db.get_value(
			"Venue Booking", gb.event,
			["name", "venue", "event_type", "event_date", "status",
			 "attendees", "quoted_amount"], as_dict=True)
	bill = frappe.get_all(
		"Folio", filters={"group_booking": gb.name, "folio_type": "Group"},
		fields=["name", "status", "balance"], order_by="creation desc", limit=1)
	bill = bill[0] if bill else None
	master = bill.name if bill else None
	# the rooms the group has: per type, the block or the live bookings,
	# whichever is more (a group booked straight off create_group_booking
	# has no block at all, only its reservations)
	per_type = {b.room_type: int(b.rooms_blocked or 0) for b in gb.blocks}
	live = {}
	for r in rooming:
		if r.status in ("Confirmed", "Checked In", "Checked Out"):
			live[r.room_type] = live.get(r.room_type, 0) + 1
	rooms_total = sum(max(per_type.get(t, 0), live.get(t, 0))
	                  for t in set(per_type) | set(live))
	from kamra.business_date import get_business_date
	from kamra.settings import get_setting
	return {
		"business_date": get_business_date(gb.property),
		"room_check_before_checkout": cint(get_setting(gb.property, "hk_room_check_before_checkout", 0)),
		"group": {
			"rooms_total": rooms_total,
			"name": gb.name, "group_name": gb.group_name,
			"company": gb.company, "status": gb.status,
			"group_type": gb.get("group_type"),
			"master_reservation": gb.get("master_reservation"),
			"master_pays": gb.get("master_pays"),
			"in_house": sum(1 for r in rooming if r.status == "Checked In"),
			"check_in_date": str(gb.check_in_date),
			"check_out_date": str(gb.check_out_date),
			"cutoff_date": str(gb.cutoff_date) if gb.cutoff_date else None,
			"released_on": str(released_on) if released_on else None,
			"holds_inventory": gb.status == "Confirmed" and not released_on
			and effective_cutoff(gb.cutoff_date, gb.check_in_date)
			>= getdate(nowdate()),
			"notes": gb.notes,
			"attrition_pct": flt(gb.get("attrition_pct")),
			"deposit_due": flt(gb.get("deposit_due")),
		},
		"pickup": pickup,
		"money": _group_money(gb, prices, rooming),
		"attrition": _group_attrition(gb, prices),
		"room_types": [{"name": k, "room_type_name": v} for k, v in type_names.items()],
		"can_set_rate": _can_set_rate(),
		"rooming_list": rooming,
		"event": event,
		"master_folio": master,
		"master_folio_status": bill.status if bill else None,
		"master_folio_balance": round(flt(bill.balance), digits) if bill else 0,
	}


def _group_rooms(group_booking: str, reservations, statuses: tuple) -> list:
	"""The group's reservations in `statuses`: the ones picked on the
	rooming list, or every room when nothing is picked."""
	from kamra.crs import assert_property_access
	assert_property_access(
		frappe.db.get_value("Group Booking", group_booking, "property"))
	if isinstance(reservations, str):
		reservations = json.loads(reservations) if reservations.strip() else []
	filters = {"group_booking": group_booking, "status": ("in", statuses)}
	if reservations:
		filters["name"] = ("in", list(reservations))
	return frappe.get_all(
		"Reservation", filters=filters,
		fields=["name", "room", "status", "check_in_date", "check_out_date"],
		order_by="creation asc")


def _each_room(rows: list, fn) -> dict:
	"""Run `fn` on every room in its own savepoint, so one bad room is
	rolled back and reported without stopping the rest."""
	results = []
	for i, r in enumerate(rows):
		sp = f"kamra_group_room_{i}"
		frappe.db.savepoint(sp)
		try:
			results.append({"reservation": r.name, **(fn(r) or {})})
		except Exception as e:
			frappe.db.rollback(save_point=sp)
			frappe.clear_messages()
			results.append({"reservation": r.name, "error": str(e)})
	return {"results": results}


BULK_MAX = 100


@frappe.whitelist(methods=["POST"])
@require_roles("Front Desk", "Night Auditor", "Kamra Agent")
def bulk_stays(action: str, reservations, reason: str = "Guest request"):
	"""Check in, check out or cancel several stays at once (a group, a busy
	morning). Each stay goes through the same call as one at a time -
	check_in, check_out, cancel_reservation - with its own roles, property
	scope and checks, in its own savepoint: one that fails is rolled back
	and reported with why, and the rest go on. Returns
	{"results": [{"reservation", "done": 1, ...} | {"reservation", "error"}]}."""
	fns = {
		"check_in": lambda r: check_in(reservation=r.name),
		"check_out": lambda r: check_out(reservation=r.name),
		"cancel": lambda r: cancel_reservation(reservation=r.name, reason=reason),
	}
	if action not in fns:
		frappe.throw(_("Pick check in, check out or cancel."))
	if isinstance(reservations, str):
		reservations = frappe.parse_json(reservations)
	names = list(dict.fromkeys(n for n in (reservations or []) if n))
	if not names:
		frappe.throw(_("Pick at least one stay."))
	if len(names) > BULK_MAX:
		frappe.throw(_("Pick at most {0} stays at a time.").format(BULK_MAX))
	return _each_room([frappe._dict(name=n) for n in names],
	                  lambda r: {"done": 1, **(fns[action](r) or {})})


@frappe.whitelist(methods=["POST"])
@require_perm("Group Booking", "book_group")
def set_rooming_names(group_booking: str, names):
	"""Name the rooms of a group from the rooming list.
	`names` = [{"reservation": ..., "guest_name": ..., "phone": ...}, ...].
	Each named room gets its own guest profile (an existing one when the
	phone matches) and its open guest folio follows. Rows left blank or
	unchanged are skipped."""
	if isinstance(names, str):
		names = json.loads(names)
	wanted = {n.get("reservation"): n for n in names if n.get("reservation")}
	rows = _group_rooms(group_booking, list(wanted) or ["-"],
	                    ("Confirmed", "Checked In"))

	def rename(r):
		row = wanted[r.name]
		guest_name = (row.get("guest_name") or "").strip()
		phone = (row.get("phone") or "").strip() or None
		res = frappe.get_doc("Reservation", r.name)
		current_phone = frappe.db.get_value("Guest", res.guest, "phone")
		if not guest_name or (guest_name == res.guest_name
		                      and (not phone or phone == current_phone)):
			return {"unchanged": 1}
		guest = _guest_for_row(guest_name, phone, res.property)
		res.guest = guest
		res.guest_name = frappe.db.get_value("Guest", guest, "full_name")
		res.save()
		for folio in frappe.get_all(
				"Folio", filters={"reservation": res.name, "folio_type": "Guest",
				                  "status": "Open"}, pluck="name"):
			frappe.db.set_value("Folio", folio,
			                    {"guest": guest, "guest_name": res.guest_name})
		return {"guest": guest, "guest_name": res.guest_name}

	return _each_room(rows, rename)


def _assign_free_room(reservation: str) -> str | None:
	"""Put a confirmed stay with no room number into a free room of its
	type (the group's own held rooms count as free for it). An arrival due
	today only gets a room nobody is still checked in to."""
	res = frappe.get_doc("Reservation", reservation)
	if res.room:
		return res.room
	free = available_rooms(
		res.property, res.room_type, str(res.check_in_date),
		str(res.check_out_date), group_booking=res.get("group_booking"),
		ready_now=1)
	if not free:
		return None
	res.room = free[0]["name"]
	res.save()
	log_row("assign_room", "Reservation", res.name, res.property,
	        f"{res.guest_name}: room {room_number(res.room)}")
	return res.room


@frappe.whitelist(methods=["POST"])
@require_perm("Group Booking", "book_group")
def group_assign_rooms(group_booking: str, reservations=None):
	"""Give every confirmed room of the group that has no room number a
	free room of its type (the picked ones, or all)."""
	def one(r):
		if r.room:
			return {"unchanged": 1}
		room = _assign_free_room(r.name)
		if not room:
			return {"skipped": "No free room of this type"}
		return {"assigned": 1,
		        "room_number": frappe.db.get_value("Room", room, "room_number")}

	return _each_room(
		_group_rooms(group_booking, reservations, ("Confirmed",)), one)


@frappe.whitelist(methods=["POST"])
@require_perm("Group Booking", "book_group")
def group_cancel(group_booking: str, reservations=None,
                 reason: str = "Guest request", waive_fee: int = 0):
	"""Cancel the group's confirmed rooms (the picked ones, or all), each
	under the cancellation policy. When no active room is left the group
	itself is marked Cancelled - unless nothing was cancelled here, or a
	room has already stayed."""
	out = _each_room(
		_group_rooms(group_booking, reservations, ("Confirmed",)),
		lambda r: {"cancelled": 1, **(cancel_reservation(
			r.name, reason=reason, waive_fee=cint(waive_fee)) or {})})
	if any(x.get("cancelled") for x in out["results"]) and not frappe.db.exists(
			"Reservation", {"group_booking": group_booking,
			                "status": ("in", ["Confirmed", "Checked In", "Checked Out"])}):
		frappe.db.set_value("Group Booking", group_booking, "status", "Cancelled")
	return out


@frappe.whitelist(methods=["POST"])
@require_perm("Group Booking", "book_group")
def group_amend_dates(group_booking: str, check_in_date: str,
                      check_out_date: str, reservations=None,
                      confirm_price: int = 0):
	"""Move the group's rooms (the picked ones, or all) to new dates. Each
	stay is re-quoted as amend_stay does, so pass confirm_price=1 once the
	desk has accepted that prices may change. A guest on their own nights
	keeps them relative to the group's arrival, inside the new dates.

	When every room moved, the group moves too: its rooms per night shift
	with it, and the rooms it still holds must be free on the new dates, or
	the whole change is refused."""
	import json as _json

	from kamra.group_blocks import _unpicked, effective_cutoff, group_nights, parse_nightly
	from kamra.siu.availability import free_to_sell
	gb = frappe.get_doc("Group Booking", group_booking)
	old_ci, old_co = getdate(gb.check_in_date), getdate(gb.check_out_date)
	new_ci, new_co = getdate(check_in_date), getdate(check_out_date)
	if new_co <= new_ci:
		frappe.throw(_("Departure must be after arrival."))
	shift = (new_ci - old_ci).days
	statuses = ("Confirmed", "Checked In")

	def one(r):
		ci, co = getdate(r.check_in_date), getdate(r.check_out_date)
		if (ci, co) == (old_ci, old_co):
			ci, co = new_ci, new_co
		else:
			ci = max(getdate(add_days(ci, shift)), new_ci)
			co = min(getdate(add_days(co, shift)), new_co)
			if ci >= co:
				frappe.throw(_("This guest's own nights fall outside the new dates."))
		return {"amended": 1, **(amend_stay(
			r.name, str(ci), str(co), confirm_price=cint(confirm_price)) or {})}

	sp = "kamra_group_amend"
	frappe.db.savepoint(sp)
	every_room = {r.name for r in _group_rooms(group_booking, None, statuses)}
	out = _each_room(_group_rooms(group_booking, reservations, statuses), one)
	if not every_room <= {x["reservation"] for x in out["results"] if x.get("amended")}:
		return out

	old_nights = group_nights(old_ci, old_co)
	new_nights = group_nights(new_ci, new_co)
	for b in gb.blocks:
		nightly = parse_nightly(b.get("nightly_counts"))
		if nightly:
			by_position = [nightly.get(d, b.rooms_blocked) for d in old_nights]
			moved = {d: by_position[i] if i < len(by_position) else b.rooms_blocked
			         for i, d in enumerate(new_nights)}
			b.nightly_counts = _json.dumps(moved)
			b.rooms_blocked = max(moved.values())
	gb.check_in_date, gb.check_out_date = str(new_ci), str(new_co)
	gb.save()
	if gb.status == "Confirmed" and not gb.get("released_on") \
			and effective_cutoff(gb.cutoff_date, new_ci) >= getdate(nowdate()):
		short = []
		for b in gb.blocks:
			held = _unpicked(gb.name, b.room_type)
			free = free_to_sell(gb.property, b.room_type, str(new_ci), str(new_co),
			                    for_group=gb.name) if held else 0
			if held > free:
				short.append(_("{0}: {1} kept, {2} free").format(b.room_type, held, free))
		if short:
			frappe.db.rollback(save_point=sp)
			frappe.clear_messages()
			frappe.throw(_("The rooms kept for this group are not free on those dates. {0}")
			             .format("; ".join(short)))
	return out


@frappe.whitelist(methods=["POST"])
@require_perm("Group Booking", "book_group")
def group_check_in(group_booking: str, reservations=None):
	"""Check in a group's arrivals in one go. Rooms still unassigned get
	the same suggestion the tape chart makes; then each stay goes through
	check_in, the same call as a single check-in. One stay that cannot go
	in (no free room) does not stop the rest. IDs, deposits and the
	registration card stay open per room to finish later, as with any
	check-in. `reservations` limits it to some of the group."""
	from kamra.allocation import apply_allocation, suggest_allocation
	from kamra.business_date import get_business_date

	gb = frappe.get_doc("Group Booking", group_booking)
	today = get_business_date(gb.property)
	filters = {"group_booking": gb.name, "status": "Confirmed",
	           "check_in_date": ("<=", today)}
	if reservations:
		if isinstance(reservations, str):
			reservations = frappe.parse_json(reservations)
		filters["name"] = ("in", list(reservations))
	arrivals = frappe.get_all("Reservation", filters=filters,
	                          fields=["name", "guest_name", "room", "check_in_date"],
	                          order_by="creation asc")
	mine = {a.name: str(a.check_in_date) for a in arrivals if not a.room}
	# suggestions are per arrival date: a late arrival from yesterday too
	for day in sorted(set(mine.values())):
		plan = suggest_allocation(gb.property, day)
		pairs = [{"reservation": p["reservation"], "room": p["suggested_room"]}
		         for p in plan["proposals"] if p["reservation"] in mine]
		if pairs:
			apply_allocation(gb.property, pairs)
	checked_in, skipped, to_finish = [], [], 0
	for a in arrivals:
		sp = f"gci_{len(checked_in) + len(skipped)}"
		frappe.db.savepoint(sp)
		try:
			out = check_in(a.name)
		except Exception as e:
			frappe.db.rollback(save_point=sp)
			frappe.clear_messages()
			skipped.append({"reservation": a.name, "guest_name": a.guest_name,
			                "reason": str(e) or "Could not check in"})
			continue
		pending = out.get("pending_backfill") or []
		to_finish += 1 if pending else 0
		checked_in.append({"reservation": a.name, "guest_name": a.guest_name,
		                   "room": out.get("room"), "keys": out.get("keys"),
		                   "pending": [p["title"] for p in pending]})
	# the same rows in the per-room shape the other group actions return
	results = [{"reservation": x["reservation"], "checked_in": 1} for x in checked_in] \
		+ [{"reservation": x["reservation"], "skipped": x["reason"]} for x in skipped]
	return {"checked_in": checked_in, "skipped": skipped, "to_finish": to_finish,
	        "business_date": today, "results": results}


@frappe.whitelist(methods=["POST"])
@require_perm("Group Booking", "manage_group")
def save_group_blocks(group_booking: str, blocks, cutoff_date: str | None = None,
                      status: str | None = None, attrition_pct: float | None = None,
                      deposit_due: float | None = None):
	"""Set the room block (list of {room_type, rooms_blocked, block_rate,
	nightly_counts}) and optionally the cutoff/status, allowed shortfall %
	and deposit due. Confirmed blocks hold inventory. A row sent without
	nightly_counts keeps its rooms per night while its Rooms Blocked is
	unchanged; a new Rooms Blocked makes every night that number."""
	import json as _json

	from kamra.group_blocks import parse_nightly
	if isinstance(blocks, str):
		blocks = frappe.parse_json(blocks)
	gb = frappe.get_doc("Group Booking", group_booking)
	before = {b.room_type: b for b in gb.blocks}
	gb.blocks = []
	for b in blocks or []:
		if not b.get("room_type") or not int(b.get("rooms_blocked") or 0):
			continue
		was = before.get(b["room_type"])
		if flt(b.get("block_rate")) != flt(was.block_rate if was else 0) and not _can_set_rate():
			# the block rate is billed, so changing it is a rate decision
			frappe.throw(_("Only a Revenue Manager or Hotel Admin can change a group rate."),
			             frappe.PermissionError)
		nightly = parse_nightly(b.get("nightly_counts"))
		old = before.get(b["room_type"])
		if not nightly and old and old.get("nightly_counts") \
				and int(old.rooms_blocked) == int(b["rooms_blocked"]):
			nightly = parse_nightly(old.nightly_counts)
		gb.append("blocks", {
			"room_type": b["room_type"],
			"rooms_blocked": max(nightly.values()) if nightly else int(b["rooms_blocked"]),
			"block_rate": float(b.get("block_rate") or 0),
			"nightly_counts": _json.dumps(nightly) if nightly else None,
		})
	if attrition_pct is not None:
		gb.attrition_pct = flt(attrition_pct)
	if deposit_due is not None:
		gb.deposit_due = flt(deposit_due)
	if cutoff_date is not None:
		gb.cutoff_date = cutoff_date or None
		# a cutoff pushed back into the future re-opens a released block:
		# its unpicked rooms are held again until the new date
		from kamra.group_blocks import effective_cutoff
		if gb.get("released_on") and effective_cutoff(
				gb.cutoff_date, gb.check_in_date) >= getdate(nowdate()):
			gb.released_on = None
			frappe.db.set_value("Group Booking", gb.name, "released_on", None,
			                    update_modified=False)
	if status:
		gb.status = status
	gb.save(ignore_permissions=True)
	record_change(gb)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return {"ok": True, "blocks": len(gb.blocks)}


@frappe.whitelist(methods=["POST"])
@require_perm("Group Booking", "book_group")
def pickup_group_room(group_booking: str, room_type: str, guest_name: str,
                      phone: str | None = None, adults: int = 2,
                      children: int = 0, idempotency_key: str | None = None):
	"""Name a guest into the block: creates a reservation on the group's
	dates against its held inventory. Every call books a room (a block is
	several identical rooms for one party); pass idempotency_key to make a
	retry safe."""
	gb = frappe.get_doc("Group Booking", group_booking)
	out = create_booking(
		property=gb.property, room_type=room_type,
		check_in_date=str(gb.check_in_date),
		check_out_date=str(gb.check_out_date),
		guest_name=guest_name, phone=phone,
		adults=int(adults), children=int(children),
		booking_type="Group", company=gb.company,
		group_booking=gb.name, source="Manual",
		idempotency_key=idempotency_key)
	if not out.get("idempotent_replay"):
		from kamra.savings import log_action
		log_action("group_pickup", "Group Booking", gb.name, gb.property,
		           rationale=f"{guest_name} picked up a {room_type.split('-')[-1]}"
		                     f" from block {gb.group_name}",
		           channel=agent_channel() or "Desk")
	return out


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def create_group_block(property: str, group_name: str, check_in_date: str,
                       check_out_date: str, blocks,
                       company: str | None = None,
                       cutoff_date: str | None = None,
                       venue: str | None = None,
                       event_type: str | None = None,
                       event_date: str | None = None,
                       attendees: int = 0,
                       customer_phone: str | None = None,
                       notes: str | None = None):
	"""One call drafts the whole piece of MICE business: the group, its room
	block, and (optionally) the banquet event - the agent wedge: an inquiry
	agent turns "30 rooms + a 200-pax wedding on Dec 12" into a proposal."""
	if isinstance(blocks, str):
		blocks = frappe.parse_json(blocks)
	if any(flt(b.get("block_rate")) > 0 for b in blocks or []) and not _can_set_rate():
		frappe.throw(_("Only a Revenue Manager or Hotel Admin can set a group rate."),
		             frappe.PermissionError)
	gb = frappe.get_doc({
		"doctype": "Group Booking",
		"property": property,
		"group_name": group_name,
		"company": company,
		"check_in_date": check_in_date,
		"check_out_date": check_out_date,
		"cutoff_date": cutoff_date,
		"status": "Open",
		"notes": notes,
	})
	from kamra.booking_refs import resolve_room_type
	for b in blocks or []:
		gb.append("blocks", {
			# agents name room types the way staff do ("Deluxe", "DLX")
			"room_type": resolve_room_type(property, b.get("room_type")),
			"rooms_blocked": int(b.get("rooms_blocked") or 0),
			"block_rate": float(b.get("block_rate") or 0),
		})
	gb.insert(ignore_permissions=True)
	event = None
	if venue:
		ev = frappe.get_doc({
			"doctype": "Venue Booking",
			"property": property,
			"venue": venue,
			"event_type": event_type or "Other",
			"status": "Enquiry",
			"event_date": event_date or check_in_date,
			"customer_name": group_name,
			"customer_phone": customer_phone,
			"company": company,
			"attendees": int(attendees or 0),
			"group_booking": gb.name,
		})
		ev.insert(ignore_permissions=True)
		gb.event = ev.name
		gb.save(ignore_permissions=True)
		event = ev.name
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	from kamra.savings import log_action
	log_action("group_block_drafted", "Group Booking", gb.name, property,
	           minutes_saved=15,
	           rationale=f"Drafted block '{group_name}' "
	                     f"({sum(int(b.get('rooms_blocked') or 0) for b in blocks or [])} rooms"
	                     f"{' + event' if event else ''})")
	return {"group_booking": gb.name, "event": event, "status": gb.status}



@frappe.whitelist(methods=["POST"])
@require_perm("Property", "use_settings")
def my_connector_credentials(property: str):
	"""Personal MCP credentials for connecting Claude (or any MCP client)
	AS YOURSELF. The key acts with exactly your roles - Frappe enforces the
	same gates as the UI, so a front-desk connection can do front-desk
	things and nothing more. Regenerating invalidates the old key.

	The key works on /mcp only (kamra.mcp_http.connector_key_only_on_mcp):
	it never asks for a two-step code, so on the REST API it would be a way
	round two-step sign-in. It expires after 90 days, and a password change
	or reset clears it (kamra.mcp_oauth.revoke_on_password_change).

	Platform-wide / service keys stay on the Developers page (IT admin)."""
	from kamra.mcp_http import new_connector_key
	user = frappe.session.user
	# always a new key: a key made on the Developers page is not prefixed
	# and would keep its full REST reach with the new secret. It lasts
	# CONNECTOR_KEY_DAYS (90) days.
	api_key = new_connector_key()
	api_secret = frappe.generate_hash(length=15)
	u = frappe.get_doc("User", user)
	u.api_key = api_key
	u.api_secret = api_secret
	u.save(ignore_permissions=True)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	from kamra.savings import log_action
	log_action("connector_key_issued", "User", user,
	           rationale="Personal MCP connector credentials (re)generated")
	return {"api_key": api_key, "api_secret": api_secret,
	        "base_url": frappe.utils.get_url(), "property": property,
	        "user": user}


@frappe.whitelist()
@require_perm("Reservation", "view_stays")
def linked_records(doctype: str, name: str):
	"""The connective tissue: for any record, everything it's attached to -
	guest, reservation(s), folio(s), company, group, event - so every screen
	can offer one-tap paths to billing and editing. One endpoint, all types."""
	from kamra.authz import assert_guest_access, assert_record_access
	if doctype == "Guest":  # chain-wide: no property field to check
		assert_guest_access(name)
	elif frappe.db.exists("DocType", doctype):
		assert_record_access(doctype, name)
	out = {"guest": None, "guest_name": None, "reservations": [],
	       "folios": [], "company": None, "group_booking": None,
	       "group_name": None, "event": None, "event_type": None}

	def folios_for(filters):
		return frappe.get_all("Folio", filters=filters,
			fields=["name", "folio_type", "status", "balance",
			        "invoice_number"], order_by="creation asc")

	if doctype == "Reservation":
		r = frappe.db.get_value("Reservation", name,
			["guest", "guest_name", "company", "group_booking"], as_dict=True)
		if not r:
			frappe.throw("Reservation not found.")
		out.update(guest=r.guest, guest_name=r.guest_name, company=r.company,
		           group_booking=r.group_booking)
		out["folios"] = folios_for({"reservation": name})
	elif doctype == "Venue Booking":
		v = frappe.db.get_value("Venue Booking", name,
			["company", "group_booking", "customer_name", "event_type"],
			as_dict=True)
		if not v:
			frappe.throw("Event not found.")
		out.update(company=v.company, group_booking=v.group_booking,
		           guest_name=v.customer_name, event=name,
		           event_type=v.event_type)
		if v.group_booking:
			out["folios"] = folios_for(
				{"group_booking": v.group_booking, "folio_type": "Group"})
	elif doctype == "Group Booking":
		g = frappe.db.get_value("Group Booking", name,
			["company", "event", "group_name"], as_dict=True)
		if not g:
			frappe.throw("Group not found.")
		out.update(company=g.company, event=g.event, group_booking=name,
		           group_name=g.group_name)
		if g.event:
			out["event_type"] = frappe.db.get_value(
				"Venue Booking", g.event, "event_type")
		out["folios"] = folios_for(
			{"group_booking": name, "folio_type": "Group"})
	elif doctype == "Guest":
		out["guest"] = name
		out["guest_name"] = frappe.db.get_value("Guest", name, "full_name")
		filters = {"guest": name}
		scope = _property_scope()
		if scope:  # a restricted user sees only the stays at their properties
			filters["property"] = scope
		out["reservations"] = frappe.get_all("Reservation",
			filters=filters,
			fields=["name", "status", "check_in_date"],
			order_by="check_in_date desc", limit=5)
		out["folios"] = folios_for(filters)[-5:]
	if out["group_booking"] and not out.get("group_name"):
		out["group_name"] = frappe.db.get_value(
			"Group Booking", out["group_booking"], "group_name")
	return out


@frappe.whitelist()
@require_perm("Property", "view_locale")
def property_locale(property: str):
	"""Currency, number locale and tax vocabulary for this property, from its
	localization pack. Drives the frontend's money formatting and tax dropdowns
	so no screen hardcodes ₹ or GST %. `integrations` says which country
	integrations (gateways, tax return, ID checks) this property has."""
	from kamra.localization import (front_desk_vocabulary, integrations,
	                                other_payment_methods, pack_for)
	from kamra.localization import fnb_tax_rate as loc_fnb_tax_rate
	from kamra.pricing import levy_for_screen
	from kamra.settings import get_setting
	prop = frappe.get_cached_doc("Property", property)
	pack = pack_for(property)
	return {**pack.locale(prop), **front_desk_vocabulary(pack),
	        "integrations": integrations(pack),
	        # the rate the server puts on any food & beverage charge, whatever
	        # rate the caller picked (_resolve_charge_gst) - so the folio's
	        # charge form shows the rate that will apply instead of a choice
	        # that is ignored
	        "fnb_tax_rate": loc_fnb_tax_rate(pack, property),
	        "fnb_charge_words": list(_FNB_WORDS),
	        # a dry property hides every alcohol field and label
	        "sells_alcohol": bool(int(get_setting(property, "sells_alcohol") or 0)),
	        # the levy's name where staff choose it on an extra (else null)
	        "levy_choice": levy_for_screen(property),
	        # the property's own ways to pay, posted as Other (#814)
	        "other_payment_methods": other_payment_methods(property)}


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "verify_tax_id")
def verify_tax_id(property: str, tax_id: str, business_name: str = ""):
	"""Check a buyer's tax ID before the invoice goes out, where the
	property's country pack offers it."""
	from kamra import localization as loc
	return loc.verify_tax_id(loc.pack_for(property), property, tax_id,
	                         business_name)


@frappe.whitelist(methods=["POST"])
@require_perm("Guest", "verify_id", scope={"guest": "Guest"})
def verify_guest_id(property: str, guest: str, id_type: str, consent: int = 0):
	"""Read the guest's ID document on file into the profile, where the
	property's country pack offers it. consent: the desk confirms the guest
	was told."""
	from kamra import localization as loc
	return loc.verify_guest_id(loc.pack_for(property), property, guest,
	                           id_type, consent)


@frappe.whitelist()
@require_perm("Night Audit Run", "e_invoicing")
def zatca_settings(property: str):
	"""The property's ZATCA (Saudi e-invoicing) settings, created from the
	property on first use, plus what is still missing for a valid invoice
	and where the invoice chain stands."""
	from kamra import zatca
	from kamra.crs import assert_property_access
	assert_property_access(property)
	s = zatca.settings_for(property)
	return {
		"name": s.name,
		"missing": zatca.readiness(s),
		"issued": frappe.db.count(zatca.RECORD, {"property": property}),
		"last_icv": s.last_icv,
		"onboarding_status": s.onboarding_status,
		"environment": s.environment,
	}


@frappe.whitelist()
@require_perm("Night Audit Run", "e_invoicing")
def zatca_invoice_xml(invoice_number: str, property: str,
                      document_type: str = "Invoice"):
	"""The UBL XML behind an issued invoice or credit note - for the
	accountant, an auditor or a ZATCA query."""
	from kamra.crs import assert_property_access
	assert_property_access(property)
	rec = frappe.db.get_value(
		"ZATCA Invoice", {"property": property, "invoice_number": invoice_number,
		                  "document_type": document_type},
		["xml", "uuid", "icv", "invoice_hash", "status"], as_dict=True)
	if not rec:
		frappe.throw(_("No ZATCA record for {0}.").format(invoice_number))
	return rec


@frappe.whitelist()
def localization_countries():
	"""Countries with a dedicated tax & invoicing pack, with the currency,
	time zone and tax vocabulary picking one sets up. Read-only reference
	data for the setup wizard and Settings."""
	from kamra.localization import supported_countries
	return supported_countries()


@frappe.whitelist()
@require_perm("Security Deposit", "view_refunds")
def pending_deposit_refunds(property: str):
	"""Returns a list of checked-out reservations with pending security deposit refunds
	for NEFT processing (e.g. Tuesday/Saturday payout batches).
	"""
	reservations = frappe.get_all(
		"Reservation",
		filters={"property": property, "status": "Checked Out"},
		fields=["name", "guest_name", "check_in_date", "check_out_date"]
	)

	pending = []
	for res in reservations:
		folio_name = frappe.db.get_value("Folio", {"reservation": res.name}, "name")
		if not folio_name:
			continue

		# the stay's own lines, and its deposit lines wherever they were moved
		payments = frappe.get_all(
			"Folio Payment",
			filters={"parent": folio_name, "parenttype": "Folio",
			         "deposit_reservation": ("is", "not set")},
			fields=["payment_kind", "amount"]
		) + frappe.get_all(
			"Folio Payment",
			filters={"parenttype": "Folio", "deposit_reservation": res.name},
			fields=["payment_kind", "amount"]
		)

		deposits_sum = sum(p.amount for p in payments if p.payment_kind == "Security Deposit")
		refunds_sum = sum(p.amount for p in payments if p.payment_kind == "Refund")

		if deposits_sum > refunds_sum:
			pending.append({
				"reservation": res.name,
				"guest_name": res.guest_name,
				"check_out_date": res.check_out_date,
				"deposit_amount": float(deposits_sum),
				"refunded_amount": float(refunds_sum),
				"pending_refund": float(deposits_sum - refunds_sum)
			})

	return pending
