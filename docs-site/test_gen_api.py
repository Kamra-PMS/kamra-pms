"""AST-only API documentation regressions; no Frappe or app imports."""

import ast
import importlib.util
import json
from pathlib import Path
import tempfile
import textwrap
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("gen_api", Path(__file__).with_name("gen_api.py"))
gen_api = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gen_api)


class ApiGeneratorTests(unittest.TestCase):
    def collect_source(self, source, dependencies=None):
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / "kamra"
            app.mkdir()
            (app / "example.py").write_text(textwrap.dedent(source))
            for module, content in (dependencies or {}).items():
                (app / (module + ".py")).write_text(textwrap.dedent(content))
            schema = app / "kamra/doctype/apartment_work_order"
            schema.mkdir(parents=True)
            (schema / "apartment_work_order.json").write_text(json.dumps({
                "permissions": [
                    {"role": "Front Desk", "read": 1},
                    {"role": "Hotel Admin", "read": 1, "write": 1},
                    {"role": "Hidden", "read": 1, "permlevel": 1},
                ],
            }))
            with patch.object(gen_api, "APP", str(app)), patch.object(
                gen_api, "MODULES", [("example", "Example", "")]
            ):
                return gen_api.collect()[0]["endpoints"]

    def test_module_string_constant_preserves_permission_and_default_roles_without_import(self):
        endpoints = self.collect_source("""
            import module_that_must_never_be_imported
            raise RuntimeError("The generator must not execute this module")
            DOCTYPE = "Apartment Work Order"
            @frappe.whitelist(methods=["POST"])
            @require_perm(DOCTYPE, "read")
            def view(property):
                "Return assigned work."
        """)
        self.assertEqual(endpoints[0]["roles"], [
            "Apartment Work Order: read", "Front Desk", "Hotel Admin"
        ])
        self.assertEqual(endpoints[0]["method"], "POST")
        self.assertFalse(endpoints[0]["guest"])
        self.assertEqual(endpoints[0]["params"], [("property", None, True)])

    def test_aliases_annotations_and_reassignments_use_values_at_definition_time(self):
        endpoints = self.collect_source("""
            DOCTYPE: str = "Apartment Work Order"
            ALIAS = OTHER = DOCTYPE
            PERMISSION = "read"
            @frappe.whitelist()
            @require_perm(ALIAS, PERMISSION)
            def first(): pass
            PERMISSION = "write"
            DOCTYPE = "Different DocType"
            @frappe.whitelist()
            @require_perm(OTHER, PERMISSION)
            def second(): pass
        """)
        self.assertEqual(endpoints[0]["roles"], [
            "Apartment Work Order: read", "Front Desk", "Hotel Admin"
        ])
        self.assertEqual(endpoints[1]["roles"], ["Apartment Work Order: write", "Hotel Admin"])

    def test_role_and_method_constants_are_resolved_in_other_decorators(self):
        endpoints = self.collect_source("""
            ROLE = "Finance"
            POST = "POST"
            @frappe.whitelist(methods=[POST])
            @require_roles("Hotel Admin", ROLE)
            def collect(): pass
        """)
        self.assertEqual(endpoints[0]["roles"], ["Hotel Admin", "Finance"])
        self.assertEqual(endpoints[0]["method"], "POST")

    def test_function_local_rebindings_do_not_change_module_constants(self):
        endpoints = self.collect_source("""
            DOCTYPE = "Apartment Work Order"
            def helper():
                DOCTYPE = "Local only"
            class Helper:
                DOCTYPE = "Class only"
            DOCTYPE: str
            @frappe.whitelist()
            @require_perm(DOCTYPE, "read")
            def view(): pass
        """)
        self.assertEqual(endpoints[0]["roles"][0], "Apartment Work Order: read")

    def test_unresolved_or_dynamic_permissions_fail_clearly_instead_of_dropping_roles(self):
        for binding in (
            "",
            "DOCTYPE = build_doctype()",
            'DOCTYPE = "Apartment Work Order"\nDOCTYPE = build_doctype()',
            'DOCTYPE = "Apartment Work Order"\nif enabled:\n    DOCTYPE = "Other"',
            'DOCTYPE = "Apartment Work Order"\nDOCTYPE += "Other"',
            'DOCTYPE = "Apartment Work Order"\nfrom elsewhere import DOCTYPE',
            'DOCTYPE = "Apartment Work Order"\nfrom elsewhere import *',
            'DOCTYPE = "Apartment Work Order"\ndel DOCTYPE',
        ):
            with self.subTest(binding=binding), self.assertRaisesRegex(
                ValueError, r"Cannot resolve permission/role argument 'DOCTYPE'.*line"
            ):
                self.collect_source(binding + """
@frappe.whitelist()
@require_perm(DOCTYPE, "read")
def view(): pass
""")

    def test_unresolved_require_roles_is_not_silently_omitted(self):
        with self.assertRaisesRegex(ValueError, "Cannot resolve permission/role argument 'ROLE'"):
            self.collect_source("""
                @frappe.whitelist()
                @require_roles("Hotel Admin", ROLE)
                def view(): pass
            """)

    def test_starred_role_tuples_lists_aliases_and_composition_are_preserved(self):
        endpoints = self.collect_source("""
            BASE = ("Front Desk", "Night Auditor")
            STAFF: tuple = BASE + ("Finance",)
            ALIAS = STAFF
            READ_ROLES = (*ALIAS, "Housekeeping")
            METHODS = ["POST"]
            @frappe.whitelist(methods=METHODS)
            @require_roles(*READ_ROLES, "Hotel Admin")
            def first(): pass
            STAFF = ["Finance", "Hotel Admin"]
            @frappe.whitelist()
            @require_roles(*STAFF)
            def second(): pass
        """)
        self.assertEqual(endpoints[0]["roles"], [
            "Front Desk", "Night Auditor", "Finance", "Housekeeping", "Hotel Admin"
        ])
        self.assertEqual(endpoints[0]["method"], "POST")
        self.assertEqual(endpoints[1]["roles"], ["Finance", "Hotel Admin"])

    def test_unresolved_or_invalid_starred_roles_fail_closed(self):
        for binding in (
            "",
            "STAFF = get_roles()",
            'STAFF = "Finance"',
            'STAFF = ("Finance", 42)',
            'STAFF = ["Finance", ""]',
            'STAFF = ("Finance",)\nSTAFF = get_roles()',
            'STAFF = ("Finance",)\nif enabled:\n    STAFF = ("Other",)',
            'from external_roles import STAFF',
        ):
            with self.subTest(binding=binding), self.assertRaisesRegex(
                ValueError, "Cannot resolve role sequence"
            ):
                self.collect_source(binding + """
@frappe.whitelist()
@require_roles(*STAFF, "Hotel Admin")
def view(): pass
""")

    def test_permission_requires_one_string_even_when_a_sequence_is_known(self):
        with self.assertRaisesRegex(ValueError, "Cannot resolve permission/role argument"):
            self.collect_source("""
                DOCTYPE = ("Apartment Work Order",)
                @frappe.whitelist()
                @require_perm(DOCTYPE, "read")
                def view(): pass
            """)

    def test_real_notifications_staff_roles_are_not_silently_omitted(self):
        selected = [module for module in gen_api.MODULES if module[0] == "notifications"]
        with patch.object(gen_api, "MODULES", selected):
            module = gen_api.collect()[0]
        staff_endpoints = [
            endpoint for endpoint in module["endpoints"]
            if endpoint["name"] in ("bell", "open_one", "mark_read")
        ]
        self.assertEqual(len(staff_endpoints), 3)
        for endpoint in staff_endpoints:
            with self.subTest(endpoint=endpoint["name"]):
                self.assertEqual(endpoint["roles"][0], "Property: use_console")
                for role in ("Front Desk", "Night Auditor", "Housekeeping", "Housekeeping Supervisor", "Finance", "Revenue Manager"):
                    self.assertIn(role, endpoint["roles"])

    def test_named_local_role_imports_and_aliases_are_parsed_without_execution(self):
        endpoints = self.collect_source("""
            from kamra.roles import ROLE as SERVICE_ROLE, STAFF
            @frappe.whitelist()
            @require_roles(SERVICE_ROLE, *STAFF)
            def view(): pass
        """, dependencies={"roles": """
            import module_that_must_not_be_imported
            raise RuntimeError("AST resolution must never execute the dependency")
            ROLE = "Kamra Service Account"
            STAFF = ("Finance", "Hotel Admin")
        """})
        self.assertEqual(endpoints[0]["roles"], ["Kamra Service Account", "Finance", "Hotel Admin"])

    def test_unresolved_local_import_cycle_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "Cannot resolve permission/role argument"):
            self.collect_source("""
                from kamra.roles_a import ROLE
                @frappe.whitelist()
                @require_roles(ROLE)
                def view(): pass
            """, dependencies={
                "roles_a": "from kamra.roles_b import ROLE",
                "roles_b": "from kamra.roles_a import ROLE",
            })

    def test_real_guest_booking_imported_service_role_is_documented(self):
        selected = [module for module in gen_api.MODULES if module[0] == "guest_booking"]
        with patch.object(gen_api, "MODULES", selected):
            module = gen_api.collect()[0]
        self.assertEqual(len(module["endpoints"]), 5)
        for endpoint in module["endpoints"]:
            with self.subTest(endpoint=endpoint["name"]):
                self.assertEqual(
                    endpoint["roles"],
                    ["Kamra Service Account: read", "System Manager", "Hotel Admin", "Kamra Service Account"],
                )

    def test_starred_permission_pair_preserves_capability_and_default_roles(self):
        endpoints = self.collect_source("""
            DOCTYPE = "Apartment Work Order"
            MUTATE = (DOCTYPE,) + ("write",)
            ALIAS = MUTATE
            @frappe.whitelist(methods=["POST"])
            @require_perm(*ALIAS)
            def first(): pass
            @frappe.whitelist()
            @require_perm(*[DOCTYPE], "read")
            def second(): pass
        """)
        self.assertEqual(endpoints[0]["roles"], ["Apartment Work Order: write", "Hotel Admin"])
        self.assertEqual(endpoints[0]["required_permissions"], [{
            "doctype": "Apartment Work Order", "permission": "write", "default_roles": ["Hotel Admin"],
        }])
        self.assertEqual(endpoints[1]["roles"], [
            "Apartment Work Order: read", "Front Desk", "Hotel Admin",
        ])

    def test_invalid_or_unresolved_permission_expansion_fails_closed(self):
        for binding in (
            "",
            "MUTATE = get_permissions()",
            'MUTATE = "Apartment Work Order"',
            'MUTATE = ("Apartment Work Order", 7)',
            'MUTATE = ()',
            'MUTATE = ("Apartment Work Order",)',
            'MUTATE = ("Apartment Work Order", "read", "write")',
        ):
            with self.subTest(binding=binding), self.assertRaisesRegex(
                ValueError, "Cannot resolve permission sequence|require_perm needs exactly"
            ):
                self.collect_source(binding + """
@frappe.whitelist()
@require_perm(*MUTATE)
def view(): pass
""")

    def test_stacked_permissions_are_additive_and_rendered_in_both_outputs(self):
        endpoints = self.collect_source("""
            READ = ("Apartment Work Order", "read")
            @frappe.whitelist(methods=["POST"])
            @require_perm(*READ)
            @require_perm("Apartment Work Order", "write")
            def view(property): pass
        """)
        endpoint = endpoints[0]
        # Existing consumers retain their legacy roles field; required_permissions
        # is the additive representation of every enforced capability.
        self.assertEqual(endpoint["roles"], ["Apartment Work Order: write", "Hotel Admin"])
        self.assertEqual(endpoint["required_permissions"], [
            {"doctype": "Apartment Work Order", "permission": "read",
             "default_roles": ["Front Desk", "Hotel Admin"]},
            {"doctype": "Apartment Work Order", "permission": "write",
             "default_roles": ["Hotel Admin"]},
        ])
        modules = [{"module": "example", "folder": "Example", "note": "", "endpoints": endpoints}]
        with tempfile.TemporaryDirectory() as directory, patch.object(gen_api, "HERE", directory):
            (Path(directory) / "public").mkdir()
            gen_api.write_markdown(modules)
            gen_api.write_postman(modules)
            markdown = (Path(directory) / "api-reference.md").read_text()
            collection = json.loads((Path(directory) / "public/kamra.postman_collection.json").read_text())
            description = collection["item"][0]["item"][0]["request"]["description"]
            for rendered in (markdown, description):
                self.assertIn("Apartment Work Order: read", rendered)
                self.assertIn("Apartment Work Order: write", rendered)
                self.assertIn("Every listed capability is required.", rendered)
                self.assertIn("multiple or customized roles", rendered)
                self.assertIn("Runtime property and object checks", rendered)

    def test_real_finance_upload_retains_mutate_and_statement_read_checks(self):
        selected = [module for module in gen_api.MODULES if module[0] == "ota_finance_reconciliation"]
        with patch.object(gen_api, "MODULES", selected):
            module = gen_api.collect()[0]
        endpoint = next(e for e in module["endpoints"] if e["name"] == "upload_statement")
        self.assertEqual(
            [gen_api.permission_label(check) for check in endpoint["required_permissions"]],
            ["OTA Finance Claim: create_claim", "OTA Statement Import: read"],
        )
        self.assertEqual(endpoint["roles"][0], "OTA Statement Import: read")
        for check in endpoint["required_permissions"]:
            self.assertIn("Finance", check["default_roles"])
        for name in ("import_statement", "review_import", "allocate"):
            with self.subTest(endpoint=name):
                other = next(e for e in module["endpoints"] if e["name"] == name)
                self.assertEqual(other["roles"][0], "OTA Finance Claim: create_claim")

    def test_single_permission_outputs_remain_byte_for_byte_compatible(self):
        endpoints = self.collect_source("""
            @frappe.whitelist()
            @require_perm("Apartment Work Order", "read")
            def view(property): pass
        """)
        legacy = [{key: value for key, value in endpoint.items() if key != "required_permissions"}
                  for endpoint in endpoints]
        rendered = []
        for rows in (legacy, endpoints):
            modules = [{"module": "example", "folder": "Example", "note": "", "endpoints": rows}]
            with tempfile.TemporaryDirectory() as directory, patch.object(gen_api, "HERE", directory):
                (Path(directory) / "public").mkdir()
                gen_api.write_markdown(modules)
                gen_api.write_postman(modules)
                rendered.append((
                    (Path(directory) / "api-reference.md").read_bytes(),
                    (Path(directory) / "public/kamra.postman_collection.json").read_bytes(),
                ))
        self.assertEqual(rendered[0], rendered[1])

    def test_existing_literal_decorator_output_is_unchanged(self):
        fn = ast.parse("""
@frappe.whitelist(allow_guest=True, methods=["POST"])
@require_roles("Finance", "Hotel Admin")
def view(): pass
""").body[0]
        self.assertEqual(gen_api.decorators(fn), (True, True, ["POST"], ["Finance", "Hotel Admin"]))

    def test_generated_reference_keeps_permission_and_postman_authentication(self):
        endpoints = self.collect_source("""
            DOCTYPE = "Apartment Work Order"
            @frappe.whitelist(methods=["POST"])
            @require_perm(DOCTYPE, "read")
            def view(property): pass
        """)
        modules = [{"module": "example", "folder": "Example", "note": "", "endpoints": endpoints}]
        with tempfile.TemporaryDirectory() as directory, patch.object(gen_api, "HERE", directory):
            (Path(directory) / "public").mkdir()
            self.assertEqual(gen_api.write_markdown(modules), 1)
            gen_api.write_postman(modules)
            markdown = (Path(directory) / "api-reference.md").read_text()
            self.assertIn("permission: " + chr(96) + "Apartment Work Order: read" + chr(96), markdown)
            self.assertIn("default roles: " + chr(96) + "Front Desk" + chr(96), markdown)
            self.assertIn(chr(96) + "Hotel Admin" + chr(96), markdown)
            collection = json.loads((Path(directory) / "public/kamra.postman_collection.json").read_text())
            request = collection["item"][0]["item"][0]["request"]
            self.assertEqual(request["method"], "POST")
            self.assertIn(
                {"key": "Authorization", "value": "token {{api_key}}:{{api_secret}}"},
                request["header"],
            )

    def test_real_work_order_module_has_documented_permission_and_default_roles(self):
        work_modules = [module for module in gen_api.MODULES if module[0] == "apartment_work_orders"]
        with patch.object(gen_api, "MODULES", work_modules):
            modules = gen_api.collect()
        work = modules[0]
        self.assertTrue(work["endpoints"])
        for endpoint in work["endpoints"]:
            with self.subTest(endpoint=endpoint["name"]):
                self.assertTrue(endpoint["roles"])
                self.assertTrue(endpoint["roles"][0].startswith("Apartment Work Order: "))
                self.assertGreater(len(endpoint["roles"]), 1)


if __name__ == "__main__":
    unittest.main()
