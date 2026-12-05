"""Combined read-only views across properties, for admins (#713): today's
arrivals, departures and in-house guests, and one searchable reservation
list, optionally narrowed to one unit owner's units.

Every row comes from `_scope`, which starts from the properties the caller
may access; nothing the client sends can widen it.
"""

import frappe
from frappe.utils import cint, nowdate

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
