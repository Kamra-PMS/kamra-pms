"""Lock the meal package on open nights so the bill posts component lines.

German meal plans now post food and drinks as separate lines. Nights not
yet billed take the plan's package. Nights already billed stay as they
were. Safe to run again.
"""

import frappe
from frappe.utils import flt


def execute():
	from kamra.folio import _charge_posted
	from kamra.package import meal_package

	if not frappe.db.has_column("Reservation Night Rate", "meal_package"):
		return
	for name in frappe.db.sql_list(
		"""SELECT DISTINCT r.name FROM `tabReservation` r
		   JOIN `tabReservation Night Rate` n
		     ON n.parent = r.name AND n.parenttype = 'Reservation'
		   WHERE IFNULL(r.meal_plan, '') != ''
		     AND n.meal_amount > 0 AND IFNULL(n.meal_package, '') = ''
		     AND r.status NOT IN ('Checked Out', 'Cancelled', 'No Show')"""):
		res = frappe.get_doc("Reservation", name)
		package = meal_package(res.property, frappe.get_cached_doc("Meal Plan", res.meal_plan))
		if not package:
			continue
		for row in res.night_rates:
			if not flt(row.meal_amount) or row.get("meal_package") \
					or _charge_posted(name, "Meal Plan", str(row.stay_date)):
				continue
			row.db_set("meal_package", package, update_modified=False)
