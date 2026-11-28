"""Offline guard/observer tests for the actual committing CI-only checker.

Never calls seed, starts native workers, imports real Frappe or opens a DB.
Passing these checks is not evidence of MariaDB concurrency; the dedicated
native CI command must separately produce POOL_CONCURRENCY_PASS.
"""

import importlib.util
import os
from pathlib import Path
from queue import Queue
from threading import Event, Lock
import sys
import types
import unittest
from unittest.mock import Mock, patch


PATH = Path(__file__).resolve().parents[1] / "scripts" / "channel_pool_concurrency_check.py"
SPEC = importlib.util.spec_from_file_location("actual_channel_pool_ci_checker", PATH)
CHECKER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECKER)
SITE = "test_pool_concurrency.test"


class UnsafeFrappe(types.ModuleType):
    """Only gate metadata is readable; every operational attribute fails."""

    def __init__(self, site=SITE, allow_tests=True):
        super().__init__("frappe")
        self.local = types.SimpleNamespace(site=site, sites_path="synthetic-unused")
        self.conf = {"allow_tests": allow_tests}
        self.unsafe_accesses = []

    def __getattr__(self, name):
        self.unsafe_accesses.append(name)
        raise AssertionError("Offline guard touched unsafe Frappe attribute: " + name)


class TestConcurrencyCheckerGuard(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {"CI": "true", "KAMRA_POOL_CONCURRENCY_SITE": SITE})
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def assert_denied_without_operations(self, fake, text):
        with patch.dict(sys.modules, {"frappe": fake}), \
                patch.object(CHECKER, "_seed", side_effect=AssertionError("Offline tests must never seed")) as seed:
            with self.assertRaisesRegex(RuntimeError, text):
                CHECKER.run()
            seed.assert_not_called()
        self.assertEqual(fake.unsafe_accesses, [])

    def test_wrong_ci_is_denied_before_import_or_db_context(self):
        for value in ("", "false", "True", "1"):
            with self.subTest(value=value), patch.dict(os.environ, {"CI": value}), \
                    patch.dict(sys.modules, {"frappe": None}):
                with self.assertRaisesRegex(RuntimeError, "CI=true"):
                    CHECKER.run()

    def test_wrong_target_environment_is_denied_before_import_or_db_context(self):
        for value in ("", "test.localhost", "other.test", SITE + ".example"):
            with self.subTest(value=value), patch.dict(os.environ, {"KAMRA_POOL_CONCURRENCY_SITE": value}), \
                    patch.dict(sys.modules, {"frappe": None}):
                with self.assertRaisesRegex(RuntimeError, "exact dedicated"):
                    CHECKER.run()

    def test_wrong_current_site_cannot_reach_session_or_database(self):
        for site in ("", "test.localhost", "another.test", "hotel.example", SITE.upper()):
            with self.subTest(site=site):
                self.assert_denied_without_operations(UnsafeFrappe(site=site), "refuses every site")

    def test_missing_or_disabled_allow_tests_cannot_reach_seed_or_database(self):
        for value in (None, False, 0, "0", "true", ""):
            with self.subTest(value=value):
                self.assert_denied_without_operations(UnsafeFrappe(allow_tests=value), "allow_tests")

    def test_missing_initialized_site_context_is_denied(self):
        fake = UnsafeFrappe()
        fake.local = types.SimpleNamespace()
        self.assert_denied_without_operations(fake, "refuses every site")

    def test_positive_gate_accepts_exact_test_site_without_running_seed(self):
        for value in (True, 1, "1"):
            fake = UnsafeFrappe(allow_tests=value)
            with self.subTest(value=value), \
                    patch.object(CHECKER, "_seed", side_effect=AssertionError("No native setup allowed")) as seed:
                CHECKER._require_current_site(fake)
                seed.assert_not_called()
                self.assertEqual(fake.unsafe_accesses, [])

    def test_worker_wrong_environment_returns_error_before_init_connect_or_destroy(self):
        results = Queue()
        fake = UnsafeFrappe()
        with patch.dict(os.environ, {"CI": "false"}), patch.dict(sys.modules, {"frappe": fake}):
            CHECKER._worker("A", {}, "not-used", None, None, None, None, None, {}, None, results)
        result = results.get_nowait()
        self.assertEqual(result["label"], "A")
        self.assertIn("RuntimeError", result["error"])
        self.assertEqual(fake.unsafe_accesses, [])


class TestConcurrencyLockObserver(unittest.TestCase):
    def test_observer_keeps_polling_until_exact_connection_issues_property_lock(self):
        sql = Mock(side_effect=[[], [{"Id": 27, "Info": "SELECT name FROM `tabProperty` FOR UPDATE"}]])
        fake = types.SimpleNamespace(db=types.SimpleNamespace(sql=sql))
        holds = types.SimpleNamespace(is_set=lambda: True)
        with patch.object(CHECKER.time, "monotonic", side_effect=[0, 1, 2]), \
                patch.object(CHECKER.time, "sleep") as sleep:
            CHECKER._observe_real_lock_wait(fake, 27, holds)
        self.assertEqual(sql.call_count, 2)
        sleep.assert_called_once_with(0.02)

    def test_other_connection_or_nonlocking_query_is_not_contention_proof(self):
        rows = [{"Id": 28, "Info": "SELECT name FROM `tabProperty` FOR UPDATE"},
                {"Id": 27, "Info": "SELECT name FROM `tabReservation` FOR UPDATE"},
                {"Id": 27, "Info": "SELECT name FROM `tabProperty`"}]
        fake = types.SimpleNamespace(db=types.SimpleNamespace(sql=Mock(return_value=rows)))
        with patch.object(CHECKER.time, "monotonic", side_effect=[0, 1, 21]), \
                patch.object(CHECKER.time, "sleep"), self.assertRaisesRegex(AssertionError, "not observed"):
            CHECKER._observe_real_lock_wait(fake, 27, types.SimpleNamespace(is_set=lambda: True))

    def test_contender_query_without_winner_holding_lock_is_not_proof(self):
        rows = [{"Id": 27, "Info": "SELECT name FROM `tabProperty` FOR UPDATE"}]
        fake = types.SimpleNamespace(db=types.SimpleNamespace(sql=Mock(return_value=rows)))
        with patch.object(CHECKER.time, "monotonic", side_effect=[0, 1, 21]), \
                patch.object(CHECKER.time, "sleep"), self.assertRaisesRegex(AssertionError, "not observed"):
            CHECKER._observe_real_lock_wait(fake, 27, types.SimpleNamespace(is_set=lambda: False))


class TestActualGetValueObserverCallingConvention(unittest.TestCase):
    def observer(self, label="A"):
        original = Mock(return_value="SYNTHETIC-PROPERTY")
        winner, contender, observed, abort = Event(), Event(), Event(), Event()
        callback, state = CHECKER._property_lock_observer(
            original, "SYNTHETIC-PROPERTY", label, winner, contender, observed, abort)
        return callback, state, original, winner, contender, observed, abort

    def test_metadata_keyword_filters_and_no_argument_calls_pass_through_untouched(self):
        callback, state, original, winner, contender, observed, abort = self.observer()
        kwargs = {"doctype": "DocType", "filters": {"name": "Room"},
                  "fieldname": ["name", "module"], "as_dict": True}
        self.assertEqual(callback(**kwargs), "SYNTHETIC-PROPERTY")
        original.assert_called_once_with(**kwargs)
        original.reset_mock()
        self.assertEqual(callback(), "SYNTHETIC-PROPERTY")
        original.assert_called_once_with()
        self.assertFalse(state["first_seen"])
        self.assertFalse(winner.is_set() or contender.is_set())

    def test_keyword_property_filters_lock_after_original_and_preserve_arguments(self):
        callback, state, original, winner, contender, observed, abort = self.observer()
        observed.set()
        original.side_effect = lambda **kwargs: self.assertFalse(winner.is_set()) or "LOCKED"
        kwargs = {"doctype": "Property", "filters": "SYNTHETIC-PROPERTY",
                  "fieldname": "name", "for_update": True, "as_dict": False}
        self.assertEqual(callback(**kwargs), "LOCKED")
        original.assert_called_once_with(**kwargs)
        self.assertTrue(state["first_seen"] and winner.is_set())
        self.assertFalse(contender.is_set())

    def test_contender_accepts_dict_name_filters_and_announces_before_original(self):
        callback, state, original, winner, contender, observed, abort = self.observer("B")
        winner.set()
        original.side_effect = lambda *args, **kwargs: self.assertTrue(contender.is_set()) or "LOCKED"
        self.assertEqual(callback("Property", {"name": "SYNTHETIC-PROPERTY"}, "name", for_update=True), "LOCKED")
        original.assert_called_once_with("Property", {"name": "SYNTHETIC-PROPERTY"}, "name", for_update=True)
        self.assertTrue(state["first_seen"])

    def test_only_first_matching_lock_uses_barrier_phase(self):
        callback, state, original, winner, contender, observed, abort = self.observer()
        observed.set()
        callback("Property", "SYNTHETIC-PROPERTY", "name", for_update=True)
        observed.clear()
        with patch.object(CHECKER, "_wait", side_effect=AssertionError("A repeat lock must not wait")) as wait:
            callback(doctype="Property", filters="SYNTHETIC-PROPERTY", fieldname="name", for_update=True)
        wait.assert_not_called()
        self.assertEqual(original.call_count, 2)

    def test_abort_after_observation_never_returns_successful_lock_result(self):
        callback, state, original, winner, contender, observed, abort = self.observer()
        observed.set()
        abort.set()
        with self.assertRaisesRegex(AssertionError, "aborted"):
            callback(doctype="Property", filters="SYNTHETIC-PROPERTY", fieldname="name", for_update=True)
        original.assert_called_once()
        self.assertTrue(state["first_seen"])


class TestCanonicalReadOnlyBoundary(unittest.TestCase):
    def setUp(self):
        self.statuses = ("confirmed", "new", "request", "inquiry", "cancelled", "black")
        self.fixture = {"connection": "SYNTHETIC-CMC", "property": "SYNTHETIC-PROPERTY",
                        "payloads": {123: {"id": 123, "status": "confirmed"}}}
        self.calls = []
        self.client_type = CHECKER._readonly_client(self.fixture, self.calls, Lock())
        self.conn = types.SimpleNamespace(name="SYNTHETIC-CMC", property="SYNTHETIC-PROPERTY",
                                          external_property_id="999999")
        self.params = {"propertyId": [999999], "id": [123], "status": list(self.statuses),
                       "includeGuests": False, "includeInvoiceItems": False,
                       "includeInfoItems": False, "includeBookingGroup": True}
        self.modules = patch.dict(sys.modules, {"kamra.beds24_bookings": types.SimpleNamespace(STATUSES=self.statuses)})
        self.modules.start()
        self.addCleanup(self.modules.stop)

    def test_only_exact_canonical_get_returns_a_copy_and_records_metadata(self):
        client = self.client_type(self.conn, background=True)
        out = client.get_bookings(self.params)
        out["data"][0]["status"] = "cancelled"
        self.assertEqual(self.fixture["payloads"][123]["status"], "confirmed")
        self.assertEqual(self.calls, [{"booking_id": 123, "operation": "GET /bookings"}])

    def test_wrong_connection_property_id_or_foreground_is_refused(self):
        for changes in ({"name": "OTHER"}, {"property": "OTHER"}, {"external_property_id": "42"}):
            conn = types.SimpleNamespace(**dict(vars(self.conn), **changes))
            with self.subTest(changes=changes), self.assertRaises(AssertionError):
                self.client_type(conn, background=True)
        with self.assertRaises(AssertionError):
            self.client_type(self.conn, background=False)
        self.assertEqual(self.calls, [])

    def test_foreign_booking_property_financial_or_extra_params_are_refused(self):
        client = self.client_type(self.conn, background=True)
        for changes in ({"id": [124]}, {"id": [123, 124]}, {"propertyId": [1]},
                        {"includeGuests": True}, {"includeInvoiceItems": True},
                        {"modifiedFrom": "2026-01-01"}):
            with self.subTest(changes=changes), self.assertRaises(AssertionError):
                client.get_bookings(dict(self.params, **changes))
        self.assertEqual(self.calls, [])

    def test_every_provider_write_or_token_operation_is_refused(self):
        client = self.client_type(self.conn, background=True)
        for method in ("post_bookings", "put_inventory", "request", "refresh_token", "get_properties"):
            with self.subTest(method=method), self.assertRaises(AssertionError):
                getattr(client, method)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
