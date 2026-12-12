"""Recreation bookings (#877) move to Pending / Confirmed / Checked In /
Completed / Cancelled / No Show. A Booked booking is Confirmed; an Arrived
one is Checked In while its visit is open and Completed once it closed.
Safe to run twice: only the old values are touched."""

import frappe


def execute():
	frappe.db.sql("""UPDATE `tabRecreation Booking` SET status = 'Confirmed'
		WHERE status = 'Booked'""")
	frappe.db.sql("""UPDATE `tabRecreation Booking` b
		LEFT JOIN `tabRecreation Visit` v ON v.name = b.visit
		SET b.status = IF(v.status = 'Out', 'Completed', 'Checked In')
		WHERE b.status = 'Arrived'""")
