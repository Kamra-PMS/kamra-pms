"""Call rating for hotel phones: which rate a dialled number gets and what a
call costs. Pure functions (no database) so the desk's "test a number" box,
the posting of a finished call and the tests all use the same rules.

A number is first put in one international form (digits of E.164 without
the "+", read with the property's country) and given a zone from the
numbering plan: Fixed, Mobile, Toll-free, Premium, Other national,
International, or Unknown when it is not a valid number (a short code).
A Phone Rate row applies when its prefix (if any) starts the number, its
zone (if any) is the number's zone, its length limits hold and its line
(if any) is the line the call went out on. The most specific row wins:
longest prefix, then a row naming a zone, then one naming the line, then
the higher priority.

The price of an answered call: the connection fee, plus the initial cost
for the first `initial_seconds`, plus one step price for every started
`step_seconds` after that; never less than the minimum charge; rounded to
the currency's own decimals (three for OMR). Only answered seconds count.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

import phonenumbers

ZONES = ("Fixed", "Mobile", "Toll-free", "Premium", "Other national", "International", "Unknown")

_TYPE_ZONE = {
	phonenumbers.PhoneNumberType.FIXED_LINE: "Fixed",
	phonenumbers.PhoneNumberType.MOBILE: "Mobile",
	phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE: "Mobile",
	phonenumbers.PhoneNumberType.TOLL_FREE: "Toll-free",
	phonenumbers.PhoneNumberType.PREMIUM_RATE: "Premium",
}


@dataclass(frozen=True)
class Number:
	digits: str  # the international form without "+", or the dialled digits when not a valid number
	zone: str
	country: str | None  # the number's region ("OM", "GB"), None when unknown


@dataclass(frozen=True)
class Rate:
	name: str
	label: str
	prefix: str = ""
	zone: str = ""
	line: str = ""
	min_length: int = 0
	max_length: int = 0
	connection_fee: float = 0
	initial_seconds: int = 0
	initial_cost: float = 0
	step_seconds: int = 60
	step_price: float = 0
	minimum_charge: float = 0
	priority: int = 0


def read_number(dialled: str | None, region: str | None) -> Number:
	"""The number in one form and its zone. `region` is the property's
	country ("OM"); a number dialled with 00 or + is read as international."""
	raw = "".join(ch for ch in (dialled or "") if ch.isdigit() or ch == "+")
	if raw.startswith("00"):
		raw = "+" + raw[2:]
	digits = raw.lstrip("+")
	if not digits:
		return Number("", "Unknown", None)
	try:
		parsed = phonenumbers.parse(raw, None if raw.startswith("+") else region)
	except phonenumbers.NumberParseException:
		return Number(digits, "Unknown", None)
	if not phonenumbers.is_valid_number(parsed):
		return Number(digits, "Unknown", None)
	e164 = phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)[1:]
	country = phonenumbers.region_code_for_number(parsed)
	if region and country != region:
		zone = "International"
	else:
		zone = _TYPE_ZONE.get(phonenumbers.number_type(parsed), "Other national")
	return Number(e164, zone, country)


def _applies(rate: Rate, number: Number, line: str | None) -> bool:
	if rate.prefix and not number.digits.startswith(rate.prefix):
		return False
	if rate.zone and rate.zone != number.zone:
		return False
	if rate.line and rate.line != (line or ""):
		return False
	if rate.min_length and len(number.digits) < rate.min_length:
		return False
	if rate.max_length and len(number.digits) > rate.max_length:
		return False
	return True


def match(rates: list[Rate], number: Number, line: str | None = None) -> Rate | None:
	"""The most specific rate that applies, or None."""
	fits = [r for r in rates if _applies(r, number, line)]
	if not fits:
		return None
	return max(fits, key=lambda r: (len(r.prefix), bool(r.zone), bool(r.line), r.priority))


def price(rate: Rate, answered_seconds: int, places: int = 2) -> Decimal:
	"""What an answered call of `answered_seconds` costs under `rate`. An
	unanswered call (0 seconds) costs nothing."""
	seconds = max(int(answered_seconds or 0), 0)
	if seconds == 0:
		return Decimal(0).quantize(Decimal(1).scaleb(-places))
	amount = Decimal(str(rate.connection_fee or 0))
	rest = seconds
	if rate.initial_seconds and rate.initial_seconds > 0:
		amount += Decimal(str(rate.initial_cost or 0))
		rest = max(0, seconds - rate.initial_seconds)
	if rest and rate.step_seconds and rate.step_seconds > 0:
		amount += Decimal(math.ceil(rest / rate.step_seconds)) * Decimal(str(rate.step_price or 0))
	amount = max(amount, Decimal(str(rate.minimum_charge or 0)))
	return amount.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def masked(digits: str) -> str:
	"""A number as staff without the call-detail permission see it: the
	country and the first digits, the last four hidden."""
	return digits[:-4] + "XXXX" if len(digits) > 6 else digits
