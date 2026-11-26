"""Property/business-date finance close over the existing subsidiary ledger.

An import is evidence. An allocation is reviewed receipt/adjustment evidence.
Neither is revenue: sales remain the existing night audit revenue calculation.
The downloaded files are review workpapers; this module transmits nothing.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

import frappe
from frappe.utils import getdate, now_datetime

from kamra.authz import assert_property_access, require_perm
from kamra.business_date import get_business_date
from kamra.hotel_finance_export import close_csv
from kamra.hotel_finance_history import import_review_asof

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
MAX_ROWS = 50000
NONCASH = frozenset(("OTA Prepaid", "Company Credit"))
CLAIM_FIELDS = [
	"name", "property", "reservation", "folio", "channel", "collection_mode",
	"commission_mode", "gross_amount", "commission_amount", "expected_amount",
	"currency", "business_date", "source_ref", "vendor_bill", "ledger_refs",
	"charge_refs", "posted_by", "posted_at",
]
IMPORT_FIELDS = [
	"name", "property", "kind", "template", "file", "content_hash", "business_date",
	"status", "imported_by", "imported_at", "reviewed_by", "reviewed_at",
	"reviewed_business_date", "review_note", "row_count",
]
ROW_FIELDS = [
	"name", "property", "statement_import", "kind", "row_id", "batch_ref",
	"booking_ref", "posting_date", "currency", "entry_kind", "signed_amount",
	"source_ref", "fingerprint",
]
ALLOCATION_FIELDS = [
	"name", "property", "claim", "bank_row", "statement_rows", "amount", "kind",
	"ledger_effect", "cash_amount", "business_date", "bank_date", "currency",
	"note", "posted_by", "posted_at", "ledger_ref", "status",
]
JOURNAL_FIELDS = [
	"name", "business_date", "folio", "ledger", "debit", "credit",
	"transaction_code", "description", "source_doctype", "source_name",
	"reversal_of", "posted_by", "posted_at",
]


def _number(value) -> Decimal:
	try:
		value = Decimal(str(value if value is not None else 0))
		if not value.is_finite() or value != value.quantize(CENT):
			raise InvalidOperation
		return value
	except (InvalidOperation, ValueError, TypeError):
		frappe.throw("A finance source has an invalid amount or unsupported precision.")


def _amount(value) -> str:
	return format(_number(value), ".2f")


def _plain(value):
	if isinstance(value, dict):
		return {str(k): _plain(v) for k, v in value.items()}
	if isinstance(value, (list, tuple)):
		return [_plain(v) for v in value]
	if isinstance(value, Decimal):
		return _amount(value)
	if isinstance(value, (date, datetime)):
		return str(value)
	return value


def _rows(doctype, filters, fields):
	rows = frappe.get_all(doctype, filters=filters, fields=fields,
	                     order_by="name asc", limit_page_length=MAX_ROWS + 1)
	if len(rows) > MAX_ROWS:
		frappe.throw(f"The finance close exceeds {MAX_ROWS} source rows; narrow or archive the scope before export.")
	return [_plain(dict(r)) for r in rows]


def _date(property: str, value: str | None) -> str:
	bd = get_business_date(property)
	value = value or bd
	if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
		frappe.throw("Choose a business date in YYYY-MM-DD format.")
	try:
		resolved = str(getdate(value))
	except (ValueError, TypeError):
		frappe.throw("Choose a valid business date.")
	if resolved != value or resolved > str(bd):
		frappe.throw("The finance close date cannot be after the property's open business date.")
	return resolved


def _sales(property: str, bd: str) -> dict:
	# Reuse the same de-duplicated folio/POS/banquet calculation printed by
	# night audit. In particular, a room-posted POS bill is not counted twice.
	from kamra.audit_report import _period
	rooms = frappe.db.count("Room", {"property": property}) or 0
	day = _period(property, "Day", getdate(bd), getdate(bd), rooms)
	keys = ("room_revenue", "food", "beverage", "banquets", "meal_plan_minibar",
	        "other", "allowances", "total_revenue")
	return {"basis": "Existing night audit revenue, before tax; folio/POS/banquet sources",
	        "amounts": {k: _amount(Decimal(str(day.get(k) or 0)).quantize(CENT, rounding=ROUND_HALF_UP)) for k in keys}}


def _cashier(property: str, bd: str) -> dict:
	# Cashier Transaction is the established receipt source. Never fall back
	# to all Folio Payment rows: OTA Prepaid and Company Credit are transfers.
	rows = _rows("Cashier Transaction", {"property": property, "business_date": bd},
	             ["name", "kind", "mode", "amount", "business_date", "folio",
	              "pos_order", "outlet", "reference", "posted_by", "posted_at"])
	by_mode = {}
	receipts, excluded = [], []
	for row in rows:
		row["amount"] = _amount(row["amount"])
		if row["kind"] not in ("Payment", "Refund") or row["mode"] in NONCASH:
			excluded.append(row)
			continue
		receipts.append(row)
		m = by_mode.setdefault(row["mode"] or "Other", {
			"mode": row["mode"] or "Other", "receipts": ZERO,
			"refunds": ZERO, "net": ZERO, "count": 0})
		amount = _number(row["amount"])
		m["receipts" if amount >= 0 else "refunds"] += abs(amount)
		m["net"] += amount
		m["count"] += 1
	for row in by_mode.values():
		for key in ("receipts", "refunds", "net"):
			row[key] = _amount(row[key])
	return {"by_mode": list(by_mode.values()), "receipts": receipts,
	        "source_refs": [r["name"] for r in receipts], "excluded_noncash": excluded,
	        "net": _amount(sum((_number(r["amount"]) for r in receipts), ZERO)),
	        "basis": "Recorded cashier Payment/Refund only; excludes OTA Prepaid, Company Credit, exchanges and paid-outs",
	        "legacy_gate": "Legacy Folio Payments without cashier evidence remain outside this receipt total."}



def _counter(property: str, bd: str, currency: str, cashier: dict) -> dict:
	"""Counter source detail only: existing sales/cashier totals already include it.

	Balances are reconstructed as of the report business date, rather than
	reading today's mutable Folio.balance into a historical workpaper.
	"""
	folios = _rows("Folio", {"property": property, "folio_type": "Counter",
		"counter_business_date": ("<=", bd), "counter_request_hash": ("is", "set")},
		["name", "property", "folio_type", "counter_request_hash", "counter_source",
		 "counter_currency", "counter_business_date", "invoice_number"])
	basis = "Informational Counter sources; already included once in existing sales and cashier totals."
	result = {"charges": [], "payments": [], "folios": [], "checks": [], "basis": basis,
		"scope": "Charge/cashier movements on the selected business date; unpaid balances and their source references as of that date."}
	if not folios:
		return result
	if any(f["counter_currency"] != currency for f in folios):
		frappe.throw("Counter income source currency differs from the property's current home currency; review migration before reporting.")
	names = [f["name"] for f in folios]
	charges = _rows("Folio Charge", {"parent": ("in", names), "parenttype": "Folio", "posting_date": ("<=", bd)},
		["name", "parent", "posting_date", "description", "charge_type", "transaction_code", "gl_code", "amount", "gst_amount", "total"])
	payments = _rows("Folio Payment", {"parent": ("in", names), "parenttype": "Folio", "posting_date": ("<=", bd)},
		["name", "parent", "posting_date", "payment_kind", "mode", "amount", "reference", "currency"])
	entries = _rows("Folio Ledger Entry", {"property": property, "folio": ("in", names),
		"ledger": "Guest", "business_date": ("<=", bd)}, JOURNAL_FIELDS)
	charge_map, payment_map, entry_map = {}, {}, {}
	for row in charges:
		charge_map.setdefault(row["parent"], []).append(row)
	for row in payments:
		payment_map.setdefault(row["parent"], []).append(row)
	for row in entries:
		entry_map.setdefault(row["folio"], []).append(row)
	name_set = set(names)
	actual_receipts = [row for row in cashier["receipts"] if row["folio"] in name_set]
	for folio in folios:
		try:
			source = json.loads(folio["counter_source"] or "")
		except (TypeError, ValueError):
			frappe.throw("A Counter income source is missing its immutable provenance; review the bill.")
		required = ("version", "currency", "description", "income_category", "category_label", "gl_code", "amount", "tax_amount", "grand_total")
		if not isinstance(source, dict) or not all(key in source for key in required) or source.get("version") != 1 or source.get("currency") != currency:
			frappe.throw("A Counter income source has unsupported provenance/currency; review the bill.")
		fcharges, fpayments, fentries = charge_map.get(folio["name"], []), payment_map.get(folio["name"], []), entry_map.get(folio["name"], [])
		charged = sum((_number(row["total"]) for row in fcharges), ZERO)
		paid = sum((_number(row["amount"]) for row in fpayments), ZERO)
		balance = sum((_number(row["debit"]) - _number(row["credit"]) for row in fentries), ZERO)
		payment_status = "Overpaid" if balance < 0 else "Paid" if not balance else "Partially Paid" if paid else "Unpaid"
		result["checks"].append({"key": "counter_source_total", "ok": charged == _number(source.get("grand_total")), "detail": folio["name"]})
		result["checks"].append({"key": "counter_ledger_matches_bill", "ok": balance == charged - paid, "detail": folio["name"]})
		for charge in fcharges:
			result["checks"].append({"key": "counter_income_category", "ok": charge["transaction_code"] == source.get("income_category") and (charge["gl_code"] or "") == (source.get("gl_code") or ""), "detail": charge["name"]})
			if str(charge["posting_date"]) == bd:
				result["charges"].append({"name": charge["name"], "folio": folio["name"], "posting_date": str(charge["posting_date"]),
					"business_date": bd, "description": charge["description"], "category_name": source.get("category_label"),
					"transaction_code": charge["transaction_code"], "category_code": charge["transaction_code"],
					"gl_code": charge["gl_code"], "revenue_group": source.get("revenue_group"),
					"amount": _amount(charge["amount"]), "tax_amount": _amount(charge["gst_amount"]), "total": _amount(charge["total"]),
					"source_ref": folio["counter_request_hash"],
					"ledger_refs": [e["name"] for e in fentries if e["source_doctype"] == "Folio Charge" and e["source_name"] == charge["name"]]})
		if balance or any(str(row["posting_date"]) == bd for row in fcharges + fpayments):
			result["folios"].append({"name": folio["name"], "business_date": str(folio["counter_business_date"]), "currency": currency,
				"description": source.get("description"), "category_name": source.get("category_label"), "transaction_code": source.get("income_category"),
				"category_code": source.get("income_category"), "gl_code": source.get("gl_code"),
				"amount": _amount(source.get("amount")), "tax_amount": _amount(source.get("tax_amount")), "grand_total": _amount(source.get("grand_total")),
				"paid_amount": _amount(paid), "balance": _amount(balance), "payment_status": payment_status,
				"source_ref": folio["counter_request_hash"], "invoice_number": folio["invoice_number"],
				"charge_refs": [row["name"] for row in fcharges], "payment_refs": [row["name"] for row in fpayments],
				"ledger_refs": [row["name"] for row in fentries]})
	for receipt in actual_receipts:
		result["payments"].append({**receipt, "source_doctype": "Cashier Transaction"})
	return result


def _assert_home_currency(rows: list[dict], currency: str) -> None:
	"""Never sum immutable evidence using a later property currency label."""
	if any(row.get("currency") != currency for row in rows):
		frappe.throw(
			"Hotel Finance source currency differs from the property's current home currency. "
			"Currency changes and FX require reviewed migration; no totals or export were generated."
		)


def build_close(property: str, business_date: str | None = None) -> dict:
	"""Shared read-only builder for the endpoint and saved night audit pack."""
	from kamra.ota_finance_money import currency_for, digest
	assert_property_access(property)
	bd = _date(property, business_date)
	currency = currency_for(property)
	claims = _rows("OTA Finance Claim", {"property": property, "business_date": ("<=", bd)}, CLAIM_FIELDS)
	# The established ledger has no per-row FX conversion basis. An immutable
	# claim keeps its original currency even if property settings change;
	# never relabel those amounts with the property's new home currency.
	_assert_home_currency(claims, currency)
	imports = [import_review_asof(row, bd) for row in _rows(
		"OTA Statement Import", {"property": property, "business_date": ("<=", bd)}, IMPORT_FIELDS)]
	allocations = _rows("OTA Finance Allocation", {"property": property, "business_date": ("<=", bd)}, ALLOCATION_FIELDS)
	_assert_home_currency(allocations, currency)
	all_ar = _rows("Folio Ledger Entry", {"property": property, "ledger": "AR",
		"business_date": ("<=", bd), "source_doctype": ("in", ["OTA Finance Claim", "OTA Finance Allocation"])}, JOURNAL_FIELDS)
	journal = _rows("Folio Ledger Entry", {"property": property, "business_date": bd}, JOURNAL_FIELDS)
	for row in journal + all_ar:
		row["debit"], row["credit"] = _amount(row["debit"]), _amount(row["credit"])
	import_map = {r["name"]: r for r in imports}
	statement_rows = _rows("OTA Statement Row", {"property": property,
		"statement_import": ("in", list(import_map))}, ROW_FIELDS) if imports else []
	_assert_home_currency(statement_rows, currency)
	claim_map = {r["name"]: r for r in claims}
	allocation_map = {r["name"]: r for r in allocations}
	ar_by_claim = {}
	used, claims_per_bank, bank_uses, effects = {}, {}, {}, {}
	checks = []
	for entry in all_ar:
		claim_name = entry["source_name"] if entry["source_doctype"] == "OTA Finance Claim" else (allocation_map.get(entry["source_name"]) or {}).get("claim")
		checks.append({"key": "ar_source_reference", "ok": claim_name in claim_map, "detail": entry["name"]})
		if claim_name in claim_map:
			ar_by_claim[claim_name] = ar_by_claim.get(claim_name, ZERO) + _number(entry["debit"]) - _number(entry["credit"])
	for row in allocations:
		if row["currency"] != currency or row["claim"] not in claim_map:
			checks.append({"key": "allocation_scope", "ok": False, "detail": row["name"]})
		for key in ("amount", "ledger_effect", "cash_amount"):
			row[key] = _amount(row[key])
		effects[row["claim"]] = effects.get(row["claim"], ZERO) + _number(row["ledger_effect"])
		if row.get("bank_row"):
			used[row["bank_row"]] = used.get(row["bank_row"], ZERO) + abs(_number(row["cash_amount"]))
			claims_per_bank.setdefault(row["bank_row"], set()).add(row["claim"])
			bank_uses[row["bank_row"]] = bank_uses.get(row["bank_row"], 0) + 1
		row["statement_rows"] = frappe.parse_json(row.get("statement_rows") or "[]")
		for link in row["statement_rows"]:
			name = link.get("row")
			used[name] = used.get(name, ZERO) + abs(_number(link.get("amount")))
	for claim in claims:
		for key in ("gross_amount", "commission_amount", "expected_amount"):
			claim[key] = _amount(claim[key])
		claim["allocated_amount"] = _amount(effects.get(claim["name"], ZERO))
		claim["ledger_balance"] = _amount(ar_by_claim.get(claim["name"], ZERO))
		claim["outstanding"] = _amount(_number(claim["expected_amount"]) - effects.get(claim["name"], ZERO))
		checks.append({"key": "claim_ar_matches_ledger", "ok": claim["outstanding"] == claim["ledger_balance"], "detail": claim["name"]})
		claim["status"] = ("Property Collect" if claim["collection_mode"] == "Property Collect"
			else "Settled" if _number(claim["outstanding"]) == 0
			else "Partially Settled" if effects.get(claim["name"], ZERO) else "Open")
		claim["ledger_refs"] = frappe.parse_json(claim.get("ledger_refs") or "[]")
		claim["charge_refs"] = frappe.parse_json(claim.get("charge_refs") or "[]")
	for row in statement_rows:
		capacity, consumed = abs(_number(row["signed_amount"])), used.get(row["name"], ZERO)
		row["signed_amount"] = _amount(row["signed_amount"])
		checks.append({"key": "statement_currency", "ok": row["currency"] == currency, "detail": row["name"]})
		row["allocated_amount"], row["remaining_amount"] = _amount(consumed), _amount(capacity - consumed)
		row["review_status"] = import_map[row["statement_import"]]["review_status"]
		row["status"] = ("Overallocated" if consumed > capacity else "Matched" if consumed == capacity
			else "Partially Matched" if consumed else "Unmatched")
		row["allocation_count"] = bank_uses.get(row["name"], 0)
		row["claim_count"] = len(claims_per_bank.get(row["name"], set()))
		row["batch"] = row["claim_count"] > 1
		checks.append({"key": "statement_capacity", "ok": consumed <= capacity, "detail": row["name"]})
	day_ar = [r for r in all_ar if str(r["business_date"]) == bd]
	opening = sum((_number(r["debit"]) - _number(r["credit"]) for r in all_ar if str(r["business_date"]) < bd), ZERO)
	debits = sum((_number(r["debit"]) for r in day_ar), ZERO)
	credits = sum((_number(r["credit"]) for r in day_ar), ZERO)
	closing = opening + debits - credits
	expected_closing = sum((_number(r["outstanding"]) for r in claims), ZERO)
	checks.append({"key": "ota_ar_matches_claims", "ok": closing == expected_closing,
		"detail": f"Ledger {_amount(closing)}; claim controls {_amount(expected_closing)}"})
	day_allocations = [r for r in allocations if str(r["business_date"]) == bd]
	bank = [r for r in statement_rows if r["kind"] == "Bank" and r["review_status"] == "Approved"]
	sales = _sales(property, bd)
	totals = {
		"sales": sales["amounts"]["total_revenue"],
		"ota_gross_created": _amount(sum((_number(r["gross_amount"]) for r in claims if str(r["business_date"]) == bd), ZERO)),
		"ota_commission_deducted_created": _amount(sum((_number(r["commission_amount"]) for r in claims if str(r["business_date"]) == bd and r["commission_mode"] == "Deducted"), ZERO)),
		"ota_commission_separate_created": _amount(sum((_number(r["commission_amount"]) for r in claims if str(r["business_date"]) == bd and r["commission_mode"] == "Separate"), ZERO)),
		"ota_expected_created": _amount(sum((_number(r["expected_amount"]) for r in claims if str(r["business_date"]) == bd), ZERO)),
		"ota_ar_opening": _amount(opening), "ota_ar_debits": _amount(debits),
		"ota_ar_credits": _amount(credits), "ota_ar_closing": _amount(closing),
		"ota_bank_received": _amount(sum((_number(r["cash_amount"]) for r in day_allocations if _number(r["cash_amount"]) > 0), ZERO)),
		"ota_refunds": _amount(-sum((_number(r["cash_amount"]) for r in day_allocations if _number(r["cash_amount"]) < 0), ZERO)),
		"ota_adjustments": _amount(sum((_number(r["ledger_effect"]) for r in day_allocations if r["kind"] == "Adjustment"), ZERO)),
		"ota_offsets": _amount(sum((_number(r["ledger_effect"]) for r in day_allocations if r["kind"] == "Offset"), ZERO)),
		"bank_unmatched": _amount(sum((_number(r["remaining_amount"]) for r in bank if r["status"] == "Unmatched"), ZERO)),
		"bank_partial": _amount(sum((_number(r["remaining_amount"]) for r in bank if r["status"] == "Partially Matched"), ZERO)),
		"imports_pending": sum(r["review_status"] == "Pending Review" for r in imports),
	}
	cashier = _cashier(property, bd)
	counter = _counter(property, bd, currency, cashier)
	checks.extend(counter["checks"])
	result = {"version": 1, "property": property, "business_date": bd, "currency": currency,
		"totals": totals, "sales": sales, "claims": claims, "imports": imports,
		"statement_rows": statement_rows, "allocations": allocations, "journal": journal,
		"ota_ar_journal_asof": all_ar, "cashier": cashier, "counter": counter, "checks": checks,
		"scope": {"day": "Sales, cashier receipts, journal and allocation movements on the selected business date",
			"asof": "Claims, AR closing and statement review/matching backlog through the selected business date",
			"bank_dates": "Original statement posting dates are evidence dates; ledger effects post on allocation business date",
			"cash": "Imported bank amounts and expected payouts are never added to recorded cashier receipts",
			"adjustment_sign": "Adjustment/offset totals are signed AR reductions; a negative total increases AR"}}
	result["source_digest"] = digest(result)
	result["generated_at"] = str(now_datetime())
	result["generated_by"] = frappe.session.user
	return result


def build_close_summary(property: str, business_date: str) -> dict:
	"""Ledger-only saved summary for the broader Night Audit Run audience.

	The full finance workpaper includes private statement details. A night
	auditor/desk/agent may read audit packs without those source permissions,
	so a pack saves only existing ledger control totals, digest and check
	counts. Authorized Finance users download the full workpaper separately.
	"""
	report = build_close(property, business_date)
	return {"version": report["version"], "property": property,
		"business_date": report["business_date"], "currency": report["currency"],
		"source_digest": report["source_digest"], "generated_at": report["generated_at"],
		"ledger_controls": {key: report["totals"][key] for key in (
			"ota_ar_opening", "ota_ar_debits", "ota_ar_credits", "ota_ar_closing")},
		"checks_passed": sum(bool(c["ok"]) for c in report["checks"]),
		"checks_failed": sum(not c["ok"] for c in report["checks"]),
		"detail_access": "Full workpaper requires OTA claim/statement read and finance report/export permissions."}


@frappe.whitelist()
@require_perm("City Ledger Entry", "view_financials")
@require_perm("OTA Finance Claim", "read")
@require_perm("OTA Statement Import", "read")
def daily_close(property: str, business_date: str | None = None):
	"""Finance workpaper for one property and business date, with source rows."""
	return build_close(property, business_date)



@frappe.whitelist()
@require_perm("Folio Ledger Entry", "export_books")
@require_perm("OTA Finance Claim", "read")
@require_perm("OTA Statement Import", "read")
def export_close(property: str, business_date: str | None = None, format: str = "csv"):
	"""Download a manual review workpaper; never sends accounting entries."""
	if format not in ("csv", "json"):
		frappe.throw("Choose csv or json for the manual finance workpaper.")
	report = build_close(property, business_date)
	content = close_csv(report) if format == "csv" else json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2)
	return {"filename": f'hotel-finance-{report["business_date"]}.{format}',
		"mime_type": "text/csv;charset=utf-8" if format == "csv" else "application/json;charset=utf-8",
		"content": content, "source_digest": report["source_digest"], "totals": report["totals"]}
