"""Business roles never gain cross-property or finance approval by implication."""

import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch


class ApartmentAccessTests(unittest.TestCase):
	def setUp(self):
		self.roles = []
		self.assigned_roles = []
		self.grants = {"Property": [{"doc": "PROPERTY-A"}]}
		self.frappe = ModuleType("frappe")
		self.frappe.session = SimpleNamespace(user="staff@example.test")
		self.frappe.PermissionError = PermissionError
		self.frappe.get_roles = lambda user=None: self.roles
		self.frappe.get_all = lambda *args, **kwargs: self.assigned_roles
		self.frappe.db = SimpleNamespace(escape=lambda value: "'" + value.replace("'", "''") + "'")
		def fail(message, exception=None):
			raise (exception or ValueError)(message)
		self.frappe.throw = fail
		permissions = ModuleType("frappe.core.doctype.user_permission.user_permission")
		permissions.get_user_permissions = lambda user: self.grants
		self.context = patch.dict(sys.modules, {"frappe": self.frappe,
			"frappe.core.doctype.user_permission.user_permission": permissions})
		self.context.start()
		file = Path(__file__).parents[1] / "apartment_access.py"
		spec = importlib.util.spec_from_file_location("apartment_access_under_test", file)
		self.module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(self.module)

	def tearDown(self):
		self.context.stop()

	def test_role_matrix_and_property_for_every_role(self):
		for role in ("Hotel Admin", "Finance", "Front Desk", "System Manager", "Revenue Manager", "Housekeeping"):
			with self.subTest(role=role):
				self.roles = [role]
				self.assertEqual(self.module.can_approve("operations", "PROPERTY-A"), role in {"Hotel Admin", "Finance", "Front Desk"})
				self.assertEqual(self.module.can_approve("finance", "PROPERTY-A"), role in {"Hotel Admin", "Finance"})
				self.assertFalse(self.module.can_approve("operations", "PROPERTY-B"))
				self.assertFalse(self.module.can_approve("finance", "PROPERTY-B"))
				with self.assertRaises(PermissionError):
					self.module.assert_property_access("PROPERTY-B")

	def test_no_grant_is_fail_closed_even_for_it_admin(self):
		self.grants = {}
		self.roles = ["System Manager", "Hotel Admin", "Finance"]
		self.assertFalse(self.module.can_approve("finance", "PROPERTY-A"))
		self.assertEqual(self.module.property_query_conditions(doctype="Apartment Lease"), "1=0")
		with self.assertRaises(PermissionError):
			self.module.assert_property_access("PROPERTY-A")

	def test_generic_read_and_list_are_scoped_without_site_switch(self):
		self.assertIn("'PROPERTY-A'", self.module.property_query_conditions(doctype="Apartment Lease"))
		self.assertTrue(self.module.property_has_permission({"property": "PROPERTY-A"}))
		self.assertFalse(self.module.property_has_permission({"property": "PROPERTY-B"}))

	def test_front_cannot_approve_finance_or_unknown_operation(self):
		self.roles = ["Front Desk"]
		self.module.assert_approval("operations", "PROPERTY-A")
		with self.assertRaises(PermissionError):
			self.module.assert_approval("finance", "PROPERTY-A")
		self.assertFalse(self.module.can_approve("mark_paid", "PROPERTY-A"))

	def test_guest_is_always_denied(self):
		self.frappe.session.user = "Guest"
		self.assertFalse(self.module.property_has_permission({"property": "PROPERTY-A"}))

	def test_administrator_synthetic_all_roles_do_not_approve_business_actions(self):
		self.frappe.session.user = "Administrator"
		self.roles = ["System Manager", "Hotel Admin", "Finance", "Front Desk"]
		self.assertFalse(self.module.can_approve("finance", "PROPERTY-A"))
		self.assertFalse(self.module.can_approve("operations", "PROPERTY-A"))
		self.assigned_roles = ["System Manager", "Finance"]
		self.assertTrue(self.module.can_approve("finance", "PROPERTY-A"))
		self.assertFalse(self.module.can_approve("finance", "PROPERTY-B"))


if __name__ == "__main__":
	unittest.main()
