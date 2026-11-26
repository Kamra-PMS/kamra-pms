"""Permission-table regressions using the same AST-only resolver as API docs."""

import importlib.util
import json
from pathlib import Path
import tempfile
import textwrap
import unittest
from unittest.mock import patch

import gen_api

SPEC = importlib.util.spec_from_file_location(
    "gen_permissions", Path(__file__).with_name("gen_permissions.py")
)
gen_permissions = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gen_permissions)


class PermissionGeneratorTests(unittest.TestCase):
    def fixture(self, directory, source):
        root = Path(directory)
        app = root / "kamra"
        app.mkdir()
        (app / "example.py").write_text(textwrap.dedent(source))
        schema = app / "kamra/doctype/apartment_work_order"
        schema.mkdir(parents=True)
        (schema / "apartment_work_order.json").write_text(json.dumps({
            "doctype": "DocType", "name": "Apartment Work Order", "module": "Kamra",
            "permissions": [
                {"role": "Front Desk", "read": 1},
                {"role": "Hotel Admin", "read": 1, "write": 1},
            ],
        }))
        for permission in ("read", "write"):
            folder = app / "kamra/permission_type" / permission
            folder.mkdir(parents=True)
            (folder / (permission + ".json")).write_text(json.dumps({
                "doc_type": "Apartment Work Order", "perm_type": permission,
            }))
        page = root / "roles-and-access.md"
        page.write_text("Before\n<!-- permissions:start -->\nold\n<!-- permissions:end -->\nAfter\n")
        return root, app, page

    def test_constant_and_starred_stacked_capabilities_are_all_listed_without_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            root, app, _page = self.fixture(directory, """
                import module_that_must_never_be_imported
                raise RuntimeError("The generator must not execute source")
                DOCTYPE = "Apartment Work Order"
                READ = (DOCTYPE, "read")
                @require_perm(*READ)
                @require_perm(DOCTYPE, "write")
                def approve(): pass
                DOCTYPE = "Other"
                @require_perm(DOCTYPE, "read")
                def later(): pass
            """)
            with patch.object(gen_permissions, "ROOT", root), patch.object(gen_api, "APP", str(app)):
                actions = gen_permissions.collect_actions()
            self.assertEqual(actions[("Apartment Work Order", "read")], ["example.approve"])
            self.assertEqual(actions[("Apartment Work Order", "write")], ["example.approve"])
            self.assertEqual(actions[("Other", "read")], ["example.later"])

    def test_generated_permission_table_keeps_roles_endpoints_and_page_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            root, app, page = self.fixture(directory, """
                DOCTYPE = "Apartment Work Order"
                MUTATE = (DOCTYPE, "write")
                @require_perm(DOCTYPE, "read")
                @require_perm(*MUTATE)
                def approve(): pass
            """)
            with patch.object(gen_permissions, "ROOT", root), patch.object(
                gen_permissions, "PAGE", page
            ), patch.object(gen_api, "APP", str(app)):
                gen_permissions.main()
            text = page.read_text()
            self.assertTrue(text.startswith("Before\n<!-- permissions:start -->\n"))
            self.assertTrue(text.endswith("<!-- permissions:end -->\nAfter\n"))
            self.assertIn("| Apartment Work Order | Read", text)
            self.assertIn("| Apartment Work Order | Write", text)
            self.assertEqual(text.count("example.approve"), 2)
            self.assertIn("Front Desk, Hotel Admin", text)
            self.assertNotIn("None:", text)

    def test_unknown_permission_names_fail_instead_of_omitting_the_endpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            root, app, _page = self.fixture(directory, """
                @require_perm(UNKNOWN, "read")
                def approve(): pass
            """)
            with patch.object(gen_permissions, "ROOT", root), patch.object(
                gen_api, "APP", str(app)
            ), self.assertRaisesRegex(ValueError, "Cannot resolve permission/role argument"):
                gen_permissions.collect_actions()

    def test_real_apartment_doctype_constant_is_present_in_the_permission_table_input(self):
        actions = gen_permissions.collect_actions()
        self.assertIn(
            "apartment_work_orders.list_orders",
            actions[("Apartment Work Order", "read")],
        )
        self.assertIn(
            "apartment_work_orders.create_order",
            actions[("Apartment Work Order", "write")],
        )


if __name__ == "__main__":
    unittest.main()
