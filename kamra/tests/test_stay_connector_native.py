"""Installed Stay connector checks on an explicitly isolated CI site only.

Dispatches the real whitelist and service-account scope gates against the ORM,
pricing and inventory engine. Network, mail and jobs are blocked. This is not
an external HTTP/API-key authentication or concurrent transaction test.
"""
from __future__ import annotations

from contextlib import ExitStack
from decimal import Decimal
import os
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, cint, nowdate
from werkzeug.test import EnvironBuilder

from kamra import pricing, service_accounts
from kamra.tests.audit_fixtures import make_room, make_room_type, make_reservation


class StayConnectorNativeTest(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        site = getattr(frappe.local, "site", None)
        if (site != "test.localhost"
                or os.environ.get("KAMRA_STAY_CONNECTOR_TEST_SITE") != site
                or not cint(frappe.conf.get("allow_tests"))):
            raise RuntimeError("Stay connector native tests require disposable CI site opt-in.")
        super().setUpClass()

    def setUp(self):
        super().setUp()
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.http = self.stack.enter_context(patch("requests.sessions.Session.request",
            side_effect=AssertionError("External HTTP forbidden")))
        self.mail = self.stack.enter_context(patch("frappe.sendmail",
            side_effect=AssertionError("Email forbidden")))
        self.stack.enter_context(patch("frappe.enqueue", return_value=None))
        self.stack.enter_context(patch.object(frappe.local.db, "commit"))
        self.stack.enter_context(patch.dict(frappe.conf, {"stay_connector_enabled": 1}))
        self.original_user = frappe.session.user
        self.code = "TEST-STAY-" + frappe.generate_hash(length=10).upper()
        self.savepoint = "stay_" + frappe.generate_hash(length=12)
        self.users, self.properties = [], []
        frappe.db.savepoint(self.savepoint)
        self.addCleanup(self.finish_fixture)
        frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated synthetic fixture setup
        company = frappe.get_doc({"doctype": "PMS Company", "company_code": self.code,
            "company_name": self.code}).insert()
        self.properties = [frappe.get_doc({"doctype": "Property",
            "property_name": self.code + "-" + str(n), "company": company.name,
            "currency": "THB", "country": "Thailand", "timezone": "Asia/Bangkok",
            "disabled": 0}).insert().name for n in (1, 2)]
        self.home, self.foreign = self.properties
        self.room_type = make_room_type(self.home, "STD", base_price=1000, tax_percent=0)
        self.foreign_room = make_room_type(self.foreign, "STD", base_price=900, tax_percent=0)
        self.room = make_room(self.home, self.room_type, "101")
        self.plan = frappe.get_doc({"doctype": "Rate Plan", "property": self.home,
            "rate_plan_name": self.code, "code": self.code, "modifier_type": "Percent",
            "modifier_value": -10}).insert().name
        self.start, self.end = str(add_days(nowdate(), 10)), str(add_days(nowdate(), 12))
        result = service_accounts.create_service_account(self.code, ["stay.catalog"], [self.home])
        self.user = result["user"]
        self.users.append(self.user)
        self.assertEqual(service_accounts.scope_roles(["stay.catalog"]), {"Kamra Service Account"})
        self.money_counts = {dt: frappe.db.count(dt) for dt in
            ("Reservation", "Folio", "Folio Payment", "Folio Ledger Entry")}
        frappe.set_user(self.user)  # nosemgrep: frappe-setuser -- scoped synthetic connector persona

    def finish_fixture(self):
        frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- rollback synthetic fixture context
        frappe.db.rollback(save_point=self.savepoint)
        for user in self.users:
            frappe.clear_cache(user=user)
            frappe.local.cache.get("kamra_service_accounts", {}).pop(user, None)
        for prop in self.properties:
            frappe.clear_document_cache("Property", prop)
        frappe.set_user(self.original_user)  # nosemgrep: frappe-setuser -- restore caller

    def command(self, action, method="GET", **values):
        from frappe.handler import execute_cmd
        command = "kamra.stay_connector." + action
        before_request, before_form = getattr(frappe.local, "request", None), frappe.local.form_dict
        frappe.local.request = EnvironBuilder(method=method,
            path="/api/method/" + command).get_request()
        frappe.local.form_dict = frappe._dict(values)
        try:
            service_accounts.enforce_scope()
            return execute_cmd(command)
        finally:
            frappe.local.request, frappe.local.form_dict = before_request, before_form

    def quote(self, **changes):
        values = {"property": self.home, "room_type": self.room_type,
            "check_in_date": self.start, "check_out_date": self.end,
            "adults": 2, "children": 0, "rate_plan": self.plan}
        values.update(changes)
        return self.command("quote", **values)

    def test_catalog_and_quote_use_installed_schema_and_canonical_engine(self):
        connection = self.command("connection")
        self.assertEqual([p.name for p in connection["properties"]], [self.home])
        catalog = self.command("catalog", property=self.home)
        self.assertEqual([r.name for r in catalog["room_types"]], [self.room_type])
        self.assertEqual([r.name for r in catalog["rate_plans"]], [self.plan])
        expected = pricing.quote(self.home, self.room_type, self.start, self.end, 2, 0,
                                 rate_plan=self.plan)
        for _ in range(2):
            result = self.quote()
            self.assertEqual(result["rooms_left"], 1)
            self.assertEqual(Decimal(result["amount_after_tax"]),
                             Decimal(str(expected["amount_after_tax"])).quantize(Decimal(".01")))
            self.assertFalse(result["reservation_confirmed"])
        self.assertEqual({dt: frappe.db.count(dt) for dt in self.money_counts}, self.money_counts)
        self.http.assert_not_called()
        self.mail.assert_not_called()

    def test_cross_property_and_disabled_gate_fail_closed(self):
        for invoke in (lambda: self.command("catalog", property=self.foreign),
                       lambda: self.quote(room_type=self.foreign_room)):
            with self.assertRaises(frappe.PermissionError):
                invoke()
        with patch.dict(frappe.conf, {"stay_connector_enabled": 0}):
            with self.assertRaises(frappe.PermissionError):
                self.command("connection")

    def test_scope_has_no_payment_booking_or_resource_access(self):
        account = service_accounts.account_for()
        for path in ("/api/method/kamra.guest_booking.hold",
                     "/api/method/kamra.api.add_folio_payment", "/api/resource/Reservation"):
            self.assertTrue(service_accounts.refusal(account, path))
        self.assertEqual(service_accounts.scope_tools(["stay.catalog"]), set())

    def test_overlapping_booking_removes_sellable_room(self):
        frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- synthetic booking fixture only
        booking = make_reservation(self.home, self.room_type, self.start, self.end, room=self.room)
        identity = service_accounts.create_service_account(self.code + " identity", ["stay.reservations.read"], [self.home])
        self.users.append(identity["user"])
        frappe.set_user(identity["user"])  # nosemgrep: frappe-setuser -- isolated reservation-reader persona
        observed = self.command("reservation", property=self.home, reservation=booking.name)
        self.assertEqual(observed["reservation"], booking.name)
        self.assertEqual(observed["status"], "Confirmed")
        self.assertNotIn("guest", observed)
        frappe.set_user(self.user)  # nosemgrep: frappe-setuser -- return to connector persona
        with self.assertRaises(frappe.ValidationError):
            self.quote()
        self.assertEqual(frappe.db.count("Reservation"), self.money_counts["Reservation"] + 1)

    def test_package_identity_is_projected_without_ota_prices(self):
        frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- synthetic PMS-master package
        package = frappe.get_doc({"doctype": "Holiday Package", "property": self.home,
            "package_name": self.code, "room_type": self.room_type, "start_date": self.start,
            "end_date": str(add_days(self.end, -1)), "package_nights": 2,
            "price_2_pax": 1700, "inclusions": "Synthetic breakfast",
            "ota_strategy": "Markup", "ota_daily_rate": 1500, "disabled": 0}).insert()
        frappe.set_user(self.user)  # nosemgrep: frappe-setuser -- return to connector persona
        result = self.quote(rate_plan="")
        self.assertEqual(result["package"]["name"], package.name)
        self.assertEqual(result["package"]["inclusions"], "Synthetic breakfast")
        self.assertNotIn("ota_daily_rate", result["package"])
