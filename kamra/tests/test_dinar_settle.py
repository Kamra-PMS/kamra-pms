"""A dinar bill that is not rounded can still be settled to the last fil.

With "Round the bill total" off, tax can leave a folio half a fil away from
what can be paid (10.010 at 15% is 11.5115). Paying either neighbour settles
it: the half fil is neither collected nor handed back.
"""

from __future__ import annotations

import frappe

from kamra import api, banquet, ledger, settings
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

NET, TAX, DOWN, UP = 10.010, 15, 11.511, 11.512  # the bill is 11.5115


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

	def paid_up(self, folio, last_fils):
		"""Pay the whole bill, but the part that ends on the half fil as told."""
		balance = float(frappe.db.get_value("Folio", folio, "balance"))
		api.add_folio_payment(folio, "Cash", round(balance - 11.5115 + last_fils, 3))

	def check_out(self, last_fils):
		res = self.stay()
		folio = guest_folio(res.name) or folio_mod.open_folio(
			frappe.get_doc("Reservation", res.name))
		folio_mod.post_remaining_nights(frappe.get_doc("Reservation", res.name))
		api.add_folio_charge(folio, "Misc", "UT bill", NET, gst_rate=TAX)
		self.paid_up(folio, last_fils)
		position = settlement_position(res.name)
		self.assertEqual((position["owed"], position["refund_due"]), (0, 0))
		ctx = checkout_context(res.name)
		self.assertEqual((ctx["collect"], ctx["refunds"]), ([], []))
		api.check_out(res.name)
		self.assertTrue(api.close_folio(folio)["invoice_number"])

	def test_check_out_after_paying_the_fil_below(self):
		self.check_out(DOWN)

	def test_check_out_after_paying_the_fil_above(self):
		self.check_out(UP)

	def test_a_whole_fil_is_still_owed(self):
		res = self.stay()
		folio = guest_folio(res.name) or folio_mod.open_folio(
			frappe.get_doc("Reservation", res.name))
		api.add_folio_charge(folio, "Misc", "UT bill", NET, gst_rate=TAX)
		self.paid_up(folio, DOWN - 0.001)
		self.assertEqual(settlement_position(res.name)["owed"], 0.002)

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

	def test_a_company_is_billed_in_fils_it_can_pay(self):
		account, folio = self.company_folio()
		ledger.city_ledger_transfer(folio, "UT Fils Co")
		(bill,) = ledger.city_ledger_open_folios(account)
		ledger.city_ledger_settle(account, bill["outstanding"])
		left = [b for b in ledger.city_ledger_open_folios(account) if b["outstanding"] > 0]
		self.assertEqual(left, [])
		self.assertEqual(float(frappe.db.get_value("Folio", folio, "balance")), 0)

	def test_an_interim_invoice_after_paying_the_fil_below(self):
		res = self.stay()
		folio = guest_folio(res.name) or folio_mod.open_folio(
			frappe.get_doc("Reservation", res.name))
		api.add_folio_charge(folio, "Misc", "UT bill", NET, gst_rate=TAX)
		self.paid_up(folio, DOWN)
		folio_mod.part_settle(folio)
		self.assertEqual(frappe.db.get_value("Folio", folio, "status"), "Closed")

	def test_half_a_fil_stored_before_the_upgrade_blocks_nothing(self):
		res = self.stay()
		folio = guest_folio(res.name) or folio_mod.open_folio(
			frappe.get_doc("Reservation", res.name))
		api.add_folio_charge(folio, "Misc", "UT bill", NET, gst_rate=TAX)
		self.paid_up(folio, DOWN)
		frappe.db.set_value("Folio", folio, "balance", 0.0005)
		position = settlement_position(res.name)
		self.assertEqual((position["owed"], position["refund_due"]), (0, 0))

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
		self.assertAlmostEqual(function.grand_total, 11.5115, places=6)
		out = banquet.record_receipt(function.name, DOWN, mode="Cash")
		self.assertEqual(out["balance_due"], 0)

	def test_check_out_shows_a_half_fil_as_it_is_billed(self):
		"""A company is previewed and billed the figure a guest would be asked
		for: 11.511 on 11.5115."""
		account, folio = self.company_folio()
		res = frappe.db.get_value("Folio", folio, "reservation")
		frappe.db.set_value("Reservation", res, "company", "UT Fils Co")
		frappe.db.set_value("Folio", folio, "folio_type", "Company")
		((name, _company, previewed),) = settlement_position(res)["to_city_ledger"]
		self.assertEqual((name, previewed), (folio, DOWN))
		ledger.city_ledger_transfer(folio, "UT Fils Co")
		(bill,) = ledger.city_ledger_open_folios(account)
		self.assertEqual(bill["outstanding"], previewed)

	def test_the_guest_is_asked_for_the_total_shown(self):
		res = self.stay()
		folio = guest_folio(res.name) or folio_mod.open_folio(
			frappe.get_doc("Reservation", res.name))
		api.add_folio_charge(folio, "Misc", "UT bill", NET, gst_rate=TAX)
		ctx = checkout_context(res.name)
		(row,) = ctx["folios"]
		self.assertEqual(row["balance"], row["grand_total"])
		self.assertEqual([c["amount"] for c in ctx["collect"]], [row["grand_total"]])

	def test_a_companys_group_bill_is_the_figure_a_guest_would_pay(self):
		account, _folio = self.company_folio()
		frappe.db.set_value("Reservation", {"property": PROP_A}, "status", "Checked Out")
		gb, folio = self.group_bill()
		gb.db_set("company", "UT Fils Co")
		last = frappe.db.get_value("Reservation", {
			"group_booking": gb.name, "name": ("!=", gb.master_reservation)})
		frappe.db.set_value("Reservation", gb.master_reservation, "status", "Checked Out")
		((name, _company, previewed),) = settlement_position(last)["to_city_ledger"]
		balance = float(frappe.db.get_value("Folio", folio, "balance"))
		self.assertEqual((name, previewed), (folio, round(balance, 3)))  # as a guest
		ledger.city_ledger_transfer(folio, "UT Fils Co")
		(bill,) = [r for r in ledger.city_ledger_open_folios(account) if r["folio"] == folio]
		self.assertEqual(bill["outstanding"], previewed)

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

	def test_the_group_bill_closes_on_the_fil_below(self):
		gb, folio = self.group_bill()
		balance = float(frappe.db.get_value("Folio", folio, "balance"))
		out = api.settle_group_bill(gb.name, mode="Cash",
		                            amount=round(balance - 11.5115 + DOWN, 3))
		self.assertTrue(out["closed"])
		self.assertEqual(out["balance"], 0)

	def test_a_paid_group_bill_asks_for_nothing_more(self):
		gb, folio = self.group_bill()
		self.paid_up(folio, DOWN)
		out = api.settle_group_bill(gb.name)  # no mode: nothing left to pay
		self.assertTrue(out["closed"])
