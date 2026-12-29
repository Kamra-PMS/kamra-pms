"""The activity log is searched on the server: words, person and dates narrow the
whole ledger, and a bill's rows are found through the booking they belong to."""

from __future__ import annotations

import frappe

from kamra.agents_api import activity_feed, activity_people, sign_in_people, staff_sign_ins
from kamra.tests.audit_fixtures import (
	PROP_A,
	PROP_B,
	AuditTestCase,
	d,
	ensure_user,
	make_guest,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

DESK = "ut.activity.dewi@test.local"
OTHER = "ut.activity.rudi@test.local"
AGENT = "UT Night Robot"


class ActivitySearchTestCase(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		for prop in self.properties:
			make_property(prop)
		ensure_user(DESK, ["Front Desk"])
		ensure_user(OTHER, ["Front Desk"])
		rt = make_room_type(PROP_A)
		self.room = make_room(PROP_A, rt, "7305")
		self.res = make_reservation(PROP_A, rt, d(0), d(2), room=self.room,
		                            guest=make_guest("Zitarahma"))
		self.folio = self.bare("Folio", reservation=self.res.name, property=PROP_A)
		self.checkin = self.log("check_in", "Reservation", self.res.name,
		                        "Zitarahma into 7305", at="2031-03-10 23:59:59")
		self.payment = self.log("folio_payment", "Folio", self.folio, "Payment 450 by QRIS",
		                        actor=OTHER, at="2031-03-11 00:00:00")
		self.audit = self.log("night_audit", None, None, "Posted 100% of 2 room nights",
		                      agent=AGENT, at="2031-03-12 02:00:00")
		self.elsewhere = self.log("check_in", None, None, "Zitarahma into 9", prop=PROP_B,
		                          actor=OTHER, at="2031-03-11 10:00:00")

	def bare(self, doctype, **values):
		row = frappe.new_doc(doctype)
		row.update({"name": f"UT-ACT-{frappe.generate_hash(length=8)}", **values})
		row.db_insert()
		return row.name

	def log(self, action, doctype, name, why, prop=PROP_A, actor=DESK, agent=None, at=None):
		row = self.bare("Agent Action Log", action_type=action, reference_doctype=doctype,
		                reference_name=name, rationale=why, property=prop, actor=actor,
		                agent_name=agent, approval_status="Executed")
		frappe.db.set_value("Agent Action Log", row, "creation", at, update_modified=False)
		return row

	def found(self, **kw):
		mine = {self.checkin, self.payment, self.audit, self.elsewhere}
		return {r["name"] for r in activity_feed(PROP_A, limit=200, **kw)} & mine

	def test_no_filter_shows_the_property_only(self):
		self.assertEqual(self.found(), {self.checkin, self.payment, self.audit})

	def test_booking_guest_and_room_also_find_the_bill(self):
		for q in (self.res.name, self.res.name.lower(), "zitarahma", "7305", "room 7305"):
			self.assertEqual(self.found(q=q), {self.checkin, self.payment}, q)

	def test_every_word_must_match_in_any_order(self):
		self.assertEqual(self.found(q="zitarahma  check in"), {self.checkin})
		self.assertEqual(self.found(q="qris zitarahma"), {self.payment})
		self.assertEqual(self.found(q="zitarahma nosuchword"), set())

	def test_searches_who_bill_number_and_status(self):
		self.assertEqual(self.found(q="activity.rudi"), {self.payment})
		self.assertEqual(self.found(q="night robot"), {self.audit})
		self.assertEqual(self.found(q=self.folio), {self.payment})
		self.assertEqual(self.found(q="executed 7305"), {self.checkin, self.payment})

	def test_wildcards_and_quotes_are_plain_text(self):
		self.assertEqual(self.found(q="100%"), {self.audit})
		self.assertEqual(self.found(q="7_05"), set())
		self.assertEqual(self.found(q="' OR 1=1 -- "), set())
		self.assertEqual(self.found(q="\\"), set())

	def test_dates_include_both_whole_days(self):
		self.assertEqual(self.found(from_date="2031-03-11", to_date="2031-03-11"), {self.payment})
		self.assertEqual(self.found(to_date="2031-03-10"), {self.checkin})
		self.assertEqual(self.found(from_date="2031-03-12"), {self.audit})

	def test_person_and_kind(self):
		self.assertEqual(self.found(actor=DESK), {self.checkin})
		self.assertEqual(self.found(agent_name=AGENT), {self.audit})
		self.assertEqual(self.found(actor_kind="human", q="7305", actor=OTHER,
		                            from_date="2031-03-11"), {self.payment})

	def test_row_carries_its_booking(self):
		row = next(r for r in activity_feed(PROP_A, limit=200) if r["name"] == self.payment)
		self.assertEqual((row["booking"], row["booking_guest"], row["booking_room"]),
		                 (self.res.name, self.res.guest_name, "7305"))
		audit = next(r for r in activity_feed(PROP_A, limit=200) if r["name"] == self.audit)
		self.assertIsNone(audit["booking"])

	def test_people_are_those_in_this_property_log(self):
		people = activity_people(PROP_A)
		self.assertLessEqual({DESK, OTHER}, {p["actor"] for p in people if p["actor"]})
		self.assertIn(AGENT, {p["agent_name"] for p in people})
		# the robot ran as DESK: that alone must not list a person twice
		self.assertEqual(len(people), len({(p["actor"], p["agent_name"]) for p in people}))
		self.assertNotIn(DESK, {p["actor"] for p in activity_people(PROP_B)})

	def test_sign_ins_search_person_and_dates(self):
		def sign(user, op, status, at):
			row = self.bare("Activity Log", operation=op, status=status, user=user,
			                full_name=user.split("@")[0], subject=op)
			frappe.db.set_value("Activity Log", row, "creation", at, update_modified=False)
			return row
		a = sign(DESK, "Login", "Success", "2031-03-10 08:00:00")
		b = sign(DESK, "Logout", "Success", "2031-03-11 17:00:00")
		c = sign(OTHER, "Login", "Failed", "2031-03-11 23:59:59")

		def found(**kw):
			return {r["name"] for r in staff_sign_ins(PROP_A, limit=200, **kw)} & {a, b, c}
		self.assertEqual(found(), {a, b, c})
		self.assertEqual(found(q="dewi"), {a, b})
		self.assertEqual(found(q="signed in"), {a})
		self.assertEqual(found(q="failed"), {c})
		self.assertEqual(found(user=DESK, from_date="2031-03-11"), {b})
		self.assertEqual(found(from_date="2031-03-11", to_date="2031-03-11"), {b, c})
		self.assertLessEqual({DESK, OTHER}, {p["user"] for p in sign_in_people(PROP_A)})
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- test: a role without view_sign_ins
		self.assertRaises(frappe.PermissionError, sign_in_people, PROP_A)
