# Copyright (c) 2026, Kamra and contributors
# For license information, please see license.txt

from frappe.model.document import Document
from frappe.utils import flt

from kamra.ledger import calc_digits, cent_tol


class VendorBill(Document):
	def validate(self):
		# the money on a bill is always worked out here, never taken as typed,
		# in the property's decimals (cents, or fils where the currency has them)
		d = calc_digits(self.property)
		tol = cent_tol(0.005, d)
		self.amount = flt(self.amount, d)
		self.tax_amount = flt(self.amount * flt(self.tax_rate) / 100, d)
		self.total = flt(self.amount + self.tax_amount, d)
		self.paid = flt(sum(flt(p.amount) for p in self.payments), d)
		self.outstanding = flt(self.total - self.paid, d)
		if self.status in ("Cancelled", "Awaiting Approval"):
			return
		self.status = ("Paid" if self.outstanding <= tol else
		               "Part Paid" if self.paid > tol else "Approved")
