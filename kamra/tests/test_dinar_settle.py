"""A dinar bill is a whole number of fils, so what is shown is what is paid.

With "Round the bill total" off, tax could leave a total on half a fil (10.010
at 15% is 11.5115): the screens printed 11.512, check-out asked 11.511, and the
bill could not be settled cleanly. The total itself is now 11.512, the half fil
on the bill's rounding line.
"""

from __future__ import annotations

import frappe

from kamra import api, banquet, ledger, pos, settings
from kamra import folio as folio_mod
from kamra.checkout import checkout_context, settlement_position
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

NET, TAX, DUE, HALF = 10.010, 15, 11.512, 0.0005  # 11.5115 + the half fil


class TestDinarSettle(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_A, currency="KWD", country="Kuwait", business_date=TODAY)
		frappe.db.delete("Property Setting", {"property": PROP_A})
		settings.clear_cache(PROP_A)
		settings.save_settings(PROP_A, "finance", {"round_bill_total": 0})
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)
		self.rooms = [make_room(PROP_A, self.rt, n) for n in ("101", "102")]

	def tearDown(self):
		super().tearDown()
		settings.clear_cache(PROP_A)

	def stay(self, room=0, **extra):
		return make_reservation(PROP_A, self.rt, d(-1), TODAY, status="Checked In",
		                        room=self.rooms[room], **extra)

	def billed(self, room=0, **extra):
		res = self.stay(room, **extra)
		folio = guest_folio(res.name) or folio_mod.open_folio(
			frappe.get_doc("Reservation", res.name))
		api.add_folio_charge(folio, "Misc", "UT bill", NET, gst_rate=TAX)
		return res, folio

	def figures(self, folio):
		return frappe.db.get_value(
			"Folio", folio, ["grand_total", "rounding_adjustment", "balance"], as_dict=True)

	def test_the_total_is_whole_fils_and_the_half_is_on_the_rounding_line(self):
		_res, folio = self.billed()
		got = self.figures(folio)
		self.assertEqual((got.grand_total, got.rounding_adjustment, got.balance),
		                 (DUE, HALF, DUE))
		# the ledger holds the same figure as the bill
		booked = frappe.db.sql(
			"""SELECT SUM(debit - credit) FROM `tabFolio Ledger Entry`
			   WHERE folio = %s AND ledger = 'Guest'""", folio)[0][0]
		self.assertAlmostEqual(float(booked), DUE, places=6)

	def test_check_out_asks_for_the_total_shown_and_settles(self):
		res = self.stay()
		folio = guest_folio(res.name) or folio_mod.open_folio(
			frappe.get_doc("Reservation", res.name))
		folio_mod.post_remaining_nights(frappe.get_doc("Reservation", res.name))
		api.add_folio_charge(folio, "Misc", "UT bill", NET, gst_rate=TAX)
		ctx = checkout_context(res.name)
		(row,) = ctx["folios"]
		self.assertEqual([c["amount"] for c in ctx["collect"]], [row["grand_total"]])
		self.assertEqual(row["grand_total"], self.figures(folio).grand_total)
		api.add_folio_payment(folio, "Cash", row["grand_total"])
		self.assertEqual(settlement_position(res.name)["owed"], 0)
		api.check_out(res.name)
		self.assertTrue(api.close_folio(folio)["invoice_number"])

	def test_a_fil_short_is_still_owed(self):
		res, folio = self.billed()
		api.add_folio_payment(folio, "Cash", round(DUE - 0.001, 3))
		self.assertEqual(settlement_position(res.name)["owed"], 0.001)

	def test_half_a_fil_stored_before_the_upgrade_blocks_nothing(self):
		res, folio = self.billed()
		api.add_folio_payment(folio, "Cash", DUE)
		frappe.db.set_value("Folio", folio, "balance", HALF)
		position = settlement_position(res.name)
		self.assertEqual((position["owed"], position["refund_due"]), (0, 0))

	def test_an_interim_invoice_after_paying_the_total(self):
		_res, folio = self.billed()
		api.add_folio_payment(folio, "Cash", DUE)
		folio_mod.part_settle(folio)
		self.assertEqual(frappe.db.get_value("Folio", folio, "status"), "Closed")

	def test_a_company_is_billed_the_total_and_can_pay_it_off(self):
		account, folio = self.company_folio()
		res = frappe.db.get_value("Folio", folio, "reservation")
		frappe.db.set_value("Reservation", res, "company", "UT Fils Co")
		frappe.db.set_value("Folio", folio, "folio_type", "Company")
		((name, _company, previewed),) = settlement_position(res)["to_city_ledger"]
		self.assertEqual((name, previewed), (folio, DUE))
		ledger.city_ledger_transfer(folio, "UT Fils Co")
		(bill,) = ledger.city_ledger_open_folios(account)
		self.assertEqual(bill["outstanding"], DUE)
		self.assertEqual(self.figures(folio).balance, 0)
		ledger.city_ledger_settle(account, DUE)
		self.assertEqual([b for b in ledger.city_ledger_open_folios(account)
		                  if b["outstanding"] > 0], [])

	def test_a_company_bill_kept_from_before_the_upgrade_is_previewed_as_billed(self):
		# a folio saved while totals could sit on half a fil: 11.5115
		account, folio = self.company_folio()
		res = frappe.db.get_value("Folio", folio, "reservation")
		frappe.db.set_value("Reservation", res, "company", "UT Fils Co")
		frappe.db.set_value("Folio", folio, "folio_type", "Company")
		frappe.db.set_value("Folio", folio, "balance", DUE - HALF)
		((_name, _company, previewed),) = settlement_position(res)["to_city_ledger"]
		ledger.city_ledger_transfer(folio, "UT Fils Co")
		(bill,) = ledger.city_ledger_open_folios(account)
		self.assertEqual(previewed, bill["outstanding"])

	def test_the_till_asks_for_the_fils_its_screen_shows(self):
		outlet = frappe.get_doc({
			"doctype": "POS Outlet", "property": PROP_A, "gst_rate": TAX,
			"outlet_name": f"UT {frappe.generate_hash(length=6)}",
			"outlet_type": "Restaurant"}).insert(ignore_permissions=True).name
		# 10.030 at 15% is 11.5345: the screen shows 11.535
		item = frappe.get_doc({
			"doctype": "Menu Item", "property": PROP_A, "outlet": outlet,
			"item_name": f"UT {frappe.generate_hash(length=6)}", "category": "Food",
			"price": 10.030, "is_veg": 1, "available": 1,
			"prep_station": "Kitchen"}).insert(ignore_permissions=True).name
		order = pos.create_order(outlet, [{"menu_item": item, "qty": 1}], table_no="T1")["order"]
		_rate, tax = pos._bill_tax(frappe.get_doc("POS Order", order))
		self.assertEqual(round(10.030 + tax, 6), 11.535)

	def company_folio(self):
		if not frappe.db.exists("Corporate Account", "UT Fils Co"):
			frappe.get_doc({"doctype": "Corporate Account",
			                "company_name": "UT Fils Co"}).insert(ignore_permissions=True)
		frappe.db.set_value("Corporate Account", "UT Fils Co", "credit_allowed", 1)
		account = frappe.db.get_value(
			"City Ledger Account", {"property": PROP_A, "company": "UT Fils Co"}
		) or frappe.get_doc({
			"doctype": "City Ledger Account", "property": PROP_A,
			"company": "UT Fils Co", "credit_limit": 100000,
		}).insert(ignore_permissions=True).name
		res = self.stay()
		folio = guest_folio(res.name) or folio_mod.open_folio(
			frappe.get_doc("Reservation", res.name))
		api.add_folio_charge(folio, "Misc", "UT bill", NET, gst_rate=TAX)
		return account, folio

	def test_a_paid_banquet_bill_shows_nothing_due(self):
		venue = frappe.db.get_value("Venue", {"property": PROP_A}) or frappe.get_doc({
			"doctype": "Venue", "property": PROP_A, "venue_name": "UT Fils Hall",
		}).insert(ignore_permissions=True, ignore_mandatory=True).name
		function = frappe.get_doc({
			"doctype": "Venue Booking", "property": PROP_A, "status": "Confirmed",
			"event_date": TODAY, "customer_name": "UT Fils Party", "venue": venue,
			"items": [{"item_type": "Other", "item_name": "UT bill", "description": "UT bill", "qty": 1,
			           "rate": NET, "gst_rate": TAX, "chargeable": 1}],
		}).insert(ignore_permissions=True, ignore_mandatory=True)
		self.assertAlmostEqual(function.grand_total, DUE, places=6)
		out = banquet.record_receipt(function.name, DUE, mode="Cash")
		self.assertEqual(out["balance_due"], 0)

	def group_bill(self):
		gb = frappe.get_doc({
			"doctype": "Group Booking", "property": PROP_A,
			"group_name": "UT Fils Group", "check_in_date": d(-1),
			"check_out_date": TODAY, "status": "Confirmed"}).insert(ignore_permissions=True)
		main, other = (self.stay(n, group_booking=gb.name) for n in (0, 1))
		gb.db_set({"master_reservation": main.name, "master_pays": "Room only"})
		api.post_stay_charge(other.name, "Room", "UT night", 1000)
		folio = frappe.db.get_value(
			"Folio", {"group_booking": gb.name, "folio_type": "Group"}, "name")
		api.add_folio_charge(folio, "Misc", "UT bill", NET, gst_rate=TAX)
		return gb, folio

	def test_the_group_bill_closes_on_the_total(self):
		gb, folio = self.group_bill()
		out = api.settle_group_bill(gb.name, mode="Cash")
		self.assertTrue(out["closed"])
		self.assertEqual(out["balance"], 0)

	def test_a_companys_group_bill_is_previewed_and_billed_the_same(self):
		account, _folio = self.company_folio()
		frappe.db.set_value("Reservation", {"property": PROP_A}, "status", "Checked Out")
		gb, folio = self.group_bill()
		gb.db_set("company", "UT Fils Co")
		last = frappe.db.get_value("Reservation", {
			"group_booking": gb.name, "name": ("!=", gb.master_reservation)})
		frappe.db.set_value("Reservation", gb.master_reservation, "status", "Checked Out")
		((name, _company, previewed),) = settlement_position(last)["to_city_ledger"]
		self.assertEqual((name, previewed), (folio, self.figures(folio).grand_total))
		ledger.city_ledger_transfer(folio, "UT Fils Co")
		(bill,) = [r for r in ledger.city_ledger_open_folios(account) if r["folio"] == folio]
		self.assertEqual(bill["outstanding"], previewed)
