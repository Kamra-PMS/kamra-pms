"""A problem shared by many rooms (a floor's Wi-Fi, say): each room gets its
own ticket, and the tickets are linked so staff see it is one problem."""

from __future__ import annotations

import frappe

from kamra import api, tickets
from kamra.tests.audit_fixtures import (
	PROP_A, PROP_B, TODAY, AuditTestCase, ensure_user, make_property, make_room, make_room_type)


class TicketRoomsTestCase(AuditTestCase):
	properties = (PROP_A, PROP_B)
	DESK = "ut.tktrooms.desk@test.local"

	def setUp(self):
		super().setUp()
		self.at(TODAY)
		make_property(PROP_A, business_date=TODAY)
		make_property(PROP_B, business_date=TODAY)
		rt = make_room_type(PROP_A)
		self.r1, self.r2, self.r3 = (make_room(PROP_A, rt, n) for n in ("UT901", "UT902", "UT903"))
		self.other_hotel_room = make_room(PROP_B, make_room_type(PROP_B), "UT991")
		ensure_user(self.DESK, ["Front Desk"])
		frappe.set_user(self.DESK)  # nosemgrep: frappe-setuser -- the staff persona

	def wifi(self, **kw):
		return api.create_ticket(PROP_A, "UT Wi-Fi down", "Maintenance", **kw)

	def test_each_room_gets_its_own_ticket(self):
		out = self.wifi(rooms=[self.r1, self.r2, self.r3])
		self.assertEqual(len(out["tickets"]), 3)
		self.assertEqual(out["ticket"], out["tickets"][0])
		rooms = [frappe.db.get_value("Service Ticket", t, "room") for t in out["tickets"]]
		self.assertEqual(rooms, [self.r1, self.r2, self.r3])

	def test_the_tickets_are_linked_to_the_first(self):
		first, second, third = self.wifi(rooms=[self.r1, self.r2, self.r3])["tickets"]
		self.assertIsNone(frappe.db.get_value("Service Ticket", first, "linked_to"))
		for t in (second, third):
			self.assertEqual(frappe.db.get_value("Service Ticket", t, "linked_to"), first)

	def test_each_ticket_lists_the_others(self):
		first, second, third = self.wifi(rooms=[self.r1, self.r2, self.r3])["tickets"]
		for t in (first, second, third):
			linked = {x["name"] for x in tickets.ticket_detail(t)["linked"]}
			self.assertEqual(linked, {first, second, third} - {t})

	def test_the_list_counts_the_linked_tickets(self):
		made = self.wifi(rooms=[self.r1, self.r2])["tickets"]
		alone = self.wifi(room=self.r3)["ticket"]
		rows = {r["name"]: r for r in tickets.tickets_search(PROP_A)["tickets"]}
		self.assertEqual([rows[t]["linked_count"] for t in made], [1, 1])
		self.assertEqual(rows[alone]["linked_count"], 0)

	def test_rooms_arrive_as_text_from_the_screen(self):
		out = self.wifi(rooms=frappe.as_json([self.r2, self.r3]))
		self.assertEqual(len(out["tickets"]), 2)
		out = self.wifi(room=self.r1, rooms=f"{self.r2}, {self.r1}")
		self.assertEqual(len(out["tickets"]), 2, "a repeated room makes one ticket")

	def test_a_single_room_ticket_is_unchanged(self):
		out = self.wifi(room=self.r1)
		self.assertNotIn("tickets", out)
		d = tickets.ticket_detail(out["ticket"])
		self.assertEqual((d["room"], d["linked_to"], d["linked"]), (self.r1, None, []))

	def test_a_ticket_without_a_room_still_works(self):
		out = self.wifi()
		self.assertIsNone(frappe.db.get_value("Service Ticket", out["ticket"], "room"))

	def test_a_room_from_another_hotel_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.wifi(rooms=[self.r1, self.other_hotel_room])

	def test_each_ticket_is_solved_on_its_own(self):
		first, second = self.wifi(rooms=[self.r1, self.r2])["tickets"]
		tickets.resolve_ticket(first, "Router on floor 9 replaced")
		self.assertEqual(frappe.db.get_value("Service Ticket", second, "status"), "Open")
		linked = tickets.ticket_detail(second)["linked"]
		self.assertEqual([(x["name"], x["status"]) for x in linked], [(first, "Resolved")])
