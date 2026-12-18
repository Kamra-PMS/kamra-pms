"""Guest search rate limits (#932): a guest keeps the per-IP limit, signed-in
staff get a higher per-user one, site config sets the numbers, and a trusted
caller (allowlisted IP, service account) is not limited."""

from __future__ import annotations

import inspect
from unittest.mock import patch

import frappe

from kamra.public_api import SEARCH_STAY_PER_HOUR, search_properties, search_stay
from kamra.tests.audit_fixtures import AuditTestCase

STAFF = "ut-search-staff@example.com"
SIGNED_IN = "ut-search-guest@example.com"  # signed in, but no Kamra role


def _user(email: str, roles: list[str]) -> None:
	if not frappe.db.exists("User", email):
		frappe.get_doc({"doctype": "User", "email": email, "first_name": "UT",
		                "send_welcome_email": 0,
		                "roles": [{"role": r} for r in roles]}).insert(ignore_permissions=True)


def _unbind_request() -> None:
	try:
		del frappe.local.request
	except AttributeError:
		pass  # no request bound


class SearchRateLimitTestCase(AuditTestCase):
	properties = ()

	def setUp(self):
		super().setUp()
		_user(STAFF, ["Front Desk"])
		_user(SIGNED_IN, [])
		# a fresh IP per test, so frappe's per-IP counter starts at zero
		n = frappe.generate_hash(length=6)
		self.ip = f"198.18.{int(n[:3], 16) % 256}.{int(n[3:], 16) % 256}"
		frappe.local.request_ip = self.ip
		frappe.local.request = object()
		self.addCleanup(_unbind_request)
		self.cmd("search_stay")
		for fn in ("search_stay", "search_properties"):
			frappe.cache().delete_value(f"kamra:rate_limit:{fn}:{STAFF}")

	def cmd(self, name: str):
		frappe.form_dict.cmd = f"kamra.public_api.{name}"

	def conf(self, **values):
		self._stack.enter_context(patch.dict(frappe.conf, values))

	def passes(self, fn=search_stay, upto: int = SEARCH_STAY_PER_HOUR + 5) -> int:
		"""How many calls pass the limit (the search itself may then fail on
		the made-up property, which is fine: the limit came first)."""
		for n in range(upto):
			try:
				fn("UT-NO-SUCH-PROPERTY", "2030-01-01", "2030-01-03") if fn is not search_properties \
					else fn("2030-01-01", "2030-01-03")
			except frappe.RateLimitExceededError:
				return n
			except Exception:
				frappe.clear_messages()
		return upto

	def test_guest_keeps_default_ip_limit(self):
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- test fixture
		self.assertEqual(self.passes(), SEARCH_STAY_PER_HOUR)

	def test_signed_in_without_kamra_role_is_a_guest(self):
		frappe.set_user(SIGNED_IN)  # nosemgrep: frappe-setuser -- test fixture
		self.assertEqual(self.passes(), SEARCH_STAY_PER_HOUR)

	def test_staff_not_held_to_guest_limit_but_to_own(self):
		frappe.set_user(STAFF)  # nosemgrep: frappe-setuser -- test fixture
		self.assertEqual(self.passes(), SEARCH_STAY_PER_HOUR + 5)
		# the staff limit is per user, and configurable
		frappe.cache().delete_value(f"kamra:rate_limit:search_stay:{STAFF}")
		self.conf(kamra_search_staff_rate_limit=7)
		self.assertEqual(self.passes(), 7)
		# staff searches never used the guests' budget on this IP
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- test fixture
		self.assertEqual(self.passes(), SEARCH_STAY_PER_HOUR)

	def test_configured_guest_limits(self):
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- test fixture
		self.conf(kamra_search_rate_limit=3, kamra_search_properties_rate_limit=2)
		self.assertEqual(self.passes(), 3)
		self.cmd("search_properties")
		self.assertEqual(self.passes(search_properties), 2)

	def test_allowlisted_ip_passes(self):
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- test fixture
		self.conf(kamra_search_rate_limit=3,
		          kamra_search_rate_limit_allow=["bad entry", "198.18.0.0/15"])
		self.assertEqual(self.passes(upto=10), 10)
		# another IP is still limited
		frappe.local.request_ip = self.ip.replace("198.18.", "203.0.", 1)
		self.conf(kamra_search_rate_limit_allow="10.0.0.0/8, 192.168.1.5")
		self.assertEqual(self.passes(upto=10), 3)

	def test_service_account_passes(self):
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- the key's user is patched in
		self.conf(kamra_search_rate_limit=3)
		live = frappe._dict(name="SA-1", enabled=1)
		with patch("kamra.service_accounts.account_for", return_value=live):
			self.assertEqual(self.passes(upto=10), 10)
		revoked = frappe._dict(name="SA-1", enabled=0)
		with patch("kamra.service_accounts.account_for", return_value=revoked):
			self.assertEqual(self.passes(upto=10), 3)

	def test_search_properties_does_not_spend_search_stay_budget(self):
		"""search_properties quotes each property through the unwrapped
		search_stay, so a cross-property search is one hit on its own limit."""
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- test fixture
		self.conf(kamra_search_rate_limit=3)
		self.assertEqual(self.passes(inspect.unwrap(search_stay), upto=10), 10)
		self.assertEqual(self.passes(), 3)
