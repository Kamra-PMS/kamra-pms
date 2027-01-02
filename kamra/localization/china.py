"""China pack: ways to pay only (#814).

Alipay and WeChat Pay are instant modes, as UPI is India's: the guest pays by
QR from a wallet, the desk and POS record it, and the till counts it apart
from cash and card. Kamra records the payment; it does not collect it (there
is no online gateway here).

Tax, invoice wording and FX currencies are the generic pack's, unchanged: this
pack states no Chinese tax rule and files nothing (no fapiao).
"""

import frappe

from kamra.localization import generic
from kamra.localization.generic import (  # noqa: F401 - the pack interface
	FX_CURRENCIES,
	calculate_room_tax,
	fnb_tax_rate,
	invoice_context,
	tax_rate_options,
)

# the pack interface: the generic pack's, re-exported on purpose, and this pack's
# own constants, which the loader reads by name (getattr)
__all__ = ["DEFAULT_CURRENCY", "DEFAULT_TIMEZONE", "FX_CURRENCIES", "INSTANT_PAYMENT_MODES",
           "PAYMENT_MODES", "calculate_room_tax", "fnb_tax_rate", "invoice_context", "locale",
           "tax_rate_options"]

DEFAULT_CURRENCY = "CNY"
DEFAULT_TIMEZONE = "Asia/Shanghai"
DEFAULT_NATIONALITY = "Chinese"
HOME_COUNTRY_ISO3 = "CHN"
PAYMENT_MODES = ["Cash", "Card", "Alipay", "WeChat Pay", "Bank Transfer"]
INSTANT_PAYMENT_MODES = ["Alipay", "WeChat Pay"]
# A valid ID document is the requirement; facial recognition cannot be the
# only verification method when an ID is presented, so the face photo stays
# optional unless the property explicitly asks for it.
FACE_PHOTO_POLICY = "optional"
FOREIGN_FACE_PHOTO_POLICY = "optional"


def locale(prop_doc) -> dict:
	# the generic locale, falling back to yuan where it would fall back to USD
	return generic.locale(frappe._dict(
		name=prop_doc.get("name"),
		currency=prop_doc.get("currency") or DEFAULT_CURRENCY))
