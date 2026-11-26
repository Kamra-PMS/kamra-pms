"""Keep the manual payout REST surface in the finite AST-only Docs registry."""
import importlib.util
from pathlib import Path
import unittest

SPEC = importlib.util.spec_from_file_location(
    "manual_payout_docs_generator", Path(__file__).with_name("gen_api.py")
)
gen_api = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gen_api)


class ManualPayoutDocumentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = {m["module"]: m for m in gen_api.collect()}

    def test_registered_module_keeps_all_seven_governed_endpoints(self):
        self.assertIn("manual_payout", self.modules)
        self.assertTrue({"rr4", "apartment", "ota_finance_reconciliation"} <= self.modules.keys())
        endpoints = {e["name"]: e for e in self.modules["manual_payout"]["endpoints"]}
        self.assertEqual(set(endpoints), {
            "create_request", "list_requests", "detail", "approve", "record_payment", "evidence", "cancel"
        })
        self.assertFalse(any(e["guest"] for e in endpoints.values()))
        for name in ("create_request", "approve", "record_payment", "cancel"):
            self.assertEqual(endpoints[name]["method"], "POST")

    def test_financial_approval_documents_the_capability_and_finance_default(self):
        for module, name in (("manual_payout", "approve"), ("payables", "approve_vendor_bill")):
            endpoint = next(e for e in self.modules[module]["endpoints"] if e["name"] == name)
            self.assertEqual(endpoint["roles"][0], "Vendor Bill: approve_bills")
            self.assertIn("Finance", endpoint["roles"])
            self.assertNotIn("Front Desk", endpoint["roles"])
            self.assertNotIn("Housekeeping", endpoint["roles"])
            self.assertEqual(endpoint["required_permissions"][0]["doctype"], "Vendor Bill")
            self.assertEqual(endpoint["required_permissions"][0]["permission"], "approve_bills")


if __name__ == "__main__":
    unittest.main()
