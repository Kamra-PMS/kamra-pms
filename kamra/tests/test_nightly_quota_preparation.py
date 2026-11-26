"""Real source-closed runtime guard tests; prepared engine policy is never injected.

Storage/framework are synthetic here. Installed generic ORM/API and concurrent
publisher/admission contracts run separately on a strict disposable CI site.
"""
import importlib.util
import runpy
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


class D(dict):
	__getattr__ = dict.get

	def is_new(self):
		return self.get("_new", True)


class PreparationTests(unittest.TestCase):
	def setUp(self):
		self.f = types.ModuleType("frappe")
		self.f.db = Mock()
		self.f.db.table_exists.return_value = True
		self.f.db.sql.return_value = []
		self.f.conf = {"nightly_sales_pilot_properties": ["P"], "developer_mode": 1}
		self.f.flags = D(in_test=True, nightly_sales_enabled=True)
		self.f.get_roles = Mock(return_value=["System Manager", "Administrator"])
		self.f.ValidationError = ValueError
		self.f.PermissionError = PermissionError
		self.f.throw = Mock(side_effect=lambda message, exc=ValueError: (_ for _ in ()).throw(exc(message)))
		self.enterContext(patch.dict(sys.modules, {"frappe": self.f}))
		spec = importlib.util.spec_from_file_location("quota_preparation_under_test", ROOT / "nightly_quota.py")
		self.q = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(self.q)

	def row(self, **values):
		return D(dict(name="POL", property="P", enabled=0), **values)

	def code(self, expected, fn, *args):
		with self.assertRaises(self.q.math.QuotaError) as caught:
			fn(*args)
		self.assertEqual(caught.exception.code, expected)

	def no_mutation_or_lock(self):
		self.f.db.get_value.assert_not_called()
		self.f.db.set_value.assert_not_called()
		self.f.db.commit.assert_not_called()
		self.f.db.rollback.assert_not_called()
		for call in self.f.db.sql.call_args_list:
			query = call.args[0].upper()
			self.assertTrue(query.lstrip().startswith("SELECT"))
			self.assertNotIn("FOR UPDATE", query)
			self.assertNotIn("LOCK IN", query)

	def test_missing_table_is_nonlocking_legacy(self):
		self.f.db.table_exists.return_value = False
		self.assertIsNone(self.q._policy("P"))
		self.f.db.sql.assert_not_called()
		self.no_mutation_or_lock()

	def test_absent_and_disabled_rows_never_add_inventory_locks(self):
		for rows in ([], [self.row()], [self.row(enabled="0")]):
			with self.subTest(rows=rows):
				self.f.db.sql.return_value = rows
				self.assertIsNone(self.q._policy("P"))
				self.assertFalse(self.q.enabled("P"))
				self.q.assert_publication_allowed("P")
				self.assertFalse(self.q.validate_reservation(D(property="P", name="EXISTING", _new=False)))
		self.no_mutation_or_lock()

	def test_persisted_on_is_refused_before_legacy_fallback(self):
		for value in (1, True, "1"):
			with self.subTest(value=value):
				self.f.db.sql.return_value = [self.row(enabled=value)]
				self.code("quota_implementation_closed", self.q._policy, "P")
				self.code("quota_implementation_closed", self.q.assert_publication_allowed, "P")
		self.no_mutation_or_lock()

	def test_malformed_and_duplicate_rows_are_never_treated_as_off(self):
		for value in (None, 2, "false", "", 0.0, [], {}):
			with self.subTest(value=value):
				self.f.db.sql.return_value = [self.row(enabled=value)]
				self.code("malformed_policy", self.q._policy, "P")
		self.f.db.sql.return_value = [self.row(), self.row(name="POL2")]
		self.code("duplicate_policy", self.q._policy, "P")
		self.no_mutation_or_lock()

	def test_actual_publication_entrypoint_refuses_corrupt_rows_before_provider(self):
		import ast
		import types
		source = (ROOT / "channel_manager.py").read_text(encoding="utf-8")
		node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "push_ari")
		node.decorator_list = []
		provider = Mock()
		conn = D(property="P", name="CMC", provider="STAAH", active=1)
		self.f.get_doc = Mock(return_value=conn)
		ns = {"frappe": self.f, "provider_for": provider}
		exec(compile(ast.Module(body=[node], type_ignores=[]), str(ROOT / "channel_manager.py"), "exec"), ns)
		with patch.dict(sys.modules, {"kamra.nightly_quota": self.q}):
			for rows, code in [([self.row(enabled=1)], "quota_implementation_closed"),
				([self.row(), self.row(name="DUP")], "duplicate_policy"),
				([self.row(enabled=None)], "malformed_policy")]:
				with self.subTest(code=code):
					self.f.db.sql.return_value = rows
					self.code(code, ns["push_ari"], "CMC")
		provider.assert_not_called()
		self.no_mutation_or_lock()

	def migration_rows(self, rows, duplicates=None, **schema_changes):
		schema = D(data_type="varchar", max_length=140, policy_collation="utf8mb4_unicode_ci",
			property_collation="utf8mb4_unicode_ci", default_collation="utf8mb4_unicode_ci")
		schema.update(schema_changes)
		def read(query, *args, **kwargs):
			if "information_schema.COLUMNS" in query:
				return [schema]
			if "HAVING COUNT(*)" in query:
				return duplicates or []
			return rows
		self.f.db.sql.side_effect = read

	def test_migration_scans_all_rows_without_writes_limits_or_locks(self):
		self.migration_rows([self.row(), self.row(name="Q", property="Q")])
		self.q.assert_preparation_migration_safe()
		self.assertNotIn("LIMIT", self.f.db.sql.call_args.args[0].upper())
		self.no_mutation_or_lock()

	def test_migration_refuses_on_duplicate_and_malformed_before_changes(self):
		for rows, code in [([self.row(enabled=1)], "quota_implementation_closed"),
			([self.row(), self.row(name="Q")], "duplicate_policy"),
			([self.row(property="")], "malformed_policy"),
			([self.row(enabled=None)], "malformed_policy")]:
			with self.subTest(code=code):
				self.migration_rows(rows, duplicates=[D(property="P")] if code == "duplicate_policy" else [])
				self.code(code, self.q.assert_preparation_migration_safe)
		self.no_mutation_or_lock()

	def test_migration_uses_database_collation_for_case_and_accent_duplicates(self):
		for first, second in (("P", "p"), ("Cafe", "Café")):
			with self.subTest(first=first, second=second):
				self.migration_rows([self.row(property=first), self.row(name="OTHER", property=second)],
					duplicates=[D(property=first)])
				self.code("duplicate_policy", self.q.assert_preparation_migration_safe)
		self.no_mutation_or_lock()

	def test_migration_refuses_unexpected_link_schema_before_grouping_or_ddl(self):
		for changes in ({"policy_collation": "utf8mb4_bin"}, {"max_length": 255},
			{"data_type": "text"}, {"property_collation": None},
			{"policy_collation": "utf8mb4_bin", "property_collation": "utf8mb4_bin", "default_collation": "utf8mb4_bin"}):
			with self.subTest(changes=changes):
				self.f.db.sql.reset_mock()
				self.migration_rows([], **changes)
				self.code("policy_schema_unexpected", self.q.assert_preparation_migration_safe)
				self.assertEqual(self.f.db.sql.call_count, 1)
		self.no_mutation_or_lock()

	def test_no_config_role_or_caller_flag_opens_activation(self):
		for value in (1, True, "1", 2, "true"):
			with self.subTest(value=value):
				doc = D(property="P", enabled=value, flags=D(ignore_validate=True, ignore_permissions=True))
				with self.assertRaisesRegex(ValueError, "activation is closed"):
					self.q.validate_policy(doc)
		self.f.db.get_value.assert_not_called()
		self.f.db.sql.assert_not_called()

	def test_before_validate_and_migration_wired_without_inventory_locking_hooks(self):
		hooks = runpy.run_path(str(ROOT / "hooks.py"))
		self.assertIn("kamra.nightly_quota.validate_policy", hooks["doc_events"]["Nightly Sales Policy"]["before_validate"])
		self.assertIn("kamra.nightly_quota.guard_policy_delete", hooks["doc_events"]["Nightly Sales Policy"]["on_trash"])
		self.assertIn("kamra.nightly_quota.assert_preparation_migration_safe", hooks["before_migrate"])
		self.assertNotIn("kamra.inventory_lock.InventoryLockMixin", repr(hooks["extend_doctype_class"]))
		for doctype in ("Reservation", "Room", "Room Block", "Room Type", "Sellable Unit", "Group Booking", "Channel Manager Connection"):
			self.assertNotIn("kamra.nightly_quota.guard_inventory_mutation", repr(hooks["doc_events"].get(doctype)))

	def test_native_site_guard_runs_before_framework_fixture_setup(self):
		import ast
		import os
		import types
		calls = []
		class Framework:
			@classmethod
			def setUpClass(cls):
				calls.append("framework-fixtures")
		source = (ROOT / "tests" / "test_quota_preparation_integration.py").read_text(encoding="utf-8")
		node = next(n for n in ast.parse(source).body if isinstance(n, ast.ClassDef)
			and n.name == "QuotaPreparationIntegrationTest")
		ns = {"IntegrationTestCase": Framework, "frappe": self.f, "os": os,
			"SITE": "test_quota_preparation.test"}
		exec(compile(ast.Module(body=[node], type_ignores=[]), "native-site-guard", "exec"), ns)
		self.f.local = types.SimpleNamespace(site="some-other-site")
		self.f.conf["allow_tests"] = True
		with patch.dict(os.environ, {"KAMRA_QUOTA_PREPARATION_TEST_SITE": ns["SITE"]}):
			with self.assertRaisesRegex(RuntimeError, "disposable"):
				ns["QuotaPreparationIntegrationTest"].setUpClass()
			self.assertEqual(calls, [])
			self.f.local.site = ns["SITE"]
			ns["QuotaPreparationIntegrationTest"].setUpClass()
		self.assertEqual(calls, ["framework-fixtures"])
		self.no_mutation_or_lock()

	def test_live_deactivation_guard_still_runs_in_before_validate(self):
		doc = D(name="POL", property="P", enabled=0, _new=False, global_limit=0, type_quotas=[], overrides=[])
		self.f.db.get_value.side_effect = lambda dt, name, field, **kw: D(property="P", enabled=1) if isinstance(field, list) else "P"
		self.f.db.sql.return_value = [("LIVE",)]
		with self.assertRaisesRegex(ValueError, "live_inventory_prevents_policy_disable"):
			self.q.validate_policy(doc, "before_validate")
		self.f.db.set_value.assert_not_called()


if __name__ == "__main__":
	unittest.main()
