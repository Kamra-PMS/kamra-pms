"""An outlet whose menu prices already include its tax and / or its levy
(POS Outlet: Menu prices include tax / the levy). The two switches read the
same way as the room ones (`pricing.room_net_rate`):

    levy taxed:     menu price = before x (1 + levy) x (1 + tax)
    levy untaxed:   menu price = before x (1 + tax + levy)

with only the charges that are switched on taken out.

A bill keeps its lines before tax and levy - what reports, refunds, stock
costing, e-invoices and the room bill have always read - and keeps the menu
price beside each line. With tax inside the price the guest pays what the menu
says: the tax is what is left of it, never worked out again from a rounded base.

`frontend/src/lib/posPrices.ts` does the same sums for a bill still in the cart.
"""

from __future__ import annotations

from frappe.utils import cint, flt

# a line before tax and levy keeps what it takes to add back to the menu price
LINE_DIGITS = 6
# the columns hold 9 decimals; this only clears float noise from a total
TOTAL_DIGITS = 9

FLAGS = ("prices_include_tax", "prices_include_levy")
# what `before_charges` reads off an outlet
OUTLET_FIELDS = [*FLAGS, "gst_rate", "levy_percent", "levy_taxable"]


def included(row) -> bool:
	"""Whether a bill's (or an outlet's) menu prices contain a charge."""
	return any(cint(row.get(f)) for f in FLAGS)


def tax_rate(outlet) -> float:
	"""An outlet's tax % as its bills take it: the default where it was never
	set, a 0 stays 0."""
	rate = outlet.get("gst_rate")
	return 5.0 if rate is None else float(rate)


def divisor(row, tax: float, levy: float, levy_taxable) -> float:
	"""What a menu price is divided by to get the price before the charges it
	contains. `row` carries the two switches; `tax` and `levy` are percentages."""
	t = flt(tax) / 100 if cint(row.get("prices_include_tax")) else 0.0
	lv = flt(levy) / 100 if cint(row.get("prices_include_levy")) else 0.0
	if t and lv and not cint(levy_taxable):
		return 1 + t + lv
	return (1 + t) * (1 + lv)


def total_before_tax(row, menu_total: float, base: float, tax: float,
                     levy: float, levy_taxable) -> float:
	"""A bill's total before tax, levy included (`order_total`). `menu_total` is
	the bill at menu prices after discount, `base` its lines before tax and levy
	after discount. A levy inside the price is cut out of the menu total, so
	the two add back to it; a levy on top is added to the base."""
	t, lv = flt(tax) / 100, flt(levy) / 100
	if cint(row.get("prices_include_levy")) and lv:
		if not cint(row.get("prices_include_tax")):
			return flt(menu_total)
		if cint(levy_taxable):
			return flt(menu_total) / (1 + t)
		return flt(menu_total) * (1 + lv) / (1 + t + lv)
	return flt(base) + flt(base * lv, LINE_DIGITS)


def tax_inside(row, tax: float, levy_taxable) -> float:
	"""The tax on a bill whose menu prices contain it: what is left of the menu
	total once everything before tax is taken off, plus the tax on a levy that
	is added on top. `row` is a saved bill."""
	menu_total = flt(row.get("menu_total"))
	order_total = flt(row.get("order_total"))
	if cint(row.get("prices_include_levy")):
		return flt(menu_total - order_total, LINE_DIGITS)
	levy = flt(row.get("levy_amount"))
	on_top = levy * flt(tax) / 100 if cint(levy_taxable) else 0.0
	return flt(menu_total - (order_total - levy) + on_top, LINE_DIGITS)


def before_charges(outlet, price: float) -> float:
	"""A menu price without the tax and levy it contains, at today's rates:
	what a dish brings in, for costing it. `outlet` is a row with OUTLET_FIELDS."""
	if not outlet or not included(outlet):
		return price
	return flt(flt(price) / divisor(outlet, tax_rate(outlet), outlet.get("levy_percent"),
	                                outlet.get("levy_taxable")), LINE_DIGITS)
