"""Recreation reports (#877): the numbers of each report, every money
line linked to its receipt or folio, and property scoping."""

from __future__ import annotations

import frappe

from kamra import recreation
from kamra.recreation_reports import get_report, open_hours
from kamra.tests.audit_fixtures import PROP_A, PROP_B, TODAY, d, ensure_user
from kamra.tests.test_recreation import RecreationBase


class RecreationReportsTest(RecreationBase):

	def setUp(self):
		super().setUp()
		self.room = frappe.get_doc({
			"doctype": "Recreation Facility", "property": PROP_A,
			"facility_name": "UT Spa Room", "category": "Spa", "capacity": 1,
			"access": "Paid", "price": 0, "status": "Open",
			"opens": "09:00:00", "closes": "21:00:00",
		}).insert(ignore_permissions=True)
		massage = recreation.save_treatment(PROP_A, "UT Massage", 60, 1500, self.room.name)["name"]
		ana = recreation.save_therapist(PROP_A, "UT Ana")["name"]

		def visit(minutes, **kw):
			v = recreation.check_in(self.gym.name, **kw)["name"]
			recreation.check_out(v)
			frappe.db.set_value("Recreation Visit", v, "ended_at", f"{TODAY} 10:{minutes:02d}:00"
			                    if minutes < 60 else f"{TODAY} 11:00:00")
			return v

		# the gym: a guest on the folio, a guest free, a walk-in for cash,
		# a member on a gym-only plan
		self.folio_visit = visit(45, reservation=self.stay.name)
		self.free_visit = visit(30, reservation=self.stay.name, complimentary=1)
		self.walk = recreation.register_customer(PROP_A, "UT Walk")["name"]
		self.walk_visit = visit(60, customer=self.walk)
		self.member = recreation.register_customer(PROP_A, "UT Member")["name"]
		plan = recreation.save_plan(PROP_A, "UT Gym Month", "Month", 800,
		                            facilities=[self.gym.name])["name"]
		self.sold = recreation.sell_membership(self.member, plan, starts_on=TODAY, mode="Card")["name"]
		self.renewal = recreation.renew_membership(self.sold, paid=0)["name"]
		visit(45, customer=self.member)
		# the spa: a booked massage with Ana, paid in cash
		spa_guest = recreation.register_customer(PROP_A, "UT Spa")["name"]
		booking = recreation.book(self.room.name, f"{TODAY} 10:00:00", customer=spa_guest,
		                          treatment=massage, therapist=ana)["name"]
		self.massage_visit = recreation.arrive(booking)["name"]
		recreation.check_out(self.massage_visit)
		frappe.db.set_value("Recreation Visit", self.massage_visit, "ended_at", f"{TODAY} 11:00:00")
		# another property's takings stay out of PROP_A's reports
		elsewhere = recreation.register_customer(PROP_B, "UT Elsewhere")["name"]
		recreation.check_in(self.other.name, customer=elsewhere)
		self.folio = frappe.db.get_value("Folio", {"reservation": self.stay.name, "folio_type": "Guest"})

	def run_report(self, report, to=TODAY, **kw):
		return get_report(PROP_A, report, TODAY, to, **kw)

	def test_revenue_by_facility_treatment_and_therapist(self):
		out = self.run_report("revenue_facility")
		rows = {r["label"]: r for r in out["rows"]}
		self.assertEqual(rows["UT Gym"]["amount"], 200 + 200 + 800)
		self.assertEqual((rows["UT Gym"]["folio"], rows["UT Gym"]["cash"],
		                  rows["UT Gym"]["membership"]), (200, 200, 800))
		self.assertEqual(rows["UT Spa Room"]["amount"], 1500)
		self.assertEqual(out["totals"]["amount"], 2700)
		self.assertNotIn("UT Other Gym", rows)
		# a facility filter keeps that facility's money only
		spa = self.run_report("revenue_facility", facility=self.room.name)
		self.assertEqual(spa["totals"]["amount"], 1500)
		self.assertEqual([r["label"] for r in self.run_report("revenue_treatment")["rows"]],
		                 ["UT Massage"])
		ana = self.run_report("revenue_therapist")
		self.assertEqual([(r["label"], r["amount"], r["count"]) for r in ana["rows"]],
		                 [("UT Ana", 1500, 1)])

	def test_every_money_line_links_its_receipt_or_folio(self):
		lines = self.run_report("revenue_facility")["lines"]
		by_ref = {line["ref"]: line for line in lines}
		self.assertEqual(by_ref[self.folio_visit]["folio"], self.folio)
		self.assertIsNone(by_ref[self.folio_visit]["receipt"])
		self.assertEqual(by_ref[self.walk_visit]["receipt"], self.walk_visit)
		self.assertEqual(by_ref[self.sold]["receipt"], self.sold)
		for line in lines:
			self.assertTrue(line["receipt"] or line["folio"], line)
			if line["receipt"]:  # the receipt opens
				self.assertEqual(recreation.receipt(line["receipt"])["amount"], line["amount"])

	def test_walk_in_revenue_is_outside_customers_only(self):
		out = self.run_report("walk_in")
		self.assertEqual(out["totals"], {"count": 3, "cash": 1700, "membership": 800,
		                                 "amount": 2500})
		self.assertFalse(any(r["guest"] for r in out["rows"]))

	def test_attendance_and_visit_duration(self):
		out = self.run_report("attendance")
		rows = {r["facility_name"]: r for r in out["rows"]}
		self.assertEqual((rows["UT Gym"]["visits"], rows["UT Gym"]["guests"],
		                  rows["UT Gym"]["external"]), (4, 2, 2))
		self.assertEqual(rows["UT Gym"]["avg_minutes"], 45)  # 45, 30, 60, 45
		self.assertEqual(rows["UT Spa Room"]["avg_minutes"], 60)
		self.assertEqual(out["totals"]["visits"], 5)

	def test_utilisation_is_hours_inside_against_capacity_hours(self):
		gym = self.run_report("utilisation", facility=self.gym.name)["rows"]
		self.assertEqual(len(gym), 1)
		self.assertEqual((gym[0]["occupied_hours"], gym[0]["available_hours"],
		                  gym[0]["utilisation"]), (3.0, 24.0, 12.5))
		spa = self.run_report("utilisation", facility=self.room.name)["rows"][0]
		self.assertEqual((spa["open_hours"], spa["utilisation"]), (12.0, round(100 / 12, 1)))
		self.assertEqual(open_hours("22:00:00", "02:00:00"), 4.0)

	def test_complimentary_guest_access(self):
		out = self.run_report("complimentary")
		self.assertEqual(out["totals"], {"count": 1, "list_price": 200})
		row = out["rows"][0]
		self.assertEqual((row["ref"], row["reservation"], row["folio"], row["minutes"]),
		                 (self.free_visit, self.stay.name, self.folio, 30))

	def test_membership_sales_renewals_and_expiring(self):
		out = self.run_report("memberships", to=d(40))
		self.assertEqual(out["totals"], {"new": 1, "renewals": 1, "new_amount": 800,
		                                 "renewal_amount": 0, "unpaid": 1, "amount": 800})
		self.assertEqual({r["ref"]: r["receipt"] for r in out["rows"]},
		                 {self.sold: self.sold, self.renewal: None})
		ending = self.run_report("expiring", to=d(40))
		self.assertEqual([(r["ref"], r["renewed"]) for r in ending["rows"]], [(self.sold, True)])
		# a plan for the gym only is not listed under the spa
		self.assertEqual(self.run_report("memberships", to=d(40),
		                                 facility=self.room.name)["rows"], [])

	def test_a_customers_visit_history(self):
		out = self.run_report("history", customer=self.walk)
		self.assertEqual([(r["ref"], r["minutes"], r["receipt"]) for r in out["rows"]],
		                 [(self.walk_visit, 60, self.walk_visit)])
		with self.assertRaisesRegex(frappe.ValidationError, "customer"):
			self.run_report("history")

	def test_a_desk_limited_to_one_property_sees_only_its_own(self):
		desk = ensure_user("ut.rec.reports@example.com", ["Front Desk"])
		frappe.get_doc({"doctype": "User Permission", "user": desk,
		                "allow": "Property", "for_value": PROP_A}).insert(ignore_permissions=True)
		frappe.clear_cache(user=desk)
		frappe.set_user(desk)  # nosemgrep: frappe-setuser -- test fixture
		try:
			self.assertEqual(self.run_report("revenue_facility")["totals"]["amount"], 2700)
			with self.assertRaises(frappe.PermissionError):
				get_report(PROP_B, "revenue_facility", TODAY, TODAY)
			with self.assertRaises(frappe.PermissionError):  # another property's facility
				get_report(PROP_A, "attendance", TODAY, TODAY, facility=self.other.name)
		finally:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		housekeeper = ensure_user("ut.rec.hk@example.com", ["Housekeeping"])
		frappe.set_user(housekeeper)  # nosemgrep: frappe-setuser -- test fixture
		try:
			with self.assertRaises(frappe.PermissionError):
				self.run_report("attendance")
		finally:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
