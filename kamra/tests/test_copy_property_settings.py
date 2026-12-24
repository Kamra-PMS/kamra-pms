"""Copy property settings to other properties (#1013).

Preview writes nothing, apply writes only allowlisted fields, the fields
that belong to one property are never copied, and a user who may not
write a target is refused."""

from __future__ import annotations

import json
import os

import frappe

from kamra import settings
from kamra.tests.audit_fixtures import AuditTestCase, ensure_user, make_property

SRC = "UT Copy Source"
DST = "UT Copy Target"
REVENUE = "ut-copy-revenue@example.com"


class CopyPropertySettingsTestCase(AuditTestCase):
	properties = (SRC, DST)

	def setUp(self):
		super().setUp()
		make_property(SRC, minimum_nights=3, free_cancel_days=7, house_rules="No parties",
		              phone="+1 111", page_slug="ut-copy-source", gstin="SRC-TAX")
		make_property(DST, minimum_nights=1, free_cancel_days=1, house_rules="",
		              phone="+1 222", page_slug="ut-copy-target", gstin="DST-TAX")

	def copy(self, **kw):
		kw.setdefault("targets", [DST])
		return settings.copy_property_settings(SRC, **kw)

	def test_allowlist_names_real_fields_only(self):
		path = os.path.join(os.path.dirname(settings.__file__),
		                    "kamra", "doctype", "property", "property.json")
		with open(path) as f:
			names = {d["fieldname"] for d in json.load(f)["fields"]}
		self.assertFalse(set(settings.COPY_FIELDS) - names)
		for never in ("property_name", "phone", "email", "address_line", "latitude",
		              "page_slug", "gstin", "permit_id", "hero_image", "gallery",
		              "mcp_enabled", "business_date", "access_instructions"):
			self.assertNotIn(never, settings.COPY_FIELDS)

	def test_preview_writes_nothing(self):
		out = self.copy(dry_run=1)
		diff = out["changes"][DST]
		self.assertEqual(diff["minimum_nights"], {"old": 1, "new": 3})
		self.assertNotIn("phone", diff)
		self.assertEqual(frappe.db.get_value("Property", DST, "minimum_nights"), 1)

	def test_apply_copies_only_the_chosen_fields(self):
		self.copy(fields=["minimum_nights"], dry_run=0)
		row = frappe.db.get_value("Property", DST, ["minimum_nights", "free_cancel_days",
		                                           "phone", "page_slug", "gstin"], as_dict=True)
		self.assertEqual(row.minimum_nights, 3)
		self.assertEqual(row.free_cancel_days, 1)  # not picked
		self.assertEqual((row.phone, row.page_slug, row.gstin),
		                 ("+1 222", "ut-copy-target", "DST-TAX"))

	def test_apply_all_never_copies_property_specific_fields(self):
		self.copy(dry_run=0)
		row = frappe.db.get_value("Property", DST, ["free_cancel_days", "house_rules",
		                                           "phone", "page_slug", "gstin"], as_dict=True)
		self.assertEqual((row.free_cancel_days, row.house_rules), (7, "No parties"))
		self.assertEqual((row.phone, row.page_slug, row.gstin),
		                 ("+1 222", "ut-copy-target", "DST-TAX"))

	def test_field_outside_the_allowlist_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.copy(fields=["phone"], dry_run=1)

	def test_user_without_write_on_target_is_refused(self):
		# Revenue Manager may edit settings but holds no write on Property
		ensure_user(REVENUE, ["Revenue Manager"])
		frappe.set_user(REVENUE)  # nosemgrep: frappe-setuser -- test persona
		with self.assertRaises(frappe.PermissionError):
			self.copy(dry_run=0)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test persona
		self.assertEqual(frappe.db.get_value("Property", DST, "minimum_nights"), 1)

	def test_copied_modules_keep_front_desk_and_admin(self):
		frappe.db.set_value("Property", SRC, "enabled_modules", "pos,housekeeping")
		self.copy(fields=["enabled_modules"], dry_run=0)
		mods = set(frappe.db.get_value("Property", DST, "enabled_modules").split(","))
		self.assertEqual(mods, {"admin", "front-desk", "housekeeping", "pos"})

	def test_amounts_are_not_copied_to_another_currency(self):
		frappe.db.set_value("Property", SRC, {"currency": "USD", "cleaning_fee": 40})
		frappe.db.set_value("Property", DST, {"currency": "EUR", "cleaning_fee": 0})
		out = self.copy(fields=["cleaning_fee", "minimum_nights"], dry_run=0)
		self.assertEqual(out["skipped"][DST], ["cleaning_fee"])
		row = frappe.db.get_value("Property", DST, ["cleaning_fee", "minimum_nights"],
		                          as_dict=True)
		self.assertEqual((row.cleaning_fee, row.minimum_nights), (0, 3))
