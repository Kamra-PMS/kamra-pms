"""Channex.io adapter - https://docs.channex.io

API-first channel-manager infrastructure: self-serve signup, sandbox at
staging.channex.io, per-property pricing, certified with Booking.com,
Agoda, Expedia, Airbnb and more. The hotel brings its own Channex
account; api_key is a Channex user API key, external_property_id the
Channex property id, and mappings carry Channex room_type/rate_plan ids.

Webhook: register a Channex webhook (event: booking) pointing at
/api/method/kamra.channel_manager.webhook?connection=<name>; put the
same secret on both sides. It only names the revision (booking_id,
revision_id), so bookings are read from the revision feed and
acknowledged once saved (channel_manager.pull_bookings); the same feed
is polled every five minutes in case a webhook is lost.

Availability and rates go out through the ARI outbox (kamra.channel_ari):
only what changed, as date ranges, one call per endpoint, under Channex's
rate limit.
"""

from __future__ import annotations

import re

import frappe

from decimal import ROUND_HALF_UP, Decimal

DEFAULT_ENDPOINT = "https://app.channex.io/api/v1"


class ChannexError(Exception):
	"""A non-2xx answer from Channex. detail is short (<= 300 characters) and
	never the whole body."""

	def __init__(self, status: int, detail: str):
		self.status = status
		self.detail = str(detail or "")[:300]
		super().__init__(f"Channex {status}: {self.detail}")


class ChannexRateLimited(ChannexError):
	"""429: wait retry_after seconds (Retry-After; 60 when missing)."""

	def __init__(self, status: int, detail: str, retry_after: int = 60):
		super().__init__(status, detail)
		self.retry_after = retry_after


def _retry_after(value) -> int:
	try:
		seconds = int(str(value).strip())
	except (TypeError, ValueError):
		return 60
	return seconds if seconds > 0 else 60


_ERROR_TITLE = re.compile(r"""['"]title['"]\s*:\s*['"]([^'"]+)['"]""")


def human_error(value) -> str:
	"""A short staff-facing reason from a Channex error body or stored string.
	Channex answers `{errors: {code, title}}`; staff should see the title."""
	if value is None:
		return ""
	if isinstance(value, BaseException):
		value = getattr(value, "detail", None) or str(value)
	if isinstance(value, dict):
		errors = value.get("errors", value)
		if isinstance(errors, list) and errors:
			return human_error(errors[0])
		if isinstance(errors, dict):
			title = errors.get("title") or errors.get("detail") or errors.get("message")
			if title:
				return str(title)
			if errors.get("code"):
				return str(errors["code"])
			return human_error(str(errors))
		if errors not in (None, ""):
			return human_error(errors)
		return ""
	text = str(value).strip()
	if text[:1] in "{[":
		found = _ERROR_TITLE.search(text)
		if found:
			return found.group(1)
	return text


def _send(conn, method: str, path: str, *, params: dict | None = None,
          payload=None) -> tuple[dict, dict]:
	"""One call to the Channex API: (the JSON of a 2xx, its headers with
	lower-case names). ChannexRateLimited on a 429, ChannexError on anything
	else; a timeout or a dropped connection is ChannexError(0, ...)."""
	import requests

	from kamra.webhooks import safe_request

	key = conn.get_password("api_key", raise_exception=False)
	base = (conn.endpoint or DEFAULT_ENDPOINT).rstrip("/")
	try:
		res = safe_request(
			method, f"{base}/{path}", params=params, json=payload,
			headers={"user-api-key": key or ""}, timeout=20)
	except (requests.Timeout, requests.ConnectionError) as exc:
		raise ChannexError(0, f"{type(exc).__name__}: {exc}") from None
	headers = {str(k).lower(): v for k, v in (res.headers or {}).items()}
	if 200 <= res.status_code < 300:
		try:
			return res.json(), headers
		except ValueError:
			return {}, headers
	try:
		body = res.json()
	except ValueError:
		body = None
	raw = (body.get("errors") if isinstance(body, dict) and body.get("errors") is not None
	       else body if body is not None else (res.text or ""))
	detail = human_error(body if body is not None else raw)
	if raw and str(raw) != detail:
		frappe.logger("kamra.channex").warning(f"Channex {res.status_code} {method} {path}: {raw}")
	if res.status_code == 429:
		raise ChannexRateLimited(429, detail, _retry_after(headers.get("retry-after")))
	raise ChannexError(res.status_code, detail)


def _request(conn, method: str, path: str, *, params: dict | None = None,
             payload=None) -> dict:
	"""One call to the Channex API: the JSON of a 2xx, ChannexRateLimited on a
	429, ChannexError on anything else."""
	return _send(conn, method, path, params=params, payload=payload)[0]


def rate_limit_wait(headers: dict) -> int:
	"""Seconds to hold back according to the `RateLimit` header
	("<name>";r=<remaining>;t=<seconds>, ...): the longest t among the
	entries with nothing remaining, 0 when every one has some left. Names
	change, so it is read generically; a header that does not parse is 0."""
	wait = 0
	for entry in str((headers or {}).get("ratelimit") or "").split(","):
		fields = {}
		for part in entry.split(";")[1:]:
			key, _, value = part.strip().partition("=")
			fields[key] = value
		try:
			remaining, seconds = int(fields["r"]), int(fields["t"])
		except (KeyError, ValueError):
			continue
		if remaining <= 0:
			wait = max(wait, seconds)
	return wait


def _attributes(item: dict) -> dict:
	return dict(item.get("attributes") or {}, id=item.get("id"))


_ARI_ID_FIELD = {"availability": "room_type_id", "restrictions": "rate_plan_id"}


def _ari_value(field: str, value):
	if field == "rate":
		# a decimal string: Channex refuses a bare float with decimals
		return str(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
	if field == "availability":
		return int(value)
	if field == "rates":  # [{occupancy, rate}]: one price per occupancy
		return [{"occupancy": int(r["occupancy"]), "rate": _ari_value("rate", r["rate"])} for r in value]
	return value


def _change_key(id_field: str, obj: dict) -> tuple:
	return (str(obj.get(id_field)), obj.get("date"), obj.get("date_from"), obj.get("date_to"))


def push_ari_changes(conn, kind: str, changes: list[dict]) -> dict:
	"""Send ARI changes, in the order given, in ONE call: kind is
	"availability" or "restrictions", changes the output of
	channel_ari.compress ({external_id, date | date_from + date_to, values}).
	Returns {"task_ids", "rejected": [change + "reasons": {field: [why]}],
	"wait": seconds the RateLimit header asks to hold back}. A rejected value
	does not fail the call: Channex applies the others and lists it under
	meta.warnings. ChannexRateLimited on a 429, ChannexError otherwise."""
	id_field = _ARI_ID_FIELD[kind]
	values, by_key = [], {}
	for change in changes:
		obj = {"property_id": conn.external_property_id, id_field: change["external_id"]}
		if change.get("date"):
			obj["date"] = change["date"]
		else:
			obj["date_from"], obj["date_to"] = change["date_from"], change["date_to"]
		for field, value in (change.get("values") or {}).items():
			obj[field] = _ari_value(field, value)
		values.append(obj)
		by_key.setdefault(_change_key(id_field, obj), change)
	body, headers = _send(conn, "POST", kind, payload={"values": values})
	rejected = []
	for warning in (body.get("meta") or {}).get("warnings") or []:
		change = by_key.get(_change_key(id_field, warning)) or {
			"external_id": warning.get(id_field), "date": warning.get("date"),
			"date_from": warning.get("date_from"), "date_to": warning.get("date_to"), "values": {}}
		rejected.append(dict(change, reasons=warning.get("warning") or {}))
	return {"task_ids": [d.get("id") for d in body.get("data") or [] if d.get("id")],
	        "rejected": rejected, "wait": rate_limit_wait(headers)}


def _all_pages(conn, path: str, params: dict) -> list[dict]:
	"""Every item of a list. While guest_inbox.pull_account runs, the
	account-wide inbox lists are read once for all its properties."""
	cache = frappe.flags.channel_lists
	if cache is None or params or path not in ("message_threads", "reviews"):
		return _read_pages(conn, path, params)
	key = (conn.endpoint, conn.get_password("api_key", raise_exception=False), path)
	if key not in cache:
		try:
			cache[key] = _read_pages(conn, path, params)
		except ChannexError as exc:
			cache[key] = exc  # a refused or rate-limited key is not asked again
	if isinstance(cache[key], ChannexError):
		raise cache[key]
	return cache[key]


def _read_pages(conn, path: str, params: dict) -> list[dict]:
	items, page = [], 1
	while True:
		body = _request(conn, "GET", path, params=dict(
			params, **{"pagination[page]": page, "pagination[limit]": 100}))
		data = body.get("data") or []
		items += data
		total = (body.get("meta") or {}).get("total")
		if len(data) < 100 or (total is not None and len(items) >= int(total)):
			return items
		page += 1


def fetch_property_details(conn) -> dict:
	"""The property, its room types and their rate plans, for the mapping
	import: {hotel_id, hotel_name, currency, timezone, per_rate_plan: True,
	rooms: [{room_id, room_name, count_of_rooms, rateplans: [{rateplan_id,
	rateplan_name, sell_mode, currency}]}]}. Channex prices each rate plan, so
	the import maps one Kamra plan to each."""
	pid = conn.external_property_id
	prop = _attributes(_request(conn, "GET", f"properties/{pid}").get("data") or {})
	scope = {"filter[property_id]": pid}
	rooms, by_id = [], {}
	for item in _all_pages(conn, "room_types", scope):
		attrs = item.get("attributes") or {}
		room = {"room_id": str(item.get("id")), "room_name": attrs.get("title"),
		        "count_of_rooms": attrs.get("count_of_rooms"), "rateplans": []}
		rooms.append(room)
		by_id[room["room_id"]] = room
	for item in _all_pages(conn, "rate_plans", scope):
		attrs = item.get("attributes") or {}
		room_id = (((item.get("relationships") or {}).get("room_type") or {}).get("data") or {}).get("id")
		room = by_id.get(str(room_id))
		if room is None:
			continue
		room["rateplans"].append({"rateplan_id": str(item.get("id")), "rateplan_name": attrs.get("title"),
		                          "sell_mode": attrs.get("sell_mode"), "currency": attrs.get("currency"),
		                          "occupancies": sorted({int(o["occupancy"]) for o in attrs.get("options") or []
		                                                 if str(o.get("occupancy") or "").isdigit()})})
	return {"hotel_id": prop.get("id") or pid, "hotel_name": prop.get("title"),
	        "currency": prop.get("currency"), "timezone": prop.get("timezone"),
	        "per_rate_plan": True, "rooms": rooms}


def push_ari(conn, snapshot) -> tuple[bool, str]:
	"""The seam's whole-snapshot push, as ranges, in two calls at most (one
	availability, one restrictions). Channex connections normally go through
	the outbox (kamra.channel_ari), which sends only what changed."""
	from kamra.channel_ari import compress
	availability, rates = {}, {}
	for rt in snapshot:
		room = availability.setdefault(rt["external_room_id"], {})
		for d in rt["days"]:
			room[d["date"]] = {"availability": d["available"]}
			if rt.get("external_rate_id") and float(d.get("rate") or 0) > 0:
				rates.setdefault(rt["external_rate_id"], {})[d["date"]] = {"rate": d["rate"]}
	sent = {}
	try:
		for kind, cells in (("availability", availability), ("restrictions", rates)):
			changes = compress(cells)
			if changes:
				push_ari_changes(conn, kind, changes)
				sent[kind] = sum(len(c) for c in cells.values())
	except ChannexError as exc:
		return False, exc.detail[:280] or str(exc)[:280]
	return True, f"{sent.get('availability', 0)} availability, {sent.get('restrictions', 0)} rate values"


def booking_feed(conn) -> list[dict]:
	"""The property's unacknowledged booking revisions, oldest first, read
	with the connection's own key."""
	pid = conn.external_property_id
	if not pid:  # unfiltered, the feed holds every property of the account
		return []
	return [_attributes(item) for item in _all_pages(conn, "booking_revisions/feed", {
		"filter[property_id]": pid, "order[inserted_at]": "asc"})]


def ack_booking(conn, revision_id: str) -> None:
	"""Tell Channex the revision is stored; the feed stops sending it. Channex
	then drops the guest's contact details, so ack only after the save."""
	_request(conn, "POST", f"booking_revisions/{revision_id}/ack")


def parse_webhook(conn, payload) -> list[dict]:
	"""A Channex booking revision -> normalized events, one per room.

	Takes a revision's attributes (from the feed) or a webhook that carries
	them: {event: "booking", payload: {status, ota_reservation_code,
	ota_name, arrival_date, departure_date, customer{...}, rooms[...]}}.
	Anything else (Channex's usual booking_id/revision_id notice, its test
	message) yields no events. The first room keeps the bare reference, the
	others "<reference>-<n>"."""
	body = (payload.get("payload") or payload) if isinstance(payload, dict) else None
	if not isinstance(body, dict):
		return []
	ref = str(body.get("ota_reservation_code") or body.get("unique_id") or "")
	if not (ref or body.get("rooms")):
		return []
	status = (body.get("status") or "new").lower()
	event = {"new": "book", "modified": "modify",
	         "cancelled": "cancel"}.get(status, "book")
	customer = body.get("customer") or {}
	rooms = body.get("rooms") or [{}]
	out = []
	for i, room in enumerate(rooms):
		days = room.get("days") or {}
		total = sum(float(v or 0) for v in days.values()) or float(
			room.get("amount") or (body.get("amount") if len(rooms) == 1 else 0) or 0)
		occ = room.get("occupancy") or {}
		out.append({
			"event": event,
			"booking_id": ref,
			"channel_booking_id": str(body.get("booking_id") or ""),
			"ota_ref": f"{ref}-{i}" if ref and i else ref,
			# a room line dropped by one modify may come back in a later one
			"reopen": True,
			"channel": body.get("ota_name") or "OTA",
			"room_type_external_id": room.get("room_type_id") or "",
			"check_in": room.get("checkin_date") or body.get("arrival_date"),
			"check_out": room.get("checkout_date") or body.get("departure_date"),
			"adults": int(occ.get("adults") or 2),
			"children": int(occ.get("children") or 0),
			"guest_name": " ".join(filter(None, [customer.get("name"),  # nosemgrep: frappe-no-functional-code -- filter(None, ...) drops empty parts; equivalent to a comprehension
			                                     customer.get("surname")]))
			              or "OTA Guest",
			"phone": customer.get("phone") or "",
			"email": customer.get("mail") or customer.get("email") or "",
			"total": total,
			"nightly": [{"date": k, "amount": float(v or 0)} for k, v in sorted(days.items())],
			"currency": body.get("currency") or "",
			"notes": body.get("notes") or "",
		})
	# a cancel reaches every room of the booking through booking_id
	return out[:1] if event == "cancel" else out


# ---------------------------------------------------------------------------
# Reviews and guest messages (#537): the Messages & Reviews app on the
# Channex property. Without it Channex answers 403 (ChannexError.status).
# ---------------------------------------------------------------------------

def _rel_id(item: dict, name: str) -> str | None:
	data = ((item.get("relationships") or {}).get(name) or {}).get("data") or {}
	return str(data["id"]) if data.get("id") else None


def _ours(conn, item: dict) -> bool:
	"""Lists are account-wide: keep this property's items (an item that names
	no property is kept, the account key being the property's own)."""
	pid = _rel_id(item, "property")
	return not pid or pid == conn.external_property_id


def _review(attrs: dict, booking_id=None) -> dict:
	refused = {"reply_error": human_error(attrs["reply_error"])} if attrs.get("reply_error") else {}
	return {**refused, "external_id": str(attrs.get("id") or ""),
	        "source": attrs.get("ota") or "",
	        "score": attrs.get("overall_score"),
	        "content": attrs.get("content") or "",
	        "guest_name": attrs.get("guest_name") or attrs.get("reviewer_name") or "",
	        "received_at": attrs.get("received_at"),
	        "reply": attrs.get("reply") or "",
	        "replied": bool(attrs.get("is_replied")),
	        "ota_reservation_id": attrs.get("ota_reservation_id") or "",
	        "booking_id": booking_id or attrs.get("booking_id")}


def fetch_reviews(conn) -> list[dict]:
	"""Every review of the property, normalized (see guest_inbox.store_review).
	# ponytail: reads every page each run; stop at known ids if lists grow large"""
	return [_review(_attributes(item), _rel_id(item, "booking"))
	        for item in _all_pages(conn, "reviews", {}) if _ours(conn, item)]


def reply_review(conn, external_id: str, text: str) -> None:
	_request(conn, "POST", f"reviews/{external_id}/reply", payload={"reply": {"reply": text}})


def _message(attrs: dict, thread_id=None, booking_id=None) -> dict:
	sender = (attrs.get("sender") or "guest").lower()
	enquiry = (attrs.get("meta") or {}).get("booking_details") or {}
	links = [a if isinstance(a, str) else (a or {}).get("url") for a in attrs.get("attachments") or []]
	return {"external_id": str(attrs.get("id") or ""), "thread_id": thread_id,
	        "booking_id": booking_id, "sender": sender,
	        "content": attrs.get("message") or "",
	        "attachments": [a for a in links if a],
	        "details": _enquiry(enquiry), "guest_name": enquiry.get("guest_name") or "",
	        "sent_at": attrs.get("inserted_at")}


def _enquiry(d: dict) -> dict:
	"""What a guest asks for before booking (Airbnb), under our own names."""
	out = {"check_in": d.get("checkin_date"), "check_out": d.get("checkout_date"),
	       "nights": d.get("nights"), "adults": d.get("number_of_adults"),
	       "children": d.get("number_of_children"), "infants": d.get("number_of_infants"),
	       "pets": d.get("number_of_pets"), "listing": d.get("listing_name"),
	       "payout": d.get("expected_payout_amount_accurate") or d.get("payout_amount"),
	       "currency": d.get("currency")}
	return {k: v for k, v in out.items() if v not in (None, "", 0)}


def _thread(item: dict) -> dict:
	attrs = item.get("attributes") or {}
	return {"thread_id": str(item.get("id")), "booking_id": _rel_id(item, "booking"),
	        "guest_name": attrs.get("title") or "", "channel": attrs.get("provider") or "",
	        "count": attrs.get("message_count")}


def fetch_threads(conn) -> list[dict]:
	"""The property's conversations: guest, site, booking, number of messages."""
	return [_thread(t) for t in _all_pages(conn, "message_threads", {}) if _ours(conn, t)]


def fetch_thread(conn, thread_id: str) -> dict:
	return _thread(_request(conn, "GET", f"message_threads/{thread_id}").get("data") or {})


def fetch_messages(conn, thread: dict) -> list[dict]:
	"""Every message of one conversation from fetch_threads, normalized."""
	tid = thread["thread_id"]
	return [_message(_attributes(m), tid, thread.get("booking_id"))
	        for m in _all_pages(conn, f"message_threads/{tid}/messages", {})]


MAX_ATTACHMENT = 15 * 1024 * 1024


def fetch_attachment(conn, link: str) -> tuple[bytes, str]:
	"""(content, content type) of a message attachment. Channex gives a link
	relative to its API; the API key goes to that address only, never to
	another site the link names or forwards to."""
	import requests

	from kamra.webhooks import safe_request, validate_target_url
	base = (conn.endpoint or DEFAULT_ENDPOINT).rstrip("/") + "/"
	url = link if link.startswith(("https://", "http://")) else base + link.lstrip("/")
	try:
		for _hop in range(4):
			headers = {}
			if url.startswith(base):
				headers["user-api-key"] = conn.get_password("api_key", raise_exception=False) or ""
			else:
				validate_target_url(url)
			res = safe_request("GET", url, headers=headers, timeout=20, stream=True, allow_redirects=False)
			if res.status_code not in (301, 302, 303, 307, 308):
				break
			url = requests.compat.urljoin(url, res.headers.get("location") or "")
		if res.status_code != 200:
			raise ChannexError(res.status_code, "attachment not available")
		data = b""
		for chunk in res.iter_content(64 * 1024):
			data += chunk
			if len(data) > MAX_ATTACHMENT:
				raise ChannexError(0, "attachment is too large")
	except requests.RequestException as exc:
		raise ChannexError(0, type(exc).__name__) from None
	return data, (res.headers.get("content-type") or "").split(";")[0].strip().lower()


def send_message(conn, text: str, thread_id: str | None = None,
                 booking_id: str | None = None) -> dict:
	"""Send into the guest's thread (or the booking's, when no thread yet)."""
	path = f"message_threads/{thread_id}/messages" if thread_id else f"bookings/{booking_id}/messages"
	data = _request(conn, "POST", path, payload={"message": {"message": text}}).get("data") or {}
	return _message(_attributes(data), thread_id or _rel_id(data, "message_thread"), booking_id)


def booking_reference(conn, booking_id: str) -> str | None:
	"""The OTA's reservation code of a Channex booking (Reservation.ota_ref)."""
	attrs = (_request(conn, "GET", f"bookings/{booking_id}").get("data") or {}).get("attributes") or {}
	return attrs.get("ota_reservation_code")


def parse_inbox_webhook(conn, payload) -> tuple[str, dict] | None:
	"""A `message`, `inquiry`, `review`, `updated_review`, `message_failed` or
	`message_thread_booking_assigned` webhook -> ("message" | "review" |
	"thread" | "failed", normalized item); None for any other event."""
	if not isinstance(payload, dict):
		return None
	event, body = payload.get("event"), payload.get("payload") or {}
	if not isinstance(body, dict) or (body.get("property_id") or conn.external_property_id) != conn.external_property_id:
		return None
	if event == "message":
		item = _message(body, body.get("message_thread_id"), body.get("booking_id"))
		item["sent_at"] = item["sent_at"] or payload.get("timestamp")
		return "message", item
	if event == "inquiry":
		# Airbnb enquiry: Channex documents booking_details and the thread,
		# not a message id. The same enquiry also lands as a system message.
		thread_id = body.get("message_thread_id")
		if not thread_id:
			return None
		details = body.get("booking_details") or {}
		mid = body.get("id") or body.get("message_id")
		feed = body.get("live_feed_event_id") or thread_id
		item = _message({
			"id": str(mid) if mid else f"inquiry:{feed}",
			"message": "inquiry",
			"sender": "system",
			"meta": {"booking_details": details},
			"inserted_at": payload.get("timestamp"),
		}, str(thread_id), body.get("booking_id"))
		return "message", item
	if event == "message_failed":
		# Channex does not publish this payload: take the usual field names
		mid = body.get("message_id") or body.get("id")
		error = human_error(body.get("error_code") or body.get("error") or body.get("reason") or "")
		return ("failed", {"external_id": str(mid), "error": error}) if mid else None
	if event in ("review", "updated_review"):
		return "review", _review(body)
	if event == "message_thread_booking_assigned" and body.get("message_thread_id") and body.get("booking_id"):
		return "thread", {"thread_id": str(body["message_thread_id"]), "booking_id": str(body["booking_id"])}
	return None


# ---------------------------------------------------------------------------
# Rate parity and content (#559)
# ---------------------------------------------------------------------------

def fetch_rates(conn, date_from: str, date_to: str) -> dict[str, dict[str, str]]:
	"""The rate Channex holds for each rate plan of the property on each day
	(GET /restrictions, filter[restrictions]=rate): {rate_plan_id: {date:
	"200.00"}}. Channex sends these on to the OTAs."""
	body = _request(conn, "GET", "restrictions", params={
		"filter[property_id]": conn.external_property_id,
		"filter[date][gte]": date_from, "filter[date][lte]": date_to,
		"filter[restrictions]": "rate"})
	return {str(plan): {d: str(v.get("rate")) for d, v in (days or {}).items()
	                    if isinstance(v, dict) and v.get("rate") is not None}
	        for plan, days in (body.get("data") or {}).items()}


def _facility_ids(conn, kind: str) -> dict[str, str]:
	"""{normalised title: id} of Channex's facility list (kind
	"property_facilities" or "room_facilities")."""
	body = _request(conn, "GET", f"{kind}/options")
	return {_title_key((item.get("attributes") or {}).get("title")): str(item.get("id"))
	        for item in body.get("data") or [] if item.get("id")}


def _title_key(title) -> str:
	return "".join(ch for ch in str(title or "").lower() if ch.isalnum())


_PHOTO_LIMIT = {"properties": 30, "room_types": 10}
_BODY_KEY = {"properties": "property", "room_types": "room_type"}


def _put_content(conn, path: str, target: str, item: str, body: dict) -> dict:
	"""One PUT of one kind of content; its row of the report."""
	kind = path.split("/")[0]
	try:
		_request(conn, "PUT", path, payload={_BODY_KEY[kind]: body})
	except ChannexError as exc:
		return {"target": target, "item": item, "status": "rejected", "detail": exc.detail}
	return {"target": target, "item": item, "status": "accepted", "detail": ""}


def _push_photos(conn, path: str, target: str, photos: list[dict]) -> list[dict]:
	"""Kamra's photos replace the ones Channex holds: the old ones are
	removed in the same call, so a refused call changes nothing."""
	limit = _PHOTO_LIMIT[path.split("/")[0]]
	try:
		current = ((_attributes(_request(conn, "GET", path).get("data") or {})
		            .get("content") or {}).get("photos") or [])
	except ChannexError as exc:
		return [{"target": target, "item": "photos", "status": "rejected", "detail": exc.detail}]
	sent = [{"url": p["url"], "kind": "photo", "position": i, "description": p.get("caption") or None}
	        for i, p in enumerate(photos[:limit])]
	gone = [{"id": p["id"], "url": p.get("url"), "is_removed": True} for p in current if p.get("id")]
	row = _put_content(conn, path, target, "photos", {"content": {"photos": gone + sent}})
	return [dict(row, count=len(sent))] + [
		{"target": target, "item": "photos", "status": "rejected", "url": p["url"],
		 "detail": f"Channex keeps at most {limit} photos here."} for p in photos[limit:]]


def _push_one(conn, path: str, target: str, content: dict, facilities: dict) -> list[dict]:
	rows = []
	if content.get("description"):
		rows.append(_put_content(conn, path, target, "description",
		                         {"content": {"description": content["description"]}}))
	if content.get("photos"):
		rows += _push_photos(conn, path, target, content["photos"])
	amenities = content.get("amenities") or []
	ids = [facilities[_title_key(a)] for a in amenities if _title_key(a) in facilities]
	unknown = [a for a in amenities if _title_key(a) not in facilities]
	if ids:
		rows.append(dict(_put_content(conn, path, target, "amenities", {"facilities": ids}), count=len(ids)))
	if unknown:
		rows.append({"target": target, "item": "amenities", "status": "rejected",
		             "detail": "No Channex facility with this name: " + ", ".join(unknown)})
	return rows


def push_content(conn, content: dict) -> list[dict]:
	"""Send the property's and each mapped room type's description, photos
	and amenities (PUT /properties/:id, PUT /room_types/:id). Each kind goes
	in its own call, so one refusal leaves the rest standing. Amenities go as
	Channex facility ids, matched by name. Returns one report row per target
	and kind: {target, item, status: accepted | rejected, detail}."""
	prop = content.get("property") or {}
	rows = _push_one(conn, f"properties/{conn.external_property_id}", "property", prop,
	                 _facility_ids(conn, "property_facilities") if prop.get("amenities") else {})
	rooms = content.get("room_types") or []
	room_facilities = _facility_ids(conn, "room_facilities") if any(r.get("amenities") for r in rooms) else {}
	for room in rooms:
		rows += _push_one(conn, f"room_types/{room['external_room_id']}", room["room_type"], room,
		                  room_facilities)
	return rows
