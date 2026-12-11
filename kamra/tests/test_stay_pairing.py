"""Unit tests for Stay guided pairing (no live Stay HTTP)."""

from __future__ import annotations

import types
import unittest
from unittest.mock import MagicMock, patch


class StayPairingUnitTest(unittest.TestCase):
	def setUp(self):
		self.frappe = types.SimpleNamespace(
			conf={"stay_connector_enabled": 1, "host_name": "https://pms.example",
			      "stay_pairing_complete_url": "https://api.example/v1/public/stay/pms-pairing/complete"},
			throw=self._throw,
			PermissionError=type("PermissionError", (Exception,), {}),
			ValidationError=type("ValidationError", (Exception,), {}),
			_=lambda m: m,
			whitelist=lambda *a, **k: (lambda fn: fn),
			get_all=MagicMock(return_value=[
				{"name": "TravigoHotel", "property_name": "Travigo Hotel", "currency": "THB"},
				{"name": "Other", "property_name": "Other", "currency": "USD"},
			]),
			db=types.SimpleNamespace(
				get_value=MagicMock(return_value=None),
				exists=MagicMock(return_value=True),
			),
			get_doc=MagicMock(),
			session=types.SimpleNamespace(user="Administrator"),
			utils=types.SimpleNamespace(get_url=lambda: "https://pms.example", now_datetime=lambda: "now"),
		)

		def _doc(data):
			doc = MagicMock()
			doc.name = "CONN-1"
			doc.insert.return_value = doc
			doc.update = MagicMock()
			for k, v in data.items():
				setattr(doc, k, v)
			return doc

		self.frappe.get_doc.side_effect = lambda data: _doc(data) if isinstance(data, dict) else MagicMock()

		self.sa = types.SimpleNamespace(
			_parse=lambda v: v if isinstance(v, list) else [x for x in str(v).split(",") if x],
			create_service_account=MagicMock(return_value={
				"name": "sa-1", "api_key": "key", "api_secret": "secret", "user": "svc@x",
				"scopes": ["stay.catalog", "stay.bookings"], "properties": ["TravigoHotel"],
			}),
			revoke_service_account=MagicMock(return_value={"ok": True}),
			account_for=MagicMock(return_value=types.SimpleNamespace(name="sa-1", enabled=True)),
		)
		self.modules = {
			"frappe": self.frappe,
			"frappe.utils": self.frappe.utils,
			"requests": types.SimpleNamespace(
				post=MagicMock(return_value=types.SimpleNamespace(
					status_code=200, json=lambda: {"success": True, "data": {"status": {"configured": True}}},
					text="ok",
				)),
				RequestException=type("RequestException", (Exception,), {}),
			),
			"kamra.service_accounts": self.sa,
			"kamra.authz": types.SimpleNamespace(
				require_it_admin=lambda fn: fn,
				require_perm=lambda *a, **k: (lambda fn: fn),
			),
			"kamra.savings": types.SimpleNamespace(log_action=MagicMock()),
		}

	def _throw(self, message, exc=None):
		raise (exc or Exception)(message)

	def _load(self):
		import importlib
		import sys
		for name, mod in self.modules.items():
			sys.modules[name] = mod
		sys.modules.pop("kamra.stay_pairing", None)
		return importlib.import_module("kamra.stay_pairing")

	def test_request_context_defaults_matching_property(self):
		mod = self._load()
		out = mod.request_context(
			code="STAY-ABCD", caps="catalog,bookings,receipts,addons",
			currency="THB", mode="full_sync", stay_property="TravigoHotel",
		)
		self.assertTrue(out["connector_enabled"])
		self.assertEqual(out["default_properties"], ["TravigoHotel"])
		self.assertEqual([c["capability"] for c in out["requested_capabilities"]],
		                 ["catalog", "bookings", "receipts", "addons"])
		self.assertNotIn("api_key", str(out))

	def test_approve_creates_account_and_posts_stay(self):
		self.modules["requests"].post.return_value = types.SimpleNamespace(
			status_code=200,
			json=lambda: {"success": True, "data": {"disconnect_token": "tok", "status": {"configured": True}}},
			text="ok",
		)
		mod = self._load()
		out = mod.approve(
			pair_code="STAY-ABCD", completion_secret="secret",
			properties=["TravigoHotel"], capabilities=["catalog", "bookings", "receipts", "addons"],
			currency="THB", stay_property="TravigoHotel", mode="full_sync",
		)
		self.sa.create_service_account.assert_called_once()
		args = self.sa.create_service_account.call_args.args
		self.assertEqual(args[1], ["stay.catalog", "stay.bookings", "stay.receipts", "stay.experiences"])
		payload = self.modules["requests"].post.call_args.kwargs["json"]
		self.assertEqual(payload["pair_code"], "STAY-ABCD")
		self.assertEqual(payload["api_key"], "key")
		self.assertEqual(payload["pms_property"], "TravigoHotel")
		self.assertEqual(payload["granted_capabilities"], ["catalog", "bookings", "receipts", "addons"])
		self.assertTrue(out["ok"])
		self.assertEqual(out["status"], "Active")

	def test_approve_validates_origin_before_creating_account(self):
		self.frappe.conf["host_name"] = "http://insecure.example"
		mod = self._load()
		with self.assertRaises(self.frappe.ValidationError):
			mod.approve(
				pair_code="STAY-ABCD", completion_secret="secret",
				properties=["TravigoHotel"], capabilities=["catalog"], currency="THB",
			)
		self.sa.create_service_account.assert_not_called()

	def test_approve_blocks_currency_mismatch(self):
		mod = self._load()
		with self.assertRaises(self.frappe.PermissionError):
			mod.approve(
				pair_code="STAY-ABCD", completion_secret="secret",
				properties=["Other"], capabilities=["catalog"], currency="THB",
			)
		self.sa.create_service_account.assert_not_called()

	def test_approve_requires_connector(self):
		self.frappe.conf["stay_connector_enabled"] = 0
		mod = self._load()
		with self.assertRaises(self.frappe.PermissionError):
			mod.approve(
				pair_code="STAY-ABCD", completion_secret="secret",
				properties=["TravigoHotel"], capabilities=["catalog"], currency="THB",
			)

	def test_reject_posts_stay(self):
		mod = self._load()
		out = mod.reject("STAY-ABCD", "secret", reason="nope")
		payload = self.modules["requests"].post.call_args.kwargs["json"]
		self.assertTrue(payload["rejected"])
		self.assertEqual(payload["rejection_reason"], "nope")
		self.assertTrue(out["ok"])

	def test_revoke_revokes_service_account(self):
		doc = MagicMock()
		doc.name = "CONN-1"
		doc.pms_property = "TravigoHotel"
		doc.stay_property_label = "TravigoHotel"
		doc.service_account = "sa-1"
		doc.pair_code = "STAY-ABCD"
		doc.disconnect_token = "tok"
		self.frappe.get_doc = MagicMock(return_value=doc)
		mod = self._load()
		out = mod.revoke("CONN-1", confirm_name="TravigoHotel")
		self.sa.revoke_service_account.assert_called_once_with("sa-1")
		doc.db_set.assert_called_once()
		self.assertEqual(out["status"], "Revoked")
		self.assertIn("/revoke", self.modules["requests"].post.call_args.args[0])

	def test_revoke_requires_typed_confirm(self):
		doc = MagicMock()
		doc.name = "CONN-1"
		doc.pms_property = "TravigoHotel"
		doc.stay_property_label = "TravigoHotel"
		self.frappe.get_doc = MagicMock(return_value=doc)
		mod = self._load()
		with self.assertRaises(Exception):
			mod.revoke("CONN-1", confirm_name="")
		self.sa.revoke_service_account.assert_not_called()


if __name__ == "__main__":
	unittest.main()
