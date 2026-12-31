"""Mercado Pago links: what is sent, and which notifications post money."""

from __future__ import annotations

import hashlib
import hmac
import json
from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from kamra import payments
from kamra.folio import open_folio
from kamra.localization.gateways import mercado_pago
from kamra.tests.audit_fixtures import (PROP_A, PROP_B, AuditTestCase, make_guest, make_property,
                                        make_reservation, make_room_type)

SECRET = "ut-mp-secret"
ORDER = "ORD01JQ4S4KY8HWQ6NA5PXB65B3D3"
# as long as the real ones: past the 140 characters a Data field holds by default
CHECKOUT = f"https://www.mercadopago.com.ar/checkout/v1/redirect?order_id={ORDER}" \
	"&pref_id=3155684640-c9e36a0f-049e-40ce-8389-38c7075805b3-0000"


class _Answer:
	def __init__(self, body, status=200):
		self.body, self.status_code = body, status

	def json(self):
		return self.body


class TestMercadoPago(AuditTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.delete("Payment Gateway Settings", {"gateway": "Mercado Pago"})
		for prop, secret in ((PROP_B, "ut-other-secret"), (PROP_A, SECRET)):
			make_property(prop)
			frappe.db.set_value("Property", prop, {"country": "Argentina", "currency": "ARS"})
			frappe.clear_document_cache("Property", prop)
			self.addCleanup(frappe.clear_document_cache, "Property", prop)
			frappe.db.delete("Payment Gateway Settings", {"property": prop})
			frappe.get_doc({
				"doctype": "Payment Gateway Settings", "property": prop,
				"gateway": "Mercado Pago", "enabled": 1, "test_mode": 0,
				"key_secret": f"token {prop}", "webhook_secret": secret}).insert(ignore_permissions=True)
		rt = make_room_type(PROP_A)
		today = nowdate()
		guest = make_guest(phone="+5491155550101")
		frappe.db.set_value("Guest", guest, "email", "guest@example.com")
		self.guest = guest
		self.res = make_reservation(PROP_A, rt, add_days(today, 5), add_days(today, 6),
		                            status="Confirmed", guest=guest)
		self.folio = open_folio(self.res)

	def _order(self, **changes):
		return {"id": ORDER, "status": "processed", "status_detail": "accredited",
		        "total_amount": "1500.50", "total_paid_amount": "1500.50", "currency": "ARS",
		        "external_reference": mercado_pago.external_reference(self.folio), **changes}

	def _notify(self, answer, oid=ORDER, secret=SECRET, signed=None, kind="order"):
		sig = mercado_pago.signature(secret, signed or oid, "req-1", "1742505638683")
		with patch("requests.get", return_value=answer) as get:
			out = payments.handle_webhook(
				"Mercado Pago", json.dumps({"type": kind, "data": {"id": oid}}).encode(),
				{"x-signature": f"ts=1742505638683,v1={sig}", "x-request-id": "req-1"},
				{"data.id": oid, "type": kind})
		return out, get

	def _paid(self):
		return [(p.amount, p.reference) for p in frappe.get_doc("Folio", self.folio).payments
		        if p.mode == "Payment Link"]

	def _link(self, answer, url="https://hotel.example/hook", amount=1500.5):
		with patch.object(mercado_pago, "get_url", return_value=url), \
				patch("requests.post", return_value=answer) as post:
			try:
				return payments.create_payment_link(self.folio, amount=amount), post
			except frappe.ValidationError:
				frappe.clear_messages()
				return None, post

	def test_signature_is_mercado_pagos_manifest(self):
		for rid, manifest in (("abc", b"id:ORD1;request-id:abc;ts:9;"), ("", b"id:ORD1;ts:9;")):
			self.assertEqual(mercado_pago.signature("s", "ORD1", rid, "9"),
			                 hmac.new(b"s", manifest, hashlib.sha256).hexdigest())

	def test_reference_goes_out_and_back(self):
		for folio in (self.folio, "VB:EVT-2026-0001:a1b2c3d4e5", "Señal_1 / 2"):
			ref = mercado_pago.external_reference(folio)
			self.assertRegex(ref, r"^[A-Za-z0-9_-]{1,64}$")
			self.assertEqual(mercado_pago.folio_of(ref), folio)
		for foreign in (None, "", self.folio, f"{self.folio}-000000000000"):
			self.assertIsNone(mercado_pago.folio_of(foreign))

	def test_link_request(self):
		link, post = self._link(_Answer(self._order(
			status="created", checkout_url=CHECKOUT), 201))
		self.assertEqual((link["url"], link["link_id"]), (CHECKOUT, ORDER))
		self.assertGreater(len(CHECKOUT), 140)
		self.assertEqual(frappe.db.get_value("Folio", self.folio, "payment_link_url"), CHECKOUT)
		body, headers = post.call_args.kwargs["json"], post.call_args.kwargs["headers"]
		self.assertEqual((body["type"], body["processing_mode"]), ("online", "manual"))
		self.assertEqual((body["total_amount"], body["items"][0]["unit_price"]), ("1500.50", "1500.50"))
		self.assertEqual(body["payer"]["email"], "guest@example.com")
		self.assertEqual(mercado_pago.folio_of(body["external_reference"]), self.folio)
		self.assertEqual(headers["Authorization"], f"Bearer token {PROP_A}")
		self.assertTrue(headers["X-Idempotency-Key"])

	def test_no_link_that_could_not_be_posted_or_charges_another_currency(self):
		good = self._order(status="created", checkout_url=CHECKOUT)
		link, post = self._link(_Answer(good), url="http://localhost:8080/hook")
		self.assertIsNone(link)
		post.assert_not_called()
		# the account charges pesos, the bill is in dollars
		frappe.db.set_value("Property", PROP_A, "currency", "USD")
		frappe.clear_document_cache("Property", PROP_A)
		self.assertIsNone(self._link(_Answer(good))[0])
		self.assertFalse(frappe.db.get_value("Folio", self.folio, "payment_link_url"))

	def test_the_guests_email_is_needed(self):
		frappe.db.set_value("Guest", self.guest, "email", None)
		frappe.clear_document_cache("Guest", self.guest)
		link, post = self._link(_Answer(self._order()))
		self.assertIsNone(link)
		post.assert_not_called()

	def test_a_paid_order_posts_once_as_an_advance(self):
		out, get = self._notify(_Answer(self._order()))
		self.assertTrue(out["posted"])
		self.assertTrue(get.call_args.args[0].endswith(f"/v1/orders/{ORDER}"))
		# read with the account of the hotel whose secret signed it
		self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], f"Bearer token {PROP_A}")
		self.assertFalse(self._notify(_Answer(self._order()))[0]["posted"])
		self.assertEqual(self._paid(), [(1500.5, f"MP-{ORDER}")])
		self.assertEqual(frappe.db.get_value("Reservation", self.res.name, "advance_paid"), 1500.5)

	def test_a_later_partial_refund_posts_nothing_more(self):
		self.assertTrue(self._notify(_Answer(self._order()))[0]["posted"])
		self.assertFalse(self._notify(_Answer(self._order(
			status_detail="partially_refunded")))[0]["posted"])
		self.assertEqual(self._paid(), [(1500.5, f"MP-{ORDER}")])

	def test_an_order_in_another_currency_does_not_post(self):
		self._notify(_Answer(self._order(currency="USD")))
		self.assertFalse(self._paid())

	def test_another_hotels_secret_does_not_post_here(self):
		# the folio is PROP_A's, the order is on PROP_B's own account
		out, get = self._notify(_Answer(self._order()), secret="ut-other-secret")
		self.assertEqual(out, {"ignored": True})
		self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], f"Bearer token {PROP_B}")
		self.assertEqual(self._paid(), [])
		# the guest did pay somewhere: the hotel's activity log says so
		self.assertTrue(frappe.db.exists("Agent Action Log", {
			"action_type": "payment_link_not_posted", "property": PROP_A}))

	def test_hotels_that_share_an_account(self):
		# PROP_B's settings are the older ones, so they match the signature first
		other = frappe.get_doc("Payment Gateway Settings", f"PGW-{PROP_B}")
		other.webhook_secret = SECRET
		other.save(ignore_permissions=True)
		self.assertTrue(self._notify(_Answer(self._order()))[0]["posted"])
		self.assertFalse(self._notify(_Answer(self._order()))[0]["posted"])
		self.assertEqual(self._paid(), [(1500.5, f"MP-{ORDER}")])

	def test_a_country_without_the_gateway_does_not_post(self):
		frappe.db.set_value("Property", PROP_A, "country", "India")
		frappe.clear_document_cache("Property", PROP_A)
		self.assertEqual(self._notify(_Answer(self._order()))[0], {"ignored": True})
		self.assertEqual(self._paid(), [])

	def test_id_signed_in_lower_case_and_instalment_interest(self):
		self.assertTrue(self._notify(_Answer(self._order(total_paid_amount="1900.00")),
		                             signed=ORDER.lower())[0]["posted"])
		self.assertEqual(self._paid(), [(1500.5, f"MP-{ORDER}")])

	def test_a_bad_signature_is_refused_before_any_call(self):
		for changes in ({"secret": "wrong"}, {"signed": "ORD999"}):
			with self.subTest(changes), patch("requests.get") as get:
				self.assertRaises(frappe.PermissionError, self._notify, _Answer({}), **changes)
				get.assert_not_called()
		with self.assertRaises(frappe.PermissionError):
			payments.handle_webhook("Mercado Pago", b"{}", {}, {"data.id": ORDER, "type": "order"})
		self.assertEqual(self._paid(), [])

	def test_what_does_not_post(self):
		for changes in ({"status": "created"}, {"status": "processing"}, {"status": "failed"},
		                {"status": "action_required", "status_detail": "waiting_payment"},
		                {"status": "action_required", "status_detail": "waiting_capture"},
		                {"status": "refunded"}, {"status": "canceled"}, {"status": "charged_back"},
		                # another system's order on the same account
		                {"external_reference": self.folio}, {"external_reference": None}):
			with self.subTest(changes):
				self.assertEqual(self._notify(_Answer(self._order(**changes)))[0], {"ignored": True})
		for changes in ({"kind": "payment"}, {"oid": "ORD1/../2"}):
			with self.subTest(changes):
				out, get = self._notify(_Answer(self._order()), **changes)
				self.assertEqual(out, {"ignored": True})
				get.assert_not_called()
		self.assertEqual(self._paid(), [])

	def test_a_failed_read_raises_so_it_is_sent_again(self):
		for status in (401, 404, 500):
			with self.subTest(status):
				self.assertRaises(frappe.ValidationError, self._notify, _Answer({}, status))
		self.assertEqual(self._paid(), [])
