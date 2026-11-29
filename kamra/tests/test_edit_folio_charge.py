import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from kamra import api
from kamra.folio import _recalculate


class _FakeCharge(dict):
	def __getattr__(self, key):
		try:
			return self[key]
		except KeyError as exc:
			raise AttributeError(key) from exc

	def __setattr__(self, key, value):
		self[key] = value

	def get(self, key, default=None):
		return super().get(key, default)

	def as_dict(self):
		return dict(self)


class _FakeFolio:
	def __init__(
		self,
		*,
		name="FOL-0001",
		property="PROP-TH",
		status="Open",
		folio_type="Guest",
		invoice_number=None,
		modified="2026-11-29 12:00:00.000000",
		charges=None,
		payments=None,
	):
		self.name = name
		self.property = property
		self.status = status
		self.folio_type = folio_type
		self.invoice_number = invoice_number
		self.modified = modified
		self.charges = charges or []
		self.payments = payments or []
		self.charges_total = 0.0
		self.tax_total = 0.0
		self.grand_total = 0.0
		self.payments_total = 0.0
		self.balance = 0.0
		_recalculate(self)

	def get(self, key, default=None):
		return getattr(self, key, default)

	def set(self, key, value):
		setattr(self, key, value)

	def save(self, ignore_permissions=False):
		self.modified = "2026-11-29 12:05:00.000000"

	def as_dict(self):
		return {
			"name": self.name,
			"property": self.property,
			"status": self.status,
			"folio_type": self.folio_type,
			"invoice_number": self.invoice_number,
			"modified": self.modified,
			"charges": [c.as_dict() for c in self.charges],
			"payments": [dict(p) for p in self.payments],
			"charges_total": self.charges_total,
			"tax_total": self.tax_total,
			"grand_total": self.grand_total,
			"payments_total": self.payments_total,
			"balance": self.balance,
		}


class TestEditFolioCharge(unittest.TestCase):
	def _make_folio(self, **kwargs):
		room = _FakeCharge(
			name="CHG-ROOM",
			posting_date="2026-11-29",
			charge_type="Room",
			description="Night 1",
			qty=1,
			rate=1000.0,
			amount=1000.0,
			gst_rate=7.0,
			auto_posted=1,
			reversal_of=None,
			corrects_row=None,
			transaction_code="ROOM",
		)
		minibar = _FakeCharge(
			name="CHG-MB",
			posting_date="2026-11-29",
			charge_type="Minibar",
			description="Water",
			qty=1,
			rate=100.0,
			amount=100.0,
			gst_rate=7.0,
			auto_posted=0,
			reversal_of=None,
			corrects_row=None,
			transaction_code="MINIBAR",
		)
		payment = SimpleNamespace(amount=500.0)
		return _FakeFolio(charges=[room, minibar], payments=[payment], **kwargs)

	def _run_edit(self, folio, business_date="2026-11-29", **kwargs):
		pack = MagicMock()
		pack.tax_rate_options.return_value = [0, 7]
		ledger_calls = []
		audit_calls = []

		with (
			patch("kamra.api.frappe.db.get_value", return_value=folio.property),
			patch("kamra.api.assert_property_access"),
			patch("kamra.business_date.get_business_date", return_value=business_date),
			patch("kamra.api.frappe.get_doc", return_value=folio),
			patch("kamra.api.frappe.session", SimpleNamespace(user="desk@hotel.test")),
			patch("kamra.api.frappe.throw", side_effect=ValueError),
			patch("kamra.api._", side_effect=lambda s: s),
			patch("kamra.api._pin_guard"),
			patch("kamra.ledger.require_reason", side_effect=lambda _k, _c, r, **_kw: r),
			patch("kamra.localization.pack_for", return_value=pack),
			patch("kamra.localization.money_text", side_effect=lambda _p, amt: f"THB {amt}"),
			patch("kamra.ledger.write_ledger_entry", side_effect=lambda **kw: ledger_calls.append(kw)),
			patch("kamra.savings.log_action", side_effect=lambda *a, **kw: audit_calls.append((a, kw))),
		):
			out = api.edit_folio_charge.__wrapped__(folio=folio.name, **kwargs)
		return out, ledger_calls, audit_calls

	def test_edit_minibar_vat_7_and_toggle_0_with_partial_payment(self):
		folio = self._make_folio()
		out, ledger_calls, audit_calls = self._run_edit(
			folio,
			charge_row="CHG-MB",
			qty=2,
			unit_rate=100,
			gst_rate=7,
			reason="Guest took 2 bottles",
			expected_modified=folio.modified,
		)
		mb = folio.charges[1]
		self.assertEqual(mb.qty, 2.0)
		self.assertEqual(mb.rate, 100.0)
		self.assertEqual(mb.amount, 200.0)
		self.assertEqual(mb.gst_rate, 7.0)
		self.assertEqual(mb.gst_amount, 14.0)
		self.assertEqual(mb.total, 214.0)
		# Room charge (1070) + Minibar (214) - Partial payment (500) = 784
		self.assertEqual(folio.charges[0].total, 1070.0)
		self.assertEqual(folio.payments_total, 500.0)
		self.assertEqual(folio.balance, 784.0)
		self.assertEqual(len(ledger_calls), 1)
		self.assertEqual(ledger_calls[0]["debit"], 107.0)
		self.assertEqual(audit_calls[0][1]["before_snapshot"]["total"], 107.0)
		self.assertEqual(audit_calls[0][1]["after_snapshot"]["total"], 214.0)
		self.assertEqual(audit_calls[0][1]["after_snapshot"]["edited_by"], "desk@hotel.test")
		self.assertEqual(audit_calls[0][1]["after_snapshot"]["reason"], "Guest took 2 bottles")

		# Switch VAT 7% -> 0%
		out2, ledger_calls2, _ = self._run_edit(
			folio,
			charge_row="CHG-MB",
			qty=2,
			unit_rate=100,
			gst_rate=0,
			reason="VAT exempt item",
			expected_modified=folio.modified,
		)
		self.assertEqual(mb.gst_rate, 0.0)
		self.assertEqual(mb.gst_amount, 0.0)
		self.assertEqual(mb.total, 200.0)
		# Room (1070) + Minibar (200) - Payment (500) = 770
		self.assertEqual(folio.balance, 770.0)
		self.assertEqual(ledger_calls2[0]["credit"], 14.0)
		self.assertTrue(out2["ok"])

	def test_rejects_stale_modified_concurrency(self):
		folio = self._make_folio()
		with self.assertRaises(ValueError):
			self._run_edit(
				folio,
				charge_row="CHG-MB",
				qty=2,
				unit_rate=100,
				gst_rate=7,
				reason="Concurrent edit",
				expected_modified="2026-11-29 11:00:00.000000",
			)

	def test_rejects_closed_invoiced_voided_and_room_lines(self):
		closed = self._make_folio(status="Closed")
		with self.assertRaises(ValueError):
			self._run_edit(closed, charge_row="CHG-MB", qty=2, unit_rate=100, gst_rate=7, reason="Closed")

		invoiced = self._make_folio(invoice_number="INV-TH-26-00001")
		with self.assertRaises(ValueError):
			self._run_edit(invoiced, charge_row="CHG-MB", qty=2, unit_rate=100, gst_rate=7, reason="Invoiced")

		open_folio = self._make_folio()
		with self.assertRaises(ValueError):
			self._run_edit(open_folio, charge_row="CHG-ROOM", qty=1, unit_rate=900, gst_rate=7, reason="Room")

		open_folio.charges.append(
			_FakeCharge(
				name="CHG-MB-REV",
				charge_type="Minibar",
				description="Reversal",
				qty=1,
				rate=-100.0,
				amount=-100.0,
				gst_rate=7.0,
				auto_posted=0,
				reversal_of="CHG-MB",
				corrects_row=None,
			)
		)
		with self.assertRaises(ValueError):
			self._run_edit(open_folio, charge_row="CHG-MB", qty=2, unit_rate=100, gst_rate=7, reason="Voided")

	def test_rejects_prior_business_date_charge_edit(self):
		folio = self._make_folio()
		folio.charges[1].posting_date = "2026-11-28"
		with self.assertRaises(ValueError):
			self._run_edit(
				folio,
				business_date="2026-11-29",
				charge_row="CHG-MB",
				qty=2,
				unit_rate=100,
				gst_rate=7,
				reason="Prior day edit",
			)

	def test_zero_delta_tax_split_writes_paired_ledger_audit_entries(self):
		folio = self._make_folio()
		# Old line: amount=100.00, gst_rate=7%, total=107.00 -> change to amount=107.00, gst_rate=0%, total=107.00
		out, ledger_calls, _ = self._run_edit(
			folio,
			charge_row="CHG-MB",
			qty=1,
			unit_rate=107,
			gst_rate=0,
			reason="Tax-exempt inclusive price",
		)
		self.assertTrue(out["ok"])
		self.assertEqual(len(ledger_calls), 2)
		self.assertEqual(ledger_calls[0]["credit"], 107.0)
		self.assertEqual(ledger_calls[0]["business_date"], "2026-11-29")
		self.assertEqual(ledger_calls[1]["debit"], 107.0)
		self.assertEqual(ledger_calls[1]["business_date"], "2026-11-29")

	def test_rejects_editing_original_line_that_was_already_corrected(self):
		folio = self._make_folio()
		folio.charges.append(
			_FakeCharge(
				name="CHG-MB-CORR",
				posting_date="2026-11-29",
				charge_type="Minibar",
				description="Corrected",
				qty=1,
				rate=90.0,
				amount=90.0,
				gst_rate=7.0,
				auto_posted=0,
				reversal_of=None,
				corrects_row="CHG-MB",
			)
		)
		with self.assertRaises(ValueError):
			self._run_edit(folio, charge_row="CHG-MB", qty=2, unit_rate=100, gst_rate=7, reason="Already corrected")


if __name__ == "__main__":
	unittest.main()
