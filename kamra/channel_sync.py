"""Shared validation for the saved ARI horizon and one-off push overrides."""

from decimal import Decimal, InvalidOperation

import frappe
from frappe import _

MAX_SYNC_DAYS = 730


def sync_days(conn, days=None) -> int:
	"""Use the saved Days to push unless the caller supplies an override.

	Missing legacy values use the setup defaults: Beds24 365, others 90.
	Zero, negatives, fractions and values above the supported window fail
	closed instead of silently expanding a request to a default horizon.
	"""
	value = conn.get("sync_days") if days is None else days
	if value is None or value == "":
		value = 365 if conn.provider == "Beds24" else 90
	try:
		number = Decimal(str(value))
		if number.is_finite() and 1 <= number <= MAX_SYNC_DAYS and number == number.to_integral_value():
			return int(number)
	except (InvalidOperation, ValueError):
		pass
	frappe.throw(_("Days to push must be a whole number between 1 and {0}.").format(MAX_SYNC_DAYS))
