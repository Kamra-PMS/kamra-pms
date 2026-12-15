"""Post-stay and win-back messages (#539): only with marketing consent, one
per guest, kind and stay, draft mode never sends, repeat guests get their
own wording."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.utils import add_months

from kamra import guest_outreach as go
from kamra import settings
from kamra.privacy import set_marketing_consent
from kamra.tests.audit_fixtures import (
	TODAY,
	AuditTestCase,
	d,
	make_guest,
	make_property,
	make_reservation,
	make_room_type,
)

PROP = "UT Outreach"  # its own property: shared test sites run other suites on UT Audit A


class GuestOutreachTestCase(AuditTestCase):
	properties = (PROP,)

	def setUp(self):
		super().setUp()
		frappe.local.lang = "en"
		make_property(PROP)
		self.rt = make_room_type(PROP, "STD", base_price=1000)
		self.mode = "Send"
		real = settings.get_setting
		self._stack.enter_context(patch.object(
			settings, "get_setting",
			lambda prop, key, default=None: {"guest_outreach": self.mode, "winback_months": 6}[key]
			if key in ("guest_outreach", "winback_months") else real(prop, key, default)))
		self.mails = []
		self._stack.enter_context(patch.object(
			frappe, "sendmail", lambda **kw: self.mails.append(kw)))
		# no WhatsApp line: email is the channel unless a test says otherwise
		self._stack.enter_context(patch("kamra.whatsapp._conn", lambda prop: None))

	def guest(self, name, consent=True):
		g = make_guest(name, email=f"{name.lower().replace(' ', '.')}@example.com",
		               phone="+91 98000 05390")
		if consent:
			set_marketing_consent(g, 1, "Desk", PROP)
		return g

	def stay(self, guest, check_in, check_out):
		res = make_reservation(PROP, self.rt, check_in, check_out, guest=guest)
		frappe.db.set_value("Reservation", res.name, "status", "Checked Out")
		return res.name

	def rows(self, guest, kind="Post-stay"):
		return frappe.get_all("Guest Outreach", filters={"guest": guest, "kind": kind},
		                      fields=["name", "status", "repeat_guest", "message", "channel"])

	def test_no_consent_means_nothing(self):
		g = self.guest("UT Outreach NoConsent", consent=False)
		self.stay(g, d(-3), d(-1))
		go.run_guest_outreach(TODAY)
		self.assertEqual(self.rows(g), [])
		self.assertEqual(self.mails, [])

	def test_second_run_sends_no_duplicate(self):
		g = self.guest("UT Outreach Once")
		self.stay(g, d(-3), d(-1))
		go.run_guest_outreach(TODAY)
		go.run_guest_outreach(TODAY)
		go.run_guest_outreach(d(1))  # the next day's window still covers it
		rows = self.rows(g)
		self.assertEqual(len(rows), 1, rows)
		self.assertEqual(rows[0].status, "Sent")
		self.assertEqual(len(self.mails), 1)
		self.assertEqual(self.mails[0]["recipients"], ["ut.outreach.once@example.com"])

	def test_draft_mode_never_sends_until_approved(self):
		self.mode = "Draft for review"
		g = self.guest("UT Outreach Draft")
		self.stay(g, d(-3), d(-1))
		go.run_guest_outreach(TODAY)
		go.run_guest_outreach(TODAY)
		self.assertEqual(self.mails, [])
		drafts = go.outreach_drafts(PROP)
		mine = [x for x in drafts if x.guest == g]
		self.assertEqual(len(mine), 1, drafts)
		out = go.approve_outreach(mine[0].name)
		self.assertEqual(out["status"], "Sent")
		self.assertEqual(len(self.mails), 1)
		self.assertEqual(frappe.db.get_value("Guest Outreach", mine[0].name, "approved_by"),
		                 "Administrator")
		with self.assertRaises(frappe.ValidationError):
			go.approve_outreach(mine[0].name)  # no second send
		self.assertEqual(len(self.mails), 1)

	def test_discard_keeps_the_record_and_sends_nothing(self):
		self.mode = "Draft for review"
		g = self.guest("UT Outreach Discard")
		self.stay(g, d(-3), d(-1))
		go.run_guest_outreach(TODAY)
		name = self.rows(g)[0].name
		go.discard_outreach(name)
		go.run_guest_outreach(TODAY)
		self.assertEqual([r.status for r in self.rows(g)], ["Discarded"])
		self.assertEqual(self.mails, [])

	def test_consent_withdrawn_after_drafting_is_not_sent(self):
		self.mode = "Draft for review"
		g = self.guest("UT Outreach Withdrawn")
		self.stay(g, d(-3), d(-1))
		go.run_guest_outreach(TODAY)
		set_marketing_consent(g, 0, "Desk", PROP)
		out = go.approve_outreach(self.rows(g)[0].name)
		self.assertEqual(out["status"], "Failed")
		self.assertEqual(self.mails, [])

	def test_off_does_nothing(self):
		self.mode = "Off"
		g = self.guest("UT Outreach Off")
		self.stay(g, d(-3), d(-1))
		go.run_guest_outreach(TODAY)
		self.assertEqual(self.rows(g), [])

	def test_repeat_guest_gets_the_repeat_wording(self):
		first = self.guest("UT Outreach First")
		self.stay(first, d(-3), d(-1))
		repeat = self.guest("UT Outreach Repeat")
		self.stay(repeat, d(-90), d(-88))
		self.stay(repeat, d(-3), d(-1))
		go.run_guest_outreach(TODAY)
		a, b = self.rows(first)[0], self.rows(repeat)[0]
		self.assertEqual((a.repeat_guest, b.repeat_guest), (0, 1))
		self.assertIn("Thank you for staying with us", a.message)
		self.assertIn("Thank you for coming back", b.message)

	def test_winback_after_the_set_months_unless_booked_again(self):
		last = str(add_months(TODAY, -6))
		lapsed = self.guest("UT Outreach Lapsed")
		self.stay(lapsed, frappe.utils.add_days(last, -2), last)
		booked = self.guest("UT Outreach Booked")
		self.stay(booked, frappe.utils.add_days(last, -2), last)
		make_reservation(PROP, self.rt, d(20), d(22), guest=booked)
		go.run_guest_outreach(TODAY)
		self.assertEqual([r.status for r in self.rows(lapsed, "Win-back")], ["Sent"])
		self.assertEqual(self.rows(booked, "Win-back"), [])
		go.run_guest_outreach(d(1))
		self.assertEqual(len(self.rows(lapsed, "Win-back")), 1)

	def test_whatsapp_when_the_template_is_set_and_marked_marketing(self):
		conn = SimpleNamespace(get=lambda f: "kamra_thanks" if f == "tpl_post_stay" else None)
		sent = []
		with patch("kamra.whatsapp._conn", lambda prop: conn), \
				patch("kamra.whatsapp.send_template",
				      lambda *a, **kw: sent.append((a, kw)) or {"sent": True}):
			g = self.guest("UT Outreach WA")
			self.stay(g, d(-3), d(-1))
			go.run_guest_outreach(TODAY)
		self.assertEqual(self.rows(g)[0].channel, "WhatsApp")
		self.assertEqual(len(sent), 1)
		args, kw = sent[0]
		self.assertEqual(args[2], "kamra_thanks")
		self.assertTrue(kw["marketing"])
		self.assertEqual(self.mails, [])

	def test_wording_is_translated(self):
		subject, body = go.wording("Post-stay", False, "Hotel X", "ar")
		self.assertNotIn("Thank you", subject)
		self.assertIn("Hotel X", subject)
