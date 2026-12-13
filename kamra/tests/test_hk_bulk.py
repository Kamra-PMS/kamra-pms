"""Housekeeping Board bulk actions: one call for many rooms, each room checked
by the single-room rules, a refused room reported without stopping the rest."""

from __future__ import annotations

from unittest.mock import patch

import frappe

from kamra import api
from kamra.tests.audit_fixtures import PROP_A, TODAY, AuditTestCase, ensure_user, make_property, make_room, make_room_type

MAID = "ut.hkbulk.maid@test.local"
SUPERVISOR = "ut.hkbulk.sup@test.local"


class HkBulkTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		make_property(PROP_A, business_date=TODAY)
		rt = make_room_type(PROP_A, "STD", base_price=1000)
		self.rooms = [make_room(PROP_A, rt, n) for n in ("101", "102", "103")]
		for r in self.rooms:
			frappe.db.set_value("Room", r, "housekeeping_status", "Dirty")
		ensure_user(MAID, ["Housekeeping"])
		ensure_user(SUPERVISOR, ["Housekeeping Supervisor"])
		self._stack.enter_context(patch("kamra.housekeeping._notify_role"))
		self.pings = self._stack.enter_context(patch("kamra.realtime.frappe.publish_realtime"))

	def status(self, room):
		return frappe.db.get_value("Room", room, "housekeeping_status")

	def test_status_for_many_rooms_reports_the_one_refused(self):
		out = api.hk_bulk_update(self.rooms[:2] + ["NO-SUCH-ROOM"], "status", status="Inspected")
		self.assertEqual(out["done"], self.rooms[:2])
		self.assertEqual([f["room"] for f in out["failed"]], ["NO-SUCH-ROOM"])
		self.assertIn("not found", out["failed"][0]["error"])
		self.assertFalse(out["ok"])
		self.assertEqual([self.status(r) for r in self.rooms], ["Inspected", "Inspected", "Dirty"])
		# other open boards are told, as for a single change
		rooms_pinged = {c.args[1]["name"] for c in self.pings.call_args_list
		                if c.args[0] == "kamra_changed" and c.args[1]["doctype"] == "Room"}
		self.assertEqual(rooms_pinged, set(self.rooms[:2]))

	def test_an_attendant_keeps_the_single_room_limits(self):
		frappe.set_user(MAID)  # nosemgrep: frappe-setuser -- test fixture
		out = api.hk_bulk_update(self.rooms, "status", status="Out of Order")
		self.assertEqual(out["done"], [])
		self.assertEqual(len(out["failed"]), 3)
		self.assertIn("supervisor", out["failed"][0]["error"])
		self.assertEqual({self.status(r) for r in self.rooms}, {"Dirty"})
		out = api.hk_bulk_update(frappe.as_json(self.rooms), "status", status="Clean")
		self.assertTrue(out["ok"])
		self.assertEqual({self.status(r) for r in self.rooms}, {"Clean"})
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.get_doc({"doctype": "Housekeeping Task", "property": PROP_A,
		                "room": self.rooms[0], "task_type": "Checkout Clean",
		                "priority": "High", "status": "Pending"}).insert(ignore_permissions=True)
		frappe.set_user(MAID)  # nosemgrep: frappe-setuser -- test fixture
		for action in ("assign", "unassign"):  # handing out work is the supervisor's
			out = api.hk_bulk_update(self.rooms[:1], action, user=MAID)
			self.assertIn("supervisor", out["failed"][0]["error"])
		self.assertFalse(frappe.db.get_all("Housekeeping Task", {"assigned_to_user": MAID}))

	def test_assign_and_clear_the_open_task_of_each_room(self):
		task = frappe.get_doc({"doctype": "Housekeeping Task", "property": PROP_A,
		                       "room": self.rooms[0], "task_type": "Checkout Clean",
		                       "priority": "High", "status": "Pending"}
		                      ).insert(ignore_permissions=True).name
		frappe.set_user(SUPERVISOR)  # nosemgrep: frappe-setuser -- test fixture
		out = api.hk_bulk_update(self.rooms[:2], "assign", user=MAID)
		self.assertEqual(out["done"], [self.rooms[0]])
		self.assertEqual(out["failed"][0]["room"], self.rooms[1])
		self.assertIn("no open housekeeping task", out["failed"][0]["error"])
		self.assertEqual(frappe.db.get_value("Housekeeping Task", task,
		                                     ["assigned_to_user", "assignment_status"]),
		                 (MAID, "Assigned"))
		# not housekeeping staff here: refused per room, as the single assign is
		out = api.hk_bulk_update(self.rooms[:1], "assign", user="Administrator")
		self.assertIn("not housekeeping staff", out["failed"][0]["error"])
		out = api.hk_bulk_update(self.rooms[:1], "unassign")
		self.assertTrue(out["ok"])
		self.assertEqual(frappe.db.get_value("Housekeeping Task", task,
		                                     ["assigned_to_user", "assignment_status"]),
		                 (None, "Unassigned"))

	def test_bad_requests_are_refused_up_front(self):
		for kwargs in ({"rooms": [], "action": "status", "status": "Clean"},
		               {"rooms": self.rooms, "action": "delete"},
		               {"rooms": self.rooms, "action": "status"},
		               {"rooms": self.rooms, "action": "assign"}):
			with self.assertRaises(frappe.ValidationError):
				api.hk_bulk_update(**kwargs)
