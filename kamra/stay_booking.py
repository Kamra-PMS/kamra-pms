"""Scoped Stay operations over the canonical PMS booking engine.

The request and reservation correlation commit together. No payment collection,
refund, guest notification or scheduler is invoked by this adapter itself.
"""

from __future__ import annotations

import json
import uuid
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from hashlib import sha256

import frappe
from frappe.utils import get_datetime, now_datetime

from kamra.authz import act_as, require_perm
from kamra.service_accounts import account_for
from kamra.stay_connector import _property, _stamp, quote

_WRITE_TOKEN = object()


def _uuid(value):
	try:
		parsed = uuid.UUID(str(value))
		if parsed.version != 4 or str(parsed) != value:
			raise ValueError()
		return str(parsed)
	except (ValueError, TypeError, AttributeError):
		frappe.throw("An opaque UUIDv4 reference is required.")


def _integer(value, maximum=2147483647):
	if isinstance(value, bool) or not str(value).isdigit():
		frappe.throw("A non-negative integer is required.")
	result = int(value)
	if result > maximum:
		frappe.throw("Amount or count is out of range.")
	return result


def _minor(value):
	try:
		amount = Decimal(str(value or 0))
		cents = amount * 100
		if not amount.is_finite() or amount < 0 or cents != cents.to_integral_value():
			raise ValueError()
		return _integer(int(cents))
	except (InvalidOperation, ValueError, TypeError):
		frappe.throw("Canonical money has unsupported precision.")


def _authorized(property, new_booking=False):
	prop = _property(property, "stay.bookings")
	if new_booking and frappe.conf.get("stay_connector_bookings_enabled") not in (True, 1):
		frappe.throw("Stay booking writes are disabled.", frappe.PermissionError)
	return prop, account_for().user


def _name(property, correlation):
	return sha256((property + "\0" + _uuid(correlation)).encode()).hexdigest()


@contextmanager
def _atomic():
	previous = frappe.flags.get("stay_booking_write_token")
	previous_atomic = frappe.flags.get("stay_booking_atomic")
	savepoint = "stay_" + uuid.uuid4().hex
	frappe.db.savepoint(savepoint)
	frappe.flags.stay_booking_write_token = _WRITE_TOKEN
	frappe.flags.stay_booking_atomic = True
	try:
		yield
	except frappe.QueryDeadlockError:
		# The request transaction is invalid. The caller must retry the whole
		# operation; never retry a reservation insert after losing the journal.
		raise
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		raise
	finally:
		frappe.flags.stay_booking_write_token = previous
		frappe.flags.stay_booking_atomic = previous_atomic


def _lock(property):
	from kamra.kamra.doctype.reservation.reservation import lock_property_for_inventory

	lock_property_for_inventory(property)


def _link(property, correlation, user):
	name = _name(property, correlation)
	if not frappe.db.get_value("Stay Booking Link", name, "name", for_update=True):
		frappe.throw("No booking made through this connection.", frappe.DoesNotExistError)
	link = frappe.get_doc("Stay Booking Link", name, for_update=True)
	if link.property != property or link.account_user != user:
		frappe.throw("No booking made through this connection.", frappe.DoesNotExistError)
	return link


def _reservation(link):
	doc = frappe.get_doc("Reservation", link.reservation, for_update=True)
	if doc.property != link.property:
		frappe.throw("Reservation property changed.", frappe.PermissionError)
	return doc


def _state(link, prop):
	doc = _reservation(link)
	expiry = doc.get("hold_expires_on")
	return {
		**_stamp(),
		"source": "travigo_stay",
		"property": link.property,
		"correlation_key": link.correlation_key,
		"stay_order_reference": link.stay_order_reference,
		**(
			{"stay_redemption_reference": link.stay_redemption_reference}
			if link.get("stay_redemption_reference")
			else {}
		),
		"request_digest": link.request_digest,
		"reservation": doc.name,
		"room_type": doc.room_type,
		"check_in_date": str(doc.check_in_date),
		"check_out_date": str(doc.check_out_date),
		"status": doc.status,
		"currency": prop.currency,
		"amount_minor": _minor(doc.amount_after_tax),
		"advance_due_minor": _minor(doc.get("advance_due")),
		"advance_paid_minor": _minor(doc.get("advance_paid")),
		"hold_expires_on": str(expiry) if expiry else None,
		"hold_expired": bool(expiry and get_datetime(expiry) <= now_datetime()),
		"original_amount_minor": int(link.amount_minor),
		"cancellation_fee_minor": _minor(doc.get("cancellation_fee")),
		"confirmed": doc.status in ("Confirmed", "Checked In", "Checked Out"),
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def hold(
	property: str,
	correlation_key: str,
	stay_order_reference: str,
	room_type: str,
	check_in_date: str,
	check_out_date: str,
	guest_name: str,
	phone: str,
	expected_amount_minor,
	currency: str,
	rate_plan: str = "",
	meal_plan: str = "",
	adults=2,
	children=0,
	child_ages=None,
	stay_redemption_reference: str = "",
):
	prop, user = _authorized(property, new_booking=True)
	correlation_key, stay_order_reference = _uuid(correlation_key), _uuid(stay_order_reference)
	if stay_redemption_reference:
		stay_redemption_reference = _uuid(stay_redemption_reference)
		if frappe.conf.get("stay_connector_vouchers_enabled") not in (True, 1):
			frappe.throw("Stay voucher holds are disabled.", frappe.PermissionError)
	from kamra.public_api import GUEST_AGENT, _advance_terms, _child_ages

	ages = _child_ages(child_ages)
	adults, children = _integer(adults, 100), _integer(children, 100)
	expected = _integer(expected_amount_minor)
	if (
		not isinstance(guest_name, str)
		or not guest_name.strip()
		or len(guest_name) > 140
		or not isinstance(phone, str)
		or not phone.strip()
		or len(phone) > 40
	):
		frappe.throw("A bounded guest name and phone are required.")
	payload = {
		"property": property,
		"correlation_key": correlation_key,
		"stay_order_reference": stay_order_reference,
		"room_type": room_type,
		"check_in_date": check_in_date,
		"check_out_date": check_out_date,
		"guest_name": guest_name.strip(),
		"phone": phone.strip(),
		"expected_amount_minor": expected,
		"currency": currency,
		"rate_plan": rate_plan,
		"meal_plan": meal_plan,
		"adults": adults,
		"children": children,
		"child_ages": ages or [],
	}
	if stay_redemption_reference:
		payload["stay_redemption_reference"] = stay_redemption_reference
	digest = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
	name = _name(property, correlation_key)
	with _atomic():
		_lock(property)
		if frappe.db.get_value("Stay Booking Link", name, "name", for_update=True):
			prior = _link(property, correlation_key, user)
			if prior.request_digest != digest:
				frappe.throw("Booking correlation was already used for a different request.")
			return _state(prior, prop)
		current = quote(
			property,
			room_type,
			check_in_date,
			check_out_date,
			rate_plan=rate_plan,
			meal_plan=meal_plan,
			adults=adults,
			children=children,
			child_ages=ages,
		)
		if (
			currency != prop.currency
			or currency != current["currency"]
			or _minor(current["amount_after_tax"]) != expected
		):
			frappe.throw("Canonical room price changed. Refresh the quote.")
		from kamra.api import create_booking
		from kamra.reservation_state import hold_expiry

		expiry = hold_expiry(min(15, max(5, int(prop.get("hold_minutes") or 15))))
		with act_as(GUEST_AGENT):
			result = create_booking(
				property=property,
				room_type=room_type,
				check_in_date=check_in_date,
				check_out_date=check_out_date,
				guest_name=guest_name.strip(),
				phone=phone.strip(),
				adults=current["adults"],
				children=current["children"] + current["infants"],
				stay_details={"infants": current["infants"]},
				rate_plan=rate_plan or None,
				meal_plan=meal_plan or None,
				source="Website",
				status="Held",
				assign_room=1,
				idempotency_key="stay:" + name,
				hold_expires_on=str(expiry),
			)
		res = frappe.get_doc("Reservation", result["reservation"], for_update=True)
		if _minor(res.amount_after_tax) != expected or res.property != property or res.status != "Held":
			frappe.throw("Canonical booking differs from the accepted hold request.")
		due, policy = _advance_terms(
			prop, float(current["amount_after_tax"]), current.get("stay_rules") or {}
		)
		frappe.db.set_value(
			"Reservation",
			res.name,
			{
				"advance_due": due,
				"payment_policy": policy,
				"is_pay_at_hotel": int(due < float(res.amount_after_tax)),
			},
		)
		link = frappe.get_doc(
			{
				"doctype": "Stay Booking Link",
				"name": name,
				"property": property,
				"account_user": user,
				"correlation_key": correlation_key,
				"stay_order_reference": stay_order_reference,
				"stay_redemption_reference": stay_redemption_reference or None,
				"request_digest": digest,
				"order_key": sha256(
					(
						property
						+ "\0"
						+ user
						+ "\0"
						+ (
							"voucher\0" + stay_redemption_reference
							if stay_redemption_reference
							else stay_order_reference
						)
					).encode()
				).hexdigest(),
				"reservation": res.name,
				"room_type": room_type,
				"check_in_date": check_in_date,
				"check_out_date": check_out_date,
				"amount_minor": expected,
				"currency": currency,
			}
		)
		link.insert(ignore_permissions=True)
		return _state(link, prop)


@frappe.whitelist(methods=["GET"])
@require_perm("Kamra Service Account", "read")
def booking(property: str, correlation_key: str):
	prop, user = _authorized(property)
	return _state(_link(property, correlation_key, user), prop)


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def confirm(property: str, correlation_key: str):
	prop, user = _authorized(property, new_booking=True)
	with _atomic():
		_lock(property)
		link = _link(property, correlation_key, user)
		doc = _reservation(link)
		if link.get("stay_redemption_reference"):
			frappe.throw(
				"Voucher confirmation requires a canonical prepaid allocation; ordinary payments cannot substitute."
			)
		if doc.status in ("Confirmed", "Checked In", "Checked Out"):
			return _state(link, prop)
		if (
			doc.status not in ("Held", "Pending Payment")
			or not doc.hold_expires_on
			or get_datetime(doc.hold_expires_on) <= now_datetime()
		):
			frappe.throw("The hold is no longer eligible for confirmation.")
		if _minor(doc.get("advance_paid")) < _minor(doc.get("advance_due")):
			frappe.throw("The canonical payment policy is not satisfied.")
		from kamra.api import _confirm_status

		_confirm_status(doc)
		return _state(link, prop)


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def release(property: str, correlation_key: str):
	prop, user = _authorized(property)
	with _atomic():
		_lock(property)
		link = _link(property, correlation_key, user)
		doc = _reservation(link)
		if doc.status == "Cancelled":
			return _state(link, prop)
		from kamra.reservation_state import release_unpaid_hold

		release_unpaid_hold(doc, "Stay checkout released")
		return _state(link, prop)


@frappe.whitelist(methods=["POST"])
@require_perm("Kamra Service Account", "read")
def cancel(property: str, correlation_key: str):
	prop, user = _authorized(property)
	with _atomic():
		_lock(property)
		link = _link(property, correlation_key, user)
		doc = _reservation(link)
		if doc.status == "Cancelled":
			return _state(link, prop)
		if doc.status != "Confirmed":
			frappe.throw("Only a confirmed, not checked-in Stay booking can be cancelled.")
		from kamra.api import _do_cancel

		_do_cancel(doc, reason="Guest request", note="Stay cancellation", waive_fee=0, issue_credit_note=0)
		return _state(link, prop)
