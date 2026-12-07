"""Typing a night's price in the Rate calendar.

A revenue manager clicks a night in the Rate calendar and types the price the
room should sell for that night. Kamra keeps it as a one-night Season named
"Calendar · <room code> · <date>" and prices every later quote from it.

These tests pin, with hand-worked figures:

* the price is read exactly as the room's own price: with the tax and the
  service charge (levy) inside it or before it, by the property's settings,
  in 0-, 2- and 3-decimal currencies;
* a price typed here is final: a busy house (hurdle rate) and a long-stay
  discount leave it alone, while a Holiday Package still prices its own stays,
  and a rate plan, a voucher or a price typed on a booking still apply;
* a percentage set here is an ordinary Percent season: taken from the base
  price, with busy-house and long-stay rules still applying;
* the editor needs the Rate Plan "set_rates" right, in the property the user
  may work in, and refuses anything that is not a price.

The money is a rupiah room card (Rp 330.000 / 389.000 / 899.000, tax and
service charge inside the price), plus a euro hotel and a Bahraini dinar hotel
for 2 and 3 decimals.
"""

from __future__ import annotations

import threading
import time

import frappe
from frappe.tests import IntegrationTestCase

from kamra import api, pricing, rates
from kamra import folio as folio_mod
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


def price_night(prop, rt, day, price):
	"""Type one night's price, as the calendar does with one night picked."""
	out = rates.set_night_prices(prop, [{"room_type": rt, "date": day}], price=price)["nights"][0]
	return {**out, "season": rates._calendar_seasons(prop, out["room_type"], out["date"])[0].name}


def clear_night(prop, rt, day):
	return rates.clear_night_prices(prop, [{"room_type": rt, "date": day}])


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
		out = price_night(IDR, self.dlx, d(3), 425000)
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
		price_night(IDR, self.dlx, d(3), 425000)
		cal = rates.rate_calendar(IDR, d(2), days=3)
		row = [r for r in cal["room_types"] if r["room_type"] == self.dlx][0]
		self.assertEqual([n["rate"] for n in row["nights"]], [389000.0, 425000.0, 389000.0])
		self.assertEqual([n["calendar_price"] for n in row["nights"]], [False, True, False])
		# the other room types are not touched
		sup = [r for r in cal["room_types"] if r["room_type"] == self.rt["SUP"]][0]
		self.assertEqual([n["rate"] for n in sup["nights"]], [330000.0] * 3)
		self.assertEqual([n["calendar_price"] for n in sup["nights"]], [False] * 3)

	def test_typing_again_changes_the_same_season(self):
		first = price_night(IDR, self.dlx, d(3), 425000)["season"]
		again = price_night(IDR, self.dlx, d(3), 449000)["season"]
		self.assertEqual(first, again)
		self.assertEqual(frappe.db.count("Season", {"property": IDR, "room_type": self.dlx}), 1)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 449000.0)

	# -- several nights at once ---------------------------------------------

	def picked(self, rt, *days):
		return [{"room_type": rt, "date": d(day)} for day in days]

	def rate_of(self, rt, day, prop=IDR):
		return self.night(rt, d(day), prop)["rate"]

	def seasons(self, prop=IDR):
		return frappe.db.count("Season", {"property": prop})

	def test_one_price_goes_on_every_picked_night(self):
		out = rates.set_night_prices(
			IDR, self.picked(self.dlx, 1, 2, 3) + self.picked(self.rt["SUP"], 1), price=425_000)
		self.assertEqual([n["rate"] for n in out["nights"]], [425_000.0] * 4)
		self.assertEqual([n["applies"] for n in out["nights"]], [True] * 4)
		self.assertEqual([self.rate_of(self.dlx, day) for day in (1, 2, 3, 4)],
		                 [425_000.0, 425_000.0, 425_000.0, 389_000.0])
		self.assertEqual((self.rate_of(self.rt["SUP"], 1), self.rate_of(self.rt["SUP"], 2)),
		                 (425_000.0, 330_000.0))
		self.assertEqual(self.seasons(), 4)

	def hotel_season(self, rt, first, last, value, kind="Percent", prop=IDR):
		return frappe.get_doc({
			"doctype": "Season", "property": prop, "room_type": rt, "season_name": "High season",
			"start_date": d(first), "end_date": d(last), "adjustment_type": kind,
			"adjustment_value": value,
		}).insert(ignore_permissions=True).name

	def test_a_percentage_is_kept_as_a_percent_season(self):
		out = rates.set_night_prices(
			IDR, self.picked(self.dlx, 1, 2) + self.picked(self.rt["SUP"], 1), percent=10)
		self.assertEqual([n["rate"] for n in out["nights"]], [427_900.0, 427_900.0, 363_000.0])
		self.assertEqual([n["applies"] for n in out["nights"]], [True] * 3)
		season = frappe.get_doc("Season", self.season_of(self.dlx, d(1)))
		self.assertEqual((season.adjustment_type, float(season.adjustment_value)), ("Percent", 10))
		self.assertEqual((str(season.start_date), str(season.end_date), season.priority),
		                 (d(1), d(1), 1000))
		cell = self.night(self.dlx, d(1))
		self.assertEqual((cell["rate"], cell["calendar_price"]), (427_900.0, True))
		self.assertEqual((cell["season"]["type"], cell["season"]["change"]), ("Percent", "+10%"))
		self.assertTrue(frappe.db.exists("Agent Action Log", {
			"action_type": "set_night_price", "property": IDR,
			"rationale": f"Set Calendar · DLX · {d(1)} to +10%"}))

	def test_a_percentage_is_taken_from_the_bar_like_any_season(self):
		"""Seasons do not stack: the calendar's percentage takes the place of the
		hotel's season (or of a typed price) on that night, and the same
		percentage saved twice is still that percentage."""
		self.hotel_season(self.dlx, 1, 1, 20)
		price_night(IDR, self.dlx, d(2), 425_000)
		self.assertEqual([self.rate_of(self.dlx, day) for day in (1, 2)], [466_800.0, 425_000.0])
		for _again in range(2):
			rates.set_night_prices(IDR, self.picked(self.dlx, 1, 2), percent=10)
			self.assertEqual([self.rate_of(self.dlx, day) for day in (1, 2)], [427_900.0] * 2)
		rates.clear_night_prices(IDR, self.picked(self.dlx, 1, 2))
		self.assertEqual([self.rate_of(self.dlx, day) for day in (1, 2)], [466_800.0, 389_000.0])

	def test_a_percentage_quotes_like_a_season_made_by_hand(self):
		"""Same percentage, same money as a Percent season from Revenue ->
		Seasons, in 0, 2 and 3 decimals, with an extra adult in the party and
		however the property shows its prices. Nothing is rounded on the way."""
		for label, prop, attr, _typed, listed in self.SCENARIOS:
			rt = self.dlx if attr == "dlx" else getattr(self, attr)
			extra = listed / 4
			frappe.db.set_value("Room Type", rt, "extra_adult_price", extra)
			frappe.clear_document_cache("Room Type", rt)
			own = make_room_type(prop, "OWN", base_price=listed, extra_adult_price=extra,
			                     **({"tax_percent": 10} if prop != IDR else {}))
			self.hotel_season(own, 3, 3, 7.333, prop=prop)
			rates.set_night_prices(prop, self.picked(rt, 3), percent="7.333")
			for cfg in self.SETTINGS:
				with self.subTest(hotel=label, **cfg):
					self.settings(prop, levy=10, **cfg)
					got = pricing.quote(prop, rt, d(3), d(4), 3, 0)
					want = pricing.quote(prop, own, d(3), d(4), 3, 0)
					for key in ("amount_after_tax", "room_levy", "room_total", "totals"):
						self.assertEqual(got[key], want[key], key)
					self.assertEqual(got["nightly"][0]["rate"], want["nightly"][0]["rate"])

	def test_a_busy_house_still_moves_a_percentage(self):
		self.busy_house()
		out = rates.set_night_prices(IDR, self.picked(self.dlx, 1), percent=-10)
		# 389.000 less 10% = 350.100, then the tier's 20% on top
		self.assertEqual(out["nights"][0]["rate"], 420_120.0)
		cell = self.night(self.dlx, d(1))
		self.assertEqual((cell["after_season"], cell["rate"], cell["demand"]["premium_pct"]),
		                 (350_100.0, 420_120.0, 20))
		q = self.quote(self.dlx, 1)
		self.assertEqual((q["nightly"][0]["rate"], q["nightly"][0]["demand_premium_pct"]), (420_120, 20))

	def test_the_calendar_says_what_a_busy_house_would_do_to_a_percentage(self):
		"""The screen shows what a percentage will sell for before it is saved,
		also on a night that holds a typed price (which no busy house moves)."""
		self.busy_house()
		price_night(IDR, self.dlx, d(1), 410_000)
		cell = self.night(self.dlx, d(1))
		self.assertIsNone(cell["demand"])
		self.assertEqual(cell["busy_house"], {"premium_pct": 20.0, "min_rate": 400_000.0})
		self.assertIsNone(self.night(self.rt["SUP"], d(1))["busy_house"])

	def test_a_long_stay_discount_still_applies_to_a_percentage(self):
		self.settings(IDR)
		frappe.get_doc({"doctype": "Long Stay Discount", "property": IDR,
		                "min_nights": 3, "discount_percent": 10}).insert(ignore_permissions=True)
		rates.set_night_prices(IDR, self.picked(self.dlx, 2), percent=10)
		q = self.quote(self.dlx, 1, nights=3)
		self.assertEqual([n["rate"] for n in q["nightly"]], [350_100, 385_110, 350_100])

	def test_one_bad_night_saves_none_of_them(self):
		for nights, kwargs in (
			(self.picked(self.dlx, 1) + self.picked(self.eur, 2), {"price": 425_000}),
			(self.picked(self.dlx, 1) + [{"room_type": self.dlx, "date": "soon"}], {"percent": 10}),
			(self.picked(self.dlx, 1, 2), {"price": -5}),
		):
			with self.subTest(nights=nights, **kwargs):
				with self.assertRaises(frappe.ValidationError):
					rates.set_night_prices(IDR, nights, **kwargs)
				self.assertEqual(self.seasons(), 0)

	def test_what_is_not_a_batch_is_refused(self):
		one = self.picked(self.dlx, 1)
		for nights, kwargs in (
			(one, {}), (one, {"price": 425_000, "percent": 10}), (one, {"percent": 0}),
			(one, {"percent": -100}), (one, {"percent": "ten"}), (one, {"percent": True}),
			(one, {"percent": "nan"}), (one, {"percent": 5000}), ([], {"price": 425_000}),
			("nonsense", {"price": 425_000}), ([{"room_type": self.dlx}], {"price": 425_000}),
			(one * 1001, {"price": 425_000}),
		):
			with self.subTest(nights=str(nights)[:60], **kwargs):
				with self.assertRaises(frappe.ValidationError):
					rates.set_night_prices(IDR, nights, **kwargs)
		self.assertEqual(self.seasons(), 0)

	def test_a_night_picked_twice_is_saved_once(self):
		out = rates.set_night_prices(IDR, frappe.as_json(self.picked(self.dlx, 1, 1)), percent=10)
		self.assertEqual([n["rate"] for n in out["nights"]], [427_900.0])
		self.assertEqual(self.seasons(), 1)

	def test_clearing_several_nights_removes_only_the_typed_ones(self):
		rates.set_night_prices(IDR, self.picked(self.dlx, 1, 2), price=425_000)
		out = rates.clear_night_prices(IDR, self.picked(self.dlx, 1, 2, 3))
		self.assertEqual(out["cleared"], 2)
		self.assertEqual([self.rate_of(self.dlx, day) for day in (1, 2, 3)], [389_000.0] * 3)

	def test_a_batch_needs_the_same_right_as_one_night(self):
		ensure_user(DESK, ["Front Desk"])
		ensure_user(OTHER_HOTEL_MANAGER, ["Revenue Manager"])
		frappe.get_doc({"doctype": "User Permission", "user": OTHER_HOTEL_MANAGER,
		                "allow": "Property", "for_value": EUR}).insert(ignore_permissions=True)
		frappe.clear_cache(user=OTHER_HOTEL_MANAGER)
		for user in (DESK, OTHER_HOTEL_MANAGER):
			with self.subTest(user=user):
				self.as_user(user)
				with self.assertRaises(frappe.PermissionError):
					rates.set_night_prices(IDR, self.picked(self.dlx, 1), price=425_000)
				with self.assertRaises(frappe.PermissionError):
					rates.clear_night_prices(IDR, self.picked(self.dlx, 1))
				self.as_user("Administrator")
		self.assertEqual(self.seasons(), 0)

	def test_clearing_a_night_goes_back_to_the_rate_card(self):
		price_night(IDR, self.dlx, d(3), 425000)
		self.assertEqual(clear_night(IDR, self.dlx, d(3)), {"cleared": 1})
		self.assertIsNone(self.season_of(self.dlx, d(3)))
		cell = self.night(self.dlx, d(3))
		self.assertEqual((cell["rate"], cell["calendar_price"]), (389000.0, False))

	def test_clearing_a_night_with_no_price_changes_nothing(self):
		self.assertEqual(clear_night(IDR, self.dlx, d(3)), {"cleared": 0})

	def test_a_price_typed_for_one_room_type_does_not_move_the_others(self):
		price_night(IDR, self.dlx, d(3), 425000)
		price_night(IDR, self.rt["SUP"], d(3), 365000)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 425000.0)
		self.assertEqual(self.night(self.rt["SUP"], d(3))["rate"], 365000.0)
		self.assertEqual(self.night(self.rt["STE"], d(3))["rate"], 899000.0)
		clear_night(IDR, self.rt["SUP"], d(3))
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 425000.0)
		self.assertEqual(self.night(self.rt["SUP"], d(3))["rate"], 330000.0)

	def test_a_season_the_hotel_made_itself_is_left_alone(self):
		own = frappe.get_doc({
			"doctype": "Season", "property": IDR, "season_name": "Lebaran", "room_type": self.dlx,
			"start_date": d(1), "end_date": d(5), "adjustment_type": "Percent",
			"adjustment_value": 20, "priority": 100}).insert(ignore_permissions=True)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 466800.0)  # 389.000 + 20%
		price_night(IDR, self.dlx, d(3), 425000)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 425000.0)
		self.assertEqual(self.night(self.dlx, d(2))["rate"], 466800.0)
		clear_night(IDR, self.dlx, d(3))
		self.assertTrue(frappe.db.exists("Season", own.name))
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 466800.0)

	def test_a_calendar_price_beats_a_house_wide_season(self):
		frappe.get_doc({
			"doctype": "Season", "property": IDR, "season_name": "Festival week", "room_type": "",
			"start_date": d(1), "end_date": d(5), "adjustment_type": "Percent",
			"adjustment_value": 50, "priority": 5000}).insert(ignore_permissions=True)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 583500.0)
		price_night(IDR, self.dlx, d(3), 425000)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 425000.0)

	def test_a_season_that_outranks_the_calendar_price_is_said_so(self):
		frappe.get_doc({
			"doctype": "Season", "property": IDR, "season_name": "Closed for event", "room_type": self.dlx,
			"start_date": d(1), "end_date": d(5), "adjustment_type": "Absolute",
			"adjustment_value": 700000, "priority": 5000}).insert(ignore_permissions=True)
		out = price_night(IDR, self.dlx, d(3), 425000)
		self.assertFalse(out["applies"])
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 700000.0)

	def test_a_paused_calendar_price_is_switched_on_again_when_a_price_is_typed(self):
		name = price_night(IDR, self.dlx, d(3), 425000)["season"]
		frappe.db.set_value("Season", name, "disabled", 1)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 389000.0)
		self.assertEqual(price_night(IDR, self.dlx, d(3), 425000)["season"], name)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 425000.0)

	def test_the_change_is_in_the_action_log(self):
		price_night(IDR, self.dlx, d(3), 425000)
		self.assertTrue(frappe.db.exists("Agent Action Log", {
			"action_type": "set_night_price", "property": IDR,
			"rationale": ("like", "%Calendar · DLX · 2031-03-15%")}))
		clear_night(IDR, self.dlx, d(3))
		self.assertTrue(frappe.db.exists("Agent Action Log", {
			"action_type": "clear_night_price", "property": IDR,
			"rationale": ("like", "%Calendar · DLX · 2031-03-15%")}))

	def test_a_price_is_refused_unless_it_is_a_price(self):
		for bad, why in (
			(0, "above zero"), (-5, "above zero"), ("free", "must be a number"), ("nan", "above zero"),
			("", "price or a percentage"), (None, "price or a percentage"), (True, "must be a number"),
			(425000.456, "at most 2 decimals"), (10 ** 9, "highest price"),
		):
			with self.subTest(price=bad), self.assertRaisesRegex(frappe.ValidationError, why):
				price_night(IDR, self.dlx, d(3), bad)
		self.assertIsNone(self.season_of(self.dlx, d(3)))

	def test_a_date_that_is_not_a_date_is_refused(self):
		for bad in ("soon", "2031-13-45", ""):
			with self.subTest(date=bad), self.assertRaises(frappe.ValidationError):
				price_night(IDR, self.dlx, bad, 425000)
		self.assertEqual(frappe.db.count("Season", {"property": IDR}), 0)

	def test_a_room_type_of_another_hotel_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			price_night(IDR, self.eur, d(3), 425000)
		with self.assertRaises(frappe.ValidationError):
			price_night(EUR, self.dlx, d(3), 95)
		self.assertEqual(frappe.db.count("Season", {"property": ("in", [IDR, EUR])}), 0)

	# -- who may type a price ----------------------------------------------

	def test_the_front_desk_can_look_but_not_type(self):
		ensure_user(DESK, ["Front Desk"])
		price_night(IDR, self.dlx, d(3), 425000)
		self.as_user(DESK)
		cal = rates.rate_calendar(IDR, d(3), days=1)
		self.assertFalse(cal["can_edit"])
		with self.assertRaises(frappe.PermissionError):
			price_night(IDR, self.dlx, d(4), 425000)
		with self.assertRaises(frappe.PermissionError):
			clear_night(IDR, self.dlx, d(3))
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- check what the desk left
		self.assertIsNone(self.season_of(self.dlx, d(4)))
		self.assertTrue(self.season_of(self.dlx, d(3)))

	def test_a_revenue_manager_can_type_and_clear(self):
		ensure_user(MANAGER, ["Revenue Manager"])
		self.as_user(MANAGER)
		self.assertTrue(rates.rate_calendar(IDR, d(3), days=1)["can_edit"])
		price_night(IDR, self.dlx, d(3), 425000)
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 425000.0)
		clear_night(IDR, self.dlx, d(3))
		self.assertEqual(self.night(self.dlx, d(3))["rate"], 389000.0)

	def test_a_manager_of_another_hotel_cannot_type_here(self):
		ensure_user(OTHER_HOTEL_MANAGER, ["Revenue Manager"])
		frappe.get_doc({"doctype": "User Permission", "user": OTHER_HOTEL_MANAGER,
		                "allow": "Property", "for_value": EUR}).insert(ignore_permissions=True)
		frappe.clear_cache(user=OTHER_HOTEL_MANAGER)
		self.as_user(OTHER_HOTEL_MANAGER)
		with self.assertRaises(frappe.PermissionError):
			price_night(IDR, self.dlx, d(3), 425000)
		price_night(EUR, self.eur, d(3), 95)  # their own hotel is fine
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
			price_night(prop, rt, d(3), typed)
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
		price_night(IDR, self.dlx, d(3), 425000)
		q = self.quote(self.dlx, 3)
		self.assertEqual(round(q["nightly"][0]["rate"], 6), 351239.669421)
		self.assertEqual(round(q["room_levy"], 6), 35123.966942)
		self.assertAlmostEqual(q["amount_after_tax"], 425000, places=5)
		_res, bill = self.stay_bill(IDR, self.dlx, 3, 1)
		self.assertAlmostEqual(bill, 425000, places=5)

	def test_rupiah_with_tax_and_service_charge_added_on_top(self):
		self.settings(IDR, tax=0, levy_in=0, levy=10)
		price_night(IDR, self.dlx, d(3), 425000)
		q = self.quote(self.dlx, 3)
		self.assertEqual(q["nightly"][0]["rate"], 425000)
		self.assertEqual(q["room_levy"], 42500)
		self.assertAlmostEqual(q["amount_after_tax"], 425000 + 42500 + 46750, places=5)

	def test_euro_price_with_vat_inside_and_on_top(self):
		price_night(EUR, self.eur, d(3), 94.5)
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
		price_night(BHD, self.bhd, d(3), 42.5)
		self.settings(BHD, tax=1)
		q = self.quote(self.bhd, 3, prop=BHD)
		self.assertEqual(round(q["nightly"][0]["rate"], 6), 38.636364)
		self.assertAlmostEqual(q["amount_after_tax"], 42.5, places=5)
		_res, bill = self.stay_bill(BHD, self.bhd, 3, 1)
		self.assertAlmostEqual(bill, 42.5, places=5)
		self.settings(BHD, tax=0)
		q = self.quote(self.bhd, 3, prop=BHD)
		self.assertAlmostEqual(q["amount_after_tax"], 46.75, places=5)  # 42.500 + 10%

	def test_the_calendar_shows_the_price_as_the_settings_say_it_is(self):
		"""The cell is the number that was typed, whatever the switches say; what
		the switches change is what the guest pays on top of it. Tax and levy 10%."""
		price_night(IDR, self.dlx, d(3), 400_000)
		for tax, levy_in, pays in ((1, 1, 400_000), (1, 0, 440_000), (0, 1, 440_000), (0, 0, 484_000)):
			with self.subTest(tax=tax, levy_in=levy_in):
				self.settings(IDR, tax=tax, levy_in=levy_in, levy=10)
				self.assertEqual(self.night(self.dlx, d(3))["rate"], 400_000.0)
				self.assertAlmostEqual(self.quote(self.dlx, 3)["amount_after_tax"], pays, places=4)

	def test_the_calendar_knows_when_the_levy_comes_on_top(self):
		def flags():
			cal = rates.rate_calendar(IDR, d(1), days=1)
			return cal["levy_inclusive"], cal["levy_on_top"]

		for levy, levy_in, want in ((10, 0, (False, True)), (10, 1, (True, False)),
		                            (0, 0, (False, False)), (0, 1, (False, False))):
			with self.subTest(levy=levy, levy_in=levy_in):
				self.settings(IDR, levy=levy, levy_in=levy_in)
				self.assertEqual(flags(), want)
		# a fixed levy (city tax) can never be inside a price, so it comes on top
		for amount, of_the_room, want in ((20_000, 0, True), (0, 15_000, True), (0, 0, False)):
			with self.subTest(fixed=amount, of_the_room=of_the_room):
				self.settings(IDR, levy_in=1)
				frappe.db.set_value("Property", IDR, {
					"room_levy_basis": "Per person per night", "room_levy_amount": amount})
				frappe.clear_document_cache("Property", IDR)
				frappe.db.set_value("Room Type", self.dlx, "room_levy_amount", of_the_room)
				self.assertEqual(flags(), (False, want))

	# -- a stay that mixes calendar nights and normal nights ----------------------

	def test_a_stay_mixing_calendar_nights_and_card_nights(self):
		"""Friday and Saturday typed, Sunday at the card: 425.000 + 449.000 +
		389.000, and the saved booking and its bill carry the same figures."""
		self.settings(IDR, tax=1, levy_in=1, levy=10)
		price_night(IDR, self.dlx, d(2), 425000)
		price_night(IDR, self.dlx, d(3), 449000)
		q = self.quote(self.dlx, 2, nights=3)
		self.assertEqual([round(n["rate"] * 1.21, 4) for n in q["nightly"]], [425000, 449000, 389000])
		self.assertAlmostEqual(q["amount_after_tax"], 1263000, places=4)
		res, bill = self.stay_bill(IDR, self.dlx, 2, 3)
		self.assertEqual([round(float(r.rate) * 1.21, 4) for r in res.night_rates], [425000, 449000, 389000])
		self.assertAlmostEqual(bill, 1263000, places=4)

	def test_a_booking_keeps_its_price_when_the_calendar_changes_later(self):
		self.settings(IDR, tax=1, levy_in=1, levy=10)
		price_night(IDR, self.dlx, d(3), 425000)
		res = make_reservation(IDR, self.dlx, d(3), d(4))
		price_night(IDR, self.dlx, d(3), 599000)
		clear_night(IDR, self.dlx, d(3))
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
		price_night(IDR, self.dlx, d(1), 410000)
		q = self.quote(self.dlx, 1, nights=2)
		typed, normal = q["nightly"]
		# 410.000 as typed: the tier's 20% is not added to it
		self.assertEqual((typed["rate"], typed["demand_premium_pct"]), (410000, 0))
		# the next night, priced by the card, still pays the busy-house premium
		self.assertEqual((normal["rate"], normal["demand_premium_pct"]), (466800, 20))
		self.assertEqual(q["room_total"], 410000 + 466800)

	def test_the_calendar_explains_what_the_quote_charges(self):
		self.busy_house()
		price_night(IDR, self.dlx, d(1), 410000)
		typed, normal = self.night(self.dlx, d(1)), self.night(self.dlx, d(2))
		self.assertEqual((typed["rate"], typed["demand"], typed["calendar_price"]), (410000.0, None, True))
		self.assertEqual((normal["rate"], normal["demand"]["premium_pct"], normal["calendar_price"]),
		                 (466800.0, 20, False))
		q = self.quote(self.dlx, 1, nights=2)
		self.assertEqual([n["rate"] for n in q["nightly"]], [typed["rate"], normal["rate"]])

	def test_the_booking_dialog_explains_it_the_same_way(self):
		self.busy_house()
		price_night(IDR, self.dlx, d(1), 410000)
		out = rates.rate_options(IDR, self.dlx, d(1), d(3))
		self.assertEqual([n["rate"] for n in out["nights"]], [410000.0, 466800.0])
		self.assertEqual([n["calendar_price"] for n in out["nights"]], [True, False])

	def test_a_long_stay_discount_leaves_a_calendar_night_alone(self):
		self.settings(IDR)
		frappe.get_doc({"doctype": "Long Stay Discount", "property": IDR,
		                "min_nights": 3, "discount_percent": 10}).insert(ignore_permissions=True)
		price_night(IDR, self.dlx, d(2), 425000)
		q = self.quote(self.dlx, 1, nights=3)
		# 389.000 less 10% on the two card nights; the typed night is as typed
		self.assertEqual([n["rate"] for n in q["nightly"]], [350100, 425000, 350100])
		self.assertEqual(q["room_total"], 1125200)
		self.assertEqual(q["long_stay"]["amount"], 77800)

	def test_a_long_stay_of_calendar_nights_only_shows_no_discount(self):
		self.settings(IDR)
		frappe.get_doc({"doctype": "Long Stay Discount", "property": IDR,
		                "min_nights": 2, "discount_percent": 10}).insert(ignore_permissions=True)
		price_night(IDR, self.dlx, d(1), 425000)
		price_night(IDR, self.dlx, d(2), 449000)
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
		price_night(IDR, self.dlx, d(2), 425000)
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
		price_night(IDR, self.dlx, d(3), 425000)
		q = self.quote(self.dlx, 3, nights=2, rate_plan=plan)  # 425.000 + 389.000, less 10%
		self.assertAlmostEqual(q["room_total"], 732600, places=4)

	def test_a_voucher_still_applies_on_top_of_a_calendar_night(self):
		self.settings(IDR)
		frappe.get_doc({"doctype": "Discount Voucher", "property": IDR, "voucher_code": "UTCAL10",
		                "discount_type": "Percent", "value": 10}).insert(ignore_permissions=True)
		price_night(IDR, self.dlx, d(3), 425000)
		q = self.quote(self.dlx, 3, voucher_code="UTCAL10")
		self.assertEqual((q["room_total"], q["discount"]), (425000, 42500))

	def test_a_price_typed_on_the_booking_beats_the_calendar_price(self):
		self.settings(IDR)
		price_night(IDR, self.dlx, d(3), 425000)
		q = self.quote(self.dlx, 3, night_prices=[{"date": d(3), "price": 500000}])
		self.assertEqual(q["nightly"][0]["rate"], 500000)
		self.assertTrue(q["nightly"][0]["hand_set"])

	def test_the_calendar_price_is_one_name_in_one_place(self):
		"""Hotels name their own seasons; only this prefix makes a night final."""
		self.busy_house()
		frappe.get_doc({
			"doctype": "Season", "property": IDR, "season_name": "Weekend", "room_type": self.dlx,
			"start_date": d(1), "end_date": d(1), "adjustment_type": "Absolute",
			"adjustment_value": 410000, "priority": 1000}).insert(ignore_permissions=True)
		# a season with the same price but its own name is not final: the tier still moves it
		self.assertEqual(self.quote(self.dlx, 1)["nightly"][0]["rate"], 492000)
		self.assertFalse(pricing.is_calendar_night(IDR, d(1), self.dlx))
		frappe.db.delete("Season", {"property": IDR})
		price_night(IDR, self.dlx, d(1), 410000)
		self.assertTrue(pricing.is_calendar_night(IDR, d(1), self.dlx))

	# -- guardrails and the busy house's minimum ----------------------------------

	def rail(self, floor=1, ceiling=10**9, prop=IDR, rt=None, days=None):
		frappe.get_doc({"doctype": "Rate Guardrail", "property": prop, "room_type": rt,
		                "floor_price": floor, "ceiling_price": ceiling,
		                "days_of_week": days}).insert(ignore_permissions=True)

	def test_a_typed_price_outside_a_guardrail_saves_nothing(self):
		self.rail(floor=300_000, ceiling=600_000, rt=self.dlx)
		for price, why in ((250_000, "250,000 is below the floor of [^0-9]*300,000"),
		                   (650_000, "650,000 is above the ceiling of [^0-9]*600,000")):
			with self.subTest(price=price), self.assertRaisesRegex(frappe.ValidationError, why):
				rates.set_night_prices(
					IDR, self.picked(self.rt["SUP"], 1) + self.picked(self.dlx, 1), price=price)
		self.assertEqual(self.seasons(), 0)
		rates.set_night_prices(IDR, self.picked(self.dlx, 1), price=600_000)
		self.assertEqual(self.rate_of(self.dlx, 1), 600_000.0)

	def test_the_refusal_names_the_night_in_the_property_currency(self):
		frappe.db.set_value("Property", EUR, "country", "Germany")
		frappe.clear_document_cache("Property", EUR)
		self.rail(floor=90, ceiling=150, prop=EUR)
		for save in (
			lambda: rates.set_night_prices(EUR, self.picked(self.eur, 3), price=85.5),
			lambda: api.set_room_rate(EUR, self.eur, d(3), d(3), 85.5),
		):
			with self.assertRaises(frappe.ValidationError) as caught:
				save()
			self.assertIn("\u20ac85.50 is below the floor of \u20ac90", str(caught.exception))
			self.assertNotIn("\u20b9", str(caught.exception))
		with self.assertRaisesRegex(frappe.ValidationError, f"STD {d(3)}"):
			rates.set_night_prices(EUR, self.picked(self.eur, 3), price=85.5)

	def test_a_guardrail_for_some_weekdays_holds_on_those_only(self):
		self.rail(floor=500_000, rt=self.dlx, days="sat")  # d(3) is a Saturday
		with self.assertRaisesRegex(frappe.ValidationError, "below the floor"):
			rates.set_night_prices(IDR, self.picked(self.dlx, 2, 3), price=425_000)
		self.assertEqual(self.seasons(), 0)
		rates.set_night_prices(IDR, self.picked(self.dlx, 2), price=425_000)

	def test_a_percentage_is_held_to_the_guardrails_by_the_price_it_makes(self):
		self.rail(floor=360_000, ceiling=420_000, rt=self.dlx)
		for percent, why in ((10, "427,900 is above the ceiling"), (-10, "350,100 is below the floor")):
			with self.subTest(percent=percent), self.assertRaisesRegex(frappe.ValidationError, why):
				rates.set_night_prices(IDR, self.picked(self.dlx, 1), percent=percent)
		self.assertEqual(self.seasons(), 0)
		rates.set_night_prices(IDR, self.picked(self.dlx, 1), percent=5)
		self.assertEqual(self.rate_of(self.dlx, 1), 408_450.0)

	def test_a_percentage_has_to_fit_before_and_after_the_busy_house(self):
		"""The night is 50% sold, so a +20% rule sits on it. Cancellations would
		take the rule away again, so the floor reads the season's own price and
		the ceiling reads what the night sells for."""
		self.busy_house()
		self.rail(floor=380_000, ceiling=460_000, rt=self.dlx)
		with self.assertRaisesRegex(frappe.ValidationError, "369,550 is below the floor"):
			rates.set_night_prices(IDR, self.picked(self.dlx, 1), percent=-5)
		with self.assertRaisesRegex(frappe.ValidationError, "462,132 is above the ceiling"):
			rates.set_night_prices(IDR, self.picked(self.dlx, 1), percent=-1)
		self.assertEqual(self.seasons(), 0)

	def test_a_typed_price_under_the_busy_house_minimum_is_refused(self):
		self.busy_house()  # 50% full on d(1) and d(2): never below Rp 400.000
		with self.assertRaisesRegex(frappe.ValidationError, "Blocked by the hurdle rate.*400,000"):
			rates.set_night_prices(IDR, self.picked(self.dlx, 10, 1), price=365_000)
		self.assertEqual(self.seasons(), 0)
		# a night that is not that full takes it
		rates.set_night_prices(IDR, self.picked(self.dlx, 10), price=365_000)
		self.assertEqual(self.rate_of(self.dlx, 10), 365_000.0)

	# -- extra adults and children pay on top of a typed price ----------------------

	def extras(self, rt, adult=75_000, child=50_000, **fields):
		frappe.db.set_value("Room Type", rt, {
			"extra_adult_price": adult, "child_price": child,
			"adults_capacity": 4, "children_capacity": 2, **fields})
		frappe.clear_document_cache("Room Type", rt)

	def night_for(self, rt, day, adults, children=0, prop=IDR):
		return pricing.quote(prop, rt, d(day), d(day + 1), adults, children)["nightly"][0]["rate"]

	PARTIES = (((1, 0), 425_000), ((2, 0), 425_000), ((3, 0), 500_000),
	           ((3, 1), 550_000), ((2, 2), 525_000))

	def test_extra_adults_and_children_pay_on_top_of_a_typed_price(self):
		self.extras(self.dlx)
		price_night(IDR, self.dlx, d(3), 425_000)
		for (adults, children), want in self.PARTIES:
			with self.subTest(adults=adults, children=children):
				self.assertEqual(self.night_for(self.dlx, 3, adults, children), want)
				cal = rates.rate_calendar(IDR, d(3), days=1, adults=adults, children=children)
				row = [r for r in cal["room_types"] if r["room_type"] == self.dlx][0]
				self.assertEqual(row["nights"][0]["rate"], float(want))
				options = rates.rate_options(IDR, self.dlx, d(3), d(4), adults, children)
				self.assertEqual(options["nights"][0]["rate"], float(want))

	def test_a_party_at_a_typed_price_quotes_like_a_room_listed_at_it(self):
		"""Three adults and a child, in 0, 2 and 3 decimals and however the
		property shows its prices: the typed night is the money of a room whose
		own price is the typed one, with the same extra-guest prices."""
		for label, prop, attr, typed, listed in self.SCENARIOS:
			rt = self.dlx if attr == "dlx" else getattr(self, attr)
			extra = {"extra_adult_price": listed / 5, "child_price": listed / 10}
			self.extras(rt, adult=extra["extra_adult_price"], child=extra["child_price"])
			own = make_room_type(prop, "OWN", base_price=typed, **extra,
			                     **({"tax_percent": 10} if prop != IDR else {}))
			self.extras(own, adult=extra["extra_adult_price"], child=extra["child_price"])
			price_night(prop, rt, d(3), typed)
			for cfg in self.SETTINGS:
				with self.subTest(hotel=label, **cfg):
					self.settings(prop, levy=10, **cfg)
					got = pricing.quote(prop, rt, d(3), d(4), 3, 1)
					want = pricing.quote(prop, own, d(3), d(4), 3, 1)
					for key in ("amount_after_tax", "room_levy", "room_total", "totals"):
						self.assertEqual(got[key], want[key], key)

	def test_a_booking_and_its_bill_carry_the_extra_guests(self):
		self.settings(IDR, tax=1, levy_in=1, levy=10)
		self.extras(self.dlx)
		price_night(IDR, self.dlx, d(3), 425_000)
		res = make_reservation(IDR, self.dlx, d(3), d(4), adults=3, children=1)
		self.assertAlmostEqual(float(res.night_rates[0].rate) * 1.21, 550_000, places=3)
		folio_mod.open_folio(res)
		folio_mod.post_room_night(res, d(3))
		total = frappe.db.get_value("Folio", guest_folio(res.name), "grand_total")
		self.assertAlmostEqual(float(total), 550_000, places=4)

	def test_a_stay_with_no_locked_rates_bills_the_extra_guests_too(self):
		"""Stays booked before rates were locked are priced when billed."""
		self.settings(IDR)
		self.extras(self.dlx)
		res = make_reservation(IDR, self.dlx, d(3), d(4), adults=3)
		folio_mod.open_folio(res)
		price_night(IDR, self.dlx, d(3), 425_000)
		res.set("night_rates", [])
		folio_mod.post_room_night(res, d(3))
		line = frappe.db.get_value("Folio Charge", {"reservation": res.name, "charge_type": "Room"},
		                           "amount")
		self.assertEqual(float(line), 500_000.0)

	def test_a_room_sold_for_one_shows_the_second_guest_on_top(self):
		"""The calendar's cell is for two adults. Where the room is sold for one,
		the second is an extra adult, on the cell and on what saving answers."""
		self.extras(self.dlx, base_occupancy=1)
		out = rates.set_night_prices(IDR, self.picked(self.dlx, 3), price=425_000)
		self.assertEqual(out["nights"][0]["rate"], 500_000.0)
		self.assertEqual(self.rate_of(self.dlx, 3), 500_000.0)
		self.assertEqual(self.night_for(self.dlx, 3, 1), 425_000)
		grid = api.availability_calendar(IDR, d(3), days=1)
		row = [r for r in grid["room_types"] if r["room_type"] == self.dlx][0]
		self.assertEqual(row["cells"][0]["rate"], 500_000.0)

	def test_a_one_guest_price_and_a_small_group_rate_give_way_to_the_typed_price(self):
		self.extras(self.dlx, single_occupancy_price=300_000, base_occupancy=4,
		            small_group_max_adults=4, small_group_price_per_adult=90_000)
		price_night(IDR, self.dlx, d(3), 425_000)
		for adults, children, want in ((1, 0, 425_000), (2, 0, 425_000), (2, 1, 475_000)):
			with self.subTest(adults=adults, children=children):
				self.assertEqual(self.night_for(self.dlx, 3, adults, children), want)

	def test_a_season_the_hotel_set_to_a_price_still_charges_one_price(self):
		self.extras(self.dlx)
		self.hotel_season(self.dlx, 3, 3, 425_000, kind="Absolute")
		self.assertEqual([self.night_for(self.dlx, 3, a, c) for a, c in ((2, 0), (3, 1))],
		                 [425_000, 425_000])

	# -- only the calendar's own seasons are the calendar's ------------------------

	def test_a_hotel_season_named_like_ours_stays_an_ordinary_season(self):
		self.busy_house()
		self.extras(self.dlx)
		ours = dict(season_name=f"Calendar · DLX · {d(1)}", room_type=self.dlx,
		            start_date=d(1), end_date=d(1), priority=1000)
		for change in ({"season_name": "Calendar · Gala dinner"},
		               {"season_name": f"Calendar · DLX · {d(2)}"},
		               {"priority": 100}, {"end_date": d(2)}, {"room_type": ""}):
			with self.subTest(**change):
				name = frappe.get_doc({
					"doctype": "Season", "property": IDR, "adjustment_type": "Absolute",
					"adjustment_value": 410_000, **ours, **change,
				}).insert(ignore_permissions=True).name
				# the busy house moves it and a third guest adds nothing
				self.assertEqual(self.night_for(self.dlx, 1, 3), 492_000)
				self.assertFalse(self.night(self.dlx, d(1))["calendar_price"])
				self.assertEqual(clear_night(IDR, self.dlx, d(1)), {"cleared": 0})
				self.assertTrue(frappe.db.exists("Season", name))
				frappe.delete_doc("Season", name, ignore_permissions=True)

	def test_a_calendar_season_changed_by_hand_becomes_the_hotels_own(self):
		first = price_night(IDR, self.dlx, d(3), 425_000)["season"]
		frappe.db.set_value("Season", first, "priority", 50)
		self.assertFalse(self.night(self.dlx, d(3))["calendar_price"])
		second = price_night(IDR, self.dlx, d(3), 449_000)["season"]
		self.assertNotEqual(first, second)
		self.assertEqual(self.rate_of(self.dlx, 3), 449_000.0)
		clear_night(IDR, self.dlx, d(3))
		self.assertEqual((self.rate_of(self.dlx, 3), self.seasons()), (425_000.0, 1))

	def test_renaming_a_room_code_keeps_its_calendar_prices(self):
		price_night(IDR, self.dlx, d(3), 425_000)
		frappe.db.set_value("Room Type", self.dlx, "room_type_code", "DLXR")
		frappe.clear_document_cache("Room Type", self.dlx)
		self.assertTrue(self.night(self.dlx, d(3))["calendar_price"])
		price_night(IDR, self.dlx, d(3), 449_000)
		self.assertEqual((self.seasons(), self.rate_of(self.dlx, 3)), (1, 449_000.0))
		self.assertEqual(clear_night(IDR, self.dlx, d(3)), {"cleared": 1})
		self.assertEqual(self.seasons(), 0)

	# -- one night, one season -----------------------------------------------------

	def twin(self, season):
		return frappe.copy_doc(frappe.get_doc("Season", season)).insert(ignore_permissions=True).name

	def test_reset_removes_every_calendar_season_of_the_night(self):
		self.twin(price_night(IDR, self.dlx, d(3), 425_000)["season"])
		self.assertEqual(self.seasons(), 2)
		self.assertEqual(clear_night(IDR, self.dlx, d(3)), {"cleared": 1})
		self.assertEqual((self.seasons(), self.rate_of(self.dlx, 3)), (0, 389_000.0))

	def test_saving_a_night_that_holds_two_leaves_one(self):
		self.twin(price_night(IDR, self.dlx, d(3), 425_000)["season"])
		price_night(IDR, self.dlx, d(3), 449_000)
		self.assertEqual((self.seasons(), self.rate_of(self.dlx, 3)), (1, 449_000.0))

	# -- limits ---------------------------------------------------------------------

	def test_at_most_400_nights_are_priced_at_once(self):
		one = self.picked(self.dlx, 1)
		for save in (lambda n: rates.set_night_prices(IDR, n, price=425_000),
		             lambda n: rates.clear_night_prices(IDR, n)):
			with self.assertRaisesRegex(frappe.ValidationError, "at most 400 nights"):
				save(one * 401)
		self.assertEqual(self.seasons(), 0)
		rates.set_night_prices(IDR, one * 400, price=425_000)
		self.assertEqual(self.seasons(), 1)

	def test_nights_are_priced_from_the_business_date_to_500_days_ahead(self):
		for day in (-1, 500):
			with self.subTest(day=day), self.assertRaisesRegex(frappe.ValidationError, "can be priced"):
				rates.set_night_prices(IDR, self.picked(self.dlx, 1, day), price=425_000)
		self.assertEqual(self.seasons(), 0)
		rates.set_night_prices(IDR, self.picked(self.dlx, 0, 499), price=425_000)
		self.assertEqual(self.seasons(), 2)

	def test_past_calendar_seasons_are_removed_after_90_days(self):
		self.settings(IDR)
		make_room(IDR, self.rt["SUP"], "101")
		rates.set_night_prices(IDR, self.picked(self.dlx, 1, 9, 10, 99, 120)
		                       + self.picked(self.rt["SUP"], 1, 2), price=425_000)
		# a guest still in the house, whose stay covers the SUP night d(2) only
		make_reservation(IDR, self.rt["SUP"], d(2), d(101), status="Checked In",
		                 room=make_room(IDR, self.rt["SUP"], "102"))
		self.hotel_season(self.dlx, 1, 1, 20)
		frappe.db.set_value("Property", IDR, "business_date", d(100))
		rates.expire_past_night_prices()
		left = sorted((r.room_type == self.dlx, str(r.start_date), r.season_name.split(" · ")[0])
		              for r in frappe.get_all("Season", filters={"property": IDR},
		                                      fields=["room_type", "start_date", "season_name"]))
		self.assertEqual(left, [
			(False, d(2), "Calendar"),  # the open stay covers it
			(True, d(1), "High season"),  # the hotel's own is not ours to remove
			(True, d(10), "Calendar"), (True, d(99), "Calendar"), (True, d(120), "Calendar")])

	def test_the_expiry_runs_every_day(self):
		from kamra import hooks
		jobs = [job for slot in hooks.scheduler_events["cron"].values() for job in slot]
		self.assertIn("kamra.rates.expire_past_night_prices", jobs)

	# -- the channel manager hears of it ------------------------------------------------

	def test_setting_and_resetting_a_night_queue_a_channel_update(self):
		self.at(TODAY, "kamra.channel_ari")
		connection = frappe.get_doc({
			"doctype": "Channel Manager Connection", "property": IDR, "provider": "Channex",
			"active": 1, "external_property_id": "ut-calendar", "webhook_secret": "ut-hook",
			"ari_batch_seconds": 0}).insert(ignore_permissions=True).name

		def queued():
			rows = frappe.get_all("Channel ARI Outbox", filters={"connection": connection},
			                      fields=["date_from", "date_to", "kinds"])
			frappe.db.delete("Channel ARI Outbox", {"connection": connection})
			return sorted((str(r.date_from), str(r.date_to), r.kinds) for r in rows)

		queued()
		night = [(d(3), d(3), "restrictions")]
		price_night(IDR, self.dlx, d(3), 425_000)
		self.assertEqual(queued(), night)
		price_night(IDR, self.dlx, d(3), 449_000)
		self.assertEqual(queued(), night)
		clear_night(IDR, self.dlx, d(3))
		self.assertEqual(queued(), night)


class TwoPeoplePriceOneNightTestCase(IntegrationTestCase):
	"""Two people saving the same night at the same moment, each on a database
	connection of their own, as two requests are."""

	PROP = "UT Calendar Race"

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		make_property(self.PROP, country="Indonesia", currency="IDR", business_date=TODAY)
		self.rt = make_room_type(self.PROP, "DLX", base_price=389_000)
		self.addCleanup(self.remove)

	def remove(self):
		frappe.db.rollback()
		for doctype in ("Season", "Agent Action Log", "Room Type"):
			frappe.db.delete(doctype, {"property": self.PROP})
		frappe.db.delete("Property", {"name": self.PROP})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- undo the committed fixtures
		frappe.clear_document_cache("Property", self.PROP)

	def two_desks(self, first, second, *, one_after_the_other: bool, snapshot_isolation: int | None = None):
		"""Both read, then both save one night. With `one_after_the_other` the
		second saves once the first has written but not yet committed, the order
		that leaves two seasons behind; without it they press together. Returns
		{price: "saved" or what stopped it}."""
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- the other connections must see the fixtures
		site, sites_path = frappe.local.site, frappe.local.sites_path
		both_read, written = threading.Barrier(2), threading.Event()
		outcomes = {}

		def save(price):
			frappe.init(site, sites_path=sites_path)
			try:
				frappe.connect()
				frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
				frappe.local.lang = "en"
				# MariaDB 11.8 has this on and stops a late writer by itself; older
				# servers (and 11.8 with it off) let both through
				if snapshot_isolation is not None and frappe.db.sql(
						"SHOW VARIABLES LIKE 'innodb_snapshot_isolation'"):
					frappe.db.sql("SET SESSION innodb_snapshot_isolation = %s", snapshot_isolation)
				frappe.db.get_value("Room Type", self.rt, "name")  # a request has read already
				both_read.wait(timeout=30)
				if one_after_the_other and price == second:
					written.wait(timeout=30)
				rates.set_night_prices(self.PROP, [{"room_type": self.rt, "date": d(3)}], price=price)
				written.set()
				time.sleep(1)  # still open when the other one writes
				frappe.db.commit()  # nosemgrep: frappe-manual-commit -- as the request would at its end
				outcomes[price] = "saved"
			except Exception as e:
				frappe.db.rollback()
				outcomes[price] = e
			finally:
				frappe.destroy()

		threads = [threading.Thread(target=save, args=(price,)) for price in (first, second)]
		for thread in threads:
			thread.start()
		for thread in threads:
			thread.join(timeout=90)
		frappe.db.rollback()  # a fresh snapshot, to see what they committed
		return outcomes

	def seasons(self):
		return [float(v) for v in frappe.get_all(
			"Season", filters={"property": self.PROP}, pluck="adjustment_value")]

	def second_save_before_the_first_is_done(self, snapshot_isolation):
		outcomes = self.two_desks(425_000, 449_000, one_after_the_other=True,
		                          snapshot_isolation=snapshot_isolation)
		self.assertEqual(outcomes[425_000], "saved", outcomes)
		self.assertIsInstance(outcomes[449_000], frappe.ValidationError, outcomes)
		self.assertIn("Try again", str(outcomes[449_000]))
		self.assertEqual(self.seasons(), [425_000.0])
		# and trying again changes that one season
		rates.set_night_prices(self.PROP, [{"room_type": self.rt, "date": d(3)}], price=449_000)
		self.assertEqual(self.seasons(), [449_000.0])

	def test_a_late_second_save_is_asked_to_try_again(self):
		self.second_save_before_the_first_is_done(None)

	def test_a_late_second_save_leaves_one_season_without_snapshot_isolation(self):
		self.second_save_before_the_first_is_done(0)

	def test_two_saves_at_the_same_moment_leave_one_season(self):
		outcomes = self.two_desks(425_000, 449_000, one_after_the_other=False)
		saved = [price for price, out in outcomes.items() if out == "saved"]
		self.assertEqual(len(saved), 1, outcomes)
		self.assertEqual(self.seasons(), [float(saved[0])])
