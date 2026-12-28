"""Keep visitors out of the public demo while it rebuilds.

The nightly reset (kamra.scripts.reset_demo) wipes the demo and replays
weeks of history day by day; partway through, the hotel sits on a past
business date. During that window web requests get Frappe's maintenance
page instead of a half-built hotel.

The flag is a timestamp, not an on/off switch: past REBUILD_MINUTES it is
ignored, so a reset that dies halfway can never leave the demo shut.
Real tenants never set it; for them this is one cached default lookup.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import get_datetime, now_datetime, time_diff_in_seconds

# The sites anyone can sign in to with a printed password.
PLAYGROUND_SITES = {
	"demo.kamrapms.com",
	"nightly.kamrapms.com",
}

FLAG = "kamra_demo_rebuilding"
REBUILD_MINUTES = 20


def start_rebuild() -> None:
	frappe.db.set_default(FLAG, str(now_datetime()))
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- visitors must see the flag before the wipe starts


def end_rebuild() -> None:
	frappe.db.set_default(FLAG, "")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- reopen the demo as soon as it is built


def rebuilding() -> bool:
	since = frappe.db.get_default(FLAG)
	if not since:
		return False
	try:
		age = time_diff_in_seconds(now_datetime(), get_datetime(since))
	except Exception:
		return False
	return 0 <= age < REBUILD_MINUTES * 60


def block_while_rebuilding() -> None:
	"""before_request: the maintenance page while the demo rebuilds."""
	if getattr(frappe.local, "request", None) is None:
		return
	if rebuilding():
		raise frappe.SessionStopped("The demo is resetting. Back in a minute.")


def on_public_demo() -> bool:
	return frappe.local.site in PLAYGROUND_SITES


def keep_demo_login(doc, method=None) -> None:
	"""doc_events on User: on the public demo a visitor cannot change the
	password of a printed account or switch it off, which would shut everyone
	else out until the next reset. The same two events that see every password
	change for kamra.mcp_oauth.revoke_on_password_change."""
	if not on_public_demo() or frappe.session.user == "Administrator":
		return
	from kamra.scripts.seed_users import USERS
	if doc.name not in {spec["email"] for spec in USERS}:
		return
	if method == "validate_reset_password" or doc.get("new_password") or not doc.enabled:
		frappe.throw(_("Everyone shares this demo account, so its password and status cannot be changed."),
		             frappe.PermissionError)


def refuse_ai_change() -> None:
	"""The public demo's AI provider, model and key are ours: visitors use
	them, they do not point them somewhere else."""
	if on_public_demo() and frappe.session.user != "Administrator":
		frappe.throw(_("The AI provider cannot be changed on the shared demo."), frappe.PermissionError)
