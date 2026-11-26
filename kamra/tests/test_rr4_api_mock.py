"""Local RR4 API policy/security tests with synthetic records only.

Loads the real API, policy and storage guard against a small persistent Frappe
adapter. No bench, site, portal, credentials, workbook, network or real guest
data is used. This verifies service behaviour, not MariaDB locking or Frappe's
own permission implementation; those still need integration tests.
"""

from __future__ import annotations

import copy
import importlib.util
import inspect
import json
import sys
import types
import unittest
from contextlib import ExitStack
from datetime import date, datetime
from functools import wraps
from pathlib import Path
from unittest.mock import patch

PROP_A = "SYNTHETIC-RR4-PROPERTY-A"
PROP_B = "SYNTHETIC-RR4-PROPERTY-B"
STAY_A = "SYNTHETIC-RR4-STAY-A"
STAY_B = "SYNTHETIC-RR4-STAY-B"
ROOT = Path(__file__).resolve().parents[1]
REG = "RR4 Registration"
BATCH = "RR4 Export Batch"
SCHEDULE = "RR4 Schedule"


class ValidationError(Exception):
    pass


class PermissionError(Exception):
    pass


class RevisionError(Exception):
    pass


class Attr(dict):
    def __getattr__(self, key):
        return self.get(key)

    def __setattr__(self, key, value):
        self[key] = value


def plain(value):
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [plain(item) for item in value]
    return copy.deepcopy(value)


def attrs(value):
    if isinstance(value, dict):
        return Attr({key: attrs(item) for key, item in value.items()})
    if isinstance(value, list):
        return [attrs(item) for item in value]
    return value


class FakeDocument(Attr):
    def __init__(self, backend, values):
        super().__init__(attrs(copy.deepcopy(values)))
        object.__setattr__(self, "_backend", backend)

    def set(self, key, value):
        self[key] = value

    def insert(self, ignore_permissions=False):
        return self._backend.persist(self, new=True)

    def save(self, ignore_permissions=False):
        return self._backend.persist(self)

    def get_doc_before_save(self):
        snapshot = self._backend.records.get(self.doctype, {}).get(self.name)
        return FakeDocument(self._backend, snapshot) if snapshot else None

    def reload(self):
        snapshot = self._backend.records[self.doctype][self.name]
        self.clear()
        self.update(attrs(copy.deepcopy(snapshot)))
        return self


class FakeDB:
    def __init__(self, backend):
        self.backend = backend

    def get_value(self, doctype, key, field="name", **kwargs):
        rows = self.backend.find(doctype, key if isinstance(key, dict) else {"name": key})
        if not rows:
            return None
        if isinstance(field, (tuple, list)):
            values = {name: rows[0].get(name) for name in field}
            return attrs(values) if kwargs.get("as_dict") else tuple(values.values())
        return rows[0].get(field)

    def get_single_value(self, doctype, field):
        assert (doctype, field) == ("System Settings", "time_zone")
        return "UTC"

    def get_values(self, doctype, filters, fieldname, **kwargs):
        return [attrs({field: row.get(field) for field in fieldname})
                for row in self.backend.find(doctype, filters)]

    def set_value(self, doctype, name, field, value, **kwargs):
        self.backend.records[doctype][name][field] = value
        if doctype == "Stay Occupant":
            for res in self.backend.records.get("Reservation", {}).values():
                for occupant in res.get("occupants", []):
                    if occupant["name"] == name:
                        occupant[field] = value

    def sql(self, query, values, **kwargs):
        # The range query returns primary OR later-occupant arrivals. The
        # real service still performs its own per-person date filtering.
        if query.lstrip().startswith("SELECT DISTINCT r.name"):
            property, first, last, occupant_first, occupant_last = values
            assert (first, last) == (occupant_first, occupant_last)
            self.backend.range_queries.append(values)
            found = []
            for res in self.backend.records.get("Reservation", {}).values():
                if res["property"] != property or res["status"] not in ("Checked In", "Checked Out"):
                    continue
                arrivals = [res.get("actual_check_in")] + [row.get("arrived_at") for row in res.get("occupants", [])]
                if any(value and first <= self.backend.get_datetime(value) < last for value in arrivals):
                    found.append(Attr(name=res["name"]))
            return sorted(found, key=lambda row: row.name)[:2001]
        # Only the real service's read/row-lock statements are allowed.
        doctype = "Property" if "`tabProperty`" in query else "Reservation" if "`tabReservation`" in query else None
        if doctype is None or not query.startswith("SELECT name FROM ") or not query.endswith(" FOR UPDATE"):
            raise AssertionError("Unexpected SQL in local-only adapter")
        self.backend.locks.append((doctype, values[0]))
        return [(values[0],)] if values[0] in self.backend.records.get(doctype, {}) else []

    def table_exists(self, doctype):
        return doctype in self.backend.records


class LocalFrappe:
    """Persistent deep copies prevent a failed validation from writing by alias."""

    def __init__(self):
        self.records = {}
        self.sequence = 0
        self.locks = []
        self.range_queries = []
        self.audit = []
        self.now = datetime(2026, 11, 27, 8, 0)
        self.allowed = {PROP_A}
        self.permissions = {
            (REG, "view_register"), (REG, "edit_register"),
            (BATCH, "manage_batches"), (SCHEDULE, "configure_schedule"),
        }
        self.frappe = types.ModuleType("frappe")
        self.frappe.local = types.SimpleNamespace(response={}, rr4_write=False)
        self.frappe.session = types.SimpleNamespace(user="synthetic.manager@test.local")
        self.frappe.conf = {}
        self.frappe.ValidationError = ValidationError
        self.frappe.PermissionError = PermissionError
        self.frappe.TimestampMismatchError = RevisionError
        self.frappe._ = lambda message: message
        self.frappe.throw = self.throw
        self.frappe.parse_json = json.loads
        self.frappe.whitelist = lambda **kwargs: lambda fn: fn
        self.frappe.has_permission = lambda dt, permission, **kwargs: (dt, permission) in self.permissions
        self.frappe.get_doc = self.get_doc
        self.frappe.get_all = self.get_all
        self.frappe.db = FakeDB(self)

    @staticmethod
    def throw(message, kind=ValidationError):
        raise kind(message)

    @staticmethod
    def getdate(value):
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        return date.fromisoformat(str(value))

    @staticmethod
    def get_datetime(value):
        if isinstance(value, datetime):
            return value
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))

    @staticmethod
    def cint(value):
        try:
            return int(value or 0)
        except (ValueError, TypeError):
            return 0

    def assert_property_access(self, property):
        if property and property not in self.allowed:
            raise PermissionError("Synthetic property access refused")

    def require_perm(self, doctype, permission, scope=None):
        def decorate(fn):
            @wraps(fn)
            def guarded(*args, **kwargs):
                if (doctype, permission) not in self.permissions:
                    raise PermissionError("Synthetic capability refused")
                arguments = inspect.signature(fn).bind(*args, **kwargs).arguments
                for key, value in arguments.items():
                    if key == "property":
                        self.assert_property_access(value)
                    target = (scope or {}).get(key) or ("Reservation" if key == "reservation" else None)
                    if target and isinstance(value, str):
                        property = self.frappe.db.get_value(target, value, "property")
                        self.assert_property_access(property)
                return fn(*args, **kwargs)
            return guarded
        return decorate

    def load(self, name, filename):
        spec = importlib.util.spec_from_file_location(name, ROOT / filename)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module

    def install(self, stack):
        package = types.ModuleType("kamra")
        package.__path__ = [str(ROOT)]
        utils = types.ModuleType("frappe.utils")
        utils.cint, utils.getdate = self.cint, self.getdate
        utils.get_datetime, utils.now_datetime = self.get_datetime, lambda: self.now
        model = types.ModuleType("frappe.model")
        document = types.ModuleType("frappe.model.document")
        document.Document = type("Document", (), {})
        authz = types.ModuleType("kamra.authz")
        authz.assert_property_access, authz.require_perm = self.assert_property_access, self.require_perm
        localization = types.ModuleType("kamra.localization")
        localization.pack_for = lambda property: types.SimpleNamespace(RR4_REGISTER=True)
        savings = types.ModuleType("kamra.savings")
        savings.log_action = lambda *args, **kwargs: self.audit.append((args, kwargs))
        # patch.dict restores the entire original module mapping at cleanup:
        # no fake frappe/authz/model/policy survives into another test module.
        stack.enter_context(patch.dict(sys.modules, {
            "kamra": package, "frappe": self.frappe, "frappe.utils": utils,
            "frappe.model": model, "frappe.model.document": document,
            "kamra.authz": authz, "kamra.localization": localization,
            "kamra.savings": savings,
        }))
        self.models = self.load("kamra.rr4_models", "rr4_models.py")
        self.policy = self.load("kamra.rr4_policy", "rr4_policy.py")
        self.api = self.load("kamra.rr4", "rr4.py")
        return self.api

    @staticmethod
    def comparable(value):
        return value.isoformat() if isinstance(value, (date, datetime)) else value

    def matches(self, row, filters):
        for field, wanted in (filters or {}).items():
            got = row.get(field)
            if isinstance(wanted, (list, tuple)):
                operator, operand = wanted
                if operator == "in":
                    matched = got in operand
                elif operator == "is":
                    matched = bool(got) if operand == "set" else not got
                elif operator == "between":
                    low, high = map(self.comparable, operand)
                    matched = got is not None and low <= self.comparable(got) <= high
                elif operator == "<=":
                    matched = got is not None and self.comparable(got) <= self.comparable(operand)
                elif operator == ">=":
                    matched = got is not None and self.comparable(got) >= self.comparable(operand)
                else:
                    raise AssertionError("Unsupported fake filter")
            else:
                matched = self.comparable(got) == self.comparable(wanted)
            if not matched:
                return False
        return True

    def find(self, doctype, filters=None):
        return [copy.deepcopy(row) for row in self.records.get(doctype, {}).values() if self.matches(row, filters)]

    def get_all(self, doctype, filters=None, fields=None, pluck=None, limit_page_length=0, order_by=None, **kwargs):
        rows = self.find(doctype, filters)
        if order_by:
            key, direction = order_by.split()
            rows.sort(key=lambda row: self.comparable(row.get(key)) or "", reverse=direction == "desc")
        limit = limit_page_length or kwargs.get("limit")
        if limit:
            rows = rows[:limit]
        if pluck:
            return [row.get(pluck) for row in rows]
        return [attrs({key: row.get(key) for key in fields}) if fields else attrs(row) for row in rows]

    def get_doc(self, doctype, name=None, **kwargs):
        if isinstance(doctype, dict):
            values = dict(doctype)
            if values["doctype"] == REG:
                values = {"revision": 1, "state": "draft", "source_present": 1,
                          "pii_erased": 0, "correction_of_revision": None, **values}
            return FakeDocument(self, values)
        if name not in self.records.get(doctype, {}):
            raise ValidationError("Synthetic record not found")
        return FakeDocument(self, self.records[doctype][name])

    def persist(self, doc, new=False):
        if doc.doctype.startswith("RR4 "):
            guard = self.models.RR4ProtectedDocument
            if new:
                guard.before_insert(doc)
            guard.validate(doc)
            guard.before_save(doc)
        if not doc.name:
            self.sequence += 1
            doc.name = "SYNTHETIC-RECORD-%04d" % self.sequence
        doc.setdefault("creation", self.now)
        if doc.doctype == BATCH:
            child_store = self.records.setdefault("RR4 Batch Row", {})
            for name in [name for name, row in child_store.items() if row["parent"] == doc.name]:
                del child_store[name]
            for index, row in enumerate(doc.rows):
                row = attrs(row)
                row.setdefault("name", "%s-ROW-%d" % (doc.name, index))
                row.setdefault("reason_code", "")
                row["parent"] = doc.name
                doc.rows[index] = row
                child_store[row.name] = plain(row)
        if doc.doctype == REG:
            assert not any(r["registration_id"] == doc.registration_id and n != doc.name
                           for n, r in self.records.get(REG, {}).items()), "duplicate unique registration_id"
        self.records.setdefault(doc.doctype, {})[doc.name] = plain(doc)
        return doc

    def seed(self, doctype, name, **values):
        doc = self.get_doc({"doctype": doctype, "name": name, **values})
        self.persist(doc)
        if doctype == "Reservation":
            for row in values.get("occupants", []):
                self.records.setdefault("Stay Occupant", {})[row["name"]] = plain(row)
        return doc

    def registrations(self, reservation=STAY_A):
        return [self.get_doc(REG, row["name"]) for row in self.find(REG, {"reservation": reservation})]


class RR4APIMockTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.fake = LocalFrappe()
        self.api = self.fake.install(stack)
        for property, suffix in ((PROP_A, "A"), (PROP_B, "B")):
            self.fake.seed("Property", property)
            self.fake.seed("Room", "SYNTHETIC-ROOM-" + suffix, property=property, room_number="TEST-" + suffix)
            self.fake.seed("Guest", "SYNTHETIC-GUEST-" + suffix,
                           full_name="Synthetic Primary " + suffix, id_type="Passport",
                           id_number="SYNTHETIC-PASSPORT-" + suffix, nationality="Synthetic nationality",
                           address_line="Synthetic address")
            self.fake.seed("Reservation", STAY_A if suffix == "A" else STAY_B,
                           property=property, guest="SYNTHETIC-GUEST-" + suffix,
                           room="SYNTHETIC-ROOM-" + suffix, status="Checked In",
                           actual_check_in="2026-11-26 01:30:00", adults=40, children=20,
                           occupants=[])
        res = self.fake.get_doc("Reservation", STAY_A)
        res.occupants = attrs([
            {"name": "SYNTHETIC-OCCUPANT-1", "full_name": "Synthetic Co-guest",
             "arrived_at": "2026-11-26 02:00:00", "id_type": "Passport",
             "id_number": "SYNTHETIC-CO-PASSPORT", "nationality": "Synthetic nationality"},
            {"name": "SYNTHETIC-OCCUPANT-BLANK", "full_name": "", "arrived_at": "2026-11-26 02:00:00"},
            {"name": "SYNTHETIC-OCCUPANT-PLANNED", "full_name": "Synthetic Planned", "arrived_at": None},
            {"name": "SYNTHETIC-OCCUPANT-FUTURE", "full_name": "Synthetic Future", "arrived_at": "2026-12-26 02:00:00"},
        ])
        self.fake.seed("Reservation", STAY_A, **{key: plain(value) for key, value in res.items() if key not in {"name", "doctype"}})

    def sync(self):
        self.api.sync_reservation(STAY_A)
        return self.fake.registrations()

    def complete(self, reg):
        details = {
            "current_address": "Synthetic complete address", "current_country": "Synthetic country",
            "occupation": "Synthetic occupation", "arrived_from": "Synthetic origin",
            "arrived_from_country": "Synthetic origin country", "departing_to": "Synthetic destination",
            "departing_to_country": "Synthetic destination country",
        }
        self.api.save_registration(reg.name, reg.revision, details)
        return self.fake.get_doc(REG, reg.name)

    def prepare(self, regs=None):
        regs = regs or [self.complete(row) for row in self.sync()]
        return self.api.create_batch(PROP_A, "2026-11-26", "2026-11-26",
                                     [{"name": row.name, "revision": row.revision} for row in regs])

    def exported_fixture(self):
        # Only fixture setup models a future verified export. The real exporter
        # remains closed; this creates no file or production flag.
        batch = self.prepare()
        with self.fake.models.internal_write():
            doc = self.fake.get_doc(BATCH, batch["name"])
            doc.status = "exported"
            doc.exported_at = self.fake.now
            for row in doc.rows:
                reg = self.fake.get_doc(REG, row.registration)
                reg.state = "exported"
                reg.save(ignore_permissions=True)
            doc.save(ignore_permissions=True)
        return self.fake.get_doc(BATCH, batch["name"])

    def test_sync_requires_real_check_in(self):
        for status, actual in (("Confirmed", "2026-11-26 01:30:00"), ("Checked In", None)):
            res = self.fake.get_doc("Reservation", STAY_A)
            res.status, res.actual_check_in = status, actual
            res.save()
            with self.subTest(status=status, actual=actual), self.assertRaises(ValidationError):
                self.api.sync_reservation(STAY_A)
        self.assertEqual(self.fake.registrations(), [])

    def test_actual_people_only_not_booking_counts_blank_or_future_arrivals(self):
        result = self.api.sync_reservation(STAY_A)
        self.assertEqual((result["created"], result["actual_people"]), (2, 2))
        regs = self.fake.registrations()
        self.assertEqual({row.full_name for row in regs}, {"Synthetic Primary A", "Synthetic Co-guest"})
        self.assertIn(("Property", PROP_A), self.fake.locks)
        self.assertIn(("Reservation", STAY_A), self.fake.locks)
        self.assertEqual({row.check_in_date.isoformat() for row in regs}, {"2026-11-26"})

    def test_repeated_sync_preserves_explicit_details_and_stable_person_identity(self):
        regs = self.sync()
        before = {row.name: row.registration_id for row in regs}
        primary = next(row for row in regs if row.source_key.startswith("primary:"))
        self.api.save_registration(primary.name, 1, {"full_name": "Synthetic desk correction"})
        guest = self.fake.get_doc("Guest", "SYNTHETIC-GUEST-A")
        guest.full_name = "Synthetic shared profile change"
        guest.save()
        self.assertEqual(self.api.sync_reservation(STAY_A)["created"], 0)
        self.assertEqual({row.name: row.registration_id for row in self.fake.registrations()}, before)
        self.assertEqual(self.fake.get_doc(REG, primary.name).full_name, "Synthetic desk correction")

    def test_replacing_primary_guest_invalidates_old_source(self):
        regs = [self.complete(row) for row in self.sync()]
        old = next(row for row in regs if row.source_key.startswith("primary:"))
        self.fake.seed("Guest", "SYNTHETIC-REPLACEMENT", full_name="Synthetic Replacement",
                       id_type="Passport", id_number="SYNTHETIC-NEW-PASSPORT", nationality="Synthetic nationality")
        res = self.fake.get_doc("Reservation", STAY_A)
        res.guest = "SYNTHETIC-REPLACEMENT"
        res.save()
        self.assertEqual(self.api.sync_reservation(STAY_A)["created"], 1)
        row = self.api.get_registration(old.name)
        self.assertFalse(row["source_present"])
        self.assertIn("source_unavailable", {issue["code"] for issue in row["errors"]})
        with self.assertRaises(ValidationError):
            self.prepare([self.fake.get_doc(REG, old.name)])

    def test_source_arrival_correction_invalidates_then_refreshes_only_the_draft(self):
        primary = next(row for row in self.sync() if row.source_key.startswith("primary:"))
        primary = self.complete(primary)
        res = self.fake.get_doc("Reservation", STAY_A)
        res.actual_check_in = "2026-11-26 03:45:00"
        res.save()
        self.assertIn("source_unavailable", {item["code"] for item in self.api.get_registration(primary.name)["errors"]})
        with self.assertRaises(ValidationError):
            self.prepare([primary])
        self.api.sync_reservation(STAY_A)
        current = self.fake.get_doc(REG, primary.name)
        self.assertEqual(current.registration_id, primary.registration_id)
        self.assertEqual(current.revision, primary.revision + 1)
        self.assertEqual(current.check_in, "2026-11-26T10:45:00+07:00")
        self.assertEqual(current.current_address, primary.current_address)
        self.assertEqual(self.api.get_registration(current.name)["errors"], [])
        self.assertEqual(self.prepare([current])["status"], "draft")

    def test_missing_and_masked_fields_stay_visible_and_cannot_prepare(self):
        reg = self.sync()[0]
        row = self.api.get_registration(reg.name)
        self.assertIn("current_country", {issue["field"] for issue in row["errors"]})
        reg = self.complete(reg)
        self.api.save_registration(reg.name, reg.revision, {"identity_number": "****1234"})
        row = self.api.get_registration(reg.name)
        self.assertIn("identity_redacted_or_incomplete", {issue["code"] for issue in row["errors"]})
        with self.assertRaises(ValidationError):
            self.prepare([self.fake.get_doc(REG, reg.name)])

    def test_list_masks_id_and_sending_display_mask_does_not_destroy_retained_number(self):
        reg = self.sync()[0]
        shown = self.api.get_register(PROP_A, "2026-11-26", "2026-11-26")
        row = next(row for row in shown["rows"] if row["name"] == reg.name)
        self.assertNotEqual(row["identity_number"], reg.identity_number)
        self.assertEqual(row["current_address"], "")
        self.api.save_registration(reg.name, 1, {"identity_number": row["identity_number"]})
        self.assertEqual(self.fake.get_doc(REG, reg.name).identity_number, reg.identity_number)
        self.assertEqual(self.fake.frappe.local.response_headers["Cache-Control"], "no-store, private")

    def test_stale_revision_and_property_spoof_are_rejected_without_mutation(self):
        reg = self.sync()[0]
        self.api.save_registration(reg.name, 1, {"occupation": "Synthetic updated occupation"})
        with self.assertRaises(RevisionError):
            self.api.save_registration(reg.name, 1, {"occupation": "Synthetic stale change"})
        current = self.fake.get_doc(REG, reg.name)
        self.assertEqual(current.occupation, "Synthetic updated occupation")
        with self.assertRaises(ValidationError):
            self.api.save_registration(reg.name, current.revision, {"property": PROP_B})
        self.assertEqual(self.fake.get_doc(REG, reg.name).property, PROP_A)

    def test_capability_checks_do_not_let_desk_manage_or_viewer_edit(self):
        reg = self.sync()[0]
        self.fake.permissions = {(REG, "view_register"), (REG, "edit_register")}
        with self.assertRaises(PermissionError):
            self.prepare([reg])
        with self.assertRaises(PermissionError):
            self.api.save_schedule(PROP_A, 0, "weekly")
        self.fake.permissions = {(REG, "view_register")}
        with self.assertRaises(PermissionError):
            self.api.save_registration(reg.name, 1, {"occupation": "Synthetic forbidden edit"})

    def test_other_property_argument_and_batch_id_are_denied(self):
        self.fake.allowed.add(PROP_B)
        self.api.sync_reservation(STAY_B)
        foreign = self.complete(self.fake.registrations(STAY_B)[0])
        foreign_batch = self.api.create_batch(PROP_B, "2026-11-26", "2026-11-26",
                                              [{"name": foreign.name, "revision": foreign.revision}])
        self.fake.allowed = {PROP_A}
        for operation in (
            lambda: self.api.sync_reservation(STAY_B),
            lambda: self.api.get_register(PROP_B, "2026-11-26", "2026-11-26"),
            lambda: self.api.get_registration(foreign.name),
            lambda: self.prepare([foreign]),
            lambda: self.api.export_batch(foreign_batch["name"], 1),
            lambda: self.api.record_result(foreign_batch["name"], 1, [], True),
        ):
            with self.subTest(operation=operation), self.assertRaises(PermissionError):
                operation()

    def test_exact_prepare_is_idempotent_and_remains_a_draft(self):
        regs = [self.complete(row) for row in self.sync()]
        first = self.prepare(regs)
        again = self.prepare(list(reversed(regs)))
        self.assertEqual(first["name"], again["name"])
        self.assertEqual(len(self.fake.records[BATCH]), 1)
        self.assertEqual({row.state for row in self.fake.registrations()}, {"draft"})
        self.assertTrue(all(row["outcome"] == "pending" for row in first["rows"]))
        self.assertFalse(self.api.get_register(PROP_A, "2026-11-26", "2026-11-26")["export_gate"]["allowed"])

    def test_draft_edit_requires_a_new_prepared_snapshot(self):
        regs = [self.complete(row) for row in self.sync()]
        first = self.prepare(regs)
        self.api.save_registration(regs[0].name, regs[0].revision, {"occupation": "Synthetic revised occupation"})
        with self.assertRaises(RevisionError):
            self.prepare(regs)
        second = self.prepare([self.fake.get_doc(REG, row.name) for row in regs])
        self.assertNotEqual(first["name"], second["name"])

    def test_export_gate_cannot_be_opened_by_manager_or_site_flag(self):
        batch = self.prepare()
        self.fake.frappe.conf["rr4_export_enabled"] = True
        with patch.object(self.api, "export_gate", return_value={"enabled": True}):
            with self.assertRaises(ValidationError):
                self.api.export_batch(batch["name"], 1)
        self.assertEqual(self.fake.get_doc(BATCH, batch["name"]).status, "draft")
        self.assertEqual({row.state for row in self.fake.registrations()}, {"draft"})

    def test_accepted_exported_and_rejected_records_are_not_directly_editable(self):
        reg = self.sync()[0]
        for state in ("accepted", "exported", "rejected"):
            with self.fake.models.internal_write():
                current = self.fake.get_doc(REG, reg.name)
                current.state = state
                current.save(ignore_permissions=True)
            with self.subTest(state=state), self.assertRaises(ValidationError):
                self.api.save_registration(reg.name, 1, {"occupation": "Synthetic prohibited mutation"})
            if state != "rejected":
                with self.assertRaises(ValidationError):
                    self.api.create_correction(reg.name, 1)

    def test_prepared_draft_cannot_record_a_manager_result(self):
        batch = self.prepare()
        result = [{"registration": batch["rows"][0]["registration"], "outcome": "accepted"}]
        with self.assertRaises(ValidationError):
            self.api.record_result(batch["name"], 1, result, True)
        self.assertEqual(self.fake.get_doc(BATCH, batch["name"]).status, "draft")

    def test_exported_outcome_requires_explicit_attestation(self):
        batch = self.exported_fixture()
        result = [{"registration": batch.rows[0].registration, "outcome": "accepted"}]
        for evidence in (False, 0, "false", "yes", ""):
            with self.subTest(evidence=evidence), self.assertRaises(ValidationError):
                self.api.record_result(batch.name, 1, result, evidence)
        self.assertEqual(self.fake.get_doc(REG, batch.rows[0].registration).state, "exported")

    def test_exported_outcome_requires_the_exact_revision_and_snapshot(self):
        batch = self.exported_fixture()
        reg = self.fake.get_doc(REG, batch.rows[0].registration)
        with self.fake.models.internal_write():
            reg.full_name = "Synthetic mutation after export"
            reg.save(ignore_permissions=True)
        with self.assertRaises(ValidationError):
            self.api.record_result(batch.name, 1, [{"registration": reg.name, "outcome": "accepted"}], True)
        self.assertEqual(self.fake.get_doc(BATCH, batch.name).revision, 1)
        self.assertEqual(self.fake.get_doc(REG, reg.name).state, "exported")
        with self.assertRaises(RevisionError):
            self.api.record_result(batch.name, 999, [{"registration": reg.name, "outcome": "accepted"}], True)

    def test_invalid_mixed_outcomes_do_not_partially_apply(self):
        batch = self.exported_fixture()
        results = [
            {"registration": batch.rows[0].registration, "outcome": "accepted"},
            {"registration": batch.rows[1].registration, "outcome": "rejected", "reason_code": "Synthetic free text reason"},
        ]
        with self.assertRaises(ValidationError):
            self.api.record_result(batch.name, 1, results, True)
        self.assertTrue(all(row.state == "exported" for row in self.fake.registrations()))
        self.assertEqual(self.fake.get_doc(BATCH, batch.name).revision, 1)

    def test_partial_accept_reject_blocks_accepted_retry_and_requires_explicit_correction(self):
        batch = self.exported_fixture()
        accepted, rejected = batch.rows[0].registration, batch.rows[1].registration
        results = [{"registration": accepted, "outcome": "accepted"},
                   {"registration": rejected, "outcome": "rejected", "reason_code": "invalid_data"}]
        outcome = self.api.record_result(batch.name, 1, results, True)
        self.assertEqual((outcome["status"], outcome["revision"]), ("partial", 2))
        self.assertEqual(self.fake.get_doc(REG, accepted).state, "accepted")
        self.assertEqual(self.fake.get_doc(REG, rejected).state, "rejected")
        with self.assertRaises(RevisionError):
            self.api.record_result(batch.name, 1, results, True)
        same = self.api.record_result(batch.name, 2, results, True)
        self.assertEqual(same["revision"], 2)  # identical attestation is a no-op
        with self.assertRaises(ValidationError):
            self.api.record_result(batch.name, 2, [{"registration": accepted, "outcome": "rejected", "reason_code": "other"}], True)
        for name in (accepted, rejected):
            with self.assertRaises(ValidationError):
                self.prepare([self.fake.get_doc(REG, name)])
        correction = self.api.create_correction(rejected, 2)
        self.assertEqual((correction["revision"], correction["correction_of_revision"], correction["state"]), (3, 2, "draft"))
        with self.assertRaises(ValidationError):
            self.prepare([self.fake.get_doc(REG, rejected)])  # unchanged correction cannot retry
        self.api.save_registration(rejected, 3, {"occupation": "Synthetic corrected occupation"})
        new_batch = self.prepare([self.fake.get_doc(REG, rejected)])
        self.assertNotEqual(new_batch["name"], batch.name)
        historical = self.api.get_register(PROP_A, "2026-11-26", "2026-11-26")["batches"]
        old = next(item for item in historical if item["name"] == batch.name)
        old_row = next(item for item in old["rows"] if item["registration"] == rejected)
        self.assertTrue(old_row["details_changed"])
        self.assertEqual(old_row["room"], "")

    def test_source_reversal_prevents_acceptance_of_an_exported_row(self):
        batch = self.exported_fixture()
        res = self.fake.get_doc("Reservation", STAY_A)
        res.status, res.actual_check_in = "Confirmed", None
        res.save()
        with self.assertRaises(ValidationError):
            self.api.record_result(batch.name, 1, [{"registration": batch.rows[0].registration, "outcome": "accepted"}], True)

    def test_twenty_four_hour_recording_and_weekly_delivery_remain_separate(self):
        reg = self.sync()[0]
        self.assertEqual(reg.completion_due_at, "2026-11-27T08:30:00+07:00")
        register = self.api.get_register(PROP_A, "2026-11-26", "2026-11-26")
        self.assertEqual(register["schedule"]["mode"], "weekly")
        self.assertIsNone(register["schedule"]["due_at"])
        due = "2026-12-15T13:45:00+07:00"
        schedule = self.api.save_schedule(PROP_A, 0, "registrar", "Synthetic registrar instruction", due)
        self.assertEqual((schedule["mode"], schedule["due_at"], schedule["revision"]), ("registrar", due, 1))
        self.assertEqual(self.fake.get_doc(REG, reg.name).completion_due_at, reg.completion_due_at)
        with self.assertRaises(RevisionError):
            self.api.save_schedule(PROP_A, 0, "weekly")

    def test_raw_model_writes_are_guarded_even_for_manager_and_restore_flag(self):
        guard = self.fake.models.RR4ProtectedDocument()
        for method in ("before_insert", "validate", "before_save", "on_trash"):
            with self.subTest(method=method), self.assertRaises(PermissionError):
                getattr(guard, method)()
        reg = self.sync()[0]
        reg.full_name = "Synthetic generic REST attempt"
        with self.assertRaises(PermissionError):
            reg.save(ignore_permissions=True)
        with self.fake.models.internal_write():
            with self.fake.models.internal_write():
                guard.validate()
            self.assertTrue(self.fake.frappe.local.rr4_write)
        self.assertFalse(self.fake.frappe.local.rr4_write)
        with self.assertRaises(RuntimeError):
            with self.fake.models.internal_write():
                raise RuntimeError("Synthetic exception")
        self.assertFalse(self.fake.frappe.local.rr4_write)

    def test_source_owned_room_and_arrival_cannot_be_spoofed_in_a_draft_edit(self):
        reg = self.sync()[0]
        for values in ({"room": "SYNTHETIC-OTHER-ROOM"},
                       {"check_in": "2026-01-01T00:00:00+07:00"}):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                self.api.save_registration(reg.name, reg.revision, values)
        current = self.fake.get_doc(REG, reg.name)
        self.assertEqual((current.room, current.check_in), (reg.room, reg.check_in))

    def test_erasure_does_not_revive_personal_data_or_requeue_accepted_people(self):
        batch = self.exported_fixture()
        results = [{"registration": row.registration, "outcome": "accepted"} for row in batch.rows]
        self.assertEqual(self.api.record_result(batch.name, 1, results, True)["status"], "accepted")
        self.api.scrub_reservation(STAY_A)
        regs = self.fake.registrations()
        self.assertTrue(all(row.pii_erased and row.state == "accepted" for row in regs))
        self.assertTrue(all(not row.identity_number and not row.full_name for row in regs))
        self.assertEqual(self.api.sync_reservation(STAY_A)["created"], 0)
        self.assertTrue(all(not row.identity_number and not row.full_name for row in self.fake.registrations()))
        for reg in regs:
            with self.assertRaises(ValidationError):
                self.prepare([reg])

    def test_duplicate_or_unknown_result_cannot_change_any_exported_row(self):
        batch = self.exported_fixture()
        result = {"registration": batch.rows[0].registration, "outcome": "accepted"}
        for results in ([result, result],
                        [result, {"registration": "SYNTHETIC-UNLINKED", "outcome": "accepted"}]):
            with self.subTest(results=results), self.assertRaises(ValidationError):
                self.api.record_result(batch.name, 1, results, True)
            self.assertTrue(all(row.state == "exported" for row in self.fake.registrations()))
            self.assertEqual(self.fake.get_doc(BATCH, batch.name).revision, 1)

    def test_historical_discarded_stay_never_recopies_refilled_guest_identity(self):
        for flagged, retention in ((True, "Retain"), (False, "Verify & Discard")):
            with self.subTest(flagged=flagged, retention=retention):
                self.fake.records.pop(REG, None)
                res = self.fake.get_doc("Reservation", STAY_A)
                res.status = "Checked Out"
                res.id_document_discarded = int(flagged)
                res.save()
                self.fake.records["Property"][PROP_A]["id_retention"] = retention
                self.assertEqual(self.api.sync_reservation(STAY_A)["created"], 2)
                regs = self.fake.registrations()
                self.assertTrue(all(row.pii_erased for row in regs))
                self.assertTrue(all(not row.identity_number and not row.full_name for row in regs))
                self.assertTrue(all(row.room and row.check_in for row in regs))
                for row in regs:
                    with self.assertRaises(ValidationError):
                        self.api.save_registration(row.name, row.revision, {"full_name": "Synthetic refill"})

    def test_new_reservation_cannot_inject_even_one_durable_person_key(self):
        doc = self.fake.get_doc({"doctype": "Reservation", "name": "SYNTHETIC-NEW-STAY",
                                 "occupants": [{"full_name": "Synthetic new guest",
                                                "rr4_registration_key": "synthetic-untrusted-key"}]})
        with self.assertRaises(ValidationError):
            self.api.protect_source_history(doc)
        doc.occupants[0].rr4_registration_key = ""
        self.api.protect_source_history(doc)

    def test_exported_occupant_key_cannot_be_transferred_to_another_person(self):
        self.exported_fixture()
        doc = self.fake.get_doc("Reservation", STAY_A)
        occupant = next(row for row in doc.occupants if row.full_name == "Synthetic Co-guest")
        occupant.full_name = "Synthetic replacement person"
        with self.assertRaises(ValidationError):
            self.api.protect_source_history(doc)

    def test_raw_read_hooks_deny_personal_records_even_for_administrator(self):
        guard = self.fake.models
        self.assertEqual(guard.no_public_query(user="Administrator", doctype=REG), "1=0")
        self.assertFalse(guard.no_public_access(Attr(doctype=REG, name="SYNTHETIC-ID"), user="Administrator"))
        with guard.internal_write():
            self.assertFalse(guard.no_public_access(Attr(doctype=REG, name="SYNTHETIC-ID"), user="Administrator"))

    def test_date_range_can_find_a_late_occupant_without_registering_the_earlier_primary(self):
        res = self.fake.get_doc("Reservation", STAY_A)
        res.actual_check_in = "2026-11-20 01:30:00"
        res.save()
        result = self.api.sync_range(PROP_A, "2026-11-26", "2026-11-26")
        self.assertEqual((result["reservations"], result["created"]), (1, 1))
        self.assertEqual([reg.full_name for reg in self.fake.registrations()], ["Synthetic Co-guest"])
        self.assertEqual(self.fake.range_queries[-1][1:3],
                         (datetime(2026, 11, 25, 17, 0), datetime(2026, 11, 26, 17, 0)))
        self.assertEqual(self.api.sync_range(PROP_A, "2026-11-26", "2026-11-26")["created"], 0)

    def test_source_history_preserves_exported_occupant_keys_and_allows_departure(self):
        self.exported_fixture()
        res = self.fake.get_doc("Reservation", STAY_A)
        current = next(row for row in res.occupants if row.full_name == "Synthetic Co-guest")
        res.occupants = [row for row in res.occupants if row.name != current.name]
        with self.assertRaises(ValidationError):
            self.api.protect_source_history(res)
        res = self.fake.get_doc("Reservation", STAY_A)
        next(row for row in res.occupants if row.name == current.name).left_at = "2026-11-27 03:00:00"
        self.api.protect_source_history(res)
        duplicate = attrs(plain(current))
        duplicate.name = "SYNTHETIC-DUPLICATE-KEY"
        res.occupants.append(duplicate)
        with self.assertRaises(ValidationError):
            self.api.protect_source_history(res)
        res = self.fake.get_doc("Reservation", STAY_A)
        res.occupants.append(Attr(name="SYNTHETIC-INJECTED", full_name="Synthetic Injected",
                                  rr4_registration_key="synthetic-injected-registration-key"))
        with self.assertRaises(ValidationError):
            self.api.protect_source_history(res)

    def test_audit_logs_never_contain_personal_field_values(self):
        regs = [self.complete(row) for row in self.sync()]
        self.prepare(regs)
        log = repr(self.fake.audit)
        for reg in regs:
            self.assertNotIn(reg.full_name, log)
            self.assertNotIn(reg.identity_number, log)
            self.assertNotIn(reg.current_address, log)


if __name__ == "__main__":
    unittest.main()
