"""What a role reads of a booking through Frappe's own API (/api/resource, the
form, a file's address) is no more than its Kamra screens show: housekeeping
reads no booking, and the guest's ID scan and self check-in link are only for
who handles bookings."""

from __future__ import annotations

import base64
import io
import json
import zipfile
from unittest.mock import patch

import frappe
from frappe import client
from frappe.core.doctype.file.utils import find_file_by_url
from frappe.desk.form import load
from PIL import Image

from kamra import api, authz
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	ensure_user,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

HOUSEKEEPING = ("Housekeeping", "Housekeeping Supervisor")
READERS = ("Night Auditor", "Revenue Manager", "Finance")
HANDLERS = ("Front Desk", "Kamra Agent")
SECRET = ("precheckin_token", "precheckin_signature", "key_cards", "id_document")


class BookingPrivateDataTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		make_property(PROP_A)
		rt = make_room_type(PROP_A)
		self.res = make_reservation(PROP_A, rt, TODAY, d(1), room=make_room(PROP_A, rt, "UTP1"))
		frappe.db.set_value("Reservation", self.res.name, {
			"precheckin_signature": "ut-signature", "key_cards": "ut-card", "precheckin_status": "Submitted"})
		img = io.BytesIO()
		Image.new("RGB", (40, 30), "white").save(img, "PNG")
		api.upload_id_document(self.res.name, "data:image/png;base64," + base64.b64encode(img.getvalue()).decode())
		self.file = frappe.get_doc("File", {"attached_to_doctype": "Reservation", "attached_to_name": self.res.name})
		self.addCleanup(self.file.delete_file_from_filesystem)

	def as_(self, role):
		user = ensure_user(f"ut-private-{frappe.scrub(role)}@example.com", [role])
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- test acts as this role

	def test_housekeeping_reads_no_booking(self):
		for role in HOUSEKEEPING:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
			self.as_(role)
			with self.subTest(role):
				self.assertEqual(client.get_list("Reservation"), [])
				for read in (lambda: client.get("Reservation", self.res.name),
				             lambda: api.linked_records("Reservation", self.res.name)):
					self.assertRaises(frappe.PermissionError, read)
				self.assertIn("tasks", api.hk_queue(PROP_A))

	def test_only_who_handles_bookings_gets_the_scan(self):
		for role in (*HOUSEKEEPING, *READERS, *HANDLERS):
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
			self.as_(role)
			with self.subTest(role):
				sees = role in HANDLERS
				self.assertEqual(bool(find_file_by_url(self.file.file_url)), sees)
				authz.zip_files(json.dumps([self.file.name]))
				zipped = zipfile.ZipFile(io.BytesIO(frappe.response.pop("filecontent")))
				self.assertEqual(len(zipped.namelist()), int(sees))
				if not sees:
					self.assertRaises(frappe.PermissionError, frappe.get_doc({
						"doctype": "File", "file_name": "x.jpg", "is_private": 1,
						"file_url": self.file.file_url}).insert)

	def test_only_who_handles_bookings_gets_the_check_in_link(self):
		old = frappe.db.get_value("Reservation", self.res.name, "precheckin_token")
		self.as_("Front Desk")
		with patch.object(frappe, "in_test", False):  # Frappe keeps no history in tests
			api.change_booking_guest(self.res.name, guest_name="UT Other Guest", phone="919800000471")
		now = frappe.db.get_value("Reservation", self.res.name, SECRET[:2], as_dict=True)
		self.assertNotIn(now.precheckin_token, (None, "", old))
		self.assertFalse(now.precheckin_signature)
		for role in (*READERS, *HANDLERS):
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
			self.as_(role)
			with self.subTest(role):
				sees = role in HANDLERS
				link = now.precheckin_token if sees else None
				self.assertEqual(client.get("Reservation", self.res.name).get("precheckin_token"), link)
				rows = api.front_desk_snapshot(PROP_A, TODAY)["arrivals"]
				self.assertEqual([r["precheckin_token"] for r in rows if r["name"] == self.res.name], [link])
				if role != "Night Auditor":  # it doesn't open the booking's panel
					self.assertEqual(api.reservation_detail(self.res.name)["precheckin_token"], link)
				frappe.response.pop("docinfo", None)
				load.getdoc("Reservation", self.res.name)
				history = json.dumps(frappe.response["docinfo"]["versions"], default=str)
				self.assertIn("UT Other Guest", history)
				self.assertNotIn(now.precheckin_token, history)

	def test_patch_takes_bookings_from_housekeeping_in_custom_perms(self):
		from kamra.patches.v48.housekeeping_custom_perms_without_bookings import execute
		for role in ("Housekeeping", "Finance"):
			frappe.get_doc({"doctype": "Custom DocPerm", "parent": "Reservation", "parenttype": "DocType",
			                "parentfield": "permissions", "role": role, "permlevel": 0, "read": 1,
			                "follow_instructions": 1}).insert(ignore_permissions=True)
		self.addCleanup(frappe.clear_cache, doctype="Reservation")
		execute()
		rows = {r.role: r for r in frappe.get_all("Custom DocPerm", filters={"parent": "Reservation"},
		                                          fields=["role", "read", "select", "follow_instructions"])}
		self.assertEqual((rows["Housekeeping"].read, rows["Housekeeping"].select), (0, 1))
		self.assertTrue(rows["Housekeeping"].follow_instructions)
		self.assertTrue(rows["Finance"].read)
