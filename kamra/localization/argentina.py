"""Argentina: IVA, ARS, CUIT and Mercado Pago payment links.

The general IVA rate is 21% (Ley de IVA 23.349, art. 28) and covers hotel
rooms, food and drink, and guest services. A non-zero Room Type tax_percent
overrides the room rate: Frappe stores an empty Percent field as zero.
Otherwise a non-zero Property.gst_rate_low wins over 21%, so a property set
up under the generic pack keeps the rate it already charged.

Not covered: the electronic invoice (factura A/B/C/T with CAE from ARCA,
formerly AFIP), the IVA refund on rooms for foreign tourists, Ingresos
Brutos and municipal tourist fees. Kamra's print is not a fiscal invoice.
"""

from decimal import Decimal

import frappe

DEFAULT_VAT = Decimal("21")
DEFAULT_CURRENCY = "ARS"
# foreign money guests bring most; Settings, Finance, Exchange rates can change it
FX_CURRENCIES = ["USD", "EUR", "BRL", "UYU", "CLP", "PYG"]
DEFAULT_TIMEZONE = "America/Argentina/Buenos_Aires"
DEFAULT_NATIONALITY = "Argentine"
# a passport or ID card MRZ names the country by this code
HOME_COUNTRY_ISO3 = "ARG"
# named in the guest privacy notice (Ley 25.326)
PRIVACY_AUTHORITY = "the Agencia de Acceso a la Información Pública (AAIP)"
ID_TYPES = ["DNI", "Passport", "National ID", "Driving License", "Other"]
PAYMENT_MODES = ["Cash", "Card", "Bank Transfer"]
# notes and coins the till counts at close, largest first
CASH_DENOMINATIONS = (20000, 10000, 2000, 1000, 500, 200, 100, 50, 20, 10, 5, 2, 1)

PAYMENT_GATEWAYS = ["Mercado Pago"]


def payment_provider(gateway: str):
	from kamra.localization.gateways import mercado_pago
	return mercado_pago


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
	return [0, 10.5, 21]


def invoice_context(prop_doc) -> dict:
	return {
		"tax_label": "IVA",
		"tax_id_label": "CUIT",
		"service_code": None,
		"sac": None,
		"place_of_supply": prop_doc.get("city") or prop_doc.get("state"),
		"split": [("iva", Decimal("1"))],
		"footer": "Documento no válido como factura.",
	}


def locale(prop_doc) -> dict:
	currency = prop_doc.get("currency") or DEFAULT_CURRENCY
	# $ is the peso here: any other currency shows its code
	symbol = "$" if currency == DEFAULT_CURRENCY else f"{currency} "
	return {
		"currency_symbol": symbol,
		"locale": "es-AR",
		"currency": currency,
		"tax_label": "IVA",
		"tax_id_label": "CUIT",
		"tax_rates": tax_rate_options(prop_doc.get("name")),
	}
