"""Offline checks for finance export safety and source attribution."""
import csv
import io
import unittest

from kamra.hotel_finance_export import close_csv, csv_cell


class TestHotelFinanceExport(unittest.TestCase):
	def test_untrusted_formula_controls_and_fullwidth_are_escaped(self):
		for prefix in ("", " ", "\t", "\r\n", "\x00", "\x01\x1f", "\x7f", "\u2003"):
			for formula in ("=1+1", "+1", "-1", "@SUM(A1)", "＝1", "＋1", "－1", "＠A1"):
				with self.subTest(prefix=repr(prefix), formula=formula):
					value = prefix + formula
					self.assertEqual(csv_cell(value), "'" + value)

	def test_only_canonical_trusted_numbers_stay_numeric(self):
		self.assertEqual(csv_cell("-12.30", trusted_number=True), "-12.30")
		self.assertEqual(csv_cell("-12.30"), "'-12.30")
		for value in ("-1+2", "+12.30", "\x00-1", " -1", "-1e3"):
			self.assertEqual(csv_cell(value, trusted_number=True), "'" + value)

	def test_csv_roundtrips_quotes_newlines_scope_and_sources(self):
		report = {
			"property": '=HYPERLINK("bad")', "business_date": "2031-03-12", "currency": "THB",
			"source_digest": "abc123", "totals": {"ota_ar_closing": "12.30"},
			"journal": [{"source_doctype": "OTA Finance Allocation", "source_name": "ALLOC-1",
				"ledger": "AR", "debit": "12.30", "credit": "0.00", "name": "LEDGER-1"}],
			"claims": [{"name": "CLAIM-1", "collection_mode": "Agoda Collect", "outstanding": "12.30",
				"source_ref": "\x00=external()", "status": "Open"}],
			"statement_rows": [{"name": "ROW-1", "entry_kind": "Debit", "signed_amount": "-1.50",
				"source_ref": 'Bank "two"\nlines', "review_status": "Approved", "status": "Unmatched"}],
			"allocations": [], "cashier": {"receipts": []},
		}
		content = close_csv(report)
		self.assertTrue(content.startswith("\ufeff"))
		rows = list(csv.DictReader(io.StringIO(content.lstrip("\ufeff"))))
		self.assertTrue(all(r["property"].startswith("'") and r["source_digest"] == "abc123" for r in rows))
		journal = next(r for r in rows if r["section"] == "journal")
		self.assertEqual((journal["source_name"], journal["reference"], journal["debit"]), ("ALLOC-1", "LEDGER-1", "12.30"))
		claim = next(r for r in rows if r["section"] == "claims_asof")
		self.assertEqual(claim["reference"], "'\x00=external()")
		statement = next(r for r in rows if r["section"] == "statement_rows_asof")
		self.assertEqual((statement["amount"], statement["reference"]), ("-1.50", 'Bank "two"\nlines'))

	def test_counter_sources_preserve_category_tax_balance_without_resumming(self):
		report = {"property": "Synthetic", "business_date": "2031-03-12", "currency": "THB", "source_digest": "counter-digest",
			"totals": {"sales": "10.50"}, "journal": [], "claims": [], "statement_rows": [], "allocations": [],
			"cashier": {"receipts": []}, "counter": {
				"charges": [{"name": "CHG-1", "folio": "COUNTER-1", "posting_date": "2031-03-12", "description": "=Laundry(ORD-text)",
					"category_name": "+Laundry income", "transaction_code": "TC-LAUNDRY", "gl_code": "@GL-4001", "source_ref": "source-1",
					"amount": "10.50", "tax_amount": "0.74", "total": "11.24"}],
				"payments": [{"name": "CASHIER-1", "folio": "COUNTER-1", "business_date": "2031-03-12", "mode": "Cash", "amount": "4.00", "reference": "receipt-1"}],
				"folios": [{"name": "COUNTER-1", "business_date": "2031-03-12", "description": "=Laundry(ORD-text)", "category_name": "+Laundry income",
					"transaction_code": "TC-LAUNDRY", "gl_code": "@GL-4001", "source_ref": "source-1", "amount": "10.50", "tax_amount": "0.74",
					"grand_total": "11.24", "balance": "7.24", "payment_status": "Partially Paid"}]}}
		rows = list(csv.DictReader(io.StringIO(close_csv(report).lstrip("\ufeff"))))
		charge = next(r for r in rows if r["section"] == "counter_charge_sources")
		self.assertEqual((charge["description"], charge["category_name"], charge["gl_code"]), ("'=Laundry(ORD-text)", "'+Laundry income", "'@GL-4001"))
		self.assertEqual((charge["amount"], charge["tax_amount"], charge["line_total"]), ("10.50", "0.74", "11.24"))
		balance = next(r for r in rows if r["section"] == "counter_balances_asof")
		self.assertEqual((balance["balance"], balance["payment_status"]), ("7.24", "Partially Paid"))
		self.assertEqual([r["amount"] for r in rows if r["section"] == "totals"], ["10.50"])


if __name__ == "__main__":
	unittest.main()
