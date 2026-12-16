"""Merging a duplicate guest profile moves what hangs from it, then deletes it.
A record left behind blocks the delete; a file left behind is deleted with it."""

from __future__ import annotations

import base64
import io
from unittest.mock import patch

import frappe

from kamra import api, guest_documents, privacy
from kamra.tests.audit_fixtures import (
	PROP_A,
	PROP_B,
	AuditTestCase,
	ensure_user,
	make_guest,
	make_property,
)

ADMIN_A = "ut.guestmerge.admin@test.local"


def photo(colour: str = "white") -> str:
	from PIL import Image

	out = io.BytesIO()
	Image.new("RGB", (40, 30), colour).save(out, "PNG")
	return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def record(doctype: str, guest: str, **values) -> str:
	"""A bare row naming the guest: the merge only cares about that link."""
	row = frappe.new_doc(doctype)
	row.update({"name": f"UT-MERGE-{frappe.generate_hash(length=8)}", "guest": guest, **values})
	row.db_insert()
	return row.name


class GuestMergeTestCase(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		make_property(PROP_A, id_retention="Store")  # a hotel that keeps ID images
		self.dup = make_guest("UT Dup")
		self.keep = make_guest("UT Keep")

	def consent(self, guest, value):
		privacy.set_marketing_consent(guest, value, "Desk", PROP_A)

	def get(self, guest, field):
		return frappe.db.get_value("Guest", guest, field)

	def test_a_duplicate_with_activity_log_entries_can_be_merged(self):
		self.consent(self.dup, 1)
		entry = frappe.db.get_value("Agent Action Log",
		                            {"reference_doctype": "Guest", "reference_name": self.dup})

		api.merge_guests(self.dup, self.keep)

		self.assertFalse(frappe.db.exists("Guest", self.dup))
		self.assertEqual(frappe.db.get_value("Agent Action Log", entry, "reference_name"), self.keep)

	def test_log_entries_move_even_when_frappes_link_map_is_out_of_date(self):
		# older v16 releases keep the dynamic-link map for the whole process,
		# so one built before the guest had a log entry does not list it
		self.consent(self.dup, 1)
		with patch.object(frappe, "in_test", False):  # tests rebuild it every time
			frappe.local.dynamic_link_map = {}
			api.merge_guests(self.dup, self.keep)

		self.assertFalse(frappe.db.exists(
			"Agent Action Log", {"reference_doctype": "Guest", "reference_name": self.dup}))

	def test_a_profile_that_was_merged_into_can_be_merged_again(self):
		third = make_guest("UT Third")
		api.merge_guests(self.dup, self.keep)  # the merge logs itself against keep

		api.merge_guests(self.keep, third)

		self.assertFalse(frappe.db.exists("Guest", self.keep))

	def test_every_record_naming_the_duplicate_follows_the_survivor(self):
		made = {dt: record(dt, self.dup) for dt in (
			"Guest Review", "Itinerary", "OTA Message", "Guest Outreach",
			"POS Order", "Recreation Visit", "Exchange Transaction")}

		out = api.merge_guests(self.dup, self.keep)

		for doctype, name in made.items():
			self.assertEqual(frappe.db.get_value(doctype, name, "guest"), self.keep, doctype)
			self.assertEqual(out["moved"].get(doctype), 1, doctype)

	def test_the_duplicates_id_scan_and_photo_are_kept(self):
		guest_documents.save_guest_file(self.dup, "id", photo())
		guest_documents.save_guest_file(self.dup, "photo", photo("black"))

		api.merge_guests(self.dup, self.keep)

		for kind in ("id", "photo"):
			self.assertTrue(guest_documents.guest_file(self.keep, kind)["is_image"], kind)

	def test_the_survivors_own_id_scan_stays_and_the_other_is_not_deleted(self):
		guest_documents.save_guest_file(self.keep, "id", photo())
		own = self.get(self.keep, "id_file")
		guest_documents.save_guest_file(self.dup, "id", photo("black"))

		api.merge_guests(self.dup, self.keep)

		self.assertEqual(self.get(self.keep, "id_file"), own)
		self.assertEqual(frappe.db.count(
			"File", {"attached_to_doctype": "Guest", "attached_to_name": self.keep}), 2)

	def test_a_later_marketing_opt_out_on_the_duplicate_is_honoured(self):
		self.consent(self.keep, 1)
		self.consent(self.dup, 1)
		self.consent(self.dup, 0)

		api.merge_guests(self.dup, self.keep)

		self.assertEqual(self.get(self.keep, "marketing_consent"), 0)

	def test_an_older_opt_out_does_not_undo_a_newer_consent(self):
		self.consent(self.dup, 1)
		self.consent(self.dup, 0)
		self.consent(self.keep, 1)

		api.merge_guests(self.dup, self.keep)

		self.assertEqual(self.get(self.keep, "marketing_consent"), 1)

	def test_a_property_limited_admin_cannot_move_another_propertys_records(self):
		make_property(PROP_B)
		ticket = record("Service Ticket", self.dup, property=PROP_B)
		ensure_user(ADMIN_A, ["Hotel Admin"])
		frappe.get_doc({"doctype": "User Permission", "user": ADMIN_A, "allow": "Property",
		                "for_value": PROP_A}).insert(ignore_permissions=True)
		frappe.clear_cache(user=ADMIN_A)
		frappe.set_user(ADMIN_A)  # nosemgrep: frappe-setuser -- the user under test

		with self.assertRaises(frappe.PermissionError):
			api.merge_guests(self.dup, self.keep)

		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- fixture check
		self.assertEqual(frappe.db.get_value("Service Ticket", ticket, "guest"), self.dup)
