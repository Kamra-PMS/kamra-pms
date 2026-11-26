"""Offline Desk navigation policy checks: no site, tenant or HTTP calls.

Run ``python -B kamra/tests/test_desk_navigation.py`` independently of Frappe.
These tests keep authorization/routing payloads intact while inspecting the
presentation policy. Existing backend scope tests remain the access checks.
"""

import copy
import importlib.util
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


_PATH = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("desk_navigation_synthetic", _PATH / "desk_navigation.py")
navigation = importlib.util.module_from_spec(_SPEC)
with patch.dict(sys.modules, {"frappe": types.SimpleNamespace(_=lambda text: text)}):
	_SPEC.loader.exec_module(navigation)


def boot_payload():
	return D(
		user=D(name="setup@test.invalid", roles=["System Manager"],
		       can_read=["PMS Company", "Property", "User", "DocType"],
		       can_write=["PMS Company", "Property"], can_create=["Property"]),
		workspaces=D(pages=[D(name="Build", public=1), D(name="Kamra", public=1),
		                    D(name="Personal Notes", public=0, for_user="setup@test.invalid")],
		             has_access=True, has_create_access=True),
		page_info={"permission-manager": {"title": "Role Permission Manager"}},
		allowed_reports={"Synthetic Report": {"ref_doctype": "Property"}},
		doctype_layouts=[D(name="Property", route="kamra/property", document_type="Property")],
		module_app={"kamra": "kamra", "core": "frappe"},
		module_wise_workspaces={"Kamra": ["Kamra"], "Core": ["Build"]},
		home_page="desktop",
		workspace_sidebar_item={
			"kamra": D(label="Kamra", app="kamra", module="Kamra", items=[
				D(type="Link", link_type="DocType", link_to="Property", label="Property"),
				D(type="Link", link_type="DocType", link_to="PMS Company", label="PMS Company"),
			]),
			"build": D(label="Build", app="frappe", module="Core", items=[
				D(type="Link", link_type="DocType", link_to="DocType", label="DocType"),
				D(type="Link", link_type="DocType", link_to="Client Script", label="Client Script"),
			]),
		},
		desktop_icons=[D(label="Build", link_to="Build", icon_type="Link"),
		               D(label="Kamra", link_to="Kamra", icon_type="Link")],
		app_data=[D(app_name="frappe", workspaces=["Build"]),
		          D(app_name="kamra", workspaces=["Kamra"])],
		apps_data=D(apps=[D(name="frappe", route="/desk"), D(name="kamra", route="/")]),
	)


class DeskNavigationTests(unittest.TestCase):
	def setUp(self):
		self.roles = ["System Manager"]
		self.readable = {"PMS Company", "Property"}
		self.frappe = types.SimpleNamespace(
			_=lambda text: text,
			conf=D(), session=D(user="setup@test.invalid"),
			get_roles=Mock(side_effect=lambda *args, **kwargs: self.roles),
			has_permission=Mock(side_effect=self.has_permission),
			db=Mock(name="database"),
			get_doc=Mock(name="get_doc"), get_all=Mock(name="get_all"),
			set_user=Mock(name="set_user"),
		)
		self.framework = patch.object(navigation, "frappe", self.frappe)
		self.framework.start()
		self.addCleanup(self.framework.stop)
		self.boot = boot_payload()

	def tearDown(self):
		# A boot presentation policy must never write records or switch identity.
		self.assertEqual(self.frappe.db.mock_calls, [])
		self.frappe.get_doc.assert_not_called()
		self.frappe.get_all.assert_not_called()
		self.frappe.set_user.assert_not_called()

	def has_permission(self, doctype, ptype="read", **kwargs):
		self.assertEqual(ptype, "read")
		return doctype in self.readable

	def apply(self):
		navigation.boot_session(self.boot)
		return self.boot.get("kamra_desk_navigation")

	def labels(self, policy):
		return {link["label"] for link in policy["links"]}

	def test_administrator_retains_all_existing_navigation(self):
		self.frappe.session.user = "Administrator"
		before = copy.deepcopy(self.boot)
		self.apply()
		self.assertEqual(self.boot, before)

	def test_guest_receives_no_desk_policy(self):
		self.frappe.session.user = "Guest"
		before = copy.deepcopy(self.boot)
		self.apply()
		self.assertEqual(self.boot, before)

	def test_disable_switch_restores_original_payload(self):
		for value in (0, "0", False):
			with self.subTest(value=value):
				self.frappe.conf.kamra_desk_navigation_enabled = value
				before = copy.deepcopy(self.boot)
				self.apply()
				self.assertEqual(self.boot, before)

	def test_default_system_manager_gets_compact_setup(self):
		policy = self.apply()
		self.assertEqual(policy["mode"], "setup")
		self.assertTrue({"PMS Company", "Property"}.issubset(self.labels(policy)))

	def test_mixed_system_manager_and_business_roles_stay_compact(self):
		self.roles = ["System Manager", "Hotel Admin", "Front Desk"]
		self.assertEqual(self.apply()["mode"], "setup")

	def test_business_and_custom_roles_get_product_navigation(self):
		for roles in (["Hotel Admin"], ["Front Desk"], ["Finance"],
		              ["Revenue Manager"], ["Housekeeping"],
		              ["Workspace Manager"], ["Script Manager"],
		              ["Custom Setup"], ["Hotel Admin", "Custom Setup"], []):
			with self.subTest(roles=roles):
				self.roles = roles
				self.boot = boot_payload()
				policy = self.apply()
				self.assertEqual(policy["mode"], "product")
				self.assertEqual(policy["links"], [{"label": "TravigoPMS", "url": "/"}])
		self.frappe.has_permission.assert_not_called()

	def test_exact_technical_user_and_system_manager_keep_original_navigation(self):
		self.frappe.conf.kamra_desk_technical_users = [self.frappe.session.user]
		before = copy.deepcopy(self.boot)
		self.apply()
		self.assertEqual(self.boot, before)

	def test_technical_user_list_does_not_elevate_a_business_role(self):
		self.roles = ["Hotel Admin"]
		self.frappe.conf.kamra_desk_technical_users = [self.frappe.session.user]
		self.assertEqual(self.apply()["mode"], "product")

	def test_invalid_or_nonexact_technical_config_keeps_setup_compact(self):
		for value in (None, "setup@test.invalid", {"setup@test.invalid": True},
		              True, 1, ["setup@test.invalid", 1], ["*"], ["setup@test.invalid.extra"],
		              ["SETUP@test.invalid"], [" setup@test.invalid "]):
			with self.subTest(value=value):
				self.frappe.conf.kamra_desk_technical_users = value
				self.boot = boot_payload()
				self.assertEqual(self.apply()["mode"], "setup")

	def test_setup_links_follow_existing_read_permissions(self):
		for readable in (set(), {"Property"}, {"PMS Company"}, {"Property", "PMS Company"}):
			with self.subTest(readable=readable):
				self.readable = readable
				self.boot = boot_payload()
				labels = self.labels(self.apply())
				self.assertEqual(labels & {"Property", "PMS Company"}, readable)

	def test_setup_links_also_require_existing_router_read_metadata(self):
		self.boot.user.can_read = ["PMS Company"]
		policy = self.apply()
		self.assertIn("PMS Company", self.labels(policy))
		self.assertNotIn("Property", self.labels(policy))
		self.frappe.has_permission.assert_called_once_with("PMS Company", "read")

	def test_setup_link_routes_match_existing_module_namespace(self):
		links = {link["label"]: link["url"] for link in self.apply()["links"]}
		self.assertEqual(links["TravigoPMS"], "/")
		self.assertEqual(links["PMS Company"], "/desk/kamra/pms-company")
		self.assertEqual(links["Property"], "/desk/kamra/property")

	def test_custom_role_keeps_product_menu_and_existing_direct_access(self):
		self.roles = ["Custom Setup"]
		self.readable = {"Property"}
		policy = self.apply()
		self.assertEqual(policy["mode"], "product")
		self.assertEqual(self.labels(policy), {"TravigoPMS"})
		self.frappe.has_permission.assert_not_called()
		self.assertIn("Property", self.boot.user.can_read)

	def test_permission_and_direct_route_payloads_remain_unchanged(self):
		keys = tuple(self.boot)
		before = {key: copy.deepcopy(self.boot[key]) for key in keys}
		self.apply()
		self.assertEqual({key: self.boot[key] for key in keys}, before)

	def test_policy_does_not_mutate_roles_config_or_permission_results(self):
		before_roles = list(self.roles)
		before_config = copy.deepcopy(self.frappe.conf)
		before_readable = set(self.readable)
		self.apply()
		self.assertEqual(self.roles, before_roles)
		self.assertEqual(self.frappe.conf, before_config)
		self.assertEqual(self.readable, before_readable)

	def test_repeated_boot_hook_is_idempotent(self):
		self.apply()
		before = copy.deepcopy(self.boot)
		self.apply()
		self.assertEqual(self.boot, before)

	def test_native_sidebar_is_preserved_even_with_unknown_shape(self):
		self.boot.workspace_sidebar_item = ["unrecognized-version-shape"]
		before = copy.deepcopy(self.boot.workspace_sidebar_item)
		self.assertEqual(self.apply()["mode"], "setup")
		self.assertEqual(self.boot.workspace_sidebar_item, before)


if __name__ == "__main__":
	unittest.main()
