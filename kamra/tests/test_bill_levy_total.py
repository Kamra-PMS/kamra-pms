"""One total per levy on the guest bill, a switch on the bill screen that each
person sets for themselves. Nothing is posted differently: the folio keeps a levy
line for every night and charge. The bill is told which lines to leave out of the
item list, what each levy adds up to and what it was charged on."""

import frappe
from frappe.utils import add_days, flt, nowdate

from kamra import banquet as bq
from kamra import bill_levy
from kamra import pos
from kamra.api import add_folio_charge, create_booking, folio_invoice, void_folio_charge
from kamra.folio import (VOUCHER_ON_LEVY, move_charges, open_folio, post_room_night,
                         split_charge, transfer_charge)
from kamra.localization import pack_for
from kamra.tests.audit_fixtures import make_guest, make_reservation
from kamra.tests.fixtures import PROPERTY, build, enquiry
from kamra.tests.test_levy_extras import HOTELS, StayCase

ROOM_2 = {"kind": "room", "nights": 2}


def item(name, count=1):
	return {"kind": "item", "name": name, "count": count}


class BillTotalCase(StayCase):
	def nights(self, res):
		for night in self.dates[:-1]:
			post_room_night(frappe.get_doc("Reservation", res.name), night)

	def charge(self, prop, folio, description, amount=100000, levy=1):
		rates = [float(r) for r in pack_for(prop).tax_rate_options(prop)]
		tax = 10 if 10 in rates else next(r for r in rates if r)
		add_folio_charge(folio, "Misc", description, amount, gst_rate=tax, levy=levy)

	def row(self, folio, description):
		return frappe.db.get_value("Folio Charge",
		                           {"parent": folio, "description": description})

	def levy_lines(self, folio):
		return frappe.get_all("Folio Charge",
		                      filters={"parent": folio, "charge_type": "Room Levy"},
		                      fields=["name", "amount", "description"])

	def stay_with_nights(self, *args, **kwargs):
		prop, res, folio = self.stay(*args, **kwargs)
		self.nights(res)
		return prop, res, folio


class TestBillLevyTotal(BillTotalCase):
	def test_the_switch_is_off_until_a_person_turns_it_on_for_themselves(self):
		_prop, _res, folio = self.stay_with_nights()
		frappe.defaults.clear_user_default(bill_levy.USER_KEY)
		self.assertFalse(folio_invoice(folio)["levy_combined"])
		bill_levy.set_combined(1)
		self.assertTrue(folio_invoice(folio)["levy_combined"])
		# the choice is this person's: the next one still starts with it off
		email = "bill.levy.desk@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": "Desk",
			                "send_welcome_email": 0}).insert(ignore_permissions=True)
		me = frappe.session.user
		try:
			frappe.set_user(email)  # nosemgrep: frappe-setuser -- the person whose choice is under test
			self.assertFalse(bill_levy.combined_for_user())
		finally:
			frappe.set_user(me)  # nosemgrep: frappe-setuser -- back to the test's own user
		bill_levy.set_combined(0)
		self.assertFalse(folio_invoice(folio)["levy_combined"])

	def test_one_total_for_the_nights_and_the_charges(self):
		for country, currency, room, _extra, _meal, price in HOTELS:
			for tax_in, levy_in in ((1, 1), (0, 0)):
				with self.subTest(currency=currency, tax_in=tax_in, levy_in=levy_in):
					prop, _res, folio = self.stay_with_nights(country, currency, room,
					                                          tax_in=tax_in, levy_in=levy_in)
					self.charge(prop, folio, "Airport pickup", price)
					bill = folio_invoice(folio)
					block = bill["levy_total"]
					[total] = block["totals"]
					levies = self.levy_lines(folio)
					self.assertEqual(len(levies), 3)
					self.assertEqual((total["label"], total["percent"]), ("Service charge", 10))
					self.assertAlmostEqual(total["amount"], sum(flt(r.amount) for r in levies),
					                       places=6)
					self.assertEqual(set(block["rows"]), {r.name for r in levies})
					self.assertEqual(total["on"], [ROOM_2, item("Airport pickup")])
					# nothing is added or lost: the bill still sums to its own total
					f = bill["folio"]
					self.assertAlmostEqual(block["subtotal"] + total["amount"],
					                       f["charges_total"], places=6)

	def test_the_same_charge_twice_is_named_once(self):
		prop, _res, folio = self.stay_with_nights()
		self.charge(prop, folio, "Laundry", 40000)
		self.charge(prop, folio, "Laundry", 55000)
		[total] = folio_invoice(folio)["levy_total"]["totals"]
		self.assertEqual(total["on"], [ROOM_2, item("Laundry", 2)])

	def test_a_charge_with_no_levy_is_not_named(self):
		prop, _res, folio = self.stay_with_nights()
		self.charge(prop, folio, "Parking", levy=0)
		[total] = folio_invoice(folio)["levy_total"]["totals"]
		self.assertEqual(total["on"], [ROOM_2])

	def test_a_voided_charge_leaves_the_total_and_the_note(self):
		prop, _res, folio = self.stay_with_nights()
		self.charge(prop, folio, "Airport pickup")
		self.charge(prop, folio, "Late snack", 70000)
		void_folio_charge(folio, self.row(folio, "Late snack"), "Posted by mistake")
		block = folio_invoice(folio)["levy_total"]
		[total] = block["totals"]
		levies = self.levy_lines(folio)
		# the voided levy and its reversal are folded in too: they net to nothing
		self.assertEqual(set(block["rows"]), {r.name for r in levies})
		self.assertEqual(len(levies), 5)
		self.assertAlmostEqual(total["amount"], sum(flt(r.amount) for r in levies), places=6)
		self.assertEqual(total["on"], [ROOM_2, item("Airport pickup")])

	def test_two_stays_nights_on_one_bill_are_counted_apart(self):
		"""A group master carries its members' nights: the same dates of two
		rooms are four nights, not two."""
		prop, rt, _mp = self.hotel()
		folios = []
		for _ in range(2):
			res = self.book(prop, rt, None, 0)
			frappe.db.set_value("Reservation", res.name, "status", "Checked In")
			res = frappe.get_doc("Reservation", res.name)
			folios.append(open_folio(res))
			self.nights(res)
		master, member = (frappe.get_doc("Folio", f) for f in folios)
		# as routing does: the member's levy lines land on the master, keeping their stay
		move_charges(member, master, [r.name for r in self.levy_lines(member.name)])
		[total] = folio_invoice(master.name)["levy_total"]["totals"]
		self.assertEqual(total["on"], [{"kind": "room", "nights": 4}])

	def test_an_exempt_stay_prints_as_before(self):
		prop, res, folio = self.stay()
		frappe.db.set_value("Reservation", res.name, "levy_exempt", 1)
		self.nights(res)
		self.assertIsNone(folio_invoice(folio)["levy_total"])

	def test_a_voucher_comes_off_the_total(self):
		prop, rt, _mp = self.hotel()
		code = frappe.get_doc({"doctype": "Discount Voucher", "property": prop,
			"voucher_code": "MEMBER", "discount_type": "Percent", "value": 15,
			"max_uses": 0}).insert(ignore_permissions=True).voucher_code
		name = create_booking(prop, rt, self.dates[0], self.dates[-1], "Member Guest",
		                      adults=2, voucher_code=code)["reservation"]
		res = frappe.get_doc("Reservation", name)
		folio = open_folio(res)
		self.nights(res)
		block = folio_invoice(folio)["levy_total"]
		[total] = block["totals"]
		share = frappe.get_all("Folio Charge", filters={
			"parent": folio, "description": ("like", VOUCHER_ON_LEVY + "%")},
			fields=["name", "amount"])
		self.assertEqual(len(share), 1)
		self.assertLess(flt(share[0].amount), 0)
		levies = self.levy_lines(folio)
		self.assertAlmostEqual(
			total["amount"], sum(flt(r.amount) for r in levies + share), places=6)
		self.assertEqual(set(block["rows"]), {r.name for r in levies + share})


class TestBillLevyTotalWithTheCafe(BillTotalCase):
	"""A café bill put on the room posts its service charge as a food line."""

	def cafe(self, prop):
		outlet = frappe.get_doc({
			"doctype": "POS Outlet", "property": prop, "outlet_name": "Lobby Cafe",
			"outlet_type": "Restaurant", "gst_rate": 10, "levy_label": "Service charge",
			"levy_percent": 10, "levy_taxable": 1}).insert(ignore_permissions=True).name
		dish = frappe.get_doc({
			"doctype": "Menu Item", "property": prop, "outlet": outlet,
			"item_name": "Nasi Goreng", "category": "Food", "price": 35000,
			"is_veg": 1, "available": 1,
			"prep_station": "Kitchen"}).insert(ignore_permissions=True).name
		return outlet, dish

	def in_house(self, prop, rt):
		room = frappe.db.get_value("Room", {"property": prop, "room_number": "101"})
		name = make_reservation(prop, rt, add_days(nowdate(), -1), add_days(nowdate(), 1),
		                        status="Checked In", room=room,
		                        guest=make_guest("Cafe Guest"))
		name = getattr(name, "name", name)
		return frappe.get_doc("Reservation", name), room

	def order_to_room(self, outlet, dish, room):
		order = pos.create_order(outlet, [{"menu_item": dish, "qty": 1}], room=room,
		                         order_type="Room Service")["order"]
		pos.deliver_order(order)
		return frappe.get_all("Folio Charge",
		                      filters={"description": ("like", f"%({order})%")},
		                      fields=["name", "parent", "amount"], order_by="idx")

	def test_the_cafe_service_charge_joins_the_rooms(self):
		prop, rt, _mp = self.hotel()
		res, room = self.in_house(prop, rt)
		folio = open_folio(res)
		post_room_night(res, add_days(nowdate(), -1))
		outlet, dish = self.cafe(prop)
		items, service = self.order_to_room(outlet, dish, room)
		bill = folio_invoice(folio)
		block = bill["levy_total"]
		[total] = block["totals"]
		levies = self.levy_lines(folio)
		self.assertEqual((total["label"], total["percent"]), ("Service charge", 10))
		self.assertAlmostEqual(
			total["amount"], sum(flt(r.amount) for r in levies) + 3500, places=6)
		self.assertEqual(set(block["rows"]), {r.name for r in levies} | {service.name})
		self.assertNotIn(items.name, block["rows"])
		self.assertEqual(total["on"], [{"kind": "room", "nights": 1}, item("Lobby Cafe")])

	def test_a_split_cafe_service_charge_is_totalled_on_both_bills(self):
		prop, rt, _mp = self.hotel()
		res, room = self.in_house(prop, rt)
		folio = open_folio(res)
		outlet, dish = self.cafe(prop)
		_items, service = self.order_to_room(outlet, dish, room)
		other = frappe.get_doc({
			"doctype": "Folio", "property": prop, "guest": res.guest,
			"reservation": res.name, "folio_type": "Extra",
			"status": "Open"}).insert(ignore_permissions=True).name
		split_charge(folio, service.name, other, percent=50)
		for bill in (folio, other):
			with self.subTest(bill=bill):
				[total] = folio_invoice(bill)["levy_total"]["totals"]
				self.assertEqual(flt(total["amount"]), 1750)
				self.assertEqual(total["on"], [item("Lobby Cafe")])

	def test_a_levy_with_another_name_gets_its_own_total(self):
		prop, rt, _mp = self.hotel(levy=0)
		self.set_prop(prop, room_levy_label="City tax", room_levy_basis="Per night",
		              room_levy_amount=25000)
		res, room = self.in_house(prop, rt)
		folio = open_folio(res)
		post_room_night(res, add_days(nowdate(), -1))
		outlet, dish = self.cafe(prop)
		self.order_to_room(outlet, dish, room)
		totals = folio_invoice(folio)["levy_total"]["totals"]
		self.assertEqual(
			[(t["label"], t["percent"], flt(t["amount"])) for t in totals],
			[("City tax", None, 25000.0), ("Service charge", 10, 3500.0)])
		self.assertEqual(totals[0]["on"], [{"kind": "room", "nights": 1}])
		self.assertEqual(totals[1]["on"], [item("Lobby Cafe")])


class TestBillLevyTotalForABanquet(BillTotalCase):
	def posted_function(self):
		f = build()
		fn = enquiry(f)
		bq.update_function(fn, {"pax_guaranteed": 100, "service_charge_percent": 10})
		bq.add_menu(fn, f["menu"])
		bq.set_status(fn, "Confirmed")
		guest = frappe.get_doc({
			"doctype": "Guest", "first_name": "Bill", "full_name": "Bill Payer",
			"phone": f"+91 70000 {fn[-5:]}"}).insert(ignore_permissions=True).name
		folio = frappe.get_doc({
			"doctype": "Folio", "property": PROPERTY, "guest": guest,
			"folio_type": "Guest", "status": "Open",
		}).insert(ignore_permissions=True).name
		bq.post_to_folio(fn, folio)
		service = frappe.db.get_value(
			"Folio Charge",
			{"parent": folio, "idempotency_key": f"banquet:{fn}:service-charge"},
			["name", "amount"], as_dict=True)
		return fn, folio, service

	def test_the_function_service_charge_is_totalled(self):
		fn, folio, service = self.posted_function()
		block = folio_invoice(folio)["levy_total"]
		[total] = block["totals"]
		self.assertEqual((total["label"], total["percent"]), ("Service charge", 10))
		self.assertAlmostEqual(total["amount"], flt(service.amount), places=6)
		self.assertEqual(block["rows"], [service.name])
		self.assertEqual(total["on"], [{"kind": "banquet", "name": fn, "count": 1}])

	def test_it_is_still_totalled_after_moving_to_another_bill(self):
		fn, folio, service = self.posted_function()
		first = frappe.get_doc("Folio", folio)
		other = frappe.get_doc({
			"doctype": "Folio", "property": PROPERTY, "guest": first.guest,
			"folio_type": "Extra", "status": "Open",
		}).insert(ignore_permissions=True).name
		transfer_charge(folio, service.name, other)
		block = folio_invoice(other)["levy_total"]
		[total] = block["totals"]
		self.assertAlmostEqual(total["amount"], flt(service.amount), places=6)
		self.assertEqual(total["on"], [{"kind": "banquet", "name": fn, "count": 1}])
		self.assertIsNone(folio_invoice(folio)["levy_total"])
