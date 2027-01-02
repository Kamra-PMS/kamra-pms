"""The Nestiz channel manager: rooms created from Kamra, prices and free rooms
sent through the ARI outbox, bookings by webhook and from the feed. Nestiz is
kamra.tests.nestiz_fake; nothing leaves the test.

The rule every availability test comes back to (`check`): what Nestiz lets the
sites sell of a room type on a night is what Kamra has left of it."""

import json
import random
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra import channel_ari as ari
from kamra import channel_manager as cm
from kamra.channels import nestiz
from kamra.tests.nestiz_fake import Answer, FakeNestiz, post_webhook

HORIZON = 24


def day(n: int) -> str:
	return str(add_days(nowdate(), n))


class NestizCase(IntegrationTestCase):
	currency, country, price, decimals = "USD", "Ecuador", 100, 2

	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		self.clock = 1_900_000_000.0
		for target, value in (("kamra.channel_ari.ARI_HORIZON_DAYS", HORIZON),):
			p = patch(target, value)
			p.start()
			self.addCleanup(p.stop)
		p = patch("kamra.channel_ari._now", side_effect=lambda: self.clock)
		p.start()
		self.addCleanup(p.stop)
		tag = frappe.generate_hash(length=6).upper()
		self.property = frappe.get_doc({"doctype": "Property", "property_name": "TEST NESTIZ " + tag,
			"country": self.country, "city": "Quito", "currency": self.currency, "timezone": "America/Guayaquil"}).insert(ignore_permissions=True).name
		self.double = self.room_type("DBL", "Double Room", self.price, 3)
		self.suite = self.room_type("STE", "Garden Suite", self.price * 2, 2)
		self.plan = frappe.get_doc({"doctype": "Rate Plan", "property": self.property, "rate_plan_name": "With Breakfast",
			"code": "BB" + tag, "modifier_type": "Percent", "modifier_value": 10}).insert(ignore_permissions=True).name
		self.conn = self.connection()
		self.api = FakeNestiz(decimals=self.decimals)

	def connection(self, property=None):
		if not property:  # those of the class's other tests
			frappe.db.set_value("Channel Manager Connection", {"provider": "Nestiz"}, "active", 0)
		conn = frappe.get_doc({"doctype": "Channel Manager Connection", "property": property or self.property,
			"provider": "Nestiz", "active": 1, "api_key": "nz_test_key", "ari_batch_seconds": 0,
			"ari_calls_per_minute": 1000}).insert(ignore_permissions=True)
		for key in ("nestiz_read::{0}", "nestiz_ping::{0}", "channex_ari_error::{0}", "channex_ari_pause::{0}::availability",
		            "channex_ari_pause::{0}::restrictions", "channex_ari_calls::{0}::availability", "channex_ari_calls::{0}::restrictions"):
			frappe.cache.delete_value(key.format(conn.name))  # names come back after a rollback
		frappe.cache.delete_keys("nestiz_list")
		frappe.db.delete("Error Log", {"method": ("like", f"%{conn.name}%")})  # kept through a rollback
		return conn

	def room_type(self, code, name, price, rooms, **extra):
		rt = frappe.get_doc({"doctype": "Room Type", "property": self.property, "room_type_code": code, "room_type_name": name,
			"base_price": price, "base_occupancy": 2, "adults_capacity": 3, "extra_adult_price": price / 5, **extra}).insert(ignore_permissions=True).name
		for i in range(rooms):
			frappe.get_doc({"doctype": "Room", "property": self.property, "room_type": rt,
				"room_number": f"{code}-{i + 1}"}).insert(ignore_permissions=True)
		return rt

	# -- Kamra's side -----------------------------------------------------------

	@contextmanager
	def worker(self):
		"""Kamra as its worker runs it, Nestiz faked: each commit is a
		savepoint and a bare rollback goes back to the last one."""
		state = {"sp": "nz_" + frappe.generate_hash(length=8)}
		frappe.db.savepoint(state["sp"])
		rollback = frappe.db.rollback

		def commit(*a, **k):
			state["sp"] = "nz_" + frappe.generate_hash(length=8)
			frappe.db.savepoint(state["sp"])

		def back(*a, **k):
			return rollback(*a, **k) if a or k else rollback(save_point=state["sp"])
		with patch.object(frappe.db, "commit", side_effect=commit), patch.object(frappe.db, "rollback", side_effect=back), \
		     patch("kamra.webhooks.safe_request", self.api), patch("kamra.channels.nestiz.time.sleep"):
			yield

	def create_rooms(self, **kw):
		with self.worker(), patch("kamra.channels.nestiz.get_url", lambda path: "https://pms.example.com" + path):
			return nestiz.create_rooms(kw.get("connection") or self.conn.name)

	def start(self):
		"""The rooms exist at Nestiz, mapped, with the first full send done."""
		out = self.create_rooms()
		self.conn.reload()
		self.flush()
		self.api.calls.clear()
		return out

	def flush(self, wait=3600):
		self.clock += wait
		with self.worker():
			return ari.flush_outbox(self.conn.name)

	def pull(self):
		frappe.cache.delete_value(f"nestiz_read::{self.conn.name}")
		with self.worker():
			cm.pull_bookings(self.conn.name)

	def hear(self, b, kind="booking.updated"):
		"""Nestiz calls the webhook; the worker does what it queued."""
		hook = next(iter(self.api.hooks.values()))
		with patch.object(frappe, "enqueue") as queued:
			out = self.api.deliver(hook, kind, b)
		for call in queued.call_args_list:
			self.assertEqual(call.args[0], "kamra.channel_manager.process_webhook_events")
			with self.worker():
				cm.process_webhook_events(call.kwargs["connection"], call.kwargs["payload"])
		return out

	def listing(self, room_type):
		return frappe.db.get_value("Channel Room Mapping", {"connection": self.conn.name, "room_type": room_type}, "external_room_id")

	def book(self, room_type, start, nights=1, **extra):
		guest = frappe.get_doc({"doctype": "Guest", "first_name": "Direct", "last_name": "Guest"}).insert(ignore_permissions=True).name
		return frappe.get_doc({"doctype": "Reservation", "property": self.property, "room_type": room_type, "guest": guest,
			"status": "Confirmed", "check_in_date": day(start), "check_out_date": day(start + nights), "adults": 2, **extra}).insert(ignore_permissions=True)

	def cancel(self, name):
		cm._release(frappe.get_doc("Reservation", name), "Other", "test")

	def stays(self, *fields, **filters):
		return frappe.get_all("Reservation", filters={"property": self.property, "source": "OTA", **filters}, order_by="creation asc",
			fields=["name", "ota_ref", "status", "room_type", "check_in_date", "check_out_date", "amount_after_tax", *fields])

	def left(self, room_type):
		"""{night: rooms Kamra lets the channels sell}"""
		cells = ari.availability_cells(self.conn, day(0), day(HORIZON - 1))[self.listing(room_type)]
		return {d: c["availability"] for d, c in cells.items()}

	def check(self, *room_types):
		for rt in room_types or (self.double, self.suite):
			listing = self.listing(rt)
			theirs = {d: max(self.api.listings[listing]["units"] - self.api.booked(listing, d), 0) for d in self.left(rt)}
			self.assertEqual(theirs, self.left(rt), rt)

	def holds(self, room_type):
		return sorted((b["arrival"], b["departure"], b["rooms"]) for b in self.api.live(self.listing(room_type), direct=True))

	def error_logs(self, like):
		return frappe.get_all("Error Log", filters={"method": ("like", like)}, pluck="error")


class NestizSetupTestCase(NestizCase):
	def test_rooms_plans_and_webhook_are_created_and_mapped(self):
		out = self.create_rooms()
		self.conn.reload()
		prop = self.api.properties[self.conn.external_property_id]
		self.assertEqual((prop["country"], prop["currency"], prop["timezone"], prop["city"], prop["external_id"]),
		                 ("EC", "USD", "America/Guayaquil", "Quito", self.property))
		double = self.api.listings[self.listing(self.double)]
		self.assertEqual((double["name"], double["units"], double["max_guests"]), ("Double Room", 3, 3))
		maps = {(m.room_type, m.rate_plan): m.external_rate_id for m in cm._mappings(self.conn.name)}
		self.assertEqual(set(maps), {(rt, p) for rt in (self.double, self.suite) for p in (None, self.plan)})
		self.assertEqual(maps[(self.double, None)], double["id"])
		self.assertTrue(maps[(self.double, self.plan)].startswith(double["id"] + ":"))
		self.assertEqual((len(out["created"]), out["unmatched"], out["warnings"]), (4, [], []))
		hook, = self.api.hooks.values()
		self.assertEqual(hook["events"], nestiz.EVENTS)
		self.assertEqual(self.conn.get_password("webhook_secret"), hook["secret"])

	def test_run_again_adds_what_is_new_and_changes_nothing_else(self):
		self.start()
		third = self.room_type("FAM", "Family Room", 300, 1)
		frappe.db.set_value("Room Type", self.double, {"room_type_name": "Deluxe Double", "extra_adult_price": 25})
		frappe.get_doc({"doctype": "Rate Plan", "property": self.property, "rate_plan_name": "Long Stay", "code": "LS",
			"modifier_type": "Percent", "modifier_value": -10}).insert(ignore_permissions=True)
		ids = set(self.api.listings)
		out = self.create_rooms()
		self.assertEqual(len(self.api.properties), 1)
		self.assertEqual(len(self.api.listings), 3)
		self.assertTrue(ids < set(self.api.listings))
		self.assertEqual(self.api.listings[self.listing(self.double)]["name"], "Deluxe Double")
		self.assertEqual([sorted(p["name"] for p in plans.values()) for plans in self.api.plans.values()],
		                 [["Long Stay", "With Breakfast"]] * 3)
		self.assertEqual((len(out["created"]), len(out["updated"]), out["unmatched"]), (5, 4, []))
		self.assertEqual(len(self.api.hooks), 1)
		self.assertTrue(self.listing(third))
		self.assertEqual(len(self.api.made("PATCH listings/")), 1)

	def test_the_live_key_after_the_test_one(self):
		"""Nothing of the test account exists there: the same button creates it
		again, and what the hotel set on its mappings stays."""
		self.start()
		m = frappe.get_doc("Channel Room Mapping", {"connection": self.conn.name, "room_type": self.double, "rate_plan": self.plan})
		m.update({"markup_type": "Percent", "markup_value": 20, "max_rooms": 2}).save()
		self.pull()
		self.book(self.double, 2, 2)
		self.flush()
		old, self.api = self.api, FakeNestiz()
		self.api.key = "nz_live_key"
		self.conn.reload()
		self.conn.api_key = "nz_live_key"
		self.conn.save()
		out = self.create_rooms()
		self.assertEqual((len(out["created"]), len(out["updated"]), out["unmatched"]), (0, 4, []))
		self.assertEqual(frappe.db.count("Channel Room Mapping", {"connection": self.conn.name}), 4)
		self.assertNotIn(self.listing(self.double), old.listings)
		m.reload()
		self.assertEqual((m.external_room_id, float(m.markup_value), m.max_rooms), (self.listing(self.double), 20, 2))
		self.conn.reload()
		self.flush()
		self.check()
		self.assertEqual(self.api.nights[self.listing(self.double)][m.external_rate_id.split(":")[1]][day(3)]["rate"], 132)
		b = self.api.site_books(self.listing(self.double), day(5), day(6))
		self.hear(b, "booking.created")
		self.assertEqual(len(self.stays()), 1)
		self.pull()
		self.flush()
		self.check()

	def test_a_creation_whose_answer_was_lost_is_found_again(self):
		self.api.fail("POST properties", ConnectionError_(), after=True)
		with self.assertRaises(frappe.ValidationError):
			self.create_rooms()
		self.api.fail("POST listings", ConnectionError_(), after=True)
		with self.assertRaises(frappe.ValidationError):
			self.create_rooms()
		self.create_rooms()
		self.assertEqual((len(self.api.properties), len(self.api.listings)), (1, 2))

	def test_without_a_reachable_address_bookings_are_polled(self):
		self.api.reachable = False
		out = self.create_rooms()
		self.conn.reload()
		self.assertEqual([w["code"] for w in out["warnings"]], ["webhook"])
		self.assertEqual((self.api.hooks, self.conn.get_password("webhook_secret", raise_exception=False)), ({}, None))
		self.api.reachable = True  # the address is public now: the same button
		self.assertEqual(self.create_rooms()["warnings"], [])
		self.assertEqual(len(self.api.hooks), 1)

	def test_an_address_that_is_not_https_is_said_and_polled(self):
		with self.worker(), patch("kamra.channels.nestiz.get_url", lambda path: "http://10.0.0.5" + path):
			out = nestiz.create_rooms(self.conn.name)
		self.assertEqual([w["code"] for w in out["warnings"]], ["webhook"])
		self.assertEqual(len(out["created"]), 4)

	def test_a_lost_secret_gets_a_new_webhook(self):
		self.create_rooms()
		old = next(iter(self.api.hooks))
		frappe.db.set_value("Channel Manager Connection", self.conn.name, "webhook_secret", "")
		from frappe.utils.password import set_encrypted_password
		set_encrypted_password("Channel Manager Connection", self.conn.name, "whsec_wrong", "webhook_secret")
		self.create_rooms()
		self.assertEqual(len(self.api.hooks), 1)
		self.assertNotIn(old, self.api.hooks)
		self.assertEqual(frappe.get_doc("Channel Manager Connection", self.conn.name).get_password("webhook_secret"),
		                 next(iter(self.api.hooks.values()))["secret"])

	def test_two_properties_with_one_key_share_the_webhook(self):
		self.start()
		second = frappe.get_doc({"doctype": "Property", "property_name": "TEST NESTIZ B " + frappe.generate_hash(length=6),
			"country": "Ecuador", "currency": "USD"}).insert(ignore_permissions=True).name
		rt = frappe.get_doc({"doctype": "Room Type", "property": second, "room_type_code": "DBL", "room_type_name": "Double Room",
			"base_price": 90, "adults_capacity": 2}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": second, "room_type": rt, "room_number": "1"}).insert(ignore_permissions=True)
		other = self.connection(second)
		self.create_rooms(connection=other.name)
		self.assertEqual((len(self.api.hooks), len(self.api.properties)), (1, 2))
		self.assertEqual(frappe.get_doc("Channel Manager Connection", other.name).get_password("webhook_secret"),
		                 self.conn.get_password("webhook_secret"))
		b = self.api.site_books(self.listing(self.double), day(2), day(4))
		self.hear(b, "booking.created")
		self.assertEqual(len(self.stays()), 1)

	def test_what_is_missing_is_said_before_anything_is_created(self):
		frappe.db.set_value("Property", self.property, "country", None)
		with self.assertRaisesRegex(frappe.ValidationError, "country and currency"):
			self.create_rooms()
		frappe.db.set_value("Property", self.property, "country", "Ecuador")
		frappe.db.set_value("Channel Manager Connection", self.conn.name, "active", 0)
		with self.assertRaisesRegex(frappe.ValidationError, "not active"):
			self.create_rooms()
		self.assertEqual(self.api.calls, [])

	def test_a_wrong_key_is_said_in_nestizs_words(self):
		self.api.fail("POST properties", Answer(401, {"error": {"code": "unauthorized", "message": "Unknown key"}}))
		with self.assertRaisesRegex(frappe.ValidationError, "Nestiz: Unknown key"):
			self.create_rooms()

	def test_a_type_without_rooms_and_too_many_plans_are_warned_about(self):
		self.room_type("NEW", "Not Built Yet", 100, 0)
		for i in range(10):
			frappe.get_doc({"doctype": "Rate Plan", "property": self.property, "rate_plan_name": f"Plan {i}", "code": f"P{i}",
				"modifier_type": "Percent", "modifier_value": i}).insert(ignore_permissions=True)
		out = self.create_rooms()
		self.assertEqual(sorted(w["code"] for w in out["warnings"]), ["no_rooms", "plans"])
		self.assertEqual({len(p) for p in self.api.plans.values()}, {9})
		self.assertEqual(out["unmatched"], [])

	def test_saving_the_connection_does_not_ask_for_a_webhook_secret(self):
		frappe.clear_messages()
		self.conn.save()
		self.assertNotIn("webhook secret", str(frappe.get_message_log()))

	def test_another_providers_connection_is_refused(self):
		frappe.db.set_value("Channel Manager Connection", self.conn.name, "provider", "Channex")
		for call in (lambda: nestiz.create_rooms(self.conn.name), lambda: nestiz.booking_sites(self.conn.name)):
			with self.assertRaisesRegex(frappe.ValidationError, "not a Nestiz"):
				call()


def ConnectionError_():
	import requests
	return requests.ConnectionError("reset")


class NestizRatesTestCase(NestizCase):
	def night(self, room_type, n, plan=None):
		rate_id = frappe.db.get_value("Channel Room Mapping", {"connection": self.conn.name, "room_type": room_type,
			"rate_plan": plan or ("is", "not set")}, "external_rate_id")
		listing, _sep, plan_id = rate_id.partition(":")
		return self.api.nights[listing][plan_id or "standard"].get(day(n), {})

	def season(self, start, end, value, room_type=None):
		room_type = room_type or self.double  # a guest more keeps its price
		return frappe.get_doc({"doctype": "Season", "property": self.property, "season_name": f"S{start}-{end}-{value}",
			"room_type": room_type, "start_date": day(start), "end_date": day(end), "adjustment_type": "Absolute",
			"adjustment_value": value, "priority": 10, "extra_adult_price": frappe.db.get_value("Room Type", room_type, "extra_adult_price")}).insert(ignore_permissions=True)

	def rule(self, start, end, **rules):
		return frappe.get_doc({"doctype": "Rate Restriction", "property": self.property, "room_type": self.double,
			"restriction_name": "Rule", "start_date": day(start), "end_date": day(end), **rules}).insert(ignore_permissions=True)

	def test_the_first_send_prices_every_night_of_every_plan(self):
		self.start()
		self.assertEqual([self.night(self.double, n)["rate"] for n in (0, HORIZON - 1)], [100, 100])
		self.assertEqual(self.night(self.double, 3, self.plan)["rate"], 110)
		self.assertEqual(self.night(self.suite, 3)["rate"], 200)
		self.assertFalse(self.night(self.double, 3)["closed"])
		self.check()

	def test_a_new_price_goes_alone_as_one_range(self):
		self.start()
		self.season(5, 9, 150)
		self.flush()
		puts = self.api.made("PUT .*calendar")
		self.assertEqual(sorted(len(c[2]["ranges"]) for c in puts), [1, 1])
		self.assertIn([{"from": day(5), "to": day(9), "rate": 150.0}], [c[2]["ranges"] for c in puts])
		self.assertEqual(self.api.made("bookings"), [])

	def test_markup_goes_on_what_nestiz_gets(self):
		self.start()
		m = frappe.get_doc("Channel Room Mapping", {"connection": self.conn.name, "external_rate_id": self.listing(self.double)})
		m.update({"markup_type": "Percent", "markup_value": 21})
		m.save()
		self.flush()
		self.assertEqual(self.night(self.double, 2)["rate"], 121)
		self.assertEqual(self.night(self.double, 2, self.plan)["rate"], 110)

	def asked(self, room_type, n=2, plan=None):
		"""What a site asks for 1, 2, 3 and 4 adults."""
		rate_id = frappe.db.get_value("Channel Room Mapping", {"connection": self.conn.name, "room_type": room_type,
			"rate_plan": plan or ("is", "not set")}, "external_rate_id")
		listing, _sep, plan_id = rate_id.partition(":")
		return [self.api.price(listing, day(n), plan_id or "standard", adults) for adults in (1, 2, 3, 4)]

	def test_the_price_follows_the_number_of_guests(self):
		self.start()
		self.assertEqual(self.asked(self.double), [100, 100, 120, 140])
		frappe.get_doc("Room Type", self.double).update({"single_occupancy_price": 80, "extra_adult_price": 25}).save()
		self.flush()
		self.assertEqual(self.asked(self.double), [80, 100, 125, 150])
		# on every plan, as Kamra itself would ask
		ours = [float(ari._plan_night_rate(self.property, self.double, self.plan, day(2), adults=n)) for n in (1, 2, 3)]
		self.assertEqual(self.asked(self.double, plan=self.plan)[:3], ours)
		self.assertEqual(len(self.api.made("PATCH listings/[^/]+$")), 1)
		self.assertEqual(len(self.api.made("PATCH listings/[^/]+/rate_plans/")), 1)
		self.assertEqual(self.api.made("PUT .*calendar"), [])  # the nights' own price did not change

	def test_the_markup_goes_on_the_guests_too(self):
		self.start()
		m = frappe.get_doc("Channel Room Mapping", {"connection": self.conn.name, "external_rate_id": self.listing(self.double)})
		m.update({"markup_type": "Percent", "markup_value": 21})
		m.save()
		self.flush()
		self.assertEqual(self.asked(self.double), [121, 121, 145.2, 169.4])

	def test_one_dear_night_does_not_set_the_price_of_a_guest_on_all(self):
		from kamra import rates
		self.start()
		looked_at = nestiz._last(day(3))
		rates.set_night_occupancy(self.property, [{"room_type": self.double, "date": looked_at}], extra_adult_price=90)
		self.flush()
		self.assertEqual(self.asked(self.double), [100, 100, 120, 140])
		self.api.calls.clear()
		self.flush()  # and it is not sent again and again
		self.assertEqual(self.api.calls, [])

	def test_a_refused_guest_price_is_reported(self):
		self.start()
		self.api.high = 200
		frappe.get_doc("Room Type", self.double).update({"extra_adult_price": 80}).save()
		self.flush()
		self.assertEqual(self.asked(self.double)[2], 120)
		self.assertIn("extra_guest_fee", str(self.error_logs(f"Nestiz ARI rejected {self.conn.name}")))

	def test_a_room_for_one_and_one_for_two_and_a_child(self):
		one = self.room_type("SGL", "Single Room", 70, 1, base_occupancy=1, adults_capacity=1)
		three = self.room_type("TWC", "Twin", 90, 1, adults_capacity=2, max_total_occupants=3)
		self.start()
		self.assertEqual([self.api.listings[self.listing(rt)]["max_guests"] for rt in (one, three)], [1, 3])
		self.assertEqual([(self.night(rt, 2)["rate"], self.night(rt, 2)["closed"]) for rt in (one, three)], [(70, False), (90, False)])
		self.assertEqual(self.asked(three)[:3], [90, 90, 90])  # the third is a child: Kamra prices no third adult

	def test_stay_rules_are_sent_and_taken_back(self):
		self.start()
		rule = self.rule(4, 6, min_nights=2, max_nights=7, closed_to_arrival=1)
		self.flush()
		night = self.night(self.double, 5)
		self.assertEqual((night["min_stay"], night["max_stay"], night["closed_to_arrival"], night["closed_to_departure"]), (2, 7, True, False))
		self.assertNotIn("min_stay", self.night(self.double, 7))
		rule.update({"min_nights": 120, "max_nights": 0, "closed_to_arrival": 0, "stop_sell": 1})
		rule.save()
		self.flush()
		night = self.night(self.double, 5)
		self.assertEqual((night["min_stay"], night["max_stay"], night["closed_to_arrival"], night["closed"]), (90, None, False, True))
		rule.stop_sell = 0
		rule.save()
		self.flush()
		self.assertFalse(self.night(self.double, 5)["closed"])

	def test_cut_off_and_maximum_advance_close_their_nights(self):
		self.start()
		self.rule(0, HORIZON + 30, cut_off_hours=36, max_advance_days=10)
		self.flush()
		self.assertEqual([n for n in range(HORIZON) if not self.night(self.double, n)["closed"]], list(range(2, 11)))

	def test_a_night_without_a_price_is_closed(self):
		self.start()
		with patch("kamra.channel_ari._plan_night_rate", return_value=None):
			ari.enqueue_ari_change(self.property, day(3), day(3), kinds="restrictions")
			self.flush()
		self.assertTrue(self.night(self.double, 3)["closed"])
		self.assertEqual(self.night(self.double, 3)["rate"], 100)

	def test_a_refused_price_is_reported_and_the_others_stand(self):
		self.start()
		self.api.high = 5000
		self.season(3, 3, 9000)
		self.season(5, 6, 130)
		self.flush()
		self.assertEqual([self.night(self.double, n)["rate"] for n in (3, 5)], [100, 130])
		row = frappe.get_last_doc("Channel ARI Outbox", {"connection": self.conn.name})
		self.assertIn("Rejected:", str(frappe.get_all("Channel ARI Outbox", filters={"connection": self.conn.name}, pluck="detail")))
		self.assertEqual(row.status, "Sent")
		self.assertEqual(len(self.error_logs(f"Nestiz ARI rejected {self.conn.name}")), 1)
		issues = cm.sync_issues(self.property)["connections"][0]
		self.assertTrue(issues["warnings"] and issues["errors"])
		self.api.high = 10000  # Nestiz takes it now: the next sweep sends it
		ari.nightly_sweep()
		self.flush()
		self.assertEqual(self.night(self.double, 3)["rate"], 9000)

	def test_parity_reads_back_every_plan(self):
		self.start()
		with self.worker():
			self.assertEqual(cm.rate_parity(self.conn.name, days=10)["breaks"], [])
		self.api.nights[self.listing(self.suite)]["standard"][day(2)]["rate"] = 1
		with self.worker():
			out = cm.rate_parity(self.conn.name, days=10)
		self.assertEqual([(b["date"], b["kamra_rate"], b["channel_rate"]) for b in out["breaks"]], [(day(2), 200.0, 1.0)])
		self.assertEqual(out["checked"], 40)

	def test_too_many_calls_wait_and_go_on(self):
		self.start()
		self.season(5, 9, 150)
		self.api.fail("PUT .*calendar", Answer(429, {"error": {"code": "rate_limited"}}, {"Retry-After": "7"}))
		self.assertEqual(self.flush()["restrictions"], {"sent": 2})
		self.assertEqual(self.night(self.double, 5)["rate"], 150)
		self.season(5, 9, 160, self.suite)
		self.api.fail("PUT .*calendar", Answer(429, {"error": {"code": "daily_quota_exceeded"}}, {"Retry-After": "7200"}))
		self.assertEqual(self.flush()["restrictions"], {"paused": 7200})
		self.assertEqual(self.flush(7300)["restrictions"], {"sent": 2})

	def test_no_answer_is_tried_again_and_a_refused_key_is_said(self):
		self.start()
		self.season(5, 9, 150)
		self.api.fail("PUT .*calendar", ConnectionError_())
		self.assertEqual(self.flush()["restrictions"], {"retry": 30})
		self.assertEqual(len(self.error_logs(f"Nestiz ARI {self.conn.name}")), 1)
		self.assertEqual(self.flush()["restrictions"], {"sent": 2})
		self.season(5, 9, 170, self.suite)
		self.api.fail("PUT .*calendar", Answer(402, {"error": {"code": "payment_required", "message": "Add a card"}}))
		self.assertEqual(self.flush()["restrictions"], {"failed": "Nestiz 402: Add a card"})
		self.assertEqual(frappe.db.get_value("Channel Manager Connection", self.conn.name, "last_push_status"),
		                 "FAILED: restrictions: Nestiz 402: Add a card")


class NestizDinarTestCase(NestizCase):
	"""Three decimals: what Kamra sends and splits keeps to the currency."""
	currency, country, price = "KWD", "Kuwait", 40.125

	def test_a_price_and_a_booking_of_two_rooms(self):
		self.start()
		self.assertEqual(self.api.nights[self.listing(self.double)]["standard"][day(1)]["rate"], 40.13)
		b = self.api.site_books(self.listing(self.double), day(1), day(3), rooms=2, amount=100.125,
			payment={"collected_by": "platform", "platform_commission": 15.005})
		self.hear(b, "booking.created")
		stays = self.stays("commission_amount")
		self.assertEqual(round(sum(float(s.amount_after_tax) for s in stays), 3), 100.125)
		self.check()


class NestizYenTestCase(NestizCase):
	"""No decimals: Nestiz refuses a price with any."""
	currency, country, price, decimals = "JPY", "Japan", 12345, 0

	def test_prices_are_whole(self):
		self.start()
		rates = {n["rate"] for plan in self.api.nights[self.listing(self.double)].values() for n in plan.values()}
		self.assertEqual(rates, {12345, 13580})
		self.assertEqual(self.error_logs(f"Nestiz ARI rejected {self.conn.name}"), [])


class NestizAvailabilityTestCase(NestizCase):
	def setUp(self):
		super().setUp()
		self.start()

	def test_a_direct_booking_is_held_moved_and_released(self):
		stay = self.book(self.double, 3, 2)
		self.flush()
		self.assertEqual(self.holds(self.double), [(day(3), day(5), 1)])
		self.assertEqual(len(self.api.made("POST bookings$")), 1)
		self.check()
		stay.reload()
		stay.check_out_date = day(7)
		stay.save()
		self.flush()
		self.assertEqual(self.holds(self.double), [(day(3), day(5), 1), (day(5), day(7), 1)])
		self.check()
		stay.reload()
		stay.update({"check_in_date": day(10), "check_out_date": day(12)})
		stay.save()
		self.flush()
		self.assertEqual(self.holds(self.double), [(day(10), day(12), 1)])
		self.cancel(stay.name)
		self.flush()
		self.assertEqual(self.holds(self.double), [])
		self.check()

	def test_a_hold_says_nothing_of_the_guest(self):
		self.book(self.double, 3, 2)
		self.flush()
		_m, _p, body = self.api.made("POST bookings$")[0]
		self.assertEqual(set(body), {"listing_id", "arrival", "departure", "rooms", "reference", "guest_name", "adults"})
		self.assertEqual(body["guest_name"], "Not for sale (Kamra)")

	def test_a_stay_cancelled_in_the_middle_of_a_hold_leaves_its_neighbours_held(self):
		for start in (2, 4, 6):
			self.book(self.double, start, 2)
		self.flush()
		self.assertEqual(self.holds(self.double), [(day(2), day(8), 1)])
		middle = frappe.db.get_value("Reservation", {"property": self.property, "check_in_date": day(4)})
		self.cancel(middle)
		self.api.peak.clear()
		self.flush()
		self.assertEqual(self.holds(self.double), [(day(2), day(4), 1), (day(6), day(8), 1)])
		self.check()
		self.assertEqual({n: self.api.peak[(self.listing(self.double), day(n))] for n in range(2, 8)},
		                 {2: 2, 3: 2, 4: 3, 5: 3, 6: 2, 7: 2})  # the neighbours never opened, not even for a moment

	def test_the_piece_on_the_full_nights_is_the_one_that_stays(self):
		for start in (2, 4, 6):
			self.book(self.double, start, 2)
		self.flush()
		b = self.api.site_books(self.listing(self.double), day(6), day(8), rooms=2)
		self.hear(b, "booking.created")
		self.cancel(frappe.db.get_value("Reservation", {"property": self.property, "check_in_date": day(4)}))
		self.api.peak.clear()
		self.flush()
		self.assertEqual(self.api.peak[(self.listing(self.double), day(6))], 0)
		self.check()

	def test_other_things_that_take_rooms_off_sale(self):
		room = frappe.db.get_value("Room", {"property": self.property, "room_type": self.double})
		frappe.get_doc("Room", room).update({"housekeeping_status": "Out of Order"}).save()
		self.flush()
		self.assertEqual(self.holds(self.double), [(day(0), day(HORIZON), 1)])
		self.check()
		frappe.get_doc("Room Type", self.double).update({"channel_hold_back": 1}).save()
		self.flush()
		self.check()
		m = frappe.get_doc("Channel Room Mapping", {"connection": self.conn.name, "external_rate_id": self.listing(self.suite)})
		m.max_rooms = 1
		m.save()
		self.flush()
		self.check()
		frappe.get_doc("Room", room).update({"housekeeping_status": "Clean"}).save()
		frappe.get_doc("Room Type", self.double).update({"channel_hold_back": 0}).save()
		m.reload()
		m.max_rooms = 0
		m.save()
		self.flush()
		self.assertEqual((self.holds(self.double), self.holds(self.suite)), ([], []))
		self.check()

	def test_a_room_built_or_taken_away(self):
		stay = [self.book(self.double, 1, 3) for _ in range(3)]
		frappe.get_doc({"doctype": "Room", "property": self.property, "room_type": self.double, "room_number": "DBL-4"}).insert(ignore_permissions=True)
		self.flush()
		self.assertEqual(self.api.listings[self.listing(self.double)]["units"], 4)
		self.check()
		frappe.delete_doc("Room", frappe.db.get_value("Room", {"property": self.property, "room_number": "DBL-4"}), force=True)
		self.flush()
		self.assertEqual(self.api.listings[self.listing(self.double)]["units"], 4)  # one more held instead
		self.check()
		self.cancel(stay[0].name)
		self.flush()
		self.check()

	def test_a_sites_booking_changes_nothing_at_nestiz(self):
		b = self.api.site_books(self.listing(self.double), day(2), day(5))
		self.hear(b, "booking.created")
		self.api.calls.clear()
		self.flush()
		self.assertEqual(self.api.made("bookings"), [])
		self.check()
		self.hear(self.api.site_cancels(b), "booking.cancelled")
		self.api.calls.clear()
		self.flush()
		self.assertEqual(self.api.made("bookings"), [])
		self.check()

	def test_the_last_room_sold_at_the_desk_and_on_a_site_at_once(self):
		for _ in range(2):
			self.book(self.double, 3, 2)
		self.flush()
		b = self.api.site_books(self.listing(self.double), day(3), day(5))  # Kamra has not heard of it
		self.book(self.double, 2, 3)
		self.flush()
		self.assertEqual(self.api.booked(self.listing(self.double), day(3)), 3)
		self.assertEqual(self.api.for_sale(self.listing(self.double), day(2)), 2)
		self.assertEqual(len(self.error_logs(f"Nestiz ARI rejected {self.conn.name}")), 1)
		self.hear(b, "booking.created")
		stay, = self.stays()
		self.assertEqual(stay.status, "Requested")  # kept for the staff to settle
		self.flush()
		self.assertEqual(self.left(self.double)[day(3)], 0)
		self.assertEqual(self.api.for_sale(self.listing(self.double), day(3)), 0)
		self.cancel(frappe.get_all("Reservation", filters={"property": self.property, "check_in_date": day(2)}, pluck="name")[0])
		self.flush()
		self.assertEqual(self.api.for_sale(self.listing(self.double), day(2)), 3)

	def test_nights_refused_then_back_as_they_were(self):
		"""One night of a stay is refused and the others are held; the desk
		then cancels. What was last sent would say nothing changed."""
		self.api.site_books(self.listing(self.double), day(4), day(5), rooms=3)  # Kamra has not heard of it
		stay = self.book(self.double, 3, 3)
		self.flush()
		self.assertEqual(self.holds(self.double), [(day(3), day(4), 1), (day(5), day(6), 1)])
		self.cancel(stay.name)
		self.flush()
		self.assertEqual(self.holds(self.double), [])

	def test_the_line_drops_halfway_and_the_desk_changes_its_mind(self):
		for start in (3, 5):
			self.book(self.double, start, 1)
		self.flush()
		stay = frappe.db.get_value("Reservation", {"property": self.property, "check_in_date": day(3)})
		self.cancel(stay)
		self.api.fail("cancel$", ConnectionError_(), after=True)
		self.flush()
		self.book(self.double, 3, 1)  # the very same night again
		self.pull()
		self.flush()
		self.check()

	def test_rooms_added_while_the_line_drops(self):
		for start in (3, 5, 7):
			self.book(self.double, start, 1)
		self.flush()
		for number in ("DBL-8", "DBL-9"):
			frappe.get_doc({"doctype": "Room", "property": self.property, "room_type": self.double, "room_number": number}).insert(ignore_permissions=True)
		m = frappe.get_doc("Channel Room Mapping", {"connection": self.conn.name, "external_rate_id": self.listing(self.double)})
		m.max_rooms = 3
		m.save()
		self.api.fail("POST bookings$", Answer(503, {"error": {"code": "unavailable"}}), times=3)
		for _ in range(5):
			self.flush()
		self.assertEqual(self.api.listings[self.listing(self.double)]["units"], 5)
		self.check()

	def test_both_pieces_on_full_nights(self):
		for start in (2, 4, 6):
			self.book(self.double, start, 2)
		self.flush()
		for start in (2, 6):
			self.hear(self.api.site_books(self.listing(self.double), day(start), day(start + 2), rooms=2), "booking.created")
		self.cancel(frappe.db.get_value("Reservation", {"property": self.property, "check_in_date": day(4)}))
		self.flush()
		self.assertEqual(self.holds(self.double), [(day(2), day(4), 1), (day(6), day(8), 1)])
		self.check()

	def test_an_answer_that_was_lost_makes_no_second_hold(self):
		self.book(self.double, 3, 2)
		self.api.fail("POST bookings$", ConnectionError_(), after=True)
		self.assertEqual(self.flush()["availability"], {"retry": 30})
		self.assertEqual(self.flush()["availability"], {"sent": 1})
		self.assertEqual(self.holds(self.double), [(day(3), day(5), 1)])
		self.check()

	def test_a_lost_answer_and_a_changed_mind(self):
		"""The hold Kamra never heard of comes back with the feed and goes."""
		stay = self.book(self.double, 3, 2)
		self.api.fail("POST bookings$", ConnectionError_(), after=True)
		self.flush()
		self.cancel(stay.name)
		self.flush()
		self.assertEqual(self.holds(self.double), [(day(3), day(5), 1)])
		self.pull()
		self.flush()
		self.assertEqual(self.holds(self.double), [])
		self.check()

	def test_the_same_hold_is_asked_again_within_the_day(self):
		for _ in range(3):
			stay = self.book(self.double, 3, 2)
			self.flush()
			self.check()
			self.cancel(stay.name)
			self.flush()
			self.check()
		self.assertEqual(self.holds(self.double), [])

	def test_kamra_restored_from_an_older_backup(self):
		before = frappe.get_all("Channel ARI State", filters={"connection": self.conn.name}, fields=["name", "sent_values"])
		self.pull()
		self.book(self.double, 3, 2)
		self.flush()
		frappe.db.delete("Channel ARI State", {"connection": self.conn.name, "name": ("not in", [r.name for r in before])})
		for r in before:
			frappe.db.set_value("Channel ARI State", r.name, "sent_values", r.sent_values)
		self.cancel(frappe.db.get_value("Reservation", {"property": self.property}))
		self.pull()
		self.flush()
		self.assertEqual(self.holds(self.double), [])
		self.check()

	def test_a_hold_that_is_gone_is_made_again(self):
		first, second = self.book(self.double, 3, 2), self.book(self.double, 5, 2)
		self.flush()
		hold, = self.api.live(self.listing(self.double), direct=True)
		self.api._touch(hold, status="cancelled")  # behind Kamra's back
		self.cancel(second.name)
		self.flush()
		self.assertEqual(self.holds(self.double), [(day(3), day(5), 1)])
		self.check()
		self.assertTrue(first.name)

	def test_a_listing_deleted_at_nestiz_does_not_stop_the_others(self):
		listing = self.listing(self.suite)
		del self.api.listings[listing]
		frappe.db.delete("Channel ARI State", {"connection": self.conn.name, "external_id": listing, "kind": "bookings"})
		self.book(self.suite, 2, 1)
		self.book(self.double, 2, 1)
		self.flush()
		self.check(self.double)
		self.assertEqual(len(self.error_logs(f"Nestiz ARI rejected {self.conn.name}")), 1)

	def test_an_entire_place_closes_its_rooms(self):
		villa = self.room_type("VIL", "Entire Villa", 900, 0, room_category="Villa")
		self.create_rooms()
		self.flush()
		self.assertEqual(self.api.listings[self.listing(villa)]["units"], 1)
		self.check(self.double, self.suite, villa)
		b = self.api.site_books(self.listing(villa), day(4), day(6))
		self.hear(b, "booking.created")
		self.flush()
		self.assertEqual(self.api.for_sale(self.listing(self.double), day(4)), 0)
		self.check(self.double, self.suite, villa)
		self.hear(self.api.site_cancels(b), "booking.cancelled")
		self.book(self.double, 8, 1)
		self.flush()
		self.assertEqual(self.api.for_sale(self.listing(villa), day(8)), 0)
		self.check(self.double, self.suite, villa)

	def test_a_room_out_of_order_for_long_is_held_in_pieces(self):
		with patch("kamra.channel_ari.ARI_HORIZON_DAYS", 200):
			room = frappe.get_doc("Room", {"property": self.property, "room_type": self.double})
			room.update({"housekeeping_status": "Out of Order"}).save()
			self.flush()
			self.assertEqual(self.holds(self.double), [(day(0), day(90), 1), (day(90), day(180), 1), (day(180), day(200), 1)])
			room.reload()
			room.update({"housekeeping_status": "Clean"}).save()
			self.flush()
			self.assertEqual(self.holds(self.double), [])

	def test_the_day_that_enters_the_calendar_is_held_too(self):
		frappe.get_doc("Room Type", self.double).update({"channel_hold_back": 1}).save()
		self.flush()
		self.api.calls.clear()
		with patch("kamra.channel_ari.ARI_HORIZON_DAYS", HORIZON + 1):
			ari.nightly_sweep()
			self.flush()
		self.assertEqual(self.holds(self.double), [(day(0), day(HORIZON), 1), (day(HORIZON), day(HORIZON + 1), 1)])
		self.assertEqual(len(self.api.made("bookings")), 1)


class NestizBookingsTestCase(NestizCase):
	def setUp(self):
		super().setUp()
		self.start()

	def site(self, *args, room_type=None, **kw):
		b = self.api.site_books(self.listing(room_type or self.double), *args, **kw)
		self.assertTrue(b, "the site could not sell it")
		return b

	def test_booked_changed_cancelled_by_webhook(self):
		b = self.site(day(2), day(4), notes="Late arrival", guest={"name": "Jane Martin", "email": "jane@example.com",
			"phone": "+593987654321", "arrival_time": "22:00"}, children=1, infants=1,
			payment={"collected_by": "property", "platform_commission": 45},
			price={"nights": [{"date": day(2), "amount": 100}, {"date": day(3), "amount": 200}], "city_tax": 6, "city_tax_collected_on_site": True})
		self.assertEqual(self.hear(b, "booking.created"), {"ok": True})
		stay, = self.stays("channel", "adults", "children", "special_requests", "commission_amount", "is_pay_at_hotel", "guest_name")
		self.assertEqual((stay.ota_ref, stay.status, stay.channel, float(stay.amount_after_tax), stay.adults, stay.children,
		                  float(stay.commission_amount), stay.is_pay_at_hotel, stay.guest_name),
		                 (b["ota_reservation_code"], "Confirmed", "Booking.com", 300, 2, 1, 45, 1, "Jane Martin"))
		for line in ("Late arrival", "22:00", "Infants: 1", "6 USD"):
			self.assertIn(line, stay.special_requests)
		rates = [float(r.rate) for r in frappe.get_doc("Reservation", stay.name).night_rates]
		self.assertAlmostEqual(rates[1], rates[0] * 2, places=2)
		self.hear(self.api.site_changes(b, arrival=day(5), departure=day(8), adults=1, amount=450))
		same, = self.stays("adults")
		self.assertEqual((same.name, str(same.check_in_date), str(same.check_out_date), float(same.amount_after_tax), same.adults),
		                 (stay.name, day(5), day(8), 450, 1))
		self.hear(self.api.site_cancels(b), "booking.cancelled")
		self.assertEqual([s.status for s in self.stays()], ["Cancelled"])
		self.flush()
		self.check()

	def test_late_and_repeated_deliveries_change_nothing(self):
		b = self.site(day(2), day(4))
		first = json.loads(json.dumps(b))
		second = json.loads(json.dumps(self.api.site_changes(b, departure=day(6))))
		gone = json.loads(json.dumps(self.api.site_cancels(b)))
		for order in ((second, first, second), (gone, second, first, gone)):
			for delivery in order:
				self.hear(delivery)
		self.assertEqual([(s.status, str(s.check_out_date)) for s in self.stays()], [("Cancelled", day(6))])
		self.flush()
		self.check()

	def test_a_cancellation_that_comes_first(self):
		b = self.site(day(2), day(4))
		first = json.loads(json.dumps(b))
		self.hear(self.api.site_cancels(b), "booking.cancelled")
		self.hear(first, "booking.created")
		self.assertEqual(self.stays(), [])
		self.flush()
		self.check()

	def test_a_lost_webhook_is_made_up_for_by_the_feed(self):
		made = [self.site(day(n), day(n + 2)) for n in range(1, 8)]
		self.pull()
		self.assertEqual({s.ota_ref for s in self.stays()}, {b["ota_reservation_code"] for b in made})
		self.api.site_cancels(made[0])
		self.api.site_changes(made[1], arrival=day(15), departure=day(16))
		self.pull()
		self.assertEqual(sum(s.status == "Cancelled" for s in self.stays()), 1)
		self.pull()
		self.api.calls.clear()
		self.pull()
		self.pull()
		self.assertEqual(len(self.api.made("GET bookings")), 2)  # the cursor: nothing is read twice
		self.flush()
		self.check()

	def test_the_feed_is_read_every_15_minutes_with_a_webhook_and_every_5_without(self):
		for secret, reads in ((True, 1), (False, 2)):
			frappe.cache.delete_value(f"nestiz_read::{self.conn.name}")
			if not secret:
				with self.worker():
					nestiz._share_secret([self.conn], "")
			self.api.calls.clear()
			with self.worker():
				cm.pull_bookings(self.conn.name)
				cm.pull_bookings(self.conn.name)
			self.assertEqual(len(self.api.made("GET bookings")), reads)

	def test_several_rooms_in_one_booking(self):
		b = self.site(day(2), day(4), rooms=3, amount=100, adults=5, payment={"collected_by": "platform", "platform_commission": 10})
		self.hear(b, "booking.created")
		stays = self.stays("adults", "commission_amount", "is_pay_at_hotel")
		code = b["ota_reservation_code"]
		self.assertEqual([s.ota_ref for s in stays], [code, f"{code}-1", f"{code}-2"])
		self.assertEqual([s.adults for s in stays], [2, 2, 1])
		self.assertEqual(sorted(float(s.amount_after_tax) for s in stays), [33.33, 33.33, 33.34])
		self.assertEqual(round(sum(float(s.commission_amount) for s in stays), 2), 10)
		self.assertEqual({s.is_pay_at_hotel for s in stays}, {0})
		self.flush()
		self.check()
		self.hear(self.api.site_changes(b, rooms=1, amount=40, adults=2))
		self.assertEqual([s.status for s in self.stays()], ["Confirmed", "Cancelled", "Cancelled"])
		self.hear(self.api.site_changes(b, rooms=2, amount=80))
		self.assertEqual(sum(s.status == "Confirmed" for s in self.stays()), 2)
		self.flush()
		self.check()
		self.hear(self.api.site_cancels(b), "booking.cancelled")
		self.assertEqual({s.status for s in self.stays()}, {"Cancelled"})
		self.flush()
		self.check()

	def test_a_guest_who_changes_room_type_keeps_one_stay(self):
		for reverse in (False, True):
			with self.subTest(new_booking_first=reverse):
				b = self.site(day(2), day(4))
				self.hear(b, "booking.created")
				new = self.api.site_moves_room(b, self.listing(self.suite))
				for delivery in ((new, b) if reverse else (b, new)):
					self.hear(delivery)
				live = self.stays(status="Confirmed")
				self.assertEqual([(s.room_type, s.ota_ref.split(".")[0]) for s in live], [(self.suite, b["ota_reservation_code"])])
				self.hear(b)  # the old one's cancellation again
				self.assertEqual(len(self.stays(status="Confirmed")), 1)
				self.flush()
				self.check()
				self.hear(self.api.site_cancels(new), "booking.cancelled")
				self.assertEqual(self.stays(status="Confirmed"), [])
				self.flush()
				self.check()

	def test_two_room_types_booked_under_one_number(self):
		one = self.site(day(2), day(4), ota_reservation_code="ABC123")
		two = self.site(day(2), day(4), room_type=self.suite, ota_reservation_code="ABC123")
		self.hear(one, "booking.created")
		self.hear(two, "booking.created")
		self.assertEqual([(s.ota_ref, s.room_type) for s in self.stays()], [("ABC123", self.double), ("ABC123.2", self.suite)])
		self.hear(self.api.site_cancels(one), "booking.cancelled")
		self.assertEqual([s.status for s in self.stays()], ["Cancelled", "Confirmed"])
		self.flush()
		self.check()

	def test_a_stay_typed_in_before_is_not_booked_twice(self):
		typed = self.book(self.double, 2, 2, source="OTA", channel="Booking.com", ota_ref="TYPED1")
		self.flush()
		b = self.site(day(2), day(4), ota_reservation_code="TYPED1")
		self.hear(b, "booking.created")
		self.assertEqual([s.name for s in self.stays()], [typed.name])
		self.flush()
		self.check()
		self.hear(self.api.site_cancels(b), "booking.cancelled")
		self.assertEqual([s.status for s in self.stays()], ["Cancelled"])

	def test_what_the_guest_paid_when_the_site_sends_the_payout(self):
		for platform, amount, totals, payment, tax, want in (
			("airbnb", 285, (327.75, 285), {"platform_commission": 42.75}, None, (327.75, 42.75)),
			("airbnb", 285, (337.75, 285), {"platform_commission": 42.75}, 10, (327.75, 42.75)),
			("airbnb", 285, (None, None), {"platform_commission": None}, None, (285, 0)),
			("agoda", 200, (240, 200), {"platform_commission": 40}, None, (240, 40)),
			("trip", 200, (220, 200), {"platform_commission": None}, 20, (200, 0)),
			("booking", 300, (300, 255), {"platform_commission": 45}, None, (300, 45)),
			("booking", 300, (None, None), {"platform_commission": None}, None, (300, None)),
			("expedia", 300, (300, None), {"platform_commission": None}, None, (300, None)),
			("booking", 300, (300, 300), {"platform_commission": 0}, None, (300, 0))):
			with self.subTest(platform=platform, totals=totals):
				self.assertEqual(nestiz._money({"platform": platform, "amount": amount, "payment": payment,
					"price": {"tax_collected_by_platform": tax}, "totals": {"guest_total": totals[0], "host_payout": totals[1]}}), want)

	def test_a_payout_corrected_later_leaves_the_stay_alone(self):
		b = self.site(day(2), day(4), payment={"collected_by": "property", "platform_commission": 45})
		self.hear(b, "booking.created")
		name = self.stays()[0].name
		frappe.db.set_value("Reservation", name, "special_requests", "Asked for a quiet room")
		self.hear(self.api._touch(b, payment={"collected_by": "property", "platform_commission": 30}))
		self.assertEqual(frappe.db.get_value("Reservation", name, "special_requests"), "Asked for a quiet room")
		self.hear(self.api.site_changes(b, departure=day(5)))
		self.assertEqual(str(self.stays()[0].check_out_date), day(5))

	def test_stays_that_are_over(self):
		old = self.api._stay(self.listing(self.double), day(-5), day(-3), 1, platform="booking", ota_reservation_code="OLD1",
			guest={}, amount=1, currency="USD")
		self.pull()
		self.assertEqual((self.stays(), self.error_logs(f"%{self.conn.name}%")), ([], []))
		self.assertTrue(old)

	def test_an_unmapped_room_is_said_once_and_saved_when_mapped(self):
		mapping = frappe.get_all("Channel Room Mapping", filters={"connection": self.conn.name, "room_type": self.suite},
			fields=["name", "external_room_id", "external_rate_id", "rate_plan"])
		b = self.site(day(2), day(4), room_type=self.suite)
		for m in mapping:
			frappe.delete_doc("Channel Room Mapping", m.name, force=True)
		self.hear(b, "booking.created")
		self.pull()
		self.pull()
		self.assertEqual(self.stays(), [])
		told = frappe.get_all("Kamra Notification", filters={"property": self.property}, pluck="subject")
		self.assertEqual(sum("not mapped" in s for s in told), 1)
		for m in mapping:
			frappe.get_doc({"doctype": "Channel Room Mapping", "connection": self.conn.name, "room_type": self.suite,
				**{k: m[k] for k in ("external_room_id", "external_rate_id", "rate_plan")}}).insert(ignore_permissions=True)
		self.pull()
		self.assertEqual([s.ota_ref for s in self.stays()], [b["ota_reservation_code"]])

	def test_another_currency_is_kept_for_the_staff(self):
		b = self.site(day(2), day(4), currency="EUR")
		self.hear(b, "booking.created")
		stay, = self.stays("special_requests")
		self.assertEqual((stay.status, float(stay.amount_after_tax or 0)), ("Requested", 0))
		self.assertIn("EUR", stay.special_requests)

	def test_a_save_that_fails_is_tried_again_with_the_feed(self):
		b = self.site(day(2), day(4))
		with patch("kamra.channel_manager._find_or_create_guest", side_effect=RuntimeError("database away")):
			self.hear(b, "booking.created")
		self.assertEqual(self.stays(), [])
		self.pull()
		self.assertEqual([s.status for s in self.stays()], ["Confirmed"])

	def at_the_desk(self, b, **values):
		"""The stay of a site's booking, changed by the staff; what was asked of Nestiz."""
		doc = frappe.get_doc("Reservation", {"property": self.property, "ota_ref": b["ota_reservation_code"]})
		doc.update(values)
		doc.save()
		self.api.calls.clear()
		self.flush()
		self.check()
		return [c[2] for c in self.api.made("/(release|no_show)$")]

	def arrives(self, *args, **kw):
		b = self.site(*args, **kw)
		self.hear(b, "booking.created")
		self.flush()
		return b

	def test_nights_the_desk_frees_are_sold_again(self):
		gone = self.arrives(day(3), day(5))
		self.cancel(frappe.db.get_value("Reservation", {"property": self.property, "ota_ref": gone["ota_reservation_code"]}))
		self.flush()
		self.assertEqual(self.api.made("release$")[-1][2], {"kind": "wont_come"})
		self.assertEqual(self.api.for_sale(self.listing(self.double), day(3)), 3)
		self.check()
		shorter = self.arrives(day(6), day(10))
		self.assertEqual(self.at_the_desk(shorter, check_out_date=day(8)), [{"kind": "early_departure", "date": day(8)}])
		later = self.arrives(day(11), day(14))
		self.assertEqual(self.at_the_desk(later, check_in_date=day(12)), [{"kind": "late_arrival", "date": day(12)}])
		moved = self.arrives(day(15), day(17))
		self.assertEqual(self.at_the_desk(moved, room_type=self.suite), [{"kind": "wont_come"}])
		self.assertEqual([self.api.for_sale(self.listing(rt), day(15)) for rt in (self.double, self.suite)], [3, 1])
		# the sites' own bookings are untouched
		self.assertEqual({b["status"] for b in (gone, shorter, later, moved)}, {"confirmed"})
		for b in (gone, shorter, later, moved):
			self.hear(b)
		self.pull()
		self.flush()
		self.check()

	def test_a_guest_who_does_not_come_or_leaves_today(self):
		tonight = self.arrives(day(0), day(3))
		self.assertEqual(self.at_the_desk(tonight, room_type=self.suite), [{"report_to_platform": False}])
		inside = self.arrives(day(0), day(4))
		inside["arrival"] = day(-2)  # two days have passed
		name = frappe.db.get_value("Reservation", {"property": self.property, "ota_ref": inside["ota_reservation_code"]})
		self.assertTrue(name)
		nestiz._store(self.conn, inside["id"], dict(nestiz._load(self.conn, inside["id"]), **{"from": day(-2)}))
		frappe.db.set_value("Reservation", name, {"status": "No Show", "check_in_date": day(-2)})  # as apply_no_show leaves it
		cm.enqueue_property_push(self.property)
		self.flush()
		self.assertEqual(self.api.made("release$")[-1][2], {"kind": "early_departure", "date": day(0)})
		self.check()

	def test_a_freed_stay_that_comes_back_is_held(self):
		b = self.arrives(day(3), day(5))
		name = frappe.db.get_value("Reservation", {"property": self.property, "ota_ref": b["ota_reservation_code"]})
		self.cancel(name)
		self.flush()
		self.assertTrue(self.api.site_changes(b, arrival=day(3), departure=day(6)))  # all of it stays given back at Nestiz
		b["release"]["released_nights"] = [day(3), day(4), day(5)]
		self.hear(b)
		self.flush()
		self.assertEqual([(str(s.check_in_date), str(s.check_out_date)) for s in self.stays(status="Confirmed")], [(day(3), day(6))])
		self.assertEqual(self.holds(self.double), [(day(3), day(6), 1)])
		self.check()

	def test_what_is_never_given_back(self):
		rooms = self.arrives(day(3), day(5), rooms=2)
		self.assertEqual(len(self.stays()), 2)
		self.cancel(self.stays()[1].name)  # one of two rooms: Nestiz gives back a booking whole
		self.flush()
		self.assertEqual((self.api.made("release$"), self.api.for_sale(self.listing(self.double), day(3))), ([], 1))
		frappe.db.set_value("Reservation", self.stays()[0].name, "ota_ref", "typed over")
		frappe.db.set_value("Reservation", self.stays()[1].name, "ota_ref", "typed over too")
		cm.enqueue_property_push(self.property)
		self.flush()
		self.assertEqual(self.api.made("release$"), [])
		self.assertEqual(rooms["status"], "confirmed")
		no = self.arrives(day(7), day(8))
		self.api.fail("release$", nestiz.NestizError(409, "conflict", "not now"))
		self.cancel(frappe.db.get_value("Reservation", {"property": self.property, "ota_ref": no["ota_reservation_code"]}))
		self.flush()
		self.assertEqual(self.api.for_sale(self.listing(self.double), day(7)), 2)  # fewer, never more
		ari.nightly_sweep()
		self.flush()

	def test_a_site_goes_by_its_own_name(self):
		"""Settings > Booking sources has Tiket.com; Nestiz says tiket."""
		if not frappe.db.exists("Booking Source", {"source_name": "Tiket.com"}):
			frappe.get_doc({"doctype": "Booking Source", "source_name": "Tiket.com", "source_type": "OTA",
				"commission_pct": 20}).insert(ignore_permissions=True)
		for n, (code, name) in enumerate({"tiket": "Tiket.com", "booking": "Booking.com", "new_site": "New Site"}.items()):
			self.hear(self.site(day(2 + n), day(3 + n), platform=code), "booking.created")
			self.assertEqual(self.stays("channel", "check_in_date")[-1].channel, name)
		frappe.cache.delete_keys("nestiz_list")
		self.api.fail("GET platforms", nestiz.NestizError(503, "unavailable", "down"))
		self.hear(self.site(day(6), day(7), platform="tiket"), "booking.created")
		self.assertEqual(self.stays("channel")[-1].channel, "Tiket.com")

	def test_little_is_known_of_the_guest(self):
		b = self.site(day(2), day(4), guest=None, adults=None, children=None, price=None, payment=None, totals=None, notes=None,
			platform="other", ota_reservation_code=None, rate_plan_id=None)
		self.hear(b, "booking.created")
		stay, = self.stays("adults", "children", "channel")
		self.assertEqual((stay.ota_ref, stay.adults, stay.children, stay.channel, float(stay.amount_after_tax)), (b["id"], 2, 0, "OTA", 300))


class NestizWebhookTestCase(NestizCase):
	def setUp(self):
		super().setUp()
		self.start()
		self.hook = next(iter(self.api.hooks.values()))

	def test_only_nestiz_is_let_in(self):
		b = self.api.site_books(self.listing(self.double), day(2), day(4))
		raw = json.dumps({"object": "event", "type": "booking.created", "data": b}).encode()
		good = self.api.sign(self.hook["secret"], raw)
		with patch.object(frappe, "enqueue") as queued:
			for signature in (None, "", "t=,v1=", "t=abc,v1=é", good[:-1] + "0" if good[-1] != "0" else good[:-1] + "1",
			                  self.api.sign("whsec_other", raw), self.api.sign(self.hook["secret"], raw, at=1)):
				with self.assertRaises(frappe.AuthenticationError):
					post_webhook(raw, signature)
			with self.assertRaises(frappe.AuthenticationError):
				post_webhook(raw + b" ", good)
			queued.assert_not_called()
			frappe.db.set_value("Channel Manager Connection", self.conn.name, "active", 0)
			with self.assertRaises(frappe.AuthenticationError):
				post_webhook(raw, good)

	def test_a_property_that_is_not_here_is_ignored(self):
		with patch.object(frappe, "enqueue") as queued:
			out = self.api.deliver(self.hook, "booking.created", {"object": "booking", "id": "x", "property_id": "elsewhere"})
		self.assertEqual(out, {"ok": True, "ignored": True})
		queued.assert_not_called()

	def test_our_own_holds_come_back_unnoticed(self):
		self.book(self.double, 2, 2)
		self.flush()
		hold, = self.api.live(direct=True)
		self.hear(hold, "booking.created")
		self.assertEqual(self.stays(), [])
		self.api.calls.clear()
		self.flush()
		self.assertEqual(self.api.calls, [])
		self.check()

	def test_a_sites_trouble_reaches_the_staff_once(self):
		listing = self.listing(self.double)
		for kind, data, said in (
			("channel.updated", {"object": "channel", "channel": "booking", "listing_id": listing, "status": "connected", "error": None}, None),
			("channel.updated", {"object": "channel", "channel": "booking", "listing_id": listing, "status": "connected", "error": "Rate closed"}, "Rate closed"),
			("channel.updated", {"object": "channel", "channel": "agoda", "listing_id": listing, "status": "disconnected"}, "no longer connected"),
			("channel.rate_error", {"channel": "expedia", "listing_id": listing, "message": "Too low"}, "Too low"),
			("booking.unmapped", {"channel": "booking", "listing_id": listing, "ota_reservation_code": "LOST1", "reason": "rate"}, "LOST1")):
			with self.subTest(kind=kind, said=said):
				before = frappe.db.count("Kamra Notification", {"property": self.property})
				for _ in range(2):
					self.assertEqual(self.api.deliver(self.hook, kind, data), {"ok": True})
				told = frappe.get_all("Kamra Notification", filters={"property": self.property}, pluck="subject", order_by="creation desc")
				self.assertEqual(len(told) - before, 1 if said else 0)
				if said:
					self.assertIn(said, " ".join(told))
		self.assertEqual(len(cm.sync_issues(self.property)["connections"][0]["errors"]), 8)


class NestizSitesTestCase(NestizCase):
	def setUp(self):
		super().setUp()
		self.start()
		self.rates = [m.external_rate_id for m in cm._mappings(self.conn.name) if m.room_type == self.double]
		self.rates.sort()

	def call(self, fn, *args, **kw):
		with self.worker():
			return getattr(nestiz, fn)(self.conn.name, *args, **kw)

	def test_what_can_be_connected(self):
		out = self.call("booking_sites")
		self.assertEqual([(s["channel"], s["airbnb"]) for s in out["sites"]], [("airbnb", True), ("booking", False), ("hotelspecials", False), ("tiket", False)])
		self.assertEqual({r["room_type"]: [x["name"] for x in r["rates"]] for r in out["rooms"]},
		                 {"Double Room": [None, "With Breakfast"], "Garden Suite": [None, "With Breakfast"]})

	def test_a_wrong_number_at_the_site_can_be_corrected(self):
		listing = self.listing(self.double)
		for number in ("1111111", "1234567"):
			self.call("connect_site", "booking", listing, hotel_id=number)
		self.assertEqual([c[2]["hotel_id"] for c in self.api.made("POST .*channels$")], ["1111111", "1234567"])
		self.call("go_live", "booking", listing, {self.rates[0]: "Double-flexible"})
		self.call("connect_site", "booking", listing, hotel_id="1234567")
		self.assertEqual(len(self.api.made("POST .*channels$")), 2)

	def test_a_hotel_gone_from_nestiz_says_what_to_press(self):
		self.conn.db_set("external_property_id", "gone")
		with self.worker(), self.assertRaisesRegex(frappe.ValidationError, "Press Create rooms on Nestiz"):
			nestiz.fetch_property_details(self.conn)

	def test_a_hotel_site_from_its_number_to_on_sale(self):
		listing = self.listing(self.double)
		options = self.call("connect_site", "booking", listing, hotel_id=" 1234567 ")["options"]
		self.assertEqual(self.api.made("POST .*channels$")[0][2], {"channel": "booking", "hotel_id": "1234567"})
		self.assertNotIn("Double-locked", [o["id"] for o in options])
		out = self.call("go_live", "booking", listing, {self.rates[0]: "Double-flexible", self.rates[1]: "Double-non-refundable"})
		self.assertEqual(out, {"status": "connected", "error": None})
		maps = self.api.sites[(listing, "booking")]["maps"]
		self.assertEqual(maps, {"standard": "Double-flexible", self.rates[1].split(":")[1]: "Double-non-refundable"})
		rooms = {r["listing"]: r["sites"] for r in self.call("booking_sites")["rooms"]}
		self.assertEqual([s["status"] for s in rooms[listing]], ["connected"])
		self.assertEqual(self.call("connect_site", "booking", listing, hotel_id="1234567")["options"], options)
		self.call("disconnect_site", "booking", listing)
		self.assertEqual({r["listing"]: r["sites"] for r in self.call("booking_sites")["rooms"]}[listing], [])

	def test_only_a_plan_is_sold_there(self):
		listing = self.listing(self.double)
		self.call("connect_site", "booking", listing, hotel_id="1")
		self.call("go_live", "booking", listing, json.dumps({self.rates[0]: "", self.rates[1]: "Double-flexible"}))
		self.assertEqual(self.api.sites[(listing, "booking")]["maps"], {self.rates[1].split(":")[1]: "Double-flexible"})

	def test_airbnb_goes_through_its_own_page(self):
		listing = self.listing(self.double)
		self.assertEqual(self.call("connect_site", "airbnb", listing), {"authorization_url": "https://www.airbnb.com/oauth"})
		self.api.sites[(listing, "airbnb")]["status"] = "authorized"  # the owner said yes
		self.assertTrue(self.call("connect_site", "airbnb", listing)["options"])
		self.call("go_live", "airbnb", listing, {self.rates[0]: "Double-flexible"})
		self.assertEqual(self.api.sites[(listing, "airbnb")]["status"], "connected")

	def test_credentials_go_to_the_site_and_nowhere_else(self):
		self.call("connect_site", "hotelspecials", self.listing(self.double), hotel_id="9", credentials=json.dumps({"username": "u", "password": "s3cret-pw"}))
		self.assertEqual(self.api.made("POST .*channels$")[0][2]["credentials"], {"username": "u", "password": "s3cret-pw"})
		for doctype, field in (("Channel ARI State", "sent_values"), ("Error Log", "error"), ("Channel ARI Outbox", "detail")):
			self.assertFalse(frappe.db.exists(doctype, {field: ("like", "%s3cret-pw%")}))

	def test_nothing_goes_on_sale_before_prices_and_rooms_are_sent(self):
		listing = self.listing(self.double)
		self.call("connect_site", "booking", listing, hotel_id="1")
		self.book(self.double, 3, 2)  # waiting to go out
		with self.assertRaisesRegex(frappe.ValidationError, "not all reached Nestiz"):
			self.call("go_live", "booking", listing, {self.rates[0]: "Double-flexible"})
		self.flush()
		self.call("go_live", "booking", listing, {self.rates[0]: "Double-flexible"})
		self.check()

	def test_wrong_choices_are_said(self):
		listing = self.listing(self.double)
		with self.assertRaisesRegex(frappe.ValidationError, "hotel_id is required"):
			self.call("connect_site", "booking", listing)
		self.call("connect_site", "booking", listing, hotel_id="1")
		for rates, why in (({}, "at least one"), ({r: "Double-flexible" for r in self.rates}, "same rate"), ({"x": "Double-flexible"}, "at least one")):
			with self.assertRaisesRegex(frappe.ValidationError, why):
				self.call("go_live", "booking", listing, rates)
		with self.assertRaisesRegex(frappe.ValidationError, "not mapped"):
			self.call("disconnect_site", "booking", "no-such-listing")
		self.call("go_live", "booking", listing, {self.rates[0]: "Double-flexible"})
		suite = self.listing(self.suite)
		self.call("connect_site", "booking", suite, hotel_id="1")
		with self.assertRaisesRegex(frappe.ValidationError, "taken by another"):
			self.call("go_live", "booking", suite, {suite: "Double-flexible"})

	def test_who_may_connect_a_site(self):
		user = frappe.get_doc({"doctype": "User", "email": f"nz-{frappe.generate_hash(length=6)}@example.com", "first_name": "Desk",
			"send_welcome_email": 0, "roles": [{"role": "Front Desk"}]}).insert(ignore_permissions=True).name
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- test fixture
		try:
			for fn, args in (("create_rooms", ()), ("connect_site", ("booking", "x")), ("go_live", ("booking", "x", {})), ("disconnect_site", ("booking", "x"))):
				with self.assertRaises(frappe.PermissionError):
					self.call(fn, *args)
		finally:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture


class NestizAnythingGoesTestCase(NestizCase):
	"""Random days at a hotel: the desk and the sites sell, change and cancel in
	any order. Whatever happened, once everything is read and sent the sites
	can sell exactly what Kamra has left."""

	def act(self, rng, desk, sites, freed=0):
		"""One thing somebody does; returns True when it was a booking site.
		`freed`: the staff also cancel stays of the sites themselves."""
		rt = rng.choice([self.double, self.suite])
		start, nights = rng.randint(0, 14), rng.randint(1, 5)
		what = rng.choice(["book", "book", "move", "cancel", "block", "site", "site", "site", "site_change", "site_cancel", "site_room",
		                   *["desk_cancel"] * freed])
		if what == "book" and min(self.left(rt)[day(start + i)] for i in range(nights)) > 0:
			desk.append(self.book(rt, start, nights).name)
		elif what == "move" and desk:
			doc = frappe.get_doc("Reservation", rng.choice(desk))
			doc.update({"check_in_date": day(start), "check_out_date": day(start + nights)})
			frappe.db.savepoint("move")
			try:
				doc.save()
			except frappe.ValidationError:
				frappe.db.rollback(save_point="move")
		elif what == "cancel" and desk:
			self.cancel(desk.pop(rng.randrange(len(desk))))
		elif what == "desk_cancel" and sites:
			gone = sites.pop(rng.randrange(len(sites)))["ota_reservation_code"]
			for s in self.stays(status="Confirmed"):
				if s.ota_ref.split("-")[0].split(".")[0] == gone:
					self.cancel(s.name)
		elif what == "block":
			frappe.get_doc("Room Type", rt).update({"channel_hold_back": rng.randint(0, 1)}).save()
		elif what == "site":
			b = self.api.site_books(self.listing(rt), day(start), day(start + nights), rooms=rng.choice([1, 1, 2]))
			if b:
				sites.append(b)
				return True
		elif what.startswith("site_") and sites:
			b = sites.pop(rng.randrange(len(sites)))
			if what == "site_cancel":
				self.api.site_cancels(b)
				return True
			if what == "site_change":
				done = self.api.site_changes(b, arrival=day(start), departure=day(start + nights))
				sites.append(b)
				return bool(done)
			new = self.api.site_moves_room(b, self.listing(self.suite if b["listing_id"] == self.listing(self.double) else self.double))
			sites.append(new or b)
			return bool(new)
		return False

	def settle(self):
		for _ in range(3):
			self.pull()
			self.flush()

	def sort_out(self, desk):
		"""A room two people sold at once is kept for the staff: here they
		confirm the site's guest, once they have cancelled their own."""
		while True:
			for s in self.stays(status="Requested"):
				doc = frappe.get_doc("Reservation", s.name)
				doc.status = "Confirmed"
				frappe.db.savepoint("confirm")
				try:
					doc.save()
				except frappe.ValidationError:
					frappe.db.rollback(save_point="confirm")
			if not (self.stays(status="Requested") and desk):
				break
			self.cancel(desk.pop())
		self.settle()

	def agree(self, sites):
		"""Same rooms to sell, and each booking is one stay with its dates."""
		self.check()
		want = sorted((b["listing_id"], b["arrival"], b["departure"]) for b in sites for _ in range(b["rooms"]))
		have = sorted((self.listing(s.room_type), str(s.check_in_date), str(s.check_out_date))
		              for s in self.stays() if s.status in ("Confirmed", "Requested"))
		self.assertEqual(have, want)

	def test_told_at_once_nothing_is_ever_sold_twice(self):
		self.at_once(range(3))

	def test_told_late_out_of_order_and_over_a_bad_line(self):
		self.late(range(10, 13))

	def at_once(self, seeds):
		for seed in seeds:
			rng = random.Random(seed)
			with self.subTest(seed=seed):
				self.setUp()
				self.start()
				desk, sites = [], []
				for _ in range(25):
					before = {rt: self.left(rt) for rt in (self.double, self.suite)}
					self.api.peak.clear()
					if self.act(rng, desk, sites, freed=2):
						self.settle()
					else:
						self.flush()
					for rt, nights in before.items():
						after, listing = self.left(rt), self.listing(rt)
						for night, n in nights.items():
							# no night was open wider, at any moment, than before or after. A
							# full one may be for an instant: while the hold it shares is cut
							# in two, or when a site's guest gives up a room kept back here
							if n:
								self.assertLessEqual(self.api.peak.get((listing, night), 0), max(n, after[night]), (seed, night))
					self.assertFalse(self.stays(status="Requested"))
				self.agree(sites)

	def late(self, seeds):
		for seed in seeds:
			rng = random.Random(seed)
			with self.subTest(seed=seed):
				self.setUp()
				self.start()
				desk, sites, post = [], [], []
				for _ in range(30):
					if rng.random() < 0.15:
						self.api.fail(rng.choice(["POST bookings$", "PATCH bookings", "cancel$", "GET bookings", "PUT .*calendar"]),
						              ConnectionError_(), after=rng.random() < 0.5)
					self.act(rng, desk, sites)
					post += [json.loads(json.dumps(b)) for b in self.api.bookings.values() if rng.random() < 0.2]
					if rng.random() < 0.4:
						self.flush()
					if post and rng.random() < 0.5:
						self.hear(post.pop(rng.randrange(len(post))))
					if rng.random() < 0.2:
						self.pull()
				self.api.failures.clear()
				self.settle()
				self.sort_out(desk)
				self.agree(sites)
