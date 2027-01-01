"""Meal plans on the channels. A mapped provider rate plan can say which meal
plan it includes (EP, CP, MAP, AP): the price sent is then the room and the
meal together, and a booking that comes back is saved with that meal plan, its
meal on a line of its own, out of the channel's total."""

from __future__ import annotations

import frappe

from kamra import channel_ari
from kamra import channel_manager as cm
from kamra.tests.audit_fixtures import PROP_A, TODAY, d
from kamra.tests.test_rate_plan_meals import RatePlanMealsCase


class ChannelMealsCase(RatePlanMealsCase):
	PROVIDER = "Channex"
	MARKUP = 21  # puts back the tax and the levy a hotel's own prices hold

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.channel_ari", "kamra.channel_manager")
		self.conn = frappe.get_doc({
			"doctype": "Channel Manager Connection", "property": PROP_A, "provider": self.PROVIDER,
			"active": 1, "external_property_id": "cx-meals", "webhook_secret": "ut-hook",
			"ari_batch_seconds": 0}).insert(ignore_permissions=True)

	def map(self, rate_id, meal="CP", plan=None, occupancies=None, **kw):
		return frappe.get_doc({
			"doctype": "Channel Room Mapping", "connection": self.conn.name, "room_type": self.rt,
			"external_room_id": "rt-1", "external_rate_id": rate_id, "rate_plan": plan,
			"meal_plan_code": meal, "occupancies": occupancies,
			**({"markup_type": "Percent", "markup_value": self.MARKUP} if self.MARKUP else {}),
			**kw}).insert(ignore_permissions=True)

	def sent(self, rate_id, night=1):
		"""What goes out for one night, markup included."""
		return channel_ari._cells(self.conn, "restrictions", [(d(night), d(night))])[rate_id][d(night)]

	def price(self, rate_id):
		return float(self.sent(rate_id)["rate"])


class TestPriceSent(ChannelMealsCase):
	def test_room_and_breakfast_go_out_as_one_price(self):
		frappe.get_doc({"doctype": "Meal Plan", "property": PROP_A, "code": "EP"}).insert()
		self.map("cp")
		self.map("ep", meal="EP")
		self.map("plain", meal=None)
		self.assertAlmostEqual(self.price("cp"), 430000, delta=0.02)
		self.assertAlmostEqual(self.price("ep"), 330000, delta=0.02)
		self.assertAlmostEqual(self.price("plain"), 330000, delta=0.02)

	def test_each_guest_count_pays_its_own_breakfasts(self):
		self.map("cp", occupancies="1,2,3")
		self.assertEqual([(r["occupancy"], round(float(r["rate"]))) for r in self.sent("cp")["rates"]],
		                 [(1, 380000), (2, 430000), (3, 480000)])

	def test_a_rate_plan_moves_the_room_and_the_meal_only_when_ticked(self):
		self.map("nr", plan=self.plan(meals=0))
		self.map("nrm", plan=self.plan("NRM"))
		self.assertAlmostEqual(self.price("nr"), 297000 + 100000, delta=0.02)
		self.assertAlmostEqual(self.price("nrm"), 297000 + 90000, delta=0.02)

	def test_two_meal_plans_of_one_hotel(self):
		frappe.get_doc({"doctype": "Meal Plan", "property": PROP_A, "code": "MAP",
		                "price_per_adult": 120000}).insert()
		self.map("cp")
		self.map("map", meal="MAP")
		self.assertAlmostEqual(self.price("cp"), 430000, delta=0.02)
		self.assertAlmostEqual(self.price("map"), 570000, delta=0.02)

	def test_never_sold_without_the_price_of_its_meal(self):
		mapping = self.map("cp")
		frappe.db.set_value("Channel Room Mapping", mapping.name, "meal_plan_code", "AP")
		self.assertEqual(self.sent("cp"), {"stop_sell": True})

	def test_a_switched_off_meal_plan_keeps_its_price(self):
		self.map("cp")
		frappe.db.set_value("Meal Plan", self.cp, "disabled", 1)
		self.assertAlmostEqual(self.price("cp"), 430000, delta=0.02)

	def test_a_new_meal_price_is_queued(self):
		self.map("cp")
		frappe.db.delete("Channel ARI Outbox", {"connection": self.conn.name})
		doc = frappe.get_doc("Meal Plan", self.cp)
		doc.price_per_adult = 60000
		doc.save()
		rows = frappe.get_all("Channel ARI Outbox", filters={"connection": self.conn.name}, pluck="kinds")
		self.assertEqual(rows, ["restrictions"])
		self.assertAlmostEqual(self.price("cp"), 450000, delta=0.02)


class TestMappingChecks(ChannelMealsCase):
	def test_the_hotel_must_have_that_meal_plan(self):
		with self.assertRaisesRegex(frappe.ValidationError, "MAP"):
			self.map("x", meal="MAP")

	def test_a_meal_plan_sold_on_a_channel_cannot_be_deleted_or_renamed(self):
		self.map("cp")
		with self.assertRaisesRegex(frappe.ValidationError, "OTA Room Mappings"):
			frappe.delete_doc("Meal Plan", self.cp)
		doc = frappe.get_doc("Meal Plan", self.cp)
		doc.code = "AP"
		with self.assertRaisesRegex(frappe.ValidationError, "OTA Room Mappings"):
			doc.save()

	def test_a_meal_plan_no_channel_sells_can_go(self):
		self.map("plain", meal=None)
		frappe.delete_doc("Meal Plan", self.cp)
		self.assertFalse(frappe.db.exists("Meal Plan", self.cp))


class TestPriceSentBeforeTax(ChannelMealsCase):
	"""Prices before tax, room and food at different rates: the guest still
	pays on the channel what the hotel's own desk asks."""
	PROP = {"rates_include_tax": 0, "rates_include_levy": 0, "room_levy_percent": 0,
	        "country": "India", "currency": "INR", "gst_mode": "Slab"}
	ROOM, MEAL, MARKUP = 2000, 200, 0

	def test_with_the_room_tax_on_top_it_is_the_desk_price(self):
		from kamra.pricing import quote
		self.map("cp")
		q = quote(PROP_A, self.rt, d(1), d(2), 2, 0, self.cp, None)
		gst = q["nightly"][0]["gst_rate"]
		self.assertGreater(gst, 0)
		self.assertAlmostEqual(self.price("cp") * (1 + gst / 100), q["amount_after_tax"], delta=0.02)


class TestSnapshotProviders(ChannelMealsCase):
	"""AioSell and STAAH take a whole snapshot, tax not in it."""
	PROVIDER = "AioSell"
	MARKUP = 0

	def test_the_meal_is_in_the_snapshot_rate(self):
		self.map("cp")
		self.map("plain", meal=None)
		rows = {r["external_rate_id"]: r["days"][0]["rate"]
		        for r in cm.ari_snapshot(PROP_A, self.conn.name, days=1, start=d(1))}
		self.assertAlmostEqual(rows["plain"], 300000, delta=0.02)  # the levy goes, the 10% tax does not
		self.assertAlmostEqual(rows["cp"] * 1.1, 430000, delta=0.05)

	def test_no_meal_price_no_rate(self):
		mapping = self.map("cp")
		frappe.db.set_value("Channel Room Mapping", mapping.name, "meal_plan_code", "AP")
		rows = cm.ari_snapshot(PROP_A, self.conn.name, days=1, start=d(1))
		self.assertEqual(rows[0]["days"][0]["rate"], 0)
