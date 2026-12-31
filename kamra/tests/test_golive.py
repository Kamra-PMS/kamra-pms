# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

"""Go-live import (kamra.golive): the parts that need no database - amount
parsing, the companies file, the idempotency keys and the role gate. The
posting, idempotency and reconciliation paths run end to end in the eval
harness (t220-t224)."""

import unittest
from unittest.mock import patch

import frappe

from kamra import golive, migrate
from kamra.migrate import file_amounts, parse_amount


class TestAmounts(unittest.TestCase):
	def test_formats(self):
		self.assertEqual(parse_amount("12,600.00"), 12600.0)
		self.assertEqual(parse_amount("(2,000)"), -2000.0)
		self.assertEqual(parse_amount("-450.5"), -450.5)
		self.assertEqual(parse_amount("SAR 300"), 300.0)
		self.assertEqual(parse_amount("0"), 0.0)
		self.assertIsNone(parse_amount("  "))

	def test_garbage_is_refused(self):
		with self.assertRaises(ValueError):
			parse_amount("n/a")
		with self.assertRaises(ValueError):
			parse_amount("1.2.3")
		with self.assertRaises(ValueError):
			parse_amount("100 / 200")

	def test_decimal_comma(self):
		for text, want in (
			("250,00", 250.0), ("1.234,56", 1234.56), ("1 234,50 EUR", 1234.5),
			("1.234.567", 1234567.0), ("1'250.50", 1250.5), ("1,250", 1250.0),
			("1,00,000", 100000.0), ("1,00,000.50", 100000.5),
			("12.345", 12.345), ("Rs. 1,200", 1200.0), ("(1.250,50)", -1250.5),
			("5,000/-", 5000.0), ("Rs. 5,000/=", 5000.0), (".50", 0.5), ("-.50", -0.5),
		):
			self.assertEqual(parse_amount(text), want, text)


class TestBookingsFile(unittest.TestCase):
	"""Files as other systems write them, read without a database."""

	def read(self, csv_text):
		types = [frappe._dict(name="RT", room_type_code="DLX",
		                      room_type_name="Deluxe")]
		with patch.object(migrate.frappe, "get_all",
		                  side_effect=lambda dt, **k: types if dt == "Room Type" else []):
			_h, _m, rows, issues, _d = migrate._normalize("P", csv_text, "auto")
		return rows, issues

	def test_a_lone_1_250_is_read_as_the_file_or_the_currency_says(self):
		for others, digits, dot, comma in (
			([], 2, 1250, 1250),              # euro, rupee: three decimals are never money
			([], 0, 1250, 1250),              # rupiah
			([], 3, 1.25, 1250),              # dinar
			(["980,50"], 2, 1250, 1.25),      # the comma is this file's decimal
			(["1.250,5"], 3, 1250, 1.25),
			(["99.5", "n/a", ""], 2, 1.25, 1250),
			(["1250.000"], 2, 1.25, 1250),    # a system that prints three decimals
			(["Rp 1.250.000"], 0, 1250, 1.25),
			(["12,50,000"], 2, 1.25, 1250),
			(["1.5", "1,5"], 2, 1250, 1250),  # the file contradicts itself
		):
			read = file_amounts([*others, "1.250"], digits)
			self.assertEqual((read("1.250"), read("EUR 1,250")), (dot, comma), (others, digits))
			self.assertEqual(read("0.500"), 0.5)
			self.assertEqual(read("0,500"), 0.5)
			self.assertEqual(read("1.250,50"), 1250.5)

	def test_decimal_comma_total(self):
		rows, issues = self.read(
			"Guest Name;Room Type;Arrival;Departure;Total\n"
			"Ana;Deluxe;13/01/2027;15/01/2027;250,00\n")
		self.assertEqual(issues, [])
		self.assertEqual(rows[0]["amount_after_tax"], 250.0)

	def test_unknown_status_is_not_made_a_live_booking(self):
		rows, issues = self.read(
			"Guest,Room Type,Arrival,Departure,Status\n"
			"A,Deluxe,2027-01-13,2027-01-15,Expired\n"
			"B,Deluxe,2027-01-13,2027-01-15,Cancelled by guest\n"
			"C,Deluxe,2027-01-13,2027-01-15,\n")
		self.assertIn("unknown status 'Expired'", issues[0]["error"])
		self.assertEqual([r["status"] for r in rows], ["Cancelled", "Confirmed"])

	def test_split_name_and_dates_in_words(self):
		rows, issues = self.read(
			"First Name,Last Name,Room Type,Date From,Date To\n"
			'Ana,Roy,Deluxe,"Jan 13, 2027",15 January 2027\n')
		self.assertEqual(issues, [])
		self.assertEqual((rows[0]["guest_name"], rows[0]["check_in"],
		                  rows[0]["check_out"]),
		                 ("Ana Roy", "2027-01-13", "2027-01-15"))

	def test_the_better_column_wins_whatever_the_order(self):
		rows, issues = self.read(
			"Confirmation Code,Customer,Listing,Earnings,Reservation No,"
			"Guest Name,Room Type,Total,Arrival,Departure\n"
			"X1,ACME Travels,Sea view,80,R1,Ana Roy,Deluxe,100,13-Jan-2027,15-Jan-2027\n")
		self.assertEqual(issues, [])
		r = rows[0]
		self.assertEqual((r["guest_name"], r["amount_after_tax"], r["reservation_no"], r["check_in"]),
		                 ("Ana Roy", 100.0, "R1", "2027-01-13"))

	def test_airbnb_reservations_file(self):
		rows, issues = self.read(
			"Confirmation code,Status,Guest name,Contact,# of adults,"
			"# of children,# of infants,Start date,End date,# of nights,"
			"Booked,Listing,Earnings\n"
			"HM1,Confirmed,Ana Roy,+1 555,3,1,0,1/13/2027,1/15/2027,2,"
			"2026-12-01,Deluxe,$250.00\n")
		self.assertEqual(issues, [])
		r = rows[0]
		self.assertEqual((r["check_in"], r["adults"], r["children"],
		                  r["amount_after_tax"], r["reservation_no"]),
		                 ("2027-01-13", 3, 1, 250.0, "HM1"))


class TestCompaniesFile(unittest.TestCase):
	def test_credit_terms_and_issues(self):
		csv = ("Company,GSTIN,Credit Limit,Credit Allowed\n"
		       "Acme,29AAA,\"50,000\",\n"      # a limit implies credit
		       "Cash Co,,,No\n"
		       "acme,,,Yes\n"                  # listed twice
		       "Bad Co,,-5,\n")
		_h, mapping, rows, issues = golive._normalize_companies(csv)
		self.assertEqual(mapping["tax_id"], "GSTIN")
		self.assertEqual([r["company_name"] for r in rows], ["Acme", "Cash Co"])
		self.assertTrue(rows[0]["credit_allowed"])
		self.assertEqual(rows[0]["credit_limit"], 50000)
		self.assertFalse(rows[1]["credit_allowed"])
		self.assertEqual([i["row"] for i in issues], [3, 4])

	def test_credit_days_column(self):
		csv = ("Company Name,Credit Limit,Payment Terms\n"
		       "Acme,10000,Net 45\n"
		       "Beta,5000,\n"                   # blank = property default
		       "Gamma,5000,30 days\n"
		       "Cash Terms,5000,0\n"            # due on receipt
		       "COD Co,5000,On receipt\n"
		       "Delta,5000,forever\n")
		_h, mapping, rows, issues = golive._normalize_companies(csv)
		self.assertEqual(mapping["credit_days"], "Payment Terms")
		self.assertEqual([(r["company_name"], r["credit_days"]) for r in rows],
		                 [("Acme", 45), ("Beta", None), ("Gamma", 30),
		                  ("Cash Terms", 0), ("COD Co", 0)])
		self.assertEqual([i["row"] for i in issues], [6])
		self.assertIn("Credit Days", golive.TEMPLATES["companies"][1])

	def test_missing_name_column(self):
		_h, _m, rows, issues = golive._normalize_companies("Phone\n123\n")
		self.assertEqual(rows, [])
		self.assertIn("Company Name", issues[0]["error"])


class TestKeys(unittest.TestCase):
	def test_import_key_is_stable(self):
		row = {"guest_name": "A", "room_type": "P-DLX",
		       "check_in": "2026-10-01", "check_out": "2026-10-03"}
		self.assertEqual(migrate.import_key(row), migrate.import_key(dict(row)))
		self.assertTrue(migrate.import_key(row).startswith("import:auto:"))
		self.assertEqual(migrate.import_key({**row, "reservation_no": "R-9"}),
		                 "import:R-9")

	def test_ar_key_by_invoice(self):
		a = {"company": "Acme Ltd", "invoice_no": "INV-1", "amount": 10}
		b = {"company": "ACME LTD", "invoice_no": "INV-1", "amount": 99}
		c = {"company": "Acme Ltd", "invoice_no": "INV-2", "amount": 10}
		self.assertEqual(golive._ar_key(a), golive._ar_key(b))
		self.assertNotEqual(golive._ar_key(a), golive._ar_key(c))


class TestRoleGate(unittest.TestCase):
	def test_finance_only(self):
		for fn in (golive.run_opening, golive.preview_opening,
		           golive.run_companies, golive.preview_companies,
		           golive.reconcile, golive.csv_template):
			self.assertEqual(
				fn._kamra_roles,
				{"Finance", "Hotel Admin", "System Manager", "Administrator"},
				fn.__name__)

	def test_front_desk_refused(self):
		# the gate is Frappe's role permissions (require_perm), so act as a
		# real Front Desk user rather than patching get_roles
		user = "golive.desk@test.local"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "Desk",
			                "send_welcome_email": 0, "user_type": "System User",
			                "roles": [{"role": "Front Desk"}]}).insert(ignore_permissions=True)
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- the role under test
		try:
			with self.assertRaises(frappe.PermissionError):
				golive.run_opening("P", "Type,Amount\nIn-house,1\n")
		finally:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- restore test context
