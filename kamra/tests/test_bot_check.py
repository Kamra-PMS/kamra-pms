"""Optional Turnstile check on public bookings (#1085)."""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from kamra.tests.audit_fixtures import AuditTestCase, make_property, make_room_type


PROP = "UT Bot Check"


class BotCheckTestCase(AuditTestCase):
	properties = (PROP,)

	def setUp(self):
		super().setUp()
		frappe.local.lang = "en"
		make_property(PROP, booking_engine_enabled=1)
		self.rt = make_room_type(PROP, "STD")
		frappe.get_doc({"doctype": "Room", "property": PROP,
		                "room_type": self.rt, "room_number": "101"}).insert(ignore_permissions=True)
		self.ci, self.co = add_days(nowdate(), 4), add_days(nowdate(), 6)

	def _enable(self, secret="test-secret"):
		from kamra.bot_check import set_secret
		from kamra.settings import write_kv, clear_cache
		write_kv(PROP, "bot_check_enabled", 1)
		write_kv(PROP, "bot_check_site_key", "site-key")
		write_kv(PROP, "bot_check_provider", "Turnstile")
		write_kv(PROP, "bot_check_mode", "Managed")
		set_secret(PROP, secret)
		clear_cache(PROP)

	def _book(self, **kw):
		from kamra.public_api import book
		args = dict(property=PROP, room_type=self.rt, check_in_date=self.ci,
		            check_out_date=self.co, guest_name="Ada Guest",
		            phone="+15550001111", adults=1)
		args.update(kw)
		return book(**args)

	def test_showcase_never_returns_the_secret(self):
		from kamra.public_api import showcase
		self._enable()
		shown = showcase(PROP)["bot_check"]
		self.assertTrue(shown["enabled"])
		self.assertEqual(shown["site_key"], "site-key")
		self.assertNotIn("secret", shown)
		self.assertNotIn("test-secret", str(shown))

	def test_staff_booking_skips_the_check(self):
		self._enable()
		out = self._book()
		self.assertTrue(out.get("reservation"))

	def test_guest_without_a_token_is_refused_and_nothing_is_booked(self):
		from kamra.authz import act_as
		self._enable()
		with act_as("Guest"), self.assertRaises(frappe.ValidationError):
			self._book()
		self.assertFalse(frappe.db.exists("Reservation", {"property": PROP}))

	def test_guest_with_a_good_token_books(self):
		from kamra.authz import act_as
		self._enable()
		with act_as("Guest"), patch("kamra.bot_check._verify_turnstile", return_value=(True, "ok")) as verify:
			out = self._book(bot_check_token="ok-token")
		verify.assert_called_once()
		self.assertTrue(out.get("reservation"))

	def test_a_rejected_token_does_not_create_a_booking(self):
		from kamra.authz import act_as
		self._enable()
		with act_as("Guest"), patch("kamra.bot_check._verify_turnstile", return_value=(False, "rejected")) as verify:
			with self.assertRaises(frappe.ValidationError):
				self._book(bot_check_token="bad-token")
		verify.assert_called_once()
		self.assertFalse(frappe.db.exists("Reservation", {"property": PROP}))

	def test_search_stay_is_not_gated(self):
		from kamra.authz import act_as
		from kamra.public_api import search_stay
		self._enable()
		with act_as("Guest"):
			rows = search_stay(PROP, self.ci, self.co, 1, 0)
		self.assertTrue(rows)

	def test_settings_hide_the_secret(self):
		from kamra.settings import save_settings, settings_schema
		save_settings(PROP, "booking-engine", {
			"bot_check_enabled": 1,
			"bot_check_site_key": "site-key",
			"bot_check_secret": "super-secret",
		})
		page = next(m for m in settings_schema(PROP)["modules"] if m["id"] == "booking-engine")
		self.assertEqual(page["values"]["bot_check_secret"], "********")
		self.assertNotIn("super-secret", str(page["values"]))
		from kamra.bot_check import _secret
		self.assertEqual(_secret(PROP), "super-secret")
