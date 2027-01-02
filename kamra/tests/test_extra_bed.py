"""More guests than the room price covers can ask for an extra bed: housekeeping
gets one task for it on the arrival day, which follows the stay. The guests pay
the room type's extra adult / child price, on the nights still to come."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import patch

import frappe
from frappe.utils import flt

from kamra import api, checkin, extra_bed
from kamra.channel_manager import lock_channel_rates
from kamra.folio import post_remaining_nights, post_room_night
from kamra.tests.audit_fixtures import (
	PROP_A,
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
from kamra.tests.test_billing_approvals_split import set_setting


class ExtraBedCase(AuditTestCase):
	properties = (PROP_A,)
	PROP = {}

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger", "kamra.api")
		self.clock(f"{TODAY} 09:00:00")
		make_property(PROP_A, **{"business_date": TODAY, "checkin_time": "14:00:00", **self.PROP})
		self.rt = make_room_type(PROP_A, "XB", base_price=1000)
		frappe.db.set_value("Room Type", self.rt, {
			"base_occupancy": 2, "adults_capacity": 3, "children_capacity": 2,
			"max_total_occupants": 4, "extra_adult_price": 250})
		frappe.clear_document_cache("Room Type", self.rt)
		self.r1 = make_room(PROP_A, self.rt, "X01")
		self.r2 = make_room(PROP_A, self.rt, "X02")
		set_setting(PROP_A, "extra_guests_on_top", 1)  # off unless the hotel asks

	def clock(self, at: str):
		now = datetime.fromisoformat(at)
		self._stack.enter_context(patch("kamra.no_show.property_now", return_value=now))
		self._stack.enter_context(patch("kamra.extra_bed.now_datetime", return_value=now))

	def stay(self, first=TODAY, last=None, room="r1", status="Confirmed", beds=1, **kw):
		return make_reservation(PROP_A, self.rt, first, last or d(2), status=status,
		                        room=getattr(self, room) if room else None, adults=3, extra_beds=beds, **kw)

	def tasks(self, res, open_only=False):
		f = {"reservation": res.name, "task_type": "Extra Bed"}
		if open_only:
			f["status"] = ("in", ["Pending", "In Progress"])
		return frappe.get_all("Housekeeping Task", filters=f, order_by="creation asc, name asc",
		                      fields=["name", "room", "status", "extra_beds", "due_by", "priority"])

	def fresh(self, res):
		return frappe.get_doc("Reservation", res.name)

	def finish(self, task):
		doc = frappe.get_doc("Housekeeping Task", task.name)
		doc.status = "Done"
		doc.save()


class TestRequest(ExtraBedCase):
	def test_a_task_with_log_rows_never_blocks_the_cancellation(self):
		from kamra.savings import log_action
		res = self.stay()
		task = self.tasks(res)[0]
		log_action("assign_task", "Housekeeping Task", task.name, PROP_A, rationale="to Ana")
		api.cancel_reservation(res.name, "Guest request")
		self.assertEqual(self.tasks(res), [])

	def test_arrival_today_asks_once_and_rings_housekeeping(self):
		res = self.stay()
		one = self.tasks(res)
		self.assertEqual([(t.room, t.status, t.extra_beds) for t in one], [(self.r1, "Pending", 1)])
		self.assertEqual(str(one[0].due_by), f"{TODAY} 14:00:00")
		res = self.fresh(res)
		res.save()
		extra_bed.sync(res)
		self.assertEqual(len(self.tasks(res)), 1)
		self.assertTrue(frappe.db.exists("Kamra Notification", {
			"module": "housekeeping", "subject": "Extra bed - Room X01"}))
		self.assertIn(one[0].name, [t["name"] for t in api.hk_queue(PROP_A)["tasks"]])

	def test_guest_without_a_bed_asks_for_nothing(self):
		self.assertEqual(self.tasks(self.stay(beds=0)), [])

	def test_later_arrival_waits_for_its_day(self):
		res = self.stay(first=d(1), last=d(3))
		self.assertEqual(self.tasks(res), [])
		self.clock(f"{d(1)} 00:10:00")
		extra_bed.request_todays_beds()
		extra_bed.request_todays_beds()
		self.assertEqual(len(self.tasks(res)), 1)

	def test_no_room_yet_tells_once_then_asks_when_chosen(self):
		res = self.stay(room=None)
		self.assertEqual(self.tasks(res), [])
		extra_bed.request_todays_beds()
		extra_bed.request_todays_beds()
		self.assertEqual(frappe.db.count("Kamra Notification", {
			"module": "housekeeping", "reference_name": res.name}), 1)
		res = self.fresh(res)
		res.room = self.r2
		res.save()
		self.assertEqual([t.room for t in self.tasks(res)], [self.r2])

	def test_the_request_follows_a_room_change(self):
		res = self.stay()
		first = self.tasks(res)[0].name
		api.hk_claim_task(first)
		api.move_reservation(res.name, self.r2)
		self.assertEqual([(t.name, t.room, t.status) for t in self.tasks(res)], [(first, self.r2, "Pending")])
		self.assertFalse(frappe.db.get_value("Housekeeping Task", first, "assigned_to_user"))

	def test_a_bed_already_brought_is_asked_again_for_the_new_room(self):
		res = self.stay(status="Checked In")
		self.finish(self.tasks(res)[0])
		extra_bed.sync(self.fresh(res))
		self.assertEqual(len(self.tasks(res)), 1)
		api.move_reservation(res.name, self.r2, reason="UT")
		self.assertEqual([t.room for t in self.tasks(res, True)], [self.r2])

	def test_cancelled_booking_drops_it(self):
		res = self.stay()
		self.assertEqual(len(self.tasks(res)), 1)
		api.cancel_reservation(res.name, reason="UT")
		self.assertEqual(self.tasks(res), [])

	def test_moved_to_a_later_date_drops_it(self):
		res = self.stay()
		self.assertEqual(len(self.tasks(res)), 1)
		api.amend_stay(res.name, d(2), d(4), confirm_price=1)
		self.assertEqual(self.tasks(res), [])

	def test_done_leaves_the_rooms_cleaning_status(self):
		res = self.stay()
		frappe.db.set_value("Room", self.r1, "housekeeping_status", "Dirty")
		self.finish(self.tasks(res)[0])
		self.assertEqual(frappe.db.get_value("Room", self.r1, "housekeeping_status"), "Dirty")

	def test_it_never_hides_the_clean_on_the_board(self):
		self.stay()
		frappe.get_doc({"doctype": "Housekeeping Task", "property": PROP_A, "room": self.r1,
		                "task_type": "Checkout Clean"}).insert()
		row = next(r for r in api.room_board(PROP_A)["rooms"] if r["name"] == self.r1)
		self.assertEqual(row["task"]["type"], "Checkout Clean")


class TestAtCheckIn(ExtraBedCase):
	def test_uses_the_bookings_request(self):
		res = self.stay(status="Checked In")
		checkin.log_checkin_requests(res.name, ["extra_bed"])
		self.assertEqual(len(self.tasks(res)), 1)
		self.assertFalse(frappe.db.exists("Service Ticket", {"reservation": res.name}))

	def test_asked_only_at_check_in(self):
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), room=self.r1)
		user = ensure_user("ut.bed.night@test.local", ["Night Auditor"])
		frappe.set_user(user)  # nosemgrep: frappe-setuser -- acting as the persona
		try:
			checkin.log_checkin_requests(res.name, ["extra_bed"])
			checkin.log_checkin_requests(res.name, ["extra_bed"])
		finally:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- restore
		self.assertEqual(len(self.tasks(res)), 1)

	def test_walk_in_asks_too(self):
		out = api.walk_in(PROP_A, self.rt, self.r1, d(1), "UT Walk Bed", phone="+91 90000 77011",
		                  adults=3, extra_beds=1, defer_check_in=1)
		self.assertEqual(len(self.tasks(frappe._dict(name=out["reservation"]))), 1)


	def test_each_room_of_a_group_asks_for_its_own(self):
		out = api.create_group_booking(PROP_A, "UT Beds", TODAY, d(1), [
			{"room_type": self.rt, "room": self.r1, "adults": 3, "extra_beds": 1},
			{"room_type": self.rt, "room": self.r2, "adults": 2}], "UT Group Bed", phone="+91 90000 77012")
		self.assertEqual(out["skipped"], [])
		self.assertEqual([len(self.tasks(frappe._dict(name=r))) for r in out["created"]], [1, 0])


class TestSavedBooking(ExtraBedCase):
	EXTRA = 250  # what the guest pays for it a night, before anything on top

	def plain(self, first=TODAY, last=None, **kw):
		return make_reservation(PROP_A, self.rt, first, last or d(3), room=self.r1,
		                        **{"auto_price": 1, "adults": 2, **kw})

	def change(self, res, adults=3, children=0, beds=1):
		seen = extra_bed.guests_preview(res.name, adults, children)
		out = extra_bed.set_guests(res.name, adults, children, beds, seen["new_amount"])
		self.assertAlmostEqual(out["amount_after_tax"], seen["new_amount"], places=2)
		return seen

	def bill(self, res):
		post_remaining_nights(self.fresh(res))
		return frappe.get_all("Folio Charge", filters={"reservation": res.name}, order_by="posting_date",
		                      fields=["name", "parent", "amount", "gst_rate", "charge_type", "posting_date",
		                              "description", "extra_bed", "levy_link"])

	def assert_bill_is_the_total(self, res):
		rows = self.bill(res)
		self.assertAlmostEqual(sum(flt(r.amount) * (1 + flt(r.gst_rate) / 100) for r in rows),
		                       flt(self.fresh(res).amount_after_tax), delta=1.01)
		return self.nights(rows)

	def nights(self, rows):
		"""One row per night: what the room and the bed's own line come to."""
		out = {}
		for r in rows:
			if r.charge_type == "Room":
				n = out.setdefault(str(r.posting_date), frappe._dict(amount=0.0, bed=0.0, lines=0))
				n.amount += flt(r.amount)
				n.bed += flt(r.amount) if r.extra_bed else 0
				n.lines += 1
		return list(out.values())

	def shown(self, r):
		return round(flt(r.amount) * (1 + flt(r.gst_rate) / 100), 2)

	def test_before_arrival_every_night_pays_and_the_bed_has_its_own_line(self):
		res = self.plain()
		seen = self.change(res)
		self.assertGreaterEqual(seen["difference"], 3 * self.EXTRA - 1.01)
		self.assertEqual(len(self.tasks(res)), 1)
		api.check_in(res.name)
		rows = self.assert_bill_is_the_total(res)
		self.assertTrue(all(r.lines == 2 and 0 < r.bed < r.amount for r in rows), rows)
		self.assertFalse(frappe.db.exists("Folio Charge", {
			"reservation": res.name, "charge_type": "Extra Guests"}))

	def test_no_bed_costs_the_same_and_tells_nobody(self):
		one = self.change(self.plain(), beds=1)["new_amount"]
		res = self.plain(first=d(5), last=d(8))
		self.assertAlmostEqual(self.change(res, beds=0)["new_amount"], one, places=2)
		self.assertEqual(self.tasks(res), [])
		self.assertFalse([r for r in self.bill(res) if r.extra_bed or "xtra bed" in r.description])

	def test_the_same_price_as_a_new_booking_for_three(self):
		res = self.plain()
		self.change(res)
		new = self.plain(first=d(5), last=d(8), adults=3)
		self.assertAlmostEqual(flt(self.fresh(res).amount_after_tax),
		                       flt(self.fresh(new).amount_after_tax), delta=0.02)

	def test_a_child_pays_the_child_price(self):
		res = self.plain()
		self.assertEqual(self.change(res, 2, 1)["difference"], 0)  # the room type asks nothing
		self.assertEqual(len(self.tasks(res)), 1)

	def in_house(self, **kw):
		"""Two nights gone by, two to come."""
		res = self.plain(first=d(-2), last=d(2), status="Checked In", **kw)
		for n in (d(-2), d(-1)):
			post_room_night(self.fresh(res), n)
		return res

	def meal_plan(self, adult=100, child=40):
		name = frappe.db.get_value("Meal Plan", {"property": PROP_A, "code": "CP"})
		if name:
			frappe.db.set_value("Meal Plan", name, {
				"price_per_adult": adult, "price_per_child": child})
			return name
		return frappe.get_doc({
			"doctype": "Meal Plan", "property": PROP_A, "code": "CP",
			"label": "Breakfast", "price_per_adult": adult,
			"price_per_child": child}).insert(ignore_permissions=True).name

	def meal_nights(self, res):
		rows = frappe.get_all("Folio Charge", filters={"reservation": res.name},
		                      fields=["amount", "charge_type", "posting_date"])
		return {str(r.posting_date): flt(r.amount) for r in rows
		        if r.charge_type == "Meal Plan"}

	def locked_meals(self, res):
		return [flt(r.meal_amount) for r in sorted(
			self.fresh(res).night_rates, key=lambda r: str(r.stay_date))]

	def assert_meals(self, got, want):
		self.assertEqual(len(got), len(want))
		for a, b in zip(got, want, strict=True):
			self.assertAlmostEqual(a, b, places=5)

	def test_added_mid_stay_only_open_nights_pay(self):
		res = self.in_house()
		before = [flt(r.rate) for r in self.fresh(res).night_rates]
		self.assertEqual(self.change(res)["kept_nights"], 2)
		rows = self.assert_bill_is_the_total(res)
		self.assertEqual([flt(r.amount) > b + 1 for r, b in zip(rows, before, strict=True)],
		                 [False, False, True, True])
		self.assertEqual([r.bed > 0 for r in rows], [False, False, True, True])

	def test_a_guest_change_keeps_meals_already_on_the_bill(self):
		mp = self.meal_plan()
		res = self.in_house(meal_plan=mp)
		held = self.locked_meals(res)
		two = held[0]
		self.assertGreater(two, 0)
		self.assert_meals(held, [two] * 4)
		self.assertEqual(self.change(res)["kept_nights"], 2)
		three = two * 3 / 2
		self.assert_meals(self.locked_meals(res), [two, two, three, three])
		posted = self.meal_nights(res)
		self.assertAlmostEqual(posted[d(-2)], two, places=5)
		self.assertAlmostEqual(posted[d(-1)], two, places=5)
		self.assertEqual(set(posted), {d(-2), d(-1)})
		self.assert_bill_is_the_total(res)
		posted = self.meal_nights(res)
		for night, amount in ((d(-2), two), (d(-1), two), (d(0), three), (d(1), three)):
			self.assertAlmostEqual(posted[night], amount, places=5)

	def test_an_ota_guest_change_keeps_meals_already_on_the_bill(self):
		mp = self.meal_plan()
		res = self.in_house(meal_plan=mp)
		two = self.locked_meals(res)[0]
		frappe.db.set_value("Reservation", res.name, "auto_price", 0)
		self.change(res)
		three = two * 3 / 2
		self.assert_meals(self.locked_meals(res), [two, two, three, three])
		self.assert_bill_is_the_total(res)
		posted = self.meal_nights(res)
		for night, amount in ((d(-2), two), (d(-1), two), (d(0), three), (d(1), three)):
			self.assertAlmostEqual(posted[night], amount, places=5)

	def ota(self, total, **kw):
		"""Sold by a channel at one total, breakfast inside it: the channel's own
		lock leaves no meal of its own on the nights."""
		res = self.fresh(self.plain(**{"meal_plan": self.meal_plan(), **kw}))
		res.auto_price = 0
		res.amount_after_tax = total
		lock_channel_rates(res, total)
		res.save()
		self.assert_meals(self.locked_meals(res), [0, 0, 0])
		return res

	def test_an_ota_total_with_meals_inside_adds_only_the_new_guests_meal(self):
		bare = self.plain(first=d(5), last=d(8))
		frappe.db.set_value("Reservation", bare.name, "auto_price", 0)
		bed = self.change(bare)["difference"]
		two = self.plain(first=d(10), last=d(13), meal_plan=self.meal_plan())
		one = self.locked_meals(two)[0] / 2
		meals = flt(self.fresh(two).amount_after_tax) - flt(self.fresh(
			self.plain(first=d(15), last=d(18))).amount_after_tax)
		res = self.ota(6000)
		self.assertAlmostEqual(self.change(res)["difference"], bed + meals / 2, delta=0.05)
		self.assert_meals(self.locked_meals(res), [one] * 3)
		self.change(res, 2, 0, 0)  # a mistake taken back: the channel's total again
		self.assertAlmostEqual(flt(self.fresh(res).amount_after_tax), 6000, delta=0.05)
		self.change(res)
		api.check_in(res.name)
		self.assert_bill_is_the_total(res)

	def test_a_guest_leaving_an_ota_total_never_raises_it(self):
		res = self.ota(6000, adults=3)
		self.assertLess(self.change(res, 2, 0, 0)["difference"], 0)
		self.assert_meals(self.locked_meals(res), [0, 0, 0])
		api.check_in(res.name)
		self.assert_bill_is_the_total(res)

	def test_a_meal_at_two_tax_rates_still_comes_to_the_total(self):
		mp = self.meal_plan()
		frappe.db.set_value("Meal Plan", mp, "tax_split",
		                    '[{"share":70,"rate":5},{"share":30,"rate":18}]')
		frappe.clear_document_cache("Meal Plan", mp)
		for change in ((3, 0, 1), (1, 0, 0)):
			for whole in (False, True):
				with self.subTest(change=change, whole=whole):
					res = self.in_house(meal_plan=mp)
					if whole:
						frappe.db.set_value("Reservation", res.name, "auto_price", 0)
					self.change(res, *change)
					self.bill(res)
					folio = frappe.get_doc("Folio", guest_folio(res.name))
					self.assertAlmostEqual(sum(flt(c.total) for c in folio.charges),
					                       flt(self.fresh(res).amount_after_tax), delta=0.06)
					frappe.db.set_value("Reservation", res.name, "status", "Checked Out")

	def test_taken_off_mid_stay_keeps_the_billed_nights(self):
		res = self.in_house(adults=3, extra_beds=1)
		self.assertEqual(len(self.tasks(res)), 1)
		self.assertLess(self.change(res, 2, 0, 0)["difference"], 0)
		self.assertEqual(self.tasks(res), [])
		rows = self.assert_bill_is_the_total(res)
		self.assertGreater(flt(rows[0].amount), flt(rows[-1].amount) + 1)

	def test_the_room_keeps_its_booked_price(self):
		res = self.plain()
		booked = [flt(r.rate) for r in self.fresh(res).night_rates]
		frappe.db.set_value("Room Type", self.rt, "base_price", 1400)
		frappe.clear_document_cache("Room Type", self.rt)
		self.change(res)
		more = [flt(r.rate) - b for r, b in zip(self.fresh(res).night_rates, booked, strict=True)]
		self.assertTrue(all(0 < m <= self.EXTRA + 0.01 for m in more), more)
		self.change(res, 2, 0, 0)
		for r, b in zip(self.fresh(res).night_rates, booked, strict=True):
			self.assertAlmostEqual(flt(r.rate), b, places=2)
		api.check_in(res.name)
		self.assert_bill_is_the_total(res)

	def test_an_ota_total_gets_the_extra_guest_on_top(self):
		res = self.plain()
		frappe.db.set_value("Reservation", res.name, "auto_price", 0)
		seen = self.change(res)
		self.assertGreaterEqual(seen["difference"], 3 * self.EXTRA - 1.01)
		api.check_in(res.name)
		self.assert_bill_is_the_total(res)

	def test_a_typed_night_price_gets_it_on_top_too(self):
		res = self.plain()
		typed = [{"date": TODAY, "price": 1500}]
		api.set_stay_prices(res.name, typed, api.stay_prices_preview(res.name, typed)["new_amount"])
		self.assertGreaterEqual(self.change(res)["difference"], 3 * self.EXTRA - 1.01)
		api.check_in(res.name)
		self.assert_bill_is_the_total(res)

	def test_only_the_bed_changes_nothing_in_the_price(self):
		res = self.plain(adults=3)
		self.assertEqual(self.change(res, 3, 0, 1)["difference"], 0)
		self.assertEqual(len(self.tasks(res)), 1)

	def test_refusals(self):
		res = self.plain()
		for args, say in (((4, 0, 0), "adults"), ((3, 2, 0), "above what it sleeps"), ((0, 0, 0), "at least one adult"),
		                  ((2, -1, 0), "zero or more"), ((2, 0, 1), "more extra beds"), ((3, 0, 1), "")):
			with self.assertRaisesRegex(frappe.ValidationError, say):
				extra_bed.set_guests(res.name, *args)  # the last: no total shown
		self.assertEqual(self.tasks(res), [])


	# ── the bed's own lines ──────────────────────────────────────────────────

	def three(self, **kw):
		res = self.plain(adults=3, extra_beds=1, status="Checked In", **kw)
		return res

	def bed_lines(self, rows):
		return ([r for r in rows if r.extra_bed and r.charge_type == "Room"],
		        [r for r in rows if r.extra_bed and r.charge_type == "Room Levy"])

	def test_the_room_line_is_what_two_guests_pay(self):
		two = self.nights(self.bill(self.plain(first=d(5), last=d(8))))
		rows = self.bill(self.three())
		for n, plain in zip(self.nights(rows), two, strict=True):
			self.assertAlmostEqual(n.amount - n.bed, plain.amount, places=2)
		beds, levies = self.bed_lines(rows)
		self.assertTrue(beds[0].description.startswith("Extra bed · Room"))
		pct = flt(self.PROP.get("room_levy_percent"))
		self.assertEqual(len(levies), len(beds) if pct else 0)
		for bed, levy in zip(beds, levies):
			self.assertAlmostEqual(flt(levy.amount), flt(bed.amount) * pct / 100, delta=0.011)
			self.assertEqual(levy.levy_link, bed.levy_link)
		if self.PROP.get("rates_include_levy"):  # to the guest the bed costs the price set
			self.assertAlmostEqual(self.shown(beds[0]) + self.shown(levies[0]), self.EXTRA, places=1)

	def test_a_later_price_change_leaves_a_booked_split_alone(self):
		res = self.three()
		booked = [flt(r.extra_guest_rate) for r in self.fresh(res).night_rates]
		frappe.db.set_value("Room Type", self.rt, "extra_adult_price", 400)
		frappe.clear_document_cache("Room Type", self.rt)
		self.assertEqual([round(flt(r.amount), 2) for r in self.bed_lines(self.bill(res))[0]],
		                 [round(b, 2) for b in booked])

	def test_an_ota_total_is_split_but_never_changed(self):
		res = self.three()
		frappe.db.set_value("Reservation Night Rate", {"parent": res.name}, "extra_guest_rate", 0)
		rows = self.assert_bill_is_the_total(res)
		self.assertTrue(all(r.bed > 0 for r in rows), rows)

	def test_a_free_bed_is_only_a_note(self):
		res = self.plain(children=1, extra_beds=1, status="Checked In")
		rows = self.bill(res)
		self.assertFalse([r for r in rows if r.extra_bed])
		self.assertTrue(all(r.description.endswith(" · extra bed") for r in rows if r.charge_type == "Room"))

	def test_posting_again_adds_nothing(self):
		res = self.three()
		self.assertEqual(len(self.bill(res)), len(self.bill(res)))

	def test_voiding_the_bed_takes_its_levy_and_stays_off(self):
		from kamra.folio import void_charge
		res = self.three()
		rows = self.bill(res)
		bed = self.bed_lines(rows)[0][0]
		void_charge(bed.parent, bed.name, "not used")
		left = self.bill(res)
		self.assertAlmostEqual(sum(flt(r.amount) for r in left if r.extra_bed and r.posting_date == bed.posting_date), 0, places=4)
		self.assertEqual(sum(1 for r in left if r.charge_type == "Room" and flt(r.amount) > 0),
		                 sum(1 for r in rows if r.charge_type == "Room"))

	def test_voiding_the_room_posts_only_the_room_again(self):
		from kamra.folio import void_charge
		res = self.three()
		rows = self.bill(res)
		room = next(r for r in rows if r.charge_type == "Room" and not r.extra_bed)
		void_charge(room.parent, room.name, "wrong")
		self.assertAlmostEqual(sum(flt(r.amount) for r in self.bill(res)),
		                       sum(flt(r.amount) for r in rows), places=4)

	def test_an_exemption_taken_away_brings_the_whole_levy_back(self):
		from kamra.folio import post_missing_levy
		if not self.PROP.get("room_levy_percent"):
			return
		res = self.three(levy_exempt=1)
		rows = self.bill(res)
		self.assertFalse([r for r in rows if r.charge_type == "Room Levy"])
		doc = self.fresh(res)
		doc.levy_exempt = 0
		post_missing_levy(doc)
		rows = self.bill(res)
		room = sum(flt(r.amount) for r in rows if r.charge_type == "Room")
		self.assertAlmostEqual(sum(flt(r.amount) for r in rows if r.charge_type == "Room Levy"),
		                       room * 0.1, delta=0.05)

	def test_each_levy_sits_under_its_own_line(self):
		res = self.three(meal_plan=None)
		self.bill(res)
		rows = [(r.charge_type, int(r.extra_bed or 0)) for r in frappe.get_doc("Folio", guest_folio(res.name)).charges]
		night = [("Room", 0), ("Room Levy", 0), ("Room", 1), ("Room Levy", 1)]
		if not self.PROP.get("room_levy_percent"):
			night = [("Room", 0), ("Room", 1)]
		self.assertEqual(rows, night * 3)

	# ── a price for the room, typed or agreed: the extra guest pays on top ──

	def total(self, res):
		return flt(self.fresh(res).amount_after_tax)

	def type_price(self, res, price, days=(TODAY,)):
		typed = [{"date": n, "price": price} for n in days]
		seen = api.stay_prices_preview(res.name, typed)
		api.set_stay_prices(res.name, typed, seen["new_amount"])
		self.assertAlmostEqual(self.total(res), seen["new_amount"], places=2)

	def one_night(self, adults, price=None, **kw):
		"""The total of a new one-night booking, and what the desk was quoted."""
		if price:
			kw["night_prices"] = [{"date": d(5), "price": price}]
		quoted = api.get_quote(PROP_A, self.rt, d(5), d(6), adults, 0, **kw)["amount_after_tax"]
		res = api.create_booking(
			property=PROP_A, guest_name="UT Bed", room_type=self.rt, check_in_date=d(5),
			check_out_date=d(6), adults=adults, room=self.r1, **kw)
		res = res.get("reservation") or res["name"]
		total = self.total(frappe._dict(name=res))
		self.assertAlmostEqual(total, quoted, places=2)
		frappe.db.set_value("Reservation", res, "status", "Cancelled")
		return total

	def test_new_booking_typed_price_plus_extra_guest(self):
		extra = self.one_night(3) - self.one_night(2)
		self.assertGreaterEqual(extra, self.EXTRA - 0.01)
		self.assertAlmostEqual(self.one_night(3, 330), self.one_night(2, 330) + extra, delta=0.02)
		if self.PROP.get("rates_include_levy"):
			self.assertAlmostEqual(self.one_night(3, 330), 330 + 250, delta=0.01)

	def test_typed_then_party_or_party_then_typed(self):
		nights = (TODAY, d(1), d(2))
		one, other = self.plain(), self.plain(first=d(5), last=d(8))
		self.type_price(one, 330, nights)
		two = self.total(one)
		self.change(one)
		self.change(other)
		self.type_price(other, 330, (d(5), d(6), d(7)))
		self.assertAlmostEqual(self.total(one), self.total(other), delta=0.02)
		self.assertGreaterEqual(self.total(one) - two, 3 * self.EXTRA - 0.02)
		self.assertEqual([flt(r.hand_price) for r in self.fresh(one).night_rates], [330] * 3)
		self.change(one, 2, 0, 0)
		self.assertAlmostEqual(self.total(one), two, places=2)
		self.change(one)
		api.check_in(one.name)
		rows = self.assert_bill_is_the_total(one)
		self.assertTrue(all(r.lines == 2 and r.bed > 0 for r in rows), rows)

	def test_an_agreed_rate_gets_it_on_top(self):
		later = self.plain(agreed_rate=350)
		before = self.total(later)
		self.change(later)
		start = self.three(first=d(5), last=d(8), agreed_rate=350)
		self.assertAlmostEqual(self.total(later), self.total(start), delta=0.02)
		self.assertGreaterEqual(self.total(later) - before, 3 * self.EXTRA - 0.02)
		rows = self.assert_bill_is_the_total(start)
		self.assertTrue(all(r.lines == 2 and r.bed > 0 for r in rows), rows)

	def test_the_price_boxes_show_the_room_alone(self):
		from kamra.rates import rate_options
		two = [n["rate"] for n in rate_options(PROP_A, self.rt, TODAY, d(3), 2)["nights"]]
		three = rate_options(PROP_A, self.rt, TODAY, d(3), 3)["nights"]
		self.assertEqual([n["room_rate"] for n in three], two)
		self.assertEqual({n["extra_typed"] for n in three}, {250})
		self.assertEqual([round(n["room_rate"] + n["extra"], 2) for n in three], [n["rate"] for n in three])
		res = self.plain(adults=3)
		seen = api.stay_rates(res.name)["nights"]
		for n, rate in zip(seen, two, strict=True):
			self.assertAlmostEqual(n["price"], rate, delta=0.02)
			self.assertAlmostEqual(n["rate"], rate, places=2)
			self.assertAlmostEqual(n["extra"], 250, delta=0.02)
		# saving the figure in the box back changes nothing
		same = [{"date": n["date"], "price": n["price"]} for n in seen]
		self.assertEqual(api.stay_prices_preview(res.name, same)["difference"], 0)

	def test_off_a_typed_or_agreed_price_covers_everyone(self):
		set_setting(PROP_A, "extra_guests_on_top", 0)
		nights = [{"date": n, "price": 900} for n in (TODAY, d(1), d(2))]
		two, three = (api.get_quote(PROP_A, self.rt, TODAY, d(3), n, 0, night_prices=nights) for n in (2, 3))
		self.assertEqual(two["amount_after_tax"], three["amount_after_tax"])
		self.assertFalse([n for n in three["nightly"] if n.get("extra_guest_rate")])
		typed = self.plain(adults=2)
		self.type_price(typed, 900, (TODAY, d(1), d(2)))
		before = self.total(typed)
		self.assertAlmostEqual(self.change(typed)["difference"], 0, places=2)
		self.assertAlmostEqual(self.total(typed), before, places=2)
		self.assertEqual(self.fresh(typed).extra_guest_on_top, 0)
		agreed = self.plain(first=d(5), last=d(8), agreed_rate=900)
		self.assertAlmostEqual(self.change(agreed)["difference"], 0, places=2)
		# the rate card itself still charges the extra guest
		card = self.plain(first=d(10), last=d(13))
		self.assertGreater(self.change(card)["difference"], 0)
		api.check_in(typed.name)
		self.assert_bill_is_the_total(typed)

	def sold_before(self, res):
		frappe.db.set_value("Reservation", res.name, "extra_guest_on_top", 0)
		doc = self.fresh(res)
		doc.apply_quote(doc.requote(), doc.rate_lock_key_for(doc.quote_inputs()))
		doc.db_update()
		doc.update_children()
		return flt(doc.amount_after_tax)

	def test_a_booking_sold_before_keeps_its_total(self):
		typed = self.plain(adults=3)
		self.type_price(typed, 900, (TODAY, d(1), d(2)))
		agreed = self.plain(first=d(5), last=d(8), adults=3, agreed_rate=900)
		for res in (typed, agreed):
			now = self.total(res)
			old = self.sold_before(res)
			self.assertLess(old, now - 700)
			doc = self.fresh(res)
			doc.special_requests = "late"
			doc.save()
			self.assertAlmostEqual(self.total(res), old, places=2)
			self.assertEqual(self.fresh(res).extra_guest_on_top, 0)
		# one night typed again: only that night moves, and it is the room's price
		old = self.total(typed)
		self.assertEqual([n["price"] for n in api.stay_rates(typed.name)["nights"]], [650] * 3)
		self.type_price(typed, 750)
		self.assertEqual([flt(r.hand_price) for r in self.fresh(typed).night_rates], [750, 650, 650])
		self.assertAlmostEqual((self.total(typed) - old) / old, 100 / 2700, places=3)

	def test_a_booking_sold_before_with_two_follows_the_new_rule(self):
		res = self.plain(agreed_rate=350)
		old = self.total(res)
		frappe.db.set_value("Reservation", res.name, "extra_guest_on_top", 0)
		self.assertGreaterEqual(self.change(res)["difference"], 3 * self.EXTRA - 0.02)
		self.change(res, 2, 0, 0)
		self.assertAlmostEqual(self.total(res), old, places=2)

	def test_the_hotel_chooses_whether_it_starts_ticked(self):
		from kamra.settings import save_settings
		res = self.plain()
		seen = lambda: (extra_bed.state(self.fresh(res))["ticked"],  # noqa: E731
		                api.booking_options(PROP_A)["property"]["extra_bed_ticked"])
		self.assertEqual(seen(), (1, 1))
		save_settings(PROP_A, "front-desk", {"extra_bed_ticked": 0})
		self.assertEqual(seen(), (0, 0))
		save_settings(PROP_A, "front-desk", {"extra_bed_ticked": 1})
		self.assertEqual(seen(), (1, 1))

	def test_whoever_pays_the_room_pays_the_bed(self):
		company = frappe.get_doc({
			"doctype": "Corporate Account", "property": PROP_A, "company_name": "UT Bed Co",
			"billing_rules": [{"charge_type": t, "pay_by": "Company"} for t in ("Room",)],
		}).insert(ignore_permissions=True).name
		rows = self.bill(self.three(company=company))
		self.assertEqual({r.parent for r in rows}, {rows[0].parent})
		self.assertEqual(frappe.db.get_value("Folio", rows[0].parent, "folio_type"), "Company")
		self.assertTrue(self.bed_lines(rows)[0])

	def test_a_voucher_still_comes_to_the_booked_total(self):
		code = frappe.get_doc({"doctype": "Discount Voucher", "property": PROP_A, "voucher_code": "UTBED10",
		                "discount_type": "Percent", "value": 10}).insert(ignore_permissions=True).name
		res = self.three(voucher=code)
		self.bill(res)
		folio = frappe.get_doc("Folio", guest_folio(res.name))
		self.assertGreater(flt(self.fresh(res).discount_amount), 0)
		self.assertAlmostEqual(flt(folio.grand_total), flt(self.fresh(res).amount_after_tax), delta=1.01)

	def test_the_bill_screen_and_room_nights(self):
		res = self.three()
		self.bill(res)
		out = api.folio_invoice(guest_folio(res.name))
		heads = {h["head"]: h for h in out["summary_by_head"]}
		self.assertEqual((heads["Room"]["lines"], heads["Extra bed"]["lines"]), (3, 3))
		self.assertEqual(sum(1 for r in out["lines"] if r["extra_bed"] and r["charge_type"] == "Room"), 3)
		from kamra.reports import _day_stats
		day = _day_stats(PROP_A, TODAY, 2)
		self.assertEqual(day["rooms_sold"], 1)
		self.assertAlmostEqual(flt(day["room_revenue"]), self.nights(self.bill(res))[0].amount, delta=0.6)


class TestSavedBookingLevyInside(TestSavedBooking):
	"""Tax and a taxed % levy inside every price."""
	PROP = {"rates_include_tax": 1, "rates_include_levy": 1, "room_levy_percent": 10,
	        "room_levy_taxable": 1, "levy_room_only": 0}

	def test_the_guest_pays_exactly_the_price_set(self):
		self.assertAlmostEqual(self.change(self.plain())["difference"], 750, delta=1.01)


class CurrencyBase:
	"""A typed room price and the extra guest's price add up to the smallest unit
	the currency keeps, in the quote, on the booking and on the bill."""
	currency: str
	typed: float
	extra: float
	digits: int

	def setUp(self):
		self.PROP = {"currency": self.currency, "rates_include_tax": 1}
		super().setUp()
		frappe.db.set_value("Room Type", self.rt, "extra_adult_price", self.extra)
		frappe.clear_document_cache("Room Type", self.rt)

	def test_typed_price_and_extra_guest_add_up_exactly(self):
		nights = [{"date": n, "price": self.typed} for n in (TODAY, d(1))]
		want = round(2 * (self.typed + self.extra), self.digits)
		quoted = api.get_quote(PROP_A, self.rt, TODAY, d(2), 3, 0, night_prices=nights)
		self.assertAlmostEqual(quoted["amount_after_tax"], want, places=6)
		name = api.create_booking(
			property=PROP_A, guest_name="UT Bed", room_type=self.rt, check_in_date=TODAY,
			check_out_date=d(2), adults=3, room=self.r1, night_prices=nights,
			stay_details={"extra_beds": 1})["reservation"]
		self.assertAlmostEqual(flt(frappe.db.get_value("Reservation", name, "amount_after_tax")), want, places=6)
		api.check_in(name)
		post_remaining_nights(frappe.get_doc("Reservation", name))
		out = api.folio_invoice(guest_folio(name))
		beds = [r for r in out["lines"] if r["extra_bed"]]
		self.assertEqual(len(beds), 2)
		self.assertAlmostEqual(sum(flt(r["total"]) for r in beds), 2 * self.extra, places=self.digits)
		self.assertAlmostEqual(sum(flt(r["total"]) for r in out["lines"]), want, places=self.digits)


class TestCurrencyUGX(CurrencyBase, ExtraBedCase):
	currency, typed, extra, digits = "UGX", 330001, 125001, 0


class TestCurrencyUSD(CurrencyBase, ExtraBedCase):
	currency, typed, extra, digits = "USD", 99.99, 24.95, 2


class TestCurrencyKWD(CurrencyBase, ExtraBedCase):
	currency, typed, extra, digits = "KWD", 33.33, 7.255, 3


del ExtraBedCase
