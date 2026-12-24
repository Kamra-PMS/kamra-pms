# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class Season(Document):
	def validate(self):
		if self.get("days_of_week"):
			from kamra.pricing import canonical_days_of_week
			self.days_of_week = canonical_days_of_week(self.days_of_week)

		from frappe.utils import flt
		if flt(self.get("extra_adult_price")) < 0 or flt(self.get("child_price")) < 0:
			frappe.throw(_("Extra adult and extra child prices cannot be negative."))

		# the advance is a share of the bill, from 25% to all of it: over
		# 100% would charge more than the stay costs (the booking page takes
		# it online). Empty or 0 means the property's usual deposit %.
		pct = float(self.get("advance_percent") or 0)
		if pct and not 25 <= pct <= 100:
			frappe.throw(_("Advance % at booking is between 25 and 100. Leave it "
			               "empty to use the property's usual deposit."))
		if self.get("rate_plan"):
			plan = frappe.db.get_value("Rate Plan", self.rate_plan, ["property", "own_prices"], as_dict=True)
			if not plan or plan.property != self.property or not plan.own_prices:
				frappe.throw(_("A season can price only a rate plan of this property that keeps "
				               "its own nightly prices."))
