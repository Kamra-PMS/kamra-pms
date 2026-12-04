"""Scoped references for verified Stay prepaid funds, without reserving a room."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from hashlib import sha256

import frappe
from frappe.utils import get_datetime

from kamra.authz import act_as, require_perm
from kamra.prepaid_credit import _atomic
from kamra.service_accounts import account_for
from kamra.stay_booking import _integer, _lock, _minor, _uuid
from kamra.stay_connector import _property, _stamp
from kamra.stay_receipts import _name

_WRITE_TOKEN = object()


def _authorized(property):
	return _property(property, "stay.prepaid"), account_for().user


def assert_unclaimed_source(property, user, kind, source):
	if frappe.db.get_value(
		"Stay Prepaid Funding",
		{"property": property, "source_kind": kind, "source_id": source},
		"name",
		for_update=True,
	):
		frappe.throw("This verified source already funds a prepaid sale.")


def assert_funding_folio(doc):
	if not doc.name or doc.is_new() or not doc.get("has_prepaid_credit"):
		return
	if not frappe.db.exists("Stay Prepaid Funding", {"folio": doc.name}):
		return
	old = doc.get_doc_before_save()
	if (
		old
		and len(doc.payments) != len(old.payments)
		and frappe.flags.get("stay_prepaid_write_token") is not _WRITE_TOKEN
	):
		frappe.throw(
			"Stay prepaid receipts and refunds require their verified source service.", frappe.PermissionError
		)


def _result(doc, property, user):
	if doc.property != property or doc.account_user != user:
		frappe.throw("Prepaid source ownership changed.", frappe.PermissionError)
	folio = frappe.get_doc("Folio", doc.folio)
	row = next((p for p in folio.payments if p.name == doc.payment_row), None)
	signed = int(doc.amount_minor) * (-1 if doc.source_kind == "refund" else 1)
	if (
		folio.property != property
		or folio.reservation
		or folio.folio_type != "Account"
		or not folio.has_prepaid_credit
		or row is None
		or _minor(abs(row.amount)) != abs(signed)
		or (row.amount < 0) != (signed < 0)
		or row.currency != doc.currency
	):
		frappe.throw("Canonical prepaid evidence changed.")
	return {
		**_stamp(),
		"property": property,
		"stay_order_reference": doc.stay_order_reference,
		"source_kind": doc.source_kind,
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
def funding(property: str, source_kind: str, source_id: str):
	_, user = _authorized(property)
	return _result(
		frappe.get_doc("Stay Prepaid Funding", _name(property, user, source_kind, source_id)), property, user
	)


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def post(
	property: str,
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
	if frappe.conf.get("stay_connector_prepaid_enabled") not in (True, 1) or frappe.conf.get(
		"prepaid_folio_credit_enabled"
	) not in (True, 1):
		frappe.throw("Stay prepaid funding is disabled.", frappe.PermissionError)
	source_id, order = _uuid(source_id), _uuid(stay_order_reference)
	amount = _integer(amount_minor)
	if (
		source_kind not in ("settlement", "refund")
		or amount <= 0
		or currency != prop.currency
		or currency != "THB"
	):
		frappe.throw("A positive supported home-currency source is required.")
	if (
		receiver != "property"
		or method != "bank_transfer"
		or source_status != ("paid" if source_kind == "settlement" else "completed")
	):
		frappe.throw("Only independently verified property bank sources are supported.")
	if not isinstance(evidence_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", evidence_digest):
		frappe.throw("Independent source evidence is required.")
	try:
		if not isinstance(source_occurred_at, str) or not source_occurred_at.strip():
			raise ValueError()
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
		frappe.throw("Settlement cannot reference an original refund source.")
	values = dict(
		property=property,
		stay_order_reference=order,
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
		# Shared lock with ordinary Stay receipts prevents one source being
		# accepted by both canonical room and prepaid writers concurrently.
		_lock(property)
		if frappe.db.get_value(
			"Stay Receipt",
			{"property": property, "source_kind": source_kind, "source_id": source_id},
			"name",
			for_update=True,
		):
			frappe.throw("This source already posts to a room folio.")
		prior_name = frappe.db.get_value(
			"Stay Prepaid Funding",
			{"property": property, "source_kind": source_kind, "source_id": source_id},
			"name",
			for_update=True,
		)
		if prior_name:
			prior = frappe.get_doc("Stay Prepaid Funding", prior_name, for_update=True)
			if prior.account_user != user:
				frappe.throw(
					"Reconcile this source with its original service account.", frappe.PermissionError
				)
			if prior.request_digest != digest:
				frappe.throw("Prepaid source request changed.")
			return _result(prior, property, user)
		previous = frappe.flags.get("stay_prepaid_write_token")
		frappe.flags.stay_prepaid_write_token = _WRITE_TOKEN
		original_doc = None
		try:
			from kamra.public_api import GUEST_AGENT

			with act_as(GUEST_AGENT):
				if source_kind == "settlement":
					from kamra.api import add_folio_payment

					folio = frappe.get_doc(
						dict(doctype="Folio", property=property, folio_type="Account", status="Open")
					)
					folio.insert(ignore_permissions=True)
					add_folio_payment(
						folio.name,
						"Bank Transfer",
						amount / 100,
						reference="stay:" + source_id,
						kind="Advance",
						idempotency_key=name,
					)
					folio.reload()
					folio.has_prepaid_credit = 1
					folio.save(ignore_permissions=True)
				else:
					original_doc = frappe.get_doc(
						"Stay Prepaid Funding", _name(property, user, "settlement", original)
					)
					if original_doc.stay_order_reference != order or original_doc.currency != currency:
						frappe.throw("Refund does not belong to this prepaid sale.")
					from kamra.api import refund_folio_payment

					refund_folio_payment(
						original_doc.folio,
						amount=amount / 100,
						mode="Bank Transfer",
						reason="Completed Stay prepaid refund " + source_id,
						payment_row=original_doc.payment_row,
						idempotency_key=name,
					)
					folio = frappe.get_doc("Folio", original_doc.folio)
			rows = [p for p in folio.payments if p.idempotency_key == name]
			if len(rows) != 1:
				frappe.throw("Canonical prepaid source result is ambiguous.")
			row = rows[0]
			if not frappe.db.exists(
				"Folio Ledger Entry",
				{"folio": folio.name, "source_doctype": "Folio Payment", "source_name": row.name},
			):
				frappe.throw("Canonical prepaid ledger posting failed.")
			doc = frappe.get_doc(
				dict(
					doctype="Stay Prepaid Funding",
					name=name,
					property=property,
					account_user=user,
					stay_order_reference=order,
					source_kind=source_kind,
					source_id=source_id,
					request_digest=digest,
					evidence_digest=evidence_digest,
					source_occurred_at=occurred,
					amount_minor=amount,
					currency=currency,
					original_funding=original_doc.name if original_doc else None,
					folio=folio.name,
					payment_row=row.name,
				)
			).insert(ignore_permissions=True)
			return _result(doc, property, user)
		finally:
			frappe.flags.stay_prepaid_write_token = previous
