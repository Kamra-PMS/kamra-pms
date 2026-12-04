"""Real Beds24 inbox -> snapshot -> booking -> allocator, synthetic DB/transport.

Uses the occupancy controller's shared synthetic store and real write guard.
Lock-wait tests simulate committed changes at Property acquisition; native
MariaDB isolation is not claimed by this standalone suite.
"""

import copy
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from kamra.tests import test_apartment_occupancy as fixtures

Document, Row = fixtures.Document, fixtures.Row


class D(Row):
	def __setattr__(self, key, value):
		self[key] = value


class AllocationTests(unittest.TestCase):
	load = fixtures.OccupancyTests.load
	booking = fixtures.OccupancyTests.booking
	block = fixtures.OccupancyTests.block
	unit = fixtures.OccupancyTests.unit

	def setUp(self):
		fixtures.OccupancyTests.setUp(self)
		self.frappe = sys.modules["frappe"]
		self.frappe.conf = {}
		self.frappe.flags = D()
		self.frappe.DuplicateEntryError = type("DuplicateEntryError", (Exception,), {})
		self.frappe.get_all = Mock(return_value=[D(external_room_id="101", room_type="RT")])
		self.store.property["currency"] = "THB"
		self.store.rooms.append(Row(name="102", property="P", room_type="RT", housekeeping_status="Clean"))
		self.conn = D(
			name="SYNTHETIC-CMC",
			property="P",
			provider="Beds24",
			active=1,
			external_property_id="42",
			beds24_inbound_enabled=1,
			beds24_currency="THB",
		)
		self.states, self.inboxes = {}, {}
		self.monthly_quotas = []
		self.canonical = {
			"id": 123,
			"propertyId": 42,
			"roomId": 101,
			"status": "confirmed",
			"arrival": "2028-06-01",
			"departure": "2028-06-03",
			"numAdult": 2,
			"numChild": 0,
			"price": 2000,
			"modifiedTime": "2027-01-01T10:00:00Z",
			"firstName": "Synthetic",
			"lastName": "Guest",
			"channel": "agoda",
		}
		self.client = Mock()
		self.client.get_bookings.side_effect = lambda *a: {"data": [dict(self.canonical)]}
		self.client_factory = Mock(return_value=self.client)
		self.binding = Mock()
		self.quota = types.SimpleNamespace(enabled=Mock(return_value=False), eligible_rooms=Mock())
		sys.modules["frappe.utils"].add_to_date = Mock()
		sys.modules[
			"kamra.kamra.doctype.reservation.reservation"
		].InventoryRefused = self.api.InventoryRefused
		self.boundaries = patch.dict(
			sys.modules,
			{
				"kamra.channels": types.SimpleNamespace(
					provider_for=Mock(side_effect=AssertionError("No provider writes"))
				),
				"kamra.channels.beds24": types.SimpleNamespace(Client=self.client_factory),
				"kamra.beds24_tenant": types.SimpleNamespace(assert_connection_binding=self.binding),
				"kamra.nightly_quota": self.quota,
			},
		)
		self.boundaries.start()
		self.addCleanup(self.boundaries.stop)
		self.cm = self.load("channel_manager.py")
		self.b = self.load("beds24_bookings.py")
		self.turnover = self.load("turnover.py")
		self.replace_module("kamra.turnover", self.turnover)
		self.allocator = self.load("room_allocation.py")
		self.replace_module("kamra.channel_manager", self.cm)
		self.replace_module("kamra.room_allocation", self.allocator)
		self.allocations = self.stub(self.allocator, "best_fit_room", wraps=self.allocator.best_fit_room)
		self.stub(self.cm, "_find_or_create_guest", return_value="SYNTHETIC-GUEST")
		self.stub(self.cm, "_unstorable_contact", return_value=[])
		self.stub(self.cm, "lock_channel_rates")
		self.stub(self.cm, "channel_commission_pcts", return_value={})
		self.stub(self.cm, "set_ota_commission")
		self.stub(self.b, "_ensure", side_effect=self.ensure)
		self.original_sql = self.store.sql
		self.store.sql = self.sql
		self.original_get_value = self.store.get_value
		self.store.get_value = self.get_value
		self.store.count = Mock(return_value=1)
		self.store.set_value = self.set_value
		self.store.table_exists = lambda dt: dt in ("Apartment Lease", "Monthly Room Quota")
		self.store.commit = Mock(side_effect=AssertionError("No commit in importer"))
		self.frappe.get_doc = self.get_doc
		self.addCleanup(self.store.commit.assert_not_called)

	def stub(self, target, name, **kwargs):
		p = patch.object(target, name, **kwargs)
		result = p.start()
		self.addCleanup(p.stop)
		return result

	def replace_module(self, name, module):
		p = patch.dict(sys.modules, {name: module})
		p.start()
		self.addCleanup(p.stop)

	def ensure(self, dt, name, values):
		return self.states.setdefault(name, D(name=name, **values))

	def get_value(self, dt, name, field, **kwargs):
		if dt == "Channel Room Mapping":
			assert name == {"connection": self.conn.name, "external_room_id": "101"}
			return "RT"
		if dt == "Channel Manager Connection":
			self.store.events.append(("connection_lock", name))
			return name
		if dt == "Property" and kwargs.get("for_update"):
			self.store.lock(name)
		return self.original_get_value(dt, name, field, **kwargs)

	def set_value(self, dt, name, values, **kwargs):
		(self.inboxes if dt == self.b.INBOX else self.states)[name].update(values)

	def sql(self, query, params, **kwargs):
		assert "FOR UPDATE" in query
		assert any(event[0] == "lock" for event in self.store.events)
		if "WHERE property = %s AND ota_ref" in query:
			return [r for r in self.store.bookings if r.property == params[0] and r.ota_ref == params[1]]
		if "FROM `tabMonthly Room Quota`" in query:
			return [
				r
				for r in self.monthly_quotas
				if r.property == params["property"]
				and r.status == "Active"
				and r.from_date < params["end"]
				and r.to_date > params["start"]
			]
		if "rooms" in params:
			assert "%(property)s" in query and "%(rooms)s" in query
			rows = self.store.blocks if "Room Block" in query else self.store.bookings
			rows = [r for r in rows if r.property == params["property"] and r.room in params["rooms"]]
			if "Room Block" in query:
				rows = [r for r in rows if r.block_status == "Active"]
			else:
				rows = [
					r
					for r in rows
					if r.status in ("Confirmed", "Checked In", "Held", "Pending Payment")
					or (r.status == "Checked Out" and r.check_out_date <= params["start"])
				]
			return copy.deepcopy(rows)
		return self.original_sql(query, params, **kwargs)

	def get_doc(self, dt, name=None, **kwargs):
		if dt == self.b.INBOX:
			return self.inboxes[name]
		if dt == "Channel Manager Connection":
			return self.conn
		if isinstance(dt, dict):
			return self.stay(dt)
		if dt == "Reservation":
			return self.stay(next(r for r in self.store.bookings if r.name == name), existing=True)
		raise AssertionError((dt, name))

	def stay(self, values, existing=False):
		owner = self

		class Stay(Document):
			def insert(self, **kwargs):
				self.name = "NEW-" + str(len(owner.store.bookings))
				return self.save()

			def save(self, **kwargs):
				owner.api.assert_reservation_inventory(self)
				owner.store.bookings = [r for r in owner.store.bookings if r.name != self.name]
				owner.store.bookings.append(
					Row({k: v for k, v in self.__dict__.items() if not k.startswith("_") and k != "flags"})
				)
				return self

		return Stay(**dict(values), _old=copy.deepcopy(values) if existing else None)

	def run_inbox(self, **changes):
		self.canonical.update(changes)
		key = str(self.canonical["id"])
		self.inboxes.setdefault(
			key,
			D(
				name=key,
				connection=self.conn.name,
				property="P",
				booking_id=key,
				generation=1,
				attempts=0,
				reload=Mock(),
			),
		)
		out = self.b.process_inbox(key)
		return out, next((r for r in self.store.bookings if r.ota_ref == f"B24:42:{key}"), None)

	def adjacent(self, room, before="2028-06-01", after="2028-06-03"):
		self.store.bookings.extend(
			[
				self.booking(
					name=room + "-BEFORE", room=room, check_in_date="2028-05-01", check_out_date=before
				),
				self.booking(
					name=room + "-AFTER", room=room, check_in_date=after, check_out_date="2028-07-01"
				),
			]
		)

	def test_clean_preferred_even_when_dirty_has_exact_calendar_fit(self):
		self.store.rooms[0]["housekeeping_status"] = "Dirty"
		self.adjacent("101")
		out, stay = self.run_inbox()
		self.assertEqual(out, {"status": "Applied", "detail": "booked"})
		self.assertEqual(stay.room, "102")
		self.assertEqual(stay.status, "Confirmed")

	def test_dirty_only_contiguous_room_is_assigned(self):
		self.store.rooms[0]["housekeeping_status"] = "Dirty"
		self.store.bookings.append(self.booking(room="102"))
		self.assertEqual(self.run_inbox()[1].room, "101")

	def test_best_fit_within_ready_tier_and_checkout_boundaries(self):
		self.adjacent("101", "2028-05-30", "2028-06-05")
		self.adjacent("102")
		self.assertEqual(self.run_inbox()[1].room, "102")

	def test_ready_clean_inspected_are_equivalent_and_ties_are_stable(self):
		for status in self.turnover.READY_STATUSES:
			with self.subTest(status=status):
				self.store.rooms[0]["housekeeping_status"] = status
				self.store.rooms.reverse()
				self.assertEqual(self.run_inbox()[1].room, "101")
				self.store.bookings.clear()
				self.states.clear()

	def test_full_stay_reservation_and_maintenance_are_excluded(self):
		self.store.bookings.append(
			self.booking(room="101", check_in_date="2028-06-02", check_out_date="2028-06-04")
		)
		self.assertEqual(self.run_inbox()[1].room, "102")

	def test_active_block_excluded_dirty_fallback(self):
		self.store.rooms[1]["housekeeping_status"] = "Dirty"
		self.store.blocks.append(self.block(room="101", from_date="2028-06-02", to_date="2028-06-04"))
		self.assertEqual(self.run_inbox()[1].room, "102")

	def test_out_of_order_is_never_assigned(self):
		self.store.rooms[0]["housekeeping_status"] = "Out of Order"
		self.assertEqual(self.run_inbox()[1].room, "102")

	def test_no_contiguous_room_keeps_confirmed_unassigned_when_capacity_exists(self):
		self.store.bookings.extend(
			[
				self.booking(name="A", room="101"),
				self.booking(name="B", room="102", check_in_date="2028-06-02", check_out_date="2028-06-03"),
			]
		)
		out, stay = self.run_inbox()
		self.assertEqual(out["status"], "Applied")
		self.assertEqual(stay.status, "Confirmed")
		self.assertFalse(stay.room)

	def test_inventory_refusal_keeps_requested_review_unassigned(self):
		self.store.bookings.extend([self.booking(name=room, room=room) for room in ("101", "102")])
		out, stay = self.run_inbox()
		self.assertEqual(out, {"status": "NeedsReview", "detail": "inventory_review"})
		self.assertEqual(stay.status, "Requested")
		self.assertFalse(stay.room)
		self.assertEqual(self.states["123"].review_required, 1)

	def test_group_hold_is_still_enforced_by_normal_admission(self):
		self.store.groups.append(
			Row(
				name="GROUP",
				property="P",
				status="Confirmed",
				check_in_date="2028-06-01",
				check_out_date="2028-06-03",
			)
		)
		self.store.group_blocks.append(Row(parent="GROUP", room_type="RT", rooms_blocked=2))
		self.assertEqual(self.run_inbox()[0]["detail"], "inventory_review")

	def test_replay_and_modify_preserve_assignment_without_reranking(self):
		first = self.run_inbox()[1]
		self.assertEqual(self.run_inbox()[0]["detail"], "duplicate_ignored")
		self.store.rooms[0]["housekeeping_status"] = "Dirty"
		out, changed = self.run_inbox(modifiedTime="2027-01-01T11:00:00Z", departure="2028-06-04")
		self.assertEqual(out["detail"], "modified")
		self.assertEqual(changed.room, first.room)
		self.assertEqual(self.allocations.call_count, 1)

	def test_request_inquiry_cancel_do_not_allocate(self):
		for index, status in enumerate(("request", "inquiry", "cancelled"), 1):
			with self.subTest(status=status):
				if status == "cancelled":
					self.stub(self.cm, "_reservations_for_booking", return_value=[])
					self.stub(sys.modules["kamra.api"], "_do_cancel", create=True)
				out, stay = self.run_inbox(id=index, status=status)
				self.assertEqual(out["status"], "Applied")
				self.assertFalse(stay and stay.room)
		self.allocations.assert_not_called()

	def test_request_promoted_later_is_not_new_and_remains_unassigned(self):
		self.run_inbox(status="request")
		_out, stay = self.run_inbox(status="confirmed", modifiedTime="2027-01-01T11:00:00Z")
		self.assertEqual(stay.status, "Confirmed")
		self.assertFalse(stay.room)
		self.allocations.assert_not_called()

	def test_provider_new_status_is_confirmed_and_allocated(self):
		self.assertEqual(self.run_inbox(status="new")[1].room, "101")

	def test_other_property_and_type_rooms_never_selected(self):
		self.store.rooms.extend(
			[
				Row(name="001", property="OTHER", room_type="RT", housekeeping_status="Clean"),
				Row(name="002", property="P", room_type="OTHER-RT", housekeeping_status="Clean"),
			]
		)
		self.assertEqual(self.run_inbox()[1].room, "101")

	def test_canonical_property_mismatch_stops_before_allocation(self):
		self.assertEqual(self.run_inbox(propertyId=99)[0]["detail"], "property_mismatch")
		self.allocations.assert_not_called()

	def test_property_lock_wait_observes_competing_booking(self):
		self.store.on_lock = lambda: self.store.bookings.append(self.booking(room="101"))
		self.assertEqual(self.run_inbox()[1].room, "102")
		first = self.store.events.index(("lock", "P"))
		connection = self.store.events.index(("connection_lock", self.conn.name))
		self.assertLess(first, connection)
		self.assertTrue(all("FOR UPDATE" in event[1] for event in self.store.events if event[0] == "sql"))

	def test_sequential_competing_imports_take_distinct_rooms(self):
		first = self.run_inbox()[1]
		second = self.run_inbox(id=124)[1]
		self.assertEqual({first.room, second.room}, {"101", "102"})

	def test_quota_eligible_pool_is_honored(self):
		self.quota.enabled.return_value = True
		self.quota.eligible_rooms.return_value = {"102"}
		self.assertEqual(self.run_inbox()[1].room, "102")

	def test_composite_listing_retains_full_unassigned_footprint(self):
		self.unit("COMPOSITE", "composite", "RT", ["101", "102"])
		self.assertFalse(self.run_inbox()[1].room)

	def test_shared_unit_consumption_removes_occupied_member_room(self):
		self.store.types.append(Row(name="OTHER-RT", property="P", room_category="Room"))
		self.unit("COMPOSITE", "composite", "OTHER-RT", ["101"])
		self.store.bookings.append(self.booking(room_type="OTHER-RT", sellable_unit="COMPOSITE"))
		self.assertEqual(self.run_inbox()[1].room, "102")

	def test_overdue_inhouse_and_lease_block_still_remove_room(self):
		self.store.bookings.append(
			self.booking(
				room="101", status="Checked In", check_in_date="2026-12-20", check_out_date="2026-12-31"
			)
		)
		_out, stay = self.run_inbox(arrival="2027-01-01", departure="2027-01-02")
		self.assertEqual(stay.room, "102")

	def test_both_dirty_use_same_calendar_best_fit(self):
		for room in self.store.rooms:
			room["housekeeping_status"] = "Dirty"
		self.adjacent("102")
		self.assertEqual(self.run_inbox()[1].room, "102")

	def test_day_use_blocks_arrival_but_checkout_boundary_is_free(self):
		self.store.bookings.append(self.booking(room="101", check_out_date="2028-06-01"))
		self.store.blocks.append(self.block(room="102", from_date="2028-05-30", to_date="2028-06-01"))
		self.assertEqual(self.run_inbox()[1].room, "102")

	def test_cancelled_stay_and_released_block_do_not_hold_rooms(self):
		self.store.bookings.append(self.booking(room="101", status="Cancelled"))
		self.store.blocks.append(self.block(room="101", block_status="Released"))
		self.assertEqual(self.run_inbox()[1].room, "101")

	def test_overdue_active_lease_is_not_an_available_room(self):
		self.store.blocks.append(
			self.block(
				room="101",
				from_date="2026-12-01",
				to_date="2026-12-31",
				apartment_lease="LEASE",
				lease_status="Active",
			)
		)
		self.assertEqual(self.run_inbox(arrival="2027-01-01", departure="2027-01-02")[1].room, "102")

	def test_other_provider_does_not_opt_into_assignment(self):
		self.conn.provider = "Channex"
		event = self.b.normalize_payload(self.conn, self.canonical)[0]
		result = self.cm._apply_event(self.conn, event, assign_room=True)
		self.assertEqual(result["result"], "booked")
		self.assertFalse(self.store.bookings[-1].room)
		self.allocations.assert_not_called()

	def test_active_monthly_lease_overlap_is_hard_exclusion_even_if_clean(self):
		self.store.rooms[1]["housekeeping_status"] = "Dirty"
		self.store.blocks.append(
			self.block(
				room="101",
				from_date="2028-06-02",
				to_date="2028-07-02",
				apartment_lease="MONTHLY",
				lease_status="Active",
			)
		)
		out, stay = self.run_inbox()
		self.assertEqual(out["status"], "Applied")
		self.assertEqual(stay.room, "102")

	def test_monthly_lease_with_no_other_room_retains_inventory_review(self):
		self.store.rooms = self.store.rooms[:1]
		self.store.blocks.append(
			self.block(
				room="101",
				from_date="2028-06-02",
				to_date="2028-07-02",
				apartment_lease="MONTHLY",
				lease_status="Active",
			)
		)
		out, stay = self.run_inbox()
		self.assertEqual(out, {"status": "NeedsReview", "detail": "inventory_review"})
		self.assertEqual(stay.status, "Requested")
		self.assertFalse(stay.room)

	def test_monthly_lease_and_staggered_booking_keep_unassigned_capacity_fallback(self):
		self.store.blocks.append(
			self.block(
				room="101",
				from_date="2028-05-02",
				to_date="2028-06-02",
				apartment_lease="MONTHLY",
				lease_status="Closed",
			)
		)
		self.store.bookings.append(
			self.booking(room="102", check_in_date="2028-06-02", check_out_date="2028-06-03")
		)
		out, stay = self.run_inbox()
		self.assertEqual(out["status"], "Applied")
		self.assertEqual(stay.status, "Confirmed")
		self.assertFalse(stay.room)

	def test_monthly_ready_boundary_uses_exclusive_end(self):
		self.store.blocks.append(
			self.block(
				room="101",
				from_date="2028-05-01",
				to_date="2028-06-01",
				apartment_lease="MONTHLY",
				lease_status="Closed",
			)
		)
		self.assertEqual(self.run_inbox()[1].room, "101")

	def test_monthly_start_at_ota_checkout_does_not_overlap(self):
		self.store.blocks.append(
			self.block(
				room="101",
				from_date="2028-06-03",
				to_date="2028-07-03",
				apartment_lease="MONTHLY",
				lease_status="Active",
			)
		)
		self.assertEqual(self.run_inbox()[1].room, "101")

	def test_pending_monthly_handover_remains_blocked_within_contract(self):
		self.store.blocks.append(
			self.block(
				room="101",
				from_date="2028-05-01",
				to_date="2028-06-02",
				apartment_lease="MONTHLY",
				lease_status="Handover Pending",
			)
		)
		self.assertEqual(self.run_inbox()[1].room, "102")

	def test_resident_reservation_excluded_regardless_of_housekeeping(self):
		self.store.bookings.append(
			self.booking(
				room="101",
				inventory_purpose="Resident",
				check_in_date="2028-05-02",
				check_out_date="2028-06-02",
			)
		)
		self.assertEqual(self.run_inbox()[1].room, "102")

	def test_monthly_capacity_hold_is_separate_from_physical_cleanliness(self):
		self.monthly_quotas.append(
			Row(
				name="MONTHLY-QUOTA",
				property="P",
				room_type="RT",
				quota_rooms=2,
				from_date="2028-06-01",
				to_date="2028-07-01",
				status="Active",
			)
		)
		out, stay = self.run_inbox()
		self.assertEqual(out["detail"], "inventory_review")
		self.assertEqual(stay.status, "Requested")
		self.assertFalse(stay.room)

	def test_waiting_for_monthly_lease_commit_rechecks_block_before_allocating(self):
		self.store.on_lock = lambda: self.store.blocks.append(
			self.block(
				room="101",
				from_date="2028-06-02",
				to_date="2028-07-02",
				apartment_lease="MONTHLY",
				lease_status="Active",
			)
		)
		self.assertEqual(self.run_inbox()[1].room, "102")

	def test_monthly_only_unmapped_type_is_not_in_ota_room_pool(self):
		self.store.rooms[0]["room_type"] = "MONTHLY-UNMAPPED"
		self.store.types.append(Row(name="MONTHLY-UNMAPPED", property="P", room_category="Room"))
		self.store.rooms[1]["housekeeping_status"] = "Dirty"
		self.assertEqual(self.run_inbox()[1].room, "102")


if __name__ == "__main__":
	unittest.main()
