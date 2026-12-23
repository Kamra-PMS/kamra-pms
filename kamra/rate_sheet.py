"""The Rate calendar as an Excel sheet: export the prices and stay
restrictions of a date range, change them in Excel, and import the sheet back.

One row per room type and night. The import reads every row, checks it with
the Rate calendar's own checks (kamra.rates) and returns the changes as a
preview; with dry_run=0 it writes them, all or none.

- Price / Percent are the night's Rate calendar price (a one-night Season,
  kamra.rates.set_night_prices). Both blank takes the calendar price away.
- The restriction columns are the night's stay restrictions for every rate
  plan. A change is kept as a one-night Rate Restriction named
  "Sheet · <code> · <night>". A restriction from the Stay restrictions screen
  can only be made stricter here: loosening one is refused with its name.
- A column left out of the sheet keeps what the night has.
"""

from __future__ import annotations

from io import BytesIO

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate

from kamra.authz import assert_property_access, require_perm
from kamra.pricing import price_cache

SHEET_PREFIX = "Sheet · "
MAX_DAYS = 92
MAX_ROWS = 5000
MAX_CHANGES = 2000

ROOM, NAME, DATE, RATE, PRICE, PERCENT = (
	"Room type", "Room type name", "Date", "Selling rate", "Price", "Percent")
# (field, column, kind): "more" = a higher number is stricter, "less" = a lower
# non-zero number is stricter (0 = none), "flag" = on is stricter. The last two
# exist once Rate Restriction has them (#910); a sheet without them is the same.
RESTRICTIONS = (
	("min_nights", "Min nights", "more"),
	("max_nights", "Max nights", "less"),
	("closed_to_arrival", "Closed to arrival", "flag"),
	("closed_to_departure", "Closed to departure", "flag"),
	("stop_sell", "Stop-sell", "flag"),
	("cut_off_hours", "Cut-off hours", "more"),
	("max_advance_days", "Max advance days", "less"),
)


def _restrictions() -> list[tuple[str, str, str]]:
	meta = frappe.get_meta("Rate Restriction")
	return [r for r in RESTRICTIONS if meta.has_field(r[0])]


def _rules(property: str, room_type: str, start, end) -> list:
	"""The every-plan Rate Restrictions of a room type touching [start, end],
	with the fields the sheet shows."""
	return frappe.get_all(
		"Rate Restriction",
		filters={"property": property, "disabled": 0, "room_type": ("in", [room_type, "", None]),
		         "rate_plan": ("in", ["", None]), "start_date": ("<=", end), "end_date": (">=", start)},
		fields=["name", "restriction_name", "room_type", "start_date", "end_date", "days_of_week",
		        *[f for f, _c, _k in _restrictions()]])


def _is_sheet_rule(r, room_type: str, day: str) -> bool:
	return (r.room_type == room_type and str(r.start_date) == day == str(r.end_date)
	        and not r.days_of_week and (r.restriction_name or "").startswith((SHEET_PREFIX, "Calendar · ")))


def _day(rules: list, day: str) -> dict:
	"""The strictest value of each restriction on one night."""
	from kamra.pricing import rules_on

	on = rules_on(rules, day)
	out = {}
	for field, _col, kind in _restrictions():
		values = [cint(r.get(field)) for r in on]
		if kind == "flag":
			out[field] = int(any(values))
		elif kind == "more":
			out[field] = max(values, default=0)
		else:
			out[field] = min([v for v in values if v], default=0)
	return out


def _calendar(property: str, room_type: str, day: str) -> tuple[str | None, float | None]:
	"""The night's Rate calendar price: ("Absolute", price), ("Percent", pct) or (None, None)."""
	from kamra.rates import _calendar_seasons

	found = _calendar_seasons(property, room_type, day)
	if not found:
		return None, None
	kind, value = frappe.db.get_value("Season", found[0].name, ["adjustment_type", "adjustment_value"])
	return kind, flt(value)


@frappe.whitelist(methods=["GET"])
@require_perm("Rate Plan", "view_rates")
@price_cache
def export_rate_sheet(property: str, from_date: str | None = None, days: int = 31):
	"""The Rate calendar from `from_date` (today) for `days` nights (at most
	92), every room type, as an .xlsx to change and import again."""
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	from openpyxl import Workbook
	from openpyxl.styles import Font, PatternFill

	from kamra.pricing import small_group_allows_stay
	from kamra.rates import explain_night

	assert_property_access(property)
	start = getdate(from_date or frappe.utils.nowdate())
	days = max(1, min(cint(days) or 31, MAX_DAYS))
	end = add_days(start, days - 1)
	restrictions = _restrictions()
	headers = [ROOM, NAME, DATE, RATE, PRICE, PERCENT, *[c for _f, c, _k in restrictions]]

	wb = Workbook()
	ws = wb.active
	ws.title = "Rates"
	ws.append(headers)
	for cell in ws[1]:
		cell.font = Font(bold=True, color="FFFFFF")
		cell.fill = PatternFill("solid", fgColor="0F766E")
	ws.freeze_panes = "A2"
	for rt in frappe.get_all("Room Type", filters={"property": property, "disabled": 0},
	                         fields=["name"], order_by="base_price asc"):
		doc = frappe.get_doc("Room Type", rt.name)
		rules = _rules(property, rt.name, start, end)
		for i in range(days):
			day = add_days(start, i)
			night = explain_night(property, doc, day,
			                      small_ok=small_group_allows_stay(doc, day, add_days(day, 1)))
			kind, value = _calendar(property, rt.name, str(day))
			held = _day(rules, str(day))
			ws.append([doc.room_type_code, doc.room_type_name, day, round(night["rate"], digits),
			           value if kind == "Absolute" else None, value if kind == "Percent" else None,
			           *[("Yes" if held[f] else None) if k == "flag" else (held[f] or None)
			             for f, _c, k in restrictions]])
			ws.cell(row=ws.max_row, column=3).number_format = "yyyy-mm-dd"
	for col, width in zip("ABCDEFGHIJKLM", (12, 24, 12, 13, 10, 9, 11, 11, 17, 19, 10, 13, 16), strict=False):
		ws.column_dimensions[col].width = width

	notes = wb.create_sheet("How to use")
	for line in (
		"Change Price, Percent or the restriction columns, then import the sheet on the Rate calendar.",
		"Selling rate is what the night sells for now, for two adults. It is not read back.",
		"Price: the night's own price, final, as on the Rate calendar. Percent: a change on the base price.",
		"Give a Price or a Percent, not both. Leave both blank to take the calendar price away.",
		"Flags: Yes, or blank. Numbers: blank or 0 means none.",
		"A restriction from the Stay restrictions screen can only be made stricter here.",
		"Delete a column to leave it as it is. Do not change Room type or Date.",
	):
		notes.append([line])
	notes.column_dimensions["A"].width = 100

	buf = BytesIO()
	wb.save(buf)
	frappe.response["filename"] = f"rates-{start}-to-{end}.xlsx"
	frappe.response["filecontent"] = buf.getvalue()
	frappe.response["type"] = "binary"


def _blank(v) -> bool:
	return v is None or (isinstance(v, str) and not v.strip())


def _flag(v) -> int:
	if _blank(v):
		return 0
	text = str(v).strip().lower()
	if text in ("yes", "y", "1", "true", "x"):
		return 1
	if text not in ("no", "n", "0", "false"):
		frappe.throw(_("Write Yes or leave it blank, not {0}.").format(v), frappe.ValidationError)
	return 0


def _count(v) -> int:
	if _blank(v):
		return 0
	try:
		n = float(str(v).strip())
	except ValueError:
		n = -1
	if n < 0 or n != int(n):
		frappe.throw(_("{0} is not a whole number of 0 or more.").format(v), frappe.ValidationError)
	return int(n)


def _shown(kind, value):
	if kind is None:
		return None
	return f"{value:g}%" if kind == "Percent" else value


def _read_row(property: str, cols: dict, row: list, codes: dict, cache: dict) -> dict:
	"""One sheet row checked against the night as it is: what would change."""
	from kamra.rates import _assert_allowed_rates, _assert_priceable_dates, _checked_price, _percent

	cell = lambda col: row[cols[col]] if col in cols and cols[col] < len(row) else None  # noqa: E731
	code = str(cell(ROOM) or "").strip()
	room_type = codes.get(code.upper())
	if not room_type:
		frappe.throw(_("No room type {0} at this property.").format(code or "-"), frappe.ValidationError)
	try:
		day = str(getdate(cell(DATE)))
	except Exception:
		day = None
	if not day or _blank(cell(DATE)):
		frappe.throw(_("{0} is not a date.").format(cell(DATE)), frappe.ValidationError)
	out = {"room_type": room_type, "code": code, "date": day, "price": None, "restriction": None, "changes": []}

	# the calendar price
	kind, value = _calendar(property, room_type, day)
	if PRICE in cols or PERCENT in cols:
		price, pct = cell(PRICE), cell(PERCENT)
		if not _blank(price) and not _blank(pct):
			frappe.throw(_("Give a Price or a Percent, not both."), frappe.ValidationError)
		want = (kind, value)
		if not _blank(price):
			want = ("Absolute", _checked_price(day, price))
		elif not _blank(pct):
			want = ("Percent", float(_percent(pct)))
		elif (kind == "Absolute" and PRICE in cols) or (kind == "Percent" and PERCENT in cols):
			want = (None, None)
		if want[0] != kind or abs(flt(want[1]) - flt(value)) > 1e-9:
			picked = [(room_type, day)]
			_assert_priceable_dates(property, picked)
			if want[0]:
				_assert_allowed_rates(property, picked, [want])
			out["price"] = want
			percent = want[0] == "Percent" or (want[0] is None and kind == "Percent")
			out["changes"].append({"field": PERCENT if percent else PRICE,
			                       "from": _shown(kind, value), "to": _shown(*want)})

	# the stay restrictions
	restrictions = [r for r in _restrictions() if r[1] in cols]
	if restrictions:
		key = (room_type, day)
		if key not in cache:
			cache[key] = _rules(property, room_type, day, day)
		rules = cache[key]
		own = [r for r in rules if _is_sheet_rule(r, room_type, day)]
		other = [r for r in rules if r not in own]
		now, floor = _day(rules, day), _day(other, day)
		want = dict(now)
		for field, col, kind_ in restrictions:
			want[field] = _flag(cell(col)) if kind_ == "flag" else _count(cell(col))
		if want != now:
			for field, col, kind_ in restrictions:
				w, f = want[field], floor[field]
				looser = (w < f if kind_ in ("flag", "more")
				          else bool(f) and (not w or w > f))
				if looser:
					names = ", ".join(sorted({r.restriction_name or r.name for r in other
					                          if cint(r.get(field))}))
					frappe.throw(_("{0} comes from the stay restriction {1}. Change it on the Stay restrictions screen.")
					             .format(_(col), names), frappe.ValidationError)
			_assert_priceable_dates(property, [(room_type, day)])
			# the night's own record holds what is stricter than the rest
			mine = {f: (want[f] if want[f] != floor[f] else 0) for f, _c, _k in _restrictions()}
			out["restriction"] = {"own": own, "values": mine}
			out["changes"] += [{"field": col, "from": now[f], "to": want[f]}
			                   for f, col, _k in restrictions if want[f] != now[f]]
	return out


def _write_restriction(property: str, room_type: str, code: str, day: str, own: list, values: dict) -> None:
	keep = own[0].name if own else None
	for extra in own[1:]:
		frappe.delete_doc("Rate Restriction", extra.name, ignore_permissions=True)
	if not any(values.values()):
		if keep:
			frappe.delete_doc("Rate Restriction", keep, ignore_permissions=True)
		return
	doc = frappe.get_doc("Rate Restriction", keep) if keep else frappe.get_doc({
		"doctype": "Rate Restriction", "property": property, "room_type": room_type,
		"restriction_name": f"{SHEET_PREFIX}{code} · {day}", "start_date": day, "end_date": day})
	doc.update(values)
	# the caller holds set_rates and may add stay restrictions (checked above)
	doc.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
@require_perm("Rate Plan", "set_rates")
def import_rate_sheet(property: str, dry_run: int = 1) -> dict:
	"""Read an exported rate sheet (.xlsx or .csv, the first sheet) and return
	what it changes: {"rows", "changes": [{row, room_type, date, field, from,
	to}], "errors": [{row, error}]}. Rows count as in Excel (the header is 1).
	dry_run=0 writes the changes when there is no error, all or none."""
	from kamra.room_assets import _read_rows

	assert_property_access(property)
	req = getattr(frappe.local, "request", None)
	files = getattr(req, "files", {}) if req else {}
	if "file" not in files:
		frappe.throw(_("No file uploaded."))
	f = files["file"]
	content = f.stream.read()
	if len(content) > 5 * 1024 * 1024:
		frappe.throw(_("Keep the file under 5 MB."))
	return apply_rate_sheet(property, _read_rows(f.filename, content), dry_run=cint(dry_run))


def apply_rate_sheet(property: str, rows: list[list], dry_run: int = 1) -> dict:
	from kamra.rates import _clear_night, _save_season
	from kamra.savings import log_action

	if not rows:
		frappe.throw(_("The sheet is empty."))
	cols = {str(h).strip().lower(): i for i, h in enumerate(rows[0]) if not _blank(h)}
	known = (ROOM, DATE, PRICE, PERCENT, *[c for _f, c, _k in _restrictions()])
	cols = {name: cols[name.lower()] for name in known if name.lower() in cols}
	if ROOM not in cols or DATE not in cols:
		frappe.throw(_("The sheet needs the Room type and Date columns of an exported rate sheet."))
	body = [(n, r) for n, r in enumerate(rows[1:], start=2) if any(not _blank(v) for v in r)]
	if len(body) > MAX_ROWS:
		frappe.throw(_("Import at most {0} rows at once.").format(MAX_ROWS))
	codes = {}
	for rt in frappe.get_all("Room Type", filters={"property": property}, fields=["name", "room_type_code"]):
		codes[(rt.room_type_code or "").upper()] = rt.name

	checked, changes, errors, seen, cache = [], [], [], {}, {}
	for n, row in body:
		try:
			out = _read_row(property, cols, list(row), codes, cache)
			key = (out["room_type"], out["date"])
			if key in seen:
				frappe.throw(_("Row {0} already has {1} on {2}.").format(seen[key], out["code"], out["date"]),
				             frappe.ValidationError)
			seen[key] = n
		except frappe.ValidationError as e:
			errors.append({"row": n, "error": str(e)})
			continue
		if out["changes"]:
			checked.append(out)
			changes += [{"row": n, "room_type": out["code"], "date": out["date"], **c} for c in out["changes"]]
	frappe.clear_messages()
	if checked and any(c["restriction"] for c in checked) and not frappe.has_permission(
			"Rate Restriction", "create", ignore_share_permissions=True):
		errors.append({"row": 0, "error": _("Not permitted to add stay restrictions.")})
	if len(changes) > MAX_CHANGES:
		errors.append({"row": 0, "error": _("Change at most {0} values at once.").format(MAX_CHANGES)})
	result = {"rows": len(body), "changes": changes, "errors": errors, "applied": False}
	if dry_run or errors or not changes:
		return result

	for out in checked:
		room_type, day = out["room_type"], out["date"]
		if out["price"]:
			kind, value = out["price"]
			if kind:
				_save_season(property, room_type, day, kind, value)
			else:
				_clear_night(property, room_type, day)
		if out["restriction"]:
			_write_restriction(property, room_type, out["code"], day,
			                   out["restriction"]["own"], out["restriction"]["values"])
	log_action("rate_sheet_imported", property=property,
	           rationale=f"{len(changes)} values on {len(checked)} nights from a rate sheet")
	result["applied"] = True
	return result
