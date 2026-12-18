"""Ring housekeeping phones for a room check until somebody takes it.

The scheduler runs ring_due every minute. Frappe's own tick is 4 minutes
unless the server sets scheduler_tick_interval to 60. One alert a tick, ten
at most, then the front desk is told to call."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, now_datetime

from kamra import push
from kamra.authz import restricted_properties
from kamra.notifications import record, room_no
from kamra.settings import get_setting

MAX_ALERTS = 10
GAP_SECONDS = 45  # under a minute, so a tick that comes a little early still counts
TASK = "Housekeeping Task"
FIELDS = ["name", "property", "room", "reservation", "task_type", "status", "assigned_to_user",
          "assignment_status", "alerts_sent", "last_alert_at", "alerts_unanswered"]


def enabled(property: str) -> bool:
	return bool(cint(get_setting(property, "hk_room_check_before_checkout", 0))
	            and cint(get_setting(property, "hk_room_check_alerts", 0)))


def _waiting(t) -> bool:
	"""Asked for, not taken, and the guest still there."""
	return (t.task_type == "Room Check" and t.status == "Pending" and t.assignment_status != "Accepted"
	        and enabled(t.property)
	        and frappe.db.get_value("Reservation", t.reservation, "status") == "Checked In")


def _may_ring(user: str, property: str) -> bool:
	if not cint(frappe.db.get_value("User", user, "enabled")):
		return False
	allowed = restricted_properties(user)  # None: not limited to any
	if allowed is not None and property not in allowed:
		return False
	return frappe.has_permission(TASK, "do_housekeeping", user=user, ignore_share_permissions=True)


def phones(t) -> list:
	"""Phones to ring: turned on by someone who may do housekeeping at this
	property; only one person's if the room has been given to them."""
	subs = frappe.get_all(push.DOCTYPE, filters={"user": t.assigned_to_user} if t.assigned_to_user else {},
	                      fields=["name", "user", "endpoint", "p256dh", "auth_secret"], limit_page_length=0)
	may = {user: _may_ring(user, t.property) for user in {s.user for s in subs}}
	return [s for s in subs if may[s.user]]


def _message(t, user: str) -> dict:
	"""Room number only: it shows on a locked phone."""
	lang = frappe.db.get_value("User", user, "language")
	return {"title": _("Room {0} needs a check", lang).format(room_no(t.room)),
	        "body": _("A guest is checking out. Open Housekeeping and take the room.", lang),
	        "tag": t.name, "url": "/kamra/hk"}


def reset(task: str) -> None:
	frappe.db.set_value(TASK, task, {"alerts_sent": 0, "last_alert_at": None, "alerts_unanswered": 0},
	                    update_modified=False)


def start(task: str) -> None:
	"""A check was asked for (again): a fresh ten tries, the first now."""
	reset(task)
	frappe.enqueue("kamra.room_alerts.ring", queue="short", task=task, enqueue_after_commit=True)


def assigned(task: str, property: str) -> None:
	"""A room check was handed to one person: ring them now, not at the next
	timer run. It is one more try on the same count (the ten are not given
	back), and nothing rings once the ten are used up."""
	if enabled(property):
		frappe.enqueue("kamra.room_alerts.ring", queue="short", task=task, skip_gap=True,
		               enqueue_after_commit=True)


def ring(task: str, skip_gap: bool = False) -> None:
	"""One alert for one room check, if one is due. skip_gap: ring even though
	the last one was seconds ago (the room was just given to someone)."""
	t = frappe.db.get_value(TASK, task, FIELDS, as_dict=True, for_update=True)
	if not t or not _waiting(t):
		return
	if not skip_gap and t.last_alert_at and t.last_alert_at > add_to_date(now_datetime(), seconds=-GAP_SECONDS):
		return
	if cint(t.alerts_sent) >= MAX_ALERTS:
		_give_up(t)
		return
	to = phones(t)
	if not to:
		return  # nobody is listening: the desk sees that, and no try is used
	frappe.db.set_value(TASK, task, {"alerts_sent": cint(t.alerts_sent) + 1, "last_alert_at": now_datetime()},
	                    update_modified=False)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- claim the try before the slow calls, so two runs cannot both ring
	for sub in to:
		push.send(sub, _message(t, sub.user), topic=t.name)


def _give_up(t) -> None:
	if cint(t.alerts_unanswered):
		return
	frappe.db.set_value(TASK, t.name, "alerts_unanswered", 1, update_modified=False)
	record(t.property, "front-desk",
	       f"No answer from housekeeping - Room {room_no(t.room)} is waiting for a check",
	       doctype="Reservation", name=t.reservation, route=f"/reservations?open={t.reservation}")


def ring_due() -> None:
	"""Scheduler, every minute."""
	for name in frappe.get_all(TASK, pluck="name", limit_page_length=0, filters={
			"task_type": "Room Check", "status": "Pending", "alerts_unanswered": 0,
			"assignment_status": ("!=", "Accepted")}):
		try:
			ring(name)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- scheduled job, one room at a time
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Phone alert failed for {name}")


def state(task: str) -> dict | None:
	"""What the front desk's check-out box says about the alerts."""
	t = frappe.db.get_value(TASK, task, FIELDS, as_dict=True)
	if not enabled(t.property):
		return None
	return {"sent": cint(t.alerts_sent), "of": MAX_ALERTS, "phones": len(phones(t)),
	        "unanswered": bool(cint(t.alerts_unanswered))}
