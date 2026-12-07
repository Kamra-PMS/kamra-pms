"""Typing a night's price in the Rate calendar.

A revenue manager clicks a night in the Rate calendar and types the price the
room should sell for that night. Kamra keeps it as a one-night Season named
"Calendar · <room code> · <date>" and prices every later quote from it.

These tests pin, with hand-worked figures:

* the price is read exactly as the room's own price: with the tax and the
  service charge (levy) inside it or before it, by the property's settings,
  in 0-, 2- and 3-decimal currencies;
* a night priced here is final: a busy house (hurdle rate) and a long-stay
  discount leave it alone, while a Holiday Package still prices its own stays,
  and a rate plan, a voucher or a price typed on a booking still apply;
* the editor needs the Rate Plan "set_rates" right, in the property the user
  may work in, and refuses anything that is not a price.

The money is a rupiah room card (Rp 330.000 / 389.000 / 899.000, tax and
service charge inside the price), plus a euro hotel and a Bahraini dinar hotel
for 2 and 3 decimals.
"""

from __future__ import annotations

import frappe

from kamra import folio as folio_mod
from kamra import pricing, rates
from kamra.tests.audit_fixtures import (
	TODAY,
	AuditTestCase,
	d,
	ensure_user,
	guest_folio,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

IDR = "UT Calendar Rupiah"  # 0 decimals
EUR = "UT Calendar Euro"  # 2 decimals
BHD = "UT Calendar Dinar"  # 3 decimals

# a rupiah room card: what the guest is shown, tax and levy inside
RUPIAH_CARD = {"SUP": 330_000, "DLX": 389_000, "STE": 899_000}

DESK = "ut.calendar.desk@test.local"
MANAGER = "ut.calendar.revenue@test.local"
OTHER_HOTEL_MANAGER = "ut.calendar.elsewhere@test.local"


class CalendarPriceTestCase(AuditTestCase):
	properties = (IDR, EUR, BHD)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(IDR, country="Indonesia", currency="IDR", business_date=TODAY)
		make_property(EUR, currency="EUR", business_date=TODAY)
		make_property(BHD, currency="BHD", business_date=TODAY)
		self.rt = {code: make_room_type(IDR, code, base_price=price)
		           for code, price in RUPIAH_CARD.items()}
		self.eur = make_room_type(EUR, "STD", base_price=89, tax_percent=10)
		self.bhd = make_room_type(BHD, "STD", base_price=38.5, tax_percent=10)
		self.dlx = self.rt["DLX"]
		self.addCleanup(self.forget_users)

	def forget_users(self):
		for user in (DESK, MANAGER, OTHER_HOTEL_MANAGER):
			frappe.clear_cache(user=user)

	# -- helpers ------------------------------------------------------------

	def settings(self, prop=IDR, *, tax=0, levy_in=0, levy=0):
		"""The property's price settings: is the tax / the levy inside the
		price the desk types, and the levy rate."""
		frappe.db.set_value("Property", prop, {
			"rates_include_tax": tax, "rates_include_levy": levy_in,
			"room_levy_percent": levy, "room_levy_taxable": 1})
		frappe.clear_document_cache("Property", prop)

	def quote(self, rt, first=1, nights=1, prop=IDR, **kw):
		return pricing.quote(prop, rt, d(first), d(first + nights), 2, 0, **kw)

	def season_of(self, rt, day, prop=IDR):
		return frappe.db.get_value("Season", {
			"property": prop, "room_type": rt,
			"season_name": f"Calendar · {frappe.db.get_value('Room Type', rt, 'room_type_code')} · {day}"})

	def night(self, rt, day, prop=IDR):
		"""The calendar's own cell for one night."""
		cal = rates.rate_calendar(prop, day, days=1)
		row = [r for r in cal["room_types"] if r["room_type"] == rt][0]
		return row["nights"][0]

	def as_user(self, user):
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- the role under test

	def stay_bill(self, prop, rt, first, nights):
		res = make_reservation(prop, rt, d(first), d(first + nights))
		folio_mod.open_folio(res)
		for i in range(nights):
			folio_mod.post_room_night(res, d(first + i))
		return res, float(frappe.db.get_value("Folio", guest_folio(res.name), "grand_total"))

	# -- typing and clearing a price ----------------------------------------

	def test_a_typed_price_is_a_one_night_season_named_after_the_room_and_night(self):
		out = rates.set_night_price(IDR, self.dlx, d(3), 425000)
		season = frappe.get_doc("Season", out["season"])
		self.assertEqual(season.season_name, "Calendar · DLX · 2031-03-15")
		self.assertEqual(season.season_name, f"{pricing.CALENDAR_SEASON_PREFIX}DLX · {d(3)}")
		self.assertEqual((season.property, season.room_type), (IDR, self.dlx))
		self.assertEqual((str(season.start_date), str(season.end_date)), (d(3), d(3)))
		self.assertEqual((season.adjustment_type, float(season.adjustment_value)), ("Absolute", 425000))
		self.assertEqual(season.priority, 1000)
		self.assertFalse(season.disabled)
		self.assertEqual((out["rate"], out["applies"]), (425000.0, True))

	def test_the_calendar_shows_the_typed_price_and_marks_only_that_night(self):
		rates.set_night_price(IDR, self.dlx, d(3), 425000)
		cal = rates.rate_calendar(IDR, d(2), days=3)
		row = [r for r in cal["room_types"] if r["room_type"] == self.dlx][0]
		self.assertEqual([n["rate"] for n in row["nights"]], [389000.0, 425000.0, 389000.0])
		self.assertEqual([n["calendar_price"] for n in row["nights"]], [False, True, False])
		# the other room types are not touched
		sup = [r for r in cal["room_types"] if r["room_type"] == self.rt["SUP"]][0]
		self.assertEqual([n["rate"] for n in sup["nights"]], [330000.0] * 3)
		self.assertEqual([n["calendar_price"] for n in sup["nights"]], [False] * 3)

	def test_typing_again_changes_the_same_season(self):
		first = rates.set_night_price(IDR, self.dlx, d(3), 425000)["season"]
		again = rates.set_night_price(IDR, self.dlx, d(3), 449000)["season"]
		self.assertEqual(first, again)
		self.assertEqual(frappe.db.count("Season", {"property": IDR, "room_type": self.dlx}), 1)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 449000.0)

	def test_clearing_a_night_goes_back_to_the_rate_card(self):
		rates.set_night_price(IDR, self.dlx, d(3), 425000)
		self.assertEqual(rates.clear_night_price(IDR, self.dlx, d(3)), {"cleared": True})
		self.assertIsNone(self.season_of(self.dlx, d(3)))
		cell = self.night(self.dlx, d(3))
		self.assertEqual((cell["rate"], cell["calendar_price"]), (389000.0, False))

	def test_clearing_a_night_with_no_price_changes_nothing(self):
		self.assertEqual(rates.clear_night_price(IDR, self.dlx, d(3)), {"cleared": False})

	def test_a_price_typed_for_one_room_type_does_not_move_the_others(self):
		rates.set_night_price(IDR, self.dlx, d(3), 425000)
		rates.set_night_price(IDR, self.rt["SUP"], d(3), 365000)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 425000.0)
		self.assertEqual(self.night(self.rt["SUP"], d(3))["rate"], 365000.0)
		self.assertEqual(self.night(self.rt["STE"], d(3))["rate"], 899000.0)
		rates.clear_night_price(IDR, self.rt["SUP"], d(3))
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 425000.0)
		self.assertEqual(self.night(self.rt["SUP"], d(3))["rate"], 330000.0)

	def test_a_season_the_hotel_made_itself_is_left_alone(self):
		own = frappe.get_doc({
			"doctype": "Season", "property": IDR, "season_name": "Lebaran", "room_type": self.dlx,
			"start_date": d(1), "end_date": d(5), "adjustment_type": "Percent",
			"adjustment_value": 20, "priority": 100}).insert(ignore_permissions=True)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 466800.0)  # 389.000 + 20%
		rates.set_night_price(IDR, self.dlx, d(3), 425000)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 425000.0)
		self.assertEqual(self.night(self.dlx, d(2))["rate"], 466800.0)
		rates.clear_night_price(IDR, self.dlx, d(3))
		self.assertTrue(frappe.db.exists("Season", own.name))
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 466800.0)

	def test_a_calendar_price_beats_a_house_wide_season(self):
		frappe.get_doc({
			"doctype": "Season", "property": IDR, "season_name": "Festival week", "room_type": "",
			"start_date": d(1), "end_date": d(5), "adjustment_type": "Percent",
			"adjustment_value": 50, "priority": 5000}).insert(ignore_permissions=True)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 583500.0)
		rates.set_night_price(IDR, self.dlx, d(3), 425000)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 425000.0)

	def test_a_season_that_outranks_the_calendar_price_is_said_so(self):
		frappe.get_doc({
			"doctype": "Season", "property": IDR, "season_name": "Closed for event", "room_type": self.dlx,
			"start_date": d(1), "end_date": d(5), "adjustment_type": "Absolute",
			"adjustment_value": 700000, "priority": 5000}).insert(ignore_permissions=True)
		out = rates.set_night_price(IDR, self.dlx, d(3), 425000)
		self.assertFalse(out["applies"])
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 700000.0)

	def test_a_paused_calendar_price_is_switched_on_again_when_a_price_is_typed(self):
		name = rates.set_night_price(IDR, self.dlx, d(3), 425000)["season"]
		frappe.db.set_value("Season", name, "disabled", 1)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 389000.0)
		self.assertEqual(rates.set_night_price(IDR, self.dlx, d(3), 425000)["season"], name)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 425000.0)

	def test_the_change_is_in_the_action_log(self):
		rates.set_night_price(IDR, self.dlx, d(3), 425000)
		self.assertTrue(frappe.db.exists("Agent Action Log", {
			"action_type": "set_night_price", "property": IDR,
			"rationale": ("like", "%Calendar · DLX · 2031-03-15%")}))
		rates.clear_night_price(IDR, self.dlx, d(3))
		self.assertTrue(frappe.db.exists("Agent Action Log", {
			"action_type": "clear_night_price", "property": IDR,
			"rationale": ("like", "%Calendar · DLX · 2031-03-15%")}))

	def test_a_price_is_refused_unless_it_is_a_price(self):
		for bad, why in (
			(0, "above zero"), (-5, "above zero"), ("free", "must be a number"), ("nan", "above zero"),
			("", "must be a number"), (None, "must be a number"), (True, "must be a number"),
			(425000.456, "at most 2 decimals"), (10 ** 9, "highest price"),
		):
			with self.subTest(price=bad), self.assertRaisesRegex(frappe.ValidationError, why):
				rates.set_night_price(IDR, self.dlx, d(3), bad)
		self.assertIsNone(self.season_of(self.dlx, d(3)))

	def test_a_date_that_is_not_a_date_is_refused(self):
		for bad in ("soon", "2031-13-45", ""):
			with self.subTest(date=bad), self.assertRaises(frappe.ValidationError):
				rates.set_night_price(IDR, self.dlx, bad, 425000)
		self.assertEqual(frappe.db.count("Season", {"property": IDR}), 0)

	def test_a_room_type_of_another_hotel_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			rates.set_night_price(IDR, self.eur, d(3), 425000)
		with self.assertRaises(frappe.ValidationError):
			rates.set_night_price(EUR, self.dlx, d(3), 95)
		self.assertEqual(frappe.db.count("Season", {"property": ("in", [IDR, EUR])}), 0)

	# -- who may type a price ----------------------------------------------

	def test_the_front_desk_can_look_but_not_type(self):
		ensure_user(DESK, ["Front Desk"])
		rates.set_night_price(IDR, self.dlx, d(3), 425000)
		self.as_user(DESK)
		cal = rates.rate_calendar(IDR, d(3), days=1)
		self.assertFalse(cal["can_edit"])
		with self.assertRaises(frappe.PermissionError):
			rates.set_night_price(IDR, self.dlx, d(4), 425000)
		with self.assertRaises(frappe.PermissionError):
			rates.clear_night_price(IDR, self.dlx, d(3))
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- check what the desk left
		self.assertIsNone(self.season_of(self.dlx, d(4)))
		self.assertTrue(self.season_of(self.dlx, d(3)))

	def test_a_revenue_manager_can_type_and_clear(self):
		ensure_user(MANAGER, ["Revenue Manager"])
		self.as_user(MANAGER)
		self.assertTrue(rates.rate_calendar(IDR, d(3), days=1)["can_edit"])
		rates.set_night_price(IDR, self.dlx, d(3), 425000)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 425000.0)
		rates.clear_night_price(IDR, self.dlx, d(3))
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 389000.0)

	def test_a_manager_of_another_hotel_cannot_type_here(self):
		ensure_user(OTHER_HOTEL_MANAGER, ["Revenue Manager"])
		frappe.get_doc({"doctype": "User Permission", "user": OTHER_HOTEL_MANAGER,
		                "allow": "Property", "for_value": EUR}).insert(ignore_permissions=True)
		frappe.clear_cache(user=OTHER_HOTEL_MANAGER)
		self.as_user(OTHER_HOTEL_MANAGER)
		with self.assertRaises(frappe.PermissionError):
			rates.set_night_price(IDR, self.dlx, d(3), 425000)
		rates.set_night_price(EUR, self.eur, d(3), 95)  # their own hotel is fine
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- check what was left
		self.assertIsNone(self.season_of(self.dlx, d(3)))

	# -- the price is read as the room's own price -----------------------------

	SCENARIOS = (
		# property, room type attr, typed price, the price the room is listed at
		("rupiah", IDR, "dlx", 425000, 389000),
		("euro", EUR, "eur", 94.5, 89),
		("dinar", BHD, "bhd", 42.5, 38.5),
	)
	SETTINGS = (
		dict(tax=0, levy_in=0), dict(tax=1, levy_in=0),
		dict(tax=0, levy_in=1), dict(tax=1, levy_in=1),
	)

	def test_a_typed_price_quotes_like_a_room_listed_at_that_price(self):
		"""The strongest check there is: a night typed at X must quote to the
		same rate, levy, tax and total as a room whose own price is X, in every
		currency and for every way the property shows its prices."""
		for label, prop, attr, typed, listed in self.SCENARIOS:
			rt = self.dlx if attr == "dlx" else getattr(self, attr)
			own = make_room_type(prop, "OWN", base_price=typed,
			                     **({"tax_percent": 10} if prop != IDR else {}))
			rates.set_night_price(prop, rt, d(3), typed)
			for cfg in self.SETTINGS:
				with self.subTest(hotel=label, **cfg):
					self.settings(prop, levy=10, **cfg)
					got = self.quote(rt, 3, prop=prop)
					want = self.quote(own, 3, prop=prop)
					for key in ("amount_after_tax", "room_levy", "room_total"):
						self.assertEqual(got[key], want[key], key)
					self.assertEqual(got["totals"], want["totals"])
					for key in ("rate", "gst_rate"):
						self.assertEqual(got["nightly"][0][key], want["nightly"][0][key], key)
					# and the card price of the same room type is not what was charged
					self.assertNotEqual(got["amount_after_tax"],
					                    self.quote(rt, 1, prop=prop)["amount_after_tax"])

	def test_rupiah_with_tax_and_service_charge_inside_bills_exactly_what_was_typed(self):
		"""Rp 425.000 typed on a Saturday, tax and service charge inside: the
		room is 425.000 / 1.21, and the bill comes to 425.000, not a rupiah
		more or less."""
		self.settings(IDR, tax=1, levy_in=1, levy=10)
		rates.set_night_price(IDR, self.dlx, d(3), 425000)
		q = self.quote(self.dlx, 3)
		self.assertEqual(round(q["nightly"][0]["rate"], 6), 351239.669421)
		self.assertEqual(round(q["room_levy"], 6), 35123.966942)
		self.assertAlmostEqual(q["amount_after_tax"], 425000, places=5)
		_res, bill = self.stay_bill(IDR, self.dlx, 3, 1)
		self.assertAlmostEqual(bill, 425000, places=5)

	def test_rupiah_with_tax_and_service_charge_added_on_top(self):
		self.settings(IDR, tax=0, levy_in=0, levy=10)
		rates.set_night_price(IDR, self.dlx, d(3), 425000)
		q = self.quote(self.dlx, 3)
		self.assertEqual(q["nightly"][0]["rate"], 425000)
		self.assertEqual(q["room_levy"], 42500)
		self.assertAlmostEqual(q["amount_after_tax"], 425000 + 42500 + 46750, places=5)

	def test_euro_price_with_vat_inside_and_on_top(self):
		rates.set_night_price(EUR, self.eur, d(3), 94.5)
		self.settings(EUR, tax=0)
		q = self.quote(self.eur, 3, prop=EUR)
		self.assertEqual((q["nightly"][0]["rate"], round(q["amount_after_tax"], 4)), (94.5, 103.95))
		self.settings(EUR, tax=1)
		q = self.quote(self.eur, 3, prop=EUR)
		self.assertEqual(round(q["nightly"][0]["rate"], 6), 85.909091)
		self.assertAlmostEqual(q["amount_after_tax"], 94.5, places=5)
		_res, bill = self.stay_bill(EUR, self.eur, 3, 1)
		self.assertAlmostEqual(bill, 94.5, places=5)

	def test_dinar_price_to_three_decimals(self):
		rates.set_night_price(BHD, self.bhd, d(3), 42.5)
		self.settings(BHD, tax=1)
		q = self.quote(self.bhd, 3, prop=BHD)
		self.assertEqual(round(q["nightly"][0]["rate"], 6), 38.636364)
		self.assertAlmostEqual(q["amount_after_tax"], 42.5, places=5)
		_res, bill = self.stay_bill(BHD, self.bhd, 3, 1)
		self.assertAlmostEqual(bill, 42.5, places=5)
		self.settings(BHD, tax=0)
		q = self.quote(self.bhd, 3, prop=BHD)
		self.assertAlmostEqual(q["amount_after_tax"], 46.75, places=5)  # 42.500 + 10%

	# -- a stay that mixes calendar nights and normal nights ----------------------

	def test_a_stay_mixing_calendar_nights_and_card_nights(self):
		"""Friday and Saturday typed, Sunday at the card: 425.000 + 449.000 +
		389.000, and the saved booking and its bill carry the same figures."""
		self.settings(IDR, tax=1, levy_in=1, levy=10)
		rates.set_night_price(IDR, self.dlx, d(2), 425000)
		rates.set_night_price(IDR, self.dlx, d(3), 449000)
		q = self.quote(self.dlx, 2, nights=3)
		self.assertEqual([round(n["rate"] * 1.21, 4) for n in q["nightly"]], [425000, 449000, 389000])
		self.assertAlmostEqual(q["amount_after_tax"], 1263000, places=4)
		res, bill = self.stay_bill(IDR, self.dlx, 2, 3)
		self.assertEqual([round(float(r.rate) * 1.21, 4) for r in res.night_rates], [425000, 449000, 389000])
		self.assertAlmostEqual(bill, 1263000, places=4)

	def test_a_booking_keeps_its_price_when_the_calendar_changes_later(self):
		self.settings(IDR, tax=1, levy_in=1, levy=10)
		rates.set_night_price(IDR, self.dlx, d(3), 425000)
		res = make_reservation(IDR, self.dlx, d(3), d(4))
		rates.set_night_price(IDR, self.dlx, d(3), 599000)
		rates.clear_night_price(IDR, self.dlx, d(3))
		res.reload()
		self.assertAlmostEqual(float(res.night_rates[0].rate) * 1.21, 425000, places=3)

	# -- a calendar night is final -------------------------------------------------

	def busy_house(self):
		"""Two rooms, one of them sold on both of the next nights: 50% full. A
		tier from 40% adds 20% and never lets a room go below Rp 400.000."""
		self.settings(IDR)
		make_room(IDR, self.rt["SUP"], "101")
		make_room(IDR, self.dlx, "201")
		make_reservation(IDR, self.rt["SUP"], d(1), d(3))
		frappe.get_doc({
			"doctype": "Hurdle Rate", "property": IDR, "room_type": self.dlx,
			"occupancy_from": 40, "premium_pct": 20, "min_rate": 400000}).insert(ignore_permissions=True)

	def test_a_busy_house_does_not_move_a_calendar_night(self):
		self.busy_house()
		rates.set_night_price(IDR, self.dlx, d(1), 365000)
		q = self.quote(self.dlx, 1, nights=2)
		typed, normal = q["nightly"]
		# 365.000 is below the tier's 400.000 minimum and has no premium on it
		self.assertEqual((typed["rate"], typed["demand_premium_pct"]), (365000, 0))
		# the next night, priced by the card, still pays the busy-house premium
		self.assertEqual((normal["rate"], normal["demand_premium_pct"]), (466800, 20))
		self.assertEqual(q["room_total"], 365000 + 466800)

	def test_the_calendar_explains_what_the_quote_charges(self):
		self.busy_house()
		rates.set_night_price(IDR, self.dlx, d(1), 365000)
		typed, normal = self.night(self.dlx, d(1)), self.night(self.dlx, d(2))
		self.assertEqual((typed["rate"], typed["demand"], typed["calendar_price"]), (365000.0, None, True))
		self.assertEqual((normal["rate"], normal["demand"]["premium_pct"], normal["calendar_price"]),
		                 (466800.0, 20, False))
		q = self.quote(self.dlx, 1, nights=2)
		self.assertEqual([n["rate"] for n in q["nightly"]], [typed["rate"], normal["rate"]])

	def test_the_booking_dialog_explains_it_the_same_way(self):
		self.busy_house()
		rates.set_night_price(IDR, self.dlx, d(1), 365000)
		out = rates.rate_options(IDR, self.dlx, d(1), d(3))
		self.assertEqual([n["rate"] for n in out["nights"]], [365000.0, 466800.0])
		self.assertEqual([n["calendar_price"] for n in out["nights"]], [True, False])

	def test_a_long_stay_discount_leaves_a_calendar_night_alone(self):
		self.settings(IDR)
		frappe.get_doc({"doctype": "Long Stay Discount", "property": IDR,
		                "min_nights": 3, "discount_percent": 10}).insert(ignore_permissions=True)
		rates.set_night_price(IDR, self.dlx, d(2), 425000)
		q = self.quote(self.dlx, 1, nights=3)
		# 389.000 less 10% on the two card nights; the typed night is as typed
		self.assertEqual([n["rate"] for n in q["nightly"]], [350100, 425000, 350100])
		self.assertEqual(q["room_total"], 1125200)
		self.assertEqual(q["long_stay"]["amount"], 77800)

	def test_a_long_stay_of_calendar_nights_only_shows_no_discount(self):
		self.settings(IDR)
		frappe.get_doc({"doctype": "Long Stay Discount", "property": IDR,
		                "min_nights": 2, "discount_percent": 10}).insert(ignore_permissions=True)
		rates.set_night_price(IDR, self.dlx, d(1), 425000)
		rates.set_night_price(IDR, self.dlx, d(2), 449000)
		q = self.quote(self.dlx, 1, nights=2)
		self.assertEqual(q["room_total"], 874000)
		self.assertIsNone(q["long_stay"])

	def test_a_holiday_package_still_prices_its_own_stay(self):
		self.settings(IDR)
		frappe.get_doc({
			"doctype": "Holiday Package", "property": IDR, "package_name": "UT Lebaran 3 nights",
			"room_type": self.dlx, "start_date": d(1), "end_date": d(3), "minimum_nights": 3,
			"price_2_pax": 1050000}).insert(ignore_permissions=True)
		before = self.quote(self.dlx, 1, nights=3)
		rates.set_night_price(IDR, self.dlx, d(2), 425000)
		after = self.quote(self.dlx, 1, nights=3)
		self.assertEqual(before["room_total"], 1050000)
		self.assertEqual(after["room_total"], 1050000)
		self.assertEqual(after["package"]["package_name"], "UT Lebaran 3 nights")
		self.assertEqual([n["rate"] for n in after["nightly"]], [n["rate"] for n in before["nightly"]])

	def test_a_rate_plan_still_applies_on_top_of_a_calendar_night(self):
		self.settings(IDR)
		plan = frappe.get_doc({"doctype": "Rate Plan", "property": IDR, "rate_plan_name": "UT Corporate",
		                       "code": "UTCORP", "modifier_type": "Percent",
		                       "modifier_value": -10}).insert(ignore_permissions=True).name
		rates.set_night_price(IDR, self.dlx, d(3), 425000)
		q = self.quote(self.dlx, 3, nights=2, rate_plan=plan)  # 425.000 + 389.000, less 10%
		self.assertAlmostEqual(q["room_total"], 732600, places=4)

	def test_a_voucher_still_applies_on_top_of_a_calendar_night(self):
		self.settings(IDR)
		frappe.get_doc({"doctype": "Discount Voucher", "property": IDR, "voucher_code": "UTCAL10",
		                "discount_type": "Percent", "value": 10}).insert(ignore_permissions=True)
		rates.set_night_price(IDR, self.dlx, d(3), 425000)
		q = self.quote(self.dlx, 3, voucher_code="UTCAL10")
		self.assertEqual((q["room_total"], q["discount"]), (425000, 42500))

	def test_a_price_typed_on_the_booking_beats_the_calendar_price(self):
		self.settings(IDR)
		rates.set_night_price(IDR, self.dlx, d(3), 425000)
		q = self.quote(self.dlx, 3, night_prices=[{"date": d(3), "price": 500000}])
		self.assertEqual(q["nightly"][0]["rate"], 500000)
		self.assertTrue(q["nightly"][0]["hand_set"])

	def test_the_calendar_price_is_one_name_in_one_place(self):
		"""Hotels name their own seasons; only this prefix makes a night final."""
		self.busy_house()
		frappe.get_doc({
			"doctype": "Season", "property": IDR, "season_name": "Weekend", "room_type": self.dlx,
			"start_date": d(1), "end_date": d(1), "adjustment_type": "Absolute",
			"adjustment_value": 365000, "priority": 1000}).insert(ignore_permissions=True)
		# a season with the same price but its own name is not final: the tier still moves it
		self.assertEqual(self.quote(self.dlx, 1)["nightly"][0]["rate"], 438000)
		self.assertFalse(pricing.is_calendar_night(IDR, d(1), self.dlx))
		frappe.db.delete("Season", {"property": IDR})
		rates.set_night_price(IDR, self.dlx, d(1), 365000)
		self.assertTrue(pricing.is_calendar_night(IDR, d(1), self.dlx))
