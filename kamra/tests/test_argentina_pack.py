"""Argentina defaults and the localization seam; no database writes."""

from decimal import Decimal
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import frappe

from kamra import hooks, localization
from kamra.localization import argentina
from kamra.localization.gateways import mercado_pago


class TestArgentinaPack(unittest.TestCase):
	def test_regional_defaults(self):
		self.assertEqual(argentina.DEFAULT_CURRENCY, "ARS")
		self.assertEqual(ZoneInfo(argentina.DEFAULT_TIMEZONE).key, "America/Argentina/Buenos_Aires")
		self.assertEqual(argentina.HOME_COUNTRY_ISO3, "ARG")
		self.assertNotIn("ARS", argentina.FX_CURRENCIES)
		self.assertIn("DNI", localization.id_types(argentina))
		self.assertNotIn("Aadhaar", localization.id_types(argentina))

	def test_tax_rates(self):
		with patch.object(argentina, "frappe") as framework:
			framework.db.get_value.return_value = 0
			for doc in (None, {}, {"tax_percent": None}, {"tax_percent": 0}):
				self.assertEqual(argentina.calculate_room_tax("P", doc, 1000), Decimal("21"))
			self.assertEqual(argentina.fnb_tax_rate("P"), 21.0)
			self.assertEqual(localization.services_tax_rate(argentina, "P"), 21.0)
			# a property's own rate, then a room type's, wins
			framework.db.get_value.return_value = 10.5
			self.assertEqual(argentina.calculate_room_tax("P", {}, 1000), Decimal("10.5"))
			self.assertEqual(argentina.calculate_room_tax("P", {"tax_percent": 5}, 1000), Decimal("5"))

	def test_invoice_and_locale(self):
		ctx = argentina.invoice_context(frappe._dict(name=None))
		self.assertEqual((ctx["tax_label"], ctx["tax_id_label"]), ("IVA", "CUIT"))
		self.assertEqual(argentina.locale({})["currency_symbol"], "$")
		self.assertEqual(argentina.locale({"currency": "USD"})["currency_symbol"], "USD ")

	def test_hook_and_gateway(self):
		mapping = {key: [value] for key, value in hooks.kamra_localization.items()}
		with patch.object(localization.frappe, "get_hooks", return_value=mapping):
			self.assertIs(localization.pack_for_country("Argentina"), argentina)
			self.assertIs(localization._gateway_provider_any("Mercado Pago"), mercado_pago)
			self.assertEqual(localization._gateway_provider_any("Razorpay").GATEWAY, "Razorpay")
		self.assertEqual(localization.payment_gateways(argentina), ["Mercado Pago"])
