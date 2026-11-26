"""Standalone lifecycle race regressions with fake Frappe boundaries only.

Run ``python -B kamra/tests/test_nightly_quota_lifecycle.py``. These tests
exercise the real expiry/allocation functions, not a live database or provider.
"""

import importlib.util
import json
import sys
import types
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2031, 3, 12, 12)


class D(dict):
	def __getattr__(self, key):
		return self.get(key)

	def __setattr__(self, key, value):
		self[key] = value


def load(name, path):
	spec = importlib.util.spec_from_file_location(name, path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


state = load("nightly_lifecycle_state", ROOT / "reservation_state.py")


class HoldExpiryTest(unittest.TestCase):
	def setUp(self):
		self.events = []
		self.frappe = types.ModuleType("frappe")
		self.frappe.flags = D(kamra_status_transition=None, kamra_cancelling=False)
		self.frappe.db = Mock()
		self.frappe.db.has_column.return_value = True
		self.frappe.db.get_value.side_effect = self.lock_property
		self.frappe.get_all = Mock(return_value=[D(name="HOLD-1", property="PILOT")])
		self.doc = self.hold()
		self.frappe.get_doc = Mock(side_effect=self.lock_hold)
		self.frappe.log_error = Mock()
		utils = types.ModuleType("frappe.utils")
		utils.now_datetime = lambda: NOW
		utils.get_datetime = lambda value: value if isinstance(value, datetime) else datetime.fromisoformat(value)
		self.modules = self.enterContext(patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": utils}))

	def hold(self, **updates):
		doc = D(name="HOLD-1", property="PILOT", status="Held", advance_paid=0,
		        hold_expires_on=NOW - timedelta(minutes=1))
		doc.update(updates)
		doc.save = Mock(side_effect=lambda **kwargs: self.events.append("save"))
		return doc

	def lock_property(self, doctype, name, field, **kwargs):
		self.assertEqual((doctype, name, field, kwargs), ("Property", "PILOT", "name", {"for_update": True}))
		self.events.append("property-lock")
		return name

	def lock_hold(self, doctype, name, **kwargs):
		self.assertEqual(doctype, "Reservation")
		self.assertTrue(kwargs.get("for_update"))
		self.events.append("reservation-lock")
		return self.doc

	def test_expired_unpaid_hold_releases_only_after_both_locks(self):
		self.assertEqual(state.expire_holds(), {"expired": 1})
		self.assertEqual(self.events, ["property-lock", "reservation-lock", "save"])
		self.assertEqual(self.doc.status, "Cancelled")
		self.assertEqual(self.doc.cancellation_reason, state.HOLD_EXPIRY_REASON)
		self.assertEqual(self.doc.cancellation_note, state.HOLD_EXPIRY_NOTE)
		self.assertEqual(self.doc.cancelled_on, NOW)
		self.assertIsNone(self.doc.hold_expires_on)
		self.doc.save.assert_called_once_with(ignore_permissions=True)
		self.frappe.db.commit.assert_not_called()

	def test_pending_payment_is_released_when_still_unpaid_and_expired(self):
		self.doc.status = "Pending Payment"
		self.assertEqual(state.expire_holds(), {"expired": 1})

	def test_scan_does_not_cancel_a_booking_confirmed_before_lock(self):
		self.doc.status = "Confirmed"
		self.assertEqual(state.expire_holds(), {"expired": 0})
		self.doc.save.assert_not_called()

	def test_any_partial_advance_prevents_automatic_expiry(self):
		self.doc.advance_paid = 0.01
		self.doc.advance_due = 1000
		self.assertEqual(state.expire_holds(), {"expired": 0})
		self.doc.save.assert_not_called()

	def test_extended_window_is_rechecked_after_lock(self):
		self.doc.hold_expires_on = NOW + timedelta(minutes=10)
		self.assertEqual(state.expire_holds(), {"expired": 0})
		self.doc.save.assert_not_called()

	def test_equal_expiry_is_not_past_due(self):
		self.doc.hold_expires_on = NOW
		self.assertEqual(state.expire_holds(), {"expired": 0})
		self.doc.save.assert_not_called()

	def test_cleared_window_is_not_expired(self):
		self.doc.hold_expires_on = None
		self.assertEqual(state.expire_holds(), {"expired": 0})
		self.doc.save.assert_not_called()

	def test_moved_property_is_skipped_without_a_second_property_lock(self):
		self.doc.property = "OTHER"
		self.assertEqual(state.expire_holds(), {"expired": 0})
		self.assertEqual(self.events, ["property-lock", "reservation-lock"])
		self.doc.save.assert_not_called()

	def test_terminal_status_is_not_cancelled_again(self):
		self.doc.status = "Checked Out"
		self.assertEqual(state.expire_holds(), {"expired": 0})
		self.doc.save.assert_not_called()

	def test_transition_flags_are_restored_to_their_original_values(self):
		transition, cancelling = object(), object()
		self.frappe.flags.update(kamra_status_transition=transition, kamra_cancelling=cancelling)
		self.assertEqual(state.expire_holds(), {"expired": 1})
		self.assertIs(self.frappe.flags.kamra_status_transition, transition)
		self.assertIs(self.frappe.flags.kamra_cancelling, cancelling)

	def test_failed_save_rolls_back_and_restores_flags(self):
		self.doc.save.side_effect = ValueError("synthetic validation failure")
		self.assertEqual(state.expire_holds(), {"expired": 0})
		self.frappe.db.rollback.assert_called_once_with(save_point="kamra_expire_hold")
		self.frappe.log_error.assert_called_once()
		self.assertIsNone(self.frappe.flags.kamra_status_transition)
		self.assertIs(self.frappe.flags.kamra_cancelling, False)

	def test_missing_property_row_is_not_written(self):
		self.frappe.db.get_value.side_effect = None
		self.frappe.db.get_value.return_value = None
		self.assertEqual(state.expire_holds(), {"expired": 0})
		self.frappe.get_doc.assert_not_called()
		self.doc.save.assert_not_called()

	def test_invalid_fresh_expiry_fails_closed(self):
		self.doc.hold_expires_on = "invalid"
		self.assertEqual(state.expire_holds(), {"expired": 0})
		self.doc.save.assert_not_called()
		self.frappe.log_error.assert_called_once()

	def test_site_without_hold_column_is_unchanged(self):
		self.frappe.db.has_column.return_value = False
		self.assertEqual(state.expire_holds(), {"expired": 0})
		self.frappe.get_all.assert_not_called()
		self.frappe.get_doc.assert_not_called()


class GuardRefused(Exception):
	pass


class AllocationTest(unittest.TestCase):
	def setUp(self):
		self.events = []
		self.frappe = types.ModuleType("frappe")
		self.frappe.whitelist = lambda **kwargs: lambda fn: fn
		self.frappe.ValidationError = GuardRefused
		self.frappe.PermissionError = PermissionError
		self.frappe.parse_json = json.loads
		self.frappe.throw = lambda message: (_ for _ in ()).throw(GuardRefused(message))
		self.frappe.db = Mock()
		self.frappe.db.get_value.side_effect = self.read
		self.frappe.get_doc = Mock(side_effect=self.lock_reservation)
		self.docs = {"RES-1": self.reservation("RES-1"), "RES-2": self.reservation("RES-2")}
		self.rooms = {"ROOM-1": D(property="PILOT", room_type="STD")}
		self.occupied = None
		self.quota = types.ModuleType("kamra.nightly_quota")
		self.use_quota = True
		self.quota.enabled = Mock(side_effect=self.policy)
		self.quota.eligible_rooms = Mock(side_effect=self.eligible)
		self.api = types.ModuleType("kamra.api")
		self.api.available_rooms = Mock(return_value=[D(name="ROOM-1")])
		self.api.in_house_rooms = Mock(return_value=set())
		self.frappe.get_all = Mock()
		self.savings = types.ModuleType("kamra.savings")
		self.savings.log_action = Mock()
		authz = types.ModuleType("kamra.authz")
		authz.require_perm = lambda *args: lambda fn: fn
		occupancy = types.ModuleType("kamra.occupancy")
		occupancy.lock_property = lambda prop: self.frappe.db.get_value("Property", prop, "name", for_update=True)
		utils = types.ModuleType("frappe.utils")
		utils.nowdate = lambda: str(NOW.date())
		utils.getdate = lambda value: value if isinstance(value, date) else date.fromisoformat(value)
		kamra = types.ModuleType("kamra")
		kamra.__path__ = [str(ROOT)]
		kamra.nightly_quota = self.quota
		self.enterContext(patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": utils,
		    "kamra": kamra, "kamra.authz": authz, "kamra.nightly_quota": self.quota,
		    "kamra.api": self.api, "kamra.savings": self.savings, "kamra.occupancy": occupancy}))
		self.allocation = load("nightly_lifecycle_allocation", ROOT / "allocation.py")

	def reservation(self, name, **updates):
		doc = D(name=name, property="PILOT", room=None, status="Confirmed", room_type="STD",
		        check_in_date="2031-03-12", check_out_date="2031-03-15", group_booking=None)
		doc.update(updates)
		doc.save = Mock(side_effect=lambda **kwargs: self.events.append("save:" + name))
		return doc

	def read(self, doctype, name, fields, **kwargs):
		if doctype == "Property":
			self.assertEqual(kwargs, {"for_update": True})
			self.events.append("property-lock")
			return name
		if doctype == "Room":
			return self.rooms.get(name)
		if isinstance(name, dict):
			self.assertEqual(doctype, "Reservation")
			self.assertEqual(name["status"], "Checked In")
			self.assertEqual(kwargs, {"for_update": True})
			self.events.append("occupied-lock")
			return self.occupied
		return self.docs.get(name)

	def lock_reservation(self, doctype, name, **kwargs):
		self.assertEqual(doctype, "Reservation")
		self.assertEqual(kwargs, {"for_update": True})
		self.events.append("reservation-lock:" + name)
		return self.docs[name]

	def eligible(self, *args, **kwargs):
		self.events.append("whole-stay-eligible")
		return {"ROOM-1"}

	def policy(self, property):
		self.events.append("policy-read")
		return self.use_quota

	def apply(self, assignments=None):
		if assignments is None:
			assignments = [{"reservation": "RES-1", "room": "ROOM-1"}]
		return self.allocation.apply_allocation("PILOT", assignments)

	def test_quota_assignment_locks_fresh_stay_and_saves_through_guards(self):
		result = self.apply()
		self.assertEqual(result["executed"], [{"reservation": "RES-1", "room": "ROOM-1"}])
		self.assertEqual(self.events, ["property-lock", "policy-read", "reservation-lock:RES-1",
		    "whole-stay-eligible", "occupied-lock", "save:RES-1"])
		self.quota.eligible_rooms.assert_called_once_with("PILOT", "STD", "2031-03-12",
		    "2031-03-15", exclude="RES-1")
		self.docs["RES-1"].save.assert_called_once_with(ignore_permissions=True)
		self.frappe.db.set_value.assert_not_called()
		self.frappe.db.commit.assert_not_called()
		self.savings.log_action.assert_called_once()

	def test_quota_off_retains_current_controller_validation_and_commit(self):
		self.use_quota = False
		self.assertEqual(len(self.apply()["executed"]), 1)
		self.frappe.db.set_value.assert_not_called()
		self.docs["RES-1"].save.assert_called_once_with(ignore_permissions=True)
		self.frappe.db.commit.assert_called_once_with()
		self.frappe.get_doc.assert_called_once_with("Reservation", "RES-1", for_update=True)
		self.quota.eligible_rooms.assert_not_called()
		self.assertEqual(self.events[:2], ["property-lock", "policy-read"])

	def test_fresh_status_change_is_skipped(self):
		self.docs["RES-1"].status = "Cancelled"
		self.assertEqual(len(self.apply()["skipped"]), 1)
		self.docs["RES-1"].save.assert_not_called()

	def test_existing_room_assignment_is_never_overwritten(self):
		self.docs["RES-1"].room = "OTHER-ROOM"
		self.assertEqual(len(self.apply()["skipped"]), 1)
		self.docs["RES-1"].save.assert_not_called()

	def test_identical_assignment_is_an_idempotent_skip(self):
		self.docs["RES-1"].room = "ROOM-1"
		self.assertEqual(self.apply()["skipped"][0]["reason"], "Already in that room")
		self.docs["RES-1"].save.assert_not_called()

	def test_other_property_stay_is_rejected(self):
		self.docs["RES-1"].property = "OTHER"
		self.assertEqual(len(self.apply()["skipped"]), 1)
		self.quota.eligible_rooms.assert_not_called()

	def test_other_property_room_is_rejected(self):
		self.rooms["ROOM-1"].property = "OTHER"
		self.assertEqual(len(self.apply()["skipped"]), 1)
		self.docs["RES-1"].save.assert_not_called()

	def test_another_room_type_is_rejected(self):
		self.rooms["ROOM-1"].room_type = "OTHER-TYPE"
		self.assertEqual(len(self.apply()["skipped"]), 1)
		self.quota.eligible_rooms.assert_not_called()

	def test_room_not_eligible_for_entire_stay_is_rejected(self):
		self.quota.eligible_rooms.side_effect = None
		self.quota.eligible_rooms.return_value = set()
		self.assertEqual(len(self.apply()["skipped"]), 1)
		self.docs["RES-1"].save.assert_not_called()
		self.frappe.db.set_value.assert_not_called()

	def test_document_guard_refusal_rolls_back_assignment(self):
		self.docs["RES-1"].save.side_effect = GuardRefused("Remaining flexible stays cannot be assigned")
		self.assertEqual(self.apply()["executed"], [])
		self.frappe.db.rollback.assert_called_once_with(save_point="kamra_quota_allocate")
		self.savings.log_action.assert_not_called()
		self.frappe.db.set_value.assert_not_called()

	def test_governed_native_save_errors_propagate_without_raw_write(self):
		self.docs["RES-1"].save.side_effect = PermissionError("synthetic denied write")
		with self.assertRaises(PermissionError):
			self.apply()
		self.frappe.db.set_value.assert_not_called()
		self.frappe.db.commit.assert_not_called()

	def test_two_assignments_in_one_call_cannot_take_one_room(self):
		result = self.apply([{"reservation": "RES-1", "room": "ROOM-1"},
		    {"reservation": "RES-2", "room": "ROOM-1"}])
		self.assertEqual(len(result["executed"]), 1)
		self.assertEqual(len(result["skipped"]), 1)
		self.docs["RES-2"].save.assert_not_called()

	def test_departing_checked_in_guest_still_prevents_assignment_today(self):
		self.occupied = "STILL-IN-HOUSE"
		self.assertEqual(len(self.apply()["skipped"]), 1)
		self.docs["RES-1"].save.assert_not_called()
		self.assertIn("occupied-lock", self.events)

	def test_future_arrival_is_not_blocked_by_an_unrelated_current_occupant(self):
		self.docs["RES-1"].check_in_date = "2031-03-13"
		self.occupied = "LEAVING-TODAY"
		self.assertEqual(len(self.apply()["executed"]), 1)
		self.assertNotIn("occupied-lock", self.events)

	def test_json_assignment_uses_the_guarded_path(self):
		result = self.apply(json.dumps([{"reservation": "RES-1", "suggested_room": "ROOM-1"}]))
		self.assertEqual(len(result["executed"]), 1)
		self.frappe.db.set_value.assert_not_called()

	def test_missing_assignment_ids_are_skipped_without_loading_a_stay(self):
		self.assertEqual(len(self.apply([{}])["skipped"]), 1)
		self.frappe.get_doc.assert_not_called()

	def suggest(self):
		arrival = D(self.docs["RES-1"])
		arrival.update(guest=None, guest_name="Synthetic arrival", special_requests=None,
		    is_day_use=0, needs_accessible=0, needs_connecting=0)
		self.frappe.get_all.return_value = [arrival]
		pool = [D(name="ROOM-1", room_number="101", room_type="STD", floor="1",
		          accessible=1, connects_to=None, room_type_name="Standard",
		          room_view="Standard", bed_type="King")]
		with patch.object(self.allocation, "_room_pool", return_value=(pool, 1, 1)):
			return self.allocation.suggest_allocation("PILOT", date="2031-03-12")

	def test_existing_stay_still_gets_suggestions_when_new_admission_is_full(self):
		self.api.available_rooms.side_effect = AssertionError("New admissions have no quota left")
		result = self.suggest()
		self.assertEqual(result["proposals"][0]["suggested_room"], "ROOM-1")
		self.quota.eligible_rooms.assert_called_once_with("PILOT", "STD", "2031-03-12",
		    "2031-03-15", exclude="RES-1")
		self.api.available_rooms.assert_not_called()
		self.frappe.db.set_value.assert_not_called()
		self.docs["RES-1"].save.assert_not_called()

	def test_existing_stay_suggestion_still_respects_current_occupant(self):
		self.api.in_house_rooms.return_value = {"ROOM-1"}
		result = self.suggest()
		self.assertEqual(result["proposals"], [])
		self.assertEqual(len(result["unfittable"]), 1)

	def test_quota_off_suggestion_keeps_legacy_availability(self):
		self.use_quota = False
		self.assertEqual(len(self.suggest()["proposals"]), 1)
		self.api.available_rooms.assert_called_once()
		self.quota.eligible_rooms.assert_not_called()


if __name__ == "__main__":
	unittest.main()
