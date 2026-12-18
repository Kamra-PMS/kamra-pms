"""A property can have the front desk ask housekeeping to check a room's items
before check-out: the request is a "Room Check" task on the phone, and the
guest cannot be checked out until the count is saved (Settings -> Housekeeping)."""

from __future__ import annotations

from datetime import datetime

import frappe

from kamra import api, assistant, mcp_tools
from kamra import room_assets as ra
from kamra.auto_stay import auto_check_out_for_property
from kamra.settings import save_settings
from kamra.tests.audit_fixtures import PROP_A, d, ensure_user, make_reservation
from kamra.tests.test_room_assets import RoomAssetsTestCase

KEY = "hk_room_check_before_checkout"


class TestRoomCheck(RoomAssetsTestCase):
	def setUp(self):
		super().setUp()
		self.imported()
		self.res = self.check_in().name

	def on(self):
		save_settings(PROP_A, "housekeeping", {KEY: 1})

	def full(self):
		sheet = ra._quantities(PROP_A)[self.r101]
		return {item: qty for item, qty in sheet.items() if qty}

	def tasks(self):
		return frappe.get_all("Housekeeping Task", filters={"reservation": self.res, "task_type": "Room Check"},
		                      fields=["name", "status"])

	def status(self):
		return frappe.db.get_value("Reservation", self.res, "status")

	def assert_blocked(self):
		with self.assertRaisesRegex(frappe.ValidationError, "checked the room"):
			api.check_out(self.res, early_reason="test")
		self.assertEqual(self.status(), "Checked In")

	def test_off_by_default(self):
		out = ra.stay_asset_check(self.res)
		self.assertFalse(out["required"])

	def test_on_blocks_check_out_until_counted(self):
		self.on()
		out = ra.stay_asset_check(self.res)
		self.assertTrue(out["required"])
		self.assertIsNone(out["request"])
		self.assert_blocked()

	def test_request_is_one_phone_task(self):
		self.on()
		first = ra.request_room_check(self.res)
		self.assertEqual(ra.request_room_check(self.res)["task"], first["task"])
		self.assertEqual(len(self.tasks()), 1)
		queue = api.hk_queue(PROP_A)["tasks"]
		self.assertEqual(queue[0]["task_type"], "Room Check")
		self.assertTrue(queue[0]["claimable"])
		self.assertEqual(ra.stay_asset_check(self.res)["request"]["status"], "Waiting")
		api.hk_claim_task(first["task"])
		self.assertEqual(ra.stay_asset_check(self.res)["request"]["status"], "Taken")

	def test_task_cannot_be_done_without_a_count(self):
		self.on()
		task = ra.request_room_check(self.res)["task"]
		with self.assertRaises(frappe.ValidationError):
			api.hk_update_task(task, "Done")

	def test_count_closes_the_task_and_leaves_the_room_as_it_was(self):
		self.on()
		frappe.db.set_value("Room", self.r101, "housekeeping_status", "Dirty")
		task = ra.request_room_check(self.res)["task"]
		ra.record_room_count(self.r101, self.full(), task)
		self.assertEqual(self.tasks()[0]["status"], "Done")
		self.assertEqual(frappe.db.get_value("Room", self.r101, "housekeeping_status"), "Dirty")
		self.assertIsNotNone(ra.stay_asset_check(self.res)["count"])
		ra.assert_room_checked(frappe.get_doc("Reservation", self.res), None)

	def test_yesterdays_count_is_not_enough(self):
		self.on()
		name = ra.record_room_count(self.r101, self.full())["count"]
		frappe.db.set_value("Room Asset Count", name, "counted_on",
		                    frappe.utils.add_days(frappe.utils.now_datetime(), -1))
		self.assertIsNone(ra.stay_asset_check(self.res)["count"])
		self.assert_blocked()

	def test_room_without_items_is_not_blocked(self):
		self.on()
		ra.remove_asset_room(self.r101)
		self.assertFalse(ra.stay_asset_check(self.res).get("required"))
		ra.assert_room_checked(frappe.get_doc("Reservation", self.res), None)

	def test_skipping_needs_the_permission_and_a_reason(self):
		self.on()
		ra.request_room_check(self.res)
		doc = frappe.get_doc("Reservation", self.res)
		desk = ensure_user("desk.roomcheck@kamra.test", ["Front Desk"])
		frappe.set_user(desk)  # nosemgrep: frappe-setuser -- the role under test
		with self.assertRaises(frappe.PermissionError):
			ra.assert_room_checked(doc, "phone is flat")
		admin = ensure_user("admin.roomcheck@kamra.test", ["Hotel Admin"])
		frappe.set_user(admin)  # nosemgrep: frappe-setuser -- the role under test
		with self.assertRaises(frappe.ValidationError):
			ra.assert_room_checked(doc, "   ")
		ra.assert_room_checked(doc, "phone is flat")

	# -- AI agents and the other ways out ---------------------------------

	def agent(self, channel="MCP"):
		prev = frappe.flags.kamra_agent_call
		frappe.flags.kamra_agent_call = channel
		self.addCleanup(frappe.flags.__setitem__, "kamra_agent_call", prev)

	def mcp(self, tool, **arguments):
		spec = next(t for t in mcp_tools.TOOLS if t.name == tool)
		return mcp_tools.call_tool(spec, arguments, PROP_A)

	def test_copilot_check_out_is_held(self):
		self.on()
		# the copilot only proposes a check-out; staff press Confirm, and that
		# press is held by the room check too
		frappe.local.kamra_chat_confirms = []
		try:
			out = assistant._run_tool("check_out", {"reservation": self.res}, PROP_A)
			self.assertEqual(out["status"], "awaiting_confirmation")
			token = frappe.local.kamra_chat_confirms[0]["token"]
		finally:
			del frappe.local.kamra_chat_confirms
		with self.assertRaisesRegex(frappe.ValidationError, "checked the room"):
			assistant.confirm_action(token)
		self.assertEqual(self.status(), "Checked In")

	def test_mcp_check_out_is_held(self):
		self.on()
		with self.assertRaisesRegex(frappe.ValidationError, "checked the room"):
			self.mcp("check_out", reservation=self.res, early_reason="test",
			         room_check_skip_reason="sent by the agent")
		self.assertEqual(self.status(), "Checked In")

	def test_an_agent_can_never_skip_the_check(self):
		self.on()
		doc = frappe.get_doc("Reservation", self.res)
		for channel in ("MCP", "Chat"):
			self.agent(channel)  # as Administrator, who may skip at the desk
			self.assertFalse(ra.stay_asset_check(self.res)["can_skip"])
			with self.assertRaises(frappe.PermissionError):
				ra.assert_room_checked(doc, "the agent says so")

	def test_agents_can_ask_housekeeping(self):
		self.on()
		out = self.mcp("request_room_check", reservation=self.res)
		self.assertEqual(out["status"], "Waiting")
		self.assertEqual(assistant._run_tool("request_room_check", {"reservation": self.res}, PROP_A)["task"],
		                 out["task"])
		self.assertEqual(len(self.tasks()), 1)

	def test_checkout_context_says_a_check_is_waiting(self):
		self.assertIsNone(api.checkout_context(self.res)["room_check"])
		self.on()
		waiting = api.checkout_context(self.res)["room_check"]
		self.assertIn("checked", waiting["message"])
		self.assertIsNone(waiting["request"])
		ra.record_room_count(self.r101, self.full())
		self.assertIsNone(api.checkout_context(self.res)["room_check"])

	def test_auto_check_out_waits_for_the_count(self):
		self.on()
		frappe.db.set_value("Property", PROP_A, "auto_check_out", 1)
		prev = frappe.flags.allow_unsettled_checkout
		frappe.flags.allow_unsettled_checkout = True  # nothing owed: only the room holds it
		self.addCleanup(frappe.flags.__setitem__, "allow_unsettled_checkout", prev)
		out_day = datetime.fromisoformat(f"{frappe.utils.getdate(d(1))} 12:00:00")
		self.assertNotIn(self.res, auto_check_out_for_property(PROP_A, out_day))
		self.assertEqual(self.status(), "Checked In")
		why = frappe.db.get_value("Agent Action Log", {
			"action_type": "auto_check_out_skipped", "reference_name": self.res}, "rationale")
		self.assertIn("checked the room", why)

	def test_the_count_belongs_to_the_stay_that_asked(self):
		# two stays left "in house" on one room: a count must unlock the one asking
		self.on()
		other = make_reservation(PROP_A, self.rt, d(-1), d(1)).name
		frappe.db.set_value("Reservation", other, {"status": "Checked In", "room": self.r101})
		for res, with_task in ((self.res, True), (other, False)):
			task = ra.request_room_check(res)["task"]
			ra.record_room_count(self.r101, self.full(), task if with_task else None)
			ra.assert_room_checked(frappe.get_doc("Reservation", res), None)

	def move_to_102(self):
		r102 = frappe.db.get_value("Room", {"property": PROP_A, "room_number": "102"})
		frappe.db.set_value("Reservation", self.res, "room", r102)
		return r102

	def test_the_old_rooms_count_is_not_the_new_rooms(self):
		self.on()
		ra.record_room_count(self.r101, self.full())
		self.move_to_102()
		with self.assertRaisesRegex(frappe.ValidationError, "checked the room"):
			ra.assert_room_checked(frappe.get_doc("Reservation", self.res), None)

	def test_a_request_follows_a_room_move(self):
		self.on()
		task = ra.request_room_check(self.res)["task"]
		api.hk_claim_task(task)
		api.move_reservation(self.res, self.r102, reason="test")
		self.assertEqual(frappe.db.get_value("Housekeeping Task", task, "room"), self.r102)
		self.assertEqual(len(self.tasks()), 1)
		state = ra.stay_asset_check(self.res)["request"]
		self.assertEqual((state["task"], state["status"]), (task, "Waiting"))  # for anyone to take
		ra.record_room_count(self.r102, {i: q for i, q in ra._quantities(PROP_A)[self.r102].items() if q})
		ra.assert_room_checked(frappe.get_doc("Reservation", self.res), None)

	def test_a_request_left_on_another_room_is_not_asked(self):
		self.on()
		ra.request_room_check(self.res)
		self.move_to_102()  # a move that went round move_reservation
		self.assertIsNone(ra.stay_asset_check(self.res)["request"])
		self.assertIsNone(api.checkout_context(self.res)["room_check"]["request"])

	def test_a_count_before_the_request_is_not_enough(self):
		self.on()
		name = ra.record_room_count(self.r101, self.full())["count"]
		frappe.db.set_value("Room Asset Count", name, "counted_on",
		                    frappe.utils.add_to_date(frappe.utils.now_datetime(), minutes=-5))
		ra.request_room_check(self.res)  # the desk asks again: the earlier count is stale
		self.assert_blocked()

	def test_group_rooms_can_be_asked_together(self):
		self.on()
		gb = frappe.get_doc({"doctype": "Group Booking", "property": PROP_A, "group_name": "Room check group",
		                     "check_in_date": d(-1), "check_out_date": d(1)}).insert(ignore_permissions=True)
		frappe.db.set_value("Reservation", self.res, "group_booking", gb.name)
		out = ra.group_room_checks(gb.name, [self.res])["results"]
		self.assertEqual([r["reservation"] for r in out], [self.res])
		self.assertNotIn("error", out[0])
		self.assertEqual(len(self.tasks()), 1)

	def test_auto_check_out_asks_housekeeping(self):
		self.on()
		frappe.db.set_value("Property", PROP_A, "auto_check_out", 1)
		prev = frappe.flags.allow_unsettled_checkout
		frappe.flags.allow_unsettled_checkout = True
		self.addCleanup(frappe.flags.__setitem__, "allow_unsettled_checkout", prev)
		out_day = datetime.fromisoformat(f"{frappe.utils.getdate(d(1))} 12:00:00")
		auto_check_out_for_property(PROP_A, out_day)
		auto_check_out_for_property(PROP_A, out_day)  # asked once, not every run
		self.assertEqual([t["status"] for t in self.tasks()], ["Pending"])
