"""One guest, one current ID picture: the profile keeps the latest, each stay
keeps the one it was checked in with."""

from __future__ import annotations

import base64
import io
import os
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.utils import CallbackManager, add_to_date, get_files_path, now_datetime

from kamra import api, checkin, id_carry, public_api
from kamra.guest_documents import guest_documents, remove_all_id_pictures, remove_guest_file, save_guest_file
from kamra.patches.v50.latest_id_picture_on_profile import execute as update_profiles
from kamra.tests.audit_fixtures import (
	PROP_A,
	PROP_B,
	TODAY,
	AuditTestCase,
	d,
	ensure_user,
	make_guest,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)


def _bytes(shade: int) -> bytes:
	"""A picture of its own for each shade: close colours make the same JPEG."""
	from PIL import Image

	out = io.BytesIO()
	Image.new("RGB", (40, 30), (shade, shade * 37 % 256, shade * 91 % 256)).save(out, format="JPEG")
	return out.getvalue()


def _picture(shade: int) -> str:
	return "data:image/jpeg;base64," + base64.b64encode(_bytes(shade)).decode()


class _CarryCase(AuditTestCase):
	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.guest_documents")
		self.types, self.rooms = {}, {}
		for prop in (PROP_A, PROP_B):
			make_property(prop, business_date=TODAY, id_retention="Store")
			self.types[prop] = make_room_type(prop, "STD", base_price=1000)
			self.rooms[prop] = make_room(prop, self.types[prop], "101")
		self.guest = make_guest("UT Carry", id_type="Passport")
		self.before = set(os.listdir(get_files_path(is_private=1)))
		self.waiting = CallbackManager()
		# Frappe takes a deleted file off the disk after the commit, and
		# AuditTestCase turns commits off
		self._stack.enter_context(patch.object(frappe.local.db, "after_commit", self.waiting))

	def tearDown(self):
		for name in set(os.listdir(get_files_path(is_private=1))) - self.before:
			os.remove(get_files_path(name, is_private=1))
		super().tearDown()

	# ── stays ────────────────────────────────────────────────────────────

	def booking(self, guest=None, prop=PROP_A, status="Confirmed", **kw):
		return make_reservation(prop, self.types[prop], TODAY, d(2), status, room=self.rooms[prop],
		                        guest=guest or self.guest, **kw)

	def arrive(self, res):
		res = frappe.get_doc("Reservation", res.name)
		res.status = "Checked In"
		res.save(ignore_permissions=True)
		return res

	def leave(self, res):
		"""Over, and before the next stay; the check-out itself is not under test."""
		frappe.db.set_value("Reservation", res.name, {
			"status": "Checked Out", "room": None, "check_in_date": d(-9), "check_out_date": d(-7)})
		frappe.db.set_value("Room", self.rooms[res.property], "occupancy_status", "Vacant")

	def past_stay(self, taken=None, shade=None, status="Checked Out", start=-30, prop=PROP_A, guest=None):
		"""A stay from before this change, with the ID picture it may hold."""
		res = make_reservation(prop, self.types[prop], d(start), d(start + 2), guest=guest or self.guest)
		if shade:
			api.upload_id_document(res.name, _picture(shade))
		frappe.db.set_value("Reservation", res.name, {"status": status, "id_document_on": taken})
		return res

	def profile_picture(self, shade, saved=None):
		save_guest_file(self.guest, "id", _picture(shade))
		if saved:
			frappe.db.set_value("File", {"attached_to_doctype": "Guest", "attached_to_name": self.guest},
			                    "creation", saved, update_modified=False)

	# ── what is shown where ──────────────────────────────────────────────

	def shown(self, doctype, name, field):
		self.waiting.run()
		url = frappe.db.get_value(doctype, name, field)
		if not url:
			return None
		row = frappe.db.get_value("File", {"attached_to_doctype": doctype, "attached_to_name": name,
		                                   "file_url": url})
		self.assertTrue(row, f"no file behind the picture on {name}")
		content = frappe.get_doc("File", row).get_content()
		return next((s for s in range(1, 256) if self._same(s, content)), "another picture")

	@staticmethod
	def _same(shade, content):
		"""The picture was encoded once more on the way in, so compare a pixel."""
		from PIL import Image

		got = Image.open(io.BytesIO(content)).getpixel((5, 5))
		want = Image.open(io.BytesIO(_bytes(shade))).getpixel((5, 5))
		return all(abs(a - b) <= 2 for a, b in zip(got, want, strict=True))

	def on_profile(self, guest=None):
		return self.shown("Guest", guest or self.guest, "id_file")

	def on_stay(self, res):
		return self.shown("Reservation", res.name, "id_document")


class AtCheckInTestCase(_CarryCase):
	def test_a_picture_reaches_the_profile_when_the_guest_is_checked_in(self):
		res = self.booking()
		api.upload_id_document(res.name, _picture(20))
		self.assertIsNone(self.on_profile())
		self.arrive(res)
		self.assertEqual((self.on_stay(res), self.on_profile()), (20, 20))

	def test_the_stay_and_the_profile_share_one_file(self):
		res = self.booking()
		api.upload_id_document(res.name, _picture(20))
		self.arrive(res)
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "id_document"),
		                 frappe.db.get_value("Guest", self.guest, "id_file"))

	def test_a_picture_taken_after_check_in_reaches_the_profile_at_once(self):
		res = self.arrive(self.booking())
		api.upload_id_document(res.name, _picture(20))
		self.assertEqual(self.on_profile(), 20)

	def test_the_next_check_in_finds_the_id_and_the_stay_keeps_it(self):
		first = self.booking()
		api.upload_id_document(first.name, _picture(20))
		self.leave(self.arrive(first))
		second = self.booking()
		self.assertEqual(checkin.checkin_flow(second.name)["guest"]["id_picture"], "profile")
		self.arrive(second)
		self.assertEqual(self.on_stay(second), 20)
		self.assertEqual(frappe.db.get_value("Reservation", second.name, "id_document_source"), "Profile")

	def test_a_new_id_replaces_the_profile_picture_and_old_stays_keep_theirs(self):
		first = self.booking()
		api.upload_id_document(first.name, _picture(20))
		self.leave(self.arrive(first))
		second = self.arrive(self.booking())
		self.leave(second)
		third = self.booking()
		api.upload_id_document(third.name, _picture(200))
		self.arrive(third)
		self.assertEqual((self.on_profile(), self.on_stay(third)), (200, 200))
		self.assertEqual((self.on_stay(first), self.on_stay(second)), (20, 20))

	def test_a_newer_profile_picture_is_not_replaced_by_an_older_one(self):
		res = self.booking()
		api.upload_id_document(res.name, _picture(20))
		frappe.db.set_value("Reservation", res.name, "id_document_on", add_to_date(now_datetime(), days=-7))
		self.profile_picture(200)
		self.arrive(res)
		self.assertEqual((self.on_profile(), self.on_stay(res)), (200, 20))

	def test_two_rooms_at_once_never_mix_up_their_pictures(self):
		"""One person books two rooms: both stays are on that person's profile,
		and nobody knows whose card was taken for which room."""
		first, second = self.booking(), self.booking(prop=PROP_B)
		api.upload_id_document(second.name, _picture(200))
		self.arrive(second)
		self.arrive(first)
		self.assertEqual((self.on_profile(), self.on_stay(first), self.on_stay(second)), (None, None, 200))

	def test_a_profile_picture_is_not_given_to_either_of_two_rooms(self):
		self.profile_picture(20)
		first, second = self.booking(), self.booking(prop=PROP_B)
		self.arrive(first)
		self.arrive(second)
		self.assertEqual((self.on_profile(), self.on_stay(first), self.on_stay(second)), (20, None, None))

	def test_a_cancelled_second_room_does_not_count(self):
		res = self.booking()
		frappe.db.set_value("Reservation", self.booking(prop=PROP_B).name, "status", "Cancelled")
		api.upload_id_document(res.name, _picture(20))
		self.arrive(res)
		self.assertEqual(self.on_profile(), 20)

	def test_a_guest_who_left_early_and_came_back_is_on_one_stay(self):
		old = self.past_stay(start=-1)  # booked until tomorrow
		frappe.db.set_value("Reservation", old.name, "actual_check_out", add_to_date(now_datetime(), hours=-1))
		res = self.booking()
		api.upload_id_document(res.name, _picture(20))
		self.arrive(res)
		self.assertEqual(self.on_profile(), 20)

	def test_a_guest_who_checks_in_again_the_same_day_is_on_one_stay(self):
		first = self.arrive(self.booking())
		frappe.db.set_value("Reservation", first.name, {
			"status": "Checked Out", "room": None, "actual_check_out": now_datetime()})
		frappe.db.set_value("Room", self.rooms[PROP_A], "occupancy_status", "Vacant")
		res = self.booking()
		api.upload_id_document(res.name, _picture(20))
		self.arrive(res)
		self.assertEqual(self.on_profile(), 20)

	def test_the_next_stay_may_start_the_day_the_last_one_ends(self):
		make_reservation(PROP_B, self.types[PROP_B], d(2), d(4), "Confirmed", room=self.rooms[PROP_B], guest=self.guest)
		res = self.booking()
		api.upload_id_document(res.name, _picture(20))
		self.arrive(res)
		self.assertEqual(self.on_profile(), 20)

	def test_a_replaced_profile_picture_stays_with_the_stay_it_was_taken_on(self):
		old = self.past_stay()
		frappe.db.set_value("Reservation", old.name, {
			"actual_check_in": "2026-05-01 14:00", "actual_check_out": "2026-05-03 11:00"})
		self.profile_picture(20, saved="2026-05-02 09:00")
		res = self.booking()
		api.upload_id_document(res.name, _picture(200))
		self.arrive(res)
		self.assertEqual((self.on_profile(), self.on_stay(old)), (200, 20))

	def test_replacing_it_on_the_profile_page_keeps_the_stay_its_picture(self):
		res = self.arrive(self.booking())
		self.profile_picture(20)  # added on the profile while the guest is in house
		frappe.db.set_value("Reservation", res.name, "actual_check_in", now_datetime())
		self.profile_picture(200)
		self.assertEqual((self.on_profile(), self.on_stay(res)), (200, 20))

	def test_saving_the_booking_again_does_not_lose_the_picture(self):
		self.profile_picture(20)
		self.arrive(self.booking()).save(ignore_permissions=True)
		res = frappe.get_last_doc("Reservation", {"guest": self.guest})
		self.assertEqual(self.on_stay(res), 20)

	def test_a_property_that_discards_ids_carries_nothing(self):
		make_property(PROP_A, business_date=TODAY, id_retention="Verify & Discard")
		res = self.booking()
		api.upload_id_document(res.name, _picture(20))
		self.arrive(res)
		self.assertIsNone(self.on_profile())

	def test_the_desk_can_check_in_with_a_picture(self):
		res = self.booking()
		desk = ensure_user("ut-carry-desk@kamra.local", ["Front Desk"])
		frappe.set_user(desk)  # nosemgrep: frappe-setuser -- test switches user; tearDown restores it
		api.upload_id_document(res.name, _picture(20))
		self.arrive(res)
		self.assertEqual(frappe.session.user, desk)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test switches user back
		self.assertEqual(self.on_profile(), 20)
		# the owner of a File may always open it, so the copy is nobody's
		self.assertEqual(frappe.db.get_value("File", {"attached_to_doctype": "Guest",
		                                              "attached_to_name": self.guest}, "owner"), "Administrator")

	def test_a_picture_that_cannot_be_carried_never_stops_a_check_in(self):
		res = self.booking()
		api.upload_id_document(res.name, _picture(20))
		with patch.object(id_carry, "_put", side_effect=RuntimeError("disk full")):
			self.arrive(res)
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "status"), "Checked In")
		self.assertEqual(self.on_stay(res), 20)
		self.assertTrue(frappe.db.exists("Error Log", {"method": ["like", f"%{res.name}%"]}))


class WhoseIdTestCase(_CarryCase):
	"""Two rooms at once: the desk is asked whose card it took, and only its
	Yes puts the picture on the profile."""

	def two_rooms(self):
		return self.booking(), self.booking(prop=PROP_B)

	def take(self, res, shade=20):
		return api.upload_id_document(res.name, _picture(shade))

	def test_one_room_is_not_asked(self):
		self.assertFalse(self.take(self.booking())["ask_own_id"])

	def test_two_rooms_ask_and_nothing_is_saved_until_the_answer(self):
		first, _second = self.two_rooms()
		self.assertTrue(self.take(first)["ask_own_id"])
		self.arrive(first)
		self.assertIsNone(self.on_profile())

	def test_yes_saves_it_and_the_other_room_finds_it(self):
		first, second = self.two_rooms()
		self.take(first)
		api.save_id_to_profile(first.name)
		self.assertEqual((self.on_profile(), self.on_stay(first), self.on_stay(second)), (20, 20, None))
		self.assertEqual(checkin.checkin_flow(second.name)["guest"]["id_picture"], "profile")
		self.arrive(first)
		self.arrive(second)
		self.assertEqual((self.on_profile(), self.on_stay(first), self.on_stay(second)), (20, 20, None))

	def test_yes_works_after_check_in_too(self):
		first, _second = self.two_rooms()
		self.arrive(first)
		self.assertTrue(self.take(first)["ask_own_id"])
		api.save_id_to_profile(first.name)
		self.assertEqual(self.on_profile(), 20)

	def test_it_says_when_another_picture_would_be_replaced(self):
		first, second = self.two_rooms()
		self.assertFalse(self.take(first)["replaces_id"])
		self.profile_picture(200)
		self.assertTrue(self.take(second)["replaces_id"])
		api.save_id_to_profile(second.name)
		self.assertEqual(self.on_profile(), 20)

	def test_the_picture_the_profile_already_has_is_not_asked_about(self):
		first, second = self.two_rooms()
		self.take(first)
		api.save_id_to_profile(first.name)
		self.assertFalse(self.take(second)["ask_own_id"])

	def test_twice_is_the_same_as_once(self):
		first, _second = self.two_rooms()
		self.take(first)
		api.save_id_to_profile(first.name)
		api.save_id_to_profile(first.name)
		self.assertEqual((self.on_profile(), self.on_stay(first)), (20, 20))

	def test_the_guests_own_id_stays_when_the_booking_moves(self):
		first, _second = self.two_rooms()
		self.take(first)
		api.save_id_to_profile(first.name)
		api.change_booking_guest(first.name, make_guest("UT Carry Other"))
		self.assertEqual((self.on_profile(), self.on_stay(first)), (20, None))

	def test_an_unchecked_online_picture_is_refused(self):
		first, _second = self.two_rooms()
		self.take(first)
		frappe.db.set_value("Reservation", first.name, {
			"id_document_source": "Guest", "precheckin_status": "Submitted"})
		with self.assertRaises(frappe.ValidationError):
			api.save_id_to_profile(first.name)
		self.assertIsNone(self.on_profile())

	def test_a_property_that_discards_ids_neither_asks_nor_saves(self):
		first, _second = self.two_rooms()
		frappe.db.set_value("Property", PROP_A, "id_retention", "Verify & Discard")
		self.assertFalse(self.take(first)["ask_own_id"])
		with self.assertRaises(frappe.ValidationError):
			api.save_id_to_profile(first.name)
		self.assertIsNone(self.on_profile())

	def test_a_booking_without_a_picture_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			api.save_id_to_profile(self.booking().name)


class OnlineCheckInTestCase(_CarryCase):
	def test_an_unchecked_online_picture_does_not_reach_the_profile(self):
		self.profile_picture(200, saved="2026-05-02 10:00")
		res, token = self.booking(), frappe.generate_hash(length=32)
		frappe.db.set_value("Reservation", res.name, "precheckin_token", token)
		public_api.precheckin_upload_id(token, _picture(20))
		frappe.db.set_value("Reservation", res.name, "precheckin_status", "Submitted")
		self.arrive(res)
		self.assertEqual((self.on_stay(res), self.on_profile()), (20, 200))
		api.verify_precheckin(res.name)
		self.assertEqual(self.on_profile(), 20)

	def test_one_checked_before_arrival_reaches_the_profile_at_check_in(self):
		res, token = self.booking(), frappe.generate_hash(length=32)
		frappe.db.set_value("Reservation", res.name, "precheckin_token", token)
		public_api.precheckin_upload_id(token, _picture(20))
		frappe.db.set_value("Reservation", res.name, "precheckin_status", "Submitted")
		api.verify_precheckin(res.name)
		self.arrive(res)
		self.assertEqual(self.on_profile(), 20)

	def test_a_picture_sent_online_after_check_in_waits_for_the_desk(self):
		res, token = self.arrive(self.booking()), frappe.generate_hash(length=32)
		frappe.db.set_value("Reservation", res.name, "precheckin_token", token)
		public_api.precheckin_upload_id(token, _picture(20))
		self.assertEqual((self.on_stay(res), self.on_profile()), (20, None))
		frappe.db.set_value("Reservation", res.name, "precheckin_status", "Submitted")
		api.verify_precheckin(res.name)
		self.assertEqual(self.on_profile(), 20)


class RegistrationCardTestCase(_CarryCase):
	def test_a_picture_taken_on_the_card_is_kept_on_that_stay_too(self):
		res = self.arrive(self.booking())
		api.upload_guest_document(self.guest, "id", _picture(20), reservation=res.name)
		self.assertEqual((self.on_profile(), self.on_stay(res)), (20, 20))

	def test_before_arrival_it_waits_for_the_check_in(self):
		res = self.booking()
		api.upload_guest_document(self.guest, "id", _picture(20), reservation=res.name)
		self.assertEqual((self.on_profile(), self.on_stay(res)), (20, None))
		self.arrive(res)
		self.assertEqual(self.on_stay(res), 20)

	def test_a_booking_that_moves_on_leaves_the_first_guest_their_picture(self):
		res = self.booking()
		api.upload_guest_document(self.guest, "id", _picture(20), reservation=res.name)
		api.change_booking_guest(res.name, guest=make_guest("UT Right One"))
		self.assertEqual((self.on_profile(), self.on_stay(res)), (20, None))

	def test_a_checked_out_stay_keeps_the_picture_it_had(self):
		res = self.booking()
		api.upload_id_document(res.name, _picture(20))
		self.leave(self.arrive(res))
		api.upload_guest_document(self.guest, "id", _picture(200), reservation=res.name)
		self.assertEqual((self.on_profile(), self.on_stay(res)), (200, 20))

	def test_a_checked_out_stay_without_one_is_filled(self):
		res = self.arrive(self.booking())
		self.leave(res)
		api.upload_guest_document(self.guest, "id", _picture(20), reservation=res.name)
		self.assertEqual(self.on_stay(res), 20)

	def test_an_address_proof_stays_on_the_profile_only(self):
		res = self.booking()
		api.upload_guest_document(self.guest, "address", _picture(20), reservation=res.name)
		self.assertIsNone(self.on_stay(res))

	def test_another_guests_stay_is_refused(self):
		res = self.booking(guest=make_guest("UT Someone Else"))
		with self.assertRaises(frappe.ValidationError):
			api.upload_guest_document(self.guest, "id", _picture(20), reservation=res.name)
		self.assertIsNone(self.on_profile())

	def test_an_old_card_shows_the_id_of_that_stay(self):
		first = self.booking()
		api.upload_id_document(first.name, _picture(20))
		self.leave(self.arrive(first))
		second = self.booking()
		api.upload_id_document(second.name, _picture(200))
		self.arrive(second)
		card = api.registration_card(first.name)
		self.assertEqual(card["guest"]["id_file"], frappe.db.get_value("Reservation", first.name, "id_document"))
		self.assertTrue(card["readiness"]["id_on_file"])


class DeletedOnABookingTestCase(_CarryCase):
	def test_deleting_it_on_the_booking_takes_it_off_the_profile(self):
		res = self.booking()
		api.upload_id_document(res.name, _picture(20))
		self.arrive(res)
		self.assertTrue(checkin.checkin_flow(res.name)["guest"]["id_on_profile"])
		api.remove_id_document(res.name)
		self.assertEqual((self.on_stay(res), self.on_profile()), (None, None))

	def test_another_picture_on_the_profile_stays(self):
		first = self.booking()
		api.upload_id_document(first.name, _picture(20))
		self.arrive(first)
		self.profile_picture(200)
		self.assertFalse(checkin.checkin_flow(first.name)["guest"]["id_on_profile"])
		api.remove_id_document(first.name)
		self.assertEqual((self.on_stay(first), self.on_profile()), (None, 200))

	def test_deleting_it_on_the_profile_leaves_the_stays(self):
		res = self.booking()
		api.upload_id_document(res.name, _picture(20))
		self.arrive(res)
		remove_guest_file(self.guest, "id")
		self.assertEqual((self.on_stay(res), self.on_profile()), (20, None))

	def wrong_guest(self, res):
		frappe.db.set_value("Reservation", res.name, "status", "Confirmed")  # the check-in was reversed
		api.change_booking_guest(res.name, guest=make_guest("UT Right One"))

	def test_the_wrong_guests_card_leaves_their_profile_when_the_booking_moves(self):
		res = self.booking()
		api.upload_id_document(res.name, _picture(20))
		self.arrive(res)
		self.wrong_guest(res)
		self.assertEqual((self.on_stay(res), self.on_profile()), (None, None))

	def test_an_id_the_profile_already_had_stays_when_the_booking_moves(self):
		self.profile_picture(20)
		res = self.arrive(self.booking())
		self.assertEqual(self.on_stay(res), 20)
		self.wrong_guest(res)
		self.assertEqual((self.on_stay(res), self.on_profile()), (None, 20))


class OneRuleEachTestCase(_CarryCase):
	"""PROP_B stores IDs, PROP_A verifies and discards them."""

	def setUp(self):
		super().setUp()
		frappe.db.set_value("Property", PROP_A, "id_retention", "Verify & Discard")
		self.waiting_stay = make_reservation(PROP_A, self.types[PROP_A], d(10), d(12), "Confirmed", guest=self.guest)

	def sent_online(self):
		url = public_api._save_id_image(self.guest, _picture(20))
		frappe.db.set_value("Guest", self.guest, "id_file", url)

	def test_a_picture_due_to_be_discarded_is_not_copied_to_another_stay(self):
		self.sent_online()
		res = self.booking(prop=PROP_B)
		self.arrive(res)
		self.assertEqual((self.on_profile(), self.on_stay(res)), (20, None))
		api._scrub_stay_ids(frappe.get_doc("Reservation", self.waiting_stay.name))
		self.assertEqual((self.on_profile(), self.on_stay(res)), (None, None))

	def test_nor_when_it_is_replaced_on_the_profile(self):
		res = self.arrive(self.booking(prop=PROP_B))
		frappe.db.set_value("Reservation", res.name, "actual_check_in", now_datetime())
		self.sent_online()
		public_api._save_id_image(self.guest, _picture(200))
		self.assertIsNone(self.on_stay(res))

	def test_once_that_stay_is_cancelled_the_picture_is_used_again(self):
		self.sent_online()
		frappe.db.set_value("Reservation", self.waiting_stay.name, "status", "Cancelled")
		res = self.arrive(self.booking(prop=PROP_B))
		self.assertEqual(self.on_stay(res), 20)


class SamePhotoTwiceTestCase(_CarryCase):
	"""One photo is both the ID and the address proof: deleting the ID leaves the other."""

	def setUp(self):
		super().setUp()
		self.res = self.booking()
		api.upload_id_document(self.res.name, _picture(20))
		self.arrive(self.res)
		save_guest_file(self.guest, "address", _picture(20))
		self.assertEqual(*frappe.db.get_value("Guest", self.guest, ["id_file", "address_proof_file"]))

	def left(self):
		return self.on_profile(), self.shown("Guest", self.guest, "address_proof_file")

	def test_deleted_on_the_booking(self):
		api.remove_id_document(self.res.name)
		self.assertEqual(self.left(), (None, 20))

	def test_deleted_on_the_profile(self):
		remove_guest_file(self.guest, "id")
		self.assertEqual(self.left(), (None, 20))

	def test_deleted_from_all_stays(self):
		remove_all_id_pictures(self.guest)
		self.assertEqual(self.left(), (None, 20))

	def test_an_older_upload_that_recorded_only_its_address_still_goes(self):
		remove_guest_file(self.guest, "address")
		frappe.db.set_value("File", {"attached_to_doctype": "Guest", "attached_to_name": self.guest},
		                    "attached_to_field", None)
		remove_guest_file(self.guest, "id")
		self.assertFalse(frappe.db.exists("File", {"attached_to_name": self.guest}))


class DeleteFromAllStaysTestCase(_CarryCase):
	def setUp(self):
		super().setUp()
		self.old = self.booking()
		api.upload_id_document(self.old.name, _picture(20))
		self.leave(self.arrive(self.old))
		self.now = self.booking()
		api.upload_id_document(self.now.name, _picture(200))
		self.arrive(self.now)

	def test_it_goes_from_the_profile_and_every_stay(self):
		self.assertEqual(remove_all_id_pictures(self.guest), {"ok": True, "stays": 2})
		self.assertEqual((self.on_profile(), self.on_stay(self.old), self.on_stay(self.now)), (None, None, None))
		self.assertFalse(frappe.db.exists("File", {"attached_to_name": ["in", [
			self.guest, self.old.name, self.now.name]]}))
		# deleted by hand, not "discarded at checkout"
		self.assertFalse(frappe.db.get_value("Reservation", self.old.name, "id_document_discarded"))

	def test_everything_else_stays(self):
		save_guest_file(self.guest, "photo", _picture(60))
		save_guest_file(self.guest, "address", _picture(90))
		frappe.db.set_value("Guest", self.guest, "id_number", "P1234567")
		row = api.update_occupants(self.now.name, [{"full_name": "UT Extra", "age": 30}])["rows"][0]["row"]
		api.upload_occupant_id(self.now.name, row, _picture(120))
		remove_all_id_pictures(self.guest)
		self.assertEqual(self.shown("Guest", self.guest, "photo"), 60)
		self.assertEqual(self.shown("Guest", self.guest, "address_proof_file"), 90)
		self.assertEqual(frappe.db.get_value("Guest", self.guest, "id_number"), "P1234567")
		self.assertTrue(api.occupant_picture(self.now.name, row, "id")["data"])

	def test_the_profile_says_how_many_stays_hold_one(self):
		self.assertEqual({k: guest_documents(self.guest)["id"][k] for k in ("scans", "scan_in_house")},
		                 {"scans": 2, "scan_in_house": True})
		remove_all_id_pictures(self.guest)
		self.assertEqual({k: guest_documents(self.guest)["id"][k] for k in ("scans", "scan_in_house")},
		                 {"scans": 0, "scan_in_house": False})

	def test_the_desk_may_not(self):
		frappe.set_user(ensure_user("ut-carry-desk@kamra.local", ["Front Desk"]))  # nosemgrep: frappe-setuser -- test switches user; tearDown restores it
		with self.assertRaises(frappe.PermissionError):
			remove_all_id_pictures(self.guest)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test switches user back
		self.assertEqual(self.on_stay(self.old), 20)

	def test_not_while_a_stay_is_at_a_property_out_of_reach(self):
		self.past_stay(prop=PROP_B)
		with patch("kamra.guest_documents.restricted_properties", return_value={PROP_A}):
			with self.assertRaises(frappe.PermissionError):
				remove_all_id_pictures(self.guest)
		self.assertEqual(self.on_profile(), 200)

	def test_the_activity_log_says_who(self):
		remove_all_id_pictures(self.guest)
		self.assertTrue(frappe.db.exists("Agent Action Log", {
			"action_type": "guest_id_delete_all", "reference_name": self.guest, "owner": "Administrator"}))


class UpdateTestCase(_CarryCase):
	"""The one-time update for pictures saved before profile and stays shared one."""

	def test_a_profile_without_a_picture_gets_the_newest(self):
		self.past_stay("2026-10-02 10:00", 200, start=-10)
		self.past_stay("2026-05-02 10:00", 20)
		update_profiles()
		self.assertEqual(self.on_profile(), 200)

	def test_an_older_profile_picture_is_replaced(self):
		self.profile_picture(20, saved="2026-05-02 10:00")
		stay = self.past_stay("2026-10-02 10:00", 200)
		update_profiles()
		self.assertEqual((self.on_profile(), self.on_stay(stay)), (200, 200))

	def test_a_newer_profile_picture_stays(self):
		self.profile_picture(20, saved="2026-12-24 10:00")
		self.past_stay("2026-10-02 10:00", 200)
		update_profiles()
		self.assertEqual(self.on_profile(), 20)

	def test_a_picture_of_unknown_date_replaces_nothing(self):
		self.profile_picture(20, saved="2026-05-02 10:00")
		self.past_stay(None, 200)
		update_profiles()
		self.assertEqual(self.on_profile(), 20)

	def test_only_stays_the_guest_turned_up_for_count(self):
		self.past_stay("2026-10-02 10:00", 200, status="Cancelled")
		self.past_stay("2026-10-02 10:00", 90, status="Confirmed", start=5)
		update_profiles()
		self.assertIsNone(self.on_profile())

	def test_a_property_that_discards_ids_is_left_alone(self):
		self.past_stay("2026-10-02 10:00", 200)
		frappe.db.set_value("Property", PROP_A, "id_retention", "Verify & Discard")
		update_profiles()
		self.assertIsNone(self.on_profile())

	def test_two_rooms_at_once_are_left_alone(self):
		self.past_stay("2026-10-02 10:00", 200)
		self.past_stay("2026-10-02 10:05", 90, prop=PROP_B)
		self.past_stay("2026-05-02 10:00", 20, start=-90)
		update_profiles()
		self.assertEqual(self.on_profile(), 20)

	def test_an_unchecked_online_picture_is_left_alone(self):
		stay = self.past_stay("2026-10-02 10:00", 200)
		frappe.db.set_value("Reservation", stay.name, {"id_document_source": "Guest", "precheckin_status": "Submitted"})
		update_profiles()
		self.assertIsNone(self.on_profile())

	def test_twice_is_the_same_as_once(self):
		self.past_stay("2026-10-02 10:00", 200)
		update_profiles()
		files = frappe.db.count("File")
		update_profiles()
		self.assertEqual((frappe.db.count("File"), self.on_profile()), (files, 200))

	def test_one_bad_picture_does_not_stop_the_rest(self):
		other = make_guest("UT Carry Other")
		self.past_stay("2026-10-02 10:00", 200)
		self.past_stay("2026-10-02 10:00", 90, guest=other, start=-20)
		put = id_carry._put

		def flaky(source, doctype, name, field):
			if name == self.guest:
				raise OSError("gone")
			return put(source, doctype, name, field)
		with patch.object(id_carry, "_put", side_effect=flaky):
			update_profiles()
		self.assertEqual((self.on_profile(), self.on_profile(other)), (None, 90))
