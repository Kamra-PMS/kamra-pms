# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class CleaningChecklist(Document):
	"""The steps an attendant ticks on one kind of clean, for one room type
	(or, with no room type, for every room type without its own list).
	Read by kamra.housekeeping.checklist_for."""

	def validate(self):
		self.items = "\n".join(s for s in steps(self.items))
		if not self.items:
			frappe.throw(_("Add at least one step, one per line."))
		if self.room_type and frappe.db.get_value(
				"Room Type", self.room_type, "property") != self.property:
			frappe.throw(_("That room type belongs to another property."))
		if not self.disabled and frappe.db.exists("Cleaning Checklist", {
				"property": self.property, "room_type": self.room_type or ("is", "not set"),
				"task_type": self.task_type, "disabled": 0, "name": ("!=", self.name)}):
			frappe.throw(_("There is already a {0} checklist for this room type. "
			               "Edit that one instead.").format(_(self.task_type)))


def steps(text: str | None) -> list[str]:
	"""The checklist's steps: one per line, trimmed, blanks and repeats dropped."""
	out: list[str] = []
	for line in (text or "").splitlines():
		line = line.strip()[:140]
		if line and line not in out:
			out.append(line)
	return out
