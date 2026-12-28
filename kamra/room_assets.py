"""Room assets: what each room holds, counted by housekeeping, checked at checkout.

A hotel keeps its own list of room items (bed sheet, TV remote, bath towel…)
in its own groups, and how many of each every room has - the same rooms x
items sheet a hotel keeps on paper or in Excel, which can be imported as is.
Nothing here is fixed: items, groups, counts and which rooms are on the
sheet are the hotel's. Adding an item says where it goes - every room of a
room type, or single rooms - and how many; a room is on the sheet once it
holds items, and it can be taken off again.

Housekeeping counts a room (from the phone or the board), usually as the
guest leaves. A count below the sheet is a missing item; at checkout the desk
sees it in red, calls the guest, ticks that it is confirmed and decides
whether to charge, typing the amount. A charge goes on the bill as
"Stolen / Damaged Items" through post_stay_charge, like any other charge.
Items carry no price: the desk decides the amount each time.

Every write goes through this module (the doctypes refuse any other path).
"""

from __future__ import annotations

import csv
import io
import json
import re

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, get_datetime, now_datetime, nowdate

from kamra import room_alerts
from kamra.activity import log_row
from kamra.authz import assert_property_access, require_perm

CHARGE_TYPE = "Stolen / Damaged Items"
# sheet columns that are notes about the room, not things in it
_NOT_ITEMS = {"remark", "remarks", "note", "notes", "verification", "comments", "comment",
              "status", "checked by", "date", "signature", "sl no", "s no", "sno", "roll no"}
_NO = {"no", "n", "nil", "none", "-", "x", "missing", "na", "n/a"}
_YES = {"yes", "y", "ok", "present", "available"}
MAX_ITEMS = 300
MAX_COUNT = 999


def _room_list(rooms) -> str:
	numbers = sorted(frappe.get_all("Room", {"name": ("in", list(rooms))}, pluck="room_number"))
	return ", ".join(numbers[:20]) + (f" and {len(numbers) - 20} more" if len(numbers) > 20 else "")


def _save(doc, insert: bool = False):
	doc.flags.kamra_room_assets = True
	if insert:
		return doc.insert(ignore_permissions=True)
	return doc.save(ignore_permissions=True)


def _room_key(number: str):
	"""Room numbers in reading order: 9 before 10, A2 before A10."""
	return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", str(number or ""))]


def _items(property: str) -> list[dict]:
	return frappe.get_all(
		"Room Asset Item", filters={"property": property, "disabled": 0},
		fields=["name", "item_name", "group_name", "sort_order"],
		order_by="sort_order asc, creation asc", limit_page_length=0)


def _rooms(property: str) -> list[dict]:
	rooms = frappe.get_all("Room", filters={"property": property},
	                       fields=["name", "room_number", "room_type", "floor"],
	                       limit_page_length=0)
	return sorted(rooms, key=lambda r: _room_key(r.room_number))


def _sheet_rooms(property: str) -> list[dict]:
	"""The rooms the hotel put on the sheet, in room order."""
	on = set(frappe.get_all("Room Asset Room", filters={"property": property},
	                        pluck="room", limit_page_length=0))
	return [r for r in _rooms(property) if r.name in on]


def _on_sheet(room: str) -> bool:
	return bool(frappe.db.exists("Room Asset Room", {"room": room}))


def _quantities(property: str) -> dict[str, dict[str, int]]:
	out: dict[str, dict[str, int]] = {}
	for r in frappe.get_all("Room Asset", filters={"property": property},
	                        fields=["room", "item", "quantity"], limit_page_length=0):
		out.setdefault(r.room, {})[r.item] = cint(r.quantity)
	return out


def _can(doctype: str, ptype: str) -> bool:
	return bool(frappe.has_permission(doctype, ptype, ignore_share_permissions=True))


def _count(value, what: str) -> int:
	"""A whole number of things, 0 to MAX_COUNT."""
	try:
		n = float(value)
	except (TypeError, ValueError):
		frappe.throw(_("{0}: type a whole number.").format(what))
	if n != int(n) or n < 0 or n > MAX_COUNT:
		frappe.throw(_("{0}: type a whole number from 0 to {1}.").format(what, MAX_COUNT))
	return int(n)


def _loads(value):
	return json.loads(value) if isinstance(value, str) else value


# ── the sheet ────────────────────────────────────────────────────────────────

@frappe.whitelist()
@require_perm("Housekeeping Task", "do_housekeeping")
def asset_sheet(property: str):
	"""The rooms x items sheet: every item in its group, every room with how
	many of each it holds, and each room's last count (what was short)."""
	assert_property_access(property)
	items = _items(property)
	every = _rooms(property)
	rooms = _sheet_rooms(property)
	on = {r.name for r in rooms}
	last: dict[str, dict] = {}
	counts = frappe.get_all(
		"Room Asset Count", filters={"property": property},
		fields=["name", "room", "status", "counted_by", "counted_on"],
		order_by="counted_on desc", limit_page_length=0)
	for c in counts:
		last.setdefault(c.room, c)
	if last:
		names = [c.name for c in last.values()]
		for line in frappe.get_all(
				"Room Asset Count Line",
				filters={"parenttype": "Room Asset Count", "parent": ("in", names), "short": (">", 0)},
				fields=["parent", "item", "short", "decision"], limit_page_length=0):
			for c in last.values():
				if c.name == line.parent:
					c.setdefault("short", {})[line.item] = line.short
	users = {c.counted_by for c in last.values() if c.counted_by}
	full = dict(frappe.get_all("User", filters={"name": ("in", list(users) or [""])},
	                           fields=["name", "full_name"], as_list=True))
	for c in last.values():
		c["counted_by_name"] = full.get(c.counted_by) or c.counted_by
		c.setdefault("short", {})
	last = {room: c for room, c in last.items() if room in on}
	return {
		"items": items,
		"rooms": rooms,
		# every room, to pick where an item goes
		"all_rooms": every,
		"to_count": _to_count(property, rooms),
		"room_types": frappe.get_all(
			"Room Type", filters={"name": ("in", list({r.room_type for r in every if r.room_type}) or [""])},
			fields=["name", "room_type_name"], order_by="room_type_name asc"),
		"quantities": _quantities(property),
		"last_count": last,
		# room -> its guest's stay; only these rooms can be checked
		"stays": _stays([r.name for r in rooms]),
		"can_edit": _can("Property", "configure"),
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure", scope={"item": "Room Asset Item"})
def save_asset_item(property: str, item_name: str, group_name: str = "",
                    item: str | None = None, quantity=None, rooms=None,
                    room_type: str | None = None):
	"""Add an item to the hotel's list, or rename it / move it to another
	group, and put `quantity` of it in every room of `room_type` and/or the
	`rooms` listed. Those rooms join the sheet."""
	assert_property_access(property)
	item_name = re.sub(r"\s+", " ", (item_name or "")).strip()[:140]
	group_name = re.sub(r"\s+", " ", (group_name or "")).strip()[:140]
	if not item_name:
		frappe.throw(_("Give the item a name."))
	same = frappe.get_all("Room Asset Item", filters={"property": property, "disabled": 0},
	                      fields=["name", "item_name"], limit_page_length=0)
	if any(s.item_name.lower() == item_name.lower() and s.name != item for s in same):
		frappe.throw(_("{0} is already on the list.").format(item_name))
	if item:
		doc = frappe.get_doc("Room Asset Item", item)
		if doc.property != property:
			frappe.throw(_("That item is not at this property."))
		doc.update({"item_name": item_name, "group_name": group_name})
		_save(doc)
		return {"item": doc.name, "rooms": _place(property, doc, quantity, rooms, room_type)}
	if len(same) >= MAX_ITEMS:
		frappe.throw(_("A hotel can list up to {0} room items.").format(MAX_ITEMS))
	order = frappe.db.sql("select max(sort_order) from `tabRoom Asset Item` where property=%s",
	                      property)[0][0]
	doc = _save(frappe.get_doc({
		"doctype": "Room Asset Item", "property": property, "item_name": item_name,
		"group_name": group_name, "sort_order": cint(order) + 1,
	}), insert=True)
	return {"item": doc.name, "rooms": _place(property, doc, quantity, rooms, room_type)}


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def add_asset_items(property: str, items, rooms=None, room_type: str | None = None):
	"""Add several items at once into the same rooms: items = [{item_name,
	group_name, quantity}]. All or nothing - one bad row (a name already on
	the list, a missing count) saves none of them."""
	assert_property_access(property)
	items = _loads(items) or []
	if not isinstance(items, list) or not items:
		frappe.throw(_("Add at least one item."))
	if len(items) > 100:
		frappe.throw(_("Add up to 100 items at a time."))
	names = [re.sub(r"\s+", " ", str((i or {}).get("item_name") or "")).strip().lower() for i in items]
	dup = next((n for n in names if n and names.count(n) > 1), None)
	if dup:
		frappe.throw(_("{0} is in the list twice.").format(dup))
	if not (_loads(rooms) or room_type):
		frappe.throw(_("Pick a room type or rooms for these items."))
	added = []
	for i in items:
		out = save_asset_item(property, i.get("item_name"), i.get("group_name") or "",
		                      quantity=i.get("quantity"), rooms=rooms, room_type=room_type)
		added.append(out["item"])
	return {"items": added}


def _place(property: str, item, quantity, rooms, room_type) -> int:
	"""Put `quantity` of an item in the rooms picked (single rooms and/or
	every room of a room type); they join the sheet. Returns how many."""
	wanted = set(_loads(rooms) or [])
	every = {r.name: r for r in _rooms(property)}
	if room_type:
		of_type = {n for n, r in every.items() if r.room_type == room_type}
		if not of_type:
			frappe.throw(_("That room type has no rooms here."))
		wanted |= of_type
	if not wanted:
		return 0
	if any(r not in every for r in wanted):
		frappe.throw(_("That room is not at this property."))
	if quantity in (None, ""):
		frappe.throw(_("Say how many {0} go in each room.").format(item.item_name))
	qty = _count(quantity, item.item_name)
	for name in wanted:
		_add_to_sheet(property, name)
		_set_quantity(property, name, item.name, qty)
	log_row("room_items_set", "Room Asset Item", item.name, property,
	        f"{qty} × {item.item_name} in {len(wanted)} room(s): {_room_list(wanted)}")
	return len(wanted)


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure", scope={"item": "Room Asset Item"})
def remove_asset_item(item: str):
	"""Take an item off the sheet. Past counts keep it."""
	doc = frappe.get_doc("Room Asset Item", item)
	assert_property_access(doc.property)
	doc.disabled = 1
	_save(doc)
	return {"item": doc.name}


def _set_quantity(property: str, room: str, item: str, qty: int) -> bool:
	"""Set one cell of the sheet; True when it changed."""
	name = frappe.db.get_value("Room Asset", {"room": room, "item": item})
	if name:
		doc = frappe.get_doc("Room Asset", name)
		if cint(doc.quantity) == qty:
			return False
		doc.quantity = qty
		_save(doc)
		return True
	if not qty:
		return False
	_save(frappe.get_doc({"doctype": "Room Asset", "property": property, "room": room,
	                      "item": item, "quantity": qty}), insert=True)
	return True


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def set_room_assets(property: str, changes):
	"""Save edited cells of the sheet: [{room, item, quantity}]."""
	assert_property_access(property)
	changes = _loads(changes) or []
	if not isinstance(changes, list) or len(changes) > 20000:
		frappe.throw(_("Nothing to save."))
	rooms = {r.name: r.room_number for r in _sheet_rooms(property)}
	items = {i.name: i.item_name for i in _items(property)}
	changed, said = 0, []
	for c in changes:
		room, item = (c or {}).get("room"), (c or {}).get("item")
		if room not in rooms:
			frappe.throw(_("That room is not on the Room Assets sheet."))
		if item not in items:
			frappe.throw(_("That item is not on this property's list."))
		qty = _count(c.get("quantity"), items[item])
		if _set_quantity(property, room, item, qty):
			changed += 1
			said.append(f"{rooms[room]} {items[item]} {qty}")
	if changed:
		log_row("room_items_set", "Property", property, property,
		        ", ".join(said[:20]) + (f" and {changed - 20} more" if changed > 20 else ""))
	return {"changed": changed}


def _add_to_sheet(property: str, room: str) -> bool:
	if _on_sheet(room):
		return False
	_save(frappe.get_doc({"doctype": "Room Asset Room", "property": property, "room": room}),
	      insert=True)
	return True


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def remove_asset_room(room: str):
	"""Take a room off the sheet with its counts. Past counts are kept."""
	property = frappe.db.get_value("Room", room, "property")
	if not property:
		frappe.throw(_("Room not found."))
	assert_property_access(property)
	for name in frappe.get_all("Room Asset Room", filters={"room": room}, pluck="name"):
		frappe.delete_doc("Room Asset Room", name, ignore_permissions=True)
	for name in frappe.get_all("Room Asset", filters={"room": room}, pluck="name"):
		frappe.delete_doc("Room Asset", name, ignore_permissions=True)
	log_row("room_items_removed", "Room", room, property,
	        f"Room {_room_list([room])} taken off the room items sheet")
	return {"room": room}


# ── importing the hotel's own sheet ──────────────────────────────────────────

def _cell(value) -> str:
	return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def _quantity_in(value) -> int | None:
	"""What a sheet cell says is in the room: a number, YES (1) or NO (0).
	None for a blank or anything else."""
	if value is None or value == "":
		return None
	if isinstance(value, bool):
		return int(value)
	if isinstance(value, (int, float)):
		return int(value) if value >= 0 and value == int(value) and value <= MAX_COUNT else None
	s = _cell(value).lower()
	if s in _NO:
		return 0
	if s in _YES:
		return 1
	if re.fullmatch(r"\d{1,3}", s):
		return int(s)
	return None


def _room_number(value) -> str:
	if isinstance(value, float) and value == int(value):
		value = int(value)
	return _cell(value)


def parse_sheet(rows: list[list], room_numbers: set[str]) -> dict:
	"""Read a rooms x items sheet laid out like a hotel's checklist: a row
	of item names (with group names in the row above it, merged across their
	items), then one row per room starting with its room number. Returns
	{items: [(name, group)], cells: {room_number: {item_name: qty}},
	 unknown_rooms: [...]}. Notes columns (Remarks…) and empty columns are
	left out."""
	rows = [list(r) for r in rows]
	first_room = next((i for i, r in enumerate(rows)
	                   if r and _room_number(r[0]) in room_numbers), None)
	if first_room is None:
		frappe.throw(_("No row in the file starts with one of this hotel's room numbers."))
	header_at = next((i for i in range(first_room - 1, -1, -1)
	                  if sum(1 for v in rows[i][1:] if _cell(v)) >= 1), None)
	if header_at is None:
		frappe.throw(_("Put the item names in the row above the first room."))
	header = rows[header_at]
	above = rows[header_at - 1] if header_at > 0 else []
	group, groups = "", []
	for col in range(len(header)):
		g = _cell(above[col]) if col < len(above) else ""
		if col > 0 and g:
			group = g
		groups.append(group)
	body = []
	for r in rows[first_room:]:
		num = _room_number(r[0]) if r else ""
		if num:
			body.append((num, r))
	items, cells, unknown = [], {}, []
	for col in range(1, len(header)):
		name = _cell(header[col])
		if not name or name.lower().rstrip(".") in _NOT_ITEMS:
			continue
		values = {num: _quantity_in(r[col] if col < len(r) else None)
		          for num, r in body if num in room_numbers}
		if all(v is None for v in values.values()):
			continue
		grp = groups[col] if groups[col].lower() not in _NOT_ITEMS else ""
		if any(n.lower() == name.lower() for n, _g in items):
			continue
		items.append((name[:140], grp[:140]))
		for num, v in values.items():
			if v is not None:
				cells.setdefault(num, {})[name[:140]] = v
	unknown = sorted({num for num, _r in body if num not in room_numbers
	                  and re.fullmatch(r"[A-Za-z]?\d+[A-Za-z]?", num)}, key=_room_key)
	if not items:
		frappe.throw(_("No item columns with counts were found in the file."))
	return {"items": items, "cells": cells, "unknown_rooms": unknown}


def _read_rows(filename: str, content: bytes) -> list[list]:
	name = (filename or "").lower()
	if name.endswith(".csv"):
		text = content.decode("utf-8-sig", errors="replace")
		return [row for row in csv.reader(io.StringIO(text))]
	if not name.endswith((".xlsx", ".xlsm")):
		frappe.throw(_("Upload the sheet as .xlsx or .csv."))
	from openpyxl import load_workbook
	try:
		wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
	except Exception:
		frappe.throw(_("That file could not be read as an Excel sheet."))
	ws = wb.worksheets[0]
	return [list(r) for r in ws.iter_rows(values_only=True, max_row=2000, max_col=400)]


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def import_asset_sheet(property: str):
	"""Fill the sheet from the hotel's own Excel/CSV checklist (the first
	sheet in the file). Items are matched by name; a new name becomes a new
	item. Rooms are matched by room number."""
	assert_property_access(property)
	req = getattr(frappe.local, "request", None)
	files = getattr(req, "files", {}) if req else {}
	if "file" not in files:
		frappe.throw(_("No file uploaded."))
	f = files["file"]
	content = f.stream.read()
	if len(content) > 5 * 1024 * 1024:
		frappe.throw(_("Keep the file under 5 MB."))
	return apply_sheet(property, _read_rows(f.filename, content))


def apply_sheet(property: str, rows: list[list]) -> dict:
	rooms = {r.room_number: r.name for r in _rooms(property)}
	parsed = parse_sheet(rows, set(rooms))
	existing = {i.item_name.lower(): i for i in _items(property)}
	if len(existing) + sum(1 for n, _g in parsed["items"] if n.lower() not in existing) > MAX_ITEMS:
		frappe.throw(_("A hotel can list up to {0} room items.").format(MAX_ITEMS))
	order = cint(frappe.db.sql("select max(sort_order) from `tabRoom Asset Item` where property=%s",
	                           property)[0][0])
	ids, added = {}, 0
	for name, grp in parsed["items"]:
		have = existing.get(name.lower())
		if have:
			ids[name] = have.name
			if grp and not have.group_name:
				frappe.db.set_value("Room Asset Item", have.name, "group_name", grp)
			continue
		order += 1
		ids[name] = _save(frappe.get_doc({
			"doctype": "Room Asset Item", "property": property, "item_name": name,
			"group_name": grp, "sort_order": order}), insert=True).name
		added += 1
	changed = 0
	for num, row in parsed["cells"].items():
		_add_to_sheet(property, rooms[num])
		for name, qty in row.items():
			changed += _set_quantity(property, rooms[num], ids[name], qty)
	from kamra.savings import log_action
	log_action("room_assets_imported", "Property", property, property,
	           rationale=f"{len(parsed['items'])} items ({added} new), "
	                     f"{len(parsed['cells'])} rooms, {changed} counts set")
	return {"items": len(parsed["items"]), "new_items": added, "rooms": len(parsed["cells"]),
	        "changed": changed, "unknown_rooms": parsed["unknown_rooms"]}


# ── housekeeping counts a room ───────────────────────────────────────────────

def _to_count(property: str, sheet: list[dict] | None = None) -> list[dict]:
	"""Rooms on the sheet whose guest leaves today or has left today - the
	rooms housekeeping counts - and whether this stay's count is done."""
	sheet = sheet if sheet is not None else _sheet_rooms(property)
	numbers = {r.name: r.room_number for r in sheet}
	if not numbers:
		return []
	today = nowdate()
	stays = frappe.get_all(
		"Reservation",
		filters={"property": property, "room": ("in", list(numbers)), "status": "Checked In",
		         "check_out_date": ("<=", today)},
		fields=["name", "room", "guest_name", "status"], limit_page_length=0)
	stays += frappe.get_all(
		"Reservation",
		filters={"property": property, "room": ("in", list(numbers)), "status": "Checked Out",
		         "actual_check_out": (">=", f"{today} 00:00:00")},
		fields=["name", "room", "guest_name", "status"], limit_page_length=0)
	counted = set(frappe.get_all("Room Asset Count",
	                             filters={"reservation": ("in", [x.name for x in stays] or [""])},
	                             pluck="reservation"))
	out = [{"room": x.room, "room_number": numbers[x.room], "reservation": x.name,
	        "guest_name": x.guest_name, "left": x.status == "Checked Out",
	        "counted": x.name in counted} for x in stays]
	return sorted(out, key=lambda r: (r["counted"], _room_key(r["room_number"])))


@frappe.whitelist()
@require_perm("Housekeeping Task", "do_housekeeping")
def rooms_to_count(property: str):
	"""Today's departures on the sheet, for housekeeping to count."""
	assert_property_access(property)
	return _to_count(property)

def _room_stay(room: str) -> str | None:
	"""The stay a count belongs to: the guest in the room, or else the one
	who checked out of it in the last day. None: no guest has checked in, so
	there is nothing to check yet."""
	stay = _stays([room]).get(room)
	return stay["reservation"] if stay else None


def _stays(rooms: list[str]) -> dict[str, dict]:
	"""room -> its current stay (checked in, or checked out in the last day),
	with whether housekeeping has checked the room's items for it."""
	if not rooms:
		return {}
	out: dict[str, dict] = {}
	for r in frappe.get_all("Reservation", filters={"room": ("in", rooms), "status": "Checked In"},
	                        fields=["name", "room", "guest_name"], limit_page_length=0):
		out[r.room] = {"reservation": r.name, "guest_name": r.guest_name, "left": False}
	for r in frappe.get_all(
			"Reservation",
			filters={"room": ("in", [x for x in rooms if x not in out]), "status": "Checked Out",
			         "actual_check_out": (">=", add_to_date(now_datetime(), days=-1))},
			fields=["name", "room", "guest_name"], order_by="actual_check_out desc",
			limit_page_length=0):
		out.setdefault(r.room, {"reservation": r.name, "guest_name": r.guest_name, "left": True})
	counted = set(frappe.get_all("Room Asset Count",
	                             filters={"reservation": ("in", [s["reservation"] for s in out.values()])},
	                             pluck="reservation")) if out else set()
	for s in out.values():
		s["counted"] = s["reservation"] in counted
	return out


@frappe.whitelist()
@require_perm("Housekeeping Task", "do_housekeeping")
def room_asset_list(room: str):
	"""One room's items in their groups, how many it should hold and what
	the last count found - the list housekeeping counts against."""
	property = frappe.db.get_value("Room", room, "property")
	if not property:
		frappe.throw(_("Room not found."))
	assert_property_access(property)
	if not _on_sheet(room):
		return {"room": room, "room_number": frappe.db.get_value("Room", room, "room_number"),
		        "on_sheet": False, "stay": None, "items": [], "last_count": None}
	qty = _quantities(property).get(room, {})
	last = frappe.get_all("Room Asset Count", filters={"room": room},
	                      fields=["name", "counted_on", "counted_by", "status"],
	                      order_by="counted_on desc", limit=1)
	found = {}
	if last:
		found = dict(frappe.get_all("Room Asset Count Line", filters={"parent": last[0].name,
		                                                               "parenttype": "Room Asset Count"},
		                            fields=["item", "counted"], as_list=True))
	return {
		"room": room,
		"room_number": frappe.db.get_value("Room", room, "room_number"),
		"on_sheet": True,
		# None: no guest has checked in, so housekeeping only views the list
		"stay": _stays([room]).get(room),
		"items": [{**i, "expected": qty.get(i.name, 0), "last_counted": found.get(i.name)}
		          for i in _items(property)],
		"last_count": last[0] if last else None,
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Housekeeping Task", "do_housekeeping")
def record_room_count(room: str, counts, task: str | None = None):
	"""Housekeeping records what is still in the room after the guest leaves.

	counts = {item: how many}. Every item the room holds on the sheet must be
	checked. Fewer than the sheet is a missing item (the desk sees it at
	checkout). The sheet itself is the admin's: a count never changes it, so
	a count above it, or of an item the room does not hold, is refused."""
	property = frappe.db.get_value("Room", room, "property")
	if not property:
		frappe.throw(_("Room not found."))
	assert_property_access(property)
	counts = _loads(counts) or {}
	if not isinstance(counts, dict):
		frappe.throw(_("Nothing was counted."))
	items = _items(property)
	if not items:
		frappe.throw(_("This hotel has no room items listed yet."))
	if not _on_sheet(room):
		frappe.throw(_("This room is not on the Room Assets sheet."))
	stay = _asking_stay(room, task) or _room_stay(room)
	if not stay:
		frappe.throw(_("No guest has checked in to room {0}, so there is nothing to check yet.")
		             .format(frappe.db.get_value("Room", room, "room_number")))
	if task and frappe.db.get_value("Housekeeping Task", task, "room") != room:
		frappe.throw(_("That task is for another room."))
	sheet = _quantities(property).get(room, {})
	known = {i.name for i in items}
	if any(k not in known for k in counts):
		frappe.throw(_("An item on the count is not on this hotel's list."))
	lines, short_items = [], []
	for i in items:
		expected = cint(sheet.get(i.name, 0))
		if i.name not in counts or counts[i.name] in (None, ""):
			if expected:
				frappe.throw(_("Check every item - {0} is not checked.").format(i.item_name))
			continue
		counted = _count(counts[i.name], i.item_name)
		if not expected and not counted:
			continue
		if counted > expected:
			frappe.throw(_("{0}: this room holds {1} on the Room Assets sheet. Only an admin changes that.")
			             .format(i.item_name, expected))
		short = expected - counted
		lines.append({"item": i.name, "item_name": i.item_name, "group_name": i.group_name,
		              "expected": expected, "counted": counted, "short": short})
		if short:
			short_items.append(f"{i.item_name} x{short}")
	doc = _save(frappe.get_doc({
		"doctype": "Room Asset Count", "property": property, "room": room,
		"reservation": stay, "housekeeping_task": task or None,
		"status": "Items missing" if short_items else "All present",
		"counted_by": frappe.session.user, "counted_on": now_datetime(),
		"lines": lines,
	}), insert=True)
	close_room_checks(stay)
	from kamra.savings import log_action
	num = frappe.db.get_value("Room", room, "room_number")
	log_action("room_assets_counted", "Room Asset Count", doc.name, property,
	           rationale=f"Room {num}: " + (", ".join(short_items) + " missing"
	                                        if short_items else "all items present"))
	return {"count": doc.name, "status": doc.status, "missing": short_items}


# ── asked for by the front desk before check-out ─────────────────────────────

ROOM_CHECK = "Room Check"


def room_check_required(res) -> bool:
	"""The property asks for a count before check-out, and this stay's room has
	items to count."""
	from kamra.settings import get_setting
	if res.status != "Checked In" or not res.room:
		return False
	if not get_setting(res.property, "hk_room_check_before_checkout", 0):
		return False
	if not _on_sheet(res.room):
		return False
	held = _quantities(res.property).get(res.room, {})
	return any(held.get(i.name) for i in _items(res.property))


def _counted_today(res) -> bool:
	"""A count made earlier in a longer stay, or in the room the guest has
	since moved out of, says nothing about the room now. Nor does one made
	before the desk last asked."""
	since = f"{nowdate()} 00:00:00"
	asked = frappe.get_all("Housekeeping Task", pluck="creation", order_by="creation desc", limit=1,
	                       filters={"reservation": res.name, "task_type": ROOM_CHECK})
	if asked:
		since = max(get_datetime(since), get_datetime(asked[0]))
	return bool(frappe.db.exists("Room Asset Count", {
		"reservation": res.name, "room": res.room, "counted_on": (">=", since)}))


def _can_skip() -> bool:
	"""Someone at the desk allowed to; never an agent, whoever it works for."""
	from kamra.credit import _is_agent
	if _is_agent():
		return False
	return frappe.has_permission("Reservation", "skip_room_check")


def assert_room_checked(res, skip_reason: str | None = None) -> bool:
	"""Refuse a check-out still waiting for its room check. Returns True when it
	goes ahead because someone allowed to skip the check gave a reason."""
	if not room_check_required(res) or _counted_today(res):
		return False
	if skip_reason is None:
		frappe.throw(_("Housekeeping has not checked the room yet. Ask for a room check, "
		               "and check out once it is saved."))
	if not _can_skip():
		frappe.throw(_("You are not allowed to check out without a room check."),
		             frappe.PermissionError)
	if not skip_reason.strip():
		frappe.throw(_("Write why the room is not being checked."))
	return True


def pending_room_check(res) -> dict | None:
	"""What check-out is still waiting for, if anything (checkout_context)."""
	if not room_check_required(res) or _counted_today(res):
		return None
	return {"message": _("Housekeeping has not checked the room yet. Ask for a room check, "
	                     "and check out once it is saved."),
	        "request": _request_state(res.name, res.room)}


def _open_checks(reservation: str, room: str | None = None) -> list[str]:
	filters = {"reservation": reservation, "task_type": ROOM_CHECK, "status": ("in", ["Pending", "In Progress"])}
	if room:
		filters["room"] = room
	return frappe.get_all("Housekeeping Task", pluck="name", order_by="creation desc", filters=filters)


def _asking_stay(room: str, task: str | None = None) -> str | None:
	"""The stay in this room whose room check is open, the one of `task`
	first. Two stays can be left in house on one room, and the count is for
	the one that asked."""
	asked = frappe.get_all("Housekeeping Task", fields=["name", "reservation"], order_by="creation desc",
	                       filters={"room": room, "task_type": ROOM_CHECK,
	                                "status": ("in", ["Pending", "In Progress"])})
	for t in sorted(asked, key=lambda t: t.name != task):
		if frappe.db.exists("Reservation", {"name": t.reservation, "room": room, "status": "Checked In"}):
			return t.reservation
	return None


def close_room_checks(reservation: str) -> None:
	"""The count is saved, or the guest has left: nothing more to ask for."""
	for name in _open_checks(reservation):
		doc = frappe.get_doc("Housekeeping Task", name)
		doc.status = "Done"
		doc.flags.kamra_room_counted = True
		doc.save(ignore_permissions=True)


def follow_room_move(res) -> None:
	"""The guest moved after asking (move_reservation): the request follows to
	the new room, for anyone to take, or closes when that room has nothing to
	count."""
	if not room_check_required(res):
		close_room_checks(res.name)
		return
	for name in _open_checks(res.name):
		if frappe.db.get_value("Housekeeping Task", name, "room") != res.room:
			doc = frappe.get_doc("Housekeeping Task", name)
			doc.update({"room": res.room, "status": "Pending",
			            "assigned_to_user": None, "assignment_status": None})
			doc.save(ignore_permissions=True)
			room_alerts.start(name)  # a new room, for anyone to take: ring for it


def _request_state(reservation: str, room: str) -> dict | None:
	"""The open request for the room the guest is in now. One left on another
	room has not been asked of this room."""
	open_ = _open_checks(reservation, room)
	if not open_:
		return None
	t = frappe.db.get_value("Housekeeping Task", open_[0],
	                        ["name", "assigned_to_user", "assignment_status"], as_dict=True)
	taken = bool(t.assigned_to_user) and t.assignment_status == "Accepted"
	who = frappe.db.get_value("User", t.assigned_to_user, "full_name") if t.assigned_to_user else None
	return {"task": t.name, "status": "Taken" if taken else "Waiting", "by": who,
	        "alerts": None if taken else room_alerts.state(t.name)}


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "check_in_out")
def request_room_check(reservation: str):
	"""The front desk asks housekeeping to count the room before check-out.
	It shows on the phone as a task; asking twice keeps the one task."""
	res = frappe.db.get_value("Reservation", reservation,
	                          ["name", "property", "room", "status"], as_dict=True)
	if not res:
		frappe.throw(_("Reservation not found."))
	assert_property_access(res.property)
	if not room_check_required(res):
		frappe.throw(_("No room check is needed for this stay."))
	if not _ask(res):
		_ring_again(res)
	return _request_state(res.name, res.room)


def _ask(res) -> bool:
	"""One open Room Check task for the stay's room, and the phones start to
	ring for it; True when made now."""
	follow_room_move(res)
	if _open_checks(res.name):
		return False
	task = frappe.get_doc({
		"doctype": "Housekeeping Task", "property": res.property, "room": res.room,
		"reservation": res.name, "task_type": ROOM_CHECK, "priority": "Urgent", "status": "Pending",
	}).insert(ignore_permissions=True)
	room_alerts.start(task.name)
	log_row("room_check_requested", "Reservation", res.name, res.property,
	        f"Room {_room_list([res.room])} to be checked before check-out")
	return True


def _ring_again(res) -> None:
	"""The desk asked again after the phones gave up: a fresh ten tries. Asking
	while they are still ringing changes nothing."""
	for name in _open_checks(res.name, res.room):
		if cint(frappe.db.get_value("Housekeeping Task", name, "alerts_unanswered")):
			room_alerts.start(name)


def ask_if_waiting(reservation: str) -> bool:
	"""Automatic check-out left a stay for its room check: ask housekeeping,
	so the next run can check it out. True when asked now."""
	res = frappe.db.get_value("Reservation", reservation,
	                          ["name", "property", "room", "status"], as_dict=True)
	return bool(res and room_check_required(res) and not _counted_today(res) and _ask(res))


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "check_in_out")
def group_room_checks(group_booking: str, reservations=None):
	"""Ask for a room check on the group's rooms in house (the ones picked on
	the rooming list, or all) before a group check-out."""
	from kamra.api import _each_room, _group_rooms
	return _each_room(_group_rooms(group_booking, reservations, ("Checked In",)),
	                  lambda r: request_room_check(r.name))


# ── at checkout ──────────────────────────────────────────────────────────────

def _stay_count(res) -> str | None:
	"""The latest count of the stay's room made for this stay: linked to it,
	or counted in its room since the guest checked in."""
	linked = frappe.get_all("Room Asset Count", filters={"reservation": res.name},
	                        pluck="name", order_by="counted_on desc", limit=1)
	if linked:
		return linked[0]
	if not res.room or not res.actual_check_in:
		return None
	since = frappe.get_all("Room Asset Count",
	                       filters={"room": res.room, "counted_on": (">=", res.actual_check_in)},
	                       pluck="name", order_by="counted_on desc", limit=1)
	return since[0] if since else None


@frappe.whitelist()
@require_perm("Reservation", "check_in_out")
def stay_asset_check(reservation: str):
	"""What housekeeping's count of the room found, for the checkout screen:
	missing items (fewer than before) with what the desk decided on each."""
	res = frappe.db.get_value("Reservation", reservation,
	                          ["name", "property", "room", "actual_check_in", "status"], as_dict=True)
	if not res:
		frappe.throw(_("Reservation not found."))
	assert_property_access(res.property)
	if not frappe.db.exists("Room Asset Item", {"property": res.property, "disabled": 0}) \
			or not (res.room and _on_sheet(res.room)):
		return {"enabled": False}
	required = room_check_required(res)
	asked = {"required": required, "request": _request_state(res.name, res.room) if required else None,
	         "can_skip": required and _can_skip()}
	name = _stay_count(res)
	if required and not _counted_today(res):
		name = None
	if not name:
		return {"enabled": True, "count": None, **asked,
		        "room_number": frappe.db.get_value("Room", res.room, "room_number") if res.room else None}
	doc = frappe.get_doc("Room Asset Count", name)
	return {
		"enabled": True, **asked,
		"room_number": frappe.db.get_value("Room", doc.room, "room_number"),
		"count": {
			"name": doc.name, "status": doc.status, "counted_on": doc.counted_on,
			"counted_by": frappe.db.get_value("User", doc.counted_by, "full_name") or doc.counted_by,
			"items": len(doc.lines),
			"missing": [{"line": ln.name, "item_name": ln.item_name, "group_name": ln.group_name,
			             "expected": ln.expected, "counted": ln.counted, "short": ln.short,
			             "decision": ln.decision or None, "amount": flt(ln.amount)}
			            for ln in doc.lines if cint(ln.short) > 0],
		},
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill", scope={"count": "Room Asset Count"})
def settle_missing_item(count: str, line: str, charge=0, confirmed=0, amount=None):
	"""Decide one missing item at checkout. Charging needs the confirmed
	tick (the desk called the guest and it really is missing) and an amount
	the desk types; it posts as "Stolen / Damaged Items" on the stay's bill.
	Not charging just records the decision."""
	doc = frappe.get_doc("Room Asset Count", count)
	assert_property_access(doc.property)
	row = next((ln for ln in doc.lines if ln.name == line), None)
	if not row or cint(row.short) <= 0:
		frappe.throw(_("That item is not missing on this count."))
	if row.decision:
		frappe.throw(_("{0} is already decided: {1}.").format(row.item_name, _(row.decision)))
	charge = cint(charge)
	posted = None
	if charge:
		if not cint(confirmed):
			frappe.throw(_("Tick that you called the guest and the item is really missing."))
		if not doc.reservation:
			frappe.throw(_("This count is not linked to a stay, so there is no bill to charge."))
		value = flt(amount)
		if value <= 0:
			frappe.throw(_("Type the amount to charge."))
		from kamra.api import post_stay_charge
		num = frappe.db.get_value("Room", doc.room, "room_number")
		posted = post_stay_charge(
			doc.reservation, CHARGE_TYPE,
			f"{row.item_name} x{row.short} missing - room {num}", value, 0)
		row.amount = value
	row.update({"decision": "Charged" if charge else "Not charged",
	            "confirmed": 1 if cint(confirmed) else 0,
	            "decided_by": frappe.session.user, "decided_on": now_datetime()})
	if all(ln.decision for ln in doc.lines if cint(ln.short) > 0):
		doc.status = "Settled"
	_save(doc)
	from kamra.savings import log_action
	log_action("room_asset_settled", "Room Asset Count", doc.name, doc.property,
	           rationale=f"{row.item_name} x{row.short}: {row.decision}"
	                     + (f" {flt(row.amount):g}" if charge else ""))
	return {"status": doc.status, "decision": row.decision,
	        "folio": (posted or {}).get("folio")}
