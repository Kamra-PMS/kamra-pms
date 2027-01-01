"""Guest inbox (#537) parts that need no tables: the Channex wire format
(faked at webhooks.safe_request) and the draft rules."""

import unittest
from unittest.mock import patch

from kamra import guest_inbox as gi
from kamra.channels import channex
from kamra.tests import test_guest_inbox as fake


class Conn:
	external_property_id = "chx-p"
	endpoint = None
	name = "CMC-TEST"

	def get_password(self, *args, **kwargs):
		return "key"


class GuestInboxRulesTest(unittest.TestCase):
	def setUp(self):
		self.conn, self.api = Conn(), fake.FakeChannex("chx-p", "REF-1")

	def test_reviews_are_read_for_this_property_only(self):
		self.api.reviews = [{"id": "rv-1", "ota": "AirBNB", "ota_reservation_id": "REF-1", "overall_score": 8,
		                     "content": "Lovely", "guest_name": "Ana", "is_replied": True, "reply": "Thanks"}]
		with patch("kamra.webhooks.safe_request", self.api):
			out = channex.fetch_reviews(self.conn)
		self.assertEqual(out, [{"external_id": "rv-1", "source": "AirBNB", "score": 8, "content": "Lovely",
		                        "guest_name": "Ana", "received_at": None, "reply": "Thanks", "replied": True,
		                        "ota_reservation_id": "REF-1", "booking_id": "bk-1"}])
		self.conn.external_property_id = "someone-else"
		with patch("kamra.webhooks.safe_request", self.api):
			self.assertEqual(channex.fetch_reviews(self.conn), [])

	def test_reply_and_message_bodies(self):
		self.api.messages["th-1"] = []
		with patch("kamra.webhooks.safe_request", self.api):
			channex.reply_review(self.conn, "rv-1", "Thank you")
			sent = channex.send_message(self.conn, "Hello", thread_id="th-1")
			self.assertEqual(channex.booking_reference(self.conn, "bk-1"), "REF-1")
		self.assertEqual(self.api.calls[0], ("POST", "reviews/rv-1/reply", {"reply": {"reply": "Thank you"}}))
		self.assertEqual(self.api.calls[1], ("POST", "message_threads/th-1/messages", {"message": {"message": "Hello"}}))
		self.assertEqual((sent["external_id"], sent["thread_id"], sent["sender"]), ("m-1", "th-1", "property"))

	def test_threads_and_their_messages(self):
		self.api.messages["th-1"] = [{"id": "m-1", "message": "", "sender": "guest", "attachments": ["attachments/a1"]}]
		with patch("kamra.webhooks.safe_request", self.api):
			thread = channex.fetch_threads(self.conn)[0]
			self.assertEqual(channex.fetch_messages(self.conn, thread)[0]["attachments"], ["attachments/a1"])
		self.assertEqual((thread["thread_id"], thread["booking_id"], thread["count"]), ("th-1", "bk-1", 1))

	def test_the_api_key_goes_to_channex_only(self):
		sent = []

		def web(method, url, headers=None, **kwargs):
			sent.append((url, headers))
			if "channex" in url:
				r = fake.FakeResponse(302, {})
				r.headers = {"location": "https://files.example.com/a1.jpg"}
				return r
			r = fake.FakeResponse(200, {})
			r.headers, r.iter_content = {"content-type": "image/jpeg"}, lambda size: [b"jpg"]
			return r
		with patch("kamra.webhooks.safe_request", web), patch("kamra.webhooks.validate_target_url"):
			self.assertEqual(channex.fetch_attachment(self.conn, "attachments/a1"), (b"jpg", "image/jpeg"))
		self.assertEqual(sent, [("https://app.channex.io/api/v1/attachments/a1", {"user-api-key": "key"}),
		                        ("https://files.example.com/a1.jpg", {})])

	def test_inbox_webhooks(self):
		msg = {"event": "message", "timestamp": "2026-12-01T11:00:00Z", "payload": {
			"id": "m-9", "message": "Parking?", "sender": "guest", "property_id": "chx-p",
			"booking_id": "bk-1", "message_thread_id": "th-9"}}
		kind, item = channex.parse_inbox_webhook(self.conn, msg)
		self.assertEqual((kind, item["thread_id"], item["booking_id"], item["sent_at"]),
		                 ("message", "th-9", "bk-1", "2026-12-01T11:00:00Z"))
		kind, item = channex.parse_inbox_webhook(self.conn, {"event": "updated_review", "payload": {
			"id": "rv-2", "property_id": "chx-p", "overall_score": 4, "reviewer_name": "Bo"}})
		self.assertEqual((kind, item["guest_name"], item["score"]), ("review", "Bo", 4))
		self.assertIsNone(channex.parse_inbox_webhook(self.conn, {"event": "booking", "payload": {}}))
		other = dict(msg, payload=dict(msg["payload"], property_id="other"))
		self.assertIsNone(channex.parse_inbox_webhook(self.conn, other))
		kind, item = channex.parse_inbox_webhook(self.conn, {
			"event": "inquiry", "timestamp": "2026-12-01T11:00:00Z", "property_id": "chx-p",
			"payload": {"status": "active", "property_id": "chx-p", "message_thread_id": "th-inq",
			            "live_feed_event_id": "feed-1",
			            "booking_details": {"checkin_date": "2027-01-10", "checkout_date": "2027-01-12",
			                                "nights": 2, "number_of_adults": 2, "guest_name": "Amina",
			                                "currency": "EUR", "payout_amount": "180.00"}}})
		self.assertEqual((kind, item["sender"], item["content"], item["thread_id"], item["external_id"]),
		                 ("message", "system", "inquiry", "th-inq", "inquiry:feed-1"))
		self.assertEqual(item["details"]["check_in"], "2027-01-10")
		self.assertEqual(item["guest_name"], "Amina")
		self.assertIsNone(channex.parse_inbox_webhook(self.conn, {
			"event": "inquiry", "payload": {"property_id": "chx-p"}}))

	def test_a_channex_error_shows_its_title(self):
		body = {"errors": {"code": "validation_error", "title": "OTA does not support messages"}}
		self.assertEqual(channex.human_error(body), "OTA does not support messages")
		self.assertEqual(channex.human_error(str(body["errors"])), "OTA does not support messages")
		with patch("kamra.webhooks.safe_request", return_value=fake.FakeResponse(422, body)):
			with self.assertRaises(channex.ChannexError) as ctx:
				channex.send_message(self.conn, "Hi", thread_id="th-1")
		self.assertEqual(ctx.exception.detail, "OTA does not support messages")
		self.assertNotIn("validation_error", ctx.exception.detail)

	def test_topics_and_tone(self):
		self.assertEqual(gi._topics("Spotless ROOM, rude reception, slow Wi-Fi"), ["cleanliness", "staff", "room", "wifi"])
		self.assertEqual(gi._topics("unclean"), [])  # whole words only
		self.assertEqual([gi._tone(s) for s in (9, 7, 2, None)], ["positive", "mixed", "negative", "mixed"])
