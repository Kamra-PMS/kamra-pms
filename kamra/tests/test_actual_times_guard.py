"""set_actual_times: the desk corrects when a guest really arrived or left,
but cannot backdate an arrival to before Check-in was pressed without a
reason and the cashier PIN, put either time in the future, or end a stay
before it began."""

from __future__ import annotations

from datetime import timedelta

import frappe
from frappe.utils import add_days, get_datetime, now_datetime, nowdate

from kamra.api import set_actual_times
from kamra.tests.audit_fixtures import (
	PROP_A, AuditTestCase, ensure_user, make_property, make_reservation, make_room,
	make_room_type,
)

DESK = "ut-atg-desk@example.com"
PIN = "4826"


def _at(dt) -> str:
	return dt.strftime("%Y-%m-%d %H:%M:%S")


class ActualTimesGuardTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		make_property(PROP_A)
		rt = make_room_type(PROP_A, "ATG")
		room = make_room(PROP_A, rt, "ATG-1")
		self.res = make_reservation(PROP_A, rt, nowdate(), add_days(nowdate(), 1),
		                            status="Checked In", room=room)
		# Check-in was pressed three hours ago
		self.pressed = now_datetime().replace(second=0, microsecond=0) - timedelta(hours=3)
		self.res.db_set({"checked_in_at": self.pressed, "actual_check_in": self.pressed},
		                update_modified=False)

	def arrival(self) -> str:
		return str(get_datetime(frappe.db.get_value(
			"Reservation", self.res.name, "actual_check_in")))

	def check_out(self, at):
		self.res.db_set({"status": "Checked Out", "actual_check_out": at},
		                update_modified=False)

	def test_arrival_cannot_be_backdated_before_check_in(self):
		# checked in at 12:15, arrival moved back to 09:00 with no reason
		with self.assertRaises(frappe.ValidationError):
			set_actual_times(self.res.name, actual_check_in=_at(self.pressed - timedelta(hours=3)))
		self.assertEqual(self.arrival(), str(self.pressed))

	def as_desk_with_pin(self, property_asks=1):
		"""A Front Desk user (Administrator skips the PIN) with a cashier PIN
		and no unlock window open."""
		frappe.db.set_value("Property", PROP_A, "require_cashier_pin", property_asks)
		ensure_user(DESK, ["Front Desk"])
		frappe.db.delete("Cashier PIN", {"name": DESK})
		frappe.get_doc({"doctype": "Cashier PIN", "user": DESK, "pin": PIN}).insert(
			ignore_permissions=True)
		for key in ("kamra_cashier_unlock", "kamra_supervisor_pin_fails"):
			frappe.cache.delete_value(f"{key}:{DESK}")
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- test switches user

	def test_earlier_arrival_needs_the_pin(self):
		self.as_desk_with_pin()
		early = _at(self.pressed - timedelta(hours=2))
		with self.assertRaisesRegex(frappe.ValidationError, "PIN_REQUIRED"):
			set_actual_times(self.res.name, actual_check_in=early, reason="Came off the night bus")
		with self.assertRaisesRegex(frappe.ValidationError, "Wrong cashier PIN"):
			set_actual_times(self.res.name, actual_check_in=early,
			                 reason="Came off the night bus", pin="0000")
		self.assertEqual(self.arrival(), str(self.pressed))

	def test_earlier_arrival_needs_the_pin_even_where_the_property_does_not_ask(self):
		self.as_desk_with_pin(property_asks=0)
		early = self.pressed - timedelta(hours=2)
		with self.assertRaisesRegex(frappe.ValidationError, "PIN_REQUIRED"):
			set_actual_times(self.res.name, actual_check_in=_at(early), reason="Came off the night bus")
		set_actual_times(self.res.name, actual_check_in=_at(early),
		                 reason="Came off the night bus", pin=PIN)
		self.assertEqual(self.arrival(), str(early))

	def test_earlier_arrival_with_reason_and_pin_is_recorded(self):
		self.as_desk_with_pin()
		early = self.pressed - timedelta(hours=2)
		with self.assertRaises(frappe.ValidationError):  # the PIN alone is not enough
			set_actual_times(self.res.name, actual_check_in=_at(early), pin=PIN)
		set_actual_times(self.res.name, actual_check_in=_at(early),
		                 reason="Came off the night bus", pin=PIN)
		self.assertEqual(self.arrival(), str(early))
		logged = frappe.get_all("Agent Action Log", pluck="rationale", filters={
			"action_type": "set_actual_times", "reference_name": self.res.name})
		self.assertTrue(any("Came off the night bus" in (r or "") for r in logged), logged)

	def test_earlier_arrival_not_before_the_day_before_arrival(self):
		too_early = get_datetime(add_days(nowdate(), -1)) - timedelta(minutes=1)
		with self.assertRaises(frappe.ValidationError):
			set_actual_times(self.res.name, actual_check_in=_at(too_early),
			                 reason="Came off the night bus", pin=PIN)

	def test_arrival_at_or_after_check_in_is_accepted(self):
		set_actual_times(self.res.name, actual_check_in=_at(self.pressed))
		later = self.pressed + timedelta(minutes=30)
		set_actual_times(self.res.name, actual_check_in=_at(later))
		self.assertEqual(self.arrival(), str(later))

	def test_arrival_cannot_be_in_the_future(self):
		with self.assertRaises(frappe.ValidationError):
			set_actual_times(self.res.name,
			                 actual_check_in=_at(now_datetime() + timedelta(hours=1)))

	def test_arrival_needs_a_checked_in_stay(self):
		self.res.db_set("status", "Confirmed", update_modified=False)
		with self.assertRaises(frappe.ValidationError):
			set_actual_times(self.res.name, actual_check_in=_at(self.pressed))

	def test_departure_only_after_checkout(self):
		with self.assertRaises(frappe.ValidationError):
			set_actual_times(self.res.name,
			                 actual_check_out=_at(self.pressed + timedelta(hours=1)))

	def test_departure_cannot_be_before_arrival_or_in_the_future(self):
		self.check_out(self.pressed + timedelta(hours=2))
		for bad in (self.pressed - timedelta(minutes=1), now_datetime() + timedelta(hours=1)):
			with self.assertRaises(frappe.ValidationError):
				set_actual_times(self.res.name, actual_check_out=_at(bad))
		good = self.pressed + timedelta(hours=1)
		set_actual_times(self.res.name, actual_check_out=_at(good))
		self.assertEqual(str(get_datetime(frappe.db.get_value(
			"Reservation", self.res.name, "actual_check_out"))), str(good))

	def test_arrival_cannot_move_past_departure(self):
		self.check_out(self.pressed + timedelta(hours=1))
		with self.assertRaises(frappe.ValidationError):
			set_actual_times(self.res.name,
			                 actual_check_in=_at(self.pressed + timedelta(hours=2)))
