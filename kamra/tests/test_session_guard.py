"""A switched-off account keeps no session, whatever path switched it off."""

import frappe
import frappe.auth
from frappe.utils import now_datetime

from kamra import session_guard
from kamra.tests.audit_fixtures import AuditTestCase, ensure_user

USER = "ut.sessguard@example.com"


def _open_sessions(user: str, n: int) -> list[str]:
	sids = [frappe.generate_hash(length=20) for _ in range(n)]
	for sid in sids:
		frappe.db.sql("insert into `tabSessions` (sid, user, lastupdate, sessiondata) values (%s, %s, %s, '{}')",
		              (sid, user, now_datetime()))
		frappe.cache.hset("session", sid, {"user": user})
	return sids


def _count(user: str) -> int:
	return frappe.db.sql("select count(*) from `tabSessions` where user=%s", user)[0][0]


class SessionGuardTest(AuditTestCase):
	properties = ()

	def setUp(self):
		super().setUp()
		ensure_user(USER, ["Front Desk"])
		frappe.db.set_value("User", USER, "enabled", 1)

	def tearDown(self):
		if getattr(self, "sids", None):
			frappe.cache.hdel("session", self.sids)
		super().tearDown()

	def test_disabling_outside_a_request_ends_every_session(self):
		self.sids = _open_sessions(USER, 105)   # more than Frappe's 100 cap
		user = frappe.get_doc("User", USER)
		user.enabled = 0
		user.save(ignore_permissions=True)      # as bench / a job / data import would
		self.assertEqual(_count(USER), 0)
		self.assertFalse(any(frappe.cache.hget("session", s) for s in self.sids))

	def test_saving_an_enabled_user_keeps_its_sessions(self):
		self.sids = _open_sessions(USER, 2)
		frappe.get_doc("User", USER).save(ignore_permissions=True)
		self.assertEqual(_count(USER), 2)

	def test_refusal_is_registered_as_an_auth_hook(self):
		self.assertIn("kamra.session_guard.refuse_disabled_user", frappe.get_hooks("auth_hooks"))

	def test_request_from_a_switched_off_user_is_refused(self):
		self.sids = _open_sessions(USER, 3)
		frappe.db.set_value("User", USER, "enabled", 0)   # no doc hooks on this path
		frappe.set_user(USER)  # nosemgrep: frappe-setuser -- test fixture
		frappe.session.sid = self.sids[0]
		with self.assertRaises(frappe.AuthenticationError):
			frappe.auth.validate_auth_via_hooks()          # the way Frappe runs it per request
		self.assertEqual(_count(USER), 0)
		self.assertIsNone(frappe.cache.hget("session", self.sids[0]))

	def test_read_only_mode_still_refuses(self):
		self.sids = _open_sessions(USER, 1)
		frappe.db.set_value("User", USER, "enabled", 0)
		frappe.set_user(USER)  # nosemgrep: frappe-setuser -- test fixture
		frappe.session.sid = self.sids[0]   # the refused request's own session
		frappe.flags.read_only = True
		try:
			with self.assertRaises(frappe.AuthenticationError):
				session_guard.refuse_disabled_user()
		finally:
			frappe.flags.read_only = False
		self.assertIsNone(frappe.cache.hget("session", self.sids[0]))

	def test_request_from_an_enabled_user_goes_through(self):
		self.sids = _open_sessions(USER, 1)
		frappe.set_user(USER)  # nosemgrep: frappe-setuser -- test fixture
		session_guard.refuse_disabled_user()
		self.assertEqual(frappe.session.user, USER)
		self.assertEqual(_count(USER), 1)

	def test_administrator_and_guest_are_never_refused(self):
		for user in session_guard.ALWAYS_ON:
			frappe.set_user(user)  # nosemgrep: frappe-setuser -- test fixture
			session_guard.refuse_disabled_user()
			self.assertEqual(frappe.session.user, user)

	def test_cache_only_session_is_ended(self):
		frappe.db.set_value("User", USER, "enabled", 0)
		self.sids = [frappe.generate_hash(length=20)]
		frappe.cache.hset("session", self.sids[0], {"user": USER, "sid": self.sids[0], "data": {}})
		session_guard.end_sessions(USER)
		self.assertIsNone(frappe.cache.hget("session", self.sids[0]))

	def test_switching_back_on_drops_sessions_cached_while_off(self):
		frappe.db.set_value("User", USER, "enabled", 0)
		self.sids = _open_sessions(USER, 1)            # left over from before the fix
		self.sids.append(frappe.generate_hash(length=20))
		frappe.cache.hset("session", self.sids[1], {"user": USER, "sid": self.sids[1], "data": {}})
		user = frappe.get_doc("User", USER)
		user.enabled = 1
		user.save(ignore_permissions=True)
		self.assertEqual(_count(USER), 0)
		self.assertFalse(any(frappe.cache.hget("session", s) for s in self.sids))

	def test_deleting_a_user_ends_its_sessions(self):
		self.sids = _open_sessions(USER, 2)
		frappe.delete_doc("User", USER, ignore_permissions=True, force=True)
		self.assertEqual(_count(USER), 0)
		self.assertFalse(any(frappe.cache.hget("session", s) for s in self.sids))

	def test_act_as_refuses_a_switched_off_user(self):
		from kamra.authz import act_as
		frappe.db.set_value("User", USER, "enabled", 0)
		me = frappe.session.user
		with self.assertRaises(frappe.AuthenticationError), act_as(USER):
			pass
		self.assertEqual(frappe.session.user, me)
		frappe.db.set_value("User", USER, "enabled", 1)
		with act_as(USER):
			self.assertEqual(frappe.session.user, USER)
		self.assertEqual(frappe.session.user, me)

	def test_job_guard_is_registered(self):
		self.assertIn("kamra.session_guard.skip_job_of_disabled_user", frappe.get_hooks("before_job"))

	def test_job_of_a_switched_off_user_is_skipped(self):
		from frappe.utils.background_jobs import execute_job
		ran = frappe.flags.kamra_test_job_ran = []
		had = getattr(frappe.local, "job", None)
		try:
			frappe.db.set_value("User", USER, "enabled", 0)
			with self.assertRaises(session_guard.JobUserDisabled):
				execute_job(frappe.local.site, _job, None, "t", {}, user=USER, is_async=False)
			self.assertEqual(ran, [])
			frappe.db.set_value("User", USER, "enabled", 1)
			frappe.local.job = frappe._dict(user=USER)   # not execute_job: it commits
			session_guard.skip_job_of_disabled_user(method="x")
		finally:
			frappe.local.job = had
			frappe.flags.kamra_test_job_ran = None

	def test_job_guard_passes_administrator_and_scheduler_jobs(self):
		had = getattr(frappe.local, "job", None)
		try:
			for user in ("Administrator", None):
				frappe.local.job = frappe._dict(user=user)
				session_guard.skip_job_of_disabled_user(method="x")
		finally:
			frappe.local.job = had


def _job():
	frappe.flags.kamra_test_job_ran.append(1)
