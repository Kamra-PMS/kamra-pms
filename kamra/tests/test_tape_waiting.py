"""Tape chart: the list of stays waiting for a room or a decision
(tape_chart_waiting), giving one a room with move_reservation, and the free
rooms offered when the room asked for is taken."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra import api
from kamra.kamra.doctype.reservation.reservation import InventoryRefused


class TestTapeWaiting(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		self.ci = str(add_days(nowdate(), 5))
		self.co = str(add_days(nowdate(), 7))
		self.prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST TAPE " + frappe.generate_hash(length=8)}
		).insert(ignore_permissions=True).name
		self.types, self.rooms = {}, {}
		for code, numbers in (("STD", ("101", "102", "103")), ("DLX", ("201",))):
			rt = frappe.get_doc({"doctype": "Room Type", "property": self.prop,
				"room_type_code": code, "room_type_name": code, "base_price": 3000,
				"tax_percent": 10, "adults_capacity": 2}).insert(ignore_permissions=True).name
			self.types[code] = rt
			for n in numbers:
				self.rooms[n] = frappe.get_doc({"doctype": "Room", "property": self.prop,
					"room_type": rt, "room_number": n, "housekeeping_status": "Clean"}
				).insert(ignore_permissions=True).name
		frappe.response.pop("free_rooms", None)

	def book(self, room=None, **kw):
		return api.create_booking(self.prop, self.types["STD"], self.ci, self.co,
		                          "Tape Guest", adults=2, room=room,
		                          assign_room=0, **kw)["reservation"]

	def waiting(self):
		return {r.name: r for r in api.tape_chart_waiting(self.prop, nowdate(), 14)}

	def test_lists_unassigned_and_holds_only(self):
		no_room = self.book()
		placed = self.book(room=self.rooms["101"])
		held = self.book(room=self.rooms["102"])
		frappe.db.set_value("Reservation", held, "status", "Held")
		rows = self.waiting()
		self.assertIn(no_room, rows)
		self.assertIn(held, rows)
		self.assertNotIn(placed, rows)
		self.assertEqual(rows[held].room_number, "102")
		self.assertEqual(rows[no_room].room_type_name, "STD")

	def test_move_gives_a_waiting_stay_a_room(self):
		held = self.book()
		frappe.db.set_value("Reservation", held, "status", "Held")
		api.move_reservation(held, self.rooms["103"], reason="test", confirm_price=1)
		self.assertEqual(frappe.db.get_value("Reservation", held, "room"), self.rooms["103"])

	def test_taken_room_offers_free_rooms_same_type_first(self):
		self.book(room=self.rooms["101"])
		held = self.book(room=self.rooms["102"])
		frappe.db.set_value("Reservation", held, "status", "Held")
		mover = self.book()
		with self.assertRaises(InventoryRefused):
			api.move_reservation(mover, self.rooms["101"], reason="test", confirm_price=1)
		free = [r["room_number"] for r in frappe.response.get("free_rooms")]
		# 101 is booked and 102 held by an enquiry: neither is offered
		self.assertEqual(free, ["103", "201"])
		self.assertTrue(frappe.response["free_rooms"][0]["same_type"])
		self.assertFalse(frappe.response["free_rooms"][1]["same_type"])
