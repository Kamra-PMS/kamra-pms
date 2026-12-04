"""Automatic check-in / check-out for rentals without a reception (#729)."""

from __future__ import annotations

from datetime import datetime

import frappe

from kamra import auto_stay, folio as folio_mod
from kamra.tests.audit_fixtures import (
	TODAY,
	YESTERDAY,
	AuditTestCase,
	d,
	guest_folio,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

PROP = "UT Auto Stay"


def at(hhmm: str) -> datetime:
	return datetime.fromisoformat(f"{TODAY} {hhmm}:00")


class AutoCheckInTestCase(AuditTestCase):
	properties = (PROP,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.checkin")
		make_property(PROP, business_date=TODAY, checkin_time="14:00:00",
		              checkout_time="11:00:00")
		self.rt = make_room_type(PROP, "STD", base_price=100)
		self.room = make_room(PROP, self.rt, "101")

	def prop(self, **kw):
		frappe.db.set_value("Property", PROP, kw)
		frappe.clear_document_cache("Property", PROP)

	def status(self, res):
		return frappe.db.get_value("Reservation", res.name, "status")

	def arrival(self, room=True, **kw):
		return make_reservation(PROP, self.rt, TODAY, d(2),
		                        room=self.room if room else None, **kw)

	def run_in(self, hhmm="14:00"):
		return auto_stay.auto_check_in_for_property(PROP, at(hhmm))

	def test_off_by_default(self):
		res = self.arrival()
		self.assertEqual(self.run_in("18:00"), [])
		self.assertEqual(self.status(res), "Confirmed")

	def test_checks_in_at_the_check_in_time_not_before(self):
		self.prop(auto_check_in=1)
		res = self.arrival()
		self.assertEqual(self.run_in("13:59"), [])
		self.assertEqual(self.status(res), "Confirmed")
		self.assertEqual(self.run_in("14:00"), [res.name])
		self.assertEqual(self.status(res), "Checked In")
		# the same side effects as the desk: guest folio, room occupied
		self.assertTrue(guest_folio(res.name))
		self.assertEqual(
			frappe.db.get_value("Room", self.room, "occupancy_status"), "Occupied")

	def test_logged_as_the_system_with_the_reason(self):
		self.prop(auto_check_in=1)
		res = self.arrival()
		self.run_in("15:00")
		row = frappe.get_all(
			"Agent Action Log",
			filters={"action_type": "auto_check_in", "reference_name": res.name},
			fields=["agent_name", "rationale"])
		self.assertEqual(len(row), 1)
		self.assertEqual(row[0].agent_name, auto_stay.AGENT)
		self.assertIn("automatic check-in", row[0].rationale)

	def test_no_room_is_not_checked_in(self):
		self.prop(auto_check_in=1)
		res = self.arrival(room=False)
		self.assertEqual(self.run_in("18:00"), [])
		self.assertEqual(self.status(res), "Confirmed")

	def test_other_dates_and_states_are_untouched(self):
		self.prop(auto_check_in=1)
		future = make_reservation(PROP, self.rt, d(1), d(3), room=self.room)
		gone = make_reservation(PROP, self.rt, YESTERDAY, d(1), room=self.room)
		self.assertEqual(self.run_in("18:00"), [])
		self.assertEqual(self.status(future), "Confirmed")
		self.assertEqual(self.status(gone), "Confirmed")

	def test_already_checked_in_is_left_alone(self):
		self.prop(auto_check_in=1)
		res = make_reservation(PROP, self.rt, TODAY, d(2), status="Checked In",
		                       room=self.room)
		self.assertEqual(self.run_in("18:00"), [])
		self.assertEqual(self.status(res), "Checked In")

	def test_missing_id_and_unpaid_balance_do_not_block(self):
		self.prop(auto_check_in=1)
		res = self.arrival()  # no advance, no ID, no registration
		self.assertEqual(self.run_in("14:00"), [res.name])
		self.assertEqual(self.status(res), "Checked In")

	def test_second_run_does_nothing(self):
		self.prop(auto_check_in=1)
		res = self.arrival()
		self.assertEqual(self.run_in("14:00"), [res.name])
		self.assertEqual(self.run_in("14:15"), [])
		self.assertEqual(frappe.db.count("Agent Action Log", {
			"action_type": "auto_check_in", "reference_name": res.name}), 1)

	# night audit ---------------------------------------------------------

	def audit_unarrived(self, **prop):
		self.prop(business_date=YESTERDAY, **prop)
		res = make_reservation(PROP, self.rt, YESTERDAY, d(1), room=self.room)
		folio_mod.run_night_audit(PROP)
		return res

	def test_audit_flags_no_shows_when_off(self):
		self.assertEqual(self.status(self.audit_unarrived()), "No Show")

	def test_audit_leaves_arrivals_when_on(self):
		self.assertEqual(
			self.status(self.audit_unarrived(auto_check_in=1)), "Confirmed")

	def test_manual_no_show_still_works_when_on(self):
		from kamra.night_audit import eod_mark_no_show
		res = self.audit_unarrived(auto_check_in=1)
		self.prop(business_date=YESTERDAY)
		eod_mark_no_show(res.name)
		self.assertEqual(self.status(res), "No Show")

	# check-out -----------------------------------------------------------

	def stay_out_today(self):
		return make_reservation(PROP, self.rt, YESTERDAY, TODAY,
		                        status="Checked In", room=self.room)

	def out(self, hhmm):
		return auto_stay.auto_check_out_for_property(PROP, at(hhmm))

	def test_check_out_off_by_default(self):
		res = self.stay_out_today()
		self.assertEqual(self.out("12:00"), [])
		self.assertEqual(self.status(res), "Checked In")

	def test_check_out_when_settled_after_the_time(self):
		self.prop(auto_check_out=1)
		res = self.stay_out_today()
		prev = frappe.flags.allow_unsettled_checkout
		frappe.flags.allow_unsettled_checkout = True  # nothing owed in this fixture
		self.addCleanup(setattr, frappe.flags, "allow_unsettled_checkout", prev)
		self.assertEqual(self.out("10:59"), [])
		self.assertEqual(self.out("11:00"), [res.name])
		self.assertEqual(self.status(res), "Checked Out")

	def test_open_balance_is_left_for_staff_and_flagged_once(self):
		self.prop(auto_check_out=1)
		res = self.stay_out_today()  # the night is posted and unpaid
		self.assertEqual(self.out("12:00"), [])
		self.assertEqual(self.out("12:15"), [])
		self.assertEqual(self.status(res), "Checked In")
		self.assertEqual(frappe.db.count("Agent Action Log", {
			"action_type": "auto_check_out_skipped",
			"reference_name": res.name}), 1)
