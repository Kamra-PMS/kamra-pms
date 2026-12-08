"""cancel_reservation releases an unpaid hold.

An integration that takes the advance itself (an AI booking assistant with
its own gateway) books a stay as Pending Payment. When the guest does not
pay it must free the room at once, not wait for the hold to expire. The
cancellation policy is for confirmed stays: an unpaid hold goes at no fee.
"""

from __future__ import annotations

import frappe
from frappe.utils import add_days, nowdate

from kamra import api
from kamra.tests.audit_fixtures import (
	PROP_A,
	AuditTestCase,
	d,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)


class CancelUnpaidHoldTestCase(AuditTestCase):
	def setUp(self):
		super().setUp()
		# a strict policy: any cancellation inside 30 days costs the whole stay
		make_property(PROP_A, free_cancel_days=30, cancellation_fee="Full Stay")
		self.rt = make_room_type(PROP_A, "STD")
		self.room = make_room(PROP_A, self.rt, "101")

	def tearDown(self):
		make_property(PROP_A)
		super().tearDown()

	def fees_posted(self, reservation: str) -> int:
		return frappe.db.count("Folio Charge", {
			"parenttype": "Folio",
			"parent": ("in", frappe.get_all(
				"Folio", {"reservation": reservation}, pluck="name") or [""]),
			"description": ("like", "Cancellation fee%"),
		})

	def assert_released_free(self, status: str):
		# the fee window is measured from the real date, not the fixtures' TODAY
		res = make_reservation(PROP_A, self.rt, add_days(nowdate(), 5),
		                       add_days(nowdate(), 7), status=status,
		                       amount_before_tax=2000, amount_after_tax=2240)
		# the same booking, confirmed, would pay a fee under this policy
		terms = api._cancellation_terms(res)
		self.assertTrue(terms["inside_window"])
		self.assertGreater(terms["estimated_fee"], 0)

		out = api.cancel_reservation(res.name, reason="Payment failed")

		self.assertEqual(out["fee"], 0.0)
		self.assertFalse(out["waived"])
		self.assertTrue(out["cancellation_number"])
		row = frappe.db.get_value(
			"Reservation", res.name,
			["status", "cancellation_reason", "cancellation_fee"], as_dict=True)
		self.assertEqual(row.status, "Cancelled")
		self.assertEqual(row.cancellation_reason, "Payment failed")
		self.assertEqual(float(row.cancellation_fee or 0), 0.0)
		self.assertEqual(self.fees_posted(res.name), 0)

	def test_a_pending_payment_booking_is_released_at_no_fee(self):
		self.assert_released_free("Pending Payment")

	def test_a_held_booking_is_released_at_no_fee(self):
		self.assert_released_free("Held")

	def test_a_requested_booking_is_still_refused(self):
		# a request is declined through booking requests, with a reason
		res = make_reservation(PROP_A, self.rt, d(5), d(7), status="Requested")
		with self.assertRaises(frappe.ValidationError):
			api.cancel_reservation(res.name)
		self.assertEqual(
			frappe.db.get_value("Reservation", res.name, "status"), "Requested")
