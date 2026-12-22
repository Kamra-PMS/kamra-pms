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
			"Reservation": {"guest", "guest_name", "property"},
			"Folio": {"guest", "guest_name"},
			"Service Ticket": {"guest", "guest_name"},
			"Itinerary": {"guest", "guest_name"},
			"Guest Review": {"guest", "guest_name"},
			"Laundry Order": {"reservation", "guest_name"},
			"Guest": {"first_name", "last_name", "full_name"},
		}
		self.records: dict[str, dict[str, dict]] = {dt: {} for dt in self.doctypes}
		self.set_value_calls: list[tuple] = []

	def exists(self, doctype: str, name: str | None = None):
		if doctype == "DocType":
			return name in self.doctypes
		return name in self.records.get(doctype, {})

	def get_all(self, doctype: str, filters=None, pluck=None, order_by=None):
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
				else:
					if val != cond:
						ok = False
						break
			if ok:
				matches.append(row_name if pluck == "name" else dict(data, name=row_name))
		return matches

	def set_value(self, doctype: str, name: str, fieldname, value=None, update_modified=True):
		self.set_value_calls.append((doctype, name, fieldname, value, update_modified))
		row = self.records.setdefault(doctype, {}).setdefault(name, {"name": name})
		if isinstance(fieldname, dict):
			row.update(fieldname)
		else:
			row[fieldname] = value

	def get_value(self, doctype: str, filters=None, fieldname=None, as_dict=False, order_by=None):
		rows = self.get_all(doctype, filters=filters)
		if not rows:
			return None
		row = rows[0]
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


_STUBBED: dict[str, types.ModuleType | None] = {}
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


def _load_update_guest_name_func(fake_frappe):
	"""Extract update_guest_name from kamra/api.py without importing full Frappe app."""
	source = _API_PATH.read_text(encoding="utf-8")
	tree = ast.parse(source, filename=str(_API_PATH))
	func_node = None
	for node in tree.body:
		if isinstance(node, ast.FunctionDef) and node.name == "update_guest_name":
			func_node = node
			break
	assert func_node is not None, "update_guest_name not found in kamra/api.py"
	func_node.decorator_list = []
	mod_ast = ast.Module(body=[func_node], type_ignores=[])
	ns = {
		"frappe": fake_frappe,
		"_": fake_frappe._,
	}
	exec(compile(mod_ast, str(_API_PATH), "exec"), ns)
	return ns["update_guest_name"]


def _build_env():
	db = _FakeDB()
	docs: dict[tuple[str, str], _FakeDoc] = {}
	error_logs: list[tuple[str, str]] = []
	action_logs: list[tuple] = []
	access_state = {"can_see_guest": True, "property_access_ok": True}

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
	update_fn = _load_update_guest_name_func(frappe_mod)
	return types.SimpleNamespace(
		frappe=frappe_mod,
		db=db,
		docs=docs,
		error_logs=error_logs,
		action_logs=action_logs,
		access_state=access_state,
		guest_mod=guest_mod,
		update_guest_name=update_fn,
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
		}
		db.records["Reservation"]["RES-001"] = {
			"name": "RES-001",
			"property": "PROP-1",
			"guest": "G-001",
			"guest_name": "Ana Silv",
			"status": "Confirmed",
		}
		db.records["Reservation"]["RES-002"] = {
			"name": "RES-002",
			"property": "PROP-1",
			"guest": "G-001",
			"guest_name": "Ana Silva",  # already up to date
			"status": "Checked Out",
		}
		db.records["Folio"]["FOL-001"] = {
			"name": "FOL-001",
			"guest": "G-001",
			"guest_name": "Ana Silv",
		}
		db.records["Service Ticket"]["TKT-001"] = {
			"name": "TKT-001",
			"guest": "G-001",
			"guest_name": "Ana Silv",
		}
		db.records["Itinerary"]["ITN-001"] = {
			"name": "ITN-001",
			"guest": "G-001",
			"guest_name": "Ana Silv",
		}
		db.records["Guest Review"]["REV-001"] = {
			"name": "REV-001",
			"guest": "G-001",
			"guest_name": "Ana Silv",
		}
		db.records["Laundry Order"]["LND-001"] = {
			"name": "LND-001",
			"reservation": "RES-001",
			"guest_name": "Ana Silv",
		}

	def tearDown(self):
		for k, orig in self.env.prev.items():
			if orig is None:
				sys.modules.pop(k, None)
			else:
				sys.modules[k] = orig
		sys.modules.pop("kamra.kamra.doctype.guest.guest", None)

	def test_sync_guest_name_updates_all_linked_doctypes_without_touching_modified(self):
		synced = self.env.guest_mod.sync_guest_name("G-001", "  Ana   Silva ")
		self.assertEqual(
			synced,
			{
				"Reservation": 1,
				"Folio": 1,
				"Service Ticket": 1,
				"Itinerary": 1,
				"Guest Review": 1,
				"Laundry Order": 1,
			},
		)
		self.assertEqual(self.env.db.records["Reservation"]["RES-001"]["guest_name"], "Ana Silva")
		self.assertEqual(self.env.db.records["Folio"]["FOL-001"]["guest_name"], "Ana Silva")
		self.assertEqual(self.env.db.records["Laundry Order"]["LND-001"]["guest_name"], "Ana Silva")
		# Every update preserved modified timestamp
		self.assertTrue(all(call[4] is False for call in self.env.db.set_value_calls))
		# RES-002 already matched and was skipped
		updated_res = [c[1] for c in self.env.db.set_value_calls if c[0] == "Reservation"]
		self.assertEqual(updated_res, ["RES-001"])

	def test_guest_on_update_syncs_only_when_changed_and_not_skipped(self):
		guest = self.env.guest_mod.Guest()
		guest.name = "G-001"
		guest.full_name = "Ana Silva"
		guest.flags = types.SimpleNamespace(skip_guest_name_sync=False)
		guest.has_value_changed = lambda field: field == "full_name"
		guest.on_update()
		self.assertEqual(self.env.db.records["Reservation"]["RES-001"]["guest_name"], "Ana Silva")

		self.env.db.set_value_calls.clear()
		guest.flags.skip_guest_name_sync = True
		guest.full_name = "Ana Souza"
		guest.on_update()
		self.assertEqual(self.env.db.set_value_calls, [])

		guest.flags.skip_guest_name_sync = False
		guest.has_value_changed = lambda field: False
		guest.on_update()
		self.assertEqual(self.env.db.set_value_calls, [])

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
		self.assertEqual(self.env.db.records["Laundry Order"]["LND-001"]["guest_name"], "Maria da Silva")

		# Single-word name sets empty last_name
		single = self.env.update_guest_name("Madonna", guest="G-001")
		self.assertTrue(single["changed"])
		self.assertEqual(guest_doc.first_name, "Madonna")
		self.assertEqual(guest_doc.last_name, "")

	def test_update_guest_name_is_idempotent(self):
		out = self.env.update_guest_name("  Ana   Silv ", reservation="RES-001")
		self.assertTrue(out["ok"])
		self.assertFalse(out["changed"])
		self.assertEqual(self.env.docs[("Guest", "G-001")].saved, 0)
		self.assertEqual(self.env.docs[("Guest", "G-001")].comments, [])
		self.assertEqual(self.env.action_logs, [])
		# Stale RES-002 gets reconciled even on idempotent call
		self.assertEqual(self.env.db.records["Reservation"]["RES-002"]["guest_name"], "Ana Silv")

	def test_update_guest_name_validation_and_permissions(self):
		with self.assertRaises(_ValidationError):
			self.env.update_guest_name("   ", reservation="RES-001")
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
