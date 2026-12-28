"""Deleting a picture taken at check-in: the file goes, the rest stays."""

from __future__ import annotations

import base64
import io

import frappe

from kamra import api, checkin
from kamra.guest_documents import guest_documents, remove_guest_file, save_guest_file
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	make_property,
	make_reservation,
	make_room_type,
)


def _picture(shade: int) -> str:
	from PIL import Image

	out = io.BytesIO()
	Image.new("RGB", (40, 30), (shade, 90, 90)).save(out, format="JPEG")
	return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


class DeletePicturesTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.guest_documents")
		make_property(PROP_A, business_date=TODAY)
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)
		self.res = make_reservation(PROP_A, self.rt, TODAY, d(2))

	def files(self):
		return frappe.db.count("File", {"attached_to_doctype": "Reservation",
		                                "attached_to_name": self.res.name})

	def logged(self, action, name=None):
		return frappe.db.count("Agent Action Log", {
			"action_type": action, "reference_name": name or self.res.name})

	def guest_ids(self):
		return checkin.checkin_flow(self.res.name)

	def test_the_stay_id_picture_goes_and_is_logged_once(self):
		api.upload_id_document(self.res.name, _picture(10))
		self.assertEqual(self.guest_ids()["guest"]["id_picture"], "stay")
		api.remove_id_document(self.res.name)
		api.remove_id_document(self.res.name)  # pressed twice: nothing more to do
		self.assertEqual(self.files(), 0)
		row = frappe.db.get_value("Reservation", self.res.name, [
			"id_document", "id_document_on", "id_document_source", "id_document_discarded"], as_dict=True)
		self.assertFalse(any(row.values()), row)
		self.assertIsNone(self.guest_ids()["guest"]["id_picture"])
		self.assertEqual(self.logged("id_document_delete"), 1)
		api.upload_id_document(self.res.name, _picture(20))  # and a new one can be taken
		self.assertEqual(self.files(), 1)

	def test_an_occupants_pictures_go_one_at_a_time_and_the_typed_id_stays(self):
		row = api.update_occupants(self.res.name, [{
			"full_name": "UT Extra", "age": 30, "id_type": "Passport", "id_number": "X1234567"}])["rows"][0]["row"]
		api.upload_occupant_id(self.res.name, row, _picture(30))
		api.upload_occupant_id(self.res.name, row, _picture(40), kind="photo")
		shown = api.occupant_picture(self.res.name, row, "photo")["data"]
		self.assertTrue(shown.startswith("data:image/jpeg;base64,"))

		api.remove_occupant_picture(self.res.name, row, "id")
		occ = self.guest_ids()["ids"]["occupants"][0]
		self.assertEqual((occ["has_id_picture"], occ["has_photo"], occ["has_id"]), (False, True, True))
		self.assertEqual(self.files(), 1)
		with self.assertRaises(frappe.ValidationError):
			api.occupant_picture(self.res.name, row, "id")
		api.remove_occupant_picture(self.res.name, row, "photo")
		self.assertEqual(self.files(), 0)
		self.assertEqual((self.logged("occupant_id_delete"), self.logged("occupant_photo_delete")), (1, 1))

	def test_a_retaken_occupant_id_leaves_no_old_scan(self):
		row = api.update_occupants(self.res.name, [{"full_name": "UT Extra", "age": 30}])["rows"][0]["row"]
		api.upload_occupant_id(self.res.name, row, _picture(50))
		api.upload_occupant_id(self.res.name, row, _picture(60))
		self.assertEqual(self.files(), 1)
		api.occupant_picture(self.res.name, row, "id")
		api.upload_occupant_id(self.res.name, row, _picture(60))  # the very same picture again
		self.assertEqual(self.files(), 1)
		api.occupant_picture(self.res.name, row, "id")

	def test_the_same_picture_elsewhere_survives(self):
		row = api.update_occupants(self.res.name, [{"full_name": "UT Extra", "age": 30}])["rows"][0]["row"]
		api.upload_id_document(self.res.name, _picture(70))
		api.upload_occupant_id(self.res.name, row, _picture(70))
		api.remove_occupant_picture(self.res.name, row, "id")
		self.assertTrue(api.id_document_image(self.res.name)["data"])

	def test_another_bookings_row_is_refused(self):
		other = make_reservation(PROP_A, self.rt, TODAY, d(2))
		row = api.update_occupants(other.name, [{"full_name": "UT Extra", "age": 30}])["rows"][0]["row"]
		api.upload_occupant_id(other.name, row, _picture(80))
		for call in (api.occupant_picture, api.remove_occupant_picture):
			with self.assertRaises(frappe.ValidationError):
				call(self.res.name, row, "id")
		self.assertTrue(api.occupant_picture(other.name, row, "id")["data"])

	def as_role(self, role):
		email = f"ut.pictures.{frappe.scrub(role)}@test.local"
		frappe.get_doc({"doctype": "User", "email": email, "first_name": "UT", "user_type": "System User",
		                "send_welcome_email": 0, "roles": [{"role": role}]}).insert(ignore_permissions=True)
		return self.set_user(email)

	def test_the_desk_deletes_photos_but_only_a_hotel_admin_deletes_ids(self):
		row = api.update_occupants(self.res.name, [{"full_name": "UT Extra", "age": 30}])["rows"][0]["row"]
		guest = self.res.guest
		frappe.db.set_value("Property", PROP_A, "id_retention", "Store")
		api.upload_id_document(self.res.name, _picture(15))
		api.upload_occupant_id(self.res.name, row, _picture(25))
		api.upload_occupant_id(self.res.name, row, _picture(35), kind="photo")
		save_guest_file(guest, "id", _picture(45))
		save_guest_file(guest, "photo", _picture(55))
		ids = ((api.remove_id_document, (self.res.name,)),
		       (api.remove_occupant_picture, (self.res.name, row, "id")),
		       (remove_guest_file, (guest, "id")))
		with self.as_role("Front Desk"):
			for call, args in ids:
				with self.assertRaises(frappe.PermissionError):
					call(*args)
			self.assertEqual(self.files(), 3)
			api.remove_occupant_picture(self.res.name, row, "photo")
			remove_guest_file(guest, "photo")
			api.upload_id_document(self.res.name, _picture(65))  # a better one still replaces it
			self.assertEqual(self.files(), 2)
		with self.as_role("Hotel Admin"):
			for call, args in ids:
				call(*args)
		self.assertEqual(self.files(), 0)
		self.assertFalse(frappe.db.get_value("Guest", guest, "id_file"))

	def test_the_profile_photo_goes_and_is_logged(self):
		guest = self.res.guest
		save_guest_file(guest, "photo", _picture(90))
		remove_guest_file(guest, "photo")
		remove_guest_file(guest, "photo")
		self.assertFalse(guest_documents(guest)["photo"])
		self.assertEqual(self.logged("guest_photo_delete", guest), 1)
