"""Combined read-only views across properties, for admins (#713): today's
arrivals, departures and in-house guests, and one searchable reservation
list, optionally narrowed to one unit owner's units.

Every row comes from `_scope`, which starts from the properties the caller
may access; nothing the client sends can widen it.
"""

import frappe
from frappe.utils import add_days, cint, date_diff, getdate, nowdate

from kamra.authz import require_perm, restricted_properties
from kamra.owners import owned_rooms

FIELDS = ["name", "property", "guest_name", "room", "room_type", "status",
          "check_in_date", "check_out_date", "nights", "adults", "children"]


def _properties() -> dict:
	"""{property: display name} of what the caller may see."""
	from kamra.api import my_properties
	allowed = restricted_properties()  # also covers strict scope with none set
	return {p.name: p.property_name or p.name for p in my_properties()
	        if allowed is None or p.name in allowed}


def _owner_records(properties) -> list:
	return frappe.get_all(
		"Unit Owner", filters={"property": ["in", list(properties) or ["-1"]]},
		fields=["name", "owner_name"], order_by="owner_name asc")


def _scope(owner: str | None) -> tuple[dict, dict]:
	"""(property names, Reservation filters) for the caller and the chosen
	owner. An owner is the Unit Owner records of that name at the caller's
	properties, and only the units on them, as in the owner portal.
	An unknown owner, or one only elsewhere, matches nothing."""
	# the rows carry guest names: seeing owners is not enough on its own
	if not frappe.has_permission("Reservation", "view_stays"):
		frappe.throw("Not permitted to see reservations.", frappe.PermissionError)
	names = _properties()
	# "-1" matches nothing; "" in an `in` list would match unset values
	filters = {"property": ["in", list(names) or ["-1"]]}
	if owner:
		# ponytail: owners are matched by name across properties; give Unit
		# Owner a shared person link if two people ever share a name
		rooms = []
		for row in _owner_records(names):
			if row.owner_name.strip().casefold() == owner.strip().casefold():
				rooms += owned_rooms(frappe.get_doc("Unit Owner", row.name))
		filters["room"] = ["in", rooms or ["-1"]]
	return names, filters


def _rows(names: dict, filters: dict, **kwargs) -> list:
	rows = frappe.get_all("Reservation", filters=filters, fields=FIELDS, **kwargs)
	numbers = dict(frappe.get_all(
		"Room", filters={"name": ["in", [r.room for r in rows if r.room] or ["-1"]]},
		fields=["name", "room_number"], as_list=True))
	for r in rows:
		r["property_name"] = names[r.property]
		r["room_number"] = numbers.get(r.room)
	return rows


@frappe.whitelist()
@require_perm("Unit Owner", "read")
def owners() -> list[str]:
	"""Owner names to filter by, from the caller's properties only."""
	seen = {}
	for row in _owner_records(_properties()):
		seen.setdefault(row.owner_name.strip().casefold(), row.owner_name.strip())
	return list(seen.values())


@frappe.whitelist()
@require_perm("Unit Owner", "read")
def today(owner: str | None = None) -> dict:
	"""Arrivals, departures and in-house guests across properties, by the
	same rules as one property's Today board."""
	names, scope = _scope(owner)
	date = nowdate()

	def board(**extra):
		rows = _rows(names, {**scope, **extra}, order_by="creation asc")
		return sorted(rows, key=lambda r: r["property_name"])

	return {
		"date": date,
		"arrivals": board(check_in_date=date, status="Confirmed"),
		"departures": board(check_out_date=date, status="Checked In"),
		"in_house": board(status="Checked In"),
	}


@frappe.whitelist()
@require_perm("Unit Owner", "read")
def reservations(owner: str | None = None, query: str | None = None,
                 status: str | None = None, limit: int = 200) -> list:
	"""Reservations across properties, newest arrival first. `query` matches
	the reference, guest name or room."""
	names, filters = _scope(owner)
	if status:
		filters["status"] = status
	q = (query or "").strip()
	or_filters = [[f, "like", f"%{q}%"] for f in ("name", "guest_name", "room")] if q else None
	return _rows(names, filters, or_filters=or_filters, order_by="check_in_date desc",
	             limit=min(max(cint(limit), 1), 500))


def _room_owners(names: dict) -> dict[str, list[str]]:
	"""{room_name: [owner_name, ...]} across the caller's properties."""
	by_room: dict[str, list[str]] = {}
	for row in _owner_records(names):
		doc = frappe.get_doc("Unit Owner", row.name)
		for room in owned_rooms(doc):
			owners_list = by_room.setdefault(room, [])
			if doc.owner_name not in owners_list:
				owners_list.append(doc.owner_name)
	return by_room


def _room_scope(owner: str | None) -> tuple[dict, dict, dict[str, list[str]]]:
	names, res_filters = _scope(owner)
	room_filters: dict = {"property": ["in", list(names) or ["-1"]]}
	if "room" in res_filters:
		room_filters["name"] = res_filters["room"]
	return names, room_filters, _room_owners(names)


@frappe.whitelist()
@require_perm("Unit Owner", "read")
def rooms(owner: str | None = None, status: str | None = None) -> list:
	"""Housekeeping / Room Board across accessible properties (#713),
	optionally filtered by room occupancy_status and unit owner."""
	names, filters, by_room = _room_scope(owner)
	if status:
		filters["occupancy_status"] = status
	rows = frappe.get_all(
		"Room", filters=filters,
		fields=["name", "property", "room_number", "room_type",
		        "occupancy_status", "floor"],
		order_by="room_number asc")
	for r in rows:
		r["property_name"] = names.get(r.property, r.property)
		r["owners"] = by_room.get(r.name, [])
	return sorted(rows, key=lambda r: (r["property_name"], str(r.get("room_number") or "")))


@frappe.whitelist()
@require_perm("Unit Owner", "read")
def calendar(from_date: str | None = None, days: int = 14,
             owner: str | None = None) -> dict:
	"""Tape chart / availability calendar grouped by property (#713)."""
	names, room_filters, by_room = _room_scope(owner)
	start = getdate(from_date or nowdate())
	span = min(max(cint(days) or 14, 1), 31)
	end = add_days(start, span - 1)
	dates = [str(add_days(start, i)) for i in range(span)]

	all_rooms = frappe.get_all(
		"Room", filters=room_filters,
		fields=["name", "property", "room_number", "room_type", "occupancy_status"],
		order_by="room_number asc")
	room_ids = [r.name for r in all_rooms] or ["-1"]

	stays = frappe.get_all(
		"Reservation",
		filters={
			"property": ["in", list(names) or ["-1"]],
			"room": ["in", room_ids],
			"status": ["in", ["Confirmed", "Checked In", "Checked Out"]],
			"check_in_date": ["<=", str(end)],
			"check_out_date": [">", str(start)],
		},
		fields=["name", "property", "room", "guest_name", "status",
		        "check_in_date", "check_out_date"],
		order_by="check_in_date asc")
	blocks = frappe.get_all(
		"Room Block",
		filters={
			"property": ["in", list(names) or ["-1"]],
			"room": ["in", room_ids],
			"block_status": "Active",
			"from_date": ["<=", str(end)],
			"to_date": [">", str(start)],
		},
		fields=["name", "property", "room", "reason", "from_date", "to_date"],
		order_by="from_date asc")

	stays_by_room: dict[str, list] = {}
	for s in stays:
		stays_by_room.setdefault(s.room, []).append({
			"name": s.name, "guest_name": s.guest_name or s.name,
			"status": s.status,
			"check_in_date": str(s.check_in_date),
			"check_out_date": str(s.check_out_date),
		})
	blocks_by_room: dict[str, list] = {}
	for b in blocks:
		blocks_by_room.setdefault(b.room, []).append({
			"name": b.name, "reason": b.reason,
			"from_date": str(b.from_date), "to_date": str(b.to_date),
		})

	by_prop: dict[str, list] = {}
	for r in all_rooms:
		by_prop.setdefault(r.property, []).append({
			"room": r.name,
			"room_number": r.room_number or r.name,
			"room_type": r.room_type,
			"occupancy_status": r.occupancy_status,
			"owners": by_room.get(r.name, []),
			"bookings": stays_by_room.get(r.name, []),
			"blocks": blocks_by_room.get(r.name, []),
		})
	groups = [{
		"property": prop,
		"property_name": names[prop],
		"rooms": by_prop.get(prop, []),
	} for prop in sorted(names, key=lambda p: names[p]) if by_prop.get(prop)]
	return {"from_date": str(start), "to_date": str(end), "dates": dates, "properties": groups}


@frappe.whitelist()
@require_perm("Unit Owner", "read")
def reports(from_date: str | None = None, to_date: str | None = None,
            owner: str | None = None) -> dict:
	"""Per-property occupancy, room nights and room revenue side by side,
	with a combined total when currencies match (#713)."""
	from kamra.ledger import calc_digits
	from kamra.crs import _locale, _sum

	names, room_filters, _ = _room_scope(owner)
	start = getdate(from_date or nowdate())
	end = getdate(to_date or start)
	if end < start:
		start, end = end, start
	span = date_diff(end, start) + 1

	all_rooms = frappe.get_all(
		"Room", filters=room_filters, fields=["name", "property"])
	rooms_by_prop: dict[str, list[str]] = {}
	for r in all_rooms:
		rooms_by_prop.setdefault(r.property, []).append(r.name)

	rows = []
	for prop in sorted(names, key=lambda p: names[p]):
		prop_rooms = rooms_by_prop.get(prop, [])
		if owner and not prop_rooms:
			continue
		stays = frappe.get_all(
			"Reservation",
			filters={
				"property": prop,
				**({"room": ["in", prop_rooms]} if owner else {}),
				"status": ["in", ["Confirmed", "Checked In", "Checked Out"]],
				"check_in_date": ["<=", str(end)],
				"check_out_date": [">", str(start)],
			},
			fields=["name", "check_in_date", "check_out_date"])
		sold = 0
		for s in stays:
			arrive = max(getdate(s.check_in_date), start)
			leave = min(getdate(s.check_out_date), add_days(end, 1))
			sold += max(0, date_diff(leave, arrive))
		rev = 0.0
		if stays:
			for c in frappe.get_all(
				"Folio Charge",
				filters={
					"reservation": ["in", [s.name for s in stays]],
					"posting_date": ["between", [str(start), str(end)]],
					"charge_type": ["in", ["Room", "Extra Guests", "Cleaning Fee"]],
				},
				fields=["amount"]):
				rev += float(c.amount or 0)
		units = len(prop_rooms)
		occ = round(100 * sold / (units * span), 1) if units and span else 0.0
		rows.append({
			"property": prop,
			"property_name": names[prop],
			**_locale(prop),
			"units": units,
			"room_nights": sold,
			"occupancy_pct": occ,
			"revenue": round(rev, calc_digits(prop)),
		})

	total_units = sum(r["units"] for r in rows)
	total_nights = sum(r["room_nights"] for r in rows)
	totals = {
		"units": total_units,
		"room_nights": total_nights,
		"occupancy_pct": round(100 * total_nights / (total_units * span), 1)
		if total_units and span else 0.0,
		"currency": rows[0]["currency"] if rows and _sum(rows, "revenue") is not None else None,
		"revenue": _sum(rows, "revenue") if rows else 0.0,
	}
	return {"from_date": str(start), "to_date": str(end), "properties": rows, "totals": totals}
