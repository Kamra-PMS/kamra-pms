"""A Hotel Admin limited to one property stays inside it (security audit run 1).

Staff & access, unit-owner logins, and the guest privacy actions must not
let a property-limited admin reach another property's people or records.
"""

from __future__ import annotations

import json

import frappe

from kamra import authz, owners, privacy, staff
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

ADMIN = "ut.sec.ha@example.com"


class RestrictedAdminTest(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		make_property(PROP_A, business_date=TODAY)
		make_property(PROP_B, business_date=TODAY)
		self.rt_a = make_room_type(PROP_A)
		self.rt_b = make_room_type(PROP_B)
		self.room_a = make_room(PROP_A, self.rt_a, "SA1")
		ensure_user(ADMIN, ["Hotel Admin"])
		frappe.db.delete("User Permission", {"user": ADMIN})
		frappe.get_doc({"doctype": "User Permission", "user": ADMIN, "allow": "Property",
		                "for_value": PROP_A}).insert(ignore_permissions=True)
		frappe.clear_cache(user=ADMIN)

	def as_admin(self):
		frappe.set_user(ADMIN)  # nosemgrep: frappe-setuser -- test fixture

	def shared_guest(self):
		g = make_guest("Asha")
		a = make_reservation(PROP_A, self.rt_a, TODAY, d(2), guest=g)
		b = make_reservation(PROP_B, self.rt_b, TODAY, d(2), guest=g)
		return g, a.name, b.name

	def test_empty_property_list_does_not_make_staff_unrestricted(self):
		self.as_admin()
		with self.assertRaises(frappe.PermissionError):
			staff.save_staff(property=PROP_A, email="ut.sec.new@example.com",
			                 full_name="New Person", roles=json.dumps(["Hotel Admin"]),
			                 properties="[]")
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- read back the result
		self.assertFalse(frappe.db.exists("User", "ut.sec.new@example.com"))

	def test_owner_record_does_not_rescope_an_it_admin(self):
		it = ensure_user("ut.sec.it@example.com", ["System Manager"])
		frappe.db.delete("User Permission", {"user": it})
		self.as_admin()
		owners.save_owner(PROP_A, "North wing", [self.room_a], [it])
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- read back the result
		self.assertIsNone(authz.restricted_properties(it))
		self.assertFalse(frappe.db.exists("User Permission", {"user": it}))

	def test_export_lists_only_the_callers_properties(self):
		g, stay_a, stay_b = self.shared_guest()
		self.as_admin()
		out = privacy.export_guest_data(g)
		self.assertEqual([s["name"] for s in out["stays"]], [stay_a])
		self.assertNotIn(stay_b, json.dumps(out, default=str))

	def test_erasure_of_a_guest_seen_elsewhere_is_refused(self):
		g, _a, _b = self.shared_guest()
		self.as_admin()
		with self.assertRaises(frappe.PermissionError):
			privacy.erase_guest(g)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- read back the result
		self.assertEqual(frappe.db.get_value("Guest", g, "first_name"), "Asha")
