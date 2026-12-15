"""set_actual_times: the desk corrects when a guest really arrived or left,
but cannot backdate an arrival to before Check-in was pressed, put either
time in the future, or end a stay before it began."""

from __future__ import annotations

from datetime import timedelta

import frappe
from frappe.utils import add_days, get_datetime, now_datetime, nowdate

from kamra.api import set_actual_times
from kamra.tests.audit_fixtures import (
	PROP_A, AuditTestCase, make_property, make_reservation, make_room, make_room_type,
)


def _at(dt) -> str:
	return dt.strftime("%Y-%m-%d %H:%M:%S")


class ActualTimesGuardTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		make_property(PROP_A)
		rt = make_room_type(PROP_A, "ATG")
		room = make_room(PROP_A, rt, "951")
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
		# Rashad's case: checked in at 12:15, arrival moved back to 09:00
		with self.assertRaises(frappe.ValidationError):
			set_actual_times(self.res.name, actual_check_in=_at(self.pressed - timedelta(hours=3)))
		self.assertEqual(self.arrival(), str(self.pressed))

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
