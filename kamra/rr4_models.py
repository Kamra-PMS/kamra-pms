"""Protected storage for the manual RR4 register.

Only the scoped service layer may read or change these records. Metadata grants
capabilities; hooks deny raw Desk/REST reads and the write guard also covers
Administrator and other permission-bypassing document callers.
"""

from __future__ import annotations

from contextlib import contextmanager

import frappe
from frappe import _
from frappe.model.document import Document


def no_public_query(user=None, doctype=None):
	"""RR4 personal data is served only by the scoped, minimized service API."""
	return "1=0"


def no_public_access(doc, ptype=None, user=None, debug=False):
	# Custom capability checks have no document, so they still use DocPerms.
	# Record-based Desk/REST/file access cannot bypass the service's masks.
	return False


@contextmanager
def internal_write():
	"""Permit one trusted RR4 write, preserving an enclosing caller's flag."""
	previous = getattr(frappe.local, "rr4_write", False)
	frappe.local.rr4_write = True
	try:
		yield
	finally:
		frappe.local.rr4_write = previous


def require_internal_write():
	"""Refuse raw REST/Desk writes, including permission-bypassing saves."""
	if getattr(frappe.local, "rr4_write", False) is not True:
		frappe.throw(_("Use the RR4 register actions to change this record."),
		             frappe.PermissionError)


class RR4ProtectedDocument(Document):
	"""Base controller for storage written only by the RR4 service layer."""

	def before_insert(self):
		require_internal_write()

	def validate(self):
		require_internal_write()

	def before_save(self):
		require_internal_write()

	def on_trash(self):
		require_internal_write()
