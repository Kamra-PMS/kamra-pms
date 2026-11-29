import frappe


def execute():
	if frappe.db.has_column("Channel Manager Connection", "inventory_scope") and frappe.db.exists(
			"Channel Manager Connection", {"inventory_scope": "Explicit Daily Rooms"}):
		frappe.throw("Switch Explicit Daily Rooms connections to Legacy Room Type before this update.")
	if frappe.db.has_column("Reservation", "channel_allocation_connection") and frappe.db.exists(
			"Reservation", {"channel_allocation_connection": ["is", "set"]}):
		frappe.throw("Resolve reservations that carry explicit channel allocation before this update.")
	if frappe.db.table_exists("Channel Daily Room Allocation"):
		frappe.db.sql("DELETE FROM `tabChannel Daily Room Allocation`")
	if frappe.db.exists("DocType", "Channel Daily Room Allocation"):
		frappe.delete_doc("DocType", "Channel Daily Room Allocation", force=1, ignore_permissions=True)
