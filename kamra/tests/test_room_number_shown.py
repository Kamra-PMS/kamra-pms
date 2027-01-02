"""Staff read the number on the door, never the room's record ID.

A room's ID is "<property>-<number>" so that two hotels on one site can both
have a 101. What people read (search, reports, the activity log, a refusal)
says 101; the ID stays in the data for the code that needs it.
"""

from __future__ import annotations

import json
from unittest.mock import patch

import frappe

from kamra import (
	allocation,
	api,
	booking_requests,
	crs,
	custom_reports,
	folio,
	housekeeping,
	laundry,
	owners,
	pos,
	public_api,
	recreation,
	recreation_reports,
	tickets,
)
from kamra import rooms as rooms_api
from kamra.agents_api import activity_detail, activity_feed
from kamra.savings import log_action
from kamra.tests.audit_fixtures import (
	PROP_A,
	PROP_B,
	TODAY,
	AuditTestCase,
	charges,
	d,
	ensure_user,
	make_guest,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

LOG = "Agent Action Log"


class RoomNumberCase(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		make_property(PROP_A, business_date=TODAY)
		self.rt = make_room_type(PROP_A)
		self.room = make_room(PROP_A, self.rt, "101")
		self.other = make_room(PROP_A, self.rt, "102")
		self.assertEqual(self.room, f"{PROP_A}-101")  # the ID this module is about

	def note(self, action: str, name: str) -> str:
		found = frappe.get_all(LOG, filters={"action_type": action, "reference_name": name},
		                       order_by="creation desc, name desc", pluck="rationale", limit=1)
		self.assertTrue(found, f"no {action} row for {name}")
		return found[0]

	def assertNumber(self, text: str, number: str = "101"):
		self.assertIn(number, text)
		self.assertNotIn(f"{PROP_A}-{number}", text)

	def refused(self, fn, *args, **kwargs) -> str:
		with self.assertRaises(frappe.ValidationError) as caught:
			fn(*args, **kwargs)
		return str(caught.exception)


class TestLists(RoomNumberCase):
	"""The list screens ask for the number through the room link."""

	FIELDS = ("name", "room", "room.room_number as room__room_number")

	def listed(self, doctype: str, **kwargs) -> dict:
		return {r.name: r for r in frappe.get_list(
			doctype, fields=list(self.FIELDS), filters=[["property", "=", PROP_A]], **kwargs)}

	def test_a_list_has_the_number_and_keeps_rows_with_no_room(self):
		with_room = make_reservation(PROP_A, self.rt, d(1), d(2), room=self.room).name
		without = make_reservation(PROP_A, self.rt, d(1), d(2)).name
		got = self.listed("Reservation", order_by="check_in_date desc",
		                  or_filters=[["name", "like", "%"], ["guest_name", "like", "%UT%"],
		                              ["room", "like", "%UT%"]])
		self.assertEqual(got[with_room].room__room_number, "101")
		self.assertIn(without, got)
		self.assertIsNone(got[without].room__room_number)

	def test_staff_kept_to_one_hotel_see_the_number(self):
		res = make_reservation(PROP_A, self.rt, d(1), d(2), room=self.room).name
		task = frappe.get_doc({"doctype": "Housekeeping Task", "property": PROP_A, "room": self.room,
		                       "task_type": "Deep Clean", "status": "Pending"}).insert().name
		for role, doctype, name in (("Front Desk", "Reservation", res),
		                            ("Housekeeping", "Housekeeping Task", task)):
			with self.subTest(role=role):
				user = ensure_user(f"ut-roomno-{frappe.scrub(role)}@example.com", [role])
				frappe.permissions.add_user_permission("Property", PROP_A, user, ignore_permissions=True)
				frappe.set_user(user)  # nosemgrep: frappe-setuser -- test fixture
				try:
					self.assertEqual(self.listed(doctype)[name].room__room_number, "101")
				finally:
					frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture


class TestSearchAndApprovals(RoomNumberCase):
	def test_search_gives_the_number_beside_the_id(self):
		res = make_reservation(PROP_A, self.rt, d(1), d(2), room=self.room)
		waiting = make_reservation(PROP_A, self.rt, d(1), d(2))
		found = {r["name"]: r for r in api.find_reservations(PROP_A, limit=200)}
		self.assertEqual(found[res.name]["room_number"], "101")
		self.assertEqual(found[res.name]["room"], self.room)  # callers act on the ID
		self.assertIsNone(found[waiting.name]["room_number"])

	def test_an_allowance_request_gives_the_number(self):
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), status="Checked In", room=self.room)
		folio = frappe.db.get_value("Folio", {"reservation": res.name})
		frappe.get_doc({"doctype": "Allowance Request", "name": "UT-ROOMNO-AR", "property": PROP_A,
		                "folio": folio, "reservation": res.name, "amount": 50, "status": "Pending",
		                "reason": "UT", "requested_by": "Administrator",
		                "requested_on": frappe.utils.now()}).db_insert()
		row = next(r for r in api.allowance_requests(PROP_A)["requests"] if r["folio"] == folio)
		self.assertEqual(row["room_number"], "101")
		self.assertEqual(row["room"], self.room)


class TestReports(RoomNumberCase):
	def rows(self, name: str) -> list:
		return getattr(custom_reports, f"_fetch_{name}")(PROP_A, from_date=d(-5), to_date=d(5))

	def raw(self, doctype: str, **values) -> str:
		"""A row with just what a report reads, past the checks it has no use for."""
		doc = frappe.get_doc({"doctype": doctype, "property": PROP_A, "room": self.room, **values})
		doc.name = f"UT-ROOMNO-{frappe.scrub(doctype)}"
		doc.db_insert()
		frappe.db.set_value(doctype, doc.name, "creation", f"{TODAY} 10:00:00", update_modified=False)
		return doc.name

	def test_every_report_with_a_room_gives_the_number(self):
		names = {
			"arrivals": make_reservation(PROP_A, self.rt, d(1), d(2), room=self.room).name,
			"in_house": None, "departures": None, "no_shows_cancels": None, "early_departures": None,
			"hk_tasks": self.raw("Housekeeping Task", task_type="Deep Clean", status="Pending"),
			"pos_orders": self.raw("POS Order", status="Open"),
			"service_tickets": self.raw("Service Ticket", subject="UT", status="Open"),
			"laundry_orders": self.raw("Laundry Order", status="Requested"),
		}
		stay = make_reservation(PROP_A, self.rt, d(-3), d(-1), room=self.room).name
		names["in_house"] = stay
		frappe.db.set_value("Reservation", stay, {"status": "Checked In", "check_out_date": d(6)})
		self.check("in_house", stay)
		frappe.db.set_value("Reservation", stay, {"check_out_date": d(-1), "status": "Checked Out",
		                                          "actual_check_out": f"{d(-2)} 09:00:00"})
		names["departures"] = names["early_departures"] = stay
		names.pop("in_house")
		gone = make_reservation(PROP_A, self.rt, d(3), d(4), room=self.room).name
		frappe.db.set_value("Reservation", gone, "status", "Cancelled")
		names["no_shows_cancels"] = gone
		for report, name in names.items():
			with self.subTest(report=report):
				self.check(report, name)

	def check(self, report: str, name: str):
		row = next((r for r in self.rows(report) if r["name"] == name), None)
		self.assertIsNotNone(row, f"{report} lost the row")
		self.assertEqual(row["room"], "101")

	def test_the_lost_and_found_report_gives_the_number(self):
		found = self.raw("Lost And Found Item", found_in_room=self.room,
		                 item_description="Blue scarf", found_on=TODAY)
		row = next(r for r in self.rows("lost_found") if r["name"] == found)
		self.assertEqual(row["found_in_room"], "101")

	def test_a_stay_with_no_room_keeps_its_row(self):
		name = make_reservation(PROP_A, self.rt, d(1), d(2)).name
		row = next(r for r in self.rows("arrivals") if r["name"] == name)
		self.assertFalse(row["room"])


class TestRoomMoves(RoomNumberCase):
	def moved(self):
		res = make_reservation(PROP_A, self.rt, d(1), d(3), room=self.room)
		api.move_reservation(res.name, self.other, reason="Quieter side")
		return res

	def test_the_note_gives_both_numbers_and_the_reason(self):
		note = self.note("room_move", self.moved().name)
		self.assertTrue(note.startswith("101 → 102"), note)
		self.assertIn("Quieter side", note)
		self.assertNotIn(PROP_A, note)

	def test_both_rooms_keep_the_move_in_their_history(self):
		res = self.moved()
		for room, way, number in ((self.other, "in", "101"), (self.room, "out", "102")):
			moves = [m for m in rooms_api.room_history(room)["moves"] if m["reservation"] == res.name]
			self.assertEqual(len(moves), 1, room)
			self.assertEqual((moves[0]["direction"], moves[0]["other_room_number"]), (way, number))
			self.assertIn("Quieter side", moves[0]["note"])

	def test_a_renumbered_room_keeps_its_moves(self):
		res = self.moved()
		frappe.db.set_value("Room", self.other, "room_number", "999")
		moves = [m for m in rooms_api.room_history(self.room)["moves"] if m["reservation"] == res.name]
		self.assertEqual(moves[0]["other_room_number"], "999")

	def test_a_move_written_before_this_still_shows(self):
		res = make_reservation(PROP_A, self.rt, d(1), d(3), room=self.other)
		log_action("room_move", "Reservation", res.name, PROP_A,
		           rationale=f"{self.room} → {self.other} · Old style")
		moves = [m for m in rooms_api.room_history(self.room)["moves"] if m["reservation"] == res.name]
		self.assertEqual((moves[0]["direction"], moves[0]["other_room_number"]), ("out", "102"))
		self.assertEqual(moves[0]["note"], "Old style")

	def test_a_first_room_is_not_a_move_out_of_anywhere(self):
		res = make_reservation(PROP_A, self.rt, d(1), d(3))
		api.move_reservation(res.name, self.room)
		self.assertNotIn(PROP_A, self.note("room_move", res.name))
		moves = [m for m in rooms_api.room_history(self.room)["moves"] if m["reservation"] == res.name]
		self.assertEqual(moves[0]["direction"], "in")
		self.assertIsNone(moves[0]["other_room_number"])

	def test_the_opened_log_entry_gives_numbers_too(self):
		name = frappe.get_all(LOG, filters={"action_type": "room_move",
		                                    "reference_name": self.moved().name}, pluck="name")[0]
		shown = json.dumps(activity_detail(name), default=str, ensure_ascii=False)
		self.assertIn('"room": "102"', shown)
		self.assertNotIn(f"{PROP_A}-10", shown)


class TestLogNotes(RoomNumberCase):
	def test_room_block(self):
		name = api.create_room_block(PROP_A, self.room, d(1), d(2))["name"]
		self.assertNumber(self.note("room_block", name))
		api.release_room_block(name)
		self.assertNumber(self.note("room_unblock", name))

	def test_housekeeping_task(self):
		hk = ensure_user("ut-roomno-hk@example.com", ["Housekeeping"])
		task = frappe.get_doc({"doctype": "Housekeeping Task", "property": PROP_A, "room": self.room,
		                       "task_type": "Deep Clean", "status": "Pending"}).insert().name
		api.hk_assign_task(task, hk)
		self.assertNumber(self.note("hk_assign", task))
		api.hk_reject_task(task, "Off shift")
		self.assertNumber(self.note("hk_reject", task))
		api.hk_assign_task(task, hk)
		api._hk_unassign_task(task)
		self.assertNumber(self.note("hk_unassign", task))
		api.hk_update_task(task, "In Progress")
		api.hk_update_task(task, "Done")
		self.assertNumber(self.note("housekeeping_done", task))

	def test_failed_inspection(self):
		task = frappe.get_doc({"doctype": "Housekeeping Task", "property": PROP_A, "room": self.room,
		                       "task_type": "Inspection", "status": "Pending"}).insert().name
		housekeeping.hk_fail_inspection(task, "Dust on the shelf")
		self.assertNumber(self.note("hk_inspection_failed", task))

	def test_lost_item_and_minibar(self):
		item = api.hk_log_item(PROP_A, "Blue scarf", room=self.room)["name"]
		self.assertNumber(self.note("lost_found_logged", item))
		make_reservation(PROP_A, self.rt, TODAY, d(2), status="Checked In", room=self.room)
		folio = api.hk_post_consumable(self.room, "Minibar", "Cola", 50)["folio"]
		self.assertNumber(self.note("hk_charge", folio))

	def test_waitlist_and_allocation(self):
		res = make_reservation(PROP_A, self.rt, d(1), d(2), status="Waitlist")
		api.promote_waitlist(res.name)
		self.assertNotIn(PROP_A, self.note("waitlist_promote", res.name))
		later = make_reservation(PROP_A, self.rt, d(5), d(6))
		out = allocation.apply_allocation(PROP_A, [{"reservation": later.name, "room": self.room}])
		self.assertTrue(out["executed"], out)
		self.assertNumber(self.note("allocate_room", later.name))

	def test_laundry(self):
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), status="Checked In", room=self.room)
		laundry.save_laundry_rate(PROP_A, "Shirt", "Dry Clean", 20)
		with patch.object(public_api, "_res_by_token", return_value=res), patch.object(frappe.db, "commit"):
			order = public_api.request_guest_laundry("ut")["order"]
		self.assertNumber(self.note("guest_laundry_request", order))
		laundry.collect_laundry(PROP_A, order=order, items=[
			{"item_name": "Shirt", "service_type": "Dry Clean", "qty": 1}])
		for status in ("In Process", "Ready"):
			laundry.laundry_status(order, status)
		laundry.return_items(order, {r.name: 1 for r in frappe.get_doc("Laundry Order", order).items})
		self.assertTrue(laundry.deliver_laundry(order)["posted_to_folio"])
		self.assertNumber(self.note("laundry_bill", order))

	def test_an_owners_hold_and_booking(self):
		with patch.object(owners, "_managed_rooms", return_value=[self.room]):
			name = owners.block_unit(PROP_A, self.room, d(1), d(2))["name"]
			self.assertNumber(self.note("room_block", name))
			booked = owners.book_unit(PROP_A, self.room, d(5), d(6), "UT Friend")["reservation"]
		self.assertNumber(self.note("owner_booking", booked))


class TestRefusals(RoomNumberCase):
	def test_a_room_already_booked(self):
		make_reservation(PROP_A, self.rt, d(1), d(3), room=self.room)
		said = self.refused(make_reservation, PROP_A, self.rt, d(2), d(4), room=self.room)
		self.assertIn("already booked", said)
		self.assertNumber(said)

	def test_a_room_of_another_type(self):
		deluxe = make_room_type(PROP_A, "DLX")
		said = self.refused(make_reservation, PROP_A, deluxe, d(1), d(2), room=self.room)
		self.assertNumber(said)

	def test_a_walk_in_to_a_room_of_another_type(self):
		deluxe = make_room_type(PROP_A, "DLX")
		said = self.refused(api.walk_in, PROP_A, deluxe, self.room,
		                    str(frappe.utils.add_days(frappe.utils.nowdate(), 1)), "UT Walker")
		self.assertNumber(said)

	def test_another_hotels_room(self):
		make_property(PROP_B, business_date=TODAY)
		theirs = make_room(PROP_B, make_room_type(PROP_B), "777")
		res = make_reservation(PROP_A, self.rt, d(1), d(2), room=self.room)
		for what, fn, args in (
			("move", api.move_reservation, (res.name, theirs)),
			("block", api.create_room_block, (PROP_A, theirs, d(1), d(2))),
			("ticket", api.create_ticket, (PROP_A, "Lamp", "Maintenance", "Medium", theirs)),
		):
			with self.subTest(what=what):
				said = self.refused(fn, *args)
				self.assertIn("Room 777", said)
				self.assertNotIn(f"{PROP_B}-777", said)

	def test_a_status_changed_by_someone_else_meanwhile(self):
		frappe.db.set_value("Room", self.room, "housekeeping_status", "Dirty")
		said = self.refused(api.set_housekeeping_status, self.room, "Clean", expected="Inspected")
		self.assertNumber(said)

	def test_no_open_task_to_assign(self):
		out = api.hk_bulk_update([self.room], "assign", user=ensure_user(
			"ut-roomno-hk@example.com", ["Housekeeping"]))
		self.assertNumber(out["failed"][0]["error"])


class TestEveryRoomName(RoomNumberCase):
	"""The number is the one on the door, never a piece cut out of the ID:
	"A-104" is not "104" (the same hotel may have both), and a renumbered room
	keeps its old ID."""

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger", "kamra.recreation")
		make_room(PROP_A, self.rt, "104")
		self.dash = make_room(PROP_A, self.rt, "A-104")
		self.new = make_room(PROP_A, self.rt, "303")
		frappe.db.set_value("Room", self.new, "room_number", "303B")
		self.stays = {number: make_reservation(PROP_A, self.rt, TODAY, d(2), status="Checked In", room=room)
		              for number, room in (("A-104", self.dash), ("303B", self.new))}

	def outlet(self) -> tuple:
		outlet = frappe.get_doc({"doctype": "POS Outlet", "property": PROP_A, "outlet_name": "UT Roomno Cafe",
		                         "outlet_type": "Restaurant", "gst_rate": 5}).insert().name
		dish = frappe.get_doc({"doctype": "Menu Item", "property": PROP_A, "outlet": outlet,
		                       "item_name": "UT Soup", "category": "Food", "price": 300, "available": 1,
		                       "prep_station": "Kitchen"}).insert().name
		return outlet, dish

	def test_front_desk_lists(self):
		snap = {r.name: r for r in api.front_desk_snapshot(PROP_A, TODAY)["in_house"]}
		brief = {r.name: r for r in api.position_briefing(PROP_A, d(2))["departures"]}
		for number, res in self.stays.items():
			self.assertEqual(snap[res.name].room_number, number)
			self.assertEqual(snap[res.name].room, res.room)
			self.assertEqual(brief[res.name].room_no, number)

	def test_a_guests_history(self):
		for number, res in self.stays.items():
			frappe.db.set_value("Reservation", res.name, "actual_check_in", f"{TODAY} 14:00:00")
			seen = api.guest_journey(res.guest)
			mine = next(r for r in seen["reservations"] if r.name == res.name)
			self.assertEqual(mine.room_number, number)
			self.assertIn(f"Checked in · Room {number}", [e["title"] for e in seen["timeline"]
			                                              if e.get("reference") == res.name])

	def test_the_bill_and_the_registration_card(self):
		for number, res in self.stays.items():
			folio.post_room_night(res, TODAY)
			self.assertTrue(charges(res.name, "Room")[0].description.startswith(f"Room {number} · "))
			bill = api.folio_invoice(frappe.db.get_value("Folio", {"reservation": res.name}))
			self.assertEqual(bill["stay"]["room_number"], number)
			self.assertEqual(api.registration_card(res.name)["reservation"]["room"], number)

	def test_a_log_row_about_a_room(self):
		for number, room in (("A-104", self.dash), ("303B", self.new)):
			api.set_housekeeping_status(room, "Dirty")
			row = next(r for r in activity_feed(PROP_A) if r.reference_name == room)
			self.assertEqual((row.reference_doctype, row.booking_room), ("Room", number))

	def test_a_new_booking_says_its_room(self):
		for number, res in self.stays.items():
			self.assertEqual(api._booking_result(res)["room_number"], number)
		self.assertIsNone(api._booking_result(make_reservation(PROP_A, self.rt, d(3), d(4)))["room_number"])

	def test_an_accepted_request(self):
		ahead = frappe.utils.add_days(frappe.utils.nowdate(), 30)
		res = make_reservation(PROP_A, self.rt, ahead, frappe.utils.add_days(ahead, 1))
		frappe.db.set_value("Reservation", res.name, "status", "Pending Approval")
		with patch.object(booking_requests, "_load_request",
		                  return_value=frappe.get_doc("Reservation", res.name)):
			booking_requests.accept_booking_request(res.name, self.dash)
		self.assertTrue(self.note("booking_request_accepted", res.name).endswith("room A-104"))

	def test_restaurant_bills(self):
		outlet, dish = self.outlet()
		for number, res in self.stays.items():
			order = pos.create_order(outlet, [{"menu_item": dish, "qty": 1}], property=PROP_A, room=res.room,
			                         reservation=res.name, order_type="Room Service")["order"]
			pos.fire_kot(order)
			of = lambda rows, order=order: next(r for r in rows if r["name"] == order)  # noqa: E731
			label = f"Room {number}"
			self.assertEqual(of(pos.open_orders(outlet))["room_no"], number)
			self.assertEqual(of(pos.open_orders(outlet))["label"], label)
			self.assertEqual(of(pos.kitchen_queue(PROP_A, outlet))["room_no"], number)
			listed = of(pos.orders_list(outlet)["rows"])
			self.assertEqual((listed["room_no"], listed["label"]), (number, label))
			self.assertEqual(pos.order_detail(order)["room_no"], number)
			self.assertEqual(pos.bill_data(order)["room_no"], number)
			self.assertIn(f",{number},", pos.orders_export(outlet)["csv"])
			who = frappe.db.get_value("Guest", res.guest, "full_name")
			found = next(g for g in pos.find_customer(outlet, who) if g["guest"] == res.guest)
			self.assertEqual(found["in_house_room"], number)

	def test_housekeeping(self):
		for number, res in self.stays.items():
			task = frappe.get_doc({"doctype": "Housekeeping Task", "property": PROP_A, "room": res.room,
			                       "task_type": "Checkout Clean", "status": "Pending"}).insert()
			queue = api.hk_queue(PROP_A)["tasks"]
			self.assertEqual(next(t for t in queue if t.name == task.name).room_number, number)
			with patch.object(housekeeping, "_notify_role") as sent:
				housekeeping._escalate(task, 1, 30)
				with patch.object(housekeeping.frappe.db, "exists", return_value=True):
					housekeeping.notify_room_ready(task)
			self.assertIn(f" in room {number} (", sent.call_args_list[0].args[2])
			self.assertEqual(sent.call_args_list[1].args[2], f"Room {number} is ready for today's arrival.")

	def test_laundry(self):
		laundry.save_laundry_rate(PROP_A, "Shirt", "Dry Clean", 20)
		for number, res in self.stays.items():
			order = laundry.collect_laundry(PROP_A, room=res.room, items=[
				{"item_name": "Shirt", "service_type": "Dry Clean", "qty": 1}])["order"]
			board = laundry.laundry_board(PROP_A)
			rows = [r for part in board.values() if isinstance(part, list) for r in part]
			self.assertEqual(next(r for r in rows if r.name == order).room_no, number)
			with patch.object(public_api, "_res_by_token", return_value=res):
				self.assertEqual(public_api.laundry_info("ut")["room_no"], number)

	def test_guest_requests(self):
		for number, res in self.stays.items():
			ticket = api.create_ticket(PROP_A, f"Lamp {number}", "Maintenance", room=res.room)["ticket"]
			listed = next(r for r in tickets.tickets_search(PROP_A)["tickets"] if r.name == ticket)
			self.assertEqual(listed.room_number, number)
			self.assertEqual(tickets.ticket_detail(ticket)["room_number"], number)
		both = api.create_ticket(PROP_A, "No water", "Maintenance", rooms=[self.dash, self.new])
		one = both.get("ticket") or both["tickets"][0]
		numbers = {r["room_number"] for r in tickets.ticket_detail(one)["linked"]}
		self.assertTrue(numbers and numbers <= {"A-104", "303B"}, numbers)

	def test_the_pool_and_gym_desk(self):
		gym = frappe.get_doc({"doctype": "Recreation Facility", "property": PROP_A, "facility_name": "UT Roomno Gym",
		                      "category": "Gym", "capacity": 9, "access": "Both", "price": 200,
		                      "status": "Open"}).insert().name
		now = frappe.utils.nowdate()
		for number, res in self.stays.items():
			hit = next(r for r in recreation.find(PROP_A, res.name) if r.get("reservation") == res.name)
			self.assertEqual(hit["detail"], number)
			self.assertEqual(recreation.verify(gym, reservation=res.name)["room_number"], number)
			recreation.check_in(gym, reservation=res.name, complimentary=1)
			free = recreation_reports.get_report(PROP_A, "complimentary",
			                                     frappe.utils.add_days(now, -1),
			                                     frappe.utils.add_days(now, 1))["rows"]
			self.assertEqual(next(r for r in free if r["reservation"] == res.name)["room"], number)

	def test_a_trip_over_two_hotels(self):
		trip = crs.create_itinerary([{"property": PROP_A, "room_type": self.rt, "check_in_date": d(10),
		                              "check_out_date": d(12)}], guest_name="UT Trip", phone="+15550004177")
		leg = trip["legs"][0]["reservation"]
		for number, res in self.stays.items():
			frappe.db.set_value("Reservation", leg, "room", res.room)
			got = crs.get_itinerary(trip["name"])["legs"][0]
			self.assertEqual((got["room_number"], got["room"]), (number, res.room))

	def test_searching_by_the_number_on_the_door(self):
		outlet, dish = self.outlet()
		for number, res in self.stays.items():
			order = pos.create_order(outlet, [{"menu_item": dish, "qty": 1}], property=PROP_A, room=res.room,
			                         reservation=res.name, order_type="Room Service")["order"]
			ticket = api.create_ticket(PROP_A, "Lamp", "Maintenance", room=res.room)["ticket"]
			self.assertEqual([r["name"] for r in api.find_reservations(PROP_A, query=number)], [res.name])
			self.assertEqual([r["name"] for r in api.find_reservations(PROP_A, query=res.room)], [res.name])
			self.assertEqual([r["name"] for r in tickets.tickets_search(PROP_A, q=number)["tickets"]], [ticket])
			self.assertEqual([r["name"] for r in pos.orders_list(outlet, q=number)["rows"]], [order])
			self.assertEqual(pos.orders_export(outlet, q=number)["rows"], 1)
			self.assertEqual([r.get("reservation") for r in recreation.find(PROP_A, number)], [res.name])
			self.assertIn(res.name, [r.name for r in frappe.get_list(
				"Reservation", fields=["name"], filters=[["property", "=", PROP_A]],
				or_filters=[["name", "like", f"%{number}%"], ["room.room_number", "like", f"%{number}%"]],
				order_by="creation desc")])
