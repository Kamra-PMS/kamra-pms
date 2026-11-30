"""Synthetic workflow/authorization tests; no site, DB, network or payments."""

import base64
import copy
import io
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

	def is_new(self):
		storage = self._owner.images if self.get("doctype") == "Apartment Work Evidence" else self._owner.records
		return self.get("name") not in storage

	def insert(self, **kw):
		self.name = ("IMAGE-" + str(len(self._owner.images) + 1) if self.get("doctype") == "Apartment Work Evidence"
			else "WORK-" + str(len(self._owner.records) + 1))
		return self.save(**kw)

	def save(self, **kw):
		is_image = self.get("doctype") == "Apartment Work Evidence"
		if is_image:
			self._owner.api.validate_evidence(self)
		else:
			self._owner.api.validate_order(self)
		if self._owner.fail_save:
			raise Refused("Synthetic save failure")
		storage = self._owner.images if is_image else self._owner.records
		storage[self.name] = Row(copy.deepcopy(dict(self)))
		return self


class ApartmentWorkOrderTests(unittest.TestCase):
	def setUp(self):
		self.records, self.images, self.events = {}, {}, []
		self.fail_save = False
		self.user = "front"
		self.roles = {"front": {"Front Desk"}, "hotel": {"Hotel Admin"}, "finance": {"Finance"},
			"tech": {"Front Desk"}, "hk": {"Housekeeping"}, "other": {"Housekeeping"},
			"foreign": {"Housekeeping"}, "Guest": set(), "it": {"System Manager"}, "disabled": {"Housekeeping"}}
		self.grants = {name: {"P"} for name in self.roles}
		self.grants["foreign"] = {"Q"}
		self.actual_roles = {}
		self.lease = Row(name="LEASE-1", property="P", room="101", status="Handover Pending",
			start_date="2026-01-01", close_date="2026-11-25", closed_on="2026-11-25 12:00:00")
		self.segments = [{"room": "101", "handover_status": "Pending"}, {"room": "102", "handover_status": "Pending"}]
		self.frappe = types.ModuleType("frappe")
		self.frappe._ = lambda text: text
		self.frappe.PermissionError = self.frappe.DoesNotExistError = Refused
		self.frappe.ValidationError = Refused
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
		access.business_roles = lambda user=None: set(self.frappe.get_roles(user))
		apartment = types.ModuleType("kamra.apartment")
		apartment._atomic = self.atomic
		apartment._locked_lease = self.locked_lease
		apartment._room = self.room
		apartment.lease_segments = lambda doc: copy.deepcopy(self.segments)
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
		before_images = copy.deepcopy(self.images)
		try:
			yield
		except Exception:
			self.records = before
			self.images = before_images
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
			self.assertIn(doctype["doctype"], ("Apartment Work Order", "Apartment Work Evidence"))
			return Doc(self, copy.deepcopy(doctype))
		if doctype == "Apartment Lease":
			return self.locked_lease(name)
		if doctype == "Apartment Work Evidence":
			return Doc(self, copy.deepcopy(self.images[name]))
		self.assertEqual(doctype, "Apartment Work Order")
		return Doc(self, copy.deepcopy(self.records[name]))

	def get_value(self, doctype, name, fields, **kw):
		if doctype == "User":
			if name not in self.roles:
				return None
			return Row(enabled=name != "disabled", user_type="Website User" if name == "Guest" else "System User")
		self.assertEqual(doctype, "Apartment Work Order")
		return self.records.get(name, {}).get(fields)

	def get_all(self, doctype, *, filters, fields=None, **kw):
		if doctype == "Has Role":
			return list(self.actual_roles.get(filters["parent"], self.roles.get(filters["parent"], set())))
		if doctype == "User":
			return [Row(name=name, full_name=name) for name in self.roles if name not in ("Guest", "disabled")]
		self.assertIn(doctype, ("Apartment Work Order", "Apartment Work Evidence"))
		storage = self.images if doctype == "Apartment Work Evidence" else self.records
		return [Row({key: row.get(key) for key in fields}) for row in storage.values()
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
		if self.records["WORK-1"].status == "PendingApproval":
			self.api.approve_order("WORK-1", "approve", "Office reviewed")
		self.assertEqual(self.records["WORK-1"].status, "Approved")
		return "WORK-1"

	def completed(self):
		name = self.approved()
		self.api.assign_order(name, "hk")
		self.as_user("hk")
		self.api.update_order(name, "InProgress", "Cleaning started")
		self.api.update_order(name, "ReadyForInspection", "Cleaning complete", "private-photo-reference")
		self.as_user("front")
		return name

	def test_full_cleaning_path_runs_office_assignee_then_inspection(self):
		name = self.completed()
		self.assertEqual(self.records[name].status, "ReadyForInspection")
		self.api.assert_handover_ready(self.lease)
		out = self.api.inspect_order(name, "close", "Room inspected and accepted")
		self.assertEqual(self.records[name].status, "Closed")
		self.assertEqual(self.records[name].inspected_by, "front")
		self.assertFalse(out["handover_blocked"])
		self.assertEqual([row["action"] for row in json.loads(self.records[name].history)],
			["request", "approve", "assign", "work", "work", "inspect"])

	def test_cleaning_during_active_stay_still_requires_office_approval(self):
		self.lease.status, self.lease.close_date, self.lease.closed_on = "Active", None, None
		self.create()
		self.assertEqual(self.records["WORK-1"].status, "PendingApproval")

	def test_handover_cleaning_is_auto_approved_with_audit_trail(self):
		self.create()
		order = self.records["WORK-1"]
		self.assertEqual(order.status, "Approved")
		history = json.loads(order.history)
		self.assertEqual([row["action"] for row in history], ["request", "approve"])
		self.assertIs(history[1]["auto"], True)
		with self.assertRaisesRegex(Refused, "pending request"):
			self.api.approve_order("WORK-1", "approve", "Again")

	def test_moved_unit_cleaning_is_auto_approved_while_lease_is_active(self):
		self.lease.status, self.lease.close_date, self.lease.closed_on = "Active", None, None
		self.create(room="102")
		self.assertEqual(self.records["WORK-1"].status, "Approved")

	def test_urgent_priority_never_bypasses_pending_approval(self):
		self.create(kind="issue", priority="urgent")
		self.assertEqual(self.records["WORK-1"].status, "PendingApproval")
		with self.assertRaisesRegex(Refused, "approval is required"):
			self.api.assign_order("WORK-1", "hk")
		self.api.assert_handover_ready(self.lease)

	def test_front_ops_approval_is_separate_from_finance_approval(self):
		for user, ops, finance in (("front", True, False), ("hotel", True, True),
			("finance", True, True), ("it", False, False), ("hk", False, False)):
			with self.subTest(user=user):
				self.as_user(user)
				self.assertEqual(self.api._is_ops("P"), ops)
				self.assertEqual(self.api.can_approve_finance("P"), finance)

	def test_real_shared_business_roles_does_not_treat_admin_synthetic_roles_as_agent_or_approver(self):
		spec = importlib.util.spec_from_file_location("actual_apartment_access_for_work_test", Path(__file__).parents[1] / "apartment_access.py")
		shared = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(shared)
		self.roles["Administrator"] = {"System Manager", "Kamra Agent", "Hotel Admin", "Finance", "Front Desk"}
		self.actual_roles["Administrator"] = {"System Manager"}
		self.grants["Administrator"] = {"P"}
		self.as_user("Administrator")
		with patch.object(shared, "permitted_properties", side_effect=lambda user=None: self.grants.get(user or self.frappe.session.user, set())), \
			patch.object(self.api, "business_roles", shared.business_roles), patch.object(self.api, "can_approve", shared.can_approve):
			self.assertEqual(self.api._staff(), "Administrator")
			self.assertFalse(self.api._is_ops("P"))
			self.actual_roles["Administrator"] = {"Finance"}
			self.assertTrue(self.api._is_ops("P"))
			self.assertTrue(self.api.can_approve_finance("P"))
			self.grants["Administrator"] = set()
			self.assertFalse(self.api._is_ops("P"))

	def test_work_request_can_target_only_a_unit_in_this_lease_history(self):
		self.lease.room = "102"
		self.create(room="101")
		self.assertEqual(self.records["WORK-1"].room, "101")
		with self.assertRaisesRegex(Refused, "different work request"):
			self.create(room="102")
		with self.assertRaisesRegex(Refused, "occupancy history"):
			self.create(room="FOREIGN", idempotency_key="another-room-request")
		self.segments[0]["handover_status"] = "Ready"
		# An uncertain old request still replays, but a new request cannot target a released unit.
		self.create(room="101")
		with self.assertRaisesRegex(Refused, "awaiting handover"):
			self.create(room="101", idempotency_key="new-released-unit-request")

	def test_rejected_request_never_assigns_and_does_not_block_cancelled_lease(self):
		self.create(kind="issue")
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
		self.api.assert_handover_ready(self.lease)

	def test_replay_is_idempotent_and_changed_request_conflicts(self):
		self.create(kind="issue")
		self.create(kind="issue")
		self.assertEqual(len(self.records), 1)
		with self.assertRaisesRegex(Refused, "different work request"):
			self.create(kind="issue", title="Another issue")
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

	def test_handover_never_waits_for_housekeeping_work(self):
		self.api.assert_handover_ready(self.lease)
		name = self.completed()
		self.api.assert_handover_ready(self.lease)
		self.api.inspect_order(name, "close", "Accepted")
		self.lease.room = "102"
		self.api.assert_handover_ready(self.lease)
		self.lease.room = "101"
		self.lease.closed_on = "2026-11-27 00:00:00"
		self.api.assert_handover_ready(self.lease)

	def test_moved_unit_handover_is_not_gated_by_its_housekeeping(self):
		self.lease.room = "102"
		self.create(kind="issue", room="102", idempotency_key="new-unit-open-request")
		self.api.assert_unit_handover_ready(self.lease, "101", "2026-11-25 12:00:00")
		self.api.assert_unit_handover_ready(self.lease, "102", "2026-11-25 12:00:00")
		self.api.assert_unit_handover_ready(self.lease, "101", "2026-11-27 12:00:00")
		with self.assertRaisesRegex(Refused, "must match this lease's recorded move-out"):
			self.api.assert_unit_handover_ready(self.lease, "101", "")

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

	@staticmethod
	def photo(color="red", format="PNG"):
		from PIL import Image, PngImagePlugin
		out = io.BytesIO()
		info = PngImagePlugin.PngInfo()
		info.add_text("SyntheticPrivateMetadata", "remove-this-metadata")
		Image.new("RGB", (3, 3), color).save(out, format=format, **({"pnginfo": info} if format == "PNG" else {}))
		return "data:image/" + format.lower() + ";base64," + base64.b64encode(out.getvalue()).decode()

	def working_order(self):
		name = self.approved()
		self.api.assign_order(name, "hk")
		self.as_user("hk")
		self.api.update_order(name, "InProgress", "Started")
		return name

	def test_photo_is_reencoded_private_object_and_only_metadata_is_listed(self):
		from PIL import Image
		name = self.working_order()
		meta = self.api.upload_evidence(name, self.photo(), "photo-request-001")
		self.assertEqual(meta["purpose"], "completion")
		self.assertEqual(meta["reference"], "work-evidence:IMAGE-1")
		self.assertNotIn("image_data", meta)
		image = self.images[meta["name"]]
		raw = base64.b64decode(image.image_data)
		with Image.open(io.BytesIO(raw)) as picture:
			self.assertEqual(picture.format, "JPEG")
			self.assertNotIn("SyntheticPrivateMetadata", picture.info)
		self.assertNotIn(b"remove-this-metadata", raw)
		queue = self.api.list_my_orders("P")
		self.assertEqual(queue["orders"][0]["attachments"], [meta])
		self.assertNotIn(image.image_data, json.dumps(queue))
		self.assertNotIn(image.image_data, self.records[name].history)
		self.assertEqual(self.api.evidence_image(name, meta["name"])["data_url"], "data:image/jpeg;base64," + image.image_data)

	def test_photo_idempotency_survives_status_change_and_conflicting_replay_refuses(self):
		name = self.working_order()
		photo = self.photo()
		meta = self.api.upload_evidence(name, photo, "photo-request-001")
		self.api.update_order(name, "ReadyForInspection", "Completed", meta["reference"])
		self.assertEqual(self.api.upload_evidence(name, photo, "photo-request-001"), meta)
		self.assertEqual(len(self.images), 1)
		with self.assertRaisesRegex(Refused, "different evidence"):
			self.api.upload_evidence(name, self.photo("blue"), "photo-request-001")

	def test_request_photo_cannot_be_used_as_worker_completion_proof(self):
		self.create(kind="issue")
		photo = self.api.upload_evidence("WORK-1", self.photo(), "request-photo-001")
		self.assertEqual(photo["purpose"], "request")
		self.api.approve_order("WORK-1", "approve", "Review")
		self.api.assign_order("WORK-1", "front")
		self.api.update_order("WORK-1", "InProgress", "Started")
		with self.assertRaisesRegex(Refused, "Completion photos"):
			self.api.update_order("WORK-1", "ReadyForInspection", "Complete", photo["reference"])

	def test_foreign_work_order_photo_cannot_be_viewed_or_reused_for_completion(self):
		name = self.working_order()
		photo = self.api.upload_evidence(name, self.photo(), "photo-request-001")
		self.as_user("front")
		self.create(idempotency_key="request-cleaning-2")
		if self.records["WORK-2"].status == "PendingApproval":
			self.api.approve_order("WORK-2", "approve", "Review")
		self.api.assign_order("WORK-2", "hk")
		self.as_user("hk")
		self.api.update_order("WORK-2", "InProgress", "Started")
		with self.assertRaisesRegex(Refused, "belong to this work order"):
			self.api.evidence_image("WORK-2", photo["name"])
		with self.assertRaisesRegex(Refused, "belong to this work order"):
			self.api.update_order("WORK-2", "ReadyForInspection", "Complete", photo["reference"])

	def test_unassigned_guest_or_foreign_property_cannot_read_or_upload_photo(self):
		name = self.working_order()
		photo = self.api.upload_evidence(name, self.photo(), "photo-request-001")
		for user in ("other", "Guest", "foreign"):
			with self.subTest(user=user):
				self.as_user(user)
				with self.assertRaises(Refused):
					self.api.evidence_image(name, photo["name"])
				with self.assertRaises(Refused):
					self.api.upload_evidence(name, self.photo(), "photo-request-002")
		self.assertEqual(len(self.images), 1)

	def test_object_authorization_precedes_photo_decoding(self):
		name = self.working_order()
		self.as_user("other")
		with patch.object(self.api, "_clean_evidence_image", side_effect=AssertionError("Must authorize first")):
			with self.assertRaises(Refused):
				self.api.upload_evidence(name, "not-even-an-image", "photo-request-001")

	def test_reassigned_worker_cannot_submit_previous_assignees_photo(self):
		name = self.working_order()
		photo = self.api.upload_evidence(name, self.photo(), "photo-request-001")
		self.as_user("front")
		self.api.assign_order(name, "other")
		self.as_user("other")
		self.api.update_order(name, "InProgress", "Started re-assigned work")
		with self.assertRaisesRegex(Refused, "assigned worker"):
			self.api.update_order(name, "ReadyForInspection", "Complete", photo["reference"])

	def test_photo_count_is_bounded_without_omitting_replay(self):
		name = self.working_order()
		photo = self.photo()
		for index in range(self.api.MAX_EVIDENCE_IMAGES):
			self.api.upload_evidence(name, photo, f"photo-request-{index:03d}")
		self.api.upload_evidence(name, photo, "photo-request-000")
		with self.assertRaisesRegex(Refused, "at most ten"):
			self.api.upload_evidence(name, photo, "photo-extra-request")
		self.assertEqual(len(self.images), self.api.MAX_EVIDENCE_IMAGES)

	def test_photo_size_invalid_formats_and_non_base64_fail_before_storage(self):
		name = self.working_order()
		for data in ("data:image/png;base64," + "A" * (self.api.MAX_EVIDENCE_BYTES * 4 // 3 + 1025),
			"data:image/png;base64,@@@@", "data:image/svg+xml;base64," + base64.b64encode(b"<svg/>").decode(),
			self.photo(format="GIF")):
			with self.subTest(prefix=data[:30]), self.assertRaises(Refused):
				self.api.upload_evidence(name, data, "photo-request-001")
		self.assertEqual(self.images, {})

	def test_generic_evidence_scope_uses_parent_not_forged_owner(self):
		name = self.working_order()
		photo = self.api.upload_evidence(name, self.photo(), "photo-request-001")
		row = self.images[photo["name"]]
		self.assertTrue(self.api.evidence_has_permission(row))
		row.owner = "other"
		self.as_user("other")
		self.assertFalse(self.api.evidence_has_permission(row))
		condition = self.api.evidence_query_conditions()
		self.assertIn("`work_order` IN (SELECT", condition)
		self.assertIn("`assigned_to` = 'other'", condition)
		self.assertIn("`property` IN ('P')", condition)
		self.as_user("hk")
		row.property = "Q"
		self.assertFalse(self.api.evidence_has_permission(row))

	def test_evidence_cannot_be_edited_and_raw_generic_create_has_no_context(self):
		name = self.working_order()
		photo = self.api.upload_evidence(name, self.photo(), "photo-request-001")
		doc = self.get_doc("Apartment Work Evidence", photo["name"])
		with self.assertRaisesRegex(Refused, "immutable"):
			self.api.validate_evidence(doc)
		doc.name = "NEW-FORGED"
		with self.assertRaisesRegex(Refused, "immutable"):
			self.api.validate_evidence(doc)

	def test_photo_upload_order_history_failure_rolls_back_photo_and_resets_context(self):
		name = self.working_order()
		previous = copy.deepcopy(self.records)
		original = self.api._save
		def fail_parent(doc, **kw):
			if doc.get("name") == name:
				raise Refused("Synthetic history failure")
			return original(doc, **kw)
		with patch.object(self.api, "_save", side_effect=fail_parent), self.assertRaisesRegex(Refused, "history failure"):
			self.api.upload_evidence(name, self.photo(), "photo-request-001")
		self.assertEqual(self.images, {})
		self.assertEqual(self.records, previous)
		self.assertIsNone(self.api._EVIDENCE_CONTEXT.get())

	def test_image_data_is_hidden_at_ungranted_permission_level_and_no_delete(self):
		path = Path(__file__).parents[1] / "kamra/doctype/apartment_work_evidence/apartment_work_evidence.json"
		schema = json.loads(path.read_text())
		image_field = next(field for field in schema["fields"] if field["fieldname"] == "image_data")
		self.assertEqual(image_field["permlevel"], 1)
		self.assertTrue(image_field["hidden"] and image_field["read_only"])
		self.assertTrue(all(not permission.get("delete") and not permission.get("write")
			and not permission.get("permlevel") for permission in schema["permissions"]))


if __name__ == "__main__":
	unittest.main()
