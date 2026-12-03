"""Offline ARI horizon regressions through the real endpoints and dispatcher.

The clock, Frappe persistence, inventory reads and Beds24 transport are synthetic.
No site, credentials, network or live provider/booking writes are used.
Run: python -B kamra/tests/test_channel_sync_horizon.py
"""

import copy
import importlib.util
import json
import sys
import types
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
TODAY = "2026-12-03"


class D(dict):
	def __getattr__(self, key):
		return self.get(key)

	def __setattr__(self, key, value):
		self[key] = value


def getdate(value):
	if isinstance(value, datetime):
		return value.date()
	return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def add_days(value, days):
	if isinstance(value, datetime):
		return value + timedelta(days=days)
	return str(getdate(value) + timedelta(days=days))


def load(name, relative):
	spec = importlib.util.spec_from_file_location(name, ROOT / relative)
	module = importlib.util.module_from_spec(spec)
	sys.modules[name] = module
	spec.loader.exec_module(module)
	return module


class HorizonTests(unittest.TestCase):
	def setUp(self):
		self.today = TODAY
		self.connections = {}
		self.rows = {}
		self.states = {}
		self.mappings = [
			D(room_type="Synthetic twin", external_room_id="766429", external_rate_id="", rate_plan=None)
		]
		self.conn = self.connection("SYNTHETIC-CMC", 1)
		self.frappe = types.ModuleType("frappe")
		self.frappe._ = lambda text: text
		self.frappe.whitelist = lambda *a, **k: lambda fn: fn
		self.frappe.throw = Mock(side_effect=lambda message, *a: (_ for _ in ()).throw(ValueError(message)))
		self.frappe.local = D()
		self.frappe.enqueue = Mock()
		self.frappe.log_error = Mock()
		self.frappe.get_all = Mock(side_effect=self.get_all)
		self.frappe.get_doc = Mock(side_effect=self.get_doc)
		self.frappe.db = Mock()
		self.frappe.db.get_value.side_effect = self.get_value
		self.frappe.db.get_values.side_effect = lambda *a, **k: list(self.rows.values())
		self.frappe.db.set_value.side_effect = self.set_value
		self.frappe.db.exists.side_effect = self.exists
		self.frappe.db.count.return_value = 2
		self.frappe.db.sql.return_value = [[0]]
		self.frappe.db.commit.side_effect = lambda: setattr(self.frappe.local, "kamra_ari_queued", None)
		cache = {}
		self.frappe.cache = D(
			get_value=lambda key: cache.get(key),
			set_value=lambda key, value, **kw: cache.update({key: value}),
		)
		utils = types.ModuleType("frappe.utils")
		utils.add_days = add_days
		utils.getdate = getdate
		utils.date_diff = lambda end, start: (getdate(end) - getdate(start)).days
		utils.nowdate = lambda: self.today
		utils.now_datetime = lambda: datetime.fromisoformat(self.today + "T12:00:00")
		utils.get_datetime = (
			lambda value: value if isinstance(value, datetime) else datetime.fromisoformat(value)
		)
		utils.get_system_timezone = lambda: "UTC"
		self.frappe.utils = utils
		self.guard = Mock()
		self.scope = Mock()
		self.client = Mock()
		self.client.property_id = 42
		self.posts = []
		self.uncertain = False
		self.client.request.side_effect = self.post
		self.client.get_calendar.side_effect = self.calendar
		self.modules = patch.dict(
			sys.modules,
			{
				"kamra": types.ModuleType("kamra"),
				"frappe": self.frappe,
				"frappe.utils": utils,
				"frappe.model": types.ModuleType("frappe.model"),
				"frappe.model.document": types.SimpleNamespace(Document=D),
				"kamra.authz": types.SimpleNamespace(require_perm=lambda *a, **k: lambda fn: fn),
				"kamra.nightly_quota": types.SimpleNamespace(
					assert_publication_allowed=self.guard, enabled=lambda p: False
				),
				"kamra.beds24_tenant": types.SimpleNamespace(
					assert_connection_scope=self.scope, validate_connection=Mock()
				),
				"kamra.channels": types.SimpleNamespace(provider_for=lambda provider: self.adapter),
				"kamra.api": types.SimpleNamespace(
					_available_rooms_raw=lambda *a: ["101", "102"], _block_hold=lambda *a: 0
				),
				"kamra.kamra.doctype.reservation.reservation": types.SimpleNamespace(
					villa_locked_nights=lambda *a: set(), villa_lockout_conflict=lambda *a: False
				),
				"kamra.siu.availability": types.SimpleNamespace(
					has_active_sius=lambda *a: False, capacity_by_night=lambda *a: []
				),
				"kamra.pricing": types.SimpleNamespace(day_restrictions=Mock(), restriction_rules=Mock()),
				"kamra.savings": types.SimpleNamespace(log_action=Mock()),
			},
		)
		self.modules.start()
		self.addCleanup(self.modules.stop)
		sys.modules["kamra"].__path__ = [str(ROOT / "kamra")]
		self.adapter = load("horizon_beds24", "kamra/channels/beds24.py")
		self.cm = load("kamra.channel_manager", "kamra/channel_manager.py")
		self.ari = load("kamra.channel_ari", "kamra/channel_ari.py")
		self.controller = load(
			"horizon_controller",
			"kamra/kamra/doctype/channel_manager_connection/channel_manager_connection.py",
		)
		self.patches = [
			patch.object(self.adapter, "_preflight", side_effect=self.preflight),
			patch.object(self.adapter.Client, "_http", side_effect=AssertionError("No live transport")),
			patch.object(self.ari, "_dt", side_effect=datetime.utcfromtimestamp),
			patch.object(self.ari, "_ts", side_effect=lambda value: value.timestamp()),
			patch.object(self.ari, "_now", return_value=datetime(2026, 12, 3, 12).timestamp()),
			patch.object(self.ari, "_plan_night_rate", return_value=100),
		]
		for item in self.patches:
			item.start()
			self.addCleanup(item.stop)

	def connection(self, name, days, **values):
		conn = D(
			name=name,
			property="SYNTHETIC-PROPERTY",
			provider="Beds24",
			active=1,
			sync_days=days,
			beds24_inventory_verified=1,
			ari_calls_per_minute=100,
			ari_batch_seconds=0,
			**values,
		)
		self.connections[name] = conn
		return conn

	def exists(self, doctype, name):
		if doctype == "Channel Room Mapping":
			return bool(self.mappings)
		if doctype == "Channel ARI State":
			return name in self.states
		return False

	def get_value(self, doctype, name, field=None, **kwargs):
		if doctype == "Channel Manager Connection":
			return self.connections[name].get(field)
		if doctype == "Channel ARI State":
			return self.states[name].get(field)
		if doctype == "Channel ARI Outbox":
			return self.rows[name].get(field) if isinstance(name, str) else None
		return None

	def set_value(self, doctype, name, field, value=None, **kwargs):
		target = {
			"Channel Manager Connection": self.connections,
			"Channel ARI Outbox": self.rows,
			"Channel ARI State": self.states,
		}[doctype][name]
		target.update(field if isinstance(field, dict) else {field: value})

	def get_doc(self, doctype, name=None, **kwargs):
		if doctype == "Channel Manager Connection":
			return self.connections[name]
		if isinstance(doctype, dict):
			row = D(doctype)

			def insert(**kw):
				if row.doctype == "Channel ARI Outbox":
					row.name = f"SYNTHETIC-OUTBOX-{len(self.rows)}"
					self.rows[row.name] = row
				elif row.doctype == "Channel ARI State":
					row.name = self.ari._state_name(row.connection, row.kind, row.external_id)
					self.states[row.name] = row
				else:
					raise AssertionError(row.doctype)
				return row

			row.insert = insert
			return row
		raise AssertionError((doctype, name))

	def get_all(self, doctype, filters=None, fields=None, **kwargs):
		if doctype == "Channel Manager Connection":
			# Project fields just as Frappe does: missing sync_days in the query
			# must fail the per-connection nightly-horizon regression.
			return [
				D({key: conn.get(key) for key in fields}) for conn in self.connections.values() if conn.active
			]
		if doctype == "Channel Room Mapping":
			return self.mappings
		if doctype == "Channel ARI State":
			return [
				row
				for row in self.states.values()
				if row.connection == filters["connection"] and row.kind == filters["kind"]
			]
		raise AssertionError(doctype)

	def preflight(self, conn, **kwargs):
		rooms = {766429: {"qty": 2}}
		rates = {m.external_rate_id: (766429, "price1") for m in self.mappings if m.external_rate_id}
		return self.client, {}, rooms, rates

	def post(self, method, path, *, payload):
		self.assertEqual((method, path), ("POST", "inventory/rooms/calendar"))
		self.posts.extend(copy.deepcopy(payload))
		return ([{"success": not self.uncertain} for _ in payload], {})

	def calendar(self, rooms, start, end):
		self.assertEqual(rooms, {766429})
		entries = [
			copy.deepcopy(item["calendar"][0])
			for item in self.posts
			if start <= item["calendar"][0]["from"] <= end
		]
		return [{"roomId": 766429, "propertyId": 42, "calendar": entries}]

	def assert_dates(self, days):
		expected = [add_days(self.today, offset) for offset in range(days)]
		actual = [item["calendar"][0]["from"] for item in self.posts]
		self.assertEqual(actual, expected)
		self.assertTrue(all(item["roomId"] == 766429 for item in self.posts))
		self.assertTrue(all(item["calendar"][0]["from"] == item["calendar"][0]["to"] for item in self.posts))

	def test_full_sync_button_one_day_exact_room_availability_and_acknowledgement(self):
		self.assertEqual(self.ari.request_full_sync(self.conn.name), {"queued": True})
		row = next(iter(self.rows.values()))
		self.assertEqual((row.date_from, row.date_to, row.full), (TODAY, TODAY, 1))
		self.assertEqual(
			self.ari.flush_outbox(self.conn.name), {"availability": {"sent": 1}, "restrictions": {"sent": 0}}
		)
		self.assertEqual(
			self.posts, [{"roomId": 766429, "calendar": [{"from": TODAY, "to": TODAY, "numAvail": 2}]}]
		)
		state = self.states[self.ari._state_name(self.conn.name, "availability", "766429")]
		self.assertEqual(json.loads(state.sent_values), {TODAY: {"availability": 2}})
		self.assertEqual(row.status, "Sent")
		self.assertEqual(self.conn.last_push_status, "OK: 1 availability, 0 restrictions")
		self.scope.assert_called_once_with(self.conn)
		self.frappe.enqueue.assert_called_with(
			"kamra.channel_ari.flush_outbox",
			queue="short",
			connection=self.conn.name,
			job_id=self.ari.ARI_JOB.format(connection=self.conn.name),
			deduplicate=True,
			enqueue_after_commit=True,
		)

	def test_push_ari_entrypoint_honors_saved_horizon(self):
		self.conn.sync_days = "7"
		self.assertTrue(self.cm.push_ari(self.conn.name)["queued"])
		self.ari.flush_outbox(self.conn.name)
		self.assert_dates(7)

	def test_push_ari_explicit_days_reaches_outbox(self):
		self.conn.sync_days = 365
		self.cm.push_ari(self.conn.name, days=1)
		self.ari.flush_outbox(self.conn.name)
		self.assert_dates(1)

	def test_several_horizons_and_inclusive_end(self):
		for days in (1, 2, 7, 90, 365, 500, 730):
			with self.subTest(days=days):
				self.conn.sync_days = days
				self.rows.clear()
				self.posts.clear()
				self.ari.queue_full_sync(self.conn)
				self.ari.flush_outbox(self.conn.name)
				self.assert_dates(days)

	def test_uncertain_one_day_write_reconciles_only_requested_date(self):
		self.uncertain = True
		self.ari.request_full_sync(self.conn.name)
		result = self.ari.flush_outbox(self.conn.name)
		self.assertEqual(result["availability"], {"sent": 1})
		self.assert_dates(1)
		self.client.get_calendar.assert_called_once_with({766429}, TODAY, TODAY)
		self.assertEqual(next(iter(self.rows.values())).status, "Sent")

	def test_nightly_sweep_uses_each_connections_horizon(self):
		self.connection("SYNTHETIC-WEEK", 7)
		self.connection("SYNTHETIC-MONTH", "30")
		self.ari.nightly_sweep()
		self.assertEqual(
			{row.connection: (row.date_from, row.date_to, row.full) for row in self.rows.values()},
			{
				name: (TODAY, add_days(TODAY, int(conn.sync_days) - 1), 0)
				for name, conn in self.connections.items()
			},
		)

	def test_nightly_sweep_diffs_accepted_state_and_only_adds_new_day(self):
		self.ari.request_full_sync(self.conn.name)
		self.ari.flush_outbox(self.conn.name)
		self.rows.clear()
		self.posts.clear()
		self.ari.nightly_sweep()
		self.ari.flush_outbox(self.conn.name)
		self.assertEqual(self.posts, [])
		self.rows.clear()
		self.today = add_days(TODAY, 1)
		self.ari.nightly_sweep()
		self.ari.flush_outbox(self.conn.name)
		self.assert_dates(1)

	def test_explicit_incremental_change_keeps_dates_beyond_full_sync_horizon(self):
		future = add_days(TODAY, 20)
		self.ari.enqueue_ari_change(self.conn.property, future, future, kinds="availability")
		self.ari.flush_outbox(self.conn.name)
		self.assertEqual(
			self.posts, [{"roomId": 766429, "calendar": [{"from": future, "to": future, "numAvail": 2}]}]
		)

	def test_settings_validation_and_missing_value_defaults(self):
		for provider, default in (("Beds24", 365), ("Channex", 90)):
			for value in (None, ""):
				with self.subTest(provider=provider, value=value):
					doc = self.controller.ChannelManagerConnection(
						provider=provider, sync_days=value, active=0
					)
					doc.validate()
					self.assertEqual(doc.sync_days, default)
		for value in ("1", 1, "7", 90, 365, 730):
			with self.subTest(value=value):
				doc = self.controller.ChannelManagerConnection(provider="Beds24", sync_days=value, active=0)
				doc.validate()
				self.assertEqual(doc.sync_days, int(value))
		for value in (0, "0", -1, 731, "abc", "1.5", 1.5, float("inf"), "NaN", True):
			with self.subTest(value=value):
				doc = self.controller.ChannelManagerConnection(provider="Beds24", sync_days=value, active=0)
				with self.assertRaises(ValueError):
					doc.validate()

	def test_invalid_saved_horizon_and_override_queue_nothing(self):
		for value in (0, -1, 731, "bad", "1.5"):
			with self.subTest(value=value):
				self.conn.sync_days = value
				with self.assertRaises(ValueError):
					self.ari.request_full_sync(self.conn.name)
				self.conn.sync_days = 1
				with self.assertRaises(ValueError):
					self.cm.push_ari(self.conn.name, days=value)
		self.assertEqual(self.rows, {})
		self.assertEqual(self.posts, [])
		self.frappe.enqueue.assert_not_called()
		self.assertIsNone(self.conn.last_full_sync)

	def test_missing_horizon_uses_same_default_when_queuing(self):
		for provider, default in (("Beds24", 365), ("Channex", 90)):
			with self.subTest(provider=provider):
				self.conn.provider = provider
				self.conn.sync_days = None
				self.rows.clear()
				self.ari.queue_full_sync(self.conn)
				row = next(iter(self.rows.values()))
				self.assertEqual(row.date_to, add_days(TODAY, default - 1))
				self.frappe.local.kamra_ari_queued = None

	def test_nightly_invalid_horizon_skips_only_that_connection(self):
		self.conn.sync_days = 0
		other = self.connection("SYNTHETIC-VALID", 2)
		self.ari.nightly_sweep()
		self.assertEqual([row.connection for row in self.rows.values()], [other.name])
		self.frappe.log_error.assert_called_once()
		self.frappe.db.delete.assert_any_call(
			"Channel ARI Outbox", {"status": "Sent", "sent_at": ("<", datetime(2026, 11, 3, 12))}
		)

	def test_undated_mapping_or_inventory_trigger_uses_saved_horizon(self):
		self.ari.enqueue_ari_change(self.conn.property, kinds="availability")
		self.ari.flush_outbox(self.conn.name)
		self.assert_dates(1)

	def test_late_dispatch_does_not_extend_the_original_request(self):
		self.ari.request_full_sync(self.conn.name)
		self.today = add_days(TODAY, 1)
		self.ari.flush_outbox(self.conn.name)
		self.assertEqual(self.posts, [])
		self.assertEqual(next(iter(self.rows.values())).status, "Sent")

	def test_rates_and_availability_have_identical_requested_bounds(self):
		self.conn.sync_days = 2
		self.mappings[0].external_rate_id = "766429:price1"
		self.ari.request_full_sync(self.conn.name)
		result = self.ari.flush_outbox(self.conn.name)
		self.assertEqual(result, {"availability": {"sent": 2}, "restrictions": {"sent": 2}})
		for field in ("numAvail", "price1"):
			cells = [item["calendar"][0] for item in self.posts if field in item["calendar"][0]]
			self.assertEqual([cell["from"] for cell in cells], [TODAY, add_days(TODAY, 1)])

	def test_legacy_push_uses_normalized_horizon_and_override(self):
		adapter = Mock()
		adapter.push_ari.return_value = (True, "Synthetic accepted")
		self.conn.provider = "Custom"
		self.conn.sync_days = "3"
		with (
			patch.object(self.ari, "uses_outbox", return_value=False),
			patch.object(self.cm, "provider_for", return_value=adapter),
			patch.object(self.cm, "_one_night_rate", return_value=100),
		):
			self.cm.push_ari(self.conn.name)
			self.assertEqual(len(adapter.push_ari.call_args.args[1][0]["days"]), 3)
			self.cm.push_ari(self.conn.name, days="1")
			self.assertEqual(len(adapter.push_ari.call_args.args[1][0]["days"]), 1)
			with self.assertRaises(ValueError):
				self.cm.push_ari(self.conn.name, days=731)
		self.assertEqual(adapter.push_ari.call_count, 2)

	def test_full_sync_does_not_force_unchanged_incremental_dates_outside_its_window(self):
		future = add_days(TODAY, 20)
		self.ari._remember(self.conn.name, "availability", {"766429": {future: {"availability": 2}}})
		self.ari.enqueue_ari_change(self.conn.property, future, future, kinds="availability")
		self.ari.request_full_sync(self.conn.name)
		self.ari.flush_outbox(self.conn.name)
		self.assert_dates(1)

	def test_disabled_or_unmapped_full_sync_does_not_queue(self):
		self.conn.active = 0
		with self.assertRaises(ValueError):
			self.ari.request_full_sync(self.conn.name)
		self.conn.active = 1
		self.mappings.clear()
		with self.assertRaises(ValueError):
			self.ari.request_full_sync(self.conn.name)
		self.assertEqual(self.rows, {})
		self.frappe.enqueue.assert_not_called()

	def test_full_sync_still_forces_known_values_inside_its_window(self):
		self.ari._remember(self.conn.name, "availability", {"766429": {TODAY: {"availability": 2}}})
		self.ari.request_full_sync(self.conn.name)
		self.ari.flush_outbox(self.conn.name)
		self.assert_dates(1)

	def test_mixed_full_and_changed_incremental_rows_preserve_incremental_write(self):
		future = add_days(TODAY, 20)
		self.ari._remember(self.conn.name, "availability", {"766429": {future: {"availability": 1}}})
		self.ari.enqueue_ari_change(self.conn.property, future, future, kinds="availability")
		self.ari.request_full_sync(self.conn.name)
		self.ari.flush_outbox(self.conn.name)
		self.assertEqual([item["calendar"][0]["from"] for item in self.posts], [TODAY, future])


if __name__ == "__main__":
	unittest.main()
