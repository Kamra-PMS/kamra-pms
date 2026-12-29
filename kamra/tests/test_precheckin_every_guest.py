"""Online check-in for everyone staying (#1056): no made-up nationality, and,
when the property asks for it, the full details, ID photo and signature of
each person, saved to the same register fields the desk uses."""

from __future__ import annotations

import base64
import io
from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from kamra import public_api
from kamra.tests.audit_fixtures import (
	AuditTestCase,
	make_guest,
	make_property,
	make_reservation,
	make_room_type,
)

PROP = "UT Precheckin Every Guest"
# the per-IP rate limit is not under test
submit = getattr(public_api.precheckin_submit, "__wrapped__", public_api.precheckin_submit)


def photo(colour=(180, 40, 40)) -> str:
	from PIL import Image
	buf = io.BytesIO()
	Image.new("RGB", (48, 30), colour).save(buf, format="PNG")
	return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


SIGNED = "data:image/png;base64," + base64.b64encode(b"\x89PNG signature").decode()

MAIN = dict(nationality="French", address_line="1 Rue de Rivoli", city="Paris",
            postcode="75001", country="France", gender="Female",
            date_of_birth="1985-04-02")
COMPANION = dict(gender="Male", date_of_birth="1983-01-20", nationality="French",
                 address_line="1 Rue de Rivoli", city="Paris", postcode="75001",
                 country="France")


class PrecheckinEveryGuestTestCase(AuditTestCase):
	properties = (PROP,)

	def setUp(self):
		super().setUp()
		frappe.local.lang = "en"
		# a property in Germany: the bug made every companion "German"
		make_property(PROP, country="Germany")
		self.rt = make_room_type(PROP, "FAM", adults_capacity=4, children_capacity=2)

	def booking(self, adults=2, children=0, name="Marie Dubois"):
		first, last = name.split(" ", 1)
		res = make_reservation(PROP, self.rt, add_days(nowdate(), 5), add_days(nowdate(), 7),
		                       guest=make_guest(first, last_name=last), adults=adults,
		                       children=children)
		token = frappe.generate_hash(length=32)
		frappe.db.set_value("Reservation", res.name, "precheckin_token", token)
		return frappe.get_doc("Reservation", res.name), token

	def people(self, res) -> dict:
		return {o.full_name: o for o in frappe.get_doc("Reservation", res.name).occupants}

	def full(self, on=True):
		return patch.object(public_api, "_full_details", return_value=on)

	# -- the bug ----------------------------------------------------------------

	def test_a_companion_is_not_given_the_property_country_nationality(self):
		from kamra.localization import pack_for
		self.assertEqual(pack_for(PROP).DEFAULT_NATIONALITY, "German")
		res, _ = self.booking()
		public_api._merge_precheckin_occupants(res, [
			{"full_name": "Paul Dubois", "id_type": "Passport", "id_number": "FR123456"}])
		self.assertEqual(self.people(res)["Paul Dubois"].nationality or "", "")

	def test_a_nationality_the_guest_typed_is_kept(self):
		res, _ = self.booking()
		public_api._merge_precheckin_occupants(res, [
			{"full_name": "Paul Dubois", "nationality": "French"}])
		self.assertEqual(self.people(res)["Paul Dubois"].nationality, "French")

	def test_the_desk_register_does_not_make_one_up_either(self):
		from kamra.api import update_occupants
		res, _ = self.booking()
		update_occupants(res.name, [{"full_name": "Paul Dubois", "age": 40}])
		self.assertEqual(self.people(res)["Paul Dubois"].nationality or "", "")

	def test_a_new_booking_does_not_invent_the_guest_nationality(self):
		from kamra.api import _find_or_create_guest, _guest_for_row
		from kamra.localization import pack_for
		self.assertEqual(pack_for(PROP).DEFAULT_NATIONALITY, "German")
		guest = _find_or_create_guest("Piotr Kowalski", "4917000105601", PROP)
		self.assertEqual(frappe.db.get_value("Guest", guest, "nationality") or "", "")
		# a shared phone still creates a second profile, also with no nationality
		other = _guest_for_row("Ewa Kowalski", "4917000105601", PROP)
		self.assertNotEqual(other, guest)
		self.assertEqual(frappe.db.get_value("Guest", other, "nationality") or "", "")

	def test_the_short_form_is_the_default(self):
		self.assertFalse(public_api._full_details(PROP))
		res, token = self.booking()
		self.assertFalse(public_api.precheckin_info(token)["full_details"])
		# extra fields sent anyway are not read
		submit(token=token, id_type="Passport", id_number="FR999", gender="Female",
		       postcode="75001", occupants=frappe.as_json([
		           {"full_name": "Paul Dubois", "gender": "Male", "signature": SIGNED}]))
		g = frappe.db.get_value("Guest", res.guest, ["gender", "postcode"], as_dict=True)
		self.assertEqual((g.gender or "", g.postcode or ""), ("", ""))
		paul = self.people(res)["Paul Dubois"]
		self.assertEqual((paul.gender or "", paul.signature), ("", None))

	# -- sample bookings ----------------------------------------------------------

	def test_a_family_of_two_adults_and_two_children(self):
		res, token = self.booking(adults=2, children=2)
		with self.full():
			info = public_api.precheckin_info(token)
			self.assertEqual((info["full_details"], info["max_others"]), (True, 3))
			submit(token=token, id_type="Passport", id_number="FR111111", nationality="French",
			       address_line="1 Rue de Rivoli", city="Paris", postcode="75001",
			       country="France", gender="Female", date_of_birth="1985-04-02",
			       signature=SIGNED, consent=1, occupants=frappe.as_json([
			           {"first_name": "Paul", "last_name": "Dubois", "gender": "Male",
			            "date_of_birth": "1983-01-20", "nationality": "French",
			            "same_address": 1, "id_type": "Passport", "id_number": "FR222222",
			            "id_image": photo(), "signature": SIGNED},
			           {"first_name": "Léa", "last_name": "Dubois", "gender": "Female",
			            "date_of_birth": add_days(nowdate(), -9 * 366), "nationality": "French",
			            "same_address": 1, "id_type": "Passport", "id_number": "FR333333",
			            "id_image": photo((0, 0, 200)), "signature": SIGNED},
			           {"first_name": "Tom", "last_name": "Dubois", "gender": "Male",
			            "date_of_birth": add_days(nowdate(), -4 * 366), "nationality": "German",
			            "same_address": 1, "id_type": "Passport", "id_number": "KID4",
			            "id_image": photo((0, 200, 0))},
			       ]))
		g = frappe.get_doc("Guest", res.guest)
		self.assertEqual((g.gender, str(g.date_of_birth), g.postcode, g.country),
		                 ("Female", "1985-04-02", "75001", "France"))
		people = self.people(res)
		self.assertEqual(set(people), {"Paul Dubois", "Léa Dubois", "Tom Dubois"})
		paul, lea, tom = people["Paul Dubois"], people["Léa Dubois"], people["Tom Dubois"]
		# the same per-guest fields the desk check-in uses
		self.assertEqual((paul.gender, paul.nationality, paul.id_number), ("Male", "French", "FR222222"))
		self.assertEqual(str(paul.date_of_birth), "1983-01-20")
		self.assertEqual((paul.address_line, paul.city, paul.postcode, paul.country),
		                 ("1 Rue de Rivoli", "Paris", "75001", "France"))
		self.assertEqual(paul.signature, SIGNED)
		self.assertTrue(paul.id_file)
		f = frappe.get_doc("File", {"file_url": paul.id_file})
		self.assertEqual((f.is_private, f.attached_to_doctype, f.attached_to_name),
		                 (1, "Reservation", res.name))
		# an age from a date of birth is only what the guest says; a child never signs
		self.assertEqual((lea.age, lea.guest_stated_age, lea.signature), (0, 9, None))
		# a foreign child's ID is kept in Germany; a home-country child's is not
		self.assertEqual(lea.id_number, "FR333333")
		self.assertTrue(lea.id_file)
		self.assertEqual((tom.id_number or "", tom.id_file, tom.nationality), ("", None, "German"))
		# the desk sees each person on the card and on the booking
		from kamra.api import registration_card, reservation_detail
		card = {o["full_name"]: o for o in registration_card(res.name)["occupants"]}
		self.assertEqual(card["Paul Dubois"]["date_of_birth"], "1983-01-20")
		self.assertEqual(card["Paul Dubois"]["address"], "1 Rue de Rivoli, Paris, 75001, France")
		self.assertEqual(card["Paul Dubois"]["signature"], SIGNED)
		booked = {o["full_name"]: o for o in reservation_detail(res.name)["occupants"]}
		self.assertEqual((booked["Paul Dubois"]["gender"], booked["Paul Dubois"]["signed"]),
		                 ("Male", True))
		# a later edit of the register at the desk keeps what the guest gave
		from kamra.api import update_occupants
		update_occupants(res.name, registration_card(res.name)["occupants"])
		paul = self.people(res)["Paul Dubois"]
		self.assertEqual((paul.signature, paul.postcode, str(paul.date_of_birth)),
		                 (SIGNED, "75001", "1983-01-20"))

	def test_three_colleagues_each_with_their_own_address(self):
		res, token = self.booking(adults=3, name="Anna Schmidt")
		rows = [
			{"first_name": "Ben", "last_name": "Okafor", "gender": "Male", "nationality": "Nigerian",
			 "date_of_birth": "1988-06-11",
			 "address_line": "4 Marina", "city": "Lagos", "postcode": "101001", "country": "Nigeria",
			 "id_type": "Passport", "id_number": "NG1", "signature": SIGNED},
			{"first_name": "Chen", "last_name": "Wei", "gender": "Other", "nationality": "Chinese",
			 "date_of_birth": "1990-02-03",
			 "address_line": "8 Nanjing Rd", "city": "Shanghai", "postcode": "200000",
			 "country": "China", "id_type": "Passport", "id_number": "CN1", "signature": SIGNED},
		]
		with self.full():
			submit(token=token, id_type="Personalausweis", id_number="DE1", signature=SIGNED,
			       consent=1, occupants=frappe.as_json(rows), **MAIN)
		people = self.people(res)
		self.assertEqual((people["Ben Okafor"].city, people["Chen Wei"].country), ("Lagos", "China"))
		self.assertEqual((people["Ben Okafor"].nationality, people["Chen Wei"].gender),
		                 ("Nigerian", "Other"))

	# -- a public endpoint: every input is checked ---------------------------------

	def test_no_more_people_than_the_booking_is_for(self):
		res, token = self.booking(adults=3, name="Anna Schmidt")
		rows = [{"first_name": f"Person{c}", "last_name": "X", **COMPANION} for c in "ABC"]
		with self.full(), self.assertRaises(frappe.ValidationError):
			submit(token=token, id_type="Passport", id_number="DE1", signature=SIGNED,
			       consent=1, occupants=frappe.as_json(rows), **MAIN)
		# refused before anything was written
		self.assertEqual(frappe.db.get_value("Guest", res.guest, "gender") or "", "")
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "precheckin_status"),
		                 "Not Started")

	def test_bad_values_are_refused(self):
		res, token = self.booking()
		big = "data:image/jpeg;base64," + "A" * (6 * 1024 * 1024)
		text = "data:image/png;base64," + base64.b64encode(b"not an image").decode()
		for what, row in (
			("gender", {"gender": "Robot"}),
			("future birth", {"date_of_birth": add_days(nowdate(), 3)}),
			("not a date", {"date_of_birth": "soon"}),
			("signature", {"signature": "data:image/svg+xml;base64,PHN2Zz4="}),
			("photo too big", {"id_image": big}),
			("photo not an image", {"id_image": text}),
			("name", {"first_name": "<script>", "last_name": ""}),
		):
			with self.subTest(what), self.full(), self.assertRaises(frappe.ValidationError):
				public_api._clean_precheckin_occupants(
					res, [{"first_name": "Paul", "last_name": "Dubois", **COMPANION, **row}],
					full=True)
		with self.full(), self.assertRaises(frappe.ValidationError):
			submit(token=token, id_type="Passport", id_number="FR1", **{**MAIN, "gender": "Robot"})
		with self.assertRaises(frappe.ValidationError):
			submit(token=token, id_type="Passport", id_number="FR1", signature="data:image/png;base64,!!")
		self.assertEqual(self.people(res), {})

	def test_every_write_needs_the_token(self):
		res, _ = self.booking()
		for token in ("", "short", "x" * 32):
			with self.subTest(token=token), self.full(), self.assertRaises(frappe.ValidationError):
				submit(token=token, id_type="Passport", id_number="FR1",
				       occupants=frappe.as_json([{"first_name": "Paul", "last_name": "D"}]))
		self.assertEqual(self.people(res), {})

	def test_full_details_refuse_an_incomplete_companion(self):
		res, token = self.booking(adults=3, name="Anna Schmidt")
		with self.full(), self.assertRaises(frappe.ValidationError):
			submit(token=token, id_type="Passport", id_number="DE1", signature=SIGNED,
			       consent=1, occupants=frappe.as_json([
			           {"first_name": "Ben", "last_name": "Okafor", "signature": SIGNED},
			       ]), **MAIN)
		self.assertEqual(self.people(res), {})
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "precheckin_status"),
		                 "Not Started")
		# companion ID number and photo stay optional
		with self.full():
			submit(token=token, id_type="Passport", id_number="DE1", signature=SIGNED,
			       consent=1, occupants=frappe.as_json([
			           {"first_name": "Ben", "last_name": "Okafor", "signature": SIGNED, **COMPANION},
			           {"first_name": "Chen", "last_name": "Wei", "gender": "Other",
			            "date_of_birth": "1990-02-03", "nationality": "Chinese",
			            "same_address": 1, "signature": SIGNED},
			       ]), **MAIN)
		self.assertEqual(set(self.people(res)), {"Ben Okafor", "Chen Wei"})
		self.assertEqual(self.people(res)["Ben Okafor"].id_number or "", "")

	def test_a_companion_with_the_main_guest_name_is_kept_when_full_details_are_on(self):
		res, token = self.booking(adults=2, name="Jan Kowalski")
		row = {"first_name": "Jan", "last_name": "Kowalski", "signature": SIGNED, **COMPANION}
		with self.full():
			submit(token=token, id_type="Passport", id_number="PL1", signature=SIGNED,
			       consent=1, occupants=frappe.as_json([row]), **MAIN)
		self.assertIn("Jan Kowalski", self.people(res))
		# the short form still drops that row, as it always did
		res2, token2 = self.booking(adults=2, name="Ewa Nowak")
		submit(token=token2, id_type="Passport", id_number="PL2",
		       occupants=frappe.as_json([{"full_name": "Ewa Nowak"}]))
		self.assertEqual(self.people(res2), {})

	def test_companion_age_is_counted_on_the_arrival_day(self):
		from frappe.utils import getdate
		res, token = self.booking(adults=2)
		arrival = getdate(res.check_in_date)
		try:
			born = arrival.replace(year=arrival.year - 18)
		except ValueError:
			# 29 Feb: the 18th birthday is the 28th in a non-leap year
			born = arrival.replace(year=arrival.year - 18, day=28)
		self.assertEqual(public_api._age_on(born, arrival), 18)
		self.assertLess(public_api._age_on(born, getdate(nowdate())), 18)
		with self.full():
			submit(token=token, id_type="Passport", id_number="FR1", signature=SIGNED,
			       consent=1, occupants=frappe.as_json([{
			           "first_name": "Luc", "last_name": "Dubois", "signature": SIGNED,
			           **{**COMPANION, "date_of_birth": str(born)},
			       }]), **MAIN)
		luc = self.people(res)["Luc Dubois"]
		self.assertEqual((luc.guest_stated_age, luc.signature), (18, SIGNED))

	def test_stay_only_precheckin_details_reach_the_desk(self):
		from kamra.api import registration_card, reservation_detail
		res, token = self.booking()
		frappe.db.set_value("Guest", res.guest, "email", None)
		frappe.db.set_value("Reservation", res.name, "booked_by_email", "stay@example.invalid")
		self.assertFalse(public_api._link_owns_profile(frappe.get_doc("Reservation", res.name)))
		with self.full():
			submit(token=token, id_type="Passport", id_number="FR555", signature=SIGNED,
			       consent=1, email="stay@example.invalid", **MAIN)
		self.assertFalse(frappe.db.get_value("Guest", res.guest, "gender"))
		detail = reservation_detail(res.name)["precheckin_details"]
		self.assertEqual((detail["gender"], detail["date_of_birth"], detail["postcode"],
		                  detail["country"], detail["nationality"]),
		                 ("Female", "1985-04-02", "75001", "France", "French"))
		card = registration_card(res.name)["guest"]
		self.assertEqual((card["gender"], card["date_of_birth"], card["nationality"],
		                  card["id_number"]),
		                 ("Female", "1985-04-02", "French", "FR555"))
		self.assertIn("75001", card["address"])
		self.assertIn("France", card["address"])
		# the check-in window starts from those stay answers, not a blank profile
		from kamra.checkin import checkin_flow, save_guest_details
		flow = checkin_flow(res.name)
		self.assertEqual(flow["guest"]["nationality"], "French")
		self.assertTrue(flow["guest"]["id_on_file"])
		save_guest_details(res.name, nationality="Polish", id_type="Passport", id_number="PL999")
		card = registration_card(res.name)["guest"]
		self.assertEqual((card["nationality"], card["id_number"]), ("Polish", "PL999"))
		# a later note on the profile must not put the old nationality back
		guest = frappe.get_doc("Guest", res.guest)
		guest.guest_notes = "late arrival"
		guest.save()
		self.assertEqual(registration_card(res.name)["guest"]["nationality"], "Polish")
		guest.reload()
		guest.nationality = "Austrian"
		guest.save()
		self.assertEqual(registration_card(res.name)["guest"]["nationality"], "Austrian")

	def test_postcode_is_optional_and_a_typed_age_does_not_override_birth_date(self):
		res, token = self.booking(adults=2)
		with self.full():
			submit(token=token, id_type="Passport", id_number="AE1", signature=SIGNED,
			       consent=1, occupants=frappe.as_json([{
			           "first_name": "Omar", "last_name": "Hassan", "signature": SIGNED,
			           "age": "9", **{**COMPANION, "date_of_birth": "1990-05-01",
			                          "postcode": "", "country": "United Arab Emirates",
			                          "city": "Dubai", "address_line": "Marina"},
			       }]), **{**MAIN, "postcode": "", "city": "Dubai", "country": "United Arab Emirates"})
		omar = self.people(res)["Omar Hassan"]
		self.assertGreaterEqual(omar.guest_stated_age, 18)
		self.assertEqual(omar.signature, SIGNED)

	def test_a_desk_child_keeps_the_desk_age_and_still_needs_the_other_fields(self):
		res, token = self.booking(adults=1, children=1)
		from kamra.api import update_occupants
		update_occupants(res.name, [{"full_name": "Kim Dubois", "age": 9}])
		info = public_api.precheckin_info(token)
		kim = info["occupants"][0]
		self.assertEqual((kim["full_name"], kim["age"], kim["locked"]), ("Kim Dubois", 9, True))
		with self.full(), self.assertRaises(frappe.ValidationError):
			submit(token=token, id_type="Passport", id_number="FR1", signature=SIGNED,
			       consent=1, occupants=frappe.as_json([{
			           "row": kim["row"], "first_name": "Kim", "last_name": "Dubois",
			           "date_of_birth": "2017-04-02",
			       }]), **MAIN)
		with self.full():
			submit(token=token, id_type="Passport", id_number="FR1", signature=SIGNED,
			       consent=1, occupants=frappe.as_json([{
			           "row": kim["row"], "first_name": "Kim", "last_name": "Dubois",
			           "gender": "Female", "date_of_birth": "2017-04-02",
			           "nationality": "French", "same_address": 1,
			       }]), **MAIN)
		child = self.people(res)["Kim Dubois"]
		self.assertFalse(child.signature)
		self.assertEqual(child.age, 9)
		self.assertFalse(kim["adult"])
		self.assertEqual(kim["held"], {
			"gender": False, "date_of_birth": False, "nationality": False,
			"address_line": False, "city": False, "country": False, "signature": False,
		})

	def test_desk_filled_fields_are_not_asked_again(self):
		from kamra.api import registration_card, update_occupants
		res, token = self.booking(adults=2, name="Marie Dubois")
		update_occupants(res.name, [{
			"full_name": "Paul Dubois", "age": 40, "gender": "Male",
			"date_of_birth": "1983-01-20", "nationality": "French",
			"address_line": "1 Rue de Rivoli", "city": "Paris", "country": "France",
		}])
		info = public_api.precheckin_info(token)
		paul = info["occupants"][0]
		self.assertTrue(paul["locked"])
		self.assertTrue(paul["adult"])
		self.assertTrue(paul["held"]["gender"])
		self.assertTrue(paul["held"]["date_of_birth"])
		self.assertTrue(paul["held"]["nationality"])
		self.assertTrue(paul["held"]["address_line"])
		self.assertFalse(paul["held"]["signature"])
		# the page can send only the name and a signature: the desk values stay
		with self.full():
			submit(token=token, id_type="Passport", id_number="FR1", signature=SIGNED,
			       consent=1, occupants=frappe.as_json([{
			           "row": paul["row"], "first_name": "Paul", "last_name": "Dubois",
			           "signature": SIGNED,
			       }]), **MAIN)
		kept = self.people(res)["Paul Dubois"]
		self.assertEqual((kept.gender, kept.nationality, kept.city, kept.signature),
		                 ("Male", "French", "Paris", SIGNED))
		card = registration_card(res.name)["readiness"]
		self.assertEqual((card["occupants"], card["pax"]), (2, 2))

	def test_a_scan_clears_leftover_profile_postcode_and_country(self):
		from kamra.checkin import save_guest_details
		res, token = self.booking()
		with self.full():
			submit(token=token, id_type="Passport", id_number="FR1", signature=SIGNED,
			       consent=1, **MAIN)
		guest = frappe.db.get_value("Guest", res.guest, ["address_line", "postcode", "country"],
		                            as_dict=True)
		self.assertEqual((guest.postcode, guest.country), ("75001", "France"))
		save_guest_details(res.name, address_line="Richtige Gasse 9", city="Vaduz")
		guest = frappe.db.get_value("Guest", res.guest,
		                            ["address_line", "city", "postcode", "country"], as_dict=True)
		self.assertEqual((guest.address_line, guest.city, guest.postcode or "", guest.country or ""),
		                 ("Richtige Gasse 9", "Vaduz", "", ""))
