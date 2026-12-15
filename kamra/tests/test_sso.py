"""Staff single sign-on: the buttons on Kamra's sign-in screens, and password
sign-in turned off."""

import os
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlparse

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.oauth import consume_oauth_state
from frappe.utils.password import check_password

UPDATE = "frappe.core.doctype.user.user.update_password"
RESET = "frappe.core.doctype.user.user.reset_password"
EMAIL = "sso.desk@test.local"
NEW_PASSWORD = "Vx9!quartz-Lantern-42"


def _served(method):
	"""The function the server runs for a call to `method` (hooks applied)."""
	return frappe.get_attr(frappe.override_whitelisted_method(method))


def _password_login(on: bool):
	frappe.db.set_single_value("System Settings", "disable_user_pass_login", 0 if on else 1)
	frappe.clear_cache(doctype="System Settings")


def _provider(name, **changes):
	doc = frappe.get_doc({
		"doctype": "Social Login Key", "social_login_provider": "Custom",
		"provider_name": name, "client_id": "client-1", "client_secret": "secret-1",
		"base_url": "https://idp.test", "custom_base_url": 1,
		"authorize_url": "/authorize", "access_token_url": "/token",
		"api_endpoint": "/userinfo",
		"redirect_url": f"/api/method/frappe.integrations.oauth2_logins.custom/{frappe.scrub(name)}",
		"enable_social_login": 1, **changes,
	})
	frappe.delete_doc("Social Login Key", frappe.scrub(name), ignore_missing=True, force=True)
	return doc.insert(ignore_permissions=True)


def _staff():
	if not frappe.db.exists("User", EMAIL):
		frappe.get_doc({"doctype": "User", "email": EMAIL, "first_name": "Sso",
		                "send_welcome_email": 0,
		                "roles": [{"role": "Front Desk"}]}).insert(ignore_permissions=True)
	frappe.db.set_value("User", EMAIL, "reset_password_key", "")
	return frappe.get_doc("User", EMAIL)


def _reset_key(user) -> str:
	link = user._reset_password(send_email=False)
	return parse_qs(urlparse(link).query)["key"][0]


class SsoTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete("Social Login Key")
		_password_login(on=True)
		self.had_login_manager = getattr(frappe.local, "login_manager", None)
		frappe.local.login_manager = MagicMock()

	def tearDown(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.login_manager = self.had_login_manager
		frappe.db.delete("Social Login Key")
		_password_login(on=True)

	# --- password sign-in turned off ------------------------------------------

	def test_a_reset_link_still_works_while_password_login_is_on(self):
		key = _reset_key(_staff())
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- the link is opened signed out
		_served(UPDATE)(new_password=NEW_PASSWORD, key=key)
		frappe.local.login_manager.login_as.assert_called_once_with(EMAIL)

	def test_a_reset_link_signs_nobody_in_when_password_login_is_off(self):
		key = _reset_key(_staff())
		_password_login(on=False)
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- the link is opened signed out
		with self.assertRaises(frappe.PermissionError):
			_served(UPDATE)(new_password=NEW_PASSWORD, key=key)
		frappe.local.login_manager.login_as.assert_not_called()
		with self.assertRaises(frappe.AuthenticationError):
			check_password(EMAIL, NEW_PASSWORD)

	def test_no_reset_link_is_made_when_password_login_is_off(self):
		_staff()
		_password_login(on=False)
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- asked from the sign-in screen
		with self.assertRaises(frappe.PermissionError):
			_served(RESET)(user=EMAIL)
		self.assertFalse(frappe.db.get_value("User", EMAIL, "reset_password_key"))

	def test_staff_get_no_password_link_when_password_login_is_off(self):
		from kamra.staff import save_staff
		prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST SSO " + frappe.generate_hash(length=8),
			"country": "Indonesia", "currency": "IDR"}).insert(ignore_permissions=True).name
		_password_login(on=False)
		email = f"sso.new.{frappe.generate_hash(length=6)}@test.local"
		save_staff(property=prop, email=email, full_name="New Person",
		           roles=["Front Desk"], send_welcome=1)
		self.assertFalse(frappe.db.get_value("User", email, "reset_password_key"))

	# --- the sign-in screen ----------------------------------------------------

	def test_without_a_provider_only_the_password_is_offered(self):
		from kamra import sso
		self.assertEqual(sso.options(),
		                 {"password_login": True, "providers": [], "other_ways": False})

	def test_only_ready_providers_are_offered_and_no_secrets_leave(self):
		from kamra import sso
		_provider("Head Office")
		_provider("Switched Off", enable_social_login=0)
		self.assertEqual(sso.options()["providers"],
		                 [{"name": "head_office", "label": "Head Office", "icon": ""}])

	def test_each_button_gets_the_right_icon(self):
		from kamra import sso
		entra = "https://login.microsoftonline.com/tenant"
		cases = {
			# the key's own icon: Frappe sets one for its ready-made choices, and a
			# hotel may give a Custom provider its own
			"Own Logo": ({"icon": "/files/our-logo.png"}, "/files/our-logo.png"),
			"Work Account": ({"base_url": entra, "authorize_url": entra + "/oauth2/v2.0/authorize"},
			                 "/assets/kamra/microsoft.svg"),
			"Team Mail": ({"base_url": "https://accounts.google.com", "authorize_url": "/o/oauth2/auth"},
			              "/assets/frappe/icons/social/google.svg"),
			# a font class is not a picture; anyone else gets the screen's own key icon
			"Font Class": ({"icon": "fa fa-windows"}, ""),
			"Head Office": ({}, ""),
		}
		for name, (changes, _expected) in cases.items():
			_provider(name, **changes)
		offered = {p["label"]: p["icon"] for p in sso.options()["providers"]}
		self.assertEqual(offered, {name: expected for name, (_changes, expected) in cases.items()})
		for icon in offered.values():
			if icon.startswith("/assets/"):
				app, rest = icon.removeprefix("/assets/").split("/", 1)
				self.assertTrue(os.path.exists(os.path.join(frappe.get_app_path(app), "public", rest)), icon)

	def test_the_screen_is_told_when_password_login_is_off(self):
		from kamra import sso
		_provider("Head Office")
		_password_login(on=False)
		self.assertFalse(sso.options()["password_login"])

	def test_the_screen_is_told_of_ways_only_frappes_login_page_has(self):
		from kamra import sso
		for doctype, field in (("System Settings", "login_with_email_link"),
		                       ("LDAP Settings", "enabled")):
			frappe.db.set_single_value(doctype, field, 1)
			frappe.clear_cache(doctype=doctype)
			self.assertTrue(sso.options()["other_ways"], doctype)
			frappe.db.set_single_value(doctype, field, 0)
			frappe.clear_cache(doctype=doctype)
			self.assertFalse(sso.options()["other_ways"], doctype)

	def test_a_signed_out_browser_may_call_both(self):
		from kamra import sso
		for fn in (sso.options, sso.start):
			self.assertIn(fn, frappe.whitelisted)
			self.assertIn(fn, frappe.guest_methods)

	def _sent_to(self, redirect_to):
		from kamra import sso
		frappe.local.response = frappe._dict()
		sso.start(provider="head_office", redirect_to=redirect_to)
		self.assertEqual(frappe.local.response["type"], "redirect")
		url = urlparse(frappe.local.response["location"])
		state = parse_qs(url.query)["state"][0]
		return url, consume_oauth_state(state)

	def test_start_sends_the_browser_to_the_provider_and_remembers_the_screen(self):
		_provider("Head Office")
		url, back = self._sent_to("/kamra/hk")
		self.assertEqual((url.scheme, url.netloc, url.path), ("https", "idp.test", "/authorize"))
		self.assertEqual(parse_qs(url.query)["client_id"], ["client-1"])
		self.assertEqual(back, "/kamra/hk")

	def test_start_returns_only_to_a_kamra_screen(self):
		_provider("Head Office")
		self.assertEqual(self._sent_to("/kamra/calendar?date=2026-01-02")[1],
		                 "/kamra/calendar?date=2026-01-02")
		for elsewhere in (None, "", "https://evil.test/kamra", "//evil.test/kamra", "/desk",
		                  "/kamraevil", "/kamra/..\\..\\evil.test", "/kamra/\r\nSet-Cookie: a=b",
		                  "javascript:alert(1)"):
			self.assertEqual(self._sent_to(elsewhere)[1], "/kamra", elsewhere)

	def test_start_refuses_a_provider_that_is_not_offered(self):
		from kamra import sso
		_provider("Switched Off", enable_social_login=0)
		for provider in ("switched_off", "no_such_provider"):
			with self.assertRaises(frappe.DoesNotExistError):
				sso.start(provider=provider)
