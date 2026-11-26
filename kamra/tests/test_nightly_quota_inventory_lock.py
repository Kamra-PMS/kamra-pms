"""Synthetic cooperative MRO tests, not native Frappe/DB concurrency proof."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


class D(dict):
	def __getattr__(self, key):
		return self.get(key)


class InventoryLockTests(unittest.TestCase):
	def setUp(self):
		self.events = []
		self.rows = {}
		self.dependencies = {("Room Type", "STD"): "P", ("Room", "R"): "P"}
		self.frappe = types.ModuleType("frappe")
		self.frappe.ValidationError = ValueError
		self.frappe.throw = Mock(side_effect=lambda message, exc=ValueError: (_ for _ in ()).throw(exc(message)))
		self.frappe.db = Mock()
		self.frappe.db.get_value.side_effect = self.get_value
		self.enterContext(patch.dict(sys.modules, {"frappe": self.frappe}))
		path = Path(__file__).resolve().parents[1] / "inventory_lock.py"
		spec = importlib.util.spec_from_file_location("inventory_lock_under_test", path)
		self.module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(self.module)
		events = self.events

		class Base(D):
			def _save(self, *args, **kwargs):
				events.append(("framework-check-if-latest", args, kwargs))
				if self.get("new_dispatch"):
					return self.insert(*args, **kwargs)
				return "saved"

			def insert(self, *args, **kwargs):
				events.append(("framework-insert", args, kwargs))
				return "inserted"

		self.Doc = type("ExtendedDocument", (self.module.InventoryLockMixin, Base), {})

	def get_value(self, doctype, name, fields, as_dict=False, for_update=False):
		self.events.append(("db", doctype, name, tuple(fields) if isinstance(fields, list) else fields, for_update))
		if doctype == "Property":
			return name if name != "MISSING" else None
		if fields == "property":
			return self.dependencies.get((doctype, name))
		return self.rows.get((doctype, name))

	def doc(self, **values):
		row = self.Doc(doctype="Reservation", name="RES", property="P", room_type="STD", room=None)
		row.update(values)
		return row

	def property_locks(self):
		return [e[2] for e in self.events if e[:2] == ("db", "Property") and e[-1]]

	def test_save_properties_precede_framework_freshness_row_lock(self):
		self.rows[("Reservation", "RES")] = D(property="P", room_type="STD", room=None)
		self.assertEqual(self.doc()._save(ignore_permissions=False, ignore_version=False), "saved")
		property_index = next(i for i, e in enumerate(self.events) if e[:2] == ("db", "Property"))
		row_index = next(i for i, e in enumerate(self.events) if e[:3] == ("db", "Reservation", "RES") and e[-1])
		framework_index = next(i for i, e in enumerate(self.events) if e[0] == "framework-check-if-latest")
		self.assertLess(property_index, row_index)
		self.assertLess(row_index, framework_index)
		self.assertEqual(self.events[-1][2], {"ignore_permissions": False, "ignore_version": False})
		self.frappe.db.commit.assert_not_called()

	def test_direct_insert_preserves_all_arguments_and_locks_first(self):
		result = self.doc(name=None).insert(True, True, False, False, "NAMED", True)
		self.assertEqual(result, "inserted")
		self.assertEqual(self.property_locks(), ["P"])
		self.assertEqual(self.events[-1], ("framework-insert", (True, True, False, False, "NAMED", True), {}))

	def test_new_save_dispatch_to_insert_rechecks_without_recursion(self):
		self.assertEqual(self.doc(name=None, new_dispatch=True)._save(ignore_version=True), "inserted")
		self.assertEqual(self.property_locks(), ["P", "P"])
		self.assertEqual(sum(e[0] == "framework-insert" for e in self.events), 1)

	def test_old_and_new_and_bound_properties_lock_in_sorted_order(self):
		self.rows[("Reservation", "RES")] = D(property="Z", room_type="OLD", room="OLDROOM")
		self.dependencies.update({("Room Type", "OLD"): "Z", ("Room", "OLDROOM"): "Z",
		                          ("Room Type", "STD"): "A", ("Room", "R"): "B"})
		quota = types.ModuleType("kamra.nightly_quota")
		quota.enabled = Mock(return_value=False)
		with patch.dict(sys.modules, {"kamra.nightly_quota": quota}):
			self.doc(property="A", room="R")._save()
		self.assertEqual(self.property_locks(), ["A", "B", "Z"])
		first_row_lock = next(i for i, e in enumerate(self.events) if e[:3] == ("db", "Reservation", "RES") and e[-1])
		self.assertTrue(all(i < first_row_lock for i, e in enumerate(self.events) if e[:2] == ("db", "Property")))

	def test_enabled_old_property_cannot_move_to_legacy_target(self):
		self.rows[("Reservation", "RES")] = D(property="Z", room_type="OLD", room=None)
		self.dependencies[("Room Type", "OLD")] = "Z"
		quota = types.ModuleType("kamra.nightly_quota")
		quota.enabled = Mock(side_effect=lambda property: property == "Z")
		with patch.dict(sys.modules, {"kamra.nightly_quota": quota}):
			with self.assertRaisesRegex(ValueError, "property_change_unsupported"):
				self.doc()._save()
		self.assertEqual(self.property_locks(), ["P", "Z"])
		self.assertFalse(any(e[0].startswith("framework") for e in self.events))

	def test_identity_changed_while_waiting_refused_without_new_property_lock(self):
		old = D(property="P", room_type="STD", room=None)
		self.rows[("Reservation", "RES")] = old
		original = self.get_value

		def racing(doctype, name, fields, **kwargs):
			if doctype == "Property":
				self.rows[("Reservation", "RES")] = D(old, property="UNOBSERVED")
			return original(doctype, name, fields, **kwargs)

		self.frappe.db.get_value.side_effect = racing
		with self.assertRaisesRegex(ValueError, "identity_changed_retry"):
			self.doc()._save()
		self.assertEqual(self.property_locks(), ["P"])
		self.assertFalse(any(e[0].startswith("framework") for e in self.events))

	def test_dependency_move_after_hint_is_refused_before_framework(self):
		original = self.get_value

		def racing(doctype, name, fields, **kwargs):
			if doctype == "Property":
				self.dependencies[("Room Type", "STD")] = "UNOBSERVED"
			return original(doctype, name, fields, **kwargs)

		self.frappe.db.get_value.side_effect = racing
		with self.assertRaisesRegex(ValueError, "bound_identity_changed_retry"):
			self.doc(name=None).insert()
		self.assertEqual(self.property_locks(), ["P"])

	def test_row_disappearing_after_hint_is_refused(self):
		self.rows[("Reservation", "RES")] = D(property="P", room_type="STD", room=None)
		original = self.get_value

		def racing(doctype, name, fields, **kwargs):
			if doctype == "Property":
				self.rows.pop(("Reservation", "RES"), None)
			return original(doctype, name, fields, **kwargs)

		self.frappe.db.get_value.side_effect = racing
		with self.assertRaisesRegex(ValueError, "identity_changed_retry"):
			self.doc()._save()

	def test_all_hooked_models_use_property_first_contract(self):
		for doctype in self.module._IDENTITY_FIELDS:
			with self.subTest(doctype=doctype):
				self.events.clear()
				self.assertEqual(self.doc(doctype=doctype, name=None).insert(), "inserted")
				self.assertEqual(self.property_locks(), ["P"])

	def test_flags_cannot_skip_guard_and_unknown_identity_refused(self):
		for doc in (self.doc(property=None, room_type=None), self.doc(doctype="Unexpected")):
			with self.subTest(doc=doc):
				with self.assertRaises(ValueError):
					doc._save()
		self.assertFalse(any(e[0].startswith("framework") for e in self.events))


if __name__ == "__main__":
	unittest.main()
