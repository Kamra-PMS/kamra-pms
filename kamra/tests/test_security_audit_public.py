"""Security audit run 1: the anonymous booking engine (public_api)."""

from __future__ import annotations

import frappe
from frappe.utils import add_days, nowdate

from kamra import public_api
from kamra.authz import hidden_blacklist_message
from kamra.tests.audit_fixtures import (
	AuditTestCase,
	make_guest,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

PROP = "UT SecAudit Public"
# the per-IP rate limit is not under test
book = getattr(public_api.book, "__wrapped__", public_api.book)
submit = getattr(public_api.precheckin_submit, "__wrapped__", public_api.precheckin_submit)


class PublicBookingSecurityTestCase(AuditTestCase):
	properties = (PROP,)

	def setUp(self):
		super().setUp()
		frappe.local.lang = "en"
		make_property(PROP, booking_engine_enabled=1)
		self.rt = make_room_type(PROP, "STD", base_price=1000)
		make_room(PROP, self.rt, "101")

	def stay(self, day=30, **kw):
		return dict(property=PROP, room_type=self.rt, check_in_date=add_days(nowdate(), day),
		            check_out_date=add_days(nowdate(), day + 1), adults=1, **kw)

	def test_blacklisted_number_gets_the_hidden_refusal(self):
		make_guest("UT", last_name="Listed", phone="919800071001", blacklisted=1,
		           blacklist_reason="ut-secret-reason")
		with self.assertRaises(frappe.ValidationError) as cm:
			book(guest_name="Someone Else", phone="919800071001", **self.stay())
		self.assertNotIn("ut-secret-reason", str(cm.exception))
		self.assertNotIn("Listed", str(cm.exception))
		self.assertEqual(str(cm.exception), hidden_blacklist_message())

	def test_negative_children_are_refused(self):
		with self.assertRaises(frappe.ValidationError):
			book(guest_name="UT Neg", phone="919800071002", children=-10, **self.stay())
		with self.assertRaises(frappe.ValidationError):
			public_api.search_stay(PROP, add_days(nowdate(), 30), add_days(nowdate(), 31),
			                       adults=1, children=-10)

	def test_closed_or_disabled_property_takes_no_public_booking(self):
		for closed in ({"booking_engine_enabled": 0}, {"disabled": 1}):
			frappe.db.set_value("Property", PROP, {"booking_engine_enabled": 1, "disabled": 0, **closed})
			frappe.clear_document_cache("Property", PROP)
			with self.assertRaises(frappe.ValidationError):
				book(guest_name="UT Closed", phone="919800071003", **self.stay())
			with self.assertRaises(frappe.ValidationError):
				public_api.search_stay(PROP, add_days(nowdate(), 30), add_days(nowdate(), 31), adults=1)

	def test_reused_profile_keeps_its_email_and_consent(self):
		victim = make_guest("UT", last_name="Victim", phone="919800071004",
		                    email="victim@example.invalid")
		out = book(guest_name="UT Victim", phone="919800071004", email="other@example.invalid",
		           marketing_consent=1, **self.stay())
		self.assertEqual(frappe.db.get_value("Reservation", out["reservation"], "guest"), victim)
		g = frappe.db.get_value("Guest", victim, ["email", "marketing_consent"], as_dict=True)
		self.assertEqual((g.email, g.marketing_consent), ("victim@example.invalid", 0))

	def test_identity_verified_on_another_stay_stays_locked(self):
		guest = make_guest("UT Verified", phone="919800071005", id_number="VERIFIED123")
		link = make_reservation(PROP, self.rt, add_days(nowdate(), 40), add_days(nowdate(), 41),
		                        guest=guest)
		verified = make_reservation(PROP, self.rt, add_days(nowdate(), 50), add_days(nowdate(), 51),
		                            guest=guest)
		frappe.db.set_value("Reservation", verified.name, "precheckin_status", "Verified")
		token = frappe.generate_hash(length=32)
		frappe.db.set_value("Reservation", link.name, "precheckin_token", token)
		with self.assertRaises(frappe.ValidationError):
			submit(token=token, id_type="Passport", id_number="CHANGED999")
		self.assertEqual(frappe.db.get_value("Guest", guest, "id_number"), "VERIFIED123")
