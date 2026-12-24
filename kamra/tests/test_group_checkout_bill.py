"""The group bill at check-out.

A room of a group settles its own folios, but the group's shared bill (the
Group folio: what the main room, or the company, pays for every room) was
nobody's check-out to refuse, so a whole group could leave with it unpaid
while a single room that owed was always stopped.

The last room of the group still in house now carries that bill: it can't
leave while the group bill has a balance. It is settled the way any stay is:
collected on the bill, or moved to the city ledger when the group's company
has credit. Earlier rooms still leave while others stay (the main guest too:
the bill stays open for the rest), and a manager can let the group go anyway,
with a reason that is logged.
"""

from __future__ import annotations

import re
import threading
import time

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra import api
from kamra.checkout import checkout_context, group_bill_position, settlement_position
from kamra.folio import post_remaining_nights
from kamra.ledger import calc_digits, round_to
from kamra.night_audit import check_departed_balances
from kamra.tests.audit_fixtures import (
	PROP_A,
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

COMPANY = "UT Group Checkout Corp"
MANAGER = "ut.groupco.manager@test.local"
DESK = "ut.groupco.desk@test.local"
CODE = "group_bill_owed"


def _balance(folio: str) -> float:
	return round(float(frappe.db.get_value("Folio", folio, "balance") or 0), 2)


class GroupCheckoutBillTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_A, business_date=TODAY)
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)
		self.rooms = [make_room(PROP_A, self.rt, n) for n in ("101", "102", "103")]

	# helpers -------------------------------------------------------------

	def group(self, company=None, master=True, count=3):
		"""A group whose rooms all leave today; the first room is the main room."""
		gb = frappe.get_doc({
			"doctype": "Group Booking", "property": PROP_A,
			"group_name": "UT Checkout Wedding", "company": company,
			"check_in_date": d(-1), "check_out_date": TODAY,
			"status": "Confirmed"}).insert(ignore_permissions=True)
		stays = [make_reservation(PROP_A, self.rt, d(-1), TODAY,
		                          status="Checked In", room=room,
		                          group_booking=gb.name)
		         for room in self.rooms[:count]]
		if master:
			gb.db_set({"master_reservation": stays[0].name, "master_pays": "Room only"})
		return gb, stays

	def post(self, res, charge_type="Room", desc="UT night", amount=1000):
		return api.post_stay_charge(res.name, charge_type, desc, amount)

	def bill_of(self, gb):
		return frappe.db.get_value(
			"Folio", {"group_booking": gb.name, "folio_type": "Group"}, "name")

	def status(self, res):
		return frappe.db.get_value("Reservation", res.name, "status")

	def logs(self, action):
		return frappe.get_all(
			"Agent Action Log", filters={"action_type": action},
			fields=["reference_name", "approver", "rationale"])

	def as_user(self, email):
		frappe.set_user(email)  # nosemgrep: frappe-setuser -- persona at the desk
		self.addCleanup(frappe.set_user, "Administrator")

	def leave_until_last(self, stays):
		"""Everyone but the last room leaves, the group bill still owed."""
		self.post(stays[1])
		for res in stays[:-1]:
			api.check_out(res.name)
		return stays[-1]

	# the rule ------------------------------------------------------------

	def test_the_last_room_cannot_leave_while_the_group_bill_is_owed(self):
		gb, stays = self.group()
		last = self.leave_until_last(stays)
		ctx = checkout_context(last.name)
		self.assertIn(CODE, [b["code"] for b in ctx["blockers"]])
		self.assertFalse(ctx["actions"]["can_checkout"])
		self.assertFalse(ctx["settled"])
		shown = ctx["group_bill"]["owed"]
		self.assertGreater(shown, 0)
		self.assertEqual([(c["folio"], c["folio_type"], c["amount"])
		                  for c in ctx["collect"]],
		                 [(self.bill_of(gb), "Group", shown)])
		with self.assertRaises(frappe.ValidationError) as caught:
			api.check_out(last.name)
		self.assertIn("group bill", str(caught.exception))
		self.assertEqual(self.status(last), "Checked In")
		# what the screen showed is what the folio holds once the last nights are on it
		self.assertAlmostEqual(_balance(self.bill_of(gb)), shown, places=2)

	def test_earlier_rooms_leave_while_others_stay(self):
		gb, (r1, r2, r3) = self.group()
		self.post(r2)
		self.assertIsNone(group_bill_position(r1.name))
		api.check_out(r2.name)  # a room that is not the main one
		api.check_out(r1.name)  # nor the main one, as the bill stays open for r3
		self.assertEqual((self.status(r1), self.status(r2), self.status(r3)),
		                 ("Checked Out", "Checked Out", "Checked In"))
		self.assertEqual(frappe.db.get_value("Folio", self.bill_of(gb), "status"), "Open")
		self.assertIsNotNone(group_bill_position(r3.name))

	def test_paying_the_group_bill_lets_the_last_room_leave(self):
		gb, stays = self.group()
		last = self.leave_until_last(stays)
		ctx = checkout_context(last.name)
		api.add_folio_payment(ctx["collect"][0]["folio"], "Cash", ctx["collect"][0]["amount"])
		again = checkout_context(last.name)
		self.assertNotIn(CODE, [b["code"] for b in again["blockers"]])
		self.assertTrue(again["actions"]["can_checkout"])
		self.assertTrue(api.check_out(last.name)["ok"])
		self.assertEqual(self.status(last), "Checked Out")
		self.assertAlmostEqual(_balance(self.bill_of(gb)), 0, places=2)

	def test_the_last_room_of_a_company_group_moves_the_bill_to_the_city_ledger(self):
		gb, stays = self.group(company=_corp())
		last = self.leave_until_last(stays)
		ctx = checkout_context(last.name)
		bill = self.bill_of(gb)
		self.assertNotIn(CODE, [b["code"] for b in ctx["blockers"]])
		self.assertEqual(ctx["group_bill"]["owed"], 0)
		self.assertEqual([c["folio"] for c in ctx["city_ledger"]], [bill])
		self.assertTrue(ctx["actions"]["can_checkout"])
		api.check_out(last.name)
		self.assertEqual(self.status(last), "Checked Out")
		self.assertTrue(frappe.db.exists("City Ledger Entry",
		                                 {"folio": bill, "kind": "Invoice"}))
		self.assertAlmostEqual(_balance(bill), 0, places=2)

	def test_a_group_without_a_main_room_counts_its_bill_once(self):
		gb, (r1, r2, r3) = self.group(company=_corp(), master=False)
		self.post(r2)
		bill = self.bill_of(gb)
		self.assertEqual(frappe.db.get_value("Folio", bill, "reservation"), r1.name)
		api.check_out(r2.name)
		api.check_out(r3.name)
		# r1 is last, and the bill is already part of its own settlement
		self.assertIsNone(group_bill_position(r1.name))
		moves = [f for f, _c, _b in settlement_position(r1.name)["to_city_ledger"]]
		self.assertEqual(moves, [bill])
		api.check_out(r1.name)
		self.assertTrue(frappe.db.exists("City Ledger Entry", {"folio": bill, "kind": "Invoice"}))

	def test_a_room_that_owes_on_its_own_folio_gets_the_old_refusal(self):
		_gb, stays = self.group()
		last = self.leave_until_last(stays)
		api.add_folio_charge(guest_folio(last.name), "Misc", "UT minibar", 500, gst_rate=0)
		with self.assertRaises(frappe.ValidationError) as caught:
			api.check_out(last.name)
		self.assertIn("is still owed", str(caught.exception))
		self.assertNotIn("group bill", str(caught.exception))

	def test_a_stay_outside_a_group_is_untouched(self):
		res = make_reservation(PROP_A, self.rt, d(-1), TODAY, status="Checked In",
		                       room=self.rooms[0])
		self.assertIsNone(group_bill_position(res.name))
		ctx = checkout_context(res.name)
		self.assertIsNone(ctx["group_bill"])
		self.assertNotIn(CODE, [b["code"] for b in ctx["blockers"]])

	# the way past it -----------------------------------------------------

	def test_a_manager_can_let_the_group_leave_with_a_reason(self):
		gb, stays = self.group()
		last = self.leave_until_last(stays)
		ensure_user(MANAGER, ["Hotel Admin"])
		self.as_user(MANAGER)
		self.assertTrue(checkout_context(last.name)["group_bill"]["can_override"])
		self.assertTrue(checkout_context(last.name)["actions"]["can_checkout_if_group_released"])
		with self.assertRaises(frappe.ValidationError):
			api.check_out(last.name, group_bill_override_reason="   ")
		self.assertEqual(self.status(last), "Checked In")
		out = api.check_out(last.name, group_bill_override_reason="Company wires it Monday, GM agreed")
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- read back as the fixture user
		self.assertTrue(out["ok"])
		self.assertEqual(self.status(last), "Checked Out")
		self.assertGreater(_balance(self.bill_of(gb)), 0)  # still owed, and on record
		# where Finance finds it: night audit's balances on departed stays
		self.assertIn(self.bill_of(gb),
		              [i["folio"] for i in check_departed_balances(PROP_A)["items"]])
		logs = self.logs("group_bill_override")
		self.assertEqual(len(logs), 1)
		self.assertEqual((logs[0].reference_name, logs[0].approver), (last.name, MANAGER))
		self.assertIn("Company wires it Monday, GM agreed", logs[0].rationale)

	def test_front_desk_cannot_let_the_group_leave(self):
		_gb, stays = self.group()
		last = self.leave_until_last(stays)
		ensure_user(DESK, ["Front Desk"])
		self.as_user(DESK)
		ctx = checkout_context(last.name)
		self.assertFalse(ctx["group_bill"]["can_override"])
		self.assertFalse(ctx["actions"]["can_checkout_if_group_released"])
		with self.assertRaises(frappe.PermissionError):
			api.check_out(last.name, group_bill_override_reason="guest is a VIP")
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- read back as the fixture user
		self.assertEqual(self.status(last), "Checked In")
		self.assertFalse(self.logs("group_bill_override"))

	def test_an_agent_can_never_let_the_group_leave(self):
		_gb, stays = self.group()
		last = self.leave_until_last(stays)
		frappe.flags.kamra_agent_call = "MCP"
		try:
			# even as Administrator: an agent call gets the reason, not a pass
			with self.assertRaises(frappe.PermissionError) as caught:
				api.check_out(last.name, group_bill_override_reason="agent says ok")
			self.assertIn("agent", str(caught.exception))
			with self.assertRaises(frappe.ValidationError):
				api.check_out(last.name)
			self.assertFalse(checkout_context(last.name)["group_bill"]["can_override"])
		finally:
			frappe.flags.kamra_agent_call = None
		self.assertEqual(self.status(last), "Checked In")
		self.assertFalse(self.logs("group_bill_override"))

	def test_a_reason_for_a_bill_that_is_paid_is_not_logged(self):
		_gb, stays = self.group()
		last = self.leave_until_last(stays)
		first = checkout_context(last.name)["collect"][0]
		api.add_folio_payment(first["folio"], "Cash", first["amount"])
		api.check_out(last.name, group_bill_override_reason="not needed")
		self.assertFalse(self.logs("group_bill_override"))

	def test_the_manager_right_is_a_permission_type_for_group_bookings(self):
		self.assertTrue(frappe.db.exists(
			"Permission Type", {"doc_type": "Group Booking", "perm_type": "override_group_bill"}))
		from kamra.authz import perm_roles
		roles = perm_roles("Group Booking", "override_group_bill")
		self.assertLessEqual({"Hotel Admin", "System Manager"}, roles)
		self.assertFalse({"Front Desk", "Kamra Agent"} & roles)

	# whole units, cents and fils -----------------------------------------

	def threshold(self, currency, below, above):
		"""A bill under the smallest unit that counts as paid never blocks;
		one over it does, and says so in the currency's own digits."""
		make_property(PROP_A, currency=currency, business_date=TODAY)
		gb, (only,) = self.group(count=1)
		self.post(only)
		bill = self.bill_of(gb)
		frappe.db.set_value("Folio", bill, "balance", below)
		self.assertIsNone(group_bill_position(only.name), (currency, below))
		frappe.db.set_value("Folio", bill, "balance", above)
		found = group_bill_position(only.name)
		# kept to the currency's own decimals, a dinar's fils too, and never fewer than cents
		self.assertEqual(found["owed"], round_to(above, calc_digits(PROP_A)), (currency, above))
		return found

	def test_rupiah_have_no_fraction_to_collect(self):
		self.threshold("IDR", below=0.4, above=330000)

	def test_dollars_stop_at_the_cent(self):
		self.threshold("USD", below=0.004, above=10.5)

	def test_dinars_with_three_decimals(self):
		self.threshold("KWD", below=0.0004, above=0.001)

	def collected_in(self, currency):
		"""The amount the refusal asks for, as written in its text."""
		make_property(PROP_A, currency=currency, business_date=TODAY)
		(only,) = self.group(count=1)[1]
		self.post(only, amount=1000)
		message = next(b["message"] for b in checkout_context(only.name)["blockers"]
		               if b["code"] == CODE)
		return re.search(r"Collect (\S+) on the group bill", message).group(1)

	def test_the_refusal_reads_in_whole_rupiah(self):
		self.assertRegex(self.collected_in("IDR"), r"^\D*[\d,]+$")

	def test_the_refusal_reads_in_cents(self):
		self.assertRegex(self.collected_in("USD"), r"^\D*[\d,]+\.\d{2}$")

	def test_the_refusal_reads_in_fils(self):
		self.assertRegex(self.collected_in("KWD"), r"^\D*[\d,]+\.\d{3}$")


class GroupCheckoutRaceTestCase(IntegrationTestCase):
	"""The last two rooms of a group checking out at the same moment, each on
	its own database connection, as two desks would be. These commit, so the
	property and everything in it is removed afterwards.

	Run with the database as it is set up: from MariaDB 11.6 it refuses a read
	of a row that changed after the request began, so the second desk may only
	be told to press again."""

	snapshot_isolation = None  # the server's own setting
	refusal = "group bill|Check out again"

	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		today = nowdate()
		self.prop = make_property("UT Race " + frappe.generate_hash(length=8),
		                          business_date=today)
		rt = make_room_type(self.prop, "STD", base_price=1000)
		self.gb = frappe.get_doc({
			"doctype": "Group Booking", "property": self.prop,
			"group_name": "UT Race Wedding", "status": "Confirmed",
			"check_in_date": add_days(today, -1), "check_out_date": today,
		}).insert(ignore_permissions=True)
		self.stays = [make_reservation(
			self.prop, rt, add_days(today, -1), today, status="Checked In",
			room=make_room(self.prop, rt, n), group_booking=self.gb.name)
			for n in ("101", "102")]
		self.gb.db_set({"master_reservation": self.stays[0].name,
		                "master_pays": "Room only"})
		self.addCleanup(self.remove)

	def remove(self):
		frappe.db.rollback()
		guests = [r.guest for r in self.stays]
		folios = frappe.get_all("Folio", filters={"property": self.prop}, pluck="name")
		for child in ("Folio Charge", "Folio Payment"):
			frappe.db.delete(child, {"parent": ("in", folios or [""])})
		for doctype in ("Folio", "Reservation", "Group Booking", "Room", "Room Type",
		                "Housekeeping Task", "Agent Action Log"):
			frappe.db.delete(doctype, {"property": self.prop})
		frappe.db.delete("Guest", {"name": ("in", guests)})
		frappe.db.delete("Property", {"name": self.prop})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- undo the committed fixtures
		frappe.clear_document_cache("Property", self.prop)

	def bill(self):
		return frappe.db.get_value(
			"Folio", {"group_booking": self.gb.name, "folio_type": "Group"}, "name")

	def desk(self, work):
		"""Run `work` on its own database connection, as a request of its own
		does. Returns the thread."""
		site, sites_path = frappe.local.site, frappe.local.sites_path

		def run():
			frappe.init(site, sites_path=sites_path)
			try:
				frappe.connect()
				frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
				frappe.local.lang = "en"
				if self.snapshot_isolation and frappe.db.sql(
						"SHOW VARIABLES LIKE 'innodb_snapshot_isolation'"):
					frappe.db.sql("SET SESSION innodb_snapshot_isolation = %s",
					              self.snapshot_isolation)
				work()
			finally:
				frappe.destroy()

		thread = threading.Thread(target=run)
		thread.start()
		return thread

	def at_the_same_moment(self, second=None, **check_out_args):
		"""Check both rooms out at once. Each desk has already read from the
		database when it presses, as a real request has, which is what lets
		them miss each other. `second` names a stay whose desk presses a moment
		later, when the order matters. Returns {stay: "left" or the refusal}."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the other connections must see the fixtures
		both_read = threading.Barrier(2)
		outcomes = {}

		def leave(name):
			def work():
				try:
					frappe.db.get_value("Reservation", name, "status")
					both_read.wait(timeout=30)
					if name == second:
						time.sleep(1)
					api.check_out(name, **check_out_args)
					frappe.db.commit()  # nosemgrep: frappe-manual-commit -- as the request would at its end
					outcomes[name] = "left"
				except Exception as e:
					frappe.db.rollback()
					outcomes[name] = e
			return work

		for thread in [self.desk(leave(r.name)) for r in self.stays]:
			thread.join(timeout=90)
		frappe.db.rollback()  # a fresh snapshot, to see what they committed
		return outcomes

	def assert_one_is_held(self, outcomes):
		"""One room leaves, the other is refused and stays, and pressing Check
		out again for it finds the first one gone and asks for the group bill."""
		left = [n for n, o in outcomes.items() if o == "left"]
		self.assertEqual(len(left), 1, f"expected one room to leave: {outcomes}")
		held = next(r.name for r in self.stays if r.name not in left)
		self.assertRegex(str(outcomes[held]), self.refusal)
		self.assertEqual(frappe.db.get_value("Reservation", held, "status"), "Checked In")
		with self.assertRaises(frappe.ValidationError) as caught:
			api.check_out(held)
		self.assertIn("group bill", str(caught.exception))

	def test_both_last_rooms_at_once_cannot_leave_the_bill_unpaid(self):
		for stay in self.stays:
			post_remaining_nights(stay)  # night audit has run: nothing left to post
		self.assertGreater(_balance(self.bill()), 0)
		self.assert_one_is_held(self.at_the_same_moment())

	def test_a_night_posted_by_the_other_check_out_is_not_missed(self):
		# the bill is paid up, but the main room's night is not on it yet: its
		# own check-out posts it while the other desk is looking at the bill
		post_remaining_nights(self.stays[1])
		api.add_folio_payment(self.bill(), "Cash", _balance(self.bill()))
		self.assert_one_is_held(self.at_the_same_moment(second=self.stays[1].name))

	def test_a_check_out_waits_its_turn_in_the_group(self):
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the other connection must see the fixtures
		# another check-out of this group is under way
		frappe.db.get_value("Group Booking", self.gb.name, "name", for_update=True)
		done = []

		def work():
			api.check_out(self.stays[1].name)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- as the request would at its end
			done.append(True)

		thread = self.desk(work)
		thread.join(timeout=3)
		self.assertTrue(thread.is_alive(), "it did not wait for the group")
		frappe.db.rollback()  # the first one finishes
		thread.join(timeout=60)
		self.assertEqual(done, [True])

	def test_two_rooms_leaving_early_at_once(self):
		for stay in self.stays:
			frappe.db.set_value("Reservation", stay.name, "check_out_date",
			                    add_days(nowdate(), 1))
		outcomes = self.at_the_same_moment(early_reason="Flight moved")
		held = [o for o in outcomes.values() if o != "left"]
		self.assertEqual(len(held), 1, f"expected one room to leave: {outcomes}")
		# a message the desk can act on, never a database error
		self.assertIsInstance(held[0], frappe.ValidationError, repr(held[0]))


class GroupCheckoutRaceCurrentReadTestCase(GroupCheckoutRaceTestCase):
	"""The same with MariaDB's snapshot isolation off, as before 11.6: nothing
	fails by itself there. The second desk waits for the first, sees that room
	as gone and is told about the group bill straight away."""

	snapshot_isolation = "OFF"
	refusal = "group bill"


def _corp():
	if frappe.db.exists("Corporate Account", COMPANY):
		doc = frappe.get_doc("Corporate Account", COMPANY)
	else:
		doc = frappe.get_doc({"doctype": "Corporate Account", "company_name": COMPANY})
	doc.credit_allowed = 1
	doc.set("billing_rules", [{"charge_type": "Room", "pay_by": "Company"}])
	if doc.is_new():
		doc.insert(ignore_permissions=True)
	else:
		doc.save(ignore_permissions=True)
	return doc.name
