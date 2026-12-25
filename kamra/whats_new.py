"""What's new: which guided tours a staff user has seen.

The tours themselves (their steps, text and the permission each step
needs) live in the frontend (frontend/src/lib/tours.ts), so their text is
translated like every other screen. The server only remembers, per user,
which tours they finished or skipped: a user default, so a tour shows once
across devices. "Show again later" records nothing.
"""

from __future__ import annotations

import json
import re

import frappe

SEEN_KEY = "kamra_tours_seen"
TOUR_ID = re.compile(r"^[A-Za-z0-9._-]{1,60}$")
MAX_SEEN = 100


def _seen(user: str | None = None) -> list[str]:
	raw = frappe.defaults.get_user_default(SEEN_KEY, user=user or frappe.session.user)
	try:
		return [str(t) for t in json.loads(raw)] if raw else []
	except (TypeError, ValueError):
		return []


@frappe.whitelist()
def unseen_tours(tours: str | list) -> list[str]:
	"""Of the tour ids the app offers, the ones this user has not seen."""
	ids = frappe.parse_json(tours) if isinstance(tours, str) else (tours or [])
	if frappe.session.user == "Guest":
		return []
	seen = set(_seen())
	return [t for t in ids if isinstance(t, str) and TOUR_ID.match(t) and t not in seen]


@frappe.whitelist(methods=["POST"])
def tour_done(tour: str) -> dict:
	"""Finished or skipped: do not show this tour again, on any device."""
	if frappe.session.user == "Guest" or not TOUR_ID.match(tour or ""):
		frappe.throw("Unknown tour.")
	seen = _seen()
	if tour not in seen:
		seen = [*seen, tour][-MAX_SEEN:]
		frappe.defaults.set_user_default(SEEN_KEY, json.dumps(seen))
	return {"ok": True}
