# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class PhoneExtension(Document):
	def validate(self):
		from kamra.pbx import LEVELS, VACANT
		self.extension = (self.extension or "").strip()
		if not self.extension.isdigit() or len(self.extension) > 10:
			frappe.throw(_("An extension is 1 to 10 digits."))
		if self.kind == "Room":
			if not self.room:
				frappe.throw(_("A room extension needs its room."))
			other = frappe.db.get_value("Phone Extension", {"property": self.property, "kind": "Room",
			                                                 "room": self.room, "name": ("!=", self.name)},
			                               "extension")
			if other:
				frappe.throw(_("That room already has extension {0}.").format(other))
			if not self.reservation:
				self.call_permission = VACANT
		else:
			self.room = None
			self.reservation = None
			self.guest_name = None
		if self.kind != "Department":
			self.set("members", [])
		for m in self.members or []:
			m.extension = str(m.extension or "").strip()
			if not m.extension.isdigit():
				frappe.throw(_("A department rings extensions: digits only."))
		if self.call_permission and self.call_permission not in LEVELS:
			frappe.throw(_("Call permission must be one of {0}.").format(", ".join(LEVELS)))
		if self.kind == "Staff" and not self.call_permission:
			self.call_permission = LEVELS[-1]

	def on_update(self):
		# a change made here reaches the phone system; the sync's own save does not queue another
		if self.flags.kamra_pbx_sync:
			return
		from kamra import pbx
		if frappe.db.exists(pbx.SYSTEM, {"property": self.property, "enabled": 1}):
			pbx.enqueue_extension(self.property, self.name)
