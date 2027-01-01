"""A package sold as one choice and billed as its component lines.

A hotel can sell breakfast once and still print food and drinks apart,
each at its own tax rate. Shares are of the price the guest pays. The
last component takes the remainder so the parts add back to that price
to the cent (or the currency's own unit).

A meal plan or a POS menu item carries the components. Blank means the
item is sold as it is today: one line, one rate, unless a country pack
suggests a meal package (Germany: food and drinks on a buffet).
"""

from __future__ import annotations

import json
from decimal import Decimal, ROUND_HALF_UP


def parse_components(raw) -> list[dict]:
	"""[{label, share, rate, menu_item?}, ...] or [] when there is no package."""
	if not raw:
		return []
	if isinstance(raw, str):
		raw = raw.strip()
		if not raw:
			return []
		raw = json.loads(raw)
	if not isinstance(raw, list) or not raw:
		raise ValueError("A package needs at least one component.")
	parts = []
	for row in raw:
		if not isinstance(row, dict):
			raise ValueError("Each package component is a name, a share and a tax rate.")
		label = str(row.get("label") or "").strip()
		share = Decimal(str(row.get("share")))
		rate = Decimal(str(row.get("rate")))
		if not label:
			raise ValueError("Each package component needs a name for the invoice.")
		if share <= 0 or rate < 0:
			raise ValueError("Each package share must be above zero.")
		part = {"label": label, "share": share, "rate": rate}
		menu_item = (row.get("menu_item") or "").strip() if isinstance(row.get("menu_item"), str) \
			else row.get("menu_item")
		if menu_item:
			part["menu_item"] = menu_item
		parts.append(part)
	total = sum((p["share"] for p in parts), Decimal(0))
	if total != Decimal(100):
		raise ValueError("Package shares must add up to 100.")
	return parts


def dump_components(parts: list[dict]) -> str:
	out = []
	for p in parts:
		row = {"label": p["label"], "share": float(p["share"]), "rate": float(p["rate"])}
		if p.get("menu_item"):
			row["menu_item"] = p["menu_item"]
		out.append(row)
	return json.dumps(out, separators=(",", ":"))


def clean_components(raw, property: str) -> str | None:
	"""Validate components against the property's country pack. Blank stays blank."""
	if not raw or (isinstance(raw, str) and not raw.strip()):
		return None
	import frappe
	from frappe import _
	try:
		parts = parse_components(raw)
	except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
		frappe.throw(_("Package: {0}").format(str(exc)))
	from kamra.localization import pack_for
	allowed = {float(r) for r in pack_for(property).tax_rate_options(property)}
	for part in parts:
		if float(part["rate"]) not in allowed:
			frappe.throw(_("Package tax rate {0} is not one this property uses.").format(
				float(part["rate"])))
		if part.get("menu_item"):
			owner = frappe.db.get_value("Menu Item", part["menu_item"], "property")
			if owner != property:
				frappe.throw(_("Package component {0} is not a menu item of this property.")
				             .format(part["label"]))
	return dump_components(parts)


def components_of(row) -> list[dict]:
	try:
		return parse_components(row.get("package_components") if hasattr(row, "get")
		                        else None)
	except (ValueError, TypeError, KeyError, AttributeError, json.JSONDecodeError):
		return []


def meal_package(property: str, plan) -> str | None:
	"""The package a meal plan is sold as: the plan's own, else the one its
	country suggests for a meal with drinks. None is one meal line."""
	from kamra.localization import charges_no_tax, pack_for
	if charges_no_tax(property):
		return None
	own = (plan.get("package_components") or "").strip() if plan else ""
	if own:
		return own
	pack = pack_for(property)
	suggested = getattr(pack, "MEAL_PACKAGE", None)
	split = (plan.get("tax_split") or "").strip() if plan else ""
	if split and suggested:
		# a hotel that already set a one-line split still gets invoice lines
		return dump_components(_from_split(split, plan, suggested))
	if split:
		return None  # one-line tax split, as before
	return suggested or None


def _from_split(split: str, plan, suggested: str) -> list[dict]:
	from kamra.tax_split import parse_split
	parts = parse_split(split)
	labels = parse_components(suggested)
	base = (plan.get("label") or plan.get("code") or "Meal") if plan else "Meal"
	out = []
	for i, part in enumerate(parts):
		label = labels[i]["label"] if i < len(labels) and len(parts) == len(labels) \
			else f"{base} {float(part['rate']):g}%"
		out.append({"label": label, "share": part["share"], "rate": part["rate"]})
	return out


def allocate_gross(total, parts: list[dict], digits: int = 2) -> list[Decimal]:
	"""Gross amounts that add back to `total`. The last component takes the rest."""
	total = Decimal(str(total or 0))
	quantum = Decimal("1").scaleb(-int(digits))
	out = []
	used = Decimal(0)
	for i, part in enumerate(parts):
		if i == len(parts) - 1:
			gross = (total - used).quantize(quantum, rounding=ROUND_HALF_UP)
		else:
			gross = (total * part["share"] / Decimal(100)).quantize(
				quantum, rounding=ROUND_HALF_UP)
			used += gross
		out.append(gross)
	return out


def split_nets(grosses: list[Decimal], parts: list[dict],
               tax_included: bool) -> list[tuple[Decimal, Decimal, Decimal]]:
	"""[(net, rate, gross), ...] for posting. Tax-included prices keep 6
	decimals on the net so the line total comes back to the gross."""
	out = []
	for gross, part in zip(grosses, parts):
		rate = part["rate"]
		if tax_included and rate:
			net = (gross / (1 + rate / Decimal(100))).quantize(
				Decimal("0.000001"), rounding=ROUND_HALF_UP)
		else:
			net = gross
		out.append((net, rate, gross))
	return out


def package_nets(property: str, price, parts: list[dict], reading: dict | None = None
                 ) -> list[tuple[dict, Decimal]]:
	"""Each component's amount before tax for one package sold at `price`."""
	from kamra.ledger import calc_digits
	from kamra.pricing import extra_reading
	reading = reading or extra_reading(property)
	digits = calc_digits(property)
	price = Decimal(str(price or 0))
	if reading.get("tax_included"):
		grosses = allocate_gross(price, parts, digits)
		return [(part, net) for part, (net, _rate, _gross)
		        in zip(parts, split_nets(grosses, parts, True))]
	# tax on top: the typed price is the net. Shares are of the gross the
	# guest pays, so each component's net is its gross share with the tax out.
	weights = [p["share"] / (1 + p["rate"] / Decimal(100)) for p in parts]
	weight = sum(weights) or Decimal(1)
	used = Decimal(0)
	out = []
	for i, part in enumerate(parts):
		if i == len(parts) - 1:
			net = (price - used).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
		else:
			net = (price * weights[i] / weight).quantize(
				Decimal("0.000001"), rounding=ROUND_HALF_UP)
			used += net
		out.append((part, net))
	return out


def meal_night_package_net(property: str, plan, adults, children,
                           reading: dict | None = None) -> Decimal | None:
	"""Sum of the package components' nets, or None when the plan is not a package."""
	raw = meal_package(property, plan)
	if not raw:
		return None
	parts = parse_components(raw)
	price = (int(adults or 0) * Decimal(str(plan.get("price_per_adult") or 0))
	         + int(children or 0) * Decimal(str(plan.get("price_per_child") or 0)))
	return sum((net for _part, net in package_nets(property, price, parts, reading)),
	           Decimal(0))


def split_locked_net(net, parts: list[dict]) -> list[tuple[dict, Decimal]]:
	"""Split a stored meal net across components. Last component takes the rest."""
	net = Decimal(str(net or 0))
	weights = [p["share"] / (1 + p["rate"] / Decimal(100)) for p in parts]
	weight = sum(weights) or Decimal(1)
	used = Decimal(0)
	out = []
	for i, part in enumerate(parts):
		if i == len(parts) - 1:
			piece = (net - used).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
		else:
			piece = (net * weights[i] / weight).quantize(
				Decimal("0.000001"), rounding=ROUND_HALF_UP)
			used += piece
		out.append((part, piece))
	return out


def locked_package(property: str, plan, locked_raw=None) -> list[dict]:
	"""Components locked on the night, else the plan as it is sold now."""
	if locked_raw:
		try:
			return parse_components(locked_raw)
		except (ValueError, TypeError, KeyError, json.JSONDecodeError):
			pass
	raw = meal_package(property, plan) if plan else None
	return parse_components(raw) if raw else []
