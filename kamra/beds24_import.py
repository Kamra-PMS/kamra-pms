"""Bounded, minimized Beds24 DEV preview and immutable snapshot staging.

Only the explicitly whitelisted DEV Company/Property and Beds24 property
370692 are supported. All provider operations are GETs. Staging never
creates Rooms, BAR prices, inventory, reservations or outbound mappings.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
from datetime import date, datetime

import frappe

from kamra.beds24_tenant import assert_connection_scope
from kamra.channels.beds24 import Beds24Error, Beds24RateLimited, Client

SNAPSHOT = "Beds24 DEV Snapshot"
EXTERNAL_PROPERTY = "370692"
MAX_PAGES = 3
MAX_RECORDS = 500
MAX_BYTES = 1000000
_SCOPE_PATTERN = re.compile(
	r"(?:(?:read|write|all):)?(?:bookings(?:-personal|-financial)?|inventory|properties|accounts|channels)"
)
STATUSES = ("confirmed", "new", "request", "inquiry", "cancelled", "black")
LIMITATIONS = [
	"Staged metadata and dated snapshots only; no operational records were imported.",
	"Daily prices do not establish a global Room Type BAR price or complete occupancy pricing.",
	"Raw numAvail is retained without interpreting availability or subtracting bookings.",
	"Physical room numbers are unverified; no Rooms or Room Types are created.",
	"Bookings are restricted to arrivals within the inclusive date window and contain no guest identity.",
	"Read outcomes demonstrate only these GETs; write access and OTA provisioning are not tested.",
]


def _fail():
	frappe.throw("The Beds24 DEV snapshot request is not authorized or no longer matches its preview.",
		frappe.PermissionError)


def _config_enabled(key):
	return (getattr(frappe, "conf", {}) or {}).get(key) in (True, 1, "1")


def _connection(name, *, write=False):
	if not isinstance(name, str) or not name or len(name) > 140:
		_fail()
	conn = frappe.get_doc("Channel Manager Connection", name)
	require_dev_scope(conn, write=write)
	return conn


def require_dev_scope(conn, *, write=True):
	"""Shared fail-closed DEV gate; performs no HTTP or credential lookup."""
	assert_connection_scope(conn)
	config = getattr(frappe, "conf", {}) or {}
	if (not _config_enabled("developer_mode") or str(conn.external_property_id) != EXTERNAL_PROPERTY
		or not config.get("beds24_dev_company") or not config.get("beds24_dev_property")
		or str(config["beds24_dev_company"]) != str(conn.get("company"))
		or str(config["beds24_dev_property"]) != str(conn.property)):
		_fail()
	if write and not _config_enabled("beds24_dev_import_enabled"):
		_fail()


def _window(start, end, max_pages):
	try:
		first, last = date.fromisoformat(str(start)), date.fromisoformat(str(end))
		pages = int(max_pages)
	except (ValueError, TypeError):
		_fail()
	if (str(first) != str(start) or str(last) != str(end) or last < first or (last - first).days > 6
		or isinstance(max_pages, bool) or str(pages) != str(max_pages) or not 1 <= pages <= MAX_PAGES):
		_fail()
	return {"start": str(first), "end": str(last), "max_pages": pages}


def _id(value):
	if isinstance(value, bool) or not re.fullmatch(r"[1-9][0-9]{0,17}", str(value)):
		raise ValueError("invalid_identifier")
	return int(value)


def _number(value):
	if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
		raise ValueError("invalid_number")
	return value


def _text(value, limit=140):
	if not isinstance(value, str) or not value or len(value) > limit or any(ord(c) < 32 for c in value):
		raise ValueError("invalid_metadata")
	return value


def _date(value):
	parsed = date.fromisoformat(str(value))
	if str(parsed) != str(value):
		raise ValueError("invalid_date")
	return str(parsed)


def _stamp(value):
	if not isinstance(value, str) or not 19 <= len(value) <= 35:
		raise ValueError("invalid_modified_time")
	return datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat()


def _canonical(value):
	return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value):
	return hashlib.sha256(_canonical(value).encode()).hexdigest()


def _keys(value, required, optional=()):
	if not isinstance(value, dict) or set(value) - set(required) - set(optional) or set(required) - set(value):
		raise ValueError("invalid_snapshot_fields")


def validate_snapshot_payload(data):
	"""Pure, strict DTO allowlist shared with the immutable staging DocType."""
	_keys(data, {"version", "scope", "window", "datasets", "operational_import", "limitations"})
	if type(data["version"]) is not int or data["version"] != 1 or data["operational_import"] is not False:
		raise ValueError("invalid_snapshot_version")
	if data["limitations"] != LIMITATIONS:
		raise ValueError("invalid_snapshot_limitations")
	scope, window = data["scope"], data["window"]
	_keys(scope, {"connection", "company", "property", "external_property_id"})
	for field in ("connection", "company", "property"):
		_text(scope[field])
	if scope["external_property_id"] != EXTERNAL_PROPERTY:
		raise ValueError("invalid_snapshot_property")
	_keys(window, {"start", "end", "max_pages"})
	first, last = date.fromisoformat(_date(window["start"])), date.fromisoformat(_date(window["end"]))
	if last < first or (last - first).days > 6 or type(window["max_pages"]) is not int or not 1 <= window["max_pages"] <= MAX_PAGES:
		raise ValueError("invalid_snapshot_window")
	names = {"token_details", "property", "room_types", "daily_price_rules", "calendar_rates", "calendar_inventory", "bookings"}
	_keys(data["datasets"], names)
	for name, dataset in data["datasets"].items():
		_keys(dataset, {"status", "data"}, {"http_status", "retry_after"})
		if dataset["status"] not in {"ok", "truncated", "forbidden", "unavailable", "rate_limited",
			"invalid_response", "not_requested_credit_pause"}:
			raise ValueError("invalid_dataset_status")
		if "http_status" in dataset and (type(dataset["http_status"]) is not int or not 0 <= dataset["http_status"] <= 599):
			raise ValueError("invalid_http_status")
		if "retry_after" in dataset and (type(dataset["retry_after"]) is not int or not 1 <= dataset["retry_after"] <= 86400):
			raise ValueError("invalid_retry_delay")
		rows = dataset["data"]
		if not isinstance(rows, list) or len(rows) > MAX_RECORDS or (name in {"token_details", "property"} and len(rows) > 1):
			raise ValueError("invalid_dataset_rows")
		if dataset["status"] not in {"ok", "truncated"} and rows:
			raise ValueError("unexpected_failed_dataset_data")
		for row in rows:
			if name == "token_details":
				_keys(row, {"scopes", "only_property_id"})
				if row["only_property_id"] is not None and _id(row["only_property_id"]) != int(EXTERNAL_PROPERTY):
					raise ValueError("invalid_token_property")
				if not isinstance(row["scopes"], list) or len(row["scopes"]) > 30 or any(
					not isinstance(s, str) or not _SCOPE_PATTERN.fullmatch(s)
					for s in row["scopes"]):
					raise ValueError("invalid_token_scopes")
			elif name == "property":
				_keys(row, {"id", "name", "currency"})
				if _id(row["id"]) != int(EXTERNAL_PROPERTY) or not re.fullmatch(r"[A-Z]{3}", row["currency"]):
					raise ValueError("invalid_property_metadata")
				_text(row["name"])
			elif name == "room_types":
				_keys(row, {"id", "name", "qty", "max_people"}, {"max_adults", "max_children"})
				_id(row["id"])
				_text(row["name"])
				_id(row["qty"])
				_id(row["max_people"])
				for field in ("max_adults", "max_children"):
					if field in row and (type(row[field]) is not int or not 0 <= row[field] <= row["max_people"]):
						raise ValueError("invalid_capacity")
			elif name == "daily_price_rules":
				_keys(row, {"room_id", "external_rate_id", "price_for", "linked"}, {"name"})
				room_id = _id(row["room_id"])
				if "name" in row:
					_text(row["name"])
				if not re.fullmatch(fr"{room_id}:price([1-9]|1[0-6])", row["external_rate_id"]) or type(row["linked"]) is not bool:
					raise ValueError("invalid_price_identity")
				basis = row["price_for"]
				_keys(basis, {"type"}, {"up_to_person"})
				if basis["type"] not in {"perPerson", "maxCapacity", "upToPerson"}:
					raise ValueError("invalid_price_basis")
				if basis["type"] == "upToPerson":
					_id(basis.get("up_to_person"))
				elif "up_to_person" in basis:
					raise ValueError("unexpected_occupancy_value")
			elif name in {"calendar_rates", "calendar_inventory"}:
				field = "prices" if name == "calendar_rates" else "raw_num_avail"
				_keys(row, {"room_id", "from", "to", field})
				_id(row["room_id"])
				start, end = _date(row["from"]), _date(row["to"])
				if not window["start"] <= start <= end <= window["end"]:
					raise ValueError("calendar_outside_window")
				if field == "prices":
					prices = row["prices"]
					if not isinstance(prices, dict) or not prices or set(prices) - {f"price{i}" for i in range(1, 17)}:
						raise ValueError("invalid_price_fields")
					for value in prices.values():
						if value is not None:
							_number(value)
				elif type(row["raw_num_avail"]) is not int:
					raise ValueError("invalid_raw_inventory")
			else:
				_keys(row, {"id", "room_id", "status", "arrival", "departure", "modified_time"},
					{"adults", "children", "room_quantity"})
				_id(row["id"])
				_id(row["room_id"])
				_stamp(row["modified_time"])
				arrival, departure = _date(row["arrival"]), _date(row["departure"])
				if row["status"] not in STATUSES or not window["start"] <= arrival <= window["end"] or departure <= arrival:
					raise ValueError("invalid_booking_window")
				for field in ("adults", "children", "room_quantity"):
					if field in row and (type(row[field]) is not int or row[field] < 0):
						raise ValueError("invalid_booking_occupancy")
	if len(_canonical(data).encode()) > MAX_BYTES:
		raise ValueError("oversized_snapshot")


def _dataset(fn, pause):
	if pause[0]:
		return {"status": "not_requested_credit_pause", "data": []}
	try:
		data, truncated = fn()
		return {"status": "truncated" if truncated else "ok", "data": data}
	except Beds24RateLimited as exc:
		pause[0] = True
		return {"status": "rate_limited", "http_status": 429, "retry_after": exc.retry_after, "data": []}
	except Beds24Error as exc:
		return {"status": "forbidden" if exc.status == 403 else "unavailable",
			"http_status": exc.status, "data": []}
	except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
		return {"status": "invalid_response", "data": []}


def _pages(client, path, params, limit):
	items, seen = [], set()
	for _ in range(limit):
		body = client._page(client.request("GET", path, params=client._scope(params))[0])
		remaining = MAX_RECORDS - len(items)
		items.extend(body["data"][:remaining])
		if len(body["data"]) > remaining:
			return items, True
		if not body["pages"]["nextPageExists"]:
			return items, False
		if len(items) >= MAX_RECORDS:
			return items, True
		link = body["pages"]["nextPageLink"]
		if link in seen:
			raise ValueError("repeated_page")
		seen.add(link)
		params = client._next_params(link, path)
	return items, True


def _token_details(client):
	body = client.request("GET", "authentication/details")[0]
	if not isinstance(body, dict) or body.get("validToken") is not True:
		raise ValueError("invalid_token_details")
	token = body.get("token") or {}
	only_property = token.get("onlyPropertyId")
	if only_property is not None and _id(only_property) != int(EXTERNAL_PROPERTY):
		raise ValueError("wrong_token_property")
	scopes = token.get("scopes")
	if not isinstance(scopes, list) or len(scopes) > 30 or any(
		not isinstance(s, str) or not _SCOPE_PATTERN.fullmatch(s) for s in scopes):
		raise ValueError("invalid_scopes")
	return [{"scopes": sorted(set(scopes)), "only_property_id": only_property}], False


def _property_datasets(client):
	prop = client.get_property()
	currency = _text(prop.get("currency"), 3)
	if not re.fullmatch(r"[A-Z]{3}", currency):
		raise ValueError("invalid_currency")
	rooms, rules, seen = [], [], set()
	for room in prop["roomTypes"]:
		room_id = _id(room.get("id"))
		if room_id in seen or _id(room.get("propertyId", prop["id"])) != int(EXTERNAL_PROPERTY):
			raise ValueError("invalid_room_identity")
		seen.add(room_id)
		row = {"id": room_id, "name": _text(room.get("name")), "qty": _id(room.get("qty")),
			"max_people": _id(room.get("maxPeople"))}
		for source, target in (("maxAdult", "max_adults"), ("maxChildren", "max_children")):
			if room.get(source) is not None:
				value = _number(room[source])
				if not isinstance(value, int) or value < 0 or value > row["max_people"]:
					raise ValueError("invalid_capacity")
				row[target] = value
		rooms.append(row)
		for rule in room.get("priceRules") or []:
			slot = _id(rule.get("id"))
			if slot > 16:
				raise ValueError("invalid_price_slot")
			basis = rule.get("priceFor") or {}
			kind = basis.get("type")
			if kind not in ("maxCapacity", "upToPerson", "perPerson"):
				raise ValueError("invalid_price_basis")
			price_for = {"type": kind}
			if kind == "upToPerson":
				price_for["up_to_person"] = _id(basis.get("upToPersonValue"))
			rule_dto = {"room_id": room_id, "external_rate_id": f"{room_id}:price{slot}",
				"price_for": price_for, "linked": (rule.get("priceLinking") or {}).get("priceId") is not None}
			if rule.get("name"):
				rule_dto["name"] = _text(rule["name"])
			rules.append(rule_dto)
	if len(rooms) > MAX_RECORDS or len(rules) > MAX_RECORDS:
		raise ValueError("oversized_property")
	return {"property": [{"id": _id(prop["id"]), "name": _text(prop.get("name")), "currency": currency}],
		"room_types": sorted(rooms, key=lambda r: r["id"]),
		"daily_price_rules": sorted(rules, key=lambda r: r["external_rate_id"])}


def _calendar(client, window):
	rows, truncated = _pages(client, "inventory/rooms/calendar", {
		"startDate": window["start"], "endDate": window["end"], "includeNumAvail": True,
		"includePrices": True, "includeOverride": True}, window["max_pages"])
	rates, inventory = [], []
	for room in rows:
		room_id = _id(room.get("roomId"))
		if _id(room.get("propertyId", EXTERNAL_PROPERTY)) != int(EXTERNAL_PROPERTY):
			raise ValueError("wrong_calendar_property")
		for entry in room.get("calendar") or []:
			start, end = _date(entry.get("from")), _date(entry.get("to", entry.get("from")))
			if not window["start"] <= start <= end <= window["end"]:
				raise ValueError("calendar_outside_window")
			base = {"room_id": room_id, "from": start, "to": end}
			prices = {}
			for slot in range(1, 17):
				key = f"price{slot}"
				if key in entry:
					prices[key] = None if entry[key] is None else _number(entry[key])
			if prices:
				rates.append(dict(base, prices=prices))
			if "numAvail" in entry:
				count = entry["numAvail"]
				if not isinstance(count, int) or isinstance(count, bool):
					raise ValueError("invalid_raw_inventory")
				inventory.append(dict(base, raw_num_avail=count))
			if len(rates) > MAX_RECORDS or len(inventory) > MAX_RECORDS:
				raise ValueError("oversized_calendar")
	return {"rates": sorted(rates, key=lambda r: (r["room_id"], r["from"], r["to"])),
		"inventory": sorted(inventory, key=lambda r: (r["room_id"], r["from"], r["to"]))}, truncated


def _bookings(client, window):
	params = {"arrivalFrom": window["start"], "arrivalTo": window["end"], "status": list(STATUSES),
		"includeGuests": False, "includeInvoiceItems": False, "includeInfoItems": False,
		"includeBookingGroup": False}
	rows, seen, link, truncated = [], set(), None, False
	for page in range(window["max_pages"]):
		body = client.get_bookings(next_page_link=link) if link else client.get_bookings(params=params)
		for item in body["data"]:
			booking_id = _id(item.get("id"))
			if booking_id in seen or _id(item.get("propertyId")) != int(EXTERNAL_PROPERTY):
				raise ValueError("duplicate_or_wrong_booking")
			seen.add(booking_id)
			arrival, departure = _date(item.get("arrival")), _date(item.get("departure"))
			if not window["start"] <= arrival <= window["end"] or departure <= arrival or item.get("status") not in STATUSES:
				raise ValueError("booking_outside_window")
			if len(rows) >= MAX_RECORDS:
				return rows, True
			row = {"id": booking_id, "room_id": _id(item.get("roomId")), "status": item["status"],
				"arrival": arrival, "departure": departure, "modified_time": _stamp(item.get("modifiedTime"))}
			for source, target in (("numAdult", "adults"), ("numChild", "children"), ("roomQty", "room_quantity")):
				if source in item:
					value = _number(item[source])
					if not isinstance(value, int) or value < 0:
						raise ValueError("invalid_occupancy")
					row[target] = value
			rows.append(row)
		if not body["pages"]["nextPageExists"]:
			break
		link = body["pages"]["nextPageLink"]
		if link in seen:
			raise ValueError("repeated_booking_page")
		seen.add(link)
		truncated = page == window["max_pages"] - 1
	return sorted(rows, key=lambda r: r["id"]), truncated


def _preview(conn, window):
	client, pause, datasets = Client(conn), [False], {}
	datasets["token_details"] = _dataset(lambda: _token_details(client), pause)
	property_data = _dataset(lambda: (_property_datasets(client), False), pause)
	for name in ("property", "room_types", "daily_price_rules"):
		datasets[name] = dict(property_data, data=property_data["data"].get(name, [])
			if isinstance(property_data["data"], dict) else [])
	calendar = _dataset(lambda: _calendar(client, window), pause)
	for name, key in (("calendar_rates", "rates"), ("calendar_inventory", "inventory")):
		datasets[name] = dict(calendar, data=calendar["data"].get(key, []) if isinstance(calendar["data"], dict) else [])
	datasets["bookings"] = _dataset(lambda: _bookings(client, window), pause)
	data = {"version": 1, "scope": {"connection": conn.name, "company": conn.get("company"),
		"property": conn.property, "external_property_id": EXTERNAL_PROPERTY}, "window": window,
		"datasets": datasets, "operational_import": False, "limitations": LIMITATIONS}
	validate_snapshot_payload(data)
	return data


def _local_review_rows(doctype, conn, fields, filters):
	"""Permission-aware reads, bounded and checked again after retrieval."""
	rows = frappe.get_list(doctype, filters=filters, fields=fields,
		limit_page_length=MAX_RECORDS, order_by="name asc")
	if len(rows) > MAX_RECORDS:
		_fail()
	for row in rows:
		if (doctype == "Channel Room Mapping" and row.get("connection") != conn.name) or (
			doctype != "Channel Room Mapping" and row.get("property") != conn.property):
			_fail()
	return rows


def mapping_review(conn, data):
	"""Read-only comparison; names are candidates, never implicit links.

	This local review is deliberately excluded from immutable snapshot data
	and its digest. Reservation IDs/statuses establish reference collisions,
	not canonical booking revision equivalence or operational deduplication.
	"""
	assert_connection_scope(conn)
	if data["scope"] != {"connection": conn.name, "company": conn.get("company"),
		"property": conn.property, "external_property_id": EXTERNAL_PROPERTY}:
		_fail()
	mappings = _local_review_rows("Channel Room Mapping", conn,
		["name", "connection", "room_type", "external_room_id", "external_rate_id", "rate_plan"],
		{"connection": conn.name})
	room_types = _local_review_rows("Room Type", conn,
		["name", "property", "room_type_name", "disabled"], {"property": conn.property})
	rate_plans = _local_review_rows("Rate Plan", conn,
		["name", "property", "rate_plan_name", "disabled"], {"property": conn.property})
	by_local_room = {r["name"]: r for r in room_types}
	by_local_rate = {r["name"]: r for r in rate_plans}
	remote_rooms = {str(r["id"]): r for r in data["datasets"]["room_types"]["data"]}
	remote_rates = {r["external_rate_id"]: r for r in data["datasets"]["daily_price_rules"]["data"]}
	room_metadata_complete = data["datasets"]["room_types"]["status"] == "ok"
	rate_metadata_complete = data["datasets"]["daily_price_rules"]["status"] == "ok"
	by_room, by_rate, targets, mapping_errors = {}, {}, {}, {}
	for row in mappings:
		errors = mapping_errors.setdefault(row["name"], [])
		try:
			room_id = str(_id(row.get("external_room_id")))
		except ValueError:
			errors.append("invalid_external_room_id")
			continue
		by_room.setdefault(room_id, []).append(row)
		if room_id not in remote_rooms and room_metadata_complete:
			errors.append("external_room_missing_from_property")
		local_room = by_local_room.get(row.get("room_type"))
		if not local_room:
			errors.append("local_room_type_outside_property_or_missing")
		elif local_room.get("disabled"):
			errors.append("local_room_type_disabled")
		else:
			targets.setdefault(local_room["name"], set()).add(room_id)
		plan_id = row.get("rate_plan")
		if plan_id and (plan_id not in by_local_rate or by_local_rate[plan_id].get("disabled")):
			errors.append("rate_plan_outside_property_missing_or_disabled")
		rate_id = row.get("external_rate_id")
		if rate_id:
			by_rate.setdefault(str(rate_id), []).append(row)
			if not re.fullmatch(fr"{room_id}:price([1-9]|1[0-6])", str(rate_id)):
				errors.append("invalid_or_wrong_room_composite_price_id")
			elif rate_id not in remote_rates and rate_metadata_complete:
				errors.append("external_price_rule_missing")
	for rows in by_room.values():
		if len({r.get("room_type") for r in rows}) > 1:
			for row in rows:
				mapping_errors[row["name"]].append("external_room_maps_to_multiple_room_types")
	for rows in by_rate.values():
		if len(rows) > 1:
			for row in rows:
				mapping_errors[row["name"]].append("duplicate_composite_price_mapping")
	for row in mappings:
		if len(targets.get(row.get("room_type"), set())) > 1:
			mapping_errors[row["name"]].append("local_room_type_maps_to_multiple_external_rooms")

	def explicit(rows):
		return [{"mapping": row["name"], "room_type": row["room_type"], "rate_plan": row.get("rate_plan")}
			for row in rows if not mapping_errors[row["name"]]]

	rooms, prices, room_targets = [], [], {}
	for room_id, remote in remote_rooms.items():
		rows = by_room.get(room_id, [])
		conflicts = sorted({reason for row in rows for reason in mapping_errors[row["name"]]})
		valid = explicit(rows)
		state = "conflict" if conflicts else "explicit_mapping" if valid else "unmatched"
		rooms.append({"external_room_id": room_id, "external_name": remote["name"], "status": state,
			"explicit_mappings": valid, "conflicts": conflicts,
			"exact_name_candidates": [{"room_type": r["name"], "name": r["room_type_name"]}
				for r in room_types if not r.get("disabled") and r.get("room_type_name") == remote["name"]]})
		if state == "explicit_mapping":
			room_targets[room_id] = valid[0]["room_type"]
	for rate_id, remote in remote_rates.items():
		rows = by_rate.get(rate_id, [])
		conflicts = sorted({reason for row in rows for reason in mapping_errors[row["name"]]})
		valid = explicit(rows)
		prices.append({"external_rate_id": rate_id, "external_room_id": str(remote["room_id"]),
			"status": "conflict" if conflicts else "explicit_mapping" if valid else "unmatched",
			"explicit_mappings": valid, "conflicts": conflicts,
			"exact_name_candidates": [{"rate_plan": p["name"], "name": p["rate_plan_name"]}
				for p in rate_plans if not p.get("disabled") and remote.get("name")
				and p.get("rate_plan_name") == remote["name"]]})

	bookings = data["datasets"]["bookings"]["data"]
	refs = {f"B24:{EXTERNAL_PROPERTY}:{b['id']}" for b in bookings}
	reservations = _local_review_rows("Reservation", conn,
		["name", "property", "ota_ref", "status", "room_type"],
		{"property": conn.property, "ota_ref": ["in", sorted(refs)]}) if refs else []
	by_ref = {}
	for row in reservations:
		if row.get("ota_ref") not in refs:
			_fail()
		by_ref.setdefault(row["ota_ref"], []).append(row)
	booking_review = []
	for booking in bookings:
		ref = f"B24:{EXTERNAL_PROPERTY}:{booking['id']}"
		rows, conflicts = by_ref.get(ref, []), []
		if len(rows) > 1:
			conflicts.append("canonical_reference_collision")
		for row in rows:
			if row.get("room_type") not in by_local_room:
				conflicts.append("reservation_room_type_outside_property_or_missing")
			elif str(booking["room_id"]) in room_targets and row["room_type"] != room_targets[str(booking["room_id"])]:
				conflicts.append("reservation_room_mapping_mismatch")
			if row.get("status") in ("Checked In", "Checked Out", "No Show"):
				conflicts.append("stay_in_progress_or_closed")
			if row.get("status") == "Cancelled" and booking["status"] != "cancelled":
				conflicts.append("cancelled_reinstatement_requires_review")
		if booking["status"] == "black":
			conflicts.append("room_block_requires_review")
		booking_review.append({"booking_id": booking["id"], "canonical_ref": ref,
			"external_status": booking["status"],
			"status": "conflict" if conflicts else "existing_reference" if rows else "unmatched",
			"dedupe": "conflict" if conflicts else "reference_replay_candidate" if rows else "new_reference",
			"revision_check_required": bool(rows), "conflicts": sorted(set(conflicts)),
			"existing_reservations": [{"reservation": row["name"], "status": row["status"]} for row in rows]})
	return {"informational_only": True, "autolink_allowed": False,
		"comparison": "Explicit links and exact names; booking reference and status only, not revision equivalence.",
		"limits": {"max_rows_per_query": MAX_RECORDS,
			"local_results_complete": all(len(rows) < MAX_RECORDS for rows in (mappings, room_types, rate_plans, reservations)),
			"room_metadata_complete": room_metadata_complete, "price_metadata_complete": rate_metadata_complete,
			"booking_dataset_status": data["datasets"]["bookings"]["status"]},
		"rooms": rooms, "prices": prices, "bookings": booking_review,
		"mapping_conflicts": [{"mapping": name, "reasons": sorted(set(reasons))}
			for name, reasons in mapping_errors.items() if reasons]}


@frappe.whitelist()
def dry_run(connection, start, end, max_pages=3):
	conn = _connection(connection)
	window = _window(start, end, max_pages)
	data = _preview(conn, window)
	return {"preview_digest": _digest(data), "snapshot": data,
		"mapping_review": mapping_review(conn, data),
		"staging_enabled": _config_enabled("beds24_dev_import_enabled")}


def _lock_scope(conn):
	# Serialize duplicate imports and prevent a binding change while the
	# fresh GET preview is checked. No transaction commit occurs here.
	for doctype, name in (("Channel Manager Connection", conn.name), ("Property", conn.property),
		("PMS Company", conn.get("company"))):
		rows = frappe.db.get_values(doctype, {"name": name}, ["name"], as_dict=True, for_update=True)
		if len(rows) != 1:
			_fail()


@frappe.whitelist(methods=["POST"])
def apply_preview(connection, start, end, preview_digest, max_pages=3):
	conn = _connection(connection, write=True)
	window = _window(start, end, max_pages)
	if not isinstance(preview_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", preview_digest):
		_fail()
	_lock_scope(conn)
	# Reload and authorize after acquiring locks, then read the provider
	# again: the old DTO is never accepted as an import payload.
	conn = _connection(connection, write=True)
	data = _preview(conn, window)
	current_digest = _digest(data)
	if not hmac.compare_digest(current_digest, preview_digest):
		_fail()
	_connection(connection, write=True)
	name = frappe.db.get_value(SNAPSHOT, {"preview_digest": current_digest}, "name")
	if name:
		return {"outcome": "Staged", "snapshot": name, "idempotent": True, "operational_import": False}
	from kamra.beds24_bookings import dev_redaction_enabled
	if not dev_redaction_enabled(conn):
		_fail()
	doc = frappe.get_doc({"doctype": SNAPSHOT, "company": conn.get("company"), "property": conn.property,
		"connection": conn.name, "external_property_id": EXTERNAL_PROPERTY, "preview_digest": current_digest,
		"window_start": window["start"], "window_end": window["end"], "snapshot_json": _canonical(data),
		"import_status": "Staged", "imported_by": frappe.session.user, "imported_at": frappe.utils.now_datetime()})
	# Read-only DocType roles prohibit direct REST inserts. This is the sole
	# gated creation path; its controller validates binding and immutability.
	doc.insert(ignore_permissions=True)
	return {"outcome": "Staged", "snapshot": doc.name, "idempotent": False, "operational_import": False}
