"""Settings > Roles & permissions (kamra/roles.py).

A tick there is the same Custom DocPerm Role Permission Manager writes, so
the real permission check follows it at once. IT changes what a role may
do; a Hotel Admin can look; System Manager cannot be edited; a hotel's own
role can be made, copied, and deleted only when nobody holds it.
"""

import frappe
from frappe.tests import IntegrationTestCase

from kamra import authz, roles
from kamra.staff import custom_roles

GM, DT, PT = "gm@rolespage.test", "Folio", "approve"
NEW = "Test Concierge"


class RolesPageTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture setup
		if not frappe.db.exists("User", GM):
			frappe.get_doc({"doctype": "User", "email": GM, "first_name": "GM", "send_welcome_email": 0,
			                "roles": [{"role": "Hotel Admin"}]}).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture teardown
		frappe.db.rollback()
		frappe.clear_cache()

	def _on(self, role, doctype=DT, ptype=PT):
		items = next(g["items"] for g in roles.role_permissions(role) if g["doctype"] == doctype)
		return next(i for i in items if i["ptype"] == ptype)

	def test_a_tick_changes_the_real_check_and_reset_puts_it_back(self):
		self.assertNotIn("Front Desk", authz.perm_roles(DT, PT))
		self.assertFalse(self._on("Front Desk")["on"])
		others = authz.perm_roles(DT, PT)
		roles.set_role_permission("Front Desk", DT, PT, 1)
		self.assertEqual(authz.perm_roles(DT, PT), others | {"Front Desk"}, "another role's rights moved")
		row = self._on("Front Desk")
		self.assertTrue(row["on"] and not row["default"])
		self.assertEqual(roles.reset_role("Front Desk")["changed"], 1)
		self.assertEqual(authz.perm_roles(DT, PT), others)
		self.assertTrue(frappe.db.exists("Agent Action Log", {"action_type": "set_role_permission",
		                                                      "reference_name": "Front Desk"}))

	def test_a_new_role_copies_shows_on_staff_and_is_deleted_only_when_unused(self):
		out = roles.create_role(NEW, copy_from="Front Desk")
		self.assertGreater(out["copied"], 0)
		self.assertIn(NEW, custom_roles())                            # Staff & access can hand it out
		self.assertIn(NEW, authz.perm_roles("Reservation", "check_in_out"))
		self.assertTrue(frappe.db.exists("Custom DocPerm", {"parent": "Reservation", "role": NEW, "read": 1}),
		                "a copy without read cannot open the screens")
		row = next(r for r in roles.role_overview()["roles"] if r["role"] == NEW)
		self.assertTrue(row["custom"] and not row["locked"])
		frappe.get_doc("User", GM).add_roles(NEW)
		with self.assertRaises(frappe.ValidationError):
			roles.delete_role(NEW)
		frappe.get_doc("User", GM).remove_roles(NEW)
		roles.delete_role(NEW)
		self.assertNotIn(NEW, authz.perm_roles("Reservation", "check_in_out"))
		for bad in ("x", "Front Desk", "bad/name", "front  desk", "SYSTEM MANAGER", "administrator",
		            "Kamra Service Account", "kamra agent", "All", "Guest", "Ѕystem Manager", "x" * 61):
			with self.assertRaises(frappe.ValidationError):
				roles.create_role(bad)
		with self.assertRaises(frappe.ValidationError):
			roles.delete_role("Front Desk")                           # a built-in role stays

	def test_only_it_changes_and_the_top_roles_are_locked(self):
		for role in ("System Manager", "Administrator", "Guest", "No Such Role"):
			with self.assertRaises(frappe.ValidationError):
				roles.set_role_permission(role, DT, PT, 0)
		with self.assertRaises(frappe.ValidationError):
			roles.set_role_permission("Front Desk", "User", "write", 1)   # not one of Kamra's permissions
		frappe.set_user(GM)  # nosemgrep: frappe-setuser -- acting as the hotel admin
		self.assertFalse(roles.role_overview()["can_edit"])
		self.assertTrue(roles.role_permissions("Front Desk"))             # may look
		for call in (lambda: roles.set_role_permission("Front Desk", DT, PT, 1),
		             lambda: roles.create_role(NEW), lambda: roles.reset_role("Front Desk"),
		             lambda: roles.delete_role(NEW)):
			with self.assertRaises(frappe.PermissionError):
				call()

	def test_a_role_name_kamra_trusts_cannot_be_taken(self):
		"""Kamra Service Account is made with the first service account and
		its endpoints trust the name: nobody may make it first, by either
		way of creating a role."""
		from kamra.staff import clone_role
		frappe.db.delete("Has Role", {"role": "Kamra Service Account"})
		frappe.db.delete("Role", {"name": "Kamra Service Account"})
		with self.assertRaises(frappe.ValidationError):
			roles.create_role("Kamra Service Account", copy_from="Front Desk")
		frappe.set_user(GM)  # nosemgrep: frappe-setuser -- a hotel admin copies a role on Staff & access
		with self.assertRaises(frappe.ValidationError):
			clone_role(None, "Hotel Admin", "kamra service account")
		self.assertFalse(frappe.db.exists("Role", "Kamra Service Account"))
