"""Keyboard shortcuts each person chooses for the front desk.

Only the keys someone changed are stored, as a user default (per user, on
the server, so they are the same on every computer). Which actions exist
and what their built-in keys are lives with the screens
(frontend/src/lib/shortcuts.ts); a shortcut only presses a button that is
already on screen, so it gives nobody a right they don't have.
"""

import json
import re

import frappe
from frappe import _

from kamra.authz import require_perm

USER_KEY = "kamra_keyboard_shortcuts"
MAX_SHORTCUTS = 60

_ACTION = re.compile(r"[a-z][a-z_]{0,29}")
_KEYS = re.compile(r"(?:(?:Mod|Alt)\+(?:Alt\+)?(?:Shift\+)?(?:[A-Za-z][A-Za-z0-9]{0,19}|[0-9!-/:-@\[-`{-~])|F[0-9]{1,2})")


def _parse(raw):
	if isinstance(raw, str):
		try:
			return json.loads(raw or "{}")
		except ValueError:
			return None
	return raw


def _valid(action, keys) -> bool:
	return (isinstance(action, str) and isinstance(keys, str)
	        and bool(_ACTION.fullmatch(action)) and bool(_KEYS.fullmatch(keys)))


@frappe.whitelist()
@require_perm("Property", "use_console")
def get_my_shortcuts() -> dict:
	"""The keys this person changed: {action: keys}. Empty when none."""
	raw = _parse(frappe.defaults.get_user_default(USER_KEY, user=frappe.session.user))
	if not isinstance(raw, dict):
		return {}
	return {a: k for a, k in raw.items() if _valid(a, k)}


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "use_console")
def save_my_shortcuts(shortcuts: str | dict) -> dict:
	"""Replace this person's own keys. An empty set goes back to Kamra's."""
	rows = _parse(shortcuts)
	if not isinstance(rows, dict) or len(rows) > MAX_SHORTCUTS or not all(_valid(a, k) for a, k in rows.items()):
		frappe.throw(_("Those shortcuts can't be saved. Choose the keys again."))
	if rows:
		frappe.defaults.set_user_default(USER_KEY, json.dumps(rows, sort_keys=True))
	else:
		frappe.defaults.clear_user_default(USER_KEY)
	return get_my_shortcuts()
