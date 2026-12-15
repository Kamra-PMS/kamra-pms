"""Money records are written by Kamra's endpoints, not by a plain edit
(Desk, /api/resource, frappe.client).

- Front Desk and Kamra Agent may not create or edit exchange rates, cashiers,
  reason codes or transaction codes; Finance may not edit a cashier (its cash
  refund limit). Finance and Hotel Admin keep their code and rate screens.
- The till and deposit records are System Manager only on the record.
- A plain edit of a booking may not set its price or what was paid, and a
  new bill made that way starts blank.
- Frappe's bulk edit and Data Import jobs count as a plain edit.
- A wrong amount is corrected with correct_stay_money (rate right, reason,
  log); an add-on not yet on the bill is taken off with remove_stay_addon.
- Desk's Duplicate makes a copy with no money on it.
- The patch takes the same writes out of Custom DocPerms.
"""

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra.api import correct_stay_money, create_booking, remove_stay_addon
from kamra.authz import generic_edit

BULK_JOB = "frappe.desk.doctype.bulk_update.bulk_update._bulk_action"

ROLES = ("Front Desk", "Finance", "Kamra Agent", "Hotel Admin")


def _request(path: str):
	return SimpleNamespace(path=path, method="PUT", headers={}, get_data=lambda: b"")


class MoneyDirectWritesTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture setup
		suffix = frappe.generate_hash(length=8)
		self.users = {}
		for role in ROLES:
			email = f"test-money-{role.replace(' ', '').lower()}-{suffix}@example.test"
			frappe.get_doc({"doctype": "User", "email": email, "first_name": role,
				"user_type": "System User", "send_welcome_email": 0,
				"roles": [{"role": role}]}).insert(ignore_permissions=True)
			self.users[role] = email

	def tearDown(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture teardown
		frappe.local.request = None
		frappe.local.job = None
		frappe.local.form_dict = frappe._dict()
		frappe.db.rollback()

	def can(self, doctype, role, ptype):
		return bool(frappe.has_permission(doctype, ptype, user=self.users[role]))

	def test_desk_roles_do_not_write_rates_cashiers_or_codes(self):
		refused = {
			"Exchange Rate": ("Front Desk", "Kamra Agent"),
			"Cashier": ("Front Desk", "Finance", "Kamra Agent"),
			"Reason Code": ("Front Desk", "Kamra Agent"),
			"Transaction Code": ("Front Desk", "Kamra Agent"),
			"Exchange Transaction": ROLES,
			"Petty Cash Voucher": ROLES,
			"Security Deposit": ROLES,
			"Cash Transfer": ROLES,
		}
		for doctype, roles in refused.items():
			for role in roles:
				for ptype in ("create", "write", "delete"):
					self.assertFalse(self.can(doctype, role, ptype), f"{role} {ptype} {doctype}")
				self.assertTrue(self.can(doctype, role, "read"), f"{role} read {doctype}")
		# the screens that edit these keep working for who they are for
		for doctype in ("Exchange Rate", "Reason Code", "Transaction Code"):
			for role in ("Finance", "Hotel Admin"):
				self.assertTrue(self.can(doctype, role, "write"), f"{role} write {doctype}")
		self.assertTrue(self.can("Cashier", "Hotel Admin", "write"))
		# and the actions themselves are still theirs
		self.assertTrue(self.can("Exchange Rate", "Front Desk", "use_currency_desk"))
		self.assertTrue(self.can("Reason Code", "Front Desk", "view_codes"))

	def test_front_desk_cannot_turn_off_a_supervisor_reason_over_rest(self):
		code = frappe.get_doc({"doctype": "Reason Code",
			"code": "TEST-MONEY-" + frappe.generate_hash(length=6),
			"description": "Refund", "category": "Refund",
			"requires_supervisor": 1}).insert(ignore_permissions=True).name
		prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST MONEY " + frappe.generate_hash(length=8),
			"short_code": frappe.generate_hash(length=6).upper()}).insert(ignore_permissions=True).name
		frappe.set_user(self.users["Front Desk"])  # nosemgrep: frappe-setuser -- acting as the desk
		from frappe.client import set_value
		with self.assertRaises(frappe.PermissionError):
			set_value("Reason Code", code, "requires_supervisor", 0)
		from frappe.client import insert
		with self.assertRaises(frappe.PermissionError):
			insert({"doctype": "Exchange Rate", "property": prop, "currency": "USD",
			        "rate_date": nowdate(), "buy_rate": 1000, "sell_rate": 1000})

	def _booking(self):
		prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST MONEY " + frappe.generate_hash(length=8),
			"short_code": frappe.generate_hash(length=6).upper()}).insert(ignore_permissions=True).name
		rt = frappe.get_doc({"doctype": "Room Type", "property": prop, "room_type_code": "STD",
			"room_type_name": "Standard", "base_price": 1000,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": prop, "room_type": rt,
			"room_number": "101"}).insert(ignore_permissions=True)
		name = create_booking(prop, rt, str(add_days(nowdate(), 10)), str(add_days(nowdate(), 12)),
		                      "Money Guest", adults=2)["reservation"]
		return prop, rt, name

	def test_a_booking_cannot_be_priced_or_paid_by_editing_the_record(self):
		prop, rt, name = self._booking()
		frappe.local.request = _request("/api/resource/Reservation/" + name)
		for change in ({"auto_price": 0, "amount_before_tax": 1, "tax_amount": 0,
		                "amount_after_tax": 1},
		               {"advance_paid": 1},
		               {"levy_exempt": 1}):
			doc = frappe.get_doc("Reservation", name)
			doc.update(change)
			with self.assertRaises(frappe.PermissionError, msg=str(change)):
				doc.save()
		doc = frappe.get_doc("Reservation", name)
		self.assertTrue(doc.night_rates)
		doc.night_rates[0].rate = 1
		with self.assertRaises(frappe.PermissionError):
			doc.save()
		# a note is still a plain edit
		doc = frappe.get_doc("Reservation", name)
		doc.special_requests = "Late check-in"
		doc.save()
		# a new booking made that way may not carry a hand price either
		frappe.local.request = _request("/api/resource/Reservation")
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc({"doctype": "Reservation", "property": prop, "room_type": rt,
				"guest": doc.guest, "check_in_date": add_days(nowdate(), 20),
				"check_out_date": add_days(nowdate(), 21), "adults": 1,
				"auto_price": 0, "amount_after_tax": 1, "advance_paid": 1}).insert()
		# Kamra's own code (no generic request) still sets the price
		frappe.local.request = None
		doc = frappe.get_doc("Reservation", name)
		doc.advance_paid = 100
		doc.save()

	def test_a_new_bill_made_by_hand_starts_blank(self):
		_prop, _rt, name = self._booking()
		frappe.local.request = _request("/api/resource/Folio")
		res = frappe.get_doc("Reservation", name)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc({"doctype": "Folio", "property": res.property, "reservation": name,
			                "guest": res.guest, "status": "Closed", "balance": 0,
			                "invoice_number": "FAKE-1"}).insert()

	def test_the_patch_takes_the_writes_out_of_custom_docperms(self):
		from kamra.patches.v48.money_writes_out_of_custom_docperms import execute
		frappe.db.delete("Custom DocPerm", {"parent": "Reason Code", "role": "Front Desk"})
		frappe.get_doc({"doctype": "Custom DocPerm", "parent": "Reason Code",
			"parenttype": "DocType", "parentfield": "permissions", "role": "Front Desk",
			"permlevel": 0, "read": 1, "write": 1, "create": 1, "delete": 1}).insert(
			ignore_permissions=True)
		execute()
		execute()  # safe to run twice
		row = frappe.db.get_value("Custom DocPerm", {"parent": "Reason Code", "role": "Front Desk"},
		                          ["read", "write", "create", "delete"], as_dict=True)
		self.assertEqual((row.read, row.write, row.create, row.delete), (1, 0, 0, 0))

	def test_frappe_bulk_edit_and_data_import_jobs_are_plain_edits(self):
		"""20+ records in Desk's bulk edit run _bulk_action as a job, with no request."""
		from frappe.desk.doctype.bulk_update.bulk_update import _bulk_action
		_prop, _rt, name = self._booking()
		paid = frappe.db.get_value("Reservation", name, "advance_paid")
		frappe.local.job = frappe._dict(method=BULK_JOB)  # what execute_job sets
		# _bulk_action commits each record and rolls back a failed one
		with patch.object(frappe.db, "commit"), patch.object(frappe.db, "rollback"):
			self.assertEqual(_bulk_action("Reservation", [name], "update",
			                              {"advance_paid": 5000}), [name])
			self.assertEqual(_bulk_action("Reservation", [name], "update",
			                              {"levy_exempt": 1}), [name])
			# a note still goes through
			self.assertEqual(_bulk_action("Reservation", [name], "update",
			                              {"special_requests": "Bulk note"}), [])
		self.assertEqual(frappe.db.get_value("Reservation", name, "advance_paid"), paid)
		self.assertEqual(frappe.db.get_value("Reservation", name, "special_requests"), "Bulk note")
		frappe.local.job = frappe._dict(
			method="frappe.core.doctype.data_import.data_import.start_import")
		self.assertTrue(generic_edit())
		frappe.local.job = frappe._dict(method="kamra.tasks.nightly_audit")  # Kamra's own job
		self.assertFalse(generic_edit())
		# under 20 records the Bulk Update tool runs in the request, as a doc method
		frappe.local.job = None
		frappe.local.request = _request("/api/method/run_doc_method")
		frappe.local.form_dict = frappe._dict(cmd="run_doc_method", method="bulk_update",
		                                      docs='{"doctype": "Bulk Update"}')
		self.assertTrue(generic_edit())
		frappe.local.form_dict = frappe._dict(cmd="run_doc_method", method="x", dt="Reservation")
		self.assertFalse(generic_edit())

	def test_a_wrong_amount_is_corrected_with_a_reason_and_a_log(self):
		_prop, _rt, name = self._booking()
		fix = {"auto_price": 0, "amount_before_tax": 1500, "tax_amount": 0,
		       "amount_after_tax": 1500}
		for role in ("Front Desk", "Finance"):
			frappe.set_user(self.users[role])  # nosemgrep: frappe-setuser -- no rate right
			with self.assertRaises(frappe.PermissionError, msg=role):
				correct_stay_money(name, fix, "Typo")
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- holds the rate right
		with self.assertRaises(frappe.ValidationError):
			correct_stay_money(name, fix, " ")  # no reason
		with self.assertRaises(frappe.ValidationError):
			correct_stay_money(name, {"advance_paid": 1}, "Typo")  # payments have their own path
		before = frappe.db.get_value("Reservation", name, "amount_after_tax")
		out = correct_stay_money(name, frappe.as_json(fix), "Typed 15000 for 1500")
		self.assertEqual(frappe.db.get_value("Reservation", name, "amount_after_tax"), 1500)
		self.assertEqual(out["before"]["amount_after_tax"], before)
		self.assertTrue(frappe.db.exists("Comment", {"reference_name": name,
			"content": ("like", "%Typed 15000 for 1500%")}))
		self.assertTrue(frappe.db.exists("Agent Action Log", {"reference_name": name,
			"action_type": "correct_stay_money"}))
		# the flag lets it through even where a plain edit would be refused
		frappe.local.job = frappe._dict(method=BULK_JOB)
		correct_stay_money(name, {"cancellation_fee": 200}, "Fee agreed with guest")
		self.assertEqual(frappe.db.get_value("Reservation", name, "cancellation_fee"), 200)

	def test_an_addon_not_yet_on_the_bill_can_be_removed(self):
		prop, _rt, name = self._booking()
		exp = frappe.get_doc({"doctype": "Experience", "property": prop,
			"experience_name": "Boat ride"}).insert(ignore_permissions=True).name
		doc = frappe.get_doc("Reservation", name)
		doc.append("addons", {"experience": exp, "qty": 1, "rate": 500, "amount": 500})
		doc.append("addons", {"experience": exp, "qty": 1, "rate": 700, "amount": 700, "posted": 1})
		doc.save()
		open_row, posted_row = (a.name for a in doc.addons)
		with self.assertRaises(frappe.ValidationError):
			remove_stay_addon(name, open_row, "")
		with self.assertRaises(frappe.ValidationError):
			remove_stay_addon(name, posted_row, "Guest changed plans")
		remove_stay_addon(name, open_row, "Guest changed plans")
		self.assertEqual([a.name for a in frappe.get_doc("Reservation", name).addons], [posted_row])
		self.assertTrue(frappe.db.exists("Agent Action Log", {"reference_name": name,
			"action_type": "remove_stay_addon"}))

	def test_duplicate_in_desk_starts_with_no_money(self):
		_prop, _rt, name = self._booking()
		doc = frappe.get_doc("Reservation", name)
		doc.db_set("advance_paid", 300)
		copy = frappe.copy_doc(doc, ignore_no_copy=False)
		copy.auto_price = 1  # Desk's Duplicate starts from the doctype's defaults
		for f in ("advance_paid", "amount_before_tax", "tax_amount", "amount_after_tax"):
			self.assertFalse(copy.get(f), f)
		self.assertFalse(copy.get("night_rates"))
		frappe.local.request = _request("/api/resource/Reservation")
		copy.guard_client_edit()  # a blank-money copy is not refused
