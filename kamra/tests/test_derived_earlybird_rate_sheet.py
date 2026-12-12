"""Three rate tools, with hand-worked figures:

* a room type whose price follows another (parent_room_type): +/- a percent
  or an amount, night by night, in the quote, the Rate calendar and the
  channel push, with a season or calendar price of its own still winning;
* early-bird and last-minute discounts (Booking Window Discount): off each
  room night, after the long-stay discount, above the guardrail floor, kept
  by a booking priced again later, never pushed to a channel;
* the Rate calendar as an Excel sheet: export, change, preview, apply.
"""

from __future__ import annotations

from io import BytesIO
from unittest.mock import patch

import frappe
from openpyxl import load_workbook

from kamra import pricing, rate_sheet, rates
from kamra.channel_ari import _plan_night_rate
from kamra.tests.audit_fixtures import TODAY, AuditTestCase, d, make_property, make_room, make_room_type

P = "UT Derived Rates"
OTHER = "UT Derived Elsewhere"


class RateToolsTestCase(AuditTestCase):
	properties = (P, OTHER)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger", "kamra.pricing")
		make_property(P, business_date=TODAY)
		for dt in ("Season", "Rate Restriction", "Booking Window Discount", "Long Stay Discount",
		           "Rate Guardrail", "Hurdle Rate"):
			frappe.db.delete(dt, {"property": P})
		self.std = make_room_type(P, "STD", base_price=1000)
		make_room(P, self.std, "101")

	def derived(self, code="DLX", kind="Percent", value=20, **kw):
		rt = make_room_type(P, code, base_price=1, parent_room_type=self.std,
		                    derived_adjustment_type=kind, derived_adjustment_value=value, **kw)
		make_room(P, rt, f"{code}1")
		return rt

	def quote(self, rt, first=1, nights=1, **kw):
		return pricing.quote(P, rt, d(first), d(first + nights), 2, 0, **kw)

	def season(self, rt, first, last, kind, value, **kw):
		frappe.get_doc({"doctype": "Season", "property": P, "season_name": f"UT {rt} {first}",
		                "room_type": rt, "start_date": d(first), "end_date": d(last),
		                "adjustment_type": kind, "adjustment_value": value, "priority": 10, **kw}).insert()

	def window(self, rule, days, value, kind="Percent", **kw):
		return frappe.get_doc({"doctype": "Booking Window Discount", "property": P, "rule": rule,
		                       "days": days, "discount_type": kind, "value": value, **kw}).insert().name

	# -- derived room types -------------------------------------------------

	def test_derived_follows_parent_night_by_night(self):
		dlx = self.derived()
		self.assertEqual(frappe.db.get_value("Room Type", dlx, "base_price"), 1200)
		# the parent's season moves the derived room too: 1000 x 1.5 x 1.2
		self.season(self.std, 2, 2, "Percent", 50)
		q = self.quote(dlx, 1, 2)
		self.assertEqual([n["rate"] for n in q["nightly"]], [1200, 1800])
		self.assertAlmostEqual(q["room_total"], 3000)
		# a calendar price on the parent: 2000 + 20%
		rates.set_night_prices(P, [{"room_type": self.std, "date": d(3)}], price=2000)
		self.assertAlmostEqual(self.quote(dlx, 3)["room_total"], 2400)
		# a house-wide season applies once, through the parent: 1000 x 1.1 x 1.2
		self.season(None, 4, 4, "Percent", 10)
		self.assertAlmostEqual(self.quote(dlx, 4)["room_total"], 1320)
		# the calendar, the channel push and the quote agree
		row = next(r for r in rates.rate_calendar(P, d(1), 4)["room_types"] if r["room_type"] == dlx)
		self.assertEqual([n["rate"] for n in row["nights"]], [1200, 1800, 2400, 1320])
		self.assertEqual(row["follows"], {"room_type": "STD", "change": "+20%"})
		self.assertEqual(float(_plan_night_rate(P, dlx, None, d(2))), 1800)

	def test_amount_difference_and_party_price(self):
		frappe.db.set_value("Room Type", self.std, "extra_adult_price", 300)
		cheap = self.derived("ECO", "Amount", -150)
		self.assertEqual(frappe.db.get_value("Room Type", cheap, "base_price"), 850)
		q = pricing.quote(P, cheap, d(1), d(2), 3, 0)
		self.assertAlmostEqual(q["room_total"], 1000 + 300 - 150)

	def test_own_season_or_calendar_price_overrides(self):
		dlx = self.derived()
		rates.set_night_prices(P, [{"room_type": dlx, "date": d(1)}], price=1500)
		self.season(dlx, 2, 2, "Percent", -10)  # of its own base, 1200
		self.assertEqual([n["rate"] for n in self.quote(dlx, 1, 3)["nightly"]], [1500, 1080, 1200])

	def test_parent_base_price_change_reaches_children(self):
		dlx = self.derived()
		doc = frappe.get_doc("Room Type", self.std)
		doc.base_price = 2000
		doc.save()
		self.assertEqual(frappe.db.get_value("Room Type", dlx, "base_price"), 2400)
		self.assertAlmostEqual(self.quote(dlx)["room_total"], 2400)

	def test_bad_links_are_refused(self):
		dlx = self.derived()
		make_property(OTHER)
		elsewhere = make_room_type(OTHER, "STD", base_price=500)
		for parent, value in ((dlx, 0), (elsewhere, 0), (self.std, -100)):
			with self.subTest(parent=parent), self.assertRaises(frappe.ValidationError):
				make_room_type(P, f"X{value}{len(parent)}", parent_room_type=parent,
				               derived_adjustment_value=value)
		std = frappe.get_doc("Room Type", self.std)
		std.parent_room_type = dlx
		with self.assertRaises(frappe.ValidationError):
			std.save()

	# -- early bird and last minute -------------------------------------------

	def test_early_bird_and_last_minute(self):
		self.window("Early bird", 30, 10)
		self.window("Last minute", 3, 100, kind="Amount")
		early = self.quote(self.std, 40, 2)
		self.assertAlmostEqual(early["room_total"], 1800)
		self.assertEqual(early["booking_window"]["kind"], "Early bird")
		self.assertAlmostEqual(early["booking_window"]["amount"], 200)
		self.assertIn("early booking", early["line_items"][0]["description"])
		self.assertIsNone(self.quote(self.std, 10, 2)["booking_window"])
		late = self.quote(self.std, 2, 2)
		self.assertAlmostEqual(late["room_total"], 1800)
		self.assertEqual(late["booking_window"]["kind"], "Last minute")
		# the channel push sends the rate without them
		self.assertEqual(float(_plan_night_rate(P, self.std, None, d(40))), 1000)

	def test_best_rule_room_type_first_and_floor(self):
		self.window("Early bird", 30, 10)
		self.window("Early bird", 60, 20)
		self.assertAlmostEqual(self.quote(self.std, 70)["room_total"], 800)
		self.assertAlmostEqual(self.quote(self.std, 40)["room_total"], 900)
		# a room type's own rule replaces the house-wide ones
		self.window("Early bird", 30, 5, room_type=self.std)
		self.assertAlmostEqual(self.quote(self.std, 70)["room_total"], 950)
		frappe.db.delete("Booking Window Discount", {"property": P})
		# stacks after the long-stay discount, never below the floor
		self.window("Early bird", 30, 10)
		frappe.get_doc({"doctype": "Long Stay Discount", "property": P, "min_nights": 2,
		                "discount_percent": 10}).insert()
		q = self.quote(self.std, 40, 2)
		self.assertAlmostEqual(q["room_total"], 1620)
		self.assertAlmostEqual(q["long_stay"]["amount"], 200)
		self.assertAlmostEqual(q["booking_window"]["amount"], 180)
		frappe.get_doc({"doctype": "Rate Guardrail", "property": P, "floor_price": 850,
		                "ceiling_price": 5000}).insert()
		self.assertAlmostEqual(self.quote(self.std, 40, 2)["room_total"], 1700)

	def test_booking_keeps_its_early_bird(self):
		from kamra import api

		self.window("Early bird", 30, 10)
		b = api.create_booking(property=P, room_type=self.std, check_in_date=d(40),
		                       check_out_date=d(42), guest_name="UT Early Bird")
		res = frappe.get_doc("Reservation", b["reservation"])
		self.assertAlmostEqual(sum(n.rate for n in res.night_rates), 1800)
		# twenty days later the stay is lengthened: still booked 40 days ahead
		frappe.db.set_value("Reservation", res.name, "creation", f"{TODAY} 09:00:00")
		with patch("kamra.pricing.nowdate", return_value=d(20)):
			res.reload()
			self.assertAlmostEqual(res.requote()["room_total"], 1800)
			self.assertIsNone(self.quote(self.std, 40, 2)["booking_window"])

	def test_bad_window_rule_is_refused(self):
		for rule, days, value in (("Early bird", 0, 10), ("Last minute", 3, 100), ("Early bird", 30, 0)):
			with self.subTest(rule=rule), self.assertRaises(frappe.ValidationError):
				self.window(rule, days, value)

	# -- the rate sheet ---------------------------------------------------------

	def export(self, days=3):
		rate_sheet.export_rate_sheet(P, d(1), days)
		ws = load_workbook(BytesIO(frappe.response.pop("filecontent"))).worksheets[0]
		return [list(r) for r in ws.iter_rows(values_only=True)]

	def test_sheet_round_trip_preview_and_apply(self):
		rows = self.export()
		self.assertEqual(rows[0][:6], ["Room type", "Room type name", "Date", "Selling rate", "Price", "Percent"])
		self.assertEqual(len(rows), 4)
		self.assertEqual(rate_sheet.apply_rate_sheet(P, rows)["changes"], [])
		rows[1][4] = 1500   # a price on night 1
		rows[2][5] = 10     # +10% on night 2
		rows[3][6] = 2      # min 2 nights on night 3
		rows[3][10] = "Yes"  # and stop-sell
		preview = rate_sheet.apply_rate_sheet(P, rows)
		self.assertEqual(preview["errors"], [])
		self.assertEqual([(c["row"], c["field"], c["to"]) for c in preview["changes"]],
		                 [(2, "Price", 1500), (3, "Percent", "10%"), (4, "Min nights", 2), (4, "Stop-sell", 1)])
		self.assertAlmostEqual(self.quote(self.std)["room_total"], 1000)  # a preview writes nothing
		self.assertTrue(rate_sheet.apply_rate_sheet(P, rows, dry_run=0)["applied"])
		self.assertEqual([n["rate"] for n in self.quote(self.std, 1, 2)["nightly"]], [1500, 1100])
		self.assertIn("closed for sale", pricing.stay_restriction_error(P, self.std, None, d(3), d(5)))
		# exported again it reads the same, and nothing changes
		again = self.export()
		self.assertEqual((again[1][4], again[2][5], again[3][6], again[3][10]), (1500, 10, 2, "Yes"))
		self.assertEqual(rate_sheet.apply_rate_sheet(P, again)["changes"], [])
		# blanks take the price and the restrictions away
		again[1][4] = again[3][6] = again[3][10] = None
		rate_sheet.apply_rate_sheet(P, again, dry_run=0)
		self.assertAlmostEqual(self.quote(self.std)["room_total"], 1000)
		self.assertFalse(frappe.db.exists("Rate Restriction", {"property": P}))

	def test_sheet_refuses_bad_rows_and_writes_nothing(self):
		frappe.get_doc({"doctype": "Rate Restriction", "property": P, "restriction_name": "UT Peak",
		                "start_date": d(1), "end_date": d(9), "min_nights": 3}).insert()
		rows = self.export(2)
		self.assertEqual(rows[1][6], 3)
		rows[1][6] = 1                       # looser than UT Peak
		rows[2][4], rows[2][5] = 900, 5      # a price and a percent
		rows.append(["NOPE", None, d(1), None, 100])
		rows.append(["STD", None, "not a date"])
		out = rate_sheet.apply_rate_sheet(P, rows, dry_run=0)
		self.assertFalse(out["applied"])
		self.assertEqual([e["row"] for e in out["errors"]], [2, 3, 4, 5])
		self.assertIn("UT Peak", out["errors"][0]["error"])
		self.assertFalse(frappe.db.exists("Season", {"property": P}))
		# stricter than UT Peak is fine, and kept on the night's own record
		rows = self.export(1)
		rows[1][6] = 5
		rate_sheet.apply_rate_sheet(P, rows, dry_run=0)
		self.assertEqual(frappe.db.get_value("Rate Restriction", {"restriction_name": ("like", "Sheet%")},
		                                     "min_nights"), 5)
