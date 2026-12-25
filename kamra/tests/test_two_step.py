"""Two-step sign-in (kamra/security.py over frappe/twofactor.py).

With it on, a password alone gives no session; the right authenticator code
does and a wrong one does not. It cannot be switched on while the site
cannot send email, because the first set-up link arrives by email. Front
desk staff can neither switch it nor reset a colleague, and a Hotel Admin
can reset anyone but IT. Administrator is exempt: it is the way back in.
"""

import time
from unittest.mock import patch

import frappe
import pyotp
from frappe.auth import LoginManager
from frappe.tests import IntegrationTestCase
from frappe.twofactor import get_otpsecret_for_, should_run_2fa

from kamra import security

PWD = "TwoStep!Test9x"
DESK, GM, IT, HK = "desk@twostep.test", "gm@twostep.test", "it@twostep.test", "hk@twostep.test"


def _user(email: str, role: str):
	if not frappe.db.exists("User", email):
		frappe.get_doc({"doctype": "User", "email": email, "first_name": role, "send_welcome_email": 0,
		                "new_password": PWD, "roles": [{"role": role}]}).insert(ignore_permissions=True)


def _login(**form):
	"""One POST to /api/method/login. Returns (signed-in user or None, response)."""
	frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- a sign-in starts signed out
	frappe.local.form_dict = frappe._dict(form)
	frappe.local.response = frappe._dict()
	frappe.local.request_ip = "127.0.0.1"
	frappe.local.login_manager = lm = LoginManager.__new__(LoginManager)
	lm.user, lm.info, lm.full_name, lm.user_type = None, None, None, None
	done = []
	with patch.object(LoginManager, "post_login", lambda self, *a, **k: done.append(self.user)):
		lm.login()
	return (done[0] if done else None), frappe.local.response


def _code(user: str) -> str:
	"""The user's authenticator code, taken with at least 10 s left in its 30 s window.
	The sign-in that checks it runs the password check first, so a code taken at a
	window's edge can be stale by the time Frappe verifies it (a flaky CI failure)."""
	totp = pyotp.TOTP(get_otpsecret_for_(user))
	left = totp.interval - time.time() % totp.interval
	if left < 10:
		time.sleep(left + 0.1)
	return totp.now()


class TwoStepTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture setup
		frappe.defaults.clear_default(security.DEFAULT_DONE)        # each test starts before the Cloud default
		if not frappe.db.exists("Property", {}):
			frappe.get_doc({"doctype": "Property", "property_name": "TEST Two Step Inn"}).insert(
				ignore_permissions=True)
		_user(DESK, "Front Desk"), _user(GM, "Hotel Admin"), _user(IT, "System Manager"), _user(HK, "Housekeeping")
		self.mail = patch("kamra.security._can_send", return_value=True)
		self.mail.start()
		# start from off, whatever the site was left at
		frappe.db.set_single_value("System Settings", "enable_two_factor_auth", 0)
		frappe.db.set_value("Role", {"two_factor_auth": 1}, "two_factor_auth", 0)
		frappe.clear_cache()
		self.sent = patch("frappe.twofactor.send_token_via_email", return_value=True)
		self.sent_mock = self.sent.start()
		# Frappe commits when it first makes a person's secret: keep the test inside its rollback
		self.commit = patch.object(frappe.db, "commit", lambda *a, **k: None)
		self.commit.start()

	def tearDown(self):
		self.mail.stop(), self.sent.stop(), self.commit.stop()
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture teardown
		frappe.local.form_dict = frappe._dict()
		frappe.db.rollback()
		frappe.clear_cache()      # System Settings and the roles are cached past the rollback
		frappe.cache.hdel("login_failed_count", "127.0.0.1")

	def test_password_alone_is_not_enough_and_the_code_is(self):
		self.assertEqual(_login(usr=DESK, pwd=PWD)[0], DESK)          # off: password signs in
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser
		out = security.set_two_step(1, ["Front Desk", "Hotel Admin"])
		self.assertTrue(out["enabled"])
		self.assertEqual([r["role"] for r in out["roles"] if r["on"]], ["Hotel Admin", "Front Desk"])
		self.assertEqual(frappe.db.get_single_value("System Settings", "two_factor_method"), "OTP App")

		user, res = _login(usr=DESK, pwd=PWD)
		self.assertIsNone(user, "a password alone signed in")
		self.assertTrue(res.get("tmp_id") and res.get("verification"))
		with self.assertRaises(frappe.AuthenticationError):
			_login(tmp_id=res["tmp_id"], otp="000000")
		_user2, res = _login(usr=DESK, pwd=PWD)
		code = _code(DESK)
		self.assertEqual(_login(tmp_id=res["tmp_id"], otp=code)[0], DESK)
		with self.assertRaises(Exception):                            # a made-up step id is no way in
			_login(tmp_id="nosuchid", otp=code)

		# roles left out, and Administrator, still sign in with the password
		self.assertFalse(should_run_2fa(HK))
		self.assertEqual(_login(usr=HK, pwd=PWD)[0], HK)
		self.assertFalse(should_run_2fa("Administrator"))

		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser
		self.assertFalse(security.set_two_step(0)["enabled"])
		self.assertEqual(_login(usr=DESK, pwd=PWD)[0], DESK)

	def test_the_code_can_come_by_email(self):
		from kamra import sso
		out = security.set_two_step(1, ["Front Desk"], method="Email")
		self.assertEqual(out["method"], "Email")
		self.assertTrue(sso.options()["code_by_email"])

		user, res = _login(usr=DESK, pwd=PWD)
		self.assertIsNone(user, "a password alone signed in")
		self.assertEqual(res["verification"]["method"], "Email")
		with self.assertRaises(frappe.AuthenticationError):
			_login(tmp_id=res["tmp_id"], otp="000000")

		_u, res = _login(usr=DESK, pwd=PWD)
		_who, token, secret, _issuer = self.sent_mock.call_args.args[:4]
		code = pyotp.HOTP(secret).at(int(token))                      # the code in that email
		self.assertEqual(_login(tmp_id=res["tmp_id"], otp=code)[0], DESK)
		with self.assertRaises(Exception):                            # one use only
			_login(tmp_id=res["tmp_id"], otp=code)

		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser
		with self.assertRaises(frappe.ValidationError):
			security.set_two_step(1, ["Front Desk"], method="SMS")    # not offered
		security.set_two_step(1, ["Front Desk"])
		self.assertFalse(sso.options()["code_by_email"])              # app again: no email code

	def test_it_cannot_be_switched_on_without_email(self):
		self.mail.stop()
		try:
			with patch("kamra.security._can_send", return_value=False):
				with self.assertRaises(frappe.ValidationError):
					security.set_two_step(1, ["Front Desk"])
				self.assertFalse(security.two_step_status()["can_send_email"])
		finally:
			self.mail.start()
		self.assertFalse(security._is_on())
		with self.assertRaises(frappe.ValidationError):
			security.set_two_step(1, [])                              # no role chosen
		with self.assertRaises(frappe.ValidationError):
			security.set_two_step(1, ["Not A Role"])

	def test_who_may_switch_and_reset(self):
		security.set_two_step(1, ["Front Desk", "Hotel Admin", "System Manager"])
		before = get_otpsecret_for_(DESK)

		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- acting as front desk
		for call in (lambda: security.set_two_step(0), lambda: security.reset_two_step(GM),
		             security.two_step_status):
			with self.assertRaises(frappe.PermissionError):
				call()

		frappe.set_user(GM)  # nosemgrep: frappe-setuser -- acting as the hotel admin
		self.assertTrue(security.two_step_status()["enabled"])
		self.assertFalse(security.two_step_status()["can_change"])
		with self.assertRaises(frappe.PermissionError):
			security.set_two_step(0)                                  # the switch is IT's
		with self.assertRaises(frappe.PermissionError):
			security.reset_two_step(IT)                               # so is an IT admin's phone
		with self.assertRaises(frappe.ValidationError):
			security.reset_two_step("Administrator")
		with patch("frappe.sendmail"):
			security.reset_two_step(DESK)
		self.assertNotEqual(get_otpsecret_for_(DESK), before, "the old authenticator still works")
		self.assertTrue(frappe.db.exists("Agent Action Log", {"action_type": "reset_two_step",
		                                                      "reference_name": DESK}))

	def test_cloud_default_skips_without_email_and_leaves_housekeeping_off(self):
		with patch("kamra.security._can_send", return_value=False):
			self.assertTrue(security.enable_default().get("skipped"))
		self.assertFalse(security._is_on())
		out = security.enable_default()
		on = [r["role"] for r in out["roles"] if r["on"]]
		self.assertIn("Front Desk", on)
		self.assertNotIn("Housekeeping", on)
		self.assertEqual(out["method"], "Email")                     # Cloud: codes by email

		security.set_two_step(0)                                      # the hotel says no
		self.assertTrue(security.enable_default().get("skipped"))     # an update leaves it off
		self.assertFalse(security._is_on())

	def test_a_property_limited_admin_resets_only_their_own_staff(self):
		security.set_two_step(1, ["Front Desk", "Hotel Admin"])
		other = frappe.db.get_value("Property", {"property_name": "TEST Two Step Annex"}) or frappe.get_doc(
			{"doctype": "Property", "property_name": "TEST Two Step Annex"}).insert(ignore_permissions=True).name
		mine = frappe.db.get_value("Property", {"name": ("!=", other)}, "name")
		for user, prop in ((GM, mine), (DESK, other)):
			frappe.db.delete("User Permission", {"user": user})
			frappe.get_doc({"doctype": "User Permission", "user": user, "allow": "Property",
			                "for_value": prop}).insert(ignore_permissions=True)
			frappe.clear_cache(user=user)
		frappe.set_user(GM)  # nosemgrep: frappe-setuser -- acting as the hotel admin
		with self.assertRaises(frappe.PermissionError):
			security.reset_two_step(DESK)                             # another property's staff
		with self.assertRaises(frappe.PermissionError):
			security.reset_two_step(HK)                               # unrestricted: beyond hers

	def test_administrator_is_never_asked_for_a_code(self):
		frappe.get_doc("User", "Administrator").add_roles("System Manager")
		security.set_two_step(1, ["System Manager", "Hotel Admin"])
		self.assertTrue(should_run_2fa(IT), "IT is asked")
		self.assertFalse(should_run_2fa("Administrator"), "the way back in needs a code")
		self.assertIn("System Manager", frappe.get_roles("Administrator"))   # its powers stay

	def test_a_reset_link_signs_nobody_in_past_two_step(self):
		"""Frappe 16's own update_password stops at /login for a two-step
		user before login_as; two-step adds no override of it. The slot is Frappe's
		own, or Kamra's single sign-on wrapper, which only refuses when password
		sign-in is off and otherwise calls Frappe's. Either way, this pins that."""
		from unittest.mock import MagicMock
		security.set_two_step(1, ["Front Desk"])
		key = frappe.get_doc("User", DESK)._reset_password(send_email=False).split("key=")[1]
		path = "frappe.core.doctype.user.user.update_password"
		served = frappe.override_whitelisted_method(path)  # what a request to `path` runs
		self.assertIn(served, (path, "kamra.sso.update_password"), "something else took the slot")
		manager = getattr(frappe.local, "login_manager", None)
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- a reset link is opened signed out
		frappe.local.login_manager = MagicMock()
		try:
			out = frappe.get_attr(served)(new_password="Vx9!quartz-Lantern-42", key=key)
			self.assertEqual(out, "/login")
			self.assertFalse(frappe.local.login_manager.login_as.called, "a reset link signed someone in")
		finally:
			frappe.local.login_manager = manager

	def test_a_new_role_is_covered_like_the_one_it_came_from(self):
		"""Two-step is per role: a role made with it off would let anyone moved
		onto it sign in with a password alone."""
		from kamra import roles
		from kamra.staff import clone_role
		security.set_two_step(1, ["Front Desk", "Hotel Admin"])
		roles.create_role("Test Two Step Copy", copy_from="Front Desk")
		roles.create_role("Test Two Step Empty")
		frappe.set_user(GM)  # nosemgrep: frappe-setuser -- a hotel admin copies a role on Staff & access
		clone_role(None, "Front Desk", "Test Two Step GM Copy")
		clone_role(None, "Housekeeping", "Test Two Step HK Copy")
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser
		for role, want in (("Test Two Step Copy", 1), ("Test Two Step Empty", 1),
		                   ("Test Two Step GM Copy", 1), ("Test Two Step HK Copy", 0)):
			self.assertEqual(frappe.db.get_value("Role", role, "two_factor_auth"), want, role)
		frappe.get_doc("User", DESK).remove_roles("Front Desk")
		frappe.get_doc("User", DESK).add_roles("Test Two Step GM Copy")
		self.assertTrue(should_run_2fa(DESK), "a copy of Front Desk skipped the code")
