"""Laos defaults and the localization seam; no database writes."""

from decimal import Decimal
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import frappe

from kamra import hooks, localization
from kamra.localization import laos


class TestLaosPack(unittest.TestCase):
	def test_regional_defaults(self):
		self.assertEqual(laos.DEFAULT_CURRENCY, "LAK")
		self.assertEqual(ZoneInfo(laos.DEFAULT_TIMEZONE).key, "Asia/Vientiane")
		self.assertEqual(laos.DEFAULT_NATIONALITY, "Lao")
		self.assertEqual(laos.HOME_COUNTRY_ISO3, "LAO")
		self.assertNotIn("LAK", laos.FX_CURRENCIES)
		self.assertEqual(localization.payment_modes(laos), ["Cash", "Card", "Bank Transfer"])
		self.assertNotIn("Aadhaar", localization.id_types(laos))

	def test_room_standard_rate_for_empty_percent(self):
		with patch.object(laos, "frappe") as framework:
			framework.db.get_value.return_value = None
			for doc in (None, {}, {"tax_percent": None}, {"tax_percent": ""}, {"tax_percent": 0}):
				with self.subTest(doc=doc):
					self.assertEqual(laos.calculate_room_tax("P", doc, 500), Decimal("10"))

	def test_room_type_and_property_rates_win(self):
		self.assertEqual(laos.calculate_room_tax("P", {"tax_percent": 12.5}, 500), Decimal("12.5"))
		with patch.object(laos, "frappe") as framework:
			# a property still on the old 7% keeps it until the operator changes it
			framework.db.get_value.return_value = 7
			self.assertEqual(laos.calculate_room_tax("P", {"tax_percent": 0}, 500), Decimal("7"))
			self.assertEqual(laos.fnb_tax_rate("P"), 7.0)

	def test_fnb_and_services_default_to_vat(self):
		with patch.object(laos, "frappe") as framework:
			framework.db.get_value.return_value = 0
			self.assertEqual(laos.fnb_tax_rate("P"), 10.0)
			self.assertEqual(localization.services_tax_rate(laos, "P"), 10.0)
		self.assertEqual(laos.fnb_tax_rate(None), 10.0)
		self.assertEqual(laos.tax_rate_options("P"), [0, 10])

	def test_vat_maths(self):
		# exclusive: 10% on top; inclusive: 10/110 of the gross is VAT
		net = Decimal("500000")
		self.assertEqual(net * laos.DEFAULT_VAT / 100, Decimal("50000"))
		gross = Decimal("550000")
		self.assertEqual(gross * laos.DEFAULT_VAT / (100 + laos.DEFAULT_VAT), Decimal("50000"))

	def test_invoice_context_handles_empty_property(self):
		ctx = laos.invoice_context(frappe._dict(name=None))
		self.assertEqual((ctx["tax_label"], ctx["tax_id_label"]), ("VAT", "TIN"))
		self.assertIsNone(ctx["place_of_supply"])
		self.assertEqual(ctx["split"], [("vat", Decimal("1"))])
		self.assertEqual(laos.invoice_context({"city": "Vientiane"})["place_of_supply"], "Vientiane")

	def test_locale(self):
		loc = laos.locale(frappe._dict(name=None))
		self.assertEqual((loc["currency"], loc["currency_symbol"]), ("LAK", "₭"))
		self.assertEqual(loc["tax_rates"], [0, 10])
		self.assertEqual(laos.locale({"currency": "USD"})["currency_symbol"], "USD ")

	def test_amount_in_words_uses_kip_with_no_subunit(self):
		from kamra.ledger import currency_digits
		from kamra.localization import words

		# Kip has no minor unit in use, so the table stores None rather than
		# inventing Att or borrowing Cents from another currency.
		self.assertEqual(currency_digits("LAK"), 0)
		self.assertEqual(words.CURRENCY_WORDS["LAK"], ("Kip", None))
		prop = frappe._dict(currency="LAK")
		self.assertEqual(
			localization.amount_in_words(laos, prop, 550000),
			"Kip Five Hundred Fifty Thousand Only",
		)
		self.assertEqual(
			localization.amount_in_words(laos, prop, 0),
			"Kip Zero Only",
		)
		self.assertEqual(
			localization.amount_in_words(laos, prop, 1),
			"Kip One Only",
		)
		# whole kip: no subunit name and no "point" decimals
		spoken = localization.amount_in_words(laos, prop, Decimal("1200.00"))
		self.assertEqual(spoken, "Kip One Thousand Two Hundred Only")
		self.assertNotIn("point", spoken.lower())
		for subunit in ("Att", "Cents", "Sen", "Satang", "LAK"):
			self.assertNotIn(subunit, spoken)
		self.assertEqual(
			words.amount_in_words(1200, "lak", indian=False),
			"Kip One Thousand Two Hundred Only",
		)

	def test_hook_resolves_laos(self):
		for name in ("Lao Peoples Democratic Republic", "Laos"):
			self.assertEqual(hooks.kamra_localization[name], "kamra.localization.laos")
		mapping = {key: [value] for key, value in hooks.kamra_localization.items()}
		with patch.object(localization.frappe, "get_hooks", return_value=mapping):
			self.assertIs(localization.pack_for_country("Lao Peoples Democratic Republic"), laos)
			self.assertEqual(localization.pack_for_country("Unknown").__name__, "kamra.localization.generic")
			countries = {row["country"]: row for row in localization.supported_countries()}
			self.assertEqual(countries["Lao Peoples Democratic Republic"]["currency"], "LAK")
			self.assertEqual(countries["Lao Peoples Democratic Republic"]["tax_id_label"], "TIN")

	def test_no_levy_or_country_only_integrations(self):
		self.assertFalse(hasattr(laos, "ROOM_LEVY_LABEL"))
		self.assertEqual(localization.payment_gateways(laos), [])
		self.assertFalse(hasattr(laos, "tax_return_rows"))
		self.assertFalse(hasattr(laos, "on_invoice_issued"))

	def test_no_tax_switch_charges_nothing(self):
		# a 0 rate means the standard 10%, so only the property's No tax switch says "none"
		from kamra import pricing

		with patch.object(localization, "charges_no_tax", return_value=True):
			self.assertEqual(localization.fnb_tax_rate(laos, "P"), 0.0)
			self.assertEqual(localization.services_tax_rate(laos, "P"), 0.0)
			with patch.object(localization, "pack_for", return_value=laos):
				self.assertEqual(pricing.room_gst_rate("P", {"tax_percent": 0}, Decimal("500")), Decimal(0))
		with patch.object(localization, "charges_no_tax", return_value=False), \
		     patch.object(laos, "frappe") as framework:
			framework.db.get_value.return_value = 0
			self.assertEqual(localization.fnb_tax_rate(laos, "P"), 10.0)
