"""Each person's own keyboard shortcuts: saved with their login, nobody else's."""

from __future__ import annotations

import frappe

from kamra.authz import act_as
from kamra.keyboard_shortcuts import get_my_shortcuts, save_my_shortcuts
from kamra.tests.audit_fixtures import AuditTestCase

SARI, BUDI, GUEST = "keys-sari@example.com", "keys-budi@example.com", "keys-none@example.com"


class KeyboardShortcutsTestCase(AuditTestCase):
	def setUp(self):
		super().setUp()
		for email, roles in ((SARI, ["Front Desk"]), (BUDI, ["Front Desk"]), (GUEST, [])):
			if not frappe.db.exists("User", email):
				user = frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0],
				                       "send_welcome_email": 0, "user_type": "System User"})
				user.insert(ignore_permissions=True)
				if roles:
					user.add_roles(*roles)
			frappe.defaults.clear_user_default("kamra_keyboard_shortcuts", user=email)

	def test_saved_for_one_person_only(self):
		with act_as(SARI):
			self.assertEqual(get_my_shortcuts(), {})
			keys = {"photo": "Alt+S", "scan": "Alt+P", "mykeys": "Alt+/", "main": "Mod+Enter", "next": "Alt+ArrowRight", "skip": "F8"}
			self.assertEqual(save_my_shortcuts(keys), keys)
		with act_as(BUDI):
			self.assertEqual(get_my_shortcuts(), {})
		with act_as(SARI):
			self.assertEqual(get_my_shortcuts(), keys)
			self.assertEqual(save_my_shortcuts('{"photo": "Alt+Q"}'), {"photo": "Alt+Q"})
			self.assertEqual(save_my_shortcuts({}), {})
			self.assertEqual(get_my_shortcuts(), {})

	def test_refuses_what_is_not_a_shortcut(self):
		with act_as(SARI):
			save_my_shortcuts({"photo": "Alt+Q"})
			for bad in ("nonsense", [], {"photo": "P"}, {"photo": 7}, {"photo": "<b>Alt+Q</b>"}, {"Photo x": "Alt+Q"},
			            {"photo": "Alt+" + "x" * 50}, {f"a{'b' * n}": "Alt+Q" for n in range(70)}):
				with self.assertRaises(frappe.ValidationError, msg=str(bad)[:60]):
					save_my_shortcuts(bad)
			self.assertEqual(get_my_shortcuts(), {"photo": "Alt+Q"})

	def test_needs_the_console(self):
		with act_as(GUEST):
			self.assertRaises(frappe.PermissionError, get_my_shortcuts)
			self.assertRaises(frappe.PermissionError, save_my_shortcuts, {"photo": "Alt+Q"})
