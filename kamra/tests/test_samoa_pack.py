"""Samoa defaults and the localization seam; no database writes."""

from decimal import Decimal
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import frappe

from kamra import hooks, localization
from kamra.localization import samoa


class TestSamoaPack(unittest.TestCase):
	def test_regional_defaults(self):
		self.assertEqual(samoa.DEFAULT_CURRENCY, "WST")
		self.assertEqual(ZoneInfo(samoa.DEFAULT_TIMEZONE).key, "Pacific/Apia")
		self.assertEqual(samoa.DEFAULT_NATIONALITY, "Samoan")
		self.assertEqual(samoa.HOME_COUNTRY_ISO3, "WSM")
		self.assertNotIn("WST", samoa.FX_CURRENCIES)
		self.assertEqual(localization.payment_modes(samoa), ["Cash", "Card", "Bank Transfer"])
		self.assertNotIn("Aadhaar", localization.id_types(samoa))

	def test_room_standard_rate_for_empty_percent(self):
		with patch.object(samoa, "frappe") as framework:
			framework.db.get_value.return_value = None
			for doc in (None, {}, {"tax_percent": None}, {"tax_percent": ""}, {"tax_percent": 0}):
				with self.subTest(doc=doc):
					self.assertEqual(samoa.calculate_room_tax("P", doc, 500), Decimal("15"))

	def test_room_type_and_property_rates_win(self):
		self.assertEqual(samoa.calculate_room_tax("P", {"tax_percent": 12.5}, 500), Decimal("12.5"))
		with patch.object(samoa, "frappe") as framework:
			framework.db.get_value.return_value = 10
			self.assertEqual(samoa.calculate_room_tax("P", {"tax_percent": 0}, 500), Decimal("10"))
			self.assertEqual(samoa.fnb_tax_rate("P"), 10.0)

	def test_fnb_and_services_default_to_vagst(self):
		with patch.object(samoa, "frappe") as framework:
			framework.db.get_value.return_value = 0
			self.assertEqual(samoa.fnb_tax_rate("P"), 15.0)
			self.assertEqual(localization.services_tax_rate(samoa, "P"), 15.0)
		self.assertEqual(samoa.fnb_tax_rate(None), 15.0)
		self.assertEqual(samoa.tax_rate_options("P"), [0, 15])

	def test_vagst_maths(self):
		# exclusive: 15% on top; inclusive: 15/115 of the gross is VAGST
		net = Decimal("200")
		self.assertEqual(net * samoa.DEFAULT_VAT / 100, Decimal("30"))
		gross = Decimal("230")
		self.assertEqual(gross * samoa.DEFAULT_VAT / (100 + samoa.DEFAULT_VAT), Decimal("30"))

	def test_invoice_context_handles_empty_property(self):
		ctx = samoa.invoice_context(frappe._dict(name=None))
		self.assertEqual((ctx["tax_label"], ctx["tax_id_label"]), ("VAGST", "TIN"))
		self.assertIsNone(ctx["place_of_supply"])
		self.assertEqual(ctx["split"], [("vagst", Decimal("1"))])
		self.assertEqual(samoa.invoice_context({"city": "Apia"})["place_of_supply"], "Apia")

	def test_locale(self):
		loc = samoa.locale(frappe._dict(name=None))
		self.assertEqual((loc["currency"], loc["currency_symbol"]), ("WST", "WST "))
		self.assertEqual(loc["tax_rates"], [0, 15])
		self.assertEqual(samoa.locale({"currency": "NZD"})["currency_symbol"], "NZD ")

	def test_hook_resolves_samoa(self):
		self.assertEqual(hooks.kamra_localization["Samoa"], "kamra.localization.samoa")
		mapping = {key: [value] for key, value in hooks.kamra_localization.items()}
		with patch.object(localization.frappe, "get_hooks", return_value=mapping):
			self.assertIs(localization.pack_for_country("Samoa"), samoa)
			self.assertEqual(localization.pack_for_country("Unknown").__name__, "kamra.localization.generic")
			countries = {row["country"]: row for row in localization.supported_countries()}
			self.assertEqual(countries["Samoa"]["currency"], "WST")
			self.assertEqual(countries["Samoa"]["tax_id_label"], "TIN")

	def test_no_levy_or_country_only_integrations(self):
		self.assertFalse(hasattr(samoa, "ROOM_LEVY_LABEL"))
		self.assertEqual(localization.payment_gateways(samoa), [])
		self.assertFalse(hasattr(samoa, "tax_return_rows"))
		self.assertFalse(hasattr(samoa, "on_invoice_issued"))
