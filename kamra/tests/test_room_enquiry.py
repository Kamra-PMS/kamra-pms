"""Room enquiries keep a guest's details without holding the room: New booking
is warned when it would take the room, and whatever books it marks the
enquiry Room given away."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra import enquiries
from kamra.siu.availability import free_to_sell


class RoomEnquiryTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		self.property = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST ENQ " + frappe.generate_hash(length=8)}).insert(
			ignore_permissions=True).name
		self.rt = frappe.get_doc({"doctype": "Room Type", "property": self.property,
			"room_type_code": "STD", "room_type_name": "Standard", "base_price": 1000,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		self.rooms = [frappe.get_doc({"doctype": "Room", "property": self.property,
			"room_type": self.rt, "room_number": n}).insert(ignore_permissions=True).name
			for n in ("101", "102")]
		self.ci, self.co = add_days(nowdate(), 5), add_days(nowdate(), 7)

	def enquiry(self, room=None, **kw):
		args = dict(property=self.property, guest_name="Ravi Kumar", phone="+919800000001",
		            room_type=self.rt, check_in_date=self.ci, check_out_date=self.co, room=room)
		args.update(kw)
		return enquiries.save_enquiry(**args)["enquiry"]

	def book(self, room, check_in=None, check_out=None, status="Confirmed"):
		guest = frappe.get_doc({"doctype": "Guest", "first_name": "Walk",
			"full_name": "Walk In"}).insert(ignore_permissions=True).name
		res = frappe.get_doc({"doctype": "Reservation", "property": self.property,
			"guest": guest, "room": room, "room_type": self.rt,
			"check_in_date": check_in or self.ci, "check_out_date": check_out or self.co,
			"adults": 1, "status": status})
		res.flags.ignore_validate = True
		res.insert(ignore_permissions=True)
		return res.name

	def status(self, name):
		return frappe.db.get_value("Room Enquiry", name, ["status", "given_away_to", "booked_as"],
		                           as_dict=True)

	def clashes(self, room=None, exclude=None):
		return enquiries.enquiry_clashes(self.property, self.rt, self.ci, self.co,
		                                 room=room, exclude=exclude)["clashes"]

	# --- saving -------------------------------------------------------------

	def test_an_enquiry_keeps_the_guest_and_holds_no_room(self):
		before = free_to_sell(self.property, self.rt, self.ci, self.co)
		name = self.enquiry(room=self.rooms[0])
		doc = frappe.get_doc("Room Enquiry", name)
		self.assertEqual((doc.status, doc.guest_name, doc.phone, doc.room),
		                 ("Open", "Ravi Kumar", "+919800000001", self.rooms[0]))
		self.assertEqual(free_to_sell(self.property, self.rt, self.ci, self.co), before)

	def test_an_enquiry_needs_a_way_to_call_back_and_sane_dates(self):
		with self.assertRaises(frappe.ValidationError):
			self.enquiry(phone=None)
		with self.assertRaises(frappe.ValidationError):
			self.enquiry(check_out_date=self.ci)
		with self.assertRaises(frappe.ValidationError):
			self.enquiry(check_in_date=add_days(nowdate(), -2), check_out_date=nowdate())
		self.assertTrue(self.enquiry(phone=None, email="ravi@example.com"))

	def test_a_room_of_another_type_or_hotel_is_refused(self):
		other = frappe.get_doc({"doctype": "Room Type", "property": self.property,
			"room_type_code": "DLX", "room_type_name": "Deluxe", "base_price": 2000,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		with self.assertRaises(frappe.ValidationError):
			self.enquiry(room_type=other, room=self.rooms[0])

	def test_housekeeping_cannot_take_enquiries(self):
		user = "enq.hk@test.local"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "Hk",
				"send_welcome_email": 0, "roles": [{"role": "Housekeeping"}]}).insert(
				ignore_permissions=True)
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- the role under test
		try:
			with self.assertRaises(frappe.PermissionError):
				self.enquiry()
		finally:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- back to the fixture user

	# --- the warning before booking -----------------------------------------

	def test_booking_the_enquired_room_is_warned(self):
		name = self.enquiry(room=self.rooms[0])
		clash = self.clashes(room=self.rooms[0])
		self.assertEqual([(c["name"], c["reason"], c["room_number"]) for c in clash],
		                 [(name, "room", "101")])
		self.assertEqual(self.clashes(room=self.rooms[1]), [])  # another room is free to sell
		self.assertEqual(self.clashes(room=self.rooms[0], exclude=name), [])

	def test_a_type_enquiry_warns_only_when_its_rooms_run_short(self):
		name = self.enquiry()
		self.assertEqual(self.clashes(), [])  # 2 rooms free, 1 enquiry waiting
		self.book(self.rooms[1])
		self.assertEqual([c["name"] for c in self.clashes()], [name])  # the last room

	def test_no_room_picked_counts_room_enquiries_too(self):
		self.enquiry(room=self.rooms[0])
		self.enquiry(room=self.rooms[1], guest_name="Asha")
		self.assertEqual(len(self.clashes()), 2)  # Kamra may give either room

	def test_other_dates_do_not_clash(self):
		self.enquiry(room=self.rooms[0])
		out = enquiries.enquiry_clashes(self.property, self.rt, self.co,
		                                add_days(self.co, 2), room=self.rooms[0])
		self.assertEqual(out["clashes"], [])

	# --- whatever books it gives the room away --------------------------------

	def test_booking_the_room_marks_the_enquiry_given_away(self):
		name = self.enquiry(room=self.rooms[0])
		other = self.enquiry(room=self.rooms[1], guest_name="Asha")
		res = self.book(self.rooms[0])
		self.assertEqual((self.status(name).status, self.status(name).given_away_to),
		                 ("Room given away", res))
		self.assertEqual(self.status(other).status, "Open")

	def test_a_type_enquiry_is_given_away_when_the_type_sells_out(self):
		name = self.enquiry()
		self.book(self.rooms[0])
		self.assertEqual(self.status(name).status, "Open")
		res = self.book(self.rooms[1])
		self.assertEqual((self.status(name).status, self.status(name).given_away_to),
		                 ("Room given away", res))

	def test_booking_the_enquiry_itself_marks_it_booked(self):
		name = self.enquiry(room=self.rooms[0])
		res = self.book(self.rooms[0])  # the hook gives it away to this booking first
		enquiries.mark_enquiry_booked(name, res)
		self.assertEqual((self.status(name).status, self.status(name).booked_as), ("Booked", res))

	def test_a_hold_from_an_enquiry_closes_it_and_a_lapsed_hold_opens_it_again(self):
		from kamra import api
		from kamra.reservation_state import expire_holds
		for end in ("release", "expire", "confirm"):
			name = self.enquiry(room=self.rooms[0], guest_name=f"Ravi {end}")
			res = self.book(self.rooms[0], status="Held")
			enquiries.mark_enquiry_booked(name, res)
			self.assertEqual((self.status(name).status, self.status(name).booked_as), ("Booked", res))
			if end == "release":
				api.cancel_reservation(res, reason="Other", note="Guest did not confirm")
			elif end == "expire":
				frappe.db.set_value("Reservation", res, "hold_expires_on", add_days(nowdate(), -1))
				expire_holds()
			else:
				api._confirm_status(frappe.get_doc("Reservation", res))
			self.assertEqual(self.status(name).status, "Booked" if end == "confirm" else "Open", end)
			if end != "confirm":
				enquiries.drop_enquiry(name)

	def test_a_room_given_to_someone_else_cannot_be_marked_booked(self):
		name = self.enquiry(room=self.rooms[0])
		self.book(self.rooms[0])
		mine = self.book(self.rooms[1])
		with self.assertRaises(frappe.ValidationError):
			enquiries.mark_enquiry_booked(name, mine)

	# --- closing ----------------------------------------------------------------

	def test_drop_and_expire(self):
		dropped = self.enquiry()
		enquiries.drop_enquiry(dropped, reason="Booked elsewhere")
		self.assertEqual(self.status(dropped).status, "Dropped")
		with self.assertRaises(frappe.ValidationError):
			enquiries.drop_enquiry(dropped)
		old = self.enquiry(guest_name="Old")
		frappe.db.set_value("Room Enquiry", old, {"check_in_date": add_days(nowdate(), -3),
		                                         "check_out_date": add_days(nowdate(), -1)})
		enquiries.expire_past_enquiries()
		self.assertEqual(self.status(old).status, "Expired")

	def test_the_list_says_who_got_the_room(self):
		name = self.enquiry(room=self.rooms[0])
		res = self.book(self.rooms[0])
		rows = {r.name: r for r in enquiries.list_enquiries(self.property, "all")}
		self.assertEqual(rows[name]["given_away"]["reservation"], res)
		self.assertEqual(rows[name]["room_number"], "101")
		self.assertEqual(enquiries.list_enquiries(self.property), [])  # none open
