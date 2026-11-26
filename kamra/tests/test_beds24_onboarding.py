"""Synthetic onboarding tests, including the real Kamra authorization wrapper.

Run ``python -B kamra/tests/test_beds24_onboarding.py``. No installed Frappe,
mail server, provider credentials or database is required. Only Frappe's
boundary functions are faked; validation and require_perm run unchanged.
"""

import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
	spec = importlib.util.spec_from_file_location(name, path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


logic = load("onboarding_logic_synthetic", ROOT / "channels" / "beds24_onboarding.py")


class PermissionDenied(Exception):
	pass


def thrown(message, error=ValueError):
	raise error(message)


frappe = types.ModuleType("frappe")
frappe.whitelist = lambda **kwargs: lambda fn: fn
frappe.throw = thrown
frappe.PermissionError = PermissionDenied
frappe.DoesNotExistError = LookupError
frappe.session = types.SimpleNamespace(user="synthetic.admin@example.invalid")
frappe.has_permission = Mock(return_value=True)
frappe.get_roles = Mock(return_value=["System Manager"])
frappe.sendmail = Mock(side_effect=AssertionError("A mock must never call sendmail"))
frappe.enqueue = Mock(side_effect=AssertionError("A mock must never enqueue mail or OTA work"))
frappe.get_doc = Mock(side_effect=AssertionError("Do not fetch credential-bearing connection documents"))
frappe.db = types.SimpleNamespace(get_value=Mock(), set_value=Mock(), commit=Mock())
frappe.get_all = Mock()
utils = types.ModuleType("frappe.utils")
utils.add_to_date = Mock()
utils.cint = lambda v: int(v or 0)
utils.now_datetime = Mock()

with patch.dict(sys.modules, {"frappe": frappe, "frappe.utils": utils}):
	authz = load("onboarding_authz_synthetic", ROOT / "authz.py")
	tenant = load("onboarding_tenant_synthetic", ROOT / "beds24_tenant.py")
with patch.dict(sys.modules, {
	"frappe": frappe, "kamra.authz": authz,
	"kamra.beds24_tenant": tenant,
	"kamra.channels.beds24_onboarding": logic,
}):
	api = load("onboarding_api_synthetic", ROOT / "beds24_onboarding.py")


def context():
	return {"connection": "CMC-TEST", "company": "Test company", "property": "Test hotel", "property_name": "Test hotel",
	        "beds24_property_id": "370692", "currency": "THB",
	        "mappings": [{"name": "CRM-1", "room_type": "Standard", "external_room_id": "101",
	                      "external_rate_id": "101:price1", "rate_plan": "BAR"}]}


def request(**values):
	return {"channel": "Agoda", "hotel_id": "12345", "contact_name": "Test Operations",
	        "contact_email": "test@example.invalid", "contact_phone": "+66 2000 0000",
	        "mapping_ids": ["CRM-1"], "mapping_notes": "Room IDs require manual verification.", **values}


class OnboardingLogicTest(unittest.TestCase):
	def test_both_channels_use_reserved_mock_recipient_and_no_live_claim(self):
		for channel in ("Agoda", "Booking.com"):
			out = logic.build_preview(context(), request(channel=channel))
			self.assertEqual(out["mail"]["to"], ["operations@example.invalid"])
			self.assertEqual(out["mail"]["cc"], [])
			self.assertEqual(out["mail"]["bcc"], [])
			self.assertFalse(out["delivered"])
			self.assertFalse(out["persisted"])
			self.assertEqual(out["provider_at_ota"], "Beds24")
			self.assertIn("not verified OTA codes", out["mail"]["body"])
			self.assertIn("does not provision an OTA", out["mail"]["body"])

	def test_same_request_has_stable_preview_and_changed_request_has_different_hash(self):
		a = logic.build_preview(context(), request())
		self.assertEqual(a, logic.build_preview(context(), json.dumps(request())))
		self.assertNotEqual(a["preview_id"], logic.build_preview(context(), request(hotel_id="54321"))["preview_id"])

	def test_room_mapping_cannot_be_added_from_another_connection(self):
		with self.assertRaises(logic.OnboardingValidationError):
			logic.build_preview(context(), request(mapping_ids=["OTHER-CONNECTION-MAPPING"]))

	def test_missing_mappings_are_explicitly_unresolved(self):
		out = logic.build_preview(context(), request(mapping_ids=[]))
		self.assertIn("None selected; room and rate mappings still need review", out["mail"]["body"])

	def test_duplicate_mapping_is_rejected(self):
		with self.assertRaises(logic.OnboardingValidationError):
			logic.build_preview(context(), request(mapping_ids=["CRM-1", "CRM-1"]))

	def test_channel_hotel_email_and_unknown_secret_fields_are_validated(self):
		for overrides in ({"channel": "Expedia"}, {"channel": []}, {"hotel_id": "0"}, {"hotel_id": "12x"},
		                  {"contact_email": "a@example.invalid,another@example.invalid"},
		                  {"api_key": "not-accepted"}, {"mapping_ids": "CRM-1"}):
			with self.subTest(overrides=overrides), self.assertRaises(logic.OnboardingValidationError):
				logic.build_preview(context(), request(**overrides))

	def test_crlf_controls_and_overlong_values_are_rejected(self):
		for overrides in ({"contact_name": "A\r\nBcc: other@example.invalid"},
		                  {"hotel_id": "123\n"}, {"contact_email": "a@example.invalid\n"},
		                  {"mapping_notes": "a\x00b"}, {"contact_name": "a" * 141},
		                  {"mapping_notes": "a" * 4001}, {"contact_phone": "javascript:x"}):
			with self.subTest(overrides=overrides), self.assertRaises(logic.OnboardingValidationError):
				logic.build_preview(context(), request(**overrides))

	def test_html_is_returned_as_plain_text_and_never_a_header(self):
		out = logic.build_preview(context(), request(mapping_notes="<img src=x onerror=alert(1)>\nSecond line"))
		self.assertIn("<img src=x onerror=alert(1)>", out["mail"]["body"])
		self.assertEqual(out["mail"]["subject"], "MOCK ONLY | Beds24 OTA onboarding | Agoda")


class OnboardingEndpointTest(unittest.TestCase):
	def setUp(self):
		self.connection = types.SimpleNamespace(name="CMC-TEST", company="Test company", property="Test hotel", provider="Beds24", external_property_id="370692")
		self.connection.beds24_scope_binding = tenant._seal(self.connection)
		self.mapping = types.SimpleNamespace(**context()["mappings"][0])
		frappe.session.user = "synthetic.admin@example.invalid"
		frappe.has_permission.reset_mock(return_value=True)
		frappe.has_permission.return_value = True
		frappe.get_roles.return_value = ["System Manager"]
		frappe.sendmail.reset_mock()
		frappe.enqueue.reset_mock()
		frappe.get_doc.reset_mock()
		frappe.db.set_value.reset_mock()
		frappe.db.commit.reset_mock()
		frappe.get_all.reset_mock()
		frappe.get_all.return_value = [self.mapping]
		frappe.db.get_value.reset_mock()
		frappe.db.get_value.side_effect = self.value
		self.scope = patch.object(authz, "restricted_properties", return_value=None)
		self.scope.start()
		self.addCleanup(self.scope.stop)

	def value(self, doctype, name, fields, **kwargs):
		if doctype == "Channel Manager Connection":
			return self.connection.property if fields == "property" else self.connection
		if doctype == "Property":
			return types.SimpleNamespace(property_name="Test hotel", currency="THB", company="Test company", disabled=0)
		if doctype == "PMS Company":
			return types.SimpleNamespace(name="Test company", disabled=0)
		if doctype in ("Room Type", "Rate Plan"):
			return "Test hotel"
		raise AssertionError("Unexpected database access")

	def tearDown(self):
		frappe.sendmail.assert_not_called()
		frappe.enqueue.assert_not_called()
		frappe.get_doc.assert_not_called()
		frappe.db.set_value.assert_not_called()
		frappe.db.commit.assert_not_called()

	def test_preview_and_repeat_mock_submission_never_send_or_persist(self):
		preview = api.preview_onboarding("CMC-TEST", request())
		one = api.submit_mock_onboarding("CMC-TEST", request(), preview["preview_id"])
		two = api.submit_mock_onboarding("CMC-TEST", request(), preview["preview_id"])
		self.assertEqual(one, two)
		self.assertEqual(one["status"], "mock_submitted")
		self.assertTrue(one["receipt"].startswith("MOCK-B24-"))
		self.assertEqual(frappe.has_permission.call_args.args, ("Channel Manager Connection", "configure"))
		for call in frappe.db.get_value.call_args_list:
			if call.args[0] == "Channel Manager Connection" and isinstance(call.args[2], list):
				self.assertNotIn("api_key", call.args[2])
				self.assertNotIn("beds24_refresh_token", call.args[2])

	def test_changed_form_or_mapping_requires_a_new_preview(self):
		preview = api.preview_onboarding("CMC-TEST", request())
		with self.assertRaisesRegex(ValueError, "Preview"):
			api.submit_mock_onboarding("CMC-TEST", request(hotel_id="999"), preview["preview_id"])
		self.mapping.external_rate_id = "101:price2"
		with self.assertRaisesRegex(ValueError, "Preview"):
			api.submit_mock_onboarding("CMC-TEST", request(), preview["preview_id"])

	def test_configure_role_permission_is_required(self):
		frappe.has_permission.return_value = False
		with patch.object(authz, "perm_roles", return_value=frozenset()), self.assertRaises(PermissionDenied):
			api.preview_onboarding("CMC-TEST", request())
		frappe.get_all.assert_not_called()

	def test_guest_is_refused_even_if_role_check_were_misconfigured(self):
		frappe.session.user = "Guest"
		with self.assertRaises(PermissionDenied):
			api.onboarding_context("CMC-TEST")

	def test_property_scope_is_enforced_by_actual_authorization_wrapper(self):
		with patch.object(authz, "restricted_properties", return_value={"Other hotel"}), self.assertRaises(PermissionDenied):
			api.preview_onboarding("CMC-TEST", request())
		frappe.get_all.assert_not_called()

	def test_non_beds24_connection_is_refused(self):
		self.connection.provider = "Channex"
		with self.assertRaisesRegex(ValueError, "Beds24"):
			api.onboarding_context("CMC-TEST")

	def test_legacy_cross_property_room_or_rate_mapping_is_refused(self):
		for doctype in ("Room Type", "Rate Plan"):
			with self.subTest(doctype=doctype):
				def value(dt, name, fields, **kwargs):
					return "Other hotel" if dt == doctype else self.value(dt, name, fields, **kwargs)
				frappe.db.get_value.side_effect = value
				with self.assertRaises(PermissionDenied):
					api.onboarding_context("CMC-TEST")

	def test_rate_mapping_must_belong_to_its_beds24_room(self):
		self.mapping.external_rate_id = "999:price1"
		with self.assertRaisesRegex(ValueError, "daily-price mapping"):
			api.onboarding_context("CMC-TEST")

	def test_company_property_binding_mismatch_is_refused(self):
		self.connection.company = "Other company"
		with self.assertRaises(PermissionDenied):
			api.onboarding_context("CMC-TEST")

	def test_unsealed_connection_is_refused(self):
		self.connection.beds24_scope_binding = ""
		with self.assertRaises(PermissionDenied):
			api.onboarding_context("CMC-TEST")

	def test_hotel_admin_without_company_and_property_grants_is_refused(self):
		frappe.get_roles.return_value = ["Hotel Admin"]
		frappe.get_all.side_effect = lambda dt, **kwargs: [] if dt == "User Permission" else [self.mapping]
		try:
			with self.assertRaises(PermissionDenied):
				api.onboarding_context("CMC-TEST")
		finally:
			frappe.get_all.side_effect = None


if __name__ == "__main__":
	unittest.main()
