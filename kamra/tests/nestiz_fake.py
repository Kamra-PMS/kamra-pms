"""Nestiz in memory, for the tests: stands in for kamra.webhooks.safe_request and
keeps the rules of https://nestiz.fr/editeurs/docs that Kamra depends on - a
listing sells its units minus its bookings, a hold beyond what is left is
refused with the night and the reason, a calendar call is taken whole or not at
all, an Idempotency-Key answers the same thing twice, unknown fields are
refused, and every change to a booking raises its revision and brings it back
into GET /bookings.

`site_books`, `site_changes` and `site_cancels` play the booking sites."""

import copy
import hashlib
import hmac
import json
import re
import time
import uuid

import frappe
from frappe.utils import add_days, date_diff, nowdate

BASE = "https://nestiz.fr/api/v1/"
RANGE_FIELDS = {"date", "from", "to", "rate", "closed", "min_stay", "max_stay", "min_stay_through",
                "closed_to_arrival", "closed_to_departure"}
LISTING_FIELDS = {"name", "external_id", "property_id", "kind", "units", "beds_per_room", "max_guests",
                  "guests_included", "extra_guest_fee", "fewer_guest_discount", "linked_listing_ids"}
PER_GUEST = ("guests_included", "extra_guest_fee", "fewer_guest_discount")
STAY_FIELDS = {"arrival", "departure", "guest_name", "guest_email", "guest_phone", "adults", "children", "rooms",
               "amount", "notes", "reference"}


class Refuse(Exception):
	def __init__(self, status, code, message="", **details):
		self.status, self.code, self.message, self.details = status, code, message or code, details
		super().__init__(message or code)


class Answer:
	def __init__(self, status, body, headers=None):
		self.status_code, self.body, self.headers = status, body, headers or {}
		self.text = json.dumps(body)

	def json(self):
		return json.loads(self.text)


class FakeNestiz:
	def __init__(self, decimals=2, low=1, high=100000000):
		self.calls, self.seconds, self.key = [], 0, "nz_test_key"
		self.properties, self.listings, self.plans, self.nights = {}, {}, {}, {}
		self.bookings, self.log, self.answers, self.hooks, self.sites = {}, [], {}, {}, {}
		self.decimals, self.low, self.high = decimals, low, high
		self.failures = []  # [(regex on "METHOD path", Exception or Answer, after the call was made)]
		self.reachable = True  # whether the webhook's test call arrives
		self.peak = {}  # {(listing, night): the most rooms ever for sale to the sites}
		self.oversold = []

	# -- the transport ------------------------------------------------------

	def __call__(self, method, url, params=None, json=None, headers=None, timeout=None, **kwargs):
		assert url.startswith(BASE), url
		assert headers["Authorization"] == f"Bearer {self.key}", "Invalid API key."
		assert timeout, "every call has a time limit"
		path, body = url[len(BASE):], copy.deepcopy(json)
		self.calls.append((method, path, body if body is not None else params))
		late = None
		for n, (pattern, failure, after) in enumerate(self.failures):
			if re.search(pattern, f"{method} {path}"):
				del self.failures[n]
				if not after:
					return self._fail(failure)
				late = failure
				break
		try:
			key = headers.get("Idempotency-Key")
			if key and key in self.answers:
				asked, answer = self.answers[key]
				if asked != (path, body):
					raise Refuse(422, "idempotency_key_reused")
			else:
				answer = self._route(method, path, params or {}, body)
				if key:
					self.answers[key] = ((path, copy.deepcopy(body)), copy.deepcopy(answer))
		except Refuse as r:
			return Answer(r.status, {"error": {"code": r.code, "message": r.message, "details": r.details}})
		return self._fail(late) if late else Answer(200, copy.deepcopy(answer))

	@staticmethod
	def _fail(failure):
		if isinstance(failure, Exception):
			raise failure
		return failure

	def fail(self, pattern, failure, after=False, times=1):
		self.failures += [(pattern, failure, after)] * times

	def made(self, pattern):
		return [c for c in self.calls if re.search(pattern, f"{c[0]} {c[1]}")]

	def _route(self, method, path, params, body):
		for pattern, fn in (
			(r"GET currencies", self._currencies), (r"GET platforms", self._platforms),
			(r"(POST|GET) properties", self._properties), (r"GET properties/([^/]+)", self._property),
			(r"(POST|GET) listings", self._listings), (r"(GET|PATCH) listings/([^/]+)", self._listing),
			(r"(GET|PUT) listings/([^/]+)/calendar", self._calendar),
			(r"(GET|POST) listings/([^/]+)/rate_plans", self._rate_plans),
			(r"PATCH listings/([^/]+)/rate_plans/([^/]+)", self._rate_plan),
			(r"(PUT) listings/([^/]+)/rate_plans/([^/]+)/calendar", self._calendar),
			(r"(GET|POST) listings/([^/]+)/channels", self._channels),
			(r"(GET|POST|PUT|DELETE) listings/([^/]+)/channels/([^/]+)(?:/([^/]+))?", self._channel),
			(r"GET bookings", self._feed), (r"POST bookings", self._book),
			(r"PATCH bookings/([^/]+)", self._patch), (r"POST bookings/([^/]+)/cancel", self._cancel),
			(r"POST bookings/([^/]+)/(release|no_show)", self._release),
			(r"(GET|POST) webhooks", self._webhooks), (r"(PATCH|DELETE) webhooks/([^/]+)", self._webhook),
			(r"POST webhooks/([^/]+)/test", self._ping)):
			m = re.fullmatch(pattern, f"{method} {path}")
			if m:
				args = [g for g in m.groups()]
				return fn(*args, params=params, body=body)
		raise AssertionError(f"Nestiz has no {method} {path}")

	@staticmethod
	def _only(body, allowed, required=()):
		for field in body or {}:
			if field not in allowed:
				raise Refuse(422, "invalid_request", f"unknown field {field}", allowed=sorted(allowed))
		for field in required:
			if (body or {}).get(field) in (None, ""):
				raise Refuse(422, "invalid_request", f"{field} is required", field=field)

	def _need(self, store, key):
		if key not in store:
			raise Refuse(404, "not_found")
		return store[key]

	# -- properties, listings, plans ------------------------------------------

	def _currencies(self, params, body):
		code = next(iter(self.properties.values()), {}).get("currency")
		return {"object": "list", "data": [{"object": "currency", "code": code, "decimals": self.decimals,
		                                    "rate_bounds": {"min": self.low, "max": self.high}}]}

	def _properties(self, method, params, body):
		if method == "GET":
			found = [p for p in self.properties.values() if params.get("external_id") in (None, p["external_id"])]
			return {"data": found, "has_more": False}
		self._only(body, {"name", "type", "external_id", "city", "country", "currency", "timezone", "messaging"}, ["name"])
		assert re.fullmatch(r"[A-Z]{2}", body["country"]) and "/" in body["timezone"]
		if any(p["external_id"] == body["external_id"] for p in self.properties.values()):
			raise Refuse(409, "conflict", "external_id already in use")
		p = dict(body, id=str(uuid.uuid4()), object="property")
		self.properties[p["id"]] = p
		return p

	def _property(self, pid, params, body):
		return self._need(self.properties, pid)

	def _listings(self, method, params, body):
		if method == "GET":
			self._only(params, {"external_id", "property_id", "limit", "cursor"})
			found = [x for x in self.listings.values() if params.get("external_id") in (None, x["external_id"])
			         and params.get("property_id") in (None, x["property_id"])]
			at, limit = int(params.get("cursor") or 0), 2  # short pages: several are read
			more = at + limit < len(found)
			return {"data": found[at:at + limit], "has_more": more, "next_cursor": str(at + limit) if more else None}
		self._only(body, LISTING_FIELDS, ["name"])
		if any(x["external_id"] == body["external_id"] for x in self.listings.values()):
			raise Refuse(409, "conflict", "external_id already in use")
		self._check_listing(body)
		x = {"units": 1, "max_guests": 2, "guests_included": None, "extra_guest_fee": 0, "fewer_guest_discount": 0, **body, "id": str(uuid.uuid4()), "object": "listing"}
		self.listings[x["id"]] = x
		self.plans[x["id"]], self.nights[x["id"]] = {}, {"standard": {}}
		return x

	def _check_listing(self, body):
		if not 1 <= body.get("units", 1) <= 50:
			raise Refuse(422, "invalid_request", "units must be between 1 and 50", field="units")
		if not 1 <= body.get("max_guests", 1) <= 30 or len(body.get("name") or "x") > 120:
			raise Refuse(422, "invalid_request", "max_guests must be between 1 and 30", field="max_guests")
		for field in PER_GUEST[1:]:
			if body.get(field) is not None and not 0 <= body[field] <= self.high / 4:
				raise Refuse(422, "invalid_request", f"{field} must be at most {self.high / 4}.", field=field)
			if round(body.get(field) or 0, self.decimals) != (body.get(field) or 0):
				raise Refuse(422, "invalid_request", f"{field} has too many decimals", field=field)

	def _listing(self, method, listing, params, body):
		x = self._need(self.listings, listing)
		if method == "PATCH":
			self._only(body, LISTING_FIELDS - {"property_id", "kind"})
			self._check_listing(body)
			if "units" in body and any(self.booked(listing, n) > body["units"] for n in self._future(listing)):
				raise Refuse(409, "conflict", "a night has more bookings than that")
			x.update(body)
			if x["guests_included"] == x["max_guests"]:
				x["extra_guest_fee"] = 0  # can never apply
			if not (x["extra_guest_fee"] or x["fewer_guest_discount"]):
				x["guests_included"] = None
			self._look()
		return x

	def _rate_plans(self, method, listing, params, body):
		self._need(self.listings, listing)
		if method == "GET":
			return {"data": [{"id": "standard", "name": "Standard", "kind": "standard"}, *self.plans[listing].values()]}
		self._only(body, {"name", "kind", "parent_rate_plan_id", "adjustment", "inherit", "meal_type"}, ["name"])
		if len(self.plans[listing]) >= 9:
			raise Refuse(422, "invalid_request", "10 plans at most")
		p = {"id": str(uuid.uuid4()), "object": "rate_plan", **body}
		self.plans[listing][p["id"]] = p
		self.nights[listing][p["id"]] = {}
		return p

	def _rate_plan(self, listing, plan, params, body):
		self._only(body, {"name", "kind", "parent_rate_plan_id", "adjustment", "inherit", "meal_type", *PER_GUEST})
		self._check_listing({k: v for k, v in body.items() if k != "name"})
		p = self._need(self.plans[listing], plan)
		p.update(body)
		return p

	def price(self, listing, night, plan="standard", adults=2):
		"""What a site asks for a room that night."""
		terms = self.listings[listing] if plan == "standard" else self.plans[listing][plan]
		if terms.get("guests_included") is None:
			terms = self.listings[listing]
		more = adults - (terms["guests_included"] or adults)
		return round(self.nights[listing][plan][night]["rate"] + (
			more * (terms["extra_guest_fee"] or 0) if more > 0 else more * (terms["fewer_guest_discount"] or 0)), 2)

	# -- the calendar -----------------------------------------------------------

	def _calendar(self, method, listing, plan="standard", params=None, body=None):
		self._need(self.listings, listing)
		nights = self._need(self.nights[listing], plan)
		if method == "GET":
			days = [str(add_days(params["from"], i)) for i in range(date_diff(params["to"], params["from"]) + 1)]
			return {"data": [{"date": d, "rate": nights.get(d, {}).get("rate"), "closed": bool(nights.get(d, {}).get("closed")),
			                  "units": self.listings[listing]["units"], "booked": self.booked(listing, d),
			                  "available": self.for_sale(listing, d),
			                  "rate_plans": {p: n[d]["rate"] for p, n in self.nights[listing].items() if n.get(d, {}).get("rate")}}
			                 for d in days]}
		self._only(body, {"ranges"}, ["ranges"])
		assert len(body["ranges"]) <= 500, "500 ranges at most"
		new = copy.deepcopy(nights)
		for i, r in enumerate(body["ranges"]):
			self._check_range(i, r)
			start, end = r.get("date") or r["from"], r.get("date") or r["to"]
			for n in range(date_diff(end, start) + 1):
				new.setdefault(str(add_days(start, n)), {}).update(
					{k: v for k, v in r.items() if k not in ("date", "from", "to")})
		self.nights[listing][plan] = new
		self._look()
		return {"object": "calendar_update"}

	def _check_range(self, i, r):
		def no(field, why):
			raise Refuse(422, "invalid_request", f"ranges[{i}].{field} {why}. Nothing was changed.", index=i, field=field)
		for field in r:
			if field not in RANGE_FIELDS:
				no(field, "is unknown")
		if not (bool(r.get("date")) ^ bool(r.get("from") and r.get("to"))):
			no("date", "or from and to")
		start, end = r.get("date") or r["from"], r.get("date") or r["to"]
		if end < start or end < nowdate() or start > str(add_days(nowdate(), 730)):
			no("from", "is outside the window")
		if "rate" in r:
			if isinstance(r["rate"], str) or not self.low <= r["rate"] <= self.high:
				no("rate", f"must be between {self.low} and {self.high}")
			if round(r["rate"], self.decimals) != r["rate"]:
				no("rate", f"has more than {self.decimals} decimals")
		for field, most in (("min_stay", 90), ("max_stay", 730), ("min_stay_through", 90)):
			if r.get(field) is not None and not 1 <= r[field] <= most:
				no(field, f"must be between 1 and {most}")
		for field in ("closed", "closed_to_arrival", "closed_to_departure"):
			if field in r and not isinstance(r[field], bool):
				no(field, "must be true or false")

	# -- bookings -----------------------------------------------------------------

	def live(self, listing=None, direct=None):
		return [b for b in self.bookings.values() if b["status"] == "confirmed" and listing in (None, b["listing_id"])
		        and (direct is None or (b["platform"] == "direct") == direct)]

	def _future(self, listing):
		return {str(add_days(b["arrival"], i)) for b in self.live(listing)
		        for i in range(date_diff(b["departure"], b["arrival"]))} - {"", None}

	def booked(self, listing, night, but=None):
		return sum(b["rooms"] for b in self.live(listing) if b["id"] != but and b["arrival"] <= night < b["departure"]
		           and night not in ((b.get("release") or {}).get("released_nights") or []))

	def for_sale(self, listing, night):
		n = self.nights[listing]["standard"].get(night, {})
		if not n.get("rate") or n.get("closed"):
			return 0
		return max(self.listings[listing]["units"] - self.booked(listing, night), 0)

	def _look(self):
		"""What a site could have sold at this very moment."""
		for listing in self.listings:
			for night in self.nights[listing]["standard"]:
				self.peak[(listing, night)] = max(self.peak.get((listing, night), 0), self.for_sale(listing, night))

	def _room_left(self, b, rooms, arrival, departure):
		units = self.listings[b["listing_id"]]["units"]
		if rooms > units:
			raise Refuse(409, "not_available", "more rooms than the listing has", reason="rooms")
		for i in range(date_diff(departure, arrival)):
			night = str(add_days(arrival, i))
			booked = self.booked(b["listing_id"], night, but=b.get("id"))
			if night >= nowdate() and booked + rooms > units:
				raise Refuse(409, "not_available", f"{night} is booked", date=night, reason="booked", units=units,
				             booked=booked, available=units - booked, requested=rooms, booking_ids=[])

	def _touch(self, b, **values):
		b.update(values, revision=b["revision"] + 1)
		b["nights"] = date_diff(b["departure"], b["arrival"])
		self.log = [i for i in self.log if i != b["id"]] + [b["id"]]
		self.seconds += 1
		b["updated_at"] = self.seconds
		self._look()
		return b

	def _stay(self, listing, arrival, departure, rooms, **extra):
		b = {"id": str(uuid.uuid4()), "object": "booking", "mode": "test", "listing_id": listing,
		     "property_id": self.listings[listing]["property_id"], "status": "confirmed", "arrival": str(arrival),
		     "departure": str(departure), "rooms": rooms, "revision": 0, **extra}
		self._room_left(b, rooms, b["arrival"], b["departure"])
		self.bookings[b["id"]] = b
		return self._touch(b)

	def _dates(self, arrival, departure):
		if departure <= arrival or departure <= nowdate():
			raise Refuse(422, "invalid_request", "departure must be after today", field="departure")
		if date_diff(departure, arrival) > 90:  # not in its documentation
			raise Refuse(422, "invalid_request", "At most 90 nights.", field="departure")

	def _book(self, params, body):
		self._only(body, STAY_FIELDS | {"listing_id"}, ["listing_id", "arrival", "departure", "guest_name"])
		self._need(self.listings, body["listing_id"])
		self._dates(body["arrival"], body["departure"])
		assert len(body.get("reference") or "") <= 64
		return self._stay(body["listing_id"], body["arrival"], body["departure"], body.get("rooms", 1), platform="direct",
		                  ota_reservation_code=body.get("reference"), guest={"name": body["guest_name"]}, amount=None)

	def _patch(self, bid, params, body):
		self._only(body, STAY_FIELDS)
		b = self._need(self.bookings, bid)
		if b["platform"] != "direct":
			raise Refuse(409, "not_direct")
		if b["status"] != "confirmed":
			raise Refuse(409, "conflict", "cancelled")
		new = {k: body.get(k, b[k]) for k in ("arrival", "departure", "rooms")}
		self._dates(new["arrival"], new["departure"])
		self._room_left(b, new["rooms"], new["arrival"], new["departure"])
		return self._touch(b, **new)

	def _cancel(self, bid, params, body):
		b = self._need(self.bookings, bid)
		if b["platform"] != "direct":
			raise Refuse(409, "not_direct")
		return b if b["status"] == "cancelled" else self._touch(b, status="cancelled")

	def _release(self, bid, what, params, body):
		"""As the real one answers, looked at with its test key."""
		b = self._need(self.bookings, bid)
		kind, today = ("no_show" if what == "no_show" else body["kind"]), nowdate()
		nights = [str(add_days(b["arrival"], i)) for i in range(date_diff(b["departure"], b["arrival"]))]
		gone = set((b.get("release") or {}).get("released_nights") or [])
		if kind == "no_show":
			assert body == {"report_to_platform": False}, "the site would be told"
			if today < b["arrival"]:
				raise Refuse(409, "too_early")
			more = set(nights)
		elif kind == "wont_come":
			if today >= b["arrival"]:
				raise Refuse(409, "too_late")
			more = set(nights)
		else:
			if not b["arrival"] < body["date"] < b["departure"] or body["date"] < today:
				raise Refuse(422, "invalid_request", "date must be between", field="date")
			more = {n for n in nights if (n >= body["date"] if kind == "early_departure" else n < body["date"])}
		if more <= gone and kind != "no_show":
			raise Refuse(409, "conflict", "already released")
		return self._touch(b, no_show=kind == "no_show", release={
			"kind": kind, "released_nights": sorted(gone | more), "reported_to_platform": False, "fees_waived": None})

	def _feed(self, params, body):
		self._only(params, {"limit", "cursor", "listing_id", "property_id", "status", "updated_since"})
		assert 1 <= params.get("limit", 50) <= 100
		after = int(params.get("cursor") or 0)
		found = [b for b in (self.bookings[i] for i in self.log) if b["updated_at"] > after
		         and params.get("property_id") in (None, b["property_id"])]
		page = found[:3]  # short pages: several are read
		return {"data": page, "has_more": len(found) > 3, "next_cursor": str(page[-1]["updated_at"]) if page else params.get("cursor")}

	# -- what the booking sites do ----------------------------------------------

	def site_books(self, listing, arrival, departure, rooms=1, platform="booking", amount=300.0, **extra):
		"""None when the site could not have sold it."""
		nights = [str(add_days(arrival, i)) for i in range(date_diff(departure, arrival))]
		if any(self.for_sale(listing, n) < rooms for n in nights):
			return None
		b = {"platform": platform, "ota_reservation_code": "OTA" + uuid.uuid4().hex[:8].upper(), "amount": amount,
		     "currency": next(iter(self.properties.values()))["currency"], "adults": 2, "children": 0, "infants": 0,
		     "guest": {"name": "Jane Martin", "email": "jane@example.com", "phone": ""}, "notes": None,
		     "rate_plan_id": "standard", "payment": {"collected_by": "property", "platform_commission": None},
		     "price": {"nights": [{"date": n, "amount": round(amount / len(nights), 2)} for n in nights]},
		     "totals": {"guest_total": None, "host_payout": None}, **extra}
		return self._stay(listing, arrival, departure, rooms, **b)

	def site_changes(self, b, **values):
		new = {k: str(values.get(k, b[k])) for k in ("arrival", "departure")}
		rooms = values.get("rooms", b["rooms"])
		mine = {str(add_days(b["arrival"], i)) for i in range(date_diff(b["departure"], b["arrival"]))}
		for i in range(date_diff(new["departure"], new["arrival"])):
			n = str(add_days(new["arrival"], i))
			if self.for_sale(b["listing_id"], n) + (b["rooms"] if n in mine else 0) < rooms:
				return None
		return self._touch(b, **{**values, **new, "rooms": rooms})

	def site_cancels(self, b):
		return self._touch(b, status="cancelled")

	def site_moves_room(self, b, listing):
		"""The guest changes room type: cancelled here, new there, same number."""
		if any(self.for_sale(listing, str(add_days(b["arrival"], i))) < b["rooms"]
		       for i in range(date_diff(b["departure"], b["arrival"]))):
			return None
		self._touch(b, status="cancelled")
		keep = {k: copy.deepcopy(v) for k, v in b.items() if k not in (
			"id", "listing_id", "status", "revision", "updated_at", "arrival", "departure", "rooms", "property_id", "nights",
			"object", "mode")}
		return self._stay(listing, b["arrival"], b["departure"], b["rooms"], **keep)

	# -- webhooks -------------------------------------------------------------------

	def _webhooks(self, method, params, body):
		if method == "GET":
			return {"data": [{k: v for k, v in h.items() if k != "secret"} for h in self.hooks.values()]}
		self._only(body, {"url", "events"}, ["url"])
		if not body["url"].startswith("https://"):
			raise Refuse(422, "invalid_request", "url must be a public https URL", field="url")
		if len(self.hooks) >= 5:
			raise Refuse(409, "conflict", "5 webhooks at most")
		h = {"id": str(uuid.uuid4()), "object": "webhook", "enabled": True, "secret": "whsec_" + uuid.uuid4().hex, **body}
		self.hooks[h["id"]] = h
		return h

	def _webhook(self, method, hid, params, body):
		h = self._need(self.hooks, hid)
		if method == "DELETE":
			del self.hooks[hid]
			return {"deleted": True}
		self._only(body, {"url", "events", "enabled"})
		h.update(body)
		return {k: v for k, v in h.items() if k != "secret"}

	def _ping(self, hid, params, body):
		h = self._need(self.hooks, hid)
		try:
			arrived = self.reachable and bool(self.deliver(h, "ping", {}))
		except frappe.AuthenticationError:
			arrived = False
		return {"delivered": arrived}

	@staticmethod
	def sign(secret, raw, at=None):
		t = int(at or time.time())
		return f"t={t},v1={hmac.new(secret.encode(), f'{t}.'.encode() + raw, hashlib.sha256).hexdigest()}"

	def deliver(self, hook, kind, data, at=None, secret=None):
		"""POST one event to Kamra's webhook, as Nestiz does."""
		raw = json.dumps({"id": "evt_" + uuid.uuid4().hex, "object": "event", "type": kind, "mode": "test", "data": data}).encode()
		return post_webhook(raw, self.sign(secret or hook["secret"], raw, at))

	# -- booking sites ------------------------------------------------------------

	def _platforms(self, params, body):
		return {"data": [
			{"channel": "booking", "name": "Booking.com", "main": True, "connection": "property_id", "credentials": [], "connectivity_provider": "CM"},
			{"channel": "tiket", "name": "Tiket.com", "connection": "property_id", "credentials": []},
			{"channel": "airbnb", "name": "Airbnb", "main": True, "connection": "oauth", "credentials": []},
			{"channel": "hotelspecials", "name": "HotelSpecials", "connection": "property_id",
			 "credentials": [{"key": "username", "secret": False}, {"key": "password", "secret": True}]},
			{"channel": "vrbo", "name": "Vrbo", "connection": "account", "credentials": []},
			{"channel": "google", "name": "Google", "connection": "listing_content", "credentials": []}]}

	def _channels(self, method, listing, params, body):
		self._need(self.listings, listing)
		if method == "GET":
			return {"data": [c for (where, _c), c in self.sites.items() if where == listing]}
		channel = body["channel"]
		self._only(body, {"channel", "return_url"} if channel == "airbnb" else {"channel", "hotel_id", "credentials"},
		           [] if channel == "airbnb" else ["hotel_id"])
		old = self.sites.get((listing, channel))
		if old and old["status"] == "connected":
			raise Refuse(409, "already_connected")
		c = {"object": "channel", "channel": channel, "error": None, "maps": {}, "rate_plan_id": "standard",
		     "status": "authorizing" if channel == "airbnb" and not (old and old["status"] == "authorized") else "authorized"}
		if c["status"] == "authorizing":
			c["authorization_url"] = "https://www.airbnb.com/oauth"
		self.sites[(listing, channel)] = c
		return c

	def _channel(self, method, listing, channel, action, params, body):
		c = self._need(self.sites, (listing, channel))
		if method == "DELETE" and not action:
			c["status"] = "disconnected"
			return {"deleted": True}
		options = [{"id": f"{room}-{rate}", "title": f"{room} · {rate}", "readonly": rate == "locked", "supported": True,
		            "listing_id": None} for room in ("Double", "Suite") for rate in ("flexible", "non-refundable", "locked")]
		if (method, action) == ("GET", "options"):
			if c["status"] not in ("authorized", "connected"):
				raise Refuse(409, "not_authorized_yet", "the property has not accepted us yet")
			return {"data": options}
		if (method, action) == ("PUT", "rate_plan"):
			if body["rate_plan_id"] != "standard" and body["rate_plan_id"] not in self.plans[listing]:
				raise Refuse(404, "not_found")
			c["rate_plan_id"] = body["rate_plan_id"]
			return c
		if (method, action) == ("POST", "activate"):
			self._only(body, {"option_id", "import_calendar"}, ["option_id"])
			if not any(n.get("rate") for n in self.nights[listing][c["rate_plan_id"]].values()):
				raise Refuse(409, "no_rates")
			if any((listing, channel) != k and k[1] == channel and body["option_id"] in s["maps"].values() for k, s in self.sites.items()):
				raise Refuse(409, "conflict", "this room is taken by another room type")
			c.update(status="connected", maps={c["rate_plan_id"]: body["option_id"]})
			return c
		if (method, action) == ("POST", "rate_mappings"):
			if c["status"] != "connected":
				raise Refuse(409, "not_connected")
			if body["rate_plan_id"] not in self.plans[listing] or body["rate_plan_id"] in c["maps"]:
				raise Refuse(409, "conflict")
			c["maps"][body["rate_plan_id"]] = body["option_id"]
			return c
		raise AssertionError(f"Nestiz has no {method} …/channels/{channel}/{action}")


def post_webhook(raw: bytes, signature: str | None):
	"""The endpoint as Nestiz reaches it: a guest's POST with a raw body."""
	from frappe.app import make_form_dict
	from werkzeug.test import EnvironBuilder
	headers = {"Nestiz-Signature": signature} if signature else {}
	request = EnvironBuilder(method="POST", path="/api/method/kamra.channels.nestiz.webhook", data=raw,
	                         content_type="application/json", headers=headers).get_request()
	before = getattr(frappe.local, "request", None), frappe.local.form_dict, frappe.session.user
	frappe.local.request = request
	make_form_dict(request)
	frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- test fixture: the endpoint's real caller
	try:
		return frappe.call("kamra.channels.nestiz.webhook", **frappe.form_dict)
	finally:
		frappe.set_user(before[2])  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.request, frappe.local.form_dict = before[0], before[1]
