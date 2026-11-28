"""Synthetic tenant/credential tests. No database, passwords or live HTTP.

Run ``python -B kamra/tests/test_beds24_tenant.py`` independently of Frappe.
"""

import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


class D(dict):
	def __getattr__(self, key):
		return self.get(key)

	def __setattr__(self, key, value):
		self[key] = value


class ScopeDenied(Exception):
	pass


def throw(message, exception=ScopeDenied):
	raise exception(message)


_PATH = Path(__file__).resolve().parents[1]
_FRAPPE = types.SimpleNamespace(PermissionError=ScopeDenied, throw=throw)
_SPEC = importlib.util.spec_from_file_location("beds24_tenant_synthetic", _PATH / "beds24_tenant.py")
tenant = importlib.util.module_from_spec(_SPEC)
with patch.dict(sys.modules, {"frappe": _FRAPPE}):
	_SPEC.loader.exec_module(tenant)


class TenantTests(unittest.TestCase):
	def setUp(self):
		self.conn = D(name="TEST-CONNECTION", company="TEST-COMPANY", property="TEST-HOTEL",
		              provider="Beds24", external_property_id="370692", endpoint="")
		self.conn.beds24_scope_binding = tenant._seal(self.conn)
		self.stored = D(self.conn)
		self.company = D(name="TEST-COMPANY", disabled=0)
		self.hotel = D(company="TEST-COMPANY", disabled=0)
		self.user = "hotel.admin@test.invalid"
		self.roles = ["Hotel Admin"]
		self.grants = {"PMS Company": ["TEST-COMPANY"], "Property": ["TEST-HOTEL"]}
		self.frappe = types.SimpleNamespace(
			PermissionError=ScopeDenied, throw=throw, conf={"kamra_strict_property_scope": 0},
			session=D(user=self.user), local=D(),
			get_roles=Mock(side_effect=lambda user=None: self.roles),
			get_all=Mock(side_effect=lambda dt, filters, **kw: [D(for_value=value, applicable_for=None)
			                                                  for value in self.grants.get(filters["allow"], [])]),
			db=types.SimpleNamespace(get_value=Mock(side_effect=self.db_value), sql=Mock(return_value=[]),
			                        exists=Mock(return_value=False), escape=lambda v: "'" + v.replace("'", "''") + "'"))
		self.framework = patch.object(tenant, "frappe", self.frappe)
		self.framework.start()
		self.addCleanup(self.framework.stop)

	def db_value(self, doctype, name, fields, **kwargs):
		if doctype == tenant.CONNECTION:
			return self.stored
		if doctype == tenant.COMPANY:
			return self.company
		if doctype == "Property":
			return self.hotel.company if fields == "company" else self.hotel
		raise AssertionError("Unexpected synthetic lookup")

	def admin(self):
		self.frappe.session.user = "Administrator"

	def test_staff_requires_both_explicit_grants_even_legacy_scope_off(self):
		tenant.assert_connection_scope(self.conn)
		for kind in ("Property", "PMS Company"):
			with self.subTest(kind=kind):
				saved = self.grants[kind]
				self.grants[kind] = []
				with self.assertRaises(ScopeDenied):
					tenant.assert_connection_scope(self.conn)
				self.grants[kind] = saved

	def test_grants_limited_to_unrelated_doctype_do_not_authorize_beds24(self):
		self.frappe.get_all.side_effect = lambda *a, **k: [D(for_value="TEST-COMPANY", applicable_for="Folio")]
		self.assertEqual(tenant._grants(self.user, "PMS Company"), set())

	def test_ordinary_staff_role_and_guest_are_refused(self):
		for user, roles in ((self.user, ["Front Desk"]), ("Guest", ["Hotel Admin"])):
			self.frappe.session.user, self.roles = user, roles
			with self.assertRaises(ScopeDenied):
				tenant.assert_connection_scope(self.conn)

	def test_administrator_and_system_manager_need_no_grants(self):
		self.grants.clear()
		self.admin()
		tenant.assert_connection_scope(self.conn)
		self.frappe.session.user, self.roles = self.user, ["System Manager"]
		tenant.assert_connection_scope(self.conn)

	def test_property_company_mismatch_is_refused_before_grants(self):
		self.hotel.company = "OTHER-COMPANY"
		with self.assertRaises(ScopeDenied):
			tenant.assert_connection_scope(self.conn)
		self.frappe.get_all.assert_not_called()

	def test_missing_disabled_company_or_property_is_refused(self):
		for entity in (self.company, self.hotel):
			entity.disabled = 1
			with self.assertRaises(ScopeDenied):
				tenant.assert_connection_binding(self.conn)
			entity.disabled = 0
		self.company = None
		with self.assertRaises(ScopeDenied):
			tenant.assert_connection_binding(self.conn)

	def test_every_scope_component_is_checked_against_canonical_record(self):
		for field, value in (("company", "OTHER"), ("property", "OTHER"),
		                     ("provider", "Other"), ("external_property_id", "99")):
			with self.subTest(field=field):
				changed = D(self.conn)
				changed[field] = value
				with self.assertRaises(ScopeDenied):
					tenant.assert_connection_binding(changed)

	def test_missing_or_tampered_persisted_seal_fails_closed(self):
		for seal in (None, "tampered"):
			self.stored.beds24_scope_binding = seal
			with self.assertRaises(ScopeDenied):
				tenant.assert_connection_binding(self.conn)

	def test_invalid_remote_ids_are_refused(self):
		for external_id in ("", "0", "-1", "370692?x=1"):
			self.conn.external_property_id = external_id
			with self.assertRaises(ScopeDenied):
				tenant.assert_connection_binding(self.conn)

	def test_public_webhook_can_check_binding_but_not_staff_or_background_access(self):
		self.frappe.session.user = "Guest"
		self.frappe.local.request = object()
		self.assertEqual(tenant.assert_connection_binding(self.conn), ("TEST-COMPANY", "TEST-HOTEL"))
		with self.assertRaises(ScopeDenied):
			tenant.assert_connection_scope(self.conn)
		with self.assertRaises(ScopeDenied):
			tenant.assert_connection_scope(self.conn, background=True)

	def test_background_requires_real_job_or_system_context_and_no_http(self):
		with self.assertRaises(ScopeDenied):
			tenant.assert_connection_scope(self.conn, background=True)
		self.frappe.local.job = D(method="kamra.beds24_bookings.process_inbox")
		self.grants.clear()
		tenant.assert_connection_scope(self.conn, background=True)
		self.frappe.local.request = object()
		self.admin()
		with self.assertRaises(ScopeDenied):
			tenant.assert_connection_scope(self.conn, background=True)

	def test_background_still_checks_binding(self):
		self.admin()
		self.frappe.local.job = D(method="kamra.beds24_bookings.process_inbox")
		self.hotel.company = "OTHER-COMPANY"
		with self.assertRaises(ScopeDenied):
			tenant.assert_connection_scope(self.conn, background=True)

	def test_raw_rest_cannot_rebind_even_with_forged_or_removed_seal(self):
		self.admin()
		for field in tenant.SCOPE_FIELDS:
			with self.subTest(field=field):
				changed = D(self.conn)
				changed[field] = "Other"
				changed.beds24_scope_binding = tenant._seal(changed)
				with self.assertRaises(ScopeDenied):
					tenant.validate_connection(changed)
		self.conn.beds24_scope_binding = None
		tenant.validate_connection(self.conn)
		self.assertEqual(self.conn.beds24_scope_binding, self.stored.beds24_scope_binding)

	def test_legacy_credentials_cannot_be_silently_reassigned(self):
		self.admin()
		self.stored.beds24_scope_binding = None
		self.stored.company = None
		self.frappe.db.sql.return_value = [("TEST-CONNECTION",)]
		with self.assertRaises(ScopeDenied):
			tenant.validate_connection(self.conn)
		self.assertNotIn("password", self.frappe.db.sql.call_args.args[0].lower())

	def test_it_admin_can_explicitly_bind_legacy_connection_without_credentials(self):
		self.admin()
		self.stored.beds24_scope_binding = None
		self.stored.company = None
		tenant.validate_connection(self.conn)
		self.assertEqual(self.conn.beds24_scope_binding, tenant._seal(self.conn))

	def test_staff_cannot_change_company_even_when_granted_both(self):
		self.stored.beds24_scope_binding = None
		self.stored.company = None
		with self.assertRaises(ScopeDenied):
			tenant.validate_connection(self.conn)

	def test_new_connection_has_server_generated_seal_and_requires_grants(self):
		self.stored = None
		self.conn.beds24_scope_binding = "client-controlled"
		with self.assertRaises(ScopeDenied):
			tenant.validate_connection(self.conn)
		self.admin()
		tenant.validate_connection(self.conn)
		self.assertEqual(self.conn.beds24_scope_binding, tenant._seal(self.conn))
		self.frappe.session.user = self.user
		with self.assertRaises(ScopeDenied):
			tenant.validate_connection(self.conn)

	def test_scope_granted_hotel_admin_can_read_but_cannot_update_credentials_or_flags(self):
		tenant.assert_connection_scope(self.conn)
		self.assertTrue(tenant.connection_has_permission(self.conn, "read"))
		for ptype in ("write", "create", "delete", "configure"):
			self.assertFalse(tenant.connection_has_permission(self.conn, ptype))
		for field, value in (("api_key", "synthetic-new-read-only"), ("beds24_inbound_enabled", 1)):
			with self.subTest(field=field):
				changed = D(self.conn)
				changed[field] = value
				with self.assertRaisesRegex(ScopeDenied, "Only an IT administrator"):
					tenant.validate_connection(changed)

	def test_other_provider_does_not_inherit_new_requirements(self):
		self.stored = None
		tenant.validate_connection(D(provider="AioSell"))

	def test_property_assignment_requires_it_and_refuses_bound_reassignment(self):
		doc = D(name="TEST-HOTEL", company="OTHER-COMPANY", is_new=lambda: False)
		with self.assertRaises(ScopeDenied):
			tenant.validate_property_company(doc)
		self.admin()
		self.frappe.db.exists.return_value = True
		with self.assertRaises(ScopeDenied):
			tenant.validate_property_company(doc)

	def test_property_rename_with_connection_is_refused(self):
		self.frappe.db.exists.return_value = True
		with self.assertRaises(ScopeDenied):
			tenant.assert_property_rename_allowed("TEST-HOTEL")

	def test_company_and_connection_reads_fail_closed_without_grants(self):
		self.assertTrue(tenant.company_has_permission(self.company, "read"))
		self.assertFalse(tenant.company_has_permission(self.company, "write"))
		self.assertTrue(tenant.connection_has_permission(self.conn, "read"))
		self.grants.clear()
		self.assertFalse(tenant.company_has_permission(self.company, "read"))
		self.assertFalse(tenant.connection_has_permission(self.conn, "read"))
		self.assertEqual(tenant.company_query_conditions(), "1=0")
		self.assertIn("!= 'Beds24'", tenant.connection_query_conditions())

	def test_metadata_permissions_require_connection_scope_and_matching_property(self):
		for doctype in tenant.SCOPED_RECORDS:
			row = D(doctype=doctype, connection=self.conn.name,
			        property=self.conn.property, company=self.conn.company)
			with self.subTest(doctype=doctype):
				self.assertTrue(tenant.record_has_permission(row, "read"))
				if doctype in tenant.PROPERTY_RECORDS:
					row.property = "OTHER-HOTEL"
					self.assertFalse(tenant.record_has_permission(row, "read"))
		row = D(doctype="Beds24 DEV Snapshot", connection=self.conn.name,
		        property=self.conn.property, company="OTHER-COMPANY")
		self.assertFalse(tenant.record_has_permission(row, "read"))

	def test_metadata_query_is_allowlisted_and_always_requires_both_grants(self):
		self.assertEqual(tenant.record_query_conditions(doctype="bad` SQL"), "1=0")
		for doctype in tenant.SCOPED_RECORDS:
			condition = tenant.record_query_conditions(doctype=doctype)
			self.assertIn("cn.`company` IN ('TEST-COMPANY')", condition)
			self.assertIn("cn.`property` IN ('TEST-HOTEL')", condition)
			if doctype in tenant.PROPERTY_RECORDS:
				self.assertIn(f"`tab{doctype}`.`property`=cn.`property`", condition)
		self.grants["PMS Company"] = []
		self.assertEqual(tenant.record_query_conditions(doctype="Beds24 Booking Inbox"), "1=0")

	def test_conditional_metadata_preserves_non_beds24_provider_behavior(self):
		self.stored.provider = "Channex"
		for doctype in tenant.CONDITIONAL_RECORDS:
			row = D(doctype=doctype, connection=self.conn.name)
			self.assertTrue(tenant.record_has_permission(row, "read"))
			self.grants.clear()
			self.assertIn("!='Beds24'", tenant.record_query_conditions(doctype=doctype))
		self.assertFalse(tenant.record_has_permission(D(doctype="Beds24 Poll State", connection=self.conn.name), "read"))

	def test_mapping_scope_checks_old_unowned_connection_before_move_or_delete(self):
		doc = D(name="TEST-MAPPING", connection="OWNED", is_new=lambda: False)
		self.frappe.db.get_value.side_effect = lambda *a, **k: "UNOWNED"
		self.frappe.get_doc = Mock(side_effect=lambda dt, name: D(provider="Beds24", name=name))
		with patch.object(tenant, "assert_connection_scope") as guard:
			tenant.assert_mapping_scope(doc)
			self.assertEqual({call.args[0].name for call in guard.call_args_list}, {"OWNED", "UNOWNED"})
		with patch.object(tenant, "assert_connection_scope", side_effect=ScopeDenied("denied")):
			with self.assertRaises(ScopeDenied):
				tenant.assert_mapping_scope(doc)

	def test_mismatched_transport_rejects_before_secret_read_or_http(self):
		spec = importlib.util.spec_from_file_location("tenant_adapter_synthetic", _PATH / "channels" / "beds24.py")
		adapter = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(adapter)
		self.conn.get_password = Mock()
		self.hotel.company = "OTHER-COMPANY"
		with patch.dict(sys.modules, {"kamra.beds24_tenant": tenant}), \
				patch.object(adapter.Client, "_http") as http, self.assertRaises(ScopeDenied):
			adapter.Client(self.conn).request("GET", "properties")
		self.conn.get_password.assert_not_called()
		http.assert_not_called()

	def test_schema_uses_encrypted_password_fields_and_optional_property_company(self):
		base = _PATH / "kamra" / "doctype"
		connection = json.loads((base / "channel_manager_connection" / "channel_manager_connection.json").read_text())
		fields = {row["fieldname"]: row for row in connection["fields"]}
		for field in tenant.SECRET_FIELDS:
			self.assertEqual(fields[field]["fieldtype"], "Password")
		prop = json.loads((base / "property" / "property.json").read_text())
		company = next(row for row in prop["fields"] if row["fieldname"] == "company")
		self.assertEqual(company["options"], "PMS Company")
		self.assertFalse(company.get("reqd"))


class AllocationTargetTests(unittest.TestCase):
	"""Remote identity counts are global; no company/property data is returned."""
	def setUp(self):
		self.rows = []
		self.frappe = types.SimpleNamespace(PermissionError=ScopeDenied, throw=throw,
			db=types.SimpleNamespace(sql=Mock(side_effect=self.current_rows),
				get_value=Mock(side_effect=self.stored_row),
				get_column_index=Mock(return_value=D(Key_name="beds24_target_key"))))
		self.framework = patch.object(tenant, "frappe", self.frappe)
		self.framework.start()
		self.addCleanup(self.framework.stop)

	def conn(self, name="CURRENT", target="123", explicit=False, **values):
		row = D(name=name, provider="Beds24", external_property_id=target,
			inventory_scope="Explicit Daily Rooms" if explicit else "Legacy Room Type",
			beds24_target_key=tenant.allocation_target_key(target))
		row.update(values)
		return row

	def current_rows(self, query, params, **kwargs):
		self.assertIn("FOR UPDATE", query)
		self.assertIn("FORCE INDEX", query)
		self.assertIn("WHERE beds24_target_key=%s", query)
		self.assertNotIn("REGEXP_REPLACE", query)
		self.assertNotIn("CAST(", query)
		self.assertNotIn("active=", query)
		self.assertNotIn("company=", query)
		self.assertNotIn("property=", query)
		self.assertEqual(params, (tenant.allocation_target_key("123"),))
		return self.rows

	def stored_row(self, doctype, name, fields, **kwargs):
		self.assertEqual(doctype, tenant.CONNECTION)
		self.assertTrue(kwargs.get("for_update"))
		return next((row for row in self.rows if row.name == name), None)

	def test_all_legacy_duplicate_bindings_preserve_existing_behavior(self):
		self.rows = [self.conn(), self.conn("OTHER", company="OTHER-COMPANY", property="OTHER-PROPERTY", active=1)]
		tenant.assert_allocation_target_exclusive(self.conn())

	def test_only_current_explicit_binding_is_allowed(self):
		self.rows = [self.conn(explicit=True)]
		tenant.assert_allocation_target_exclusive(self.conn(explicit=True))

	def test_pending_new_explicit_without_saved_binding_is_allowed(self):
		tenant.assert_allocation_target_exclusive(self.conn(name="NEW-DRAFT", explicit=True))

	def test_pending_new_explicit_refuses_saved_legacy_binding(self):
		self.rows = [self.conn("EXISTING", active=0)]
		with self.assertRaises(tenant.AllocationTargetConflict):
			tenant.assert_allocation_target_exclusive(self.conn("NEW-DRAFT", explicit=True))

	def test_pending_new_legacy_refuses_saved_explicit_binding(self):
		self.rows = [self.conn("EXISTING", explicit=True, active=0)]
		with self.assertRaises(tenant.AllocationTargetConflict):
			tenant.assert_allocation_target_exclusive(self.conn("NEW-DRAFT"))

	def test_same_remote_different_company_and_property_still_conflicts(self):
		self.rows = [self.conn(explicit=True), self.conn("FOREIGN-CONNECTION", active=0,
			company="PRIVATE-FOREIGN-COMPANY", property="PRIVATE-FOREIGN-PROPERTY")]
		with self.assertRaises(tenant.AllocationTargetConflict) as caught:
			tenant.assert_allocation_target_exclusive(self.conn(explicit=True))
		self.assertNotIn("PRIVATE-FOREIGN", str(caught.exception))
		self.assertNotIn("FOREIGN-CONNECTION", str(caught.exception))

	def test_inactive_duplicate_explicit_binding_conflicts_with_legacy_runtime(self):
		self.rows = [self.conn(), self.conn("OTHER", explicit=True, active=0)]
		with self.assertRaises(tenant.AllocationTargetConflict):
			tenant.assert_allocation_target_exclusive(self.conn())

	def test_whitespace_and_leading_zero_aliases_are_the_same_target(self):
		for alias in ("00123", "  000123  ", "\t00123\n", "\u00a000123\u00a0"):
			self.rows = [self.conn(), self.conn("OTHER", target=alias, explicit=True)]
			with self.subTest(alias=alias), self.assertRaises(tenant.AllocationTargetConflict):
				tenant.assert_allocation_target_exclusive(self.conn())

	def test_current_alias_is_normalized_before_current_read(self):
		self.rows = [self.conn(target="00123", explicit=True)]
		tenant.assert_allocation_target_exclusive(self.conn(target=" \t000123\n", explicit=True))

	def test_scope_change_on_same_saved_binding_does_not_double_count_it(self):
		self.rows = [self.conn()]
		tenant.assert_allocation_target_exclusive(self.conn(explicit=True))

	def test_saved_explicit_mode_cannot_be_hidden_by_stale_legacy_object(self):
		self.rows = [self.conn(explicit=True), self.conn("OTHER")]
		with self.assertRaises(tenant.AllocationTargetConflict):
			tenant.assert_allocation_target_exclusive(self.conn())

	def test_unrelated_remote_target_does_not_conflict(self):
		self.rows = [self.conn(), self.conn("OTHER", target="124", explicit=True)]
		tenant.assert_allocation_target_exclusive(self.conn())

	def test_invalid_numeric_candidates_are_filtered_by_exact_identity(self):
		self.rows = [self.conn(explicit=True), self.conn("INVALID", target="123junk", explicit=True)]
		tenant.assert_allocation_target_exclusive(self.conn(explicit=True))

	def test_invalid_explicit_ids_fail_before_query(self):
		for target in (None, "", "0", "000", "123x", "+123", "1.23", True, "١٢٣"):
			with self.subTest(target=target), self.assertRaises(tenant.AllocationTargetConflict):
				tenant.assert_allocation_target_exclusive(self.conn(target=target, explicit=True))
		self.frappe.db.sql.assert_not_called()

	def test_legacy_invalid_id_still_uses_existing_validation_path(self):
		tenant.assert_allocation_target_exclusive(self.conn(target="legacy-invalid"))
		self.frappe.db.sql.assert_not_called()

	def test_non_beds_provider_does_not_query_or_change_behavior(self):
		tenant.assert_allocation_target_exclusive(self.conn(provider="Channex", explicit=True))
		self.frappe.db.sql.assert_not_called()

	def test_very_long_numeric_alias_does_not_lose_identity_precision(self):
		target = "1" + "2" * 90
		self.rows = [self.conn(target=target), self.conn("OTHER", target="000" + target, explicit=True)]
		self.frappe.db.sql.side_effect = None
		self.frappe.db.sql.return_value = self.rows
		with self.assertRaises(tenant.AllocationTargetConflict):
			tenant.assert_allocation_target_exclusive(self.conn(target=target))

	def test_lock_errors_propagate_instead_of_authorizing_a_duplicate(self):
		self.frappe.db.sql.side_effect = RuntimeError("synthetic deadlock")
		with self.assertRaisesRegex(RuntimeError, "synthetic deadlock"):
			tenant.assert_allocation_target_exclusive(self.conn(explicit=True))

	def test_derived_key_is_canonical_sha256_and_rejects_invalid_ids(self):
		import hashlib
		expected = hashlib.sha256(b"123").hexdigest()
		for value in (123, "123", "000123", " \t00123\n"):
			self.assertEqual(tenant.allocation_target_key(value), expected)
		for value in (None, "", "0", "123x", "+123", "١٢٣"):
			self.assertIsNone(tenant.allocation_target_key(value))

	def test_server_sync_overwrites_forged_key_and_clears_non_beds_keys(self):
		doc = self.conn(beds24_target_key="forged")
		tenant.sync_allocation_target_key(doc)
		self.assertEqual(doc.beds24_target_key, tenant.allocation_target_key("123"))
		doc.provider = "Channex"
		tenant.sync_allocation_target_key(doc)
		self.assertIsNone(doc.beds24_target_key)

	def test_missing_or_unknown_index_never_falls_back_to_scan(self):
		for index in (None, D(Key_name="untrusted-index"), D(Key_name="beds24_target_key`); DROP TABLE x")):
			self.frappe.db.get_column_index.return_value = index
			with self.subTest(index=index), self.assertRaises(tenant.AllocationTargetConflict):
				tenant.assert_allocation_target_exclusive(self.conn(explicit=True))
		self.frappe.db.sql.assert_not_called()

	def test_fresh_and_upgrade_index_names_are_explicitly_forced(self):
		for name in ("beds24_target_key", "beds24_target_key_index"):
			self.frappe.db.get_column_index.return_value = D(Key_name=name)
			tenant.assert_allocation_target_exclusive(self.conn(explicit=True))
			self.assertIn("FORCE INDEX (`" + name + "`)", self.frappe.db.sql.call_args.args[0])
		self.frappe.db.get_column_index.assert_called_with("tabChannel Manager Connection", "beds24_target_key")

	def test_missing_or_forged_current_key_fails_before_index_query(self):
		for key in (None, "forged", "0" * 64):
			with self.subTest(key=key), self.assertRaises(tenant.AllocationTargetConflict):
				tenant.assert_allocation_target_exclusive(self.conn(beds24_target_key=key))
		self.frappe.db.get_column_index.assert_not_called()
		self.frappe.db.sql.assert_not_called()

	def test_bad_own_stored_key_fails_even_if_caller_key_is_correct(self):
		self.rows = [self.conn(beds24_target_key=None)]
		with self.assertRaisesRegex(tenant.AllocationTargetConflict, "Stored allocation"):
			tenant.assert_allocation_target_exclusive(self.conn())
		self.frappe.db.sql.assert_not_called()

	def test_pending_rebind_checks_stored_key_against_its_own_old_id(self):
		self.rows = [self.conn(target="124")]
		tenant.assert_allocation_target_exclusive(self.conn(target="123"))


if __name__ == "__main__":
	unittest.main()
