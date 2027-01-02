"""India localization pack: GST (slab / fixed), SAC 996311, GSTIN, CGST/SGST,
GSTR-1. The single place the core's Indian tax behaviour lives - reference
implementation for every other country pack.

India-only integrations sit beside it in this package: Razorpay and
Cashfree payment links, the GSTR-1 export, and Kamra Verify (GSTIN lookup,
Aadhaar / ID reading). The core reaches them only through the hooks at the
bottom of this file."""

from decimal import Decimal

import frappe

FNB_GST = 5.0  # F&B / meal-plan GST rate
SERVICES_GST = 18.0  # laundry and other guest services

INVOICE_TITLE = "Tax Invoice"  # the words the tax law requires on the bill
DEFAULT_CURRENCY = "INR"
# foreign money guests bring most; Settings, Finance, Exchange rates can change it
FX_CURRENCIES = ["USD", "EUR", "GBP", "AED", "SAR", "SGD", "AUD", "JPY"]
DEFAULT_TIMEZONE = "Asia/Kolkata"
DEFAULT_NATIONALITY = "Indian"
# the financial year runs April to March: year-to-date reports start here
FINANCIAL_YEAR_START = (4, 1)
# a passport or ID card MRZ names the country by this code
HOME_COUNTRY_ISO3 = "IND"
# named in the guest privacy notice
PRIVACY_AUTHORITY = "the Data Protection Board of India"
GUEST_REPORT = "for foreign nationals, Form C to the immigration authorities"
# DPDP Rules: a guest may ask for the notice in English or any Eighth
# Schedule language; each code needs frontend/src/i18n/notice/<code>.json
NOTICE_LANGUAGES = ["hi", "kn", "ta", "te", "ml", "mr", "bn"]
# Form C / the guest register accept any of these for Indian nationals
ID_TYPES = ["Aadhaar", "Passport", "Driving License", "Voter ID", "PAN", "Other"]
ID_TYPE_HINTS = {"Aadhaar": "A masked Aadhaar (last 4 digits showing) is fine."}
# Form C also asks for the visa or OCI card a foreign national entered on
VISA_TYPES = ["Visa", "e-Visa", "OCI Card"]
VISA_SECTION = "Visa / OCI"
VISA_HINT = "A foreign guest: record the visa or OCI card they entered on."
VISA_NUMBER_LABEL = "Visa / OCI number"
VISA_PHOTO_LABEL = "Photograph the visa or OCI card"
INVOICE_TAX_NOTE = "Amounts are inclusive of GST at the rates shown."
PAYMENT_MODES = ["Cash", "Card", "UPI", "Bank Transfer"]
# notes and coins the till counts at close, largest first
CASH_DENOMINATIONS = (500, 200, 100, 50, 20, 10, 5, 2, 1)
# settled like a card but counted in its own till bucket
INSTANT_PAYMENT_MODES = ["UPI"]
# TDS a company deducts from a hotel bill (Income-tax Act): 194C for a
# contract for services (1% individual/HUF, 2% others), 194-I for
# accommodation taken on a regular basis (10%). Certified on Form 16A.
WITHHOLDING_TAXES = [
	{"code": "TDS-194C", "label": "TDS u/s 194C", "rates": [1, 2]},
	{"code": "TDS-194I", "label": "TDS u/s 194-I", "rates": [10]},
]
# Indian hotels keep a signed registration card (the hotel register the
# police may inspect), so the guided check-in makes the GRC a required step
# by default. A property can still change it in its check-in steps.
REGISTRATION_CARD_REQUIRED = True
# Face photo at check-in: a photo ID proof is the domestic requirement, not a
# live face photograph. Hide the optional profile photo for Indian guests by
# default (a property can turn it on); a foreign national's Form III asks
# for a photograph, so that stays required for them.
FACE_PHOTO_POLICY = "hidden"
FOREIGN_FACE_PHOTO_POLICY = "required"


def _dec(v):
	return Decimal(str(v or 0))


def calculate_room_tax(property, room_type_doc, nightly_rate) -> Decimal:
	"""GST rate for one room night. Slab mode: the nightly tariff picks the
	slab (<=threshold → low, else high). Fixed mode: the room type percent."""
	prop = frappe.get_cached_doc("Property", property)
	if (prop.get("gst_mode") or "Slab") == "Fixed":
		return _dec(room_type_doc.tax_percent)
	threshold = _dec(prop.get("gst_slab_threshold") or 7500)
	low = _dec(prop.get("gst_rate_low") or 5)
	high = _dec(prop.get("gst_rate_high") or 18)
	return low if _dec(nightly_rate) <= threshold else high


def fnb_tax_rate(property) -> float:
	return FNB_GST


def services_tax_rate(property) -> float:
	return SERVICES_GST


def tax_rate_options(property) -> list:
	return [0, 5, 12, 18, 28]


def invoice_context(prop_doc) -> dict:
	"""Country block for the invoice print. Values chosen to be byte-identical
	to the pre-seam hardcoding in api.folio_invoice."""
	return {
		"tax_label": "GST",
		"tax_id_label": "GSTIN",
		"service_code": {"label": "SAC", "value": "996311"},
		"sac": "996311",
		"place_of_supply": prop_doc.state,
		# CGST/SGST 50/50 split for intra-state accommodation
		"split": [("cgst", Decimal("0.5")), ("sgst", Decimal("0.5"))],
		"footer": "This is a computer-generated tax invoice under the GST Act.",
	}


# What each kind of charge actually is, in the government's vocabulary. A
# bill that mixes a room night, a restaurant cover and a laundry bag has to
# carry three codes, not the accommodation one three times.
SAC_CODES = {
	"Room": "996311",              # room or unit accommodation
	"Early Check-in": "996311",
	"Late Checkout": "996311",
	"Early Departure": "996311",   # charged for the booked room supply
	"Pet Charge": "996311",        # part of the stay, billed with the room
	"Meal Plan": "996311",         # bundled into the accommodation supply
	"Extra Guests": "996311",      # extra beds in a let unit, same supply
	"Rate Adjustment": "996311",   # a later change to a night's room rate
	"Food & Beverage": "996331",   # restaurant / outdoor catering
	"Minibar": "996331",
	"Laundry": "999712",           # washing, cleaning and dyeing
	"Spa": "999722",               # physical well-being incl. health club
	"Taxi": "996412",              # taxi services
	"Misc": "999799",              # other services n.e.c.
	"Stolen / Damaged Items": "999799",  # recovery for room items taken or broken
	# banquet line types
	"Venue Rental": "997212",      # renting of non-residential property
	"Alcohol": "996331",
	"Audio Visual": "997329",      # leasing of other goods
	"Furniture & Setup": "997329",
	"Decor": "998596",             # events, exhibitions, conventions
	"Entertainment": "998553",
	"Staffing": "998519",
	"Stationery": "999799",
	"Accommodation": "996311",
}
DEFAULT_SAC = "999799"


def service_code_for(prop_doc, charge_type: str | None = None) -> dict | None:
	"""The SAC for one line. Discounts, allowances and a go-live opening
	balance aren't a supply, so they carry no code at all."""
	if charge_type in ("Discount", "Allowance", "Opening Balance"):
		return None
	return {"label": "SAC",
	        "value": SAC_CODES.get(charge_type or "", DEFAULT_SAC)}


def tax_split(prop_doc, buyer_tax_id: str | None = None):
	"""Always CGST + SGST, and that is not an oversight.

	For hotel accommodation the place of supply is the location of the
	property (IGST Act s.12(3)(b)) - so a Delhi company staying in
	Bengaluru is still an intra-state supply and still pays CGST+SGST.
	Emitting IGST because the buyer's GSTIN is from another state is a
	common and expensive mistake; we don't make it.

	The buyer's state is still worth surfacing (see `interstate_buyer`) -
	it's the flag an accountant wants when the bill covers something that
	ISN'T accommodation, like outdoor catering at the client's own venue.
	"""
	return [("cgst", Decimal("0.5")), ("sgst", Decimal("0.5"))]


def state_code(gstin: str | None) -> str | None:
	"""The first two digits of a GSTIN are the state. Cheap way to know
	where a corporate buyer is registered without a second address field."""
	gstin = (gstin or "").strip()
	return gstin[:2] if len(gstin) >= 2 and gstin[:2].isdigit() else None


def amount_in_words(prop_doc, amount) -> str:
	from kamra.localization.words import amount_in_words as spell

	return spell(amount, prop_doc.get("currency") or "INR", indian=True)


def locale(prop_doc) -> dict:
	return {
		"currency_symbol": "₹",
		"locale": "en-IN",
		"currency": prop_doc.get("currency") or "INR",
		"tax_label": "GST",
		"tax_id_label": "GSTIN",
		"tax_rates": tax_rate_options(prop_doc.name),
	}


# ── India-only integrations ──────────────────────────────────────────────

PAYMENT_GATEWAYS = ["Razorpay", "Cashfree"]


def payment_provider(gateway: str):
	if gateway == "Cashfree":
		from kamra.localization.india import cashfree
		return cashfree
	from kamra.localization.india import razorpay
	return razorpay


def tax_return_rows(property, from_date, to_date):
	from kamra.localization.india import gst
	return gst.gstr1_rows(property, from_date, to_date)


def verify_tax_id(property, tax_id, business_name=""):
	from kamra.localization.india import verify
	return verify.verify_gstin(property, tax_id, business_name)


def verify_guest_id(property, guest, id_type, consent=0):
	from kamra.localization.india import verify
	return verify.scan_guest_id(property, guest, id_type, consent)


def read_id_scan(text):
	"""An ID scanner's text the core could not read: the Aadhaar QR."""
	from kamra.localization.india.aadhaar_qr import read
	return read(text)


def store_id_number(id_type, value):
	"""UIDAI rules: a hotel keeps an Aadhaar number masked to its last 4."""
	if id_type == "Aadhaar":
		from kamra.localization.india.aadhaar_qr import mask
		return mask(value)
	return None
