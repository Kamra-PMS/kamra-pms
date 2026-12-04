"""Travigo Stay's opt-in, property-scoped canonical catalog and quote API.

No local catalog copies, reservation writes, payment collection or OTA calls.
The service account must explicitly carry stay.catalog and property permissions.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

import frappe
from frappe import _

from kamra.authz import require_perm, restricted_properties
from kamra.service_accounts import account_for, _parse

CONTRACT_VERSION = 1
QUOTE_SECONDS = 60


def _account(required_scope: str = "stay.catalog"):
	# A site operator must opt in separately from issuing a scoped key.
	if frappe.conf.get("stay_connector_enabled") not in (True, 1):
		frappe.throw(_("Stay connector is disabled."), frappe.PermissionError)
	account = account_for()
	if not account or not account.enabled or required_scope not in _parse(account.scopes):
		frappe.throw(_("A Stay catalog service account is required."), frappe.PermissionError)
	allowed = restricted_properties(account.user)
	if not allowed:
		frappe.throw(_("This connection has no authorized properties."), frappe.PermissionError)
	return allowed


def _property(property: str, required_scope: str = "stay.catalog"):
	if not isinstance(property, str) or property not in _account(required_scope):
		frappe.throw(_("Property is outside this connection."), frappe.PermissionError)
	prop = frappe.get_cached_doc("Property", property)
	if prop.get("disabled"):
		frappe.throw(_("This property is disabled."), frappe.PermissionError)
	return prop


def _stamp():
	now = datetime.now(timezone.utc)
	return {"contract_version": CONTRACT_VERSION,
	        "checked_at": now.isoformat(), "expires_at": (now + timedelta(seconds=QUOTE_SECONDS)).isoformat()}


def _choice(doctype: str, name: str, property: str):
	if not isinstance(name, str) or not name:
		frappe.throw(_("An explicit catalog identifier is required."))
	doc = frappe.get_cached_doc(doctype, name)
	if doc.property != property or doc.get("disabled"):
		frappe.throw(_("Catalog item is outside this property or disabled."), frappe.PermissionError)
	return doc


@frappe.whitelist(methods=["GET"])
@require_perm("Kamra Service Account", "read")
def connection():
	"""Only properties authorized for this key; no guests, keys or staff data."""
	allowed = sorted(_account())
	rows = frappe.get_all("Property", filters={"name": ("in", allowed), "disabled": 0},
	                     fields=["name", "property_name", "currency"], order_by="name")
	return {**_stamp(), "provider": "travigo_pms", "properties": rows,
	        "capabilities": {"experiences": frappe.conf.get("stay_connector_experiences_enabled") in (True, 1) and "stay.experiences" in _parse(account_for().scopes), "catalog": True, "quote": True, "booking": frappe.conf.get("stay_connector_bookings_enabled") in (True, 1) and "stay.bookings" in _parse(account_for().scopes), "payment": False, "receipts": frappe.conf.get("stay_connector_receipts_enabled") in (True, 1) and "stay.receipts" in _parse(account_for().scopes)}}


@frappe.whitelist(methods=["GET"])
@require_perm("Kamra Service Account", "read")
def catalog(property: str):
	"""Identifiers and descriptions only. Prices come from quote for actual dates."""
	prop = _property(property)
	def rows(doctype, fields):
		return frappe.get_all(doctype, filters={"property": property, "disabled": 0},
		                      fields=fields, order_by="name")
	return {**_stamp(), "property": property, "property_name": prop.property_name,
	        "currency": prop.currency,
	        "room_types": rows("Room Type", ["name", "room_type_name", "room_type_code",
	                           "adults_capacity", "children_capacity", "max_total_occupants"]),
	        "rate_plans": rows("Rate Plan", ["name", "rate_plan_name", "cancellation_policy"]),
	        "meal_plans": rows("Meal Plan", ["name", "label"]),
	        "packages": rows("Holiday Package", ["name", "package_name", "room_type",
	                         "start_date", "end_date", "package_nights", "inclusions"])}


@frappe.whitelist(methods=["GET"])
@require_perm("Kamra Service Account", "read")
def quote(property: str, room_type: str, check_in_date: str, check_out_date: str,
          rate_plan: str = "", meal_plan: str = "", adults: int = 2,
          children: int = 0, child_ages=None):
	"""Fresh sellable quantity and the unmodified canonical PMS quote for one room.

	A quote is never an inventory hold, booking confirmation or payment result.
	No Stay voucher is sent to the PMS promotion-voucher engine.
	"""
	prop = _property(property)
	rt = _choice("Room Type", room_type, property)
	if rate_plan:
		_choice("Rate Plan", rate_plan, property)
	if meal_plan:
		_choice("Meal Plan", meal_plan, property)
	from frappe.utils import date_diff, getdate, nowdate
	nights = date_diff(check_out_date, check_in_date)
	if nights < 1 or nights > 30 or getdate(check_in_date) < getdate(nowdate()):
		frappe.throw(_("Choose a future stay of 1 to 30 nights."))
	from kamra.public_api import _child_ages, _party, _payment_split
	from kamra.pricing import capacity_overflow, quote as canonical_quote
	ages = _child_ages(child_ages)
	if int(children) > 0 and (ages is None or len(ages) != int(children)):
		frappe.throw(_("Child ages are required."))
	a, c, infants = _party(rt, adults, children, ages)
	above, _beds = capacity_overflow(rt, a, c)
	if above:
		frappe.throw(_("This occupancy needs staff confirmation."))

	# These are the booking engine's sellable inventory helpers, including
	# unassigned holds, room blocks, SIUs and overlapping reservations.
	from kamra.api import _available_rooms_raw, _block_hold
	from kamra.siu.availability import has_active_sius, sellable_count
	blocked = _block_hold(property, room_type, check_in_date, check_out_date) or 0
	if has_active_sius(property, room_type):
		count = sellable_count(property, room_type, check_in_date, check_out_date)
	else:
		count = len(_available_rooms_raw(property, room_type, check_in_date, check_out_date))
	left = max(0, count - blocked)
	if not left:
		frappe.throw(_("No sellable rooms remain for these dates."))

	q = canonical_quote(property, room_type, check_in_date, check_out_date,
	                    a, c, meal_plan or None, rate_plan=rate_plan or None)
	# Missing/NaN prices cannot turn an unavailable PMS response into a free room.
	try:
		total = Decimal(str(q["amount_after_tax"]))
		if not total.is_finite() or total < 0 or not q.get("currency"):
			raise ValueError()
	except (KeyError, InvalidOperation, ValueError, TypeError):
		frappe.throw(_("PMS did not return a valid quote."))
	rules = q.get("stay_rules") or {}
	if nights < max(int(rules.get("minimum_nights") or 0), int(prop.get("minimum_nights") or 1)):
		frappe.throw(_("This stay does not meet the minimum nights."))
	# Allowlist guest-facing package identity and inclusions; never export OTA
	# strategy, channel rates or a second editable package master.
	pkg = q.get("package")
	package = {k: pkg.get(k) for k in ("name", "package_name", "package_nights", "inclusions")} if pkg else None
	return {**_stamp(), "property": property, "room_type": room_type,
	        "rate_plan": rate_plan, "meal_plan": meal_plan,
	        "check_in_date": check_in_date, "check_out_date": check_out_date,
	        "adults": a, "children": c, "infants": infants,
	        "rooms_left": left, "currency": q["currency"],
	        "amount_after_tax": str(total.quantize(Decimal("0.01"))), "package": package,
	        "nightly": q.get("nightly") or [], "line_items": q.get("line_items") or [],
	        "stay_rules": rules, "payment": _payment_split(prop, float(total), rules),
	        "cancellation_policy": {"free_cancel_days": int(prop.get("free_cancel_days") or 0),
	            "fee_basis": prop.get("cancellation_fee") or "None",
	            "tiers": [{k: row.get(k) for k in ("days_before", "charge_pct", "label")}
	                      for row in (prop.get("cancellation_tiers") or [])],
	            "non_refundable": bool(rules.get("non_refundable")), "season": rules.get("season")},
	        "reservation_confirmed": False}

@frappe.whitelist(methods=["GET"])
@require_perm("Kamra Service Account", "read")
def reservation(property: str, reservation: str):
	"""Minimal canonical identity for explicit, authorized staff linkage.

	No guest details, folio values, payment claims or booking writes.
	This requires an additional scope beyond the catalog reader.
	"""
	prop = _property(property, "stay.reservations.read")
	doc = _choice("Reservation", reservation, property)
	return {**_stamp(), "property": property, "reservation": doc.name,
	        "room_type": doc.room_type, "check_in_date": str(doc.check_in_date),
	        "check_out_date": str(doc.check_out_date), "status": doc.status,
	        "currency": prop.currency}
