"""Strict manual statement templates. No official Agoda/bank schema is implied.

This module deliberately has no Frappe dependency so malformed/unrecognized
files can be rejected before any records or money postings are written.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation

MAX_BYTES = 1024 * 1024
MAX_ROWS = 2000
TEMPLATES = {
	"travigo-agoda-v1": ("Agoda", ("row_id", "batch_ref", "booking_ref", "posting_date", "currency", "kind", "amount")),
	"travigo-bank-v1": ("Bank", ("row_id", "bank_ref", "posting_date", "currency", "direction", "amount")),
}
_DECIMAL = re.compile(r"-?(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,2})?\Z")


def _text(value: str, label: str, *, required: bool = True) -> str:
	if value != value.strip() or len(value) > 140 or any(ord(c) < 32 or ord(c) == 127 for c in value):
		raise ValueError(f"{label}: use at most 140 characters without surrounding whitespace or controls.")
	if required and not value:
		raise ValueError(f"{label} is required.")
	return value


def _amount(value: str) -> Decimal:
	if not _DECIMAL.fullmatch(value):
		raise ValueError("Amount must be an ordinary decimal with at most two decimal places.")
	try:
		amount = Decimal(value)
	except InvalidOperation:
		raise ValueError("Invalid amount.") from None
	if not amount or abs(amount) > Decimal("999999999.99"):
		raise ValueError("Statement amount must be nonzero and within the supported limit.")
	return amount.quantize(Decimal("0.01"))


def parse_statement(content: bytes, *, kind: str, template: str, currency: str, latest_date: str) -> list[dict]:
	"""Parse only our exact header/semantics; never infer columns or locale."""
	definition = TEMPLATES.get(template)
	if not definition or definition[0] != kind:
		raise ValueError("Unknown statement format. Convert to the documented Travigo manual template.")
	if not isinstance(content, bytes) or not content or len(content) > MAX_BYTES:
		raise ValueError("Upload a nonempty CSV no larger than 1 MiB.")
	try:
		text = content.decode("utf-8-sig", errors="strict")
	except UnicodeDecodeError:
		raise ValueError("The manual template must be UTF-8 CSV.") from None
	if "\x00" in text:
		raise ValueError("Binary statement files are not supported.")
	try:
		reader = csv.reader(io.StringIO(text, newline=""), strict=True)
		headers = next(reader)
		if tuple(headers) != definition[1]:
			raise ValueError("Unrecognized CSV header. Use the exact documented manual template columns and order.")
		rows, seen, seen_bank = [], set(), set()
		for index, values in enumerate(reader, start=2):
			if len(rows) >= MAX_ROWS:
				raise ValueError(f"Statements may contain at most {MAX_ROWS} data rows.")
			if len(values) != len(headers):
				raise ValueError(f"CSV row {index} has the wrong number of columns.")
			source = dict(zip(headers, values, strict=True))
			row_id = _text(source["row_id"], "row_id")
			if row_id in seen:
				raise ValueError(f"CSV row {index}: duplicate row_id.")
			seen.add(row_id)
			posting_date = source["posting_date"]
			try:
				if len(posting_date) != 10 or date.fromisoformat(posting_date).isoformat() != posting_date:
					raise ValueError
			except ValueError:
				raise ValueError(f"CSV row {index}: posting_date must be YYYY-MM-DD.") from None
			if posting_date > latest_date:
				raise ValueError(f"CSV row {index}: posting_date is after the property's business date.")
			if source["currency"] != currency:
				raise ValueError(f"CSV row {index}: currency must match the property; FX is unsupported.")
			amount = _amount(source["amount"])
			if kind == "Agoda":
				entry_kind = source["kind"]
				if entry_kind not in ("Payout", "Refund", "Adjustment", "Offset", "Commission"):
					raise ValueError(f"CSV row {index}: unsupported Agoda manual kind.")
				if entry_kind == "Payout" and amount < 0 or entry_kind in ("Refund", "Commission") and amount > 0:
					raise ValueError(f"CSV row {index}: Payout must be positive; Refund and Commission must be negative.")
				batch_ref = _text(source["batch_ref"], "batch_ref")
				booking_ref = _text(source["booking_ref"], "booking_ref")
				source_ref = row_id
			else:
				entry_kind = source["direction"]
				if entry_kind not in ("Credit", "Debit") or amount <= 0:
					raise ValueError(f"CSV row {index}: bank direction must be Credit/Debit with a positive amount.")
				amount = amount if entry_kind == "Credit" else -amount
				batch_ref, booking_ref = "", ""
				source_ref = _text(source["bank_ref"], "bank_ref")
				if source_ref in seen_bank:
					raise ValueError(f"CSV row {index}: duplicate bank_ref; use a unique bank transaction reference.")
				seen_bank.add(source_ref)
			rows.append({"row_id": row_id, "batch_ref": batch_ref, "booking_ref": booking_ref,
			             "posting_date": posting_date, "currency": currency, "entry_kind": entry_kind,
			             "signed_amount": format(amount, ".2f"), "source_ref": source_ref})
		if not rows:
			raise ValueError("The statement contains no data rows.")
		return rows
	except (csv.Error, StopIteration):
		raise ValueError("Malformed CSV. Use the documented UTF-8 manual template.") from None
