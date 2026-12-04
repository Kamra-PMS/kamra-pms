"""The "Sell day-use (hourly) stays" setting.

On (the default): the booking screen offers Day use, as it always did.
Off: the screen hides it and a same-day booking is refused, so a hotel that
sells only overnight stays cannot take one by mistake. Overnight bookings and
day-use stays already on the books are untouched.
"""

from __future__ import annotations

import frappe

from kamra import api
from kamra.settings import SETTINGS, clear_cache, get_setting
from kamra.tests.audit_fixtures import PROP_A, TODAY, AuditTestCase, d, make_property, make_room, make_room_type
from kamra.tests.test_assign_room_setting import set_setting

KEY = "offer_day_use"


class TestDayUseSetting(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date")
		make_property(PROP_A, business_date=TODAY)
		frappe.db.delete("Property Setting", {"property": PROP_A})
		set_setting(PROP_A, KEY, 1)
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)
		make_room(PROP_A, self.rt, "101")
		make_room(PROP_A, self.rt, "102")

	def book(self, n: int, check_out: str):
		return api.create_booking(
			property=PROP_A, room_type=self.rt, check_in_date=d(3), check_out_date=check_out,
			guest_name=f"UT DayUse Guest {n}", phone=f"+91 90000 6{n:04d}")

	def test_on_by_default_in_stay_policies(self):
		frappe.db.delete("Property Setting", {"property": PROP_A, "setting_key": KEY})
		clear_cache(PROP_A)
		self.assertEqual(SETTINGS[KEY][0].id, "policies")
		self.assertEqual(get_setting(PROP_A, KEY), 1)
		self.assertEqual(api.booking_options(PROP_A)["property"]["offer_day_use"], 1)

	def test_on_takes_a_day_use_booking(self):
		out = self.book(1, d(3))
		self.assertEqual(frappe.db.get_value("Reservation", out["reservation"], "is_day_use"), 1)

	def test_off_tells_the_booking_screen(self):
		set_setting(PROP_A, KEY, 0)
		self.assertEqual(api.booking_options(PROP_A)["property"]["offer_day_use"], 0)

	def test_off_refuses_a_same_day_booking(self):
		set_setting(PROP_A, KEY, 0)
		with self.assertRaises(frappe.ValidationError):
			self.book(2, d(3))

	def test_off_still_takes_an_overnight_booking(self):
		set_setting(PROP_A, KEY, 0)
		out = self.book(3, d(4))
		self.assertEqual(frappe.db.get_value("Reservation", out["reservation"], "is_day_use"), 0)

	def test_off_keeps_day_use_stays_already_booked(self):
		res = self.book(4, d(3))["reservation"]
		set_setting(PROP_A, KEY, 0)
		self.assertEqual(frappe.db.get_value("Reservation", res, "is_day_use"), 1)
		self.assertTrue(frappe.db.exists("Reservation", {"name": res, "status": ("!=", "Cancelled")}))
