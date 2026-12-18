"""Samoa: VAGST 15%, tala (WST) and the TIN on invoices.

The Ministry for Revenue says VAGST (value added goods and services tax)
of 15% is added to the price of most goods and services a registered
business supplies in Samoa. Registration is required above SAT$130,000
turnover a year; this pack assumes a registered hotel. Each business is
issued a Taxpayer Identification Number (TIN), which the invoice shows.

A non-zero Room Type tax_percent overrides the room rate (Frappe stores
an empty Percent field as zero). Otherwise a non-zero Property.gst_rate_low
wins over 15%, so a Samoa property set up under the generic pack keeps the
rate it already charged. F&B and guest services use that property rate or
15%, never a room-type override.

Not covered: the Tax Invoice Monitoring System (TIMS / TaxCore) fiscal
invoicing that hotels in a TIMS group must issue through an accredited POS
or E-SDC; Kamra's invoice is not a TIMS fiscal invoice. Not covered either,
because no current official source confirmed them: a per-night hotel or
tourism levy (the Hotel Levies Act 1972 exists, its current rate and use
were not confirmed), the exact particulars a VAGST tax invoice must show,
zero-rated and exempt supplies, rounding rules and cash denominations.

Sources (checked 2026-12-18):
- Ministry for Revenue, Inland Revenue Services, "Type of Taxes that apply
  in Samoa" (VAGST 15%, SAT$130,000 threshold, TIN, TIMS):
  https://revenue.gov.ws/inland-revenue-services/
"""

from decimal import Decimal

import frappe

DEFAULT_VAT = Decimal("15")
DEFAULT_CURRENCY = "WST"
# foreign money guests bring most; Settings, Finance, Exchange rates can change it
FX_CURRENCIES = ["NZD", "AUD", "USD", "EUR", "FJD"]
DEFAULT_TIMEZONE = "Pacific/Apia"
DEFAULT_NATIONALITY = "Samoan"
# a passport or ID card MRZ names the country by this code
HOME_COUNTRY_ISO3 = "WSM"
ID_TYPES = ["Passport", "National ID", "Driving License", "Other"]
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
	return [0, 15]


def invoice_context(prop_doc) -> dict:
	return {
		"tax_label": "VAGST",
		"tax_id_label": "TIN",
		"service_code": None,
		"sac": None,
		"place_of_supply": prop_doc.get("city") or prop_doc.get("state"),
		"split": [("vagst", Decimal("1"))],
		"footer": "This is a computer-generated invoice.",
	}


def locale(prop_doc) -> dict:
	currency = prop_doc.get("currency") or DEFAULT_CURRENCY
	return {
		# the Ministry for Revenue writes tala amounts as SAT$; a property
		# billing in another currency shows that currency's code
		"currency_symbol": "SAT$" if currency == DEFAULT_CURRENCY else f"{currency} ",
		"locale": "en-WS",
		"currency": currency,
		"tax_label": "VAGST",
		"tax_id_label": "TIN",
		"tax_rates": tax_rate_options(prop_doc.get("name")),
	}
