# Copyright (c) 2026, Kamra and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class CashierTransaction(Document):
	"""Written only by kamra.cashier, which saves with ignore_permissions after
	its own checks (PIN, open till, who may approve a variance). An edit of the
	record itself would let a cashier approve their own shortage or change what
	the till expects."""

	def validate(self):
		self.guard_client_edit()

	def on_trash(self):
		self.guard_client_edit()

	def guard_client_edit(self):
		if not self.flags.ignore_permissions:
			frappe.throw(_("The till's records are written by the till, not by editing them."),
			             frappe.PermissionError)
