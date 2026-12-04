"""Canonical booking entrypoints on the explicitly disposable connector CI site."""
import uuid
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime
from werkzeug.test import EnvironBuilder

from kamra import service_accounts
from kamra.tests import test_stay_connector_native as connector_native
from kamra.tests.audit_fixtures import make_room, make_reservation


class StayBookingNativeTest(connector_native.StayConnectorNativeTest):
    def setUp(self):
        super().setUp()
        self.stack.enter_context(patch.dict(frappe.conf, {"stay_connector_bookings_enabled": 1}))
        frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- disposable booking fixture
        created = service_accounts.create_service_account(self.code + " booking",
            ["stay.catalog", "stay.bookings"], [self.home])
        self.writer = created["user"]
        self.users.append(self.writer)
        frappe.set_user(self.writer)  # nosemgrep: frappe-setuser -- scoped fixture identity
        self.correlation, self.order_reference = str(uuid.uuid4()), str(uuid.uuid4())
        self.amount = int(float(self.quote()["amount_after_tax"]) * 100)

    def booking_command(self, action, method="POST", **changes):
        from frappe.handler import execute_cmd
        values = {"property": self.home, "correlation_key": self.correlation}
        values.update(changes)
        command = "kamra.stay_booking." + action
        old_request, old_form = getattr(frappe.local, "request", None), frappe.local.form_dict
        frappe.local.request = EnvironBuilder(method=method, path="/api/method/" + command).get_request()
        frappe.local.form_dict = frappe._dict(values)
        try:
            service_accounts.enforce_scope()
            return execute_cmd(command)
        finally:
            frappe.local.request, frappe.local.form_dict = old_request, old_form

    def hold(self, **changes):
        values = {"stay_order_reference": self.order_reference, "room_type": self.room_type,
            "check_in_date": self.start, "check_out_date": self.end,
            "rate_plan": self.plan, "guest_name": "Synthetic Stay Guest", "phone": "+66810000001",
            "expected_amount_minor": self.amount, "currency": "THB", "adults": 2, "children": 0}
        values.update(changes)
        return self.booking_command("hold", **values)

    def test_hold_replay_release_and_changed_request(self):
        first = self.hold()
        second = self.hold()
        self.assertEqual(first["reservation"], second["reservation"])
        self.assertEqual(first["status"], "Held")
        self.assertFalse(first["confirmed"])
        self.assertEqual(first["correlation_key"], self.correlation)
        self.assertEqual(first["stay_order_reference"], self.order_reference)
        self.assertEqual(first["amount_minor"], self.amount)
        self.assertNotIn("guest", first)
        with self.assertRaises(frappe.ValidationError):
            self.hold(stay_order_reference=str(uuid.uuid4()))
        with self.assertRaises(frappe.ValidationError):
            self.quote()
        for _ in range(2):
            released = self.booking_command("release")
            self.assertEqual(released["status"], "Cancelled")
        self.assertEqual(self.quote()["rooms_left"], 1)
        self.assertEqual(frappe.db.count("Reservation"), self.money_counts["Reservation"] + 1)
        self.http.assert_not_called()
        self.mail.assert_not_called()

    def test_confirm_pay_at_hotel_and_cancel_replay(self):
        first = self.hold()
        self.assertEqual(first["advance_due_minor"], 0)
        for _ in range(2):
            confirmed = self.booking_command("confirm")
            self.assertEqual(confirmed["status"], "Confirmed")
        for _ in range(2):
            cancelled = self.booking_command("cancel")
            self.assertEqual(cancelled["status"], "Cancelled")
        self.assertEqual(frappe.db.count("Folio Payment"), self.money_counts["Folio Payment"])

    def test_bookings_off_catalog_scope_and_foreign_property_reject(self):
        with patch.dict(frappe.conf, {"stay_connector_bookings_enabled": 0}):
            with self.assertRaises(frappe.PermissionError):
                self.hold()
        with self.assertRaises(frappe.PermissionError):
            self.hold(property=self.foreign)
        frappe.set_user(self.user)  # nosemgrep: frappe-setuser -- catalog-only fixture identity
        with self.assertRaises(frappe.PermissionError):
            self.hold()
        self.assertEqual(service_accounts.scope_roles(["stay.bookings"]), {"Kamra Service Account"})
        self.assertEqual(frappe.db.count("Reservation"), self.money_counts["Reservation"])

    def test_payment_policy_and_expired_hold_cannot_confirm(self):
        frappe.db.set_value("Property", self.home, "booking_payment_mode", "Full online")
        frappe.clear_document_cache("Property", self.home)
        first = self.hold()
        self.assertEqual(first["advance_due_minor"], self.amount)
        with self.assertRaises(frappe.ValidationError):
            self.booking_command("confirm")
        frappe.db.set_value("Reservation", first["reservation"], "hold_expires_on", add_to_date(now_datetime(), minutes=-1))
        state = self.booking_command("booking", method="GET")
        self.assertTrue(state["hold_expired"])
        with self.assertRaises(frappe.ValidationError):
            self.booking_command("confirm")
        self.assertEqual(self.booking_command("release")["status"], "Cancelled")

    def test_staff_cannot_create_or_repoint_sale_correlation(self):
        first = self.hold()
        frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated unrelated-booking fixtures
        second_room = make_room(self.home, self.room_type, "102")
        unrelated = make_reservation(self.home, self.room_type, self.start, self.end, room=second_room)
        self.assertNotEqual(first["reservation"], unrelated.name)
        from kamra.stay_booking import _name
        doc = frappe.get_doc("Stay Booking Link", _name(self.home, self.correlation))
        doc.reservation = unrelated.name
        with self.assertRaises(frappe.PermissionError):
            doc.save(ignore_permissions=True)
        forged = frappe.get_doc({"doctype": "Stay Booking Link", "property": self.home,
            "account_user": self.writer, "correlation_key": str(uuid.uuid4()),
            "stay_order_reference": self.order_reference, "request_digest": "0" * 64,
            "reservation": unrelated.name, "room_type": self.room_type,
            "check_in_date": self.start, "check_out_date": self.end,
            "amount_minor": self.amount, "currency": "THB"})
        with self.assertRaises(frappe.PermissionError):
            forged.insert(ignore_permissions=True)
        frappe.set_user(self.writer)  # nosemgrep: frappe-setuser -- return to scoped writer
        observed = self.booking_command("booking", method="GET")
        self.assertEqual(observed["reservation"], first["reservation"])
        with self.assertRaises(frappe.DoesNotExistError):
            self.booking_command("booking", method="GET", correlation_key=str(uuid.uuid4()))

    def test_failed_correlation_insert_rolls_back_booking_and_retry(self):
        with patch("kamra.kamra.doctype.stay_booking_link.stay_booking_link.StayBookingLink.before_insert", side_effect=ValueError("synthetic journal failure")):
            with self.assertRaises(ValueError):
                self.hold()
        self.assertEqual(frappe.db.count("Reservation"), self.money_counts["Reservation"])
        first = self.hold()
        self.assertEqual(self.hold()["reservation"], first["reservation"])

    def test_price_change_rejected_before_inventory_write(self):
        with self.assertRaises(frappe.ValidationError):
            self.hold(expected_amount_minor=self.amount + 1)
        self.assertEqual(frappe.db.count("Reservation"), self.money_counts["Reservation"])

    def test_different_correlation_cannot_double_book_one_order(self):
        first = self.hold()
        frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated extra-room fixture
        make_room(self.home, self.room_type, "102")
        frappe.set_user(self.writer)  # nosemgrep: frappe-setuser -- return to scoped writer
        with self.assertRaises(frappe.DuplicateEntryError):
            self.hold(correlation_key=str(uuid.uuid4()))
        self.assertEqual(frappe.db.count("Reservation"), self.money_counts["Reservation"] + 1)
        self.assertEqual(self.hold()["reservation"], first["reservation"])
