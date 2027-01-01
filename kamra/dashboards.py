"""Operational dashboards - one property, and the whole portfolio.

Property dashboard: the day at a glance for a single hotel, arranged by
department (front desk / housekeeping / finance) on top of the numbers the
manager flash already computes. Portfolio dashboard: the same headline
metrics rolled up across every property the signed-in user can access, with
a per-property table - the chain's central view.
"""

from decimal import ROUND_HALF_UP, Decimal

import frappe
from frappe.utils import add_days, add_years, get_datetime, getdate, now_datetime, nowdate

from kamra.authz import ADMIN, require_perm


def _housekeeping_slice(property: str):
	"""Room-status breakdown + task load for the housekeeping department."""
	rooms = frappe.get_all(
		"Room", filters={"property": property},
		fields=["housekeeping_status", "occupancy_status"])
	status = {"Clean": 0, "Dirty": 0, "Inspected": 0, "Out of Order": 0}
	occupied = 0
	for r in rooms:
		status[r.housekeeping_status] = status.get(r.housekeeping_status, 0) + 1
		if r.occupancy_status == "Occupied":
			occupied += 1
	from frappe.utils import now_datetime
	open_tasks = frappe.get_all(
		"Housekeeping Task",
		filters={"property": property, "status": ("in", ["Pending", "In Progress"])},
		fields=["due_by"])
	now = now_datetime()
	overdue = sum(
		1 for t in open_tasks
		if t.due_by and frappe.utils.get_datetime(t.due_by) < now)
	return {
		"room_status": status,
		"occupied": occupied,
		"vacant": len(rooms) - occupied,
		"open_tasks": len(open_tasks),
		"overdue_tasks": overdue,
	}


def _finance_slice(property: str, date: str):
	"""Collections today (by mode), and money still owed on open folios."""
	from kamra.api import cash_summary
	collections = cash_summary(property, date)
	outstanding, open_folios = _open_folio_totals(property)
	return {
		"collections_today": collections.get("grand_total", 0),
		"collections_by_mode": collections.get("modes", []),
		"outstanding": outstanding,
		"open_folios": open_folios,
	}


# who sees the money on the dashboard; the front desk sees arrivals,
# departures, in house, rooms and occupancy (now and on the books), never
# revenue, ADR, RevPAR, collections or outstanding
FIGURE_ROLES = ("Finance", "Revenue Manager", "Night Auditor", "Kamra Agent", *ADMIN)
FIGURE_KEYS = ("occupancy_pct", "revenue_today", "revpar", "adr", "room_revenue_today",
               "collections_today", "statistics", "finance", "outlook", "comparison")
FORECAST_DAYS = 90


def _sellable(property: str) -> int:
	# out of order rooms are not for sale, as channel_manager._sellable_by_night does
	return frappe.db.count("Room", {
		"property": property, "housekeeping_status": ("!=", "Out of Order")})


def occupancy_now(property: str, hk: dict) -> dict:
	"""Rooms occupied right now over sellable rooms."""
	sellable = _sellable(property)
	occupied = hk["occupied"]
	return {"occupied": occupied, "sellable": sellable,
	        "occupancy_pct": round(100 * occupied / sellable, 1) if sellable else 0}


def occupancy_forecast(property: str, date: str, days: int = FORECAST_DAYS) -> list[dict]:
	"""On the books for each night from date: live reservations covering the
	night (every live status, as group_blocks counts a pick up) over sellable rooms,
	plus group block rooms held but not yet picked up. Rooms only, no money."""
	sellable = _sellable(property)
	start = getdate(date)
	end = getdate(add_days(start, days))
	from kamra.reservation_state import LIVE_STATUSES
	stays = frappe.db.sql(
		"""SELECT check_in_date AS ci,
		          GREATEST(check_out_date, DATE_ADD(check_in_date, INTERVAL 1 DAY)) AS co
		   FROM `tabReservation`
		   WHERE property = %(p)s AND status IN %(live)s
		     AND check_in_date < %(e)s
		     AND GREATEST(check_out_date, DATE_ADD(check_in_date, INTERVAL 1 DAY)) > %(s)s""",
		{"p": property, "s": str(start), "e": str(end), "live": tuple(LIVE_STATUSES)},
		as_dict=True)
	held_by_night = _held_by_night(property, start, end)
	pct = lambda n: round(100 * n / sellable, 1) if sellable else 0  # noqa: E731
	out = []
	for i in range(days):
		d = getdate(add_days(start, i))
		# ponytail: days x stays scan; group by date in SQL if a house books thousands ahead
		booked = sum(1 for r in stays if getdate(r.ci) <= d < getdate(r.co))
		held = min(held_by_night.get(str(d), 0), max(0, sellable - booked))
		out.append({"date": str(d), "booked": booked, "held": held,
		            "available": max(0, sellable - booked - held),
		            "occupancy_pct": pct(booked), "occupancy_with_holds_pct": pct(booked + held)})
	return out


def _held_by_night(property: str, start, end) -> dict[str, int]:
	"""Group block rooms not yet picked up, per night, every room type: the
	same holds group_blocks keeps off sale (released and past-cutoff blocks
	no longer count)."""
	from kamra.group_blocks import _holding_groups, _unpicked
	out: dict[str, int] = {}
	for gb in _holding_groups(property, start, end):
		types = set(frappe.get_all("Group Room Block", filters={"parent": gb.name},
		                           pluck="room_type"))
		held = sum(_unpicked(gb.name, rt) for rt in types)
		if not held:
			continue
		d, co = max(getdate(gb.check_in_date), start), min(getdate(gb.check_out_date), end)
		while d < co:
			out[str(d)] = out.get(str(d), 0) + held
			d = getdate(add_days(d, 1))
	return out


COMPARE_METRICS = ("occupancy_pct", "rooms_sold", "room_revenue", "total_revenue", "adr", "revpar")


def _change(this, last):
	return round(100 * (this - last) / last, 1) if last else None


def comparison(property: str, date: str, total_rooms: int, forecast: list[dict]) -> dict:
	"""Today, month to date, year to date and the next 90 days on the books,
	each against the same dates one year back. Year to date starts at the
	country pack's financial year (April in India). The 90 days are the
	forecast's nights from tonight, over sellable rooms like the forecast."""
	from kamra.localization import financial_year_start, pack_for
	from kamra.reports import range_stats
	d = getdate(date)
	ly = lambda x: getdate(add_years(x, -1))  # noqa: E731 - 29 Feb -> 28 Feb
	fy = financial_year_start(pack_for(property), d)
	periods = []
	for pid, start, end in (("today", d, d), ("mtd", d.replace(day=1), d), ("ytd", fy, d)):
		this = range_stats(property, start, end, total_rooms)
		last = range_stats(property, ly(start), ly(end), total_rooms)
		periods.append({"id": pid, "from_date": str(start), "to_date": str(end),
		                "ly_from_date": str(ly(start)), "ly_to_date": str(ly(end)),
		                "this_year": this, "last_year": last,
		                "change_pct": {k: _change(this[k], last[k]) for k in COMPARE_METRICS}})
	# the future: rooms on the books against what last year actually sold
	if forecast:
		start, end = getdate(forecast[0]["date"]), getdate(forecast[-1]["date"])
		sellable = _sellable(property)
		sold = sum(x["booked"] for x in forecast)
		n = sellable * len(forecast)
		this = {"rooms_sold": sold, "occupancy_pct": round(100 * sold / n, 1) if n else 0}
		last = range_stats(property, ly(start), ly(end), sellable)
		periods.append({"id": "on_the_books", "rooms_basis": "sellable",
		                "from_date": str(start), "to_date": str(end),
		                "ly_from_date": str(ly(start)), "ly_to_date": str(ly(end)),
		                "this_year": this, "last_year": last,
		                "change_pct": {k: _change(this[k], last[k]) for k in this}})
	return {"financial_year_start": str(fy), "periods": periods}


def sees_figures() -> bool:
	"""Property "view_flash" (defaults FIGURE_ROLES), as the flash itself."""
	return frappe.has_permission("Property", "view_flash", ignore_share_permissions=True)


def _open_folio_totals(property: str) -> tuple[float, int]:
	"""What guests owe on open folios right now, and how many are open."""
	total, count = frappe.db.sql(
		"""SELECT COALESCE(SUM(balance), 0), COUNT(*) FROM `tabFolio`
		   WHERE property = %(p)s AND status = 'Open'""",
		{"p": property})[0]
	return float(total or 0), int(count or 0)


@frappe.whitelist()
@require_perm("Property", "view_dashboard")
def property_dashboard(property: str, date: str | None = None, with_comparison: int = 0):
	"""Everything one hotel's dashboard needs, by department. The year on
	year comparison is heavy, so only the Dashboard screen asks for it."""
	from kamra.crs import assert_property_access
	assert_property_access(property)
	date = date or nowdate()
	hk = _housekeeping_slice(property)
	forecast = occupancy_forecast(property, date)
	if not sees_figures():
		from kamra.reports import movement_counts
		move = movement_counts(property, date, date)
		return {
			"property": property,
			"property_name": frappe.db.get_value("Property", property, "property_name"),
			"date": date,
			"figures_hidden": True,
			**move,
			"front_desk": move,
			"housekeeping": hk,
			"occupancy_now": occupancy_now(property, hk),
			"forecast": forecast,
		}
	from kamra.reports import manager_flash
	flash = manager_flash(property, date)
	today = flash.get("today") or {}
	mtd = flash.get("mtd") or {}
	move = flash.get("movement") or {}
	finance = _finance_slice(property, date)

	return {
		"property": property,
		"property_name": frappe.db.get_value("Property", property, "property_name"),
		"date": date,
		"total_rooms": flash.get("total_rooms", 0),
		# headline metrics
		"occupancy_pct": today.get("occupancy_pct", 0),
		"arrivals": move.get("arrivals", 0),
		"departures": move.get("departures", 0),
		"in_house": move.get("in_house", 0),
		"no_shows": move.get("no_shows", 0),
		"new_bookings": move.get("new_bookings", 0),
		"cancellations": move.get("cancellations", 0),
		# net of allowances (reports._day_stats)
		"revenue_today": round(today.get("total_revenue", 0), 0),
		# Room revenue ÷ rooms available today — same day as revenue_today.
		# (MTD RevPAR lives under statistics.revpar for the flash report.)
		"revpar": today.get("revpar", 0),
		"adr": today.get("adr", 0),
		"room_revenue_today": today.get("room_revenue", 0),
		# credits to guests, apart from the gross departments (reports._day_stats)
		"allowances_today": today.get("allowances", 0),
		"collections_today": finance["collections_today"],
		# statistics (month to date)
		"statistics": {
			"mtd_occupancy_pct": mtd.get("occupancy_pct", 0),
			"mtd_revenue": round(mtd.get("total_revenue", 0), 0),
			"adr": mtd.get("adr", 0),
			"revpar": mtd.get("revpar", 0),
			"rooms_sold_mtd": mtd.get("rooms_sold", 0),
		},
		# department dashboards
		"front_desk": {
			"arrivals": move.get("arrivals", 0),
			"departures": move.get("departures", 0),
			"in_house": move.get("in_house", 0),
			"no_shows": move.get("no_shows", 0),
		},
		"housekeeping": hk,
		"finance": finance,
		"outlook": flash.get("outlook", []),
		"occupancy_now": occupancy_now(property, hk),
		"forecast": forecast,
		**({"comparison": comparison(property, date, flash.get("total_rooms", 0), forecast)}
		   if int(with_comparison or 0) else {}),
	}


def _whole(amount) -> float:
	"""Round money to whole units, half up - the way the portfolio shows it.
	Python's round() is half-to-even (11792.5 -> 11792) while the browser
	rounds half up (11,793), so a total rounded by one and a row by the other
	disagreed by a unit. Rows are rounded here once; totals add the rounded
	rows, so the tile is always the sum of the table."""
	return float(Decimal(str(amount or 0)).quantize(Decimal("1"), ROUND_HALF_UP))


def _property_summary(property: str, date: str):
	"""Compact headline numbers for one property in the portfolio table."""
	total_rooms = frappe.db.count("Room", {"property": property}) or 0
	from kamra.crs import _locale
	from kamra.reports import _day_stats
	s = _day_stats(property, date, total_rooms)
	finance = _finance_slice(property, date)
	return {
		"property": property,
		"property_name": frappe.db.get_value("Property", property, "property_name"),
		**_locale(property),
		"total_rooms": total_rooms,
		"occupancy_pct": s.get("occupancy_pct", 0),
		"rooms_sold": s.get("rooms_sold", 0),
		"arrivals": frappe.db.count("Reservation", {
			"property": property, "check_in_date": date,
			"status": ("in", ["Confirmed", "Checked In"])}),
		"departures": frappe.db.count("Reservation", {
			"property": property, "check_out_date": date,
			"status": ("in", ["Checked In", "Checked Out"])}),
		"in_house": frappe.db.count("Reservation", {
			"property": property, "status": "Checked In"}),
		"revenue_today": _whole(s.get("total_revenue", 0)),
		"collections_today": _whole(finance["collections_today"]),
		"outstanding": _whole(finance["outstanding"]),
	}


@frappe.whitelist()
@require_perm("Property", "view_performance")
def portfolio_dashboard(date: str | None = None):
	"""The chain's central view: headline metrics rolled up across every
	property the signed-in user may access, plus a per-property table. Each
	row carries its own currency; a money total is None when the properties
	bill in different currencies."""
	date = date or nowdate()
	from kamra.api import my_properties
	props = [p["name"] for p in my_properties()]
	rows = [_property_summary(p, date) for p in props]

	rooms = sum(r["total_rooms"] for r in rows)
	sold = sum(r["rooms_sold"] for r in rows)
	one_currency = len({r["currency"] for r in rows}) <= 1
	totals = {
		"properties": len(rows),
		"total_rooms": rooms,
		"occupancy_pct": round(100 * sold / rooms, 1) if rooms else 0,
		"arrivals": sum(r["arrivals"] for r in rows),
		"departures": sum(r["departures"] for r in rows),
		"in_house": sum(r["in_house"] for r in rows),
		# sums of the already-rounded rows: the tile equals the table
		**{k: sum(r[k] for r in rows) if one_currency else None
		   for k in ("revenue_today", "collections_today", "outstanding")},
	}
	# amounts in two currencies don't rank either: by name, as my_properties has them
	if one_currency:
		rows.sort(key=lambda r: r["revenue_today"], reverse=True)
	return {"date": date, "totals": totals, "properties": rows}


@frappe.whitelist()
@require_perm("Property", "view_flash")
def owner_snapshot(property: str, date: str | None = None, from_date: str | None = None,
                   period: str | None = None):
	"""The owner's phone view of one hotel: the flash for a day (or
	from_date..date), what guests and companies still owe (as of now), and
	the last few night audits. Read only; the same figures as the flash and
	the ledgers. `period` (today, yesterday, month) counts from the
	property's business date, never the phone's clock."""
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	from inspect import unwrap

	from kamra.business_date import get_business_date
	from kamra.ledger import DUE_BUCKETS, city_ledger_aging
	from kamra.night_audit import night_audit_history
	from kamra.reports import manager_flash

	if not date:
		date = get_business_date(property)
		if period == "yesterday":
			date = add_days(date, -1)
		elif period == "month":
			from_date = str(date)[:8] + "01"
	# this endpoint's gate stands in for the inner endpoints' own gates,
	# which predate the owner view and leave out some of its roles
	flash = unwrap(manager_flash)(property, str(date), from_date)
	outstanding, open_folios = _open_folio_totals(property)
	ar = unwrap(city_ledger_aging)(property)["totals"]
	sees_audits = frappe.has_permission(*night_audit_history._kamra_perm,
	                                    ignore_share_permissions=True)
	return {
		**flash,
		"property": property,
		"property_name": frappe.db.get_value("Property", property, "property_name"),
		"guest_balances": outstanding,
		"open_folios": open_folios,
		"city_ledger": round(sum(ar[k] for k in DUE_BUCKETS), digits),
		"city_ledger_overdue": ar["overdue"],
		"audits": unwrap(night_audit_history)(property, 5) if sees_audits else None,
	}


# --- status wall -----------------------------------------------------------------

# Items shown under each tile; the count above them covers the rest.
WALL_TOP = 3
_PRIORITY_RANK = {"Urgent": 0, "High": 1, "Medium": 2, "Low": 3}


def _can(doctype: str, ptype: str) -> bool:
	return bool(frappe.has_permission(doctype, ptype, ignore_share_permissions=True))


def _age_mins(since, now) -> int | None:
	if not since:
		return None
	return max(0, int((now - get_datetime(since)).total_seconds() // 60))


def _late(due_by, now) -> bool:
	return bool(due_by and get_datetime(due_by) < now)


def _wall_queue(rows: list[dict]) -> dict:
	"""Count, how many are late, and the few to show: late first, then the
	most urgent, then the oldest."""
	rows.sort(key=lambda r: (not r["late"], _PRIORITY_RANK.get(r.get("priority"), 9),
	                         -(r.get("age_mins") or 0)))
	return {"count": len(rows), "late": sum(1 for r in rows if r["late"]),
	        "top": rows[:WALL_TOP], "_rows": rows}


def _wall_tickets(property: str, room_no: dict, now) -> tuple[dict, dict]:
	"""Open Service Tickets, split into guest requests and work orders
	(the Maintenance category)."""
	requests, work_orders = [], []
	tickets = frappe.get_all(
		"Service Ticket",
		filters={"property": property, "status": ("in", ["Open", "In Progress"])},
		fields=["name", "subject", "category", "priority", "status", "room",
		        "assigned_to_user", "due_by", "creation"],
		order_by="creation asc", limit=500)
	from kamra.rooms import _user_names
	names = _user_names(t.assigned_to_user for t in tickets)
	for t in tickets:
		row = {"name": t.name, "subject": t.subject, "category": t.category,
		       "priority": t.priority, "status": t.status,
		       "room_no": room_no.get(t.room),
		       "assigned_to": names.get(t.assigned_to_user),
		       "age_mins": _age_mins(t.creation, now),
		       "late": _late(t.due_by, now)}
		(work_orders if t.category == "Maintenance" else requests).append(row)
	return _wall_queue(requests), _wall_queue(work_orders)


def _wall_staff(*rows_lists) -> list[dict]:
	"""Who is on the open work right now, busiest first: the people the
	open tickets and housekeeping tasks are assigned to."""
	load = {}
	for rows in rows_lists:
		for r in rows:
			if r.get("assigned_to"):
				who = load.setdefault(r["assigned_to"], {"name": r["assigned_to"],
				                                         "open": 0, "late": 0})
				who["open"] += 1
				who["late"] += int(r["late"])
	return sorted(load.values(), key=lambda w: (-w["open"], w["name"]))


def _wall_hk_tasks(property: str, room_no: dict, now) -> dict:
	tasks = frappe.get_all(
		"Housekeeping Task",
		filters={"property": property, "status": ("in", ["Pending", "In Progress"])},
		fields=["name", "room", "task_type", "status", "priority",
		        "assigned_to_user", "due_by", "creation"],
		order_by="creation asc", limit=500)
	from kamra.rooms import _user_names
	names = _user_names(t.assigned_to_user for t in tasks)
	return _wall_queue([
		{"name": t.name, "subject": t.task_type, "priority": t.priority,
		 "status": t.status, "room_no": room_no.get(t.room),
		 "assigned_to": names.get(t.assigned_to_user),
		 "age_mins": _age_mins(t.creation, now), "late": _late(t.due_by, now)}
		for t in tasks])


def _wall_food(property: str, room_no: dict, now) -> dict:
	"""Orders the kitchen is still cooking: a fired, unvoided line not yet
	prepared. Aged from the oldest such line, as the kitchen display does."""
	orders = {o.name: o for o in frappe.get_all(
		"POS Order",
		filters={"property": property, "status": "Preparing", "kot_fired": 1},
		fields=["name", "outlet", "room", "table_no", "kot_no", "order_type"])}
	if not orders:
		return {"count": 0, "late": 0, "top": [], "_rows": []}
	oldest = {}
	for line in frappe.get_all(
			"POS Order Item",
			filters={"parent": ("in", list(orders)), "voided": 0,
			         "fired_at": ("is", "set"), "prepared_at": ("is", "not set")},
			fields=["parent", "fired_at"]):
		at = get_datetime(line.fired_at)
		if line.parent not in oldest or at < oldest[line.parent]:
			oldest[line.parent] = at
	outlet_names = {o.name: o.outlet_name for o in frappe.get_all(
		"POS Outlet", filters={"name": ("in", list({o.outlet for o in orders.values()}))},
		fields=["name", "outlet_name"])}
	rows = []
	for name, fired in oldest.items():
		o = orders[name]
		rows.append({"name": name, "kot_no": o.kot_no, "order_type": o.order_type,
		             "room_no": room_no.get(o.room) if o.room else None,
		             "table_no": o.table_no or None,
		             "outlet": outlet_names.get(o.outlet, o.outlet),
		             "age_mins": _age_mins(fired, now), "late": False})
	return _wall_queue(rows)


def _wall_done_today(property: str, since, tickets: bool, food: bool) -> dict:
	"""What the hotel finished since midnight, by kind."""
	done = {"hk_tasks": frappe.db.count(
		"Housekeeping Task",
		{"property": property, "status": ("in", ["Done", "Verified"]),
		 "completed_on": (">=", since)})}
	if tickets:
		closed = frappe.get_all(
			"Service Ticket",
			filters={"property": property, "status": ("in", ["Resolved", "Closed"]),
			         "resolved_on": (">=", since)},
			fields=["category"])
		done["work_orders"] = sum(1 for t in closed if t.category == "Maintenance")
		done["requests"] = len(closed) - done["work_orders"]
	if food:
		done["food"] = frappe.db.sql(
			"""SELECT COUNT(DISTINCT i.parent) FROM `tabPOS Order Item` i
			   JOIN `tabPOS Order` o ON o.name = i.parent
			   WHERE o.property = %(p)s AND i.voided = 0 AND i.prepared_at >= %(since)s""",
			{"p": property, "since": since})[0][0] or 0
	done["total"] = sum(done.values())
	return done


@frappe.whitelist()
@require_perm("Room", "view_board")
def status_wall(property: str):
	"""The hotel status wall: one read-only screen for a TV in the back
	office, the whole hotel at a glance the way the kitchen display is for
	food. Room states, today's movement, open housekeeping tasks, guest
	requests, work orders, food still cooking, what is late and what was
	done today.

	Open to whoever may see the housekeeping board. Requests and work orders
	are only filled in for roles that handle Service Tickets, and food only
	for roles that take POS orders; for anyone else those keys are None, so
	the wall shows only what the person could already open. Reads only."""
	from kamra.crs import assert_property_access
	assert_property_access(property)
	now = now_datetime()
	today = getdate(nowdate())
	since = get_datetime(today)
	room_no = {r.name: r.room_number for r in frappe.get_all(
		"Room", filters={"property": property}, fields=["name", "room_number"])}
	hk = _housekeeping_slice(property)
	sees_tickets = _can("Service Ticket", "handle_requests")
	sees_food = _can("POS Order", "take_orders")
	requests, work_orders = (_wall_tickets(property, room_no, now)
	                         if sees_tickets else (None, None))
	hk_tasks = _wall_hk_tasks(property, room_no, now)
	food = _wall_food(property, room_no, now) if sees_food else None
	queues = (hk_tasks, requests, work_orders, food)
	staff = _wall_staff(*(q.pop("_rows") for q in queues if q))
	return {
		"property": property,
		"property_name": frappe.db.get_value("Property", property, "property_name"),
		"as_of": str(now),
		"rooms": {**hk["room_status"], "occupied": hk["occupied"],
		          "vacant": hk["vacant"], "total": hk["occupied"] + hk["vacant"]},
		"movement": {
			# still to come in / still to leave today, not the day's totals
			"arriving": frappe.db.count(
				"Reservation", {"property": property, "status": "Confirmed",
				                "check_in_date": today}),
			"departing": frappe.db.count(
				"Reservation", {"property": property, "status": "Checked In",
				                "check_out_date": ("<=", today)}),
			"in_house": frappe.db.count(
				"Reservation", {"property": property, "status": "Checked In"}),
		},
		"hk_tasks": hk_tasks,
		"requests": requests,
		"work_orders": work_orders,
		"food": food,
		"late": sum(q["late"] for q in (hk_tasks, requests, work_orders) if q),
		"staff": staff,
		"done_today": _wall_done_today(property, since, sees_tickets, sees_food),
	}


GROUP_METRICS = ("occupancy_pct", "adr", "revpar", "room_revenue")


def group_total(rows: list[dict], days: int) -> dict:
	"""Several properties' range_stats as one: rooms sold and room revenue
	added up, occupancy, ADR and RevPAR worked out again over all their
	rooms. Money is None when the properties bill in different currencies."""
	rooms = sum(r["total_rooms"] for r in rows)
	sold = sum(r["rooms_sold"] for r in rows)
	one_currency = len({r["currency"] for r in rows}) <= 1
	rev = sum(r["room_revenue"] for r in rows) if one_currency else None
	n = rooms * days
	return {"total_rooms": rooms, "rooms_sold": sold, "room_revenue": rev,
	        "occupancy_pct": round(100 * sold / n, 1) if n else 0,
	        "adr": None if rev is None else (round(rev / sold, 0) if sold else 0),
	        "revpar": None if rev is None else (round(rev / n, 0) if n else 0)}


def _with_change(this: dict, last: dict) -> dict:
	return {"this_year": this, "last_year": last,
	        "change_pct": {k: None if this[k] is None or last[k] is None
	                       else _change(this[k], last[k]) for k in GROUP_METRICS}}


@frappe.whitelist()
@require_perm("Property", "view_performance")
def portfolio_performance(from_date: str | None = None, to_date: str | None = None):
	"""Occupancy, ADR, RevPAR and room revenue for each property the user
	may access and for the group, from_date..to_date (default month to
	date), each against the same dates a year earlier. Posted room nights
	and room revenue, as range_stats counts them for one hotel."""
	from frappe.utils import date_diff

	from kamra.crs import _locale
	from kamra.portfolio import _properties
	from kamra.reports import range_stats
	end = getdate(to_date or nowdate())
	start = getdate(from_date or end.replace(day=1))
	if end < start:
		frappe.throw("to_date is before from_date.")
	if date_diff(end, start) > 366:
		frappe.throw("Pick at most a year.")
	ly_start, ly_end = getdate(add_years(start, -1)), getdate(add_years(end, -1))
	rows = []
	for prop, name in sorted(_properties().items(), key=lambda x: x[1]):
		rooms = frappe.db.count("Room", {"property": prop}) or 0
		base = {"total_rooms": rooms, **_locale(prop)}
		this = {**base, **range_stats(prop, start, end, rooms)}
		last = {**base, **range_stats(prop, ly_start, ly_end, rooms)}
		rows.append({"property": prop, "property_name": name, **_locale(prop),
		             **_with_change(this, last)})
	days, ly_days = date_diff(end, start) + 1, date_diff(ly_end, ly_start) + 1
	total = _with_change(group_total([r["this_year"] for r in rows], days),
	                     group_total([r["last_year"] for r in rows], ly_days))
	return {"from_date": str(start), "to_date": str(end),
	        "ly_from_date": str(ly_start), "ly_to_date": str(ly_end),
	        "currency": rows[0]["currency"] if rows and total["this_year"]["room_revenue"] is not None else None,
	        "properties": rows, "total": total}
