"""A foreign guest's visa (India: visa or OCI), recorded at check-in beside the ID."""

from __future__ import annotations

from unittest.mock import patch

import frappe

from kamra import api, checkin, foreign_guests, guest_documents, privacy, public_api
from kamra.localization import (
	GENERIC_VISA_TYPES,
	foreign_guest_form,
	generic,
	india,
	is_foreign_national,
	pack_for,
	visa_labels,
	visa_types,
)
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	make_property,
	make_reservation,
	make_room_type,
)


class GuestVisaTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.business_date")
		make_property(PROP_A, business_date=TODAY, country="India")
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)

	def test_foreign_means_not_the_home_nationality(self):
		pack = pack_for(PROP_A)  # the India pack: "Indian" / "IND"
		self.assertFalse(is_foreign_national(pack, "Indian"))
		self.assertFalse(is_foreign_national(pack, " ind "))
		self.assertFalse(is_foreign_national(pack, ""))
		self.assertTrue(is_foreign_national(pack, "British"))

	def test_generic_pack_does_not_treat_locals_as_foreign(self):
		# no home nationality → nobody is foreign (and no OCI wording)
		self.assertFalse(is_foreign_national(generic, "German"))
		self.assertFalse(is_foreign_national(generic, "Indian"))
		self.assertEqual(visa_types(generic), GENERIC_VISA_TYPES)
		self.assertNotIn("OCI Card", visa_types(generic))
		self.assertEqual(visa_labels(generic)["section"], "Visa")

	def test_empty_property_country_uses_generic_not_india(self):
		with patch.object(frappe, "get_cached_value", return_value=""):
			pack = pack_for(PROP_A)
		self.assertEqual(pack.__name__, "kamra.localization.generic")
		self.assertFalse(is_foreign_national(pack, "British"))

	def test_india_pack_lists_oci(self):
		self.assertEqual(visa_types(india), ["Visa", "e-Visa", "OCI Card"])
		self.assertEqual(visa_labels(india)["section"], "Visa / OCI")
		self.assertIn("OCI", visa_labels(india)["hint"])

	def test_desk_saves_the_visa_and_the_flow_masks_the_number(self):
		res = make_reservation(PROP_A, self.rt, TODAY, d(2))
		flow = checkin.save_guest_details(
			res.name, nationality="British", visa_type="e-Visa",
			visa_number=" EV1234567 ", visa_expiry_date="2032-01-31")
		g = frappe.db.get_value("Guest", res.guest,
		                        ["visa_type", "visa_number", "visa_expiry_date"], as_dict=True)
		self.assertEqual((g.visa_type, g.visa_number, str(g.visa_expiry_date)),
		                 ("e-Visa", "EV1234567", "2032-01-31"))
		self.assertTrue(flow["guest"]["foreign"])
		self.assertEqual(flow["guest"]["visa_type"], "e-Visa")
		# passport-grade PII: last four only, like id_number
		self.assertEqual(flow["guest"]["visa_number"], "•••••4567")
		self.assertIn("Indian", flow["guest"]["home_nationality"])
		self.assertIn("OCI Card", flow["vocabulary"]["visa_types"])
		self.assertEqual(flow["vocabulary"]["visa_section"], "Visa / OCI")

	def test_an_indian_guest_is_not_asked(self):
		res = make_reservation(PROP_A, self.rt, TODAY, d(2))
		flow = checkin.save_guest_details(res.name, nationality="Indian")
		self.assertFalse(flow["guest"]["foreign"])

	def test_unknown_visa_type_is_refused(self):
		res = make_reservation(PROP_A, self.rt, TODAY, d(2))
		with self.assertRaises(frappe.ValidationError):
			checkin.save_guest_details(res.name, visa_type="Tourist pass")

	def test_oci_refused_outside_india(self):
		res = make_reservation(PROP_A, self.rt, TODAY, d(2))
		with patch("kamra.localization.pack_for", return_value=generic):
			with self.assertRaises(frappe.ValidationError):
				checkin.save_guest_details(res.name, visa_type="OCI Card")

	def test_visa_photo_is_a_profile_document(self):
		self.assertEqual(guest_documents._field("visa"), "visa_file")

	def test_scrub_masks_visa_number_and_clears_visa_file(self):
		res = make_reservation(PROP_A, self.rt, TODAY, d(2))
		checkin.save_guest_details(
			res.name, nationality="Indian", visa_type="OCI Card",
			visa_number="AB9876543", visa_expiry_date="2030-06-01")
		# as if a desk Attach left a private file URL on the profile
		frappe.db.set_value("Guest", res.guest, "visa_file", "/private/files/visa-test.jpg")
		frappe.db.set_value("Property", PROP_A, "id_retention", "Verify & Discard")
		try:
			api._scrub_stay_ids(frappe.get_doc("Reservation", res.name))
			g = frappe.db.get_value("Guest", res.guest,
			                        ["visa_number", "visa_file"], as_dict=True)
			self.assertEqual(g.visa_number, "•••••6543")
			self.assertFalse(g.visa_file)
		finally:
			frappe.db.set_value("Property", PROP_A, "id_retention", "Store")


SIGNED = "data:image/png;base64,iVBORw0KGgo="
TRAVEL = {"arrived_from": "London", "purpose": "Tourism", "previous_stay": "Agra",
          "next_destination": "Goa"}


class ForeignGuestFormTestCase(AuditTestCase):
	"""India's Form III: asked online and at the desk, printed per foreign guest."""

	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.business_date")
		make_property(PROP_A, business_date=TODAY, country="India")
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)
		self.res = make_reservation(PROP_A, self.rt, TODAY, d(2))
		self.token = frappe.generate_hash(length=32)
		frappe.db.set_value("Reservation", self.res.name, "precheckin_token", self.token)

	def online(self, nationality="British", mode="Optional", **details):
		submit = getattr(public_api.precheckin_submit, "__wrapped__", public_api.precheckin_submit)
		with patch.object(foreign_guests, "_online_mode", return_value=mode):
			submit(token=self.token, id_type="Passport", id_number="GB1234567",
			       nationality=nationality, signature=SIGNED, consent=1,
			       foreign_details=frappe.as_json(details))

	def report(self):
		return foreign_guests.foreign_guest_report(self.res.name)

	def values(self, form):
		return {r["label"]: r["value"] for s in form["sections"] for r in s["rows"]}

	def test_every_printed_value_is_one_the_core_fills(self):
		form = foreign_guest_form(india)
		self.online(visa_type="e-Visa", visa_number="EV1234567", **TRAVEL)
		person = foreign_guests._people(frappe.get_doc("Reservation", self.res.name), india)[0]
		known = {f["key"] for f in form["fields"]} | set(person) | {"premises", "premises_phone"}
		self.assertEqual({k for _t, rows in form["print"] for _l, k in rows} - known, set())

	def test_answers_given_online_print_on_the_form(self):
		self.online(visa_type="e-Visa", visa_number="EV1234567", **TRAVEL)
		out = self.report()
		self.assertEqual((out["title"], out["missing"], len(out["forms"])), ("Form III", [], 1))
		v = self.values(out["forms"][0])
		self.assertEqual(
			(v["Arrived from"], v["Purpose of visit"], v["Passport number"], v["Visa / OCI number"],
			 v["Next destination"], v["Date of departure"]),
			("London", "Tourism", "GB1234567", "EV1234567", "Goa", ""))
		self.assertEqual(api.registration_card(self.res.name)["foreign_report"]["title"], "Form III")

	def test_an_indian_guest_has_no_form_and_nothing_is_kept(self):
		self.online(nationality="Indian", mode="Required", **TRAVEL)
		self.assertIsNone(self.report())
		self.assertFalse(frappe.db.get_value("Reservation", self.res.name, "foreign_guest_details"))

	def test_required_stops_the_guest_and_off_asks_nothing(self):
		with self.assertRaises(frappe.ValidationError):
			self.online(mode="Required", arrived_from="London")
		self.assertNotEqual(
			frappe.db.get_value("Reservation", self.res.name, "precheckin_status"), "Submitted")
		with patch.object(foreign_guests, "_online_mode", return_value="Off"):
			self.assertIsNone(public_api.precheckin_info(self.token)["foreign_form"])
		self.online(mode="Off", **TRAVEL)
		self.assertEqual(self.report()["answers"], {})

	def test_a_made_up_choice_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.online(purpose="Spying")

	def test_each_foreign_guest_gets_a_form_and_the_register_keeps_the_visa(self):
		frappe.db.set_value("Guest", self.res.guest, "nationality", "Indian")
		api.update_occupants(self.res.name, [
			{"full_name": "Paul Dubois", "age": 40, "nationality": "French",
			 "id_type": "Passport", "id_number": "FR999111"},
			{"full_name": "Asha Rao", "age": 38, "nationality": "Indian"}])
		row = frappe.get_doc("Reservation", self.res.name).occupants[0].name
		out = foreign_guests.save_foreign_guest_details(
			self.res.name, answers=TRAVEL, visas={row: {"visa_type": "OCI Card", "visa_number": "A7654321"}})
		self.assertEqual([f["full_name"] for f in out["forms"]], ["Paul Dubois"])
		self.assertEqual(self.values(out["forms"][0])["Visa / OCI number"], "A7654321")
		# saving the guest list again does not lose it
		api.update_occupants(self.res.name, [
			{"row": row, "full_name": "Paul Dubois", "age": 41, "nationality": "French"}])
		occ = frappe.get_doc("Reservation", self.res.name).occupants[0]
		self.assertEqual((occ.age, occ.visa_number), (41, "A7654321"))

	def test_a_stay_only_link_keeps_the_visa_off_the_profile(self):
		frappe.db.set_value("Reservation", self.res.name, "booked_by_email", "b@example.com")
		self.online(visa_type="Visa", visa_number="VV777888", **TRAVEL)
		self.assertFalse(frappe.db.get_value("Guest", self.res.guest, "visa_number"))
		self.assertEqual(self.values(self.report()["forms"][0])["Visa / OCI number"], "VV777888")
		self.assertEqual(checkin.checkin_flow(self.res.name)["guest"]["visa_number"], "••••7888")

	def test_foreign_numbers_stay_a_year_then_are_masked(self):
		self.online(visa_type="Visa", visa_number="VV777888", **TRAVEL)
		api.update_occupants(self.res.name, [
			{"full_name": "Paul Dubois", "nationality": "French", "age": 40, "id_type": "Passport", "id_number": "FR999111"},
			{"full_name": "Asha Rao", "nationality": "Indian", "age": 38, "id_type": "PAN", "id_number": "ABCDE1234F"}])
		paul, asha = (o.name for o in frappe.get_doc("Reservation", self.res.name).occupants)
		frappe.db.set_value("Guest", self.res.guest, "id_file", "/private/files/passport-test.jpg")
		frappe.db.set_value("Property", PROP_A, "id_retention", "Verify & Discard")
		numbers = lambda: (  # noqa: E731
			frappe.db.get_value("Guest", self.res.guest, "id_number"),
			frappe.db.get_value("Guest", self.res.guest, "visa_number"),
			frappe.db.get_value("Stay Occupant", paul, "id_number"))
		api._scrub_stay_ids(frappe.get_doc("Reservation", self.res.name))
		self.assertEqual(numbers(), ("GB1234567", "VV777888", "FR999111"))
		self.assertEqual(frappe.db.get_value("Stay Occupant", asha, "id_number"), "••••••234F")
		self.assertFalse(frappe.db.get_value("Guest", self.res.guest, "id_file"))

		def left(days_ago):
			on = frappe.utils.add_days(frappe.utils.now_datetime(), -days_ago)
			frappe.db.set_value("Reservation", self.res.name, {
				"status": "Checked Out", "actual_check_out": on,
				"check_in_date": frappe.utils.add_days(on, -2).date(), "check_out_date": on.date()})
			foreign_guests.mask_old_numbers()
		left(300)
		self.assertEqual(numbers(), ("GB1234567", "VV777888", "FR999111"))
		# a newer stay keeps the shared profile; the old stay's own guest is masked
		newer = make_reservation(PROP_A, self.rt, TODAY, d(2), guest=self.res.guest)
		frappe.db.set_value("Reservation", newer.name, "check_out_date", frappe.utils.nowdate())
		left(370)
		self.assertEqual(numbers(), ("GB1234567", "VV777888", "••••9111"))
		frappe.db.set_value("Reservation", newer.name, "status", "Cancelled")
		left(370)
		self.assertEqual(numbers()[:2], ("•••••4567", "••••7888"))

	def test_erasure_clears_the_form(self):
		self.online(visa_type="Visa", visa_number="VV777888", **TRAVEL)
		api.update_occupants(self.res.name, [{"full_name": "Paul Dubois", "nationality": "French", "age": 40}])
		row = frappe.get_doc("Reservation", self.res.name).occupants[0].name
		foreign_guests.save_foreign_guest_details(
			self.res.name, visas={row: {"visa_type": "Visa", "visa_number": "PP123456"}})
		privacy.erase_guest(self.res.guest)
		self.assertFalse(frappe.db.get_value("Reservation", self.res.name, "foreign_guest_details"))
		self.assertFalse(frappe.db.get_value("Stay Occupant", row, "visa_number"))

	def test_a_country_without_a_form_never_shows_it(self):
		self.assertIsNone(foreign_guest_form(generic))
		with patch.object(foreign_guests, "pack_for", return_value=generic):
			self.assertIsNone(self.report())
			self.assertIsNone(foreign_guests.online_block(PROP_A))
