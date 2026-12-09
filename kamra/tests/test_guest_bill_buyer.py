"""Whose name goes on a bill when a company is on the stay: the company's
bill is made out to the company; the guest's own bill is made out to the
guest once the company pays part of the stay on a bill of its own. When the
guest pays everything, their bill keeps the company's name and tax ID."""

from __future__ import annotations

import frappe

from kamra import accounting, api, folio as folio_mod, ledger, zatca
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
from kamra.tests.test_billing_approvals_split import company, set_setting

TAX_ID = "300000000000003"


class GuestBillBuyerTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_A, business_date=TODAY)
		frappe.db.delete("Property Setting", {"property": PROP_A})
		set_setting(PROP_A, "use_cashier_tills", 0)
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)
		self.room = make_room(PROP_A, self.rt, "101")
		self.ota = self.corp("UT Buyer OTA", [("Room", "Company")])

	def corp(self, name, rules, credit=1):
		name = company(name, rules, credit)
		frappe.db.set_value("Corporate Account", name, "gstin", TAX_ID)
		return name

	def stay(self, corp, **fields):
		return make_reservation(PROP_A, self.rt, d(-1), d(1), status="Checked In",
		                        room=self.room, company=corp, **fields)

	def laundry(self, res):
		folio = folio_mod.target_folio(res, "Laundry")
		api.add_folio_charge(folio, "Laundry", "UT Laundry", 500, gst_rate=0)
		return folio

	def company_bill(self, res):
		return frappe.db.get_value("Folio", {"reservation": res.name,
		                                     "folio_type": "Company"})

	def settle(self, folio):
		api.add_folio_payment(folio, "Cash",
		                      float(frappe.db.get_value("Folio", folio, "balance")))
		return folio_mod.close_folio(folio)

	def assertToGuest(self, folio, name):
		self.assertIsNone(api.folio_invoice(folio)["bill_to"])
		self.assertEqual(zatca._folio_buyer(frappe.get_doc("Folio", folio)),
		                 ("Simplified", {"name": name}))

	def assertToCompany(self, folio, corp):
		self.assertEqual(api.folio_invoice(folio)["bill_to"],
		                 {"name": corp, "gstin": TAX_ID})
		self.assertEqual(zatca._folio_buyer(frappe.get_doc("Folio", folio)),
		                 ("Standard", {"name": corp, "vat": TAX_ID}))

	def test_guest_bill_is_the_guests_when_the_company_pays_the_room(self):
		res = self.stay(self.ota)
		folio_mod.post_room_night(res, d(-1))
		own = self.laundry(res)
		self.assertToGuest(own, res.guest_name)
		self.assertToCompany(self.company_bill(res), self.ota)
		number = self.settle(own)
		self.assertToGuest(own, res.guest_name)
		rows = accounting.export_invoices(PROP_A, "2000-01-01", "2100-12-31")["rows"]
		row = next(r for r in rows if r["invoice_number"] == number)
		self.assertEqual((row["party"], row["party_tax_id"]), (res.guest_name, ""))

	def test_guest_bill_before_the_first_night_is_posted(self):
		res = self.stay(self.ota)
		self.assertToGuest(self.laundry(res), res.guest_name)

	def test_a_split_extra_bill_is_the_guests_too(self):
		res = self.stay(self.ota)
		folio_mod.post_room_night(res, d(-1))
		self.assertToGuest(folio_mod.split_folio(res.name), res.guest_name)

	def test_a_guest_who_pays_everything_keeps_the_company_name(self):
		for corp in (self.corp("UT Buyer Cash", [], credit=0),
		             self.corp("UT Buyer Rules", [("Room", "Guest")])):
			with self.subTest(corp=corp):
				res = self.stay(corp)
				folio_mod.post_room_night(res, d(-1))
				own = self.laundry(res)
				self.assertToCompany(own, corp)
				self.settle(own)
				self.assertToCompany(own, corp)
				frappe.db.set_value("Reservation", res.name, "status", "Checked Out")

	def test_room_moved_back_to_the_guest_keeps_the_company_name(self):
		res = self.stay(self.ota)
		folio_mod.post_room_night(res, d(-1))
		own = guest_folio(res.name) or folio_mod.open_folio(res)
		bill = frappe.get_doc("Folio", self.company_bill(res))
		folio_mod.transfer_charges(bill.name, [c.name for c in bill.charges], own)
		self.assertToCompany(own, self.ota)

	def test_a_guest_bill_moved_to_the_companys_account_is_the_companys(self):
		res = self.stay(self.ota)
		folio_mod.post_room_night(res, d(-1))
		own = self.laundry(res)
		ledger.transfer_to_city_ledger(own)
		self.assertToCompany(own, self.ota)
		folio_mod.close_folio(own)
		self.assertToCompany(own, self.ota)

	def test_issued_invoices_keep_their_buyer(self):
		res = self.stay(self.ota)
		folio_mod.post_room_night(res, d(-1))
		own = self.laundry(res)
		self.settle(own)
		# as an invoice issued before this rule: it named the company
		frappe.db.set_value("Folio", own, "billed_to_guest", 0)
		self.assertToCompany(own, self.ota)
		# cancelled and issued again, it follows the rule
		folio_mod.cancel_invoice(own, "UT wrong name")
		self.assertToGuest(own, res.guest_name)
		folio_mod.close_folio(own)
		self.assertToGuest(own, res.guest_name)

	def test_changing_the_company_does_not_rename_an_issued_invoice(self):
		first = self.corp("UT Buyer Cash", [], credit=0)
		second = self.corp("UT Buyer Other", [], credit=0)
		res = self.stay(first)
		folio_mod.post_room_night(res, d(-1))
		own = guest_folio(res.name)
		self.settle(own)
		self.assertToCompany(own, first)
		api.change_stay_company(res.name, "UT booked under the wrong company", second)
		self.assertToCompany(own, first)
		api.change_stay_company(res.name, "UT not a company stay")
		self.assertToCompany(own, first)

	def test_a_no_show_fee_the_guest_pays_keeps_the_company_name(self):
		res = self.stay(self.ota)
		frappe.db.set_value("Reservation", res.name, "status", "No Show")
		res.reload()
		folio_mod.post_policy_fee(res, "First Night", "UT No-show fee")
		own = guest_folio(res.name)
		self.assertToCompany(own, self.ota)
		self.settle(own)
		self.assertToCompany(own, self.ota)

	def test_a_move_to_the_account_that_was_reversed_no_longer_names_the_company(self):
		res = self.stay(self.ota)
		folio_mod.post_room_night(res, d(-1))
		own = self.laundry(res)
		ledger.transfer_to_city_ledger(own)
		self.assertToCompany(own, self.ota)
		ledger.reverse_city_ledger_transfer(own, "UT check-out undone")
		self.assertToGuest(own, res.guest_name)

	def test_a_credit_note_on_the_guests_invoice_leaves_the_company_alone(self):
		res = self.stay(self.ota)
		folio_mod.post_room_night(res, d(-1))
		own = self.laundry(res)
		self.settle(own)
		ledger.issue_credit_note(own, 100, "UT torn shirt")
		self.assertFalse(frappe.db.exists("City Ledger Entry", {"folio": own}))

	def test_the_einvoice_credit_note_names_the_invoices_own_buyer(self):
		res = self.stay(self.ota)
		folio_mod.post_room_night(res, d(-1))
		own = self.laundry(res)
		number = self.settle(own)
		# as filed before this rule: the company, whatever the bill says today
		zatca.issue(PROP_A, number, zatca._folio_lines(frappe.get_doc("Folio", own)),
		            source_doctype="Folio", source_name=own, kind="Standard",
		            buyer={"name": "UT Filed Buyer", "vat": TAX_ID})
		folio_mod.cancel_invoice(own, "UT wrong name")
		note = zatca.credit_note_for_folio(own, number, "UT wrong name")
		self.assertIn("UT Filed Buyer", note.xml)

	def test_a_later_company_charge_does_not_rename_an_issued_invoice(self):
		corp = self.corp("UT Buyer Meals", [("Food & Beverage", "Company")])
		res = self.stay(corp)
		folio_mod.post_room_night(res, d(-1))
		own = guest_folio(res.name)
		self.settle(own)
		folio = folio_mod.target_folio(res, "Food & Beverage")
		api.add_folio_charge(folio, "Food & Beverage", "UT Dinner", 300, gst_rate=0)
		self.assertToCompany(own, corp)

	def test_a_shared_room_guest_bill_is_that_guests_on_the_einvoice(self):
		res = self.stay(self.ota, occupants=[{"full_name": "UT Asha"}])
		folio = api.open_guest_bills(res.name)["bills"][0]["folio"]
		self.assertEqual(api.folio_invoice(folio)["bill_to"]["name"], "UT Asha")
		self.assertEqual(zatca._folio_buyer(frappe.get_doc("Folio", folio)),
		                 ("Simplified", {"name": "UT Asha"}))

	def test_group_company_pays_rooms_and_guests_pay_extras(self):
		group = frappe.get_doc({
			"doctype": "Group Booking", "property": PROP_A,
			"group_name": "UT Buyer Group " + frappe.generate_hash(length=6),
			"company": self.ota, "check_in_date": d(-1), "check_out_date": d(1),
		}).insert(ignore_permissions=True).name
		res = self.stay(self.ota, group_booking=group)
		folio_mod.post_room_night(res, d(-1))
		master = frappe.db.get_value("Folio", {"group_booking": group,
		                                       "folio_type": "Group"})
		self.assertToCompany(master, self.ota)
		self.assertToGuest(self.laundry(res), res.guest_name)
