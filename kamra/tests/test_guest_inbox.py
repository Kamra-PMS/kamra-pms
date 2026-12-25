"""Guest reviews and channel messages (#537): read from Channex (faked at
webhooks.safe_request), linked to the stay, answered back through the channel;
a reply draft never sends itself."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra import channel_manager as cm
from kamra import guest_inbox as gi
from kamra import privacy
from kamra.channels import channex


class FakeResponse:
	headers = {}
	text = ""

	def __init__(self, status, body):
		self.status_code, self.body = status, body

	def json(self):
		return self.body


class FakeChannex:
	def __init__(self, pid, ref):
		self.pid, self.ref = pid, ref
		self.calls, self.status = [], 200
		self.reviews, self.threads, self.messages = [], [], {}

	def __call__(self, method, url, params=None, json=None, headers=None, **kwargs):
		self.calls.append((method, url.split("/api/v1/")[-1], json))
		path = url.split("/api/v1/")[-1]
		if self.status != 200:
			return FakeResponse(self.status, {"errors": {"code": "forbidden"}})
		prop = {"property": {"data": {"id": self.pid, "type": "property"}}}
		if method == "GET" and path == "reviews":
			return FakeResponse(200, {"data": [{"id": r["id"], "attributes": r, "relationships": dict(
				prop, booking={"data": {"id": "bk-1"}})} for r in self.reviews], "meta": {"total": len(self.reviews)}})
		if method == "POST" and path.startswith("reviews/") and path.endswith("/reply"):
			return FakeResponse(200, {"data": {"id": path.split("/")[1], "attributes": {"reply": json["reply"]["reply"]}}})
		if method == "GET" and path == "message_threads":
			return FakeResponse(200, {"data": [{"id": t, "attributes": {"message_count": len(m)}, "relationships": dict(
				prop, booking={"data": {"id": "bk-1"}})} for t, m in self.messages.items()], "meta": {"total": 1}})
		if method == "GET" and path.startswith("message_threads/") and path.endswith("/messages"):
			msgs = self.messages[path.split("/")[1]]
			return FakeResponse(200, {"data": [{"id": m["id"], "attributes": m} for m in msgs], "meta": {"total": len(msgs)}})
		if method == "POST" and path.startswith("message_threads/"):
			tid = path.split("/")[1]
			new = {"id": f"m-{len(self.messages[tid]) + 1}", "message": json["message"]["message"],
			       "sender": "property", "inserted_at": "2026-12-01T10:05:00Z"}
			self.messages[tid].append(new)
			return FakeResponse(200, {"data": {"id": new["id"], "attributes": new}})
		if method == "GET" and path == "bookings/bk-1":
			return FakeResponse(200, {"data": {"id": "bk-1", "attributes": {"ota_reservation_code": self.ref}}})
		raise AssertionError(f"unexpected call {method} {path}")


class GuestInboxTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		tag = frappe.generate_hash(length=8)
		self.pid, self.ref = "chx-" + tag, "TEST-INBOX-" + tag
		self.property = frappe.get_doc({"doctype": "Property", "property_name": "TEST INBOX " + tag,
			"country": "Uganda", "currency": "UGX"}).insert(ignore_permissions=True).name
		self.room_type = frappe.get_doc({"doctype": "Room Type", "property": self.property,
			"room_type_code": "STD", "room_type_name": "Garden Room", "base_price": 1000,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": self.property, "room_type": self.room_type,
			"room_number": "101"}).insert(ignore_permissions=True)
		self.guest = frappe.get_doc({"doctype": "Guest", "first_name": "Amina",
			"last_name": "Inbox" + tag}).insert(ignore_permissions=True).name
		self.stay = frappe.get_doc({"doctype": "Reservation", "property": self.property, "guest": self.guest,
			"room_type": self.room_type, "check_in_date": nowdate(), "check_out_date": add_days(nowdate(), 2),
			"adults": 2, "source": "OTA", "channel": "Booking.com", "ota_ref": self.ref,
			"status": "Confirmed"}).insert(ignore_permissions=True).name
		self.conn = frappe.get_doc({"doctype": "Channel Manager Connection", "property": self.property,
			"provider": "Channex", "active": 1, "external_property_id": self.pid, "api_key": "k",
			"webhook_secret": "s"}).insert(ignore_permissions=True)
		self.api = FakeChannex(self.pid, self.ref)

	def pull(self):
		with patch("kamra.webhooks.safe_request", self.api), patch.object(frappe.db, "commit"):
			return gi.pull_inbox(self.conn.name)

	def review(self, **kw):
		r = {"id": "rv-1", "ota": "BookingCom", "ota_reservation_id": self.ref, "overall_score": 9.2,
		     "content": "Spotless room and the staff were so helpful. Breakfast was great.",
		     "guest_name": "Amina", "received_at": "2026-12-01T09:00:00Z", "is_replied": False}
		r.update(kw)
		self.api.reviews.append(r)
		return r

	def test_a_review_links_to_the_stay_and_a_draft_never_sends(self):
		self.review()
		self.pull()
		rev = frappe.get_doc("Guest Review", {"connection": self.conn.name, "external_id": "rv-1"})
		self.assertEqual((rev.reservation, rev.guest, rev.score, rev.reply_status),
		                 (self.stay, self.guest, 9.2, "Not replied"))
		calls = len(self.api.calls)
		with patch("kamra.webhooks.safe_request", self.api):
			out = gi.draft_review_reply(rev.name, "formal")
		self.assertEqual(len(self.api.calls), calls, "a draft must not call the channel")
		self.assertFalse(out["sent"])
		self.assertTrue(out["draft"].startswith("Dear Amina,"))
		for words in ("the cleanliness", "our team", "the food", "Garden Room", "2 nights", "delighted"):
			self.assertIn(words, out["draft"])
		self.assertEqual(frappe.db.get_value("Guest Review", rev.name, "reply_status"), "Draft")
		with patch("kamra.webhooks.safe_request", self.api):
			gi.send_review_reply(rev.name, "Thank you, Amina!")
		self.assertEqual(self.api.calls[-1], ("POST", "reviews/rv-1/reply", {"reply": {"reply": "Thank you, Amina!"}}))
		rev.reload()
		self.assertEqual((rev.reply_status, rev.reply), ("Replied", "Thank you, Amina!"))

	def test_tone_follows_the_score_and_style(self):
		self.review(overall_score=3, content="The room was dirty and noisy.")
		self.pull()
		name = frappe.db.get_value("Guest Review", {"connection": self.conn.name})
		draft = gi.draft_review_reply(name, "casual")["draft"]
		self.assertTrue(draft.startswith("Hey Amina!"))
		self.assertIn("We are sorry that the cleanliness, your room and the noise did not meet", draft)

	def test_the_agent_cannot_send_a_reply(self):
		self.review()
		self.pull()
		name = frappe.db.get_value("Guest Review", {"connection": self.conn.name})
		with patch("frappe.get_roles", return_value=["Kamra Agent"]), \
		     patch.object(frappe.session, "user", "agent@test.local"), \
		     patch("kamra.webhooks.safe_request", self.api), self.assertRaises(frappe.PermissionError):
			gi.send_review_reply.__wrapped__(name, "Thanks")

	def test_messages_thread_under_the_stay_and_replies_go_back(self):
		self.api.messages["th-1"] = [
			{"id": "m-1", "message": "Can we check in early?", "sender": "guest", "inserted_at": "2026-12-01T10:00:00Z"}]
		self.pull()
		self.pull()  # nothing new: the thread is not read twice
		msgs = gi.reservation_messages(reservation=self.stay)
		self.assertEqual([(m["direction"], m["content"]) for m in msgs], [("Inbound", "Can we check in early?")])
		self.assertEqual(gi.message_threads(self.property)[0]["reservation"], self.stay)
		with patch("kamra.webhooks.safe_request", self.api):
			gi.send_reservation_message(text="Yes, from noon.", reservation=self.stay)
		self.assertEqual(self.api.calls[-1][:2], ("POST", "message_threads/th-1/messages"))
		self.pull()  # our own message comes back from the channel: stored once
		self.assertEqual([m["direction"] for m in gi.reservation_messages(reservation=self.stay)],
		                 ["Inbound", "Outbound"])

	def test_webhook_routes_a_message_without_a_booking_pull(self):
		payload = {"event": "message", "property_id": self.pid, "timestamp": "2026-12-01T11:00:00Z",
		           "payload": {"id": "m-9", "message": "Is parking free?", "sender": "guest",
		                       "property_id": self.pid, "booking_id": "bk-1", "message_thread_id": "th-9"}}
		with patch("frappe.enqueue") as enqueue:
			self.assertTrue(gi.route_webhook(self.conn, channex, payload))
		self.assertEqual(enqueue.call_args.args[0], "kamra.guest_inbox.apply_inbox_event")
		with patch("kamra.webhooks.safe_request", self.api):
			gi.apply_inbox_event(self.conn.name, payload)
		self.assertEqual(frappe.db.get_value("OTA Message", {"external_id": "m-9"}, "reservation"), self.stay)
		# through the connection's webhook: no booking pull is queued
		frappe.local.request = None
		with patch("frappe.enqueue") as enqueue:
			cm.webhook(connection=self.conn.name, secret="s", **payload)
		self.assertEqual([c.args[0] for c in enqueue.call_args_list], ["kamra.guest_inbox.apply_inbox_event"])

	def test_without_the_app_channex_403_is_reported(self):
		self.api.status = 403
		out = self.pull()
		self.assertIn("Messages & Reviews", out["error"])
		row = [s for s in gi.inbox_support(self.property) if s["connection"] == self.conn.name][0]
		self.assertTrue(row["reviews"] and row["messages"])
		self.assertIn("Messages & Reviews", row["error"])
		self.assertFalse(frappe.get_all("Error Log", filters={"method": f"OTA inbox pull failed: {self.conn.name}"}))
		with patch("frappe.enqueue") as enqueue:
			gi.pull_all_inbox()  # tried again tomorrow, not every 15 minutes
		self.assertNotIn(self.conn.name, [c.kwargs.get("connection") for c in enqueue.call_args_list])
		frappe.cache.delete_value(gi._no_app_key(self.conn.name))

	def test_a_time_without_an_offset_is_utc(self):
		with patch("frappe.utils.get_system_timezone", return_value="Asia/Kolkata"):
			self.assertEqual(str(gi._when("2021-07-28T04:25:15.000000")), "2021-07-28 09:55:15")
			self.assertEqual(str(gi._when("2021-07-28T04:25:15Z")), "2021-07-28 09:55:15")

	def test_staah_and_aiosell_say_not_supported(self):
		self.assertFalse(gi._supports("STAAH", "reviews"))
		self.assertFalse(gi._supports("AioSell", "messages"))

	def test_export_and_erase_cover_reviews_and_messages(self):
		self.review()
		self.api.messages["th-1"] = [
			{"id": "m-1", "message": "Hi, Amina here", "sender": "guest", "inserted_at": "2026-12-01T10:00:00Z"}]
		self.pull()
		data = privacy.export_guest_data(self.guest)
		self.assertEqual(len(data["reviews"]), 1)
		self.assertEqual(data["channel_messages"][0]["content"], "Hi, Amina here")
		privacy.erase_guest(self.guest)
		self.assertEqual(frappe.db.get_value("OTA Message", {"external_id": "m-1"}, ["content", "guest"]),
		                 ("[erased]", None))
		rev = frappe.db.get_value("Guest Review", {"external_id": "rv-1", "connection": self.conn.name},
		                          ["content", "guest", "guest_name"], as_dict=True)
		self.assertEqual((rev.content, rev.guest), ("[erased]", None))
		self.assertNotEqual(rev.guest_name, "Amina")
