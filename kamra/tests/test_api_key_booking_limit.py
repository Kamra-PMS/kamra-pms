"""public_api.book: the per-IP hourly limits (10 calls, 10 rooms) can be
lifted, per property, for a partner calling with an API key - a booking
site posts every guest's booking from one server IP."""

from __future__ import annotations

from unittest.mock import patch

import frappe

from kamra import settings
from kamra.public_api import (
	BOOK_CALLS_PER_HOUR, _book_call_limit, _check_booking_room_rate_limit,
)
from kamra.tests.audit_fixtures import PROP_A, PROP_B, AuditTestCase, make_property
from kamra.tests.test_billing_approvals_split import set_setting

PARTNER = "ut-api-partner@example.com"
OTHER = "ut-api-other@example.com"


def _user(email: str, prop: str) -> None:
	if not frappe.db.exists("User", email):
		frappe.get_doc({"doctype": "User", "email": email, "first_name": "UT",
		                "user_type": "System User", "send_welcome_email": 0,
		                "roles": [{"role": "Kamra Agent"}]}).insert(ignore_permissions=True)
	frappe.get_doc({"doctype": "User Permission", "user": email, "allow": "Property",
	                "for_value": prop}).insert(ignore_permissions=True)


def _unbind_request() -> None:
	try:
		del frappe.local.request
	except AttributeError:
		pass  # no request bound


class ApiKeyBookingLimitTestCase(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		make_property(PROP_A)
		make_property(PROP_B)
		_user(PARTNER, PROP_A)
		_user(OTHER, PROP_B)
		ip = getattr(frappe.local, "request_ip", None) or "127.0.0.1"
		room_key = f"kamra:rate_limit:book_rooms:{ip}"
		frappe.cache().delete_value(room_key)
		self.addCleanup(frappe.cache().delete_value, room_key)
		self.addCleanup(settings.clear_cache, PROP_A)
		# an HTTP request is bound; call_as decides the Authorization header
		frappe.local.request = object()
		self.addCleanup(_unbind_request)

	def allow(self, on: int):
		set_setting(PROP_A, "api_key_skips_booking_limit", on)
		settings.clear_cache(PROP_A)

	def call_as(self, user: str, header: str | None = "token k:s"):
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- test fixture
		frappe.form_dict.property = PROP_A
		self._stack.enter_context(patch("frappe.get_request_header", return_value=header))

	def rooms_refused_after(self) -> int:
		"""How many single-room bookings pass before the room counter refuses."""
		for n in range(1, 16):
			try:
				_check_booking_room_rate_limit(1, PROP_A)
			except frappe.TooManyRequestsError:
				return n - 1
		return 15

	def test_off_by_default_partner_is_counted(self):
		self.call_as(PARTNER)
		self.assertEqual(_book_call_limit(), BOOK_CALLS_PER_HOUR)
		self.assertEqual(self.rooms_refused_after(), 10)

	def test_on_partner_with_key_is_not_counted(self):
		self.allow(1)
		self.call_as(PARTNER)
		self.assertGreater(_book_call_limit(), 1000)
		self.assertEqual(self.rooms_refused_after(), 15)

	def test_on_still_counts_guests_and_browser_sessions(self):
		self.allow(1)
		self.call_as("Guest")
		self.assertEqual(_book_call_limit(), BOOK_CALLS_PER_HOUR)
		self.call_as(PARTNER, header=None)  # logged in through the browser, no key
		self.assertEqual(_book_call_limit(), BOOK_CALLS_PER_HOUR)
		self.assertEqual(self.rooms_refused_after(), 10)

	def test_on_key_for_another_property_is_counted(self):
		self.allow(1)
		self.call_as(OTHER)
		self.assertEqual(_book_call_limit(), BOOK_CALLS_PER_HOUR)
		self.assertEqual(self.rooms_refused_after(), 10)
