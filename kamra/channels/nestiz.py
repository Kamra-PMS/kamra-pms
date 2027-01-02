"""Nestiz adapter - https://nestiz.fr/editeurs/docs

API-only channel manager (Booking.com, Airbnb, Expedia, Agoda, Trip.com...):
there is no Nestiz screen, so the rooms are created and the booking sites
connected from Kamra. The hotel brings its own Nestiz account; api_key is its
key (nz_test_ or nz_live_), external_property_id the Nestiz property, which
create_rooms fills in. A mapping's external_room_id is a Nestiz listing (one
per room type) and its external_rate_id "<listing>" for the listing's own
price or "<listing>:<plan>" for a rate plan.

Prices, restrictions and availability go out through the ARI outbox
(kamra.channel_ari), bookings land through kamra.channel_manager. What is
particular to Nestiz, and lives here:

Availability. Nestiz takes no "rooms left": it sells a listing's units minus
its bookings. Kamra therefore holds the rooms the sites may not sell as direct
bookings with no guest in them. For a night, `availability` is what the sites
may fill in all: the rooms left for them in Kamra plus the ones their own
bookings already took; the rest of the units is held. A booking Nestiz has and
Kamra does not know yet is thus never sold twice.

Price by number of guests. Nestiz has one price a night, for the guests
included, and two amounts per rate plan for all its nights: what each guest
more adds and each one fewer takes off. Kamra prices one night in GUEST_NIGHTS
for one adult fewer and one more as well and sends the differences; where the
nights disagree, the one most of them have.

Bookings. Each one Kamra read, holds included, is kept in Channel ARI State
(kind "bookings") with its revision, in the transaction that saves the stay:
an older or repeated delivery changes nothing, in whatever order they come.
They arrive by webhook (this module's `webhook`, signed) and are read again
from GET /bookings, from the last cursor, in case one was lost.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from collections import Counter
from contextlib import contextmanager
from decimal import ROUND_HALF_UP, Decimal

import frappe
from frappe import _
from frappe.utils import add_days, cint, date_diff, get_url, getdate, nowdate

from kamra.authz import require_perm
from kamra.pricing import price_cache

DEFAULT_ENDPOINT = "https://nestiz.fr/api/v1"
STANDARD = "Standard"  # the rate plan every listing has: its own price
MAX_UNITS, MAX_PLANS, MAX_RANGES, MAX_REFUSED = 50, 10, 500, 20
MAX_NIGHTS = 90  # of a direct booking: refused beyond, though not documented
EVENTS = ["booking.created", "booking.updated", "booking.cancelled", "booking.unmapped",
          "channel.updated", "channel.warning", "channel.rate_error", "channel.listing_disconnected"]
WEBHOOK_PATH = "/api/method/kamra.channels.nestiz.webhook"
_CURSOR = "cursor"
_PER_GUEST = ("extra_guest_fee", "fewer_guest_discount")
GUESTS = "#guests"  # after a rate id in the outbox: the plan's amounts per guest
GUEST_NIGHTS = 5  # a multiple of 7 would only ever see one day of the week
_CHANNEL_NAMES = {"booking": "Booking.com", "trip": "Trip.com", "tiket": "Tiket.com", "other": "OTA"}  # until Nestiz says
# these send what the hotel receives, not what the guest paid (Nestiz docs, totals)
_SENDS_PAYOUT = ("airbnb", "agoda")


class NestizError(Exception):
	"""A non-2xx answer. `retry_after` is set when the same call will pass a
	little later: the outbox pauses instead of failing the change."""

	def __init__(self, status: int, detail: str, code: str = "", details: dict | None = None,
	             retry_after: int | None = None):
		self.status, self.code, self.details, self.retry_after = status, code, details or {}, retry_after
		self.detail = str(detail or code or "")[:300]
		super().__init__(f"Nestiz {status}: {self.detail}")

	@property
	def refused(self) -> bool:
		"""This item was refused; the account and the other items are fine."""
		return self.status in (404, 409, 422) and self.retry_after is None


def _call(conn, method: str, path: str, *, params: dict | None = None, payload=None,
          key: str | None = None) -> dict:
	"""One call: the JSON of a 2xx, NestizError otherwise (status 0 for a
	timeout or a dropped connection). `key` makes a POST safe to repeat.
	120 calls a minute are allowed: a worker that sends a whole hotel waits
	the minute out, a person's click does not."""
	import requests

	from kamra.webhooks import safe_request
	headers = {"Authorization": f"Bearer {conn.get_password('api_key', raise_exception=False) or ''}"}
	if key:
		headers["Idempotency-Key"] = key
	url = f"{(conn.endpoint or DEFAULT_ENDPOINT).rstrip('/')}/{path}"
	waited = 0
	while True:
		try:
			res = safe_request(method, url, params=params, json=payload, headers=headers, timeout=30)
		except (requests.Timeout, requests.ConnectionError) as exc:
			raise NestizError(0, f"{type(exc).__name__}: {exc}") from None
		try:
			body = res.json()
		except ValueError:
			body = {}
		body = body if isinstance(body, dict) else {}
		if 200 <= res.status_code < 300:
			return body
		err = body.get("error") if isinstance(body.get("error"), dict) else {}
		wait = None
		if res.status_code == 429:
			wait = max(cint((res.headers or {}).get("Retry-After")), 1)
			if wait <= 60 and waited < 120 and not getattr(frappe.local, "request", None):
				time.sleep(wait)
				waited += wait
				continue
		elif err.get("code") in ("request_in_progress", "calendar_syncing"):
			wait = 30
		raise NestizError(res.status_code, err.get("message") or res.text, err.get("code") or "",
		                  err.get("details"), wait)


def _pages(conn, path: str, params: dict) -> list[dict]:
	items, cursor = [], None
	while True:
		body = _call(conn, "GET", path, params=dict(params, limit=100, **({"cursor": cursor} if cursor else {})))
		items += body.get("data") or []
		if not body.get("has_more") or body.get("next_cursor") in (None, cursor):
			return items
		cursor = body["next_cursor"]


# ---------------------------------------------------------------------------
# What Kamra knows of Nestiz's bookings (Channel ARI State, kind "bookings")
# ---------------------------------------------------------------------------

def _load(conn, external_id: str, lock: bool = False) -> dict:
	from kamra.channel_ari import _state_name
	return json.loads(frappe.db.get_value("Channel ARI State", _state_name(conn.name, "bookings", external_id),
	                                      "sent_values", for_update=lock) or "{}")


def _store(conn, external_id: str, values: dict) -> None:
	"""Callers hold the property's inventory lock, or are the only writer."""
	from kamra.channel_ari import _state_name
	name, text = _state_name(conn.name, "bookings", external_id), json.dumps(values, sort_keys=True)
	if frappe.db.get_value("Channel ARI State", name, "name", for_update=True):
		frappe.db.set_value("Channel ARI State", name, "sent_values", text)
	else:
		frappe.get_doc({"doctype": "Channel ARI State", "connection": conn.name, "kind": "bookings",
		                "external_id": external_id, "sent_values": text}).insert(ignore_permissions=True)


def _ledger(conn, lock: bool = False) -> dict[str, dict]:
	"""{booking id: {listing, from, to, rooms, revision, live, hold, ref, seen, released}}.
	`lock` reads what others committed since this transaction began."""
	rows = frappe.db.get_values("Channel ARI State", {"connection": conn.name, "kind": "bookings"},
	                            ["external_id", "sent_values"], as_dict=True, for_update=lock)
	ledger = {r.external_id: json.loads(r.sent_values or "{}") for r in rows or []}
	return {i: b for i, b in ledger.items() if "revision" in b}


def _entry(b: dict, ref: str = "", seen: str = "") -> dict:
	return {"listing": b.get("listing_id"), "from": b.get("arrival"), "to": b.get("departure"),
	        "rooms": cint(b.get("rooms")) or 1, "revision": cint(b.get("revision")),
	        "live": b.get("status") != "cancelled", "hold": _is_hold(b), "ref": ref, "seen": seen,
	        "released": (b.get("release") or {}).get("released_nights") or []}


def _is_hold(b: dict) -> bool:
	return b.get("platform") == "direct" and str(b.get("ota_reservation_code") or "").startswith("kamra-")


def _keep(conn, b: dict, ref: str = "", seen: str = "") -> dict:
	"""Record a booking as Nestiz just answered it (or announced it), unless a
	later revision is known. Commits: what Nestiz holds or gave back must be
	known here whatever happens next."""
	from kamra.kamra.doctype.reservation.reservation import lock_property_for_inventory
	lock_property_for_inventory(conn.property)
	known, entry = _load(conn, b["id"], lock=True), _entry(b, ref, seen)
	if not known or known["revision"] < entry["revision"]:
		_store(conn, b["id"], entry)
	else:
		entry = known
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- a change made at Nestiz is recorded before the next call
	return entry


def _nights(booking: dict) -> list[str]:
	"""The nights a booking takes, from today on."""
	start = max(booking["from"], nowdate())
	nights = [str(add_days(start, i)) for i in range(date_diff(booking["to"], start))]
	return [d for d in nights if d not in (booking.get("released") or [])]


def _taken(ledger: dict, listing: str, hold: bool) -> Counter:
	"""{night: rooms} of the listing that our holds, or the sites' bookings, take."""
	out = Counter()
	for b in ledger.values():
		if b["live"] and b["hold"] == hold and b["listing"] == listing:
			for night in _nights(b):
				out[night] += b["rooms"]
	return out


# ---------------------------------------------------------------------------
# Out: prices, restrictions and availability (kamra.channel_ari)
# ---------------------------------------------------------------------------

def _listed(conn, path: str, key: str, value: str) -> dict:
	"""{key: value} of a list Nestiz rarely changes, kept for a day; {} when it
	does not answer."""
	known = frappe.cache.get_value(f"nestiz_list::{path}")
	if known is None:
		try:
			known = {row.get(key): row.get(value) for row in _call(conn, "GET", path).get("data") or []}
		except NestizError:
			known = {}
		frappe.cache.set_value(f"nestiz_list::{path}", known, expires_in_sec=86400 if known else 600)
	return known


def _decimals(conn) -> int:
	"""The decimals Nestiz takes in the property's currency."""
	from kamra.ledger import home_digits
	currency = frappe.db.get_value("Property", conn.property, "currency")
	return min(cint(_listed(conn, "currencies", "code", "decimals").get(currency, home_digits(conn.property))), 2)


def _included(room_type: str | None) -> int:
	"""The guests a room type's price is for."""
	return cint(frappe.db.get_value("Room Type", room_type, "base_occupancy")) or 2


def _most(room_type) -> int:
	"""The most guests it takes."""
	return min(max(cint(room_type.max_total_occupants), cint(room_type.adults_capacity), _included(room_type.name)), 30)


def _per_guest(conn, cells: dict, digits: int) -> dict:
	"""{rate id + GUESTS: {night: what a guest more adds and one fewer takes
	off}}, markup included. Nights go by GUEST_NIGHTS and have the amounts of
	the last one; none when it has no price or the room takes one guest."""
	from kamra.channel_ari import _mark_up, _night_rates
	from kamra.channel_manager import _mappings
	priced, out = {}, {}
	for m in _mappings(conn.name):
		room = frappe.db.get_value("Room Type", m.room_type, ["name", "adults_capacity", "max_total_occupants"], as_dict=True)
		if not room or m.external_rate_id not in cells:
			continue
		at = _included(room.name)
		m.occupancies = ",".join(str(n) for n in (at - 1, at, at + 1) if 1 <= n <= _most(room))
		for last in {_last(date) for date in cells[m.external_rate_id]}:
			rates = _night_rates(conn.property, m, last)
			if isinstance(rates, list):
				priced.setdefault(m.external_rate_id, {})[last] = {"rates": rates, "at": at}
	_mark_up(conn.name, priced)
	for rate_id, nights in priced.items():
		for date in cells[rate_id]:
			if night := nights.get(_last(date)):
				by = {r["occupancy"]: _amount(r["rate"], digits) for r in night["rates"]}
				rate = by[night["at"]]
				out.setdefault(rate_id + GUESTS, {})[date] = {
					"extra_guest_fee": max(by.get(night["at"] + 1, rate) - rate, Decimal(0)),
					"fewer_guest_discount": max(rate - by.get(night["at"] - 1, rate), Decimal(0))}
	return out


def _last(date: str) -> str:
	return str(add_days(date, -getdate(date).toordinal() % GUEST_NIGHTS))


def _amount(value, digits: int) -> Decimal:
	return Decimal(str(value)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)


def _night(date: str, cell: dict, digits: int) -> dict:
	"""One night's price and rules as Nestiz names them. Nestiz has no cut-off
	nor maximum advance: the nights they cover are closed (and looked at again
	every night, by the sweep)."""
	ahead = date_diff(date, nowdate())
	out = {"closed": bool(cell["stop_sell"] or ahead < cell.get("availability_offset", 0)
	                      or ahead > cell.get("max_availability", ahead))}
	if cell.get("rate") is not None:
		out["rate"] = _amount(cell["rate"], digits)
	if "min_stay_arrival" in cell:
		out.update(min_stay=min(cell["min_stay_arrival"], 90), max_stay=min(cell["max_stay"], 730) or None,
		           closed_to_arrival=bool(cell["closed_to_arrival"]),
		           closed_to_departure=bool(cell["closed_to_departure"]))
	return out


@price_cache
def ari_cells(conn, kind: str, cells: dict) -> dict:
	"""Kamra's cells in Nestiz's terms, before the outbox compares them with
	what was last sent (see the module docstring for `availability`)."""
	if kind == "availability":
		ledger = _ledger(conn)
		for listing, nights in cells.items():
			sold = _taken(ledger, listing, hold=False)
			for date, cell in nights.items():
				cell["availability"] += sold[date]
		return cells
	digits = _decimals(conn)
	return {rate_id: {date: _night(date, cell, digits) for date, cell in nights.items()}
	        for rate_id, nights in cells.items()} | _per_guest(conn, cells, digits)


def push_ari_changes(conn, kind: str, changes: list[dict]) -> dict:
	"""The outbox's send (see kamra.channels): what Nestiz refused is returned
	under `rejected` and the rest stands; a refused key, a spent quota or no
	answer raises and the whole change is tried again."""
	send = _push_availability if kind == "availability" else _push_restrictions
	return {"task_ids": [], "rejected": send(conn, changes), "wait": 0}


def _push_restrictions(conn, changes: list[dict]) -> list[dict]:
	rejected, by_rate = [], {}
	for change in changes:
		by_rate.setdefault(change["external_id"], []).append(change)
	for rate_id, items in by_rate.items():
		rejected += (_put_per_guest if rate_id.endswith(GUESTS) else _put_calendar)(conn, rate_id, items)
	return rejected


def _put_per_guest(conn, key: str, items: list[dict]) -> list[dict]:
	"""A plan's amounts per guest: those most of its nights have, the ones
	sent before included."""
	from kamra.channel_ari import _expand, _load_sent
	nights = dict(_load_sent(conn.name, "restrictions").get(key) or {})
	for date, changed in _expand(items)[key].items():
		nights[date] = {**nights.get(date, {}), **changed}
	usual = Counter(tuple(float(v[f]) for f in _PER_GUEST) for date, v in nights.items() if date >= nowdate())
	rate_id = key.removesuffix(GUESTS)
	listing, _sep, plan = rate_id.partition(":")
	room_type = frappe.db.get_value("Channel Room Mapping", {"connection": conn.name, "external_rate_id": rate_id}, "room_type")
	try:
		_call(conn, "PATCH", f"listings/{listing}" + (f"/rate_plans/{plan}" if plan else ""), payload={
			"guests_included": _included(room_type), **dict(zip(_PER_GUEST, usual.most_common(1)[0][0], strict=True))})
	except NestizError as exc:
		if not exc.refused:
			raise
		return [dict(c, reasons={str(exc.details.get("field") or "guests_included"): [exc.detail]}) for c in items]
	return []


def _range(change: dict) -> dict:
	values = {f: float(v) if isinstance(v, Decimal) else v for f, v in change["values"].items()}
	if change.get("date"):
		return {"date": change["date"], **values}
	return {"from": change["date_from"], "to": change["date_to"], **values}


def _put_calendar(conn, rate_id: str, items: list[dict]) -> list[dict]:
	"""One plan's nights. Nestiz refuses a call whole and names the faulty
	range: that one is left out and the others go again."""
	listing, _sep, plan = rate_id.partition(":")
	path = f"listings/{listing}/" + (f"rate_plans/{plan}/" if plan else "") + "calendar"
	rejected = []
	while items:
		batch, rest = items[:MAX_RANGES], items[MAX_RANGES:]
		try:
			_call(conn, "PUT", path, payload={"ranges": [_range(c) for c in batch]})
			items = rest
		except NestizError as exc:
			if not exc.refused:
				raise
			at = exc.details.get("index")
			one = exc.status == 422 and isinstance(at, int) and 0 <= at < len(batch) and len(rejected) < MAX_REFUSED
			why = {str(exc.details.get("field") or "calendar"): [exc.detail]}
			rejected += [dict(c, reasons=why) for c in ([batch[at]] if one else items)]
			items = batch[:at] + batch[at + 1:] + rest if one else []
	return rejected


def _push_availability(conn, changes: list[dict]) -> list[dict]:
	from kamra.channel_ari import _expand, _load_sent, _state_name
	sent, refused = _load_sent(conn.name, "availability"), {}
	for listing, nights in _expand(changes).items():
		# until all of it is held, what Nestiz has for these nights is not
		# known: whatever stops this, the next change looks at them again
		if listing in sent:
			frappe.db.set_value("Channel ARI State", _state_name(conn.name, "availability", listing), "sent_values",
			                    json.dumps({d: v for d, v in sent[listing].items() if d not in nights}))
		try:
			problems = _hold(conn, listing, {d: v["availability"] for d, v in nights.items()})
		except NestizError as exc:
			if not exc.refused:
				raise
			problems = dict.fromkeys(nights, exc.detail)
		refused.update({(listing, d): why for d, why in problems.items()})
	out = []
	for change in changes:
		start, end = change.get("date") or change["date_from"], change.get("date") or change["date_to"]
		why = sorted({w for (listing, d), w in refused.items() if listing == change["external_id"] and start <= d <= end})
		if why:
			out.append(dict(change, reasons={"availability": why[:3]}))
	return out


def _units(conn, listing: str) -> tuple[dict, bool]:
	"""({units of the listing at Nestiz, rooms of the type in Kamra}, whether
	they are news). A room added in Kamra raises the units. They are never
	lowered: a room less is one more held, and Nestiz would refuse it on a
	full night."""
	from kamra.channel_manager import _room_type_for
	from kamra.kamra.doctype.reservation.reservation import countable_rooms
	room_type = _room_type_for(conn.name, listing)
	rooms = max(countable_rooms(conn.property, room_type),
	            frappe.db.count("Sellable Unit", {"property": conn.property, "room_type": room_type, "is_active": 1}))
	known = _load(conn, listing)
	if known.get("rooms") == rooms:
		return known, False
	units = cint(_call(conn, "GET", f"listings/{listing}").get("units")) or 1
	if units < min(rooms, MAX_UNITS):
		try:
			units = cint(_call(conn, "PATCH", f"listings/{listing}", payload={"units": min(rooms, MAX_UNITS)}).get("units")) or units
		except NestizError as exc:
			if not exc.refused:
				raise
	return {"units": units, "rooms": rooms}, True


def _runs(nights: dict[str, int]) -> list[tuple[str, str, int]]:
	"""{night: rooms} as stays (arrival, departure, rooms) of equal rooms, of
	MAX_NIGHTS at most."""
	out = []
	for night in sorted(d for d, n in nights.items() if n > 0):
		if out and out[-1][1] == night and out[-1][2] == nights[night] and date_diff(night, out[-1][0]) < MAX_NIGHTS:
			out[-1] = (out[-1][0], str(add_days(night, 1)), nights[night])
		else:
			out.append((night, str(add_days(night, 1)), nights[night]))
	return out


def _hold(conn, listing: str, sell: dict[str, int]) -> dict[str, str]:
	"""Hold, each night of `sell`, every unit beyond the rooms the sites may
	fill. Nights are closed before others are opened. Returns {night: why} for
	those Nestiz would not hold."""
	from kamra.channel_ari import _cells, _clip
	size, news = _units(conn, listing)
	if news:  # the share to hold moves with the units, on every night
		sell = {d: c["availability"] for d, c in _cells(conn, "availability", [_clip(None, None)])[listing].items()}
	ledger = _ledger(conn)
	over = {d for d, n in sell.items() if d >= nowdate() and cint(n) > size["units"]}
	if over:
		back = _give_back(conn, ledger, listing, over)
		sell = {d: cint(n) - back[d] for d, n in sell.items()}
	sold = _taken(ledger, listing, hold=False)
	ledger = {i: b for i, b in ledger.items() if b["hold"] and b["live"] and b["listing"] == listing}
	want = {**_taken(ledger, listing, hold=True),  # the other nights stay as they are
	        **{d: max(size["units"] - cint(n), 0) for d, n in sell.items() if d >= nowdate()}}

	def missing(nights) -> dict[str, int]:
		held = _taken(ledger, listing, hold=True)
		return {d: want[d] - held[d] for d in nights if want[d] > held[d]}

	refused = _take(conn, ledger, listing, missing(want))
	held = _taken(ledger, listing, hold=True)
	spare = Counter({d: held[d] - n for d, n in want.items() if held[d] > n})
	# the hold of a stay that is gone goes whole; failing that, the shortest is cut
	for booking_id in sorted(ledger, key=lambda i: (any(spare[d] < ledger[i]["rooms"] for d in _nights(ledger[i])),
	                                                date_diff(ledger[i]["to"], ledger[i]["from"]))):
		b = ledger[booking_id]
		keep = {d: b["rooms"] - min(b["rooms"], spare[d]) for d in _nights(b)}
		if all(n == b["rooms"] for n in keep.values()):
			continue
		spare.subtract({d: b["rooms"] - n for d, n in keep.items()})
		held = _taken(ledger, listing, hold=True)
		free = {d: max(size["units"] - held[d] - sold[d], 0) for d in keep}
		# a booking is one piece: the one on the fullest nights stays, and the
		# others are held beside it before it lets them go. Where there is no
		# room left for that, they are held again right after
		kept, *others = sorted(_runs(keep), key=lambda s: min(free[d] - s[2] for d in _nights({"from": s[0], "to": s[1]}))) or [None]
		_take(conn, ledger, listing, {d: min(rooms, free[d]) for start, end, rooms in others
		                              for d in _nights({"from": start, "to": end})})
		try:
			ledger[booking_id] = _keep(conn, _call(conn, "PATCH", f"bookings/{booking_id}", payload={
				"arrival": kept[0], "departure": kept[1], "rooms": kept[2]}) if kept else _call(
				conn, "POST", f"bookings/{booking_id}/cancel"))
		except NestizError as exc:
			if not exc.refused:
				raise
			ledger[booking_id] = dict(b, live=False)  # not there any more
			_store(conn, booking_id, ledger[booking_id])
		refused.update(_take(conn, ledger, listing, missing(keep)))
	if news:
		_store(conn, listing, size)
	return refused


def _give_back(conn, ledger: dict, listing: str, over: set[str]) -> Counter:
	"""{night: rooms} the sites' bookings took that no stay in Kamra uses any
	more (a no-show, a guest who left early, one cancelled or moved to another
	room type at the desk): on sale again, and the site is told nothing. A
	booking Kamra has no stay of is left as it is, and so is one Nestiz will
	not give back: fewer rooms on sale, never more."""
	from kamra.channel_manager import _room_type_for
	back, room_type, today = Counter(), _room_type_for(conn.name, listing), nowdate()
	for booking_id, b in ledger.items():
		nights = _nights(b)
		if b["hold"] or not b["live"] or b["listing"] != listing or over.isdisjoint(nights):
			continue
		refs = [b["ref"], *(f"{b['ref']}-{i}" for i in range(1, b["rooms"]))]
		stays = frappe.get_all("Reservation", filters={"property": conn.property, "ota_ref": ("in", refs)},
		                       fields=["room_type", "status", "check_in_date", "check_out_date"])
		used = {d for s in stays if s.room_type == room_type and s.status not in ("Cancelled", "No Show", "Checked Out")
		        for d in _nights({"from": str(s.check_in_date), "to": str(s.check_out_date)})}
		kept = [d for d in nights if d in used]
		if not stays or kept == nights:
			continue
		leaves = str(add_days(kept[-1], 1)) if kept else today
		if kept and leaves == b["to"]:
			what, body = "release", {"kind": "late_arrival", "date": kept[0]}
		elif kept or b["from"] < today:
			what, body = "release", {"kind": "early_departure", "date": leaves}
		elif b["from"] > today:
			what, body = "release", {"kind": "wont_come"}
		else:
			what, body = "no_show", {"report_to_platform": False}
		try:
			ledger[booking_id] = _keep(conn, _call(conn, "POST", f"bookings/{booking_id}/{what}", payload=body), b["ref"], b["seen"])
		except NestizError as exc:
			if not exc.refused:
				raise
			continue
		back.update(dict.fromkeys(set(nights) - set(_nights(ledger[booking_id])), b["rooms"]))
	return back


def _take(conn, ledger: dict, listing: str, need: dict[str, int]) -> dict[str, str]:
	"""Hold `need` {night: rooms} more. A night with fewer rooms free than that
	(a site has just sold one) is held for what is left and returned with
	Nestiz's reason: the booking is on its way and sets it right."""
	refused, cuts, todo = {}, 0, _runs(need)[::-1]
	while todo:
		start, end, rooms = todo.pop()
		try:
			b = _book(conn, listing, start, end, rooms)
			ledger[b["id"]] = _keep(conn, b)
		except NestizError as exc:
			if not exc.refused:
				raise
			night = str(exc.details.get("date") or "")
			if exc.code != "not_available" or not start <= night < end or cuts >= MAX_REFUSED:
				refused.update(dict.fromkeys(_nights({"from": start, "to": end}), exc.detail))
				continue
			refused[night], cuts = exc.detail, cuts + 1
			after = str(add_days(night, 1))
			free = min(cint(exc.details.get("available")), rooms - 1)
			todo += [s for s in ((after, end, rooms), (night, after, free), (start, night, rooms))
			         if s[0] < s[1] and s[2] > 0]
	return refused


def _book(conn, listing: str, start: str, end: str, rooms: int) -> dict:
	"""Hold the nights [start, end). The same hold asked twice (an answer that
	was lost) is made once; asked again later, when Kamra knows more holds than
	now, it is a new one."""
	count = sum(b["hold"] and b["listing"] == listing for b in _ledger(conn).values())
	ref = "kamra-" + _digest(f"{conn.name}|{listing}|{start}|{end}|{rooms}|{count}")
	return _call(conn, "POST", "bookings", key=ref, payload={
		"listing_id": listing, "arrival": start, "departure": end, "rooms": rooms, "reference": ref,
		"guest_name": "Not for sale (Kamra)", "adults": 1})


def _digest(text: str) -> str:
	return hashlib.sha256(text.encode()).hexdigest()[:40]


def fetch_rates(conn, date_from: str, date_to: str) -> dict[str, dict[str, str]]:
	"""The rate Nestiz holds for each mapped plan and night (rate parity)."""
	from kamra.channel_manager import _mappings
	out: dict[str, dict] = {}
	for listing in {m.external_room_id for m in _mappings(conn.name)}:
		for night in _call(conn, "GET", f"listings/{listing}/calendar",
		                   params={"from": date_from, "to": date_to}).get("data") or []:
			rates = {listing: night.get("rate"), **{
				f"{listing}:{plan}": rate for plan, rate in (night.get("rate_plans") or {}).items() if plan != "standard"}}
			for rate_id, rate in rates.items():
				if rate is not None:
					out.setdefault(rate_id, {})[night["date"]] = str(rate)
	return out


# ---------------------------------------------------------------------------
# In: bookings (kamra.channel_manager)
# ---------------------------------------------------------------------------

def _is_news(b: dict, ledger: dict) -> bool:
	"""Whether a booking has something for Kamra: a site's booking, newer than
	the one it has. One that left before Kamra first heard of it is history."""
	known = ledger.get(b.get("id"))
	if b.get("platform") == "direct":
		return False
	return cint(b.get("revision")) > known["revision"] if known else str(b.get("departure")) > nowdate()


def booking_feed(conn) -> list[dict]:
	"""The property's bookings changed since the cursor, oldest change first,
	that Kamra does not have yet. The cursor moves past a page once all of it
	is saved, so what could not be saved is read again. Nestiz asks software
	that gets its webhooks to read this every 15 minutes, not every 5."""
	if not conn.external_property_id:
		return []
	resting = f"nestiz_read::{conn.name}"
	if frappe.cache.get_value(resting):
		return []
	ledger, cursor, todo = _ledger(conn), _load(conn, _CURSOR).get("cursor"), []
	while True:
		page = _call(conn, "GET", "bookings", params={
			"property_id": conn.external_property_id, "limit": 100, **({"cursor": cursor} if cursor else {})})
		for b in page.get("data") or []:
			if _is_hold(b):
				_hold_news(conn, b, ledger)
			elif _is_news(b, ledger):
				todo.append(dict(b, booking_id=b["id"]))
		if page.get("next_cursor") not in (None, cursor) and not todo:
			_store(conn, _CURSOR, {"cursor": page["next_cursor"]})
		if not page.get("has_more") or page.get("next_cursor") in (None, cursor):
			break
		cursor = page["next_cursor"]
	# a booking that changed more than two years ago is over
	frappe.db.delete("Channel ARI State", {"connection": conn.name, "kind": "bookings", "modified": (
		"<", add_days(frappe.utils.now_datetime(), -800)), "external_id": ("!=", _CURSOR)})
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- background reader: the cursor is kept whatever the bookings do
	if conn.get_password("webhook_secret", raise_exception=False):
		frappe.cache.set_value(resting, 1, expires_in_sec=14 * 60)
	return todo


def ack_booking(conn, revision_id: str) -> None:
	"""Nothing to tell Nestiz: the cursor moves on the next read."""


def _hold_news(conn, b: dict, ledger: dict) -> None:
	"""One of our holds as Nestiz has it. Only news when its answer was lost or
	Kamra's database went back in time: what was sent for the listing is then
	forgotten, so the nights are held again as they should be."""
	from kamra.channel_ari import _forget
	known = ledger.get(b["id"])
	if known and known["revision"] >= cint(b.get("revision")):
		return
	_keep(conn, b)
	_forget(conn.name, "availability", b.get("listing_id"))
	_moved(conn, _entry(b), known)


def _moved(conn, *entries) -> None:
	"""Have the nights of these bookings worked out again for the sites."""
	from kamra.channel_ari import enqueue_ari_change
	found = [e for e in entries if e and e.get("from") and e.get("to")]
	if found:
		enqueue_ari_change(conn.property, min(e["from"] for e in found),
		                   add_days(max(e["to"] for e in found), -1), kinds="availability", reason="Nestiz booking")


def parse_webhook(conn, payload) -> list[dict] | None:
	"""A Nestiz booking -> normalized events, one per room. None when there is
	nothing to apply: a hold of ours, a revision Kamra already has, a change
	that moves nothing it keeps (a payout corrected after the stay)."""
	from kamra.kamra.doctype.reservation.reservation import lock_property_for_inventory
	b = payload.get("data") if isinstance(payload, dict) and payload.get("object") == "event" else payload
	if not isinstance(b, dict) or b.get("object") != "booking":
		return []
	lock_property_for_inventory(conn.property)  # two deliveries of one booking: one after the other
	ledger = _ledger(conn, lock=True)
	if _is_hold(b):
		return _hold_news(conn, b, ledger)
	if not _is_news(b, ledger):
		return None
	known = ledger.get(b["id"])
	ref = known["ref"] if known else _reference(b, ledger)
	if b.get("status") == "cancelled":
		taken = any(e["live"] and e["ref"] == ref for i, e in ledger.items() if i != b["id"])
		if taken or (known and not known["live"]):  # cancelled already; the reference may be another booking's now
			_store(conn, b["id"], _entry(b, ref))
			return None
		return [{"event": "cancel", "booking_id": ref, "ota_ref": ref, "channel": _channel(conn, b),
		         "room_type_external_id": b.get("listing_id"), "nestiz": (b["id"], _entry(b, ref))}]
	events = _events(conn, b, ref)
	seen = _digest(json.dumps([{k: v for k, v in e.items() if k != "commission"} for e in events],
	                          sort_keys=True, default=str))
	if known and known["live"] and (known["seen"] == seen or str(b.get("departure")) <= nowdate()):
		entry = _entry(b, ref, seen)
		_store(conn, b["id"], entry)
		if entry["released"] != (known.get("released") or []):
			_moved(conn, entry, known)
		return None
	# the first time it is a booking, and a stay already typed in with its
	# number stands; a cancelled stay with that number is opened again
	same = frappe.get_all("Reservation", filters={"property": conn.property, "ota_ref": ref}, pluck="status")
	event = "modify" if known or (same and set(same) == {"Cancelled"}) else "book"
	return [dict(e, event=event, nestiz=(b["id"], _entry(b, ref, seen))) for e in events]


def _reference(b: dict, ledger: dict) -> str:
	"""The site's booking number. Two bookings can have the same one (two room
	types booked at once, or the old and the new room of a guest who changed):
	the later one gets ".2", so each keeps its own stay."""
	code = str(b.get("ota_reservation_code") or b["id"])
	taken = {e["ref"] for i, e in ledger.items() if e["live"] and not e["hold"] and i != b["id"]}
	ref, n = code, 1
	while ref in taken:
		n += 1
		ref = f"{code}.{n}"
	return ref


def _channel(conn, b: dict) -> str:
	"""The site's own name, as in Settings > Booking sources."""
	code = str(b.get("platform") or "other")
	return _listed(conn, "platforms", "channel", "name").get(code) or _CHANNEL_NAMES.get(code) or code.replace("_", " ").title()


def _shares(amount, parts: int, digits: int) -> list[float]:
	"""`amount` in equal parts that add up to it exactly."""
	unit = Decimal(1).scaleb(-digits)
	total = Decimal(str(amount)).quantize(unit, rounding=ROUND_HALF_UP)
	share = (total / parts).quantize(unit, rounding=ROUND_HALF_UP)
	return [float(total - share * (parts - 1))] + [float(share)] * (parts - 1)


def _money(b: dict) -> tuple[float, float | None]:
	"""(what the guest paid for the stay, the site's commission). Some sites
	send the payout only: Nestiz adds the rest up in `totals` when it can. A
	payout without its commission has none left to take off; None leaves it to
	the site's usual percentage."""
	price, pay, totals = b.get("price") or {}, b.get("payment") or {}, b.get("totals") or {}
	amount, commission = b.get("amount") or 0, pay.get("platform_commission")
	total = amount
	if totals.get("guest_total") is not None:
		total = float(Decimal(str(totals["guest_total"])) - Decimal(str(price.get("tax_collected_by_platform") or 0)))
	payout = totals.get("host_payout")
	if commission is None and (b.get("platform") in _SENDS_PAYOUT if payout is None else payout == total):
		commission = 0
	return total, commission


def _events(conn, b: dict, ref: str) -> list[dict]:
	from kamra.ledger import calc_digits
	rooms = max(cint(b.get("rooms")), 1)
	guest, price = b.get("guest") or {}, b.get("price") or {}
	total, commission = _money(b)
	digits = calc_digits(conn.property)
	totals = _shares(total, rooms, digits)
	commissions = [None] * rooms if commission is None else _shares(commission, rooms, digits)
	adults, children = (divmod(cint(b.get(k)), rooms) for k in ("adults", "children"))
	plan = b.get("rate_plan_id")
	payer = (b.get("payment") or {}).get("collected_by")
	notes = [b.get("notes")]
	if guest.get("arrival_time"):
		notes.append(_("Arrival time: {0}").format(guest["arrival_time"]))
	if cint(b.get("infants")):
		notes.append(_("Infants: {0}").format(cint(b["infants"])))
	if price.get("city_tax") and price.get("city_tax_collected_on_site"):
		notes.append(_("City tax to collect at the property: {0} {1}").format(price["city_tax"], b.get("currency") or ""))
	return [{
		"booking_id": ref,
		"ota_ref": f"{ref}-{i}" if i else ref,
		"reopen": True,
		"channel": _channel(conn, b),
		"room_type_external_id": b.get("listing_id") or "",
		"external_rate_id": f"{b.get('listing_id')}:{plan}" if plan and plan != "standard" else b.get("listing_id"),
		"check_in": b.get("arrival"), "check_out": b.get("departure"),
		"adults": max(adults[0] + (i < adults[1]), 1) if b.get("adults") else 2,
		"children": children[0] + (i < children[1]),
		"guest_name": guest.get("name") or "OTA Guest",
		"phone": guest.get("phone") or "", "email": guest.get("email") or "",
		"total": totals[i], "commission": commissions[i],
		"nightly": [{"date": n.get("date"), "amount": n.get("amount")} for n in price.get("nights") or []],
		"currency": b.get("currency") or "",
		"is_pay_at_hotel": {"property": 1, "platform": 0}.get(payer),
		"notes": "\n".join(str(n) for n in notes if n),
	} for i in range(rooms)]


def keep_booking(conn, event: dict) -> None:
	"""The stay is saved: so is the booking it came from, in the same
	transaction, and its nights are worked out again. One whose room is not
	mapped is left out, to be read again once it is."""
	from kamra.channel_manager import _room_type_for
	booking_id, entry = event["nestiz"]
	if event["event"] != "cancel" and not _room_type_for(conn.name, entry["listing"]):
		return
	known = _load(conn, booking_id, lock=True)
	_store(conn, booking_id, entry)
	_moved(conn, entry, known)


# ---------------------------------------------------------------------------
# The webhook
# ---------------------------------------------------------------------------

def _connections() -> list:
	return [frappe.get_doc("Channel Manager Connection", name) for name in frappe.get_all(
		"Channel Manager Connection", filters={"provider": "Nestiz", "active": 1}, pluck="name")]


def _signed(secret: str | None, header: str, body: bytes) -> bool:
	"""Nestiz-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<body>">"""
	sent = dict(p.strip().split("=", 1) for p in str(header or "").split(",") if "=" in p)
	if not secret or abs(time.time() - cint(sent.get("t"))) > 300:
		return False
	mac = hmac.new(secret.encode(), f"{sent['t']}.".encode() + body, hashlib.sha256).hexdigest()
	return hmac.compare_digest(mac.encode(), (sent.get("v1") or "").encode())


@frappe.whitelist(allow_guest=True, methods=["POST"])
def webhook(**kwargs):
	"""The one URL Nestiz calls, for every property of the account:
	/api/method/kamra.channels.nestiz.webhook
	Answered at once; the booking is saved by a worker, as AioSell's are."""
	body = (frappe.request.data if frappe.request else b"") or b""
	header = (frappe.get_request_header("Nestiz-Signature") if frappe.request else "") or ""
	ours = [c for c in _connections() if _signed(c.get_password("webhook_secret", raise_exception=False), header, body)]
	if not ours:
		frappe.throw("Unauthorized", frappe.AuthenticationError)
	event = json.loads(body)
	kind, data = str(event.get("type") or ""), event.get("data") or {}
	if kind == "ping":
		for c in ours:
			frappe.cache.set_value(f"nestiz_ping::{c.name}", 1, expires_in_sec=300)
		return {"ok": True}
	conn = next((c for c in ours if c.external_property_id and c.external_property_id == data.get("property_id")), None) \
		or next((c for c in ours if data.get("listing_id") and frappe.db.exists(
			"Channel Room Mapping", {"connection": c.name, "external_room_id": data["listing_id"]})), None)
	if not conn:
		return {"ok": True, "ignored": True}  # a property of the account that is not in this Kamra
	if data.get("object") == "booking" and kind != "booking.unmapped":
		frappe.enqueue("kamra.channel_manager.process_webhook_events", queue="short", enqueue_after_commit=True,
		               connection=conn.name, payload=data)
	else:
		_problem(conn, kind, data)
	return {"ok": True}


def _problem(conn, kind: str, data: dict) -> None:
	"""A booking site's connection in trouble, or a booking Nestiz could not
	place: to the staff, and among the connection's sync issues."""
	from kamra.notifications import record
	site = _channel(conn, {"platform": data.get("channel") or data.get("platform")})
	what = data.get("error") or data.get("message") or data.get("warning") or data.get("reason")
	if kind == "booking.unmapped":
		text = _("{0} booking {1} NOT saved: its room or rate is not connected. Enter it by hand, then connect the room").format(
			site, data.get("ota_reservation_code") or "")
	elif kind == "channel.updated" and data.get("status") == "disconnected":
		text = _("{0} is no longer connected: it sells with the last prices and rooms it was sent").format(site)
	elif kind == "channel.updated" and not (data.get("error") or data.get("connection_lost_at") or data.get("status") == "failed"):
		return
	else:
		text = _("{0} has a problem with its connection: {1}").format(site, what or kind)
	frappe.log_error(title=f"Nestiz {kind} {conn.name}", message=text[:1000])
	if not frappe.db.exists("Kamra Notification", {"property": conn.property, "subject": text[:240]}):
		record(conn.property, "front-desk", text, route="/channel-manager")


# ---------------------------------------------------------------------------
# Setting it up: the property, its rooms, the webhook
# ---------------------------------------------------------------------------

@contextmanager
def _said():
	"""Nestiz's refusal, as the message the person who clicked reads."""
	try:
		yield
	except NestizError as exc:
		if not exc.status:
			frappe.throw(_("Nestiz cannot be reached right now. Try again in a minute."))
		if exc.status == 404:
			frappe.throw(_("Nestiz does not have this hotel or room any more. Press Create rooms on Nestiz, then try again."))
		frappe.throw(_("Nestiz: {0}").format(exc.detail or exc.status))


def _open(connection: str):
	conn = frappe.get_doc("Channel Manager Connection", connection)
	if conn.provider != "Nestiz":
		frappe.throw(_("This is not a Nestiz connection."))
	if not conn.active:
		frappe.throw(_("This connection is not active."))
	if not conn.get_password("api_key", raise_exception=False):
		frappe.throw(_("Enter the Nestiz API key first."))
	return conn


def fetch_property_details(conn) -> dict:
	"""The property, its room types and their rate plans, for the mapping
	import (channel_manager.import_room_mappings). A room type Kamra created
	is given by its own code, so it is always found again."""
	if not conn.external_property_id:
		frappe.throw(_("Create the rooms on Nestiz first."))
	with _said():
		prop = _call(conn, "GET", f"properties/{conn.external_property_id}")
		rooms = []
		for item in _pages(conn, "listings", {"property_id": conn.external_property_id}):
			code = frappe.db.get_value("Room Type", {"name": item.get("external_id"), "property": conn.property}, "room_type_code")
			rooms.append({"room_id": item["id"], "room_name": code or item.get("name"), "rateplans": [
				{"rateplan_id": item["id"], "rateplan_name": STANDARD}] + [
				{"rateplan_id": f"{item['id']}:{p['id']}", "rateplan_name": p.get("name")}
				for p in _call(conn, "GET", f"listings/{item['id']}/rate_plans").get("data") or []
				if p.get("id") != "standard"]})
	return {"hotel_id": prop.get("id"), "hotel_name": prop.get("name"), "currency": prop.get("currency"),
	        "timezone": prop.get("timezone"), "per_rate_plan": True, "rooms": rooms}


@frappe.whitelist(methods=["POST"])
@require_perm("Channel Manager Connection", "sync_channels")
def create_rooms(connection: str) -> dict:
	"""Create the property at Nestiz with a listing for each room type and a
	rate plan for each nightly rate plan, register the webhook and map it all.
	Run again, it adds what is new and updates names and numbers of guests;
	nothing is removed. With another key (the live one after the test
	one) it starts over there. Returns import_room_mappings' answer."""
	from kamra.channel_manager import enqueue_pull, import_room_mappings
	conn = _open(connection)
	with _said():
		if conn.external_property_id and not _has_property(conn):
			frappe.db.delete("Channel ARI State", {"connection": conn.name})
			conn.external_property_id = None
		if not conn.external_property_id:
			conn.db_set("external_property_id", _create_property(conn))
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the property exists at Nestiz whatever comes next
		warnings = _create_listings(conn)
		if not _subscribe(conn):
			warnings.append({"code": "webhook", "message": _(
				"Nestiz cannot reach this server, so bookings are read every 5 minutes instead of at once. "
				"Nestiz opens live mode only when its calls arrive: give Kamra a public https address, then run this again.")})
	out = import_room_mappings(connection)
	enqueue_pull(connection)
	return dict(out, warnings=warnings + out["warnings"])


def _has_property(conn) -> bool:
	try:
		return bool(_call(conn, "GET", f"properties/{conn.external_property_id}"))
	except NestizError as exc:
		if exc.status == 404:
			return False
		raise


def _create_property(conn) -> str:
	from frappe.utils import get_system_timezone
	p = frappe.get_doc("Property", conn.property)
	country = frappe.db.get_value("Country", p.country, "code") if p.country else None
	if not country or not p.currency:
		frappe.throw(_("Set the property's country and currency first (Settings > Property)."))
	body = {"name": p.property_name[:120], "type": "hotel", "external_id": p.name, "country": country.upper(),
	        "currency": p.currency, "timezone": p.timezone or get_system_timezone(), **({"city": p.city} if p.city else {})}
	try:
		return _call(conn, "POST", "properties", payload=body)["id"]
	except NestizError as exc:
		found = exc.status == 409 and _pages(conn, "properties", {"external_id": p.name})
		if not found:
			raise
		return found[0]["id"]


def _create_listings(conn) -> list[dict]:
	from kamra.channel_manager import _norm
	from kamra.kamra.doctype.reservation.reservation import countable_rooms
	warnings = []
	plans = [p for p in frappe.get_all(
		"Rate Plan", filters={"property": conn.property, "disabled": 0}, order_by="is_default desc, creation asc",
		fields=["name", "rate_plan_name", "billing_basis"])
		if (p.billing_basis or "Nightly") == "Nightly" and _norm(p.rate_plan_name) != _norm(STANDARD)]
	if len(plans) >= MAX_PLANS:
		warnings.append({"code": "plans", "message": _("Nestiz takes {0} rate plans a room. Not created: {1}").format(
			MAX_PLANS, ", ".join(p.rate_plan_name for p in plans[MAX_PLANS - 1:]))})
	there = {item.get("external_id"): item for item in _pages(conn, "listings", {"property_id": conn.external_property_id})}
	for rt in frappe.get_all("Room Type", filters={"property": conn.property, "disabled": 0}, order_by="creation asc",
	                         fields=["name", "room_type_name", "adults_capacity", "max_total_occupants"]):
		rooms = countable_rooms(conn.property, rt.name)
		if not rooms:
			warnings.append({"code": "no_rooms", "message": _("{0} has no rooms yet, so it was not created.").format(rt.room_type_name)})
			continue
		body = {"name": rt.room_type_name[:120], "max_guests": _most(rt)}
		item = there.get(rt.name)
		if not item:
			item = _call(conn, "POST", "listings", payload=dict(
				body, external_id=rt.name, property_id=conn.external_property_id, units=min(rooms, MAX_UNITS)))
		elif any(item.get(k) != v for k, v in body.items()):
			_call(conn, "PATCH", f"listings/{item['id']}", payload=body)
		have = {_norm(p.get("name")): p["id"] for p in
		        _call(conn, "GET", f"listings/{item['id']}/rate_plans").get("data") or [] if p["id"] != "standard"}
		_map(conn, rt.name, None, item["id"], item["id"])
		for plan in plans:
			key = _norm(plan.rate_plan_name)
			if key not in have and len(have) < MAX_PLANS - 1:
				have[key] = _call(conn, "POST", f"listings/{item['id']}/rate_plans", payload={
					"name": plan.rate_plan_name, "kind": "independent"})["id"]
			if key in have:
				_map(conn, rt.name, plan.name, item["id"], f"{item['id']}:{have[key]}")
	return warnings


def _map(conn, room_type: str, rate_plan: str | None, listing: str, rate_id: str) -> None:
	"""A mapping made before keeps its markup and its limits when what it
	points to was created again; the others are import_room_mappings' to make."""
	name = frappe.db.get_value("Channel Room Mapping", {
		"connection": conn.name, "room_type": room_type, "rate_plan": rate_plan or ("is", "not set"),
		"external_rate_id": ("!=", rate_id)})
	if name and not frappe.db.exists("Channel Room Mapping", {"connection": conn.name, "external_rate_id": rate_id}):
		frappe.get_doc("Channel Room Mapping", name).update({
			"external_room_id": listing, "external_rate_id": rate_id}).save(ignore_permissions=True)


def _subscribe(conn) -> bool:
	"""Have Nestiz call our webhook, and see a call arrive. Connections with
	the same key share it (Nestiz gives an account five). When none arrives it
	is taken away again and the bookings are polled."""
	url, key = get_url(WEBHOOK_PATH), conn.get_password("api_key")
	family = [c for c in _connections() if c.get_password("api_key", raise_exception=False) == key]
	secret = next((s for s in (c.get_password("webhook_secret", raise_exception=False) for c in family) if s), None)
	hook = next((w for w in _call(conn, "GET", "webhooks").get("data") or [] if w.get("url") == url), None)
	if hook and secret:
		_share_secret(family, secret)
		_call(conn, "PATCH", f"webhooks/{hook['id']}", payload={"enabled": True, "events": EVENTS})
		if _arrives(conn, hook):
			return True
	if hook:  # its secret is shown once: without it, a new one
		_call(conn, "DELETE", f"webhooks/{hook['id']}")
	try:
		hook = _call(conn, "POST", "webhooks", payload={"url": url, "events": EVENTS})
	except NestizError as exc:
		if not exc.refused:
			raise
		_share_secret(family, "")  # not a public https address
		return False
	_share_secret(family, hook["secret"])
	if _arrives(conn, hook):
		return True
	_share_secret(family, "")
	_call(conn, "DELETE", f"webhooks/{hook['id']}")
	return False


def _arrives(conn, hook: dict) -> bool:
	"""Nestiz's test call, seen from this side: it reached our webhook, signed."""
	frappe.cache.delete_value(f"nestiz_ping::{conn.name}")
	try:
		_call(conn, "POST", f"webhooks/{hook['id']}/test")
	except NestizError:
		pass  # whether it arrived is what counts
	return bool(frappe.cache.get_value(f"nestiz_ping::{conn.name}"))


def _share_secret(connections: list, secret: str) -> None:
	from frappe.utils.password import remove_encrypted_password, set_encrypted_password
	for c in connections:
		c.db_set("webhook_secret", "*" * 10 if secret else "")
		if secret:
			set_encrypted_password(c.doctype, c.name, secret, "webhook_secret")
		else:
			remove_encrypted_password(c.doctype, c.name, "webhook_secret")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- Nestiz's test call is checked by another worker


# ---------------------------------------------------------------------------
# The booking sites: connected from Kamra, as Nestiz has no screen of its own
# ---------------------------------------------------------------------------

def _rooms(conn) -> dict[str, list]:
	"""{listing: its mappings}, the listing's own price before its plans."""
	from kamra.channel_manager import _mappings
	out: dict[str, list] = {}
	for m in sorted(_mappings(conn.name), key=lambda m: str(m.external_rate_id or "")):
		if m.external_rate_id:
			out.setdefault(m.external_room_id, []).append(m)
	return out


def _sent_first(conn, listing: str) -> None:
	"""A site sells what it is sent the moment it is connected: the prices and
	the rooms already sold in Kamra have to be at Nestiz before."""
	from kamra.channel_ari import _state_name
	waiting = frappe.db.exists("Channel ARI Outbox", {"connection": conn.name, "status": ("in", ("Pending", "Sending"))})
	sent = all(frappe.db.exists("Channel ARI State", _state_name(conn.name, kind, listing))
	           for kind in ("availability", "restrictions"))
	if waiting or not sent or (conn.last_push_status or "").startswith("FAILED"):
		frappe.throw(_("Prices and rooms have not all reached Nestiz yet. Wait until no changes are waiting and the last push is OK, then try again."))


@frappe.whitelist()
@require_perm("Channel Manager Connection", "view_channels")
def booking_sites(connection: str) -> dict:
	"""The sites that can be connected from Kamra (those asking for the
	property's id there, and Airbnb), and the ones each room is on."""
	conn = _open(connection)
	with _said():
		sites = [{"channel": p.get("channel"), "name": p.get("name"), "airbnb": p.get("connection") == "oauth",
		          "credentials": p.get("credentials") or [], "connectivity_provider": p.get("connectivity_provider")}
		         for p in sorted(_call(conn, "GET", "platforms").get("data") or [], key=lambda p: (not p.get("main"), p.get("name") or ""))
		         if p.get("connection") in ("property_id", "oauth")]
		rooms = [{"listing": listing, "room_type": frappe.db.get_value("Room Type", maps[0].room_type, "room_type_name"),
		          "rates": [{"id": m.external_rate_id, "name": m.rate_plan and frappe.db.get_value(
		              "Rate Plan", m.rate_plan, "rate_plan_name")} for m in maps],
		          "sites": [{k: c.get(k) for k in ("channel", "status", "error", "paused")}
		                    for c in _call(conn, "GET", f"listings/{listing}/channels").get("data") or []
		                    if c.get("status") != "disconnected"]}
		         for listing, maps in _rooms(conn).items()]
	return {"sites": sites, "rooms": rooms}


@frappe.whitelist(methods=["POST"])
@require_perm("Channel Manager Connection", "sync_channels")
def connect_site(connection: str, channel: str, listing: str, hotel_id: str | None = None, credentials=None) -> dict:
	"""Ask a site for the property, for one room. Returns {"options"}: the
	rooms and rates the site offers it, or {"authorization_url"}: the page
	where the owner lets Airbnb in. The credentials go on to the site and are
	kept nowhere."""
	conn = _open(connection)
	path = _listing_path(conn, listing)
	body = {"channel": channel, "return_url": get_url("/kamra/channel-manager")} if channel == "airbnb" else {
		"channel": channel, "hotel_id": (hotel_id or "").strip(),
		**({"credentials": frappe.parse_json(credentials)} if credentials else {})}
	# a hotel site not on sale yet is asked again: another hotel_id may be
	# given now, and Nestiz forgets a site's credentials after 30 minutes
	ready = ("authorized", "connected") if channel == "airbnb" else ("connected",)
	with _said():
		site = next((c for c in _call(conn, "GET", f"{path}/channels").get("data") or []
		             if c.get("channel") == channel and c.get("status") in ready), None)
		if not site:
			site = _call(conn, "POST", f"{path}/channels", payload=body)
		if site.get("status") == "authorizing" and site.get("authorization_url"):
			return {"authorization_url": site["authorization_url"]}
		options = _call(conn, "GET", f"{path}/channels/{channel}/options").get("data") or []
	return {"options": [{"id": str(o["id"]), "title": o.get("title") or str(o["id"])} for o in options
	                    if not o.get("readonly") and o.get("supported") is not False
	                    and o.get("listing_id") in (None, listing)]}


@frappe.whitelist(methods=["POST"])
@require_perm("Channel Manager Connection", "sync_channels")
def go_live(connection: str, channel: str, listing: str, rates) -> dict:
	"""Put one room on sale on a site: `rates` says which of the site's
	options ({external_rate_id: option id}) gets each of the room's prices."""
	conn = _open(connection)
	path, rates = _listing_path(conn, listing), frappe.parse_json(rates) or {}
	picks = [(str(m.external_rate_id).partition(":")[2] or "standard", rates[m.external_rate_id])
	         for m in _rooms(conn)[listing] if rates.get(m.external_rate_id)]
	if not picks:
		frappe.throw(_("Choose the site's room for at least one price."))
	if len({option for _plan, option in picks}) < len(picks):
		frappe.throw(_("Two prices cannot go to the same rate of the site."))
	_sent_first(conn, listing)
	(plan, option), *others = picks
	with _said():
		if plan != "standard":
			_call(conn, "PUT", f"{path}/channels/{channel}/rate_plan", payload={"rate_plan_id": plan})
		site = _call(conn, "POST", f"{path}/channels/{channel}/activate", payload={"option_id": option})
		for plan, option in others:
			_call(conn, "POST", f"{path}/channels/{channel}/rate_mappings", payload={"option_id": option, "rate_plan_id": plan})
	_log_site(conn, "channel_site_connected", channel, listing)
	return {"status": site.get("status"), "error": site.get("error")}


@frappe.whitelist(methods=["POST"])
@require_perm("Channel Manager Connection", "sync_channels")
def disconnect_site(connection: str, channel: str, listing: str) -> dict:
	"""Take one room off a site's connection. The site keeps selling with the
	last prices and rooms it was sent until someone closes it there."""
	conn = _open(connection)
	with _said():
		_call(conn, "DELETE", f"{_listing_path(conn, listing)}/channels/{channel}")
	_log_site(conn, "channel_site_disconnected", channel, listing)
	return {"ok": True}


def _listing_path(conn, listing: str) -> str:
	if listing not in _rooms(conn):
		frappe.throw(_("This room is not mapped."))
	return f"listings/{listing}"


def _log_site(conn, action: str, channel: str, listing: str) -> None:
	from kamra.activity import log_row
	from kamra.channel_manager import _room_type_for
	log_row(action, "Channel Manager Connection", conn.name, conn.property,
	        f"{_channel(conn, {'platform': channel})}: {_room_type_for(conn.name, listing)}")
