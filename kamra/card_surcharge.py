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
types the surcharge, can't post a Card Surcharge line by hand, and can't
void, move or split one: it leaves the bill only through its payment.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from kamra.authz import assert_property_access, require_perm

CHARGE_TYPE = "Card Surcharge"
KEY_PREFIX = "card-surcharge:"
MAX_PERCENT = 10


def rates(property: str) -> tuple[float, float]:
	"""(surcharge percent, tax percent on it) for a property; (0, 0) when off."""
	from kamra.settings import get_setting
	# the ceiling holds on every path, not only when Settings saves it
	pct = min(flt(get_setting(property, "card_surcharge_percent") or 0), MAX_PERCENT)
	tax = max(flt(get_setting(property, "card_surcharge_tax_rate") or 0), 0.0)
	return (pct, tax) if pct > 0 else (0.0, 0.0)


def _digits(property: str) -> int:
	"""Decimals the surcharge is kept to: the currency's when bills are
	rounded, else at least cents (as the bill keeps them)."""
	from kamra.ledger import home_digits, rounding_on
	digits = home_digits(property)
	return digits if rounding_on(property) else max(digits, 2)


def quote(property: str, amount: float, exempt: bool = False) -> dict:
	"""What a payment of `amount` on an overseas card comes to: the surcharge,
	the tax on it and the total to put through the card machine, each to the
	currency's decimals (whole units for yen, unless the property keeps every
	decimal). A tax-exempt bill carries the surcharge with no tax."""
	from kamra.ledger import round_to
	digits = _digits(property)
	pct, tax_rate = rates(property)
	if exempt:
		tax_rate = 0.0
	base = round_to(flt(amount), digits)
	surcharge = round_to(base * pct / 100, digits)
	tax = round_to(surcharge * tax_rate / 100, digits)
	return {"enabled": pct > 0, "percent": pct, "tax_rate": tax_rate, "amount": base,
	        "surcharge": surcharge, "tax": tax, "total": round_to(base + surcharge + tax, digits)}


def folio_quote(folio, amount: float) -> dict:
	"""quote() for a loaded folio, with its tax exemption."""
	return quote(folio.property, amount, exempt=bool(cint(folio.get("tax_exempt"))))


@frappe.whitelist()
@require_perm("Folio", "bill")
def payment_quote(folio: str, amount: float) -> dict:
	"""For the payment form: the surcharge on paying `amount` on a folio with
	an overseas card, and the total to charge. `enabled` is false when the
	property has no card surcharge (the form then hides the tick box). The
	payment itself works the surcharge out again; nothing here is trusted."""
	row = frappe.db.get_value("Folio", folio, ["property", "tax_exempt"], as_dict=True)
	if not row:
		frappe.throw(_("That folio does not exist."))
	assert_property_access(row.property)
	if flt(amount) < 0:
		frappe.throw(_("Amount must be positive."))
	return folio_quote(row, flt(amount))


def refuse_by_hand(charge_type: str | None) -> None:
	"""A Card Surcharge line only comes with the card payment it belongs to."""
	if charge_type == CHARGE_TYPE:
		frappe.throw(_("A card surcharge is added by Kamra when a payment on a card issued "
		               "overseas is recorded. Tick Card issued overseas on the payment."))


def refuse_loose(row) -> None:
	"""A live Card Surcharge line leaves the bill only with its payment: void
	or refund the payment instead of voiding, moving or splitting the line."""
	if row.charge_type == CHARGE_TYPE and not row.get("reversal_of"):
		frappe.throw(_("A card surcharge goes with its card payment. Void the payment "
		               "to take the surcharge off, or refund the payment."))


def check_payment(folio, mode: str, kind: str, amount: float) -> dict:
	"""The quote for a payment the desk marked as an overseas card, or a refusal
	saying why it can't carry one."""
	q = folio_quote(folio, amount)
	if not q["enabled"]:
		frappe.throw(_("This property has no card surcharge. Set one in Settings, "
		               "Finance, Payment methods."))
	if mode != "Card":
		frappe.throw(_("Only a card payment can carry the overseas card surcharge."))
	if kind == "Security Deposit":
		frappe.throw(_("A security deposit is given back, so it carries no card surcharge."))
	# ponytail: an Advance moves between ledgers at check-in and cancellation;
	# allow it once that path is tested with a surcharge on it
	if kind != "Payment":
		frappe.throw(_("Only a payment against the bill carries the card surcharge."))
	if folio.status == "Closed":
		frappe.throw(_("This bill is closed, so a card surcharge can't be added to it."))
	if q["surcharge"] <= 0:
		frappe.throw(_("The amount is too small to carry a surcharge."))
	return q


def post_surcharge(folio: str, q: dict, card_network: str | None,
                   card_last4: str | None) -> str:
	"""Put the surcharge line on the bill, at the quote's tax rate (0 on a
	tax-exempt bill). Returns its row name; the caller links it to the
	payment with link_to_payment once that row exists."""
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
	return frappe.db.get_value("Folio Charge", {"parent": folio, "idempotency_key": pending})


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


def standing(folio_doc, payment_row: str) -> float:
	"""What the live surcharge of one payment came to with its tax: the part
	of the payment a refund does not give back, rounded as the quote was."""
	from kamra.ledger import round_to
	digits = _digits(folio_doc.property)
	return sum(round_to(c.total, digits) for c in surcharge_rows(folio_doc, payment_row))


def void_with_payment(folio: str, payment_row: str, reason: str) -> list[str]:
	"""Void the surcharge of a payment that is being voided. Returns the rows voided."""
	from kamra.folio import void_charge
	doc = frappe.get_doc("Folio", folio)
	done = []
	for row in surcharge_rows(doc, payment_row):
		void_charge(folio, row.name, _("payment voided: {0}").format(reason), with_payment=True)
		done.append(row.name)
	return done
