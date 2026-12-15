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

	def test_reused_profile_without_email_is_not_taken_over(self):
		from kamra.guest_messages import recipients
		victim = make_guest("UT", last_name="Blank", phone="919800071006", id_type="Passport")
		out = book(guest_name="UT Blank", phone="919800071006", email="other@example.invalid",
		           **self.stay())
		res = frappe.get_doc("Reservation", out["reservation"])
		self.assertEqual(res.guest, victim)
		self.assertFalse(frappe.db.get_value("Guest", victim, "email"))
		# this stay's own messages still reach the address typed for it...
		self.assertEqual(recipients(res, "Email"), ["other@example.invalid"])
		# ...and no other stay of that guest's does
		later = make_reservation(PROP, self.rt, add_days(nowdate(), 60), add_days(nowdate(), 61),
		                         guest=victim)
		self.assertEqual(recipients(later, "Email"), [])
		# nor does checking in online through this stay's link write it on the profile
		token = frappe.generate_hash(length=32)
		frappe.db.set_value("Reservation", res.name, {"precheckin_token": token, "status": "Confirmed"})
		self.assertEqual(public_api.precheckin_info(token)["guest"]["email"], "other@example.invalid")
		submit(token=token, id_type="Passport", id_number="P1234567", email="other@example.invalid")
		self.assertFalse(frappe.db.get_value("Guest", victim, "email"))

	def test_matched_profile_link_cannot_change_or_read_the_profile(self):
		victim = make_guest("UT", last_name="Owner", phone="919800071008", id_type="Passport",
		                    id_number="REAL1234", nationality="India", city="Pune",
		                    address_line="1 Real Street")
		out = book(guest_name="UT Owner", phone="919800071008", email="other@example.invalid",
		           **self.stay())
		res = frappe.get_doc("Reservation", out["reservation"])
		# repeat-guest matching still links the stay for staff and stats
		self.assertEqual(res.guest, victim)
		token = frappe.generate_hash(length=32)
		frappe.db.set_value("Reservation", res.name, {"precheckin_token": token, "status": "Confirmed"})
		seen = public_api.precheckin_info(token)["guest"]
		self.assertIsNone(seen["phone"])
		self.assertNotEqual(seen["nationality"], "India")
		self.assertFalse(seen["has_id_file"])
		submit(token=token, id_type="Passport", id_number="FAKE9999", nationality="Nowhere",
		       city="Elsewhere", address_line="2 Fake Road", email="other@example.invalid")
		g = frappe.db.get_value("Guest", victim, ["id_number", "nationality", "city",
		                                          "address_line", "email"], as_dict=True)
		self.assertEqual((g.id_number, g.nationality, g.city, g.address_line, g.email),
		                 ("REAL1234", "India", "Pune", "1 Real Street", None))
		# what was typed stays on this stay, for the desk to check at arrival
		mine = frappe.parse_json(frappe.db.get_value("Reservation", res.name, "precheckin_details"))
		self.assertEqual((mine["id_number"], mine["city"]), ("FAKE9999", "Elsewhere"))
		self.assertEqual(public_api.precheckin_info(token)["guest"]["nationality"], "Nowhere")
		# a verified stay of the profile's owner is not revealed to this link
		other = make_reservation(PROP, self.rt, add_days(nowdate(), 70), add_days(nowdate(), 71),
		                         guest=victim)
		frappe.db.set_value("Reservation", other.name, "precheckin_status", "Verified")
		submit(token=token, id_type="Passport", id_number="FAKE9999")

	def test_own_profile_link_still_fills_the_profile(self):
		out = book(guest_name="UT Own", phone="919800071009", email="own@example.invalid",
		           **self.stay())
		res = frappe.get_doc("Reservation", out["reservation"])
		token = frappe.generate_hash(length=32)
		frappe.db.set_value("Reservation", res.name, {"precheckin_token": token, "status": "Confirmed"})
		submit(token=token, id_type="Passport", id_number="OWN12345", email="own@example.invalid")
		self.assertEqual(frappe.db.get_value("Guest", res.guest, "id_number"), "OWN12345")
		self.assertFalse(frappe.db.get_value("Reservation", res.name, "precheckin_details"))

	def test_new_profile_from_the_booking_page_gets_the_email(self):
		out = book(guest_name="UT Fresh", phone="919800071007", email="fresh@example.invalid",
		           **self.stay())
		guest, own = frappe.db.get_value("Reservation", out["reservation"], ["guest", "booked_by_email"])
		self.assertEqual(frappe.db.get_value("Guest", guest, "email"), "fresh@example.invalid")
		self.assertFalse(own)

	def test_voucher_check_shows_only_voucher_reasons(self):
		from unittest.mock import patch
		check = getattr(public_api.check_voucher, "__wrapped__", public_api.check_voucher)
		with patch("kamra.pricing.validate_voucher",
		           side_effect=frappe.ValidationError("Voucher 'X' does not exist.")):
			self.assertEqual(check(PROP, "X")["message"], "Voucher 'X' does not exist.")
		with patch("kamra.pricing.validate_voucher",
		           side_effect=RuntimeError("tabDiscount Voucher: db detail")), \
		     patch.object(frappe, "log_error") as logged:
			out = check(PROP, "X")
		self.assertNotIn("db detail", out["message"])
		self.assertFalse(out["ok"])
		logged.assert_called_once()

	def test_hosting_enquiry_is_off_unless_the_site_takes_leads(self):
		from unittest.mock import patch
		enquiry = getattr(public_api.hosting_enquiry, "__wrapped__", public_api.hosting_enquiry)
		with patch.dict(frappe.conf, {"kamra_hosting_enquiry": 0}):
			with self.assertRaises(frappe.DoesNotExistError):
				enquiry("UT Lead", "lead@test.local")
		self.assertFalse(frappe.db.exists("Hosting Enquiry", {"email": "lead@test.local"}))

	def test_agent_channel_signature_is_over_the_raw_body_and_recent(self):
		import hashlib
		import hmac
		import time
		from unittest.mock import patch

		from werkzeug.test import EnvironBuilder

		from kamra import agents_channels
		raw = b'{"phone_number": "+910000000000",  "text": "hi"}'

		def verify(ts, body=raw, secret="ut-secret"):
			sig = "sha256=" + hmac.new(b"ut-secret", f"{ts}.".encode() + raw,
			                           hashlib.sha256).hexdigest()
			frappe.local.request = EnvironBuilder(method="POST", data=body, headers={
				"X-Kamra-Timestamp": str(ts), "X-Kamra-Signature": sig}).get_request()
			try:
				return agents_channels._verify_signature(secret)
			finally:
				frappe.local.request = None

		now = int(time.time())
		self.assertTrue(verify(now))
		self.assertFalse(verify(now - 301))  # a replay
		self.assertFalse(verify(now, body=raw + b" "))
		self.assertFalse(verify(now, secret="other"))
		# the old re-serialised-JSON scheme only behind its site flag
		with patch.dict(frappe.conf, {"kamra_agent_channels_legacy_signature": 0}):
			self.assertFalse(agents_channels._verify_legacy_signature("ut-secret", {}))

	def test_channel_manager_secret_only_from_the_header(self):
		from kamra import channel_manager
		conn = frappe.get_doc({
			"doctype": "Channel Manager Connection", "property": PROP,
			"provider": "Custom", "active": 1, "webhook_secret": "ut-cm-secret",
		}).insert(ignore_permissions=True)
		with self.assertRaises(frappe.PermissionError):
			channel_manager.webhook(connection=conn.name, secret="ut-cm-secret")
