"""China's ways to pay (#814); no database writes. That every pack's modes are
options on the doctypes storing them is checked in test_indonesia_pack."""

import unittest
from unittest.mock import patch

import frappe

from kamra import hooks, localization
from kamra.localization import china, generic, india

WALLETS = ["Alipay", "WeChat Pay"]


class TestChinaPack(unittest.TestCase):
	def test_hook_resolves_china(self):
		self.assertEqual(hooks.kamra_localization["China"], "kamra.localization.china")

	def test_wallets_at_the_desk_and_outlet(self):
		modes = ["Cash", "Card", *WALLETS, "Bank Transfer"]
		self.assertEqual(localization.payment_modes(china), modes)
		self.assertEqual(localization.outlet_payment_modes(china), modes)
		self.assertEqual(localization.instant_payment_modes(china), WALLETS)

	def test_the_till_keeps_wallets_out_of_the_drawer(self):
		from kamra import cashier
		rows = [frappe._dict(kind=k, mode=m, total=t) for k, m, t in (
			("Payment", "Cash", 100), ("Payment", "Alipay", 200),
			("Payment", "WeChat Pay", 300), ("Refund", "Alipay", -50))]
		with patch.object(cashier, "frappe") as fake, \
				patch.object(localization, "pack_for", return_value=china):
			fake.db.sql.return_value = rows
			fake.get_doc.return_value = frappe._dict(property="P", opening_float=0)
			t = cashier._recompute_session_totals("S", persist=False)
		self.assertEqual((t["cash"], t["upi"], t["card"], t["other"]), (100, 450, 0, 0))
		self.assertEqual(t["expected_cash"], 100)

	def test_wallets_are_refused_elsewhere(self):
		for pack in (generic, india):
			with patch.object(localization, "pack_for", return_value=pack):
				for mode in WALLETS:
					with self.subTest(pack=pack.__name__, mode=mode), \
							self.assertRaises(frappe.ValidationError):
						localization.assert_payment_mode("P", mode)
		with patch.object(localization, "pack_for", return_value=china):
			for mode in WALLETS:
				localization.assert_payment_mode("P", mode)

	def test_tax_is_generic_and_gateways_are_alipay_and_wechat_pay(self):
		for name in ("calculate_room_tax", "fnb_tax_rate", "tax_rate_options",
		             "invoice_context"):
			self.assertIs(getattr(china, name), getattr(generic, name))
		self.assertEqual(localization.payment_gateways(china), WALLETS)
		self.assertTrue(
			localization.test_gateway_link(china, "Alipay", "lnk_1")
			.startswith("https://openapi.alipay.com/test/lnk_1")
		)
		self.assertTrue(
			localization.test_gateway_link(china, "WeChat Pay", "lnk_2")
			.startswith("https://pay.weixin.qq.com/test/lnk_2")
		)

	def test_wallet_webhooks_verify_signature_and_extract_folio(self):
		import json
		for gw, mod, header in (
			("Alipay", china.alipay, "x-alipay-signature"),
			("WeChat Pay", china.wechat_pay, "x-wechat-signature"),
		):
			payload = json.dumps({
				"trade_status": "TRADE_SUCCESS",
				"out_trade_no": f"{gw}-link-1",
				"total_amount": 388.0,
				"notes": {"folio": "FOL-0001"},
			}).encode()
			self.assertEqual(mod.webhook_folio(payload), "FOL-0001")
			settings = frappe._dict(
				get_password=lambda field, raise_exception=False: "cn-secret"
			)
			sig = mod.signature("cn-secret", payload)
			verified = mod.verify_webhook(settings, payload, {header: sig})
			self.assertEqual(verified, {"link_id": f"{gw}-link-1", "amount": 388.0})
			with self.assertRaises(frappe.PermissionError):
				mod.verify_webhook(settings, payload, {header: "forged"})
