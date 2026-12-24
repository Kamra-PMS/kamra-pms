"""Gym desk and memberships (#632).

In-house complimentary access posts nothing. Paid access posts to the
guest folio. A membership covers an external customer until its visit
limit. Capacity and a property the desk isn't allowed into are refused.
"""

from __future__ import annotations

import frappe
from unittest.mock import patch

from frappe.utils import get_datetime

from kamra import recreation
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


class RecreationBase(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger",
		        "kamra.recreation")
		self._stack.enter_context(patch_now())
		make_property(PROP_A, business_date=TODAY)
		make_property(PROP_B, business_date=TODAY)
		rt = make_room_type(PROP_A)
		room = make_room(PROP_A, rt, "G1")
		self.stay = make_reservation(
			PROP_A, rt, TODAY, d(2), status="Checked In",
			room=room, guest=make_guest("Gym Guest"))
		self.gym = frappe.get_doc({
			"doctype": "Recreation Facility", "property": PROP_A,
			"facility_name": "UT Gym", "category": "Gym", "capacity": 1,
			"access": "Both", "price": 200, "status": "Open",
		}).insert(ignore_permissions=True)
		self.other = frappe.get_doc({
			"doctype": "Recreation Facility", "property": PROP_B,
			"facility_name": "UT Other Gym", "category": "Gym", "capacity": 5,
			"access": "Paid", "price": 100, "status": "Open",
		}).insert(ignore_permissions=True)



class RecreationTest(RecreationBase):

	def test_complimentary_posts_nothing_and_paid_posts_to_the_folio(self):
		free = recreation.check_in(self.gym.name, reservation=self.stay.name,
		                           complimentary=1)
		self.assertEqual(free["payment_mode"], "Complimentary")
		self.assertEqual(charges(self.stay.name, "Misc"), [])
		recreation.check_out(free["name"])
		paid = recreation.check_in(self.gym.name, reservation=self.stay.name)
		self.assertEqual(paid["payment_mode"], "Folio")
		posted = charges(self.stay.name, "Misc")
		self.assertEqual(len(posted), 1)
		self.assertEqual(float(posted[0].amount), 200)

	def test_capacity_and_closed_hours_are_refused(self):
		recreation.check_in(self.gym.name, reservation=self.stay.name, complimentary=1)
		with self.assertRaisesRegex(frappe.ValidationError, "capacity"):
			recreation.check_in(self.gym.name, reservation=self.stay.name, complimentary=1)
		self.gym.opens = "01:00:00"
		self.gym.closes = "02:00:00"
		self.gym.capacity = 5
		self.gym.save(ignore_permissions=True)
		with self.assertRaisesRegex(frappe.ValidationError, "not open"):
			recreation.check_in(self.gym.name, reservation=self.stay.name, complimentary=1)

	def test_a_membership_covers_visits_until_its_limit(self):
		customer = recreation.register_customer(PROP_A, "Walk In")["name"]
		plan = frappe.get_doc({
			"doctype": "Recreation Plan", "property": PROP_A,
			"plan_name": "UT Day", "period": "Day", "price": 500, "visit_limit": 1,
		}).insert(ignore_permissions=True)
		sold = recreation.sell_membership(customer, plan.name, starts_on=TODAY, paid=1)
		self.assertEqual(str(sold["ends_on"]), TODAY)
		first = recreation.check_in(self.gym.name, customer=customer)
		self.assertEqual(first["payment_mode"], "Membership")
		self.assertEqual(charges(self.stay.name, "Misc"), [])
		recreation.check_out(first["name"])
		second = recreation.check_in(self.gym.name, customer=customer)
		self.assertEqual(second["payment_mode"], "Cash")
		self.assertEqual(second["amount"], 200)
		day = recreation.revenue(PROP_A, TODAY)
		self.assertEqual(day["cash"], 200)
		self.assertEqual(day["membership"], 500)
		self.assertEqual(day["folio"], 0)

	def test_a_desk_limited_to_one_property_cannot_check_in_the_other(self):
		desk = ensure_user("ut.rec.desk@example.com", ["Front Desk"])
		frappe.get_doc({
			"doctype": "User Permission", "user": desk,
			"allow": "Property", "for_value": PROP_A,
		}).insert(ignore_permissions=True)
		frappe.clear_cache(user=desk)
		rt = make_room_type(PROP_B, code="GYM")
		room = make_room(PROP_B, rt, "G9")
		stay = make_reservation(
			PROP_B, rt, TODAY, d(2), status="Checked In",
			room=room, guest=make_guest("Other Gym"))
		frappe.set_user(desk)  # nosemgrep: frappe-setuser -- test fixture
		try:
			with self.assertRaises(frappe.PermissionError):
				recreation.check_in(self.other.name, reservation=stay.name)
		finally:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture



class RecreationPhaseTwoTest(RecreationBase):
	"""Plans per facility, renewals, passes, spa and pool bookings,
	receipts, the report and the membership ledger."""

	def spa(self):
		room = frappe.get_doc({
			"doctype": "Recreation Facility", "property": PROP_A,
			"facility_name": "UT Spa Room", "category": "Spa", "capacity": 1,
			"access": "Paid", "price": 0, "status": "Open",
			"opens": "09:00:00", "closes": "21:00:00",
		}).insert(ignore_permissions=True)
		massage = recreation.save_treatment(PROP_A, "UT Massage", 60, 1500, room.name)["name"]
		ana = recreation.save_therapist(PROP_A, "UT Ana")["name"]
		return room, massage, ana

	def customer(self, name="UT Member"):
		return recreation.register_customer(PROP_A, name)["name"]

	def test_rules_for_time_fields_and_month_ends(self):
		from datetime import time, timedelta
		self.assertEqual(recreation.as_time(timedelta(hours=6)), time(6, 0))
		self.assertTrue(recreation.within_hours(time(10), time(6), time(22)))
		self.assertTrue(recreation.within_hours(time(1), time(22), time(2)))
		self.assertFalse(recreation.within_hours(time(5), time(6), time(22)))
		self.assertEqual(str(recreation._end("2026-01-31", "Month")), "2026-02-28")
		self.assertEqual(str(recreation._end("2026-01-15", "Month")), "2026-02-14")
		# a 06:00 opening read from the database as a timedelta is before 10:00
		self.gym.opens, self.gym.closes = "06:00:00", "22:00:00"
		self.gym.save(ignore_permissions=True)
		self.assertTrue(recreation._open_now(frappe.get_doc("Recreation Facility", self.gym.name)))

	def test_a_plan_opens_only_its_facilities_and_renews_from_its_end(self):
		pool = frappe.get_doc({
			"doctype": "Recreation Facility", "property": PROP_A,
			"facility_name": "UT Pool", "category": "Pool", "capacity": 5,
			"access": "Both", "price": 300, "status": "Open",
		}).insert(ignore_permissions=True)
		plan = recreation.save_plan(PROP_A, "UT Pool Month", "Month", 900,
		                            facilities=[pool.name])["name"]
		who = self.customer()
		sold = recreation.sell_membership(who, plan, starts_on=TODAY)
		gym = recreation.check_in(self.gym.name, customer=who)
		self.assertEqual(gym["payment_mode"], "Cash")  # the plan doesn't open the gym
		self.assertEqual(gym["receipt"], gym["name"])
		swim = recreation.check_in(pool.name, customer=who)
		self.assertEqual(swim["payment_mode"], "Membership")
		again = recreation.renew_membership(sold["name"])
		self.assertEqual(again["starts_on"], str(frappe.utils.add_days(sold["ends_on"], 1)))
		self.assertEqual(frappe.db.get_value("Recreation Membership", again["name"],
		                                     "renewed_from"), sold["name"])
		ledger = recreation.membership_ledger(who)
		self.assertEqual([e["kind"] for e in ledger["entries"]].count("Renewal"), 1)
		# two months of the plan, and the gym walk-in's 200 with its tax on top
		self.assertEqual(ledger["paid"], 900 + 900 + 200 + 36)

	def test_expiry_marks_lapsed_memberships(self):
		who = self.customer()
		plan = recreation.save_plan(PROP_A, "UT Day", "Day", 100)["name"]
		sold = recreation.sell_membership(who, plan, starts_on=d(-3))
		recreation.expire_memberships()
		self.assertEqual(frappe.db.get_value("Recreation Membership", sold["name"],
		                                     "status"), "Expired")

	def test_a_signed_pass_checks_in_and_a_forged_one_is_refused(self):
		who = self.customer()
		code = recreation.entry_pass(customer=who)["code"]
		self.assertTrue(recreation.entry_pass(reservation=self.stay.name)["qr"]
		                .startswith("data:image/svg+xml"))
		visit = recreation.check_in_by_pass(self.gym.name, code)
		self.assertEqual(visit["who"], "UT Member")
		recreation.check_out(visit["name"])
		forged = code[:-1] + ("0" if code[-1] != "0" else "1")
		with self.assertRaisesRegex(frappe.ValidationError, "not a recreation pass"):
			recreation.check_in_by_pass(self.gym.name, forged)
		guest = recreation.entry_pass(reservation=self.stay.name)["code"]
		self.assertEqual(recreation.check_in_by_pass(self.gym.name, guest, 1)["payment_mode"],
		                 "Complimentary")

	def test_spa_never_double_books_a_room_or_a_therapist(self):
		room, massage, ana = self.spa()
		at = f"{d(1)} 10:00:00"
		first = recreation.book(room.name, at, reservation=self.stay.name,
		                        treatment=massage, therapist=ana)
		self.assertEqual(first["ends_at"], f"{d(1)} 11:00:00")
		with self.assertRaisesRegex(frappe.ValidationError, "fully booked"):
			recreation.book(room.name, f"{d(1)} 10:30:00", customer=self.customer(),
			                treatment=massage)
		other = frappe.get_doc({
			"doctype": "Recreation Facility", "property": PROP_A,
			"facility_name": "UT Spa Room 2", "category": "Spa", "capacity": 1,
			"access": "Paid", "price": 0, "status": "Open",
		}).insert(ignore_permissions=True)
		with self.assertRaisesRegex(frappe.ValidationError, "therapist"):
			recreation.book(other.name, f"{d(1)} 10:30:00", customer=self.customer("UT B"),
			                treatment=massage, therapist=ana)
		with self.assertRaisesRegex(frappe.ValidationError, "closed"):
			recreation.book(room.name, f"{d(1)} 20:30:00", reservation=self.stay.name,
			                treatment=massage)
		# arrival posts the treatment to the guest folio
		arrived = recreation.arrive(first["name"])
		self.assertEqual(arrived["payment_mode"], "Folio")
		posted = charges(self.stay.name, "Spa")
		self.assertEqual([(p.description, float(p.amount)) for p in posted],
		                 [("UT Massage", 1500.0)])
		self.assertEqual(frappe.db.get_value("Recreation Booking", first["name"], "status"),
		                 "Checked In")
		recreation.check_out(arrived["name"])
		self.assertEqual(frappe.db.get_value("Recreation Booking", first["name"], "status"),
		                 "Completed")

	def test_a_visit_charged_to_a_room_carries_the_services_tax(self):
		# Oman has no pack: the property's one flat rate (5%) is its services rate,
		# as for laundry and a taxi
		frappe.db.set_value("Property", PROP_A, {"country": "Oman", "gst_rate_low": 5})
		frappe.clear_document_cache("Property", PROP_A)
		room, massage, ana = self.spa()
		recreation.check_in(self.gym.name, reservation=self.stay.name)
		booked = recreation.book(room.name, f"{d(1)} 10:00:00", reservation=self.stay.name,
		                         treatment=massage, therapist=ana)
		recreation.arrive(booked["name"])
		rows = frappe.get_all(
			"Folio Charge", fields=["charge_type", "amount", "gst_rate", "gst_amount", "total"],
			filters={"reservation": self.stay.name, "charge_type": ["in", ["Misc", "Spa"]]},
			order_by="charge_type")
		self.assertEqual([(r.charge_type, r.amount, r.gst_rate, r.gst_amount, r.total)
		                  for r in rows],
		                 [("Misc", 200, 5, 10, 210), ("Spa", 1500, 5, 75, 1575)])

	def test_a_walk_in_pays_what_a_guest_is_billed(self):
		# the same gym visit: a guest's bill adds the services tax (5%) and,
		# where extras carry it, the levy (10%, taxed too); a walk-in pays that
		# same total at the desk, into the till
		frappe.db.set_value("Property", PROP_A, {"country": "Oman", "gst_rate_low": 5,
		                                         "room_levy_percent": 10, "levy_room_only": 0})
		frappe.clear_document_cache("Property", PROP_A)
		self.gym.db_set("capacity", 5)
		recreation.check_in(self.gym.name, reservation=self.stay.name)
		billed = sum(r.total for r in frappe.get_all(
			"Folio Charge", fields=["total"],
			filters={"reservation": self.stay.name, "description": ["like", "%UT Gym access"]}))
		self.assertEqual(billed, 231)
		taken = []
		with patch("kamra.cashier.tills_required", return_value=True), \
				patch("kamra.cashier.record_cashier_txn",
				      side_effect=lambda *a, **k: taken.append(a[3])):
			walk = recreation.check_in(self.gym.name, customer=self.customer("UT Walk-in"))
		self.assertEqual(taken, [231])
		self.assertEqual((walk["amount"], walk["tax"]), (200, 31))
		self.assertEqual(frappe.db.get_value("Recreation Visit", walk["name"], "tax"), 31)
		receipt = recreation.receipt(walk["name"])
		self.assertEqual((receipt["amount"], receipt["tax"], receipt["total"]), (200, 31, 231))
		# the reports keep the amount before tax, as for the guest's visit
		self.assertEqual(recreation.revenue(PROP_A)["cash"], 200)

	def test_without_tills_the_walk_in_tax_is_still_counted(self):
		# with no till the visit is the only record of the money: collections
		# and the customer's statement must count what was taken, not the price
		from kamra.cashier import collections
		frappe.db.set_value("Property", PROP_A, {"country": "Oman", "gst_rate_low": 5,
		                                         "room_levy_percent": 10, "levy_room_only": 0})
		frappe.clear_document_cache("Property", PROP_A)
		self.gym.db_set("capacity", 5)
		who = self.customer("UT No Till")
		with patch("kamra.cashier.tills_required", return_value=False):
			walk = recreation.check_in(self.gym.name, customer=who)
		self.assertEqual((walk["amount"], walk["tax"]), (200, 31))
		self.assertEqual(collections(PROP_A, TODAY, TODAY)["by_source"]["recreation"], 231)
		self.assertEqual(recreation.membership_ledger(who)["paid"], 231)

	def test_bill_rounding_is_not_counted_as_tax(self):
		# rupiah, bills rounded: 199 at 5% is 208.95, paid as 209; the tax is 9.95
		from kamra import settings
		frappe.db.set_value("Property", PROP_A, {"country": "Oman", "gst_rate_low": 5,
		                                         "currency": "IDR"})
		frappe.clear_document_cache("Property", PROP_A)
		self.addCleanup(settings.clear_cache, PROP_A)
		settings.save_settings(PROP_A, "finance", {"round_bill_total": 1})
		self.gym.db_set({"capacity": 5, "price": 199})
		taken = []
		with patch("kamra.cashier.tills_required", return_value=True), \
				patch("kamra.cashier.record_cashier_txn",
				      side_effect=lambda *a, **k: taken.append(a[3])):
			walk = recreation.check_in(self.gym.name, customer=self.customer("UT Rupiah"))
		self.assertEqual(taken, [209])
		self.assertEqual((walk["tax"], walk["rounding"]), (9.95, 0.05))
		receipt = recreation.receipt(walk["name"])
		self.assertEqual((receipt["tax"], receipt["rounding"], receipt["total"]), (9.95, 0.05, 209))

	def test_pool_sessions_fill_to_capacity(self):
		pool = frappe.get_doc({
			"doctype": "Recreation Facility", "property": PROP_A,
			"facility_name": "UT Lap Pool", "category": "Pool", "capacity": 2,
			"access": "Both", "price": 0, "status": "Open",
			"opens": "07:00:00", "closes": "09:00:00", "slot_minutes": 60,
		}).insert(ignore_permissions=True)
		sessions = recreation.slots(pool.name, d(1))
		self.assertEqual([s["starts_at"][11:16] for s in sessions], ["07:00", "08:00"])
		at = sessions[0]["starts_at"]
		recreation.book(pool.name, at, customer=self.customer("UT P1"))
		recreation.book(pool.name, at, customer=self.customer("UT P2"))
		with self.assertRaisesRegex(frappe.ValidationError, "fully booked"):
			recreation.book(pool.name, at, customer=self.customer("UT P3"))
		self.assertEqual(recreation.slots(pool.name, d(1))[0]["free"], 0)

	def test_receipts_and_the_report(self):
		who = self.customer()
		plan = recreation.save_plan(PROP_A, "UT Gym Month", "Month", 800,
		                            facilities=[self.gym.name])["name"]
		sold = recreation.sell_membership(who, plan, starts_on=TODAY, mode="Card")
		walk = recreation.check_in(self.gym.name, customer=self.customer("UT Walk"))
		recreation.check_out(walk["name"])
		guest = recreation.check_in(self.gym.name, reservation=self.stay.name)
		self.assertEqual(recreation.receipt(sold["name"])["paid_by"], "Card")
		self.assertEqual(recreation.receipt(walk["name"])["amount"], 200)
		with self.assertRaises(frappe.ValidationError):  # a folio charge has the bill
			recreation.receipt(guest["name"])
		out = recreation.report(PROP_A, TODAY, TODAY)
		self.assertEqual(out["use"], {"guest": 1, "external": 1})
		self.assertEqual(out["revenue"]["guest"], 200)
		self.assertEqual(out["revenue"]["membership"], 800)
		self.assertEqual(out["by_facility"]["UT Gym"]["visits"], 2)
		self.assertEqual(out["by_facility"]["UT Gym"]["revenue"], 200 + 200 + 800)
		self.assertEqual(out["memberships"]["active"], 1)

class RecreationDeskTest(RecreationPhaseTwoTest):
	"""#877: overlap and capacity with the new statuses, freeze and extend,
	and the check-in desk's verification."""

	def test_overlap_refused_for_room_and_therapist_until_cancelled(self):
		room, massage, ana = self.spa()
		at = f"{d(1)} 10:00:00"
		first = recreation.book(room.name, at, customer=self.customer(), treatment=massage,
		                        therapist=ana, pending=1)
		self.assertEqual(first["status"], "Pending")
		# a pending booking holds the room and the therapist too
		with self.assertRaisesRegex(frappe.ValidationError, "fully booked"):
			recreation.book(room.name, f"{d(1)} 10:59:00", customer=self.customer("UT B"),
			                treatment=massage)
		other = frappe.get_doc({
			"doctype": "Recreation Facility", "property": PROP_A,
			"facility_name": "UT Spa Room 3", "category": "Spa", "capacity": 1,
			"access": "Paid", "price": 0, "status": "Open",
		}).insert(ignore_permissions=True)
		with self.assertRaisesRegex(frappe.ValidationError, "therapist"):
			recreation.book(other.name, f"{d(1)} 09:30:00", customer=self.customer("UT C"),
			                treatment=massage, therapist=ana)
		# back to back is fine
		recreation.book(room.name, f"{d(1)} 11:00:00", customer=self.customer("UT D"),
		                treatment=massage, therapist=ana)
		self.assertEqual(recreation.confirm_booking(first["name"])["status"], "Confirmed")
		recreation.cancel_booking(first["name"])
		again = recreation.book(room.name, at, customer=self.customer("UT E"),
		                        treatment=massage, therapist=ana)
		self.assertEqual(again["status"], "Confirmed")
		listed = recreation.bookings(PROP_A, d(0), days=7, therapist=ana)
		self.assertEqual([b["status"] for b in listed], ["Cancelled", "Confirmed", "Confirmed"])
		self.assertEqual(recreation.bookings(PROP_A, d(0), days=7, status="Cancelled")[0]["name"],
		                 first["name"])

	def test_a_session_facility_takes_bookings_up_to_its_capacity(self):
		court = frappe.get_doc({
			"doctype": "Recreation Facility", "property": PROP_A,
			"facility_name": "UT Pool 3", "category": "Pool", "capacity": 3,
			"access": "Both", "price": 0, "status": "Open", "slot_minutes": 60,
		}).insert(ignore_permissions=True)
		at = f"{d(1)} 08:00:00"
		made = [recreation.book(court.name, at, customer=self.customer(f"UT S{i}"))
		        for i in range(3)]
		with self.assertRaisesRegex(frappe.ValidationError, "fully booked"):
			recreation.book(court.name, f"{d(1)} 08:30:00", customer=self.customer("UT S4"))
		recreation.cancel_booking(made[0]["name"], no_show=1)  # a no-show frees its place
		recreation.book(court.name, at, customer=self.customer("UT S5"))

	def test_freeze_pauses_cover_and_unfreeze_and_extend_move_the_end(self):
		who = self.customer()
		plan = recreation.save_plan(PROP_A, "UT Ten Visits", "Month", 1000, visit_limit=10,
		                            facilities=[self.gym.name])["name"]
		sold = recreation.sell_membership(who, plan, starts_on=TODAY)
		recreation.freeze_membership(sold["name"], note="Travelling")
		# frozen: no cover, the desk says so
		seen = recreation.verify(self.gym.name, customer=who)
		self.assertEqual(seen["mode"], "Cash")
		self.assertEqual(seen["memberships"][0]["status"], "Frozen")
		with self.assertRaisesRegex(frappe.ValidationError, "active"):
			recreation.freeze_membership(sold["name"])
		with patch("kamra.recreation.nowdate", return_value=d(5)):
			out = recreation.unfreeze_membership(sold["name"])
		self.assertEqual(out["days"], 5)
		self.assertEqual(out["ends_on"], str(frappe.utils.add_days(sold["ends_on"], 5)))
		out = recreation.extend_membership(sold["name"], 3, note="Pool closed")
		self.assertEqual(out["ends_on"], str(frappe.utils.add_days(sold["ends_on"], 8)))
		with self.assertRaisesRegex(frappe.ValidationError, "1 to 366"):
			recreation.extend_membership(sold["name"], 0)
		ledger = recreation.membership_ledger(who)
		kinds = sorted(e["kind"] for e in ledger["entries"] if e["kind"] != "Membership")
		self.assertEqual(kinds, ["Extend", "Freeze", "Unfreeze"])
		self.assertEqual(ledger["memberships"][0]["visits_left"], 10)
		self.assertEqual(recreation.check_in(self.gym.name, customer=who)["payment_mode"],
		                 "Membership")
		self.assertEqual(recreation.membership_ledger(who)["memberships"][0]["visits_left"], 9)

	def test_only_a_hotel_admin_extends_but_the_desk_can_freeze(self):
		who = self.customer()
		plan = recreation.save_plan(PROP_A, "UT Week", "Week", 300)["name"]
		sold = recreation.sell_membership(who, plan, starts_on=TODAY)
		desk = ensure_user("ut.rec.freeze@example.com", ["Front Desk"])
		frappe.set_user(desk)  # nosemgrep: frappe-setuser -- test fixture
		try:
			with self.assertRaises(frappe.PermissionError):
				recreation.extend_membership(sold["name"], 7)
			self.assertEqual(recreation.freeze_membership(sold["name"])["status"], "Frozen")
		finally:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture

	def test_an_expired_membership_extended_back_into_today_is_active(self):
		who = self.customer()
		plan = recreation.save_plan(PROP_A, "UT Day", "Day", 100)["name"]
		sold = recreation.sell_membership(who, plan, starts_on=d(-2))
		recreation.expire_memberships()
		out = recreation.extend_membership(sold["name"], 2)
		self.assertEqual((out["status"], out["ends_on"]), ("Active", d(0)))

	def test_verify_names_every_reason_and_admits_like_check_in(self):
		who = self.customer()
		ok = recreation.verify(self.gym.name, customer=who)
		self.assertEqual((ok["problems"], ok["mode"], ok["amount"]), ([], "Cash", 200))
		code = recreation.entry_pass(reservation=self.stay.name)["code"]
		guest = recreation.verify(self.gym.name, code=code, complimentary=1)
		self.assertEqual((guest["kind"], guest["mode"], guest["problems"]),
		                 ("guest", "Complimentary", []))
		self.assertEqual(guest["reservation"], self.stay.name)
		recreation.check_in(self.gym.name, customer=who)  # capacity 1 is now full
		full = recreation.verify(self.gym.name, code=code)
		self.assertEqual(len(full["problems"]), 1)
		self.assertIn("capacity", full["problems"][0])
		self.assertEqual((full["inside"], full["capacity"]), (1, 1))
		# paid-only access refuses a complimentary guest, and closed hours too
		self.gym.access, self.gym.capacity = "Paid", 5
		self.gym.opens, self.gym.closes = "01:00:00", "02:00:00"
		self.gym.save(ignore_permissions=True)
		both = recreation.verify(self.gym.name, reservation=self.stay.name, complimentary=1)
		self.assertEqual(len(both["problems"]), 2)
		self.assertEqual(recreation.verify(self.gym.name)["problems"][-1][:3], "Say")
		with self.assertRaisesRegex(frappe.ValidationError, "not a recreation pass"):
			recreation.verify(self.gym.name, code="KRP-C-RC-00001-bad")
		found = recreation.find(PROP_A, "UT Mem")
		self.assertEqual([(f["kind"], f["customer"]) for f in found], [("customer", who)])
		self.assertEqual(recreation.find(PROP_A, "Gym Gu")[0]["reservation"], self.stay.name)

	def test_overview_counts_today_and_facility_cards_say_full(self):
		room, massage, ana = self.spa()
		recreation.book(room.name, f"{TODAY} 12:00:00", reservation=self.stay.name,
		                treatment=massage, therapist=ana)
		recreation.check_in(self.gym.name, reservation=self.stay.name)
		recreation.check_in(self.other.name, customer=frappe.get_doc({
			"doctype": "Recreation Customer", "property": PROP_B, "full_name": "UT B Walk",
		}).insert(ignore_permissions=True).name)
		out = recreation.overview(PROP_A)
		self.assertEqual((out["visitors"], out["inside"], out["guests"], out["external"]),
		                 (1, 1, 1, 0))
		self.assertEqual((out["treatments"], out["sessions"]), (1, 0))
		self.assertEqual(out["revenue"], 200)
		cards = {f["facility_name"]: f["state"] for f in recreation.desk(PROP_A)["facilities"]}
		self.assertEqual(cards["UT Gym"], "Full")
		self.assertEqual(cards["UT Spa Room"], "Open")


def patch_now():
	from unittest.mock import patch
	from contextlib import ExitStack
	stack = ExitStack()
	stack.enter_context(patch("kamra.recreation.now_datetime",
	                          return_value=get_datetime(f"{TODAY} 10:00:00")))
	stack.enter_context(patch("kamra.recreation.nowtime", return_value="10:00:00"))
	return stack
