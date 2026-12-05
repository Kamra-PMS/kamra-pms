"""Scoped allocations of independently verified prepaid funds to owned voucher holds.

Stay remains the entitlement master. These references bind money to the opaque
sale/redemption/reservation identity and never collect money or consume a voucher.
"""

from __future__ import annotations

import json
from hashlib import sha256

import frappe
from frappe.utils import get_datetime, now_datetime

from kamra.authz import act_as, require_perm
from kamra.prepaid_credit import _atomic, transfer
from kamra.service_accounts import account_for
from kamra.stay_booking import _integer, _link, _lock, _minor, _reservation, _uuid
from kamra.stay_connector import _property, _stamp
from kamra.stay_prepaid import _result as funding_result
from kamra.stay_receipts import _name as funding_name

_WRITE_TOKEN = object()


def _name(property, key):
	return sha256((property + "\0" + _uuid(key)).encode()).hexdigest()


def _authorized(property, write=False):
	prop = _property(property, "stay.vouchers")
	if write and any(
		frappe.conf.get(flag) not in (True, 1)
		for flag in (
			"stay_connector_vouchers_enabled",
			"stay_connector_prepaid_enabled",
			"prepaid_folio_credit_enabled",
		)
	):
		frappe.throw("Stay voucher allocation is disabled.", frappe.PermissionError)
	return prop, account_for().user


def _owned(property, key, user):
	doc = frappe.get_doc("Stay Prepaid Allocation", _name(property, key), for_update=True)
	if doc.property != property or doc.account_user != user:
		frappe.throw("No allocation owned by this connection.", frappe.DoesNotExistError)
	return doc


def _result(doc, link):
	signed = int(doc.amount_minor) * (-1 if doc.reversal_of else 1)
	return {
		**_stamp(),
		"property": doc.property,
		"allocation_id": doc.allocation_id,
		"correlation_key": link.correlation_key,
		"stay_order_reference": link.stay_order_reference,
		"stay_redemption_reference": link.stay_redemption_reference,
		"funding_order_reference": doc.funding_order_reference,
		"source_id": frappe.db.get_value("Stay Prepaid Funding", doc.funding, "source_id"),
		"original_allocation_id": frappe.db.get_value(
			"Stay Prepaid Allocation", doc.reversal_of, "allocation_id"
		)
		if doc.reversal_of
		else "",
		"purpose": doc.purpose,
		"reservation": link.reservation,
		"amount_minor": signed,
		"currency": doc.currency,
		"request_digest": doc.request_digest,
		"transfer": doc.transfer,
		"status": "posted",
	}


def _write(values, key, digest):
	previous = frappe.flags.get("stay_voucher_write_token")
	frappe.flags.stay_voucher_write_token = _WRITE_TOKEN
	try:
		return frappe.get_doc(
			dict(doctype="Stay Prepaid Allocation", allocation_id=key, request_digest=digest, **values)
		).insert(ignore_permissions=True)
	finally:
		frappe.flags.stay_voucher_write_token = previous


def _digest(values):
	return sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@frappe.whitelist(methods=["GET"])
@require_perm("Kamra Service Account", "read")
def allocation(property: str, allocation_id: str):
	_, user = _authorized(property)
	doc = _owned(property, allocation_id, user)
	if doc.purpose not in ("voucher", "top_up"):
		frappe.throw("No voucher allocation owned by this connection.", frappe.DoesNotExistError)
	link = frappe.get_doc("Stay Booking Link", doc.booking_link)
	if link.property != property or link.account_user != user:
		frappe.throw("Allocation booking ownership changed.", frappe.PermissionError)
	return _result(doc, link)


@frappe.whitelist(methods=["GET"])
@require_perm("Kamra Service Account", "read")
def allocations(property: str, correlation_key: str):
	"""Complete owned allocation evidence, including a verified empty set.

	This read lets Stay distinguish a lost acknowledgement from an unposted plan
	after hold expiry. A generic 404 is never evidence that funds were released.
	"""
	_, user = _authorized(property)
	with _atomic():
		_lock(property)
		link = _link(property, correlation_key, user)
		if not link.stay_redemption_reference:
			frappe.throw("An owned voucher reservation is required.")
		rows = frappe.get_all(
			"Stay Prepaid Allocation",
			filters={"booking_link": link.name},
			fields=["name"],
			order_by="creation asc, name asc",
			limit_page_length=2001,
		)
		if len(rows) > 2000:
			frappe.throw("Allocation history requires bounded reconciliation.")
		allocations = []
		for row in rows:
			doc = frappe.get_doc("Stay Prepaid Allocation", row.name)
			if doc.property != property or doc.account_user != user:
				frappe.throw("Allocation ownership changed.", frappe.PermissionError)
			allocations.append(_result(doc, link))
		return {
			**_stamp(),
			"property": property,
			"correlation_key": link.correlation_key,
			"stay_order_reference": link.stay_order_reference,
			"stay_redemption_reference": link.stay_redemption_reference,
			"reservation": link.reservation,
			"currency": link.currency,
			"complete": True,
			"allocations": allocations,
		}


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def allocate(
	property: str,
	allocation_id: str,
	correlation_key: str,
	stay_order_reference: str,
	stay_redemption_reference: str,
	source_id: str,
	funding_order_reference: str,
	purpose: str,
	amount_minor,
	currency: str,
):
	prop, user = _authorized(property, write=True)
	key, source = _uuid(allocation_id), _uuid(source_id)
	order, redemption, funding_order = map(
		_uuid, (stay_order_reference, stay_redemption_reference, funding_order_reference)
	)
	amount = _integer(amount_minor)
	if amount <= 0 or currency != prop.currency or currency != "THB" or purpose not in ("voucher", "top_up"):
		frappe.throw("A supported positive allocation is required.")
	with _atomic():
		_lock(property)
		link = _link(property, correlation_key, user)
		if (
			not link.stay_redemption_reference
			or link.stay_order_reference != order
			or link.stay_redemption_reference != redemption
		):
			frappe.throw("Allocation must match the owned voucher sale and redemption.")
		if (purpose == "voucher") != (funding_order == order):
			frappe.throw("Original credit and distinct top-up orders cannot substitute for each other.")
		funding = frappe.get_doc(
			"Stay Prepaid Funding", funding_name(property, user, "settlement", source), for_update=True
		)
		funding_result(funding, property, user)
		if funding.stay_order_reference != funding_order or funding.currency != currency:
			frappe.throw("Funding does not belong to the specified sale.")
		values = dict(
			property=property,
			account_user=user,
			booking_link=link.name,
			funding=funding.name,
			funding_order_reference=funding_order,
			purpose=purpose,
			amount_minor=amount,
			currency=currency,
			reversal_of="",
		)
		digest = _digest(values)
		if frappe.db.get_value("Stay Prepaid Allocation", _name(property, key), "name", for_update=True):
			prior = _owned(property, key, user)
			if prior.request_digest != digest:
				frappe.throw("Allocation request changed.")
			return _result(prior, link)
		doc = _reservation(link)
		if (
			doc.status not in ("Held", "Pending Payment")
			or not doc.hold_expires_on
			or get_datetime(doc.hold_expires_on) <= now_datetime()
			or _minor(doc.amount_after_tax) != link.amount_minor
		):
			frappe.throw("A current unchanged canonical hold is required.")
		# A top-up order is independently bound once to one redemption, even if
		# later released. Original voucher installments can fund later redemptions.
		if purpose == "top_up":
			prior_links = frappe.db.sql(
				"""SELECT booking_link FROM `tabStay Prepaid Allocation`
                WHERE property=%s AND funding_order_reference=%s FOR UPDATE""",
				(property, funding_order),
			)
			if any(row[0] != link.name for row in prior_links):
				frappe.throw("Top-up order already belongs to another redemption.")
		from kamra.folio import open_folio
		from kamra.public_api import GUEST_AGENT

		with act_as(GUEST_AGENT):
			target = open_folio(doc)
			moved = transfer(
				property=property,
				source_folio=funding.folio,
				source_payment=funding.payment_row,
				target_folio=target,
				amount_minor=amount,
				currency=currency,
				idempotency_key=key,
			)
		values["transfer"] = moved["name"]
		return _result(_write(values, key, digest), link)


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def release(property: str, allocation_id: str, original_allocation_id: str, amount_minor):
	_, user = _authorized(property, write=True)
	key, original_key = _uuid(allocation_id), _uuid(original_allocation_id)
	amount = _integer(amount_minor)
	if amount <= 0:
		frappe.throw("A positive release is required.")
	with _atomic():
		_lock(property)
		original = _owned(property, original_key, user)
		if original.purpose not in ("voucher", "top_up"):
			frappe.throw("Order credit is released only through its order credit service.")
		if original.reversal_of:
			frappe.throw("A release must reference an original allocation.")
		link = frappe.get_doc("Stay Booking Link", original.booking_link, for_update=True)
		if link.account_user != user or link.property != property:
			frappe.throw("Allocation ownership changed.", frappe.PermissionError)
		values = dict(
			property=property,
			account_user=user,
			booking_link=link.name,
			funding=original.funding,
			funding_order_reference=original.funding_order_reference,
			purpose=original.purpose,
			amount_minor=amount,
			currency=original.currency,
			reversal_of=original.name,
		)
		digest = _digest(values)
		if frappe.db.get_value("Stay Prepaid Allocation", _name(property, key), "name", for_update=True):
			prior = _owned(property, key, user)
			if prior.request_digest != digest:
				frappe.throw("Release request changed.")
			return _result(prior, link)
		doc = _reservation(link)
		if doc.status not in ("Held", "Pending Payment", "Cancelled"):
			frappe.throw("Cancel the confirmed booking before releasing unused credit.")
		funding = frappe.get_doc("Stay Prepaid Funding", original.funding, for_update=True)
		funding_result(funding, property, user)
		allocation = frappe.get_doc("Prepaid Credit Transfer", original.transfer, for_update=True)
		from kamra.public_api import GUEST_AGENT

		with act_as(GUEST_AGENT):
			moved = transfer(
				property=property,
				source_folio=funding.folio,
				source_payment=funding.payment_row,
				target_folio=allocation.target_folio,
				amount_minor=amount,
				currency=original.currency,
				idempotency_key=key,
				reversal_of=allocation.name,
			)
		values["transfer"] = moved["name"]
		return _result(_write(values, key, digest), link)


def assert_fully_allocated(link, reservation):
	"""Require independently funded canonical transfers, including verified top-ups.

	Staff-entered advance_paid or an unrelated payment cannot satisfy this gate.
	Property/reservation locks are held by the canonical confirmation entrypoint.
	"""
	rows = frappe.db.sql(
		"""SELECT * FROM `tabStay Prepaid Allocation`
        WHERE booking_link=%s FOR UPDATE""",
		(link.name,),
		as_dict=True,
	)
	credit, total = 0, 0
	for row in rows:
		funding = frappe.get_doc("Stay Prepaid Funding", row.funding, for_update=True)
		funding_result(funding, link.property, link.account_user)
		moved = frappe.get_doc("Prepaid Credit Transfer", row.transfer, for_update=True)
		target = frappe.get_doc("Folio", moved.target_folio, for_update=True)
		if (
			row.property != link.property
			or row.account_user != link.account_user
			or funding.stay_order_reference != row.funding_order_reference
			or (row.purpose == "voucher") != (row.funding_order_reference == link.stay_order_reference)
			or moved.property != link.property
			or moved.source_folio != funding.folio
			or moved.source_payment != funding.payment_row
			or target.reservation != reservation.name
			or target.property != link.property
			or moved.amount_minor != row.amount_minor
			or moved.currency != link.currency
			or row.currency != link.currency
			or bool(moved.reversal_of) != bool(row.reversal_of)
		):
			frappe.throw("Voucher funding or reservation evidence changed.")
		signed = int(row.amount_minor) * (-1 if row.reversal_of else 1)
		total += signed
		if row.purpose == "voucher":
			credit += signed
	expected = _minor(reservation.amount_after_tax)
	if (
		credit <= 0
		or total != expected
		or expected != link.amount_minor
		or _minor(reservation.advance_paid) != total
	):
		frappe.throw(
			"The canonical quote requires allocated voucher credit and independently verified top-up in full."
		)
