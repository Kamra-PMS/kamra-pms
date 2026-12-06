"""Beds24 API V2 protocol adapter.

Contract: https://beds24.com/api/v2/apiV2.yaml (retrieved 2026-11-25).
Daily price identities are ``<roomId>:price<1..16>``; calendar restrictions
are room-wide, so rate-plan-scoped restrictions are deliberately rejected.
Stop-sell is rejected until a closure contract excludes fallback prices.
Inventory remains gated until the account's numAvail semantics are verified.
No OTA channel provisioning, booking mutations or live probes here. The only
property write is ``Client.update_property``, limited to this property's room
types, quantities, daily-price occupancy basis and webhooks.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_ENDPOINT = "https://beds24.com/api/v2"
_PRICE_ID = re.compile(r"([1-9][0-9]*):price([1-9]|1[0-6])\Z")
_PATHS = {"properties", "bookings", "inventory/rooms/calendar", "authentication/details"}
_TOKEN_CACHE: dict = {}
_TOKEN_LOCKS: dict = {}
_CACHE_LOCK = threading.Lock()
_MAX_DAYS = 730
_MAX_ITEMS = 500
_MAX_ROOM_WRITES = 50
_PROPERTY_WRITE_KEYS = {"id", "roomTypes", "webhooks"}
_ROOM_WRITE_KEYS = {"id", "name", "qty", "maxPeople", "roomType", "priceRules"}
_PRICE_RULE_WRITE_KEYS = {"id", "priceFor"}
_PRICE_FOR_TYPES = {"maxCapacity", "upToPerson"}
_WEBHOOK_WRITE_KEYS = {"version", "url", "customHeader"}
_CLOSURE_REASON = (
	"Stop-sell requires a verified closure contract: removing a Daily Price "
	"can leave Fixed Price fallback bookable. No closure was published."
)
_BOOKING_PARAMS = {"filter", "propertyId", "propertyId[]", "roomId", "id", "masterId", "apiReference",
	"channel", "arrival", "arrivalFrom", "arrivalTo", "departure", "departureFrom", "departureTo",
	"bookingTimeFrom", "bookingTimeTo", "modifiedFrom", "modifiedTo", "searchString", "includeInvoiceItems",
	"includeInfoItems", "includeGuests", "includeBookingGroup", "status", "page"}


class Beds24Error(Exception):
	"""Safe fixed text only: upstream bodies/URLs/secrets never reach logs."""

	def __init__(self, status: int, detail: str):
		self.status, self.detail = status, detail
		super().__init__(f"Beds24 {status}: {detail}")


class Beds24RateLimited(Beds24Error):
	def __init__(self, retry_after=300):
		self.retry_after = _positive_seconds(retry_after, 300)
		super().__init__(429, "API credit limit reached; retry after the indicated delay.")


def _positive_seconds(value, default=300):
	try:
		seconds = math.ceil(float(value))
		return seconds if 0 < seconds <= 86400 else default
	except (TypeError, ValueError, OverflowError):
		return default


def rate_limit_wait(headers: dict) -> int:
	"""Official X-FiveMinCreditLimit-* headers (case insensitive)."""
	headers = {str(k).lower(): v for k, v in (headers or {}).items()}
	remaining = headers.get("x-fivemincreditlimit-remaining", headers.get("x-five-min-limit-remaining"))
	try:
		spent = float(remaining) <= 0
	except (TypeError, ValueError):
		return 0
	return _positive_seconds(headers.get("x-fivemincreditlimit-resetsin",
		headers.get("x-five-min-limit-resets-in")), 300) if spent else 0


def _get(obj, key, default=None):
	return obj.get(key, default) if hasattr(obj, "get") else getattr(obj, key, default)


def _inventory_enabled(conn):
	# Frappe Check fields normally return ints. Do not treat the string "0"
	# or any other nonempty value as authorization to publish inventory.
	return _get(conn, "beds24_inventory_verified") in (True, 1, "1")


def _integer(value, minimum=1, maximum=None):
	if isinstance(value, bool) or not re.fullmatch(r"[0-9]+", str(value)):
		raise Beds24Error(422, "An integer identifier or quantity is invalid.")
	value = int(value)
	if value < minimum or (maximum is not None and value > maximum):
		raise Beds24Error(422, "An identifier or quantity is outside its allowed range.")
	return value


def _valid_price_for(price_for):
	if not isinstance(price_for, dict) or set(price_for) - {"type", "upToPersonValue"}:
		return False
	kind = price_for.get("type")
	if kind not in _PRICE_FOR_TYPES:
		return False
	if kind == "upToPerson":
		try:
			_integer(price_for.get("upToPersonValue"), maximum=99)
		except Beds24Error:
			return False
		return True
	return price_for.get("upToPersonValue") in (None,)


def _valid_room_write(room):
	if not isinstance(room, dict) or "qty" not in room or set(room) - _ROOM_WRITE_KEYS:
		return False
	rules = room.get("priceRules")
	if rules is None:
		return True
	if not isinstance(rules, list) or len(rules) > 16:
		return False
	for rule in rules:
		if not isinstance(rule, dict) or set(rule) - _PRICE_RULE_WRITE_KEYS:
			return False
		try:
			_integer(rule.get("id"), maximum=16)
		except Beds24Error:
			return False
		if "priceFor" in rule and not _valid_price_for(rule.get("priceFor")):
			return False
	return True


def _money(value):
	try:
		amount = Decimal(str(value))
		valid = amount.is_finite() and amount > 0 and amount == amount.quantize(Decimal("0.01"))
	except (InvalidOperation, TypeError, ValueError):
		raise Beds24Error(422, "A daily price must be a positive finite number.") from None
	if not valid:
		raise Beds24Error(422, "A daily price must be positive with at most two decimal places.")
	converted = float(amount)
	if not math.isfinite(converted):
		raise Beds24Error(422, "A daily price is outside the supported numeric range.")
	return converted


def _day(value):
	try:
		parsed = date.fromisoformat(str(value))
	except (TypeError, ValueError):
		raise Beds24Error(422, "A calendar date must use YYYY-MM-DD.") from None
	if parsed.isoformat() != str(value):
		raise Beds24Error(422, "A calendar date must use YYYY-MM-DD.")
	return parsed


def _dates(change):
	if change.get("date"):
		if change.get("date_from") or change.get("date_to"):
			raise Beds24Error(422, "Use either one date or a date range.")
		start = end = _day(change["date"])
	else:
		start, end = _day(change.get("date_from")), _day(change.get("date_to"))
	if end < start or (end - start).days >= _MAX_DAYS:
		raise Beds24Error(422, "The calendar range is invalid or exceeds 730 days.")
	return [(start + timedelta(days=n)).isoformat() for n in range((end - start).days + 1)]


def _price_identity(value):
	match = _PRICE_ID.fullmatch(str(value or ""))
	if not match:
		raise Beds24Error(422, "Map a daily price as roomId:price1 through roomId:price16.")
	return int(match[1]), f"price{match[2]}"


class Client:
	"""Fixed-origin HTTP client. Tokens live only in this server process's memory.

	The refresh credential is read from the Frappe Password field. api_key is
	accepted only for GETs as a Beds24 long-life read-only token. Requests do
	not follow redirects. A 401 refreshes once; transport failures never retry
	a mutation. The outbox reconciles uncertain calendar writes separately.
	"""

	def __init__(self, conn, *, background=False):
		self.conn = conn
		self.background = background
		self._assert_scope()
		endpoint = str(_get(conn, "endpoint") or "").rstrip("/")
		if endpoint and endpoint != DEFAULT_ENDPOINT:
			raise Beds24Error(422, "Beds24 endpoint overrides are not permitted.")
		self.property_id = _integer(_get(conn, "external_property_id"))

	def _assert_scope(self):
		from kamra.beds24_tenant import assert_connection_scope
		assert_connection_scope(self.conn, background=self.background)

	def _secret(self, field):
		self._assert_scope()
		try:
			return self.conn.get_password(field, raise_exception=False) or ""
		except Exception:
			raise Beds24Error(401, "The configured Beds24 credential cannot be read.") from None

	@staticmethod
	def _http(method, url, **kwargs):
		import requests
		return requests.request(method, url, timeout=(5, 25), allow_redirects=False, **kwargs)

	def _raw(self, method, path, *, headers, params=None, payload=None):
		self._assert_scope()
		params = {k: str(v).lower() if isinstance(v, bool) else v for k, v in (params or {}).items()}
		try:
			response = self._http(method, f"{DEFAULT_ENDPOINT}/{path}", headers=headers,
				params=params, json=payload)
		except Exception:
			raise Beds24Error(0, "The API request did not return a confirmed response.") from None
		headers = {str(k).lower(): v for k, v in (response.headers or {}).items()}
		if response.status_code == 429:
			raise Beds24RateLimited(headers.get("x-fivemincreditlimit-resetsin",
				headers.get("retry-after", 300)))
		if not 200 <= response.status_code < 300:
			raise Beds24Error(response.status_code, "The API refused the request.")
		try:
			return response.json(), headers
		except (TypeError, ValueError):
			raise Beds24Error(502, "The API returned an invalid JSON response.") from None

	def _token(self, *, write=False, invalidate=None):
		refresh = self._secret("beds24_refresh_token")
		if not refresh:
			if write:
				raise Beds24Error(401, "A refresh credential with inventory write scope is required.")
			readonly = self._secret("api_key")
			if not readonly:
				raise Beds24Error(401, "Configure a Beds24 refresh or read-only credential.")
			return readonly
		# Bind cache entries to site, connection and credential rotation. The
		# credential itself is not used as a key and is never persisted.
		import frappe
		key = (str(getattr(frappe.local, "site", "")), str(_get(self.conn, "name")),
			hashlib.sha256(refresh.encode()).digest())
		with _CACHE_LOCK:
			lock = _TOKEN_LOCKS.setdefault(key, threading.Lock())
		with lock:
			cached = _TOKEN_CACHE.get(key)
			if cached and cached[1] > time.monotonic() and cached[0] != invalidate:
				return cached[0]
			body, _ = self._raw("GET", "authentication/token", headers={"refreshToken": refresh})
			if not isinstance(body, dict) or not isinstance(body.get("token"), str) or not body["token"]:
				raise Beds24Error(502, "The token response is invalid.")
			ttl_value = body.get("expiresIn")
			ttl = _positive_seconds(ttl_value, 0) if isinstance(ttl_value, int) and not isinstance(ttl_value, bool) else 0
			if ttl <= 0:
				raise Beds24Error(502, "The token expiry is missing or invalid.")
			_TOKEN_CACHE[key] = (body["token"], time.monotonic() + max(0, ttl - min(30, ttl / 10)))
			return body["token"]

	def request(self, method, path, *, params=None, payload=None):
		self._assert_scope()
		if method not in ("GET", "POST") or path not in _PATHS:
			raise Beds24Error(422, "This API operation is not supported by the adapter.")
		if method == "POST" and path != "inventory/rooms/calendar":
			raise Beds24Error(422, "This API mutation is not supported by the adapter.")
		token = self._token(write=method == "POST")
		for attempt in range(2):
			try:
				return self._raw(method, path, headers={"token": token}, params=params, payload=payload)
			except Beds24Error as exc:
				if exc.status != 401 or attempt or not self._secret("beds24_refresh_token"):
					raise
				token = self._token(write=method == "POST", invalidate=token)

	@staticmethod
	def _page(body):
		if not isinstance(body, dict) or body.get("success") is not True or not isinstance(body.get("data"), list):
			raise Beds24Error(502, "The API collection response is invalid.")
		if not all(isinstance(item, dict) for item in body["data"]):
			raise Beds24Error(502, "The API collection contains an invalid item.")
		pages = body.get("pages")
		if not isinstance(pages, dict) or not isinstance(pages.get("nextPageExists"), bool):
			raise Beds24Error(502, "The API pagination response is invalid.")
		if pages["nextPageExists"] and not isinstance(pages.get("nextPageLink"), str):
			raise Beds24Error(502, "The API pagination link is missing.")
		return body

	def _next_params(self, link, path):
		if not isinstance(link, str) or len(link) > 8192:
			raise Beds24Error(422, "The pagination link is invalid.")
		if link.startswith("/api/v2/"):
			link = f"https://beds24.com{link}"
		parsed = urlsplit(link)
		if (parsed.scheme != "https" or parsed.netloc != "beds24.com"
			or parsed.path != f"/api/v2/{path}" or parsed.fragment or parsed.username or parsed.password):
			raise Beds24Error(422, "The pagination link is outside the allowed API endpoint.")
		params = parse_qs(parsed.query, keep_blank_values=True)
		if any(key.lower() in {"token", "refreshtoken", "code", "authorization"} for key in params):
			raise Beds24Error(422, "Credentials are not allowed in pagination links.")
		return params

	def _scope(self, params):
		params = dict(params or {})
		for key in ("propertyId", "propertyId[]"):
			if key not in params:
				continue
			values = params.pop(key)
			values = values if isinstance(values, (list, tuple)) else [values]
			if any(_integer(v) != self.property_id for v in values):
				raise Beds24Error(422, "The request is outside this connection's property.")
		params["propertyId"] = [self.property_id]
		return params

	def get_bookings(self, params=None, next_page_link=None):
		if params and next_page_link:
			raise Beds24Error(422, "Pass filters or a next-page link, not both.")
		query = self._next_params(next_page_link, "bookings") if next_page_link else params
		if set(query or {}) - _BOOKING_PARAMS:
			raise Beds24Error(422, "An unsupported booking query filter was supplied.")
		body = self._page(self.request("GET", "bookings", params=self._scope(query))[0])
		for booking in body["data"]:
			if _integer(booking.get("propertyId")) != self.property_id:
				raise Beds24Error(502, "A booking response is outside this connection's property.")
		if body["pages"]["nextPageExists"]:
			next_query = self._next_params(body["pages"]["nextPageLink"], "bookings")
			if set(next_query) - _BOOKING_PARAMS:
				raise Beds24Error(502, "The pagination response contains unsupported query filters.")
			self._scope(next_query)
		return body

	def get_property(self):
		body = self._page(self.request("GET", "properties", params={"id": [self.property_id],
			"includeAllRooms": True, "includePriceRules": True})[0])
		if body["pages"]["nextPageExists"] or len(body["data"]) != 1:
			raise Beds24Error(502, "The property response did not identify exactly one property.")
		prop = body["data"][0]
		if _integer(prop.get("id")) != self.property_id or not isinstance(prop.get("roomTypes"), list):
			raise Beds24Error(502, "The property response is incomplete or has a different identity.")
		return prop

	def get_calendar(self, room_ids, start, end):
		params = self._scope({"roomId": sorted(set(room_ids)), "startDate": start, "endDate": end,
			"includeNumAvail": True, "includePrices": True, "includeOverride": True})
		items, seen = [], set()
		while True:
			body = self._page(self.request("GET", "inventory/rooms/calendar", params=params)[0])
			items.extend(body["data"])
			if not body["pages"]["nextPageExists"]:
				return items
			link = body["pages"]["nextPageLink"]
			if link in seen or len(seen) >= 100:
				raise Beds24Error(502, "The API pagination did not terminate.")
			seen.add(link)
			params = self._scope(self._next_params(link, "inventory/rooms/calendar"))

	def update_property(self, payload):
		"""Narrow property write: room qty/capacity, daily-price basis, and webhook only."""
		self._assert_scope()
		denied = "This property update is not permitted by the adapter."
		if not isinstance(payload, dict) or set(payload) - _PROPERTY_WRITE_KEYS:
			raise Beds24Error(422, denied)
		if _integer(payload.get("id")) != self.property_id:
			raise Beds24Error(422, denied)
		rooms = payload.get("roomTypes")
		if rooms is not None and (not isinstance(rooms, list) or len(rooms) > _MAX_ROOM_WRITES
				or any(not _valid_room_write(room) for room in rooms)):
			raise Beds24Error(422, denied)
		hooks = payload.get("webhooks")
		if hooks is not None and (not isinstance(hooks, dict) or set(hooks) - _WEBHOOK_WRITE_KEYS):
			raise Beds24Error(422, denied)
		token = self._token(write=True)
		for attempt in range(2):
			try:
				body, _ = self._raw("POST", "properties", headers={"token": token}, payload=[payload])
			except Beds24Error as exc:
				if exc.status != 401 or attempt or not self._secret("beds24_refresh_token"):
					raise
				token = self._token(write=True, invalidate=token)
				continue
			items = body if isinstance(body, list) else [body]
			if not items or any(not isinstance(item, dict) or item.get("success") is not True
					or item.get("errors") for item in items):
				raise Beds24Error(422, "The property update was refused by the API.")
			return items


def fetch_property_details(conn):
	prop = Client(conn).get_property()
	rooms = []
	for room in prop["roomTypes"]:
		room_id = _integer(room.get("id"))
		plans = []
		for rule in room.get("priceRules") or []:
			slot = _integer(rule.get("id"), maximum=16)
			price_for = rule.get("priceFor") or {}
			plans.append({"rateplan_id": f"{room_id}:price{slot}", "rateplan_name": rule.get("name"),
				"sell_mode": "per_person" if price_for.get("type") == "perPerson" else "per_room",
				"currency": prop.get("currency"), "price_for": price_for})
		rooms.append({"room_id": str(room_id), "room_name": room.get("name"),
			"count_of_rooms": room.get("qty"), "rateplans": plans})
	return {"hotel_id": str(prop["id"]), "hotel_name": prop.get("name"), "currency": prop.get("currency"),
		"timezone": None, "per_rate_plan": True, "rooms": rooms}


def bootstrap_property(conn):
	"""Validate initial API currency without requiring its saved snapshot.

	The caller may persist the returned currency after permission checks.
	This helper performs GETs only and never claims API time-zone evidence.
	"""
	import frappe
	prop = Client(conn).get_property()
	local = frappe.db.get_value("Property", conn.property, ["currency", "timezone"], as_dict=True) or {}
	if not prop.get("currency") or prop["currency"] != local.get("currency"):
		raise Beds24Error(422, "The Beds24 API and Kamra property currencies differ or are missing.")
	return {"property_id": str(prop["id"]), "currency": prop["currency"],
		"currency_source": "api", "timezone": local.get("timezone"), "timezone_source": "kamra",
		"api_timezone_verified": False}


def _preflight(conn, *, background=False):
	import frappe
	client = Client(conn, background=background)
	prop = client.get_property()
	local = frappe.db.get_value("Property", conn.property, ["currency", "timezone"], as_dict=True) or {}
	currency = prop.get("currency")
	if not currency or currency != local.get("currency") or currency != _get(conn, "beds24_currency"):
		raise Beds24Error(422, "Confirm matching Beds24, connection and Kamra currencies before syncing.")
	zone = _get(conn, "beds24_timezone")
	try:
		ZoneInfo(zone or "")
	except (ValueError, ZoneInfoNotFoundError):
		raise Beds24Error(422, "Confirm the Beds24 property time zone before syncing.") from None
	if zone != local.get("timezone"):
		raise Beds24Error(422, "The confirmed Beds24 and Kamra time zones differ.")
	rooms = {}
	for room in prop["roomTypes"]:
		room_id = _integer(room.get("id"))
		if room_id in rooms or _integer(room.get("propertyId", prop["id"])) != client.property_id:
			raise Beds24Error(422, "Remote room identities are duplicated or outside this property.")
		_integer(room.get("qty"), maximum=99)
		rooms[room_id] = room
	mappings = frappe.get_all("Channel Room Mapping", filters={"connection": conn.name},
		fields=["room_type", "external_room_id", "external_rate_id", "rate_plan"])
	by_rate, by_room, local_by_room = {}, {}, {}
	for mapping in mappings:
		room_id = _integer(_get(mapping, "external_room_id"))
		room = rooms.get(room_id)
		if not room:
			raise Beds24Error(422, "A mapped room does not belong to the Beds24 property.")
		local_rt = frappe.db.get_value("Room Type", _get(mapping, "room_type"),
			["property", "base_occupancy", "max_total_occupants", "adults_capacity", "children_capacity"],
			as_dict=True) or {}
		if local_rt.get("property") != conn.property:
			raise Beds24Error(422, "A mapped Kamra room type belongs to another property.")
		count = frappe.db.count("Room", {"property": conn.property, "room_type": _get(mapping, "room_type")})
		if count != room["qty"]:
			raise Beds24Error(422, "Mapped physical room counts differ; inventory and rates are blocked.")
		capacity = local_rt.get("max_total_occupants") or (
			int(local_rt.get("adults_capacity") or 0) + int(local_rt.get("children_capacity") or 0))
		if _integer(capacity) != _integer(room.get("maxPeople")):
			raise Beds24Error(422, "Mapped guest capacities differ.")
		previous = local_by_room.setdefault(room_id, _get(mapping, "room_type"))
		if previous != _get(mapping, "room_type"):
			raise Beds24Error(422, "A Beds24 room is mapped to multiple Kamra room types.")
		by_room[room_id] = room
		rate_id = _get(mapping, "external_rate_id")
		if not rate_id:
			continue
		mapped_room, slot = _price_identity(rate_id)
		if mapped_room != room_id or rate_id in by_rate:
			raise Beds24Error(422, "A daily price mapping has a room mismatch or is duplicated.")
		rules = [r for r in room.get("priceRules") or [] if r.get("id") == int(slot[5:])]
		if len(rules) != 1:
			raise Beds24Error(422, "A mapped daily price rule is missing or duplicated.")
		price_for = rules[0].get("priceFor") or {}
		base = _integer(local_rt.get("base_occupancy"))
		valid = (price_for.get("type") == "upToPerson" and price_for.get("upToPersonValue") == base) or (
			price_for.get("type") == "maxCapacity" and base == room.get("maxPeople"))
		if not valid:
			raise Beds24Error(422, "The daily price occupancy basis does not match Kamra's base occupancy.")
		if rules[0].get("priceLinking"):
			link = rules[0]["priceLinking"]
			if not isinstance(link, dict) or link.get("priceId") is not None:
				raise Beds24Error(422, "Linked daily prices require explicit mapping review.")
		by_rate[str(rate_id)] = (room_id, slot)
	if not mappings:
		raise Beds24Error(422, "Configure verified room and daily price mappings before syncing.")
	return client, prop, by_room, by_rate


def preflight(conn, *, background=False):
	"""Read-only validation. Time zone is manually confirmed, not API supplied."""
	_, prop, rooms, rates = _preflight(conn, background=background)
	return {"property_id": str(prop["id"]), "currency": prop["currency"],
		"timezone": _get(conn, "beds24_timezone"), "room_count": len(rooms),
		"timezone_source": "manual_confirmation", "api_timezone_verified": False,
		"rate_count": len(rates), "inventory_verified": _inventory_enabled(conn)}


def _sent_restrictions(conn):
	from kamra.channel_ari import _load_sent
	return _load_sent(conn.name, "restrictions")


def _logical_cells(conn, kind, changes, rooms, rates):
	if kind not in ("availability", "restrictions"):
		raise Beds24Error(422, "Unsupported ARI kind.")
	if kind == "availability" and not _inventory_enabled(conn):
		raise Beds24Error(422, "Inventory publishing is disabled until numAvail semantics are verified.")
	prior = _sent_restrictions(conn) if kind == "restrictions" else {}
	cells, blocked = [], []
	for change in changes:
		if set(change) - {"external_id", "date", "date_from", "date_to", "values"}:
			raise Beds24Error(422, "Unsupported calendar change fields.")
		values = change.get("values")
		allowed = {"availability"} if kind == "availability" else {"rate", "stop_sell"}
		if not isinstance(values, dict) or not values or set(values) - allowed:
			raise Beds24Error(422, "Unsupported rate-scoped restrictions; Beds24 restrictions affect the whole room.")
		ext_id = str(change.get("external_id") or "")
		if kind == "availability":
			room_id = _integer(ext_id)
			if room_id not in rooms:
				raise Beds24Error(422, "The availability room is not mapped to this connection.")
		else:
			if ext_id not in rates:
				raise Beds24Error(422, "The daily price is not mapped to this connection.")
			room_id, slot = rates[ext_id]
		for day in _dates(change):
			if kind == "availability":
				translated = {"numAvail": _integer(values["availability"], minimum=0, maximum=rooms[room_id]["qty"])}
			else:
				state = dict((prior.get(ext_id) or {}).get(day) or {}, **values)
				stop = state.get("stop_sell", False)
				if not isinstance(stop, bool):
					raise Beds24Error(422, "stop_sell must be a boolean.")
				if stop:
					# null removes a daily property, not every fallback rate.
					# A room-wide blackout would also exceed a rate-scoped
					# change's meaning. Publish neither without proof.
					blocked.append({"external_id": ext_id, "date": day, "values": dict(values),
						"reasons": {field: [_CLOSURE_REASON] for field in values}})
					continue
				if "rate" in state:
					_money(state["rate"])
				translated = {slot: _money(state.get("rate"))}
			cells.append({"external_id": ext_id, "date": day, "values": dict(values),
				"room_id": room_id, "translated": translated})
	if len(cells) + len(blocked) > 10000:
		raise Beds24Error(422, "The calendar update is too large.")
	return cells, blocked


def _batch(cells):
	"""One item per room/day; fields for multiple price slots share one item."""
	by_key = {}
	for cell in cells:
		key = (cell["room_id"], cell["date"])
		item = by_key.setdefault(key, {"roomId": key[0], "calendar": [{"from": key[1], "to": key[1]}]})
		for field, value in cell["translated"].items():
			if field in item["calendar"][0] and item["calendar"][0][field] != value:
				raise Beds24Error(422, "Conflicting calendar values target the same room and date.")
			item["calendar"][0][field] = value
	items = list(by_key.values())
	if any(len(json.dumps(items[n:n + _MAX_ITEMS]).encode()) > 900000
		for n in range(0, len(items), _MAX_ITEMS)):
		raise Beds24Error(422, "The calendar request exceeds the supported payload size.")
	return items


def _calendar_values(client, items):
	start = min(i["calendar"][0]["from"] for i in items)
	end = max(i["calendar"][0]["to"] for i in items)
	requested_rooms = {i["roomId"] for i in items}
	data = client.get_calendar(requested_rooms, start, end)
	values = {}
	for room in data:
		room_id = _integer(room.get("roomId"))
		if room_id not in requested_rooms or _integer(room.get("propertyId", client.property_id)) != client.property_id:
			raise Beds24Error(502, "The reconciliation response has an unexpected room or property.")
		if not isinstance(room.get("calendar"), list):
			raise Beds24Error(502, "The reconciliation calendar is invalid.")
		for entry in room["calendar"]:
			for day in _dates({"date_from": entry.get("from"), "date_to": entry.get("to", entry.get("from"))}):
				if day < start or day > end or (room_id, day) in values:
					raise Beds24Error(502, "The reconciliation calendar has overlapping or unexpected dates.")
				values[(room_id, day)] = entry
	return values


def _same(actual, expected):
	if actual is None or expected is None:
		return actual is expected
	try:
		return Decimal(str(actual)) == Decimal(str(expected))
	except InvalidOperation:
		return actual == expected


def push_ari_changes(conn, kind, changes, *, background=False):
	"""Outbox response includes explicit accepted day cells for partial writes.

	A failed item may already have changed data. Reconcile its actual fields
	before classifying it; never replay the accepted part. If reconciliation
	is unavailable, status 409 deliberately requires review instead of retry.
	"""
	if not changes:
		return {"task_ids": [], "accepted": [], "rejected": [], "wait": 0, "retry_rejected": True}
	client, _, rooms, rates = _preflight(conn, background=background)
	cells, blocked = _logical_cells(conn, kind, changes, rooms, rates)
	items = _batch(cells)
	confirmed, observed, wait, needs_review = set(), {}, 0, False
	for offset in range(0, len(items), _MAX_ITEMS):
		batch, uncertain = items[offset:offset + _MAX_ITEMS], []
		try:
			body, headers = client.request("POST", "inventory/rooms/calendar", payload=batch)
			wait = max(wait, rate_limit_wait(headers))
			if isinstance(body, list) and len(body) == len(batch):
				for item, result in zip(batch, body, strict=True):
					if (isinstance(result, dict) and result.get("success") is True
						and not result.get("errors") and not result.get("warnings")):
						confirmed.add((item["roomId"], item["calendar"][0]["from"]))
					else:
						uncertain.append(item)
			else:
				uncertain = batch
		except Beds24RateLimited as exc:
			if not confirmed and not observed:
				raise
			wait = max(wait, exc.retry_after)
			break
		except Beds24Error:
			uncertain = batch
		if uncertain:
			try:
				observed.update(_calendar_values(client, uncertain))
			except Exception:
				if not confirmed and not observed:
					raise Beds24Error(409, "Calendar write outcome is uncertain; reconcile before another write.") from None
				needs_review = True
				break
		if wait:
			break
	accepted, rejected = [], list(blocked)
	for cell in cells:
		key = (cell["room_id"], cell["date"])
		ok = key in confirmed or (key in observed and all(
			_same(observed[key].get(field), value) for field, value in cell["translated"].items()))
		change = {k: cell[k] for k in ("external_id", "date", "values")}
		if ok:
			accepted.append(change)
		else:
			reason = "Calendar outcome is uncertain; review before another write." if needs_review else (
				"API credit pause; this cell has not been confirmed." if wait else
				"Provider state differs after reconciliation.")
			rejected.append(dict(change, reasons={field: [reason]
				for field in change["values"]}))
	return {"task_ids": [], "accepted": accepted, "rejected": rejected,
		"wait": wait, "retry_rejected": not needs_review and not blocked}


def push_ari(conn, snapshot):
	availability, rates = [], []
	try:
		for room in snapshot:
			for day in room["days"]:
				if _inventory_enabled(conn):
					availability.append({"external_id": room["external_room_id"], "date": day["date"],
						"values": {"availability": day["available"]}})
				if room.get("external_rate_id"):
					values = {"rate": day["rate"], "stop_sell": False} if day.get("rate") else {"stop_sell": True}
					rates.append({"external_id": room["external_rate_id"], "date": day["date"], "values": values})
		for kind, changes in (("availability", availability), ("restrictions", rates)):
			if changes and push_ari_changes(conn, kind, changes)["rejected"]:
				return False, "Beds24 rejected calendar values; reconcile the outbox before retrying."
	except Beds24Error as exc:
		return False, str(exc)
	return True, f"Beds24 accepted {len(availability)} inventory and {len(rates)} daily price cells."


def parse_webhook(conn, payload):
	from kamra.beds24_bookings import normalize_payload
	return normalize_payload(conn, payload)
