"""Money records are written by Kamra's endpoints, not by a plain edit
(Desk, /api/resource, frappe.client).

- Front Desk and Kamra Agent may not create or edit exchange rates, cashiers,
  reason codes or transaction codes; Finance may not edit a cashier (its cash
  refund limit). Finance and Hotel Admin keep their code and rate screens.
- The till and deposit records are System Manager only on the record.
- A plain edit of a booking may not set its price or what was paid, and a
  new bill made that way starts blank.
- The patch takes the same writes out of Custom DocPerms.
"""

from types import SimpleNamespace

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra.api import create_booking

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
