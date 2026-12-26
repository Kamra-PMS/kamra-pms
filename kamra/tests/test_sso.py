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


def _no_keys():
	frappe.db.delete("Social Login Key")
	frappe.db.delete("Login Group Access")  # a raw delete leaves a key's own table behind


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
		_no_keys()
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
		_no_keys()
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

	# --- groups decide roles and properties: what a key may say -------------------

	def _property(self):
		return frappe.get_doc({"doctype": "Property",
			"property_name": "TEST SSO " + frappe.generate_hash(length=8),
			"country": "Indonesia", "currency": "IDR"}).insert(ignore_permissions=True).name

	def _mapped(self, *rows, **changes):
		"""A key whose groups decide. A row is (group, role, property); no property
		given means the All properties tick."""
		return _provider("Head Office", **{
			"kamra_map_groups": 1, "kamra_groups_claim": "groups",
			"kamra_group_access": [
				{"group": group, "role": role, "property": prop, "all_properties": 0 if prop else 1}
				for group, role, prop in rows], **changes})

	def test_a_key_whose_table_leaves_something_open_is_not_saved(self):
		prop = self._property()
		row = {"group": "Desk", "role": "Front Desk", "property": prop, "all_properties": 0}
		google = {"base_url": "https://www.googleapis.com",
		          "authorize_url": "https://accounts.google.com/o/oauth2/auth"}
		bad = {
			"no rows": {"kamra_group_access": []},
			"no claim name": {"kamra_groups_claim": " "},
			# Kamra reads "no property" as every property, so a blank never passes
			"no property": {"kamra_group_access": [{**row, "property": None}]},
			"both": {"kamra_group_access": [{**row, "all_properties": 1}]},
			"blank group": {"kamra_group_access": [{**row, "group": "  "}]},
			"not a staff role": {"kamra_group_access": [{**row, "role": "Website Manager"}]},
			"google": google,
		}
		for role in ("System Manager", "Owner", "POS Integrator", "PBX Integrator"):
			bad[role] = {"kamra_group_access": [{**row, "role": role}]}
		for why, changes in bad.items():
			with self.subTest(why=why), self.assertRaises(frappe.ValidationError):
				_provider("Head Office", **{"kamra_map_groups": 1, "kamra_groups_claim": "groups",
				                            "kamra_group_access": [row], **changes})
		# the same table is only a draft while the tick is off
		_provider("Head Office", kamra_map_groups=0, kamra_group_access=[{**row, "property": None}])
		saved = self._mapped((" Desk ", "Front Desk", prop), ("Finance", "Finance", None))
		self.assertEqual(saved.kamra_group_access[0].group, "Desk")
		self.assertEqual(saved.sign_ups, "Deny")

	# --- groups decide: at the sign-in ---------------------------------------------

	def _access(self, user=EMAIL):
		"""(roles set on the person, property limits, role profiles)"""
		doc = frappe.get_doc("User", user)
		limits = frappe.get_all("User Permission", filters={"user": user, "allow": "Property"},
		                        pluck="for_value")
		return {r.role for r in doc.roles}, set(limits), [r.role_profile for r in doc.role_profiles]

	def _set_access(self, roles, properties=(), user=EMAIL):
		_staff()
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "Sso",
			                "send_welcome_email": 0}).insert(ignore_permissions=True)
		doc = frappe.get_doc("User", user)
		doc.set("role_profiles", [])
		doc.set("roles", [{"role": r} for r in roles])
		doc.save(ignore_permissions=True)
		frappe.db.delete("User Permission", {"user": user})
		frappe.clear_cache(user=user)
		for prop in properties:
			frappe.get_doc({"doctype": "User Permission", "user": user, "allow": "Property",
			                "for_value": prop, "apply_to_all_doctypes": 1}).insert(ignore_permissions=True)

	def _arrive(self, user=EMAIL, name="head_office", **claims):
		"""One whole sign-in at the key, with these claims. True when it let them in."""
		frappe.local.login_manager.login_as.reset_mock()
		state, cookie = self._click(name)
		self._come_back(name, state, cookie, self._who(email=user, **claims))
		return self._signed_in()

	def _untied(self):
		"""The person as they are before their first sign-in at any provider."""
		frappe.db.delete("User Social Login", {"parent": EMAIL})
		frappe.clear_document_cache("User", EMAIL)

	def _turned_away(self, user=EMAIL, name="head_office", **claims):
		before = self._access(user)
		self.assertFalse(self._arrive(user, name, **claims), claims)
		self.assertEqual(frappe.local.response.get("http_status_code"), 403)
		self.assertEqual(self._access(user), before)

	def test_matching_groups_replace_roles_and_properties(self):
		bali, lombok, old = self._property(), self._property(), self._property()
		self._set_access(["Housekeeping", "Website Manager"], [old])
		self._mapped(("Desk Bali", "Front Desk", bali), ("Money", "Finance", lombok),
		             ("Bosses", "Hotel Admin", None))
		self.assertTrue(self._arrive(groups=["Desk Bali", "Money", "Choir"]))
		# both groups count; a role from outside Kamra is not Kamra's to take
		self.assertEqual(self._access(), ({"Front Desk", "Finance", "Website Manager"},
		                                  {bali, lombok}, []))
		# one group may arrive as plain text
		self.assertTrue(self._arrive(groups="Money"))
		self.assertEqual(self._access(), ({"Finance", "Website Manager"}, {lombok}, []))
		# "all" wins over a named property, and moving off it limits the person again
		self.assertTrue(self._arrive(groups=["Money", "Bosses"]))
		self.assertEqual(self._access(), ({"Finance", "Hotel Admin", "Website Manager"}, set(), []))
		self.assertTrue(self._arrive(groups=["Desk Bali"]))
		self.assertEqual(self._access(), ({"Front Desk", "Website Manager"}, {bali}, []))

	def test_groups_that_match_nothing_get_no_access_and_change_nothing(self):
		prop = self._property()
		self._set_access(["Housekeeping"], [prop])
		self._untied()
		self._mapped(("Desk Bali", "Front Desk", None))
		for groups in ([], ["Choir"], "Choir", ["desk bali"], ["Desk Bali "], "Desk Bali,Choir",
		               None, 7, True, {"Desk Bali": 1}, [["Desk Bali"]], [None, 7]):
			with self.subTest(groups=groups):
				self._turned_away(groups=groups)
		self._turned_away()  # the provider sends no such claim at all
		self.assertIn("did not send any groups for you", frappe.local.message)
		# refused before Frappe ties the account to the provider, not after
		self.assertFalse(frappe.get_doc("User", EMAIL).get_social_login_userid("head_office"))

	def test_the_claim_is_the_one_the_key_names(self):
		self._set_access(["Housekeeping"])
		self._mapped(("Desk Bali", "Front Desk", None), kamra_groups_claim="roles")
		self._turned_away(groups=["Desk Bali"])
		self.assertTrue(self._arrive(roles=["Desk Bali"]))
		self.assertEqual(self._access()[0], {"Front Desk"})

	def test_with_the_tick_off_groups_change_nothing(self):
		prop = self._property()
		self._set_access(["Housekeeping"], [prop])
		self._mapped(("Desk Bali", "Front Desk", None), kamra_map_groups=0)
		for claims in ({"groups": ["Desk Bali"]}, {"groups": []}, {}):
			self.assertTrue(self._arrive(**claims))
			self.assertEqual(self._access(), ({"Housekeeping"}, {prop}, []))

	def test_a_role_profile_does_not_undo_what_the_groups_gave(self):
		self._set_access(["Housekeeping"])
		doc = frappe.get_doc("User", EMAIL)
		doc.append("role_profiles", {"role_profile": "General Manager"})
		doc.save(ignore_permissions=True)
		self.assertIn("Hotel Admin", self._access()[0])
		self._mapped(("Desk Bali", "Front Desk", None))
		self._turned_away(groups=["Choir"])
		self.assertTrue(self._arrive(groups=["Desk Bali"]))
		self.assertEqual(self._access(), ({"Front Desk"}, set(), []))
		frappe.get_doc("User", EMAIL).save(ignore_permissions=True)
		self.assertEqual(self._access()[0], {"Front Desk"})

	def test_it_integration_and_owner_accounts_are_left_alone(self):
		prop = self._property()
		self._mapped(("Desk Bali", "Front Desk", None))
		for n, role in enumerate(("System Manager", "POS Integrator", "PBX Integrator", "Owner")):
			user = f"sso.apart{n}@test.local"
			self._set_access([role], [prop], user=user)
			for groups in (["Desk Bali"], []):
				with self.subTest(role=role, groups=groups):
					self.assertTrue(self._arrive(user, groups=groups))
					self.assertEqual(self._access(user), ({role}, {prop}, []))
		# staff who also own a unit are staff here, and stay owners
		self._set_access(["Owner", "Housekeeping"], [prop])
		self._turned_away(groups=[])
		self.assertTrue(self._arrive(groups=["Desk Bali"]))
		self.assertEqual(self._access(), ({"Owner", "Front Desk"}, set(), []))

	def test_a_guests_website_account_is_never_made_staff(self):
		guest = "sso.guest@test.local"
		self._set_access([], user=guest)
		self.assertEqual(frappe.db.get_value("User", guest, "user_type"), "Website User")
		self._mapped(("Desk Bali", "Front Desk", None))
		self._turned_away(guest, groups=["Desk Bali"])

	def test_a_role_that_grew_past_kamra_since_the_key_was_saved_is_not_given(self):
		from kamra.roles import create_role
		mine = create_role("Sso Concierge " + frappe.generate_hash(length=4))["role"]
		self._set_access(["Housekeeping"])
		self._mapped(("Desk Bali", mine, None))
		self.assertTrue(self._arrive(groups=["Desk Bali"]))
		self.assertEqual(self._access()[0], {mine})
		self._set_access(["Housekeeping"])
		frappe.get_doc({"doctype": "Custom DocPerm", "parent": "ToDo", "parenttype": "DocType",
		                "parentfield": "permissions", "role": mine, "permlevel": 0, "read": 1,
		                }).insert(ignore_permissions=True)
		self._turned_away(groups=["Desk Bali"])

	def test_the_same_groups_again_write_and_log_nothing(self):
		self._set_access(["Housekeeping"])
		self._mapped(("Desk Bali", "Front Desk", None))
		logged = {"action_type": "staff_changed", "reference_name": EMAIL}
		frappe.db.delete("Agent Action Log", logged)
		self.assertTrue(self._arrive(groups=["Desk Bali"]))
		rows = frappe.get_all("Agent Action Log", filters=logged,
		                      fields=["before_snapshot", "after_snapshot", "rationale"])
		self.assertEqual(len(rows), 1)
		self.assertIn("Housekeeping", rows[0].before_snapshot)
		self.assertIn("Front Desk", rows[0].after_snapshot)
		self.assertIn("Head Office", rows[0].rationale)
		self.assertIn(EMAIL, rows[0].rationale)
		saved = frappe.db.get_value("User", EMAIL, "modified")
		self.assertTrue(self._arrive(groups=["Desk Bali"]))
		self.assertEqual(frappe.db.count("Agent Action Log", logged), 1)
		self.assertEqual(frappe.db.get_value("User", EMAIL, "modified"), saved)

	def test_the_hook_refuses_on_its_own_too(self):
		from kamra import sso, sso_groups
		self.assertIn("kamra.sso_groups.apply", frappe.get_hooks("on_social_login"))
		self._set_access(["Housekeeping"])
		self._mapped(("Desk Bali", "Front Desk", None))
		with self.assertRaises(sso.Refused):
			sso_groups.apply(user=EMAIL, provider="head_office", claims={"groups": ["Choir"]})
		self.assertEqual(self._access()[0], {"Housekeeping"})

	def test_microsoft_is_asked_for_the_id_token_only_when_groups_decide(self):
		# its userinfo address never sends groups; the ID token does
		self._set_access(["Housekeeping"])
		mine = "11111111-2222-3333-4444-555555555555"
		table = [{"group": "Kamra.Desk", "role": "Front Desk", "all_properties": 1}]
		for on in (1, 0):
			self._microsoft(mine, kamra_map_groups=on, kamra_groups_claim="roles", kamra_group_access=table)
			state, cookie = self._click("work_account")
			self._web_request({COOKIE: cookie},
			                  "/api/method/frappe.integrations.oauth2_logins.custom/work_account")
			info = {"email": EMAIL, "sub": "s-1", "tid": mine, "roles": ["Kamra.Desk"]}
			with patch("frappe.utils.oauth.get_info_via_oauth", return_value=info) as asked:
				_served("frappe.integrations.oauth2_logins.custom")(code="a-code", state=state)
			self.assertEqual(asked.call_args.kwargs["id_token"], bool(on))
			self.assertEqual(self._access()[0], {"Front Desk"})

	def test_a_group_list_microsoft_left_out_is_refused_and_says_why(self):
		self._set_access(["Housekeeping"])
		self._mapped(("Desk Bali", "Front Desk", None))
		for left_out in ({"_claim_names": {"groups": "src1"}}, {"hasgroups": True}):
			self._turned_away(**left_out)
			self.assertIn("too many groups", frappe.local.message)
