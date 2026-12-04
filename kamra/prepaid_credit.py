"""Internal prepaid allocation through the canonical folio/ledger services.

No collection, refund execution, price engine or public endpoint. The calling
service must independently bind its verified sale, entitlement and reservation.
"""

from __future__ import annotations

import json
import uuid
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from hashlib import sha256

import frappe

from kamra.authz import require_perm

_WRITE_TOKEN = object()


def _minor(value):
	try:
		amount = Decimal(str(value))
		if (
			not amount.is_finite()
			or amount <= 0
			or amount != amount.to_integral_value()
			or amount > 2147483647
		):
			raise ValueError()
		return int(amount)
	except (InvalidOperation, ValueError, TypeError):
		frappe.throw("A positive integer amount in minor units is required.")


@contextmanager
def _atomic():
	point = "prepaid_" + uuid.uuid4().hex
	previous = frappe.flags.get("prepaid_credit_write_token")
	frappe.db.savepoint(point)
	frappe.flags.prepaid_credit_write_token = _WRITE_TOKEN
	try:
		yield
	except frappe.QueryDeadlockError:
		raise
	except Exception:
		frappe.db.rollback(save_point=point)
		raise
	finally:
		frappe.flags.prepaid_credit_write_token = previous


def credit_total(folio):
	"""Net applied credit; no payment or cashier row is counted a second time."""
	if not folio.get("has_prepaid_credit") or not folio.name:
		return Decimal(0)
	rows = frappe.db.sql(
		"""SELECT source_folio, target_folio, amount_minor, reversal_of
        FROM `tabPrepaid Credit Transfer` WHERE source_folio=%s OR target_folio=%s FOR UPDATE""",
		(folio.name, folio.name),
		as_dict=True,
	)
	return sum(
		(
			Decimal(row.amount_minor)
			/ 100
			* (-1 if row.reversal_of else 1)
			* (1 if row.target_folio == folio.name else -1)
			for row in rows
		),
		Decimal(0),
	)


def assert_folio_sources(doc):
	old = doc.get_doc_before_save() if not doc.is_new() else None
	if not doc.get("has_prepaid_credit") and not (old and old.get("has_prepaid_credit")):
		return
	if not old or not old.get("has_prepaid_credit"):
		if frappe.flags.get("prepaid_credit_write_token") is not _WRITE_TOKEN:
			frappe.throw("Prepaid credit can only be applied by its service.", frappe.PermissionError)
	if old and old.get("has_prepaid_credit"):
		for field in ("property", "reservation", "folio_type", "has_prepaid_credit"):
			if str(doc.get(field) or "") != str(old.get(field) or ""):
				frappe.throw("A prepaid folio cannot be moved or detached.", frappe.PermissionError)
		from kamra.counter_income import _payment_signature

		rows = {row.name: row for row in doc.payments}
		if any(
			row.name not in rows or _payment_signature(row) != _payment_signature(rows[row.name])
			for row in old.payments
		):
			frappe.throw("Prepaid payment sources are immutable.", frappe.PermissionError)
	if doc.folio_type == "Account":
		if doc.status != "Open" or doc.get("invoice_number"):
			frappe.throw("A prepaid funding pool does not issue a supply invoice.")
		if doc.reservation or doc.charges or len([p for p in doc.payments if float(p.amount or 0) > 0]) != 1:
			frappe.throw("Prepaid source folios retain one original advance and no supply charges.")
		for row in doc.payments:
			if float(row.amount or 0) > 0 and row.payment_kind != "Advance":
				frappe.throw("Prepaid funding must remain an advance.")
	from kamra.folio import _recalculate

	_recalculate(doc)
	if doc.folio_type == "Account" and Decimal(str(doc.balance)) > 0:
		frappe.throw("A prepaid refund cannot consume allocated funds.")


def prevent_delete(doc):
	if doc.get("has_prepaid_credit"):
		frappe.throw("Prepaid folio references must be retained.", frappe.PermissionError)


@require_perm("Folio", "bill")
def transfer(
	*,
	property,
	source_folio,
	source_payment,
	target_folio,
	amount_minor,
	currency,
	idempotency_key,
	reversal_of="",
):
	"""Apply or release an existing advance. Caller owns sale/entitlement checks.

	Deliberately internal and default-off. A release must still be unused on an
	open pre-arrival/cancelled folio; an issued invoice needs a separate adjustment.
	"""
	if frappe.conf.get("prepaid_folio_credit_enabled") not in (True, 1):
		frappe.throw("Prepaid folio allocation is disabled.", frappe.PermissionError)
	from kamra.authz import assert_property_access

	assert_property_access(property)
	try:
		parsed = uuid.UUID(idempotency_key)
		if parsed.version != 4 or str(parsed) != idempotency_key:
			raise ValueError()
	except (ValueError, TypeError, AttributeError):
		frappe.throw("An opaque allocation UUIDv4 is required.")
	amount = _minor(amount_minor)
	if source_folio == target_folio:
		frappe.throw("Prepaid source and destination must differ.")
	values = dict(
		property=property,
		source_folio=source_folio,
		source_payment=source_payment,
		target_folio=target_folio,
		amount_minor=amount,
		currency=currency,
		reversal_of=reversal_of or "",
	)
	digest = sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
	name = sha256((property + "\0" + idempotency_key).encode()).hexdigest()
	with _atomic():
		# Serialize all allocation/release requests for a property and acquire
		# both folios in stable order, before current reads or balance checks.
		frappe.db.get_value("Property", property, "name", for_update=True)
		docs = {f: frappe.get_doc("Folio", f, for_update=True) for f in sorted((source_folio, target_folio))}
		source, target = docs[source_folio], docs[target_folio]
		if source.property != property or target.property != property:
			frappe.throw("Both folios must belong to the authorized property.", frappe.PermissionError)
		from kamra.ledger import home_currency, write_ledger_entry

		if currency != home_currency(property) or currency != "THB":
			frappe.throw("Prepaid allocation requires the supported home currency.")
		prior = frappe.db.get_value(
			"Prepaid Credit Transfer", name, ["name", "request_digest"], as_dict=True, for_update=True
		)
		if prior:
			if prior.request_digest != digest:
				frappe.throw("Allocation idempotency key changed.")
			return frappe.get_doc("Prepaid Credit Transfer", name).as_dict()
		if (
			source.status != "Open"
			or target.status != "Open"
			or source.get("invoice_number")
			or target.get("invoice_number")
		):
			frappe.throw("Issued folios cannot be changed by prepaid allocation.")
		if source.folio_type != "Account" or source.reservation or source.charges:
			frappe.throw("Prepaid funding requires a standalone advance folio.")
		positives = [p for p in source.payments if float(p.amount or 0) > 0]
		if (
			len(positives) != 1
			or positives[0].name != source_payment
			or positives[0].payment_kind != "Advance"
			or positives[0].currency != currency
			or positives[0].mode != "Bank Transfer"
		):
			frappe.throw("A unique canonical advance is required.")
		reservation = None
		counter = target.folio_type == "Counter"
		if counter:
			from kamra.counter_income import assert_counter_sources

			target.load_doc_before_save()
			assert_counter_sources(target)
			if bool(reversal_of) != (len(target.charges) == 2):
				frappe.throw("Only active Counter supplies receive credit; cancel before releasing it.")
		else:
			if target.folio_type != "Guest" or not target.reservation:
				frappe.throw("Prepaid credit requires a canonical Guest or Counter folio.")
			reservation = frappe.get_doc("Reservation", target.reservation, for_update=True)
			if reservation.property != property or reservation.status not in (
				"Held",
				"Pending Payment",
				"Confirmed",
				"Cancelled",
			):
				frappe.throw("Prepaid allocation is limited to eligible pre-arrival stays.")
		from kamra.folio import _recalculate

		_recalculate(source)
		_recalculate(target)
		value = Decimal(amount) / 100
		sign = -1 if reversal_of else 1
		target_deposit = Decimal(0) if counter else value
		target_guest = value if counter else Decimal(0)
		if reversal_of:
			original = frappe.get_doc("Prepaid Credit Transfer", reversal_of, for_update=True)
			if (
				original.reversal_of
				or original.property != property
				or original.source_folio != source_folio
				or original.source_payment != source_payment
				or original.target_folio != target_folio
				or original.currency != currency
			):
				frappe.throw("Release does not match the original allocation.")
			released = frappe.db.sql(
				"SELECT COALESCE(SUM(amount_minor),0) FROM `tabPrepaid Credit Transfer` WHERE reversal_of=%s FOR UPDATE",
				(original.name,),
			)[0][0]
			remaining_deposit = Decimal(
				str(
					frappe.db.sql(
						"SELECT COALESCE(SUM(credit-debit),0) FROM `tabFolio Ledger Entry` WHERE folio=%s AND ledger='Deposit' AND source_doctype='Prepaid Credit Transfer' FOR UPDATE",
						(target.name,),
					)[0][0]
				)
			)
			# Canonical cancellation policy charges move advances to Guest.
			# Return only unused credit, retaining the fee and all issued-bill guards.
			remaining_guest = Decimal(0)
			if counter or reservation.status == "Cancelled":
				remaining_guest = Decimal(
					str(
						frappe.db.sql(
							"SELECT COALESCE(SUM(credit-debit),0) FROM `tabFolio Ledger Entry` WHERE folio=%s AND ledger='Guest' AND source_doctype='Prepaid Credit Transfer' FOR UPDATE",
							(target.name,),
						)[0][0]
					)
				)
			target_deposit = min(value, max(Decimal(0), remaining_deposit))
			target_guest = value - target_deposit
			if (
				target_guest > max(Decimal(0), remaining_guest)
				or amount + int(released) > original.amount_minor
				or value > -Decimal(str(target.balance))
				or (reservation and value > Decimal(str(reservation.advance_paid or 0)))
			):
				frappe.throw("Only unused, unreleased credit can return to its original advance.")
		else:
			if reservation:
				if reservation.status == "Cancelled":
					frappe.throw("A cancelled stay cannot receive new credit.")
				from frappe.utils import get_datetime, now_datetime

				if reservation.status != "Confirmed" and (
					not reservation.hold_expires_on
					or get_datetime(reservation.hold_expires_on) <= now_datetime()
				):
					frappe.throw("The canonical hold has expired.")
			held = Decimal(
				str(
					frappe.db.sql(
						"SELECT COALESCE(SUM(credit-debit),0) FROM `tabFolio Ledger Entry` WHERE folio=%s AND ledger='Deposit' FOR UPDATE",
						(source.name,),
					)[0][0]
				)
			)
			if value > held or value > -Decimal(str(source.balance)):
				frappe.throw("Insufficient unallocated prepaid funds.")
			if counter and value > Decimal(str(target.balance)):
				frappe.throw("Prepaid credit exceeds the outstanding Counter supply.")
			if reservation and value + Decimal(str(reservation.advance_paid or 0)) > Decimal(
				str(reservation.amount_after_tax or 0)
			):
				frappe.throw("Prepaid credit exceeds the canonical room quote.")
		from kamra.business_date import get_business_date

		doc = frappe.get_doc(
			dict(
				doctype="Prepaid Credit Transfer",
				name=name,
				allocation_key=name,
				request_digest=digest,
				business_date=get_business_date(property),
				**values,
			)
		)
		doc.insert(ignore_permissions=True)
		legs = [(source, "Deposit", value * sign, 0)]
		if target_deposit:
			legs.append((target, "Deposit", 0, target_deposit * sign))
		if target_guest:
			legs.append((target, "Guest", 0, target_guest * sign))
		for folio, ledger, debit, credit in legs:
			write_ledger_entry(
				property=property,
				folio=folio.name,
				ledger=ledger,
				debit=float(max(debit, 0) + max(-credit, 0)),
				credit=float(max(credit, 0) + max(-debit, 0)),
				description="Prepaid credit released" if reversal_of else "Prepaid credit applied",
				source_doctype="Prepaid Credit Transfer",
				source_name=doc.name,
				business_date=doc.business_date,
			)
		entries = frappe.get_all(
			"Folio Ledger Entry",
			filters={"source_doctype": "Prepaid Credit Transfer", "source_name": doc.name},
			fields=["property", "folio", "ledger", "debit", "credit"],
		)
		expected = sorted(
			(property, f.name, ledger, max(d, 0) + max(-c, 0), max(c, 0) + max(-d, 0))
			for f, ledger, d, c in legs
		)
		actual = sorted(
			(e.property, e.folio, e.ledger, Decimal(str(e.debit)), Decimal(str(e.credit))) for e in entries
		)
		if actual != expected:
			frappe.throw("Prepaid allocation ledger is incomplete; retry after reconciliation.")
		for folio in (source, target):
			folio.has_prepaid_credit = 1
			_recalculate(folio)
			folio.save(ignore_permissions=True)
		if reservation:
			frappe.db.set_value(
				"Reservation",
				reservation.name,
				"advance_paid",
				float(Decimal(str(reservation.advance_paid or 0)) + value * sign),
			)
		return doc.as_dict()


def transfer_to_guest(reservation, business_date=None):
	"""At check-in, move applied prepaid liability using the existing ledger writer."""
	from kamra.ledger import write_ledger_entry

	frappe.db.get_value("Reservation", reservation, "name", for_update=True)
	moved = 0.0
	for folio in frappe.get_all(
		"Folio", filters={"reservation": reservation, "has_prepaid_credit": 1}, fields=["name", "property"]
	):
		rows = frappe.db.sql(
			"""SELECT source_name, SUM(credit-debit) AS held FROM `tabFolio Ledger Entry`
            WHERE folio=%s AND ledger='Deposit' AND source_doctype='Prepaid Credit Transfer'
            GROUP BY source_name""",
			(folio.name,),
			as_dict=True,
		)
		# Releases are separate append-only sources: aggregate the net liability
		# and move it once with the folio as stable source identity.
		held = sum(Decimal(str(row.held or 0)) for row in rows)
		if held <= 0:
			continue
		for ledger, debit, credit in (("Deposit", held, 0), ("Guest", 0, held)):
			write_ledger_entry(
				property=folio.property,
				folio=folio.name,
				ledger=ledger,
				debit=float(debit),
				credit=float(credit),
				description="Prepaid credit applied to the stay",
				source_doctype="Prepaid Credit Transfer",
				source_name=folio.name,
				business_date=business_date,
			)
		moved += float(held)
	return moved
