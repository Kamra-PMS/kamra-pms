"""The session's CSRF token, when several requests ask for it at once."""

import frappe
import frappe.sessions


def session_csrf_token() -> str:
	"""`frappe.sessions.get_csrf_token`, for a session whose first requests
	arrive together.

	A new session has no token until something asks for one, and Frappe then
	saves it to the session's row. Signing in asks twice at once: the /kamra
	page load and the open tabs. MariaDB 11.6 and later refuses the second save
	("Record has changed since last read in table 'tabSessions'"), so that
	request takes the token the first one saved."""
	for attempt in (1, 2, 3):
		try:
			return frappe.sessions.get_csrf_token()
		except frappe.QueryDeadlockError:
			if attempt == 3:
				raise
			frappe.db.rollback()  # to see what the other request saved
			# ours was not saved; with none saved either, the next pass makes one
			frappe.session.data.csrf_token = _saved_token(frappe.session.sid)


def _saved_token(sid: str) -> str | None:
	sessions = frappe.qb.DocType("Sessions")
	row = frappe.qb.from_(sessions).select(sessions.sessiondata).where(sessions.sid == sid).run()
	return frappe.parse_json(row[0][0] or "{}").get("csrf_token") if row else None
