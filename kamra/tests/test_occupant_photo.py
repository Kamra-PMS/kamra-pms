"""The same photo of an extra guest, sent twice, is still there."""

from __future__ import annotations

import base64
import io

import frappe

from kamra import api
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	make_property,
	make_reservation,
	make_room_type,
)


def _jpeg(shade: int) -> bytes:
	from PIL import Image

	out = io.BytesIO()
	Image.new("RGB", (40, 30), (shade, 90, 30)).save(out, format="JPEG")
	return out.getvalue()


class OccupantPhotoTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY)
		make_property(PROP_A, business_date=TODAY)

	def test_the_same_occupant_photo_sent_twice_is_kept(self):
		res = make_reservation(PROP_A, make_room_type(PROP_A), TODAY, d(2))
		row = api.update_occupants(res.name, [{"full_name": "UT Extra", "age": 30}])["rows"][0]["row"]
		photo = "data:image/jpeg;base64," + base64.b64encode(_jpeg(80)).decode()
		api.upload_occupant_id(res.name, row, photo, kind="photo")
		api.upload_occupant_id(res.name, row, photo, kind="photo")
		self.assertTrue(api.occupant_picture(res.name, row, "photo")["data"])
		self.assertEqual(frappe.db.count("File", {"attached_to_doctype": "Reservation",
		                                          "attached_to_name": res.name}), 1)
