"""Pictures saved before the profile and the stays shared one: each profile gets
the newest ID picture among the guest's stays, unless its own is newer. Safe to
run again."""

import frappe

from kamra.id_carry import STAYED, newest_to_profile


def execute():
	for guest in frappe.get_all("Reservation", pluck="guest", distinct=True, filters={
			"id_document": ["is", "set"], "guest": ["is", "set"], "status": ["in", STAYED]}):
		newest_to_profile(guest)
