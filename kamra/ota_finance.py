"""Manual Agoda receivables over the established folio ledger.

A claim transfers an already-posted room bill to AR. It never posts revenue
again and never records a cashier receipt. The conservative first workflow
requires a full, accommodation-only booking bill; mixed/partial/legacy
settled bills remain a Finance review gate.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal

import frappe
from frappe.utils import now_datetime

from kamra.authz import assert_property_access, require_perm
from kamra.business_date import get_business_date
from kamra.ota_finance_money import aggregate_amount, amount, currency_for, digest, managed_write, money

CLAIM = "OTA Finance Claim"
_COLLECTION_MODES = ("Agoda Collect", "Property Collect")
_COMMISSION_MODES = ("Deducted", "Separate", "None")
_GUEST_EXTRA_TYPES = frozenset({"Food & Beverage", "Minibar", "Laundry", "Spa", "Taxi"})
_TRANSFER_FOLIO: ContextVar[str | None] = ContextVar("ota_finance_transfer_folio", default=None)
_DEPOSIT_REFUND_FOLIO: ContextVar[str | None] = ContextVar("ota_finance_deposit_refund_folio", default=None)
_PUBLIC_FIELDS = (
	"name", "property", "reservation", "folio", "channel", "collection_mode",
	"commission_mode", "gross_amount", "commission_amount", "expected_amount", "currency",
	"business_date", "source_ref", "evidence", "vendor_bill", "status", "posted_by", "posted_at",
	"charge_refs", "ledger_refs", "payment_ref",
)


def _text(value, label: str, maximum: int = 140) -> str:
	if not isinstance(value, str) or not value.strip() or len(value) > maximum:
		frappe.throw(f"{label} is required and must be at most {maximum} characters.")
	if any(ord(c) < 32 and c not in "\n\t\r" for c in value):
		frappe.throw(f"{label} contains unsupported control characters.")
	return value.strip()


def _agoda(reservation) -> bool:
	return (reservation.get("channel") or "").strip().casefold() in ("agoda", "agoda.com")


def _scalar(value) -> str:
	return format(Decimal(str(value or 0)).normalize(), "f")


def _charge_snapshot(charge) -> dict:
	return {
		"name": charge.name,
		"posting_date": str(charge.posting_date),
		"charge_type": charge.charge_type,
		"reservation": charge.get("reservation") or "",
		"description": charge.get("description") or "",
		**{field: _scalar(charge.get(field)) for field in (
			"qty", "rate", "amount", "gst_rate", "gst_amount", "total",
		)},
		"transaction_code": charge.get("transaction_code") or "",
		"gl_code": charge.get("gl_code") or "",
		"stay_date": str(charge.get("stay_date") or ""),
		**{field: _scalar(charge.get(field)) for field in ("auto_posted", "is_alcohol")},
		**{field: charge.get(field) or "" for field in (
			"corrects_row", "idempotency_key", "allowance_serial", "reversal_of", "void_reason", "voided_by",
		)},
	}


def _payment_snapshot(payment, *, signed: bool = False) -> dict:
	return {
		"name": payment.name,
		"posting_date": str(payment.posting_date),
		"payment_kind": payment.payment_kind,
		"mode": payment.mode,
		"amount": amount(payment.amount, signed=signed),
		"currency": payment.currency,
		"reference": payment.reference,
		"idempotency_key": payment.idempotency_key,
		"transaction_code": payment.get("transaction_code") or "",
		"gl_code": payment.get("gl_code") or "",
		"fx_amount": _scalar(payment.get("fx_amount")),
		"exchange_rate": _scalar(payment.get("exchange_rate")),
		**{field: payment.get(field) or "" for field in ("refund_of", "card_network", "card_last4")},
	}


def claim_dict(doc) -> dict:
	out = {field: doc.get(field) for field in _PUBLIC_FIELDS}
	out["business_date"] = str(out["business_date"])
	out["posted_at"] = str(out["posted_at"])
	for field in ("charge_refs", "ledger_refs", "payment_ref"):
		out[field] = json.loads(out[field] or ("{}" if field == "payment_ref" else "[]"))
	# Stored status is the immutable initial state. Current settlement is
	# derived from posted allocations, never by rewriting source evidence.
	out["source_status"] = out["status"]
	allocations = []
	if frappe.db.exists("DocType", "OTA Finance Allocation"):
		allocations = frappe.get_all("OTA Finance Allocation", filters={
			"property": doc.property, "claim": doc.name, "status": "Posted",
		}, fields=["ledger_effect", "cash_amount"])
	effect = sum((money(a.ledger_effect, signed=True) for a in allocations), Decimal(0))
	cash = sum((money(a.cash_amount, signed=True) for a in allocations), Decimal(0))
	remaining = money(doc.expected_amount) - effect
	out.update({
		"allocated_amount": aggregate_amount(effect),
		"bank_allocated_amount": aggregate_amount(cash),
		"noncash_adjustment_amount": aggregate_amount(effect - cash),
		"outstanding_amount": aggregate_amount(remaining),
	})
	if doc.collection_mode == "Agoda Collect":
		out["status"] = ("Review" if remaining < 0 else
		                 "Matched" if remaining == 0 else
		                 "Partial" if effect else "Open")
	return out


def _source(property: str, folio: str, gross: Decimal | None = None, *, for_update: bool = False):
	"""Verify the immutable source and full-stay room amount, before posting."""
	doc = frappe.get_doc("Folio", folio, for_update=for_update)
	if doc.property != property:
		frappe.throw("The folio belongs to a different property.", frappe.PermissionError)
	if (doc.get("folio_type") or "Guest") != "Guest" or not doc.get("reservation"):
		frappe.throw("Use a guest folio linked to one Agoda reservation.")
	res = frappe.get_doc("Reservation", doc.reservation, for_update=for_update)
	if res.property != property:
		frappe.throw("The reservation belongs to a different property.", frappe.PermissionError)
	if not _agoda(res) or not res.get("ota_ref"):
		frappe.throw("The reservation needs a verified Agoda channel and original OTA reference.")
	if res.get("company") or res.get("group_booking") or doc.get("group_booking"):
		frappe.throw("Company or group billing requires a separate reviewed mapping.")
	if res.status in ("Cancelled", "No Show", "Requested"):
		frappe.throw("This reservation status requires a separate reviewed mapping.")
	if not doc.charges or any(
		c.charge_type != "Room" or c.get("reversal_of") or c.get("voided_by") or c.get("corrects_row")
		or money(c.amount, signed=True) <= 0
		or c.get("reservation") not in (None, "", res.name)
		for c in doc.charges
	):
		frappe.throw("Use a full-stay Room-only folio. Mixed charges, discounts and corrections need review.")
	charge_total = sum((money(c.total) for c in doc.charges), Decimal(0))
	if charge_total <= 0 or charge_total != money(doc.grand_total):
		frappe.throw("Room charge totals do not agree with the folio; review the source bill.")
	if charge_total != money(res.amount_after_tax):
		frappe.throw("Post the full booked stay first. Partial nights or changed booking totals need review.")
	if gross is not None and gross != charge_total:
		frappe.throw("Gross amount must exactly equal the full posted room bill.")
	bd = get_business_date(property)
	for charge in doc.charges:
		if str(charge.posting_date) > bd:
			frappe.throw("Future room postings cannot be transferred to OTA receivables.")
		entries = frappe.db.sql(
			"""SELECT name, debit, credit FROM `tabFolio Ledger Entry`
			   WHERE property = %s AND folio = %s AND ledger = 'Guest'
			     AND source_doctype = 'Folio Charge' AND source_name = %s"""
			+ (" FOR UPDATE" if for_update else ""),
			(property, doc.name, charge.name), as_dict=True,
		)
		posted = sum((money(r.debit) - money(r.credit) for r in entries), Decimal(0))
		if posted != money(charge.total):
			frappe.throw("Every room charge must already agree with the existing Guest ledger.")
	return doc, res, charge_total


def _verified_deposit_history(doc, gross: Decimal, currency: str, *, for_update: bool = False) -> Decimal:
	"""Verify prior deposit-only history without applying it to the room.

	Folio Payment remains the projection. Existing Folio Ledger Entry source
	references prove that each prior receipt/refund belongs solely to the
	Deposit ledger; no new deposit record or deposit arithmetic writer exists.
	"""
	held = Decimal(0)
	bd = get_business_date(doc.property)
	for payment in doc.payments:
		value = money(payment.amount, signed=True)
		kind = payment.get("payment_kind") or "Payment"
		if not ((kind == "Security Deposit" and value > 0) or (kind == "Refund" and value < 0)):
			frappe.throw("Agoda Collect allows only verified prior deposit history; prior room payments need review.")
		if (not payment.name or payment.currency != currency or payment.mode in ("OTA Prepaid", "Company Credit")
			or money(payment.get("fx_amount") or 0, signed=True) != 0
			or Decimal(str(payment.get("exchange_rate") or 1)) != 1
			or str(payment.posting_date) > bd):
			frappe.throw("Prior deposit currency, mode or date needs review before creating an OTA claim.")
		entries = frappe.db.sql(
			"""SELECT name, property, folio, ledger, debit, credit FROM `tabFolio Ledger Entry`
			   WHERE source_doctype = 'Folio Payment' AND source_name = %s"""
			+ (" FOR UPDATE" if for_update else ""),
			(payment.name,), as_dict=True,
		)
		if not entries or any(
			r.property != doc.property or r.folio != doc.name or r.ledger != "Deposit"
			for r in entries
		):
			frappe.throw("Every prior deposit payment/refund needs matching Deposit-only ledger source evidence.")
		posted = sum((money(r.credit) - money(r.debit) for r in entries), Decimal(0))
		if posted != value:
			frappe.throw("Prior deposit payment/refund amounts do not agree with their Deposit ledger sources.")
		held += value
	controls = {"Guest": Decimal(0), "Deposit": Decimal(0), "AR": Decimal(0)}
	entries = frappe.db.sql(
		"""SELECT ledger, debit, credit FROM `tabFolio Ledger Entry`
		   WHERE property = %s AND folio = %s AND ledger IN ('Guest', 'Deposit', 'AR')"""
		+ (" FOR UPDATE" if for_update else ""),
		(doc.property, doc.name), as_dict=True,
	)
	for row in entries:
		controls[row.ledger] += money(row.debit) - money(row.credit)
	if (held < 0 or controls["Guest"] != gross or controls["AR"] != 0
		or -controls["Deposit"] != held):
		frappe.throw(
			"Prior room payments, applied deposits or unmatched ledger controls need review. "
			"The complete room amount must remain in Guest and the deposit must remain held separately."
		)
	_assert_claimed_totals(doc)
	if money(doc.balance, signed=True) != gross - held:
		frappe.throw("The folio balance does not agree with the full room amount less its verified held deposit.")
	return held


@contextmanager
def deposit_refund_scope(folio: str):
	"""Internal scope for the existing authorized Deposit refund writer.

	The caller must already have validated and capped the refund against
	the original Deposit ledger. Only api._refund_folio_payment opens this
	around its document save when ledger == Deposit; request JSON flags
	cannot enable this context.
	"""
	token = _DEPOSIT_REFUND_FOLIO.set(folio)
	try:
		yield
	finally:
		_DEPOSIT_REFUND_FOLIO.reset(token)


def _assert_claimed_totals(doc) -> None:
	"""Validate claimed header totals using the established folio calculator."""
	from kamra.folio import _recalculate

	# The existing calculator mutates only these independent in-memory rows;
	# no document save, ledger entry or callback runs on this projection.
	projection = frappe._dict(doc.as_dict())
	projection.charges = [frappe._dict(c.as_dict()) for c in doc.charges]
	projection.payments = [frappe._dict(p.as_dict()) for p in doc.payments]
	_recalculate(projection)
	for field in ("charges_total", "tax_total", "grand_total", "payments_total", "balance"):
		if money(doc.get(field), signed=True) != money(projection.get(field), signed=True):
			frappe.throw(
				"Claimed folio totals must agree with the frozen room charges and recorded payments. "
				"Header amounts and balances cannot be changed directly."
			)


def _assert_claimed_refunds(doc) -> None:
	"""Only the original Deposit refund writer may append a refund here."""
	get_before = getattr(doc, "get_doc_before_save", None)
	before = get_before() if callable(get_before) else None
	old = {p.name: p for p in before.payments} if before else {}
	current = {p.name: p for p in doc.payments}
	# Once an authorized refund is recorded it is historical evidence.
	# Further refunds append a new row; generic resource edits cannot
	# erase, reprice or relabel a previous refund.
	for name, prior in old.items():
		if money(prior.amount, signed=True) >= 0:
			continue
		now = current.get(name)
		if not now or _payment_snapshot(now, signed=True) != _payment_snapshot(prior, signed=True):
			frappe.throw("Recorded Deposit refunds on a claimed OTA bill are immutable.")
	for payment in doc.payments:
		if money(payment.amount, signed=True) >= 0:
			continue
		prior = old.get(payment.name)
		if prior and _payment_snapshot(payment, signed=True) == _payment_snapshot(prior, signed=True):
			continue
		if (_DEPOSIT_REFUND_FOLIO.get() != doc.name
			or payment.get("payment_kind") != "Refund"):
			frappe.throw(
				"A direct folio save cannot create a refund on a claimed Agoda room bill. "
				"Use the original authorized Deposit refund workflow."
			)


def _assert_unclaimed_guest_receipts(doc) -> None:
	"""Generic resource saves cannot receive an Agoda-collected room bill.

	Unchanged legacy receipts remain review evidence. Only newly added or
	materially changed positive nondeposit rows are refused, so a routine
	save does not rewrite or strand existing legacy data.
	"""
	if not doc.get("reservation"):
		return
	charges = doc.get("charges") or []
	if charges and all(c.charge_type in _GUEST_EXTRA_TYPES for c in charges):
		return
	payments = [p for p in doc.payments
	            if (p.get("payment_kind") or "Payment") != "Security Deposit"
	            and Decimal(str(p.get("amount") or 0)) > 0]
	if not payments:
		return
	res = frappe.get_doc("Reservation", doc.reservation)
	if not _agoda(res) or int(res.get("is_pay_at_hotel") or 0):
		return
	# Only create_claim can enable this context, for its one transfer save.
	# Client document flags and /api/resource payloads cannot set it.
	if _TRANSFER_FOLIO.get() == doc.name:
		return
	get_before = getattr(doc, "get_doc_before_save", None)
	before = get_before() if callable(get_before) else None
	old = {p.name: p for p in before.payments} if before else {}
	fields = ("payment_kind", "mode", "amount", "currency", "fx_amount", "exchange_rate")
	for payment in payments:
		prior = old.get(payment.name)
		if not prior or any(payment.get(field) != prior.get(field) for field in fields):
			frappe.throw(
				"Agoda collected this room bill. A direct folio save cannot receive or transfer it; "
				"use Hotel Finance and bill guest extras separately."
			)


def assert_claim_sources(doc) -> None:
	"""Folio.validate hook: a claimed room source and transfer cannot be edited."""
	if not frappe.db.exists("DocType", CLAIM):
		return
	name = frappe.db.get_value(CLAIM, {"folio": doc.name}, "name") if doc.name else None
	if not name:
		booking_claim = frappe.db.get_value(CLAIM, {
			"property": doc.property, "reservation": doc.get("reservation"),
		}, "name") if doc.get("reservation") else None
		if booking_claim and any(c.charge_type in ("Room", "Rate Adjustment") for c in doc.charges):
			frappe.throw(
				"This full-stay room source already has an OTA claim. Duplicate room charges "
				"and room revenue corrections require a separate reviewed accounting workflow."
			)
		_assert_unclaimed_guest_receipts(doc)
		return
	claim = frappe.get_doc(CLAIM, name)
	res = frappe.get_doc("Reservation", claim.reservation)
	if (not _agoda(res) or res.ota_ref != claim.source_ref
		or bool(int(res.get("is_pay_at_hotel") or 0)) != (claim.collection_mode == "Property Collect")):
		frappe.throw("The claimed reservation OTA reference, channel and collection model cannot be changed silently.")
	if doc.property != claim.property or doc.get("reservation") != claim.reservation:
		frappe.throw("The claimed OTA folio property and reservation are immutable.")
	expected = json.loads(claim.charge_refs or "[]")
	actual = [_charge_snapshot(c) for c in doc.charges]
	if actual != expected:
		frappe.throw(
			"Claimed OTA room charges are immutable. Use a separate folio for extras "
			"and reviewed correcting evidence for changes."
		)
	payment_ref = json.loads(claim.payment_ref or "{}")
	transfers = [p for p in doc.payments if p.mode == "OTA Prepaid"]
	if claim.collection_mode == "Agoda Collect":
		if len(transfers) != 1 or _payment_snapshot(transfers[0]) != payment_ref:
			frappe.throw("The OTA receivable transfer is immutable and cannot be repeated or refunded as cash.")
		if any(
			p.mode != "OTA Prepaid" and (p.get("payment_kind") or "Payment") != "Security Deposit"
			and money(p.amount, signed=True) > 0
			for p in doc.payments
		):
			frappe.throw(
				"Do not receive Agoda's room amount again through a direct folio save. "
				"The claimed room bill cannot accept additional receipts; bill guest extras separately."
			)
		_assert_claimed_refunds(doc)
	elif transfers:
		frappe.throw("Property Collect cannot contain an OTA prepaid receivable transfer.")
	_assert_claimed_totals(doc)



def assert_bill_correction_allowed(doc) -> None:
	"""Hold source-backed bills for Finance review before corrective writes.

	Only the exact OTA claim source folio is held. A separate ancillary
	folio on the same reservation keeps its ordinary correction workflow.
	The folio lock serializes this check with creation of an OTA claim.
	"""
	if doc.get("folio_type") == "Counter" or doc.get("counter_request_hash"):
		frappe.throw("Counter bill corrections require Finance review of the original source; credit notes, invoice cancellation and interim settlement are blocked.")
	if not frappe.db.exists("DocType", CLAIM):
		return
	frappe.db.get_value("Folio", doc.name, "name", for_update=True)
	if frappe.db.get_value(CLAIM, {"property": doc.property, "folio": doc.name}, "name", for_update=True):
		frappe.throw("This bill is the source of an OTA Finance claim. Review the claim, allocations and original source in Finance before any credit note, invoice cancellation or interim settlement.")


def assert_guest_receipt(folio_doc, mode: str, amount, kind: str = "Payment") -> None:
	"""Ordinary receipt API guard; a claim transfer is never cash received."""
	if mode == "OTA Prepaid":
		frappe.throw("Create the Agoda receivable in Hotel Finance; OTA Prepaid is not a cash receipt.")
	if kind == "Security Deposit" or not folio_doc.get("reservation"):
		return
	# An immutable claim takes precedence over an editable reservation flag.
	claim_name = own_claim_name = None
	if frappe.db.exists("DocType", CLAIM):
		own_claim_name = frappe.db.get_value(CLAIM, {
			"folio": folio_doc.name, "property": folio_doc.property,
		}, "name")
		claim_name = own_claim_name or frappe.db.get_value(CLAIM, {
			"reservation": folio_doc.reservation, "property": folio_doc.property,
		}, "name")
	if claim_name:
		collect = frappe.db.get_value(CLAIM, claim_name, "collection_mode") == "Agoda Collect"
	else:
		res = frappe.get_doc("Reservation", folio_doc.reservation)
		collect = _agoda(res) and not int(res.get("is_pay_at_hotel") or 0)
	if not collect:
		return
	balance = money(folio_doc.balance, signed=True)
	if kind == "Advance":
		frappe.throw("Agoda Collect cannot be received again as a guest advance.")
	# Booking charges stay on the claim's room bill. A separate bill for
	# explicit guest extras can still be collected through the ordinary API.
	if folio_doc.charges and all(c.charge_type in _GUEST_EXTRA_TYPES for c in folio_doc.charges):
		if balance > 0 and money(amount) <= balance:
			return
		frappe.throw("Receive only the positive outstanding balance of the separate guest extras bill.")
	if not own_claim_name:
		frappe.throw("Agoda collected this room bill. Do not receive it as guest cash; review its Hotel Finance receivable.")
	# The claimed bill is Room-only and frozen. Guest extras always use a
	# separate folio, so a positive balance here is an unsupported correction.
	frappe.throw("Do not receive Agoda's room amount again. Bill guest extras separately and review source corrections.")


@frappe.whitelist()
@require_perm(CLAIM, "read")
def list_claims(property: str):
	assert_property_access(property)
	rows = frappe.get_all(CLAIM, filters={"property": property},
	                      pluck="name", order_by="creation desc", limit_page_length=0)
	return {"rows": [claim_dict(frappe.get_doc(CLAIM, name)) for name in rows]}


@frappe.whitelist()
@require_perm(CLAIM, "read", scope={"folio": "Folio"})
def preview_claim(property: str, folio: str):
	assert_property_access(property)
	currency = currency_for(property)
	doc, res, gross = _source(property, folio)
	return {
		"property": property, "folio": doc.name, "reservation": res.name,
		"channel": "Agoda", "source_ref": res.ota_ref, "currency": currency,
		"gross_amount": amount(gross), "guest_balance": amount(doc.balance, signed=True),
		"collection_mode": "Property Collect" if int(res.is_pay_at_hotel or 0) else "Agoda Collect",
		"existing_claim": frappe.db.get_value(CLAIM, {"folio": doc.name}, "name"),
		"charge_refs": [_charge_snapshot(c) for c in doc.charges],
		"eligibility": "Full-stay Room-only source verified; explicit collection and commission evidence still required.",
	}


@frappe.whitelist(methods=["POST"])
@require_perm(CLAIM, "create_claim", scope={"folio": "Folio"})
def create_claim(property: str, folio: str, collection_mode: str, gross_amount,
                 commission_amount, commission_mode: str, source_ref: str,
                 evidence: str, idempotency_key: str, vendor: str | None = None):
	"""Create a claim once; transfer Agoda Collect to AR without receiving money."""
	assert_property_access(property)
	if collection_mode not in _COLLECTION_MODES or commission_mode not in _COMMISSION_MODES:
		frappe.throw("Choose an explicit supported collection and commission model; unknown models need review.")
	gross, commission = money(gross_amount), money(commission_amount)
	if gross <= 0 or commission > gross:
		frappe.throw("Gross must be positive and commission cannot exceed gross.")
	if (commission_mode == "None") != (commission == 0):
		frappe.throw("Use None only for zero commission; choose Deducted or Separate for a positive commission.")
	if collection_mode == "Property Collect" and commission_mode == "Deducted":
		frappe.throw("Property Collect commission must be separately payable; it cannot reduce an Agoda payout.")
	if commission_mode == "Separate":
		vendor = _text(vendor, "Existing commission vendor")
	elif vendor:
		frappe.throw("A commission vendor is only used for a separate commission bill.")
	source_ref = _text(source_ref, "Original OTA reference")
	evidence = _text(evidence, "Collection and commission evidence", 2000)
	key = _text(idempotency_key, "Idempotency key")
	# Current locking reads remain authoritative even when a permission
	# lookup established a REPEATABLE READ snapshot before this lock.
	if not frappe.db.get_value("Property", property, "name", for_update=True):
		frappe.throw("Property does not exist.")
	frappe.db.get_value("Folio", folio, "name", for_update=True)
	currency = currency_for(property, for_update=True)
	payload = {
		"property": property, "folio": folio, "collection_mode": collection_mode,
		"gross_amount": amount(gross), "commission_amount": amount(commission),
		"commission_mode": commission_mode, "source_ref": source_ref, "evidence": evidence,
		"vendor": vendor, "currency": currency,
	}
	request_hash = digest({"property": property, "key": key})
	payload_hash = digest(payload)
	first = frappe.db.get_value(CLAIM, {"request_hash": request_hash}, "name", for_update=True)
	if first:
		prior = frappe.get_doc(CLAIM, first, for_update=True)
		if prior.payload_hash != payload_hash:
			frappe.throw("This idempotency key already belongs to a different claim payload.")
		return {**claim_dict(prior), "idempotent_replay": 1}
	if frappe.db.get_value(CLAIM, {"folio": folio}, "name", for_update=True):
		frappe.throw("This folio already has an OTA claim. Review its existing evidence instead of creating another.")
	doc, res, _gross = _source(property, folio, gross, for_update=True)
	if frappe.db.get_value(CLAIM, {"property": property, "reservation": res.name}, "name", for_update=True):
		frappe.throw("This Agoda reservation already has a claim; a second folio cannot duplicate its receivable.")
	if source_ref != res.ota_ref:
		frappe.throw("Original OTA reference must exactly match the reservation source.")
	pay_at_hotel = bool(int(res.get("is_pay_at_hotel") or 0))
	if pay_at_hotel != (collection_mode == "Property Collect"):
		frappe.throw("Collection model conflicts with the reservation's Pay at Hotel source. Review it first.")
	if any(p.mode in ("Company Credit", "OTA Prepaid") for p in doc.payments):
		frappe.throw("A prior company/OTA transfer needs a reviewed legacy mapping; do not transfer it again.")
	if collection_mode == "Agoda Collect":
		_verified_deposit_history(doc, gross, currency, for_update=True)
	name = "OTAFC-" + digest({"property": property, "folio": folio})[:32]
	bd = get_business_date(property)
	commission_deducted = commission if commission_mode == "Deducted" else Decimal(0)
	expected = gross - commission_deducted if collection_mode == "Agoda Collect" else Decimal(0)
	ledger_refs, payment_ref, vendor_bill = [], {}, None
	savepoint = "ota_claim_" + request_hash[:16]
	frappe.db.savepoint(savepoint)
	try:
		if collection_mode == "Agoda Collect":
			from kamra.folio import _recalculate
			from kamra.ledger import record_payment_ledger, write_ledger_entry
			payment = doc.append("payments", {
				"posting_date": bd, "payment_kind": "Payment", "mode": "OTA Prepaid",
				"amount": float(gross), "currency": currency, "reference": f"ota-claim:{name}",
				"idempotency_key": f"ota:{request_hash}",
			})
			_recalculate(doc)
			token = _TRANSFER_FOLIO.set(doc.name)
			try:
				doc.save(ignore_permissions=True)
			finally:
				_TRANSFER_FOLIO.reset(token)
			payment_ref = _payment_snapshot(payment)
			record_payment_ledger(doc, payment.as_dict())
			ledger_refs.extend(frappe.get_all("Folio Ledger Entry", filters={
				"property": property, "folio": folio, "source_doctype": "Folio Payment",
				"source_name": payment.name,
			}, pluck="name"))
			ledger_refs.append(write_ledger_entry(
				property=property, folio=folio, ledger="AR", debit=float(gross),
				description="Agoda Collect: room amount transferred to receivable",
				source_doctype=CLAIM, source_name=name, business_date=bd,
			))
			if commission_deducted:
				ledger_refs.append(write_ledger_entry(
					property=property, folio=folio, ledger="AR", credit=float(commission_deducted),
					description="Agoda commission deducted from expected payout; no cash received",
					source_doctype=CLAIM, source_name=name, business_date=bd,
				))
		if commission_mode == "Separate":
			from kamra.payables import create_vendor_bill
			vendor_bill = create_vendor_bill(
				property=property, vendor=vendor, bill_date=bd, amount=float(commission),
				tax_rate=0, expense_category="Commissions & Marketing",
				bill_number=name, description=f"Manual Agoda commission claim {name}; review its immutable collection and commission evidence.",
			)["name"]
		with managed_write():
			claim = frappe.get_doc({
				"doctype": CLAIM, "name": name, **payload,
				"reservation": res.name, "channel": "Agoda", "business_date": bd,
				"expected_amount": amount(expected), "vendor_bill": vendor_bill,
				"status": "Open" if collection_mode == "Agoda Collect" else "Property Collect",
				"request_hash": request_hash, "payload_hash": payload_hash,
				"charge_refs": json.dumps([_charge_snapshot(c) for c in doc.charges]),
				"ledger_refs": json.dumps(ledger_refs), "payment_ref": json.dumps(payment_ref),
				"posted_by": frappe.session.user, "posted_at": now_datetime(),
			})
			claim.flags.name_set = True
			claim.insert(ignore_permissions=True)
		return claim_dict(claim)
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		raise
