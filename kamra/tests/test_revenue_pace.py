"""Pickup, booking window, the busy-house simulator and the group
dashboard's ADR, RevPAR and last-year figures."""

import frappe
from frappe.utils import add_years

from kamra import dashboards, rates, reports
from kamra.tests.audit_fixtures import (
	PROP_A,
	PROP_B,
	TODAY,
	AuditTestCase,
	d,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)


class PureFigures(AuditTestCase):
	def test_future_part_counts_nights_from_as_of_on(self):
		# 4 nights at 4000; two of them from as_of on
		self.assertEqual(reports.future_part(d(-2), d(2), 4000, TODAY), (2, 2000.0))
		# all ahead, all past, and a day-use stay (one night)
		self.assertEqual(reports.future_part(d(1), d(3), 1000, TODAY), (2, 1000.0))
		self.assertEqual(reports.future_part(d(-3), d(-1), 1000, TODAY), (0, 0.0))
		self.assertEqual(reports.future_part(TODAY, TODAY, 500, TODAY), (1, 500.0))

	def test_lead_bucket_edges(self):
		self.assertEqual([reports.lead_bucket(x) for x in (-2, 0, 1, 7, 8, 30, 31, 90, 91, 400)],
		                 [0, 0, 1, 1, 2, 3, 4, 5, 6, 6])

	def test_group_total_works_the_rates_out_again(self):
		a = {"total_rooms": 10, "rooms_sold": 15, "room_revenue": 30000.0, "currency": "INR"}
		b = {"total_rooms": 30, "rooms_sold": 15, "room_revenue": 15000.0, "currency": "INR"}
		# 30 of 120 room nights; ADR 45000 / 30; RevPAR 45000 / 120
		self.assertEqual(dashboards.group_total([a, b], 3), {
			"total_rooms": 40, "rooms_sold": 30, "room_revenue": 45000.0,
			"occupancy_pct": 25.0, "adr": 1500, "revpar": 375})
		# two currencies: rooms still add up, money does not
		mixed = dashboards.group_total([a, {**b, "currency": "USD"}], 3)
		self.assertEqual((mixed["occupancy_pct"], mixed["room_revenue"], mixed["adr"], mixed["revpar"]),
		                 (25.0, None, None, None))


class PaceTest(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.reports", "kamra.portfolio")
		make_property(PROP_A, business_date=TODAY)
		make_property(PROP_B, business_date=TODAY)
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)
		for n in ("PC1", "PC2", "PC3", "PC4"):
			make_room(PROP_A, self.rt, n)

	def booking(self, check_in, check_out, made, amount, status="Confirmed"):
		doc = make_reservation(PROP_A, self.rt, check_in, check_out, status=status)
		frappe.db.set_value("Reservation", doc.name,
		                    {"creation": f"{made} 10:00:00", "amount_before_tax": amount},
		                    update_modified=False)
		return doc

	def test_pickup_by_window_and_last_year(self):
		self.booking(d(5), d(7), TODAY, 2000)       # today: 2 nights
		self.booking(d(-1), d(2), d(-3), 3000)      # 7 days: 2 of 3 nights ahead
		self.booking(d(20), d(21), d(-20), 1000)    # 30 days only
		self.booking(d(40), d(41), d(-60), 9999)    # too old for any window
		self.booking(d(5), d(6), TODAY, 5000, status="Cancelled")
		out = reports.pickup(PROP_A, TODAY)
		self.assertEqual(
			[(w["days"], w["bookings"], w["room_nights"], w["revenue"]) for w in out["windows"]],
			[(1, 1, 2, 2000.0), (7, 2, 4, 4000.0), (30, 3, 5, 5000.0)])
		# no booking a year and 30 days old: nothing to compare
		self.assertIsNone(out["last_year"])

		ly = str(add_years(TODAY, -1))
		self.booking(str(add_years(d(3), -1)), str(add_years(d(4), -1)), ly, 800)
		self.booking(str(add_years(d(-2), -1)), str(add_years(d(-1), -1)), str(add_years(d(-200), -1)), 1)
		out = reports.pickup(PROP_A, TODAY)
		self.assertEqual(out["last_year_as_of"], ly)
		self.assertEqual([(w["bookings"], w["room_nights"]) for w in out["last_year"]],
		                 [(1, 1), (1, 1), (1, 1)])
		self.assertEqual(out["last_year"][0]["revenue"], 800.0)

	def test_booking_window_groups_lead_times(self):
		self.booking(d(-5), d(-4), d(-5), 1000)    # same day
		self.booking(d(-3), d(-1), d(-10), 1000)   # 7 days ahead, 2 nights
		self.booking(d(-2), d(-1), d(-40), 1000)   # 38 days ahead
		self.booking(d(-2), d(-1), d(-40), 1000, status="Cancelled")
		self.booking(d(30), d(31), d(-1), 1000)    # arrives outside the dates
		out = reports.booking_window(PROP_A, d(-30), TODAY)
		self.assertEqual(out["bookings"], 3)
		self.assertEqual(out["average_lead_days"], 15.0)
		by = {(b["from_days"], b["to_days"]): (b["bookings"], b["room_nights"], b["share"])
		      for b in out["buckets"]}
		self.assertEqual(by[(0, 0)], (1, 1, 33.3))
		self.assertEqual(by[(1, 7)], (1, 2, 33.3))
		self.assertEqual(by[(31, 60)], (1, 1, 33.3))
		self.assertEqual(by[(91, None)], (0, 0, 0))
		with self.assertRaises(frappe.ValidationError):
			reports.booking_window(PROP_A, TODAY, d(-1))

	def test_simulator_prices_each_tier_and_saves_nothing(self):
		for occ, prem, floor in ((50, 10, 0), (75, 20, 1500)):
			frappe.get_doc({"doctype": "Hurdle Rate", "property": PROP_A, "occupancy_from": occ,
			                "premium_pct": prem, "min_rate": floor}).insert(ignore_permissions=True)
		# two of four rooms sold on d(1): 50% on the books
		make_reservation(PROP_A, self.rt, d(1), d(2))
		make_reservation(PROP_A, self.rt, d(1), d(2))
		before = frappe.db.count("Hurdle Rate"), frappe.db.count("Season")
		out = rates.simulate_demand(PROP_A, self.rt, d(1), d(2))
		self.assertEqual(out["levels"], [0.0, 50.0, 75.0])
		day1, day2 = out["days"]
		self.assertEqual(day1["base"], 1000.0)
		# 0%: the card; 50%: +10%; 75%: +20% then the 1500 floor
		self.assertEqual(day1["prices"], [1000.0, 1100.0, 1500.0])
		self.assertEqual((day1["occupancy"], day1["price"]), (50.0, 1100.0))
		self.assertEqual((day2["occupancy"], day2["price"]), (0.0, 1000.0))
		self.assertEqual((frappe.db.count("Hurdle Rate"), frappe.db.count("Season")), before)

	def test_simulator_leaves_a_typed_price_alone_and_keeps_to_the_property(self):
		frappe.get_doc({"doctype": "Hurdle Rate", "property": PROP_A, "occupancy_from": 0,
		                "premium_pct": 10}).insert(ignore_permissions=True)
		rates.set_night_prices(PROP_A, [{"room_type": self.rt, "date": d(1)}], price=900)
		day = rates.simulate_demand(PROP_A, self.rt, d(1))["days"][0]
		self.assertTrue(day["typed_price"])
		self.assertEqual((day["base"], day["prices"], day["price"]), (900.0, [900.0], 900.0))
		other = make_room_type(PROP_B, "STD")
		with self.assertRaises(frappe.PermissionError):
			rates.simulate_demand(PROP_A, other, d(1))
		with self.assertRaises(frappe.ValidationError):
			rates.simulate_demand(PROP_A, self.rt, d(1), d(40))

	def test_group_performance_against_last_year(self):
		ly = str(add_years(TODAY, -1))
		from kamra.folio import post_room_night
		rooms = frappe.get_all("Room", {"property": PROP_A}, pluck="name", order_by="room_number")
		last = make_reservation(PROP_A, self.rt, ly, str(add_years(d(1), -1)), status="Checked In",
		                        room=rooms[0], agreed_rate=1000)
		post_room_night(last, ly)
		now = make_reservation(PROP_A, self.rt, TODAY, d(1), status="Checked In",
		                       room=rooms[1], agreed_rate=1500)
		post_room_night(now, TODAY)
		make_room(PROP_B, make_room_type(PROP_B, "STD"), "PB1")
		out = dashboards.portfolio_performance(TODAY, TODAY)
		self.assertEqual((out["ly_from_date"], out["ly_to_date"]), (ly, ly))
		row = next(r for r in out["properties"] if r["property"] == PROP_A)
		self.assertEqual(row["this_year"]["room_revenue"], 1500.0)
		self.assertEqual(row["this_year"]["adr"], 1500)
		self.assertEqual(row["this_year"]["occupancy_pct"], 25.0)
		self.assertEqual(row["last_year"]["adr"], 1000)
		self.assertEqual(row["change_pct"]["adr"], 50.0)
		mine = [r for r in out["properties"] if r["property"] in (PROP_A, PROP_B)]
		self.assertEqual(len(mine), 2)
		with self.assertRaises(frappe.ValidationError):
			dashboards.portfolio_performance(TODAY, d(-1))
