"""Saudi Arabia localization pack.

Hotel accommodation and hotel F&B are standard-rated VAT supplies - 15%
since July 2020. What sits beside VAT is not VAT:

  - the VAT rate comes from the Room Type's tax percent (default 15)
  - the municipality fee on accommodation (a percentage set by the
    municipality) is a levy on the guest, not tax on the operator's
    supply - post it as a normal folio charge line, like the UAE fees
  - tax invoices must quote the 15-digit VAT registration number;
    guest bills to individuals are "Simplified Tax Invoices" (ZATCA)

ZATCA (FATOORA) e-invoicing lives in kamra.zatca; the pack passes it the
fiscal events.
"""

from decimal import Decimal

import frappe

DEFAULT_VAT = Decimal("15")

DEFAULT_CURRENCY = "SAR"
# foreign money guests bring most; Settings, Finance, Exchange rates can change it
FX_CURRENCIES = ["USD", "EUR", "GBP", "AED", "INR", "PKR", "EGP"]
DEFAULT_TIMEZONE = "Asia/Riyadh"
# charged per night on the room rate; the rate is set per property
ROOM_LEVY_LABEL = "Municipality fee"
DEFAULT_NATIONALITY = "Saudi"
# a passport or ID card MRZ names the country by this code
HOME_COUNTRY_ISO3 = "SAU"
# named in the guest privacy notice (PDPL; hotels register guests in Shomoos)
PRIVACY_AUTHORITY = "the Saudi Data & AI Authority (SDAIA)"
GUEST_REPORT = "guest registration with the Shomoos security system"
# Shomoos registers every guest, children included
MINOR_IDS = "all"
# what the front desk records at check-in: citizens carry the National ID,
# residents the Iqama, GCC visitors their own national card
ID_TYPES = ["National ID", "Iqama", "Passport", "GCC ID", "Other"]
# mada is a card scheme - it books as Card so the till still balances
PAYMENT_MODES = ["Cash", "Card", "Bank Transfer"]
# notes and coins the till counts at close, largest first
CASH_DENOMINATIONS = (500, 200, 100, 50, 10, 5, 2, 1, 0.5, 0.25)


def calculate_room_tax(property, room_type_doc, nightly_rate) -> Decimal:
	"""Flat VAT - unset means the standard 15%."""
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
	return [0, 15]


def invoice_context(prop_doc) -> dict:
	return {
		"tax_label": "VAT",
		"tax_id_label": "VAT No.",
		"service_code": None,
		"sac": None,
		"place_of_supply": prop_doc.get("city") or prop_doc.get("state"),
		# national VAT, single line
		"split": [("vat", Decimal("1"))],
		"footer": "Simplified Tax Invoice - municipality fees appear as a "
		          "separate line where applicable. "
		          "This is a computer-generated invoice.",
	}


def locale(prop_doc) -> dict:
	return {
		# trailing space: "SAR 1,500" - the UI concatenates symbol+amount
		"currency_symbol": "SAR ",
		"locale": "en-SA",
		"currency": prop_doc.get("currency") or DEFAULT_CURRENCY,
		"tax_label": "VAT",
		"tax_id_label": "VAT No.",
		"tax_rates": tax_rate_options(prop_doc.name),
	}


# ── ZATCA e-invoicing ────────────────────────────────────────────────────

FISCAL_EVENTS = ("invoice_issued", "invoice_cancelled", "pos_bill_paid", "pos_refund",
                 "advance_received", "payment_refunded", "banquet_payment", "banquet_refund")


def on_fiscal_event(event: str, source_doctype: str, source_name: str, context: dict):
	"""An advance is invoiced only where ZATCA Settings says so; the final
	invoice then takes it off. Memberships and visits sold at the recreation
	desk are not e-invoiced yet."""
	from kamra import zatca
	reason = context.get("reason")
	if event == "invoice_issued":
		return zatca.issue_for_folio(source_name)
	if event == "invoice_cancelled":
		return zatca.credit_note_for_folio(
			source_name, context.get("invoice_number"), reason or "")
	if event == "pos_bill_paid":
		return zatca.issue_for_pos_order(source_name, float(context.get("tax_rate") or 0))
	if event == "pos_refund":
		return zatca.credit_note_for_pos_refund(source_name)
	if event == "advance_received":
		return zatca.issue_for_folio_advance(
			source_name, context.get("reference"), _advance_rate(
				frappe.db.get_value("Folio", source_name, "property"),
				context.get("reservation")))
	if event == "payment_refunded":
		return zatca.credit_refunded_advances(source_name, reason)
	if event == "banquet_payment":
		return zatca.issue_for_banquet_receipt(
			source_name, context.get("reference"), _advance_rate(
				frappe.db.get_value("Venue Booking", source_name, "property"), None))
	if event == "banquet_refund":
		return zatca.credit_refunded_receipts(source_name, reason)
	return None


def _advance_rate(property: str, reservation: str | None) -> float:
	"""An advance pays for the room, so it carries the room's VAT."""
	from kamra import localization as loc
	if loc.charges_no_tax(property):
		return 0.0
	if not reservation:
		return float(DEFAULT_VAT)
	from kamra.folio import _room_gst
	return _room_gst(frappe.get_doc("Reservation", reservation))


def invoice_print_block(source_doctype: str, source_name: str,
                        number: str | None = None):
	from kamra import zatca
	return zatca.print_block(source_doctype, source_name, number)
