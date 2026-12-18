"""A room check can ring housekeeping phones: web push once a minute until
someone takes the room, ten times at most, then the front desk is told
(kamra.push, kamra.room_alerts)."""

from __future__ import annotations

import base64
import json
import os
import time
from contextlib import contextmanager
from unittest.mock import patch

import frappe
import jwt
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from frappe.utils import add_to_date, now_datetime
from frappe.utils.password import get_decrypted_password

from kamra import api, push, room_alerts
from kamra import room_assets as ra
from kamra.settings import save_settings
from kamra.tests.audit_fixtures import PROP_A, PROP_B, d, ensure_user, make_property
from kamra.tests.test_room_assets import RoomAssetsTestCase

SUB = "Kamra Push Subscription"


def b64(raw: bytes) -> str:
	return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
	return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Phone:
	"""What a browser holds: its own key pair and secret, and an address."""

	def __init__(self, name: str, host: str = "fcm.googleapis.com"):
		self.key = ec.generate_private_key(ec.SECP256R1())
		self.public = self.key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
		self.auth = os.urandom(16)
		self.endpoint = f"https://{host}/fcm/send/{name}-{b64(os.urandom(9))}"

	def subscribe(self):
		push.subscribe(self.endpoint, b64(self.public), b64(self.auth))

	def read(self, body: bytes) -> dict:
		"""RFC 8291, the receiving end."""
		salt, key_len = body[:16], body[20]
		sender = body[21:21 + key_len]
		shared = self.key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender))

		def derive(length, secret, salt_, info):
			return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt_, info=info).derive(secret)

		ikm = derive(32, shared, self.auth, b"WebPush: info\x00" + self.public + sender)
		cek = derive(16, ikm, salt, b"Content-Encoding: aes128gcm\x00")
		nonce = derive(12, ikm, salt, b"Content-Encoding: nonce\x00")
		plain = AESGCM(cek).decrypt(nonce, body[21 + key_len:], None)
		assert plain.endswith(b"\x02"), "one final record"
		return json.loads(plain[:-1])


class PushService:
	"""Stands in for Google, Apple and Mozilla: keeps what was posted."""

	def __init__(self):
		self.sent = []
		self.answers = {}

	def __call__(self, url, data, headers):
		answer = self.answers.get(url, 201)
		if isinstance(answer, Exception):
			raise answer
		self.sent.append((url, data, headers))
		return answer

	def to(self):
		return sorted(url for url, _, _ in self.sent)


@contextmanager
def as_user(user: str):
	before = frappe.session.user
	frappe.set_user(user)  # nosemgrep: frappe-setuser -- test
	try:
		yield
	finally:
		frappe.set_user(before)  # nosemgrep: frappe-setuser -- test


class TestPush(RoomAssetsTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.delete(SUB)  # phones already on this site would be rung too
		self.service = PushService()
		self._stack.enter_context(patch.object(push, "_post", self.service))
		self.hk = ensure_user("ut-push-hk@example.test", ["Housekeeping"])
		self.hk2 = ensure_user("ut-push-hk2@example.test", ["Housekeeping"])

	def test_encrypts_as_the_rfc_8291_example(self):
		sender = ec.derive_private_key(
			int.from_bytes(unb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
		out = push.encrypt(
			b"When I grow up, I want to be a watermelon",
			"BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
			"BTBZMqHH6r4Tts7J_aSIgg", salt=unb64("DGv6ra1nlYgDCS1FRnbzlw"), sender=sender)
		self.assertEqual(
			b64(out),
			"DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6Tl"
			"zAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")

	def test_signs_for_the_push_service_it_posts_to(self):
		header = push.vapid_header("https://web.push.apple.com/abc/def")
		self.assertTrue(header.startswith("vapid t="))
		token, key = header[len("vapid t="):].split(", k=")
		self.assertEqual(key, push.public_key())
		public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(key))
		claims = jwt.decode(token, public, algorithms=["ES256"], audience="https://web.push.apple.com")
		self.assertLessEqual(claims["exp"] - time.time(), 24 * 3600)
		self.assertRegex(claims["sub"], r"^(mailto:|https:)")

	def test_the_key_stays_the_same(self):
		self.assertEqual(push.public_key(), push.public_key())
		self.assertEqual(len(unb64(push.public_key())), 65)

	def test_only_real_push_services_are_accepted(self):
		for url in ("https://fcm.googleapis.com/fcm/send/a",
		            "https://updates.push.services.mozilla.com/wpush/v2/a",
		            "https://web.push.apple.com/a",
		            "https://wns2-bl2p.notify.windows.com/w/?token=a"):
			self.assertTrue(push.allowed_endpoint(url), url)
		for url in ("http://fcm.googleapis.com/a", "https://fcm.googleapis.com.evil.test/a",
		            "https://evilfcm.googleapis.com/a", "https://127.0.0.1/a", "https://localhost/a",
		            "https://me@fcm.googleapis.com/a", "https://fcm.googleapis.com:8443/a",
		            "https://evil.test\\@fcm.googleapis.com/a", ""):
			self.assertFalse(push.allowed_endpoint(url), url)

	def test_a_phone_belongs_to_whoever_signed_in_last(self):
		phone = Phone("shared")
		with as_user(self.hk):
			phone.subscribe()
		with as_user(self.hk2):
			phone.subscribe()
		self.assertEqual(frappe.get_all(SUB, pluck="user"), [self.hk2])

	def test_only_your_own_phone_can_be_removed(self):
		phone = Phone("mine")
		with as_user(self.hk):
			phone.subscribe()
		with as_user(self.hk2):
			push.unsubscribe(phone.endpoint)
		self.assertEqual(frappe.db.count(SUB), 1)
		with as_user(self.hk):
			push.unsubscribe(phone.endpoint)
		self.assertEqual(frappe.db.count(SUB), 0)

	def test_refuses_an_address_or_keys_that_are_not_a_phone(self):
		phone = Phone("x")
		for args in (("https://evil.test/a", b64(phone.public), b64(phone.auth)),
		             (phone.endpoint, b64(b"short"), b64(phone.auth)),
		             (phone.endpoint, b64(phone.public), b64(b"short")),
		             (phone.endpoint, "%%%", b64(phone.auth))):
			with self.assertRaises(frappe.ValidationError):
				push.subscribe(*args)
		self.assertEqual(frappe.db.count(SUB), 0)

	def test_needs_the_right_to_do_housekeeping(self):
		finance = ensure_user("ut-push-fin@example.test", ["Finance"])
		with as_user(finance), self.assertRaises(frappe.PermissionError):
			Phone("no").subscribe()

	def test_a_staff_account_with_a_phone_can_still_be_deleted(self):
		leaver = ensure_user("ut-push-leaver@example.test", ["Housekeeping"])
		with as_user(leaver):
			Phone("leaver").subscribe()
		frappe.delete_doc("User", leaver, ignore_permissions=True)
		self.assertEqual(frappe.db.count(SUB, {"user": leaver}), 0)

	def secrets(self) -> int:
		"""Phone secrets kept encrypted on this site."""
		return frappe.db.sql("select count(*) from `__Auth` where doctype=%s", SUB)[0][0]

	def test_the_secret_is_kept_encrypted_and_not_in_the_row(self):
		phone = Phone("sealed")
		with as_user(self.hk):
			phone.subscribe()
		name = frappe.db.get_value(SUB, {"endpoint": phone.endpoint})
		self.assertNotEqual(frappe.db.get_value(SUB, name, "auth_secret"), b64(phone.auth))
		self.assertEqual(get_decrypted_password(SUB, name, "auth_secret"), b64(phone.auth))

	def test_no_secret_is_left_behind_when_a_phone_goes(self):
		gone, mine, leaver_phone = Phone("gone"), Phone("mine"), Phone("leaver")
		leaver = ensure_user("ut-push-leaver2@example.test", ["Housekeeping"])
		with as_user(self.hk):
			gone.subscribe()
			mine.subscribe()
		with as_user(leaver):
			leaver_phone.subscribe()
		self.assertEqual(self.secrets(), 3)
		with as_user(self.hk):
			push.unsubscribe(mine.endpoint)
		self.assertEqual(self.secrets(), 2)
		self.service.answers[gone.endpoint] = 410
		row = frappe.get_all(SUB, filters={"endpoint": gone.endpoint}, fields=["name", "endpoint", "p256dh"])[0]
		push.send(row, {"title": "a"})
		self.assertEqual(self.secrets(), 1)
		frappe.delete_doc("User", leaver, ignore_permissions=True)
		self.assertEqual(self.secrets(), 0)

	def test_a_user_keeps_their_five_newest_phones(self):
		phones, other = [Phone(f"p{i}") for i in range(6)], Phone("other")
		with as_user(self.hk2):
			other.subscribe()
		with as_user(self.hk):
			for phone in phones:
				phone.subscribe()
		self.assertEqual(sorted(frappe.get_all(SUB, filters={"user": self.hk}, pluck="endpoint")),
		                 sorted(p.endpoint for p in phones[1:]))  # the oldest went
		self.assertEqual(frappe.get_all(SUB, filters={"user": self.hk2}, pluck="endpoint"), [other.endpoint])
		self.assertEqual(self.secrets(), 6)  # five and the other person's: the dropped one took its secret along

	def test_a_phone_in_use_is_not_the_one_dropped(self):
		phones = [Phone(f"q{i}") for i in range(5)]
		with as_user(self.hk):
			for phone in phones:
				phone.subscribe()
			phones[0].subscribe()  # opened again: now the newest
			Phone("sixth").subscribe()
		left = frappe.get_all(SUB, filters={"user": self.hk}, pluck="endpoint")
		self.assertEqual(len(left), 5)
		self.assertIn(phones[0].endpoint, left)
		self.assertNotIn(phones[1].endpoint, left)

	def test_a_phone_signed_in_by_someone_else_is_replaced_not_re_pointed(self):
		phone = Phone("handed")
		with as_user(self.hk):
			phone.subscribe()
		with as_user(self.hk2):
			phone.subscribe()
		row = frappe.db.get_value(SUB, {"endpoint": phone.endpoint}, ["user", "owner"], as_dict=True)
		self.assertEqual((row.user, row.owner), (self.hk2, self.hk2))  # a new row, not the old one with a new name on it
		self.assertEqual(frappe.db.count(SUB), 1)
		self.assertEqual(self.secrets(), 1)

	def test_the_patch_seals_the_secrets_of_phones_saved_before(self):
		from kamra.patches.v48 import encrypt_push_auth_secrets
		phone = Phone("old")
		with as_user(self.hk):
			phone.subscribe()
		name = frappe.db.get_value(SUB, {"endpoint": phone.endpoint})
		# as a phone saved while the secret was a plain field: the value in the row, nothing in __Auth
		frappe.db.sql("delete from `__Auth` where doctype=%s and name=%s", (SUB, name))
		frappe.db.sql("update `tabKamra Push Subscription` set auth_secret=%s where name=%s", (b64(phone.auth), name))
		encrypt_push_auth_secrets.execute()
		self.assertEqual(get_decrypted_password(SUB, name, "auth_secret"), b64(phone.auth))
		self.assertNotEqual(frappe.db.get_value(SUB, name, "auth_secret"), b64(phone.auth))
		encrypt_push_auth_secrets.execute()  # safe to run again
		self.assertEqual(get_decrypted_password(SUB, name, "auth_secret"), b64(phone.auth))

	def test_send_drops_a_phone_the_service_forgot(self):
		phone = Phone("gone")
		phone.subscribe()
		row = frappe.get_all(SUB, fields=["name", "endpoint", "p256dh"])[0]
		self.service.answers[phone.endpoint] = 500
		self.assertFalse(push.send(row, {"title": "a"}))
		self.assertEqual(frappe.db.count(SUB), 1)
		self.service.answers[phone.endpoint] = TimeoutError("slow")
		self.assertFalse(push.send(row, {"title": "a"}))
		self.service.answers[phone.endpoint] = 410
		self.assertFalse(push.send(row, {"title": "a"}))
		self.assertEqual(frappe.db.count(SUB), 0)


class TestRoomAlerts(RoomAssetsTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		self.imported()
		self.res = self.check_in().name
		make_property(PROP_B)
		save_settings(PROP_A, "housekeeping",
		              {"hk_room_check_before_checkout": 1, "hk_room_check_alerts": 1})
		frappe.db.delete(SUB)
		# ring_due rings every waiting room on the site
		frappe.db.delete("Housekeeping Task", {"task_type": "Room Check"})
		self.service = PushService()
		self._stack.enter_context(patch.object(push, "_post", self.service))

		def run_now(method, **kwargs):
			if method == "kamra.room_alerts.ring":
				room_alerts.ring(**{k: v for k, v in kwargs.items() if k in ("task", "skip_gap")})

		self._stack.enter_context(patch.object(frappe, "enqueue", run_now))
		self.hk = ensure_user("ut-push-hk@example.test", ["Housekeeping"])
		self.hk2 = ensure_user("ut-push-hk2@example.test", ["Housekeeping"])
		self.elsewhere = ensure_user("ut-push-other@example.test", ["Housekeeping"])
		frappe.permissions.add_user_permission("Property", PROP_B, self.elsewhere,
		                                       ignore_permissions=True)
		self.phone, self.phone2, self.away = Phone("one"), Phone("two"), Phone("away")
		for user, phone in ((self.hk, self.phone), (self.hk2, self.phone2), (self.elsewhere, self.away)):
			with as_user(user):
				phone.subscribe()

	def ask(self):
		return ra.request_room_check(self.res)["task"]

	def both(self):
		return sorted([self.phone.endpoint, self.phone2.endpoint])

	def a_minute_later(self, task):
		last = frappe.db.get_value("Housekeeping Task", task, "last_alert_at")
		if last:
			frappe.db.set_value("Housekeeping Task", task, "last_alert_at",
			                    add_to_date(now_datetime(), seconds=-61), update_modified=False)
		self.service.sent.clear()
		room_alerts.ring_due()

	def state(self):
		return ra.stay_asset_check(self.res)["request"]["alerts"]

	def told(self):
		return frappe.get_all("Kamra Notification", pluck="subject", filters={
			"property": PROP_A, "module": "front-desk", "subject": ("like", "No answer%")})

	def test_the_timer_runs_it_every_minute(self):
		from kamra import hooks
		self.assertIn("kamra.room_alerts.ring_due", hooks.scheduler_events["cron"]["* * * * *"])

	def test_off_by_default(self):
		save_settings(PROP_A, "housekeeping", {"hk_room_check_alerts": 0})
		self.ask()
		self.assertEqual(self.service.sent, [])
		self.assertIsNone(self.state())

	def test_asking_alerts_at_once_and_only_this_property(self):
		self.ask()
		self.assertEqual(self.service.to(), self.both())
		self.assertEqual(self.state(), {"sent": 1, "of": 10, "phones": 2, "unanswered": False})
		url, body, headers = next(s for s in self.service.sent if s[0] == self.phone.endpoint)
		message = self.phone.read(body)
		self.assertEqual(message["title"], "Room 101 needs a check")
		self.assertEqual(message["url"], "/kamra/hk")
		self.assertNotIn(frappe.db.get_value("Reservation", self.res, "guest_name"), json.dumps(message))
		self.assertEqual(headers["Urgency"], "high")
		self.assertLessEqual(len(headers["Topic"]), 32)

	def test_the_next_one_waits_a_minute(self):
		task = self.ask()
		self.service.sent.clear()
		room_alerts.ring_due()
		self.assertEqual(self.service.sent, [])
		self.a_minute_later(task)
		self.assertEqual(self.service.to(), self.both())
		self.assertEqual(self.state()["sent"], 2)

	def test_asking_again_while_ringing_sends_nothing_more(self):
		self.ask()
		self.service.sent.clear()
		self.ask()
		self.assertEqual(self.service.sent, [])

	def test_taking_the_room_stops_it(self):
		task = self.ask()
		with as_user(self.hk):
			api.hk_claim_task(task)
		self.a_minute_later(task)
		self.assertEqual(self.service.sent, [])

	def test_counting_the_room_stops_it(self):
		task = self.ask()
		ra.record_room_count(self.r101, {i: q for i, q in ra._quantities(PROP_A)[self.r101].items() if q})
		self.a_minute_later(task)
		self.assertEqual(self.service.sent, [])

	def test_switching_the_alerts_off_stops_it(self):
		task = self.ask()
		save_settings(PROP_A, "housekeeping", {"hk_room_check_alerts": 0})
		self.a_minute_later(task)
		self.assertEqual(self.service.sent, [])

	def test_ten_unanswered_then_the_desk_is_told_once(self):
		task = self.ask()
		for _ in range(9):
			self.a_minute_later(task)
			self.assertEqual(len(self.service.sent), 2)
		self.assertEqual(self.state()["sent"], 10)
		self.assertEqual(self.told(), [])
		self.a_minute_later(task)
		self.assertEqual(self.service.sent, [])
		self.assertEqual(self.told(), ["No answer from housekeeping - Room 101 is waiting for a check"])
		self.assertTrue(self.state()["unanswered"])
		self.a_minute_later(task)
		self.assertEqual(len(self.told()), 1)

	def test_asking_after_giving_up_starts_over(self):
		task = self.ask()
		for _ in range(10):
			self.a_minute_later(task)
		self.service.sent.clear()
		self.ask()
		self.assertEqual(self.service.to(), self.both())
		self.assertEqual(self.state(), {"sent": 1, "of": 10, "phones": 2, "unanswered": False})

	def test_a_room_given_to_one_person_rings_only_them(self):
		task = self.ask()
		api.hk_assign_task(task, self.hk)
		self.a_minute_later(task)
		self.assertEqual(self.service.to(), [self.phone.endpoint])
		self.assertEqual(self.state()["sent"], 3)  # asked 1, given to them 2, a minute later 3

	def test_a_room_given_to_someone_rings_them_at_once(self):
		task = self.ask()
		self.service.sent.clear()
		api.hk_assign_task(task, self.hk)  # the last ring was a moment ago, and no timer run has come
		self.assertEqual(self.service.to(), [self.phone.endpoint])
		self.assertEqual(self.state()["sent"], 2)

	def test_a_room_given_to_someone_keeps_the_count(self):
		task = self.ask()
		self.a_minute_later(task)
		self.a_minute_later(task)
		self.assertEqual(self.state()["sent"], 3)
		api.hk_assign_task(task, self.hk)
		self.assertEqual(self.state()["sent"], 4)  # one more try for them, not back to nothing

	def test_giving_it_to_another_person_rings_the_new_one_and_counts_it(self):
		task = self.ask()
		api.hk_assign_task(task, self.hk)
		self.service.sent.clear()
		api.hk_assign_task(task, self.hk2)
		self.assertEqual(self.service.to(), [self.phone2.endpoint])
		self.assertEqual(self.state()["sent"], 3)

	def test_a_room_given_to_someone_after_giving_up_does_not_start_over(self):
		task = self.ask()
		for _ in range(10):
			self.a_minute_later(task)
		self.assertEqual(self.state(), {"sent": 10, "of": 10, "phones": 2, "unanswered": True})
		self.service.sent.clear()
		api.hk_assign_task(task, self.hk)
		self.a_minute_later(task)
		self.assertEqual(self.service.sent, [])
		self.assertEqual(self.state(), {"sent": 10, "of": 10, "phones": 1, "unanswered": True})
		self.assertEqual(len(self.told()), 1)  # the desk is not told a second time

	def test_a_room_given_to_someone_when_the_ten_are_used_tells_the_desk_and_rings_no_one(self):
		task = self.ask()
		for _ in range(9):
			self.a_minute_later(task)
		self.assertEqual(self.state()["sent"], 10)
		self.assertEqual(self.told(), [])
		self.service.sent.clear()
		api.hk_assign_task(task, self.hk)
		self.assertEqual(self.service.sent, [])
		self.assertEqual(self.state()["sent"], 10)
		self.assertTrue(self.state()["unanswered"])
		self.assertEqual(len(self.told()), 1)

	def test_a_room_given_to_someone_with_the_alerts_off_sends_nothing(self):
		task = self.ask()
		save_settings(PROP_A, "housekeeping", {"hk_room_check_alerts": 0})
		self.service.sent.clear()
		api.hk_assign_task(task, self.hk)
		self.assertEqual(self.service.sent, [])

	def test_a_supervisor_clearing_the_assignment_keeps_the_count(self):
		task = self.ask()
		self.a_minute_later(task)
		api.hk_assign_task(task, self.hk)
		self.assertEqual(self.state()["sent"], 3)
		api._hk_unassign_task(task)
		self.assertEqual(self.state()["sent"], 3)
		self.a_minute_later(task)
		self.assertEqual(self.service.to(), self.both())  # back in the pool: everyone is rung again
		self.assertEqual(self.state()["sent"], 4)

	def test_turning_it_down_rings_everyone_again(self):
		task = self.ask()
		with as_user(self.hk):
			api.hk_claim_task(task)
			api.hk_reject_task(task, "busy")
		self.a_minute_later(task)
		self.assertEqual(self.service.to(), self.both())

	def test_turning_it_down_after_giving_up_starts_a_fresh_ten(self):
		task = self.ask()
		for _ in range(10):
			self.a_minute_later(task)
		self.assertTrue(self.state()["unanswered"])
		with as_user(self.hk):
			api.hk_claim_task(task)
			api.hk_reject_task(task, "busy")
		self.assertEqual(self.state(), {"sent": 0, "of": 10, "phones": 2, "unanswered": False})
		self.a_minute_later(task)
		self.assertEqual(self.service.to(), self.both())
		self.assertEqual(self.state()["sent"], 1)

	def test_turning_down_a_room_given_to_you_starts_a_fresh_ten(self):
		task = self.ask()
		self.a_minute_later(task)
		api.hk_assign_task(task, self.hk)
		with as_user(self.hk):
			api.hk_reject_task(task, "busy")
		self.assertEqual(self.state()["sent"], 0)
		self.a_minute_later(task)
		self.assertEqual(self.service.to(), self.both())

	def test_with_no_phone_listening_no_try_is_used(self):
		frappe.db.delete(SUB)
		self.ask()
		self.assertEqual(self.state(), {"sent": 0, "of": 10, "phones": 0, "unanswered": False})

	def test_one_dead_phone_does_not_stop_the_others(self):
		self.service.answers[self.phone.endpoint] = ConnectionError("down")
		self.ask()
		self.assertEqual(self.service.to(), [self.phone2.endpoint])

	def test_a_guest_who_moves_starts_a_new_round_for_the_new_room(self):
		task = self.ask()
		self.a_minute_later(task)
		frappe.db.set_value("Reservation", self.res, "room", self.r102)
		self.service.sent.clear()
		ra.request_room_check(self.res)
		self.assertEqual(self.service.to(), self.both())
		self.assertEqual(self.phone.read(next(
			s[1] for s in self.service.sent if s[0] == self.phone.endpoint))["title"], "Room 102 needs a check")

	def test_a_room_move_rings_the_new_room_without_asking_again(self):
		task = self.ask()
		self.a_minute_later(task)
		frappe.db.set_value("Reservation", self.res, "room", self.r102)
		self.service.sent.clear()
		ra.follow_room_move(frappe.get_doc("Reservation", self.res))  # what move_reservation calls
		self.assertEqual(self.service.to(), self.both())
		self.assertEqual(self.phone.read(next(
			s[1] for s in self.service.sent if s[0] == self.phone.endpoint))["title"], "Room 102 needs a check")

	def test_auto_check_out_rings_once_and_not_every_run(self):
		self.assertTrue(ra.ask_if_waiting(self.res))
		self.assertEqual(self.service.to(), self.both())
		self.service.sent.clear()
		self.assertFalse(ra.ask_if_waiting(self.res))  # the next run finds it asked already
		self.assertEqual(self.service.sent, [])

	def test_a_group_request_rings_for_each_room(self):
		gb = frappe.get_doc({"doctype": "Group Booking", "property": PROP_A, "group_name": "Alert group",
		                     "check_in_date": d(-1), "check_out_date": d(1)}).insert(ignore_permissions=True)
		frappe.db.set_value("Reservation", self.res, "group_booking", gb.name)
		out = ra.group_room_checks(gb.name, [self.res])["results"]
		self.assertNotIn("error", out[0])
		self.assertEqual(self.service.to(), self.both())
