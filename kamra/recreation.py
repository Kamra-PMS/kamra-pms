"""Recreation desk (#632), day one: a gym (or pool, spa, …) for in-house
guests and for members.

In-house access posts to the guest folio when it is paid, or is recorded
as complimentary. A membership covers an external customer for a day,
week, month or year, with an optional visit limit. Walk-in cash is
recorded on the visit. It is an operational receipt, not a tax invoice
and not a room folio - registering a recreation customer does not create
a stay. A walk-in pays the tax (and levy) a guest's bill adds to the same
visit, on top of the price.

Then (#877): an overview of today, a check-in desk that verifies before
it admits, bookings that are Pending, Confirmed, Checked In, Completed,
Cancelled or No Show, and memberships that can be frozen and extended.

Before that: per-facility plans, renewals and expiry; QR passes for members
and in-house guests; spa treatments booked with a therapist and a room,
and pool or court sessions, never double-booked; walk-in and membership
cash through the till with a printable receipt; the reports and a
membership ledger per customer.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, time, timedelta

import frappe
from frappe import _
from frappe.utils import add_days, add_months, cint, flt, get_datetime, getdate, now_datetime, nowdate, nowtime

from kamra.activity import log_row, number_rooms, room_number
from kamra.authz import require_roles

CATEGORIES = ("Gym", "Pool", "Spa", "Sauna", "Steam", "Yoga", "Court", "Other")
ACCESS = ("Complimentary", "Paid", "Both")
PERIODS = ("Day", "Week", "Month", "Year")
SPA_CHARGE = {"Spa", "Sauna", "Steam", "Yoga", "Pool"}
DESK = ("Front Desk", "Hotel Admin", "F&B Manager")


def _end(start, period: str):
	"""Last day the membership is valid, inclusive. A month bought on the
	15th runs through the 14th; when the anniversary day does not exist
	(31 Jan + a month) it runs through the last day of that month."""
	start = getdate(start)
	if period == "Day":
		return start
	if period == "Week":
		return add_days(start, 6)
	if period not in ("Month", "Year"):
		frappe.throw(_("Unknown membership period."))
	anniversary = getdate(add_months(start, 1 if period == "Month" else 12))
	return add_days(anniversary, -1) if anniversary.day == start.day else anniversary


def as_time(value) -> time | None:
	"""A Time field (timedelta from the database, time, or 'HH:MM[:SS]')."""
	if value in (None, ""):
		return None
	if isinstance(value, time):
		return value
	if isinstance(value, timedelta):
		secs = int(value.total_seconds()) % 86400
		return time(secs // 3600, (secs % 3600) // 60, secs % 60)
	parts = str(value).strip().split(":")
	try:
		return time(int(parts[0]), int(parts[1]), int(parts[2]) if len(parts) > 2 else 0)
	except (ValueError, IndexError):
		return None


def within_hours(now: time, opens: time | None, closes: time | None) -> bool:
	"""Blank or equal hours: always open. Closing before opening crosses
	midnight (22:00-02:00)."""
	if opens is None or closes is None or opens == closes:
		return True
	if opens < closes:
		return opens <= now <= closes
	return now >= opens or now <= closes


def _open_now(doc) -> bool:
	return doc.status == "Open" and within_hours(
		as_time(nowtime()), as_time(doc.opens), as_time(doc.closes))


def _inside(facility: str) -> int:
	return frappe.db.count("Recreation Visit", {"facility": facility, "status": "In"})


def _state(row) -> str:
	"""What a facility card says: Closed (out of hours or maintenance),
	Full, Near capacity (80% or more inside) or Open."""
	cap = int(row.capacity or 1)
	if not row.open_now:
		return "Closed"
	if row.inside >= cap:
		return "Full"
	return "Near capacity" if cap > 1 and row.inside >= 0.8 * cap else "Open"


def _charge_type(category: str) -> str:
	return "Spa" if category in SPA_CHARGE else "Misc"


def _visit_charge(fac, treatment=None) -> tuple[str, str, float]:
	"""A paid visit's charge type, label and tax rate. A visit is a taxable
	guest service, at the country pack's services rate like laundry
	(kamra.laundry) and a taxi; never the 0% a bare charge gets."""
	from kamra.localization import pack_for, services_tax_rate
	label = (frappe.db.get_value("Recreation Treatment", treatment, "treatment_name")
	         if treatment else f"{fac.facility_name} access")
	return (_charge_type(fac.category), label,
	        services_tax_rate(pack_for(fac.property), fac.property))


def _walk_in_tax(fac, price: float, treatment=None) -> tuple[float, float]:
	"""(tax, rounding): what a walk-in pays on top of `price`. The tax is the
	lines the same visit puts on a guest's bill (the tax on services, and the
	levy where extras carry one), added up on an unsaved bill as a bill adds
	them; the rounding is the bill's own rounding line, kept apart so the
	receipt's tax is the tax. So a walk-in pays what an in-house guest is billed."""
	from kamra.api import _resolve_charge_gst
	charge_type, label, rate = _visit_charge(fac, treatment)
	return bill_tax(fac.property, charge_type, label, price,
	                _resolve_charge_gst(fac.property, charge_type, label, 0, rate))


def bill_tax(property: str, charge_type: str, label: str, price: float,
             gst_rate: float) -> tuple[float, float]:
	"""(tax, rounding) a guest's bill adds to one `price` line at `gst_rate`,
	the levy included where extras carry one; for money taken off a bill."""
	from kamra.folio import _recalculate, add_extra_lines
	from kamra.ledger import calc_digits
	bill = frappe.get_doc({"doctype": "Folio", "property": property, "folio_type": "House"})
	add_extra_lines(bill, {
		"posting_date": nowdate(), "charge_type": charge_type, "description": label,
		"qty": 1, "rate": price, "amount": price, "gst_rate": gst_rate,
	}, levy=1)
	_recalculate(bill)
	digits = calc_digits(property)
	rounding = flt(bill.get("rounding_adjustment"), digits)
	return flt(bill.grand_total - rounding - price, digits), rounding


def plan_facilities(plan: str) -> list[str]:
	"""The facilities a plan opens; empty = every facility at the property."""
	one = frappe.db.get_value("Recreation Plan", plan, "facility")
	rows = frappe.get_all("Recreation Plan Facility", pluck="facility",
	                      filters={"parent": plan, "parenttype": "Recreation Plan"})
	return sorted({*rows, *([one] if one else [])})


def plans_info(plans) -> dict:
	"""plan -> (visit limit, plan_facilities) for many plans in two
	queries. A plan that no longer exists is left out: use (0, [])."""
	plans = list({p for p in plans if p})
	if not plans:
		return {}
	extra = {}
	for r in frappe.get_all("Recreation Plan Facility", fields=["parent", "facility"],
	                        filters={"parent": ["in", plans], "parenttype": "Recreation Plan"}):
		extra.setdefault(r.parent, set()).add(r.facility)
	return {p.name: (cint(p.visit_limit),
	                 sorted({*extra.get(p.name, ()), *([p.facility] if p.facility else [])}),
	                 per_person(p))
	        for p in frappe.get_all("Recreation Plan", filters={"name": ["in", plans]},
	                                fields=["name", "facility", "visit_limit", "members_allowed",
	                                        "visit_limit_per"])}


def _covering(customer: str, facility, today: str):
	"""The membership this visit uses: a plan for this facility before an
	every-facility plan, then the one ending soonest (a day pass before a
	monthly). Exhausted visit limits don't cover."""
	rows = frappe.get_all(
		"Recreation Membership",
		filters={
			"name": ["in", held_or_shared(customer) or [""]],
			"status": "Active",
			"starts_on": ["<=", today],
			"ends_on": [">=", today],
		},
		fields=["name", "plan", "visits_used", "ends_on"])
	best = []
	for row in rows:
		plan = frappe.db.get_value(
			"Recreation Plan", row.plan,
			["visit_limit", "property", "members_allowed", "visit_limit_per"], as_dict=True)
		if not plan or plan.property != facility.property:
			continue
		opens = plan_facilities(row.plan)
		if opens and facility.name not in opens:
			continue
		limit = int(plan.visit_limit or 0)
		used = (person_visits(customer, [row.name]).get(row.name, 0) if per_person(plan)
		        else cint(row.visits_used))
		if limit and used >= limit:
			continue
		best.append((0 if opens else 1, str(row.ends_on), row.name, row))
	return min(best)[3] if best else None


@frappe.whitelist()
@require_roles(*DESK)
def desk(property: str) -> dict:
	"""Facilities, who is inside, plans and customers for the desk."""
	facilities = frappe.get_all(
		"Recreation Facility", filters={"property": property},
		fields=["name", "facility_name", "category", "capacity", "access",
		        "price", "status", "opens", "closes", "slot_minutes"],
		order_by="facility_name asc")
	for row in facilities:
		row["inside"] = _inside(row.name)
		row["open_now"] = _open_now(row)
		row["opens"] = str(as_time(row.opens) or "") or None
		row["closes"] = str(as_time(row.closes) or "") or None
		row["state"] = _state(row)
	visits = frappe.get_all(
		"Recreation Visit",
		filters={"property": property, "status": "In"},
		fields=["name", "facility", "facility_name", "who", "started_at",
		        "payment_mode", "amount"],
		order_by="started_at asc")
	plans = frappe.get_all(
		"Recreation Plan", filters={"property": property},
		fields=["name", "plan_name", "facility", "period", "price", "visit_limit",
		        "members_allowed", "visit_limit_per"],
		order_by="plan_name asc")
	for row in plans:
		row["facilities"] = plan_facilities(row.name)
	customers = frappe.get_all(
		"Recreation Customer", filters={"property": property},
		fields=["name", "full_name", "phone"],
		order_by="modified desc", limit=50)
	return {"facilities": facilities, "visits": visits, "plans": plans,
	        "customers": customers}


@frappe.whitelist(methods=["POST"])
@require_roles("Hotel Admin", scope={"name": "Recreation Facility"})
def save_facility(property: str, facility_name: str, category: str = "Gym",
                  capacity: int = 1, access: str = "Both", price: float = 0,
                  status: str = "Open", opens: str | None = None,
                  closes: str | None = None, name: str | None = None,
                  slot_minutes: int | None = None) -> dict:
	payload = {
		"property": property,
		"facility_name": (facility_name or "").strip(),
		"category": category if category in CATEGORIES else "Gym",
		"capacity": max(1, cint(capacity)),
		"access": access if access in ACCESS else "Both",
		"price": max(0, flt(price)),
		"status": status if status in ("Open", "Maintenance") else "Open",
		"opens": opens or None,
		"closes": closes or None,
	}
	if slot_minutes is not None:  # pool or court sessions; 0 for none
		payload["slot_minutes"] = max(0, cint(slot_minutes))
	if name and frappe.db.exists("Recreation Facility", name):
		doc = frappe.get_doc("Recreation Facility", name)
		if doc.property != property:
			frappe.throw(_("That facility belongs to another property."), frappe.PermissionError)
		doc.update(payload)
		doc.save()
	else:
		doc = frappe.get_doc({"doctype": "Recreation Facility", **payload})
		doc.insert()
	return {"name": doc.name}


@frappe.whitelist(methods=["POST"])
@require_roles("Hotel Admin", scope={"name": "Recreation Plan", "facility": "Recreation Facility"})
def save_plan(property: str, plan_name: str, period: str = "Month",
              price: float = 0, visit_limit: int = 0,
              facility: str | None = None, name: str | None = None,
              facilities=None, members_allowed: int = 0,
              visit_limit_per: str = "Each person") -> dict:
	"""`facilities` (a list) is the access the plan gives: those facilities
	only. Leave it and `facility` blank for every facility."""
	if period not in PERIODS:
		frappe.throw(_("Unknown membership period."))
	if isinstance(facilities, str):
		facilities = frappe.parse_json(facilities or "[]")
	picked = sorted({*(facilities or []), *([facility] if facility else [])})
	for f in picked:
		if frappe.db.get_value("Recreation Facility", f, "property") != property:
			frappe.throw(_("That facility belongs to another property."))
	payload = {
		"property": property,
		"plan_name": (plan_name or "").strip(),
		"period": period,
		"price": max(0, flt(price)),
		"visit_limit": max(0, cint(visit_limit)),
		"members_allowed": max(0, cint(members_allowed)),
		"visit_limit_per": visit_limit_per if visit_limit_per in ("Each person", "Whole family") else "Each person",
		"facility": None,
		"facilities": [{"facility": f} for f in picked],
	}
	if name and frappe.db.exists("Recreation Plan", name):
		doc = frappe.get_doc("Recreation Plan", name)
		if doc.property != property:
			frappe.throw(_("That plan belongs to another property."), frappe.PermissionError)
		doc.update(payload)
		doc.save()
	else:
		doc = frappe.get_doc({"doctype": "Recreation Plan", **payload})
		doc.insert()
	return {"name": doc.name}


@frappe.whitelist(methods=["POST"])
@require_roles(*DESK)
def register_customer(property: str, full_name: str, phone: str | None = None,
                      email: str | None = None) -> dict:
	"""An external customer. This is not a hotel guest and not a stay."""
	name = (full_name or "").strip()
	if not name:
		frappe.throw(_("The customer's name is required."))
	doc = frappe.get_doc({
		"doctype": "Recreation Customer",
		"property": property,
		"full_name": name,
		"phone": (phone or "").strip() or None,
		"email": (email or "").strip() or None,
	}).insert()
	return {"name": doc.name, "full_name": doc.full_name}


def _take(property: str, amount: float, mode: str, reference: str) -> None:
	"""Money the desk takes goes in the cashier's till, like any other
	payment, where the property uses tills. It is an operational receipt
	(receipt()), not a room folio and not a tax invoice."""
	if flt(amount) <= 0:
		return
	from kamra.cashier import record_cashier_txn, tills_required
	if tills_required(property):
		record_cashier_txn(property, "Payment", mode or "Cash", flt(amount),
		                   reference=reference[:140])


@frappe.whitelist(methods=["POST"])
@require_roles(*DESK, scope={"customer": "Recreation Customer", "plan": "Recreation Plan"})
def sell_membership(customer: str, plan: str, starts_on: str | None = None,
                    paid: int = 1, mode: str = "Cash", voucher_code: str | None = None,
                    company: str | None = None, members=None, discount: float = 0,
                    discount_type: str = "Amount", discount_reason: str | None = None) -> dict:
	"""`voucher_code` takes a Discount Voucher off the plan's price. Or
	`discount` (an amount, or a percent with `discount_type` Percent) is
	typed in at the desk, with a `discount_reason`, by staff allowed to
	give one (Recreation Membership: Give discount).
	`company` (a Corporate Account, Hotel Admin only) bills the membership
	to the company's account instead of the desk taking money. `members`
	(customers) share a family plan's visits with the holder."""
	if isinstance(members, str):
		members = frappe.parse_json(members or "[]")
	return _sell(customer, plan, starts_on, paid, mode, voucher_code=voucher_code,
	             company=company, members=members,
	             typed=(flt(discount), discount_type, discount_reason) if flt(discount) else None)


@frappe.whitelist(methods=["POST"])
@require_roles(*DESK, scope={"membership": "Recreation Membership"})
def renew_membership(membership: str, paid: int = 1, mode: str = "Cash") -> dict:
	"""The same plan again, from the day after this one ends (or today,
	when it has already lapsed)."""
	old = frappe.get_doc("Recreation Membership", membership)
	if old.status == "Cancelled":
		frappe.throw(_("A cancelled membership can't be renewed. Sell a new one."))
	start = max(getdate(add_days(old.ends_on, 1)), getdate(nowdate()))
	return _sell(old.customer, old.plan, str(start), paid, mode, renewed_from=old.name,
	             company=old.get("company"), members=[m.customer for m in old.get("members") or []])


def _sell(customer, plan, starts_on, paid, mode, renewed_from=None, voucher_code=None,
          company=None, members=None, typed=None) -> dict:
	plan_doc = frappe.get_doc("Recreation Plan", plan)
	cust = frappe.get_doc("Recreation Customer", customer)
	if cust.property != plan_doc.property:
		frappe.throw(_("That customer is not at this property."))
	family = _family_rows(plan_doc, customer, members)
	voucher, discount = _plan_discount(plan_doc.property, voucher_code, flt(plan_doc.price))
	reason = None
	if typed:
		if voucher:
			frappe.throw(_("Use a voucher or type a discount, not both."))
		discount, reason = _typed_discount(plan_doc.property, flt(plan_doc.price), *typed)
	if company:
		_assert_may_bill_company(company)
		paid, mode = 1, "Company account"
	start = getdate(starts_on or nowdate())
	doc = frappe.get_doc({
		"doctype": "Recreation Membership",
		"property": plan_doc.property,
		"customer": customer,
		"customer_name": cust.full_name,
		"plan": plan,
		"plan_name": plan_doc.plan_name,
		"starts_on": start,
		"ends_on": _end(start, plan_doc.period),
		"status": "Active",
		"visits_used": 0,
		"amount": flt(plan_doc.price) - discount,
		"paid": 1 if cint(paid) else 0,
		"payment_mode": (mode or "Cash") if cint(paid) else None,
		"renewed_from": renewed_from,
		"members": family,
		"voucher": voucher,
		"discount": discount,
		"discount_reason": reason and reason[:140],
		"company": company or None,
	}).insert()
	if voucher:
		from kamra.pricing import consume_voucher_use
		consume_voucher_use(voucher)
	if company:
		doc.db_set("company_folio", _bill_company(doc))
	elif doc.paid:
		_take(doc.property, doc.amount, doc.payment_mode, f"Membership {doc.name}")
		if flt(doc.amount) > 0:  # a voucher can make it free: nothing was sold
			from kamra import localization as loc
			loc.emit_fiscal_event(
				loc.pack_for(doc.property), "membership_sold", "Recreation Membership",
				doc.name, property=doc.property, department="Recreation",
				amount=flt(doc.amount), mode=doc.payment_mode, plan=plan,
				renewal=bool(renewed_from))
	from kamra.localization import money_text
	log_row("membership_renewed" if renewed_from else "membership_sold", "Recreation Membership", doc.name,
	        doc.property, f"{doc.customer_name}: {doc.plan_name} to {doc.ends_on}, "
	        f"{money_text(doc.property, doc.amount)} {doc.payment_mode or 'unpaid'}"
	        + (f", discount {money_text(doc.property, discount)}" if discount else ""), reason)
	return {"name": doc.name, "starts_on": str(doc.starts_on),
	        "ends_on": str(doc.ends_on), "amount": doc.amount, "receipt": doc.name}


def _note(doc, action: str, days: int = 0, note: str | None = None) -> None:
	doc.append("history", {"changed_on": nowdate(), "action": action, "days": days,
	                       "ends_on": doc.ends_on, "note": (note or "").strip()[:140] or None})
	doc.save()
	log_row(f"membership_{frappe.scrub(action)}", "Recreation Membership", doc.name, doc.property,
	        f"{doc.customer_name}: {doc.plan_name}" + (f", {days} day(s)" if days else "")
	        + f", runs to {doc.ends_on}" + (f". Note: {note.strip()}" if (note or "").strip() else ""))


@frappe.whitelist(methods=["POST"])
@require_roles(*DESK, scope={"membership": "Recreation Membership"})
def freeze_membership(membership: str, note: str | None = None) -> dict:
	"""Pause (suspend) a membership: it covers no visits while frozen, and
	unfreezing adds the frozen days to its end."""
	doc = frappe.get_doc("Recreation Membership", membership, for_update=True)
	if doc.status != "Active" or getdate(doc.ends_on) < getdate(nowdate()):
		frappe.throw(_("Only an active membership can be frozen."))
	doc.status = "Frozen"
	doc.frozen_on = nowdate()
	_note(doc, "Freeze", 0, note)
	return {"name": doc.name, "status": doc.status, "ends_on": str(doc.ends_on)}


@frappe.whitelist(methods=["POST"])
@require_roles(*DESK, scope={"membership": "Recreation Membership"})
def unfreeze_membership(membership: str, note: str | None = None) -> dict:
	doc = frappe.get_doc("Recreation Membership", membership, for_update=True)
	if doc.status != "Frozen":
		frappe.throw(_("That membership is not frozen."))
	days = max((getdate(nowdate()) - getdate(doc.frozen_on or nowdate())).days, 0)
	doc.ends_on = add_days(doc.ends_on, days)
	doc.status = "Active"
	doc.frozen_on = None
	_note(doc, "Unfreeze", days, note)
	return {"name": doc.name, "status": doc.status, "ends_on": str(doc.ends_on), "days": days}


@frappe.whitelist(methods=["POST"])
@require_roles("Hotel Admin", scope={"membership": "Recreation Membership"})
def extend_membership(membership: str, days: int, note: str | None = None) -> dict:
	"""Add days to a membership without charging, e.g. to make up for a
	closed pool. An expired one that now reaches today is active again."""
	days = cint(days)
	if not 1 <= days <= 366:
		frappe.throw(_("Extend by 1 to 366 days."))
	doc = frappe.get_doc("Recreation Membership", membership, for_update=True)
	if doc.status == "Cancelled":
		frappe.throw(_("A cancelled membership can't be extended."))
	doc.ends_on = add_days(doc.ends_on, days)
	if doc.status == "Expired" and getdate(doc.ends_on) >= getdate(nowdate()):
		doc.status = "Active"
	_note(doc, "Extend", days, note)
	return {"name": doc.name, "status": doc.status, "ends_on": str(doc.ends_on)}


def _memberships(customer: str, facility: str | None = None) -> list[dict]:
	"""A customer's memberships, newest first, with the visits left and
	the facilities each opens (`opens_here` for `facility`)."""
	names = {}
	out = []
	rows = frappe.get_all(
		"Recreation Membership",
		filters={"name": ["in", held_or_shared(customer) or [""]],
		         "status": ["!=", "Cancelled"]},
		fields=["name", "plan", "plan_name", "status", "starts_on", "ends_on",
		        "visits_used", "frozen_on", "customer", "customer_name", "company"],
		order_by="ends_on desc")
	plans = plans_info(m.plan for m in rows)
	mine = person_visits(customer, [m.name for m in rows if plans.get(m.plan, (0, [], False))[2]])
	for m in rows:
		limit, opens, each = plans.get(m.plan, (0, [], False))
		used = mine.get(m.name, 0) if each else cint(m.visits_used)
		for f in opens:
			if f not in names:
				names[f] = frappe.db.get_value("Recreation Facility", f, "facility_name")
		out.append({
			"name": m.name, "plan_name": m.plan_name, "status": m.status,
			"starts_on": str(m.starts_on), "ends_on": str(m.ends_on),
			"frozen_on": str(m.frozen_on) if m.frozen_on else None,
			"visits_left": max(limit - used, 0) if limit else None,
			"facilities": [names[f] for f in opens],
			"opens_here": (not opens or facility in opens) if facility else None,
			**_family_and_company(m, customer),
		})
	return out


def _expiring(property: str, days: int = 7) -> list[dict]:
	today = nowdate()
	return frappe.get_all(
		"Recreation Membership",
		filters={"property": property, "status": "Active",
		         "ends_on": ["between", [today, add_days(today, days)]]},
		fields=["name", "customer", "customer_name", "plan_name", "ends_on"],
		order_by="ends_on asc")


def expire_memberships() -> int:
	"""Daily: memberships past their last day are Expired."""
	names = frappe.get_all("Recreation Membership", pluck="name",
	                       filters={"status": "Active", "ends_on": ["<", nowdate()]})
	for name in names:
		frappe.db.set_value("Recreation Membership", name, "status", "Expired",
		                    update_modified=False)
	return len(names)


@frappe.whitelist(methods=["POST"])
@require_roles(*DESK, scope={"facility": "Recreation Facility", "customer": "Recreation Customer"})
def check_in(facility: str, reservation: str | None = None,
             customer: str | None = None, complimentary: int = 0,
             mode: str = "Cash") -> dict:
	"""One person into a facility. In-house guests are a reservation that
	is checked in. External customers are a recreation customer, usually
	on a membership. Capacity and hours are enforced. A walk-in pays by
	`mode` (Cash by default) into the till."""
	return _enter(facility, reservation, customer, complimentary, mode)


def _assess(fac, reservation=None, customer=None, complimentary=0, booking=None) -> dict:
	"""Whether this person may come into this facility now, and how they
	pay. `problems` lists every reason to turn them away; empty means
	check_in lets them in. `tax` and `rounding` are what a walk-in pays on
	top of `amount`; a guest's bill adds its own."""
	price = flt(booking.price) if booking else flt(fac.price)
	treatment = booking.treatment if booking else None
	inside = _inside(fac.name)
	out = {"who": "", "kind": None, "guest": None, "room": None, "room_number": None, "membership": None,
	       "mode": "Complimentary", "amount": 0.0, "tax": 0.0, "rounding": 0.0,
	       "inside": inside,
	       "capacity": int(fac.capacity or 1), "problems": []}
	problems = out["problems"]
	if not _open_now(fac):
		problems.append(_("{0} is not open.").format(fac.facility_name))
	if inside >= int(fac.capacity or 1):
		problems.append(_("{0} is at capacity ({1}).").format(fac.facility_name, fac.capacity))
	if bool(reservation) == bool(customer):
		problems.append(_("Say who is coming in: a checked-in guest or an external customer."))
		return out
	covered = None
	if reservation:
		res = frappe.db.get_value(
			"Reservation", reservation,
			["status", "property", "guest", "guest_name", "room"], as_dict=True)
		if not res or res.property != fac.property or res.status != "Checked In":
			problems.append(_("That guest is not checked in at this property."))
			return out
		out.update(kind="guest", guest=res.guest, room=res.room,
		           room_number=room_number(res.room) or None,
		           who=res.guest_name or _("Guest"))
	else:
		cust = frappe.db.get_value(
			"Recreation Customer", customer, ["property", "full_name"], as_dict=True)
		if not cust or cust.property != fac.property:
			problems.append(_("That customer is not at this property."))
			return out
		out.update(kind="customer", who=cust.full_name)
		# a membership opens the facility; a treatment is paid for
		covered = None if treatment else _covering(customer, fac, nowdate())
	if covered:
		out.update(membership=covered.name, mode="Membership")
	elif reservation and fac.access == "Paid" and cint(complimentary):
		problems.append(_("{0} is paid access. Complimentary is not available.").format(fac.facility_name))
	elif (fac.access == "Complimentary" and not treatment) or price == 0 or (
		reservation and cint(complimentary) and fac.access == "Both"
	):
		pass
	else:
		out.update(mode="Folio" if reservation else "Cash", amount=price)
		if not reservation:
			out["tax"], out["rounding"] = _walk_in_tax(fac, price, treatment)
	return out


def _enter(facility, reservation=None, customer=None, complimentary=0,
           mode="Cash", booking=None) -> dict:
	fac = frappe.get_doc("Recreation Facility", facility)
	frappe.db.get_value("Recreation Facility", fac.name, "name", for_update=True)
	treatment = booking.treatment if booking else None
	pay_by = mode or "Cash"
	check = _assess(fac, reservation, customer, complimentary, booking)
	if check["problems"]:
		frappe.throw(check["problems"][0])
	who, guest, membership = check["who"], check["guest"], check["membership"]
	mode, amount, tax, rounding = check["mode"], check["amount"], check["tax"], check["rounding"]
	visit = frappe.get_doc({
		"doctype": "Recreation Visit",
		"property": fac.property,
		"facility": fac.name,
		"facility_name": fac.facility_name,
		"reservation": reservation,
		"guest": guest,
		"customer": customer,
		"membership": membership,
		"who": who,
		"status": "In",
		"started_at": now_datetime(),
		"payment_mode": mode,
		"amount": amount,
		"tax": tax,
		"rounding": rounding,
		"booking": booking.name if booking else None,
	}).insert()
	if mode == "Cash":
		from kamra.ledger import calc_digits
		frappe.db.set_value("Recreation Visit", visit.name, "paid_by", pay_by)
		paid = flt(amount + tax + rounding, calc_digits(fac.property))
		_take(fac.property, paid, pay_by, f"Recreation {visit.name}")
		if paid > 0:
			from kamra import localization as loc
			loc.emit_fiscal_event(
				loc.pack_for(fac.property), "service_sold", "Recreation Visit",
				visit.name, property=fac.property,
				department=loc.facility_department(fac.name),
				amount=flt(amount), tax=flt(tax), rounding=flt(rounding),
				mode=pay_by, facility=fac.name, treatment=treatment)
	if booking:
		frappe.db.set_value("Recreation Booking", booking.name,
		                    {"status": "Checked In", "visit": visit.name})
	if mode == "Folio":
		from kamra.api import _post_folio_charge
		from kamra.folio import open_folio
		res_doc = frappe.get_doc("Reservation", reservation)
		folio = open_folio(res_doc)
		charge_type, label, rate = _visit_charge(fac, treatment)
		_post_folio_charge(folio, charge_type, label, amount, gst_rate=rate,
		                   reservation=res_doc.name, levy=1)
	if membership:
		# one statement: family members checking in at once must both count
		frappe.db.sql("update `tabRecreation Membership` set visits_used = ifnull(visits_used, 0) + 1"
		              " where name = %s", membership)
	from kamra.localization import money_text
	log_row("recreation_entry", "Recreation Visit", visit.name, fac.property,
	        f"{who}: {fac.facility_name}, {mode}" + (f" {money_text(fac.property, amount)}" if amount else ""))
	return {"name": visit.name, "payment_mode": mode, "amount": amount, "tax": tax,
	        "rounding": rounding, "who": who,
	        "receipt": visit.name if mode == "Cash" else None}


@frappe.whitelist(methods=["POST"])
@require_roles(*DESK, scope={"visit": "Recreation Visit"})
def check_out(visit: str) -> dict:
	doc = frappe.get_doc("Recreation Visit", visit)
	if doc.status != "In":
		frappe.throw(_("That visit is already closed."))
	doc.status = "Out"
	doc.ended_at = now_datetime()
	doc.save()
	if doc.booking:
		frappe.db.set_value("Recreation Booking", doc.booking, "status", "Completed")
	log_row("recreation_exit", "Recreation Visit", doc.name, doc.property, f"{doc.who}: {doc.facility_name}")
	return {"name": doc.name, "status": doc.status}


@frappe.whitelist()
@require_roles(*DESK, scope={"facility": "Recreation Facility",
                             "customer": "Recreation Customer", "reservation": "Reservation"})
def verify(facility: str, customer: str | None = None, reservation: str | None = None,
           code: str | None = None, complimentary: int = 0) -> dict:
	"""What check_in would do, without doing it: who this is (a scanned
	pass, a guest or a customer), their memberships and visits left,
	whether one opens this facility, room left inside, how they pay, and
	every reason to turn them away (`problems`)."""
	if code:
		kind, name = read_pass(code)
		customer, reservation = (name, None) if kind == "C" else (None, name)
	fac = frappe.get_doc("Recreation Facility", facility)
	check = _assess(fac, reservation, customer, complimentary)
	check.pop("guest")
	return {**check, "customer": customer, "reservation": reservation,
	        "facility_name": fac.facility_name,
	        "memberships": _memberships(customer, fac.name)
	        if check["kind"] == "customer" else []}


@frappe.whitelist()
@require_roles(*DESK)
def find(property: str, q: str) -> list[dict]:
	"""Desk search: in-house guests (name, room or booking number) and
	recreation customers (name, phone or number)."""
	q = (q or "").strip()
	if len(q) < 2:
		return []
	like = f"%{q}%"
	stays = frappe.get_all(
		"Reservation", filters={"property": property, "status": "Checked In"},
		or_filters=[["guest_name", "like", like], ["room.room_number", "like", like], ["name", "like", like]],
		fields=["name", "guest_name", "room"], limit=10)
	customers = frappe.get_all(
		"Recreation Customer", filters={"property": property},
		or_filters={"full_name": ["like", like], "phone": ["like", like], "name": ["like", like]},
		fields=["name", "full_name", "phone"], limit=10)
	from kamra.guest_contact import can_view_contact, mask_value
	shown = (lambda v: v) if can_view_contact() else mask_value
	return [{"kind": "guest", "reservation": s.name, "label": s.guest_name, "detail": s.room}
	        for s in number_rooms(stays)] + [
		{"kind": "customer", "customer": c.name, "label": c.full_name, "detail": shown(c.phone)}
		for c in customers]


@frappe.whitelist()
@require_roles(*DESK, "Finance")
def overview(property: str) -> dict:
	"""Today at a glance: visitors, who is inside, guests against outside
	customers, memberships, today's treatments and sessions, revenue."""
	today = nowdate()
	day = ["between", [f"{today} 00:00:00", f"{today} 23:59:59"]]
	visits = frappe.get_all("Recreation Visit", filters={"property": property, "started_at": day},
	                        fields=["reservation"])
	booked = frappe.get_all(
		"Recreation Booking",
		filters={"property": property, "starts_at": day,
		         "status": ["not in", ["Cancelled", "No Show"]]},
		fields=["treatment"])
	guests = sum(1 for v in visits if v.reservation)
	treatments = sum(1 for b in booked if b.treatment)
	return {
		"visitors": len(visits),
		"inside": frappe.db.count("Recreation Visit", {"property": property, "status": "In"}),
		"guests": guests, "external": len(visits) - guests,
		"active_memberships": frappe.db.count("Recreation Membership", {
			"property": property, "status": "Active", "ends_on": [">=", today]}),
		"expiring": _expiring(property),
		"treatments": treatments, "sessions": len(booked) - treatments,
		"revenue": revenue(property, today)["total"],
	}


@frappe.whitelist()
@require_roles(*DESK, "Finance")
def revenue(property: str, date: str | None = None) -> dict:
	"""What the desk took on one day: folio, cash and membership fees.
	Cash and membership fees are operational totals. Folio amounts are
	also on the guest bill."""
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	day = str(getdate(date or nowdate()))
	start = get_datetime(f"{day} 00:00:00")
	end = get_datetime(f"{day} 23:59:59")
	visits = frappe.get_all(
		"Recreation Visit",
		filters={"property": property, "started_at": ["between", [start, end]]},
		fields=["payment_mode", "amount"])
	memberships = frappe.get_all(
		"Recreation Membership",
		filters={"property": property, "starts_on": day, "paid": 1},
		fields=["amount"])
	out = {"folio": 0.0, "cash": 0.0, "membership": 0.0, "visits": len(visits)}
	for row in visits:
		if row.payment_mode == "Folio":
			out["folio"] += float(row.amount or 0)
		elif row.payment_mode == "Cash":
			out["cash"] += float(row.amount or 0)
	out["membership"] = sum(float(m.amount or 0) for m in memberships)
	out["total"] = round(out["folio"] + out["cash"] + out["membership"], digits)
	return out


# ── Spa treatments and pool / court sessions ─────────────────────────────────
# One booking record for both: a facility for a time range, with a
# treatment and a therapist for the spa. A room or a pool never takes more
# overlapping bookings than its capacity (a treatment room is capacity 1),
# and a therapist never has two at once. On arrival the booking becomes a
# visit and is paid like any visit (folio, till, or complimentary).

def _dt(value) -> datetime:
	return get_datetime(value)


# a booking holds its place unless it was cancelled or a no-show
_HOLDS = "status IN ('Pending', 'Confirmed', 'Checked In', 'Completed')"
# the day's bookings for one room and a list of therapists (availability)
# (the status list is _HOLDS, written out so the query is one plain string)
_DAY_HELD = """SELECT facility, therapist, starts_at, ends_at
	FROM `tabRecreation Booking`
	WHERE (facility = %(room)s OR therapist IN %(staff)s)
	  AND status IN ('Pending', 'Confirmed', 'Checked In', 'Completed')
	  AND starts_at < %(last)s AND ends_at > %(first)s"""
assert _HOLDS in _DAY_HELD
_OVERLAP = {
	"facility": f"""SELECT name FROM `tabRecreation Booking`
		WHERE facility = %(value)s AND {_HOLDS}
		  AND starts_at < %(ends)s AND ends_at > %(starts)s""",
	"therapist": f"""SELECT name FROM `tabRecreation Booking`
		WHERE therapist = %(value)s AND {_HOLDS}
		  AND starts_at < %(ends)s AND ends_at > %(starts)s""",
}


def _overlapping(field: str, value: str, starts, ends, lock: bool = True) -> int:
	"""Bookings of this facility (or therapist) that overlap the range,
	read with a lock when booking so two desks can't both take the last
	place."""
	sql = _OVERLAP[field] + (" FOR UPDATE" if lock else "")
	return len(frappe.db.sql(sql, {"value": value, "starts": starts, "ends": ends}))


def slots(facility: str, day: str | None = None) -> list[dict]:
	"""The sessions of a facility with session minutes, opening to closing
	on one day, with how many places each still has."""
	fac = frappe.get_doc("Recreation Facility", facility)
	step = cint(fac.get("slot_minutes"))
	if step <= 0:
		return []
	day = getdate(day or nowdate())
	opens = as_time(fac.opens) or time(0, 0)
	closes = as_time(fac.closes) or time(23, 59, 59)
	start = datetime.combine(day, opens)
	end = datetime.combine(day if closes > opens else add_days(day, 1), closes)
	out = []
	while start + timedelta(minutes=step) <= end:
		stop = start + timedelta(minutes=step)
		taken = _overlapping("facility", fac.name, start, stop, lock=False)
		out.append({"starts_at": str(start), "ends_at": str(stop),
		            "free": max(int(fac.capacity or 1) - taken, 0)})
		start = stop
	return out


@frappe.whitelist()
@require_roles(*DESK, scope={"facility": "Recreation Facility"})
def facility_slots(facility: str, day: str | None = None) -> list[dict]:
	return slots(facility, day)


@frappe.whitelist(methods=["POST"])
@require_roles(*DESK, scope={"facility": "Recreation Facility",
                             "customer": "Recreation Customer"})
def book(facility: str, starts_at: str, reservation: str | None = None,
         customer: str | None = None, treatment: str | None = None,
         therapist: str | None = None, ends_at: str | None = None,
         pending: int = 0, addons=None) -> dict:
	"""Book a treatment (with a therapist, in a treatment room) or a pool /
	court session. The end comes from the treatment's minutes or the
	facility's session minutes unless given. `pending` books it
	unconfirmed; it holds the place all the same. `addons` (add-on
	treatments) add their minutes and price to the treatment. A therapist
	is refused for a treatment they don't give, and outside their working
	hours, on a break or on a day off."""
	fac = frappe.get_doc("Recreation Facility", facility)
	# one booking at a time per room and per therapist: the overlap counts
	# below run under these locks
	frappe.db.get_value("Recreation Facility", fac.name, "name", for_update=True)
	if bool(reservation) == bool(customer):
		frappe.throw(_("Say who the booking is for: a checked-in guest or an external customer."))
	if fac.status != "Open":
		frappe.throw(_("{0} is not open.").format(fac.facility_name))
	tr = None
	if treatment:
		tr = frappe.db.get_value("Recreation Treatment", treatment,
		                         ["property", "duration", "price", "treatment_name", "disabled"],
		                         as_dict=True)
		if not tr or tr.property != fac.property or tr.disabled:
			frappe.throw(_("That treatment is not offered here."))
	if therapist:
		th = frappe.db.get_value("Recreation Therapist", therapist,
		                         ["property", "disabled"], as_dict=True, for_update=True)
		if not th or th.property != fac.property or th.disabled:
			frappe.throw(_("That therapist is not at this property."))
	extras = _addon_rows(fac.property, treatment, addons)
	starts = _dt(starts_at)
	minutes = (cint(tr.duration) + sum(x["minutes"] for x in extras)) if tr \
		else cint(fac.get("slot_minutes"))
	ends = _dt(ends_at) if ends_at else (starts + timedelta(minutes=minutes) if minutes else None)
	if not ends or ends <= starts:
		frappe.throw(_("Give the booking an end time."))
	if not (within_hours(starts.time(), as_time(fac.opens), as_time(fac.closes))
	        and within_hours(ends.time(), as_time(fac.opens), as_time(fac.closes))):
		frappe.throw(_("{0} is closed at that time.").format(fac.facility_name))
	if _overlapping("facility", fac.name, starts, ends) >= int(fac.capacity or 1):
		frappe.throw(_("{0} is fully booked then.").format(fac.facility_name))
	if therapist and _overlapping("therapist", therapist, starts, ends):
		frappe.throw(_("That therapist already has a booking then."))
	if therapist:
		problem = therapist_problem(therapist, starts, ends, treatment)
		if problem:
			frappe.throw(problem)
	if reservation:
		res = frappe.db.get_value("Reservation", reservation,
		                          ["property", "status", "guest_name"], as_dict=True)
		if not res or res.property != fac.property or res.status not in (
				"Confirmed", "Checked In"):
			frappe.throw(_("That stay is not booked at this property."))
		who = res.guest_name
	else:
		cust = frappe.db.get_value("Recreation Customer", customer,
		                           ["property", "full_name"], as_dict=True)
		if not cust or cust.property != fac.property:
			frappe.throw(_("That customer is not at this property."))
		who = cust.full_name
	doc = frappe.get_doc({
		"doctype": "Recreation Booking", "property": fac.property,
		"facility": fac.name, "facility_name": fac.facility_name,
		"treatment": treatment or None, "therapist": therapist or None,
		"starts_at": starts, "ends_at": ends, "reservation": reservation,
		"customer": customer, "who": who,
		"status": "Pending" if cint(pending) else "Confirmed",
		"price": (flt(tr.price) + sum(x["price"] for x in extras)) if tr else flt(fac.price),
		"addons": extras,
	}).insert()
	return {"name": doc.name, "starts_at": str(doc.starts_at),
	        "ends_at": str(doc.ends_at), "price": doc.price, "status": doc.status}


@frappe.whitelist(methods=["POST"])
@require_roles(*DESK, scope={"booking": "Recreation Booking"})
def arrive(booking: str, complimentary: int = 0, mode: str = "Cash") -> dict:
	"""The booked guest or customer is here: it becomes a visit, paid like
	one (the treatment's price, else the facility's)."""
	doc = frappe.get_doc("Recreation Booking", booking, for_update=True)
	if doc.status not in ("Pending", "Confirmed"):
		frappe.throw(_("That booking is already {0}.").format(_(doc.status).lower()))
	return _enter(doc.facility, doc.reservation, doc.customer, complimentary, mode,
	              booking=doc)


@frappe.whitelist(methods=["POST"])
@require_roles(*DESK, scope={"booking": "Recreation Booking"})
def confirm_booking(booking: str) -> dict:
	doc = frappe.get_doc("Recreation Booking", booking)
	if doc.status != "Pending":
		frappe.throw(_("That booking is already {0}.").format(_(doc.status).lower()))
	doc.status = "Confirmed"
	doc.save()
	return {"name": doc.name, "status": doc.status}


@frappe.whitelist(methods=["POST"])
@require_roles(*DESK, scope={"booking": "Recreation Booking"})
def cancel_booking(booking: str, no_show: int = 0) -> dict:
	doc = frappe.get_doc("Recreation Booking", booking)
	if doc.status not in ("Pending", "Confirmed"):
		frappe.throw(_("That booking is already {0}.").format(_(doc.status).lower()))
	doc.status = "No Show" if cint(no_show) else "Cancelled"
	doc.save()
	return {"name": doc.name, "status": doc.status}


@frappe.whitelist()
@require_roles(*DESK)
def bookings(property: str, day: str | None = None, days: int = 1,
             facility: str | None = None, therapist: str | None = None,
             status: str | None = None) -> list[dict]:
	"""Bookings from `day` for `days` days (a week view is 7), optionally
	for one facility, one therapist or one status. `payment` is how the
	visit was paid once they arrived (Folio, Cash, Membership,
	Complimentary), empty before."""
	start = getdate(day or nowdate())
	end = add_days(start, min(max(cint(days), 1), 31) - 1)
	filters = {"property": property,
	           "starts_at": ["between", [f"{start} 00:00:00", f"{end} 23:59:59"]]}
	for key, value in (("facility", facility), ("therapist", therapist), ("status", status)):
		if value:
			filters[key] = value
	rows = frappe.get_all(
		"Recreation Booking", filters=filters,
		fields=["name", "facility", "facility_name", "treatment", "therapist",
		        "starts_at", "ends_at", "who", "reservation", "customer", "status",
		        "price", "visit"],
		order_by="starts_at asc")
	visits = [r.visit for r in rows if r.visit]
	paid = dict(frappe.get_all("Recreation Visit", filters={"name": ["in", visits]},
	                           fields=["name", "payment_mode"], as_list=True)) if visits else {}
	for r in rows:
		r["payment"] = paid.get(r.visit)
	return rows


@frappe.whitelist(methods=["POST"])
@require_roles("Hotel Admin")
def save_treatment(property: str, treatment_name: str, duration: int = 60,
                   price: float = 0, facility: str | None = None,
                   name: str | None = None, disabled: int = 0,
                   category: str | None = None, kind: str = "Treatment",
                   includes=None) -> dict:
	"""`kind` Treatment, Package (`includes`: the treatments sold together,
	its minutes are theirs added up, its price is its own) or Add-on (sold
	on top of a treatment booking; may take 0 minutes)."""
	kind = kind if kind in KINDS else "Treatment"
	items = _package_rows(property, includes) if kind == "Package" else []
	if kind == "Package" and not items:
		frappe.throw(_("A package needs the treatments it includes."))
	minutes = sum(i["minutes"] for i in items) if items else cint(duration)
	return _save("Recreation Treatment", name, property, {
		"treatment_name": (treatment_name or "").strip(),
		"duration": max(0 if kind == "Add-on" else 5, minutes), "price": max(0, flt(price)),
		"facility": facility or None, "disabled": cint(disabled),
		"category": (category or "").strip() or None, "kind": kind, "includes": items})


@frappe.whitelist(methods=["POST"])
@require_roles("Hotel Admin")
def save_therapist(property: str, therapist_name: str, name: str | None = None,
                   disabled: int = 0, skills=None, hours=None) -> dict:
	"""`skills`: the treatments they give (none: every treatment). `hours`:
	rows of {kind: Work, Break or Day off, weekday (blank: every day),
	on_date (one date only), starts, ends}. No Work rows: no limits. Left
	out (None), both stay as they are."""
	payload = {"therapist_name": (therapist_name or "").strip(), "disabled": cint(disabled)}
	if skills is not None:
		payload["skills"] = _package_rows(property, skills, ("Treatment", "Package"))
	if hours is not None:
		payload["hours"] = _hour_rows(hours)
	return _save("Recreation Therapist", name, property, payload)


def _save(doctype: str, name, property: str, payload: dict) -> dict:
	from kamra.authz import assert_property_access
	assert_property_access(property)
	if payload.get("facility") and frappe.db.get_value(
			"Recreation Facility", payload["facility"], "property") != property:
		frappe.throw(_("That facility belongs to another property."))
	if name and frappe.db.exists(doctype, name):
		doc = frappe.get_doc(doctype, name)
		if doc.property != property:
			frappe.throw(_("That belongs to another property."), frappe.PermissionError)
		doc.update(payload)
		doc.save()
	else:
		doc = frappe.get_doc({"doctype": doctype, "property": property, **payload}).insert()
	return {"name": doc.name}


@frappe.whitelist()
@require_roles(*DESK)
def spa_setup(property: str) -> dict:
	return {
		"treatments": _with_children("Recreation Treatment", frappe.get_all(
			"Recreation Treatment", filters={"property": property, "disabled": 0},
			fields=["name", "treatment_name", "duration", "price", "facility",
			        "category", "kind"],
			order_by="category asc, treatment_name asc"), includes="treatment"),
		"therapists": _with_children("Recreation Therapist", frappe.get_all(
			"Recreation Therapist", filters={"property": property, "disabled": 0},
			fields=["name", "therapist_name"], order_by="therapist_name asc"),
			skills="treatment", hours=None),
	}


# ── QR passes ────────────────────────────────────────────────────────────────
# A pass is "KRP-C-<customer>-<sig>" or "KRP-R-<reservation>-<sig>", signed
# with the site's secret so it can't be made up from a name. The desk scans
# it (a scanner types into the box) instead of picking the person.

def _sig(kind: str, name: str) -> str:
	from frappe.utils.password import get_encryption_key
	key = get_encryption_key().encode()
	return hmac.new(key, f"{kind}:{name}".encode(), hashlib.sha256).hexdigest()[:16]


def pass_code(kind: str, name: str) -> str:
	return f"KRP-{kind}-{name}-{_sig(kind, name)}"


def read_pass(code: str) -> tuple[str, str]:
	"""('R', reservation) or ('C', customer); refuses anything not signed here."""
	code = (code or "").strip()
	try:
		head, kind, rest = code.split("-", 2)
		name, sig = rest.rsplit("-", 1)
	except ValueError:
		frappe.throw(_("That is not a recreation pass."))
	if head != "KRP" or kind not in ("R", "C") or not hmac.compare_digest(sig, _sig(kind, name)):
		frappe.throw(_("That is not a recreation pass."))
	return kind, name


@frappe.whitelist()
@require_roles(*DESK, scope={"customer": "Recreation Customer", "reservation": "Reservation"})
def entry_pass(customer: str | None = None, reservation: str | None = None) -> dict:
	"""A member's or an in-house guest's pass: the code and its QR (data URI)."""
	if bool(customer) == bool(reservation):
		frappe.throw(_("Pick a customer or a stay."))
	code = pass_code("C", customer) if customer else pass_code("R", reservation)
	from kamra.zatca import qr_svg_data_uri
	return {"code": code, "qr": qr_svg_data_uri(code)}


@frappe.whitelist(methods=["POST"])
@require_roles(*DESK, scope={"facility": "Recreation Facility"})
def check_in_by_pass(facility: str, code: str, complimentary: int = 0) -> dict:
	kind, name = read_pass(code)
	if kind == "R":
		return _enter(facility, reservation=name, complimentary=complimentary)
	return _enter(facility, customer=name, complimentary=complimentary)


# ── Receipts, reports and the membership ledger ──────────────────────────────

@frappe.whitelist()
@require_roles(*DESK, "Finance")
def receipt(name: str) -> dict:
	"""A walk-in's or a membership's receipt: the record's number is the
	receipt number. An operational receipt, not a tax invoice. `amount` is
	the price, `tax` what a walk-in paid on top of it (the tax on services,
	and the levy where extras carry one), `rounding` the bill's rounding line,
	`total` what was taken."""
	from kamra.authz import assert_property_access
	from kamra.ledger import calc_digits
	doctype = "Recreation Membership" if frappe.db.exists("Recreation Membership", name) \
		else "Recreation Visit"
	doc = frappe.get_doc(doctype, name)
	assert_property_access(doc.property)
	if doctype == "Recreation Visit":
		if doc.payment_mode != "Cash":
			frappe.throw(_("Only a walk-in payment has a receipt here; folio charges are on the guest bill."))
		item = doc.facility_name
		if doc.booking:
			tr = frappe.db.get_value("Recreation Booking", doc.booking, "treatment")
			item = frappe.db.get_value("Recreation Treatment", tr, "treatment_name") if tr else item
		row = {"who": doc.who, "item": item, "date": str(doc.started_at)[:16],
		       "amount": flt(doc.amount), "tax": flt(doc.get("tax")),
		       "rounding": flt(doc.get("rounding")), "paid_by": doc.get("paid_by") or "Cash"}
	else:
		if not doc.paid:
			frappe.throw(_("This membership is not paid yet."))
		row = {"who": doc.customer_name,
		       "item": f"{doc.plan_name} ({doc.starts_on} - {doc.ends_on})",
		       "date": str(doc.creation)[:16], "amount": flt(doc.amount), "tax": 0.0,
		       "rounding": 0.0, "paid_by": doc.get("payment_mode") or "Cash"}
	row["total"] = flt(row["amount"] + row["tax"] + row["rounding"], calc_digits(doc.property))
	prop = frappe.db.get_value("Property", doc.property,
	                           ["property_name", "address_line", "city"], as_dict=True) or {}
	# receipt UI wants `address`; Property stores it as address_line
	return {"number": doc.name,
	        "property": {
	        	"property_name": prop.get("property_name"),
	        	"address": prop.get("address_line"),
	        	"city": prop.get("city"),
	        },
	        **row, "note": _("Receipt. Not a tax invoice.")}


@frappe.whitelist()
@require_roles(*DESK, "Finance")
def report(property: str, from_date: str | None = None, to_date: str | None = None) -> dict:
	"""Attendance, memberships, revenue by facility and by customer type,
	and hotel-guest against outside use, for a date range (default: this
	month so far)."""
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	from kamra.authz import assert_property_access
	assert_property_access(property)
	end = getdate(to_date or nowdate())
	start = getdate(from_date or end.replace(day=1))
	if (end - start).days > 366:
		frappe.throw(_("Pick a year or less."))
	visits = frappe.get_all(
		"Recreation Visit",
		filters={"property": property,
		         "started_at": ["between", [f"{start} 00:00:00", f"{end} 23:59:59"]]},
		fields=["facility", "facility_name", "reservation", "customer",
		        "payment_mode", "amount", "started_at"])
	sold = frappe.get_all(
		"Recreation Membership",
		filters={"property": property, "paid": 1, "starts_on": ["between", [start, end]]},
		fields=["plan", "amount"])
	by_facility: dict[str, dict] = {}
	by_day: dict[str, int] = {}
	use = {"guest": 0, "external": 0}
	revenue = {"guest": 0.0, "external": 0.0, "membership": 0.0}
	for v in visits:
		f = by_facility.setdefault(v.facility_name, {"visits": 0, "revenue": 0.0})
		f["visits"] += 1
		f["revenue"] += flt(v.amount)
		day = str(v.started_at)[:10]
		by_day[day] = by_day.get(day, 0) + 1
		kind = "guest" if v.reservation else "external"
		use[kind] += 1
		revenue[kind] += flt(v.amount)
	names = {f.name: f.facility_name for f in frappe.get_all(
		"Recreation Facility", filters={"property": property}, fields=["name", "facility_name"])}
	for m in sold:
		revenue["membership"] += flt(m.amount)
		opens = plan_facilities(m.plan)
		label = names.get(opens[0]) if len(opens) == 1 else _("Memberships (several facilities)")
		f = by_facility.setdefault(label, {"visits": 0, "revenue": 0.0})
		f["revenue"] += flt(m.amount)
	today = nowdate()
	active = frappe.db.count("Recreation Membership", {
		"property": property, "status": "Active", "ends_on": [">=", today]})
	expired = frappe.db.count("Recreation Membership", {
		"property": property, "status": ["in", ["Active", "Expired"]], "ends_on": ["<", today]})
	expiring = _expiring(property)
	for f in by_facility.values():
		f["revenue"] = round(f["revenue"], digits)
	return {
		"from_date": str(start), "to_date": str(end),
		"attendance": {"total": len(visits), "by_day": dict(sorted(by_day.items()))},
		"by_facility": by_facility,
		"use": use,
		"revenue": {**{k: round(v, digits) for k, v in revenue.items()},
		            "external_total": round(revenue["external"] + revenue["membership"], digits)},
		"memberships": {"active": active, "expired": expired, "expiring_soon": expiring},
	}


@frappe.whitelist()
@require_roles(*DESK, "Finance", scope={"customer": "Recreation Customer"})
def membership_ledger(customer: str) -> dict:
	"""Everything one customer bought and used, oldest first: each
	membership (and renewal) with its fee, each visit against it with the
	visits left, and what they paid at the desk."""
	cust = frappe.get_doc("Recreation Customer", customer)
	rows = []
	limits = {}
	for m in frappe.get_all(
			"Recreation Membership", filters={"customer": customer},
			fields=["name", "plan", "plan_name", "starts_on", "ends_on", "status",
			        "amount", "paid", "payment_mode", "renewed_from", "creation"]):
		limits[m.name] = cint(frappe.db.get_value("Recreation Plan", m.plan, "visit_limit"))
		rows.append({"at": str(m.starts_on), "kind": "Renewal" if m.renewed_from else "Membership",
		             "ref": m.name, "detail": f"{m.plan_name} {m.starts_on} - {m.ends_on}",
		             "status": m.status, "charged": flt(m.amount),
		             "paid": flt(m.amount) if m.paid else 0.0})
		for h in frappe.get_all(
				"Recreation Membership Change",
				filters={"parent": m.name, "parenttype": "Recreation Membership"},
				fields=["name", "changed_on", "action", "days", "ends_on", "note"], order_by="idx asc"):
			rows.append({"at": str(h.changed_on), "kind": h.action, "ref": h.name,
			             "detail": " · ".join(filter(None, [
			             	m.plan_name, _("{0} days").format(h.days) if h.days else None,
			             	_("ends {0}").format(h.ends_on), h.note])),
			             "charged": 0.0, "paid": 0.0})
	used: dict[str, int] = {}
	for v in frappe.get_all(
			"Recreation Visit", filters={"customer": customer},
			fields=["name", "facility_name", "membership", "payment_mode", "amount",
			        "tax", "rounding", "started_at"], order_by="started_at asc"):
		# a walk-in paid the tax on top; a guest's visit is on their bill
		paid = flt(v.amount) + flt(v.tax) + flt(v.rounding)
		row = {"at": str(v.started_at), "kind": "Visit", "ref": v.name,
		       "detail": v.facility_name, "charged": paid,
		       "paid": paid if v.payment_mode == "Cash" else 0.0}
		if v.membership:
			used[v.membership] = used.get(v.membership, 0) + 1
			row["membership"] = v.membership
			if limits.get(v.membership):
				row["visits_left"] = max(limits[v.membership] - used[v.membership], 0)
		rows.append(row)
	rows.sort(key=lambda r: r["at"])
	from kamra.ledger import calc_digits
	digits = calc_digits(cust.property)
	charged = round(sum(r["charged"] for r in rows), digits)
	paid = round(sum(r["paid"] for r in rows), digits)
	return {"customer": cust.name, "full_name": cust.full_name, "entries": rows,
	        "memberships": _memberships(customer),
	        "charged": charged, "paid": paid, "owed": round(charged - paid, digits)}


# ── Spa: categories, packages, add-ons; therapists' hours (#877) ─────────────
# A treatment has a free-text category and a kind: a Treatment, a Package
# (several treatments sold together for one price, booked as one block of
# their minutes added up) or an Add-on (sold on top of a treatment
# booking: its minutes and price are added to the booking). A therapist
# lists the treatments they give (none: all) and their week: Work rows,
# Break rows and Day off rows, each on a weekday, every day, or one date.

KINDS = ("Treatment", "Package", "Add-on")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _items(property: str, names, kinds: tuple, refuse: str) -> list[dict]:
	"""Treatment rows (Recreation Treatment Item) for a package, a
	therapist's skills or a booking's add-ons."""
	if isinstance(names, str):
		names = frappe.parse_json(names or "[]")
	rows = []
	for n in dict.fromkeys(names or []):
		tr = frappe.db.get_value("Recreation Treatment", n,
		                         ["property", "kind", "treatment_name", "duration", "price",
		                          "disabled"], as_dict=True)
		if not tr or tr.property != property or tr.disabled or (tr.kind or "Treatment") not in kinds:
			frappe.throw(refuse)
		rows.append({"treatment": n, "treatment_name": tr.treatment_name,
		             "minutes": cint(tr.duration), "price": flt(tr.price)})
	return rows


def _package_rows(property: str, names, kinds: tuple = ("Treatment",)) -> list[dict]:
	return _items(property, names, kinds, _("List treatments offered at this property."))


def _addon_rows(property: str, treatment: str | None, addons) -> list[dict]:
	rows = _items(property, addons, ("Add-on",), _("That add-on is not offered here."))
	if treatment and frappe.db.get_value("Recreation Treatment", treatment, "kind") == "Add-on":
		frappe.throw(_("An add-on is booked on top of a treatment."))
	if rows and not treatment:
		frappe.throw(_("An add-on is booked on top of a treatment."))
	return rows


def _hour_rows(hours) -> list[dict]:
	if isinstance(hours, str):
		hours = frappe.parse_json(hours or "[]")
	out = []
	for h in hours or []:
		kind, weekday, on_date = h.get("kind"), h.get("weekday") or None, h.get("on_date") or None
		if kind not in ("Work", "Break", "Day off") or (weekday and weekday not in WEEKDAYS):
			frappe.throw(_("Each row is Work, Break or Day off, on a weekday, every day or one date."))
		starts, ends = as_time(h.get("starts")), as_time(h.get("ends"))
		if kind != "Day off" and starts and ends and ends <= starts:
			frappe.throw(_("A working time or a break must end after it starts."))
		if kind == "Day off" and not (weekday or on_date):
			frappe.throw(_("Say which day is off."))
		out.append({"kind": kind, "weekday": weekday, "on_date": on_date,
		            "starts": str(starts) if starts else None, "ends": str(ends) if ends else None})
	return out


def _with_children(doctype: str, rows: list, **fields) -> list:
	"""Add each child table to the rows: `field="column"` lists that
	column's values, `field=None` the whole rows."""
	names = [r.name for r in rows]
	meta = frappe.get_meta(doctype)
	for field, column in fields.items():
		children = frappe.get_all(
			meta.get_field(field).options,
			filters={"parent": ["in", names or [""]], "parenttype": doctype, "parentfield": field},
			fields=["parent", "kind", "weekday", "on_date", "starts", "ends"] if column is None
			else ["parent", column], order_by="idx asc")
		for r in rows:
			mine = [c for c in children if c.parent == r.name]
			r[field] = [c[column] for c in mine] if column else [
				{"kind": c.kind, "weekday": c.weekday,
				 "on_date": str(c.on_date) if c.on_date else None,
				 "starts": _hm(c.starts), "ends": _hm(c.ends)} for c in mine]
	return rows


def _hm(value) -> str | None:
	t = as_time(value)
	return t.strftime("%H:%M") if t else None


def _hours_on(therapist: str, day) -> tuple[bool, list]:
	"""(has working hours at all, the rows that apply on this day)."""
	rows = frappe.get_all(
		"Recreation Therapist Hours",
		filters={"parent": therapist, "parenttype": "Recreation Therapist"},
		fields=["kind", "weekday", "on_date", "starts", "ends"], order_by="idx asc")
	return _rows_on(rows, day)


def _rows_on(rows, day) -> tuple[bool, list]:
	"""_hours_on for hours rows already read."""
	day = getdate(day)
	wd = WEEKDAYS[day.weekday()]
	return any(r.kind == "Work" for r in rows), [
		r for r in rows
		if (getdate(r.on_date) == day if r.on_date else (r.weekday or wd) == wd)]


def _window(row) -> tuple[time, time]:
	return as_time(row.starts) or time(0, 0), as_time(row.ends) or time(23, 59, 59)


def _gives(treatment: str, skills: set, inside: set) -> bool:
	"""No skills listed: every treatment. A package: every treatment in it."""
	return not skills or treatment in skills or bool(inside and inside <= skills)


def _hours_clash(limited: bool, rows: list, starts: datetime, ends: datetime) -> str | None:
	"""'off', 'hours' or 'break' when the day's hours rows rule the range
	out, else None."""
	if any(r.kind == "Day off" for r in rows):
		return "off"
	s = starts.time()
	e = ends.time() if ends.date() == starts.date() else time(23, 59, 59)
	if limited and not any(_window(r)[0] <= s and e <= _window(r)[1]
	                       for r in rows if r.kind == "Work"):
		return "hours"
	for r in rows:
		if r.kind == "Break" and _window(r)[0] < e and _window(r)[1] > s:
			return "break"
	return None


def therapist_problem(therapist: str, starts, ends, treatment: str | None = None) -> str | None:
	"""Why this therapist can't take this booking, or None: a treatment
	they don't give, a day off, outside their working hours, a break."""
	starts, ends = _dt(starts), _dt(ends)
	name = frappe.db.get_value("Recreation Therapist", therapist, "therapist_name") or therapist
	if treatment:
		skills = set(frappe.get_all("Recreation Treatment Item", pluck="treatment", filters={
			"parent": therapist, "parenttype": "Recreation Therapist", "parentfield": "skills"}))
		inside = set(frappe.get_all("Recreation Treatment Item", pluck="treatment", filters={
			"parent": treatment, "parenttype": "Recreation Treatment", "parentfield": "includes"}))
		if not _gives(treatment, skills, inside):
			return _("{0} does not give that treatment.").format(name)
	clash = _hours_clash(*_hours_on(therapist, starts.date()), starts, ends)
	if clash == "off":
		return _("{0} is off that day.").format(name)
	if clash == "hours":
		return _("{0} is not working then.").format(name)
	if clash == "break":
		return _("{0} is on a break then.").format(name)
	return None


@frappe.whitelist()
@require_roles(*DESK)
def therapist_day(property: str, day: str | None = None) -> list[dict]:
	"""Each therapist's day: off or not, working hours, breaks, and their
	appointments in time order."""
	day = getdate(day or nowdate())
	booked = frappe.get_all(
		"Recreation Booking",
		filters={"property": property, "therapist": ["is", "set"],
		         "starts_at": ["between", [f"{day} 00:00:00", f"{day} 23:59:59"]],
		         "status": ["not in", ["Cancelled", "No Show"]]},
		fields=["name", "therapist", "starts_at", "ends_at", "who", "facility_name",
		        "treatment", "status"], order_by="starts_at asc")
	treatments = dict(frappe.get_all("Recreation Treatment", filters={"property": property},
	                                 fields=["name", "treatment_name"], as_list=True))
	out = []
	for th in frappe.get_all("Recreation Therapist", filters={"property": property, "disabled": 0},
	                         fields=["name", "therapist_name"], order_by="therapist_name asc"):
		limited, rows = _hours_on(th.name, day)

		def spans(kind):
			return [f"{_hm(r.starts) or '00:00'}-{_hm(r.ends) or '24:00'}" for r in rows if r.kind == kind]
		out.append({
			"therapist": th.name, "therapist_name": th.therapist_name,
			"off": any(r.kind == "Day off" for r in rows),
			"hours": spans("Work") if limited else None,  # None: no set hours
			"breaks": spans("Break"),
			"appointments": [{
				"name": b.name, "starts_at": str(b.starts_at), "ends_at": str(b.ends_at),
				"who": b.who, "room": b.facility_name, "status": b.status,
				"treatment": treatments.get(b.treatment) or ""}
				for b in booked if b.therapist == th.name],
		})
	return out


@frappe.whitelist()
@require_roles(*DESK, scope={"treatment": "Recreation Treatment", "therapist": "Recreation Therapist"})
def treatment_availability(treatment: str, day: str | None = None,
                           therapist: str | None = None) -> list[dict]:
	"""When a treatment can start on a day: its room is free, and (where
	the property has therapists) a therapist who gives it is working, not
	on a break and not booked. Each time lists those therapists."""
	tr = frappe.get_doc("Recreation Treatment", treatment)
	if not tr.facility:
		frappe.throw(_("Give the treatment a room first."))
	fac = frappe.get_doc("Recreation Facility", tr.facility)
	day = getdate(day or nowdate())
	opens = as_time(fac.opens) or time(0, 0)
	closes = as_time(fac.closes) or time(23, 59, 59)
	start = datetime.combine(day, opens)
	last = datetime.combine(day if closes > opens else add_days(day, 1), closes)
	length = timedelta(minutes=max(cint(tr.duration), 5))
	staff = [therapist] if therapist else frappe.get_all(
		"Recreation Therapist", filters={"property": tr.property, "disabled": 0}, pluck="name")
	# the day read once (four queries), then every half hour worked out
	# here; book() still checks the chosen time itself, under its locks
	held = frappe.db.sql(_DAY_HELD,
		{"room": fac.name, "staff": staff or [""], "first": start, "last": last}, as_dict=True)
	room = [(b.starts_at, b.ends_at) for b in held if b.facility == fac.name]
	busy = {t: [(b.starts_at, b.ends_at) for b in held if b.therapist == t] for t in staff}
	skills = {t: set() for t in staff}
	for r in frappe.get_all("Recreation Treatment Item", fields=["parent", "treatment"], filters={
			"parent": ["in", staff or [""]], "parenttype": "Recreation Therapist",
			"parentfield": "skills"}):
		skills[r.parent].add(r.treatment)
	inside = set(frappe.get_all("Recreation Treatment Item", pluck="treatment", filters={
		"parent": treatment, "parenttype": "Recreation Treatment", "parentfield": "includes"}))
	hours = {t: [] for t in staff}
	for r in frappe.get_all("Recreation Therapist Hours", order_by="idx asc",
	                        fields=["parent", "kind", "weekday", "on_date", "starts", "ends"],
	                        filters={"parent": ["in", staff or [""]],
	                                 "parenttype": "Recreation Therapist"}):
		hours[r.parent].append(r)
	return free_times(start, last, length, int(fac.capacity or 1), room,
	                  [t for t in staff if _gives(treatment, skills[t], inside)], staff, busy, hours)


def free_times(start: datetime, last: datetime, length: timedelta, capacity: int,
               room: list, skilled: list, staff: list, busy: dict, hours: dict) -> list[dict]:
	"""Half-hour starts from `start` that end by `last`: the room has a
	place (`room`: its bookings as (starts, ends)) and a therapist in
	`skilled` is free (`busy`: their bookings) and working (`hours`: their
	hours rows). With no `staff` at all only the room counts. No queries."""
	def overlaps(spans, s, e):
		return sum(1 for a, b in spans if a < e and b > s)

	out = []
	while start + length <= last:
		end = start + length
		if overlaps(room, start, end) < capacity:
			free = [t for t in skilled
			        if not overlaps(busy.get(t, ()), start, end)
			        and not _hours_clash(*_rows_on(hours.get(t, []), start.date()), start, end)]
			if free or not staff:
				out.append({"starts_at": str(start), "ends_at": str(end), "therapists": free})
		start += timedelta(minutes=30)
	return out


# ── Family and corporate memberships, transfers, discounts (#877) ────────────
# A family plan (members_allowed > 1) covers named customers besides the
# holder. They share one membership and its dates; the plan's visit limit
# is each person's or the whole family's (per_person).
# A corporate membership is billed to a Corporate Account's city ledger
# like a company's bill from the restaurant. A transfer gives the
# membership to another customer, manager only, and goes in its history.

def held_or_shared(customer: str | None) -> list[str]:
	"""Memberships a customer holds or is a family member on."""
	if not customer:
		return []
	return [*frappe.get_all("Recreation Membership", filters={"customer": customer}, pluck="name"),
	        *frappe.get_all("Recreation Membership Member", pluck="parent", filters={
	        	"customer": customer, "parenttype": "Recreation Membership"})]


def _family_rows(plan_doc, holder: str, members) -> list[dict]:
	names = [m for m in dict.fromkeys(members or []) if m and m != holder]
	allowed = max(cint(plan_doc.get("members_allowed")), 1)
	if len(names) + 1 > allowed:
		frappe.throw(_("This plan covers one person.") if allowed == 1 else
		             _("This plan covers {0} people, the holder included.").format(allowed))
	rows = []
	for c in names:
		cust = frappe.db.get_value("Recreation Customer", c, ["property", "full_name"], as_dict=True)
		if not cust or cust.property != plan_doc.property:
			frappe.throw(_("That customer is not at this property."))
		rows.append({"customer": c, "customer_name": cust.full_name})
	return rows


def _family_and_company(m, customer: str) -> dict:
	return {
		"holder": m.customer_name if m.customer != customer else None,
		"members": frappe.get_all("Recreation Membership Member", pluck="customer_name", filters={
			"parent": m.name, "parenttype": "Recreation Membership"}, order_by="idx asc"),
		"member_ids": frappe.get_all("Recreation Membership Member", pluck="customer", filters={
			"parent": m.name, "parenttype": "Recreation Membership"}, order_by="idx asc"),
		"company": m.company,
	}


def _plan_discount(property: str, code: str | None, price: float) -> tuple[str | None, float]:
	"""A Discount Voucher on a plan's price: (voucher, amount off). The
	voucher's dates, use limit and active flag apply; a minimum of nights
	does not mean anything here, so a voucher that asks for more than one
	night is refused."""
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	if not (code or "").strip():
		return None, 0.0
	from kamra.pricing import validate_voucher
	v = validate_voucher(property, code, 1)
	off = price * flt(v.value) / 100 if v.discount_type == "Percent" else flt(v.value)
	return v.name, round(min(max(off, 0), price), digits)


def _typed_discount(property: str, price: float, value: float, kind: str,
                    reason: str | None) -> tuple[float, str]:
	"""A discount typed in at the desk, no voucher: (amount off, reason).
	Only staff with Recreation Membership: Give discount, never an AI
	agent, and always with a reason; never more than the price."""
	from kamra.ledger import calc_digits
	if not frappe.has_permission("Recreation Membership", "give_discount") or frappe.flags.kamra_agent_call:
		frappe.throw(_("You are not allowed to give a discount."), frappe.PermissionError)
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Say why you are giving the discount."))
	if value < 0 or kind not in ("Amount", "Percent") or (kind == "Percent" and value > 100):
		frappe.throw(_("That discount is not valid."))
	off = price * value / 100 if kind == "Percent" else value
	if off > price:
		frappe.throw(_("The discount is more than the price."))
	return round(off, calc_digits(property)), reason


def per_person(plan) -> bool:
	"""A family plan (members_allowed > 1) set to count visits for "Each
	person": each member has the visit limit to themselves. "Whole family"
	(plans sold before this existed) shares one count."""
	return cint(plan.members_allowed) > 1 and (plan.visit_limit_per or "Each person") == "Each person"


def person_visits(customer: str, memberships: list[str]) -> dict[str, int]:
	"""membership -> visits `customer` made on it, in one query."""
	if not memberships:
		return {}
	return dict(frappe.db.sql(
		"""select membership, count(*) from `tabRecreation Visit`
		   where customer = %s and membership in %s group by membership""",
		(customer, tuple(memberships))))


def _assert_may_bill_company(company: str) -> None:
	if not {"Hotel Admin", "System Manager"} & set(frappe.get_roles()):
		frappe.throw(_("Only a manager bills a membership to a company."), frappe.PermissionError)
	c = frappe.db.get_value("Corporate Account", company, ["disabled", "credit_allowed"], as_dict=True)
	if not c or c.disabled or not c.credit_allowed:
		frappe.throw(_("That company is not allowed credit."))


def _bill_company(doc) -> str | None:
	"""Put the membership on the company's account: an Account bill with
	the membership on it, moved to the city ledger and closed with its
	invoice (as a restaurant bill to a company is). Credit control runs."""
	if flt(doc.amount) <= 0:
		return None
	from kamra.api import _post_folio_charge
	from kamra.folio import close_folio
	from kamra.ledger import save_folio, transfer_to_city_ledger
	from kamra.receivables import assert_billable
	account = frappe.db.get_value("City Ledger Account",
	                              {"property": doc.property, "company": doc.company, "disabled": 0})
	if account:
		assert_billable(account)
	folio = frappe.get_doc({
		"doctype": "Folio", "property": doc.property, "folio_type": "Account", "status": "Open",
		"guest_name": frappe.db.get_value("Corporate Account", doc.company, "company_name") or doc.company,
		"opened_on": now_datetime()})
	save_folio(folio)
	_post_folio_charge(folio.name, "Misc", f"{doc.plan_name} membership {doc.name} ({doc.customer_name})",
	                   flt(doc.amount))
	transfer_to_city_ledger(folio.name, doc.company)
	close_folio(folio.name)
	return folio.name


@frappe.whitelist()
@require_roles("Hotel Admin")
def corporate_accounts(property: str) -> list[dict]:
	"""Companies a membership can be billed to: on credit and not disabled."""
	return frappe.get_all("Corporate Account", filters={"disabled": 0, "credit_allowed": 1},
	                      fields=["name", "company_name"], order_by="company_name asc")


def _member_change(membership: str, customer: str, add: bool, note: str | None) -> dict:
	doc = frappe.get_doc("Recreation Membership", membership, for_update=True)
	if doc.status not in ("Active", "Frozen"):
		frappe.throw(_("Only an active or frozen membership can change."))
	current = [m.customer for m in doc.members]
	if add == (customer in current):
		frappe.throw(_("That person is already on it.") if add else _("That person is not on it."))
	rows = _family_rows(frappe.get_doc("Recreation Plan", doc.plan), doc.customer,
	                    [*current, customer] if add else [c for c in current if c != customer])
	if add and customer not in [r["customer"] for r in rows]:
		frappe.throw(_("The holder is already covered."))
	who = frappe.db.get_value("Recreation Customer", customer, "full_name")
	doc.set("members", rows)
	_note(doc, "Member added" if add else "Member removed", 0,
	      " · ".join(filter(None, [who, (note or "").strip()])))
	return {"name": doc.name, "members": [r["customer_name"] for r in rows]}


@frappe.whitelist(methods=["POST"])
@require_roles(*DESK, scope={"membership": "Recreation Membership", "customer": "Recreation Customer"})
def add_family_member(membership: str, customer: str, note: str | None = None) -> dict:
	"""Name one more person on a family membership, up to the plan's
	people covered. They share its visits."""
	return _member_change(membership, customer, True, note)


@frappe.whitelist(methods=["POST"])
@require_roles(*DESK, scope={"membership": "Recreation Membership", "customer": "Recreation Customer"})
def remove_family_member(membership: str, customer: str, note: str | None = None) -> dict:
	return _member_change(membership, customer, False, note)


@frappe.whitelist(methods=["POST"])
@require_roles("Hotel Admin", scope={"membership": "Recreation Membership",
                                     "customer": "Recreation Customer"})
def transfer_membership(membership: str, customer: str, note: str | None = None) -> dict:
	"""Give the membership to another customer at the property, as it is:
	same dates, visits used and family members. Manager only; the history
	keeps who had it before."""
	doc = frappe.get_doc("Recreation Membership", membership, for_update=True)
	if doc.status not in ("Active", "Frozen"):
		frappe.throw(_("Only an active or frozen membership can be transferred."))
	new = frappe.db.get_value("Recreation Customer", customer, ["property", "full_name"], as_dict=True)
	if not new or new.property != doc.property:
		frappe.throw(_("That customer is not at this property."))
	if customer == doc.customer:
		frappe.throw(_("That customer already holds it."))
	before = doc.customer_name
	doc.customer, doc.customer_name = customer, new.full_name
	doc.set("members", [m for m in doc.members if m.customer != customer])
	_note(doc, "Transfer", 0, " · ".join(filter(None, [
		_("From {0} to {1}").format(before, new.full_name), (note or "").strip()])))
	return {"name": doc.name, "customer": customer, "customer_name": new.full_name}


# ── Expiry notices (#877) ─────────────────────────────────────────────────────

def send_expiry_notices() -> int:
	"""Daily: tell members their membership ends soon, by email and/or
	WhatsApp, where the property switched it on (Settings > Front Desk >
	Recreation members, off by default). Once per membership: the date it
	was sent is written before the send."""
	from kamra.settings import get_setting
	today = nowdate()
	sent = 0
	for prop in frappe.get_all("Property", filters={"disabled": 0}, pluck="name"):
		email = cint(get_setting(prop, "rec_expiry_email"))
		whatsapp = cint(get_setting(prop, "rec_expiry_whatsapp"))
		if not (email or whatsapp):
			continue
		ahead = cint(get_setting(prop, "rec_expiry_days")) or 7
		for name in frappe.get_all("Recreation Membership", pluck="name", filters={
				"property": prop, "status": "Active", "expiry_notice_sent": ["is", "not set"],
				"ends_on": ["between", [today, add_days(today, ahead)]]}):
			try:
				sent += _expiry_notice(name, email, whatsapp)
			except Exception:
				frappe.log_error(f"Expiry notice failed for {name}", "Recreation")
			# the send can't be taken back, so its record must not be either
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- keeps the once-only record of a message that already went out
	return sent


def _expiry_notice(name: str, email: int, whatsapp: int) -> int:
	import re

	from frappe.utils import validate_email_address

	from kamra.booking_requests import _email_ready
	from kamra.settings import get_setting
	m = frappe.db.get_value("Recreation Membership", name,
	                        ["property", "customer", "plan_name", "ends_on", "expiry_notice_sent"],
	                        as_dict=True, for_update=True)
	if m.expiry_notice_sent:
		return 0
	c = frappe.db.get_value("Recreation Customer", m.customer, ["full_name", "phone", "email"],
	                        as_dict=True)
	to_email = (c.email or "").strip() if email and _email_ready() else ""
	to_email = to_email if to_email and validate_email_address(to_email) else ""
	phone = (c.phone or "").strip() if whatsapp and frappe.db.exists(
		"Channel Provider Connection", {"property": m.property, "channel": "WhatsApp", "active": 1}) else ""
	if not (to_email or phone):
		return 0  # nothing to send with; tried again tomorrow
	frappe.db.set_value("Recreation Membership", name, "expiry_notice_sent", nowdate(),
	                    update_modified=False)
	ctx = {"customer_name": c.full_name, "plan_name": m.plan_name, "ends_on": str(m.ends_on),
	       "property_name": frappe.db.get_value("Property", m.property, "property_name") or m.property}

	def fill(s):
		return re.sub(r"\{(\w+)\}", lambda x: str(ctx.get(x[1], x[0])), s or "")
	subject, text = fill(get_setting(m.property, "rec_expiry_subject")), fill(
		get_setting(m.property, "rec_expiry_text"))
	ok = False
	if to_email:
		frappe.sendmail(recipients=[to_email], subject=subject,
		                message="".join(f"<p>{frappe.utils.escape_html(p)}</p>"
		                                for p in text.split("\n\n") if p.strip()),
		                reference_doctype="Recreation Membership", reference_name=name)
		ok = True
	if phone:
		from kamra.agents_channels import send_outbound
		ok = bool((send_outbound(m.property, "WhatsApp", phone, text) or {}).get("sent")) or ok
	return 1 if ok else 0
