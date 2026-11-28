import copy
import importlib.util
import sys
import types
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch


class Refused(Exception):
	pass


class PriceConfirm(Exception):
	pass


class Row(dict):
	def __getattr__(self, name):
		return self.get(name)


class Document:
	def __init__(self, **values):
		self.__dict__.update(values)
		self.flags = Row()

	def __getattr__(self, key):
		return None

	def get(self, key, default=None):
		return self.__dict__.get(key, default)

	def get_doc_before_save(self):
		return self.get("_old")


class Store:
	def __init__(self, room_count=5):
		self.property = Row(name="P", overbooking_pct=0)
		self.types = [Row(name="RT-STD", property="P", room_category="Room", overbooking_pct=0)]
		self.rooms = [
			Row(name=f"R-{101 + i}", property="P", room_type="RT-STD", housekeeping_status="Ready")
			for i in range(room_count)
		]
		self.blocks = []
		self.bookings = []
		self.groups = []
		self.group_blocks = []
		self.units = []
		self.links = []
		self.monthly_quotas = []
		self.events = []
		self.on_lock = None
		self.has_quota_table = True

	def lock(self, prop):
		self.events.append(("lock", prop))
		if self.on_lock:
			fn, self.on_lock = self.on_lock, None
			fn()

	def table_exists(self, doctype):
		if doctype == "Monthly Room Quota":
			return self.has_quota_table
		return True

	def exists(self, doctype, name=None):
		if doctype == "DocType" and name == "Sellable Unit":
			return bool(self.units)
		return False

	def get_value(self, doctype, name, field=None, as_dict=False, for_update=False):
		if doctype == "Room Type":
			row = next((t for t in self.types if t["name"] == name), None)
			return row.get(field) if row and field else row
		return None

	def sql(self, query, params=None, as_dict=False):
		params = params or {}
		if "FROM `tabProperty`" in query:
			return [copy.deepcopy(self.property)] if params.get("property") == self.property["name"] else []
		if "FROM `tabRoom Type`" in query:
			return [copy.deepcopy(r) for r in self.types if r["property"] == params.get("property")]
		if "FROM `tabRoom`" in query:
			return [copy.deepcopy(r) for r in self.rooms if r["property"] == params.get("property")]
		if "FROM `tabRoom Block`" in query:
			return [
				copy.deepcopy(r) for r in self.blocks
				if r["property"] == params.get("property")
				and r.get("block_status", "Active") == "Active"
				and str(r["from_date"]) < str(params["end"])
				and str(r["to_date"]) > str(params["start"])
			]
		if "FROM `tabReservation`" in query:
			return [
				copy.deepcopy(r) for r in self.bookings
				if r["property"] == params.get("property")
				and r["status"] in ("Confirmed", "Checked In", "Held", "Pending Payment", "Checked Out")
				and str(r["check_in_date"]) < str(params["end"])
				and max(str(r["check_out_date"]), str(date.fromisoformat(str(r["check_in_date"])) + timedelta(days=1))) > str(params["start"])
			]
		if "FROM `tabGroup Booking`" in query:
			return []
		if "FROM `tabGroup Room Block`" in query:
			return []
		if "FROM `tabMonthly Room Quota`" in query:
			return [
				copy.deepcopy(q) for q in self.monthly_quotas
				if q["property"] == params.get("property")
				and q.get("status", "Active") == "Active"
				and str(q["from_date"]) < str(params["end"])
				and str(q["to_date"]) > str(params["start"])
			]
		return []


def _load_modules(store):
	root = Path(__file__).parents[1]
	fake_frappe = types.ModuleType("frappe")
	fake_frappe._ = lambda msg: msg
	fake_frappe.ValidationError = Refused
	fake_frappe.PermissionError = Refused
	fake_frappe.whitelist = lambda *a, **k: (lambda fn: fn) if not (a and callable(a[0])) else a[0]
	fake_frappe.db = store
	fake_frappe.session = Row(user="desk@example.com")

	def throw(msg, exc=None, title=None):
		raise (exc or Refused)(msg)

	fake_frappe.throw = throw
	fake_utils = types.ModuleType("frappe.utils")
	fake_utils.getdate = lambda v: v if isinstance(v, date) and not isinstance(v, datetime) else date.fromisoformat(str(v)[:10])
	fake_utils.nowdate = lambda: "2026-11-28"
	fake_utils.now_datetime = lambda: datetime(2026, 11, 28, 12, 0, 0)
	fake_utils.add_days = lambda d, n: fake_utils.getdate(d) + timedelta(days=int(n))
	fake_utils.cint = lambda v: int(v or 0)
	fake_frappe.utils = fake_utils

	fake_authz = types.ModuleType("kamra.authz")
	fake_authz.assert_property_access = lambda prop: None
	fake_authz.require_perm = lambda *a, **k: (lambda fn: fn)

	fake_res_mod = types.ModuleType("kamra.kamra.doctype.reservation.reservation")
	fake_res_mod.lock_property_for_inventory = store.lock

	fake_state = types.ModuleType("kamra.reservation_state")
	fake_state.LIVE_STATUSES = ("Confirmed", "Checked In", "Held", "Pending Payment")

	pkg_kamra = types.ModuleType("kamra")
	pkg_kamra.__path__ = [str(root)]
	pkg_sub = types.ModuleType("kamra.kamra")
	pkg_sub.__path__ = [str(root / "kamra")]
	pkg_dt = types.ModuleType("kamra.kamra.doctype")
	pkg_dt.__path__ = [str(root / "kamra/doctype")]
	pkg_res_pkg = types.ModuleType("kamra.kamra.doctype.reservation")
	pkg_res_pkg.__path__ = [str(root / "kamra/doctype/reservation")]

	modules = {
		"frappe": fake_frappe,
		"frappe.utils": fake_utils,
		"kamra": pkg_kamra,
		"kamra.kamra": pkg_sub,
		"kamra.kamra.doctype": pkg_dt,
		"kamra.kamra.doctype.reservation": pkg_res_pkg,
		"kamra.kamra.doctype.reservation.reservation": fake_res_mod,
		"kamra.authz": fake_authz,
		"kamra.reservation_state": fake_state,
	}

	def load(name, rel):
		spec = importlib.util.spec_from_file_location(name, root / rel)
		mod = importlib.util.module_from_spec(spec)
		modules[name] = mod
		return spec, mod

	occ_spec, occ_mod = load("kamra.occupancy", "occupancy.py")
	mq_spec, mq_mod = load("kamra.monthly_quota", "monthly_quota.py")
	with patch.dict(sys.modules, modules):
		occ_spec.loader.exec_module(occ_mod)
		mq_spec.loader.exec_module(mq_mod)
	return occ_mod, mq_mod, modules


class TestFlexibleMonthlyQuota(unittest.TestCase):
	def test_quota_math_assigning_room_never_double_counts(self):
		store = Store(room_count=100)
		occ, mq, mods = _load_modules(store)
		with patch.dict(sys.modules, mods):
			rooms_by_name = {r["name"]: r for r in store.rooms}
			quotas = [{"room_type": "RT-STD", "quota_rooms": 60, "from_date": "2026-12-01", "to_date": "2027-01-01", "status": "Active"}]
			blocks = []
			self.assertEqual(mq.unassigned_monthly_hold_on_day(quotas, blocks, rooms_by_name, "RT-STD", "2026-12-10"), 60)

			# Assign 15 physical monthly leases -> unassigned hold drops to 45, total monthly = 15 + 45 = 60
			for i in range(15):
				blocks.append({
					"name": f"BLK-{i}", "room": store.rooms[i]["name"],
					"from_date": "2026-12-01", "to_date": "2027-01-01",
					"block_status": "Active", "apartment_lease": f"LEASE-{i}",
				})
			self.assertEqual(mq.assigned_monthly_on_day(blocks, rooms_by_name, "RT-STD", "2026-12-10"), 15)
			self.assertEqual(mq.unassigned_monthly_hold_on_day(quotas, blocks, rooms_by_name, "RT-STD", "2026-12-10"), 45)

			# Assign all 60 -> unassigned hold is 0, total monthly = 60
			for i in range(15, 60):
				blocks.append({
					"name": f"BLK-{i}", "room": store.rooms[i]["name"],
					"from_date": "2026-12-01", "to_date": "2027-01-01",
					"block_status": "Active", "apartment_lease": f"LEASE-{i}",
				})
			self.assertEqual(mq.unassigned_monthly_hold_on_day(quotas, blocks, rooms_by_name, "RT-STD", "2026-12-10"), 0)

	def test_quota_blocks_excess_daily_reservations_and_allows_lease_assignment(self):
		store = Store(room_count=5)
		occ, mq, mods = _load_modules(store)
		with patch.dict(sys.modules, mods):
			# Hold 3 of 5 rooms for flexible monthly quota -> only 2 sellable for daily
			qdoc = Document(
				name="MQ-1", property="P", room_type="RT-STD",
				quota_rooms=3, from_date="2026-12-01", to_date="2026-12-31", status="Active",
			)
			mq.assert_monthly_quota_inventory(qdoc)
			store.monthly_quotas.append({
				"name": "MQ-1", "property": "P", "room_type": "RT-STD",
				"quota_rooms": 3, "from_date": "2026-12-01", "to_date": "2026-12-31", "status": "Active",
			})

			# 2 daily reservations succeed
			for idx in range(2):
				res = Document(
					name=f"RES-{idx}", property="P", room_type="RT-STD", room=f"R-{101 + idx}",
					status="Confirmed", check_in_date="2026-12-05", check_out_date="2026-12-08",
				)
				occ.assert_reservation_inventory(res)
				store.bookings.append(dict(res.__dict__))

			# 3rd daily reservation is refused because 3 rooms are held by flexible monthly quota
			res3 = Document(
				name="RES-3", property="P", room_type="RT-STD", room="R-103",
				status="Confirmed", check_in_date="2026-12-05", check_out_date="2026-12-08",
			)
			with self.assertRaises(Refused):
				occ.assert_reservation_inventory(res3)

			# Assigning a physical room to a monthly lease (apartment_lease set) succeeds without double-counting
			lease_blk = Document(
				name="BLK-LEASE-1", property="P", room="R-103",
				from_date="2026-12-01", to_date="2026-12-31",
				block_status="Active", apartment_lease="LEASE-1",
			)
			occ.assert_room_block_inventory(lease_blk)
			store.blocks.append(dict(lease_blk.__dict__))

			# Adding a non-lease Maintenance block on R-104 would displace the remaining monthly quota -> refused
			maint_blk = Document(
				name="BLK-MAINT-1", property="P", room="R-104",
				from_date="2026-12-05", to_date="2026-12-08",
				block_status="Active", apartment_lease=None,
			)
			with self.assertRaises(Refused):
				occ.assert_room_block_inventory(maint_blk)

	def test_concurrent_booking_at_property_lock_boundary_is_serialized(self):
		store = Store(room_count=2)
		occ, mq, mods = _load_modules(store)
		with patch.dict(sys.modules, mods):
			store.monthly_quotas.append({
				"name": "MQ-1", "property": "P", "room_type": "RT-STD",
				"quota_rooms": 1, "from_date": "2026-12-01", "to_date": "2026-12-10", "status": "Active",
			})

			# Simulate another booking committing right before our lock completes
			def concurrent_commit():
				store.bookings.append({
					"name": "RES-CONCURRENT", "property": "P", "room_type": "RT-STD", "room": "R-101",
					"status": "Confirmed", "check_in_date": "2026-12-02", "check_out_date": "2026-12-05",
				})

			store.on_lock = concurrent_commit
			res = Document(
				name="RES-LATE", property="P", room_type="RT-STD", room="R-102",
				status="Confirmed", check_in_date="2026-12-02", check_out_date="2026-12-05",
			)
			with self.assertRaises(Refused):
				occ.assert_reservation_inventory(res)
			self.assertEqual(store.events, [("lock", "P")])

	def test_legacy_property_without_quota_table_behaves_identically(self):
		store = Store(room_count=2)
		store.has_quota_table = False
		occ, mq, mods = _load_modules(store)
		with patch.dict(sys.modules, mods):
			for idx in range(2):
				res = Document(
					name=f"RES-{idx}", property="P", room_type="RT-STD", room=f"R-{101 + idx}",
					status="Confirmed", check_in_date="2026-12-05", check_out_date="2026-12-08",
				)
				occ.assert_reservation_inventory(res)
				store.bookings.append(dict(res.__dict__))
			self.assertEqual(mq.monthly_hold_by_night("P", "RT-STD", ["2026-12-05"]), {})

	def test_quota_exceeding_existing_demand_is_refused(self):
		store = Store(room_count=3)
		occ, mq, mods = _load_modules(store)
		with patch.dict(sys.modules, mods):
			store.bookings.append({
				"name": "RES-1", "property": "P", "room_type": "RT-STD", "room": "R-101",
				"status": "Confirmed", "check_in_date": "2026-12-10", "check_out_date": "2026-12-12",
			})
			# 3 rooms total, 1 booked on Dec 10-12 -> quota of 3 overlaps and must be refused
			qdoc = Document(
				name="MQ-OVER", property="P", room_type="RT-STD",
				quota_rooms=3, from_date="2026-12-01", to_date="2026-12-31", status="Active",
			)
			with self.assertRaises(Refused):
				mq.assert_monthly_quota_inventory(qdoc)

	def test_move_reservation_expected_amount_guard(self):
		# Verify the exact stale-price check contract in kamra/api.py
		api_src = (Path(__file__).parents[1] / "api.py").read_text(encoding="utf-8")
		self.assertIn("expected_amount: float | None = None", api_src)
		self.assertIn("lock_property_for_inventory(doc.property)", api_src)
		self.assertIn("The stay total changed from {0} to {1} while confirming.", api_src)


if __name__ == "__main__":
	unittest.main()
