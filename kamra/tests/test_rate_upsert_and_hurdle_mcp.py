"""Unit tests for set_room_rate upsert/dedup, days_of_week canonicalization,
and Hurdle Rate (demand-based pricing) upsert + MCP/Assistant registration.

Runs standalone (with a lightweight in-memory Frappe double when executed
outside a Frappe bench) and covers common, uncommon, and edge cases.
"""

from __future__ import annotations

import datetime
import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


def _ensure_kamra_importable():
	repo_root = str(Path(__file__).resolve().parents[2])
	if repo_root not in sys.path:
		sys.path.insert(0, repo_root)


class _ValidationError(Exception):
	pass


class _PermissionError(Exception):
	pass


class _FakeDoc:
	def __init__(self, store: dict, doctype: str, data: dict):
		self._store = store
		self.doctype = doctype
		for k, v in data.items():
			setattr(self, k, v)
		if not hasattr(self, "name"):
			self.name = None
		if not hasattr(self, "disabled"):
			self.disabled = 0
		if not hasattr(self, "priority"):
			self.priority = 0

	def get(self, key, default=None):
		return getattr(self, key, default)

	def update(self, values: dict):
		for k, v in values.items():
			setattr(self, k, v)

	def insert(self, ignore_permissions=False):
		return self.save(ignore_permissions=ignore_permissions)

	def save(self, ignore_permissions=False):
		bucket = self._store.setdefault(self.doctype, {})
		if not self.name:
			prefix = "SEA" if self.doctype == "Season" else ("HRD" if self.doctype == "Hurdle Rate" else "DOC")
			seq = self._store["_seq"].get(self.doctype, 0) + 1
			self._store["_seq"][self.doctype] = seq
			self.name = f"{prefix}-{seq:05d}"
		self.modified = self._store["_tick"]
		self._store["_tick"] += 1
		bucket[self.name] = self
		return self

	def as_dict(self):
		return {k: v for k, v in self.__dict__.items() if not k.startswith("_")}


class _AttrDict(dict):
	def __getattr__(self, item):
		try:
			return self[item]
		except KeyError as exc:
			raise AttributeError(item) from exc


def _build_fake_frappe_env():
	store = {"_seq": {}, "_tick": 1}

	frappe_mod = types.ModuleType("frappe")
	frappe_mod.ValidationError = _ValidationError
	frappe_mod.PermissionError = _PermissionError
	frappe_mod.flags = types.SimpleNamespace(kamra_agent_call=None)
	frappe_mod.local = types.SimpleNamespace(request=None, form_dict={})

	def _(text):
		return text

	def throw(msg, exc=None):
		raise (exc or _ValidationError)(msg)

	def whitelist(*args, **kwargs):
		def deco(fn):
			return fn
		if args and callable(args[0]) and not kwargs:
			return args[0]
		return deco

	def get_roles(user=None):
		return ["System Manager", "Revenue Manager", "Kamra Agent", "Front Desk", "Hotel Admin"]

	def has_permission(*args, **kwargs):
		return True

	def _matches(doc_dict: dict, filters: dict) -> bool:
		for k, expected in (filters or {}).items():
			actual = doc_dict.get(k)
			if isinstance(expected, tuple) and len(expected) == 2:
				op, val = expected
				if op == "in":
					if actual not in val:
						return False
				elif op == "<=":
					if str(actual) > str(val):
						return False
				elif op == ">=":
					if str(actual) < str(val):
						return False
				else:
					raise ValueError(f"Unsupported filter op: {op}")
			else:
				if actual != expected:
					return False
		return True

	def get_all(doctype, filters=None, fields=None, order_by=None, as_list=False, pluck=None):
		rows = []
		for doc in list(store.get(doctype, {}).values()):
			d = doc.as_dict()
			if _matches(d, filters):
				rows.append(d)
		if order_by:
			if "priority desc" in order_by:
				rows.sort(key=lambda r: (int(r.get("priority") or 0), int(r.get("modified") or 0)), reverse=True)
			elif "modified desc" in order_by:
				rows.sort(key=lambda r: int(r.get("modified") or 0), reverse=True)
			elif "occupancy_from asc" in order_by:
				rows.sort(key=lambda r: float(r.get("occupancy_from") or 0))
		if pluck:
			return [r.get(pluck) for r in rows]
		if fields:
			if as_list:
				return [[r.get(f) for f in fields] for r in rows]
			return [_AttrDict({f: r.get(f) for f in fields}) for r in rows]
		return [_AttrDict(r) for r in rows]

	def get_doc(doctype_or_dict, name=None):
		if isinstance(doctype_or_dict, dict):
			dt = doctype_or_dict["doctype"]
			return _FakeDoc(store, dt, doctype_or_dict)
		bucket = store.get(doctype_or_dict, {})
		if name not in bucket:
			raise _ValidationError(f"{doctype_or_dict} '{name}' not found")
		return bucket[name]

	def new_doc(doctype):
		return _FakeDoc(store, doctype, {"doctype": doctype})

	def delete_doc(doctype, name, ignore_permissions=False, force=False):
		bucket = store.get(doctype, {})
		if name not in bucket:
			raise _ValidationError(f"{doctype} '{name}' not found")
		del bucket[name]

	class _FakeDB:
		def get_value(self, doctype, name, fieldname):
			doc = store.get(doctype, {}).get(name)
			if not doc:
				return None
			return doc.get(fieldname)

		def exists(self, doctype, name):
			return name in store.get(doctype, {})

	frappe_mod._ = _
	frappe_mod.throw = throw
	frappe_mod.whitelist = whitelist
	frappe_mod.get_roles = get_roles
	frappe_mod.has_permission = has_permission
	frappe_mod.get_all = get_all
	frappe_mod.get_doc = get_doc
	frappe_mod.new_doc = new_doc
	frappe_mod.delete_doc = delete_doc
	frappe_mod.db = _FakeDB()
	frappe_mod.as_json = lambda obj: __import__("json").dumps(obj, default=str)

	utils_mod = types.ModuleType("frappe.utils")

	def getdate(val=None):
		if isinstance(val, datetime.date):
			return val
		if not val:
			return datetime.date(2026, 12, 7)
		return datetime.date.fromisoformat(str(val)[:10])

	def add_days(date_val, days):
		return str(getdate(date_val) + datetime.timedelta(days=int(days)))

	def date_diff(end_val, start_val):
		return (getdate(end_val) - getdate(start_val)).days

	utils_mod.getdate = getdate
	utils_mod.add_days = add_days
	utils_mod.add_to_date = lambda dt, **kw: dt
	utils_mod.date_diff = date_diff
	utils_mod.cint = lambda x: int(x or 0)
	utils_mod.flt = lambda x: float(x or 0.0)
	utils_mod.formatdate = lambda x: str(x)
	utils_mod.get_datetime = lambda x=None: datetime.datetime(2026, 12, 7, 12, 0, 0)
	utils_mod.now_datetime = lambda: datetime.datetime(2026, 12, 7, 12, 0, 0)
	utils_mod.nowdate = lambda: "2026-12-07"
	utils_mod.get_url = lambda *a, **k: "http://localhost"
	frappe_mod.utils = utils_mod

	return store, frappe_mod, utils_mod


class RateUpsertAndHurdleMCPTests(unittest.TestCase):
	"""Common, uncommon, and edge tests for Kamra rate upsert & hurdle MCP tools."""

	@classmethod
	def setUpClass(cls):
		_ensure_kamra_importable()
		cls._saved_modules = {}
		cls._store, cls._frappe_mod, cls._utils_mod = _build_fake_frappe_env()

		for mod_name in ("frappe", "frappe.utils", "kamra.authz", "kamra.pricing", "kamra.api", "kamra.mcp_tools", "kamra.assistant"):
			if mod_name in sys.modules:
				cls._saved_modules[mod_name] = sys.modules[mod_name]

		sys.modules["frappe"] = cls._frappe_mod
		sys.modules["frappe.utils"] = cls._utils_mod

		for mod_name in ("kamra.authz", "kamra.pricing", "kamra.api", "kamra.mcp_tools", "kamra.assistant"):
			sys.modules.pop(mod_name, None)

		cls.api = importlib.import_module("kamra.api")
		cls.mcp_tools = importlib.import_module("kamra.mcp_tools")
		cls.assistant = importlib.import_module("kamra.assistant")

	@classmethod
	def tearDownClass(cls):
		for mod_name in ("frappe", "frappe.utils", "kamra.authz", "kamra.pricing", "kamra.api", "kamra.mcp_tools", "kamra.assistant"):
			if mod_name in cls._saved_modules:
				sys.modules[mod_name] = cls._saved_modules[mod_name]
			else:
				sys.modules.pop(mod_name, None)

	def setUp(self):
		self._store.clear()
		self._store["_seq"] = {}
		self._store["_tick"] = 1
		self.prop = "Test Hotel"
		self.other_prop = "Other Property"
		self.rt_std = f"{self.prop}-std"
		self.rt_balc = f"{self.prop}-balc"
		self._store["Room Type"] = {
			self.rt_std: _FakeDoc(self._store, "Room Type", {"name": self.rt_std, "room_type_name": "Standard", "property": self.prop}),
			self.rt_balc: _FakeDoc(self._store, "Room Type", {"name": self.rt_balc, "room_type_name": "Balcony", "property": self.prop}),
		}

		self.resolve_patch = patch("kamra.booking_refs.resolve_room_type", side_effect=self._resolve_rt)
		self.demand_patch = patch("kamra.pricing.demand_tier", return_value=None)
		self.money_patch = patch("kamra.localization.money_text", side_effect=lambda prop, amt: f"${amt}")
		self.log_patch = patch("kamra.savings.log_action")
		self.wh_patch = patch("kamra.webhooks.emit_rate_overridden")
		self.restrict_patch = patch("kamra.authz.restricted_properties", return_value=None)

		self.mock_resolve = self.resolve_patch.start()
		self.mock_demand = self.demand_patch.start()
		self.mock_money = self.money_patch.start()
		self.mock_log = self.log_patch.start()
		self.mock_wh = self.wh_patch.start()
		self.mock_restrict = self.restrict_patch.start()

	def tearDown(self):
		for p in (self.resolve_patch, self.demand_patch, self.money_patch, self.log_patch, self.wh_patch, self.restrict_patch):
			p.stop()

	def _resolve_rt(self, prop, val):
		v = str(val or "").strip().lower()
		if v in ("standard", "std", self.rt_std.lower()):
			return self.rt_std
		if v in ("balcony", "balc", self.rt_balc.lower()):
			return self.rt_balc
		raise _ValidationError(f"Unknown room type: {val}")

	# =========================================================================
	# 1. _normalize_days_of_week: COMMON, UNCOMMON & EDGE CASES
	# =========================================================================

	def test_days_common_english_list_and_string(self):
		self.assertEqual(self.api._normalize_days_of_week(["Mon", "Tue", "Wed"]), "Mon,Tue,Wed")
		self.assertEqual(self.api._normalize_days_of_week("Fri, Sat"), "Fri,Sat")
		self.assertIsNone(self.api._normalize_days_of_week(None))
		self.assertIsNone(self.api._normalize_days_of_week(""))

	def test_days_uncommon_order_language_and_shorthands(self):
		self.assertEqual(self.api._normalize_days_of_week(["Wed", "Mon", "Tue"]), "Mon,Tue,Wed")
		self.assertEqual(self.api._normalize_days_of_week("lun, mar, mié"), "Mon,Tue,Wed")
		self.assertEqual(self.api._normalize_days_of_week(["segunda-feira", "terça", "quarta"]), "Mon,Tue,Wed")
		self.assertEqual(self.api._normalize_days_of_week("weekend"), "Sat,Sun")
		self.assertEqual(self.api._normalize_days_of_week("weekday"), "Mon,Tue,Wed,Thu,Fri")
		self.assertEqual(self.api._normalize_days_of_week('["Sat", "Fri"]'), "Fri,Sat")

	def test_days_edge_all_seven_days_and_invalid_tokens(self):
		self.assertIsNone(self.api._normalize_days_of_week(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]))
		self.assertIsNone(self.api._normalize_days_of_week("weekday, weekend"))
		self.assertIsNone(self.api._normalize_days_of_week("all"))
		self.assertIsNone(self.api._normalize_days_of_week("*"))
		self.assertEqual(self.api._normalize_days_of_week("Mon, lunes, segunda"), "Mon")
		with self.assertRaises(_ValidationError):
			self.api._normalize_days_of_week("Funday")

	# =========================================================================
	# 2. set_room_rate UPSERT & DEDUP
	# =========================================================================

	def test_set_room_rate_common_creates_then_updates_without_duplicating(self):
		r1 = self.api.set_room_rate(self.prop, "Standard", "2026-12-08", "2026-12-08", 280, reason="Adjustment 1")
		self.assertFalse(r1["updated"])
		self.assertIsNone(r1["previous_rate"])
		self.assertEqual(len(self._store["Season"]), 1)

		r2 = self.api.set_room_rate(self.prop, "Standard", "2026-12-08", "2026-12-08", 380, reason="Adjustment 2")
		self.assertTrue(r2["updated"])
		self.assertEqual(r2["season"], r1["season"])
		self.assertEqual(r2["previous_rate"], 280.0)
		self.assertEqual(len(self._store["Season"]), 1)

	def test_set_room_rate_common_same_dates_different_weekdays_keep_two_rules(self):
		r_mid = self.api.set_room_rate(self.prop, "Standard", "2026-12-01", "2026-12-15", 250, days_of_week="Mon,Tue,Wed")
		r_wknd = self.api.set_room_rate(self.prop, "Standard", "2026-12-01", "2026-12-15", 350, days_of_week="Fri,Sat")
		self.assertNotEqual(r_mid["season"], r_wknd["season"])
		self.assertEqual(len(self._store["Season"]), 2)

		r_mid2 = self.api.set_room_rate(self.prop, "Standard", "2026-12-01", "2026-12-15", 290, days_of_week="Wed, Mon, Tue")
		self.assertTrue(r_mid2["updated"])
		self.assertEqual(r_mid2["season"], r_mid["season"])
		self.assertEqual(len(self._store["Season"]), 2)
		self.assertEqual(self._store["Season"][r_wknd["season"]].adjustment_value, 350.0)

	def test_set_room_rate_uncommon_cleans_legacy_duplicates_in_db(self):
		for rate_val in (280.0, 380.0, 380.0):
			_FakeDoc(self._store, "Season", {
				"doctype": "Season", "property": self.prop, "room_type": self.rt_std,
				"start_date": "2026-12-08", "end_date": "2026-12-08",
				"adjustment_type": "Absolute", "adjustment_value": rate_val,
				"priority": 100, "days_of_week": None, "disabled": 0,
			}).insert()
		res = self.api.set_room_rate(self.prop, "Standard", "2026-12-08", "2026-12-08", 410)
		self.assertTrue(res["updated"])
		self.assertEqual(len(res["duplicates_removed"]), 2)
		self.assertEqual(len(self._store["Season"]), 1)

	def test_set_room_rate_uncommon_ignores_disabled_and_percent_seasons(self):
		disabled_doc = _FakeDoc(self._store, "Season", {
			"doctype": "Season", "property": self.prop, "room_type": self.rt_std,
			"start_date": "2026-12-08", "end_date": "2026-12-08",
			"adjustment_type": "Absolute", "adjustment_value": 200.0,
			"priority": 100, "days_of_week": None, "disabled": 1,
		}).insert()
		pct_doc = _FakeDoc(self._store, "Season", {
			"doctype": "Season", "property": self.prop, "room_type": self.rt_std,
			"start_date": "2026-12-08", "end_date": "2026-12-08",
			"adjustment_type": "Percent", "adjustment_value": 15.0,
			"priority": 50, "days_of_week": None, "disabled": 0,
		}).insert()

		res = self.api.set_room_rate(self.prop, "Standard", "2026-12-08", "2026-12-08", 380)
		self.assertFalse(res["updated"])
		self.assertNotIn(res["season"], (disabled_doc.name, pct_doc.name))

	def test_set_room_rate_uncommon_weekend_guardrail_and_hurdle_do_not_block_midweek_rate(self):
		_FakeDoc(self._store, "Rate Guardrail", {
			"doctype": "Rate Guardrail", "property": self.prop, "room_type": self.rt_std,
			"floor_price": 500.0, "ceiling_price": 1000.0, "days_of_week": "Sat,Sun", "disabled": 0,
		}).insert()

		def weekend_only_hurdle(prop, rt, day):
			if datetime.date.fromisoformat(str(day)).strftime("%a") in ("Sat", "Sun"):
				return {"occupancy": 95.0, "min_rate": 600.0, "premium_pct": 20.0}
			return None

		self.mock_demand.side_effect = weekend_only_hurdle
		res = self.api.set_room_rate(self.prop, "Standard", "2026-12-01", "2026-12-15", 260, days_of_week="Mon,Tue,Wed")
		self.assertEqual(res["rate"], 260.0)
		with self.assertRaises(_ValidationError):
			self.api.set_room_rate(self.prop, "Standard", "2026-12-01", "2026-12-15", 550, days_of_week="weekend")

	def test_set_room_rate_edge_all_seven_days_and_invalid_inputs(self):
		r1 = self.api.set_room_rate(self.prop, "Standard", "2026-12-10", "2026-12-12", 300)
		r2 = self.api.set_room_rate(
			self.prop, "Standard", "2026-12-10", "2026-12-12", 320,
			days_of_week=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
		)
		self.assertTrue(r2["updated"])
		self.assertEqual(r2["season"], r1["season"])
		with self.assertRaises(_ValidationError):
			self.api.set_room_rate(self.prop, "Standard", "2026-12-15", "2026-12-10", 300)
		with self.assertRaises(_ValidationError):
			self.api.set_room_rate(self.prop, "Standard", "2026-12-10", "2026-12-10", 0)

	# =========================================================================
	# 3. Hurdle Rate UPSERT & DELETE
	# =========================================================================

	def test_hurdle_rate_common_create_list_upsert_delete(self):
		c1 = self.api.save_hurdle_rate(self.prop, occupancy_from=90, premium_pct=15)
		self.assertTrue(c1["ok"] and not c1["updated"])
		rows = self.api.hurdle_rates(self.prop)
		self.assertEqual(len(rows), 1)

		c2 = self.api.save_hurdle_rate(self.prop, occupancy_from=90, premium_pct=20, min_rate=450)
		self.assertTrue(c2["updated"] and c2["name"] == c1["name"])
		self.assertEqual(len(self._store["Hurdle Rate"]), 1)

		d1 = self.api.delete_hurdle_rate(property=self.prop, occupancy_from=90)
		self.assertEqual(d1["deleted"], [c1["name"]])
		self.assertEqual(len(self._store["Hurdle Rate"]), 0)

	def test_hurdle_rate_uncommon_room_specific_vs_global_and_dedup(self):
		g1 = self.api.save_hurdle_rate(self.prop, 90, premium_pct=15, room_type="all")
		s1 = self.api.save_hurdle_rate(self.prop, 90, premium_pct=25, room_type="Standard")
		self.assertNotEqual(g1["name"], s1["name"])
		self.assertEqual(len(self._store["Hurdle Rate"]), 2)

		g2 = self.api.save_hurdle_rate(self.prop, 90, premium_pct=18, room_type="*")
		self.assertTrue(g2["updated"] and g2["name"] == g1["name"])
		self.assertEqual(len(self._store["Hurdle Rate"]), 2)

	def test_hurdle_rate_edge_bounds_and_cross_property_delete(self):
		self.api.save_hurdle_rate(self.prop, 0, min_rate=200)
		self.api.save_hurdle_rate(self.prop, 100, premium_pct=50)
		with self.assertRaises(_ValidationError):
			self.api.save_hurdle_rate(self.prop, -1, premium_pct=10)
		with self.assertRaises(_ValidationError):
			self.api.save_hurdle_rate(self.prop, 101, premium_pct=10)
		with self.assertRaises(_ValidationError):
			self.api.save_hurdle_rate(self.prop, 80, premium_pct=-5)
		with self.assertRaises(_ValidationError):
			self.api.delete_hurdle_rate(property=self.prop)

		foreign = _FakeDoc(self._store, "Hurdle Rate", {
			"doctype": "Hurdle Rate", "property": self.other_prop,
			"room_type": None, "occupancy_from": 85.0, "premium_pct": 10.0, "min_rate": 0.0,
		}).insert()
		with self.assertRaises(_PermissionError):
			self.api.delete_hurdle_rate(name=foreign.name, property=self.prop)

	# =========================================================================
	# 4. MCP & Assistant Contracts
	# =========================================================================

	def test_mcp_and_assistant_tool_registration_contracts(self):
		by_name = self.mcp_tools.BY_NAME
		for tool_name in ("set_room_rate", "list_hurdle_rates", "save_hurdle_rate", "delete_hurdle_rate"):
			self.assertIn(tool_name, by_name)
			self.assertIn(tool_name, self.assistant.EXTRA_TOOLS)

		srr_schema = self.mcp_tools.input_schema(by_name["set_room_rate"])
		self.assertIn("days_of_week", srr_schema["properties"])
		self.assertFalse(by_name["list_hurdle_rates"].mutating)
		self.assertTrue(by_name["save_hurdle_rate"].mutating)
		self.assertTrue(by_name["delete_hurdle_rate"].mutating)
		self.assertIn("save_hurdle_rate", self.mcp_tools.IDEMPOTENT)
		self.assertIn("delete_hurdle_rate", self.mcp_tools.DESTRUCTIVE)

		kwargs = self.mcp_tools.prepare_arguments(
			by_name["save_hurdle_rate"],
			{"occupancy_from": 90, "premium_pct": 15, "room_type": "Standard", "unknown": "ignored"},
			self.prop,
		)
		self.assertEqual(kwargs, {
			"occupancy_from": 90,
			"premium_pct": 15,
			"room_type": "Standard",
			"property": self.prop,
		})


if __name__ == "__main__":
	unittest.main()
