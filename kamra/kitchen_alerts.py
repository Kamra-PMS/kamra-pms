"""Ring the kitchen's devices for a new order until somebody starts it.

Every send to the kitchen (kamra.pos._fire) rings once, then once a minute
while a dish still waits for Start, ten times at most, and then F&B is told.
The scheduler runs ring_due every minute. Frappe's own tick is 4 minutes
unless the server sets scheduler_tick_interval to 60."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, now_datetime

from kamra import push
from kamra.notifications import record, room_no
from kamra.pos import _parse_tables, _refunded_in_full
from kamra.settings import get_setting

MAX_ALERTS = 10
GAP_SECONDS = 45  # under a minute, so a tick that comes a little early still counts
ORDER = "POS Order"
PERM = (ORDER, "take_orders")
FIELDS = ["name", "property", "outlet", "status", "room", "table_no", "order_type", "kot_no",
          "paid_amount", "refunded_amount", "alerts_open", "alerts_sent", "last_alert_at"]


def enabled(property: str) -> bool:
	return bool(cint(get_setting(property, "pos_kitchen_alerts", 0)))


def start(doc) -> None:
	"""An order went to the kitchen: a fresh ten tries, the first now. The
	order must go through whatever happens to the alert."""
	if not enabled(doc.property):
		return
	frappe.db.set_value(ORDER, doc.name, {"alerts_open": 1, "alerts_sent": 0, "last_alert_at": None},
	                    update_modified=False)
	try:
		frappe.enqueue("kamra.kitchen_alerts.ring", queue="short", order=doc.name, enqueue_after_commit=True)
	except Exception:
		frappe.log_error(title=f"Kitchen alert not queued for {doc.name}")  # the timer rings it


def _waits(order: str, unstarted: bool) -> bool:
	"""The kitchen has a dish of this order: any sent one, or only one still
	waiting for Start."""
	filters = {"parent": order, "parenttype": ORDER, "kot_status": "Fired", "voided": 0}
	if unstarted:
		filters["started_at"] = ("is", "not set")
	return bool(frappe.db.exists("POS Order Item", filters))


def _where(o, outlet_name: str, lang: str | None) -> str:
	"""Where the food goes, naming nobody: the till lets anything be typed as a
	table, so one the outlet does not list shows only if it looks like a number."""
	if o.order_type == "Takeaway":
		return _("Takeaway", lang)
	if o.order_type == "Delivery":
		return _("Delivery", lang)
	if o.room:
		return _("Room {0}", lang).format(room_no(o.room))
	table = (o.table_no or "").strip()
	listed = [t for t, _seats, _area in _parse_tables(frappe.db.get_value("POS Outlet", o.outlet, "tables"))]
	if table and (table in listed or (len(table) <= 8 and any(c.isdigit() for c in table))):
		return _("Table {0}", lang).format(table)
	return outlet_name


def _message(o, user: str, start_due: bool) -> dict:
	"""Place, KOT number and outlet only: it shows on a locked screen."""
	lang = frappe.db.get_value("User", user, "language")
	outlet = frappe.db.get_value("POS Outlet", o.outlet, "outlet_name")
	do = (_("Open the kitchen screen and tap Start.", lang) if start_due
	      else _("Open the kitchen screen.", lang))
	return {"title": _("New order: {0}", lang).format(_where(o, outlet, lang)),
	        "body": f"{_('KOT {0}, {1}.', lang).format(o.kot_no, outlet)} {do}",
	        "tag": o.name, "url": "/kamra/kitchen"}


def _close(order: str) -> None:
	frappe.db.set_value(ORDER, order, "alerts_open", 0, update_modified=False)


def ring(order: str) -> None:
	"""One alert for one order, if one is due."""
	o = frappe.db.get_value(ORDER, order, FIELDS, as_dict=True, for_update=True)
	if not o or not cint(o.alerts_open):
		return
	sent = cint(o.alerts_sent)
	# the first tells of the order; the ones after are for a dish nobody has started
	if not (enabled(o.property) and o.status != "Cancelled" and not _refunded_in_full(o)
	        and _waits(order, unstarted=sent > 0)):
		_close(order)
		return
	if o.last_alert_at and o.last_alert_at > add_to_date(now_datetime(), seconds=-GAP_SECONDS):
		return
	if sent >= MAX_ALERTS:
		_close(order)
		outlet = frappe.db.get_value("POS Outlet", o.outlet, "outlet_name")
		record(o.property, "fnb", f"Nobody has started the kitchen order - {_where(o, outlet, 'en')}",
		       doctype=ORDER, name=order, route="/kitchen")
		return
	# an auto KOT order is started as it is sent: told once, nothing to wait for
	start_due = _waits(order, unstarted=True)
	frappe.db.set_value(ORDER, order, {"alerts_sent": sent + 1, "last_alert_at": now_datetime(),
	                                   "alerts_open": cint(start_due)}, update_modified=False)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- claim the try before the slow calls, so two runs cannot both ring
	for sub in push.devices(push.KITCHEN, o.property, PERM):
		push.send(sub, _message(o, sub.user, start_due), topic=order)


def ring_due() -> None:
	"""Scheduler, every minute."""
	for name in frappe.get_all(ORDER, filters={"alerts_open": 1}, pluck="name", limit_page_length=0):
		try:
			ring(name)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- scheduled job, one order at a time
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Kitchen alert failed for {name}")
