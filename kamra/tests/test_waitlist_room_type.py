"""A waitlisted stay can move to another room type before it is promoted,
keeping its booked rate or priced again (#974)."""

import frappe
from frappe.utils import add_days, flt, nowdate

from kamra.api import change_waitlist_room_type
from kamra.tests.audit_fixtures import (PROP_A, PROP_B, AuditTestCase, make_property,
                                        make_reservation, make_room_type)


def day(n: int) -> str:
	return str(add_days(nowdate(), n))


class TestWaitlistRoomType(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		make_property(PROP_A)
		make_property(PROP_B)
		self.std = make_room_type(PROP_A, "STD", base_price=1000)
		self.dlx = make_room_type(PROP_A, "DLX", base_price=3000)
		self.res = make_reservation(PROP_A, self.std, day(10), day(12), status="Waitlist",
		                            auto_price=1)

	def test_the_booked_rate_is_kept_by_default(self):
		before = flt(self.res.amount_after_tax)
		change_waitlist_room_type(self.res.name, self.dlx)
		doc = frappe.get_doc("Reservation", self.res.name)
		self.assertEqual(doc.room_type, self.dlx)
		self.assertEqual(doc.status, "Waitlist")
		self.assertAlmostEqual(flt(doc.amount_after_tax), before, places=2)
		# and an ordinary save later does not price it again
		doc.special_requests = "late arrival"
		doc.save(ignore_permissions=True)
		self.assertAlmostEqual(flt(doc.amount_after_tax), before, places=2)

	def test_priced_again_when_asked(self):
		before = flt(self.res.amount_after_tax)
		change_waitlist_room_type(self.res.name, self.dlx, keep_rate=0)
		after = flt(frappe.db.get_value("Reservation", self.res.name, "amount_after_tax"))
		self.assertGreater(after, before)

	def test_only_a_waitlisted_stay(self):
		confirmed = make_reservation(PROP_A, self.std, day(20), day(21))
		with self.assertRaises(frappe.ValidationError):
			change_waitlist_room_type(confirmed.name, self.dlx)

	def test_only_an_active_type_of_the_same_property(self):
		other = make_room_type(PROP_B, "OTH")
		with self.assertRaises(frappe.ValidationError):
			change_waitlist_room_type(self.res.name, other)
		frappe.db.set_value("Room Type", self.dlx, "disabled", 1)
		with self.assertRaises(frappe.ValidationError):
			change_waitlist_room_type(self.res.name, self.dlx)

	def test_the_change_is_logged(self):
		change_waitlist_room_type(self.res.name, self.dlx)
		self.assertTrue(frappe.db.exists("Agent Action Log", {
			"action_type": "waitlist_room_type", "reference_name": self.res.name}))
