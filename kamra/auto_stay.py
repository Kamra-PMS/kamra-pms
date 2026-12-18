"""Automatic check-in and check-out for rentals without a reception (#729).

Two property settings, both off by default (Settings > Stay policies):

  auto_check_in   a Confirmed stay that has a room is checked in on its
                  arrival date once the property's clock passes its check-in
                  time. Missing ID, registration or payment do not block it:
                  the same `check_in` the desk uses runs, so the room, folio,
                  activity log and realtime updates are identical, and the
                  soft check-in steps stay open on the stay for staff.
                  The night audit then never marks No Shows (see
                  kamra.no_show.audit_outcome); staff set those by hand with
                  the No Show action, which also puts the dates back on sale.
  auto_check_out  a stay in house is checked out on the departure date once
                  the check-out time has passed, through the same `check_out`.
                  A stay that owes (or is owed) money, or has an open bill, is
                  refused by check_out and left for staff; that is logged once.

Scheduler, every 15 minutes, per property, on the property's own clock. Safe
to repeat: only stays still Confirmed / Checked In are touched.
"""

from __future__ import annotations

from datetime import datetime, time

import frappe
from frappe.utils import cint, getdate

from kamra.no_show import _as_time, property_now

REASON = "automatic check-in"
AGENT = "Automatic stays"


def run_auto_stays():
	"""Scheduler entry (every 15 min): each active property that turned a
	setting on is handled on its own; one failing never stops the rest."""
	props = frappe.get_all(
		"Property", filters={"disabled": 0}, pluck="name",
		or_filters={"auto_check_in": 1, "auto_check_out": 1})
	for p in props:
		try:
			auto_check_in_for_property(p)
			auto_check_out_for_property(p)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Automatic check-in/out failed: {p}")


def _due(property: str, field: str, default: str, now: datetime | None) -> tuple[datetime, time]:
	now = now or property_now(property)
	t = _as_time(frappe.db.get_value("Property", property, field)) \
		or _as_time(default)
	return now, t


def auto_check_in_for_property(property: str, now: datetime | None = None) -> list[str]:
	"""Check in today's Confirmed arrivals that have a room, once the check-in
	time has passed. Returns the stays checked in."""
	if not cint(frappe.db.get_value("Property", property, "auto_check_in")):
		return []
	now, at = _due(property, "checkin_time", "14:00", now)
	if now.time() < at:
		return []
	from kamra.checkin import audit_overdue
	if audit_overdue(property):
		return []  # check_in would refuse every one; wait for the audit
	from kamra.api import check_in
	from kamra.savings import log_action
	done = []
	for name in frappe.get_all(
			"Reservation",
			filters={"property": property, "status": "Confirmed",
			         "check_in_date": str(now.date()), "room": ("is", "set")},
			order_by="name asc", pluck="name"):
		frappe.db.savepoint("auto_stay")
		try:
			out = check_in(name)
		except Exception:
			# e.g. the room is not free yet: leave it for staff, try next tick
			frappe.db.rollback(save_point="auto_stay")  # this stay only
			frappe.log_error(title=f"Automatic check-in refused: {name}")
			continue
		pending = ", ".join(p["title"] for p in out.get("pending_backfill") or [])
		log_action("auto_check_in", "Reservation", name, property,
		           rationale=f"{REASON}: {name} checked in by the system"
		                     + (f"; still open: {pending}" if pending else ""),
		           agent_name=AGENT, autonomy="Full", channel="API")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- scheduler job: each stay stands on its own
		done.append(name)
	return done


def auto_check_out_for_property(property: str, now: datetime | None = None) -> list[str]:
	"""Check out stays in house whose departure date has come and whose
	check-out time has passed - only when nothing is owed. Returns the stays
	checked out."""
	if not cint(frappe.db.get_value("Property", property, "auto_check_out")):
		return []
	now, at = _due(property, "checkout_time", "11:00", now)
	from kamra.api import check_out
	from kamra.savings import log_action
	done = []
	for name, out_date in frappe.get_all(
			"Reservation",
			filters={"property": property, "status": "Checked In",
			         "check_out_date": ("<=", str(now.date()))},
			order_by="name asc", fields=["name", "check_out_date"],
			as_list=True):
		if getdate(out_date) == now.date() and now.time() < at:
			continue
		frappe.db.savepoint("auto_stay")
		try:
			check_out(name)
		except Exception as e:
			frappe.db.rollback(save_point="auto_stay")  # this stay only
			# waiting for its room check: ask housekeeping, as the desk would
			from kamra.room_assets import ask_if_waiting
			if ask_if_waiting(name):
				frappe.db.commit()  # nosemgrep: frappe-manual-commit -- scheduler job: the request stands on its own
			# an open balance or bill: staff settle it. Flag once, not every tick.
			if not frappe.db.exists("Agent Action Log", {
					"action_type": "auto_check_out_skipped",
					"reference_name": name}):
				log_action("auto_check_out_skipped", "Reservation", name, property,
				           rationale=f"automatic check-out not done, left for staff: "
				                     f"{frappe.utils.strip_html(str(e))[:200]}",
				           agent_name=AGENT, autonomy="Full", channel="API")
				frappe.db.commit()  # nosemgrep: frappe-manual-commit -- keeps the flag after the rollback above
			continue
		log_action("auto_check_out", "Reservation", name, property,
		           rationale=f"automatic check-out: {name} checked out by the system",
		           agent_name=AGENT, autonomy="Full", channel="API")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- scheduler job: each stay stands on its own
		done.append(name)
	return done
