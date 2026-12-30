# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

"""What stands between a stay and its check-out.

`settlement_position` is the one place that decides what the guest owes,
what the guest is owed, and what moves to the city ledger. check_out's
guard (kamra.api._assert_settled) refuses on it; `checkout_context` shows
the desk the same numbers before anything is pressed, with a plan to clear
them through the existing writers only (add_folio_payment,
refund_security_deposit, refund_folio_payment, close_folio, the POS and
laundry endpoints, add_folio_charge for a late check-out fee).

checkout_context writes nothing. check_out posts any night not yet on the
folio before judging the balance, so the context does the same inside a
savepoint it always rolls back (as kamra.credit.checkout_credit_preview
does), and drops the after-commit work (realtime pushes, queued jobs) and
browser messages those rolled-back writes left, so opening the check-out
sheet is safe to repeat and leaves no trace.
"""

from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

EPS = 0.009


def _settled_within(property: str) -> float:
	"""How much may be left on a bill that counts as settled."""
	from kamra.ledger import calc_digits, settle_tolerance
	tol = settle_tolerance(property)
	return tol if calc_digits(property) > 2 else max(EPS, tol)
OPEN_POS_STATUSES = ("Placed", "Confirmed", "Preparing")
OPEN_LAUNDRY_STATUSES = ("Requested", "Collected", "In Process", "Ready")


def settlement_position(reservation: str, for_update: bool = False) -> dict:
	"""Every folio of the stay, sorted into the guest's side and the
	company's. The group master of a group with a main room is left out
	while other rooms of the group are in house: it is settled with the
	group. The last room of the group in house carries it (group_bill_position).
	Only the stay's Company folio, or the group master when the group's
	company has credit, goes to the city ledger; anything else with money on
	it is the guest's to settle. Closed folios count too: a bill closed with
	money on it is still owed.

	owed            what the guest still has to pay (their own folios)
	refund_due      what the guest is owed back
	to_city_ledger  [(folio, company, balance)] check-out will move, the
	                group bill of the last room in house included
	group_bill      the group's shared bill the last room must settle, or
	                None (see group_bill_position); its `owed` is on top of
	                `owed` above, its company part is in `to_city_ledger`

	for_update      passed on to group_bill_position (check_out only)
	"""
	from kamra.ledger import (
		company_payer_of, home_digits, payable_balance, round_to, settle_tolerance)

	# never fewer than 2: a bill not rounded to a whole unit (round_bill_total off)
	# keeps its fraction in a no-decimal currency, and check-out must ask for it
	digits = max(home_digits(frappe.db.get_value("Reservation", reservation, "property")), 2)
	owed = refund = 0.0
	to_city_ledger: list[tuple[str, str, float]] = []
	folios = []
	for f in frappe.get_all(
			"Folio", filters={"reservation": reservation},
			fields=["name", "property", "balance", "folio_type", "group_booking",
			        "reservation", "status", "invoice_number",
			        "grand_total", "payments_total"],
			order_by="creation asc"):
		if f.folio_type == "Group" and f.group_booking and frappe.db.get_value(
				"Group Booking", f.group_booking, "master_reservation"):
			# a main room's group bill stays open past its own departure and
			# is settled with the group (settle_group_bill), not this stay
			continue
		# half up, as the city ledger transfer bills it (round() takes 11.5115 down)
		balance = round_to(payable_balance(f.property, f.balance), digits)
		eps = _settled_within(f.property)
		payer = company_payer_of(f) if balance > eps else None
		if payer:
			to_city_ledger.append((f.name, payer, balance))
		elif balance > eps:
			owed += balance
		elif balance < -eps:
			refund -= balance
		folios.append({**f, "balance": balance, "city_ledger_company": payer})
	group = group_bill_position(reservation, for_update=for_update)
	if group:
		to_city_ledger.extend(group["to_city_ledger"])
	return {"owed": round_to(owed, digits), "refund_due": round_to(refund, digits),
	        "to_city_ledger": to_city_ledger, "folios": folios,
	        "group_bill": group}


def group_bill_position(reservation: str, for_update: bool = False) -> dict | None:
	"""The group's shared bill that this stay's check-out has to settle, or
	None.

	A room of a group settles its own folios, but the group bill (the Group
	folio: what the main room, or the group's company, pays for every room)
	belongs to no room in particular, and nothing stopped the whole group
	leaving with it unpaid. It is settled with the group: the last room of the
	group still in house carries it. Rooms that leave earlier go as before,
	the main room too (the bill stays open for the rest).

	owed            what is still to collect on the group bill (a bill nobody
	                pays on credit)
	to_city_ledger  [(folio, company, balance)] the part the group's company
	                pays on credit: check-out moves it, like a Company folio
	folios          every Group folio with a balance, with its own figures

	A Group folio that is this stay's own, in a group with no main room, is
	already part of its settlement_position and is not counted twice.
	Reads only.

	for_update      judge who is still in house and what the bill holds as
	                they are now, not as this request first read them, and
	                hold those rows until it ends. For check_out, which would
	                otherwise miss a room leaving at the same moment."""
	from kamra.ledger import (
		calc_digits, company_payer_of, payable_balance, round_to, settle_tolerance)

	res = frappe.db.get_value(
		"Reservation", reservation, ["property", "status", "group_booking"],
		as_dict=True)
	if not res or not res.group_booking or res.status != "Checked In":
		return None
	if for_update:
		# the property before any stay's row, as every booking save (#985)
		from kamra.kamra.doctype.reservation.reservation import lock_property_for_inventory
		lock_property_for_inventory(res.property)
	# a locking read goes one row at a time, by name: nothing indexes
	# group_booking, so locking on it would hold every stay and every bill
	for other in frappe.get_all("Reservation", filters={
			"group_booking": res.group_booking, "status": "Checked In",
			"name": ("!=", reservation)}, pluck="name"):
		if not for_update or frappe.db.get_value(
				"Reservation", other, "status", for_update=True) == "Checked In":
			return None
	group = frappe.db.get_value(
		"Group Booking", res.group_booking,
		["group_name", "master_reservation", "company"], as_dict=True)
	eps = _settled_within(res.property)
	digits = calc_digits(res.property)
	owed = 0.0
	to_city_ledger: list[tuple[str, str, float]] = []
	folios = []
	for f in frappe.get_all(
			"Folio", filters={"group_booking": res.group_booking, "folio_type": "Group"},
			fields=["name", "property", "balance", "folio_type", "group_booking",
			        "reservation", "status", "invoice_number"],
			order_by="creation asc"):
		if f.reservation == reservation and not group.master_reservation:
			continue  # this stay's own folio: settlement_position has it
		if for_update:
			f.update(frappe.db.get_value(
				"Folio", f.name, ["balance", "status", "invoice_number"],
				as_dict=True, for_update=True))
		balance = round_to(payable_balance(f.property, f.balance), digits)
		if balance <= eps:
			continue
		payer = company_payer_of(f)
		if payer:
			to_city_ledger.append((f.name, payer, balance))
		else:
			owed += balance
		folios.append({**f, "balance": balance, "city_ledger_company": payer})
	if not folios:
		return None
	return {"group_booking": res.group_booking, "group_name": group.group_name,
	        "owed": round_to(owed, digits), "to_city_ledger": to_city_ledger,
	        "folios": folios, "can_override": can_release_unpaid_group() if owed else False}


def can_release_unpaid_group() -> bool:
	"""May the person acting now let a group leave with its bill unpaid?
	A Hotel Admin by default (Group Booking: override_group_bill in Role
	Permission Manager), never an AI agent."""
	from kamra.credit import _is_agent
	if _is_agent():
		return False
	return frappe.has_permission("Group Booking", "override_group_bill",
	                             ignore_share_permissions=True)


def group_bill_text(property: str, amount) -> str:
	"""An amount for the refusal's text in the property's own digits (whole
	rupiah, cents, fils), the way the screens print it."""
	from kamra.ledger import home_digits
	from kamra.localization import pack_for
	symbol = pack_for(property).locale(
		frappe.get_cached_doc("Property", property)).get("currency_symbol", "")
	digits = home_digits(property)
	amount = flt(amount)
	if abs(amount - round(amount, digits)) > 1e-9:
		digits = max(digits, 2)  # a bill with a fraction the currency doesn't show
	return f"{symbol}{amount:,.{digits}f}"


def _plain(msg) -> str:
	"""A server message without its HTML."""
	return re.sub(r"<[^>]+>", "", str(msg or "")).strip()


class _NoTrace:
	"""Roll back to a savepoint and forget what the rolled-back writes
	queued: after-commit callbacks (realtime, enqueue_after_commit), the
	realtime log and any message a caught refusal left for the browser."""

	def __init__(self, name: str):
		self.name = name

	def __enter__(self):
		db = frappe.db
		self._after = list(db.after_commit._functions)
		self._before = list(db.before_commit._functions)
		self._had_rt = hasattr(frappe.local, "_realtime_log")
		self._rt = list(getattr(frappe.local, "_realtime_log", None) or [])
		self._msgs = len(getattr(frappe.local, "message_log", None) or [])
		db.savepoint(self.name)
		return self

	def __exit__(self, *exc):
		db = frappe.db
		lost = False
		try:
			db.rollback(save_point=self.name)
		except Exception:
			# the savepoint is gone: the database already rolled the whole
			# transaction back (a deadlock with another request). Nothing of
			# ours is left to undo, but what was read since is not the
			# snapshot we meant to show: start clean and say so.
			db.rollback()
			lost = True
		db.after_commit._functions.clear()
		db.after_commit._functions.extend(self._after)
		db.before_commit._functions.clear()
		db.before_commit._functions.extend(self._before)
		if self._had_rt:
			frappe.local._realtime_log = self._rt
		elif hasattr(frappe.local, "_realtime_log"):
			del frappe.local._realtime_log
		log = getattr(frappe.local, "message_log", None)
		if log is not None:
			del log[self._msgs:]
		if lost:
			raise SnapshotLost(self.name)
		return False


class SnapshotLost(Exception):
	"""The database dropped the transaction under a _NoTrace block."""


def _modes(property: str) -> list[str]:
	from kamra.localization import pack_for, payment_modes
	return payment_modes(pack_for(property))


def _outlet_modes(property: str) -> list[str]:
	"""What pos.pay_order accepts here."""
	from kamra.localization import outlet_payment_modes, pack_for
	return outlet_payment_modes(pack_for(property))


def _main_mode(payments, modes: list[str]) -> str | None:
	"""The mode most of the money came in by (what a refund goes back by).
	A security deposit goes back through its own refund, by its own mode."""
	by_mode: dict[str, float] = {}
	for p in payments:
		if flt(p.amount) > 0 and p.mode in modes and \
				p.payment_kind != "Security Deposit":
			by_mode[p.mode] = by_mode.get(p.mode, 0.0) + flt(p.amount)
	return max(by_mode, key=by_mode.get) if by_mode else None


def _fallback_mode(modes: list[str]) -> str:
	return "Cash" if "Cash" in modes else (modes[0] if modes else "Cash")


def _till(property: str) -> dict:
	"""The caller's till (kamra.cashier.till_state): open, or not needed at
	this property, or closed with whether this user may open it here."""
	from kamra.cashier import till_state
	return till_state(property)


# who check_out lets through (kamra.api.check_out), admins aside
CHECKOUT_ROLES = ("Front Desk", "Night Auditor", "Kamra Agent")


def _can_check_out() -> bool:
	from kamra.authz import ADMIN
	return frappe.session.user == "Administrator" or bool(
		(set(CHECKOUT_ROLES) | set(ADMIN)) & set(frappe.get_roles()))


def _companions(res) -> list[dict]:
	if not res.get("group_booking"):
		return []
	out = []
	for m in frappe.get_all(
			"Reservation",
			filters={"group_booking": res.group_booking, "status": "Checked In",
			         "name": ("!=", res.name)},
			fields=["name", "guest_name", "room", "check_out_date"],
			order_by="room asc"):
		out.append({
			"name": m.name, "guest_name": m.guest_name,
			"room_number": frappe.db.get_value("Room", m.room, "room_number")
			if m.room else None,
			"check_out_date": str(m.check_out_date)})
	return out


def _has_role(roles) -> bool:
	from kamra.authz import ADMIN
	return frappe.session.user == "Administrator" or bool(
		(set(roles) | set(ADMIN)) & set(frappe.get_roles()))


def _pending_bills(res, modes: list[str]) -> list[dict]:
	"""Bills for this stay that are not on its folio yet: restaurant and
	room-service orders still open, laundry not delivered. Each says what
	the desk can do about it, through the bill's own endpoints:

	  POS order   post to the room (pos.deliver_order) or pay at the outlet
	              (pos.pay_order)
	  laundry     a bag still at the laundry moves on to Ready
	              (laundry.laundry_status), then is handed back and billed
	              (laundry.return_items + deliver_laundry); a pickup that
	              was only requested has nothing to bill yet

	A billable one stops the check-out (assert_no_open_bills): left open, it
	was billed to the departed stay later and never collected."""
	from kamra.laundry import LAUNDRY_ROLES
	from kamra.ledger import home_digits
	from kamra.pos import POS_ROLES, _bill_tax
	digits = max(home_digits(res.property), 2)
	out = []
	if frappe.db.exists("DocType", "POS Order"):
		can_pos = _has_role(POS_ROLES)
		for o in frappe.get_all(
				"POS Order",
				filters={"reservation": res.name,
				         "status": ("in", OPEN_POS_STATUSES),
				         "posted_to_folio": 0, "paid": 0},
				fields=["name", "property", "outlet", "status", "order_total", "nc",
				        "room_unverified",
				        # what _bill_tax reads; it loads the lines itself
				        "levy_amount", "levy_taxable", "prices_include_tax",
				        "menu_tax", "menu_tax_percent"],
				order_by="creation asc"):
			out.append({
				"kind": "pos", "name": o.name,
				"label": (frappe.db.get_value("POS Outlet", o.outlet, "outlet_name")
				          if o.outlet else None) or _("Restaurant"),
				"status": o.status,
				"amount": round(flt(o.order_total) + _bill_tax(o)[1], digits),
				"complimentary": bool(o.nc),
				# a QR order on room number + last name: the desk confirms it
				"room_unverified": bool(o.room_unverified),
				"can_act": can_pos,
				"can_post_to_room": can_pos,
				"can_mark_ready": False,
				"billable": not o.nc,
				"pay_modes": [] if (o.nc or not can_pos)
				else _outlet_modes(res.property),
				"hint": _("Not on the bill yet. Post it to the room, or the guest pays "
				          "for it at the outlet."),
				"act_roles": list(POS_ROLES[:2])})
	if frappe.db.exists("DocType", "Laundry Order"):
		can_laundry = _has_role(LAUNDRY_ROLES)
		for o in frappe.get_all(
				"Laundry Order",
				filters={"reservation": res.name, "order_type": "Guest",
				         "status": ("in", OPEN_LAUNDRY_STATUSES)},
				fields=["name", "status", "total", "complimentary"],
				order_by="creation asc"):
			items = frappe.get_all(
				"Laundry Order Item", filters={"parent": o.name},
				fields=["name", "item_name", "qty", "returned_qty"],
				order_by="idx asc") if o.status != "Requested" else []
			missing = sum(max(int(flt(i.qty)) - int(flt(i.returned_qty)), 0)
			              for i in items)
			if o.status == "Requested":
				hint = _("Pickup requested, nothing collected yet: there is nothing "
				         "to bill.")
			elif o.status == "Ready":
				hint = _("Back from the laundry. Hand it to the guest and post it "
				         "to the room.")
			else:
				hint = _("Still at the laundry ({0}). It can be billed once it is "
				         "back: when the bag is at the desk, mark it ready, then "
				         "post it to the room.").format(_(o.status))
			out.append({
				"kind": "laundry", "name": o.name, "label": _("Laundry"),
				"status": o.status, "amount": round(flt(o.total), digits),
				"complimentary": bool(o.complimentary),
				"can_act": can_laundry,
				# delivery bills the stay; a bag still being washed can't go
				"can_post_to_room": can_laundry and o.status == "Ready",
				"can_mark_ready": can_laundry and o.status in ("Collected", "In Process"),
				"billable": o.status != "Requested" and not o.complimentary
				and flt(o.total) > 0,
				"pieces_missing": missing,
				"items": [{"row": i.name, "item_name": i.item_name,
				           "qty": int(flt(i.qty))} for i in items],
				"pay_modes": [],
				"hint": hint,
				"act_roles": ["Front Desk", "Housekeeping"]})
	return out


def _open_bills_message(bills: list[dict]) -> str:
	return _("{0} bill(s) for this stay are not on the guest's bill yet: {1}. "
	         "Post them to the room or settle them before check-out.").format(
		len(bills), ", ".join(f"{_(b['label'])} {b['name']} ({_(b['status'])})"
		                      for b in bills))


def assert_no_open_bills(res) -> None:
	"""Refuse a check-out while laundry or a restaurant bill for the stay is
	still open: the one write path, so the desk, the agent and REST all stop."""
	open_bills = [b for b in _pending_bills(res, []) if b["billable"]]
	if open_bills:
		frappe.throw(_open_bills_message(open_bills), title=_("Bills still open"))


def _late_checkout(res, prop, folio_rows) -> dict | None:
	"""Is the guest leaving after the property's check-out time? The fee is
	the desk's to enter (Kamra has no late-fee tariff): the dialog offers a
	Late Checkout charge line and never suggests an amount."""
	if res.status != "Checked In" or res.get("is_day_use"):
		return None
	cutoff = prop.get("checkout_time")
	if not cutoff:
		return None
	from kamra.no_show import property_now
	now = property_now(res.property)
	due_date = getdate(res.check_out_date)
	cutoff_s = str(cutoff)[:5]
	late = now.date() > due_date or (
		now.date() == due_date and now.strftime("%H:%M") > cutoff_s)
	if not late and not res.get("late_checkout"):
		return None
	names = [f["folio"] for f in folio_rows]
	charged = bool(names) and bool(frappe.db.exists(
		"Folio Charge", {"parent": ("in", names), "charge_type": "Late Checkout"}))
	room_rate = frappe.get_all(
		"Folio Charge",
		filters={"parent": ("in", names), "charge_type": "Room"} if names
		else {"name": ""},
		fields=["gst_rate"], order_by="posting_date desc", limit=1)
	guest = next((f["folio"] for f in folio_rows
	              if f["folio_type"] == "Guest" and f["status"] == "Open"), None)
	from kamra.pricing import levy_for_screen
	return {"checkout_time": cutoff_s, "now": now.strftime("%H:%M"),
	        "levy": levy_for_screen(res.property),
	        "late": late, "requested": bool(res.get("late_checkout")),
	        "already_charged": charged, "folio": guest,
	        "tax_rate": flt(room_rate[0].gst_rate) if room_rate else 0.0}


def _room_check(res) -> dict | None:
	from kamra.room_assets import pending_room_check
	return pending_room_check(res)


def checkout_context(reservation: str) -> dict:
	"""checkout_context below, tried a second time when another request
	deadlocked it (the database then drops the whole transaction, savepoint
	included); the desk sees the bill, not a server error."""
	for attempt in (1, 2):
		try:
			return _checkout_context(reservation)
		except (SnapshotLost, frappe.QueryDeadlockError):
			frappe.db.rollback()
			if attempt == 2:
				raise
	return {}


def _checkout_context(reservation: str) -> dict:
	"""Everything the guided check-out needs, computed without changing
	anything (see the module docstring): folios with their lines and
	invoices, pending bills, a late check-out, the money plan (collect /
	refund, a held deposit through its own path), the city-ledger moves and
	their credit check, and every refusal check-out would give (`blockers`,
	each tied to the step it belongs to)."""
	from kamra.authz import assert_property_access
	from kamra.ledger import home_digits
	from kamra.localization import pack_for
	from kamra.sop import group_for_charge

	res = frappe.get_doc("Reservation", reservation)
	eps = _settled_within(res.property)
	assert_property_access(res.property)
	prop = frappe.get_cached_doc("Property", res.property)
	from kamra.ledger import calc_digits
	symbol = pack_for(res.property).locale(prop).get("currency_symbol", "")
	digits = max(home_digits(res.property), 2)
	modes = _modes(res.property)
	in_house = res.status == "Checked In"
	blockers: list[dict] = []
	notices: list[dict] = []
	groups: dict[str, dict] = {}

	# What is already on the folio today (before the remaining-nights
	# preview). Front desk often sees ~4k on Folio View vs ~7k here - the
	# gap is usually an unposted room night that check-out will add.
	posted_charge_names: set[str] = set()
	posted_charges = 0.0
	for f0 in frappe.get_all(
			"Folio", filters={"reservation": res.name},
			fields=["name", "grand_total"]):
		posted_charges += flt(f0.grand_total)
		for n in frappe.get_all(
				"Folio Charge", filters={"parent": f0.name}, pluck="name"):
			posted_charge_names.add(n)
	posted_charges = round(posted_charges, digits)
	folio_rows: list[dict] = []
	will_post_lines: list[dict] = []
	early = early_departure_plan(res)
	if res.get("booked_check_out_date") and in_house:
		# already shortened: the step shows what was done
		early = {"applied": True, "booked_check_out": str(res.booked_check_out_date),
		         "new_check_out": str(res.check_out_date),
		         "reason": res.get("early_departure_reason") or ""}
	elif early and early["policy"] != "All Nights":
		blockers.append({
			"code": "early_departure", "step": "early",
			"message": _("Leaving {0} night(s) early: shorten the stay before "
			             "settling the bill.").format(early["unused_nights"])})

	with _NoTrace("kamra_checkout_ctx"):
		nights_error = None
		if in_house:
			from kamra.folio import post_remaining_nights
			frappe.db.savepoint("kamra_checkout_nights")
			try:
				post_remaining_nights(res)
			except frappe.QueryDeadlockError:
				raise  # not the folio's fault: try the whole context again
			except Exception as e:
				frappe.db.rollback(save_point="kamra_checkout_nights")
				nights_error = _plain(e) or _("The remaining nights could not be posted.")
		pos = settlement_position(res.name)
		folio_rows = []
		will_post_lines = []
		display = list(pos["folios"])
		if res.get("group_booking"):
			# the group's master bill, shown for reference: it belongs to the
			# group and is settled with the group, not by this stay
			seen = {f["name"] for f in display}
			for m in frappe.get_all(
					"Folio", filters={"group_booking": res.group_booking,
					                  "folio_type": "Group"},
					fields=["name", "balance", "folio_type", "status",
					        "invoice_number", "grand_total", "payments_total",
					        "reservation", "group_booking"]):
				if m.name not in seen:
					display.append({**m, "balance": round(flt(m.balance), digits),
					                "city_ledger_company": None, "_group_only": True})
		for f in display:
			doc = frappe.get_doc("Folio", f["name"])
			received = sum(flt(p.amount) for p in doc.payments if flt(p.amount) > 0)
			refunded = -sum(flt(p.amount) for p in doc.payments if flt(p.amount) < 0)
			lines = []
			for c in doc.charges or []:
				grp = group_for_charge(c.charge_type, c.description or "")
				posts_at = c.name not in posted_charge_names
				line = {"name": c.name, "charge_type": c.charge_type,
				        "description": c.description,
				        "posting_date": str(c.posting_date or ""),
				        "amount": flt(c.amount), "gst_amount": flt(c.gst_amount),
				        "is_alcohol": 1 if c.get("is_alcohol") else 0,
				        "group": grp, "folio": doc.name,
				        "folio_type": doc.folio_type or "Guest",
				        "posts_at_checkout": posts_at}
				lines.append(line)
				if posts_at and not f.get("_group_only"):
					will_post_lines.append(line)
				if not f.get("_group_only"):
					g = groups.setdefault(grp, {"group": grp, "amount": 0.0,
					                            "count": 0, "lines": []})
					g["amount"] = round(g["amount"] + line["amount"] + line["gst_amount"], digits)
					g["count"] += 1
					g["lines"].append(line)
			company = f.get("city_ledger_company")
			folio_rows.append({
				"folio": doc.name, "name": doc.name,
				"folio_type": doc.folio_type or "Guest",
				"status": doc.status or "Open",
				"invoice_number": doc.invoice_number,
				"balance": f["balance"],
				"grand_total": round(flt(doc.grand_total), digits),
				"paid_total": round(flt(doc.payments_total), digits),
				"refundable": round(max(received - refunded, 0.0), digits),
				"city_ledger_company": company,
				"city_ledger_company_name": (
					frappe.db.get_value("Corporate Account", company, "company_name")
					if company else None),
				"can_city_ledger": bool(company),
				"side": "group" if f.get("_group_only")
				else ("company" if company else "guest"),
				"has_charges": bool(doc.charges),
				"main_mode": _main_mode(doc.payments, modes),
				"charges": lines,
			})
		from kamra.deposit import deposit_state
		deposit = deposit_state(res)
		credit = None
		if in_house and not nights_error and pos["to_city_ledger"]:
			from kamra.credit import (_for_ui, can_override,
			                          checkout_credit_checks, credit_policy)
			checks = [_for_ui(c) for c in checkout_credit_checks(res.name)]
			credit = {"policy": credit_policy(res.property), "checks": checks,
			          "ok": all(c["ok"] for c in checks),
			          "blocked": any(c["blocked"] for c in checks),
			          "can_override": can_override()}
		late = _late_checkout(res, prop, folio_rows) if not nights_error else None

	pending = _pending_bills(res, modes) if in_house else []
	own = [f for f in folio_rows if f["side"] != "group"]

	if not in_house:
		blockers.append({
			"code": "not_in_house", "step": "review",
			"message": _("This stay is {0}, so there is nothing to check out.")
			.format(_(res.status))})
	if nights_error:
		closed = [f for f in own if f["status"] == "Closed" and f["side"] == "guest"]
		msg = _("Check-out posts the remaining nights first, and that failed: {0}"
		        ).format(nights_error)
		if closed:
			msg += " " + _("The folio was invoiced before every night was posted. "
			               "Open it and cancel the invoice, then check out.")
		blockers.append({"code": "nights_not_posted", "step": "review",
		                 "folio": closed[0]["folio"] if closed else None,
		                 "message": msg})

	# --- the money plan: guest side only, through the existing writers ------
	collect: list[dict] = []
	refunds: list[dict] = []
	held = flt(deposit.get("held"))
	dep_folio = deposit.get("folio")
	places = deposit.get("held_on") or []
	own_held = {p["folio"]: p["amount"] for p in places if p["own"]}
	for f in own:
		if f["side"] != "guest":
			continue
		if f["balance"] > eps:
			collect.append({"folio": f["folio"], "folio_type": f["folio_type"],
			                "amount": f["balance"],
			                "invoiced": f["status"] == "Closed"})
		elif f["balance"] < -eps:
			due = -f["balance"]
			if f["status"] == "Closed":
				blockers.append({
					"code": "refund_on_invoiced_folio", "step": "settle",
					"folio": f["folio"],
					"message": _("{0}{1:,.{digits}f} is owed back on folio {2}, which is "
					             "already invoiced ({3}). A refund needs the invoice "
					             "cancelled first: open the folio.").format(
						symbol, due, f["folio"], f["invoice_number"] or "", digits=digits)})
				continue
			from_deposit = 0.0
			if own_held.get(f["folio"], 0) > eps:
				from_deposit = round(min(own_held[f["folio"]], due), digits)
				refunds.append({
					"kind": "deposit", "folio": f["folio"],
					"folio_type": f["folio_type"], "amount": from_deposit,
					"source": "security_deposit",
					"mode": _deposit_mode(f["folio"], modes) or f["main_mode"]
					or _fallback_mode(modes)})
			rest = round(due - from_deposit, digits)
			if rest > eps:
				avail = round(f["refundable"] - from_deposit, digits)
				amount = round(min(rest, max(avail, 0.0)), digits)
				if amount > eps:
					refunds.append({
						"kind": "folio", "folio": f["folio"],
						"folio_type": f["folio_type"], "amount": amount,
						"source": "overpayment",
						"mode": f["main_mode"] or _fallback_mode(modes)})
				if rest - amount > eps:
					blockers.append({
						"code": "refund_exceeds_collected", "step": "settle",
						"folio": f["folio"],
						"message": _("Folio {0} shows {1}{2:,.{digits}f} in the guest's "
						             "favour but only {1}{3:,.{digits}f} was collected on it, "
						             "so it can't all be refunded. Open the folio and "
						             "correct it (move a charge or a payment).").format(
							f["folio"], symbol, rest, max(avail, 0.0), digits=digits)})

	# the group bill this last room carries: collected on the group folio itself
	# (a company that pays on credit is in the city-ledger moves instead)
	group = pos["group_bill"]
	for g in (group or {}).get("folios", []):
		if not g["city_ledger_company"]:
			collect.append({"folio": g["name"], "folio_type": "Group",
			                "amount": g["balance"], "invoiced": g["status"] == "Closed",
			                "group_bill": True})

	# held on a bill that isn't the stay's own: it paid nothing there, so it
	# is refunded or kept for damage before the guest leaves
	for p in places:
		if p["own"] or not in_house:
			continue
		refunds.append({
			"kind": "deposit", "folio": p["folio"], "folio_type": p["folio_type"],
			"amount": p["amount"], "source": "security_deposit",
			"mode": _deposit_mode(p["folio"], modes) or _fallback_mode(modes)})
		blockers.append({
			"code": "deposit_held", "step": "settle", "folio": p["folio"],
			"amount": p["amount"],
			"message": _("{0} of the security deposit is still held on {1}. Refund it, "
			             "or keep it for damage, before check-out.")
			.format(group_bill_text(res.property, p["amount"]), p["folio"])})

	if held > eps and in_house and not any(r["kind"] == "deposit" for r in refunds):
		notices.append({
			"code": "deposit_applied",
			"message": _("The security deposit of {0}{1:,.{digits}f} still held counts "
			             "toward the bill; check-out records it as applied.")
			.format(symbol, held, digits=digits)})
	companions = _companions(res)
	if res.get("group_booking"):
		notices.append({
			"code": "group",
			"message": _("Part of a group. This checks out this room only; {0} "
			             "other room(s) of the group are still in house.")
			.format(len(companions))})

	needs_pin = bool(prop.get("require_cashier_pin"))
	till = _till(res.property)
	till_open = till["open"]
	money_due = bool(collect or refunds)
	if money_due and not till_open:
		blockers.append({
			"code": "till_closed", "step": "settle",
			"message": _("Your till is closed. Open it here to take or give back "
			             "money.") if till["can_open"] else
			_("Taking or giving back money needs an open till, and your role can't "
			  "open one. Ask {0} to settle the bill.").format(
				", ".join(_(r) for r in till["who_can_open"]))})
	can_check_out = _can_check_out()
	if in_house and not can_check_out:
		blockers.append({
			"code": "role_cannot_check_out", "step": "confirm",
			"message": _("Your role can settle the bill but not check the guest out. "
			             "Ask Front Desk or a Hotel Admin to press Check out.")})
	if credit and credit["blocked"]:
		blockers.append({
			"code": "credit_blocked", "step": "company",
			"message": _("Company credit is blocked: {0}").format(
				"; ".join(r for c in credit["checks"] if c["blocked"]
				          for r in c["reasons"])),
			"can_override": credit["can_override"]})
	open_bills = [b for b in pending if b["billable"]]
	if open_bills:
		blockers.append({
			"code": "pending_bills", "step": "review",
			"message": _open_bills_message(open_bills)})

	owed, refund_due = pos["owed"], pos["refund_due"]
	group_owed = group["owed"] if group else 0.0
	settled = owed <= eps and refund_due <= eps and group_owed <= eps
	hard = [b for b in blockers if b["code"] != "credit_blocked"]
	credit_stuck = bool(credit and credit["blocked"] and not credit["can_override"])
	city_total = round(sum(b for _f, _c, b in pos["to_city_ledger"]), digits)
	company_name = frappe.db.get_value(
		"Corporate Account", res.company, "company_name") if res.get("company") else None
	billing_rules = [
		{"charge_type": r.charge_type, "pay_by": r.pay_by}
		for r in frappe.get_all("Company Billing Rule",
		                        filters={"parent": res.company},
		                        fields=["charge_type", "pay_by"])
	] if res.get("company") else []
	room = frappe.db.get_value(
		"Room", res.room, ["name", "room_number", "housekeeping_status"],
		as_dict=True) if res.room else None
	for b in blockers:
		b.setdefault("amount", 0)
	if owed > eps:
		blockers.append({"code": "owed", "step": "settle", "amount": owed,
		                 "message": _("Collect {0}{1:,.{digits}f} before departure.")
		                 .format(symbol, owed, digits=digits)})
	if refund_due > eps:
		blockers.append({"code": "refund", "step": "settle", "amount": refund_due,
		                 "message": _("Refund {0}{1:,.{digits}f} before departure.")
		                 .format(symbol, refund_due, digits=digits)})
	if group_owed > eps:
		# not in `hard`: a manager may let the group leave (check_out's
		# group_bill_override_reason), so the screen asks for the reason
		blockers.append({
			"code": "group_bill_owed", "step": "settle", "amount": group_owed,
			"can_override": group["can_override"],
			"message": _("This is the last room of {0} in house, so the group bill "
			             "is settled with it. Collect {1} on the group bill before "
			             "departure.").format(
				group["group_name"], group_bill_text(res.property, group_owed))})

	checkout_charges = round(sum(f["grand_total"] for f in own), digits)
	will_post = round(sum(
		flt(l["amount"]) + flt(l["gst_amount"]) for l in will_post_lines), digits)
	pending_not_on_folio = round(sum(
		flt(b["amount"]) for b in pending if b.get("billable")), digits)
	# Plain split for the desk: Folio View shows on_folio_now; this sheet
	# shows at_checkout (after remaining nights). Pending restaurant /
	# laundry is separate until posted or settled at the outlet.
	bill_split = {
		"on_folio_now": posted_charges,
		"at_checkout": checkout_charges,
		"will_post": will_post,
		"will_post_lines": [
			{"charge_type": l["charge_type"], "description": l["description"],
			 "posting_date": l["posting_date"], "amount": l["amount"],
			 "gst_amount": l["gst_amount"], "folio": l["folio"],
			 "folio_type": l["folio_type"], "group": l["group"]}
			for l in will_post_lines
		],
		"pending_not_on_folio": pending_not_on_folio,
		"guest_pays": owed,
		"company_pays": city_total,
		"company": res.company,
		"company_name": company_name,
		"rules": billing_rules,
		"explained": will_post > eps or pending_not_on_folio > eps
		             or bool(res.company) or city_total > eps,
	}

	return {
		"reservation": {
			"name": res.name, "status": res.status, "guest": res.guest,
			"guest_name": res.guest_name, "company": res.company,
			"company_name": company_name,
			"group_booking": res.get("group_booking"),
			"room": res.room, "room_number": room.room_number if room else None,
			"room_type": res.room_type,
			"room_type_name": frappe.db.get_value(
				"Room Type", res.room_type, "room_type_name"),
			"check_in_date": str(res.check_in_date),
			"check_out_date": str(res.check_out_date),
			"adults": res.adults, "children": res.children,
			"vip": frappe.db.get_value("Guest", res.guest, "vip") if res.guest else 0,
		},
		"room": room,
		"room_check": _room_check(res),
		"currency_symbol": symbol,
		"money_digits": calc_digits(res.property),
		"payment_modes": modes,
		"pin_required": needs_pin,
		"till_open": till_open,
		"till": till,
		"folios": folio_rows,
		"groups": groups,
		"bill_split": bill_split,
		"totals": {
			"charges": checkout_charges,
			"paid": round(sum(f["paid_total"] for f in own), digits),
			"balance": round(sum(f["balance"] for f in own), digits),
			"owed": owed, "refund_due": refund_due,
			"group_owed": group_owed,
			"city_ledger_eligible": city_total,
			"to_city_ledger": city_total,
		},
		"billing": {"company": res.company, "company_name": company_name,
		            "credit_allowed": bool(pos["to_city_ledger"]),
		            "rules": billing_rules},
		"city_ledger": [{"folio": f, "company": c, "amount": b,
		                 "folio_type": frappe.db.get_value("Folio", f, "folio_type"),
		                 "company_name": frappe.db.get_value(
			                 "Corporate Account", c, "company_name") or c}
		                for f, c, b in pos["to_city_ledger"]],
		"credit": credit,
		"deposit": {
			"name": deposit.get("name"), "status": deposit.get("status"),
			"held": held, "folio": dep_folio,
			"collected_amount": flt(deposit.get("collected")),
			"withheld_amount": flt(deposit.get("withheld")),
			"refunded_amount": flt(deposit.get("refunded")),
			"balance": held,
		} if deposit.get("name") else None,
		"collect": collect,
		"refunds": refunds,
		"pending_bills": pending,
		"late_checkout": late,
		"early_departure": early,
		"companions": companions,
		"group_bill": ({"group_booking": group["group_booking"],
		                "group_name": group["group_name"], "owed": group_owed,
		                "to_city_ledger": round(sum(
			                b for _f, _c, b in group["to_city_ledger"]), digits),
		                "folios": [g["name"] for g in group["folios"]],
		                "can_override": group["can_override"]}
		               if group else None),
		"blockers": blockers,
		"notices": notices,
		"settled": settled,
		"actions": {
			"can_checkout": in_house and settled and not hard and not credit_stuck,
			# the same, if a manager lets the group leave without paying its bill:
			# no money changes hands, so a closed till is no obstacle then
			"can_checkout_if_group_released": bool(
				in_house and group_owed > eps and group["can_override"]
				and owed <= eps and refund_due <= eps and not credit_stuck
				and not [b for b in hard if not (
					b["code"] == "till_closed" and not refunds
					and all(c.get("group_bill") for c in collect))]),
			"can_check_out_role": can_check_out,
			"can_collect": bool(collect),
			"can_refund": bool(refunds),
			"can_city_ledger": bool(pos["to_city_ledger"]),
			"can_refund_deposit": held > eps and bool(dep_folio),
			"can_withhold_deposit": held > eps and in_house,
		},
	}


def _deposit_mode(folio: str, modes: list[str]) -> str | None:
	from kamra.deposit import _last_mode
	mode = _last_mode(folio)
	return mode if mode in modes else None


# --- leaving early -------------------------------------------------------------

EARLY_FEES = ("None", "One Night", "All Nights")


def early_departure_plan(res) -> dict | None:
	"""A guest in house checking out before the booked date: the nights they
	won't use and what the property's early-departure charge
	(settings: early_departure_fee) makes of them. None when the stay is
	not leaving early. Reads only.

	The stay is shortened to the business date (never below one night), so
	check-out posts only the nights stayed; the charge, if any, is the
	room rate of the first unused night or of all of them, one line per
	tax rate: each night is taxed as its room charge would have been (an
	Indian slab follows the night's tariff)."""
	if res.status != "Checked In" or res.get("is_day_use"):
		return None
	from frappe.utils import add_days, date_diff

	from kamra.business_date import get_business_date
	from kamra.folio import _nightly_gst, _nightly_room_rate
	from kamra.ledger import home_digits
	from kamra.settings import get_setting

	digits = max(home_digits(res.property), 2)
	booked_out = getdate(res.check_out_date)
	# the calendar too: leaving in the morning before the night audit has
	# rolled the business date, last night was slept, not unused
	new_out = max(getdate(get_business_date(res.property)), getdate(nowdate()),
	              getdate(add_days(res.check_in_date, 1)))
	if new_out >= booked_out:
		return None
	unused = [getdate(add_days(new_out, i))
	          for i in range(date_diff(booked_out, new_out))]
	rates = [round(flt(_nightly_room_rate(res, d)), digits) for d in unused]
	taxes = [flt(_nightly_gst(res, d)) for d in unused]
	by_tax = {}
	for rate, tax in zip(rates, taxes):
		line = by_tax.setdefault(tax, {"nights": 0, "amount": 0.0, "tax_rate": tax})
		line["nights"] += 1
		line["amount"] = round(line["amount"] + rate, digits)
	policy = get_setting(res.property, "early_departure_fee")
	if policy not in EARLY_FEES:
		policy = "All Nights"
	from kamra.credit import can_override
	return {
		"booked_check_out": str(booked_out),
		"new_check_out": str(new_out),
		"unused_nights": len(unused),
		"policy": policy,
		"fees": {"None": 0.0, "One Night": rates[0],
		         "All Nights": round(sum(rates), digits)},
		"lines": {"None": [],
		          "One Night": [{"nights": 1, "amount": rates[0], "tax_rate": taxes[0]}],
		          "All Nights": list(by_tax.values())},
		"can_override": can_override(),
	}


def apply_early_departure(reservation: str, reason: str,
                          fee: str | None = None) -> dict:
	"""Shorten a stay that is leaving early and post its early-departure
	charge. The stay goes through the amend path (api._amend_dates), so
	availability, the channel manager and the price all follow; the booked
	date and the reason stay on the reservation for the Early departures
	report. `fee` other than the property's policy is Finance's or a Hotel
	Admin's call (kamra.credit.can_override), never an agent's."""
	# locked: two clicks at once must not shorten and charge twice; the
	# second waits, then finds the stay already shortened and stops. The
	# property first, in the order every booking save takes them (#985)
	from kamra.kamra.doctype.reservation.reservation import lock_property_for_inventory
	lock_property_for_inventory(frappe.db.get_value("Reservation", reservation, "property"))
	res = frappe.get_doc("Reservation", reservation, for_update=True)
	plan = early_departure_plan(res)
	if not plan:
		frappe.throw(_("This stay is not leaving before its booked date."))
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Give a reason for the early departure."))
	fee = fee or plan["policy"]
	if fee not in EARLY_FEES:
		frappe.throw(_("The early departure charge must be one of: {0}.").format(
			", ".join(EARLY_FEES)))
	if fee != plan["policy"] and not plan["can_override"]:
		frappe.throw(_("Only Finance or a Hotel Admin can change the early departure "
		               "charge from the property's policy ({0}).").format(_(plan["policy"])),
		             frappe.PermissionError)
	amount = plan["fees"][fee]
	from kamra.api import _amend_dates
	note = (f"early departure, {plan['unused_nights']} night(s) unused, "
	        f"charge {fee}" + (f" (policy {plan['policy']})" if fee != plan["policy"] else "")
	        + f": {reason}")
	# the guest has agreed to leave: the desk confirmed the shorter stay.
	# Role-gated by the caller; Finance has no Reservation DocPerm.
	res.flags.ignore_permissions = True
	_amend_dates(res, str(res.check_in_date), plan["new_check_out"],
	             confirm_price=1, note=note[:700])
	frappe.db.set_value("Reservation", res.name, {
		"booked_check_out_date": res.get("booked_check_out_date") or plan["booked_check_out"],
		"early_departure_reason": reason[:500]}, update_modified=False)
	from kamra.ledger import calc_digits, cent_tol
	if amount > cent_tol(EPS, calc_digits(res.property)):
		from kamra.business_date import get_business_date
		from kamra.folio import _recalculate, target_folio
		from kamra.ledger import code_for_charge_type, save_folio
		# the charge stands in for room nights: it bills where the room does
		# (a company that pays the room pays it), as check-out would have
		# billed those nights
		folio = frappe.get_doc("Folio", target_folio(res, "Room"))
		# its own charge type, not Room: a Room line is a posted night
		# (deduped by date, counted in room nights and ADR); the rate rides
		# on the line, so each slab bills exactly
		for line in plan["lines"][fee]:
			folio.append("charges", {
				"posting_date": get_business_date(res.property),
				"charge_type": "Early Departure",
				"transaction_code": code_for_charge_type("Early Departure"),
				"reservation": res.name,
				"description": _("Early departure: {0} of {1} unused night(s) at {2}% tax").format(
					line["nights"], plan["unused_nights"], f"{line['tax_rate']:g}"),
				"qty": 1, "rate": line["amount"], "amount": line["amount"],
				"gst_rate": line["tax_rate"], "auto_posted": 1,
			})
		_recalculate(folio)
		save_folio(folio)
	return {"ok": True, "reservation": res.name,
	        "check_out_date": plan["new_check_out"],
	        "booked_check_out": plan["booked_check_out"],
	        "unused_nights": plan["unused_nights"],
	        "fee": fee, "amount": amount}
