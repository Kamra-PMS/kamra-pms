"""Write-only credentials and allowlisted property integration settings."""

import json

import frappe

from kamra.authz import ADMIN, assert_property_access, require_roles
from kamra.ttlock import CONNECTION, STATE, TERMINAL, _assert_service_user, _property, _schedule
from kamra.ttlock_cloud import REGIONS
from kamra.ttlock_policy import PinDenied, identity


def _admin(property):
	# Also called from document validation to close generic REST/Desk writes.
	if frappe.session.user != "Administrator" and not (set(ADMIN) & set(frappe.get_roles())):
		frappe.throw("Only a hotel or IT administrator may configure TTLock.", frappe.PermissionError)
	assert_property_access(property)
	return _property(property)


def validate(doc, method=None):
	prop = _admin(doc.property)
	if doc.company != prop.company or doc.region not in REGIONS or not doc.account_ref:
		frappe.throw("Bind the connection to the property's company and a confirmed EU TTLock account.")
	old = doc.get_doc_before_save()
	if old and any(old.get(k) != doc.get(k) for k in ("property", "company", "region", "account_ref")):
		frappe.throw(
			"TTLock account and property binding cannot be changed. Create a separately reviewed connection."
		)
	seen_rooms, seen_locks = set(), set()
	for row in doc.mappings:
		if (
			row.room in seen_rooms
			or str(row.lock_id) in seen_locks
			or not str(row.lock_id).isdecimal()
			or int(row.lock_id) <= 0
			or frappe.db.get_value("Room", row.room, "property") != doc.property
		):
			frappe.throw("Every mapped room must belong to this property with one unique positive lock ID.")
		seen_rooms.add(row.room)
		seen_locks.add(str(row.lock_id))
		row.lock_binding = identity(doc.region, str(int(row.lock_id)))
		# Globally unique lock binding for this region, including other companies.
		if frappe.db.sql(
			"""SELECT m.name FROM `tabTTLock Room Mapping` m
			JOIN `tabTTLock Connection` c ON c.name=m.parent
			WHERE c.region=%s AND m.lock_id=%s AND c.name!=%s LIMIT 1""",
			(doc.region, str(row.lock_id), doc.name),
		):
			frappe.throw("This lock is already bound to another connection.")
	if old and frappe.db.exists(STATE, {"connection": doc.name, "status": ["not in", TERMINAL]}):
		before = [(r.room, str(r.lock_id), r.verified) for r in old.mappings]
		after = [(r.room, str(r.lock_id), r.verified) for r in doc.mappings]
		if before != after or old.service_user != doc.service_user:
			frappe.throw(
				"Resolve outstanding guest credentials before changing mappings or service identity."
			)
	if doc.enabled:
		if not str(doc.token_expires_ms or "").isdecimal():
			frappe.throw("Set the access-token expiry in epoch milliseconds.")
		if not doc.mappings or not all(r.verified for r in doc.mappings):
			frappe.throw(
				"Confirm each test lock's ownership, PIN capability, clock and online gateway/Wi-Fi first."
			)
		try:
			_assert_service_user(doc, doc.service_user)
		except PinDenied:
			frappe.throw("Bind an enabled service account scoped to guest.pin_delivery and this property.")


@frappe.whitelist()
@require_roles(*ADMIN)
def get_settings(property: str):
	"""Read metadata and status only; no PINs, credentials or guest proof."""
	prop = _admin(property)
	name = frappe.db.get_value(CONNECTION, {"property": property}, "name")
	doc = frappe.get_doc(CONNECTION, name) if name else None
	auth_fields = (
		{
			row[0]
			for row in frappe.db.sql(
				"""SELECT fieldname FROM `__Auth`
			WHERE doctype=%s AND name=%s AND fieldname IN ('client_id', 'client_secret', 'access_token', 'refresh_token') AND encrypted=1""",
				(CONNECTION, name),
			)
		}
		if name
		else set()
	)
	return {
		"company": prop.company,
		"property": property,
		"enabled": bool(doc and doc.enabled),
		"region": doc.region if doc else "EU",
		"connection_exists": bool(doc),
		"account_ref": doc.account_ref if doc else "",
		"service_user": doc.service_user if doc else "",
		"token_expires_ms": str(doc.token_expires_ms or "") if doc else "",
		"mappings": [
			{"room": r.room, "lock_id": r.lock_id, "verified": bool(r.verified)} for r in doc.mappings
		]
		if doc
		else [],
		"rooms": frappe.get_all(
			"Room", filters={"property": property}, fields=["name", "room_number"], order_by="room_number"
		),
		"site_enabled": frappe.conf.get("kamra_ttlock_live_enabled") in (True, 1),
		"guest_bridge_installed": len(frappe.get_hooks("kamra_guest_pin_bridge") or []) == 1,
		"credentials_configured": "access_token" in auth_fields,
		"configured_fields": {
			"client_id": "client_id" in auth_fields,
			"client_secret": "client_secret" in auth_fields,
			"access_token": "access_token" in auth_fields,
			"refresh_token": "refresh_token" in auth_fields,
		},
		"states": frappe.get_all(
			STATE,
			filters={"property": property},
			fields=["reservation", "room", "status", "delivery_status"],
			order_by="modified desc",
			limit_page_length=50,
		),
	}


@frappe.whitelist(methods=["POST"])
@require_roles(*ADMIN)
def save_settings(property: str, settings):
	"""Stage scoped settings. Blank secrets keep existing Password values."""
	# Remove nested credentials from framework form diagnostics before validation.
	if getattr(frappe.local, "form_dict", None) is not None:
		frappe.local.form_dict["settings"] = "[redacted]"
	data = None
	try:
		data = json.loads(settings) if isinstance(settings, str) else settings
		return _save(property, data)
	except Exception:
		pass
	finally:
		if isinstance(data, dict):
			data.pop("client_id", None)
			data.pop("client_secret", None)
			data.pop("access_token", None)
			data.pop("refresh_token", None)
		settings = None
	# No chained exception/local credential diagnostics cross the API boundary.
	frappe.throw("TTLock settings could not be saved. Check scope, mappings and outstanding credentials.")


def _save(property, data):
	prop = _admin(property)
	allowed = {
		"enabled",
		"account_ref",
		"region",
		"service_user",
		"token_expires_ms",
		"mappings",
		"client_id",
		"client_secret",
		"access_token",
		"refresh_token",
	}
	if not isinstance(data, dict) or set(data) - allowed:
		frappe.throw("Unsupported TTLock setting.")
	# Serialize settings for this property before creating its unique connection.
	frappe.db.sql("SELECT name FROM `tabProperty` WHERE name=%s FOR UPDATE", (property,))
	name = frappe.db.get_value(CONNECTION, {"property": property}, "name")
	doc = (
		frappe.get_doc(CONNECTION, name)
		if name
		else frappe.get_doc(
			{"doctype": CONNECTION, "property": property, "company": prop.company, "region": data.get("region") or "EU"}
		)
	)
	if name and "region" in data and data["region"] != doc.region:
		frappe.throw("TTLock account and property binding cannot be changed. Create a separately reviewed connection.")
	for key in ("enabled", "account_ref", "service_user", "token_expires_ms"):
		if key in data:
			doc.set(key, data[key])
	if "mappings" in data:
		if not isinstance(data["mappings"], list) or len(data["mappings"]) > 500:
			frappe.throw("Invalid room mappings.")
		doc.set(
			"mappings", [{k: r.get(k) for k in ("room", "lock_id", "verified")} for r in data["mappings"]]
		)
	for key in ("client_id", "client_secret", "access_token", "refresh_token"):
		if data.get(key):
			doc.set(key, data[key])
	doc.save(ignore_permissions=True)
	from kamra.settings import save_settings as save_property_settings

	save_property_settings(
		property, "front-desk", {"door_lock_adapter": "ttlock" if doc.enabled else "manual"}
	)
	# Disabling stops new access and queues removal of already issued credentials.
	if not doc.enabled:
		for reservation in frappe.get_all(
			STATE,
			filters={"property": property, "status": ["not in", TERMINAL]},
			pluck="reservation",
			distinct=True,
		):
			_schedule(reservation)
	return {"saved": True}
