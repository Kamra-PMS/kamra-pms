"""Decoupled apartment move-out notice, room inspection, and deposit settlement.

Room handover, housekeeping work orders, and deposit settlement run in parallel
so front desk staff are never blocked by housekeeping assignment or completion.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext

CENT = Decimal("0.01")
ALLOWED_REFUND_DUE_DAYS = (0, 1, 7, 30)
LONG_LEASE_DAYS = 90
LONG_LEASE_NOTICE_DAYS = 30
SHORT_LEASE_NOTICE_DAYS = 7


def _parse_iso(value: str, label: str) -> date:
	if not isinstance(value, str) or len(value.strip()) != 10:
		raise ValueError(f"{label} must be a valid YYYY-MM-DD date.")
	try:
		return date.fromisoformat(value.strip())
	except ValueError:
		raise ValueError(f"{label} must be a valid YYYY-MM-DD date.") from None


def _money(value, label: str, *, allow_zero: bool = True) -> Decimal:
	if isinstance(value, bool) or value is None or value == "":
		if allow_zero:
			return Decimal("0.00")
		raise ValueError(f"{label} is required.")
	try:
		dec = Decimal(str(value))
	except (InvalidOperation, ValueError):
		raise ValueError(f"{label} must be a valid amount.") from None
	if not dec.is_finite() or dec < 0 or (not allow_zero and dec == 0):
		raise ValueError(f"{label} must be a non-negative amount.")
	with localcontext() as ctx:
		ctx.prec = 40
		q = dec.quantize(CENT, rounding=ROUND_HALF_UP)
	if dec != q:
		raise ValueError(f"{label} must have at most two decimal places.")
	return q


def recommended_notice_days(start_date: str, end_date: str) -> int:
	"""Return contractual move-out notice days: 30 for long leases (>=90d), 7 for short leases."""
	start = _parse_iso(str(start_date), "Contract start date")
	end = _parse_iso(str(end_date), "Contract end date")
	return LONG_LEASE_NOTICE_DAYS if (end - start).days >= LONG_LEASE_DAYS else SHORT_LEASE_NOTICE_DAYS


def compute_refund_due_date(base_date: str, refund_due_days: int) -> str:
	"""Compute refund due date for immediate (0) or scheduled (1, 7, 30 days) refund."""
	if isinstance(refund_due_days, bool) or int(refund_due_days) not in ALLOWED_REFUND_DUE_DAYS:
		raise ValueError("Refund due days must be 0 (immediate), 1, 7, or 30.")
	base = _parse_iso(str(base_date), "Base date")
	return (base + timedelta(days=int(refund_due_days))).isoformat()


def compute_settlement(deposit_received, confirmed_deductions, *, pending_review: bool = False,
                       refund_due_days: int = 0, base_date: str | None = None) -> dict:
	"""Compute net deposit settlement: received deposit minus confirmed deductions.

	Rent arrears remain on the existing rent bill and are excluded from this calculation.
	- pending_review=True -> status 'PendingReview' ('รอตรวจยอด')
	- net > 0 -> status 'PendingRefund' ('รอคืนเงิน'), refund_due_days in (0, 1, 7, 30)
	- net == 0 -> status 'Settled' ('จบรายการการเงิน'), creates_transaction=False
	- net < 0 -> status 'PendingPayment' ('รอรับชำระ'), collect shortfall only
	"""
	received = _money(deposit_received, "Deposit received")
	deductions = _money(confirmed_deductions, "Confirmed deductions")
	with localcontext() as ctx:
		ctx.prec = 40
		net = (received - deductions).quantize(CENT, rounding=ROUND_HALF_UP)

	if pending_review:
		return {
			"deposit_received": format(received, ".2f"),
			"confirmed_deductions": format(deductions, ".2f"),
			"net_amount": format(net, ".2f"),
			"outcome": "pending_review",
			"settlement_status": "PendingReview",
			"refund_amount": "0.00",
			"shortfall_amount": "0.00",
			"refund_due_days": 0,
			"refund_due_date": None,
			"creates_transaction": False,
		}

	if net > 0:
		days = int(refund_due_days or 0)
		if days not in ALLOWED_REFUND_DUE_DAYS:
			raise ValueError("Refund due days must be 0 (immediate), 1, 7, or 30.")
		due_date = compute_refund_due_date(base_date, days) if base_date else None
		return {
			"deposit_received": format(received, ".2f"),
			"confirmed_deductions": format(deductions, ".2f"),
			"net_amount": format(net, ".2f"),
			"outcome": "refund",
			"settlement_status": "PendingRefund",
			"refund_amount": format(net, ".2f"),
			"shortfall_amount": "0.00",
			"refund_due_days": days,
			"refund_due_date": due_date,
			"creates_transaction": True,
		}

	if net == 0:
		return {
			"deposit_received": format(received, ".2f"),
			"confirmed_deductions": format(deductions, ".2f"),
			"net_amount": "0.00",
			"outcome": "zero",
			"settlement_status": "Settled",
			"refund_amount": "0.00",
			"shortfall_amount": "0.00",
			"refund_due_days": 0,
			"refund_due_date": None,
			"creates_transaction": False,
		}

	return {
		"deposit_received": format(received, ".2f"),
		"confirmed_deductions": format(deductions, ".2f"),
		"net_amount": format(net, ".2f"),
		"outcome": "collect",
		"settlement_status": "PendingPayment",
		"refund_amount": "0.00",
		"shortfall_amount": format(-net, ".2f"),
		"refund_due_days": 0,
		"refund_due_date": None,
		"creates_transaction": True,
	}


def _summary_payload(doc, deposit_received: str) -> dict:
	rec_days = recommended_notice_days(str(doc.start_date), str(doc.end_date))
	return {
		"lease": doc.name,
		"property": doc.property,
		"room": doc.room,
		"status": doc.status,
		"notice_date": str(doc.notice_date) if doc.get("notice_date") else None,
		"scheduled_move_out_date": str(doc.scheduled_move_out_date) if doc.get("scheduled_move_out_date") else None,
		"notice_period_days": int(doc.get("notice_period_days") or rec_days),
		"recommended_notice_days": rec_days,
		"actual_move_out_date": str(doc.close_date) if doc.get("close_date") else None,
		"inspection_status": doc.get("inspection_status") or "",
		"inspection_note": doc.get("inspection_note") or "",
		"inspection_evidence": doc.get("inspection_evidence") or "",
		"deposit_received": deposit_received,
		"confirmed_deductions": format(_money(doc.get("confirmed_deductions") or 0, "Confirmed deductions"), ".2f"),
		"settlement_status": doc.get("settlement_status") or "",
		"settlement_net_amount": format(Decimal(str(doc.get("settlement_net_amount") or 0)).quantize(CENT), ".2f"),
		"refund_due_days": int(doc.get("refund_due_days") or 0),
		"refund_due_date": str(doc.refund_due_date) if doc.get("refund_due_date") else None,
		"settlement_paid_at": str(doc.settlement_paid_at) if doc.get("settlement_paid_at") else None,
		"settlement_paid_reference": doc.get("settlement_paid_reference") or "",
	}


try:
	import frappe
	from frappe import _
	from frappe.utils import now_datetime, nowdate
	from kamra.apartment_access import assert_property_access
	from kamra.authz import require_perm
except ImportError:
	frappe = None  # allows pure unit testing outside Frappe


if frappe is not None:
	def _deposit_received(lease_name: str) -> str:
		from kamra.apartment_deposit import _events, summarize_events
		return summarize_events(_events(lease_name))["received"]


	@frappe.whitelist(methods=["GET", "POST"])
	@require_perm("Apartment Lease", "read", scope={"lease": "Apartment Lease"})
	def get_moveout_summary(lease: str):
		doc = frappe.get_doc("Apartment Lease", lease)
		assert_property_access(doc.property)
		return _summary_payload(doc, _deposit_received(doc.name))


	@frappe.whitelist(methods=["POST"])
	@require_perm("Apartment Lease", "write", scope={"lease": "Apartment Lease"})
	def record_moveout_notice(lease: str, notice_date: str, scheduled_move_out_date: str,
	                          notice_period_days: int | None = None, note: str = ""):
		"""Record tenant move-out notice and scheduled move-out date separate from actual move-out."""
		try:
			nd = _parse_iso(notice_date, "Notice date")
			sd = _parse_iso(scheduled_move_out_date, "Scheduled move-out date")
		except ValueError as exc:
			frappe.throw(str(exc))
		if sd < nd:
			frappe.throw(_("Scheduled move-out date cannot be before the notice date."))
		from kamra.apartment import _atomic, _locked_lease
		with _atomic():
			doc = _locked_lease(lease)
			days = int(notice_period_days) if notice_period_days not in (None, "") else recommended_notice_days(
				str(doc.start_date), str(doc.end_date)
			)
			frappe.db.set_value("Apartment Lease", doc.name, {
				"notice_date": nd.isoformat(),
				"scheduled_move_out_date": sd.isoformat(),
				"notice_period_days": days,
			}, update_modified=True)
			doc.reload()
			return _summary_payload(doc, _deposit_received(doc.name))


	@frappe.whitelist(methods=["POST"])
	@require_perm("Apartment Lease", "write", scope={"lease": "Apartment Lease"})
	def record_moveout_inspection(lease: str, inspection_status: str, confirmed_deductions=0,
	                              note: str = "", evidence: str = "", refund_due_days: int = 0):
		"""Record room inspection and compute deposit settlement without blocking on housekeeping."""
		if inspection_status not in ("PendingReview", "Completed"):
			frappe.throw(_("Inspection status must be PendingReview or Completed."))
		from kamra.apartment import _atomic, _locked_lease
		with _atomic():
			doc = _locked_lease(lease)
			if doc.get("settlement_status") == "Settled":
				frappe.throw(_("Deposit settlement is already finalized."))
			received = _deposit_received(doc.name)
			base_date = str(doc.get("close_date") or doc.get("scheduled_move_out_date") or nowdate())
			try:
				calc = compute_settlement(
					received,
					confirmed_deductions,
					pending_review=(inspection_status == "PendingReview"),
					refund_due_days=int(refund_due_days or 0),
					base_date=base_date,
				)
			except ValueError as exc:
				frappe.throw(str(exc))

			updates = {
				"inspection_status": inspection_status,
				"inspection_note": (note or "").strip()[:1000],
				"inspection_evidence": (evidence or "").strip()[:1000],
				"confirmed_deductions": Decimal(calc["confirmed_deductions"]),
				"settlement_status": calc["settlement_status"],
				"settlement_net_amount": Decimal(calc["net_amount"]),
				"refund_due_days": calc["refund_due_days"],
				"refund_due_date": calc["refund_due_date"],
			}
			if calc["settlement_status"] == "Settled":
				updates["settlement_paid_at"] = now_datetime()
				updates["settlement_paid_reference"] = "ZERO-NET"
			frappe.db.set_value("Apartment Lease", doc.name, updates, update_modified=True)
			doc.reload()
			return {**_summary_payload(doc, received), "calculation": calc}


	@frappe.whitelist(methods=["POST"])
	@require_perm("Apartment Lease", "write", scope={"lease": "Apartment Lease"})
	def confirm_settlement_payment(lease: str, reference: str, reason: str,
	                               idempotency_key: str, evidence: str = ""):
		"""Confirm actual refund payout or shortfall collection idempotently.

		Independent of housekeeping: succeeds even when no cleaning work order exists.
		"""
		ref = (reference or "").strip()
		rsn = (reason or "").strip()
		key = (idempotency_key or "").strip()
		if not ref or not rsn or len(key) < 8:
			frappe.throw(_("Reference, reason, and a valid idempotency key are required."))
		from kamra.apartment import _atomic, _locked_lease
		with _atomic():
			doc = _locked_lease(lease)
			received = _deposit_received(doc.name)
			if doc.get("settlement_status") == "Settled":
				if doc.get("settlement_idempotency_key") == key:
					return _summary_payload(doc, received)
				frappe.throw(_("This deposit settlement has already been settled."))
			if doc.get("settlement_status") not in ("PendingRefund", "PendingPayment"):
				frappe.throw(_("Complete room inspection and confirm deductions before settling payment."))

			if doc.get("settlement_status") == "PendingRefund":
				net = Decimal(str(doc.get("settlement_net_amount") or 0)).quantize(CENT)
				if net > 0:
					from kamra.apartment_deposit import record_deposit_event
					record_deposit_event(
						lease=doc.name,
						event_type="RefundConfirmed",
						amount=format(net, ".2f"),
						reference=ref,
						reason=rsn,
						idempotency_key=key,
						evidence=(evidence or "").strip() or None,
					)

			frappe.db.set_value("Apartment Lease", doc.name, {
				"settlement_status": "Settled",
				"settlement_paid_at": now_datetime(),
				"settlement_paid_reference": ref[:140],
				"settlement_idempotency_key": key[:128],
			}, update_modified=True)
			doc.reload()
			return _summary_payload(doc, _deposit_received(doc.name))
