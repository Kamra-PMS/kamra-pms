# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class Experience(Document):
	def validate(self):
		# a credit is the hotel's to give (an allowance), never the guest's to pick
		if self.posts_as == "Credit":
			self.show_on_booking_page = 0
