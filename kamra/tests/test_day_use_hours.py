"""Day-use hours at the desk: a slot today can't be booked or checked in to
in hours that have already gone, the tape chart and the booking screen show
the hours and what is still owed, a checked-in room reads as Occupied, and a
restaurant bill charged to the room stays with the stay when it moves."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import patch

import frappe
from frappe.utils import getdate

from kamra import api, pos
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	guest_folio,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)
from kamra.tests.test_assign_room_setting import set_setting


def at_clock(hh: int, mm: int = 0, day: str = TODAY):
	"""The property's clock at hh:mm on `day`."""
	return patch("kamra.no_show.property_now",
	             return_value=datetime.combine(getdate(day), datetime.min.time())
	             .replace(hour=hh, minute=mm))


class DayUseHoursTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_A, business_date=TODAY)
		frappe.db.delete("Property Setting", {"property": PROP_A})
		set_setting(PROP_A, "offer_day_use", 1)
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)
		self.r1 = make_room(PROP_A, self.rt, "101")
		self.r2 = make_room(PROP_A, self.rt, "102")

	def book(self, n: int, t_in: str, t_out: str, day: str = TODAY, **kw):
		return api.create_booking(
			property=PROP_A, room_type=self.rt, check_in_date=day, check_out_date=day,
			guest_name=f"UT Hours Guest {n}", phone=f"+91 90000 7{n:04d}",
			check_in_time=t_in, check_out_time=t_out, **kw)

	def day_use(self, status="Confirmed", room=None, t_in="16:00:00", t_out="18:00:00"):
		return make_reservation(PROP_A, self.rt, TODAY, TODAY, status=status,
		                        room=room or self.r1, is_day_use=1,
		                        planned_check_in_time=t_in, planned_check_out_time=t_out)

	# --- 1. past hours --------------------------------------------------------

	def test_a_slot_today_that_starts_in_a_gone_hour_is_refused(self):
		with at_clock(15, 10), self.assertRaisesRegex(frappe.ValidationError, "already passed"):
			self.book(1, "10:00", "14:00")

	def test_the_current_half_hour_can_still_be_booked(self):
		with at_clock(15, 10):
			out = self.book(2, "15:00", "17:00")
		self.assertEqual(frappe.db.get_value("Reservation", out["reservation"], "is_day_use"), 1)

	def test_a_slot_on_another_day_keeps_any_hours(self):
		with at_clock(15, 10):
			out = self.book(3, "09:00", "11:00", day=d(1))
		self.assertTrue(out["reservation"])

	def test_moving_a_booking_to_gone_hours_is_refused(self):
		res = self.day_use()
		with at_clock(15, 10), self.assertRaisesRegex(frappe.ValidationError, "already passed"):
			api.set_stay_times(res.name, "11:00", "13:00")
		with at_clock(15, 10):
			api.set_stay_times(res.name, "15:30", "17:30")
		self.assertEqual(str(frappe.db.get_value(
			"Reservation", res.name, "planned_check_in_time"))[:5], "15:30")

	def test_an_in_house_guest_keeps_the_hours_already_started(self):
		res = self.day_use(status="Checked In", t_in="10:00:00", t_out="13:00:00")
		with at_clock(15, 10):
			api.set_stay_times(res.name, "10:00", "17:00")
		self.assertEqual(str(frappe.db.get_value(
			"Reservation", res.name, "planned_check_out_time"))[:5], "17:00")

	def test_check_in_after_the_slot_ended_is_refused(self):
		res = self.day_use(t_in="10:00:00", t_out="13:00:00")
		with at_clock(15, 10), self.assertRaisesRegex(frappe.ValidationError, "ended at 13:00"):
			api.check_in(res.name)
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "status"), "Confirmed")

	# --- 3. hours and money where the desk looks ------------------------------

	def test_the_tape_shows_hours_and_what_is_owed(self):
		res = self.day_use()
		hourly = api.tape_chart_hourly(PROP_A, TODAY)
		bar = next(b for r in hourly["rooms"] for b in r["bookings"] if b.name == res.name)
		self.assertEqual((bar["from_hour"], bar["to_hour"]), ("16:00", "18:00"))
		self.assertIn("balance_due", bar)
		self.assertIn("paid_total", bar)
		tape = api.tape_chart(PROP_A, TODAY)
		bar = next(b for r in tape["rooms"] for b in r["bookings"] if b.name == res.name)
		self.assertEqual(bar["planned_check_in_time"], "16:00")
		self.assertIn("balance_due", bar)

	def test_money_stays_off_the_tape_for_housekeeping(self):
		res = self.day_use()
		with patch("kamra.rooms._can", return_value=False):
			hourly = api.tape_chart_hourly(PROP_A, TODAY)
		bar = next(b for r in hourly["rooms"] for b in r["bookings"] if b.name == res.name)
		self.assertNotIn("balance_due", bar)

	def test_the_booking_screen_shows_the_hours(self):
		res = self.day_use()
		out = api.reservation_detail(res.name)
		self.assertEqual(out["is_day_use"], 1)
		self.assertEqual((out["planned_check_in_time"], out["planned_check_out_time"]),
		                 ("16:00", "18:00"))

	# --- 4. room status -------------------------------------------------------

	def test_a_checked_in_day_use_room_reads_occupied_on_the_hourly_tape(self):
		self.day_use(status="Checked In")
		room = next(r for r in api.tape_chart_hourly(PROP_A, TODAY)["rooms"]
		            if r.name == self.r1)
		self.assertEqual(room["occupancy_status"], "Occupied")

	# --- food charged to the room ---------------------------------------------

	def test_a_room_bill_stays_with_the_stay_when_it_moves_room(self):
		res = self.day_use(status="Checked In")
		outlet = frappe.get_doc({
			"doctype": "POS Outlet", "property": PROP_A, "outlet_name": "UT Hours Cafe",
			"outlet_type": "Restaurant", "gst_rate": 5}).insert(ignore_permissions=True).name
		dish = frappe.get_doc({
			"doctype": "Menu Item", "property": PROP_A, "outlet": outlet,
			"item_name": "UT Hours Thali", "category": "Food", "price": 300,
			"is_veg": 1, "available": 1, "prep_station": "Kitchen",
		}).insert(ignore_permissions=True).name
		posted = pos.create_order(outlet, [{"menu_item": dish, "qty": 1}],
		                          order_type="Room Service", room=self.r1)["order"]
		pos.deliver_order(posted)
		still_open = pos.create_order(outlet, [{"menu_item": dish, "qty": 1}],
		                              order_type="Room Service", room=self.r1)["order"]

		api.move_reservation(res.name, self.r2, confirm_price=1)

		folio = guest_folio(res.name)
		food = frappe.get_all("Folio Charge", filters={
			"parent": folio, "charge_type": "Food & Beverage"}, pluck="description")
		self.assertTrue(any(posted in f for f in food))
		self.assertEqual(frappe.db.get_value("POS Order", still_open, "room"), self.r2)
		self.assertEqual(frappe.db.get_value("POS Order", still_open, "reservation"), res.name)
		# the bill left open posts to the same stay, in its new room
		pos.deliver_order(still_open)
		food = frappe.get_all("Folio Charge", filters={
			"parent": folio, "charge_type": "Food & Beverage"}, pluck="description")
		self.assertTrue(any(still_open in f for f in food))
