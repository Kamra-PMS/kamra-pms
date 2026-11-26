"""Offline reconciliation contracts through real whitelisted service functions.

The in-memory dependency double does not prove Frappe migrations, MariaDB
locking/isolation, HTTP/CSRF, or filesystem byte protection. Installed-site
counterparts live in test_ota_finance_reconciliation. No live records, files,
payments, bank/OTA requests, or accounting transmissions are used here.
"""
from __future__ import annotations

import copy
import hashlib
import importlib
import io
import json
import re
import sys
import types
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from kamra.tests.test_hotel_finance_entrypoints import (
    FakeDB, OfflineEnvironment, PermissionError, Row, ValidationError,
)

IMPORT = "OTA Statement Import"
SOURCE = "OTA Statement Row"
ALLOCATION = "OTA Finance Allocation"
CLAIM = "OTA Finance Claim"
TODAY = "2031-03-12"


class MemoryDoc(Row):
    def __init__(self, env, values, *, new=False):
        super().__init__(values)
        object.__setattr__(self, "_env", env)
        object.__setattr__(self, "_before", None if new else copy.deepcopy(dict(values)))
        self.flags = self.get("flags") or Row()
        self._new = new

    def __deepcopy__(self, memo):
        result = MemoryDoc(self._env, copy.deepcopy(dict(self), memo), new=self.is_new())
        object.__setattr__(result, "_before", copy.deepcopy(self._before, memo))
        return result

    @property
    def meta(self):
        return self._env.meta(self.doctype)

    def get_doc_before_save(self):
        return Row(copy.deepcopy(self._before)) if self._before is not None else None

    def check_permission(self, ptype):
        if not self._env.frappe.has_permission(self.doctype, ptype, doc=self):
            raise PermissionError("Synthetic document access denied")

    def get_content(self):
        return self.get("_content", b"")

    def validate(self):
        controllers = {
            IMPORT: ("ota_statement_import", "OTAStatementImport"),
            SOURCE: ("ota_statement_row", "OTAStatementRow"),
            ALLOCATION: ("ota_finance_allocation", "OTAFinanceAllocation"),
        }
        if self.doctype in controllers:
            slug, classname = controllers[self.doctype]
            module = importlib.import_module(f"kamra.kamra.doctype.{slug}.{slug}")
            getattr(module, classname).validate(self)
        elif self.doctype == "File":
            self._env.service.protect_statement_file(self, "validate")
        elif self.doctype == "DocShare":
            self._env.service.protect_statement_share(self, "validate")

    def insert(self, **kwargs):
        self.validate()
        if self._env.fail_insert == self.doctype:
            raise ValidationError("Synthetic allocation insert failure")
        if not self.name:
            self.name = f"MEM-{len(self._env.docs) + 1}"
        key = (self.doctype, self.name)
        if key in self._env.docs:
            raise ValidationError("Synthetic duplicate name")
        self._new = False
        self._env.docs[key] = self
        self._env.db.writes.append(("insert", self.doctype, self.name))
        object.__setattr__(self, "_before", copy.deepcopy(dict(self)))
        return self

    def save(self, **kwargs):
        self.validate()
        if self.doctype == "File" and self._before and self.owner != self._before.get("owner"):
            raise ValidationError("File Created By is set-only-once through ORM save")
        self._env.docs[(self.doctype, self.name)] = self
        self._env.db.writes.append(("save", self.doctype, self.name))
        object.__setattr__(self, "_before", copy.deepcopy(dict(self)))
        return self


class ReconDB(FakeDB):
    def __init__(self, env):
        super().__init__(env)
        self.savepoints = {}
        self.queries = []

    def sql(self, query, params=None, **kwargs):
        self.queries.append((query, params))
        match = re.search(r"SELECT currency FROM `tab([^`]+)`", query)
        if match:
            prop = params[0] if isinstance(params, tuple) else params
            return [Row(currency=row.currency) for row in self.env.select(match.group(1), {"property": prop})]
        if "FROM `tabOTA Finance Allocation`" in query:
            return [Row(copy.deepcopy(dict(row))) for row in self.env.select(ALLOCATION, {"property": params, "status": "Posted"})]
        if "FROM `tabFolio Ledger Entry`" in query:
            prop, folio = params
            return [Row(debit=row.debit, credit=row.credit) for row in self.env.select("Folio Ledger Entry", {"property": prop, "folio": folio, "ledger": "AR"})]
        if "FROM `tabFile`" in query:
            if "WHERE name!=%s" in query:
                own_name, native_hash = params
                assert "FOR UPDATE NOWAIT" in query
                return [Row(name=row.name, file_url=row.file_url, content_hash=row.content_hash,
                            file_name=row.file_name, thumbnail_url=row.thumbnail_url, is_private=row.is_private)
                        for row in self.env.select("File") if row.name != own_name and
                        (any(row.get(field) for field in ("file_url", "thumbnail_url", "file_name")) or
                         (native_hash is not None and row.content_hash == native_hash))]
            if "content_hash=%s" in query:
                owner, native_hash = params
                rows = self.env.select("File", {"owner": owner, "is_private": 1, "content_hash": native_hash})
                return [Row(name=row.name) for row in rows if not row.attached_to_doctype and not row.attached_to_name][:1]
            url, own_name = params
            return [Row(name=row.name) for row in self.env.select("File", {"file_url": url}) if row.name != own_name]
        raise AssertionError(f"Unexpected SQL in reconciliation contract double: {query}")

    def get_values(self, doctype, filters=None, fieldname="name", as_dict=False, **kwargs):
        fields = fieldname if isinstance(fieldname, (tuple, list)) else [fieldname]
        rows = self.env.select(doctype, filters)
        return [Row({field: row.get(field) for field in fields}) if as_dict else
                tuple(row.get(field) for field in fields) for row in rows]

    def savepoint(self, name):
        self.savepoints[name] = (copy.deepcopy(self.env.docs), len(self.writes))

    def rollback(self, save_point=None, **kwargs):
        docs, count = self.savepoints[save_point]
        self.env.docs = copy.deepcopy(docs)
        del self.writes[count:]


class ReconEnvironment(OfflineEnvironment):
    def __init__(self):
        super().__init__()
        self.db = ReconDB(self)
        self.frappe.db = self.db
        self.frappe._dict = Row
        self.utils.get_url = lambda: "https://synthetic.test"
        self.frappe.QueryTimeoutError = type("QueryTimeoutError", (Exception,), {})
        self.frappe.QueryDeadlockError = type("QueryDeadlockError", (Exception,), {})
        self.frappe.get_meta = self.meta
        self.frappe.request = None
        self.fail_insert = None
        self.service = None
        self.reads = []
        self.denied_perms = set()
        self.frappe.has_permission = lambda dt, ptype, **kwargs: self.permissions and (dt, ptype) not in self.denied_perms
        model = type(sys)("frappe.model.document")
        model.Document = Row
        self.modules["frappe.model.document"] = model
        # Enable File hooks and the central source-currency checks.
        for dt in (IMPORT, SOURCE, ALLOCATION, CLAIM):
            self.add("DocType", dt)

    def meta(self, doctype):
        slug = doctype.lower().replace(" ", "_")
        path = Path(__file__).parents[1] / "kamra" / "doctype" / slug / f"{slug}.json"
        if not path.exists():
            return Row(fields=[], permissions=[])
        data = json.loads(path.read_text())
        return Row(fields=[Row(field) for field in data["fields"]], permissions=[Row(perm) for perm in data["permissions"]])

    def add(self, doctype, name, **fields):
        doc = MemoryDoc(self, {"doctype": doctype, "name": name, **fields})
        self.docs[(doctype, name)] = doc
        return doc

    def get_doc(self, doctype, name=None, **kwargs):
        if isinstance(doctype, dict):
            return MemoryDoc(self, doctype, new=True)
        self.reads.append((doctype, name, bool(kwargs.get("for_update"))))
        return self.docs[(doctype, name)]

    def get_all(self, doctype, filters=None, fields=None, pluck=None, **kwargs):
        rows = self.select(doctype, filters)
        if pluck:
            return [row.get(pluck) for row in rows]
        return [Row(copy.deepcopy(dict(row))) if not fields or fields == ["*"] else Row({field: row.get(field) for field in fields}) for row in rows]


class OtaFinanceReconciliationEntrypointTest(unittest.TestCase):
    def setUp(self):
        self.env = ReconEnvironment()
        saved = dict(sys.modules)
        importlib.import_module("kamra")
        package_states = [(module, dict(vars(module))) for name, module in saved.items()
                          if name.startswith("kamra") and module is not None and "__path__" in vars(module)]
        def restore():
            sys.modules.clear()
            sys.modules.update(saved)
            for package, state in package_states:
                vars(package).clear()
                vars(package).update(state)
        self.addCleanup(restore)
        for name in list(sys.modules):
            if name in ("kamra.authz", "kamra.business_date", "kamra.ledger", "kamra.ota_finance", "kamra.ota_finance_money", "kamra.ota_finance_reconciliation") or any(
                name.startswith(f"kamra.kamra.doctype.{slug}") for slug in ("ota_statement_import", "ota_statement_row", "ota_finance_allocation")
            ):
                sys.modules.pop(name, None)
        sys.modules.update(self.env.modules)
        self.service = importlib.import_module("kamra.ota_finance_reconciliation")
        self.env.service = self.service
        self.claim()
        self.sequence = 0

    def claim(self, name="C-A", *, folio="F-A", booking="SYNTH-AGODA-A", expected="850.00", property="PROP-A"):
        self.env.add(CLAIM, name, property=property, folio=folio, reservation=f"RES-{name}", source_ref=booking,
                     collection_mode="Agoda Collect", currency="THB", expected_amount=expected,
                     gross_amount="1000.00", commission_amount="150.00", status="Open")
        self.env.add("Folio Ledger Entry", f"INITIAL-{name}", property=property, folio=folio, ledger="AR",
                     debit=expected, credit="0.00", source_doctype=CLAIM, source_name=name, business_date=TODAY)

    def file(self, content, **extra):
        self.sequence += 1
        name = f"FILE-{self.sequence}"
        defaults = {"owner": self.env.frappe.session.user, "is_private": 1, "file_url": f"/private/files/{name}.csv",
                    "file_name": f"{name}.csv", "file_size": len(content), "_content": content,
                    "attached_to_doctype": None, "attached_to_name": None}
        defaults.update(extra)
        return self.env.add("File", name, **defaults)

    def imported(self, kind, rows, *, approve=True, key=None, **file_fields):
        if kind == "Bank":
            header = "row_id,bank_ref,posting_date,currency,direction,amount\n"
            body = "".join(f"{row},{ref},{TODAY},THB,{direction},{value}\n" for row, ref, direction, value in rows)
        else:
            header = "row_id,batch_ref,booking_ref,posting_date,currency,kind,amount\n"
            body = "".join(f"{row},BATCH-SYNTH,{booking},{TODAY},THB,{entry},{value}\n" for row, booking, entry, value in rows)
        source = self.file((header + body).encode(), **file_fields)
        result = self.service.import_statement("PROP-A", kind, source.name,
                                              "travigo-bank-v1" if kind == "Bank" else "travigo-agoda-v1", key or source.name)
        if approve:
            self.service.review_import("PROP-A", result["name"], 1, "Synthetic evidence reviewed")
        mapping = {row.row_id: row.name for row in self.env.select(SOURCE, {"statement_import": result["name"]})}
        return result, mapping, source

    def payout_evidence(self, value="850.00", *, bank_value=None, statement_value=None, booking="SYNTH-AGODA-A", approve=True):
        _, bank, _ = self.imported("Bank", [("BANK-ROW", "BANK-REFERENCE", "Credit", bank_value or value)], approve=approve)
        _, ota, _ = self.imported("Agoda", [("OTA-PAYOUT", booking, "Payout", statement_value or value)], approve=approve)
        return bank["BANK-ROW"], ota["OTA-PAYOUT"]

    def allocate(self, bank, ota, value="850.00", *, claim="C-A", kind="Payout", key="ALLOC-A"):
        return self.service.allocate("PROP-A", claim, bank, [{"row": ota, "amount": str(abs(Decimal(value)))}],
                                     value, kind, "Synthetic allocation reviewed", key)

    def ar(self, folio="F-A"):
        return sum((Decimal(str(row.debit)) - Decimal(str(row.credit)) for row in self.env.select("Folio Ledger Entry", {"property": "PROP-A", "folio": folio, "ledger": "AR"})), Decimal(0))

    def test_native_renamed_upload_retries_before_and_after_import_reuse_one_private_file(self):
        content = b"row_id,bank_ref,posting_date,currency,direction,amount\nbank-upload,acct1:upload-retry,2031-03-12,THB,Credit,850\n"
        manager = types.ModuleType("frappe.utils.file_manager")
        # Native metadata is deliberately not our security SHA-256. A
        # synthetic collision also proves bytes are verified before reuse.
        manager.get_content_hash = lambda value: "native-file-metadata-key"
        writes = []
        def save_file(filename, body, doctype, name, is_private):
            writes.append((filename, is_private))
            # Match native behavior that may suffix/rename a requested name.
            return self.file(body, file_name="native-stored-name-with-hash.csv", content_hash=manager.get_content_hash(body),
                             attached_to_doctype="", attached_to_name="")
        manager.save_file = save_file
        sys.modules["frappe.utils.file_manager"] = manager
        def upload(body=content):
            self.env.frappe.request = Row(files={"file": Row(filename="source.csv", stream=io.BytesIO(body))})
            return self.service.upload_statement("PROP-A")
        first, retry = upload(), upload()
        self.assertEqual(first["file"], retry["file"])
        self.assertEqual(first["file_name"], "native-stored-name-with-hash.csv")
        self.assertEqual(len(writes), 1)
        self.assertEqual(len(self.env.select("File")), 1)
        with self.assertRaisesRegex(ValidationError, "does not match these bytes"):
            upload(content.replace(b"Credit,850", b"Credit,900"))
        self.assertEqual(len(writes), 1)
        self.service.import_statement("PROP-A", "Bank", first["file"], "travigo-bank-v1", "UPLOAD-IMPORT")
        bound = upload()
        self.assertEqual(bound["file"], first["file"])
        self.assertEqual(len(writes), 1)
        self.assertEqual(len(self.env.select("File")), 1)
        source = self.env.docs[("File", first["file"])]
        self.assertEqual((source.owner, source.is_private, source.attached_to_doctype), ("Administrator", 1, IMPORT))

    def test_import_and_review_preserve_private_evidence_without_posting_money(self):
        result, rows, source = self.imported("Bank", [("B-1", "BANK-1", "Credit", "850.00")])
        self.assertEqual(len(self.env.select("Folio Ledger Entry")), 1)
        self.assertEqual(self.env.select(ALLOCATION), [])
        self.assertEqual(self.env.select("Cashier Transaction"), [])
        self.assertEqual(source.owner, "Administrator")
        self.assertEqual((source.attached_to_doctype, source.attached_to_name), (IMPORT, result["name"]))
        self.assertEqual(result["content_hash"], hashlib.sha256(source.get_content()).hexdigest())
        self.assertEqual(self.service.list_statements("PROP-A")["rows"][0]["status"], "Unmatched")

    def test_exact_payout_posts_once_through_existing_ledger_and_replays(self):
        bank, ota = self.payout_evidence()
        result = self.allocate(bank, ota)
        self.assertEqual((result["ledger_effect"], result["cash_amount"], result["status"]), ("850.00", "850.00", "Posted"))
        self.assertEqual(self.ar(), 0)
        self.assertEqual(self.env.select("Cashier Transaction"), [])
        before = len(self.env.select("Folio Ledger Entry"))
        replay = self.allocate(bank, ota)
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(len(self.env.select("Folio Ledger Entry")), before)
        self.assertTrue(all(row["status"] == "Matched" for row in self.service.list_statements("PROP-A")["rows"]))
        self.assertTrue(any("FOR UPDATE" in sql and "tabOTA Finance Allocation" in sql for sql, _ in self.env.db.queries))
        self.assertTrue(all(current for dt, _, current in self.env.reads if dt in (CLAIM, IMPORT, SOURCE, ALLOCATION)))

    def test_partial_allocations_consume_exact_remaining_bank_and_statement_capacity(self):
        bank, ota = self.payout_evidence()
        self.allocate(bank, ota, "450.00", key="PART-1")
        states = self.service.list_statements("PROP-A")["rows"]
        self.assertTrue(all(row["status"] == "Partial" and row["remaining_amount"] == "400.00" for row in states))
        self.allocate(bank, ota, "400.00", key="PART-2")
        self.assertEqual(self.ar(), 0)
        with self.assertRaisesRegex(ValidationError, "outstanding"):
            self.allocate(bank, ota, "0.01", key="EXCESS")

    def test_one_bank_batch_can_match_two_booking_claims_without_double_receiving(self):
        self.claim("C-B", folio="F-B", booking="SYNTH-AGODA-B")
        _, bank, _ = self.imported("Bank", [("BANK-BATCH", "BANK-BATCH-REF", "Credit", "1700.00")])
        _, ota, _ = self.imported("Agoda", [("OTA-A", "SYNTH-AGODA-A", "Payout", "850.00"), ("OTA-B", "SYNTH-AGODA-B", "Payout", "850.00")])
        self.allocate(bank["BANK-BATCH"], ota["OTA-A"], key="BATCH-A")
        self.allocate(bank["BANK-BATCH"], ota["OTA-B"], claim="C-B", key="BATCH-B")
        self.assertEqual((self.ar(), self.ar("F-B")), (0, 0))
        bank_state = next(row for row in self.service.list_statements("PROP-A")["rows"] if row["kind"] == "Bank")
        self.assertEqual((bank_state["allocated_amount"], bank_state["remaining_amount"]), ("1700.00", "0.00"))
        self.assertEqual(sum(Decimal(row.cash_amount) for row in self.env.select(ALLOCATION)), Decimal("1700.00"))

    def test_insufficient_bank_or_statement_capacity_never_posts_partial_money(self):
        for side in ("bank", "statement"):
            with self.subTest(side=side):
                # Independent objects keep each scenario's source references unique.
                bank_ref, ota_ref = f"B-{side}", f"O-{side}"
                _, bank, _ = self.imported("Bank", [(bank_ref, bank_ref, "Credit", "400.00" if side == "bank" else "850.00")])
                _, ota, _ = self.imported("Agoda", [(ota_ref, "SYNTH-AGODA-A", "Payout", "400.00" if side == "statement" else "850.00")])
                before = len(self.env.select("Folio Ledger Entry"))
                with self.assertRaisesRegex(ValidationError, "insufficient"):
                    self.allocate(bank[bank_ref], ota[ota_ref], "450.00", key=side)
                self.assertEqual(len(self.env.select("Folio Ledger Entry")), before)
                self.assertEqual(self.env.select(ALLOCATION), [])

    def test_changed_allocation_retry_details_are_rejected(self):
        bank, ota = self.payout_evidence()
        self.allocate(bank, ota, "400.00")
        with self.assertRaisesRegex(ValidationError, "different details"):
            self.allocate(bank, ota, "450.00")
        self.assertEqual(self.ar(), Decimal("450.00"))

    def test_duplicate_bank_reference_cannot_hide_behind_a_new_file_or_row_id(self):
        self.imported("Bank", [("ORIGINAL", "BANK-STABLE-REF", "Credit", "850.00")])
        count = len(self.env.select(IMPORT))
        with self.assertRaisesRegex(ValidationError, "already imported"):
            self.imported("Bank", [("RENAMED", "BANK-STABLE-REF", "Credit", "900.00")])
        self.assertEqual(len(self.env.select(IMPORT)), count)
        self.assertEqual(len(self.env.select(SOURCE)), 1)

    def test_duplicate_import_retry_preserves_one_file_one_normalized_source(self):
        first, rows, source = self.imported("Bank", [("B-1", "BANK-1", "Credit", "850.00")], approve=False, key="IMPORT-RETRY")
        again = self.service.import_statement("PROP-A", "Bank", source.name, "travigo-bank-v1", "IMPORT-RETRY")
        self.assertTrue(again["duplicate"])
        self.assertEqual(first["name"], again["name"])
        self.assertEqual((len(self.env.select(IMPORT)), len(self.env.select(SOURCE))), (1, 1))
        # A successful response must bind its idempotency key. Duplicate
        # content under an unrelated key is an explicit review error.
        with self.assertRaisesRegex(ValidationError, "already imported"):
            self.service.import_statement("PROP-A", "Bank", source.name, "travigo-bank-v1", "UNACCEPTED-NEW-KEY")
        changed = self.file(b"row_id,bank_ref,posting_date,currency,direction,amount\nNEW,ANOTHER-BANK-REF,2031-03-12,THB,Credit,10.00\n")
        with self.assertRaisesRegex(ValidationError, "different details"):
            self.service.import_statement("PROP-A", "Bank", changed.name, "travigo-bank-v1", "IMPORT-RETRY")
        self.assertEqual((len(self.env.select(IMPORT)), len(self.env.select(SOURCE))), (1, 1))

    def test_unapproved_evidence_and_immutable_review_decision(self):
        bank, ota = self.payout_evidence(approve=False)
        with self.assertRaisesRegex(ValidationError, "approve"):
            self.allocate(bank, ota)
        imports = self.env.select(IMPORT)
        self.service.review_import("PROP-A", imports[0].name, 1, "Synthetic review")
        with self.assertRaisesRegex(ValidationError, "immutable"):
            self.service.review_import("PROP-A", imports[0].name, 0, "Try to rewrite review")
        self.assertEqual(self.env.select(ALLOCATION), [])

    def test_signed_adjustment_increases_or_decreases_receivable_without_cash(self):
        for value, expected in (("50.00", "900.00"), ("-50.00", "800.00")):
            with self.subTest(value=value):
                claim = "C-A" if value[0] != "-" else "C-NEG"
                booking = "SYNTH-AGODA-A" if claim == "C-A" else "SYNTH-AGODA-NEG"
                folio = "F-A" if claim == "C-A" else "F-NEG"
                if claim != "C-A":
                    self.claim(claim, folio=folio, booking=booking)
                row_id = f"ADJ-{claim}"
                _, rows, _ = self.imported("Agoda", [(row_id, booking, "Adjustment", value)])
                result = self.allocate(None, rows[row_id], value, claim=claim, kind="Adjustment", key=row_id)
                self.assertEqual(result["cash_amount"], "0.00")
                self.assertEqual(self.ar(folio), Decimal(expected))
                self.assertEqual(result["ledger_effect"], "-50.00" if value[0] != "-" else "50.00")

    def test_offset_reduces_ar_and_commission_rows_cannot_be_consumed_twice(self):
        _, rows, _ = self.imported("Agoda", [("OFFSET-1", "SYNTH-AGODA-A", "Offset", "50.00"), ("COMMISSION-1", "SYNTH-AGODA-A", "Commission", "-150.00")])
        result = self.allocate(None, rows["OFFSET-1"], "50.00", kind="Offset")
        self.assertEqual((result["ledger_effect"], result["cash_amount"], self.ar()), ("50.00", "0.00", Decimal("800.00")))
        with self.assertRaisesRegex(ValidationError, "kind exactly"):
            self.allocate(None, rows["COMMISSION-1"], "-150.00", kind="Offset", key="NO-DOUBLE-COMMISSION")

    def test_refund_reopens_only_previously_received_ar_and_is_cumulatively_bounded(self):
        bank, ota = self.payout_evidence()
        self.allocate(bank, ota)
        _, bank_rows, _ = self.imported("Bank", [("REFUND-BANK", "REFUND-BANK-REF", "Debit", "900.00")])
        _, ota_rows, _ = self.imported("Agoda", [("REFUND-OTA", "SYNTH-AGODA-A", "Refund", "-900.00")])
        result = self.allocate(bank_rows["REFUND-BANK"], ota_rows["REFUND-OTA"], "200.00", kind="Refund", key="REFUND-1")
        self.assertEqual((result["ledger_effect"], result["cash_amount"], self.ar()), ("-200.00", "-200.00", Decimal("200.00")))
        with self.assertRaisesRegex(ValidationError, "previously received"):
            self.allocate(bank_rows["REFUND-BANK"], ota_rows["REFUND-OTA"], "700.00", kind="Refund", key="REFUND-EXCESS")

    def test_ledger_authority_mismatch_blocks_allocation(self):
        bank, ota = self.payout_evidence()
        self.env.docs[("Folio Ledger Entry", "INITIAL-C-A")].debit = "849.00"
        with self.assertRaisesRegex(ValidationError, "established AR ledger"):
            self.allocate(bank, ota)
        self.assertEqual(self.env.select(ALLOCATION), [])

    def test_allocation_insert_failure_rolls_back_existing_ledger_posting(self):
        bank, ota = self.payout_evidence()
        before = len(self.env.select("Folio Ledger Entry"))
        self.env.fail_insert = ALLOCATION
        with self.assertRaisesRegex(ValidationError, "Synthetic allocation insert failure"):
            self.allocate(bank, ota)
        self.assertEqual((self.ar(), len(self.env.select("Folio Ledger Entry"))), (Decimal("850.00"), before))
        self.assertEqual(self.env.select(ALLOCATION), [])

    def test_private_upload_owner_scope_and_existing_file_aliases_fail_closed(self):
        content = b"row_id,bank_ref,posting_date,currency,direction,amount\nB,R,2031-03-12,THB,Credit,850.00\n"
        for invalid in ({"is_private": 0}, {"owner": "other@test.invalid"}, {"attached_to_doctype": "Property", "attached_to_name": "PROP-A"}, {"file_url": "/private/files/../statement.csv"}):
            with self.subTest(invalid=invalid):
                source = self.file(content, **invalid)
                with self.assertRaises((PermissionError, ValidationError)):
                    self.service.import_statement("PROP-A", "Bank", source.name, "travigo-bank-v1", source.name)
        source = self.file(content)
        self.env.add("File", "OLD-PROPERTY-ALIAS", owner="other@test.invalid", is_private=1,
                     file_url=source.file_url, attached_to_doctype="Property", attached_to_name="PROP-A")
        with self.assertRaisesRegex(ValidationError, "another File alias"):
            self.service.import_statement("PROP-A", "Bank", source.name, "travigo-bank-v1", "ALIAS-IMPORT")
        self.assertEqual(self.env.select(IMPORT), [])

    def test_original_file_reparent_or_new_encoded_alias_cannot_widen_access(self):
        result, _, source = self.imported("Bank", [("B-1", "BANK-1", "Credit", "850.00")])
        for method in ("on_trash", "before_rename"):
            with self.assertRaises(PermissionError):
                self.service.protect_statement_file(source, method)
        source.attached_to_doctype, source.attached_to_name = "Property", "PROP-A"
        with self.assertRaises(PermissionError):
            source.save()
        # Restore our synthetic object to its service-owned attachment.
        source.attached_to_doctype, source.attached_to_name = IMPORT, result["name"]
        alias = MemoryDoc(self.env, {"doctype": "File", "name": "ENCODED-ALIAS", "file_url": source.file_url.replace("/files/", "/files/%2e/"),
                                    "owner": "other@test.invalid", "is_private": 1, "attached_to_doctype": "Property", "attached_to_name": "PROP-A"}, new=True)
        with self.assertRaises(PermissionError):
            alias.insert()

    def test_private_statement_read_requires_statement_permissions_and_tenant_scope(self):
        self.imported("Bank", [("B-1", "BANK-1", "Credit", "850.00")])
        self.env.denied_perms.add((SOURCE, "read"))
        with self.assertRaises(PermissionError):
            self.service.list_statements("PROP-A")
        self.env.denied_perms.clear()
        self.env.allowed = {"PROP-B"}
        with self.assertRaises(PermissionError):
            self.service.list_statements("PROP-A")

    def privacy_source(self, label="private-source", **fields):
        content = ("row_id,bank_ref,posting_date,currency,direction,amount\n"
                   f"{label},ref:{label},{TODAY},THB,Credit,850.00\n").encode()
        return self.file(content, content_hash=hashlib.md5(content).hexdigest(), **fields)

    def privacy_snapshot(self):
        return copy.deepcopy(dict(self.env.docs)), copy.deepcopy(self.env.db.writes)

    def share(self, file, name="NEW-SHARE", **fields):
        values = {"doctype": "DocShare", "name": name, "share_doctype": "File",
                  "share_name": file.name, "user": "other-property@test.invalid", "read": 1}
        values.update(fields)
        return MemoryDoc(self.env, values, new=True)

    def test_preshared_source_refuses_before_owner_share_or_financial_mutations(self):
        source = self.privacy_source()
        share = self.share(source).insert()
        before = self.privacy_snapshot()
        with self.assertRaisesRegex(PermissionError, "already shared"):
            self.service.import_statement("PROP-A", "Bank", source.name, "travigo-bank-v1", "PRESHARED")
        self.assertEqual(self.privacy_snapshot(), before)
        self.assertEqual(source.owner, self.env.frappe.session.user)
        self.assertEqual(self.env.docs[("DocShare", share.name)].share_name, source.name)
        self.assertFalse(source.attached_to_doctype)

    def test_synthetic_old_import_path_retained_explicit_share_after_rebinding(self):
        # Reproduce the prior path only against the dependency double. No
        # installed-site/customer share is created, changed, or inferred here.
        source = self.privacy_source()
        share = self.share(source).insert()
        with patch.object(self.service, "_assert_source_unshared", return_value=None):
            result = self.service.import_statement("PROP-A", "Bank", source.name, "travigo-bank-v1", "LEGACY")
        self.assertEqual(source.owner, "Administrator")
        self.assertEqual(source.attached_to_name, result["name"])
        self.assertEqual(self.env.docs[("DocShare", share.name)].share_name, source.name)

    def test_preexisting_content_hash_alias_refuses_before_any_mutation(self):
        source = self.privacy_source()
        alias = self.privacy_source("different-bytes", owner="other@test.invalid", is_private=0)
        alias.content_hash = source.content_hash
        self.assertNotEqual(source.file_url, alias.file_url)
        before = self.privacy_snapshot()
        with self.assertRaisesRegex(ValidationError, "another File alias"):
            self.service.import_statement("PROP-A", "Bank", source.name, "travigo-bank-v1", "HASH-ALIAS")
        self.assertEqual(self.privacy_snapshot(), before)

    def test_bound_file_and_legacy_alias_docshare_insert_are_denied(self):
        _result, _rows, source = self.imported("Bank", [("S-1", "SHARE-1", "Credit", "850.00")])
        source.content_hash = "native-hash-synthetic"
        aliases = [source]
        for mode in ("url", "hash"):
            alias = self.privacy_source("alias-" + mode)
            if mode == "url":
                alias.file_url = source.file_url.replace("/files/", "/files/%2e/")
            else:
                alias.content_hash = source.content_hash
            aliases.append(alias)
        before = self.privacy_snapshot()
        for index, target in enumerate(aliases):
            with self.subTest(file=target.name), self.assertRaises(PermissionError):
                self.share(target, "DENIED-" + str(index)).insert()
        self.assertEqual(self.privacy_snapshot(), before)
        ordinary = self.privacy_source("ordinary")
        allowed = self.share(ordinary).insert()
        self.assertEqual(allowed.share_name, ordinary.name)

    def test_docshare_update_checks_current_and_previous_protected_targets(self):
        _result, _rows, source = self.imported("Bank", [("S-1", "SHARE-1", "Credit", "850.00")])
        ordinary = self.privacy_source("ordinary")
        ordinary_share = self.share(ordinary, "ORDINARY").insert()
        # Seed a historical share only in the synthetic dependency double.
        legacy = self.env.add("DocShare", "LEGACY", share_doctype="File", share_name=source.name, read=1)
        before = self.privacy_snapshot()
        for prior, changes in ((ordinary_share, {"share_name": source.name}),
                               (legacy, {"share_name": ordinary.name}),
                               (legacy, {"write": 1})):
            edited = MemoryDoc(self.env, copy.deepcopy(dict(prior)))
            edited.update(changes)
            with self.subTest(changes=changes), self.assertRaises(PermissionError):
                edited.save()
        self.assertEqual(self.privacy_snapshot(), before)
        unrelated = MemoryDoc(self.env, {"doctype": "DocShare", "name": "ORDINARY-DOC",
                              "share_doctype": "Reservation", "share_name": "R-A"}, new=True)
        unrelated.insert()
        self.assertIn(("DocShare", "ORDINARY-DOC"), self.env.docs)

    def test_canonical_preexisting_alias_is_rejected_without_import_mutation(self):
        source = self.privacy_source("canonical-source")
        alias = self.privacy_source("canonical-alias")
        alias.file_url = source.file_url.replace("/files/", "/files/./")
        self.assertNotEqual(alias.content_hash, source.content_hash)
        self.share(alias).insert()
        before = self.privacy_snapshot()
        with self.assertRaisesRegex(ValidationError, "another File alias"):
            self.service.import_statement("PROP-A", "Bank", source.name, "travigo-bank-v1", "CANONICAL")
        self.assertEqual(self.privacy_snapshot(), before)
        candidate_read = next(query for query, _params in self.env.db.queries
                              if "SELECT name, file_url, content_hash" in query)
        self.assertIn("FOR UPDATE NOWAIT", candidate_read)

    def test_file_guard_keeps_old_url_hash_and_thumbnail_references_protected(self):
        _result, _rows, source = self.imported("Bank", [("OLD-1", "OLD-REF", "Credit", "850.00")])
        source.content_hash = "source-native-hash"
        for field in ("file_url", "content_hash", "thumbnail_url"):
            values = dict(self.privacy_source("old-" + field))
            values[field] = source.content_hash if field == "content_hash" else source.file_url
            alias = MemoryDoc(self.env, values)
            alias[field] = "unrelated-current-value"
            with self.subTest(field=field), self.assertRaises(PermissionError):
                alias.save()

    def test_native_file_side_effect_sentinels_are_not_reached_for_protected_targets(self):
        from kamra.ota_finance_file import ProtectedStatementFile
        _result, _rows, source = self.imported("Bank", [("BYTES-1", "BYTES-REF", "Credit", "850.00")])
        basename = source.file_url.rsplit("/", 1)[-1]
        class NativeSentinel(MemoryDoc):
            def validate(self):
                raise AssertionError("Native File.validate side effects must not be reached")
            def on_trash(self):
                raise AssertionError("Native File.on_trash side effects must not be reached")
        class GuardedFile(ProtectedStatementFile, NativeSentinel):
            pass
        privacy = GuardedFile(self.env, dict(self.privacy_source("ordinary-transition")))
        privacy.file_url = "/private/files/fixture-subdir/" + basename
        privacy.is_private = 0
        with self.assertRaises(PermissionError):
            privacy.validate()
        thumbnail = GuardedFile(self.env, dict(self.privacy_source("ordinary-thumbnail")))
        thumbnail.thumbnail_url = "/private/files/fixture-subdir/" + basename
        with self.assertRaises(PermissionError):
            thumbnail.on_trash()
        ordinary = GuardedFile(self.env, dict(self.privacy_source("ordinary-unchanged")))
        with self.assertRaisesRegex(AssertionError, "Native File.validate"):
            ordinary.validate()

    def test_busy_canonical_file_scan_is_retryable_before_any_import_mutation(self):
        source = self.privacy_source("busy-source")
        before = self.privacy_snapshot()
        real_sql = self.env.db.sql
        def busy(query, params=None, **kwargs):
            if "SELECT name, file_url, content_hash" in query:
                self.assertIn("FOR UPDATE NOWAIT", query)
                raise self.env.frappe.QueryTimeoutError("synthetic NOWAIT conflict")
            return real_sql(query, params, **kwargs)
        with patch.object(self.env.db, "sql", side_effect=busy):
            with self.assertRaisesRegex(ValidationError, "evidence is busy.*Retry"):
                self.service.import_statement("PROP-A", "Bank", source.name, "travigo-bank-v1", "BUSY")
        self.assertEqual(self.privacy_snapshot(), before)
        self.assertFalse(source.attached_to_doctype)
        self.assertEqual(source.owner, self.env.frappe.session.user)

    def test_cross_file_and_share_guards_never_wait_and_preserve_state_when_busy(self):
        _result, _rows, source = self.imported("Bank", [("LOCK-1", "LOCK-REF", "Credit", "850.00")])
        alias = self.privacy_source("busy-alias")
        alias.thumbnail_url = source.file_url
        before = self.privacy_snapshot()
        real_get = self.env.db.get_value
        lock_calls = []
        def busy(doctype, filters, fieldname="name", **kwargs):
            if doctype == "File" and kwargs.get("for_update"):
                self.assertIs(kwargs.get("wait"), False)
                lock_calls.append((doctype, filters))
                raise self.env.frappe.QueryDeadlockError("synthetic lock conflict")
            return real_get(doctype, filters, fieldname, **kwargs)
        with patch.object(self.env.db, "get_value", side_effect=busy), \
                patch.object(self.env.db, "get_values", side_effect=busy):
            for action in (alias.save, self.share(source).insert):
                with self.assertRaisesRegex(ValidationError, "evidence is busy.*Retry"):
                    action()
        self.assertEqual(self.privacy_snapshot(), before)
        self.assertEqual(len(lock_calls), 2)

    def test_unbound_source_mutex_is_locked_before_alias_mutation(self):
        source = self.privacy_source("unbound-source")
        alias = self.privacy_source("unbound-alias")
        alias.file_url = source.file_url
        before = self.privacy_snapshot()
        real_values = self.env.db.get_values
        calls = []
        def source_busy(doctype, filters=None, fieldname="name", **kwargs):
            if doctype == "File" and filters.get("file_url") == source.file_url:
                self.assertEqual(filters, {"file_url": source.file_url})
                self.assertIs(kwargs.get("wait"), False)
                self.assertTrue(kwargs.get("for_update"))
                calls.append(filters)
                raise self.env.frappe.QueryTimeoutError("synthetic unbound source owner")
            return real_values(doctype, filters, fieldname, **kwargs)
        with patch.object(self.env.db, "get_values", side_effect=source_busy):
            with self.assertRaisesRegex(ValidationError, "evidence is busy.*Retry"):
                alias.save()
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.privacy_snapshot(), before)
        # Every match matters: an unbound row appearing before a protected
        # row must not hide the protected record behind a first-match lookup.
        _result, _rows, bound = self.imported("Bank", [("ALL-1", "ALL-REF", "Credit", "850.00")])
        rows = [Row(name="UNBOUND-FIRST", attached_to_doctype=None),
                Row(name=bound.name, attached_to_doctype=IMPORT)]
        with patch.object(self.env.db, "get_values", return_value=rows):
            with self.assertRaises(PermissionError):
                alias.save()

    def test_byte_writer_guards_precede_callbacks_even_inside_managed_context(self):
        from kamra.ota_finance_file import ProtectedStatementFile
        _result, _rows, source = self.imported("Bank", [("WRITE-1", "WRITE-REF", "Credit", "850.00")])
        calls = []
        class NativeWriter(MemoryDoc):
            def save_file(self, *args, **kwargs):
                calls.append(("save_file", args, kwargs))
                return "ordinary-save"
            def write_file(self, *args, **kwargs):
                calls.append(("write_file", args, kwargs))
                return "ordinary-write"
        class GuardedFile(ProtectedStatementFile, NativeWriter):
            pass
        protected = GuardedFile(self.env, dict(source))
        before = self.privacy_snapshot()
        with self.service.managed_write():
            for action in (lambda: protected.save_file(content=b"fixture", overwrite=True),
                           protected.write_file):
                with self.assertRaisesRegex(PermissionError, "cannot be overwritten"):
                    action()
        self.assertEqual(calls, [])
        self.assertEqual(self.privacy_snapshot(), before)
        ordinary = GuardedFile(self.env, dict(self.privacy_source("ordinary-writer")))
        self.assertEqual(ordinary.save_file(b"fixture", overwrite=True), "ordinary-save")
        self.assertEqual(ordinary.write_file(), "ordinary-write")
        self.assertEqual(calls, [("save_file", (b"fixture",), {"overwrite": True}),
                                 ("write_file", (), {})])
        # The filesystem writer sees the final resolved URL, even if the
        # earlier ordinary-file save guard accepted its unrelated metadata.
        ordinary.file_url = source.file_url
        with self.assertRaisesRegex(PermissionError, "cannot be overwritten"):
            ordinary.write_file()
        self.assertEqual(len(calls), 2)

    def test_native_local_alias_spellings_are_gated_before_admission_without_mutation(self):
        for mode in ("same_site", "public_relative"):
            source = self.privacy_source("local-source-" + mode)
            alias = self.privacy_source("local-alias-" + mode)
            alias.file_url = (self.service.get_url() + source.file_url if mode == "same_site" else
                              "/files/../../private/files/" + source.file_url.rsplit("/", 1)[-1])
            self.assertEqual(self.service._canonical_file_url(alias.file_url), source.file_url)
            self.share(alias, "SHARE-" + mode).insert()
            before = self.privacy_snapshot()
            with self.subTest(mode=mode), self.assertRaisesRegex(ValidationError, "another File alias"):
                self.service.import_statement("PROP-A", "Bank", source.name, "travigo-bank-v1", "LOCAL-" + mode)
            self.assertEqual(self.privacy_snapshot(), before)

    def test_native_local_alias_new_file_and_share_guards_preserve_unrelated_remote_files(self):
        _result, _rows, source = self.imported("Bank", [("LOCAL-1", "LOCAL-REF", "Credit", "850.00")])
        for index, url in enumerate((self.service.get_url() + source.file_url,
                                    "/files/../../private/files/" + source.file_url.rsplit("/", 1)[-1])):
            values = dict(self.privacy_source("local-writer-" + str(index)))
            values.update(name="NEW-LOCAL-" + str(index), file_url=url)
            with self.subTest(url=url), self.assertRaises(PermissionError):
                MemoryDoc(self.env, values, new=True).insert()
            alias = self.env.add("File", "LEGACY-LOCAL-" + str(index), **{k: v for k, v in values.items() if k not in ("doctype", "name")})
            before = self.privacy_snapshot()
            with self.assertRaises(PermissionError):
                self.share(alias, "LOCAL-SHARE-" + str(index)).insert()
            self.assertEqual(self.privacy_snapshot(), before)
        remote = self.privacy_source("unrelated-remote")
        remote.file_url = "https://different.test" + source.file_url
        remote.save()
        self.share(remote, "REMOTE-SHARE").insert()

    def test_blank_url_basename_alias_blocks_admission_before_content_read(self):
        for value in (None, ""):
            source = self.privacy_source("blank-source-" + str(value))
            alias = self.privacy_source("blank-alias-" + str(value))
            alias.file_url = value
            alias.file_name = source.file_url.rsplit("/", 1)[1]
            alias.is_private = 1
            self.assertNotEqual(alias.content_hash, source.content_hash)
            self.share(alias, "BLANK-SHARE-" + str(value)).insert()
            before = self.privacy_snapshot()
            with self.subTest(blank=value), patch.object(MemoryDoc, "get_content",
                    side_effect=AssertionError("Admission must refuse before any content read")):
                with self.assertRaisesRegex(ValidationError, "another File alias"):
                    self.service.import_statement("PROP-A", "Bank", source.name, "travigo-bank-v1", "BLANK-" + str(value))
            self.assertEqual(self.privacy_snapshot(), before)

    def test_blank_url_new_and_old_references_refuse_before_native_callbacks(self):
        from kamra.ota_finance_file import ProtectedStatementFile
        _result, _rows, source = self.imported("Bank", [("BASENAME-1", "BASENAME-REF", "Credit", "850.00")])
        class NativeSentinel(MemoryDoc):
            def before_insert(self): raise AssertionError("Native insertion callback reached")
            def validate(self): raise AssertionError("Native validation callback reached")
            def on_trash(self): raise AssertionError("Native deletion callback reached")
            def before_rename(self): raise AssertionError("Native rename callback reached")
            def save_file(self, *args, **kwargs): raise AssertionError("Native save callback reached")
            def write_file(self, *args, **kwargs): raise AssertionError("Native writer callback reached")
        class Guarded(ProtectedStatementFile, NativeSentinel): pass
        values = dict(self.privacy_source("basename-ordinary"))
        values.update(file_url="", file_name=source.file_url.rsplit("/", 1)[1], is_private=1)
        for method in ("before_insert", "validate", "on_trash", "before_rename", "save_file", "write_file"):
            doc = Guarded(self.env, values, new=method == "before_insert")
            with self.subTest(method=method), self.assertRaises(PermissionError):
                getattr(doc, method)()
        old = Guarded(self.env, values)
        old.file_url, old.file_name = "/private/files/ordinary.csv", "ordinary.csv"
        with self.assertRaises(PermissionError): old.validate()
        ordinary = Guarded(self.env, dict(self.privacy_source("basename-unrelated")))
        with self.assertRaisesRegex(AssertionError, "Native validation"):
            ordinary.validate()

    def test_blank_url_legacy_alias_share_is_denied_without_reading_content(self):
        _result, _rows, source = self.imported("Bank", [("LEGACY-BASENAME", "LEGACY-REF", "Credit", "850.00")])
        alias = self.privacy_source("legacy-basename")
        alias.file_url, alias.file_name, alias.is_private = "", source.file_url.rsplit("/", 1)[1], 1
        before = self.privacy_snapshot()
        with patch.object(MemoryDoc, "get_content", side_effect=AssertionError("No alias content read")):
            with self.assertRaises(PermissionError): self.share(alias).insert()
        self.assertEqual(self.privacy_snapshot(), before)

    def test_encoded_and_bare_thumbnail_aliases_are_in_current_admission_scan(self):
        for field, transform in (("file_url", lambda url: url.replace("/", "%252f")),
                ("thumbnail_url", lambda url: url),
                ("thumbnail_url", lambda url: url.rsplit("/", 1)[1])):
            source = self.privacy_source("scan-source-" + str(len(self.env.docs)))
            alias = self.privacy_source("scan-alias-" + str(len(self.env.docs)))
            alias[field], alias.is_private = transform(source.file_url), 1
            before = self.privacy_snapshot()
            with self.subTest(field=field, value=alias[field]), patch.object(MemoryDoc, "get_content",
                    side_effect=AssertionError("No source read before alias admission")):
                with self.assertRaisesRegex(ValidationError, "another File alias"):
                    self.service.import_statement("PROP-A", "Bank", source.name, "travigo-bank-v1", "SCAN-" + str(len(self.env.docs)))
            self.assertEqual(self.privacy_snapshot(), before)

    def test_source_custody_transfer_preserves_uploader_and_follows_binding_save(self):
        source = self.privacy_source("custody-transfer")
        uploader = source.owner
        result = self.service.import_statement("PROP-A", "Bank", source.name, "travigo-bank-v1", "CUSTODY")
        self.assertEqual(result["imported_by"], uploader)
        self.assertEqual(source.owner, "Administrator")
        self.assertEqual(source.attached_to_name, result["name"])
        binding = self.env.db.writes.index(("save", "File", source.name))
        custody = self.env.db.writes.index(("File", source.name, "owner", "Administrator"))
        self.assertLess(binding, custody)
        self.assertEqual(self.ar(), Decimal("850.00"))

    def test_custody_transfer_failure_rolls_back_binding_and_statement_rows(self):
        source = self.privacy_source("custody-failure")
        before = self.privacy_snapshot()
        real_set = self.env.db.set_value
        def failed(doctype, name, fieldname, value=None, **kwargs):
            if doctype == "File" and name == source.name and fieldname == "owner":
                self.assertIs(kwargs.get("update_modified"), False)
                raise ValidationError("synthetic custody transfer failure")
            return real_set(doctype, name, fieldname, value, **kwargs)
        with patch.object(self.env.db, "set_value", side_effect=failed):
            with self.assertRaisesRegex(ValidationError, "custody transfer failure"):
                self.service.import_statement("PROP-A", "Bank", source.name, "travigo-bank-v1", "CUSTODY-FAIL")
        self.assertEqual(self.privacy_snapshot(), before)
        restored = self.env.get_doc("File", source.name)
        self.assertEqual(restored.owner, self.env.frappe.session.user)
        self.assertFalse(restored.attached_to_doctype)

    def test_claim_currency_change_and_wrong_booking_evidence_cannot_be_allocated(self):
        bank, ota = self.payout_evidence(booking="ANOTHER-BOOKING")
        with self.assertRaisesRegex(ValidationError, "booking.*exactly"):
            self.allocate(bank, ota)
        self.env.docs[("Property", "PROP-A")].currency = "USD"
        with self.assertRaisesRegex(ValidationError, "source currency.*home currency"):
            self.allocate(bank, ota, key="FX-NO")
        self.assertEqual(self.env.select(ALLOCATION), [])


if __name__ == "__main__":
    unittest.main()
