"""A changed price on a night already charged moves that night's levy with it.

The room line is corrected (or credited) by the rate-change policy; the night's
levy - a percentage of the room rate - has to follow, or the night's bill is not
the new price. Figures: 10% room tax, 10% levy taxed, both inside the shown
price, so 330 is 272.727273 + 27.272727 + 30."""

from __future__ import annotations

import frappe

from kamra import api, settings
from kamra import folio as folio_mod
from kamra.tests.audit_fixtures import (
	TODAY,
	AuditTestCase,
	d,
	ensure_user,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

PROP = "UT Night Levy"
FIN = "ut-nightlevy-fin@kamra.local"
CORRECT, CREDIT = "Correct back-dated rates", "Credit the difference"


class ChargedNightLevyTestCase(AuditTestCase):
	properties = (PROP,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP, country="Indonesia", currency="IDR", business_date=TODAY)
		self.rt = make_room_type(PROP, "STD", base_price=330)
		self.room = make_room(PROP, self.rt, "101")
		frappe.db.delete("Property Setting", {"property": PROP})
		settings.clear_cache(PROP)
		self.setup_levy()
		self.price(330)
		ensure_user(FIN, ["Finance"])
		if not frappe.db.exists("Cashier PIN", FIN):
			frappe.get_doc({"doctype": "Cashier PIN", "user": FIN, "pin": "1234",
			                "must_reset": 0}).insert(ignore_permissions=True)

	def tearDown(self):
		settings.clear_cache(PROP)
		super().tearDown()

	# -- helpers ------------------------------------------------------------

	def setup_levy(self, **values):
		frappe.db.set_value("Property", PROP, {
			"rates_include_tax": 1, "rates_include_levy": 1,
			"room_levy_basis": "Percent of room rate", "room_levy_percent": 10,
			"room_levy_amount": 0, "room_levy_taxable": 1, **values})
		frappe.clear_document_cache("Property", PROP)

	def price(self, value):
		frappe.db.set_value("Room Type", self.rt, "base_price", value)
		frappe.clear_document_cache("Room Type", self.rt)

	def policy(self, value):
		settings.write_kv(PROP, "charged_night_rate_change", value)
		settings.clear_cache(PROP)

	def stay(self, charged=1, nights=2, **fields):
		"""In house since `charged` days, those nights on the bill."""
		res = make_reservation(PROP, self.rt, d(-charged), d(nights - charged),
		                       status="Checked In", room=self.room,
		                       auto_price=1, **fields)
		for i in range(charged):
			folio_mod.post_room_night(res, d(i - charged))
		return res.name

	def reprice(self, name, value):
		"""The tariff changes and the stay is saved: corrected through the
		correction, credited by any re-price."""
		self.price(value)
		if settings.get_setting(PROP, "charged_night_rate_change") == CORRECT:
			api.correct_charged_nights(name, reason="Wrong tariff",
			                           supervisor=FIN, pin="1234")
			return
		doc = frappe.get_doc("Reservation", name)
		doc.rate_lock_key = None
		doc.save()

	def night(self, name, night):
		"""What the bills hold for one night, tax included."""
		n = folio_mod.charged_nights(name, 6)[night]
		return n["base"] + n["tax"] + n["levy_base"] + n["levy_tax"]

	def levies(self, name):
		return [round(a, 6) for a in frappe.get_all(
			"Folio Charge", filters={"reservation": name, "charge_type": "Room Levy"},
			order_by="creation asc, idx asc", pluck="amount")]

	def billed(self, name):
		return sum(frappe.get_all("Folio", filters={"reservation": name},
		                          pluck="grand_total"))

	def assert_nights_cost(self, name, price, nights=(d(-1),), places=2):
		for night in nights:
			self.assertAlmostEqual(self.night(name, night), price, places=places)

	def assert_booked_is_billed(self, name, total=None, places=2):
		folio_mod.post_remaining_nights(frappe.get_doc("Reservation", name))
		booked = float(frappe.db.get_value("Reservation", name, "amount_after_tax"))
		self.assertAlmostEqual(booked, self.billed(name), places=places)
		if total is not None:
			self.assertAlmostEqual(booked, total, places=places)

	def free_the_room(self):
		frappe.db.set_value("Reservation", {"property": PROP}, "status", "Checked Out")

	def split_levy(self, name, percent):
		"""Part of the charged night's levy moved to a second bill."""
		guest = frappe.db.get_value("Folio", {"reservation": name, "folio_type": "Guest"})
		extra = api.split_folio(name, "Extra")["folio"]
		api.split_folio_charge(guest, frappe.db.get_value("Folio Charge", {
			"parent": guest, "charge_type": "Room Levy"}), extra, percent=percent)
		return guest, extra

	def lines_on(self, folio):
		"""The levy lines of one bill, in the order posted."""
		return [round(a, 6) for a in frappe.get_all(
			"Folio Charge", filters={"parent": folio, "charge_type": "Room Levy"},
			order_by="creation asc, idx asc", pluck="amount")]

	def levy_by_bill(self, name):
		out = {}
		for r in frappe.get_all("Folio Charge", fields=["parent", "amount"],
		                        filters={"reservation": name, "charge_type": "Room Levy"}):
			out[r.parent] = round(out.get(r.parent, 0) + float(r.amount), 6)
		return out

	def levy_total(self, name):
		return folio_mod.charged_nights(name, 6)[d(-1)]["levy_base"]

	def void_levy(self, name, folio=None):
		filters = {"reservation": name, "charge_type": "Room Levy"}
		if folio:
			filters["parent"] = folio
		row = frappe.db.get_value("Folio Charge", filters, ["parent", "name"], as_dict=True)
		folio_mod.void_charge(row.parent, row.name, "Waived by the manager")

	def pay_off(self, folio):
		api.add_folio_payment(folio, "Cash", float(
			frappe.db.get_value("Folio", folio, "balance")))

	# -- the two policies ---------------------------------------------------

	def test_a_correction_up_bills_the_new_price(self):
		self.policy(CORRECT)
		name = self.stay()
		self.reprice(name, 360)
		self.assert_nights_cost(name, 360)
		self.assertEqual(self.levies(name), [27.272727, -27.272727, 29.752066])
		self.assert_booked_is_billed(name, 720)

	def test_a_correction_down_bills_the_new_price(self):
		self.policy(CORRECT)
		name = self.stay()
		self.reprice(name, 300)
		self.assert_nights_cost(name, 300)
		self.assert_booked_is_billed(name, 600)

	def test_a_credit_gives_back_the_whole_difference(self):
		self.policy(CREDIT)
		name = self.stay()
		before = self.billed(name)
		self.price(300)
		pv = api.amend_stay_preview(name, d(-1), d(2))
		self.assertAlmostEqual(pv["charged_nights"]["credit_total"], -30, places=2)
		api.amend_stay(name, d(-1), d(2), confirm_price=1)
		self.assertAlmostEqual(before - self.billed(name), 30, places=2)
		self.assertEqual(self.levies(name), [27.272727, -2.479339])
		self.assert_nights_cost(name, 300)
		self.assertAlmostEqual(pv["new_amount"], float(frappe.db.get_value(
			"Reservation", name, "amount_after_tax")), places=2)
		self.assert_booked_is_billed(name)

	def test_a_credit_never_raises_the_levy(self):
		self.policy(CREDIT)
		name = self.stay()
		self.reprice(name, 360)
		self.assert_nights_cost(name, 330)
		self.assertEqual(self.levies(name), [27.272727])
		self.assert_booked_is_billed(name, 690)

	def test_keeping_charged_nights_posts_no_levy_line(self):
		name = self.stay()
		self.reprice(name, 360)
		self.assert_nights_cost(name, 330)
		self.assertEqual(self.levies(name), [27.272727])
		self.assert_booked_is_billed(name, 690)

	def test_repeated_corrections(self):
		self.policy(CORRECT)
		name = self.stay(charged=2, nights=3)
		for value in (360, 300, 345):
			self.reprice(name, value)
			self.assert_nights_cost(name, value, (d(-2), d(-1)))
		self.assert_booked_is_billed(name, 1035)

	def test_repeated_credits(self):
		self.policy(CREDIT)
		name = self.stay()
		for value in (300, 270):
			self.reprice(name, value)
			self.assert_nights_cost(name, value)
		self.assert_booked_is_billed(name, 540)

	def test_the_dry_run_totals_the_change(self):
		self.policy(CORRECT)
		name = self.stay()
		self.price(360)
		dry = api.correct_charged_nights(name, dry_run=1)
		self.assertEqual(dry["lines"], 4)  # room and levy, out and in
		self.assertEqual(self.levies(name), [27.272727])

	# -- the levy settings --------------------------------------------------

	def test_levy_on_top_of_the_rate(self):
		self.policy(CORRECT)
		self.setup_levy(rates_include_tax=0, rates_include_levy=0)
		self.price(300)
		name = self.stay()
		self.reprice(name, 400)
		self.assert_nights_cost(name, 484)  # 400 + 40 levy + 44 tax
		self.assertEqual(self.levies(name), [30, -30, 40])
		self.assert_booked_is_billed(name, 968)

	def test_an_untaxed_levy(self):
		self.policy(CREDIT)
		self.setup_levy(room_levy_taxable=0)
		name = self.stay()  # 330 = 275 + 27.5 levy + 27.5 tax
		self.reprice(name, 300)
		self.assert_nights_cost(name, 300)
		self.assertFalse(frappe.get_all("Folio Charge", filters={
			"reservation": name, "charge_type": "Room Levy", "gst_rate": [">", 0]}))
		self.assert_booked_is_billed(name, 600)

	def test_a_fixed_levy_does_not_follow_the_rate(self):
		self.policy(CORRECT)
		self.setup_levy(room_levy_basis="Per person per night", room_levy_percent=0,
		                room_levy_amount=5, rates_include_levy=0)
		name = self.stay()
		self.reprice(name, 440)
		self.assertEqual(self.levies(name), [10])
		self.assert_booked_is_billed(name, 902)  # 440 + 10 + 1 tax, twice

	def test_an_exempt_stay_gets_no_levy(self):
		self.policy(CORRECT)
		name = self.stay(levy_exempt=1)
		self.reprice(name, 360)
		self.assertEqual(self.levies(name), [])
		self.assert_booked_is_billed(name)

	def test_exempting_after_a_correction_voids_the_levy_and_back(self):
		self.policy(CORRECT)
		name = self.stay()
		self.reprice(name, 360)
		api.set_levy_exempt(name, 1, reason="Diplomat")
		self.assertAlmostEqual(sum(self.levies(name)), 0, places=5)
		api.set_levy_exempt(name, 0, reason="Mistake")
		self.assert_nights_cost(name, 360)
		self.assert_booked_is_billed(name, 720)

	def test_a_night_corrected_from_free_takes_its_levy(self):
		self.policy(CORRECT)
		self.price(0)
		name = self.stay()
		self.reprice(name, 330)
		self.assert_nights_cost(name, 330)
		self.assert_booked_is_billed(name, 660)

	def test_a_levy_line_does_not_stand_for_the_business_dates_night(self):
		self.policy(CORRECT)
		name = self.stay(charged=1, nights=3)
		self.reprice(name, 360)  # its lines are dated today, before today posts
		folio_mod.post_room_night(frappe.get_doc("Reservation", name), TODAY)
		self.assert_nights_cost(name, 360, (d(-1), TODAY))

	# -- whose bill ---------------------------------------------------------

	def test_the_levy_correction_stays_on_the_company_bill(self):
		self.policy(CORRECT)
		name = self.stay(company=self.company())
		self.reprice(name, 360)
		folios = set(frappe.get_all("Folio Charge", filters={"reservation": name},
		                            pluck="parent"))
		self.assertEqual([frappe.db.get_value("Folio", f, "folio_type") for f in folios],
		                 ["Company"])
		self.assert_nights_cost(name, 360)

	def test_the_levy_correction_follows_a_moved_levy_line(self):
		self.policy(CORRECT)
		name = self.stay()
		guest = frappe.db.get_value("Folio", {"reservation": name, "folio_type": "Guest"})
		extra = api.split_folio(name, "Extra")["folio"]
		folio_mod.transfer_charges(guest, [frappe.db.get_value("Folio Charge", {
			"parent": guest, "charge_type": "Room Levy"})], extra)
		self.reprice(name, 360)
		self.assertAlmostEqual(float(frappe.db.get_value("Folio", extra, "grand_total")),
		                       29.752066 * 1.1, delta=0.5)  # IDR: whole bills
		self.assert_nights_cost(name, 360)

	def company(self, **fields):
		return frappe.get_doc({
			"doctype": "Corporate Account",
			"company_name": "UT Levy Co " + frappe.generate_hash(length=8),
			"credit_allowed": 1, **fields,
		}).insert(ignore_permissions=True).name

	def test_a_company_with_a_room_rule_takes_the_correction(self):
		self.policy(CORRECT)
		name = self.stay(company=self.company(
			billing_rules=[{"charge_type": "Room", "pay_by": "Company"}]))
		self.reprice(name, 360)
		self.assertEqual({frappe.db.get_value("Folio", r, "folio_type") for r in frappe.get_all(
			"Folio Charge", filters={"reservation": name}, pluck="parent")}, {"Company"})
		self.assert_nights_cost(name, 360)

	# -- a levy split between bills -----------------------------------------

	def test_a_correction_reverses_each_bills_share_of_a_split_levy(self):
		self.policy(CORRECT)
		name = self.stay()
		guest, extra = self.split_levy(name, 30)
		before = self.levy_by_bill(name)
		self.reprice(name, 360)
		# the small bill gives up exactly what it held, the new levy goes to
		# the bill that held the most
		self.assertEqual(self.lines_on(extra), [before[extra], -before[extra]])
		self.assertEqual(self.lines_on(guest),
		                 [before[guest], -before[guest], 29.752066])
		self.assert_nights_cost(name, 360)
		self.assert_booked_is_billed(name, 720)

	def test_a_credit_comes_off_each_bill_in_proportion(self):
		self.policy(CREDIT)
		name = self.stay()
		guest, extra = self.split_levy(name, 30)
		before = self.levy_by_bill(name)
		self.reprice(name, 300)
		after = self.levy_by_bill(name)
		for folio in (guest, extra):
			self.assertAlmostEqual(after[folio] / before[folio], 300 / 330, places=5)
		self.assert_nights_cost(name, 300)
		self.assert_booked_is_billed(name, 600)

	def test_a_split_levy_corrected_twice(self):
		self.policy(CORRECT)
		name = self.stay()
		_guest, extra = self.split_levy(name, 30)
		for value in (360, 300):
			self.reprice(name, value)
			self.assert_nights_cost(name, value)
		self.assertAlmostEqual(self.levy_by_bill(name)[extra], 0, places=5)
		self.assert_booked_is_billed(name, 600)

	# -- an invoiced levy bill ----------------------------------------------

	def test_an_invoiced_levy_bill_is_left_as_invoiced(self):
		self.policy(CORRECT)
		name = self.stay()
		guest, extra = self.split_levy(name, 30)
		before = self.levy_by_bill(name)
		self.pay_off(extra)
		folio_mod.close_folio(extra)
		invoiced = self.lines_on(extra)
		self.reprice(name, 360)
		self.assertEqual(self.lines_on(extra), invoiced)
		# its share is reversed on the open bill, with the rest
		self.assertEqual(self.lines_on(guest), [
			before[guest], -before[guest], -before[extra], 29.752066])
		self.assert_nights_cost(name, 360)
		self.assert_booked_is_billed(name, 720)

	# -- a night without a levy ---------------------------------------------

	def test_a_voided_levy_stays_voided(self):
		for policy, price in ((CORRECT, 360), (CREDIT, 300)):
			with self.subTest(policy=policy):
				self.free_the_room()
				self.price(330)
				self.policy(policy)
				name = self.stay()
				self.void_levy(name)
				self.reprice(name, price)
				self.assertAlmostEqual(sum(self.levies(name)), 0, places=5)
				self.assertEqual(len(self.levies(name)), 2)  # the levy and its void
				folio_mod.post_remaining_nights(frappe.get_doc("Reservation", name))
				self.assertAlmostEqual(float(frappe.db.get_value(
					"Reservation", name, "amount_after_tax")), self.billed(name), places=2)

	def test_a_night_charged_before_the_levy_gets_one_when_corrected(self):
		# only a void means "waived": a night that never had a levy takes it
		self.policy(CORRECT)
		self.setup_levy(room_levy_percent=0)
		name = self.stay()
		self.setup_levy()
		self.reprice(name, 360)
		self.assert_nights_cost(name, 360)
		self.assert_booked_is_billed(name, 720)

	def test_a_levy_posted_again_after_a_void_follows_the_correction(self):
		self.policy(CORRECT)
		name = self.stay()
		api.set_levy_exempt(name, 1, reason="Diplomat")  # voids the line
		api.set_levy_exempt(name, 0, reason="Mistake")  # posts it again
		self.reprice(name, 360)
		self.assert_nights_cost(name, 360)
		self.assert_booked_is_billed(name, 720)

	def test_a_half_voided_split_levy_keeps_half(self):
		self.policy(CORRECT)
		name = self.stay()
		_guest, extra = self.split_levy(name, 50)
		self.void_levy(name, extra)
		self.reprice(name, 360)
		self.assertAlmostEqual(self.levy_total(name), 29.752066 / 2, places=2)
		self.assert_booked_is_billed(name)

	# -- the percentage -------------------------------------------------------

	def test_a_correction_after_the_percentage_changed_bills_the_new_price(self):
		# the room is split out of the price at today's percentage, so the levy
		# has to be today's too
		self.policy(CORRECT)
		name = self.stay()
		self.setup_levy(room_levy_percent=12)
		self.reprice(name, 360)
		self.assert_nights_cost(name, 360)
		self.assert_booked_is_billed(name, 720)

	def test_a_credit_keeps_the_percentage_the_night_was_posted_at(self):
		self.policy(CREDIT)
		self.setup_levy(rates_include_tax=0, rates_include_levy=0)
		self.price(300)
		name = self.stay()
		self.setup_levy(rates_include_tax=0, rates_include_levy=0, room_levy_percent=12)
		self.reprice(name, 200)
		self.assertEqual(self.levies(name), [30, -10])

	# -- other currencies ---------------------------------------------------

	def test_a_split_levy_in_zero_two_and_three_decimal_currencies(self):
		for currency, old, new in (("JPY", 12000, 15000), ("USD", 99.99, 120.5),
		                           ("KWD", 30.125, 41.375)):
			for included in (1, 0):
				for policy in (CORRECT, CREDIT):
					with self.subTest(currency=currency, included=included, policy=policy):
						self.free_the_room()
						frappe.db.set_value("Property", PROP, "currency", currency)
						self.setup_levy(rates_include_tax=included, rates_include_levy=included)
						self.policy(policy)
						first, then = (old, new) if policy == CORRECT else (new, old)
						self.price(first)
						name = self.stay()
						guest, extra = self.split_levy(name, 30)
						before = self.levy_by_bill(name)
						self.reprice(name, then)
						after = self.levy_by_bill(name)
						if policy == CORRECT:
							self.assertAlmostEqual(after[extra], 0, places=5)
						else:
							self.assertAlmostEqual(after[extra] / before[extra],
							                       after[guest] / before[guest], places=2)
						folio_mod.post_remaining_nights(frappe.get_doc("Reservation", name))
						# on top, the levy is rounded a night at a time, to the currency's decimals
						self.assertAlmostEqual(float(frappe.db.get_value(
							"Reservation", name, "amount_after_tax")), self.billed(name), delta=0.01)

	def test_two_and_three_decimal_currencies(self):
		for currency, old, new, places in (("USD", 99.99, 120.5, 2),
		                                   ("KWD", 30.125, 41.375, 3)):
			for included in (1, 0):
				with self.subTest(currency=currency, included=included):
					frappe.db.set_value("Property", PROP, "currency", currency)
					self.setup_levy(rates_include_tax=included, rates_include_levy=included)
					self.policy(CORRECT)
					self.price(old)
					name = self.stay()
					self.reprice(name, new)
					# on top, the room is billed in cents and its levy in the currency's own
					# decimals, as the night audit posts them
					rate = round(new, 2)
					want = new if included else (rate + round(rate / 10, places)) * 1.1
					self.assert_nights_cost(name, want, places=places)
					self.assert_booked_is_billed(name, places=2)
					frappe.db.set_value("Reservation", name, "status", "Checked Out")
