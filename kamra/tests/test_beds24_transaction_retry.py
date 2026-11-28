"""Standalone regressions for whole-transaction Beds24 intake aborts.

All framework, database and canonical-provider boundaries are synthetic.
The fake database removes every savepoint on an abort and raises 1305 if
code tries to roll back to a removed one. No Frappe install, database,
network, provider credentials or native booking is used.

Run: python -B kamra/tests/test_beds24_transaction_retry.py
"""

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


class D(dict):
    def __getattr__(self, key):
        return self.get(key)

    def __setattr__(self, key, value):
        self[key] = value


class QueryDeadlockError(Exception):
    pass


class SavepointGoneError(Exception):
    pass


class SyntheticDB:
    def __init__(self, owner):
        self.owner = owner
        self.savepoints = set()
        self.aborted = False
        self.full_rollbacks = 0
        self.savepoint_rollbacks = []
        self.writes = []
        self.lock_error_after_rollback = None
        self.commit = Mock(side_effect=AssertionError("The caller owns transaction commit"))
        self.count = Mock(return_value=1)

    def savepoint(self, name):
        self.owner.events.append(("savepoint", name))
        self.savepoints.add(name)

    def abort(self, error):
        self.aborted = True
        self.savepoints.clear()
        raise error

    def rollback(self, *, save_point=None):
        if save_point is not None:
            self.savepoint_rollbacks.append(save_point)
            if save_point not in self.savepoints:
                raise SavepointGoneError(1305, "Synthetic SAVEPOINT does not exist")
            self.owner.events.append(("rollback_savepoint", save_point))
            return
        self.owner.events.append(("rollback_all",))
        self.full_rollbacks += 1
        self.aborted = False
        self.savepoints.clear()
        self.owner.after_full_rollback()

    def get_value(self, doctype, name, field=None, *, for_update=False, **kwargs):
        if for_update:
            self.owner.events.append(("lock", doctype, name))
            if self.aborted:
                raise AssertionError("A lock was attempted before full rollback")
            if self.full_rollbacks and doctype == "Property" and self.lock_error_after_rollback:
                self.abort(self.lock_error_after_rollback)
        return name

    def set_value(self, doctype, name, values, **kwargs):
        if self.aborted:
            raise AssertionError("A write was attempted inside the aborted transaction")
        self.owner.events.append(("write", doctype))
        self.writes.append((doctype, name, dict(values)))
        if doctype == self.owner.b.INBOX:
            self.owner.row.update(values)


class TransactionRetryTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.after_full_rollback = Mock()
        self.conn = D(name="SYNTHETIC-CMC", property="SYNTHETIC-PROPERTY", provider="Beds24",
                      active=1, beds24_inbound_enabled=1, beds24_currency="THB",
                      external_property_id="42", inventory_scope="Legacy Room Type")
        self.row = D(name="SYNTHETIC-INBOX", connection=self.conn.name, property=self.conn.property,
                     generation=7, booking_id="123", attempts=0, status="Pending")
        self.row.reload = Mock(side_effect=lambda: self.events.append(("reload",)))
        self.state = D(name=self.row.name)
        self.frappe = types.ModuleType("frappe")
        self.frappe.QueryDeadlockError = QueryDeadlockError
        self.frappe.exceptions = types.SimpleNamespace(QueryDeadlockError=QueryDeadlockError)
        self.frappe.whitelist = lambda *args, **kwargs: (lambda fn: fn)
        self.frappe.conf = {}
        self.frappe.db = self.db = SyntheticDB(self)
        self.frappe.get_doc = Mock(side_effect=self.get_doc)
        self.binding = Mock(side_effect=lambda conn: self.events.append(("authorize", conn.active)))
        self.client = Mock()
        self.client.get_bookings.return_value = {"data": [{"id": 123}]}
        self.client_factory = Mock(return_value=self.client)
        self.modules = patch.dict(sys.modules, {
            "frappe": self.frappe,
            "kamra.beds24_tenant": types.SimpleNamespace(assert_connection_binding=self.binding),
            "kamra.channels.beds24": types.SimpleNamespace(Client=self.client_factory),
        })
        self.modules.start()
        self.addCleanup(self.modules.stop)
        path = Path(__file__).resolve().parents[1] / "beds24_bookings.py"
        spec = importlib.util.spec_from_file_location("beds24_transaction_retry_synthetic", path)
        self.b = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.b)
        self.ensure_patch = patch.object(self.b, "_ensure", return_value=self.state)
        self.ensure_patch.start()
        self.addCleanup(self.ensure_patch.stop)
        self.apply_patch = patch.object(self.b, "_apply_snapshot")
        self.apply = self.apply_patch.start()
        self.addCleanup(self.apply_patch.stop)
        self.enqueue_patch = patch.object(self.b, "_enqueue")
        self.enqueue = self.enqueue_patch.start()
        self.addCleanup(self.enqueue_patch.stop)
        self.addCleanup(self.db.commit.assert_not_called)

    def get_doc(self, doctype, name, **kwargs):
        if kwargs.get("for_update"):
            self.events.append(("lock", doctype, name))
            if self.db.aborted:
                raise AssertionError("Document lock attempted inside the aborted transaction")
        if doctype == self.b.INBOX:
            return self.row
        if doctype == "Channel Manager Connection":
            return self.conn
        raise AssertionError(f"Unexpected synthetic document: {doctype}")

    def fail_apply(self, error):
        self.apply.side_effect = lambda *args, **kwargs: self.db.abort(error)
        return self.b.process_inbox(self.row.name)

    def assert_one_canonical_read_and_apply(self):
        self.client_factory.assert_called_once_with(self.conn, background=True)
        self.client.get_bookings.assert_called_once()
        self.assertEqual(self.client.get_bookings.call_args.args[0]["id"], [123])
        self.apply.assert_called_once()

    def assert_fresh_property_connection_inbox_lock_order(self):
        start = self.events.index(("rollback_all",)) + 1
        locks = [event[1] for event in self.events[start:] if event[0] == "lock"]
        self.assertGreaterEqual(len(locks), 3)
        self.assertEqual(locks[:3], ["Property", "Channel Manager Connection", self.b.INBOX])
        self.assertIn(("authorize", 1), self.events[start:])

    def assert_retry_recovery(self, error):
        out = self.fail_apply(error)
        self.assertEqual(out, {"status": "Retry", "detail": "inventory_transaction_conflict"})
        self.assertEqual(self.db.full_rollbacks, 1)
        self.assertEqual(self.db.savepoint_rollbacks, [])
        self.assert_fresh_property_connection_inbox_lock_order()
        self.assert_one_canonical_read_and_apply()
        self.assertEqual(self.row.attempts, 1)
        self.assertIsNotNone(self.row.next_attempt_at)
        self.assertEqual([row[0] for row in self.db.writes], [self.b.INBOX])
        self.enqueue.assert_not_called()

    def test_mariadb_1020_abort_uses_fresh_transaction_and_never_missing_savepoint(self):
        self.assert_retry_recovery(QueryDeadlockError(1020, "Synthetic record changed"))

    def test_mariadb_1213_abort_uses_fresh_transaction_and_never_missing_savepoint(self):
        self.assert_retry_recovery(QueryDeadlockError(1213, "Synthetic deadlock"))

    def test_framework_abort_with_numeric_cause_is_recovered_without_network_retry(self):
        error = QueryDeadlockError("Synthetic framework wrapper")
        error.__cause__ = RuntimeError(1213, "Synthetic cause")
        self.assert_retry_recovery(error)

    def test_known_abort_codes_in_nested_args_are_recognized(self):
        for code in (1020, 1213):
            with self.subTest(code=code):
                self.assertTrue(self.b._inventory_transaction_abort(QueryDeadlockError((code, "synthetic"))))

    def test_numbers_or_error_text_without_framework_class_are_not_retry_authority(self):
        for error in (RuntimeError(1213, "synthetic"), ValueError((1020, "synthetic")),
                      RuntimeError("1213 deadlock 1020")):
            with self.subTest(error=repr(error)):
                self.assertFalse(self.b._inventory_transaction_abort(error))

    def test_unrecognized_framework_codes_and_text_are_not_known_abort_codes(self):
        for error in (QueryDeadlockError(1205, "synthetic timeout"),
                      QueryDeadlockError(2006, "synthetic disconnected"),
                      QueryDeadlockError("1213 synthetic numeric-looking text")):
            with self.subTest(error=repr(error)):
                self.assertFalse(self.b._inventory_transaction_abort(error))

    def test_missing_or_mock_framework_error_class_is_not_broad_exception_catch(self):
        for framework_class in (None, Mock()):
            with self.subTest(framework_class=repr(framework_class)), \
                 patch.object(self.frappe, "QueryDeadlockError", framework_class):
                self.assertFalse(self.b._inventory_transaction_abort(RuntimeError(1213, "synthetic")))

    def test_disabled_connection_is_reauthorized_and_never_marked_retry(self):
        self.after_full_rollback.side_effect = lambda: self.conn.update(active=0)
        out = self.fail_apply(QueryDeadlockError(1213, "synthetic"))
        self.assertEqual(out, {"status": "NeedsReview", "detail": "connection_inactive"})
        self.assertEqual(self.db.full_rollbacks, 1)
        self.assertEqual(self.db.savepoint_rollbacks, [])
        self.assertEqual(self.row.attempts, 0)
        self.assertNotIn("Retry", [values.get("status") for _, _, values in self.db.writes])
        self.assert_one_canonical_read_and_apply()

    def test_new_generation_is_requeued_without_overwriting_new_wakeup(self):
        self.after_full_rollback.side_effect = lambda: self.row.update(generation=8, attempts=4)
        out = self.fail_apply(QueryDeadlockError(1020, "synthetic"))
        self.assertEqual(out, {"status": "Pending", "detail": "newer_wakeup"})
        self.enqueue.assert_called_once_with(self.row.name)
        self.assertEqual(self.row.generation, 8)
        self.assertEqual(self.row.attempts, 4)
        self.assertEqual(self.db.writes, [])
        self.assertEqual(self.db.savepoint_rollbacks, [])
        self.assert_one_canonical_read_and_apply()

    def test_revoked_scope_after_rollback_cannot_write_retry_metadata(self):
        denied = PermissionError("Synthetic property grant revoked")
        self.after_full_rollback.side_effect = lambda: setattr(self.binding, "side_effect", denied)
        with self.assertRaises(PermissionError) as caught:
            self.fail_apply(QueryDeadlockError(1213, "synthetic"))
        self.assertIs(caught.exception, denied)
        self.assertEqual(self.db.writes, [])
        self.assertEqual(self.db.savepoint_rollbacks, [])
        self.assert_one_canonical_read_and_apply()

    def test_unknown_framework_error_propagates_unchanged_without_savepoint_mask_or_retry(self):
        error = QueryDeadlockError(2006, "Synthetic unknown database error")
        with self.assertRaises(QueryDeadlockError) as caught:
            self.fail_apply(error)
        self.assertIs(caught.exception, error)
        self.assertEqual(self.db.full_rollbacks, 0)
        self.assertEqual(self.db.savepoint_rollbacks, [])
        self.assertEqual(self.db.writes, [])
        self.enqueue.assert_not_called()
        self.assert_one_canonical_read_and_apply()

    def test_recovery_lock_conflict_is_not_blindly_retried_in_a_loop(self):
        recovery_error = QueryDeadlockError(1213, "Synthetic second conflict")
        self.db.lock_error_after_rollback = recovery_error
        with self.assertRaises(QueryDeadlockError) as caught:
            self.fail_apply(QueryDeadlockError(1020, "Synthetic first conflict"))
        self.assertIs(caught.exception, recovery_error)
        self.assertEqual(self.db.full_rollbacks, 1)
        self.assertEqual(self.db.savepoint_rollbacks, [])
        self.assertEqual(self.db.writes, [])
        self.assert_one_canonical_read_and_apply()

    def assert_terminal_state_preserved(self, status, detail, attempts, *, active=1, generation=7):
        terminal = {"status": status, "detail": detail, "attempts": attempts,
                    "finished_at": "2026-11-28 10:01:00.000000", "next_attempt_at": None}
        def terminal_after_abort():
            self.row.update(terminal, generation=generation)
            self.conn.update(active=active)
        self.after_full_rollback.side_effect = terminal_after_abort
        with patch.object(self.b, "_retry", wraps=self.b._retry) as retry:
            out = self.fail_apply(QueryDeadlockError(1213, "Synthetic concurrent worker finished"))
        self.assertEqual(out, {"status": status, "detail": detail})
        self.assertEqual(self.row.generation, generation)
        self.assertEqual({key: self.row[key] for key in terminal}, terminal)
        self.assertEqual(self.db.full_rollbacks, 1)
        self.assertEqual(self.db.savepoint_rollbacks, [])
        self.assertEqual(self.db.writes, [])
        self.enqueue.assert_not_called()
        retry.assert_not_called()
        self.assert_one_canonical_read_and_apply()

    def test_same_generation_applied_is_preserved_before_retry_limit(self):
        self.assert_terminal_state_preserved("Applied", "applied", self.b.MAX_ATTEMPTS - 1)

    def test_same_generation_applied_is_preserved_at_retry_limit(self):
        self.assert_terminal_state_preserved("Applied", "applied", self.b.MAX_ATTEMPTS)

    def test_same_generation_needs_review_is_preserved_before_retry_limit(self):
        self.assert_terminal_state_preserved("NeedsReview", "inventory_review", self.b.MAX_ATTEMPTS - 1)

    def test_same_generation_needs_review_is_preserved_at_retry_limit(self):
        self.assert_terminal_state_preserved("NeedsReview", "inventory_review", self.b.MAX_ATTEMPTS)

    def test_applied_result_is_preserved_when_connection_was_disabled(self):
        self.assert_terminal_state_preserved("Applied", "applied", self.b.MAX_ATTEMPTS, active=0)
        self.assertIn(("authorize", 0), self.events)

    def test_needs_review_result_is_preserved_when_connection_was_disabled(self):
        self.assert_terminal_state_preserved("NeedsReview", "inventory_review", self.b.MAX_ATTEMPTS - 1,
                                             active=0)
        self.assertIn(("authorize", 0), self.events)

    def test_applied_new_generation_is_not_requeued(self):
        self.assert_terminal_state_preserved("Applied", "applied", self.b.MAX_ATTEMPTS,
                                             generation=8)

    def test_needs_review_new_generation_is_not_requeued(self):
        self.assert_terminal_state_preserved("NeedsReview", "inventory_review", self.b.MAX_ATTEMPTS - 1,
                                             generation=8)

    def assert_terminal_does_not_bypass_revoked_binding(self, status, detail):
        denied = PermissionError("Synthetic terminal result with revoked binding")
        terminal = {"status": status, "detail": detail, "attempts": self.b.MAX_ATTEMPTS,
                    "generation": 8, "finished_at": "2026-11-28 10:02:00.000000"}
        def terminal_and_revoked_binding():
            self.row.update(terminal)
            self.binding.side_effect = denied
        self.after_full_rollback.side_effect = terminal_and_revoked_binding
        with patch.object(self.b, "_retry", wraps=self.b._retry) as retry, \
             self.assertRaises(PermissionError) as caught:
            self.fail_apply(QueryDeadlockError(1213, "Synthetic concurrent terminal result"))
        self.assertIs(caught.exception, denied)
        self.assertEqual({key: self.row[key] for key in terminal}, terminal)
        self.assertEqual(self.db.writes, [])
        self.assertEqual(self.db.full_rollbacks, 1)
        self.assertEqual(self.db.savepoint_rollbacks, [])
        self.enqueue.assert_not_called()
        retry.assert_not_called()
        self.assert_one_canonical_read_and_apply()

    def test_applied_terminal_result_cannot_bypass_binding_authorization(self):
        self.assert_terminal_does_not_bypass_revoked_binding("Applied", "applied")

    def test_needs_review_terminal_result_cannot_bypass_binding_authorization(self):
        self.assert_terminal_does_not_bypass_revoked_binding("NeedsReview", "inventory_review")

    def test_transaction_conflicts_respect_existing_retry_limit(self):
        self.row.attempts = self.b.MAX_ATTEMPTS - 1
        out = self.fail_apply(QueryDeadlockError(1213, "synthetic"))
        self.assertEqual(out, {"status": "NeedsReview", "detail": "retry_limit"})
        self.assertEqual(self.row.attempts, self.b.MAX_ATTEMPTS)
        self.assertEqual(self.db.full_rollbacks, 1)
        self.assertEqual(self.db.savepoint_rollbacks, [])
        self.assert_one_canonical_read_and_apply()


if __name__ == "__main__":
    unittest.main()
