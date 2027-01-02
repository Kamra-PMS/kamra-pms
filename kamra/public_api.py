"""Guest-facing booking engine API - the only allow_guest surface.

Read: property showcase + live availability with real quotes.
Write: one endpoint, create a Website booking. Everything else stays
behind auth. Money still comes only from the pricing engine.
"""

import inspect
import re
from functools import wraps

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, date_diff, flt

from kamra.authz import act_as
from kamra.booking_slugs import resolve_public_slug, slugify
from kamra.experiences import public_sessions
from kamra.install import AGENT_EMAIL


def _room_type_filters(property: str, listing_slug: str | None = None,
                       location_slug: str | None = None) -> dict:
	filters: dict = {"property": property, "disabled": 0}
	if listing_slug:
		filters["listing_slug"] = listing_slug
	if location_slug:
		filters["location_slug"] = location_slug
	return filters


def _room_type_payload(rt) -> dict:
	return {
		"name": rt.name,
		"room_type_name": rt.room_type_name,
		"listing_slug": rt.get("listing_slug"),
		"location_slug": rt.get("location_slug"),
		"description": rt.description,
		"base_price": float(rt.base_price),
		"base_occupancy": rt.base_occupancy,
		"adults_capacity": rt.adults_capacity,
		"children_capacity": rt.children_capacity,
		"max_total_occupants": int(rt.get("max_total_occupants") or 0),
		"bed_type": rt.bed_type,
		"room_view": rt.room_view,
		"room_category": rt.get("room_category"),
		"amenities": [a.strip() for a in re.split(r"[,\n]", rt.amenities or "") if a.strip()],
		"media": [
			{"media_type": m.media_type, "url": m.url, "caption": m.caption}
			for m in (rt.get("media") or [])
		],
		"location_name": rt.get("location_name"),
		"location_address": rt.get("location_address"),
		"google_maps_url": rt.get("google_maps_url"),
		"latitude": rt.get("latitude"),
		"longitude": rt.get("longitude"),
	}


def _tracking_ids(prop) -> dict:
	"""Checked again on the way out: a value written past validate() is dropped."""
	from kamra.kamra.doctype.property.property import TRACKING_IDS

	return {field: value if pattern.fullmatch(value := prop.get(field) or "") else None
	        for field, pattern in TRACKING_IDS.items()}


def _property_payload(prop) -> dict:
	return {
		"name": prop.name,
		"property_name": prop.property_name,
		"property_slug": prop.get("page_slug") or slugify(prop.property_name),
		"description": prop.get("showcase_description"),
		"permit_id": prop.get("permit_id"),
		"logo_url": prop.get("logo_url"),
		"hero_image": prop.get("hero_image"),
		"brand_accent": prop.get("brand_accent") or "Emerald",
		"star_category": prop.get("star_category"),
		"address_line": prop.address_line,
		"city": prop.city, "state": prop.state,
		"pincode": prop.pincode,
		"country": prop.get("country") or "India",
		"phone": prop.phone, "email": prop.email,
		"website": prop.website,
		"google_reviews_url": prop.get("google_reviews_url"),
		"tripadvisor_url": prop.get("tripadvisor_url"),
		"amenities": [a.strip() for a in re.split(r"[,\n]", prop.get("property_amenities") or "") if a.strip()],
		"checkin_time": str(prop.checkin_time or ""),
		"checkout_time": str(prop.checkout_time or ""),
		"privacy_contact": prop.get("privacy_contact") or prop.email or prop.phone,
		"guest_retention_months": prop.get("guest_retention_months") or 0,
		"driving_directions": prop.get("driving_directions"),
		"latitude": prop.get("latitude"),
		"longitude": prop.get("longitude"),
		"gallery": [
			{"url": m.url, "caption": m.caption}
			for m in (prop.get("gallery") or [])
		],
		"faqs": [
			{"question": f.question, "answer": f.answer}
			for f in (prop.get("faqs") or [])
		],
		"house_rules": prop.get("house_rules"),
		"pets_policy": prop.get("pets_policy"),
		"children_policy": prop.get("children_policy"),
		"extra_bed_policy": prop.get("extra_bed_policy"),
		"meta_title": prop.get("meta_title"),
		"meta_description": prop.get("meta_description"),
		"og_image": prop.get("og_image"),
		"page_slug": prop.get("page_slug"),
		**_tracking_ids(prop),
		"booking_engine_enabled": prop.get("booking_engine_enabled"),
		"payment_mode": prop.get("booking_payment_mode") or "Pay at hotel",
		"advance_percent": float(prop.get("advance_percent") or 0),
		"registration_fee": float(prop.get("registration_fee") or 0),
		"cleaning_fee": float(prop.get("cleaning_fee") or 0),
		"pets_allowed": int(prop.get("pets_allowed") or 0),
		"pet_charge": float(prop.get("pet_charge") or 0),
		"pet_charge_basis": prop.get("pet_charge_basis") or "Per stay",
		"security_deposit_amount": float(prop.get("security_deposit_amount") or 0),
		"minimum_nights": int(prop.get("minimum_nights") or 1),
		"free_cancel_days": int(prop.get("free_cancel_days") or 0),
		"cancellation_fee": prop.get("cancellation_fee") or "None",
		"has_cancellation_tiers": bool(prop.get("cancellation_tiers")),
		"booking_mode": prop.get("booking_mode") or "Instant",
		"property_kind": prop.get("property_kind") or "Hotel",
	}


def _build_locations(prop, room_types: list[dict]) -> list[dict]:
	"""Group room types into shareable site/property cards for the catalog."""
	locations = []
	seen = {}
	for rt in room_types:
		key = rt["location_slug"] or rt["location_name"] or "__property__"
		if key not in seen:
			cover = None
			for m in rt.get("media") or []:
				if m.get("url"):
					cover = m["url"]
					break
			seen[key] = {
				"name": rt["location_name"] or prop.property_name,
				"slug": rt["location_slug"] or None,
				"address": rt["location_address"] or prop.address_line,
				"google_maps_url": rt["google_maps_url"],
				"latitude": rt["latitude"] if rt["location_name"] else prop.get("latitude"),
				"longitude": rt["longitude"] if rt["location_name"] else prop.get("longitude"),
				"phone": prop.get("phone"),
				"cover_image": cover or prop.get("hero_image"),
				"city": prop.city,
				"state": prop.state,
				"room_types": [],
				"listing_count": 0,
				"from_rate": rt["base_price"],
			}
			locations.append(seen[key])
		seen[key]["room_types"].append(rt["name"])
		seen[key]["listing_count"] = len(seen[key]["room_types"])
		seen[key]["from_rate"] = min(seen[key]["from_rate"], rt["base_price"])
		if not seen[key].get("cover_image"):
			for m in rt.get("media") or []:
				if m.get("url"):
					seen[key]["cover_image"] = m["url"]
					break
		# Prefer a maps pin from any listing that has one.
		if not seen[key].get("google_maps_url") and rt.get("google_maps_url"):
			seen[key]["google_maps_url"] = rt["google_maps_url"]
		if seen[key].get("latitude") is None and rt.get("latitude") is not None:
			seen[key]["latitude"] = rt["latitude"]
			seen[key]["longitude"] = rt["longitude"]
	return locations


@frappe.whitelist(allow_guest=True)
def catalog_index(property_slug: str | None = None):
	"""Entry point for /book — how many properties, sites, or listings to show.

	Several properties live: mode "properties" lists them, and the guest
	picks one - /book?property=<slug> (or /stay/<slug>) calls back with
	that property's slug and gets its own sites / listings / catalog."""
	from kamra.booking_slugs import property_for_slug

	if property_slug:
		chosen = property_for_slug(property_slug)
		if not chosen:
			frappe.throw("Property not found.", frappe.DoesNotExistError)
		properties = [frappe._dict(name=chosen)]
	else:
		properties = frappe.get_all(
			"Property",
			filters={"booking_engine_enabled": 1, "disabled": 0},
			fields=["name", "property_name", "page_slug", "city", "state",
			        "hero_image", "logo_url", "property_kind",
			        "showcase_description"],
			order_by="property_name asc",
		)
	if len(properties) > 1:
		for p in properties:
			p["property_slug"] = p.get("page_slug") or slugify(p["property_name"])
			p["description"] = p.pop("showcase_description", None)
			# a card needs a "from" price and a photo even when the
			# property never set a hero image
			p["from_rate"] = float(frappe.db.sql(
				"""SELECT MIN(base_price) FROM `tabRoom Type`
				WHERE property = %s AND disabled = 0""", p.name)[0][0] or 0)
			if not p.get("hero_image"):
				cover = frappe.db.sql(
					"""SELECT m.url FROM `tabRoom Type Media` m
					JOIN `tabRoom Type` rt ON rt.name = m.parent
					WHERE m.parenttype = 'Room Type' AND rt.property = %s
					  AND rt.disabled = 0 AND IFNULL(m.url, '') != ''
					ORDER BY rt.base_price, m.idx LIMIT 1""", p.name)
				p["hero_image"] = cover[0][0] if cover else None
		return {"mode": "properties", "properties": properties,
		        "ui_locale": _public_locale(properties[0].name),
		        # the search across properties (#868): radii only when switched on
		        "radius_km": list(RADII_KM) if _radius_on(properties) else []}

	property_name = properties[0].name if properties else default_property()
	prop = frappe.get_doc("Property", property_name)
	room_types = []
	for rt_name in frappe.get_all(
		"Room Type", filters={"property": property_name, "disabled": 0},
		pluck="name", order_by="base_price asc",
	):
		room_types.append(_room_type_payload(frappe.get_doc("Room Type", rt_name)))
	locations = _build_locations(prop, room_types)
	sites = [loc for loc in locations if loc.get("slug")]

	if len(sites) > 1:
		return {
			"mode": "sites",
			"property": property_name,
			"sites": sites,
			"ui_locale": _public_locale(property_name),
		}
	if len(room_types) == 1 and room_types[0].get("listing_slug"):
		return {
			"mode": "single_listing",
			"property": property_name,
			"listing_slug": room_types[0]["listing_slug"],
		}
	return {
		"mode": "catalog",
		"property": property_name,
		"listing_count": len(room_types),
		"ui_locale": _public_locale(property_name),
	}


@frappe.whitelist(allow_guest=True)
def resolve_slug(slug: str):
	"""Resolve /stay/:slug to a listing or multi-listing site."""
	return resolve_public_slug(slug)


@frappe.whitelist(allow_guest=True)
def site_info():
	"""Public site metadata for the login/boot screen.

	demo_mode is true only on the seeded demo site (seed_demo sets the
	`kamra_demo_mode` default), so a real install never advertises the
	demo login accounts. The running version is public on purpose: it is
	what a bug report and the login screen quote.
	"""
	from kamra import __version__
	return {
		"demo_mode": frappe.db.get_default("kamra_demo_mode") == "1",
		"app": "kamra",
		"version": __version__,
		# `bench --site <site> set-config kamra_channel nightly` labels a
		# channel build so it isn't mistaken for the last stable release;
		# kamra_build (a short commit id) is optional.
		"channel": (frappe.conf.get("kamra_channel") or "")[:20] or None,
		"build": (frappe.conf.get("kamra_build") or "")[:12] or None,
		**_brand(),
	}


def _brand() -> dict:
	"""A hotel's or partner's own name and logo, shown next to Kamra's
	(co-branding, as ERPNext does). Read from Frappe's own Website and Navbar
	Settings; Frappe's stock app name "Frappe" counts as not set."""
	name = (frappe.get_website_settings("app_name") or "").strip()
	logo = (frappe.get_website_settings("app_logo")
	        or frappe.db.get_single_value("Navbar Settings", "app_logo"))
	return {"brand_name": None if name in ("", "Frappe") else name,
	        "brand_logo": logo or None}


@frappe.whitelist(allow_guest=True)
def default_property():
	"""Which Property the public booking engine (``/book``) should show.

	Each Kamra deploy is single-tenant: one site = one hotel/villa. The
	frontend used to hardcode the demo property name, which only worked
	on the seeded demo site and broke the booking engine on every other
	tenant (``Property <name> not found`` / permission error for Guest).

	Picks the Property with booking_engine_enabled=1; if none are flagged
	(fresh install) or several are, falls back to the first Property so
	the page still renders instead of hanging on a guest permission error.
	"""
	enabled = frappe.get_all(
		"Property", filters={"booking_engine_enabled": 1}, pluck="name", limit=1,
	)
	if enabled:
		return enabled[0]
	any_property = frappe.get_all("Property", pluck="name", limit=1)
	if any_property:
		return any_property[0]
	frappe.throw("No property configured for this site.")
	raise  # frappe.throw always raises; CodeQL does not treat it as noreturn


def _public_locale(property: str) -> dict:
	from kamra.languages import enabled_codes, public_booking_language
	from kamra.localization import pack_for, privacy_terms
	prop = frappe.get_cached_doc("Property", property)
	pack = pack_for(property)
	loc = pack.locale(prop)
	# "" is a valid symbol (generic pack shows bare numbers)
	return {"currency_symbol": loc.get("currency_symbol") or "",
	        "locale": loc.get("locale") or "en",
	        "currency": loc.get("currency") or "",
	        "default_language": public_booking_language(prop.get("booking_language")),
	        "enabled_languages": enabled_codes(),
	        **privacy_terms(pack)}


def _public_property(prop):
	"""The property, if its public booking page is live (catalog_index's rule);
	every guest-facing read and write goes through this."""
	if not prop.get("booking_engine_enabled") or prop.get("disabled"):
		frappe.throw("Online booking is not enabled for this property.")
	return prop


@frappe.whitelist(allow_guest=True)
def showcase(property: str, listing_slug: str | None = None,
             location_slug: str | None = None):
	"""Everything the public booking page needs to render."""
	prop = _public_property(frappe.get_doc("Property", property))

	room_types = []
	for rt_name in frappe.get_all(
		"Room Type",
		filters=_room_type_filters(property, listing_slug, location_slug),
		pluck="name", order_by="base_price asc",
	):
		room_types.append(_room_type_payload(frappe.get_doc("Room Type", rt_name)))

	locations = _build_locations(prop, room_types)

	from kamra.pricing import offered_extras
	experiences = offered_extras(property, frappe.get_all(
		"Experience",
		filters={"property": property, "disabled": 0,
		         "show_on_booking_page": 1},
		fields=["name", "experience_name", "category", "price", "duration",
		        "description", "image_url", "gst_rate"],
		order_by="category asc",
	))

	meal_plans = frappe.get_all(
		"Meal Plan", filters={"property": property, "disabled": 0},
		fields=["name", "code", "label", "price_per_adult"],
		order_by="price_per_adult asc",
	)

	return {
		"ui_locale": _public_locale(property),
		"property": _property_payload(prop),
		"room_types": room_types,
		"locations": locations,
		"meal_plans": meal_plans,
		"experiences": experiences,
		"scope": {
			"listing_slug": listing_slug,
			"location_slug": location_slug,
		},
		"bot_check": _public_bot_check(property),
	}


def _public_bot_check(property: str) -> dict:
	from kamra.bot_check import public_config
	return public_config(property)


# --- search rate limits (#932) ---------------------------------------------------
# A guest is held to a per-IP hourly limit. Signed-in staff get a much higher
# per-user one instead (a front desk searching many properties shares one
# office IP). A trusted caller (an IP/CIDR in site config, or a service account
# whose scope opens the search) is not limited. Every number is site config.
SEARCH_STAY_PER_HOUR = 120
SEARCH_PROPERTIES_PER_HOUR = 60
SEARCH_STAFF_PER_HOUR = 3000


def _conf_int(key: str, default: int) -> int:
	return cint(frappe.conf.get(key)) or default


def _search_trusted() -> bool:
	"""A service account (enforce_scope has already refused one that is
	revoked or calls outside its scope), or a request from an IP or network
	listed in site config `kamra_search_rate_limit_allow`."""
	import ipaddress

	from kamra.service_accounts import account_for

	account = account_for()
	if account:
		return bool(account.enabled and account.name)
	nets = frappe.conf.get("kamra_search_rate_limit_allow") or []
	if isinstance(nets, str):
		nets = nets.split(",")
	try:
		ip = ipaddress.ip_address(str(getattr(frappe.local, "request_ip", "") or "").strip())
	except ValueError:
		return False
	for net in nets:
		try:
			if ip in ipaddress.ip_network(str(net).strip(), strict=False):
				return True
		except ValueError:
			continue  # a typo in site config allows nothing
	return False


def _search_staff() -> bool:
	"""A signed-in user holding a Kamra staff or owner role."""
	from kamra.authz import ADMIN
	from kamra.install import AGENT_ROLE, STAFF_ROLES
	from kamra.staff import ROLE_NAMES

	if frappe.session.user in (None, "", "Guest"):
		return False
	# ponytail: built-in roles only; a hotel's custom role is held to the
	# guest limit (custom_roles() costs queries on every search)
	return bool({*ROLE_NAMES, *STAFF_ROLES, *ADMIN, AGENT_ROLE} & set(frappe.get_roles()))


def _search_rate_limit(conf_key: str, default: int):
	"""rate_limit for the guest search endpoints, by who is calling."""
	def deco(fn):
		by_ip = rate_limit(limit=lambda: _conf_int(conf_key, default), seconds=3600)(fn)

		@wraps(fn)
		def wrapper(*args, **kwargs):
			if not getattr(frappe.local, "request", None) or _search_trusted():
				return fn(*args, **kwargs)
			if not _search_staff():
				return by_ip(*args, **kwargs)
			cache = frappe.cache()
			counter = cache.make_key(f"kamra:rate_limit:{fn.__name__}:{frappe.session.user}")
			cache.set(counter, 0, ex=3600, nx=True)
			if cache.incrby(counter, 1) > _conf_int("kamra_search_staff_rate_limit",
			                                        SEARCH_STAFF_PER_HOUR):
				frappe.throw(_("You hit the rate limit because of too many requests. "
				               "Please try after sometime."), frappe.RateLimitExceededError)
			return fn(*args, **kwargs)
		return wrapper
	return deco


@frappe.whitelist(allow_guest=True)
@_search_rate_limit("kamra_search_rate_limit", SEARCH_STAY_PER_HOUR)
def search_stay(property: str, check_in_date: str, check_out_date: str,
                adults: int = 2, children: int = 0,
                listing_slug: str | None = None,
                location_slug: str | None = None, pets: int = 0,
                child_ages=None, voucher_code: str | None = None,
                rooms=None):
	"""Availability + real quoted price per room type for the stay.

	Each available row also carries `plans`: the stay quoted room only
	(first) and with each meal plan, so the page lists real totals per plan. A valid
	`voucher_code` discounts every quote, and each plan then keeps its
	undiscounted `list_amount` for the strike-through; an invalid one is
	ignored here (check_voucher tells the guest why).

	`child_ages` (e.g. [3, 8, 13]) lets each room type's age bands decide who
	is free, a child or an adult; without it `children` are all children.
	Each row says whether the room type can take the party: `available`, a
	`reason` when it cannot, and `needs_confirmation` when the party is above
	what it sleeps but within the extra guests it allows by arrangement.
	`rooms` ([{adults, children, child_ages}, ...]) evaluates multi-room availability."""
	# available_rooms is staff-only (@require_roles) since it's also an
	# MCP / Kamra Agent tool; guests need the same availability math without
	# role gate, so this calls the same underlying helpers directly.
	from kamra.api import _available_rooms_raw, _block_hold
	from kamra.pricing import capacity_overflow, quote, stay_restriction_error
	from kamra.siu.availability import cap_to_unsold, has_active_sius, sellable_count

	nights = date_diff(check_out_date, check_in_date)
	if nights < 1:
		frappe.throw("Check-out must be after check-in.")
	if nights > 30:
		frappe.throw("Stays longer than 30 nights: please contact the hotel.")
	prop = _public_property(frappe.get_cached_doc("Property", property))
	ages = _child_ages(child_ages)
	_party(None, adults, children, None)  # at least one adult, before any work

	voucher = _usable_voucher(property, voucher_code, nights)
	# the first plan is the room-only price: a free plan (EP) when the
	# property has one, else no meal plan at all
	mps = frappe.get_all(
		"Meal Plan", filters={"property": property, "disabled": 0},
		fields=["name", "price_per_adult", "price_per_child"],
		order_by="price_per_adult asc")
	free = [m.name for m in mps if not (m.price_per_adult or m.price_per_child)]
	meal_plans = [free[0] if free else ""] + [m.name for m in mps if m.name not in free]

	parsed_rooms = None
	if rooms:
		if isinstance(rooms, str):
			try:
				parsed_rooms = frappe.parse_json(rooms)
			except Exception:
				frappe.throw(_("Invalid rooms format."))
		elif isinstance(rooms, list):
			parsed_rooms = rooms
		else:
			frappe.throw(_("Rooms must be a list of room configurations."))

		if not parsed_rooms:
			frappe.throw(_("At least 1 room is required."))
		if len(parsed_rooms) > 10:
			frappe.throw(_("Cannot search more than 10 rooms."))

		for idx, r in enumerate(parsed_rooms):
			if not isinstance(r, dict):
				_throw_for_room(idx, _("Each room must be an object."))
			r_a = cint(r.get("adults", 0))
			r_c = cint(r.get("children", 0))
			if r_a < 1:
				_throw_for_room(idx, _("Each room must have at least 1 adult."))
			if r_c < 0:
				_throw_for_room(idx, _("Children count cannot be negative."))

		if len(parsed_rooms) == 1:
			adults = cint(parsed_rooms[0].get("adults", 1))
			children = cint(parsed_rooms[0].get("children", 0))
			ages = _child_ages(parsed_rooms[0].get("child_ages"))
			parsed_rooms = None

	available_map = {}
	for rt in frappe.get_all(
		"Room Type",
		filters=_room_type_filters(property, listing_slug, location_slug),
		pluck="name", order_by="base_price asc",
	):
		hold = _block_hold(property, rt, check_in_date, check_out_date)
		if has_active_sius(property, rt):
			left = max(0, sellable_count(
				property, rt, check_in_date, check_out_date) - (hold or 0))
		else:
			free = _available_rooms_raw(
				property, rt, check_in_date, check_out_date)
			if hold:
				free = free[:max(0, len(free) - hold)]
			left = len(free)
		# stays with no room number leave the physical rooms free
		left = cap_to_unsold(property, rt, check_in_date, check_out_date, left)
		available_map[rt] = left

	def _eval_party(p_adults, p_children, p_ages, p_pets=int(pets or 0),
	                p_voucher=voucher, p_cap=0):
		res = []
		for rt, left in available_map.items():
			rtd = frappe.get_cached_doc("Room Type", rt)
			a, c, infants = _party(rtd, p_adults, p_children, p_ages)
			above, beds = capacity_overflow(rtd, a, c)
			row = {"room_type": rt, "rooms_left": left, "quote": None,
			       "available": bool(left), "adults": a, "children": c,
			       "infants": infants}
			if above > beds:
				row.update(available=False, reason=TOO_MANY_GUESTS)
				res.append(row)
				continue
			if above:
				row.update(needs_confirmation=True,
				           confirmation_reason=_over_capacity_note(above))
			blocked = left and stay_restriction_error(
				property, rt, None, check_in_date, check_out_date)
			if blocked:
				row.update(available=False, reason=blocked)
			elif left:
				try:
					plans = []
					for mp in meal_plans:
						pq = quote(property, rt, check_in_date, check_out_date,
						           a, c, mp or None, voucher_code=p_voucher,
						           voucher_cap=p_cap, pets=p_pets)
						plan = {"meal_plan": mp, "amount_after_tax": pq["amount_after_tax"],
						        **_payment_split(prop, pq["amount_after_tax"],
						                         pq.get("stay_rules"))}
						if voucher:
							plan["list_amount"] = quote(
								property, rt, check_in_date, check_out_date, a, c,
								mp or None, pets=p_pets)["amount_after_tax"]
						if not plans:
							q = pq
						plans.append(plan)
					rules = q.get("stay_rules") or {}
					q.update(_payment_split(prop, q.get("amount_after_tax"), rules))
					row["quote"] = q
					row["plans"] = plans
					need = max(int(rules.get("minimum_nights") or 0),
					           int(prop.get("minimum_nights") or 1))
					if nights < need:
						row.update(available=False, reason=(
							f"These dates need a stay of at least {need} nights"
							+ (f" ({rules['season']})." if rules.get("season") else ".")))
				except Exception:
					pass  # still list the room type even if this date range cannot be quoted
			res.append(row)
		return res

	if parsed_rooms and len(parsed_rooms) > 1:
		n = len(parsed_rooms)
		flat = _flat_voucher_value(property, voucher)
		# the same even split book() makes: one flat voucher over all rooms
		shares = _split_flat_voucher(flat, [flat] * n) if flat else [0] * n
		return {
			"multi_room": True,
			"rooms": [
				_eval_party(
					cint(r.get("adults", 1)),
					cint(r.get("children", 0)),
					_child_ages(r.get("child_ages")),
					# book() puts the pets on the first room only
					int(pets or 0) if idx == 0 else 0,
					None if flat and not shares[idx] else voucher,
					shares[idx],
				)
				for idx, r in enumerate(parsed_rooms)
			],
			"inventory": available_map,
		}

	return _eval_party(adults, children, ages)


# --- search across properties (#868) ----------------------------------------

RADII_KM = (5, 10, 25, 50)
# ponytail: each property is one search_stay; cap the properties quoted per
# search, and page the results if a site ever has more live properties nearby
MAX_SEARCH_PROPERTIES = 20
LOOKUP_TIMEOUT = (3, 5)  # seconds: connect, read


def _radius_on(properties) -> bool:
	"""The distance choice shows when any live property switched it on."""
	from kamra.settings import get_setting
	return any(get_setting(p.name, "location_search_radius") for p in properties)


def _place_lookup() -> tuple[str, str]:
	"""(provider, url) of the site's geocoder; else ("None", ""). Every
	guest's search goes to it, so it is the site's choice (site config, set
	by whoever runs the server), never one property's setting."""
	kind = frappe.conf.get("kamra_place_lookup")
	url = (frappe.conf.get("kamra_place_lookup_url") or "").strip()
	return (kind, url) if kind in ("Photon", "Nominatim") and url else ("None", "")


def _lookup_private_ok() -> bool:
	# a geocoder on this server's own network; set by whoever runs the server
	return bool(cint(frappe.conf.get("kamra_place_lookup_allow_private")))


def check_place_lookup_url(url: str | None) -> str:
	"""The address the server calls for every guest search, so it must not
	reach the server's own network (SSRF) unless site config allows it."""
	url = (url or "").strip()
	if not url or _lookup_private_ok():
		return url
	from kamra.webhooks import validate_target_url
	try:
		return validate_target_url(url)
	except frappe.ValidationError:
		frappe.clear_messages()
		frappe.throw(_("The place lookup address must be a public https:// address."))
		raise


def _lookup_get(url: str, params: dict):
	"""GET the place lookup with a timeout, no redirects, and (unless site
	config allows a private geocoder) a connect that refuses internal
	addresses, as webhooks do."""
	import requests
	url = check_place_lookup_url(url)
	with requests.Session() as s:
		if not _lookup_private_ok():
			from kamra.webhooks import _guarded_adapter
			s.mount("http://", _guarded_adapter())
			s.mount("https://", _guarded_adapter())
		resp = s.get(url, params=params, timeout=LOOKUP_TIMEOUT, allow_redirects=False,
		             headers={"User-Agent": "Kamra PMS booking engine"})
		resp.raise_for_status()
		return resp.json()


def _geocode(place: str) -> tuple[float, float] | None:
	"""(lat, lon) of a place from the configured provider; None without one
	or when it fails. Answers are cached, so a guest typing cannot flood it."""
	kind, url = _place_lookup()
	if kind == "None" or not place:
		return None
	key = f"kamra:place_lookup:{kind}:{url}:{place.lower()}"
	cached = frappe.cache.get_value(key, expires=True)
	if cached is not None:
		return tuple(cached) if cached else None
	point = None
	try:
		if kind == "Photon":
			lon, lat = _lookup_get(url, {"q": place, "limit": 1})["features"][0]["geometry"]["coordinates"]
		else:
			hit = _lookup_get(url, {"q": place, "limit": 1, "format": "jsonv2"})[0]
			lat, lon = hit["lat"], hit["lon"]
		point = (float(lat), float(lon))
	except Exception as e:
		frappe.logger("kamra").warning(f"place lookup failed for {kind}: {e}")
	frappe.cache.set_value(key, list(point) if point else [],
	                       expires_in_sec=86400 if point else 300)
	return point


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
	"""Great-circle distance (haversine)."""
	from math import asin, cos, radians, sin, sqrt
	lat1, lon1, lat2, lon2 = map(radians, (*a, *b))
	h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
	return 2 * 6371.0088 * asin(sqrt(h))


@frappe.whitelist(allow_guest=True)
@_search_rate_limit("kamra_search_properties_rate_limit", SEARCH_PROPERTIES_PER_HOUR)
def search_properties(check_in_date: str, check_out_date: str, place: str | None = None,
                      adults: int = 2, children: int = 0, radius_km: int | None = None,
                      child_ages=None):
	"""/book on a site with more than one live property: every room type that
	can take the stay, with the same all-in price as search_stay.

	`place` matches a property's name, city, state or address or a room
	type's location (every word must appear). With a place lookup set up,
	the place is also found on the map; without one, the first match is the
	centre. `radius_km` (5/10/25/50, only when the operator switched it on)
	adds everything that close to the centre. Coordinates come from the room
	type, else its property. Properties with the booking page off never show."""
	props = frappe.get_all(
		"Property", filters={"booking_engine_enabled": 1, "disabled": 0},
		fields=["name", "property_name", "page_slug", "city", "state", "address_line",
		        "hero_image", "latitude", "longitude"])
	if len(props) < 2:
		frappe.throw(_("Search across properties is not available on this site."))
	nights = date_diff(check_out_date, check_in_date)
	if nights < 1:
		frappe.throw("Check-out must be after check-in.")
	if nights > 30:
		frappe.throw("Stays longer than 30 nights: please contact the hotel.")
	_party(None, adults, children, None)
	place = " ".join((place or "").split())[:100]
	words = [w for w in re.split(r"[\s,]+", place.lower()) if w]
	radius = cint(radius_km) if cint(radius_km) in RADII_KM and _radius_on(props) else 0

	by_name = {p.name: p for p in props}
	pins = []
	for rt in frappe.get_all(
		"Room Type", filters={"property": ["in", list(by_name)], "disabled": 0},
		fields=["name", "property", "room_type_name", "location_name", "location_address",
		        "latitude", "longitude"]):
		p = by_name[rt.property]
		# Float fields store 0 when blank: 0, 0 is "no pin"
		src = rt if (rt.latitude or rt.longitude) else p
		point = (flt(src.latitude), flt(src.longitude)) if (src.latitude or src.longitude) else None
		text = " ".join(str(v) for v in (p.property_name, p.city, p.state, p.address_line,
		                                 rt.location_name, rt.location_address) if v).lower()
		pins.append({"rt": rt, "p": p, "point": point,
		             "matched": all(w in text for w in words)})

	center = _geocode(place) if place else None
	if center is None and place:
		center = next((x["point"] for x in pins if x["matched"] and x["point"]), None)
	for x in pins:
		x["km"] = round(_km(center, x["point"]), 1) if center and x["point"] else None
	pins = [x for x in pins if x["matched"] or (radius and x["km"] is not None and x["km"] <= radius)]
	pins.sort(key=lambda x: (x["km"] is None, x["km"] or 0))

	wanted: dict[str, dict] = {}  # property -> {room type: pin}, nearest first
	for x in pins:
		wanted.setdefault(x["p"].name, {})[x["rt"].name] = x
	more = len(wanted) > MAX_SEARCH_PROPERTIES
	results = []
	for prop_name in list(wanted)[:MAX_SEARCH_PROPERTIES]:
		try:
			# the bare function: one guest search is one hit on this
			# endpoint's own rate limit, not one per property. __wrapped__ alone
			# is only whitelist's type check layer, which still counted (#932)
			rows = inspect.unwrap(search_stay)(prop_name, check_in_date, check_out_date,
			                                   adults, children, child_ages=child_ages)
		except frappe.ValidationError:
			continue
		p = by_name[prop_name]
		symbol = _public_locale(prop_name).get("currency_symbol") or ""
		covers = _cover_images(list(wanted[prop_name]))
		for row in rows:
			x = wanted[prop_name].get(row["room_type"])
			if not x or not row.get("available") or not row.get("quote"):
				continue
			rt = x["rt"]
			results.append({
				"property": prop_name,
				"property_name": p.property_name,
				"property_slug": p.page_slug or slugify(p.property_name),
				"city": p.city,
				"room_type": rt.name,
				"room_type_name": rt.room_type_name,
				"location_name": rt.location_name,
				"image": covers.get(rt.name) or p.hero_image,
				"latitude": x["point"][0] if x["point"] else None,
				"longitude": x["point"][1] if x["point"] else None,
				"distance_km": x["km"],
				"amount_after_tax": row["quote"]["amount_after_tax"],
				"nights": nights,
				"rooms_left": row["rooms_left"],
				"needs_confirmation": bool(row.get("needs_confirmation")),
				"currency_symbol": symbol,
			})
	results.sort(key=lambda r: (r["distance_km"] is None, r["distance_km"] or 0, r["amount_after_tax"]))
	return {
		"center": {"latitude": center[0], "longitude": center[1]} if center else None,
		"radius_km": radius,
		"results": results,
		"more": more,
	}


def _cover_images(room_types: list[str]) -> dict:
	"""The first photo of each room type."""
	out: dict = {}
	for m in frappe.get_all("Room Type Media", filters={
			"parenttype": "Room Type", "parent": ["in", room_types], "url": ["is", "set"]},
			fields=["parent", "url", "media_type"], order_by="idx asc"):
		if m.media_type in (None, "", "Image"):
			out.setdefault(m.parent, m.url)
	return out


def _usable_voucher(property: str, code: str | None, nights: int) -> str | None:
	"""The code when it is valid for this stay, else None."""
	if not (code or "").strip():
		return None
	from kamra.pricing import validate_voucher
	try:
		validate_voucher(property, code, nights)
	except frappe.ValidationError:
		return None
	return code.strip()


def _flat_voucher_value(property: str, code: str | None) -> float:
	"""The amount of a flat voucher; 0 for no voucher or a percentage one."""
	if not code:
		return 0.0
	v = frappe.db.get_value(
		"Discount Voucher",
		{"property": property, "voucher_code": code.strip().upper()},
		["discount_type", "value"], as_dict=True)
	return flt(v.value) if v and v.discount_type != "Percent" else 0.0


def _split_flat_voucher(value: float, caps: list[float]) -> list[float]:
	"""Spread one flat voucher over the rooms of a booking: evenly, and what a
	room cannot take (its `cap`, the most the voucher could take off it) goes
	to the others, so the shares add up to the voucher."""
	total = round(flt(value) * 100)
	limits = [round(flt(c) * 100) for c in caps]
	each = total // len(limits)
	shares = [each] * len(limits)
	shares[0] += total - each * len(limits)
	shares = [min(s, c) for s, c in zip(shares, limits, strict=True)]
	left = total - sum(shares)
	for i, cap in enumerate(limits):
		extra = min(left, cap - shares[i])
		shares[i] += extra
		left -= extra
	return [s / 100 for s in shares]


def _res_by_token(token: str):
	if not token or len(token) < 20:
		frappe.throw("Invalid link.")
	name = frappe.db.get_value("Reservation", {"precheckin_token": token})
	if not name:
		frappe.throw("This check-in link is not valid anymore.")
	return frappe.get_doc("Reservation", name)


def _link_owns_profile(res) -> bool:
	"""Whether this stay's link may read and write its Guest profile.

	A profile is shared by all of a person's stays and reused when a booking
	page name and phone match it. When it had no email, the booker's typed
	address went on the stay (booked_by_email) and this link was sent there:
	it proves the booker owns this stay, not the profile. Such a link works
	on a stay-only copy (precheckin_details) and never sees or changes the
	profile."""
	return not res.get("booked_by_email")


def _stay_details(res) -> dict:
	"""What was typed through a link that does not own the profile."""
	try:
		return frappe.parse_json(res.get("precheckin_details") or "{}") or {}
	except ValueError:
		return {}


@frappe.whitelist(allow_guest=True)
def precheckin_info(token: str):
	"""Stay summary for the pre-arrival check-in page."""
	res = _res_by_token(token)
	if res.status not in ("Confirmed", "Checked In"):
		frappe.throw("This booking is no longer active.")
	prop = frappe.get_doc("Property", res.property)
	if _link_owns_profile(res):
		g = frappe.get_doc("Guest", res.guest)
		guest = {
			"full_name": g.full_name, "phone": g.phone, "email": g.email,
			"id_type": g.id_type, "nationality": g.nationality,
			"has_id_file": bool(g.get("id_file")),
			"has_address_file": bool(g.get("address_proof_file")),
		}
	else:
		# a matched profile's phone, ID and files are not this link's to see
		mine = _stay_details(res)
		guest = {
			"full_name": res.guest_name, "phone": None, "email": res.booked_by_email,
			"id_type": mine.get("id_type"), "nationality": mine.get("nationality"),
			"has_id_file": False, "has_address_file": False,
		}
	from kamra.foreign_guests import online_block
	from kamra.localization import adult_age, front_desk_vocabulary, pack_for
	pack = pack_for(res.property)
	vocab = front_desk_vocabulary(pack)
	return {
		"ui_locale": _public_locale(res.property),
		# which IDs this country accepts, and the likely nationality
		"id_types": vocab["id_types"],
		"id_type_hints": vocab["id_type_hints"],
		"default_nationality": vocab["default_nationality"],
		# the property's choice: ask every person for the full details
		"full_details": _full_details(res.property),
		"max_others": _others_allowed(res),
		# asked only of a foreign guest (India: Form III), as the property chose
		"foreign_form": online_block(res.property),
		"adult_age": adult_age(pack),
		"property": {
			"property_name": prop.property_name,
			"logo_url": prop.get("logo_url"),
			"city": prop.city,
			"checkin_time": str(prop.checkin_time or ""),
			"phone": prop.phone,
			"house_rules": prop.get("house_rules"),
			"pets_policy": prop.get("pets_policy"),
			"children_policy": prop.get("children_policy"),
			"extra_bed_policy": prop.get("extra_bed_policy"),
			# drives what the guest is promised about their ID photo; the
			# page must not claim "deleted at checkout" under Store mode
			"id_retention": prop.get("id_retention") or "Store",
			"privacy_contact": prop.get("privacy_contact") or prop.get("email") or prop.phone,
			"guest_retention_months": prop.get("guest_retention_months") or 0,
		},
		"stay": {
			"reservation": res.name,
			"room_type": res.room_type.split("-")[-1],
			"check_in_date": str(res.check_in_date),
			"check_out_date": str(res.check_out_date),
			"nights": res.nights,
			"adults": res.adults,
			"children": res.children,
			"status": res.precheckin_status,
		},
		"guest": {
			**guest,
			# a boolean, never a URL: Frappe refuses a Guest session any
			# private file, so the guest cannot see their own scan back and a
			# read-back endpoint would only be a brute-force oracle for the
			# token. "We have it" is all the page needs to say.
			"has_id_document": bool(res.get("id_document")),
			"id_document_on": str(res.get("id_document_on") or ""),
		},
		# the others staying, as named at booking: name and age only - their
		# ID details are never sent back to the link. A row the desk has
		# confirmed (an age or an ID) is locked: the guest cannot change it.
		# `held` says which full-detail fields are already filled, so the
		# page asks only for what is still empty. `adult` uses the arrival
		# date when a date of birth is on file, so a child is not asked to sign.
		"occupants": [_precheckin_occupant(o, res, pack) for o in res.get("occupants") or []],
	}


def _full_details(property: str) -> bool:
	"""Does online check-in ask every guest for the full details (#1056)?"""
	from kamra.settings import get_setting
	return bool(get_setting(property, "precheckin_full_details"))


def _others_allowed(res) -> int:
	"""How many people besides the guest the link may list: the booking's
	count, or the register the desk already wrote if that is longer."""
	return max(cint(res.adults) + cint(res.children) - 1, len(res.get("occupants") or []))


_GENDERS = ("Male", "Female", "Other")
_SIGNATURE_HEAD = "data:image/png;base64,"
_SIGNATURE_MAX = 300_000  # a phone signature pad's PNG is well under 100 KB


def _text(value, limit: int) -> str:
	"""A value typed on the public page: one line, no control characters,
	at most `limit` long."""
	raw = "" if value is None else str(value)
	return " ".join("".join(ch if ch.isprintable() else " " for ch in raw).split())[:limit]


def _gender(value) -> str:
	g = _text(value, 20)
	if g and g not in _GENDERS:
		frappe.throw(_("Unknown gender {0}.").format(g))
	return g


def _birth_date(value):
	from frappe.utils import getdate, nowdate
	raw = _text(value, 10)
	if not raw:
		return None
	try:
		born = getdate(raw)
	except Exception:
		born = None
	today = getdate(nowdate())
	if not born or born > today or born.year < today.year - 120:
		frappe.throw(_("Please check the date of birth."))
	return born


def _age_on(born, day) -> int:
	from frappe.utils import getdate
	day = getdate(day)
	# a baby's age is 1, never 0: 0 means not given (see _clean_precheckin_occupants)
	return max(1, day.year - born.year - ((day.month, day.day) < (born.month, born.day)))


def _signature(value) -> str | None:
	"""A signature from the pad: a PNG data URL of a sane size, or None."""
	import base64
	import binascii
	raw = str(value or "")
	if not raw:
		return None
	if not raw.startswith(_SIGNATURE_HEAD) or len(raw) > _SIGNATURE_MAX:
		frappe.throw(_("The signature didn't come through. Please sign again."))
	try:
		base64.b64decode(raw[len(_SIGNATURE_HEAD):], validate=True)
	except (binascii.Error, ValueError):
		frappe.throw(_("The signature didn't come through. Please sign again."))
	return raw


def _address(src) -> dict:
	return {"address_line": _text(src.get("address_line"), 140),
	        "city": _text(src.get("city"), 140),
	        "postcode": _text(src.get("postcode"), 20),
	        "country": _text(src.get("country"), 100)}


def _occupant_locked(res, row) -> bool:
	"""A register row the desk has already confirmed."""
	if not row:
		return False
	for o in res.get("occupants") or []:
		if o.name == row:
			return bool(o.age or o.id_number or o.get("id_file"))
	return False


def _occupant_on_file(res, row_name, name):
	"""The register row this page is answering, by id or by name."""
	rows = res.get("occupants") or []
	if row_name:
		for o in rows:
			if o.name == row_name:
				return o
	want = (name or "").strip().lower()
	if not want:
		return None
	for o in rows:
		if (o.full_name or "").strip().lower() == want:
			return o
	return None


def _desk_holds(row) -> bool:
	return bool(row and (row.age or row.id_number or row.get("id_file")))


def _precheckin_occupant(o, res, pack) -> dict:
	"""What the public page may know about one companion."""
	from kamra.localization import is_minor
	age = o.age or o.get("guest_stated_age") or None
	if not age and o.get("date_of_birth"):
		age = _age_on(o.date_of_birth, res.check_in_date)
	locked = bool(o.age or o.id_number or o.get("id_file"))
	held = {}
	if locked:
		held = {k: bool(o.get(k)) for k in (
			"gender", "date_of_birth", "nationality",
			"address_line", "city", "country", "signature")}
	return {
		"row": o.name, "full_name": o.full_name, "age": age,
		"has_id": bool(o.id_number or o.get("id_file")),
		"locked": locked, "held": held,
		"adult": True if age is None else not is_minor(pack, age),
	}


def _keep_desk_fields(person: dict, row, arrival) -> None:
	"""Fill empty answers from a desk-confirmed row so validation sees what
	the register already holds. The page is not asked to type them again."""
	if not _desk_holds(row):
		return
	for k in ("gender", "nationality", "address_line", "city", "postcode", "country"):
		if not person.get(k) and row.get(k):
			person[k] = row.get(k)
	if not person.get("date_of_birth") and row.get("date_of_birth"):
		person["date_of_birth"] = row.get("date_of_birth")
		if not person.get("age"):
			person["age"] = _age_on(row.get("date_of_birth"), arrival)
	if not person.get("signature") and row.get("signature"):
		person["signature"] = row.get("signature")


def _require_full_companion(person: dict) -> None:
	"""Full-details mode: each companion needs name, gender, date of birth,
	nationality and an address (their own, or the main guest's)."""
	missing = [k for k in ("gender", "date_of_birth", "nationality",
	                       "address_line", "city", "country")
	           if not person.get(k)]
	if missing:
		frappe.throw(_("Please fill in gender, date of birth, nationality and "
		               "address for each guest."))


def _require_full_guest(gender, born, nationality, address_line, city,
                        postcode, country) -> None:
	"""Full-details mode: the main guest fills the same fields."""
	if not (gender and born and nationality and address_line and city
	        and country):
		frappe.throw(_("Please fill in gender, date of birth, nationality and "
		               "address for each guest."))


def _clean_precheckin_occupants(res, rows, full: bool = False,
                                home: dict | None = None) -> list[dict]:
	"""Check every person the page sent, before anything is written. With
	full details on, each person may also bring gender, date of birth,
	address (or "same as the guest's": `home`), an ID photo and, for an
	adult, a signature. Photos are decoded and re-encoded here, so a bad
	one is refused before the guest's own details are saved."""
	from kamra.id_documents import _decode, _sanitise
	from kamra.kamra.doctype.guest.guest import validate_guest_name
	from kamra.localization import validate_id_type
	if isinstance(rows, str):
		rows = frappe.parse_json(rows) if rows.strip() else []
	if not isinstance(rows, list):
		frappe.throw(_("Invalid list of people."))
	limit = _others_allowed(res) if full else 20
	guest_name = (res.guest_name or "").strip().lower()
	out = []
	for o in rows:
		if not isinstance(o, dict):
			continue
		if full and (o.get("first_name") or o.get("last_name")):
			name = f"{_text(o.get('first_name'), 70)} {_text(o.get('last_name'), 70)}".strip()
		else:
			name = _text(o.get("full_name"), 140)
		if not name:
			continue
		# the short form still drops a companion listed under the main guest's
		# name; with full details on, father and son can share a name (#1056)
		if not full and name.lower() == guest_name:
			continue
		if len(out) >= limit:
			if not full:
				break
			frappe.throw(_("This booking is for {0} people. Please ask the hotel to "
			               "change the booking before adding more.").format(limit + 1))
		name = validate_guest_name(name)
		# a blank or 0 age is not given (a baby's age is entered as 1)
		age = cint(o.get("age")) or None
		if age is not None and not 0 < age <= 120:
			age = None
		id_type = _text(o.get("id_type"), 60)
		id_number = _text(o.get("id_number"), 40)
		if id_type and id_number:
			validate_id_type(res.property, id_type)
		else:
			id_type = id_number = ""
		# nationality is only ever what the guest typed (#1056): never the
		# property's own country
		p = {"row": o.get("row"), "full_name": name, "age": age,
		     "id_type": id_type, "id_number": id_number,
		     "nationality": _text(o.get("nationality"), 140)}
		if full:
			born = _birth_date(o.get("date_of_birth"))
			# with full details the date of birth is the age: a mistyped age
			# must not hide an adult's signature or drop their ID
			if born:
				p["age"] = _age_on(born, res.check_in_date)
			p.update(gender=_gender(o.get("gender")), date_of_birth=born,
			         signature=_signature(o.get("signature")),
			         **(dict(home or {}) if cint(o.get("same_address")) else _address(o)))
			if o.get("id_image"):
				p["id_image"] = _sanitise(_decode(o["id_image"]))
			# a desk-confirmed row keeps what is already filled: the page
			# asks only for the empty fields, and those still have to arrive
			_keep_desk_fields(p, _occupant_on_file(res, p.get("row"), name),
			                  res.check_in_date)
			# a desk-confirmed row stays as it is; every other named person
			# needs the same details as the main guest. ID number and photo
			# stay optional for companions.
			_require_full_companion(p)
		out.append(p)
	return out


_OCCUPANT_EXTRAS = ("gender", "nationality", "date_of_birth", "address_line",
                    "city", "postcode", "country")


def _apply_precheckin_occupants(res, people: list[dict]) -> None:
	"""Write the checked list onto the stay's register. The list is the
	guest's own: a row left out is removed, and a row sent back is edited
	in place. Only rows the desk has not confirmed can change; on a
	confirmed row the guest can only fill what is still empty.

	An age from this page is only what the guest says: it goes in
	guest_stated_age, never in `age`, because `age` decides who stays free
	and the price must not move on an unverified word. The desk confirms it
	at check-in. A child's ID is not kept unless the register needs it."""
	from kamra.localization import is_minor, minor_id_kept, pack_for

	def locked(row) -> bool:
		return bool(row.age or row.id_number or row.get("id_file"))

	doc = frappe.get_doc("Reservation", res.name)
	pack = pack_for(doc.property)
	by_row = {o.name: o for o in doc.get("occupants") or []}
	by_name = {(o.full_name or "").strip().lower(): o for o in doc.get("occupants") or []}
	kept, photos = set(), []
	for p in people:
		name = p["full_name"]
		row = by_row.get(p["row"])
		if row is None:
			cand = by_name.get(name.lower())
			# two people can share a name: do not reuse a row already taken
			if cand is not None and id(cand) not in kept:
				row = cand
		if row is None:
			row = doc.append("occupants", {"full_name": name, "from_precheckin": 1})
			by_name.setdefault(name.lower(), row)
		was_locked = locked(row)
		if not was_locked:
			row.full_name = name
		kept.add(id(row))
		if not row.age and p["age"] is not None:
			row.guest_stated_age = p["age"]
		for k in _OCCUPANT_EXTRAS:
			if p.get(k) and not (was_locked and row.get(k)):
				row.set(k, p[k])
		minor = is_minor(pack, row.age or p["age"])
		id_kept = not minor or minor_id_kept(pack, row.nationality)
		if id_kept and p["id_number"] and not row.id_number:
			row.id_type, row.id_number = p["id_type"], p["id_number"]
		# a child does not sign the registration card
		if p.get("signature") and not minor:
			row.signature = p["signature"]
		if id_kept and p.get("id_image") and not row.get("id_file"):
			photos.append((row, p["id_image"]))
	for row in list(doc.get("occupants") or []):
		if id(row) not in kept and not locked(row):
			doc.remove(row)
	doc.save(ignore_permissions=True)
	for row, content in photos:
		# as upload_occupant_id: private, on the stay, so checkout's
		# Verify & Discard finds it; owned by the agent, as precheckin_upload_id
		with act_as(GUEST_AGENT):
			f = frappe.get_doc({
				"doctype": "File",
				"file_name": f"occupant-id-{doc.name}-{row.idx}.jpg",
				"attached_to_doctype": "Reservation",
				"attached_to_name": doc.name,
				"is_private": 1,
				"content": content,
			}).insert(ignore_permissions=True)
		frappe.db.set_value("Stay Occupant", row.name, "id_file", f.file_url,
		                    update_modified=False)


def _merge_precheckin_occupants(res, rows, full: bool = False,
                                home: dict | None = None) -> None:
	"""The people staying with the guest, from the pre-check-in page."""
	_apply_precheckin_occupants(res, _clean_precheckin_occupants(res, rows, full, home))


def _save_id_image(guest: str, data_url: str,
                   field: str = "id_file") -> str | None:
	"""Store a guest document (ID or address proof) as a PRIVATE file
	attached to their profile (upload or camera capture). Replaces any
	earlier copy in the same slot; deleted at checkout under
	Verify & Discard. Goes through id_documents' decode + re-encode, so what
	lands on disk is a plain JPEG we wrote, without EXIF/GPS."""
	from kamra.id_documents import _decode, _sanitise

	content = _sanitise(_decode(data_url))
	if field == "id_file":
		from kamra.id_carry import keep_for_its_stay
		keep_for_its_stay(guest)
	# replace, never accumulate: one current ID document per guest
	for f in frappe.get_all("File", filters={
			"attached_to_doctype": "Guest", "attached_to_name": guest,
			"attached_to_field": field}, pluck="name"):
		frappe.delete_doc("File", f, force=True, ignore_permissions=True,
		                  delete_permanently=True)
	# owned by the agent, as in precheckin_upload_id: File.has_permission
	# short-circuits True for doc.owner
	with act_as(GUEST_AGENT):
		fdoc = frappe.get_doc({
			"doctype": "File",
			"file_name": f"{'address' if field == 'address_proof_file' else 'id'}-{guest}.jpg",
			"attached_to_doctype": "Guest",
			"attached_to_name": guest,
			"attached_to_field": field,
			"is_private": 1,
			"content": content,
		}).insert(ignore_permissions=True)
	return fdoc.file_url


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=20, seconds=3600)
def precheckin_submit(token: str, id_type: str, id_number: str,
                      email: str = "", nationality: str = "",
                      address_line: str = "", city: str = "",
                      eta: str = "", special_requests: str = "",
                      signature: str = "", consent: int = 0,
                      id_image: str = "", address_image: str = "",
                      occupants: str = "", gender: str = "",
                      date_of_birth: str = "", postcode: str = "",
                      country: str = "", foreign_details: str = ""):
	"""Retry a MariaDB snapshot conflict (1020), as create_booking does."""
	attempt = 0
	while True:
		attempt += 1
		try:
			return _precheckin_submit(
				token, id_type, id_number, email, nationality, address_line, city,
				eta, special_requests, signature, consent, id_image, address_image,
				occupants, gender, date_of_birth, postcode, country, foreign_details)
		except frappe.QueryDeadlockError:
			frappe.db.rollback()
			if attempt == 6:
				raise
			import time
			time.sleep(0.05 * attempt)


def _precheckin_submit(token: str, id_type: str, id_number: str,
                      email: str = "", nationality: str = "",
                      address_line: str = "", city: str = "",
                      eta: str = "", special_requests: str = "",
                      signature: str = "", consent: int = 0,
                      id_image: str = "", address_image: str = "",
                      occupants: str = "", gender: str = "",
                      date_of_birth: str = "", postcode: str = "",
                      country: str = "", foreign_details: str = ""):
	"""Guest completes pre-arrival check-in and signs the registration card
	(PRD FR-20 - details + declaration + e-signature; the signed card becomes
	the paperless GRC the desk views at arrival). The guest can attach a
	photo of their ID - camera capture or upload - stored privately."""
	if not id_type or not id_number.strip():
		frappe.throw("ID type and number are required.")
	from kamra.id_documents import ACTIVE_STATUSES
	res = _res_by_token(token)
	if res.status not in ACTIVE_STATUSES:
		frappe.throw("This booking is no longer active.")
	owns = _link_owns_profile(res)
	# the Guest profile is shared by all their stays: identity the desk
	# verified on any current stay stays locked, not only on this one
	if res.precheckin_status == "Verified" or (owns and frappe.db.exists("Reservation", {
			"guest": res.guest, "precheckin_status": "Verified",
			"status": ("in", ACTIVE_STATUSES)})):
		frappe.throw("Check-in details were already verified by the desk.")
	if not owns or id_type != frappe.db.get_value("Guest", res.guest, "id_type"):
		from kamra.localization import validate_id_type
		validate_id_type(res.property, id_type)

	# a signed card requires the declaration to be accepted
	signature = _signature(signature)
	signed = bool(signature)
	if signed and not cint(consent):
		frappe.throw("Please accept the registration declaration to sign.")
	nationality, address_line, city = (_text(nationality, 140), _text(address_line, 140),
	                                   _text(city, 140))
	email, eta = _text(email, 140), _text(eta, 40)
	if email:
		frappe.utils.validate_email_address(email, throw=True)
	# the extra details are read only when the property asks for them (#1056);
	# everything is checked before anything is written
	full = _full_details(res.property)
	extra = {}
	if full:
		born = _birth_date(date_of_birth)
		gender, postcode, country = _gender(gender), _text(postcode, 20), _text(country, 100)
		_require_full_guest(gender, born, nationality, address_line, city, postcode, country)
		extra = {k: v for k, v in {
			"gender": gender,
			"date_of_birth": str(born) if born else "",
			"postcode": postcode, "country": country,
		}.items() if v}
	home = {"address_line": address_line, "city": city,
	        "postcode": extra.get("postcode", ""), "country": extra.get("country", "")}
	people = _clean_precheckin_occupants(res, occupants, full, home) if occupants else None
	from kamra import foreign_guests
	visa, travel = foreign_guests.read_online(res.property, nationality, foreign_details)

	if owns:
		id_file = _save_id_image(res.guest, id_image) if id_image else None
		addr_file = (_save_id_image(res.guest, address_image,
		                            "address_proof_file")
		             if address_image else None)
		frappe.db.set_value("Guest", res.guest, {
			"id_type": id_type,
			"id_number": id_number.strip(),
			"email": email or None,
			"nationality": nationality or None,
			"address_line": address_line or None,
			"city": city or None,
			**({"id_file": id_file} if id_file else {}),
			**({"address_proof_file": addr_file} if addr_file else {}),
			**extra, **visa,
		})
	else:
		# a stay booked on a matched profile: what is typed here stays on
		# this stay for the desk to check at arrival, and the profile (its
		# ID, address, files and email) is not touched
		frappe.db.set_value("Reservation", res.name, "precheckin_details", frappe.as_json({
			"id_type": id_type,
			"id_number": id_number.strip()[:40],
			"nationality": (nationality or "")[:140] or None,
			"address_line": (address_line or "")[:500] or None,
			"city": (city or "")[:140] or None,
			**extra, **visa,
		}, indent=None))
		if id_image:
			# the stay's own scan slot, as precheckin_upload_id
			from kamra.id_documents import store_id_document
			with act_as(GUEST_AGENT):
				store_id_document(res, id_image, source="Guest")
		# ponytail: an address proof photo has no stay slot; the desk takes it at arrival
	frappe.db.set_value("Reservation", res.name, {
		"precheckin_status": "Submitted",
		"precheckin_on": frappe.utils.now_datetime(),
		"eta": eta or None,
		"special_requests": special_requests or res.special_requests,
		"precheckin_signature": signature if signed else None,
		"precheckin_consent": 1 if int(consent or 0) else 0,
	})
	if people is not None:
		_apply_precheckin_occupants(res, people)
	if travel:
		from kamra.localization import foreign_guest_form, pack_for
		foreign_guests.store(res, foreign_guest_form(pack_for(res.property)), travel)

	from kamra.savings import log_action
	log_action(
		action_type="self_checkin",
		reference_doctype="Reservation",
		reference_name=res.name,
		property=res.property,
		minutes_saved=8,
		rationale="Guest completed pre-arrival check-in online",
		agent_name="Self Check-in",
		channel="API",
	)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return {"ok": True, "reservation": res.name}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=10, seconds=3600)
def precheckin_upload_id(token: str, data: str):
	"""The guest photographs their ID during pre-arrival check-in.

	Deliberately NOT Frappe's upload_file. That endpoint would need the
	site-wide `allow_guests_to_upload_files` setting, which opens
	unauthenticated upload to the whole site; on its guest branch it sets
	ignore_permissions and never sees a token, so it cannot tell whether this
	guest owns this booking; and it takes is_private from the client - i.e.
	it trusts the browser to protect an Aadhaar scan. Here the token is the
	gate, the rate limit is real, and privacy is not negotiable.

	Optional by design: nothing downstream requires a document. A guest with
	a cracked camera or a bad lobby connection must still be able to
	pre-register, so the submit gate never mentions this.
	"""
	from kamra.id_documents import store_id_document

	res = _res_by_token(token)
	if res.precheckin_status == "Verified":
		frappe.throw("The desk has already verified your check-in details.")

	with act_as(GUEST_AGENT):
		# owning the File as the agent matters: File.has_permission short-
		# circuits True for doc.owner, so a human owner would hand that
		# person a way in that skips the booking's own permission check
		store_id_document(res, data, source="Guest")

	from kamra.savings import log_action
	log_action(
		action_type="id_document_upload",
		reference_doctype="Reservation",
		reference_name=res.name,
		property=res.property,
		minutes_saved=3,
		rationale="Guest uploaded their ID photo at self check-in",
		agent_name="Self Check-in",
		channel="API",
	)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return {"ok": True}


# The governed writer: guest-initiated actions are always written as this user
# so a guest can never post directly.
GUEST_AGENT = AGENT_EMAIL


@frappe.whitelist(allow_guest=True)
def laundry_info(token: str):
	"""Laundry price list + stay context for the in-stay guest page.
	Read-only — the guest sees what things cost, never a folio."""
	res = _res_by_token(token)
	if res.status != "Checked In":
		frappe.throw("Laundry pickup is available once you're checked in.")
	guest = frappe.get_doc("Guest", res.guest)
	rates = frappe.get_all(
		"Laundry Rate",
		filters={"property": res.property, "disabled": 0},
		fields=["item_name", "service_type", "rate", "express_rate"],
		order_by="item_name asc, service_type asc",
	)
	from kamra.laundry import express_multiplier
	for r in rates:
		r["express_rate"] = r["express_rate"] or round(
			(r["rate"] or 0) * express_multiplier(res.property), 0)
	# is there already an open pickup for this room? (so the page can say so)
	pending = frappe.db.exists(
		"Laundry Order",
		{"room": res.room, "status": ["in", ["Requested", "Collected",
		                                     "In Process", "Ready"]]})
	return {
		"reservation": res.name,
		"room": res.room,
		"room_no": (res.room or "").split("-")[-1],
		"guest_name": guest.full_name,
		"property": res.property,
		"rates": rates,
		"has_open_order": bool(pending),
	}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=10, seconds=3600)
def request_guest_laundry(token: str, notes: str = "", express: int = 0):
	"""In-house guest asks housekeeping to pick their laundry up. Written on
	the guest's behalf by the governed agent — the guest never touches pricing
	or the folio; staff count and price the bag at the door (status
	'Requested', exactly where a staff-logged pickup lands)."""
	res = _res_by_token(token)
	if res.status != "Checked In":
		frappe.throw("Laundry pickup is available once you're checked in.")
	# don't stack duplicate open requests for the same room
	existing = frappe.db.exists(
		"Laundry Order", {"room": res.room, "status": "Requested"})
	if existing:
		return {"ok": True, "order": existing, "already": True}

	with act_as(GUEST_AGENT):
		doc = frappe.get_doc({
			"doctype": "Laundry Order",
			"property": res.property,
			"room": res.room,
			"reservation": res.name,
			"status": "Requested",
			"express": 1 if int(express or 0) else 0,
			"notes": (notes or "").strip()[:200] or None,
		})
		doc.insert()

	from kamra.savings import log_action
	log_action(
		action_type="guest_laundry_request",
		reference_doctype="Laundry Order",
		reference_name=doc.name,
		property=res.property,
		rationale=f"Guest requested laundry pickup for {res.room}",
		agent_name="Guest Self-Service",
		channel="API",
	)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return {"ok": True, "order": doc.name}


# --- Guest self-service on the same check-in link: bill, pay, add-ons, requests.
# The link's token is the only key and opens one booking. It stops working
# when the stay ends (checked out, cancelled, no-show) and is replaced when
# the desk changes the booking's guest.

# what a guest may ask for: key -> (ticket subject, ticket category)
GUEST_REQUESTS = {
	"pillow": ("Extra pillow", "Housekeeping"),
	"towels": ("Fresh towels", "Housekeeping"),
	"cleaning": ("Room cleaning", "Housekeeping"),
	"late_checkout": ("Late check-out", "Front Desk"),
	"other": ("Guest request", "Front Desk"),
}


def _live_stay(token: str):
	res = _res_by_token(token)
	if res.status not in ("Confirmed", "Checked In"):
		frappe.throw(_("This booking is no longer active."))
	return res


def _guest_bill(res) -> dict:
	"""What the guest has paid and has left to pay. When a company or a group
	pays the stay, only the guest's own bill is theirs to see and pay."""
	from kamra.ledger import calc_digits
	from kamra.checkin import _billing
	with act_as(GUEST_AGENT):
		b = _billing(res)
	due = flt(b["balance_due"])
	if b["payer"] not in ("Guest", "OTA, guest pays here"):
		due = flt(frappe.db.get_value(
			"Folio", {"reservation": res.name, "folio_type": "Guest"}, "balance"))
	return {"paid": flt(b["advance_paid"]), "balance_due": max(0.0, flt(due, calc_digits(res.property)))}


def _can_pay_online(property: str) -> bool:
	from kamra import localization as loc
	return bool(loc.payment_gateways(loc.pack_for(property))
	            and frappe.db.exists("Payment Gateway Settings",
	                                 {"property": property, "enabled": 1}))


def _public_addons(property: str) -> list[dict]:
	"""The property's add-on catalogue, as the booking page shows it."""
	return frappe.get_all(
		"Experience",
		filters={"property": property, "disabled": 0, "show_on_booking_page": 1},
		fields=["name", "experience_name", "category", "price", "gst_rate",
		        "duration", "description", "image_url"],
		order_by="category asc, experience_name asc")


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=120, seconds=3600)
def guest_stay_info(token: str):
	"""The guest's bill, the add-ons they can buy and the requests they sent,
	for the self-service part of the check-in page."""
	res = _live_stay(token)
	bill = _guest_bill(res)
	return {
		"reservation": res.name,
		"in_house": res.status == "Checked In",
		**bill,
		"can_pay": _can_pay_online(res.property) and bill["balance_due"] > 0,
		"addons": _public_addons(res.property),
		# experiences that run at set times; one with no sessions stays a plain add-on
		"sessions": public_sessions(res.property),
		"booked_sessions": frappe.get_all(
			"Experience Booking", filters={"reservation": res.name, "status": ["in", ["Pending", "Confirmed", "Checked In"]]},
			fields=["name", "experience_name", "starts_at", "adults", "children", "status"],
			order_by="starts_at asc"),
		"booked_addons": [{"description": a.description, "qty": a.qty,
		                   "amount": flt(a.amount)} for a in res.get("addons") or []],
		"request_kinds": list(GUEST_REQUESTS),
		"requests": frappe.get_all(
			"Service Ticket", filters={"reservation": res.name, "source": "QR"},
			fields=["subject", "status", "creation"], order_by="creation desc",
			limit=20),
	}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=10, seconds=3600)
def guest_pay(token: str, amount: float = 0):
	"""A gateway payment link for the balance, or a part of it. The money
	posts to the folio when the gateway reports it paid (the payment-link
	webhook), never on the page's word."""
	from kamra.ledger import calc_digits
	from kamra.folio import open_folio
	from kamra.payments import create_payment_link
	res = _live_stay(token)
	due = _guest_bill(res)["balance_due"]
	amount = flt(amount, calc_digits(res.property)) or due
	if due <= 0:
		frappe.throw(_("Nothing is due on your bill."))
	if amount <= 0 or amount > due:
		frappe.throw(_("Enter an amount up to what is due."))
	if not _can_pay_online(res.property):
		frappe.throw(_("Online payment is not set up for this hotel."))
	with act_as(GUEST_AGENT):
		link = create_payment_link(open_folio(res), amount=amount, purpose="Stay bill")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return {"url": link["url"], "amount": link["amount"], "currency": link["currency"]}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=20, seconds=3600)
def guest_add_addon(token: str, experience: str, qty: int = 1):
	"""The guest buys an add-on from the catalogue. Priced from the catalogue
	like an add-on chosen at booking, kept on the booking and posted to the
	bill with its tax."""
	from kamra.folio import addon_row, open_folio
	res = _live_stay(token)
	if experience not in {a.name for a in _public_addons(res.property)}:
		frappe.throw(_("This add-on is not available."))
	qty = min(max(cint(qty), 1), 20)
	with act_as(GUEST_AGENT):
		row = res.append("addons", addon_row(res.property, experience, qty))
		row.db_insert()
		open_folio(res)  # posts the add-on (and any other not yet posted)
	from kamra.savings import log_action
	log_action(
		action_type="guest_addon",
		reference_doctype="Reservation",
		reference_name=res.name,
		property=res.property,
		minutes_saved=3,
		rationale=f"Guest added {qty} x {row.description} from their stay link",
		agent_name="Guest Self-Service",
		channel="API",
	)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return {"ok": True, **_guest_bill(res)}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=20, seconds=3600)
def guest_book_session(token: str, session: str, adults: int = 1, children: int = 0):
	"""The guest books places on an experience session from their stay link.
	It is charged to their bill when they turn up, like the desk's booking."""
	from kamra.experiences import book_session
	res = _live_stay(token)
	if session not in {s["name"] for s in public_sessions(res.property)}:
		frappe.throw(_("This session is not available."))
	with act_as(GUEST_AGENT):
		doc = book_session(session, min(max(cint(adults), 0), 20), min(max(cint(children), 0), 20),
		                   reservation=res.name, source="Guest link")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return {"ok": True, "booking": doc.name, "amount": flt(doc.amount)}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=10, seconds=3600)
def guest_request(token: str, kind: str, note: str = ""):
	"""The guest asks for something. It becomes a service ticket on the
	Requests board, like one the desk logs."""
	from kamra.api import create_ticket
	res = _live_stay(token)
	if kind not in GUEST_REQUESTS:
		frappe.throw(_("Choose what you need."))
	note = (note or "").strip()[:500]
	if kind == "other" and not note:
		frappe.throw(_("Tell us what you need."))
	subject, category = GUEST_REQUESTS[kind]
	with act_as(GUEST_AGENT):
		# ponytail: "QR" is the ticket source for guest self-service today;
		# a separate "Guest link" source needs a schema change
		out = create_ticket(res.property, f"{subject} ({res.guest_name})", category,
		                    room=res.room, reservation=res.name, guest=res.guest,
		                    description=note or None, source="QR")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return {"ok": True, "ticket": out["ticket"]}


TOO_MANY_GUESTS = "The property cannot accommodate the number of people requested."


def _throw_for_room(room_index: int, msg: str):
	"""Refuse a multi-room request naming which room failed.

	`room_index` is 0-based (matches the `rooms[]` payload / frontend tabs).
	The human message is prefixed with a 1-based "Room N:" for text matchers;
	`room_index` is also attached on the last `_server_messages` entry so the
	client can mark the right room without scraping the string.
	"""
	labeled = _("Room {0}: {1}").format(room_index + 1, msg)
	try:
		frappe.throw(labeled)
	except Exception:
		_annotate_last_message(room_index=room_index)
		raise


def _annotate_last_message(room_index: int | None = None, **extra):
	"""Merge keys onto the most recent frappe message_log entry, if any.

	When `room_index` is set, also prefix the message with a 1-based
	"Room N:" so text-based UI matchers keep working.
	"""
	log = getattr(frappe.local, "message_log", None) or []
	if not log:
		return
	try:
		entry = log[-1]
		data = frappe.parse_json(entry) if isinstance(entry, str) else dict(entry)
		if room_index is not None:
			extra = {**extra, "room_index": room_index}
			msg = str(data.get("message") or "")
			prefix = _("Room {0}:").format(room_index + 1)
			if msg and prefix not in msg and f"Room {room_index + 1}:" not in msg:
				data["message"] = f"{prefix} {msg}"
		data.update(extra)
		log[-1] = frappe.as_json(data) if isinstance(entry, str) else data
	except Exception:
		# annotating is a nicety: the refusal being raised must reach the guest
		# as it is, so an odd message shape is left alone
		pass


def _child_ages(child_ages) -> list[int] | None:
	"""Ages from the request - a list, a JSON list or "3,8,13". None when the
	caller sent only a children count."""
	if child_ages in (None, "", []):
		return None
	if isinstance(child_ages, str):
		raw = child_ages.strip()
		child_ages = frappe.parse_json(raw) if raw.startswith("[") else raw.split(",")
	ages = []
	for a in child_ages:
		if str(a).strip() == "":
			continue
		age = cint(a)
		if age < 0 or age > 17:
			frappe.throw("Child ages must be between 0 and 17.")
		ages.append(age)
	return ages


def _party(rt_doc, adults, children, ages) -> tuple[int, int, int]:
	"""(adults, children, infants) for this room type: with ages, its own age
	bands decide; with only a count, every child is a child."""
	from kamra.pricing import party_by_age

	if cint(adults) < 1:
		frappe.throw("At least one adult is required.")
	if cint(children) < 0:
		frappe.throw("The number of children cannot be negative.")
	if ages is None:
		return cint(adults), cint(children), 0
	return party_by_age(rt_doc, cint(adults), ages)


def _over_capacity_note(above: int) -> str:
	return (f"{above} guest{'s' if above != 1 else ''} above what it sleeps: "
	        "possible only if the group is happy to share beds. The property "
	        "confirms the arrangement and the price for them.")


def _advance_terms(prop, total: float, rules: dict | None = None) -> tuple[float, str]:
	"""What the guest pays online now, and a human label - computed from the
	property's CURRENT booking-payment policy. Snapshotted onto the booking so
	a later policy change never re-bills an existing guest. A season marked
	full payment (holidays, December) takes the whole amount whatever the
	usual advance; a season with its own advance % (25, 50) asks that % for
	these dates. `rules` is the quote's stay_rules."""
	rules = rules or {}
	mode = prop.get("booking_payment_mode") or "Pay at hotel"
	total = float(total or 0)
	sym = _public_locale(prop.name).get("currency_symbol", "") if prop.get("name") else ""
	season_pct = float(rules.get("advance_percent") or 0)
	if rules.get("full_payment") and mode != "Pay at hotel":
		return total, f"Full payment ({sym}{total:,.0f}) on booking for these dates"
	if mode == "Advance percent" or (season_pct and mode != "Pay at hotel"):
		pct = season_pct or float(prop.get("advance_percent") or 0)
		from kamra.pricing import advance_amount
		due = advance_amount(prop.get("name"), total, pct)
		return due, f"{pct:g}% advance ({sym}{due:,.0f}) now, rest at the hotel"
	if mode == "Registration fee":
		due = min(float(prop.get("registration_fee") or 0), total)
		return due, f"{sym}{due:,.0f} registration fee now, rest at the hotel"
	if mode == "Full online":
		return total, "Full amount paid online"
	return 0.0, "Pay at the hotel"


def _payment_split(prop, total: float, rules: dict | None = None) -> dict:
	"""Server-computed split the booking page shows: what is due now and
	what is left to pay at the hotel. The browser never derives these."""
	from kamra.pricing import advance_amount
	total = float(total or 0)
	due, policy = _advance_terms(prop, total, rules)
	return {
		"advance_due": due,
		"balance_at_hotel": advance_amount(prop.get("name"), max(0.0, total - due)),
		"payment_policy": policy,
	}


_TAG = re.compile(r"[^A-Za-z0-9_.\-]+")


def clean_source_tag(property: str, tag: str | None) -> str | None:
	"""A booking link's tag as stored: letters, digits, _ . - only, at most
	60 characters; None when booking links are off at the property."""
	from kamra.settings import get_setting
	tag = _TAG.sub("-", (tag or "").strip()).strip("-")[:60]
	if not tag or not cint(get_setting(property, "booking_links")):
		return None
	return tag


def _book_single_stay(property: str, room_type: str, check_in_date: str,
                      check_out_date: str, guest_name: str, phone: str,
                      email: str = "", adults: int = 2, children: int = 0,
                      meal_plan: str = "", special_requests: str = "",
                      safe_addons=None, voucher_code: str = "",
                      idempotency_key: str = "", pets: int = 0,
                      child_ages=None, marketing_consent: int = 0,
                      source_tag: str = "", prop=None, commit: bool = True,
                      voucher_cap: float = 0):
	from kamra.pricing import capacity_overflow
	if not prop:
		prop = _public_property(frappe.get_cached_doc("Property", property))
	rtd = frappe.get_cached_doc("Room Type", room_type)
	adults, children, infants = _party(rtd, adults, children, _child_ages(child_ages))
	above, beds = capacity_overflow(rtd, adults, children)
	if above > beds:
		frappe.throw(TOO_MANY_GUESTS)

	from kamra.api import create_booking
	from kamra.pricing import advance_amount
	from kamra.pricing import quote as price_quote
	from kamra.reservation_state import resolve_instant_status

	mode = getattr(prop, "booking_mode", None) or "Instant"
	hold_minutes = cint(getattr(prop, "hold_minutes", None) or 120)
	key = (idempotency_key or "").strip() or None

	# Peek at payment terms before insert so Instant can choose status.
	q = price_quote(
		property, room_type, check_in_date, check_out_date,
		int(adults), int(children), meal_plan or None,
		voucher_code=voucher_code or None, voucher_cap=voucher_cap,
		pets=int(pets or 0),
	)
	stay_rules = q.get("stay_rules") or {}
	advance_due, policy = _advance_terms(
		prop, float(q["amount_after_tax"] or 0), stay_rules)

	status = None
	hold_expires_on = None
	assign_room = 1
	if mode == "Request to Book" or above:
		status = "Requested"
		assign_room = 0
	else:
		status, hold_expires_on = resolve_instant_status(
			advance_due=advance_due, hold_minutes=hold_minutes,
		)

	with act_as(GUEST_AGENT):
		# the agent may see every guest profile, the anonymous caller may not:
		# a blacklisted number gets the hidden refusal (validate_blacklist)
		frappe.flags.kamra_public_booking = True
		started = frappe.utils.now_datetime()  # creation keeps microseconds
		frappe.flags.kamra_voucher_cap = voucher_cap
		try:
			result = create_booking(
				property=property,
				room_type=room_type,
				check_in_date=check_in_date,
				check_out_date=check_out_date,
				guest_name=guest_name,
				phone=phone,
				adults=adults,
				# infants are on the booking but free and take no bed
				children=children + infants,
				stay_details={"infants": infants} if infants else None,
				over_capacity_guests=above,
				over_capacity_reason=(
					f"Booked online for {above} above capacity - the property "
					"confirms the sleeping arrangement and price") if above else None,
				pets=int(pets or 0),
				meal_plan=meal_plan or None,
				voucher_code=voucher_code or None,
				source="Website",
				addons=safe_addons or None,
				assign_room=assign_room,
				status=status,
				idempotency_key=key,
				hold_expires_on=str(hold_expires_on) if hold_expires_on else None,
			)
		finally:
			frappe.flags.kamra_public_booking = False
			frappe.flags.kamra_voucher_cap = None
		# snapshot the advance owed from the policy in force RIGHT NOW, so a
		# later change to the property's payment config never re-bills this guest
		total = float(result["amount_after_tax"] or 0)
		# Recompute against the saved total (voucher / engine may differ).
		advance_due, policy = _advance_terms(prop, total, stay_rules)
		updates = {
			"advance_due": advance_due,
			"payment_policy": policy,
			"is_pay_at_hotel": 1 if advance_due < total else 0,
		}
		if special_requests:
			updates["special_requests"] = special_requests
		tag = clean_source_tag(property, source_tag)
		if tag:
			updates["source_tag"] = tag
		# Instant + pay-at-hotel: if pre-insert peek overestimated advance,
		# promote Pending Payment → Confirmed.
		if (
			mode == "Instant"
			and not result.get("idempotent_replay")
			and result.get("status") == "Pending Payment"
			and advance_due <= 0
		):
			frappe.flags.kamra_status_transition = True
			try:
				updates["status"] = "Confirmed"
				updates["hold_expires_on"] = None
			finally:
				frappe.flags.kamra_status_transition = False
		frappe.db.set_value("Reservation", result["reservation"], updates)
		# a profile reused on phone + name is not proof of identity: never
		# write an email onto it or record consent on that person's behalf.
		# Filling a blank email would send that person's next stays, and
		# their check-in links, to whoever typed a matching name and number.
		guest_email, created = frappe.db.get_value(
			"Guest", result["guest"], ["email", "creation"])
		new_guest = created >= started
		if email and new_guest:
			frappe.db.set_value("Guest", result["guest"], "email", email)
		elif email and not guest_email:
			# this stay's own messages still reach the address typed for it
			# (kamra.guest_messages.recipients), and only this stay's
			frappe.db.set_value("Reservation", result["reservation"], "booked_by_email", email)
		if cint(marketing_consent) and new_guest:
			# the guest ticked the (unticked by default) offers box
			from kamra.privacy import set_marketing_consent
			set_marketing_consent(result["guest"], 1, "Booking Page", property)
		if commit:
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional

	final_status = frappe.db.get_value(
		"Reservation", result["reservation"], "status")
	return {
		"reservation": result["reservation"],
		"amount_after_tax": result["amount_after_tax"],
		"advance_due": advance_due,
		"balance_at_hotel": advance_amount(
			property, max(0.0, float(result["amount_after_tax"] or 0) - advance_due)),
		"payment_policy": policy,
		"pay_at_hotel": advance_due <= 0,
		"status": final_status,
		"needs_confirmation": bool(above),
		"confirmation_reason": _over_capacity_note(above) if above else None,
		"is_holiday": bool(q.get("is_holiday")),
		"idempotent_replay": int(result.get("idempotent_replay") or 0),
		"cleaning_fee": float(
			frappe.db.get_value("Property", property, "cleaning_fee") or 0
		),
		"security_deposit_amount": float(
			frappe.db.get_value("Property", property, "security_deposit_amount") or 0
		),
	}


BOOK_CALLS_PER_HOUR = 10


def _api_key_partner(property: str | None) -> bool:
	"""The caller is a partner's server using an API key (Authorization
	header, a System User with access to `property`) and the property has
	"No hourly booking limit for API key partners" on. Such a partner posts
	every guest's booking from one IP, so the per-IP limits would stop a busy
	hotel. Browser sessions and guests never qualify."""
	from kamra.authz import restricted_properties
	from kamra.settings import get_setting

	user = frappe.session.user
	if not property or user in ("", "Guest"):
		return False
	# no request bound (scheduler, console, tests): not an HTTP partner call
	if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
		return False
	if frappe.get_cached_value("User", user, "user_type") != "System User":
		return False
	allowed = restricted_properties(user)
	if allowed is not None and property not in allowed:
		return False
	return bool(cint(get_setting(property, "api_key_skips_booking_limit")))


def _book_call_limit() -> int:
	"""Calls per hour per IP for book(): unlimited in practice for an API key
	partner the property allows, else BOOK_CALLS_PER_HOUR."""
	if _api_key_partner(frappe.form_dict.get("property")):
		return 1_000_000
	return BOOK_CALLS_PER_HOUR


def _check_booking_room_rate_limit(num_rooms: int = 1, property: str | None = None):
	"""Abuse limit: count total rooms held per IP per hour, rejecting > 10.
	An API key partner the property allows is not counted."""
	if _api_key_partner(property):
		return
	ip = getattr(frappe.local, "request_ip", None) or "127.0.0.1"
	key = f"kamra:rate_limit:book_rooms:{ip}"
	cache = frappe.cache()
	counter = cache.make_key(key)
	# SET NX + INCRBY: parallel requests cannot all read the same old count
	cache.set(counter, 0, ex=3600, nx=True)
	if cache.incrby(counter, num_rooms) > 10:
		cache.decrby(counter, num_rooms)
		frappe.throw(
			_("Booking limit exceeded (maximum 10 rooms per hour). Please try again later."),
			frappe.TooManyRequestsError,
		)


def _public_replay(property, key, check_in_date, check_out_date, guest_name,
                   phone, rooms, room_type) -> dict | None:
	"""What book() answers when this key has already booked: the same stays,
	nothing new. None when the key is unused. A key used for another stay or
	guest, or another number of rooms, is refused."""
	from kamra.api import _assert_key_matches
	from kamra.booking_refs import resolve_room_type
	from kamra.pricing import advance_amount, stay_season_rules

	# the keys book() writes: the caller's own for one room, key-N for several
	keys = [f"{key}-{i}" for i in range(10)] if rooms else [key]
	found = frappe.get_all(
		"Reservation",
		filters={"property": property, "idempotency_key": ("in", keys)},
		fields=["name", "idempotency_key", "group_booking", "payment_policy",
		        "status", "amount_after_tax", "advance_due",
		        "over_capacity_guests", "room_type", "check_in_date",
		        "check_out_date"])
	if not found:
		return None
	found.sort(key=lambda r: keys.index(r.idempotency_key))
	if rooms and len(found) != len(rooms):
		frappe.throw(_("This booking was already made with a different number of rooms."))
	for r in found:
		wanted = (rooms[keys.index(r.idempotency_key)]["room_type"]
		          if rooms else resolve_room_type(property, room_type, allow_disabled=True))
		_assert_key_matches(
			r.name, r.idempotency_key, wanted, check_in_date, check_out_date,
			guest=None, guest_name=guest_name, phone=phone)

	total = sum(flt(r.amount_after_tax) for r in found)
	due = sum(flt(r.advance_due) for r in found)
	above = [cint(r.over_capacity_guests) for r in found if cint(r.over_capacity_guests) > 0]
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	out = {
		"reservation": found[0].name,
		"amount_after_tax": round(total, digits),
		"advance_due": round(due, digits),
		"balance_at_hotel": advance_amount(property, max(0.0, total - due)),
		"payment_policy": found[0].payment_policy,
		"pay_at_hotel": due <= 0,
		"status": next((r.status for r in found if r.status != "Confirmed"), "Confirmed"),
		"needs_confirmation": bool(above),
		"confirmation_reason": _over_capacity_note(above[0]) if above else None,
		"is_holiday": any(
			stay_season_rules(property, r.check_in_date, r.check_out_date,
			                  r.room_type).get("is_holiday") for r in found),
		"idempotent_replay": 1,
		"cleaning_fee": float(
			frappe.db.get_value("Property", property, "cleaning_fee") or 0
		),
		"security_deposit_amount": float(
			frappe.db.get_value("Property", property, "security_deposit_amount") or 0
		),
	}
	if rooms:
		out["reservations"] = [r.name for r in found]
		out["group_booking"] = found[0].group_booking
	return out


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=_book_call_limit, seconds=3600)
def book(property: str, room_type: str = "", check_in_date: str = "",
         check_out_date: str = "", guest_name: str = "", phone: str = "",
         email: str = "", adults: int = 2, children: int = 0,
         meal_plan: str = "", special_requests: str = "", addons=None,
         voucher_code: str = "", idempotency_key: str = "", pets: int = 0,
         child_ages=None, marketing_consent: int = 0, source_tag: str = "",
         rooms=None, bot_check_token: str = ""):
	"""Create a Website booking. `source_tag` is the src / utm_source tag of
	the booking link the guest came in on, kept on the reservation when the
	property has booking links on (#560). An existing guest profile is reused when
	both the phone and the full name match; staff verify at check-in.
	The advance owed is computed from the property's
	current payment policy and snapshotted onto the booking.

	Instant mode (default): Confirmed when nothing is due now, else
	Pending Payment with a hold window. Request to Book: Requested (no
	inventory) until the host approves. A party above what the room sleeps,
	within the extra guests it allows, is also Requested: the host confirms
	the sleeping arrangement and agrees the price for them.

	`rooms` ([{room_type, adults, children, meal_plan, child_ages}, ...])
	supports booking multiple rooms in a single checkout transaction."""
	if not guest_name.strip() or not phone.strip():
		frappe.throw("Name and phone are required.")

	prop = _public_property(frappe.get_cached_doc("Property", property))
	if isinstance(addons, str):
		addons = frappe.parse_json(addons)
	public_ids = set(frappe.get_all(
		"Experience",
		filters={"property": property, "disabled": 0, "show_on_booking_page": 1},
		pluck="name",
	))
	safe_addons = [
		{"experience": a["experience"], "qty": max(1, int(a.get("qty") or 1))}
		for a in (addons or [])
		if a.get("experience") in public_ids
	]

	from kamra.pricing import capacity_overflow
	parsed_rooms = None
	if rooms:
		if isinstance(rooms, str):
			try:
				parsed_rooms = frappe.parse_json(rooms)
			except Exception:
				frappe.throw(_("Invalid rooms format."))
		elif isinstance(rooms, list):
			parsed_rooms = rooms
		else:
			frappe.throw(_("Rooms must be a list of room configurations."))

		if not parsed_rooms:
			frappe.throw(_("At least 1 room is required."))
		if len(parsed_rooms) > 10:
			frappe.throw(_("Cannot book more than 10 rooms in a single transaction."))

		for idx, rm in enumerate(parsed_rooms):
			if not isinstance(rm, dict):
				_throw_for_room(idx, _("Each room must be an object."))
			rt = rm.get("room_type")
			if not rt:
				_throw_for_room(idx, _("Each room must specify a room_type."))
			r_a = cint(rm.get("adults", 0))
			r_c = cint(rm.get("children", 0))
			if r_a < 1:
				_throw_for_room(idx, _("Each room must have at least 1 adult."))
			if r_c < 0:
				_throw_for_room(idx, _("Children count cannot be negative."))
			rtd = frappe.get_cached_doc("Room Type", rt)
			a, c, infants = _party(rtd, r_a, r_c, _child_ages(rm.get("child_ages")))
			above, beds = capacity_overflow(rtd, a, c)
			if above > beds:
				_throw_for_room(idx, TOO_MANY_GUESTS)

		if len(parsed_rooms) == 1:
			room_type = parsed_rooms[0]["room_type"]
			adults = cint(parsed_rooms[0].get("adults", 1))
			children = cint(parsed_rooms[0].get("children", 0))
			meal_plan = parsed_rooms[0].get("meal_plan") or meal_plan
			child_ages = parsed_rooms[0].get("child_ages")
			parsed_rooms = None

	idempotency_key = (idempotency_key or "").strip()[:130]
	# A guest must pass the property's bot check before a reservation exists.
	# Staff and API-key callers skip it, and so does the replay of a booking
	# already saved (its token is spent). Asked before the inventory lock:
	# the answer comes from another server.
	from kamra.bot_check import require_public_booking
	seen = bool(idempotency_key and frappe.db.exists("Reservation", {
		"property": property, "idempotency_key": ("in", [idempotency_key, f"{idempotency_key}-0"])}))
	if not seen:
		require_public_booking(property, bot_check_token)
	if idempotency_key or parsed_rooms:
		# One booking decision at a time for this property, taken before any
		# read of what is already booked: a double submit waits here, then
		# sees the first request's rooms and replays them. The commit (nothing
		# is written yet) drops the older read snapshot.
		from kamra.kamra.doctype.reservation.reservation import (
			lock_property_for_inventory,
		)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- ends the read snapshot before the inventory lock; nothing has been written
		lock_property_for_inventory(property)
	if idempotency_key:
		replay = _public_replay(
			property, idempotency_key, check_in_date, check_out_date,
			guest_name, phone, parsed_rooms, room_type)
		if replay:
			return replay

	if seen:  # the key was used, but not for this booking
		require_public_booking(property, bot_check_token)

	if parsed_rooms and len(parsed_rooms) > 1:
		_check_booking_room_rate_limit(len(parsed_rooms), property)

		from kamra.api import _available_rooms_raw, _block_hold
		from kamra.siu.availability import has_active_sius, sellable_count

		req_by_rt = {}
		for rm in parsed_rooms:
			rt = rm["room_type"]
			req_by_rt[rt] = req_by_rt.get(rt, 0) + 1

		for rt, count in req_by_rt.items():
			hold = _block_hold(property, rt, check_in_date, check_out_date)
			if has_active_sius(property, rt):
				left = max(0, sellable_count(property, rt, check_in_date, check_out_date) - (hold or 0))
			else:
				free = _available_rooms_raw(property, rt, check_in_date, check_out_date)
				if hold:
					free = free[:max(0, len(free) - hold)]
				left = len(free)
			if count > left:
				frappe.throw(_("Not enough rooms available for {0} (requested {1}, only {2} left).").format(rt, count, left))

		created_list = []
		total_advance_due = 0.0
		total_amount = 0.0
		overall_status = "Confirmed"
		policy = None
		any_needs_confirmation = False
		confirmation_reasons = []
		any_holiday = False

		# a flat voucher counts once: each room holds a share of it
		shares = None
		if voucher_code:
			from kamra.pricing import quote, validate_voucher
			v = validate_voucher(
				property, voucher_code,
				max(date_diff(check_out_date, check_in_date), 1))
			if v.discount_type != "Percent":
				caps = []
				for idx, rm in enumerate(parsed_rooms):
					a, c, _infants = _party(
						frappe.get_cached_doc("Room Type", rm["room_type"]),
						cint(rm.get("adults", 1)), cint(rm.get("children", 0)),
						_child_ages(rm.get("child_ages")))
					caps.append(quote(
						property, rm["room_type"], check_in_date, check_out_date,
						a, c, rm.get("meal_plan") or None,
						voucher_code=voucher_code,
						pets=int(pets or 0) if idx == 0 else 0)["discount"])
				shares = _split_flat_voucher(v.value, caps)

		frappe.flags.kamra_skip_voucher_consume = True
		try:
			for idx, rm in enumerate(parsed_rooms):
				rt = rm["room_type"]
				rm_adults = cint(rm.get("adults", 1))
				rm_children = cint(rm.get("children", 0))
				rm_meal_plan = rm.get("meal_plan") or ""
				rm_ages = rm.get("child_ages")
				rm_key = f"{idempotency_key}-{idx}" if idempotency_key else ""

				try:
					res = _book_single_stay(
						property=property, room_type=rt, check_in_date=check_in_date,
						check_out_date=check_out_date, guest_name=guest_name, phone=phone,
						email=email, adults=rm_adults, children=rm_children,
						meal_plan=rm_meal_plan, special_requests=special_requests if idx == 0 else "",
						safe_addons=safe_addons if idx == 0 else None,
						voucher_code="" if shares and not shares[idx] else voucher_code,
						voucher_cap=shares[idx] if shares else 0,
						idempotency_key=rm_key, pets=pets if idx == 0 else 0,
						child_ages=rm_ages, marketing_consent=marketing_consent if idx == 0 else 0,
						source_tag=source_tag, prop=prop, commit=False,
					)
				except frappe.ValidationError:
					_annotate_last_message(room_index=idx)
					raise
				created_list.append(res)
				total_advance_due += float(res.get("advance_due") or 0)
				total_amount += float(res.get("amount_after_tax") or 0)
				policy = res.get("payment_policy") or policy
				if res.get("status") != "Confirmed":
					overall_status = res.get("status")
				if res.get("needs_confirmation"):
					any_needs_confirmation = True
					if res.get("confirmation_reason"):
						confirmation_reasons.append(res["confirmation_reason"])
				if res.get("is_holiday"):
					any_holiday = True

			res_names = [r["reservation"] for r in created_list]
			gb_status = "Confirmed" if overall_status == "Confirmed" else "Open"
			from kamra.ledger import calc_digits
			digits = calc_digits(property)
			gb = frappe.get_doc({
				"doctype": "Group Booking",
				"property": property,
				"group_name": f"{guest_name} ({len(res_names)} rooms)",
				"check_in_date": check_in_date,
				"check_out_date": check_out_date,
				"status": gb_status,
				"deposit_due": round(total_advance_due, digits),
				"master_reservation": res_names[0],
				"master_pays": "Room only",
				"notes": f"Website multi-room booking ({len(res_names)} rooms): {', '.join(res_names)}" + (f"\n{special_requests}" if special_requests else ""),
			}).insert(ignore_permissions=True)

			for r in res_names:
				frappe.db.set_value("Reservation", r, "group_booking", gb.name)

			# One booking, one use, counted under the lock below, as a
			# single-room booking counts it; cancelling a room gives none back.
			# Every discounted room keeps the voucher link (and its share of a
			# flat one) so amendments and night pricing still see it.

			if voucher_code:
				v_name = frappe.db.get_value(
					"Discount Voucher",
					{"voucher_code": voucher_code.strip().upper(),
					 "property": property})
				if v_name:
					from kamra.pricing import consume_voucher_use
					consume_voucher_use(v_name)

			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional

			return {
				"reservation": res_names[0],
				"reservations": res_names,
				"group_booking": gb.name,
				"amount_after_tax": round(total_amount, digits),
				"advance_due": round(total_advance_due, digits),
				"balance_at_hotel": round(max(0.0, total_amount - total_advance_due), digits),
				"payment_policy": policy,
				"pay_at_hotel": total_advance_due <= 0,
				"status": overall_status,
				"needs_confirmation": any_needs_confirmation,
				"confirmation_reason": confirmation_reasons[0] if confirmation_reasons else None,
				"is_holiday": any_holiday,
				"idempotent_replay": 0,
				"cleaning_fee": float(
					frappe.db.get_value("Property", property, "cleaning_fee") or 0
				),
				"security_deposit_amount": float(
					frappe.db.get_value("Property", property, "security_deposit_amount") or 0
				),
			}
		except Exception:
			frappe.db.rollback()
			raise
		finally:
			frappe.flags.kamra_skip_voucher_consume = False

	_check_booking_room_rate_limit(1, property)

	return _book_single_stay(
		property=property, room_type=room_type, check_in_date=check_in_date,
		check_out_date=check_out_date, guest_name=guest_name, phone=phone,
		email=email, adults=adults, children=children,
		meal_plan=meal_plan, special_requests=special_requests,
		safe_addons=safe_addons, voucher_code=voucher_code,
		idempotency_key=idempotency_key, pets=pets,
		child_ages=child_ages, marketing_consent=marketing_consent,
		source_tag=source_tag, prop=prop,
	)


@frappe.whitelist(allow_guest=True)
def access_info(token: str):
	"""Guest access instructions when gates pass (precheckin token)."""
	from kamra.access import guest_access_info
	return guest_access_info(token)


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=30, seconds=3600)  # no guessing codes from the booking page
def check_voucher(property: str, code: str, nights: int = 1):
	"""Live promo-code feedback on the booking page. Never throws - returns
	{ok, message, discount_type, value} so the guest sees a friendly note."""
	from kamra.pricing import validate_voucher
	code = (code or "").strip()
	if not code:
		return {"ok": False, "message": "Enter a code."}
	try:
		v = validate_voucher(property, code, int(nights or 1))
	except frappe.ValidationError as e:
		return {"ok": False, "message": str(e)}
	except Exception:
		# not a code problem: keep the detail out of a public reply
		frappe.log_error(title="check_voucher failed")
		return {"ok": False, "message": "This code can't be checked right now."}
	from kamra.localization import money_text
	label = (f"{v.value:g}% off" if v.discount_type == "Percent"
	         else f"{money_text(property, round(v.value))} off")
	return {"ok": True, "message": f"'{v.voucher_code}' applied - {label}.",
	        "discount_type": v.discount_type, "value": float(v.value)}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=10, seconds=3600)
def hosting_enquiry(full_name: str, email: str, phone: str = "",
                    property_name: str = "", rooms: int = 0, city: str = "",
                    message: str = "", country: str = "",
                    interest: str = ""):
	"""Hosting / implementation enquiry from kamrapms.com. Stored first (a lead is
	never lost even without SMTP), then a best-effort email to the team.

	Leads are System Manager–only and purged after
	``hosting_enquiry_retention_months`` (default 24) unless status is Won.

	Open only where site config ``kamra_hosting_enquiry`` is set (kamrapms.com):
	a hotel's own site takes no leads for Kamra.
	"""
	if not frappe.conf.get("kamra_hosting_enquiry"):
		raise frappe.DoesNotExistError("Not found.")
	if not (full_name or "").strip() or not (email or "").strip():
		frappe.throw("Name and email are required.")
	doc = frappe.get_doc({
		"doctype": "Hosting Enquiry",
		"full_name": full_name.strip()[:140],
		"email": email.strip()[:140],
		"phone": (phone or "").strip()[:40] or None,
		"property_name": (property_name or "").strip()[:140] or None,
		"rooms": int(rooms or 0),
		"city": (city or "").strip()[:80] or None,
		"country": (country or "").strip()[:80] or None,
		"interest": (interest or "").strip()[:40]
		            if (interest or "").strip() in
		            ("Hosting", "Implementation", "Support AMC", "Partnership")
		            else None,
		"message": (message or "").strip()[:2000] or None,
		"status": "New",
	})
	doc.insert(ignore_permissions=True)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	esc = frappe.utils.escape_html  # a visitor typed these: no markup in the team's inbox
	try:
		frappe.sendmail(
			recipients=["hello@kamrapms.com"],
			subject=f"Kamra {doc.interest or 'Cloud'} enquiry: {doc.full_name}"
			        + (f" ({doc.property_name})" if doc.property_name else ""),
			message=(
				f"<p><b>{esc(doc.full_name)}</b> &lt;{esc(doc.email)}&gt;"
				+ (f" · {esc(doc.phone)}" if doc.phone else "") + "</p>"
				+ (f"<p>Property: {esc(doc.property_name)}"
				   + (f", {doc.rooms} rooms" if doc.rooms else "")
				   + (f", {esc(doc.city)}" if doc.city else "") + "</p>"
				   if doc.property_name else "")
				+ (f"<p>{esc(doc.message)}</p>" if doc.message else "")
				+ f"<p>Ref: {doc.name}</p>"
			),
		)
	except Exception:
		pass  # no SMTP yet - the enquiry is already saved
	booking_url = _demo_booking_url()
	_send_enquiry_receipt(doc, booking_url)
	return {"ok": True, "booking_url": booking_url,
	        "message": "Thanks - we'll get back to you within a day."}


REQUEST_STATUSES = ("Received", "Planned", "In progress", "Available")
INTEGRATION_KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")


def _integration_summary(key: str) -> dict:
	"""Hotels that asked for one integration, and how far it has got: the
	most advanced status a maintainer set on any of its rows."""
	rows = frappe.get_all("Hosting Enquiry",
	                      filters={"interest": "Integration request", "integration": key},
	                      fields=["install_id", "request_status"])
	ranks = [REQUEST_STATUSES.index(r.request_status) for r in rows
	         if r.request_status in REQUEST_STATUSES]
	return {"votes": len({r.install_id for r in rows}),
	        "status": REQUEST_STATUSES[max(ranks)] if ranks else "Received"}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=30, seconds=3600)
def integration_request(integration: str, install_id: str, full_name: str, email: str,
                        title: str = "", kind: str = "Request", vendor: str = "",
                        why: str = "", urgency: str = "", would_pay: str = "",
                        property_name: str = "", country: str = "", plan: str = "",
                        version: str = ""):
	"""The hub side of Marketplace requests (kamra.marketplace): a hotel asks
	for an integration, votes "me too", or asks for Enterprise or a custom
	build. One Hosting Enquiry per install and integration, tagged
	integration-request; a second hotel asking for the same one is a vote.

	Open only where site config ``kamra_hosting_enquiry`` is set, like
	hosting_enquiry."""
	if not frappe.conf.get("kamra_hosting_enquiry"):
		raise frappe.DoesNotExistError("Not found.")
	key = (integration or "").strip().lower()[:80]
	install_id = (install_id or "").strip()[:64]
	if not INTEGRATION_KEY.match(key) or not install_id:
		frappe.throw("An integration key and an install id are required.")
	if not (full_name or "").strip() or not (email or "").strip():
		frappe.throw("Name and email are required.")
	clip = lambda v, n: (v or "").strip()[:n]  # noqa: E731
	message = "\n".join(f"{label}: {value}" for label, value in (
		("Kind", clip(kind, 20)), ("Integration", clip(title, 140) or key),
		("Vendor", clip(vendor, 140)), ("Why", clip(why, 1000)),
		("Urgency", clip(urgency, 40)), ("Would pay", clip(would_pay, 20)),
		("Plan", clip(plan, 40)), ("Kamra version", clip(version, 40))) if value)
	existing = frappe.db.get_value("Hosting Enquiry", {
		"interest": "Integration request", "integration": key, "install_id": install_id})
	if existing:
		# the same hotel asking again: keep its latest words, no extra vote
		frappe.db.set_value("Hosting Enquiry", existing, "message", message)
		ref = existing
	else:
		doc = frappe.get_doc({
			"doctype": "Hosting Enquiry", "interest": "Integration request",
			"integration": key, "install_id": install_id, "request_status": "Received",
			"full_name": clip(full_name, 140), "email": clip(email, 140),
			"property_name": clip(property_name, 140) or None,
			"country": clip(country, 80) or None, "message": message, "status": "New",
		}).insert(ignore_permissions=True)
		ref = doc.name
		try:
			from frappe.desk.doctype.tag.tag import add_tag
			add_tag("integration-request", "Hosting Enquiry", ref)
		except Exception:
			pass  # the interest field already marks it
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the lead before returning to an external/public caller; reviewed as intentional
	return {"ok": True, "ref": ref, **_integration_summary(key)}


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=60, seconds=3600)
def integration_status(integrations: str | list) -> dict:
	"""Votes and status for up to 100 integration keys, for the cards."""
	if not frappe.conf.get("kamra_hosting_enquiry"):
		raise frappe.DoesNotExistError("Not found.")
	if isinstance(integrations, str):
		integrations = frappe.parse_json(integrations) if integrations.startswith("[") \
			else integrations.split(",")
	keys = [str(k).strip().lower() for k in integrations or []][:100]
	return {k: _integration_summary(k) for k in keys if INTEGRATION_KEY.match(k)}


def _demo_booking_url() -> str | None:
	"""The calendar link for demo calls: site_config `kamra_demo_booking_url`
	(https only), so the owner can change it without a release."""
	url = str(frappe.conf.get("kamra_demo_booking_url") or "").strip()
	return url if url.startswith("https://") else None


def _send_enquiry_receipt(doc, booking_url):
	"""Best-effort confirmation to the person who asked, with the demo booking
	link. Replies go to the team inbox."""
	from frappe.utils import escape_html
	book = (f'<p><a href="{escape_html(booking_url)}" style="display:inline-block;'
	        'padding:10px 18px;background:#0f766e;color:#fff;border-radius:6px;'
	        'text-decoration:none">Book a demo</a></p>'
	        "<p>Pick any time that suits you; it takes 30 minutes.</p>"
	        if booking_url else "")
	try:
		frappe.sendmail(
			recipients=[doc.email],
			reply_to="hello@kamrapms.com",
			subject="We've got your enquiry - Kamra PMS",
			message=(
				f"<p>Hi {escape_html(doc.full_name.split()[0])},</p>"
				"<p>Thanks for getting in touch. We've received your enquiry "
				f"(ref {escape_html(doc.name)}) and will reply within a day.</p>"
				+ ("<p>Want to see Kamra in action sooner? Book a demo with us:</p>"
				   if booking_url else "") + book
				+ "<p>Kamra PMS team<br>hello@kamrapms.com</p>"
			),
		)
	except Exception:
		pass  # no SMTP yet - the enquiry is already saved
