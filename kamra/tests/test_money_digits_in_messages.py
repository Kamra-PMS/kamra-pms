"""Amounts in server-written messages carry the currency's own decimals.

A message typed as `{0:,.2f}` printed 12.345 as 12.35 for a hotel in
Kuwaiti dinar (3 decimals) and 20000 as 20,000.00 for one in Ugandan shillings
(none). The activity log (`money_text`) and the refusals read the property's
currency: UGX 0, USD and INR 2, KWD 3 decimals. Nothing stored or calculated
changes; only the text does.
"""

from __future__ import annotations

import frappe

from kamra import api, cashier, deposit
from kamra import folio as folio_mod
from kamra.localization import amount_digits, exact_digits, money_text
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

# currency -> (property name, country, deposit held, charge on the bill, decimals it has)
CASES = {
	"UGX": ("UT Money UGX", "Uganda", 20000, 15000, 0),
	"USD": ("UT Money USD", "United States", 20.50, 10.25, 2),
	"INR": ("UT Money INR", "India", 1500.50, 1000, 2),
	"KWD": ("UT Money KWD", "Kuwait", 12.345, 10, 3),
}


def shown(amount: float, digits: int) -> str:
	"""An amount the way the screens print it, written out here on purpose
	(not through the code under test)."""
	return f"{amount:,.{digits}f}"


def balance_of(folio: str) -> float:
	return float(frappe.db.get_value("Folio", folio, "balance"))


class TestMoneyDigitsInMessages(AuditTestCase):
	properties = tuple(c[0] for c in CASES.values())

	def setUp(self):
		super().setUp()
		frappe.local.lang = "en"
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")

	def stay(self, currency: str):
		name, country, *_rest = CASES[currency]
		make_property(name, currency=currency, country=country, business_date=TODAY,
		              security_deposit_amount=1, require_cashier_pin=0)
		cashier.open_session(name, 500)
		rt = make_room_type(name, "MD", base_price=1000)
		room = make_room(name, rt, "MD1")
		res = make_reservation(name, rt, d(-1), d(2), status="Checked In", room=room)
		return name, res, guest_folio(res.name)

	def refusal(self, fn, *args, **kw) -> str:
		with self.assertRaises(frappe.ValidationError) as caught:
			fn(*args, **kw)
		return str(caught.exception)

	def test_the_digits_of_each_currency(self):
		self.assertEqual(exact_digits("UGX", 1250.0), 0)
		self.assertEqual(exact_digits("USD", 12.34), 2)
		self.assertEqual(exact_digits("KWD", 12.345), 3)
		# a fraction the currency doesn't show is still printed, never cut
		self.assertEqual(exact_digits("UGX", 1250.5), 2)
		self.assertEqual(exact_digits(None, 12.5), 2)

	def test_money_text_keeps_every_decimal_the_currency_has(self):
		expected = {
			"UGX": ((1250, "1,250"), (1250.5, "1,250.50")),
			"USD": ((28360.4, "28,360.40"), (12.34, "12.34")),
			"KWD": ((12.345, "12.345"), (12.5, "12.500"), (12, "12")),
			"INR": ((120000, "1,20,000"), (1234.5, "1,234.50")),
		}
		for currency, rows in expected.items():
			name = CASES[currency][0]
			make_property(name, currency=currency, country=CASES[currency][1])
			for amount, text in rows:
				with self.subTest(currency=currency, amount=amount):
					self.assertTrue(money_text(name, amount).endswith(text),
					                money_text(name, amount))
					self.assertEqual(money_text(name, -amount), "-" + money_text(name, amount))

	def test_closing_a_bill_that_is_owed_names_the_exact_amount(self):
		charged = {"UGX": 15000, "USD": 10.25, "INR": 1000.5, "KWD": 12.345}
		for currency, amount in charged.items():
			digits = CASES[currency][4]
			with self.subTest(currency=currency):
				_p, _res, folio = self.stay(currency)
				api.add_folio_charge(folio, "Misc", "Minibar", amount)
				owed = balance_of(folio)  # the charge and its tax
				if digits == 3:
					# a figure that only its third decimal tells from its rounding
					self.assertNotEqual(shown(owed, 3)[-1], "0")
				message = self.refusal(folio_mod.close_folio, folio)
				self.assertIn(f"{shown(owed, digits)} is still owed", message)

	def test_closing_a_bill_that_is_owed_back_names_the_exact_amount(self):
		paid = {"UGX": 15000, "USD": 10.25, "INR": 1000.5, "KWD": 12.345}
		for currency, amount in paid.items():
			with self.subTest(currency=currency):
				_p, _res, folio = self.stay(currency)
				api.add_folio_payment(folio, "Cash", amount, kind="Payment")
				message = self.refusal(folio_mod.close_folio, folio)
				self.assertIn(f"{shown(amount, CASES[currency][4])} is owed back", message)

	def test_deposit_refusals_name_the_exact_amount(self):
		for currency, (_name, _country, held, charge, digits) in CASES.items():
			with self.subTest(currency=currency):
				_p, res, folio = self.stay(currency)
				deposit.collect_deposit(res.name, held)
				for text in (self.refusal(deposit.refund_deposit, res.name, held * 5),
				             self.refusal(deposit.withhold_deposit, res.name, held * 5, "Damage")):
					self.assertIn(f"Only {shown(held, digits)} of the deposit is still held", text)
				# the bill takes some of the credit, so the refund is more than is left
				api.add_folio_charge(folio, "Misc", "Minibar", charge)
				left = -balance_of(folio)
				message = self.refusal(deposit.refund_deposit, res.name, held)
				self.assertIn(f"only has {shown(left, digits)} in credit", message)

	def test_check_out_names_the_exact_amount_owed(self):
		for currency, (_name, _country, _held, charge, digits) in CASES.items():
			with self.subTest(currency=currency):
				_p, res, folio = self.stay(currency)
				api.add_folio_charge(folio, "Misc", "Minibar", charge)
				message = self.refusal(api.check_out, res.name)
				# check-out posts the remaining nights first, so read the bill after it
				self.assertIn(f"{shown(balance_of(folio), digits)} is still owed", message)

	def test_the_action_log_keeps_the_exact_amount(self):
		for currency, (name, _country, held, _charge, digits) in CASES.items():
			with self.subTest(currency=currency):
				_p, res, _folio = self.stay(currency)
				deposit.collect_deposit(res.name, held)
				text = frappe.get_all(
					"Agent Action Log",
					filters={"action_type": "collect_security_deposit", "property": name,
					         "reference_name": res.name},
					pluck="rationale")[0]
				self.assertIn(f"security deposit {shown(held, digits)} held", text)

	def test_the_invoice_page_prints_every_decimal(self):
		from kamra import guest_messages
		for currency, (_name, _country, _held, charge, digits) in CASES.items():
			with self.subTest(currency=currency):
				_p, _res, folio = self.stay(currency)
				api.add_folio_charge(folio, "Misc", "Minibar", charge)
				page = guest_messages.invoice_html(folio)
				self.assertIn(shown(balance_of(folio), digits), page)
				self.assertIn(shown(charge, digits), page)

	def test_the_credit_refusal_prints_the_limit_in_the_currency_digits(self):
		from kamra import credit, ledger
		expected = {"UGX": "12,500", "USD": "12,500.00", "INR": "12,500.00", "KWD": "12,500.000"}
		for currency, text in expected.items():
			with self.subTest(currency=currency):
				name, country = CASES[currency][0], CASES[currency][1]
				make_property(name, currency=currency, country=country, business_date=TODAY)
				company = frappe.get_doc({"doctype": "Corporate Account",
				                          "company_name": f"UT Money Corp {currency}",
				                          "credit_allowed": 1}).insert(ignore_permissions=True).name
				account = ledger._ar_account(name, company)
				frappe.db.set_value("City Ledger Account", account, "credit_limit", 12500)
				out = credit.check_company_credit(company, name, amount=50000)
				self.assertIn(f"(limit {credit._symbol(name)}{text},", out["reasons"][0])

	def test_the_translated_refusals_keep_their_digits(self):
		"""Each translation's key changed with the message: a key that no longer
		matches would fall back to English, so check the words as well as the digits."""
		_p, res, folio = self.stay("KWD")
		api.add_folio_charge(folio, "Misc", "Minibar", 12.345)
		deposit.collect_deposit(res.name, 12.345)
		for lang in ("de", "es", "id", "zh"):
			with self.subTest(lang=lang):
				frappe.local.lang = lang
				api.add_folio_charge(folio, "Misc", "Meal", 40)
				for fn, arg, english in (
						(folio_mod.close_folio, folio, "Cannot close the folio"),
						(api.check_out, res.name, "Cannot check out"),
						(deposit.refund_deposit, res.name, "of the deposit")):
					message = self.refusal(fn, arg)
					self.assertNotIn(english, message)
					expected = shown(12.345 if fn is deposit.refund_deposit else balance_of(folio), 3)
					if fn is deposit.refund_deposit:
						# refunding more than the folio holds in credit
						expected = shown(max(-balance_of(folio), 0), 3)
					self.assertIn(expected, message)

	def test_the_translated_credit_refusal_keeps_its_digits(self):
		from kamra import credit, ledger
		name, country = CASES["KWD"][0], CASES["KWD"][1]
		make_property(name, currency="KWD", country=country, business_date=TODAY)
		company = frappe.get_doc({"doctype": "Corporate Account", "company_name": "UT Money Corp KWD",
		                          "credit_allowed": 1}).insert(ignore_permissions=True).name
		frappe.db.set_value("City Ledger Account", ledger._ar_account(name, company),
		                    "credit_limit", 12500)
		for lang in ("de", "es", "id", "zh"):
			with self.subTest(lang=lang):
				frappe.local.lang = lang
				reason = credit.check_company_credit(company, name, amount=50000)["reasons"][0]
				self.assertNotIn("Over the credit limit", reason)
				self.assertIn("12,500.000", reason)
