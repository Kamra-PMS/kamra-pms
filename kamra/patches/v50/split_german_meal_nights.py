"""Tax the breakfast on open German bookings at 7% and 19%, not all at 19%.

Bookings lock each night's meal price before tax. German nights locked before
meal plans were split hold a price worked out at 19%. For every booking that
can still be billed, a night not yet on a bill takes the plan's split. Where
the price included tax the guest pays the same as before; where tax was on
top, the booking's total comes down by the tax that is no longer due. A total
that does not follow the nights (an OTA's, one typed by hand) is left alone.
Nights already billed are not touched. Safe to run again.
"""

import frappe
from frappe.utils import flt


def execute():
	from kamra.folio import _charge_posted, booking_reading
	from kamra.pricing import extra_net
	from kamra.tax_split import meal_rate, meal_split

	for name in frappe.db.sql_list(
		"""SELECT DISTINCT r.name FROM `tabReservation` r
		   JOIN `tabReservation Night Rate` n
		     ON n.parent = r.name AND n.parenttype = 'Reservation'
		   JOIN `tabProperty` p ON p.name = r.property
		   WHERE p.country = 'Germany' AND IFNULL(r.meal_plan, '') != ''
		     AND n.meal_amount > 0 AND IFNULL(n.meal_tax_split, '') = ''
		     AND r.status NOT IN ('Checked Out', 'Cancelled', 'No Show')"""):
		res = frappe.get_doc("Reservation", name)
		split = meal_split(res.property, frappe.get_cached_doc("Meal Plan", res.meal_plan))
		if not split:
			continue
		have = {str(r.stay_date): r for r in res.night_rates}
		follows = res._total_follows_nights(list(have), have)
		reading = booking_reading(res)
		old, new = (extra_net(res.property, 1, meal_rate(res.property, s), reading)
		            for s in (None, split))
		base = tax = 0.0
		for row in res.night_rates:
			if not flt(row.meal_amount) or row.get("meal_tax_split") \
					or _charge_posted(name, "Meal Plan", str(row.stay_date)):
				continue
			was_base, was_tax = res._night_money(row)
			row.meal_amount = round(flt(row.meal_amount) * float(new / old), 6)
			row.meal_tax_split = split
			now_base, now_tax = res._night_money(row)
			base, tax = base + now_base - was_base, tax + now_tax - was_tax
			row.db_set({"meal_amount": row.meal_amount, "meal_tax_split": split},
			           update_modified=False)
		if follows and (base or tax):
			res.db_set({
				"amount_before_tax": flt(res.amount_before_tax) + base,
				"tax_amount": flt(res.tax_amount) + tax,
				"amount_after_tax": flt(res.amount_after_tax) + base + tax,
			}, update_modified=False)
