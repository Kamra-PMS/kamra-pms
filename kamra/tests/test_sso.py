"""Staff single sign-on: the buttons on Kamra's sign-in screens, and password
sign-in turned off."""

import os
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import frappe
from frappe.auth import CookieManager
from frappe.tests import IntegrationTestCase
from frappe.utils.oauth import consume_oauth_state, create_oauth_state
from frappe.utils.password import check_password, delete_all_passwords_for
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

UPDATE = "frappe.core.doctype.user.user.update_password"
RESET = "frappe.core.doctype.user.user.reset_password"
EMAIL = "sso.desk@test.local"
NEW_PASSWORD = "Vx9!quartz-Lantern-42"
COOKIE = "kamra_sso"  # what the browser holds between the button and the way back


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
	delete_all_passwords_for("User", EMAIL)  # no password left over from an earlier run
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
		self.had_request = getattr(frappe.local, "request", None)
		self.had_ip = getattr(frappe.local, "request_ip", None)
		self.had_cookies = getattr(frappe.local, "cookie_manager", None)
		frappe.local.cookie_manager = CookieManager()  # what a web request starts with

	def tearDown(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.login_manager = self.had_login_manager
		if self.had_request is None and hasattr(frappe.local, "request"):
			del frappe.local.request  # as it was: no web request in a test
		elif self.had_request is not None:
			frappe.local.request = self.had_request
		frappe.local.request_ip = self.had_ip
		frappe.local.cookie_manager = self.had_cookies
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
		                 {"password_login": True, "providers": [], "other_ways": False, "code_by_email": False})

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

	# --- who may sign in -------------------------------------------------------
	# Frappe signs in whichever user's email the provider names. These are what
	# Kamra adds on top, for every callback Frappe offers.

	def _web_request(self, cookies, path="/"):
		# a request, so Frappe rate-limits the call as it would; its own address per
		# test keeps the counters of one run from reaching the next
		headers = {"Cookie": "; ".join(f"{k}={v}" for k, v in cookies.items())} if cookies else {}
		frappe.local.request = Request(EnvironBuilder(path=path, base_url="https://hotel.test",
		                                              headers=headers).get_environ())
		frappe.local.request_ip = self._ip = getattr(self, "_ip", None) or frappe.generate_hash(length=10)
		frappe.local.response = frappe._dict()
		frappe.local.cookie_manager = CookieManager()

	def _click(self, name="head_office", redirect_to="/kamra/hk"):
		"""What the browser does at the button: asks Kamra to start, and keeps the
		cookie it is given. Returns (state, cookie)."""
		from kamra import sso
		self._web_request({})
		sso.start(provider=name, redirect_to=redirect_to)
		state = parse_qs(urlparse(frappe.local.response["location"]).query)["state"][0]
		cookie = frappe.local.cookie_manager.cookies.get(COOKIE, {}).get("value")
		return state, cookie

	def _come_back(self, name, state, cookie, info, callback="custom"):
		"""The provider sends the browser back with `info` as what it says about the
		person (the one thing stubbed: the call out to the provider)."""
		self._web_request({COOKIE: cookie} if cookie else {},
		                  f"/api/method/frappe.integrations.oauth2_logins.{callback}/{name}")
		with patch("frappe.utils.oauth.get_info_via_oauth", return_value=info):
			_served(f"frappe.integrations.oauth2_logins.{callback}")(code="a-code", state=state)

	def _signed_in(self):
		return frappe.local.login_manager.login_as.called

	def _refused(self):
		self.assertFalse(self._signed_in(), "a person was signed in")
		self.assertEqual(frappe.local.response.get("http_status_code"), 403)

	def _who(self, **changes):
		return {"email": EMAIL, "email_verified": True, "sub": "subject-1", **changes}

	def test_a_verified_email_of_a_staff_member_signs_in_and_lands_on_the_screen(self):
		_staff()
		_provider("Head Office")
		state, cookie = self._click(redirect_to="/kamra/hk")
		self._come_back("head_office", state, cookie, self._who())
		frappe.local.login_manager.login_as.assert_called_once_with(EMAIL)
		self.assertEqual(frappe.local.response["location"], "/kamra/hk")

	def test_an_email_the_provider_has_not_confirmed_signs_nobody_in(self):
		_staff()
		_provider("Head Office")
		for says in (False, None, "true", 1):
			with self.subTest(email_verified=says):
				state, cookie = self._click()
				self._come_back("head_office", state, cookie, self._who(email_verified=says))
				self._refused()
		info = self._who()
		del info["email_verified"]  # a provider that never says
		state, cookie = self._click()
		self._come_back("head_office", state, cookie, info)
		self._refused()

	def test_googles_own_wording_for_a_confirmed_email_counts_too(self):
		# Frappe's ready-made Google key reads Google's older userinfo address, which
		# says `verified_email`; OpenID Connect providers say `email_verified`
		_staff()
		_provider("Head Office")
		for says, signs_in in (({"verified_email": True}, True),
		                       ({"verified_email": False}, False),
		                       ({"verified_email": "true"}, False),
		                       ({"verified_email": True, "email_verified": False}, False),
		                       ({"verified_email": False, "email_verified": True}, False)):
			with self.subTest(says=says):
				frappe.local.login_manager.login_as.reset_mock()
				info = {"email": EMAIL, "id": "google-1", "sub": "subject-1", **says}
				state, cookie = self._click()
				self._come_back("head_office", state, cookie, info)
				if signs_in:
					frappe.local.login_manager.login_as.assert_called_once_with(EMAIL)
				else:
					self._refused()

	def test_an_email_nobody_has_an_account_for_makes_no_account(self):
		_staff()
		stranger = "stranger.sso@test.local"
		frappe.delete_doc("User", stranger, ignore_missing=True, force=True)
		for sign_ups in ("Allow", ""):  # the key's own setting, then Frappe's website setting
			_provider("Head Office", sign_ups=sign_ups)
			state, cookie = self._click()
			frappe.db.set_single_value("Website Settings", "disable_signup", 0)
			self._come_back("head_office", state, cookie,
			                self._who(email=stranger, given_name="Stranger"))
			self._refused()
			self.assertFalse(frappe.db.exists("User", stranger), f"sign_ups={sign_ups!r}")

	def test_a_provider_key_is_always_saved_with_sign_ups_denied(self):
		for sign_ups in ("Allow", "", "Deny"):
			self.assertEqual(_provider("Head Office", sign_ups=sign_ups).sign_ups, "Deny", sign_ups)

	# --- a Microsoft key must name one tenant -----------------------------------

	def _microsoft(self, tenant, **changes):
		base = "https://login.microsoftonline.com"
		return _provider("Work Account", base_url=base,
		                 authorize_url=f"{base}/{tenant}/oauth2/v2.0/authorize",
		                 access_token_url=f"{base}/{tenant}/oauth2/v2.0/token", **changes)

	def test_a_microsoft_key_for_any_tenant_is_not_offered_and_signs_nobody_in(self):
		from kamra import sso
		_staff()
		for tenant in ("common", "organizations", "consumers",
		               "9188040d-6c67-4c5b-b112-36a304b66dad"):
			with self.subTest(tenant=tenant):
				self._microsoft(tenant)
				self.assertEqual(sso.options()["providers"], [])
				with self.assertRaises(frappe.DoesNotExistError):
					self._click("work_account")
				# the best an attacker can do: an attempt of their own with the cookie to match
				state = create_oauth_state("/kamra")
				self._come_back("work_account", state, state, self._who(tid="anyone"))
				self._refused()

	def test_a_microsoft_key_for_one_tenant_signs_in_only_that_tenants_people(self):
		from kamra import sso
		_staff()
		mine = "11111111-2222-3333-4444-555555555555"
		self._microsoft(mine)
		self.assertEqual([p["name"] for p in sso.options()["providers"]], ["work_account"])
		# Microsoft does not say "verified": the tenant is what vouches for the address
		who = {"email": EMAIL, "sub": "subject-1", "tid": mine}
		state, cookie = self._click("work_account")
		self._come_back("work_account", state, cookie, who)
		frappe.local.login_manager.login_as.assert_called_once_with(EMAIL)
		frappe.local.login_manager.login_as.reset_mock()
		for tid in ("99999999-2222-3333-4444-555555555555", None):
			state, cookie = self._click("work_account")
			self._come_back("work_account", state, cookie, {**who, "tid": tid})
			self._refused()
		# Microsoft's userinfo address sends no `tid`: the tenant's own address vouches
		del who["tid"]
		state, cookie = self._click("work_account")
		self._come_back("work_account", state, cookie, who)
		frappe.local.login_manager.login_as.assert_called_once_with(EMAIL)

	def test_an_it_account_is_not_signed_in_with_a_microsoft_work_account(self):
		# the tenant's own admins set the address, so it can't stand in for IT's two-step
		it = "sso-it@example.com"
		if not frappe.db.exists("User", it):
			frappe.get_doc({"doctype": "User", "email": it, "first_name": "Sso IT",
			                "send_welcome_email": 0,
			                "roles": [{"role": "System Manager"}]}).insert(ignore_permissions=True)
		mine = "11111111-2222-3333-4444-555555555555"
		self._microsoft(mine)
		state, cookie = self._click("work_account")
		self._come_back("work_account", state, cookie, {"email": it, "sub": "s-it", "tid": mine})
		self._refused()

	# --- the attempt belongs to the browser that started it ---------------------

	def test_start_gives_the_browser_a_cookie_for_this_attempt_only(self):
		_provider("Head Office")
		state, cookie = self._click()
		self.assertEqual(cookie, state)
		meta = frappe.local.cookie_manager.cookies[COOKIE]
		self.assertTrue(meta["httponly"])
		self.assertLessEqual(meta["max_age"], 600)

	def test_an_attempt_started_by_someone_else_signs_nobody_in(self):
		# login CSRF: an attacker starts, and gets the victim's browser to the callback
		_staff()
		_provider("Head Office")
		state, _attackers_cookie = self._click()
		for cookie in (None, "", "another-state"):
			self._come_back("head_office", state, cookie, self._who())
			self._refused()

	def test_one_attempt_signs_in_once(self):
		_staff()
		_provider("Head Office")
		state, cookie = self._click()
		self._come_back("head_office", state, cookie, self._who())
		self._come_back("head_office", state, cookie, self._who())
		self.assertEqual(frappe.local.login_manager.login_as.call_count, 1)

	def test_a_return_address_outside_kamra_is_not_followed(self):
		# the stock /login page lets a link choose it; this one is made like that
		_staff()
		_provider("Head Office")
		for elsewhere in ("https://evil.test/kamra", "//evil.test", "/desk"):
			state = create_oauth_state(elsewhere)
			frappe.local.login_manager.login_as.reset_mock()
			self._come_back("head_office", state, state, self._who())
			self.assertEqual(frappe.local.response["location"], "/kamra", elsewhere)

	# --- every way back in is covered -------------------------------------------

	def test_every_callback_frappe_offers_is_covered(self):
		from frappe.integrations import oauth2_logins
		# the ones the module defines itself (it also imports two helpers by the same prefix)
		callbacks = [n for n in dir(oauth2_logins) if n.startswith("login_via_")
		             and getattr(oauth2_logins, n).__module__ == oauth2_logins.__name__] + ["custom"]
		self.assertGreaterEqual(len(callbacks), 9)
		for name in callbacks:
			fn = _served(f"frappe.integrations.oauth2_logins.{name}")
			self.assertEqual(fn.__module__, "kamra.sso", name)
			self.assertIn(fn, frappe.guest_methods, name)

	def test_each_callback_asks_its_provider_the_way_frappes_own_does(self):
		from frappe.integrations.oauth2_logins import decoder_compat
		_staff()
		# (callback, key it is for, id token flow, decoder): as in frappe/integrations/oauth2_logins.py
		for callback, name, id_token, decoder in (
				("login_via_google", "google", False, decoder_compat),
				("login_via_github", "github", False, None),
				("login_via_office365", "office_365", True, decoder_compat),
				("login_via_keycloak", "keycloak", False, decoder_compat)):
			_provider(name)
			state, cookie = self._click(name)
			self._web_request({COOKIE: cookie}, f"/api/method/frappe.integrations.oauth2_logins.{callback}")
			with patch("frappe.utils.oauth.get_info_via_oauth", return_value=self._who(id="id-1")) as asked:
				_served(f"frappe.integrations.oauth2_logins.{callback}")(code="a-code", state=state)
			asked.assert_called_once_with(name, "a-code", decoder, id_token=id_token)
