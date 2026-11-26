"""Pure nightly admission tests; runnable without importing Frappe.

Run directly with ``python -B kamra/tests/test_nightly_quota_math.py``.
The conservative allocation certificate can refuse feasible layouts; its
failure must remain ``assignment_not_proven``, not a claim of sold-out rooms.
"""

import importlib.util
from datetime import date, timedelta
from pathlib import Path
import unittest


_SPEC = importlib.util.spec_from_file_location(
	"nightly_quota_math_under_test", Path(__file__).resolve().parents[1] / "quota_math.py")
quota = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(quota)

START = date(2027, 1, 1)


def stay(name="new", start=0, end=1, room_type="STD", status="Confirmed", **extra):
	return {"name": name, "status": status, "room_type": room_type,
	        "check_in_date": START + timedelta(days=start),
	        "check_out_date": START + timedelta(days=end), **extra}


def rooms(count=2, room_type="STD", **extra):
	return [{"name": f"{room_type}-{i}", "room_type": room_type,
	         "housekeeping_status": "Clean", **extra} for i in range(count)]


def policy(global_limit=60, **types):
	return {"global_limit": global_limit, "types": types or {"STD": 60}, "overrides": []}


def block(room, start=0, end=1, status="Active"):
	return {"room": room, "from_date": START + timedelta(days=start),
	        "to_date": START + timedelta(days=end), "block_status": status}


class NightlyQuotaMathTestCase(unittest.TestCase):
	def assert_code(self, expected, function, *args, **kwargs):
		with self.assertRaises(quota.QuotaError) as caught:
			function(*args, **kwargs)
		self.assertEqual(caught.exception.code, expected)

	def test_half_open_adjacency_and_day_use(self):
		self.assertFalse(quota.overlaps(quota.span(stay(end=1)),
		                               quota.span(stay(start=1, end=2))))
		self.assertEqual(quota.nights(stay(start=2, end=2)), [START + timedelta(days=2)])
		self.assertEqual(quota.business_counts([stay(end=1)], "STD", START + timedelta(days=1)),
		                 (0, 0))

	def test_date_window_checks_all_730_nights_without_truncation(self):
		for duration in (367, 730):
			with self.subTest(duration=duration):
				candidate = stay(end=duration)
				self.assertEqual(len(quota.nights(candidate)), duration)
				rows = [stay("tail", start=duration - 1, end=duration)]
				self.assert_code("global_quota_exhausted", quota.check_business,
				                 policy(global_limit=1), candidate, rows)
				quota.check_business(policy(global_limit=1), candidate, [])

	def test_reversed_invalid_and_731_night_dates_fail_explicitly(self):
		for candidate, code in ((stay(start=2, end=1), "invalid_dates"),
		                        (stay(check_in_date="bad"), "invalid_dates"),
		                        (stay(end=731), "window_bound_exceeded")):
			with self.subTest(code=code, candidate=candidate):
				self.assert_code(code, quota.span, candidate)

	def test_global_limit_is_shared_across_types_and_sources(self):
		rows = [stay(f"old-{i}", room_type="OTHER", source=("Website", "AI Agent", "Manual", "OTA")[i % 4])
		        for i in range(59)]
		quota.check_business(policy(STD=60, OTHER=60), stay(), rows)
		rows.append(stay("sixtieth", room_type="OTHER"))
		self.assert_code("global_quota_exhausted", quota.check_business,
		                 policy(STD=60, OTHER=60), stay(), rows)
		self.assertEqual(quota.business_counts(rows, "STD", START), (60, 0))

	def test_type_quota_is_separate_and_no_other_type_capacity_is_borrowed(self):
		p = policy(STD=2, DELUXE=58)
		quota.check_business(p, stay(), [stay("one")])
		self.assert_code("type_quota_exhausted", quota.check_business,
		                 p, stay(), [stay("one"), stay("two")])
		self.assertEqual(quota.remaining_business(p, "STD", START, [stay("one")]), 1)

	def test_missing_and_explicit_zero_type_are_closed(self):
		for p in ({"global_limit": 60, "types": {}}, policy(STD=0)):
			with self.subTest(policy=p):
				self.assertEqual(quota.cap(p, "STD", START), (60, 0))
				self.assertEqual(quota.remaining_business(p, "STD", START, []), 0)
				self.assert_code("type_quota_exhausted", quota.check_business, p, stay(), [])

	def test_all_four_live_statuses_consume_capacity_even_expired_holds(self):
		for status in ("Confirmed", "Checked In", "Held", "Pending Payment"):
			with self.subTest(status=status):
				row = stay("old", status=status, hold_expires_on="2000-01-01 00:00:00")
				self.assertEqual(quota.business_counts([row], "STD", START), (1, 1))
				self.assert_code("global_quota_exhausted", quota.check_business,
				                 policy(global_limit=1), stay(), [row])

	def test_non_inventory_statuses_do_not_consume_or_require_admission(self):
		for status in ("Requested", "Inquiry", "Quoted", "Waitlist", "Cancelled", "No Show", "Checked Out"):
			with self.subTest(status=status):
				row = stay("old", status=status, room="STD-0")
				self.assertEqual(quota.business_counts([row], "STD", START), (0, 0))
				self.assertEqual(quota.eligible(stay(), rooms(1), [row], []), {"STD-0"})
				quota.check_business(policy(global_limit=0, STD=0), row, [])
				quota.check_physical(row, [], [], [])

	def test_resident_only_is_exempt_from_business_and_unknown_purpose_fails(self):
		resident = stay("resident", room="STD-0", inventory_purpose="Resident")
		self.assertEqual(quota.business_counts([resident], "STD", START), (0, 0))
		quota.check_business(policy(global_limit=0, STD=0), resident, [])
		self.assertEqual(quota.business_counts([stay("default")], "STD", START), (1, 1))
		self.assert_code("unknown_inventory_purpose", quota.business_counts,
		                 [stay("unknown", inventory_purpose="Monthly")], "STD", START)

	def test_remaining_is_clamped_and_uses_the_tighter_dimension(self):
		self.assertEqual(quota.remaining_business(policy(global_limit=2, STD=5), "STD", START,
		                                         [stay("other", room_type="OTHER")]), 1)
		self.assertEqual(quota.remaining_business(policy(global_limit=1), "STD", START,
		                                         [stay("one"), stay("two")]), 0)

	def test_dated_global_and_type_overrides_are_half_open(self):
		p = policy(STD=4)
		p["overrides"] = [
			{"scope": "Global", "from_date": START + timedelta(days=1),
			 "to_date": START + timedelta(days=3), "nightly_limit": 0},
			{"scope": "Type", "room_type": "STD", "from_date": START + timedelta(days=2),
			 "to_date": START + timedelta(days=4), "nightly_limit": 1},
		]
		self.assertEqual([quota.cap(p, "STD", START + timedelta(days=i)) for i in range(5)],
		                 [(60, 4), (0, 4), (0, 1), (60, 1), (60, 4)])
		self.assertEqual(quota.cap(p, "OTHER", START + timedelta(days=3)), (60, 0))

	def test_existing_same_dates_edit_and_shortening_survive_zero_caps(self):
		old = stay("old", end=3)
		p = policy(global_limit=0, STD=0)
		for updated in (dict(old), stay("old", end=2), stay("old", start=1, end=3)):
			with self.subTest(updated=updated):
				quota.check_business(p, updated, [old], previous=old)

	def test_zero_caps_refuse_extension_reactivation_and_resident_conversion(self):
		p = policy(global_limit=0, STD=0)
		for old, updated in ((stay("old"), stay("old", end=2)),
		                     (stay("old", status="Requested"), stay("old")),
		                     (stay("old", room="STD-0", inventory_purpose="Resident"), stay("old"))):
			with self.subTest(old=old):
				self.assert_code("global_quota_exhausted", quota.check_business,
				                 p, updated, [old], previous=old)

	def test_room_type_change_checks_new_type_but_preserves_existing_global_usage(self):
		old, updated = stay("old"), stay("old", room_type="DELUXE")
		quota.check_business(policy(global_limit=0, STD=0, DELUXE=1), updated, [old], previous=old)
		self.assert_code("type_quota_exhausted", quota.check_business,
		                 policy(global_limit=0, STD=0, DELUXE=0), updated, [old], previous=old)

	def test_update_excludes_its_own_record_without_double_counting(self):
		old = stay("old")
		quota.check_business(policy(global_limit=1, STD=1), old, [old])
		self.assertEqual(quota.business_counts([old], "STD", START, exclude="old"), (0, 0))

	def test_eligible_is_whole_stay_and_deduplicates_ooo_and_blocks(self):
		pool = rooms(3)
		pool[0]["housekeeping_status"] = "Out of Order"
		self.assertEqual(quota.eligible(stay(end=2), pool, [],
		                                [block("STD-0", end=2), block("STD-1", start=1, end=2)]),
		                 {"STD-2"})
		self.assertEqual(quota.eligible(stay(start=2, end=3), rooms(2), [],
		                                [block("STD-0", end=2), block("STD-1", start=2, end=3, status="Released")]),
		                 {"STD-0", "STD-1"})

	def test_fragmented_rooms_refuse_even_with_one_free_room_each_night(self):
		self.assert_code("assignment_not_proven", quota.check_physical,
		                 stay(end=2), rooms(2), [],
		                 [block("STD-0", end=1), block("STD-1", start=1, end=2)])

	def test_resident_uses_physical_room_without_using_business_quota(self):
		resident = stay("resident", end=2, room="STD-0", inventory_purpose="Resident")
		self.assertEqual(quota.eligible(stay(end=2), rooms(2), [resident], []), {"STD-1"})
		quota.check_physical(stay(end=2), rooms(2), [resident], [])
		self.assert_code("physical_room_unavailable", quota.check_physical,
		                 stay(room="STD-0"), rooms(2), [resident], [])
		quota.check_physical(stay(start=2, end=3, room="STD-0"), rooms(2), [resident], [])

	def test_resident_requires_an_assigned_room(self):
		for candidate, existing in ((stay(inventory_purpose="Resident"), []),
		                            (stay(), [stay("resident", inventory_purpose="Resident")])):
			with self.subTest(candidate=candidate):
				self.assert_code("resident_requires_room", quota.check_physical,
				                 candidate, rooms(2), existing, [])

	def test_180_rooms_121_residents_and_59_nightly_stays_exhaust_physical_capacity(self):
		residents = [stay(f"resident-{i}", room=f"STD-{i}", inventory_purpose="Resident") for i in range(121)]
		nightly = [stay(f"nightly-{i}", room=f"STD-{i + 121}") for i in range(59)]
		quota.check_business(policy(), stay(), residents + nightly)
		self.assert_code("assignment_not_proven", quota.check_physical,
		                 stay(), rooms(180), residents + nightly, [])

	def test_degree_certificate_accepts_two_overlaps_and_adjacent_room_reuse(self):
		quota.check_physical(stay(end=2), rooms(2), [stay("old", end=2)], [])
		quota.check_physical(stay(start=1, end=2), rooms(1), [stay("old", end=1)], [])
		self.assert_code("assignment_not_proven", quota.check_physical,
		                 stay(end=2), rooms(2), [stay("one", end=2), stay("two", end=2)], [])

	def test_degree_certificate_conservatively_refuses_a_feasible_chain(self):
		# Feasible: A and C use STD-0; B uses STD-1. B's degree is 2,
		# so this sufficient certificate still requires 3 eligible rooms.
		self.assert_code("assignment_not_proven", quota.check_physical,
		                 stay("A", end=2), rooms(2),
		                 [stay("B", start=1, end=3), stay("C", start=2, end=4)], [])

	def test_unrelated_type_does_not_join_the_overlap_component(self):
		quota.check_physical(stay(), rooms(1), [stay("other", room_type="OTHER")], [])

	def test_late_assignment_rechecks_affected_flexible_stays(self):
		# Flexible stay can use STD-0 only. Assigning new to STD-0 would
		# strand it even though the assigned candidate itself is free.
		old = stay("flexible", end=2)
		self.assert_code("assignment_not_proven", quota.check_physical,
		                 stay(room="STD-0"), rooms(2), [old], [block("STD-1", start=1, end=2)])

	def test_assigned_candidate_refuses_wrong_type_ooo_block_and_live_overlap(self):
		for pool, rows, blocks in ((rooms(1, room_type="OTHER"), [], []),
		                           (rooms(1, housekeeping_status="Out of Order"), [], []),
		                           (rooms(1), [], [block("STD-0")]),
		                           (rooms(1), [stay("held", status="Held", room="STD-0")], [])):
			with self.subTest(pool=pool, rows=rows, blocks=blocks):
				self.assert_code("physical_room_unavailable", quota.check_physical,
				                 stay(room="STD-0"), pool, rows, blocks)

	def test_physical_checks_tail_night_367_and_730(self):
		for duration in (367, 730):
			with self.subTest(duration=duration):
				quota.check_physical(stay(end=duration), rooms(1), [], [])
				self.assert_code("assignment_not_proven", quota.check_physical,
				                 stay(end=duration), rooms(1), [],
				                 [block("STD-0", start=duration - 1, end=duration)])
		self.assert_code("window_bound_exceeded", quota.check_physical, stay(end=731), rooms(1), [], [])

	def test_transitive_component_is_not_clipped_to_candidate_window(self):
		# C overlaps B but never candidate A. A and B have all three
		# rooms; C has only one eligible room because of later blocks.
		# Checking the direct A+B component alone would incorrectly pass.
		self.assert_code("assignment_not_proven", quota.check_physical,
		                 stay("A", end=2), rooms(3),
		                 [stay("B", start=1, end=3), stay("C", start=2, end=4)],
		                 [block("STD-0", start=3, end=4), block("STD-1", start=3, end=4)])

	def test_transitive_span_exceeding_730_is_refused_not_truncated(self):
		self.assert_code("window_bound_exceeded", quota.check_physical,
		                 stay("A", end=400), rooms(3), [stay("B", start=399, end=800)], [])

	def test_snapshot_and_component_bounds_fail_closed(self):
		self.assert_code("snapshot_bound_exceeded", quota.check_physical,
		                 stay(), rooms(quota.MAX_ROOMS + 1), [], [])
		self.assert_code("snapshot_bound_exceeded", quota.check_physical,
		                 stay(), rooms(1), [stay(f"old-{i}", status="Cancelled")
		                                   for i in range(quota.MAX_RESERVATIONS + 1)], [])
		self.assert_code("component_bound_exceeded", quota.check_physical,
		                 stay(), rooms(quota.MAX_COMPONENT + 1),
		                 [stay(f"old-{i}") for i in range(quota.MAX_COMPONENT)], [])


if __name__ == "__main__":
	unittest.main()
