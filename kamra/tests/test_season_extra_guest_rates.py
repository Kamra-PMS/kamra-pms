"""Unit tests for Season extra adult and extra child nightly price overrides."""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import sys
import types
import unittest
from decimal import Decimal


class _AttrDict(dict):
	__getattr__ = dict.get

	def as_dict(self):
		return dict(self)


def _install_frappe_stubs():
	saved = {}
	for name in ("frappe", "frappe.utils", "kamra.localization"):
		saved[name] = sys.modules.get(name)

	frappe_mod = types.ModuleType("frappe")
	frappe_mod._ = lambda s: s
	frappe_mod._dict = lambda d=None, **kw: _AttrDict(**(d or {}), **kw)
	frappe_mod.flags = _AttrDict()
	frappe_mod.db = _AttrDict(get_value=lambda *a, **k: None)

	utils_mod = types.ModuleType("frappe.utils")
	utils_mod.add_days = lambda d, n: d
	utils_mod.cint = lambda v: int(v or 0)
	utils_mod.date_diff = lambda a, b: 0
	utils_mod.flt = lambda v, p=None: float(v or 0)
	utils_mod.getdate = lambda v: v if isinstance(v, dt.date) else dt.date.fromisoformat(str(v)[:10])
	utils_mod.nowdate = lambda: "2026-12-19"
	frappe_mod.utils = utils_mod

	loc_mod = types.ModuleType("kamra.localization")
	loc_mod.default_currency = lambda *a, **k: "USD"
	loc_mod.pack_for = lambda *a, **k: _AttrDict()

	sys.modules["frappe"] = frappe_mod
	sys.modules["frappe.utils"] = utils_mod
	sys.modules["kamra.localization"] = loc_mod
	return saved


class SeasonExtraGuestRatesTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls._saved = _install_frappe_stubs()
		sys.modules.pop("kamra.pricing", None)
		import kamra.pricing as pricing
		cls.pricing = pricing

	@classmethod
	def tearDownClass(cls):
		sys.modules.pop("kamra.pricing", None)
		for name, prev in cls._saved.items():
			if prev is None:
				sys.modules.pop(name, None)
			else:
				sys.modules[name] = prev

	def test_seasoned_rate_extra_adult_and_child_overrides(self):
		pricing = self.pricing
		rt = _AttrDict(
			name="Hotel-std",
			base_occupancy=2,
			base_price=200,
			single_occupancy_price=0,
			extra_adult_price=100,
			child_price=100,
			adults_capacity=4,
			children_capacity=4,
			children_within_base_occupancy=0,
			small_group_max_adults=0,
			small_group_price_per_adult=0,
			small_group_days=None,
		)

		# Percent 50% without overrides -> scales base + extra adult + child
		pct_plain = _AttrDict(adjustment_type="Percent", adjustment_value=50, extra_adult_price=0, child_price=0)
		self.assertEqual(pricing.seasoned_rate(pct_plain, rt, 3, 1), Decimal("600"))

		# Percent 50% with both overrides -> base*1.5 + explicit overrides
		pct_both = _AttrDict(adjustment_type="Percent", adjustment_value=50, extra_adult_price=120, child_price=80)
		self.assertEqual(pricing.seasoned_rate(pct_both, rt, 2, 0), Decimal("300"))
		self.assertEqual(pricing.seasoned_rate(pct_both, rt, 3, 0), Decimal("420"))
		self.assertEqual(pricing.seasoned_rate(pct_both, rt, 2, 1), Decimal("380"))
		self.assertEqual(pricing.seasoned_rate(pct_both, rt, 3, 1), Decimal("500"))

		# Percent 50% with only child override -> (base + extra_adult)*1.5 + child_override
		pct_child_only = _AttrDict(adjustment_type="Percent", adjustment_value=50, extra_adult_price=0, child_price=80)
		self.assertEqual(pricing.seasoned_rate(pct_child_only, rt, 3, 1), Decimal("530"))

		# Absolute 350 without overrides -> flat 350
		abs_plain = _AttrDict(adjustment_type="Absolute", adjustment_value=350, extra_adult_price=0, child_price=0)
		self.assertEqual(pricing.seasoned_rate(abs_plain, rt, 2, 0), Decimal("350"))
		self.assertEqual(pricing.seasoned_rate(abs_plain, rt, 3, 1), Decimal("350"))

		# Absolute 350 with overrides -> flat base 350 + explicit overrides
		abs_both = _AttrDict(adjustment_type="Absolute", adjustment_value=350, extra_adult_price=120, child_price=80)
		self.assertEqual(pricing.seasoned_rate(abs_both, rt, 2, 0), Decimal("350"))
		self.assertEqual(pricing.seasoned_rate(abs_both, rt, 3, 0), Decimal("470"))
		self.assertEqual(pricing.seasoned_rate(abs_both, rt, 3, 1), Decimal("550"))

		# Amount +50 with extra_adult override 120 -> 200+50 + 120 = 370
		amt_override = _AttrDict(adjustment_type="Amount", adjustment_value=50, extra_adult_price=120, child_price=0)
		self.assertEqual(pricing.seasoned_rate(amt_override, rt, 3, 0), Decimal("370"))

	def test_season_fields_and_doctype_metadata(self):
		self.assertIn("extra_adult_price", self.pricing.SEASON_FIELDS)
		self.assertIn("child_price", self.pricing.SEASON_FIELDS)
		path = pathlib.Path(__file__).resolve().parents[1] / "kamra" / "doctype" / "season" / "season.json"
		data = json.loads(path.read_text(encoding="utf-8"))
		self.assertIn("extra_adult_price", data["field_order"])
		self.assertIn("child_price", data["field_order"])
		fieldnames = {f["fieldname"] for f in data["fields"]}
		self.assertIn("extra_adult_price", fieldnames)
		self.assertIn("child_price", fieldnames)


if __name__ == "__main__":
	unittest.main()
