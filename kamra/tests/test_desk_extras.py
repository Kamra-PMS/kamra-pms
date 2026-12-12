"""Desk extras (#535): turnaways, house accounts, loyalty points and
express check-out, each off until Settings > Front Desk > Desk extras turns
it on."""

from __future__ import annotations

from unittest.mock import patch

import frappe

from kamra import api, desk_extras
from kamra import folio as folio_mod
from kamra.custom_reports import _run_dataset, list_report_datasets
from kamra.settings import clear_cache
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	guest_folio,
	make_guest,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)
from kamra.tests.test_assign_room_setting import set_setting
from kamra.tests.test_billing_approvals_split import set_pin


def _balance(folio: str) -> float:
	return float(frappe.db.get_value("Folio", folio, "balance") or 0)


class DeskExtrasTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_A, business_date=TODAY)
		# only this feature's own settings: the site is shared with other tests
		frappe.db.delete("Property Setting", {"property": PROP_A, "setting_key": (
			"in", [*desk_extras.FEATURES.values(), "loyalty_points_per_unit", "loyalty_point_value"])})
		clear_cache(PROP_A)
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)
		self.room = make_room(PROP_A, self.rt, "101")

	def on(self, *keys):
		for k in keys:
			set_setting(PROP_A, desk_extras.FEATURES[k], 1)

	def stay_in_house(self, **fields):
		res = make_reservation(PROP_A, self.rt, d(-2), d(0), status="Checked In",
		                       room=self.room, **fields)
		folio_mod.post_remaining_nights(res)
		return res, guest_folio(res.name)


class TestOffByDefault(DeskExtrasTestCase):
	def test_every_feature_refuses_until_turned_on(self):
		self.assertEqual(desk_extras.desk_features(PROP_A)["turnaways"], False)
		with self.assertRaises(frappe.ValidationError):
			desk_extras.log_turnaway(PROP_A, d(2), "Sold out")
		with self.assertRaises(frappe.ValidationError):
			desk_extras.open_house_account(PROP_A, "Staff meals")
		with self.assertRaises(frappe.ValidationError):
			desk_extras.loyalty_account(PROP_A, make_guest())
		self.assertNotIn("turnaways", [x["id"] for x in list_report_datasets(PROP_A)])


class TestTurnaways(DeskExtrasTestCase):
	def test_logged_and_reported(self):
		self.on("turnaways")
		desk_extras.log_turnaway(PROP_A, d(2), "Sold out", nights=3, room_type=self.rt,
		                         rooms=2, adults=2, children=1, source="Phone")
		desk_extras.log_turnaway(PROP_A, d(5), "Rate too high", source="Website")
		self.assertIn("turnaways", [x["id"] for x in list_report_datasets(PROP_A)])
		out = _run_dataset(PROP_A, "turnaways", d(0), d(10))
		rows = {r["reason"]: r for r in out["rows"]}
		self.assertEqual(rows["Sold out"]["room_nights"], 6)
		self.assertEqual(rows["Sold out"]["guests"], 3)
		self.assertEqual(rows["Sold out"]["room_type"], "UT STD")
		self.assertEqual(rows["Rate too high"]["source"], "Website")
		# by reason, the way the report screen groups it
		grouped = _run_dataset(PROP_A, "turnaways", d(0), d(10),
		                       columns=["reason", "room_nights"], group_by=["reason"])
		self.assertEqual(len(grouped["rows"]), 2)

	def test_refuses_bad_input(self):
		self.on("turnaways")
		with self.assertRaises(frappe.ValidationError):
			desk_extras.log_turnaway(PROP_A, d(2), "Sold out", nights=0)
		with self.assertRaises(frappe.ValidationError):
			desk_extras.log_turnaway(PROP_A, d(2), "Not a reason")


class TestHouseAccounts(DeskExtrasTestCase):
	def test_open_charge_pay_close(self):
		self.on("house_accounts")
		folio = desk_extras.open_house_account(PROP_A, "  Walk-in   souvenir sale ")["folio"]
		self.assertEqual(frappe.db.get_value("Folio", folio, ["folio_type", "guest_name", "reservation"]),
		                 ("House", "Walk-in souvenir sale", None))
		self.assertEqual([a.name for a in desk_extras.house_accounts(PROP_A)], [folio])
		api.add_folio_charge(folio, "Misc", "Souvenir mug", 500, 0)
		with self.assertRaises(frappe.ValidationError):
			api.close_folio(folio)  # owes 500
		api.add_folio_payment(folio, "Cash", _balance(folio))
		number = api.close_folio(folio)["invoice_number"]
		self.assertTrue(number)
		self.assertEqual(desk_extras.house_accounts(PROP_A), [])
		self.assertEqual(desk_extras.house_accounts(PROP_A, "Closed")[0].invoice_number, number)
		# the bill is the account's own: no company named on it
		self.assertEqual(frappe.db.get_value("Folio", folio, "billed_to_guest"), 1)

	def test_internal_charges_written_off_with_an_allowance(self):
		self.on("house_accounts")
		folio = desk_extras.open_house_account(PROP_A, "Staff meals")["folio"]
		api.add_folio_charge(folio, "Misc", "Lunch, kitchen team", 800, 0)
		set_pin("Administrator", "1357")  # a manager signs their own allowance
		api.post_allowance(folio, _balance(folio), "Staff meals, December", pin="1357")
		self.assertAlmostEqual(_balance(folio), 0, 2)
		self.assertTrue(api.close_folio(folio)["invoice_number"])

	def test_needs_a_name(self):
		self.on("house_accounts")
		with self.assertRaises(frappe.ValidationError):
			desk_extras.open_house_account(PROP_A, "   ")


class TestLoyalty(DeskExtrasTestCase):
	def setUp(self):
		super().setUp()
		self.on("loyalty")
		set_setting(PROP_A, "loyalty_points_per_unit", 0.1)  # 1 point per 10 spent
		set_setting(PROP_A, "loyalty_point_value", 1)

	def check_out(self, res, folio):
		api.add_folio_payment(folio, "Cash", _balance(folio))
		api.check_out(res.name)

	def test_earned_once_at_check_out_on_spend_before_tax(self):
		res, folio = self.stay_in_house()
		spend = float(frappe.db.get_value("Folio", folio, "charges_total"))
		self.check_out(res, folio)
		self.assertEqual(desk_extras.points_balance(PROP_A, res.guest), int(spend * 0.1))
		desk_extras.earn_for_stay(frappe.get_doc("Reservation", res.name))
		self.assertEqual(desk_extras.points_balance(PROP_A, res.guest), int(spend * 0.1))

	def test_undone_check_out_takes_the_points_back(self):
		res, folio = self.stay_in_house()
		self.check_out(res, folio)
		folio_mod.close_folio(folio)
		api.reinstate_checkout(res.name, "Checked out by mistake")
		self.assertEqual(desk_extras.points_balance(PROP_A, res.guest), 0)

	def guest_bill(self, amount: float = 1000):
		"""An open bill with a guest on it and no stay."""
		set_setting(PROP_A, "house_accounts_enabled", 1)
		folio = desk_extras.open_house_account(PROP_A, "UT loyalty guest")["folio"]
		guest = make_guest()
		frappe.db.set_value("Folio", folio, "guest", guest)
		api.add_folio_charge(folio, "Misc", "Spa day", amount, 0)
		return folio, guest

	def test_redeem_is_an_allowance_and_cannot_overspend(self):
		folio, guest = self.guest_bill(1000)
		desk_extras.adjust_points(PROP_A, guest, 300, "Welcome bonus")
		owed = _balance(folio)
		out = desk_extras.redeem_points(folio, 200)
		self.assertEqual(out["amount"], 200)
		self.assertEqual(out["balance"], 100)
		self.assertAlmostEqual(_balance(folio), owed - 200, 2)
		line = frappe.get_all("Folio Charge", filters={"parent": folio, "charge_type": "Allowance"},
		                      fields=["amount", "gst_rate", "allowance_serial"])
		self.assertEqual(len(line), 1)
		self.assertAlmostEqual(float(line[0].amount), -200, 2)
		self.assertEqual(line[0].allowance_serial, out["serial"])
		self.assertTrue(frappe.db.exists("Allowance Request",
		                                 {"serial": out["serial"], "status": "Approved"}))
		with self.assertRaises(frappe.ValidationError):
			desk_extras.redeem_points(folio, 101)  # more than the guest has
		# points worth more than the bill owes are refused
		desk_extras.adjust_points(PROP_A, guest, 100000, "Test top-up")
		with self.assertRaises(frappe.ValidationError):
			desk_extras.redeem_points(folio, int(_balance(folio)) + 1)
		hist = desk_extras.loyalty_account(PROP_A, guest)["history"]
		self.assertEqual({h.kind for h in hist}, {"Adjust", "Redeem"})

	def test_points_are_per_property(self):
		folio, guest = self.guest_bill()
		desk_extras.adjust_points(PROP_A, guest, 50, "Bonus")
		self.assertEqual(desk_extras.points_balance(PROP_A, guest), 50)
		self.assertEqual(desk_extras.points_balance("UT Audit B", guest), 0)

	def test_redeemed_points_earn_nothing(self):
		res, folio = self.stay_in_house()
		spend = float(frappe.db.get_value("Folio", folio, "charges_total"))
		desk_extras.adjust_points(PROP_A, res.guest, 500, "Bonus")
		desk_extras.redeem_points(folio, 500)
		self.check_out(res, folio)
		earned = frappe.db.get_value("Loyalty Point Entry", {"reservation": res.name, "kind": "Earn"},
		                             "points")
		self.assertEqual(earned, int((spend - 500) * 0.1))

	def test_adjust_needs_a_reason_and_stays_above_zero(self):
		guest = make_guest()
		with self.assertRaises(frappe.ValidationError):
			desk_extras.adjust_points(PROP_A, guest, 10, " ")
		with self.assertRaises(frappe.ValidationError):
			desk_extras.adjust_points(PROP_A, guest, -1, "Correction")


class TestExpressCheckout(DeskExtrasTestCase):
	def setUp(self):
		super().setUp()
		self.on("express_checkout")

	def test_paid_up_guest_out_in_one_step_with_invoice_emailed(self):
		res, folio = self.stay_in_house()
		api.add_folio_payment(folio, "Cash", _balance(folio))
		with patch("frappe.sendmail") as mail:
			out = desk_extras.express_check_out(res.name, send_via="email",
			                                    email="guest@example.com")
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "status"), "Checked Out")
		number = frappe.db.get_value("Folio", folio, "invoice_number")
		self.assertEqual(out["invoices"], [number])
		mail.assert_called_once()
		self.assertEqual(mail.call_args.kwargs["recipients"], ["guest@example.com"])
		self.assertIn(number, mail.call_args.kwargs["attachments"][0]["fcontent"].decode())

	def test_off_refuses(self):
		set_setting(PROP_A, "express_checkout_enabled", 0)
		res, folio = self.stay_in_house()
		api.add_folio_payment(folio, "Cash", _balance(folio))
		with self.assertRaises(frappe.ValidationError):
			desk_extras.express_check_out(res.name, send_via="none")

	def test_refused_while_money_is_owed(self):
		res, _folio = self.stay_in_house()
		with self.assertRaises(frappe.ValidationError):
			desk_extras.express_check_out(res.name, send_via="none")
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "status"), "Checked In")

	def test_email_needs_an_address_and_whatsapp_a_template(self):
		res, folio = self.stay_in_house()
		api.add_folio_payment(folio, "Cash", _balance(folio))
		with self.assertRaises(frappe.ValidationError):
			desk_extras.express_check_out(res.name, send_via="email")
		with self.assertRaises(frappe.ValidationError):
			desk_extras.express_check_out(res.name, send_via="whatsapp")
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "status"), "Checked In")
