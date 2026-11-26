"""Offline Folio.validate guards for generic resource writes.

The real installed Document.save scenarios live in test_ota_finance_claims.
These checks exercise the actual source guard against an in-memory Frappe
dependency double; they do not prove MariaDB, migrations, or HTTP behavior.
Run: python -B -m unittest kamra.tests.test_ota_finance_resource_guards -v
"""

from __future__ import annotations

import ast
import importlib
import json
import sys
import types
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from kamra.tests.test_hotel_finance_entrypoints import OfflineEnvironment, Row, ValidationError


class OtaFinanceResourceGuardsTest(unittest.TestCase):
	def setUp(self):
		self.env = OfflineEnvironment()
		saved = dict(sys.modules)
		package = importlib.import_module("kamra")
		package_state = dict(vars(package))

		def restore():
			sys.modules.clear()
			sys.modules.update(saved)
			vars(package).clear()
			vars(package).update(package_state)

		self.addCleanup(restore)
		for name in ("kamra.authz", "kamra.business_date", "kamra.ota_finance", "kamra.ota_finance_money"):
			sys.modules.pop(name, None)
		# Execute the actual established pure calculator without importing
		# unrelated Frappe/room-pricing dependencies into the offline double.
		folio_source = Path(__file__).parents[1] / "folio.py"
		recalculate_ast = next(node for node in ast.parse(folio_source.read_text()).body
		                       if isinstance(node, ast.FunctionDef) and node.name == "_recalculate")
		namespace = {"Decimal": Decimal}
		exec(compile(ast.Module(body=[recalculate_ast], type_ignores=[]), str(folio_source), "exec"), namespace)
		self.recalculate = namespace["_recalculate"]
		folio_module = types.ModuleType("kamra.folio")
		folio_module._recalculate = self.recalculate
		self.env.modules["kamra.folio"] = folio_module
		self.env.frappe._dict = Row
		sys.modules.update(self.env.modules)
		self.claims = importlib.import_module("kamra.ota_finance")
		self.env.add("DocType", "OTA Finance Claim")
		self.env.add("Reservation", "R-A", property="PROP-A", channel="Agoda",
		             ota_ref="SYNTHETIC-OTA-1", is_pay_at_hotel=0)
		self.charge = Row(name="ROOM-1", posting_date="2031-03-11", charge_type="Room",
		                  reservation="R-A", amount=1000, rate=1000, qty=1, total=1000)

	def receipt(self, kind="Payment", amount=1000, name="CASH-1"):
		return Row(name=name, posting_date="2031-03-12", payment_kind=kind, mode="Cash",
		           amount=amount, currency="THB", fx_amount=0, exchange_rate=1)

	def folio(self, payments, before=None):
		doc = Row(doctype="Folio", name="F-A", property="PROP-A", reservation="R-A",
		          charges=[self.charge], payments=payments,
		          flags=Row(ignore_permissions=True, ota_finance_transfer_folio="F-A",
		                    ota_finance_deposit_refund_folio="F-A"))
		self.recalculate(doc)
		doc.get_doc_before_save = lambda: before
		return doc

	def claimed(self, extra):
		transfer = Row(name="OTA-TRANSFER-1", posting_date="2031-03-12", payment_kind="Payment",
		               mode="OTA Prepaid", amount=1000, currency="THB", reference="ota-claim:CLAIM-1",
		               idempotency_key="claim-key", exchange_rate=1, fx_amount=0)
		self.env.add("OTA Finance Claim", "CLAIM-1", property="PROP-A", folio="F-A",
		             reservation="R-A", source_ref="SYNTHETIC-OTA-1", collection_mode="Agoda Collect",
		             charge_refs=json.dumps([self.claims._charge_snapshot(self.charge)]),
		             payment_ref=json.dumps(self.claims._payment_snapshot(transfer)))
		return self.folio([transfer, extra])

	def test_claimed_room_folio_rejects_additional_positive_receipts(self):
		for kind in ("Payment", "Advance", "Refund"):
			with self.subTest(kind=kind):
				doc = self.claimed(self.receipt(kind=kind))
				with self.assertRaisesRegex(ValidationError, "additional receipts"):
					self.claims.assert_claim_sources(doc)
		self.assertEqual(self.env.db.writes, [])

	def test_claimed_room_folio_keeps_security_deposit_collection(self):
		self.claims.assert_claim_sources(self.claimed(self.receipt(kind="Security Deposit")))
		self.assertEqual(self.env.db.writes, [])

	def test_claimed_room_folio_rejects_direct_negative_refund_and_client_flags(self):
		doc = self.claimed(self.receipt(kind="Refund", amount=-500))
		with self.assertRaisesRegex(ValidationError, "authorized Deposit refund"):
			self.claims.assert_claim_sources(doc)
		self.assertEqual(self.env.db.writes, [])

	def test_authorized_deposit_refund_scope_is_exact_and_resets(self):
		doc = self.claimed(self.receipt(kind="Refund", amount=-500))
		with self.claims.deposit_refund_scope("F-B"), self.assertRaises(ValidationError):
			self.claims.assert_claim_sources(doc)
		with self.claims.deposit_refund_scope("F-A"):
			self.claims.assert_claim_sources(doc)
		with self.assertRaises(ValidationError):
			self.claims.assert_claim_sources(doc)

	def test_authorized_scope_does_not_admit_negative_payment_disguised_as_receipt(self):
		doc = self.claimed(self.receipt(kind="Payment", amount=-500))
		with self.claims.deposit_refund_scope("F-A"), self.assertRaises(ValidationError):
			self.claims.assert_claim_sources(doc)

	def test_recorded_deposit_refund_can_save_but_cannot_be_repriced_or_removed(self):
		doc = self.claimed(self.receipt(kind="Refund", amount=-500))
		before = Row(payments=[Row(p) for p in doc.payments])
		doc.get_doc_before_save = lambda: before
		self.claims.assert_claim_sources(doc)
		doc.payments[-1].amount = -600
		with self.assertRaisesRegex(ValidationError, "immutable"):
			self.claims.assert_claim_sources(doc)
		doc.payments = [doc.payments[0]]
		with self.assertRaisesRegex(ValidationError, "immutable"):
			self.claims.assert_claim_sources(doc)

	def test_claimed_header_amounts_cannot_be_changed_directly(self):
		for field in ("charges_total", "tax_total", "grand_total", "payments_total", "balance"):
			with self.subTest(field=field):
				doc = self.claimed(self.receipt(kind="Security Deposit", amount=500))
				doc[field] += 1
				with self.assertRaisesRegex(ValidationError, "Header amounts and balances"):
					self.claims.assert_claim_sources(doc)

	def test_currency_gate_blocks_any_historical_source_in_another_currency(self):
		money_module = importlib.import_module("kamra.ota_finance_money")
		self.env.docs[("Property", "PROP-A")].currency = "USD"
		for doctype in ("OTA Finance Claim", "OTA Statement Row", "OTA Finance Allocation"):
			with self.subTest(doctype=doctype):
				self.env.add("DocType", doctype)
				self.env.add(doctype, "SOURCE-1", property="PROP-A", currency="THB")
				with self.assertRaisesRegex(ValidationError, "source currency.*home currency"):
					money_module.currency_for("PROP-A")
				del self.env.docs[(doctype, "SOURCE-1")]

	def test_currency_gate_rejects_unknown_source_currency_and_keeps_property_scope(self):
		money_module = importlib.import_module("kamra.ota_finance_money")
		self.env.add("OTA Finance Claim", "OTHER", property="PROP-B", currency="USD")
		self.assertEqual(money_module.currency_for("PROP-A"), "THB")
		self.env.add("OTA Finance Claim", "MISSING-CURRENCY", property="PROP-A", currency=None)
		with self.assertRaisesRegex(ValidationError, "source currency.*home currency"):
			money_module.currency_for("PROP-A")

	def test_currency_mutation_gate_uses_current_locking_source_reads(self):
		money_module = importlib.import_module("kamra.ota_finance_money")
		for doctype in ("OTA Statement Row", "OTA Finance Allocation"):
			self.env.add("DocType", doctype)
		with patch.object(self.env.db, "sql", return_value=[Row(currency="THB")]) as sql:
			self.assertEqual(money_module.currency_for("PROP-A", for_update=True), "THB")
			self.assertEqual(sql.call_count, 3)
			for call in sql.call_args_list:
				self.assertIn("FOR UPDATE", call.args[0])
				self.assertEqual(call.args[1], ("PROP-A",))
		with patch.object(self.env.db, "sql", return_value=[Row(currency="USD")]), self.assertRaises(ValidationError):
			money_module.currency_for("PROP-A", for_update=True)

	def test_claim_dict_formats_large_cumulative_allocations_without_input_cap(self):
		self.env.add("DocType", "OTA Finance Allocation")
		claim = self.env.add("OTA Finance Claim", "AGGREGATE-CLAIM", property="PROP-A",
		                     collection_mode="Agoda Collect", expected_amount="850.00", status="Open",
		                     charge_refs="[]", ledger_refs="[]", payment_ref="{}")
		# Each adjustment reopens 750m before the following valid payout;
		# individual inputs remain below 999999999.99 while cumulative bank
		# receipts and matching noncash controls legitimately exceed it.
		for cycle in range(2):
			self.env.add("OTA Finance Allocation", f"ADJUST-{cycle}", property="PROP-A", claim=claim.name,
			             status="Posted", ledger_effect="-750000000.00", cash_amount="0.00")
			self.env.add("OTA Finance Allocation", f"PAYOUT-{cycle}", property="PROP-A", claim=claim.name,
			             status="Posted", ledger_effect="750000000.00", cash_amount="750000000.00")
		result = self.claims.claim_dict(claim)
		self.assertEqual(result["bank_allocated_amount"], "1500000000.00")
		self.assertEqual(result["noncash_adjustment_amount"], "-1500000000.00")
		self.assertEqual(result["allocated_amount"], "0.00")
		self.assertEqual(result["outstanding_amount"], "850.00")
		self.assertEqual(self.env.db.writes, [])

	def test_aggregate_formatter_is_exact_but_user_amounts_keep_the_input_limit(self):
		money_module = importlib.import_module("kamra.ota_finance_money")
		self.assertEqual(money_module.aggregate_amount(Decimal("1500000000.01")), "1500000000.01")
		self.assertEqual(money_module.aggregate_amount(Decimal("-1500000000.00")), "-1500000000.00")
		self.assertEqual(money_module.aggregate_amount(Decimal("1.000")), "1.00")
		for value in (Decimal("0.001"), Decimal("NaN"), Decimal("Infinity"), "1500000000.00"):
			with self.subTest(value=value), self.assertRaises(ValidationError):
				money_module.aggregate_amount(value)
		with self.assertRaisesRegex(ValidationError, "supported limit"):
			money_module.money("1500000000.00")

	def _deposit_evidence(self, payments):
		sources = {}
		controls = [Row(ledger="Guest", debit=1000, credit=0)]
		for payment in payments:
			value = Decimal(str(payment.amount))
			entry = Row(name="LEDGER-" + payment.name, property="PROP-A", folio="F-A", ledger="Deposit",
			            debit=max(-value, Decimal(0)), credit=max(value, Decimal(0)))
			sources[payment.name] = [entry]
			controls.append(Row(entry))
		return sources, controls

	def _deposit_query(self, sources, controls):
		def query(sql, values, **kwargs):
			if "source_doctype = 'Folio Payment'" in sql:
				return sources.get(values[0], [])
			if "ledger IN ('Guest', 'Deposit', 'AR')" in sql:
				return controls
			raise AssertionError("Unexpected source eligibility query")
		return query

	def test_verified_deposit_only_history_keeps_full_room_debt_and_held_deposit_separate(self):
		deposit = self.receipt(kind="Security Deposit", amount=500, name="DEP-1")
		refund = self.receipt(kind="Refund", amount=-200, name="REF-1")
		doc = self.folio([deposit, refund])
		sources, controls = self._deposit_evidence(doc.payments)
		with patch.object(self.env.db, "sql", side_effect=self._deposit_query(sources, controls)) as sql:
			held = self.claims._verified_deposit_history(doc, Decimal("1000.00"), "THB", for_update=True)
		self.assertEqual(held, Decimal("300.00"))
		self.assertEqual(doc.balance, 700)
		self.assertTrue(all("FOR UPDATE" in call.args[0] for call in sql.call_args_list))
		self.assertEqual(self.env.db.writes, [])

	def test_verified_fully_refunded_history_does_not_block_a_later_room_claim(self):
		payments = [self.receipt(kind="Security Deposit", amount=500, name="DEP-1"),
		            self.receipt(kind="Refund", amount=-500, name="REF-1")]
		doc = self.folio(payments)
		sources, controls = self._deposit_evidence(payments)
		with patch.object(self.env.db, "sql", side_effect=self._deposit_query(sources, controls)):
			self.assertEqual(self.claims._verified_deposit_history(doc, Decimal("1000.00"), "THB"), Decimal("0.00"))

	def test_prior_room_or_advance_payment_stays_a_review_gate(self):
		for kind in ("Payment", "Advance"):
			with self.subTest(kind=kind), self.assertRaisesRegex(ValidationError, "prior room payments"):
				self.claims._verified_deposit_history(self.folio([self.receipt(kind=kind)]), Decimal("1000.00"), "THB")

	def test_deposit_history_requires_exact_scoped_deposit_ledger_sources(self):
		for problem in ("missing", "guest-ledger", "wrong-property", "wrong-amount", "wrong-currency"):
			with self.subTest(problem=problem):
				payment = self.receipt(kind="Security Deposit", amount=500, name="DEP-1")
				doc = self.folio([payment])
				sources, controls = self._deposit_evidence(doc.payments)
				if problem == "missing":
					sources.clear()
				elif problem == "guest-ledger":
					sources[payment.name][0].ledger = "Guest"
				elif problem == "wrong-property":
					sources[payment.name][0].property = "PROP-B"
				elif problem == "wrong-amount":
					sources[payment.name][0].credit = 499
				else:
					payment.currency = "USD"
				with patch.object(self.env.db, "sql", side_effect=self._deposit_query(sources, controls)), self.assertRaises(ValidationError):
					self.claims._verified_deposit_history(doc, Decimal("1000.00"), "THB")

	def test_applied_deposit_or_existing_ar_cannot_be_transferred_again(self):
		for problem in ("guest-paid", "deposit-applied", "existing-ar", "negative-held"):
			with self.subTest(problem=problem):
				payment = self.receipt(kind="Security Deposit", amount=500, name="DEP-1")
				payments = [payment]
				if problem == "negative-held":
					payments.append(self.receipt(kind="Refund", amount=-600, name="REF-1"))
				doc = self.folio(payments)
				sources, controls = self._deposit_evidence(payments)
				if problem == "guest-paid":
					controls[0].credit = 500
				elif problem == "deposit-applied":
					controls.append(Row(ledger="Deposit", debit=500, credit=0))
				elif problem == "existing-ar":
					controls.append(Row(ledger="AR", debit=100, credit=0))
				with patch.object(self.env.db, "sql", side_effect=self._deposit_query(sources, controls)), self.assertRaisesRegex(ValidationError, "unmatched ledger controls"):
					self.claims._verified_deposit_history(doc, Decimal("1000.00"), "THB")

	def test_unclaimed_room_rejects_new_cash_and_client_transfer_flags(self):
		doc = self.folio([self.receipt()], before=Row(payments=[]))
		with self.assertRaisesRegex(ValidationError, "direct folio save"):
			self.claims.assert_claim_sources(doc)
		self.assertEqual(self.env.db.writes, [])

	def test_unclaimed_room_rejects_new_prepaid_projection_without_claim_context(self):
		payment = self.receipt()
		payment.mode = "OTA Prepaid"
		with self.assertRaisesRegex(ValidationError, "direct folio save"):
			self.claims.assert_claim_sources(self.folio([payment], before=Row(payments=[])))

	def test_unchanged_legacy_receipt_can_save_but_changed_amount_cannot(self):
		old = self.receipt(amount=100)
		current = Row(old)
		doc = self.folio([current], before=Row(payments=[old]))
		self.claims.assert_claim_sources(doc)
		current.amount = 200
		with self.assertRaisesRegex(ValidationError, "direct folio save"):
			self.claims.assert_claim_sources(doc)
		self.assertEqual(self.env.db.writes, [])

	def test_unclaimed_security_deposit_path_is_unchanged(self):
		self.claims.assert_claim_sources(self.folio([self.receipt(kind="Security Deposit")]))

	def test_explicit_separate_guest_extras_remain_receivable(self):
		doc = self.folio([self.receipt(amount=100)], before=Row(payments=[]))
		doc.charges = [Row(charge_type="Laundry", amount=100, total=100)]
		self.claims.assert_claim_sources(doc)


if __name__ == "__main__":
	unittest.main()
