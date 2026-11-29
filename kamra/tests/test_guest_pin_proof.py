"""Pure guest proof and relay signature tests. Synthetic values only; no network."""

import base64
import json
import sys
import types
import unittest
from unittest.mock import Mock, patch

from kamra.guest_pin_proof import (
	ProofDenied,
	relay_signature,
	sign_proof,
	verify_proof,
)

SECRET = "s" * 40
NOW_MS = 1_800_000_000_000
CLAIMS = {
	"company": "c-1",
	"property": "p-1",
	"reservation": "r-1",
	"guest": "g-1",
	"service_user": "svc@example.test",
	"binding_ref": "bind-1",
	"channel_ref": "chan-1",
	"expires_ms": NOW_MS + 60_000,
}


def _tamper(proof: str) -> str:
	head, body, sig = proof.split(".")
	claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
	claims["reservation"] = "r-2"
	forged = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
	return f"{head}.{forged}.{sig}"


class ProofTests(unittest.TestCase):
	def test_round_trip_marks_verified_and_keeps_claims(self):
		claims = verify_proof(sign_proof(CLAIMS, SECRET), SECRET, now_ms=NOW_MS)
		self.assertIs(claims["verified"], True)
		self.assertEqual(claims["binding_ref"], "bind-1")
		self.assertEqual(claims["reservation"], "r-1")

	def test_tampered_payload_is_refused(self):
		with self.assertRaises(ProofDenied):
			verify_proof(_tamper(sign_proof(CLAIMS, SECRET)), SECRET, now_ms=NOW_MS)

	def test_wrong_secret_is_refused(self):
		with self.assertRaises(ProofDenied):
			verify_proof(sign_proof(CLAIMS, SECRET), "x" * 40, now_ms=NOW_MS)

	def test_expired_proof_is_refused(self):
		with self.assertRaises(ProofDenied):
			verify_proof(sign_proof(CLAIMS, SECRET), SECRET, now_ms=NOW_MS + 60_000)

	def test_bool_or_missing_expiry_is_refused(self):
		for bad in ({**CLAIMS, "expires_ms": True}, {k: v for k, v in CLAIMS.items() if k != "expires_ms"}):
			with self.assertRaises(ProofDenied):
				verify_proof(sign_proof(bad, SECRET), SECRET, now_ms=NOW_MS)

	def test_malformed_and_oversized_proofs_are_refused(self):
		for bad in ("", "v2.a.b", "v1.onlytwo", "v1.!!!.sig", "v1." + "a" * 9000 + ".sig", None):
			with self.assertRaises(ProofDenied):
				verify_proof(bad, SECRET, now_ms=NOW_MS)

	def test_short_secret_fails_closed(self):
		with self.assertRaises(ProofDenied):
			sign_proof(CLAIMS, "short")
		with self.assertRaises(ProofDenied):
			verify_proof(sign_proof(CLAIMS, SECRET), "short", now_ms=NOW_MS)

	def test_relay_signature_is_timestamped_hmac(self):
		body = b'{"binding_ref":"bind-1"}'
		first = relay_signature(body, SECRET, "1700000000")
		self.assertEqual(first, relay_signature(body, SECRET, "1700000000"))
		self.assertNotEqual(first, relay_signature(body, SECRET, "1700000001"))
		self.assertNotEqual(first, relay_signature(body + b" ", SECRET, "1700000000"))


def _fake_frappe():
	module = types.ModuleType("frappe")
	module.conf = {}
	module.get_hooks = lambda name: []
	return module


class BridgeTests(unittest.TestCase):
	def setUp(self):
		self.frappe = _fake_frappe()
		self.frappe.conf = {
			"kamra_guest_access_relay_url": "https://relay.example.test/internal/kamra/guest-pin",
			"kamra_guest_access_secret": SECRET,
		}
		sys.modules["frappe"] = self.frappe
		import importlib

		from kamra import guest_pin_bridge

		self.bridge_module = importlib.reload(guest_pin_bridge)
		self.bridge = self.bridge_module.factory()

	def tearDown(self):
		sys.modules.pop("frappe", None)

	def test_verify_requires_matching_service_user(self):
		proof = sign_proof(CLAIMS, SECRET)
		with patch.object(self.bridge_module, "_now_ms", return_value=NOW_MS):
			claims = self.bridge.verify(proof=proof, service_user="svc@example.test")
			self.assertIs(claims["verified"], True)
			from kamra.ttlock_policy import PinDenied

			with self.assertRaises(PinDenied):
				self.bridge.verify(proof=proof, service_user="other@example.test")

	def test_deliver_true_only_on_signed_accepted_response(self):
		response = Mock(status_code=200)
		response.json.return_value = {"accepted": True}
		with patch.object(self.bridge_module.requests, "post", return_value=response) as post:
			self.assertIs(self.bridge.deliver(company="c-1", binding_ref="bind-1", pin="482913", idempotency_key="k"), True)
			kwargs = post.call_args.kwargs
			self.assertEqual(kwargs["allow_redirects"], False)
			self.assertIn("X-Kamra-Relay-Signature", kwargs["headers"])
			self.assertIn(b'"pin":"482913"', kwargs["data"])
			self.assertIn(b'"company":"c-1"', kwargs["data"])

	def test_deliver_is_not_success_on_timeout_or_refusal(self):
		import requests as real_requests

		with patch.object(self.bridge_module.requests, "post", side_effect=real_requests.Timeout("slow")):
			self.assertIs(self.bridge.deliver(company="c-1", binding_ref="b", pin="482913", idempotency_key="k"), False)
		refused = Mock(status_code=409)
		with patch.object(self.bridge_module.requests, "post", return_value=refused):
			self.assertIs(self.bridge.deliver(company="c-1", binding_ref="b", pin="482913", idempotency_key="k"), False)

	def test_missing_or_insecure_relay_config_denies(self):
		from kamra.ttlock_policy import PinDenied

		self.frappe.conf["kamra_guest_access_relay_url"] = "http://relay.example.test"
		with self.assertRaises(PinDenied):
			self.bridge.resolve(company="c-1", binding_ref="b", service_user="svc@example.test")
		self.frappe.conf.clear()
		with self.assertRaises(PinDenied):
			self.bridge.verify(proof=sign_proof(CLAIMS, SECRET), service_user="svc@example.test")


if __name__ == "__main__":
	unittest.main()
