"""Activity log rows about a bill were saved without the hotel when an
administrator, or anyone not tied to one hotel, did it (a cancelled invoice,
an allowance, a split or moved charge), so that hotel's log never showed
them. Fill it in from the bill. Safe to run again."""

from __future__ import annotations

import frappe


def execute():
	frappe.db.sql(
		"""update `tabAgent Action Log` l
		   join `tabFolio` f on f.name = l.reference_name
		   set l.property = f.property
		   where l.reference_doctype = 'Folio' and ifnull(l.property, '') = ''
		     and ifnull(f.property, '') != ''""")
