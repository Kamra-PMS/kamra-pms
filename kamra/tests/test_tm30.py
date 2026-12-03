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
				lambda: self.api.official_preflight(property, "2026-11-28", "2026-11-28"),
				lambda: self.api.export_excel(property, "2026-11-28", "2026-11-28"),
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
				lambda: self.api.official_preflight("HOTEL-A", "2026-11-28", "2026-11-28"),
				lambda: self.api.export_excel("HOTEL-A", "2026-11-28", "2026-11-28"),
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
			self.api.official_preflight("HOTEL-A", "2026-11-28", "2026-11-28")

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
			result = self.review()
			self.assertEqual(result["rows"], [])
			self.assertEqual(result["excluded_counts"]["nationality_unknown"], 1)

	def test_missing_and_redacted_fields(self):
		guest = self.records["Guest"]["G-A"]
		for identity in ("", "   ", "****1234", "123\n456"):
			guest.id_number = identity
			result = self.review()
			self.assertEqual(result["rows"], [])
			self.assertEqual(result["excluded_counts"]["passport_missing_or_redacted"], 1)
		guest.id_number, guest.id_type = "123456", "Other"
		self.assertEqual(self.review()["rows"], [])

	def test_discarded_history_never_reads_later_shared_profile(self):
		item = self.review()["rows"][0]
		self.reads.clear()
		res = self.records["Reservation"]["STAY-A"]
		res.status, res.id_document_discarded = "Checked Out", 1
		result = self.review()
		self.assertEqual(result["rows"], [])
		self.assertEqual(result["excluded_counts"]["privacy_unavailable"], 1)
		with self.assertRaises(Invalid):
			self.reveal(item)
		self.assertNotIn(("Guest", "G-A"), self.reads)

	def test_verify_discard_retention_even_without_flag(self):
		self.records["Property"]["HOTEL-A"].id_retention = "Verify & Discard"
		self.records["Reservation"]["STAY-A"].status = "Checked Out"
		result = self.review()
		self.assertEqual(result["rows"], [])
		self.assertEqual(result["excluded_counts"]["privacy_unavailable"], 1)

	def foreign_selection_fixture(self):
		self.f.get_all = lambda *a, **kw: [
			Doc(name="France", code="fr"),
			Doc(name="United States", code="us"),
			Doc(name="Thailand", code="th"),
		]
		self.records["Guest"]["G-A"].update(nationality="FRA", id_number="00001234")
		res = self.records["Reservation"]["STAY-A"]
		res.occupants = []
		for index, (country, passport) in enumerate(
			(("USA", "US0001"), ("Thai", "TH0001"), ("", "UNKNOWN1"), ("Frnce", "TYPO1"), ("France", ""))
		):
			person = Doc(self.occupant(), nationality=country, id_number=passport)
			person.name = "O-" + str(index)
			res.occupants.append(person)

	def test_france_and_usa_only_with_masked_reviewer_and_counts(self):
		self.foreign_selection_fixture()
		self.permissions.remove(("Guest", "verify_id"))
		result = self.review()
		self.assertEqual([r["nationality"] for r in result["rows"]], ["FRA", "USA"])
		self.assertEqual(
			result["excluded_counts"],
			{
				"thai": 1,
				"nationality_unknown": 2,
				"passport_missing_or_redacted": 1,
				"privacy_unavailable": 0,
			},
		)
		self.assertNotIn("00001234", json.dumps(result))
		self.assertNotIn("US0001", json.dumps(result))
		self.assertFalse(result["can_view_sensitive"])
		self.assertEqual(result["export_gate"]["allowed"], False)

	def test_ineligible_count_still_enforces_people_limit(self):
		self.records["Reservation"]["STAY-A"].occupants = [
			Doc(self.occupant(), nationality="Thai") for _ in range(1001)
		]
		with self.assertRaises(Invalid):
			self.review()

	def test_real_review_workbook_selection_text_and_formula_safety(self):
		from io import BytesIO

		from openpyxl import load_workbook

		self.foreign_selection_fixture()
		self.records["Guest"]["G-A"].full_name = "=SYNTHETIC FORMULA"
		self.f.response = {}
		self.api.export_excel("HOTEL-A", "2026-11-28", "2026-11-28")
		self.assertEqual(self.f.response["type"], "binary")
		self.assertTrue(self.f.response["filecontent"].startswith(b"PK\x03\x04"))
		ws = load_workbook(BytesIO(self.f.response["filecontent"]))["TM30"]
		self.assertEqual(ws.max_row, 3)
		self.assertEqual(ws["D2"].value, "00001234")
		self.assertEqual(ws["D2"].number_format, "@")
		self.assertEqual(ws["C2"].value, "'=SYNTHETIC FORMULA")
		self.assertEqual(ws["C2"].data_type, "s")
		self.assertEqual([ws.cell(i, 5).value for i in (2, 3)], ["FRA", "USA"])
		self.permissions.remove(("Guest", "verify_id"))
		self.api.export_excel("HOTEL-A", "2026-11-28", "2026-11-28")
		masked = load_workbook(BytesIO(self.f.response["filecontent"]))["TM30"]
		self.assertNotEqual(masked["D2"].value, "00001234")
		self.assertNotIn("00001234", json.dumps(self.audit))

	def test_changed_or_reversed_source_cannot_reveal(self):
		item = self.review()["rows"][0]
		self.records["Reservation"]["STAY-A"].actual_check_in = datetime(2026, 11, 28, 1)
		with self.assertRaises(Invalid):
			self.reveal(item)
		self.records["Reservation"]["STAY-A"].status = "Confirmed"
		with self.assertRaises(Invalid):
			self.reveal(item)

	def test_official_requires_complete_structured_data(self):
		self.assertFalse(self.api.official_preflight("HOTEL-A", "2026-11-28", "2026-11-28")["allowed"])
		with self.assertRaisesRegex(Invalid, "tm30_official_incomplete"):
			self.api.export_official("HOTEL-A", "2026-11-28", "2026-11-28")
		with self.assertRaisesRegex(Invalid, "tm30_official_one_arrival_day"):
			self.api.export_official("HOTEL-A", "2026-11-27", "2026-11-28")

	def test_official_real_xls_template_and_exclusions(self):
		import xlrd

		self.foreign_selection_fixture()
		guest = self.records["Guest"]["G-A"]
		guest.update(first_name="=SYNTHETIC", last_name="FRANCE", gender="Female", date_of_birth="1990-01-02")
		# Existing occupants have no structured given-name field: do not invent it.
		preflight = self.api.official_preflight("HOTEL-A", "2026-11-28", "2026-11-28")
		self.assertEqual(preflight["incomplete_counts"]["first_name_missing"], 1)
		request = preflight["confirmation_requests"][0]
		confirmation = {
			"key": request["key"],
			"revision": request["revision"],
			"first_name": "SYNTHETIC",
			"middle_name": "MIDDLE",
			"last_name": "USA",
			"gender": "M",
			"confirmed": True,
		}
		before = copy.deepcopy(self.records)
		self.assertTrue(
			self.api.official_preflight("HOTEL-A", "2026-11-28", "2026-11-28", [confirmation])["allowed"]
		)
		self.f.response = {}
		self.api.export_official("HOTEL-A", "2026-11-28", "2026-11-28", [confirmation])
		self.assertEqual(self.records, before)
		content = self.f.response["filecontent"]
		self.assertTrue(content.startswith(bytes.fromhex("d0cf11e0a1b11ae1")))
		wb = xlrd.open_workbook(file_contents=content, formatting_info=True)
		spec = json.loads((ROOT / "tests/fixtures/tm30-template-structure.json").read_text(encoding="utf8"))
		from kamra.tm30_template import SHEETS

		self.assertEqual(wb.sheet_names(), SHEETS)
		ws = wb.sheet_by_index(0)
		self.assertEqual(ws.row_values(0), spec["headers"])
		self.assertEqual((ws.nrows, ws.ncols), (5, 9))
		self.assertEqual(sum(bool(ws.cell_value(r, 0)) for r in range(1, ws.nrows)), 2)
		self.assertEqual([ws.cell_value(i, 5) for i in (1, 2)], ["FRA", "USA"])
		self.assertEqual(ws.cell_value(1, 4), "00001234")
		self.assertEqual(ws.cell_value(1, 0), "=SYNTHETIC")
		self.assertEqual(ws.cell_type(1, 0), xlrd.XL_CELL_TEXT)
		self.assertEqual(ws.cell_value(1, 6), "02/01/1990")
		self.assertEqual(ws.cell_value(2, 1), "MIDDLE")
		for row in range(ws.nrows):
			for col in range(9):
				self.assertEqual(
					wb.format_map[wb.xf_list[ws.cell_xf_index(row, col)].format_key].format_str, "@"
				)
		fixture = ROOT.parent / "frontend/scripts/fixtures/tm30-synthetic-upload.xls"
		if __import__("os").environ.get("TM30_WRITE_FIXTURE") == "1":
			fixture.write_bytes(content)
		self.assertEqual(fixture.read_bytes(), content)
		self.permissions.remove(("Guest", "verify_id"))
		with self.assertRaises(Denied):
			self.api.export_official("HOTEL-A", "2026-11-28", "2026-11-28")

	def test_official_codebook_fail_closed_and_optional_fields(self):
		from kamra.tm30_official import TEMPLATE_CODES, candidate, nationality

		spec = json.loads((ROOT / "tests/fixtures/tm30-template-structure.json").read_text(encoding="utf8"))
		self.assertEqual(TEMPLATE_CODES, set(spec["nationality_codes"]))
		for value in ("Thai", "THA", "XXX", "XXA", "Stateless", "Frnce", ""):
			self.assertIsNone(nationality(value, {value.casefold(), "france"}))
		for value in ("France", "FRA", "French", "fr"):
			self.assertEqual(nationality(value, {"france", "fr"}), "FRA")
		person = Doc(first_name="SYNTHETIC", gender="Female", nationality="France", id_number="00001")
		values, errors = candidate(person, {"france"})
		self.assertEqual(errors, [])
		self.assertEqual(values[6:8], ["", ""])
		person.gender = "Other"
		self.assertIn("gender_missing_or_unsupported", candidate(person, {"france"})[1])
		person.id_number = "=1+1"
		self.assertIn("passport_invalid", candidate(person, {"france"})[1])
		person.date_of_birth = "1990-02-31"
		self.assertIn("date_invalid", candidate(person, {"france"})[1])

	def test_official_audit_failure_and_changed_source_no_file(self):
		self.f.response = {}
		self.records["Guest"]["G-A"].update(first_name="SYNTHETIC", gender="Male")
		self.assertTrue(self.api.official_preflight("HOTEL-A", "2026-11-28", "2026-11-28")["allowed"])
		self.records["Guest"]["G-A"].gender = ""
		with self.assertRaisesRegex(Invalid, "tm30_official_incomplete"):
			self.api.export_official("HOTEL-A", "2026-11-28", "2026-11-28")
		self.assertNotIn("filecontent", self.f.response)
		self.records["Guest"]["G-A"].gender = "Male"
		sys.modules["kamra.savings"].log_action = lambda *a, **kw: None
		with self.assertRaisesRegex(Invalid, "tm30_audit_unavailable"):
			self.api.export_official("HOTEL-A", "2026-11-28", "2026-11-28")
		self.assertNotIn("filecontent", self.f.response)

	def confirmation_fixture(self):
		self.records["Guest"]["G-A"].update(first_name="SYNTHETIC", gender="Male")
		self.records["Reservation"]["STAY-A"].occupants = [self.occupant()]
		request = self.api.official_preflight("HOTEL-A", "2026-11-28", "2026-11-28")["confirmation_requests"][
			0
		]
		return {
			"key": request["key"],
			"revision": request["revision"],
			"first_name": "EXPLICIT",
			"last_name": "SYNTHETIC",
			"gender": "F",
			"confirmed": True,
		}

	def test_confirmation_cannot_override_eligibility_or_cross_scope(self):
		confirmation = self.confirmation_fixture()
		self.f.response = {}
		for patch in (
			{"key": "0" * 64},
			{"revision": "stale"},
			{"nationality": "USA"},
			{"id_number": "NEW"},
			{"confirmed": False},
			{"gender": "Other"},
			{"first_name": "A\nB"},
		):
			with self.assertRaisesRegex(Invalid, "tm30_confirmation_invalid"):
				self.api.export_official("HOTEL-A", "2026-11-28", "2026-11-28", [{**confirmation, **patch}])
		self.assertNotIn("filecontent", self.f.response)
		for patch in ({"nationality": "Thai"}, {"nationality": ""}, {"id_number": ""}):
			person = self.records["Reservation"]["STAY-A"].occupants[0]
			before = dict(person)
			person.update(patch)
			with self.assertRaisesRegex(Invalid, "tm30_confirmation_invalid"):
				self.api.export_official("HOTEL-A", "2026-11-28", "2026-11-28", [confirmation])
			person.clear()
			person.update(before)
		self.records["Reservation"]["STAY-A"].modified = "2026-11-28 12:01:00"
		with self.assertRaisesRegex(Invalid, "tm30_confirmation_invalid"):
			self.api.export_official("HOTEL-A", "2026-11-28", "2026-11-28", [confirmation])

	def test_confirmation_discard_and_permissions_still_apply(self):
		confirmation = self.confirmation_fixture()
		self.records["Reservation"]["STAY-A"].id_document_discarded = 1
		with self.assertRaisesRegex(Invalid, "tm30_confirmation_invalid"):
			self.api.export_official("HOTEL-A", "2026-11-28", "2026-11-28", [confirmation])
		self.permissions.remove(("Guest", "verify_id"))
		with self.assertRaises(Denied):
			self.api.official_preflight("HOTEL-A", "2026-11-28", "2026-11-28", [confirmation])

	def test_confirmation_audit_contains_no_names_or_values(self):
		confirmation = self.confirmation_fixture()
		self.f.response = {}
		before = copy.deepcopy(self.records)
		self.api.export_official("HOTEL-A", "2026-11-28", "2026-11-28", [confirmation])
		self.assertEqual(self.records, before)
		self.assertNotIn("EXPLICIT", json.dumps(self.audit))
		self.assertNotIn("CHILD5678", json.dumps(self.audit))
		self.assertTrue(self.f.response["filecontent"])

	def test_confirmation_accepts_get_only_document_without_copying_other_fields(self):
		from kamra.tm30_official import confirm_person

		person = types.SimpleNamespace(
			get=lambda key: {"nationality": "France", "id_number": "0001"}.get(key)
		)
		result = confirm_person(person, {"revision": "r", "first_name": "EXPLICIT", "gender": "F"}, "r")
		self.assertEqual(result["first_name"], "EXPLICIT")
		self.assertEqual(result["id_number"], "0001")
		self.assertNotIn("id_file", result)

	def test_official_workbook_limit(self):
		from kamra.tm30_official import workbook

		for rows in ([], [["x"] * 9] * 1001, [["x"] * 8]):
			with self.assertRaises(ValueError):
				workbook(rows)

	def test_audit_no_pii_no_business_writes_and_no_store(self):
		before = copy.deepcopy(self.records)
		item = self.review()["rows"][0]
		self.reveal(item)
		self.api.official_preflight("HOTEL-A", "2026-11-28", "2026-11-28")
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

	def test_failed_audit_blocks_workbook(self):
		self.f.response = {}
		sys.modules["kamra.savings"].log_action = lambda *a, **kw: None
		with self.assertRaisesRegex(Invalid, "tm30_audit_unavailable"):
			self.api.export_excel("HOTEL-A", "2026-11-28", "2026-11-28")
		self.assertNotIn("filecontent", self.f.response)

	def test_excel_formula_and_filename_sanitization(self):
		for payload in ('=HYPERLINK("http://x","click")', "+1+1", "-2+3", "@SUM(A1)", "  =cmd"):
			self.assertTrue(self.api._safe_excel_text(payload).startswith("'"))
		self.assertEqual(self.api._safe_excel_text("ALICE SMITH"), "ALICE SMITH")
		self.assertEqual(self.api._safe_filename_part("../Hotel / Bangkok:1"), "Hotel_Bangkok_1")
		self.assertEqual(self.api._safe_filename_part("///"), "property")


if __name__ == "__main__":
	unittest.main()
