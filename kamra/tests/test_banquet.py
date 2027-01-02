"""Banquet management: the rules a function is priced, sold and settled by.

The eval harness proves the whole app hangs together; these are the unit
tests for this module alone - one behaviour per test, named for the rule
it defends, so a failure says what broke rather than that something did.
"""

import re
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra import banquet as bq
from kamra import inventory
from kamra.tests.fixtures import PROPERTY, build, enquiry


class BanquetTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- controlled user context switch; target user is validated and scope-limited in this flow
		frappe.local.lang = frappe.local.lang or "en"
		self.f = build()

	def tearDown(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- controlled user context switch; target user is validated and scope-limited in this flow

	def sheet(self, fn):
		return frappe.get_doc("Venue Booking", fn)


# ══ selling the hall ═════════════════════════════════════════════════════

class TestEnquiry(BanquetTestCase):
	def test_enquiry_opens_with_the_halls_rack_rental_on_it(self):
		fn = enquiry(self.f)
		doc = self.sheet(fn)
		self.assertEqual(doc.status, "Enquiry")
		rental = next(r for r in doc.items if r.item_type == "Venue Rental")
		self.assertEqual(rental.rate, 50000)
		self.assertEqual(doc.venue_rental, 50000)

	def test_an_enquiry_is_diarised_so_it_cannot_go_quiet(self):
		fn = enquiry(self.f, follow_up_days=3)
		self.assertEqual(self.sheet(fn).follow_up_date,
		                 frappe.utils.getdate(add_days(nowdate(), 3)))

	def test_a_customer_needs_a_name(self):
		with self.assertRaises(frappe.ValidationError):
			enquiry(self.f, customer_name="  ")


class TestSessions(BanquetTestCase):
	def test_a_session_sets_the_clock(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"session": "Morning"})
		doc = self.sheet(fn)
		self.assertEqual(str(doc.start_time), "7:00:00")
		self.assertEqual(doc.billable_hours, 5)

	def test_explicit_hours_are_kept_as_custom_hours(self):
		# regression: a Select with no default silently took its FIRST
		# option, rewriting 19:00-23:00 into a morning function
		doc = self.sheet(enquiry(self.f))
		self.assertEqual(doc.session, "Custom Hours")
		self.assertEqual(str(doc.start_time), "19:00:00")

	def test_custom_hours_must_state_its_hours(self):
		doc = self.sheet(enquiry(self.f))
		doc.session = "Custom Hours"
		doc.start_time = doc.end_time = None
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)

	def test_a_reception_running_past_midnight_is_five_hours_not_minus_19(self):
		doc = self.sheet(enquiry(self.f, start_time="20:00", end_time="01:00"))
		self.assertEqual(doc.billable_hours, 5)


class TestHallConflicts(BanquetTestCase):
	def test_a_confirmed_function_owns_the_hall(self):
		day = add_days(nowdate(), 200)
		bq.set_status(enquiry(self.f, event_date=day), "Confirmed")
		clash = enquiry(self.f, event_date=day, customer_name="Second")
		with self.assertRaises(frappe.ValidationError):
			bq.set_status(clash, "Confirmed")

	def test_a_tentative_hold_can_be_sold_over(self):
		day = add_days(nowdate(), 201)
		bq.set_status(enquiry(self.f, event_date=day), "Tentative")
		other = enquiry(self.f, event_date=day, customer_name="Real business")
		bq.set_status(other, "Confirmed")
		self.assertEqual(self.sheet(other).status, "Confirmed")

	def test_a_hall_takes_a_morning_and_an_evening_function(self):
		day = add_days(nowdate(), 202)
		bq.set_status(enquiry(self.f, event_date=day), "Confirmed")
		morning = enquiry(self.f, event_date=day, customer_name="Conference",
		                  start_time="09:00", end_time="13:00")
		bq.set_status(morning, "Confirmed")
		self.assertEqual(self.sheet(morning).status, "Confirmed")

	def test_availability_reports_the_clash_it_refused(self):
		day = add_days(nowdate(), 203)
		bq.set_status(enquiry(self.f, event_date=day), "Confirmed")
		out = bq.venue_availability(PROPERTY, day, start_time="19:00",
		                            end_time="23:00")
		hall = next(v for v in out["venues"] if v["name"] == self.f["hall"])
		self.assertFalse(hall["available"])
		self.assertTrue(hall["conflicts"])


class TestPipeline(BanquetTestCase):
	def test_a_function_cannot_skip_the_work(self):
		fn = enquiry(self.f)
		with self.assertRaises(frappe.ValidationError):
			bq.set_status(fn, "Completed")

	def test_losing_business_requires_saying_why(self):
		fn = enquiry(self.f)
		with self.assertRaises(frappe.ValidationError):
			bq.set_status(fn, "Lost")
		bq.set_status(fn, "Lost", reason="Went elsewhere on price")
		self.assertTrue(self.sheet(fn).lost_reason)


# ══ what it costs the customer ═══════════════════════════════════════════

class TestPricing(BanquetTestCase):
	def test_menus_bill_the_guarantee_not_the_hope(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 180})
		bq.add_menu(fn, self.f["menu"])
		line = next(r for r in self.sheet(fn).items if r.item_type == "Menu")
		self.assertEqual(line.qty, 180)

	def test_more_people_than_guaranteed_are_billed_too(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 180, "pax_actual": 210})
		self.assertEqual(self.sheet(fn).billable_pax, 210)

	def test_a_package_floor_bills_its_minimum(self):
		fn = enquiry(self.f, attendees=40)
		bq.update_function(fn, {"pax_guaranteed": 40})
		bq.add_menu(fn, self.f["menu"])
		line = next(r for r in self.sheet(fn).items if r.item_type == "Menu")
		self.assertEqual(line.qty, 100)          # the menu's min_pax

	def test_a_complimentary_line_is_free_but_never_disappears(self):
		fn = enquiry(self.f)
		bq.add_service(fn, self.f["podium"])     # free by catalogue default
		doc = self.sheet(fn)
		line = next(r for r in doc.items if r.service_item == self.f["podium"])
		self.assertFalse(line.chargeable)
		self.assertEqual(line.amount, 0)
		self.assertEqual(doc.non_chargeable_value, 2000)
		pack = bq.banquet_document(fn, "pack_list")["pack"]
		names = [i["item_name"] for g in pack["groups"] for i in g["items"]]
		self.assertIn("Test Podium", names)

	def test_a_discount_spreads_pro_rata_and_each_line_keeps_its_own_tax(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])          # 120,000 food @ 5%
		bq.add_service(fn, self.f["led"])        # 40,000 AV @ 18%
		doc = self.sheet(fn)                     # + 50,000 hall @ 18%
		self.assertEqual(doc.subtotal, 210000)

		bq.negotiate(fn, discount_amount=21000)  # 10% off the whole quote
		doc.reload()
		self.assertEqual(doc.taxable_amount, 189000)
		food = next(r for r in doc.items if r.item_type == "Menu")
		self.assertEqual(food.gst_rate, 5)
		self.assertAlmostEqual(food.net_amount, 108000, places=2)
		self.assertAlmostEqual(
			doc.tax_amount, 45000 * .18 + 108000 * .05 + 36000 * .18, places=2)

	def test_a_discount_bigger_than_the_quote_is_a_mistake(self):
		fn = enquiry(self.f)
		bq.add_menu(fn, self.f["menu"])
		with self.assertRaises(frappe.ValidationError):
			bq.negotiate(fn, discount_amount=9_000_000)

	def test_service_charge_rides_the_food_not_the_hall(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])          # 120,000
		bq.add_service(fn, self.f["led"])        # 40,000 - not chargeable base
		bq.update_function(fn, {"service_charge_percent": 10})
		self.assertEqual(self.sheet(fn).service_charge, 12000)

	def test_every_price_move_is_recorded(self):
		fn = enquiry(self.f)
		bq.add_menu(fn, self.f["menu"])
		bq.generate_quote(fn)
		moved = bq.negotiate(fn, venue_rental=40000, note="Matched a rival")
		self.assertLess(moved["now"], moved["was"])
		doc = self.sheet(fn)
		self.assertEqual(doc.venue_rental, 40000)
		self.assertEqual(doc.venue_rental_list, 50000)
		self.assertTrue(doc.revisions)

	def test_tax_inclusive_venue_menu_and_service(self):
		# Tax-inclusive catalogue prices: quoted gross stays put, taxable
		# amount and GST are backed out of each line.
		hall, menu, led = self.f["hall"], self.f["menu"], self.f["led"]
		frappe.db.set_value("Venue", hall,
		                    {"base_price": 59000, "rates_include_tax": 1})
		frappe.db.set_value("Banquet Menu", menu,
		                    {"rate_per_pax": 1050, "rates_include_tax": 1})
		frappe.db.set_value("Banquet Service Item", led,
		                    {"rate": 11800, "rates_include_tax": 1})
		self.addCleanup(frappe.db.set_value, "Venue", hall,
		                {"base_price": 50000, "rates_include_tax": 0})
		self.addCleanup(frappe.db.set_value, "Banquet Menu", menu,
		                {"rate_per_pax": 1200, "rates_include_tax": 0})
		self.addCleanup(frappe.db.set_value, "Banquet Service Item", led,
		                {"rate": 40000, "rates_include_tax": 0})

		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, menu)
		bq.add_service(fn, led)
		doc = self.sheet(fn)
		# 59,000 hall (50,000 + 9,000) + 105,000 food (100,000 + 5,000)
		# + 11,800 AV (10,000 + 1,800)
		self.assertAlmostEqual(doc.subtotal, 175800, places=2)
		self.assertAlmostEqual(doc.taxable_amount, 160000, places=2)
		self.assertAlmostEqual(doc.tax_amount, 15800, places=2)
		self.assertAlmostEqual(doc.grand_total, 175800, places=2)

	def test_a_tax_exempt_customer_pays_an_inclusive_price_without_its_tax(self):
		# the 11,800 holds 1,800 of tax this customer does not pay: the line
		# is 10,000, not 11,800 with the tax relabelled as price
		led = self.f["led"]
		frappe.db.set_value("Banquet Service Item", led,
		                    {"rate": 11800, "rates_include_tax": 1})
		self.addCleanup(frappe.db.set_value, "Banquet Service Item", led,
		                {"rate": 40000, "rates_include_tax": 0})
		fn = enquiry(self.f)
		bq.add_service(fn, led)
		doc = self.sheet(fn)
		line = next(r for r in doc.items if r.service_item == led)
		line.tax_exempt = 1
		doc.save(ignore_permissions=True)
		doc = self.sheet(fn)
		line = next(r for r in doc.items if r.service_item == led)
		self.assertAlmostEqual(line.net_amount, 10000, places=2)
		self.assertEqual(line.gst_amount, 0)
		self.assertAlmostEqual(line.total, 10000, places=2)
		# the hall (50,000 + 9,000, tax on top) is untouched
		self.assertAlmostEqual(doc.taxable_amount, 60000, places=2)
		self.assertAlmostEqual(doc.tax_amount, 9000, places=2)
		self.assertAlmostEqual(doc.grand_total, 69000, places=2)

	def test_a_line_typed_at_the_desk_is_priced_as_the_hall_is(self):
		hall = self.f["hall"]
		fn = enquiry(self.f)
		bq.add_supplementary(fn, "Extra bar round", qty=1, rate=1180)
		frappe.db.set_value("Venue", hall, "rates_include_tax", 1)
		self.addCleanup(frappe.db.set_value, "Venue", hall, "rates_include_tax", 0)
		bq.add_supplementary(fn, "Second cake", qty=1, rate=1180)
		rows = {r.item_name: r for r in self.sheet(fn).items if r.is_supplementary}
		self.assertEqual(rows["Extra bar round"].rates_include_tax, 0)
		self.assertGreater(rows["Extra bar round"].total, 1180)   # tax on top
		self.assertEqual(rows["Second cake"].rates_include_tax, 1)
		self.assertAlmostEqual(rows["Second cake"].total, 1180, places=2)


# ══ what it costs the hotel ══════════════════════════════════════════════

class TestCostAndMargin(BanquetTestCase):
	def test_a_dish_costs_what_its_recipe_costs(self):
		out = bq.save_dish(PROPERTY, "Test Dal", course_type="Main Course",
		                   recipe=[{"ingredient": self.f["onion"], "qty": 0.5}])
		self.assertEqual(out["cost_per_portion"], 20)   # 0.5kg x 40

	def test_a_price_rise_re_costs_every_dish(self):
		frappe.db.set_value("Ingredient", self.f["onion"], "cost_per_unit", 60)
		bq.recost_dishes(PROPERTY)
		self.assertEqual(frappe.db.get_value(
			"Banquet Dish", self.f["veg"], "cost_per_portion"), 12)   # 0.2 x 60

	def test_a_service_carries_its_buy_price_onto_the_line(self):
		# regression: the sell price was copied and the cost forgotten, so
		# every hired LED wall read as 100% margin
		fn = enquiry(self.f)
		bq.add_service(fn, self.f["led"])
		line = next(r for r in self.sheet(fn).items
		            if r.service_item == self.f["led"])
		self.assertEqual(line.cost_rate, 25000)
		self.assertEqual(line.cost_amount, 25000)

	def test_a_menu_costs_its_default_dishes_before_anyone_chooses(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])
		self.assertEqual(self.sheet(fn).food_cost, 800)   # 8/pax x 100

	def test_margin_is_revenue_less_what_it_actually_cost(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])
		bq.add_service(fn, self.f["led"])
		doc = self.sheet(fn)
		self.assertEqual(doc.food_cost, 800)       # 8/pax x 100 pax
		# the LED wall's buy price, plus what opening the hall costs
		self.assertEqual(doc.service_cost, 30000)
		self.assertEqual(doc.total_cost, 30800)
		self.assertAlmostEqual(doc.gross_margin,
		                       doc.taxable_amount - doc.net_cost, places=2)

	def test_a_five_percent_supply_cannot_claim_the_input_credit(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])          # billed at 5%
		doc = self.sheet(fn)
		self.assertFalse(doc.itc_eligible)
		self.assertEqual(doc.net_cost, doc.total_cost)

	def test_the_same_food_at_eighteen_percent_can(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])
		doc = self.sheet(fn)
		for r in doc.items:
			if r.item_type == "Menu":
				r.gst_rate = 18
		doc.save(ignore_permissions=True)
		self.assertTrue(doc.itc_eligible)
		self.assertLess(doc.net_cost, doc.total_cost)


class TestMenuComposition(BanquetTestCase):
	def test_a_course_offers_its_dishes(self):
		fn = enquiry(self.f)
		bq.add_menu(fn, self.f["menu"])
		courses = bq.menu_choices(fn, self.f["menu"])["courses"]
		self.assertEqual(courses[0]["choice_of"], 1)
		self.assertEqual(len(courses[0]["options"]), 2)

	def test_choosing_re_costs_the_line_and_prices_the_upgrade(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])
		out = bq.compose_menu(fn, self.f["menu"], [{
			"course": "Starters", "dish": self.f["nonveg"],
			"supplement_per_pax": 150, "note": "less spicy"}])
		self.assertEqual(out["cost_per_pax"], 30)
		self.assertEqual(out["supplement_per_pax"], 150)

		doc = self.sheet(fn)
		# an upgrade is a price change and belongs on the quote as one
		upgrade = next(r for r in doc.items
		               if (r.notes or "").startswith("supplement:"))
		self.assertEqual(upgrade.rate, 150)
		self.assertEqual(upgrade.qty, 100)

	def test_the_card_prints_what_they_chose_not_the_catalogue(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])
		bq.compose_menu(fn, self.f["menu"],
		                [{"course": "Starters", "dish": self.f["nonveg"]}])
		served = bq.menu_card(fn)["menus"][0]
		self.assertTrue(served["chosen"])
		self.assertIn("Test Tikka", served["courses"][0]["dishes"])


class TestKitchen(BanquetTestCase):
	def test_the_indent_explodes_the_picks_into_ingredients(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 200})
		bq.add_menu(fn, self.f["menu"])
		bq.compose_menu(fn, self.f["menu"],
		                [{"course": "Starters", "dish": self.f["veg"]}])
		ind = bq.kitchen_indent(fn)
		onion = next(r for r in ind["ingredients"]
		             if r["ingredient"] == self.f["onion"])
		self.assertEqual(onion["required"], 40)   # 0.2kg x 1 portion x 200
		self.assertEqual(onion["cost"], 1600)

	def test_the_chefs_get_it_split_by_section(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 200})
		bq.add_menu(fn, self.f["menu"])
		bq.compose_menu(fn, self.f["menu"],
		                [{"course": "Starters", "dish": self.f["veg"]}])
		tandoor = next(k for k in bq.kitchen_indent(fn)["by_kitchen"]
		               if k["kitchen"] == "Tandoor")
		self.assertEqual(tandoor["dishes"][0]["portions"], 200)

	def test_no_menu_chosen_means_nothing_to_tell_the_kitchen(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])
		with self.assertRaises(frappe.ValidationError):
			bq.kitchen_indent(fn)



class TestIssuingTheIndent(BanquetTestCase):
	"""200 guests of the veg starter need 40 kg of onion."""

	def setUp(self):
		super().setUp()
		# issuing commits for itself; keep this class's rows rollable
		commits = patch.object(frappe.local.db, "commit")
		commits.start()
		self.addCleanup(commits.stop)
		self.store = self.new_store()
		self.fn = enquiry(self.f)
		bq.update_function(self.fn, {"pax_guaranteed": 200})
		bq.add_menu(self.fn, self.f["menu"])
		bq.compose_menu(self.fn, self.f["menu"],
		                [{"course": "Starters", "dish": self.f["veg"]}])
		bq.set_status(self.fn, "Confirmed")

	def new_store(self) -> str:
		return frappe.get_doc({
			"doctype": "POS Outlet", "property": PROPERTY,
			"outlet_name": f"Issue Store {frappe.generate_hash(length=6)}",
			"outlet_type": "Restaurant", "gst_rate": 5,
		}).insert(ignore_permissions=True).name

	def taken(self) -> list:
		"""(outlet, quantity) of every movement this function made, in order."""
		return [(m.outlet, m.qty_change) for m in frappe.get_all(
			"Ingredient Ledger Entry", filters={"reference_name": self.fn},
			fields=["outlet", "qty_change"], order_by="creation asc")]

	def onion(self) -> tuple:
		row = next(r for r in bq.kitchen_indent(self.fn)["ingredients"]
		           if r["ingredient"] == self.f["onion"])
		return row["required"], row["issued"], row["to_issue"]

	def test_issuing_the_indent_takes_the_stock_off_the_shelf(self):
		inventory.receive_stock(PROPERTY, self.store,
		                        [{"ingredient": self.f["onion"], "qty": 50}])

		out = bq.issue_indent(self.fn, self.store)

		self.assertEqual(out["issued"], 1)
		moves = frappe.get_all(
			"Ingredient Ledger Entry",
			filters={"outlet": self.store, "reference_name": self.fn},
			fields=["reason", "qty_change", "balance_after", "reference_doctype"])
		self.assertEqual(
			[(m.reason, m.qty_change, m.balance_after, m.reference_doctype) for m in moves],
			[("Consumed", -40, 10, "Venue Booking")])

	def test_named_rows_take_no_ingredient_of_another_property(self):
		other = "UT Indent Other Hotel"
		if not frappe.db.exists("Property", other):
			frappe.get_doc({"doctype": "Property", "property_name": other}).insert(
				ignore_permissions=True)
		theirs = frappe.get_doc({
			"doctype": "Ingredient", "property": other, "ingredient_name": "UT Their Saffron",
			"uom": "g", "cost_per_unit": 5000}).insert(ignore_permissions=True).name
		with self.assertRaisesRegex(frappe.ValidationError, "another property"):
			bq.issue_indent(self.fn, self.store, [{"ingredient": theirs, "qty": 1}])
		self.assertEqual(self.taken(), [])

	def test_a_second_issue_takes_nothing(self):
		bq.issue_indent(self.fn, self.store)

		again = bq.issue_indent(self.fn, self.store)

		self.assertEqual(again["issued"], 0)
		self.assertEqual(self.taken(), [(self.store, -40)])

	def test_what_one_outlet_issued_is_not_taken_again_from_another(self):
		bq.issue_indent(self.fn, self.store)

		bq.issue_indent(self.fn, self.new_store())

		self.assertEqual(self.taken(), [(self.store, -40)])

	def test_a_bigger_headcount_takes_only_the_difference(self):
		bq.issue_indent(self.fn, self.store)
		bq.update_function(self.fn, {"pax_guaranteed": 250})
		self.assertEqual(self.onion(), (50, 40, 10))

		bq.issue_indent(self.fn, self.store)

		self.assertEqual(self.taken(), [(self.store, -40), (self.store, -10)])

	def test_a_smaller_headcount_puts_nothing_back(self):
		bq.issue_indent(self.fn, self.store)
		bq.update_function(self.fn, {"pax_guaranteed": 150})
		self.assertEqual(self.onion(), (30, 40, 0))

		out = bq.issue_indent(self.fn, self.store)

		self.assertEqual(out["issued"], 0)
		self.assertEqual(self.taken(), [(self.store, -40)])

	def test_nothing_is_short_once_it_has_been_issued(self):
		bq.issue_indent(self.fn, self.store)

		ind = bq.kitchen_indent(self.fn)

		self.assertEqual(
			([r["short_by"] for r in ind["ingredients"]], ind["shortfall_lines"]),
			([0], 0))

	def test_rows_named_by_the_caller_are_issued_as_given_and_counted(self):
		bq.issue_indent(self.fn, self.store,
		                rows=[{"ingredient": self.f["onion"], "qty": 15}])
		self.assertEqual(self.onion(), (40, 15, 25))

		bq.issue_indent(self.fn, self.store)

		self.assertEqual(self.taken(), [(self.store, -15), (self.store, -25)])

	def test_stock_rows_are_taken_in_the_kitchens_lock_order(self):
		# a KOT locks its ingredients sorted by name; an issue that took them
		# in another order could deadlock against it
		both = sorted([self.f["onion"], self.f["chicken"]])

		with patch.object(inventory, "_apply_move", return_value=0) as move:
			bq.issue_indent(self.fn, self.store, rows=[
				{"ingredient": name, "qty": 1} for name in reversed(both)])

		self.assertEqual([c.args[2] for c in move.call_args_list], both)

	def test_an_issue_that_lands_while_this_one_waits_is_counted(self):
		# a second connection can't see this test's rows, so the overlap is
		# played in order: the other issue runs right after this one takes the
		# lock - where it would land if it committed while this one waited
		real_lock = bq._lock_function
		state = {"done": False}

		def other_issue_lands_first(name):
			real_lock(name)
			if not state["done"]:
				state["done"] = True
				bq.issue_indent(self.fn, self.store)

		with patch.object(bq, "_lock_function", other_issue_lands_first):
			out = bq.issue_indent(self.fn, self.store)

		self.assertEqual(out["issued"], 0)
		self.assertEqual(self.taken(), [(self.store, -40)])

	def test_an_outlet_at_another_property_is_refused(self):
		other = frappe.get_doc({
			"doctype": "Property",
			"property_name": "TEST Other Issue Hotel " + frappe.generate_hash(length=6),
		}).insert(ignore_permissions=True).name
		foreign = frappe.get_doc({
			"doctype": "POS Outlet", "property": other,
			"outlet_name": f"Foreign Store {frappe.generate_hash(length=6)}",
			"outlet_type": "Restaurant", "gst_rate": 5,
		}).insert(ignore_permissions=True).name

		with self.assertRaises(frappe.ValidationError) as caught:
			bq.issue_indent(self.fn, foreign)

		self.assertIn("That outlet is not at this property.", str(caught.exception))
		self.assertEqual(self.taken(), [])

	def shelf(self, outlet: str) -> tuple:
		"""(onion on hand, onion short, short lines) as the sheet would ask."""
		# frappe.call, as the browser's request does: arguments by name
		ind = frappe.call("kamra.banquet.kitchen_indent",
		                  function=self.fn, outlet=outlet)
		row = next(r for r in ind["ingredients"]
		           if r["ingredient"] == self.f["onion"])
		return row["on_hand"], row["short_by"], ind["shortfall_lines"]

	def test_on_hand_and_short_are_the_chosen_outlets(self):
		empty = self.new_store()
		inventory.receive_stock(PROPERTY, self.store,
		                        [{"ingredient": self.f["onion"], "qty": 100}])

		self.assertEqual(self.shelf(self.store), (100, 0, 0))
		self.assertEqual(self.shelf(empty), (0, 40, 1))

	def test_without_an_outlet_every_shelf_is_counted(self):
		for store in (self.store, self.new_store()):
			inventory.receive_stock(PROPERTY, store,
			                        [{"ingredient": self.f["onion"], "qty": 7}])
		everywhere = sum(frappe.get_all(
			"Ingredient Stock", filters={"ingredient": self.f["onion"]},
			pluck="qty_on_hand"))

		row = next(r for r in bq.kitchen_indent(self.fn)["ingredients"]
		           if r["ingredient"] == self.f["onion"])

		self.assertEqual(row["on_hand"], round(everywhere, 3))

	def test_the_indent_refuses_another_propertys_outlet(self):
		other = frappe.get_doc({
			"doctype": "Property",
			"property_name": "TEST Other Shelf Hotel " + frappe.generate_hash(length=6),
		}).insert(ignore_permissions=True).name
		foreign = frappe.get_doc({
			"doctype": "POS Outlet", "property": other,
			"outlet_name": f"Foreign Shelf {frappe.generate_hash(length=6)}",
			"outlet_type": "Restaurant", "gst_rate": 5,
		}).insert(ignore_permissions=True).name

		with self.assertRaises(frappe.ValidationError) as caught:
			self.shelf(foreign)

		self.assertIn("That outlet is not at this property.", str(caught.exception))


# ══ the night, and the money ═════════════════════════════════════════════

class TestTheNight(BanquetTestCase):
	def _sold(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])
		bq.set_status(fn, "Confirmed")
		return fn

	def test_the_bill_follows_what_was_served(self):
		fn = self._sold()
		quoted = self.sheet(fn).grand_total
		line = next(r for r in self.sheet(fn).items if r.item_type == "Menu")
		bq.record_consumption(fn, {line.name: 118}, pax_actual=118)
		doc = self.sheet(fn)
		self.assertGreater(doc.grand_total, quoted)
		served = next(r for r in doc.items if r.name == line.name)
		self.assertEqual(served.amount, 118 * 1200)
		self.assertEqual(served.cost_amount, 118 * 8)

	def test_the_bar_running_on_bills_on_top(self):
		fn = self._sold()
		bq.add_supplementary(fn, "Extra bar round", qty=2, rate=6000,
		                     item_type="Alcohol", cost_rate=3500,
		                     is_alcohol=1)
		econ = bq.function_economics(fn)
		self.assertGreater(econ["revenue"]["supplementary"], 0)
		self.assertTrue(any(x["is_supplementary"] for x in econ["lines"]))

	def test_a_deposit_is_held_money_not_payment(self):
		fn = self._sold()
		total = self.sheet(fn).grand_total
		bq.record_receipt(fn, 25000, kind="Security Deposit", mode="Cash")
		doc = self.sheet(fn)
		self.assertEqual(doc.advance_received, 0)
		self.assertEqual(doc.deposit_held, 25000)
		self.assertEqual(doc.balance_due, total)

	def test_an_advance_does_pay_the_bill_down(self):
		fn = self._sold()
		total = self.sheet(fn).grand_total
		bq.record_receipt(fn, 50000, kind="Advance", mode="UPI")
		doc = self.sheet(fn)
		self.assertEqual(doc.advance_received, 50000)
		self.assertEqual(doc.balance_due, total - 50000)

	def test_terms_stated_as_a_percentage_follow_the_quote(self):
		fn = self._sold()
		bq.default_payment_terms(fn, advance_percent=25, interim_percent=50)
		doc = self.sheet(fn)
		self.assertEqual(len(doc.payment_terms), 3)
		self.assertAlmostEqual(doc.payment_terms[0].amount,
		                       doc.grand_total * .25, places=2)


class TestCloseOut(BanquetTestCase):
	def _held(self, deposit=20000):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])
		bq.set_status(fn, "Confirmed")
		bq.record_receipt(fn, deposit, kind="Security Deposit", mode="Cash")
		return fn

	def test_a_deduction_needs_a_reason(self):
		with self.assertRaises(frappe.ValidationError):
			bq.close_out(self._held(), damage_amount=3000)

	def test_you_cannot_keep_more_than_you_hold(self):
		with self.assertRaises(frappe.ValidationError):
			bq.close_out(self._held(), damage_amount=99000,
			             damage_note="everything")

	def test_typed_notes_reach_the_activity_log(self):
		from kamra import banquet_ops as ops
		fn = self._held()

		def logged(action):
			return " | ".join(r or "" for r in frappe.get_all(
				"Agent Action Log", filters={"action_type": action, "reference_name": fn}, pluck="rationale"))

		bq.generate_quote(fn, note="Second version for the bride")
		self.assertIn("Second version for the bride", logged("banquet_quote"))
		bq.negotiate(fn, discount_amount=1000, note="Matched a rival")
		self.assertIn("Matched a rival", logged("banquet_negotiate"))
		bq.set_payment_terms(fn, [{"milestone": "Advance", "percent": 50}], note="Rest after the event")
		self.assertIn("Rest after the event", logged("venue_booking_changed"))
		with patch("kamra.banquet_ops._staff_alert"):
			ops.schedule_tasting(fn, f"{add_days(nowdate(), 5)} 15:00:00", chef="Administrator",
			                     notes="Try the fish", email_guest=0)
		self.assertIn("Try the fish", logged("banquet_tasting"))
		bq.close_out(fn, damage_amount=3000, damage_note="Two chairs")
		self.assertIn("Damage: Two chairs", logged("banquet_close_out"))

	def test_damage_comes_off_the_deposit_and_the_rest_goes_back(self):
		fn = self._held()
		out = bq.close_out(fn, damage_amount=3000, damage_note="Two chairs",
		                   pax_actual=118)
		self.assertEqual(out["refunded"], 17000)
		doc = self.sheet(fn)
		self.assertEqual(doc.status, "Completed")
		self.assertEqual(doc.deposit_held, 0)
		self.assertEqual(doc.pax_actual, 118)

	def test_the_damage_kept_becomes_revenue(self):
		fn = self._held()
		bq.close_out(fn, damage_amount=3000, damage_note="Two chairs")
		recovery = next(r for r in self.sheet(fn).items
		                if r.notes == "damage-recovery")
		self.assertEqual(recovery.rate, 3000)
		self.assertTrue(recovery.chargeable)

	def test_closing_out_twice_would_refund_twice(self):
		fn = self._held()
		bq.close_out(fn)
		with self.assertRaises(frappe.ValidationError):
			bq.close_out(fn)


class TestGreenRoom(BanquetTestCase):
	def _room(self):
		rt = frappe.db.get_value("Room Type", {"property": PROPERTY}) or \
			frappe.get_doc({
				"doctype": "Room Type", "property": PROPERTY,
				"room_type_code": "TST", "room_type_name": "Test Room",
				"base_price": 4000, "base_occupancy": 2,
				"adults_capacity": 3, "children_capacity": 2,
				"tax_percent": 5,
			}).insert(ignore_permissions=True).name
		return frappe.db.get_value("Room", {"property": PROPERTY}) or \
			frappe.get_doc({"doctype": "Room", "property": PROPERTY,
			                "room_number": "T101",
			                "room_type": rt}).insert(
				ignore_permissions=True).name

	def test_holding_a_green_room_takes_it_out_of_sale(self):
		fn = enquiry(self.f)
		bq.assign_green_room(fn, room=self._room(), complimentary=1)
		doc = self.sheet(fn)
		self.assertTrue(doc.green_room_block)
		block = frappe.get_doc("Room Block", doc.green_room_block)
		self.assertEqual(block.block_status, "Active")
		# and it's on the sheet without being on the bill
		line = next(r for r in doc.items if r.item_type == "Accommodation")
		self.assertFalse(line.chargeable)

	def test_the_event_sheet_names_the_green_room_by_its_number(self):
		fn = enquiry(self.f)
		room = self._room()
		bq.assign_green_room(fn, room=room, complimentary=1)
		event = bq.banquet_document(fn, "quote")["event"]
		self.assertEqual(event["green_room"], frappe.db.get_value("Room", room, "room_number"))
		self.assertNotIn(PROPERTY, event["green_room"])
		self.assertIsNone(bq.banquet_document(enquiry(self.f), "quote")["event"]["green_room"])

	def test_losing_the_function_gives_the_room_back(self):
		fn = enquiry(self.f)
		bq.assign_green_room(fn, room=self._room(), complimentary=1)
		block = self.sheet(fn).green_room_block
		bq.set_status(fn, "Lost", reason="Date moved")
		self.assertEqual(frappe.db.get_value("Room Block", block,
		                                     "block_status"), "Released")


# ══ the paper ════════════════════════════════════════════════════════════

class TestDocuments(BanquetTestCase):
	def _sold(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 150})
		bq.add_menu(fn, self.f["menu"])
		bq.add_service(fn, self.f["led"])
		bq.set_status(fn, "Confirmed")
		return fn

	def test_every_document_renders(self):
		fn = self._sold()
		for kind in ("quote", "contract", "beo", "pack_list", "invoice"):
			with self.subTest(kind=kind):
				doc = bq.banquet_document(fn, kind)
				self.assertTrue(doc["header"]["title"])
				self.assertTrue(doc["property"])
		self.assertTrue(bq.menu_card(fn)["header"]["title"])

	def test_an_unsold_function_gets_no_event_order(self):
		fn = enquiry(self.f)
		bq.add_menu(fn, self.f["menu"])
		with self.assertRaises(frappe.ValidationError):
			bq.generate_beo(fn)

	def test_the_event_order_numbers_itself_and_prints_the_menu(self):
		beo = bq.generate_beo(self._sold())
		self.assertTrue(beo["header"]["beo_number"])
		self.assertTrue(beo["menus"])
		self.assertEqual(beo["event"]["billable_pax"], 150)

	def test_a_quote_is_versioned(self):
		fn = self._sold()
		self.assertEqual(bq.generate_quote(fn)["header"]["version"], 1)
		self.assertEqual(bq.generate_quote(fn)["header"]["version"], 2)

	def test_a_receipt_prints_with_the_amount_in_words(self):
		fn = self._sold()
		bq.record_receipt(fn, 25000, kind="Advance", mode="UPI")
		row = self.sheet(fn).receipts[0]
		doc = bq.receipt_document(fn, row.name)
		self.assertEqual(doc["receipt"]["amount"], 25000)
		self.assertIn("Twenty Five Thousand", doc["header"]["amount_in_words"])


# ══ enterprise Phase 1 (issue #67) ═══════════════════════════════════════

class TestBanquetOps(BanquetTestCase):
	"""Send quote, desk guest response, checklists on Confirm, quote chase."""

	def _quoted(self, **kw):
		fn = enquiry(self.f, customer_email="guest@example.com", **kw)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])
		bq.generate_quote(fn)
		return fn

	def test_emailing_a_quote_stamps_quote_emailed_on(self):
		from kamra import banquet_ops as ops

		fn = self._quoted()
		frappe.flags.mute_emails = True
		out = ops.send_quotation(fn, channels=["email"])
		self.assertTrue(out["ok"])
		self.assertIn("email", out["sent"])
		doc = self.sheet(fn)
		self.assertTrue(doc.quote_emailed_on)
		self.assertTrue(doc.quote_sent_on)

	def test_cannot_email_before_stamping(self):
		from kamra import banquet_ops as ops

		fn = enquiry(self.f, customer_email="guest@example.com")
		bq.add_menu(fn, self.f["menu"])
		with self.assertRaises(frappe.ValidationError):
			ops.send_quotation(fn, channels=["email"])

	def test_desk_records_guest_confirmation(self):
		from kamra import banquet_ops as ops

		fn = self._quoted()
		out = ops.record_guest_response(
			fn, "Confirmed", channel="Phone", notes="Said yes on call")
		doc = self.sheet(fn)
		self.assertEqual(doc.customer_confirm_outcome, "Confirmed")
		self.assertEqual(doc.customer_confirm_channel, "Phone")
		self.assertTrue(doc.customer_confirmed_on)
		self.assertEqual(doc.status, "Enquiry")  # confirm_status off
		self.assertTrue(out["ok"])

	def test_guest_confirm_can_move_status_and_spawn_checklists(self):
		from kamra import banquet_ops as ops

		fn = self._quoted()
		out = ops.record_guest_response(
			fn, "Confirmed", channel="WhatsApp", confirm_status=1)
		doc = self.sheet(fn)
		self.assertEqual(doc.status, "Confirmed")
		self.assertTrue(out["status"])
		tasks = frappe.get_all(
			"Banquet Function Task",
			filters={"venue_booking": fn},
			fields=["department", "title", "status"],
		)
		self.assertGreaterEqual(len(tasks), 4)
		depts = {t.department for t in tasks}
		self.assertLessEqual({"Sales", "Finance", "Housekeeping", "F&B"}, depts)

	def test_confirm_via_set_status_also_spawns_checklists(self):
		fn = self._quoted()
		result = bq.set_status(fn, "Confirmed")
		self.assertTrue(result.get("confirm_fanout"))
		self.assertGreater(result["confirm_fanout"]["tasks_created"], 0)
		from kamra import banquet_ops as ops

		board = ops.function_tasks(fn)
		self.assertGreater(board["total"], 0)
		self.assertEqual(board["open"], board["total"])

	def test_completing_a_checklist_task(self):
		from kamra import banquet_ops as ops

		fn = self._quoted()
		bq.set_status(fn, "Confirmed")
		board = ops.function_tasks(fn)
		task = board["departments"][0]["tasks"][0]["name"]
		ops.complete_function_task(task, done=1)
		row = frappe.get_doc("Banquet Function Task", task)
		self.assertEqual(row.status, "Done")
		self.assertTrue(row.completed_on)

	def test_quote_no_response_alert_after_three_days(self):
		from frappe.utils import add_days, now_datetime

		from kamra import banquet_ops as ops

		fn = self._quoted()
		frappe.flags.mute_emails = True
		ops.send_quotation(fn, channels=["email"])
		doc = self.sheet(fn)
		doc.quote_emailed_on = add_days(now_datetime(), -4)
		doc.save(ignore_permissions=True)
		alert = ops.quote_no_response_alert(self.sheet(fn))
		self.assertIsNotNone(alert)
		self.assertEqual(alert["kind"], "quote_no_response")
		# once the guest answers, the alert clears
		ops.record_guest_response(fn, "Changes Requested", channel="Email")
		self.assertIsNone(ops.quote_no_response_alert(self.sheet(fn)))


	# ── Phase 1 leftovers, Phase 2 and 3 (#67) ──────────────────────────

	def test_the_quote_email_carries_its_pdf(self):
		from unittest.mock import patch

		from kamra import banquet_ops as ops

		fn = self._quoted()
		with patch("frappe.utils.pdf.get_pdf", return_value=b"%PDF-1.4"), \
				patch("frappe.sendmail") as mail:
			ops.send_quotation(fn, channels=["email"])
		att = mail.call_args.kwargs["attachments"]
		self.assertTrue(att[0]["fname"].endswith(".pdf"))
		self.assertEqual(att[0]["fcontent"], b"%PDF-1.4")

	def test_food_tasting_emails_the_guest_and_alerts_the_chef(self):
		from unittest.mock import patch

		from kamra import banquet_ops as ops

		fn = self._quoted()
		bq.update_function(fn, {"sales_owner": "Administrator"})
		when = f"{add_days(nowdate(), 5)} 15:00:00"
		with patch("frappe.sendmail") as mail, \
				patch("kamra.banquet_ops._staff_alert") as alert:
			out = ops.schedule_tasting(fn, when, pax=6, chef="Administrator")
		self.assertEqual(out["tasting_status"], "Scheduled")
		self.assertTrue(out["emailed"])
		kw = mail.call_args.kwargs
		self.assertEqual(kw["recipients"], ["guest@example.com"])
		self.assertEqual(kw["attachments"][0]["fname"], "tasting.ics")
		self.assertIn(b"BEGIN:VEVENT", kw["attachments"][0]["fcontent"])
		self.assertIn("Administrator", alert.call_args.args[1])  # chef + sales
		doc = self.sheet(fn)
		self.assertEqual((doc.tasting_pax, bool(doc.tasting_invited_on)), (6, True))
		with patch("kamra.banquet_ops._staff_alert"):
			ops.record_tasting(fn, "Done", notes="Less spice")
		self.assertEqual(self.sheet(fn).tasting_notes, "Less spice")

	def test_balance_due_sends_the_guest_a_reminder_with_the_pay_link(self):
		from unittest.mock import patch

		from kamra import banquet_ops as ops

		fn = self._quoted()
		bq.set_payment_terms(fn, [{"milestone": "Advance", "percent": 50,
		                           "due_date": nowdate()}])
		doc = self.sheet(fn)
		doc.status = "Tentative"
		doc.save(ignore_permissions=True)

		def link(doc, row):
			row.payment_link_url = "https://pay.example/abc"
			return {"url": row.payment_link_url}
		with patch("kamra.banquet_ops.create_term_link", side_effect=link), \
				patch("frappe.sendmail") as mail:
			sent = ops.remind_guest_balance(self.sheet(fn))
			self.assertEqual(len(sent), 1)
			self.assertIn("https://pay.example/abc", mail.call_args.kwargs["message"])
			# once every three days, not every night
			self.assertEqual(ops.remind_guest_balance(self.sheet(fn)), [])

	def test_a_paid_link_records_the_receipt_against_its_milestone(self):
		from kamra import banquet_ops as ops

		fn = self._quoted()
		bq.set_payment_terms(fn, [{"milestone": "Advance", "amount": 5000,
		                           "due_date": nowdate()}])
		term = self.sheet(fn).payment_terms[0].name
		ref = f"VB:{fn}:{term}"
		self.assertTrue(ops.settle_term_link(ref, "plink_UT1", 5000))
		self.assertFalse(ops.settle_term_link(ref, "plink_UT1", 5000))  # retried webhook
		doc = self.sheet(fn)
		self.assertEqual(float(doc.advance_received), 5000)
		self.assertEqual(doc.payment_terms[0].status, "Received")

	def test_confirm_adds_engineering_and_hr_checklists(self):
		fn = self._quoted()
		bq.set_status(fn, "Confirmed")
		depts = set(frappe.get_all("Banquet Function Task",
		                           filters={"venue_booking": fn}, pluck="department"))
		self.assertLessEqual({"Engineering", "HR"}, depts)

	def test_confirm_applies_the_property_deposit_rules(self):
		from kamra.tests.test_billing_approvals_split import set_setting

		set_setting(self.f["property"], "banquet_refundable_deposit", 10000)
		try:
			fn = self._quoted()
			self.assertFalse(self.sheet(fn).payment_terms)
			out = bq.set_status(fn, "Confirmed")
			self.assertTrue(out["confirm_fanout"]["deposit_rules"]["terms"])
			doc = self.sheet(fn)
			self.assertGreater(len(doc.payment_terms), 0)
			self.assertEqual(float(doc.refundable_deposit), 10000)
		finally:
			set_setting(self.f["property"], "banquet_refundable_deposit", 0)

	def test_equipment_is_never_double_booked(self):
		from kamra import banquet_ops as ops
		from kamra.tests.fixtures import next_day_offset

		frappe.db.set_value("Banquet Service Item", self.f["led"], "stock_qty", 1)
		try:
			day = next_day_offset()
			one = enquiry(self.f, day_offset=day)
			two = enquiry(self.f, day_offset=day, venue=self.f["small"],
			              attendees=20)
			for fn in (one, two):
				bq.add_service(fn, self.f["led"], qty=1)
			bq.set_status(one, "Confirmed")
			with self.assertRaisesRegex(frappe.ValidationError, "Only 1"):
				bq.set_status(two, "Confirmed")
			cal = ops.equipment_calendar(self.f["property"],
			                             start_date=self.sheet(one).event_date, days=1)
			led = next(r for r in cal["items"] if r["item"] == self.f["led"])
			cell = led["days"][0]
			self.assertEqual((cell["confirmed"], cell["tentative"], cell["over"]),
			                 (1, 0, False))  # two stayed an enquiry
		finally:
			frappe.db.set_value("Banquet Service Item", self.f["led"], "stock_qty", 0)

	def test_the_pipeline_weighs_what_is_still_in_play(self):
		fn = self._quoted()
		value = float(self.sheet(fn).grand_total)
		event = self.sheet(fn).event_date
		data = bq.banquet_pipeline(self.f["property"], from_date=str(event), to_date=str(event))
		enquiries = sum(float(r.grand_total or 0) for r in frappe.get_all(
			"Venue Booking", filters={"property": self.f["property"], "event_date": event,
			                          "status": "Enquiry"}, fields=["grand_total"]))
		self.assertGreaterEqual(data["totals"]["weighted_value"], round(0.2 * value, 2) - 0.01)
		self.assertLessEqual(data["totals"]["weighted_value"],
		                     data["totals"]["confirmed_value"] + enquiries)


# ══ the customer, and the books ══════════════════════════════════════════

class TestCustomer(BanquetTestCase):
	def test_the_same_number_is_the_same_client(self):
		a = enquiry(self.f, customer_phone="+91 90000 55555")
		b = enquiry(self.f, customer_phone="+91 90000 55555",
		            day_offset=90)
		bq.link_customer(a)
		bq.link_customer(b)
		self.assertEqual(self.sheet(a).customer, self.sheet(b).customer)

	def test_a_profile_carries_the_history(self):
		fn = enquiry(self.f, customer_phone="+91 90000 66666")
		bq.link_customer(fn)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])
		bq.set_status(fn, "Confirmed")
		p = bq.customer_profile(PROPERTY, phone="+91 90000 66666")
		self.assertTrue(p["found"])
		self.assertGreaterEqual(p["stats"]["won"], 1)
		self.assertGreater(p["stats"]["lifetime_value"], 0)

	def test_an_unknown_number_is_not_a_crash(self):
		self.assertFalse(
			bq.customer_profile(PROPERTY, phone="+91 00000 00000")["found"])


class TestRegisters(BanquetTestCase):
	def setUp(self):
		super().setUp()
		self.fn = enquiry(self.f)
		bq.update_function(self.fn, {"pax_guaranteed": 100})
		bq.add_menu(self.fn, self.f["menu"])
		bq.set_status(self.fn, "Confirmed")
		bq.record_receipt(self.fn, 50000, kind="Advance", mode="UPI")
		self.window = (add_days(nowdate(), -1), add_days(nowdate(), 400))

	def test_the_function_register_totals_its_own_rows(self):
		reg = bq.banquet_register(PROPERTY, "functions", *self.window)
		self.assertEqual(reg["totals"]["value"],
		                 sum(float(r["grand_total"] or 0) for r in reg["rows"]))

	def test_the_cash_book_reads_by_payment_and_by_mode(self):
		cash = bq.banquet_register(PROPERTY, "receipts", *self.window)
		self.assertTrue(cash["rows"])
		self.assertAlmostEqual(cash["totals"]["value"],
		                       sum(x["amount"] for x in cash["by_mode"]),
		                       places=2)

	def test_lost_business_is_not_sales(self):
		bq.set_status(enquiry(self.f, day_offset=95), "Lost", reason="Price")
		sales = bq.banquet_register(PROPERTY, "sales", *self.window)
		self.assertTrue(all(r["status"] not in ("Cancelled", "Lost")
		                    for r in sales["rows"]))

	def test_an_unknown_register_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			bq.banquet_register(PROPERTY, "nonsense")


class TestMonthGrid(BanquetTestCase):
	def test_a_morning_function_does_not_block_the_evening(self):
		day = add_days(nowdate(), 210)
		fn = enquiry(self.f, event_date=day)
		bq.update_function(fn, {"session": "Morning"})
		bq.set_status(fn, "Confirmed")
		grid = bq.month_availability(PROPERTY, str(day)[:7])
		rows = {r["session"]: r for r in grid["rows"]
		        if r["venue"] == self.f["hall"]}
		self.assertIn(str(day), rows["Morning"]["by_date"])
		self.assertNotIn(str(day), rows["Evening"]["by_date"])


# ══ who may do what ══════════════════════════════════════════════════════

class TestAccess(BanquetTestCase):
	"""Every endpoint is gated. These assert the gate is where we think it
	is - a read-only role must not be able to move a price, and a role that
	should read must not be locked out."""

	def test_sales_can_run_the_whole_flow(self):
		frappe.set_user("banquet.sales@test.local")  # nosemgrep: frappe-setuser -- controlled user context switch; target user is validated and scope-limited in this flow
		fn = enquiry(self.f)
		bq.add_menu(fn, self.f["menu"])
		bq.negotiate(fn, discount_amount=1000)
		bq.set_status(fn, "Tentative")
		self.assertEqual(self.sheet(fn).status, "Tentative")

	def test_finance_may_read_but_not_re_price(self):
		fn = enquiry(self.f)
		frappe.set_user("banquet.finance@test.local")  # nosemgrep: frappe-setuser -- controlled user context switch; target user is validated and scope-limited in this flow
		bq.function_sheet(fn)                    # allowed
		bq.banquet_register(PROPERTY, "receipts")
		with self.assertRaises(frappe.PermissionError):
			bq.negotiate(fn, discount_amount=1000)

	def test_housekeeping_sees_the_indent_but_not_the_pipeline(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])
		bq.compose_menu(fn, self.f["menu"],
		                [{"course": "Starters", "dish": self.f["veg"]}])
		frappe.set_user("banquet.hk@test.local")  # nosemgrep: frappe-setuser -- controlled user context switch; target user is validated and scope-limited in this flow
		# the floor needs what to pull and what to carry...
		self.assertTrue(bq.kitchen_indent(fn)["ingredients"])
		self.assertTrue(bq.banquet_document(fn, "pack_list"))
		# ...but the funnel, the conversion rate and the cash book are not
		# the floor's business
		with self.assertRaises(frappe.PermissionError):
			bq.banquet_pipeline(PROPERTY)
		with self.assertRaises(frappe.PermissionError):
			bq.banquet_register(PROPERTY, "receipts")

	def test_only_the_catalogue_roles_change_what_things_cost(self):
		frappe.set_user("banquet.hk@test.local")  # nosemgrep: frappe-setuser -- controlled user context switch; target user is validated and scope-limited in this flow
		with self.assertRaises(frappe.PermissionError):
			bq.save_dish(PROPERTY, "Sneaky dish")
		frappe.set_user("banquet.revenue@test.local")  # nosemgrep: frappe-setuser -- controlled user context switch; target user is validated and scope-limited in this flow
		self.assertTrue(bq.save_dish(PROPERTY, "Allowed dish")["name"])


# ══ the hall itself ══════════════════════════════════════════════════════

class TestFloorPlan(BanquetTestCase):
	"""A ballroom that splits into A and B is three sellable spaces sharing
	two physical pieces. Selling half must take the whole room off the
	market - without this a hall gets sold twice and nobody finds out
	until the trucks arrive."""

	def test_selling_a_half_takes_the_whole_room(self):
		day = add_days(nowdate(), 300)
		bq.set_status(enquiry(self.f, venue=self.f["hall_a"],
		                      event_date=day), "Confirmed")
		whole = enquiry(self.f, venue=self.f["hall_ab"], event_date=day,
		                customer_name="Big wedding")
		with self.assertRaises(frappe.ValidationError):
			bq.set_status(whole, "Confirmed")

	def test_selling_the_whole_room_takes_both_halves(self):
		day = add_days(nowdate(), 301)
		bq.set_status(enquiry(self.f, venue=self.f["hall_ab"],
		                      event_date=day), "Confirmed")
		half = enquiry(self.f, venue=self.f["hall_b"], event_date=day,
		               customer_name="Small party")
		with self.assertRaises(frappe.ValidationError):
			bq.set_status(half, "Confirmed")

	def test_the_two_halves_sell_independently(self):
		day = add_days(nowdate(), 302)
		bq.set_status(enquiry(self.f, venue=self.f["hall_a"],
		                      event_date=day), "Confirmed")
		other = enquiry(self.f, venue=self.f["hall_b"], event_date=day,
		                customer_name="Other half")
		bq.set_status(other, "Confirmed")
		self.assertEqual(self.sheet(other).status, "Confirmed")

	def test_a_hall_with_no_sections_only_clashes_with_itself(self):
		day = add_days(nowdate(), 303)
		bq.set_status(enquiry(self.f, event_date=day), "Confirmed")
		elsewhere = enquiry(self.f, venue=self.f["small"], event_date=day,
		                    customer_name="Boardroom")
		bq.set_status(elsewhere, "Confirmed")
		self.assertEqual(self.sheet(elsewhere).status, "Confirmed")

	def test_the_hall_reports_what_it_shares_a_floor_with(self):
		out = bq.venue_detail(self.f["hall_ab"])
		self.assertCountEqual(out["shares_floor_with"],
		                      [self.f["hall_a"], self.f["hall_b"]])
		self.assertEqual(len(out["sections"]), 2)


class TestHallDeal(BanquetTestCase):
	def test_hall_and_food_bills_both(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])
		doc = self.sheet(fn)
		self.assertFalse(doc.hall_waived)
		rental = next(r for r in doc.items if r.item_type == "Venue Rental")
		self.assertTrue(rental.chargeable)

	def test_the_hall_is_free_once_the_food_bill_clears_the_number(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {
			"pax_guaranteed": 100,
			"hall_deal": "Hall free over a minimum spend",
			"minimum_fnb_spend": 100000})
		bq.add_menu(fn, self.f["menu"])          # 100 x 1200 = 120,000
		doc = self.sheet(fn)
		self.assertEqual(doc.fnb_spend, 120000)
		self.assertTrue(doc.hall_waived)
		rental = next(r for r in doc.items if r.item_type == "Venue Rental")
		self.assertFalse(rental.chargeable)
		self.assertEqual(rental.amount, 0)

	def test_the_rental_comes_back_when_the_food_bill_drops(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {
			"pax_guaranteed": 100,
			"hall_deal": "Hall free over a minimum spend",
			"minimum_fnb_spend": 100000})
		bq.add_menu(fn, self.f["menu"])
		self.assertTrue(self.sheet(fn).hall_waived)
		# the guest count falls and the deal no longer holds
		bq.update_function(fn, {"minimum_fnb_spend": 500000})
		doc = self.sheet(fn)
		self.assertFalse(doc.hall_waived)
		rental = next(r for r in doc.items if r.item_type == "Venue Rental")
		self.assertTrue(rental.chargeable)

	def test_a_waived_hall_still_costs_the_hotel_to_open(self):
		fn = enquiry(self.f, venue=self.f["hall_ab"])
		bq.update_function(fn, {"pax_guaranteed": 100,
		                        "hall_deal": "Food only"})
		doc = self.sheet(fn)
		self.assertTrue(doc.hall_waived)
		rental = next(r for r in doc.items if r.item_type == "Venue Rental")
		self.assertEqual(rental.cost_rate, 6000)   # the venue's running cost


class TestAmenities(BanquetTestCase):
	def test_included_amenities_are_not_billed(self):
		out = bq.venue_detail(self.f["hall_ab"])
		included = [a["amenity"] for a in out["amenities"] if a["included"]]
		self.assertIn("Air conditioning", included)
		self.assertIn("Generator backup", included)

	def test_chargeable_extras_can_be_priced_onto_the_quote(self):
		fn = enquiry(self.f, venue=self.f["hall_ab"])
		out = bq.offer_amenities(fn)
		self.assertEqual(out["added"], 1)          # only the valet parking
		line = next(r for r in self.sheet(fn).items
		            if r.notes == "hall-amenity")
		self.assertEqual(line.rate, 12000)

	def test_or_parked_as_open_items_while_it_is_undecided(self):
		fn = enquiry(self.f, venue=self.f["hall_ab"])
		bq.offer_amenities(fn, as_open_items=1)
		doc = self.sheet(fn)
		self.assertTrue(any(o.title == "Valet parking" for o in doc.open_items))
		self.assertFalse(any(r.notes == "hall-amenity" for r in doc.items))


class TestQuoteAdvisor(BanquetTestCase):
	"""Margin after the event is an autopsy. This is the number that
	changes a decision, while the discount is still being typed."""

	def _priced(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])          # 120,000 sell / 800 cost
		bq.add_service(fn, self.f["led"])        # 40,000 sell / 25,000 cost
		return fn

	def test_it_says_what_is_left_at_the_current_price(self):
		out = bq.quote_advisor(self._priced())
		self.assertEqual(out["revenue"], 210000)
		# 800 food + 25,000 LED wall + 5,000 to open the hall
		self.assertEqual(out["cost"], 30800)
		self.assertEqual(out["margin"], 179200)
		self.assertEqual(out["verdict"], "good")

	def test_it_prices_a_what_if_without_touching_the_quote(self):
		fn = self._priced()
		before = self.sheet(fn).discount_amount
		out = bq.quote_advisor(fn, at_discount=100000)
		self.assertEqual(out["revenue"], 110000)
		self.assertLess(out["margin_percent"], 80)
		self.assertEqual(self.sheet(fn).discount_amount, before)

	def test_it_says_how_much_more_can_be_given_away(self):
		out = bq.quote_advisor(self._priced())
		self.assertAlmostEqual(out["max_discount"]["to_break_even"],
		                       210000 - 30800, places=2)
		self.assertLess(out["max_discount"]["to_target"],
		                out["max_discount"]["to_break_even"])

	def test_it_refuses_to_pretend_when_nothing_is_costed(self):
		# the boardroom carries no running cost, so nothing on this quote
		# has a buy price at all
		fn = enquiry(self.f, venue=self.f["small"])
		doc = self.sheet(fn)
		for r in doc.items:
			r.cost_rate = 0
		doc.save(ignore_permissions=True)
		out = bq.quote_advisor(fn)
		self.assertEqual(out["verdict"], "unknown")
		self.assertIn("imaginary", out["advice"])

	def test_it_calls_a_loss_a_loss(self):
		fn = self._priced()
		out = bq.quote_advisor(fn, at_discount=200000)
		self.assertEqual(out["verdict"], "loss")
		self.assertLess(out["margin"], 0)

	def test_it_says_how_much_more_food_would_free_the_hall(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {
			"pax_guaranteed": 100,
			"hall_deal": "Hall free over a minimum spend",
			"minimum_fnb_spend": 200000})
		bq.add_menu(fn, self.f["menu"])          # 120,000 of 200,000
		hall = bq.quote_advisor(fn)["hall"]
		self.assertFalse(hall["waived"])
		self.assertEqual(hall["short_by"], 80000)


class TestDocumentCompliance(BanquetTestCase):
	"""A quotation and a tax invoice are documents a customer files and an
	auditor reads. They need the hotel's identity on them, a number of
	their own that never moves, and the tax stated the way the law states
	it."""

	def _sold(self):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100})
		bq.add_menu(fn, self.f["menu"])          # food at 5%
		bq.add_service(fn, self.f["led"])        # AV at 18%
		bq.set_status(fn, "Confirmed")
		return fn

	def test_the_hotels_identity_is_on_the_paper(self):
		doc = bq.banquet_document(self._sold(), "quote")
		p = doc["property"]
		self.assertTrue(p["property_name"])
		self.assertTrue(p["address"])
		self.assertTrue(p["gstin"])
		self.assertIn("logo_url", p)

	def test_a_quotation_gets_a_number_that_survives_revisions(self):
		fn = self._sold()
		first = bq.generate_quote(fn)["header"]
		self.assertTrue(first["number"].startswith("QTN-"))
		self.assertEqual(first["version"], 1)
		second = bq.generate_quote(fn)["header"]
		self.assertEqual(second["number"], first["number"])
		self.assertEqual(second["version"], 2)

	def test_an_invoice_number_is_assigned_once_and_never_moves(self):
		fn = self._sold()
		first = bq.generate_invoice(fn)["header"]
		self.assertTrue(first["number"].startswith("BINV-"))
		self.assertEqual(bq.generate_invoice(fn)["header"]["number"],
		                 first["number"])
		# and re-printing gives the same document
		self.assertEqual(bq.banquet_document(fn, "invoice")["header"]["number"],
		                 first["number"])

	def test_a_paid_function_closed_out_gets_its_invoice_issued(self):
		# #927: a standalone function, fully paid and closed out, was left
		# with a draft invoice and no way to number it
		fn = self._sold()
		bq.record_receipt(fn, self.sheet(fn).grand_total, mode="UPI")
		bq.close_out(fn)
		h = bq.banquet_document(fn, "invoice")["header"]
		self.assertTrue(h["is_final"])
		self.assertTrue(h["number"].startswith("BINV-"))
		self.assertEqual(h["issued_on"], nowdate())

	def test_the_invoice_is_issued_when_the_last_payment_lands(self):
		fn = self._sold()
		bq.close_out(fn)
		self.assertFalse(self.sheet(fn).invoice_number)   # still owed
		bq.record_receipt(fn, self.sheet(fn).balance_due, mode="UPI")
		self.assertTrue(self.sheet(fn).invoice_number.startswith("BINV-"))

	def test_a_function_billed_on_a_folio_gets_no_second_invoice(self):
		fn = self._sold()
		frappe.db.set_value("Venue Booking", fn, "posted_to_folio", 1)
		with self.assertRaises(frappe.ValidationError):
			bq.generate_invoice(fn)
		self.assertFalse(self.sheet(fn).invoice_number)

	def test_an_unissued_document_says_it_is_a_draft(self):
		fn = self._sold()
		self.assertFalse(bq.banquet_document(fn, "quote")["header"]["is_final"])
		bq.generate_quote(fn)
		self.assertTrue(bq.banquet_document(fn, "quote")["header"]["is_final"])

	def test_every_line_carries_its_service_code(self):
		doc = bq.banquet_document(self._sold(), "invoice")
		codes = {l["item_name"]: l["service_code"] for l in doc["lines"]}
		# a hall, a menu and a hired LED wall are three different supplies
		self.assertEqual(len(set(codes.values())), 3)
		self.assertTrue(all(codes.values()))

	def test_the_tax_is_broken_out_by_rate_and_named(self):
		doc = bq.banquet_document(self._sold(), "invoice")
		rates = {r["rate"] for r in doc["tax_breakup"]}
		self.assertEqual(rates, {5.0, 18.0})       # food and services
		parts = doc["tax_breakup"][0]["parts"]
		self.assertEqual([p["label"] for p in parts], ["CGST", "SGST"])
		# each half is half the rate, and they add back to the whole
		self.assertAlmostEqual(sum(p["amount"] for p in parts),
		                       doc["tax_breakup"][0]["total_tax"], places=2)

	def test_the_total_is_written_out_in_words(self):
		doc = bq.banquet_document(self._sold(), "invoice")
		self.assertTrue(doc["header"]["amount_in_words"].startswith("Rupees"))
		self.assertTrue(doc["header"]["amount_in_words"].endswith("Only"))

	def test_it_carries_the_compliance_footer_and_place_of_supply(self):
		h = bq.banquet_document(self._sold(), "invoice")["header"]
		self.assertIn("computer-generated", h["footer"])
		self.assertEqual(h["place_of_supply"], "Karnataka")
		self.assertEqual(h["tax_id_label"], "GSTIN")

	def test_the_hotels_own_footer_prints_under_the_statutory_one(self):
		# a private limited company owes its CIN on every invoice, and a
		# corporate payer wants the bank details to transfer to
		note = "CIN: U55100TN2022PTC151477\nBank: HDFC · A/c 123 · IFSC HDFC0000001"
		frappe.db.set_value("Property", PROPERTY, "invoice_footer", note)
		self.addCleanup(frappe.db.set_value, "Property", PROPERTY, "invoice_footer", None)
		h =bq.banquet_document(self._sold(), "invoice")["header"]
		self.assertEqual(h["invoice_footer"], note)
		self.assertIn("computer-generated", h["footer"])   # still there

	def test_an_unsold_function_cannot_be_invoiced(self):
		fn = enquiry(self.f)
		bq.add_menu(fn, self.f["menu"])
		with self.assertRaises(frappe.ValidationError):
			bq.generate_invoice(fn)


class TestPrintedTotals(BanquetTestCase):
	"""What is printed or emailed adds up to the total it states. The service
	charge sits on the function, not on any line, so it and its tax have to be
	carried into the documents by name."""

	HALL = ("Venue Rental", 1, 5000000, 10)
	FOOD = ("Menu", 100, 150000, 10)

	def _function(self, *lines, service=10, discount=0):
		"""A function holding exactly these (type, qty, rate, tax %, extra) lines."""
		fn = enquiry(self.f, customer_email="guest@example.com")
		doc = self.sheet(fn)
		doc.items = []
		for n, (item_type, qty, rate, gst, *extra) in enumerate(lines):
			doc.append("items", {
				"item_type": item_type, "item_name": f"{item_type} {n}",
				"qty": qty, "uom": "Unit", "rate": rate, "gst_rate": gst,
				"chargeable": 1, **(extra[0] if extra else {})})
		doc.service_charge_percent = service
		doc.discount_amount = discount
		doc.save(ignore_permissions=True)
		return fn

	def _assert_adds_up(self, doc, digits=2):
		t = doc["totals"]
		step = 10 ** -digits / 2
		# line amounts + service charge = taxable; taxable + tax = total
		self.assertAlmostEqual(
			sum(l["net_amount"] for l in doc["lines"]) + t["service_charge"],
			t["taxable"], delta=step)
		self.assertAlmostEqual(t["taxable"] + t["tax"], t["grand_total"], delta=step)
		for rows, tax_key in ((t["tax_summary"], "tax"), (doc["tax_breakup"], "total_tax")):
			self.assertAlmostEqual(sum(r["taxable"] for r in rows), t["taxable"], delta=step)
			self.assertAlmostEqual(sum(r[tax_key] for r in rows), t["tax"], delta=step)
		for r in doc["tax_breakup"]:
			self.assertAlmostEqual(
				sum(p["amount"] for p in r["parts"]), r["total_tax"], delta=step)

	def test_the_service_charge_and_its_tax_are_on_the_paper(self):
		fn = self._function(self.HALL, self.FOOD)
		for kind in ("quote", "contract", "invoice"):
			with self.subTest(kind=kind):
				if kind == "invoice":
					bq.set_status(fn, "Confirmed")
				doc = bq.banquet_document(fn, kind)
				t = doc["totals"]
				self.assertEqual((t["service_charge"], t["service_charge_percent"]),
				                 (1500000, 10))
				self.assertEqual(t["tax_summary"],
				                 [{"gst_rate": 10, "taxable": 21500000, "tax": 2150000}])
				self.assertEqual(
					[(r["rate"], r["taxable"], r["total_tax"]) for r in doc["tax_breakup"]],
					[(10, 21500000, 2150000)])
				self.assertEqual(t["grand_total"], 23650000)
				self._assert_adds_up(doc)

	def test_the_service_charge_is_taxed_at_the_food_rate_not_the_av_rate(self):
		fn = self._function(("Menu", 100, 1000, 5), ("Audio Visual", 1, 40000, 18))
		doc = bq.banquet_document(fn, "quote")
		self.assertEqual(
			[(r["rate"], r["taxable"]) for r in doc["tax_breakup"]],
			[(5, 110000), (18, 40000)])
		self._assert_adds_up(doc)

	def test_no_service_charge_leaves_the_tax_as_the_lines_state_it(self):
		# nothing set, and a percentage with no food or staff to charge it on
		for lines, service in (((self.HALL, self.FOOD), 0), ((self.HALL,), 10)):
			with self.subTest(service=service):
				doc = bq.banquet_document(
					self._function(*lines, service=service), "quote")
				self.assertEqual(doc["totals"]["service_charge"], 0)
				self.assertEqual(
					doc["totals"]["tax_summary"][0]["taxable"],
					sum(l["net_amount"] for l in doc["lines"]))
				self._assert_adds_up(doc)

	def test_it_adds_up_with_a_discount_and_tax_inclusive_lines_in_any_currency(self):
		cases = {
			# currency: (decimals, hall, plate, discount)
			"IDR": (0, 5500000, 165000, 500000),
			"INR": (2, 55000.50, 1155.75, 2500.25),
			"KWD": (3, 550.125, 11.555, 25.005),
		}
		before = frappe.db.get_value("Property", PROPERTY, "currency")
		self.addCleanup(frappe.clear_document_cache, "Property", PROPERTY)
		self.addCleanup(frappe.db.set_value, "Property", PROPERTY, "currency", before)
		for currency, (digits, hall, plate, discount) in cases.items():
			for inclusive in (0, 1):
				with self.subTest(currency=currency, inclusive=inclusive):
					frappe.db.set_value("Property", PROPERTY, "currency", currency)
					frappe.clear_document_cache("Property", PROPERTY)
					fn = self._function(
						("Venue Rental", 1, hall, 18),
						("Menu", 100, plate, 5, {"rates_include_tax": inclusive}),
						discount=discount)
					doc = bq.banquet_document(fn, "quote")
					self.assertGreater(doc["totals"]["service_charge"], 0)
					self._assert_adds_up(doc, digits)

	def test_an_exempt_function_still_states_its_service_charge(self):
		fn = self._function(("Menu", 100, 1000, 0, {"tax_exempt": 1}))
		doc = bq.banquet_document(fn, "quote")
		self.assertEqual(
			(doc["totals"]["service_charge"], doc["totals"]["tax"]), (10000, 0))
		self.assertEqual([(r["rate"], r["taxable"]) for r in doc["tax_breakup"]],
		                 [(0, 110000)])
		self._assert_adds_up(doc)

	# ── the emailed quotation ────────────────────────────────────────────

	def _emailed(self, fn):
		"""(label -> amount) of the rows under the lines in the quote's email."""
		from kamra import banquet_ops as ops

		bq.generate_quote(fn)
		with patch("frappe.utils.pdf.get_pdf", return_value=b"%PDF-1.4"), \
				patch("frappe.sendmail") as mail:
			ops.send_quotation(fn, channels=["email"])
		return dict(re.findall(
			r"<tr[^>]*><td colspan='2'>([^<]*)</td><td[^>]*>([^<]*)</td></tr>",
			mail.call_args.kwargs["message"]))

	def test_the_emailed_quote_shows_what_stands_between_lines_and_total(self):
		def money(value):
			return frappe.format_value(float(value), "Currency")

		rows = self._emailed(self._function(self.HALL, self.FOOD, discount=2000000))
		self.assertEqual(rows, {
			"Subtotal": money(20000000),
			"Discount": money(-2000000),
			"Service charge (10%)": money(1350000),
			"Taxable": money(19350000),
			"GST @ 10%": money(1935000),
		})

	def test_a_zero_rate_line_beside_taxed_ones_adds_no_row_of_nothing(self):
		"""An exempt line has its own 0% bucket on the invoice's tax table, where
		its taxable amount belongs, but a "GST @ 0%" row of 0.00 under the lines
		of the quote says nothing."""
		fn = self._function(self.HALL, ("Menu", 100, 150000, 0, {"tax_exempt": 1}), service=0)
		doc = bq.banquet_document(fn, "quote")
		self.assertEqual({s["gst_rate"] for s in doc["totals"]["tax_summary"]}, {0, 10})
		rows = self._emailed(fn)
		self.assertIn("GST @ 10%", rows)
		self.assertNotIn("GST @ 0%", rows)
		self.assertEqual(rows["Taxable"], frappe.format_value(float(doc["totals"]["taxable"]), "Currency"))

	def test_an_emailed_quote_with_nothing_to_add_is_left_as_it_was(self):
		fn = self._function(("Menu", 100, 1000, 0, {"tax_exempt": 1}), service=0)
		self.assertEqual(self._emailed(fn), {})


class TestModuleGate(BanquetTestCase):
	"""A property runs only the parts of Kamra it bought - but two of them
	can't be given up, or the site becomes unadministrable."""

	def test_a_property_runs_only_what_it_switched_on(self):
		from kamra.api import enabled_modules, set_enabled_modules

		set_enabled_modules(PROPERTY, "front-desk,housekeeping,finance")
		on = enabled_modules(PROPERTY)
		self.assertIn("housekeeping", on)
		self.assertNotIn("fnb", on)
		self.assertNotIn("events", on)

	def test_admin_and_the_front_desk_cannot_be_switched_off(self):
		from kamra.api import enabled_modules, set_enabled_modules

		# without admin there is no Settings screen to turn anything back
		# on with, and no way to add a room
		set_enabled_modules(PROPERTY, "finance")
		on = enabled_modules(PROPERTY)
		self.assertIn("admin", on)
		self.assertIn("front-desk", on)

	def test_an_empty_setting_means_everything(self):
		from kamra.api import ALL_MODULES, enabled_modules

		frappe.db.set_value("Property", PROPERTY, "enabled_modules", "")
		self.assertCountEqual(enabled_modules(PROPERTY), list(ALL_MODULES))

	def test_a_module_that_does_not_exist_is_refused(self):
		from kamra.api import set_enabled_modules

		with self.assertRaises(frappe.ValidationError):
			set_enabled_modules(PROPERTY, "front-desk,spa-and-wellness")


class TestPostToTheBill(BanquetTestCase):
	"""The bill a function is posted to says what the function says."""

	def _sold(self, alcohol=False, **fields):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 100,
		                        "service_charge_percent": 10, **fields})
		bq.add_menu(fn, self.f["menu"])
		if alcohol:
			bq.add_supplementary(fn, "Bar", qty=1, rate=20000,
			                     item_type="Alcohol", is_alcohol=1)
		bq.set_status(fn, "Confirmed")
		return fn

	def _folio(self, fn, folio_type="Guest"):
		doc = self.sheet(fn)
		guest = frappe.get_doc({
			"doctype": "Guest", "first_name": "Bill", "full_name": "Bill Payer",
			"phone": f"+91 70000 {fn[-5:]}"}).insert(ignore_permissions=True).name
		return frappe.get_doc({
			"doctype": "Folio", "property": doc.property, "guest": guest,
			"folio_type": folio_type, "status": "Open",
		}).insert(ignore_permissions=True).name

	def _bill(self, name):
		return frappe.get_doc("Folio", name)

	def _assert_agrees(self, fn, folio, step=0.01):
		doc, bill = self.sheet(fn), self._bill(folio)
		# the bill's own Rounding line is not part of what the function sold
		adj = bill.rounding_adjustment or 0
		self.assertAlmostEqual(bill.grand_total - adj, doc.grand_total, delta=step)
		self.assertAlmostEqual(bill.payments_total, doc.advance_received, delta=step)
		self.assertAlmostEqual(bill.balance - adj, doc.balance_due, delta=step)

	def test_service_charge_and_advance_reach_the_bill_in_any_currency(self):
		for currency in ("IDR", "INR", "KWD"):
			with self.subTest(currency=currency):
				frappe.db.set_value("Property", PROPERTY, "currency", currency)
				frappe.clear_document_cache("Property", PROPERTY)
				fn = self._sold()
				bq.record_receipt(fn, 59125.5, mode="Cheque")
				bq.record_receipt(fn, 10000, kind="Security Deposit", mode="Cash")
				tills = frappe.db.count("Cashier Transaction")
				folio = self._folio(fn)
				bq.post_to_folio(fn, folio)
				self._assert_agrees(fn, folio, 0.001 if currency == "KWD" else 0.01)
				self.assertAlmostEqual(self._bill(folio).payments_total, 59125.5)
				# the money was taken on the function: no till sees it again
				self.assertEqual(frappe.db.count("Cashier Transaction"), tills)
				ledger = frappe.db.sql(
					"""SELECT SUM(debit - credit) FROM `tabFolio Ledger Entry`
					   WHERE folio = %s AND ledger = 'Guest'""", folio)[0][0]
				self.assertAlmostEqual(ledger, self._bill(folio).balance, places=2)

	def test_an_invoiced_function_is_not_billed_again_on_a_folio(self):
		fn = self._sold()
		bq.generate_invoice(fn)
		folio = self._folio(fn)
		with self.assertRaises(frappe.ValidationError):
			bq.post_to_folio(fn, folio)
		self.assertFalse(self.sheet(fn).posted_to_folio)

	def test_the_bill_keeps_the_functions_own_tax_rates(self):
		fn = self._sold()
		line = next(r for r in self.sheet(fn).items if r.item_type == "Menu")
		doc = self.sheet(fn)
		next(r for r in doc.items if r.name == line.name).gst_rate = 18
		doc.save(ignore_permissions=True)
		folio = self._folio(fn)
		bq.post_to_folio(fn, folio)
		self._assert_agrees(fn, folio)

	def test_alcohol_held_back_takes_its_share_of_the_service_charge(self):
		fn = self._sold(alcohol=True)
		total = self.sheet(fn).grand_total
		bq.record_receipt(fn, total, mode="Bank Transfer")
		folio = self._folio(fn, "Company")
		out = bq.post_to_folio(fn, folio)
		bill = self._bill(folio)
		apart = sum(d["amount"] for d in out["settle_separately"])
		self.assertAlmostEqual(
			bill.grand_total - bill.rounding_adjustment + apart, total, delta=0.01)
		self.assertGreater(apart, 20000)
		# the advance covers this bill, not the bar that isn't on it
		self.assertAlmostEqual(bill.balance - bill.rounding_adjustment, 0, delta=0.01)

	def test_money_recorded_after_posting_follows_to_the_bill(self):
		fn = self._sold()
		folio = self._folio(fn)
		bq.post_to_folio(fn, folio)
		bq.record_receipt(fn, 40000, mode="UPI", kind="Payment")
		bq.record_receipt(fn, 5000, mode="UPI", kind="Refund")
		bq.record_receipt(fn, 9000, mode="Cash", kind="Security Deposit")
		self._assert_agrees(fn, folio)
		self.assertEqual(self._bill(folio).payments_total, 35000)

	def test_money_moved_off_the_bill_is_not_copied_again(self):
		from kamra import payment_moves

		fn = self._sold()
		folio, other = self._folio(fn), self._folio(fn)
		bq.record_receipt(fn, 40000, mode="UPI")
		bq.post_to_folio(fn, folio)
		src, dst = self._bill(folio), self._bill(other)
		payment_moves.move(src, dst, list(src.payments))
		bq.record_receipt(fn, 5000, mode="UPI")
		self.assertEqual(self._bill(folio).payments_total, 5000)
		self.assertEqual(self._bill(other).payments_total, 40000)

	def test_a_returned_deposit_does_not_undo_the_advance(self):
		fn = self._sold()
		bq.record_receipt(fn, 50000, mode="UPI")
		bq.record_receipt(fn, 10000, mode="Cash", kind="Security Deposit")
		bq.close_out(fn)
		# a later re-close moves the close-out date past the refund's
		frappe.db.set_value("Venue Booking", fn, "closed_out_on",
		                    add_days(nowdate(), 2))
		self.assertEqual(self.sheet(fn).advance_received, 50000)
		folio = self._folio(fn)
		bq.post_to_folio(fn, folio)
		self.assertEqual(self._bill(folio).payments_total, 50000)
		self._assert_agrees(fn, folio)

	def test_damage_at_close_out_reaches_a_bill_already_posted(self):
		fn = self._sold()
		bq.record_receipt(fn, 50000, mode="UPI")
		bq.record_receipt(fn, 10000, mode="Cash", kind="Security Deposit")
		folio = self._folio(fn)
		bq.post_to_folio(fn, folio)
		bq.close_out(fn, damage_amount=3000, damage_note="Two chairs")
		# the 3000 kept from the deposit pays toward the damage
		self.assertEqual(self.sheet(fn).advance_received, 53000)
		self._assert_agrees(fn, folio)

	def test_a_bill_posted_before_this_fix_is_left_alone(self):
		fn = self._sold()
		folio = self._folio(fn)
		frappe.db.set_value("Venue Booking", fn,
		                    {"folio": folio, "posted_to_folio": 1})
		bq.record_receipt(fn, 40000, mode="UPI")
		self.assertEqual(self._bill(folio).payments, [])

	def test_a_closed_bill_does_not_block_the_close_out(self):
		fn = self._sold()
		bq.record_receipt(fn, 10000, mode="Cash", kind="Security Deposit")
		folio = self._folio(fn)
		bq.post_to_folio(fn, folio)
		frappe.db.set_value("Folio", folio, "status", "Closed")
		lines = len(self._bill(folio).charges)
		bq.close_out(fn, damage_amount=3000, damage_note="Two chairs")
		self.assertEqual(self.sheet(fn).status, "Completed")
		self.assertEqual(len(self._bill(folio).charges), lines)
		# no damage line, so the deposit kept for it is not paid in either
		self.assertEqual(self._bill(folio).payments_total, 0)
		# money against what the invoice already says still settles it, no more
		owed = self._bill(folio).balance
		bq.record_receipt(fn, owed + 5000, mode="UPI", kind="Payment")
		self.assertAlmostEqual(self._bill(folio).payments_total, owed, delta=0.01)

	def test_only_an_open_bill_of_the_same_hotel_takes_a_function(self):
		fn = self._sold()
		other = frappe.get_doc({
			"doctype": "Property", "property_name": "TEST Other Hotel",
			"city": "Elsewhere"}).insert(ignore_permissions=True).name
		theirs, shut = self._folio(fn), self._folio(fn)
		frappe.db.set_value("Folio", theirs, "property", other)
		frappe.db.set_value("Folio", shut, "status", "Closed")
		for folio in (theirs, shut):
			with self.assertRaises(frappe.ValidationError):
				bq.post_to_folio(fn, folio)
			self.assertEqual(self._bill(folio).charges, [])
		self.assertFalse(self.sheet(fn).posted_to_folio)

	def test_posting_and_saving_again_add_nothing(self):
		fn = self._sold()
		bq.record_receipt(fn, 40000, mode="UPI")
		folio = self._folio(fn)
		out = bq.post_to_folio(fn, folio)
		self.assertEqual([p["amount"] for p in out["payments"]], [40000])
		before = (len(self._bill(folio).charges), len(self._bill(folio).payments))
		with self.assertRaises(frappe.ValidationError):
			bq.post_to_folio(fn, folio)
		for _i in range(2):
			self.sheet(fn).save(ignore_permissions=True)
			bq.follow_to_bill(self.sheet(fn))
		self.assertEqual(
			(len(self._bill(folio).charges), len(self._bill(folio).payments)), before)

	def test_money_already_on_the_bill_stays(self):
		fn = self._sold()
		bq.record_receipt(fn, 40000, mode="UPI")
		folio = self._folio(fn)
		bill = self._bill(folio)
		bill.append("payments", {"posting_date": nowdate(), "mode": "Cash",
		                         "payment_kind": "Payment", "amount": 1000})
		bill.save(ignore_permissions=True)
		bq.post_to_folio(fn, folio)
		self.assertEqual(sorted(p.amount for p in self._bill(folio).payments),
		                 [1000, 40000])

	def test_india_slab_rates_go_on_the_bill_as_quoted(self):
		fn = self._sold()
		bq.add_service(fn, self.f["led"])
		folio = self._folio(fn)
		bq.post_to_folio(fn, folio)
		rates = {c.description.split(" · ")[1].split(" (")[0]: c.gst_rate
		         for c in self._bill(folio).charges}
		self.assertEqual(rates["Test Buffet"], 5)
		self.assertEqual(rates["Test LED wall"], 18)
		self.assertEqual(rates["Service charge"], 5)
		self._assert_agrees(fn, folio)

	def test_a_backdated_receipt_lands_on_the_business_date(self):
		fn = self._sold()
		earlier = add_days(nowdate(), -3)
		bq.record_receipt(fn, 40000, mode="UPI", receipt_date=earlier)
		folio = self._folio(fn)
		bq.post_to_folio(fn, folio)
		pay = self._bill(folio).payments[0]
		booked = frappe.db.get_value(
			"Folio Ledger Entry", {"folio": folio, "source_name": pay.name},
			"business_date")
		self.assertEqual(str(pay.posting_date), str(booked))
		self.assertNotEqual(str(pay.posting_date), str(earlier))
		self.assertIn(str(earlier), pay.reference)

	def test_saving_a_billed_function_writes_no_money(self):
		fn = self._sold()
		folio = self._folio(fn)
		bq.post_to_folio(fn, folio)
		doc = self.sheet(fn)
		doc.append("receipts", {"receipt_date": nowdate(), "kind": "Payment",
		                        "mode": "UPI", "amount": 500})
		doc.save(ignore_permissions=True)
		self.assertEqual(self._bill(folio).payments, [])

	def test_a_bill_that_cannot_be_updated_does_not_lose_the_receipt(self):
		fn = self._sold()
		folio = self._folio(fn)
		bq.post_to_folio(fn, folio)
		with patch("kamra.banquet.follow_to_bill",
		           side_effect=frappe.ValidationError("boom")):
			bq.record_receipt(fn, 40000, mode="UPI", kind="Payment")
		self.assertEqual(self.sheet(fn).advance_received, 40000)

	def test_the_bill_is_updated_for_the_desk_and_for_a_payment_link(self):
		from kamra import banquet_ops as ops

		fn = self._sold()
		folio = self._folio(fn)
		bq.post_to_folio(fn, folio)
		for i, user in enumerate(("banquet.sales@test.local",
		                          "banquet.finance@test.local"), 1):
			frappe.set_user(user)  # nosemgrep: frappe-setuser -- controlled user context switch; target user is validated and scope-limited in this flow
			bq.record_receipt(fn, 1000, mode="UPI", kind="Payment")
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- controlled user context switch; target user is validated and scope-limited in this flow
			self.assertEqual(len(self._bill(folio).payments), i, user)
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- controlled user context switch; the gateway callback has no session user
		self.assertTrue(ops.settle_term_link(
			f"{ops.LINK_PREFIX}{fn}:none", f"plink_{fn}", 500))
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- controlled user context switch; target user is validated and scope-limited in this flow
		self.assertEqual(self._bill(folio).payments_total, 2500)

	def test_a_carried_refund_names_the_payment_it_undoes(self):
		fn = self._sold()
		bq.record_receipt(fn, 3000, mode="UPI")
		bq.record_receipt(fn, 2000, mode="Cash")
		folio = self._folio(fn)
		bq.post_to_folio(fn, folio)
		bq.record_receipt(fn, 4000, mode="UPI", kind="Refund")
		pays = self._bill(folio).payments
		left = {p.name: p.amount for p in pays if p.amount > 0}
		for p in pays:
			if p.amount < 0:
				left[p.refund_of] += p.amount
		self.assertEqual(sorted(left.values()), [0, 1000])
		self.assertEqual(frappe.db.count("Agent Action Log", {
			"action_type": "folio_payment", "reference_name": folio}), 4)

	def test_item_names_are_escaped_in_the_closed_bill_message(self):
		fn = self._sold()
		folio = self._folio(fn)
		bq.post_to_folio(fn, folio)
		frappe.db.set_value("Folio", folio, "status", "Closed")
		frappe.clear_messages()
		bq.record_receipt(fn, 100, mode="UPI", kind="Refund", reference="<b>x</b>")
		self.assertNotIn("<b>x", str(frappe.get_message_log()))


# ══ packages, templates and the signed contract (#67) ═══════════════════

class TestPackagesAndTemplates(BanquetTestCase):
	def _sold(self, pax=100):
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": pax})
		bq.add_menu(fn, self.f["menu"])
		bq.add_service(fn, self.f["led"])
		bq.add_service(fn, self.f["podium"])     # complimentary by default
		return fn

	def _totals(self, fn):
		d = self.sheet(fn)
		return (round(d.subtotal, 2), round(d.tax_amount, 2), round(d.grand_total, 2))

	def test_copied_lines_price_exactly_like_typed_ones(self):
		# the engine under packages and templates: no new doctype needed
		src = self.sheet(self._sold())
		typed = self._sold(pax=140)
		copied = enquiry(self.f)
		bq.update_function(copied, {"pax_guaranteed": 140})
		doc = self.sheet(copied)
		bq._copy_lines(doc, bq._reusable_lines(src))
		doc.save(ignore_permissions=True)
		self.assertEqual(self._totals(copied), self._totals(typed))
		menu = next(r for r in self.sheet(copied).items if r.item_type == "Menu")
		self.assertEqual(menu.qty, 140)          # follows this function's pax
		self.assertEqual(len([r for r in self.sheet(copied).items
		                      if r.item_type == "Venue Rental"]), 1)

	def test_a_package_applies_in_one_step_and_prices_like_typed_lines(self):
		saved = bq.save_package(self._sold(), "Gold Wedding")
		typed = self._sold(pax=150)
		fn = enquiry(self.f)
		bq.update_function(fn, {"pax_guaranteed": 150})
		bq.apply_package(fn, saved["name"])
		self.assertEqual(self._totals(fn), self._totals(typed))
		# the lines are ordinary lines: drop one and the quote follows
		doc = self.sheet(fn)
		led = next(r for r in doc.items if r.service_item == self.f["led"])
		bq.remove_item(fn, led.name)
		self.assertLess(self.sheet(fn).grand_total, doc.grand_total)

	def test_a_tax_inclusive_package_line_keeps_its_gross(self):
		led = self.f["led"]
		frappe.db.set_value("Banquet Service Item", led,
		                    {"rate": 11800, "rates_include_tax": 1})
		self.addCleanup(frappe.db.set_value, "Banquet Service Item", led,
		                {"rate": 40000, "rates_include_tax": 0})
		src = enquiry(self.f)
		bq.add_service(src, led)
		pkg = bq.save_package(src, "AV inclusive")["name"]
		fn = enquiry(self.f)
		bq.apply_package(fn, pkg)
		line = next(r for r in self.sheet(fn).items if r.service_item == led)
		self.assertAlmostEqual(line.net_amount, 10000, places=2)
		self.assertAlmostEqual(line.gst_amount, 1800, places=2)
		self.assertAlmostEqual(self.sheet(fn).grand_total, 50000 * 1.18 + 11800,
		                       places=2)
		cat = next(p for p in bq.banquet_catalogue(self.f["property"])["packages"]
		           if p["name"] == pkg)
		self.assertTrue(cat["rates_include_tax"])
		self.assertEqual(cat["flat"], 11800)

	def test_saving_under_the_same_name_replaces_the_package(self):
		first = bq.save_package(self._sold(), "Silver")
		src = enquiry(self.f)
		bq.add_service(src, self.f["led"])
		again = bq.save_package(src, "Silver")
		self.assertEqual(first["name"], again["name"])
		self.assertTrue(again["replaced"])
		self.assertEqual(len(frappe.get_doc("Banquet Package", again["name"]).items), 1)

	def test_the_hall_alone_is_not_a_package(self):
		with self.assertRaises(frappe.ValidationError):
			bq.save_package(enquiry(self.f), "Empty")

	def test_a_template_round_trips_into_a_new_enquiry(self):
		src = self._sold(pax=0)
		bq.update_function(src, {"setup_style": "Round Table", "beo_notes": "Mandap stage left",
		                         "service_charge_percent": 10, "requirements": "Veg buffet"})
		doc = self.sheet(src)
		frappe.get_doc({"doctype": "Banquet Function Task", "venue_booking": src,
		                "property": doc.property, "department": "F&B",
		                "title": "Mandap florist", "status": "Open",
		                "due_date": add_days(doc.event_date, -3)}).insert(ignore_permissions=True)
		tpl = bq.save_event_template(src, "Wedding 200 pax")["name"]

		fn = enquiry(self.f, attendees=0, customer_name="Next Couple", template=tpl)
		new = self.sheet(fn)
		self.assertEqual(new.attendees, 200)
		self.assertEqual(new.setup_style, "Round Table")
		self.assertEqual(new.beo_notes, "Mandap stage left")
		self.assertEqual(new.service_charge_percent, 10)
		self.assertEqual(self._totals(fn), self._totals(src))
		task = frappe.get_all("Banquet Function Task", filters={"venue_booking": fn},
		                      fields=["title", "department", "due_date"])
		self.assertEqual([(t.title, t.department) for t in task], [("Mandap florist", "F&B")])
		self.assertEqual(task[0].due_date, frappe.utils.getdate(add_days(new.event_date, -3)))

	def test_what_the_enquiry_says_beats_the_template(self):
		src = self._sold(pax=0)
		tpl = bq.save_event_template(src, "Wedding")["name"]
		fn = enquiry(self.f, attendees=150, requirements="Jain menu", template=tpl)
		new = self.sheet(fn)
		self.assertEqual(new.attendees, 150)
		self.assertEqual(new.requirements, "Jain menu")


class TestSignedContract(BanquetTestCase):
	def test_marking_signed_records_when_and_who(self):
		fn = enquiry(self.f)
		bq.record_contract(fn, signed_on=nowdate(), signed_by="Mr Rao")
		doc = self.sheet(fn)
		self.assertEqual(str(doc.contract_signed_on), nowdate())
		self.assertEqual(doc.contract_signed_by, "Mr Rao")
		self.assertEqual(doc.contract_recorded_by, "Administrator")

	def test_signed_clears_the_unsigned_alert_and_unmarking_brings_it_back(self):
		fn = enquiry(self.f)
		doc = self.sheet(fn)
		doc.status = "Confirmed"
		doc.event_date = add_days(nowdate(), 5)
		self.assertIn("contract_unsigned", [a["kind"] for a in bq._function_alerts(doc)])
		bq.record_contract(fn)
		doc = self.sheet(fn)
		doc.status = "Confirmed"
		doc.event_date = add_days(nowdate(), 5)
		self.assertNotIn("contract_unsigned", [a["kind"] for a in bq._function_alerts(doc)])
		bq.record_contract(fn, signed=0)
		self.assertIsNone(self.sheet(fn).contract_signed_on)

	def test_a_contract_cannot_be_signed_tomorrow(self):
		with self.assertRaises(frappe.ValidationError):
			bq.record_contract(enquiry(self.f), signed_on=add_days(nowdate(), 1))


# ══ recipes keep to their own property's ingredients ═════════════════════

class TestForeignIngredients(BanquetTestCase):
	"""A new line can't use another property's ingredient; a line saved before
	that rule existed doesn't stop the dish from saving, and the v48 patch
	moves it to the same-named ingredient at home."""

	def setUp(self):
		super().setUp()
		self.other = "UT Recipe Other Hotel"
		if not frappe.db.exists("Property", self.other):
			frappe.get_doc({"doctype": "Property", "property_name": self.other}).insert(
				ignore_permissions=True)
		self.tag = frappe.generate_hash(length=6)

	def ingredient(self, prop, name):
		return frappe.get_doc({"doctype": "Ingredient", "property": prop, "ingredient_name": name,
		                       "uom": "g", "cost_per_unit": 10}).insert(ignore_permissions=True).name

	def old_dish(self, *foreign):
		"""A dish saved before the rule, its lines at another property's ingredients."""
		name = bq.save_dish(PROPERTY, f"UT Old Dish {self.tag}",
		                    recipe=[{"ingredient": self.f["onion"], "qty": 1}] * len(foreign))["name"]
		rows = frappe.get_all("Menu Item Ingredient", pluck="name", order_by="idx",
		                      filters={"parent": name, "parenttype": "Banquet Dish"})
		for row, ing in zip(rows, foreign, strict=True):
			frappe.db.set_value("Menu Item Ingredient", row, "ingredient", ing)
		return name

	def test_an_old_dish_with_a_foreign_line_still_saves_and_recosts(self):
		dish = self.old_dish(self.ingredient(self.other, f"UT Their Salt {self.tag}"))
		doc = frappe.get_doc("Banquet Dish", dish)
		doc.description = "edited elsewhere"
		doc.save(ignore_permissions=True)
		frappe.db.set_value("Banquet Dish", dish, "cost_per_portion", 0)
		self.assertTrue(bq.recost_dishes(PROPERTY)["ok"])
		self.assertTrue(frappe.db.get_value("Banquet Dish", dish, "cost_per_portion"))

	def test_a_new_foreign_line_is_refused(self):
		theirs = self.ingredient(self.other, f"UT Their Salt {self.tag}")
		dish = self.old_dish(self.ingredient(self.other, f"UT Their Pepper {self.tag}"))
		doc = frappe.get_doc("Banquet Dish", dish)
		doc.append("recipe", {"ingredient": theirs, "qty": 1})
		with self.assertRaisesRegex(frappe.ValidationError, "another property"):
			doc.save(ignore_permissions=True)
		doc.reload()
		doc.recipe[0].ingredient = theirs  # an old line switched to another foreign one
		with self.assertRaisesRegex(frappe.ValidationError, "another property"):
			doc.save(ignore_permissions=True)
		# the endpoint is strict for every line it is sent, old ones too
		with self.assertRaisesRegex(frappe.ValidationError, "another property"):
			bq.save_dish(PROPERTY, "UT Edited", name=dish,
			             recipe=[{"ingredient": doc.recipe[0].ingredient, "qty": 1}])

	def test_the_patch_moves_a_same_named_line_and_lists_the_rest(self):
		from kamra.patches.v48.remap_foreign_recipe_ingredients import execute
		ours = self.ingredient(PROPERTY, f"UT Basil {self.tag}")
		twin = self.ingredient(self.other, f"  ut BASIL {self.tag} ")
		lone = self.ingredient(self.other, f"UT Saffron {self.tag}")
		dish = self.old_dish(twin, lone)
		execute()
		execute()  # twice is harmless
		self.assertEqual(frappe.get_all("Menu Item Ingredient", pluck="ingredient", order_by="idx",
		                                filters={"parent": dish, "parenttype": "Banquet Dish"}),
		                 [ours, lone])
		log = frappe.get_last_doc("Error Log", filters={"method": ["like", "Recipe lines using another%"]})
		self.assertIn(f"Banquet Dish {dish} ({PROPERTY}): {lone}", log.error)
		self.assertNotIn(twin, log.error)

	def test_the_patch_recosts_a_dish_whose_line_moved(self):
		from kamra.patches.v48.remap_foreign_recipe_ingredients import execute
		ours = self.ingredient(PROPERTY, f"UT Thyme {self.tag}")
		frappe.db.set_value("Ingredient", ours, "cost_per_unit", 37)
		dish = self.old_dish(self.ingredient(self.other, f"UT Thyme {self.tag}"))
		frappe.db.set_value("Banquet Dish", dish, "cost_per_portion", 10)  # priced off theirs
		execute()
		self.assertEqual(frappe.db.get_value("Banquet Dish", dish, "cost_per_portion"), 37)
