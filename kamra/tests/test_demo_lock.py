"""What a visitor of the public demo cannot do: be the System Manager, lock the
others out, or walk away with the AI key."""

from unittest.mock import patch

import frappe
from frappe.utils.password import check_password, update_password

from kamra import demo_guard
from kamra.scripts import reset_demo, seed_users
from kamra.tests.audit_fixtures import PROP_A, AuditTestCase, make_property

GM = "gm@kamra.local"


class DemoLockTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		make_property(PROP_A)
		seed_users.ensure_users()
		frappe.db.set_value("User", seed_users.ADMIN, "enabled", 1)

	def tearDown(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture teardown
		super().tearDown()

	def _on_demo(self):
		return patch.object(demo_guard, "PLAYGROUND_SITES", {frappe.local.site})

	def test_the_admin_login_is_off_on_the_public_demo_only(self):
		printed = next(u["password"] for u in seed_users.USERS if u["email"] == seed_users.ADMIN)
		reset_demo._reset_demo_passwords()
		self.assertEqual(frappe.db.get_value("User", seed_users.ADMIN, "enabled"), 1)
		with self._on_demo():
			for run in (reset_demo._reset_demo_passwords, seed_users.ensure_users):
				frappe.db.set_value("User", seed_users.ADMIN, "enabled", 1)
				update_password(seed_users.ADMIN, printed)
				run()
				self.assertEqual(frappe.db.get_value("User", seed_users.ADMIN, "enabled"), 0)
				self.assertRaises(frappe.AuthenticationError, check_password, seed_users.ADMIN, printed)
		self.assertEqual(frappe.db.get_value("User", GM, "enabled"), 1)

	def test_a_visitor_cannot_lock_the_others_out(self):
		frappe.set_user(GM)  # nosemgrep: frappe-setuser -- test persona
		for change in ({"new_password": "Something-Else-91!"}, {"enabled": 0}):
			user = frappe.get_doc("User", GM).update(change)
			with self._on_demo():
				self.assertRaises(frappe.PermissionError, user.save, ignore_permissions=True)
		user = frappe.get_doc("User", GM)
		with self._on_demo():      # the change-password page and the reset link end here
			self.assertRaises(frappe.PermissionError, user.run_method, "validate_reset_password")
			user.save(ignore_permissions=True)      # anything else about the account still saves
		user.run_method("validate_reset_password")  # a real hotel is untouched

	def test_the_saved_ai_key_never_goes_to_a_new_address(self):
		frappe.db.delete("AI Assistant Settings", {"property": PROP_A})
		doc = frappe.get_doc({"doctype": "AI Assistant Settings", "property": PROP_A, "enabled": 1,
		                      "api_key": "sk-test-not-real", "model": "m",
		                      "base_url": "https://api.openai.com/v1"}).insert(ignore_permissions=True)
		doc = frappe.get_doc(doc.doctype, doc.name)
		doc.base_url = "https://api.openai.com/v1/"      # the same place
		doc.save(ignore_permissions=True)
		doc.base_url = "https://example.com/v1"
		self.assertRaises(frappe.ValidationError, doc.save, ignore_permissions=True)
		doc.reload()
		self.assertEqual(doc.get_password("api_key"), "sk-test-not-real")
		doc.update({"base_url": "https://example.com/v1", "api_key": "sk-test-other"})
		doc.save(ignore_permissions=True)
		self.assertEqual(doc.get_password("api_key"), "sk-test-other")
		with self._on_demo():
			doc.save(ignore_permissions=True)            # the nightly reset, as Administrator
			frappe.set_user(GM)  # nosemgrep: frappe-setuser -- test persona
			doc.model = "a-dearer-model"
			self.assertRaises(frappe.PermissionError, doc.save, ignore_permissions=True)
			self.assertRaises(frappe.PermissionError, doc.delete, ignore_permissions=True)
