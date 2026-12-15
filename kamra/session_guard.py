"""A switched-off account is signed out everywhere, however it was switched off.

Frappe ends sessions only when a user is disabled inside a web request, at
most 100 of them, and checks `enabled` only when a session starts. So:

- `end_sessions_if_disabled` (User on_update) ends every session of a
  switched-off account, also from bench, background jobs and data import,
  and clears stale cached sessions when the account is switched back on;
- `end_sessions_of_deleted_user` (User on_trash) does the same for a deleted one;
- `refuse_disabled_user` (auth_hooks) refuses any request whose user is
  switched off or gone, which also covers `frappe.db.set_value` (no doc
  hooks) and sessions left from before this fix.

Frappe resumes a session from the redis `session` hash before the database,
so every path clears the cache as well as the Sessions table.
"""

import frappe

ALWAYS_ON = ("Guest", "Administrator")


def _cached_sids(user: str) -> list[str]:
	# ponytail: scans every cached session (one hash read); fine for a hotel's staff count
	out = []
	for sid, data in (frappe.cache.hgetall("session") or {}).items():
		if isinstance(data, dict) and data.get("user") == user:
			out.append(sid.decode() if isinstance(sid, bytes) else sid)
	return out


def end_sessions(user: str) -> None:
	"""Delete every session of `user` from the cache and the database (no 100 cap)."""
	Sessions = frappe.qb.DocType("Sessions")
	db_sids = frappe.qb.from_(Sessions).select(Sessions.sid).where(Sessions.user == user).run(pluck=True)
	sids = list(set(db_sids) | set(_cached_sids(user)))
	if not sids:
		return

	def forget():
		frappe.cache.hdel("session", sids)

	forget()
	frappe.publish_realtime("kamra_signed_out", user=user, after_commit=True)
	if frappe.flags.read_only:
		return
	frappe.db.delete("Sessions", {"user": user})
	# the request that ended them may write a session back to the cache on its way out
	frappe.db.after_commit.add(forget)


def end_sessions_if_disabled(doc, method=None) -> None:
	if doc.name in ALWAYS_ON:
		return
	# switched back on: a session cached while it was off must not resume
	if not doc.enabled or doc.has_value_changed("enabled"):
		end_sessions(doc.name)


def end_sessions_of_deleted_user(doc, method=None) -> None:
	if doc.name not in ALWAYS_ON:
		end_sessions(doc.name)


def refuse_disabled_user() -> None:
	user = frappe.session.user
	# ponytail: one primary-key read per request; cache it if it ever shows in profiles
	if not user or user in ALWAYS_ON or frappe.db.get_value("User", user, "enabled"):
		return
	# ponytail: only this request's own session here, never the full cache scan,
	# so a replayed cookie can't make each refused request read every session;
	# disabling, re-enabling and deleting the user sweep the rest (end_sessions)
	sid = frappe.session.sid
	if sid:
		frappe.cache.hdel("session", sid)
	if not frappe.flags.read_only:
		frappe.db.delete("Sessions", {"user": user})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the 401 below rolls back the request; the ended sessions must stay ended
	raise frappe.AuthenticationError
