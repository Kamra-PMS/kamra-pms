# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from kamra.booking_sources import RESERVED, booked, native_source, site_key
from kamra.channel_manager import OTA_CHANNELS


class BookingSource(Document):
	"""One place a booking can come from, as the desk picks it in "Booked via".

	Bookings hold the name (an OTA's in `channel`, a direct one's in
	`direct_source`), so a rename here renames it on them, and a source that
	has bookings is hidden, not deleted."""

	def validate(self):
		self.source_name = " ".join((self.source_name or "").split())
		key = site_key(self.source_name)
		if not self.source_name:
			frappe.throw(_("Give the booking source a name."))
		if key in RESERVED:
			frappe.throw(_("{0} is a name Kamra already uses. Pick another one.").format(self.source_name))
		for other in frappe.get_all("Booking Source", filters={"name": ("!=", self.name or "")},
		                            pluck="source_name"):
			if site_key(other) == key:
				frappe.throw(_("{0} is already in the list.").format(other))
		if self.source_type != "OTA":
			self.commission_pct = 0
			self.ar_account = None
		if not 0 <= flt(self.commission_pct) <= 100:
			frappe.throw(_("Commission must be between 0 and 100%."))
		if self.payment_request != "Ask for a share":
			self.payment_request_pct = 0
		elif not 0 < flt(self.payment_request_pct) <= 100:
			frappe.throw(_("Type the share of the stay to ask for, from 1 to 100%."))
		before = self.get_doc_before_save()
		if self.ar_account and self.ar_account != (before.ar_account if before else None):
			self._check_account()
		if not before:
			return
		# channel managers send these names, so bookings would come back under the old one
		if before.source_name in OTA_CHANNELS and (
				before.source_name != self.source_name or self.source_type != "OTA"):
			frappe.throw(_("{0} is built in, so its name and type can't be changed. "
			               "You can hide it instead.").format(before.source_name))
		if before.source_type != self.source_type and booked(before):
			frappe.throw(_("{0} already has bookings, so its type can't be changed.").format(before.source_name))

	def _check_account(self):
		"""Only an account the check-in can bill a room to."""
		a = frappe.db.get_value("Corporate Account", self.ar_account, ["credit_allowed", "disabled"], as_dict=True)
		if a and a.disabled:
			frappe.throw(_("The account {0} is switched off. Pick another one.").format(self.ar_account))
		if a and not a.credit_allowed:
			frappe.throw(_("The account {0} is not on credit. Tick \"Credit allowed\" on it first.")
			             .format(self.ar_account))

	def on_update(self):
		before = self.get_doc_before_save()
		if before and before.source_name != self.source_name:
			self._rename_on_bookings(before.source_name)
		if self.source_type == "OTA" and not self.flags.from_travel_agent:
			# the same site kept as a travel agent shows the same commission
			frappe.db.set_value("Travel Agent", {"agent_name": self.source_name, "agent_type": "OTA",
			                                     "disabled": 0},
			                    "commission_pct", flt(self.commission_pct))

	def _rename_on_bookings(self, old: str):
		if self.source_type == "OTA":
			frappe.db.sql("update `tabReservation` set channel=%s where source='OTA' and channel=%s",
			              (self.source_name, old))
			if frappe.db.get_value("Travel Agent", old, "agent_type") == "OTA" \
					and not frappe.db.exists("Travel Agent", self.source_name):
				frappe.rename_doc("Travel Agent", old, self.source_name, force=True, show_alert=False)
			return
		frappe.db.sql(
			"""update `tabReservation` set direct_source=%s,
			   source=if(source in ('Manual', 'Phone', 'Website'), %s, source)
			   where direct_source=%s""",
			(self.source_name, native_source(self.source_name), old))

	def on_trash(self):
		if self.source_name in OTA_CHANNELS:
			frappe.throw(_("{0} is built in. Hide it instead.").format(self.source_name))
		if booked(self):
			frappe.throw(_("{0} already has bookings. Hide it instead, so they keep their source.")
			             .format(self.source_name))
