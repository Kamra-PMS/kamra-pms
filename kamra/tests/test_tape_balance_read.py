"""The tape and the Today board show a due-out guest's balance as check-out
will find it, with the nights the night audit has not posted yet. They used to
post those nights inside a savepoint and roll back on every load; now they are
priced onto loaded copies of the bill and nothing is written. The figures must
be the same to the cent as posting them."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra import api


class TestTapeBalanceRead(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"

	def hotel(self, rooms=2, **fields):
		prop = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST TAPE " + frappe.generate_hash(length=8), **fields}
		).insert(ignore_permissions=True).name
		rt = frappe.get_doc({"doctype": "Room Type", "property": prop,
			"room_type_code": "TWN", "room_type_name": "Twin", "base_price": 4000,
			"tax_percent": 12, "adults_capacity": 2}).insert(ignore_permissions=True).name
		for n in range(rooms):
			frappe.get_doc({"doctype": "Room", "property": prop, "room_type": rt,
				"room_number": str(101 + n), "housekeeping_status": "Clean"}
			).insert(ignore_permissions=True)
		return prop, rt

	def stay(self, prop, rt, nights=3, advance=1000, **kw):
		"""In house, no night on the bill yet."""
		res = api.create_booking(prop, rt, nowdate(), str(add_days(nowdate(), nights)),
		                         "Tape Guest", adults=2, **kw)["reservation"]
		if advance:
			api.record_advance(res, advance)
		api.check_in(res, room=frappe.db.get_value("Reservation", res, "room"))
		return res

	def meal_plan(self, prop):
		return frappe.get_doc({"doctype": "Meal Plan", "property": prop, "code": "CP",
			"label": "Breakfast", "price_per_adult": 350, "price_per_child": 0}
		).insert(ignore_permissions=True).name

	def voucher(self, prop):
		code = "TAPE" + frappe.generate_hash(length=4).upper()
		frappe.get_doc({"doctype": "Discount Voucher", "property": prop,
			"voucher_code": code, "discount_type": "Percent", "value": 10}
		).insert(ignore_permissions=True)
		return code

	def charges(self):
		return frappe.db.count("Folio Charge")

	def assertSame(self, names):
		"""Read-only projection == posting and rolling back, and nothing kept."""
		before = self.charges()
		with patch.object(api, "_posted_projection",
		                  side_effect=AssertionError("posted to project")):
			new = api._checkout_projection(names)
		self.assertEqual(self.charges(), before)
		old = api._posted_projection(names)
		self.assertEqual(self.charges(), before)
		self.assertEqual(set(new), set(old))
		for name in names:
			for key in ("total", "paid", "due"):
				self.assertAlmostEqual(float(new[name][key]), float(old[name][key]),
				                       places=6, msg=f"{name} {key}")
		# and the nights were really there to project
		self.assertTrue(all(float(old[n].total) > 0 for n in names))

	def test_room_only(self):
		prop, rt = self.hotel()
		self.assertSame([self.stay(prop, rt)])

	def test_levy(self):
		prop, rt = self.hotel(room_levy_percent=10, room_levy_taxable=1)
		self.assertSame([self.stay(prop, rt)])

	def test_tax_and_levy_inclusive_rate(self):
		prop, rt = self.hotel(rates_include_tax=1, rates_include_levy=1,
		                      room_levy_percent=10, room_levy_taxable=1)
		self.assertSame([self.stay(prop, rt)])

	def test_meal_plan(self):
		prop, rt = self.hotel()
		self.assertSame([self.stay(prop, rt, meal_plan=self.meal_plan(prop))])

	def test_discount(self):
		prop, rt = self.hotel(room_levy_percent=10, room_levy_taxable=1)
		self.assertSame([self.stay(prop, rt, voucher_code=self.voucher(prop))])

	def test_company_pays_the_room(self):
		prop, rt = self.hotel()
		company = frappe.get_doc({"doctype": "Corporate Account", "credit_allowed": 1,
			"company_name": "Tape Co " + frappe.generate_hash(length=6)}
		).insert(ignore_permissions=True).name
		res = self.stay(prop, rt, meal_plan=self.meal_plan(prop), company=company)
		before = self.charges()
		new = api._checkout_projection([res])
		self.assertEqual(self.charges(), before)
		old = api._posted_projection([res])
		for key in ("total", "paid", "due"):
			self.assertAlmostEqual(float(new[res][key]), float(old[res][key]), places=6)

	def test_several_stays_and_some_nights_already_billed(self):
		from kamra.folio import post_room_night
		prop, rt = self.hotel(rooms=3, room_levy_percent=5, room_levy_taxable=0)
		names = [self.stay(prop, rt, meal_plan=self.meal_plan(prop)),
		         self.stay(prop, rt, 2, advance=0),
		         self.stay(prop, rt, 4, voucher_code=self.voucher(prop))]
		post_room_night(frappe.get_doc("Reservation", names[2]), nowdate())
		self.assertSame(names)

	def test_tape_load_writes_nothing(self):
		"""A tape with 20 in-house stays, half of them due out today with two
		nights still to post: count the queries and writes of one load."""
		prop, rt = self.hotel(rooms=20, room_levy_percent=10, room_levy_taxable=1)
		mp = self.meal_plan(prop)
		names = [self.stay(prop, rt, meal_plan=mp if i % 2 else None) for i in range(20)]
		for name in names[:10]:  # due out today, two nights unposted
			frappe.db.set_value("Reservation", name, {
				"check_in_date": add_days(nowdate(), -2), "check_out_date": nowdate()})

		def load():
			seen = []
			real = frappe.db.sql

			def sql(query, *a, **kw):
				seen.append(str(query).lstrip().split(None, 1)[0].upper())
				return real(query, *a, **kw)
			with patch.object(frappe.db, "sql", side_effect=sql):
				tape = api.tape_chart(prop, add_days(nowdate(), -3), 7)
			writes = [q for q in seen if q in (
				"INSERT", "UPDATE", "DELETE", "SAVEPOINT", "ROLLBACK", "RELEASE")]
			return tape, len(seen), len(writes)

		new_tape, new_queries, new_writes = load()
		with patch.object(api, "_checkout_projection", api._posted_projection):
			old_tape, old_queries, old_writes = load()
		print(f"\ntape load, 20 in house / 10 due out: before {old_queries} queries, "
		      f"{old_writes} writes; after {new_queries} queries, {new_writes} writes")
		self.assertEqual(new_writes, 0)
		money = lambda t: {b["name"]: (round(b["paid_total"], 6), round(b["balance_due"], 6))
		                   for r in t["rooms"] for b in r["bookings"]}
		self.assertEqual(money(new_tape), money(old_tape))
		self.assertTrue(any(due for _paid, due in money(new_tape).values()))
