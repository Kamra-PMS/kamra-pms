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


def price_night(prop, rt, day, price):
	"""Type one night's price, as the calendar does with one night picked."""
	out = rates.set_night_prices(prop, [{"room_type": rt, "date": day}], price=price)["nights"][0]
	return {**out, "season": rates._calendar_season(prop, out["room_type"], out["date"])[1]}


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
		price_night(IDR, self.dlx, d(1), 365_000)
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
		price_night(IDR, self.dlx, d(1), 365000)
		q = self.quote(self.dlx, 1, nights=2)
		typed, normal = q["nightly"]
		# 365.000 is below the tier's 400.000 minimum and has no premium on it
		self.assertEqual((typed["rate"], typed["demand_premium_pct"]), (365000, 0))
		# the next night, priced by the card, still pays the busy-house premium
		self.assertEqual((normal["rate"], normal["demand_premium_pct"]), (466800, 20))
		self.assertEqual(q["room_total"], 365000 + 466800)

	def test_the_calendar_explains_what_the_quote_charges(self):
		self.busy_house()
		price_night(IDR, self.dlx, d(1), 365000)
		typed, normal = self.night(self.dlx, d(1)), self.night(self.dlx, d(2))
		self.assertEqual((typed["rate"], typed["demand"], typed["calendar_price"]), (365000.0, None, True))
		self.assertEqual((normal["rate"], normal["demand"]["premium_pct"], normal["calendar_price"]),
		                 (466800.0, 20, False))
		q = self.quote(self.dlx, 1, nights=2)
		self.assertEqual([n["rate"] for n in q["nightly"]], [typed["rate"], normal["rate"]])

	def test_the_booking_dialog_explains_it_the_same_way(self):
		self.busy_house()
		price_night(IDR, self.dlx, d(1), 365000)
		out = rates.rate_options(IDR, self.dlx, d(1), d(3))
		self.assertEqual([n["rate"] for n in out["nights"]], [365000.0, 466800.0])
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
			"adjustment_value": 365000, "priority": 1000}).insert(ignore_permissions=True)
		# a season with the same price but its own name is not final: the tier still moves it
		self.assertEqual(self.quote(self.dlx, 1)["nightly"][0]["rate"], 438000)
		self.assertFalse(pricing.is_calendar_night(IDR, d(1), self.dlx))
		frappe.db.delete("Season", {"property": IDR})
		price_night(IDR, self.dlx, d(1), 365000)
		self.assertTrue(pricing.is_calendar_night(IDR, d(1), self.dlx))
