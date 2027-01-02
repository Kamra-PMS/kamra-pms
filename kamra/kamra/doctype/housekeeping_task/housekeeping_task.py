# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_to_date, get_datetime, now_datetime

# priority -> minutes allowed before the clean is overdue. Defaults - each
# property sets its own in Settings -> Housekeeping (hk_sla_<priority>).
HK_SLA_MINUTES = {"Urgent": 20, "High": 45, "Medium": 90, "Low": 180}


def sla_minutes(property: str | None, priority: str | None) -> int:
	from kamra.settings import get_setting
	p = priority if priority in HK_SLA_MINUTES else "Medium"
	return int(get_setting(property, f"hk_sla_{p.lower()}", HK_SLA_MINUTES[p]))


class HousekeepingTask(Document):
	def before_insert(self):
		if self.task_type == "Inspection" and not self.clean_task and self.room:
			# the clean this inspection checks: its attendant owns the pass
			# rate (kamra.housekeeping.hk_quality)
			self.clean_task = frappe.db.get_value(
				"Housekeeping Task",
				{"room": self.room, "task_type": ("not in", ("Inspection", "Extra Bed")),
				 "status": ("in", ("Done", "Verified"))},
				"name", order_by="modified desc")
		if not self.due_by:
			self.due_by = add_to_date(
				now_datetime(),
				minutes=sla_minutes(self.property, self.priority),
			)

	def validate(self):
		# a room check is finished by saving the count (kamra.room_assets), so
		# that "done" on the board always means somebody counted
		if (self.task_type == "Room Check" and self.status in ("Done", "Verified")
				and self.has_value_changed("status") and not self.flags.kamra_room_counted):
			frappe.throw(_("Count the room's items to finish a room check."))

	def on_update(self):
		previous = self.get_doc_before_save()
		if (self.task_type == "Room Check" and previous and self.assigned_to_user
				and self.assignment_status == "Assigned" and self.has_value_changed("assigned_to_user")):
			# handed to someone: their phone rings now. The count of alerts and the
			# desk's "no answer" stay as they are; only a decline starts fresh (hk_reject_task)
			from kamra import room_alerts
			room_alerts.assigned(self.name, self.property)
		old_status = previous.status if previous else None
		if self.status == old_status:
			return
		if self.status in ("Done", "Verified") and not self.completed_on:
			self.db_set("completed_on", now_datetime(), update_modified=False)
		if (self.status == "Verified" and self.task_type == "Inspection"
				and not self.inspection_result):
			self.db_set("inspection_result", "Passed", update_modified=False)
		# Completed cleans flow back into the room's live status so the
		# front desk (and any agent checking availability) sees readiness.
		if self.task_type == "Room Check":
			# the guest is still in the room: its housekeeping status stays
			pass
		elif self.task_type == "Extra Bed":
			# a bed was brought in: says nothing about how clean the room is
			if self.due_by and now_datetime() > get_datetime(self.due_by):
				self.db_set("breached", 1, update_modified=False)
		elif self.status == "Done" and self.task_type == "Inspection":
			# an inspection never sets a room back to plain Clean: it is
			# passed by Verified (below); a Done here just closes the task
			if self.due_by and now_datetime() > get_datetime(self.due_by):
				self.db_set("breached", 1, update_modified=False)
		elif self.status == "Done":
			from kamra.housekeeping import set_room_status
			set_room_status(self.room, "Clean")
			if self.due_by and now_datetime() > get_datetime(self.due_by):
				self.db_set("breached", 1, update_modified=False)
			from kamra.housekeeping import notify_room_ready
			notify_room_ready(self)
			try:
				from kamra.turnover import on_checkout_clean_done
				on_checkout_clean_done(self)
			except Exception:
				frappe.log_error(title="Turnover inspection spawn failed")
		elif self.status == "Verified":
			# Inspection verified → Ready (STR) or Inspected (hotel default).
			profile = None
			try:
				from kamra.turnover import get_turnover_profile, mark_room_ready
				profile = get_turnover_profile(self.property)
			except Exception:
				profile = None
			if profile and profile.get("requires_inspection"):
				mark_room_ready(self.room)
			else:
				from kamra.housekeeping import set_room_status
				set_room_status(self.room, "Inspected")
