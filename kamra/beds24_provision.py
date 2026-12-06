"""Provision Beds24 room types and the inbound webhook from Kamra.

One connection, one Beds24 property. Only Room Types with physical rooms are
provisioned, qty is the physical room count, and nothing is deleted on Beds24.
Stale Kamra mappings for empty Room Types are removed only when their Beds24
room is absent from the property.

Daily price 1 is always set to Kamra's base occupancy (``upToPerson``) so ARI
preflight matches the rate Kamra publishes. Capacity (``maxPeople``) stays the
room's maximum guests and is independent of that price basis.
"""

import secrets

import frappe
from frappe.utils.password import set_encrypted_password

from kamra.authz import require_it_admin, require_perm
from kamra.channels import beds24

ROOM_TYPE_FIELDS = [
	"name", "room_type_name", "base_occupancy",
	"max_total_occupants", "adults_capacity", "children_capacity",
]
WEBHOOK_PATH = "/api/method/kamra.beds24_bookings.webhook"


ROOM_TYPE_CODES = {1: "single", 2: "double", 3: "triple", 4: "quadruple"}


def _capacity(room_type) -> int:
	return int(room_type.get("max_total_occupants") or 0) or (
		int(room_type.get("adults_capacity") or 0) + int(room_type.get("children_capacity") or 0))


def _base_occupancy(room_type) -> int:
	base = int(room_type.get("base_occupancy") or 2)
	capacity = _capacity(room_type)
	if base < 1:
		frappe.throw(f"{room_type.name}: base occupancy must be at least 1.")
	if capacity and base > capacity:
		frappe.throw(
			f"{room_type.name}: base occupancy ({base}) cannot exceed capacity ({capacity}).")
	return base


def _price_for(base: int) -> dict:
	"""Beds24 daily price basis for Kamra's included occupancy."""
	return {"type": "upToPerson", "upToPersonValue": base}


def _webhook_base() -> str:
	base = frappe.conf.get("kamra_beds24_webhook_base_url")
	if not base or not str(base).startswith("https://"):
		frappe.throw("Set kamra_beds24_webhook_base_url (https) in site config before provisioning Beds24.")
	return str(base).rstrip("/")


def _load(connection: str):
	from kamra.beds24_tenant import assert_connection_scope
	conn = frappe.get_doc("Channel Manager Connection", connection)
	assert_connection_scope(conn)
	if conn.provider != "Beds24":
		frappe.throw("Select a Beds24 connection.")
	return conn


def _plan(conn, client, prop):
	remote = {int(room["id"]): room for room in prop["roomTypes"]}
	by_name = {}
	for room in prop["roomTypes"]:
		by_name.setdefault(room.get("name"), []).append(room)
	mappings = {row.room_type: row for row in frappe.get_all("Channel Room Mapping",
		filters={"connection": conn.name}, fields=["name", "room_type", "external_room_id"])}
	actions, skipped, stale = [], [], []
	for room_type in frappe.get_all("Room Type", filters={"property": conn.property}, fields=ROOM_TYPE_FIELDS):
		qty = frappe.db.count("Room", {"property": conn.property, "room_type": room_type.name})
		mapping = mappings.get(room_type.name)
		remote_id = int(mapping.external_room_id) if mapping and str(mapping.external_room_id or "").isdigit() else None
		if qty < 1:
			skipped.append(room_type.name)
			if mapping and remote_id not in remote:
				stale.append(mapping.name)
			continue
		capacity = _capacity(room_type)
		base = _base_occupancy(room_type)
		fields = {"qty": qty, "maxPeople": capacity}
		name = (room_type.room_type_name or room_type.name)[:50]
		if remote_id not in remote:
			matches = by_name.get(name, [])
			if len(matches) > 1:
				frappe.throw(f"Beds24 has several room types named {name}; rename them before provisioning.")
			if matches:
				remote_id = int(matches[0]["id"])
		if remote_id in remote:
			actions.append({"room_type": room_type.name, "action": "update", "remote_id": remote_id,
				"base_occupancy": base,
				"payload": {"id": remote_id, **fields}})
		else:
			actions.append({"room_type": room_type.name, "action": "create",
				"base_occupancy": base,
				"payload": {"name": name, "roomType": ROOM_TYPE_CODES.get(capacity, "apartment"), **fields}})
	return {"property_id": str(client.property_id), "actions": actions, "skipped": skipped, "stale_mappings": stale}


@frappe.whitelist()
@require_perm("Channel Manager Connection", "configure")
@require_it_admin
def plan(connection: str) -> dict:
	"""Read-only: what would be created or resized on Beds24."""
	conn = _load(connection)
	client = beds24.Client(conn)
	return _plan(conn, client, client.get_property())


def _webhook_secret(conn) -> str:
	existing = conn.get_password("webhook_secret", raise_exception=False)
	if existing:
		return existing
	secret = secrets.token_urlsafe(32)
	set_encrypted_password("Channel Manager Connection", conn.name, secret, "webhook_secret")
	return secret


@frappe.whitelist(methods=["POST"])
@require_perm("Channel Manager Connection", "configure")
@require_it_admin
def apply(connection: str) -> dict:
	"""Create or resize Beds24 room types, set the webhook, align price basis, refresh mappings."""
	conn = _load(connection)
	client = beds24.Client(conn)
	planned = _plan(conn, client, client.get_property())
	if not planned["actions"]:
		frappe.throw("No Room Type has physical rooms to provision.")
	base = _webhook_base()
	secret = _webhook_secret(conn)
	client.update_property({
		"id": client.property_id,
		"roomTypes": [action["payload"] for action in planned["actions"]],
		"webhooks": {"version": "one", "url": f"{base}{WEBHOOK_PATH}?connection={conn.name}",
			"customHeader": f"X-Webhook-Secret: {secret}"},
	})
	try:
		prop = client.get_property()
		by_id = {int(room["id"]): room for room in prop["roomTypes"]}
		by_name = {}
		for room in prop["roomTypes"]:
			by_name.setdefault(room.get("name"), []).append(room)
		linked = []
		price_rooms = []
		for action in planned["actions"]:
			if action["action"] == "update":
				room = by_id.get(action["remote_id"])
			else:
				matches = by_name.get(action["payload"]["name"], [])
				room = matches[0] if len(matches) == 1 else None
			if not room:
				raise ValueError("unmatched room type")
			remote_id = int(room["id"])
			rate = next((f"{room['id']}:price{rule['id']}" for rule in room.get("priceRules") or []
				if rule.get("id") == 1), None)
			linked.append((action["room_type"], str(remote_id), rate))
			price_rooms.append({
				"id": remote_id,
				"qty": room["qty"],
				"priceRules": [{"id": 1, "priceFor": _price_for(action["base_occupancy"])}],
			})
		if price_rooms:
			client.update_property({"id": client.property_id, "roomTypes": price_rooms})
		for room_type, remote_id, rate in linked:
			row = {"external_room_id": remote_id, "external_rate_id": rate}
			existing = frappe.db.get_value("Channel Room Mapping", {"connection": conn.name, "room_type": room_type}, "name")
			if existing:
				frappe.db.set_value("Channel Room Mapping", existing, row)
			else:
				frappe.get_doc({"doctype": "Channel Room Mapping", "connection": conn.name,
					"room_type": room_type, **row}).insert(ignore_permissions=True)
		for name in planned["stale_mappings"]:
			frappe.delete_doc("Channel Room Mapping", name, ignore_permissions=True)
	except Exception:
		frappe.db.rollback()
		frappe.throw("Beds24 was updated but Kamra mappings did not finish. Run provisioning again; it is safe to retry.")
	return {"property_id": str(client.property_id), "linked": [
		{"room_type": room_type, "external_room_id": remote_id, "external_rate_id": rate}
		for room_type, remote_id, rate in linked],
		"skipped": planned["skipped"], "removed_mappings": planned["stale_mappings"]}
