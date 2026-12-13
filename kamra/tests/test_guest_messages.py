"""Automatic guest messages: on per property and channel, the property's own
text, at most once per stay, message and channel (kamra.guest_messages)."""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.utils import add_days, add_to_date, now_datetime, nowdate

from kamra import guest_messages as gm
from kamra.prearrival import run_prearrival_outreach
from kamra.settings import clear_cache, write_kv
from kamra.tests.audit_fixtures import (PROP_A, AuditTestCase, make_guest,
                                        make_property, make_reservation, make_room_type)


def setting(key, value):
	write_kv(PROP_A, key, value)
	clear_cache(PROP_A)


class TestGuestMessages(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		make_property(PROP_A, auto_send_checkin_links=0, email="desk@ut-audit.example")
		frappe.db.delete("Channel Provider Connection", {"property": PROP_A})
		frappe.db.delete("Property Setting", {"property": PROP_A,
		                                      "setting_key": ("like", "msg_%")})
		clear_cache(PROP_A)
		self.rt = make_room_type(PROP_A)
		tomorrow = add_days(nowdate(), 1)
		self.guest = make_guest(email="guest@ut-audit.example", phone="+919800000071")
		self.res = make_reservation(PROP_A, self.rt, tomorrow, add_days(tomorrow, 2),
		                            guest=self.guest)
		self._stack.enter_context(patch("kamra.booking_requests._email_ready", return_value=True))
		self.mail = self._stack.enter_context(patch("frappe.sendmail"))

	def tearDown(self):
		super().tearDown()
		clear_cache(PROP_A)

	def _gateway(self):
		frappe.get_doc({"doctype": "Channel Provider Connection", "property": PROP_A,
		                "channel": "WhatsApp", "provider": "Custom",
		                "active": 1}).insert(ignore_permissions=True)

	def _rows(self, **f):
		return frappe.get_all("Stay Message", filters={"reservation": self.res.name, **f},
		                      fields=["event", "channel", "status", "error"])

	def test_off_unless_turned_on(self):
		# email is off by default, and WhatsApp has no line here
		self.assertEqual(gm.channels(PROP_A, "Confirmation"), [])
		self.assertEqual(gm.send_event(self.res.name, "Confirmation"), {})
		self.mail.assert_not_called()

	def test_a_confirmed_booking_queues_the_confirmation(self):
		setting("msg_confirmation_email", 1)
		with patch("frappe.enqueue") as enq:
			res = make_reservation(PROP_A, self.rt, add_days(nowdate(), 3),
			                       add_days(nowdate(), 4), guest=self.guest)
		self.assertIn(("kamra.guest_messages.send_event",),
		              [c.args for c in enq.call_args_list])
		self.assertIn(res.name, [c.kwargs.get("reservation") for c in enq.call_args_list])

	def test_express_check_out_invoice_is_not_sent_again(self):
		setting("msg_checkout_email", 1)
		gm.mark_sent(self.res, "Check-out", "Email")  # express check-out sent the invoice
		gm.mark_sent(self.res, "Check-out", "Email")  # twice is harmless
		self.assertEqual(gm.send_event(self.res.name, "Check-out"), {"Email": None})
		self.mail.assert_not_called()
		self.assertEqual(len(self._rows(event="Check-out", status="Sent")), 1)

	def test_confirmation_email_uses_the_property_text_and_goes_once(self):
		setting("msg_confirmation_email", 1)
		setting("msg_confirmation_subject", "Booked: {booking_ref} {unknown}")
		setting("msg_confirmation_text", "Hi {guest_name}\n\nLink {checkin_link}")
		self.assertEqual(gm.send_event(self.res.name, "Confirmation"), {"Email": "Sent"})
		kw = self.mail.call_args.kwargs
		self.assertEqual(kw["recipients"], ["guest@ut-audit.example"])
		self.assertEqual(kw["subject"], f"Booked: {self.res.name} {{unknown}}")
		self.assertIn("/kamra/checkin/", kw["message"])
		self.assertIn('<a href="', kw["message"])
		self.assertEqual(kw["reply_to"], "desk@ut-audit.example")
		# a second run (a retry, the status flipping back) sends nothing more
		self.assertEqual(gm.send_event(self.res.name, "Confirmation"), {"Email": None})
		self.assertEqual(self.mail.call_count, 1)
		self.assertEqual(len(self._rows(event="Confirmation", status="Sent")), 1)

	def test_booker_only_stay_gets_whatsapp_on_the_booker_phone_not_email(self):
		setting("msg_confirmation_email", 1)
		self._gateway()
		# a gateway line may send its own confirmation: off until turned on
		self.assertEqual(gm.channels(PROP_A, "Confirmation"), ["Email"])
		setting("msg_confirmation_whatsapp", 1)
		frappe.db.set_value("Reservation", self.res.name,
		                    {"contact_preference": "Booker", "booked_by_phone": "+919800000072"})
		with patch("kamra.agents_channels.send_outbound",
		           return_value={"sent": True}) as wa:
			out = gm.send_event(self.res.name, "Confirmation")
		self.assertEqual(out, {"Email": None, "WhatsApp": "Sent"})
		self.mail.assert_not_called()
		self.assertEqual([c.args[2] for c in wa.call_args_list], ["+919800000072"])

	def test_meta_line_without_the_template_skips_whatsapp(self):
		setting("msg_checkin_whatsapp", 1)
		frappe.get_doc({"doctype": "Channel Provider Connection", "property": PROP_A,
		                "channel": "WhatsApp", "provider": "Meta Business",
		                "active": 1}).insert(ignore_permissions=True)
		self.assertEqual(gm.channels(PROP_A, "Check-in"), [])
		# a Meta line keeps the WhatsApp confirmation it sent before
		clear_cache(PROP_A)
		from kamra.settings import get_setting
		self.assertEqual(get_setting(PROP_A, "msg_confirmation_whatsapp"), 1)

	def test_checkin_welcome_once_and_a_failure_is_not_retried(self):
		setting("msg_checkin_whatsapp", 1)
		self._gateway()
		frappe.db.set_value("Reservation", self.res.name,
		                    {"status": "Checked In", "actual_check_in": now_datetime()})
		with patch("kamra.agents_channels.send_outbound",
		           return_value={"sent": False, "reason": "provider_error"}) as wa:
			gm.run_stay_messages()
			gm.run_stay_messages()
		self.assertEqual(wa.call_count, 1)
		self.assertEqual(self._rows(), [frappe._dict(event="Check-in", channel="WhatsApp",
		                                             status="Failed", error="provider_error")])

	def test_checkout_thanks_waits_for_the_bills_and_attaches_the_invoice(self):
		setting("msg_checkout_email", 1)
		frappe.db.set_value("Reservation", self.res.name,
		                    {"status": "Checked Out", "actual_check_out": now_datetime()})
		gm.run_stay_messages()
		self.mail.assert_not_called()  # the desk is still closing the bills
		frappe.db.set_value("Reservation", self.res.name, "actual_check_out",
		                    add_to_date(now_datetime(), minutes=-20))
		with patch("kamra.guest_messages._invoices",
		           return_value=[frappe._dict(name="F-1", invoice_number="INV-UT-1")]), \
				patch("kamra.guest_messages.invoice_html", return_value="<html>bill</html>"):
			gm.run_stay_messages()
			gm.run_stay_messages()
		self.assertEqual(self.mail.call_count, 1)
		att = self.mail.call_args.kwargs["attachments"]
		self.assertEqual(att, [{"fname": "INV-UT-1.html", "fcontent": b"<html>bill</html>"}])

	def test_prearrival_email_sends_the_link_and_marks_it(self):
		setting("msg_prearrival_email", 1)
		run_prearrival_outreach(horizon_days=2)
		self.assertEqual(self.mail.call_count, 1)
		self.assertIn("/kamra/checkin/", self.mail.call_args.kwargs["message"])
		self.assertIsNotNone(frappe.db.get_value("Reservation", self.res.name,
		                                         "precheckin_link_sent"))
		run_prearrival_outreach(horizon_days=2)
		self.assertEqual(self.mail.call_count, 1)
