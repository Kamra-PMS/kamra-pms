"""Offline theme preference contracts. Run python -B kamra/tests/test_desk_theme.py."""

import importlib.util
import runpy
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]


class DeskThemeTests(unittest.TestCase):
	def setUp(self):
		self.preferences = {"one@example.invalid": "Automatic", "two@example.invalid": "Dark"}
		self.field = types.SimpleNamespace(options="Light\nDark\nAutomatic\nCustom", default="Light")
		self.frappe = types.ModuleType("frappe")
		self.frappe.session = types.SimpleNamespace(user="one@example.invalid")
		self.frappe.whitelist = Mock(side_effect=lambda: lambda fn: fn)
		self.frappe.get_meta = Mock(return_value=types.SimpleNamespace(get_field=lambda name: self.field))
		self.frappe.db = types.SimpleNamespace(
			set_value=Mock(side_effect=self.save),
			get_value=Mock(side_effect=lambda doctype, user, field: self.preferences.get(user)),
		)
		self.native = Mock(return_value="native-result")
		self.setter = Mock(side_effect=self.set_property)
		modules = {
			"frappe": self.frappe,
			"frappe.core.doctype.user.user": types.SimpleNamespace(switch_theme=self.native),
			"frappe.custom.doctype.property_setter.property_setter": types.SimpleNamespace(make_property_setter=self.setter),
		}
		self.modules = patch.dict(sys.modules, modules)
		self.modules.start()
		self.addCleanup(self.modules.stop)
		spec = importlib.util.spec_from_file_location("synthetic_desk_theme", ROOT / "kamra/desk_theme.py")
		self.theme = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(self.theme)

	def save(self, doctype, user, field, value):
		self.assertEqual((doctype, field), ("User", "desk_theme"))
		self.preferences[user] = value

	def set_property(self, doctype, field, property_name, value, property_type):
		self.assertEqual((doctype, field, property_type), ("User", "desk_theme", "Text"))
		self.assertIn(property_name, ("options", "default"))
		setattr(self.field, property_name, value)

	def test_hybrid_is_saved_for_current_user_only(self):
		self.theme.switch_theme("Hybrid")
		self.assertEqual(self.preferences, {"one@example.invalid": "Hybrid", "two@example.invalid": "Dark"})
		self.frappe.session.user = "two@example.invalid"
		self.theme.switch_theme("Hybrid")
		self.assertEqual(self.preferences["two@example.invalid"], "Hybrid")
		self.native.assert_not_called()
		self.frappe.whitelist.assert_called_once_with()

	def test_native_and_unknown_values_are_delegated_unchanged(self):
		for value in ("Light", "Dark", "Automatic", "System", "hybrid", "unknown", None):
			self.assertEqual(self.theme.switch_theme(value), "native-result")
			self.native.assert_called_with(value)
		self.frappe.db.set_value.assert_not_called()

	def test_hybrid_accepts_no_target_user_argument(self):
		with self.assertRaises(TypeError):
			self.theme.switch_theme("Hybrid", user="two@example.invalid")
		self.frappe.db.set_value.assert_not_called()

	def test_migration_is_additive_idempotent_and_only_changes_metadata(self):
		self.theme.ensure_hybrid_theme_option()
		self.theme.ensure_hybrid_theme_option()
		self.assertEqual(self.field.options, "Light\nDark\nAutomatic\nCustom\nHybrid")
		self.assertEqual(self.field.default, "Hybrid")
		self.assertEqual(self.setter.call_count, 2)
		self.assertEqual(self.preferences, {"one@example.invalid": "Automatic", "two@example.invalid": "Dark"})
		self.frappe.db.set_value.assert_not_called()

	def test_existing_hybrid_option_does_not_write(self):
		self.field.options += "\nHybrid"
		self.field.default = "Hybrid"
		self.theme.ensure_hybrid_theme_option()
		self.setter.assert_not_called()

	def native_context(self, saved):
		# Counterexample: native sessions.get has already hidden raw unset as Light.
		native = saved or "Light"
		return {"path": "desk", "template": "www/desk.html", "desk_theme": native,
		        "boot": {"desk_theme": native, "keep": {"value": "untouched"}}}

	def test_unset_resolves_after_native_light_fallback_without_saving(self):
		for saved in (None, ""):
			with self.subTest(saved=saved):
				self.preferences["one@example.invalid"] = saved
				context = self.native_context(saved)
				cached_boot = context["boot"]
				self.assertEqual(context["desk_theme"], "Light")
				self.theme.apply_default_theme(context)
				self.assertEqual(context["desk_theme"], "Hybrid")
				self.assertEqual(context["boot"]["desk_theme"], "Hybrid")
				self.assertEqual(cached_boot["desk_theme"], "Light")
				self.assertIsNot(context["boot"], cached_boot)
				self.assertEqual(context["boot"]["keep"], {"value": "untouched"})
				self.assertEqual(self.preferences["one@example.invalid"], saved)
		self.frappe.db.set_value.assert_not_called()

	def test_every_saved_value_is_preserved_including_legacy_defaults(self):
		for saved in ("Light", "Dark", "Automatic", "Hybrid", "System", "Custom", " "):
			with self.subTest(saved=saved):
				self.preferences["one@example.invalid"] = saved
				context = self.native_context(saved)
				cached_boot = context["boot"]
				self.theme.apply_default_theme(context)
				self.assertEqual(context["desk_theme"], saved)
				self.assertEqual(context["boot"]["desk_theme"], saved)
				self.assertIs(context["boot"], cached_boot)
		self.frappe.db.set_value.assert_not_called()

	def test_only_authenticated_native_desk_context_is_changed(self):
		for change in ({"path": "login"}, {"template": "www/kamra.html"}, {"boot": None},
		               {"boot": "serialized"}, {"template": None}, {"path": None}):
			context = self.native_context(None)
			context.update(change)
			before = dict(context)
			self.theme.apply_default_theme(context)
			self.assertEqual(context, before)
		for user in ("Guest", None):
			self.frappe.session.user = user
			context = self.native_context(None)
			self.theme.apply_default_theme(context)
			self.assertEqual(context["desk_theme"], "Light")
		self.frappe.db.get_value.assert_not_called()
		self.frappe.db.set_value.assert_not_called()

	def test_hook_registration_preserves_existing_handlers(self):
		hooks = runpy.run_path(str(ROOT / "kamra/hooks.py"))
		self.assertEqual(hooks["app_include_js"], ["/assets/kamra/js/desk_theme.js"])
		self.assertEqual(hooks["app_include_css"], ["/assets/kamra/css/desk_theme.css"])
		self.assertEqual(hooks["after_install"], ["kamra.install.after_install", "kamra.desk_theme.ensure_hybrid_theme_option"])
		self.assertEqual(hooks["after_migrate"], ["kamra.install.after_migrate", "kamra.desk_theme.ensure_hybrid_theme_option"])
		self.assertEqual(hooks["override_whitelisted_methods"]["frappe.core.doctype.user.user.switch_theme"], "kamra.desk_theme.switch_theme")
		self.assertNotIn("boot_session", hooks)
		self.assertEqual(hooks["update_website_context"], ["kamra.desk_theme.apply_default_theme"])


if __name__ == "__main__":
	unittest.main()
