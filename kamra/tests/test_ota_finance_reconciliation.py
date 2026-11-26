"""Rollback-only installed Frappe tests using synthetic statements and claims.

Run only on an isolated test site: bench --site test.localhost run-tests
--app kamra --module kamra.tests.test_ota_finance_reconciliation.
One test dispatches through frappe.handler.execute_cmd with a real request;
it verifies method/whitelist/permission routing, not an external HTTP or CSRF
round trip. No live financial data or external connector is used.
"""

from __future__ import annotations

import csv
import io
import json
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import frappe

from kamra import folio as folio_mod
from kamra import ota_finance, ota_finance_reconciliation as recon
from kamra.ota_finance_money import money
from kamra.tests.audit_fixtures import (
	TODAY, YESTERDAY, AuditTestCase, ensure_user, guest_folio, make_property,
	make_reservation, make_room, make_room_type,
)

PROP_A, PROP_B = "UT OTA Recon A", "UT OTA Recon B"
FINANCE, DESK = "ut-ota-recon-finance@example.com", "ut-ota-recon-desk@example.com"
HEADERS = {
	"Agoda": ["row_id", "batch_ref", "booking_ref", "posting_date", "currency", "kind", "amount"],
	"Bank": ["row_id", "bank_ref", "posting_date", "currency", "direction", "amount"],
}


class TestOtaFinanceReconciliation(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		# Use the existing Fixed-tax pack to make this arithmetic fixture
		# explicitly zero-tax. The Thailand pack treats zero as its default
		# 7% VAT; currency stays THB and no production tax behavior changes.
		make_property(PROP_A, business_date=TODAY, country="India", currency="THB", gst_mode="Fixed")
		make_property(PROP_B, business_date=TODAY, country="India", currency="THB", gst_mode="Fixed")
		self.rt = make_room_type(PROP_A, "OTARC", base_price=1000, tax_percent=0)
		self.counter, self.private_paths = 0, set()
		self.claim = self.new_claim("UT-AGODA-RECON-1", "OTARC101")

	def tearDown(self):
		paths = self.private_paths.copy()
		super().tearDown()
		# AuditTestCase rolled back every File/financial row first. Only this
		# test's generated private fixture bytes remain to clean up.
		for path in paths:
			if path.name.startswith(("ut-ota-recon-", "ota-statement-")):
				path.unlink(missing_ok=True)

	def new_claim(self, ref: str, room_number: str):
		room = make_room(PROP_A, self.rt, room_number)
		res = make_reservation(PROP_A, self.rt, YESTERDAY, TODAY, status="Checked In", room=room,
		                       source="OTA", channel="Agoda", ota_ref=ref, is_pay_at_hotel=0)
		self.assertTrue(folio_mod.post_room_night(res, YESTERDAY))
		return ota_finance.create_claim(
			property=PROP_A, folio=guest_folio(res.name), collection_mode="Agoda Collect",
			gross_amount="1000.00", commission_amount="150.00", commission_mode="Deducted",
			source_ref=ref, evidence="Synthetic agreement: Agoda collected 1000, deducts 150.", idempotency_key=ref,
		)

	def private_file(self, kind: str, lines: list[list]):
		from frappe.utils.file_manager import save_file
		self.counter += 1
		buffer = io.StringIO(newline="")
		writer = csv.writer(buffer, lineterminator="\n")
		writer.writerow(HEADERS[kind])
		writer.writerows(lines)
		filename = f"ut-ota-recon-{frappe.generate_hash(length=16)}.csv"
		doc = save_file(filename, buffer.getvalue().encode(), None, None, is_private=1)
		self.private_paths.add(Path(doc.get_full_path()))
		return doc

	def statement(self, kind: str, lines: list[list], *, approve=True):
		file = self.private_file(kind, lines)
		result = recon.import_statement(PROP_A, kind, file.name, f"travigo-{kind.lower()}-v1", f"import-{self.counter}")
		if approve:
			recon.review_import(PROP_A, result["name"], 1, "Synthetic source and totals checked.")
		rows = frappe.get_all(recon.ROW, filters={"statement_import": result["name"]}, fields=["name", "row_id"])
		return result, {r.row_id: r.name for r in rows}, file

	def evidence(self, *, payout="850.00", bank="850.00", bank_direction="Credit", entry_kind="Payout", ref=None):
		ref = ref or self.claim["source_ref"]
		_import, ota, _file = self.statement("Agoda", [["ota1", "batch1", ref, TODAY, "THB", entry_kind, payout]])
		_import, bank_rows, _file = self.statement("Bank", [["bank1", "acct1:txn1", TODAY, "THB", bank_direction, bank]])
		return ota["ota1"], bank_rows["bank1"]

	def post(self, ota, bank=None, amount="850.00", *, kind="Payout", claim=None, key="allocation-1"):
		return recon.allocate(
			property=PROP_A, claim=(claim or self.claim)["name"], bank_row=bank,
			statement_rows=json.dumps([{"row": ota, "amount": str(abs(Decimal(amount)))}]),
			amount=amount, kind=kind, note="Synthetic reviewed allocation.\nSource refs and amounts checked.", idempotency_key=key,
		)

	def ar(self, claim=None):
		rows = frappe.get_all("Folio Ledger Entry", filters={"property": PROP_A, "folio": (claim or self.claim)["folio"], "ledger": "AR"}, fields=["debit", "credit"])
		return sum((money(r.debit) - money(r.credit) for r in rows), Decimal(0))

	def test_imports_are_private_review_evidence_not_receipts(self):
		cash = frappe.db.count("Cashier Transaction", {"property": PROP_A})
		result, rows, source = self.statement("Agoda", [["ota1", "batch1", self.claim["source_ref"], TODAY, "THB", "Payout", "850"]], approve=False)
		self.assertEqual(result["status"], "Pending Review")
		self.assertEqual(self.ar(), Decimal("850.00"))
		self.assertEqual(frappe.db.count("Cashier Transaction", {"property": PROP_A}), cash)
		source.reload()
		self.assertEqual((source.owner, source.attached_to_doctype, source.attached_to_name, source.is_private), ("Administrator", recon.IMPORT, result["name"], 1))
		with self.assertRaisesRegex(frappe.ValidationError, "Review and approve"):
			self.post(rows["ota1"], amount="10", kind="Offset")

	def test_partial_then_full_payout_replays_without_double_receiving(self):
		ota, bank = self.evidence()
		first = self.post(ota, bank, "400.00")
		self.assertEqual((first["status"], first["ledger_effect"], first["cash_amount"]), ("Posted", "400.00", "400.00"))
		self.assertEqual(self.ar(), Decimal("450.00"))
		listed = recon.list_statements(PROP_A)
		self.assertEqual({r["status"] for r in listed["rows"]}, {"Partial"})
		again = self.post(ota, bank, "400.00")
		self.assertEqual((again["name"], again["idempotent_replay"]), (first["name"], True))
		self.post(ota, bank, "450.00", key="allocation-2")
		self.assertEqual(self.ar(), Decimal("0.00"))
		self.assertEqual({r["status"] for r in recon.list_statements(PROP_A)["rows"]}, {"Matched"})
		bank_row = next(r for r in recon.list_statements(PROP_A)["rows"] if r["kind"] == "Bank")
		self.assertEqual((bank_row["allocation_count"], bank_row["claim_count"], bank_row["batch"]), (2, 1, False))
		self.assertEqual(frappe.db.count(recon.ALLOCATION, {"property": PROP_A}), 2)
		with self.assertRaisesRegex(frappe.ValidationError, "different details"):
			self.post(ota, bank, "399.00")

	def test_one_bank_batch_can_pay_two_claims_but_capacity_is_shared(self):
		other = self.new_claim("UT-AGODA-RECON-2", "OTARC102")
		_import, ota, _file = self.statement("Agoda", [
			["ota1", "batch1", self.claim["source_ref"], TODAY, "THB", "Payout", "850"],
			["ota2", "batch1", other["source_ref"], TODAY, "THB", "Payout", "850"],
		])
		_import, bank, _file = self.statement("Bank", [["bank1", "acct1:txn1", TODAY, "THB", "Credit", "1700"]])
		self.post(ota["ota1"], bank["bank1"])
		self.post(ota["ota2"], bank["bank1"], claim=other, key="allocation-2")
		self.assertEqual((self.ar(), self.ar(other)), (Decimal(0), Decimal(0)))
		bank_row = next(r for r in recon.list_statements(PROP_A)["rows"] if r["kind"] == "Bank")
		self.assertEqual((bank_row["allocated_amount"], bank_row["remaining_amount"]), ("1700.00", "0.00"))
		self.assertEqual((bank_row["allocation_count"], bank_row["claim_count"], bank_row["batch"]), (2, 2, True))
		with self.assertRaises(frappe.ValidationError):
			self.post(ota["ota2"], bank["bank1"], "1", claim=other, key="allocation-3")

	def test_bank_capacity_prevents_clearing_two_claims_from_one_small_transfer(self):
		other = self.new_claim("UT-AGODA-RECON-2", "OTARC102")
		_import, ota, _file = self.statement("Agoda", [
			["ota1", "batch1", self.claim["source_ref"], TODAY, "THB", "Payout", "850"],
			["ota2", "batch1", other["source_ref"], TODAY, "THB", "Payout", "850"],
		])
		_import, bank, _file = self.statement("Bank", [["bank1", "acct1:txn1", TODAY, "THB", "Credit", "850"]])
		self.post(ota["ota1"], bank["bank1"])
		with self.assertRaisesRegex(frappe.ValidationError, "bank row.*insufficient"):
			self.post(ota["ota2"], bank["bank1"], claim=other, key="allocation-2")
		self.assertEqual(self.ar(other), Decimal("850.00"))

	def test_adjustment_increases_expected_ar_and_offset_reduces_it_without_cash(self):
		_import, rows, _file = self.statement("Agoda", [
			["adj", "batch1", self.claim["source_ref"], TODAY, "THB", "Adjustment", "50"],
			["off", "batch1", self.claim["source_ref"], TODAY, "THB", "Offset", "25"],
			["pay", "batch1", self.claim["source_ref"], TODAY, "THB", "Payout", "875"],
		])
		adjusted = self.post(rows["adj"], amount="50", kind="Adjustment")
		self.assertEqual((adjusted["ledger_effect"], adjusted["cash_amount"]), ("-50.00", "0.00"))
		self.assertEqual(self.ar(), Decimal("900.00"))
		offset = self.post(rows["off"], amount="25", kind="Offset", key="offset-1")
		self.assertEqual((offset["ledger_effect"], offset["cash_amount"]), ("25.00", "0.00"))
		self.assertEqual(self.ar(), Decimal("875.00"))
		_import, bank, _file = self.statement("Bank", [["bank1", "acct1:txn1", TODAY, "THB", "Credit", "875"]])
		self.post(rows["pay"], bank["bank1"], "875", key="payout-1")
		self.assertEqual(self.ar(), Decimal(0))

	def test_refund_reopens_ar_only_up_to_previously_received_cash(self):
		ota, bank = self.evidence()
		self.post(ota, bank)
		_import, ota, _file = self.statement("Agoda", [["refund", "batch2", self.claim["source_ref"], TODAY, "THB", "Refund", "-900"]])
		_import, bank, _file = self.statement("Bank", [["refund", "acct1:txn2", TODAY, "THB", "Debit", "900"]])
		refund = self.post(ota["refund"], bank["refund"], "100", kind="Refund", key="refund-1")
		self.assertEqual((refund["ledger_effect"], refund["cash_amount"]), ("-100.00", "-100.00"))
		self.assertEqual(self.ar(), Decimal("100.00"))
		with self.assertRaisesRegex(frappe.ValidationError, "previously received"):
			self.post(ota["refund"], bank["refund"], "751", kind="Refund", key="refund-2")

	def test_content_replay_and_changed_bank_row_id_do_not_import_twice(self):
		result, _rows, source = self.statement("Bank", [["bank1", "acct1:txn1", TODAY, "THB", "Credit", "850"]], approve=False)
		again = recon.import_statement(PROP_A, "Bank", source.name, "travigo-bank-v1", f"import-{self.counter}")
		self.assertEqual((again["name"], again["duplicate"]), (result["name"], True))
		with self.assertRaisesRegex(frappe.ValidationError, "content was already imported"):
			recon.import_statement(PROP_A, "Bank", source.name, "travigo-bank-v1", "new-key-same-content")
		other = self.private_file("Bank", [["renamed-row-id", "acct1:txn1", TODAY, "THB", "Credit", "850"]])
		with self.assertRaisesRegex(frappe.ValidationError, "source reference.*already imported"):
			recon.import_statement(PROP_A, "Bank", other.name, "travigo-bank-v1", "changed-bank-row-id")
		self.assertEqual(frappe.db.count(recon.ROW, {"property": PROP_A}), 1)

	def test_upload_retry_before_and_after_import_reuses_one_private_file(self):
		from werkzeug.test import EnvironBuilder
		content = (",".join(HEADERS["Bank"]) + "\nbank-upload,acct1:upload-retry,2031-03-12,THB,Credit,850\n").encode()
		def upload():
			request = EnvironBuilder(method="POST", data={"file": (io.BytesIO(content), "source.csv")}).get_request()
			before = getattr(frappe.local, "request", None)
			frappe.local.request = request
			try:
				return recon.upload_statement(PROP_A)
			finally:
				frappe.local.request = before
		first = upload()
		source = frappe.get_doc("File", first["file"])
		self.private_paths.add(Path(source.get_full_path()))
		again = upload()
		self.assertEqual(again["file"], first["file"])
		self.assertEqual(frappe.db.count("File", {"file_url": source.file_url}), 1)
		recon.import_statement(PROP_A, "Bank", source.name, "travigo-bank-v1", "upload-then-import")
		bound = upload()
		self.assertEqual(bound["file"], first["file"])
		self.assertEqual(frappe.db.count("File", {"file_url": source.file_url}), 1)

	def test_review_decision_is_immutable_and_tracks_business_date(self):
		result, _rows, _file = self.statement("Bank", [["bank1", "acct1:txn1", TODAY, "THB", "Credit", "850"]], approve=False)
		review = recon.review_import(PROP_A, result["name"], 0, "Synthetic rejected source does not reconcile.")
		self.assertEqual((review["status"], str(review["reviewed_business_date"])), ("Rejected", TODAY))
		with self.assertRaisesRegex(frappe.ValidationError, "already reviewed"):
			recon.review_import(PROP_A, result["name"], 1, "Cannot change an earlier review.")

	def test_failed_allocation_insert_rolls_back_established_ledger_post(self):
		ota, bank = self.evidence()
		before = frappe.db.count("Folio Ledger Entry", {"folio": self.claim["folio"]})
		with patch.object(recon, "_insert", side_effect=RuntimeError("Synthetic source insert failure")):
			with self.assertRaisesRegex(RuntimeError, "Synthetic source insert failure"):
				self.post(ota, bank)
		self.assertEqual(frappe.db.count("Folio Ledger Entry", {"folio": self.claim["folio"]}), before)
		self.assertEqual(self.ar(), Decimal("850.00"))

	def test_import_rejects_property_attachment_and_nonowner_upload(self):
		source = self.private_file("Bank", [["bank1", "acct1:txn1", TODAY, "THB", "Credit", "850"]])
		source.attached_to_doctype, source.attached_to_name = "Property", PROP_A
		source.save(ignore_permissions=True)
		with self.assertRaisesRegex(frappe.PermissionError, "attached elsewhere"):
			recon.import_statement(PROP_A, "Bank", source.name, "travigo-bank-v1", "attached-property")
		source.attached_to_doctype, source.attached_to_name = None, None
		source.save(ignore_permissions=True)
		ensure_user(FINANCE, ["Finance"])
		frappe.set_user(FINANCE)  # nosemgrep: frappe-setuser -- isolated fixture caller
		with self.assertRaises(frappe.PermissionError):
			recon.import_statement(PROP_A, "Bank", source.name, "travigo-bank-v1", "nonowner-upload")

	def test_source_file_cannot_be_made_public_deleted_or_reparented(self):
		_result, _rows, source = self.statement("Bank", [["bank1", "acct1:txn1", TODAY, "THB", "Credit", "850"]])
		path = Path(source.get_full_path())
		original = path.read_bytes()
		public = Path(frappe.get_site_path("public", "files", path.name))
		self.assertFalse(public.exists())
		for field, value in (("is_private", 0), ("attached_to_name", PROP_A), ("owner", FINANCE)):
			doc = frappe.get_doc("File", source.name)
			setattr(doc, field, value)
			with self.subTest(field=field), self.assertRaises(frappe.PermissionError):
				doc.save(ignore_permissions=True)
			self.assertEqual(path.read_bytes(), original)
			self.assertFalse(public.exists())
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("File", source.name, ignore_permissions=True)
		self.assertEqual(path.read_bytes(), original)
		self.assertFalse(public.exists())
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc({"doctype": "File", "file_name": "alias.csv", "file_url": source.file_url.replace("/private/", "/%70rivate/"),
			                "is_private": 1, "attached_to_doctype": "Property", "attached_to_name": PROP_A}).insert(ignore_permissions=True)
		self.assertEqual(path.read_bytes(), original)

	def test_unattached_file_alias_is_a_preimport_review_gate(self):
		source = self.private_file("Bank", [["bank1", "acct1:txn1", TODAY, "THB", "Credit", "850"]])
		frappe.get_doc({"doctype": "File", "file_name": "preexisting-alias.csv", "file_url": source.file_url,
		                "is_private": 1, "attached_to_doctype": "Property", "attached_to_name": PROP_A}).insert(ignore_permissions=True)
		with self.assertRaisesRegex(frappe.ValidationError, "another File alias"):
			recon.import_statement(PROP_A, "Bank", source.name, "travigo-bank-v1", "aliased-source")

	def dispatch(self, cmd: str, method: str, payload: dict):
		from frappe.handler import execute_cmd
		from werkzeug.test import EnvironBuilder
		before = getattr(frappe.local, "request", None), frappe.local.form_dict
		frappe.local.request = EnvironBuilder(method=method, path=f"/api/method/{cmd}").get_request()
		frappe.local.form_dict = frappe._dict(payload)
		try:
			return execute_cmd(cmd)
		finally:
			frappe.local.request, frappe.local.form_dict = before

	def test_normal_handler_post_enforces_method_and_financial_role(self):
		ota, bank = self.evidence()
		payload = {"property": PROP_A, "claim": self.claim["name"], "bank_row": bank,
		           "statement_rows": json.dumps([{"row": ota, "amount": "850.00"}]),
		           "amount": "850.00", "kind": "Payout", "note": "Synthetic handler source review.", "idempotency_key": "handler-post"}
		cmd = "kamra.ota_finance_reconciliation.allocate"
		with self.assertRaises(frappe.PermissionError):
			self.dispatch(cmd, "GET", payload)
		ensure_user(DESK, ["Front Desk"])
		frappe.set_user(DESK)  # nosemgrep: frappe-setuser -- isolated fixture caller
		with self.assertRaises(frappe.PermissionError):
			self.dispatch(cmd, "POST", payload)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated fixture caller
		posted = self.dispatch(cmd, "POST", payload)
		self.assertEqual((posted["status"], posted["cash_amount"]), ("Posted", "850.00"))
		self.assertEqual(self.ar(), Decimal(0))

	def test_cross_property_evidence_and_direct_source_edits_are_denied(self):
		ota, bank = self.evidence()
		with self.assertRaises(frappe.PermissionError):
			recon.allocate(PROP_B, self.claim["name"], bank, [{"row": ota, "amount": "850"}], "850", note="Wrong tenant.", idempotency_key="wrong-property")
		posted = self.post(ota, bank)
		for doctype, name, field, value in ((recon.ROW, ota, "signed_amount", "851.00"),
		                                    (recon.ALLOCATION, posted["name"], "amount", "1.00")):
			doc = frappe.get_doc(doctype, name)
			setattr(doc, field, value)
			with self.assertRaises(frappe.PermissionError):
				doc.save(ignore_permissions=True)
			with self.assertRaises(frappe.PermissionError):
				frappe.delete_doc(doctype, name, ignore_permissions=True)


	# The following native privacy cases use only this class's rollback-only
	# synthetic hotels, users and generated CSV paths on a fresh CI test site.
	def _privacy_user(self, email, property):
		ensure_user(email, ["Finance"])
		self.addCleanup(lambda: frappe.clear_cache(user=email))
		filters = {"user": email, "allow": "Property", "for_value": property}
		grant = frappe.db.get_value("User Permission", filters, "name")
		if not grant:
			grant = frappe.get_doc({"doctype": "User Permission", **filters,
				"apply_to_all_doctypes": 1}).insert(ignore_permissions=True).name
		frappe.clear_cache(user=email)
		return grant

	def _privacy_share(self, file, user):
		"""Use the real DocShare insert/controller/event path; never send mail."""
		return frappe.get_doc({"doctype": "DocShare", "share_doctype": "File",
			"share_name": file.name, "user": user, "everyone": 0, "read": 1,
			"write": 0, "share": 0, "notify_by_email": 0}).insert(ignore_permissions=True)

	def _privacy_snapshot(self, source):
		import hashlib
		source.reload()
		return {
			"source": tuple(source.get(field) for field in (
				"owner", "is_private", "attached_to_doctype", "attached_to_name", "file_url", "content_hash")),
			"shares": [tuple(row.get(field) for field in (
				"name", "share_doctype", "share_name", "user", "everyone", "read", "write", "share"))
				for row in frappe.get_all("DocShare", filters={"share_doctype": "File"},
					fields=["name", "share_doctype", "share_name", "user", "everyone", "read", "write", "share"],
					order_by="name")],
			"files": frappe.db.count("File"),
			"imports": frappe.db.count(recon.IMPORT, {"property": PROP_A}),
			"rows": frappe.db.count(recon.ROW, {"property": PROP_A}),
			"allocations": frappe.db.count(recon.ALLOCATION, {"property": PROP_A}),
			"ar": self.ar(),
			"bytes": sorted((str(path), hashlib.sha256(path.read_bytes()).hexdigest())
				for path in self.private_paths if path.exists()),
		}

	def _privacy_source(self, label):
		created = self.private_file("Bank", [[label, "acct1:" + label, TODAY, "THB", "Credit", "850"]])
		# The uploader's rollback callback owns created's original safe URL.
		# Mutate only a fresh metadata document in these privacy fixtures.
		return frappe.get_doc("File", created.name)

	def _privacy_legacy_alias(self, source, mode, *, shared_with=None):
		"""Seed a legacy unsafe shape through native File.save, not raw SQL.

		Only this setup temporarily disables the custom File mutation guard.
		The native File controller still runs. Every DocShare action under test
		runs after the real guard is restored.
		"""
		alias = self._privacy_source("legacy-alias-" + str(self.counter))
		share = self._privacy_share(alias, shared_with) if shared_with else None
		with patch.object(recon, "protect_statement_file", return_value=None):
			alias = frappe.get_doc("File", alias.name)
			if mode == "url":
				alias.file_url = source.file_url
			elif mode == "hash":
				alias.content_hash = source.content_hash
			else:
				raise AssertionError("Unsupported synthetic legacy alias mode")
			alias.save(ignore_permissions=True)
		alias.reload()
		return alias, share

	def test_preshared_private_import_refuses_without_owner_share_money_or_file_changes(self):
		uploader = "ut-ota-privacy-uploader@example.com"
		reader = "ut-ota-privacy-reader@example.com"
		self._privacy_user(uploader, PROP_A)
		self._privacy_user(reader, PROP_B)
		frappe.set_user(uploader)  # nosemgrep: frappe-setuser -- isolated synthetic fixture caller
		source = self._privacy_source("preshared-source")
		self.assertEqual(source.owner, uploader)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated fixture setup
		share = self._privacy_share(source, reader)
		before = self._privacy_snapshot(source)
		frappe.set_user(uploader)  # nosemgrep: frappe-setuser -- isolated synthetic fixture caller
		with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
			recon.import_statement(PROP_A, "Bank", source.name, "travigo-bank-v1", "privacy-preshared")
		self.assertEqual(self._privacy_snapshot(source), before)
		self.assertTrue(frappe.db.exists("DocShare", share.name))
		self.assertEqual(source.owner, uploader)
		self.assertFalse(source.attached_to_doctype)

	def test_preimport_url_and_content_hash_aliases_are_review_gates_without_mutations(self):
		for mode in ("url", "hash"):
			with self.subTest(mode=mode):
				source = self._privacy_source("preimport-alias-" + mode)
				alias, _share = self._privacy_legacy_alias(source, mode)
				if mode == "url":
					self.assertEqual(alias.file_url, source.file_url)
				else:
					self.assertNotEqual(alias.file_url, source.file_url)
					self.assertEqual(alias.content_hash, source.content_hash)
				before = self._privacy_snapshot(source)
				with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
					recon.import_statement(PROP_A, "Bank", source.name, "travigo-bank-v1",
						"privacy-preimport-alias-" + mode)
				self.assertEqual(self._privacy_snapshot(source), before)
				self.assertFalse(source.attached_to_doctype)

	def test_bound_statement_docshare_insert_is_blocked_but_ordinary_file_share_works(self):
		reader = "ut-ota-privacy-reader@example.com"
		self._privacy_user(reader, PROP_B)
		_result, _rows, source = self.statement("Bank",
			[["bound-source", "acct1:bound-source", TODAY, "THB", "Credit", "850"]], approve=False)
		before = self._privacy_snapshot(source)
		with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
			self._privacy_share(source, reader)
		self.assertEqual(self._privacy_snapshot(source), before)
		ordinary = self._privacy_source("ordinary-share")
		share = self._privacy_share(ordinary, reader)
		self.assertEqual((share.share_doctype, share.share_name, share.user), ("File", ordinary.name, reader))
		from frappe.core.doctype.file.file import has_permission as native_file_permission
		self.assertTrue(native_file_permission(ordinary, "read", user=reader))
		frappe.set_user(reader)  # nosemgrep: frappe-setuser -- isolated synthetic fixture caller
		self.assertTrue(frappe.get_doc("File", ordinary.name).is_downloadable())

	def test_native_docshare_insert_rejects_bound_url_and_hash_aliases(self):
		reader = "ut-ota-privacy-reader@example.com"
		self._privacy_user(reader, PROP_B)
		_result, _rows, source = self.statement("Bank",
			[["protected-alias-source", "acct1:protected-alias-source", TODAY, "THB", "Credit", "850"]], approve=False)
		for mode in ("url", "hash"):
			with self.subTest(mode=mode):
				alias, _share = self._privacy_legacy_alias(source, mode)
				before = self._privacy_snapshot(source)
				with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
					self._privacy_share(alias, reader)
				self.assertEqual(self._privacy_snapshot(source), before)

	def test_native_docshare_update_checks_new_and_previous_protected_file_targets(self):
		reader = "ut-ota-privacy-reader@example.com"
		self._privacy_user(reader, PROP_B)
		_result, _rows, source = self.statement("Bank",
			[["share-update-source", "acct1:share-update-source", TODAY, "THB", "Credit", "850"]], approve=False)
		ordinary = self._privacy_source("share-update-ordinary")
		ordinary_share = self._privacy_share(ordinary, reader)
		before = self._privacy_snapshot(source)
		move = frappe.get_doc("DocShare", ordinary_share.name)
		move.share_name = source.name
		with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
			move.save(ignore_permissions=True)
		self.assertEqual(self._privacy_snapshot(source), before)
		self.assertEqual(frappe.db.get_value("DocShare", ordinary_share.name, "share_name"), ordinary.name)
		# The share existed while the File was ordinary. Seed only the legacy
		# File alias, then exercise the real current/old DocShare guards.
		alias, legacy_share = self._privacy_legacy_alias(source, "url", shared_with=reader)
		for changes in ({"share_name": ordinary.name}, {"write": 1}):
			with self.subTest(changes=changes):
				before = self._privacy_snapshot(source)
				share = frappe.get_doc("DocShare", legacy_share.name)
				share.update(changes)
				with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
					share.save(ignore_permissions=True)
				self.assertEqual(self._privacy_snapshot(source), before)
				self.assertEqual(frappe.db.get_value("DocShare", legacy_share.name, "share_name"), alias.name)

	def test_native_private_file_permission_denies_revoked_uploader_and_other_property(self):
		from frappe.core.doctype.file.file import has_permission as native_file_permission
		uploader = "ut-ota-privacy-uploader@example.com"
		reader = "ut-ota-privacy-reader@example.com"
		grant = self._privacy_user(uploader, PROP_A)
		self._privacy_user(uploader, PROP_B)
		self._privacy_user(reader, PROP_B)
		# Keep an explicit B grant after revoking A. This exercises the
		# existing scoped policy without changing any site flag. Legacy
		# no-grants behavior is a separate deployment policy, not this test.
		frappe.set_user(uploader)  # nosemgrep: frappe-setuser -- isolated synthetic fixture caller
		source = self._privacy_source("revoked-uploader-source")
		result = recon.import_statement(PROP_A, "Bank", source.name, "travigo-bank-v1", "privacy-revoked-uploader")
		self.assertEqual(result["imported_by"], uploader)
		source.reload()
		self.assertEqual(source.owner, "Administrator")
		self.assertTrue(native_file_permission(source, "read", user=uploader))
		self.assertTrue(source.is_downloadable())
		before = self._privacy_snapshot(source)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated fixture revocation
		frappe.delete_doc("User Permission", grant, ignore_permissions=True)
		frappe.clear_cache(user=uploader)
		frappe.set_user(uploader)  # nosemgrep: frappe-setuser -- isolated synthetic fixture caller
		source = frappe.get_doc("File", source.name)
		self.assertFalse(native_file_permission(source, "read", user=uploader))
		self.assertFalse(source.is_downloadable())
		frappe.set_user(reader)  # nosemgrep: frappe-setuser -- isolated cross-property fixture caller
		self.assertFalse(native_file_permission(source, "read", user=reader))
		self.assertFalse(frappe.get_doc("File", source.name).is_downloadable())
		self.assertEqual(self._privacy_snapshot(source), before)

	def test_native_canonical_alias_import_refuses_without_metadata_or_byte_changes(self):
		# Both files are ordinary, unbound fixture uploads during setup.
		source = self._privacy_source("canonical-source")
		alias = self._privacy_source("canonical-alias")
		alias.file_url = source.file_url.replace("/files/", "/files/./")
		alias.save(ignore_permissions=True)
		self.assertNotEqual(alias.content_hash, source.content_hash)
		before = self._privacy_snapshot(source)
		with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
			recon.import_statement(PROP_A, "Bank", source.name, "travigo-bank-v1", "privacy-canonical")
		self.assertEqual(self._privacy_snapshot(source), before)

	def test_native_protected_file_privacy_callback_is_not_reached(self):
		from frappe.core.doctype.file.file import File
		_result, _rows, source = self.statement("Bank",
			[["transition-source", "acct1:transition-source", TODAY, "THB", "Credit", "850"]], approve=False)
		ordinary = self._privacy_source("ordinary-transition")
		basename = source.file_url.rsplit("/", 1)[-1]
		before = self._privacy_snapshot(source)
		ordinary.file_url = "/private/files/fixture-subdir/" + basename
		ordinary.is_private = 0
		# SAFE ordering proof: the native callback is an assertion sentinel.
		# No protected bytes are ever moved, even if the guard regresses.
		with patch.object(File, "handle_is_private_changed",
			side_effect=AssertionError("native privacy callback reached")) as callback:
			with self.assertRaises(frappe.PermissionError):
				ordinary.save(ignore_permissions=True)
			callback.assert_not_called()
		self.assertEqual(self._privacy_snapshot(source), before)
		ordinary.reload()
		self.assertEqual(ordinary.is_private, 1)
		self.assertNotEqual(ordinary.file_url, "/private/files/fixture-subdir/" + basename)

	def test_native_protected_thumbnail_delete_callback_is_not_reached(self):
		from frappe.core.doctype.file.file import File
		_result, _rows, source = self.statement("Bank",
			[["thumbnail-source", "acct1:thumbnail-source", TODAY, "THB", "Credit", "850"]], approve=False)
		ordinary = self._privacy_source("ordinary-thumbnail")
		before = self._privacy_snapshot(source)
		ordinary.thumbnail_url = source.file_url
		with self.assertRaises(frappe.PermissionError):
			ordinary.save(ignore_permissions=True)
		self.assertEqual(self._privacy_snapshot(source), before)
		# Seed only legacy reference metadata on this rollback-only fixture.
		# No privacy transition runs and no bytes are moved or removed.
		ordinary = frappe.get_doc("File", ordinary.name)
		ordinary.thumbnail_url = source.file_url
		with patch.object(recon, "protect_statement_file", return_value=None):
			ordinary.save(ignore_permissions=True)
		before = self._privacy_snapshot(source)
		with patch.object(File, "_delete_file_on_disk",
			side_effect=AssertionError("native deletion callback reached")) as callback:
			with self.assertRaises(frappe.PermissionError):
				ordinary.delete(ignore_permissions=True)
			callback.assert_not_called()
		self.assertEqual(self._privacy_snapshot(source), before)
		self.assertTrue(frappe.db.exists("File", ordinary.name))

	def test_native_statement_byte_writer_callbacks_are_never_reached(self):
		from frappe.core.doctype.file.file import File
		_result, _rows, source = self.statement("Bank",
			[["writer-source", "acct1:writer-source", TODAY, "THB", "Credit", "850"]], approve=False)
		source.reload()
		before = self._privacy_snapshot(source)
		with recon.managed_write():
			for method, kwargs in (("save_file", {"content": b"fixture", "overwrite": True}), ("write_file", {})):
				with self.subTest(method=method), patch.object(File, method,
					side_effect=AssertionError("native byte writer reached")) as callback:
					with self.assertRaises(frappe.PermissionError):
						getattr(source, method)(**kwargs)
					callback.assert_not_called()
		self.assertEqual(self._privacy_snapshot(source), before)
		ordinary = self._privacy_source("ordinary-final-target")
		original_url = ordinary.file_url
		ordinary.file_name = source.file_name
		before = self._privacy_snapshot(source)
		# The actual native save path may resolve a final target URL, but
		# its filesystem writer is a SAFE assertion sentinel throughout.
		with patch.object(File, "write_file",
			side_effect=AssertionError("native final-target writer reached")) as callback:
			with self.assertRaises(frappe.PermissionError):
				ordinary.save_file(content=b"synthetic replacement", overwrite=True)
			callback.assert_not_called()
		self.assertEqual(self._privacy_snapshot(source), before)
		ordinary.reload()
		self.assertEqual(ordinary.file_url, original_url)

	def test_native_local_url_aliases_are_metadata_only_privacy_gates(self):
		from frappe.core.doctype.file.file import File
		reader = "ut-ota-privacy-reader@example.com"
		self._privacy_user(reader, PROP_B)
		def local_url(source, mode):
			if mode == "basename":
				return ""
			return (recon.get_url() + source.file_url if mode == "same_site" else
				"/files/../../private/files/" + source.file_url.rsplit("/", 1)[-1])
		for mode in ("same_site", "public_relative", "basename"):
			with self.subTest(mode=mode):
				# Only ordinary unbound fixture metadata changes during setup.
				source = self._privacy_source("local-source-" + mode)
				alias = self._privacy_source("local-alias-" + mode)
				alias.file_url = local_url(source, mode)
				if mode == "basename":
					alias.file_name = source.file_url.rsplit("/", 1)[-1]
				alias.save(ignore_permissions=True)
				self.assertNotEqual(alias.content_hash, source.content_hash)
				# Compare resolution only; never read the source through alias.
				self.assertEqual(Path(alias.get_full_path()).resolve(), Path(source.get_full_path()).resolve())
				self._privacy_share(alias, reader)
				before = self._privacy_snapshot(source)
				# The admission decision must precede every byte read. Even a
				# regression cannot open a source through this fixture alias.
				with patch.object(File, "get_content", side_effect=AssertionError("admission content callback reached")) as callback:
					with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
						recon.import_statement(PROP_A, "Bank", source.name, "travigo-bank-v1", "native-local-" + mode)
					callback.assert_not_called()
				self.assertEqual(self._privacy_snapshot(source), before)
		_result, _rows, bound = self.statement("Bank",
			[["local-bound", "acct1:local-bound", TODAY, "THB", "Credit", "850"]], approve=False)
		for mode in ("same_site", "public_relative", "basename"):
			with self.subTest(bound_mode=mode):
				alias = self._privacy_source("bound-local-" + mode)
				alias.file_url = local_url(bound, mode)
				if mode == "basename":
					alias.file_name = bound.file_url.rsplit("/", 1)[-1]
				before = self._privacy_snapshot(bound)
				with patch.object(File, "validate", side_effect=AssertionError("native validation callback reached")) as callback:
					with self.assertRaises(frappe.PermissionError):
						alias.save(ignore_permissions=True)
					callback.assert_not_called()
				self.assertEqual(self._privacy_snapshot(bound), before)
				# A rejected save advances the in-memory modified timestamp.
				# Re-fetch before seeding only this synthetic legacy metadata.
				# The upload callback retains its separate, original safe URL.
				alias = frappe.get_doc("File", alias.name)
				alias.file_url = local_url(bound, mode)
				if mode == "basename":
					alias.file_name = bound.file_url.rsplit("/", 1)[-1]
				with patch.object(recon, "protect_statement_file", return_value=None):
					alias.save(ignore_permissions=True)
				before = self._privacy_snapshot(bound)
				with self.assertRaises(frappe.PermissionError):
					self._privacy_share(alias, reader)
				self.assertEqual(self._privacy_snapshot(bound), before)
				if mode == "basename":
					caller = frappe.session.user
					frappe.set_user(reader)  # nosemgrep: frappe-setuser -- synthetic Finance-only fixture actor
					try:
						self.assertTrue(frappe.has_permission("File", "create"))
						with patch.object(File, "before_insert", side_effect=AssertionError("native insertion callback reached")) as callback:
							with self.assertRaises(frappe.PermissionError):
								frappe.get_doc({"doctype": "File", "file_name": bound.file_url.rsplit("/", 1)[-1],
									"file_url": "", "is_private": 1}).insert()
							callback.assert_not_called()
					finally:
						frappe.set_user(caller)  # nosemgrep: frappe-setuser -- restore isolated fixture caller
					self.assertEqual(self._privacy_snapshot(bound), before)
