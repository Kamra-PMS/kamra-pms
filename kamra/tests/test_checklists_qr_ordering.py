"""Cleaning checklists per room type, and guest QR ordering (Stayflexi parity).

- A clean shows its room type's checklist (else the property's list for
  every room type); the phone app can't finish it until every step is
  ticked. An inspection shows what the attendant ticked.
- A guest QR order lands in the POS as an unsent bill (Placed, source QR)
  priced from the menu; staff accept it, which is the normal KOT send. Room
  orders need a checked-in stay proved by room + last name or the stay link.
"""

from __future__ import annotations

import frappe

from kamra import api, guest_ordering, housekeeping
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	make_guest,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)


def _checklist(room_type, task_type, items):
	return frappe.get_doc({
		"doctype": "Cleaning Checklist", "property": PROP_A, "room_type": room_type,
		"task_type": task_type, "items": items}).insert(ignore_permissions=True)


class CleaningChecklistTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		make_property(PROP_A, business_date=TODAY)
		frappe.db.delete("Cleaning Checklist", {"property": PROP_A})
		self.std = make_room_type(PROP_A, "STD")
		self.dlx = make_room_type(PROP_A, "DLX")
		self.room = make_room(PROP_A, self.std, "UT-CL1")
		self.suite = make_room(PROP_A, self.dlx, "UT-CL2")
		_checklist(None, "Checkout Clean", "Strip beds\nMake beds\n\nMake beds\nRestock minibar")
		_checklist(self.dlx, "Checkout Clean", "Strip beds\nPolish jacuzzi")

	def task(self, room, task_type="Checkout Clean"):
		return frappe.get_doc({
			"doctype": "Housekeeping Task", "property": PROP_A, "room": room,
			"task_type": task_type, "status": "In Progress",
		}).insert(ignore_permissions=True)

	def test_room_type_list_wins_and_blank_lines_and_repeats_drop(self):
		self.assertEqual(housekeeping.checklist_for(PROP_A, self.room, "Checkout Clean"),
		                 ["Strip beds", "Make beds", "Restock minibar"])
		self.assertEqual(housekeeping.checklist_for(PROP_A, self.suite, "Checkout Clean"),
		                 ["Strip beds", "Polish jacuzzi"])
		self.assertEqual(housekeeping.checklist_for(PROP_A, self.room, "Stayover Clean"), [])
		self.assertEqual(housekeeping.checklist_for(PROP_A, self.room, "Inspection"), [])

	def test_a_second_list_for_the_same_room_type_and_clean_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			_checklist(self.dlx, "Checkout Clean", "Anything")

	def test_done_waits_for_every_step(self):
		t = self.task(self.suite)
		with self.assertRaisesRegex(frappe.ValidationError, "Polish jacuzzi"):
			api.hk_update_task(t.name, "Done")
		with self.assertRaises(frappe.ValidationError):
			housekeeping.hk_tick_checklist(t.name, "Not a step")
		housekeeping.hk_tick_checklist(t.name, "Strip beds")
		housekeeping.hk_tick_checklist(t.name, "Polish jacuzzi")
		housekeeping.hk_tick_checklist(t.name, "Polish jacuzzi", done=0)
		with self.assertRaises(frappe.ValidationError):
			api.hk_update_task(t.name, "Done")
		out = housekeeping.hk_tick_checklist(t.name, "Polish jacuzzi")
		self.assertTrue(all(c["done"] for c in out["checklist"]))
		api.hk_update_task(t.name, "Done")
		self.assertEqual(frappe.db.get_value("Room", self.suite, "housekeeping_status"), "Clean")

	def test_queue_shows_the_checklist_and_an_inspection_shows_the_ticks(self):
		clean = self.task(self.suite)
		housekeeping.hk_tick_checklist(clean.name, "Strip beds")
		insp = self.task(self.suite, "Inspection")
		insp.db_set("clean_task", clean.name)
		tasks = {t["name"]: t for t in api.hk_queue(PROP_A)["tasks"]}
		self.assertEqual(tasks[clean.name]["checklist"],
		                 [{"step": "Strip beds", "done": True},
		                  {"step": "Polish jacuzzi", "done": False}])
		self.assertEqual(tasks[insp.name]["checklist"], tasks[clean.name]["checklist"])
		self.assertNotIn("checklist_done", tasks[clean.name])
		# a clean with no list for its kind finishes as before
		stay = self.task(self.room, "Stayover Clean")
		api.hk_update_task(stay.name, "Done")


class GuestQrOrderingTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		make_property(PROP_A, business_date=TODAY)
		self.outlet = self.make_outlet("UT QR Cafe", "T1\nT2")
		self.other = self.make_outlet("UT QR Bar", "")
		self.dosa = self.make_item(self.outlet, "UT QR Dosa", 200)
		self.beer = self.make_item(self.other, "UT QR Beer", 300)
		self.code = guest_ordering.set_guest_ordering(self.outlet)["url"].rsplit("/", 1)[-1]
		rt = make_room_type(PROP_A, "STD")
		self.room = make_room(PROP_A, rt, "UT-QR1")
		self.stay = make_reservation(
			PROP_A, rt, d(-1), d(2), status="Checked In", room=self.room,
			guest=make_guest("Asha", last_name="Rao"))

	def make_outlet(self, name, tables):
		existing = frappe.db.get_value("POS Outlet", {"property": PROP_A, "outlet_name": name})
		if existing:
			frappe.db.set_value("POS Outlet", existing, {"tables": tables, "guest_order_code": None})
			return existing
		return frappe.get_doc({
			"doctype": "POS Outlet", "property": PROP_A, "outlet_name": name,
			"outlet_type": "Restaurant", "gst_rate": 5, "tables": tables,
		}).insert(ignore_permissions=True).name

	def make_item(self, outlet, name, price):
		return frappe.get_doc({
			"doctype": "Menu Item", "property": PROP_A, "outlet": outlet,
			"item_name": name, "category": "Food", "price": price, "available": 1,
		}).insert(ignore_permissions=True).name

	def as_guest(self, fn, *args, **kw):
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- the public caller under test
		try:
			return fn(*args, **kw)
		finally:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture

	def place(self, **kw):
		return self.as_guest(guest_ordering.place_guest_order, self.code,
		                     [{"menu_item": self.dosa, "qty": 2, "rate": 1}], **kw)

	def test_menu_needs_the_live_code(self):
		menu = self.as_guest(guest_ordering.guest_menu, self.code)
		self.assertEqual(menu["tables"], ["T1", "T2"])
		names = [i["item_name"] for c in menu["categories"] for i in c["items"]]
		self.assertEqual(names, ["UT QR Dosa"])
		with self.assertRaises(frappe.ValidationError):
			self.as_guest(guest_ordering.guest_menu, self.outlet)
		guest_ordering.set_guest_ordering(self.outlet, enable=0)
		with self.assertRaises(frappe.ValidationError):
			self.as_guest(guest_ordering.guest_menu, self.code)

	def test_table_order_waits_unsent_and_is_priced_from_the_menu(self):
		out = self.place(table="T2", notes="No onion")
		o = frappe.get_doc("POS Order", out["order"])
		self.assertEqual((o.status, o.source, o.kot_fired, o.table_no, o.order_type),
		                 ("Placed", "QR", 0, "T2", "Dine In"))
		self.assertFalse(o.captain)
		self.assertEqual(o.items[0].rate, 200)
		self.assertEqual(o.items[0].kot_status, "New")
		with self.assertRaises(frappe.ValidationError):
			self.place(table="T9")
		with self.assertRaises(frappe.ValidationError):
			self.as_guest(guest_ordering.place_guest_order, self.code,
			              [{"menu_item": self.beer, "qty": 1}], table="T1")

	def test_room_order_needs_a_checked_in_stay(self):
		with self.assertRaises(frappe.ValidationError):
			self.place(room_number="UT-QR1", last_name="Smith")
		with self.assertRaises(frappe.ValidationError):
			self.place(room_number="UT-QR1")
		out = self.place(room_number="UT-QR1", last_name=" rao ")
		o = frappe.get_doc("POS Order", out["order"])
		self.assertEqual((o.room, o.reservation, o.order_type), (self.room, self.stay.name, "Room Service"))
		token = "ut-qr-token-0123456789abcdef"
		frappe.db.set_value("Reservation", self.stay.name, "precheckin_token", token)
		self.assertEqual(self.place(token=token)["ok"], True)
		links = self.as_guest(guest_ordering.guest_order_outlets, token)
		self.assertEqual([x["outlet_name"] for x in links], ["UT QR Cafe"])
		frappe.db.set_value("Reservation", self.stay.name, "status", "Checked Out")
		with self.assertRaises(frappe.ValidationError):
			self.place(token=token)

	def test_room_charge_by_name_is_flagged_not_verified(self):
		by_name = self.place(room_number="UT-QR1", last_name="Rao")["order"]
		self.assertEqual(frappe.db.get_value("POS Order", by_name, "room_unverified"), 1)
		from kamra.pos import order_detail
		self.assertEqual(order_detail(by_name)["room_unverified"], 1)
		token = "ut-qr-token-verified-0123456789"
		frappe.db.set_value("Reservation", self.stay.name, "precheckin_token", token)
		by_link = self.place(token=token)["order"]
		self.assertEqual(frappe.db.get_value("POS Order", by_link, "room_unverified"), 0)
		self.assertEqual(frappe.db.get_value("POS Order", self.place(table="T1")["order"],
		                                     "room_unverified"), 0)

	def test_unverified_room_order_posts_only_once_staff_confirm_it(self):
		from unittest.mock import patch

		from kamra import pos
		order = self.place(room_number="UT-QR1", last_name="Rao")["order"]
		guest_ordering.accept_guest_order(order)
		with self.assertRaises(frappe.ValidationError):
			pos.deliver_order(order)
		self.assertFalse(frappe.db.get_value("POS Order", order, "posted_to_folio"))
		# an agent can't say it called the room
		with self.assertRaises(frappe.PermissionError):
			pos.deliver_order(order, room_confirmed=1)
		with patch("kamra.authz.is_agent_identity", return_value=False):
			out = pos.deliver_order(order, room_confirmed=1)
		self.assertTrue(out["posted_to_folio"])
		self.assertEqual(frappe.db.get_value("POS Order", order, "room_unverified"), 0)
		for action in ("guest_qr_order", "pos_room_order_confirmed"):
			note = frappe.db.get_value("Agent Action Log", {
				"action_type": action, "reference_name": order}, "rationale")
			self.assertIn("UT-QR1", note)
			self.assertNotIn(self.room, note)  # the number, not "<property>-UT-QR1"

	def test_outlet_can_refuse_room_charges_without_the_stay_link(self):
		frappe.db.set_value("POS Outlet", self.outlet, "qr_room_needs_stay_link", 1)
		self.assertEqual(self.as_guest(guest_ordering.guest_menu, self.code)["room_needs_stay_link"], 1)
		with self.assertRaises(frappe.ValidationError):
			self.place(room_number="UT-QR1", last_name="Rao")
		token = "ut-qr-token-linkonly-0123456789"
		frappe.db.set_value("Reservation", self.stay.name, "precheckin_token", token)
		o = self.place(token=token)["order"]
		self.assertEqual(frappe.db.get_value("POS Order", o, "room_unverified"), 0)
		# tables are not affected
		self.assertTrue(self.place(table="T1")["ok"])

	def test_staff_accept_sends_the_kot_once(self):
		order = self.place(table="T1")["order"]
		kot = guest_ordering.accept_guest_order(order)
		self.assertTrue(kot["kot_no"])
		self.assertEqual([i["item_name"] for i in kot["fired_items"]], ["UT QR Dosa"])
		o = frappe.get_doc("POS Order", order)
		self.assertEqual((o.status, o.kot_fired, o.captain), ("Preparing", 1, "Administrator"))
		with self.assertRaises(frappe.ValidationError):
			guest_ordering.accept_guest_order(order)
