"""Money is calculated, stored and compared in the currency's own decimals.

A hotel in dinars (KWD, BHD, OMR, JOD, TND) keeps fils: a balance of 12.345
must stay 12.345 from the ledger entry to the credit check, not turn into
12.35 on the way. Hotels in 2-decimal currencies, and in whole-unit ones
(which still keep cents inside a calculation), get exactly the figures they
got before.

Each test runs for UGX (0 decimals), USD (2) and KWD (3); `calc` is the
decimals a calculation keeps: never fewer than 2, the currency's own above.
"""

from __future__ import annotations

import json

import frappe

from kamra import api, credit, golive, ledger, receivables
from kamra import erpnext_bridge as eb
from kamra import folio as folio_mod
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

PROP = "UT Money Calc"
COMPANY = "UT Money Calc Corp"


def _set_setting(prop: str, key: str, value) -> None:
	name = frappe.db.get_value("Property Setting", {"property": prop, "setting_key": key})
	if name:
		frappe.db.set_value("Property Setting", name, "value", json.dumps(value))
	else:
		frappe.get_doc({"doctype": "Property Setting", "property": prop,
		                "setting_key": key, "value": json.dumps(value)}
		               ).insert(ignore_permissions=True)
	clear_cache(prop)


class CalcDigitsBase:
	"""The scenarios; the subclasses below pick the currency."""

	currency: str
	calc: int  # decimals a calculation keeps

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP, currency=self.currency, business_date=TODAY)
		frappe.db.delete("Property Setting", {"property": PROP})
		clear_cache(PROP)
		self.rt = make_room_type(PROP, "STD", base_price=1000)
		self.rooms = [make_room(PROP, self.rt, n) for n in ("101", "102", "103")]
		if frappe.db.exists("Corporate Account", COMPANY):
			corp = frappe.get_doc("Corporate Account", COMPANY)
		else:
			corp = frappe.get_doc({"doctype": "Corporate Account", "company_name": COMPANY})
		corp.credit_allowed = 1
		corp.set("billing_rules", [{"charge_type": "Room", "pay_by": "Company"}])
		corp.insert(ignore_permissions=True) if corp.is_new() else corp.save(ignore_permissions=True)
		self.company = corp.name
		self.account = ledger._ar_account(PROP, self.company)
		frappe.db.set_value("City Ledger Account", self.account,
		                    {"credit_days": 0, "use_default_credit_days": 1,
		                     "credit_limit": 0})

	def tearDown(self):
		super().tearDown()
		clear_cache(PROP)

	# helpers -------------------------------------------------------------

	def r(self, value) -> float:
		"""What the calculation keeps of `value`."""
		return round(float(value), self.calc)

	def bill(self, amount, n=0):
		"""A guest folio of `amount` moved to the company's city ledger.
		Returns (folio, what the folio owed, so what the ledger was billed)."""
		res = make_reservation(PROP, self.rt, d(-1), d(1), status="Checked In",
		                       room=self.rooms[n])
		folio = guest_folio(res.name)
		api.add_folio_charge(folio, "Misc", "UT bill", amount, gst_rate=0)
		owed = float(frappe.db.get_value("Folio", folio, "balance"))
		ledger.transfer_to_city_ledger(folio, self.company, credit_check=False)
		return folio, owed

	def ledger_net(self):
		return float(frappe.db.sql(
			"""SELECT COALESCE(SUM(debit - credit), 0) FROM `tabCity Ledger Entry`
			   WHERE account = %s""", self.account)[0][0])

	def item(self, folio):
		return {r["folio"]: r for r in ledger.city_ledger_open_folios(self.account)}[folio]

	def locked_item(self, folio):
		out = ledger.locked_account_figures(self.account)
		return {r["folio"]: r for r in out["open_items"]}[folio], out

	# the bill itself ---------------------------------------------------------

	def test_a_bill_is_kept_exactly(self):
		folio, owed = self.bill(12.345)
		self.assertEqual(self.ledger_net(), owed)
		item, out = self.locked_item(folio)
		self.assertEqual((item["billed"], item["outstanding"], out["ar_balance"]),
		                 (owed, owed, owed))
		self.assertEqual(self.item(folio)["outstanding"], owed)
		self.assertEqual(frappe.db.get_value("City Ledger Account", self.account, "balance"),
		                 owed)
		if self.calc == 3:
			self.assertEqual(owed, 12.345)

	# a part payment -------------------------------------------------------

	def test_a_part_payment_is_stored_and_applied_exactly(self):
		folio, owed = self.bill(12.345)
		out = ledger.city_ledger_settle(self.account, 5.006)
		part = self.r(5.006)
		self.assertEqual(out["unapplied"], 0)
		self.assertEqual(out["applied"], [{"folio": folio, "amount": part}])
		self.assertEqual(frappe.db.get_value("City Ledger Entry", out["payment"], "credit"), part)
		paid = float(frappe.db.sql(
			"""SELECT SUM(credit) FROM `tabFolio Ledger Entry`
			   WHERE folio = %s AND source_doctype = 'City Ledger Entry'""", folio)[0][0])
		self.assertEqual(paid, part)
		left = self.r(owed - part)
		self.assertEqual(self.locked_item(folio)[0]["outstanding"], left)
		self.assertEqual(self.item(folio)["outstanding"], left)
		self.assertEqual(out["balance"], left)
		acc = ledger.city_ledger_account(self.account)
		self.assertEqual(acc["open_items"][0]["outstanding"], left)
		self.assertEqual(acc["open_balance"], left)

	def test_paying_the_rest_closes_the_bill(self):
		folio, owed = self.bill(12.345)
		ledger.city_ledger_settle(self.account, 5.006)
		rest = self.r(owed - self.r(5.006))
		out = ledger.city_ledger_settle(self.account, rest)
		self.assertEqual(out["unapplied"], 0)
		self.assertEqual(out["balance"], 0)
		self.assertEqual(ledger.city_ledger_open_folios(self.account)[0]["outstanding"], 0)

	# a payment bigger than the bills -------------------------------------------

	def test_the_excess_stays_as_unapplied_credit(self):
		folio, owed = self.bill(12.345)
		pay = self.r(owed + 7.656)
		out = ledger.city_ledger_settle(self.account, pay)
		extra = self.r(pay - owed)
		self.assertEqual(out["applied"], [{"folio": folio, "amount": owed}])
		self.assertEqual(out["unapplied"], extra)
		self.assertEqual(out["balance"], -extra)
		acc = ledger.city_ledger_account(self.account)
		self.assertEqual(acc["unapplied_credit"], extra)
		self.assertEqual(acc["payments"][0]["unapplied"], extra)
		self.assertEqual(ledger.locked_account_figures(self.account)["ar_balance"], -extra)
		# the next bill is settled from it
		folio2, owed2 = self.bill(12.345, n=1)
		self.assertEqual(self.item(folio2)["paid"], min(extra, owed2))

	# explicit allocation ----------------------------------------------------------

	def test_an_explicit_allocation_keeps_every_decimal(self):
		a, owed_a = self.bill(12.345)
		b, owed_b = self.bill(20.001, n=1)
		take = self.r(5.006)
		out = ledger.city_ledger_settle(
			self.account, take, allocations=[{"folio": b, "amount": take}])
		self.assertEqual(out["applied"], [{"folio": b, "amount": take}])
		self.assertEqual(self.item(b)["outstanding"], self.r(owed_b - take))
		self.assertEqual(self.item(a)["outstanding"], owed_a)

	def test_oldest_bill_first_across_two_bills(self):
		a, owed_a = self.bill(12.345)
		b, owed_b = self.bill(20.001, n=1)
		pay = self.r(owed_a + 3.003)
		out = ledger.city_ledger_settle(self.account, pay)
		self.assertEqual([x["amount"] for x in out["applied"]],
		                 [owed_a, self.r(pay - owed_a)])
		self.assertEqual(self.item(b)["outstanding"], self.r(owed_b - self.r(pay - owed_a)))

	# reversing a payment ---------------------------------------------------------------

	def test_reversing_a_payment_brings_back_what_it_paid(self):
		folio, owed = self.bill(12.345)
		out = ledger.city_ledger_settle(self.account, 5.006)
		rev = ledger.reverse_city_ledger_payment(out["payment"], reason_code="REV-BOUNCE")
		part = self.r(5.006)
		self.assertEqual(rev["amount"], part)
		self.assertEqual(rev["reopened"], [{"folio": folio, "amount": part}])
		self.assertEqual(self.item(folio)["outstanding"], owed)
		self.assertEqual(rev["balance"], owed)

	# credit control ------------------------------------------------------------------------

	def test_credit_check_counts_the_exact_balance(self):
		folio, owed = self.bill(12.345)
		frappe.db.set_value("City Ledger Account", self.account, "credit_limit", 100)
		_set_setting(PROP, "credit_control", "warn")
		res = credit.check_company_credit(self.company, PROP, 7.656)
		self.assertEqual(res["amount"], self.r(7.656))
		self.assertEqual(res["ar_balance"], owed)
		self.assertEqual(res["exposure"], self.r(owed + self.r(7.656)))

	def test_a_fil_over_the_limit_is_over(self):
		folio, owed = self.bill(12.345)
		_set_setting(PROP, "credit_control", "block")
		amount = self.r(7.656)
		exposure = self.r(owed + amount)
		# a currency with fils holds the limit to the fil; one with cents
		# lets half a cent go, as it always has
		gap = 0.001 if self.calc == 3 else 0.004
		frappe.db.set_value("City Ledger Account", self.account, "credit_limit",
		                    round(exposure - gap, 6))
		res = credit.check_company_credit(self.company, PROP, amount)
		if self.calc == 3:
			self.assertFalse(res["ok"])
			self.assertEqual(res["over_limit_by"], 0.001)
		else:
			self.assertTrue(res["ok"])
			self.assertEqual(res["over_limit_by"], 0)

	def test_exposure_counts_what_in_house_company_folios_owe(self):
		_set_setting(PROP, "credit_control", "warn")
		res = make_reservation(PROP, self.rt, d(-1), TODAY, status="Checked In",
		                       room=self.rooms[2], booking_type="Corporate",
		                       company=self.company)
		folio_mod.post_remaining_nights(res)
		cf = frappe.db.get_value("Folio", {"reservation": res.name, "folio_type": "Company"})
		frappe.db.set_value("Folio", cf, "balance", 12.345, update_modified=False)
		self.assertEqual(credit.in_house_exposure(self.company, PROP), self.r(12.345))
		checked = credit.check_company_credit(self.company, PROP, 0)
		self.assertEqual(checked["in_house"], self.r(12.345))
		self.assertEqual(checked["exposure"], self.r(12.345))

	# the receivables screen: write-off, tax withheld, moving a bill, a typed invoice ----

	def test_a_write_off_takes_off_exactly_what_was_asked(self):
		folio, owed = self.bill(12.345)
		out = receivables.write_off_ar_bill(self.account, folio, 5.006,
		                                    reason_code="ADJ-BADDEBT", reason="UT gone")
		part = self.r(5.006)
		self.assertEqual(frappe.db.get_value("City Ledger Entry", out["entry"], "credit"), part)
		self.assertEqual(self.item(folio)["outstanding"], self.r(owed - part))
		# the whole of what is left, to the last fil, closes it
		receivables.write_off_ar_bill(self.account, folio, self.r(owed - part),
		                              reason_code="ADJ-BADDEBT", reason="UT rest")
		self.assertEqual(self.item(folio)["outstanding"], 0)
		self.assertEqual(self.ledger_net(), 0)

	def test_tax_withheld_clears_exactly_that_part_of_the_bill(self):
		folio, owed = self.bill(12.345)
		held = self.r(0.247)
		out = ledger.city_ledger_settle(
			self.account, self.r(owed - held),
			withholdings=[{"folio": folio, "amount": 0.247, "tax": "TDS-194C", "rate": 2}])
		self.assertEqual(out["unapplied"], 0)
		self.assertEqual(self.item(folio)["outstanding"], 0)
		row = receivables.withheld_tax(PROP)["rows"][0]
		self.assertEqual(row["amount"], held)
		self.assertEqual(receivables.withheld_tax(PROP)["total"], held)

	def test_moving_a_bill_moves_exactly_what_it_owes(self):
		folio, owed = self.bill(12.345)
		ledger.city_ledger_settle(self.account, 5.006)
		other = frappe.get_doc({"doctype": "Corporate Account",
		                        "company_name": COMPANY + " Two", "credit_allowed": 1}
		                       ).insert(ignore_permissions=True)
		to_account = ledger._ar_account(PROP, other.name)
		left = self.r(owed - self.r(5.006))
		receivables.transfer_ar_invoice(self.account, folio, to_account, "wrong company")
		moved = {r["folio"]: r for r in ledger.city_ledger_open_folios(to_account)}[folio]
		self.assertEqual(moved["outstanding"], left)
		self.assertEqual(self.item(folio)["outstanding"], 0)

	def test_a_typed_invoice_line_keeps_the_decimals(self):
		out = receivables.create_ar_invoice(
			self.account, [{"charge_type": "Misc", "description": "UT line",
			                "amount": 12.345, "qty": 3, "gst_rate": 0}])
		billed = {r["folio"]: r for r in ledger.city_ledger_open_folios(self.account)}
		line = frappe.get_all("Folio Charge", filters={"charge_type": "Misc",
		                                               "description": "UT line"},
		                      fields=["amount"])[0]
		self.assertEqual(line.amount, self.r(12.345 * 3))
		self.assertEqual(sum(r["billed"] for r in billed.values()),
		                 self.r(float(frappe.db.get_value(
			                 "Folio", {"invoice_number": out["invoice_number"]}, "grand_total"))))

	def test_the_receivables_list_adds_up_in_the_hotels_decimals(self):
		folio, owed = self.bill(12.345)
		ledger.city_ledger_settle(self.account, 5.006)
		listed = receivables.ar_accounts(PROP)
		row = [r for r in listed["accounts"] if r["name"] == self.account][0]
		self.assertEqual(row["total_debit"], owed)
		self.assertEqual(row["total_credit"], self.r(5.006))
		self.assertEqual(row["balance"], self.r(owed - self.r(5.006)))
		self.assertEqual(listed["summary"]["billed_pending"], row["balance"])

	# the go-live files -----------------------------------------------------------------

	@property
	def cell(self):
		"""12.345 as a file has it: without three decimals in the currency a
		lone 12.345 is twelve thousand (migrate.file_amounts)."""
		return "12.345" if self.calc == 3 else "12.3450"

	def test_the_go_live_files_keep_the_decimals(self):
		frappe.db.set_value("Reservation", {"property": PROP}, "status", "Cancelled")
		res = make_reservation(PROP, self.rt, d(-1), d(1), status="Checked In",
		                       room=self.rooms[0])
		opening = (
			"Type,Room,Company,Invoice No,Invoice Date,Amount\n"
			f"In-house,101,,,,{self.cell}\n"
			f"City ledger,,{COMPANY},UT-OLD-1,{d(-20)},{self.cell}\n")
		want = self.r(12.345)
		pre = golive.preview_opening(PROP, opening)
		self.assertEqual({c["category"]: c["total"] for c in pre["categories"]},
		                 {"in_house": want, "ar": want, "deposit": 0})
		out = golive.run_opening(PROP, opening)
		self.assertEqual(out["errors"], [])
		self.assertEqual(out["totals"]["ar"], want)
		self.assertEqual(frappe.db.get_value(
			"Folio Charge", {"parent": guest_folio(res.name), "charge_type": "Opening Balance"},
			"amount"), want)
		self.assertEqual(frappe.db.get_value(
			"City Ledger Entry", {"account": self.account, "kind": "Invoice"}, "debit"),
			float(frappe.db.get_value("Folio", {"invoice_number": "UT-OLD-1"}, "grand_total")))
		if self.calc == 3:
			self.assertEqual(frappe.db.get_value(
				"City Ledger Entry", {"account": self.account, "kind": "Invoice"}, "debit"),
				12.345)
		rec = golive.reconcile(PROP, opening_csv=opening)
		cats = {c["category"]: c for c in rec["categories"]}
		self.assertTrue(cats["in_house"]["matched"], cats["in_house"]["problems"])
		self.assertEqual(cats["in_house"]["kamra_total"], want)
		self.assertEqual(cats["ar"]["file_total"], want)

	def test_a_credit_limit_in_the_companies_file_keeps_the_decimals(self):
		csv = f"Company Name,Credit Limit\n{COMPANY},\"{self.cell}\"\n"
		want = self.r(12.345)
		self.assertEqual(golive.preview_companies(PROP, csv)["sample"][0]["credit_limit"], want)
		golive.run_companies(PROP, csv)
		self.assertEqual(float(frappe.db.get_value("City Ledger Account", self.account,
		                                           "credit_limit")), want)
		rec = golive.reconcile(PROP, companies_csv=csv)
		cat = [c for c in rec["categories"] if c["category"] == "companies"][0]
		self.assertTrue(cat["matched"], cat["problems"])
		self.assertEqual(cat["file_total"], want)

	# the books that go to ERPNext -----------------------------------------------------------

	def test_the_daily_journal_keeps_the_decimals_and_balances(self):
		rows = [
			{"ledger": "Guest", "transaction_code": "1000", "debit": 12.962, "credit": 0,
			 "gl_code": None, "charge_total": 12.962, "charge_tax": 0.617},
			{"ledger": "Guest", "transaction_code": "9001", "debit": 0, "credit": 12.962,
			 "gl_code": None, "charge_total": None, "charge_tax": None},
		]
		accounts = {"Guest": "G", "Tax": "T", "1000": "Rooms", "9001": "Cash"}
		lines, missing = eb.journal_lines(rows, accounts, self.calc)
		self.assertEqual(missing, [])
		by = {ln["account"]: ln for ln in lines}
		self.assertEqual(by["Cash"]["debit"], self.r(12.962))
		self.assertEqual(by["T"]["credit"], self.r(0.617))
		self.assertEqual(by["Rooms"]["credit"], self.r(12.962 - 0.617))
		self.assertEqual(round(sum(ln["debit"] for ln in lines), self.calc),
		                 round(sum(ln["credit"] for ln in lines), self.calc))

	# giving a payment back ----------------------------------------------------------------

	def test_refunding_a_payment_gives_back_exactly_that_payment(self):
		from kamra import cashier
		cashier.open_session(PROP, 500)
		res = make_reservation(PROP, self.rt, d(-1), d(1), status="Checked In", room=self.rooms[1])
		folio = guest_folio(res.name)
		paid = self.r(12.345)
		api.add_folio_payment(folio, "Cash", paid)
		row = frappe.get_doc("Folio", folio).payments[-1]
		api.refund_folio_payment(folio, None, payment_row=row.name, reason="UT back")
		back = frappe.get_doc("Folio", folio).payments[-1]
		self.assertEqual(back.amount, -row.amount)
		with self.assertRaises(frappe.ValidationError):  # nothing left to give back
			api.refund_folio_payment(folio, None, payment_row=row.name, reason="UT again")

	# the group bill at check-out --------------------------------------------------------

	def test_the_group_bill_at_checkout_is_the_exact_balance(self):
		from kamra.checkout import group_bill_position
		gb = frappe.get_doc({
			"doctype": "Group Booking", "property": PROP, "group_name": "UT Money Group",
			"check_in_date": d(-1), "check_out_date": TODAY, "status": "Confirmed"}
		).insert(ignore_permissions=True)
		res = make_reservation(PROP, self.rt, d(-1), TODAY, status="Checked In",
		                       room=self.rooms[0], group_booking=gb.name)
		gb.db_set({"master_reservation": res.name, "master_pays": "Room only"})
		api.post_stay_charge(res.name, "Room", "UT night", 1000)
		bill = frappe.db.get_value("Folio", {"group_booking": gb.name, "folio_type": "Group"})
		frappe.db.set_value("Folio", bill, "balance", 12.345)
		pos = group_bill_position(res.name)
		self.assertEqual(pos["owed"], self.r(12.345))
		self.assertEqual([f["balance"] for f in pos["folios"]], [self.r(12.345)])

	# a company bill from the till, cancelled --------------------------------------

	def test_cancelling_a_pos_company_bill_credits_all_of_it(self):
		from kamra import pos
		outlet = frappe.get_doc({
			"doctype": "POS Outlet", "property": PROP, "outlet_name": "UT Calc Bar",
			"outlet_type": "Restaurant", "gst_rate": 5}).insert(ignore_permissions=True).name
		dosa = frappe.get_doc({
			"doctype": "Menu Item", "property": PROP, "outlet": outlet,
			"item_name": "UT Calc Dosa", "category": "Food", "price": 12.345,
			"is_veg": 1, "available": 1, "prep_station": "Kitchen",
		}).insert(ignore_permissions=True).name
		order = pos.create_order(outlet, [{"menu_item": dosa, "qty": 1}],
		                         table_no="T1")["order"]
		out = pos.bill_to_company(order, self.account)
		total = float(frappe.db.get_value("Folio", out["folio"], "grand_total"))
		if self.calc == 3:
			self.assertNotEqual(total, round(total, 2))  # the case is a real one
		self.assertEqual(self.item(out["folio"])["outstanding"], self.r(total))
		res = pos.cancel_order(order, reason="Wrong company")
		self.assertEqual(res["credited"], self.r(total))
		self.assertEqual(self.item(out["folio"])["outstanding"], 0)
		self.assertEqual(self.ledger_net(), 0)


class PayablesDigitsBase:
	"""Supplier bills of a hotel keep the currency's decimals."""

	currency: str
	calc: int

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.payables", "kamra.business_date")
		make_property(PROP, currency=self.currency, business_date=TODAY)
		frappe.db.delete("Vendor Bill", {"property": PROP})
		frappe.db.delete("Vendor", {"property": PROP})
		from kamra import payables
		self.payables = payables
		self.vendor = payables.save_vendor(PROP, "UT Calc Grocer", payment_terms_days=15)["vendor"]

	def r(self, value) -> float:
		return round(float(value), self.calc)

	def test_a_bill_and_its_payments_keep_the_decimals(self):
		bill = self.payables.create_vendor_bill(
			PROP, self.vendor, amount=12.345, tax_rate=5, bill_date=d(-1))
		amount = self.r(12.345)
		tax = self.r(amount * 5 / 100)
		total = self.r(amount + tax)
		self.assertEqual((bill["amount"], bill["tax_amount"], bill["total"]),
		                 (amount, tax, total))
		self.payables.approve_vendor_bill(bill["name"])
		part = self.r(5.006)
		paid = self.payables.pay_vendor_bill(bill["name"], 5.006)
		self.assertEqual((paid["paid"], paid["outstanding"], paid["status"]),
		                 (part, self.r(total - part), "Part Paid"))
		self.assertEqual(frappe.db.get_value(
			"Vendor Bill Payment", {"parent": bill["name"]}, "amount"), part)
		# the rest, to the last fil, closes it; a fil more is refused
		rest = self.r(total - part)
		bigger = self.r(rest + 10 ** -self.calc) if self.calc == 3 else self.r(rest + 0.01)
		with self.assertRaises(frappe.ValidationError):
			self.payables.pay_vendor_bill(bill["name"], bigger)
		done = self.payables.pay_vendor_bill(bill["name"], rest)
		self.assertEqual((done["outstanding"], done["status"]), (0, "Paid"))

	def test_aging_keeps_the_decimals(self):
		bill = self.payables.create_vendor_bill(PROP, self.vendor, amount=12.345,
		                                        bill_date=d(-30), due_date=d(-20))
		self.payables.approve_vendor_bill(bill["name"])
		out = self.payables.payables_aging(PROP)
		self.assertEqual(out["totals"]["balance"], self.r(12.345))
		self.assertEqual(out["vendors"][0]["overdue"], self.r(12.345))


class FxDigitsBase:
	"""A payment in a foreign currency: the foreign amount keeps the foreign
	currency's decimals, the home amount the hotel's."""

	home: str
	home_calc: int

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP, currency=self.home, business_date=TODAY)
		frappe.db.delete("Exchange Rate", {"property": PROP})
		rt = make_room_type(PROP, "STD", base_price=1000)
		res = make_reservation(PROP, rt, d(-1), d(1), status="Checked In",
		                       room=make_room(PROP, rt, "101"))
		self.folio = guest_folio(res.name)
		from kamra import cashier
		cashier.open_session(PROP, 500)

	def pay(self, currency, rate, fx):
		ledger.upsert_exchange_rate(PROP, currency, rate, rate)
		api.add_folio_payment(self.folio, "Cash", fx, currency=currency)
		return frappe.get_doc("Folio", self.folio).payments[-1]


class TestPayablesUGX(PayablesDigitsBase, AuditTestCase):
	properties = (PROP,)
	currency, calc = "UGX", 2


class TestPayablesUSD(PayablesDigitsBase, AuditTestCase):
	properties = (PROP,)
	currency, calc = "USD", 2


class TestPayablesKWD(PayablesDigitsBase, AuditTestCase):
	properties = (PROP,)
	currency, calc = "KWD", 3


class TestFxHomeKWD(FxDigitsBase, AuditTestCase):
	"""A dinar hotel takes dollars: the home amount keeps its fils."""
	properties = (PROP,)
	home, home_calc = "KWD", 3

	def test_home_amount_keeps_the_fils(self):
		pay = self.pay("USD", 0.30825, 100)
		self.assertEqual((pay.fx_amount, pay.amount), (100, 30.825))

	def test_a_sub_cent_foreign_amount_is_still_cut_to_cents(self):
		pay = self.pay("USD", 0.3, 12.346)
		self.assertEqual((pay.fx_amount, pay.amount), (12.35, 3.705))


class TestFxHomeUSD(FxDigitsBase, AuditTestCase):
	"""A dollar hotel takes dinars: the foreign amount keeps its fils, the
	home amount stays in cents; a currency without decimals keeps cents."""
	properties = (PROP,)
	home, home_calc = "USD", 2

	def test_foreign_amount_keeps_the_fils(self):
		pay = self.pay("KWD", 3.25, 12.345)
		self.assertEqual((pay.fx_amount, pay.amount), (12.345, 40.12))

	def test_a_yen_amount_is_kept_to_cents_as_before(self):
		pay = self.pay("JPY", 0.0067, 1000.505)
		self.assertEqual((pay.fx_amount, pay.amount), (1000.51, 6.70))



class TestCalcDigits(AuditTestCase):
	"""The helpers: two decimals unless the currency has more."""
	properties = (PROP,)

	def test_digits_by_currency(self):
		for currency, want in (("UGX", 2), ("JPY", 2), ("IDR", 2), ("USD", 2), ("INR", 2),
		                       ("KWD", 3), ("BHD", 3), ("OMR", 3), ("JOD", 3), ("TND", 3)):
			make_property(PROP, currency=currency, business_date=TODAY)
			self.assertEqual(ledger.calc_digits(PROP), want, currency)
		self.assertEqual(ledger.calc_digits(None), 2)
		self.assertEqual(ledger.account_digits(None), 2)

	def test_cent_thresholds_shrink_only_beyond_two_decimals(self):
		self.assertEqual(ledger.cent_tol(0.005, 2), 0.005)
		self.assertEqual(ledger.cent_tol(0.009, 0), 0.009)
		self.assertEqual(ledger.cent_tol(0.005, 3), 0.0005)
		self.assertEqual(ledger.cent_tol(0.009, 3), 0.0009)

	def test_a_fil_is_not_dropped_from_aging(self):
		item = {"outstanding": 0.004, "due_date": d(-5), "invoice_date": d(-10),
		        "folio": "F"}
		self.assertEqual(ledger._netted([item], 0), [])  # cents: under half a cent
		self.assertEqual(len(ledger._netted([item], 0, 3)), 1)
		self.assertEqual(ledger.overdue_past_grace([item], 0, 0, TODAY, 3)[0], 0.004)

	def test_the_foreign_figure_is_rounded_up_in_the_foreign_decimals(self):
		self.assertEqual(ledger.home_to_fx(100, 3.25, digits=3), 30.770)
		self.assertEqual(ledger.home_to_fx(100, 3.25), 30.77)  # cents, as before
		self.assertEqual(ledger.home_to_fx(100, 3.33, digits=3), 30.031)
		self.assertEqual(ledger.home_to_fx(100, 3.33), 30.04)
		self.assertEqual(ledger.fx_to_home(12.345, 3.25, 3), 40.121)
		self.assertEqual(ledger.fx_to_home(12.345, 3.25), 40.12)


class TestUGX(CalcDigitsBase, AuditTestCase):
	properties = (PROP,)
	currency, calc = "UGX", 2


class TestUSD(CalcDigitsBase, AuditTestCase):
	properties = (PROP,)
	currency, calc = "USD", 2


class TestKWD(CalcDigitsBase, AuditTestCase):
	properties = (PROP,)
	currency, calc = "KWD", 3
