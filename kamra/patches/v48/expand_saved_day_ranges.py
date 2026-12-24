"""Seasons, rate guardrails and rate restrictions saved with a day range
("mon-fri") were read as the first day only (#1024). Rewrite each range as
a day list. A value with a token that isn't a day is left as it is, for
the property to correct. Safe to run twice: day lists have no range left."""

import frappe

from kamra.pricing import canonical_days_of_week, expand_day_ranges


def execute():
	for doctype in ("Season", "Rate Guardrail", "Rate Restriction"):
		for row in frappe.get_all(doctype, filters={"days_of_week": ("like", "%-%")},
		                          fields=["name", "days_of_week"]):
			expanded = expand_day_ranges(row.days_of_week)
			if expanded is None:
				continue
			try:
				fixed = canonical_days_of_week(expanded)
			except frappe.ValidationError:
				continue
			frappe.db.set_value(doctype, row.name, "days_of_week", fixed, update_modified=False)
