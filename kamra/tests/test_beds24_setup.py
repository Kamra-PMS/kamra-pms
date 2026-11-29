"""Native setup endpoint checks with synthetic provider responses only."""

from unittest.mock import Mock, patch

import frappe
from frappe.tests import IntegrationTestCase

from kamra import beds24_setup
from kamra.channels import beds24


class Beds24SetupTest(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated fixture setup
		frappe.clear_cache(user="Administrator")
		self.code = "TEST-B24-SETUP-" + frappe.generate_hash(length=8).upper()
		company = frappe.get_doc({"doctype": "PMS Company", "company_code": self.code,
		                         "company_name": self.code}).insert()
		prop = frappe.get_doc({"doctype": "Property", "property_name": self.code,
		                      "company": company.name}).insert()
		self.conn = frappe.get_doc({"doctype": "Channel Manager Connection", "provider": "Beds24",
		                           "company": company.name, "property": prop.name,
		                           "external_property_id": "370692", "active": 0}).insert()
		self.verified = {"property_id": "370692", "currency": "THB", "timezone": "Asia/Bangkok"}
		self.client = Mock()
		self.client.get_property.return_value = {"name": "Synthetic Beds24 Hotel",
		                                       "roomTypes": [{"id": 101}, {"id": 102}]}
		self.patches = [patch.object(beds24, "bootstrap_property", return_value=self.verified),
		                patch.object(beds24, "Client", return_value=self.client),
		                patch.object(beds24, "preflight")]
		self.bootstrap, self.client_type, self.mapping_check = [p.start() for p in self.patches]
		for p in self.patches:
			self.addCleanup(p.stop)

	def tearDown(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- restore fixture context

	def test_read_only_check_saves_only_currency_and_leaves_sync_disabled(self):
		out = beds24_setup.preflight(self.conn.name)
		self.assertEqual(set(out), {"property_id", "property_name", "currency", "timezone",
		                            "mapped_rooms", "room_count", "read_only", "warnings"})
		self.assertEqual((out["currency"], out["mapped_rooms"], out["room_count"]), ("THB", 0, 2))
		self.assertTrue(out["read_only"])
		self.assertEqual(len(out["warnings"]), 3)
		self.mapping_check.assert_not_called()
		self.conn.reload()
		self.assertEqual(self.conn.beds24_currency, "THB")
		self.assertFalse(self.conn.active)
		self.assertFalse(self.conn.beds24_inventory_verified)
		self.assertFalse(self.conn.beds24_inbound_enabled)

	def test_mapped_room_preflight_uses_verified_currency_before_persist(self):
		self.conn.beds24_timezone = "Asia/Bangkok"
		self.conn.save()
		get_all = frappe.get_all
		def mappings_only(doctype, *args, **kwargs):
			if doctype == "Channel Room Mapping":
				return [frappe._dict(external_room_id="101")]
			return get_all(doctype, *args, **kwargs)
		with patch.object(frappe, "get_all", side_effect=mappings_only):
			out = beds24_setup.preflight(self.conn.name)
		self.assertEqual(out["mapped_rooms"], 1)
		self.assertEqual(self.mapping_check.call_args.args[0].beds24_currency, "THB")
		self.assertEqual(len(out["warnings"]), 1)

	def test_mismatched_manual_timezone_does_not_save_verified_metadata(self):
		self.conn.beds24_timezone = "UTC"
		self.conn.save()
		with self.assertRaises(frappe.ValidationError):
			beds24_setup.preflight(self.conn.name)
		self.conn.reload()
		self.assertFalse(self.conn.beds24_currency)
		self.mapping_check.assert_not_called()

	def test_provider_failure_does_not_persist_or_return_provider_payload(self):
		self.bootstrap.side_effect = beds24.Beds24Error(403, "Beds24 access was refused.")
		with self.assertRaisesRegex(frappe.ValidationError, "Beds24 access was refused"):
			beds24_setup.preflight(self.conn.name)
		self.client_type.assert_not_called()
		self.conn.reload()
		self.assertFalse(self.conn.beds24_currency)

	def test_ungranted_staff_is_rejected_before_any_provider_call(self):
		user = self.code.lower() + "@example.invalid"
		frappe.get_doc({"doctype": "User", "email": user, "first_name": "Synthetic setup staff",
		                "send_welcome_email": 0, "enabled": 1, "user_type": "System User",
		                "roles": [{"role": "Hotel Admin"}]}).insert()
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- restricted synthetic persona
		with patch.dict(frappe.conf, {"kamra_strict_property_scope": 0}), self.assertRaises(frappe.PermissionError):
			beds24_setup.preflight(self.conn.name)
		self.bootstrap.assert_not_called()
		self.client_type.assert_not_called()

	def test_credential_status_reports_saved_secrets_without_values(self):
		self.conn.api_key = "synthetic-readonly-token-value"
		self.conn.webhook_secret = "synthetic-webhook-secret-value"
		self.conn.save()
		out = beds24_setup.credential_status(self.conn.name)
		self.assertEqual(out, {"beds24_refresh_token": False, "api_key": True, "webhook_secret": True})
		dumped = frappe.as_json(out)
		self.assertNotIn("synthetic-readonly-token-value", dumped)
		self.assertNotIn("synthetic-webhook-secret-value", dumped)
		self.bootstrap.assert_not_called()
		self.client_type.assert_not_called()

	def test_credential_status_is_false_before_any_secret_is_saved(self):
		out = beds24_setup.credential_status(self.conn.name)
		self.assertEqual(out, {"beds24_refresh_token": False, "api_key": False, "webhook_secret": False})

	def test_credential_status_is_rejected_for_ungranted_staff(self):
		user = self.code.lower() + "@example.invalid"
		frappe.get_doc({"doctype": "User", "email": user, "first_name": "Synthetic setup staff",
		                "send_welcome_email": 0, "enabled": 1, "user_type": "System User",
		                "roles": [{"role": "Hotel Admin"}]}).insert()
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- restricted synthetic persona
		with patch.dict(frappe.conf, {"kamra_strict_property_scope": 0}), self.assertRaises(frappe.PermissionError):
			beds24_setup.credential_status(self.conn.name)
