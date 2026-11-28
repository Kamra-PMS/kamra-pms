"""Real quota service with synthetic Frappe transaction boundaries, no DB/HTTP.

Prepared-engine algorithm tests inject synthetic policy data explicitly.
They do not open the source-closed production gate or prove active quota.
The preparation suite and installed native suite test the real closed gate.
"""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))


class D(dict):
	def __getattr__(self, key):
		return self.get(key)

	def is_new(self):
		return self.get("_new", True)


def stay(**values):
	row = D(name="NEW", property="P", room_type="STD", room=None,
	        check_in_date="2031-01-01", check_out_date="2031-01-02",
	        inventory_purpose="Nightly", status="Confirmed")
	row.update(values)
	return row


def room(name="R", room_type="STD"):
	return D(name=name, room_type=room_type, housekeeping_status="Clean")


def policy(**values):
	row = dict(name="P", global_limit=60, types={"STD": 60}, overrides=[])
	row.update(values)
	return row


class ServiceTests(unittest.TestCase):
	def setUp(self):
		self.frappe = types.ModuleType("frappe")
		self.frappe.db = Mock()
		self.frappe.conf = {"nightly_sales_pilot_properties": ["P"]}
		self.frappe.get_roles = Mock(return_value=["System Manager"])
		self.frappe.ValidationError = ValueError
		self.frappe.PermissionError = PermissionError
		self.frappe.throw = Mock(side_effect=lambda message, exc=ValueError: (_ for _ in ()).throw(exc(message)))
		self.enterContext(patch.dict(sys.modules, {"frappe": self.frappe}))
		from kamra.inventory_lock import InventoryLockMixin
		self.document = types.ModuleType("frappe.model.document")
		self.document.get_controller = Mock(return_value=type("ExtendedController", (InventoryLockMixin,), {}))
		self.enterContext(patch.dict(sys.modules, {"frappe.model.document": self.document}))
		spec = importlib.util.spec_from_file_location("quota_service_under_test", ROOT / "nightly_quota.py")
		self.q = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(self.q)
		self.frappe.db.get_value.return_value = "P"
		self.frappe.db.table_exists.return_value = False
		self.frappe.db.sql.return_value = []

	def assert_code(self, code, function, *args, **kwargs):
		with self.assertRaises(self.q.math.QuotaError) as caught:
			function(*args, **kwargs)
		self.assertEqual(caught.exception.code, code)

	def admission(self, doc, previous=None, rows=None, rooms=None, safe=True):
		self.enterContext(patch.object(self.q, "_policy", return_value=policy()))
		self.enterContext(patch.object(self.q, "_previous", return_value=previous))
		self.safe = self.enterContext(patch.object(self.q, "_assert_safe"))
		if not safe:
			self.safe.side_effect = self.q.math.QuotaError("pilot_not_authorized")
		self.enterContext(patch.object(self.q, "_snapshot", return_value=(rows or [], rooms or [room()], [])))
		self.enterContext(patch.object(self.q, "_refuse", side_effect=lambda exc: (_ for _ in ()).throw(exc)))
		return self.q.validate_reservation(doc)

	def test_disabled_or_missing_policy_preserves_legacy(self):
		with patch.object(self.q, "_policy", return_value=None), patch.object(self.q, "_snapshot") as snapshot:
			self.assertFalse(self.q.validate_reservation(stay()))
			snapshot.assert_not_called()

	def test_prepared_resident_classification_requires_it_admin(self):
		self.frappe.get_roles.return_value = ["Front Desk"]
		self.assert_code("resident_requires_it_admin", self.q._resident_permission,
		                 stay(inventory_purpose="Resident", room="R"), None)

	def test_prepared_resident_classification_checks_room_type(self):
		self.assert_code("resident_room_type_mismatch", self.q._resident_permission,
		                 stay(inventory_purpose="Resident", room="R"), None,
		                 [room(name="OTHER")])

	def test_persisted_previous_is_fresh_locking_read(self):
		old = stay(room="R")
		self.frappe.db.sql.return_value = [old]
		self.assertEqual(self.q._previous(stay(_new=False)), old)
		sql, params = self.frappe.db.sql.call_args.args
		self.assertIn("FOR UPDATE", sql)
		self.assertEqual(params, ("NEW",))

	def test_property_reassignment_rejected_from_current_row(self):
		self.frappe.db.sql.return_value = [stay(property="OTHER")]
		self.assert_code("property_change_unsupported", self.q._previous, stay(_new=False))

	def test_new_admission_requires_server_gate(self):
		self.assert_code("pilot_not_authorized", self.admission, stay(), safe=False)

	def test_replay_shortening_and_cancel_work_when_gate_closes(self):
		for candidate in (stay(), stay(check_out_date="2031-01-02"), stay(status="Cancelled")):
			with self.subTest(candidate=candidate):
				old = stay(check_out_date="2031-01-03")
				self.assertTrue(self.admission(candidate, old, safe=False))
				self.safe.assert_not_called()

	def test_extension_and_late_assignment_are_checked(self):
		for candidate in (stay(check_out_date="2031-01-03"), stay(room="R")):
			with self.subTest(candidate=candidate):
				self.assert_code("pilot_not_authorized", self.admission, candidate, stay(), safe=False)

	def test_resident_creation_requires_it_role(self):
		self.frappe.get_roles.return_value = ["Hotel Admin"]
		self.assert_code("resident_requires_it_admin", self.admission,
		                 stay(inventory_purpose="Resident", room="R"))

	def test_resident_conversion_out_requires_it_role(self):
		self.frappe.get_roles.return_value = ["Hotel Admin"]
		self.assert_code("resident_requires_it_admin", self.admission, stay(room="R"),
		                 stay(inventory_purpose="Resident", room="R"))

	def test_resident_requires_assigned_matching_type_and_physical_room(self):
		self.assert_code("resident_requires_room", self.admission, stay(inventory_purpose="Resident"))
		with patch.object(self.q, "_refuse", side_effect=lambda exc: (_ for _ in ()).throw(exc)):
			self.assert_code("resident_room_type_mismatch", self.q._resident_permission,
			                 stay(inventory_purpose="Resident", room="R"), None, [room(room_type="OTHER")])

	def test_resident_still_checks_full_stay_physical_capacity(self):
		self.assert_code("physical_room_unavailable", self.admission,
		                 stay(inventory_purpose="Resident", room="R"),
		                 rows=[stay(name="OLD", room="R")])

	def test_prepared_reader_lock_order_and_children_are_locking(self):
		self.frappe.db.table_exists.return_value = True
		self.frappe.db.sql.side_effect = [[D(name="POL", enabled=1, global_limit=60)],
		                                [D(room_type="STD", nightly_limit=2)], []]
		self.assertEqual(self.q._prepared_policy("P")["types"], {"STD": 2})
		self.frappe.db.get_value.assert_called_once_with("Property", "P", "name", for_update=True)
		for call in self.frappe.db.sql.call_args_list:
			self.assertIn("FOR UPDATE", call.args[0])
		self.frappe.db.commit.assert_not_called()

	def test_snapshot_is_bounded_and_current(self):
		self.frappe.db.sql.side_effect = [[stay(name=str(i)) for i in range(2001)], []]
		self.assert_code("snapshot_bound_exceeded", self.q._snapshot, "P")
		for call in self.frappe.db.sql.call_args_list:
			self.assertIn("FOR UPDATE", call.args[0])

	def test_exact_allowlist_no_wildcard_or_string(self):
		for allowed in ([], "P", ["*"], ["P", "*"]):
			with self.subTest(allowed=allowed):
				self.frappe.conf[self.q.PILOT_KEY] = allowed
				self.assert_code("pilot_not_authorized", self.q._assert_safe, "P")

	def test_pilot_requires_actual_resolved_extension_on_every_controller(self):
		self.q._assert_safe("P")
		self.assertEqual(len(self.document.get_controller.call_args_list), 8)
		good = self.document.get_controller.return_value
		self.document.get_controller.side_effect = lambda doctype: object if doctype == "Room Block" else good
		self.assert_code("inventory_lock_extension_missing", self.q._assert_safe, "P")
		self.document.get_controller.side_effect = RuntimeError("controller unavailable")
		self.assert_code("inventory_lock_controller_unavailable", self.q._assert_safe, "P")

	def test_quota_controller_contract_is_independent_of_new_allocation_identities(self):
		from kamra.inventory_lock import _IDENTITY_FIELDS
		self.assertIn("Channel Room Mapping", _IDENTITY_FIELDS)
		self.assertIn("Apartment Lease", _IDENTITY_FIELDS)
		self.q._assert_save_extensions()
		self.assertEqual({call.args[0] for call in self.document.get_controller.call_args_list}, {
			"Reservation", "Nightly Sales Policy", "Room", "Room Type", "Room Block",
			"Channel Manager Connection", "Sellable Unit", "Group Booking"})

	def test_allocation_only_extension_does_not_satisfy_closed_quota_pilot_gate(self):
		# A separately named/cooperative allocation extension is not evidence
		# that the quota engine's own InventoryLockMixin is installed.
		self.document.get_controller.return_value = type("ExplicitDailyInventoryLockMixin", (object,), {})
		self.assert_code("inventory_lock_extension_missing", self.q._assert_save_extensions)
		self.assertIsNone(self.q._policy("P"))

	def test_active_channel_and_remote_retry_liabilities_close_pilot(self):
		for doctype, code in (("Channel Manager Connection", "active_channel_manager_unsupported"),
		                     ("Beds24 Booking State", "unresolved_channel_liability"),
		                     ("Beds24 Booking Inbox", "unresolved_channel_liability")):
			with self.subTest(doctype=doctype):
				self.frappe.db.table_exists.side_effect = lambda name: name == doctype
				self.frappe.db.sql.return_value = [("LIABILITY",)]
				self.assert_code(code, self.q._assert_safe, "P")
				if doctype.endswith("Inbox"):
					self.assertIn("'Retry'", self.frappe.db.sql.call_args.args[0])

	def test_active_group_allotment_and_hybrid_fail_closed(self):
		for doctype, rows, code in (("Group Booking", [("G",)], "group_allotment_unsupported"),
		                          ("Sellable Unit", [D(name="VILLA", room_type="STD", unit_kind="composite")],
		                           "hybrid_inventory_unsupported")):
			with self.subTest(doctype=doctype):
				self.frappe.db.table_exists.side_effect = lambda name: name == doctype
				self.frappe.db.sql.return_value = rows
				self.assert_code(code, self.q._assert_safe, "P")

	def test_individual_siu_requires_exact_one_to_one_matching_physical_unit(self):
		self.frappe.db.table_exists.side_effect = lambda name: name == "Sellable Unit"
		unit = D(name="U", unit_kind="individual", room_type="STD")
		member = D(parent="U", room="R", room_type="STD", room_property="P")
		for members in ([], [member, member], [D(member, room_property="OTHER")], [D(member, room_type="OTHER")]):
			with self.subTest(members=members):
				self.frappe.db.sql.side_effect = [[unit], members]
				self.assert_code("individual_inventory_mapping_unsupported", self.q._assert_safe, "P")
		self.frappe.db.sql.side_effect = [[unit], [member]]
		self.q._assert_safe("P")

	def test_unsafe_reads_are_zero_empty_or_false_but_legacy_none(self):
		with patch.object(self.q, "_read", side_effect=self.q.math.QuotaError("pilot_not_authorized")):
			self.assertEqual(self.q.remaining("P", "STD", "2031-01-01"), 0)
			self.assertEqual(self.q.eligible_rooms("P", "STD", "2031-01-01", "2031-01-02"), set())
			self.assertFalse(self.q.can_admit("P", "STD", "2031-01-01", "2031-01-02"))
		with patch.object(self.q, "_read", return_value=None):
			self.assertIsNone(self.q.remaining("P", "STD", "2031-01-01"))

	def test_remaining_global_is_shared_and_physical_residents_reduce_only_physical(self):
		rows = [stay(name="NIGHTLY", room_type="OTHER"),
		        stay(name="RESIDENT", room="R", inventory_purpose="Resident")]
		with patch.object(self.q, "_read", return_value=(policy(global_limit=2), rows,
		                                                   [room("R"), room("R2"), room("O", "OTHER")], [])):
			self.assertEqual(self.q.remaining("P", None, "2031-01-01"), 1)
			self.assertEqual(self.q.remaining("P", "STD", "2031-01-01"), 1)

	def policy_doc(self, **values):
		doc = D(name="P", property="P", enabled=1, global_limit=60,
		        type_quotas=[D(room_type="STD", nightly_limit=60)], overrides=[])
		doc.update(values)
		return doc

	def test_only_it_can_configure_policy(self):
		self.frappe.get_roles.return_value = ["Hotel Admin"]
		with self.assertRaises(PermissionError):
			self.q.validate_policy(self.policy_doc())

	def test_policy_limits_reject_above60_negative_and_fractional(self):
		for value in (-1, 61, 1.5, None):
			self.assert_code("invalid_limit", self.q._limit, value)
		self.assertEqual(self.q._limit(0), 0)

	def test_activation_certifies_existing_inventory_but_emergency_zero_does_not(self):
		def values(doctype, name, fields, **kwargs):
			if doctype == self.q.POLICY:
				return D(property="P", enabled=1)
			return "P"
		self.frappe.db.get_value.side_effect = values
		with patch.object(self.q, "_assert_safe"), patch.object(self.q, "_validate_existing") as validate:
			self.q._validate_prepared_policy(self.policy_doc())
			validate.assert_called_once()
			validate.reset_mock()
			self.q._validate_prepared_policy(self.policy_doc(_new=False, global_limit=0))
			validate.assert_not_called()

	def test_conservative_emergency_freeze_allowed_even_with_unsafe_pilot(self):
		self.frappe.db.get_value.side_effect = lambda dt, name, field, **kw: (
			D(property="P", enabled=1) if isinstance(field, list) else "P")
		with patch.object(self.q, "_policy", return_value=policy()), patch.object(
			self.q, "_assert_safe", side_effect=self.q.math.QuotaError("unresolved_channel_liability")) as safe:
			self.q._validate_prepared_policy(self.policy_doc(_new=False, global_limit=0))
			safe.assert_not_called()

	def test_dated_limit_increases_are_not_conservative(self):
		zero = dict(scope="Global", room_type=None, from_date="2031-01-01", to_date="2031-01-03", nightly_limit=0)
		old = policy(overrides=[zero])
		self.assertFalse(self.q._conservative_change(old, policy()))
		self.assertFalse(self.q._conservative_change(old, policy(overrides=[dict(zero, to_date="2031-01-02")])))
		self.assertTrue(self.q._conservative_change(policy(), old))

	def test_policy_cannot_disable_or_delete_with_live_commitments(self):
		self.frappe.db.get_value.side_effect = lambda dt, name, field, **kw: (
			D(property="P", enabled=1) if isinstance(field, list) else "P")
		with patch.object(self.q, "_has_live", return_value=True):
			with self.assertRaisesRegex(ValueError, "live_inventory_prevents_policy_disable"):
				self.q.validate_policy(self.policy_doc(_new=False, enabled=0))
			with self.assertRaises(ValueError):
				self.q.guard_policy_delete(self.policy_doc(_new=False, enabled=0))

	def test_policy_delete_uses_nowait_property_lock_before_state_reads(self):
		with patch.object(self.q, "_has_live", return_value=False):
			with self.assertRaises(ValueError):
				self.q.guard_policy_delete(self.policy_doc(_new=False))
		self.assertEqual(self.frappe.db.get_value.call_args_list[0].kwargs,
		                 {"for_update": True, "wait": False})

	def test_physical_delete_uses_nowait_property_lock(self):
		old = D(doctype="Room", name="R", property="P", room_type="STD", housekeeping_status="Clean")
		self.frappe.db.get_value.side_effect = lambda dt, name, field, **kw: D(old) if field == "*" else "P"
		with patch.object(self.q, "enabled", return_value=True):
			with self.assertRaises(ValueError):
				self.q.guard_inventory_mutation(D(old, _new=False), "on_trash")
		locks = [call for call in self.frappe.db.get_value.call_args_list if call.args[0] == "Property"]
		self.assertEqual(locks[0].kwargs, {"for_update": True, "wait": False})

	def test_overlapping_overrides_and_implicit_global_type_are_rejected(self):
		row = dict(scope="Global", room_type=None, from_date="2031-01-01", to_date="2031-01-03", nightly_limit=0)
		self.assert_code("overlapping_overrides", self.q._validate_overrides, [row, dict(row)])
		self.assert_code("invalid_override_type", self.q._validate_overrides, [dict(row, room_type="STD")])

	def test_publication_refused_before_any_provider_operation(self):
		with patch.object(self.q, "enabled", return_value=True):
			with self.assertRaisesRegex(ValueError, "does not permit channel publication"):
				self.q.assert_publication_allowed("P")

	def test_room_normal_housekeeping_allowed_but_oos_and_block_mutation_refused(self):
		old = D(doctype="Room", name="R", property="P", room_type="STD", housekeeping_status="Clean")
		self.frappe.db.get_value.side_effect = lambda dt, name, field, **kw: D(old) if field == "*" else "P"
		with patch.object(self.q, "enabled", return_value=True):
			self.q.guard_inventory_mutation(D(old, _new=False, housekeeping_status="Occupied"))
			with self.assertRaisesRegex(ValueError, "freezes physical inventory"):
				self.q.guard_inventory_mutation(D(old, _new=False, housekeeping_status="Out of Order"))
			with self.assertRaises(ValueError):
				self.q.guard_inventory_mutation(D(old, _new=False), "before_trash")
			with self.assertRaises(ValueError):
				self.q.guard_inventory_mutation(D(doctype="Room Block", name="BLOCK", property="P"))


if __name__ == "__main__":
	unittest.main()
