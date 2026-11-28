"""Opt-in native Frappe/DB proof with disposable synthetic inventory only.

Run on a disposable CI site after migrate:
  KAMRA_RUN_ROOM_POOL_INTEGRATION=1 bench --site test.localhost run-tests \
    --module kamra.tests.test_channel_room_pool_integration

No HTTP, provider client, mail, manual commits or concurrent DB threads. These
tests must not be described as native proof until that command has passed.
"""

import hashlib
import os
import unittest
from contextlib import ExitStack
from unittest.mock import patch

try:
	import frappe
	from frappe.tests import IntegrationTestCase
except ImportError:
	frappe = None
	IntegrationTestCase = unittest.TestCase


@unittest.skipUnless(frappe is not None and os.environ.get("KAMRA_RUN_ROOM_POOL_INTEGRATION") == "1",
	"Requires an explicitly enabled disposable Frappe test site")
class ChannelRoomPoolIntegrationTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		site = str(getattr(frappe.local, "site", "") or "")
		if site != "test.localhost" and not site.endswith(".test"):
			self.skipTest("Native room-pool fixtures run only on test.localhost or a .test site")
		self.stack = ExitStack()
		self.addCleanup(self.stack.close)
		self.no_http = self.stack.enter_context(patch("requests.sessions.Session.request",
			side_effect=AssertionError("Native synthetic pool fixtures must not use HTTP")))
		self.no_client = self.stack.enter_context(patch("kamra.channels.beds24.Client",
			side_effect=AssertionError("Native synthetic pool fixtures must not create a provider client")))
		self.no_mail = self.stack.enter_context(patch.object(frappe, "sendmail",
			side_effect=AssertionError("Native synthetic pool fixtures must not send mail")))
		self.stack.enter_context(patch("kamra.channel_manager.enqueue_property_push", return_value=None))
		self.stack.enter_context(patch("kamra.whatsapp.has_connection", return_value=False))
		self.previous_user = frappe.session.user
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- disposable synthetic fixture setup
		self.addCleanup(lambda: frappe.set_user(self.previous_user))  # nosemgrep: frappe-setuser -- restore disposable fixture context
		from frappe.utils import add_days, nowdate
		from kamra import channel_room_pool as pool
		self.pool = pool
		self.code = "TEST-DAILY-POOL-" + frappe.generate_hash(length=8).upper()
		# Frappe rolls this class back as a whole. Each method's independent
		# synthetic property therefore needs its own remote property identity.
		self.remote_property_id = str(int(hashlib.sha256(self.code.encode()).hexdigest()[:12], 16) + 1)
		self.start, self.end = add_days(nowdate(), 30), add_days(nowdate(), 32)
		self.company = frappe.get_doc({"doctype": "PMS Company", "company_code": self.code,
			"company_name": "Synthetic daily pool " + self.code}).insert()
		self.property = frappe.get_doc({"doctype": "Property", "property_name": self.code,
			"company": self.company.name, "country": "Thailand", "currency": "THB",
			"booking_engine_enabled": 0, "auto_send_checkin_links": 0,
			"security_deposit_amount": 0, "overbooking_pct": 0}).insert()
		self.rt = frappe.get_doc({"doctype": "Room Type", "property": self.property.name,
			"room_type_code": "POOL", "room_type_name": "Synthetic common type",
			"room_category": "Private", "base_price": 1000, "adults_capacity": 2,
			"overbooking_pct": 0}).insert()
		self.rooms = {}
		for number, mode in (("D01", "Daily"), ("D02", "Daily"), ("M01", "Monthly"), ("U01", "Unspecified")):
			self.rooms[number] = frappe.get_doc({"doctype": "Room", "property": self.property.name,
				"room_type": self.rt.name, "room_number": number, "rental_mode": mode,
				"housekeeping_status": "Clean"}).insert()
		self.guest = frappe.get_doc({"doctype": "Guest", "first_name": "Synthetic pool guest " + self.code}).insert()
		self.conn = frappe.get_doc({"doctype": "Channel Manager Connection", "provider": "Beds24",
			"company": self.company.name, "property": self.property.name,
			"external_property_id": self.remote_property_id, "active": 0, "beds24_inbound_enabled": 0}).insert()
		frappe.get_doc({"doctype": "Channel Room Mapping", "connection": self.conn.name,
			"room_type": self.rt.name, "external_room_id": "999901"}).insert()

	def tearDown(self):
		try:
			self.no_http.assert_not_called()
			self.no_client.assert_not_called()
			self.no_mail.assert_not_called()
		finally:
			super().tearDown()

	def activate(self):
		self.conn.reload()
		self.conn.inventory_scope = self.pool.EXPLICIT
		self.conn.set("daily_room_allocations", [{"room_type": self.rt.name, "room": self.rooms[n].name}
			for n in ("D01", "D02")])
		self.conn.save()
		self.conn.reload()

	def stay(self, room=None, *, status="Confirmed", provenance=True):
		values = {"doctype": "Reservation", "property": self.property.name, "room_type": self.rt.name,
			"guest": self.guest.name, "status": status, "room": room,
			"check_in_date": self.start, "check_out_date": self.end, "adults": 2,
			"inventory_purpose": "Nightly", "source": "OTA", "auto_price": 0}
		if provenance:
			values.update(channel_allocation_connection=self.conn.name,
				channel_allocation_room_type=self.rt.name)
		return frappe.get_doc(values)

	def insert_pool_stay(self):
		room = self.pool.assign_pool_room(self.conn.name, self.rt.name, self.start, self.end)
		doc = self.stay(room)
		with self.pool.trusted_pool_assignment(doc):
			doc.insert(ignore_permissions=True)
		return doc

	def room_block(self, room):
		return frappe.get_doc({"doctype": "Room Block", "property": self.property.name,
			"room": room, "from_date": self.start, "to_date": self.end,
			"reason": "Other", "note": "Synthetic native pool QA", "block_status": "Active"})

	def other_connection(self):
		company = frappe.get_doc({"doctype": "PMS Company", "company_code": self.code + "-OTHER",
			"company_name": "Synthetic other tenant " + self.code}).insert()
		prop = frappe.get_doc({"doctype": "Property", "property_name": self.code + "-OTHER",
			"company": company.name, "country": "Thailand", "currency": "THB",
			"booking_engine_enabled": 0, "auto_send_checkin_links": 0, "security_deposit_amount": 0}).insert()
		return frappe.get_doc({"doctype": "Channel Manager Connection", "provider": "Beds24",
			"company": company.name, "property": prop.name,
			"external_property_id": "000" + self.remote_property_id, "active": 0, "beds24_inbound_enabled": 0})

	def test_other_property_legacy_alias_cannot_duplicate_an_explicit_remote_target(self):
		from kamra.beds24_tenant import AllocationTargetConflict
		self.activate()
		other = self.other_connection()
		with self.assertRaises(AllocationTargetConflict):
			other.insert()
		self.assertFalse(frappe.db.exists("Channel Manager Connection", {"property": other.property}))
		self.assertEqual(self.conn.reload().inventory_scope, self.pool.EXPLICIT)

	def test_legacy_aliases_remain_allowed_but_prevent_later_explicit_optin(self):
		from kamra.beds24_tenant import AllocationTargetConflict
		self.activate()
		self.conn.inventory_scope = self.pool.LEGACY
		self.conn.set("daily_room_allocations", [])
		self.conn.save()
		self.conn.reload()
		other = self.other_connection().insert()
		self.assertEqual(other.inventory_scope, self.pool.LEGACY)
		with self.assertRaises(AllocationTargetConflict):
			self.activate()
		self.assertEqual(self.conn.reload().inventory_scope, self.pool.LEGACY)
		self.assertEqual(self.conn.daily_room_allocations, [])
		self.assertTrue(frappe.db.exists("Channel Manager Connection", other.name))

	def test_native_target_key_sync_forced_index_and_idempotent_metadata_backfill(self):
		from kamra import beds24_tenant as tenant
		from kamra.patches.v48.backfill_beds24_target_key import execute
		key = tenant.allocation_target_key(self.remote_property_id)
		self.assertEqual(self.conn.reload().beds24_target_key, key)
		self.conn.beds24_target_key = "caller-forged-key"
		self.conn.save()
		self.assertEqual(self.conn.reload().beds24_target_key, key)
		index = tenant._allocation_target_index()
		plan = frappe.db.sql("EXPLAIN " + tenant._TARGET_QUERIES[index], (key,), as_dict=True)  # nosemgrep: frappe-sql-format-injection -- EXPLAIN of one of two fixed validated index queries
		self.assertTrue(plan)
		for row in plan:
			self.assertEqual(row.get("key"), index)
			self.assertNotEqual(row.get("type"), "ALL")
		fields = ["property", "company", "provider", "external_property_id", "active", "inventory_scope",
			"beds24_scope_binding", "beds24_inbound_enabled", "beds24_inventory_verified", "modified"]
		before = frappe.db.get_value("Channel Manager Connection", self.conn.name, fields, as_dict=True)
		# Simulate only a legacy missing derived field, never business data.
		frappe.db.set_value("Channel Manager Connection", self.conn.name, "beds24_target_key", None, update_modified=False)
		with self.assertRaises(tenant.AllocationTargetConflict):
			tenant.assert_allocation_target_exclusive(self.conn.reload())
		execute()
		self.assertEqual(self.conn.reload().beds24_target_key, key)
		with patch.object(frappe.db, "set_value", wraps=frappe.db.set_value) as writes:
			execute()
			writes.assert_not_called()
		after = frappe.db.get_value("Channel Manager Connection", self.conn.name, fields, as_dict=True)
		self.assertEqual(before, after)

	def test_native_persist_reload_keeps_exact_daily_ids_and_legacy_default(self):
		self.assertIsNone(self.pool.daily_members(self.conn.name, self.rt.name))
		self.activate()
		self.assertEqual(self.conn.inventory_scope, self.pool.EXPLICIT)
		self.assertEqual(set(self.pool.daily_members(self.conn.name, self.rt.name)),
			{self.rooms["D01"].name, self.rooms["D02"].name})
		self.assertEqual(frappe.db.count("Room", {"property": self.property.name, "room_type": self.rt.name}), 4)
		self.assertEqual(self.pool.pool_availability(self.conn.name, self.rt.name, self.start), 2)

	def test_raw_provenance_and_ignore_validate_cannot_forge_inbound_authority(self):
		self.activate()
		doc = self.stay(self.rooms["D01"].name)
		doc.flags.ignore_validate = True
		doc.flags.channel_pool_assignment = True
		with self.assertRaisesRegex(self.pool.InventoryRefused, "Only the channel inbound"):
			doc.insert(ignore_permissions=True)
		self.assertEqual(frappe.db.count("Reservation", {"property": self.property.name}), 0)

	def test_real_room_block_changes_free_count_without_changing_static_membership(self):
		self.activate()
		block = self.room_block(self.rooms["D01"].name).insert()
		self.assertEqual(len(self.pool.daily_members(self.conn.name, self.rt.name)), 2)
		self.assertEqual(self.pool.pool_availability(self.conn.name, self.rt.name, self.start), 1)
		self.assertEqual(block.reload().block_status, "Active")
		self.assertEqual(self.pool.assign_pool_room(self.conn.name, self.rt.name, self.start, self.end), self.rooms["D02"].name)

	def test_two_trusted_exact_members_fill_pool_without_using_other_physical_rooms(self):
		self.activate()
		first, second = self.insert_pool_stay(), self.insert_pool_stay()
		self.assertEqual({first.reload().room, second.reload().room},
			{self.rooms["D01"].name, self.rooms["D02"].name})
		self.assertEqual(first.channel_allocation_connection, self.conn.name)
		self.assertEqual(self.pool.pool_availability(self.conn.name, self.rt.name, self.start), 0)
		with self.assertRaises(self.pool.InventoryRefused):
			self.pool.assign_pool_room(self.conn.name, self.rt.name, self.start, self.end)

	def test_native_block_cannot_take_a_room_already_held_by_pool_booking(self):
		self.activate()
		stay = self.insert_pool_stay()
		with self.assertRaises(frappe.ValidationError):
			self.room_block(stay.room).insert()
		self.assertEqual(frappe.db.count("Room Block", {"property": self.property.name}), 0)
		self.assertEqual(stay.reload().status, "Confirmed")

	def test_requested_can_be_recorded_without_claim_but_cannot_confirm_roomless(self):
		self.activate()
		doc = self.stay(status="Requested")
		with self.pool.trusted_pool_assignment(doc):
			doc.insert(ignore_permissions=True)
		self.assertEqual(self.pool.pool_availability(self.conn.name, self.rt.name, self.start), 2)
		doc.reload()
		doc.status = "Confirmed"
		doc.flags.ignore_validate = True
		with self.assertRaisesRegex(self.pool.InventoryRefused, "physical room"):
			doc.save(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Reservation", doc.name, "status"), "Requested")

	def test_native_canonical_core_replay_and_cancel_preserve_room_and_restore_pool(self):
		from kamra.channel_manager import _apply_event
		self.activate()
		ref = self.code + "-OTA"
		event = {"event": "new", "ota_ref": ref, "booking_id": ref,
			"room_type_external_id": "999901", "check_in": self.start, "check_out": self.end,
			"adults": 2, "children": 0, "guest_name": "Synthetic OTA pool guest",
			"phone": "", "email": "", "channel": "Agoda", "currency": "THB", "total": 2000}
		context = {"connection": self.conn.name, "room_type": self.rt.name,
			"room": self.pool.assign_pool_room(self.conn.name, self.rt.name, self.start, self.end)}
		first = _apply_event(self.conn, dict(event), issue_credit_note=False, allocation_context=context)
		second = _apply_event(self.conn, dict(event), issue_credit_note=False, allocation_context=context)
		self.assertEqual(first["reservation"], second["reservation"])
		self.assertEqual(frappe.db.count("Reservation", {"property": self.property.name, "ota_ref": ref}), 1)
		self.assertEqual(frappe.db.get_value("Reservation", first["reservation"], "room"), context["room"])
		self.assertEqual(self.pool.pool_availability(self.conn.name, self.rt.name, self.start), 1)
		_apply_event(self.conn, dict(event, event="cancel"), issue_credit_note=False)
		_apply_event(self.conn, dict(event, event="cancel"), issue_credit_note=False)
		self.assertEqual(frappe.db.get_value("Reservation", first["reservation"], "status"), "Cancelled")
		self.assertEqual(self.pool.pool_availability(self.conn.name, self.rt.name, self.start), 2)

	def test_first_optin_refused_when_native_confirmed_group_exists(self):
		frappe.get_doc({"doctype": "Group Booking", "property": self.property.name,
			"group_name": "Synthetic pool guard", "check_in_date": self.start, "check_out_date": self.end,
			"status": "Confirmed", "blocks": [{"room_type": self.rt.name, "rooms_blocked": 1,
				"block_rate": 0}]}).insert(ignore_permissions=True)
		with self.assertRaisesRegex(self.pool.InventoryRefused, "group blocks"):
			self.activate()
		self.assertEqual(self.conn.reload().inventory_scope, self.pool.LEGACY)

	def test_allocated_native_room_classification_and_identity_remain_guarded(self):
		self.activate()
		room = self.rooms["D01"].reload()
		room.rental_mode = "Monthly"
		room.flags.ignore_validate = True
		with self.assertRaises(self.pool.InventoryRefused):
			room.save()
		self.assertEqual(frappe.db.get_value("Room", room.name, "rental_mode"), "Daily")
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("Room", room.name)
		with self.assertRaises(frappe.ValidationError):
			frappe.rename_doc("Room", room.name, room.name + "-renamed", force=True)

	def test_unallocated_occupied_room_cannot_retype_but_unoccupied_legacy_room_can(self):
		other = frappe.get_doc({"doctype": "Room Type", "property": self.property.name,
			"room_type_code": "OTHER", "room_type_name": "Synthetic alternate type",
			"room_category": "Private", "base_price": 1000}).insert()
		block = self.room_block(self.rooms["M01"].name).insert()
		occupied = self.rooms["M01"].reload()
		occupied.room_type = other.name
		occupied.flags.ignore_validate = True
		with self.assertRaisesRegex(self.pool.InventoryRefused, "cannot change property or room type"):
			occupied.save()
		self.assertEqual(block.reload().block_status, "Active")
		self.assertEqual(frappe.db.get_value("Room", occupied.name, "room_type"), self.rt.name)
		vacant = self.rooms["U01"].reload()
		vacant.room_type = other.name
		vacant.save()
		self.assertEqual(vacant.reload().room_type, other.name)

