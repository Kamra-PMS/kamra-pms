"""Accounting export: hand closed invoices to the books. Kamra keeps the front
office; your ledger (Tally, Zoho, ERPNext, ...) keeps compliance. The tax
columns are shaped by the property's localization pack, so an India export
carries CGST/SGST and a VAT country carries a single Tax column - the core
never hardcodes it. This is the folio -> GL boundary, made downloadable and
entirely optional (IRN / live e-invoicing stays a per-country pack concern)."""

import frappe

from kamra.authz import require_perm


@frappe.whitelist()
@require_perm("Folio Ledger Entry", "export_books")
def export_invoices(property: str, from_date: str, to_date: str):
	"""Every closed invoice in the window as accounting rows: one voucher per
	invoice, taxable value, tax split (pack-shaped), party and identifiers."""
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	from kamra.api import folio_invoice
	from kamra.localization import default_currency, pack_for

	prop = frappe.get_cached_doc("Property", property)
	ctx = pack_for(property).invoice_context(prop)
	components = [c for c, _ in ctx["split"]]  # ['cgst','sgst'] or ['tax']
	ratios = {c: float(r) for c, r in ctx["split"]}

	names = frappe.get_all(
		"Folio",
		filters={"property": property, "status": "Closed",
		         "invoice_number": ["is", "set"],
		         "closed_on": ["between",
		                       [from_date + " 00:00:00", to_date + " 23:59:59"]]},
		pluck="name", order_by="closed_on asc")

	rows = []
	for fn in names:
		inv = folio_invoice(fn)
		f = inv["folio"]
		bt = inv.get("bill_to")
		taxable = round(sum(float(s["taxable"]) for s in inv["gst_summary"]), digits)
		total_tax = round(sum(float(s["total_tax"]) for s in inv["gst_summary"]), digits)
		lines = _lines_by_code(inv, components, ratios, digits)
		codes = [ln["service_code"] for ln in lines if ln["service_code"]]
		gl_codes = list(dict.fromkeys(ln["gl_code"] for ln in lines if ln["gl_code"]))
		row = {
			"invoice_number": f.get("invoice_number"),
			"date": str(f.get("closed_on"))[:10],
			"party": (bt["name"] if bt else f.get("guest_name")) or "Guest",
			"party_tax_id": (bt.get("gstin") if bt else "") or "",
			"place_of_supply": inv["property"].get("place_of_supply") or "",
			# every code the invoice carries (a stay with a dinner and a
			# laundry bag has three); `lines` splits the amounts by code
			"service_code": "; ".join(codes),
			# the GL account each line was posted with (#532); `lines`
			# splits the amounts by it
			"gl_code": "; ".join(gl_codes),
			"taxable": taxable,
			"total_tax": total_tax,
			"grand_total": round(float(f.get("grand_total") or 0), digits),
			"lines": lines,
		}
		for c in components:
			row[c] = round(total_tax * ratios[c], digits)
		rows.append(row)

	totals = {
		"invoices": len(rows),
		"taxable": round(sum(r["taxable"] for r in rows), digits),
		"total_tax": round(sum(r["total_tax"] for r in rows), digits),
		"grand_total": round(sum(r["grand_total"] for r in rows), digits),
	}
	return {
		"rows": rows,
		"components": components,           # tax column keys, in order
		"tax_label": ctx["tax_label"],      # "GST" / "Tax"
		"tax_id_label": ctx["tax_id_label"],  # "GSTIN" / "Tax ID"
		"currency": prop.get("currency") or default_currency(pack_for(property)),
		"totals": totals,
	}


def _lines_by_code(inv: dict, components: list, ratios: dict,
                   digits: int = 2) -> list[dict]:
	"""The invoice's charges grouped by the service code (SAC/HSN), GL code
	and tax rate each line carries, as the country pack codes each line
	(localization.service_code_for). A ledger import wants one item line per
	code and rate, not the accommodation code on everything. A line the pack
	leaves uncoded (India: a discount or allowance is not a supply) keeps an
	empty code."""
	from kamra.tax_split import line_split, split_parts
	groups: dict[tuple, dict] = {}
	for ln in inv.get("lines") or []:
		code = ln.get("service_code") or ""
		gl = ln.get("gl_code") or ""
		parts = line_split(ln)
		for rate, taxable, tax in split_parts(ln.get("amount"), parts) if parts else [
				(ln.get("gst_rate"), ln.get("amount"), ln.get("gst_amount"))]:
			rate = float(rate or 0)
			g = groups.setdefault((code, gl, rate), {
				"service_code": code, "gl_code": gl, "rate": rate, "taxable": 0.0,
				"total_tax": 0.0, "heads": []})
			g["taxable"] += float(taxable or 0)
			g["total_tax"] += float(tax or 0)
			head = ln.get("charge_type") or "Other"
			if head not in g["heads"]:
				g["heads"].append(head)
	out = []
	for g in groups.values():
		g["taxable"] = round(g["taxable"], digits)
		g["total_tax"] = round(g["total_tax"], digits)
		for c in components:
			g[c] = round(g["total_tax"] * ratios[c], digits)
		g["total"] = round(g["taxable"] + g["total_tax"], digits)
		g["description"] = ", ".join(g.pop("heads"))
		out.append(g)
	return out
