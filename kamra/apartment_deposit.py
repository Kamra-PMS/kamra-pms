"""Append-only, manually evidenced apartment deposit facts.

These records describe money staff confirmed outside this module. They never
initiate a transfer, post a Folio/GL/payment, or claim a bank verified anything.
Receipt increases held money; Withheld, Applied and RefundConfirmed reduce it.
The lease identity survives renewals/moves, so its deposit history does too.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from uuid import uuid4

import frappe
from frappe import _
from frappe.utils import now_datetime

from kamra.apartment_access import assert_approval, assert_property_access, can_approve
from kamra.apartment_schedule import MAX_MONTHLY_RENT
from kamra.authz import require_perm

EVENT_TYPES = ("Receipt", "Withheld", "Applied", "RefundConfirmed")
CENT = Decimal("0.01")
_EVENT_WRITE = ContextVar("kamra_apartment_deposit_write", default=None)
_FIELDS = [
	"name", "lease", "property", "event_type", "amount", "reference", "reason", "evidence",
	"recorded_by", "recorded_at", "idempotency_key", "request_hash",
]


def _text(value, label, limit, *, optional=False):
	if optional and value in (None, ""):
		return None
	if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
		raise ValueError(f"{label} is required and must be at most {limit} characters.")
	return value.strip()


def _amount(value) -> Decimal:
	if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
		raise ValueError("Amount must be positive, finite and have at most two decimal places.")
	try:
		amount = Decimal(str(value))
	except (InvalidOperation, ValueError):
		raise ValueError("Amount must be positive, finite and have at most two decimal places.") from None
	if not amount.is_finite() or amount <= 0 or amount > MAX_MONTHLY_RENT:
		raise ValueError(f"Amount must be positive and cannot exceed {MAX_MONTHLY_RENT}.")
	with localcontext() as ctx:
		ctx.prec = 40
		quantized = amount.quantize(CENT, rounding=ROUND_HALF_UP)
	if amount != quantized:
		raise ValueError("Amount must have at most two decimal places.")
	return quantized


def _payload(lease, property, event_type, amount, reference, reason, evidence=None):
	if event_type not in EVENT_TYPES:
		raise ValueError("Event type must be Receipt, Withheld, Applied or RefundConfirmed.")
	return {
		"lease": lease, "property": property, "event_type": event_type,
		"amount": format(_amount(amount), ".2f"),
		"reference": _text(reference, "Reference", 140),
		"reason": _text(reason, "Reason", 1000),
		"evidence": _text(evidence, "Evidence", 1000, optional=True),
	}


def summarize_events(events) -> dict:
	"""Reduce ordered synthetic or stored facts; reject a negative held position."""
	totals = {kind: Decimal(0) for kind in EVENT_TYPES}
	held = Decimal(0)
	with localcontext() as ctx:
		ctx.prec = 40
		for row in events:
			kind = row.get("event_type")
			if kind not in EVENT_TYPES:
				raise ValueError("The deposit history contains an invalid event type.")
			amount = _amount(row.get("amount"))
			if kind != "Receipt" and amount > held:
				raise ValueError("The amount exceeds the recorded deposit still held.")
			totals[kind] += amount
			held += amount if kind == "Receipt" else -amount
	return {
		"received": format(totals["Receipt"], ".2f"),
		"withheld": format(totals["Withheld"], ".2f"),
		"applied": format(totals["Applied"], ".2f"),
		"refunded": format(totals["RefundConfirmed"], ".2f"),
		"held": format(held, ".2f"),
	}


def _digest(payload):
	return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _events(lease, *, for_update=False):
	if for_update:
		# A current locking read sees events committed while the lease lock
		# was waiting, even if an earlier permission read opened a snapshot.
		return frappe.db.sql(
			"""SELECT name, lease, property, event_type, amount, reference, reason, evidence,
			          recorded_by, recorded_at, idempotency_key, request_hash
			   FROM `tabApartment Deposit Entry` WHERE lease = %s
			   ORDER BY creation ASC, name ASC FOR UPDATE""", (lease,), as_dict=True,
		)
	return frappe.get_all("Apartment Deposit Entry", filters={"lease": lease},
		fields=_FIELDS, order_by="creation asc, name asc", limit_page_length=0)


def _event_view(row):
	return {
		"name": row.get("name"), "event_type": row.get("event_type"),
		"amount": format(_amount(row.get("amount")), ".2f"),
		"reference": row.get("reference"), "reason": row.get("reason"),
		"evidence": row.get("evidence"), "recorded_by": row.get("recorded_by"),
		"recorded_at": str(row.get("recorded_at")) if row.get("recorded_at") else None,
	}


def _position_for_doc(doc, rows=None):
	assert_property_access(doc.property)
	rows = _events(doc.name) if rows is None else rows
	if any(row.get("lease") != doc.name or row.get("property") != doc.property for row in rows):
		frappe.throw(_("The deposit history does not match this lease property."), frappe.PermissionError)
	try:
		position = summarize_events(rows)
	except ValueError as exc:
		frappe.throw(str(exc))
	can_write = frappe.has_permission("Apartment Lease", "write", ignore_share_permissions=True)
	can_manage = bool(can_write and can_approve("operations", doc.property))
	can_approve_finance = can_manage and can_approve("finance", doc.property)
	allowed_event_types = []
	if can_manage and doc.status == "Active":
		allowed_event_types.append("Receipt")
	if can_approve_finance and doc.status in ("Active", "Handover Pending", "Closed"):
		allowed_event_types.extend(EVENT_TYPES[1:])
	return {
		"lease": doc.name, "property": doc.property, **position,
		"can_manage": can_manage, "can_approve_finance": can_approve_finance,
		"allowed_event_types": allowed_event_types,
		"nonposting": True, "events": [_event_view(row) for row in rows],
	}


def _locked_lease(lease):
	property = frappe.db.get_value("Apartment Lease", lease, "property")
	if not property:
		frappe.throw(_("Apartment lease not found."), frappe.DoesNotExistError)
	assert_property_access(property)
	doc = frappe.get_doc("Apartment Lease", lease, for_update=True)
	assert_property_access(doc.property)
	if doc.property != property:
		frappe.throw(_("The lease property changed. Reload and try again."))
	return doc


@contextmanager
def _atomic():
	point = "apartment_deposit_" + uuid4().hex
	frappe.db.savepoint(point)
	try:
		yield
	except Exception:
		frappe.db.rollback(save_point=point)
		raise


def validate_deposit_entry(doc):
	"""Reject generic REST creates and every update, including flags forged by clients."""
	context = _EVENT_WRITE.get()
	if not doc.is_new() or not context:
		frappe.throw(_("Deposit facts are append-only. Record a new fact through the Apartment panel."),
			frappe.PermissionError)
	try:
		payload = _payload(doc.lease, doc.property, doc.event_type, doc.amount,
			doc.reference, doc.reason, doc.get("evidence"))
	except ValueError as exc:
		frappe.throw(str(exc))
	if (payload != context["payload"] or doc.idempotency_key != context["key"]
		or doc.request_hash != _digest(payload) or doc.recorded_by != frappe.session.user
		or str(doc.recorded_at) != context["recorded_at"]):
		frappe.throw(_("Deposit facts can only be written by the Apartment recorder."), frappe.PermissionError)


@frappe.whitelist()
@require_perm("Apartment Lease", "read", scope={"lease": "Apartment Lease"})
def deposit_position(lease: str):
	"""Read manually evidenced deposit totals and immutable history; no money is moved."""
	doc = frappe.get_doc("Apartment Lease", lease)
	return _position_for_doc(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "write", scope={"lease": "Apartment Lease"})
def record_deposit_event(lease: str, event_type: str, amount, reference: str,
		reason: str, idempotency_key: str, evidence: str | None = None):
	"""Record one externally confirmed fact, with proof reference and reason.

	Receipt confirms staff received money. RefundConfirmed confirms staff
	already returned it outside this module. No action here sends money or
	creates a financial posting. Retry the same key and exact payload safely;
	a key reused for different facts is rejected.
	"""
	try:
		raw_key = _text(idempotency_key, "Request key", 128)
		if len(raw_key) < 8:
			raise ValueError("Request key must contain at least 8 characters.")
	except ValueError as exc:
		frappe.throw(str(exc))
	with _atomic():
		doc = _locked_lease(lease)
		if not can_approve("operations", doc.property):
			frappe.throw(_("Deposit recording requires a permitted Apartment business role at this property."),
				frappe.PermissionError)
		try:
			payload = _payload(doc.name, doc.property, event_type, amount, reference, reason, evidence)
		except ValueError as exc:
			frappe.throw(str(exc))
		if event_type != "Receipt":
			assert_approval("finance", doc.property)
		key = hashlib.sha256((doc.name + "\0" + raw_key).encode()).hexdigest()
		request_hash = _digest(payload)
		rows = _events(doc.name, for_update=True)
		prior = [row for row in rows if row.get("idempotency_key") == key]
		if prior:
			if len(prior) != 1 or prior[0].get("request_hash") != request_hash:
				frappe.throw(_("This request key was already used for a different deposit fact."))
			return {**_position_for_doc(doc, rows), "recorded_event": prior[0].name,
				"idempotent_replay": True}
		if any(row.get("event_type") == event_type and row.get("reference") == payload["reference"]
			for row in rows):
			frappe.throw(_("This reference already identifies a recorded fact of this type. Use its original request key to retry."))
		if doc.status not in ("Active", "Handover Pending", "Closed") or (event_type == "Receipt" and doc.status != "Active"):
			frappe.throw(_("Record receipts on an active lease; closing deductions and refunds may be recorded after the contract ends."))
		try:
			summarize_events([*rows, payload])
		except ValueError as exc:
			frappe.throw(str(exc))
		stamp = str(now_datetime())
		entry = frappe.get_doc({
			"doctype": "Apartment Deposit Entry", **payload, "idempotency_key": key,
			"request_hash": request_hash, "recorded_by": frappe.session.user, "recorded_at": stamp,
		})
		token = _EVENT_WRITE.set({"payload": payload, "key": key, "recorded_at": stamp})
		try:
			entry.insert(ignore_permissions=True)
		finally:
			_EVENT_WRITE.reset(token)
		return {**_position_for_doc(doc, [*rows, entry]), "recorded_event": entry.name,
			"idempotent_replay": False}
