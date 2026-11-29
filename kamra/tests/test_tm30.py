"""Synthetic service tests using the real authz decorators and TM30 endpoints.

The DB adapter is not a MariaDB/Frappe integration claim. No external network,
real guest, filing or government session is involved.
"""

import copy
import importlib.util
import json
import sys
import types
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Doc(dict):
	def __getattr__(self, name):
		if name.startswith("__"):
			raise AttributeError(name)
		return self.get(name)

	__setattr__ = dict.__setitem__


class Denied(Exception):
	pass


class Invalid(Exception):
	pass


class TM30Tests(unittest.TestCase):
	def load(self, name, filename):
		spec = importlib.util.spec_from_file_location(name, ROOT / filename)
		module = importlib.util.module_from_spec(spec)
		sys.modules[name] = module
		spec.loader.exec_module(module)
		return module

	def setUp(self):
		self.permissions = {("Guest", "handle_guests"), ("Guest", "verify_id"), ("Reservation", "view_stays")}
		self.properties = {"HOTEL-A"}
		self.now = datetime(2026, 11, 28, 12)
		self.zone = "UTC"
		self.audit, self.reads, self.queries = [], [], []
		self.records = {
			"Property": {
				"HOTEL-A": Doc(name="HOTEL-A", country="Thailand", id_retention="Keep"),
				"HOTEL-B": Doc(name="HOTEL-B", country="Thailand", id_retention="Keep"),
			},
			"Guest": {
				"G-A": Doc(
					name="G-A",
					full_name="SYNTHETIC ALICE",
					nationality="French",
					id_type="Passport",
					id_number="SYNTHETIC1234",
				)
			},
			"Reservation": {
				"STAY-A": Doc(
					name="STAY-A",
					property="HOTEL-A",
					guest="G-A",
					status="Checked In",
					actual_check_in=datetime(2026, 11, 27, 17),
					room="ROOM-A",
					occupants=[],
					booked_by_name="BOOKER NEVER INCLUDED",
				)
			},
		}
		self.f = types.ModuleType("frappe")
		self.f.session = Doc(user="synthetic@example.invalid")
		self.f.local = Doc(response_headers={})
		self.f.conf = {}
		self.f.PermissionError, self.f.ValidationError = Denied, Invalid

		def throw(message, exc=Invalid):
			raise exc(message)

		self.f.throw = throw
		self.f.has_permission = lambda dt, ptype, **kw: (dt, ptype) in self.permissions
		self.f.get_roles = lambda user=None: ["Front Desk"]
		self.f.get_meta = lambda dt: Doc(permissions=[])

		def whitelist(**kw):
			def decorate(fn):
				fn.whitelist_methods = kw.get("methods")
				return fn

			return decorate

		self.f.whitelist = whitelist
		self.f.get_doc = self.get_doc
		self.f.get_all = lambda dt, **kw: [
			Doc(name="France", code="fr"),
			Doc(name="India", code="in"),
			Doc(name="Thailand", code="th"),
		]
		self.f.db = Doc(
			sql=self.sql,
			get_value=lambda dt, key, field: self.records.get(dt, {}).get(key, {}).get(field),
			get_single_value=lambda dt, field: self.zone,
		)
		utils = types.ModuleType("frappe.utils")
		utils.now_datetime = lambda: self.now
		utils.cint = lambda value: int(value or 0)
		utils.add_to_date = lambda *a, **kw: None
		permissions = types.ModuleType("frappe.core.doctype.user_permission.user_permission")
		permissions.get_user_permissions = lambda user: {"Property": [{"doc": p} for p in self.properties]}
		savings = types.ModuleType("kamra.savings")
		savings.log_action = lambda *a, **kw: self.audit.append((a, kw)) or "SYNTHETIC-AUDIT"
		package = types.ModuleType("kamra")
		package.__path__ = [str(ROOT)]
		stubs = {
			"frappe": self.f,
			"frappe.utils": utils,
			"frappe.core.doctype.user_permission.user_permission": permissions,
			"kamra": package,
			"kamra.savings": savings,
		}
		# Restore only modules owned by this fixture. Clearing the entire module
		# table unloads newly imported C extensions (notably zoneinfo on 3.11).
		missing = object()
		previous = {
			name: sys.modules.get(name, missing)
			for name in (*stubs, "kamra.authz", "kamra.tm30_policy", "kamra.tm30")
		}

		def restore():
			for name, module in previous.items():
				if module is missing:
					sys.modules.pop(name, None)
				else:
					sys.modules[name] = module

		sys.modules.update(stubs)
		self.addCleanup(restore)
		self.load("kamra.authz", "authz.py")
		self.policy = self.load("kamra.tm30_policy", "tm30_policy.py")
		self.api = self.load("kamra.tm30", "tm30.py")

	def get_doc(self, dt, key):
		self.reads.append((dt, key))
		return copy.deepcopy(self.records[dt][key])

	def sql(self, query, values, **kw):
		self.assertTrue(query.startswith("SELECT DISTINCT"))
		self.assertIn("o.parentfield='occupants'", query)
		self.assertIn("LIMIT 501", query)
		self.queries.append(values)
		prop, first, last, _, _ = values
		found = []
		for r in self.records["Reservation"].values():
			times = [r.actual_check_in] + [o.arrived_at for o in r.occupants]
			if r.property == prop and any(t and first <= t < last for t in times):
				found.append(Doc(name=r.name))
		return found

	def review(self, **kw):
		return self.api.get_review(
			kw.get("property", "HOTEL-A"), kw.get("start", "2026-11-28"), kw.get("end", "2026-11-28")
		)

	def reveal(self, item, **kw):
		return self.api.get_person(
			kw.get("property", "HOTEL-A"),
			kw.get("reservation", item["reservation"]),
			item["key"],
			"2026-11-28",
			"2026-11-28",
		)

	def occupant(self, **kw):
		return Doc(
			name="O-A",
			parent="STAY-A",
			parenttype="Reservation",
			parentfield="occupants",
			full_name="SYNTHETIC CHILD",
			nationality="France",
			id_type="Passport",
			id_number="CHILD5678",
			age=7,
			arrived_at=kw.pop("arrived_at", datetime(2026, 11, 28, 2)),
			**kw,
		)

	def test_masked_list_and_sensitive_single_person(self):
		result = self.review()
		self.assertEqual(len(result["rows"]), 1)
		item = result["rows"][0]
		self.assertEqual(item["name"], "••••")
		self.assertEqual(item["passport"], "••••1234")
		self.assertNotIn("SYNTHETIC ALICE", json.dumps(result))
		self.assertEqual(self.reveal(item)["passport"], "SYNTHETIC1234")
		self.assertEqual(item["arrived_at"], "2026-11-28T00:00:00+07:00")
		self.assertNotIn("BOOKER", json.dumps(result))

	def test_all_endpoints_require_property_even_without_strict_setting(self):
		item = self.review()["rows"][0]
		for property in ("HOTEL-B", "", None, ["HOTEL-A"]):
			for call in (
				lambda: self.review(property=property),
				lambda: self.reveal(item, property=property),
				lambda: self.api.export_official(property),
			):
				with self.subTest(property=property), self.assertRaises(Denied):
					call()

	def test_admin_has_no_implicit_property_bypass(self):
		self.f.session.user = "Administrator"
		self.f.get_roles = lambda user=None: ["System Manager", "Hotel Admin"]
		self.properties.clear()
		with self.assertRaises(Denied):
			self.review()

	def test_guest_and_capability_revocation(self):
		self.f.session.user = "Guest"
		with self.assertRaises(Denied):
			self.review()
		self.f.session.user = "synthetic@example.invalid"
		for permission in (("Guest", "handle_guests"), ("Reservation", "view_stays")):
			self.permissions.remove(permission)
			for call in (
				self.review,
				lambda: self.api.export_official("HOTEL-A"),
				lambda: self.api.get_person("HOTEL-A", "STAY-A", "invalid", "2026-11-28", "2026-11-28"),
			):
				with self.assertRaises(Denied):
					call()
			self.permissions.add(permission)

	def test_sensitive_permission_is_separate_and_revocable(self):
		item = self.review()["rows"][0]
		self.permissions.remove(("Guest", "verify_id"))
		self.assertFalse(self.review()["can_view_sensitive"])
		with self.assertRaises(Denied):
			self.reveal(item)
		with self.assertRaises(Denied):
			self.api.export_official("HOTEL-A")

	def test_forged_stay_or_person_and_changed_property(self):
		item = self.review()["rows"][0]
		self.records["Reservation"]["STAY-B"] = Doc(
			self.records["Reservation"]["STAY-A"], name="STAY-B", property="HOTEL-B"
		)
		with self.assertRaises(Denied):
			self.reveal(item, reservation="STAY-B")
		with self.assertRaises(Invalid):
			self.reveal({**item, "key": "arbitrary-guest"})
		self.records["Reservation"]["STAY-A"].property = "HOTEL-B"
		with self.assertRaises(Denied):
			self.reveal(item)

	def test_scope_rechecked_after_query(self):
		self.records["Reservation"]["STAY-A"].property = "HOTEL-B"
		self.f.db.sql = lambda *a, **kw: [Doc(name="STAY-A")]
		with self.assertRaises(Denied):
			self.review()

	def test_bangkok_range_and_end_exclusive(self):
		self.review()
		self.assertEqual(self.queries[0][1:3], (datetime(2026, 11, 27, 17), datetime(2026, 11, 28, 17)))
		self.records["Reservation"]["STAY-A"].actual_check_in = datetime(2026, 11, 28, 17)
		self.assertEqual(self.review()["rows"], [])

	def test_site_timezone_and_aware_values(self):
		self.zone = "Asia/Bangkok"
		self.records["Reservation"]["STAY-A"].actual_check_in = datetime(2026, 11, 28, 0)
		self.assertEqual(self.review()["rows"][0]["arrived_at"], "2026-11-28T00:00:00+07:00")
		self.assertEqual(self.policy.instant("2026-11-27T17:00:00Z", "Asia/Bangkok").hour, 0)

	def test_invalid_range_and_zone(self):
		for start, end in (
			("2026-11-29", "2026-11-28"),
			("2026-02-30", "2026-03-01"),
			("", "2026-11-28"),
			("2026-01-01", "2026-02-01"),
		):
			with self.subTest(start=start), self.assertRaises(Invalid):
				self.review(start=start, end=end)
		self.zone = "Invalid/Zone"
		with self.assertRaises(Invalid):
			self.review()

	def test_thailand_only(self):
		self.records["Property"]["HOTEL-A"].country = "India"
		with self.assertRaises(Invalid):
			self.review()

	def test_cancelled_future_reversed_and_missing_actual_arrivals(self):
		res = self.records["Reservation"]["STAY-A"]
		self.f.db.sql = lambda *a, **kw: [Doc(name="STAY-A")]
		for status, arrival in (
			("Cancelled", self.now),
			("Confirmed", self.now),
			("No Show", self.now),
			("Checked In", None),
			("Checked In", datetime(2026, 11, 28, 13)),
		):
			res.status, res.actual_check_in = status, arrival
			self.assertEqual(self.review()["rows"], [])

	def test_later_occupants_and_children_use_individual_arrival(self):
		res = self.records["Reservation"]["STAY-A"]
		res.actual_check_in = datetime(2026, 11, 26, 17)
		res.occupants = [self.occupant()]
		items = self.review()["rows"]
		self.assertEqual(len(items), 1)
		self.assertEqual(items[0]["person_key"], "O-A")
		self.assertEqual(items[0]["arrived_at"], "2026-11-28T09:00:00+07:00")

	def test_invalid_occupant_arrival_and_parent(self):
		res = self.records["Reservation"]["STAY-A"]
		for value in (None, datetime(2026, 11, 27, 16), datetime(2026, 11, 28, 13)):
			res.occupants = [self.occupant(arrived_at=value)]
			self.assertEqual(len(self.review()["rows"]), 1)
		res.occupants = [self.occupant()]
		res.occupants[0].parent = "STAY-B"
		with self.assertRaises(Invalid):
			self.review()

	def test_thai_excluded_unknown_not_inferred_from_passport(self):
		guest = self.records["Guest"]["G-A"]
		for value in ("Thai", "TH", "THA", " Thailand ", "ไทย"):
			guest.nationality = value
			self.assertEqual(self.review()["rows"], [])
		for value in ("", "unknown", "Frnce", "French/Thai", "ZZZ"):
			guest.nationality = value
			item = self.review()["rows"][0]
			self.assertEqual(item["nationality_state"], "unknown")
			self.assertIn("nationality_unknown", item["issues"])

	def test_missing_and_redacted_fields(self):
		guest = self.records["Guest"]["G-A"]
		guest.full_name, guest.id_type, guest.id_number = "", "Other", "••••1234"
		item = self.review()["rows"][0]
		self.assertTrue(
			{"name_missing", "passport_type_missing", "passport_missing_or_redacted"} <= set(item["issues"])
		)
		self.assertEqual(self.policy.mask("123"), "••••")

	def test_discarded_history_never_reads_later_shared_profile(self):
		res = self.records["Reservation"]["STAY-A"]
		res.status, res.id_document_discarded = "Checked Out", 1
		item = self.review()["rows"][0]
		full = self.reveal(item)
		self.assertEqual(full["passport"], "")
		self.assertEqual(full["name"], "")
		self.assertIn("privacy_unavailable", full["issues"])
		self.assertNotIn(("Guest", "G-A"), self.reads)

	def test_verify_discard_retention_even_without_flag(self):
		self.records["Property"]["HOTEL-A"].id_retention = "Verify & Discard"
		self.records["Reservation"]["STAY-A"].status = "Checked Out"
		self.assertIn("privacy_unavailable", self.review()["rows"][0]["issues"])

	def test_changed_or_reversed_source_cannot_reveal(self):
		item = self.review()["rows"][0]
		self.records["Reservation"]["STAY-A"].actual_check_in = datetime(2026, 11, 28, 1)
		with self.assertRaises(Invalid):
			self.reveal(item)
		self.records["Reservation"]["STAY-A"].status = "Confirmed"
		with self.assertRaises(Invalid):
			self.reveal(item)

	def test_export_gate_cannot_be_changed_by_config_or_arguments(self):
		self.f.conf["tm30_export_enabled"] = True
		self.assertEqual(
			self.api.export_official("HOTEL-A"),
			{"allowed": False, "code": "official_format_unverified", "review_only": True},
		)
		with self.assertRaises(TypeError):
			self.api.export_official("HOTEL-A", enabled=True)
		self.assertEqual(self.records.keys(), {"Property", "Guest", "Reservation"})

	def test_audit_no_pii_no_business_writes_and_no_store(self):
		before = copy.deepcopy(self.records)
		item = self.review()["rows"][0]
		self.reveal(item)
		self.api.export_official("HOTEL-A")
		self.assertEqual(self.records, before)
		audit = json.dumps(self.audit)
		for value in ("SYNTHETIC ALICE", "SYNTHETIC1234", "French", "BOOKER"):
			self.assertNotIn(value, audit)
		self.assertEqual(len(self.audit), 3)
		self.assertEqual(self.f.local.response_headers["Cache-Control"], "no-store, private")
		for fn in (self.api.get_review, self.api.get_person, self.api.export_official):
			self.assertEqual(fn.whitelist_methods, ["POST"])

	def test_large_result_refused_without_partial_data(self):
		self.f.db.sql = lambda *a, **kw: [Doc(name="STAY-A")] * 501
		with self.assertRaises(Invalid):
			self.review()
		self.assertEqual(self.audit, [])

	def test_failed_audit_returns_no_sensitive_payload(self):
		item = self.review()["rows"][0]
		sys.modules["kamra.savings"].log_action = lambda *a, **kw: None
		with self.assertRaisesRegex(Invalid, "tm30_audit_unavailable"):
			self.reveal(item)

	def test_excel_formula_and_filename_sanitization(self):
		for payload in ("=HYPERLINK(\"http://x\",\"click\")", "+1+1", "-2+3", "@SUM(A1)", "  =cmd"):
			self.assertTrue(self.api._safe_excel_text(payload).startswith("'"))
		self.assertEqual(self.api._safe_excel_text("ALICE SMITH"), "ALICE SMITH")
		self.assertEqual(self.api._safe_filename_part("../Hotel / Bangkok:1"), "Hotel_Bangkok_1")
		self.assertEqual(self.api._safe_filename_part("///"), "property")


if __name__ == "__main__":
	unittest.main()
