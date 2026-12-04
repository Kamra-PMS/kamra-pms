"""Bounded synthetic tests of the real API and publication functions.

ON branches below are prepared algorithm evidence only: their synthetic
policy seam does not open the production gate. Withheld advance/housekeeping
locking changes are tested against the retained baseline contract.
The large desk API depends on the full Frappe app. Load only the actual
function ASTs here and replace framework/storage boundaries; no copied
implementation, provider HTTP, payment gateway or SMTP is executed.
Run: python -B kamra/tests/test_nightly_quota_surfaces.py
"""

import ast
import sys
import types
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
LIVE = ("Confirmed", "Checked In", "Held", "Pending Payment")


class D(dict):
	def __getattr__(self, name):
		return self.get(name)

	def __setattr__(self, name, value):
		self[name] = value


def getdate(value):
	return value if isinstance(value, date) else date.fromisoformat(str(value))


def add_days(value, count):
	return str(getdate(value) + timedelta(days=count))


def functions(path, names, namespace):
	source = ast.parse((ROOT / path).read_text())
	nodes = [node for node in source.body if isinstance(node, ast.FunctionDef) and node.name in names]
	assert {node.name for node in nodes} == set(names)
	for node in nodes:
		node.decorator_list = []
	exec(compile(ast.Module(body=nodes, type_ignores=[]), str(ROOT / path), "exec"), namespace)
	return types.SimpleNamespace(**{name: namespace[name] for name in names})


class SurfaceTests(unittest.TestCase):
	def setUp(self):
		self.frappe = types.ModuleType("frappe")
		self.frappe.db = Mock()
		self.frappe.get_all = Mock(return_value=[])
		self.frappe.get_doc = Mock()
		self.frappe._dict = D
		self.frappe.flags = D()
		self.frappe.log_error = Mock()
		self.frappe.has_permission = Mock(return_value=True)
		def throw(message, *args):
			raise ValueError(message)
		self.frappe.throw = throw
		self.quota = types.ModuleType("kamra.nightly_quota")
		self.quota.enabled = Mock(return_value=True)
		self.quota.can_admit = Mock(return_value=True)
		self.quota.remaining = Mock(return_value=2)
		self.quota.eligible_rooms = Mock(return_value={"R1", "R2", "R3"})
		def publication(property):
			if self.quota.enabled(property):
				raise ValueError("quota_publication_not_verified")
		self.quota.assert_publication_allowed = Mock(side_effect=publication)
		self.siu = types.ModuleType("kamra.siu.availability")
		self.siu.has_active_sius = Mock(return_value=True)
		self.siu.available_rooms_via_siu = Mock(return_value=[D(name="SIU-LEGACY")])
		self.siu.capacity_by_night = Mock(return_value=[99, 99])
		self.reservation = types.ModuleType("kamra.kamra.doctype.reservation.reservation")
		self.reservation.villa_lockout_conflict = Mock(return_value=False)
		self.reservation.villa_locked_nights = Mock(return_value=set())
		self.reservation.lock_property_for_inventory = Mock()
		self.reservation.uses_member_rooms = Mock(return_value=False)
		self.reservation.entire_place_rooms = Mock(return_value=[])
		self.state = types.SimpleNamespace(LIVE_STATUSES=LIVE)
		self.blocks = types.SimpleNamespace(block_hold_by_night=Mock(return_value={}))
		self.pricing = types.SimpleNamespace(occupancy_rate=lambda *a: 123, season_adjust=lambda *a: 123)
		self.modules = {"frappe": self.frappe, "frappe.utils": types.SimpleNamespace(getdate=getdate),
			"kamra.nightly_quota": self.quota,
			"kamra.monthly_quota": types.SimpleNamespace(max_monthly_hold=Mock(return_value=0)),
			"kamra.siu.availability": self.siu,
			"kamra.kamra.doctype.reservation.reservation": self.reservation,
			"kamra.reservation_state": self.state, "kamra.group_blocks": self.blocks,
			"kamra.pricing": self.pricing}
		self.module_patch = patch.dict(sys.modules, self.modules)
		self.module_patch.start()
		self.addCleanup(self.module_patch.stop)
		self.ns = {"frappe": self.frappe, "_": lambda value: value, "getdate": getdate,
			"add_days": add_days, "nowdate": lambda: "2031-01-01", "_DEPOSIT_STATUSES": ("Confirmed", "Held", "Pending Payment"),
			"_ATTENDANT_STATUSES": {"Clean", "Dirty"}, "_is_room_supervisor": Mock(return_value=True),
			"_offline_conflict": Mock(), "_block_hold": Mock(return_value=1), "in_house_rooms": Mock(return_value=set())}
		self.api = functions("api.py", ["_nightly_quota_read_limit", "_nightly_quota_filter_rooms",
			"_nightly_quota_global_count", "_existing_reservation_rooms", "_available_rooms_raw", "available_rooms",
			"availability_calendar", "_deposit_reservation", "record_advance", "_record_advance", "checkin_context", "_assign_free_room",
			"set_housekeeping_status"], self.ns)
		self.rooms = [D(name=f"R{i}", room_number=str(i), housekeeping_status="Ready") for i in (1, 2, 3)]
		self.frappe.db.sql.return_value = self.rooms

	def test_whole_stay_uses_smallest_residual_without_double_subtraction(self):
		self.quota.remaining.side_effect = [3, 1, 2]
		rooms = self.api.available_rooms("PILOT", "TWIN", "2031-02-01", "2031-02-04")
		self.assertEqual([r.name for r in rooms], ["R1"])
		self.assertEqual([call.args[2] for call in self.quota.remaining.call_args_list],
			["2031-02-01", "2031-02-02", "2031-02-03"])
		self.ns["_block_hold"].assert_not_called()
		self.assertEqual(self.frappe.db.sql.call_args.args[1]["live_statuses"], LIVE)
		self.siu.available_rooms_via_siu.assert_not_called()

	def test_raw_public_fallback_is_quota_capped_and_checks_unassigned_eligibility(self):
		self.quota.remaining.return_value = 1
		self.quota.eligible_rooms.return_value = {"R3"}
		rows = self.api._available_rooms_raw("PILOT", "TWIN", "2031-02-01", "2031-02-03")
		self.assertEqual([r.name for r in rows], ["R3"])
		self.quota.can_admit.assert_called_once_with("PILOT", "TWIN", "2031-02-01", "2031-02-03")

	def test_accessibility_filter_happens_before_quota_clamp(self):
		self.quota.remaining.return_value = 1
		self.frappe.get_all.return_value = ["R3"]
		rows = self.api.available_rooms("PILOT", "TWIN", "2031-02-01", "2031-02-02", accessible=1)
		self.assertEqual([r.name for r in rows], ["R3"])
		self.assertEqual(self.quota.can_admit.call_count, 1)

	def test_ready_now_filter_happens_before_quota_clamp(self):
		self.quota.remaining.return_value = 1
		self.ns["in_house_rooms"].return_value = {"R1"}
		rows = self.api.available_rooms("PILOT", "TWIN", "2031-01-01", "2031-01-02", ready_now=1)
		self.assertEqual([r.name for r in rows], ["R2"])

	def test_unproven_assignment_or_unsafe_policy_does_not_fall_back_to_siu(self):
		self.quota.can_admit.return_value = False
		rows = self.api.available_rooms("PILOT", "TWIN", "2031-02-01", "2031-02-03")
		self.assertEqual(rows, [])
		self.siu.available_rooms_via_siu.assert_not_called()

	def test_policy_becoming_unavailable_during_read_closes_result(self):
		self.quota.remaining.side_effect = [2, None]
		self.assertEqual(self.api.available_rooms("PILOT", "TWIN", "2031-02-01", "2031-02-03"), [])

	def test_last_night_730_is_checked_and_731_is_explicitly_refused(self):
		end = add_days("2031-02-01", 730)
		self.quota.remaining.side_effect = lambda p, rt, day: 0 if day == add_days(end, -1) else 2
		self.assertEqual(self.api._nightly_quota_read_limit("PILOT", "TWIN", "2031-02-01", end), 0)
		self.assertEqual(self.quota.remaining.call_count, 730)
		with self.assertRaisesRegex(ValueError, "730"):
			self.api._nightly_quota_read_limit("PILOT", "TWIN", "2031-02-01", add_days(end, 1))

	def test_policy_off_preserves_siu_and_all_live_inventory_statuses(self):
		self.quota.enabled.return_value = False
		self.ns["_block_hold"].return_value = 0
		rows = self.api.available_rooms("LEGACY", "TWIN", "2031-02-01", "2031-02-02")
		self.assertEqual([r.name for r in rows], ["SIU-LEGACY"])
		self.api._available_rooms_raw("LEGACY", "TWIN", "2031-02-01", "2031-02-02")
		self.assertEqual(self.frappe.db.sql.call_args.args[1]["live_statuses"], LIVE)
		self.quota.remaining.assert_not_called()
		self.quota.can_admit.assert_not_called()

	def test_policy_off_day_use_keeps_arrival_night_room_blocks(self):
		self.quota.enabled.return_value = False
		self.api._available_rooms_raw("LEGACY", "TWIN", "2031-02-01", "2031-02-01")
		query, values = self.frappe.db.sql.call_args.args
		block_clause = query[query.index("FROM `tabRoom Block`"):]
		self.assertIn("k.from_date < GREATEST(%(check_out)s", block_clause)
		self.assertIn("DATE_ADD(%(check_in)s, INTERVAL 1 DAY)", block_clause)
		self.assertEqual(values["live_statuses"], LIVE)

	def test_calendar_uses_same_residual_instead_of_legacy_siu_or_hold_subtraction(self):
		self.frappe.get_all.return_value = [D(name="TWIN", room_type_name="Twin", base_price=123)]
		self.frappe.get_doc.return_value = D(name="TWIN")
		self.frappe.db.count.return_value = 180
		self.quota.remaining.side_effect = [3, 0]
		result = self.api.availability_calendar("PILOT", "2031-02-01", 2)
		self.assertEqual(result["room_types"][0]["total_rooms"], 180)
		self.assertEqual([c["available"] for c in result["room_types"][0]["cells"]], [3, 0])
		self.siu.capacity_by_night.assert_not_called()
		self.blocks.block_hold_by_night.assert_not_called()

	def test_two_type_alternatives_share_one_global_remaining_unit(self):
		self.frappe.get_all.return_value = [D(name=name, room_type_name=name, base_price=123) for name in ("TWIN", "DOUBLE")]
		self.frappe.get_doc.return_value = D()
		self.frappe.db.count.return_value = 90
		self.quota.remaining.return_value = 1
		calendar = self.api.availability_calendar("PILOT", "2031-02-01", 1)
		alternatives = sum(row["cells"][0]["available"] for row in calendar["room_types"])
		self.assertEqual(alternatives, 2)
		self.assertEqual(self.api._nightly_quota_global_count("PILOT", "2031-02-01", alternatives), 1)
		self.quota.remaining.assert_called_with("PILOT", None, "2031-02-01")
		self.quota.enabled.return_value = False
		self.quota.remaining.reset_mock()
		self.assertEqual(self.api._nightly_quota_global_count("LEGACY", "2031-02-01", 2), 2)
		self.quota.remaining.assert_not_called()

	def existing_stay(self, **updates):
		res = D(name="RES", property="PILOT", room_type="TWIN", status="Confirmed", room=None,
			check_in_date="2031-01-01", check_out_date="2031-01-03", guest=None, adults=2, children=0)
		res.update(updates)
		res.save = Mock()
		self.frappe.get_doc.return_value = res
		self.frappe.get_all.return_value = [self.rooms[1]]
		self.quota.eligible_rooms.return_value = {"R2"}
		self.quota.remaining.return_value = 0
		self.quota.can_admit.return_value = False
		return res

	def test_checkin_picker_at_cap_uses_existing_stay_exclusion_without_new_budget(self):
		self.existing_stay()
		crs = types.SimpleNamespace(assert_property_access=Mock())
		allocation = types.SimpleNamespace(suggest_allocation=Mock(return_value={"proposals": []}))
		with patch.dict(sys.modules, {"kamra.crs": crs, "kamra.allocation": allocation}):
			result = self.api.checkin_context("RES")
		self.assertEqual([r["name"] for r in result["rooms"]], ["R2"])
		self.quota.eligible_rooms.assert_called_once_with("PILOT", "TWIN", "2031-01-01", "2031-01-03", exclude="RES")
		self.quota.remaining.assert_not_called()
		self.quota.can_admit.assert_not_called()
		crs.assert_property_access.assert_called_with("PILOT")

	def test_existing_room_assignment_at_cap_still_saves_through_document_guard(self):
		res = self.existing_stay()
		with patch.dict(sys.modules, {"kamra.crs": types.SimpleNamespace(assert_property_access=Mock())}):
			self.assertEqual(self.api._assign_free_room("RES"), "R2")
		res.save.assert_called_once_with()
		self.quota.can_admit.assert_not_called()
		self.frappe.db.set_value.assert_not_called()

	def test_non_live_stay_cannot_obtain_existing_inventory_exemption(self):
		self.existing_stay(status="Requested")
		with patch.dict(sys.modules, {"kamra.crs": types.SimpleNamespace(assert_property_access=Mock())}):
			self.assertEqual(self.api._existing_reservation_rooms("RES"), [])
		self.quota.eligible_rooms.assert_not_called()

	def test_closed_stage_housekeeping_retains_baseline_without_new_locks(self):
		self.quota.enabled.return_value = False
		for old, new in [("Ready", "Out of Order"), ("Out of Order", "Ready")]:
			with self.subTest(old=old, new=new):
				self.frappe.db.get_value.reset_mock()
				self.frappe.db.get_value.return_value = D(property="PILOT", housekeeping_status=old)
				with patch.dict(sys.modules, {"kamra.crs": types.SimpleNamespace(assert_property_access=Mock()),
					"kamra.savings": types.SimpleNamespace(log_action=Mock()),
					"kamra.notifications": types.SimpleNamespace(room_out_of_order=Mock())}):
					self.assertTrue(self.api.set_housekeeping_status("R1", new)["ok"])
				self.frappe.db.get_value.assert_called_once_with("Room", "R1", ["property", "housekeeping_status"], as_dict=True)
		self.reservation.lock_property_for_inventory.assert_not_called()

	def test_closed_stage_routine_housekeeping_uses_existing_status_contract(self):
		self.frappe.db.get_value.return_value = D(property="PILOT", housekeeping_status="Clean")
		with patch.dict(sys.modules, {"kamra.crs": types.SimpleNamespace(assert_property_access=Mock()),
			"kamra.savings": types.SimpleNamespace(log_action=Mock())}):
			self.assertTrue(self.api.set_housekeeping_status("R1", "Dirty", expected="Clean")["ok"])
		self.frappe.db.set_value.assert_called_once_with("Room", "R1", "housekeeping_status", "Dirty")
		self.ns["_offline_conflict"].assert_called_with("Room R1", "Clean", "Clean", "Dirty")
		self.reservation.lock_property_for_inventory.assert_not_called()

	def test_all_publication_boundaries_fail_before_provider_or_queue(self):
		conn = D(name="CONN", property="PILOT", provider="Beds24", active=1, beds24_inventory_verified=0)
		self.frappe.get_doc.return_value = conn
		provider = Mock()
		ns = {"frappe": self.frappe, "_": lambda value: value, "provider_for": provider,
			"KINDS": ("availability", "restrictions"), "_supports_outbox": Mock(), "_claim": Mock()}
		manager = functions("channel_manager.py", ["ari_snapshot", "push_ari"], ns)
		ari = functions("channel_ari.py", ["availability_cells", "restriction_cells", "flush_outbox", "_flush", "queue_full_sync"], ns)
		for fn, args in [(manager.ari_snapshot, ("PILOT", "CONN")), (manager.push_ari, ("CONN",)),
			(ari.availability_cells, (conn, "2031-02-01", "2031-02-02")),
			(ari.restriction_cells, (conn, "2031-02-01", "2031-02-02")),
			(ari.flush_outbox, ("CONN",)), (ari._flush, (conn, [], 0, {})), (ari.queue_full_sync, (conn,))]:
			with self.subTest(function=fn.__name__), self.assertRaisesRegex(ValueError, "quota_publication_not_verified"):
				fn(*args)
		provider.assert_not_called()
		ns["_supports_outbox"].assert_not_called()
		ns["_claim"].assert_not_called()
		self.frappe.db.set_value.assert_not_called()

	def test_closed_stage_advance_retains_baseline_reservation_lock(self):
		res = D(name="RES", property="PILOT", status="Held")
		self.frappe.get_doc.return_value = res
		self.ns["_paid_with_key"] = Mock(return_value="FOLIO")
		self.ns["_deposit_state"] = lambda doc: {"status": doc.status}
		with patch.dict(sys.modules, {"kamra.crs": types.SimpleNamespace(assert_property_access=Mock())}):
			result = self.api.record_advance("RES", 100, idempotency_key="same-press")
		self.assertEqual(result["idempotent_replay"], 1)
		self.frappe.db.get_value.assert_called_once_with("Reservation", "RES", "name", for_update=True)
		self.frappe.get_doc.assert_called_once_with("Reservation", "RES")
		self.ns["_paid_with_key"].assert_called_once_with("same-press", reservation="RES")
		self.reservation.lock_property_for_inventory.assert_not_called()
		self.frappe.db.set_value.assert_not_called()

	def test_closed_stage_advance_still_scopes_idempotent_replay(self):
		self.frappe.get_doc.return_value = D(name="RES", property="PILOT", status="Held")
		self.ns["_paid_with_key"] = Mock(return_value="FOLIO")
		self.ns["_deposit_state"] = lambda doc: {}
		access = Mock()
		with patch.dict(sys.modules, {"kamra.crs": types.SimpleNamespace(assert_property_access=access)}):
			self.assertEqual(self.api.record_advance("RES", 100, idempotency_key="same-press")["folio"], "FOLIO")
		access.assert_called_once_with("PILOT")
		self.ns["_paid_with_key"].assert_called_once_with("same-press", reservation="RES")
		self.frappe.db.set_value.assert_not_called()

	def test_advance_uses_locked_fresh_status_not_stale_followup_read(self):
		self.frappe.db.get_value.return_value = "PILOT"
		self.frappe.get_doc.return_value = D(name="RES", property="PILOT", status="Cancelled")
		with patch.dict(sys.modules, {"kamra.crs": types.SimpleNamespace(assert_property_access=Mock())}):
			with self.assertRaisesRegex(ValueError, "Cancelled"):
				self.api.record_advance("RES", 100)
		self.assertEqual(self.frappe.get_doc.call_count, 1)
		self.frappe.db.set_value.assert_not_called()


if __name__ == "__main__":
	unittest.main()
