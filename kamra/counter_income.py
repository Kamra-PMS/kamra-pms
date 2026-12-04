"""Standalone incidental-income bills on the existing folio/cashier ledger.

Creation posts a charge only. Staff record money received later through the
ordinary Billing payment endpoint; no bank or payment execution exists here.
"""

from __future__ import annotations

import json
import unicodedata
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal

import frappe
from frappe.utils import now_datetime

from kamra.authz import assert_property_access, require_perm
from kamra.business_date import get_business_date
from kamra.ota_finance_money import aggregate_amount, amount as money_text, currency_for, digest, money

_ALLOWED_TYPES = frozenset({"Laundry", "Food & Beverage", "Minibar", "Spa", "Taxi", "Misc"})
_BLOCKED_GROUPS = frozenset({"rooms", "room", "payment", "adjustment", "tax", "package", "opening balance", "levies"})
_CREATE_FOLIO: ContextVar[str | None] = ContextVar("counter_income_create_folio", default=None)
_RECEIPT_FOLIO: ContextVar[str | None] = ContextVar("counter_income_receipt_folio", default=None)
_SOURCE_FIELDS = ("counter_request_hash", "counter_payload_hash", "counter_source", "counter_currency", "counter_business_date")


def _text(value, label: str, *, required: bool = True, limit: int = 140) -> str | None:
	if value in (None, "") and not required:
		return None
	if not isinstance(value, str) or not value.strip() or len(value) > limit:
		frappe.throw(f"{label} is required and must contain at most {limit} characters.")
	if value != value.strip() or any(unicodedata.category(c).startswith("C") for c in value):
		frappe.throw(f"{label} must be plain text without surrounding whitespace or control characters.")
	return value


def _post_only() -> None:
	request = getattr(frappe.local, "request", None)
	if request is not None and request.method != "POST":
		frappe.throw("Counter income changes require POST.", frappe.PermissionError)


def _counter_currency(property: str, *, for_update: bool = False) -> str:
	currency = currency_for(property, for_update=for_update)
	query = ("SELECT counter_currency FROM `tabFolio` WHERE property = %s AND folio_type = 'Counter' FOR UPDATE"
	         if for_update else
	         "SELECT counter_currency FROM `tabFolio` WHERE property = %s AND folio_type = 'Counter'")
	rows = frappe.db.sql(query, (property,), as_dict=True)
	if any(row.counter_currency != currency for row in rows):
		frappe.throw("Existing Counter source currency differs from the property home currency; review the currency change.")
	return currency


def _category_allowed(code, property: str) -> bool:
	return (not int(code.get("disabled") or 0) and code.get("property") in (None, "", property)
	        and code.get("txn_type") == "Revenue" and code.get("charge_type") in _ALLOWED_TYPES
	        and bool(code.get("revenue_group"))
	        and code.get("revenue_group").strip().casefold() not in _BLOCKED_GROUPS
	        and not code.get("payment_mode"))


def _category(name: str, property: str):
	code = frappe.get_doc("Transaction Code", name, for_update=True)
	if not _category_allowed(code, property):
		frappe.throw("Choose an active incidental Revenue category at this property or a global category. Room, payment and adjustment categories are not supported.")
	return code


def _rate(value) -> Decimal:
	rate = money(value)
	if rate > 100:
		frappe.throw("Tax rate must be between zero and one hundred percent.")
	return rate


def _recalculate_counter(doc) -> None:
	"""Reuse the established calculator's conditional Counter cents policy."""
	from kamra.folio import _recalculate
	_recalculate(doc)


def _source(doc) -> dict:
	try:
		source = json.loads(doc.counter_source or "")
	except (TypeError, ValueError):
		frappe.throw("Counter source evidence is missing or invalid.")
	if not isinstance(source, dict) or source.get("version") != 1:
		frappe.throw("Counter source evidence is missing or invalid.")
	return source


def _payment_signature(payment) -> dict:
	return {key: str(payment.get(key) or "") for key in (
		"name", "posting_date", "payment_kind", "mode", "amount", "currency", "fx_amount", "exchange_rate",
		"reference", "card_network", "card_last4", "transaction_code", "gl_code", "refund_of", "idempotency_key",
	)}


def _charge_source_signature(charge) -> dict:
	out = {field: str(charge.get(field) or "") for field in (
		"name", "posting_date", "stay_date", "charge_type", "transaction_code", "gl_code", "description",
		"corrects_row", "idempotency_key", "allowance_serial", "reservation", "reversal_of", "void_reason", "voided_by",
	)}
	for field in ("qty", "rate", "amount", "gst_rate", "auto_posted", "is_alcohol"):
		out[field] = format(Decimal(str(charge.get(field) or 0)).normalize(), "f")
	return out


def assert_counter_sources(doc) -> None:
	"""Folio.validate seam: immutable counter supply, append-only real receipts."""
	old = doc.get_doc_before_save() if not doc.is_new() else None
	counter = doc.get("folio_type") == "Counter" or bool(doc.get("counter_request_hash"))
	was_counter = old and (old.get("folio_type") == "Counter" or old.get("counter_request_hash"))
	if not counter and not was_counter:
		return
	if doc.is_new() and _CREATE_FOLIO.get() != doc.name:
		frappe.throw("Create Counter bills through the incidental-income workflow.", frappe.PermissionError)
	if (doc.folio_type != "Counter" or doc.get("reservation") or doc.get("guest") or doc.get("group_booking")
		or doc.get("company") or doc.get("bill_to_company")):
		frappe.throw("A Counter bill is standalone and cannot be moved to a stay, guest, company or group.")
	if old:
		for field in ("property", "folio_type", "bill_to_name", "guest_name", "opened_on", *_SOURCE_FIELDS):
			if str(doc.get(field) or "") != str(old.get(field) or ""):
				frappe.throw("Counter bill source evidence and buyer are immutable.")
	source = _source(doc)
	if (source.get("currency") != doc.counter_currency
		or source.get("business_date") != str(doc.counter_business_date)
		or source.get("bill_to_name") != (doc.get("bill_to_name") or None)
		or doc.get("guest_name") != (source.get("bill_to_name") or "Counter customer")):
		frappe.throw("Counter source currency, date and buyer must agree with the bill.")
	if currency_for(doc.property) != doc.counter_currency:
		frappe.throw("Counter bill currency differs from the current property currency; review before recording money.")
	from kamra.counter_reversal import refund_scope_active, validate_refund, validate_reversal
	cancelled = validate_reversal(doc, old)
	charge = doc.charges[0]
	if (charge.charge_type != source.get("charge_type") or charge.transaction_code != source.get("income_category")
		or (charge.get("gl_code") or "") != (source.get("gl_code") or "")
		or charge.description != source.get("description") or str(charge.posting_date) != source.get("business_date")
		or money_text(charge.amount) != source.get("amount") or money_text(charge.rate) != source.get("amount")
		or Decimal(str(charge.qty or 0)) != 1 or money_text(charge.gst_rate) != source.get("tax_rate")
		or charge.get("reservation") or charge.get("reversal_of") or charge.get("corrects_row")
		or charge.get("voided_by") or charge.get("allowance_serial")
		or int(charge.get("is_alcohol") or 0) != source.get("is_alcohol", 0)):
		frappe.throw("Counter income description, category, amount and tax source cannot be edited or replaced.")
	if old and _charge_source_signature(charge) != _charge_source_signature(old.charges[0]):
		frappe.throw("The posted Counter charge source and classification cannot be replaced or changed.")
	_recalculate_counter(doc)
	if (aggregate_amount(Decimal(str(charge.gst_amount))) != source.get("tax_amount")
		or aggregate_amount(Decimal(str(charge.total))) != source.get("grand_total")
		or (cancelled and Decimal(str(doc.grand_total)) != 0)):
		frappe.throw("Counter source totals do not agree with the posted supply.")
	old_payments = {p.name: p for p in old.payments} if old else {}
	current = {p.name: p for p in doc.payments}
	for name, payment in old_payments.items():
		if name not in current or _payment_signature(current[name]) != _payment_signature(payment):
			frappe.throw("Recorded Counter receipts are immutable; use reviewed correction evidence.")
	added = [p for p in doc.payments if p.name not in old_payments]
	if added and _RECEIPT_FOLIO.get() != doc.name and not refund_scope_active(doc):
		frappe.throw("Record actual Counter money through Billing after staff confirmation; direct resource payments are blocked.", frappe.PermissionError)
	for payment in added:
		if payment.payment_kind == "Refund":
			validate_refund(doc, payment)
			continue
		if (payment.payment_kind != "Payment" or payment.mode in ("OTA Prepaid", "Company Credit", "Foreign Cash")
			or payment.currency != doc.counter_currency or money(payment.amount) <= 0
			or money(payment.get("fx_amount") or 0) != 0 or payment.get("refund_of")):
			frappe.throw("Counter receipts must be positive ordinary payments in the bill's home currency.")
	if Decimal(str(doc.balance)) < 0 and not cancelled:
		frappe.throw("Counter receipts cannot exceed the outstanding bill balance.")
	if doc.status == "Closed" and Decimal(str(doc.balance)) != 0:
		frappe.throw("Settle the Counter bill before closing it.")


@contextmanager
def counter_receipt_transaction(doc):
	"""Keep the existing Counter receipt projection, till and ledger atomic."""
	if doc.get("folio_type") != "Counter":
		yield
		return
	savepoint = "counter_receipt_" + digest({"folio": doc.name})[:16]
	frappe.db.savepoint(savepoint)
	try:
		yield
	except frappe.QueryDeadlockError:
		# The database may have rolled back the entire transaction already.
		# Let the request retry its unchanged key in a fresh transaction.
		raise
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		raise


@contextmanager
def counter_receipt_scope(folio: str):
	token = _RECEIPT_FOLIO.set(folio)
	try:
		yield
	finally:
		_RECEIPT_FOLIO.reset(token)


def _receipt_payload(doc, mode, value, kind, currency, reference, card_network, card_last4) -> dict:
	_post_only()
	if kind != "Payment":
		frappe.throw("Counter bills accept Payment only; advances and security deposits belong to stays.")
	home = currency_for(doc.property)
	if home != doc.counter_currency or currency not in (None, "", home):
		frappe.throw("Counter receipts require the bill's exact home currency; FX is not supported.")
	if mode in ("OTA Prepaid", "Company Credit", "Foreign Cash"):
		frappe.throw("Counter bills require an actual ordinary payment mode.")
	from kamra.localization import assert_payment_mode
	assert_payment_mode(doc.property, mode)
	paid = money(value)
	if paid <= 0:
		frappe.throw("Receipt amount must be positive.")
	ref = _text(reference, "Receipt reference", required=False)
	if mode != "Card" and (card_network or card_last4):
		frappe.throw("Card metadata is only accepted for a Card receipt.")
	from kamra.card_network import clean
	network, last4 = clean(mode, card_network, card_last4)
	return {"mode": mode, "amount": money_text(paid), "payment_kind": kind, "currency": home,
	        "reference": ref, "card_network": network, "card_last4": last4}


def assert_counter_replay(doc, mode, amount, kind="Payment", currency=None, reference=None,
                          idempotency_key=None, card_network=None, card_last4=None) -> bool:
	if doc.get("folio_type") != "Counter":
		return False
	payload = _receipt_payload(doc, mode, amount, kind, currency, reference, card_network, card_last4)
	key = _text(idempotency_key, "Receipt idempotency key")
	prior = next((p for p in doc.payments if key and p.get("idempotency_key") == key), None)
	if not prior:
		return False
	original = {field: prior.get(field) or None for field in ("mode", "payment_kind", "currency", "reference", "card_network", "card_last4")}
	original["amount"] = money_text(prior.amount)
	if original != payload:
		frappe.throw("This Counter receipt idempotency key already belongs to a different payment payload.")
	return True


def assert_counter_receipt(doc, mode, amount, kind="Payment", currency=None, reference=None,
                           idempotency_key=None, card_network=None, card_last4=None) -> None:
	if doc.get("folio_type") != "Counter":
		return
	if assert_counter_replay(doc, mode, amount, kind, currency, reference, idempotency_key, card_network, card_last4):
		return
	payload = _receipt_payload(doc, mode, amount, kind, currency, reference, card_network, card_last4)
	if doc.status != "Open" or money(payload["amount"]) > Decimal(str(doc.balance)):
		frappe.throw("Counter receipt exceeds the positive outstanding open-bill balance.")


@frappe.whitelist()
@require_perm("Folio", "bill")
def counter_income_categories(property: str):
	assert_property_access(property)
	currency = _counter_currency(property)
	from kamra.localization import pack_for
	rates = [money_text(_rate(value)) for value in pack_for(property).tax_rate_options(property)]
	from kamra.api import _resolve_charge_gst
	rows = frappe.get_all("Transaction Code", filters={"disabled": 0, "txn_type": "Revenue"},
	                      fields=["name", "description", "property", "txn_type", "disabled", "charge_type", "revenue_group", "default_tax_rate", "gl_code", "payment_mode", "is_alcohol"],
	                      order_by="code asc", limit_page_length=0)
	return {"currency": currency, "tax_rates": rates, "rows": [
		{"name": code.name, "description": code.description, "charge_type": code.charge_type,
		 "revenue_group": code.revenue_group,
		 "default_tax_rate": money_text(_rate(_resolve_charge_gst(property, code.charge_type, code.description,
		     int(code.is_alcohol or 0), float(_rate(code.default_tax_rate or 0))))), "gl_code": code.gl_code}
		for code in rows if _category_allowed(code, property)
	]}


def _bill_result(doc, *, replay: bool = False) -> dict:
	source = _source(doc)
	return {**source, "folio": doc.name, "folio_type": "Counter", "property": doc.property,
	        "balance": aggregate_amount(Decimal(str(doc.balance))), "status": doc.status,
	        "receipt_recorded": bool(doc.payments), **({"idempotent_replay": 1} if replay else {})}


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def create_counter_bill(property: str, description: str, amount, income_category: str, idempotency_key: str,
                        bill_to_name: str | None = None, tax_rate=None):
	"""Post one counter supply charge; receiving money is a separate staff action."""
	_post_only()
	assert_property_access(property)
	description = _text(description, "Income description")
	category_name = _text(income_category, "Income category")
	buyer = _text(bill_to_name, "Bill to name", required=False)
	key = _text(idempotency_key, "Idempotency key")
	base = money(amount)
	if base <= 0:
		frappe.throw("Income amount must be positive.")
	input_rate = None if tax_rate in (None, "") else _rate(tax_rate)
	payload = {"property": property, "description": description, "amount": money_text(base),
	           "income_category": category_name, "bill_to_name": buyer,
	           "tax_rate": None if input_rate is None else money_text(input_rate)}
	request_hash, payload_hash = digest({"property": property, "key": key}), digest(payload)
	if not frappe.db.get_value("Property", property, "name", for_update=True):
		frappe.throw("Property does not exist.")
	prior = frappe.db.get_value("Folio", {"counter_request_hash": request_hash}, "name", for_update=True)
	if prior:
		doc = frappe.get_doc("Folio", prior, for_update=True)
		if doc.property != property or doc.counter_payload_hash != payload_hash:
			frappe.throw("This Counter idempotency key already belongs to a different bill payload.")
		return _bill_result(doc, replay=True)
	currency = _counter_currency(property, for_update=True)
	code = _category(category_name, property)
	provided = input_rate if input_rate is not None else _rate(code.default_tax_rate or 0)
	from kamra.api import _check_charge_amount_and_tax, _resolve_charge_gst
	_check_charge_amount_and_tax(property, base, provided)
	resolved = _rate(_resolve_charge_gst(property, code.charge_type, description, int(code.is_alcohol or 0), float(provided)))
	_check_charge_amount_and_tax(property, base, resolved)
	name = "FOLIO-COUNTER-" + request_hash[:32]
	bd = get_business_date(property)
	doc = frappe.get_doc({"doctype": "Folio", "name": name, "property": property, "folio_type": "Counter",
	                      "bill_to_name": buyer, "guest_name": buyer or "Counter customer", "status": "Open",
	                      "opened_on": now_datetime(), "counter_request_hash": request_hash,
	                      "counter_payload_hash": payload_hash, "counter_currency": currency, "counter_business_date": bd})
	# An explicit deterministic name does not mark a get_doc(dict) object
	# new. The established save_folio dispatches by is_new(), so preserve
	# the new-document state before its first insert.
	doc.set("__islocal", 1)
	doc.flags.name_set = True
	doc.append("charges", {"posting_date": bd, "charge_type": code.charge_type, "transaction_code": code.name,
	                       "gl_code": code.gl_code, "description": description, "qty": 1, "rate": float(base),
	                       "amount": float(base), "gst_rate": float(resolved), "is_alcohol": int(code.is_alcohol or 0)})
	_recalculate_counter(doc)
	source = {"version": 1, **payload, "category_label": code.description, "revenue_group": code.revenue_group,
	          "gl_code": code.gl_code, "charge_type": code.charge_type, "is_alcohol": int(code.is_alcohol or 0), "tax_rate": money_text(resolved),
	          "tax_amount": aggregate_amount(Decimal(str(doc.tax_total))), "grand_total": aggregate_amount(Decimal(str(doc.grand_total))),
	          "currency": currency, "business_date": bd, "tax_rounding": "HALF_UP cents",
	          "posted_by": frappe.session.user, "posted_at": str(now_datetime())}
	doc.counter_source = json.dumps(source, ensure_ascii=False, sort_keys=True)
	savepoint = "counter_income_" + request_hash[:16]
	frappe.db.savepoint(savepoint)
	try:
		from kamra.ledger import save_folio
		token = _CREATE_FOLIO.set(name)
		try:
			save_folio(doc)
		finally:
			_CREATE_FOLIO.reset(token)
		charge = doc.charges[0]
		entries = frappe.get_all("Folio Ledger Entry", filters={"source_doctype": "Folio Charge", "source_name": charge.name},
		                         fields=["property", "folio", "ledger", "debit", "credit", "transaction_code"])
		if (len(entries) != 1 or entries[0].property != property or entries[0].folio != doc.name
			or entries[0].ledger != "Guest" or entries[0].transaction_code != code.name
			or Decimal(str(entries[0].debit)) != Decimal(source["grand_total"]) or Decimal(str(entries[0].credit)) != 0):
			frappe.throw("Counter charge ledger evidence is incomplete; the bill was not created. Retry after reviewing the ledger error.")
		return _bill_result(doc)
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		raise
