"""Scoped allocation of verified mixed-order prepaid funds to an owned room hold.

A mixed room plus add-on Stay order is collected once. The room share moves from
its verified Stay Prepaid Funding pool to the Guest folio (advance_paid) of the
hold correlated with the same order. No second collection, booking or invoice.
"""

from __future__ import annotations

import frappe
from frappe.utils import get_datetime, now_datetime

from kamra.authz import act_as, require_perm
from kamra.prepaid_credit import _atomic, transfer
from kamra.service_accounts import account_for
from kamra.stay_booking import _integer, _link, _lock, _minor, _reservation, _uuid
from kamra.stay_connector import _property, _stamp
from kamra.stay_prepaid import _result as funding_result
from kamra.stay_receipts import _name as funding_name
from kamra.stay_vouchers import _digest, _name, _owned, _write
from kamra.stay_vouchers import _result as allocation_result

PURPOSE = "order"


def _authorized(property, write=False):
	prop = _property(property, "stay.receipts")
	if write and any(
		frappe.conf.get(flag) not in (True, 1)
		for flag in (
			"stay_connector_receipts_enabled",
			"stay_connector_prepaid_enabled",
			"prepaid_folio_credit_enabled",
		)
	):
		frappe.throw("Stay order credit allocation is disabled.", frappe.PermissionError)
	return prop, account_for().user


def _order_link(link, order=None):
	if link.get("stay_redemption_reference") or (order is not None and link.stay_order_reference != order):
		frappe.throw("Allocation must match an owned room hold of the same Stay order.")
	return link


def _result(doc, link):
	if doc.purpose != PURPOSE or doc.booking_link != link.name:
		frappe.throw("Order credit evidence changed.")
	result = allocation_result(doc, link)
	result.pop("stay_redemption_reference", None)
	return result


def _net(link):
	rows = frappe.db.sql(
		"""SELECT purpose, amount_minor, reversal_of FROM `tabStay Prepaid Allocation`
        WHERE booking_link=%s FOR UPDATE""",
		(link.name,),
		as_dict=True,
	)
	if any(row.purpose != PURPOSE for row in rows):
		frappe.throw("Room hold funding evidence changed.")
	return sum(int(row.amount_minor) * (-1 if row.reversal_of else 1) for row in rows)


@frappe.whitelist(methods=["GET"])
@require_perm("Kamra Service Account", "read")
def allocations(property: str, correlation_key: str):
	"""Complete owned order-credit evidence, including a verified empty set."""
	_, user = _authorized(property)
	with _atomic():
		_lock(property)
		link = _order_link(_link(property, correlation_key, user))
		rows = frappe.get_all(
			"Stay Prepaid Allocation",
			filters={"booking_link": link.name},
			fields=["name"],
			order_by="creation asc, name asc",
			limit_page_length=2001,
		)
		if len(rows) > 2000:
			frappe.throw("Allocation history requires bounded reconciliation.")
		results = []
		for row in rows:
			doc = frappe.get_doc("Stay Prepaid Allocation", row.name)
			if doc.property != property or doc.account_user != user:
				frappe.throw("Allocation ownership changed.", frappe.PermissionError)
			results.append(_result(doc, link))
		return {
			**_stamp(),
			"property": property,
			"correlation_key": link.correlation_key,
			"stay_order_reference": link.stay_order_reference,
			"reservation": link.reservation,
			"currency": link.currency,
			"room_amount_minor": int(link.amount_minor),
			"net_allocated_minor": sum(row["amount_minor"] for row in results),
			"complete": True,
			"allocations": results,
		}


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def allocate(
	property: str,
	allocation_id: str,
	correlation_key: str,
	stay_order_reference: str,
	source_id: str,
	amount_minor,
	currency: str,
):
	prop, user = _authorized(property, write=True)
	key, source, order = _uuid(allocation_id), _uuid(source_id), _uuid(stay_order_reference)
	amount = _integer(amount_minor)
	if amount <= 0 or currency != prop.currency or currency != "THB":
		frappe.throw("A supported positive allocation is required.")
	with _atomic():
		_lock(property)
		link = _order_link(_link(property, correlation_key, user), order)
		funding = frappe.get_doc(
			"Stay Prepaid Funding", funding_name(property, user, "settlement", source), for_update=True
		)
		funding_result(funding, property, user)
		if (
			funding.source_kind != "settlement"
			or funding.stay_order_reference != order
			or funding.currency != currency
		):
			frappe.throw("Funding does not belong to this Stay order.")
		values = dict(
			property=property,
			account_user=user,
			booking_link=link.name,
			funding=funding.name,
			funding_order_reference=order,
			purpose=PURPOSE,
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
		if _net(link) + amount > int(link.amount_minor):
			frappe.throw("Order credit exceeds the canonical room amount.")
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
		if original.reversal_of or original.purpose != PURPOSE:
			frappe.throw("A release must reference an original order credit allocation.")
		link = frappe.get_doc("Stay Booking Link", original.booking_link, for_update=True)
		if link.account_user != user or link.property != property:
			frappe.throw("Allocation ownership changed.", frappe.PermissionError)
		_order_link(link, original.funding_order_reference)
		values = dict(
			property=property,
			account_user=user,
			booking_link=link.name,
			funding=original.funding,
			funding_order_reference=original.funding_order_reference,
			purpose=PURPOSE,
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
			frappe.throw("Cancel the confirmed booking before releasing unused order credit.")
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
