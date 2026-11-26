"""Native database staging proof with synthetic DTOs and all HTTP disabled.

Calls the public dry_run -> apply_preview entry points against real tenant,
connection and immutable Snapshot DocTypes. AuditTestCase rolls every test
back and restores all temporary in-memory DEV configuration flags.
"""

from copy import deepcopy
from unittest.mock import patch

import frappe

from kamra import beds24_import as importer
from kamra.tests.audit_fixtures import AuditTestCase


class Beds24ImportIntegrationTest(AuditTestCase):
	properties = ()
	start, end = "2031-01-01", "2031-01-02"

	def setUp(self):
		super().setUp()
		self.no_mail = self._stack.enter_context(patch.object(frappe, "sendmail", side_effect=AssertionError("Synthetic staging must not send mail")))
		self.no_http = self._stack.enter_context(patch("requests.sessions.Session.request", side_effect=AssertionError("Synthetic staging must not access HTTP")))
		self.no_client = self._stack.enter_context(patch.object(importer, "Client", side_effect=AssertionError("Synthetic staging must not instantiate a credential client")))
		self.no_password = self._stack.enter_context(patch("frappe.model.document.Document.get_password", side_effect=AssertionError("Synthetic staging must not read credentials")))
		code = "TEST-B24-STAGE-" + frappe.generate_hash(length=8).upper()
		self.company = frappe.get_doc({"doctype": "PMS Company", "company_code": code,
		                              "company_name": "Synthetic snapshot " + code}).insert()
		self.other_company = frappe.get_doc({"doctype": "PMS Company", "company_code": code + "-OTHER",
		                                    "company_name": "Synthetic other snapshot " + code}).insert()
		self.property = frappe.get_doc({"doctype": "Property", "property_name": code + " Hotel",
		                               "company": self.company.name, "currency": "THB"}).insert()
		self.properties = (self.property.name,)
		self.connection = frappe.get_doc({"doctype": "Channel Manager Connection", "provider": "Beds24",
		                                 "company": self.company.name, "property": self.property.name,
		                                 "external_property_id": "370692", "active": 0}).insert()
		self.assertTrue(self.connection.beds24_scope_binding)
		self._stack.enter_context(patch.dict(frappe.conf, {
			"developer_mode": 1, "beds24_dev_company": self.company.name,
			"beds24_dev_property": self.property.name, "beds24_dev_import_enabled": 1,
		}))
		self.price = 1000
		self.preview_source = self._stack.enter_context(patch.object(importer, "_preview", side_effect=self.synthetic_preview))

	def tearDown(self):
		try:
			self.no_mail.assert_not_called()
			self.no_http.assert_not_called()
			self.no_client.assert_not_called()
			self.no_password.assert_not_called()
		finally:
			super().tearDown()

	def synthetic_preview(self, conn, window):
		rows = {name: {"status": "ok", "data": []} for name in (
			"token_details", "property", "room_types", "daily_price_rules", "calendar_rates", "calendar_inventory", "bookings")}
		rows["token_details"]["data"] = [{"scopes": ["read:properties"], "only_property_id": 370692}]
		rows["property"]["data"] = [{"id": 370692, "name": "Synthetic snapshot hotel", "currency": "THB"}]
		rows["room_types"]["data"] = [{"id": 101, "name": "Synthetic Standard", "qty": 2, "max_people": 2}]
		rows["daily_price_rules"]["data"] = [{"room_id": 101, "external_rate_id": "101:price1",
		                                      "price_for": {"type": "maxCapacity"}, "linked": False}]
		rows["calendar_rates"]["data"] = [{"room_id": 101, "from": window["start"], "to": window["end"], "prices": {"price1": self.price}}]
		rows["calendar_inventory"]["data"] = [{"room_id": 101, "from": window["start"], "to": window["end"], "raw_num_avail": 2}]
		rows["bookings"]["data"] = [{"id": 900001, "room_id": 101, "status": "confirmed",
		                             "arrival": window["start"], "departure": "2031-01-03", "modified_time": "2030-12-20T12:00:00"}]
		data = {"version": 1, "scope": {"connection": conn.name, "company": conn.company,
		        "property": conn.property, "external_property_id": "370692"}, "window": deepcopy(window),
		        "datasets": rows, "operational_import": False, "limitations": deepcopy(importer.LIMITATIONS)}
		importer.validate_snapshot_payload(data)
		return data

	def dry_run(self):
		return importer.dry_run(self.connection.name, self.start, self.end, max_pages=1)

	def apply(self, preview):
		return importer.apply_preview(self.connection.name, self.start, self.end, preview["preview_digest"], max_pages=1)

	def staged_count(self):
		return frappe.db.count(importer.SNAPSHOT, {"connection": self.connection.name})

	def operational_counts(self):
		return {
			**{dt: frappe.db.count(dt, {"property": self.property.name}) for dt in ("Room", "Room Type", "Rate Plan", "Reservation")},
			**{dt: frappe.db.count(dt, {"connection": self.connection.name}) for dt in (
				"Channel Room Mapping", "Channel ARI Outbox", "Channel ARI State", "Beds24 Booking Inbox", "Beds24 Booking State", "Beds24 Poll State")},
		}

	def test_public_dry_run_then_stage_is_persisted_and_duplicate_is_idempotent(self):
		before = self.operational_counts()
		preview = self.dry_run()
		self.assertEqual(self.staged_count(), 0)
		result = self.apply(preview)
		self.assertFalse(result["idempotent"])
		self.assertFalse(result["operational_import"])
		doc = frappe.get_doc(importer.SNAPSHOT, result["snapshot"])
		self.assertEqual(doc.name, preview["preview_digest"])
		self.assertEqual(doc.company, self.company.name)
		self.assertEqual(doc.property, self.property.name)
		self.assertEqual(doc.connection, self.connection.name)
		self.assertEqual(doc.external_property_id, "370692")
		self.assertEqual(doc.import_status, "Staged")
		self.assertEqual(doc.imported_by, "Administrator")
		self.assertTrue(doc.imported_at)
		self.assertEqual(doc.snapshot_json, importer._canonical(preview["snapshot"]))
		self.assertEqual(self.apply(preview), {**result, "idempotent": True})
		self.assertEqual(self.staged_count(), 1)
		self.assertEqual(self.operational_counts(), before)

	def test_changed_fresh_digest_is_refused_without_staging_any_record(self):
		preview = self.dry_run()
		self.price = 1001
		with self.assertRaises(frappe.PermissionError):
			self.apply(preview)
		self.assertEqual(self.staged_count(), 0)

	def test_exact_dev_whitelist_is_required_before_preview(self):
		for flags in ({"developer_mode": 0}, {"beds24_dev_company": "OTHER-COMPANY"}, {"beds24_dev_property": "OTHER-PROPERTY"}):
			self.preview_source.reset_mock()
			with self.subTest(flags=flags), patch.dict(frappe.conf, flags), self.assertRaises(frappe.PermissionError):
				self.dry_run()
			self.preview_source.assert_not_called()
		self.assertEqual(self.staged_count(), 0)

	def test_staging_write_flag_is_required_even_for_valid_preview(self):
		preview = self.dry_run()
		with patch.dict(frappe.conf, {"beds24_dev_import_enabled": 0}), self.assertRaises(frappe.PermissionError):
			self.apply(preview)
		self.assertEqual(self.staged_count(), 0)

	def test_native_snapshot_save_rejects_content_or_binding_changes(self):
		result = self.apply(self.dry_run())
		for field, changed in (("snapshot_json", "{}"), ("company", self.other_company.name),
		                       ("external_property_id", "123"), ("preview_digest", "0" * 64)):
			doc = frappe.get_doc(importer.SNAPSHOT, result["snapshot"])
			original = doc.get(field)
			doc.set(field, changed)
			with self.subTest(field=field), self.assertRaises(frappe.PermissionError):
				doc.save(ignore_permissions=True)
			self.assertEqual(frappe.db.get_value(importer.SNAPSHOT, result["snapshot"], field), original)

	def test_model_rejects_extra_raw_contact_fields_even_with_matching_digest(self):
		preview = self.dry_run()
		unsafe = deepcopy(preview["snapshot"])
		unsafe["datasets"]["bookings"]["data"][0]["email"] = "synthetic-guest@example.invalid"
		doc = frappe.get_doc({"doctype": importer.SNAPSHOT, "company": self.company.name,
			"property": self.property.name, "connection": self.connection.name, "external_property_id": "370692",
			"preview_digest": importer._digest(unsafe), "window_start": self.start, "window_end": self.end,
			"snapshot_json": importer._canonical(unsafe), "import_status": "Staged"})
		with self.assertRaises(frappe.ValidationError):
			doc.insert(ignore_permissions=True)
		self.assertEqual(self.staged_count(), 0)
