"""One line, more than one tax rate.

A bundled supply can be split across rates: German buffet breakfast is the
usual case, 70% at the reduced rate and 30% at the standard rate. The line
stays one line. The tax on it is the sum of the parts, and the invoice tax
summary groups those parts under each rate.

A share is a share of the price the guest pays, tax included: a EUR 20
breakfast is EUR 14 at 7% and EUR 6 at 19%. A line holds its amount before
tax, so the shares are turned into shares of that amount first.
"""

from __future__ import annotations

import json
from decimal import Decimal, ROUND_HALF_UP


def parse_split(raw) -> list[dict]:
	"""Return [{share, rate}, ...] or [] when the line has no split."""
	if not raw:
		return []
	if isinstance(raw, str):
		raw = raw.strip()
		if not raw:
			return []
		raw = json.loads(raw)
	if not isinstance(raw, list) or not raw:
		raise ValueError("A tax split needs at least one rate.")
	parts = []
	for row in raw:
		share = Decimal(str(row.get("share")))
		rate = Decimal(str(row.get("rate")))
		if share <= 0 or rate < 0:
			raise ValueError("Each tax-split share must be above zero.")
		parts.append({"share": share, "rate": rate})
	total = sum((p["share"] for p in parts), Decimal(0))
	if total != Decimal(100):
		raise ValueError("Tax-split shares must add up to 100.")
	return parts


def clean_split(raw, property: str) -> str | None:
	"""Validate a split against the property's country pack. Blank stays blank."""
	if not raw or (isinstance(raw, str) and not raw.strip()):
		return None
	import frappe
	from frappe import _
	try:
		parts = parse_split(raw)
	except (ValueError, TypeError, KeyError) as exc:
		frappe.throw(_("Tax split: {0}").format(str(exc)))
	from kamra.localization import pack_for
	allowed = {float(r) for r in pack_for(property).tax_rate_options(property)}
	for part in parts:
		if float(part["rate"]) not in allowed:
			frappe.throw(_("Tax split rate {0} is not one this property uses.").format(
				float(part["rate"])))
	return dump_split(parts)


def dump_split(parts: list[dict]) -> str:
	return json.dumps(
		[{"share": float(p["share"]), "rate": float(p["rate"])} for p in parts],
		separators=(",", ":"),
	)


def line_split(row) -> list[dict]:
	"""The split a stored line is taxed by. [] when it has none, or when the
	line is billed at 0% for a tax-exempt guest."""
	if float(row.get("tax_exempted_rate") or 0):
		return []
	try:
		return parse_split(row.get("tax_split"))
	except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
		return []


def meal_split(property: str, plan) -> str | None:
	"""The split a meal plan is sold with: the plan's own, else the one its
	country sets for a meal with drinks. None is the food and drink rate."""
	from kamra.localization import charges_no_tax, pack_for
	if charges_no_tax(property):
		return None
	return (plan.get("tax_split") or "").strip() \
		or getattr(pack_for(property), "MEAL_TAX_SPLIT", None)


def meal_rate(property: str, split: str | None) -> Decimal:
	"""The one rate that gives a meal line's tax."""
	from kamra.folio import _fnb_gst
	parts = line_split({"tax_split": split})
	return effective_rate(parts) if parts else Decimal(str(_fnb_gst(property)))


def _net_weights(parts: list[dict]) -> list[Decimal]:
	"""What each share comes to before tax, out of 100 paid."""
	return [p["share"] / (1 + p["rate"] / Decimal(100)) for p in parts]


def effective_rate(parts: list[dict]) -> Decimal:
	"""The single rate that produces the same tax as the split."""
	if not parts:
		return Decimal(0)
	return (Decimal(100) / sum(_net_weights(parts)) - 1) * Decimal(100)


def split_parts(amount, parts: list[dict]) -> list[tuple[Decimal, Decimal, Decimal]]:
	"""[(rate, taxable, tax), ...]. The last share takes the remainder so the
	taxable parts add back to the line amount."""
	amount = Decimal(str(amount or 0))
	out = []
	used = Decimal(0)
	weights = _net_weights(parts)
	for i, part in enumerate(parts):
		if i == len(parts) - 1:
			taxable = amount - used
		else:
			taxable = (amount * weights[i] / sum(weights)).quantize(
				Decimal("0.000001"), rounding=ROUND_HALF_UP)
			used += taxable
		tax = taxable * part["rate"] / Decimal(100)
		out.append((part["rate"], taxable, tax))
	return out


def split_tax(amount, parts: list[dict]) -> Decimal:
	return sum((tax for _rate, _taxable, tax in split_parts(amount, parts)), Decimal(0))
