"""What a role reads of a booking through Frappe's own API (/api/resource, the
form, a file's address) is no more than its Kamra screens show: housekeeping
reads bookings to prepare rooms only where the property allows it (on by
default), and the guest's ID scan and self check-in link are only for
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

from kamra import api, authz, settings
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
		doc = frappe.get_doc("Reservation", self.res.name)
		doc.append("occupants", {
			"full_name": "UT Companion", "id_number": "COMPANION99",
			"date_of_birth": "1991-02-03", "signature": "ut-companion-sign",
		})
		with patch.object(frappe, "in_test", False):  # Frappe keeps no history in tests
			doc.save()
		img = io.BytesIO()
		Image.new("RGB", (40, 30), "white").save(img, "PNG")
		api.upload_id_document(self.res.name, "data:image/png;base64," + base64.b64encode(img.getvalue()).decode())
		self.file = frappe.get_doc("File", {"attached_to_doctype": "Reservation", "attached_to_name": self.res.name})
		self.addCleanup(self.file.delete_file_from_filesystem)

	def as_(self, role):
		user = ensure_user(f"ut-private-{frappe.scrub(role)}@example.com", [role])
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- test acts as this role

	def hk_sees_bookings(self, on: int):
		settings.write_kv(PROP_A, "hk_sees_bookings", on)
		settings.clear_cache(PROP_A)
		self.addCleanup(settings.clear_cache, PROP_A)
		self.addCleanup(frappe.db.delete, "Property Setting", {"property": PROP_A, "setting_key": "hk_sees_bookings"})

	def test_housekeeping_reads_bookings_for_room_prep_but_not_their_secrets(self):
		# on by default; the Recreation screen lists in-house guests this way
		frappe.db.set_value("Reservation", self.res.name, "status", "Checked In")
		for role in HOUSEKEEPING:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
			self.as_(role)
			with self.subTest(role):
				guests = client.get_list("Reservation", fields=["name", "guest_name"], filters=[
					["property", "=", PROP_A], ["status", "=", "Checked In"]], limit_page_length=100)
				self.assertIn(self.res.name, [r["name"] for r in guests])
				doc = client.get("Reservation", self.res.name)
				self.assertEqual(doc["name"], self.res.name)
				self.assertEqual({f: doc.get(f) for f in SECRET}, dict.fromkeys(SECRET))
				self.assertTrue(doc.get("occupants"))
				for row in doc.get("occupants") or []:
					self.assertFalse(row.get("id_number"))
					self.assertFalse(row.get("date_of_birth"))
					self.assertFalse(row.get("signature"))
				frappe.response.pop("docinfo", None)
				load.getdoc("Reservation", self.res.name)
				history = json.dumps(frappe.response["docinfo"].get("versions") or [], default=str)
				self.assertNotIn("COMPANION99", history)
				self.assertNotIn("ut-companion-sign", history)
				self.assertFalse(find_file_by_url(self.file.file_url))
				self.assertRaises(frappe.PermissionError, api.linked_records, "Reservation", self.res.name)
		for role in ("Revenue Manager", "Finance"):
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
			self.as_(role)
			with self.subTest(role):
				doc = client.get("Reservation", self.res.name)
				self.assertTrue(doc.get("occupants"))
				self.assertFalse(doc["occupants"][0].get("id_number"))

	def test_housekeeping_reads_no_booking_when_the_property_says_so(self):
		self.hk_sees_bookings(0)
		for role in HOUSEKEEPING:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
			self.as_(role)
			with self.subTest(role):
				self.assertEqual(client.get_list("Reservation", filters={"property": PROP_A}), [])
				self.assertRaises(frappe.PermissionError, client.get, "Reservation", self.res.name)
				self.assertIn("tasks", api.hk_queue(PROP_A))
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		self.as_("Front Desk")  # the setting is housekeeping's alone
		desk = client.get("Reservation", self.res.name)
		self.assertEqual(desk["name"], self.res.name)
		self.assertEqual(desk["occupants"][0]["id_number"], "COMPANION99")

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
		frappe.db.set_value("Reservation", self.res.name, {
			"precheckin_details": '{"id_number":"HIST999","date_of_birth":"1985-04-02"}',
			"booked_by_email": "first.guest@example.invalid"})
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
				# Night Auditor checks guests in, so the booking's level 1 fields are theirs
				reads = now.precheckin_token if sees or role == "Night Auditor" else None
				self.assertEqual(client.get("Reservation", self.res.name).get("precheckin_token"), reads)
				rows = api.front_desk_snapshot(PROP_A, TODAY)["arrivals"]
				self.assertEqual([r["precheckin_token"] for r in rows if r["name"] == self.res.name], [link])
				if role != "Night Auditor":  # it doesn't open the booking's panel
					detail = api.reservation_detail(self.res.name)
					self.assertEqual(detail["precheckin_token"], link)
					self.assertEqual([o["date_of_birth"] for o in detail["occupants"]],
					                 ["1991-02-03" if sees else None])
				frappe.response.pop("docinfo", None)
				load.getdoc("Reservation", self.res.name)
				history = json.dumps(frappe.response["docinfo"]["versions"], default=str)
				self.assertIn("UT Other Guest", history)
				self.assertNotIn(now.precheckin_token, history)
				self.assertNotIn("HIST999", history)
				self.assertNotIn("first.guest@example.invalid", history)

	def test_patch_brings_custom_perms_in_line(self):
		from kamra.patches.v48.housekeeping_custom_perms_without_bookings import execute
		for role in ("Housekeeping", "Finance"):
			frappe.get_doc({"doctype": "Custom DocPerm", "parent": "Reservation", "parenttype": "DocType",
			                "parentfield": "permissions", "role": role, "permlevel": 0, "read": 1,
			                "write": 1, "print": 1, "follow_instructions": 1}).insert(ignore_permissions=True)
		self.addCleanup(frappe.clear_cache, doctype="Reservation")
		execute()
		execute()  # twice is harmless
		rows = frappe.get_all("Custom DocPerm", filters={"parent": "Reservation"},
		                      fields=["role", "permlevel", "read", "write", "print", "select", "follow_instructions"])
		level0 = {r.role: r for r in rows if not r.permlevel}
		hk = level0["Housekeeping"]
		self.assertEqual((hk.read, hk.select, hk.write, hk.print), (1, 1, 0, 0))
		self.assertTrue(hk.follow_instructions)
		self.assertTrue(level0["Finance"].write)
		self.assertEqual(sorted(r.role for r in rows if r.permlevel == 1),
		                 ["Front Desk", "Hotel Admin", "Kamra Agent", "System Manager"])
		from kamra.patches.v50.night_auditor_booking_secrets import execute as grant_auditor
		grant_auditor()
		rows = frappe.get_all("Custom DocPerm", filters={"parent": "Reservation", "permlevel": 1}, pluck="role")
		self.assertIn("Night Auditor", rows)
