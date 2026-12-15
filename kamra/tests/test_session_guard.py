"""A switched-off account keeps no session, whatever path switched it off."""

import frappe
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

	def test_request_from_a_switched_off_user_is_refused(self):
		self.sids = _open_sessions(USER, 3)
		frappe.db.set_value("User", USER, "enabled", 0)   # no doc hooks on this path
		frappe.set_user(USER)  # nosemgrep: frappe-setuser -- test fixture
		with self.assertRaises(frappe.AuthenticationError):
			session_guard.refuse_disabled_user()
		self.assertEqual(_count(USER), 0)

	def test_request_from_an_enabled_user_goes_through(self):
		frappe.set_user(USER)  # nosemgrep: frappe-setuser -- test fixture
		session_guard.refuse_disabled_user()
