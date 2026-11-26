"""Pure apartment term and billing schedule planning; no invoices or payments.

All stay periods are [start_date, end_date): the end date is exclusive.
Anniversaries always use the original start day, clamping to the target
month's last day. Billing cadence is independent from the contract length.
Amounts are optional estimates in the caller's currency, returned as decimal
strings. A partial final anniversary month uses its actual occupied days
/ actual days in that anniversary month, rounded half-up once per bill row.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext

DateInput = str | date
MoneyInput = str | int | float | Decimal | None

CENT = Decimal("0.01")
# Frappe v16 MariaDB Currency is decimal(21,9): at most 12 integer digits.
MAX_MONTHLY_RENT = Decimal("999999999999.99")
BILLING_INTERVALS = (1, 6, 12)
PRORATION_BASIS = "anniversary_month_actual_days"


def _date(value: DateInput, name: str) -> date:
	if isinstance(value, datetime):
		raise ValueError(f"{name} must be a date without a time.")
	if isinstance(value, date):
		return value
	if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
		raise ValueError(f"{name} must be a valid YYYY-MM-DD date.")
	try:
		return date.fromisoformat(value)
	except ValueError:
		raise ValueError(f"{name} must be a valid YYYY-MM-DD date.") from None


def _months(value: int | str, name: str) -> int:
	if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value):
		try:
			value = int(value)
		except ValueError:
			raise ValueError(f"{name} is outside the supported calendar range.") from None
	if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
		raise ValueError(f"{name} must be a positive whole number of months.")
	return value


def _anniversary(start: date, months: int) -> date:
	absolute_month = (start.year - 1) * 12 + start.month - 1 + months
	year, month = divmod(absolute_month, 12)
	year, month = year + 1, month + 1
	if not 1 <= year <= 9999:
		raise ValueError("A schedule anniversary exceeds the supported calendar range (years 1 to 9999).")
	return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def _rent(value: MoneyInput) -> Decimal | None:
	if value is None:
		return None
	if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
		raise ValueError("monthly_rent must be a non-negative amount with at most two decimal places.")
	try:
		amount = Decimal(str(value))
	except (InvalidOperation, ValueError):
		raise ValueError("monthly_rent must be a non-negative amount with at most two decimal places.") from None
	if not amount.is_finite() or amount < 0:
		raise ValueError("monthly_rent must be finite and non-negative.")
	if amount > MAX_MONTHLY_RENT:
		raise ValueError(f"monthly_rent cannot exceed {MAX_MONTHLY_RENT}.")
	with localcontext() as ctx:
		ctx.prec = 40
		try:
			quantized = amount.quantize(CENT, rounding=ROUND_HALF_UP)
		except InvalidOperation:
			raise ValueError("monthly_rent must have at most two decimal places.") from None
	if amount != quantized:
		raise ValueError("monthly_rent must have at most two decimal places.")
	return quantized.copy_abs()  # normalize negative zero without using caller precision


def term_end(start_date: DateInput, months: int | str) -> str:
	"""Return the exclusive YYYY-MM-DD end for any positive whole-month term.

	There is no 30-night or one-year limit. Only Python's explicit calendar
	range (years 1 to 9999) bounds supported terms.
	"""
	return _anniversary(_date(start_date, "start_date"), _months(months, "months")).isoformat()


def _period_amount(start: date, offset: int, end: date, rent: Decimal) -> Decimal:
	amount = Decimal(0)
	month_start = _anniversary(start, offset)
	with localcontext() as ctx:
		ctx.prec = 40
		while month_start < end:
			next_month = _anniversary(start, offset + 1)
			if next_month <= end:
				amount += rent
			else:
				occupied = (end - month_start).days
				month_days = (next_month - month_start).days
				amount += rent * Decimal(occupied) / Decimal(month_days)
			offset += 1
			month_start = next_month
		return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def plan_schedule(start_date: DateInput, end_date: DateInput,
                  billing_interval_months: int | str = 1,
                  monthly_rent: MoneyInput = None) -> dict:
	"""Plan billing periods without posting financial records.

	Cadence is 1, 6 or 12 months, independently of the exclusive contract
	end. due_date is the first day of each period (advance billing).
	A partial final period contains full anniversary months plus the
	actual-day fraction of the last anniversary month. Amount and total
	are two-decimal strings, or None when monthly_rent is omitted.
	Currency is deliberately supplied by the caller, never inferred here.

	ValueError reports malformed values and explicit safety bounds. Dates
	must fit years 1 to 9999; amount estimates for a partial month also need
	its next anniversary in that range. Monthly rent is capped explicitly
	at MAX_MONTHLY_RENT to keep monetary precision and resource use bounded.
	"""
	start, end = _date(start_date, "start_date"), _date(end_date, "end_date")
	if end <= start:
		raise ValueError("end_date must be after start_date (the end date is exclusive).")
	interval = _months(billing_interval_months, "billing_interval_months")
	if interval not in BILLING_INTERVALS:
		raise ValueError("billing_interval_months must be 1, 6 or 12.")
	rent = _rent(monthly_rent)
	rows = []
	offset, period_start = 0, start
	total = Decimal(0)
	with localcontext() as ctx:
		ctx.prec = 40
		while period_start < end:
			# The exclusive contract end can precede an anniversary outside
			# the representable calendar; no date beyond it is materialized.
			candidate_month = (start.year - 1) * 12 + start.month - 1 + offset + interval
			period_end = min(_anniversary(start, offset + interval), end) \
				if candidate_month < 9999 * 12 else end
			amount = _period_amount(start, offset, period_end, rent) if rent is not None else None
			rows.append({
				"period_start": period_start.isoformat(),
				"period_end": period_end.isoformat(),
				"due_date": period_start.isoformat(),
				"amount": format(amount, ".2f") if amount is not None else None,
			})
			if amount is not None:
				total += amount
			period_start = period_end
			offset += interval
	return {
		"start_date": start.isoformat(),
		"end_date": end.isoformat(),
		"billing_interval_months": interval,
		"monthly_rent": format(rent, ".2f") if rent is not None else None,
		"proration_basis": PRORATION_BASIS,
		"rows": rows,
		"total": format(total, ".2f") if rent is not None else None,
	}
