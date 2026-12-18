"""The Room Board and the Housekeeping Board read "today" as the hotel's
business date, as In House does, and a Room Block tells open boards it
changed, so a room taken out of service or released shows straight away."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra import hooks, realtime
from kamra.api import room_board
from kamra.rooms import rooms_board


class RoomBoardStatusTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		self.property = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST RB STATUS " + frappe.generate_hash(length=8)}).insert(
			ignore_permissions=True).name
		rt = frappe.get_doc({"doctype": "Room Type", "property": self.property,
			"room_type_code": "STD", "room_type_name": "Standard", "base_price": 1000,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		self.rooms = [frappe.get_doc({"doctype": "Room", "property": self.property,
			"room_type": rt, "room_number": n}).insert(ignore_permissions=True).name
			for n in ("101", "102")]
		# the night audit has not run yet: the hotel is still on yesterday
		self.bd = add_days(nowdate(), -1)
		frappe.db.set_value("Property", self.property, "business_date", self.bd)

	def block(self, room, start, end):
		return frappe.get_doc({"doctype": "Room Block", "property": self.property,
			"room": room, "from_date": start, "to_date": end, "block_status": "Active",
			"reason": "Maintenance"}).insert(ignore_permissions=True)

	def arrival(self, room, day):
		guest = frappe.get_doc({"doctype": "Guest", "first_name": "Board",
			"full_name": "Board Guest"}).insert(ignore_permissions=True).name
		res = frappe.get_doc({"doctype": "Reservation", "property": self.property,
			"guest": guest, "guest_name": "Board Guest", "room": room,
			"room_type": frappe.db.get_value("Room", room, "room_type"),
			"check_in_date": day, "check_out_date": add_days(day, 1),
			"adults": 1, "status": "Confirmed"})
		res.flags.ignore_validate = True
		res.insert(ignore_permissions=True)
		return res.name

	def test_room_board_reads_the_business_date(self):
		# blocked for the business date only: shown, though the calendar moved on
		self.block(self.rooms[0], self.bd, nowdate())
		# starts on the calendar date: not out of service yet for the hotel
		self.block(self.rooms[1], nowdate(), add_days(nowdate(), 2))
		board = rooms_board(self.property)
		self.assertEqual(board["date"], str(self.bd))
		rooms = {r.name: r for r in board["rooms"]}
		self.assertEqual(rooms[self.rooms[0]]["block"]["reason"], "Maintenance")
		self.assertIsNone(rooms[self.rooms[1]]["block"])

	def test_arrival_on_the_business_date_holds_the_room(self):
		due = self.arrival(self.rooms[0], self.bd)
		self.arrival(self.rooms[1], nowdate())
		rooms = {r.name: r for r in rooms_board(self.property)["rooms"]}
		self.assertEqual(rooms[self.rooms[0]]["arrival"]["reservation"], due)
		self.assertIsNone(rooms[self.rooms[1]]["arrival"])

	def test_housekeeping_board_reads_the_business_date(self):
		self.block(self.rooms[0], self.bd, nowdate())
		rooms = {r.name: r for r in room_board(self.property)["rooms"]}
		self.assertEqual(rooms[self.rooms[0]]["block"]["reason"], "Maintenance")

	def test_a_room_block_tells_open_boards(self):
		self.assertIn("Room Block", realtime.WATCHED)
		events = hooks.doc_events["Room Block"]
		for event in ("after_insert", "on_update", "on_trash"):
			handlers = events[event]
			handlers = [handlers] if isinstance(handlers, str) else handlers
			self.assertIn("kamra.realtime.notify", handlers)

	def test_blocking_and_releasing_send_the_change(self):
		from unittest.mock import patch
		from kamra.api import release_room_block
		with patch("frappe.publish_realtime") as sent:
			doc = self.block(self.rooms[0], self.bd, nowdate())
			release_room_block(doc.name)
		pings = [c.args[1] for c in sent.call_args_list
		         if c.args and c.args[0] == "kamra_changed"
		         and c.args[1]["doctype"] == "Room Block"]
		self.assertGreaterEqual(len(pings), 2)  # the block, then its release
		self.assertTrue(all(p["property"] == self.property for p in pings))

	def test_boards_say_whether_every_clean_is_inspected(self):
		from kamra.rooms import room_detail
		from kamra.turnover import ensure_default_profile
		self.assertFalse(rooms_board(self.property)["requires_inspection"])
		self.assertFalse(room_board(self.property)["requires_inspection"])
		profile = ensure_default_profile(self.property)
		frappe.db.set_value("Turnover Profile", profile, "requires_inspection", 1)
		frappe.clear_document_cache("Turnover Profile", profile)
		self.assertTrue(rooms_board(self.property)["requires_inspection"])
		self.assertTrue(room_board(self.property)["requires_inspection"])
		self.assertTrue(room_detail(self.rooms[0])["requires_inspection"])
