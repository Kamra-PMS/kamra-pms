"""Unit tests for manager-privileged closed Holiday Package overrides."""

from __future__ import annotations

import datetime as dt
import sys
import types
import unittest


class _AttrDict(dict):
	__getattr__ = dict.get

	def __setattr__(self, k, v):
		self[k] = v

	def as_dict(self):
		return dict(self)


class _ValidationError(Exception):
	pass


class _PermissionError(Exception):
	pass


def _install_stubs():
	saved = {}
	for name in ("frappe", "frappe.utils", "kamra.localization"):
		saved[name] = sys.modules.get(name)

	frappe = types.ModuleType("frappe")
	frappe.ValidationError = _ValidationError
	frappe.PermissionError = _PermissionError
	frappe._ = lambda s: s
	frappe._dict = lambda d=None, **kw: _AttrDict(**(d or {}), **kw)
	frappe.flags = _AttrDict()
	frappe.session = _AttrDict(user="manager@example.com")
	frappe._fake_roles = ["Revenue Manager"]
	frappe.get_roles = lambda *a, **k: list(frappe._fake_roles)
	frappe.throw = lambda msg, exc=_ValidationError, title=None: (_ for _ in ()).throw(exc(msg))
	frappe.db = _AttrDict(get_value=lambda *a, **k: None)

	frappe._fake_seasons = []
	frappe._fake_packages = [
		_AttrDict(
			name="PKG-00001",
			package_name="New Year Package",
			room_type=None,
			start_date="2026-12-30",
			end_date="2027-01-03",
			package_nights=3,
			minimum_nights=3,
			non_refundable=1,
			advance_percent=50.0,
			priority=20,
			disabled=0,
		)
	]

	def _get_all(doctype, filters=None, fields=None, order_by=None):
		if doctype == "Season":
			return list(frappe._fake_seasons)
		if doctype == "Holiday Package":
			return [p for p in frappe._fake_packages if not p.get("disabled")]
		return []

	frappe.get_all = _get_all

	utils = types.ModuleType("frappe.utils")

	def _getdate(v):
		return v if isinstance(v, dt.date) else dt.date.fromisoformat(str(v)[:10])

	utils.getdate = _getdate
	utils.add_days = lambda d, n: str(_getdate(d) + dt.timedelta(days=int(n)))
	utils.date_diff = lambda a, b: (_getdate(a) - _getdate(b)).days
	utils.cint = lambda v: int(v or 0)
	utils.flt = lambda v, p=None: float(v or 0)
	utils.nowdate = lambda: "2026-12-21"
	frappe.utils = utils

	loc = types.ModuleType("kamra.localization")
	loc.default_currency = lambda *a, **k: "USD"
	loc.pack_for = lambda *a, **k: _AttrDict()

	sys.modules["frappe"] = frappe
	sys.modules["frappe.utils"] = utils
	sys.modules["kamra.localization"] = loc
	return frappe, saved


class PackageOverrideUnitTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.frappe, cls._saved = _install_stubs()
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

	def setUp(self):
		self.frappe._fake_seasons = []

	def test_stay_season_rules_enforces_package_by_default_and_skips_minimum_when_overridden(self):
		rules = self.pricing.stay_season_rules("Test Hotel", "2026-12-30", "2027-01-01", "Test Hotel-std")
		self.assertEqual(rules["minimum_nights"], 3)
		self.assertEqual(rules["package"], "New Year Package")

		overridden = self.pricing.stay_season_rules(
			"Test Hotel", "2026-12-30", "2027-01-01", "Test Hotel-std",
			skip_package_minimum=True,
		)
		self.assertEqual(overridden["minimum_nights"], 0)
		# only the minimum stay is skipped: the package's payment terms hold
		self.assertEqual(overridden["package"], "New Year Package")
		self.assertTrue(overridden["non_refundable"])
		self.assertEqual(overridden["advance_percent"], 50.0)

	def test_stay_season_rules_preserves_season_minimum_nights_when_package_ignored(self):
		self.frappe._fake_seasons = [
			_AttrDict(
				season_name="Peak Season",
				start_date="2026-12-20",
				end_date="2027-01-10",
				days_of_week=None,
				minimum_nights=2,
				non_refundable=0,
				full_payment=0,
				no_small_group=0,
				is_holiday=0,
				advance_percent=0,
			)
		]
		rules = self.pricing.stay_season_rules(
			"Test Hotel", "2026-12-30", "2027-01-01", "Test Hotel-std",
			skip_package_minimum=True,
		)
		self.assertEqual(rules["minimum_nights"], 2)
		self.assertEqual(rules["season"], "Peak Season")


if __name__ == "__main__":
	unittest.main()
