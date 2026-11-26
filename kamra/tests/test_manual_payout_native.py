"""Installed manual-payout/File regressions on an explicitly opted-in test site.

Run only in CI's disposable test.localhost with allow_tests=1 and
KAMRA_MANUAL_PAYOUT_NATIVE_SITE=test.localhost. The application RPC handler,
ORM, permissions, File controller and private fixture bytes are real. HTTP,
mail and worker queues are blocked. No payment provider is contacted.

The handler tests do not claim an external HTTP/CSRF round trip, concurrent
transactions or bank execution. Each test uses a savepoint and removes only
its own randomly named private fixture files after database rollback.
"""

from __future__ import annotations

import base64
from contextlib import ExitStack, contextmanager
import io
import os
from pathlib import Path
from unittest.mock import patch

import frappe
import frappe.client
from frappe.tests import IntegrationTestCase
from frappe.utils import cint, nowdate
from werkzeug.test import EnvironBuilder

from kamra import manual_payout as payout
from kamra.manual_payout_file import ProtectedManualPayoutFile


class ManualPayoutNativeTest(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        # Check before IntegrationTestCase can create or commit any fixtures.
        site = getattr(frappe.local, "site", None)
        if (site != "test.localhost"
                or os.environ.get("KAMRA_MANUAL_PAYOUT_NATIVE_SITE") != site
                or not cint(frappe.conf.get("allow_tests"))):
            raise RuntimeError("Manual payout native tests require explicit disposable test.localhost opt-in.")
        super().setUpClass()

    def setUp(self):
        super().setUp()
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.http = self.stack.enter_context(patch("requests.sessions.Session.request",
            side_effect=AssertionError("External HTTP is forbidden in this test")))
        self.mail = self.stack.enter_context(patch("frappe.sendmail",
            side_effect=AssertionError("Email is forbidden in this test")))
        self.stack.enter_context(patch("frappe.enqueue", return_value=None))
        self.paths, self.bills, self.users, self.properties = set(), set(), [], []
        self.original_user = frappe.session.user
        self.code = "TEST-PAYOUT-NATIVE-" + frappe.generate_hash(length=10).upper()
        self.savepoint = "payout_native_" + frappe.generate_hash(length=12)
        frappe.db.savepoint(self.savepoint)
        self.addCleanup(self.finish_fixture)
        frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- disposable synthetic fixture setup
        companies = [frappe.get_doc({"doctype": "PMS Company",
            "company_code": self.code + "-" + str(n), "company_name": self.code + " Company " + str(n)}).insert()
            for n in (1, 2)]
        self.properties = [frappe.get_doc({"doctype": "Property",
            "property_name": self.code + " Hotel " + str(n), "company": company.name,
            "currency": "THB", "country": "Thailand", "timezone": "Asia/Bangkok", "disabled": 0}).insert().name
            for n, company in enumerate(companies, 1)]
        for label, index in (("requester", 0), ("approver", 0), ("other-property", 1)):
            email = self.code.lower() + "-" + label + "@example.invalid"
            frappe.get_doc({"doctype": "User", "email": email, "first_name": "Synthetic " + label,
                "enabled": 1, "user_type": "System User", "send_welcome_email": 0,
                "roles": [{"role": "Hotel Admin"}]}).insert()
            for doctype, value in (("PMS Company", companies[index].name), ("Property", self.properties[index])):
                frappe.get_doc({"doctype": "User Permission", "user": email, "allow": doctype,
                    "for_value": value, "apply_to_all_doctypes": 1}).insert()
            frappe.clear_cache(user=email)
            self.users.append(email)
        self.requester, self.approver, self.other_property_user = self.users
        self.private_root = Path(frappe.get_site_path("private", "files")).resolve()
        self.money_counts = {dt: frappe.db.count(dt) for dt in
            ("Folio Payment", "Folio Ledger Entry", "Cashier Transaction")}

    def finish_fixture(self):
        try:
            frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- rollback this test's own fixture context
            frappe.db.rollback(save_point=self.savepoint)
        finally:
            # File doc_events intentionally prevent audit-record deletion. Roll
            # back the fixture rows first, then remove only paths captured from
            # this test's own records. Never use ignore_on_trash or delete real data.
            for path in self.paths:
                if path.parent != self.private_root or not path.name.startswith(("payout-", "test-payout-native-")):
                    raise AssertionError("Refusing cleanup outside the private synthetic fixture paths")
                path.unlink(missing_ok=True)
            for user in self.users:
                frappe.clear_cache(user=user)
            for prop in self.properties:
                frappe.clear_document_cache("Property", prop)
            frappe.set_user(self.original_user)  # nosemgrep: frappe-setuser -- restore the original test identity

    def as_user(self, user):
        frappe.set_user(user)  # nosemgrep: frappe-setuser -- one of the explicit-granted synthetic test personas

    def command(self, action, method="POST", **values):
        """Normal whitelist/method/permission dispatch; no external HTTP claim."""
        from frappe.handler import execute_cmd
        command = payout.__name__ + "." + action
        before_request, before_form = getattr(frappe.local, "request", None), frappe.local.form_dict
        frappe.local.request = EnvironBuilder(method=method,
            path="/api/method/" + command).get_request()
        frappe.local.form_dict = frappe._dict(values)
        try:
            return execute_cmd(command)
        finally:
            frappe.local.request, frappe.local.form_dict = before_request, before_form

    def image(self):
        from PIL import Image
        data = io.BytesIO()
        Image.new("RGB", (8, 8), (40, 120, 90)).save(data, "PNG")
        return "data:image/png;base64," + base64.b64encode(data.getvalue()).decode()

    def request_values(self, suffix="one"):
        return {"property": self.properties[0], "recipient_type": "Technician",
            "recipient_name": "Synthetic technician", "reason": "Synthetic fixture maintenance work",
            "expense_category": "Repairs & Maintenance", "amount": "1000.00", "currency": "THB",
            "source_reference": self.code + "-source-" + suffix, "request_key": self.code + "-request-" + suffix}

    def request(self, suffix="one"):
        self.as_user(self.requester)
        result = self.command("create_request", **self.request_values(suffix))
        self.bills.add(result["name"])
        return result

    def approve(self, bill):
        self.as_user(self.approver)
        return self.command("approve", bill=bill)

    def pay(self, bill, amount="500.00", suffix="one"):
        self.as_user(self.approver)
        result = self.command("record_payment", bill=bill, amount=amount, mode="Bank Transfer",
            reference=self.code + "-payment-ref-" + suffix, payment_date=nowdate(),
            payment_key=self.code + "-payment-key-" + suffix, evidence_data=self.image())
        self.track_proofs(bill)
        return result

    def track_proofs(self, bill):
        self.assertIn(bill, self.bills)
        document = frappe.get_doc("Vendor Bill", bill)
        for row in document.payments:
            proof = frappe.get_doc("File", row.evidence_file)
            self.assertEqual((proof.attached_to_doctype, proof.attached_to_name, proof.attached_to_field),
                ("Vendor Bill", bill, "payments"))
            path = Path(proof.get_full_path()).resolve()
            self.assertEqual(path.parent, self.private_root)
            self.assertTrue(path.name.startswith("payout-"))
            self.paths.add(path)
        return document

    def paid_proof(self):
        bill = self.request()["name"]
        self.approve(bill)
        self.pay(bill)
        document = self.track_proofs(bill)
        proof = frappe.get_doc("File", document.payments[0].evidence_file)
        return bill, document.payments[0].name, proof, Path(proof.get_full_path()).resolve()

    def assert_no_money_posting(self):
        self.assertEqual({dt: frappe.db.count(dt) for dt in self.money_counts}, self.money_counts)
        self.http.assert_not_called()
        self.mail.assert_not_called()

    def test_normal_handler_requires_post_and_independent_approval(self):
        self.as_user(self.requester)
        with self.assertRaises(frappe.PermissionError):
            self.command("create_request", method="GET", **self.request_values())
        first = self.request()
        repeated = self.request()
        self.assertEqual(repeated["name"], first["name"])
        self.assertEqual(frappe.db.count("Vendor Bill", {"property": self.properties[0], "is_manual_payout": 1}), 1)
        with self.assertRaises(frappe.PermissionError):
            self.command("approve", bill=first["name"])
        approved = self.approve(first["name"])
        self.assertEqual((approved["status"], approved["approved_by"]), ("Approved", self.approver))
        self.assert_no_money_posting()

    def test_native_partial_payment_replay_and_overpay_do_not_duplicate_proof(self):
        # Reproduce the native EXIF transformation that removes the per-key
        # JPEG marker. Keep the real File controller and all immutable guards.
        frappe.db.set_single_value("System Settings", "strip_exif_metadata_from_uploaded_images", 1)
        frappe.clear_document_cache("System Settings", "System Settings")
        self.stack.callback(frappe.clear_document_cache, "System Settings", "System Settings")
        self.assertTrue(frappe.get_system_settings("strip_exif_metadata_from_uploaded_images"))
        bill = self.request()["name"]
        self.approve(bill)
        first = self.pay(bill)
        self.assertEqual((first["status"], first["paid"], first["outstanding"]), ("Part Paid", 500.0, 500.0))
        original = self.track_proofs(bill)
        first_file = original.payments[0].evidence_file
        files_before = frappe.db.count("File", {"attached_to_doctype": "Vendor Bill", "attached_to_name": bill})
        again = self.pay(bill)
        self.assertEqual((again["name"], again["paid"], again["outstanding"]), (bill, 500.0, 500.0))
        reloaded = self.track_proofs(bill)
        self.assertEqual(len(reloaded.payments), 1)
        self.assertEqual(reloaded.payments[0].evidence_file, first_file)
        with self.assertRaises(frappe.ValidationError):
            self.pay(bill, amount="500.01", suffix="excess")
        self.assertEqual(frappe.db.count("File", {"attached_to_doctype": "Vendor Bill", "attached_to_name": bill}), files_before)
        self.assertEqual(len(self.track_proofs(bill).payments), 1)
        final = self.pay(bill, amount="500.00", suffix="two")
        self.assertEqual((final["status"], final["paid"], final["outstanding"]), ("Paid", 1000.0, 0.0))
        payments = self.track_proofs(bill).payments
        self.assertEqual(len(payments), 2)
        self.assertEqual([row.evidence_file for row in payments], [first_file, first_file])
        self.assertEqual(frappe.db.count("File", {"attached_to_doctype": "Vendor Bill", "attached_to_name": bill}), files_before)
        self.assert_no_money_posting()

    @contextmanager
    def intercept_native_effects(self, *methods):
        from frappe.core.doctype.file.file import File as NativeFile
        with ExitStack() as stack:
            sentinels = [stack.enter_context(patch.object(NativeFile, method,
                side_effect=AssertionError("Native byte-effect sentinel unexpectedly reached"))) for method in methods]
            yield sentinels
            for sentinel in sentinels:
                sentinel.assert_not_called()

    def test_native_delete_refuses_before_private_proof_callback(self):
        _bill, _payment, source, _path = self.paid_proof()
        self.assertIn(ProtectedManualPayoutFile, type(source).__mro__)
        self.as_user("Administrator")
        with self.intercept_native_effects("_delete_file_on_disk"):
            with self.assertRaises(frappe.PermissionError):
                frappe.delete_doc("File", source.name, ignore_permissions=True)
        self.assertTrue(frappe.db.exists("File", source.name))
        self.assert_no_money_posting()

    def test_native_public_move_reparent_owner_change_and_alias_precede_callbacks(self):
        _bill, _payment, source, _path = self.paid_proof()
        self.as_user("Administrator")
        changes = ({"is_private": 0},
            {"attached_to_doctype": "Property", "attached_to_name": self.properties[1]},
            {"owner": self.requester})
        with self.intercept_native_effects("handle_is_private_changed", "save_file", "write_file", "_delete_file_on_disk"):
            for values in changes:
                with self.subTest(values=values):
                    document = frappe.get_doc("File", source.name)
                    document.update(values)
                    with self.assertRaises(frappe.PermissionError):
                        document.save(ignore_permissions=True)
            with self.assertRaises(frappe.PermissionError):
                frappe.get_doc({"doctype": "File", "file_name": "synthetic-alias.jpg",
                    "file_url": source.file_url, "is_private": 1,
                    "attached_to_doctype": "Property", "attached_to_name": self.properties[0]}).insert(ignore_permissions=True)
        self.assert_no_money_posting()

    def test_ordinary_file_retains_native_insert_and_delete_behavior(self):
        from frappe.utils.file_manager import save_file
        _bill, _payment, _proof, proof_path = self.paid_proof()
        protected_bytes = proof_path.read_bytes()
        name = "test-payout-native-" + frappe.generate_hash(length=16) + ".txt"
        ordinary = save_file(name, (self.code + " ordinary fixture").encode(), None, None, is_private=1)
        path = Path(ordinary.get_full_path()).resolve()
        self.assertEqual(path.parent, self.private_root)
        self.assertTrue(path.name.startswith("test-payout-native-"))
        self.paths.add(path)
        self.assertTrue(path.is_file())
        frappe.delete_doc("File", ordinary.name, ignore_permissions=True)
        # Frappe may unlink ordinary files immediately or after commit,
        # depending on its revision. Native row deletion must succeed; any
        # uncommitted fixture bytes are removed by the scoped cleanup.
        self.assertFalse(frappe.db.exists("File", ordinary.name))
        self.assertEqual(proof_path.read_bytes(), protected_bytes)
        self.assert_no_money_posting()

    def test_evidence_handler_enforces_binding_property_and_guest_boundaries(self):
        bill, payment, source, path = self.paid_proof()
        self.as_user(self.approver)
        result = self.command("evidence", method="GET", bill=bill, payment=payment)
        self.assertEqual(result["mime_type"], "image/jpeg")
        self.assertEqual(base64.b64decode(result["data"].split(",", 1)[1]), path.read_bytes())
        # Native REST method enforces File's raw-read policy; the governed
        # evidence endpoint above remains the ordinary authorized read path.
        with self.assertRaises(frappe.PermissionError):
            frappe.client.get("File", source.name)
        self.as_user(self.other_property_user)
        with self.assertRaises(frappe.PermissionError):
            self.command("evidence", method="GET", bill=bill, payment=payment)
        self.as_user("Guest")
        with self.assertRaises(frappe.PermissionError):
            self.command("evidence", method="GET", bill=bill, payment=payment)
        self.assert_no_money_posting()

    def test_native_docshare_cannot_grant_manual_request_or_bound_proof_access(self):
        import frappe.share
        bill, _payment, source, path = self.paid_proof()
        original = path.read_bytes()
        self.as_user("Administrator")
        for doctype, name in (("Vendor Bill", bill), ("File", source.name)):
            for everyone in (0, 1):
                with self.subTest(doctype=doctype, everyone=everyone), self.assertRaises(frappe.PermissionError):
                    frappe.share.add_docshare(doctype, name, user=self.other_property_user,
                        read=1, write=1, share=1, everyone=everyone, notify=0,
                        flags={"ignore_share_permission": True})
            self.assertFalse(frappe.db.exists("DocShare", {"share_doctype": doctype, "share_name": name}))
        self.as_user(self.other_property_user)
        for doctype, name in (("Vendor Bill", bill), ("File", source.name)):
            with self.subTest(raw_read=doctype), self.assertRaises(frappe.PermissionError):
                frappe.client.get(doctype, name)
        self.assertEqual(path.read_bytes(), original)
        self.assert_no_money_posting()

    def test_native_ordinary_share_is_allowed_but_cannot_be_retargeted_to_payout(self):
        import frappe.share
        from frappe.utils.file_manager import save_file
        bill, _payment, source, proof_path = self.paid_proof()
        proof_bytes = proof_path.read_bytes()
        self.as_user("Administrator")
        ordinary = save_file("test-payout-native-" + frappe.generate_hash(length=16) + ".txt",
            (self.code + " ordinary shared fixture").encode(), None, None, is_private=1)
        ordinary_path = Path(ordinary.get_full_path()).resolve()
        self.assertEqual(ordinary_path.parent, self.private_root)
        self.assertTrue(ordinary_path.name.startswith("test-payout-native-"))
        self.paths.add(ordinary_path)
        shared = frappe.share.add_docshare("File", ordinary.name, user=self.other_property_user,
            read=1, notify=0, flags={"ignore_share_permission": True})
        self.assertTrue(frappe.db.exists("DocShare", shared.name))
        self.as_user(self.other_property_user)
        self.assertEqual(frappe.client.get("File", ordinary.name)["name"], ordinary.name)
        self.as_user("Administrator")
        for doctype, name in (("Vendor Bill", bill), ("File", source.name)):
            document = frappe.get_doc("DocShare", shared.name)
            document.share_doctype, document.share_name = doctype, name
            document.flags.ignore_share_permission = True
            with self.subTest(retarget=doctype), self.assertRaises(frappe.PermissionError):
                document.save(ignore_permissions=True)
            self.assertEqual(frappe.db.get_value("DocShare", shared.name,
                ["share_doctype", "share_name"]), ("File", ordinary.name))
        frappe.share.remove("File", ordinary.name, self.other_property_user,
            flags={"ignore_share_permission": True})
        self.assertFalse(frappe.db.exists("DocShare", shared.name))
        self.assertEqual(proof_path.read_bytes(), proof_bytes)
        self.assert_no_money_posting()

    def test_native_legacy_private_share_can_be_revoked_without_allowing_grant_updates(self):
        import frappe.share
        from frappe.utils import now_datetime
        bill, _payment, source, path = self.paid_proof()
        original = path.read_bytes()
        self.as_user("Administrator")
        for doctype, name in (("Vendor Bill", bill), ("File", source.name)):
            # Seed only a synthetic pre-guard legacy grant to test remediation.
            # Production creation still goes through the guarded save path.
            stamp = now_datetime()
            legacy = frappe.get_doc({"doctype": "DocShare",
                "name": "test-payout-native-share-" + frappe.generate_hash(length=12),
                "owner": "Administrator", "creation": stamp, "modified": stamp,
                "modified_by": "Administrator", "share_doctype": doctype, "share_name": name,
                "user": self.other_property_user, "everyone": 0, "read": 1,
                "write": 0, "share": 0, "submit": 0})
            legacy.db_insert()
            update = frappe.get_doc("DocShare", legacy.name)
            update.write, update.flags.ignore_share_permission = 1, True
            with self.subTest(update=doctype), self.assertRaises(frappe.PermissionError):
                update.save(ignore_permissions=True)
            self.assertEqual(frappe.db.get_value("DocShare", legacy.name, "write"), 0)
            frappe.share.remove(doctype, name, self.other_property_user,
                flags={"ignore_share_permission": True})
            self.assertFalse(frappe.db.exists("DocShare", legacy.name))
        self.as_user(self.other_property_user)
        for doctype, name in (("Vendor Bill", bill), ("File", source.name)):
            with self.subTest(after_revocation=doctype), self.assertRaises(frappe.PermissionError):
                frappe.client.get(doctype, name)
        self.assertEqual(path.read_bytes(), original)
        self.assert_no_money_posting()

    def _finance_persona(self, label, property_index=0):
        """Finance-only disposable identity; use actual default permissions."""
        caller = frappe.session.user
        self.as_user("Administrator")  # nosemgrep: frappe-setuser -- synthetic fixture setup only
        try:
            email = self.code.lower() + "-" + label + "@example.invalid"
            frappe.get_doc({"doctype": "User", "email": email,
                "first_name": "Synthetic " + label, "enabled": 1,
                "user_type": "System User", "send_welcome_email": 0,
                "roles": [{"role": "Finance"}]}).insert()
            prop = self.properties[property_index]
            company = frappe.db.get_value("Property", prop, "company")
            for doctype, value in (("PMS Company", company), ("Property", prop)):
                frappe.get_doc({"doctype": "User Permission", "user": email,
                    "allow": doctype, "for_value": value, "apply_to_all_doctypes": 1}).insert()
            self.users.append(email)
            frappe.clear_cache(user=email)
            roles = set(frappe.get_roles(email))
            self.assertIn("Finance", roles)
            self.assertFalse(roles & {"Hotel Admin", "System Manager"})
            self.assertNotEqual(email, "Administrator")
            # Do not patch has_permission, DocPerm, CustomDocPerm or grants.
            self.assertTrue(frappe.has_permission("Vendor Bill", "approve_bills",
                user=email, ignore_share_permissions=True))
            return email
        finally:
            self.as_user(caller)  # nosemgrep: frappe-setuser -- restore fixture caller

    def _finance_supplier_command(self, action, **values):
        """Real POST whitelist/permission routing to ordinary supplier APIs."""
        from frappe.handler import execute_cmd
        self.assertIn(action, ("create_vendor_bill", "approve_vendor_bill"))
        command = "kamra.payables." + action
        before_request = getattr(frappe.local, "request", None)
        before_form = frappe.local.form_dict
        frappe.local.request = EnvironBuilder(method="POST",
            path="/api/method/" + command).get_request()
        frappe.local.form_dict = frappe._dict(values)
        try:
            return execute_cmd(command)
        finally:
            frappe.local.request, frappe.local.form_dict = before_request, before_form

    def test_native_finance_manual_approval_has_independent_checker_and_property_scope(self):
        maker = self._finance_persona("finance-maker")
        checker = self._finance_persona("finance-checker")
        wrong_property = self._finance_persona("finance-other", property_index=1)
        self.as_user(maker)
        request = self.command("create_request", **self.request_values("finance-role"))
        self.bills.add(request["name"])
        self.assertEqual(request["entered_by"], maker)
        with self.assertRaises(frappe.PermissionError):
            self.command("approve", bill=request["name"])
        # The newly granted ordinary AP action cannot bypass manual checking.
        with self.assertRaises(frappe.PermissionError):
            self._finance_supplier_command("approve_vendor_bill", bill=request["name"])
        self.assertEqual(frappe.db.get_value("Vendor Bill", request["name"], "status"), "Awaiting Approval")
        self.assertFalse(frappe.db.get_value("Vendor Bill", request["name"], "approved_by"))
        self.as_user(wrong_property)
        with self.assertRaises(frappe.PermissionError):
            self.command("approve", bill=request["name"])
        with self.assertRaises(frappe.PermissionError):
            self.command("detail", bill=request["name"])
        self.as_user(checker)
        approved = self.command("approve", bill=request["name"])
        self.assertEqual((approved["status"], approved["approved_by"]), ("Approved", checker))
        self.assertEqual(approved["entered_by"], maker)
        self.assert_no_money_posting()

    def test_native_finance_ordinary_supplier_entry_and_approval_preserve_ap_policy(self):
        finance = self._finance_persona("finance-supplier")
        wrong_property = self._finance_persona("finance-supplier-other", property_index=1)
        # Existing supplier setup is fixture-only; every bill action below
        # runs through the actual API as the Finance-only identity.
        self.as_user("Administrator")  # nosemgrep: frappe-setuser -- synthetic supplier fixture setup
        vendor = frappe.get_doc({"doctype": "Vendor", "property": self.properties[0],
            "vendor_name": self.code + " Synthetic Supplier", "disabled": 0,
            "expense_category": "Repairs & Maintenance", "payment_terms_days": 0}).insert()
        self.as_user(finance)
        values = {"property": self.properties[0], "vendor": vendor.name,
            "bill_date": nowdate(), "amount": "50.00", "tax_rate": 0,
            "expense_category": "Repairs & Maintenance", "description": "Synthetic Finance AP approval"}
        ordinary = self._finance_supplier_command("create_vendor_bill",
            **values, bill_number=self.code + "-finance-ap")
        self.bills.add(ordinary["name"])
        self.assertEqual(ordinary["entered_by"], finance)
        self.assertFalse(cint(frappe.db.get_value("Vendor Bill", ordinary["name"], "is_manual_payout")))
        approved = self._finance_supplier_command("approve_vendor_bill", bill=ordinary["name"])
        # Legacy supplier AP permits own-entry approval. This test preserves
        # that policy; manual maker/checker is exercised separately above.
        self.assertEqual((approved["status"], approved["entered_by"], approved["approved_by"]),
            ("Approved", finance, finance))
        scoped = self._finance_supplier_command("create_vendor_bill",
            **values, bill_number=self.code + "-finance-ap-scope")
        self.bills.add(scoped["name"])
        self.as_user(wrong_property)
        with self.assertRaises(frappe.PermissionError):
            self._finance_supplier_command("approve_vendor_bill", bill=scoped["name"])
        self.assertEqual(frappe.db.get_value("Vendor Bill", scoped["name"], "status"), "Awaiting Approval")
        self.assertFalse(frappe.db.get_value("Vendor Bill", scoped["name"], "approved_by"))
        self.assert_no_money_posting()

    def test_native_canonical_local_alias_writers_are_intercepted_before_effects(self):
        from frappe.utils import get_url
        _bill, _payment, source, path = self.paid_proof()
        self.as_user("Administrator")
        urls = (str(get_url()) + source.file_url,
            "/files/../../private/files/" + path.name)
        with self.intercept_native_effects("save_file", "write_file"):
            for url in urls:
                candidate = frappe.get_doc({"doctype": "File",
                    "name": "test-payout-native-canonical-" + frappe.generate_hash(length=8),
                    "file_name": "synthetic-reference.jpg", "file_url": url,
                    "is_private": 1, "content_hash": "synthetic-unrelated-hash"})
                # Read-only native path resolution proves the target without
                # creating an alias or invoking any byte-writing callback.
                self.assertEqual(Path(candidate.get_full_path()).resolve(), path)
                with self.subTest(url=url, method="save_file"), self.assertRaises(frappe.PermissionError):
                    candidate.save_file(content=b"synthetic", overwrite=True)
                with self.subTest(url=url, method="write_file"), self.assertRaises(frappe.PermissionError):
                    candidate.write_file()
        self.assert_no_money_posting()

    def test_native_delete_thumbnail_and_privacy_move_targets_precede_sentinels(self):
        from frappe.utils.file_manager import save_file
        _bill, _payment, source, path = self.paid_proof()
        self.as_user("Administrator")
        with self.intercept_native_effects("_delete_file_on_disk"):
            for field in ("file_url", "thumbnail_url"):
                values = {"doctype": "File", "name": "test-payout-native-effect-" + frappe.generate_hash(length=8),
                    "file_name": "synthetic-reference.jpg", "file_url": "/private/files/synthetic-reference.jpg",
                    "is_private": 1, "content_hash": "synthetic-unrelated-hash"}
                values[field] = "/synthetic-unrelated/" + path.name
                candidate = frappe.get_doc(values)
                with self.subTest(field=field), self.assertRaises(frappe.PermissionError):
                    candidate.run_method("on_trash")
        ordinary = save_file("test-payout-native-" + frappe.generate_hash(length=16) + ".txt",
            (self.code + " move-order fixture").encode(), None, None, is_private=1)
        ordinary_path = Path(ordinary.get_full_path()).resolve()
        self.assertEqual(ordinary_path.parent, self.private_root)
        self.assertTrue(ordinary_path.name.startswith("test-payout-native-"))
        self.paths.add(ordinary_path)
        candidate = frappe.get_doc("File", ordinary.name)
        candidate.file_url, candidate.is_private = "/synthetic-unrelated/" + path.name, 0
        with self.intercept_native_effects("handle_is_private_changed", "save_file", "write_file"):
            with self.assertRaises(frappe.PermissionError):
                candidate.save(ignore_permissions=True)
        self.assertEqual(frappe.db.get_value("File", ordinary.name, "file_url"), ordinary.file_url)
        self.assert_no_money_posting()

    def test_native_direct_and_optimize_writers_deny_existing_proof_even_managed(self):
        _bill, _payment, source, _path = self.paid_proof()
        self.as_user("Administrator")
        for managed in (False, True):
            with self.subTest(managed=managed), ExitStack() as stack:
                if managed:
                    stack.enter_context(payout._file_writer())
                stack.enter_context(self.intercept_native_effects("save_file", "write_file"))
                for action in ("save_file", "write_file"):
                    candidate = frappe.get_doc("File", source.name)
                    with self.subTest(action=action), self.assertRaises(frappe.PermissionError):
                        if action == "save_file":
                            candidate.save_file(content=b"synthetic", overwrite=True)
                        else:
                            candidate.write_file()
                candidate = frappe.get_doc("File", source.name)
                stack.enter_context(patch.object(candidate, "get_content", return_value=b"synthetic-image-input"))
                stack.enter_context(patch("frappe.core.doctype.file.file.optimize_image", return_value=b"synthetic-image-output"))
                with self.assertRaises(frappe.PermissionError):
                    candidate.run_method("optimize_file")
        self.assert_no_money_posting()
