"""Manual payout requests reuse AP without posting or transferring money.

The request and payment keys are replay guards; parent locks serialize partial
payments. Guest refunds are reference-only and never mutate a folio/deposit.
"""
from __future__ import annotations

import base64
import hashlib
import json
import posixpath
import uuid
from urllib.parse import unquote, urlsplit
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation

import frappe
from frappe import _
from frappe.utils import cint, getdate, get_url, now_datetime, nowdate
from kamra.authz import require_perm

BILL = "Vendor Bill"
SCOPE = {"bill": BILL}
RECIPIENT_TYPES = ("Technician", "Housekeeper", "Guest", "Other")
CURRENCIES = ("THB", "USD", "EUR", "GBP", "JPY", "SGD", "AUD", "CNY", "INR")
PAYMENT_MODES = ("Bank Transfer", "Cash", "Cheque", "Other")
STATUSES = ("Awaiting Approval", "Approved", "Part Paid", "Paid", "Cancelled")
_TOKEN = object()
_FILE_WRITE = ContextVar("manual_payout_file_write", default=False)
_REQUEST_FIELDS = ("property", "is_manual_payout", "recipient_type", "recipient_name",
 "currency", "source_reference", "source_doctype", "source_name", "reference_only",
 "request_key", "request_fingerprint", "source_reference_key", "description", "expense_category", "amount",
 "tax_rate", "bill_date", "due_date", "entered_by", "vendor")
_PAYMENT_FIELDS = ("name", "payment_date", "amount", "mode", "reference", "paid_by",
 "payment_key", "payment_fingerprint", "payment_reference_key", "evidence_file", "recorded_on")


def _deny(message="Manual payout access is not authorized."):
	frappe.throw(_(message), frappe.PermissionError)


def _get(doc, field, default=None):
	value = doc.get(field) if hasattr(doc, "get") else getattr(doc, field, None)
	return default if value is None else value


def _text(value, label, limit=140):
	value = str(value or "").strip()
	if not value or len(value) > limit:
		frappe.throw(_("{0} is required and must be at most {1} characters.").format(label, limit))
	return value


def money(value, currency="THB"):
	"""Exact minor units; non-finite or invalid input never silently becomes zero."""
	try:
		amount = Decimal(str(value))
		unit = Decimal("1") if currency == "JPY" else Decimal("0.01")
		if not amount.is_finite() or amount <= 0 or amount > Decimal("999999999999.99") \
				or amount != amount.quantize(unit):
			raise InvalidOperation
		return amount.quantize(unit)
	except (InvalidOperation, ValueError, TypeError):
		frappe.throw(_("Enter a positive amount in the currency's minor units."))


def fingerprint(values):
	return hashlib.sha256(json.dumps(values, sort_keys=True, separators=(",", ":"),
	 ensure_ascii=True, default=str).encode()).hexdigest()


def scoped_key(property, key):
	return fingerprint(["manual-payout-v1", property, _text(key, "Request key", 140)])


def _financial_approver(user=None):
	# Operational/work-order permissions never imply financial approval.
	return bool({"Finance", "Hotel Admin"} & set(frappe.get_roles(user or frappe.session.user)))


def _grants(user, doctype):
	rows = frappe.get_all("User Permission", filters={"user": user, "allow": doctype},
	 fields=["for_value", "applicable_for", "apply_to_all_doctypes"])
	return {_get(r, "for_value") for r in rows if _get(r, "for_value") and
	 (doctype == "PMS Company" or _get(r, "apply_to_all_doctypes") or _get(r, "applicable_for") in (None, "", BILL))}


def assert_scope(property, user=None, lock=False):
	"""Explicit Property authorization, even on legacy permissive sites."""
	user = user or frappe.session.user
	prop = frappe.db.get_value("Property", property, ["name", "company", "disabled"], as_dict=True, for_update=lock)
	if not prop or cint(_get(prop, "disabled")) or user == "Guest":
		_deny()
	# Every identity needs an explicit grant; IT roles do not bypass tenant scope.
	if property not in _grants(user, "Property"):
		_deny("An explicit Property permission is required for manual payouts.")
	companies = _grants(user, "PMS Company")
	if companies and _get(prop, "company") not in companies:
		_deny()
	return prop


def _source(property, recipient_type, doctype, name, reference_only):
	doctype, name = str(doctype or "").strip(), str(name or "").strip()
	if recipient_type == "Guest":
		if not cint(reference_only) or doctype not in ("Folio", "Reservation") or not name:
			frappe.throw(_("Guest refunds require a Folio or Reservation reference and reference-only acknowledgement."))
	elif doctype or name or cint(reference_only):
		frappe.throw(_("Only guest refunds use a reference-only Folio or Reservation link."))
	if doctype and frappe.db.get_value(doctype, name, "property") != property:
		_deny("The refund source must belong to this Property.")
	return doctype or None, name or None


def _refund_source(property, doctype, name):
	# A stay's Folio and Reservation are aliases for duplicate-request checks.
	if doctype == "Folio":
		reservation = frappe.db.get_value("Folio", name, "reservation")
		if reservation:
			if frappe.db.get_value("Reservation", reservation, "property") != property:
				_deny("The refund source has inconsistent Property links.")
			return ("Reservation", reservation)
	return (doctype, name)


def _bill(bill, lock=False):
	doc = frappe.get_doc(BILL, bill, for_update=lock)
	if not cint(doc.get("is_manual_payout")):
		frappe.throw(_("This record is not a manual payout request."))
	assert_scope(doc.property)
	return doc


def reject_legacy(doc):
	if cint(doc.get("is_manual_payout")):
		_deny("Use Manual payouts to access this request.")


def _allowed(ptype):
	return bool(frappe.has_permission(BILL, ptype, ignore_share_permissions=True))


def _row(doc):
	return {"name": doc.name, "recipient_type": doc.recipient_type,
	 "recipient_name": doc.recipient_name, "description": doc.description,
	 "expense_category": doc.expense_category, "total": float(doc.total),
	 "paid": float(doc.paid), "outstanding": float(doc.outstanding),
	 "currency": doc.currency, "status": doc.status, "source_reference": doc.source_reference,
	 "source_doctype": doc.source_doctype, "source_name": doc.source_name,
	 "reference_only": cint(doc.reference_only), "entered_by": doc.entered_by,
	 "approved_by": doc.approved_by, "approved_on": str(doc.approved_on) if doc.approved_on else None,
	 "creation": str(doc.creation),
	 "can_approve": _financial_approver() and _allowed("approve_bills") and doc.status == "Awaiting Approval" and doc.entered_by != frappe.session.user,
	 "can_pay": _financial_approver() and _allowed("pay_bills") and doc.status in ("Approved", "Part Paid"),
	 "can_cancel": _financial_approver() and _allowed("pay_bills") and not doc.payments and doc.status not in ("Paid", "Cancelled")}


def _audit(doc):
	rows = [{"event": "Requested", "actor": doc.entered_by, "on": str(doc.creation)}]
	if doc.approved_by:
		rows.append({"event": "Approved", "actor": doc.approved_by, "on": str(doc.approved_on)})
	rows.extend({"event": "Payment recorded", "actor": p.paid_by, "on": str(p.recorded_on),
	 "amount": float(p.amount)} for p in doc.payments)
	if doc.status == "Cancelled":
		rows.append({"event": "Cancelled", "actor": doc.cancelled_by, "on": str(doc.cancelled_on)})
	return rows


def _log(doc, action, amount=None):
	from kamra.savings import log_action
	log_action("manual_payout_" + action, BILL, doc.name, doc.property,
	 rationale=f"{doc.status}; {amount if amount is not None else doc.total} {doc.currency}")


def _save(doc, operation, new=False):
	doc.flags.manual_payout_token, doc.flags.manual_payout_operation = _TOKEN, operation
	try:
		return doc.insert(ignore_permissions=True) if new else doc.save(ignore_permissions=True)
	finally:
		doc.flags.manual_payout_token = doc.flags.manual_payout_operation = None


@frappe.whitelist(methods=["POST"])
@require_perm(BILL, "enter_bills")
def create_request(property: str, recipient_type: str, recipient_name: str, reason: str,
 expense_category: str, amount, currency: str, source_reference: str,
 request_key: str, source_doctype=None, source_name=None, reference_only=0):
	from kamra.payables import EXPENSE_CATEGORIES
	assert_scope(property)
	if recipient_type not in RECIPIENT_TYPES or expense_category not in EXPENSE_CATEGORIES:
		frappe.throw(_("Choose a supported recipient type and expense category."))
	currency = str(currency or "").strip().upper()
	if currency not in CURRENCIES or not frappe.db.exists("Currency", currency):
		frappe.throw(_("Choose a supported currency."))
	value = money(amount, currency)
	doctype, name = _source(property, recipient_type, source_doctype, source_name, reference_only)
	values = {"recipient_type": recipient_type, "recipient_name": _text(recipient_name, "Recipient"),
	 "description": _text(reason, "Reason", 1000), "expense_category": expense_category,
	 "amount": str(value), "currency": currency, "source_reference": _text(source_reference, "Source document reference"),
	 "source_doctype": doctype, "source_name": name, "reference_only": 1 if recipient_type == "Guest" else 0,
	 "entered_by": frappe.session.user}
	key, digest = scoped_key(property, request_key), fingerprint(values)
	source_key = fingerprint([property, values["source_reference"].casefold()])
	assert_scope(property, lock=True)
	existing = frappe.db.get_value(BILL, {"property": property, "request_key": key}, "name")
	if existing:
		doc = _bill(existing)
		if doc.request_fingerprint != digest:
			frappe.throw(_("This request key was already used with different details."))
		return _row(doc)
	if frappe.db.exists(BILL, {"property": property, "is_manual_payout": 1,
	 "source_reference_key": source_key, "status": ("!=", "Cancelled")}):
		frappe.throw(_("A payout request already uses this source document reference."))
	if doctype:
		canonical_source = _refund_source(property, doctype, name)
		prior_sources = frappe.get_all(BILL, filters={"property": property, "is_manual_payout": 1,
		 "recipient_type": "Guest", "status": ("!=", "Cancelled")},
		 fields=["source_doctype", "source_name"], limit_page_length=0)
		if any(_refund_source(property, _get(r, "source_doctype"), _get(r, "source_name")) == canonical_source for r in prior_sources):
			frappe.throw(_("A manual refund request already references this stay. Review it instead of creating another."))
	doc = frappe.get_doc({"doctype": BILL, "property": property, "is_manual_payout": 1,
	 **values, "amount": float(value), "vendor_name": values["recipient_name"],
	 "request_key": key, "request_fingerprint": digest, "source_reference_key": source_key, "tax_rate": 0,
	 "bill_date": nowdate(), "due_date": nowdate(), "status": "Awaiting Approval"})
	_save(doc, "create", new=True)
	_log(doc, "requested")
	return _row(doc)


@frappe.whitelist()
@require_perm(BILL, "view_payables")
def list_requests(property: str, status: str = "all"):
	from kamra.payables import EXPENSE_CATEGORIES
	assert_scope(property)
	filters = {"property": property, "is_manual_payout": 1}
	if status != "all":
		if status not in STATUSES:
			frappe.throw(_("Choose a valid payout status."))
		filters["status"] = status
	names = frappe.get_all(BILL, filters=filters, pluck="name", order_by="creation desc", limit_page_length=500)
	return {"requests": [_row(_bill(name)) for name in names], "categories": EXPENSE_CATEGORIES,
	 "recipient_types": RECIPIENT_TYPES, "currencies": CURRENCIES, "payment_modes": PAYMENT_MODES}


@frappe.whitelist()
@require_perm(BILL, "view_payables", scope=SCOPE)
def detail(bill: str):
	doc = _bill(bill)
	return {**_row(doc), "cancel_reason": doc.cancel_reason,
	 "payments": [{"name": p.name, "payment_date": str(p.payment_date), "amount": float(p.amount),
	 "mode": p.mode, "reference": p.reference, "paid_by": p.paid_by,
	 "recorded_on": str(p.recorded_on), "has_evidence": bool(p.evidence_file)} for p in doc.payments],
	 "audit": _audit(doc)}


@frappe.whitelist(methods=["POST"])
@require_perm(BILL, "approve_bills", scope=SCOPE)
def approve(bill: str):
	doc = _bill(bill, lock=True)
	if not _financial_approver():
		_deny("Only Finance or Hotel Admin may approve a manual payout.")
	if doc.entered_by == frappe.session.user:
		_deny("The requester cannot approve their own manual payout.")
	if doc.status != "Awaiting Approval":
		if doc.approved_by and doc.status in ("Approved", "Part Paid", "Paid"):
			return _row(doc)
		frappe.throw(_("Only a request awaiting approval can be approved."))
	doc.status, doc.approved_by, doc.approved_on = "Approved", frappe.session.user, now_datetime()
	_save(doc, "approve")
	_log(doc, "approved")
	return _row(doc)


@contextmanager
def _file_writer():
	token = _FILE_WRITE.set(True)
	try:
		yield
	finally:
		_FILE_WRITE.reset(token)


def _clean_evidence(data):
	if not isinstance(data, str) or not data.startswith(("data:image/png;base64,", "data:image/jpeg;base64,")):
		frappe.throw(_("Upload a JPG or PNG payment evidence image."))
	from kamra.id_documents import _decode, _sanitise
	try:
		return _sanitise(_decode(data))
	except frappe.ValidationError:
		frappe.throw(_("Upload a valid JPG or PNG payment proof up to 4 MB."))


def _reuse_evidence(doc, content):
	"""Reuse this bill's immutable proof only when native stored bytes match."""
	digest = hashlib.md5(content, usedforsecurity=False).hexdigest()
	matches = _proof_matches("content_hash", digest)
	if not matches:
		return
	if len(matches) != 1:
		_deny("Payment proof has another File record and cannot be reused.")
	row = matches[0]
	url = _get(row, "file_url")
	# Take current alias mutexes before inspecting any attachment. A File
	# being bound or shared elsewhere must fail closed instead of deduplicating.
	try:
		# A leading slash may itself be percent-encoded. Prefix-filtering raw
		# URLs would miss a legacy alias that native/local canonicalization uses.
		candidates = frappe.db.sql("""SELECT name, file_name, file_url, thumbnail_url,
			is_private, content_hash FROM `tabFile` WHERE name!=%s AND
			(COALESCE(file_url, '')!='' OR COALESCE(thumbnail_url, '')!=''
			OR COALESCE(file_name, '')!='' OR content_hash=%s) FOR UPDATE NOWAIT""",
			(_get(row, "name"), digest), as_dict=True)
	except (frappe.QueryTimeoutError, frappe.QueryDeadlockError):
		_proof_busy()
	for other in candidates:
		references = [_get(other, field) for field in ("file_url", "thumbnail_url")]
		if not _get(other, "file_url") and _get(other, "file_name") and "/" not in str(_get(other, "file_name")):
			prefix = "/private/files/" if cint(_get(other, "is_private")) else "/files/"
			references.append(prefix + str(_get(other, "file_name")))
		canonical = set()
		for reference in references:
			if reference:
				value = _proof_canonical_url(reference)
				if "/" not in value:
					value = ("/private/files/" if cint(_get(other, "is_private")) else "/files/") + value
				canonical.add(value)
		if _get(other, "content_hash") == digest or url in canonical:
			_deny("Payment proof has another File alias and cannot be reused.")
	assert_scope(doc.property)
	if (not cint(_get(doc, "is_manual_payout")) or not _proof_attachment(row)
	 or _get(row, "attached_to_name") != doc.name or _get(row, "attached_to_field") != "payments"
	 or not cint(_get(row, "is_private")) or _get(row, "owner") != "Administrator"
	 or not url or not str(url).startswith("/private/files/payout-") or _proof_canonical_url(url) != url
	 or _get(row, "thumbnail_url") or not any(_get(p, "evidence_file") == _get(row, "name") for p in doc.payments)):
		_deny("Payment proof is not bound to this request.")
	for doctype, name in (("File", _get(row, "name")), (BILL, doc.name)):
		if _proof_lock_value("DocShare", {"share_doctype": doctype, "share_name": name}):
			_deny("Shared payment proof cannot be reused.")
	file = frappe.get_doc("File", _get(row, "name"), for_update=True)
	if any(_get(file, field) != _get(row, field) for field in _PROOF_FILE_FIELDS):
		_deny("Payment proof changed while being read. Retry the payment.")
	if file.get_content() != content:
		_deny("Payment proof bytes do not match the recorded File.")
	# No File save/insert/owner change or rollback deletion belongs to reuse.
	return file.name


def _store_evidence(doc, clean, key):
	from frappe.utils.file_manager import save_file
	# Preserve a valid JPEG APP15 binding. File(content=...) can strip this
	# marker under the site's EXIF setting and deduplicate across properties.
	binding = fingerprint([doc.name, key]).encode("ascii")
	content = clean[:2] + b"\xff\xef" + (len(binding) + 2).to_bytes(2, "big") + binding + clean[2:]
	# Mirror the native File.save_file transformation before it can deduplicate
	# a new File onto established proof. Reuse the existing same-bill File,
	# never create an alias or relax the immutable File controller guards.
	effective = content
	if frappe.get_system_settings("strip_exif_metadata_from_uploaded_images"):
		from frappe.utils.image import strip_exif_data
		effective = strip_exif_data(content, "image/jpeg")
	existing = _reuse_evidence(doc, effective)
	if existing:
		return existing
	filename = "payout-" + uuid.uuid4().hex + ".jpg"
	_assert_new_proof_bytes(content)
	# save_file writes disk before File.insert. Register the framework's
	# shared-content-aware rollback cleanup BEFORE that write, including the
	# case where File.insert itself fails. Random names cannot overwrite.
	cleanup = frappe.get_doc({"doctype": "File", "name": "payout-cleanup-" + uuid.uuid4().hex,
	 "file_name": filename, "file_url": "/private/files/" + filename, "is_private": 1,
	 "content_hash": hashlib.md5(content, usedforsecurity=False).hexdigest(), "thumbnail_url": None})
	cleanup.flags.new_file = True
	frappe.db.after_rollback.add(cleanup.on_rollback)
	with _file_writer():
		file = save_file(fname=filename, content=content, dt=BILL, dn=doc.name,
		 df="payments", is_private=1, folder="Home/Attachments")
		frappe.db.set_value("File", file.name, "owner", "Administrator", update_modified=False)
	# Follow the actual path if the framework deduplicated an existing file.
	for field in ("name", "file_name", "file_url", "content_hash", "thumbnail_url"):
		setattr(cleanup, field, _get(file, field))
	return file.name


@frappe.whitelist(methods=["POST"])
@require_perm(BILL, "pay_bills", scope=SCOPE)
def record_payment(bill: str, amount, mode: str, reference: str, payment_date: str,
 payment_key: str, evidence_data: str):
	if not _financial_approver():
		_deny("Only Finance or Hotel Admin may record a manual payout payment.")
	property = frappe.db.get_value(BILL, bill, "property")
	assert_scope(property)
	assert_scope(property, lock=True)
	doc = _bill(bill, lock=True)
	value = money(amount, doc.currency)
	mode, reference = _text(mode, "Payment method", 40), _text(reference, "Payment reference")
	if mode not in PAYMENT_MODES:
		frappe.throw(_("Choose a supported payment method."))
	key = _text(payment_key, "Payment key", 140)
	reference_key = fingerprint([doc.property, reference.casefold()])
	paid_on = getdate(_text(payment_date, "Payment date", 10))
	if paid_on > getdate(nowdate()) or paid_on < getdate(doc.bill_date):
		frappe.throw(_("The payment date must be between the request date and today."))
	clean = _clean_evidence(evidence_data)
	digest = fingerprint({"amount": str(value), "mode": mode, "reference": reference,
	 "payment_date": str(paid_on), "evidence": hashlib.sha256(clean).hexdigest()})
	for payment in doc.payments:
		if payment.payment_key == key:
			if payment.payment_fingerprint != digest:
				frappe.throw(_("This payment key was already used with different details."))
			return _row(doc)
	if doc.status not in ("Approved", "Part Paid") or not doc.approved_by or doc.approved_by == doc.entered_by:
		frappe.throw(_("An independently approved request is required before recording payment."))
	if frappe.db.exists("Vendor Bill Payment", {"payment_reference_key": reference_key}) or \
			any(str(p.reference).strip().casefold() == reference.casefold() for p in doc.payments):
		frappe.throw(_("This payment reference is already recorded against this request."))
	remaining = Decimal(str(doc.amount)) - sum((Decimal(str(p.amount)) for p in doc.payments), Decimal(0))
	if value > remaining:
		frappe.throw(_("The payment exceeds the amount remaining on this request."))
	file = _store_evidence(doc, clean, key)
	doc.append("payments", {"payment_date": paid_on, "amount": float(value), "mode": mode,
	 "reference": reference, "paid_by": frappe.session.user, "payment_key": key,
	 "payment_fingerprint": digest, "payment_reference_key": reference_key, "evidence_file": file, "recorded_on": now_datetime()})
	_save(doc, "pay")
	_log(doc, "payment_recorded", str(value))
	return _row(doc)


@frappe.whitelist()
@require_perm(BILL, "view_payables", scope=SCOPE)
def evidence(bill: str, payment: str):
	doc = _bill(bill)
	row = next((p for p in doc.payments if p.name == payment), None)
	if not row or not row.evidence_file:
		frappe.throw(_("Payment evidence was not found."))
	file = frappe.get_doc("File", row.evidence_file)
	if not cint(file.is_private) or file.attached_to_doctype != BILL or file.attached_to_name != doc.name \
			or file.attached_to_field != "payments" or file.owner != "Administrator":
		_deny("Payment evidence is not bound to this request.")
	return {"data": "data:image/jpeg;base64," + base64.b64encode(file.get_content()).decode(), "mime_type": "image/jpeg"}


@frappe.whitelist(methods=["POST"])
@require_perm(BILL, "pay_bills", scope=SCOPE)
def cancel(bill: str, reason: str):
	doc = _bill(bill, lock=True)
	if not _financial_approver():
		_deny("Only Finance or Hotel Admin may cancel a manual payout.")
	if doc.payments or doc.status in ("Paid", "Cancelled"):
		frappe.throw(_("Only an unpaid open request can be cancelled."))
	doc.status, doc.cancel_reason = "Cancelled", _text(reason, "Cancellation reason", 500)
	doc.cancelled_by, doc.cancelled_on = frappe.session.user, now_datetime()
	_save(doc, "cancel")
	_log(doc, "cancelled")
	return _row(doc)


def validate_manual_payout(doc):
	"""Controller boundary covers raw REST/Desk and attempts to remove the flag."""
	old = doc.get_doc_before_save() if not doc.is_new() else None
	if not cint(doc.get("is_manual_payout")) and not (old and cint(old.get("is_manual_payout"))):
		return
	if _get(doc.flags, "manual_payout_token") is not _TOKEN:
		_deny("Manual payouts can only be changed through the manual payout actions.")
	operation = _get(doc.flags, "manual_payout_operation")
	assert_scope(doc.property)
	if old:
		for field in _REQUEST_FIELDS:
			if str(_get(old, field, "") or "") != str(_get(doc, field, "") or ""):
				_deny("Submitted payout request details are immutable.")
		before = list(old.payments)
		if len(doc.payments) < len(before):
			_deny("Recorded payments cannot be removed.")
		for a, b in zip(before, doc.payments):
			if any(str(_get(a, f, "") or "") != str(_get(b, f, "") or "") for f in _PAYMENT_FIELDS):
				_deny("Recorded payments cannot be edited.")
		if operation == "approve" and (not _financial_approver() or old.status != "Awaiting Approval" or doc.status != "Approved"
		 or doc.entered_by == frappe.session.user or doc.approved_by != frappe.session.user):
			_deny()
		if operation == "pay" and (not _financial_approver() or old.status not in ("Approved", "Part Paid") or not old.approved_by
		 or old.approved_by == old.entered_by or len(doc.payments) != len(before) + 1):
			_deny()
		if operation == "cancel" and (not _financial_approver() or before or doc.payments or doc.status != "Cancelled"):
			_deny()
		if operation not in ("approve", "pay", "cancel"):
			_deny()
	else:
		if operation != "create" or doc.status != "Awaiting Approval" or doc.payments \
		 or doc.entered_by != frappe.session.user or doc.approved_by:
			_deny()
	if not cint(doc.is_manual_payout) or doc.tax_rate or doc.vendor:
		_deny()
	total = money(doc.amount, doc.currency)
	paid = sum((money(p.amount, doc.currency) for p in doc.payments), Decimal(0))
	if paid > total:
		frappe.throw(_("Recorded payments exceed the approved request amount."))
	for p in doc.payments:
		if not all(_get(p, f) for f in ("payment_key", "payment_fingerprint", "reference", "mode",
		 "evidence_file", "paid_by", "recorded_on")):
			_deny("Each recorded payment requires its reference, evidence and audit details.")


def bill_has_permission(doc, ptype=None, user=None, debug=False):
	return not bool(cint(_get(doc, "is_manual_payout")))


def bill_query_conditions(user=None, doctype=None):
	return "COALESCE(`tabVendor Bill`.`is_manual_payout`, 0) = 0"


def _manual_file(doc):
	return (_get(doc, "attached_to_doctype") == BILL and
	 bool(frappe.db.get_value(BILL, _get(doc, "attached_to_name"), "is_manual_payout")))


def file_has_permission(doc, ptype=None, user=None, debug=False):
	return not _manual_file(doc)


def file_query_conditions(user=None, doctype=None):
	return ("NOT (`tabFile`.`attached_to_doctype` = 'Vendor Bill' AND EXISTS "
	 "(SELECT 1 FROM `tabVendor Bill` vb WHERE vb.`name` = `tabFile`.`attached_to_name` "
	 "AND vb.`is_manual_payout` = 1))")


_PROOF_FILE_FIELDS = ["name", "file_name", "file_url", "thumbnail_url", "content_hash",
 "attached_to_doctype", "attached_to_name", "attached_to_field", "is_private", "owner"]


def _proof_canonical_url(value):
	url = str(value or "")
	for _ in range(4):
		decoded = unquote(url)
		if decoded == url:
			break
		url = decoded
	# Match native get_full_path's same-site handling without making HTTP calls.
	site_url = str(get_url())
	if site_url and "/files/" in url and url.startswith(site_url):
		url = url.split(site_url, 1)[1]
	parts = urlsplit(url)
	return posixpath.normpath(parts.path) if not parts.scheme and not parts.netloc else url


def _proof_busy():
	frappe.throw(_("Payment proof is busy. Retry after the other operation finishes."), frappe.ValidationError)


def _proof_lock_value(doctype, filters, fields="name", as_dict=False):
	try:
		return frappe.db.get_value(doctype, filters, fields, as_dict=as_dict, for_update=True, wait=False)
	except (frappe.QueryTimeoutError, frappe.QueryDeadlockError):
		_proof_busy()


def _proof_matches(field, value):
	# Lock ALL matching File rows before inspecting attachment. This also
	# serializes a pre-binding alias instead of filtering it out of the mutex.
	try:
		return frappe.db.get_values("File", {field: value}, _PROOF_FILE_FIELDS,
		 as_dict=True, for_update=True, wait=False)
	except (frappe.QueryTimeoutError, frappe.QueryDeadlockError):
		_proof_busy()


def _proof_attachment(row):
	return (_get(row, "attached_to_doctype") == BILL and bool(cint(
	 _proof_lock_value(BILL, _get(row, "attached_to_name"), "is_manual_payout"))))


def _proof_file_state(doc, method=None):
	is_new = getattr(doc, "is_new", None)
	is_new = bool(is_new()) if callable(is_new) else False
	before = getattr(doc, "get_doc_before_save", None)
	old = before() if not is_new and callable(before) else None
	name = _get(doc, "name")
	stored = _proof_lock_value("File", name, _PROOF_FILE_FIELDS, as_dict=True) if name else None
	rows = [row for row in (doc, old, stored) if row]
	references = set()
	for row in rows:
		if _get(row, "content_hash"):
			references.add(("content_hash", _get(row, "content_hash")))
		for field in ("file_url", "thumbnail_url"):
			url = _get(row, field)
			if not url:
				continue
			canonical = _proof_canonical_url(url)
			if "/" not in canonical:
				canonical = ("/private/files/" if cint(_get(row, "is_private")) else "/files/") + canonical
			references.add(("file_url", canonical))
			if method == "on_trash":
				# Native deletion chooses public only for exactly 'files'; all
				# other URL directories resolve by basename in private/files.
				directory, basename = posixpath.split(str(url).strip("/"))
				prefix = "/files/" if directory == "files" else "/private/files/"
				references.add(("file_url", prefix + basename))
		if not _get(row, "file_url") and _get(row, "file_name") and "/" not in str(_get(row, "file_name")):
			prefix = "/private/files/" if cint(_get(row, "is_private")) else "/files/"
			references.add(("file_url", prefix + str(_get(row, "file_name"))))
	prior = old or stored
	if (prior and cint(_get(prior, "is_private")) != cint(_get(doc, "is_private"))
	 and not getattr(doc, "is_remote_file", False)):
		basename = str(_get(doc, "file_url") or "").split("/")[-1]
		if basename:
			for prefix in ("/private/files/", "/files/"):
				references.add(("file_url", prefix + basename))
	matches = {}
	if stored:
		matches[_get(stored, "name")] = stored
	for field, value in sorted(references):
		for match in _proof_matches(field, value):
			matches[_get(match, "name")] = match
	# The attachment decision happens only after every matching File mutex.
	protected = any(_proof_attachment(row) for row in [*rows, *matches.values()])
	return old, protected, bool(matches), is_new


def _new_proof_allowed(doc, old, established, is_new):
	if not (_FILE_WRITE.get() and is_new and not old and not established
	 and _proof_attachment(doc) and _get(doc, "attached_to_field") == "payments"
	 and cint(_get(doc, "is_private"))):
		return False
	url = _get(doc, "file_url")
	if url:
		return (str(url).startswith("/private/files/payout-")
		 and _proof_canonical_url(url) == url)
	return str(_get(doc, "file_name") or "").startswith("payout-")


def _assert_new_proof_bytes(content):
	# Reject reuse of established bytes, even if their row is not bound yet.
	# File-manager creation uses this same current NOWAIT hash mutex first.
	if _proof_matches("content_hash", hashlib.md5(content, usedforsecurity=False).hexdigest()):
		_deny("Payment proof bytes already have a File record. Use the existing payment or a new proof.")


def _private_share_target(doctype, name):
	if not name:
		return False
	if doctype == BILL:
		return bool(cint(_proof_lock_value(BILL, name, "is_manual_payout")))
	if doctype != "File":
		return False
	file = _proof_lock_value("File", name, _PROOF_FILE_FIELDS, as_dict=True)
	return bool(file and _proof_file_state(file)[1])


def protect_share(doc, method=None):
	"""DocShare fallback cannot widen access to private payout evidence."""
	if method in ("on_trash", "after_delete"):
		return
	old = doc.get_doc_before_save() if not doc.is_new() else None
	targets = {(_get(row, "share_doctype"), _get(row, "share_name")) for row in (doc, old) if row}
	for doctype, name in sorted(targets, key=lambda target: str(target)):
		if _private_share_target(doctype, name):
			_deny("Manual payout records and payment proof cannot be shared. Use the scoped payout actions.")


def protect_evidence(doc, method=None):
	old, protected, established, is_new = _proof_file_state(doc, method)
	if not protected:
		return
	# Only the service's NEW, unique, private proof creation may reach native
	# byte writers. Established proof is immutable even in managed context.
	if not _new_proof_allowed(doc, old, established, is_new):
		_deny("Recorded payment proof cannot be changed or overwritten. Use the scoped payout actions.")
	doc.is_private, doc.owner = 1, "Administrator"


def protect_delete(doc, method=None):
	if ((doc.doctype == BILL and cint(doc.get("is_manual_payout")))
	 or (doc.doctype == "File" and _proof_file_state(doc, "on_trash")[1])):
		_deny("Manual payout audit records and evidence cannot be deleted.")


def protect_rename(doc, method=None, *args, **kwargs):
	if ((doc.doctype == BILL and cint(doc.get("is_manual_payout")))
	 or (doc.doctype == "File" and _proof_file_state(doc, "before_rename")[1])):
		_deny("Manual payout audit records and evidence cannot be renamed or merged.")
