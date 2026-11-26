"""The existing public booking RPC flow against real Frappe and a synthetic hotel.

Werkzeug dispatches HTTP in-process; all outbound HTTP, email and jobs are
blocked. The only booking-engine enablement is on this test's own fixture.
"""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import make_request
from frappe.utils import add_days, get_test_client, nowdate


class Beds24BookingEngineTest(IntegrationTestCase):

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- synthetic fixture setup
		self.code = "TEST-B24-ENGINE-" + frappe.generate_hash(length=8).upper()
		self.hotel = None
		self.company = None
		self.old_timezone = frappe.db.get_single_value("System Settings", "time_zone")
		self.http = self.enterContext(patch("requests.sessions.Session.request",
		    side_effect=AssertionError("External HTTP is forbidden in this test")))
		self.mail = self.enterContext(patch("frappe.sendmail",
		    side_effect=AssertionError("Email is forbidden in this test")))
		self.jobs = self.enterContext(patch("frappe.enqueue", return_value=None))
		self.addCleanup(self._remove_fixture)
		self.company = frappe.get_doc({"doctype": "PMS Company", "company_code": self.code,
		    "company_name": "Synthetic booking-engine company " + self.code}).insert().name
		self.hotel = frappe.get_doc({"doctype": "Property", "property_name": self.code,
		    "company": self.company, "currency": "THB", "timezone": "Asia/Bangkok",
		    "country": "Thailand", "booking_engine_enabled": 1, "booking_mode": "Instant",
		    "booking_payment_mode": "Pay at hotel", "overbooking_pct": 0,
		    "gst_mode": "Fixed"}).insert().name
		self.room_type = frappe.get_doc({"doctype": "Room Type", "property": self.hotel,
		    "room_type_code": "SYNTH", "room_type_name": "Synthetic standard",
		    "base_price": 1000, "base_occupancy": 2, "adults_capacity": 2,
		    "max_total_occupants": 2, "tax_percent": 0}).insert().name
		frappe.get_doc({"doctype": "Room", "property": self.hotel,
		    "room_type": self.room_type, "room_number": "SYNTH-101"}).insert()
		self.ci, self.co = str(add_days(nowdate(), 10)), str(add_days(nowdate(), 11))
		self.client = get_test_client(use_cookies=False)
		# WSGI runs in its own thread/connection, as an actual guest request.
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- publish only disposable synthetic fixtures to the local HTTP test connection

	def _remove_fixture(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- restore and clean this test's own synthetic records
		frappe.db.rollback()
		guests = set()
		if self.hotel:
			guests.update(frappe.get_all("Reservation", filters={"property": self.hotel}, pluck="guest"))
			for doctype in ("Reservation", "Room", "Room Type", "Property Setting",
			                "Kamra Notification", "Agent Action Log"):
				for name in frappe.get_all(doctype, filters={"property": self.hotel}, pluck="name"):
					frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)
			frappe.delete_doc("Property", self.hotel, force=True, ignore_permissions=True)
		for guest in guests:
			frappe.delete_doc("Guest", guest, force=True, ignore_permissions=True)
		if self.company:
			frappe.delete_doc("PMS Company", self.company, force=True, ignore_permissions=True)
		frappe.db.set_single_value("System Settings", "time_zone", self.old_timezone)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- remove only this test's committed synthetic fixtures and restore its setting
		frappe.clear_cache()

	def request(self, method, endpoint, values):
		response = make_request(target=getattr(self.client, method),
		    args=("/api/method/kamra.public_api." + endpoint,),
		    kwargs={"json": values, "base_url": "http://" + self.TEST_SITE}, site=self.TEST_SITE)
		self.assertIsNotNone(response)
		return response, response.get_json()

	def search(self, **changes):
		values = dict(property=self.hotel, check_in_date=self.ci,
		    check_out_date=self.co, adults=2, children=0)
		values.update(changes)
		return self.request("get", "search_stay", values)

	def book(self, **changes):
		values = dict(property=self.hotel, room_type=self.room_type, check_in_date=self.ci,
		    check_out_date=self.co, guest_name=self.code + " Synthetic Guest",
		    phone="+12025550191", email="synthetic@example.invalid", adults=2,
		    idempotency_key=self.code + "-booking")
		values.update(changes)
		return self.request("post", "book", values)

	def reservation_count(self):
		frappe.db.rollback()  # Observe the HTTP connection's completed transaction.
		return frappe.db.count("Reservation", {"property": self.hotel})

	def test_guest_http_quote_book_replay_and_last_room_guard(self):
		response, payload = self.search()
		self.assertEqual(response.status_code, 200, payload.get("exc_type"))
		row = next(row for row in payload["message"] if row["room_type"] == self.room_type)
		self.assertTrue(row["available"])
		self.assertEqual(row["rooms_left"], 1)
		quoted = row["quote"]["amount_after_tax"]
		self.assertGreater(quoted, 0)

		response, payload = self.book()
		self.assertEqual(response.status_code, 200, payload.get("exc_type"))
		booking = payload["message"]
		self.assertEqual(booking["status"], "Confirmed")
		self.assertEqual(booking["amount_after_tax"], quoted)
		self.assertTrue(booking["pay_at_hotel"])
		self.assertEqual(booking["advance_due"], 0)
		self.assertEqual(self.reservation_count(), 1)
		reservation = frappe.get_doc("Reservation", booking["reservation"])
		self.assertEqual(reservation.property, self.hotel)
		self.assertEqual(reservation.room_type, self.room_type)
		self.assertEqual(reservation.source, "Website")

		response, payload = self.book()
		self.assertEqual(response.status_code, 200, payload.get("exc_type"))
		self.assertEqual(payload["message"]["reservation"], booking["reservation"])
		self.assertEqual(payload["message"]["idempotent_replay"], 1)
		self.assertEqual(self.reservation_count(), 1)

		response, payload = self.book(idempotency_key=self.code + "-second",
		    guest_name=self.code + " Second Synthetic Guest", phone="+12025550192")
		self.assertGreaterEqual(response.status_code, 400)
		self.assertLess(response.status_code, 500)
		self.assertEqual(self.reservation_count(), 1)
		self.assertEqual(frappe.db.get_value("Reservation", booking["reservation"], "status"), "Confirmed")
		response, payload = self.search()
		self.assertEqual(response.status_code, 200)
		row = next(row for row in payload["message"] if row["room_type"] == self.room_type)
		self.assertFalse(row["available"])
		self.assertEqual(row["rooms_left"], 0)
		self.http.assert_not_called()
		self.mail.assert_not_called()

	def test_guest_http_refuses_party_above_capacity(self):
		response, payload = self.search(adults=3)
		self.assertEqual(response.status_code, 200, payload.get("exc_type"))
		row = next(row for row in payload["message"] if row["room_type"] == self.room_type)
		self.assertFalse(row["available"])
		self.assertIsNotNone(row.get("reason"))
		response, payload = self.book(adults=3)
		self.assertGreaterEqual(response.status_code, 400)
		self.assertLess(response.status_code, 500)
		self.assertEqual(self.reservation_count(), 0)
		self.http.assert_not_called()
		self.mail.assert_not_called()

	def test_public_booking_requires_post(self):
		response, payload = self.request("get", "book", {})
		self.assertGreaterEqual(response.status_code, 400)
		self.assertLess(response.status_code, 500)
		self.assertEqual(self.reservation_count(), 0)
		self.http.assert_not_called()
		self.mail.assert_not_called()

	def test_two_guest_http_requests_cannot_take_the_same_last_room(self):
		start = Barrier(2)

		def attempt(number):
			start.wait(timeout=10)
			return self.book(idempotency_key=self.code + "-race-" + str(number),
			    guest_name=self.code + " Race Synthetic Guest " + str(number),
			    phone="+1202555019" + str(number))

		with ThreadPoolExecutor(max_workers=2) as pool:
			responses = list(pool.map(attempt, (3, 4)))
		codes = sorted(response.status_code for response, _payload in responses)
		self.assertEqual(codes[0], 200)
		self.assertGreaterEqual(codes[1], 400)
		self.assertLess(codes[1], 500)
		self.assertEqual(self.reservation_count(), 1)
		self.http.assert_not_called()
		self.mail.assert_not_called()

	def test_guest_http_deadlock_is_a_safe_conflict_without_a_booking(self):
		with patch("kamra.api.create_booking", side_effect=frappe.QueryDeadlockError("synthetic lock race")):
			response, payload = self.book()
		self.assertEqual(response.status_code, 409)
		self.assertEqual(payload["exc_type"], "BookingAvailabilityConflict")
		self.assertIn("Refresh availability", response.get_data(as_text=True))
		self.assertNotIn("synthetic lock race", response.get_data(as_text=True))
		self.assertEqual(self.reservation_count(), 0)
		self.http.assert_not_called()
		self.mail.assert_not_called()
