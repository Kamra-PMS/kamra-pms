"""Desk enquiry holds: a booking saved as Held keeps its room until the
time the desk picked, then the hold-expiry job releases it like a cancel.
It can be confirmed (re-priced if today's price differs) or released."""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime

from kamra import api, enquiries
from kamra.reservation_state import expire_holds
from kamra.settings import clear_cache, get_setting
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	make_property,
	make_room,
	make_room_type,
)


class TestDeskEnquiryHold(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date")
		make_property(PROP_A, business_date=TODAY)
		frappe.db.delete("Property Setting", {"property": PROP_A})
		clear_cache(PROP_A)
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)
		self.room = make_room(PROP_A, self.rt, "101")

	def hold(self, n: int = 1, **extra):
		return api.create_booking(
			property=PROP_A, room_type=self.rt, check_in_date=d(3), check_out_date=d(5),
			guest_name=f"UT Enquiry Guest {n}", phone=f"+91 90000 6{n:04d}",
			status="Held", **extra)

	def free(self):
		return [r["name"] for r in api.available_rooms(PROP_A, self.rt, d(3), d(5))]

	def res(self, name):
		return frappe.get_doc("Reservation", name)

	def test_hold_blocks_the_room_until_the_picked_time(self):
		out = self.hold(hold_hours=3)
		r = self.res(out["reservation"])
		self.assertEqual((r.status, r.room), ("Held", self.room))
		left = (get_datetime(r.hold_expires_on) - now_datetime()).total_seconds()
		self.assertAlmostEqual(left, 3 * 3600, delta=120)
		self.assertEqual(self.free(), [])
		tape = api.tape_chart(PROP_A, d(2), 7)
		bar = next(b for t in tape["rooms"] if t["name"] == self.room for b in t["bookings"])
		self.assertEqual(bar["status"], "Held")
		self.assertAlmostEqual(bar["hold_seconds_left"], 3 * 3600, delta=120)
		detail = api.reservation_detail(r.name)
		self.assertAlmostEqual(detail["hold_seconds_left"], 3 * 3600, delta=120)

	def test_default_length_comes_from_the_setting(self):
		self.assertEqual(get_setting(PROP_A, "desk_hold_hours"), 24)
		r = self.res(self.hold()["reservation"])
		left = (get_datetime(r.hold_expires_on) - now_datetime()).total_seconds()
		self.assertAlmostEqual(left, 24 * 3600, delta=120)

	def test_refuses_a_hold_of_no_time(self):
		with self.assertRaises(frappe.ValidationError):
			self.hold(hold_hours=0)

	def test_expiry_releases_the_room_and_pushes_like_a_cancel(self):
		name = self.hold()["reservation"]
		frappe.db.set_value("Reservation", name, "hold_expires_on",
		                    add_to_date(now_datetime(), minutes=-1))
		with patch("kamra.channel_manager.on_reservation_change") as push:
			self.assertGreaterEqual(expire_holds()["expired"], 1)
		r = self.res(name)
		self.assertEqual(r.status, "Cancelled")
		self.assertFalse(r.hold_expires_on)
		self.assertEqual(self.free(), [self.room])
		pushed = [c.args[0] for c in push.call_args_list]
		self.assertTrue(any(doc.name == name and doc.status == "Cancelled" for doc in pushed))

	def test_release_frees_the_room_with_no_fee(self):
		name = self.hold()["reservation"]
		api.cancel_reservation(name, reason="Other", note="Enquiry released")
		r = self.res(name)
		self.assertEqual((r.status, float(r.cancellation_fee or 0)), ("Cancelled", 0))
		self.assertEqual(self.free(), [self.room])

	def test_confirm_at_an_unchanged_price(self):
		name = self.hold()["reservation"]
		out = api.confirm_pending_reservation(name)
		self.assertEqual(out["status"], "Confirmed")
		r = self.res(name)
		self.assertFalse(r.hold_expires_on)

	def test_confirm_asks_when_the_price_moved(self):
		name = self.hold()["reservation"]
		held = float(self.res(name).amount_after_tax)
		frappe.db.set_value("Room Type", self.rt, "base_price", 1500)
		out = api.confirm_pending_reservation(name)
		self.assertEqual(out["price_changed"], 1)
		self.assertEqual(out["held_total"], held)
		self.assertGreater(out["current_total"], held)
		self.assertEqual(self.res(name).status, "Held")  # nothing changed yet

		# keep the held price
		api.confirm_pending_reservation(name, reprice=0)
		r = self.res(name)
		self.assertEqual((r.status, float(r.amount_after_tax)), ("Confirmed", held))

	def test_confirm_at_todays_price(self):
		name = self.hold()["reservation"]
		frappe.db.set_value("Room Type", self.rt, "base_price", 1500)
		now = api.confirm_pending_reservation(name)["current_total"]
		api.confirm_pending_reservation(name, reprice=1)
		r = self.res(name)
		self.assertEqual((r.status, float(r.amount_after_tax)), ("Confirmed", now))
		self.assertEqual(r.night_rates[0].rate, 1500)

	def test_a_hold_shows_in_the_enquiries_list(self):
		name = self.hold(hold_hours=3)["reservation"]
		for status in ("Open", "On hold", "all"):
			row = next(r for r in enquiries.list_enquiries(PROP_A, status) if r.name == name)
			self.assertEqual((row.status, row.room_number, row.phone),
			                 ("On hold", "101", "+91 90000 60001"))
			self.assertAlmostEqual(row.hold_seconds_left, 3 * 3600, delta=120)
		self.assertEqual(enquiries.list_enquiries(PROP_A, "Dropped"), [])

		api.confirm_pending_reservation(name)
		self.assertEqual(enquiries.list_enquiries(PROP_A, "all"), [])
