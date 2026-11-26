"""Thailand localization pack.

Thai hotel rooms and hotel F&B are standard-rated VAT supplies - 7%
(the reduced rate, extended year after year; the statutory 10% has not
applied since 1999). So this is a flat-rate pack:

  - the rate comes from the Room Type's tax percent (default 7), so if
    the statutory rate ever changes the operator types the new number
    on the room type
  - the customary 10% service charge is NOT VAT - it is itself a
    VATable part of the bill; post it as a normal folio charge line
  - tax invoices quote the 13-digit Tax ID (TIN) and should say
    "ใบกำกับภาษี" (tax invoice)

No per-night tourism levy exists today (the proposed 300-baht entry
fee was never implemented). e-Tax Invoice (ETDA) filing is out of
scope for the pack - a connected service can wire it later without
touching this seam.
"""

from decimal import Decimal

import frappe

DEFAULT_VAT = Decimal("7")

INVOICE_TITLE = "Tax Invoice"  # the words the tax law requires on the bill
DEFAULT_CURRENCY = "THB"
# foreign money guests bring most; Settings, Finance, Exchange rates can change it
FX_CURRENCIES = ["USD", "EUR", "GBP", "CNY", "JPY", "AUD", "SGD", "INR"]
DEFAULT_TIMEZONE = "Asia/Bangkok"
DEFAULT_NATIONALITY = "Thai"
# a passport or ID card MRZ names the country by this code
HOME_COUNTRY_ISO3 = "THA"
# Manual RR4 preparation is country-specific. Its official workbook export
# stays disabled until the current template and matching codebooks are verified.
RR4_REGISTER = True
ID_TYPES = ["Thai ID Card", "Passport", "Driving License", "Other"]
PAYMENT_MODES = ["Cash", "Card", "Bank Transfer"]
# notes and coins the till counts at close, largest first
CASH_DENOMINATIONS = (1000, 500, 100, 50, 20, 10, 5, 2, 1)


def calculate_room_tax(property, room_type_doc, nightly_rate) -> Decimal:
	"""Flat VAT - no slabs, no per-tariff switching. Unset means the
	standard 7%."""
	v = room_type_doc.get("tax_percent") if room_type_doc else None
	return Decimal(str(v)) if v else DEFAULT_VAT


def fnb_tax_rate(property) -> float:
	"""Hotel restaurants are the same standard-rated VAT supply."""
	rates = frappe.get_all(
		"Room Type", filters={"property": property, "disabled": 0},
		pluck="tax_percent", limit=5)
	first = next((r for r in rates if r), None)
	return float(first) if first else float(DEFAULT_VAT)


def tax_rate_options(property) -> list:
	return [0, 7]


def invoice_context(prop_doc) -> dict:
	return {
		"tax_label": "VAT (ภาษีมูลค่าเพิ่ม)",
		"tax_id_label": "Tax ID",
		"service_code": None,
		"sac": None,
		"place_of_supply": prop_doc.get("city") or prop_doc.get("state"),
		# national VAT, single line - no centre/state split
		"split": [("vat", Decimal("1"))],
		"footer": "ใบกำกับภาษี / Tax Invoice - "
		          "This is a computer-generated invoice.",
	}


def locale(prop_doc) -> dict:
	return {
		"currency_symbol": "฿",
		"locale": "th-TH",
		"currency": prop_doc.get("currency") or "THB",
		"tax_label": "VAT",
		"tax_id_label": "Tax ID",
		"tax_rates": tax_rate_options(prop_doc.name),
	}
