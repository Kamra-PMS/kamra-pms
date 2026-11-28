# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

"""Single source of truth for sellable inventory (ADR-003 / ADR-004).

All consumers — public search, desk calendar, CRS, MCP, ARI — should eventually
call ``availability()`` rather than re-implementing room/type SQL.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import frappe
from frappe.utils import add_days, date_diff, getdate

# Single source: kamra.reservation_state (ADR-006).
from kamra.reservation_state import LIVE_STATUSES


def availability(
	property: str,
	*,
	siu: str | None = None,
	room_type: str | None = None,
	check_in_date: str,
	check_out_date: str,
	include_reasons: bool = False,
) -> list[dict[str, Any]]:
	"""Return sellable capacity for one SIU, all SIUs of a room type, or all
	active SIUs on the property for the date range.

	Each row:
	  {
	    "siu": name,
	    "unit_name": ...,
	    "unit_kind": ...,
	    "room_type": ...,
	    "competition_group": ...,
	    "sellable": 0|1,              # for the whole stay (all nights)
	    "sellable_per_night": [1,0,…],
	    "blocked": [{date, reason, reference}] if include_reasons
	  }
	"""
	_assert_dates(check_in_date, check_out_date)
	from kamra import nightly_quota
	use_quota = nightly_quota.enabled(property)
	if use_quota and date_diff(check_out_date, check_in_date) > 730:
		frappe.throw("Nightly quota availability supports stays of at most 730 nights.")
	units = _load_units(property, siu=siu, room_type=room_type)
	if not units:
		return []
	if use_quota:
		return _quota_availability(property, units, check_in_date, check_out_date, include_reasons)

	nights = _nights(check_in_date, check_out_date)
	# Day-use still consumes its arrival night; include blocks beginning that
	# day instead of querying an empty [arrival, arrival) window.
	window_end = str(add_days(nights[-1], 1))
	bookings = _load_bookings(property, check_in_date, window_end)
	blocks = _load_room_blocks(property, check_in_date, window_end)

	# Pre-index bookings / blocks by room and by room_type for competition.
	by_room = defaultdict(list)
	by_room_type = defaultdict(list)
	for b in bookings:
		if b.get("room"):
			by_room[b["room"]].append(b)
		if b.get("room_type"):
			by_room_type[b["room_type"]].append(b)

	# Competition state per night per group (ADR-004).
	group_state = _competition_state(units, bookings, nights, property=property)
	# Villa <-> room lockout per night, whether or not the units share a
	# competition group (the same rule validate_villa_lockout enforces).
	villa_lock = _villa_lockout_state(bookings, nights)

	out = []
	for unit in units:
		row = _unit_availability(
			unit,
			nights,
			by_room=by_room,
			by_room_type=by_room_type,
			blocks=blocks,
			group_state=group_state,
			include_reasons=include_reasons,
			villa_lock=villa_lock,
		)
		out.append(row)
	return out


def sellable_count(
	property: str,
	room_type: str,
	check_in_date: str,
	check_out_date: str,
) -> int:
	"""How many SIUs of this room type are free for the whole stay.

	Used as a drop-in for ``len(_available_rooms_raw(...))`` style callers
	while migration to SIU is in progress.
	"""
	rows = availability(
		property,
		room_type=room_type,
		check_in_date=check_in_date,
		check_out_date=check_out_date,
	)
	count = sum(1 for r in rows if r["sellable"])
	from kamra.monthly_quota import max_monthly_hold
	return max(0, count - max_monthly_hold(property, room_type, check_in_date, check_out_date))


def has_active_sius(property: str, room_type: str | None = None) -> bool:
	"""True when Sellable Unit inventory is wired for this property / type."""
	if not frappe.db.exists("DocType", "Sellable Unit"):
		return False
	filters: dict[str, Any] = {"property": property, "is_active": 1}
	if room_type:
		filters["room_type"] = room_type
	return bool(frappe.db.exists("Sellable Unit", filters))


def capacity_by_night(
	property: str,
	room_type: str,
	start_date: str,
	end_date: str,
) -> list[int]:
	"""Sellable SIU count per night in [start, end). Empty if no SIUs."""
	if not has_active_sius(property, room_type):
		return []
	rows = availability(
		property,
		room_type=room_type,
		check_in_date=start_date,
		check_out_date=end_date,
	)
	if not rows:
		return []
	nights = len(rows[0]["sellable_per_night"])
	return [
		sum(1 for r in rows if r["sellable_per_night"][i])
		for i in range(nights)
	]


def available_rooms_via_siu(
	property: str,
	room_type: str,
	check_in_date: str,
	check_out_date: str,
) -> list[dict]:
	"""Physical rooms behind free individual SIUs for this room type.

	Preserves the legacy ``available_rooms`` return shape so desk/public
	callers keep working during the migration.
	"""
	rows = availability(
		property,
		room_type=room_type,
		check_in_date=check_in_date,
		check_out_date=check_out_date,
	)
	rooms = []
	seen = set()
	for r in rows:
		if not r["sellable"] or r["unit_kind"] != "individual":
			continue
		for room in r.get("rooms") or []:
			if room["name"] in seen:
				continue
			seen.add(room["name"])
			# Match legacy SQL as_dict shape (attribute + key access).
			rooms.append(frappe._dict(room))
	return rooms


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _quota_availability(property, units, check_in_date, check_out_date, include_reasons):
	"""A bounded snapshot view of shared quota, not per-type allotments.

	The core already accounts for every LIVE stay, Resident occupancy, OOS
	and dated room blocks. Do not subtract them again through the legacy SIU
	competition path. The deterministic row budget is shared across types;
	separately filtered views remain alternatives, never provider inventory.
	"""
	from kamra import nightly_quota
	from kamra.api import _nightly_quota_read_limit

	nights = _nights(check_in_date, check_out_date)
	global_left = [max(0, int(nightly_quota.remaining(property, None, night) or 0)) for night in nights]
	limits, eligible = {}, {}

	def choices(room_type, start, end):
		key = (room_type, str(start), str(end))
		if key not in limits:
			limits[key] = max(0, int(_nightly_quota_read_limit(property, room_type, start, end) or 0))
			eligible[key] = nightly_quota.eligible_rooms(property, room_type, start, end) if limits[key] else set()
		return limits[key], eligible[key]

	rows = []
	for unit in units:
		rooms = unit.get("rooms") or []
		row = {"siu": unit["name"], "unit_name": unit["unit_name"], "unit_kind": unit["unit_kind"],
		       "room_type": unit["room_type"], "competition_group": unit["competition_group"],
		       "sellable": 0, "sellable_per_night": [0] * len(nights),
		       "rooms": [{key: room.get(key) for key in ("name", "room_number", "housekeeping_status")}
		                 for room in rooms]}
		if include_reasons:
			row["blocked"] = []
		rows.append(row)

	# Only one physical room per individual SIU is supported in this pilot.
	valid = [index for index, row in enumerate(rows) if row["unit_kind"] == "individual"
	         and len(row["rooms"]) == 1 and row["rooms"][0].get("name")]
	whole_left, type_left, seen, whole = min(global_left, default=0), {}, set(), set()
	for index in valid:
		row = rows[index]
		room_type, room = row["room_type"], row["rooms"][0]["name"]
		limit, free = choices(room_type, check_in_date, check_out_date)
		type_left.setdefault(room_type, limit)
		if whole_left and type_left[room_type] and room in free and room not in seen:
			whole.add(index)
			seen.add(room)
			whole_left -= 1
			type_left[room_type] -= 1

	# Prioritize full-stay choices so nightly clamping cannot accidentally
	# consume their slots on different rooms on alternating nights.
	ordered = sorted(valid, key=lambda index: index not in whole)
	for offset, night in enumerate(nights):
		left, type_left, seen = global_left[offset], {}, set()
		for index in ordered:
			row = rows[index]
			room_type, room = row["room_type"], row["rooms"][0]["name"]
			limit, free = choices(room_type, night, str(add_days(night, 1)))
			type_left.setdefault(room_type, limit)
			if left and type_left[room_type] and room in free and room not in seen:
				row["sellable_per_night"][offset] = 1
				seen.add(room)
				left -= 1
				type_left[room_type] -= 1
	for index, row in enumerate(rows):
		row["sellable"] = int(index in whole and all(row["sellable_per_night"]))
		if include_reasons:
			row["blocked"] = [{"date": night, "reason": "nightly_quota", "reference": None}
			                  for night, free in zip(nights, row["sellable_per_night"], strict=True) if not free]
			if not row["sellable"] and all(row["sellable_per_night"]):
				row["blocked"].append({"date": nights[0], "reason": "whole_stay_quota", "reference": None})
	return rows


def _assert_dates(check_in_date: str, check_out_date: str):
	if date_diff(check_out_date, check_in_date) < 0:
		frappe.throw("Check-out cannot be before check-in.")


def _nights(check_in_date: str, check_out_date: str) -> list[str]:
	n = max(date_diff(check_out_date, check_in_date), 1)  # day-use = 1 night
	return [str(add_days(check_in_date, i)) for i in range(n)]


def _load_units(
	property: str,
	*,
	siu: str | None = None,
	room_type: str | None = None,
) -> list[dict]:
	filters: dict[str, Any] = {"property": property, "is_active": 1}
	if siu:
		filters["name"] = siu
	if room_type:
		filters["room_type"] = room_type
	units = frappe.get_all(
		"Sellable Unit",
		filters=filters,
		fields=[
			"name",
			"unit_name",
			"unit_kind",
			"room_type",
			"competition_group",
			"is_auto_assignable",
			"turnover_buffer_hours",
		],
		order_by="unit_name asc",
	)
	if not units:
		return []
	# A whole-property listing without explicit rooms also takes its group's
	# physical member rooms. Load those even when search selected only the whole
	# listing; competition-group names are not a property boundary.
	whole_groups = {u.competition_group for u in units
		if u.unit_kind == "whole_property" and u.competition_group}
	members = frappe.get_all(
		"Sellable Unit",
		filters={"property": property, "is_active": 1,
			"competition_group": ("in", sorted(whole_groups)),
			"unit_kind": ("in", ["individual", "composite"])},
		fields=["name", "competition_group"],
	) if whole_groups else []
	# Attach only rooms belonging to this property, including group members.
	room_rows = frappe.get_all(
		"Sellable Unit Room",
		filters={"parent": ("in", sorted({u.name for u in units} | {m.name for m in members}))},
		fields=["parent", "room"],
	)
	rooms_by_parent = defaultdict(list)
	room_names = [r.room for r in room_rows if r.room]
	room_meta = {}
	if room_names:
		for rm in frappe.get_all(
			"Room",
			filters={"property": property, "name": ("in", room_names)},
			fields=["name", "room_number", "housekeeping_status", "room_type"],
		):
			room_meta[rm.name] = rm
	for rr in room_rows:
		meta = room_meta.get(rr.room)
		if meta:
			rooms_by_parent[rr.parent].append(meta)
	for u in units:
		u["rooms"] = rooms_by_parent.get(u.name, [])
	# Keep `rooms` as the listing's explicit physical links: consumers use that
	# shape for room assignment. The larger block scope is read-only metadata.
	property_rooms = None
	from kamra.kamra.doctype.reservation.reservation import is_entire_place
	for u in units:
		if u.unit_kind != "whole_property":
			continue
		block_rooms = {r.name: r for r in u["rooms"]}
		if not block_rooms:
			block_rooms = {r.name: r for m in members if m.competition_group == u.competition_group
				for r in rooms_by_parent.get(m.name, [])}
		if not block_rooms:
			if property_rooms is None:
				property_rooms = frappe.get_all("Room", filters={"property": property},
					fields=["name", "room_number", "housekeeping_status", "room_type"])
			own_rooms = [r for r in property_rooms if r.room_type == u.room_type]
			if is_entire_place(u.room_type):
				# The legacy hybrid villa consumes non-villa member rooms only
				# when it has no Room inventory of its own.
				fallback = own_rooms or [r for r in property_rooms if not is_entire_place(r.room_type)]
			else:
				# An unmapped whole-property listing conservatively takes the
				# property's rooms rather than advertising blocked inventory.
				fallback = property_rooms
			block_rooms = {r.name: r for r in fallback}
		u["_block_rooms"] = list(block_rooms.values())
	return units


def _load_bookings(property: str, check_in_date: str, check_out_date: str) -> list[dict]:
	# Prefer sellable_unit when present; fall back to room / room_type so
	# pre-migration reservations still block inventory.
	fields = [
		"name",
		"room",
		"room_type",
		"check_in_date",
		"check_out_date",
		"status",
	]
	if frappe.db.has_column("Reservation", "sellable_unit"):
		fields.append("sellable_unit")
	return frappe.get_all(
		"Reservation",
		filters={
			"property": property,
			"status": ("in", list(LIVE_STATUSES)),
			"check_in_date": ("<", check_out_date),
			"check_out_date": (">", check_in_date),
		},
		fields=fields,
	)


def _load_room_blocks(
	property: str, check_in_date: str, check_out_date: str
) -> dict[str, list[dict]]:
	rows = frappe.get_all(
		"Room Block",
		filters={
			"property": property,
			"block_status": "Active",
			"from_date": ("<", check_out_date),
			"to_date": (">", check_in_date),
		},
		fields=["name", "room", "from_date", "to_date", "reason"],
	)
	by_room: dict[str, list[dict]] = defaultdict(list)
	for r in rows:
		if r.room:
			by_room[r.room].append(r)
	return by_room


def _covers(booking: dict, night: str) -> bool:
	"""A stay occupies [check_in, check_out). Day-use occupies check_in night."""
	ci = getdate(booking["check_in_date"])
	co = getdate(booking["check_out_date"])
	d = getdate(night)
	if co <= ci:
		return d == ci
	return ci <= d < co


def _competition_state(
	units: list[dict], bookings: list[dict], nights: list[str], *, property: str
) -> dict[str, dict[str, dict[str, int]]]:
	"""group → night → {individual_booked, whole_booked, individual_total}."""
	units_by_group: dict[str, list[dict]] = defaultdict(list)
	for u in units:
		units_by_group[u["competition_group"]].append(u)

	# Also need full group membership for competition math even if the caller
	# filtered to one room_type — load siblings by competition_group.
	groups = list(units_by_group.keys())
	if groups:
		siblings = frappe.get_all(
			"Sellable Unit",
			filters={
				"property": property,
				"competition_group": ("in", groups),
				"is_active": 1,
			},
			fields=["name", "unit_kind", "competition_group", "room_type"],
		)
		for s in siblings:
			units_by_group[s.competition_group].append(s)

	# Deduplicate siblings
	for g, lst in list(units_by_group.items()):
		seen = set()
		deduped = []
		for u in lst:
			if u["name"] in seen:
				continue
			seen.add(u["name"])
			deduped.append(u)
		units_by_group[g] = deduped

	siu_names = {u["name"] for lst in units_by_group.values() for u in lst}
	bookings_by_siu = defaultdict(list)
	for b in bookings:
		su = b.get("sellable_unit")
		if su and su in siu_names:
			bookings_by_siu[su].append(b)

	# Room → SIU map for pre-migration reservations that only set `room`.
	room_to_siu = {}
	room_links = frappe.get_all(
		"Sellable Unit Room",
		filters={"parent": ("in", list(siu_names))} if siu_names else {"parent": ""},
		fields=["parent", "room"],
	)
	for link in room_links:
		if link.room:
			room_to_siu[link.room] = link.parent

	for b in bookings:
		if b.get("sellable_unit"):
			continue
		# Assigned room → individual / composite SIU.
		if b.get("room") and b["room"] in room_to_siu:
			bookings_by_siu[room_to_siu[b["room"]]].append(b)
			continue
		# Unassigned Villa-category stay → whole_property SIU of that type.
		rt = b.get("room_type")
		if not rt:
			continue
		category = frappe.db.get_value("Room Type", rt, "room_category")
		if category == "Villa":
			# the FIRST matching whole-property unit, across all groups - a
			# bare `break` only left the inner loop, so one stay was counted
			# against a unit in every group
			unit = next(
				(u for lst in units_by_group.values() for u in lst
				 if u["unit_kind"] == "whole_property" and u["room_type"] == rt),
				None)
			if unit:
				bookings_by_siu[unit["name"]].append(b)

	state: dict[str, dict[str, dict[str, int]]] = {}
	for g, lst in units_by_group.items():
		individuals = [u for u in lst if u["unit_kind"] == "individual"]
		wholes = [u for u in lst if u["unit_kind"] == "whole_property"]
		state[g] = {}
		for night in nights:
			i_booked = 0
			for u in individuals:
				if any(_covers(b, night) for b in bookings_by_siu.get(u["name"], [])):
					i_booked += 1
			w_booked = 0
			for u in wholes:
				if any(_covers(b, night) for b in bookings_by_siu.get(u["name"], [])):
					w_booked = 1
					break
			state[g][night] = {
				"individual_booked": i_booked,
				"whole_booked": w_booked,
				"individual_total": len(individuals),
			}
	return state


def _villa_lockout_state(bookings: list[dict], nights: list[str]) -> dict:
	"""night -> {"villa": reservation or None, "rooms": reservation or None}:
	the live whole-villa / member-room booking covering that night. Uses
	is_entire_place, the test the write-time villa lockout uses."""
	from kamra.kamra.doctype.reservation.reservation import is_entire_place
	state = {n: {"villa": None, "rooms": None} for n in nights}
	for b in bookings:
		side = "villa" if is_entire_place(b.get("room_type")) else "rooms"
		for n in nights:
			if state[n][side] is None and _covers(b, n):
				state[n][side] = b["name"]
	return state


def _unit_availability(
	unit: dict,
	nights: list[str],
	*,
	by_room: dict,
	by_room_type: dict,
	blocks: dict,
	group_state: dict,
	include_reasons: bool,
	villa_lock: dict | None = None,
) -> dict:
	from kamra.kamra.doctype.reservation.reservation import is_entire_place
	sellable_per_night = []
	blocked: list[dict] = []
	rooms = unit.get("rooms") or []
	# a whole-villa unit is locked out by a booked member room, and the
	# other way round
	lock_side = "rooms" if is_entire_place(unit.get("room_type")) else "villa"

	for night in nights:
		reasons = []
		free = 1

		# Room-level reservation / block for individual & composite units.
		if unit["unit_kind"] in ("individual", "composite"):
			if not rooms:
				free = 0
				reasons.append(
					{"date": night, "reason": "no_physical_room", "reference": unit["name"]}
				)
			else:
				for rm in rooms:
					if rm.housekeeping_status == "Out of Order":
						free = 0
						reasons.append(
							{
								"date": night,
								"reason": "out_of_order",
								"reference": rm.name,
							}
						)
					for b in by_room.get(rm.name, []):
						if _covers(b, night):
							free = 0
							reasons.append(
								{
									"date": night,
									"reason": "reservation",
									"reference": b["name"],
								}
							)
		# Every listing that consumes a room must respect its Room Blocks,
		# including a whole-property listing offered alongside member rooms.
		for rm in unit.get("_block_rooms", rooms):
			for blk in blocks.get(rm.name, []):
				if getdate(blk.from_date) <= getdate(night) < getdate(blk.to_date):
					free = 0
					reasons.append({
						"date": night,
						"reason": "owner_block" if (blk.reason or "").lower().startswith("owner") else "room_block",
						"reference": blk.name,
					})

		# Competition group (ADR-004).
		gs = group_state.get(unit["competition_group"], {}).get(night)
		if gs:
			if unit["unit_kind"] == "whole_property":
				if gs["whole_booked"] or gs["individual_booked"] > 0:
					free = 0
					reasons.append(
						{
							"date": night,
							"reason": "competition",
							"reference": unit["competition_group"],
						}
					)
			elif unit["unit_kind"] == "individual":
				if gs["whole_booked"]:
					free = 0
					reasons.append(
						{
							"date": night,
							"reason": "competition",
							"reference": unit["competition_group"],
						}
					)

		lock = (villa_lock or {}).get(night, {}).get(lock_side)
		if lock:
			free = 0
			reasons.append(
				{"date": night, "reason": "villa_lockout", "reference": lock}
			)

		sellable_per_night.append(free)
		if include_reasons:
			blocked.extend(reasons)

	sellable = 1 if sellable_per_night and all(sellable_per_night) else 0
	result = {
		"siu": unit["name"],
		"unit_name": unit["unit_name"],
		"unit_kind": unit["unit_kind"],
		"room_type": unit["room_type"],
		"competition_group": unit["competition_group"],
		"sellable": sellable,
		"sellable_per_night": sellable_per_night,
		"rooms": [
			{
				"name": r.name,
				"room_number": r.room_number,
				"housekeeping_status": r.housekeeping_status,
			}
			for r in rooms
		],
	}
	if include_reasons:
		result["blocked"] = blocked
	return result
