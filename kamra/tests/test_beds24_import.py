"""Synthetic DEV snapshot tests; no provider requests or database required."""

import copy
import importlib.util
import json
import sys
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch


class Connection(dict):
	__getattr__ = dict.__getitem__


def page(data, next_link=None):
	return {"success": True, "data": data, "pages": {"nextPageExists": bool(next_link),
		**({"nextPageLink": next_link} if next_link else {})}}


class ImportTests(unittest.TestCase):
	def setUp(self):
		self.conn = Connection(name="synthetic-connection", company="DEV company", property="DEV property",
			provider="Beds24", external_property_id="370692")
		self.frappe = types.SimpleNamespace(conf={"developer_mode": 1, "beds24_dev_company": "DEV company",
			"beds24_dev_property": "DEV property", "beds24_dev_import_enabled": 1},
			session=types.SimpleNamespace(user="synthetic-staff"), PermissionError=PermissionError,
			utils=types.SimpleNamespace(now_datetime=lambda: datetime(2026, 11, 25, 12, 0)),
			whitelist=lambda **kwargs: lambda fn: fn)
		def throw(message, exception=ValueError):
			raise exception(message)
		self.frappe.throw = throw
		self.guard = Mock()
		self.frappe.db = Mock()
		self.frappe.db.get_values.return_value = [{"name": "locked"}]
		self.frappe.db.get_value.return_value = None
		self.local_rows = {"Channel Room Mapping": [], "Room Type": [], "Rate Plan": [], "Reservation": []}
		def get_list(doctype, **kwargs):
			rows = copy.deepcopy(self.local_rows[doctype])
			for field, value in kwargs["filters"].items():
				if isinstance(value, list):
					rows = [r for r in rows if r.get(field) in value[1]]
				else:
					rows = [r for r in rows if r.get(field) == value]
			return rows[:kwargs["limit_page_length"]]
		self.frappe.get_list = Mock(side_effect=get_list)
		self.inserted = []
		def get_doc(value, name=None):
			if isinstance(value, str):
				return self.conn
			doc = types.SimpleNamespace(**value, name=value["preview_digest"])
			def insert(**kwargs):
				self.inserted.append((copy.deepcopy(value), kwargs))
				return doc
			doc.insert = insert
			return doc
		self.frappe.get_doc = Mock(side_effect=get_doc)
		self.client = Mock()
		self.client.property_id = 370692
		self.client._scope.side_effect = lambda params: dict(params, propertyId=[370692])
		self.client._page.side_effect = lambda value: value
		self.client._next_params.return_value = {"page": 2}
		self.client.get_property.return_value = {"id": 370692, "name": "โรงแรมจำลอง", "currency": "THB", "roomTypes": [
			{"id": 101, "qty": 3, "name": "Synthetic twin", "maxPeople": 2, "maxAdult": 2,
				"maxChildren": 0, "priceRules": [{"id": 1, "name": "Daily price", "priceFor": {"type": "maxCapacity"}}]}]}
		self.booking = {"id": 1, "propertyId": 370692, "roomId": 101, "status": "cancelled",
			"arrival": "2026-12-01", "departure": "2026-12-02", "modifiedTime": "2026-11-25T12:00:00Z",
			"numAdult": 2, "numChild": 0, "roomQty": 1, "firstName": "SYNTHETIC_GUEST_SECRET",
			"email": "synthetic-person@example.invalid", "phone": "SYNTHETIC_PHONE_SECRET",
			"creditCard": "SYNTHETIC_CARD_SECRET", "invoiceItems": [{"description": "SYNTHETIC_INVOICE_SECRET"}]}
		self.client.get_bookings.return_value = page([self.booking])
		def request(method, path, **kwargs):
			self.assertEqual(method, "GET")
			if path == "authentication/details":
				return {"validToken": True, "token": {"scopes": ["read:properties", "read:inventory", "read:bookings"],
					"onlyPropertyId": 370692, "ownerId": 999, "whiteList": ["SYNTHETIC_IP_SECRET"]}}, {}
			return page([{"roomId": 101, "propertyId": 370692, "calendar": [
				{"from": "2026-12-01", "to": "2026-12-01", "numAvail": -1, "price1": 123.45,
					"channels": {"agoda": {"maxBookings": 5}}}]}]), {}
		self.client.request.side_effect = request
		class Beds24Error(Exception):
			def __init__(self, status, detail="Synthetic provider failure"):
				self.status = status
				super().__init__(detail)
		class RateLimited(Beds24Error):
			def __init__(self, retry_after=12):
				self.retry_after = retry_after
				super().__init__(429)
		self.Error, self.RateLimited = Beds24Error, RateLimited
		self.client_class = Mock(return_value=self.client)
		modules = {"frappe": self.frappe,
			"kamra.beds24_tenant": types.SimpleNamespace(assert_connection_scope=self.guard),
			"kamra.channels.beds24": types.SimpleNamespace(Client=self.client_class, Beds24Error=Beds24Error,
				Beds24RateLimited=RateLimited),
			"kamra.beds24_bookings": types.SimpleNamespace(dev_redaction_enabled=lambda conn: True)}
		self.module_patch = patch.dict(sys.modules, modules)
		self.module_patch.start()
		self.addCleanup(self.module_patch.stop)
		spec = importlib.util.spec_from_file_location("beds24_import_synthetic",
			Path(__file__).resolve().parents[1] / "beds24_import.py")
		self.module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(self.module)

	def preview(self, **kwargs):
		return self.module.dry_run(self.conn.name, "2026-12-01", "2026-12-07", **kwargs)

	def apply(self, digest, **kwargs):
		return self.module.apply_preview(self.conn.name, "2026-12-01", "2026-12-07", digest, **kwargs)

	def test_preview_minimizes_all_guest_and_payment_fields(self):
		result = self.preview()
		raw = json.dumps(result)
		for value in ["SYNTHETIC_GUEST_SECRET", "synthetic-person@example.invalid", "SYNTHETIC_PHONE_SECRET",
			"SYNTHETIC_CARD_SECRET", "SYNTHETIC_INVOICE_SECRET", "SYNTHETIC_IP_SECRET", '"ownerId"']:
			self.assertNotIn(value, raw)
		data = result["snapshot"]
		self.assertEqual(data["datasets"]["calendar_inventory"]["data"][0]["raw_num_avail"], -1)
		self.assertEqual(data["datasets"]["daily_price_rules"]["data"][0]["external_rate_id"], "101:price1")
		self.assertEqual(data["datasets"]["bookings"]["data"][0]["status"], "cancelled")
		self.assertIs(data["operational_import"], False)
		self.assertFalse(self.inserted)
		self.guard.assert_called_with(self.conn)
		params = self.client.get_bookings.call_args.kwargs["params"]
		self.assertIn("cancelled", params["status"])
		self.assertIs(params["includeGuests"], False)

	def test_tenant_and_dev_gates_precede_client_or_http(self):
		self.guard.side_effect = PermissionError("Synthetic denial")
		with self.assertRaises(PermissionError):
			self.preview()
		self.assertFalse(self.client_class.called)
		self.guard.side_effect = None
		for key, value in [("developer_mode", 0), ("beds24_dev_company", "other"), ("beds24_dev_property", "other")]:
			old = self.frappe.conf[key]
			self.frappe.conf[key] = value
			with self.assertRaises(PermissionError):
				self.preview()
			self.frappe.conf[key] = old
		self.conn["external_property_id"] = "370691"
		with self.assertRaises(PermissionError):
			self.preview()
		self.assertFalse(self.client_class.called)

	def test_window_and_page_limits_are_bounded_before_http(self):
		for start, end, pages in [("2026-12-01", "2026-12-08", 3), ("2026-12-02", "2026-12-01", 3),
			("2026-12-01", "2026-12-07", 4), ("2026-12-01", "2026-12-07", True)]:
			with self.assertRaises(PermissionError):
				self.module.dry_run(self.conn.name, start, end, pages)
		self.assertFalse(self.client_class.called)

	def test_403_is_dataset_specific_without_assuming_other_scopes(self):
		self.client.get_property.side_effect = self.Error(403, "SYNTHETIC_ERROR_SECRET")
		result = self.preview()
		data = result["snapshot"]["datasets"]
		self.assertEqual(data["room_types"]["status"], "forbidden")
		self.assertEqual(data["calendar_rates"]["status"], "ok")
		self.assertEqual(data["bookings"]["status"], "ok")
		self.assertNotIn("SYNTHETIC_ERROR_SECRET", json.dumps(result))

	def test_documented_all_scopes_survive_collection_and_snapshot_validation(self):
		original_request = self.client.request.side_effect
		def request(method, path, **kwargs):
			if path == "authentication/details":
				return {"validToken": True, "token": {"scopes": ["read:properties", "all:inventory", "all:bookings"],
					"onlyPropertyId": 370692}}, {}
			return original_request(method, path, **kwargs)
		self.client.request.side_effect = request
		data = self.preview()["snapshot"]
		self.module.validate_snapshot_payload(data)
		metadata = data["datasets"]["token_details"]
		self.assertEqual(metadata["status"], "ok")
		self.assertEqual(metadata["data"][0]["scopes"], ["all:bookings", "all:inventory", "read:properties"])

	def test_credit_pause_stops_later_provider_gets(self):
		self.client.request.side_effect = self.RateLimited(20)
		data = self.preview()["snapshot"]["datasets"]
		self.assertEqual(data["token_details"]["status"], "rate_limited")
		self.assertEqual(data["calendar_rates"]["status"], "not_requested_credit_pause")
		self.assertFalse(self.client.get_bookings.called)
		self.assertFalse(self.client.get_property.called)

	def test_apply_reloads_compares_preview_and_creates_only_snapshot(self):
		preview = self.preview()
		result = self.apply(preview["preview_digest"])
		self.assertEqual(result["outcome"], "Staged")
		self.assertIs(result["operational_import"], False)
		self.assertEqual(len(self.inserted), 1)
		values, kwargs = self.inserted[0]
		self.assertEqual(values["doctype"], "Beds24 DEV Snapshot")
		self.assertEqual(values["preview_digest"], self.module._digest(json.loads(values["snapshot_json"])))
		self.assertEqual(kwargs, {"ignore_permissions": True})
		self.assertEqual(self.frappe.db.get_values.call_count, 3)
		self.assertEqual(self.client.get_property.call_count, 2)

	def test_apply_requires_explicit_site_flag(self):
		digest = self.preview()["preview_digest"]
		self.frappe.conf["beds24_dev_import_enabled"] = 0
		self.client_class.reset_mock()
		with self.assertRaises(PermissionError):
			self.apply(digest)
		self.assertFalse(self.client_class.called)
		self.assertFalse(self.inserted)

	def test_changed_source_invalidates_old_digest_without_write(self):
		digest = self.preview()["preview_digest"]
		self.client.get_property.return_value["roomTypes"][0]["qty"] = 4
		with self.assertRaises(PermissionError):
			self.apply(digest)
		self.assertFalse(self.inserted)

	def test_changed_binding_is_rechecked_after_locks(self):
		digest = self.preview()["preview_digest"]
		def locks(*args, **kwargs):
			self.conn["company"] = "other company"
			return [{"name": "locked"}]
		self.frappe.db.get_values.side_effect = locks
		self.client_class.reset_mock()
		with self.assertRaises(PermissionError):
			self.apply(digest)
		self.assertFalse(self.client_class.called)
		self.assertFalse(self.inserted)

	def test_duplicate_digest_reuses_immutable_snapshot(self):
		digest = self.preview()["preview_digest"]
		self.frappe.db.get_value.return_value = "existing-minimized-snapshot"
		result = self.apply(digest)
		self.assertIs(result["idempotent"], True)
		self.assertEqual(result["snapshot"], "existing-minimized-snapshot")
		self.assertFalse(self.inserted)

	def test_validator_rejects_pii_injection_and_wrong_dates(self):
		original = self.preview()["snapshot"]
		for mutate in [lambda d: d.update(token="SYNTHETIC_SECRET"),
			lambda d: d["datasets"]["bookings"]["data"][0].update(email="person@example.invalid"),
			lambda d: d["datasets"]["calendar_rates"]["data"][0]["prices"].update(creditCard="bad"),
			lambda d: d["window"].update(end="2026-12-08"),
			lambda d: d.update(operational_import=True)]:
			data = copy.deepcopy(original)
			mutate(data)
			with self.assertRaises(ValueError):
				self.module.validate_snapshot_payload(data)

	def test_booking_page_cap_reports_truncation(self):
		def bookings(**kwargs):
			booking = dict(self.booking, id=self.client.get_bookings.call_count)
			return page([booking], f"https://beds24.com/api/v2/bookings?page={booking['id'] + 1}")
		self.client.get_bookings.side_effect = bookings
		data = self.preview(max_pages=2)["snapshot"]["datasets"]["bookings"]
		self.assertEqual(data["status"], "truncated")
		self.assertEqual(len(data["data"]), 2)
		self.assertEqual(self.client.get_bookings.call_count, 2)

	def existing_mapping(self):
		self.local_rows["Room Type"] = [{"name": "DEV property-TWIN", "property": self.conn.property,
			"room_type_name": "Synthetic twin", "disabled": 0}]
		self.local_rows["Rate Plan"] = [{"name": "DEV property-DAY", "property": self.conn.property,
			"rate_plan_name": "Daily price", "disabled": 0}]
		self.local_rows["Channel Room Mapping"] = [{"name": "mapping-one", "connection": self.conn.name,
			"room_type": "DEV property-TWIN", "external_room_id": "101", "external_rate_id": "101:price1",
			"rate_plan": "DEV property-DAY"}]

	def test_mapping_review_explicit_mapping_and_canonical_replay_candidate(self):
		self.existing_mapping()
		self.local_rows["Reservation"] = [{"name": "synthetic-reservation", "property": self.conn.property,
			"ota_ref": "B24:370692:1", "status": "Cancelled", "room_type": "DEV property-TWIN"}]
		result = self.preview()
		review = result["mapping_review"]
		self.assertEqual(review["rooms"][0]["status"], "explicit_mapping")
		self.assertEqual(review["prices"][0]["external_rate_id"], "101:price1")
		self.assertEqual(review["prices"][0]["status"], "explicit_mapping")
		self.assertEqual(review["bookings"][0]["canonical_ref"], "B24:370692:1")
		self.assertEqual(review["bookings"][0]["dedupe"], "reference_replay_candidate")
		self.assertIs(review["bookings"][0]["revision_check_required"], True)
		self.assertNotIn("mapping_review", result["snapshot"])
		self.assertEqual(result["preview_digest"], self.module._digest(result["snapshot"]))
		self.assertFalse(self.inserted)

	def test_mapping_review_unmatched_exact_name_candidates_never_autocreate(self):
		self.existing_mapping()
		self.local_rows["Channel Room Mapping"] = []
		self.local_rows["Room Type"].append({"name": "lowercase-near-match", "property": self.conn.property,
			"room_type_name": "synthetic twin", "disabled": 0})
		review = self.preview()["mapping_review"]
		self.assertEqual(review["rooms"][0]["status"], "unmatched")
		self.assertEqual(review["rooms"][0]["exact_name_candidates"],
			[{"room_type": "DEV property-TWIN", "name": "Synthetic twin"}])
		self.assertEqual(review["prices"][0]["exact_name_candidates"],
			[{"rate_plan": "DEV property-DAY", "name": "Daily price"}])
		self.assertEqual(review["bookings"][0]["dedupe"], "new_reference")
		self.assertIs(review["autolink_allowed"], False)
		self.assertFalse(self.inserted)
		self.assertEqual(self.local_rows["Channel Room Mapping"], [])

	def test_mapping_review_duplicate_price_and_reference_collisions(self):
		self.existing_mapping()
		self.local_rows["Channel Room Mapping"].append(dict(self.local_rows["Channel Room Mapping"][0], name="mapping-two"))
		self.local_rows["Reservation"] = [{"name": name, "property": self.conn.property,
			"ota_ref": "B24:370692:1", "status": "Cancelled", "room_type": "DEV property-TWIN"}
			for name in ["res-one", "res-two"]]
		review = self.preview()["mapping_review"]
		self.assertEqual(review["prices"][0]["status"], "conflict")
		self.assertIn("duplicate_composite_price_mapping", review["prices"][0]["conflicts"])
		self.assertEqual(review["bookings"][0]["status"], "conflict")
		self.assertIn("canonical_reference_collision", review["bookings"][0]["conflicts"])

	def test_mapping_review_external_and_local_property_mismatches_are_conflicts(self):
		self.existing_mapping()
		mapping = self.local_rows["Channel Room Mapping"][0]
		mapping.update(room_type="UNAUTHORIZED_ROOM_SECRET", rate_plan="UNAUTHORIZED_RATE_SECRET",
			external_room_id="999", external_rate_id="101:price1")
		result = self.preview()["mapping_review"]
		reasons = result["mapping_conflicts"][0]["reasons"]
		self.assertIn("external_room_missing_from_property", reasons)
		self.assertIn("local_room_type_outside_property_or_missing", reasons)
		self.assertIn("rate_plan_outside_property_missing_or_disabled", reasons)
		self.assertIn("invalid_or_wrong_room_composite_price_id", reasons)
		self.assertNotIn("UNAUTHORIZED_ROOM_SECRET", json.dumps(result))
		self.assertNotIn("UNAUTHORIZED_RATE_SECRET", json.dumps(result))

	def test_mapping_review_queries_are_scoped_bounded_and_guest_free(self):
		self.preview()
		self.assertEqual(self.frappe.get_list.call_count, 4)
		for call in self.frappe.get_list.call_args_list:
			doctype, options = call.args[0], call.kwargs
			self.assertLessEqual(options["limit_page_length"], 500)
			if doctype == "Channel Room Mapping":
				self.assertEqual(options["filters"], {"connection": self.conn.name})
			else:
				self.assertEqual(options["filters"]["property"], self.conn.property)
			self.assertFalse({"guest", "guest_name", "email", "phone", "notes"} & set(options["fields"]))

	def test_mapping_review_rejects_unexpected_foreign_query_result(self):
		self.frappe.get_list.side_effect = lambda doctype, **kwargs: [{"name": "foreign-secret",
			"connection": "other-connection", "property": "other-property"}]
		with self.assertRaises(PermissionError):
			self.preview()
		self.assertFalse(self.inserted)

	def test_mapping_review_local_changes_do_not_change_snapshot_digest(self):
		before = self.preview()
		self.existing_mapping()
		after = self.preview()
		self.assertEqual(before["preview_digest"], after["preview_digest"])
		self.assertNotEqual(before["mapping_review"], after["mapping_review"])
		self.assertFalse(self.inserted)


if __name__ == "__main__":
	unittest.main()
