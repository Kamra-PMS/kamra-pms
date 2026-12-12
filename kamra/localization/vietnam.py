"""Vietnam localization pack.

Hotel rooms and hotel food and drink are VAT supplies at the standard 10%
(VAT Law 48/2024/QH15). National Assembly Resolution 204/2025/QH15 and
Decree 174/2025/ND-CP cut that to 8% from 1 July 2025 to 31 December 2026
for goods and services at 10%, except the sectors in the decree's
appendices (telecoms, finance, banking, insurance, real estate, metals,
mining, goods under special consumption tax). Accommodation and food
service are not excluded, so they take 8% until the end of 2026.

  - the rate comes from the Room Type's tax percent. Unset means 8% up
    to 31 December 2026 and 10% from 1 January 2027, read on the day the
    stay is priced. A booking made in 2026 for nights in 2027 is priced at
    8%: type 10 on the room type from late December, or requote
  - if the cut is extended again, type 8 on the room type and change
    REDUCED_VAT_UNTIL here
  - hotel F&B and guest services take the same rate
  - the bill quotes the seller's tax code (mã số thuế, MST)

The legal VAT invoice (hóa đơn giá trị gia tăng) is an e-invoice issued
through a provider connected to the tax authority (Decree 123/2020/ND-CP,
amended by Decree 70/2025/ND-CP). Kamra's print is not that e-invoice and
does not say it is. Issuing it, and registering foreign guests' temporary
residence with the local police, are out of scope for this pack.

Sources (checked 2026-12-12):
- Decree 174/2025/ND-CP, 8% from 1 July 2025 to 31 December 2026:
  https://vanban.chinhphu.vn/?pageid=27160&docid=214310
- Government news on the cut and its end date:
  https://baochinhphu.vn/giam-thue-gia-tri-gia-tang-tu-01-7-2025-den-het-31-12-2026-10225070118590677.htm
No extension into 2027 was found on official sources on 12 December 2026.
"""

from datetime import date
from decimal import Decimal

import frappe
from frappe.utils import getdate, nowdate

DEFAULT_VAT = Decimal("10")  # VAT Law 48/2024/QH15
REDUCED_VAT = Decimal("8")  # Decree 174/2025/ND-CP
REDUCED_VAT_UNTIL = date(2026, 12, 31)

DEFAULT_CURRENCY = "VND"
# foreign money guests bring most; Settings, Finance, Exchange rates can change it
FX_CURRENCIES = ["USD", "EUR", "KRW", "JPY", "CNY", "AUD", "SGD", "THB"]
DEFAULT_TIMEZONE = "Asia/Ho_Chi_Minh"
DEFAULT_NATIONALITY = "Vietnamese"
# a passport or ID card MRZ names the country by this code
HOME_COUNTRY_ISO3 = "VNM"
ID_TYPES = ["CCCD", "Passport", "Other"]
ID_TYPE_HINTS = {"CCCD": "Citizen ID card (Căn cước công dân or the newer Căn cước)."}
# VietQR and other bank QR codes settle as a bank transfer
PAYMENT_MODES = ["Cash", "Card", "Bank Transfer"]
# notes the till counts at close, largest first (coins are rarely used)
CASH_DENOMINATIONS = (500000, 200000, 100000, 50000, 20000, 10000, 5000, 2000, 1000)


def standard_rate(today=None) -> Decimal:
	"""The rate a hotel charges with no rate of its own typed: 8% while
	Decree 174/2025 runs, 10% after."""
	return REDUCED_VAT if getdate(today or nowdate()) <= REDUCED_VAT_UNTIL else DEFAULT_VAT


def calculate_room_tax(property, room_type_doc, nightly_rate) -> Decimal:
	v = room_type_doc.get("tax_percent") if room_type_doc else None
	return Decimal(str(v)) if v else standard_rate()


def fnb_tax_rate(property) -> float:
	"""Hotel restaurants take the same rate as the rooms."""
	if property:
		rates = frappe.get_all(
			"Room Type", filters={"property": property, "disabled": 0}, pluck="tax_percent", limit=5)
		first = next((r for r in rates if r), None)
		if first:
			return float(first)
	return float(standard_rate())


def tax_rate_options(property) -> list:
	return [0, int(REDUCED_VAT), int(DEFAULT_VAT)]


def invoice_context(prop_doc) -> dict:
	return {
		"tax_label": "VAT (Thuế GTGT)",
		"tax_id_label": "Mã số thuế (MST)",
		"service_code": None,
		"sac": None,
		"place_of_supply": prop_doc.get("city") or prop_doc.get("state"),
		"split": [("vat", Decimal("1"))],
		"footer": "The VAT invoice (hóa đơn giá trị gia tăng) is the e-invoice "
		          "issued through the hotel's e-invoice provider. This bill is not "
		          "that invoice.",
	}


def locale(prop_doc) -> dict:
	currency = prop_doc.get("currency") or DEFAULT_CURRENCY
	return {
		"currency_symbol": "₫" if currency == DEFAULT_CURRENCY else f"{currency} ",
		"locale": "vi-VN",
		"currency": currency,
		"tax_label": "VAT",
		"tax_id_label": "MST",
		"tax_rates": tax_rate_options(prop_doc.get("name")),
	}
