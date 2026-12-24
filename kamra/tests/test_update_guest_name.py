"""Unit tests for in-place guest name editing and denormalized guest_name syncing."""

from __future__ import annotations

import ast
import importlib.util
import pathlib
import sys
import types
import unittest


class _ValidationError(Exception):
	pass


class _PermissionError(Exception):
	pass


class _AttrDict(dict):
	__getattr__ = dict.get
	__setattr__ = dict.__setitem__


class _FakeMeta:
	def __init__(self, fields: set[str]):
		self._fields = fields

	def has_field(self, name: str) -> bool:
		return name in self._fields


class _FakeDB:
	def __init__(self):
		self.doctypes: dict[str, set[str]] = {
			"Reservation": {"guest", "guest_name", "property", "status", "itinerary"},
			"Folio": {"guest", "guest_name", "property", "status", "invoice_number"},
			"Service Ticket": {"guest", "guest_name", "property", "status"},
			"Itinerary": {"guest", "guest_name"},
			"Guest Review": {"guest", "guest_name", "property"},
			"Laundry Order": {"reservation", "guest_name", "property", "status"},
			"Room Enquiry": {"guest_name", "property", "status", "phone", "email", "booked_as"},
			"POS Table Reservation": {"guest_name", "property", "status", "phone"},
			"Guest": {"first_name", "last_name", "full_name", "phone", "email"},
		}
		self.records: dict[str, dict[str, dict]] = {dt: {} for dt in self.doctypes}
		self.set_value_calls: list[tuple] = []

	def exists(self, doctype: str, name: str | None = None):
		if doctype == "DocType":
			return name in self.doctypes
		return name in self.records.get(doctype, {})

	def get_all(self, doctype: str, filters=None, fields=None, pluck=None, order_by=None):
		filters = filters or {}
		matches = []
		for row_name, data in self.records.get(doctype, {}).items():
			ok = True
			for key, cond in filters.items():
				val = data.get(key)
				if isinstance(cond, (list, tuple)) and len(cond) == 2:
					op, target = cond
					if op == "!=" and val == target:
						ok = False
						break
					if op == "in" and val not in target:
						ok = False
						break
					if op == "not in" and val in target:
						ok = False
						break
				else:
					if val != cond:
						ok = False
						break
			if ok:
				if pluck == "name":
					matches.append(row_name)
				elif fields:
					item = {f: data.get(f) for f in fields}
					if "name" in fields:
						item["name"] = row_name
					matches.append(_AttrDict(item))
				else:
					matches.append(dict(data, name=row_name))
		return matches

	def set_value(self, doctype: str, name: str, fieldname, value=None, update_modified=True):
		self.set_value_calls.append((doctype, name, fieldname, value, update_modified))
		row = self.records.setdefault(doctype, {}).setdefault(name, {"name": name})
		if isinstance(fieldname, dict):
			row.update(fieldname)
		else:
			row[fieldname] = value

	def get_value(self, doctype: str, filters=None, fieldname=None, as_dict=False, order_by=None):
		if isinstance(filters, str):
			data = self.records.get(doctype, {}).get(filters)
			if data is None:
				return None
			row = dict(data, name=filters)
		else:
			rows = self.get_all(doctype, filters=filters)
			if not rows:
				return None
			row = rows[0]
		if isinstance(fieldname, (list, tuple)):
			if as_dict:
				return _AttrDict({f: row.get(f) for f in fieldname})
			return tuple(row.get(f) for f in fieldname)
		if isinstance(fieldname, str):
			return row.get(fieldname)
		if as_dict:
			return _AttrDict(row)
		return row.get("name")


class _FakeDoc:
	def __init__(self, doctype: str, data: dict):
		self.doctype = doctype
		self.name = data["name"]
		self.flags = types.SimpleNamespace()
		self.comments: list[tuple[str, str]] = []
		self.saved = 0
		self._data = data
		for k, v in data.items():
			setattr(self, k, v)

	def save(self, ignore_permissions=False):
		self.saved += 1
		for k in list(self._data.keys()) + ["first_name", "last_name", "full_name"]:
			if hasattr(self, k):
				self._data[k] = getattr(self, k)

	def add_comment(self, comment_type: str, text: str):
		self.comments.append((comment_type, text))


_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_API_PATH = _REPO_ROOT / "kamra" / "api.py"
_GUEST_PATH = _REPO_ROOT / "kamra" / "kamra" / "doctype" / "guest" / "guest.py"


def _load_guest_module(fake_frappe):
	spec = importlib.util.spec_from_file_location("kamra.kamra.doctype.guest.guest", _GUEST_PATH)
	assert spec and spec.loader
	mod = importlib.util.module_from_spec(spec)
	sys.modules["kamra.kamra.doctype.guest.guest"] = mod
	spec.loader.exec_module(mod)
	return mod


def _load_api_funcs(fake_frappe, *names: str) -> dict:
	"""Extract specific functions from kamra/api.py without importing full Frappe app."""
	source = _API_PATH.read_text(encoding="utf-8")
	tree = ast.parse(source, filename=str(_API_PATH))
	wanted = set(names)
	nodes = []
	for node in tree.body:
		if isinstance(node, ast.FunctionDef) and node.name in wanted:
			node.decorator_list = []
			nodes.append(node)
	found = {n.name for n in nodes}
	assert found == wanted, f"Missing functions in api.py: {wanted - found}"
	mod_ast = ast.Module(body=nodes, type_ignores=[])
	ns = {
		"frappe": fake_frappe,
		"_": fake_frappe._,
	}
	exec(compile(mod_ast, str(_API_PATH), "exec"), ns)
	return {name: ns[name] for name in names}


def _build_env():
	db = _FakeDB()
	docs: dict[tuple[str, str], _FakeDoc] = {}
	error_logs: list[tuple[str, str]] = []
	action_logs: list[tuple] = []
	access_state = {
		"can_see_guest": True,
		"property_access_ok": True,
		"restricted_properties": None,
	}

	frappe_mod = types.ModuleType("frappe")
	frappe_mod._ = lambda s: s
	frappe_mod.ValidationError = _ValidationError
	frappe_mod.PermissionError = _PermissionError
	frappe_mod.db = db
	frappe_mod.get_meta = lambda dt: _FakeMeta(db.doctypes[dt])
	frappe_mod.get_all = db.get_all

	def _throw(msg, exc=None):
		err_cls = exc or _ValidationError
		raise err_cls(msg)

	def _get_doc(doctype: str, name: str):
		key = (doctype, name)
		if key not in docs:
			data = db.records.get(doctype, {}).get(name)
			if data is None:
				raise _ValidationError(f"{doctype} {name} not found")
			docs[key] = _FakeDoc(doctype, data)
		return docs[key]

	frappe_mod.throw = _throw
	frappe_mod.get_doc = _get_doc
	frappe_mod.log_error = lambda title="", message="": error_logs.append((title, message))

	utils_mod = types.ModuleType("frappe.utils")
	utils_mod.getdate = lambda x: x

	doc_mod = types.ModuleType("frappe.model.document")

	class _Document:
		pass

	doc_mod.Document = _Document

	model_mod = types.ModuleType("frappe.model")

	authz_mod = types.ModuleType("kamra.authz")
	authz_mod.can_see_guest = lambda guest: access_state["can_see_guest"]
	authz_mod.restricted_properties = lambda user=None: access_state["restricted_properties"]

	crs_mod = types.ModuleType("kamra.crs")

	def _assert_property_access(prop):
		if not access_state["property_access_ok"]:
			raise _PermissionError(f"no access to {prop}")

	crs_mod.assert_property_access = _assert_property_access

	savings_mod = types.ModuleType("kamra.savings")
	savings_mod.log_action = lambda *args, **kwargs: action_logs.append((args, kwargs))

	overrides = {
		"frappe": frappe_mod,
		"frappe.utils": utils_mod,
		"frappe.model": model_mod,
		"frappe.model.document": doc_mod,
		"kamra.authz": authz_mod,
		"kamra.crs": crs_mod,
		"kamra.savings": savings_mod,
	}
	prev = {k: sys.modules.get(k) for k in overrides}
	for k, v in overrides.items():
		sys.modules[k] = v

	guest_mod = _load_guest_module(frappe_mod)
	funcs = _load_api_funcs(frappe_mod, "update_guest_name", "_invoice_guest")
	return types.SimpleNamespace(
		frappe=frappe_mod,
		db=db,
		docs=docs,
		error_logs=error_logs,
		action_logs=action_logs,
		access_state=access_state,
		guest_mod=guest_mod,
		update_guest_name=funcs["update_guest_name"],
		invoice_guest=funcs["_invoice_guest"],
		prev=prev,
	)


class UpdateGuestNameTests(unittest.TestCase):
	def setUp(self):
		self.env = _build_env()
		db = self.env.db
		db.records["Guest"]["G-001"] = {
			"name": "G-001",
			"first_name": "Ana",
			"last_name": "Silv",
			"full_name": "Ana Silv",
			"phone": "+55 11 98765-4321",
			"email": "ana@example.com",
		}
		db.records["Reservation"]["RES-001"] = {
			"name": "RES-001",
			"property": "PROP-A",
			"guest": "G-001",
			"guest_name": "Ana Silv",
			"status": "Confirmed",
			"itinerary": "ITN-001",
		}
		db.records["Reservation"]["RES-002"] = {
			"name": "RES-002",
			"property": "PROP-A",
			"guest": "G-001",
			"guest_name": "Ana Old",
			"status": "Checked Out",
		}
		db.records["Folio"]["FOL-OPEN"] = {
			"name": "FOL-OPEN",
			"property": "PROP-A",
			"guest": "G-001",
			"guest_name": "Ana Silv",
			"status": "Open",
			"invoice_number": "",
		}
		db.records["Folio"]["FOL-CLOSED"] = {
			"name": "FOL-CLOSED",
			"property": "PROP-A",
			"guest": "G-001",
			"guest_name": "Ana Silv",
			"status": "Closed",
			"invoice_number": "",
		}
		db.records["Folio"]["FOL-INVOICED"] = {
			"name": "FOL-INVOICED",
			"property": "PROP-A",
			"guest": "G-001",
			"guest_name": "Ana Silv",
			"status": "Open",
			"invoice_number": "INV-001",
		}
		db.records["Service Ticket"]["TKT-OPEN"] = {
			"name": "TKT-OPEN",
			"property": "PROP-A",
			"guest": "G-001",
			"guest_name": "Ana Silv",
			"status": "Open",
		}
		db.records["Service Ticket"]["TKT-CLOSED"] = {
			"name": "TKT-CLOSED",
			"property": "PROP-A",
			"guest": "G-001",
			"guest_name": "Ana Silv",
			"status": "Closed",
		}
		db.records["Itinerary"]["ITN-001"] = {
			"name": "ITN-001",
			"guest": "G-001",
			"guest_name": "Ana Silv",
		}
		db.records["Guest Review"]["REV-001"] = {
			"name": "REV-001",
			"property": "PROP-A",
			"guest": "G-001",
			"guest_name": "Ana Silv",
		}
		db.records["Laundry Order"]["LND-OPEN"] = {
			"name": "LND-OPEN",
			"property": "PROP-A",
			"reservation": "RES-001",
			"guest_name": "Ana Silv",
			"status": "In Process",
		}
		db.records["Laundry Order"]["LND-DONE"] = {
			"name": "LND-DONE",
			"property": "PROP-A",
			"reservation": "RES-001",
			"guest_name": "Ana Silv",
			"status": "Delivered",
		}
		db.records["Room Enquiry"]["ENQ-BOOKED"] = {
			"name": "ENQ-BOOKED",
			"property": "PROP-A",
			"guest_name": "Ana Silv",
			"status": "Booked",
			"booked_as": "RES-001",
		}
		db.records["Room Enquiry"]["ENQ-OPEN-PHONE"] = {
			"name": "ENQ-OPEN-PHONE",
			"property": "PROP-A",
			"guest_name": "Ana Silv",
			"phone": "5511987654321",
			"email": "",
			"status": "Open",
		}
		db.records["Room Enquiry"]["ENQ-OPEN-EMAIL"] = {
			"name": "ENQ-OPEN-EMAIL",
			"property": "PROP-A",
			"guest_name": "ana silv",
			"phone": "",
			"email": "ANA@example.com",
			"status": "Room given away",
		}
		db.records["Room Enquiry"]["ENQ-OTHER-PERSON"] = {
			"name": "ENQ-OTHER-PERSON",
			"property": "PROP-A",
			"guest_name": "Carlos Silv",
			"phone": "+55 11 98765-4321",
			"status": "Open",
		}
		db.records["Room Enquiry"]["ENQ-DROPPED"] = {
			"name": "ENQ-DROPPED",
			"property": "PROP-A",
			"guest_name": "Ana Silv",
			"phone": "+55 11 98765-4321",
			"status": "Dropped",
		}
		db.records["POS Table Reservation"]["POS-ACTIVE"] = {
			"name": "POS-ACTIVE",
			"property": "PROP-A",
			"guest_name": "Ana Silv",
			"phone": "5511987654321",
			"status": "Booked",
		}
		db.records["POS Table Reservation"]["POS-SEATED"] = {
			"name": "POS-SEATED",
			"property": "PROP-A",
			"guest_name": "Ana Silv",
			"phone": "+55 11 98765-4321",
			"status": "Seated",
		}
		db.records["POS Table Reservation"]["POS-OTHER-PERSON"] = {
			"name": "POS-OTHER-PERSON",
			"property": "PROP-A",
			"guest_name": "Pedro Silv",
			"phone": "+55 11 98765-4321",
			"status": "Booked",
		}
		db.records["POS Table Reservation"]["POS-CANCELLED"] = {
			"name": "POS-CANCELLED",
			"property": "PROP-A",
			"guest_name": "Ana Silv",
			"phone": "+55 11 98765-4321",
			"status": "Cancelled",
		}

	def tearDown(self):
		for k, orig in self.env.prev.items():
			if orig is None:
				sys.modules.pop(k, None)
			else:
				sys.modules[k] = orig
		sys.modules.pop("kamra.kamra.doctype.guest.guest", None)

	def _seed_property_b(self):
		db = self.env.db
		db.records["Reservation"]["RES-B1"] = {
			"name": "RES-B1",
			"property": "PROP-B",
			"guest": "G-001",
			"guest_name": "Ana Silv",
			"status": "Confirmed",
			"itinerary": "ITN-SHARED",
		}
		db.records["Reservation"]["RES-A-SHARED"] = {
			"name": "RES-A-SHARED",
			"property": "PROP-A",
			"guest": "G-001",
			"guest_name": "Ana Silv",
			"status": "Confirmed",
			"itinerary": "ITN-SHARED",
		}
		db.records["Itinerary"]["ITN-SHARED"] = {
			"name": "ITN-SHARED",
			"guest": "G-001",
			"guest_name": "Ana Silv",
		}
		db.records["Folio"]["FOL-B1"] = {
			"name": "FOL-B1",
			"property": "PROP-B",
			"guest": "G-001",
			"guest_name": "Ana Silv",
			"status": "Open",
			"invoice_number": "",
		}
		db.records["Service Ticket"]["TKT-B1"] = {
			"name": "TKT-B1",
			"property": "PROP-B",
			"guest": "G-001",
			"guest_name": "Ana Silv",
			"status": "Open",
		}
		db.records["Guest Review"]["REV-B1"] = {
			"name": "REV-B1",
			"property": "PROP-B",
			"guest": "G-001",
			"guest_name": "Ana Silv",
		}
		db.records["Laundry Order"]["LND-B1"] = {
			"name": "LND-B1",
			"property": "PROP-B",
			"reservation": "RES-B1",
			"guest_name": "Ana Silv",
			"status": "Requested",
		}
		db.records["Room Enquiry"]["ENQ-B1"] = {
			"name": "ENQ-B1",
			"property": "PROP-B",
			"guest_name": "Ana Silv",
			"phone": "+55 11 98765-4321",
			"status": "Open",
		}
		db.records["POS Table Reservation"]["POS-B1"] = {
			"name": "POS-B1",
			"property": "PROP-B",
			"guest_name": "Ana Silv",
			"phone": "+55 11 98765-4321",
			"status": "Booked",
		}

	def test_sync_guest_name_updates_open_records_only_without_touching_modified(self):
		synced = self.env.guest_mod.sync_guest_name(
			"G-001", "  Ana   Silva ", previous_name="Ana Silv"
		)
		self.assertEqual(
			synced,
			{
				"Reservation": 1,
				"Folio": 1,
				"Service Ticket": 1,
				"Guest Review": 1,
				"Itinerary": 1,
				"Laundry Order": 1,
				"Room Enquiry": 3,
				"POS Table Reservation": 2,
			},
		)
		self.assertEqual(self.env.db.records["Reservation"]["RES-001"]["guest_name"], "Ana Silva")
		self.assertEqual(self.env.db.records["Reservation"]["RES-002"]["guest_name"], "Ana Old")
		self.assertEqual(self.env.db.records["Folio"]["FOL-OPEN"]["guest_name"], "Ana Silva")
		self.assertEqual(self.env.db.records["Folio"]["FOL-CLOSED"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Folio"]["FOL-INVOICED"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Service Ticket"]["TKT-OPEN"]["guest_name"], "Ana Silva")
		self.assertEqual(self.env.db.records["Service Ticket"]["TKT-CLOSED"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Laundry Order"]["LND-OPEN"]["guest_name"], "Ana Silva")
		self.assertEqual(self.env.db.records["Laundry Order"]["LND-DONE"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Room Enquiry"]["ENQ-BOOKED"]["guest_name"], "Ana Silva")
		self.assertEqual(self.env.db.records["Room Enquiry"]["ENQ-OPEN-PHONE"]["guest_name"], "Ana Silva")
		self.assertEqual(self.env.db.records["Room Enquiry"]["ENQ-OPEN-EMAIL"]["guest_name"], "Ana Silva")
		self.assertEqual(self.env.db.records["Room Enquiry"]["ENQ-OTHER-PERSON"]["guest_name"], "Carlos Silv")
		self.assertEqual(self.env.db.records["Room Enquiry"]["ENQ-DROPPED"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["POS Table Reservation"]["POS-ACTIVE"]["guest_name"], "Ana Silva")
		self.assertEqual(self.env.db.records["POS Table Reservation"]["POS-SEATED"]["guest_name"], "Ana Silva")
		self.assertEqual(self.env.db.records["POS Table Reservation"]["POS-OTHER-PERSON"]["guest_name"], "Pedro Silv")
		self.assertEqual(self.env.db.records["POS Table Reservation"]["POS-CANCELLED"]["guest_name"], "Ana Silv")
		# Every update preserved modified timestamp
		self.assertTrue(all(call[4] is False for call in self.env.db.set_value_calls))

	def test_closed_and_invoiced_folios_untouched_and_reprint_uses_frozen_name(self):
		self.env.update_guest_name("John Smith", reservation="RES-001")
		self.assertEqual(self.env.db.records["Folio"]["FOL-OPEN"]["guest_name"], "John Smith")
		self.assertEqual(self.env.db.records["Folio"]["FOL-CLOSED"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Folio"]["FOL-INVOICED"]["guest_name"], "Ana Silv")

		res = _AttrDict(self.env.db.records["Reservation"]["RES-001"])
		frozen_inv = self.env.invoice_guest(res, frozen_name="Ana Silv")
		open_inv = self.env.invoice_guest(res, frozen_name=None)
		self.assertEqual(frozen_inv["name"], "Ana Silv")
		self.assertEqual(open_inv["name"], "John Smith")

	def test_a_saved_bill_keeps_its_stored_guest_name(self):
		# Frappe fetches guest.full_name again on every save unless the field is
		# fetch_if_empty: re-saving a closed bill would print the new name
		import json
		meta = json.loads((pathlib.Path(__file__).resolve().parents[1]
		                   / "kamra/doctype/folio/folio.json").read_text())
		field = next(f for f in meta["fields"] if f["fieldname"] == "guest_name")
		self.assertEqual(field.get("fetch_from"), "guest.full_name")
		self.assertTrue(field.get("fetch_if_empty"))

	def test_multi_property_scoping_reservation_path(self):
		self._seed_property_b()
		out = self.env.update_guest_name("Ana Updated", reservation="RES-001")
		self.assertTrue(out["ok"])
		# PROP-A open records updated
		self.assertEqual(self.env.db.records["Reservation"]["RES-001"]["guest_name"], "Ana Updated")
		self.assertEqual(self.env.db.records["Reservation"]["RES-A-SHARED"]["guest_name"], "Ana Updated")
		self.assertEqual(self.env.db.records["Folio"]["FOL-OPEN"]["guest_name"], "Ana Updated")
		self.assertEqual(self.env.db.records["Service Ticket"]["TKT-OPEN"]["guest_name"], "Ana Updated")
		self.assertEqual(self.env.db.records["Laundry Order"]["LND-OPEN"]["guest_name"], "Ana Updated")
		self.assertEqual(self.env.db.records["Room Enquiry"]["ENQ-OPEN-PHONE"]["guest_name"], "Ana Updated")
		self.assertEqual(self.env.db.records["POS Table Reservation"]["POS-ACTIVE"]["guest_name"], "Ana Updated")
		self.assertEqual(self.env.db.records["Itinerary"]["ITN-001"]["guest_name"], "Ana Updated")
		# PROP-B and cross-property shared itinerary untouched
		self.assertEqual(self.env.db.records["Reservation"]["RES-B1"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Folio"]["FOL-B1"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Service Ticket"]["TKT-B1"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Guest Review"]["REV-B1"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Laundry Order"]["LND-B1"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Room Enquiry"]["ENQ-B1"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["POS Table Reservation"]["POS-B1"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Itinerary"]["ITN-SHARED"]["guest_name"], "Ana Silv")

	def test_multi_property_scoping_guest_path_restricted_user(self):
		self._seed_property_b()
		self.env.access_state["restricted_properties"] = {"PROP-A"}
		out = self.env.update_guest_name("Ana Scoped", guest="G-001")
		self.assertTrue(out["ok"])
		self.assertEqual(self.env.db.records["Reservation"]["RES-001"]["guest_name"], "Ana Scoped")
		self.assertEqual(self.env.db.records["Folio"]["FOL-OPEN"]["guest_name"], "Ana Scoped")
		self.assertEqual(self.env.db.records["Itinerary"]["ITN-001"]["guest_name"], "Ana Scoped")
		self.assertEqual(self.env.db.records["Reservation"]["RES-B1"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Folio"]["FOL-B1"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Service Ticket"]["TKT-B1"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Guest Review"]["REV-B1"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Laundry Order"]["LND-B1"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Room Enquiry"]["ENQ-B1"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["POS Table Reservation"]["POS-B1"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Itinerary"]["ITN-SHARED"]["guest_name"], "Ana Silv")

	def test_guest_on_update_syncs_only_when_changed_and_not_skipped(self):
		guest = self.env.guest_mod.Guest()
		guest.name = "G-001"
		guest.full_name = "Ana Silva"
		guest.flags = types.SimpleNamespace(skip_guest_name_sync=False)
		guest.has_value_changed = lambda field: field == "full_name"
		guest.get_doc_before_save = lambda: _AttrDict({"full_name": "Ana Silv"})
		guest.on_update()
		self.assertEqual(self.env.db.records["Reservation"]["RES-001"]["guest_name"], "Ana Silva")
		self.assertEqual(self.env.db.records["POS Table Reservation"]["POS-ACTIVE"]["guest_name"], "Ana Silva")

		self.env.db.set_value_calls.clear()
		guest.flags.skip_guest_name_sync = True
		guest.full_name = "Ana Souza"
		guest.on_update()
		self.assertEqual(self.env.db.set_value_calls, [])

		guest.flags.skip_guest_name_sync = False
		guest.has_value_changed = lambda field: False
		guest.on_update()
		self.assertEqual(self.env.db.set_value_calls, [])

	def test_closed_itinerary_and_terminal_statuses_are_untouched(self):
		db = self.env.db
		db.records["Reservation"]["RES-001"]["status"] = "Checked Out"
		db.records["Reservation"]["RES-CANCELLED"] = {
			"name": "RES-CANCELLED",
			"property": "PROP-A",
			"guest": "G-001",
			"guest_name": "Ana Silv",
			"status": "Cancelled",
		}
		db.records["Reservation"]["RES-NOSHOW"] = {
			"name": "RES-NOSHOW",
			"property": "PROP-A",
			"guest": "G-001",
			"guest_name": "Ana Silv",
			"status": "No Show",
		}
		db.records["Service Ticket"]["TKT-RESOLVED"] = {
			"name": "TKT-RESOLVED",
			"property": "PROP-A",
			"guest": "G-001",
			"guest_name": "Ana Silv",
			"status": "Resolved",
		}
		db.records["Service Ticket"]["TKT-CANCELLED"] = {
			"name": "TKT-CANCELLED",
			"property": "PROP-A",
			"guest": "G-001",
			"guest_name": "Ana Silv",
			"status": "Cancelled",
		}
		db.records["Laundry Order"]["LND-CANCELLED"] = {
			"name": "LND-CANCELLED",
			"property": "PROP-A",
			"reservation": "RES-001",
			"guest_name": "Ana Silv",
			"status": "Cancelled",
		}
		db.records["Room Enquiry"]["ENQ-EXPIRED"] = {
			"name": "ENQ-EXPIRED",
			"property": "PROP-A",
			"guest_name": "Ana Silv",
			"phone": "+55 11 98765-4321",
			"status": "Expired",
		}
		db.records["POS Table Reservation"]["POS-NOSHOW"] = {
			"name": "POS-NOSHOW",
			"property": "PROP-A",
			"guest_name": "Ana Silv",
			"phone": "+55 11 98765-4321",
			"status": "No Show",
		}
		self.env.guest_mod.sync_guest_name("G-001", "Ana New", previous_name="Ana Silv")
		self.assertEqual(db.records["Reservation"]["RES-001"]["guest_name"], "Ana Silv")
		self.assertEqual(db.records["Reservation"]["RES-CANCELLED"]["guest_name"], "Ana Silv")
		self.assertEqual(db.records["Reservation"]["RES-NOSHOW"]["guest_name"], "Ana Silv")
		self.assertEqual(db.records["Itinerary"]["ITN-001"]["guest_name"], "Ana Silv")
		self.assertEqual(db.records["Service Ticket"]["TKT-RESOLVED"]["guest_name"], "Ana Silv")
		self.assertEqual(db.records["Service Ticket"]["TKT-CANCELLED"]["guest_name"], "Ana Silv")
		self.assertEqual(db.records["Laundry Order"]["LND-CANCELLED"]["guest_name"], "Ana Silv")
		self.assertEqual(db.records["Room Enquiry"]["ENQ-EXPIRED"]["guest_name"], "Ana Silv")
		self.assertEqual(db.records["POS Table Reservation"]["POS-NOSHOW"]["guest_name"], "Ana Silv")

	def test_update_guest_name_splits_name_logs_audit_and_works_after_check_in(self):
		self.env.db.records["Reservation"]["RES-001"]["status"] = "Checked In"
		out = self.env.update_guest_name("  Maria   da Silva ", reservation="RES-001", reason="typo")
		self.assertTrue(out["ok"])
		self.assertTrue(out["changed"])
		self.assertEqual(out["guest"], "G-001")
		self.assertEqual(out["previous_name"], "Ana Silv")
		self.assertEqual(out["guest_name"], "Maria da Silva")

		guest_doc = self.env.docs[("Guest", "G-001")]
		res_doc = self.env.docs[("Reservation", "RES-001")]
		self.assertEqual(guest_doc.first_name, "Maria")
		self.assertEqual(guest_doc.last_name, "da Silva")
		self.assertEqual(guest_doc.saved, 1)
		self.assertTrue(guest_doc.flags.skip_guest_name_sync)
		self.assertEqual(len(guest_doc.comments), 1)
		self.assertEqual(len(res_doc.comments), 1)
		self.assertIn("typo", res_doc.comments[0][1])
		self.assertEqual(len(self.env.action_logs), 1)
		self.assertEqual(self.env.action_logs[0][0][0], "update_guest_name")
		self.assertEqual(self.env.db.records["Reservation"]["RES-001"]["guest_name"], "Maria da Silva")
		self.assertEqual(self.env.db.records["Laundry Order"]["LND-OPEN"]["guest_name"], "Maria da Silva")

		# Single-word name sets empty last_name
		single = self.env.update_guest_name("Madonna", guest="G-001")
		self.assertTrue(single["changed"])
		self.assertEqual(guest_doc.first_name, "Madonna")
		self.assertEqual(guest_doc.last_name, "")

	def test_update_guest_name_is_idempotent(self):
		self.env.db.records["Reservation"]["RES-STALE-OPEN"] = {
			"name": "RES-STALE-OPEN",
			"property": "PROP-A",
			"guest": "G-001",
			"guest_name": "Ana Wrong",
			"status": "Confirmed",
		}
		out = self.env.update_guest_name("  Ana   Silv ", reservation="RES-001")
		self.assertTrue(out["ok"])
		self.assertFalse(out["changed"])
		self.assertEqual(self.env.docs[("Guest", "G-001")].saved, 0)
		self.assertEqual(self.env.docs[("Guest", "G-001")].comments, [])
		self.assertEqual(self.env.action_logs, [])
		# Open stale reservation gets reconciled; Checked Out RES-002 stays untouched
		self.assertEqual(self.env.db.records["Reservation"]["RES-STALE-OPEN"]["guest_name"], "Ana Silv")
		self.assertEqual(self.env.db.records["Reservation"]["RES-002"]["guest_name"], "Ana Old")

	def test_pos_table_name_truncated_to_100_chars(self):
		long_name = "Maria " + "S" * 110
		self.assertEqual(len(long_name), 116)
		self.env.update_guest_name(long_name, reservation="RES-001")
		self.assertEqual(
			self.env.db.records["POS Table Reservation"]["POS-ACTIVE"]["guest_name"],
			long_name[:100],
		)
		self.assertEqual(
			self.env.db.records["Reservation"]["RES-001"]["guest_name"],
			long_name,
		)

	def test_update_guest_name_decorator_requires_guest_handle_guests(self):
		tree = ast.parse(_API_PATH.read_text(encoding="utf-8"), filename=str(_API_PATH))
		func_node = next(
			n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "update_guest_name"
		)
		perm_decs = [
			d
			for d in func_node.decorator_list
			if isinstance(d, ast.Call)
			and isinstance(d.func, ast.Name)
			and d.func.id == "require_perm"
		]
		self.assertEqual(len(perm_decs), 1)
		args = [ast.literal_eval(a) for a in perm_decs[0].args]
		self.assertEqual(args, ["Guest", "handle_guests"])

	def test_validate_guest_name_rules_and_unicode_support(self):
		validate = self.env.guest_mod.validate_guest_name
		for valid, expected in (
			("  José   da Silva ", "José da Silva"),
			("Jean-Luc O'Connor", "Jean-Luc O'Connor"),
			("O\u2019Brien, Jr.", "O\u2019Brien, Jr."),
			("أحمد علي", "أحمد علي"),
			("आदित्य शर्मा", "आदित्य शर्मा"),
			("田中太郎", "田中太郎"),
			("A" * 140, "A" * 140),
		):
			self.assertEqual(validate(valid), expected)

		for bad in (
			None,
			"",
			"   ",
			"A" * 141,
			"Bad\nName",
			"Bad\rName",
			"Bad\x00Name",
			"Bad\u202eName",
			"<script>alert(1)</script>",
			"=CMD|' /C calc'!A0",
			"John; DROP TABLE Guest",
			"12345",
			"---",
		):
			with self.assertRaises(_ValidationError, msg=f"Should reject {bad!r}"):
				validate(bad)

	def test_update_guest_name_validation_and_permissions(self):
		with self.assertRaises(_ValidationError):
			self.env.update_guest_name("   ", reservation="RES-001")
		with self.assertRaises(_ValidationError):
			self.env.update_guest_name("A" * 141, reservation="RES-001")
		with self.assertRaises(_ValidationError):
			self.env.update_guest_name("Bad\nName", reservation="RES-001")
		with self.assertRaises(_ValidationError):
			self.env.update_guest_name("Valid Name")
		with self.assertRaises(_ValidationError):
			self.env.update_guest_name("Valid Name", reservation="RES-001", guest="G-999")
		with self.assertRaises(_ValidationError):
			self.env.update_guest_name("Valid Name", guest="G-MISSING")

		self.env.access_state["can_see_guest"] = False
		with self.assertRaises(_PermissionError):
			self.env.update_guest_name("Valid Name", guest="G-001")

		self.env.access_state["can_see_guest"] = True
		self.env.access_state["property_access_ok"] = False
		with self.assertRaises(_PermissionError):
			self.env.update_guest_name("Valid Name", reservation="RES-001")


if __name__ == "__main__":
	unittest.main()
