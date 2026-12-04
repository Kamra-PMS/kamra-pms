"""Scoped posting of already verified Stay receipts; never collect or refund money.

The payment receiver is the property. Its Stay service verifies the existing
bank receipt or completed refund before using this endpoint. Gateway snapshots,
Stay-as-merchant collections and staff-supplied linkage are not accepted here.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from hashlib import sha256

import frappe
from frappe.utils import get_datetime, now_datetime

from kamra.authz import act_as, require_perm
from kamra.service_accounts import account_for
from kamra.stay_booking import _atomic, _integer, _link, _lock, _minor, _reservation, _uuid
from kamra.stay_connector import _property, _stamp

_WRITE_TOKEN = object()


def _name(property, user, kind, source):
	return sha256((property + "\0" + user + "\0" + kind + "\0" + _uuid(source)).encode()).hexdigest()


def _authorized(property):
	prop = _property(property, "stay.receipts")
	return prop, account_for().user


def _result(doc, property):
	link = frappe.get_doc("Stay Booking Link", doc.booking_link)
	if link.property != property or link.account_user != doc.account_user:
		frappe.throw("Receipt ownership changed.", frappe.PermissionError)
	folio = frappe.get_doc("Folio", doc.folio)
	row = next((p for p in folio.payments if p.name == doc.payment_row), None)
	signed = int(doc.amount_minor) * (-1 if doc.source_kind == "refund" else 1)
	if (
		folio.property != property
		or row is None
		or _minor(abs(row.amount)) != abs(signed)
		or (row.amount < 0) != (signed < 0)
		or row.currency != doc.currency
	):
		frappe.throw("Canonical receipt evidence changed.")
	return {
		**_stamp(),
		"property": property,
		"source_kind": doc.source_kind,
		"correlation_key": link.correlation_key,
		"stay_order_reference": link.stay_order_reference,
		"reservation": link.reservation,
		"source_id": doc.source_id,
		"request_digest": doc.request_digest,
		"folio": doc.folio,
		"payment_row": doc.payment_row,
		"amount_minor": signed,
		"currency": doc.currency,
		"status": "posted",
	}


@frappe.whitelist(methods=["GET"])
@require_perm("Kamra Service Account", "read")
def receipt(property: str, source_kind: str, source_id: str):
	_, user = _authorized(property)
	doc = frappe.get_doc("Stay Receipt", _name(property, user, source_kind, source_id))
	return _result(doc, property)


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def post(
	property: str,
	correlation_key: str,
	stay_order_reference: str,
	source_kind: str,
	source_id: str,
	amount_minor,
	currency: str,
	evidence_digest: str,
	source_occurred_at: str,
	receiver: str,
	method: str,
	source_status: str,
	original_source_id: str = "",
):
	prop, user = _authorized(property)
	if frappe.conf.get("stay_connector_receipts_enabled") not in (True, 1):
		frappe.throw("Stay receipt posting is disabled.", frappe.PermissionError)
	source_id, correlation_key, stay_order_reference = (
		_uuid(source_id),
		_uuid(correlation_key),
		_uuid(stay_order_reference),
	)
	amount = _integer(amount_minor)
	if (
		source_kind not in ("settlement", "refund")
		or amount <= 0
		or currency != prop.currency
		or currency != "THB"
	):
		frappe.throw("A positive, scoped home-currency receipt is required.")
	if (
		receiver != "property"
		or method != "bank_transfer"
		or source_status != ("paid" if source_kind == "settlement" else "completed")
	):
		frappe.throw("Only independently verified property bank receipts are supported.")
	if not isinstance(evidence_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", evidence_digest):
		frappe.throw("Verified source evidence is required.")
	if not isinstance(source_occurred_at, str) or not source_occurred_at.strip():
		frappe.throw("A completed source timestamp is required.")
	try:
		occurred = get_datetime(source_occurred_at)
		if occurred.tzinfo is None:
			raise ValueError()
		occurred = occurred.astimezone(timezone.utc).replace(tzinfo=None)
		if occurred > datetime.now(timezone.utc).replace(tzinfo=None):
			raise ValueError()
	except (ValueError, TypeError):
		frappe.throw("A completed source timestamp is required.")
	original = _uuid(original_source_id) if source_kind == "refund" else ""
	if source_kind == "settlement" and original_source_id:
		frappe.throw("Settlement cannot reference a refund source.")
	values = dict(
		property=property,
		correlation_key=correlation_key,
		stay_order_reference=stay_order_reference,
		source_kind=source_kind,
		source_id=source_id,
		amount_minor=amount,
		currency=currency,
		evidence_digest=evidence_digest,
		source_occurred_at=str(occurred),
		receiver=receiver,
		method=method,
		source_status=source_status,
		original_source_id=original,
	)
	digest = sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
	name = _name(property, user, source_kind, source_id)
	with _atomic():
		_lock(property)
		link = _link(property, correlation_key, user)
		if link.get("stay_redemption_reference"):
			frappe.throw("Voucher redemption must apply prepaid credit, not post another collection.")
		if link.stay_order_reference != stay_order_reference:
			frappe.throw("Receipt is not for this Stay sale.")
		if frappe.db.exists("Stay Receipt", name):
			prior = frappe.get_doc("Stay Receipt", name)
			if prior.request_digest != digest or prior.booking_link != link.name:
				frappe.throw("Receipt source was already used for a different request.")
			return _result(prior, property)
		from kamra.stay_prepaid import assert_unclaimed_source
		assert_unclaimed_source(property, user, source_kind, source_id)
		res = _reservation(link)
		original_receipt = None
		from kamra.public_api import GUEST_AGENT

		with act_as(GUEST_AGENT):
			if source_kind == "settlement":
				if res.status not in ("Held", "Pending Payment", "Confirmed") or (
					res.get("hold_expires_on")
					and res.status != "Confirmed"
					and get_datetime(res.hold_expires_on) <= now_datetime()
				):
					frappe.throw("Booking is not eligible for a new advance; reconcile the receiver's funds.")
				if _minor(res.advance_paid) + amount > int(link.amount_minor):
					frappe.throw("Receipt exceeds this room sale; explicit allocation is required.")
				from kamra.api import _record_advance

				result = _record_advance(
					res.name,
					amount / 100,
					"Bank Transfer",
					reference="stay:" + source_id,
					idempotency_key=name,
					confirm=False,
					require_cashier=False,
				)
				folio_name = result["folio"]
			else:
				original_receipt = frappe.get_doc(
					"Stay Receipt", _name(property, user, "settlement", original)
				)
				if original_receipt.booking_link != link.name or original_receipt.currency != currency:
					frappe.throw("Refund does not belong to this sale.")
				folio_name = original_receipt.folio
				from kamra.api import refund_folio_payment

				refund_folio_payment(
					folio_name,
					amount=amount / 100,
					mode="Bank Transfer",
					reason="Completed Stay bank refund " + source_id,
					payment_row=original_receipt.payment_row,
					idempotency_key=name,
				)
		folio = frappe.get_doc("Folio", folio_name)
		rows = [p for p in folio.payments if p.idempotency_key == name]
		if len(rows) != 1:
			frappe.throw("Canonical payment result is ambiguous.")
		row = rows[0]
		# Canonical writers log ledger failures; this connector requires the
		# corresponding durable entry or rolls back the entire request.
		if not frappe.db.exists(
			"Folio Ledger Entry",
			{"folio": folio_name, "source_doctype": "Folio Payment", "source_name": row.name},
		):
			frappe.throw("Canonical ledger posting failed; retry the same source.")
		previous = frappe.flags.get("stay_receipt_write_token")
		frappe.flags.stay_receipt_write_token = _WRITE_TOKEN
		try:
			doc = frappe.get_doc(
				dict(
					doctype="Stay Receipt",
					name=name,
					property=property,
					account_user=user,
					booking_link=link.name,
					source_kind=source_kind,
					source_id=source_id,
					request_digest=digest,
					evidence_digest=evidence_digest,
					source_occurred_at=occurred,
					amount_minor=amount,
					currency=currency,
					original_receipt=original_receipt.name if original_receipt else None,
					folio=folio_name,
					payment_row=row.name,
				)
			).insert(ignore_permissions=True)
		finally:
			frappe.flags.stay_receipt_write_token = previous
		return _result(doc, property)
