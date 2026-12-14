"""The levy lines of a bill added up, for the switch on the bill screen.

Nothing on the folio is posted or changed here. It keeps one levy line for every
night and charge, so voids, splits and the ledger work as before. This only tells
the bill which lines to leave out of its item list, what each levy adds up to and
what it was charged on. Each person turns the combined view on for themselves; the
choice is their user default, so it follows them to any computer."""

from __future__ import annotations

import re
from decimal import Decimal

import frappe
from frappe.utils import cint, flt

from kamra.authz import require_perm
from kamra.folio import VOUCHER_ON_LEVY

USER_KEY = "kamra_bill_levy_combined"

_PERCENT = re.compile(r"(\d+(?:\.\d+)?)%")
_SPLIT = " · split"
# a fixed or per-person levy: there is no percentage to print beside its total
_FIXED = "fixed"


def combined_for_user() -> bool:
	"""Whether this person reads bills with each levy as one total (off unless
	they switched it on)."""
	return bool(cint(frappe.defaults.get_user_default(USER_KEY)))


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def set_combined(combined) -> dict:
	"""Remember this person's choice."""
	frappe.defaults.set_user_default(USER_KEY, "1" if cint(combined) else "0")
	return {"combined": combined_for_user()}


def levy_totals(folio, prop) -> dict | None:
	"""{rows, totals, subtotal}, or None when this bill carries no levy.

	rows: the charge lines folded into the totals. totals: one per levy name, in
	bill order, {label, percent, amount, on}; percent is None where its lines
	don't share one, on lists what the levy was charged on. subtotal is
	everything else on the bill."""
	found = {}  # charge row -> (label, percent, what it was charged on)
	for c in folio.charges:
		line = _levy_line(c, prop)
		if line:
			found[c.name] = line
	# the reversal of a café or banquet service charge goes with that line
	for c in folio.charges:
		if c.get("reversal_of") in found:
			found.setdefault(c.name, found[c.reversal_of])

	voided = {c.reversal_of for c in folio.charges if c.get("reversal_of")}
	groups = {}
	for c in folio.charges:
		if c.name not in found:
			continue
		label, percent, charged_on = found[c.name]
		group = groups.setdefault(label.strip().casefold(), {
			"label": label.strip(), "amount": Decimal(0), "percents": set(),
			"nights": set(), "items": {}})
		group["amount"] += Decimal(str(c.amount or 0))
		# a voided pair stays in the sum (it nets to nothing), not in the note
		if c.get("reversal_of") or c.name in voided:
			continue
		if percent is not None:
			group["percents"].add(percent)
		if charged_on:
			kind, name = charged_on
			if kind == "room":
				group["nights"].add(name)
			else:
				group["items"][charged_on] = group["items"].get(charged_on, 0) + 1

	totals = []
	for group in groups.values():
		on = [{"kind": "room", "nights": len(group["nights"])}] if group["nights"] else []
		on += [{"kind": kind, "name": name, "count": count}
		       for (kind, name), count in group["items"].items()]
		if not on and not round(group["amount"], 6):
			continue
		percents = group["percents"]
		only = next(iter(percents)) if len(percents) == 1 else None
		totals.append({"label": group["label"], "percent": None if only == _FIXED else only,
		               "amount": float(group["amount"]), "on": on})
	if not totals:
		return None
	levied = sum(Decimal(str(t["amount"])) for t in totals)
	return {"rows": [c.name for c in folio.charges if c.name in found], "totals": totals,
	        "subtotal": float(Decimal(str(folio.charges_total or 0)) - levied)}


def _levy_line(c, prop) -> tuple | None:
	"""(levy name, percent, what it was charged on) when this line is a levy or
	a share of one; None for every other line."""
	from kamra.pricing import levy_is_percent

	name = prop.get("room_levy_label") or "Levy"
	text = c.description or ""
	if c.charge_type == "Room Levy":
		head, _sep, rest = text.partition(" · ")
		if c.get("levy_link"):
			return name, _percent(head), ("item", _unsplit(rest or text))
		night = str(c.get("stay_date") or c.posting_date)
		# a later rate change names no percentage: it takes the night's
		percent = _percent(head) if levy_is_percent(prop) else _FIXED
		return name, percent, ("room", night)
	if c.charge_type == "Discount" and text.startswith(VOUCHER_ON_LEVY):
		return name, None, None
	if c.charge_type == "Food & Beverage":
		return _banquet_service_charge(c) or _cafe_service_charge(c)
	return None


def _percent(text: str) -> float | None:
	found = _PERCENT.findall(text)
	return float(found[-1]) if found else None


def _unsplit(text: str) -> str:
	while text.endswith(_SPLIT):
		text = text[: -len(_SPLIT)]
	return text


def _cafe_service_charge(c) -> tuple | None:
	"""A café bill put on a room posts its service charge as a food line, worded
	by POSOrder. The line is matched against what that bill would have written."""
	text = c.description or ""
	for order in re.findall(r"\(([^()]+)\)", text):
		bill = frappe.db.get_value(
			"POS Order", order, ["outlet", "levy_label", "levy_percent"], as_dict=True)
		if not bill:
			continue
		where = bill.outlet.split("-")[-1]
		label = bill.levy_label or "Service charge"
		if text.startswith(f"{where}: {label} {flt(bill.levy_percent):g}% ({order})"):
			return label, flt(bill.levy_percent), ("item", where)
	return None


def _banquet_service_charge(c) -> tuple | None:
	"""The service charge line of a function's bill. Moving or splitting it drops
	its key, so the wording banquet.post_to_folio gave it counts as well."""
	key = c.get("idempotency_key") or ""
	if key.startswith("banquet:") and key.endswith(":service-charge"):
		function = key.split(":")[1]
	else:
		function, _sep, label = _unsplit(c.description or "").partition(" · ")
		if not label or not _PERCENT.search(label):
			return None
	percent = flt(frappe.db.get_value("Venue Booking", function, "service_charge_percent"))
	if not percent:
		return None
	if not key.endswith(":service-charge"):
		wording = "Service charge ({0}%)"
		if label not in (wording.format(f"{percent:g}"), frappe._(wording).format(f"{percent:g}")):
			return None
	return "Service charge", percent, ("banquet", function)
