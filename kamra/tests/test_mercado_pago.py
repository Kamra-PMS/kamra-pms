"""Mercado Pago links: what is sent, and which notifications post money."""

from __future__ import annotations

import json
from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from kamra import payments
from kamra.folio import open_folio
from kamra.localization import mercado_pago
from kamra.tests.audit_fixtures import (PROP_A, AuditTestCase, make_guest, make_property,
                                        make_reservation, make_room_type)

SECRET = "ut-mp-secret"


class _Answer:
	def __init__(self, body, status=200):
		self.body, self.status_code = body, status

	def json(self):
		return self.body


class TestMercadoPago(AuditTestCase):
	def setUp(self):
		super().setUp()
		make_property(PROP_A)
		frappe.db.set_value("Property", PROP_A, {"country": "Argentina", "currency": "ARS"})
		frappe.clear_document_cache("Property", PROP_A)
		self.addCleanup(frappe.clear_document_cache, "Property", PROP_A)
		frappe.db.delete("Payment Gateway Settings", {"property": PROP_A})
		self.gw = frappe.get_doc({
			"doctype": "Payment Gateway Settings", "property": PROP_A,
			"gateway": "Mercado Pago", "enabled": 1, "test_mode": 0,
			"key_secret": "ut-token", "webhook_secret": SECRET}).insert(ignore_permissions=True)
		rt = make_room_type(PROP_A)
		today = nowdate()
		self.res = make_reservation(PROP_A, rt, add_days(today, 5), add_days(today, 6),
		                            status="Confirmed", guest=make_guest(phone="+5491155550101"))
		self.folio = open_folio(self.res)

	def _payment(self, **changes):
		return {"status": "approved", "transaction_amount": 1500.5, "currency_id": "ARS",
		        "metadata": {"folio": self.folio}, **changes}

	def _notify(self, answer, pid="123", ref=None, secret=SECRET, signed=None, kind="payment"):
		sig = mercado_pago.signature(secret, signed or pid, "req-1", "1704908010")
		with patch("requests.get", return_value=answer) as get:
			out = payments.handle_webhook(
				"Mercado Pago", json.dumps({"type": kind, "data": {"id": pid}}).encode(),
				{"x-signature": f"ts=1704908010,v1={sig}", "x-request-id": "req-1"},
				{"ref": ref or self.folio, "data.id": pid, "type": kind})
		return out, get

	def _paid(self):
		return [(p.amount, p.reference) for p in frappe.get_doc("Folio", self.folio).payments
		        if p.mode == "Payment Link"]

	def test_signature_is_mercado_pagos_manifest(self):
		import hashlib
		import hmac
		self.assertEqual(
			mercado_pago.signature("s", "123", "abc", "9"),
			hmac.new(b"s", b"id:123;request-id:abc;ts:9;", hashlib.sha256).hexdigest())
		self.assertEqual(
			mercado_pago.signature("s", "123", "", "9"),
			hmac.new(b"s", b"id:123;ts:9;", hashlib.sha256).hexdigest())

	def test_link_request(self):
		made = _Answer({"id": "pref-1", "init_point": "https://mp.example/pay"}, 201)
		with patch.object(mercado_pago, "get_url", return_value="https://hotel.example/hook"), \
				patch("requests.post", return_value=made) as post:
			link = payments.create_payment_link(self.folio, amount=1500.5)
		self.assertEqual((link["url"], link["link_id"]), ("https://mp.example/pay", "pref-1"))
		body = post.call_args.kwargs["json"]
		self.assertEqual(body["items"][0]["unit_price"], 1500.5)
		self.assertEqual(body["items"][0]["currency_id"], "ARS")
		self.assertEqual(body["metadata"]["folio"], self.folio)
		self.assertRegex(body["external_reference"], r"^[A-Za-z0-9_-]{1,64}$")
		self.assertTrue(body["notification_url"].startswith(
			"https://hotel.example/hook?source_news=webhooks&ref="))
		self.assertLessEqual(len(body["notification_url"]), 248)
		self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer ut-token")

	def test_no_live_link_without_a_public_https_address(self):
		with patch.object(mercado_pago, "get_url", return_value="http://localhost:8080/hook"), \
				patch("requests.post") as post:
			self.assertRaises(frappe.ValidationError, payments.create_payment_link,
			                  self.folio, amount=10)
		post.assert_not_called()

	def test_an_approved_payment_posts_once_as_an_advance(self):
		out, get = self._notify(_Answer(self._payment()))
		self.assertTrue(out["posted"])
		self.assertTrue(get.call_args.args[0].endswith("/v1/payments/123"))
		self.assertFalse(self._notify(_Answer(self._payment()))[0]["posted"])
		self.assertEqual(self._paid(), [(1500.5, "MP-123")])
		self.assertEqual(frappe.db.get_value("Reservation", self.res.name, "advance_paid"), 1500.5)

	def test_a_bad_signature_is_refused_before_any_call(self):
		for changes in ({"secret": "wrong"}, {"signed": "999"}):
			with self.subTest(changes), patch("requests.get") as get:
				self.assertRaises(frappe.PermissionError, self._notify, _Answer({}), **changes)
				get.assert_not_called()
		with self.assertRaises(frappe.PermissionError):
			payments.handle_webhook("Mercado Pago", b"{}", {}, {
				"ref": self.folio, "data.id": "123", "type": "payment"})
		self.assertEqual(self._paid(), [])

	def test_what_does_not_post(self):
		for answer in (self._payment(status="pending"), self._payment(status="rejected"),
		               self._payment(status="refunded"), self._payment(currency_id="BRL"),
		               # paid for another folio: ?ref= is not signed
		               self._payment(metadata={"folio": "ANOTHER"}), self._payment(metadata=None)):
			with self.subTest(answer):
				self.assertEqual(self._notify(_Answer(answer))[0], {"ignored": True})
		for changes in ({"kind": "topic_claims_integration_wh"}, {"pid": "1/../2"}):
			with self.subTest(changes):
				out, get = self._notify(_Answer(self._payment()), **changes)
				self.assertEqual(out, {"ignored": True})
				get.assert_not_called()
		self.assertEqual(self._paid(), [])

	def test_a_failed_read_raises_so_it_is_sent_again(self):
		for status in (401, 404, 500):
			with self.subTest(status):
				self.assertRaises(frappe.ValidationError, self._notify, _Answer({}, status))
		self.assertEqual(self._paid(), [])
