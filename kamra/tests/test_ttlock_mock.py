"""Mock-only PMS entry-point tests. Synthetic identities; no sockets or secrets in output.

Runs without a bench. The fake Frappe boundary models durable rows/Password
storage; the actual PMS endpoint, policy, adapter and worker execute unchanged.
Database locking/migrations/HTTP authentication still require the bench CI gate.
"""

import importlib
import json
import secrets
import sys
import types
import unittest
from contextlib import nullcontext
from datetime import datetime, time, timedelta, timezone
from unittest.mock import Mock, patch

from kamra.ttlock_cloud import ADD, DELETE, Client, ProviderRefused, ProviderUnknown
from kamra.ttlock_policy import PinDenied, in_window, local_time, stay_window


class D(dict):
	def __getattr__(self, key):
		return self.get(key)

	def __setattr__(self, key, value):
		self[key] = value


def load_module():
	try:
		return importlib.import_module("kamra.ttlock")
	except ModuleNotFoundError as exc:
		if exc.name != "frappe":
			raise
		framework = types.ModuleType("frappe")
		framework.whitelist = lambda **kw: lambda fn: fn
		auth = types.ModuleType("kamra.authz")
		auth.assert_property_access = lambda prop: None
		auth.require_it_admin = lambda fn: fn
		auth.ADMIN = ("System Manager", "Administrator", "Hotel Admin")
		auth.require_roles = lambda *roles: (lambda fn: fn)
		with patch.dict(sys.modules, {"frappe": framework, "kamra.authz": auth}):
			return importlib.import_module("kamra.ttlock")


t = load_module()


class MemoryDoc(D):
	def get_doc_before_save(self):
		return self.get("_before")

	def reload(self):
		return self

	def as_dict(self):
		return dict(self)

	def save(self, **kwargs):
		if self.get("pin") and self.pin != "********":
			self._vault[self.name] = self.pin
		return self

	def insert(self, **kwargs):
		self.name = self.dedupe_key
		self._store[self.name] = self
		return self

	def get_password(self, field):
		return self._vault[self.name]


class MockPinTests(unittest.TestCase):
	def setUp(self):
		self.now = int(datetime(2027, 2, 1, 8, 0, tzinfo=timezone.utc).timestamp() * 1000)
		self.prop = MemoryDoc(
			name="SYNTHETIC-HOTEL",
			company="SYNTHETIC-TENANT",
			disabled=0,
			timezone="Asia/Bangkok",
			checkout_time="11:00:00",
		)
		self.res = MemoryDoc(
			name="SYNTHETIC-STAY",
			property=self.prop.name,
			guest="SYNTHETIC-GUEST",
			room="SYNTHETIC-HOTEL-101",
			status="Checked In",
			actual_check_in="2027-02-01 07:00:00",
			checked_in_by="staff@example.invalid",
			check_out_date="2027-02-02",
			flags=D(),
		)
		self.conn = MemoryDoc(
			name=self.prop.name,
			company=self.prop.company,
			property=self.prop.name,
			enabled=1,
			region="EU",
			token_expires_ms=self.now + 10000000,
			service_user="synthetic@service.kamra.local",
			mappings=[D(room=self.res.room, lock_id="900001", verified=1)],
		)
		self.states, self.vault, self.calls = {}, {}, []
		self.f = Mock()
		self.f.conf = D(kamra_ttlock_live_enabled=1)
		self.f.local = D(request=None, job=D(name="synthetic-job"))
		self.f.session = D(user="staff@example.invalid")
		self.f.utils.get_system_timezone.return_value = "UTC"
		self.f.get_roles.return_value = ["Front Desk"]
		self.f.has_permission.return_value = True
		self.f.get_doc.side_effect = self.get_doc
		self.f.get_all.side_effect = self.get_all
		self.f.db.get_value.side_effect = self.get_value
		self.f.db.exists.side_effect = self.exists
		self.f.db.sql.side_effect = self.sql
		self.f.db.set_value.side_effect = lambda dt, name, key, val: self.states[name].update({key: val})
		self.f.cache.incrby.return_value = 1
		self.f.cache.lock.side_effect = lambda *a, **kw: nullcontext()
		self.claims = dict(
			verified=True,
			company=self.prop.company,
			property=self.prop.name,
			reservation=self.res.name,
			guest=self.res.guest,
			service_user=self.conn.service_user,
			binding_ref="synthetic-binding",
			channel_ref="synthetic-verified-channel",
			expires_ms=self.now + 300000,
		)
		self.bridge = Mock()
		self.bridge.verify.side_effect = lambda **kw: self.claims.copy()
		self.bridge.resolve.side_effect = lambda **kw: self.claims.copy()
		self.bridge.deliver.return_value = True
		self.f.get_hooks.return_value = ["synthetic.bridge"]
		self.f.get_attr.return_value = lambda: self.bridge
		synthetic_proof = secrets.token_urlsafe(24)
		self.f.get_request_header.side_effect = (
			lambda key: "token " + synthetic_proof if key == "Authorization" else synthetic_proof
		)
		self.account = D(enabled=1, scopes=[t.SCOPE])
		self.user_enabled = 1
		auth = types.ModuleType("kamra.authz")
		auth.restricted_properties = lambda user=None: {self.prop.name}
		auth.assert_property_access = lambda prop: None
		auth.require_it_admin = lambda fn: fn
		auth.ADMIN = ("System Manager", "Administrator", "Hotel Admin")
		auth.require_roles = lambda *roles: (lambda fn: fn)
		services = types.ModuleType("kamra.service_accounts")
		services.account_for = lambda user=None: self.account
		services._parse = lambda value: value
		settings = types.ModuleType("kamra.settings")
		settings.get_setting = lambda *args: "ttlock"
		for p in (
			patch.object(t, "frappe", self.f),
			patch.object(t, "_now", lambda: self.now),
			patch.object(t, "assert_property_access", lambda p: None),
			patch.object(t, "_audit", Mock()),
			patch.dict(
				sys.modules,
				{"kamra.authz": auth, "kamra.service_accounts": services, "kamra.settings": settings},
			),
		):
			p.start()
			self.addCleanup(p.stop)
		self.transport = Mock()
		self.transport.post.side_effect = self.post
		client = Client("EU", secrets.token_urlsafe(16), secrets.token_urlsafe(24), self.transport)
		p = patch.object(t, "_client", lambda c: client)
		p.start()
		self.addCleanup(p.stop)

	def get_doc(self, dt, name=None):
		if isinstance(dt, dict):
			return MemoryDoc(**dt, _store=self.states, _vault=self.vault)
		return {
			"Property": {self.prop.name: self.prop},
			"Reservation": {self.res.name: self.res},
			t.CONNECTION: {self.conn.name: self.conn},
			t.STATE: self.states,
		}[dt][name]

	def get_value(self, dt, name, field):
		if dt == t.CONNECTION:
			return self.conn.name if name["property"] == self.prop.name else None
		if dt == "PMS Company":
			return 0 if name == self.prop.company else None
		if dt == "User":
			return self.user_enabled
		if dt == "Room":
			return self.prop.name if name.startswith(self.prop.name) else "OTHER"
		return None

	def exists(self, dt, value):
		if dt == "User Permission":
			return True
		if dt == t.STATE:
			return bool(self.get_all(dt, filters=value)) if isinstance(value, dict) else value in self.states
		return False

	def get_all(self, dt, filters=None, pluck=None, **kwargs):
		if dt != t.STATE:
			return []

		def matches(row):
			for key, value in (filters or {}).items():
				if isinstance(value, (tuple, list)):
					op, other = value
					if op == "not in" and row.get(key) in other:
						return False
					if op == "!=" and row.get(key) == other:
						return False
					if op == "<=" and row.get(key) > other:
						return False
					if op == "is" and other == "set" and row.get(key) in (None, ""):
						return False
				elif row.get(key) != value:
					return False
			return True

		return [r.get(pluck) if pluck else r for r in self.states.values() if matches(r)]

	def sql(self, query, values=None, **kw):
		if query.startswith("DELETE FROM `__Auth`"):
			self.vault.pop(values[1], None)
		return []

	def post(self, region, path, payload):
		# Keep only nonsecret evidence, never raw payloads in a test assertion.
		self.calls.append((path, payload["lockId"]))
		self.assertEqual(region, "EU")
		if path == ADD:
			self.assertEqual(payload["addType"], 2)
			self.assertEqual(payload["keyboardPwdType"], 3)
			self.assertTrue(str(payload["keyboardPwd"]).isdecimal())
			self.assertLess(payload["startDate"], payload["endDate"])
			return {"keyboardPwdId": len(self.calls) + 900000}
		self.assertEqual(path, DELETE)
		self.assertEqual(payload["deleteType"], 2)
		return {"errcode": 0}

	def queue(self):
		t.mark_staff_issue(self.res)
		t.on_reservation_change(self.res)
		return next(reversed(self.states.values()))

	def active(self):
		row = self.queue()
		t.process_reservation(self.res.name)
		self.assertEqual(row.status, "Active")
		return row

	def request(self, **overrides):
		self.f.session.user = self.conn.service_user
		return t.request_guest_pin_delivery(
			**dict(
				company=self.prop.company,
				property=self.prop.name,
				reservation=self.res.name,
				request_id="synthetic-request-001",
				**overrides,
			)
		)

	def test_off_by_default_never_queues_or_calls(self):
		self.f.conf.clear()
		t.mark_staff_issue(self.res)
		t.on_reservation_change(self.res)
		t.process_reservation(self.res.name)
		self.assertFalse(self.states)
		self.assertFalse(self.calls)

	def test_unauthorized_staff_cannot_provision(self):
		self.f.has_permission.return_value = False
		t.mark_staff_issue(self.res)
		t.on_reservation_change(self.res)
		self.assertFalse(self.states)

	def test_ordinary_saved_reservation_does_not_mint_access(self):
		t.on_reservation_change(self.res)
		self.assertFalse(self.states)

	def test_client_document_flag_cannot_forge_staff_entry_point(self):
		for forged in (True, 1, "staff", {"staff": True}):
			self.res.flags.ttlock_staff_issue = forged
			t.on_reservation_change(self.res)
			self.assertFalse(self.states)

	def test_disabled_user_cannot_receive_delivery_after_enqueue(self):
		row = self.active()
		self.request()
		self.user_enabled = 0
		t.process_reservation(self.res.name)
		self.assertEqual(row.delivery_status, "Denied")
		self.bridge.deliver.assert_not_called()

	def test_live_or_unknown_credentials_block_reservation_deletion(self):
		row = self.active()
		self.f.throw.side_effect = RuntimeError("blocked")
		for status in ("Active", "IssueUnknown", "RevokePending", "RevokeUnknown"):
			row.status = status
			with self.assertRaises(RuntimeError):
				t.protect_reservation_delete(self.res)
		row.status = "Revoked"
		t.protect_reservation_delete(self.res)

	def settings_module(self):
		with patch.dict(sys.modules, {"frappe": self.f}):
			module = importlib.import_module("kamra.ttlock_settings")
		p = patch.object(module, "frappe", self.f)
		p.start()
		self.addCleanup(p.stop)
		self.f.get_roles.return_value = ["System Manager"]
		self.f.throw.side_effect = RuntimeError("settings refused")
		self.conn.account_ref = "SYNTHETIC-OWNER"
		return module

	def test_settings_bind_company_room_and_confirmed_model(self):
		s = self.settings_module()
		s.validate(self.conn)
		self.conn.company = "OTHER"
		with self.assertRaises(RuntimeError):
			s.validate(self.conn)
		self.conn.company = self.prop.company
		self.conn.mappings[0].room = "OTHER-ROOM"
		with self.assertRaises(RuntimeError):
			s.validate(self.conn)
		self.conn.mappings[0].room = self.res.room
		self.conn.mappings[0].verified = 0
		with self.assertRaises(RuntimeError):
			s.validate(self.conn)

	def test_settings_duplicate_lock_and_wrong_region_refused(self):
		s = self.settings_module()
		self.conn.region = "OTHER"
		with self.assertRaises(RuntimeError):
			s.validate(self.conn)
		self.conn.region = "EU"
		self.f.db.sql.return_value = [("OTHER-CONNECTION",)]
		self.f.db.sql.side_effect = None
		with self.assertRaises(RuntimeError):
			s.validate(self.conn)

	def test_settings_mapping_identity_cannot_change_during_active_stay(self):
		s = self.settings_module()
		self.active()
		self.conn._before = MemoryDoc(**{k: v for k, v in self.conn.items() if k != "_before"})
		self.conn.service_user = "different@service.kamra.local"
		with self.assertRaises(RuntimeError):
			s.validate(self.conn)
		self.conn.service_user = self.conn._before.service_user
		self.conn.account_ref = "DIFFERENT-OWNER"
		with self.assertRaises(RuntimeError):
			s.validate(self.conn)

	def test_checkin_marker_is_after_commit_queue_only(self):
		self.queue()
		self.assertFalse(self.calls)
		self.assertTrue(self.f.enqueue.call_args.kwargs["enqueue_after_commit"])

	def test_happy_path_actual_pms_endpoint_returns_only_outcome(self):
		row = self.active()
		self.assertEqual(self.request(), {"outcome": "pending"})
		t.process_reservation(self.res.name)
		self.assertEqual(row.delivery_status, "Delivered")
		self.assertEqual(self.request(), {"outcome": "delivered"})
		self.assertEqual(self.bridge.deliver.call_count, 1)
		self.assertEqual(len(self.calls), 1)

	def test_repeated_staff_requests_do_not_duplicate_provisioning(self):
		self.queue()
		self.queue()
		t.process_reservation(self.res.name)
		t.process_reservation(self.res.name)
		self.assertEqual(len(self.states), 1)
		self.assertEqual(len(self.calls), 1)

	def test_service_cannot_mint_without_staff_state(self):
		self.assertEqual(self.request(), {"outcome": "denied"})
		self.assertFalse(self.calls)

	def test_wrong_tenant_is_denied(self):
		self.active()
		self.f.session.user = self.conn.service_user
		self.assertEqual(
			t.request_guest_pin_delivery("OTHER", self.prop.name, self.res.name, "synthetic-request-001"),
			{"outcome": "denied"},
		)
		self.bridge.verify.assert_not_called()

	def test_unverified_guest_and_wrong_bindings_denied(self):
		self.active()
		for key, bad in (
			("verified", False),
			("guest", "OTHER"),
			("property", "OTHER"),
			("company", "OTHER"),
			("reservation", "OTHER"),
			("service_user", "OTHER"),
			("channel_ref", ""),
			("expires_ms", self.now - 1),
		):
			with self.subTest(field=key):
				previous = self.claims[key]
				self.claims[key] = bad
				self.assertEqual(self.request(), {"outcome": "denied"})
				self.claims[key] = previous
		self.bridge.deliver.assert_not_called()

	def test_unassigned_and_foreign_room_denied(self):
		for room in (None, "OTHER-ROOM"):
			self.res.room = room
			self.assertEqual(self.request(), {"outcome": "denied"})

	def test_confirmed_but_not_checked_in_is_denied(self):
		self.res.status = "Confirmed"
		self.assertEqual(self.request(), {"outcome": "denied"})

	def test_missing_bridge_or_proof_denied(self):
		self.active()
		self.f.get_hooks.return_value = []
		self.assertEqual(self.request(), {"outcome": "denied"})
		self.f.get_hooks.return_value = ["synthetic.bridge"]
		self.f.get_request_header.side_effect = (
			lambda key: "token synthetic" if key == "Authorization" else None
		)
		self.assertEqual(self.request(), {"outcome": "denied"})

	def test_scope_or_service_revoked_denied(self):
		self.active()
		self.account.enabled = 0
		self.assertEqual(self.request(), {"outcome": "denied"})
		self.account.enabled = 1
		self.account.scopes = []
		self.assertEqual(self.request(), {"outcome": "denied"})

	def test_rate_limit_denied(self):
		self.active()
		self.f.cache.incrby.return_value = 61
		self.assertEqual(self.request(), {"outcome": "denied"})

	def test_delivery_rechecks_guest_channel_and_service_after_enqueue(self):
		row = self.active()
		self.request()
		self.account.enabled = 0
		t.process_reservation(self.res.name)
		self.assertEqual(row.delivery_status, "Denied")
		self.bridge.deliver.assert_not_called()

	def test_delivery_failure_is_not_blindly_retried(self):
		row = self.active()
		self.request()
		self.bridge.deliver.side_effect = TimeoutError()
		t.process_reservation(self.res.name)
		t.process_reservation(self.res.name)
		self.assertEqual(row.delivery_status, "Unknown")
		self.assertEqual(self.bridge.deliver.call_count, 1)
		self.assertEqual(self.request(), {"outcome": "needs_staff"})

	def test_checkout_cancel_and_undo_revoke(self):
		for status in ("Checked Out", "Cancelled", "Confirmed"):
			with self.subTest(status=status):
				self.res.status = "Checked In"
				row = self.active()
				self.res.status = status
				self.res.flags.clear()
				t.on_reservation_change(self.res)
				t.process_reservation(self.res.name)
				self.assertEqual(row.status, "Revoked")
				self.assertNotIn(row.name, self.vault)
				self.states.clear()

	def test_room_move_revokes_before_replacement(self):
		old = self.active()
		self.res.room = self.prop.name + "-102"
		self.conn.mappings.append(D(room=self.res.room, lock_id="900002", verified=1))
		new = self.queue()
		t.process_reservation(self.res.name)
		self.assertEqual(old.status, "Revoked")
		self.assertEqual(new.status, "Active")
		self.assertEqual([c[0] for c in self.calls], [ADD, DELETE, ADD])

	def test_revocation_failure_blocks_replacement_and_never_claims_success(self):
		old = self.active()
		self.res.room = self.prop.name + "-102"
		self.conn.mappings.append(D(room=self.res.room, lock_id="900002", verified=1))
		new = self.queue()
		self.transport.post.side_effect = TimeoutError()
		t.process_reservation(self.res.name)
		t.process_reservation(self.res.name)
		self.assertEqual(old.status, "RevokeUnknown")
		self.assertEqual(new.status, "Queued")
		self.assertEqual(self.transport.post.call_count, 2)

	def test_unknown_add_never_reissued(self):
		row = self.queue()
		self.transport.post.side_effect = TimeoutError()
		t.process_reservation(self.res.name)
		t.process_reservation(self.res.name)
		self.assertEqual(row.status, "IssueUnknown")
		self.assertEqual(self.transport.post.call_count, 1)

	def test_unknown_issue_erases_expired_local_secret_without_claiming_revoke(self):
		row = self.queue()
		self.transport.post.side_effect = TimeoutError()
		t.process_reservation(self.res.name)
		self.now = int(row.end_ms)
		t.process_reservation(self.res.name)
		self.assertEqual(row.status, "IssueUnknown")
		self.assertNotIn(row.name, self.vault)
		self.assertEqual(self.transport.post.call_count, 1)

	def test_crashed_adding_or_revoking_needs_reconciliation(self):
		row = self.queue()
		row.status = "Adding"
		t.process_reservation(self.res.name)
		self.assertEqual(row.status, "IssueUnknown")
		self.assertFalse(self.calls)

	def test_expiry_blocks_delivery_and_erases_local_pin(self):
		row = self.active()
		self.now = int(row.end_ms)
		self.assertEqual(self.request(), {"outcome": "denied"})
		t.process_reservation(self.res.name)
		self.assertEqual(row.status, "Expired")
		self.assertNotIn(row.name, self.vault)

	def test_paused_worker_erases_expired_pin_and_preserves_all_outcomes(self):
		row = self.active()
		self.now = int(row.end_ms)
		self.f.conf.kamra_ttlock_live_enabled = 0
		self.transport.post.reset_mock()
		self.f.get_doc.reset_mock()
		with patch.object(t, "_client") as client, patch.object(t, "_bridge") as bridge:
			for status in (
				"Active",
				"Queued",
				"Adding",
				"Revoking",
				"IssueUnknown",
				"RevokeUnknown",
				"RevokePending",
			):
				for delivery in ("Requested", "Sending", "Unknown"):
					row.status, row.delivery_status = status, delivery
					row.pin = secrets.token_urlsafe(24)
					row.save()
					t.process_reservation(self.res.name)
					self.assertNotIn(row.name, self.vault)
					self.assertEqual((row.status, row.delivery_status), (status, delivery))
			client.assert_not_called()
			bridge.assert_not_called()
		self.transport.post.assert_not_called()
		self.bridge.deliver.assert_not_called()
		self.assertFalse(any(c.args[0] == t.CONNECTION for c in self.f.get_doc.call_args_list))
		self.f.cache.lock.assert_called_with(
			"kamra:ttlock:stay:" + t.identity(self.res.name), timeout=120, blocking_timeout=1
		)
		self.assertTrue(any("FOR UPDATE" in c.args[0] for c in self.f.db.sql.call_args_list))
		self.assertTrue(self.f.db.commit.called)

	def test_paused_worker_leaves_unexpired_records_untouched(self):
		row = self.active()
		self.now = int(row.end_ms) - 1
		self.transport.post.reset_mock()
		self.f.db.commit.reset_mock()
		for flag in (None, False, 0, "0"):
			self.f.conf.kamra_ttlock_live_enabled = flag
			for status in ("Active", "Queued", "Adding", "Revoking", "IssueUnknown", "RevokeUnknown"):
				row.status, row.delivery_status, row.revocation_requested = status, "Sending", 1
				t.process_reservation(self.res.name)
				self.assertIn(row.name, self.vault)
				self.assertEqual(
					(row.status, row.delivery_status, row.revocation_requested), (status, "Sending", 1)
				)
		self.f.db.commit.assert_not_called()
		self.transport.post.assert_not_called()
		self.bridge.deliver.assert_not_called()

	def test_paused_sweep_queues_only_expired_nonterminal_local_pins(self):
		row = self.active()
		self.now = int(row.end_ms)
		for suffix, changes in (
			("future", {"end_ms": self.now + 1}),
			("erased", {"pin": ""}),
			("terminal", {"status": "Expired"}),
		):
			other = MemoryDoc(**dict(row))
			other.update(name=row.name + suffix, reservation="SYNTHETIC-" + suffix, **changes)
			self.states[other.name] = other
		self.f.conf.clear()
		self.f.enqueue.reset_mock()
		self.transport.post.reset_mock()
		t.sweep()
		self.f.enqueue.assert_called_once_with(
			"kamra.ttlock.process_reservation",
			reservation=self.res.name,
			queue="short",
			enqueue_after_commit=True,
		)
		self.transport.post.assert_not_called()
		self.bridge.deliver.assert_not_called()

	def test_connection_disable_revokes_only_after_global_pause_is_lifted(self):
		row = self.active()
		row.delivery_status = "Requested"
		self.conn.enabled = 0
		self.f.conf.kamra_ttlock_live_enabled = 0
		self.transport.post.reset_mock()
		t.process_reservation(self.res.name)
		self.assertEqual(row.status, "Active")
		self.assertIn(row.name, self.vault)
		self.transport.post.assert_not_called()
		self.f.conf.kamra_ttlock_live_enabled = 1
		self.f.enqueue.reset_mock()
		t.sweep()
		self.assertTrue(self.f.enqueue.called)
		t.process_reservation(self.res.name)
		self.assertEqual(row.status, "Revoked")
		self.assertNotIn(row.name, self.vault)
		self.assertEqual(self.calls[-1][0], DELETE)
		self.bridge.deliver.assert_not_called()

	def test_paused_cleanup_requires_worker_context_and_stay_lock(self):
		row = self.active()
		self.now = int(row.end_ms)
		self.f.conf.clear()
		self.f.db.commit.reset_mock()
		self.f.local.request = D(method="POST")
		t.process_reservation(self.res.name)
		self.f.local.request, self.f.local.job = None, None
		t.process_reservation(self.res.name)
		self.f.local.job = D(name="synthetic-job")
		self.f.cache.lock.side_effect = TimeoutError()
		t.process_reservation(self.res.name)
		self.assertIn(row.name, self.vault)
		self.f.db.commit.assert_not_called()
		self.f.db.rollback.assert_called_once()

	def test_paused_worker_stays_local_if_flag_changes_during_the_run(self):
		row = self.active()
		self.now = int(row.end_ms)
		self.f.conf.clear()

		def lock_and_resume(reservation):
			self.f.conf.kamra_ttlock_live_enabled = 1
			return self.res

		with (
			patch.object(t, "_reservation_lock", side_effect=lock_and_resume),
			patch.object(t, "_client") as client,
			patch.object(t, "_bridge") as bridge,
		):
			t.process_reservation(self.res.name)
			client.assert_not_called()
			bridge.assert_not_called()
		self.assertNotIn(row.name, self.vault)
		self.assertEqual(row.status, "Active")

	def test_checkout_before_queued_issue_never_provisions(self):
		row = self.queue()
		self.res.status = "Checked Out"
		t.process_reservation(self.res.name)
		self.assertEqual(row.status, "Cancelled")
		self.assertFalse(self.calls)

	def test_network_errors_and_provider_messages_are_redacted(self):
		marker = secrets.token_urlsafe(20)
		client = Client("EU", marker, marker, Mock(post=Mock(return_value={"errcode": -1, "errmsg": marker})))
		with self.assertRaises(ProviderRefused) as caught:
			client.delete(900001, 900002, self.now)
		self.assertNotIn(marker, str(caught.exception))
		self.assertNotIn(marker, repr(client))

	def test_worker_cannot_be_invoked_in_http_context(self):
		row = self.queue()
		self.f.local.request = D(method="POST")
		t.process_reservation(self.res.name)
		self.assertEqual(row.status, "Queued")
		self.assertFalse(self.calls)

	def test_changed_delivery_channel_cannot_claim_previous_delivery(self):
		self.active()
		self.request()
		t.process_reservation(self.res.name)
		self.claims["channel_ref"] = "another-verified-channel"
		self.assertEqual(self.request(), {"outcome": "denied"})

	def test_queue_failure_rolls_back_delivery_intent(self):
		self.active()
		self.f.enqueue.side_effect = RuntimeError()
		self.assertEqual(self.request(), {"outcome": "denied"})
		self.f.db.rollback.assert_called_with(save_point="ttlock_delivery_request")

	def test_validity_change_replaces_only_after_revoke(self):
		old = self.active()
		self.res.planned_check_out_time = "16:00:00"
		new = self.queue()
		t.process_reservation(self.res.name)
		self.assertEqual(old.status, "Revoked")
		self.assertEqual(new.status, "Active")
		self.assertEqual([c[0] for c in self.calls], [ADD, DELETE, ADD])

	def test_string_zero_does_not_enable_provider(self):
		self.f.conf.kamra_ttlock_live_enabled = "0"
		t.mark_staff_issue(self.res)
		t.on_reservation_change(self.res)
		self.assertFalse(self.states)

	def test_staff_reset_revokes_old_and_issues_new_generation(self):
		old = self.active()
		res = t.staff_reset_guest_pin(self.prop.name, self.res.name)
		self.assertEqual(res, {"ok": True, "status": "Queued", "generation": 1})
		self.assertEqual(old.revocation_requested, 1)
		t.process_reservation(self.res.name)
		self.assertEqual(old.status, "Revoked")
		new_rows = [r for r in self.states.values() if r.name != old.name]
		self.assertEqual(len(new_rows), 1)
		self.assertEqual(new_rows[0].status, "Active")
		self.assertEqual(new_rows[0].generation, 1)
		self.assertEqual([c[0] for c in self.calls], [ADD, DELETE, ADD])

	def test_guest_pin_reset_via_verified_bridge_revokes_issues_and_delivers(self):
		old = self.active()
		self.f.session.user = self.conn.service_user
		self.headers = {"Authorization": "token k:s", "X-Kamra-Guest-Proof": "opaque-verified-proof"}
		out = t.request_guest_pin_reset(
			self.prop.company, self.prop.name, self.res.name, "reset-req-00000001"
		)
		self.assertEqual(out, {"outcome": "pending"})
		# Idempotent repeat with same request_id
		self.assertEqual(
			t.request_guest_pin_reset(
				self.prop.company, self.prop.name, self.res.name, "reset-req-00000001"
			),
			{"outcome": "pending"},
		)
		t.process_reservation(self.res.name)
		self.assertEqual(old.status, "Revoked")
		new_rows = [r for r in self.states.values() if r.name != old.name]
		self.assertEqual(len(new_rows), 1)
		self.assertEqual(new_rows[0].status, "Active")
		self.assertEqual(new_rows[0].delivery_status, "Delivered")
		self.assertEqual(self.bridge.deliver.call_count, 1)
		self.assertEqual(
			t.request_guest_pin_reset(
				self.prop.company, self.prop.name, self.res.name, "reset-req-00000001"
			),
			{"outcome": "delivered"},
		)
		# Subsequent delivery lookup finds latest generation
		self.assertEqual(self.request(), {"outcome": "delivered"})

	def test_guest_pin_reset_requires_prior_staff_pin_and_blocks_unknown_state(self):
		self.f.session.user = self.conn.service_user
		self.headers = {"Authorization": "token k:s", "X-Kamra-Guest-Proof": "opaque-verified-proof"}
		self.assertEqual(
			t.request_guest_pin_reset(
				self.prop.company, self.prop.name, self.res.name, "reset-req-00000002"
			),
			{"outcome": "denied"},
		)
		self.f.session.user = "desk@hotel.test"
		old = self.active()
		old.status = "IssueUnknown"
		self.f.session.user = self.conn.service_user
		self.assertEqual(
			t.request_guest_pin_reset(
				self.prop.company, self.prop.name, self.res.name, "reset-req-00000003"
			),
			{"outcome": "needs_staff"},
		)

	def test_expired_token_refreshes_when_client_secret_and_refresh_token_present(self):
		from kamra.ttlock_cloud import OAUTH_TOKEN, refresh_access_token

		transport = Mock()
		transport.post.return_value = {
			"access_token": "synthetic-new-token",
			"refresh_token": "synthetic-new-refresh",
			"expires_in": 3600,
		}
		refreshed = refresh_access_token(
			"EU", "synthetic-client-id", "synthetic-client-secret", "synthetic-refresh-token", transport, self.now
		)
		self.assertEqual(refreshed["access_token"], "synthetic-new-token")
		self.assertEqual(refreshed["refresh_token"], "synthetic-new-refresh")
		self.assertEqual(refreshed["token_expires_ms"], self.now + 3600000)
		self.assertEqual(transport.post.call_args[0][1], OAUTH_TOKEN)


	def test_tthotel_connection_is_a_valid_region(self):
		s = self.settings_module()
		self.conn.region = "TTHOTEL-EU"
		s.validate(self.conn)

	def test_unknown_region_is_refused_by_validation(self):
		s = self.settings_module()
		self.conn.region = "CN"
		with self.assertRaises(RuntimeError):
			s.validate(self.conn)


class WindowTests(unittest.TestCase):
	def test_frappe_time_values_preserve_morning_and_midnight_checkout(self):
		res = dict(
			status="Checked In",
			guest="G",
			room="R",
			checked_in_by="S",
			actual_check_in="2027-02-01 20:00:00",
			check_out_date="2027-02-02",
		)
		prop = dict(company="C", timezone="UTC", checkout_time=timedelta(hours=11))
		for hour in (0, 9):
			for value in (timedelta(hours=hour), time(hour), f"{hour:02}:00:00"):
				res["planned_check_out_time"] = value
				_, end = stay_window(res, prop, "UTC")
				self.assertEqual(datetime.fromtimestamp(end / 1000, timezone.utc).hour, hour)
		res["planned_check_out_time"] = None
		_, end = stay_window(res, prop, "UTC")
		self.assertEqual(datetime.fromtimestamp(end / 1000, timezone.utc).hour, 11)

	def test_out_of_day_database_time_is_rejected(self):
		res = dict(
			status="Checked In",
			guest="G",
			room="R",
			checked_in_by="S",
			actual_check_in="2027-02-01 20:00:00",
			check_out_date="2027-02-02",
		)
		for value in (timedelta(hours=-1), timedelta(days=1)):
			with self.assertRaises(PinDenied):
				stay_window(res, dict(company="C", timezone="UTC", checkout_time=value), "UTC")

	def test_day_use_and_late_checkout_use_planned_time(self):
		res = dict(
			status="Checked In",
			guest="G",
			room="R",
			checked_in_by="S",
			actual_check_in="2027-02-01 03:20:20",
			check_out_date="2027-02-01",
			planned_check_out_time="18:30:00",
		)
		start, end = stay_window(
			res, dict(company="C", timezone="Asia/Bangkok", checkout_time="11:00:00"), "UTC"
		)
		self.assertEqual(datetime.fromtimestamp(start / 1000, timezone.utc).minute, 21)
		self.assertEqual(datetime.fromtimestamp(end / 1000, timezone.utc).hour, 11)
		self.assertEqual(datetime.fromtimestamp(end / 1000, timezone.utc).minute, 30)

	def test_dst_ambiguity_and_gap_fail_closed(self):
		for value in ("2027-03-14 02:30:00", "2027-11-07 01:30:00"):
			with self.assertRaises(PinDenied):
				local_time(value, "America/New_York")

	def test_start_inclusive_end_exclusive(self):
		in_window(10, 20, 10)
		for now in (9, 20):
			with self.assertRaises(PinDenied):
				in_window(10, 20, now)


if __name__ == "__main__":
	unittest.main()


class LockRecordCallbackTests(unittest.TestCase):
	def setUp(self):
		self.f = Mock()
		self.f.form_dict = {}
		self.f.response = {}
		self.f.ValidationError = type("ValidationError", (Exception,), {})
		self.f.throw.side_effect = lambda msg, exc=None: (_ for _ in ()).throw((exc or Exception)(msg))
		self.owners = [dict(property="SYNTHETIC-HOTEL", company="SYNTHETIC-TENANT")]
		self.f.db.sql.side_effect = lambda q, v=None, **kw: self.owners
		self.savings = Mock()
		for p in (
			patch.object(t, "frappe", self.f),
			patch.dict(sys.modules, {"kamra.savings": types.SimpleNamespace(log_action=self.savings)}),
		):
			p.start()
			self.addCleanup(p.stop)

	def post(self, lock_id="163377", records=None, notify="1"):
		self.f.form_dict = {
			"notifyType": notify,
			"lockId": lock_id,
			"lockMac": "AA:BB:CC:DD:EE:FF",
			"records": json.dumps(records if records is not None else [
				{"recordType": 1, "success": 1, "username": "SYNTHETIC-USER", "keyboardPwd": "12345678",
				 "lockDate": 1625025703000, "serverDate": 1628522539000, "electricQuantity": 85},
				{"recordType": 1, "success": 0, "username": "SYNTHETIC-USER-2", "keyboardPwd": "87654321"},
			]),
		}
		t.lock_record_callback()
		return self.f.response

	def test_acknowledges_with_raw_success_and_logs_only_aggregates(self):
		resp = self.post()
		self.assertEqual(resp["filecontent"], b"success")
		self.assertEqual(resp["type"], "binary")
		self.savings.assert_called_once()
		kwargs = self.savings.call_args.kwargs
		self.assertEqual(kwargs["rationale"], "records=2 success=1")
		self.assertEqual(self.savings.call_args.args[2], "SYNTHETIC-HOTEL")
		logged = repr(self.savings.call_args)
		for secret in ("SYNTHETIC-USER", "12345678", "87654321", "AA:BB:CC"):
			self.assertNotIn(secret, logged)
		self.f.db.commit.assert_called()

	def test_non_record_notification_is_acknowledged_without_effect(self):
		self.assertEqual(self.post(notify="2")["filecontent"], b"success")
		self.savings.assert_not_called()

	def test_unknown_lock_is_acknowledged_and_audited_without_property(self):
		self.owners = []
		self.assertEqual(self.post(lock_id="999")["filecontent"], b"success")
		self.assertIsNone(self.savings.call_args.args[2])
		self.assertEqual(self.savings.call_args.kwargs["rationale"], "unknown_lock")

	def test_ambiguous_lock_binding_is_treated_as_unknown(self):
		self.owners = [dict(property="A", company="C"), dict(property="B", company="C")]
		self.assertEqual(self.post()["filecontent"], b"success")
		self.assertEqual(self.savings.call_args.kwargs["rationale"], "unknown_lock")

	def test_malformed_lock_id_or_records_are_refused(self):
		for kwargs in (
			dict(lock_id="0"),
			dict(lock_id="12x"),
			dict(lock_id="9" * 19),
			dict(records=[{}] * (t.LOCK_RECORD_MAX + 1)),
		):
			with self.subTest(kwargs=kwargs), self.assertRaises(Exception):
				self.post(**kwargs)
		self.f.form_dict = {"notifyType": "1", "lockId": "163377", "records": "{not json"}
		with self.assertRaises(Exception):
			t.lock_record_callback()
		self.savings.assert_not_called()

	def test_callback_lookup_covers_both_integration_regions(self):
		self.post()
		query = self.f.db.sql.call_args.args[0]
		self.assertIn("'EU', 'TTHOTEL-EU'", query)


class RegionHostTests(unittest.TestCase):
	def setUp(self):
		self.requests = Mock()
		self.requests.RequestException = type("RequestException", (Exception,), {})
		self.response = Mock(status_code=200, content=b"{}")
		self.response.json.return_value = {"keyboardPwdId": 7}
		self.requests.post.return_value = self.response
		self.frappe = Mock()
		self.frappe.conf = D(kamra_ttlock_live_enabled=1)
		from kamra import ttlock_cloud

		self.cloud = ttlock_cloud
		patcher = patch.dict(sys.modules, {"frappe": self.frappe, "requests": self.requests})
		patcher.start()
		self.addCleanup(patcher.stop)

	def test_ttlock_app_region_uses_ttlock_host(self):
		self.cloud.HttpTransport().post("EU", ADD, {"clientId": "c"})
		self.assertEqual(self.requests.post.call_args.args[0], "https://euapi.ttlock.com" + ADD)

	def test_tthotel_region_uses_sciener_host_and_same_token_path(self):
		self.cloud.HttpTransport().post("TTHOTEL-EU", self.cloud.OAUTH_TOKEN, {"clientId": "c"})
		self.assertEqual(
			self.requests.post.call_args.args[0], "https://euapi.sciener.com" + self.cloud.OAUTH_TOKEN
		)

	def test_unknown_region_is_refused_before_any_request(self):
		with self.assertRaises(ProviderRefused):
			self.cloud.HttpTransport().post("OTHER", ADD, {})
		self.requests.post.assert_not_called()

	def test_regions_are_exactly_the_reviewed_hosts(self):
		self.assertEqual(set(self.cloud.REGIONS), {"EU", "TTHOTEL-EU"})
		self.assertTrue(all(h.startswith("https://") for h in self.cloud.HOSTS.values()))
