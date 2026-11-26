"""Preview and staff-apply opening apartment facts through existing writers.

Existing Room references only. This module creates no room, tenant login,
invoice, payment, or parallel ledger. Unsupported opening receivables block the
whole batch; financial balances are never silently discarded or half applied.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal, localcontext

import frappe
from frappe import _
from frappe.utils import nowdate

from kamra.apartment_access import assert_approval, assert_property_access
from kamra.apartment_schedule import MAX_MONTHLY_RENT, _date, _rent, plan_schedule
from kamra.authz import require_perm


MAX_ROWS = 100
FIELDS = frozenset({"external_id", "room", "tenant_name", "start_date", "end_date",
	"billing_interval_months", "monthly_rent", "opening_due", "deposit_received",
	"deposit_reference", "baseline_date", "water", "electricity", "meter_reference"})
LIMITATIONS = [
	"Rooms must already exist at this property; room creation is not supported.",
	"Tenant names are contract facts and do not create a tenant account or portal identity.",
	"Opening receivables require a supported existing-ledger migration primitive and cannot be applied here.",
	"Deposit opening amounts are staff-confirmed external funds still held, not a new collection or transfer.",
	"Meter baselines are raw observations; no tariff, charge, invoice or payment is created.",
]


def _digest(value):
	return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def _text(value, name, limit=140):
	if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
		raise ValueError(f"{name} must contain 1 to {limit} characters.")
	return value.strip()


def _money(value, name):
	try:
		amount = _rent("0" if value in (None, "") else value)
	except ValueError as exc:
		raise ValueError(f"{name}: {exc}") from None
	return format(amount, ".2f")


def _row(source):
	if not isinstance(source, dict):
		raise ValueError("Each row must be an object.")
	unknown = set(source) - FIELDS
	if unknown:
		raise ValueError("Unsupported fields: " + ", ".join(sorted(unknown)))
	plan = plan_schedule(source.get("start_date"), source.get("end_date"),
		source.get("billing_interval_months", 1), source.get("monthly_rent"))
	if plan["monthly_rent"] is None:
		raise ValueError("monthly_rent is required.")
	if plan["start_date"] > nowdate():
		raise ValueError("Import supports already active tenancies; start_date cannot be in the future.")
	row = {key: plan[key] for key in ("start_date", "end_date", "billing_interval_months", "monthly_rent")}
	row.update({key: _text(source.get(key), key, 120 if key == "external_id" else 140)
		for key in ("external_id", "room", "tenant_name")})
	row["opening_due"] = _money(source.get("opening_due"), "opening_due")
	row["deposit_received"] = _money(source.get("deposit_received"), "deposit_received")
	if Decimal(row["deposit_received"]) > 0:
		row["deposit_reference"] = _text(source.get("deposit_reference"), "deposit_reference")
	elif source.get("deposit_reference"):
		raise ValueError("deposit_reference requires a positive deposit_received amount.")
	baseline = any(source.get(key) not in (None, "") for key in ("water", "electricity", "baseline_date", "meter_reference"))
	if baseline:
		from kamra.apartment_meters import _quantity
		day = _date(source.get("baseline_date"), "baseline_date").isoformat()
		if not row["start_date"] <= day <= nowdate():
			raise ValueError("baseline_date must be on or after occupancy start and cannot be in the future.")
		row.update(baseline_date=day, water=_quantity(source.get("water"), "water"),
			electricity=_quantity(source.get("electricity"), "electricity"),
			meter_reference=_text(source.get("meter_reference"), "meter_reference"))
	return row


def _parse_rows(rows):
	if isinstance(rows, str):
		try:
			rows = json.loads(rows)
		except (TypeError, ValueError):
			frappe.throw(_("Import rows must be a JSON array."))
	if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
		frappe.throw(_("Import requires 1 to {0} rows.").format(MAX_ROWS))
	return rows


def _key(row):
	return "apartment-import-" + _digest(row["external_id"])


def _existing(property, row):
	# Match create_lease's existing idempotency contract, not a second registry.
	key = hashlib.sha256((property + "\0" + _key(row)).encode()).hexdigest()
	prior = frappe.db.get_value("Apartment Lease", {"property": property, "idempotency_key": key},
		["name", "request_hash", "room_block"], as_dict=True, for_update=True)
	if prior:
		from kamra.apartment import _request
		_, expected = _request(property, row["room"], row["tenant_name"], row["start_date"], row["end_date"],
			row["billing_interval_months"], row["monthly_rent"])
		if prior.request_hash != expected:
			raise ValueError("external_id was already imported with different contract facts.")
	return prior


def _reconciliation(value, totals, count):
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except (TypeError, ValueError):
			raise ValueError("reconciliation must be an object.") from None
	if not isinstance(value, dict) or set(value) != {"rows", "deposit_total", "opening_due_total"}:
		raise ValueError("Reconcile rows, deposit_total and opening_due_total against the source before applying.")
	if isinstance(value["rows"], bool) or str(value["rows"]) != str(count):
		raise ValueError("Source reconciliation row count does not match.")
	result = {"rows": count}
	for key in ("deposit_total", "opening_due_total"):
		# An aggregate can exceed the per-record Currency limit without any
		# individual fact exceeding it. These totals are never persisted as money.
		try:
			if isinstance(value[key], bool):
				raise ValueError()
			amount = Decimal(str(value[key]))
			with localcontext() as context:
				context.prec = 40
				if (not amount.is_finite() or not 0 <= amount <= MAX_MONTHLY_RENT * MAX_ROWS
						or amount != amount.quantize(Decimal("0.01"))):
					raise ValueError()
				result[key] = format(amount.copy_abs(), ".2f")
		except (ValueError, ArithmeticError):
			raise ValueError(f"{key} must be a nonnegative, two-decimal source total.") from None
	if any(result[key] != totals[key] for key in ("deposit_total", "opening_due_total")):
		raise ValueError("Source reconciliation financial totals do not match.")
	return result


def _preview(property, rows, reconciliation):
	assert_property_access(property)
	frappe.get_doc("Property", property)  # also reject a missing Property
	from kamra.apartment import lock_property_for_inventory
	lock_property_for_inventory(property)
	sources = _parse_rows(rows)
	normalized, source_numbers, errors, seen_ids, seen_rooms = [], [], [], set(), set()
	for number, source in enumerate(sources, 1):
		try:
			row = _row(source)
			if row["external_id"] in seen_ids:
				raise ValueError("external_id occurs more than once in this batch.")
			if row["room"] in seen_rooms:
				raise ValueError("Two active tenancies cannot occupy the same room; holds continue until handover.")
			seen_ids.add(row["external_id"])
			seen_rooms.add(row["room"])
			normalized.append(row)
			source_numbers.append(number)
		except (ValueError, TypeError, OverflowError) as exc:
			errors.append({"row": number, "code": "invalid_row", "message": str(exc)})
	with localcontext() as context:
		context.prec = 40
		totals = {"rows": len(normalized),
			"deposit_total": format(sum((Decimal(r["deposit_received"]) for r in normalized), Decimal(0)), ".2f"),
			"opening_due_total": format(sum((Decimal(r["opening_due"]) for r in normalized), Decimal(0)), ".2f")}
	checked = None
	try:
		checked = _reconciliation(reconciliation, totals, len(sources))
	except ValueError as exc:
		errors.append({"row": None, "code": "reconciliation", "message": str(exc)})
	projected = []
	for number, row in zip(source_numbers, normalized):
		try:
			from kamra.apartment import OPEN_END, _room
			from kamra.occupancy import assert_room_block_inventory
			_room(property, row["room"], for_update=True)
			prior = _existing(property, row)
			if not prior:
				candidate = {"doctype": "Room Block", "name": "import-preview-" + _digest(row["external_id"]),
					"property": property, "room": row["room"], "from_date": row["start_date"],
					"to_date": OPEN_END, "block_status": "Active"}
				assert_room_block_inventory(frappe.get_doc(candidate), extra_blocks=projected)
				projected.append(candidate)
		except (frappe.ValidationError, frappe.PermissionError, ValueError) as exc:
			errors.append({"row": number, "code": "inventory_or_duplicate", "message": str(exc)})
		if Decimal(row["opening_due"]) > 0:
			errors.append({"row": number, "code": "unsupported_opening_due",
				"message": "Opening receivables cannot be applied without an approved existing-ledger migration primitive."})
	return {"property": property, "normalized_rows": normalized, "errors": errors, "totals": totals,
		"reconciliation": checked, "fingerprint": _digest({"property": property, "rows": normalized, "reconciliation": checked}),
		"can_apply": not errors, "planning_only": True, "limitations": list(LIMITATIONS),
		"supported_fields": sorted(FIELDS)}


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "read")
def preview_import(property: str, rows, reconciliation=None):
	"""Validate a proposed batch without inserting or changing documents."""
	return _preview(property, rows, reconciliation)


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "write")
def apply_import(property: str, rows, preview_hash: str, reconciliation=None):
	"""Finance/Hotel Admin explicitly approves a reconciled preview; all facts or none."""
	assert_approval("finance", property)
	from kamra.apartment import _atomic, create_lease, lock_property_for_inventory
	with _atomic():
		lock_property_for_inventory(property)
		preview = _preview(property, rows, reconciliation)
		if not isinstance(preview_hash, str) or preview_hash != preview["fingerprint"]:
			frappe.throw(_("The import changed. Preview and reconcile this exact batch again."))
		if not preview["can_apply"]:
			frappe.throw(_("The import has validation errors; no rows were applied."))
		results = []
		for row in preview["normalized_rows"]:
			lease = create_lease(property, row["room"], row["tenant_name"], row["start_date"], row["end_date"],
				row["billing_interval_months"], row["monthly_rent"], _key(row))
			name = lease["name"]
			if Decimal(row["deposit_received"]) > 0:
				from kamra.apartment_deposit import record_deposit_event
				record_deposit_event(name, "Receipt", row["deposit_received"], row["deposit_reference"],
					"Opening external deposit still held; source " + row["external_id"], _key(row) + "-deposit")
			if row.get("baseline_date"):
				from kamra.apartment_meters import record_reading
				record_reading(name, row["baseline_date"], row["water"], row["electricity"],
					kind="initial" if row["baseline_date"] == row["start_date"] else "period",
					reference=row["meter_reference"], idempotency_key=_key(row) + "-meter")
			results.append({"external_id": row["external_id"], "lease": name, "room": row["room"]})
		from kamra.savings import log_action
		audit = log_action("apartment_import", "Property", property, property,
			rationale=f"Applied {len(results)} reconciled opening rows; preview {preview_hash}",
			approval_status="Approved", approver=frappe.session.user,
			before_snapshot={"fingerprint": preview_hash, "reconciliation": preview["reconciliation"]},
			after_snapshot={"source_to_lease": results, "totals": preview["totals"]})
		if not audit:
			frappe.throw(_("The import audit could not be retained; no rows were applied."))
		return {"property": property, "fingerprint": preview_hash, "applied": results,
			"totals": preview["totals"], "audit_record": audit,
			"financial_posting": False, "tenant_accounts_created": False}
