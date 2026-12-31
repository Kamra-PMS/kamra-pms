"""Kamra Cloud caps a site at its plan's modules (site_config
kamra_allowed_modules); an upgrade switches the new ones on by itself."""

from __future__ import annotations

from unittest.mock import patch

import frappe

from kamra import api, today_layout
from kamra.tests.audit_fixtures import AuditTestCase, make_property

PROP = "UT Module Lock"
STARTER = "front-desk,housekeeping,booking-engine,admin"


class TestModuleLock(AuditTestCase):
	def setUp(self):
		super().setUp()
		make_property(PROP)
		frappe.db.set_value("Property", PROP, "enabled_modules", "")   # empty = all
		frappe.db.set_default("kamra_plan_modules_seen", None)

	def conf(self, mods):
		return patch.dict(frappe.local.conf, {"kamra_allowed_modules": mods})

	def test_the_short_today_setting_hides_the_figures(self):
		from kamra.settings import clear_cache, write_kv
		self.assertNotIn("kpis", today_layout._built_in(PROP)["hidden"])
		write_kv(PROP, "simple_menu", 1)
		clear_cache(PROP)
		self.assertIn("kpis", today_layout._built_in(PROP)["hidden"])

	def test_a_hotel_is_advanced_until_it_picks_simple(self):
		from kamra import settings
		self.assertEqual(api.hotel_mode(PROP), "Advanced")
		settings.save_settings(PROP, "general", {"hotel_mode": "Simple"})
		self.assertEqual(api.hotel_mode(PROP), "Simple")
		self.assertIn("kpis", today_layout._built_in(PROP)["hidden"])
		# only the menu gets shorter: every module still runs
		self.assertEqual(api.running_modules(PROP), list(api.ALL_MODULES))
		with self.assertRaises(frappe.ValidationError):
			settings.save_settings(PROP, "general", {"hotel_mode": "Tiny"})

	def test_setup_keeps_the_mode_chosen(self):
		def made(name, **payload):
			return api.setup_property({"property": {"property_name": name, "country": "India"}, **payload})["property"]
		simple = made("UT Mode Simple", mode="Simple")
		self.assertEqual(api.hotel_mode(simple), "Simple")
		self.assertNotIn("fnb", api.running_modules(simple))
		self.assertIn("finance", api.running_modules(simple))
		# a small hotel with a restaurant ticks it in the guided setup
		cafe = made("UT Mode Cafe", mode="Simple", modules=["front-desk", "fnb"])
		self.assertIn("fnb", api.running_modules(cafe))
		plain = made("UT Mode Plain")
		self.assertEqual(api.hotel_mode(plain), "Advanced")
		self.assertEqual(api.running_modules(plain), list(api.ALL_MODULES))
		with self.assertRaises(frappe.ValidationError):
			made("UT Mode Wrong", mode="Tiny")

	def test_no_cap_runs_everything(self):
		with self.conf(None):
			self.assertEqual(api.running_modules(PROP), list(api.ALL_MODULES))
			self.assertEqual(api.plan_lock()["locked"], [])

	def test_the_plan_caps_what_runs_and_the_switch(self):
		with self.conf(STARTER):
			self.assertEqual(set(api.running_modules(PROP)), set(STARTER.split(",")))
			self.assertIn("fnb", api.plan_lock()["locked"])
			with self.assertRaises(frappe.ValidationError):
				api.set_enabled_modules(PROP, ["front-desk", "admin", "fnb"])
			api.set_enabled_modules(PROP, ["front-desk", "admin", "housekeeping"])   # inside: fine

	def test_a_plan_list_or_comma_string_covers_the_same_modules(self):
		for allowed in (STARTER, STARTER.split(",")):
			with self.conf(allowed):
				self.assertEqual(api.plan_modules(), set(STARTER.split(",")))
				self.assertIn("fnb", api.plan_lock()["locked"])

	def test_opt_in_phones_follows_the_cloud_plan(self):
		with self.conf(None):
			self.assertEqual(api.plan_lock()["locked"], [])
			self.assertNotIn("phones", api.plan_lock()["locked"])
		with self.conf(STARTER):
			self.assertIn("phones", api.plan_lock()["locked"])
			with self.assertRaises(frappe.ValidationError):
				api.set_enabled_modules(PROP, ["front-desk", "admin", "phones"])
		with self.conf(STARTER + ",phones"):
			self.assertNotIn("phones", api.plan_lock()["locked"])
			self.assertIn("fnb", api.plan_lock()["locked"])
			api.set_enabled_modules(PROP, ["front-desk", "admin", "phones"])

	def test_an_upgrade_switches_new_modules_on_and_keeps_a_choice_off(self):
		frappe.db.set_value("Property", PROP, "enabled_modules", "admin,booking-engine,front-desk")  # housekeeping off
		with patch("kamra.api.frappe.db.commit"):
			with self.conf(STARTER):
				api.sync_plan_modules()   # first run only records the plan
			self.assertEqual(frappe.db.get_value("Property", PROP, "enabled_modules"), "admin,booking-engine,front-desk")
			with self.conf(STARTER + ",fnb,revenue"):
				api.sync_plan_modules()
				self.assertEqual(set(api.running_modules(PROP)),
				                 {"admin", "booking-engine", "front-desk", "fnb", "revenue"})
			with self.conf(STARTER):   # downgrade: hidden, still saved
				self.assertNotIn("fnb", api.running_modules(PROP))
			self.assertIn("fnb", frappe.db.get_value("Property", PROP, "enabled_modules"))

	def test_trial_then_plan_then_an_add_on_bought_later(self):
		# the hub caps a trial at every module, the plan the day after it ends
		frappe.db.set_value("Property", PROP, "enabled_modules", STARTER)
		with patch("kamra.api.frappe.db.commit"):
			with self.conf(",".join(api.ALL_MODULES)):
				api.sync_plan_modules()   # records the full list
			with self.conf(STARTER):
				api.sync_plan_modules()   # shrinks: nothing switched on
			self.assertEqual(set(frappe.db.get_value("Property", PROP, "enabled_modules").split(",")),
			                 set(STARTER.split(",")))
			with self.conf(STARTER + ",events"):
				api.sync_plan_modules()   # Banquets bought later: counts as new
				self.assertIn("events", api.running_modules(PROP))
