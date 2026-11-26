"""Synthetic workflow/authorization tests; no site, DB, network or payments."""

import copy
import importlib.util
import json
import sys
import types
import unittest
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import patch


class Refused(Exception):
	pass


class Row(dict):
	__getattr__ = dict.get
	__setattr__ = dict.__setitem__


class Doc(Row):
	def __init__(self, owner, values):
		super().__init__(values)
		object.__setattr__(self, "_owner", owner)

	def get_doc_before_save(self):
		return copy.deepcopy(self._owner.records.get(self.get("name")))

	def insert(self, **kw):
		self.name = "WORK-" + str(len(self._owner.records) + 1)
		return self.save(**kw)

	def save(self, **kw):
		self._owner.api.validate_order(self)
		if self._owner.fail_save:
			raise Refused("Synthetic save failure")
		self._owner.records[self.name] = Row(copy.deepcopy(dict(self)))
		return self


class ApartmentWorkOrderTests(unittest.TestCase):
	def setUp(self):
		self.records, self.events = {}, []
		self.fail_save = False
		self.user = "front"
		self.roles = {"front": {"Front Desk"}, "hotel": {"Hotel Admin"}, "finance": {"Finance"},
			"tech": {"Front Desk"}, "hk": {"Housekeeping"}, "other": {"Housekeeping"},
			"foreign": {"Housekeeping"}, "Guest": set(), "it": {"System Manager"}, "disabled": {"Housekeeping"}}
		self.grants = {name: {"P"} for name in self.roles}
		self.grants["foreign"] = {"Q"}
		self.lease = Row(name="LEASE-1", property="P", room="101", status="Handover Pending",
			start_date="2026-01-01", close_date="2026-11-25", closed_on="2026-11-25 12:00:00")
		self.frappe = types.ModuleType("frappe")
		self.frappe._ = lambda text: text
		self.frappe.PermissionError = self.frappe.DoesNotExistError = Refused
		self.frappe.throw = lambda message, *a, **k: self.refuse(message)
		self.frappe.whitelist = lambda **kw: lambda fn: fn
		self.frappe.session = Row(user=self.user)
		self.frappe.get_roles = lambda user=None: self.roles.get(user or self.frappe.session.user, set())
		self.frappe.has_permission = lambda dt, ptype, user=None, **kw: (
			bool(self.roles.get(user or self.frappe.session.user, set()) & {"Housekeeping", "Hotel Admin"})
			if dt == "Housekeeping Task" else bool(self.roles.get(user or self.frappe.session.user)))
		self.frappe.get_doc = self.get_doc
		self.frappe.get_all = self.get_all
		self.frappe.db = types.SimpleNamespace(get_value=self.get_value, get_values=self.current_rows,
			escape=lambda value: "'" + value.replace("'", "''") + "'")
		utils = types.ModuleType("frappe.utils")
		utils.now_datetime = lambda: datetime(2026, 11, 26, 12)
		authz = types.ModuleType("kamra.authz")
		authz.require_perm = lambda *a, **kw: lambda fn: fn
		access = types.ModuleType("kamra.apartment_access")
		access.assert_property_access = self.scope
		access.permitted_properties = lambda user=None: self.grants.get(user or self.frappe.session.user, set())
		access.can_approve = lambda kind, property, user=None: (property in access.permitted_properties(user)
			and bool(set(self.frappe.get_roles(user)) & ({"Hotel Admin", "Finance", "Front Desk"}
			if kind == "operations" else {"Hotel Admin", "Finance"})))
		apartment = types.ModuleType("kamra.apartment")
		apartment._atomic = self.atomic
		apartment._locked_lease = self.locked_lease
		apartment._room = self.room
		apartment.lease_segments = lambda doc: [{"room": "101"}, {"room": "102"}]
		reservation = types.ModuleType("kamra.kamra.doctype.reservation.reservation")
		reservation.lock_property_for_inventory = lambda property: self.events.append("property_lock")
		self.modules = patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": utils,
			"kamra.authz": authz, "kamra.apartment_access": access, "kamra.apartment": apartment,
			"kamra.kamra.doctype.reservation.reservation": reservation})
		self.modules.start()
		self.addCleanup(self.modules.stop)
		spec = importlib.util.spec_from_file_location("synthetic_apartment_work_orders", Path(__file__).parents[1] / "apartment_work_orders.py")
		self.api = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(self.api)

	@staticmethod
	def refuse(message):
		raise Refused(message)

	def scope(self, property):
		if property not in self.grants.get(self.frappe.session.user, set()):
			raise Refused("Property denied")

	@contextmanager
	def atomic(self):
		before = copy.deepcopy(self.records)
		try:
			yield
		except Exception:
			self.records = before
			self.events.append("rollback")
			raise

	def room(self, property, room, **kw):
		self.scope(property)
		if room not in ("101", "102"):
			raise Refused("Foreign room")
		return Row(room_number=room)

	def locked_lease(self, lease):
		self.scope(self.lease.property)
		if lease != self.lease.name:
			raise Refused("Foreign lease")
		self.events.append("property_lock")
		return self.lease

	def get_doc(self, doctype, name=None, **kw):
		if isinstance(doctype, dict):
			self.assertEqual(doctype["doctype"], "Apartment Work Order")
			return Doc(self, copy.deepcopy(doctype))
		if doctype == "Apartment Lease":
			return self.locked_lease(name)
		self.assertEqual(doctype, "Apartment Work Order")
		return Doc(self, copy.deepcopy(self.records[name]))

	def get_value(self, doctype, name, fields, **kw):
		if doctype == "User":
			if name not in self.roles:
				return None
			return Row(enabled=name != "disabled", user_type="Website User" if name == "Guest" else "System User")
		self.assertEqual(doctype, "Apartment Work Order")
		return self.records.get(name, {}).get(fields)

	def get_all(self, doctype, *, filters, fields, **kw):
		if doctype == "User":
			return [Row(name=name, full_name=name) for name in self.roles if name not in ("Guest", "disabled")]
		self.assertEqual(doctype, "Apartment Work Order")
		return [Row({key: row.get(key) for key in fields}) for row in self.records.values()
			if all(row.get(key) == value for key, value in filters.items())]

	def current_rows(self, doctype, filters, fields, *, for_update, **kw):
		self.assertTrue(for_update)
		self.events.append("current_read")
		return self.get_all(doctype, filters=filters, fields=fields)

	def as_user(self, user):
		self.frappe.session.user = user

	def create(self, **kw):
		values = dict(lease=self.lease.name, kind="cleaning", title="Synthetic room cleaning",
			description="Clean after move-out", idempotency_key="request-cleaning-1")
		values.update(kw)
		return self.api.create_order(**values)

	def approved(self, **kw):
		self.create(**kw)
		self.api.approve_order("WORK-1", "approve", "Office reviewed")
		return "WORK-1"

	def completed(self):
		name = self.approved()
		self.api.assign_order(name, "hk")
		self.as_user("hk")
		self.api.update_order(name, "InProgress", "Cleaning started")
		self.api.update_order(name, "ReadyForInspection", "Cleaning complete", "private-photo-reference")
		self.as_user("front")
		return name

	def test_full_cleaning_path_requires_office_and_assignee_then_inspection(self):
		name = self.completed()
		self.assertEqual(self.records[name].status, "ReadyForInspection")
		with self.assertRaisesRegex(Refused, "finish all"):
			self.api.assert_handover_ready(self.lease)
		out = self.api.inspect_order(name, "close", "Room inspected and accepted")
		self.assertEqual(self.records[name].status, "Closed")
		self.assertEqual(self.records[name].inspected_by, "front")
		self.assertFalse(out["handover_blocked"])
		self.api.assert_handover_ready(self.lease)
		self.assertEqual([row["action"] for row in json.loads(self.records[name].history)],
			["request", "approve", "assign", "work", "work", "inspect"])

	def test_urgent_priority_never_bypasses_pending_approval(self):
		self.create(priority="urgent")
		self.assertEqual(self.records["WORK-1"].status, "PendingApproval")
		with self.assertRaisesRegex(Refused, "approval is required"):
			self.api.assign_order("WORK-1", "hk")
		with self.assertRaisesRegex(Refused, "finish all"):
			self.api.assert_handover_ready(self.lease)

	def test_front_ops_approval_is_separate_from_finance_approval(self):
		for user, ops, finance in (("front", True, False), ("hotel", True, True),
			("finance", True, True), ("it", False, False), ("hk", False, False)):
			with self.subTest(user=user):
				self.as_user(user)
				self.assertEqual(self.api._is_ops("P"), ops)
				self.assertEqual(self.api.can_approve_finance("P"), finance)

	def test_rejected_request_never_assigns_and_does_not_block_cancelled_lease(self):
		self.create()
		self.api.approve_order("WORK-1", "reject", "Not needed")
		with self.assertRaises(Refused):
			self.api.assign_order("WORK-1", "hk")
		self.lease.close_date = self.lease.start_date
		self.api.assert_handover_ready(self.lease)

	def test_assignee_must_be_enabled_qualified_and_explicitly_property_scoped(self):
		name = self.approved()
		for user in ("foreign", "disabled", "front", "Guest"):
			with self.subTest(user=user), self.assertRaises(Refused):
				self.api.assign_order(name, user)
		self.assertEqual(self.records[name].status, "Approved")

	def test_only_assigned_object_can_be_updated_and_worker_cannot_inspect(self):
		name = self.approved()
		self.api.assign_order(name, "hk")
		self.as_user("other")
		with self.assertRaisesRegex(Refused, "Only the assigned"):
			self.api.update_order(name, "InProgress", "Not mine")
		self.assertEqual(self.api.list_orders(self.lease.name)["orders"], [])
		self.as_user("hk")
		with self.assertRaisesRegex(Refused, "must approve"):
			self.api.inspect_order(name, "close", "Cannot close")

	def test_start_and_evidence_required_before_ready_or_close(self):
		name = self.approved()
		self.api.assign_order(name, "hk")
		with self.assertRaisesRegex(Refused, "await staff inspection"):
			self.api.inspect_order(name, "close", "Too early")
		self.as_user("hk")
		with self.assertRaisesRegex(Refused, "Start assigned"):
			self.api.update_order(name, "ReadyForInspection", "Not started", "photo")
		self.api.update_order(name, "InProgress", "Started")
		with self.assertRaisesRegex(Refused, "evidence reference"):
			self.api.update_order(name, "ReadyForInspection", "Complete")

	def test_failed_inspection_returns_assigned_preserving_evidence_in_history(self):
		name = self.completed()
		self.api.inspect_order(name, "rework", "Bathroom needs rework")
		self.assertEqual(self.records[name].status, "Assigned")
		self.assertEqual(self.records[name].evidence, "")
		self.assertEqual(json.loads(self.records[name].history)[-1]["evidence"], "private-photo-reference")
		count = len(json.loads(self.records[name].history))
		self.api.inspect_order(name, "rework", "Bathroom needs rework")
		self.assertEqual(len(json.loads(self.records[name].history)), count)
		with self.assertRaisesRegex(Refused, "finish all"):
			self.api.assert_handover_ready(self.lease)

	def test_replay_is_idempotent_and_changed_request_conflicts(self):
		self.create()
		self.create()
		self.assertEqual(len(self.records), 1)
		with self.assertRaisesRegex(Refused, "different work request"):
			self.create(title="Another issue")
		self.api.approve_order("WORK-1", "approve", "Office reviewed", "MANUAL-EXPENSE-REF")
		self.api.approve_order("WORK-1", "approve", "Office reviewed", "MANUAL-EXPENSE-REF")
		self.assertEqual(len(json.loads(self.records["WORK-1"].history)), 2)
		self.assertEqual(self.records["WORK-1"].expense_request_reference, "MANUAL-EXPENSE-REF")

	def test_guest_no_portal_and_foreign_property_fail_closed(self):
		self.as_user("Guest")
		with self.assertRaisesRegex(Refused, "Tenant portal intake"):
			self.create()
		self.as_user("front")
		self.grants["front"] = set()
		with self.assertRaisesRegex(Refused, "Property denied"):
			self.create()

	def test_no_inspected_current_room_cleaning_after_moveout_blocks_handover(self):
		with self.assertRaisesRegex(Refused, "cleaning work order"):
			self.api.assert_handover_ready(self.lease)
		name = self.completed()
		self.api.inspect_order(name, "close", "Accepted")
		self.lease.room = "102"
		with self.assertRaisesRegex(Refused, "cleaning work order"):
			self.api.assert_handover_ready(self.lease)
		self.lease.room = "101"
		self.lease.closed_on = "2026-11-27 00:00:00"
		with self.assertRaisesRegex(Refused, "after move-out"):
			self.api.assert_handover_ready(self.lease)

	def test_raw_rest_write_and_history_rewrite_are_refused(self):
		self.create()
		doc = self.get_doc("Apartment Work Order", "WORK-1")
		doc.status = "Closed"
		with self.assertRaisesRegex(Refused, "work queue"):
			self.api.validate_order(doc)
		with self.api._managed(doc), self.assertRaisesRegex(Refused, "append-only"):
			self.api.validate_order(doc)

	def test_save_failure_rolls_back_without_external_side_effects(self):
		self.fail_save = True
		with self.assertRaisesRegex(Refused, "save failure"):
			self.create()
		self.assertEqual(self.records, {})
		self.assertIsNone(self.api._CONTEXT.get())
		self.assertIn("rollback", self.events)

	def test_worker_property_queue_does_not_read_lease_and_exposes_only_own_work(self):
		name = self.approved()
		self.api.assign_order(name, "hk")
		self.as_user("hk")
		with patch.object(self.frappe, "get_doc", side_effect=AssertionError("No Lease API for worker queue")):
			queue = self.api.list_my_orders("P")
		self.assertEqual([row["name"] for row in queue["orders"]], [name])
		self.assertFalse(queue["capabilities"]["can_request"])
		self.as_user("other")
		self.assertEqual(self.api.list_my_orders("P")["orders"], [])

	def test_generic_list_and_object_hooks_limit_worker_to_assignment_or_request(self):
		self.create()
		doc = self.records["WORK-1"]
		self.as_user("hk")
		condition = self.api.work_order_query_conditions()
		self.assertIn("`property` IN ('P')", condition)
		self.assertIn("`assigned_to` = 'hk'", condition)
		self.assertFalse(self.api.work_order_has_permission(doc))
		doc.assigned_to = "hk"
		self.assertTrue(self.api.work_order_has_permission(doc))
		self.as_user("foreign")
		self.assertFalse(self.api.work_order_has_permission(doc))
		self.as_user("front")
		self.assertNotIn("`assigned_to`", self.api.work_order_query_conditions())
		self.as_user("Guest")
		self.assertEqual(self.api.work_order_query_conditions(), "1=0")

	def test_schema_has_no_payment_fields_and_records_cannot_be_deleted(self):
		path = Path(__file__).parents[1] / "kamra/doctype/apartment_work_order/apartment_work_order.json"
		schema = json.loads(path.read_text())
		fields = {row["fieldname"] for row in schema["fields"]}
		self.assertFalse(fields & {"amount", "paid", "payment", "vendor_bill", "account_payable"})
		self.assertTrue(all(not row.get("delete") for row in schema["permissions"]))


if __name__ == "__main__":
	unittest.main()
