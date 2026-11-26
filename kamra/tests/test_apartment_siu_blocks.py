"""Exercise real SIU availability with synthetic records only; no Frappe site or DB."""

import copy
import importlib.util
import sys
import types
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch


class Row(dict):
	def __getattr__(self, key):
		return self.get(key)


class Store:
	def __init__(self):
		self.rows = {name: [] for name in ("Sellable Unit", "Sellable Unit Room", "Room", "Reservation", "Room Block")}
		self.categories = {"ROOM": "Room", "VILLA": "Villa"}
		self.queries = []
		frappe = types.ModuleType("frappe")
		frappe.get_all = self.get_all
		frappe._dict = Row
		frappe.throw = lambda message: (_ for _ in ()).throw(ValueError(message))
		frappe.db = types.SimpleNamespace(get_value=self.get_value, has_column=lambda *a: True,
			exists=lambda dt, filters: dt == "DocType" or bool(self.get_all(dt, filters=filters)))
		utils = types.ModuleType("frappe.utils")
		utils.getdate = lambda value: value if isinstance(value, date) else date.fromisoformat(value)
		utils.add_days = lambda value, n: utils.getdate(value) + timedelta(days=n)
		utils.date_diff = lambda end, start: (utils.getdate(end) - utils.getdate(start)).days
		state = types.ModuleType("kamra.reservation_state")
		state.LIVE_STATUSES = ("Confirmed", "Checked In", "Held", "Pending Payment")
		reservation = types.ModuleType("kamra.kamra.doctype.reservation.reservation")
		reservation.is_entire_place = lambda rt: self.categories.get(rt) == "Villa"
		self.modules = {"frappe": frappe, "frappe.utils": utils, "kamra.reservation_state": state,
			"kamra.kamra.doctype.reservation.reservation": reservation}
		with patch.dict(sys.modules, self.modules):
			spec = importlib.util.spec_from_file_location("_synthetic_siu_availability",
				Path(__file__).parents[1] / "siu/availability.py")
			self.api = importlib.util.module_from_spec(spec)
			spec.loader.exec_module(self.api)

	def get_value(self, doctype, name, field):
		if doctype == "Room Type" and field == "room_category":
			return self.categories.get(name)
		raise AssertionError("Unexpected database operation")

	def get_all(self, doctype, *, filters, fields=None, **kwargs):
		self.queries.append((doctype, copy.deepcopy(filters)))
		def matches(row):
			for key, value in filters.items():
				actual = row.get(key)
				if isinstance(value, tuple):
					op, value = value
					if not {"in": lambda: actual in value, "<": lambda: actual < value,
						">": lambda: actual > value}[op]():
						return False
				elif actual != value:
					return False
			return True
		return [Row({field: row.get(field) for field in fields}) if fields else Row(row)
			for row in self.rows[doctype] if matches(row)]

	def room(self, name, property="P", room_type="ROOM"):
		self.rows["Room"].append(Row(name=name, property=property, room_type=room_type,
			room_number=name, housekeeping_status="Ready"))

	def unit(self, name, kind, rooms=(), property="P", room_type="ROOM", group="shared"):
		self.rows["Sellable Unit"].append(Row(name=name, unit_name=name, unit_kind=kind,
			property=property, room_type=room_type, competition_group=group, is_active=1))
		for room in rooms:
			self.rows["Sellable Unit Room"].append(Row(parent=name, room=room))

	def block(self, room, start="2027-01-01", end="9999-12-31", property="P", status="Active", reason="Other"):
		self.rows["Room Block"].append(Row(name="block-" + str(len(self.rows["Room Block"])),
			room=room, property=property, from_date=start, to_date=end, block_status=status, reason=reason))

	def search(self, start="2028-06-01", end="2028-06-02", **kwargs):
		# This synthetic SIU fixture represents the default policy-absent branch.
		with patch.dict(sys.modules, self.modules), patch("kamra.nightly_quota.enabled", return_value=False):
			return self.api.availability("P", check_in_date=start, check_out_date=end, **kwargs)


class ApartmentSiuBlockTests(unittest.TestCase):
	def setUp(self):
		self.store = Store()

	def test_filtered_whole_property_uses_member_block_after_night_366(self):
		s = self.store
		s.room("101")
		s.unit("member", "individual", ["101"])
		s.unit("whole", "whole_property", room_type="VILLA")
		s.block("101")
		row, = s.search(room_type="VILLA", include_reasons=True)
		self.assertEqual(row["sellable_per_night"], [0])
		self.assertEqual(row["rooms"], [])
		self.assertEqual(row["blocked"], [{"date": "2028-06-01", "reason": "room_block", "reference": "block-0"}])

	def test_whole_property_explicit_rooms_respect_blocks_and_preserve_response(self):
		s = self.store
		s.room("101")
		s.room("102")
		s.unit("whole", "whole_property", ["101"], room_type="VILLA")
		s.block("102")
		self.assertEqual(s.search(siu="whole")[0]["sellable"], 1)
		s.block("101", reason="Owner use")
		row, = s.search(siu="whole", include_reasons=True)
		self.assertEqual([r["name"] for r in row["rooms"]], ["101"])
		self.assertEqual(row["sellable"], 0)
		self.assertEqual(row["blocked"][0]["reason"], "owner_block")

	def test_same_property_composite_group_members_are_part_of_whole_listing(self):
		s = self.store
		for room in ("101", "102", "unrelated"):
			s.room(room)
		s.unit("pair", "composite", ["101", "102"])
		s.unit("whole", "whole_property", room_type="VILLA")
		s.block("unrelated")
		self.assertEqual(s.search(siu="whole")[0]["sellable"], 1)
		s.block("102")
		self.assertEqual(s.search(siu="whole")[0]["sellable"], 0)

	def test_villa_without_links_or_group_members_uses_legacy_nonvilla_rooms(self):
		s = self.store
		s.room("101")
		s.room("other-villa", room_type="VILLA-OTHER")
		s.categories["VILLA-OTHER"] = "Villa"
		s.unit("whole", "whole_property", room_type="VILLA")
		s.block("other-villa")
		self.assertEqual(s.search()[0]["sellable"], 1)
		s.block("101")
		self.assertEqual(s.search()[0]["sellable"], 0)

	def test_villa_own_inventory_fallback_does_not_take_unrelated_member_rooms(self):
		s = self.store
		s.room("villa-own", room_type="VILLA")
		s.room("101")
		s.unit("whole", "whole_property", room_type="VILLA")
		s.block("101")
		self.assertEqual(s.search()[0]["sellable"], 1)
		s.block("villa-own")
		self.assertEqual(s.search()[0]["sellable"], 0)

	def test_unmapped_custom_whole_property_conservatively_uses_property_rooms(self):
		s = self.store
		s.room("101")
		s.unit("whole", "whole_property")
		s.block("101")
		self.assertEqual(s.search()[0]["sellable"], 0)

	def test_cross_property_group_collision_links_blocks_and_bookings_do_not_leak(self):
		s = self.store
		s.room("101")
		s.room("foreign", property="Q")
		s.unit("member", "individual", ["101"])
		s.unit("foreign-member", "individual", ["foreign"], property="Q")
		s.unit("whole", "whole_property", room_type="VILLA")
		# A malformed cross-property child link must not enter the physical scope.
		s.rows["Sellable Unit Room"].append(Row(parent="member", room="foreign"))
		s.block("foreign", property="Q")
		s.block("101", property="Q")
		s.rows["Reservation"].append(Row(name="foreign-booking", property="Q", sellable_unit="foreign-member",
			room="foreign", room_type="ROOM", check_in_date="2028-06-01", check_out_date="2028-06-02", status="Confirmed"))
		row, = s.search(siu="whole", include_reasons=True)
		self.assertEqual((row["sellable"], row["blocked"]), (1, []))
		for doctype, filters in s.queries:
			if doctype in ("Room", "Room Block", "Reservation", "Sellable Unit"):
				self.assertEqual(filters.get("property"), "P")

	def test_active_block_has_exclusive_end_and_released_blocks_do_not_hold(self):
		s = self.store
		s.room("101")
		s.unit("member", "individual", ["101"])
		s.unit("whole", "whole_property", room_type="VILLA")
		s.block("101", start="2028-06-01", end="2028-06-03")
		s.block("101", status="Released")
		row, = s.search(start="2028-05-31", end="2028-06-04", siu="whole")
		self.assertEqual(row["sellable_per_night"], [1, 0, 0, 1])
		self.assertEqual(s.search(start="2028-06-03", end="2028-06-04", siu="whole")[0]["sellable"], 1)

	def test_individual_and_composite_block_behavior_is_preserved(self):
		s = self.store
		s.room("101")
		s.room("102")
		s.unit("member", "individual", ["101"])
		s.unit("pair", "composite", ["101", "102"])
		s.block("102")
		rows = {r["siu"]: r for r in s.search()}
		self.assertEqual(rows["member"]["sellable"], 1)
		self.assertEqual(rows["pair"]["sellable"], 0)
		self.assertNotIn("blocked", rows["pair"])

	def test_day_use_includes_a_block_beginning_on_the_arrival_date(self):
		s = self.store
		s.room("101")
		s.unit("whole", "whole_property", ["101"], room_type="VILLA")
		s.block("101", start="2028-06-01", end="2028-06-02")
		row, = s.search(start="2028-06-01", end="2028-06-01", include_reasons=True)
		self.assertEqual(row["sellable_per_night"], [0])
		self.assertEqual(row["blocked"][0]["reference"], "block-0")


if __name__ == "__main__":
	unittest.main()
