"""An open tab refreshes a CSRF token that went stale after a sign-in in
another tab (#467): kamra.api.csrf_token hands out the session's current
token, and nothing to a guest.

A new session has no token until something asks for one. Right after signing
in two requests ask at once, the /kamra page load and the open tabs, and
MariaDB refuses the second write to the session's row. That was a 500."""

import threading
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import now_datetime

from kamra import api
from kamra.www import kamra as shell


class CsrfRefreshTestCase(IntegrationTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture teardown

	def test_signed_in_user_gets_the_session_token(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		self.assertEqual(api.csrf_token(), frappe.sessions.get_csrf_token())

	def test_guest_gets_none(self):
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- test fixture
		self.assertIsNone(api.csrf_token())


class FirstRequestsAtOnceTestCase(IntegrationTestCase):
	"""This test is one request of a just-signed-in session; `meanwhile` is
	another one, on its own database connection, that writes the session's row
	after this one has read it. These commit, so the row is removed after."""

	def setUp(self):
		# before MariaDB 11.6 there is no such check, and both writes go in
		if not frappe.db.sql("SHOW VARIABLES LIKE 'innodb_snapshot_isolation'"):
			self.skipTest("this database takes both writes")
		self.sid = frappe.generate_hash()
		self.saved = (frappe.local.session, getattr(frappe.local, "session_obj", None),
		              frappe.local.form_dict)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the next statements start a fresh transaction
		frappe.db.sql("SET SESSION innodb_snapshot_isolation = ON")
		frappe.db.sql(
			"insert into `tabSessions` (sid, user, lastupdate, sessiondata, status)"
			" values (%s, 'Administrator', %s, %s, 'Active')",
			(self.sid, now_datetime(), self.session_data()))
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- as sign-in does
		self.addCleanup(self.remove)
		# outside tests Frappe writes a new token to the row straight away
		not_in_test = patch.object(frappe, "in_test", False)
		not_in_test.start()
		self.addCleanup(not_in_test.stop)
		# this request resumes the session, and so has read the database
		frappe.local.form_dict = frappe._dict(sid=self.sid)
		frappe.local.request_ip = "127.0.0.1"
		frappe.local.session_obj = frappe.sessions.Session(user=None, resume=True)
		self.assertEqual(frappe.session.user, "Administrator")
		self.assertFalse(frappe.session.data.csrf_token)

	def remove(self):
		frappe.db.rollback()
		frappe.local.session, frappe.local.session_obj, frappe.local.form_dict = self.saved
		frappe.cache.hdel("session", self.sid)
		frappe.db.sql("delete from `tabSessions` where sid = %s", self.sid)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- undo the committed row
		frappe.db.sql("SET SESSION innodb_snapshot_isolation = DEFAULT")

	def session_data(self, **more):
		return frappe.as_json({"user": "Administrator", "last_updated": str(now_datetime()),
		                       "session_expiry": "240:00:00", **more})

	def meanwhile(self, **data):
		"""Another request of the same session saves its data."""
		site, sites_path, row = frappe.local.site, frappe.local.sites_path, self.session_data(**data)

		def run():
			frappe.init(site, sites_path=sites_path)
			try:
				frappe.connect()
				frappe.db.sql("update `tabSessions` set sessiondata = %s where sid = %s", (row, self.sid))
				frappe.db.commit()  # nosemgrep: frappe-manual-commit -- as the other request would
			finally:
				frappe.destroy()

		thread = threading.Thread(target=run)
		thread.start()
		thread.join(timeout=30)

	def saved_token(self):
		frappe.db.rollback()  # a fresh snapshot, to see what was committed
		return frappe.parse_json(frappe.db.sql(
			"select sessiondata from `tabSessions` where sid = %s", self.sid)[0][0]).get("csrf_token")

	def test_the_open_tab_takes_the_token_the_page_saved(self):
		self.meanwhile(csrf_token="from-the-page")
		self.assertEqual(api.csrf_token(), "from-the-page")
		self.assertEqual(self.saved_token(), "from-the-page")

	def test_the_page_takes_the_token_the_open_tab_saved(self):
		self.meanwhile(csrf_token="from-the-tab")
		frappe.local.response_headers = frappe.local.response_headers.__class__()
		with patch.object(frappe, "request", MagicMock(path="/kamra")):
			html = shell.get_context(frappe._dict()).spa_html
		self.assertIn('window.csrf_token = "from-the-tab"', html)
		self.assertEqual(self.saved_token(), "from-the-tab")

	def test_a_write_without_a_token_still_ends_with_one_saved(self):
		self.meanwhile()
		token = api.csrf_token()
		self.assertTrue(token)
		self.assertEqual(self.saved_token(), token)
