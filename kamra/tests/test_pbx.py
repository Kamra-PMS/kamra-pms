# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

"""Hotel phones (kamra.pbx): call rating, a stay's phone across check-in,
move and check-out, wake-up calls with retries, call charges posted once to
the stay (and left for a duty manager when the bill is closed), emergency
calls, and who may do what."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import patch

import frappe
import requests
from frappe.tests import UnitTestCase
from frappe.utils import add_to_date, now_datetime

from kamra import pbx, pbx_api, phones
from kamra.pbx_asterisk import AsteriskAdapter, AsteriskError
from kamra.pbx_rates import Rate, masked, match, price, read_number
from kamra.tests.audit_fixtures import (
	PROP_A,
	PROP_B,
	TODAY,
	AuditTestCase,
	d,
	ensure_user,
	make_guest,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

PBX_USER = "ut.pbx.integrator@test.local"
DESK_USER = "ut.pbx.desk@test.local"
ADMIN_USER = "ut.pbx.hoteladmin@test.local"
FINANCE_USER = "ut.pbx.finance@test.local"


class _AnswersLikeAsterisk(BaseHTTPRequestHandler):
	"""A stand-in for something on the server's own network that answers."""
	asked: ClassVar[list[str]] = []

	def do_GET(self):
		self.asked.append(self.path)
		body = json.dumps({"system": {"version": "local"}, "status": {}}).encode()
		self.send_response(200)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(body)))
		self.end_headers()
		self.wfile.write(body)

	def log_message(self, *args):
		pass


class CallRatingTestCase(UnitTestCase):
	RATES = (
		Rate("fixed", "Oman fixed", zone="Fixed", step_seconds=60, step_price=0.050),
		Rate("mobile", "Oman mobile", zone="Mobile", connection_fee=0.100, step_seconds=60, step_price=0.080,
		     minimum_charge=0.200),
		Rate("intl", "International", zone="International", initial_seconds=60, initial_cost=0.500,
		     step_seconds=30, step_price=0.200),
		Rate("uk", "United Kingdom", prefix="44", zone="International", step_seconds=60, step_price=0.300),
	)

	def test_a_number_is_read_with_the_property_country(self):
		self.assertEqual(read_number("24567890", "OM"), read_number("+96824567890", "OM"))
		self.assertEqual(read_number("24567890", "OM").zone, "Fixed")
		self.assertEqual(read_number("92345678", "OM").zone, "Mobile")
		self.assertEqual(read_number("0044 20 7946 0958", "OM").digits, "442079460958")
		self.assertEqual(read_number("0044 20 7946 0958", "OM").zone, "International")
		self.assertEqual(read_number("9999", "OM").zone, "Unknown")

	def test_the_most_specific_rate_wins_and_prices_by_started_step(self):
		uk = read_number("00442079460958", "OM")
		self.assertEqual(match(self.RATES, uk).name, "uk")
		self.assertEqual(str(price(match(self.RATES, uk), 125, 3)), "0.900")   # 3 started minutes
		uae = read_number("+971501234567", "OM")
		self.assertEqual(str(price(match(self.RATES, uae), 61, 3)), "0.700")  # first minute + one 30 s step
		self.assertEqual(str(price(match(self.RATES, read_number("92345678", "OM")), 10, 3)), "0.200")  # minimum
		self.assertEqual(str(price(match(self.RATES, uae), 0, 3)), "0.000")  # not answered
		self.assertIsNone(match(self.RATES, read_number("9999", "OM")))

	def test_a_number_is_partly_hidden(self):
		self.assertEqual(masked("442079460958"), "44207946XXXX")
		self.assertEqual(masked("9999"), "9999")


class FakePbx(pbx.PbxAdapter):
	key = "fake"
	label = "Fake"

	def __init__(self, system=None):
		super().__init__(system)
		self.rooms, self.extensions, self.rings = [], [], []

	def apply_room(self, line):
		self.rooms.append(line)
		return pbx.PbxResult(True, self.key, "applied")

	def apply_extension(self, line):
		self.extensions.append(line)
		return pbx.PbxResult(True, self.key, "applied")

	def ring_wakeup(self, ring):
		self.rings.append(ring)
		return pbx.PbxResult(True, self.key, "ringing")


class HotelPhonesTestCase(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		self._stack.enter_context(patch("kamra.webhooks._enqueue"))
		self.queued = []
		self._stack.enter_context(patch("kamra.pbx.enqueue_room",
		                                side_effect=lambda p, r: self.queued.append(r)))
		self._stack.enter_context(patch("kamra.pbx.enqueue_extension"))
		self.fake = FakePbx()
		self._stack.enter_context(patch("kamra.pbx.get_adapter", return_value=self.fake))
		make_property(PROP_A, business_date=TODAY)
		make_property(PROP_B, business_date=TODAY)
		frappe.db.set_value("Property", PROP_A, "country", "Oman")
		frappe.clear_document_cache("Property", PROP_A)  # region_for reads the cached property
		frappe.get_doc({"doctype": "Phone System", "property": PROP_A, "adapter": "none",
		                "enabled": 1}).insert(ignore_permissions=True)
		self.rt = make_room_type(PROP_A, "STD", base_price=100)
		self.room = make_room(PROP_A, self.rt, "101")
		self.room2 = make_room(PROP_A, self.rt, "102")
		phones.room_extensions(PROP_A)
		frappe.get_doc({"doctype": "Phone Rate", "property": PROP_A, "label": "International", "enabled": 1,
		                "zone": "International", "step_seconds": 60, "step_price": 0.5}).insert(
			ignore_permissions=True)
		self.res = make_reservation(PROP_A, self.rt, d(-1), d(2), room=self.room, status="Checked In",
		                            guest=make_guest("Asha", last_name="Rao"))

	def ext(self, room):
		return frappe.get_doc(pbx.EXTENSION, {"property": PROP_A, "kind": "Room", "room": room})

	# -- the stay reaches the phone ------------------------------------------------------------

	def test_check_in_gives_the_room_the_guest_and_the_default_permission(self):
		self.assertIn(self.room, self.queued)
		pbx.sync_room(PROP_A, self.room)
		line = self.fake.rooms[-1]
		self.assertTrue(line.occupied and line.reset)
		self.assertEqual(line.level, pbx.LEVELS.index("International"))  # the setting's default
		self.assertIn("Asha", line.display_name)
		self.assertEqual(self.ext(self.room).reservation, self.res.name)
		pbx.sync_room(PROP_A, self.room)
		self.assertFalse(self.fake.rooms[-1].reset, "applying the same stay again resets nothing")

	def test_a_vacant_room_is_internal_only_and_a_move_reaches_both_rooms(self):
		pbx.sync_room(PROP_A, self.room)
		self.queued.clear()
		doc = frappe.get_doc("Reservation", self.res.name)
		doc.room = self.room2
		doc.save(ignore_permissions=True)
		self.assertEqual(set(self.queued), {self.room, self.room2})
		pbx.sync_room(PROP_A, self.room)
		old = self.fake.rooms[-1]
		self.assertFalse(old.occupied)
		self.assertEqual(old.level, 0)
		self.assertEqual(old.display_name, "Room 101")

	def test_check_out_cancels_the_stays_wake_up_calls(self):
		phones.add_wakeup(PROP_A, self.res.name, str(add_to_date(now_datetime(), hours=8)))
		doc = frappe.get_doc("Reservation", self.res.name)
		doc.status = "Checked Out"
		doc.flags.kamra_check_out = True
		doc.save(ignore_permissions=True)
		self.assertEqual(frappe.get_all(pbx.WAKEUP, filters={"reservation": self.res.name}, pluck="status"),
		                 ["Cancelled"])

	# -- wake-up calls -------------------------------------------------------------------------

	def _due_wakeup(self, **kw):
		pbx.sync_room(PROP_A, self.room)
		out = phones.add_wakeup(PROP_A, self.res.name, str(add_to_date(now_datetime(), minutes=5)), **kw)
		frappe.db.set_value(pbx.WAKEUP, out["wakeup"], "next_attempt_at", add_to_date(now_datetime(), minutes=-1))
		return out["wakeup"]

	def test_a_due_wake_up_call_rings_the_room_and_an_answer_ends_it(self):
		name = self._due_wakeup()
		pbx.ring_due(PROP_A)
		self.assertEqual(self.fake.rings[-1].extension, "101")
		self.assertEqual(frappe.db.get_value(pbx.WAKEUP, name, "status"), "Calling")
		pbx.record_result(name, "answered")
		self.assertEqual(frappe.db.get_value(pbx.WAKEUP, name, "status"), "Answered")

	def test_an_unanswered_wake_up_call_is_tried_again_then_failed_and_flagged(self):
		name = self._due_wakeup()
		frappe.db.set_value(pbx.WAKEUP, name, "max_attempts", 2)
		pbx.ring_due(PROP_A)
		pbx.record_result(name, "no_answer")
		w = frappe.get_doc(pbx.WAKEUP, name)
		self.assertEqual((w.status, w.alert), ("Pending", 0))
		self.assertGreater(w.next_attempt_at, now_datetime())
		frappe.db.set_value(pbx.WAKEUP, name, "next_attempt_at", add_to_date(now_datetime(), minutes=-1))
		pbx.ring_due(PROP_A)
		pbx.record_result(name, "busy")
		w.reload()
		self.assertEqual((w.status, w.alert, w.attempts), ("Busy", 1, 2))
		self.assertTrue(frappe.db.exists("Kamra Notification", {"reference_name": name}))

	def test_a_daily_wake_up_call_books_the_next_day_until_check_out(self):
		name = self._due_wakeup(repeat="Daily until check-out")
		pbx.ring_due(PROP_A)
		pbx.record_result(name, "answered")
		self.assertEqual(frappe.db.count(pbx.WAKEUP, {"reservation": self.res.name, "status": "Pending"}), 1)

	# -- calls and charges ---------------------------------------------------------------------

	def _call(self, linkedid="1700000000.1", seconds=125, **kw):
		pbx.sync_room(PROP_A, self.room)
		return pbx_api.call_finished(PROP_A, linkedid, "101", kw.pop("number", "00442079460958"),
		                             answered_seconds=seconds, started_at=str(now_datetime()), **kw)

	def test_an_answered_outside_call_is_posted_to_the_stay_once(self):
		out = self._call()
		self.assertEqual((out["status"], out["amount"], out["duplicate"]), ("Posted", 1.5, False))
		again = self._call()
		self.assertTrue(again["duplicate"])
		lines = frappe.get_all("Folio Charge", filters={"reservation": self.res.name, "charge_type": "Telephone"},
		                       fields=["amount", "description"])
		self.assertEqual(len(lines), 1)
		self.assertEqual(float(lines[0].amount), 1.5)
		self.assertIn("+442079460958", lines[0].description)

	def test_unanswered_and_unpriced_calls_are_recorded_not_charged(self):
		self.assertEqual(self._call("c-2", seconds=0)["status"], "Not charged")
		self.assertEqual(self._call("c-3", number="24567890")["status"], "Not charged")  # no Fixed rate

	def test_a_call_whose_bill_is_closed_waits_for_a_duty_manager(self):
		pbx.sync_room(PROP_A, self.room)
		started = str(now_datetime())
		frappe.db.set_value("Reservation", self.res.name, "status", "Checked Out")
		out = pbx_api.call_finished(PROP_A, "c-4", "101", "00442079460958", answered_seconds=60, started_at=started)
		self.assertEqual(out["status"], "Waiting")
		with self.assertRaises(frappe.ValidationError):
			phones.settle_call(PROP_A, out["call"], "waive")  # a reason is required
		self.assertEqual(phones.settle_call(PROP_A, out["call"], "waive", note="Guest disputed")["status"], "Waived")

	# -- emergency -----------------------------------------------------------------------------

	def test_an_emergency_call_is_logged_with_the_room_and_told_once(self):
		pbx.sync_room(PROP_A, self.room)
		first = pbx_api.emergency(PROP_A, "101", "9999", linkedid="e-1")
		again = pbx_api.emergency(PROP_A, "101", "9999", linkedid="e-1")
		self.assertFalse(first["duplicate"])
		self.assertTrue(again["duplicate"])
		row = frappe.get_doc(pbx_api.EMERGENCY, first["emergency"])
		self.assertEqual((row.room, row.reservation), (self.room, self.res.name))
		phones.acknowledge(PROP_A, row.name, "Security went to the room")
		self.assertEqual(frappe.db.get_value(pbx_api.EMERGENCY, row.name, "acknowledged_by"), "Administrator")

	def test_an_emergency_report_sent_again_is_one_alert_without_a_call_id(self):
		pbx.sync_room(PROP_A, self.room)
		started = str(now_datetime())
		first = pbx_api.emergency(PROP_A, "101", "9999", started_at=started)
		self.assertTrue(pbx_api.emergency(PROP_A, "101", "9999", started_at=started)["duplicate"])
		self.assertEqual(pbx_api.emergency(PROP_A, "101", "9999", started_at=started)["emergency"], first["emergency"])
		# a phone system that sends neither the call id nor its time: the retry is still one alert
		bare = pbx_api.emergency(PROP_A, "102", "112")
		again = pbx_api.emergency(PROP_A, "102", "112")
		self.assertEqual((bare["duplicate"], again["duplicate"]), (False, True))
		self.assertEqual(again["emergency"], bare["emergency"])
		self.assertEqual(frappe.db.count(pbx_api.EMERGENCY, {"property": PROP_A, "extension": "102"}), 1)
		self.assertFalse(pbx_api.emergency(PROP_A, "102", "9999")["duplicate"], "another number is another call")

	# -- the phone system's address and phone options --------------------------------------------

	def system(self, **values):
		doc = frappe.get_doc(pbx.SYSTEM, {"property": PROP_A})
		doc.update({"adapter": "asterisk", **values})
		return doc

	def test_the_address_never_reaches_this_server_or_a_cloud_metadata_service(self):
		with patch.dict(frappe.local.conf, {"kamra_pbx_allow_private": 1}):
			for url in ("http://127.0.0.1:8088/ari", "http://localhost:8088/ari", "http://[::1]:8088/ari",
			            "http://169.254.169.254/latest/meta-data", "http://[fd00:ec2::254]/latest",
			            "http://100.100.100.200/latest", "http://0.0.0.0:8088/ari",
			            "http://192.168.1.10:8088/ari?", "http://192.168.1.10:8088/ari#x",
			            "http://kamra:secret@192.168.1.10:8088/ari", "ftp://192.168.1.10/ari"):
				with self.assertRaises(frappe.ValidationError, msg=url):
					self.system(url=url).save(ignore_permissions=True)
			self.system(url="http://192.168.1.10:8088/ari").save(ignore_permissions=True)  # the hotel's network

	def test_a_private_address_is_refused_unless_the_site_allows_it(self):
		with patch.dict(frappe.local.conf, {"kamra_pbx_allow_private": 0}):
			for url in ("http://192.168.1.10:8088/ari", "http://10.0.0.5:8088/ari", "http://[fd12::5]:8088/ari"):
				with self.assertRaises(frappe.ValidationError, msg=url):
					self.system(url=url).save(ignore_permissions=True)
			self.system(url="http://8.8.8.8:8088/ari").save(ignore_permissions=True)

	def test_each_request_is_checked_where_it_connects_and_a_reply_is_never_shown(self):
		server = HTTPServer(("127.0.0.1", 0), _AnswersLikeAsterisk)
		threading.Thread(target=server.serve_forever, daemon=True).start()
		self._stack.callback(server.server_close)
		self._stack.callback(server.shutdown)
		_AnswersLikeAsterisk.asked.clear()
		# saved while the name pointed elsewhere; it now leads to this server
		frappe.db.set_value(pbx.SYSTEM, {"property": PROP_A}, {"adapter": "asterisk",
		                    "url": f"http://127.0.0.1:{server.server_port}/ari"})
		with patch.dict(frappe.local.conf, {"kamra_pbx_allow_private": 1}):
			result = AsteriskAdapter(self.system()).health(PROP_A)
		self.assertFalse(result.ok, result.message)
		self.assertEqual(_AnswersLikeAsterisk.asked, [], "nothing may be sent to the server itself")
		# what a phone system answers with an error stays out of what staff see
		frappe.db.set_value(pbx.SYSTEM, {"property": PROP_A}, "url", "http://8.8.8.8:8088/ari")
		reply = SimpleNamespace(status_code=500, text="ami-secret-token", content=b"ami-secret-token",
		                        headers={"Content-Type": "text/plain"})
		with patch.object(requests.Session, "request", return_value=reply):
			result = AsteriskAdapter(self.system()).health(PROP_A)
		self.assertFalse(result.ok)
		self.assertIn("500", result.message)
		self.assertNotIn("ami-secret-token", result.message)

	def test_phone_options_cannot_change_who_may_call_what(self):
		for text in ("context=from-internal", "allow=ulaw\nset_var=KAMRA_LEVEL_101=3", 'callerid="Reception" <100>',
		             "allow=ulaw\nallow=alaw\nsubscribe_context=default"):
			with self.assertRaises(frappe.ValidationError, msg=text):
				self.system(endpoint_options=text).save(ignore_permissions=True)
		self.system(endpoint_options="; codecs\ndisallow=all\nallow=ulaw,alaw\ndirect_media=no").save(
			ignore_permissions=True)

	def test_every_extension_gets_kamras_context_whatever_the_record_says(self):
		sent = []
		capture = lambda self, method, path, params=None, body=None: sent.append((path, body))  # noqa: E731
		with patch.object(AsteriskAdapter, "_req", capture):
			AsteriskAdapter(self.system())._account("101", "Room 101", "s3cret")
		endpoint = next(body["fields"] for path, body in sent if "/endpoint/" in path)
		self.assertEqual([f["value"] for f in endpoint if f["attribute"] == "context"], ["kamra-phones"])
		# a record saved before the check
		frappe.db.set_value(pbx.SYSTEM, {"property": PROP_A}, "endpoint_options", "context=from-internal")
		sent.clear()
		with patch.object(AsteriskAdapter, "_req", capture), self.assertRaises(AsteriskError):
			AsteriskAdapter(self.system())._account("101", "Room 101", "s3cret")
		self.assertFalse([p for p, _b in sent if "/endpoint/" in p])

	# -- who may do what -----------------------------------------------------------------------

	def test_the_phone_system_user_reports_but_sees_nothing_else(self):
		ensure_user(PBX_USER, ["PBX Integrator"])
		if not frappe.db.exists("User Permission", {"user": PBX_USER, "allow": "Property"}):
			frappe.get_doc({"doctype": "User Permission", "user": PBX_USER, "allow": "Property",
			                "for_value": PROP_A}).insert(ignore_permissions=True)
		frappe.clear_cache(user=PBX_USER)
		pbx.sync_room(PROP_A, self.room)
		frappe.set_user(PBX_USER)  # nosemgrep: frappe-setuser -- the integrator persona under test
		self.assertEqual(pbx_api.call_finished(PROP_A, "p-1", "101", "00442079460958", answered_seconds=60,
		                                       started_at=str(now_datetime()))["status"], "Posted")
		with self.assertRaises(frappe.PermissionError):
			phones.board(PROP_A)
		with self.assertRaises(frappe.PermissionError):
			pbx_api.call_finished(PROP_B, "p-2", "201", "9999")

	def test_the_front_desk_sees_calls_masked_and_cannot_settle_them(self):
		ensure_user(DESK_USER, ["Front Desk"])
		frappe.clear_cache(user=DESK_USER)
		self._call("m-1")
		frappe.set_user(DESK_USER)  # nosemgrep: frappe-setuser -- the desk persona under test
		rows = phones.calls(PROP_A)
		self.assertEqual(rows[0]["number"], "44207946XXXX")
		with self.assertRaises(frappe.PermissionError):
			phones.settle_call(PROP_A, rows[0]["name"], "waive", note="x")

	def test_the_full_number_is_only_for_those_who_settle_calls(self):
		ensure_user(DESK_USER, ["Front Desk"])
		ensure_user(FINANCE_USER, ["Finance"])
		call = self._call("n-1")["call"]

		def number():
			try:
				rows = frappe.get_list(pbx_api.CALL, filters={"name": call}, fields=["name", "digits"])
			except frappe.PermissionError:
				return None
			return rows[0].get("digits") if rows else None

		frappe.clear_cache(user=DESK_USER)
		frappe.set_user(DESK_USER)  # nosemgrep: frappe-setuser -- the desk persona under test
		self.assertIsNone(number())
		self.assertIsNone(frappe.client.get(pbx_api.CALL, call).get("digits"))
		with self.assertRaises(frappe.PermissionError):  # nor guessed a digit at a time
			frappe.get_list(pbx_api.CALL, filters={"digits": ("like", "44%")})
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- back to the fixture's user
		frappe.clear_cache(user=FINANCE_USER)
		frappe.set_user(FINANCE_USER)  # nosemgrep: frappe-setuser -- the finance persona under test
		self.assertEqual(number(), "442079460958")

	def test_only_it_changes_the_phone_systems_address_and_phone_options(self):
		ensure_user(ADMIN_USER, ["Hotel Admin"])
		frappe.clear_cache(user=ADMIN_USER)
		frappe.set_user(ADMIN_USER)  # nosemgrep: frappe-setuser -- the hotel admin persona under test
		self.assertFalse(phones.phone_system(PROP_A)["can_change_connection"])
		for values in ({"url": "http://8.8.8.8:8088/ari"}, {"endpoint_options": "allow=ulaw"}):
			with self.assertRaises(frappe.PermissionError, msg=str(values)):
				phones.save_phone_system(PROP_A, values)
		phones.save_phone_system(PROP_A, {"enabled": 0, "url": "", "endpoint_options": ""})  # unchanged: theirs
		mine = frappe.get_doc(pbx.SYSTEM, {"property": PROP_A})
		mine.url = "http://8.8.8.8:8088/ari"
		mine.save()  # Frappe's own form: the field is IT's, so it stays as it was
		self.assertFalse(frappe.db.get_value(pbx.SYSTEM, {"property": PROP_A}, "url"))
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- IT
		self.assertTrue(phones.phone_system(PROP_A)["can_change_connection"])
		phones.save_phone_system(PROP_A, {"url": "http://8.8.8.8:8088/ari"})
		self.assertEqual(frappe.db.get_value(pbx.SYSTEM, {"property": PROP_A}, "url"), "http://8.8.8.8:8088/ari")
