"""United States localization pack.

The US has no national sales tax or VAT. A hotel bill carries the taxes of
the place it stands in, and they differ by state, county and city:

  - sales tax on the room, where the state taxes room rentals (New York
    does; Texas and California do not)
  - state, county and city lodging taxes (hotel, occupancy, tourism or
    transient occupancy tax). Each prints as its own line on the invoice
  - food and drink take the state plus local sales tax

So no rate is a constant here. Every rate is a property setting (Settings,
Finance, United States taxes) and starts at 0 until the operator types
what applies at that address. The room's tax rate is the sum of the room
sales tax and the three lodging taxes; the invoice splits it back into
named lines (tax_parts). A Room Type's tax percent is not read.

Long stays: most states and cities stop taxing a guest who has the room
for a long unbroken stay (a "permanent resident"). The length differs: 30
days in Texas, 90 for New York State sales tax, 180 for New York City's
local tax. The pack exempts every night of a stay booked for at least
`us_long_stay_nights` (default 30, 0 = off). A stay that only becomes long
when it is extended keeps the tax already posted; correct it by hand
where the law gives a refund.

Out of scope: per-night flat fees (New York City's $1.50 unit fee; use
the room levy as a fixed amount per night), filing returns, and sales tax
permit numbers per jurisdiction.

Sources (checked 2026-12-12):
- Texas Comptroller, hotel occupancy tax: state 6%, local taxes apart,
  permanent resident exempt at 30 consecutive days:
  https://comptroller.texas.gov/taxes/publications/96-224.php
  https://comptroller.texas.gov/taxes/hotel/faq.php
- New York State, hotel occupancy (TB-ST-331): sales tax on rooms,
  permanent resident at 90 days, 180 for the New York City local tax:
  https://www.tax.ny.gov/pubs_and_bulls/tg_bulletins/st/hotel_and_motel_occupancy.htm
"""

from decimal import Decimal

DEFAULT_CURRENCY = "USD"
# foreign money guests bring most; Settings, Finance, Exchange rates can change it
FX_CURRENCIES = ["EUR", "GBP", "CAD", "MXN", "JPY", "CNY", "AUD", "INR"]
# the property's own zone is picked in Settings; the wizard starts here
DEFAULT_TIMEZONE = "America/New_York"
DEFAULT_NATIONALITY = "American"
# a passport or ID card MRZ names the country by this code
HOME_COUNTRY_ISO3 = "USA"
ID_TYPES = ["Driver's License", "State ID", "Passport", "Other"]
PAYMENT_MODES = ["Cash", "Card", "Bank Transfer"]
# notes and coins the till counts at close, largest first
CASH_DENOMINATIONS = (100, 50, 20, 10, 5, 2, 1, 0.25, 0.1, 0.05, 0.01)

# (setting, invoice label) of the taxes a room night carries
ROOM_TAXES = (
	("us_room_sales_tax", "Sales tax"),
	("us_state_lodging_tax", "State lodging tax"),
	("us_county_lodging_tax", "County lodging tax"),
	("us_city_lodging_tax", "City lodging tax"),
)
FNB_TAX = "us_fnb_sales_tax"


def _rate(property, key) -> Decimal:
	from kamra.settings import get_setting

	return Decimal(str(get_setting(property, key) or 0))


def room_tax_lines(property) -> list[tuple[str, Decimal]]:
	"""(label, percent) of each room tax this property charges."""
	lines = [(label, _rate(property, key)) for key, label in ROOM_TAXES]
	return [(label, pct) for label, pct in lines if pct]


def calculate_room_tax(property, room_type_doc, nightly_rate) -> Decimal:
	"""Room sales tax plus state, county and city lodging tax."""
	return sum((pct for _label, pct in room_tax_lines(property)), Decimal(0))


def long_stay_exempt(property, nights: int) -> bool:
	"""A permanent resident: a stay of at least the property's limit."""
	from kamra.settings import get_setting

	limit = int(get_setting(property, "us_long_stay_nights") or 0)
	return bool(limit) and nights >= limit


def fnb_tax_rate(property) -> float:
	return float(_rate(property, FNB_TAX))


def tax_rate_options(property) -> list:
	rates = {0.0, fnb_tax_rate(property), float(calculate_room_tax(property, None, 0))}
	return sorted(rates)


def tax_parts(prop_doc, rate) -> list:
	"""The room rate splits into its named taxes; any other rate is sales
	tax (food and drink) or, typed by hand, a plain tax."""
	prop = prop_doc.get("name")
	lines = room_tax_lines(prop)
	room = sum((pct for _label, pct in lines), Decimal(0))
	rate = Decimal(str(rate or 0))
	if room and abs(rate - room) < Decimal("0.0001"):
		return [(label, pct / room) for label, pct in lines]
	if rate and abs(rate - _rate(prop, FNB_TAX)) < Decimal("0.0001"):
		return [("sales tax", Decimal(1))]
	return [("tax", Decimal(1))]


def invoice_context(prop_doc) -> dict:
	return {
		"tax_label": "Tax",
		"tax_id_label": "EIN",
		"service_code": None,
		"sac": None,
		"place_of_supply": ", ".join(
			p for p in (prop_doc.get("city"), prop_doc.get("state")) if p) or None,
		# a bill-wide split, for outlet and banquet bills: sales tax
		"split": [("sales tax", Decimal("1"))],
		"footer": "Taxes are shown by the authority that levies them. "
		          "This is a computer-generated invoice.",
	}


def locale(prop_doc) -> dict:
	currency = prop_doc.get("currency") or DEFAULT_CURRENCY
	return {
		"currency_symbol": "$" if currency == DEFAULT_CURRENCY else f"{currency} ",
		"locale": "en-US",
		"currency": currency,
		"tax_label": "Tax",
		"tax_id_label": "EIN",
		"tax_rates": tax_rate_options(prop_doc.get("name")),
	}
