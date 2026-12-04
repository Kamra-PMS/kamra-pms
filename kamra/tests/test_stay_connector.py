"""Synthetic tests through the real Stay connector endpoints, with Frappe,
canonical pricing/inventory and permissions replaced by fixtures. No network,
live sites, guests, payments or channel writes.
Run: python -B kamra/tests/test_stay_connector.py
"""
import ast
import importlib.util
import sys
import types
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]


class D(dict):
	def __getattr__(self, key):
		return self.get(key)


class ConnectorTests(unittest.TestCase):
	def setUp(self):
		self.prop = D(name="HOME", property_name="Synthetic home", currency="THB", minimum_nights=1)
		self.room = D(property="HOME", disabled=0)
		self.account = D(user="fixture@service.kamra.local", enabled=1, scopes=["stay.catalog"])
		self.allowed = {"HOME"}
		self.f = types.ModuleType("frappe")
		self.f._ = lambda text: text
		self.f.conf = D(stay_connector_enabled=True)
		self.f.PermissionError = PermissionError
		self.f.whitelist = lambda **kw: lambda fn: fn
		def throw(message, exc=ValueError):
			raise exc(message)
		self.f.throw = throw
		self.f.get_cached_doc = Mock(side_effect=lambda doctype, name: self.prop if doctype == "Property" else self.room)
		self.f.get_all = Mock(return_value=[])
		auth = types.ModuleType("kamra.authz")
		auth.require_perm = lambda *a, **kw: lambda fn: fn
		auth.restricted_properties = lambda user: self.allowed
		accounts = types.ModuleType("kamra.service_accounts")
		accounts.account_for = lambda: self.account
		accounts._parse = lambda value: value
		utils = types.ModuleType("frappe.utils")
		utils.date_diff = lambda end, start: (date.fromisoformat(end)-date.fromisoformat(start)).days
		utils.getdate = lambda value: date.fromisoformat(value)
		utils.nowdate = lambda: "2026-12-04"
		public = types.ModuleType("kamra.public_api")
		public._child_ages = lambda ages: ages
		public._party = lambda rt, a, c, ages: (int(a), int(c), 0)
		public._payment_split = Mock(return_value={"pay_now": 500})
		self.pricing = types.ModuleType("kamra.pricing")
		self.pricing.capacity_overflow = Mock(return_value=(0, 0))
		self.canonical = {"amount_after_tax": 2500.5, "currency": "THB",
		                  "nightly": [{"date": "2027-01-10", "price": 1250.25}],
		                  "package": {"name": "PKG-1", "package_name": "Holiday",
		                              "package_nights": 2, "inclusions": "Breakfast",
		                              "ota_strategy": "Stop Sell", "ota_daily_rate": 99999},
		                  "stay_rules": {"minimum_nights": 2}}
		self.pricing.quote = Mock(side_effect=lambda *a, **kw: self.canonical)
		api = types.ModuleType("kamra.api")
		api._available_rooms_raw = Mock(return_value=[D(name="ROOM1"), D(name="ROOM2")])
		api._block_hold = Mock(return_value=1)
		self.api = api
		siu = types.ModuleType("kamra.siu.availability")
		siu.has_active_sius = Mock(return_value=False)
		siu.sellable_count = Mock(return_value=2)
		self.siu = siu
		modules = {"frappe": self.f, "frappe.utils": utils, "kamra.authz": auth,
		           "kamra.service_accounts": accounts, "kamra.public_api": public,
		           "kamra.pricing": self.pricing, "kamra.api": api, "kamra.siu.availability": siu}
		self.patch = patch.dict(sys.modules, modules)
		self.patch.start()
		self.addCleanup(self.patch.stop)
		spec = importlib.util.spec_from_file_location("stay_connector_fixture", ROOT / "kamra/stay_connector.py")
		self.module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(self.module)

	def quote(self, **kwargs):
		args = dict(property="HOME", room_type="HOME-TWIN", check_in_date="2027-01-10",
		            check_out_date="2027-01-12", rate_plan="HOME-BAR", adults=2)
		args.update(kwargs)
		return self.module.quote(**args)

	def test_opt_in_and_account_scope_fail_closed(self):
		for bad in (None, False, 0, "false", "true"):
			self.f.conf["stay_connector_enabled"] = bad
			with self.assertRaises(PermissionError):
				self.module.connection()
		self.f.conf["stay_connector_enabled"] = True
		for account in (None, D(enabled=0), D(enabled=1, scopes=["guest.booking"])):
			self.account = account
			with self.assertRaises(PermissionError):
				self.module.connection()
		self.f.get_all.assert_not_called()

	def test_cross_property_and_empty_permissions_before_data_access(self):
		with self.assertRaises(PermissionError):
			self.module.catalog("OTHER")
		with self.assertRaises(PermissionError):
			self.quote(property="OTHER")
		self.allowed = set()
		with self.assertRaises(PermissionError):
			self.module.connection()
		self.f.get_cached_doc.assert_not_called()
		self.pricing.quote.assert_not_called()

	def test_reservation_identity_requires_separate_scope_and_excludes_guest_data(self):
		with self.assertRaises(PermissionError):
			self.module.reservation("HOME", "RES-1")
		self.account.scopes = ["stay.reservations.read"]
		self.room.update(name="RES-1", room_type="HOME-TWIN", check_in_date="2027-01-10",
		                 check_out_date="2027-01-12", status="Confirmed", guest="SECRET-GUEST",
		                 email="guest@example.invalid")
		result = self.module.reservation("HOME", "RES-1")
		self.assertEqual(result["reservation"], "RES-1")
		self.assertEqual(result["status"], "Confirmed")
		self.assertNotIn("guest", result)
		self.assertNotIn("email", result)
		self.room.property = "OTHER"
		with self.assertRaises(PermissionError):
			self.module.reservation("HOME", "RES-1")

	def test_disabled_property_is_rejected(self):
		self.prop.disabled = 1
		self.prop["disabled"] = 1
		with self.assertRaises(PermissionError):
			self.module.catalog("HOME")
		with self.assertRaises(PermissionError):
			self.quote()

	def test_connection_lists_only_authorized_properties(self):
		self.module.connection()
		self.assertEqual(self.f.get_all.call_args.kwargs["filters"], {"name": ("in", ["HOME"]), "disabled": 0})
		self.assertFalse(self.module.connection()["capabilities"]["booking"])

	def test_catalog_contains_identifiers_without_price_masters(self):
		out = self.module.catalog("HOME")
		self.assertEqual(out["property"], "HOME")
		for call in self.f.get_all.call_args_list:
			self.assertEqual(call.kwargs["filters"], {"property": "HOME", "disabled": 0})
			self.assertFalse(set(call.kwargs["fields"]) & {"base_price", "modifier_value", "price_2_pax", "api_secret"})

	def test_quote_uses_canonical_engine_and_preserves_package_identity(self):
		out = self.quote()
		self.pricing.quote.assert_called_once_with("HOME", "HOME-TWIN", "2027-01-10", "2027-01-12",
		                                          2, 0, None, rate_plan="HOME-BAR")
		self.assertEqual(out["amount_after_tax"], "2500.50")
		self.assertEqual(out["rooms_left"], 1)
		self.assertEqual(out["package"]["name"], "PKG-1")
		self.assertNotIn("ota_strategy", out["package"])
		self.assertNotIn("ota_daily_rate", out["package"])
		self.assertFalse(out["reservation_confirmed"])

	def test_siu_inventory_and_overlapping_holds_are_canonical(self):
		self.siu.has_active_sius.return_value = True
		self.assertEqual(self.quote()["rooms_left"], 1)
		self.api._available_rooms_raw.assert_not_called()
		self.siu.sellable_count.return_value = 1
		with self.assertRaises(ValueError):
			self.quote()

	def test_foreign_or_disabled_catalog_selection_is_rejected(self):
		for values in (D(property="OTHER", disabled=0), D(property="HOME", disabled=1)):
			self.room = values
			with self.assertRaises(PermissionError):
				self.quote()
		self.pricing.quote.assert_not_called()

	def test_unavailable_missing_price_or_unsupported_occupancy_never_falls_back(self):
		self.api._available_rooms_raw.return_value = []
		with self.assertRaises(ValueError):
			self.quote()
		self.pricing.quote.assert_not_called()
		self.api._available_rooms_raw.return_value = [1, 2]
		for value in (None, "NaN", "-1"):
			self.canonical["amount_after_tax"] = value
			with self.assertRaises(ValueError):
				self.quote()
		self.pricing.capacity_overflow.return_value = (1, 1)
		with self.assertRaises(ValueError):
			self.quote()
		with self.assertRaises(ValueError):
			self.quote(children=1)

	def test_repeat_reads_do_not_write_or_cache_quotes(self):
		self.assertEqual(self.quote()["amount_after_tax"], "2500.50")
		self.canonical["amount_after_tax"] = 2700
		self.assertEqual(self.quote()["amount_after_tax"], "2700.00")
		self.assertEqual(self.pricing.quote.call_count, 2)

	def test_stay_scope_does_not_open_booking_payment_or_pin(self):
		tree = ast.parse((ROOT / "kamra/service_accounts.py").read_text(encoding="utf-8"))
		node = next(n for n in tree.body if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == "SCOPES")
		scope = ast.literal_eval(node.value)["stay.catalog"]
		self.assertEqual(scope["tools"], ())
		self.assertEqual(set(scope["rest"]), {"stay_connector.connection", "stay_connector.catalog", "stay_connector.quote"})


if __name__ == "__main__":
	unittest.main()
