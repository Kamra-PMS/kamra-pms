"""Synthetic manual payout boundary tests. No site, bank, gateway or live data.

Run with Python 3.11+ and Pillow: ``python3 -B kamra/tests/test_manual_payout.py``.
Real authorization and
payout functions run against a small transactional Frappe boundary double.
"""
from __future__ import annotations

import base64
import ast
import io
import copy
from contextlib import contextmanager, closing
from datetime import date, datetime, timedelta
import importlib.util
import hashlib
import json
from pathlib import Path
import sys
import re
import sqlite3
import threading
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PermissionDenied(Exception):
    pass


def thrown(message, error=ValueError, **kwargs):
    raise error(message)


class Row(dict):
    def __getattr__(self, key):
        if key.startswith("__"):
            raise AttributeError(key)
        return self.get(key)

    def __setattr__(self, key, value):
        self[key] = value

    def get(self, key, default=None):
        return super().get(key, default)


def as_row(value):
    if isinstance(value, dict):
        return Row({k: as_row(v) for k, v in value.items()})
    if isinstance(value, list):
        return [as_row(v) for v in value]
    return value


frappe = types.ModuleType("frappe")
frappe.whitelist = lambda **kwargs: lambda fn: fn
frappe._ = lambda value: value
frappe.throw = thrown
frappe.PermissionError = PermissionDenied
frappe.ValidationError = ValueError
frappe.QueryTimeoutError = type("ProofBusyTimeout", (Exception,), {})
frappe.QueryDeadlockError = type("ProofBusyDeadlock", (Exception,), {})
frappe.DoesNotExistError = LookupError
frappe._dict = Row
frappe.session = types.SimpleNamespace(user="requester@example.invalid")
frappe.flags = Row()
frappe.local = types.SimpleNamespace()
frappe.has_permission = Mock(return_value=True)
frappe.get_roles = Mock(return_value=["Finance"])
frappe.get_meta = Mock(return_value=Row(permissions=[]))
frappe.sendmail = Mock(side_effect=AssertionError("No mail in payout workflow"))
frappe.enqueue = Mock(side_effect=AssertionError("No queued external work in payout workflow"))
frappe.log_error = Mock()
utils = types.ModuleType("frappe.utils")
utils.cint = lambda value: int(value or 0)
utils.get_url = lambda: "https://synthetic.invalid"
utils.flt = lambda value, precision=None: round(float(value or 0), precision) if precision is not None else float(value or 0)
utils.nowdate = lambda: "2031-01-02"
utils.now_datetime = lambda: datetime(2031, 1, 2, 12, 0)
utils.getdate = lambda value=None: value if isinstance(value, date) else date.fromisoformat(str(value or "2031-01-02")[:10])
utils.add_days = lambda value, days: utils.getdate(value) + timedelta(days=days)
utils.add_to_date = Mock()
utils.date_diff = lambda end, start: (utils.getdate(end) - utils.getdate(start)).days
utils.get_first_day = lambda value: utils.getdate(value).replace(day=1)
files = types.ModuleType("frappe.utils.file_manager")
image_utils = types.ModuleType("frappe.utils.image")
savings = types.ModuleType("kamra.savings")
savings.log_action = Mock()
bridge = types.ModuleType("kamra.erpnext_bridge")
bridge.after_vendor_bill_change = Mock(side_effect=AssertionError("Manual payouts cannot post to ERPNext"))
ledger = types.ModuleType("kamra.ledger")
ledger.DUE_BUCKETS = ("not_due", "d1_30", "d31_60", "d61_90", "d90p")
ledger._due_bucket = lambda days: "not_due"
file_perms = types.ModuleType("frappe.core.doctype.user_permission.user_permission")
file_perms.get_user_permissions = Mock()

with patch.dict(sys.modules, {"frappe": frappe, "frappe.utils": utils}):
    authz = load("manual_payout_authz_synthetic", ROOT / "authz.py")
    ids = load("manual_payout_images_synthetic", ROOT / "id_documents.py")


class Document(Row):
    def __init__(self, boundary, **values):
        super().__init__(as_row(values))
        self.__dict__["boundary"] = boundary
        self.__dict__["_new"] = not bool(self.name)
        self.__dict__["_old"] = None
        self.__dict__["flags"] = Row()

    def __deepcopy__(self, memo):
        out = Document(self.boundary, **copy.deepcopy(dict(self), memo))
        out.__dict__["_new"] = self.__dict__["_new"]
        out.__dict__["_old"] = copy.deepcopy(self.__dict__["_old"], memo)
        return out

    def __getattr__(self, key):
        if key in self.__dict__:
            return self.__dict__[key]
        return super().__getattr__(key)

    def is_new(self):
        return self.__dict__["_new"]

    def get_doc_before_save(self):
        return self.__dict__["_old"]

    def append(self, field, value):
        self.setdefault(field, []).append(as_row(value))
        return self[field][-1]

    def _save(self):
        if self.doctype == "File":
            self.file_url = self.file_url or f"/private/files/{self.file_name}"
            self.content_hash = self.content_hash or hashlib.sha256(self.content or b"").hexdigest()
            api.protect_evidence(self)
        if self.doctype == "Vendor Bill":
            api.validate_manual_payout(self)
            self.amount = utils.flt(self.amount, 2)
            self.tax_amount = utils.flt(self.amount * utils.flt(self.tax_rate) / 100, 2)
            self.total = utils.flt(self.amount + self.tax_amount, 2)
            self.paid = utils.flt(sum(utils.flt(p.amount) for p in self.payments), 2)
            self.outstanding = utils.flt(self.total - self.paid, 2)
            if self.status not in ("Cancelled", "Awaiting Approval"):
                self.status = "Paid" if self.outstanding <= .005 else "Part Paid" if self.paid > .005 else "Approved"
        if not self.name:
            self.name = self.boundary.next_name(self.doctype)
        self.owner = self.owner or frappe.session.user
        self.creation = self.creation or "2031-01-02 12:00:00"
        self.modified = "2031-01-02 12:00:00"
        for i, payment in enumerate(self.payments or []):
            payment.name = payment.name or self.boundary.next_name("Vendor Bill Payment")
            payment.idx = i + 1
            payment.parent = self.name
        self.__dict__["_new"] = False
        stored = copy.deepcopy(self)
        stored.__dict__["_old"] = None
        self.boundary.rows[(self.doctype, self.name)] = stored
        return self

    def insert(self, **kwargs):
        return self._save()

    def save(self, **kwargs):
        return self._save()

    def db_set(self, field, value, **kwargs):
        self[field] = value
        self.boundary.rows[(self.doctype, self.name)][field] = value

    def check_permission(self, ptype="read"):
        if not frappe.has_permission(self.doctype, ptype):
            raise PermissionDenied("Not permitted")

    def get_content(self):
        return self.content or b"synthetic-reencoded-jpeg:proof"

    def on_rollback(self):
        self.boundary.calls.append(("file_rollback", self.file_url))
        self.boundary.disk.pop(self.file_url, None)
        self.boundary.rows.pop(("File", self.name), None)


class Boundary:
    def __init__(self):
        self.rows = {}
        self.disk = {}
        self.rollback_callbacks = []
        self.sequence = 0
        self.locks = {}
        self.local = threading.local()
        self.calls = []
        self.scope = {"PROP-A"}
        self.permissions = {"enter_bills", "view_payables", "approve_bills", "pay_bills", "read"}
        self.strip_exif = False

    def next_name(self, doctype):
        self.sequence += 1
        return f"{doctype.replace(' ', '-')}-{self.sequence}"

    @contextmanager
    def transaction(self):
        self.local.held = []
        try:
            yield
        finally:
            for lock in reversed(self.local.held):
                lock.release()
            self.local.held = []

    def lock(self, key):
        self.calls.append(("lock", key))
        lock = self.locks.setdefault(key, threading.RLock())
        lock.acquire()
        if not hasattr(self.local, "held"):
            self.local.held = []
        self.local.held.append(lock)

    def matches(self, row, filters):
        if isinstance(filters, str):
            return row.name == filters
        for field, expected in (filters or {}).items():
            value = row.get(field)
            if isinstance(expected, (tuple, list)):
                operator, operand = expected
                if operator == "!=":
                    valid = value != operand
                elif operator == "in":
                    valid = value in operand
                elif operator == "not in":
                    valid = value not in operand
                elif operator == ">":
                    valid = value > operand
                else:
                    raise AssertionError(f"Unimplemented synthetic filter: {expected}")
                if not valid:
                    return False
            elif value != expected:
                return False
        return True

    def find(self, doctype, filters=None):
        if doctype == "Vendor Bill Payment":
            return [p for (dt, _), row in self.rows.items() if dt == "Vendor Bill" for p in row.payments if self.matches(p, filters)]
        return [row for (dt, _), row in self.rows.items() if dt == doctype and self.matches(row, filters)]

    def get_value(self, doctype, filters=None, fieldname="name", **kwargs):
        if kwargs.get("for_update"):
            self.lock((doctype, filters if isinstance(filters, str) else json.dumps(filters, sort_keys=True)))
        found = self.find(doctype, filters)
        if not found:
            return None
        row = found[0]
        if isinstance(fieldname, (list, tuple)):
            return Row({field: row.get(field) for field in fieldname}) if kwargs.get("as_dict") else tuple(row.get(field) for field in fieldname)
        return row.get(fieldname)

    def get_values(self, doctype, filters, fields, **kwargs):
        if kwargs.get("for_update"):
            self.lock((doctype, json.dumps(filters, sort_keys=True)))
        return self.get_all(doctype, filters=filters, fields=fields, **kwargs)

    def sql(self, query, values, **kwargs):
        # Current canonical-alias admission scan: same predicates as the native
        # query, without touching a real database or skipping its NOWAIT mutex.
        assert "FROM `tabFile`" in query and "FOR UPDATE NOWAIT" in query
        assert kwargs.get("as_dict")
        self.calls.append(("alias_scan", values))
        name, digest = values
        return [copy.deepcopy(row) for row in self.find("File") if row.name != name and
            (row.content_hash == digest or any(row.get(field) for field in ("file_url", "thumbnail_url", "file_name")))]

    def get_all(self, doctype, filters=None, fields=None, pluck=None, **kwargs):
        if doctype == "User Permission":
            return [Row(for_value=p, applicable_for="", apply_to_all_doctypes=1) for p in self.scope] if (filters or {}).get("allow") == "Property" else []
        found = self.find(doctype, filters)
        if pluck:
            return [row.get(pluck) for row in found]
        return [Row({field: row.get(field) for field in fields}) if fields else copy.deepcopy(row) for row in found]

    def get_doc(self, doctype, name=None, **kwargs):
        self.calls.append(("get_doc", doctype if isinstance(doctype, str) else doctype.get("doctype"), name, kwargs))
        if isinstance(doctype, dict):
            values = {"payments": [], "tax_rate": 0, **doctype}
            return Document(self, **values)
        if kwargs.get("for_update"):
            self.lock((doctype, name))
        try:
            doc = copy.deepcopy(self.rows[(doctype, name)])
        except KeyError:
            raise LookupError(f"Missing synthetic {doctype} {name}")
        doc.__dict__["_old"] = copy.deepcopy(doc)
        return doc

    def save_file(self, fname, content, dt=None, dn=None, **kwargs):
        self.calls.append(("save_file", fname, dt, dn, kwargs))
        if self.strip_exif:
            content = image_utils.strip_exif_data(content, "image/jpeg")
        digest = hashlib.md5(content, usedforsecurity=False).hexdigest()
        existing = self.find("File", {"content_hash": digest})
        url = existing[0].file_url if existing else f"/private/files/{fname}"
        self.disk[url] = content
        doc = Document(self, doctype="File", file_name=fname, content=content, content_hash=digest, is_private=kwargs.get("is_private"), attached_to_doctype=dt, attached_to_name=dn, attached_to_field=kwargs.get("df"), file_url=url, owner="Administrator", payments=[])
        return doc.insert()

    def exists(self, doctype, filters=None, **kwargs):
        return self.get_value(doctype, filters)

    def set_value(self, doctype, name, fieldname, value=None, **kwargs):
        values = fieldname if isinstance(fieldname, dict) else {fieldname: value}
        self.rows[(doctype, name)].update(values)

    def add(self, doctype, name, **values):
        doc = Document(self, doctype=doctype, name=name, payments=[], **values)
        doc.__dict__["_new"] = False
        self.rows[(doctype, name)] = doc
        return doc


MODULES = {"frappe": frappe, "frappe.utils": utils, "frappe.utils.file_manager": files,
           "frappe.utils.image": image_utils,
           "frappe.core.doctype.user_permission.user_permission": file_perms,
           "kamra.authz": authz, "kamra.id_documents": ids, "kamra.savings": savings,
           "kamra.erpnext_bridge": bridge, "kamra.ledger": ledger}
with patch.dict(sys.modules, MODULES):
    api = load("manual_payout_api_synthetic", ROOT / "manual_payout.py")
MODULES["kamra.manual_payout"] = api


from PIL import Image

def native_strip_exif(content, content_type):
    # Pinned Frappe native transformation, including its default JPEG quality.
    output = io.BytesIO()
    with Image.open(io.BytesIO(content)) as image:
        image.save(output, format=content_type.split("/")[1], exif=b"")
    return output.getvalue()

image_utils.strip_exif_data = native_strip_exif
proof_buffer = io.BytesIO()
Image.new("RGB", (4, 4), color="white").save(proof_buffer, format="PNG")
PROOF = "data:image/png;base64," + base64.b64encode(proof_buffer.getvalue()).decode()


class ManualPayoutTest(unittest.TestCase):
    def setUp(self):
        self.boundary = Boundary()
        self.b = self.boundary
        frappe.session.user = "requester@example.invalid"
        frappe.flags.clear()
        frappe.has_permission.side_effect = lambda dt, ptype, **kwargs: ptype in self.b.permissions
        frappe.get_roles.side_effect = None
        frappe.get_roles.return_value = ["Finance"]
        frappe.get_system_settings = lambda key: self.b.strip_exif if key == "strip_exif_metadata_from_uploaded_images" else None
        frappe.db = types.SimpleNamespace(get_value=self.b.get_value, get_values=self.b.get_values, sql=self.b.sql, exists=self.b.exists,
                                         set_value=self.b.set_value, commit=Mock(side_effect=AssertionError("Endpoint must not commit")),
                                         after_rollback=types.SimpleNamespace(add=self.b.rollback_callbacks.append))
        frappe.get_doc = self.b.get_doc
        frappe.get_cached_doc = self.b.get_doc
        frappe.get_all = self.b.get_all
        frappe.get_cached_value = self.b.get_value
        files.save_file = self.b.save_file
        savings.log_action.reset_mock()
        file_perms.get_user_permissions.side_effect = lambda user=None: {"Property": [{"doc": p} for p in self.b.scope]}
        self.module_patch = patch.dict(sys.modules, MODULES)
        self.module_patch.start()
        self.addCleanup(self.module_patch.stop)
        self.scope_patch = patch.object(authz, "restricted_properties", side_effect=lambda user=None: set(self.b.scope))
        self.scope_patch.start()
        self.addCleanup(self.scope_patch.stop)
        self.b.add("Currency", "THB")
        self.b.add("Currency", "JPY")
        self.b.add("Property", "PROP-A", currency="THB", disabled=0)
        self.b.add("Property", "PROP-B", currency="THB", disabled=0)
        self.b.add("Folio", "FOLIO-A", property="PROP-A", balance=-100)
        self.b.add("Folio", "FOLIO-B", property="PROP-B", balance=-100)
        self.b.add("Reservation", "RES-A", property="PROP-A")
        self.b.add("User Permission", "UP-A", user=frappe.session.user, allow="Property", for_value="PROP-A")
        self.tx = self.b.transaction()
        self.tx.__enter__()
        self.addCleanup(lambda: self.tx.__exit__(None, None, None))

    def request(self, **overrides):
        args = dict(property="PROP-A", recipient_type="Technician", recipient_name="Synthetic Recipient",
                    reason="Synthetic repair", expense_category="Repairs & Maintenance", amount="100.00",
                    currency="THB", source_reference="SYNTHETIC-WORK-001", request_key="create-key-00000001")
        args.update(overrides)
        return api.create_request(**args)

    def name(self, result):
        return result["name"]

    def approved(self, **overrides):
        result = self.request(**overrides)
        frappe.session.user = "approver@example.invalid"
        api.approve(self.name(result))
        frappe.session.user = "finance@example.invalid"
        return self.name(result)

    def pay(self, bill, **overrides):
        args = dict(bill=bill, amount="40.00", mode="Bank Transfer", reference="SYNTHETIC-TRANSFER-001",
                    payment_date="2031-01-02", payment_key="payment-key-0000001", evidence_data=PROOF)
        args.update(overrides)
        return api.record_payment(**args)

    def test_live_permission_guards_deny_before_reading_or_writing(self):
        for fn, args in ((api.create_request, dict(property="PROP-A", recipient_type="Technician", recipient_name="X", reason="Y", expense_category="Other", amount=1, currency="THB", source_reference="R", request_key="K")),
                         (api.list_requests, dict(property="PROP-A")), (api.detail, dict(bill="foreign")),
                         (api.approve, dict(bill="foreign")), (api.record_payment, dict(bill="foreign", amount=1, mode="Cash", reference="R", payment_date="2031-01-02", payment_key="K", evidence_data=PROOF)),
                         (api.evidence, dict(bill="foreign", payment="P")), (api.cancel, dict(bill="foreign", reason="X"))):
            self.b.permissions.clear()
            with self.subTest(endpoint=fn.__name__), self.assertRaises(PermissionDenied):
                fn(**args)
        self.assertFalse(self.b.find("Vendor Bill"))

    def test_property_scope_covers_creation_listing_and_record_ids(self):
        with self.assertRaises(PermissionDenied):
            self.request(property="PROP-B")
        with self.assertRaises(PermissionDenied):
            api.list_requests("PROP-B")
        self.b.scope = {"PROP-B"}
        foreign = self.name(self.request(property="PROP-B"))
        self.b.scope = {"PROP-A"}
        for fn, args in ((api.detail, {"bill": foreign}), (api.approve, {"bill": foreign}),
                         (api.cancel, {"bill": foreign, "reason": "X"}),
                         (api.evidence, {"bill": foreign, "payment": "P"})):
            with self.subTest(endpoint=fn.__name__), self.assertRaises(PermissionDenied):
                fn(**args)
        with self.assertRaises(PermissionDenied):
            self.pay(foreign)

    def test_create_retry_is_exactly_once_and_changed_payload_is_refused(self):
        first = self.request()
        self.assertEqual(self.name(first), self.name(self.request()))
        self.assertEqual(len(self.b.find("Vendor Bill")), 1)
        with self.assertRaises((ValueError, PermissionDenied)):
            self.request(amount="101.00")
        doc = self.b.rows[("Vendor Bill", self.name(first))]
        self.assertEqual(doc.status, "Awaiting Approval")
        self.assertEqual(doc.entered_by, "requester@example.invalid")
        self.assertFalse(doc.vendor)
        self.assertEqual(doc.currency, "THB")
        self.assertTrue(any(call[:2] == ("lock", ("Property", "PROP-A")) for call in self.b.calls))

    def test_same_raw_key_can_be_used_in_a_different_authorized_property(self):
        first = self.request()
        self.b.scope.add("PROP-B")
        second = self.request(property="PROP-B")
        self.assertNotEqual(self.name(first), self.name(second))

    def test_no_self_approval_and_no_payment_before_approval(self):
        bill = self.name(self.request())
        with self.assertRaises(PermissionDenied):
            api.approve(bill)
        with self.assertRaises((ValueError, PermissionDenied)):
            self.pay(bill)
        self.assertEqual(self.b.rows[("Vendor Bill", bill)].status, "Awaiting Approval")
        self.assertEqual(self.b.rows[("Vendor Bill", bill)].payments, [])

    def test_approval_and_partial_payment_have_audit_and_derived_status(self):
        bill = self.approved()
        paid = self.pay(bill)
        self.assertEqual(paid["status"], "Part Paid")
        self.assertEqual(paid["paid"], 40)
        self.assertEqual(paid["outstanding"], 60)
        complete = self.pay(bill, amount="60", payment_key="payment-key-0000002", reference="SYNTHETIC-TRANSFER-002")
        self.assertEqual(complete["status"], "Paid")
        self.assertEqual(complete["paid"], 100)
        self.assertEqual(complete["outstanding"], 0)
        self.assertTrue(savings.log_action.called)
        bridge.after_vendor_bill_change.assert_not_called()
        self.assertTrue(any(call[:2] == ("lock", ("Vendor Bill", bill)) for call in self.b.calls))

    def exif_first_payment(self):
        self.b.strip_exif = True
        bill = self.approved()
        self.pay(bill)
        return bill, self.b.find("File")[0]

    def final_payment(self, bill):
        return self.pay(bill, amount="60", payment_key="payment-key-final", reference="FINAL-TRANSFER")

    def test_exif_final_partial_reuses_exact_same_bill_proof_without_file_effects(self):
        bill, proof = self.exif_first_payment()
        callbacks = len(self.b.rollback_callbacks)
        with patch.object(files, "save_file", side_effect=AssertionError("reuse must not write a File")):
            result = self.final_payment(bill)
        self.assertEqual((result["status"], result["paid"], result["outstanding"]), ("Paid", 100, 0))
        self.assertEqual(len(self.b.find("File")), 1)
        self.assertEqual([p.evidence_file for p in self.b.rows[("Vendor Bill", bill)].payments], [proof.name, proof.name])
        self.assertEqual(len(self.b.rollback_callbacks), callbacks)
        self.assertTrue(any(call[0] == "alias_scan" for call in self.b.calls))

    def test_exif_proof_cannot_be_reused_across_bill_or_property(self):
        first, proof = self.exif_first_payment()
        for prop in ("PROP-A", "PROP-B"):
            self.b.scope.add(prop)
            frappe.session.user = "requester@example.invalid"
            other = self.approved(property=prop, request_key="request-"+prop, source_reference="source-"+prop)
            with self.subTest(property=prop), patch.object(files, "save_file", side_effect=AssertionError("foreign proof write")), self.assertRaises(PermissionDenied):
                self.pay(other, reference="TRANSFER-"+prop, payment_key="payment-"+prop)
            self.assertEqual(self.b.rows[("Vendor Bill", other)].payments, [])
        self.assertEqual(len(self.b.find("File")), 1)

    def test_exif_reuse_refuses_unbound_public_owner_or_field_mismatch(self):
        bill, proof = self.exif_first_payment()
        original = copy.deepcopy(dict(proof))
        for fields in ({"attached_to_name": None}, {"attached_to_doctype": "Property"},
                       {"attached_to_field": None}, {"is_private": 0}, {"owner": "approver@example.invalid"},
                       {"file_url": "https://synthetic.invalid"+proof.file_url}, {"thumbnail_url": "/private/files/extra.jpg"}):
            proof.update(original); proof.update(fields)
            with self.subTest(fields=fields), patch.object(files, "save_file", side_effect=AssertionError("invalid reuse write")), self.assertRaises(PermissionDenied):
                self.final_payment(bill)
        proof.update(original)
        self.assertEqual(len(self.b.rows[("Vendor Bill", bill)].payments), 1)

    def test_exif_reuse_refuses_shared_file_or_shared_bill(self):
        bill, proof = self.exif_first_payment()
        for dt, name in (("File", proof.name), ("Vendor Bill", bill)):
            self.b.add("DocShare", "synthetic-share", share_doctype=dt, share_name=name)
            with self.subTest(doctype=dt), patch.object(files, "save_file", side_effect=AssertionError("shared reuse write")), self.assertRaises(PermissionDenied):
                self.final_payment(bill)
            del self.b.rows[("DocShare", "synthetic-share")]

    def test_exif_reuse_refuses_url_hash_thumbnail_and_canonical_aliases(self):
        bill, proof = self.exif_first_payment()
        for fields in ({"file_url": proof.file_url}, {"content_hash": proof.content_hash},
                       {"thumbnail_url": proof.file_url}, {"file_url": "https://synthetic.invalid"+proof.file_url},
                       {"file_url": "/files/../../private/files/"+proof.file_url.rsplit("/",1)[1]},
                       {"file_url": proof.file_url.replace("/", "%2f")},
                       {"file_url": proof.file_url.replace("/", "%252f")},
                       {"thumbnail_url": proof.file_url.replace("/", "%252f")},
                       {"file_url": None, "file_name": proof.file_url.rsplit("/",1)[1], "is_private": 1},
                       {"thumbnail_url": proof.file_url.rsplit("/",1)[1], "is_private": 1},
                       {"file_url": proof.file_url.rsplit("/",1)[1], "is_private": 1}):
            values = {"file_url": "/private/files/ordinary.jpg", "content_hash": "other"}
            values.update(fields)
            self.b.add("File", "synthetic-alias", **values)
            with self.subTest(fields=fields), patch.object(files, "save_file", side_effect=AssertionError("alias reuse write")), self.assertRaises(PermissionDenied):
                self.final_payment(bill)
            del self.b.rows[("File", "synthetic-alias")]

    def test_exif_reuse_requires_actual_bytes_and_existing_payment_reference(self):
        bill, proof = self.exif_first_payment()
        content = proof.content; proof.content = b"synthetic different bytes with same metadata hash"
        with patch.object(files, "save_file", side_effect=AssertionError("mismatch write")), self.assertRaises(PermissionDenied):
            self.final_payment(bill)
        proof.content = content
        self.b.rows[("Vendor Bill", bill)].payments[0].evidence_file = "missing-proof-reference"
        with patch.object(files, "save_file", side_effect=AssertionError("unreferenced write")), self.assertRaises(PermissionDenied):
            self.final_payment(bill)

    def test_exif_reuse_alias_mutex_busy_fails_before_file_or_payment_effects(self):
        bill, proof = self.exif_first_payment()
        with patch.object(frappe.db, "sql", side_effect=frappe.QueryTimeoutError("synthetic busy")), patch.object(files, "save_file", side_effect=AssertionError("busy write")), self.assertRaisesRegex(ValueError,"busy"):
            self.final_payment(bill)
        self.assertEqual(len(self.b.rows[("Vendor Bill", bill)].payments), 1)

    def test_payment_retry_survives_final_status_without_a_second_proof_or_row(self):
        bill = self.approved()
        first = self.pay(bill, amount="100")
        second = self.pay(bill, amount="100")
        self.assertEqual(first["paid"], second["paid"])
        self.assertEqual(len(self.b.rows[("Vendor Bill", bill)].payments), 1)
        self.assertEqual(len(self.b.find("File")), 1)
        with self.assertRaises((ValueError, PermissionDenied)):
            self.pay(bill, amount="99")

    def test_duplicate_transfer_reference_and_overpayment_are_rejected(self):
        bill = self.approved()
        self.pay(bill)
        with self.assertRaises((ValueError, PermissionDenied)):
            self.pay(bill, payment_key="payment-key-0000002")
        with self.assertRaises((ValueError, PermissionDenied)):
            self.pay(bill, amount="60.01", payment_key="payment-key-0000002", reference="DIFFERENT")
        self.assertEqual(self.b.rows[("Vendor Bill", bill)].paid, 40)

    def test_nonfinite_nonpositive_and_subminor_amounts_are_refused(self):
        for amount in ("NaN", "Infinity", "-Infinity", "0", "-0.01", "0.001", "100.001"):
            with self.subTest(amount=amount), self.assertRaises((ValueError, PermissionDenied)):
                self.request(amount=amount)
        bill = self.approved()
        for amount in ("NaN", "Infinity", "0", "-1", "0.001"):
            with self.subTest(amount=amount), self.assertRaises((ValueError, PermissionDenied)):
                self.pay(bill, amount=amount)
        self.assertEqual(self.b.rows[("Vendor Bill", bill)].payments, [])

    def test_payment_details_are_required_and_dates_are_bounded(self):
        bill = self.approved()
        for overrides in ({"mode": ""}, {"reference": ""}, {"payment_date": "2031-01-03"},
                          {"payment_date": "2031-01-01"}, {"evidence_data": ""}, {"payment_key": ""}):
            with self.subTest(overrides=overrides), self.assertRaises((ValueError, PermissionDenied)):
                self.pay(bill, **overrides)
        self.assertEqual(self.b.rows[("Vendor Bill", bill)].payments, [])

    def test_concurrent_partial_payments_cannot_overpay(self):
        bill = self.approved()
        self.tx.__exit__(None, None, None)
        results, errors = [], []
        barrier = threading.Barrier(2)
        def attempt(index):
            try:
                barrier.wait(timeout=5)
                with self.b.transaction():
                    results.append(self.pay(bill, amount="80", payment_key=f"concurrent-key-{index}", reference=f"CONCURRENT-{index}"))
            except Exception as error:
                errors.append(error)
        workers = [threading.Thread(target=attempt, args=(i,)) for i in range(2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive(), "Synthetic transaction deadlock")
        self.assertEqual(len(results), 1)
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], (ValueError, PermissionDenied))
        doc = self.b.rows[("Vendor Bill", bill)]
        self.assertEqual(doc.paid, 80)
        self.assertEqual(doc.outstanding, 20)
        self.assertEqual(len(doc.payments), 1)

    def test_guest_refund_requires_same_property_reference_and_reference_only_ack(self):
        base = dict(recipient_type="Guest", source_doctype="Folio", source_name="FOLIO-A")
        with self.assertRaises((ValueError, PermissionDenied)):
            self.request(**base)
        for overrides in ({"source_doctype": "Guest"}, {"source_name": "FOLIO-B"}, {"source_name": "MISSING"}):
            with self.subTest(overrides=overrides), self.assertRaises((ValueError, PermissionDenied, LookupError)):
                self.request(**{**base, "reference_only": 1, **overrides})
        bill = self.approved(**base, reference_only=1)
        self.pay(bill)
        self.assertEqual(self.b.rows[("Folio", "FOLIO-A")].balance, -100)
        self.assertFalse(self.b.find("Folio Ledger Entry"))
        self.assertFalse(self.b.find("Security Deposit"))
        with self.assertRaises((ValueError, PermissionDenied)):
            self.request(**base, reference_only=1, request_key="second-refund-key")

    def test_proof_is_private_bound_to_bill_and_not_owned_by_uploader(self):
        bill = self.approved()
        self.pay(bill)
        proof = self.b.find("File")[0]
        self.assertEqual(proof.is_private, 1)
        self.assertEqual(proof.attached_to_doctype, "Vendor Bill")
        self.assertEqual(proof.attached_to_name, bill)
        self.assertEqual(proof.owner, "Administrator")
        self.assertNotIn("Synthetic Recipient", proof.file_name)
        detail = api.detail(bill)
        self.assertNotIn("/private/files/", json.dumps(detail, default=str))
        payment = self.b.rows[("Vendor Bill", bill)].payments[0]
        image = api.evidence(bill, payment.name)
        self.assertTrue(image)
        self.b.scope = {"PROP-B"}
        with self.assertRaises(PermissionDenied):
            api.evidence(bill, payment.name)

    def test_direct_document_mutation_cannot_approve_or_change_amount_or_payments(self):
        bill = self.name(self.request())
        for mutate in (lambda d: setattr(d, "status", "Approved"), lambda d: setattr(d, "amount", 1),
                       lambda d: setattr(d, "is_manual_payout", 0), lambda d: d.append("payments", {"amount": 1})):
            doc = self.b.get_doc("Vendor Bill", bill)
            mutate(doc)
            with self.subTest(mutation=mutate), self.assertRaises((ValueError, PermissionDenied)):
                doc.save(ignore_permissions=True)
        paid_bill = self.approved(request_key="new-request-key", source_reference="OTHER")
        self.pay(paid_bill)
        doc = self.b.get_doc("Vendor Bill", paid_bill)
        doc.payments[0].amount = 1
        with self.assertRaises((ValueError, PermissionDenied)):
            doc.save(ignore_permissions=True)

    def test_manual_requests_are_excluded_from_ordinary_payables_and_erp_posting(self):
        bill = self.name(self.request())
        with patch.dict(sys.modules, MODULES):
            legacy = load("manual_payout_reports_synthetic", ROOT / "payables.py")
            real_bridge = load("manual_payout_erp_synthetic", ROOT / "erpnext_bridge.py")
        self.assertEqual(legacy.vendor_bills("PROP-A", status="all")["bills"], [])
        self.assertEqual(legacy.payables_aging("PROP-A")["vendors"], [])
        with patch.object(real_bridge, "_setting", side_effect=AssertionError("Reference record reached ERP settings")), \
             patch.object(real_bridge, "_post_journal", side_effect=AssertionError("Reference record posted a journal")):
            self.assertEqual(real_bridge.sync_vendor_bill(bill), [])

    def test_explicit_property_grants_fail_closed_and_company_scope_is_enforced(self):
        self.b.scope.clear()
        with self.assertRaises(PermissionDenied):
            api.assert_scope("PROP-A")
        self.b.scope.add("PROP-A")
        self.b.rows[("Property", "PROP-A")].company = "COMPANY-A"
        original = frappe.get_all
        def user_permissions(doctype, filters=None, **kwargs):
            if doctype == "User Permission" and (filters or {}).get("allow") == "PMS Company":
                return [Row(for_value="COMPANY-B", applicable_for="Property", apply_to_all_doctypes=0)]
            return original(doctype, filters=filters, **kwargs)
        with patch.object(frappe, "get_all", side_effect=user_permissions), self.assertRaises(PermissionDenied):
            api.assert_scope("PROP-A")

    def test_disabled_and_missing_properties_are_rejected(self):
        self.b.rows[("Property", "PROP-A")].disabled = 1
        with self.assertRaises(PermissionDenied):
            self.request()
        with self.assertRaises(PermissionDenied):
            api.assert_scope("MISSING")

    def test_source_and_transfer_references_are_normalized_across_requests(self):
        first = self.approved()
        with self.assertRaises(ValueError):
            self.request(request_key="another-request", source_reference="  synthetic-work-001  ")
        frappe.session.user = "requester@example.invalid"
        second = self.approved(request_key="second-request", source_reference="SYNTHETIC-WORK-002")
        self.pay(first)
        with self.assertRaises(ValueError):
            self.pay(second, reference="  synthetic-transfer-001  ", payment_key="another-payment")
        self.assertEqual(self.b.rows[("Vendor Bill", second)].paid, 0)

    def test_jpy_only_accepts_whole_yen_and_unknown_currencies_are_refused(self):
        with self.assertRaises(ValueError):
            self.request(currency="JPY", amount="1.01")
        with self.assertRaises(ValueError):
            self.request(currency="UNKNOWN")
        yen = self.request(currency="JPY", amount="101")
        self.assertEqual(yen["total"], 101)
        self.assertEqual(yen["currency"], "JPY")

    def test_evidence_decoder_rejects_empty_malformed_oversized_and_nonimage_uploads(self):
        bill = self.approved()
        bad = ("", "data:image/png;base64,!!!", "data:image/svg+xml;base64," + base64.b64encode(b"<svg onload='bad()'/>").decode(),
               "data:image/png;base64," + "A" * ((ids.MAX_BYTES * 4 // 3) + 1025),
               "https://example.invalid/proof.jpg")
        for evidence in bad:
            with self.subTest(prefix=evidence[:40]), self.assertRaises(ValueError):
                self.pay(bill, evidence_data=evidence)
        self.assertEqual(self.b.rows[("Vendor Bill", bill)].payments, [])
        self.assertEqual(self.b.find("File"), [])

    def test_evidence_is_reencoded_and_salted_per_bill_and_payment(self):
        first = self.approved()
        self.pay(first)
        frappe.session.user = "requester@example.invalid"
        second = self.approved(request_key="other-request", source_reference="OTHER-WORK")
        self.pay(second, reference="OTHER-TRANSFER", payment_key="other-payment")
        first_file, second_file = self.b.find("File")
        self.assertNotEqual(first_file.content, second_file.content)
        for file in (first_file, second_file):
            image = Image.open(io.BytesIO(file.content))
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.getexif(), {})
            image.verify()

    def test_raw_bill_file_permissions_and_file_aliases_are_rejected(self):
        bill = self.approved()
        self.pay(bill)
        doc = self.b.get_doc("Vendor Bill", bill)
        original = self.b.find("File")[0]
        self.assertFalse(api.bill_has_permission(doc, user="Administrator"))
        self.assertFalse(api.file_has_permission(original, user="finance@example.invalid"))
        for field in ("file_url", "content_hash"):
            alias = Document(self.b, doctype="File", file_name="unrelated.jpg", attached_to_doctype="Guest", attached_to_name="UNRELATED", **{field: original.get(field)})
            with self.subTest(field=field), self.assertRaises(PermissionDenied):
                api.protect_evidence(alias)
        for field, value in (("is_private", 0), ("attached_to_name", "OTHER"), ("owner", "finance@example.invalid")):
            changed = self.b.get_doc("File", original.name)
            changed[field] = value
            with self.subTest(field=field), self.assertRaises(PermissionDenied):
                api.protect_evidence(changed)
        for target in (doc, original):
            with self.assertRaises(PermissionDenied):
                api.protect_delete(target)
            with self.assertRaises(PermissionDenied):
                api.protect_rename(target)

    def test_evidence_endpoint_refuses_tampered_file_binding(self):
        bill = self.approved()
        self.pay(bill)
        doc = self.b.rows[("Vendor Bill", bill)]
        file = self.b.find("File")[0]
        for field, value in (("is_private", 0), ("attached_to_name", "OTHER"), ("attached_to_field", "other"), ("owner", "finance@example.invalid")):
            old = file[field]
            file[field] = value
            with self.subTest(field=field), self.assertRaises(PermissionDenied):
                api.evidence(bill, doc.payments[0].name)
            file[field] = old

    def test_finance_financial_permission_is_respected_and_self_approval_is_denied(self):
        bill = self.name(self.request())
        frappe.session.user = "finance-approver@example.invalid"
        frappe.get_roles.return_value = ["Finance"]
        self.b.permissions.discard("approve_bills")
        with self.assertRaises(PermissionDenied):
            api.approve(bill)
        self.b.permissions.add("approve_bills")
        self.assertEqual(api.approve(bill)["status"], "Approved")
        frappe.session.user = "requester@example.invalid"
        own = self.name(self.request(request_key="finance-self-key", source_reference="FINANCE-SELF"))
        with self.assertRaises(PermissionDenied):
            api.approve(own)

    def test_front_desk_work_order_approval_does_not_grant_financial_approval(self):
        bill = self.name(self.request())
        frappe.session.user = "frontdesk@example.invalid"
        frappe.get_roles.return_value = ["Front Desk"]
        self.b.permissions = {"view_payables", "approve_work_orders"}
        with self.assertRaises(PermissionDenied):
            api.approve(bill)
        self.assertEqual(self.b.rows[("Vendor Bill", bill)].status, "Awaiting Approval")

    def test_operational_roles_cannot_approve_even_with_accidental_financial_permission(self):
        bill = self.name(self.request())
        self.b.permissions.add("approve_bills")
        for role in ("Front Desk", "Office", "System Manager"):
            frappe.session.user = role.replace(" ", "-").lower() + "@example.invalid"
            frappe.get_roles.return_value = [role]
            with self.subTest(role=role), self.assertRaises(PermissionDenied):
                api.approve(bill)
            self.assertFalse(api.detail(bill)["can_approve"])
        self.assertEqual(self.b.rows[("Vendor Bill", bill)].status, "Awaiting Approval")

    def test_operational_roles_cannot_record_or_cancel_even_with_accidental_pay_permission(self):
        bill = self.approved()
        self.b.permissions.add("pay_bills")
        for role in ("Front Desk", "Office", "System Manager"):
            frappe.session.user = role.replace(" ", "-").lower() + "@example.invalid"
            frappe.get_roles.return_value = [role]
            with self.subTest(role=role, action="pay"), self.assertRaises(PermissionDenied):
                self.pay(bill)
            with self.subTest(role=role, action="cancel"), self.assertRaises(PermissionDenied):
                api.cancel(bill, "Synthetic operation role cancellation")
            detail = api.detail(bill)
            self.assertFalse(detail["can_pay"])
            self.assertFalse(detail["can_cancel"])
        self.assertEqual(self.b.rows[("Vendor Bill", bill)].payments, [])
        self.assertEqual(self.b.rows[("Vendor Bill", bill)].status, "Approved")
        self.assertEqual(self.b.find("File"), [])

    def test_finance_and_hotel_admin_can_approve_with_explicit_property(self):
        for index, role in enumerate(("Finance", "Hotel Admin")):
            frappe.session.user = "requester@example.invalid"
            frappe.get_roles.return_value = ["Finance"]
            bill = self.name(self.request(request_key=f"financial-role-{index}", source_reference=f"FINANCIAL-ROLE-{index}"))
            frappe.session.user = f"financial-approver-{index}@example.invalid"
            frappe.get_roles.return_value = [role]
            self.assertTrue(api.detail(bill)["can_approve"])
            self.assertEqual(api.approve(bill)["status"], "Approved")

    def test_every_role_including_it_requires_exact_property_grant_on_permissive_sites(self):
        # The ordinary guard may permit all properties on an older site. The
        # payout boundary must still fail closed for every identity.
        for role in ("Finance", "Hotel Admin", "Front Desk", "Office", "System Manager", "Administrator"):
            frappe.session.user = "Administrator" if role == "Administrator" else role.replace(" ", "-").lower() + "@example.invalid"
            frappe.get_roles.return_value = [role]
            with patch.object(authz, "restricted_properties", return_value=None):
                for scope in (set(), {"PROP-B"}):
                    self.b.scope = scope
                    with self.subTest(role=role, scope=scope), self.assertRaises(PermissionDenied):
                        self.request()
                    with self.subTest(role=role, boundary="scope", scope=scope), self.assertRaises(PermissionDenied):
                        api.assert_scope("PROP-A")
                self.b.scope = {"PROP-A"}
                self.assertEqual(api.assert_scope("PROP-A")["name"], "PROP-A")
        self.assertEqual(self.b.find("Vendor Bill"), [])

    def test_guest_folio_and_reservation_alias_cannot_create_two_refunds(self):
        self.b.rows[("Folio", "FOLIO-A")].reservation = "RES-A"
        self.request(recipient_type="Guest", source_doctype="Folio", source_name="FOLIO-A", reference_only=1)
        with self.assertRaises(ValueError):
            self.request(recipient_type="Guest", source_doctype="Reservation", source_name="RES-A", reference_only=1,
                         source_reference="ANOTHER-REFUND-DOCUMENT", request_key="alias-refund-key")
        self.assertEqual(len(self.b.find("Vendor Bill")), 1)

    def test_file_cleanup_is_registered_before_storage_can_fail(self):
        bill = self.approved()
        def failed_write(fname, content, **kwargs):
            self.assertEqual(len(self.b.rollback_callbacks), 1)
            self.b.disk[f"/private/files/{fname}"] = content
            raise ValueError("Synthetic insert failure after disk write")
        with patch.object(files, "save_file", side_effect=failed_write), self.assertRaises(ValueError):
            self.pay(bill)
        self.assertEqual(len(self.b.disk), 1)
        for callback in self.b.rollback_callbacks:
            callback()
        self.assertEqual(self.b.disk, {})
        self.assertEqual(self.b.rows[("Vendor Bill", bill)].payments, [])

    def test_payment_document_failure_leaves_no_orphan_after_rollback(self):
        bill = self.approved()
        original = Document.save
        def failed_save(doc, **kwargs):
            if doc.doctype == "Vendor Bill":
                raise ValueError("Synthetic bill save failure")
            return original(doc, **kwargs)
        with patch.object(Document, "save", new=failed_save), self.assertRaises(ValueError):
            self.pay(bill)
        self.assertEqual(len(self.b.find("File")), 1)
        for callback in self.b.rollback_callbacks:
            callback()
        self.assertEqual(self.b.find("File"), [])
        self.assertEqual(self.b.disk, {})
        self.assertEqual(self.b.rows[("Vendor Bill", bill)].payments, [])

    def test_hooks_and_schema_register_the_security_boundaries(self):
        hooks = load("manual_payout_hooks_synthetic", ROOT / "hooks.py")
        self.assertIn("kamra.manual_payout.bill_has_permission", hooks.has_permission["Vendor Bill"])
        self.assertEqual(hooks.has_permission["File"], "kamra.manual_payout.file_has_permission")
        for event in ("before_insert", "before_validate", "validate"):
            self.assertIn("kamra.manual_payout.protect_evidence", hooks.doc_events["File"][event])
        for doctype in ("File", "Vendor Bill"):
            self.assertIn("kamra.manual_payout.protect_delete", hooks.doc_events[doctype]["on_trash"])
            self.assertIn("kamra.manual_payout.protect_rename", hooks.doc_events[doctype]["before_rename"])
        schema = json.loads((ROOT / "kamra" / "doctype" / "vendor_bill" / "vendor_bill.json").read_text())
        fields = {field["fieldname"]: field for field in schema["fields"]}
        self.assertTrue(fields["request_key"]["unique"])
        self.assertEqual(fields["payments"]["options"], "Vendor Bill Payment")
        self.assertFalse(fields["vendor"].get("reqd"))
        permissions = {row["role"]: row for row in schema["permissions"]}
        self.assertEqual(permissions["Finance"].get("approve_bills"), 1)
        self.assertEqual(permissions["Hotel Admin"].get("approve_bills"), 1)
        controller = (ROOT / "kamra" / "doctype" / "vendor_bill" / "vendor_bill.py").read_text()
        self.assertIn("validate_manual_payout(self)", controller)

    def test_books_expense_and_payables_queries_exclude_reference_only_records(self):
        with patch.dict(sys.modules, MODULES):
            books = load("manual_payout_books_synthetic", ROOT / "books.py")
        with closing(sqlite3.connect(":memory:")) as database:
            database.execute("CREATE TABLE `tabVendor Bill` (name TEXT, property TEXT, is_manual_payout INTEGER, status TEXT, bill_date TEXT, expense_category TEXT, amount NUMERIC, tax_amount NUMERIC, total NUMERIC)")
            database.execute("CREATE TABLE `tabVendor Bill Payment` (parent TEXT, payment_date TEXT, amount NUMERIC)")
            database.executemany("INSERT INTO `tabVendor Bill` VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                ("REGULAR", "PROP-A", 0, "Approved", "2031-01-02", "Other", 100, 0, 100),
                ("MANUAL", "PROP-A", 1, "Approved", "2031-01-02", "Other", 900, 0, 900),
                ("OTHER-PROPERTY", "PROP-B", 0, "Approved", "2031-01-02", "Other", 5000, 0, 5000),
            ])
            database.executemany("INSERT INTO `tabVendor Bill Payment` VALUES (?, ?, ?)", [
                ("REGULAR", "2031-01-02", 20), ("MANUAL", "2031-01-02", 500), ("OTHER-PROPERTY", "2031-01-02", 1000),
            ])
            def sql(query, values=None, as_dict=False):
                # SQLite executes the production query. Only the DB-API
                # placeholder spelling changes; filters remain untouched.
                query = re.sub(r"%\(([^)]+)\)s", r":\1", query) if isinstance(values, dict) else query.replace("%s", "?")
                cursor = database.execute(query, values or ())
                result = cursor.fetchall()
                return [Row(zip([column[0] for column in cursor.description], row)) for row in result] if as_dict else result
            with patch.object(frappe.db, "sql", new=sql, create=True):
                rows = books._bills_in("PROP-A", "2031-01-01", "2031-01-03")
                self.assertEqual(rows, [dict(category="Other", amount=100, tax=0, bills=1)])
                self.assertEqual(books.payables_at("PROP-A", "2031-01-03"), 80)
        # The forecast has many unrelated stay dependencies; protect its
        # single Vendor Bill read as a static exclusion invariant here.
        source = (ROOT / "books.py").read_text()
        tree = ast.parse(source)
        forecast = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "cash_forecast")
        reads = [ast.get_source_segment(source, node) for node in ast.walk(forecast) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get_all"]
        bills = [read for read in reads if '"Vendor Bill"' in read]
        self.assertEqual(len(bills), 1)
        self.assertIn('"is_manual_payout": 0', bills[0])

    def test_legacy_ap_endpoints_refuse_manual_records(self):
        with patch.dict(sys.modules, MODULES):
            legacy = load("manual_payout_legacy_synthetic", ROOT / "payables.py")
        bill = self.name(self.request())
        for fn, args in ((legacy.approve_vendor_bill, {"bill": bill}),
                         (legacy.pay_vendor_bill, {"bill": bill, "amount": 1}),
                         (legacy.cancel_vendor_bill, {"bill": bill, "reason": "X"}),
                         (legacy.vendor_bill, {"bill": bill})):
            with self.subTest(endpoint=fn.__name__), self.assertRaises((ValueError, PermissionDenied)):
                fn(**args)


if __name__ == "__main__":
    unittest.main()
