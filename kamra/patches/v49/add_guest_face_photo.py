"""Add the property's guest face-photo setting to existing sites.

The field lives on Property (Settings > Privacy & data > Guest face photo
at check-in). Existing rows default to "Country default", so old sites keep
the country pack's behaviour without a data backfill.
"""

import frappe


def execute():
	frappe.reload_doc("kamra", "doctype", "property", force=True)
	# explicit backfill for rows created before the field had its default
	frappe.db.sql("""update `tabProperty` set guest_face_photo = 'Country default'
		where ifnull(guest_face_photo, '') = ''""")
