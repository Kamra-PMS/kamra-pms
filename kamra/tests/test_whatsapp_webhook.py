"""kamra.whatsapp.webhook is open to the internet: it checks Meta's signature
once, before it reads the changes in the body, and each app secret brings in
only the messages of its own numbers."""

from __future__ import annotations

import hashlib
import hmac
import json
from unittest.mock import patch

import frappe
from werkzeug.test import EnvironBuilder

from kamra import whatsapp
from kamra.tests.audit_fixtures import PROP_A, PROP_B, AuditTestCase, make_property

SECRETS = {PROP_A: "ut-app-secret-a", PROP_B: "ut-app-secret-b"}
REJECTED = "WhatsApp webhook signature rejected"
# one active WhatsApp connection per property: the extra numbers live here
PROP_C = "UT Audit WA"


class WhatsAppWebhookTestCase(AuditTestCase):
	properties = (PROP_A, PROP_B, PROP_C)

	def setUp(self):
		super().setUp()
		frappe.db.delete("Channel Provider Connection", {"channel": "WhatsApp"})
		frappe.db.delete("Error Log", {"method": REJECTED})
		frappe.cache.delete_value(whatsapp._REJECTED)
		self.addCleanup(frappe.cache.delete_value, whatsapp._REJECTED)
		for prop, secret in SECRETS.items():
			make_property(prop)
			self.connection(prop, f"ut-{prop}", app_secret=secret)
		make_property(PROP_C)

	def connection(self, prop, phone_id, **fields):
		frappe.get_doc({
			"doctype": "Channel Provider Connection", "property": prop,
			"channel": "WhatsApp", "provider": "Meta Business", "active": 1,
			"phone_number": "+91 98450 00089", "external_account_id": phone_id,
			"credentials": "ut-token", "webhook_secret": "ut-verify", **fields,
		}).insert(ignore_permissions=True)

	def change(self, phone_id, text="Hello"):
		return {"field": "messages", "value": {"metadata": {"phone_number_id": phone_id}, "messages": [{
			"from": "919800089777", "id": frappe.generate_hash(length=10), "type": "text",
			"text": {"body": text}}]}}

	def post(self, changes, signature=None, secret=None):
		raw = json.dumps({"entry": [{"id": "0", "changes": changes}]}).encode()
		if secret is not None:
			signature = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
		before = getattr(frappe.local, "request", None)
		frappe.local.request = EnvironBuilder(
			method="POST", path="/api/method/kamra.whatsapp.webhook", data=raw,
			content_type="application/json",
			headers={"X-Hub-Signature-256": signature} if signature else {}).get_request()
		try:
			return whatsapp.webhook()
		finally:
			frappe.local.request = before

	def received(self, prop):
		return sorted(frappe.get_all("WhatsApp Message", pluck="content",
		                             filters={"property": prop, "direction": "Inbound"}))

	def test_an_unsigned_body_costs_no_query(self):
		changes = [self.change(f"ut-{PROP_A}"), self.change(["like", "%"])] * 2000
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
			self.assertEqual(self.post(changes), {"ok": True})
		self.assertEqual(sql.call_count, 0)

	def test_a_wrong_signature_costs_the_same_whatever_its_size(self):
		changes = [self.change(f"ut-{PROP_A}"), self.change(["like", "%"])] * 2000
		for signature in ("sha256=" + "0" * 64, "sha256=ñ"):
			with self.subTest(signature=signature), \
					patch.object(whatsapp, "_handle_inbound") as handled, \
					patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
				self.assertEqual(self.post(changes, signature), {"ok": True})
				handled.assert_not_called()
				if signature.endswith("ñ"):  # the Error Log row went in on the first
					self.assertLessEqual(sql.call_count, 2)
		# a wrong app secret still shows in the Error Log, once
		self.assertEqual(frappe.db.count("Error Log", {"method": REJECTED}), 1)
		self.assertEqual(self.received(PROP_A) + self.received(PROP_B), [])

	def test_a_connection_without_an_app_secret_accepts_nothing(self):
		self.connection(PROP_C, "ut-no-secret")
		self.post([self.change("ut-no-secret")], secret="")
		self.assertEqual(self.received(PROP_C), [])

	def test_a_signed_body_comes_in_for_its_own_numbers_only(self):
		changes = [self.change(f"ut-{PROP_A}", "one"), self.change(f"ut-{PROP_B}", "two"),
		           self.change(f"ut-{PROP_A}", "three")]
		self.post(changes, secret=SECRETS[PROP_A])
		self.assertEqual((self.received(PROP_A), self.received(PROP_B)), (["one", "three"], []))
		self.post(changes, secret=SECRETS[PROP_B])
		self.assertEqual((self.received(PROP_A), self.received(PROP_B)), (["one", "three"], ["two"]))

	def test_numbers_sharing_one_meta_app_all_come_in(self):
		self.connection(PROP_C, "ut-second-number", app_secret=SECRETS[PROP_A])
		self.post([self.change(f"ut-{PROP_A}", "one"), self.change("ut-second-number", "two")],
		          secret=SECRETS[PROP_A])
		self.assertEqual((self.received(PROP_A), self.received(PROP_C)), (["one"], ["two"]))
