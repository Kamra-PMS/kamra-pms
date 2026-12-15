"""A switched-off account is signed out everywhere, however it was switched off.

Frappe ends sessions only when a user is disabled inside a web request, at
most 100 of them, and checks `enabled` only when a session starts. So:

- `end_sessions_if_disabled` (User on_update) ends every session of a
  switched-off account, also from bench, background jobs and data import;
- `refuse_disabled_user` (auth_hooks) refuses any request whose user is
  switched off, which also covers `frappe.db.set_value` (no doc hooks) and
  sessions left from before this fix.
"""

import frappe

ALWAYS_ON = ("Guest", "Administrator")


def end_sessions(user: str) -> None:
	"""Delete every session of `user` (no 100 cap, unlike clear_sessions)."""
	Sessions = frappe.qb.DocType("Sessions")
	sids = frappe.qb.from_(Sessions).select(Sessions.sid).where(Sessions.user == user).run(pluck=True)
	if not sids:
		return
	frappe.db.delete("Sessions", {"user": user})
	frappe.cache.hdel("session", sids)


def end_sessions_if_disabled(doc, method=None) -> None:
	if not doc.enabled and doc.name not in ALWAYS_ON:
		end_sessions(doc.name)


def refuse_disabled_user() -> None:
	user = frappe.session.user
	# ponytail: one primary-key read per request; cache it if it ever shows in profiles
	if not user or user in ALWAYS_ON or frappe.db.get_value("User", user, "enabled"):
		return
	end_sessions(user)
	frappe.db.commit()  # the 401 below rolls back the request
	raise frappe.AuthenticationError
