"""Localization seam. The core PMS never knows about GST, VAT or fiscal
printers - it asks the country pack. Packs are resolved through the
`kamra_localization` hook (ERPNext regional_overrides style), so a future
`kamra_uae` app claims its country just by declaring the hook. Countries
without a pack fall back to a plain flat-tax `generic` pack.

Interface every pack implements (see india/):
  calculate_room_tax(property, room_type_doc, nightly_rate) -> Decimal
  fnb_tax_rate(property) -> float
  tax_rate_options(property) -> list[float]
  invoice_context(prop_doc) -> dict   (labels, service code, place of supply)
  locale(prop_doc) -> dict            (currency_symbol, locale, tax_label...)

Optional, for invoice printing - a pack that doesn't implement these gets
a sensible default from the accessors at the bottom of this file, so an
existing pack keeps working untouched:
  service_code_for(prop_doc, charge_type) -> dict | None   (per-LINE SAC/HSN)
  tax_split(prop_doc, buyer_tax_id) -> list[(label, share)]
  amount_in_words(prop_doc, amount) -> str
  tax_parts(prop_doc, rate) -> list[(label, share)]   (the split for ONE
      rate on the bill, where a country prints each tax of a rate apart)

Optional, for a stay long enough to be exempt from room tax (the US
permanent-resident rule): long_stay_exempt(property, nights) -> bool

Optional country integrations - absent means "not offered in this country",
and the accessors refuse rather than fall back to another country's:
  PAYMENT_GATEWAYS = [...]; payment_provider(gateway) -> module
  tax_return_rows(property, from_date, to_date) -> list[dict]
  verify_tax_id(property, tax_id, business_name) -> dict
  verify_guest_id(property, guest, id_type, consent) -> dict

Optional withholding taxes a company payer deducts from a bill (#521):
  WITHHOLDING_TAXES = [{"code", "label", "rates": [...]}]

Optional official FX source. Absent means the open market feed
(kamra.ledger.market_rates):
  market_rates(home) -> (rates, as_of)
  rates: {ISO code: home-currency units per 1 foreign unit}
"""

import importlib
from datetime import date

import frappe


def pack_for(property: str | None = None):
	"""The country pack for a property. An empty or missing country uses the
	generic pack — not India — so a property that has not said where it is
	never picks up India-only terms (OCI, Aadhaar, UPI) or treats every
	nationality as foreign against India's home nationality."""
	country = None
	if property:
		country = frappe.get_cached_value("Property", property, "country")
	if not (country or "").strip():
		from kamra.localization import generic
		return generic
	return pack_for_country(country)


def pack_for_country(country: str):
	mapping = frappe.get_hooks("kamra_localization") or {}
	target = mapping.get(country)
	if target:
		path = target[-1] if isinstance(target, (list, tuple)) else target
		try:
			return importlib.import_module(path)
		except ModuleNotFoundError:
			pass  # no pack for this country: use generic
	from kamra.localization import generic
	return generic


# ── optional pack behaviour, with defaults ───────────────────────────────
#
#   services_tax_rate(property) -> float   (laundry & other guest services)
# A pack that predates these keeps working: each accessor falls back to
# something correct-but-plain, so adding a country never means editing the
# invoice printer.


def services_tax_rate(pack, property: str | None) -> float:
	"""The tax rate on a guest service such as laundry. A pack can say so
	(India: 18% GST on services); otherwise the pack's standard rate - the
	one its F&B rate already resolves to in every flat-VAT country."""
	fn = getattr(pack, "services_tax_rate", None)
	if fn:
		return float(fn(property))
	return float(pack.fnb_tax_rate(property))


def store_id_number(pack, id_type: str | None, value: str | None) -> str | None:
	"""How a guest's ID number is kept. Core treats every ID as a plain card
	and keeps what was typed; a pack can hold a national ID differently
	(India: Aadhaar keeps only its last 4 digits). None means no rule."""
	fn = getattr(pack, "store_id_number", None)
	return fn(id_type, value) if fn else None


def read_id_scan(pack, text: str) -> dict | None:
	"""Guest fields from a national ID's own code (India: the Aadhaar QR).
	Core reads passport MRZ itself; None means the pack has no reader or
	the scan is not one it knows."""
	fn = getattr(pack, "read_id_scan", None)
	return fn(text) if fn else None


def home_country_iso3(pack) -> str | None:
	"""The 3-letter code a passport MRZ uses for the pack's own country."""
	return getattr(pack, "HOME_COUNTRY_ISO3", None)


def default_nationality(pack) -> str:
	return getattr(pack, "DEFAULT_NATIONALITY", "") or ""


def money_text(property: str | None, amount) -> str:
	"""An amount in the property's currency for server-written text (the
	activity log, alerts) - never a hardcoded rupee sign."""
	symbol, currency = "", ""
	try:
		if property:
			prop = frappe.get_cached_doc("Property", property)
			loc = pack_for(property).locale(prop)
			symbol, currency = loc.get("currency_symbol") or "", loc.get("currency") or ""
	except Exception:
		symbol = ""
	try:
		value = float(amount or 0)
	except (TypeError, ValueError):
		return f"{symbol}{amount}"
	return f"{'-' if value < 0 else ''}{symbol}{group_digits(abs(value), currency == 'INR')}"


def group_digits(value: float, lakh: bool = False) -> str:
	"""11025 -> 11,025 and 28360.4 -> 28,360.40; with lakh, 120000 -> 1,20,000
	as the desk shows rupees."""
	text = f"{value:,.2f}".removesuffix(".00")
	if not lakh:
		return text
	whole, _, frac = text.replace(",", "").partition(".")
	head, tail = whole[:-3], whole[-3:]
	groups = [head[max(i - 2, 0):i] for i in range(len(head), 0, -2)][::-1]
	return ",".join([*groups, tail]) + (f".{frac}" if frac else "")


def service_code_for(pack, prop_doc, charge_type: str | None = None):
	"""The tax service code for ONE line. A bill that mixes a room night,
	a restaurant cover and a laundry bag carries three different codes -
	printing the accommodation code against all of them is wrong."""
	fn = getattr(pack, "service_code_for", None)
	if fn:
		return fn(prop_doc, charge_type)
	return pack.invoice_context(prop_doc).get("service_code")


def tax_split(pack, prop_doc, buyer_tax_id: str | None = None):
	"""How the tax on this bill is named and divided - [(label, share)].
	Passed the buyer's tax id because in some countries who they are (and
	where) changes the answer."""
	fn = getattr(pack, "tax_split", None)
	if fn:
		return fn(prop_doc, buyer_tax_id)
	return pack.invoice_context(prop_doc)["split"]


def tax_parts(pack, prop_doc, buyer_tax_id, rate):
	"""How the tax at one rate on this bill is named and divided. A pack
	whose rates are sums of several taxes (US: state, county and city
	lodging tax on a room) names each; otherwise the bill's tax_split."""
	fn = getattr(pack, "tax_parts", None)
	if fn:
		return fn(prop_doc, rate)
	return tax_split(pack, prop_doc, buyer_tax_id)


def long_stay_exempt(pack, property: str | None, nights) -> bool:
	"""Is a stay of this many nights exempt from room tax? No pack says so
	unless it implements long_stay_exempt."""
	fn = getattr(pack, "long_stay_exempt", None)
	return bool(fn and nights and fn(property, int(nights)))


def invoice_tax_note(pack) -> str:
	"""A line under the invoice on how tax is shown (India: GST inclusive),
	or "" where the pack has none."""
	return getattr(pack, "INVOICE_TAX_NOTE", None) or ""


def amount_in_words(pack, prop_doc, amount) -> str:
	fn = getattr(pack, "amount_in_words", None)
	if fn:
		return fn(prop_doc, amount)
	from kamra.localization.words import amount_in_words as spell

	loc = pack.locale(prop_doc)
	return spell(amount, loc.get("currency") or "", indian=False)


# ── front-desk vocabulary: IDs and ways to pay ───────────────────────────
# A pack declares ID_TYPES / PAYMENT_MODES / DEFAULT_* as module constants.
# The desk offers Cash, Card and Bank Transfer everywhere. A pack may add
# its own instant / wallet modes (INSTANT_PAYMENT_MODES, e.g. India's UPI,
# Indonesia's QRIS, China's Alipay and WeChat Pay): each must also be an
# option on Folio Payment, Cashier Transaction, Banquet Receipt and POS Order, and the till keeps them in
# their own bucket (Cashier Session.system_upi).

GENERIC_ID_TYPES = ["Passport", "National ID", "Driving License", "Other"]
# country-neutral visa kinds for a foreign guest; India adds OCI Card
GENERIC_VISA_TYPES = ["Visa", "e-Visa"]
GENERIC_PAYMENT_MODES = ["Cash", "Card", "Bank Transfer"]
# modes that are not a country's: any property may record them
CORE_PAYMENT_MODES = ("Cash", "Foreign Cash", "Card", "Bank Transfer", "OTA Prepaid",
                      "Company Credit", "Payment Link", "Cheque", "Other")


# Tax a company payer withholds from a bill and certifies later (#521):
# WITHHOLDING_TAXES = [{"code", "label", "rates": [percent, ...]}]. A pack
# without one still lets Finance record a plain withholding.
GENERIC_WITHHOLDING_TAXES = [{"code": "WHT", "label": "Tax withheld", "rates": []}]


def withholding_taxes(pack) -> list[dict]:
	return [dict(t) for t in getattr(pack, "WITHHOLDING_TAXES", None)
	        or GENERIC_WITHHOLDING_TAXES]


def id_types(pack) -> list[str]:
	return list(getattr(pack, "ID_TYPES", None) or GENERIC_ID_TYPES)


def visa_types(pack) -> list[str]:
	"""Visa / entry-document kinds a foreign guest may present here.
	India lists OCI Card; every other pack stays on Visa / e-Visa."""
	return list(getattr(pack, "VISA_TYPES", None) or GENERIC_VISA_TYPES)


def visa_labels(pack) -> dict:
	"""Section copy for the foreign-guest visa fields. A pack may name its
	own (India: Visa / OCI); otherwise the wording stays country-neutral."""
	types = visa_types(pack)
	return {
		"types": types,
		"section": getattr(pack, "VISA_SECTION", None) or "Visa",
		"hint": getattr(pack, "VISA_HINT", None)
		        or "A foreign guest: record the visa they entered on.",
		"number": getattr(pack, "VISA_NUMBER_LABEL", None) or "Visa number",
		"photo": getattr(pack, "VISA_PHOTO_LABEL", None) or "Photograph the visa",
	}


def instant_payment_modes(pack) -> list[str]:
	return list(getattr(pack, "INSTANT_PAYMENT_MODES", None) or [])


def payment_modes(pack) -> list[str]:
	modes = getattr(pack, "PAYMENT_MODES", None) or GENERIC_PAYMENT_MODES
	allowed = (*GENERIC_PAYMENT_MODES, *instant_payment_modes(pack))
	return [m for m in modes if m in allowed]


def cash_denominations(pack) -> list[float]:
	"""The notes and coins a till counts at close (CASH_DENOMINATIONS),
	largest first. Empty where the pack names none: any value is counted."""
	return [float(v) for v in getattr(pack, "CASH_DENOMINATIONS", None) or ()]


def outlet_payment_modes(pack) -> list[str]:
	"""What a bill is settled with at an outlet (POS): cash, card, bank
	transfer and the pack's instant modes. A restaurant takes a transfer as
	the front desk does. Whatever a pack adds here must also be an option on
	POS Order's Payment Mode."""
	instant = instant_payment_modes(pack)
	return [m for m in payment_modes(pack)
	        if m in ("Cash", "Card", "Bank Transfer") or m in instant]


def other_payment_methods(property: str) -> list[str]:
	"""The property's own ways to pay (#814), one per line in Finance settings,
	e.g. "Alipay via Lakala". They post as Other, non-cash in the till, with
	the name kept on the payment. A name that is already a mode is dropped."""
	from kamra.settings import get_setting
	taken = {*CORE_PAYMENT_MODES, *payment_modes(pack_for(property)), "UPI",
	         "QRIS", "Alipay", "WeChat Pay"}
	out: list[str] = []
	for line in str(get_setting(property, "other_payment_methods") or "").splitlines():
		name = " ".join(line.split())[:40]
		if name and name not in taken and name not in out:
			out.append(name)
	return out[:20]


def resolve_payment_mode(property: str, mode: str | None,
                         note: str | None = None) -> tuple[str | None, str | None]:
	"""A property's own method becomes (Other, "<method> · <note>"); any other
	mode comes back as given."""
	if mode and mode not in CORE_PAYMENT_MODES and mode in other_payment_methods(property):
		note = (note or "").strip()
		return "Other", (f"{mode} · {note}" if note else mode)[:140]
	return mode, note


def assert_payment_mode(property: str, mode: str | None) -> None:
	"""Refuse a country's own mode (UPI and alike) where the property's
	pack does not offer it. The shared money writers call this."""
	if not mode or mode in CORE_PAYMENT_MODES:
		return
	modes = payment_modes(pack_for(property))
	if mode not in modes:
		frappe.throw(frappe._("{0} is not a payment mode here. Pick one of: {1}.")
		             .format(mode, ", ".join(modes)))


def default_currency(pack) -> str:
	"""The pack's home currency, for a property that has none set."""
	return getattr(pack, "DEFAULT_CURRENCY", None) or "USD"


# ── guest identity rules at check-in ─────────────────────────────────────
# A government photo ID proof is the register's requirement for an adult
# everywhere we ship a pack; that stays true by default and only the face
# photo is policy-driven. A pack may declare FACE_PHOTO_POLICY and
# FOREIGN_FACE_PHOTO_POLICY ("optional", "required" or "hidden"):
#   - "required" can be a registration rule that asks for a photograph
#     (India: foreign nationals, Form III). A property cannot switch a
#     country-required photo off; an uploaded photo ID scan can stand in for
#     the Form III photograph copy unless the property explicitly asks for a
#     face photo itself.
#   - otherwise the property's own setting (Settings > Privacy & data >
#     Guest face photo at check-in) can show, require or hide it.
# A property with no setting (or an older row before the field exists) gets
# the pack default. The generic pack and every pack without a declaration
# keep the face photo optional, never hidden and never required.
FACE_PHOTO_MODES = ("optional", "required", "hidden")
FACE_PHOTO_SETTING_OPTIONS = ("Country default", "Optional", "Required", "Hidden")
_FACE_PHOTO_OVERRIDES = {
	"Optional": "optional",
	"Required": "required",
	"Hidden": "hidden",
}


def _pack_face_photo_mode(pack, foreign: bool) -> str:
	key = "FOREIGN_FACE_PHOTO_POLICY" if foreign else "FACE_PHOTO_POLICY"
	value = getattr(pack, key, None)
	if value is None and foreign:
		value = getattr(pack, "FACE_PHOTO_POLICY", None)
	mode = str(value or "optional").strip().lower()
	return mode if mode in FACE_PHOTO_MODES else "optional"


def _property_face_photo_setting(property: str | None) -> str:
	if not property:
		return "Country default"
	try:
		raw = frappe.db.get_value("Property", property, "guest_face_photo")
	except Exception:
		raw = None
	raw = (raw or "").strip()
	return raw if raw in FACE_PHOTO_SETTING_OPTIONS else "Country default"


def face_photo_policy(pack, property: str | None = None) -> dict:
	"""Effective guest-identity policy for a pack and (optionally) a property.

	Returns the country defaults resolved with the property's override:
	  {"id_required": True,
	   "face_photo": {"domestic": mode, "foreign": mode},
	   "setting": "<country default|Optional|Required|Hidden>"}
	Modes are "optional", "required" or "hidden". A pack's "required" mode
	for a guest class (e.g. India foreign nationals, Form III) can never be
	downgraded by a property setting.
	"""
	setting = _property_face_photo_setting(property)
	override = _FACE_PHOTO_OVERRIDES.get(setting)
	domestic = _pack_face_photo_mode(pack, False)
	foreign = _pack_face_photo_mode(pack, True)

	def resolve(pack_mode: str) -> str:
		if pack_mode == "required":
			return "required"
		return override or pack_mode

	explicit_face = setting == "Required"
	return {
		"id_required": True,
		"face_photo": {"domestic": resolve(domestic), "foreign": resolve(foreign)},
		# A country's photo requirement accepts a photo ID scan (e.g. the
		# passport bio-page copy for India Form III). A property asking for
		# a face photo itself expects an actual face photo.
		"accepts_id_scan": {
			"domestic": domestic == "required" and not explicit_face,
			"foreign": foreign == "required" and not explicit_face,
		},
		"setting": setting,
	}


def face_photo_mode(pack, property: str | None, nationality: str | None) -> str:
	"""The face-photo rule for one guest: domestic/foreign comes from the
	pack's home nationality, exactly as the visa step decides it."""
	policies = face_photo_policy(pack, property)["face_photo"]
	return policies["foreign" if is_foreign_national(pack, nationality) else "domestic"]


def face_photo_required(pack, property: str | None, nationality: str | None) -> bool:
	return face_photo_mode(pack, property, nationality) == "required"


def face_photo_accepts_id_scan(pack, property: str | None, nationality: str | None) -> bool:
	"""Can a scanned photo ID satisfy this guest's photo rule? True for a
	country's Form III-style photograph rule unless the property explicitly
	asked for a face photo; false when the mode is not "required"."""
	accepts = face_photo_policy(pack, property)["accepts_id_scan"]
	return accepts["foreign" if is_foreign_national(pack, nationality) else "domestic"]


def front_desk_vocabulary(pack, property: str | None = None) -> dict:
	visa = visa_labels(pack)
	return {
		"id_types": id_types(pack),
		# a help line per ID type, e.g. which copy of a national ID is fine
		"id_type_hints": dict(getattr(pack, "ID_TYPE_HINTS", None) or {}),
		"visa_types": visa["types"],
		"visa_section": visa["section"],
		"visa_hint": visa["hint"],
		"visa_number_label": visa["number"],
		"visa_photo_label": visa["photo"],
		"payment_modes": payment_modes(pack),
		"instant_payment_modes": instant_payment_modes(pack),
		"outlet_payment_modes": outlet_payment_modes(pack),
		"default_nationality": getattr(pack, "DEFAULT_NATIONALITY", "") or "",
		"adult_age": adult_age(pack),
		"minor_ids": minor_ids(pack),
		"guest_identity": face_photo_policy(pack, property),
	}


def financial_year_start(pack, d) -> date:
	"""The first day of the financial year d falls in, from the pack's
	FINANCIAL_YEAR_START (month, day): 1 April 2026 for 10 Feb 2027 where
	the year runs from 1 April (India); 1 January where it has none."""
	from frappe.utils import getdate
	month, day = getattr(pack, "FINANCIAL_YEAR_START", (1, 1))
	d = getdate(d)
	start = date(d.year, month, day)
	return start if start <= d else date(d.year - 1, month, day)


def financial_year(pack, d) -> int:
	"""The year a date's financial year started in: 2026 for 10 Feb 2027
	where the year runs from 1 April (India), 2027 where it is the
	calendar year. Numbering that resets each year uses it."""
	return financial_year_start(pack, d).year


# ── children on the stay register (India DPDP s.9 and alike) ─────────────
# A minor is recorded with name and age only. ID details are kept only where
# registration law asks for them: by default for foreign nationals (Form C,
# TM30 and the like); a pack whose register covers every guest sets
# MINOR_IDS = "all".

def adult_age(pack) -> int:
	return int(getattr(pack, "ADULT_AGE", 18))


def minor_ids(pack) -> str:
	return getattr(pack, "MINOR_IDS", "foreign")


def is_minor(pack, age) -> bool:
	try:
		return age not in (None, "") and int(age) < adult_age(pack)
	except (TypeError, ValueError):
		return False


# Common spellings of the home country a desk/import may store instead of
# the pack's adjective (the frontend nationality list tidies these; API/MCP
# writes and old rows can still carry the country name or ISO code).
_HOME_COUNTRY_NAMES = {
	"IND": ("India", "Bharat"),
	"USA": ("United States", "United States of America", "USA", "US", "America"),
	"IDN": ("Indonesia",),
	"THA": ("Thailand",),
	"VNM": ("Vietnam", "Viet Nam"),
	"MYS": ("Malaysia",),
	"SGP": ("Singapore",),
	"ARE": ("United Arab Emirates", "UAE", "U.A.E."),
	"SAU": ("Saudi Arabia", "KSA", "Kingdom of Saudi Arabia"),
	"BRA": ("Brazil", "Brasil"),
	"NIC": ("Nicaragua",),
	"DEU": ("Germany", "Deutschland"),
	"PHL": ("Philippines",),
	"CHN": ("China", "PRC", "People's Republic of China"),
}


def home_nationality_aliases(pack) -> list[str]:
	"""Every spelling that means this pack's home country/nationality."""
	iso = (home_country_iso3(pack) or "").strip().upper()
	values = [
		default_nationality(pack),
		home_country_iso3(pack),
		*(getattr(pack, "HOME_NATIONALITY_ALIASES", None) or ()),
		*(getattr(pack, "HOME_COUNTRY_NAMES", None) or ()),
		*_HOME_COUNTRY_NAMES.get(iso, ()),
	]
	out, seen = [], set()
	for value in values:
		text = str(value or "").strip()
		key = text.casefold()
		if text and key not in seen:
			seen.add(key)
			out.append(text)
	return out


def is_home_nationality(pack, nationality: str | None) -> bool:
	nat = (nationality or "").strip().casefold()
	if not nat:
		return False
	return nat in {value.casefold() for value in home_nationality_aliases(pack)}


def is_foreign_national(pack, nationality: str | None) -> bool:
	"""A guest whose stated nationality is not the property country's own
	("Indian", "India" or a passport's "IND" in India). Blank is not
	foreign: the desk has not said. A pack with no home nationality (the
	generic pack, or a property whose country is empty) cannot tell locals
	from foreigners, so nobody is treated as foreign."""
	nat = (nationality or "").strip().casefold()
	if not nat:
		return False
	if not home_nationality_aliases(pack):
		return False
	return not is_home_nationality(pack, nationality)


def minor_id_kept(pack, nationality: str | None) -> bool:
	"""May ID details be recorded for a minor of this nationality?"""
	if minor_ids(pack) == "all":
		return True
	nat = (nationality or "").strip()
	if not nat:
		return False
	return not is_home_nationality(pack, nat)


def registration_card_required(pack) -> bool:
	"""Does registration law here expect a signed registration card (GRC)
	for every stay? The default for the guided check-in's GRC step."""
	return bool(getattr(pack, "REGISTRATION_CARD_REQUIRED", False))


def privacy_terms(pack) -> dict:
	"""Who a guest complains to, and the statutory guest report (if any)
	the hotel files - for the privacy notice where data is collected."""
	return {
		"privacy_authority": getattr(pack, "PRIVACY_AUTHORITY", None)
		                     or "your local data protection authority",
		"guest_report": getattr(pack, "GUEST_REPORT", None),
		"adult_age": adult_age(pack),
		# languages a guest may read the notice in besides the page's own
		"notice_languages": list(getattr(pack, "NOTICE_LANGUAGES", None) or []),
	}


def validate_id_type(property: str | None, id_type: str | None):
	"""An ID type must be one this property's country recognises. Values
	already on file are never re-checked - only new writes."""
	if not id_type:
		return
	allowed = id_types(pack_for(property))
	if id_type not in allowed:
		frappe.throw(
			frappe._("Unknown ID type {0}. Use one of: {1}.").format(
				id_type, ", ".join(allowed)))


def validate_visa_type(property: str | None, visa_type: str | None):
	"""A visa / entry-document type must be one this property's country
	pack lists. Empty clears the field; India alone accepts OCI Card."""
	if not visa_type:
		return
	allowed = visa_types(pack_for(property))
	if visa_type not in allowed:
		frappe.throw(
			frappe._("Pick a visa type: {0}.").format(
				", ".join(frappe._(v) for v in allowed)))


# ── country integrations: payment gateways, tax returns, verification ────
# The core keeps the entry points (create a link, settle it, export a
# return, check an ID); the pack decides whether the country has the
# integration at all and which provider runs it.


def _not_offered(what: str):
	frappe.throw(frappe._("{0} is not available for this property's country.")
	             .format(what))


def payment_gateways(pack) -> list[str]:
	"""Online gateways the desk may configure in this country."""
	if not getattr(pack, "payment_provider", None):
		return []
	return list(getattr(pack, "PAYMENT_GATEWAYS", None) or [])


def _provider(pack, gateway: str | None):
	if not gateway or gateway not in payment_gateways(pack):
		_not_offered(frappe._("The {0} payment gateway").format(gateway or "online"))
	return pack.payment_provider(gateway)


def create_gateway_link(pack, settings, **link) -> tuple[str, str]:
	"""A live payment link on the property's own gateway account.
	Returns (link id, url)."""
	return _provider(pack, settings.gateway).create_link(settings, **link)


def test_gateway_link(pack, gateway: str | None, link_id: str) -> str:
	"""Where a test-mode link points - nothing is charged."""
	return _provider(pack, gateway).test_link(link_id)


def gateway_info(pack, gateway: str | None) -> dict:
	"""What Settings shows beside the keys: webhook URL, signup link."""
	return _provider(pack, gateway).info()


def _gateway_provider_any(gateway: str):
	"""The provider for a gateway name, from whichever pack offers it. A
	webhook names its gateway before it names a property."""
	mapping = frappe.get_hooks("kamra_localization") or {}
	for target in mapping.values():
		path = target[-1] if isinstance(target, (list, tuple)) else target
		try:
			pack = importlib.import_module(path)
		except ModuleNotFoundError:
			continue
		if gateway in payment_gateways(pack):
			return pack.payment_provider(gateway)
	return None


def parse_payment_webhook(gateway: str, payload: bytes, headers: dict,
                          settings_for) -> dict | None:
	"""A gateway's "paid" callback, verified against the property's own
	keys. Returns {folio, property, link_id, amount}, or None when the
	event is not a payment we act on. A bad signature raises."""
	provider = _gateway_provider_any(gateway)
	if not provider:
		return None
	folio = provider.webhook_folio(payload)
	# a banquet milestone link carries "VB:<function>:<term>" (kamra.banquet_ops)
	banquet = (folio or "").startswith("VB:")
	if banquet:
		function = folio[3:].partition(":")[0]
		property = frappe.db.get_value("Venue Booking", function, "property")
		if not property:
			return None
	elif not folio or not frappe.db.exists("Folio", folio):
		return None
	else:
		property = frappe.db.get_value("Folio", folio, "property")
	if gateway not in payment_gateways(pack_for(property)):
		return None
	settings = settings_for(property)
	if settings.gateway != gateway:
		frappe.throw(frappe._("This property does not take payments through {0}.")
		             .format(gateway), frappe.PermissionError)
	paid = provider.verify_webhook(settings, payload, headers)
	if not paid:
		return None
	return {"folio": folio, "property": property, **paid}


def tax_return_rows(pack, property: str | None, from_date: str, to_date: str):
	fn = getattr(pack, "tax_return_rows", None)
	if not fn:
		_not_offered(frappe._("The tax return export"))
	return fn(property, from_date, to_date)


def verify_tax_id(pack, property: str, tax_id: str, business_name: str = ""):
	if not verify_released():
		frappe.throw(frappe._("Kamra Verify isn't available yet."))
	fn = getattr(pack, "verify_tax_id", None)
	if not fn:
		_not_offered(frappe._("Tax ID verification"))
	return fn(property, tax_id, business_name)


def verify_guest_id(pack, property: str, guest: str, id_type: str,
                    consent: int = 0):
	if not verify_released():
		frappe.throw(frappe._("Kamra Verify isn't available yet."))
	fn = getattr(pack, "verify_guest_id", None)
	if not fn:
		_not_offered(frappe._("Guest ID verification"))
	return fn(property, guest, id_type, consent)


def verify_released() -> bool:
	"""Kamra Verify isn't released yet: its hub service isn't live. Until it
	is, every Verify button, the Settings page and the endpoints stay off
	unless a site opts in with `kamra_verify_enabled: 1` in site config."""
	return bool(frappe.conf.get("kamra_verify_enabled"))


def integrations(pack) -> dict:
	"""Which country integrations this property has - so the desk shows a
	Verify button or a gateway picker only where they exist."""
	verify = verify_released()
	return {
		"payment_gateways": payment_gateways(pack),
		"tax_return": bool(getattr(pack, "tax_return_rows", None)),
		"verify_tax_id": verify and bool(getattr(pack, "verify_tax_id", None)),
		"verify_guest_id": verify and bool(getattr(pack, "verify_guest_id", None)),
	}


def supported_countries() -> list[dict]:
	"""Countries with a dedicated pack, and what picking one sets up - the
	setup wizard and Settings offer these. Anything else runs on the
	generic pack with the currency the operator chooses."""
	mapping = frappe.get_hooks("kamra_localization") or {}
	out = []
	for country, target in mapping.items():
		path = target[-1] if isinstance(target, (list, tuple)) else target
		try:
			pack = importlib.import_module(path)
		except ModuleNotFoundError:
			continue
		ctx = pack.invoice_context(frappe._dict(name=None))
		out.append({
			"country": country,
			"currency": getattr(pack, "DEFAULT_CURRENCY", None),
			"timezone": getattr(pack, "DEFAULT_TIMEZONE", None),
			"tax_label": ctx.get("tax_label"),
			"tax_id_label": ctx.get("tax_id_label"),
		})
	return sorted(out, key=lambda c: c["country"])


# ── statutory e-invoicing hooks ──────────────────────────────────────────
# A pack that must report invoices to its tax authority (Saudi ZATCA, and
# tomorrow others) implements on_invoice_issued / on_invoice_cancelled /
# on_pos_bill_paid. The core calls these after the bill is final; a
# failure is logged loudly but never stops the desk closing a bill - the
# record can be regenerated, a guest kept waiting at checkout cannot.


def _hook(pack, name, *args):
	fn = getattr(pack, name, None)
	if not fn:
		return None
	# all-or-nothing: a half-written record would fork the invoice chain
	sp = f"einv_{name}"
	frappe.db.savepoint(sp)
	try:
		return fn(*args)
	except Exception:
		frappe.db.rollback(save_point=sp)
		frappe.log_error(title=f"e-invoicing: {name} failed")
		return None


def on_invoice_issued(pack, folio_name: str):
	return _hook(pack, "on_invoice_issued", folio_name)


def on_invoice_cancelled(pack, folio_name: str, invoice_number: str,
                         reason: str):
	return _hook(pack, "on_invoice_cancelled", folio_name, invoice_number,
	             reason)


def on_pos_bill_paid(pack, order_name: str, tax_rate: float):
	return _hook(pack, "on_pos_bill_paid", order_name, tax_rate)


def on_pos_refund(pack, refund_name: str):
	"""Money went back on a paid outlet bill (kamra.pos_refunds)."""
	return _hook(pack, "on_pos_refund", refund_name)


def invoice_title(pack) -> str:
	"""What a settled bill is called. "Tax Invoice" only where the law asks
	for those words (a pack sets INVOICE_TITLE); everywhere else "Invoice"."""
	return getattr(pack, "INVOICE_TITLE", "Invoice")


def invoice_print_block(pack, source_doctype: str, source_name: str,
                        number: str | None = None):
	"""Whatever the authority requires ON the printed bill (ZATCA's QR and
	bilingual title) - None where nothing is required."""
	return _hook(pack, "invoice_print_block", source_doctype, source_name,
	             number)
