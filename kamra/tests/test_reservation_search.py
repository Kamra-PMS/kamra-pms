"""Unit tests for kamra/reservation_search.py."""

from __future__ import annotations

import ast
import datetime as dt
import pathlib
import sys
import types
import unittest


class _AttrDict(dict):
	__getattr__ = dict.get

	def __setattr__(self, k, v):
		self[k] = v


class _ValidationError(Exception):
	pass


class _DoesNotExistError(Exception):
	pass


class _PermissionError(Exception):
	pass


def _install_stubs():
	saved = {}
	mod_names = ("frappe", "frappe.utils", "kamra.authz", "kamra.business_date", "kamra.guest_contact")
	for name in mod_names:
		saved[name] = sys.modules.get(name)

	frappe = types.ModuleType("frappe")
	frappe.ValidationError = _ValidationError
	frappe.DoesNotExistError = _DoesNotExistError
	frappe.PermissionError = _PermissionError
	frappe._ = lambda s: s
	frappe.session = _AttrDict(user="agent@unithos.com")
	frappe.local = _AttrDict(request=None, form_dict={})
	frappe._fake_rows = []
	frappe._existing = {}  # name -> property
	frappe._allowed_properties = None  # None = unrestricted; set = restricted
	frappe._can_view_contact = True
	frappe._sql_calls = []
	frappe._fake_props = [{"name": "Pousada Costa do Mar"}]

	def _throw(msg, exc=_ValidationError, title=None):
		raise exc(msg)

	def _fake_sql(query, params=None, as_dict=False):
		params = params or {}
		frappe._sql_calls.append((query, dict(params)))
		rows = [_AttrDict(r) for r in frappe._fake_rows]
		prop = params.get("property")
		if prop:
			rows = [r for r in rows if not r.get("property") or r.get("property") == prop]
		if "status" in params:
			rows = [r for r in rows if r.get("status") == params["status"]]
		elif "statuses" in params:
			rows = [r for r in rows if r.get("status") in params["statuses"]]
		return rows

	frappe.throw = _throw
	frappe.get_request_header = lambda h: (frappe.local.request or {}).get(h)
	frappe.get_all = lambda dt_name, **kw: list(frappe._fake_props) if dt_name == "Property" else []
	frappe.db = _AttrDict(
		exists=lambda dt_name, name: (dt_name == "Reservation" and name in frappe._existing),
		get_value=lambda dt_name, name, field: frappe._existing.get(name) if dt_name == "Reservation" and field == "property" else None,
		sql=_fake_sql,
	)

	utils = types.ModuleType("frappe.utils")
	utils.getdate = lambda v: v if isinstance(v, dt.date) else dt.date.fromisoformat(str(v)[:10])
	utils.nowdate = lambda: "2026-12-29"

	def _assert_property_access(prop):
		if prop and frappe._allowed_properties is not None and prop not in frappe._allowed_properties:
			raise _PermissionError(f"You don't have access to {prop}.")

	def _assert_record_access(doctype, name):
		if doctype == "Reservation":
			_assert_property_access(frappe._existing.get(name))

	authz = types.ModuleType("kamra.authz")
	authz.assert_property_access = _assert_property_access
	authz.assert_record_access = _assert_record_access
	authz.restricted_properties = lambda user=None: frappe._allowed_properties

	biz = types.ModuleType("kamra.business_date")
	biz.get_business_date = lambda prop: "2026-12-29"

	gc = types.ModuleType("kamra.guest_contact")
	gc.can_view_contact = lambda user=None: frappe._can_view_contact

	sys.modules["frappe"] = frappe
	sys.modules["frappe.utils"] = utils
	sys.modules["kamra.authz"] = authz
	sys.modules["kamra.business_date"] = biz
	sys.modules["kamra.guest_contact"] = gc
	return frappe, saved


def _restore_stubs(saved):
	for name, mod in saved.items():
		if mod is None:
			sys.modules.pop(name, None)
		else:
			sys.modules[name] = mod


class TestReservationSearch(unittest.TestCase):
	def setUp(self):
		self.frappe, self._saved = _install_stubs()
		self.frappe._fake_rows = [
			{
				"name": "RES-2026-00062",
				"property": "Pousada Costa do Mar",
				"guest": "G-00290",
				"guest_name": "Sandra Sandra",
				"room": "Pousada Costa do Mar-204",
				"room_number": "204",
				"status": "Confirmed",
				"check_in_date": "2026-12-29",
				"check_out_date": "2026-12-31",
				"guest_phone": "+55 (86) 98195-9483",
				"guest_email": "sandra@example.com",
				"guest_id_type": "CPF",
				"guest_id_number": "123.456.789-00",
				"guest_visa_number": "VZ-778899",
				"ota_ref": "BK-998877",
				"booked_by_name": "",
				"booked_by_phone": "",
			},
			{
				"name": "RES-2026-00036",
				"property": "Pousada Costa do Mar",
				"guest": "G-00224",
				"guest_name": "Rayani",
				"room": "Pousada Costa do Mar-206",
				"room_number": "206",
				"status": "Confirmed",
				"check_in_date": "2026-12-29",
				"check_out_date": "2027-01-03",
				"guest_phone": "+5586999991111",
				"guest_email": "",
				"guest_id_type": "Passport",
				"guest_id_number": "AB-123456",
				"guest_visa_number": "V99881",
				"ota_ref": "",
				"booked_by_name": "",
				"booked_by_phone": "",
			},
			{
				"name": "RES-2026-00026",
				"property": "Pousada Costa do Mar",
				"guest": "G-00183",
				"guest_name": "Pablo",
				"room": "Pousada Costa do Mar-103",
				"room_number": "103",
				"status": "Confirmed",
				"check_in_date": "2026-12-30",
				"check_out_date": "2027-01-03",
				"guest_id_number": "12345678902",
			},
			{
				"name": "RES-2026-00041",
				"property": "Pousada Costa do Mar",
				"guest": "G-00241",
				"guest_name": "Pablo",
				"room": "Pousada Costa do Mar-101",
				"room_number": "101",
				"status": "Confirmed",
				"check_in_date": "2026-12-29",
				"check_out_date": "2027-01-02",
				"guest_id_number": "",
			},
			{
				"name": "RES-2026-00016",
				"property": "Pousada Costa do Mar",
				"guest": "G-00127",
				"guest_name": "Soraia da Costa",
				"room": "Pousada Costa do Mar-101",
				"room_number": "101",
				"status": "Cancelled",
				"check_in_date": "2026-12-26",
				"check_out_date": "2026-12-29",
				"guest_id_number": "555.666.777-88",
			},
			{
				"name": "RES-2026-00077",
				"property": "Pousada Costa do Mar",
				"guest": "G-00300",
				"guest_name": "José Núñez",
				"room": "Pousada Costa do Mar-105",
				"room_number": "105",
				"status": "Confirmed",
				"check_in_date": "2026-12-29",
				"check_out_date": "2027-01-01",
				"guest_id_number": "40111222",
			},
			{
				"name": "RES-2026-00091",
				"property": "Pousada Costa do Mar",
				"guest": "G-00401",
				"guest_name": "Maria Silva",
				"room": "Pousada Costa do Mar-201",
				"room_number": "201",
				"status": "Confirmed",
				"check_in_date": "2026-12-30",
				"check_out_date": "2027-01-02",
				"guest_id_number": "999.888.777-66",
			},
			{
				"name": "RES-2026-00092",
				"property": "Pousada Costa do Mar",
				"guest": "G-00402",
				"guest_name": "Mario Silva",
				"room": "Pousada Costa do Mar-202",
				"room_number": "202",
				"status": "Checked In",
				"check_in_date": "2026-12-28",
				"check_out_date": "2026-12-31",
				"guest_id_number": "111.222.333-44",
			},
			{
				"name": "RES-OTHER-001",
				"property": "Other Hotel",
				"guest": "G-99900",
				"guest_name": "Other Guest",
				"room": "Other Hotel-101",
				"room_number": "101",
				"status": "Confirmed",
				"check_in_date": "2026-12-29",
				"check_out_date": "2026-12-31",
				"guest_id_number": "777.666.555-44",
			},
		]
		self.frappe._existing = {r["name"]: r["property"] for r in self.frappe._fake_rows}
		sys.modules.pop("kamra.reservation_search", None)
		import kamra.reservation_search as rs
		self.rs = rs

	def tearDown(self):
		sys.modules.pop("kamra.reservation_search", None)
		_restore_stubs(self._saved)

	def test_normalization_helpers(self):
		self.assertEqual(self.rs.strip_accents("José  Núñez"), "jose nunez")
		self.assertEqual(self.rs.normalize_identifier("123.456.789-00"), "12345678900")
		self.assertEqual(self.rs.normalize_identifier("AB-123456"), "ab123456")
		self.assertEqual(self.rs.normalize_identifier("+55 (86) 98195-9483"), "5586981959483")

	def test_scoring_rules_and_numeric_safety(self):
		sandra = self.frappe._fake_rows[0]
		rayani = self.frappe._fake_rows[1]
		pablo_other_cpf = self.frappe._fake_rows[2]
		jose = self.frappe._fake_rows[5]

		self.assertEqual(self.rs.score_reservation_match("12345678900", sandra), 100)
		self.assertEqual(self.rs.score_reservation_match("123.456.789-00", sandra), 100)
		self.assertEqual(self.rs.score_reservation_match("AB123456", rayani), 100)
		self.assertEqual(self.rs.score_reservation_match("BK-998877", sandra), 100)
		self.assertEqual(self.rs.score_reservation_match("204", sandra), 100)
		self.assertEqual(self.rs.score_reservation_match("981959483", sandra), 90)
		self.assertEqual(self.rs.score_reservation_match("jose nunez", jose), 85)
		self.assertEqual(self.rs.score_reservation_match("sandraj", sandra), 70)
		self.assertEqual(self.rs.score_reservation_match("rayane", rayani), 70)

		# Negative safety: different CPF or partial CPF must NEVER match
		self.assertEqual(self.rs.score_reservation_match("12345678901", pablo_other_cpf), 0)
		self.assertEqual(self.rs.score_reservation_match("123456", sandra), 0)
		self.assertEqual(self.rs.score_reservation_match("778899", sandra), 0)
		self.assertEqual(self.rs.score_guest_match("123456", {"name": "G-1", "id_number": "123.456.789-00"}), 0)

	def test_contact_search_respects_view_contact_permission(self):
		sandra = self.frappe._fake_rows[0]
		self.frappe._can_view_contact = False

		self.assertEqual(self.rs.score_reservation_match("981959483", sandra, include_contact=False), 0)
		self.assertEqual(self.rs.score_reservation_match("sandra@example.com", sandra, include_contact=False), 0)
		self.assertEqual(self.rs.search_reservations("Pousada Costa do Mar", query="981959483"), [])
		self.assertEqual(self.rs.search_reservations("Pousada Costa do Mar", query="sandra@example.com"), [])

		# Name and exact full CPF still work without view_contact
		by_cpf = self.rs.search_reservations("Pousada Costa do Mar", query="12345678900")
		self.assertEqual([r["name"] for r in by_cpf], ["RES-2026-00062"])
		self.assertNotIn("guest_phone", by_cpf[0])
		self.assertNotIn("guest_email", by_cpf[0])
		self.assertNotIn("guest_id_number", by_cpf[0])
		self.assertNotIn("guest_visa_number", by_cpf[0])

	def test_document_numbers_stripped_from_results_and_errors(self):
		rows = self.rs.search_reservations("Pousada Costa do Mar", query="12345678900")
		self.assertEqual(len(rows), 1)
		self.assertNotIn("guest_id_number", rows[0])
		self.assertNotIn("guest_visa_number", rows[0])

		with self.assertRaises(_ValidationError) as ctx:
			self.rs.resolve_reservation_ref("Soraia", "Pousada Costa do Mar", preferred_statuses=("Confirmed",))
		self.assertIn("Cancelled", str(ctx.exception))
		self.assertNotIn("555.666.777-88", str(ctx.exception))

		with self.assertRaises(_ValidationError) as ctx_amb:
			self.rs.resolve_reservation_ref("Pablo", "Pousada Costa do Mar", preferred_statuses=("Confirmed",), prefer_today=False)
		self.assertNotIn("12345678902", str(ctx_amb.exception))

	def test_other_property_user_is_blocked_even_with_leading_space(self):
		self.frappe._allowed_properties = {"Pousada Costa do Mar"}

		# Exact match on another hotel (with or without leading space) must raise PermissionError
		with self.assertRaises(_PermissionError):
			self.rs.resolve_reservation_ref(" RES-OTHER-001")
		with self.assertRaises(_PermissionError):
			self.rs.resolve_reservation_ref("RES-OTHER-001")
		with self.assertRaises(_PermissionError):
			self.rs.resolve_reservation_ref("RES-OTHER-001", "Pousada Costa do Mar")

		# Property-scoped search on another hotel must raise PermissionError
		with self.assertRaises(_PermissionError):
			self.rs.resolve_reservation_ref("Other Guest", "Other Hotel")

		# Own hotel still resolves normally
		self.assertEqual(self.rs.resolve_reservation_ref(" RES-2026-00062"), "RES-2026-00062")

	def test_similar_names_maria_and_mario_do_not_cross_resolve(self):
		# Maria Silva is Confirmed, Mario Silva is Checked In:
		# Looking for "Maria Silva" among Checked In guests must NOT pick Mario Silva!
		with self.assertRaises(_ValidationError) as ctx:
			self.rs.resolve_reservation_ref(
				"Maria Silva",
				"Pousada Costa do Mar",
				preferred_statuses=("Checked In",),
			)
		self.assertIn("Maria Silva", str(ctx.exception))
		self.assertIn("Confirmed", str(ctx.exception))
		self.assertNotIn("999.888.777-66", str(ctx.exception))

		# Fuzzy query matching both Maria and Mario must refuse as ambiguous
		with self.assertRaises(_ValidationError) as ctx2:
			self.rs.resolve_reservation_ref(
				"Mari Silva",
				"Pousada Costa do Mar",
				preferred_statuses=("Confirmed", "Checked In"),
			)
		self.assertIn("RES-2026-00091", str(ctx2.exception))
		self.assertIn("RES-2026-00092", str(ctx2.exception))

	def test_status_filter_is_pushed_into_sql(self):
		self.frappe._sql_calls.clear()
		res = self.rs.resolve_reservation_ref(
			"Mario Silva",
			"Pousada Costa do Mar",
			preferred_statuses=("Checked In",),
		)
		self.assertEqual(res, "RES-2026-00092")
		first_sql, first_params = self.frappe._sql_calls[0]
		self.assertIn("r.status IN %(statuses)s", first_sql)
		self.assertEqual(first_params.get("statuses"), ("Checked In",))

	def test_resolve_reservation_ref_paths(self):
		# Exact ID fast path
		self.assertEqual(self.rs.resolve_reservation_ref("RES-2026-00062"), "RES-2026-00062")

		# Name, typo, CPF (formatted and unformatted), passport
		self.assertEqual(
			self.rs.resolve_reservation_ref("Sandra Sandra", "Pousada Costa do Mar", preferred_statuses=("Confirmed",), prefer_today=True),
			"RES-2026-00062",
		)
		self.assertEqual(
			self.rs.resolve_reservation_ref("sandraj", "Pousada Costa do Mar", preferred_statuses=("Confirmed",), prefer_today=True),
			"RES-2026-00062",
		)
		self.assertEqual(
			self.rs.resolve_reservation_ref("12345678900", "Pousada Costa do Mar", preferred_statuses=("Confirmed",)),
			"RES-2026-00062",
		)
		self.assertEqual(
			self.rs.resolve_reservation_ref("123.456.789-00", "Pousada Costa do Mar", preferred_statuses=("Confirmed",)),
			"RES-2026-00062",
		)
		self.assertEqual(
			self.rs.resolve_reservation_ref("AB123456", "Pousada Costa do Mar", preferred_statuses=("Confirmed",)),
			"RES-2026-00036",
		)
		self.assertEqual(
			self.rs.resolve_reservation_ref("Rayani", "Pousada Costa do Mar", preferred_statuses=("Confirmed",), prefer_today=True),
			"RES-2026-00036",
		)

		# prefer_today disambiguates Pablo (2026-12-29 vs 2026-12-30)
		self.assertEqual(
			self.rs.resolve_reservation_ref("Pablo", "Pousada Costa do Mar", preferred_statuses=("Confirmed",), prefer_today=True),
			"RES-2026-00041",
		)

		# Ambiguous without prefer_today raises ValidationError listing candidates
		with self.assertRaises(_ValidationError) as ctx:
			self.rs.resolve_reservation_ref("Pablo", "Pousada Costa do Mar", preferred_statuses=("Confirmed",), prefer_today=False)
		self.assertIn("RES-2026-00026", str(ctx.exception))
		self.assertIn("RES-2026-00041", str(ctx.exception))

		# Not found raises DoesNotExistError
		with self.assertRaises(_DoesNotExistError):
			self.rs.resolve_reservation_ref("ZZZ-UNKNOWN-999", "Pousada Costa do Mar")

	def test_check_in_and_check_out_require_exact_reservation_id(self):
		api_path = pathlib.Path(__file__).resolve().parents[1] / "api.py"
		tree = ast.parse(api_path.read_text(encoding="utf-8"))
		funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
		for fn_name in ("check_in", "check_out"):
			fn = funcs[fn_name]
			arg_names = [a.arg for a in fn.args.args]
			self.assertNotIn("property", arg_names, f"{fn_name} should not accept property for fuzzy lookup")
			src = ast.get_source_segment(api_path.read_text(encoding="utf-8"), fn) or ""
			self.assertNotIn("resolve_reservation_ref", src, f"{fn_name} must require exact reservation ID")


if __name__ == "__main__":
	unittest.main()
