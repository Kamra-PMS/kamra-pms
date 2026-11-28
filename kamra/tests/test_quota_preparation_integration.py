"""Installed preparation-only contracts on one explicitly disposable CI site.

No source gate is opened. Only provider transport/mail/jobs are fake; native
ORM/API, real SQL locks, raw/SIU availability and canonical ingress execute.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

SITE = "test_quota_preparation.test"


class QuotaPreparationIntegrationTest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		# Frappe seeds and commits test records in its superclass. Refuse the
		# target before even that framework-level fixture setup can run.
		if (os.environ.get("KAMRA_QUOTA_PREPARATION_TEST_SITE") != SITE
				or getattr(frappe.local, "site", None) != SITE or not frappe.conf.get("allow_tests")):
			raise RuntimeError("Use only the explicitly opted-in disposable quota preparation site")
		super().setUpClass()

	def setUp(self):
		if (os.environ.get("KAMRA_QUOTA_PREPARATION_TEST_SITE") != SITE
				or frappe.local.site != SITE or not frappe.conf.get("allow_tests")):
			raise RuntimeError("Use only the explicitly opted-in disposable quota preparation site")
		super().setUp()
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- disposable synthetic test fixture
		self.site, self.sites_path = frappe.local.site, frappe.local.sites_path
		self.code = "TEST-QP-" + frappe.generate_hash(length=10).upper()
		self.hotel = self.company = self.publish = self.inbound = None
		self.enterContext(patch("requests.sessions.Session.request", side_effect=AssertionError("Real HTTP forbidden")))
		self.enterContext(patch("frappe.sendmail", side_effect=AssertionError("Mail forbidden")))
		self.enterContext(patch("frappe.enqueue", return_value=None))
		self.addCleanup(self._cleanup_fixture)
		self.company = frappe.get_doc({"doctype": "PMS Company", "company_code": self.code,
			"company_name": self.code}).insert().name
		self.hotel = frappe.get_doc({"doctype": "Property", "property_name": self.code,
			"company": self.company, "country": "Thailand", "currency": "THB",
			"timezone": "Asia/Bangkok", "gst_mode": "Fixed", "overbooking_pct": 0,
			"security_deposit_amount": 0}).insert().name
		self.room_type = frappe.get_doc({"doctype": "Room Type", "property": self.hotel,
			"room_type_code": "QP", "room_type_name": "Synthetic preparation",
			"base_price": 1000, "base_occupancy": 2, "adults_capacity": 2,
			"max_total_occupants": 2, "tax_percent": 0}).insert().name
		self.rooms = [frappe.get_doc({"doctype": "Room", "property": self.hotel,
			"room_type": self.room_type, "room_number": "QP-" + str(i)}).insert().name for i in range(4)]
		self.guest = frappe.get_doc({"doctype": "Guest", "first_name": "Synthetic",
			"last_name": self.code}).insert().name
		self.publish = frappe.get_doc({"doctype": "Channel Manager Connection", "property": self.hotel,
			"provider": "STAAH", "external_property_id": "synthetic-publisher", "active": 1,
			"ari_batch_seconds": 0, "sync_days": 1}).insert().name
		self.inbound = frappe.get_doc({"doctype": "Channel Manager Connection", "property": self.hotel,
			"company": self.company, "provider": "Beds24", "external_property_id": "900001",
			"active": 1, "beds24_inbound_enabled": 1, "beds24_currency": "THB",
			"beds24_timezone": "Asia/Bangkok", "api_key": "SYNTHETIC-READONLY-NOT-A-CREDENTIAL"}).insert().name
		for connection, external in ((self.publish, "SYNTH-ROOM"), (self.inbound, "900002")):
			frappe.get_doc({"doctype": "Channel Room Mapping", "connection": connection,
				"room_type": self.room_type, "external_room_id": external}).insert()
		self.start, self.end = str(add_days(nowdate(), 20)), str(add_days(nowdate(), 22))

	def _cleanup_fixture(self):
		frappe.db.rollback()
		if not self.hotel:
			return
		guests = set(frappe.get_all("Reservation", filters={"property": self.hotel}, pluck="guest"))
		guests.add(getattr(self, "guest", None))
		connections = [n for n in (self.publish, self.inbound) if n]
		if connections:
			frappe.db.delete("__Auth", {"doctype": "Channel Manager Connection", "name": ("in", connections)})
			for name in connections:
				frappe.clear_document_cache("Channel Manager Connection", name)
		for dt in ("Beds24 Booking Inbox", "Beds24 Booking State", "Beds24 Poll State", "Beds24 DEV Snapshot",
			"Channel ARI Outbox", "Channel ARI State", "Channel Room Mapping"):
			if connections:
				frappe.db.delete(dt, {"connection": ("in", connections)})
		units = frappe.get_all("Sellable Unit", filters={"property": self.hotel}, pluck="name")
		if units:
			frappe.db.delete("Sellable Unit Room", {"parent": ("in", units)})
		policies = frappe.get_all("Nightly Sales Policy", filters={"property": self.hotel}, pluck="name")
		if policies:
			for dt in ("Nightly Sales Type Quota", "Nightly Sales Override"):
				frappe.db.delete(dt, {"parent": ("in", policies)})
		reservations = frappe.get_all("Reservation", filters={"property": self.hotel}, pluck="name")
		if reservations:
			for dt in ("Stay Occupant", "Stay Addon", "Reservation Night Rate", "Stay Instruction"):
				frappe.db.delete(dt, {"parent": ("in", reservations)})
		for dt in ("Reservation", "Nightly Sales Policy", "Sellable Unit", "Channel Manager Connection",
			"Room", "Room Type", "Property Setting", "Kamra Notification", "Agent Action Log"):
			frappe.db.delete(dt, {"property": self.hotel})
		frappe.db.delete("Property", {"name": self.hotel})
		for guest in guests - {None, ""}:
			frappe.db.delete("Guest", {"name": guest})
		if self.company:
			frappe.db.delete("PMS Company", {"name": self.company})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- remove only this module's committed synthetic fixtures
		frappe.clear_document_cache("Property", self.hotel)

	def _policy(self):
		return frappe.get_doc({"doctype": "Nightly Sales Policy", "property": self.hotel,
			"enabled": 0, "global_limit": 0}).insert()

	def _reservation(self):
		return frappe.get_doc({"doctype": "Reservation", "property": self.hotel,
			"room_type": self.room_type, "guest": self.guest, "check_in_date": self.start,
			"check_out_date": self.end, "adults": 2, "children": 0, "status": "Confirmed"}).insert()

	def _transaction(self, operation):
		frappe.init(site=self.site, sites_path=self.sites_path, force=True)
		try:
			frappe.connect()
			frappe.local.lang = "en"
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- independent disposable synthetic connection
			frappe.local.job = {"job_name": "synthetic-quota-preparation"}
			frappe.db.sql("SET SESSION innodb_lock_wait_timeout = 10")
			out = operation()
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- one independent synthetic acceptance transaction
			return out
		finally:
			if frappe.db:
				frappe.db.rollback()
			frappe.destroy()

	def test_activation_is_closed_through_native_orm_flags_and_generic_api(self):
		from frappe import client
		policy = self._policy()
		for operation in ("insert", "save", "flagged-save", "api-set", "api-save"):
			with self.subTest(operation=operation):
				frappe.db.savepoint("closed_activation")
				try:
					with self.assertRaisesRegex(frappe.ValidationError, "activation is closed"):
						if operation == "insert":
							doc = frappe.get_doc({"doctype": "Nightly Sales Policy", "property": self.hotel,
								"enabled": 1, "global_limit": 1})
							doc.flags.ignore_validate = True
							doc.insert()
						elif operation == "api-set":
							client.set_value("Nightly Sales Policy", policy.name, "enabled", 1)
						elif operation == "api-save":
							doc = frappe.get_doc("Nightly Sales Policy", policy.name).as_dict()
							doc["enabled"], doc["flags"] = 1, {"ignore_validate": True}
							client.save(doc)
						else:
							doc = frappe.get_doc("Nightly Sales Policy", policy.name)
							doc.enabled = 1
							doc.flags.ignore_validate = operation == "flagged-save"
							doc.save()
				finally:
					frappe.db.rollback(save_point="closed_activation")
				self.assertEqual(frappe.db.get_value("Nightly Sales Policy", policy.name, "enabled"), 0)

	def test_corrupt_on_and_malformed_policy_refuse_migration_and_publication(self):
		from kamra import nightly_quota, channel_manager
		policy = self._policy()
		provider = SimpleNamespace(push_ari=Mock())
		try:
			for value in (1, 2):
				with self.subTest(value=value):
					# Deliberate corruption only in this disposable fixture. This
					# never executes an enabled engine or claims ON readiness.
					frappe.db.set_value("Nightly Sales Policy", policy.name, "enabled", value)
					with self.assertRaises(nightly_quota.math.QuotaError):
						nightly_quota.assert_preparation_migration_safe()
					with patch.object(channel_manager, "provider_for", return_value=provider):
						with self.assertRaises(nightly_quota.math.QuotaError):
							channel_manager.push_ari(self.publish, days=1)
					provider.push_ari.assert_not_called()
		finally:
			frappe.db.set_value("Nightly Sales Policy", policy.name, "enabled", 0)

	def test_duplicate_policy_is_prevented_by_real_schema(self):
		policy = self._policy()
		self.assertTrue(frappe.get_meta("Nightly Sales Policy").get_field("property").unique)
		indexes = frappe.db.sql("SHOW INDEX FROM `tabNightly Sales Policy`", as_dict=True)
		self.assertTrue(any(row["Column_name"] == "property" and not row["Non_unique"] for row in indexes))
		frappe.db.savepoint("duplicate_policy")
		try:
			with self.assertRaises((frappe.DuplicateEntryError, frappe.UniqueValidationError)):
				frappe.get_doc({"doctype": "Nightly Sales Policy", "name": "SYNTHETIC-DUPLICATE",
					"property": self.hotel, "enabled": 0, "global_limit": 0}).insert()
		finally:
			frappe.db.rollback(save_point="duplicate_policy")
		self.assertEqual(frappe.db.count("Nightly Sales Policy", {"property": self.hotel}), 1)
		# Corrupted duplicate-row decoding/before-network refusal is covered
		# by synthetic storage tests; no schema constraint is dropped here.

	def test_live_disable_and_delete_protections_survive_ignore_validate(self):
		policy = self._policy()
		self._reservation()
		frappe.db.set_value("Nightly Sales Policy", policy.name, "enabled", 1)
		try:
			doc = frappe.get_doc("Nightly Sales Policy", policy.name)
			doc.enabled, doc.flags.ignore_validate = 0, True
			with self.assertRaisesRegex(frappe.ValidationError, "live_inventory_prevents_policy_disable"):
				doc.save()
			with self.assertRaises(frappe.ValidationError):
				frappe.delete_doc("Nightly Sales Policy", policy.name)
			self.assertEqual(frappe.db.get_value("Nightly Sales Policy", policy.name, "enabled"), 1)
		finally:
			frappe.db.set_value("Nightly Sales Policy", policy.name, "enabled", 0)

	def _publication_race(self, *, disabled, siu, outbox):
		from kamra import beds24_bookings, channel_manager, channel_ari, channels
		from kamra.channels import beds24
		if disabled:
			self._policy()
		# Select the actual raw versus actual SIU payload route explicitly.
		units = frappe.get_all("Sellable Unit", filters={"property": self.hotel}, pluck="name")
		if units:
			frappe.db.delete("Sellable Unit Room", {"parent": ("in", units)})
			frappe.db.delete("Sellable Unit", {"property": self.hotel})
		if siu:
			for index, room in enumerate(self.rooms):
				frappe.get_doc({"doctype": "Sellable Unit", "property": self.hotel,
					"unit_name": "QP-" + str(index), "room_type": self.room_type,
					"unit_kind": "individual", "is_active": 1,
					"competition_group": self.code + str(index),
					"physical_rooms": [{"room": room}]}).insert()
		beds24_bookings.queue_ids(frappe.get_doc("Channel Manager Connection", self.inbound), [900003])
		inbox = beds24_bookings._key(self.inbound, 900003)
		if outbox:
			channel_ari._queue(self.publish, self.hotel, self.start, self.start, "availability", "Synthetic closed gate", True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- publish only disposable fixtures to independent native connections
		entered, release = Event(), Event()
		payloads = []

		def paused(*args, **kwargs):
			payloads.append(args)
			entered.set()
			if not release.wait(timeout=20):
				raise AssertionError("Fake provider was not released")
			return {"task_ids": [], "accepted": args[2], "rejected": []} if outbox else (True, "Synthetic accepted")

		provider = SimpleNamespace(**({"push_ari_changes": paused} if outbox else {"push_ari": paused}))
		original_provider_for = channels.provider_for
		def provider_for(name):
			return provider if name == "STAAH" else original_provider_for(name)
		booking = {"id": 900003, "propertyId": 900001, "roomId": 900002, "roomQty": 1,
			"status": "confirmed", "arrival": self.start, "departure": self.end,
			"numAdult": 2, "numChild": 0, "price": 2000, "channel": "agoda",
			"firstName": "Synthetic", "lastName": self.code, "modifiedTime": "2026-11-26T10:00:00Z"}
		response = SimpleNamespace(status_code=200, headers={}, json=lambda: {
			"success": True, "data": [booking], "pages": {"nextPageExists": False}})
		with patch.object(channels, "provider_for", side_effect=provider_for), \
			patch.object(channel_manager, "provider_for", side_effect=provider_for), \
			patch.object(beds24.Client, "_http", return_value=response), \
			ThreadPoolExecutor(max_workers=2) as pool:
			publish = pool.submit(self._transaction, lambda: channel_ari.flush_outbox(self.publish)
				if outbox else channel_manager.push_ari(self.publish, days=1))
			try:
				self.assertTrue(entered.wait(timeout=15), "Actual publisher never reached fake transport")
				reservation = pool.submit(self._transaction, lambda: self._reservation().name).result(timeout=8)
				self.assertTrue(reservation)
				result = pool.submit(self._transaction, lambda: beds24_bookings.process_inbox(inbox)).result(timeout=8)
				self.assertEqual(result["status"], "Applied", result)
			finally:
				release.set()
			published = publish.result(timeout=15)
		self.assertTrue(payloads)
		self.assertTrue(published)
		frappe.db.rollback()  # release the main thread's old read snapshot
		self.assertEqual(frappe.db.count("Beds24 Booking State", {"connection": self.inbound}), 1)
		self.assertEqual(frappe.db.count("Reservation", {"property": self.hotel}), 2)

	def test_absent_policy_raw_direct_publication_allows_admission_and_ingress(self):
		self._publication_race(disabled=False, siu=False, outbox=False)

	def test_disabled_policy_siu_direct_publication_allows_admission_and_ingress(self):
		self._publication_race(disabled=True, siu=True, outbox=False)

	def test_disabled_policy_raw_outbox_allows_admission_and_ingress(self):
		self._publication_race(disabled=True, siu=False, outbox=True)

	def test_absent_policy_siu_outbox_allows_admission_and_ingress(self):
		self._publication_race(disabled=False, siu=True, outbox=True)

