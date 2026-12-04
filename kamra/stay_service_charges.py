"""Owned standalone Stay supplies using the canonical Counter and prepaid services.

No collection, room creation, invoice issuance or copied guest records. Catalog
projection permission alone never grants these financial endpoints.
"""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from decimal import Decimal
from hashlib import sha256

import frappe

from kamra.authz import act_as, require_perm
from kamra.prepaid_credit import _atomic, transfer
from kamra.service_accounts import account_for
from kamra.stay_booking import _integer, _lock, _minor, _uuid
from kamra.stay_connector import _property, _stamp
from kamra.stay_prepaid import _result as funding_result
from kamra.stay_receipts import _name as funding_name

_WRITE_TOKEN = object()


def _name(property, key):
	return sha256((property + "\0" + _uuid(key)).encode()).hexdigest()


def _digest(values):
	return sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@contextmanager
def _writer():
	old = frappe.flags.get("stay_service_charge_token")
	frappe.flags.stay_service_charge_token = _WRITE_TOKEN
	try:
		yield
	finally:
		frappe.flags.stay_service_charge_token = old


def _authorized(property, write=False):
	prop = _property(property, "stay.charges")
	if write and any(
		frappe.conf.get(f) not in (True, 1)
		for f in (
			"stay_connector_charges_enabled",
			"stay_connector_prepaid_enabled",
			"prepaid_folio_credit_enabled",
		)
	):
		frappe.throw("Stay service charge writes are disabled.", frappe.PermissionError)
	if prop.currency != "THB":
		frappe.throw("Supported property home currency is required.")
	return account_for().user


def _owned(property, key, user):
	doc = frappe.get_doc("Stay Service Charge", _name(property, key), for_update=True)
	if doc.property != property or doc.account_user != user:
		frappe.throw("Service charge is outside this connection.", frappe.PermissionError)
	folio = frappe.get_doc("Folio", doc.folio, for_update=True)
	if (
		folio.property != property
		or folio.folio_type != "Counter"
		or folio.reservation
		or not folio.charges
		or folio.charges[0].name != doc.charge_row
		or folio.counter_currency != doc.currency
	):
		frappe.throw("Canonical service identity changed.")
	from kamra.counter_income import assert_counter_sources

	folio.load_doc_before_save()
	assert_counter_sources(folio)
	return doc, folio


def _result(doc, folio):
	return {
		**_stamp(),
		"property": doc.property,
		"charge_key": doc.charge_key,
		"stay_order_reference": doc.stay_order_reference,
		"source_scope": doc.source_scope,
		"source_id": doc.source_id,
		"source_revision": int(doc.source_revision),
		"quantity": int(doc.quantity),
		"quote_digest": doc.quote_digest,
		"request_digest": doc.request_digest,
		"folio": folio.name,
		"charge_row": doc.charge_row,
		"currency": doc.currency,
		"amount_minor": _minor(folio.charges[0].total),
		"balance_minor": int(Decimal(str(folio.balance)) * 100),
		"status": "cancelled" if len(folio.charges) == 2 else "posted",
		"issued": bool(folio.invoice_number),
	}


def _funding(property, user, source, order):
	doc = frappe.get_doc(
		"Stay Prepaid Funding", funding_name(property, user, "settlement", _uuid(source)), for_update=True
	)
	funding_result(doc, property, user)
	if doc.stay_order_reference != order or doc.currency != "THB" or doc.source_kind != "settlement":
		frappe.throw("Funding does not belong to this service order.", frappe.PermissionError)
	return doc


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def post(
	property: str,
	charge_key: str,
	stay_order_reference: str,
	source_scope: str,
	source_id: str,
	source_revision,
	quantity,
	quote_digest: str,
	funding_source_id: str,
):
	user = _authorized(property, write=True)
	key, order, scope, source, funding_id = map(
		_uuid, (charge_key, stay_order_reference, source_scope, source_id, funding_source_id)
	)
	revision, qty = _integer(source_revision), _integer(quantity, 50)
	if (
		not revision
		or not qty
		or not isinstance(quote_digest, str)
		or not re.fullmatch(r"[0-9a-f]{64}", quote_digest)
	):
		frappe.throw("A fresh accepted PMS quote and bounded quantity are required.")
	values = dict(
		property=property,
		account_user=user,
		charge_key=key,
		stay_order_reference=order,
		source_scope=scope,
		source_id=source,
		source_revision=revision,
		quantity=qty,
		quote_digest=quote_digest,
		funding=funding_name(property, user, "settlement", funding_id),
		currency="THB",
	)
	digest = _digest(values)
	with _atomic(), _writer():
		_lock(property)
		if frappe.db.get_value("Stay Service Charge", _name(property, key), "name", for_update=True):
			prior, folio = _owned(property, key, user)
			if prior.request_digest != digest:
				frappe.throw("Service line replay changed its accepted evidence.")
			return _result(prior, folio)
		funding = _funding(property, user, funding_id, order)
		if Decimal(str(frappe.get_doc("Folio", funding.folio, for_update=True).balance)) >= 0:
			frappe.throw("Verified unallocated order funds are required before creating a supply.")
		from kamra.stay_charges import _quote

		quoted = _quote(property, user, scope, source, revision, qty)
		if quoted["request_digest"] != quote_digest:
			frappe.throw("PMS tax or Stay source changed; accept a fresh quote.")
		from kamra.counter_income import create_counter_bill
		from kamra.public_api import GUEST_AGENT

		with act_as(GUEST_AGENT):
			bill = create_counter_bill(
				property,
				quoted["name"],
				str(Decimal(quoted["base_amount_minor"]) / 100),
				quoted["income_category"],
				"stay-service-" + key,
			)
		folio = frappe.get_doc("Folio", bill["folio"])
		if (
			_minor(folio.grand_total) != quoted["amount_minor"]
			or _minor(folio.tax_total) != quoted["tax_amount_minor"]
		):
			frappe.throw("Canonical supply differs from the accepted quote.")
		doc = frappe.get_doc(
			dict(
				doctype="Stay Service Charge",
				**values,
				request_digest=digest,
				folio=folio.name,
				charge_row=folio.charges[0].name,
			)
		).insert(ignore_permissions=True)
		return _result(doc, folio)


@frappe.whitelist(methods=["GET"])
@require_perm("Kamra Service Account", "read")
def status(property: str, charge_key: str):
	user = _authorized(property)
	with _atomic():
		_lock(property)
		return _result(*_owned(property, charge_key, user))


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def cancel(property: str, charge_key: str):
	user = _authorized(property, write=True)
	with _atomic():
		_lock(property)
		doc, folio = _owned(property, charge_key, user)
		from kamra.counter_reversal import cancel_counter_bill
		from kamra.public_api import GUEST_AGENT

		if len(folio.charges) != 2:
			with act_as(GUEST_AGENT):
				cancel_counter_bill(folio.name, "Stay service cancellation " + doc.charge_key)
		return _result(*_owned(property, charge_key, user))


def _transfer_result(doc, moved, funding):
	return {
		**_stamp(),
		"property": doc.property,
		"charge_key": doc.charge_key,
		"stay_order_reference": doc.stay_order_reference,
		"source_id": funding.source_id,
		"transfer": moved.name,
		"reversal_of": moved.reversal_of or "",
		"request_digest": moved.request_digest,
		"amount_minor": int(moved.amount_minor) * (-1 if moved.reversal_of else 1),
		"currency": moved.currency,
		"folio": doc.folio,
		"status": "posted",
	}


def _owned_transfer(doc, name, user):
	moved = frappe.get_doc("Prepaid Credit Transfer", name, for_update=True)
	if moved.property != doc.property or moved.target_folio != doc.folio or moved.currency != doc.currency:
		frappe.throw("Allocation does not belong to this service supply.", frappe.PermissionError)
	name = frappe.db.get_value(
		"Stay Prepaid Funding",
		{"folio": moved.source_folio, "payment_row": moved.source_payment, "source_kind": "settlement"},
		"name",
		for_update=True,
	)
	if not name:
		frappe.throw("Allocation source needs reconciliation.")
	funding = frappe.get_doc("Stay Prepaid Funding", name, for_update=True)
	funding_result(funding, doc.property, user)
	if funding.stay_order_reference != doc.stay_order_reference or funding.currency != doc.currency:
		frappe.throw("Allocation source is not this service order.", frappe.PermissionError)
	return moved, funding


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def allocate(property: str, charge_key: str, allocation_id: str, source_id: str, amount_minor):
	user = _authorized(property, write=True)
	key, amount = _uuid(allocation_id), _integer(amount_minor)
	with _atomic():
		_lock(property)
		doc, folio = _owned(property, charge_key, user)
		funding = _funding(property, user, source_id, doc.stay_order_reference)
		from kamra.public_api import GUEST_AGENT

		with act_as(GUEST_AGENT):
			result = transfer(
				property=property,
				source_folio=funding.folio,
				source_payment=funding.payment_row,
				target_folio=folio.name,
				amount_minor=amount,
				currency=doc.currency,
				idempotency_key=key,
			)
		moved, checked = _owned_transfer(doc, result["name"], user)
		return _transfer_result(doc, moved, checked)


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def release(property: str, charge_key: str, allocation_id: str, original_allocation_id: str, amount_minor):
	user = _authorized(property, write=True)
	key, original, amount = _uuid(allocation_id), _uuid(original_allocation_id), _integer(amount_minor)
	with _atomic():
		_lock(property)
		doc, folio = _owned(property, charge_key, user)
		moved, funding = _owned_transfer(doc, _name(property, original), user)
		if moved.reversal_of:
			frappe.throw("Release must reference an original allocation.")
		from kamra.public_api import GUEST_AGENT

		with act_as(GUEST_AGENT):
			result = transfer(
				property=property,
				source_folio=funding.folio,
				source_payment=funding.payment_row,
				target_folio=folio.name,
				amount_minor=amount,
				currency=doc.currency,
				idempotency_key=key,
				reversal_of=moved.name,
			)
		released, checked = _owned_transfer(doc, result["name"], user)
		return _transfer_result(doc, released, checked)


@frappe.whitelist(methods=["GET"])
@require_perm("Kamra Service Account", "read")
def allocations(property: str, charge_key: str):
	user = _authorized(property)
	with _atomic():
		_lock(property)
		doc, folio = _owned(property, charge_key, user)
		rows = frappe.get_all(
			"Prepaid Credit Transfer",
			filters={"target_folio": folio.name},
			fields=["name"],
			order_by="creation asc, name asc",
			limit_page_length=2001,
		)
		if len(rows) > 2000:
			frappe.throw("Service allocation history requires bounded reconciliation.")
		results = []
		for row in rows:
			moved, funding = _owned_transfer(doc, row.name, user)
			results.append(_transfer_result(doc, moved, funding))
		return {
			**_stamp(),
			"property": property,
			"charge_key": doc.charge_key,
			"stay_order_reference": doc.stay_order_reference,
			"folio": folio.name,
			"complete": True,
			"allocations": results,
		}
