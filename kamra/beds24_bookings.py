"""Beds24 booking ingress: ID-only durable wake-ups, canonical reads and repair.

No webhook body, payment field, token or guest detail is stored in the inbox.
Only the canonical GET /bookings snapshot may reach the existing reservation
core. All workers remain off until a connection explicitly enables inbound.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from uuid import uuid4

import frappe


STATUSES = ("confirmed", "new", "request", "inquiry", "cancelled", "black")
INBOX = "Beds24 Booking Inbox"
STATE = "Beds24 Booking State"
POLL = "Beds24 Poll State"
MAX_IDS = 100
MAX_PAGES = 25
MAX_ATTEMPTS = 12
MAX_BODY_BYTES = 262144
POLL_OVERLAP_SECONDS = 120


class NeedsReview(ValueError):
	"""A constant, safe reason code. Never include provider data in errors."""


def _positive_id(value) -> int:
	if isinstance(value, bool) or len(str(value or "")) > 18 or not str(value or "").isascii() or not str(value or "").isdigit():
		raise NeedsReview("invalid_identifier")
	value = int(value)
	if value <= 0:
		raise NeedsReview("invalid_identifier")
	return value


def _utcnow() -> datetime:
	return datetime.now(timezone.utc).replace(tzinfo=None)


def _datetime(value) -> datetime:
	try:
		if len(str(value)) < 19:
			raise ValueError
		out = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
	except (TypeError, ValueError):
		raise NeedsReview("invalid_modified_time") from None
	if out.tzinfo:
		out = out.astimezone(timezone.utc).replace(tzinfo=None)
	return out


def _stamp(value: datetime) -> str:
	return value.strftime("%Y-%m-%d %H:%M:%S.%f")


def _api_time(value: datetime) -> str:
	return value.strftime("%Y-%m-%dT%H:%M:%S")


def _key(connection: str, booking_id=None) -> str:
	raw = f"{connection}:{booking_id if booking_id is not None else 'poll'}"
	return hashlib.sha256(raw.encode()).hexdigest()


def _connection(name: str, *, locked=False):
	from kamra.beds24_tenant import assert_connection_binding

	conn = frappe.get_doc("Channel Manager Connection", name, **({"for_update": True} if locked else {}))
	assert_connection_binding(conn)
	if conn.provider != "Beds24" or not conn.active or not conn.get("beds24_inbound_enabled"):
		raise NeedsReview("connection_inactive")
	_positive_id(conn.external_property_id)
	if frappe.db.count("Channel Manager Connection", {"property": conn.property, "provider": "Beds24",
	                                                    "active": 1, "beds24_inbound_enabled": 1}) > 1:
		raise NeedsReview("multiple_inbound_connections")
	return conn


def _lock_connection(conn) -> None:
	# All creation and processing for this connection use the same short DB
	# lock. Network calls happen BEFORE taking it, never while it is held.
	# Configuration takes Property before Connection too. Use one order even
	# when an opted-in connection is concurrently disabled or reconfigured.
	frappe.db.get_value("Property", conn.property, "name", for_update=True)
	frappe.db.get_value("Channel Manager Connection", conn.name, "name", for_update=True)


def _ensure(doctype: str, name: str, values: dict):
	# Caller holds the connection lock, including initial creation.
	if not frappe.db.exists(doctype, name):
		frappe.get_doc(dict(values, doctype=doctype, name=name, external_key=name)).insert(
			ignore_permissions=True)
	frappe.db.get_value(doctype, name, "name", for_update=True)
	return frappe.get_doc(doctype, name)


def _rows(payload) -> list[dict]:
	if isinstance(payload, list):
		rows = payload
	elif isinstance(payload, dict) and isinstance(payload.get("booking"), dict):
		rows = [payload["booking"]]  # official API V2 webhook envelope
	elif isinstance(payload, dict) and "id" in payload:
		rows = [payload]
	elif isinstance(payload, dict) and isinstance(payload.get("data"), list):
		rows = payload["data"]
	else:
		raise NeedsReview("invalid_envelope")
	if not rows or len(rows) > MAX_IDS or not all(isinstance(r, dict) for r in rows):
		raise NeedsReview("invalid_envelope")
	return rows


def booking_ids(payload) -> list[int]:
	"""Ignore everything except IDs; full webhook data is never retained."""
	return sorted({_positive_id(row.get("id")) for row in _rows(payload)})


def _enqueue(name: str) -> None:
	frappe.enqueue("kamra.beds24_bookings.process_inbox", inbox=name, queue="short",
	               job_id=f"beds24-booking:{name}", deduplicate=True,
	               enqueue_after_commit=True)


def queue_ids(conn, ids: list[int], source: str = "Webhook") -> int:
	"""Persist wake-ups in the receiving transaction before acknowledging it."""
	from kamra.beds24_tenant import assert_connection_binding

	ids = sorted({_positive_id(i) for i in ids})
	if not ids or len(ids) > MAX_IDS:
		raise NeedsReview("invalid_identifiers")
	_lock_connection(conn)
	assert_connection_binding(conn)
	for booking_id in ids:
		name = _key(conn.name, booking_id)
		doc = _ensure(INBOX, name, {"connection": conn.name, "property": conn.property,
		                           "booking_id": str(booking_id), "generation": 0})
		frappe.db.set_value(INBOX, name, {
			"generation": int(doc.generation or 0) + 1, "status": "Pending",
			"source": source, "queued_at": _stamp(_utcnow()), "next_attempt_at": None,
			"attempts": 0, "detail": None}, update_modified=True)
		_enqueue(name)
	return len(ids)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def webhook(connection: str | None = None, **kwargs):
	"""Configure the Beds24 custom header X-Webhook-Secret; never a URL key."""
	connection = connection or (frappe.request.args.get("connection") if frappe.request else None)
	if not connection:
		frappe.throw("Beds24 webhook authentication failed.", frappe.PermissionError)
	try:
		conn = _connection(connection)
	except (NeedsReview, frappe.DoesNotExistError):
		frappe.throw("Beds24 webhook authentication failed.", frappe.PermissionError)
	secret = conn.get_password("webhook_secret", raise_exception=False)
	sent = frappe.get_request_header("X-Webhook-Secret") if frappe.request else None
	if not secret or not sent or not hmac.compare_digest(str(sent).encode(), str(secret).encode()):
		frappe.throw("Beds24 webhook authentication failed.", frappe.PermissionError)
	raw = frappe.request.data if frappe.request else b""
	if not raw or len(raw) > MAX_BODY_BYTES:
		frappe.throw("Invalid Beds24 webhook body.", frappe.ValidationError)
	try:
		ids = booking_ids(json.loads(raw))
	except (ValueError, TypeError):
		frappe.throw("Invalid Beds24 webhook body.", frappe.ValidationError)
	return {"ok": True, "queued": queue_ids(conn, ids)}


def _money(value) -> float:
	try:
		amount = Decimal(str(value))
	except (ValueError, TypeError, InvalidOperation):
		raise NeedsReview("invalid_price") from None
	if (not amount.is_finite() or amount <= 0 or amount > Decimal("99999999.99")
	        or amount != amount.quantize(Decimal("0.01"))):
		raise NeedsReview("invalid_price")
	return float(amount)


def dev_redaction_enabled(conn) -> bool:
	"""An explicitly whitelisted DEV target never imports actual guest identity.

	Do not depend on developer_mode here: disabling developer mode later must
	not let the repair poller restore personal fields into a DEV reservation.
	"""
	config = getattr(frappe, "conf", {}) or {}
	return bool(config.get("beds24_dev_company") and config.get("beds24_dev_property")
	            and str(config.get("beds24_dev_company")) == str(conn.get("company"))
	            and str(config.get("beds24_dev_property")) == str(conn.property)
	            and str(conn.external_property_id) == "370692")


def normalize_payload(conn, payload) -> list[dict]:
	"""Normalize canonical snapshots only. Unknown/group/quantity cases stop safely.

	Beds24's booking schema has no currency: use the currency explicitly
	verified during property preflight, and require Kamra's currency to match.
	"""
	property_id = _positive_id(conn.external_property_id)
	mappings = frappe.get_all("Channel Room Mapping", filters={"connection": conn.name},
		fields=["external_room_id", "room_type"])
	if conn.get("inventory_scope") == "Explicit Daily Rooms":
		from kamra.channel_room_pool import selected_types
		selected = selected_types(conn)
		if not selected:
			raise NeedsReview("daily_allocation_missing")
		mappings = [m for m in mappings if m.room_type in selected]
		by_room, by_type = {}, {}
		for mapping in mappings:
			rid = str(_positive_id(mapping.external_room_id))
			if (by_room.setdefault(rid, mapping.room_type) != mapping.room_type
				or by_type.setdefault(mapping.room_type, rid) != rid):
				raise NeedsReview("ambiguous_daily_allocation")
	mapped = {str(m.external_room_id) for m in mappings}
	currency = (conn.get("beds24_currency") or "").upper()
	local_currency = frappe.db.get_value("Property", conn.property, "currency")
	if not currency or currency != local_currency:
		raise NeedsReview("currency_not_verified")
	events = []
	for row in _rows(payload):
		bid = _positive_id(row.get("id"))
		if _positive_id(row.get("propertyId")) != property_id:
			raise NeedsReview("property_mismatch")
		rid = str(_positive_id(row.get("roomId")))
		if rid not in mapped:
			raise NeedsReview("unmapped_room")
		status = row.get("status")
		if status not in STATUSES:
			raise NeedsReview("unknown_status")
		if status == "black":
			raise NeedsReview("black_booking_requires_room_block_review")
		qty = row.get("roomQty", 1)
		if not isinstance(qty, int) or isinstance(qty, bool) or qty != 1 or row.get("masterId") is not None:
			raise NeedsReview("group_or_quantity_requires_review")
		group = row.get("bookingGroup") or {}
		if (not isinstance(group, dict) or group.get("master") is not None
		        or not isinstance(group.get("ids", []), list)
		        or any(_positive_id(i) != bid for i in group.get("ids", []))):
			raise NeedsReview("group_or_quantity_requires_review")
		modified = _datetime(row.get("modifiedTime"))
		ref = f"B24:{property_id}:{bid}"
		event = {"event": "cancel" if status == "cancelled" else "modify",
		         "ota_ref": ref, "booking_id": ref, "room_type_external_id": rid,
		         "channel": row.get("channel") or "OTA", "currency": currency,
		         "external_status": status, "modified_time": _stamp(modified),
		         "beds24_id": bid, "notes": "Imported from Beds24."}
		if status != "cancelled":
			try:
				ci, co = date.fromisoformat(row.get("arrival", "")), date.fromisoformat(row.get("departure", ""))
			except (ValueError, TypeError):
				raise NeedsReview("invalid_dates") from None
			if co <= ci:
				raise NeedsReview("invalid_dates")
			adults, children = row.get("numAdult"), row.get("numChild", 0)
			if (not isinstance(adults, int) or isinstance(adults, bool) or not 1 <= adults <= 99
			        or not isinstance(children, int) or isinstance(children, bool) or not 0 <= children <= 99):
				raise NeedsReview("invalid_occupancy")
			event.update(check_in=str(ci), check_out=str(co), adults=adults, children=children,
			             total=_money(row.get("price")), guest_name=" ".join(
				str(row.get(k) or "").strip() for k in ("firstName", "lastName")).strip(),
			             email=row.get("email") or "", phone=row.get("mobile") or row.get("phone") or "")
			if dev_redaction_enabled(conn):
				event.update(guest_name="Beds24 DEV Guest", email="", phone="")
		events.append(event)
	return events


def _fingerprint(event: dict) -> str:
	return hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":"),
	                                 ensure_ascii=True).encode()).hexdigest()


def _finish(inbox, status: str, detail: str, **values) -> dict:
	frappe.db.set_value(INBOX, inbox.name, dict(status=status, detail=detail, **values),
	                    update_modified=True)
	return {"status": status, "detail": detail}


def _retry(inbox, detail: str = "canonical_read_failed") -> dict:
	attempts = int(inbox.attempts or 0) + 1
	if attempts >= MAX_ATTEMPTS:
		return _finish(inbox, "NeedsReview", "retry_limit", attempts=attempts)
	wait = min(30 * 2 ** (attempts - 1), 1800)
	return _finish(inbox, "Retry", detail, attempts=attempts,
	               next_attempt_at=_stamp(_utcnow() + timedelta(seconds=wait)))


def _allocation_context(conn, event, existing, *, requested=False):
	"""Choose an exact member while the caller owns the property lock."""
	if conn.get("inventory_scope") != "Explicit Daily Rooms" or event["event"] == "cancel":
		return None
	from kamra.channel_room_pool import assign_pool_room, pool_free_rooms
	rows = frappe.get_all("Channel Room Mapping", filters={"connection": conn.name,
		"external_room_id": event["room_type_external_id"]}, fields=["room_type"])
	types = {row.room_type for row in rows}
	if len(types) != 1:
		raise NeedsReview("ambiguous_daily_allocation")
	room_type = next(iter(types))
	prior = frappe.get_doc("Reservation", existing.name) if existing else None
	if prior and (prior.get("channel_allocation_connection") not in (None, "", conn.name)
		or prior.get("channel_allocation_room_type") not in (None, "", room_type)):
		raise NeedsReview("daily_allocation_changed_requires_review")
	context = {"connection": conn.name, "room_type": room_type, "room": None}
	if requested:
		return context
	exclude = existing.name if existing else None
	if prior and prior.room and prior.room in pool_free_rooms(conn, room_type,
		event["check_in"], event["check_out"], exclude_res=exclude):
		context["room"] = prior.room
	else:
		context["room"] = assign_pool_room(conn, room_type, event["check_in"], event["check_out"],
			exclude_res=exclude)
	return context


def _apply_snapshot(conn, state, booking: dict) -> dict:
	from kamra.channel_manager import _apply_event, _locked_live_ota
	from kamra.kamra.doctype.reservation.reservation import InventoryRefused

	event = normalize_payload(conn, booking)[0]
	fingerprint = _fingerprint(event)
	if state.modified_time:
		previous, current = _datetime(state.modified_time), _datetime(event["modified_time"])
		if current < previous:
			return {"detail": "stale_ignored", "reservation": state.reservation,
			        "needs_inventory_review": bool(state.review_required)}
		if current == previous:
			if fingerprint == state.fingerprint:
				return {"detail": "duplicate_ignored", "reservation": state.reservation,
				        "needs_inventory_review": bool(state.review_required)}
			raise NeedsReview("conflicting_revision")
	if state.external_status == "cancelled" and event["event"] != "cancel":
		raise NeedsReview("cancelled_reinstatement_requires_review")
	existing = _locked_live_ota(conn.property, event["ota_ref"])
	from kamra.beds24_tenant import AllocationTargetConflict, assert_allocation_target_exclusive
	try:
		assert_allocation_target_exclusive(conn)
	except AllocationTargetConflict:
		raise NeedsReview("allocation_remote_target_conflict") from None
	if state.reservation and (not existing or existing.name != state.reservation):
		raise NeedsReview("reservation_mapping_changed")
	if existing:
		local_status = existing.status
		if local_status in ("Checked In", "Checked Out", "No Show"):
			raise NeedsReview("stay_in_progress_or_closed")
		if local_status == "Cancelled" and event["event"] != "cancel":
			raise NeedsReview("cancelled_reinstatement_requires_review")
	requested = event["external_status"] in ("request", "inquiry")
	frappe.db.savepoint("beds24_booking_apply")
	try:
		allocation = _allocation_context(conn, event, existing, requested=requested)
		kwargs = {"allocation_context": allocation} if allocation is not None else {}
		result = _apply_event(conn, event, requested_reason="Beds24 request — staff review" if requested else None,
		                      issue_credit_note=False, **kwargs)
		if not requested and event["event"] != "cancel" and result.get("reservation"):
			res = frappe.get_doc("Reservation", result["reservation"])
			if res.status == "Requested":
				before = frappe.flags.kamra_status_transition
				try:
					frappe.flags.kamra_status_transition = True
					res.status = "Confirmed"
					res.save(ignore_permissions=True)
				finally:
					frappe.flags.kamra_status_transition = before
	except InventoryRefused:
		frappe.db.rollback(save_point="beds24_booking_apply")
		allocation = _allocation_context(conn, event, existing, requested=True)
		kwargs = {"allocation_context": allocation} if allocation is not None else {}
		result = _apply_event(conn, event, requested_reason="OTA overbooking — resolve",
		                      issue_credit_note=False, **kwargs)
		result["needs_inventory_review"] = True
	if result.get("result") in ("unmapped_room",):
		raise NeedsReview("unmapped_room")
	reservation = result.get("reservation") or state.reservation
	frappe.db.set_value(STATE, state.name, {
		"modified_time": event["modified_time"], "fingerprint": fingerprint,
		"external_status": event["external_status"], "reservation": reservation,
		"review_required": int(bool(result.get("needs_inventory_review")))}, update_modified=True)
	return {"detail": "inventory_review" if result.get("needs_inventory_review") else result.get("result", "applied"),
	        "reservation": reservation, "needs_inventory_review": bool(result.get("needs_inventory_review"))}


def _read_params(conn, booking_id=None) -> dict:
	params = {"propertyId": [_positive_id(conn.external_property_id)], "status": list(STATUSES),
	          "includeGuests": False, "includeInvoiceItems": False, "includeInfoItems": False,
	          "includeBookingGroup": True}
	if booking_id is not None:
		params["id"] = [_positive_id(booking_id)]
	return params


def _query_deadlock(exc) -> bool:
	kind = getattr(frappe, "QueryDeadlockError", None)
	return isinstance(kind, type) and isinstance(exc, kind)


def _inventory_transaction_abort(exc) -> bool:
	"""Frappe wraps the original driver exception; do not guess from text."""
	if not _query_deadlock(exc):
		return False
	pending, seen = [exc], set()
	while pending:
		value = pending.pop()
		if id(value) in seen:
			continue
		seen.add(id(value))
		if isinstance(value, int) and not isinstance(value, bool) and value in (1020, 1213):
			return True
		if isinstance(value, BaseException):
			pending.extend(value.args)
			if value.__cause__ is not None:
				pending.append(value.__cause__)
		elif isinstance(value, (tuple, list)):
			pending.extend(value)
	return False


def _retry_inventory_transaction(inbox: str, generation) -> dict:
	"""A MariaDB transaction abort destroys savepoints: restart metadata only.

	The caller still owns commit. No provider read or reservation application
	is repeated in the failed transaction or in this recovery transaction.
	"""
	frappe.db.rollback()
	hint = frappe.get_doc(INBOX, inbox)
	conn = frappe.get_doc("Channel Manager Connection", hint.connection)
	_lock_connection(conn)
	row = frappe.get_doc(INBOX, inbox, for_update=True)
	if row.connection != conn.name or row.property != conn.property:
		raise NeedsReview("property_mismatch")
	try:
		current = _connection(row.connection, locked=True)
	except NeedsReview as exc:
		# _connection checks binding authorization before its inactive gate.
		# A later disable must not rewrite another job's terminal outcome.
		if row.status in ("Applied", "NeedsReview"):
			return {"status": row.status, "detail": row.detail}
		return _finish(row, "NeedsReview", str(exc))
	if current.property != row.property:
		raise NeedsReview("property_mismatch")
	# Another job may have finished this same wake-up after our transaction
	# aborted. A late recovery must never downgrade its terminal result.
	if row.status in ("Applied", "NeedsReview"):
		return {"status": row.status, "detail": row.detail}
	if generation is not None and int(row.generation or 0) != generation:
		_enqueue(row.name)
		return {"status": "Pending", "detail": "newer_wakeup"}
	return _retry(row, "inventory_transaction_conflict")


def process_inbox(inbox: str) -> dict:
	"""Run one canonical intake; known whole-transaction aborts become Retry."""
	observed = {}
	try:
		return _process_inbox_once(inbox, observed)
	except Exception as exc:
		if not _inventory_transaction_abort(exc):
			raise
		return _retry_inventory_transaction(inbox, observed.get("generation"))


def _process_inbox_once(inbox: str, observed: dict) -> dict:
	"""One canonical read, then a locked atomic reservation + sync-state update."""
	from kamra.channels.beds24 import Client

	row = frappe.get_doc(INBOX, inbox)
	conn = _connection(row.connection)
	if row.property != conn.property:
		raise NeedsReview("property_mismatch")
	generation = int(row.generation or 0)
	observed["generation"] = generation
	try:
		response = Client(conn, background=True).get_bookings(_read_params(conn, row.booking_id))
		bookings = response.get("data")
		if not isinstance(bookings, list) or len(bookings) != 1:
			raise NeedsReview("canonical_booking_missing")
		booking = bookings[0]
		if _positive_id(booking.get("id")) != _positive_id(row.booking_id):
			raise NeedsReview("booking_mismatch")
	except NeedsReview as exc:
		_lock_connection(conn)
		row.reload()
		if int(row.generation or 0) != generation:
			_enqueue(row.name)
			return {"status": "Pending", "detail": "newer_wakeup"}
		return _finish(row, "NeedsReview", str(exc))
	except Exception as exc:
		if _query_deadlock(exc):
			raise
		_lock_connection(conn)
		row.reload()
		if int(row.generation or 0) != generation:
			_enqueue(row.name)
			return {"status": "Pending", "detail": "newer_wakeup"}
		return _retry(row)
	_lock_connection(conn)
	row.reload()
	try:
		current = _connection(row.connection, locked=True)
	except NeedsReview as exc:
		return _finish(row, "NeedsReview", str(exc))
	if (current.property != conn.property or current.external_property_id != conn.external_property_id
	        or current.get("beds24_currency") != conn.get("beds24_currency")):
		return _finish(row, "NeedsReview", "connection_changed")
	conn = current
	if int(row.generation or 0) != generation:
		_enqueue(row.name)
		return {"status": "Pending", "detail": "newer_wakeup"}
	state = _ensure(STATE, row.name, {"connection": conn.name, "property": conn.property,
	                                 "booking_id": row.booking_id})
	frappe.db.savepoint("beds24_snapshot")
	try:
		out = _apply_snapshot(conn, state, booking)
	except NeedsReview as exc:
		frappe.db.rollback(save_point="beds24_snapshot")
		return _finish(row, "NeedsReview", str(exc))
	except Exception as exc:
		if _query_deadlock(exc):
			raise
		frappe.db.rollback(save_point="beds24_snapshot")
		return _retry(row, "reservation_apply_failed")
	return _finish(row, "NeedsReview" if out.get("needs_inventory_review") else "Applied", out["detail"],
	               next_attempt_at=None, finished_at=_stamp(_utcnow()))


def retry_due() -> None:
	"""Scheduler: pending work, retry waits, and a crashed worker's durable row."""
	fields = ["name", "connection"]
	rows = frappe.get_all(INBOX, filters={"status": "Pending"}, fields=fields,
	                      order_by="queued_at asc", limit_page_length=100)
	rows += frappe.get_all(INBOX, filters={"status": "Retry", "next_attempt_at": ("<=", _stamp(_utcnow()))},
	                       fields=fields, order_by="queued_at asc", limit_page_length=100)
	for row in rows:
		try:
			_connection(row.connection)
		except NeedsReview:
			continue
		_enqueue(row.name)


def _poll_pages(conn, start: datetime, end: datetime, max_pages: int) -> int:
	from kamra.channels.beds24 import Client

	client = Client(conn, background=True)
	params = dict(_read_params(conn), modifiedFrom=_api_time(start), modifiedTo=_api_time(end))
	link, seen, total = None, set(), 0
	for _ in range(max_pages):
		response = client.get_bookings(params if link is None else None, next_page_link=link)
		rows, pages = response.get("data"), response.get("pages")
		if not isinstance(rows, list) or not isinstance(pages, dict):
			raise NeedsReview("invalid_poll_response")
		ids = []
		for booking in rows:
			if _positive_id(booking.get("propertyId")) != _positive_id(conn.external_property_id):
				raise NeedsReview("property_mismatch")
			ids.append(_positive_id(booking.get("id")))
		# IDs are durable before the next request. Failure on any later page
		# does not advance the watermark; this same window is safe to replay.
		for offset in range(0, len(ids), MAX_IDS):
			total += queue_ids(conn, ids[offset:offset + MAX_IDS], source="Polling")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- background poller durably accepts IDs before requesting another page
		if pages.get("nextPageExists") is False:
			return total
		link = pages.get("nextPageLink")
		if not pages.get("nextPageExists") or not isinstance(link, str) or not link or link in seen:
			raise NeedsReview("invalid_pagination")
		seen.add(link)
		# Client validates official HTTPS origin, path and credential-free URL.
	raise NeedsReview("pagination_limit")


def poll_bookings(connection: str, *, max_pages: int = MAX_PAGES) -> dict:
	"""Repair from an explicit UTC bootstrap, overlapping a bounded closed window."""
	if isinstance(max_pages, bool) or not isinstance(max_pages, int) or not 1 <= max_pages <= MAX_PAGES:
		raise NeedsReview("invalid_page_limit")
	conn = _connection(connection)
	_lock_connection(conn)
	name, now, owner = _key(conn.name), _utcnow(), uuid4().hex
	state = _ensure(POLL, name, {"connection": conn.name, "property": conn.property})
	if state.lease_until and _datetime(state.lease_until) > now:
		return {"status": "busy"}
	start_value = state.watermark or conn.get("beds24_poll_start")
	if not start_value:
		return {"status": "needs_configuration", "detail": "explicit_poll_start_required"}
	start = _datetime(start_value)
	if state.watermark:
		start -= timedelta(seconds=POLL_OVERLAP_SECONDS)
	end = min(now - timedelta(seconds=5), start + timedelta(days=1))
	if end <= start:
		return {"status": "not_due"}
	frappe.db.set_value(POLL, name, {"lease_owner": owner, "lease_until": _stamp(now + timedelta(minutes=15)),
	                               "last_status": "Polling"}, update_modified=True)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- background poll claim is visible before network I/O
	try:
		count = _poll_pages(conn, start, end, max_pages)
	except Exception as exc:
		# Never persist a provider URL, raw response or exception text.
		detail = str(exc) if isinstance(exc, NeedsReview) else "poll_read_failed"
		count = None
	_lock_connection(conn)
	state.reload()
	if state.lease_owner != owner:
		return {"status": "superseded"}
	values = {"lease_owner": None, "lease_until": None, "last_poll": _stamp(_utcnow())}
	if count is None:
		values["last_status"] = detail
	else:
		values.update(watermark=_stamp(end), last_status="OK")
	frappe.db.set_value(POLL, name, values, update_modified=True)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- poll watermark advances only after all IDs in the complete window are durable
	return {"status": "retry" if count is None else "ok", "queued": count}


def poll_all() -> None:
	"""Scheduler entry: each connection's poll worker owns its own lease."""
	for name in frappe.get_all("Channel Manager Connection", filters={
		"provider": "Beds24", "active": 1, "beds24_inbound_enabled": 1}, pluck="name"):
		frappe.enqueue("kamra.beds24_bookings.poll_bookings", connection=name, queue="long",
		               job_id=f"beds24-poll:{name}", deduplicate=True, enqueue_after_commit=True)
