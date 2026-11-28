"""Direct SIU entry-point caps; real SIU code, fake core/storage boundaries.

Run ``python -B kamra/tests/test_nightly_quota_siu.py``. No Frappe, network,
database, provider or per-type channel allotment is created by these tests.
"""

import importlib.util
import sys
import types
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
START, MIDDLE, END = "2031-03-12", "2031-03-13", "2031-03-14"


class D(dict):
	def __getattr__(self, key):
		return self.get(key)


def day(value):
	return value if isinstance(value, date) else date.fromisoformat(value)


def unit(name, room_type="STD", room=None, kind="individual"):
	return D(name=name, unit_name=name, unit_kind=kind, room_type=room_type,
	         competition_group="GROUP", rooms=[D(name=room or name, room_number=name,
	                                            housekeeping_status="Clean")])


class SIUQuotaTest(unittest.TestCase):
	def setUp(self):
		self.units = [unit("R1"), unit("R2"), unit("R3")]
		self.global_limit, self.global_nights = 2, {}
		self.type_limits, self.span_limits, self.span_choices = {"STD": 2, "DLX": 2}, {}, {}
		self.frappe = types.ModuleType("frappe")
		self.frappe._dict = D
		self.frappe.db = Mock()
		self.frappe.db.exists.return_value = True
		self.frappe.throw = lambda message: (_ for _ in ()).throw(ValueError(message))
		self.quota = types.ModuleType("kamra.nightly_quota")
		self.quota.enabled = Mock(return_value=True)
		self.quota.remaining = Mock(side_effect=self.remaining)
		self.quota.eligible_rooms = Mock(side_effect=self.eligible)
		self.api = types.ModuleType("kamra.api")
		self.api._nightly_quota_read_limit = Mock(side_effect=self.limit)
		self.api.available_rooms = Mock(side_effect=AssertionError("No SIU/API recursion"))
		state = types.ModuleType("kamra.reservation_state")
		state.LIVE_STATUSES = ("Confirmed", "Checked In", "Held", "Pending Payment")
		utils = types.ModuleType("frappe.utils")
		utils.getdate = day
		utils.date_diff = lambda end, start: (day(end) - day(start)).days
		utils.add_days = lambda start, days: day(start) + timedelta(days=days)
		kamra = types.ModuleType("kamra")
		kamra.__path__ = [str(ROOT)]
		kamra.nightly_quota = self.quota
		self.enterContext(patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": utils,
		    "kamra": kamra, "kamra.nightly_quota": self.quota, "kamra.api": self.api,
		    "kamra.monthly_quota": types.SimpleNamespace(max_monthly_hold=lambda *a, **k: 0),
		    "kamra.reservation_state": state}))
		spec = importlib.util.spec_from_file_location("quota_siu_synthetic", ROOT / "siu" / "availability.py")
		self.module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(self.module)
		self.loader = self.enterContext(patch.object(self.module, "_load_units", side_effect=self.load_units))
		self.legacy = [self.enterContext(patch.object(self.module, name,
		    side_effect=AssertionError("Enabled quota must not subtract legacy inventory again")))
		    for name in ("_load_bookings", "_load_room_blocks", "_competition_state", "_villa_lockout_state")]

	def load_units(self, property, siu=None, room_type=None):
		return [u for u in self.units if (not room_type or u.room_type == room_type) and (not siu or u.name == siu)]

	def remaining(self, property, room_type, night):
		self.assertIsNone(room_type)  # Global budget is not independently allocated to each type.
		return self.global_nights.get(str(night), self.global_limit)

	def limit(self, property, room_type, start, end):
		return self.span_limits.get((room_type, str(start), str(end)), self.type_limits.get(room_type, 0))

	def eligible(self, property, room_type, start, end):
		return self.span_choices.get((room_type, str(start), str(end)),
		    {u.rooms[0].name for u in self.units if u.room_type == room_type and u.rooms})

	def rows(self, **kwargs):
		return self.module.availability("PILOT", check_in_date=START, check_out_date=END, **kwargs)

	def test_direct_availability_is_capped_by_shared_global_residual(self):
		rows = self.rows()
		self.assertEqual(sum(row["sellable"] for row in rows), 2)
		self.assertEqual([sum(row["sellable_per_night"][i] for row in rows) for i in range(2)], [2, 2])
		for legacy in self.legacy:
			legacy.assert_not_called()
		self.api.available_rooms.assert_not_called()

	def test_sellable_count_cannot_bypass_the_quota_cap(self):
		self.assertEqual(self.module.sellable_count("PILOT", "STD", START, END), 2)

	def test_capacity_by_night_uses_each_nights_remaining_without_subtracting_again(self):
		self.global_nights = {START: 2, MIDDLE: 1}
		self.assertEqual(self.module.capacity_by_night("PILOT", "STD", START, END), [2, 1])

	def test_direct_available_rooms_via_siu_is_capped(self):
		rooms = self.module.available_rooms_via_siu("PILOT", "STD", START, END)
		self.assertEqual([r.name for r in rooms], ["R1", "R2"])

	def test_all_types_share_one_global_budget(self):
		self.units = [unit("S1"), unit("S2"), unit("D1", "DLX"), unit("D2", "DLX")]
		self.global_limit = 1
		rows = self.rows()
		self.assertEqual(sum(row["sellable"] for row in rows), 1)
		self.assertEqual([sum(row["sellable_per_night"][i] for row in rows) for i in range(2)], [1, 1])

	def test_type_cap_is_applied_inside_the_shared_global_cap(self):
		self.units = [unit("S1"), unit("S2"), unit("D1", "DLX"), unit("D2", "DLX")]
		self.global_limit = 3
		self.type_limits["STD"] = 1
		rows = self.rows()
		self.assertEqual(sum(row["sellable"] for row in rows if row["room_type"] == "STD"), 1)
		self.assertEqual(sum(row["sellable"] for row in rows), 3)

	def test_whole_stay_physical_choices_can_be_stricter_than_nightly_choices(self):
		self.span_choices[("STD", START, END)] = set()
		rows = self.rows(include_reasons=True)
		self.assertEqual(sum(row["sellable"] for row in rows), 0)
		self.assertTrue(any(r["blocked"] for r in rows))

	def test_full_stay_choice_is_prioritized_over_alternating_nightly_choices(self):
		self.global_limit = 1
		self.span_choices[("STD", START, END)] = {"R3"}
		rows = self.rows()
		self.assertEqual([row["siu"] for row in rows if row["sellable"]], ["R3"])
		self.assertEqual(rows[2]["sellable_per_night"], [1, 1])

	def test_core_can_admit_refusal_hides_whole_stay_offer(self):
		self.span_limits[("STD", START, END)] = 0
		self.assertEqual(self.module.sellable_count("PILOT", "STD", START, END), 0)

	def test_sold_out_night_makes_whole_stay_unavailable(self):
		self.global_nights[MIDDLE] = 0
		self.assertEqual(self.module.sellable_count("PILOT", "STD", START, END), 0)

	def test_physical_room_duplicate_links_are_never_double_counted(self):
		self.units = [unit("U1", room="SAME"), unit("U2", room="SAME")]
		self.assertEqual(self.module.sellable_count("PILOT", "STD", START, END), 1)
		self.assertEqual(self.module.capacity_by_night("PILOT", "STD", START, END), [1, 1])

	def test_unsupported_nonindividual_units_never_offer_capacity(self):
		self.units = [unit("WHOLE", kind="whole_property"), unit("COMPOSITE", kind="composite")]
		self.assertEqual(sum(row["sellable"] for row in self.rows()), 0)

	def test_individual_without_exactly_one_physical_room_is_closed(self):
		self.units[0].rooms = []
		self.units[1].rooms.append(D(name="EXTRA"))
		self.assertEqual(self.module.sellable_count("PILOT", "STD", START, END), 1)

	def test_missing_or_closed_pilot_residual_never_falls_back_to_physical_capacity(self):
		self.global_limit = None
		self.assertEqual(self.module.sellable_count("PILOT", "STD", START, END), 0)

	def test_filtering_to_one_siu_still_obeys_a_zero_global_limit(self):
		self.global_limit = 0
		self.assertEqual(self.rows(siu="R2")[0]["sellable"], 0)

	def test_day_use_has_one_quota_night(self):
		rows = self.module.availability("PILOT", check_in_date=START, check_out_date=START)
		self.assertEqual(len(rows[0]["sellable_per_night"]), 1)
		self.assertEqual(sum(row["sellable"] for row in rows), 2)

	def test_quota_reads_reject_unbounded_date_ranges_before_loading_inventory(self):
		with self.assertRaises(ValueError):
			self.module.availability("PILOT", check_in_date=START, check_out_date="2035-01-01")
		self.loader.assert_not_called()

	def test_quota_off_preserves_the_legacy_siu_path(self):
		self.quota.enabled.return_value = False
		for legacy in self.legacy:
			legacy.side_effect = None
			legacy.return_value = []
		self.legacy[1].return_value = {}
		self.legacy[2].return_value = {}
		self.legacy[3].return_value = {}
		with patch.object(self.module, "_unit_availability", return_value={"legacy": True}):
			self.assertEqual(self.rows(), [{"legacy": True}] * 3)
		self.quota.remaining.assert_not_called()
		self.api._nightly_quota_read_limit.assert_not_called()


if __name__ == "__main__":
	unittest.main()
