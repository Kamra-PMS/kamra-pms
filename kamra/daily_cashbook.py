"""Daily receipts (Item 3) and daily cashbook / closing summary (Item 8).

Single source of truth for real money received, refunds, security deposits,
cash outflows, and cash-drawer closing reconciliation per property business date.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
NONCASH_MODES = frozenset(("OTA Prepaid", "Company Credit"))
OUTFLOW_KINDS = frozenset(("Paid Out", "Petty Cash"))
TRANSFER_KINDS = frozenset(("Drop", "Exchange"))


def _dec(val: Any) -> Decimal:
	if val is None or val == "":
		return ZERO
	try:
		d = Decimal(str(val))
		if not d.is_finite():
			return ZERO
		return d.quantize(CENT, rounding=ROUND_HALF_UP)
	except (InvalidOperation, ValueError, TypeError):
		return ZERO


def _fmt(val: Decimal | None) -> float | None:
	if val is None:
		return None
	return float(val.quantize(CENT, rounding=ROUND_HALF_UP))


def _iso_dates(start_str: str, end_str: str) -> list[str]:
	s = date.fromisoformat(str(start_str)[:10])
	e = date.fromisoformat(str(end_str)[:10])
	if e < s:
		s, e = e, s
	out: list[str] = []
	cur = s
	while cur <= e:
		out.append(cur.isoformat())
		cur += timedelta(days=1)
	return out


def _dedup_receipt_sources(
	cashier_rows: list[dict[str, Any]],
	folio_payment_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
	"""Merge Cashier Transaction rows with legacy Folio Payment rows without double-counting.

	Cashier Transaction is the primary source whenever a payment went through a till
	or cashier log. Folio Payment rows are included ONLY if they have no matching
	Cashier Transaction (e.g. legacy rows created when cashier logging was off).
	"""
	merged: list[dict[str, Any]] = []
	seen_keys: dict[tuple[str, str, str, str], int] = {}

	for r in cashier_rows:
		kind = str(r.get("kind") or "Payment")
		mode = str(r.get("mode") or "Other")
		amt = _dec(r.get("amount"))
		bd = str(r.get("business_date") or "")[:10]
		folio = str(r.get("folio") or "")
		item = {
			"source": "cashier",
			"source_ref": str(r.get("name") or ""),
			"business_date": bd,
			"kind": kind,
			"payment_kind": str(r.get("payment_kind") or kind),
			"mode": mode,
			"amount": amt,
			"folio": folio or None,
			"reservation": r.get("reservation") or None,
			"pos_order": r.get("pos_order") or None,
			"outlet": r.get("outlet") or None,
			"reference": r.get("reference") or None,
			"payer_name": r.get("payer_name") or None,
			"description": r.get("description") or None,
			"posted_by": r.get("posted_by") or None,
			"posted_at": str(r.get("posted_at") or "") or None,
			"session": r.get("session") or None,
			"voided": bool(r.get("voided")),
		}
		merged.append(item)
		if folio and kind in ("Payment", "Refund", "Advance", "Security Deposit"):
			k = (folio, bd, mode, format(amt, ".2f"))
			seen_keys[k] = seen_keys.get(k, 0) + 1

	for fp in folio_payment_rows:
		if fp.get("voided"):
			continue
		folio = str(fp.get("folio") or fp.get("parent") or "")
		bd = str(fp.get("posting_date") or fp.get("business_date") or "")[:10]
		mode = str(fp.get("mode") or "Other")
		amt = _dec(fp.get("amount"))
		pkind = str(fp.get("kind") or ("Refund" if amt < ZERO else "Payment"))
		k = (folio, bd, mode, format(amt, ".2f"))
		if seen_keys.get(k, 0) > 0:
			seen_keys[k] -= 1
			continue
		merged.append({
			"source": "folio",
			"source_ref": str(fp.get("name") or ""),
			"business_date": bd,
			"kind": "Refund" if amt < ZERO or pkind == "Refund" else "Payment",
			"payment_kind": pkind,
			"mode": mode,
			"amount": amt,
			"folio": folio or None,
			"reservation": fp.get("reservation") or None,
			"pos_order": None,
			"outlet": None,
			"reference": fp.get("reference") or None,
			"payer_name": fp.get("payer_name") or None,
			"description": fp.get("description") or None,
			"posted_by": fp.get("posted_by") or None,
			"posted_at": str(fp.get("posted_at") or "") or None,
			"session": None,
			"voided": False,
		})

	return merged


def aggregate_daily_receipts(
	cashier_rows: list[dict[str, Any]],
	folio_payment_rows: list[dict[str, Any]],
	folio_info_map: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
	"""Aggregate daily receipts with strict accounting separation:
	- Operating receipts (Payment / Advance) by payment mode
	- Security Deposits separated from operating revenue receipts
	- Refunds separated from receipts
	- OTA Prepaid & Company Credit excluded from money received
	- Unpaid folio balances attached as bill context only (never added to receipts)
	"""
	folio_info_map = folio_info_map or {}
	rows = _dedup_receipt_sources(cashier_rows, folio_payment_rows)

	by_mode: dict[str, dict[str, Any]] = {}
	operating_items: list[dict[str, Any]] = []
	deposit_items: list[dict[str, Any]] = []
	refund_items: list[dict[str, Any]] = []
	excluded_noncash: list[dict[str, Any]] = []

	operating_total = ZERO
	deposit_total = ZERO
	refund_total = ZERO

	for r in rows:
		if r.get("voided"):
			continue
		kind = r["kind"]
		pkind = r["payment_kind"]
		mode = r["mode"]
		amt: Decimal = r["amount"]

		if kind in OUTFLOW_KINDS or kind in TRANSFER_KINDS:
			continue

		finfo = folio_info_map.get(r["folio"] or "", {})
		payer = r["payer_name"] or finfo.get("payer_name") or finfo.get("guest_name") or ""
		reservation = r["reservation"] or finfo.get("reservation")
		bill_total = _dec(finfo.get("grand_total")) if finfo else None
		bill_balance = _dec(finfo.get("balance")) if finfo else None

		entry = {
			"source": r["source"],
			"source_ref": r["source_ref"],
			"business_date": r["business_date"],
			"mode": mode,
			"kind": pkind,
			"amount": _fmt(amt),
			"payer_name": payer,
			"description": r["description"] or (
				f"POS {r['pos_order']}" if r["pos_order"] else (
					f"Folio {r['folio']}" if r["folio"] else pkind
				)
			),
			"folio": r["folio"],
			"reservation": reservation,
			"pos_order": r["pos_order"],
			"reference": r["reference"],
			"posted_by": r["posted_by"],
			"posted_at": r["posted_at"],
			"bill_total": _fmt(bill_total) if bill_total is not None else None,
			"bill_balance": _fmt(bill_balance) if bill_balance is not None else None,
		}

		if mode in NONCASH_MODES:
			excluded_noncash.append(entry)
			continue

		if pkind == "Security Deposit":
			deposit_total += amt
			deposit_items.append(entry)
			slot = by_mode.setdefault(mode, {
				"mode": mode, "receipts": ZERO, "security_deposits": ZERO,
				"refunds": ZERO, "net": ZERO, "count": 0,
			})
			slot["security_deposits"] += amt
			slot["net"] += amt
			slot["count"] += 1
			continue

		if kind == "Refund" or amt < ZERO:
			ref_abs = abs(amt)
			refund_total += ref_abs
			entry["amount"] = _fmt(-ref_abs)
			refund_items.append(entry)
			slot = by_mode.setdefault(mode, {
				"mode": mode, "receipts": ZERO, "security_deposits": ZERO,
				"refunds": ZERO, "net": ZERO, "count": 0,
			})
			slot["refunds"] += ref_abs
			slot["net"] -= ref_abs
			slot["count"] += 1
			continue

		operating_total += amt
		operating_items.append(entry)
		slot = by_mode.setdefault(mode, {
			"mode": mode, "receipts": ZERO, "security_deposits": ZERO,
			"refunds": ZERO, "net": ZERO, "count": 0,
		})
		slot["receipts"] += amt
		slot["net"] += amt
		slot["count"] += 1

	modes_out = []
	for m in sorted(by_mode.values(), key=lambda x: (-x["net"], x["mode"])):
		modes_out.append({
			"mode": m["mode"],
			"receipts": _fmt(m["receipts"]),
			"security_deposits": _fmt(m["security_deposits"]),
			"refunds": _fmt(m["refunds"]),
			"net": _fmt(m["net"]),
			"count": m["count"],
		})

	return {
		"summary": {
			"receipts_total": _fmt(operating_total),
			"security_deposits_total": _fmt(deposit_total),
			"refunds_total": _fmt(refund_total),
			"net_operating_receipts": _fmt(operating_total - refund_total),
			"total_money_in_net": _fmt(operating_total + deposit_total - refund_total),
			"excluded_noncash_total": _fmt(
				sum((_dec(x["amount"]) for x in excluded_noncash), ZERO)
			),
		},
		"by_mode": modes_out,
		"items": operating_items,
		"security_deposits": deposit_items,
		"refunds": refund_items,
		"excluded_noncash": excluded_noncash,
	}


def _drawer_summary(sessions: list[dict[str, Any]]) -> dict[str, Any]:
	"""Cash-only drawer reconciliation from existing Cashier Sessions.

	- Never mixes Card / Bank Transfer / UPI into cash drawer totals.
	- Never reports expected_cash as counted_cash for an Open session.
	- Returns None (not 0) when there is no session data.
	- Opening cash uses the earliest session's opening_float (never summed across shifts).
	"""
	if not sessions:
		return {
			"has_data": False,
			"opening_cash": None,
			"system_cash": None,
			"paid_outs": None,
			"drops": None,
			"petty_cash": None,
			"expected_cash": None,
			"counted_cash": None,
			"variance": None,
			"all_closed": False,
			"open_sessions": 0,
			"closed_sessions": 0,
			"sessions": [],
		}

	ordered = sorted(sessions, key=lambda s: str(s.get("opened_at") or s.get("name") or ""))
	opening_cash = _dec(ordered[0].get("opening_float"))

	system_cash = ZERO
	paid_outs = ZERO
	drops = ZERO
	petty_cash = ZERO
	expected_total = ZERO
	counted_total = ZERO
	all_closed = True
	open_count = 0
	closed_count = 0
	out_sessions: list[dict[str, Any]] = []

	for s in ordered:
		status = str(s.get("status") or "Open")
		is_closed = status == "Closed"
		op = _dec(s.get("opening_float"))
		sc = _dec(s.get("system_cash"))
		po = _dec(s.get("paid_outs"))
		dr = _dec(s.get("drops"))
		pc = _dec(s.get("petty_cash"))
		exp = _dec(s.get("expected_cash")) if s.get("expected_cash") is not None else (op + sc - po - dr - pc)

		system_cash += sc
		paid_outs += po
		drops += dr
		petty_cash += pc
		expected_total += exp

		if is_closed and s.get("counted_cash") is not None:
			closed_count += 1
			cnt = _dec(s.get("counted_cash"))
			var = cnt - exp
			counted_total += cnt
		else:
			all_closed = False
			if is_closed:
				closed_count += 1
			else:
				open_count += 1
			cnt = None
			var = None

		out_sessions.append({
			"name": s.get("name"),
			"cashier_id": s.get("cashier_id") or s.get("cashier"),
			"user": s.get("user"),
			"status": status,
			"business_date": str(s.get("business_date") or "")[:10],
			"opened_at": str(s.get("opened_at") or "") or None,
			"closed_at": str(s.get("closed_at") or "") or None,
			"opening_cash": _fmt(op),
			"expected_cash": _fmt(exp),
			"counted_cash": _fmt(cnt),
			"variance": _fmt(var),
		})

	return {
		"has_data": True,
		"opening_cash": _fmt(opening_cash),
		"system_cash": _fmt(system_cash),
		"paid_outs": _fmt(paid_outs),
		"drops": _fmt(drops),
		"petty_cash": _fmt(petty_cash),
		"expected_cash": _fmt(expected_total),
		"counted_cash": _fmt(counted_total) if all_closed else None,
		"variance": _fmt(counted_total - expected_total) if all_closed else None,
		"all_closed": all_closed,
		"open_sessions": open_count,
		"closed_sessions": closed_count,
		"sessions": out_sessions,
	}


def aggregate_cashbook_days(
	from_date: str,
	to_date: str,
	cashier_rows: list[dict[str, Any]],
	folio_payment_rows: list[dict[str, Any]],
	folio_info_map: dict[str, dict[str, Any]] | None = None,
	sessions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
	"""Build per-day cashbook + closing summary and period totals across from_date..to_date."""
	folio_info_map = folio_info_map or {}
	sessions = sessions or []
	dates = _iso_dates(from_date, to_date)

	c_by_day: dict[str, list[dict[str, Any]]] = {d: [] for d in dates}
	for r in cashier_rows:
		d = str(r.get("business_date") or "")[:10]
		if d in c_by_day:
			c_by_day[d].append(r)

	fp_by_day: dict[str, list[dict[str, Any]]] = {d: [] for d in dates}
	for r in folio_payment_rows:
		d = str(r.get("posting_date") or r.get("business_date") or "")[:10]
		if d in fp_by_day:
			fp_by_day[d].append(r)

	s_by_day: dict[str, list[dict[str, Any]]] = {d: [] for d in dates}
	for s in sessions:
		d = str(s.get("business_date") or "")[:10]
		if d in s_by_day:
			s_by_day[d].append(s)

	days_out: list[dict[str, Any]] = []
	p_receipts = ZERO
	p_deposits = ZERO
	p_refunds = ZERO
	p_paid_outs = ZERO
	p_petty_cash = ZERO
	p_drops = ZERO
	p_by_mode: dict[str, dict[str, Any]] = {}

	for d in dates:
		rec = aggregate_daily_receipts(c_by_day[d], fp_by_day[d], folio_info_map)
		rec_total = _dec(rec["summary"]["receipts_total"])
		dep_total = _dec(rec["summary"]["security_deposits_total"])
		ref_total = _dec(rec["summary"]["refunds_total"])

		day_outflows: list[dict[str, Any]] = []
		po_total = ZERO
		pc_total = ZERO
		dr_total = ZERO
		for r in c_by_day[d]:
			if r.get("voided"):
				continue
			k = str(r.get("kind") or "")
			amt = abs(_dec(r.get("amount")))
			if k == "Paid Out":
				po_total += amt
				day_outflows.append({
					"source_ref": str(r.get("name") or ""),
					"kind": k,
					"mode": str(r.get("mode") or "Cash"),
					"amount": _fmt(-amt),
					"reference": r.get("reference") or r.get("description") or k,
					"session": r.get("session"),
					"posted_by": r.get("posted_by"),
					"posted_at": str(r.get("posted_at") or "") or None,
				})
			elif k == "Petty Cash":
				pc_total += amt
				day_outflows.append({
					"source_ref": str(r.get("name") or ""),
					"kind": k,
					"mode": str(r.get("mode") or "Cash"),
					"amount": _fmt(-amt),
					"reference": r.get("reference") or r.get("description") or k,
					"session": r.get("session"),
					"posted_by": r.get("posted_by"),
					"posted_at": str(r.get("posted_at") or "") or None,
				})
			elif k == "Drop":
				dr_total += amt

		outflows_total = ref_total + po_total + pc_total
		inflows_total = rec_total + dep_total
		net_flow = inflows_total - outflows_total

		drawer = _drawer_summary(s_by_day[d])

		p_receipts += rec_total
		p_deposits += dep_total
		p_refunds += ref_total
		p_paid_outs += po_total
		p_petty_cash += pc_total
		p_drops += dr_total

		for m in rec["by_mode"]:
			slot = p_by_mode.setdefault(m["mode"], {
				"mode": m["mode"], "receipts": ZERO, "security_deposits": ZERO,
				"refunds": ZERO, "net": ZERO, "count": 0,
			})
			slot["receipts"] += _dec(m["receipts"])
			slot["security_deposits"] += _dec(m["security_deposits"])
			slot["refunds"] += _dec(m["refunds"])
			slot["net"] += _dec(m["net"])
			slot["count"] += int(m["count"])

		days_out.append({
			"business_date": d,
			"receipts_total": _fmt(rec_total),
			"security_deposits_total": _fmt(dep_total),
			"refunds_total": _fmt(ref_total),
			"paid_outs_total": _fmt(po_total),
			"petty_cash_total": _fmt(pc_total),
			"drops_total": _fmt(dr_total),
			"outflows_total": _fmt(outflows_total),
			"net_flow": _fmt(net_flow),
			"by_mode": rec["by_mode"],
			"receipts": rec["items"],
			"security_deposits": rec["security_deposits"],
			"refunds": rec["refunds"],
			"outflows": day_outflows,
			"excluded_noncash": rec["excluded_noncash"],
			"cash_drawer": drawer,
		})

	# Period cash drawer: opening cash is from the FIRST day that has session data
	# (never summed across days!); closing expected/counted is from the LAST day with data.
	days_with_drawer = [d["cash_drawer"] for d in days_out if d["cash_drawer"]["has_data"]]
	if days_with_drawer:
		first_drawer = days_with_drawer[0]
		last_drawer = days_with_drawer[-1]
		period_drawer = {
			"has_data": True,
			"opening_cash": first_drawer["opening_cash"],
			"closing_expected_cash": last_drawer["expected_cash"],
			"closing_counted_cash": last_drawer["counted_cash"] if last_drawer["all_closed"] else None,
			"closing_variance": last_drawer["variance"] if last_drawer["all_closed"] else None,
			"all_closed": all(x["all_closed"] for x in days_with_drawer),
			"open_sessions": sum(x["open_sessions"] for x in days_with_drawer),
			"closed_sessions": sum(x["closed_sessions"] for x in days_with_drawer),
		}
	else:
		period_drawer = {
			"has_data": False,
			"opening_cash": None,
			"closing_expected_cash": None,
			"closing_counted_cash": None,
			"closing_variance": None,
			"all_closed": False,
			"open_sessions": 0,
			"closed_sessions": 0,
		}

	p_outflows = p_refunds + p_paid_outs + p_petty_cash
	p_modes_out = [
		{
			"mode": m["mode"],
			"receipts": _fmt(m["receipts"]),
			"security_deposits": _fmt(m["security_deposits"]),
			"refunds": _fmt(m["refunds"]),
			"net": _fmt(m["net"]),
			"count": m["count"],
		}
		for m in sorted(p_by_mode.values(), key=lambda x: (-x["net"], x["mode"]))
	]

	return {
		"from_date": dates[0],
		"to_date": dates[-1],
		"days": days_out,
		"period_totals": {
			"receipts_total": _fmt(p_receipts),
			"security_deposits_total": _fmt(p_deposits),
			"refunds_total": _fmt(p_refunds),
			"paid_outs_total": _fmt(p_paid_outs),
			"petty_cash_total": _fmt(p_petty_cash),
			"drops_total": _fmt(p_drops),
			"outflows_total": _fmt(p_outflows),
			"net_flow": _fmt(p_receipts + p_deposits - p_outflows),
			"by_mode": p_modes_out,
			"cash_drawer": period_drawer,
		},
	}


def _fetch_sources(property: str, start: str, end: str):
	import frappe

	cashier_rows = frappe.get_all(
		"Cashier Transaction",
		filters={"property": property, "business_date": ("between", [start, end])},
		fields=[
			"name", "kind", "mode", "amount", "business_date", "folio",
			"pos_order", "outlet", "reference", "posted_by", "posted_at", "session",
		],
		order_by="business_date asc, posted_at asc, creation asc",
	)

	folio_payment_rows = frappe.db.sql(
		"""
		SELECT fp.name, fp.parent AS folio, fp.mode, fp.kind, fp.amount,
		       fp.posting_date, fp.reference, fp.owner AS posted_by, fp.creation AS posted_at,
		       f.reservation, f.guest_name AS payer_name
		FROM `tabFolio Payment` fp
		JOIN `tabFolio` f ON f.name = fp.parent
		WHERE f.property = %(property)s
		  AND fp.posting_date BETWEEN %(start)s AND %(end)s
		ORDER BY fp.posting_date ASC, fp.creation ASC
		""",
		{"property": property, "start": start, "end": end},
		as_dict=True,
	)

	# Enrich Cashier Transaction payment_kind from Folio Payment when linked by folio/date/amount
	fp_kind_lookup: dict[tuple[str, str, str, str], str] = {}
	for fp in folio_payment_rows:
		k = (str(fp.folio or ""), str(fp.posting_date or "")[:10], str(fp.mode or ""), format(_dec(fp.amount), ".2f"))
		if fp.kind:
			fp_kind_lookup.setdefault(k, str(fp.kind))

	for r in cashier_rows:
		if r.get("folio") and r.get("kind") == "Payment":
			k = (str(r.folio), str(r.business_date)[:10], str(r.mode or ""), format(_dec(r.amount), ".2f"))
			if k in fp_kind_lookup:
				r["payment_kind"] = fp_kind_lookup[k]

	folio_names = sorted({
		str(r.get("folio")) for r in [*cashier_rows, *folio_payment_rows] if r.get("folio")
	})
	folio_info_map: dict[str, dict[str, Any]] = {}
	if folio_names:
		for f in frappe.get_all(
			"Folio",
			filters={"name": ("in", folio_names), "property": property},
			fields=["name", "reservation", "guest_name", "bill_to_name", "grand_total", "balance", "folio_type"],
		):
			folio_info_map[f.name] = {
				"reservation": f.reservation,
				"guest_name": f.guest_name,
				"payer_name": f.get("bill_to_name") or f.guest_name or "",
				"grand_total": f.grand_total,
				"balance": f.balance,
				"folio_type": f.folio_type,
			}

	sessions = frappe.get_all(
		"Cashier Session",
		filters={"property": property, "business_date": ("between", [start, end])},
		fields=[
			"name", "cashier", "user", "status", "business_date", "opening_float",
			"system_cash", "system_card", "system_upi", "system_other",
			"paid_outs", "drops", "petty_cash", "expected_cash",
			"counted_cash", "variance", "opened_at", "closed_at",
		],
		order_by="business_date asc, opened_at asc",
	)
	if sessions:
		cashier_ids = {
			c.name: c.cashier_id
			for c in frappe.get_all(
				"Cashier",
				filters={"name": ("in", list({s.cashier for s in sessions if s.cashier}))},
				fields=["name", "cashier_id"],
			)
		}
		for s in sessions:
			s["cashier_id"] = cashier_ids.get(s.cashier) or s.cashier

	return cashier_rows, folio_payment_rows, folio_info_map, sessions


try:
	import frappe
	from kamra.authz import assert_property_access, require_perm
	from kamra.business_date import get_business_date

	@frappe.whitelist()
	@require_perm("Cashier Session", "view_cash_summary")
	def daily_receipts(property: str, business_date: str | None = None):
		"""Item 3: Daily receipts for a property and business date."""
		assert_property_access(property)
		prop_bd = str(get_business_date(property))
		target = str(business_date or prop_bd)[:10]
		cashier_rows, folio_payment_rows, folio_info_map, _ = _fetch_sources(property, target, target)
		data = aggregate_daily_receipts(cashier_rows, folio_payment_rows, folio_info_map)
		return {
			"property": property,
			"business_date": target,
			"property_business_date": prop_bd,
			**data,
		}

	@frappe.whitelist()
	@require_perm("Cashier Session", "view_cash_summary")
	def daily_cashbook(property: str, from_date: str | None = None, to_date: str | None = None):
		"""Item 8: Daily cashbook and closing summary, defaulting to property business date."""
		assert_property_access(property)
		prop_bd = str(get_business_date(property))
		start = str(from_date or prop_bd)[:10]
		end = str(to_date or start)[:10]
		cashier_rows, folio_payment_rows, folio_info_map, sessions = _fetch_sources(property, start, end)
		data = aggregate_cashbook_days(start, end, cashier_rows, folio_payment_rows, folio_info_map, sessions)
		return {
			"property": property,
			"property_business_date": prop_bd,
			**data,
		}
except ImportError:
	# Allow pure-Python unit tests to import calculation helpers without Frappe installed.
	pass
