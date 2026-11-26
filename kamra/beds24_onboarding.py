"""Permission-scoped, mock-only Agoda/Booking.com onboarding.

No persistence, SMTP, provider HTTP calls, token reads or background jobs.
The only recipient is the reserved .invalid address in the pure builder.
"""

from __future__ import annotations

import hmac
import re

import frappe

from kamra.authz import assert_property_access, require_perm
from kamra.beds24_tenant import assert_connection_scope
from kamra.channels.beds24_onboarding import (
	OnboardingValidationError,
	build_preview,
	positive_id,
	text,
)


def _context(connection: str) -> dict:
	if frappe.session.user == "Guest":
		frappe.throw("Sign in to prepare a mock onboarding request.", frappe.PermissionError)
	connection = text(connection, "Saved connection", 140)
	# Select only safe connection fields. Never read a Password field or instantiate
	# a provider client simply to prepare an onboarding request.
	conn = frappe.db.get_value("Channel Manager Connection", connection,
	                           ["name", "company", "property", "provider", "external_property_id"], as_dict=True)
	if not conn:
		frappe.throw("The saved connection was not found.", frappe.DoesNotExistError)
	assert_property_access(conn.property)
	if conn.provider != "Beds24":
		frappe.throw("Mock OTA onboarding requires a saved Beds24 connection.")
	assert_connection_scope(conn)
	property_id = text(conn.property, "Property", 140)
	prop = frappe.db.get_value("Property", property_id, ["property_name", "currency"], as_dict=True)
	if not prop:
		frappe.throw("The connection's property was not found.", frappe.DoesNotExistError)
	mappings = frappe.get_all("Channel Room Mapping", filters={"connection": connection},
	                         fields=["name", "room_type", "external_room_id", "external_rate_id", "rate_plan"],
	                         order_by="name asc", limit_page_length=101)
	if len(mappings) > 100:
		frappe.throw("This mock supports at most 100 existing room mappings.")
	safe_mappings = []
	for row in mappings:
		if frappe.db.get_value("Room Type", row.room_type, "property") != property_id:
			frappe.throw("A room mapping points outside this connection's property.", frappe.PermissionError)
		if row.rate_plan and frappe.db.get_value("Rate Plan", row.rate_plan, "property") != property_id:
			frappe.throw("A rate mapping points outside this connection's property.", frappe.PermissionError)
		room_id = positive_id(row.external_room_id, "Mapped Beds24 room ID")
		rate_id = text(row.external_rate_id, "Mapped Beds24 daily price", 40, optional=True)
		if rate_id and not re.fullmatch(re.escape(room_id) + r":price(?:[1-9]|1[0-6])", rate_id):
			frappe.throw("A Beds24 daily-price mapping must use its room ID and price1 through price16.")
		safe_mappings.append({
			"name": text(row.name, "Mapping", 140),
			"room_type": text(row.room_type, "Room type", 140),
			"external_room_id": room_id, "external_rate_id": rate_id,
			"rate_plan": text(row.rate_plan, "Rate plan", 140, optional=True),
		})
	currency = text(prop.currency, "Property currency", 3)
	if not re.fullmatch(r"[A-Z]{3}", currency):
		frappe.throw("The saved property currency must be a three-letter currency code.")
	return {"connection": connection, "company": text(conn.company, "Company", 140), "property": property_id,
	        "property_name": text(prop.property_name or property_id, "Property name", 240),
	        "currency": currency,
	        "beds24_property_id": positive_id(conn.external_property_id, "Saved Beds24 property ID"),
	        "mappings": safe_mappings, "mock_only": True, "provider_at_ota": "Beds24"}


def _validated(fn, *args):
	try:
		return fn(*args)
	except OnboardingValidationError as exc:
		frappe.throw(str(exc))


@frappe.whitelist()
@require_perm("Channel Manager Connection", "configure")
def onboarding_context(connection: str):
	"""Read safe saved property/mapping fields for a mock-only onboarding form."""
	return _validated(_context, connection)


@frappe.whitelist(methods=["POST"])
@require_perm("Channel Manager Connection", "configure")
def preview_onboarding(connection: str, payload):
	"""Validate selected connection/mappings and preview a non-deliverable mock mail."""
	return _validated(lambda: build_preview(_context(connection), payload))


@frappe.whitelist(methods=["POST"])
@require_perm("Channel Manager Connection", "configure")
def submit_mock_onboarding(connection: str, payload, preview_id: str):
	"""Simulate submission after preview; deliberately does not send or persist mail."""
	preview = _validated(lambda: build_preview(_context(connection), payload))
	if (not isinstance(preview_id, str) or len(preview_id) != 64
			or not hmac.compare_digest(preview["preview_id"], preview_id)):
		frappe.throw("The form or saved mappings changed. Preview the mock request again.")
	return {**preview, "status": "mock_submitted", "receipt": "MOCK-B24-" + preview_id[:16]}
