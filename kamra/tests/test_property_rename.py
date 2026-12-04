"""Renaming a property from Settings -> Property -> Identity.

The Property doctype is named from `property_name`, so Frappe silently puts a
plain edit of that field back on every save: the box in Settings "saved" and
then showed the old name again, with no error. save_settings now renames the
document instead, and every link to the property follows.
"""

from __future__ import annotations

import frappe

from kamra import settings
from kamra.tests.audit_fixtures import (
	TODAY,
	AuditTestCase,
	make_property,
	make_room,
	make_room_type,
)

OLD = "UT Rename Old"
NEW = "UT Rename New"
OTHER = "UT Rename Other"


class PropertyRenameTestCase(AuditTestCase):
	properties = (OLD, NEW, OTHER)

	def setUp(self):
		super().setUp()
		make_property(OLD, business_date=TODAY)
		self.rt = make_room_type(OLD, "STD", base_price=100)
		self.room = make_room(OLD, self.rt, "101")

	def rename(self, new, prop=OLD):
		return settings.save_settings(prop, "general", {"property_name": new})

	def test_the_new_name_sticks(self):
		out = self.rename(NEW)
		self.assertEqual(out["renamed_to"], NEW)
		self.assertEqual(out["values"]["property_name"], NEW)
		self.assertTrue(frappe.db.exists("Property", NEW))
		self.assertFalse(frappe.db.exists("Property", OLD))
		self.assertEqual(frappe.db.get_value("Property", NEW, "property_name"), NEW)

	def test_rooms_and_settings_follow(self):
		settings.save_settings(OLD, "finance", {"cleaning_fee": 25})
		self.rename(NEW)
		self.assertEqual(frappe.db.get_value("Room Type", self.rt, "property"), NEW)
		self.assertEqual(frappe.db.get_value("Room", self.room, "property"), NEW)
		self.assertEqual(settings.get_setting(NEW, "cleaning_fee"), 25)

	def test_other_settings_in_the_same_save_are_kept(self):
		out = settings.save_settings(
			OLD, "general", {"property_name": NEW, "city": "Newtown"})
		self.assertEqual(frappe.db.get_value("Property", NEW, "city"), "Newtown")
		self.assertEqual(out["renamed_to"], NEW)

	def test_same_name_is_not_a_rename(self):
		out = self.rename(OLD)
		self.assertNotIn("renamed_to", out)
		self.assertTrue(frappe.db.exists("Property", OLD))

	def test_surrounding_spaces_are_trimmed(self):
		self.assertEqual(self.rename(f"  {NEW}  ")["renamed_to"], NEW)

	def test_an_empty_name_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.rename("   ")
		self.assertTrue(frappe.db.exists("Property", OLD))

	def test_a_name_another_property_has_is_refused(self):
		make_property(OTHER, business_date=TODAY)
		with self.assertRaises(frappe.ValidationError):
			self.rename(OTHER)
		self.assertTrue(frappe.db.exists("Property", OLD))
		self.assertEqual(frappe.db.get_value("Property", OTHER, "property_name"), OTHER)
