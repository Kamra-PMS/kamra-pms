"""Backfill only the derived indexed Beds24 target identity after schema sync.

No credentials, physical stock, connection flags, provider requests or document
events are read or changed. Repeating this patch is a no-op.
"""
import frappe


def execute():
	from kamra.beds24_tenant import allocation_target_key
	for row in frappe.get_all("Channel Manager Connection",
		fields=["name", "provider", "external_property_id", "beds24_target_key"]):
		key = allocation_target_key(row.external_property_id) if row.provider == "Beds24" else None
		if (row.get("beds24_target_key") or None) != key:
			frappe.db.set_value("Channel Manager Connection", row.name,
				"beds24_target_key", key, update_modified=False)
