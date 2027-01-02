"""Singapore localization pack.

A GST-registered hotel charges GST at 9% (since 1 January 2024) on rooms,
food and drink and other services. Most hotels add a 10% service charge,
and GST is charged on the service charge too. So the bill reads: charge,
service charge, then GST on both.

  - the room rate comes from the Room Type's tax percent (default 9), so
    a later change is typed on the room type
  - F&B and guest services take the same rate
  - the service charge is the property's room levy: named "Service charge",
    10% for a new property, with tax applied to it. Set it to 0 where the
    house charges none. Outlets keep their own service charge
  - a tax invoice must carry the words "Tax Invoice" and the hotel's GST
    registration number. A hotel that charges a service charge may show
    prices before GST, as long as it says that service charge and GST apply

A hotel that is not GST-registered must not charge GST: it types 0 on its
room types and leaves the GST registration number blank.

Sources (checked 2026-12-12):
- IRAS, GST Guide for the Hotel Industry (fourth edition, 30 Jan 2026):
  price display with a service charge (12.2), tax invoice particulars (13.2)
  https://www.iras.gov.sg/media/docs/default-source/e-tax/etaxguide_gst_gst-guide-for-hotel-industry.pdf
- IRAS, invoicing customers:
  https://www.iras.gov.sg/taxes/goods-services-tax-(gst)/basics-of-gst/invoicing-price-display-and-record-keeping/invoicing-customers
- IRAS, GST rate change 2024 (9% from 1 January 2024):
  https://www.iras.gov.sg/media/docs/default-source/e-tax/frequently-asked-questions-for-businesses-gst-rate-change-2024.pdf
"""

from decimal import Decimal

import frappe

DEFAULT_GST = Decimal("9")
DEFAULT_VAT = DEFAULT_GST  # seeds the property's flat rate in the setup wizard

INVOICE_TITLE = "Tax Invoice"  # the words IRAS requires on a tax invoice
DEFAULT_CURRENCY = "SGD"
# foreign money guests bring most; Settings, Finance, Exchange rates can change it
FX_CURRENCIES = ["USD", "EUR", "GBP", "CNY", "JPY", "AUD", "MYR", "IDR"]
DEFAULT_TIMEZONE = "Asia/Singapore"
DEFAULT_NATIONALITY = "Singaporean"
# a passport or ID card MRZ names the country by this code
HOME_COUNTRY_ISO3 = "SGP"
PRIVACY_AUTHORITY = "the Personal Data Protection Commission (PDPC)"
ID_TYPES = ["NRIC", "FIN", "Passport", "Other"]
ID_TYPE_HINTS = {"FIN": "Foreign Identification Number, on a work pass or long-term pass."}
# EVA routes can require a face photograph for ICA, but EVA is not every
# booking: keep the face photo optional by default and let a property on the
# EVA route ask for it under Privacy & data.
FACE_PHOTO_POLICY = "optional"
FOREIGN_FACE_PHOTO_POLICY = "optional"
# PayNow settles as a bank transfer; NETS as a card
PAYMENT_MODES = ["Cash", "Card", "Bank Transfer"]
# notes and coins the till counts at close, largest first
CASH_DENOMINATIONS = (1000, 100, 50, 10, 5, 2, 1, 0.5, 0.2, 0.1, 0.05)
# the customary service charge, posted as the room levy with GST on it
ROOM_LEVY_LABEL = "Service charge"
ROOM_LEVY_PERCENT = Decimal("10")


def calculate_room_tax(property, room_type_doc, nightly_rate) -> Decimal:
	"""Flat GST. Unset means the standard 9%."""
	v = room_type_doc.get("tax_percent") if room_type_doc else None
	return Decimal(str(v)) if v else DEFAULT_GST


def fnb_tax_rate(property) -> float:
	"""Hotel restaurants take the room rate (0 for a house not GST-registered)."""
	if property:
		rates = frappe.get_all(
			"Room Type", filters={"property": property, "disabled": 0}, pluck="tax_percent", limit=5)
		first = next((r for r in rates if r), None)
		if first:
			return float(first)
	return float(DEFAULT_GST)


def tax_rate_options(property) -> list:
	return [0, int(DEFAULT_GST)]


def invoice_context(prop_doc) -> dict:
	return {
		"tax_label": "GST",
		"tax_id_label": "GST Reg. No.",
		"service_code": None,
		"sac": None,
		"place_of_supply": None,
		"split": [("gst", Decimal("1"))],
		"footer": "GST is charged on the service charge, where one applies. "
		          "This is a computer-generated invoice.",
	}


def locale(prop_doc) -> dict:
	currency = prop_doc.get("currency") or DEFAULT_CURRENCY
	return {
		"currency_symbol": "S$" if currency == DEFAULT_CURRENCY else f"{currency} ",
		"locale": "en-SG",
		"currency": currency,
		"tax_label": "GST",
		"tax_id_label": "GST Reg. No.",
		"tax_rates": tax_rate_options(prop_doc.get("name")),
	}
