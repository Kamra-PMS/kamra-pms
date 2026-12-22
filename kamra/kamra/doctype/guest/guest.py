# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate


GUEST_NAME_SYNC_DOCTYPES = (
	"Reservation",
	"Folio",
	"Service Ticket",
	"Itinerary",
	"Guest Review",
)


def sync_guest_name(guest_id: str, full_name: str) -> dict[str, int]:
	"""Propagate an updated guest full_name to linked records that cache guest_name.

	Updates are performed with update_modified=False so historic timestamps remain
	intact. Laundry Order links via reservation rather than guest, so it is synced
	through the guest's reservations.
	"""
	clean_name = " ".join((full_name or "").split())
	if not guest_id or not clean_name:
		return {}

	synced: dict[str, int] = {}
	try:
		for doctype in GUEST_NAME_SYNC_DOCTYPES:
			if not frappe.db.exists("DocType", doctype):
				continue
			meta = frappe.get_meta(doctype)
			if not (meta.has_field("guest") and meta.has_field("guest_name")):
				continue
			rows = frappe.get_all(
				doctype,
				filters={"guest": guest_id, "guest_name": ["!=", clean_name]},
				pluck="name",
			)
			for row in rows:
				frappe.db.set_value(doctype, row, "guest_name", clean_name, update_modified=False)
			if rows:
				synced[doctype] = len(rows)

		if frappe.db.exists("DocType", "Laundry Order"):
			meta = frappe.get_meta("Laundry Order")
			if meta.has_field("reservation") and meta.has_field("guest_name"):
				reservations = frappe.get_all(
					"Reservation", filters={"guest": guest_id}, pluck="name"
				)
				if reservations:
					rows = frappe.get_all(
						"Laundry Order",
						filters={
							"reservation": ["in", reservations],
							"guest_name": ["!=", clean_name],
						},
						pluck="name",
					)
					for row in rows:
						frappe.db.set_value(
							"Laundry Order", row, "guest_name", clean_name, update_modified=False
						)
					if rows:
						synced["Laundry Order"] = len(rows)
	except Exception:
		frappe.log_error(
			title="Kamra: sync_guest_name failed",
			message=f"guest={guest_id!r}, full_name={clean_name!r}",
		)
		raise

	return synced


class Guest(Document):
	def before_save(self):
		parts = [self.first_name or "", self.last_name or ""]
		self.full_name = " ".join(p.strip() for p in parts if p.strip())

	def validate(self):
		from kamra import tax_exempt
		tax_exempt.guard(self)
		# consent changes only through kamra.privacy.set_marketing_consent,
		# which records the source and logs the change
		if self.has_value_changed("marketing_consent") \
				and (self.marketing_consent or not self.is_new()):
			frappe.throw(_("Marketing consent is changed from the guest profile, "
			               "the booking page or a STOP / START reply."))
		# a document cannot expire before it was issued; a typo here would
		# otherwise show every check-in a false "expired" warning
		if self.id_issue_date and self.id_expiry_date \
				and getdate(self.id_expiry_date) < getdate(self.id_issue_date):
			frappe.throw(_("The ID cannot expire before the day it was issued."))

	def on_update(self):
		if getattr(self.flags, "skip_guest_name_sync", False):
			return
		if self.full_name and self.has_value_changed("full_name"):
			sync_guest_name(self.name, self.full_name)
