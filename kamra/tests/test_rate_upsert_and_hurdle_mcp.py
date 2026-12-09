"""set_room_rate updates its own season instead of stacking duplicates, and
the hurdle rate tools stay inside the caller's property."""

from __future__ import annotations

import frappe

from kamra import api
from kamra.tests.audit_fixtures import (
	PROP_A,
	PROP_B,
	TODAY,
	AuditTestCase,
	d,
	make_property,
	make_room_type,
)


class RateUpsertAndHurdleTestCase(AuditTestCase):
	def setUp(self):
		super().setUp()
		self.at(TODAY)
		make_property(PROP_A, business_date=TODAY)
		make_property(PROP_B, business_date=TODAY)
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)

	def seasons(self, **filters):
		return frappe.get_all(
			"Season", filters={"property": PROP_A, "room_type": self.rt, **filters},
			pluck="name")

	def hand_made(self, **kw):
		return frappe.get_doc(dict({
			"doctype": "Season", "property": PROP_A, "season_name": "UT Diwali",
			"room_type": self.rt, "start_date": d(10), "end_date": d(12),
			"adjustment_type": "Absolute", "adjustment_value": 1800, "priority": 10,
		}, **kw)).insert(ignore_permissions=True)

	# ---- days of the week ----

	def test_days_are_canonical_whatever_the_order_or_language(self):
		norm = api._normalize_days_of_week
		self.assertEqual(norm(["Wed", "Mon", "Tue"]), "Mon,Tue,Wed")
		self.assertEqual(norm("Fri, Sat"), "Fri,Sat")
		self.assertEqual(norm("lun, mar, mié"), "Mon,Tue,Wed")
		self.assertEqual(norm(["segunda-feira", "terça", "quarta"]), "Mon,Tue,Wed")
		self.assertEqual(norm("weekend"), "Sat,Sun")
		self.assertEqual(norm('["Sat", "Fri"]'), "Fri,Sat")

	def test_every_day_is_no_day_filter(self):
		norm = api._normalize_days_of_week
		for value in (None, "", "all", "*", "weekday, weekend",
		              ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]):
			self.assertIsNone(norm(value), value)

	def test_an_unknown_day_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			api._normalize_days_of_week("Funday")

	def test_a_day_range_is_refused_not_read_as_its_first_day(self):
		with self.assertRaises(frappe.ValidationError) as caught:
			api._normalize_days_of_week("Mon-Fri")
		self.assertIn("List each day", str(caught.exception))
		with self.assertRaises(frappe.ValidationError):
			api.set_room_rate(PROP_A, self.rt, d(10), d(12), 1500, days_of_week="Mon-Fri")
		self.assertEqual(self.seasons(), [])

	# ---- set_room_rate ----

	def test_setting_the_same_rate_twice_updates_one_season(self):
		first = api.set_room_rate(PROP_A, self.rt, d(10), d(12), 1500)
		self.assertFalse(first["updated"])
		self.assertIsNone(first["previous_rate"])

		second = api.set_room_rate(PROP_A, self.rt, d(10), d(12), 1700)
		self.assertTrue(second["updated"])
		self.assertEqual(second["season"], first["season"])
		self.assertEqual(second["previous_rate"], 1500.0)
		self.assertEqual(self.seasons(), [first["season"]])
		self.assertEqual(
			frappe.db.get_value("Season", first["season"], "adjustment_value"), 1700)

	def test_other_weekdays_on_the_same_dates_are_another_season(self):
		mid = api.set_room_rate(PROP_A, self.rt, d(0), d(14), 1200, days_of_week="Mon,Tue,Wed")
		wknd = api.set_room_rate(PROP_A, self.rt, d(0), d(14), 1900, days_of_week="Fri,Sat")
		self.assertNotEqual(mid["season"], wknd["season"])

		again = api.set_room_rate(PROP_A, self.rt, d(0), d(14), 1300, days_of_week="Wed, Mon, Tue")
		self.assertTrue(again["updated"])
		self.assertEqual(again["season"], mid["season"])
		self.assertEqual(len(self.seasons()), 2)
		self.assertEqual(
			frappe.db.get_value("Season", wknd["season"], "adjustment_value"), 1900)

	def test_a_hand_made_season_on_the_same_dates_is_left_alone(self):
		own = self.hand_made(minimum_nights=3, non_refundable=1, is_holiday=1)
		kept = ("season_name", "adjustment_value", "priority", "minimum_nights",
		        "non_refundable", "is_holiday")
		before = frappe.db.get_value("Season", own.name, kept)

		first = api.set_room_rate(PROP_A, self.rt, d(10), d(12), 1500)
		self.assertFalse(first["updated"])
		self.assertNotEqual(first["season"], own.name)

		second = api.set_room_rate(PROP_A, self.rt, d(10), d(12), 1600)
		self.assertTrue(second["updated"])
		self.assertEqual(second["season"], first["season"])
		self.assertEqual(second["duplicates_removed"], [])

		self.assertEqual(sorted(self.seasons()), sorted([own.name, first["season"]]))
		self.assertEqual(frappe.db.get_value("Season", own.name, kept), before)

	def test_earlier_duplicates_of_its_own_are_cleared(self):
		for value in (1400, 1450):
			self.hand_made(season_name=f"{api._RATE_SET_PREFIX}STD old", adjustment_value=value,
			               priority=100)
		out = api.set_room_rate(PROP_A, self.rt, d(10), d(12), 1500)
		self.assertTrue(out["updated"])
		self.assertEqual(len(out["duplicates_removed"]), 1)
		self.assertEqual(self.seasons(), [out["season"]])

	def test_disabled_and_percent_seasons_are_not_the_one_to_update(self):
		off = self.hand_made(season_name=f"{api._RATE_SET_PREFIX}STD off", disabled=1)
		pct = self.hand_made(season_name=f"{api._RATE_SET_PREFIX}STD pct",
		                     adjustment_type="Percent", adjustment_value=15)
		out = api.set_room_rate(PROP_A, self.rt, d(10), d(12), 1500)
		self.assertFalse(out["updated"])
		self.assertNotIn(out["season"], (off.name, pct.name))

	def test_a_weekend_rail_does_not_block_a_midweek_rate(self):
		frappe.get_doc({
			"doctype": "Rate Guardrail", "property": PROP_A, "room_type": self.rt,
			"floor_price": 2000, "ceiling_price": 5000, "days_of_week": "Sat,Sun",
		}).insert(ignore_permissions=True)
		out = api.set_room_rate(PROP_A, self.rt, d(0), d(14), 1200, days_of_week="Mon,Tue,Wed")
		self.assertEqual(out["rate"], 1200.0)
		with self.assertRaises(frappe.ValidationError):
			api.set_room_rate(PROP_A, self.rt, d(0), d(14), 1200, days_of_week="weekend")

	def test_bad_dates_and_a_zero_rate_are_refused(self):
		with self.assertRaises(frappe.ValidationError):
			api.set_room_rate(PROP_A, self.rt, d(12), d(10), 1500)
		with self.assertRaises(frappe.ValidationError):
			api.set_room_rate(PROP_A, self.rt, d(10), d(10), 0)

	# ---- hurdle rates ----

	def test_a_hurdle_tier_is_made_updated_and_deleted(self):
		made = api.save_hurdle_rate(PROP_A, occupancy_from=90, premium_pct=15)
		self.assertTrue(made["ok"])
		self.assertFalse(made["updated"])
		self.assertEqual([r.name for r in api.hurdle_rates(PROP_A)], [made["name"]])

		again = api.save_hurdle_rate(PROP_A, occupancy_from=90, premium_pct=20, min_rate=450)
		self.assertTrue(again["updated"])
		self.assertEqual(again["name"], made["name"])
		self.assertEqual(again["previous"]["premium_pct"], 15.0)
		self.assertEqual(len(api.hurdle_rates(PROP_A)), 1)

		gone = api.delete_hurdle_rate(property=PROP_A, occupancy_from=90)
		self.assertEqual(gone["deleted"], [made["name"]])
		self.assertEqual(api.hurdle_rates(PROP_A), [])

	def test_a_room_type_tier_and_the_property_tier_are_two_rows(self):
		whole = api.save_hurdle_rate(PROP_A, 90, premium_pct=15, room_type="all")
		typed = api.save_hurdle_rate(PROP_A, 90, premium_pct=25, room_type=self.rt)
		self.assertNotEqual(whole["name"], typed["name"])

		again = api.save_hurdle_rate(PROP_A, 90, premium_pct=18, room_type="*")
		self.assertTrue(again["updated"])
		self.assertEqual(again["name"], whole["name"])
		self.assertEqual(len(api.hurdle_rates(PROP_A)), 2)

	def test_hurdle_bounds_are_checked(self):
		for kw in ({"occupancy_from": -1}, {"occupancy_from": 101},
		           {"occupancy_from": 80, "premium_pct": -5}):
			with self.assertRaises(frappe.ValidationError):
				api.save_hurdle_rate(PROP_A, **kw)
		with self.assertRaises(frappe.ValidationError):
			api.delete_hurdle_rate(property=PROP_A)

	def test_another_property_tier_cannot_be_saved_or_deleted_by_name(self):
		theirs = api.save_hurdle_rate(PROP_B, occupancy_from=85, premium_pct=10)["name"]

		with self.assertRaises(frappe.PermissionError):
			api.save_hurdle_rate(PROP_A, occupancy_from=50, premium_pct=40, name=theirs)
		with self.assertRaises(frappe.PermissionError):
			api.delete_hurdle_rate(name=theirs, property=PROP_A)

		self.assertEqual(
			frappe.db.get_value("Hurdle Rate", theirs,
			                    ["property", "occupancy_from", "premium_pct"]),
			(PROP_B, 85.0, 10.0))

	# ---- MCP and assistant ----

	def test_the_tools_are_registered_for_mcp_and_the_assistant(self):
		from kamra import assistant, mcp_tools

		by_name = mcp_tools.BY_NAME
		for tool in ("set_room_rate", "list_hurdle_rates", "save_hurdle_rate",
		             "delete_hurdle_rate"):
			self.assertIn(tool, by_name)
			self.assertIn(tool, assistant.EXTRA_TOOLS)

		self.assertIn("days_of_week",
		              mcp_tools.input_schema(by_name["set_room_rate"])["properties"])
		self.assertFalse(by_name["list_hurdle_rates"].mutating)
		self.assertTrue(by_name["save_hurdle_rate"].mutating)
		self.assertIn("save_hurdle_rate", mcp_tools.IDEMPOTENT)
		self.assertIn("delete_hurdle_rate", mcp_tools.DESTRUCTIVE)

		# the property is the caller's, never an argument
		self.assertEqual(
			mcp_tools.prepare_arguments(
				by_name["save_hurdle_rate"],
				{"occupancy_from": 90, "premium_pct": 15, "room_type": "STD", "unknown": "x"},
				PROP_A),
			{"occupancy_from": 90, "premium_pct": 15, "room_type": "STD", "property": PROP_A})
