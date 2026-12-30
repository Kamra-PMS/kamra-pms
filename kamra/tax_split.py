"""One line, more than one tax rate.

A bundled supply can be split across rates: German buffet breakfast is the
usual case, 70% at the reduced rate and 30% at the standard rate. The line
stays one line. The tax on it is the sum of the parts, and the invoice tax
summary groups those parts under each rate.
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
	if not isinstance(raw, list) or len(raw) < 2:
		raise ValueError("A tax split needs at least two rates.")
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


def effective_rate(parts: list[dict]) -> Decimal:
	"""The single rate that produces the same tax as the split."""
	if not parts:
		return Decimal(0)
	return sum((p["share"] * p["rate"] for p in parts), Decimal(0)) / Decimal(100)


def split_parts(amount, parts: list[dict]) -> list[tuple[Decimal, Decimal, Decimal]]:
	"""[(rate, taxable, tax), ...]. The last share takes the remainder so the
	taxable parts add back to the line amount."""
	amount = Decimal(str(amount or 0))
	out = []
	used = Decimal(0)
	for i, part in enumerate(parts):
		if i == len(parts) - 1:
			taxable = amount - used
		else:
			taxable = (amount * part["share"] / Decimal(100)).quantize(
				Decimal("0.000001"), rounding=ROUND_HALF_UP)
			used += taxable
		tax = taxable * part["rate"] / Decimal(100)
		out.append((part["rate"], taxable, tax))
	return out


def split_tax(amount, parts: list[dict]) -> Decimal:
	return sum((tax for _rate, _taxable, tax in split_parts(amount, parts)), Decimal(0))
