"""Spa and membership additions for #877.

Therapists are refused outside their hours, on a break, on a day off and
for a treatment they don't give. Packages and add-ons price and time a
booking. On a family membership each person has the plan's visit limit
to themselves. A discount typed at the desk needs the permission and a
reason. A corporate membership is
billed to the company's account. A transfer is a manager's and is in the
history. A voucher takes money off a plan. The expiry notice goes once,
only where the property turned it on.
"""

from __future__ import annotations

from unittest.mock import patch

import frappe

from kamra import recreation
from kamra.settings import clear_cache, write_kv
from kamra.tests.audit_fixtures import PROP_A, TODAY, charges, d, ensure_user
from kamra.tests.test_recreation import RecreationBase

COMPANY = "UT Rec Corp"


class RecreationSpaMembersTest(RecreationBase):

	def room(self, name="UT Spa Suite"):
		return frappe.get_doc({
			"doctype": "Recreation Facility", "property": PROP_A, "facility_name": name,
			"category": "Spa", "capacity": 1, "access": "Paid", "price": 0, "status": "Open",
			"opens": "07:00:00", "closes": "21:00:00",
		}).insert(ignore_permissions=True).name

	def customer(self, name="UT Member"):
		return recreation.register_customer(PROP_A, name)["name"]

	def treatment(self, name, minutes, price, room=None, **kw):
		return recreation.save_treatment(PROP_A, name, minutes, price, room, **kw)["name"]

	# ── therapists ────────────────────────────────────────────────────────────

	def test_a_therapist_is_refused_outside_hours_on_a_break_or_a_day_off(self):
		room = self.room()
		massage = self.treatment("UT Massage", 60, 1500, room, category="Massage")
		facial = self.treatment("UT Facial", 30, 900, room, category="Face")
		ana = recreation.save_therapist(PROP_A, "UT Ana", skills=[massage], hours=[
			{"kind": "Work", "starts": "09:00", "ends": "17:00"},
			{"kind": "Break", "starts": "13:00", "ends": "14:00"},
			{"kind": "Day off", "on_date": d(2)},
		])["name"]
		who = self.customer()

		def book(at, tr=massage):
			return recreation.book(room, at, customer=who, treatment=tr, therapist=ana)
		with self.assertRaisesRegex(frappe.ValidationError, "not working"):
			book(f"{d(1)} 08:00:00")
		with self.assertRaisesRegex(frappe.ValidationError, "not working"):
			book(f"{d(1)} 16:30:00")  # runs past 17:00
		with self.assertRaisesRegex(frappe.ValidationError, "break"):
			book(f"{d(1)} 12:30:00")
		with self.assertRaisesRegex(frappe.ValidationError, "off that day"):
			book(f"{d(2)} 10:00:00")
		with self.assertRaisesRegex(frappe.ValidationError, "does not give"):
			book(f"{d(1)} 10:00:00", facial)
		book(f"{d(1)} 10:00:00")
		day = {r["therapist"]: r for r in recreation.therapist_day(PROP_A, d(1))}[ana]
		self.assertEqual((day["hours"], day["breaks"], day["off"]),
		                 (["09:00-17:00"], ["13:00-14:00"], False))
		self.assertEqual([a["treatment"] for a in day["appointments"]], ["UT Massage"])
		self.assertTrue({r["therapist"]: r for r in recreation.therapist_day(PROP_A, d(2))}[ana]["off"])
		starts = [s["starts_at"][11:16] for s in recreation.treatment_availability(massage, d(1))]
		self.assertIn("09:00", starts)
		self.assertIn("14:00", starts)
		self.assertEqual(starts[-1], "16:00")
		for taken in ("10:00", "09:30", "12:30", "13:00", "08:00"):
			self.assertNotIn(taken, starts)
		# a therapist without set hours has no limits
		bo = recreation.save_therapist(PROP_A, "UT Bo")["name"]
		recreation.book(room, f"{d(1)} 19:00:00", customer=who, treatment=facial, therapist=bo)

	def test_hours_rows_are_checked(self):
		with self.assertRaisesRegex(frappe.ValidationError, "end after"):
			recreation.save_therapist(PROP_A, "UT Cy", hours=[
				{"kind": "Work", "weekday": "Monday", "starts": "17:00", "ends": "09:00"}])
		with self.assertRaisesRegex(frappe.ValidationError, "which day"):
			recreation.save_therapist(PROP_A, "UT Cy", hours=[{"kind": "Day off"}])

	# ── packages and add-ons ─────────────────────────────────────────────────

	def test_a_package_with_an_add_on_prices_and_times_the_booking(self):
		room = self.room()
		massage = self.treatment("UT Massage", 60, 1500, room)
		scrub = self.treatment("UT Scrub", 30, 800, room)
		package = self.treatment("UT Spa Day", 0, 2000, room, kind="Package",
		                         includes=[massage, scrub])
		stones = self.treatment("UT Hot Stones", 15, 300, kind="Add-on")
		self.assertEqual(frappe.db.get_value("Recreation Treatment", package, "duration"), 90)
		ana = recreation.save_therapist(PROP_A, "UT Ana", skills=[massage, scrub])["name"]
		at = f"{d(1)} 10:00:00"
		out = recreation.book(room, at, reservation=self.stay.name, treatment=package,
		                      therapist=ana, addons=[stones])
		self.assertEqual((out["ends_at"], out["price"]), (f"{d(1)} 11:45:00", 2300))
		with self.assertRaisesRegex(frappe.ValidationError, "on top of a treatment"):
			recreation.book(room, f"{d(1)} 15:00:00", customer=self.customer(), treatment=stones)
		with self.assertRaisesRegex(frappe.ValidationError, "add-on is not offered"):
			recreation.book(room, f"{d(1)} 15:00:00", customer=self.customer(),
			                treatment=massage, addons=[scrub])
		with self.assertRaisesRegex(frappe.ValidationError, "needs the treatments"):
			self.treatment("UT Empty", 0, 100, room, kind="Package")
		recreation.arrive(out["name"])
		self.assertEqual([float(c.amount) for c in charges(self.stay.name, "Spa")], [2300.0])
		setup = recreation.spa_setup(PROP_A)
		self.assertEqual({t["name"]: t["includes"] for t in setup["treatments"]}[package],
		                 [massage, scrub])

	# ── memberships ──────────────────────────────────────────────────────────

	def test_each_family_member_has_their_own_visit_limit(self):
		plan = recreation.save_plan(PROP_A, "UT Family", "Month", 3000, visit_limit=2,
		                            members_allowed=2)["name"]
		mum, kid, aunt = self.customer("UT Mum"), self.customer("UT Kid"), self.customer("UT Aunt")
		with self.assertRaisesRegex(frappe.ValidationError, "covers 2 people"):
			recreation.sell_membership(mum, plan, starts_on=TODAY, members=[kid, aunt])
		sold = recreation.sell_membership(mum, plan, starts_on=TODAY, members=[kid])
		for who in (kid, kid, mum):
			visit = recreation.check_in(self.gym.name, customer=who)
			self.assertEqual(visit["payment_mode"], "Membership")
			recreation.check_out(visit["name"])
		# the kid used their two: their third pays, the mother still has one
		kid_third = recreation.check_in(self.gym.name, customer=kid)
		self.assertEqual(kid_third["payment_mode"], "Cash")
		recreation.check_out(kid_third["name"])
		self.assertEqual(recreation.membership_ledger(mum)["memberships"][0]["visits_left"], 1)
		self.assertEqual(recreation.check_in(self.gym.name, customer=mum)["payment_mode"], "Membership")
		with self.assertRaisesRegex(frappe.ValidationError, "covers 2 people"):
			recreation.add_family_member(sold["name"], aunt)
		recreation.remove_family_member(sold["name"], kid)
		self.assertEqual(recreation.add_family_member(sold["name"], aunt)["members"], ["UT Aunt"])
		shared = recreation.membership_ledger(aunt)["memberships"][0]
		self.assertEqual((shared["holder"], shared["visits_left"]), ("UT Mum", 2))
		actions = [h.action for h in frappe.get_doc("Recreation Membership", sold["name"]).history]
		self.assertEqual(actions, ["Member removed", "Member added"])
		# a single plan covers one person
		single = recreation.save_plan(PROP_A, "UT Solo", "Month", 1000)["name"]
		with self.assertRaisesRegex(frappe.ValidationError, "covers one person"):
			recreation.sell_membership(mum, single, members=[kid])

	def test_a_corporate_membership_is_billed_to_the_company(self):
		if not frappe.db.exists("Corporate Account", COMPANY):
			frappe.get_doc({"doctype": "Corporate Account",
			                "company_name": COMPANY}).insert(ignore_permissions=True)
		frappe.db.set_value("Corporate Account", COMPANY, "credit_allowed", 1)
		plan = recreation.save_plan(PROP_A, "UT Staff Gym", "Month", 1200)["name"]
		who = self.customer()
		desk = ensure_user("ut.rec.corp@example.com", ["Front Desk"])
		frappe.set_user(desk)  # nosemgrep: frappe-setuser -- test fixture
		try:
			with self.assertRaises(frappe.PermissionError):
				recreation.sell_membership(who, plan, starts_on=TODAY, company=COMPANY)
		finally:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		sold = recreation.sell_membership(who, plan, starts_on=TODAY, company=COMPANY)
		m = frappe.get_doc("Recreation Membership", sold["name"])
		self.assertEqual((m.company, m.payment_mode, m.paid), (COMPANY, "Company account", 1))
		entry = frappe.get_all("City Ledger Entry", filters={"folio": m.company_folio, "kind": "Invoice"},
		                       fields=["debit", "account"])
		self.assertEqual(len(entry), 1)
		folio = frappe.get_doc("Folio", m.company_folio)
		self.assertEqual((folio.status, float(entry[0].debit)), ("Closed", float(folio.grand_total)))
		self.assertEqual(frappe.db.get_value("City Ledger Account", entry[0].account, "company"), COMPANY)
		self.assertEqual(float(folio.charges[0].amount), 1200)
		self.assertEqual(recreation._memberships(who)[0]["company"], COMPANY)

	def test_a_transfer_is_a_managers_and_goes_in_the_history(self):
		plan = recreation.save_plan(PROP_A, "UT Month", "Month", 1000)["name"]
		old, new = self.customer("UT Old"), self.customer("UT New")
		sold = recreation.sell_membership(old, plan, starts_on=TODAY)
		desk = ensure_user("ut.rec.transfer@example.com", ["Front Desk"])
		frappe.set_user(desk)  # nosemgrep: frappe-setuser -- test fixture
		try:
			with self.assertRaises(frappe.PermissionError):
				recreation.transfer_membership(sold["name"], new)
		finally:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		out = recreation.transfer_membership(sold["name"], new, note="Moved abroad")
		self.assertEqual(out["customer_name"], "UT New")
		last = frappe.get_doc("Recreation Membership", sold["name"]).history[-1]
		self.assertEqual(last.action, "Transfer")
		self.assertIn("UT Old", last.note)
		self.assertIn("Moved abroad", last.note)
		self.assertEqual(recreation.check_in(self.gym.name, customer=new)["payment_mode"], "Membership")
		self.assertEqual(recreation.verify(self.gym.name, customer=old)["mode"], "Cash")
		with self.assertRaisesRegex(frappe.ValidationError, "already holds"):
			recreation.transfer_membership(sold["name"], new)

	def test_a_whole_family_plan_shares_one_visit_count(self):
		plan = recreation.save_plan(PROP_A, "UT Shared", "Month", 3000, visit_limit=2,
		                            members_allowed=2, visit_limit_per="Whole family")["name"]
		mum, kid = self.customer("UT Shared Mum"), self.customer("UT Shared Kid")
		recreation.sell_membership(mum, plan, starts_on=TODAY, members=[kid])
		for who in (kid, mum):
			visit = recreation.check_in(self.gym.name, customer=who)
			self.assertEqual(visit["payment_mode"], "Membership")
			recreation.check_out(visit["name"])
		# two visits between them: the third pays, whoever comes
		self.assertEqual(recreation.check_in(self.gym.name, customer=kid)["payment_mode"], "Cash")
		self.assertEqual(recreation.membership_ledger(mum)["memberships"][0]["visits_left"], 0)

	def test_the_patch_keeps_family_plans_already_sold_shared(self):
		from kamra.patches.v49 import family_plans_keep_shared_visits as patch_mod
		family = recreation.save_plan(PROP_A, "UT Old Family", "Month", 3000, visit_limit=5,
		                              members_allowed=3)["name"]
		solo = recreation.save_plan(PROP_A, "UT Old Solo", "Month", 1000, visit_limit=5)["name"]
		frappe.db.set_default(patch_mod.DONE, "")
		patch_mod.execute()
		self.assertEqual(frappe.db.get_value("Recreation Plan", family, "visit_limit_per"), "Whole family")
		self.assertEqual(frappe.db.get_value("Recreation Plan", solo, "visit_limit_per"), "Each person")
		# a second run leaves a plan a manager has since switched alone
		frappe.db.set_value("Recreation Plan", family, "visit_limit_per", "Each person")
		patch_mod.execute()
		self.assertEqual(frappe.db.get_value("Recreation Plan", family, "visit_limit_per"), "Each person")

	def test_a_discount_typed_at_the_desk_needs_the_right_and_a_reason(self):
		from kamra.authz import act_as
		plan = recreation.save_plan(PROP_A, "UT Typed", "Month", 1000)["name"]
		with self.assertRaisesRegex(frappe.ValidationError, "why"):
			recreation.sell_membership(self.customer(), plan, discount=100)
		sold = recreation.sell_membership(self.customer("UT Typed One"), plan, starts_on=TODAY,
		                                  discount=15, discount_type="Percent",
		                                  discount_reason="Long-stay guest's family")
		self.assertEqual(sold["amount"], 850)
		m = frappe.db.get_value("Recreation Membership", sold["name"],
		                        ["voucher", "discount", "discount_reason"], as_dict=True)
		self.assertEqual((m.voucher, m.discount, m.discount_reason),
		                 (None, 150, "Long-stay guest's family"))
		amount = recreation.sell_membership(self.customer("UT Typed Two"), plan, starts_on=TODAY,
		                                    discount=200, discount_reason="Staff family")
		self.assertEqual(amount["amount"], 800)
		with self.assertRaisesRegex(frappe.ValidationError, "more than the price"):
			recreation.sell_membership(self.customer("UT Typed Three"), plan, discount=1200,
			                           discount_reason="Too much")
		# the front desk may sell, but not give a discount
		desk = ensure_user("ut.rec.typed.desk@example.com", ["Front Desk"])
		buyer = self.customer("UT Typed Four")
		with act_as(desk):
			with self.assertRaises(frappe.PermissionError):
				recreation.sell_membership(buyer, plan, paid=0, discount=50, discount_reason="Asked nicely")
			self.assertEqual(recreation.sell_membership(buyer, plan, starts_on=TODAY, paid=0)["amount"], 1000)

	def test_a_voucher_takes_money_off_a_plan(self):
		frappe.db.delete("Discount Voucher", {"property": PROP_A, "voucher_code": "UTGYM10"})
		v = frappe.get_doc({"doctype": "Discount Voucher", "property": PROP_A,
		                    "voucher_code": "UTGYM10", "discount_type": "Percent", "value": 10,
		                    "max_uses": 1}).insert(ignore_permissions=True)
		plan = recreation.save_plan(PROP_A, "UT Month", "Month", 1000)["name"]
		sold = recreation.sell_membership(self.customer(), plan, starts_on=TODAY,
		                                  voucher_code="utgym10")
		self.assertEqual(sold["amount"], 900)
		m = frappe.db.get_value("Recreation Membership", sold["name"], ["voucher", "discount"], as_dict=True)
		self.assertEqual((m.voucher, m.discount), (v.name, 100))
		self.assertEqual(frappe.db.get_value("Discount Voucher", v.name, "times_used"), 1)
		with self.assertRaisesRegex(frappe.ValidationError, "fully redeemed"):
			recreation.sell_membership(self.customer("UT Two"), plan, voucher_code="UTGYM10")

	def test_the_expiry_notice_goes_once_and_only_when_turned_on(self):
		frappe.db.delete("Property Setting", {"property": PROP_A, "setting_key": ("like", "rec_expiry%")})
		clear_cache(PROP_A)
		plan = recreation.save_plan(PROP_A, "UT Week", "Week", 300)["name"]
		who = recreation.register_customer(PROP_A, "UT Ends", email="ends@ut-audit.example")["name"]
		sold = recreation.sell_membership(who, plan, starts_on=d(-3))  # ends in 3 days
		self._stack.enter_context(patch("kamra.booking_requests._email_ready", return_value=True))
		mail = self._stack.enter_context(patch("frappe.sendmail"))
		self._stack.enter_context(patch("frappe.db.commit"))
		self.assertEqual(recreation.send_expiry_notices(), 0)  # off by default
		mail.assert_not_called()
		write_kv(PROP_A, "rec_expiry_email", 1)
		clear_cache(PROP_A)
		self.assertEqual(recreation.send_expiry_notices(), 1)
		self.assertEqual(mail.call_count, 1)
		self.assertEqual(mail.call_args.kwargs["recipients"], ["ends@ut-audit.example"])
		self.assertIn(d(3), mail.call_args.kwargs["subject"])
		self.assertEqual(recreation.send_expiry_notices(), 0)  # once
		self.assertEqual(mail.call_count, 1)
		self.assertEqual(frappe.db.get_value("Recreation Membership", sold["name"],
		                                     "expiry_notice_sent"), frappe.utils.getdate(TODAY))
