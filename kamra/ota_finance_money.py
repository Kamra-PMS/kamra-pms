"""Exact amounts and server-only writes for the manual hotel finance workflow.

The established folio ledger stores two decimal places. This first workflow
therefore accepts only configured, known two-decimal home currencies. It
refuses FX and other currency exponents rather than silently rounding them.
"""

from __future__ import annotations

import hashlib
import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal

import frappe

_CENTS = Decimal("0.01")
_LIMIT = Decimal("999999999.99")
_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]{1,2})?\Z")
_TWO_DECIMAL_CURRENCIES = frozenset({
	"AED", "AUD", "BDT", "BRL", "CAD", "CHF", "CNY", "CZK", "DKK", "EGP", "EUR",
	"GBP", "HKD", "HUF", "IDR", "ILS", "INR", "KES", "MAD", "MXN", "MYR", "NGN",
	"NOK", "NPR", "NZD", "PEN", "PHP", "PKR", "PLN", "QAR", "RON", "SAR", "SEK",
	"SGD", "THB", "TRY", "TWD", "UAH", "USD", "ZAR",
})
_MANAGED_WRITE: ContextVar[bool] = ContextVar("ota_finance_managed_write", default=False)
_SOURCE_CURRENCY_LOCK_SQL = {
	"OTA Finance Claim": "SELECT currency FROM `tabOTA Finance Claim` WHERE property = %s FOR UPDATE",
	"OTA Statement Row": "SELECT currency FROM `tabOTA Statement Row` WHERE property = %s FOR UPDATE",
	"OTA Finance Allocation": "SELECT currency FROM `tabOTA Finance Allocation` WHERE property = %s FOR UPDATE",
}


def money(value, *, signed: bool = False) -> Decimal:
	"""Parse an ordinary decimal exactly; never round caller-provided money."""
	if isinstance(value, bool) or value is None:
		frappe.throw("Amount must be an ordinary decimal with at most two decimal places.")
	raw = str(value)
	if not _NUMBER.fullmatch(raw) or len(raw) > 20:
		frappe.throw("Amount must be an ordinary decimal with at most two decimal places.")
	parsed = Decimal(raw)
	if parsed.copy_abs() > _LIMIT:
		frappe.throw("Amount exceeds the supported limit of 999999999.99.")
	if not signed and parsed < 0:
		frappe.throw("Amount cannot be negative.")
	# Canonical zero has no sign, including caller-provided -0.00.
	return (parsed if parsed else Decimal(0)).quantize(_CENTS)


def amount(value, *, signed: bool = False) -> str:
	"""Canonical major-unit string for APIs and evidence records."""
	return format(money(value, signed=signed), ".2f")


def aggregate_amount(value: Decimal) -> str:
	"""Format an internal exact-cent sum without the per-input amount cap.

	Only Decimal aggregates produced by validated arithmetic belong here.
	Caller-provided values must continue through money()/amount(). Extra
	fractional nonzero digits are rejected rather than rounded.
	"""
	if not isinstance(value, Decimal) or not value.is_finite():
		frappe.throw("Aggregate amount must be a finite Decimal.")
	if not value:
		return "0.00"
	whole, _, fraction = format(value, "f").partition(".")
	if any(digit != "0" for digit in fraction[2:]):
		frappe.throw("Aggregate amount must already be an exact two-decimal value.")
	return whole + "." + fraction[:2].ljust(2, "0")


def currency_for(property: str, *, for_update: bool = False) -> str:
	"""Return a configured home currency supported by the existing ledger."""
	currency = frappe.db.get_value("Property", property, "currency", for_update=for_update)
	if not currency or currency not in _TWO_DECIMAL_CURRENCIES:
		frappe.throw(
			"Hotel Finance requires a configured supported two-decimal home currency. "
			"FX, zero/three-decimal currencies and unknown currency codes need review."
		)
	# Source currencies are immutable. A later Property configuration change
	# cannot relabel existing claims, statement evidence or allocations, or
	# mix a new home currency into their ledger amounts.
	for doctype in ("OTA Finance Claim", "OTA Statement Row", "OTA Finance Allocation"):
		if not frappe.db.exists("DocType", doctype):
			continue
		if for_update:
			# Identifiers come only from the fixed application list above.
			# A current locking read is required after waiting for the property
			# lock, even if an authorization read established a prior snapshot.
			rows = frappe.db.sql(
				_SOURCE_CURRENCY_LOCK_SQL[doctype],
				(property,), as_dict=True,
			)
		else:
			rows = frappe.get_all(doctype, filters={"property": property},
			                      fields=["currency"], limit_page_length=0)
		if any(row.get("currency") != currency for row in rows):
			frappe.throw(
				"Hotel Finance source currency does not match the configured home currency. "
				"Review the property currency change before creating or exporting more financial records."
			)
	return currency


def digest(payload) -> str:
	return hashlib.sha256(json.dumps(
		payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
	).encode("utf-8")).hexdigest()


@contextmanager
def managed_write():
	"""Internal service scope. A document/resource JSON flag cannot enable it."""
	token = _MANAGED_WRITE.set(True)
	try:
		yield
	finally:
		_MANAGED_WRITE.reset(token)


def assert_managed(doc, *, immutable: bool = False) -> None:
	"""Enforce service-only writes, optionally refusing all record edits."""
	if not _MANAGED_WRITE.get():
		frappe.throw("Use the Hotel Finance workflow to change this record.", frappe.PermissionError)
	if immutable and not doc.is_new():
		frappe.throw("Hotel Finance source records are immutable; enter reviewed correcting evidence.")
