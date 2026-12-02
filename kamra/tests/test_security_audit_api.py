"""Security-audit fixes in kamra.api (run 1).

- Public uploads take only photo (and, for housekeeping proof, video) names.
- linked_records on a Guest keeps a property-limited user to their stays.
- An allowance can't carry a made-up tax rate past the approval check.
- refund_folio_payment needs Folio "bill", like taking the payment.
- A Cash refund above the cashier's limit needs a supervisor.
- merge_guests refuses a property-limited user when either guest has
  records at another property.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import frappe

from kamra import api
from kamra import folio as folio_mod
from kamra.tests.audit_fixtures import (
	PROP_A,
	PROP_B,
	TODAY,
	AuditTestCase,
	d,
	ensure_user,
	guest_folio,
	make_guest,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)
from kamra.tests.test_billing_approvals_split import bal, set_setting

DESK = "ut.secaudit.desk@test.local"
HK = "ut.secaudit.hk@test.local"
ADMIN_A = "ut.secaudit.admin@test.local"


class SecurityAuditApiTestCase(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		for p in (PROP_A, PROP_B):
			make_property(p, business_date=TODAY)
			frappe.db.delete("Property Setting", {"property": p})
			set_setting(p, "use_cashier_tills", 0)
			set_setting(p, "allowance_approval", "Off")
		self.rt = {p: make_room_type(p, "STD", base_price=1000) for p in (PROP_A, PROP_B)}
		self.rooms = {p: [make_room(p, self.rt[p], n) for n in ("101", "102")]
		              for p in (PROP_A, PROP_B)}

	def stay(self, prop=PROP_A, guest=None, room=0):
		res = make_reservation(prop, self.rt[prop], d(-2), TODAY, status="Checked In",
		                       room=self.rooms[prop][room], guest=guest)
		folio_mod.post_remaining_nights(res)
		return res, guest_folio(res.name)

	def limit_to_a(self, user):
		frappe.get_doc({"doctype": "User Permission", "user": user, "allow": "Property",
		                "for_value": PROP_A}).insert(ignore_permissions=True)
		frappe.clear_cache(user=user)

	def test_public_upload_refuses_a_script_capable_name(self):
		evil = SimpleNamespace(filename="proof.SVG",
		                       stream=SimpleNamespace(read=lambda: b"<svg onload=alert(1)>"))
		req = SimpleNamespace(files={"file": evil})
		with patch.object(frappe.local, "request", req, create=True):
			with self.assertRaisesRegex(frappe.ValidationError, "can't be uploaded"):
				api.upload_room_image()

	def test_linked_guest_shows_only_the_callers_properties(self):
		guest = make_guest("UT Both")
		res_a, _ = self.stay(PROP_A, guest)
		_res_b, folio_b = self.stay(PROP_B, guest)
		only_b = make_guest("UT Only B")
		self.stay(PROP_B, only_b, room=1)
		ensure_user(HK, ["Housekeeping"])
		self.limit_to_a(HK)
		frappe.set_user(HK)  # nosemgrep: frappe-setuser -- the user under test
		out = api.linked_records("Guest", guest)
		self.assertEqual([r.name for r in out["reservations"]], [res_a.name])
		self.assertNotIn(folio_b, [f.name for f in out["folios"]])
		with self.assertRaises(frappe.PermissionError):
			api.linked_records("Guest", only_b)

	def test_allowance_refuses_an_unknown_tax_rate(self):
		_res, folio = self.stay()
		before = bal(folio)
		with self.assertRaisesRegex(frappe.ValidationError, "not allowed"):
			api.post_allowance(folio, 100, reason="UT", gst_rate=900)
		self.assertEqual(bal(folio), before)

	def test_refund_needs_folio_bill_at_the_folios_property(self):
		self.assertEqual(api.refund_folio_payment._kamra_perm, ("Folio", "bill"))
		_res, folio = self.stay(PROP_B)
		api.add_folio_payment(folio, "Cash", bal(folio) + 100)
		ensure_user(DESK, ["Front Desk"])
		self.limit_to_a(DESK)
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- the user under test
		with self.assertRaises(frappe.PermissionError):
			api.refund_folio_payment(folio, 100, "Cash", reason="UT")

	def test_cash_refund_above_the_limit_needs_a_supervisor(self):
		set_setting(PROP_A, "max_cash_refund", 1000)
		_res, folio = self.stay()
		api.add_folio_payment(folio, "Card", bal(folio) + 3000)
		ensure_user(DESK, ["Front Desk"])
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- the user under test
		with self.assertRaisesRegex(frappe.PermissionError, "SUPERVISOR_REQUIRED"):
			api.refund_folio_payment(folio, 2000, "Cash", reason="UT")
		api.refund_folio_payment(folio, 500, "Cash", reason="UT under the limit")
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- a supervisor
		api.refund_folio_payment(folio, 2000, "Cash", reason="UT approved")

	def test_merge_refuses_a_guest_with_another_propertys_records(self):
		keep = make_guest("UT Keep")
		dup = make_guest("UT Dup")
		self.stay(PROP_A, keep)
		self.stay(PROP_A, dup, room=1)
		self.stay(PROP_B, dup)
		ensure_user(ADMIN_A, ["Hotel Admin"])
		self.limit_to_a(ADMIN_A)
		frappe.set_user(ADMIN_A)  # nosemgrep: frappe-setuser -- the user under test
		with self.assertRaises(frappe.PermissionError):
			api.merge_guests(dup, keep)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- fixture check
		self.assertTrue(frappe.db.exists("Guest", dup))
