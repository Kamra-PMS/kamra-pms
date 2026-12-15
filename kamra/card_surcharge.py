"""Surcharge on a card issued overseas.

A bank charges the hotel more for a card issued abroad. A property can pass
that on: Settings -> Finance -> Payment methods sets a percent (0 = off) and
the tax on it. When the desk records a card payment and ticks "Card issued
overseas", Kamra works out the surcharge on the amount being paid, posts it
as its own "Card Surcharge" line on the bill and records the payment as the
amount plus the surcharge, which is what goes through the card machine.

The surcharge line is tied to its payment by its key (card-surcharge:<payment
row>), so voiding the payment voids the surcharge with it. A refund gives
money back and leaves the surcharge: the bank keeps its fee. The desk never
types the surcharge and can't post a Card Surcharge line by hand.
"""

import frappe
from frappe import _
from frappe.utils import flt

from kamra.authz import assert_property_access, require_perm

CHARGE_TYPE = "Card Surcharge"
KEY_PREFIX = "card-surcharge:"
MAX_PERCENT = 10


def rates(property: str) -> tuple[float, float]:
	"""(surcharge percent, tax percent on it) for a property; (0, 0) when off."""
	from kamra.settings import get_setting
	pct = flt(get_setting(property, "card_surcharge_percent") or 0)
	tax = flt(get_setting(property, "card_surcharge_tax_rate") or 0)
	return (pct, tax) if pct > 0 else (0.0, 0.0)


def quote(property: str, amount: float) -> dict:
	"""What a payment of `amount` on an overseas card comes to: the surcharge,
	the tax on it and the total to put through the card machine."""
	from kamra.ledger import round_cents
	pct, tax_rate = rates(property)
	base = round_cents(flt(amount))
	surcharge = round_cents(base * pct / 100)
	tax = round_cents(surcharge * tax_rate / 100)
	return {"enabled": pct > 0, "percent": pct, "tax_rate": tax_rate, "amount": base,
	        "surcharge": surcharge, "tax": tax, "total": round_cents(base + surcharge + tax)}


@frappe.whitelist()
@require_perm("Folio", "bill")
def payment_quote(folio: str, amount: float) -> dict:
	"""For the payment form: the surcharge on paying `amount` on a folio with
	an overseas card, and the total to charge. `enabled` is false when the
	property has no card surcharge (the form then hides the tick box). The
	payment itself works the surcharge out again; nothing here is trusted."""
	prop = frappe.db.get_value("Folio", folio, "property")
	if not prop:
		frappe.throw(_("That folio does not exist."))
	assert_property_access(prop)
	if flt(amount) < 0:
		frappe.throw(_("Amount must be positive."))
	return quote(prop, flt(amount))


def refuse_by_hand(charge_type: str | None) -> None:
	"""A Card Surcharge line only comes with the card payment it belongs to."""
	if charge_type == CHARGE_TYPE:
		frappe.throw(_("A card surcharge is added by Kamra when a payment on a card issued "
		               "overseas is recorded. Tick Card issued overseas on the payment."))


def check_payment(property: str, mode: str, kind: str, amount: float) -> dict:
	"""The quote for a payment the desk marked as an overseas card, or a refusal
	saying why it can't carry one."""
	q = quote(property, amount)
	if not q["enabled"]:
		frappe.throw(_("This property has no card surcharge. Set one in Settings, "
		               "Finance, Payment methods."))
	if mode != "Card":
		frappe.throw(_("Only a card payment can carry the overseas card surcharge."))
	if kind == "Security Deposit":
		frappe.throw(_("A security deposit is given back, so it carries no card surcharge."))
	if q["surcharge"] <= 0:
		frappe.throw(_("The amount is too small to carry a surcharge."))
	return q


def post_surcharge(folio: str, q: dict, card_network: str | None,
                   card_last4: str | None) -> tuple[str, float]:
	"""Put the surcharge line on the bill. Returns its row name and what it
	came to with its tax, as the bill worked it out (a tax-exempt stay pays
	no tax on it). The caller links it to the payment with link_to_payment
	once that row exists."""
	from kamra.api import _post_folio_charge
	from kamra.localization import money_text
	prop = frappe.db.get_value("Folio", folio, "property")
	card = " ".join(x for x in (card_network, f"..{card_last4}" if card_last4 else None) if x)
	description = _("Card surcharge {0}% on {1}").format(
		f"{q['percent']:g}", money_text(prop, q["amount"]))
	if card:
		description += f" ({card})"
	pending = KEY_PREFIX + "pending:" + frappe.generate_hash(length=10)
	_post_folio_charge(folio, CHARGE_TYPE, description[:140], q["surcharge"],
	                   gst_rate=q["tax_rate"], levy=None, rate_is_final=True, key=pending)
	row = frappe.db.get_value("Folio Charge", {"parent": folio, "idempotency_key": pending},
	                          ["name", "total"], as_dict=True)
	return row.name, flt(row.total)


def link_to_payment(charge_row: str, payment_row: str) -> None:
	frappe.db.set_value("Folio Charge", charge_row, "idempotency_key",
	                    KEY_PREFIX + payment_row, update_modified=False)


def surcharge_rows(folio_doc, payment_row: str) -> list:
	"""The live (not voided) surcharge lines of one payment."""
	from kamra.folio import voided_rows
	voided = voided_rows(folio_doc)
	key = KEY_PREFIX + payment_row
	return [c for c in folio_doc.charges
	        if c.get("idempotency_key") == key and not c.get("reversal_of")
	        and not voided.get(c.name)]


def void_with_payment(folio: str, payment_row: str, reason: str) -> list[str]:
	"""Void the surcharge of a payment that is being voided. Returns the rows voided."""
	from kamra.folio import void_charge
	doc = frappe.get_doc("Folio", folio)
	done = []
	for row in surcharge_rows(doc, payment_row):
		void_charge(folio, row.name, _("payment voided: {0}").format(reason))
		done.append(row.name)
	return done
