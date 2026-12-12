"""Occupancy prices per night, and the cut-off and max advance restrictions.

* A night's own one-guest and extra-adult prices (Night Occupancy Price, set
  from the Rate calendar) replace the room type's for that night only, in the
  quote, under a price typed in the calendar too, and for each occupancy a
  Channex rate plan sells.
* Cut-off (hours before check-in time) and max advance (days) refuse a new
  booking from the booking page, an API key or an agent; the desk books with
  a warning. A stay already booked is not refused when only its type moves.
* The Rate calendar sets every stay restriction for picked nights, and the
  channel push carries Channex's min / max advance.

Room card: base 1,000 for two adults, one guest 800, each extra adult 300,
up to three adults. Check-in time 14:00.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from unittest.mock import patch

import frappe

from kamra import channel_ari, pricing, rates
from kamra.tests.audit_fixtures import TODAY, AuditTestCase, d, make_guest, make_property, make_room_type

P = "UT Occupancy Lead"


def unbind() -> None:
	try:
		del frappe.local.request
	except AttributeError:
		pass  # no request bound


def at_clock(when: str):
	return patch("kamra.no_show.property_now", return_value=datetime.fromisoformat(when))


class OccupancyLeadTimeTestCase(AuditTestCase):
	properties = (P,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.business_date")
		make_property(P, business_date=TODAY, checkin_time="14:00:00")
		self.rt = make_room_type(P, "OCC", base_price=1000, base_occupancy=2,
		                         single_occupancy_price=800, extra_adult_price=300)
		self.night = lambda day: [{"room_type": self.rt, "date": day}]

	def total(self, ci, co, adults, **kw):
		return Decimal(str(pricing.quote(P, self.rt, ci, co, adults, 0, **kw)["room_total"]))

	def rule(self, **kw):
		return frappe.get_doc({"doctype": "Rate Restriction", "property": P, "room_type": self.rt,
		                       "restriction_name": "UT lead", "start_date": d(0), "end_date": d(60),
		                       **kw}).insert(ignore_permissions=True)

	# -- occupancy prices per night ------------------------------------------

	def test_night_occupancy_replaces_the_room_types_for_that_night_only(self):
		rates.set_night_occupancy(P, self.night(d(5)), single_occupancy_price=700, extra_adult_price=450)
		self.assertEqual(self.total(d(5), d(6), 1), 700)
		self.assertEqual(self.total(d(5), d(6), 2), 1000)  # base occupancy: the room price
		self.assertEqual(self.total(d(5), d(6), 3), 1450)
		self.assertEqual(self.total(d(6), d(7), 1), 800)  # the next night: the room type's
		self.assertEqual(self.total(d(6), d(7), 3), 1300)
		self.assertEqual(self.total(d(5), d(7), 3), 1450 + 1300)

	def test_blank_keeps_the_room_types_and_both_blank_removes_the_night(self):
		rates.set_night_occupancy(P, self.night(d(5)), extra_adult_price=450)
		self.assertEqual(self.total(d(5), d(6), 1), 800)
		self.assertEqual(self.total(d(5), d(6), 3), 1450)
		rates.set_night_occupancy(P, self.night(d(5)))
		self.assertFalse(frappe.db.exists("Night Occupancy Price", {"room_type": self.rt}))
		self.assertEqual(self.total(d(5), d(6), 3), 1300)

	def test_a_typed_night_price_keeps_the_nights_occupancy_prices(self):
		rates.set_night_prices(P, self.night(d(5)), price=1200)
		self.assertEqual(self.total(d(5), d(6), 1), 1200)  # no one-guest price of its own
		rates.set_night_occupancy(P, self.night(d(5)), single_occupancy_price=900, extra_adult_price=500)
		self.assertEqual(self.total(d(5), d(6), 1), 900)
		self.assertEqual(self.total(d(5), d(6), 3), 1700)

	def test_the_calendar_shows_the_nights_own_prices(self):
		rates.set_night_occupancy(P, self.night(d(1)), single_occupancy_price=650)
		cal = rates.rate_calendar(P, from_date=d(0), days=3)
		row = next(r for r in cal["room_types"] if r["room_type"] == self.rt)
		self.assertEqual(row["single_occupancy_price"], 800)
		self.assertEqual([n["occupancy_prices"] for n in row["nights"]],
		                 [{}, {"single_occupancy_price": 650.0}, {}])

	def test_occupancy_prices_are_checked(self):
		with self.assertRaises(frappe.ValidationError):
			rates.set_night_occupancy(P, self.night(d(5)), single_occupancy_price="-5")
		with self.assertRaises(frappe.ValidationError):
			rates.set_night_occupancy(P, self.night(d(-3)), single_occupancy_price=500)  # before the business date

	def test_channex_gets_a_price_per_occupancy_it_sells(self):
		rates.set_night_occupancy(P, self.night(d(5)), single_occupancy_price=700)
		mapping = frappe._dict(room_type=self.rt, rate_plan=None, occupancies="2,1")
		got = channel_ari._night_rates(P, mapping, d(5))
		self.assertEqual(got, [{"occupancy": 1, "rate": Decimal("700.00")},
		                       {"occupancy": 2, "rate": Decimal("1000.00")}])
		one = frappe._dict(room_type=self.rt, rate_plan=None, occupancies="2")
		self.assertEqual(channel_ari._night_rates(P, one, d(5)), Decimal("1000.00"))
		self.assertEqual(channel_ari._canon(got), [{"occupancy": 1, "rate": "700.00"},
		                                           {"occupancy": 2, "rate": "1000.00"}])

	# -- cut-off and max advance ---------------------------------------------

	def test_cut_off_counts_hours_to_check_in_time(self):
		self.rule(cut_off_hours=24)
		# arrival d(5) 14:00: 24 hours ahead is d(4) 14:00
		with at_clock(f"{d(4)} 13:59"):
			self.assertEqual(self.total(d(5), d(6), 2), 1000)
		with at_clock(f"{d(4)} 14:01"):
			with self.assertRaisesRegex(frappe.ValidationError, "close 24 hours before arrival"):
				self.total(d(5), d(6), 2)
			# the channel sync and stays already on the books are not refused
			self.total(d(5), d(6), 2, check_restrictions=False)

	def test_max_advance_counts_days_from_the_propertys_today(self):
		self.rule(max_advance_days=30)
		with at_clock(f"{d(0)} 09:00"):
			self.assertEqual(self.total(d(30), d(31), 2), 1000)
			with self.assertRaisesRegex(frappe.ValidationError, "open 30 days before arrival"):
				self.total(d(31), d(32), 2)

	def test_the_desk_books_past_them_with_a_warning(self):
		self.rule(cut_off_hours=48)
		with at_clock(f"{d(4)} 20:00"), self.as_desk():
			q = pricing.quote(P, self.rt, d(5), d(6), 2, 0)
			self.assertIn("close 48 hours", q["restriction_warning"])
			self.booking(d(5)).insert(ignore_permissions=True)
		with at_clock(f"{d(4)} 20:00"), self.as_desk(header="token k:s"):
			# an API key is not the desk
			with self.assertRaisesRegex(frappe.ValidationError, "close 48 hours"):
				self.booking(d(5)).insert(ignore_permissions=True)
		with at_clock(f"{d(4)} 20:00"), self.as_desk():
			frappe.flags.kamra_agent_call = "MCP"
			try:
				with self.assertRaisesRegex(frappe.ValidationError, "close 48 hours"):
					pricing.quote(P, self.rt, d(5), d(6), 2, 0)
			finally:
				frappe.flags.kamra_agent_call = None

	def test_a_booked_stay_is_not_refused_when_only_its_type_moves(self):
		other = make_room_type(P, "OC2", base_price=900)
		res = self.booking(d(5)).insert(ignore_permissions=True)
		self.rule(cut_off_hours=72)
		with at_clock(f"{d(4)} 09:00"):
			res.room_type = other  # the rule is on the first type: moving off it
			res.save(ignore_permissions=True)  # no refusal
			res.room_type, res.check_in_date, res.check_out_date = self.rt, d(6), d(7)
			with self.assertRaisesRegex(frappe.ValidationError, "close 72 hours"):
				res.save(ignore_permissions=True)

	def as_desk(self, header=None):
		"""A browser request from a signed-in member of staff."""
		test = self

		class Desk:
			def __enter__(self):
				frappe.local.request = object()
				self.p = patch("frappe.get_request_header",
				               side_effect=lambda k, *a: header if k == "Authorization" else None)
				self.p.start()
				test.addCleanup(unbind)

			def __exit__(self, *exc):
				self.p.stop()
				unbind()
		return Desk()

	def booking(self, day):
		return frappe.get_doc({"doctype": "Reservation", "property": P, "room_type": self.rt,
		                       "guest": make_guest(), "status": "Confirmed", "check_in_date": day,
		                       "check_out_date": str(frappe.utils.add_days(day, 1)), "adults": 2,
		                       "children": 0, "auto_price": 1})

	# -- the calendar's restrictions and the channel push ---------------------

	def test_the_calendar_sets_and_takes_back_a_nights_restrictions(self):
		out = rates.set_night_restrictions(P, self.night(d(5)) + self.night(d(6)),
		                                   min_nights=2, cut_off_hours=12, max_advance_days=90)
		self.assertEqual(out["saved"], 2)
		cal = rates.rate_calendar(P, from_date=d(5), days=1)
		rule = next(r for r in cal["room_types"] if r["room_type"] == self.rt)["nights"][0]["restrictions"][0]
		self.assertEqual((rule["min_nights"], rule["cut_off_hours"], rule["max_advance_days"], rule["calendar"]),
		                 (2, 12, 90, True))
		# set again: replaced, not added
		rates.set_night_restrictions(P, self.night(d(5)), stop_sell=1)
		rules = pricing.restriction_rules(P, self.rt, None, d(5), d(5))
		self.assertEqual([(r.stop_sell, r.min_nights) for r in rules], [(1, 0)])
		rates.set_night_restrictions(P, self.night(d(5)) + self.night(d(6)))
		self.assertFalse(pricing.restriction_rules(P, self.rt, None, d(5), d(6)))
		with self.assertRaises(frappe.ValidationError):
			rates.set_night_restrictions(P, self.night(d(5)), cut_off_hours=-1)

	def test_a_rule_of_only_a_cut_off_or_max_advance_is_valid(self):
		self.rule(cut_off_hours=6)
		self.rule(max_advance_days=200)

	def test_channex_gets_min_and_max_advance(self):
		day = pricing.day_restrictions([frappe._dict(
			start_date=d(0), end_date=d(9), days_of_week=None, min_nights=0, max_nights=0,
			closed_to_arrival=0, closed_to_departure=0, stop_sell=0, cut_off_hours=30,
			max_advance_days=0)], d(3))
		cell = channel_ari._restriction_day(Decimal("100"), day, lead_time=True)
		self.assertEqual((cell["availability_offset"], cell["max_availability"]),
		                 (2, channel_ari.ARI_MAX_DAYS))  # 30 hours: two whole days, never less
		self.assertNotIn("availability_offset", channel_ari._restriction_day(Decimal("100"), day))
