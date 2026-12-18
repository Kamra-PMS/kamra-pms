"""Front-desk persona suite — one shift at the desk, driven through the
whitelisted API as a REAL Front Desk user.

Where eval_harness checks the rules engine as Administrator, this suite
plays a person: frappe.set_user() to a Front Desk account, no
ignore_permissions anywhere in the journey calls — so every check also
exercises RBAC (@require_roles) and doctype permissions exactly as the
UI does. Includes the things a front-desk person must NOT be able to do.

Runs in a transaction and rolls back — no data left behind.

Run via bench console:
    from kamra.scripts.frontdesk_eval import execute; execute()
"""

import frappe
from frappe.utils import add_days, nowdate

from kamra.scripts import eval_harness

P = eval_harness.P  # same EVAL Hotel sandbox
FD_USER = "eval.frontdesk@kamra.local"
RESULTS = []
RT = ROOM = ROOM2 = None


def check(name):
	def wrap(fn):
		def run():
			try:
				fn()
				RESULTS.append((name, True, ""))
			except AssertionError as e:
				RESULTS.append((name, False, str(e)))
			except Exception as e:
				import traceback
				tail = " | ".join(
					line.strip()
					for line in traceback.format_exc().splitlines()[-6:]
				)
				RESULTS.append((name, False, f"{type(e).__name__}: {e} [{tail}]"))
			finally:
				frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- controlled user context switch; target user is validated and scope-limited in this flow
		run.__name__ = name
		return run
	return wrap


class at_the_desk:
	"""Everything inside runs as the Front Desk user."""

	def __enter__(self):
		frappe.set_user(FD_USER)  # nosemgrep: frappe-setuser -- controlled user context switch; target user is validated and scope-limited in this flow

	def __exit__(self, *exc):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- controlled user context switch; target user is validated and scope-limited in this flow


def setup():
	rt, room = eval_harness.setup()
	# a second room so group bookings and sold-out scenarios are real
	room2 = frappe.get_doc({
		"doctype": "Room", "property": P, "room_number": "E102",
		"room_type": rt,
	}).insert(ignore_permissions=True)
	if not frappe.db.exists("User", FD_USER):
		frappe.get_doc({
			"doctype": "User", "email": FD_USER, "first_name": "Eval",
			"last_name": "FrontDesk", "send_welcome_email": 0,
			"roles": [{"role": "Front Desk"}],
		}).insert(ignore_permissions=True)
	return rt, room, room2.name


def _book(guest_name, phone, ci, co, **kw):
	from kamra import api
	return api.create_booking(
		property=P, room_type=RT, check_in_date=ci, check_out_date=co,
		guest_name=guest_name, phone=phone, **kw)


# ---------------------------------------------------------------- journeys

@check("walk-in: quote, book, room auto-assigned, price computed")
def f1():
	from kamra import api
	with at_the_desk():
		q = api.get_quote(P, RT, nowdate(), add_days(nowdate(), 1), 2, 0)
		assert q["amount_after_tax"] > 0, q
		out = _book("FD Walkin", "+91 71000 00001", nowdate(),
		            add_days(nowdate(), 1))
		res = frappe.get_doc("Reservation", out["reservation"])
		assert res.status == "Confirmed", res.status
		assert res.room, "no room auto-assigned"
		assert res.amount_after_tax == q["amount_after_tax"], (
			res.amount_after_tax, q["amount_after_tax"])


@check("the 11-guest regression: over-capacity walk-in refused at the desk")
def f2():
	with at_the_desk():
		try:
			_book("FD Crowd", "+91 71000 00002", "2032-01-01", "2032-01-02",
			      adults=11)
			raise AssertionError("11 adults accepted in a 3-adult room type")
		except frappe.ValidationError:
			pass  # expected refusal


@check("check-in opens a folio; checkout spawns the housekeeping task")
def f3():
	from kamra import api
	with at_the_desk():
		out = _book("FD Stayer", "+91 71000 00003", nowdate(),
		            add_days(nowdate(), 1))
		api.check_in(out["reservation"])
		folio = api.get_folio(out["reservation"])
		assert folio["status"] == "Open", folio["status"]
		# settlement has its own eval (t86); this journey is about housekeeping
		frappe.flags.allow_unsettled_checkout = True
		try:
			api.check_out(out["reservation"])
		finally:
			frappe.flags.allow_unsettled_checkout = False
	res = frappe.get_doc("Reservation", out["reservation"])
	assert res.status == "Checked Out", res.status
	hk = frappe.db.exists("Housekeeping Task", {"room": res.room,
	                                            "status": ("!=", "Verified")})
	assert hk, "checkout did not create a housekeeping task"


@check("post a minibar charge: GST applied, posted exactly once")
def f4():
	from kamra import api
	with at_the_desk():
		out = _book("FD Minibar", "+91 71000 00004", "2032-02-01", "2032-02-02")
		api.check_in(out["reservation"])
		folio = api.get_folio(out["reservation"])["name"]
		before = frappe.get_doc("Folio", folio)
		r = api.add_folio_charge(folio, "Minibar", "2x cola", 400)
		after = frappe.get_doc("Folio", folio)
		assert len(after.charges) == len(before.charges) + 1
		line = after.charges[-1]
		# minibar is F&B; the localization pack (India: 5%) decides the
		# rate server-side even when the caller sends none
		assert line.gst_rate == 5, (
			f"minibar should carry the pack F&B rate (5), got {line.gst_rate}")
		assert r["balance"] == after.grand_total - after.payments_total


@check("guest disputes a charge: void restores the balance, keeps the trail")
def f5():
	from kamra import api
	with at_the_desk():
		out = _book("FD Dispute", "+91 71000 00005", "2032-02-05", "2032-02-06")
		api.check_in(out["reservation"])
		folio = api.get_folio(out["reservation"])["name"]
		base = frappe.get_doc("Folio", folio).grand_total
		api.add_folio_charge(folio, "Laundry", "pressing", 300)
		fd = frappe.get_doc("Folio", folio)
		row = fd.charges[-1].name
		api.void_folio_charge(folio, row, reason="guest disputed")
		fd.reload()
		assert fd.grand_total == base, (fd.grand_total, base)


@check("route the room charge to a Company folio: totals conserved")
def f6():
	from kamra import api
	from kamra.folio import post_room_night
	with at_the_desk():
		out = _book("FD Corporate", "+91 71000 00006",
		            "2032-02-10", "2032-02-11")
		api.check_in(out["reservation"])
		main = api.get_folio(out["reservation"])["name"]
	# night posting is the auditor's job, not the persona's
	post_room_night(frappe.get_doc("Reservation", out["reservation"]),
	                "2032-02-10")
	with at_the_desk():
		company = api.split_folio(out["reservation"], "Company")["folio"]
		fd = frappe.get_doc("Folio", main)
		total = fd.grand_total
		api.transfer_folio_charge(main, fd.charges[0].name, company)
		a = frappe.get_doc("Folio", main)
		b = frappe.get_doc("Folio", company)
		assert a.grand_total + b.grand_total == total, (
			a.grand_total, b.grand_total, total)


@check("settle and close: payment clears, invoice minted, folio frozen")
def f7():
	from kamra import api
	from kamra.folio import post_room_night
	with at_the_desk():
		out = _book("FD Settle", "+91 71000 00007", "2032-02-15", "2032-02-16")
		api.check_in(out["reservation"])
		folio = api.get_folio(out["reservation"])["name"]
	post_room_night(frappe.get_doc("Reservation", out["reservation"]),
	                "2032-02-15")
	with at_the_desk():
		# a real cashier must have an open till before money moves
		# (Finance → Cashier); open one for this shift
		from kamra.cashier import open_session
		open_session(P)
		fd = frappe.get_doc("Folio", folio)
		api.add_folio_payment(folio, "UPI", fd.grand_total)
		# an in-house guest's bill is invoiced with Settle & continue stay
		inv = api.part_settle_folio(folio)
		assert inv["invoice_number"].startswith("INV-"), inv
		fd.reload()
		fd.charges[0].amount = 1
		try:
			fd.save()
			raise AssertionError("closed folio accepted a charge edit")
		except frappe.ValidationError:
			pass  # expected refusal


@check("double booking the same room is refused at the desk")
def f8():
	# this scenario is about a hard sold-out house - pin the allowance to 0
	# (the shared eval setup opens it up for the stacking tests)
	frappe.db.set_value("Property", P, "overbooking_pct", 0)
	with at_the_desk():
		_book("FD First", "+91 71000 00008", "2032-03-01", "2032-03-03")
		_book("FD Second", "+91 71000 00009", "2032-03-01", "2032-03-03")
		# two rooms exist, so both fit; with no overbooking allowance the
		# third guest is refused outright - the desk's options are the
		# waitlist or a higher allowance in Settings
		try:
			_book("FD Third", "+91 71000 00010", "2032-03-01", "2032-03-03")
			raise AssertionError("sold-out window accepted a third booking")
		except frappe.exceptions.ValidationError:
			pass  # expected refusal
		out = _book("FD Third", "+91 71000 00010", "2032-03-01",
		            "2032-03-03", waitlist=1)
		res = frappe.get_doc("Reservation", out["reservation"])
		assert res.status == "Waitlist" and not res.room, res.status
	frappe.db.set_value("Property", P, "overbooking_pct", 400)


@check("blacklisted guest is refused with the reason")
def f9():
	with at_the_desk():
		out = _book("FD Banned", "+91 71000 00011", "2032-03-08", "2032-03-09")
	guest = frappe.db.get_value("Reservation", out["reservation"], "guest")
	# the manager flags the profile after a chargeback
	frappe.db.set_value("Guest", guest,
		{"blacklisted": 1, "blacklist_reason": "chargeback fraud"})
	with at_the_desk():
		try:
			_book("FD Banned", "+91 71000 00011", "2032-03-10", "2032-03-11")
			raise AssertionError("blacklisted guest was accepted")
		except frappe.ValidationError:
			pass  # expected refusal


@check("group of two rooms books as ONE group with a master folio")
def f10():
	from kamra import api
	with at_the_desk():
		grp = api.create_group_booking(
			property=P, group_name="FD Offsite",
			check_in_date="2032-04-01", check_out_date="2032-04-02",
			rooms=[{"room_type": RT, "count": 2}],
			guest_name="FD Lead", phone="+91 71000 00012")
		assert len(grp["created"]) == 2, grp
		master = api.group_master_folio(grp["group_booking"])["folio"]
		assert master, "no master folio for the group"


@check("sold out: waitlist parks the stay, cancellation frees, promote assigns")
def f11():
	from kamra import api
	with at_the_desk():
		first = _book("FD Full1", "+91 71000 00014", "2032-05-01", "2032-05-02")
		_book("FD Full2", "+91 71000 00015", "2032-05-01", "2032-05-02")
		parked = _book("FD Waiting", "+91 71000 00016",
		               "2032-05-01", "2032-05-02", waitlist=1)
		res = frappe.get_doc("Reservation", parked["reservation"])
		assert res.status == "Waitlist" and not res.room
		wl = api.waitlist(P)
		assert any(w["name"] == parked["reservation"] for w in wl), wl
		api.cancel_reservation(first["reservation"], reason="plans changed")
		out = api.promote_waitlist(parked["reservation"])
		assert out.get("room"), out
		res.reload()
		assert res.status == "Confirmed", res.status


@check("day-use: same-day stay books, occupies, and checks out today")
def f12():
	with at_the_desk():
		out = _book("FD Dayuse", "+91 71000 00017", "2032-06-01", "2032-06-01")
		res = frappe.get_doc("Reservation", out["reservation"])
		assert res.is_day_use or res.nights == 0, (
			res.get("is_day_use"), res.nights)


@check("RBAC: the desk cannot set rates or read the owner briefing")
def f13():
	from kamra import api
	with at_the_desk():
		try:
			api.set_room_rate(P, RT, "2032-07-01", "2032-07-02", 5000)
			raise AssertionError("Front Desk changed a room rate")
		except frappe.PermissionError:
			pass  # expected refusal
		try:
			api.owner_briefing(P)
			raise AssertionError("Front Desk read the owner briefing")
		except frappe.PermissionError:
			pass  # expected refusal


# ------------------------------------------------- desk scenarios (docs-site/desk-scenarios.md)

@check("company GST invoice: the company folio bills the company's GSTIN, the guest's own bill stays the guest's")
def f14():
	from kamra import api
	from kamra.cashier import open_session
	from kamra.folio import post_room_night
	gstin = "29AAACE1234F1Z5"
	comp = frappe.get_doc({
		"doctype": "Corporate Account", "company_name": "EVAL FD GST Corp",
		"gstin": gstin,
		"billing_rules": [{"charge_type": "Room", "pay_by": "Company"}],
	}).insert(ignore_permissions=True).name
	with at_the_desk():
		out = _book("FD GST Guest", "+91 71000 00018", "2032-08-01", "2032-08-02",
		            booking_type="Corporate", company=comp)
		api.check_in(out["reservation"])
	post_room_night(frappe.get_doc("Reservation", out["reservation"]), "2032-08-01")
	with at_the_desk():
		company = frappe.db.get_value(
			"Folio", {"reservation": out["reservation"], "folio_type": "Company"})
		assert company, "the room never reached a Company folio"
		bill_to = api.folio_invoice(company)["bill_to"]
		assert bill_to and bill_to["gstin"] == gstin, bill_to
		guest = api.get_folio(out["reservation"])["name"]
		assert api.folio_invoice(guest)["bill_to"] is None, "guest bill billed to the company"
		open_session(P)
		api.add_folio_payment(company, "Bank Transfer",
		                      frappe.db.get_value("Folio", company, "balance"))
		inv = api.part_settle_folio(company)
		assert inv["invoice_number"], inv


@check("cash variance at shift close: the till closes short, the variance is recorded and flagged, never blocked")
def f15():
	from unittest.mock import patch

	from kamra import api, cashier
	with at_the_desk():
		sess = cashier.open_session(P)["name"]
		out = _book("FD Cash", "+91 71000 00019", "2032-08-05", "2032-08-06")
		api.check_in(out["reservation"])
		folio = api.get_folio(out["reservation"])["name"]
		api.add_folio_payment(folio, "Cash", 500)
		expected = cashier.session_as_dict(sess)["expected_cash"]
		with patch("kamra.cashier.get_setting", return_value=50):
			closed = cashier.close_session(sess, counted_cash=expected - 100)
	assert closed["status"] == "Closed", closed["status"]
	assert round(closed["variance"], 2) == -100, closed["variance"]
	assert closed["variance_status"] == "Needs Review", closed.get("variance_status")


@check("banquet advance: the desk takes it, the balance drops; a security deposit is held, not paid")
def f16():
	from kamra import banquet as bq
	venue = frappe.get_doc({
		"doctype": "Venue", "property": P, "venue_name": "FD Eval Hall",
		"venue_type": "Banquet Hall", "capacity": 200, "base_price": 40000,
		"gst_rate": 18,
	}).insert(ignore_permissions=True).name
	with at_the_desk():
		fn = bq.create_enquiry(property=P, venue=venue, event_date="2032-09-01",
		                       customer_name="FD Banquet", attendees=100,
		                       start_time="19:00", end_time="23:00")["function"]
		bq.set_status(fn, "Confirmed")
		total = frappe.db.get_value("Venue Booking", fn, "grand_total")
		assert total > 0, total
		bq.record_receipt(fn, 10000, kind="Security Deposit", mode="UPI")
		r = bq.record_receipt(fn, 15000, kind="Advance", mode="UPI")
	assert r["received"] == 15000, r
	assert abs(r["balance_due"] - (total - 15000)) < 0.01, (r, total)
	assert frappe.db.get_value("Venue Booking", fn, "deposit_held") == 10000


@check("POS bill to a room: a dine-in bill charged to an in-house room lands on that guest's folio once")
def f17():
	from kamra import api, pos
	outlet = frappe.get_doc({
		"doctype": "POS Outlet", "property": P, "outlet_name": "FD Eval Cafe",
		"outlet_type": "Restaurant", "gst_rate": 5,
	}).insert(ignore_permissions=True).name
	item = frappe.get_doc({
		"doctype": "Menu Item", "property": P, "outlet": outlet,
		"item_name": "FD Eval Biryani", "category": "Food", "price": 300,
		"is_veg": 0, "available": 1, "prep_station": "Kitchen",
	}).insert(ignore_permissions=True).name
	with at_the_desk():
		out = _book("FD Diner", "+91 71000 00020", "2032-08-10", "2032-08-11")
		api.check_in(out["reservation"])
		folio = api.get_folio(out["reservation"])["name"]
		base = frappe.db.get_value("Folio", folio, "grand_total")
		room = frappe.db.get_value("Reservation", out["reservation"], "room")
		o = pos.create_order(outlet, [{"menu_item": item, "qty": 2}],
		                     table_no="T1", order_type="Dine In")
		pos.charge_to_room(o["order"], room)
		assert pos.deliver_order(o["order"])["posted_to_folio"]
	# 600 + 5% F&B GST
	added = frappe.db.get_value("Folio", folio, "grand_total") - base
	assert round(added, 2) == 630, added
	rows = frappe.get_all("Folio Charge", filters={"description": ["like", f"%{o['order']}%"]})
	assert len(rows) == 1, rows


@check("Arabic desk: an Arabic name books and is found, and the desk's refusals come back in Arabic")
def f18():
	from kamra import api
	from kamra.folio import post_room_night
	name = "محمد العتيبي"
	with at_the_desk():
		out = _book(name, "+971 50 000 0021", "2032-08-15", "2032-08-16")
		api.check_in(out["reservation"])
		folio = api.get_folio(out["reservation"])["name"]
	post_room_night(frappe.get_doc("Reservation", out["reservation"]), "2032-08-15")
	lang = frappe.local.lang
	try:
		with at_the_desk():
			found = api.guest_search("العتيبي")
			assert any(g["full_name"] == name for g in found), found
			frappe.local.lang = "ar"
			try:
				api.post_discount(folio, 10, "Percent", reason="")
				raise AssertionError("discount without a reason accepted")
			except frappe.ValidationError as e:
				assert "الخصم يحتاج سببًا" in str(e), str(e)
	finally:
		frappe.local.lang = lang


@check("agent-run check-in: over MCP the agent sees what's missing, is refused without a room, then checks in and is logged")
def f19():
	from kamra.checkin import CheckInStepsMissing
	from kamra.mcp_tools import BY_NAME, call_tool
	room = frappe.get_doc({
		"doctype": "Room", "property": P, "room_number": "E103",
		"room_type": RT, "housekeeping_status": "Clean",
	}).insert(ignore_permissions=True).name
	# the agent can't skip a check-in step: no such tool exists
	assert "skip_checkin_step" not in BY_NAME
	frappe.flags.kamra_checkin_steps_off = False
	try:
		with at_the_desk():
			out = _book("FD Agent", "+91 71000 00022", nowdate(),
			            add_days(nowdate(), 1), assign_room=0)
			res = out["reservation"]
			ready = call_tool(BY_NAME["check_in_readiness"], {"reservation": res}, P)
			assert ready["ready"] is False, ready
			assert "assign_room" in {m["step"] for m in ready["missing_required"]}, ready
			try:
				call_tool(BY_NAME["check_in"], {"reservation": res}, P)
				raise AssertionError("agent checked in a guest with no room")
			except CheckInStepsMissing:
				pass
			call_tool(BY_NAME["check_in"], {"reservation": res, "room": room}, P)
	finally:
		frappe.flags.kamra_checkin_steps_off = True
	doc = frappe.get_doc("Reservation", res)
	assert doc.status == "Checked In" and doc.room == room, (doc.status, doc.room)
	assert doc.checked_in_by == FD_USER, doc.checked_in_by
	assert frappe.db.exists("Agent Action Log", {
		"action_type": "mcp_check_in", "action_channel": "MCP"}), "agent check-in not logged"


@check("morning no-show release: the fee matches the preview and the room is free to sell again")
def f20():
	from kamra import night_audit
	day = "2032-08-20"
	saved = frappe.db.get_value("Property", P, ["business_date", "no_show_charge"], as_dict=True)
	with at_the_desk():
		out = _book("FD NoShow", "+91 71000 00023", day, add_days(day, 1))
	res = out["reservation"]
	room = frappe.db.get_value("Reservation", res, "room")
	# the audit closed yesterday; the desk opens on the arrival date
	frappe.db.set_value("Property", P, {"business_date": day, "no_show_charge": "First Night"})
	try:
		with at_the_desk():
			try:
				_book("FD Too Early", "+91 71000 00026", day, add_days(day, 1), room=room)
				raise AssertionError("the room sold twice before the no-show")
			except frappe.ValidationError:
				pass
			pre = night_audit.no_show_preview(res)
			ns = night_audit.eod_mark_no_show(res, reason="did not arrive")
			assert abs(ns["fee_amount"] - pre["fee_amount"]) < 0.01, (pre, ns)
			assert frappe.db.get_value("Reservation", res, "status") == "No Show"
			again = _book("FD Late Walkin", "+91 71000 00024", day, add_days(day, 1),
			              room=room)
			assert frappe.db.get_value("Reservation", again["reservation"], "room") == room
	finally:
		frappe.db.set_value("Property", P, {"business_date": saved.business_date,
		                                    "no_show_charge": saved.no_show_charge})


@check("due-out with a balance: check-out shows what is owed and refuses until it is paid")
def f21():
	from kamra import api
	from kamra.cashier import open_session
	with at_the_desk():
		out = _book("FD DueOut", "+91 71000 00025", "2032-08-25", "2032-08-26")
		res = out["reservation"]
		api.check_in(res)
		ctx = api.checkout_context(res)
		owed = ctx["totals"]["owed"]
		assert owed > 0 and not ctx["actions"]["can_checkout"], ctx["totals"]
		assert any(b["code"] == "owed" for b in ctx["blockers"]), ctx["blockers"]
		try:
			api.check_out(res)
			raise AssertionError("checked out with an unpaid bill")
		except frappe.ValidationError as e:
			assert "still owed" in str(e), e
		open_session(P)
		api.add_folio_payment(api.get_folio(res)["name"], "UPI", owed)
		api.check_out(res)
	assert frappe.db.get_value("Reservation", res, "status") == "Checked Out"


def execute():
	global RT, ROOM, ROOM2
	frappe.local.lang = frappe.local.lang or "en"
	# these journeys check in through api.check_in directly; the guided
	# check-in's required steps are covered by the eval harness (t340+)
	frappe.flags.kamra_checkin_steps_off = True
	real_commit, frappe.db.commit = frappe.db.commit, lambda *a, **k: None
	frappe.db.savepoint("fd_eval_start")
	try:
		RT, ROOM, ROOM2 = setup()
		for fn in (f1, f2, f3, f4, f5, f6, f7, f8, f9, f10, f11, f12, f13,
		           f14, f15, f16, f17, f18, f19, f20, f21):
			fn()
	finally:
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- controlled user context switch; target user is validated and scope-limited in this flow
		frappe.db.commit = real_commit
		frappe.db.rollback(save_point="fd_eval_start")

	passed = sum(1 for _, ok, _ in RESULTS if ok)
	print(f"\n=== Front-desk journey: {passed}/{len(RESULTS)} passed ===")
	for name, ok, msg in RESULTS:
		print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" — {msg}" if msg else ""))
	RESULTS.clear()
