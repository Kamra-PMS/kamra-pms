"""Channex bookings (#813): the webhook only names a revision, so Kamra reads
the feed, saves, then acknowledges. Channex is faked at webhooks.safe_request."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra import channel_manager as cm
from kamra.channels import channex


class FakeResponse:
	headers = {}
	text = ""

	def __init__(self, status, body):
		self.status_code, self.body = status, body

	def json(self):
		return self.body


class FakeChannex:
	def __init__(self):
		self.revisions, self.acked, self.calls, self.ack_status = [], [], [], 200

	def __call__(self, method, url, params=None, headers=None, **kwargs):
		self.calls.append((method, url, params, headers))
		if method == "GET" and url.endswith("/booking_revisions/feed"):
			data = [{"id": r["id"], "attributes": r} for r in self.revisions
			        if r["id"] not in self.acked]
			return FakeResponse(200, {"data": data, "meta": {"total": len(data)}})
		if method == "POST" and url.endswith("/ack"):
			if self.ack_status == 200:
				self.acked.append(url.split("/")[-2])
			return FakeResponse(self.ack_status, {})
		raise AssertionError(f"unexpected call {method} {url}")


class ChannexBookingsTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		tag = frappe.generate_hash(length=8)
		self.pid, self.ref = "chx-" + tag, "TEST-CHX-" + tag
		self.property = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST CHANNEX " + tag, "country": "Uganda",
			"currency": "UGX"}).insert(ignore_permissions=True).name
		self.room_type = frappe.get_doc({"doctype": "Room Type", "property": self.property,
			"room_type_code": "STD", "room_type_name": "Standard", "base_price": 1000,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		for number in ("101", "102", "103"):
			frappe.get_doc({"doctype": "Room", "property": self.property,
				"room_type": self.room_type, "room_number": number}).insert(ignore_permissions=True)
		self.conn = frappe.get_doc({"doctype": "Channel Manager Connection",
			"property": self.property, "provider": "Channex", "active": 1,
			"external_property_id": self.pid, "api_key": "own-key",
			"webhook_secret": "ut-secret"}).insert(ignore_permissions=True)
		self.map_room("chx-std")
		self.api = FakeChannex()

	def map_room(self, external_id):
		frappe.get_doc({"doctype": "Channel Room Mapping", "connection": self.conn.name,
			"room_type": self.room_type, "external_room_id": external_id}).insert(ignore_permissions=True)

	def revision(self, status="new", rooms=1, room_id="chx-std", price="1500.00", **extra):
		rev = {"id": frappe.generate_hash(length=12), "property_id": self.pid,
			"booking_id": "bk-" + self.ref, "ota_reservation_code": self.ref,
			"ota_name": "Booking.com", "status": status, "currency": "UGX",
			"arrival_date": nowdate(), "departure_date": str(add_days(nowdate(), 1)),
			"customer": {"name": "Feed", "surname": "Guest"},
			"rooms": [{"room_type_id": room_id, "occupancy": {"adults": 2},
			           "days": {nowdate(): price}} for _ in range(rooms)]}
		rev.update(extra)
		self.api.revisions.append(rev)
		return rev

	def pull(self):
		sp = "chx_" + frappe.generate_hash(length=8)
		frappe.db.savepoint(sp)
		rollback = frappe.db.rollback

		def commit():
			frappe.db.savepoint(sp)

		def worker_rollback(*args, **kwargs):
			return rollback(*args, **kwargs) if args or kwargs else rollback(save_point=sp)

		with patch("kamra.webhooks.safe_request", self.api), \
		     patch.object(frappe.db, "commit", side_effect=commit), \
		     patch.object(frappe.db, "rollback", side_effect=worker_rollback):
			cm.pull_bookings(self.conn.name)

	def stays(self):
		return {r.ota_ref: r for r in frappe.get_all(
			"Reservation", filters={"property": self.property, "status": ("!=", "Cancelled")},
			fields=["name", "ota_ref", "status", "amount_after_tax"])}

	def test_a_revision_is_booked_then_acknowledged_once(self):
		rev = self.revision()
		self.pull()
		self.assertEqual(self.stays()[self.ref].status, "Confirmed")
		self.assertEqual(float(self.stays()[self.ref].amount_after_tax), 1500)
		self.assertEqual(self.api.acked, [rev["id"]])
		method, _url, params, headers = self.api.calls[0]
		self.assertEqual((method, params["filter[property_id]"], headers["user-api-key"]),
		                 ("GET", self.pid, "own-key"))
		self.pull()
		self.assertEqual(len(self.stays()), 1)
		self.assertEqual(self.api.acked, [rev["id"]])

	def test_a_failed_ack_is_retried_without_a_second_stay(self):
		rev = self.revision()
		self.api.ack_status = 500
		self.pull()
		first = self.stays()[self.ref].name
		self.api.ack_status = 200
		self.pull()
		self.assertEqual([s.name for s in self.stays().values()], [first])
		self.assertEqual(self.api.acked, [rev["id"]])

	def test_unmapped_room_waits_with_the_later_revisions_of_its_booking(self):
		new = self.revision(room_id="chx-new")
		cancel = self.revision(status="cancelled", room_id="chx-new")
		self.pull()
		self.assertEqual((self.stays(), self.api.acked), ({}, []))
		frappe.db.set_value("Channel Room Mapping", {"connection": self.conn.name},
			"external_room_id", "chx-new")
		self.pull()
		self.assertEqual(self.api.acked, [new["id"], cancel["id"]])
		self.assertEqual(self.stays(), {})

	def test_modify_changes_rooms_and_cancel_frees_them_all(self):
		self.revision()
		self.pull()
		for rooms in (2, 1, 2):
			self.revision(status="modified", rooms=rooms, price="1600.00")
			self.pull()
			self.assertEqual(len(self.stays()), rooms)
		self.assertEqual(float(self.stays()[self.ref].amount_after_tax), 1600)
		self.revision(status="cancelled")
		self.pull()
		self.assertEqual(self.stays(), {})
		self.assertEqual(len(self.api.acked), 5)

	def test_another_propertys_revision_is_left_alone(self):
		self.revision(property_id="someone-else")
		self.pull()
		self.assertEqual((self.stays(), self.api.acked), ({}, []))

	def post_webhook(self, body):
		from frappe.app import make_form_dict
		from werkzeug.test import EnvironBuilder
		request = EnvironBuilder(method="POST", path="/api/method/kamra.channel_manager.webhook",
			query_string={"connection": self.conn.name}, json=body,
			headers={"X-Webhook-Secret": "ut-secret"}).get_request()
		before = getattr(frappe.local, "request", None), frappe.local.form_dict
		frappe.local.request = request
		make_form_dict(request)
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- test fixture: the endpoint's real caller
		try:
			return frappe.call("kamra.channel_manager.webhook", **frappe.form_dict)
		finally:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
			frappe.local.request, frappe.local.form_dict = before

	def test_id_only_and_test_webhooks_queue_a_pull_and_book_nothing(self):
		notice = {"event": "booking", "property_id": "forged",
			"payload": {"booking_id": "b", "revision_id": "r", "property_id": "forged"}}
		for body in (notice, {"event": "test", "payload": "test"}, {"event": "ari", "payload": []}):
			with patch.object(cm, "enqueue_pull") as queued:
				out = self.post_webhook(body)
			self.assertEqual(out, {"ok": True, "results": [], "queued": True})
			queued.assert_called_once_with(self.conn.name)
		self.assertEqual(self.stays(), {})

	def test_the_poll_queues_only_providers_with_a_feed(self):
		other = frappe.get_doc({"doctype": "Channel Manager Connection", "property": self.property,
			"provider": "AioSell", "active": 1, "external_property_id": self.pid}).insert(ignore_permissions=True)
		with patch.object(cm, "enqueue_pull") as queued:
			cm.pull_all_bookings()
		names = [c.args[0] for c in queued.call_args_list]
		self.assertIn(self.conn.name, names)
		self.assertNotIn(other.name, names)

	def test_notice_without_booking_details_parses_to_nothing(self):
		self.assertEqual(channex.parse_webhook(self.conn, {"event": "booking", "payload": {
			"booking_id": "b", "revision_id": "r"}}), [])
