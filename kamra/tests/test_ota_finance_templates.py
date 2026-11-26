"""Offline checks for the explicitly documented manual statement templates."""

from __future__ import annotations

import unittest

from kamra.ota_finance_templates import MAX_BYTES, parse_statement

AGODA = "row_id,batch_ref,booking_ref,posting_date,currency,kind,amount\n"
BANK = "row_id,bank_ref,posting_date,currency,direction,amount\n"


class TestManualStatementTemplates(unittest.TestCase):
	def parse(self, body, kind="Agoda", template=None, **kwargs):
		return parse_statement(body.encode() if isinstance(body, str) else body, kind=kind,
		                       template=template or f"travigo-{kind.lower()}-v1", currency="THB",
		                       latest_date="2031-03-12", **kwargs)

	def test_agoda_manual_kinds_preserve_signed_money(self):
		rows = self.parse(AGODA + "a,p1,b1,2031-03-11,THB,Payout,850\n"
		                  "b,p1,b1,2031-03-11,THB,Commission,-150.00\n"
		                  "c,p2,b1,2031-03-12,THB,Refund,-50.25\n"
		                  "d,p2,b1,2031-03-12,THB,Adjustment,10.50\n"
		                  "e,p2,b1,2031-03-12,THB,Offset,-5\n")
		self.assertEqual([r["signed_amount"] for r in rows], ["850.00", "-150.00", "-50.25", "10.50", "-5.00"])
		self.assertEqual(rows[0]["booking_ref"], "b1")

	def test_bank_directions_and_bom(self):
		rows = self.parse("\ufeff" + BANK + "b1,bank-txn-1,2031-03-11,THB,Credit,850.01\n"
		                  "b2,bank-txn-2,2031-03-12,THB,Debit,50\n", kind="Bank")
		self.assertEqual([r["signed_amount"] for r in rows], ["850.01", "-50.00"])

	def test_unknown_official_or_duplicate_headers_are_blocked(self):
		for body, template in ((AGODA + "a,p,b,2031-03-12,THB,Payout,1\n", "official-agoda"),
		                       ("Booking ID,Amount,Currency\n12,5,THB\n", None),
		                       (AGODA.replace("batch_ref", "row_id") + "a,p,b,2031-03-12,THB,Payout,1\n", None)):
			with self.subTest(template=template, body=body):
				with self.assertRaises(ValueError):
					self.parse(body, template=template)

	def test_duplicate_row_or_bank_transaction_reference_is_blocked(self):
		with self.assertRaisesRegex(ValueError, "duplicate row_id"):
			self.parse(AGODA + "a,p,b,2031-03-12,THB,Payout,1\na,p,b,2031-03-12,THB,Payout,2\n")
		with self.assertRaisesRegex(ValueError, "duplicate bank_ref"):
			self.parse(BANK + "a,bank1,2031-03-12,THB,Credit,1\nb,bank1,2031-03-12,THB,Credit,2\n", kind="Bank")

	def test_precision_and_nonfinite_values_are_not_coerced(self):
		for amount in ("1.001", "1e2", "NaN", "Infinity", "1,000", "+1", " 1", "0", "1000000000.00"):
			with self.subTest(amount=amount), self.assertRaises(ValueError):
				self.parse(AGODA + f"a,p,b,2031-03-12,THB,Payout,{amount}\n")

	def test_future_dates_fx_signs_and_invalid_dates_are_blocked(self):
		for row in ("a,p,b,2031-03-13,THB,Payout,1", "a,p,b,2031-03-12,USD,Payout,1",
		            "a,p,b,2031-02-30,THB,Payout,1", "a,p,b,20310312,THB,Payout,1",
		            "a,p,b,2031-03-12,THB,Payout,-1", "a,p,b,2031-03-12,THB,Refund,1",
		            "a,p,b,2031-03-12,THB,Unknown,1"):
			with self.subTest(row=row), self.assertRaises(ValueError):
				self.parse(AGODA + row + "\n")

	def test_reference_is_evidence_not_executable_spreadsheet_content(self):
		rows = self.parse(AGODA + "a,p,=SUM(A1),2031-03-12,THB,Payout,1.10\n")
		self.assertEqual(rows[0]["booking_ref"], "=SUM(A1)")
		# Exporters must use the existing formula-safe csvCell/downloadCsv;
		# the original immutable source reference is never rewritten here.

	def test_binary_empty_oversize_malformed_and_control_text_are_blocked(self):
		for content in (b"", b"\xff", b"\x00", b"x" * (MAX_BYTES + 1), AGODA.encode(),
		                (AGODA + 'a,p,b,2031-03-12,THB,Payout,"1\n').encode(),
		                (AGODA + 'a,p,"b\nref",2031-03-12,THB,Payout,1\n').encode()):
			with self.subTest(content=content[:60]), self.assertRaises(ValueError):
				self.parse(content)


if __name__ == "__main__":
	unittest.main()
