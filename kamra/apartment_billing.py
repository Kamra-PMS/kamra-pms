"""Lease provenance around the existing Folio / City Ledger writers.

There is no apartment money ledger or receipt sequence. A Finance / Hotel Admin
explicitly binds an existing payer account; until then every money action fails
closed. Invoice and payment facts remain owned by the existing financial books.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation, localcontext
from urllib.parse import urlencode
from uuid import uuid4

import frappe
from frappe import _
from frappe.utils import getdate, now_datetime

from kamra.apartment_schedule import MAX_MONTHLY_RENT, plan_schedule
from kamra.authz import require_perm
from kamra.apartment_access import assert_property_access, assert_approval, business_roles, can_approve

_WRITE = ContextVar("apartment_billing_document", default=None)
_DT_BINDING = "Apartment Billing Binding"
_DT_OPERATION = "Apartment Billing Operation"
_CENT = Decimal("0.01")


def _text(value, label, limit=140):
	if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
		frappe.throw(_("{0} is required and must be at most {1} characters.").format(label, limit))
	return value.strip()


def _money(value, *, zero=False):
	try:
		if isinstance(value, bool):
			raise ValueError
		amount = Decimal(str(value))
		if not amount.is_finite() or amount < 0 or (amount == 0 and not zero):
			raise ValueError
		with localcontext() as ctx:
			ctx.prec = 40
			if amount > MAX_MONTHLY_RENT or amount != amount.quantize(_CENT):
				raise ValueError
	except (ValueError, TypeError, InvalidOperation):
		frappe.throw(_("Amount must be finite, within the supported currency range, and have at most two decimals."))
	with localcontext() as ctx:
		ctx.prec = 40
		return amount.quantize(_CENT)


def _string(value):
	# Existing financial adjustments may leave a credit balance. Display
	# the actual signed books; only new invoices / receipts require > 0.
	try:
		amount = Decimal(str(value or 0))
		if not amount.is_finite() or abs(amount) > MAX_MONTHLY_RENT:
			raise ValueError
		with localcontext() as ctx:
			ctx.prec = 40
			return format(amount.quantize(_CENT), ".2f")
	except (ValueError, TypeError, InvalidOperation):
		frappe.throw(_("The existing books contain an unsupported currency value. Ask Finance to reconcile."))


def _hash(value):
	return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _perm(doctype, permission):
	return bool(frappe.has_permission(doctype, permission, ignore_share_permissions=True))


def _can_bind(property):
	return (can_approve("finance", property) and _perm("City Ledger Account", "manage_accounts")
		and _perm("Apartment Lease", "write"))


def _can_post():
	return (bool(business_roles() & {"Hotel Admin", "Finance", "Front Desk"})
		and _perm("Folio", "bill") and _perm("City Ledger Account", "settle_account")
		and _perm("City Ledger Account", "view_account") and _perm("Apartment Lease", "write"))


def _human_only():
	from kamra.credit import _is_agent
	if _is_agent():
		frappe.throw(_("Apartment billing requires an authorized staff member; no payment is approved here."), frappe.PermissionError)


def _staff_writer():
	_human_only()
	if not _can_post():
		frappe.throw(_("Existing Folio billing and AR settlement permissions are required."), frappe.PermissionError)


def _lease(lease, *, lock=False):
	if lock:
		from kamra.apartment import _locked_lease
		return _locked_lease(lease)
	doc = frappe.get_doc("Apartment Lease", lease)
	assert_property_access(doc.property)
	return doc


def _rows(doctype, lease, *, lock=False):
	if doctype not in (_DT_BINDING, _DT_OPERATION):
		raise ValueError("Unexpected billing record")
	if lock:
		# The lease lock serializes all lease operations. This must be a
		# current read after the wait, never the earlier request snapshot.
		if doctype == _DT_BINDING:
			return frappe.db.sql(
				"SELECT * FROM `tabApartment Billing Binding` WHERE lease = %s ORDER BY creation, name FOR UPDATE",
				(lease,), as_dict=True,
			)
		return frappe.db.sql(
			"SELECT * FROM `tabApartment Billing Operation` WHERE lease = %s ORDER BY creation, name FOR UPDATE",
			(lease,), as_dict=True,
		)
	return frappe.get_all(doctype, filters={"lease": lease}, fields=["*"], order_by="creation asc, name asc", limit_page_length=0)


def _binding(doc, *, lock=False, required=False):
	rows = _rows(_DT_BINDING, doc.name, lock=lock)
	if len(rows) > 1:
		frappe.throw(_("The lease has conflicting payer bindings. Ask Finance to review."))
	if not rows:
		if required:
			frappe.throw(_("Finance or Hotel Admin must explicitly bind an existing same-property payer account first."))
		return None
	row = rows[0]
	account = frappe.get_doc("City Ledger Account", row["account"])
	assert_property_access(account.property)
	if account.property != doc.property or row["property"] != doc.property:
		frappe.throw(_("The payer account is outside this lease property."), frappe.PermissionError)
	if account.disabled:
		frappe.throw(_("The payer account is disabled."))
	return row


@contextmanager
def _atomic():
	point = "apartment_billing_" + uuid4().hex
	frappe.db.savepoint(point)
	try:
		yield
	except Exception:
		frappe.db.rollback(save_point=point)
		raise


def _insert(values):
	doc = frappe.get_doc(values)
	token = _WRITE.set(id(doc))
	try:
		return doc.insert(ignore_permissions=True)
	finally:
		_WRITE.reset(token)


def validate_billing_document(doc):
	if not doc.is_new() or _WRITE.get() != id(doc):
		frappe.throw(_("Apartment billing records are append-only and use the scoped billing actions."), frappe.PermissionError)
	assert_property_access(doc.property)
	if frappe.db.get_value("Apartment Lease", doc.lease, "property") != doc.property:
		frappe.throw(_("The billing record property does not match the lease."), frappe.PermissionError)


def refuse_billing_change():
	frappe.throw(_("Apartment billing provenance cannot be deleted or renamed."), frappe.PermissionError)


def _schedule(doc):
	end = min(str(getdate(doc.end_date)), str(getdate(doc.effective_end_date or doc.end_date)))
	if end <= str(getdate(doc.start_date)):
		return []
	return plan_schedule(str(getdate(doc.start_date)), end, doc.billing_interval_months, doc.monthly_rent)["rows"]


def _config(doc):
	from kamra.ledger import CHARGE_TYPE_TO_CODE, home_currency
	from kamra.localization import pack_for, payment_modes
	from kamra.business_date import get_business_date
	pack = pack_for(doc.property)
	return {
		"currency": home_currency(doc.property),
		"business_date": str(get_business_date(doc.property)),
		"tax_rates": [str(rate) for rate in pack.tax_rate_options(doc.property)],
		"payment_modes": [mode for mode in payment_modes(pack) if mode in ("Cash", "Card", "Bank Transfer")],
		"revenue_categories": [{"charge_type": key, "label": meta[1]} for key, meta in CHARGE_TYPE_TO_CODE.items()
			if key not in ("Discount", "Allowance", "Opening Balance", "Rate Adjustment", "Room Levy")],
	}


def _invoice_ownership(doc, binding, folio, *, lock=False):
	row = frappe.db.get_value("Folio", folio, ["property", "folio_type"], as_dict=True, for_update=lock)
	if not row or row["property"] != doc.property or row["folio_type"] != "Account":
		frappe.throw(_("The linked invoice no longer belongs to this lease property and Account folio workflow."), frappe.PermissionError)
	entries = frappe.db.sql(
		"""SELECT name, account, property FROM `tabCity Ledger Entry`
		   WHERE folio = %s AND kind = 'Invoice' FOR UPDATE""", (folio,), as_dict=True)
	if not entries or any(entry["account"] != binding["account"] or entry["property"] != doc.property for entry in entries):
		frappe.throw(_("This invoice was transferred outside its lease payer. Ask Finance to reconcile the existing books; no payer is changed here."), frappe.PermissionError)


def _existing_reference(property, account, kind, reference):
	return frappe.db.sql(
		"""SELECT name FROM `tabCity Ledger Entry`
		   WHERE property = %s AND account = %s AND kind = %s
		     AND reference = %s FOR UPDATE""", (property, account, kind, reference), as_dict=True)


def _status(doc, *, lock=False):
	binding = _binding(doc, lock=lock)
	out = {
		"lease": doc.name, "property": doc.property, "linked": bool(binding),
		"account": binding["account"] if binding else None,
		"can_bind": _can_bind(doc.property), "can_post": bool(binding and _can_post()),
		"can_receive": bool(binding and _can_post()),
		"dependency": "" if binding else "Finance or Hotel Admin must confirm an existing payer account for this lease; no account or invoice is created from the tenant name.",
		"planned_schedule": _schedule(doc), "amount_basis": "before_tax",
		"bills": [], "receipts": [], "uses_existing_books": True, **_config(doc),
	}
	if not binding:
		return out
	if not _perm("City Ledger Account", "view_account"):
		frappe.throw(_("Existing AR account viewing permission is required to read lease bills and receipts."), frappe.PermissionError)
	from kamra.ledger import _lock_account, locked_account_figures, payment_bills
	_lock_account(binding["account"])
	figures = locked_account_figures(binding["account"])
	items = {row["folio"]: row for row in figures["open_items"]}
	operations = _rows(_DT_OPERATION, doc.name, lock=lock)
	owned_folios = {op["folio"] for op in operations if op["kind"] in ("Rent", "Charge")}
	for op in operations:
		if op["property"] != doc.property or op["account"] != binding["account"]:
			frappe.throw(_("The billing provenance does not match this lease."), frappe.PermissionError)
		if op["kind"] in ("Rent", "Charge"):
			_invoice_ownership(doc, binding, op["folio"], lock=lock)
			item = items.get(op["folio"])
			if not item:
				frappe.throw(_("A linked invoice is missing from the existing AR books. Ask Finance to reconcile it."))
			out["bills"].append({
				"folio": op["folio"], "invoice_number": item["invoice_number"], "kind": op["kind"],
				"period_start": op.get("period_start"), "period_end": op.get("period_end"),
				"due_date": str(item["due_date"]) if item.get("due_date") else None,
				"description": op["description"], "total": _string(item["billed"]),
				"paid": _string(item["paid"]), "outstanding": _string(item["outstanding"]),
			})
		else:
			payment = frappe.get_doc("City Ledger Entry", op["payment"])
			if payment.property != doc.property or payment.account != binding["account"] or payment.kind != "Payment":
				frappe.throw(_("The receipt is outside this lease account."), frappe.PermissionError)
			allocations = payment_bills(binding["account"], [payment.name]).get(payment.name, [])
			if any(row["folio"] not in owned_folios for row in allocations):
				frappe.throw(_("This receipt was allocated outside its lease bills. Ask Finance to reconcile it."))
			out["receipts"].append({
				"payment": payment.name, "reference": payment.reference,
				"received_on": str(payment.received_on or payment.posting_date),
				"amount": _string(Decimal(str(payment.credit or 0)) - Decimal(str(payment.debit or 0))),
				"allocations": [{"folio": row["folio"], "amount": _string(row["amount"])} for row in allocations],
				"reversed": bool(frappe.db.get_value("City Ledger Entry", {"reverses": payment.name}, "name", for_update=lock)),
				"existing_document_url": "/printview?" + urlencode({"doctype": "City Ledger Entry", "name": payment.name, "format": "Standard"}),
			})
	return out


@frappe.whitelist()
@require_perm("Apartment Lease", "read", scope={"lease": "Apartment Lease"})
def billing_status(lease: str):
	return _status(_lease(lease))


@frappe.whitelist()
@require_perm("Apartment Lease", "read")
def financial_attention(property: str):
	"""Only posted lease-owned AR is counted, never the planned rent schedule.

	Account locks are acquired in sorted order, as the existing AR transfer
	writer does. An inconsistent/externally transferred bill fails the whole
	financial summary closed instead of silently under-reporting debt.
	"""
	assert_property_access(property)
	leases = frappe.get_all("Apartment Lease", filters={"property": property}, fields=["name"], limit_page_length=0)
	bindings = frappe.get_all(_DT_BINDING, filters={"property": property}, fields=["lease", "account"], order_by="account asc", limit_page_length=0)
	lease_names = {row["name"] for row in leases}
	bindings = [row for row in bindings if row["lease"] in lease_names]
	out = {"available": False, "unlinked_lease_count": len(lease_names - {row["lease"] for row in bindings}),
		"outstanding": None, "overdue": None, "unpaid_invoice_count": None, "overdue_invoice_count": None,
		"source": "existing_posted_city_ledger", "currency": None, "items": None}
	if not _perm("City Ledger Account", "view_account"):
		return {**out, "reason": "Existing AR viewing permission is required; planned rent is not debt."}
	total, overdue, unpaid_count, overdue_count = Decimal(0), Decimal(0), 0, 0
	items = []
	try:
		with localcontext() as ctx:
			ctx.prec = 40
			for binding in sorted(bindings, key=lambda row: row["account"]):
				position = _status(_lease(binding["lease"]))
				out["currency"] = position["currency"]
				for bill in position["bills"]:
					owed = Decimal(bill["outstanding"])
					if owed <= 0:
						continue
					total += owed
					unpaid_count += 1
					is_overdue = bool(bill["due_date"] and bill["due_date"] < position["business_date"])
					items.append({"lease": binding["lease"], "folio": bill["folio"],
						"invoice_number": bill["invoice_number"], "due_date": bill["due_date"],
						"outstanding": bill["outstanding"], "currency": position["currency"], "is_overdue": is_overdue})
					if is_overdue:
						overdue += owed
						overdue_count += 1
	except Exception:
		# Do not return partial totals when canonical books could not be
		# verified. The lease/bill screens retain the concrete error.
		return {**out, "reason": "Lease financial books need reconciliation; no partial debt total is shown."}
	return {**out, "available": True, "reason": "", "outstanding": format(total, ".2f"),
		"overdue": format(overdue, ".2f"), "unpaid_invoice_count": unpaid_count,
		"overdue_invoice_count": overdue_count, "items": items}


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "read", scope={"lease": "Apartment Lease"})
def bind_account(lease: str, account: str, reason: str, confirmed_payer: int = 0):
	_human_only()
	if str(confirmed_payer) != "1":
		frappe.throw(_("Confirm that this existing payer account belongs to this lease tenant."))
	reason = _text(reason, "Reason", 1000)
	account = _text(account, "Payer account")
	with _atomic():
		doc = _lease(lease, lock=True)
		assert_approval("finance", doc.property)
		if not _can_bind(doc.property):
			frappe.throw(_("Only authorized Finance or Hotel Admin can bind a financial payer."), frappe.PermissionError)
		acc = frappe.get_doc("City Ledger Account", account, for_update=True)
		assert_property_access(acc.property)
		if acc.property != doc.property or acc.disabled or acc.restricted:
			frappe.throw(_("Select an enabled, unrestricted payer account in this lease property."), frappe.PermissionError)
		prior = _binding(doc, lock=True)
		if prior:
			if prior["account"] != account:
				frappe.throw(_("A lease payer cannot be rebound after confirmation. Ask Finance to reconcile the existing account."))
			return {**_status(doc, lock=True), "idempotent_replay": True}
		other = frappe.db.get_value(_DT_BINDING, {"account": account}, "lease", for_update=True)
		if other and other != lease:
			frappe.throw(_("This payer account is already bound to another lease."))
		_insert({"doctype": _DT_BINDING, "lease": lease, "property": doc.property, "account": account,
			"reason": reason, "recorded_by": frappe.session.user, "recorded_at": now_datetime()})
		return _status(doc, lock=True)


def _request(doc, kind, idempotency_key, payload):
	key = _text(idempotency_key, "Request key")
	return {"lease": doc.name, "kind": kind, **payload}, _hash([doc.name, key])


def _replay(doc, request, key):
	for row in _rows(_DT_OPERATION, doc.name, lock=True):
		if row["operation_key"] == key:
			if row["request_hash"] != _hash(request):
				frappe.throw(_("This request key was already used for different billing facts."))
			return {**_status(doc, lock=True), "idempotent_replay": True}
	return None


def _save_operation(doc, binding, request, key, **facts):
	return _insert({"doctype": _DT_OPERATION, "property": doc.property, "lease": doc.name,
		"account": binding["account"], "kind": request["kind"], "operation_key": key,
		"request_hash": _hash(request), "description": request.get("description") or "External money received",
		"reason": request.get("reason") or request.get("reference"), "recorded_by": frappe.session.user,
		"recorded_at": now_datetime(), **facts})


def _post(doc, binding, request, key, row):
	from kamra.receivables import create_ar_invoice
	from kamra.ledger import _lock_account
	_lock_account(binding["account"])
	reference = request["reference"] if request["kind"] == "Charge" else "Apartment rent:" + _hash([doc.name, request["period_start"]])
	if _existing_reference(doc.property, binding["account"], "Invoice", reference):
		frappe.throw(_("This invoice reference already exists in the PMS financial books. Ask Finance to reconcile the original invoice instead of posting it again."))
	out = create_ar_invoice(binding["account"], [row], reference=reference)
	folio = out.get("folio")
	if not folio or frappe.db.get_value("Folio", folio, "property", for_update=True) != doc.property:
		frappe.throw(_("The existing invoice writer returned an unexpected property."))
	invoice = frappe.db.get_value("City Ledger Entry", {"account": binding["account"], "folio": folio, "kind": "Invoice"}, "name", for_update=True)
	if not invoice:
		frappe.throw(_("The existing invoice was not posted to the confirmed payer account."))
	_save_operation(doc, binding, request, key, folio=folio,
		period_start=request.get("period_start"), period_end=request.get("period_end"),
		period_key=_hash([doc.name, request["period_start"]]) if request["kind"] == "Rent" else None,
		external_key=_hash([doc.property, binding["account"], "Charge", request["reference"]]) if request["kind"] == "Charge" else None)
	return _status(doc, lock=True)


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "read", scope={"lease": "Apartment Lease"})
def post_rent_bill(lease: str, period_start: str, gst_rate, reason: str, idempotency_key: str):
	_staff_writer()
	with _atomic():
		doc = _lease(lease, lock=True)
		binding = _binding(doc, lock=True, required=True)
		period = next((row for row in _schedule(doc) if row["period_start"] == period_start), None)
		if not period:
			frappe.throw(_("Select a period from the current server billing plan."))
		amount = _string(_money(period["amount"]))
		request, key = _request(doc, "Rent", idempotency_key, {**period, "amount": amount, "gst_rate": str(gst_rate),
			"description": f"Apartment rent {period_start} to {period['period_end']} (end exclusive)", "reason": _text(reason, "Reason", 1000)})
		replay = _replay(doc, request, key)
		if replay:
			return replay
		for row in _rows(_DT_OPERATION, lease, lock=True):
			if row["kind"] == "Rent" and str(row["period_start"]) == period_start:
				frappe.throw(_("This rental period is already billed. Changes after renewal or early close require an adjustment through the existing financial workflow."))
		return _post(doc, binding, request, key, {"charge_type": "Room", "description": request["description"], "amount": amount, "qty": 1, "gst_rate": gst_rate})


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "read", scope={"lease": "Apartment Lease"})
def post_charge(lease: str, description: str, charge_type: str, amount, gst_rate,
			reference: str, reason: str, idempotency_key: str):
	_staff_writer()
	with _atomic():
		doc = _lease(lease, lock=True)
		binding = _binding(doc, lock=True, required=True)
		allowed = {row["charge_type"] for row in _config(doc)["revenue_categories"]}
		if charge_type not in allowed:
			frappe.throw(_("Select an existing revenue category."))
		request, key = _request(doc, "Charge", idempotency_key, {"description": _text(description, "Charge name"),
			"charge_type": charge_type, "amount": _string(_money(amount)), "gst_rate": str(gst_rate),
			"reference": _text(reference, "Charge reference"), "reason": _text(reason, "Reason", 1000)})
		replay = _replay(doc, request, key)
		if replay:
			return replay
		external = _hash([doc.property, binding["account"], "Charge", request["reference"]])
		if any(row.get("external_key") == external for row in _rows(_DT_OPERATION, lease, lock=True)):
			frappe.throw(_("This charge reference was already posted."))
		return _post(doc, binding, request, key, {"charge_type": charge_type, "description": request["description"],
			"amount": request["amount"], "qty": 1, "gst_rate": gst_rate})


def _allocations(value, amount, bills):
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except ValueError:
			frappe.throw(_("Allocations must be a list of bill amounts."))
	if not isinstance(value, list) or not value or len(value) > 100:
		frappe.throw(_("Select one to 100 lease bills for this receipt."))
	known = {row["folio"]: row for row in bills}
	seen, result, total = set(), [], Decimal(0)
	for row in value:
		if not isinstance(row, dict) or row.get("folio") in seen or row.get("folio") not in known:
			frappe.throw(_("Every allocation must name a distinct bill owned by this lease."))
		folio = row["folio"]
		part = _money(row.get("amount"))
		if part > _money(known[folio]["outstanding"], zero=True):
			frappe.throw(_("An allocation exceeds the current outstanding bill amount."))
		seen.add(folio)
		result.append({"folio": folio, "amount": format(part, ".2f")})
		total += part
	if total != amount:
		frappe.throw(_("Allocate exactly the amount actually received. Overpayments and unapplied cash are not recorded by this action."))
	return sorted(result, key=lambda row: row["folio"])


@frappe.whitelist(methods=["POST"])
@require_perm("Apartment Lease", "read", scope={"lease": "Apartment Lease"})
def record_receipt(lease: str, amount, mode: str, reference: str, received_on: str,
				allocations, idempotency_key: str, pin: str | None = None):
	_staff_writer()
	with _atomic():
		doc = _lease(lease, lock=True)
		binding = _binding(doc, lock=True, required=True)
		amount = _money(amount)
		reference = _text(reference, "External receipt reference")
		if mode not in _config(doc)["payment_modes"]:
			frappe.throw(_("Select an existing external cash, card or bank-transfer payment mode."))
		try:
			from datetime import date
			if not isinstance(received_on, str) or date.fromisoformat(received_on).isoformat() != received_on:
				raise ValueError
		except (TypeError, ValueError):
			frappe.throw(_("Received date must be YYYY-MM-DD."))
		# First compare immutable request facts for retry; the original bills
		# may now be fully paid, so the new-allocation balance check comes later.
		if isinstance(allocations, str):
			try:
				allocations = json.loads(allocations)
			except ValueError:
				frappe.throw(_("Allocations must be a list."))
		if not isinstance(allocations, list) or any(not isinstance(row, dict) for row in allocations):
			frappe.throw(_("Allocations must be a list."))
		normalized = sorted([{"folio": row.get("folio"), "amount": _string(_money(row.get("amount")))} for row in allocations], key=lambda row: str(row["folio"]))
		request, key = _request(doc, "Receipt", idempotency_key, {"amount": format(amount, ".2f"), "mode": mode,
			"reference": reference, "received_on": received_on, "allocations": normalized})
		replay = _replay(doc, request, key)
		if replay:
			return replay
		external = _hash([doc.property, "Receipt", mode, reference])
		if frappe.db.get_value(_DT_OPERATION, {"external_key": external}, "name", for_update=True):
			frappe.throw(_("This external receipt reference was already recorded."))
		position = _status(doc, lock=True)
		# The same physical receipt may have been recorded through Hotel
		# Finance before any Apartment provenance existed. Reuse requires
		# reconciliation, never a second financial writer or receipt.
		if _existing_reference(doc.property, binding["account"], "Payment", reference):
			frappe.throw(_("This receipt reference already exists in the PMS financial books. Reconcile the original payment; no second receipt was recorded."))
		parts = _allocations(normalized, amount, position["bills"])
		from kamra.ledger import city_ledger_settle, payment_bills
		out = city_ledger_settle(binding["account"], str(amount), mode=mode, reference=reference,
			allocations=parts, idempotency_key="apartment:" + key, received_on=received_on, pin=pin)
		if out.get("pending") or not out.get("payment") or _money(out.get("unapplied", 0), zero=True) != 0:
			frappe.throw(_("The existing payment writer did not return a fully allocated confirmed receipt. Nothing was kept."))
		payment = frappe.get_doc("City Ledger Entry", out["payment"], for_update=True)
		if payment.property != doc.property or payment.account != binding["account"] or payment.kind != "Payment" \
				or Decimal(str(payment.credit or 0)) - Decimal(str(payment.debit or 0)) != amount:
			frappe.throw(_("The existing receipt does not match this confirmed payer and amount."))
		actual_parts = payment_bills(binding["account"], [payment.name]).get(payment.name, [])
		actual_parts = sorted([{"folio": row["folio"], "amount": _string(row["amount"])} for row in actual_parts], key=lambda row: row["folio"])
		if actual_parts != parts:
			frappe.throw(_("The existing payment allocations differ from the confirmed lease bills. Nothing was kept."))
		_save_operation(doc, binding, request, key, payment=payment.name, external_key=external)
		return _status(doc, lock=True)
