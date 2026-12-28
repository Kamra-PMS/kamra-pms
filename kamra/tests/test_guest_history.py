"""Guest History: a no-show or cancelled booking is not a stay. It adds no
nights, no lifetime value and no last stay (the guest never came)."""

import frappe

from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	make_guest,
	make_property,
	make_reservation,
	make_room_type,
)


class TestGuestHistory(AuditTestCase):
	def test_no_show_is_not_a_stay(self):
		from kamra.api import guests_with_stats
		make_property(PROP_A, business_date=TODAY)
		rt = make_room_type(PROP_A, "GHN")
		g = make_guest("UT Noshow History")
		make_reservation(PROP_A, rt, d(-3), d(-2), status="No Show", guest=g)
		frappe.set_user("Administrator")
		row = next(r for r in guests_with_stats("UT Noshow History") if r["name"] == g)
		self.assertEqual((row["bookings"], int(row["stays"] or 0), float(row["nights"]),
		                  float(row["lifetime_value"]), row["last_stay"]), (1, 0, 0.0, 0.0, None))
