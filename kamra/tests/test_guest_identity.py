"""Country- and property-driven guest identity rules at check-in.

A photo ID proof is required for every adult guest; whether a guest face
photo is optional, required or hidden follows the country pack and the
property's setting. A photo required by the country (India's Form III for
foreign nationals) can never be downgraded.
"""

from __future__ import annotations

import base64
import importlib
import io
import unittest

import frappe

from kamra import api, checkin, hooks, localization, settings
from kamra.guest_documents import save_guest_file
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	make_guest,
	make_property,
	make_reservation,
	make_room_type,
)


def _png(colour=(40, 120, 90)) -> str:
	from PIL import Image

	buf = io.BytesIO()
	Image.new("RGB", (8, 8), colour).save(buf, format="PNG")
	return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


class GuestIdentityPolicyUnitTests(unittest.TestCase):
	"""No database rows: every country pack resolves to a sane policy."""

	def test_every_shipped_country_pack_has_a_valid_identity_policy(self):
		mapping = hooks.kamra_localization
		self.assertTrue(mapping)
		for country, target in mapping.items():
			pack = importlib.import_module(target)
			with self.subTest(country=country, pack=target):
				policy = localization.face_photo_policy(pack)
				self.assertTrue(policy["id_required"])
				for mode in policy["face_photo"].values():
					self.assertIn(mode, localization.FACE_PHOTO_MODES)
				vocab = localization.front_desk_vocabulary(pack)
				self.assertEqual(vocab["guest_identity"], policy)
				self.assertTrue(vocab["id_types"])

	def test_country_defaults(self):
		from kamra.localization import (
			brazil, china, germany, india, indonesia, malaysia, nicaragua, philippines,
			saudi, singapore, thailand, uae, united_states, vietnam,
		)

		self.assertEqual(localization.face_photo_policy(india)["face_photo"],
		                 {"domestic": "hidden", "foreign": "required"})
		for pack in (germany, united_states, uae, saudi, china, brazil, thailand, vietnam,
		             malaysia, singapore, indonesia, philippines, nicaragua):
			with self.subTest(pack=pack.__name__):
				policy = localization.face_photo_policy(pack)
				self.assertEqual(policy["face_photo"], {"domestic": "optional", "foreign": "optional"})

	def test_generic_pack_is_optional_not_india(self):
		from kamra.localization import generic

		self.assertEqual(localization.face_photo_policy(generic)["face_photo"],
		                 {"domestic": "optional", "foreign": "optional"})
		self.assertFalse(localization.face_photo_required(generic, None, "Indian"))
		self.assertFalse(localization.face_photo_required(generic, None, "British"))

	def test_nationality_helpers_follow_home_nationality(self):
		from kamra.localization import india, singapore

		self.assertTrue(localization.face_photo_required(india, None, "British"))
		# country name, ISO code and adjective are all the home nationality
		for home in ("IND", "Indian", "India", "Bharat", " ind "):
			self.assertFalse(localization.is_foreign_national(india, home), home)
			self.assertFalse(localization.face_photo_required(india, None, home), home)
			self.assertFalse(localization.minor_id_kept(india, home), home)
		self.assertTrue(localization.is_foreign_national(india, "British"))
		self.assertTrue(localization.minor_id_kept(india, "British"))
		self.assertFalse(localization.face_photo_required(india, None, ""))
		self.assertIn("India", localization.home_nationality_aliases(india))
		# Singapore requires no face photo by default (EVA is property-driven)
		self.assertFalse(localization.face_photo_required(singapore, None, "British"))
		self.assertFalse(localization.face_photo_required(singapore, None, "Singaporean"))
		for home in ("Singapore", "SGP", "Singaporean"):
			self.assertFalse(localization.is_foreign_national(singapore, home), home)
		self.assertTrue(localization.is_foreign_national(singapore, "British"))


class CheckInIdentityTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.guest_documents", "kamra.checkin")
		make_property(
			PROP_A, business_date=TODAY, country="India",
			guest_face_photo="Country default", id_retention="Store",
		)
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)

	def policy(self):
		return localization.face_photo_policy(localization.pack_for(PROP_A), PROP_A)

	def test_property_overrides_country_defaults_but_never_downgrades_required(self):
		self.assertEqual(self.policy()["face_photo"], {"domestic": "hidden", "foreign": "required"})
		for setting, domestic in (("Optional", "optional"), ("Required", "required"), ("Hidden", "hidden")):
			frappe.db.set_value("Property", PROP_A, "guest_face_photo", setting)
			frappe.clear_document_cache("Property", PROP_A)
			policy = self.policy()
			self.assertEqual(policy["face_photo"]["domestic"], domestic)
			# India's Form III photo for foreign nationals is not a property toggle
			self.assertEqual(policy["face_photo"]["foreign"], "required")
			self.assertEqual(policy["setting"], setting)

	def test_other_country_follows_property_setting(self):
		make_property(PROP_A, business_date=TODAY, country="United Kingdom", guest_face_photo="Hidden")
		self.assertEqual(self.policy()["face_photo"], {"domestic": "hidden", "foreign": "hidden"})
		make_property(PROP_A, business_date=TODAY, country="United Kingdom", guest_face_photo="Required")
		self.assertEqual(self.policy()["face_photo"], {"domestic": "required", "foreign": "required"})
		make_property(PROP_A, business_date=TODAY, country="United Kingdom", guest_face_photo="Country default")
		self.assertEqual(self.policy()["face_photo"], {"domestic": "optional", "foreign": "optional"})

	def test_domestic_guest_needs_id_not_face_photo(self):
		guest = make_guest("UT Indian", nationality="Indian", id_type="Passport", id_number="P1234567")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=guest, adults=1)
		flow = checkin.checkin_flow(res.name)
		self.assertEqual(flow["vocabulary"]["guest_identity"]["face_photo"],
		                 {"domestic": "hidden", "foreign": "required"})
		self.assertTrue(flow["ids"]["ok"])
		self.assertEqual(flow["ids"]["missing"], [])
		self.assertEqual(flow["ids"]["missing_photos"], [])

	def test_foreign_guest_requires_face_photo_and_photo_upload_clears_it(self):
		guest = make_guest("UT Foreign", nationality="British", id_type="Passport", id_number="P7654321")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=guest, adults=1)
		flow = checkin.checkin_flow(res.name)
		self.assertTrue(flow["guest"]["foreign"])
		self.assertFalse(flow["ids"]["ok"])
		self.assertEqual(flow["ids"]["missing"], [])
		self.assertEqual(flow["ids"]["missing_photos"], ["UT Foreign"])
		tip = next(s for s in flow["steps"] if s["step_key"] == "guest_ids")["tip"]
		self.assertIn("Face photo still needed for: UT Foreign", tip)

		save_guest_file(guest, "photo", _png())
		flow = checkin.checkin_flow(res.name)
		self.assertTrue(flow["ids"]["ok"])
		self.assertEqual(flow["ids"]["missing_photos"], [])
		tip = next(s for s in flow["steps"] if s["step_key"] == "guest_ids")["tip"]
		self.assertNotIn("Face photo still needed", tip)

	def test_foreign_occupant_requires_photo_and_upload_clears_it(self):
		primary = make_guest("UT Lead", nationality="Indian", id_type="Passport", id_number="P1111111")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=primary, adults=2)
		row = api.update_occupants(res.name, [{
			"full_name": "UT Visitor", "age": 30, "nationality": "British",
			"id_type": "Passport", "id_number": "P2222222",
		}])["rows"][0]
		flow = checkin.checkin_flow(res.name)
		self.assertEqual(flow["ids"]["missing"], [])
		self.assertEqual(flow["ids"]["missing_photos"], ["UT Visitor"])
		photo = api.upload_occupant_id(res.name, row["row"], _png(), kind="photo")
		preview = api.occupant_document_image(res.name, row["row"], kind="photo")
		self.assertTrue(preview["data"].startswith("data:image/"))
		flow = checkin.checkin_flow(res.name)
		self.assertTrue(flow["ids"]["ok"])
		self.assertEqual(flow["ids"]["missing_photos"], [])
		second = api.upload_occupant_id(res.name, row["row"], _png((20, 60, 170)), kind="photo")
		self.assertNotEqual(photo["file"], second["file"])
		# the replaced photo waits for commit before the old file is removed
		self.assertTrue(frappe.db.exists("File", {"file_url": photo["file"]}))
		frappe.db.after_commit.run()
		self.assertFalse(frappe.db.exists("File", {"file_url": photo["file"]}))
		self.assertTrue(frappe.db.exists("File", {"file_url": second["file"]}))

	def test_property_required_asks_domestic_adults_but_not_exempt_children(self):
		make_property(PROP_A, business_date=TODAY, country="India", guest_face_photo="Required")
		primary = make_guest("UT Adult", nationality="Indian", id_type="Passport", id_number="P3333333")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=primary, adults=2, children=1)
		api.update_occupants(res.name, [
			{"full_name": "UT Child", "age": 8, "nationality": "Indian"},
			{"full_name": "UT Other", "age": 31, "nationality": "Indian",
			 "id_type": "Passport", "id_number": "P4444444"},
		])
		flow = checkin.checkin_flow(res.name)
		self.assertEqual(flow["vocabulary"]["guest_identity"]["face_photo"],
		                 {"domestic": "required", "foreign": "required"})
		# child has no ID requirement either; the two adults need a photo
		self.assertEqual(flow["ids"]["missing"], [])
		self.assertEqual(set(flow["ids"]["missing_photos"]), {"UT Adult", "UT Other"})

	def test_foreign_guest_with_id_scan_satisfies_photo_requirement(self):
		from kamra import api

		guest = make_guest("UT Scan Only", nationality="British",
		                   id_type="Passport", id_number="P8888888")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=guest, adults=1)
		flow = checkin.checkin_flow(res.name)
		self.assertEqual(flow["ids"]["missing_photos"], ["UT Scan Only"])
		self.assertFalse(flow["guest"]["photo_ok"])
		self.assertFalse(flow["guest"]["has_id_image"])
		api.upload_id_document(res.name, _png())
		flow = checkin.checkin_flow(res.name)
		self.assertTrue(flow["guest"]["has_id_image"])
		self.assertTrue(flow["guest"]["photo_ok"])
		self.assertTrue(flow["ids"]["ok"])
		self.assertEqual(flow["ids"]["missing_photos"], [])

	def test_foreign_occupant_id_scan_satisfies_photo_and_old_scan_is_deleted(self):
		primary = make_guest("UT Lead", nationality="Indian",
		                     id_type="Passport", id_number="P1111111")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=primary, adults=2)
		row = api.update_occupants(res.name, [{
			"full_name": "UT Visitor", "age": 30, "nationality": "British",
			"id_type": "Passport", "id_number": "P2222222",
		}])["rows"][0]
		first = api.upload_occupant_id(res.name, row["row"], _png(), kind="id")
		preview = api.occupant_document_image(res.name, row["row"], kind="id")
		self.assertTrue(preview["data"].startswith("data:image/"))
		flow = checkin.checkin_flow(res.name)
		occ = next(o for o in flow["ids"]["occupants"] if o["row"] == row["row"])
		self.assertTrue(occ["has_id_file"])
		self.assertTrue(occ["photo_ok"])
		self.assertEqual(flow["ids"]["missing_photos"], [])
		# replacing the scan removes the old private file only after commit
		second = api.upload_occupant_id(res.name, row["row"], _png((90, 40, 120)), kind="id")
		self.assertNotEqual(first["file"], second["file"])
		self.assertTrue(frappe.db.exists("File", {"file_url": first["file"]}))
		frappe.db.after_commit.run()
		self.assertFalse(frappe.db.exists("File", {"file_url": first["file"]}))
		self.assertTrue(frappe.db.exists("File", {"file_url": second["file"]}))

	def test_online_checked_in_foreign_guest_tip_still_names_missing_photo(self):
		guest = make_guest("UT Online Foreign", nationality="British",
		                   id_type="Passport", id_number="P9999999")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=guest, adults=1)
		frappe.db.set_value("Reservation", res.name, "precheckin_status", "Submitted")
		flow = checkin.checkin_flow(res.name)
		tip = next(s for s in flow["steps"] if s["step_key"] == "guest_ids")["tip"]
		self.assertIn("checked in online", tip)
		self.assertIn("Face photo still needed for: UT Online Foreign", tip)

	def test_public_unlocked_companion_can_update_nationality(self):
		from kamra import public_api

		primary = make_guest("UT Public Parent", nationality="Indian",
		                     id_type="Passport", id_number="P6565656")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=primary, adults=2)
		public_api._merge_precheckin_occupants(res, [{
			"full_name": "UT Public Child", "age": 8, "nationality": "Indian",
		}])
		doc = frappe.get_doc("Reservation", res.name)
		child = next(o for o in doc.occupants if o.full_name == "UT Public Child")
		self.assertEqual(child.nationality, "Indian")
		public_api._merge_precheckin_occupants(res, [{
			"row": child.name, "full_name": "UT Public Child", "age": 8,
			"nationality": "British", "id_type": "Passport", "id_number": "P7676767",
		}])
		doc = frappe.get_doc("Reservation", res.name)
		child = next(o for o in doc.occupants if o.full_name == "UT Public Child")
		self.assertEqual(child.nationality, "British")
		# British minor in India keeps ID details (foreign register rule)
		self.assertEqual(child.id_number, "P7676767")

	def test_property_field_exists_and_aliases_reach_flow(self):
		self.assertTrue(frappe.get_meta("Property").has_field("guest_face_photo"))
		guest = make_guest("UT Bharat", nationality="India",
		                   id_type="Passport", id_number="P1212121")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=guest, adults=1)
		flow = checkin.checkin_flow(res.name)
		self.assertFalse(flow["guest"]["foreign"])
		self.assertIn("India", flow["guest"]["home_nationality"])
		self.assertEqual(flow["ids"]["missing_photos"], [])
		self.assertTrue(flow["ids"]["ok"])

	def test_property_required_face_photo_is_not_satisfied_by_id_scan(self):
		from kamra import api
		from kamra.guest_documents import save_guest_file

		make_property(PROP_A, business_date=TODAY, country="India", guest_face_photo="Required")
		guest = make_guest("UT Required", nationality="Indian",
		                   id_type="Passport", id_number="P7777777")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=guest, adults=1)
		api.upload_id_document(res.name, _png())
		flow = checkin.checkin_flow(res.name)
		self.assertFalse(flow["guest"]["photo_ok"])
		self.assertEqual(flow["ids"]["missing_photos"], ["UT Required"])
		save_guest_file(guest, "photo", _png((20, 90, 160)))
		flow = checkin.checkin_flow(res.name)
		self.assertTrue(flow["guest"]["photo_ok"])
		self.assertEqual(flow["ids"]["missing_photos"], [])

	def test_property_required_occupant_face_photo_is_not_satisfied_by_id_scan(self):
		make_property(PROP_A, business_date=TODAY, country="India", guest_face_photo="Required")
		primary = make_guest("UT Adult", nationality="Indian",
		                     id_type="Passport", id_number="P3333333")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=primary, adults=2)
		row = api.update_occupants(res.name, [{
			"full_name": "UT Other", "age": 31, "nationality": "Indian",
			"id_type": "Passport", "id_number": "P4444444",
		}])["rows"][0]
		api.upload_occupant_id(res.name, row["row"], _png(), kind="id")
		flow = checkin.checkin_flow(res.name)
		occ = next(o for o in flow["ids"]["occupants"] if o["row"] == row["row"])
		self.assertTrue(occ["has_id_file"])
		self.assertFalse(occ["photo_ok"])
		self.assertIn("UT Other", flow["ids"]["missing_photos"])
		api.upload_occupant_id(res.name, row["row"], _png((80, 120, 40)), kind="photo")
		flow = checkin.checkin_flow(res.name)
		occ = next(o for o in flow["ids"]["occupants"] if o["row"] == row["row"])
		self.assertTrue(occ["photo_ok"])
		self.assertNotIn("UT Other", flow["ids"]["missing_photos"])

	def test_missing_ids_and_photos_both_reported_for_unnamed_adults(self):
		make_property(PROP_A, business_date=TODAY, country="India", guest_face_photo="Required")
		guest = make_guest("UT Nobody", nationality="Indian")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=guest, adults=2)
		flow = checkin.checkin_flow(res.name)
		self.assertEqual(flow["ids"]["missing"], ["UT Nobody", "1 more adult"])
		self.assertEqual(flow["ids"]["missing_photos"], ["UT Nobody", "1 more adult"])
		tip = next(s for s in flow["steps"] if s["step_key"] == "guest_ids")["tip"]
		self.assertIn("ID still needed for: UT Nobody, 1 more adult", tip)
		self.assertIn("Face photo still needed for: UT Nobody, 1 more adult", tip)

	def test_hidden_policy_rejects_new_face_photos(self):
		from kamra.guest_documents import save_guest_file

		guest = make_guest("UT Hidden", nationality="Indian",
		                   id_type="Passport", id_number="P1212121")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=guest, adults=2)
		row = api.update_occupants(res.name, [{
			"full_name": "UT Hidden Guest", "age": 30, "nationality": "Indian",
		}])["rows"][0]
		with self.assertRaisesRegex(frappe.ValidationError, "turned off"):
			save_guest_file(guest, "photo", _png())
		with self.assertRaisesRegex(frappe.ValidationError, "turned off"):
			api.upload_occupant_id(res.name, row["row"], _png(), kind="photo")
		# a foreign guest's India policy still requires/allows the Form III photo
		foreign = make_guest("UT Hidden Foreign", nationality="British",
		                     id_type="Passport", id_number="P1313131")
		make_reservation(PROP_A, self.rt, TODAY, d(2), guest=foreign, adults=1)
		save_guest_file(foreign, "photo", _png((30, 80, 150)))

	def test_client_supplied_occupant_file_url_is_ignored(self):
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), adults=1)
		row = api.update_occupants(res.name, [{
			"full_name": "UT File Tamper", "age": 30,
			"id_file": "/private/files/someone-else.jpg",
			"photo": "/private/files/someone-else.jpg",
		}])["rows"][0]
		self.assertIsNone(row["id_file"])
		self.assertIsNone(row["photo"])
		with self.assertRaisesRegex(frappe.ValidationError, "No document"):
			api.occupant_document_image(res.name, row["row"], kind="id")

	def test_occupant_files_survive_an_update_without_row_ids(self):
		primary = make_guest("UT Lead", nationality="Indian",
		                     id_type="Passport", id_number="P1111111")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=primary, adults=2)
		row = api.update_occupants(res.name, [{
			"full_name": "UT Visitor", "age": 30, "nationality": "British",
			"id_type": "Passport", "id_number": "P2222222",
		}])["rows"][0]
		id_file = api.upload_occupant_id(res.name, row["row"], _png(), kind="id")["file"]
		photo = api.upload_occupant_id(res.name, row["row"], _png((40, 130, 80)), kind="photo")["file"]
		# MCP/agent callers send the register without row ids: match by name
		out = api.update_occupants(res.name, [{
			"full_name": "UT Visitor", "age": 30, "nationality": "British",
			"id_type": "Passport", "id_number": "P2222222",
		}])
		kept = out["rows"][0]
		self.assertTrue(kept["row"])
		self.assertEqual(kept["id_file"], id_file)
		self.assertEqual(kept["photo"], photo)
		occ = frappe.get_doc("Stay Occupant", kept["row"])
		self.assertEqual((occ.id_file, occ.photo), (id_file, photo))
		flow = checkin.checkin_flow(res.name)
		self.assertTrue(flow["ids"]["ok"])
		self.assertEqual(flow["ids"]["missing_photos"], [])

	def test_public_omitted_nationality_keeps_stored_value(self):
		from kamra import public_api

		primary = make_guest("UT Public Parent", nationality="Indian",
		                     id_type="Passport", id_number="P6565656")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=primary, adults=2)
		row = api.update_occupants(res.name, [{
			"full_name": "UT Public Visitor", "nationality": "British",
		}])["rows"][0]
		public_api._merge_precheckin_occupants(res, [{
			"row": row["row"], "full_name": "UT Public Visitor",
		}])
		doc = frappe.get_doc("Reservation", res.name)
		visitor = next(o for o in doc.occupants if o.full_name == "UT Public Visitor")
		self.assertEqual(visitor.nationality, "British")

	def test_privacy_setting_is_exposed_and_validated(self):
		schema = settings.settings_schema(PROP_A)
		privacy = next(m for m in schema["modules"] if m["id"] == "privacy")
		spec = next(s for sec in privacy["sections"] for s in sec["settings"]
		            if s["key"] == "guest_face_photo")
		self.assertEqual(spec["options"], ["Country default", "Optional", "Required", "Hidden"])
		out = settings.save_settings(PROP_A, "privacy", {"guest_face_photo": "Optional"})
		self.assertEqual(out["values"]["guest_face_photo"], "Optional")
		self.assertEqual(self.policy()["face_photo"], {"domestic": "optional", "foreign": "required"})
		with self.assertRaises(frappe.ValidationError):
			settings.save_settings(PROP_A, "privacy", {"guest_face_photo": "Sometimes"})
		# an old row with no value behaves like the default, not like Hidden
		frappe.db.set_value("Property", PROP_A, "guest_face_photo", None)
		self.assertEqual(self.policy()["face_photo"], {"domestic": "hidden", "foreign": "required"})

	def test_public_locale_and_precheckin_carry_the_policy(self):
		from kamra import public_api

		guest = make_guest("UT Public", nationality="British", id_type="Passport", id_number="P5555555")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=guest, adults=1)
		loc = api.property_locale(PROP_A)
		self.assertEqual(loc["guest_identity"]["face_photo"],
		                 {"domestic": "hidden", "foreign": "required"})
		token = frappe.db.get_value("Reservation", res.name, "precheckin_token")
		info = public_api.precheckin_info(token)
		self.assertIn("Passport", info["id_types"])
		self.assertIn("Aadhaar", info["id_types"])
		self.assertIn("id_type_hints", info)
		self.assertEqual(info["guest_identity"]["face_photo"],
		                 {"domestic": "hidden", "foreign": "required"})
		self.assertEqual(info["face_photo_mode"], "required")
		make_property(PROP_A, business_date=TODAY, country="India", guest_face_photo="Optional")
		info = public_api.precheckin_info(token)
		self.assertEqual(info["guest_identity"]["face_photo"]["domestic"], "optional")
		self.assertEqual(info["face_photo_mode"], "required")  # foreign stays required

	def test_public_companion_keeps_foreign_nationality(self):
		from kamra import public_api

		guest = make_guest("UT Public Lead", nationality="British",
		                   id_type="Passport", id_number="P6666666")
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=guest, adults=2)
		public_api._merge_precheckin_occupants(res, [{"full_name": "UT Public Child", "age": 8}])
		doc = frappe.get_doc("Reservation", res.name)
		child = next(o for o in doc.occupants if o.full_name == "UT Public Child")
		self.assertEqual(child.nationality, "British")
