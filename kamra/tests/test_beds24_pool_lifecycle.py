"""Synthetic intake -> reservation -> ARI pool lifecycle, without Frappe/DB/HTTP.

The real booking ingress, generic channel core and ARI snapshot are composed
against an in-memory reservation repository and the shared pool-helper boundary.
This does not claim native transaction, provider numAvail or concurrency proof.
Run: python -B kamra/tests/test_beds24_pool_lifecycle.py
"""

import importlib.util
import sys
import types
import unittest
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


boundary = load("beds24_pool_boundary_fixture", ROOT / "tests" / "test_beds24_daily_pool.py")
D = boundary.D


class InventoryRefused(Exception):
    pass


def as_date(value):
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def add_days(value, days):
    return str(as_date(value) + timedelta(days=days))


class PoolLifecycleTests(boundary.DailyPoolFixture):
    def setUp(self):
        super().setUp()
        self.docs, self.blocks, self.trusted = {}, set(), set()
        self.state = D(name="SYNTH-STATE", modified_time=None, fingerprint=None,
                       reservation=None, external_status=None, review_required=0)
        self.frappe._ = lambda message: message
        self.frappe.flags = D(kamra_status_transition=False, kamra_cancelling=False)
        self.frappe.PermissionError = PermissionError
        self.frappe.DuplicateEntryError = type("DuplicateEntryError", (Exception,), {})
        self.frappe.throw = lambda message, exc=ValueError, **kw: (_ for _ in ()).throw(exc(message))
        self.frappe.get_doc = Mock(side_effect=self.get_doc)
        self.frappe.get_all = Mock(side_effect=self.get_all)
        self.frappe.db.get_value.side_effect = self.get_value
        self.frappe.db.set_value.side_effect = self.set_value
        self.frappe.db.exists.return_value = False
        self.pool.pool_free_rooms = Mock(side_effect=self.free_rooms)
        self.pool.pool_availability = Mock(side_effect=lambda conn, rt, day: len(
            self.free_rooms(conn, rt, day, add_days(day, 1))))
        self.pool.assign_pool_room = Mock(side_effect=self.assign_room)
        self.pool.trusted_pool_assignment = self.trusted_assignment
        identity = lambda *args, **kwargs: (lambda fn: fn)
        utils = types.SimpleNamespace(add_days=add_days, nowdate=lambda: "2026-12-01",
                                      date_diff=lambda end, start: (as_date(end) - as_date(start)).days,
                                      getdate=as_date)
        self.frappe.utils = utils
        self.raw_free = Mock(side_effect=AssertionError("Full-type stock must never substitute for the pool"))
        modules = {
            "frappe.utils": utils,
            "kamra.authz": types.SimpleNamespace(require_perm=identity, require_roles=identity),
            "kamra.channels": types.SimpleNamespace(provider_for=Mock()),
            "kamra.api": types.SimpleNamespace(_available_rooms_raw=self.raw_free, _block_hold=Mock(),
                                                _do_cancel=Mock(side_effect=AssertionError("No financial cancellation"))),
            "kamra.siu.availability": types.SimpleNamespace(capacity_by_night=Mock(), has_active_sius=Mock()),
            "kamra.nightly_quota": types.SimpleNamespace(assert_publication_allowed=Mock()),
            "kamra.savings": types.SimpleNamespace(log_action=Mock()),
            "kamra.kamra.doctype.reservation.reservation": types.SimpleNamespace(
                InventoryRefused=InventoryRefused, villa_locked_nights=Mock()),
        }
        self.extra_modules = patch.dict(sys.modules, modules)
        self.extra_modules.start()
        self.addCleanup(self.extra_modules.stop)
        self.core = load("beds24_pool_lifecycle_core", ROOT / "channel_manager.py")
        self.core._locked_live_ota = Mock(side_effect=self.locked_ota)
        self.core._find_or_create_guest = Mock(return_value="SYNTH-GUEST")
        self.core._unstorable_contact = Mock(return_value=[])
        self.core.lock_channel_rates = Mock()
        self.core.set_ota_commission = Mock()
        self.core.channel_commission_pcts = Mock(return_value={})
        self.core._reservations_for_booking = lambda prop, ref: [doc for doc in self.docs.values()
                                                               if doc.ota_ref == ref]
        self.core_module = patch.dict(sys.modules, {"kamra.channel_manager": self.core})
        self.core_module.start()
        self.addCleanup(self.core_module.stop)
        self.ingress = load("beds24_pool_lifecycle_ingress", ROOT / "beds24_bookings.py")
        self.ari = load("beds24_pool_lifecycle_ari", ROOT / "channel_ari.py")

    def get_value(self, doctype, name, fields=None, *args, **kwargs):
        if doctype == "Channel Manager Connection":
            return self.conn.inventory_scope if fields == "inventory_scope" else self.conn.property
        if doctype == "Room Type" and fields == "room_category":
            return "Private"
        return boundary.DailyPoolFixture.local_doc(doctype, name, fields, *args, **kwargs)

    def get_all(self, doctype, filters=None, **kwargs):
        if doctype != "Channel Room Mapping":
            raise AssertionError(f"Unexpected synthetic read: {doctype}")
        rows = self.mappings
        if filters and filters.get("external_room_id"):
            rows = [row for row in rows if row.external_room_id == filters["external_room_id"]]
        return rows

    def get_doc(self, doctype, name=None, **kwargs):
        if isinstance(doctype, dict):
            return Reservation(self, doctype)
        if doctype == "Channel Manager Connection":
            return self.conn
        if doctype == "Reservation":
            return self.docs[name]
        raise AssertionError(f"Unexpected synthetic document: {doctype}")

    def set_value(self, doctype, name, values, *args, **kwargs):
        if doctype == self.ingress.STATE:
            self.state.update(values)

    @contextmanager
    def trusted_assignment(self, doc):
        self.trusted.add(id(doc))
        try:
            yield
        finally:
            self.trusted.discard(id(doc))

    def free_rooms(self, conn, rt, ci, co, exclude_res=None):
        free = set(self.members.get(rt, [])) - self.blocks
        for doc in self.docs.values():
            if doc.name == exclude_res or doc.status not in ("Confirmed", "Checked In", "Held", "Pending Payment"):
                continue
            if as_date(doc.check_in_date) < as_date(co) and as_date(doc.check_out_date) > as_date(ci):
                free.discard(doc.room)
        return sorted(free)

    def assign_room(self, conn, rt, ci, co, exclude_res=None):
        free = self.free_rooms(conn, rt, ci, co, exclude_res)
        if not free:
            raise InventoryRefused("No allocated room")
        return free[0]

    def locked_ota(self, prop, ref):
        return next((doc for doc in self.docs.values() if doc.ota_ref == ref and doc.status != "Cancelled"), None)

    @staticmethod
    def booking(**updates):
        return dict(boundary.TestDailyPoolInbound.booking(), **updates)

    def availability(self):
        rows = self.core.ari_snapshot(self.conn.property, self.conn.name, days=1,
                                      start="2026-12-01", with_rates=False)
        self.assertEqual(len(rows), 1)
        self.raw_free.assert_not_called()
        return rows[0]["days"][0]["available"]

    def test_import_replay_cancel_and_availability_use_one_selected_room(self):
        self.assertEqual(self.availability(), 1)
        result = self.ingress._apply_snapshot(self.conn, self.state, self.booking())
        self.assertEqual(result["detail"], "booked")
        self.assertEqual(len(self.docs), 1)
        res = self.docs[result["reservation"]]
        self.assertEqual((res.room, res.channel_allocation_connection, res.channel_allocation_room_type),
                         ("SYNTHETIC-QD-001", self.conn.name, "DAILY"))
        self.assertEqual(self.availability(), 0)
        self.assertEqual(self.ingress._apply_snapshot(self.conn, self.state, self.booking())["detail"],
                         "duplicate_ignored")
        self.assertEqual(len(self.docs), 1)
        self.pool.assign_pool_room.assert_called_once()
        cancelled = self.ingress._apply_snapshot(self.conn, self.state, self.booking(
            status="cancelled", modifiedTime="2026-11-28T11:00:00Z"))
        self.assertEqual(cancelled["detail"], "cancelled")
        self.assertEqual(res.status, "Cancelled")
        self.assertEqual(self.availability(), 1)
        self.pool.assign_pool_room.assert_called_once()

    def test_selected_room_blocked_returns_zero_despite_unselected_stock(self):
        self.blocks.add("SYNTHETIC-QD-001")
        self.assertEqual(self.frappe.db.count.return_value, 40)
        self.assertEqual(self.availability(), 0)

    def test_full_pool_retains_requested_without_unselected_room_fallback(self):
        self.blocks.add("SYNTHETIC-QD-001")
        out = self.ingress._apply_snapshot(self.conn, self.state, self.booking())
        self.assertTrue(out["needs_inventory_review"])
        res = self.docs[out["reservation"]]
        self.assertEqual((res.status, res.room, res.channel_allocation_room_type), ("Requested", None, "DAILY"))
        self.frappe.db.rollback.assert_called_once_with(save_point="beds24_booking_apply")

    def test_modify_preserves_member_and_excludes_own_reservation(self):
        out = self.ingress._apply_snapshot(self.conn, self.state, self.booking())
        res = self.docs[out["reservation"]]
        self.ingress._apply_snapshot(self.conn, self.state, self.booking(
            departure="2026-12-03", modifiedTime="2026-11-28T11:00:00Z"))
        self.assertEqual(res.room, "SYNTHETIC-QD-001")
        self.assertEqual(res.check_out_date, "2026-12-03")
        self.pool.pool_free_rooms.assert_called_with(self.conn, "DAILY", "2026-12-01", "2026-12-03", exclude_res=res.name)
        self.pool.assign_pool_room.assert_called_once()

    def test_request_does_not_select_inventory(self):
        out = self.ingress._apply_snapshot(self.conn, self.state, self.booking(status="request"))
        self.assertEqual(self.docs[out["reservation"]].status, "Requested")
        self.pool.assign_pool_room.assert_not_called()

    def test_existing_provenance_cannot_change_pool_type(self):
        out = self.ingress._apply_snapshot(self.conn, self.state, self.booking())
        res = self.docs[out["reservation"]]
        self.selected.add("OTHER-DAILY")
        self.members["OTHER-DAILY"] = ["SYNTHETIC-QD-002"]
        self.mappings.append(boundary.mapping("OTHER-DAILY", 202))
        with self.assertRaisesRegex(self.ingress.NeedsReview, "allocation_changed"):
            self.ingress._apply_snapshot(self.conn, self.state, self.booking(
                roomId=202, modifiedTime="2026-11-28T11:00:00Z"))
        self.assertEqual((res.room_type, res.room), ("DAILY", "SYNTHETIC-QD-001"))

    def test_generic_intake_cannot_omit_allocation_context(self):
        event = self.ingress.normalize_payload(self.conn, self.booking())[0]
        with self.assertRaises(PermissionError):
            self.core._apply_event(self.conn, event)
        self.assertEqual(self.docs, {})

    def test_conflicting_remote_target_never_imports_or_assigns_in_either_scope(self):
        for scope in ("Explicit Daily Rooms", "Legacy Room Type"):
            with self.subTest(scope=scope):
                self.conn.inventory_scope = scope
                self.target_guard.side_effect = boundary.AllocationTargetConflict("Shared remote target")
                with self.assertRaisesRegex(self.ingress.NeedsReview, "allocation_remote_target_conflict"):
                    self.ingress._apply_snapshot(self.conn, self.state, self.booking())
                self.assertEqual(self.docs, {})
                self.pool.assign_pool_room.assert_not_called()

    def test_conflicting_remote_target_stops_outbox_before_claim_or_provider(self):
        self.target_guard.side_effect = boundary.AllocationTargetConflict("Shared remote target")
        with patch.object(self.ari, "_claim") as claim, patch.object(self.ari, "_flush") as publish:
            with self.assertRaises(boundary.AllocationTargetConflict):
                self.ari.flush_outbox(self.conn.name)
        claim.assert_not_called()
        publish.assert_not_called()

    def test_beds24_intake_lock_order_is_property_then_connection(self):
        calls = []
        self.frappe.db.get_value.side_effect = lambda dt, *args, **kwargs: calls.append(dt)
        self.ingress._lock_connection(self.conn)
        self.assertEqual(calls, ["Property", "Channel Manager Connection"])

    def test_outbound_reacquires_property_and_current_connection_after_claim(self):
        order = []
        self.frappe.db.get_value.side_effect = lambda dt, *args, **kw: order.append(dt)
        self.frappe.get_doc.side_effect = lambda dt, name, **kw: (order.append("Current Connection") or self.conn)
        with patch.object(self.ari, "_supports_outbox", return_value=True), \
             patch.object(self.ari, "_claim", side_effect=lambda *args: order.append("Claim/commit") or [D()]), \
             patch.object(self.ari, "_flush", side_effect=lambda *args: order.append("Provider boundary")), \
             patch.object(self.ari, "_release"):
            self.ari.flush_outbox(self.conn.name)
        self.assertEqual(order, ["Current Connection", "Property", "Current Connection", "Claim/commit",
                                 "Property", "Current Connection", "Provider boundary"])

    def test_outbound_inventory_gate_stays_off_without_explicit_verification(self):
        self.conn.beds24_inventory_verified = 0
        self.assertEqual(self.ari.availability_cells(self.conn, "2026-12-01", "2026-12-01"), {})
        self.pool.pool_availability.assert_not_called()


class Reservation(D):
    def __init__(self, fixture, values):
        super().__init__(values)
        self.fixture = fixture

    def persist(self):
        fixture = self.fixture
        if self.channel_allocation_connection and self.status != "Cancelled":
            if id(self) not in fixture.trusted:
                raise AssertionError("New pool provenance requires its trusted context")
        if self.status in ("Confirmed", "Checked In", "Held", "Pending Payment"):
            if self.room not in fixture.free_rooms(fixture.conn, self.room_type, self.check_in_date,
                                                   self.check_out_date, self.name):
                raise InventoryRefused("Synthetic occupancy refuses this room")
        if not self.name:
            self.name = f"SYNTH-RES-{len(fixture.docs) + 1}"
        fixture.docs[self.name] = self
        return self

    def insert(self, **kwargs):
        return self.persist()

    def save(self, **kwargs):
        return self.persist()


if __name__ == "__main__":
    unittest.main()
