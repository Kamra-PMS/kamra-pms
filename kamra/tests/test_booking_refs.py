"""A disabled room type / meal plan / rate plan is off sale: the resolver
refuses it by exact ID unless the caller asks for an existing record."""

from __future__ import annotations

import sys
import types
import unittest


class _Row(dict):
	__getattr__ = dict.get


ROWS = {
	"Room Type": [
		_Row(name="Palace-DLX", property="Palace", disabled=0, room_type_code="DLX", room_type_name="Deluxe"),
		_Row(name="Palace-OLD", property="Palace", disabled=1, room_type_code="OLD", room_type_name="Old Wing"),
		_Row(name="Annex-STD", property="Annex", disabled=0, room_type_code="STD", room_type_name="Standard"),
	],
	"Meal Plan": [
		_Row(name="Palace-BB", property="Palace", disabled=0, code="BB", label="Breakfast"),
		_Row(name="Palace-LEGACY", property="Palace", disabled=1, code="LEGACY", label="Legacy"),
	],
	"Rate Plan": [],
}


def _install_stub():
	frappe = types.ModuleType("frappe")

	class ValidationError(Exception):
		pass

	def throw(msg, exc=ValidationError):
		raise exc(msg)

	def get_value(doctype, name, fields, as_dict=False):
		row = next((r for r in ROWS[doctype] if r.name == name), None)
		if row is None:
			return None
		if isinstance(fields, str):
			return row.get(fields)
		return _Row({f: row.get(f) for f in fields})

	def get_all(doctype, filters, fields, order_by=None):
		out = []
		for r in ROWS[doctype]:
			if all(r.get(k) == v for k, v in filters.items()):
				row = _Row(name=r.name)
				for f in fields:
					if " as " in f:
						src, alias = f.split(" as ")
						row[alias] = r.get(src)
				out.append(row)
		return out

	frappe.ValidationError = ValidationError
	frappe.throw = throw
	frappe.db = types.SimpleNamespace(get_value=get_value)
	frappe.get_all = get_all
	sys.modules["frappe"] = frappe


if "frappe" not in sys.modules:
	_install_stub()

from kamra import booking_refs  # noqa: E402


class TestDisabledRefs(unittest.TestCase):
	def test_active_id_code_and_name_resolve(self):
		self.assertEqual(booking_refs.resolve_room_type("Palace", "Palace-DLX"), "Palace-DLX")
		self.assertEqual(booking_refs.resolve_room_type("Palace", "dlx"), "Palace-DLX")
		self.assertEqual(booking_refs.resolve_room_type("Palace", "Deluxe"), "Palace-DLX")

	def test_disabled_room_type_is_refused_by_exact_id(self):
		with self.assertRaisesRegex(Exception, "disabled"):
			booking_refs.resolve_room_type("Palace", "Palace-OLD")
		with self.assertRaises(Exception):
			booking_refs.resolve_room_type("Palace", "OLD")

	def test_disabled_meal_plan_is_refused_by_exact_id(self):
		self.assertEqual(booking_refs.resolve_meal_plan("Palace", "Palace-BB"), "Palace-BB")
		with self.assertRaisesRegex(Exception, "disabled"):
			booking_refs.resolve_meal_plan("Palace", "Palace-LEGACY")

	def test_existing_record_lookup_may_name_a_disabled_type(self):
		self.assertEqual(
			booking_refs.resolve_room_type("Palace", "Palace-OLD", allow_disabled=True), "Palace-OLD")

	def test_other_property_is_refused(self):
		with self.assertRaisesRegex(Exception, "another property"):
			booking_refs.resolve_room_type("Palace", "Annex-STD")
		with self.assertRaises(Exception):
			booking_refs.resolve_room_type("Palace", "Annex-STD", allow_disabled=True)


if __name__ == "__main__":
	unittest.main()
