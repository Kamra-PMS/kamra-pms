"""Standalone services consume existing credit without another collection."""

import os
import uuid
from decimal import Decimal
from unittest.mock import patch

import frappe

from kamra import api, counter_reversal, prepaid_credit
from kamra.tests import test_counter_income as baseline
from kamra.tests.audit_fixtures import AuditTestCase, ensure_user


class TestCounterPrepaid(AuditTestCase):
	properties = baseline.TestCounterIncome.properties
	code = baseline.TestCounterIncome.code
	bill = baseline.TestCounterIncome.bill
	net = baseline.TestCounterIncome.net

	def setUp(self):
		if (
			frappe.local.site != os.environ.get("KAMRA_STAY_CONNECTOR_TEST_SITE")
			or frappe.conf.db_host != "fixture-db"
			or not frappe.conf.mute_emails
			or not frappe.conf.pause_scheduler
		):
			raise RuntimeError("Explicit isolated Counter test site required")
		super().setUp()
		from kamra.tests.audit_fixtures import TODAY, make_property

		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		for prop in self.properties:
			make_property(prop, business_date=TODAY, country="Thailand", currency="THB")
		self.laundry = self.code(
			"UTCI-LAUNDRY", description="Laundry income", charge_type="Laundry", default_tax_rate=7
		)
		self._stack.enter_context(patch.dict(frappe.conf, {"prepaid_folio_credit_enabled": 1}))
		self._stack.enter_context(
			patch("requests.sessions.Session.request", side_effect=AssertionError("HTTP forbidden"))
		)
		self._stack.enter_context(patch("frappe.sendmail", side_effect=AssertionError("email forbidden")))
		self._stack.enter_context(patch("frappe.enqueue", return_value=None))

	def fixture(self, amount="11.24"):
		source = frappe.get_doc(
			dict(doctype="Folio", property=baseline.PROP_A, folio_type="Account", status="Open")
		).insert(ignore_permissions=True)
		api.add_folio_payment(
			source.name, "Bank Transfer", amount, kind="Advance", idempotency_key=str(uuid.uuid4())
		)
		source.reload()
		target = self.bill(amount="10.50")["folio"]
		return dict(
			property=baseline.PROP_A,
			source_folio=source.name,
			source_payment=source.payments[0].name,
			target_folio=target,
			amount_minor=1124,
			currency="THB",
			idempotency_key=str(uuid.uuid4()),
		)

	def test_taxed_service_partial_allocations_and_release_do_not_collect_again(self):
		v = self.fixture()
		counts = {
			name: frappe.db.count(name) for name in ("Folio Payment", "Cashier Transaction", "Reservation")
		}
		first = prepaid_credit.transfer(**{**v, "amount_minor": 400})
		self.assertEqual(prepaid_credit.transfer(**{**v, "amount_minor": 400})["name"], first["name"])
		second = prepaid_credit.transfer(**{**v, "amount_minor": 724, "idempotency_key": str(uuid.uuid4())})
		doc = frappe.get_doc("Folio", v["target_folio"])
		self.assertEqual(Decimal(str(doc.grand_total)), Decimal("11.24"))
		self.assertEqual(Decimal(str(doc.balance)), Decimal(0))
		self.assertEqual(self.net(doc.name), Decimal(0))
		self.assertFalse(doc.payments or doc.reservation or doc.invoice_number)
		with self.assertRaises(frappe.ValidationError):
			prepaid_credit.transfer(**{**v, "amount_minor": 1, "idempotency_key": str(uuid.uuid4())})
		release = {
			**v,
			"amount_minor": 200,
			"reversal_of": first["name"],
			"idempotency_key": str(uuid.uuid4()),
		}
		with self.assertRaises(frappe.ValidationError):
			prepaid_credit.transfer(**release)
		counter_reversal.cancel_counter_bill(doc.name, "Synthetic service cancelled")
		r = prepaid_credit.transfer(**release)
		self.assertEqual(prepaid_credit.transfer(**release)["name"], r["name"])
		for original, amount in ((first, 200), (second, 724)):
			prepaid_credit.transfer(
				**{
					**v,
					"amount_minor": amount,
					"reversal_of": original["name"],
					"idempotency_key": str(uuid.uuid4()),
				}
			)
		with self.assertRaises(frappe.ValidationError):
			prepaid_credit.transfer(**{**release, "amount_minor": 1, "idempotency_key": str(uuid.uuid4())})
		for name, count in counts.items():
			self.assertEqual(frappe.db.count(name), count)
		self.assertEqual(frappe.db.get_value("Folio", v["source_folio"], "balance"), -11.24)
		self.assertEqual(self.net(doc.name), Decimal(0))
		self.assertEqual(frappe.db.get_value("Folio", doc.name, "balance"), 0)
		with self.assertRaises(frappe.ValidationError):
			prepaid_credit.transfer(**{**v, "idempotency_key": str(uuid.uuid4())})

	def test_cash_refund_cannot_consume_allocated_credit_and_returns_original_only(self):
		v = self.fixture("20.00")
		original = prepaid_credit.transfer(**v)
		refund = dict(
			folio=v["source_folio"],
			mode="Bank Transfer",
			payment_row=v["source_payment"],
			reason="Synthetic completed return",
			idempotency_key=str(uuid.uuid4()),
		)
		with self.assertRaises(frappe.ValidationError):
			api.refund_folio_payment(**refund, amount=8.77)
		api.refund_folio_payment(**refund, amount=8.76)
		counter_reversal.cancel_counter_bill(v["target_folio"], "Synthetic cancellation")
		prepaid_credit.transfer(
			**{**v, "reversal_of": original["name"], "idempotency_key": str(uuid.uuid4())}
		)
		last = {**refund, "amount": 11.24, "idempotency_key": str(uuid.uuid4())}
		result = api.refund_folio_payment(**last)
		self.assertTrue(api.refund_folio_payment(**last)["idempotent_replay"])
		self.assertEqual(
			frappe.db.get_value("Folio Payment", result["refund"], "refund_of"), v["source_payment"]
		)
		source = frappe.get_doc("Folio", v["source_folio"])
		self.assertEqual((len(source.payments), source.balance), (3, 0))
		self.assertEqual(len(frappe.get_doc("Folio", v["target_folio"]).payments), 0)

	def test_default_off_property_currency_owner_and_changed_key_fail_closed(self):
		v = self.fixture()
		with (
			patch.dict(frappe.conf, {"prepaid_folio_credit_enabled": 0}),
			self.assertRaises(frappe.PermissionError),
		):
			prepaid_credit.transfer(**v)
		for changes in (
			{"property": baseline.PROP_B},
			{"currency": "USD"},
			{"source_payment": "foreign"},
			{"amount_minor": 1125},
			{"amount_minor": 1.5},
		):
			with (
				self.subTest(changes=changes),
				self.assertRaises((frappe.ValidationError, frappe.PermissionError)),
			):
				prepaid_credit.transfer(**{**v, **changes})
		prepaid_credit.transfer(**v)
		with self.assertRaises(frappe.ValidationError):
			prepaid_credit.transfer(**{**v, "amount_minor": 1123})
		user = ensure_user("ut-counter-prepaid-housekeeping@example.com", ["Housekeeping"])
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- isolated unauthorized actor
		with self.assertRaises(frappe.PermissionError):
			prepaid_credit.transfer(**v)
		self.assertNotIn(prepaid_credit.transfer, frappe.whitelisted)

	def test_issued_invoice_and_source_edits_keep_review_guards(self):
		v = self.fixture()
		original = prepaid_credit.transfer(**v)
		closed = api.close_folio(v["target_folio"])
		self.assertTrue(closed["invoice_number"])
		self.assertEqual(prepaid_credit.transfer(**v)["name"], original["name"])
		with self.assertRaises(frappe.ValidationError):
			prepaid_credit.transfer(
				**{**v, "reversal_of": original["name"], "idempotency_key": str(uuid.uuid4())}
			)
		doc = frappe.get_doc("Folio", v["target_folio"])
		doc.has_prepaid_credit = 0
		with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
			doc.save(ignore_permissions=True)
		source = frappe.get_doc("Folio", v["source_folio"])
		source.payments[0].amount = 100
		with self.assertRaises(frappe.PermissionError):
			source.save(ignore_permissions=True)

	def test_missing_or_partial_ledger_rolls_back_allocation_and_release(self):
		v = self.fixture()
		count = frappe.db.count("Prepaid Credit Transfer")
		from kamra.ledger import write_ledger_entry

		calls = []

		def partial(**args):
			calls.append(args)
			if len(calls) == 1:
				return write_ledger_entry(**args)

		with (
			patch("kamra.ledger.write_ledger_entry", side_effect=partial),
			self.assertRaises(frappe.ValidationError),
		):
			prepaid_credit.transfer(**v)
		self.assertEqual(frappe.db.count("Prepaid Credit Transfer"), count)
		self.assertEqual(frappe.db.get_value("Folio", v["source_folio"], "balance"), -11.24)
		self.assertEqual(self.net(v["target_folio"]), Decimal("11.24"))
		original = prepaid_credit.transfer(**v)
		counter_reversal.cancel_counter_bill(v["target_folio"], "Synthetic cancellation")
		with (
			patch("kamra.ledger.write_ledger_entry", return_value=None),
			self.assertRaises(frappe.ValidationError),
		):
			prepaid_credit.transfer(
				**{**v, "reversal_of": original["name"], "idempotency_key": str(uuid.uuid4())}
			)
		self.assertEqual(frappe.db.count("Prepaid Credit Transfer"), count + 1)
		self.assertEqual(self.net(v["target_folio"]), Decimal("-11.24"))
		self.assertEqual(frappe.db.get_value("Folio", v["source_folio"], "balance"), 0)
