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
		self.reviews, self.threads, self.messages = [], {}, {}  # threads: {id: (attributes, booked)}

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
			return FakeResponse(200, {"data": [self.thread(t) for t in self.messages], "meta": {"total": len(self.messages)}})
		if method == "GET" and path.startswith("message_threads/") and path.count("/") == 1:
			return FakeResponse(200, {"data": self.thread(path.split("/")[1])})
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


	def thread(self, tid):
		attrs, booked = self.threads.get(tid, ({}, True))
		rel = {"property": {"data": {"id": self.pid, "type": "property"}}}
		if booked:
			rel["booking"] = {"data": {"id": "bk-1"}}
		return {"id": tid, "attributes": dict(attrs, message_count=len(self.messages.get(tid, []))), "relationships": rel}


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
		     patch.dict(frappe.session, {"user": "agent@test.local"}), \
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
		request = frappe._dict(data=frappe.as_json(payload).encode(), args={"connection": self.conn.name})
		with patch("frappe.enqueue") as enqueue, patch.object(frappe.local, "request", request, create=True), \
		     patch("frappe.get_request_header", return_value="s"):
			cm.webhook(connection=self.conn.name)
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
		self.assertNotIn(self.conn.name, [n for c in enqueue.call_args_list for n in c.kwargs["connections"]])
		frappe.cache.delete_value(gi._no_app_key(self.conn.name))

	def test_the_wait_after_a_403_ends_early(self):
		key = gi._no_app_key(self.conn.name)
		frappe.cache.set_value(key, 1)
		self.conn.save(ignore_permissions=True)
		self.assertIsNone(frappe.cache.get_value(key))
		frappe.cache.set_value(key, 1)
		with patch("frappe.enqueue"):
			gi.route_webhook(self.conn, channex, {"event": "review", "payload": {"id": "rv-9", "property_id": self.pid}})
		self.assertIsNone(frappe.cache.get_value(key))

	def test_a_photo_without_text_is_kept_and_shown(self):
		self.api.messages["th-1"] = [{"id": "m-1", "message": "", "sender": "guest",
		                              "attachments": ["attachments/a1"], "inserted_at": "2026-12-01T10:00:00Z"}]
		self.pull()
		msg = gi.reservation_messages(reservation=self.stay)[0]
		self.assertEqual(msg["attachments"], 1)
		self.assertTrue(gi.message_threads(self.property)[0]["has_attachment"])
		for kind, shown in (("image/jpeg", "inline"), ("text/html", "attachment"), ("image/svg+xml", "attachment")):
			with patch.object(channex, "fetch_attachment", return_value=(b"x", kind)):
				gi.message_attachment(msg["name"])
			self.assertEqual(frappe.response["display_content_as"], shown, kind)
		with self.assertRaises(frappe.DoesNotExistError):
			gi.message_attachment(msg["name"], 1)
		# the privacy clean-up reaches a message that is only a photo
		frappe.db.set_value("Property", self.property, "message_retention_days", 1)
		frappe.db.set_value("OTA Message", msg["name"], "creation", add_days(nowdate(), -5))
		with patch.object(frappe.db, "commit"):
			privacy.apply_message_retention()
		self.assertFalse(frappe.db.get_value("OTA Message", msg["name"], "attachments"))

	def test_an_enquiry_keeps_its_details_and_joins_the_stay(self):
		self.api.threads["th-1"] = ({"title": "Amina", "provider": "AirBNB"}, False)
		self.api.messages["th-1"] = [
			{"id": "m-1", "message": "inquiry", "sender": "system", "inserted_at": "2026-12-01T10:00:00Z",
			 "meta": {"booking_details": {"checkin_date": "2027-01-10", "checkout_date": "2027-01-12", "nights": 2,
			                              "number_of_adults": 2, "number_of_pets": 0, "currency": "EUR",
			                              "expected_payout_amount_accurate": "180.00", "guest_name": "Amina"}}},
			{"id": "m-2", "message": "Is it quiet?", "sender": "guest", "inserted_at": "2026-12-01T10:01:00Z"}]
		self.pull()
		thread = gi.message_threads(self.property)[0]
		self.assertEqual((thread["reservation"], thread["guest_name"], thread["channel"]), (None, "Amina", "Airbnb"))
		notice = gi.reservation_messages(thread_id="th-1", property=self.property)[0]
		self.assertEqual((notice["sender"], notice["direction"]), ("system", "Inbound"))
		self.assertEqual(notice["details"], {"check_in": "2027-01-10", "check_out": "2027-01-12", "nights": 2,
		                                     "adults": 2, "payout": "180.00", "currency": "EUR"})
		# the guest books: the webhook moves both messages to the stay
		assigned = {"event": "message_thread_booking_assigned", "property_id": self.pid,
		            "payload": {"booking_id": "bk-1", "message_thread_id": "th-1"}}
		with patch("kamra.webhooks.safe_request", self.api):
			gi.apply_inbox_event(self.conn.name, assigned)
		self.assertEqual(len(gi.reservation_messages(reservation=self.stay)), 2)
		self.assertEqual([t["reservation"] for t in gi.message_threads(self.property)], [self.stay])

	def test_a_lost_webhook_is_made_good_by_the_next_pull(self):
		self.api.threads["th-1"] = ({"title": "Amina", "provider": "Airbnb"}, False)
		self.api.messages["th-1"] = [{"id": "m-1", "message": "Hi", "sender": "guest", "inserted_at": "2026-12-01T10:00:00Z"}]
		self.pull()
		self.assertFalse(gi.reservation_messages(reservation=self.stay))
		self.api.threads["th-1"] = (self.api.threads["th-1"][0], True)
		self.pull()  # no new message, but the thread has a booking now
		self.assertEqual(len(gi.reservation_messages(reservation=self.stay)), 1)

	def test_a_webhook_message_before_a_booking_gets_its_name(self):
		self.api.threads["th-7"] = ({"title": "Bo", "provider": "Airbnb"}, False)
		with patch("kamra.webhooks.safe_request", self.api):
			gi.apply_inbox_event(self.conn.name, {"event": "message", "payload": {
				"id": "m-7", "message": "Hello", "sender": "guest", "property_id": self.pid, "message_thread_id": "th-7"}})
		thread = gi.message_threads(self.property)[0]
		self.assertEqual((thread["guest_name"], thread["channel"]), ("Bo", "Airbnb"))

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

	def bell(self):
		return frappe.get_all("Kamra Notification", filters={"property": self.property},
		                      pluck="subject", order_by="creation")

	def test_a_new_message_rings_and_an_old_one_does_not(self):
		self.api.messages["th-1"] = [
			{"id": "m-1", "message": "Old", "sender": "guest", "inserted_at": "2025-01-01T10:00:00Z"},
			{"id": "m-2", "message": "Now", "sender": "guest", "inserted_at": None}]
		self.pull()
		self.assertEqual(len([s for s in self.bell() if s.startswith("New message")]), 1)

	def test_one_account_is_read_once_for_all_its_properties(self):
		second = frappe.get_doc({"doctype": "Property", "property_name": "TEST INBOX 2 " + self.pid,
		                         "country": "Uganda", "currency": "UGX"}).insert(ignore_permissions=True).name
		other = frappe.get_doc({"doctype": "Channel Manager Connection", "property": second,
		                        "provider": "Channex", "active": 1, "external_property_id": self.pid + "-b",
		                        "api_key": "k", "webhook_secret": "s"}).insert(ignore_permissions=True)
		with patch("kamra.webhooks.safe_request", self.api), patch.object(frappe.db, "commit"):
			gi.pull_account([self.conn.name, other.name])
		listed = [path for method, path, _ in self.api.calls if path in ("message_threads", "reviews")]
		self.assertEqual(sorted(listed), ["message_threads", "reviews"])

	def test_staff_can_write_before_the_guest_has(self):
		self.assertIsNone(gi.conversation(self.stay))
		cm._keep_channel_booking(self.conn, [{"channel_booking_id": "bk-1", "booking_id": self.ref}])
		self.assertEqual(gi.conversation(self.stay)["reservation"], self.stay)
		sent = {"data": {"id": "m-9", "attributes": {"id": "m-9", "message": "Welcome", "sender": "property"},
		                 "relationships": {"message_thread": {"data": {"id": "th-9"}}}}}
		with patch("kamra.webhooks.safe_request", return_value=FakeResponse(200, sent)) as api:
			gi.send_reservation_message("Welcome", reservation=self.stay)
		self.assertTrue(api.call_args.args[1].endswith("bookings/bk-1/messages"))
		self.assertEqual(gi.reservation_messages(reservation=self.stay)[0]["content"], "Welcome")
		# the site refuses it later: the message says so, and the bell
		gi.apply_inbox_event(self.conn.name, {"event": "message_failed", "property_id": self.pid,
		                                      "payload": {"id": "m-9", "error_code": "not_supported"}})
		msg = gi.reservation_messages(reservation=self.stay)[0]
		self.assertEqual((msg["status"], msg["error"]), ("Failed", "not_supported"))
		self.assertTrue([s for s in self.bell() if "not delivered" in s])

	def test_a_refused_review_reply_is_not_shown_as_replied(self):
		self.review()
		with patch("kamra.webhooks.safe_request", self.api):
			gi.apply_inbox_event(self.conn.name, {"event": "updated_review", "property_id": self.pid, "payload": {
				"id": "rv-1", "reply": "Thanks", "is_replied": True, "reply_error": "too_long"}})
		row = frappe.db.get_value("Guest Review", {"external_id": "rv-1", "connection": self.conn.name},
		                          ["reply_status", "reply_error", "draft"], as_dict=True)
		self.assertEqual((row.reply_status, row.reply_error), ("Failed", "too_long"))
		self.assertTrue(row.draft)

	def test_an_airbnb_support_notice_is_inbound_and_rings(self):
		self.api.messages["th-1"] = [
			{"id": "m-ag", "message": "Please reply by Friday.", "sender": "agent",
			 "inserted_at": None}]
		self.pull()
		msg = gi.reservation_messages(reservation=self.stay)[0]
		self.assertEqual((msg["direction"], msg["sender"], msg["status"]),
		                 ("Inbound", "agent", "Received"))
		self.assertTrue([s for s in self.bell() if "Airbnb Support" in s])
		# our own send still comes back as property, and stays outbound
		self.api.messages["th-1"].append(
			{"id": "m-us", "message": "Thanks", "sender": "property", "inserted_at": None})
		self.pull()
		ours = [m for m in gi.reservation_messages(reservation=self.stay) if m["sender"] == "property"][0]
		self.assertEqual((ours["direction"], ours["status"]), ("Outbound", "Sent"))
		self.assertFalse([s for s in self.bell() if s.startswith("New message") and "Thanks" in s])

	def test_an_inquiry_webhook_stores_once_when_the_message_also_arrives(self):
		self.api.threads["th-inq"] = ({"title": "Amina", "provider": "AirBNB"}, False)
		inquiry = {"event": "inquiry", "property_id": self.pid,
		           "payload": {"status": "active", "property_id": self.pid, "message_thread_id": "th-inq",
		                       "live_feed_event_id": "feed-1",
		                       "booking_details": {"checkin_date": "2027-01-10", "checkout_date": "2027-01-12",
		                                           "nights": 2, "number_of_adults": 2, "guest_name": "Amina",
		                                           "currency": "EUR", "payout_amount": "180.00"}}}
		with patch("frappe.enqueue") as enqueue:
			self.assertTrue(gi.route_webhook(self.conn, channex, inquiry))
		self.assertEqual(enqueue.call_args.args[0], "kamra.guest_inbox.apply_inbox_event")
		with patch("kamra.webhooks.safe_request", self.api):
			gi.apply_inbox_event(self.conn.name, inquiry)
		rows = gi.reservation_messages(thread_id="th-inq", property=self.property)
		self.assertEqual(len(rows), 1)
		self.assertEqual((rows[0]["sender"], rows[0]["direction"], rows[0]["content"]),
		                 ("system", "Inbound", "inquiry"))
		self.assertEqual(rows[0]["details"]["check_in"], "2027-01-10")
		# the same enquiry as a system message: still one notice, now under the real id
		with patch("kamra.webhooks.safe_request", self.api):
			gi.apply_inbox_event(self.conn.name, {"event": "message", "payload": {
				"id": "m-inq", "message": "inquiry", "sender": "system", "property_id": self.pid,
				"message_thread_id": "th-inq",
				"meta": {"booking_details": {"checkin_date": "2027-01-10", "guest_name": "Amina"}}}})
		self.assertEqual(len(gi.reservation_messages(thread_id="th-inq", property=self.property)), 1)
		self.assertEqual(frappe.db.get_value("OTA Message", {"thread_id": "th-inq", "sender": "system"},
		                                     "external_id"), "m-inq")
		self.assertEqual(len([s for s in self.bell() if s.startswith("New message")]), 1)

	def test_a_failed_send_stores_the_channex_title(self):
		self.api.messages["th-1"] = [
			{"id": "m-1", "message": "Hi", "sender": "guest", "inserted_at": None}]
		self.pull()
		body = {"errors": {"code": "validation_error", "title": "OTA does not support messages"}}
		with patch("kamra.webhooks.safe_request", return_value=FakeResponse(422, body)), \
		     self.assertRaises(frappe.ValidationError) as ctx:
			gi.send_reservation_message(text="Hello", reservation=self.stay)
		self.assertIn("OTA does not support messages", str(ctx.exception))
		self.assertNotIn("validation_error", str(ctx.exception))
		failed = [m for m in gi.reservation_messages(reservation=self.stay) if m["status"] == "Failed"][0]
		self.assertEqual(failed["error"], "OTA does not support messages")

	def test_all_properties_lists_only_what_the_user_may_see(self):
		self.api.messages["th-1"] = [{"id": "m-1", "message": "Hi", "sender": "guest", "inserted_at": None}]
		self.pull()
		self.assertIn(self.stay, [t["reservation"] for t in gi.message_threads(all_properties=1)])
		with patch("kamra.authz.restricted_properties", return_value=set()):
			self.assertEqual(gi.message_threads(all_properties=1), [])

