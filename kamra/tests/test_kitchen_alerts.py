"""A new order can ring the kitchen's devices: web push when it is sent, then
once a minute until somebody taps Start, ten times at most, then F&B is told
(kamra.push, kamra.kitchen_alerts)."""

from __future__ import annotations

import json
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from kamra import guest_ordering, kitchen_alerts, pos, push
from kamra.settings import save_settings
from kamra.tests.audit_fixtures import (
	PROP_A, PROP_B, TODAY, AuditTestCase, ensure_user, make_property, make_reservation,
	make_room, make_room_type)
from kamra.tests.test_kitchen_tickets import KitchenCase
from kamra.tests.test_pos_refunds import PIN, SUPERVISOR
from kamra.tests.test_room_alerts import Phone, PushService, as_user, b64

SUB = "Kamra Push Subscription"
RING = "kamra.kitchen_alerts.ring"


class Device(Phone):
	"""A browser that can turn alerts on for rooms, for the kitchen, or both."""

	def keys(self):
		return self.endpoint, b64(self.public), b64(self.auth)

	def kitchen(self):
		push.kitchen_subscribe(*self.keys())
		return self

	def rooms(self):
		push.subscribe(*self.keys())
		return self


def endpoints(subs) -> list:
	return sorted(s.endpoint for s in subs)


def devices(kind, property=PROP_A):
	perm = (("POS Order", "take_orders") if kind == push.KITCHEN
	        else ("Housekeeping Task", "do_housekeeping"))
	return endpoints(push.devices(kind, property, perm))


class TestKitchenDevices(AuditTestCase):
	def setUp(self):
		super().setUp()
		make_property(PROP_A)
		frappe.db.delete(SUB)
		self.cook = ensure_user("ut-kit-cook@example.test", ["F&B Manager"])
		self.maid = ensure_user("ut-kit-hk@example.test", ["Housekeeping"])
		self.revenue = ensure_user("ut-kit-rev@example.test", ["Revenue Manager"])
		# Front Desk may do both, so one device can be turned on for both
		self.both = ensure_user("ut-kit-both@example.test", ["Front Desk", "Housekeeping"])

	def kinds(self, device):
		return frappe.db.get_value(SUB, {"endpoint": device.endpoint}, ["for_rooms", "for_kitchen"])

	def test_a_device_rings_only_for_what_it_was_turned_on_for(self):
		with as_user(self.both):
			tablet, phone = Device("tablet").kitchen(), Device("phone").rooms()
		self.assertEqual(devices(push.KITCHEN), [tablet.endpoint])
		self.assertEqual(devices(push.ROOMS), [phone.endpoint])

	def test_turning_on_one_kind_keeps_the_other(self):
		with as_user(self.both):
			one = Device("one").rooms()
			one.kitchen()
			self.assertEqual(push.keep(*one.keys()), {"rooms": True, "kitchen": True})
		self.assertEqual(self.kinds(one), (1, 1))

	def test_keep_turns_nothing_on(self):
		with as_user(self.both):
			tablet = Device("tablet").kitchen()
			self.assertEqual(push.keep(*tablet.keys()), {"rooms": False, "kitchen": True})
			self.assertEqual(push.keep(*Device("new").keys()), {"rooms": False, "kitchen": False})
		self.assertEqual(self.kinds(tablet), (0, 1))
		self.assertEqual(frappe.db.count(SUB), 1)

	def test_keep_moves_the_device_to_whoever_signed_in(self):
		with as_user(self.cook):
			tablet = Device("tablet").kitchen()
		with as_user(self.both):
			push.keep(*tablet.keys())
		self.assertEqual(frappe.get_all(SUB, pluck="user"), [self.both])

	def test_a_device_turned_on_by_someone_else_does_not_carry_their_choice_over(self):
		with as_user(self.cook):
			tablet = Device("tablet").kitchen()
		with as_user(self.both):
			tablet.rooms()
		self.assertEqual(self.kinds(tablet), (1, 0))  # only what the new person turned on
		self.assertEqual(frappe.get_all(SUB, pluck="user"), [self.both])

	def test_keep_carries_the_choice_to_whoever_signed_in(self):
		with as_user(self.cook):
			tablet = Device("tablet").kitchen()
		with as_user(self.both):
			self.assertEqual(push.keep(*tablet.keys()), {"rooms": False, "kitchen": True})
		self.assertEqual(self.kinds(tablet), (0, 1))
		self.assertEqual(frappe.get_all(SUB, pluck="user"), [self.both])

	def test_the_five_newest_count_every_kind(self):
		with as_user(self.both):
			tablets = [Device(f"d{i}").kitchen() for i in range(3)]
			for i in range(3):
				Device(f"r{i}").rooms()
		self.assertEqual(frappe.db.count(SUB, {"user": self.both}), 5)
		self.assertIsNone(self.kinds(tablets[0]))
		self.assertEqual(self.kinds(tablets[1]), (0, 1))

	def test_each_kind_needs_its_own_right(self):
		with as_user(self.maid):
			for call in (lambda: Device("x").kitchen(), lambda: push.kitchen_status(PROP_A)):
				with self.assertRaises(frappe.PermissionError):
					call()
		with as_user(self.cook):
			for call in (lambda: Device("y").rooms(), lambda: push.status(PROP_A)):
				with self.assertRaises(frappe.PermissionError):
					call()
			self.assertIn("key", push.kitchen_status(PROP_A))
		with as_user(self.revenue), self.assertRaises(frappe.PermissionError):
			push.keep(*Device("z").keys())

	def test_a_kitchen_user_can_turn_their_own_device_off(self):
		with as_user(self.cook):
			tablet = Device("tablet").kitchen()
		with as_user(self.maid):
			push.unsubscribe(tablet.endpoint)
		self.assertEqual(frappe.db.count(SUB), 1)
		with as_user(self.cook):
			push.unsubscribe(tablet.endpoint)
		self.assertEqual(frappe.db.count(SUB), 0)

	def test_devices_from_before_the_kitchen_still_ring_for_rooms(self):
		default = {c.Field: str(c.Default).strip("'") for c in frappe.db.sql(
			"show columns from `tabKamra Push Subscription`", as_dict=True)}
		self.assertEqual((default["for_rooms"], default["for_kitchen"]), ("1", "0"))


class TestKitchenAlerts(KitchenCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		make_property(PROP_B, business_date=TODAY)
		save_settings(PROP_A, "fnb", {"pos_kitchen_alerts": 1})
		frappe.db.delete(SUB)
		# ring_due rings every waiting order on the site
		frappe.db.set_value("POS Order", {"alerts_open": 1}, "alerts_open", 0)
		self.service = PushService()
		self._stack.enter_context(patch.object(push, "_post", self.service))

		def run_now(method, **kwargs):
			if method == RING:
				kitchen_alerts.ring(kwargs["order"])

		self._stack.enter_context(patch.object(frappe, "enqueue", run_now))
		self.cook = ensure_user("ut-kit-cook@example.test", ["F&B Manager"])
		self.maid = ensure_user("ut-kit-hk@example.test", ["Housekeeping", "Front Desk"])
		self.elsewhere = ensure_user("ut-kit-other@example.test", ["F&B Manager"])
		frappe.permissions.add_user_permission("Property", PROP_B, self.elsewhere,
		                                       ignore_permissions=True)
		with as_user(self.cook):
			self.tablet = Device("tablet").kitchen()
		with as_user(self.maid):
			self.hk_phone = Device("hk").rooms()
		with as_user(self.elsewhere):
			self.away = Device("away").kitchen()

	def rung(self):
		return self.service.to()

	def message(self, device=None):
		device = device or self.tablet
		return device.read(next(s[1] for s in self.service.sent if s[0] == device.endpoint))

	def a_minute_later(self, order):
		if frappe.db.get_value("POS Order", order, "last_alert_at"):
			frappe.db.set_value("POS Order", order, "last_alert_at",
			                    add_to_date(now_datetime(), seconds=-61), update_modified=False)
		self.service.sent.clear()
		kitchen_alerts.ring_due()

	def quiet_from_now(self, order):
		self.a_minute_later(order)
		self.assertEqual(self.rung(), [])
		self.assertEqual(self.field(order, "alerts_open"), 0)

	def told(self):
		return frappe.get_all("Kamra Notification", pluck="subject", filters={
			"property": PROP_A, "module": "fnb", "subject": ("like", "Nobody has started%")})

	def void(self, order, dish):
		pos.void_item(order, self.row(order, dish), "wrong dish",
		              supervisor=SUPERVISOR, supervisor_pin=PIN)

	def test_the_timer_runs_it_every_minute(self):
		from kamra import hooks
		self.assertIn("kamra.kitchen_alerts.ring_due", hooks.scheduler_events["cron"]["* * * * *"])

	def test_off_by_default(self):
		save_settings(PROP_A, "fnb", {"pos_kitchen_alerts": 0})
		order = self.sent()
		self.assertEqual(self.rung(), [])
		self.assertEqual(self.field(order, "alerts_open"), 0)

	def test_sending_rings_the_kitchen_at_once_and_nobody_else(self):
		order = self.sent()
		self.assertEqual(self.rung(), [self.tablet.endpoint])
		message = self.message()
		self.assertEqual(message["title"], "New order: Table T1")
		self.assertEqual(message["url"], "/kamra/kitchen")
		self.assertEqual(message["tag"], order)
		self.assertIn("tap Start", message["body"])
		self.assertIn("UT Counter", message["body"])
		self.assertEqual(self.field(order, "alerts_sent"), 1)

	def test_the_next_one_waits_a_minute(self):
		order = self.sent()
		self.service.sent.clear()
		kitchen_alerts.ring_due()
		self.assertEqual(self.rung(), [])
		self.a_minute_later(order)
		self.assertEqual(self.rung(), [self.tablet.endpoint])
		self.assertEqual(self.field(order, "alerts_sent"), 2)

	def test_start_stops_it(self):
		order = self.sent()
		pos.accept_ticket(order)
		self.quiet_from_now(order)

	def test_ready_stops_it(self):
		order = self.sent()
		pos.mark_prepared(order)
		self.quiet_from_now(order)

	def test_it_rings_while_any_dish_waits(self):
		order = self.sent(self.dosa, self.lime)
		self.void(order, self.dosa)
		self.a_minute_later(order)
		self.assertEqual(self.rung(), [self.tablet.endpoint])
		self.void(order, self.lime)
		self.quiet_from_now(order)

	def test_cancel_stops_it(self):
		order = self.sent()
		pos.cancel_order(order, "guest left", supervisor=SUPERVISOR, supervisor_pin=PIN)
		self.quiet_from_now(order)

	def test_switching_the_alerts_off_stops_it(self):
		order = self.sent()
		save_settings(PROP_A, "fnb", {"pos_kitchen_alerts": 0})
		self.quiet_from_now(order)

	def test_a_paid_order_still_rings_until_started(self):
		order = self.sent()
		pos.pay_order(order, "Cash")
		self.a_minute_later(order)
		self.assertEqual(self.rung(), [self.tablet.endpoint])

	def test_an_order_refunded_in_full_stops(self):
		order = self.sent()
		pos.pay_order(order, "Cash")
		self.refund(order)
		self.quiet_from_now(order)

	def test_a_later_round_rings_again(self):
		order = self.sent()
		pos.accept_ticket(order)
		self.quiet_from_now(order)
		pos.send_round(order, [{"menu_item": self.lime, "qty": 1}])
		self.assertEqual(self.rung(), [self.tablet.endpoint])
		self.assertEqual(self.field(order, "alerts_sent"), 1)

	def test_a_round_sent_while_ringing_starts_a_fresh_ten(self):
		order = self.sent()
		for _ in range(3):
			self.a_minute_later(order)
		self.service.sent.clear()
		pos.send_round(order, [{"menu_item": self.lime, "qty": 1}])
		self.assertEqual(self.rung(), [self.tablet.endpoint])
		self.assertEqual(self.field(order, "alerts_sent"), 1)

	def test_ten_unstarted_then_f_and_b_is_told_once(self):
		order = self.sent()
		for _ in range(9):
			self.a_minute_later(order)
			self.assertEqual(self.rung(), [self.tablet.endpoint])
		self.assertEqual(self.field(order, "alerts_sent"), 10)
		self.assertEqual(self.told(), [])
		self.a_minute_later(order)
		self.assertEqual(self.rung(), [])
		self.assertEqual(self.told(), ["Nobody has started the kitchen order - Table T1"])
		self.a_minute_later(order)
		self.assertEqual(len(self.told()), 1)

	def test_with_no_device_on_the_bell_still_comes(self):
		frappe.db.delete(SUB)
		order = self.sent()
		for _ in range(10):
			self.a_minute_later(order)
		self.assertEqual(len(self.told()), 1)

	def test_auto_kot_rings_once(self):
		frappe.db.set_value("POS Outlet", self.outlet, "kot_mode", "Auto-accept and print")
		order = self.sent()
		self.assertEqual(self.rung(), [self.tablet.endpoint])
		self.assertNotIn("tap Start", self.message()["body"])
		self.quiet_from_now(order)
		self.assertEqual(self.told(), [])

	def test_a_guest_qr_order_rings_when_staff_accept_it(self):
		order = self.bill((self.dosa, 1), source="QR")
		self.assertEqual(self.rung(), [])
		guest_ordering.accept_guest_order(order)
		self.assertEqual(self.rung(), [self.tablet.endpoint])

	def test_the_alert_names_no_guest(self):
		room_type = make_room_type(PROP_A, "UTK")
		room = make_room(PROP_A, room_type, "901")
		stay = make_reservation(
			PROP_A, room_type, TODAY, frappe.utils.add_days(TODAY, 2),
			status="Checked In", room=room)
		guest = frappe.db.get_value("Reservation", stay.name, "guest_name")
		dish = [{"menu_item": self.dosa, "qty": 1}]
		for extra, title in (
				({"room": room, "order_type": "Room Service"}, "New order: Room 901"),
				({"order_type": "Takeaway", "customer_name": "Budi Santoso"}, "New order: Takeaway"),
				({"table_no": "Pak Budi"}, "New order: UT Counter"),
				({"table_no": "7"}, "New order: Table 7")):
			with self.subTest(extra=extra):
				self.service.sent.clear()
				pos.send_order(self.outlet, dish, property=PROP_A, notes="for Budi",
				               allergy_note="nuts", **extra)
				message = self.message()
				self.assertEqual(message["title"], title)
				text = json.dumps(message)
				for private in (guest, "Budi", "nuts", "UT Dosa"):
					self.assertNotIn(private, text)

	def test_a_table_on_the_outlet_list_is_named(self):
		frappe.db.set_value("POS Outlet", self.outlet, "tables", "[Garden]\nPatio:4")
		pos.send_order(self.outlet, [{"menu_item": self.dosa, "qty": 1}], property=PROP_A,
		               table_no="Patio")
		self.assertEqual(self.message()["title"], "New order: Table Patio")

	def test_in_the_language_of_whoever_is_signed_in_on_the_device(self):
		frappe.db.set_value("User", self.cook, "language", "id")
		self.sent()
		self.assertEqual(self.message()["title"], "Pesanan baru: Meja T1")

	def test_sending_only_queues_the_alert(self):
		with patch.object(frappe, "enqueue") as queued:
			self.sent()
		self.assertEqual(self.service.sent, [])
		call = next(c for c in queued.call_args_list if c.args[:1] == (RING,))
		self.assertEqual((call.kwargs["queue"], call.kwargs["enqueue_after_commit"]), ("short", True))

	def test_a_queue_that_is_down_does_not_stop_the_order(self):
		def down(method, *args, **kwargs):
			if method == RING:
				raise ConnectionError("redis is down")

		with patch.object(frappe, "enqueue", down):
			order = self.sent()
		self.assertEqual(self.states(order), ["cooking"])
		kitchen_alerts.ring_due()  # the timer rings it instead
		self.assertEqual(self.rung(), [self.tablet.endpoint])

	def test_a_dead_push_service_does_not_stop_the_order(self):
		self.service.answers[self.tablet.endpoint] = ConnectionError("down")
		order = self.sent()
		self.assertEqual(self.states(order), ["cooking"])
