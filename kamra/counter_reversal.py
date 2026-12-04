"""Bounded canonical reversal of an open standalone Counter supply.

These helpers are internal, not whitelisted. A connector must independently
prove its owned sale and completed external refund before calling them. They
record accounting only and never execute a payment or issue/cancel an invoice.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal

import frappe

from kamra.authz import assert_property_access, require_perm
from kamra.counter_income import _charge_source_signature, _post_only, _text, counter_receipt_transaction
from kamra.ota_finance_money import amount as money_text
from kamra.ota_finance_money import money

_CANCEL: ContextVar[str | None] = ContextVar("counter_cancel_folio", default=None)
_REFUND: ContextVar[str | None] = ContextVar("counter_refund_folio", default=None)


@contextmanager
def _scope(variable, folio):
	token = variable.set(folio)
	try:
		yield
	finally:
		variable.reset(token)


def validate_reversal(doc, old):
	"""Retain one original supply, with at most one exact signed inverse."""
	if len(doc.charges) not in (1, 2):
		frappe.throw("Counter bills retain one supply and at most one canonical reversal.")
	base = doc.charges[0]
	if old:
		current = {row.name: row for row in doc.charges}
		for row in old.charges:
			if row.name not in current or _charge_source_signature(
				current[row.name]
			) != _charge_source_signature(row):
				frappe.throw("Recorded Counter charges and reversals are immutable.")
	if len(doc.charges) == 1:
		return False
	row = doc.charges[1]
	existing = old and any(c.name == row.name for c in old.charges)
	if not existing and _CANCEL.get() != doc.name:
		frappe.throw(
			"Reverse Counter supplies through the canonical cancellation helper.", frappe.PermissionError
		)
	if (
		row.reversal_of != base.name
		or row.charge_type != base.charge_type
		or row.transaction_code != base.transaction_code
		or row.get("gl_code") not in (None, "", base.get("gl_code"))
		or Decimal(str(row.qty or 0)) != Decimal(str(base.qty or 0))
		or Decimal(str(row.rate or 0)) != -Decimal(str(base.rate or 0))
		or Decimal(str(row.amount or 0)) != -Decimal(str(base.amount or 0))
		or Decimal(str(row.gst_rate or 0)) != Decimal(str(base.gst_rate or 0))
		or int(row.get("is_alcohol") or 0) != int(base.get("is_alcohol") or 0)
		or row.get("reservation")
		or row.get("corrects_row")
		or row.get("allowance_serial")
		or not row.get("void_reason")
		or not row.get("voided_by")
	):
		frappe.throw("Counter reversal must exactly invert its original supply and tax.")
	return True


def refund_scope_active(doc):
	return _REFUND.get() == doc.name


def validate_refund(doc, row):
	original = next((p for p in doc.payments if p.name == row.get("refund_of")), None)
	if (
		not refund_scope_active(doc)
		or len(doc.charges) != 2
		or original is None
		or original.payment_kind != "Payment"
		or Decimal(str(original.amount or 0)) <= 0
		or row.mode != original.mode
		or row.currency != doc.counter_currency
		or row.payment_kind != "Refund"
		or Decimal(str(row.amount or 0)) >= 0
		or row.get("fx_amount")
		or not row.get("idempotency_key")
	):
		frappe.throw("Counter refunds require a cancelled supply and the original receipt.")
	refunded = -sum(Decimal(str(p.amount or 0)) for p in doc.payments if p.get("refund_of") == original.name)
	if refunded > Decimal(str(original.amount)):
		frappe.throw("Counter refund exceeds the original receipt.")


def _owned_open(folio):
	prop = frappe.db.get_value("Folio", folio, "property")
	if not prop:
		frappe.throw("Counter folio does not exist.", frappe.DoesNotExistError)
	assert_property_access(prop)
	frappe.db.get_value("Property", prop, "name", for_update=True)
	doc = frappe.get_doc("Folio", folio, for_update=True)
	if doc.folio_type != "Counter" or doc.status != "Open" or doc.get("invoice_number"):
		frappe.throw(
			"Only an open uninvoiced Counter bill can be reversed; issued bills require Finance review."
		)
	from kamra.counter_income import assert_counter_sources

	doc.load_doc_before_save()
	assert_counter_sources(doc)
	return doc


def _reversal_result(doc):
	return {"folio": doc.name, "reversal": doc.charges[1].name, "balance": doc.balance}


@require_perm("Folio", "bill")
def cancel_counter_bill(folio: str, reason: str):
	_post_only()
	reason = _text(reason, "Cancellation reason")
	doc = _owned_open(folio)
	if len(doc.charges) == 2:
		if doc.charges[1].void_reason != reason:
			frappe.throw("Counter cancellation already has different evidence.")
		return {**_reversal_result(doc), "idempotent_replay": 1}
	with counter_receipt_transaction(doc), _scope(_CANCEL, doc.name):
		from kamra.folio import void_charge

		result = void_charge(doc.name, doc.charges[0].name, reason)
		refreshed = frappe.get_doc("Folio", doc.name)
		from kamra.ledger import _original_charge_entry

		original = _original_charge_entry(doc.name, doc.charges[0].name)
		entries = frappe.get_all(
			"Folio Ledger Entry",
			filters={"source_doctype": "Folio Charge", "source_name": result["reversal"]},
			fields=["property", "folio", "ledger", "debit", "credit", "reversal_of", "transaction_code"],
		)
		if (
			original is None
			or len(entries) != 1
			or entries[0].folio != doc.name
			or entries[0].property != doc.property
			or entries[0].ledger != "Guest"
			or entries[0].reversal_of != original.name
			or entries[0].transaction_code != doc.charges[0].transaction_code
			or Decimal(str(entries[0].debit)) != 0
			or Decimal(str(entries[0].credit)) != Decimal(str(doc.grand_total))
			or Decimal(str(refreshed.grand_total)) != 0
		):
			frappe.throw("Counter cancellation ledger is incomplete; retry after reconciliation.")
		return _reversal_result(refreshed)


@require_perm("Folio", "bill")
def refund_counter_payment(folio: str, payment_row: str, amount, reason: str, idempotency_key: str):
	"""Post independently completed returned funds once; never move money."""
	_post_only()
	reason, key = _text(reason, "Refund reason"), _text(idempotency_key, "Refund key")
	value = money(amount)
	if value <= 0:
		frappe.throw("Refund amount must be positive.")
	doc = _owned_open(folio)
	original = next((p for p in doc.payments if p.name == payment_row), None)
	if len(doc.charges) != 2 or original is None or original.payment_kind != "Payment":
		frappe.throw("Cancel the original Counter supply before recording a returned receipt.")
	prior = next((p for p in doc.payments if p.idempotency_key == key), None)
	if prior:
		if (
			prior.payment_kind != "Refund"
			or prior.refund_of != payment_row
			or prior.mode != original.mode
			or prior.currency != doc.counter_currency
			or money_text(-Decimal(str(prior.amount))) != money_text(value)
			or prior.reference != reason
		):
			frappe.throw("Counter refund key already belongs to different evidence.")
		return {"ok": True, "refund": prior.name, "balance": doc.balance, "idempotent_replay": 1}
	with counter_receipt_transaction(doc), _scope(_REFUND, doc.name):
		from kamra.api import refund_folio_payment

		result = refund_folio_payment(
			doc.name,
			amount=float(value),
			mode=original.mode,
			reason=reason,
			payment_row=payment_row,
			idempotency_key=key,
		)
		rows = frappe.get_all(
			"Folio Ledger Entry",
			filters={"source_doctype": "Folio Payment", "source_name": result.get("refund")},
			fields=["property", "folio", "ledger", "debit", "credit"],
		)
		if (
			len(rows) != 1
			or rows[0].property != doc.property
			or rows[0].folio != doc.name
			or rows[0].ledger != "Guest"
			or Decimal(str(rows[0].debit)) != value
			or Decimal(str(rows[0].credit)) != 0
		):
			frappe.throw("Counter refund ledger is incomplete; retry after reconciliation.")
		return result
