"""A site that is sold in parts (site config `kamra_allowed_modules`): modules outside the
plan are off everywhere, cannot be switched on, and the app is told so it can show a lock."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from kamra.api import ALL_MODULES, enabled_modules, set_enabled_modules, whoami
from kamra.notifications import visible_modules
from kamra.settings import _enabled_modules


class TestPlanModules(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.property = frappe.get_doc({
			"doctype": "Property", "property_name": "Plan Inn " + frappe.generate_hash(length=8),
			"city": "Kochi", "country": "India"}).insert(ignore_permissions=True).name
		self.addCleanup(frappe.db.rollback)

	def plan(self, modules):
		return patch.dict(frappe.local.conf, {"kamra_allowed_modules": modules})

	def test_without_a_plan_nothing_is_locked(self):
		with self.plan(None):
			self.assertCountEqual(enabled_modules(self.property), ALL_MODULES)
			self.assertNotIn("locked_modules", whoami())

	def test_modules_outside_the_plan_are_off_and_shown_as_locked(self):
		for raw in ("", "front-desk,admin,finance,events,phones"):
			frappe.db.set_value("Property", self.property, "enabled_modules", raw)
			with self.plan("front-desk,housekeeping,booking-engine,admin,finance"):
				for on in (enabled_modules(self.property), _enabled_modules(self.property)):
					self.assertNotIn("events", on)
					self.assertIn("finance", on)
				self.assertNotIn("events", visible_modules(self.property, "Administrator"))
				self.assertEqual(whoami()["locked_modules"], ["operations", "fnb", "events", "revenue"])
				self.assertTrue(whoami()["plan_url"].startswith("https://"))
		self.assertIn("phones", enabled_modules(self.property))      # never sold as a part

	def test_a_locked_module_cannot_be_switched_on_until_the_plan_has_it(self):
		with self.plan("front-desk,admin,finance"):
			with self.assertRaises(frappe.ValidationError):
				set_enabled_modules(self.property, "finance,events")
		with self.plan("front-desk,admin,finance,events"):
			self.assertIn("events", set_enabled_modules(self.property, "finance,events")["modules"])
