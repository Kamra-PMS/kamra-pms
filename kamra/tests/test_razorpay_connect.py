"""Razorpay connect: who may finish a connection, what the hub is sent, and
which credentials a payment link call uses."""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime

from kamra import razorpay_connect as rc
from kamra.tests.audit_fixtures import PROP_A, AuditTestCase, make_property

TOKENS = {"access_token": "at-1", "refresh_token": "rt-1", "public_token": "rzp_live_oauth_1",
          "expires_in": 7862400, "razorpay_account_id": "acc_ut1", "webhook_secret": "fwd-1"}


class TestRazorpayConnect(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		make_property(PROP_A)
		frappe.db.set_value("Property", PROP_A, {"country": "India", "currency": "INR"})
		frappe.clear_document_cache("Property", PROP_A)
		self.addCleanup(frappe.clear_document_cache, "Property", PROP_A)
		frappe.db.delete("Payment Gateway Settings", {"property": PROP_A})
		frappe.local.response = frappe._dict()

	def _start(self) -> str:
		url = rc.start(PROP_A)["url"]
		self.assertTrue(url.startswith(f"{rc.hub()}/api/method/kamra_hub.razorpay_connect.start?"))
		return url.split("nonce=")[1].split("&")[0]

	def test_start_sends_only_a_challenge(self):
		nonce = self._start()
		pending = frappe.cache.get_value(rc.PENDING + nonce)
		url = rc.start(PROP_A)["url"]           # a second press: its own nonce
		self.assertNotIn(pending["verifier"], url)
		self.assertEqual(pending["user"], frappe.session.user)

	def test_finish_needs_the_same_admin_and_works_once(self):
		nonce = self._start()
		sent = []
		with patch.object(rc, "_hub_post", side_effect=lambda m, b: sent.append((m, b)) or dict(TOKENS)):
			# frappe.session is a dict-like Local, so patch.object cannot swap .user
			saved_user = frappe.session.user
			frappe.session.user = "someone.else@example.com"
			try:
				self.assertRaises(frappe.PermissionError, rc.finish, nonce=nonce, handoff="h1")
			finally:
				frappe.session.user = saved_user
			self.assertFalse(sent, "nothing goes to the hub for another user")
			nonce = self._start()
			verifier = frappe.cache.get_value(rc.PENDING + nonce)["verifier"]
			rc.finish(nonce=nonce, handoff="h1")
			self.assertRaises(frappe.PermissionError, rc.finish, nonce=nonce, handoff="h1")
		self.assertEqual(sent[0][0], "redeem")
		self.assertEqual(sent[0][1]["verifier"], verifier)
		self.assertIn("razorpay=connected", frappe.local.response["location"])
		doc = frappe.get_doc("Payment Gateway Settings", {"property": PROP_A})
		self.assertEqual((doc.connection, doc.key_id, doc.razorpay_account, doc.enabled),
		                 (rc.MODE, "rzp_live_oauth_1", "acc_ut1", 1))
		self.assertEqual(doc.get_password("webhook_secret"), "fwd-1")

	def test_link_calls_use_bearer_and_renew_before_expiry(self):
		rc.save(PROP_A, TOKENS)
		doc = frappe.get_doc("Payment Gateway Settings", {"property": PROP_A})
		with patch.object(rc, "_hub_post") as hub:
			self.assertEqual(rc.request_auth(doc), {"headers": {"Authorization": "Bearer at-1"}})
			hub.assert_not_called()
		doc.db_set("token_expires", add_to_date(now_datetime(), days=3))
		renewed = {**TOKENS, "access_token": "at-2", "refresh_token": "rt-2", "webhook_secret": None}
		with patch.object(rc, "_hub_post", return_value=renewed) as hub:
			self.assertEqual(rc.request_auth(doc), {"headers": {"Authorization": "Bearer at-2"}})
		hub.assert_called_once_with("refresh", {"refresh_token": "rt-1"})
		doc.reload()
		self.assertEqual(doc.get_password("refresh_token"), "rt-2")
		self.assertEqual(doc.get_password("webhook_secret"), "fwd-1", "a renewal keeps the webhook secret")

	def test_api_keys_unchanged(self):
		doc = frappe.get_doc({"doctype": "Payment Gateway Settings", "property": PROP_A, "gateway": "Razorpay",
		                      "enabled": 1, "key_id": "rzp_live_k", "key_secret": "s3cret",
		                      "webhook_secret": "w"}).insert(ignore_permissions=True)
		self.assertEqual(rc.request_auth(doc), {"auth": ("rzp_live_k", "s3cret")})

	def test_disconnect_clears_the_tokens(self):
		rc.save(PROP_A, TOKENS)
		with patch.object(rc, "_hub_post") as hub:
			rc.disconnect(PROP_A)
		hub.assert_called_once_with("revoke", {"token": "at-1"})
		doc = frappe.get_doc("Payment Gateway Settings", {"property": PROP_A})
		self.assertEqual((doc.connection, doc.enabled, doc.key_id), ("API keys", 0, ""))
		self.assertFalse(doc.get_password("key_secret", raise_exception=False))
