"""Regression tests for the exact production pending-deposit reader, without a site."""

import ast
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from kamra.tests.test_apartment_deposit import PermissionDenied, Row, ValidationError

SOURCE = Path(__file__).resolve().parents[1] / "api.py"


class PendingDepositRefundsTestCase(unittest.TestCase):
	def setUp(self):
		self.reservations = [Row(name="R1", guest_name="Synthetic guest", check_out_date="2026-11-26")]
		self.deposits = []
		self.allowed = {"P1"}
		self.installed = True
		self.calls = []
		node = next(n for n in ast.parse(SOURCE.read_text()).body
		            if isinstance(n, ast.FunctionDef) and n.name == "pending_deposit_refunds")
		node.decorator_list = []
		namespace = {"frappe": types.SimpleNamespace(
			get_all=self.get_all, throw=self.throw, PermissionError=PermissionDenied,
			db=types.SimpleNamespace(exists=lambda doctype, name: self.installed)), "_": lambda value: value}
		exec(compile(ast.fix_missing_locations(ast.Module(body=[node], type_ignores=[])), str(SOURCE), "exec"), namespace)
		self.read = namespace["pending_deposit_refunds"]

	@staticmethod
	def throw(message, exc=ValidationError):
		raise exc(message)

	def get_all(self, doctype, filters, fields, **kwargs):
		self.calls.append(doctype)
		if doctype == "Reservation":
			self.assertEqual(filters, {"property": "P1", "status": "Checked Out"})
			return self.reservations
		if doctype == "Security Deposit":
			self.assertEqual(filters["property"], "P1")
			self.assertEqual(filters["reservation"][0], "in")
			self.assertEqual(filters["balance"], (">", 0.009))
			return [d for d in self.deposits if d.balance > 0.009]
		raise AssertionError("The queue must use Security Deposit.balance, never folio payments")

	def pending(self, property="P1"):
		authz = types.ModuleType("kamra.authz")
		def assert_property_access(value):
			if value not in self.allowed:
				raise PermissionDenied("Property denied")
		authz.assert_property_access = assert_property_access
		with patch.dict(sys.modules, {"kamra.authz": authz}):
			return self.read(property)

	def deposit(self, *, collected=1000, refunded=0, withheld=0, balance=1000, name="DEP-1"):
		row = Row(name=name, reservation="R1", collected_amount=collected,
		          refunded_amount=refunded, withheld_amount=withheld, balance=balance)
		self.deposits.append(row)
		return row

	def test_partial_refund_uses_record_balance_not_signed_refund_subtraction(self):
		self.deposit(refunded=500, balance=500)
		out = self.pending()
		self.assertEqual(len(out), 1)
		self.assertEqual((out[0]["deposit_amount"], out[0]["refunded_amount"], out[0]["pending_refund"]),
		                 (1000.0, 500.0, 500.0))

	def test_full_refund_does_not_remain_in_queue(self):
		self.deposit(refunded=1000, balance=0)
		self.assertEqual(self.pending(), [])

	def test_partial_withholding_leaves_only_authoritative_balance(self):
		self.deposit(withheld=400, balance=600)
		out = self.pending()[0]
		self.assertEqual(out["withheld_amount"], 400.0)
		self.assertEqual(out["pending_refund"], 600.0)

	def test_deposit_applied_to_bill_is_not_queued(self):
		# Existing writer records amounts applied to the bill as withheld.
		self.deposit(withheld=1000, balance=0)
		self.assertEqual(self.pending(), [])

	def test_multiple_folios_cannot_duplicate_one_deposit(self):
		self.deposit()
		self.reservations.append(self.reservations[0])
		out = self.pending()
		self.assertEqual(len(out), 1)
		self.assertEqual(out[0]["security_deposit"], "DEP-1")
		self.assertNotIn("Folio", self.calls)
		self.assertNotIn("Folio Payment", self.calls)

	def test_corrupt_duplicate_deposit_records_are_refused_not_summed(self):
		self.deposit()
		self.deposit(name="DEP-duplicate")
		with self.assertRaisesRegex(ValidationError, "More than one"):
			self.pending()

	def test_scope_is_checked_even_without_active_reservations(self):
		self.reservations = []
		with self.assertRaises(PermissionDenied):
			self.pending("P2")

	def test_missing_security_deposit_schema_has_no_guessing_fallback(self):
		self.installed = False
		self.assertEqual(self.pending(), [])
		self.assertEqual(self.calls, [])


if __name__ == "__main__":
	unittest.main()
