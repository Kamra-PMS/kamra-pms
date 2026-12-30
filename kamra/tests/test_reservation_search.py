"""Unit tests for kamra/reservation_search.py."""

from __future__ import annotations

import datetime as dt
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


def _install_stubs():
	saved = {}
	mod_names = ("frappe", "frappe.utils", "kamra.authz", "kamra.business_date")
	for name in mod_names:
		saved[name] = sys.modules.get(name)

	frappe = types.ModuleType("frappe")
	frappe.ValidationError = _ValidationError
	frappe.DoesNotExistError = _DoesNotExistError
	frappe._ = lambda s: s
	frappe.session = _AttrDict(user="agent@unithos.com")
	frappe.local = _AttrDict(request=None, form_dict={})
	frappe._fake_rows = []
	frappe._existing = set()
	frappe._fake_props = [{"name": "Pousada Costa do Mar"}]

	def _throw(msg, exc=_ValidationError, title=None):
		raise exc(msg)

	frappe.throw = _throw
	frappe.get_request_header = lambda h: (frappe.local.request or {}).get(h)
	frappe.get_all = lambda dt_name, **kw: list(frappe._fake_props) if dt_name == "Property" else []
	frappe.db = _AttrDict(
		exists=lambda dt_name, name: (dt_name == "Reservation" and name in frappe._existing),
		sql=lambda query, params=None, as_dict=False: [_AttrDict(r) for r in frappe._fake_rows],
	)

	utils = types.ModuleType("frappe.utils")
	utils.getdate = lambda v: v if isinstance(v, dt.date) else dt.date.fromisoformat(str(v)[:10])
	utils.nowdate = lambda: "2026-12-29"

	authz = types.ModuleType("kamra.authz")
	authz.assert_property_access = lambda prop: None
	authz.restricted_properties = lambda user: None

	biz = types.ModuleType("kamra.business_date")
	biz.get_business_date = lambda prop: "2026-12-29"

	sys.modules["frappe"] = frappe
	sys.modules["frappe.utils"] = utils
	sys.modules["kamra.authz"] = authz
	sys.modules["kamra.business_date"] = biz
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
				"guest_visa_number": "",
				"ota_ref": "BK-998877",
				"booked_by_name": "",
				"booked_by_phone": "",
			},
			{
				"name": "RES-2026-00036",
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
				"guest": "G-00300",
				"guest_name": "José Núñez",
				"room": "Pousada Costa do Mar-105",
				"room_number": "105",
				"status": "Confirmed",
				"check_in_date": "2026-12-29",
				"check_out_date": "2027-01-01",
				"guest_id_number": "40111222",
			},
		]
		self.frappe._existing = {r["name"] for r in self.frappe._fake_rows}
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

		# Negative safety: different CPF must NEVER fuzzy match
		self.assertEqual(self.rs.score_reservation_match("12345678901", pablo_other_cpf), 0)

	def test_resolve_reservation_ref_paths(self):
		# Exact ID fast path
		self.assertEqual(self.rs.resolve_reservation_ref("RES-2026-00062"), "RES-2026-00062")

		# Name, typo, CPF (formatted and unformatted), passport, room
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

		# Status mismatch raises clear ValidationError
		with self.assertRaises(_ValidationError) as ctx2:
			self.rs.resolve_reservation_ref("Soraia", "Pousada Costa do Mar", preferred_statuses=("Confirmed",))
		self.assertIn("Cancelled", str(ctx2.exception))

		# Not found raises DoesNotExistError
		with self.assertRaises(_DoesNotExistError):
			self.rs.resolve_reservation_ref("ZZZ-UNKNOWN-999", "Pousada Costa do Mar")


if __name__ == "__main__":
	unittest.main()
