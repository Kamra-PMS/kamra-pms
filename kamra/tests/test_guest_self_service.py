"""Guest self-service on the check-in link: bill, pay, add-ons, requests."""

from __future__ import annotations

import frappe
from frappe.utils import add_days, flt, nowdate

from kamra import public_api
from kamra.folio import open_folio
from kamra.tests.audit_fixtures import (PROP_A, PROP_B, AuditTestCase, guest_folio,
                                        make_guest, make_property, make_reservation,
                                        make_room, make_room_type)


def _raw(fn):
	return getattr(fn, "__wrapped__", fn)  # past the per-IP rate limit


info = _raw(public_api.guest_stay_info)
pay = _raw(public_api.guest_pay)
add_addon = _raw(public_api.guest_add_addon)
ask = _raw(public_api.guest_request)


def _experience(prop: str, name: str, price: float, gst: float = 18, public: int = 1) -> str:
	return frappe.get_doc({
		"doctype": "Experience", "property": prop, "experience_name": name,
		"category": "Spa", "price": price, "gst_rate": gst,
		"show_on_booking_page": public, "disabled": 0,
	}).insert(ignore_permissions=True).name


class TestGuestSelfService(AuditTestCase):
	def setUp(self):
		super().setUp()
		for p in (PROP_A, PROP_B):
			make_property(p)
			frappe.db.delete("Payment Gateway Settings", {"property": p})
			frappe.db.delete("Experience", {"property": p})
		rt = make_room_type(PROP_A)
		room = make_room(PROP_A, rt, "UT-SS-101")
		today = nowdate()
		self.res = make_reservation(PROP_A, rt, today, add_days(today, 2), status="Checked In",
		                            room=room, guest=make_guest(phone="+919800077001"))
		self.token = frappe.generate_hash(length=32)
		frappe.db.set_value("Reservation", self.res.name, "precheckin_token", self.token)
		self.massage = _experience(PROP_A, "UT Massage", 1000)
		self.hidden = _experience(PROP_A, "UT Hidden", 500, public=0)
		self.elsewhere = _experience(PROP_B, "UT Elsewhere", 700)

	def _gateway(self):
		frappe.get_doc({"doctype": "Payment Gateway Settings", "property": PROP_A,
		                "gateway": "Razorpay", "enabled": 1, "test_mode": 1,
		                "webhook_secret": "ut-whsec", "key_secret": "ut-sec"}
		               ).insert(ignore_permissions=True)

	def test_the_catalogue_is_this_hotels_public_add_ons_only(self):
		names = [a.name for a in info(self.token)["addons"]]
		self.assertIn(self.massage, names)
		self.assertNotIn(self.hidden, names)
		self.assertNotIn(self.elsewhere, names)

	def test_an_add_on_posts_to_the_bill_at_the_listed_price_with_tax(self):
		before = flt(frappe.db.get_value("Folio", guest_folio(self.res.name), "balance"))
		add_addon(self.token, self.massage, qty=2)
		line = frappe.get_all("Folio Charge", filters={
			"reservation": self.res.name, "description": "UT Massage"},
			fields=["amount", "gst_rate"])
		self.assertEqual(len(line), 1)
		self.assertEqual(flt(line[0].amount), 2000)
		self.assertEqual(flt(line[0].gst_rate), 18)
		after = flt(frappe.db.get_value("Folio", guest_folio(self.res.name), "balance"))
		self.assertAlmostEqual(after - before, 2360, places=2)
		# posted once: opening the bill again does not post it twice
		open_folio(frappe.get_doc("Reservation", self.res.name))
		self.assertEqual(len(frappe.get_all("Folio Charge", filters={
			"reservation": self.res.name, "description": "UT Massage"})), 1)

	def test_an_add_on_from_outside_the_catalogue_is_refused(self):
		for exp in (self.hidden, self.elsewhere, "nope"):
			with self.assertRaises(frappe.ValidationError):
				add_addon(self.token, exp)

	def test_pay_part_of_the_balance_through_the_gateway(self):
		with self.assertRaises(frappe.ValidationError):
			pay(self.token, 10)  # no gateway set up
		self._gateway()
		due = info(self.token)["balance_due"]
		self.assertGreater(due, 0)
		self.assertTrue(info(self.token)["can_pay"])
		link = pay(self.token, 10)
		self.assertEqual(link["amount"], 10)
		self.assertTrue(link["url"])
		self.assertEqual(frappe.db.get_value("Folio", guest_folio(self.res.name),
		                                     "payment_link_amount"), 10)
		with self.assertRaises(frappe.ValidationError):
			pay(self.token, due + 1)
		with self.assertRaises(frappe.ValidationError):
			pay(self.token, -5)
		self.assertEqual(pay(self.token)["amount"], due)  # the whole balance

	def test_a_request_lands_on_the_requests_board(self):
		out = ask(self.token, "pillow", "Two please")
		t = frappe.get_doc("Service Ticket", out["ticket"])
		self.assertEqual((t.reservation, t.room, t.category, t.property),
		                 (self.res.name, self.res.room, "Housekeeping", PROP_A))
		self.assertIn("Extra pillow", t.subject)
		self.assertEqual(t.description, "Two please")
		self.assertEqual(info(self.token)["requests"][0].subject, t.subject)
		with self.assertRaises(frappe.ValidationError):
			ask(self.token, "champagne")
		with self.assertRaises(frappe.ValidationError):
			ask(self.token, "other", "  ")

	def test_another_guests_requests_and_add_ons_stay_hidden(self):
		rt = make_room_type(PROP_A)
		other = make_reservation(PROP_A, rt, add_days(nowdate(), 5), add_days(nowdate(), 6),
		                         guest=make_guest(phone="+919800077002"))
		tok2 = frappe.generate_hash(length=32)
		frappe.db.set_value("Reservation", other.name, "precheckin_token", tok2)
		ask(tok2, "towels")
		add_addon(tok2, self.massage)
		mine = info(self.token)
		self.assertEqual(mine["requests"], [])
		self.assertEqual(mine["booked_addons"], [])
		self.assertEqual(mine["reservation"], self.res.name)

	def test_the_link_stops_working_when_the_stay_ends(self):
		frappe.db.set_value("Reservation", self.res.name, "status", "Checked Out")
		for call in (lambda: info(self.token), lambda: ask(self.token, "towels"),
		             lambda: add_addon(self.token, self.massage), lambda: pay(self.token)):
			with self.assertRaises(frappe.ValidationError):
				call()
		with self.assertRaises(frappe.ValidationError):
			info("x" * 32)  # a token that opens nothing
		with self.assertRaises(frappe.ValidationError):
			info("")

	def test_public_writes_are_rate_limited(self):
		for fn in (public_api.guest_stay_info, public_api.guest_pay,
		           public_api.guest_add_addon, public_api.guest_request):
			self.assertTrue(hasattr(fn, "__wrapped__"), fn.__name__)
