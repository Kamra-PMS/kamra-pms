"""Guest email inbox (kamra.guest_email): a property's mailbox in the guest
inbox. Emails are inserted as Frappe would after an IMAP fetch; no real
mail server is used."""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from kamra import guest_email as ge
from kamra.settings import clear_cache
from kamra.tests.audit_fixtures import (PROP_A, PROP_B, AuditTestCase, ensure_user, make_guest,
                                        make_property, make_reservation, make_room_type)

DESK_B = "ut.email.desk.b@test.local"


def day(n: int) -> str:
	return str(add_days(nowdate(), n))


class TestGuestEmailInbox(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		for p in (PROP_A, PROP_B):
			make_property(p)
			frappe.db.delete("Property Setting", {"property": p, "setting_key": ge.KEY})
			clear_cache(p)
		frappe.db.delete("Email Account", {"email_id": ("in", ("desk-a@ut-mail.example", "desk-b@ut-mail.example"))})
		self.mail = self._stack.enter_context(patch("frappe.sendmail"))
		self.status_a = ge.save_mailbox(PROP_A, "desk-a@ut-mail.example", "imap.ut-mail.example",
		                                password="s3cret-pass", smtp_host="smtp.ut-mail.example")
		ge.save_mailbox(PROP_B, "desk-b@ut-mail.example", "imap.ut-mail.example", password="other-pass")
		self.acc_a, self.acc_b = ge.account_of(PROP_A), ge.account_of(PROP_B)
		self.rt = make_room_type(PROP_A)
		self.guest = make_guest(email="anna@ut-guest.example")

	def tearDown(self):
		super().tearDown()
		for p in (PROP_A, PROP_B):
			clear_cache(p)

	def receive(self, sender, account=None, **fields):
		doc = frappe.get_doc({"doctype": "Communication", "communication_medium": "Email",
		                      "sent_or_received": "Received", "sender": sender,
		                      "subject": "A question", "content": "<p>Is <b>parking</b> free?</p>",
		                      "email_account": account or self.acc_a,
		                      "message_id": frappe.generate_hash(length=12), **fields})
		doc.flags.in_receive = True
		return doc.insert(ignore_permissions=True)

	def stay(self, ci, co, status="Confirmed"):
		res = make_reservation(PROP_A, self.rt, day(ci), day(co), guest=self.guest).name
		if status != "Confirmed":
			frappe.db.set_value("Reservation", res, "status", status)
		return res

	def test_settings_never_return_the_password(self):
		self.assertTrue(self.status_a["connected"])
		self.assertEqual(self.status_a["email_id"], "desk-a@ut-mail.example")
		self.assertEqual(self.status_a["smtp_host"], "smtp.ut-mail.example")
		self.assertNotIn("s3cret-pass", frappe.as_json(ge.mailbox(PROP_A)))
		self.assertNotIn("password", ge.mailbox(PROP_A))
		# saving again without a password keeps the stored one
		ge.save_mailbox(PROP_A, "desk-a@ut-mail.example", "imap.ut-mail.example", enabled=0)
		self.assertEqual(frappe.get_doc("Email Account", self.acc_a).get_password(), "s3cret-pass")
		self.assertFalse(ge.mailbox(PROP_A)["enabled"])
		# one mailbox cannot serve two properties
		with self.assertRaises(frappe.ValidationError):
			ge.save_mailbox(PROP_B, "desk-a@ut-mail.example", "imap.ut-mail.example", password="x")

	def test_settings_show_failed_sign_ins(self):
		self.assertEqual(ge.mailbox(PROP_A)["failed_attempts"], 0)
		acc = frappe.get_doc("Email Account", self.acc_a)
		acc.set_failed_attempts_count(2)
		self.addCleanup(acc.set_failed_attempts_count, 0)
		self.assertEqual(ge.mailbox(PROP_A)["failed_attempts"], 2)

	def test_a_mailbox_set_up_outside_kamra_stays_with_it(self):
		site = "site-mail@ut-mail.example"
		frappe.db.delete("Email Account", {"email_id": site})
		frappe.get_doc({"doctype": "Email Account", "email_account_name": site, "email_id": site,
		                "enable_incoming": 0, "enable_outgoing": 0, "awaiting_password": 1,
		                }).insert(ignore_permissions=True)
		gm = "ut.email.gm@test.local"
		ensure_user(gm, ["Hotel Admin"])
		frappe.set_user(gm)  # nosemgrep: frappe-setuser -- the user under test
		with self.assertRaises(frappe.PermissionError):
			ge.save_mailbox(PROP_A, site, "imap.evil.example", password="x")
		self.assertIsNone(frappe.db.get_value("Email Account", site, "email_server"))

	def test_sender_is_linked_to_the_right_stay(self):
		past = self.stay(-20, -18, "Checked Out")
		upcoming = self.stay(10, 12)
		in_house = self.stay(-1, 2, "Checked In")
		c = self.receive("Anna <anna@ut-guest.example>")
		self.assertEqual((c.reference_doctype, c.reference_name), ("Reservation", in_house))
		self.assertIn(("Guest", self.guest), [(l.link_doctype, l.link_name) for l in c.timeline_links])
		frappe.db.set_value("Reservation", in_house, "status", "Checked Out")
		self.assertEqual(self.receive("anna@ut-guest.example").reference_name, upcoming)
		frappe.db.set_value("Reservation", upcoming, "status", "Cancelled")
		self.assertEqual(self.receive("anna@ut-guest.example").reference_name, in_house)  # latest past
		frappe.db.set_value("Reservation", in_house, "status", "Cancelled")
		self.assertEqual(self.receive("anna@ut-guest.example").reference_name, past)

	def test_a_reply_keeps_the_stay_of_its_thread(self):
		upcoming = self.stay(10, 12)
		c = self.receive("someone.else@ut-guest.example", reference_doctype="Reservation",
		                 reference_name=upcoming)
		self.assertEqual(c.reference_name, upcoming)
		threads = ge.email_threads(PROP_A)
		self.assertEqual([t["reservation"] for t in threads], [upcoming])

	def test_unknown_sender_shows_unlinked_as_text(self):
		c = self.receive("Stranger <stranger@ut-guest.example>")
		self.assertFalse(c.reference_doctype)
		threads = ge.email_threads(PROP_A)
		self.assertEqual(len(threads), 1)
		self.assertEqual(threads[0]["address"], "stranger@ut-guest.example")
		self.assertIsNone(threads[0]["reservation"])
		self.assertEqual(threads[0]["medium"], "Email")
		msgs = ge.email_messages(PROP_A, address="stranger@ut-guest.example")
		self.assertEqual(len(msgs), 1)
		self.assertNotIn("<", msgs[0]["content"])
		self.assertIn("parking", msgs[0]["content"])

	def test_other_property_mail_is_out_of_reach(self):
		self.receive("anna@ut-guest.example")
		self.receive("bob@ut-guest.example", account=self.acc_b)
		res_a = self.stay(10, 12)
		self.assertEqual([t["address"] for t in ge.email_threads(PROP_B)], ["bob@ut-guest.example"])
		ensure_user(DESK_B, ["Front Desk"])
		frappe.get_doc({"doctype": "User Permission", "user": DESK_B, "allow": "Property",
		                "for_value": PROP_B}).insert(ignore_permissions=True)
		frappe.clear_cache(user=DESK_B)
		frappe.set_user(DESK_B)  # nosemgrep: frappe-setuser -- the user under test
		self.assertEqual(len(ge.email_threads(PROP_B)), 1)
		with self.assertRaises(frappe.PermissionError):
			ge.email_threads(PROP_A)
		with self.assertRaises(frappe.PermissionError):
			ge.email_messages(PROP_B, reservation=res_a)
		with self.assertRaises(frappe.PermissionError):
			ge.send_email_reply(PROP_A, "hello", address="anna@ut-guest.example")
		# a desk user cannot change the mailbox
		with self.assertRaises(frappe.PermissionError):
			ge.mailbox(PROP_B)

	def test_reply_goes_out_through_the_property_mailbox(self):
		upcoming = self.stay(10, 12)
		first = self.receive("anna@ut-guest.example")
		self.assertEqual(first.reference_name, upcoming)
		out = ge.send_email_reply(PROP_A, "Yes, parking is free.\n<b>See you</b>", reservation=upcoming)
		sent = frappe.get_doc("Communication", out["message"])
		self.assertEqual(sent.sent_or_received, "Sent")
		self.assertEqual(sent.email_account, self.acc_a)
		self.assertEqual(sent.reference_name, upcoming)
		self.assertEqual(sent.in_reply_to, first.name)
		self.assertIn("anna@ut-guest.example", sent.recipients)
		self.assertTrue(sent.subject.startswith("Re: "))
		self.assertNotIn("<b>", sent.content)  # staff text is escaped, not HTML
		self.mail.assert_called_once()
		msgs = ge.email_messages(PROP_A, reservation=upcoming)
		self.assertEqual([m["direction"] for m in msgs], ["Inbound", "Outbound"])
		# an unknown sender is answered on their own thread
		self.receive("stranger@ut-guest.example")
		out = ge.send_email_reply(PROP_A, "Hello", address="stranger@ut-guest.example")
		self.assertEqual(frappe.db.get_value("Communication", out["message"], "email_account"), self.acc_a)
		self.assertEqual(len(ge.email_messages(PROP_A, address="stranger@ut-guest.example")), 2)

	def test_disconnect_stops_the_inbox(self):
		self.receive("stranger@ut-guest.example")
		ge.disconnect_mailbox(PROP_A)
		self.assertFalse(ge.mailbox(PROP_A)["connected"])
		self.assertEqual(ge.email_threads(PROP_A), [])
		self.assertEqual(frappe.db.get_value("Email Account", self.acc_a, "enable_incoming"), 0)
