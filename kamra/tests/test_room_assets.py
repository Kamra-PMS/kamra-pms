"""Room assets: the hotel's own rooms x items sheet, housekeeping's count,
and the missing-item decision at checkout (kamra.room_assets)."""

from __future__ import annotations

import frappe

from kamra import room_assets as ra
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	guest_folio,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

STOLEN = "Stolen / Damaged Items"

# laid out like a hotel's paper checklist: a title, a group row merged over
# its items, the item row, then one row per room; notes columns at the end
SHEET = [
	["HOTEL - ROOM INVENTORY & CLEANING CHECKLIST", None, None, None, None, None, None],
	["Room", "Bedding", None, "Electronics", "Bathroom", "Verification", None],
	["Room No.", "Bed Sheet", "Pillow", "TV Remote", "Bath Towel", "Remarks", "Minibar"],
	[101, 2, 4, 1, 2, None, None],
	[102, 2, 4, "NO", 2, "door lock loose", None],
	[999, 1, 1, 1, 1, None, None],
]


class RoomAssetsTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_A, business_date=TODAY)
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)
		self.r101 = make_room(PROP_A, self.rt, "101")
		self.r102 = make_room(PROP_A, self.rt, "102")

	def items(self):
		return {i.item_name: i.name for i in ra._items(PROP_A)}

	def qty(self, room, item_name):
		return ra._quantities(PROP_A).get(room, {}).get(self.items()[item_name], 0)

	def imported(self):
		return ra.apply_sheet(PROP_A, SHEET)

	def check_in(self):
		return make_reservation(PROP_A, self.rt, d(-1), d(1), status="Checked In", room=self.r101)


class TestSheet(RoomAssetsTestCase):
	def test_reads_the_hotels_own_layout(self):
		out = ra.parse_sheet(SHEET, {"101", "102"})
		self.assertEqual(out["items"], [("Bed Sheet", "Bedding"), ("Pillow", "Bedding"),
		                                ("TV Remote", "Electronics"), ("Bath Towel", "Bathroom")])
		self.assertEqual(out["cells"]["102"]["TV Remote"], 0)  # NO
		self.assertEqual(out["cells"]["101"]["Pillow"], 4)
		self.assertEqual(out["unknown_rooms"], ["999"])

	def test_import_fills_the_sheet_and_is_safe_to_repeat(self):
		out = self.imported()
		self.assertEqual((out["new_items"], out["rooms"]), (4, 2))
		self.assertEqual(self.qty(self.r101, "Pillow"), 4)
		self.assertEqual(self.qty(self.r102, "TV Remote"), 0)
		again = self.imported()
		self.assertEqual((again["new_items"], again["changed"]), (0, 0))

	def test_items_are_the_hotels_own(self):
		self.imported()
		ra.save_asset_item(PROP_A, "Iron Box", "Electronics", quantity=1, room_type=self.rt)
		self.assertEqual(self.qty(self.r101, "Iron Box"), 1)
		self.assertEqual(self.qty(self.r102, "Iron Box"), 1)
		with self.assertRaises(frappe.ValidationError):
			ra.save_asset_item(PROP_A, "iron box", "Other")
		ra.save_asset_item(PROP_A, "Bath Towel (large)", "Bathroom", item=self.items()["Bath Towel"])
		self.assertIn("Bath Towel (large)", self.items())

	def test_edit_a_cell_and_remove_an_item(self):
		self.imported()
		ra.set_room_assets(PROP_A, [{"room": self.r101, "item": self.items()["Bed Sheet"], "quantity": 3}])
		self.assertEqual(self.qty(self.r101, "Bed Sheet"), 3)
		ra.remove_asset_item(self.items()["Pillow"])
		self.assertNotIn("Pillow", self.items())

	def test_only_this_module_writes(self):
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc({"doctype": "Room Asset Item", "property": PROP_A,
			                "item_name": "Lamp"}).insert(ignore_permissions=True)


class TestCount(RoomAssetsTestCase):
	def setUp(self):
		super().setUp()
		self.imported()
		self.ids = self.items()
		self.check_in()
		make_reservation(PROP_A, self.rt, d(-1), d(1), status="Checked In", room=self.r102)

	def counts(self, **over):
		base = {"Bed Sheet": 2, "Pillow": 4, "TV Remote": 1, "Bath Towel": 2}
		base.update(over)
		return {self.ids[k.replace("_", " ")]: v for k, v in base.items()}

	def test_all_present(self):
		out = ra.record_room_count(self.r101, self.counts())
		self.assertEqual((out["status"], out["missing"]), ("All present", []))

	def test_fewer_is_missing_and_the_sheet_stays(self):
		out = ra.record_room_count(self.r101, self.counts(Bath_Towel=1))
		self.assertEqual(out["status"], "Items missing")
		self.assertEqual(out["missing"], ["Bath Towel x1"])
		self.assertEqual(self.qty(self.r101, "Bath Towel"), 2)

	def test_a_room_with_no_guest_is_only_viewed(self):
		r103 = make_room(PROP_A, self.rt, "103")
		ra.save_asset_item(PROP_A, "Iron Box", "Electronics", quantity=1, rooms=[r103])
		listed = ra.room_asset_list(r103)
		self.assertIsNone(listed["stay"])
		self.assertTrue(listed["items"])
		with self.assertRaises(frappe.ValidationError):
			ra.record_room_count(r103, {self.items()["Iron Box"]: 1})
		self.assertIsNotNone(ra.room_asset_list(self.r101)["stay"])
		self.assertNotIn(r103, ra.asset_sheet(PROP_A)["stays"])

	def test_a_count_never_changes_the_admins_sheet(self):
		with self.assertRaises(frappe.ValidationError):
			ra.record_room_count(self.r101, self.counts(Bed_Sheet=3))
		self.assertEqual(self.qty(self.r101, "Bed Sheet"), 2)

	def test_only_an_admin_edits_the_sheet(self):
		from kamra.authz import perm_roles
		for fn in (ra.save_asset_item, ra.add_asset_items, ra.remove_asset_item,
		           ra.set_room_assets, ra.remove_asset_room, ra.import_asset_sheet):
			self.assertEqual(fn._kamra_perm, ("Property", "configure"), fn.__name__)
		roles = perm_roles("Property", "configure")
		self.assertNotIn("Housekeeping", roles)
		self.assertNotIn("Housekeeping Supervisor", roles)
		self.assertEqual(ra.record_room_count._kamra_perm, ("Housekeeping Task", "do_housekeeping"))

	def test_every_item_the_room_holds_is_counted(self):
		c = self.counts()
		del c[self.ids["Pillow"]]
		with self.assertRaises(frappe.ValidationError):
			ra.record_room_count(self.r101, c)

	def test_an_item_the_room_lacks_may_be_left_out(self):
		c = self.counts()
		del c[self.ids["TV Remote"]]
		self.assertEqual(ra.record_room_count(self.r102, c)["status"], "All present")


class TestCheckout(RoomAssetsTestCase):
	def setUp(self):
		super().setUp()
		self.imported()
		self.ids = self.items()
		self.res = self.check_in()
		counts = {self.ids["Bed Sheet"]: 2, self.ids["Pillow"]: 4,
		          self.ids["TV Remote"]: 0, self.ids["Bath Towel"]: 1}
		self.count = ra.record_room_count(self.r101, counts)["count"]

	def missing(self):
		return {m["item_name"]: m for m in ra.stay_asset_check(self.res.name)["count"]["missing"]}

	def stolen_lines(self):
		return [c for c in frappe.get_doc("Folio", guest_folio(self.res.name)).charges
		        if c.charge_type == STOLEN]

	def test_checkout_sees_what_is_missing(self):
		out = ra.stay_asset_check(self.res.name)
		self.assertTrue(out["enabled"])
		self.assertEqual(set(self.missing()), {"TV Remote", "Bath Towel"})
		self.assertEqual(self.missing()["Bath Towel"]["short"], 1)

	def test_charging_needs_the_confirmed_tick(self):
		line = self.missing()["TV Remote"]["line"]
		with self.assertRaises(frappe.ValidationError):
			ra.settle_missing_item(self.count, line, charge=1, confirmed=0, amount=300)
		self.assertEqual(self.stolen_lines(), [])

	def test_charge_goes_on_the_bill_at_the_typed_amount(self):
		line = self.missing()["TV Remote"]["line"]
		ra.settle_missing_item(self.count, line, charge=1, confirmed=1, amount=350)
		lines = self.stolen_lines()
		self.assertEqual(len(lines), 1)
		self.assertEqual(lines[0].amount, 350)
		self.assertIn("TV Remote", lines[0].description)
		self.assertEqual(self.missing()["TV Remote"]["decision"], "Charged")
		with self.assertRaises(frappe.ValidationError):
			ra.settle_missing_item(self.count, line, charge=1, confirmed=1, amount=350)

	def test_not_charging_is_recorded_and_settles(self):
		for m in self.missing().values():
			ra.settle_missing_item(self.count, m["line"], charge=0)
		self.assertEqual(self.stolen_lines(), [])
		self.assertEqual(frappe.db.get_value("Room Asset Count", self.count, "status"), "Settled")

	def test_no_items_listed_hides_it(self):
		frappe.db.set_value("Room Asset Item", {"property": PROP_A}, "disabled", 1)
		self.assertFalse(ra.stay_asset_check(self.res.name)["enabled"])


class TestSheetRooms(RoomAssetsTestCase):
	"""An item says where it goes; rooms join the sheet when they hold items."""

	def setUp(self):
		super().setUp()
		self.r103 = make_room(PROP_A, self.rt, "103")
		self.dlx = make_room_type(PROP_A, "DLX", base_price=2000)
		self.r201 = make_room(PROP_A, self.dlx, "201")
		self.r202 = make_room(PROP_A, self.dlx, "202")

	def on_sheet(self):
		return [r.room_number for r in ra.asset_sheet(PROP_A)["rooms"]]

	def test_no_room_is_on_the_sheet_by_itself(self):
		self.assertEqual(self.on_sheet(), [])
		self.imported()  # 101 and 102 are in the file
		self.assertEqual(self.on_sheet(), ["101", "102"])

	def test_new_item_for_every_room_of_a_room_type(self):
		self.imported()
		out = ra.save_asset_item(PROP_A, "Bathrobe", "Bathroom", quantity=2, room_type=self.dlx)
		self.assertEqual(out["rooms"], 2)
		self.assertEqual(self.on_sheet(), ["101", "102", "201", "202"])
		self.assertEqual(self.qty(self.r201, "Bathrobe"), 2)
		self.assertEqual(self.qty(self.r101, "Bathrobe"), 0)

	def test_new_item_for_single_rooms(self):
		ra.save_asset_item(PROP_A, "Iron Box", "Electronics", quantity=1, rooms=[self.r103])
		self.assertEqual(self.on_sheet(), ["103"])
		self.assertEqual(self.qty(self.r103, "Iron Box"), 1)

	def test_an_item_goes_into_more_rooms_later(self):
		self.imported()
		ra.save_asset_item(PROP_A, "Pillow", "Bedding", item=self.items()["Pillow"],
		                   quantity=4, rooms=[self.r103])
		self.assertEqual(self.qty(self.r103, "Pillow"), 4)
		self.assertEqual(self.qty(self.r101, "Pillow"), 4)

	def test_placing_needs_how_many(self):
		with self.assertRaises(frappe.ValidationError):
			ra.save_asset_item(PROP_A, "Iron Box", "Electronics", rooms=[self.r103])

	def test_remove_a_room(self):
		self.imported()
		ra.remove_asset_room(self.r102)
		self.assertEqual(self.on_sheet(), ["101"])
		self.assertEqual(ra._quantities(PROP_A).get(self.r102), None)
		with self.assertRaises(frappe.ValidationError):
			ra.record_room_count(self.r102, {})

	def test_checkout_ignores_a_room_off_the_sheet(self):
		self.imported()
		res = make_reservation(PROP_A, self.rt, d(-1), d(1), status="Checked In", room=self.r103)
		self.assertFalse(ra.stay_asset_check(res.name)["enabled"])


class TestRoomsToCount(RoomAssetsTestCase):
	"""Housekeeping's list: today's departures on the sheet, counted or not."""

	def test_a_guest_leaving_today_is_on_the_list_until_counted(self):
		from frappe.utils import add_days, nowdate
		self.imported()
		res = make_reservation(PROP_A, self.rt, add_days(nowdate(), -2), nowdate(),
		                       status="Checked In", room=self.r101)
		later = make_reservation(PROP_A, self.rt, add_days(nowdate(), -1), add_days(nowdate(), 2),
		                         status="Checked In", room=self.r102)
		rows = {r["reservation"]: r for r in ra.rooms_to_count(PROP_A)}
		self.assertIn(res.name, rows)
		self.assertNotIn(later.name, rows)
		self.assertFalse(rows[res.name]["counted"])
		full = {i: q for i, q in ra._quantities(PROP_A)[self.r101].items()}
		ra.record_room_count(self.r101, full)
		self.assertTrue({r["reservation"]: r for r in ra.rooms_to_count(PROP_A)}[res.name]["counted"])


class TestAddSeveralItems(RoomAssetsTestCase):
	def test_several_items_into_a_room_type(self):
		out = ra.add_asset_items(PROP_A, [
			{"item_name": "Iron Box", "group_name": "Electronics", "quantity": 1},
			{"item_name": "Bathrobe", "group_name": "Bathroom", "quantity": 2},
		], room_type=self.rt)
		self.assertEqual(len(out["items"]), 2)
		self.assertEqual(self.qty(self.r101, "Iron Box"), 1)
		self.assertEqual(self.qty(self.r102, "Bathrobe"), 2)

	def test_one_bad_row_saves_none(self):
		with self.assertRaises(frappe.ValidationError):
			ra.add_asset_items(PROP_A, [
				{"item_name": "Iron Box", "group_name": "Electronics", "quantity": 1},
				{"item_name": "iron box", "group_name": "Other", "quantity": 1},
			], rooms=[self.r101])
		self.assertEqual(self.items(), {})
