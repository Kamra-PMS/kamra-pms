"""The desk picked the wrong booking site, or keyed an OTA's email in as a
direct booking: the booking's source is corrected, before check-in.

Only where the booking came from changes (and the OTA's commission with it).
Its price, its bill and who pays stay as they were."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, flt, nowdate

from kamra.api import change_booking_source, create_booking
from kamra.savings import log_action

DESK = "change.source.desk@test.local"
HOUSEKEEPER = "change.source.hk@test.local"


class ChangeBookingSourceTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		tag = frappe.generate_hash(length=6)
		# two booking sites with their own commission, named so no real record collides
		self.site_a, self.site_b = f"Staysite {tag}", f"Roomfinder {tag}"
		for site, pct in ((self.site_a, 15), (self.site_b, 20)):
			frappe.get_doc({"doctype": "Travel Agent", "agent_name": site,
				"agent_type": "OTA", "commission_pct": pct}).insert(ignore_permissions=True)
		self.property = frappe.get_doc({"doctype": "Property",
			"property_name": f"TEST SOURCE {tag}", "country": "Uganda",
			"currency": "UGX"}).insert(ignore_permissions=True).name
		self.room_type = frappe.get_doc({"doctype": "Room Type", "property": self.property,
			"room_type_code": "STD", "room_type_name": "Standard", "base_price": 1000,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		for n in ("101", "102", "103", "104"):
			frappe.get_doc({"doctype": "Room", "property": self.property,
				"room_type": self.room_type, "room_number": n}).insert(ignore_permissions=True)
		self.ci = str(add_days(nowdate(), 10))
		self.co = str(add_days(nowdate(), 12))
		self.name = self._book("Alice Source")
		self._staff(DESK, "Front Desk")
		self._staff(HOUSEKEEPER, "Housekeeping")

	def tearDown(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.db.rollback()
		for user in (DESK, HOUSEKEEPER):
			frappe.clear_cache(user=user)

	def _staff(self, email: str, role: str):
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0],
				"enabled": 1, "user_type": "System User", "send_welcome_email": 0,
				"roles": [{"role": role}]}).insert(ignore_permissions=True)
		frappe.clear_cache(user=email)

	def _book(self, guest: str, **extra) -> str:
		return create_booking(self.property, self.room_type, self.ci, self.co, guest,
		                      **extra)["reservation"]

	def res(self, name: str | None = None):
		return frappe.get_doc("Reservation", name or self.name)

	def _change(self, name: str | None = None, user: str = DESK, **kwargs) -> dict:
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- the desk's own login
		try:
			return change_booking_source(name or self.name, **kwargs)
		finally:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture

	def _comments(self) -> str:
		return " | ".join(frappe.get_all("Comment", filters={
			"reference_doctype": "Reservation", "reference_name": self.name,
			"comment_type": "Comment"}, pluck="content"))

	def _share(self, name: str, pct: float) -> float:
		return round(flt(self.res(name).amount_before_tax) * pct / 100, 2)

	def test_a_direct_booking_moves_to_a_site(self):
		before = self.res()
		out = self._change(booked_via=self.site_a, ota_ref=" TV-1 ", reason="picked wrong")
		after = self.res()
		self.assertEqual((after.source, after.channel, after.ota_ref), ("OTA", self.site_a, "TV-1"))
		self.assertEqual(after.amount_after_tax, before.amount_after_tax)
		self.assertEqual(out["channel"], self.site_a)
		self.assertIsNone(out["company"])
		for part in ("Direct", self.site_a, "picked wrong"):
			self.assertIn(part, self._comments())
		self.assertTrue(frappe.db.exists("Agent Action Log", {
			"action_type": "change_booking_source", "reference_name": self.name}))

	def test_the_commission_follows_the_new_site(self):
		name = self._book("Bela Source", booked_via=self.site_a)
		self.assertEqual(flt(self.res(name).commission_amount), self._share(name, 15))
		self._change(name, booked_via=self.site_b)
		self.assertEqual(flt(self.res(name).commission_amount), self._share(name, 20))
		self._change(name, booked_via="A Site With No Commission")
		self.assertEqual(flt(self.res(name).commission_amount), 0)

	def test_back_to_direct(self):
		name = self._book("Cici Source", booked_via=self.site_a, ota_ref="A-77")
		self._change(name, booked_via="")
		after = self.res(name)
		self.assertEqual((after.source, after.channel, after.ota_ref), ("Manual", None, None))
		self.assertEqual(flt(after.commission_amount), 0)

	def test_nothing_to_change_is_refused(self):
		frappe.db.set_value("Reservation", self.name, "source", "Phone")
		# direct again on a phone booking is no change, and it stays a phone booking
		self.assertRaises(frappe.ValidationError, self._change, booked_via="")
		self.assertEqual(self.res().source, "Phone")
		self._change(booked_via=self.site_a, ota_ref="S-1")
		self.assertRaises(frappe.ValidationError, self._change, booked_via=self.site_a, ota_ref="S-1")
		self.assertEqual(self._comments().count(self.site_a), 1)

	def test_only_before_check_in(self):
		for status in ("Checked In", "Checked Out", "Cancelled", "No Show"):
			frappe.db.set_value("Reservation", self.name, "status", status)
			with self.assertRaisesRegex(frappe.ValidationError, "before check-in"):
				self._change(booked_via=self.site_a)
		self.assertEqual(self.res().source, "Manual")

	def test_housekeeping_may_not(self):
		self.assertRaises(frappe.PermissionError, self._change, user=HOUSEKEEPER,
		                  booked_via=self.site_a)

	def test_a_reference_already_on_another_booking_is_refused(self):
		other = self._book("Dodi Source", booked_via=self.site_b, ota_ref="DUP-9")
		with self.assertRaisesRegex(frappe.ValidationError, other):
			self._change(booked_via=self.site_b, ota_ref="DUP-9")
		self.assertEqual(self.res().source, "Manual")

	def test_a_channel_manager_booking_is_left_alone(self):
		log_action("channel.booking", "Reservation", self.name, self.property, channel="API")
		with self.assertRaisesRegex(frappe.ValidationError, "channel manager"):
			self._change(booked_via=self.site_a)

	def test_a_travel_agents_commission_stays(self):
		agent = f"Agent {frappe.generate_hash(length=6)}"
		frappe.get_doc({"doctype": "Travel Agent", "agent_name": agent,
			"agent_type": "Travel Agent", "commission_pct": 10}).insert(ignore_permissions=True)
		name = self._book("Euis Source", travel_agent=agent)
		self._change(name, booked_via=self.site_b)
		self.assertEqual(flt(self.res(name).commission_amount), self._share(name, 10))

	def test_the_price_never_moves(self):
		before = self.res().amount_after_tax
		# the rate has gone up since, and the booking's price lock no longer matches
		frappe.db.set_value("Room Type", self.room_type, "base_price", 2000)
		frappe.db.set_value("Reservation", self.name, "rate_lock_key", "stale")
		self._change(booked_via=self.site_a)
		self.assertEqual(self.res().amount_after_tax, before)

	def test_any_currency_keeps_its_price_and_commission(self):
		# no minor unit, two and three: neither the stay nor the site's share is re-rounded
		for currency, rate in (("UGX", 100001), ("USD", 99.99), ("KWD", 33.335)):
			with self.subTest(currency=currency):
				frappe.db.set_value("Property", self.property, "currency", currency)
				frappe.db.set_value("Room Type", self.room_type, "base_price", rate)
				name = self._book(f"Gita {currency}", booked_via=self.site_a)
				before = self.res(name)
				frappe.db.set_value("Room Type", self.room_type, "base_price", rate * 2)
				frappe.db.set_value("Reservation", name, "rate_lock_key", "stale")
				self._change(name, booked_via=self.site_b)
				self._change(name, booked_via=self.site_a)
				after = self.res(name)
				self.assertEqual(after.amount_after_tax, before.amount_after_tax)
				self.assertEqual(after.commission_amount, before.commission_amount)

	def test_the_other_rooms_of_a_group_are_counted(self):
		group = frappe.get_doc({"doctype": "Group Booking", "property": self.property,
			"group_name": "Two rooms", "check_in_date": self.ci,
			"check_out_date": self.co}).insert(ignore_permissions=True).name
		second = self._book("Fajar Source")
		for name in (self.name, second):
			frappe.db.set_value("Reservation", name, "group_booking", group)
		out = self._change(booked_via=self.site_a, ota_ref="GRP-1")
		self.assertEqual(out["other_rooms"], 1)
		self.assertEqual(self.res(second).source, "Manual")
