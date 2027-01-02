"""Opera-style cashier till: open/close sessions, float, paid-outs, drops,
and a unified cash trail for front-office + POS.

Money actions elsewhere call record_cashier_txn(...) after resolving the
caller's open session. Agents bypass the session gate (same rule as PIN)."""

from __future__ import annotations

from typing import Any

import frappe
from frappe.utils import now_datetime

from kamra.activity import log_row
from kamra.authz import is_agent_identity, require_perm
from kamra.business_date import ensure_business_date, get_business_date
from kamra.business_date import report_range_end as _range_end
from kamra.settings import get_setting

CASH_MODES = ("Cash",)
CARD_MODES = ("Card",)


def _agent_bypass() -> bool:
	# the agent's own identity, not a human calling through the copilot or MCP
	return is_agent_identity()


def _till_owner() -> str:
	"""Whose till a payment goes on: the signed-in user's own. An agent
	identity working for a person (authz.act_as) takes that person's till;
	working for nobody, its own. Never another cashier's."""
	if _agent_bypass():
		return frappe.flags.kamra_on_behalf_of or frappe.session.user
	return frappe.session.user


def _cashier_for_user(property: str, user: str | None = None) -> str | None:
	user = user or frappe.session.user
	name = frappe.db.get_value(
		"Cashier",
		{"property": property, "user": user, "disabled": 0},
		"name",
	)
	return name


def ensure_cashier(property: str, user: str | None = None) -> str:
	"""Auto-provision a Cashier ID for the user on first till open."""
	user = user or frappe.session.user
	existing = _cashier_for_user(property, user)
	if existing:
		return existing
	# Stable short id from username
	base = (user.split("@")[0] or "csh")[:12].upper().replace(".", "")
	cid = f"{base}-{property[:8]}".upper()
	n = 1
	while frappe.db.exists("Cashier", {"cashier_id": cid}):
		n += 1
		cid = f"{base}{n}-{property[:8]}".upper()
	doc = frappe.get_doc({
		"doctype": "Cashier",
		"cashier_id": cid,
		"user": user,
		"property": property,
		"is_floating": 0,
		"max_cash_refund": get_setting(property, "max_cash_refund"),
	})
	doc.insert(ignore_permissions=True)
	return doc.name


def _open_session_names(property: str, user: str) -> list[str]:
	"""The user's open tills here, newest first. Usually one; a person
	covering two stations holds one per terminal."""
	return frappe.get_all(
		"Cashier Session",
		filters={"property": property, "user": user, "status": "Open"},
		pluck="name", order_by="opened_at desc, creation desc")


def _pick_session(names: list[str], outlet: str | None = None) -> str | None:
	"""Of several open tills, the one serving `outlet` (a POS bill goes to the
	till of its outlet), else the one opened last."""
	if outlet and len(names) > 1:
		for n in names:
			if frappe.db.get_value("Cashier Session", n, "outlet") == outlet:
				return n
	return names[0] if names else None


# who may open their own till (open_session); admins always may
TILL_OPENERS = ("Front Desk", "Finance", "Kamra Agent")


def tills_required(property: str | None) -> bool:
	"""Does this property take money through cashier tills? On by default.
	A small place with no cash drawer turns it off (Settings > Finance):
	payments are then recorded without a till, and the till screens
	(paid-outs, drops, petty cash, exchange) still need one."""
	return bool(get_setting(property, "use_cashier_tills"))


def can_open_till() -> bool:
	from kamra.authz import ADMIN
	return bool((set(TILL_OPENERS) | set(ADMIN)) & set(frappe.get_roles()))


def till_state(property: str) -> dict[str, Any]:
	"""What a money screen needs to know about the caller's till: is one
	needed, is it open, and can this user open it here (open_session)."""
	required = tills_required(property)
	session = _pick_session(_open_session_names(property, _till_owner()))
	return {
		"property": property,
		"required": required,
		"open": bool(session) or _agent_bypass() or not required,
		"session": session,
		"can_open": can_open_till(),
		"who_can_open": ["Front Desk", "Finance", "Hotel Admin"],
		"business_date": str(get_business_date(property) or ""),
	}


def require_open_session(property: str, outlet: str | None = None,
                         till_only: bool = False) -> str | None:
	"""The caller's own open till (_till_owner), the newest when several,
	or None for a payment taken off-till. Throws when a till is needed.

	`outlet`: which till to take when the user holds several.
	A property that does not use tills (use_cashier_tills off) records
	payments without one: None comes back instead of a refusal, unless
	`till_only` (a paid-out, drop, petty cash or exchange, which only make
	sense against a till). An agent identity (Administrator, the Kamra
	Agent) is not held to the till rule for payments: with no till of its
	own, or of the person it acts for, the payment is recorded off-till and
	still counts in collections (cash_summary_v2). It never lands on
	another cashier's till."""
	sess = _pick_session(_open_session_names(property, _till_owner()), outlet)
	if not sess:
		if not till_only and (_agent_bypass() or not tills_required(property)):
			return None
		frappe.throw(
			"NO_OPEN_SESSION: open your till under Finance → Cashier first.",
		)
	return sess


_TOTAL_FIELDS = ("system_cash", "system_card", "system_upi", "system_other",
                 "paid_outs", "drops", "petty_cash", "expected_cash")


def _recompute_session_totals(session: str, persist: bool = True) -> dict[str, float]:
	"""Re-add the session's transactions into its stored totals. The row is
	written only when a total actually moved: a screen that merely reads the
	till (current_session, on every load) must not write, or two loads at
	once race on the same row (MariaDB 1020 "Record has changed")."""
	rows = frappe.db.sql(
		"""
		SELECT kind, mode, COALESCE(SUM(amount), 0) AS total
		FROM `tabCashier Transaction`
		WHERE session = %s
		GROUP BY kind, mode
		""",
		session, as_dict=True,
	)
	sess = frappe.get_doc("Cashier Session", session)
	# the pack's instant modes keep their own bucket, stored
	# in system_upi / "upi" - field kept by name so existing tills read on
	from kamra.localization import instant_payment_modes, pack_for
	instant_modes = instant_payment_modes(pack_for(sess.property))
	cash = card = upi = other = foreign = paid_outs = drops = petty = 0.0
	for r in rows:
		amt = float(r.total or 0)
		kind = r.kind
		mode = r.mode or "Other"
		if kind == "Paid Out":
			paid_outs += abs(amt)
		elif kind == "Drop":
			drops += abs(amt)
		elif kind == "Petty Cash":
			petty += abs(amt)
		elif kind in ("Payment", "Exchange"):
			if mode == "Foreign Cash":
				foreign += amt  # home value of foreign notes; not in expected cash
			elif mode in CASH_MODES:
				cash += amt
			elif mode in CARD_MODES:
				card += amt
			elif mode in instant_modes:
				upi += amt
			else:
				other += amt
		elif kind == "Refund":
			# refunds reduce the mode bucket (amount stored negative)
			if mode in CASH_MODES:
				cash += amt
			elif mode in CARD_MODES:
				card += amt
			elif mode in instant_modes:
				upi += amt
			else:
				other += amt

	opening = float(sess.opening_float or 0)
	expected = opening + cash - paid_outs - drops - petty
	fresh = dict(zip(_TOTAL_FIELDS, (cash, card, upi, other, paid_outs, drops,
	                                 petty, expected)))
	from kamra.ledger import calc_digits, cent_tol
	moved = cent_tol(0.004, calc_digits(sess.property))
	if persist and any(abs(float(sess.get(k) or 0) - v) > moved
	                   for k, v in fresh.items()):
		sess.update(fresh)
		sess.save(ignore_permissions=True)
	return {
		"cash": cash, "card": card, "upi": upi, "other": other,
		"foreign_cash": foreign, "paid_outs": paid_outs, "drops": drops, "petty_cash": petty,
		"opening_float": opening, "expected_cash": expected,
	}


def record_cashier_txn(
	property: str,
	kind: str,
	mode: str,
	amount: float,
	*,
	folio: str | None = None,
	pos_order: str | None = None,
	reference: str | None = None,
	notes: str | None = None,
	session: str | None = None,
	outlet: str | None = None,
	card_network: str | None = None,
	card_last4: str | None = None,
	idempotency_key: str | None = None,
) -> str | None:
	"""Append a Cashier Transaction. Returns session name (or None)."""
	from kamra.localization import assert_payment_mode
	assert_payment_mode(property, mode)
	sess = session
	if not outlet and pos_order:
		outlet = frappe.db.get_value("POS Order", pos_order, "outlet")
	if not sess:
		sess = require_open_session(property, outlet)
	if not sess:
		# off-till: nothing goes in a till's journal; the payment's own
		# record (folio payment, POS bill) is what collections counts
		return None
	bd = get_business_date(property)
	from kamra.card_network import clean as clean_card
	card_network, card_last4 = clean_card(mode, card_network, card_last4)
	frappe.get_doc({
		"doctype": "Cashier Transaction",
		"session": sess,
		"property": property,
		"kind": kind,
		"mode": mode or "Cash",
		"amount": float(amount),
		"business_date": bd,
		"folio": folio,
		"pos_order": pos_order,
		"outlet": outlet or frappe.db.get_value("Cashier Session", sess, "outlet"),
		"reference": (reference or "")[:140] or None,
		"card_network": card_network,
		"card_last4": card_last4,
		"notes": notes,
		"idempotency_key": (idempotency_key or "").strip() or None,
		"posted_by": frappe.session.user,
		"posted_at": now_datetime(),
	}).insert(ignore_permissions=True)
	_recompute_session_totals(sess)
	return sess


def session_as_dict(name: str, persist: bool = True) -> dict[str, Any]:
	totals = _recompute_session_totals(name, persist=persist)
	doc = frappe.get_doc("Cashier Session", name)
	txns = frappe.get_all(
		"Cashier Transaction",
		filters={"session": name},
		fields=["name", "kind", "mode", "amount", "folio", "pos_order",
		        "reference", "posted_by", "posted_at", "notes"],
		order_by="posted_at desc",
		limit_page_length=200,
	)
	d = doc.as_dict()
	d["totals"] = totals
	d["transactions"] = txns
	d["cashier_id"] = frappe.db.get_value("Cashier", doc.cashier, "cashier_id")
	from kamra.localization import cash_denominations, pack_for
	d["denominations"] = cash_denominations(pack_for(doc.property))
	return d


def _session_view(name: str) -> dict[str, Any]:
	"""session_as_dict for a read-only endpoint. Should a concurrent request
	refresh the same session's totals first (MariaDB snapshot isolation
	raises 1020 on the second write), nothing of ours was written yet: start
	a fresh transaction and answer from it without writing."""
	try:
		return session_as_dict(name)
	except frappe.QueryDeadlockError:
		frappe.db.rollback()
		return session_as_dict(name, persist=False)


def _till(session: str | None) -> tuple:
	"""The till an activity log row is about; cash can also move without one."""
	return ("Cashier Session", session) if session else (None, None)


@frappe.whitelist()
@require_perm("Cashier Session", "operate_till")
def open_session(property: str, opening_float: float | None = None,
                 terminal: str | None = None, cashier_terminal: str | None = None):
	"""Open the caller's till for the current business date.

	`cashier_terminal` picks a configured till. Without it the session is the
	property's Default till, one per user, exactly as before terminals existed.
	A configured terminal has one open session at a time; one user may hold
	several, one per terminal."""
	ensure_business_date(property)
	user = frappe.session.user
	term = None
	if cashier_terminal:
		term = frappe.db.get_value(
			"Cashier Terminal", cashier_terminal,
			["name", "property", "disabled", "outlet", "default_float", "terminal_name"],
			as_dict=True)
		if not term or term.property != property:
			frappe.throw("That terminal is not at this property.")
		if term.disabled:
			frappe.throw("That terminal is switched off.")
		# The second opener waits here, then the locking read sees the session
		# the first one inserted.
		frappe.db.get_value("Cashier Terminal", term.name, "name", for_update=True)
		taken_rows = frappe.db.sql(
			"""SELECT name, `user` FROM `tabCashier Session`
			   WHERE cashier_terminal = %s AND status = 'Open'
			   FOR UPDATE""",
			term.name, as_dict=True)
		taken = taken_rows[0] if taken_rows else None
		if taken:
			if taken.user == user:
				return session_as_dict(taken.name)
			frappe.throw(f"{term.terminal_name} is already open under {taken.user}. "
			             "Ask them (or a manager) to close it first.")
	else:
		cashier_name = ensure_cashier(property, user)
		frappe.db.get_value("Cashier", cashier_name, "name", for_update=True)
		existing_rows = frappe.db.sql(
			"""SELECT name FROM `tabCashier Session`
			   WHERE property = %s AND `user` = %s AND status = 'Open'
			     AND IFNULL(cashier_terminal, '') = ''
			   FOR UPDATE""",
			(property, user), as_dict=True)
		if existing_rows:
			return session_as_dict(existing_rows[0].name)
	cashier = ensure_cashier(property, user)
	bd = get_business_date(property)
	opening = float(opening_float) if opening_float not in (None, "") else \
		float(term.default_float or 0) if term else 0.0
	doc = frappe.get_doc({
		"doctype": "Cashier Session",
		"property": property,
		"cashier": cashier,
		"user": user,
		"business_date": bd,
		"terminal": (term.terminal_name if term else terminal) or "",
		"cashier_terminal": term.name if term else None,
		"outlet": term.outlet if term else None,
		"status": "Open",
		"opening_float": opening,
		"opened_at": now_datetime(),
		"expected_cash": opening,
	})
	doc.insert(ignore_permissions=True)
	from kamra.localization import money_text
	log_row("till_opened", "Cashier Session", doc.name, property,
	        f"{doc.terminal or user}: opening float {money_text(property, opening)}")
	return session_as_dict(doc.name)


@frappe.whitelist()
@require_perm("Cashier Session", "view_tills")
def current_session(property: str, cashier_terminal: str | None = None):
	"""Caller's open session, or null. With several open, the newest unless
	`cashier_terminal` names one."""
	user = _till_owner()
	names = _open_session_names(property, user)
	if cashier_terminal:
		names = [n for n in names
		         if frappe.db.get_value("Cashier Session", n, "cashier_terminal") == cashier_terminal]
	name = names[0] if names else None
	if not name:
		return {
			"open": False,
			"business_date": get_business_date(property),
			"cashier": _cashier_for_user(property),
		}
	mine = _open_session_names(property, user)
	return {"open": True, "open_sessions": mine,
	        "open_tills": [{"name": n, "cashier_terminal": t, "terminal": lbl or "Default"}
	                       for n, t, lbl in (
	                           (n, *frappe.db.get_value("Cashier Session", n,
	                                                    ["cashier_terminal", "terminal"]))
	                           for n in mine)],
	        **_session_view(name)}


@frappe.whitelist()
@require_perm("Cashier Session", "view_tills")
def my_till(property: str):
	"""Read-only: does taking money here need a till, is the caller's open,
	and may the caller open one (open_session). The check-in, walk-in and
	check-out sheets read it to offer "Open my till" in place."""
	return till_state(property)


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "view_tills")
def close_session(session: str, counted_cash: float | None = None,
                  notes: str | None = None, pin: str | None = None,
                  cash_count=None):
	"""Count the drawer and close the till. cash_count is the optional
	count by note and coin, {value: count} or [{value, count}]; it must add
	up to counted_cash, and fills it when counted_cash is left out."""
	doc = frappe.get_doc("Cashier Session", session)
	if doc.status != "Open":
		frappe.throw("This session is already closed.")
	if doc.user != frappe.session.user and not (
			set(frappe.get_roles()) & {"Hotel Admin", "System Manager",
			                           "Administrator", "Finance",
			                           "Night Auditor"}):
		frappe.throw("Only the owning cashier (or Finance / the night auditor) can close this till.")
	from kamra.authz import require_cashier_pin
	require_cashier_pin(doc.property, pin)
	count = cash_count_rows(doc.property, cash_count)
	if count:
		from kamra.ledger import calc_digits, cent_tol
		digits = calc_digits(doc.property)
		total = round(sum(r["amount"] for r in count), digits)
		if counted_cash in (None, ""):
			counted_cash = total
		elif abs(float(counted_cash) - total) > cent_tol(0.005, digits):
			from kamra.localization import money_text
			frappe.throw(frappe._("The count by note adds up to {0}, not {1}.").format(
				money_text(doc.property, total), money_text(doc.property, counted_cash)))
	if counted_cash in (None, ""):
		frappe.throw(frappe._("Give the counted cash or the count by note."))
	totals = _recompute_session_totals(session)
	doc.reload()
	doc.cash_count = frappe.as_json(count) if count else None
	doc.counted_cash = float(counted_cash)
	doc.variance = float(counted_cash) - float(totals["expected_cash"])
	doc.status = "Closed"
	doc.closed_at = now_datetime()
	doc.closed_by = frappe.session.user
	doc.close_notes = (notes or "").strip()[:500] or None
	tol = float(get_setting(doc.property, "till_variance_tolerance") or 0)
	if tol > 0 and abs(doc.variance) > tol:
		# never block a cash count; flag it for a manager instead
		doc.variance_status = "Needs Review"
	doc.save(ignore_permissions=True)
	from kamra.localization import money_text
	log_row("till_closed", "Cashier Session", doc.name, doc.property,
	        f"{doc.terminal or doc.user}: counted {money_text(doc.property, doc.counted_cash)}, "
	        f"expected {money_text(doc.property, totals['expected_cash'])}, "
	        f"difference {money_text(doc.property, doc.variance)}"
	        + (f". Note: {doc.close_notes}" if doc.close_notes else ""))
	from kamra.webhooks import emit_session_closed
	emit_session_closed(doc)
	if doc.variance_status == "Needs Review":
		from kamra.approval_hook import handler, tell
		app = handler(doc.property, "cash_variance")
		if app:
			tell("approval.requested", app, doc.property, "cash_variance", doc.name, {
				"user": doc.user, "closed_by": doc.closed_by, "variance": float(doc.variance or 0),
				"business_date": str(doc.get("business_date") or "") or None})

	# Derive a Shift Handover row so ops history stays consistent.
	try:
		_sync_shift_handover(doc)
	except Exception:
		frappe.log_error(title="shift handover sync failed")

	return session_as_dict(doc.name)


def cash_count_rows(property: str, raw) -> list[dict]:
	"""A drawer count by note and coin as [{value, count, amount}], largest
	note first. Values must be the country pack's notes and coins (any
	positive value where the pack names none); counts whole and not negative."""
	if raw in (None, "", [], {}):
		return []
	if isinstance(raw, str):
		raw = frappe.parse_json(raw)
	pairs = raw.items() if isinstance(raw, dict) else (
		(r.get("value"), r.get("count")) for r in raw)
	from kamra.localization import cash_denominations, pack_for
	allowed = cash_denominations(pack_for(property))
	counts: dict[float, int] = {}
	for value, count in pairs:
		try:
			value, n = float(value), float(count or 0)
		except (TypeError, ValueError):
			frappe.throw(frappe._("Each note count needs a value and a number."))
		if value <= 0 or n < 0 or n != int(n):
			frappe.throw(frappe._("Count whole notes and coins of a positive value."))
		if allowed and value not in allowed:
			frappe.throw(frappe._("{0} is not a note or coin here. Count in: {1}.").format(
				f"{value:g}", ", ".join(f"{v:g}" for v in allowed)))
		counts[value] = counts.get(value, 0) + int(n)
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	return [{"value": v, "count": c, "amount": round(v * c, digits)}
	        for v, c in sorted(counts.items(), reverse=True) if c]


def _sync_shift_handover(sess) -> None:
	from frappe.utils import getdate
	shift_date = getdate(sess.business_date)
	# Map time-of-day roughly: Morning / Evening / Night by hour
	hour = (sess.closed_at or now_datetime()).hour
	slot = "Morning" if hour < 14 else ("Evening" if hour < 22 else "Night")
	# Prefer property-scoped uniqueness via filters if autoname collides
	existing = frappe.db.get_value(
		"Shift Handover",
		{"property": sess.property, "shift_date": shift_date, "shift": slot},
		"name",
	)
	from kamra.localization import amount_text
	payload = {
		"opening_cash": float(sess.opening_float or 0),
		"cash_collected": float(sess.system_cash or 0),
		"payouts": float(sess.paid_outs or 0) + float(sess.petty_cash or 0),
		"closing_cash": float(sess.counted_cash or 0),
		"status": "Closed",
		"handed_over_to": sess.user,
		"handover_notes": (
			f"Auto from cashier session {sess.name}; variance "
			f"{amount_text(sess.property, sess.variance)}"
			+ (f"; {sess.close_notes}" if sess.close_notes else "")
		)[:500],
	}
	if existing:
		doc = frappe.get_doc("Shift Handover", existing)
		doc.update(payload)
		doc.save(ignore_permissions=True)
	else:
		frappe.get_doc({
			"doctype": "Shift Handover",
			"property": sess.property,
			"shift": slot,
			"shift_date": shift_date,
			**payload,
		}).insert(ignore_permissions=True)


def _posted_with(key: str | None, property: str):
	"""The till entry this key already saved: the desk sends one key per entry,
	so pressing again after a lost reply is answered, not posted twice."""
	key = (key or "").strip()
	return key and frappe.db.get_value(
		"Cashier Transaction", {"idempotency_key": key, "property": property},
		["session", "reference"], as_dict=True)


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "operate_till")
def post_paid_out(property: str, amount: float, reason: str,
                  payee: str | None = None, pin: str | None = None,
                  idempotency_key: str | None = None):
	"""Cash leaving the drawer (vendor / guest paid-out)."""
	if float(amount) <= 0:
		frappe.throw("Amount must be positive.")
	if not (reason or "").strip():
		frappe.throw("A reason is required.")
	from kamra.authz import require_cashier_pin
	require_cashier_pin(property, pin)
	if done := _posted_with(idempotency_key, property):
		return session_as_dict(done.session)
	sess = require_open_session(property, till_only=True)
	record_cashier_txn(
		property, "Paid Out", "Cash", -abs(float(amount)),
		reference=(payee or "")[:80] or None,
		notes=reason.strip()[:200],
		session=sess,
		idempotency_key=idempotency_key,
	)
	from kamra.localization import money_text
	log_row("paid_out", *_till(sess), property,
	        f"{money_text(property, abs(float(amount)))} paid out" + (f" to {payee}" if payee else ""), reason)
	return session_as_dict(sess) if sess else {"ok": True}


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "operate_till")
def cash_drop(property: str, amount: float, location: str | None = None,
              pin: str | None = None, to_terminal: str | None = None,
              idempotency_key: str | None = None):
	"""Move cash from the till to a drop safe / general cashier.

	`to_terminal` names a Cash Office terminal: the drop is then a pending
	transfer the cash office confirms when the money arrives. Without it the
	drop is just recorded against `location`, as before."""
	if float(amount) <= 0:
		frappe.throw("Amount must be positive.")
	from kamra.authz import require_cashier_pin
	require_cashier_pin(property, pin)
	if done := _posted_with(idempotency_key, property):
		return session_as_dict(done.session)
	office = None
	if to_terminal:
		office = frappe.db.get_value("Cashier Terminal", to_terminal,
		                             ["name", "property", "kind", "terminal_name", "disabled"],
		                             as_dict=True)
		if not office or office.property != property or office.disabled:
			frappe.throw("That cash office is not available at this property.")
		if office.kind != "Cash Office":
			frappe.throw(f"{office.terminal_name} is not a cash office.")
	sess = require_open_session(property, till_only=True)
	where = office.terminal_name if office else (location or "safe")
	record_cashier_txn(
		property, "Drop", "Cash", -abs(float(amount)),
		reference=where[:80],
		notes=f"Cash drop to {where}",
		session=sess,
		idempotency_key=idempotency_key,
	)
	if office:
		frappe.get_doc({
			"doctype": "Cash Transfer", "property": property, "kind": "Drop",
			"status": "Pending", "amount": abs(float(amount)),
			"business_date": get_business_date(property),
			"from_session": sess,
			"from_terminal": frappe.db.get_value("Cashier Session", sess, "cashier_terminal") if sess else None,
			"to_terminal": office.name, "requested_by": frappe.session.user,
			"requested_at": now_datetime(),
		}).insert(ignore_permissions=True)
	from kamra.localization import money_text
	log_row("cash_drop", *_till(sess), property,
	        f"{money_text(property, abs(float(amount)))} dropped to {where}")
	return session_as_dict(sess) if sess else {"ok": True}


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "operate_till")
def post_petty_cash(property: str, amount: float, payee: str, category: str,
                    reason: str, pin: str | None = None,
                    idempotency_key: str | None = None):
	if float(amount) <= 0:
		frappe.throw("Amount must be positive.")
	if not (payee or "").strip() or not (reason or "").strip():
		frappe.throw("Payee and reason are required.")
	from kamra.authz import assert_property_access, require_cashier_pin
	assert_property_access(property)
	require_cashier_pin(property, pin)
	if done := _posted_with(idempotency_key, property):
		return {"voucher": done.reference, "session": session_as_dict(done.session)}
	sess = require_open_session(property, till_only=True)
	bd = get_business_date(property)
	voucher = frappe.get_doc({
		"doctype": "Petty Cash Voucher",
		"property": property,
		"session": sess,
		"voucher_date": bd,
		"payee": payee.strip()[:120],
		"category": category or "Miscellaneous",
		"amount": float(amount),
		"reason": reason.strip()[:500],
		"approver": frappe.session.user,
		"status": "Posted",
	})
	voucher.insert(ignore_permissions=True)
	record_cashier_txn(
		property, "Petty Cash", "Cash", -abs(float(amount)),
		reference=voucher.name,
		notes=f"{payee}: {reason.strip()[:120]}",
		session=sess,
		idempotency_key=idempotency_key,
	)
	from kamra.localization import money_text
	log_row("petty_cash", "Petty Cash Voucher", voucher.name, property,
	        f"{money_text(property, amount)} to {voucher.payee} ({voucher.category})", reason)
	return {"voucher": voucher.name, "session": session_as_dict(sess) if sess else None}


@frappe.whitelist()
@require_perm("Cashier Session", "view_tills")
def petty_cash_report(property: str, limit: int = 50):
	"""Vouchers and totals for one property only — never mixed across hotels."""
	from kamra.authz import assert_property_access
	assert_property_access(property)
	from frappe.utils import getdate, get_first_day
	bd = get_business_date(property)
	today = getdate(bd)
	month_start = get_first_day(today)
	prop_name = frappe.db.get_value("Property", property, "property_name") or property
	imprest = float(frappe.db.get_value("Property", property, "petty_cash_float") or 0)
	vouchers = frappe.get_all(
		"Petty Cash Voucher",
		filters={"property": property, "status": "Posted"},
		fields=["name", "voucher_date", "payee", "category", "amount",
		        "reason", "status", "session"],
		order_by="voucher_date desc, creation desc",
		limit_page_length=int(limit or 50),
	)
	agg = frappe.db.sql(
		"""
		SELECT
			COALESCE(SUM(CASE WHEN voucher_date = %(today)s THEN amount ELSE 0 END), 0) AS today,
			COALESCE(SUM(CASE WHEN voucher_date >= %(month_start)s THEN amount ELSE 0 END), 0) AS month,
			COALESCE(SUM(amount), 0) AS all_time,
			COUNT(*) AS voucher_count
		FROM `tabPetty Cash Voucher`
		WHERE property = %(property)s AND status = 'Posted'
		""",
		{"property": property, "today": today, "month_start": month_start},
		as_dict=True,
	)[0]
	return {
		"property": property,
		"property_name": prop_name,
		"imprest": imprest,
		"business_date": str(bd),
		"spent_today": float(agg.today or 0),
		"spent_month": float(agg.month or 0),
		"spent_all_time": float(agg.all_time or 0),
		"voucher_count": int(agg.voucher_count or 0),
		"vouchers": vouchers,
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "set_float")
def set_petty_cash_float(property: str, amount: float):
	"""Set this property's standing petty-cash imprest (per hotel, not shared)."""
	from kamra.authz import assert_property_access
	assert_property_access(property)
	if float(amount) < 0:
		frappe.throw("Imprest cannot be negative.")
	if not frappe.db.exists("Property", property):
		frappe.throw(f"Unknown property: {property}")
	was = frappe.db.get_value("Property", property, "petty_cash_float")
	frappe.db.set_value("Property", property, "petty_cash_float", float(amount))
	from kamra.localization import money_text
	log_row("petty_cash_float", "Property", property, property,
	        f"Petty cash float {money_text(property, was)} → {money_text(property, amount)}")
	return {"property": property, "imprest": float(amount)}


@frappe.whitelist()
@require_perm("Cashier Session", "view_tills")
def list_sessions(property: str, business_date: str | None = None,
                  status: str | None = None, to_date: str | None = None,
                  limit: int = 100):
	"""Till sessions, newest first: one business date, or business_date..
	to_date, optionally only Open or Closed ones (at most `limit`, 500 top).
	Each row: name, cashier, cashier_id, user, business_date, status,
	terminal, cashier_terminal, outlet, opening_float, system_cash,
	system_card, system_upi, system_other, paid_outs, drops, petty_cash,
	expected_cash, counted_cash, variance, variance_status,
	variance_approved_by, opened_at, closed_at, closed_by. Read
	session_report for one session's transactions and count."""
	filters: dict[str, Any] = {"property": property}
	if business_date:
		filters["business_date"] = ("between", [business_date,
		                                        _range_end(business_date, to_date)])
	if status:
		filters["status"] = status
	rows = frappe.get_all(
		"Cashier Session",
		filters=filters,
		fields=["name", "cashier", "user", "business_date", "status",
		        "terminal", "cashier_terminal", "outlet", "opening_float",
		        "system_cash", "system_card", "system_upi", "system_other",
		        "paid_outs", "drops", "petty_cash", "expected_cash",
		        "counted_cash", "variance", "variance_status",
		        "variance_approved_by", "opened_at", "closed_at", "closed_by"],
		order_by="opened_at desc",
		limit_page_length=max(1, min(int(limit or 100), 500)),
	)
	for r in rows:
		r["cashier_id"] = frappe.db.get_value("Cashier", r.cashier, "cashier_id")
	return {"sessions": rows, "business_date": get_business_date(property)}


@frappe.whitelist()
@require_perm("Cashier Session", "view_tills")
def session_report(session: str):
	"""One till session for a reconciliation: the session and its totals,
	system vs counted per method, the note-by-note count, every receipt
	and paid-out in time order, the cashier and the supervisor.

	Returns every Cashier Session field (name, property, business_date,
	status, terminal, cashier_terminal, outlet, opening_float, system_cash,
	system_card, system_upi, system_other, paid_outs, drops, petty_cash,
	expected_cash, counted_cash, variance, variance_status, opened_at,
	closed_at, close_notes, user, closed_by, variance_approved_by) plus:

	- `totals`: cash, card, upi, other, foreign_cash, paid_outs, drops,
	  petty_cash, opening_float, expected_cash, recomputed from transactions
	- `by_method`: one row per payment mode, Cash first: mode, receipts,
	  refunds, net, system, counted, variance. Only Cash is counted: its
	  system is the expected drawer (float + cash - paid outs - drops -
	  petty cash); other modes have counted and variance null
	- `cash_count`: [{value, count, amount}], largest note first; empty when
	  the drawer was counted as one total
	- `denominations`: the country pack's notes and coins
	- `receipts`: Payment, Refund and Exchange transactions, oldest first
	- `paid_outs`: Paid Out, Drop and Petty Cash transactions, oldest first
	- each transaction: name, kind, mode, amount (refunds and paid outs
	  negative), business_date, folio, pos_order, outlet, reference, notes,
	  posted_by, posted_at, guest_name, reservation
	- `transactions`: the newest 200, as the till screen shows them
	- `cashier_id`, and `cashier_user`, `closed_by_user`, `supervisor` as
	  {user, full_name} or null (supervisor: who approved a variance)"""
	d = _session_view(session)
	txns = frappe.get_all(
		"Cashier Transaction", filters={"session": session},
		fields=["name", "kind", "mode", "amount", "business_date", "folio",
		        "pos_order", "outlet", "reference", "notes", "posted_by",
		        "posted_at"],
		order_by="posted_at asc, creation asc")
	folios = {t.folio for t in txns if t.folio}
	guests = {f.name: f for f in frappe.get_all(
		"Folio", filters={"name": ("in", list(folios))},
		fields=["name", "guest_name", "reservation", "invoice_number"])} if folios else {}
	for t in txns:
		f = guests.get(t.folio)
		t["guest_name"] = f.guest_name if f else None
		t["reservation"] = f.reservation if f else None
	receipts = [t for t in txns if t.kind in ("Payment", "Refund", "Exchange")]
	methods: dict[str, dict] = {}
	for t in receipts:
		m = methods.setdefault(t.mode or "Other", {
			"mode": t.mode or "Other", "receipts": 0.0, "refunds": 0.0, "net": 0.0})
		amt = float(t.amount or 0)
		m["receipts" if amt >= 0 else "refunds"] += abs(amt)
		m["net"] += amt
	closed = d.get("status") == "Closed"
	cash = methods.setdefault("Cash", {"mode": "Cash", "receipts": 0.0,
	                                   "refunds": 0.0, "net": 0.0})
	from kamra.ledger import calc_digits
	digits = calc_digits(d["property"])
	for m in methods.values():
		for k in ("receipts", "refunds", "net"):
			m[k] = round(m[k], digits)
		# only the cash drawer is counted; other methods are as the system has them
		m["system"] = m["net"]
		m["counted"] = m["variance"] = None
	cash["system"] = round(float(d["totals"]["expected_cash"]), digits)
	if closed:
		cash["counted"] = float(d.get("counted_cash") or 0)
		cash["variance"] = round(cash["counted"] - cash["system"], digits)

	def person(user):
		return {"user": user, "full_name": frappe.db.get_value(
			"User", user, "full_name") or user} if user else None

	d.update({
		"by_method": sorted(methods.values(), key=lambda m: m["mode"] != "Cash"),
		"cash_count": frappe.parse_json(d.get("cash_count")) if d.get("cash_count") else [],
		"receipts": receipts,
		"paid_outs": [t for t in txns if t.kind in ("Paid Out", "Drop", "Petty Cash")],
		"cashier_user": person(d.get("user")),
		"closed_by_user": person(d.get("closed_by")),
		"supervisor": person(d.get("variance_approved_by")),
	})
	return d


# Collections: what the hotel believes came into its account, read from where
# each kind of money is recorded, whether or not a till was open. Every
# branch gives (source, mode, card_network, at_till, txns, total).
#
# Counted: folio payments in every mode (advances, deposits, settlements),
# refunds and voids netted (negative rows); money taken at a till that is not
# on a folio (POS bills, desk receipts); POS bills and refunds taken with no
# till; banquet receipts (refunds negative); city ledger (company) payments,
# reversals netted; recreation desk receipts (memberships, paid visits) taken
# with no till, dated by the calendar day they were taken (no business date
# on those records; a till row, when there is one, carries it instead).
# Not counted, so nothing is counted twice: a folio moved to the city ledger
# (Company Credit; the company's payment counts when it comes), a banquet
# receipt carried onto the function's bill (counted from the receipt), an
# opening deposit brought over at go-live, currency exchange at the till, and
# transfers between ledgers or folios (advance applied, charge transfers and
# routing), which write ledger legs and never a payment row.
_COLLECTIONS_SQL = """
SELECT 'folio' AS source, fp.mode, NULLIF(fp.card_network, '') AS card_network,
       EXISTS(SELECT 1 FROM `tabFolio Ledger Entry` fle
              WHERE fle.source_doctype = 'Folio Payment' AND fle.source_name = fp.name
                AND IFNULL(fle.session, '') != '') AS at_till,
       1 AS txns, fp.amount AS total
FROM `tabFolio Payment` fp
JOIN `tabFolio` f ON f.name = fp.parent AND fp.parenttype = 'Folio'
WHERE f.property = %(property)s AND fp.posting_date BETWEEN %(date)s AND %(to)s
  AND IFNULL(fp.mode, '') != 'Company Credit'
  AND IFNULL(fp.idempotency_key, '') NOT LIKE 'banquet:%%'
  AND IFNULL(fp.reference, '') NOT LIKE 'opening-deposit:%%'
UNION ALL
SELECT 'till', ct.mode, NULLIF(ct.card_network, ''), 1, 1, ct.amount
FROM `tabCashier Transaction` ct
WHERE ct.property = %(property)s AND ct.business_date BETWEEN %(date)s AND %(to)s
  AND ct.kind IN ('Payment', 'Refund') AND IFNULL(ct.folio, '') = ''
UNION ALL
SELECT 'pos', po.payment_mode, NULLIF(po.card_network, ''), 0, 1, po.paid_amount
FROM `tabPOS Order` po
WHERE po.property = %(property)s AND po.business_date BETWEEN %(date)s AND %(to)s
  AND po.paid = 1 AND IFNULL(po.posted_to_folio, 0) = 0 AND IFNULL(po.nc, 0) = 0
  AND NOT EXISTS (SELECT 1 FROM `tabCashier Transaction` ct
                  WHERE ct.pos_order = po.name AND ct.kind = 'Payment')
UNION ALL
SELECT 'pos', pr.mode, NULLIF(pr.card_network, ''), 0, 1, -pr.amount
FROM `tabPOS Refund` pr
WHERE pr.property = %(property)s AND pr.business_date BETWEEN %(date)s AND %(to)s
  AND IFNULL(pr.cashier_session, '') = ''
UNION ALL
SELECT 'banquet', br.mode, NULL, 0, 1,
       CASE WHEN br.kind = 'Refund' THEN -br.amount ELSE br.amount END
FROM `tabBanquet Receipt` br
JOIN `tabVenue Booking` vb ON vb.name = br.parent AND br.parenttype = 'Venue Booking'
WHERE vb.property = %(property)s AND br.receipt_date BETWEEN %(date)s AND %(to)s
UNION ALL
SELECT 'city_ledger', SUBSTRING_INDEX(COALESCE(orig.notes, cle.notes, ''), ' · ', 1),
       NULL, 0, 1, cle.credit - cle.debit
FROM `tabCity Ledger Entry` cle
LEFT JOIN `tabCity Ledger Entry` orig ON orig.name = cle.reverses
WHERE cle.property = %(property)s AND cle.posting_date BETWEEN %(date)s AND %(to)s
  AND cle.kind = 'Payment' AND IFNULL(cle.folio, '') = ''
UNION ALL
SELECT 'recreation', rm.payment_mode, NULL, 0, 1, rm.amount
FROM `tabRecreation Membership` rm
WHERE rm.property = %(property)s AND DATE(rm.creation) BETWEEN %(date)s AND %(to)s
  AND rm.paid = 1 AND IFNULL(rm.company, '') = '' AND rm.amount > 0
  AND NOT EXISTS (SELECT 1 FROM `tabCashier Transaction` ct
                  WHERE ct.property = rm.property AND ct.kind = 'Payment'
                    AND ct.reference = CONCAT('Membership ', rm.name))
UNION ALL
SELECT 'recreation', IFNULL(rv.paid_by, 'Cash'), NULL, 0, 1,
       rv.amount + IFNULL(rv.tax, 0) + IFNULL(rv.rounding, 0)
FROM `tabRecreation Visit` rv
WHERE rv.property = %(property)s AND DATE(rv.started_at) BETWEEN %(date)s AND %(to)s
  AND rv.payment_mode = 'Cash' AND rv.amount > 0
  AND NOT EXISTS (SELECT 1 FROM `tabCashier Transaction` ct
                  WHERE ct.property = rv.property AND ct.kind = 'Payment'
                    AND ct.reference = CONCAT('Recreation ', rv.name))
"""

COLLECTION_SOURCES = ("folio", "till", "pos", "banquet", "city_ledger", "recreation")


def collections(property: str, date, to) -> dict[str, Any]:
	"""Money in for a business date range, by mode, by source, and taken at
	a till against not at a till. See _COLLECTIONS_SQL for what counts."""
	rows = frappe.db.sql(_COLLECTIONS_SQL,
	                     {"property": property, "date": date, "to": to}, as_dict=True)
	by_mode: dict[str, dict] = {}
	networks: dict[str, dict] = {}
	by_source = dict.fromkeys(COLLECTION_SOURCES, 0.0)
	at_till = not_at_till = 0.0
	for r in rows:
		m = r.mode or "Other"
		amt = float(r.total or 0)
		slot = by_mode.setdefault(m, {"mode": m, "txns": 0, "total": 0.0,
		                              "at_till": 0.0, "not_at_till": 0.0})
		slot["txns"] += int(r.txns or 0)
		slot["total"] += amt
		slot["at_till" if r.at_till else "not_at_till"] += amt
		by_source[r.source] += amt
		if r.at_till:
			at_till += amt
		else:
			not_at_till += amt
		if m == "Card":
			n = r.card_network or "Not recorded"
			net = networks.setdefault(n, {"network": n, "txns": 0, "total": 0.0})
			net["txns"] += int(r.txns or 0)
			net["total"] += amt
	modes = sorted(by_mode.values(), key=lambda x: -x["total"])
	return {
		"modes": modes,
		"grand_total": float(sum(m["total"] for m in modes)),
		"card_networks": sorted(networks.values(), key=lambda x: -x["total"]),
		"at_till": at_till,
		"not_at_till": not_at_till,
		"by_source": by_source,
	}


@frappe.whitelist()
@require_perm("Cashier Session", "view_cash_summary")
def cash_summary_v2(property: str, date: str | None = None,
                    to_date: str | None = None):
	"""Collections for a business date, or date..to_date: every receipt,
	whether or not a till was open (collections()). `at_till` and
	`not_at_till` split the total so the till reconciliation stays visible;
	each mode carries the same split."""
	date = date or get_business_date(property)
	to = _range_end(date, to_date)
	return {"date": date, **collections(property, date, to), "source": "collections"}


@frappe.whitelist()
@require_perm("Cashier Session", "view_tills")
def shift_report(property: str, business_date: str | None = None,
                 to_date: str | None = None):
	"""Per-cashier totals for a business date, or business_date..to_date."""
	date = business_date or get_business_date(property)
	to = _range_end(date, to_date)
	sessions = frappe.get_all(
		"Cashier Session",
		filters={"property": property, "business_date": ("between", [date, to])},
		fields=["name", "cashier", "user", "status", "opening_float",
		        "system_cash", "system_card", "system_upi", "system_other",
		        "paid_outs", "drops", "petty_cash", "expected_cash",
		        "counted_cash", "variance", "opened_at", "closed_at"],
		order_by="opened_at asc",
	)
	for s in sessions:
		s["cashier_id"] = frappe.db.get_value("Cashier", s.cashier, "cashier_id")
	journal = frappe.db.sql(
		"""
		SELECT ct.kind, ct.mode, COUNT(*) AS txns,
		       COALESCE(SUM(ct.amount), 0) AS total
		FROM `tabCashier Transaction` ct
		WHERE ct.property = %(property)s AND ct.business_date BETWEEN %(date)s AND %(to)s
		GROUP BY ct.kind, ct.mode
		ORDER BY ct.kind, ct.mode
		""",
		{"property": property, "date": date, "to": to}, as_dict=True,
	)
	return {"business_date": date, "to_date": to, "sessions": sessions,
	        "journal": journal}


# --- terminals: many tills, one place to see them ------------------------------

TERMINAL_EDITORS = ("Finance", "Hotel Admin")
TERMINAL_KINDS = ("Front Desk", "Restaurant", "Bar", "Spa", "Cash Office", "Other")


def _terminal_row(t: dict) -> dict:
	sess = frappe.db.get_value(
		"Cashier Session", {"cashier_terminal": t["name"], "status": "Open"},
		["name", "user", "opened_at", "expected_cash", "opening_float"], as_dict=True)
	t["open_session"] = sess
	return t


@frappe.whitelist()
@require_perm("Cashier Session", "view_tills")
def terminals(property: str, include_disabled: int = 0):
	"""A property's configured tills. Sessions opened without a terminal are
	the Default till and are not listed here."""
	filters: dict[str, Any] = {"property": property}
	if not int(include_disabled or 0):
		filters["disabled"] = 0
	rows = frappe.get_all(
		"Cashier Terminal", filters=filters,
		fields=["name", "terminal_name", "kind", "outlet", "bill_printer",
		        "default_float", "disabled"],
		order_by="terminal_name")
	return [_terminal_row(r) for r in rows]


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "manage_cash_office")
def save_terminal(property: str, terminal_name: str, kind: str = "Front Desk",
                  outlet: str | None = None, bill_printer: str | None = None,
                  default_float: float = 0, disabled: int = 0,
                  name: str | None = None):
	"""Add or change a till."""
	from kamra.authz import assert_property_access
	assert_property_access(property)
	terminal_name = (terminal_name or "").strip()
	if not terminal_name:
		frappe.throw("Give the till a name.")
	if kind not in TERMINAL_KINDS:
		frappe.throw("Unknown kind of till.")
	if outlet and frappe.db.get_value("POS Outlet", outlet, "property") != property:
		frappe.throw("That outlet is not at this property.")
	if bill_printer:
		bp = frappe.db.get_value("Kitchen Printer", bill_printer,
		                         ["property", "prints_bills"], as_dict=True)
		if not bp or bp.property != property:
			frappe.throw("That printer is not at this property.")
		if not bp.prints_bills:
			frappe.throw("That printer is set to print KOTs only. Turn on "
			             "'Prints Bills' on it first.")
	taken = frappe.db.get_value("Cashier Terminal",
	                            {"property": property, "terminal_name": terminal_name})
	if taken and taken != name:
		frappe.throw(f"There's already a till called {terminal_name}.")
	fields = {"terminal_name": terminal_name, "kind": kind, "outlet": outlet or None,
	          "bill_printer": bill_printer or None,
	          "default_float": float(default_float or 0), "disabled": 1 if int(disabled or 0) else 0}
	if name:
		doc = frappe.get_doc("Cashier Terminal", name)
		if doc.property != property:
			frappe.throw("That till is not at this property.")
		if fields["disabled"] and frappe.db.exists(
				"Cashier Session", {"cashier_terminal": name, "status": "Open"}):
			frappe.throw("Close the open session on this till before switching it off.")
		doc.update(fields)
		doc.save(ignore_permissions=True)
	else:
		doc = frappe.get_doc(dict(fields, doctype="Cashier Terminal",
		                          property=property)).insert(ignore_permissions=True)
	return {"ok": True, "name": doc.name}


# Under half of the smallest unit any currency keeps: float noise only.
_MONEY_TOLERANCE = 0.0004


def _lock_cash_office(terminal: str) -> None:
	"""One deposit at a time for this safe.

	The balance is a sum of transfers, not a column, so two requests can
	both read it and both insert. Locking the cash-office row makes the
	second wait until the first commits. The balance has to be read again
	after this returns: under REPEATABLE READ a plain SELECT still shows
	the snapshot from before the wait.
	"""
	if terminal:
		frappe.db.get_value("Cashier Terminal", terminal, "name", for_update=True)


def _sum_amount(query: str, terminal: str) -> float:
	return float(frappe.db.sql(query, terminal)[0][0] or 0)


def _locked_sum(query: str, terminal: str) -> float:
	"""Locking read of the rows behind the balance.

	A consistent read taken after `_lock_cash_office` can still be the
	snapshot from earlier in the request, and would miss the deposit that
	committed while this one waited. FOR UPDATE reads the latest committed
	rows.
	"""
	return float(sum(float(row[0] or 0) for row in frappe.db.sql(query, terminal)))


def _safe_balance(terminal: str, *, for_update: bool = False) -> dict[str, float]:
	if for_update:
		got = _locked_sum(
			"""SELECT amount FROM `tabCash Transfer`
			   WHERE to_terminal = %s AND kind = 'Drop' AND status = 'Received'
			   FOR UPDATE""",
			terminal)
		banked = _locked_sum(
			"""SELECT amount FROM `tabCash Transfer`
			   WHERE from_terminal = %s AND kind = 'Bank Deposit' AND status = 'Received'
			   FOR UPDATE""",
			terminal)
	else:
		got = _sum_amount(
			"""SELECT COALESCE(SUM(amount), 0) FROM `tabCash Transfer`
			   WHERE to_terminal = %s AND kind = 'Drop' AND status = 'Received'""",
			terminal)
		banked = _sum_amount(
			"""SELECT COALESCE(SUM(amount), 0) FROM `tabCash Transfer`
			   WHERE from_terminal = %s AND kind = 'Bank Deposit' AND status = 'Received'""",
			terminal)
	pending = _sum_amount(
		"""SELECT COALESCE(SUM(amount), 0) FROM `tabCash Transfer`
		   WHERE to_terminal = %s AND kind = 'Drop' AND status = 'Pending'""",
		terminal)
	return {"received": got, "banked": banked,
	        "in_transit": pending, "balance": got - banked}


def _counted_safe_effect(row) -> tuple[str | None, float]:
	"""(cash office, signed effect on its balance). Positive puts cash in.

	Mirrors `_safe_balance`: only a received drop into the office and a
	received bank deposit out of it count. Anything else is not in the safe.
	"""
	if not row:
		return None, 0.0
	kind, status = row.get("kind"), row.get("status")
	amount = float(row.get("amount") or 0)
	if kind == "Drop" and status == "Received" and row.get("to_terminal"):
		return row.get("to_terminal"), amount
	if kind == "Bank Deposit" and status == "Received" and row.get("from_terminal"):
		return row.get("from_terminal"), -amount
	return None, 0.0


def assert_transfer_keeps_safe_solvent(doc) -> None:
	"""A save may not take a safe balance below zero.

	`bank_deposit` checks before it inserts. This is the same rule on the
	document, so a Desk save cannot go around it. A save that does not
	reduce the safe (cash arriving, a smaller deposit) is allowed, including
	when the safe is already short, so the office can still receive the
	drop that repairs it.
	"""
	new_terminal, new_effect = _counted_safe_effect(doc)
	if doc.flags.in_insert or doc.is_new():
		old_terminal, old_effect = None, 0.0
	else:
		# check_if_latest loads this before validate. Fall back to the row
		# when validate runs outside save, so a note edit is not treated as
		# a brand-new withdrawal of the whole amount.
		prev = doc.get_doc_before_save()
		if prev is None and doc.name and frappe.db.exists("Cash Transfer", doc.name):
			prev = frappe.db.get_value(
				"Cash Transfer", doc.name,
				["kind", "status", "amount", "from_terminal", "to_terminal"],
				as_dict=True)
		old_terminal, old_effect = _counted_safe_effect(prev)
	for terminal in sorted({t for t in (new_terminal, old_terminal) if t}):
		effect = new_effect if terminal == new_terminal else 0.0
		saved = old_effect if terminal == old_terminal else 0.0
		# Not a reduction: nothing to refuse.
		if effect >= saved - _MONEY_TOLERANCE:
			continue
		_lock_cash_office(terminal)
		current = _safe_balance(terminal, for_update=True)["balance"]
		resulting = current - saved + effect
		if resulting < -_MONEY_TOLERANCE:
			frappe.throw("That is more than the safe holds.")


@frappe.whitelist()
@require_perm("Cashier Session", "view_tills")
def tills_board(property: str):
	"""Every till right now: who holds it, what should be in it, what is on
	its way to the cash office. The Default till (sessions opened without a
	terminal, i.e. everything from before terminals) is its own row."""
	bd = get_business_date(property)
	open_rows = frappe.get_all(
		"Cashier Session",
		filters={"property": property, "status": "Open"},
		fields=["name", "user", "cashier", "cashier_terminal", "terminal", "outlet",
		        "opened_at", "opening_float", "expected_cash", "business_date"],
		order_by="opened_at asc")
	by_term: dict[str | None, list] = {}
	for r in open_rows:
		r["cashier_id"] = frappe.db.get_value("Cashier", r.cashier, "cashier_id")
		by_term.setdefault(r.cashier_terminal or None, []).append(r)
	board = []
	for t in frappe.get_all("Cashier Terminal", filters={"property": property, "disabled": 0},
	                        fields=["name", "terminal_name", "kind", "outlet", "bill_printer"],
	                        order_by="terminal_name"):
		row = dict(t, sessions=by_term.get(t.name, []), is_default=False)
		if t.kind == "Cash Office":
			row["safe"] = _safe_balance(t.name)
		board.append(row)
	board.insert(0, {"name": None, "terminal_name": "Default", "kind": "Front Desk",
	                 "outlet": None, "bill_printer": None, "is_default": True,
	                 "sessions": by_term.get(None, [])})
	pending = frappe.get_all(
		"Cash Transfer", filters={"property": property, "status": "Pending"},
		fields=["name", "kind", "amount", "from_session", "from_terminal", "to_terminal",
		        "requested_by", "requested_at"], order_by="requested_at asc")
	review = frappe.get_all(
		"Cashier Session",
		filters={"property": property, "variance_status": "Needs Review"},
		fields=["name", "user", "cashier_terminal", "business_date", "variance", "closed_at"],
		order_by="closed_at desc", limit_page_length=20)
	return {"business_date": str(bd), "tills": board, "pending_transfers": pending,
	        "variance_review": review}


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "operate_till")
def receive_transfer(transfer: str, pin: str | None = None):
	"""The cash office confirms a drop arrived."""
	t = frappe.get_doc("Cash Transfer", transfer)
	from kamra.authz import assert_property_access, require_cashier_pin
	assert_property_access(t.property)
	if t.kind != "Drop" or t.status != "Pending":
		frappe.throw("This transfer is not waiting to be received.")
	require_cashier_pin(t.property, pin)
	if t.requested_by == frappe.session.user and not (
			set(frappe.get_roles()) & {"Hotel Admin", "System Manager", "Finance"}):
		frappe.throw("Someone other than the person who dropped the cash must receive it.")
	t.status = "Received"
	t.received_by = frappe.session.user
	t.received_at = now_datetime()
	t.save(ignore_permissions=True)
	from kamra.localization import money_text
	log_row("cash_received", "Cash Transfer", t.name, t.property,
	        f"{money_text(t.property, t.amount)} from {t.requested_by} received in {frappe.db.get_value('Cashier Terminal', t.to_terminal, 'terminal_name') or 'the safe'}")
	return {"ok": True, "safe": _safe_balance(t.to_terminal)}


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "manage_cash_office")
def bank_deposit(cash_office: str, amount: float, notes: str | None = None,
                 pin: str | None = None, idempotency_key: str | None = None):
	"""Cash leaves the safe for the bank. A retry with the same
	idempotency_key returns the first deposit instead of banking it twice."""
	office = frappe.db.get_value("Cashier Terminal", cash_office,
	                             ["name", "property", "kind"], as_dict=True)
	if not office or office.kind != "Cash Office":
		frappe.throw("That is not a cash office.")
	from kamra.authz import assert_property_access, require_cashier_pin
	assert_property_access(office.property)
	require_cashier_pin(office.property, pin)
	amt = float(amount)
	if amt <= 0:
		frappe.throw("Amount must be positive.")
	# Serialise on the safe, then read the balance the lock waited for.
	_lock_cash_office(office.name)
	key = (idempotency_key or "").strip() or None
	# a second press waits on that lock too, so it reads past its own snapshot
	done = key and frappe.db.get_value(
		"Cash Transfer", {"idempotency_key": key},
		["name", "from_terminal", "amount"], as_dict=True, for_update=True)
	if done:
		if done.from_terminal != office.name or abs(float(done.amount) - amt) > _MONEY_TOLERANCE:
			frappe.throw("This idempotency_key was already used for another deposit.")
		return {"ok": True, "idempotent_replay": 1, "transfer": done.name,
		        "safe": _safe_balance(office.name, for_update=True)}
	if amt > _safe_balance(office.name, for_update=True)["balance"] + _MONEY_TOLERANCE:
		frappe.throw("That is more than the safe holds.")
	now = now_datetime()
	doc = frappe.get_doc({
		"doctype": "Cash Transfer", "property": office.property, "kind": "Bank Deposit",
		"status": "Received", "amount": amt, "business_date": get_business_date(office.property),
		"from_terminal": office.name, "requested_by": frappe.session.user, "requested_at": now,
		"received_by": frappe.session.user, "received_at": now,
		"notes": (notes or "")[:500] or None,
		"idempotency_key": key,
	}).insert(ignore_permissions=True)
	from kamra.localization import money_text
	log_row("bank_deposit", "Cash Transfer", doc.name, office.property,
	        f"{money_text(office.property, amt)} taken to the bank" + (f". Note: {doc.notes}" if doc.notes else ""))
	return {"ok": True, "transfer": doc.name, "safe": _safe_balance(office.name)}


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "manage_cash_office")
def approve_variance(session: str, note: str | None = None):
	"""A manager signs off a till that closed over or short."""
	doc = frappe.get_doc("Cashier Session", session)
	from kamra.authz import assert_property_access
	assert_property_access(doc.property)
	if doc.variance_status != "Needs Review":
		frappe.throw("This till has nothing waiting for review.")
	from kamra.approval_hook import handler, is_app, refuse, tell
	app = handler(doc.property, "cash_variance")
	if app and not is_app(app):
		refuse(app)
	if not app and doc.user == frappe.session.user and "Hotel Admin" not in frappe.get_roles() \
	   and frappe.session.user != "Administrator":
		frappe.throw("Someone other than the cashier has to approve the variance.")
	doc.variance_status = "Approved"
	doc.variance_approved_by = frappe.session.user
	if note:
		doc.close_notes = ((doc.close_notes or "") + f" | Review: {note.strip()}")[:500]
	doc.save(ignore_permissions=True)
	from kamra.localization import money_text
	log_row("till_difference_approved", "Cashier Session", doc.name, doc.property,
	        f"{doc.terminal or doc.user}: difference {money_text(doc.property, doc.variance)} approved"
	        + (f". Note: {note.strip()}" if (note or "").strip() else ""))
	if app:
		tell("approval.decided", app, doc.property, "cash_variance", doc.name,
		     {"status": "Approved", "decided_by": app.user, "decision_note": note or None})
	return {"ok": True}
