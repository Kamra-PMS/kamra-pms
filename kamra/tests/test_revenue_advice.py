"""Cancellation risk, overbooking level and group pickup forecast (#557)."""

from __future__ import annotations

import frappe

from kamra import revenue_advice as advice
from kamra.mcp_tools import BY_NAME
from kamra.tests.audit_fixtures import (
	TODAY,
	AuditTestCase,
	d,
	ensure_user,
	make_guest,
	make_property,
	make_room,
	make_room_type,
)

PROP = "UT Advice"
OTHER = "UT Advice Other"
REVENUE = "ut.advice.revenue@test.local"
HOUSEKEEPING = "ut.advice.hk@test.local"
WATCHED = ("Reservation", "Room Type", "Group Booking", "Group Room Block")


def _row(doctype: str, creation: str | None = None, **values) -> str:
	"""A record as history left it, without today's booking rules."""
	doc = frappe.get_doc({"doctype": doctype, **values})
	doc.set("name", values.get("name") or frappe.generate_hash(length=12))
	doc.creation = creation
	doc.db_insert()
	return doc.name


class AdviceTestCase(AuditTestCase):
	properties = (PROP, OTHER)

	def setUp(self):
		super().setUp()
		make_property(PROP, business_date=TODAY, overbooking_pct=0)
		self.rt = make_room_type(PROP, "STD", base_price=1000)
		for n in range(10):
			make_room(PROP, self.rt, f"A{n}")
		self.guest = make_guest("UT Advice Regular")

	def stay(self, arrival: int, status="Checked Out", made=-20, gone=None, nights=2, paid=None, **values):
		"""A booking arriving `arrival` days from today, made `made` days and
		cancelled `gone` days from its arrival. `paid` is [(day, amount)]."""
		values = {"guest": frappe.generate_hash(length=8), "source": "Website", **values}
		name = _row(
			"Reservation",
			creation=f"{d(arrival + made)} 10:00:00",
			property=values.pop("property", PROP),
			room_type=values.pop("room_type", self.rt),
			status=status,
			check_in_date=d(arrival),
			check_out_date=d(arrival + nights),
			cancelled_on=f"{d(arrival + gone)} 12:00:00" if gone is not None else None,
			**values,
		)
		if paid:
			folio = _row("Folio", property=PROP, reservation=name, folio_type="Guest")
			for day, amount in paid:
				_row(
					"Folio Payment",
					parent=folio,
					parenttype="Folio",
					parentfield="payments",
					posting_date=d(arrival + day),
					amount=amount,
					payment_kind="Advance" if amount > 0 else "Refund",
				)
		return name

	def history(self, kept=48, lost=12, **values):
		"""`kept` stays that came and `lost` cancelled 3 days before arrival."""
		for i in range(kept):
			self.stay(-10 - i, **values)
		for i in range(lost):
			self.stay(-10 - i, "Cancelled", gone=-3, **values)

	def risk(self, name: str) -> dict:
		return advice.cancellation_risk(PROP, reservation=name)["bookings"][0]

	def factor(self, row: dict, key: str) -> dict:
		return next(f for f in row["factors"] if f["factor"] == key)

	# cancellation risk ------------------------------------------------------

	def test_too_little_history_gives_no_score_and_says_so(self):
		self.history(kept=advice.MIN_BOOKINGS - 1, lost=0)
		row = self.risk(self.stay(5, "Confirmed"))
		self.assertFalse(row["calibrated"])
		self.assertIsNone(row["score"])
		self.assertIn(f"{advice.MIN_BOOKINGS - 1} of the {advice.MIN_BOOKINGS}", row["reason"])

	def test_the_score_follows_the_propertys_own_rate(self):
		self.history()
		row = self.risk(self.stay(5, "Confirmed"))
		self.assertTrue(row["calibrated"])
		self.assertEqual((row["bookings"], row["usual"]), (60, 20))
		self.assertAlmostEqual(row["score"], 20, delta=2)

	def test_a_booking_is_compared_at_the_same_point_before_arrival(self):
		"""Cancelled 3 days out: it says nothing about a booking 2 days out."""
		self.history(kept=52, lost=12)
		row = self.risk(self.stay(2, "Confirmed"))
		self.assertEqual(row["bookings"], 52)
		self.assertLess(row["usual"], 3)
		# and a booking made 1 day out was not on the books 5 days out
		for i in range(20):
			self.stay(-10 - i, "No Show", made=-1)
		self.assertEqual(self.risk(self.stay(5, "Confirmed"))["bookings"], 64)

	def test_each_factor_moves_the_score_and_is_named(self):
		self.history(kept=60, lost=2, channel="Direct")
		self.history(kept=30, lost=28, channel="Portal")
		direct = self.risk(self.stay(5, "Confirmed", channel="Direct"))
		portal = self.risk(self.stay(5, "Confirmed", channel="Portal"))
		self.assertLess(direct["score"], direct["usual"])
		self.assertGreater(portal["score"], portal["usual"])
		self.assertIn("Raises the risk: booked through Portal (28 of 58 lost)", portal["reason"])
		self.assertIn("Lowers the risk: booked through Direct (2 of 62 lost)", direct["reason"])

	def test_a_refunded_cancellation_still_had_its_deposit(self):
		"""The refund came after the cancellation: 5 days out the deposit was in."""
		self.history(kept=40, lost=0)
		for i in range(20):
			self.stay(-10 - i, "Cancelled", gone=-3, paid=[(-15, 500), (-3, -500)])
		paid = self.risk(self.stay(5, "Confirmed", paid=[(-10, 500)]))
		self.assertEqual(self.factor(paid, "deposit")["value"], "paid")
		self.assertEqual(
			(self.factor(paid, "deposit")["lost"], self.factor(paid, "deposit")["bookings"]), (20, 20)
		)
		unpaid = self.risk(self.stay(5, "Confirmed"))
		self.assertEqual(self.factor(unpaid, "deposit")["lost"], 0)
		self.assertGreater(paid["score"], unpaid["score"])

	def test_a_deposit_given_back_in_full_is_no_deposit(self):
		"""0.1 + 0.2 - 0.3 is not 0 in floats; a dinar's 0.001 is still money."""
		self.history()
		back = self.risk(self.stay(5, "Confirmed", paid=[(-10, 0.1), (-9, 0.2), (-8, -0.3)]))
		self.assertEqual(self.factor(back, "deposit")["value"], "none")
		fil = self.risk(self.stay(5, "Confirmed", paid=[(-10, 0.1), (-9, -0.099)]))
		self.assertEqual(self.factor(fil, "deposit")["value"], "paid")

	def test_guest_history_counts_only_what_was_known(self):
		self.history()
		came = self.stay(5, "Confirmed", guest="UT-REG")
		self.stay(-40, guest="UT-REG")
		self.assertEqual(self.factor(self.risk(came), "guest_history")["value"], "stayed")
		self.stay(-30, "No Show", guest="UT-REG")
		self.assertEqual(self.factor(self.risk(came), "guest_history")["value"], "lost")
		# their first stay had no record to go by, whatever happened since
		history = advice._History(PROP)
		first = next(r for r in history.past if r.guest == "UT-REG" and r.status == "Checked Out")
		self.assertEqual(history.factors(first, history.today)["guest_history"], "new")

	def test_what_was_never_a_booking_teaches_nothing(self):
		self.history()
		self.stay(-10, "Cancelled", gone=-3, cancellation_reason="Duplicate booking")
		self.stay(-10, "Cancelled", gone=-3, cancellation_note=advice.HOLD_EXPIRY_NOTE)
		self.stay(-10, "Cancelled", gone=-3, hold_expires_on=f"{d(-20)} 10:00:00")
		self.stay(-10, "Cancelled")  # no cancellation date: from an old import
		self.stay(-10, "Confirmed")  # not checked in, not a no-show: undecided
		self.stay(-10, property=OTHER)
		self.assertEqual(self.risk(self.stay(5, "Confirmed"))["bookings"], 60)

	def test_a_stay_that_was_never_confirmed_is_not_a_lost_booking(self):
		"""A waitlist place given up, a request the hotel declined, a hold let go."""
		self.history()
		for i, was in enumerate(("Waitlist", "Requested", "Held", "Confirmed")):
			res = frappe.get_doc("Reservation", self.stay(-10 - i, was, guest=self.guest))
			res.status = "Cancelled"
			res.cancelled_on = f"{d(-13 - i)} 12:00:00"
			frappe.flags.kamra_cancelling = True
			try:
				res.save(ignore_version=False)  # tests leave out the change log by default
			finally:
				frappe.flags.kamra_cancelling = False
		# only the confirmed one joins the 60
		row = self.risk(self.stay(5, "Confirmed"))
		self.assertEqual((row["bookings"], self.factor(row, "guest_history")["value"]), (61, "new"))

	def test_the_list_is_bounded_and_ranked(self):
		self.history(kept=60, lost=2, channel="Direct")
		self.history(kept=30, lost=28, channel="Portal")
		safe = self.stay(3, "Confirmed", channel="Direct")
		risky = self.stay(6, "Confirmed", channel="Portal")
		self.stay(7, "Confirmed")
		self.stay(1, "Cancelled", gone=-1)
		rows = advice.cancellation_risk(PROP, days=7)["bookings"]
		self.assertEqual([r["reservation"] for r in rows], [risky, safe])
		with self.assertRaises(frappe.ValidationError):
			advice.cancellation_risk(OTHER, reservation=safe)

	# overbooking level ------------------------------------------------------

	def test_rooms_likely_lost_keeps_to_the_walk_risk(self):
		self.assertEqual(advice.rooms_likely_lost([], 0.05), 0)
		self.assertEqual(advice.rooms_likely_lost([0.2], 0.05), 0)
		self.assertEqual(advice.rooms_likely_lost([0.96, 0.1], 0.05), 1)
		# 40 bookings at 20%: 8 expected; P(3 or fewer) = 2.8%, P(4 or fewer) = 7.6%
		self.assertEqual(advice.rooms_likely_lost([0.2] * 40, 0.05), 4)
		self.assertEqual(advice.rooms_likely_lost([0.2] * 40, 0.10), 5)

	def night(self, day: int = 5, **kw) -> dict:
		rows = advice.overbooking_level(PROP, days=day + 1, **kw)["nights"]
		return next(r for r in rows if r["date"] == d(day))

	def test_overbooking_never_passes_the_allowance(self):
		self.history(kept=30, lost=30)
		for _i in range(10):
			self.stay(5, "Confirmed")
		row = self.night()
		self.assertEqual((row["rooms"], row["on_books"], row["allowance"]), (10, 10, 0))
		self.assertGreaterEqual(row["likely_lost"], 2)
		self.assertEqual(row["safe_over"], 0)
		self.assertIn("caps it at 0", row["reason"])
		frappe.db.set_value("Property", PROP, "overbooking_pct", 10)
		self.assertEqual(self.night()["safe_over"], 1)
		frappe.db.set_value("Property", PROP, "overbooking_pct", 50)
		self.assertEqual(self.night()["safe_over"], row["likely_lost"])
		self.assertGreaterEqual(self.night(walk_risk=20)["safe_over"], row["likely_lost"])
		with self.assertRaises(frappe.ValidationError):
			advice.overbooking_level(PROP, walk_risk=50)

	def test_a_short_history_gives_a_lower_level(self):
		"""The same rate, from 60 bookings and then from 360."""
		self.history(kept=30, lost=30)
		for _i in range(20):
			self.stay(5, "Confirmed")
		short = self.night()
		self.history(kept=150, lost=150)
		long = self.night()
		self.assertEqual((short["expected_lost"], long["expected_lost"]), (10, 10))
		self.assertLess(short["likely_lost"], long["likely_lost"])

	def test_rooms_that_come_or_go_together_are_no_cushion(self):
		self.history(kept=30, lost=30)
		for _i in range(4):
			self.stay(5, "Confirmed", group_booking="UT-GROUP")
			self.stay(5, "Confirmed", itinerary="UT-TRIP")
			self.stay(5, "Confirmed", guest="UT-FAMILY")
			self.stay(4, "Checked In", nights=3)
			self.stay(5, "Held")
		row = self.night()
		self.assertEqual((row["on_books"], row["expected_lost"], row["likely_lost"]), (20, 0, 0))

	def test_overbooking_says_when_history_is_thin(self):
		self.stay(5, "Confirmed")
		row = self.night()
		self.assertFalse(row["calibrated"])
		self.assertEqual((row["unscored"], row["safe_over"]), (1, 0))
		self.assertIn("Not enough history", row["reason"])

	# group pickup -----------------------------------------------------------

	def group(self, arrival: int, blocked=10, early=4, late=0, cutoff=-7, nightly=None, **values) -> str:
		"""A group with `early` rooms picked up 30 days before arrival and
		`late` ones 10 days before it."""
		upcoming = arrival > 0
		name = _row(
			"Group Booking",
			creation=f"{d(arrival - 60)} 10:00:00",
			property=PROP,
			group_name=f"UT Group {arrival}",
			status=values.pop("status", "Confirmed"),
			check_in_date=d(arrival),
			check_out_date=d(arrival + 2),
			cutoff_date=d(arrival + cutoff),
			**values,
		)
		_row(
			"Group Room Block",
			parent=name,
			parenttype="Group Booking",
			parentfield="blocks",
			idx=1,
			room_type=self.rt,
			rooms_blocked=blocked,
			nightly_counts=nightly,
		)
		status = "Confirmed" if upcoming else "Checked Out"
		for i in range(early + late):
			self.stay(arrival, status, made=-30 if i < early else -10, group_booking=name)
		return name

	def forecast(self, name: str) -> dict:
		return advice.group_pickup_forecast(PROP, name)["blocks"][0]

	def test_group_forecast_learns_from_the_same_days_before_the_cutoff(self):
		# 13 days before the cutoff each had 6 rooms open, and picked up 3 more
		for i in range(5):
			self.group(-30 - 10 * i, early=4, late=3)
		row = self.forecast(self.group(20))
		self.assertEqual((row["days_to_cutoff"], row["past_groups"]), (13, 5))
		self.assertEqual((row["blocked"], row["picked_up"], row["late_pickup"]), (20, 8, 50))
		self.assertEqual((row["expected"], row["release_rooms"]), (14, 3))
		self.assertIn("5 past groups filled 50%", row["reason"])
		# the day before its cutoff nothing more came to the others
		row = self.forecast(self.group(8))
		self.assertEqual((row["days_to_cutoff"], row["late_pickup"], row["release_rooms"]), (1, 0, 6))

	def test_group_forecast_ignores_what_came_after_the_cutoff(self):
		for i in range(5):
			name = self.group(-30 - 10 * i)
			self.stay(-30 - 10 * i, made=-2, group_booking=name)
			self.stay(-30 - 10 * i, "Cancelled", made=-30, gone=-20, group_booking=name)
		self.assertEqual(self.forecast(self.group(8))["late_pickup"], 0)

	def test_group_forecast_reads_rooms_per_night(self):
		for i in range(5):
			self.group(-30 - 10 * i)
		name = self.group(8, blocked=10, nightly=frappe.as_json({d(8): 10, d(9): 5}))
		row = self.forecast(name)
		self.assertEqual((row["blocked"], row["picked_up"], row["release_rooms"]), (15, 8, 1))

	def test_group_forecast_says_when_history_is_thin(self):
		for i in range(4):
			self.group(-30 - 10 * i)
		self.group(-80, status="Cancelled")
		row = self.forecast(self.group(20))
		self.assertEqual((row["calibrated"], row["expected"], row["release_rooms"]), (False, None, 0))
		self.assertIn("4 of the 5 past groups", row["reason"])
		released = self.group(25, released_on=f"{TODAY} 08:00:00")
		with self.assertRaises(frappe.ValidationError):
			self.forecast(released)

	# all of them ------------------------------------------------------------

	def snapshot(self) -> dict:
		return {t: frappe.get_all(t, fields=["name", "modified"], order_by="name asc") for t in WATCHED}

	def test_roles_and_read_only(self):
		self.history()
		self.stay(5, "Confirmed")
		self.group(20)
		before = self.snapshot()
		calls = (
			advice.cancellation_risk,
			advice.overbooking_level,
			advice.group_pickup_forecast,
		)
		ensure_user(REVENUE, ["Revenue Manager"])
		ensure_user(HOUSEKEEPING, ["Housekeeping"])
		frappe.set_user(REVENUE)  # nosemgrep: frappe-setuser -- test fixture
		for call in calls:
			call(PROP)
		frappe.set_user(HOUSEKEEPING)  # nosemgrep: frappe-setuser -- test fixture
		for call in calls:
			with self.assertRaises(frappe.PermissionError):
				call(PROP)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		self.assertEqual(before, self.snapshot())
		for call in calls:
			tool = BY_NAME[call.__name__]
			self.assertFalse(tool.mutating)
			self.assertEqual(tool.dotted, f"revenue_advice.{call.__name__}")
