"""Opt-in Beds24 room allocation configuration; never calls a provider.

Legacy connections retain their existing full Room Type contract. Configuration
is deliberately frozen after booking history or an unresolved delivery exists.
"""
from __future__ import annotations

import hashlib
import json

import frappe

from kamra.authz import require_it_admin, require_perm

LEGACY = "Legacy Room Type"
EXPLICIT = "Explicit Daily Rooms"
CONNECTION = "Channel Manager Connection"
CHILD = "Channel Daily Room Allocation"


def _get(doc, field, default=None):
	value = doc.get(field) if hasattr(doc, "get") else getattr(doc, field, None)
	return default if value is None else value


def scope(doc):
	return _get(doc, "inventory_scope") or LEGACY


def _rows(doc):
	return [{"room_type": _get(row, "room_type"), "room": _get(row, "room")}
	        for row in (_get(doc, "daily_room_allocations", []) or [])]


def _signature(doc):
	rows = [(r["room_type"] or "", r["room"] or "") for r in _rows(doc)]
	return scope(doc), tuple(sorted(rows))


def _revision(doc):
	payload = [str(_get(doc, "modified") or ""), _signature(doc)]
	return hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()


def _refuse(message):
	frappe.throw(message, frappe.ValidationError)


def _lock(conn):
	# Same first lock as reservation/block/lease admission.
	if not frappe.db.get_value("Property", conn.property, "name", for_update=True):
		_refuse("The allocation Property does not exist.")
	if conn.get("name") and not conn.is_new():
		frappe.db.get_value(CONNECTION, conn.name, "name", for_update=True)


def blocked_reasons(conn):
	reasons = []
	if conn.get("active") or conn.get("beds24_inbound_enabled"):
		reasons.append("Turn off this connection and booking import before editing allocation.")
	name = conn.get("name")
	if not name or conn.is_new():
		return reasons
	if frappe.db.get_value("Channel ARI Outbox", {
		"connection": name, "status": ["in", ["Pending", "Sending", "Failed"]]}, "name", for_update=True):
		reasons.append("Resolve pending, sending or failed ARI deliveries before editing allocation.")
	if frappe.db.get_value("Beds24 Booking Inbox", {"connection": name,
		"status": ["in", ["Pending", "Retry", "NeedsReview"]]}, "name", for_update=True):
		reasons.append("Resolve queued or uncertain booking imports before editing allocation.")
	if frappe.db.get_value("Channel ARI State", {"connection": name}, "name", for_update=True) or frappe.db.get_value(
		"Channel ARI Outbox", {"connection": name, "status": "Sent"}, "name", for_update=True):
		reasons.append("This allocation has published calendar history; retain it until a separately verified remote retirement.")
	if frappe.db.get_value("Beds24 Booking State", {"connection": name}, "name", for_update=True) or frappe.db.get_value(
		"Reservation", {"channel_allocation_connection": name}, "name", for_update=True):
		reasons.append("This allocation has booking history; retain its membership and provenance.")
	return reasons


def validate_connection_config(doc, method=None):
	"""Controller guard includes generic REST/Desk writes and child injection."""
	mode = scope(doc)
	if mode not in (LEGACY, EXPLICIT):
		_refuse("Select a supported channel inventory scope.")
	old = doc.get_doc_before_save() if not doc.is_new() else None
	changed = _signature(doc) != (_signature(old) if old else (LEGACY, ()))
	from kamra.beds24_tenant import sync_allocation_target_key
	sync_allocation_target_key(doc)
	if doc.get("provider") == "Beds24":
		_lock(doc)
		from kamra.beds24_tenant import assert_allocation_target_exclusive
		assert_allocation_target_exclusive(doc)
	if not changed and mode == LEGACY:
		return
	if doc.provider != "Beds24":
		_refuse("Explicit daily allocation is supported only for Beds24.")
	from kamra.beds24_tenant import validate_connection
	validate_connection(doc)
	_lock(doc)
	if changed:
		for row in (old, doc):
			if row:
				reasons = blocked_reasons(row)
				if reasons:
					_refuse(" ".join(reasons))
		from kamra.beds24_tenant import assert_connection_scope
		if old:
			assert_connection_scope(old)
	if mode == LEGACY:
		if _rows(doc):
			_refuse("Legacy Room Type mode cannot contain explicit room allocations.")
	else:
		from kamra.channel_room_pool import validate_connection_pool
		validate_connection_pool(doc)
	if changed:
		# No remote calls or implicit activation. The operator must recheck the
		# new static contract and actual subtraction before availability is sent.
		doc.beds24_inventory_verified = 0


def guard_connection_delete(doc, method=None):
	_lock(doc)
	current = frappe.get_doc(CONNECTION, doc.name, for_update=True)
	if scope(current) == EXPLICIT:
		reasons = blocked_reasons(current)
		if reasons:
			_refuse(" ".join(reasons))


def guard_mapping_change(doc, method=None):
	"""A mapping edit cannot bypass allocation identity or the stopped queue."""
	names = {doc.get("connection")}
	if not doc.is_new():
		names.add(frappe.db.get_value("Channel Room Mapping", doc.name, "connection"))
	for name in sorted(names - {None, ""}):
		conn = frappe.get_doc(CONNECTION, name)
		_lock(conn)
		conn = frappe.get_doc(CONNECTION, name, for_update=True)
		if scope(conn) != EXPLICIT:
			continue
		from kamra.beds24_tenant import assert_connection_scope
		assert_connection_scope(conn)
		reasons = blocked_reasons(conn)
		if reasons:
			_refuse(" ".join(reasons))
		# Existing unallocated mappings may remain as dormant master data.
		# A selected type/remote room pair must be one-to-one; rate aliases share it.
		if method != "on_trash" and name == doc.connection:
			others = frappe.db.sql("SELECT room_type, external_room_id FROM `tabChannel Room Mapping` WHERE connection=%s AND name!=%s FOR UPDATE", (name, doc.name or ""), as_dict=True)
			for row in others:
				if (row.room_type == doc.room_type) != (
					str(row.external_room_id) == str(doc.external_room_id)):
					_refuse("Each explicit room pool must map to exactly one Beds24 room ID.")
		frappe.db.set_value(CONNECTION, name, "beds24_inventory_verified", 0)


def guard_inventory_structure(doc, method=None):
	"""Initial opt-in supports individual inventory and zero overbooking only."""
	prop = doc.name if doc.doctype == "Property" else doc.get("property")
	if not prop:
		return
	frappe.db.get_value("Property", prop, "name", for_update=True)
	if not frappe.db.sql("SELECT name FROM `tabChannel Manager Connection` WHERE property=%s AND inventory_scope=%s FOR UPDATE", (prop, EXPLICIT)):
		return
	if doc.doctype in ("Property", "Room Type") and float(doc.get("overbooking_pct") or 0) != 0:
		_refuse("Explicit daily room allocation requires zero overbooking.")
	if doc.doctype == "Room Type" and doc.get("room_category") == "Villa":
		_refuse("Villa inventory is not supported with explicit daily allocation.")
	if doc.doctype == "Sellable Unit" and doc.get("is_active") and doc.get("unit_kind") != "individual":
		_refuse("Composite or whole-property inventory is not supported with explicit daily allocation.")
	if doc.doctype == "Sellable Unit" and doc.get("is_active"):
		links = doc.get("physical_rooms") or []
		if len(links) != 1 or not _get(links[0], "room"):
			_refuse("An allocated property's individual unit must contain exactly one physical Room.")
		room = frappe.db.get_value("Room", _get(links[0], "room"),
			["property", "room_type"], as_dict=True, for_update=True)
		if not room or room.get("property") != prop or room.get("room_type") != doc.get("room_type"):
			_refuse("The individual unit's Room must match its Property and Room Type.")
	if doc.doctype == "Group Booking" and doc.get("status") == "Confirmed":
		_refuse("Confirmed group blocks are not supported with explicit daily allocation.")


def _read(connection):
	from kamra.beds24_tenant import assert_connection_scope
	conn = frappe.get_doc(CONNECTION, connection)
	assert_connection_scope(conn)
	if conn.provider != "Beds24":
		_refuse("Select a Beds24 connection.")
	return conn


def _view(conn):
	reasons = blocked_reasons(conn)
	candidates = []
	for row in frappe.get_all("Room", filters={"property": conn.property},
		fields=["name", "room_number", "room_type", "rental_mode"], order_by="room_number"):
		eligible = row.rental_mode == "Daily"
		candidates.append(dict(row, eligible=eligible,
			reason="" if eligible else "Explicit Daily classification is required."))
	return {"connection": conn.name, "property": conn.property, "scope": scope(conn),
		"revision": _revision(conn), "can_manage": True, "editable": not reasons,
		"blocked_reasons": reasons, "candidates": candidates, "allocations": _rows(conn)}


@frappe.whitelist()
@require_perm(CONNECTION, "configure")
@require_it_admin
def get_config(connection: str):
	conn = _read(connection)
	_lock(conn)
	conn = frappe.get_doc(CONNECTION, connection, for_update=True)
	from kamra.beds24_tenant import assert_connection_scope
	assert_connection_scope(conn)
	return _view(conn)


@frappe.whitelist(methods=["POST"])
@require_perm(CONNECTION, "configure")
@require_it_admin
def save_config(connection: str, scope: str, allocations, expected_revision: str):
	conn = _read(connection)
	_lock(conn)
	conn = frappe.get_doc(CONNECTION, connection, for_update=True)
	from kamra.beds24_tenant import assert_connection_scope
	assert_connection_scope(conn)
	if _revision(conn) != expected_revision:
		_refuse("The allocation changed. Reload before saving.")
	rows = frappe.parse_json(allocations) if isinstance(allocations, str) else allocations
	if not isinstance(rows, list) or len(rows) > 500:
		_refuse("Supply at most 500 explicit room allocation rows.")
	clean = []
	for row in rows:
		if not isinstance(row, dict) or set(row) - {"room_type", "room"}:
			_refuse("Allocation rows accept only room_type and room.")
		if not all(isinstance(row.get(key), str) and row[key].strip() for key in ("room_type", "room")):
			_refuse("Each allocation requires a Room Type and Room ID.")
		clean.append({key: row[key].strip() for key in ("room_type", "room")})
	conn.inventory_scope = scope
	conn.set("daily_room_allocations", clean)
	conn.save()
	return _view(conn)


class ExplicitDailyInventoryLockMixin:
	"""Serialize the first opt-in boundary as well as already allocated properties.

	A nonlocking "does an allocation exist?" check can race the first save.
	All supported inventory writers therefore lock old/new Properties before
	Frappe locks their documents. Legacy stock calculations remain unchanged.
	"""
	def _save(self, *args, **kwargs):
		from kamra.inventory_lock import lock_before_save
		lock_before_save(self)
		return super()._save(*args, **kwargs)

	def insert(self, *args, **kwargs):
		from kamra.inventory_lock import lock_before_save
		lock_before_save(self)
		return super().insert(*args, **kwargs)


def guard_pool_identity(doc, *args, **kwargs):
	"""A rename/merge or identity mutation cannot rewrite an allocated pool."""
	if doc.doctype == CONNECTION:
		if scope(doc) == EXPLICIT:
			_refuse("An explicit allocation connection cannot be renamed or merged.")
		return
	if doc.doctype != "Room Type":
		return
	frappe.db.get_value("Property", doc.property, "name", for_update=True)
	rows = frappe.db.sql("""SELECT a.name FROM `tabChannel Daily Room Allocation` a
		WHERE a.room_type=%s AND a.parenttype='Channel Manager Connection'
		AND a.parentfield='daily_room_allocations' FOR UPDATE""", (doc.name,))
	if rows:
		_refuse("A Room Type used by a daily allocation cannot be renamed, deleted or reassigned.")


def guard_room_type_update(doc, method=None):
	if doc.is_new():
		return
	old = doc.get_doc_before_save()
	if old and (old.property != doc.property or (not old.get("disabled") and doc.get("disabled"))):
		guard_pool_identity(doc)
