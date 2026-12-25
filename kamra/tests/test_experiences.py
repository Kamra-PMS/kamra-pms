"""Experience sessions and bookings (builds on #877).

A session refuses more people than it has places; children are priced at
the child price or go free; cancelling inside the free window costs
nothing, later or not coming costs the fee; a hotel guest's booking goes
on the room bill in the currency's own decimals; a desk limited to one
property cannot book another's session. Also the What's new tour: shown
to a user until they finish or skip it.
"""

from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import patch

import frappe
from frappe.utils import flt, get_datetime

from kamra import experiences, whats_new
from kamra.authz import act_as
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

NOW = f"{TODAY} 10:00:00"


class ExperienceBase(AuditTestCase):
	properties = (PROP_A, PROP_B)
	currency: tuple = ()
	price = 10

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger", "kamra.experiences")
		stack = ExitStack()
		stack.enter_context(patch("kamra.experiences.now_datetime", return_value=get_datetime(NOW)))
		self._stack.enter_context(stack)
		make_property(PROP_A, business_date=TODAY, **dict(self.currency))
		make_property(PROP_B, business_date=TODAY)
		rt = make_room_type(PROP_A)
		self.stay = make_reservation(
			PROP_A,
			rt,
			TODAY,
			d(2),
			status="Checked In",
			room=make_room(PROP_A, rt, "E1"),
			guest=make_guest("Tour Guest"),
		)
		self.tour = self.experience(PROP_A, "UT Reef Tour")

	def experience(self, prop, name, **extra):
		return frappe.get_doc(
			{
				"doctype": "Experience",
				"property": prop,
				"experience_name": name,
				"category": "Tour",
				"price": self.price,
				"gst_rate": 0,
				"posts_as": "Charge",
				"show_on_booking_page": 1,
				"capacity_default": 3,
				"child_price": 4,
				"cancel_hours": 24,
				"no_show_fee_percent": 50,
				"operator_commission_percent": 20,
				**extra,
			}
		).insert(ignore_permissions=True)

	def session(self, exp, starts, prop=PROP_A, **extra):
		return experiences.save_session(prop, exp.name, starts, **extra)["sessions"][0]


class ExperienceTest(ExperienceBase):
	def test_a_session_refuses_more_people_than_its_places(self):
		s = self.session(self.tour, f"{d(2)} 09:00:00")
		experiences.book(s, adults=2, who="Walk In")
		with self.assertRaisesRegex(frappe.ValidationError, "Only 1 places"):
			experiences.book(s, adults=2, who="Walk In Two")
		experiences.book(s, adults=1, who="Walk In Three")
		self.assertEqual(frappe.db.get_value("Experience Session", s, "status"), "Full")

	def test_children_pay_the_child_price_or_go_free(self):
		s = self.session(self.tour, f"{d(2)} 09:00:00", capacity=10)
		self.assertEqual(experiences.book(s, adults=2, children=1, who="Family")["amount"], 24)
		self.tour.db_set("children_free", 1)
		self.assertEqual(experiences.book(s, adults=2, children=1, who="Family Two")["amount"], 20)
		self.tour.db_set({"children_free": 0, "child_price": 0})
		self.assertEqual(experiences.book(s, adults=1, children=1, who="Family Three")["amount"], 20)

	def test_cancelling_is_free_inside_the_window_and_costs_the_fee_later(self):
		far = self.session(self.tour, f"{d(2)} 09:00:00")
		soon = self.session(self.tour, f"{TODAY} 12:00:00")
		free = experiences.cancel(experiences.book(far, adults=2, who="Early")["name"])
		self.assertEqual(free["status"], "Cancelled")
		self.assertEqual(flt(free["cancel_fee"]), 0)
		late = experiences.book(soon, adults=2, who="Late")
		late = experiences.cancel(late["name"])
		total = late["amount"] + late["tax"] + late["rounding"]
		self.assertEqual(flt(late["cancel_fee"]), flt(total / 2, 2))
		self.assertEqual(experiences.schedule(PROP_A, TODAY)[0]["left"], 3)
		# a walk-in who paid gets back all but the fee
		paid = experiences.book(soon, adults=1, who="Paid Late", pay_now=1)
		paid = experiences.cancel(paid["name"])
		self.assertEqual(
			flt(paid["refunded"]),
			flt(paid["amount"] + paid["tax"] + paid["rounding"] - paid["cancel_fee"], 2),
		)

	def test_a_no_show_puts_the_fee_on_the_room_bill(self):
		s = self.session(self.tour, f"{d(2)} 09:00:00")
		b = experiences.book(s, adults=2, reservation=self.stay.name)
		self.assertEqual(b["payment"], "Charge to room")
		self.assertEqual(charges(self.stay.name, "Misc"), [])
		gone = experiences.cancel(b["name"], no_show=1)
		self.assertEqual(gone["status"], "No Show")
		self.assertEqual(flt(gone["cancel_fee"]), 10)
		self.assertEqual([flt(c.amount) for c in charges(self.stay.name, "Misc")], [10])

	def test_the_report_splits_what_operators_are_owed(self):
		s = self.session(self.tour, f"{TODAY} 12:00:00", operator="Reef Co")
		b = experiences.book(s, adults=2, reservation=self.stay.name)
		experiences.check_in(b["name"])
		out = experiences.report(PROP_A, TODAY)
		self.assertEqual(out["total"], 20)
		self.assertEqual(out["operators"][0]["owed"], 16)
		self.assertEqual(out["operators"][0]["commission"], 4)

	def test_a_desk_limited_to_one_property_cannot_book_the_other(self):
		other = self.experience(PROP_B, "UT Other Tour")
		s = self.session(other, f"{d(2)} 09:00:00", prop=PROP_B)
		desk = ensure_user("ut.exp.desk@example.com", ["Front Desk"])
		frappe.get_doc(
			{"doctype": "User Permission", "user": desk, "allow": "Property", "for_value": PROP_A}
		).insert(ignore_permissions=True)
		frappe.clear_cache(user=desk)
		with act_as(desk), self.assertRaises(frappe.PermissionError):
			experiences.book(s, adults=1, who="Sneaky")
		with act_as(desk), self.assertRaises(frappe.PermissionError):
			experiences.schedule(PROP_B, TODAY)

	def test_an_experience_with_no_sessions_still_sells_as_an_add_on(self):
		from kamra.public_api import _public_addons

		self.assertIn(self.tour.name, [a["name"] for a in _public_addons(PROP_A)])
		self.assertEqual(experiences.public_sessions(PROP_A), [])
		s = self.session(self.tour, f"{d(1)} 09:00:00")
		self.assertEqual([x["name"] for x in experiences.public_sessions(PROP_A)], [s])


class ExperienceDinarTest(ExperienceBase):
	"""Three decimals: the room bill gets the price to the fils."""

	currency = (("currency", "KWD"), ("country", "Kuwait"))
	price = 1.255

	def test_the_room_charge_keeps_the_currencys_own_decimals(self):
		s = self.session(self.tour, f"{TODAY} 12:00:00", capacity=10)
		b = experiences.book(s, adults=2, reservation=self.stay.name)
		self.assertEqual(b["amount"], 2.51)
		experiences.check_in(b["name"])
		self.assertEqual([flt(c.amount, 3) for c in charges(self.stay.name, "Misc")], [2.51])
		child = experiences.book(s, adults=0, children=1, reservation=self.stay.name)
		self.assertEqual(child["amount"], 4)
		self.tour.db_set("child_price", 0.755)
		odd = experiences.book(s, adults=0, children=1, who="Walk In")
		self.assertEqual(odd["amount"], 0.755)


class WhatsNewTest(AuditTestCase):
	properties = ()

	def test_the_tour_shows_until_it_is_finished_or_skipped(self):
		user = ensure_user("ut.whatsnew@example.com", ["Front Desk"])
		tours = '["2.8-experiences", "later-tour"]'
		with act_as(user):
			self.assertEqual(whats_new.unseen_tours(tours), ["2.8-experiences", "later-tour"])
			whats_new.tour_done("2.8-experiences")  # Done and Skip both call this
			self.assertEqual(whats_new.unseen_tours(tours), ["later-tour"])
			whats_new.tour_done("2.8-experiences")
			self.assertEqual(whats_new.unseen_tours(tours), ["later-tour"])
		other = ensure_user("ut.whatsnew.other@example.com", ["Front Desk"])
		with act_as(other):
			self.assertEqual(whats_new.unseen_tours(tours), ["2.8-experiences", "later-tour"])
			with self.assertRaises(frappe.ValidationError):
				whats_new.tour_done("not a tour id!")
