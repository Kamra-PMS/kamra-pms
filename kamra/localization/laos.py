"""Laos: VAT 10%, kip (LAK) and the TIN on invoices.

Presidential Ordinance No. 003/POL of 19 March 2024 put the standard VAT
rate back to 10% (from the 7% of Law No. 01/NA of 7 August 2021); the
Ministry of Finance applied it from 1 May 2024. Hotel rooms, food and drink
and guest services are standard-rated. Each business is issued a taxpayer
identification number (TIN), which the invoice shows.

A non-zero Room Type tax_percent overrides the room rate (Frappe stores
an empty Percent field as zero). Otherwise a non-zero Property.gst_rate_low
wins over 10%, so a Laos property set up under the generic pack keeps the
rate it already charged. F&B and guest services use that property rate or
10%, never a room-type override.

Kip has no minor unit in use: Babel (CLDR) and the browser both give LAK
0 decimals, so screens and tills already show whole kip, as for VND and IDR.

Not covered, because no current official source confirmed them: a tourism
or accommodation fee, the particulars a Lao VAT invoice must show (and any
e-invoice or fiscal device requirement), exempt supplies, cash rounding and
the reporting of foreign guests' stays to the police or immigration.
Kamra's print is not an official VAT invoice and does not say it is.

Sources (checked 2026-12-24):
- Presidential Ordinance No. 003/POL on the adjustment of VAT rates
  (Lao Trade Portal, Ministry of Industry and Commerce):
  https://ftp.laotradeportal.gov.la/upload/files/legal_20240322022523.pdf
- PwC Worldwide Tax Summaries, Lao PDR, Other taxes (VAT 10%, last
  reviewed 7 December 2026):
  https://taxsummaries.pwc.com/lao-pdr/corporate/other-taxes
"""

from decimal import Decimal

import frappe

DEFAULT_VAT = Decimal("10")
DEFAULT_CURRENCY = "LAK"
# foreign money guests bring most; Settings, Finance, Exchange rates can change it
FX_CURRENCIES = ["USD", "THB", "CNY", "EUR", "VND", "KRW", "JPY"]
DEFAULT_TIMEZONE = "Asia/Vientiane"
DEFAULT_NATIONALITY = "Lao"
# a passport or ID card MRZ names the country by this code
HOME_COUNTRY_ISO3 = "LAO"
ID_TYPES = ["National ID", "Passport", "Driving License", "Other"]
PAYMENT_MODES = ["Cash", "Card", "Bank Transfer"]


def _property_rate(property) -> Decimal:
	# the generic pack's flat rate, kept for properties created before this pack
	value = frappe.db.get_value("Property", property, "gst_rate_low") if property else None
	return Decimal(str(value)) if value else DEFAULT_VAT


def calculate_room_tax(property, room_type_doc, nightly_rate) -> Decimal:
	value = room_type_doc.get("tax_percent") if room_type_doc else None
	return Decimal(str(value)) if value else _property_rate(property)


def fnb_tax_rate(property) -> float:
	return float(_property_rate(property))


def services_tax_rate(property) -> float:
	return float(_property_rate(property))


def tax_rate_options(property) -> list:
	return [0, 10]


def invoice_context(prop_doc) -> dict:
	return {
		"tax_label": "VAT",
		"tax_id_label": "TIN",
		"service_code": None,
		"sac": None,
		"place_of_supply": prop_doc.get("city") or prop_doc.get("state"),
		"split": [("vat", Decimal("1"))],
		"footer": "This is a computer-generated invoice.",
	}


def locale(prop_doc) -> dict:
	currency = prop_doc.get("currency") or DEFAULT_CURRENCY
	return {
		"currency_symbol": "₭" if currency == DEFAULT_CURRENCY else f"{currency} ",
		"locale": "lo-LA",
		"currency": currency,
		"tax_label": "VAT",
		"tax_id_label": "TIN",
		"tax_rates": tax_rate_options(prop_doc.get("name")),
	}
