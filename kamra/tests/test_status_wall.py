"""The status wall: the whole hotel on one read-only TV screen.

It counts what the hotel already records (room states, today's movement,
housekeeping tasks, service tickets, food still cooking) and flags what is
late. Requests and food only show for roles that could open them anyway.
"""

from __future__ import annotations

import frappe
from frappe.utils import add_days, add_to_date, now_datetime, nowdate

from kamra import dashboards
from kamra.tests.audit_fixtures import (
	PROP_A,
	AuditTestCase,
	ensure_user,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

SUPERVISOR = "ut-wall-hksup@kamra.local"
ATTENDANT = "ut-wall-hk@kamra.local"


def _ticket(subject: str, category: str, room: str, late: bool = False) -> str:
	doc = frappe.get_doc({
		"doctype": "Service Ticket", "property": PROP_A, "subject": subject,
		"category": category, "priority": "Medium", "room": room,
	}).insert(ignore_permissions=True)
	if late:
		frappe.db.set_value("Service Ticket", doc.name, "due_by",
		                    add_to_date(now_datetime(), hours=-1))
	return doc.name


class StatusWallTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		today = nowdate()
		make_property(PROP_A, business_date=today, country="India")
		rt = make_room_type(PROP_A, "STD", base_price=1000)
		self.r101 = make_room(PROP_A, rt, "101")
		self.r102 = make_room(PROP_A, rt, "102")
		self.r103 = make_room(PROP_A, rt, "103")
		frappe.db.set_value("Room", self.r102, "housekeeping_status", "Dirty")
		# one guest in house leaving today, one still to arrive
		make_reservation(PROP_A, rt, str(add_days(today, -2)), today,
		                 status="Checked In", room=self.r101)
		make_reservation(PROP_A, rt, today, str(add_days(today, 1)), room=self.r103)
		frappe.get_doc({
			"doctype": "Housekeeping Task", "property": PROP_A, "room": self.r102,
			"task_type": "Checkout Clean", "status": "Pending",
		}).insert(ignore_permissions=True)
		_ticket("Extra towels", "Housekeeping", self.r101)
		_ticket("AC not cooling", "Maintenance", self.r101, late=True)
		ensure_user(SUPERVISOR, ["Housekeeping Supervisor"])
		ensure_user(ATTENDANT, ["Housekeeping"])

	def tearDown(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- restore
		super().tearDown()

	def test_counts_the_hotel(self):
		wall = dashboards.status_wall(PROP_A)
		self.assertEqual(wall["rooms"]["Dirty"], 1)
		self.assertEqual(wall["rooms"]["occupied"], 1)
		self.assertEqual(wall["rooms"]["total"], 3)
		self.assertEqual(wall["movement"]["arriving"], 1)
		self.assertEqual(wall["movement"]["departing"], 1)
		self.assertEqual(wall["hk_tasks"]["count"], 1)
		self.assertEqual(wall["hk_tasks"]["top"][0]["room_no"], "102")
		self.assertEqual(wall["requests"]["count"], 1)
		self.assertEqual(wall["requests"]["top"][0]["subject"], "Extra towels")
		self.assertEqual(wall["work_orders"]["count"], 1)
		self.assertEqual(wall["food"]["count"], 0)

	def test_flags_what_is_late(self):
		wall = dashboards.status_wall(PROP_A)
		self.assertEqual(wall["work_orders"]["late"], 1)
		self.assertTrue(wall["work_orders"]["top"][0]["late"])
		self.assertEqual(wall["requests"]["late"], 0)
		self.assertEqual(wall["late"], 1)

	def test_counts_what_was_done_today(self):
		towels = frappe.get_all("Service Ticket", {"property": PROP_A,
		                                          "subject": "Extra towels"}, pluck="name")[0]
		ticket = frappe.get_doc("Service Ticket", towels)
		ticket.status = "Resolved"
		ticket.save(ignore_permissions=True)
		wall = dashboards.status_wall(PROP_A)
		self.assertEqual(wall["requests"]["count"], 0)
		self.assertEqual(wall["done_today"]["requests"], 1)

	def test_lists_who_is_on_the_open_work(self):
		ac = frappe.get_all("Service Ticket", {"property": PROP_A,
		                                       "subject": "AC not cooling"}, pluck="name")[0]
		frappe.db.set_value("Service Ticket", ac, "assigned_to_user", SUPERVISOR)
		wall = dashboards.status_wall(PROP_A)
		self.assertEqual(len(wall["staff"]), 1)
		self.assertEqual(wall["staff"][0]["open"], 1)
		self.assertEqual(wall["staff"][0]["late"], 1)
		self.assertEqual(wall["work_orders"]["top"][0]["assigned_to"], wall["staff"][0]["name"])
		self.assertNotIn("_rows", wall["hk_tasks"])

	def test_supervisor_sees_rooms_not_tickets_or_food(self):
		frappe.set_user(SUPERVISOR)  # nosemgrep: frappe-setuser -- the HK supervisor
		wall = dashboards.status_wall(PROP_A)
		self.assertEqual(wall["hk_tasks"]["count"], 1)
		self.assertIsNone(wall["requests"])
		self.assertIsNone(wall["work_orders"])
		self.assertIsNone(wall["food"])
		self.assertNotIn("requests", wall["done_today"])

	def test_attendant_cannot_open_it(self):
		frappe.set_user(ATTENDANT)  # nosemgrep: frappe-setuser -- a room attendant
		with self.assertRaises(frappe.PermissionError):
			dashboards.status_wall(PROP_A)
