"""Offline contract checks through the public hotel-finance Python entry points.

These tests run real Kamra modules and their real require_perm wrappers against
an in-memory Frappe dependency double. They exercise fail-closed boundaries;
they are NOT evidence of a migrated Frappe site, real SQL locking, or HTTP/CSRF.
Run: python -B -m unittest kamra.tests.test_hotel_finance_entrypoints -v
"""
from __future__ import annotations

import importlib
import sys
import types
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch


class ValidationError(Exception):
    pass


class PermissionError(ValidationError):
    pass


class Row(dict):
    def __getattr__(self, key):
        return self.get(key)

    def __setattr__(self, key, value):
        self[key] = value

    def is_new(self):
        return bool(self.get("_new", False))

    def as_dict(self):
        return dict(self)


class FakeDB:
    def __init__(self, env):
        self.env = env
        self.writes = []

    def get_value(self, doctype, filters, fieldname="name", as_dict=False, **kwargs):
        matches = self.env.select(doctype, filters)
        if not matches:
            return None
        row = matches[0]
        if isinstance(fieldname, (tuple, list)):
            values = [row.get(k) for k in fieldname]
            return Row(zip(fieldname, values)) if as_dict else tuple(values)
        return row.get(fieldname)

    def exists(self, doctype, filters=None):
        rows = self.env.select(doctype, filters)
        return rows[0].name if rows else None

    def set_value(self, doctype, name, fieldname, value=None, **kwargs):
        self.writes.append((doctype, name, fieldname, value))
        row = self.env.docs[(doctype, name)]
        row.update(fieldname if isinstance(fieldname, dict) else {fieldname: value})

    def sql(self, *args, **kwargs):
        raise AssertionError("Unexpected SQL in a fail-closed contract check")

    def savepoint(self, name):
        pass

    def rollback(self, **kwargs):
        pass


class OfflineEnvironment:
    def __init__(self):
        self.docs = {}
        self.permissions = True
        self.allowed = None
        self.db = FakeDB(self)
        self.frappe = types.ModuleType("frappe")
        self.frappe.__path__ = []
        self.frappe.db = self.db
        self.frappe.session = Row(user="finance@test.invalid")
        self.frappe.flags = Row()
        self.frappe.local = Row()
        self.frappe.conf = Row()
        self.frappe.ValidationError = ValidationError
        self.frappe.PermissionError = PermissionError
        self.frappe._ = lambda value: value
        self.frappe.throw = self.throw
        self.frappe.whitelist = lambda *args, **kwargs: lambda fn: fn
        self.frappe.has_permission = lambda *args, **kwargs: self.permissions
        self.frappe.get_roles = lambda *args, **kwargs: ["Finance"]
        self.frappe.get_doc = self.get_doc
        self.frappe.get_cached_doc = self.get_doc
        self.frappe.get_cached_value = self.db.get_value
        self.frappe.get_all = self.get_all
        self.frappe.get_meta = lambda *args, **kwargs: Row(permissions=[])
        self.frappe.parse_json = lambda value: __import__("json").loads(value) if isinstance(value, str) else value
        self.frappe.log_error = lambda *args, **kwargs: None
        self.utils = types.ModuleType("frappe.utils")
        self.utils.cint = lambda value=0: int(value or 0)
        self.utils.flt = lambda value=0, precision=None: round(float(value or 0), precision) if precision is not None else float(value or 0)
        self.utils.nowdate = lambda: "2031-03-12"
        self.utils.now_datetime = lambda: datetime(2031, 3, 12, 12)
        self.utils.getdate = lambda value=None: date.fromisoformat(str(value or "2031-03-12")[:10])
        self.utils.add_days = lambda value, days: str(self.utils.getdate(value) + timedelta(days=days))
        self.utils.date_diff = lambda end, start: (self.utils.getdate(end) - self.utils.getdate(start)).days
        self.utils.add_to_date = lambda value, **kwargs: value
        self.utils.get_datetime = lambda value=None: datetime.fromisoformat(str(value)) if value else self.utils.now_datetime()
        self.utils.formatdate = lambda value, *args, **kwargs: str(value)
        self.frappe.utils = self.utils
        perms = types.ModuleType("frappe.core.doctype.user_permission.user_permission")
        perms.get_user_permissions = lambda user=None: {"Property": [{"doc": prop} for prop in self.allowed]} if self.allowed is not None else {}
        self.modules = {
            "frappe": self.frappe,
            "frappe.utils": self.utils,
            "frappe.core.doctype.user_permission.user_permission": perms,
        }
        # These unrelated import-time dependencies are never exercised.
        day_use = types.ModuleType("kamra.day_use")
        day_use.hhmm = lambda value: value
        self.modules["kamra.day_use"] = day_use
        install = types.ModuleType("kamra.install")
        install.AGENT_EMAIL = "agent@test.invalid"
        self.modules["kamra.install"] = install
        self.add("Property", "PROP-A", currency="THB", business_date="2031-03-12")
        self.add("Property", "PROP-B", currency="THB", business_date="2031-03-12")

    @staticmethod
    def throw(message, exc=ValidationError, **kwargs):
        raise exc(message)

    def add(self, doctype, name, **fields):
        row = Row(doctype=doctype, name=name, **fields)
        self.docs[(doctype, name)] = row
        return row

    def select(self, doctype, filters=None):
        rows = [row for (dt, _), row in self.docs.items() if dt == doctype]
        if isinstance(filters, str):
            return [row for row in rows if row.name == filters]
        if not filters:
            return rows
        def matches(row):
            for key, expected in filters.items():
                actual = row.get(key)
                if isinstance(expected, (tuple, list)):
                    op, value = expected
                    if op == "in" and actual not in value:
                        return False
                    if op == "not in" and actual in value:
                        return False
                    if op == "!=" and actual == value:
                        return False
                    if op == "<=" and str(actual) > str(value):
                        return False
                    if op == ">=" and str(actual) < str(value):
                        return False
                elif actual != expected:
                    return False
            return True
        return [row for row in rows if matches(row)]

    def get_doc(self, doctype, name=None, **kwargs):
        if isinstance(doctype, dict):
            raise AssertionError("Unexpected document write in fail-closed contract check")
        return self.docs[(doctype, name)]

    def get_all(self, doctype, filters=None, fields=None, pluck=None, **kwargs):
        rows = self.select(doctype, filters)
        if pluck:
            return [row.get(pluck) for row in rows]
        return [Row({field: row.get(field) for field in fields}) if fields and fields != ["*"] else row for row in rows]


class HotelFinanceEntrypointContractTest(unittest.TestCase):
    def setUp(self):
        self.env = OfflineEnvironment()
        # Modules under test must resolve this test's dependency double afresh.
        saved = dict(sys.modules)
        kamra_package = importlib.import_module("kamra")
        package_state = dict(vars(kamra_package))
        def restore_modules():
            sys.modules.clear()
            sys.modules.update(saved)
            vars(kamra_package).clear()
            vars(kamra_package).update(package_state)
        self.addCleanup(restore_modules)
        for name in list(sys.modules):
            if name in ("kamra.api", "kamra.authz", "kamra.business_date", "kamra.ota_finance", "kamra.ota_finance_money", "kamra.ota_finance_reconciliation", "kamra.notifications", "kamra.ledger", "kamra.localization", "kamra.cashier", "kamra.custom_reports", "kamra.erpnext_bridge", "kamra.hotel_finance_reports"):
                del sys.modules[name]
        sys.modules.update(self.env.modules)
        self.api = importlib.import_module("kamra.api")
        # PIN policy is an unrelated dependency; never read real site settings
        # if these offline checks are discovered inside a bench test process.
        pin = patch.object(self.api, "_pin_guard")
        pin.start()
        self.addCleanup(pin.stop)

    def test_ordinary_receipt_rejects_an_ota_transfer_mode_without_posting(self):
        self.env.add("Folio", "F-A", property="PROP-A", payments=[], balance=1000, reservation=None)
        with self.assertRaisesRegex(ValidationError, "OTA|Hotel Finance|noncash|transfer"):
            self.api.add_folio_payment("F-A", "OTA Prepaid", "1000.00")
        self.assertEqual(self.env.db.writes, [])

    def test_public_refund_cannot_turn_an_ota_transfer_into_guest_cash(self):
        payment = Row(name="PAY-OTA", payment_kind="Payment", mode="OTA Prepaid", amount=1000)
        self.env.add("Folio", "F-A", property="PROP-A", payments=[payment], balance=-1000)
        with self.assertRaisesRegex(ValidationError, "OTA|transfer|Hotel Finance"):
            self.api.refund_folio_payment("F-A", amount="1000.00", mode="Cash", payment_row="PAY-OTA")
        self.assertEqual(self.env.db.writes, [])

    def test_public_refund_cannot_turn_company_credit_into_guest_cash(self):
        payment = Row(name="PAY-AR", payment_kind="Payment", mode="Company Credit", amount=1000)
        self.env.add("Folio", "F-A", property="PROP-A", payments=[payment], balance=-1000)
        with self.assertRaisesRegex(ValidationError, "Company|credit|transfer|AR"):
            self.api.refund_folio_payment("F-A", amount="1000.00", mode="Cash", payment_row="PAY-AR")
        self.assertEqual(self.env.db.writes, [])

    def test_normal_receipt_keeps_real_permission_wrapper(self):
        self.env.permissions = False
        with self.assertRaises(PermissionError):
            self.api.add_folio_payment("F-A", "OTA Prepaid", "1000.00")
        self.assertEqual(self.env.db.writes, [])

    def test_normal_receipt_keeps_real_property_scope_wrapper(self):
        self.env.allowed = {"PROP-A"}
        self.env.add("Folio", "F-B", property="PROP-B", payments=[], balance=1000)
        with self.assertRaises(PermissionError):
            self.api.add_folio_payment("F-B", "OTA Prepaid", "1000.00")
        self.assertEqual(self.env.db.writes, [])

    def test_agoda_collected_room_cannot_be_received_again_before_claim_review(self):
        self.env.add("Reservation", "R-A", property="PROP-A", channel="Agoda", is_pay_at_hotel=0)
        self.env.add("Folio", "F-A", property="PROP-A", reservation="R-A", balance=1000, payments=[])
        with self.assertRaisesRegex(ValidationError, "Agoda collected|receivable"):
            self.api.add_folio_payment("F-A", "Cash", "1000.00")
        self.assertEqual(self.env.db.writes, [])

    def _assert_receipt_reaches_existing_mode_validation(self, *, folio="F-A", amount="1000.00", kind="Payment"):
        class ExistingModeValidationReached(Exception):
            pass
        localization = types.ModuleType("kamra.localization")
        def reached(*args, **kwargs):
            raise ExistingModeValidationReached
        localization.assert_payment_mode = reached
        sys.modules["kamra.localization"] = localization
        with patch.object(self.api, "_pin_guard"), self.assertRaises(ExistingModeValidationReached):
            self.api.add_folio_payment(folio, "Cash", amount, kind=kind)
        self.assertEqual(self.env.db.writes, [])

    def test_security_deposit_passes_new_guard_and_reaches_existing_mode_validation(self):
        self.env.add("Reservation", "R-A", property="PROP-A", channel="Agoda", is_pay_at_hotel=0)
        self.env.add("Folio", "F-A", property="PROP-A", reservation="R-A", balance=1000, payments=[])
        self._assert_receipt_reaches_existing_mode_validation(amount="500.00", kind="Security Deposit")

    def test_property_collect_guest_receipt_passes_new_guard(self):
        self.env.add("Reservation", "R-A", property="PROP-A", channel="Agoda", is_pay_at_hotel=1)
        self.env.add("Folio", "F-A", property="PROP-A", reservation="R-A", balance=1000, payments=[])
        self._assert_receipt_reaches_existing_mode_validation()

    def test_agoda_guest_extras_remain_payable_on_separate_folio(self):
        self.env.add("Reservation", "R-A", property="PROP-A", channel="Agoda", is_pay_at_hotel=0)
        self.env.add("Folio", "F-A", property="PROP-A", reservation="R-A", balance=100,
                     charges=[Row(charge_type="Laundry")], payments=[])
        self._assert_receipt_reaches_existing_mode_validation(amount="100.00")

    def test_editable_booking_flags_cannot_bypass_existing_collect_claim(self):
        self.env.add("DocType", "OTA Finance Claim")
        self.env.add("OTA Finance Claim", "C-A", property="PROP-A", reservation="R-A", folio="F-A", collection_mode="Agoda Collect")
        self.env.add("Reservation", "R-A", property="PROP-A", channel="Direct", is_pay_at_hotel=1)
        self.env.add("Folio", "F-A", property="PROP-A", reservation="R-A", balance=0,
                     charges=[Row(charge_type="Room")], payments=[])
        with patch.object(self.api, "_pin_guard"), self.assertRaisesRegex(ValidationError, "again|outstanding"):
            self.api.add_folio_payment("F-A", "Cash", "1000.00")
        self.assertEqual(self.env.db.writes, [])

    def test_claim_on_another_folio_does_not_authorize_duplicate_room_receipt(self):
        self.env.add("DocType", "OTA Finance Claim")
        self.env.add("OTA Finance Claim", "C-A", property="PROP-A", reservation="R-A", folio="F-CLAIMED", collection_mode="Agoda Collect")
        self.env.add("Reservation", "R-A", property="PROP-A", channel="Agoda", is_pay_at_hotel=0)
        self.env.add("Folio", "F-A", property="PROP-A", reservation="R-A", balance=1000,
                     charges=[Row(charge_type="Room")], payments=[])
        with patch.object(self.api, "_pin_guard"), self.assertRaisesRegex(ValidationError, "claim|room|receivable|review"):
            self.api.add_folio_payment("F-A", "Cash", "1000.00")
        self.assertEqual(self.env.db.writes, [])

    def test_public_untargeted_refund_excludes_the_expected_ota_transfer(self):
        payment = Row(name="PAY-OTA", payment_kind="Payment", mode="OTA Prepaid", amount=1000)
        self.env.add("Folio", "F-A", property="PROP-A", payments=[payment], balance=-1000, status="Open")
        ledger = importlib.import_module("kamra.ledger")
        localization = types.ModuleType("kamra.localization")
        localization.money_text = lambda property, value: f"THB {value:.2f}"
        sys.modules["kamra.localization"] = localization
        with patch.object(self.api, "_pin_guard"), patch.object(ledger, "require_reason", return_value="Synthetic refund"):
            with self.assertRaisesRegex(ValidationError, "Only .*0.00.*collected"):
                self.api.refund_folio_payment("F-A", amount="1000.00", mode="Cash", reason="Synthetic refund")
        self.assertEqual(self.env.db.writes, [])

    def test_ota_transfer_notification_describes_receivable_without_receiving_cash(self):
        notifications = importlib.import_module("kamra.notifications")
        before = Row(name="F-A", payments=[], charges=[])
        transfer = Row(name="PAY-OTA", payment_kind="Payment", mode="OTA Prepaid", amount=1000)
        doc = Row(doctype="Folio", name="F-A", property="PROP-A", payments=[transfer], charges=[])
        doc.get_doc_before_save = lambda: before
        with patch.object(notifications, "record") as record, patch.object(notifications, "_money", return_value="1,000"):
            notifications.on_folio_update(doc)
        subject = record.call_args.args[2]
        self.assertIn("receivable", subject)
        self.assertNotIn("received", subject)

    def test_claim_preview_keeps_property_scope(self):
        claims = importlib.import_module("kamra.ota_finance")
        self.env.allowed = {"PROP-A"}
        self.env.add("Folio", "F-B", property="PROP-B")
        with self.assertRaises(PermissionError):
            claims.preview_claim("PROP-A", "F-B")
        self.assertEqual(self.env.db.writes, [])

    def test_claim_preview_blocks_unsupported_currency_before_source_read(self):
        claims = importlib.import_module("kamra.ota_finance")
        self.env.docs[("Property", "PROP-A")].currency = "JPY"
        self.env.add("Folio", "F-A", property="PROP-A")
        with self.assertRaisesRegex(ValidationError, "two-decimal|zero/three"):
            claims.preview_claim("PROP-A", "F-A")
        self.assertEqual(self.env.db.writes, [])

    def _cash_query_double(self, *, cashier_rows=(), folio_rows=()):
        # Only model the explicit transfer exclusion predicate for these
        # offline checks; MariaDB execution remains an integration gate.
        def query(sql, *args, **kwargs):
            if "GROUP BY network" in sql:
                return []
            if "tabCashier Transaction" in sql:
                return list(cashier_rows)
            if "tabFolio Payment" in sql:
                if "NOT IN ('OTA Prepaid', 'Company Credit')" in sql:
                    return [row for row in folio_rows if row.mode not in ("OTA Prepaid", "Company Credit")]
                return list(folio_rows)
            raise AssertionError(f"Unexpected SQL: {sql}")
        return query

    def test_claim_only_cash_summary_fallback_reports_zero_money_received(self):
        cashier = importlib.import_module("kamra.cashier")
        expected_transfer = Row(mode="OTA Prepaid", txns=1, total=1000)
        with patch.object(self.env.db, "sql", side_effect=self._cash_query_double(folio_rows=[expected_transfer])):
            result = cashier.cash_summary_v2("PROP-A", "2031-03-12")
        self.assertEqual(result["source"], "folio")
        self.assertEqual(result["modes"], [])
        self.assertEqual(result["grand_total"], 0)

    def test_legacy_cashier_transfer_rows_do_not_inflate_receipt_summary(self):
        cashier = importlib.import_module("kamra.cashier")
        rows = [Row(mode="OTA Prepaid", kind="Payment", txns=1, total=1000),
                Row(mode="Company Credit", kind="Payment", txns=1, total=2000),
                Row(mode="Cash", kind="Payment", txns=1, total=100),
                Row(mode="Cash", kind="Refund", txns=1, total=-10)]
        with patch.object(self.env.db, "sql", side_effect=self._cash_query_double(cashier_rows=rows)):
            result = cashier.cash_summary_v2("PROP-A", "2031-03-12")
        self.assertEqual(result["grand_total"], 90)
        self.assertEqual(result["modes"], [{"mode": "Cash", "txns": 2, "total": 90.0}])

    def test_legacy_public_cash_summary_fallback_excludes_receivable_transfers(self):
        cashier = importlib.import_module("kamra.cashier")
        rows = [Row(mode="OTA Prepaid", txns=1, total=1000),
                Row(mode="Company Credit", txns=1, total=2000),
                Row(mode="Cash", txns=1, total=100)]
        with patch.object(cashier, "cash_summary_v2", side_effect=RuntimeError("Synthetic legacy path")), \
                patch.object(self.env.db, "sql", side_effect=self._cash_query_double(folio_rows=rows)):
            result = self.api.cash_summary("PROP-A", "2031-03-12")
        self.assertEqual(result["grand_total"], 100)
        self.assertEqual([row.mode for row in result["modes"]], ["Cash"])

    def test_saved_collections_dataset_excludes_receivable_transfers(self):
        pos = types.ModuleType("kamra.pos")
        pos._full_name = pos._served_by = lambda value: value
        crs = types.ModuleType("kamra.crs")
        crs.assert_property_access = importlib.import_module("kamra.authz").assert_property_access
        sys.modules["kamra.pos"], sys.modules["kamra.crs"] = pos, crs
        reports = importlib.import_module("kamra.custom_reports")
        rows = [Row(mode="OTA Prepaid", amount=1000), Row(mode="Company Credit", amount=2000), Row(mode="Cash", amount=100)]
        with patch.object(self.env.db, "sql", side_effect=self._cash_query_double(folio_rows=rows)):
            result = reports._fetch_payments("PROP-A", "2031-03-12", "2031-03-12")
        self.assertEqual([row.mode for row in result], ["Cash"])

    def test_erpnext_public_day_post_blocks_ota_sources_before_any_transmission(self):
        bridge = importlib.import_module("kamra.erpnext_bridge")
        for source in ("OTA Finance Claim", "OTA Finance Allocation"):
            self.env.docs = {key: row for key, row in self.env.docs.items() if key[0] != "Folio Ledger Entry"}
            self.env.add("Folio Ledger Entry", "LE-OTA", property="PROP-A", business_date="2031-03-11", source_doctype=source)
            with patch.object(bridge, "erpnext_installed", return_value=True), \
                    patch.object(bridge, "_closed_date", return_value="2031-03-11"), \
                    patch.object(bridge, "_day_rows") as load_rows, \
                    patch.object(bridge, "_post_journal") as transmit:
                with self.assertRaisesRegex(ValidationError, "OTA_FINANCE_GL_REVIEW"):
                    bridge.post_daily_journal("PROP-A", "2031-03-11")
                load_rows.assert_not_called()
                transmit.assert_not_called()

    def test_erpnext_preview_does_not_claim_unverified_ota_compatibility(self):
        bridge = importlib.import_module("kamra.erpnext_bridge")
        self.env.add("Folio Ledger Entry", "LE-OTA", property="PROP-A", business_date="2031-03-11", source_doctype="OTA Finance Claim")
        with patch.object(bridge, "_day_rows") as load_rows:
            with self.assertRaisesRegex(ValidationError, "OTA_FINANCE_GL_REVIEW"):
                bridge.preview_daily_journal("PROP-A", "2031-03-11")
            load_rows.assert_not_called()

    def test_erpnext_no_ota_day_retains_existing_path(self):
        bridge = importlib.import_module("kamra.erpnext_bridge")
        self.env.add("Folio Ledger Entry", "LE-ROOM", property="PROP-A", business_date="2031-03-11", source_doctype="Folio Charge")
        # An OTA entry at another property/day must not block this date.
        self.env.add("Folio Ledger Entry", "LE-OTHER", property="PROP-B", business_date="2031-03-11", source_doctype="OTA Finance Claim")
        with patch.object(bridge, "erpnext_installed", return_value=True), \
                patch.object(bridge, "_closed_date", return_value="2031-03-11"), \
                patch.object(bridge, "_day_rows", return_value=[]) as load_rows, \
                patch.object(bridge, "account_map", return_value={}), \
                patch.object(bridge, "_post_journal") as transmit:
            self.assertEqual(bridge.post_daily_journal("PROP-A", "2031-03-11"),
                             {"status": "nothing_to_post", "business_date": "2031-03-11"})
            load_rows.assert_called_once_with("PROP-A", "2031-03-11")
            transmit.assert_not_called()

    def test_erpnext_claim_linked_commission_bill_is_blocked_before_supplier_or_post(self):
        bridge = importlib.import_module("kamra.erpnext_bridge")
        self.env.add("DocType", "OTA Finance Claim")
        self.env.add("OTA Finance Claim", "C-A", property="PROP-A", vendor_bill="VB-A")
        self.env.add("Vendor Bill", "VB-A", property="PROP-A", status="Approved")
        with patch.object(bridge, "erpnext_installed", return_value=True), \
                patch.object(bridge, "_setting", return_value=1), \
                patch.object(bridge, "_supplier") as supplier, \
                patch.object(bridge, "_post_journal") as transmit:
            with self.assertRaisesRegex(ValidationError, "OTA_FINANCE_GL_REVIEW"):
                bridge.sync_vendor_bill("VB-A")
            supplier.assert_not_called()
            transmit.assert_not_called()

    def test_erpnext_ordinary_commission_bill_keeps_existing_mapping_path(self):
        bridge = importlib.import_module("kamra.erpnext_bridge")
        self.env.add("DocType", "OTA Finance Claim")
        self.env.add("OTA Finance Claim", "C-OTHER", property="PROP-B", vendor_bill="VB-OTHER")
        self.env.add("Vendor Bill", "VB-A", property="PROP-A", status="Approved", expense_category="Commissions & Marketing",
                     amount=100, total=100, tax_amount=0, vendor_name="Synthetic Agoda", bill_date="2031-03-11", payments=[])
        accounts = {"Commissions & Marketing": "Expenses", "Creditors": "Payable"}
        with patch.object(bridge, "erpnext_installed", return_value=True), \
                patch.object(bridge, "_setting", return_value=1), \
                patch.object(bridge, "account_map", return_value=accounts), \
                patch.object(bridge, "_supplier", return_value="SUPPLIER-FAKE"), \
                patch.object(bridge, "_post_journal", return_value={"status": "already_posted"}) as transmit:
            self.assertEqual(bridge.sync_vendor_bill("VB-A"), [{"status": "already_posted"}])
            transmit.assert_called_once()
        self.assertEqual(self.env.db.writes, [])

    def test_finance_close_does_not_relabel_old_thb_claim_as_new_usd_home_currency(self):
        reports = importlib.import_module("kamra.hotel_finance_reports")
        money_module = importlib.import_module("kamra.ota_finance_money")
        self.env.docs[("Property", "PROP-A")].currency = "USD"
        self.env.add("OTA Finance Claim", "C-THB", property="PROP-A", business_date="2031-03-12", currency="THB")
        with patch.object(reports, "_sales") as sales, patch.object(reports, "_cashier") as cashier, \
                patch.object(money_module, "digest") as digest:
            for endpoint in (reports.daily_close, reports.export_close):
                with self.assertRaisesRegex(ValidationError, "source currency.*home currency"):
                    endpoint("PROP-A", "2031-03-12")
            sales.assert_not_called()
            cashier.assert_not_called()
            digest.assert_not_called()
        self.assertEqual(self.env.db.writes, [])

    def test_finance_close_rejects_old_statement_currency_without_any_claim(self):
        reports = importlib.import_module("kamra.hotel_finance_reports")
        money_module = importlib.import_module("kamra.ota_finance_money")
        self.env.docs[("Property", "PROP-A")].currency = "USD"
        self.env.add("OTA Statement Import", "I-THB", property="PROP-A", business_date="2031-03-12", status="Pending Review")
        self.env.add("OTA Statement Row", "BANK-THB", property="PROP-A", statement_import="I-THB", currency="THB")
        with patch.object(reports, "_sales") as sales, patch.object(reports, "_cashier") as cashier, \
                patch.object(money_module, "digest") as digest:
            for endpoint in (reports.daily_close, reports.export_close):
                with self.assertRaisesRegex(ValidationError, "source currency.*home currency"):
                    endpoint("PROP-A", "2031-03-12")
            sales.assert_not_called()
            cashier.assert_not_called()
            digest.assert_not_called()
        self.assertEqual(self.env.db.writes, [])

    def test_finance_close_rejects_old_allocation_currency_before_totals(self):
        reports = importlib.import_module("kamra.hotel_finance_reports")
        money_module = importlib.import_module("kamra.ota_finance_money")
        self.env.docs[("Property", "PROP-A")].currency = "USD"
        self.env.add("OTA Finance Allocation", "A-THB", property="PROP-A", business_date="2031-03-12", currency="THB")
        with patch.object(reports, "_sales") as sales, patch.object(reports, "_cashier") as cashier, \
                patch.object(money_module, "digest") as digest:
            for endpoint in (reports.daily_close, reports.export_close):
                with self.assertRaisesRegex(ValidationError, "source currency.*home currency"):
                    endpoint("PROP-A", "2031-03-12")
            sales.assert_not_called()
            cashier.assert_not_called()
            digest.assert_not_called()
        self.assertEqual(self.env.db.writes, [])

    def test_document_json_flags_do_not_unlock_managed_writes(self):
        helper = importlib.import_module("kamra.ota_finance_money")
        malicious = Row(_new=True, flags=Row(ignore_permissions=True, ota_finance_managed_write=True))
        with self.assertRaises(PermissionError):
            helper.assert_managed(malicious)
        with helper.managed_write():
            helper.assert_managed(malicious)
        with self.assertRaises(PermissionError):
            helper.assert_managed(malicious)

    def test_managed_source_edits_are_rejected_even_inside_the_service(self):
        helper = importlib.import_module("kamra.ota_finance_money")
        with helper.managed_write(), self.assertRaisesRegex(ValidationError, "immutable"):
            helper.assert_managed(Row(_new=False), immutable=True)



class HotelFinanceHookCompositionTests(unittest.TestCase):
    """Registration metadata stays additive across the sibling PMS features."""

    _inventory_types = (
        "Reservation", "Nightly Sales Policy", "Room", "Room Type",
        "Room Block", "Sellable Unit", "Group Booking", "Channel Manager Connection",
    )
    _inventory_mixin = "kamra.inventory_lock.InventoryLockMixin"
    _payout_mixin = "kamra.manual_payout_file.ProtectedManualPayoutFile"
    _statement_mixin = "kamra.ota_finance_file.ProtectedStatementFile"
    _statement_handler = "kamra.ota_finance_reconciliation.protect_statement_file"
    _guarded_events = ("validate", "on_trash", "before_rename")
    _share_events = ("before_insert", "before_validate", "validate")
    _share_handler = "kamra.ota_finance_reconciliation.protect_statement_share"

    @staticmethod
    def _production_registration():
        import ast
        from pathlib import Path

        path = Path(__file__).resolve().parents[1] / "hooks.py"
        source = path.read_text()
        start = source.index("# Guard original statement bytes")
        end = source.index("# The notification bell (kamra.notifications):", start)
        tree = ast.parse(source[start:end], filename=str(path))
        first = next(
            index for index, node in enumerate(tree.body)
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "extend_doctype_class"
                    for target in node.targets)
        )
        # Execute the real registration statements, including their cleanup,
        # without importing hooks.py or a Frappe/site dependency.
        selected = ast.Module(body=tree.body[first:], type_ignores=[])
        return compile(ast.fix_missing_locations(selected), str(path), "exec")

    def _namespace(self):
        classes = {doctype: [self._inventory_mixin] for doctype in self._inventory_types}
        classes.update({"File": [self._payout_mixin, "other.FileMixin"],
                        "Other DocType": ["other.KeepMixin"]})
        return {
            "extend_doctype_class": classes,
            "doc_events": {
                "File": {
                    "validate": ["kamra.manual_payout.protect_evidence", "other.validate"],
                    "on_trash": "kamra.manual_payout.protect_delete",
                    "before_rename": ("kamra.manual_payout.protect_rename", "other.rename"),
                    "before_insert": ["kamra.manual_payout.protect_evidence"],
                    "after_insert": "other.after_insert",
                },
                "DocShare": {"before_insert": ["kamra.manual_payout.protect_share"],
                             "before_validate": "other.share_guard",
                             "validate": ("other.validate_share",),
                             "on_trash": "other.share_cleanup"},
                "Reservation": {"before_save": "other.inventory_guard"},
                "Other DocType": {"on_update": ["other.keep_event"]},
            },
            "has_permission": {
                "File": ["frappe.core.doctype.file.file.has_permission",
                         "kamra.manual_payout.file_has_permission"],
                "Reservation": "kamra.authz.property_has_permission",
            },
            "permission_query_conditions": {
                "File": ["frappe.core.doctype.file.file.get_permission_query_conditions",
                         "kamra.manual_payout.file_query_conditions"],
                "Other DocType": "other.query",
            },
        }

    def test_inventory_and_unrelated_class_extensions_survive_statement_registration(self):
        space = self._namespace()
        exec(self._production_registration(), space)
        for doctype in self._inventory_types:
            with self.subTest(doctype=doctype):
                self.assertEqual(space["extend_doctype_class"].get(doctype), [self._inventory_mixin])
        self.assertEqual(space["extend_doctype_class"].get("Other DocType"), ["other.KeepMixin"])
        self.assertEqual(space["extend_doctype_class"]["File"],
                         [self._payout_mixin, "other.FileMixin", self._statement_mixin])

    def test_existing_file_lifecycle_guards_and_other_events_survive(self):
        space = self._namespace()
        exec(self._production_registration(), space)
        events = space["doc_events"]["File"]
        self.assertEqual(events["validate"],
                         ["kamra.manual_payout.protect_evidence", "other.validate", self._statement_handler])
        self.assertEqual(events["on_trash"],
                         ["kamra.manual_payout.protect_delete", self._statement_handler])
        self.assertEqual(events["before_rename"],
                         ["kamra.manual_payout.protect_rename", "other.rename", self._statement_handler])
        self.assertEqual(events["before_insert"], ["kamra.manual_payout.protect_evidence"])
        self.assertEqual(events["after_insert"], "other.after_insert")
        shares = space["doc_events"]["DocShare"]
        self.assertEqual(shares["before_insert"], ["kamra.manual_payout.protect_share", self._share_handler])
        self.assertEqual(shares["before_validate"], ["other.share_guard", self._share_handler])
        self.assertEqual(shares["validate"], ["other.validate_share", self._share_handler])
        self.assertEqual(shares["on_trash"], "other.share_cleanup")
        self.assertEqual(space["doc_events"]["Reservation"], {"before_save": "other.inventory_guard"})
        self.assertEqual(space["doc_events"]["Other DocType"], {"on_update": ["other.keep_event"]})

    def test_registration_is_idempotent_when_run_again(self):
        import copy

        space = self._namespace()
        block = self._production_registration()
        exec(block, space)
        first_classes = copy.deepcopy(space["extend_doctype_class"])
        first_events = copy.deepcopy(space["doc_events"])
        exec(block, space)
        self.assertEqual(space["extend_doctype_class"], first_classes)
        self.assertEqual(space["doc_events"], first_events)
        self.assertEqual(space["extend_doctype_class"]["File"].count(self._statement_mixin), 1)
        for event in self._guarded_events:
            self.assertEqual(space["doc_events"]["File"][event].count(self._statement_handler), 1)
        for event in self._share_events:
            self.assertEqual(space["doc_events"]["DocShare"][event].count(self._share_handler), 1)

    def test_string_list_tuple_and_none_inputs_keep_every_prior_handler(self):
        block = self._production_registration()
        for class_value in ("other.FileMixin", ["other.FileMixin"],
                            ("other.FileMixin",), None):
            for event_value in ("other.guard", ["other.guard"], ("other.guard",), None):
                with self.subTest(classes=class_value, event=event_value):
                    space = self._namespace()
                    space["extend_doctype_class"]["File"] = class_value
                    space["doc_events"]["File"] = dict.fromkeys(self._guarded_events, event_value)
                    space["doc_events"]["DocShare"] = dict.fromkeys(self._share_events, event_value)
                    exec(block, space)
                    expected_classes = ([] if class_value is None else ["other.FileMixin"])
                    self.assertEqual(space["extend_doctype_class"]["File"],
                                     expected_classes + [self._statement_mixin])
                    expected_handlers = ([] if event_value is None else ["other.guard"])
                    for event in self._guarded_events:
                        self.assertEqual(space["doc_events"]["File"][event],
                                         expected_handlers + [self._statement_handler])
                    for event in self._share_events:
                        self.assertEqual(space["doc_events"]["DocShare"][event],
                                         expected_handlers + [self._share_handler])

    def test_missing_file_maps_are_created_without_repeating_existing_statement_guards(self):
        space = {"doc_events": {}, "has_permission": {}, "permission_query_conditions": {}}
        block = self._production_registration()
        exec(block, space)
        self.assertEqual(space["extend_doctype_class"], {"File": [self._statement_mixin]})
        self.assertEqual(space["doc_events"],
                         {"File": {event: [self._statement_handler] for event in self._guarded_events},
                          "DocShare": {event: [self._share_handler] for event in self._share_events}})
        # Preexisting registration from another merge must also deduplicate.
        space["extend_doctype_class"]["File"] = (self._statement_mixin, self._payout_mixin)
        space["doc_events"]["File"]["validate"] = (self._statement_handler, "other.guard")
        exec(block, space)
        self.assertEqual(space["extend_doctype_class"]["File"],
                         [self._statement_mixin, self._payout_mixin])
        self.assertEqual(space["doc_events"]["File"]["validate"],
                         [self._statement_handler, "other.guard"])

    def test_registration_does_not_replace_or_mutate_permission_hook_maps(self):
        import copy

        space = self._namespace()
        permissions = space["has_permission"]
        queries = space["permission_query_conditions"]
        before_permissions, before_queries = copy.deepcopy(permissions), copy.deepcopy(queries)
        exec(self._production_registration(), space)
        self.assertIs(space["has_permission"], permissions)
        self.assertIs(space["permission_query_conditions"], queries)
        self.assertEqual(permissions, before_permissions)
        self.assertEqual(queries, before_queries)


if __name__ == "__main__":
    unittest.main()
