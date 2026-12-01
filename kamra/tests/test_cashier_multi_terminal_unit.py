"""Pure-Python unit tests for Item 7 (multi-counter cashier sessions & variance)."""

from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from pathlib import Path


def _load_cashier_pure():
	"""Import kamra.cashier pure helpers even when Frappe is not installed locally."""
	if "frappe" not in sys.modules:
		fake_frappe = types.ModuleType("frappe")
		fake_frappe.whitelist = lambda *a, **kw: (a[0] if a and callable(a[0]) else (lambda fn: fn))
		fake_frappe.utils = types.SimpleNamespace(now_datetime=lambda: None)
		sys.modules["frappe"] = fake_frappe
		sys.modules["frappe.utils"] = fake_frappe.utils

	if "kamra.authz" not in sys.modules:
		fake_authz = types.ModuleType("kamra.authz")
		fake_authz.require_perm = lambda *a, **kw: (lambda fn: fn)
		sys.modules["kamra.authz"] = fake_authz

	if "kamra.business_date" not in sys.modules:
		fake_bd = types.ModuleType("kamra.business_date")
		fake_bd.ensure_business_date = lambda p: "2026-12-01"
		fake_bd.get_business_date = lambda p: "2026-12-01"
		fake_bd.report_range_end = lambda d, t=None: t or d
		sys.modules["kamra.business_date"] = fake_bd

	if "kamra.settings" not in sys.modules:
		fake_settings = types.ModuleType("kamra.settings")
		fake_settings.get_setting = lambda p, k: 0
		sys.modules["kamra.settings"] = fake_settings

	path = Path(__file__).resolve().parents[1] / "cashier.py"
	spec = importlib.util.spec_from_file_location("kamra_cashier_unit", path)
	mod = importlib.util.module_from_spec(spec)
	assert spec and spec.loader
	spec.loader.exec_module(mod)
	return mod


class TestCashierMultiTerminalUnit(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.cashier = _load_cashier_pure()

	def test_acceptance_criterion_2_front_1_cash_math_and_variance(self):
		# Front 1: opening 1,000 + cash 850 (guest tendered 1,000, change 150 -> recorded 850)
		# + bank transfer 500 (excluded from drawer) + cash refund 200 -> expected 1,650
		front1_txns = [
			{"kind": "Payment", "mode": "Cash", "amount": 850},
			{"kind": "Payment", "mode": "Bank Transfer", "amount": 500},
			{"kind": "Refund", "mode": "Cash", "amount": -200},
		]
		res1 = self.cashier.compute_expected_cash(1000, front1_txns)
		self.assertEqual(res1["expected_cash"], 1650.0)
		self.assertEqual(res1["cash"], 650.0)

		# Counted 1,600 -> Short 50
		v_short = self.cashier.compute_close_variance(res1["expected_cash"], 1600)
		self.assertEqual(v_short, {"variance": -50.0, "status": "short"})

		# Exact 1,650 -> Exact 0
		v_exact = self.cashier.compute_close_variance(res1["expected_cash"], 1650)
		self.assertEqual(v_exact, {"variance": 0.0, "status": "exact"})

		# Over 1,700 -> Over +50
		v_over = self.cashier.compute_close_variance(res1["expected_cash"], 1700)
		self.assertEqual(v_over, {"variance": 50.0, "status": "over"})

		# Front 2 independent drawer (opening 2,000, no txns) stays 2,000 untouched
		res2 = self.cashier.compute_expected_cash(2000, [])
		self.assertEqual(res2["expected_cash"], 2000.0)

	def test_paid_out_drop_petty_cash_and_non_cash_modes(self):
		txns = [
			{"kind": "Payment", "mode": "Cash", "amount": 1200},
			{"kind": "Payment", "mode": "Card", "amount": 3000},
			{"kind": "Payment", "mode": "PromptPay", "amount": 900},
			{"kind": "Payment", "mode": "Foreign Cash", "amount": 500},
			{"kind": "Paid Out", "mode": "Cash", "amount": -150},
			{"kind": "Drop", "mode": "Cash", "amount": -500},
			{"kind": "Petty Cash", "mode": "Cash", "amount": -50},
		]
		res = self.cashier.compute_expected_cash(1000, txns)
		# 1000 + 1200 - 150 - 500 - 50 = 1500
		self.assertEqual(res["expected_cash"], 1500.0)
		self.assertEqual(res["paid_outs"], 150.0)
		self.assertEqual(res["drops"], 500.0)
		self.assertEqual(res["petty_cash"], 50.0)


if __name__ == "__main__":
	unittest.main()
