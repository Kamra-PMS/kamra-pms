import json

import frappe
from frappe import _
from frappe.model.document import Document


class AgentDecision(Document):
	def validate(self):
		# every decision states why and what it read (#555): an engine that
		# can't say either has nothing to recommend
		if not (self.reason or "").strip():
			frappe.throw(_("A decision needs a reason."))
		try:
			rows = json.loads(self.source_rows or "[]")
		except ValueError:
			rows = None
		if (
			not isinstance(rows, list)
			or not rows
			or not all(isinstance(r, dict) and r.get("doctype") and r.get("name") for r in rows)
		):
			frappe.throw(_("A decision needs its source rows: a list of {doctype, name}."))
