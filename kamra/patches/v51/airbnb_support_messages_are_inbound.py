"""Airbnb Support notices were stored as the hotel's own outbound messages.
Channex now sends them as sender "agent". Safe to run twice."""

import frappe


def execute():
	if not frappe.db.table_exists("OTA Message"):
		return
	frappe.db.sql("""
		update `tabOTA Message`
		set direction = 'Inbound', status = 'Received'
		where sender = 'agent' and direction = 'Outbound'
		  and ifnull(status, '') != 'Failed'
	""")
