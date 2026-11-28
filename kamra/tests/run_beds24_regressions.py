"""Existing Beds24 unit suites with an explicit synthetic Frappe boundary.

No native site, DB, credentials or provider is used. The new lifecycle harness
supplies the in-memory framework boundary; the existing test files are unchanged.
Run: python -B kamra/tests/run_beds24_regressions.py
"""

import importlib.util
import sys
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    harness = load("beds24_regression_fixture", ROOT / "kamra/tests/test_beds24_pool_lifecycle.py")
    fixture = harness.PoolLifecycleTests("runTest")
    fixture.setUp()
    import kamra
    missing = object()
    previous_core = getattr(kamra, "channel_manager", missing)
    try:
        kamra.channel_manager = fixture.core
        utils = fixture.frappe.utils
        utils.get_datetime = lambda value=None: datetime.fromisoformat(str(value)) if value else datetime(2026, 12, 1)
        utils.now_datetime = lambda: datetime(2026, 12, 1)
        utils.now = lambda: "2026-12-01 00:00:00"
        utils.get_system_timezone = lambda: "UTC"
        fixture.frappe.log_error = Mock()
        fixture.frappe.cache = types.SimpleNamespace(get_value=lambda *args, **kwargs: None)
        sys.modules["kamra.beds24_tenant"].assert_connection_binding = Mock()
        with patch.dict(sys.modules, {
            "frappe.tests": types.SimpleNamespace(UnitTestCase=unittest.TestCase),
            "kamra.channels.beds24": harness.boundary.beds24,
        }):
            suite = unittest.TestSuite()
            for name in ("test_beds24_bookings", "test_beds24_outbox"):
                module = load("synthetic_regression_" + name, ROOT / "kamra/tests" / (name + ".py"))
                suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(module))
            result = unittest.TextTestRunner(verbosity=1).run(suite)
        fixture.http.assert_not_called()
    finally:
        if previous_core is missing:
            delattr(kamra, "channel_manager")
        else:
            kamra.channel_manager = previous_core
        fixture.doCleanups()
    sys.exit(0 if result.wasSuccessful() else 1)
