"""A levy is kept to the currency's own decimals, not always to the cent.

A hotel in dinars or rials (KWD, BHD, OMR, JOD) bills in thousandths. A 17%
levy on a 0.700 soft drink is 0.119: posted as 0.12 the bill is a thousandth
over, and the room's levy, an extra's levy and the restaurant's service charge
all did that. Hotels in two-decimal currencies, and in whole-unit ones (which
calculate in cents, see `ledger.calc_digits`), get exactly the figures they
got before.

Each test runs for UGX (0 decimals), USD (2) and KWD (3); `calc` is the
decimals a calculation keeps: never fewer than 2, the currency's own above.
"""

from __future__ import annotations

import frappe

from kamra import api, pos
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

PROP = "UT Levy Digits"
LEVY = 17  # per cent


class LevyDigitsBase:
	"""The scenarios; the subclasses below pick the currency."""

	currency: str
	calc: int  # decimals a calculation keeps

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		self.hotel()

	def tearDown(self):
		super().tearDown()
		clear_cache(PROP)

	def hotel(self, **settings):
		"""A hotel with a 17% levy on room and extras, rates before the levy;
		`settings` change the property."""
		make_property(PROP, currency=self.currency, business_date=TODAY, **{
			"room_levy_percent": LEVY, "room_levy_basis": "Percent of room rate",
			"room_levy_amount": 0, "room_levy_label": "Service charge",
			"room_levy_taxable": 1, "rates_include_levy": 0, "levy_room_only": 0,
			**settings})
		frappe.db.delete("Property Setting", {"property": PROP})
		clear_cache(PROP)
		self.rt = make_room_type(PROP, "STD", base_price=7.3)
		self.room = make_room(PROP, self.rt, "101")

	# helpers -------------------------------------------------------------

	def levy_of(self, amount) -> float:
		"""What the levy on `amount` is, in the decimals a calculation keeps."""
		return round(float(amount) * LEVY / 100, self.calc)

	def stay(self):
		"""In house since yesterday; that night is on the bill."""
		res = make_reservation(PROP, self.rt, d(-1), d(1), status="Checked In",
		                       room=self.room, auto_price=1)
		folio_mod.post_room_night(res, d(-1))
		return res.name

	def lines(self, reservation, charge_type, text=""):
		return frappe.get_all(
			"Folio Charge", filters={"reservation": reservation, "charge_type": charge_type,
			                         "description": ["like", f"%{text}%"]},
			fields=["name", "amount", "gst_rate"], order_by="idx asc")

	def levies(self, reservation, text=""):
		return [float(r.amount) for r in self.lines(reservation, "Room Levy", text)]

	# the room's levy -------------------------------------------------------

	def test_a_room_nights_levy_keeps_the_currencys_decimals(self):
		res = self.stay()
		self.assertEqual([float(r.amount) for r in self.lines(res, "Room")], [7.3])
		self.assertEqual(self.levies(res), [self.levy_of(7.3)])
		if self.calc == 3:
			self.assertEqual(self.levies(res), [1.241])  # 17% of 7.300, not 1.24

	def test_a_fixed_levy_keeps_the_currencys_decimals(self):
		self.hotel(room_levy_basis="Per night", room_levy_amount=1.125)
		res = self.stay()
		self.assertEqual(self.levies(res), [round(1.125, self.calc)])

	def test_a_levy_inside_the_price_still_adds_back_to_it(self):
		# where the levy sits inside the shown price it keeps 6 decimals, in every currency
		self.hotel(rates_include_levy=1)
		res = self.stay()
		room, levy = float(self.lines(res, "Room")[0].amount), self.levies(res)[0]
		self.assertAlmostEqual(room + levy, 7.3, places=5)

	# an extra's levy -------------------------------------------------------

	def extra(self, amount=0.7):
		res = self.stay()
		folio = guest_folio(res)
		api.add_folio_charge(folio, "Misc", "UT soft drink", amount, gst_rate=0, levy=1)
		return res, folio

	def test_an_extras_levy_keeps_the_currencys_decimals(self):
		res, _folio = self.extra()
		self.assertEqual(self.levies(res, "UT soft drink"), [self.levy_of(0.7)])
		if self.calc == 3:
			self.assertEqual(self.levies(res, "UT soft drink"), [0.119])  # not 0.12

	def test_correcting_an_extra_posts_its_levy_again_in_the_same_decimals(self):
		res, folio = self.extra()
		row = self.lines(res, "Misc")[0].name
		api.correct_folio_charge(folio, row, "Wrong amount", amount=1.3)
		# the old levy is voided (a minus line follows it) and the new one stands, on 1.300
		again = self.levies(res, "UT soft drink")[-1]
		self.assertEqual(again, self.levy_of(1.3))
		if self.calc == 3:
			self.assertEqual(again, 0.221)  # not 0.22

	# the restaurant's service charge ---------------------------------------

	def outlet(self):
		outlet = frappe.get_doc({
			"doctype": "POS Outlet", "property": PROP, "outlet_name": "UT Levy Cafe",
			"outlet_type": "Restaurant", "gst_rate": 5, "levy_label": "Service charge",
			"levy_percent": LEVY, "levy_taxable": 1}).insert(ignore_permissions=True).name
		item = frappe.get_doc({
			"doctype": "Menu Item", "property": PROP, "outlet": outlet,
			"item_name": "UT Soft drink", "category": "Drinks", "price": 0.7,
			"is_veg": 1, "available": 1, "prep_station": "Bar",
		}).insert(ignore_permissions=True).name
		return outlet, item

	def test_a_restaurant_bills_levy_keeps_the_currencys_decimals(self):
		outlet, item = self.outlet()
		order = pos.create_order(outlet, [{"menu_item": item, "qty": 1}], table_no="T1",
		                         order_type="Dine In")["order"]
		doc = frappe.get_doc("POS Order", order)
		self.assertEqual(doc.levy_amount, self.levy_of(0.7))
		self.assertAlmostEqual(doc.order_total, 0.7 + self.levy_of(0.7), places=6)
		self.assertEqual(pos.bill_data(order)["levy"]["amount"], self.levy_of(0.7))
		if self.calc == 3:
			self.assertEqual(doc.levy_amount, 0.119)  # not 0.12


class TestUGX(LevyDigitsBase, AuditTestCase):
	properties = (PROP,)
	currency, calc = "UGX", 2


class TestUSD(LevyDigitsBase, AuditTestCase):
	properties = (PROP,)
	currency, calc = "USD", 2


class TestKWD(LevyDigitsBase, AuditTestCase):
	properties = (PROP,)
	currency, calc = "KWD", 3
