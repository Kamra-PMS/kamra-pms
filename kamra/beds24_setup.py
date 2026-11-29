"""Permission-scoped setup checks; only GET requests are sent to Beds24."""

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe

from kamra.authz import require_it_admin, require_perm


CREDENTIAL_FIELDS = ("beds24_refresh_token", "api_key", "webhook_secret")


@frappe.whitelist()
@require_perm("Channel Manager Connection", "configure")
@require_it_admin
def credential_status(connection: str) -> dict:
	"""Report only whether each Beds24 secret is saved. Values never leave the server."""
	from kamra.beds24_tenant import assert_connection_scope

	conn = frappe.get_doc("Channel Manager Connection", connection)
	assert_connection_scope(conn)
	if conn.provider != "Beds24":
		frappe.throw("Select a Beds24 connection.")
	return {field: bool(conn.get_password(field, raise_exception=False)) for field in CREDENTIAL_FIELDS}


@frappe.whitelist(methods=["POST"])
@require_perm("Channel Manager Connection", "configure")
@require_it_admin
def preflight(connection: str) -> dict:
	"""Check the saved binding and persist only verified currency metadata.

	Credentials never leave Password storage. The API does not expose the
	property time zone, so it is always described as manually confirmed.
	This method cannot enable synchronization or change a Beds24 setting.
	"""
	from kamra.beds24_tenant import assert_connection_scope
	from kamra.channels import beds24

	conn = frappe.get_doc("Channel Manager Connection", connection)
	assert_connection_scope(conn)
	if conn.provider != "Beds24":
		frappe.throw("Select a Beds24 connection.")
	warnings = []
	try:
		verified = beds24.bootstrap_property(conn)
		prop = beds24.Client(conn).get_property()
		zone = conn.get("beds24_timezone")
		if zone:
			try:
				ZoneInfo(zone)
			except (ValueError, ZoneInfoNotFoundError):
				frappe.throw("Enter a valid confirmed Beds24 time zone.")
			if zone != verified["timezone"]:
				frappe.throw("The confirmed Beds24 and Kamra time zones differ.")
		else:
			warnings.append("Confirm the Beds24 time zone manually before enabling synchronization.")
		explicit = conn.get("inventory_scope") == "Explicit Daily Rooms"
		mappings = frappe.get_all("Channel Room Mapping", filters={"connection": conn.name},
		                         fields=["external_room_id", "room_type"] if explicit else ["external_room_id"])
		if explicit:
			from kamra.channel_room_pool import selected_types
			selected = selected_types(conn)
			mappings = [row for row in mappings if row.room_type in selected]
		mapped = len({str(row.external_room_id) for row in mappings})
		if explicit:
			warnings.append(f"Explicit Daily Rooms: {mapped} mapped room(s) are eligible out of "
				f"{len(prop['roomTypes'])} remote room type(s). Unallocated room types are excluded "
				"from booking import and publishing.")
		conn.beds24_currency = verified["currency"]
		if mapped and zone:
			beds24.preflight(conn)
		else:
			warnings.append("Import and review room and daily price mappings before publishing.")
		if not conn.get("beds24_inventory_verified"):
			warnings.append("Availability publishing is off until the inventory contract is verified.")
		frappe.db.set_value("Channel Manager Connection", conn.name,
		                    "beds24_currency", verified["currency"], update_modified=False)
	except beds24.Beds24Error as exc:
		# The adapter exposes only constant/sanitized errors, never a raw
		# HTTP response, credential, request header or generated curl.
		frappe.throw(str(exc), frappe.ValidationError)
	return {"property_id": verified["property_id"], "property_name": prop["name"],
	        "currency": verified["currency"], "timezone": zone or verified["timezone"] or "Unconfirmed",
	        "mapped_rooms": mapped, "room_count": len(prop["roomTypes"]), "read_only": True,
	        "warnings": warnings}
