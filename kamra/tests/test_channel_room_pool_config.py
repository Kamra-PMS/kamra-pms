"""Offline allocation configuration security regressions.

Runs production authz/tenant/config/pool/lock code against an in-memory Frappe
boundary. No installed Frappe, database, credentials, provider or network calls.
This proves decision paths and requested lock order, not MariaDB concurrency.
Run: python -B -m unittest kamra.tests.test_channel_room_pool_config -v
"""

import copy
import importlib.util
import json
import sys
import types
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
CONNECTION = "Channel Manager Connection"
EXPLICIT = "Explicit Daily Rooms"
LEGACY = "Legacy Room Type"
PROP = "SYNTHETIC-PROPERTY"
OTHER = "SYNTHETIC-OTHER-PROPERTY"
CONN = "SYNTHETIC-CONNECTION"


class D(dict):
    def __getattr__(self, key):
        return self.get(key)

    def __setattr__(self, key, value):
        self[key] = value


class ValidationError(Exception):
    pass


class PermissionError(Exception):
    pass


class InventoryRefused(ValidationError):
    pass


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Doc(D):
    def __init__(self, fixture, values, new=False):
        super().__init__(copy.deepcopy(values))
        object.__setattr__(self, "fixture", fixture)
        object.__setattr__(self, "new", new)

    def is_new(self):
        return self.new

    def get_doc_before_save(self):
        values = self.fixture.tables.get(self.doctype, {}).get(self.name)
        return Doc(self.fixture, values) if values and not self.new else None

    def reload(self):
        self.fixture.events.append(("reload", self.doctype, self.name))
        values = copy.deepcopy(self.fixture.tables[self.doctype][self.name])
        self.clear()
        self.update(values)
        return self

    def set(self, key, value):
        self[key] = copy.deepcopy(value)

    def save(self):
        self.fixture.events.append(("save", self.doctype, self.name))
        self.fixture.tenant.validate_connection(self)
        self.fixture.config.validate_connection_config(self)
        self.modified = str(int(self.modified) + 1)
        self.fixture.tables[self.doctype][self.name] = D(copy.deepcopy(dict(self)))
        return self

    def get_password(self, *args, **kwargs):
        raise AssertionError("Synthetic configuration must never read credentials")


class ConfigFixture(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.roles = ["System Manager"]
        self.allowed = {PROP}
        self.configure = True
        self.tables = {
            "PMS Company": {"SYNTHETIC-COMPANY": D(name="SYNTHETIC-COMPANY", disabled=0)},
            "Property": {PROP: D(name=PROP, company="SYNTHETIC-COMPANY", disabled=0),
                         OTHER: D(name=OTHER, company="SYNTHETIC-COMPANY", disabled=0)},
            "Room Type": {"SYNTHETIC-DAILY": D(name="SYNTHETIC-DAILY", property=PROP,
                disabled=0, room_category="Room", overbooking_pct=0)},
            "Room": {"SYNTHETIC-D1": D(name="SYNTHETIC-D1", property=PROP, room_number="101",
                room_type="SYNTHETIC-DAILY", rental_mode="Daily"),
                "SYNTHETIC-M1": D(name="SYNTHETIC-M1", property=PROP, room_number="102",
                room_type="SYNTHETIC-DAILY", rental_mode="Monthly")},
            CONNECTION: {CONN: D(doctype=CONNECTION, name=CONN, company="SYNTHETIC-COMPANY",
                property=PROP, provider="Beds24", external_property_id="42", modified="1",
                inventory_scope=LEGACY, daily_room_allocations=[], active=0,
                beds24_inbound_enabled=0, beds24_inventory_verified=1)},
            "Channel Room Mapping": {"SYNTHETIC-MAP": D(name="SYNTHETIC-MAP", connection=CONN,
                room_type="SYNTHETIC-DAILY", external_room_id="101")},
        }
        self.state = D(overbooking_pct=0,
            types={"SYNTHETIC-DAILY": self.tables["Room Type"]["SYNTHETIC-DAILY"]},
            rooms=copy.deepcopy(self.tables["Room"]), units={}, links=[], groups=[], group_blocks=[])
        frappe = types.ModuleType("frappe")
        frappe.PermissionError, frappe.ValidationError = PermissionError, ValidationError
        frappe._dict = D
        frappe._ = lambda text: text
        frappe.session = D(user="synthetic-it@example.invalid")
        frappe.local = D()
        frappe.conf = {}
        frappe.throw = self.throw
        frappe.get_roles = lambda *args: list(self.roles)
        frappe.has_permission = Mock(side_effect=lambda *a, **kw: self.configure)
        frappe.get_meta = lambda dt: D(permissions=[D(role="System Manager", configure=1, permlevel=0)])
        frappe.whitelist = lambda *args, **kwargs: lambda fn: fn
        frappe.parse_json = json.loads
        frappe.get_doc = self.get_doc
        frappe.get_all = self.get_all
        frappe.delete_doc = Mock(side_effect=self.delete_doc)
        frappe.db = D(get_value=self.get_value, exists=self.exists, sql=self.sql,
                      has_column=lambda *args: True, set_value=Mock(),
                      get_column_index=self.get_column_index)
        utils = types.ModuleType("frappe.utils")
        utils.cint = lambda value: int(value or 0)
        utils.add_to_date = Mock(side_effect=AssertionError("Unexpected date mutation"))
        utils.now_datetime = lambda: datetime(2026, 11, 28, 12)
        utils.nowdate = lambda: "2026-11-28"
        utils.getdate = lambda value: value if isinstance(value, date) else date.fromisoformat(value)
        occupancy = types.ModuleType("kamra.occupancy")
        occupancy.InventoryRefused = InventoryRefused
        occupancy._snapshot = Mock(side_effect=lambda *args: copy.deepcopy(self.state))
        occupancy._consumed_rooms = Mock(side_effect=AssertionError("Unexpected occupancy calculation"))
        occupancy._period = Mock(side_effect=AssertionError("Unexpected occupancy calculation"))
        self.frappe = frappe
        self.modules = patch.dict(sys.modules, {"frappe": frappe, "frappe.utils": utils,
                                               "kamra.occupancy": occupancy})
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.authz = load("synthetic_pool_authz", "authz.py")
        self.authz.restricted_properties = lambda *args: self.allowed
        self.tenant = load("synthetic_pool_tenant", "beds24_tenant.py")
        self.lock = load("synthetic_pool_lock", "inventory_lock.py")
        self.dependencies = patch.dict(sys.modules, {
            "kamra.authz": self.authz, "kamra.beds24_tenant": self.tenant,
            "kamra.inventory_lock": self.lock,
        })
        self.dependencies.start()
        self.addCleanup(self.dependencies.stop)
        self.pool = load("synthetic_pool_members", "channel_room_pool.py")
        self.pool_module = patch.dict(sys.modules, {"kamra.channel_room_pool": self.pool})
        self.pool_module.start()
        self.addCleanup(self.pool_module.stop)
        self.config = load("synthetic_pool_config", "channel_room_pool_config.py")
        stored = self.tables[CONNECTION][CONN]
        stored.beds24_scope_binding = self.tenant._seal(stored)
        for row in self.tables[CONNECTION].values():
            row.beds24_target_key = self.tenant.allocation_target_key(row.external_property_id)

    @staticmethod
    def throw(message, exc=None, **kwargs):
        raise (exc or ValidationError)(message)

    def get_doc(self, doctype, name, for_update=False):
        self.events.append(("current_doc" if for_update else "read_doc", doctype, name))
        return Doc(self, self.tables[doctype][name])

    @staticmethod
    def matches(row, filters):
        if isinstance(filters, str):
            return row.get("name") == filters
        for key, expected in (filters or {}).items():
            if isinstance(expected, (list, tuple)):
                op, value = expected
                if op == "in" and row.get(key) not in value:
                    return False
                if op == "!=" and row.get(key) == value:
                    return False
            elif row.get(key) != expected:
                return False
        return True

    def get_value(self, doctype, name, fields=None, as_dict=False, for_update=False, **kwargs):
        self.events.append(("lock" if for_update else "read", doctype, name))
        rows = self.tables.get(doctype, {})
        row = rows.get(name) if isinstance(name, str) else next(
            (r for r in rows.values() if self.matches(r, name)), None)
        if row is None:
            return None
        if isinstance(fields, (list, tuple)):
            result = D({key: row.get(key) for key in fields})
            return result if as_dict else tuple(result.values())
        return row.get(fields or "name")

    def exists(self, doctype, filters):
        self.events.append(("exists", doctype, copy.deepcopy(filters)))
        if doctype == "DocType":
            return filters in ("Apartment Lease", "Room Block")
        return next((r.get("name") for r in self.tables.get(doctype, {}).values()
                     if self.matches(r, filters)), None)

    def get_all(self, doctype, filters=None, fields=None, pluck=None, **kwargs):
        rows = [copy.deepcopy(r) for r in self.tables.get(doctype, {}).values()
                if self.matches(r, filters)]
        return [r.get(pluck) for r in rows] if pluck else rows

    def delete_doc(self, doctype, name, **kwargs):
        self.events.append(("delete", doctype, name))
        self.tables.get(doctype, {}).pop(name, None)

    def get_column_index(self, table, field, unique=False):
        self.events.append(("index", table, field))
        if table != "tabChannel Manager Connection" or field != "beds24_target_key" or unique:
            raise AssertionError("Unexpected index request in synthetic configuration")
        return D(Key_name="beds24_target_key")

    def sql(self, query, values=None, as_dict=False):
        self.events.append(("sql", " ".join(query.split()), values))
        if "FROM `tabChannel Room Mapping`" in query:
            rows = self.get_all("Channel Room Mapping", {"connection": values[0]})
            return [r for r in rows if len(values) == 1 or r.name != values[1]]
        if "FROM `tabChannel ARI State`" in query:
            return [(r.name,) for r in self.get_all("Channel ARI State", {"connection": values[0]})]
        if "FROM `tabChannel Manager Connection`" in query and "FORCE INDEX" in query:
            self.assertIn("WHERE beds24_target_key=%s", query)
            self.assertNotIn("REGEXP_REPLACE", query)
            self.assertNotIn("CAST(", query)
            return [copy.deepcopy(r) for r in self.tables[CONNECTION].values()
                    if r.get("beds24_target_key") == values[0]]
        if "FROM `tabChannel Manager Connection`" in query:
            prop, mode = values
            return [(r.name,) for r in self.tables[CONNECTION].values()
                    if r.property == prop and r.inventory_scope == mode]
        if "FROM `tabChannel Daily Room Allocation` a" in query and "room_type=%s" in query:
            return [("SYNTHETIC-ALLOCATION",) for conn in self.tables[CONNECTION].values()
                    for row in conn.daily_room_allocations if row["room_type"] == values[0]]
        if "INNER JOIN `tabChannel Manager Connection`" in query:
            rooms, own = values
            return [D(room=row["room"]) for name, conn in self.tables[CONNECTION].items()
                if name != own and conn.inventory_scope == EXPLICIT
                for row in conn.daily_room_allocations if row["room"] in rooms]
        if "FROM `tabApartment Lease`" in query:
            prop, rooms = values
            return [r for r in self.tables.get("Apartment Lease", {}).values()
                if r.property == prop and r.room in rooms and r.status in ("Active", "Handover Pending")]
        if "FROM `tabRoom Block`" in query:
            prop, rooms = values
            return [r for r in self.tables.get("Room Block", {}).values()
                if r.property == prop and r.room in rooms and r.block_status == "Active" and r.apartment_lease]
        raise AssertionError("Unexpected SQL; no real database is available")

    def stored(self):
        return self.tables[CONNECTION][CONN]

    def revision(self):
        return self.config._revision(self.stored())

    def rows(self, room="SYNTHETIC-D1"):
        return [{"room_type": "SYNTHETIC-DAILY", "room": room}]

    def save(self, **kwargs):
        args = dict(connection=CONN, scope=EXPLICIT, allocations=self.rows(), expected_revision=self.revision())
        args.update(kwargs)
        return self.config.save_config(**args)

    def explicit(self):
        self.stored().update(inventory_scope=EXPLICIT, daily_room_allocations=self.rows())

    def add_pending(self, doctype, status=None, **values):
        row = D(name="SYNTHETIC-QUEUE", connection=CONN, **values)
        if status is not None:
            row.status = status
        self.tables.setdefault(doctype, {})[row.name] = row


class TestConfigurationAuthorization(ConfigFixture):
    def test_real_decorators_require_configure_permission_even_for_it(self):
        self.configure = False
        for endpoint in (lambda: self.config.get_config(CONN), self.save):
            with self.assertRaises(PermissionError):
                endpoint()
        self.assertFalse(any(e[0] == "read_doc" for e in self.events))

    def test_business_roles_cannot_configure_even_with_custom_configure_permission(self):
        for role in ("Hotel Admin", "Finance", "Front Desk", "Guest"):
            self.roles = [role]
            with self.subTest(role=role), self.assertRaisesRegex(PermissionError, "administrator"):
                self.save()

    def test_explicit_property_restriction_is_checked_for_it_read_and_write(self):
        self.allowed = {OTHER}
        for endpoint in (lambda: self.config.get_config(CONN), self.save):
            with self.assertRaisesRegex(PermissionError, "access"):
                endpoint()
        self.assertFalse(any(e[0] == "save" for e in self.events))

    def test_real_tenant_binding_check_cannot_be_replaced_by_configure_permission(self):
        self.stored().beds24_scope_binding = "tampered"
        for endpoint in (lambda: self.config.get_config(CONN), self.save):
            with self.assertRaisesRegex(PermissionError, "securely scoped"):
                endpoint()

    def test_disabled_or_mismatched_property_denies_before_write(self):
        for values in (D(disabled=1), D(company="WRONG-COMPANY")):
            original = copy.deepcopy(self.tables["Property"][PROP])
            self.tables["Property"][PROP].update(values)
            with self.subTest(values=values), self.assertRaises(PermissionError):
                self.save()
            self.tables["Property"][PROP] = original

    def test_read_only_view_excludes_credentials_and_marks_monthly_ineligible(self):
        view = self.config.get_config(CONN)
        self.assertEqual(set(view), {"connection", "property", "scope", "revision", "can_manage",
            "editable", "blocked_reasons", "candidates", "allocations"})
        self.assertEqual([(r.name, r["eligible"]) for r in map(D, view["candidates"])],
                         [("SYNTHETIC-D1", True), ("SYNTHETIC-M1", False)])
        self.assertNotIn("api_key", json.dumps(view))
        self.assertFalse(any(e[0] == "save" for e in self.events))


class TestConfigurationValidation(ConfigFixture):
    def test_success_persists_only_membership_and_invalidates_verified_state(self):
        view = self.save(allocations=json.dumps(self.rows()))
        self.assertEqual(view["scope"], EXPLICIT)
        self.assertEqual(view["allocations"], self.rows())
        self.assertEqual(self.stored().beds24_inventory_verified, 0)
        self.assertEqual(self.stored().active, 0)
        self.assertEqual(self.stored().beds24_inbound_enabled, 0)
        self.frappe.delete_doc.assert_not_called()

    def test_stale_revision_refuses_before_mutating_or_clearing_ari(self):
        self.add_pending("Channel ARI State")
        with self.assertRaisesRegex(ValidationError, "Reload"):
            self.save(expected_revision="stale")
        self.assertEqual(self.stored().inventory_scope, LEGACY)
        self.assertEqual(len(self.tables["Channel ARI State"]), 1)
        self.assertFalse(any(e[0] == "save" for e in self.events))

    def test_revision_is_rechecked_after_current_document_read(self):
        original = self.get_doc
        def racing_read(dt, name, for_update=False):
            if for_update:
                self.stored().modified = "2"
            return original(dt, name, for_update=for_update)
        with patch.object(self.frappe, "get_doc", racing_read), self.assertRaisesRegex(ValidationError, "Reload"):
            self.save()

    def test_tenant_binding_is_rechecked_after_current_document_read(self):
        original = self.get_doc
        def racing_read(dt, name, for_update=False):
            if for_update:
                self.stored().beds24_scope_binding = "tampered-after-initial-read"
            return original(dt, name, for_update=for_update)
        with patch.object(self.frappe, "get_doc", racing_read), self.assertRaises(PermissionError):
            self.save()
        self.assertFalse(any(e[0] == "save" for e in self.events))

    def test_child_membership_change_invalidates_revision_even_with_same_modified(self):
        initial = self.revision()
        self.stored().daily_room_allocations = self.rows()
        with self.assertRaisesRegex(ValidationError, "Reload"):
            self.save(expected_revision=initial)

    def test_top_level_field_injection_is_not_an_endpoint_parameter(self):
        with self.assertRaises(TypeError):
            self.config.save_config(connection=CONN, scope=EXPLICIT, allocations=self.rows(),
                                    expected_revision=self.revision(), active=1)
        self.assertEqual(self.stored().active, 0)
        self.assertFalse(any(e[0] == "save" for e in self.events))

    def test_invalid_scope_and_legacy_child_injection_refuse(self):
        for mode in ("", "Monthly", None, LEGACY):
            with self.subTest(mode=mode), self.assertRaises(ValidationError):
                self.save(scope=mode)

    def test_unexpected_row_keys_never_reach_document_save(self):
        for key in ("name", "parent", "parenttype", "doctype", "idx", "active", "__islocal", "api_key"):
            row = dict(self.rows()[0], **{key: "INJECTED"})
            with self.subTest(key=key), self.assertRaisesRegex(ValidationError, "only room_type and room"):
                self.save(allocations=[row])
        self.assertFalse(any(e[0] == "save" for e in self.events))

    def test_invalid_shapes_types_and_size_refuse(self):
        for rows in (None, {}, "{}", [None], ["room"], [{}], [{"room_type": [], "room": "D1"}],
                     [{"room_type": "SYNTHETIC-DAILY", "room": " "}], self.rows() * 501):
            with self.subTest(rows=str(rows)[:80]), self.assertRaises(ValidationError):
                self.save(allocations=rows)

    def test_daily_classification_and_unique_membership_are_real_pool_guards(self):
        for rows in ([], self.rows("SYNTHETIC-M1"), self.rows() * 2,
                     [{"room_type": "FOREIGN-TYPE", "room": "SYNTHETIC-D1"}]):
            with self.subTest(rows=rows), self.assertRaises(ValidationError):
                self.save(allocations=rows)

    def test_cross_property_room_and_disabled_type_refuse(self):
        self.tables["Room"]["SYNTHETIC-D1"].property = OTHER
        with self.assertRaises(ValidationError):
            self.save()
        self.tables["Room"]["SYNTHETIC-D1"].property = PROP
        self.tables["Room Type"]["SYNTHETIC-DAILY"].disabled = 1
        with self.assertRaises(ValidationError):
            self.save()

    def test_mapping_is_required_and_room_cannot_belong_to_second_pool(self):
        mapping = self.tables.pop("Channel Room Mapping")
        with self.assertRaisesRegex(ValidationError, "existing channel room mapping"):
            self.save()
        self.tables["Channel Room Mapping"] = mapping
        self.tables[CONNECTION]["SYNTHETIC-SECOND"] = D(name="SYNTHETIC-SECOND", property=PROP,
            inventory_scope=EXPLICIT, daily_room_allocations=self.rows())
        with self.assertRaisesRegex(ValidationError, "two independent"):
            self.save()

    def test_opt_in_refuses_remote_target_already_bound_to_inactive_legacy_connection(self):
        other = D(copy.deepcopy(self.stored()))
        other.update(name="SYNTHETIC-OTHER-CONNECTION", property=OTHER,
                     external_property_id="00042", active=0, inventory_scope=LEGACY)
        other.beds24_target_key = self.tenant.allocation_target_key(other.external_property_id)
        self.tables[CONNECTION][other.name] = other
        with self.assertRaises(self.tenant.AllocationTargetConflict):
            self.save()
        self.assertEqual(self.stored().inventory_scope, LEGACY)
        self.assertEqual(self.stored().daily_room_allocations, [])
        self.assertEqual(self.stored().beds24_inventory_verified, 1)
        self.frappe.delete_doc.assert_not_called()

    def test_all_legacy_duplicate_targets_keep_unchanged_config_behavior(self):
        other = D(copy.deepcopy(self.stored()))
        other.update(name="SYNTHETIC-OTHER-CONNECTION", external_property_id="00042")
        other.beds24_target_key = self.tenant.allocation_target_key(other.external_property_id)
        self.tables[CONNECTION][other.name] = other
        doc = self.get_doc(CONNECTION, CONN)
        self.config.validate_connection_config(doc)
        self.assertEqual(doc.inventory_scope, LEGACY)
        self.assertEqual(doc.beds24_inventory_verified, 1)

    def test_future_lease_pending_handover_and_apartment_room_block_refuse(self):
        for status in ("Active", "Handover Pending"):
            self.tables["Apartment Lease"] = {"L1": D(name="L1", property=PROP,
                room="SYNTHETIC-D1", status=status, start_date="2030-01-01")}
            with self.subTest(status=status), self.assertRaisesRegex(ValidationError, "Apartment lease"):
                self.save()
        self.tables.pop("Apartment Lease")
        self.tables["Room Block"] = {"B1": D(name="B1", property=PROP, room="SYNTHETIC-D1",
            block_status="Active", apartment_lease="L1")}
        with self.assertRaisesRegex(ValidationError, "Apartment lease"):
            self.save()


class TestFrozenConfiguration(ConfigFixture):
    def test_active_and_inbound_connections_cannot_change_membership(self):
        for field in ("active", "beds24_inbound_enabled"):
            self.stored()[field] = 1
            with self.subTest(field=field), self.assertRaisesRegex(ValidationError, "Turn off"):
                self.save()
            self.stored()[field] = 0

    def test_each_unresolved_outbox_and_inbox_status_freezes(self):
        for dt, statuses in (("Channel ARI Outbox", ("Pending", "Sending", "Failed")),
                            ("Beds24 Booking Inbox", ("Pending", "Retry", "NeedsReview"))):
            for status in statuses:
                self.add_pending(dt, status)
                with self.subTest(doctype=dt, status=status), self.assertRaisesRegex(ValidationError, "Resolve"):
                    self.save()
                self.tables[dt].clear()

    def test_applied_inbox_alone_without_booking_history_does_not_freeze(self):
        self.add_pending("Beds24 Booking Inbox", "Applied")
        self.assertEqual(self.save()["scope"], EXPLICIT)

    def test_published_state_or_sent_delivery_freezes_membership_mapping_and_delete(self):
        self.explicit()
        for dt, status in (("Channel ARI State", None), ("Channel ARI Outbox", "Sent")):
            self.add_pending(dt, status)
            mapping = Doc(self, D(doctype="Channel Room Mapping", name="SYNTHETIC-NEW-MAP",
                connection=CONN, room_type="SYNTHETIC-DAILY", external_room_id="101"), new=True)
            for action in (lambda: self.save(scope=LEGACY, allocations=[]),
                           lambda: self.config.guard_mapping_change(mapping),
                           lambda: self.config.guard_mapping_change(mapping, "on_trash"),
                           lambda: self.config.guard_connection_delete(self.get_doc(CONNECTION, CONN))):
                with self.subTest(doctype=dt, action=action), self.assertRaises(ValidationError):
                    action()
            self.tables[dt].clear()

    def test_booking_state_or_provenance_freezes_even_when_inactive(self):
        for dt, values in (("Beds24 Booking State", {}),
                           ("Reservation", {"channel_allocation_connection": CONN, "status": "Cancelled"})):
            self.add_pending(dt, **values)
            with self.subTest(doctype=dt), self.assertRaisesRegex(ValidationError, "booking history"):
                self.save()
            self.tables[dt].clear()

    def test_turning_flags_off_in_same_write_does_not_evade_old_active_guard(self):
        self.stored().active = 1
        doc = self.get_doc(CONNECTION, CONN)
        doc.update(active=0, inventory_scope=EXPLICIT, daily_room_allocations=self.rows())
        with self.assertRaisesRegex(ValidationError, "Turn off"):
            self.config.validate_connection_config(doc)

    def test_delete_guard_preserves_explicit_history_but_legacy_unchanged(self):
        self.explicit()
        self.add_pending("Beds24 Booking State")
        with self.assertRaisesRegex(ValidationError, "booking history"):
            self.config.guard_connection_delete(self.get_doc(CONNECTION, CONN))
        self.stored().inventory_scope = LEGACY
        self.events.clear()
        self.config.guard_connection_delete(self.get_doc(CONNECTION, CONN))
        self.assertIn(("lock", "Property", PROP), self.events)
        self.assertIn(("current_doc", CONNECTION, CONN), self.events)


class TestMappingAndStructure(ConfigFixture):
    def mapping_doc(self, **values):
        return Doc(self, dict(doctype="Channel Room Mapping", name="SYNTHETIC-NEW-MAP",
            connection=CONN, room_type="SYNTHETIC-DAILY", external_room_id="101", **values), new=True)

    def test_rate_alias_same_local_and_remote_identity_is_allowed(self):
        self.explicit()
        self.config.guard_mapping_change(self.mapping_doc())
        self.frappe.db.set_value.assert_called_with(CONNECTION, CONN, "beds24_inventory_verified", 0)

    def test_local_type_cannot_alias_two_remote_rooms_or_reverse(self):
        self.explicit()
        for field, value in (("external_room_id", "202"), ("room_type", "OTHER-TYPE")):
            doc = self.mapping_doc()
            doc[field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValidationError, "exactly one"):
                self.config.guard_mapping_change(doc)

    def test_mapping_change_and_delete_are_frozen_by_uncertain_booking(self):
        self.explicit()
        self.add_pending("Beds24 Booking Inbox", "NeedsReview")
        for method in (None, "on_trash"):
            with self.subTest(method=method), self.assertRaisesRegex(ValidationError, "Resolve"):
                self.config.guard_mapping_change(self.mapping_doc(), method)

    def test_mapping_move_checks_old_connection_before_new_legacy_target(self):
        self.explicit()
        self.stored().active = 1
        self.tables[CONNECTION]["SYNTHETIC-LEGACY"] = D(name="SYNTHETIC-LEGACY", property=PROP,
            inventory_scope=LEGACY)
        doc = Doc(self, dict(self.tables["Channel Room Mapping"]["SYNTHETIC-MAP"],
            doctype="Channel Room Mapping", connection="SYNTHETIC-LEGACY"))
        with self.assertRaisesRegex(ValidationError, "Turn off"):
            self.config.guard_mapping_change(doc)

    def test_mapping_stale_inactive_hint_cannot_override_current_active_connection(self):
        self.explicit()
        original = self.get_doc
        def racing_read(dt, name, for_update=False):
            if for_update:
                self.stored().active = 1
            return original(dt, name, for_update=for_update)
        with patch.object(self.frappe, "get_doc", racing_read), self.assertRaisesRegex(ValidationError, "Turn off"):
            self.config.guard_mapping_change(self.mapping_doc())
        self.frappe.db.set_value.assert_not_called()

    def test_mapping_current_opt_in_is_checked_after_legacy_hint(self):
        original = self.get_doc
        def racing_read(dt, name, for_update=False):
            if for_update:
                self.explicit()
                self.stored().beds24_inbound_enabled = 1
            return original(dt, name, for_update=for_update)
        with patch.object(self.frappe, "get_doc", racing_read), self.assertRaisesRegex(ValidationError, "Turn off"):
            self.config.guard_mapping_change(self.mapping_doc())
        self.frappe.db.set_value.assert_not_called()

    def test_connection_delete_rechecks_current_active_connection(self):
        self.explicit()
        doc = self.get_doc(CONNECTION, CONN)
        self.stored().active = 1
        with self.assertRaisesRegex(ValidationError, "Turn off"):
            self.config.guard_connection_delete(doc)

    def test_allocated_room_type_identity_cannot_be_renamed_deleted_or_reassigned(self):
        self.explicit()
        doc = Doc(self, dict(self.tables["Room Type"]["SYNTHETIC-DAILY"], doctype="Room Type"))
        with self.assertRaisesRegex(ValidationError, "cannot be renamed"):
            self.config.guard_pool_identity(doc)
        self.assertEqual(self.events[-2][0:2], ("lock", "Property"))

    def test_unallocated_legacy_type_identity_remains_allowed(self):
        doc = Doc(self, dict(self.tables["Room Type"]["SYNTHETIC-DAILY"], doctype="Room Type"))
        self.config.guard_pool_identity(doc)

    def test_unsafe_inventory_structures_refuse_only_opted_in_properties(self):
        variants = [D(doctype="Property", name=PROP, overbooking_pct=1),
            D(doctype="Room Type", name="SYNTHETIC-DAILY", property=PROP, overbooking_pct=1),
            D(doctype="Room Type", name="SYNTHETIC-DAILY", property=PROP, room_category="Villa"),
            D(doctype="Sellable Unit", name="U1", property=PROP, is_active=1, unit_kind="whole_property"),
            D(doctype="Group Booking", name="G1", property=PROP, status="Confirmed")]
        for values in variants:
            self.config.guard_inventory_structure(Doc(self, values, new=True))
        self.explicit()
        for values in variants:
            with self.subTest(doctype=values.doctype), self.assertRaises(ValidationError):
                self.config.guard_inventory_structure(Doc(self, values, new=True))

    def test_individual_unit_footprint_must_be_exactly_one_matching_room(self):
        self.explicit()
        base = D(doctype="Sellable Unit", name="SYNTHETIC-UNIT", property=PROP,
                 room_type="SYNTHETIC-DAILY", is_active=1, unit_kind="individual")
        for links in ([], [D(room="SYNTHETIC-D1"), D(room="SYNTHETIC-M1")],
                      [D(room="MISSING")], [D(room="")]):
            with self.subTest(links=links), self.assertRaises(ValidationError):
                self.config.guard_inventory_structure(Doc(self, dict(base, physical_rooms=links), new=True))
        self.config.guard_inventory_structure(Doc(self, dict(base,
            physical_rooms=[D(room="SYNTHETIC-D1")]), new=True))

    def test_individual_unit_cannot_introduce_cross_property_or_wrong_type_room(self):
        self.explicit()
        doc = Doc(self, D(doctype="Sellable Unit", name="SYNTHETIC-UNIT", property=PROP,
            room_type="SYNTHETIC-DAILY", is_active=1, unit_kind="individual",
            physical_rooms=[D(room="SYNTHETIC-D1")]), new=True)
        for field, value in (("property", OTHER), ("room_type", "OTHER-TYPE")):
            original = self.tables["Room"]["SYNTHETIC-D1"][field]
            self.tables["Room"]["SYNTHETIC-D1"][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValidationError, "must match"):
                self.config.guard_inventory_structure(doc)
            self.tables["Room"]["SYNTHETIC-D1"][field] = original


class TestLockOrderingAndLegacy(ConfigFixture):
    def test_config_property_lock_precedes_connection_lock_and_current_read(self):
        self.save()
        locks = [e for e in self.events if e[0] == "lock"]
        self.assertEqual(locks[:2], [("lock", "Property", PROP), ("lock", CONNECTION, CONN)])
        self.assertLess(self.events.index(locks[0]), self.events.index(("current_doc", CONNECTION, CONN)))

    def test_identity_change_after_property_lock_fails_before_unforeseen_property_lock(self):
        doc = self.get_doc(CONNECTION, CONN)
        original = self.get_value
        def racing_read(dt, name, fields=None, **kwargs):
            if dt == "Property" and kwargs.get("for_update"):
                self.stored().property = OTHER
            return original(dt, name, fields, **kwargs)
        self.frappe.db.get_value = racing_read
        with self.assertRaisesRegex(ValidationError, "identity_changed_retry"):
            self.lock.lock_before_save(doc)
        self.assertNotIn(("lock", "Property", OTHER), self.events)

    def test_old_and_new_properties_lock_in_sorted_order_before_document(self):
        doc = self.get_doc(CONNECTION, CONN)
        doc.property = OTHER
        self.events.clear()
        self.assertEqual(self.lock.lock_before_save(doc), frozenset({PROP, OTHER}))
        locks = [e for e in self.events if e[0] == "lock"]
        self.assertEqual(locks[:3], [("lock", "Property", p) for p in sorted({PROP, OTHER})]
                         + [("lock", CONNECTION, CONN)])

    def test_legacy_membership_and_verification_remain_unchanged_with_target_guard(self):
        doc = self.get_doc(CONNECTION, CONN)
        doc.active = 1
        self.events.clear()
        self.config.validate_connection_config(doc)
        self.assertEqual(doc.beds24_inventory_verified, 1)
        self.assertEqual(doc.inventory_scope, LEGACY)
        self.assertEqual(doc.daily_room_allocations, [])
        self.assertEqual(self.events[0], ("lock", "Property", PROP))
        self.assertFalse(any(e[0] in ("save", "delete") for e in self.events))

    def test_presave_mixin_locks_even_legacy_property_before_first_opt_in_boundary(self):
        fixture = self
        class Parent(Doc):
            def _save(self, *args, **kwargs):
                fixture.events.append(("framework_document_lock", self.doctype, self.name))
                return "saved"
            def insert(self, *args, **kwargs):
                fixture.events.append(("framework_insert", self.doctype, self.name))
                return "inserted"
        class Extended(self.config.ExplicitDailyInventoryLockMixin, Parent):
            pass
        doc = Extended(self, dict(self.stored()))
        self.assertEqual(doc._save(), "saved")
        property_index = self.events.index(("lock", "Property", PROP))
        framework_index = self.events.index(("framework_document_lock", CONNECTION, CONN))
        self.assertLess(property_index, framework_index)
        self.events.clear()
        self.assertEqual(doc.insert(), "inserted")
        self.assertLess(self.events.index(("lock", "Property", PROP)),
                        self.events.index(("framework_insert", CONNECTION, CONN)))

    def test_inventory_structure_uses_current_scope_query_after_property_lock(self):
        values = D(doctype="Room Type", name="SYNTHETIC-DAILY", property=PROP, overbooking_pct=1)
        original = self.get_value
        def first_opt_in(dt, name, fields=None, **kwargs):
            if dt == "Property" and kwargs.get("for_update"):
                self.explicit()
            return original(dt, name, fields, **kwargs)
        self.frappe.db.get_value = first_opt_in
        with self.assertRaisesRegex(ValidationError, "zero overbooking"):
            self.config.guard_inventory_structure(Doc(self, values))
        self.assertEqual(self.events[0], ("lock", "Property", PROP))
        current_query = next(e for e in self.events if e[0] == "sql")
        self.assertIn("FOR UPDATE", current_query[1])


if __name__ == "__main__":
    unittest.main()
