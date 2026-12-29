"""Keep companion ID numbers and personal details out of the change history.

Frappe copies every saved value into tabVersion. Housekeeping and Revenue
Manager can open a booking's history even when they cannot open the guest
profile, so a full ID number, a signature or a date of birth written there
stays readable after checkout. The live row is masked at checkout; the
history has to be masked too.
"""

from __future__ import annotations

import json

import frappe

# Shown in the history as a change, never as the value itself.
REDACT = frozenset({
	"signature", "precheckin_signature", "precheckin_details",
	"date_of_birth", "address_line", "city", "postcode", "country",
	"id_file", "photo", "id_document",
})
MASK = frozenset({"id_number", "visa_number"})


def _mask(value):
	if not isinstance(value, str) or not value or value.startswith("•") or len(value) <= 4:
		return value
	return "•" * (len(value) - 4) + value[-4:]


def _clean_value(field, value):
	if field in MASK:
		return _mask(value) if isinstance(value, str) else value
	if field in REDACT and value not in (None, ""):
		return "[redacted]"
	return value


def _walk(node):
	"""Rewrite a Version.data tree. Child-table diffs are
	[field, old, new] or [table, row, [[field, old, new], ...]]."""
	if isinstance(node, list):
		if len(node) == 3 and isinstance(node[0], str) and not isinstance(node[1], (list, dict)):
			field = node[0]
			return [field, _clean_value(field, node[1]), _clean_value(field, node[2])]
		return [_walk(item) for item in node]
	if isinstance(node, dict):
		out = {}
		for key, value in node.items():
			if key in MASK or key in REDACT:
				out[key] = _clean_value(key, value)
			else:
				out[key] = _walk(value)
		return out
	return node


def scrub_version_data(raw: str | None) -> str | None:
	if not raw:
		return raw
	try:
		data = json.loads(raw)
	except (TypeError, ValueError):
		return raw
	cleaned = json.dumps(_walk(data), default=str)
	return cleaned if cleaned != raw else raw


def scrub_doc_versions(doctype: str, name: str) -> int:
	"""Rewrite every Version row of one document. Returns how many changed."""
	changed = 0
	for row in frappe.get_all("Version", filters={"ref_doctype": doctype, "docname": name},
	                          fields=["name", "data"]):
		cleaned = scrub_version_data(row.data)
		if cleaned != row.data:
			frappe.db.set_value("Version", row.name, "data", cleaned, update_modified=False)
			changed += 1
	return changed


def scrub_latest(doc, method=None):
	"""doc_events: the version Frappe just wrote for this save."""
	if frappe.flags.in_migrate or frappe.flags.in_install:
		return
	name = frappe.db.get_value(
		"Version", {"ref_doctype": doc.doctype, "docname": doc.name},
		"name", order_by="creation desc")
	if not name:
		return
	raw = frappe.db.get_value("Version", name, "data")
	cleaned = scrub_version_data(raw)
	if cleaned != raw:
		frappe.db.set_value("Version", name, "data", cleaned, update_modified=False)


def scrub_all_versions() -> int:
	changed = 0
	for doctype in ("Reservation", "Guest"):
		for name in frappe.get_all("Version", filters={"ref_doctype": doctype}, pluck="docname", distinct=True):
			changed += scrub_doc_versions(doctype, name)
	return changed
