"""Books, group bills, day use, statements and the desk playbook run for a
dinar hotel: each path that rounds money is taken at least once."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from kamra import (
	api,
	banquet,
	banquet_ops,
	books,
	custom_reports,
	dashboards,
	day_use,
	ledger,
	night_audit,
	pos,
	sop,
	statements,
)
from kamra import folio as folio_mod
from kamra.pricing import quote
from kamra.settings import clear_cache
from kamra.tests.audit_fixtures import (
	TODAY,
	AuditTestCase,
	d,
	guest_folio,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

PROP = "UT Path Fils"
COMPANY = "UT Path Corp"
AMOUNT = 12.345


class TestDinarPaths(AuditTestCase):
	properties = (PROP,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP, currency="KWD", country="Kuwait", business_date=TODAY)
		frappe.db.delete("Property Setting", {"property": PROP})
		clear_cache(PROP)
		self.rt = make_room_type(PROP, "STD", base_price=100)
		self.rooms = [make_room(PROP, self.rt, n) for n in ("101", "102", "103")]
		corp = (frappe.get_doc("Corporate Account", COMPANY)
		        if frappe.db.exists("Corporate Account", COMPANY)
		        else frappe.get_doc({"doctype": "Corporate Account",
		                             "company_name": COMPANY}))
		corp.credit_allowed = 1
		corp.set("billing_rules", [{"charge_type": "Misc", "pay_by": "Company"}])
		corp.save(ignore_permissions=True)
		self.company = corp.name

	def tearDown(self):
		super().tearDown()
		clear_cache(PROP)

	def stay(self, room=0, **fields):
		res = make_reservation(PROP, self.rt, d(-1), d(1), status="Checked In",
		                       room=self.rooms[room], **fields)
		folio = guest_folio(res.name) or folio_mod.open_folio(
			frappe.get_doc("Reservation", res.name))
		return res, folio

	def bill(self, folio, amount=AMOUNT, gst=0):
		api.add_folio_charge(folio, "Misc", "UT bill", amount, gst_rate=gst)

	def test_an_allowance_follows_its_charges_to_another_bill(self):
		res, _folio = self.stay(company=self.company, booking_type="Corporate")
		res = frappe.get_doc("Reservation", res.name)
		company_bill = folio_mod.target_folio(res, "Misc")
		self.bill(company_bill, 20.001)
		api.add_folio_charge(company_bill, "Laundry", "UT wash", 10.001, gst_rate=0)
		api.post_allowance(company_bill, 3.001, "UT stain")
		other = (frappe.get_doc("Corporate Account", "UT Path Other Corp")
		         if frappe.db.exists("Corporate Account", "UT Path Other Corp")
		         else frappe.get_doc({"doctype": "Corporate Account",
		                              "company_name": "UT Path Other Corp"}))
		other.credit_allowed = 1
		other.set("billing_rules", [{"charge_type": "Laundry", "pay_by": "Company"}])
		other.save(ignore_permissions=True)
		api.change_stay_company(res.name, "UT employer changed", company=other.name)
		total = sum(float(frappe.db.get_value("Folio", f, "balance")) for f in
		            frappe.get_all("Folio", {"reservation": res.name}, pluck="name"))
		self.assertAlmostEqual(total, 27.001, places=6)

	def test_a_charge_split_between_two_bills_moves_the_exact_part(self):
		res, folio = self.stay(company=self.company, booking_type="Corporate")
		other = folio_mod.target_folio(frappe.get_doc("Reservation", res.name), "Misc")
		self.bill(folio, AMOUNT)
		row = frappe.get_doc("Folio", folio).charges[-1].name
		out = folio_mod.split_charge(folio, row, other, amount=6.005)
		self.assertAlmostEqual(out["moved"], 6.005, places=6)
		self.assertAlmostEqual(out["kept"], 6.34, places=6)

	def test_a_group_bill_settles_to_the_fils(self):
		gb = frappe.get_doc({
			"doctype": "Group Booking", "property": PROP, "group_name": "UT Path Party",
			"check_in_date": d(-1), "check_out_date": d(1),
			"status": "Confirmed"}).insert(ignore_permissions=True)
		res, _f = self.stay(group_booking=gb.name)
		other, _g = self.stay(room=1, group_booking=gb.name)
		gb.db_set({"master_reservation": res.name, "master_pays": "Room only"})
		api.post_stay_charge(other.name, "Room", "UT night", AMOUNT)
		out = api.settle_group_bill(gb.name, mode="Cash")
		self.assertAlmostEqual(out["balance"], 0, places=6)

	def test_a_group_total_is_shared_to_the_fils(self):
		out = api.create_group_booking(
			PROP, "UT Path OTA", d(5), d(6),
			[{"room_type": self.rt}, {"room_type": self.rt}, {"room_type": self.rt}],
			"UT Path Guest", ota_total=100.001, booked_via="OTA", ota_ref="UT-PATH-1")
		totals = frappe.get_all("Reservation", {"group_booking": out["group_booking"]},
		                        pluck="amount_after_tax")
		self.assertAlmostEqual(sum(float(t) for t in totals), 100.001, places=6)

	def test_a_discount_is_capped_at_the_open_balance(self):
		for fils in range(1, 40):
			balance = 10 + fils / 1000
			doc = SimpleNamespace(balance=balance, property=PROP)
			lines = [{"gst_rate": 7, "amount": 50.0}, {"gst_rate": 13, "amount": 50.0}]
			capped = api._cap_discount_to_open_balance(doc, lines)
			self.assertLessEqual(api._discount_tax_inclusive(capped, 3), balance + 0.0005)

	def test_a_discount_preview_and_its_posting_agree(self):
		_res, folio = self.stay()
		folio_mod.post_room_night(frappe.get_doc("Reservation", _res.name), d(-1))
		seen = api.post_discount(folio, value=12.5, reason="UT", preview=1)
		done = api.post_discount(folio, value=12.5, reason="UT")
		self.assertEqual(seen["total"], done["total"])

	def test_city_ledger_payments_show_on_the_bill_they_paid(self):
		_res, folio = self.stay(company=self.company, booking_type="Corporate")
		self.bill(folio)
		ledger.city_ledger_transfer(folio, self.company)
		account = frappe.db.get_value("City Ledger Account",
		                              {"company": self.company, "property": PROP})
		ledger.city_ledger_settle(account, AMOUNT)
		rows = api._folio_allocations(folio)
		self.assertAlmostEqual(sum(r["amount"] for r in rows), AMOUNT, places=6)

	def test_an_overdue_account_and_the_books(self):
		_res, folio = self.stay(company=self.company, booking_type="Corporate")
		self.bill(folio)
		ledger.city_ledger_transfer(folio, self.company)
		frappe.db.sql(
			"""UPDATE `tabCity Ledger Entry` SET due_date = %s, posting_date = %s
			   WHERE folio = %s""", (add_days(nowdate(), -90), add_days(nowdate(), -90), folio))
		vendor = frappe.db.get_value("Vendor", {"vendor_name": "UT Path Vendor"}) or \
			frappe.get_doc({"doctype": "Vendor", "vendor_name": "UT Path Vendor",
			                "property": PROP}).insert(ignore_permissions=True).name
		frappe.get_doc({
			"doctype": "Vendor Bill", "property": PROP, "vendor": vendor,
			"bill_date": nowdate(), "due_date": nowdate(), "amount": AMOUNT,
			"category": "Other"}).insert(ignore_permissions=True)
		night_audit.check_overdue_ar(PROP)
		books.cash_forecast(PROP, days=15)
		books.profit_and_loss(PROP, add_days(nowdate(), -1), nowdate())
		books.tax_collected(PROP, add_days(nowdate(), -1), nowdate())
		books.balance_sheet(PROP)
		dashboards.owner_snapshot(PROP)
		ledger.ledger_detail(PROP, "Guest")
		custom_reports._fetch_dso(PROP, add_days(nowdate(), -120), nowdate())
		custom_reports._run_dataset(PROP, "occupancy_by_day", add_days(nowdate(), -7),
		                            nowdate(), compare=True)
		for pack in custom_reports.PACKS:
			custom_reports.run_report_pack(PROP, pack, add_days(nowdate(), -7), nowdate())

	def test_day_use_is_priced_to_the_fils(self):
		for basis, fields in (("Hourly", {"hourly_rate": 4.115, "min_hours": 1}),
		                      ("Block", {"hourly_rate": 4.115, "block_hours": 3})):
			with self.subTest(basis=basis):
				code = f"UTD{basis[0]}"
				frappe.db.delete("Rate Plan", {"property": PROP, "code": code})
				plan = frappe.get_doc({
					"doctype": "Rate Plan", "property": PROP,
					"rate_plan_name": f"UT {basis}", "code": code,
					"modifier_type": "Percent", "modifier_value": 0,
					"billing_basis": basis, **fields}).insert(ignore_permissions=True).name
				out = day_use.quote_day_use_amount(PROP, plan, "10:00", "13:00",
				                                   Decimal("100"))
				self.assertAlmostEqual(out["amount"], 12.345, places=6)
				res = frappe._dict(
					is_day_use=1, rate_plan=plan, property=PROP, room_type=self.rt,
					check_in_date=TODAY, check_out_date=TODAY, check_in_time="10:00",
					check_out_time="13:00", levy_exempt=0, night_rates=[],
					name="UT-DAY-USE")
				folio_mod._day_use_room_charge(res, TODAY)

	def test_a_package_stay_priced_by_percentage_keeps_the_fils(self):
		frappe.db.delete("Holiday Package", {"property": PROP})
		frappe.get_doc({
			"doctype": "Holiday Package", "property": PROP, "package_name": "UT Path Pack",
			"room_type": self.rt, "start_date": d(10), "end_date": d(12),
			"package_nights": 3, "extra_night_percent": 100,
			"price_1_pax": 100.001, "price_2_pax": 100.001,
			"price_3_pax": 100.001}).insert(ignore_permissions=True)
		out = quote(PROP, self.rt, d(10), d(14), 2, 0)
		self.assertAlmostEqual(out["nightly"][-1]["rate"], 33.334, places=6)

	def test_a_banquet_menu_and_a_payment_term(self):
		menu = frappe.get_doc({
			"doctype": "Banquet Menu", "property": PROP, "menu_name": "UT Path Menu",
			"rate_per_pax": AMOUNT, "gst_rate": 5, "rates_include_tax": 1,
		}).insert(ignore_permissions=True).name
		dish = frappe.get_doc({
			"doctype": "Banquet Dish", "property": PROP,
			"dish_name": f"UT {frappe.generate_hash(length=6)}", "course": "Main",
			"cost_per_portion": 1.001, "portion_per_pax": 1,
		}).insert(ignore_permissions=True).name
		doc = frappe.get_doc("Banquet Menu", menu)
		doc.append("courses", {"course": "Main"})
		doc.append("dish_options", {"dish": dish, "course": "Main", "is_default": 1})
		doc.save(ignore_permissions=True)
		out = banquet.menu_cost(menu, pax=10)
		self.assertAlmostEqual(out["cost_per_pax"], 1.001, places=6)
		row = frappe._dict(status="Pending", amount=0, milestone="UT")
		with self.assertRaisesRegex(frappe.ValidationError, "no amount"):
			banquet_ops.create_term_link(SimpleNamespace(property=PROP), row)

	def test_a_payment_lists_the_bills_it_cleared(self):
		text = statements._bills_paid(
			{"applied": [{"folio": "F1", "amount": AMOUNT}], "unapplied": 0.001}, "en", PROP)
		self.assertIn("12.345", text)
		self.assertIn("0.001", text)

	def test_a_void_waiting_on_an_app_reports_its_value(self):
		doc = frappe._dict(property=PROP, name="UT-ORDER", save=lambda **kw: None,
		                   as_dict=lambda: {"name": "UT-ORDER"})
		line = SimpleNamespace(qty=1, rate=AMOUNT, name="row", item_name="Tea")
		sent = []
		with patch("kamra.approval_hook.handler", return_value=frappe._dict(name="app")), \
				patch("kamra.approval_hook.is_app", return_value=False), \
				patch("kamra.savings.log_action"), patch("kamra.pos._label", return_value=""), \
				patch("kamra.approval_hook.tell",
				      side_effect=lambda *a: sent.append(a[-1])):
			pos._void_app(doc, [line], "UT spilled", None, False, False)
		self.assertEqual(sent[0]["value"], AMOUNT)

	def test_every_playbook_tip_reads_to_the_fils(self):
		amounts = {"owed": AMOUNT, "refund_due": 0, "charges": AMOUNT, "paid": AMOUNT,
		           "city_ledger_eligible": AMOUNT}
		deposit = {"balance": AMOUNT, "collected_amount": AMOUNT, "expected": AMOUNT,
		           "paid": AMOUNT, "due": AMOUNT, "pct": 10, "can_take": True,
		           "link_url": "x"}
		base = {"money_digits": 3, "currency_symbol": "KD", "totals": amounts,
		        "deposit": deposit, "amount_after_tax": AMOUNT, "collect_amount": AMOUNT,
		        "nightly_rate": AMOUNT, "amount": AMOUNT, "existing_count": 1,
		        "existing_total": AMOUNT, "waive": False,
		        "preview": {"estimated_fee": AMOUNT, "inside_window": True,
		                    "fee_basis": "First Night"},
		        "groups": {k: {"amount": AMOUNT} for k in
		                   ("Restaurant", "Damages", "Discounts")}}
		variants = [
			base,
			{**base, "waive": True, "amount": None,
			 "totals": {**amounts, "owed": 0, "refund_due": AMOUNT},
			 "groups": {}, "deposit": {**deposit, "due": 0}},
			{**base, "amount": 0, "collect_amount": 0, "existing_count": 0,
			 "totals": {**amounts, "owed": 0}, "actions": {"can_city_ledger": True},
			 "groups": {}, "deposit": {**deposit, "balance": 0, "link_url": None}},
			{**base, "amount": None, "nightly_rate": 0, "collect_amount": 0,
			 "deposit": {**deposit, "paid": 0, "link_url": None, "pct": 0}},
		]
		keys = {
			sop.evaluate_checkout_step: ("review_charges", "check_restaurant", "check_damages",
			                             "confirm_discounts", "collect_settle",
			                             "return_deposit"),
			sop.evaluate_checkin_step: ("collect_balance", "collect_deposit", "collect_advance"),
			sop.evaluate_cancel_step: ("check_policy", "explain_fee"),
			sop.evaluate_walkin_step: ("confirm_rate", "collect_payment"),
			sop.evaluate_deposit_step: ("quote_expected", "collect_or_link",
			                            "confirm_receipt", "remind_balance"),
			sop.evaluate_early_late_step: ("agree_fee", "post_fee"),
		}
		variants.append({**base, "amount": None, "existing_count": 0})
		tips = []
		for evaluate, steps in keys.items():
			for key in steps:
				for context in variants:
					tips.append(evaluate({"step_key": key}, context)["tip"])
		self.assertTrue(any("12.345" in t for t in tips))
		self.assertFalse(any("12.35" in t for t in tips))
