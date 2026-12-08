"""The all-properties Today and Reservations views (#713) show only the
properties the caller may access, and only an owner's units when filtered."""

import json

import frappe

from kamra import portfolio
from kamra.tests.audit_fixtures import (
	PROP_A,
	PROP_B,
	TODAY,
	AuditTestCase,
	d,
	ensure_user,
	make_guest,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)


class PortfolioTest(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger", "kamra.portfolio")
		self.stays = {}
		for prop, number in ((PROP_A, "PF1"), (PROP_A, "PF2"), (PROP_B, "PF3")):
			make_property(prop, business_date=TODAY)
			rt = make_room_type(prop)
			self.stays[number] = make_reservation(
				prop, rt, TODAY, d(2), room=make_room(prop, rt, number),
				guest=make_guest(f"Guest{number}"))
		# a booking with no unit yet belongs to no owner
		# (db_insert: the normal insert would auto-assign a free unit or refuse
		# for lack of one, and a setUp that raises skips tearDown's rollback)
		none = frappe.get_doc({
			"doctype": "Reservation", "property": PROP_A, "guest": make_guest("GuestNone"),
			"room_type": make_room_type(PROP_A), "status": "Confirmed",
			"check_in_date": TODAY, "check_out_date": d(2),
		})
		none.set_new_name()
		none.db_insert()
		self.stays["none"] = none
		# the same owner at both properties, holding PF1 and PF3
		owner = ensure_user("pf.owner@example.com", ["Owner"])
		for prop, number in ((PROP_A, "PF1"), (PROP_B, "PF3")):
			frappe.get_doc({
				"doctype": "Unit Owner", "owner_name": "PF Owner", "property": prop,
				"access": "Read only", "units": [{"room": self.stays[number].room}],
				"users": [{"user": owner}],
			}).insert(ignore_permissions=True)
		self.restricted = ensure_user("pf.admin.a@example.com", ["Hotel Admin"])
		if not frappe.db.exists("User Permission", {"user": self.restricted, "allow": "Property"}):
			frappe.get_doc({"doctype": "User Permission", "user": self.restricted,
			                "allow": "Property", "for_value": PROP_A}).insert(ignore_permissions=True)
		frappe.clear_cache(user=self.restricted)

	def tearDown(self):
		super().tearDown()
		frappe.clear_cache(user=self.restricted)

	def names(self, rows):
		return {r["name"] for r in rows} & {s.name for s in self.stays.values()}

	def mine(self, *numbers):
		return {self.stays[n].name for n in numbers}

	def test_unrestricted_admin_sees_all_with_property_names(self):
		rows = portfolio.today()["arrivals"]
		self.assertEqual(self.names(rows), self.mine("PF1", "PF2", "PF3", "none"))
		self.assertTrue(all(r["property_name"] for r in rows))

	def test_owner_filter_keeps_to_their_units_at_every_property(self):
		self.assertEqual(self.names(portfolio.today("PF Owner")["arrivals"]), self.mine("PF1", "PF3"))
		self.assertEqual(self.names(portfolio.reservations("PF Owner")), self.mine("PF1", "PF3"))
		self.assertEqual(portfolio.reservations("Nobody"), [])
		self.assertIn("PF Owner", portfolio.owners())

	def test_a_restricted_user_never_sees_the_other_property(self):
		frappe.set_user(self.restricted)  # nosemgrep: frappe-setuser -- the user under test
		other = self.stays["PF3"]
		for owner, own in ((None, ("PF1", "PF2", "none")), ("PF Owner", ("PF1",))):
			board = portfolio.today(owner)
			self.assertEqual(self.names(board["arrivals"]), self.mine(*own))
			rows = portfolio.reservations(owner)
			self.assertEqual(self.names(rows), self.mine(*own))
			blob = json.dumps([board, rows], default=str)
			self.assertNotIn(other.name, blob)
			self.assertNotIn("GuestPF3", blob)
		# searching for the other property's booking finds nothing
		self.assertEqual(portfolio.reservations(query=other.name), [])
		self.assertEqual(portfolio.reservations(query="GuestPF3"), [])

	def test_rooms_calendar_and_reports_follow_scope_and_owner(self):
		rm_all = portfolio.rooms("PF Owner")
		self.assertEqual({r["room_number"] for r in rm_all}, {"PF1", "PF3"})
		cal = portfolio.calendar(from_date=TODAY, days=3, owner="PF Owner")
		self.assertEqual({g["property"] for g in cal["properties"]}, {PROP_A, PROP_B})
		rep = portfolio.reports(from_date=TODAY, to_date=d(2), owner="PF Owner")
		self.assertEqual(rep["totals"]["units"], 2)
		self.assertEqual(rep["totals"]["room_nights"], 4)

		frappe.set_user(self.restricted)  # nosemgrep: frappe-setuser -- the user under test
		self.assertEqual({r["room_number"] for r in portfolio.rooms("PF Owner")}, {"PF1"})
		self.assertEqual({g["property"] for g in portfolio.calendar(owner="PF Owner")["properties"]}, {PROP_A})
		self.assertEqual(portfolio.reports(from_date=TODAY, to_date=d(2), owner="PF Owner")["totals"]["units"], 1)

	def test_roles_without_owner_access_are_refused(self):
		for role in ("Front Desk", "Owner"):
			user = ensure_user(f"pf.{role.split()[0].lower()}@example.com", [role])
			frappe.set_user(user)  # nosemgrep: frappe-setuser -- the user under test
			for call in (portfolio.owners, portfolio.today, portfolio.reservations,
			             portfolio.rooms, portfolio.calendar, portfolio.reports):
				with self.assertRaises(frappe.PermissionError):
					call()
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
