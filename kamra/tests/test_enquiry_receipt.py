"""Enquiry confirmation email + demo booking link."""

import frappe
import unittest

from kamra import public_api


class EnquiryReceiptTestCase(unittest.TestCase):
	def test_booking_url_needs_https(self):
		for bad in (None, "", "http://x.test/a", "javascript:alert(1)"):
			frappe.conf.kamra_demo_booking_url = bad
			self.assertIsNone(public_api._demo_booking_url())
		frappe.conf.kamra_demo_booking_url = "https://cal.test/demo"
		self.assertEqual(public_api._demo_booking_url(), "https://cal.test/demo")
		frappe.conf.pop("kamra_demo_booking_url", None)

	def test_receipt_goes_to_customer_with_link_and_escapes(self):
		sent = []
		real = frappe.sendmail
		frappe.sendmail = lambda **kw: sent.append(kw)
		try:
			doc = frappe._dict(full_name="<b>Ann</b> Lee", email="ann@x.test", name="HE-1")
			public_api._send_enquiry_receipt(doc, "https://cal.test/demo")
		finally:
			frappe.sendmail = real
		self.assertEqual(sent[0]["recipients"], ["ann@x.test"])
		self.assertIn("https://cal.test/demo", sent[0]["message"])
		self.assertNotIn("<b>Ann", sent[0]["message"])
