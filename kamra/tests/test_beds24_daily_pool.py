"""Synthetic explicit-daily-pool regressions; no DB, Frappe install or network.

Run with ``python -B kamra/tests/test_beds24_daily_pool.py``. The pool's own
membership validation is covered by its separate tests. Here the shared
helper is mocked at its boundary so adapter and ingress integration cannot
silently fall back to all physical stock or include an unselected type.
"""

import copy
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


beds24 = load_module("beds24_daily_pool_adapter_synthetic", ROOT / "channels" / "beds24.py")


class D(dict):
    def __getattr__(self, key):
        return self.get(key)

    def __setattr__(self, key, value):
        self[key] = value


class Connection(D):
    def get_password(self, field, raise_exception=False):
        raise AssertionError("A synthetic daily-pool test must not read credentials")


class AllocationTargetConflict(PermissionError):
    pass


def remote_room(room_id):
    return {"id": room_id, "propertyId": 42, "qty": 1, "maxPeople": 2,
            "priceRules": [{"id": 1, "priceFor": {"type": "upToPerson", "upToPersonValue": 2}}]}


def mapping(room_type="DAILY", room_id=101):
    return D(room_type=room_type, external_room_id=str(room_id),
             external_rate_id=f"{room_id}:price1", rate_plan=None)


class DailyPoolFixture(unittest.TestCase):
    def setUp(self):
        self.conn = Connection(name="SYNTHETIC-CMC", property="SYNTHETIC-QA", provider="Beds24",
                               external_property_id="42", endpoint="", beds24_currency="THB",
                               beds24_timezone="Asia/Bangkok", beds24_inventory_verified=1,
                               inventory_scope="Explicit Daily Rooms", active=1,
                               beds24_inbound_enabled=1)
        self.remote = {"id": 42, "currency": "THB", "roomTypes": [remote_room(101), remote_room(202)]}
        self.mappings = [mapping()]
        self.selected = {"DAILY"}
        self.members = {"DAILY": ["SYNTHETIC-QD-001"]}
        self.frappe = types.ModuleType("frappe")
        self.frappe.local = types.SimpleNamespace(site="synthetic-daily-pool-site")
        self.frappe.conf = {}
        self.frappe._dict = D
        self.frappe.whitelist = lambda *args, **kwargs: (lambda fn: fn)
        self.frappe.db = Mock()
        self.frappe.db.count.return_value = 40
        self.frappe.db.get_value.side_effect = self.local_doc
        self.frappe.get_all = Mock(side_effect=lambda *args, **kwargs: self.mappings)
        self.selected_types = Mock(side_effect=lambda conn: None if self.legacy(conn) else set(self.selected))
        self.daily_members = Mock(side_effect=lambda conn, rt: None if self.legacy(conn) else list(self.members.get(rt, [])))
        self.pool = types.SimpleNamespace(selected_types=self.selected_types, daily_members=self.daily_members)
        self.target_guard = Mock()
        self.modules = patch.dict(sys.modules, {
            "frappe": self.frappe,
            "kamra.beds24_tenant": types.SimpleNamespace(assert_connection_scope=Mock(),
                assert_allocation_target_exclusive=self.target_guard,
                AllocationTargetConflict=AllocationTargetConflict),
            "kamra.channel_room_pool": self.pool,
        })
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.transport = patch.object(beds24.Client, "_http", side_effect=AssertionError("Network is forbidden"))
        self.http = self.transport.start()
        self.addCleanup(self.transport.stop)
        self.property_read = patch.object(beds24.Client, "get_property", side_effect=lambda: copy.deepcopy(self.remote))
        self.property_read.start()
        self.addCleanup(self.property_read.stop)
        self.addCleanup(self.http.assert_not_called)

    @staticmethod
    def legacy(conn):
        return conn.inventory_scope == "Legacy Room Type"

    @staticmethod
    def local_doc(doctype, name, fields=None, *args, **kwargs):
        if doctype == "Property":
            return "THB" if fields == "currency" else {"currency": "THB", "timezone": "Asia/Bangkok"}
        return {"property": "SYNTHETIC-QA", "base_occupancy": 2, "max_total_occupants": 2,
                "adults_capacity": 2, "children_capacity": 0}

    def push(self, kind, external_id, **values):
        change = {"external_id": external_id, "date": "2026-12-01", "values": values}
        with patch.object(beds24, "_sent_restrictions", return_value={}), \
             patch.object(beds24.Client, "request", return_value=([{"success": True}], {})) as request:
            result = beds24.push_ari_changes(self.conn, kind, [change])
        return result, request


class TestDailyPoolPreflight(DailyPoolFixture):
    def test_legacy_physical_count_mismatch_still_refuses(self):
        self.conn.inventory_scope = "Legacy Room Type"
        with self.assertRaisesRegex(beds24.Beds24Error, "physical room counts differ"):
            beds24._preflight(self.conn)
        self.frappe.db.count.assert_called_once_with("Room", {"property": "SYNTHETIC-QA", "room_type": "DAILY"})
        self.daily_members.assert_not_called()

    def test_legacy_matching_count_still_works(self):
        self.conn.inventory_scope = "Legacy Room Type"
        self.frappe.db.count.return_value = 1
        _, _, rooms, rates = beds24._preflight(self.conn)
        self.assertEqual(set(rooms), {101})
        self.assertEqual(set(rates), {"101:price1"})
        self.daily_members.assert_not_called()

    def test_one_selected_member_matches_remote_one_with_forty_physical_rooms(self):
        _, _, rooms, rates = beds24._preflight(self.conn)
        self.assertEqual(set(rooms), {101})
        self.assertEqual(set(rates), {"101:price1"})
        self.daily_members.assert_called_with(self.conn, "DAILY")
        self.frappe.db.count.assert_not_called()

    def test_selected_member_count_mismatch_refuses(self):
        self.members["DAILY"].append("SYNTHETIC-QD-002")
        with self.assertRaises(beds24.Beds24Error):
            beds24._preflight(self.conn)

    def test_nonselected_monthly_mapping_and_unmapped_remote_room_are_excluded(self):
        self.mappings.append(mapping("MONTHLY", 202))
        _, _, rooms, rates = beds24._preflight(self.conn)
        self.assertEqual(set(rooms), {101})
        self.assertEqual(set(rates), {"101:price1"})
        self.assertNotIn(unittest.mock.call(self.conn, "MONTHLY"), self.daily_members.call_args_list)

    def test_one_local_type_cannot_alias_two_remote_inventory_pools(self):
        self.mappings.append(mapping("DAILY", 202))
        with self.assertRaises(beds24.Beds24Error):
            beds24._preflight(self.conn)

    def test_selected_mode_preserves_currency_timezone_capacity_and_price_guards(self):
        variants = [
            lambda: self.remote.update(currency="EUR"),
            lambda: self.conn.update(beds24_timezone="UTC"),
            lambda: self.remote["roomTypes"][0].update(maxPeople=3),
            lambda: self.remote["roomTypes"][0]["priceRules"][0].update(priceFor={"type": "perPerson"}),
            lambda: self.mappings[0].update(external_rate_id="202:price1"),
        ]
        original_remote, original_conn, original_mappings = copy.deepcopy(self.remote), dict(self.conn), copy.deepcopy(self.mappings)
        for i, mutate in enumerate(variants):
            with self.subTest(guard=i):
                self.remote = copy.deepcopy(original_remote)
                self.conn.clear()
                self.conn.update(original_conn)
                self.mappings = copy.deepcopy(original_mappings)
                mutate()
                with self.assertRaises(beds24.Beds24Error):
                    beds24._preflight(self.conn)


class TestDailyPoolOutbound(DailyPoolFixture):
    def test_duplicate_target_refuses_before_credentials_and_http_in_either_scope(self):
        for scope in ("Explicit Daily Rooms", "Legacy Room Type"):
            with self.subTest(scope=scope):
                self.conn.inventory_scope = scope
                self.target_guard.side_effect = AllocationTargetConflict("Shared remote target")
                with self.assertRaises(AllocationTargetConflict):
                    beds24.Client(self.conn).request("POST", "inventory/rooms/calendar", payload=[])
                self.target_guard.assert_called_with(self.conn)
        self.http.assert_not_called()

    def test_read_only_requests_do_not_invoke_the_allocation_write_guard(self):
        self.target_guard.side_effect = AllocationTargetConflict("Shared remote target")
        client = beds24.Client(self.conn)
        with patch.object(client, "_token", return_value="synthetic-access"), \
             patch.object(client, "_raw", return_value=({}, {})):
            client.request("GET", "properties", params={"id": [42]})
        self.target_guard.assert_not_called()

    def test_inventory_push_contains_only_selected_room_and_requested_day(self):
        self.mappings.append(mapping("MONTHLY", 202))
        result, request = self.push("availability", "101", availability=1)
        self.assertEqual(len(result["accepted"]), 1)
        self.assertEqual(result["rejected"], [])
        request.assert_called_once_with("POST", "inventory/rooms/calendar", payload=[
            {"roomId": 101, "calendar": [{"from": "2026-12-01", "to": "2026-12-01", "numAvail": 1}]}])

    def test_rate_push_contains_only_selected_daily_price(self):
        self.mappings.append(mapping("MONTHLY", 202))
        result, request = self.push("restrictions", "101:price1", rate="1234.50", stop_sell=False)
        self.assertEqual(len(result["accepted"]), 1)
        self.assertEqual(result["rejected"], [])
        self.assertEqual(request.call_args.kwargs["payload"], [
            {"roomId": 101, "calendar": [{"from": "2026-12-01", "to": "2026-12-01", "price1": 1234.5}]}])

    def test_nonselected_room_never_reaches_calendar_post(self):
        self.mappings.append(mapping("MONTHLY", 202))
        with patch.object(beds24.Client, "request") as request, self.assertRaises(beds24.Beds24Error):
            beds24.push_ari_changes(self.conn, "availability", [
                {"external_id": "202", "date": "2026-12-01", "values": {"availability": 1}}])
        request.assert_not_called()

    def test_capacity_above_selected_count_never_reaches_calendar_post(self):
        with patch.object(beds24.Client, "request") as request, self.assertRaises(beds24.Beds24Error):
            beds24.push_ari_changes(self.conn, "availability", [
                {"external_id": "101", "date": "2026-12-01", "values": {"availability": 2}}])
        request.assert_not_called()

    def test_inventory_verification_gate_still_refuses(self):
        self.conn.beds24_inventory_verified = 0
        with patch.object(beds24.Client, "request") as request, self.assertRaises(beds24.Beds24Error):
            beds24.push_ari_changes(self.conn, "availability", [
                {"external_id": "101", "date": "2026-12-01", "values": {"availability": 1}}])
        request.assert_not_called()


class TestDailyPoolInbound(DailyPoolFixture):
    def setUp(self):
        super().setUp()
        self.ingress = load_module("beds24_daily_pool_ingress_synthetic", ROOT / "beds24_bookings.py")
        self.mappings.append(mapping("MONTHLY", 202))

    @staticmethod
    def booking(room_id=101):
        return {"id": 123, "propertyId": 42, "roomId": room_id, "roomQty": 1,
                "status": "confirmed", "arrival": "2026-12-01", "departure": "2026-12-02",
                "numAdult": 2, "numChild": 0, "price": 1234.5,
                "modifiedTime": "2026-11-28T10:00:00Z", "channel": "synthetic",
                "firstName": "Synthetic", "lastName": "Guest"}

    def test_selected_daily_booking_remains_eligible_for_ingress(self):
        event = self.ingress.normalize_payload(self.conn, self.booking())[0]
        self.assertEqual(event["room_type_external_id"], "101")
        self.assertEqual(event["ota_ref"], "B24:42:123")

    def test_nonselected_monthly_booking_refuses_despite_stored_mapping(self):
        with self.assertRaises(self.ingress.NeedsReview):
            self.ingress.normalize_payload(self.conn, self.booking(202))

    def test_legacy_mode_keeps_existing_room_type_mapping_behavior(self):
        self.conn.inventory_scope = "Legacy Room Type"
        event = self.ingress.normalize_payload(self.conn, self.booking(202))[0]
        self.assertEqual(event["room_type_external_id"], "202")


class TestDailyPoolSetupReporting(DailyPoolFixture):
    def setUp(self):
        super().setUp()
        self.conn.update(active=0, beds24_inbound_enabled=0, beds24_inventory_verified=0)
        self.remote["name"] = "Synthetic property"
        self.remote["roomTypes"] = [remote_room(number) for number in range(101, 109)]
        self.mappings = [mapping()] + [mapping(f"UNALLOCATED-{number}", number)
                                       for number in range(102, 109)]
        self.frappe.get_doc = Mock(return_value=self.conn)
        identity = lambda *args, **kwargs: (lambda fn: fn)
        self.setup_modules = patch.dict(sys.modules, {
            "kamra.authz": types.SimpleNamespace(require_perm=identity, require_it_admin=lambda fn: fn),
            "kamra.channels": types.SimpleNamespace(beds24=beds24),
        })
        self.setup_modules.start()
        self.addCleanup(self.setup_modules.stop)
        self.setup = load_module("beds24_setup_daily_pool_synthetic", ROOT / "beds24_setup.py")
        bootstrap = patch.object(beds24, "bootstrap_property", return_value={
            "property_id": "42", "currency": "THB", "timezone": "Asia/Bangkok"})
        bootstrap.start()
        self.addCleanup(bootstrap.stop)
        preflight = patch.object(beds24, "preflight")
        self.mapping_check = preflight.start()
        self.addCleanup(preflight.stop)

    def test_setup_reports_one_selected_mapping_out_of_eight_remote_types(self):
        out = self.setup.preflight(self.conn.name)
        self.assertEqual((out["mapped_rooms"], out["room_count"]), (1, 8))
        self.assertEqual(set(out), {"property_id", "property_name", "currency", "timezone",
                                    "mapped_rooms", "room_count", "read_only", "warnings"})
        self.assertTrue(any("1 mapped room(s)" in warning and "8 remote room type(s)" in warning
                            and "Unallocated room types are excluded" in warning for warning in out["warnings"]))
        self.frappe.get_all.assert_called_once_with("Channel Room Mapping",
            filters={"connection": self.conn.name}, fields=["external_room_id", "room_type"])
        self.mapping_check.assert_called_once_with(self.conn)
        self.assertEqual((self.conn.active, self.conn.beds24_inbound_enabled, self.conn.beds24_inventory_verified),
                         (0, 0, 0))
        self.frappe.db.set_value.assert_called_once_with("Channel Manager Connection", self.conn.name,
            "beds24_currency", "THB", update_modified=False)

    def test_setup_legacy_shape_warning_count_and_all_mapping_count_are_unchanged(self):
        self.conn.pop("inventory_scope")
        self.conn.beds24_timezone = ""
        out = self.setup.preflight(self.conn.name)
        self.assertEqual((out["mapped_rooms"], out["room_count"]), (8, 8))
        self.assertEqual(len(out["warnings"]), 3)
        self.assertFalse(any("Explicit Daily Rooms" in warning for warning in out["warnings"]))
        self.selected_types.assert_not_called()
        self.mapping_check.assert_not_called()
        self.frappe.get_all.assert_called_once_with("Channel Room Mapping",
            filters={"connection": self.conn.name}, fields=["external_room_id"])

    def test_setup_counts_rate_aliases_as_one_selected_remote_room(self):
        second_price = mapping()
        second_price.external_rate_id = "101:price2"
        self.mappings.append(second_price)
        self.remote["roomTypes"][0]["priceRules"].append({
            "id": 2, "priceFor": {"type": "upToPerson", "upToPersonValue": 2}})
        out = self.setup.preflight(self.conn.name)
        self.assertEqual((out["mapped_rooms"], out["room_count"]), (1, 8))
        self.selected_types.assert_called_once_with(self.conn)


if __name__ == "__main__":
    unittest.main()
