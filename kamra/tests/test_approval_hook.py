"""The external approval hook (#543): allowances, POS voids, till variances
and vendor bills ask a connected app first. With no app, Kamra's own
approvers decide as before; with one, the request waits for the app, whose
answer goes through the same function a manager's does."""

from __future__ import annotations

import json
from unittest.mock import patch

import frappe

from kamra import api, approval_hook, cashier, payables, pos
from kamra import service_accounts as sa
from kamra.tests.audit_fixtures import (
	TODAY,
	AuditTestCase,
	d,
	ensure_user,
	guest_folio,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)
from kamra.tests.test_billing_approvals_split import bal, set_pin, set_setting

P = "UT Approval Hook"
DESK = "ut.hook.desk@test.local"
GM = "ut.hook.gm@test.local"
FIN = "ut.hook.fin@test.local"
FNB = "ut.hook.fnb@test.local"


class ApprovalHookTestCase(AuditTestCase):
	properties = (P,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger", "kamra.payables")
		make_property(P, business_date=TODAY)
		frappe.db.delete("Property Setting", {"property": P})
		set_setting(P, "use_cashier_tills", 0)
		ensure_user(DESK, ["Front Desk"])
		ensure_user(GM, ["Hotel Admin"])
		ensure_user(FIN, ["Finance"])
		ensure_user(FNB, ["F&B Manager"])
		set_pin(GM, "2468")
		set_pin(FNB, "4321")
		self.app_user = None

	def as_(self, user):
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- the persona under test

	def register(self, *kinds):
		"""A paired connected app with approvals.write at P that decides `kinds`."""
		self.as_("Administrator")
		acct = sa.create_service_account("UT Approver", ["approvals.write"], [P])
		frappe.get_doc({"doctype": "Kamra App", "app_id": "ut-approver", "app_name": "UT Approver",
		                "status": "Paired", "url": "https://approver.example.test",
		                "service_account": acct["name"],
		                "manifest": json.dumps({"id": "ut-approver", "approvals": list(kinds)}),
		                }).insert(ignore_permissions=True)
		self.app_user = acct["user"]
		self.assertEqual(approval_hook.handler(P, kinds[0]).user, self.app_user)
		return self.app_user

	def decide(self, kind, name, approve=1, note=""):
		self.as_(self.app_user)
		try:
			return approval_hook.decide(kind, name, approve=approve, note=note)
		finally:
			self.as_("Administrator")

	# -- allowances ----------------------------------------------------------

	def folio(self):
		set_setting(P, "allowance_approval", "Hotel Admin")
		set_setting(P, "allowance_approval_above", 100)
		rt = make_room_type(P, "STD", base_price=1000)
		res = make_reservation(P, rt, d(-1), d(1), status="Checked In", room=make_room(P, rt, "101"))
		folio = guest_folio(res.name)
		api.add_folio_charge(folio, "Laundry", "UT Laundry", 500, gst_rate=0)
		return folio

	def test_allowance_without_an_app_is_decided_by_a_manager(self):
		folio = self.folio()
		self.as_(GM)
		self.assertNotIn("pending", api.post_allowance(folio, 150, "UT own", pin="2468"))
		self.as_(DESK)
		out = api.post_allowance(folio, 200, "UT towels")
		self.assertTrue(out["pending"])
		self.as_(GM)
		self.assertEqual(api.decide_allowance(out["request"], approve=1, pin="2468")["decided_by"], GM)
		self.as_("Administrator")
		self.assertEqual(bal(folio), 150)

	def test_allowance_waits_for_the_app_and_its_answer_posts_it(self):
		folio = self.folio()
		app = self.register("allowance")
		self.as_(GM)
		out = api.post_allowance(folio, 150, "UT own")  # a manager's own waits too
		self.assertTrue(out["pending"])
		with self.assertRaisesRegex(frappe.PermissionError, "UT Approver decides"):
			api.decide_allowance(out["request"], approve=1, pin="2468")
		self.as_(DESK)
		no = api.post_allowance(folio, 200, "UT towels")
		self.as_("Administrator")
		self.assertEqual(bal(folio), 500)
		self.assertEqual(self.decide("allowance", out["request"])["decided_by"], app)
		self.decide("allowance", no["request"], approve=0, note="UT not ours")
		self.assertEqual(bal(folio), 350)
		self.assertEqual(frappe.db.get_value("Allowance Request", no["request"], "status"), "Rejected")

	# -- till variances ----------------------------------------------------------

	def closed_short(self):
		self.as_(DESK)
		sess = cashier.open_session(P, 1000)["name"]
		with patch("kamra.cashier.get_setting", return_value=10):
			out = cashier.close_session(sess, counted_cash=900)
		self.assertEqual(out["variance_status"], "Needs Review")
		return sess

	def test_variance_without_an_app_is_approved_by_a_manager(self):
		sess = self.closed_short()
		with self.assertRaises((frappe.ValidationError, frappe.PermissionError)):
			cashier.approve_variance(sess)  # not the cashier
		self.as_(FIN)
		cashier.approve_variance(sess, "recounted")
		self.assertEqual(frappe.db.get_value("Cashier Session", sess, "variance_approved_by"), FIN)

	def test_variance_waits_for_the_app(self):
		app = self.register("cash_variance")
		sess = self.closed_short()
		self.as_(FIN)
		with self.assertRaises(frappe.PermissionError):
			cashier.approve_variance(sess)
		with self.assertRaises(frappe.ValidationError):
			self.decide("cash_variance", sess, approve=0)
		self.decide("cash_variance", sess, note="ok")
		self.assertEqual(frappe.db.get_value("Cashier Session", sess,
		                                     ["variance_status", "variance_approved_by"]),
		                 ("Approved", app))

	# -- vendor bills ---------------------------------------------------------

	def bill(self):
		self.as_("Administrator")
		frappe.db.delete("Vendor", {"property": P})
		vendor = payables.save_vendor(P, "UT Hook Grocer")["vendor"]
		return payables.create_vendor_bill(P, vendor, d(-1), 1000)["name"]

	def test_vendor_bill_without_an_app_is_approved_by_a_hotel_admin(self):
		bill = self.bill()
		self.as_(GM)
		self.assertEqual(payables.approve_vendor_bill(bill)["status"], "Approved")

	def test_vendor_bill_waits_for_the_app(self):
		app = self.register("vendor_bill")
		bill = self.bill()
		self.as_(GM)
		with self.assertRaises(frappe.PermissionError):
			payables.approve_vendor_bill(bill)
		self.decide("vendor_bill", bill)
		self.assertEqual(frappe.db.get_value("Vendor Bill", bill, ["status", "approved_by"]),
		                 ("Approved", app))

	# -- POS voids --------------------------------------------------------------

	def order(self, table="T1"):
		self.as_("Administrator")
		outlet = frappe.db.get_value("POS Outlet", {"property": P, "outlet_name": "UT Hook Grill"}) \
			or frappe.get_doc({"doctype": "POS Outlet", "property": P, "outlet_name": "UT Hook Grill",
			                   "outlet_type": "Restaurant", "gst_rate": 5}).insert(ignore_permissions=True).name
		dish = frappe.db.get_value("Menu Item", {"outlet": outlet}) or frappe.get_doc({
			"doctype": "Menu Item", "property": P, "outlet": outlet, "item_name": "UT Hook Kebab",
			"category": "Food", "price": 300, "available": 1, "prep_station": "Kitchen",
		}).insert(ignore_permissions=True).name
		self.as_(DESK)
		return pos.send_order(outlet, [{"menu_item": dish, "qty": 1}, {"menu_item": dish, "qty": 2}],
		                      property=P, table_no=table)["order"]

	def lines(self, order):
		return frappe.get_all("POS Order Item", filters={"parent": order}, order_by="idx",
		                      fields=["name", "voided", "void_reason", "voided_by", "void_approved_by"])

	def test_pos_void_without_an_app_needs_a_supervisor(self):
		order = self.order()
		row = self.lines(order)[0].name
		with self.assertRaises(frappe.PermissionError):
			pos.void_item(order, row, reason="wrong dish")
		self.assertEqual(pos.void_item(order, row, reason="wrong dish", supervisor=FNB,
		                               supervisor_pin="4321")["approved_by"], FNB)
		self.assertEqual(pos.cancel_order(order, reason="guest left", supervisor=FNB,
		                                  supervisor_pin="4321")["status"], "Cancelled")

	def test_pos_void_waits_for_the_app(self):
		app = self.register("pos_void")
		order = self.order()
		row = self.lines(order)[0].name
		out = pos.void_item(order, row, reason="wrong dish")
		self.assertTrue(out["pending"])
		line = self.lines(order)[0]
		self.assertEqual((line.voided, line.void_reason, line.voided_by), (0, "wrong dish", DESK))
		# a supervisor's PIN does not settle it: the app decides
		self.as_(FNB)
		self.assertTrue(pos.void_item(order, row, reason="wrong dish", supervisor_pin="4321")["pending"])
		self.decide("pos_void", order, approve=0, note="keep it")
		self.assertEqual((self.lines(order)[0].voided, self.lines(order)[0].void_reason), (0, None))
		self.as_(DESK)
		pos.void_item(order, row, reason="wrong dish")
		self.decide("pos_void", order)
		line = self.lines(order)[0]
		self.assertEqual((line.voided, line.voided_by, line.void_approved_by), (1, DESK, app))
		# the whole bill
		self.as_(DESK)
		self.assertTrue(pos.cancel_order(order, reason="guest left")["pending"])
		self.assertNotEqual(frappe.db.get_value("POS Order", order, "status"), "Cancelled")
		self.decide("pos_void", order)
		self.assertEqual(frappe.db.get_value("POS Order", order, ["status", "cancelled_by",
		                                                          "cancel_approved_by"]),
		                 ("Cancelled", DESK, app))

	# -- who may answer ---------------------------------------------------------

	def test_only_the_registered_app_answers(self):
		self.register("vendor_bill")
		bill = self.bill()
		for user in (GM, "Administrator"):
			self.as_(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				approval_hook.decide("vendor_bill", bill)
		# an app registered for one kind does not decide another
		self.assertIsNone(approval_hook.handler(P, "cash_variance"))
		# turning the app off hands it back to the hotel's approvers
		frappe.db.set_value("Kamra App", "ut-approver", "status", "Disconnected")
		self.as_(GM)
		self.assertEqual(payables.approve_vendor_bill(bill)["status"], "Approved")
