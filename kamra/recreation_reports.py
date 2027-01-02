"""Recreation reports (#877): attendance, utilisation, revenue by
facility, treatment and therapist, membership sales and renewals, walk-in
revenue, complimentary guest access, memberships expiring and one
customer's visit history.

Each is for a date range and, optionally, one facility. Every money line
names the record it came from: a walk-in's or a membership's receipt
(the record's number is the receipt number) or the guest folio a paid
visit was posted to.

Visit duration is the check-out time (`ended_at`, set by
recreation.check_out) less the check-in time. A visit still open counts
as a visit but has no duration.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, getdate, nowdate

from kamra.activity import number_rooms
from kamra.authz import require_perm
from kamra.recreation import as_time, plans_info

SEVERAL = "Memberships (several facilities)"


@frappe.whitelist()
@require_perm("Recreation Visit", "report",
              scope={"facility": "Recreation Facility", "customer": "Recreation Customer"})
def get_report(property: str, report: str, from_date: str | None = None,
               to_date: str | None = None, facility: str | None = None,
               customer: str | None = None) -> dict:
	"""One recreation report. `rows` is the table; `lines` (revenue
	reports) are the money records behind it; `totals` sums them. Dates
	default to this month so far; a year at most."""
	if report not in _RUN:
		frappe.throw(_("Unknown report."))
	end = getdate(to_date or nowdate())
	start = getdate(from_date or end.replace(day=1))
	if start > end:
		frappe.throw(_("The start date is after the end date."))
	if (end - start).days > 366:
		frappe.throw(_("Pick a year or less."))
	if report == "history" and not customer:
		frappe.throw(_("Pick a customer."))
	ctx = frappe._dict(property=property, start=start, end=end,
	                   facility=facility or None, customer=customer or None)
	out = _RUN[report](ctx)
	return {"report": report, "from_date": str(start), "to_date": str(end), **out}


# ── reading ──────────────────────────────────────────────────────────────────

def _visits(ctx, **extra) -> list:
	filters = {"property": ctx.property,
	           "started_at": ["between", [f"{ctx.start} 00:00:00", f"{ctx.end} 23:59:59"]],
	           **extra}
	if ctx.facility:
		filters["facility"] = ctx.facility
	if ctx.customer:
		filters["customer"] = ctx.customer
	rows = frappe.get_all(
		"Recreation Visit", filters=filters,
		fields=["name", "facility", "facility_name", "reservation", "customer", "membership",
		        "booking", "who", "status", "started_at", "ended_at", "payment_mode",
		        "amount", "paid_by"],
		order_by="started_at asc")
	for v in rows:
		v["minutes"] = minutes(v)
	return rows


def minutes(visit) -> int | None:
	"""How long a visit lasted, from check-in to check-out; None while
	the person is still inside."""
	if not visit.get("ended_at") or not visit.get("started_at"):
		return None
	return max(int((get_datetime(visit.ended_at) - get_datetime(visit.started_at))
	               .total_seconds() // 60), 0)


def _bookings(visits) -> dict:
	"""booking -> (treatment name, therapist name) for the visits that
	came from a booking."""
	names = [v.booking for v in visits if v.booking]
	if not names:
		return {}
	rows = frappe.get_all("Recreation Booking", filters={"name": ["in", names]},
	                      fields=["name", "treatment", "therapist"])
	tr = _labels("Recreation Treatment", "treatment_name", {r.treatment for r in rows})
	th = _labels("Recreation Therapist", "therapist_name", {r.therapist for r in rows})
	return {r.name: (tr.get(r.treatment), th.get(r.therapist)) for r in rows}


def _labels(doctype: str, field: str, names) -> dict:
	names = [n for n in names if n]
	return dict(frappe.get_all(doctype, filters={"name": ["in", names]},
	                           fields=["name", field], as_list=True)) if names else {}


def _folios(reservations) -> dict:
	"""reservation -> its guest folio, where a paid visit was posted
	(kamra.folio.open_folio keeps one Guest folio per stay)."""
	names = list({r for r in reservations if r})
	if not names:
		return {}
	return dict(frappe.get_all("Folio", filters={"reservation": ["in", names], "folio_type": "Guest"},
	                           fields=["reservation", "name"], as_list=True))


def _memberships(ctx, paid_only: bool, facility_rule: str) -> list:
	"""Memberships starting in the range (as recreation.report and
	revenue count them). With a facility: `opens` keeps plans that open
	it (every-facility plans too); `only` keeps plans for that facility
	alone, so revenue is never counted under two facilities."""
	filters = {"property": ctx.property, "starts_on": ["between", [ctx.start, ctx.end]]}
	if paid_only:
		filters["paid"] = 1
	if ctx.customer:
		filters["customer"] = ctx.customer
	rows = frappe.get_all(
		"Recreation Membership", filters=filters,
		fields=["name", "customer", "customer_name", "plan", "plan_name", "starts_on",
		        "ends_on", "status", "amount", "paid", "payment_mode", "renewed_from",
		        "creation"],
		order_by="starts_on asc, creation asc")
	plans = plans_info(m.plan for m in rows)
	out = []
	for m in rows:
		m["opens"] = plans.get(m.plan, (0, []))[1]
		if ctx.facility:
			if facility_rule == "only" and m.opens != [ctx.facility]:
				continue
			if facility_rule == "opens" and m.opens and ctx.facility not in m.opens:
				continue
		out.append(m)
	return out


def _facility_names(property: str) -> dict:
	return dict(frappe.get_all("Recreation Facility", filters={"property": property},
	                           fields=["name", "facility_name"], as_list=True))


# ── money lines ──────────────────────────────────────────────────────────────

def _lines(ctx, guests: bool | None = None) -> list[dict]:
	"""Every amount taken in the range: paid visits (cash at the desk or
	the guest folio) and paid memberships. Each names its record
	(`ref_doctype`, `ref`) and its receipt or its folio. `guests` True
	keeps hotel guests only, False outside customers only."""
	visits = [v for v in _visits(ctx, payment_mode=["in", ["Cash", "Folio"]])
	          if flt(v.amount) and (guests is None or bool(v.reservation) == guests)]
	booked = _bookings(visits)
	folios = _folios(v.reservation for v in visits if v.payment_mode == "Folio")
	lines = []
	for v in visits:
		treatment, therapist = booked.get(v.booking, (None, None))
		lines.append({
			"date": str(v.started_at)[:16], "kind": "Visit", "facility": v.facility,
			"facility_name": v.facility_name, "treatment": treatment, "therapist": therapist,
			"who": v.who, "guest": bool(v.reservation), "mode": v.payment_mode,
			"paid_by": v.paid_by or (v.payment_mode if v.payment_mode == "Cash" else None),
			"amount": flt(v.amount), "ref_doctype": "Recreation Visit", "ref": v.name,
			"receipt": v.name if v.payment_mode == "Cash" else None,
			"folio": folios.get(v.reservation) if v.payment_mode == "Folio" else None,
			"reservation": v.reservation,
		})
	if guests is not True:  # memberships are sold to outside customers
		names = _facility_names(ctx.property)
		for m in _memberships(ctx, paid_only=True, facility_rule="only"):
			one = m.opens[0] if len(m.opens) == 1 else None
			lines.append({
				"date": str(m.starts_on), "kind": "Renewal" if m.renewed_from else "Membership",
				"facility": one, "facility_name": names.get(one) if one else _(SEVERAL),
				"treatment": None, "therapist": None, "item": m.plan_name,
				"who": m.customer_name, "guest": False, "mode": "Membership",
				"paid_by": m.payment_mode or "Cash", "amount": flt(m.amount),
				"ref_doctype": "Recreation Membership", "ref": m.name, "receipt": m.name,
				"folio": None, "reservation": None,
			})
	lines.sort(key=lambda r: r["date"])
	return lines


def _group(lines: list[dict], key: str, blank: str, digits: int = 2) -> list[dict]:
	groups: dict[str, dict] = {}
	for line in lines:
		label = line.get(key) or blank
		g = groups.setdefault(label, {"label": label, "count": 0, "folio": 0.0,
		                              "cash": 0.0, "membership": 0.0, "amount": 0.0})
		g["count"] += 1
		g["folio" if line["mode"] == "Folio" else "membership" if line["mode"] == "Membership"
		  else "cash"] += line["amount"]
		g["amount"] += line["amount"]
	rows = sorted(groups.values(), key=lambda g: -g["amount"])
	for g in rows:
		for k in ("folio", "cash", "membership", "amount"):
			g[k] = round(g[k], digits)
	return rows


def _sum(rows, *keys, digits: int = 2) -> dict:
	return {k: round(sum(flt(r.get(k)) for r in rows), digits) for k in keys}


def _revenue(ctx, key: str, blank: str, treatments_only: bool = False) -> dict:
	lines = _lines(ctx)
	if treatments_only:  # a treatment or a therapist is only on a booked visit
		lines = [line for line in lines if line["kind"] == "Visit" and line[key]]
	from kamra.ledger import calc_digits
	digits = calc_digits(ctx.property)
	rows = _group(lines, key, blank, digits)
	return {"rows": rows, "lines": lines,
	        "totals": {"count": len(lines), **_sum(rows, "folio", "cash", "membership", "amount",
	                                                    digits=digits)}}


def _revenue_facility(ctx) -> dict:
	return _revenue(ctx, "facility_name", _(SEVERAL))


def _revenue_treatment(ctx) -> dict:
	return _revenue(ctx, "treatment", "", treatments_only=True)


def _revenue_therapist(ctx) -> dict:
	return _revenue(ctx, "therapist", "", treatments_only=True)


def _walk_in(ctx) -> dict:
	"""What outside customers (not hotel guests) paid: cash at the desk
	and membership fees."""
	from kamra.ledger import calc_digits
	digits = calc_digits(ctx.property)
	lines = _lines(ctx, guests=False)
	cash = round(sum(line["amount"] for line in lines if line["kind"] == "Visit"), digits)
	total = round(sum(line["amount"] for line in lines), digits)
	return {"rows": lines, "totals": {"count": len(lines), "cash": cash,
	                                  "membership": round(total - cash, digits), "amount": total}}


# ── attendance and use ───────────────────────────────────────────────────────

def _attendance(ctx) -> dict:
	"""Visits per day and facility, hotel guests against outside
	customers, and how long they stayed on average."""
	groups: dict[tuple, dict] = {}
	visits = _visits(ctx)
	for v in visits:
		day = str(v.started_at)[:10]
		g = groups.setdefault((day, v.facility_name), {
			"date": day, "facility_name": v.facility_name, "visits": 0, "guests": 0,
			"external": 0, "_mins": []})
		g["visits"] += 1
		g["guests" if v.reservation else "external"] += 1
		if v.minutes is not None:
			g["_mins"].append(v.minutes)
	rows = [_avg(g) for _k, g in sorted(groups.items())]
	timed = [v.minutes for v in visits if v.minutes is not None]
	return {"rows": rows, "totals": {
		"visits": len(visits), "guests": sum(1 for v in visits if v.reservation),
		"external": sum(1 for v in visits if not v.reservation),
		"avg_minutes": round(sum(timed) / len(timed)) if timed else None}}


def _avg(g: dict) -> dict:
	mins = g.pop("_mins")
	g["avg_minutes"] = round(sum(mins) / len(mins)) if mins else None
	return g


def open_hours(opens, closes) -> float:
	"""Hours a facility is open in a day; blank or equal hours are all
	day, and closing before opening runs past midnight."""
	o, c = as_time(opens), as_time(closes)
	if o is None or c is None or o == c:
		return 24.0
	day = datetime(2000, 1, 1)
	span = datetime.combine(day, c) - datetime.combine(day, o)
	if span < timedelta(0):
		span += timedelta(days=1)
	return round(span.total_seconds() / 3600, 2)


def _utilisation(ctx) -> dict:
	"""Per facility: the hours people spent inside (check-in to check-out)
	against the hours it could hold them (capacity x opening hours x
	days). Visits not checked out yet count as visits, not as hours."""
	# ponytail: a facility under Maintenance still counts its hours; a
	# per-day status log would be needed to take those days out
	filters = {"property": ctx.property}
	if ctx.facility:
		filters["name"] = ctx.facility
	facilities = frappe.get_all("Recreation Facility", filters=filters,
	                            fields=["name", "facility_name", "capacity", "opens", "closes"],
	                            order_by="facility_name asc")
	days = (ctx.end - ctx.start).days + 1
	by_fac: dict[str, list] = {}
	for v in _visits(ctx):
		by_fac.setdefault(v.facility, []).append(v)
	rows = []
	for f in facilities:
		visits = by_fac.get(f.name, [])
		mins = [v.minutes for v in visits if v.minutes is not None]
		hours = open_hours(f.opens, f.closes)
		cap = max(cint(f.capacity), 1)
		available = round(cap * hours * days, 2)
		used = round(sum(mins) / 60, 2)
		rows.append({
			"facility": f.name, "facility_name": f.facility_name, "capacity": cap,
			"open_hours": hours, "days": days, "visits": len(visits),
			"not_checked_out": len(visits) - len(mins),
			"avg_minutes": round(sum(mins) / len(mins)) if mins else None,
			"occupied_hours": used, "available_hours": available,
			"utilisation": round(100 * used / available, 1) if available else 0.0,
			"visits_per_day": round(len(visits) / days, 2),
		})
	return {"rows": rows, "totals": _sum(rows, "visits", "occupied_hours", "available_hours")}


def _complimentary(ctx) -> dict:
	"""Hotel guests let in free, with the facility's price they did not
	pay and the stay's folio."""
	from kamra.ledger import calc_digits
	visits = _visits(ctx, payment_mode="Complimentary", reservation=["is", "set"])
	prices = dict(frappe.get_all("Recreation Facility", filters={"property": ctx.property},
	                             fields=["name", "price"], as_list=True))
	rooms = dict(frappe.get_all("Reservation",
	                            filters={"name": ["in", [v.reservation for v in visits] or [""]]},
	                            fields=["name", "room"], as_list=True))
	folios = _folios(v.reservation for v in visits)
	rows = [{"date": str(v.started_at)[:16], "facility_name": v.facility_name, "who": v.who,
	         "room": rooms.get(v.reservation), "reservation": v.reservation,
	         "folio": folios.get(v.reservation), "minutes": v.minutes,
	         "list_price": flt(prices.get(v.facility)), "ref": v.name} for v in visits]
	number_rooms(rows)
	return {"rows": rows, "totals": {"count": len(rows), **_sum(rows, "list_price", digits=calc_digits(ctx.property))}}


# ── memberships ──────────────────────────────────────────────────────────────

def _memberships_sold(ctx) -> dict:
	"""New memberships and renewals starting in the range. A paid one
	links its receipt."""
	from kamra.ledger import calc_digits
	digits = calc_digits(ctx.property)
	rows = []
	for m in _memberships(ctx, paid_only=False, facility_rule="opens"):
		rows.append({
			"starts_on": str(m.starts_on), "ends_on": str(m.ends_on),
			"sold_on": str(m.creation)[:10], "customer": m.customer, "who": m.customer_name,
			"plan_name": m.plan_name, "kind": "Renewal" if m.renewed_from else "New",
			"status": m.status, "amount": flt(m.amount), "paid": bool(m.paid),
			"paid_by": m.payment_mode if m.paid else None,
			"ref_doctype": "Recreation Membership", "ref": m.name,
			"receipt": m.name if m.paid else None,
		})
	paid = [r for r in rows if r["paid"]]
	return {"rows": rows, "totals": {
		"new": sum(1 for r in rows if r["kind"] == "New"),
		"renewals": sum(1 for r in rows if r["kind"] == "Renewal"),
		"new_amount": round(sum(r["amount"] for r in paid if r["kind"] == "New"), digits),
		"renewal_amount": round(sum(r["amount"] for r in paid if r["kind"] == "Renewal"), digits),
		"unpaid": len(rows) - len(paid),
		"amount": round(sum(r["amount"] for r in paid), digits)}}


def _expiring(ctx) -> dict:
	"""Active or frozen memberships whose last day falls in the range,
	and whether each has been renewed."""
	filters = {"property": ctx.property, "status": ["in", ["Active", "Frozen"]],
	           "ends_on": ["between", [ctx.start, ctx.end]]}
	if ctx.customer:
		filters["customer"] = ctx.customer
	rows = frappe.get_all(
		"Recreation Membership", filters=filters,
		fields=["name", "customer", "customer_name", "plan", "plan_name", "ends_on",
		        "status", "visits_used"], order_by="ends_on asc")
	renewed = set(frappe.get_all("Recreation Membership", pluck="renewed_from",
	                             filters={"renewed_from": ["in", [r.name for r in rows] or [""]]}))
	plans = plans_info(m.plan for m in rows)
	out = []
	for m in rows:
		limit, opens, _each = plans.get(m.plan, (0, [], False))
		if ctx.facility and opens and ctx.facility not in opens:
			continue
		out.append({"ends_on": str(m.ends_on), "customer": m.customer, "who": m.customer_name,
		            "plan_name": m.plan_name, "status": m.status,
		            "visits_left": max(limit - cint(m.visits_used), 0) if limit else None,
		            "renewed": m.name in renewed, "ref": m.name})
	return {"rows": out, "totals": {"count": len(out),
	                                "renewed": sum(1 for r in out if r["renewed"])}}


def _history(ctx) -> dict:
	"""Every visit of one customer: when, how long, which facility or
	treatment, how it was paid, and its receipt."""
	from kamra.ledger import calc_digits
	visits = _visits(ctx)
	booked = _bookings(visits)
	rows = [{"date": str(v.started_at)[:16],
	         "ended_at": str(v.ended_at)[:16] if v.ended_at else None,
	         "minutes": v.minutes, "facility_name": v.facility_name,
	         "treatment": booked.get(v.booking, (None, None))[0],
	         "therapist": booked.get(v.booking, (None, None))[1],
	         "membership": v.membership, "mode": v.payment_mode, "amount": flt(v.amount),
	         "ref": v.name, "receipt": v.name if v.payment_mode == "Cash" and flt(v.amount) else None}
	        for v in visits]
	timed = [r["minutes"] for r in rows if r["minutes"] is not None]
	return {"rows": rows, "totals": {"visits": len(rows), **_sum(rows, "amount", digits=calc_digits(ctx.property)),
	                                 "avg_minutes": round(sum(timed) / len(timed)) if timed else None}}


_RUN = {"attendance": _attendance, "utilisation": _utilisation,
        "revenue_facility": _revenue_facility, "revenue_treatment": _revenue_treatment,
        "revenue_therapist": _revenue_therapist, "memberships": _memberships_sold,
        "walk_in": _walk_in, "complimentary": _complimentary, "expiring": _expiring,
        "history": _history}
