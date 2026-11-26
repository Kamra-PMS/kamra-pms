"""Finance close through ordinary claim/report endpoints, synthetic rollback fixtures.

Run on an isolated migrated Frappe test site, never an operational hotel site.
"""
from __future__ import annotations

import io
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from werkzeug.datastructures import FileStorage

from kamra import api, cashier, counter_income, pos
from kamra import folio as folio_mod
from kamra import hotel_finance_reports as reports
from kamra import ota_finance
from kamra import ota_finance_reconciliation as reconciliation
from kamra.tests.audit_fixtures import (
	TODAY, YESTERDAY, AuditTestCase, d, ensure_user, guest_folio,
	make_property, make_reservation, make_room, make_room_type,
)

PROP_A, PROP_B = "UT Hotel Finance Close A", "UT Hotel Finance Close B"


class TestHotelFinanceReports(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		self._statement_paths = set()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		for prop in self.properties:
			# The zero-tax financial fixture uses the explicit Fixed pack setting;
			# Thailand treats zero room tax as its default 7 percent VAT.
			make_property(prop, currency="THB", country="India", gst_mode="Fixed", business_date=TODAY)
		self.rt = make_room_type(PROP_A, "FCLOSE", base_price=1000, tax_percent=0)
		self.room = make_room(PROP_A, self.rt, "FCLOSE-101")
		self.res = make_reservation(PROP_A, self.rt, YESTERDAY, TODAY,
			status="Checked In", room=self.room, source="OTA", channel="Agoda",
			ota_ref="SYNTHETIC-AGODA-CLOSE-1", is_pay_at_hotel=0)
		folio_mod.post_room_night(self.res, YESTERDAY)
		self.folio = guest_folio(self.res.name)

	def tearDown(self):
		try:
			super().tearDown()
		finally:
			# Only files created by this synthetic test are removed. Database
			# rollback alone cannot clean the private upload directory.
			for path in self._statement_paths:
				Path(path).unlink(missing_ok=True)

	def statement(self, kind, content, *, key, approve=True):
		upload = FileStorage(stream=io.BytesIO(content.encode("utf-8")), filename="synthetic-finance.csv", content_type="text/csv")
		with patch.object(frappe, "request", SimpleNamespace(files={"file": upload})):
			file = reconciliation.upload_statement(PROP_A)["file"]
		self._statement_paths.add(frappe.get_doc("File", file).get_full_path())
		statement = reconciliation.import_statement(
			PROP_A, kind, file, "travigo-agoda-v1" if kind == "Agoda" else "travigo-bank-v1", key)
		if approve:
			reconciliation.review_import(PROP_A, statement["name"], 1, "Synthetic statement identity and amount reviewed")
		rows = frappe.get_all("OTA Statement Row", filters={"statement_import": statement["name"]}, fields=["name", "row_id"])
		return statement, {row.row_id: row.name for row in rows}

	def claim(self):
		return ota_finance.create_claim(PROP_A, self.folio, "Agoda Collect", "1000.00", "150.00",
			"Deducted", self.res.ota_ref, "Synthetic confirmed collection and commission evidence", "ut-close-claim")

	def test_expected_receivable_is_not_cash_or_new_sales(self):
		before = reports.daily_close(PROP_A, TODAY)
		claim = self.claim()
		after = reports.daily_close(PROP_A, TODAY)
		self.assertEqual(after["totals"]["sales"], before["totals"]["sales"])
		self.assertEqual(after["totals"]["ota_expected_created"], "850.00")
		self.assertEqual(after["totals"]["ota_ar_closing"], "850.00")
		self.assertEqual(after["totals"]["ota_bank_received"], "0.00")
		self.assertEqual(after["cashier"]["net"], "0.00")
		self.assertTrue(all(check["ok"] for check in after["checks"]))
		self.assertEqual(after["claims"][0]["name"], claim["name"])
		self.assertEqual(after["source_digest"], reports.daily_close(PROP_A, TODAY)["source_digest"])
		self.assertTrue(any(r["source_name"] == claim["name"] for r in after["journal"]))

	def test_historical_movements_and_asof_opening_do_not_mix_dates(self):
		self.claim()
		old = reports.daily_close(PROP_A, YESTERDAY)
		self.assertEqual(old["claims"], [])
		self.assertEqual(old["totals"]["ota_ar_closing"], "0.00")
		frappe.db.set_value("Property", PROP_A, "business_date", d(1))
		frappe.clear_document_cache("Property", PROP_A)
		next_day = reports.daily_close(PROP_A, d(1))
		self.assertEqual(next_day["totals"]["ota_expected_created"], "0.00")
		self.assertEqual(next_day["totals"]["ota_ar_opening"], "850.00")
		self.assertEqual(next_day["totals"]["ota_ar_debits"], "0.00")
		self.assertEqual(next_day["totals"]["ota_ar_closing"], "850.00")

	def test_reviewed_partial_batch_adjustment_offset_refund_report_controls(self):
		first = self.claim()
		room = make_room(PROP_A, self.rt, "FCLOSE-102")
		second_res = make_reservation(PROP_A, self.rt, YESTERDAY, TODAY,
			status="Checked In", room=room, source="OTA", channel="Agoda",
			ota_ref="SYNTHETIC-AGODA-CLOSE-2", is_pay_at_hotel=0)
		folio_mod.post_room_night(second_res, YESTERDAY)
		second = ota_finance.create_claim(PROP_A, guest_folio(second_res.name), "Agoda Collect", "1000.00", "150.00",
			"Deducted", second_res.ota_ref, "Synthetic second collection/commission evidence", "ut-close-claim-2")
		after_claims = reports.daily_close(PROP_A, TODAY)
		self.assertEqual(after_claims["totals"]["ota_ar_closing"], "1700.00")
		self.assertEqual(after_claims["totals"]["ota_bank_received"], "0.00")
		self.assertEqual(after_claims["cashier"]["net"], "0.00")
		ledger_count = frappe.db.count("Folio Ledger Entry", {"property": PROP_A})
		charge_count = frappe.db.count("Folio Charge", {"parent": self.folio})
		_, ota_rows = self.statement("Agoda", "row_id,batch_ref,booking_ref,posting_date,currency,kind,amount\n"
			+ f"CLOSE-P1,CLOSE-BATCH,{self.res.ota_ref},{TODAY},THB,Payout,600.00\n"
			+ f"CLOSE-P2,CLOSE-BATCH,{second_res.ota_ref},{TODAY},THB,Payout,800.00\n"
			+ f"CLOSE-A1,CLOSE-ADJUST,{self.res.ota_ref},{TODAY},THB,Adjustment,50.00\n"
			+ f"CLOSE-O1,CLOSE-KNOWN-SETTLEMENT-FEE,{self.res.ota_ref},{TODAY},THB,Offset,20.00\n"
			+ f"CLOSE-R1,CLOSE-REFUND,{self.res.ota_ref},{TODAY},THB,Refund,-100.00\n"
			+ f"CLOSE-C1,CLOSE-COMMISSION,{self.res.ota_ref},{TODAY},THB,Commission,-150.00\n", key="ut-close-ota-import")
		_, bank_rows = self.statement("Bank", "row_id,bank_ref,posting_date,currency,direction,amount\n"
			+ f"CLOSE-B1,SYN-CLOSE-BANK-CREDIT,{TODAY},THB,Credit,1500.00\n"
			+ f"CLOSE-B2,SYN-CLOSE-BANK-DEBIT,{TODAY},THB,Debit,100.00\n"
			+ f"CLOSE-B3,SYN-CLOSE-BANK-UNMATCHED,{TODAY},THB,Credit,75.00\n", key="ut-close-bank-import")
		after_review = reports.daily_close(PROP_A, TODAY)
		self.assertEqual(after_review["totals"]["ota_ar_closing"], "1700.00")
		self.assertEqual(after_review["totals"]["ota_bank_received"], "0.00")
		self.assertEqual(after_review["cashier"]["net"], "0.00")
		self.assertEqual(frappe.db.count("Folio Ledger Entry", {"property": PROP_A}), ledger_count)
		self.assertEqual(frappe.db.count("Folio Charge", {"parent": self.folio}), charge_count)
		def allocate(claim, kind, value, row_id, bank_id=None, note=None):
			return reconciliation.allocate(PROP_A, claim, bank_row=bank_rows[bank_id] if bank_id else None,
				statement_rows=[{"row": ota_rows[row_id], "amount": value.lstrip("-")}],
				amount=value, kind=kind, note=note or "Synthetic allocation source and amount reviewed", idempotency_key="ut-" + row_id)
		allocate(first["name"], "Adjustment", "50.00", "CLOSE-A1")
		allocate(first["name"], "Offset", "20.00", "CLOSE-O1",
			note="Synthetic known 20.00 settlement fee evidenced by CLOSE-KNOWN-SETTLEMENT-FEE; AR-only Offset, not commission reallocation")
		after_fee = reports.daily_close(PROP_A, TODAY)
		self.assertEqual(after_fee["totals"]["ota_ar_closing"], "1730.00")
		self.assertEqual(after_fee["totals"]["ota_bank_received"], "0.00")
		self.assertEqual(after_fee["cashier"]["net"], "0.00")
		allocate(first["name"], "Payout", "600.00", "CLOSE-P1", "CLOSE-B1")
		allocate(second["name"], "Payout", "800.00", "CLOSE-P2", "CLOSE-B1")
		after_batch = reports.daily_close(PROP_A, TODAY)
		self.assertEqual(after_batch["totals"]["ota_ar_closing"], "330.00")
		self.assertEqual(after_batch["totals"]["ota_bank_received"], "1400.00")
		allocate(first["name"], "Refund", "100.00", "CLOSE-R1", "CLOSE-B2")
		report = reports.daily_close(PROP_A, TODAY)
		expected = {"ota_expected_created": "1700.00", "ota_ar_opening": "0.00",
			"ota_ar_debits": "2150.00", "ota_ar_credits": "1720.00", "ota_ar_closing": "430.00",
			"ota_bank_received": "1400.00", "ota_refunds": "100.00", "ota_adjustments": "-50.00",
			"ota_offsets": "20.00", "bank_unmatched": "75.00", "bank_partial": "100.00", "imports_pending": 0}
		self.assertEqual({key: report["totals"][key] for key in expected}, expected)
		self.assertEqual(report["cashier"]["net"], "0.00")
		self.assertTrue(all(check["ok"] for check in report["checks"]))
		claims = {claim["name"]: claim for claim in report["claims"]}
		self.assertEqual((claims[first["name"]]["outstanding"], claims[second["name"]]["outstanding"]), ("380.00", "50.00"))
		rows = {row["name"]: row for row in report["statement_rows"]}
		batch = rows[bank_rows["CLOSE-B1"]]
		self.assertEqual((batch["remaining_amount"], batch["claim_count"], batch["batch"]), ("100.00", 2, True))
		self.assertEqual(rows[ota_rows["CLOSE-C1"]]["allocated_amount"], "0.00")
		with self.assertRaises(frappe.ValidationError):
			allocate(first["name"], "Offset", "150.00", "CLOSE-C1")
		after_error = reports.daily_close(PROP_A, TODAY)
		self.assertEqual(after_error["totals"], report["totals"])
		self.assertEqual(after_error["source_digest"], report["source_digest"])
		for format in ("csv", "json"):
			exported = reports.export_close(PROP_A, TODAY, format)
			self.assertEqual(exported["totals"], report["totals"])
			self.assertEqual(exported["source_digest"], report["source_digest"])

	def test_manual_export_carries_same_totals_and_digest(self):
		self.claim()
		report = reports.daily_close(PROP_A, TODAY)
		for format in ("csv", "json"):
			export = reports.export_close(PROP_A, TODAY, format)
			self.assertEqual(export["totals"], report["totals"])
			self.assertEqual(export["source_digest"], report["source_digest"])
			self.assertIn(report["source_digest"], export["content"])
			if format == "json":
				self.assertEqual(json.loads(export["content"])["claims"][0]["source_ref"], self.res.ota_ref)

	def test_real_import_review_cutoff_preserves_historical_report_digest(self):
		statement, rows = self.statement("Bank", "row_id,bank_ref,posting_date,currency,direction,amount\n"
			+ f"CLOSE-HIST-B1,SYN-CLOSE-HISTORY-BANK,{TODAY},THB,Credit,850.00\n",
			key="ut-close-history-bank", approve=False)
		before = reports.daily_close(PROP_A, TODAY)
		self.assertEqual(before["totals"]["imports_pending"], 1)
		self.assertEqual(before["totals"]["bank_unmatched"], "0.00")
		frappe.db.set_value("Property", PROP_A, "business_date", d(1))
		frappe.clear_document_cache("Property", PROP_A)
		reconciliation.review_import(PROP_A, statement["name"], 1, "Synthetic approval on next business date")
		after = reports.daily_close(PROP_A, TODAY)
		self.assertEqual(after["totals"], before["totals"])
		self.assertEqual(after["source_digest"], before["source_digest"])
		self.assertEqual(after["imports"][0]["status"], "Pending Review")
		self.assertIsNone(after["imports"][0]["reviewed_by"])
		tomorrow = reports.daily_close(PROP_A, d(1))
		self.assertEqual(tomorrow["totals"]["imports_pending"], 0)
		self.assertEqual(tomorrow["totals"]["bank_unmatched"], "850.00")
		self.assertEqual(tomorrow["statement_rows"][0]["name"], rows["CLOSE-HIST-B1"])
		self.assertEqual(tomorrow["imports"][0]["reviewed_business_date"], d(1))

	def test_later_approval_preserves_public_historical_report_and_digest(self):
		# Exercise the public report endpoint against synthetic read fixtures;
		# no reconciliation records or actions are created by this test.
		statement = {field: None for field in reports.IMPORT_FIELDS}
		statement.update({"name": "SYN-IMPORT-HISTORY", "property": PROP_A, "kind": "Bank",
			"template": "travigo-bank-v1", "file": "SYN-PRIVATE-FILE", "content_hash": "synthetic-hash",
			"business_date": TODAY, "status": "Pending Review", "imported_by": "Administrator",
			"imported_at": TODAY + " 12:00:00", "row_count": 1})
		row = {field: "" for field in reports.ROW_FIELDS}
		row.update({"name": "SYN-ROW-HISTORY", "property": PROP_A, "statement_import": statement["name"],
			"kind": "Bank", "row_id": "SYN-ROW-1", "posting_date": TODAY, "currency": "THB",
			"entry_kind": "Credit", "signed_amount": "850.00", "source_ref": "SYN-BANK-REF-1",
			"fingerprint": "synthetic-fingerprint"})
		def source_rows(doctype, filters, fields):
			return deepcopy([statement] if doctype == "OTA Statement Import" else [row] if doctype == "OTA Statement Row" else [])
		with patch.object(reports, "_rows", side_effect=source_rows):
			before = reports.daily_close(PROP_A, TODAY)
			statement.update({"status": "Approved", "reviewed_by": "synthetic-finance@example.com",
				"reviewed_at": d(1) + " 09:00:00", "reviewed_business_date": d(1), "review_note": "Approved tomorrow"})
			frappe.db.set_value("Property", PROP_A, "business_date", d(1))
			frappe.clear_document_cache("Property", PROP_A)
			after = reports.daily_close(PROP_A, TODAY)
		self.assertEqual(before["totals"], after["totals"])
		self.assertEqual(before["source_digest"], after["source_digest"])
		self.assertEqual(after["imports"][0]["status"], "Pending Review")
		self.assertEqual(after["statement_rows"][0]["review_status"], "Pending Review")
		for field in ("reviewed_by", "reviewed_at", "reviewed_business_date", "review_note"):
			self.assertIsNone(after["imports"][0][field])
		self.assertEqual(statement["status"], "Approved")  # report projection never mutates source

	def test_saved_pack_summary_excludes_private_statement_details(self):
		self.claim()
		summary = reports.build_close_summary(PROP_A, TODAY)
		self.assertEqual(summary["ledger_controls"]["ota_ar_closing"], "850.00")
		for private_key in ("claims", "imports", "statement_rows", "allocations", "journal", "cashier"):
			self.assertNotIn(private_key, summary)
		self.assertNotIn(self.res.ota_ref, json.dumps(summary))

	def test_agent_cannot_widen_financial_permission_to_private_sources(self):
		user = ensure_user("ut-fin-close-agent@example.com", ["Kamra Agent"])
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- synthetic fixture
		for endpoint in (reports.daily_close, reports.export_close):
			with self.assertRaises(frappe.PermissionError):
				endpoint(PROP_A, TODAY)

	def test_roles_property_scope_and_invalid_dates(self):
		user = ensure_user("ut-fin-close-scope@example.com", ["Finance"])
		frappe.get_doc({"doctype": "User Permission", "user": user, "allow": "Property", "for_value": PROP_B}).insert(ignore_permissions=True)
		frappe.clear_cache(user=user)
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- synthetic fixture
		for endpoint in (reports.daily_close, reports.export_close):
			with self.assertRaises(frappe.PermissionError):
				endpoint(PROP_A, TODAY)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- synthetic fixture restore
		for value in ("2031-2-01", d(1), "2031-02-30"):
			with self.assertRaises((frappe.ValidationError, ValueError)):
				reports.daily_close(PROP_A, value)


class TestCounterIncomeReports(AuditTestCase):
	properties = ("UT Counter Close A", "UT Counter Close B")

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		for prop in self.properties:
			make_property(prop, currency="THB", country="Thailand", business_date=TODAY)
		self.property = self.properties[0]
		self.category = frappe.get_doc({"doctype": "Transaction Code", "code": "UT-COUNTER-REPORT-LAUNDRY",
			"description": "=Laundry income category", "property": self.property, "txn_type": "Revenue",
			"revenue_group": "Other", "charge_type": "Laundry", "default_tax_rate": 7, "gl_code": "4001-Counter-Laundry"}).insert(ignore_permissions=True).name

	def bill(self, description="=Laundry(ORD-freeform)", amount="10.50", key="ut-counter-close-bill"):
		return counter_income.create_counter_bill(self.property, description, amount, self.category, key,
			bill_to_name="SYNTHETIC PRIVATE BUYER", tax_rate="7")

	def test_counter_charge_then_partial_receipt_and_retry_count_once(self):
		before = reports.daily_close(self.property, TODAY)
		bill = self.bill()
		created = reports.daily_close(self.property, TODAY)
		self.assertEqual(before["totals"]["sales"], "0.00")
		self.assertEqual(created["totals"]["sales"], "10.50")
		self.assertEqual(created["cashier"]["net"], "0.00")
		self.assertEqual(created["totals"]["ota_ar_closing"], "0.00")
		charge = created["counter"]["charges"][0]
		self.assertEqual((charge["amount"], charge["tax_amount"], charge["total"]), ("10.50", "0.74", "11.24"))
		self.assertEqual((charge["category_name"], charge["transaction_code"], charge["gl_code"]),
			("=Laundry income category", self.category, "4001-Counter-Laundry"))
		self.assertEqual((created["counter"]["folios"][0]["balance"], created["counter"]["folios"][0]["payment_status"]), ("11.24", "Unpaid"))
		self.assertNotIn("SYNTHETIC PRIVATE BUYER", json.dumps(created))
		cashier.open_session(self.property, 0)
		api.add_folio_payment(bill["folio"], "Cash", "4.00", reference="SYN-COUNTER-PARTIAL", idempotency_key="ut-counter-close-pay-1")
		partial = reports.daily_close(self.property, TODAY)
		self.assertEqual((partial["totals"]["sales"], partial["cashier"]["net"]), ("10.50", "4.00"))
		self.assertEqual((partial["counter"]["folios"][0]["paid_amount"], partial["counter"]["folios"][0]["balance"],
			partial["counter"]["folios"][0]["payment_status"]), ("4.00", "7.24", "Partially Paid"))
		self.assertEqual(len(partial["counter"]["payments"]), 1)
		again = api.add_folio_payment(bill["folio"], "Cash", "4.00", reference="SYN-COUNTER-PARTIAL", idempotency_key="ut-counter-close-pay-1")
		self.assertEqual(again["idempotent_replay"], 1)
		replay = reports.daily_close(self.property, TODAY)
		self.assertEqual((replay["totals"], replay["source_digest"]), (partial["totals"], partial["source_digest"]))
		api.add_folio_payment(bill["folio"], "Cash", "7.24", reference="SYN-COUNTER-FINAL", idempotency_key="ut-counter-close-pay-2")
		paid = reports.daily_close(self.property, TODAY)
		self.assertEqual((paid["totals"]["sales"], paid["cashier"]["net"]), ("10.50", "11.24"))
		self.assertEqual((paid["counter"]["folios"][0]["balance"], paid["counter"]["folios"][0]["payment_status"]), ("0.00", "Paid"))
		self.assertTrue(all(check["ok"] for check in paid["checks"]))
		export = reports.export_close(self.property, TODAY, "csv")
		self.assertIn("'=Laundry(ORD-freeform)", export["content"])
		self.assertIn("'=Laundry income category", export["content"])
		self.assertIn(charge["name"], export["content"])
		self.assertNotIn("SYNTHETIC PRIVATE BUYER", export["content"])
		self.assertEqual(export["totals"], paid["totals"])

	def test_exact_pos_order_text_in_counter_label_cannot_reactivate_voided_pos_sale(self):
		room_type = make_room_type(self.property, "CTRPOS", base_price=1000, tax_percent=7)
		room = make_room(self.property, room_type, "CTRPOS101")
		reservation = make_reservation(self.property, room_type, TODAY, d(1), status="Checked In", room=room)
		outlet = frappe.get_doc({"doctype": "POS Outlet", "property": self.property,
			"outlet_name": "UT Counter Report POS", "outlet_type": "Restaurant", "gst_rate": 0}).insert(ignore_permissions=True).name
		item = frappe.get_doc({"doctype": "Menu Item", "property": self.property, "outlet": outlet,
			"item_name": "UT Counter Source Sandwich", "category": "Food", "price": 200,
			"is_veg": 1, "available": 1, "prep_station": "Kitchen", "is_alcohol": 0}).insert(ignore_permissions=True).name
		order = pos.create_order(outlet, [{"menu_item": item, "qty": 1}], room=room, order_type="Room Service")["order"]
		pos.deliver_order(order)
		initial = reports.daily_close(self.property, TODAY)
		self.assertEqual((initial["totals"]["sales"], initial["sales"]["amounts"]["food"]), ("200.00", "200.00"))
		guest_bill = frappe.get_doc("Folio", guest_folio(reservation.name))
		charge = next(row.name for row in guest_bill.charges if f"({order})" in (row.description or ""))
		api.void_folio_charge(guest_bill.name, charge, reason="Synthetic POS charge posted in error")
		self.assertEqual(reports.daily_close(self.property, TODAY)["totals"]["sales"], "0.00")
		self.bill(description=f"EVT-independent laundry ({order})", amount="100.00", key="ut-counter-exact-pos-text")
		after = reports.daily_close(self.property, TODAY)
		self.assertEqual((after["totals"]["sales"], after["sales"]["amounts"]["food"]), ("100.00", "0.00"))
		self.assertEqual(after["cashier"]["net"], "0.00")
		self.assertEqual(after["counter"]["charges"][0]["description"], f"EVT-independent laundry ({order})")

	def test_counter_asof_date_scope_and_freeform_event_label(self):
		bill = self.bill(description="EVT-parking (ORD-freeform)", amount="100.00", key="ut-counter-history-bill")
		before = reports.daily_close(self.property, TODAY)
		self.assertEqual(before["totals"]["sales"], "100.00")
		self.assertEqual(before["counter"]["folios"][0]["balance"], "107.00")
		frappe.db.set_value("Property", self.property, "business_date", d(1))
		frappe.clear_document_cache("Property", self.property)
		cashier.open_session(self.property, 0)
		api.add_folio_payment(bill["folio"], "Cash", "40.00", reference="SYN-COUNTER-NEXT-DAY", idempotency_key="ut-counter-history-pay")
		historical = reports.daily_close(self.property, TODAY)
		self.assertEqual(historical["source_digest"], before["source_digest"])
		self.assertEqual(historical["counter"]["folios"][0]["balance"], "107.00")
		tomorrow = reports.daily_close(self.property, d(1))
		self.assertEqual((tomorrow["totals"]["sales"], tomorrow["cashier"]["net"]), ("0.00", "40.00"))
		self.assertEqual(tomorrow["counter"]["charges"], [])
		self.assertEqual((tomorrow["counter"]["folios"][0]["balance"], tomorrow["counter"]["folios"][0]["payment_status"]), ("67.00", "Partially Paid"))
		api.add_folio_payment(bill["folio"], "Cash", "67.00", reference="SYN-COUNTER-NEXT-DAY-FINAL", idempotency_key="ut-counter-history-pay-final")
		closed = api.close_folio(bill["folio"])
		self.assertTrue(closed["invoice_number"])
		after_close = reports.daily_close(self.property, TODAY)
		self.assertEqual(after_close["source_digest"], before["source_digest"])
		self.assertEqual(after_close["totals"], before["totals"])
		self.assertEqual(after_close["counter"]["folios"][0]["balance"], "107.00")
		self.assertNotIn("invoice_number", after_close["counter"]["folios"][0])
		self.assertNotIn(closed["invoice_number"], json.dumps(after_close))
		self.assertNotIn(closed["invoice_number"], reports.export_close(self.property, TODAY, "csv")["content"])
		other = reports.daily_close(self.properties[1], TODAY)
		self.assertEqual(other["counter"]["folios"], [])
		user = ensure_user("ut-counter-close-scope@example.com", ["Finance"])
		frappe.get_doc({"doctype": "User Permission", "user": user, "allow": "Property", "for_value": self.properties[1]}).insert(ignore_permissions=True)
		frappe.clear_cache(user=user)
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- synthetic fixture
		with self.assertRaises(frappe.PermissionError):
			reports.daily_close(self.property, TODAY)
