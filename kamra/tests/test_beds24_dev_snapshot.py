"""Synthetic immutable snapshot model tests; no site, network or real records.

Run ``python -B kamra/tests/test_beds24_dev_snapshot.py``. The importer's
allowlist has its own tests; these verify model binding/digest/immutability.
"""

import copy
import hashlib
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


support = load("snapshot_test_support", ROOT / "tests" / "test_beds24_onboarding.py")
frappe = support.frappe


class Document:
	def __init__(self, **fields):
		self.__dict__.update(fields)
		self._new = True
		self._old = None

	def is_new(self):
		return self._new

	def get(self, field):
		return getattr(self, field, None)

	def get_doc_before_save(self):
		return self._old


docmodule = types.ModuleType("frappe.model.document")
docmodule.Document = Document
importer = types.ModuleType("kamra.beds24_import")
importer.validate_snapshot_payload = Mock()
importer.require_dev_scope = Mock()
with patch.dict(sys.modules, {"frappe": frappe, "frappe.utils": support.utils,
	"frappe.model.document": docmodule, "kamra.beds24_tenant": support.tenant,
	"kamra.beds24_import": importer}):
	model = load("snapshot_model_synthetic", ROOT / "kamra" / "doctype" / "beds24_dev_snapshot" / "beds24_dev_snapshot.py")


class SnapshotModelTest(unittest.TestCase):
	def setUp(self):
		self.boundary = support.OnboardingEndpointTest()
		self.boundary.setUp()
		self.addCleanup(self.boundary.doCleanups)
		self.addCleanup(self.boundary.tearDown)
		importer.validate_snapshot_payload.reset_mock(side_effect=True)
		importer.require_dev_scope.reset_mock(side_effect=True)
		support.utils.now_datetime.return_value = "2031-01-01 12:00:00"
		self.scope = {"connection": "CMC-TEST", "company": "Test company", "property": "Test hotel", "external_property_id": "370692"}
		self.payload = {"version": 1, "scope": self.scope, "window": {"start": "2031-01-01", "end": "2031-01-02", "max_pages": 1},
		                "datasets": {}, "operational_import": False, "limitations": []}
		self.import_patch = patch.dict(sys.modules, {"kamra.beds24_import": importer})
		self.import_patch.start()
		self.addCleanup(self.import_patch.stop)

	def doc(self, payload=None, **overrides):
		payload = self.payload if payload is None else payload
		raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
		return model.Beds24DEVSnapshot(doctype="Beds24 DEV Snapshot", **{
			**self.scope, "snapshot_json": raw, "preview_digest": hashlib.sha256(raw.encode()).hexdigest(),
			"window_start": "2031-01-01", "window_end": "2031-01-02", "import_status": "Staged",
			"imported_by": "untrusted@example.invalid", "imported_at": "2030-01-01 00:00:00", **overrides})

	def test_insert_verifies_binding_digest_allowlist_and_stamps_server_metadata(self):
		doc = self.doc()
		doc.validate()
		self.assertEqual(doc.import_status, "Staged")
		self.assertEqual(doc.imported_by, frappe.session.user)
		self.assertEqual(doc.imported_at, "2031-01-01 12:00:00")
		importer.validate_snapshot_payload.assert_called_once_with(self.payload)
		importer.require_dev_scope.assert_called_once_with(self.boundary.connection, write=True)

	def test_foreign_company_property_or_external_id_is_refused(self):
		for field in ("company", "property", "external_property_id"):
			with self.subTest(field=field), self.assertRaises(support.PermissionDenied):
				self.doc(**{field: "Other"}).validate()

	def test_changed_json_without_its_digest_is_refused(self):
		doc = self.doc()
		doc.snapshot_json += " "
		with self.assertRaisesRegex(ValueError, "digest"):
			doc.validate()

	def test_noncanonical_json_is_refused_even_with_matching_hash(self):
		doc = self.doc()
		doc.snapshot_json = json.dumps(self.payload)
		doc.preview_digest = hashlib.sha256(doc.snapshot_json.encode()).hexdigest()
		with self.assertRaisesRegex(ValueError, "canonical"):
			doc.validate()

	def test_allowlist_rejection_is_sanitized(self):
		importer.validate_snapshot_payload.side_effect = ValueError("private vendor fields")
		with self.assertRaisesRegex(ValueError, "unsupported or unsafe fields"):
			self.doc().validate()

	def test_scope_window_and_operational_payloads_are_refused(self):
		for changes in ({"operational_import": True}, {"scope": {**self.scope, "property": "Other"}},
		                {"window": {"start": "2031-01-03", "end": "2031-01-04", "max_pages": 1}},
		                {"secret": "forbidden"}):
			with self.subTest(changes=changes), self.assertRaises((ValueError, support.PermissionDenied)):
				self.doc({**self.payload, **changes}).validate()

	def test_window_is_limited_to_seven_inclusive_days(self):
		payload = {**self.payload, "window": {"start": "2031-01-01", "end": "2031-01-08", "max_pages": 1}}
		with self.assertRaisesRegex(ValueError, "bounded"):
			self.doc(payload, window_end="2031-01-08").validate()

	def test_all_stored_content_bindings_and_metadata_are_immutable(self):
		for field in model._IMMUTABLE:
			doc = self.doc()
			doc.validate()
			doc._new = False
			doc._old = copy.deepcopy(doc)
			setattr(doc, field, "changed")
			with self.subTest(field=field), self.assertRaises(support.PermissionDenied):
				doc.validate()

	def test_unchanged_record_passes_without_reprocessing_snapshot(self):
		doc = self.doc()
		doc.validate()
		doc._new = False
		doc._old = copy.deepcopy(doc)
		importer.validate_snapshot_payload.reset_mock()
		doc.validate()
		importer.validate_snapshot_payload.assert_not_called()

	def test_delete_is_refused(self):
		with self.assertRaises(support.PermissionDenied):
			self.doc().on_trash()


if __name__ == "__main__":
	unittest.main()
