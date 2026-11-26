"""Immutable DEV staging records; never operational property/booking imports."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date

import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime

from kamra.beds24_tenant import assert_connection_scope

_IMMUTABLE = ("company", "property", "connection", "external_property_id", "preview_digest",
              "window_start", "window_end", "snapshot_json", "import_status", "imported_by", "imported_at")


class Beds24DEVSnapshot(Document):
	def validate(self):
		if not self.is_new():
			old = self.get_doc_before_save()
			if old is None:
				old = frappe.db.get_value(self.doctype, self.name, list(_IMMUTABLE), as_dict=True)
			if not old or any(str(self.get(field) or "") != str(old.get(field) or "") for field in _IMMUTABLE):
				frappe.throw("Beds24 DEV snapshots are immutable.", frappe.PermissionError)
			return
		conn = frappe.db.get_value("Channel Manager Connection", self.connection,
		                           ["name", "company", "property", "provider", "external_property_id"], as_dict=True)
		if not conn:
			frappe.throw("The saved Beds24 connection was not found.", frappe.DoesNotExistError)
		assert_connection_scope(conn)
		from kamra.beds24_import import require_dev_scope, validate_snapshot_payload
		require_dev_scope(conn, write=True)
		if (self.company != conn.company or self.property != conn.property
				or str(self.external_property_id) != str(conn.external_property_id)):
			frappe.throw("Snapshot Company/Property/Beds24 identity does not match its connection.", frappe.PermissionError)
		if (not isinstance(self.preview_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", self.preview_digest)
				or not isinstance(self.snapshot_json, str) or len(self.snapshot_json.encode()) > 2_000_000
				or hashlib.sha256(self.snapshot_json.encode()).hexdigest() != self.preview_digest):
			frappe.throw("The staged snapshot digest or size is invalid.")
		try:
			payload = json.loads(self.snapshot_json)
			start, end = date.fromisoformat(str(self.window_start)), date.fromisoformat(str(self.window_end))
		except (ValueError, TypeError):
			frappe.throw("The staged snapshot JSON or date window is invalid.")
		if (not isinstance(payload, dict) or set(payload) != {"version", "scope", "window", "datasets", "operational_import", "limitations"}
				or payload.get("version") != 1 or payload.get("operational_import") is not False
				or end < start or (end - start).days > 6):
			frappe.throw("Only a bounded, non-operational version 1 DEV snapshot may be staged.")
		scope = {"connection": self.connection, "company": self.company, "property": self.property,
		         "external_property_id": str(self.external_property_id)}
		if payload.get("scope") != scope or not isinstance(payload.get("window"), dict) \
				or payload["window"].get("start") != str(start) or payload["window"].get("end") != str(end):
			frappe.throw("The staged snapshot scope/window does not match the saved record.", frappe.PermissionError)
		# Reuse the importer's DTO allowlist so a direct server-side insert
		# cannot persist an arbitrary vendor response or credential payload.
		try:
			validate_snapshot_payload(payload)
		except ValueError:
			frappe.throw("The staged snapshot contains unsupported or unsafe fields.")
		canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
		if self.snapshot_json != canonical:
			frappe.throw("Stage only canonical allowlisted snapshot JSON.")
		self.import_status = "Staged"
		self.imported_by = frappe.session.user
		self.imported_at = now_datetime()

	def on_trash(self):
		frappe.throw("Beds24 DEV snapshots are immutable and cannot be deleted.", frappe.PermissionError)
