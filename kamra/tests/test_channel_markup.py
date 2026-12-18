"""Channel terms: a markup per provider rate plan, a cap on the rooms a
channel may sell, and rooms kept back for direct sales. Only the channel
push changes; the desk and the booking page keep the plain price and every
free room."""

from decimal import Decimal

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from kamra.tests.test_channex_outbox import _AriFixture, _AriWorkerMixin, day


class ChannelPriceTestCase(UnitTestCase):
	def test_percent_amount_and_no_price(self):
		from kamra.channel_manager import channel_price
		pct = {"markup_type": "Percent", "markup_value": 15}
		self.assertEqual(channel_price(Decimal("100"), pct), Decimal("115.00"))
		self.assertEqual(channel_price(99.99, pct), Decimal("114.99"))  # 114.9885, half up
		self.assertEqual(channel_price(Decimal("100"), {"markup_type": "Amount", "markup_value": 12.5}),
		                 Decimal("112.50"))
		for none in (None, 0, 0.0):
			self.assertEqual(channel_price(none, pct), none)
		self.assertEqual(channel_price(Decimal("100"), {"markup_type": "", "markup_value": 10}), Decimal("100"))
		self.assertEqual(channel_price(Decimal("100"), {"markup_type": "Percent", "markup_value": 0}), Decimal("100"))


class ChannelTermsTestCase(_AriFixture, IntegrationTestCase):
	def mapping(self, rate_id: str):
		return frappe.get_doc("Channel Room Mapping", {"connection": self.conn.name, "external_rate_id": rate_id})

	def set_terms(self, rate_id: str, **values):
		doc = self.mapping(rate_id)
		doc.update(values)
		doc.save(ignore_permissions=True)

	def test_markup_reaches_the_channel_rates_only(self):
		from kamra import channel_ari
		from kamra.pricing import quote
		self.set_terms("rp-twin-bar", markup_type="Percent", markup_value=15)
		self.set_terms("rp-twin-bb", markup_type="Amount", markup_value=10)
		cells = channel_ari._cells(self.conn, "restrictions", [(day(2), day(3))])
		self.assertEqual(cells["rp-twin-bar"][day(2)]["rate"], Decimal("115.00"))  # 100 + 15%
		self.assertEqual(cells["rp-twin-bb"][day(2)]["rate"], Decimal("130.00"))   # 120 + 10
		self.assertEqual(cells["rp-double-bar"][day(2)]["rate"], Decimal("120.00"))  # no markup
		# the desk and the booking page quote the plain price
		q = quote(self.property, self.twin, day(2), day(3), 2, 0, check_restrictions=False)
		self.assertEqual(float(q["room_total"]), 100.0)

	def test_rates_per_occupancy_are_marked_up_each(self):
		"""The shape #910 sends for a plan sold at several occupancies."""
		from kamra import channel_ari
		self.set_terms("rp-twin-bar", markup_type="Percent", markup_value=10)
		cells = {"rp-twin-bar": {day(1): {"rates": [{"occupancy": 1, "rate": Decimal("80")},
		                                            {"occupancy": 2, "rate": Decimal("100")}],
		                                  "stop_sell": False}},
		         "rp-twin-bb": {day(1): {"stop_sell": True}}}
		channel_ari._mark_up(self.conn.name, cells)
		self.assertEqual([r["rate"] for r in cells["rp-twin-bar"][day(1)]["rates"]],
		                 [Decimal("88.00"), Decimal("110.00")])
		self.assertEqual(cells["rp-twin-bb"][day(1)], {"stop_sell": True})

	def test_hold_back_then_cap(self):
		from kamra import channel_ari
		frappe.db.set_value("Room Type", self.twin, "channel_hold_back", 2)
		self.book(self.twin, 2)
		cells = channel_ari.availability_cells(self.conn, day(1), day(2))
		self.assertEqual({d: v["availability"] for d, v in cells["rt-twin"].items()},
		                 {day(1): 6, day(2): 5})  # 8 - 2 kept, 7 - 2 kept
		# the smallest cap of the mappings on that provider room wins
		self.set_terms("rp-twin-bar", max_rooms=5)
		self.set_terms("rp-twin-bb", max_rooms=3)
		cells = channel_ari.availability_cells(self.conn, day(1), day(2))
		self.assertEqual({d: v["availability"] for d, v in cells["rt-twin"].items()},
		                 {day(1): 3, day(2): 3})
		self.assertEqual(cells["rt-double"][day(1)], {"availability": 4})

	def test_hold_back_never_goes_below_zero_and_the_desk_still_sells(self):
		from frappe.utils import add_days

		from kamra import channel_ari
		from kamra.api import _available_rooms_raw
		frappe.db.set_value("Room Type", self.double, "channel_hold_back", 10)
		cells = channel_ari.availability_cells(self.conn, day(1), day(1))
		self.assertEqual(cells["rt-double"][day(1)], {"availability": 0})
		self.assertEqual(len(_available_rooms_raw(self.property, self.double, day(1), add_days(day(1), 1))), 4)

	def test_seam_snapshot_marks_up_and_ical_does_not(self):
		"""Providers without the outbox (STAAH, AioSell) push ari_snapshot;
		an iCal feed (no connection) keeps every room and no markup."""
		from kamra.channel_manager import _mappings, ari_snapshot
		self.set_terms("rp-double-bar", markup_type="Percent", markup_value=20, max_rooms=1)
		frappe.db.set_value("Room Type", self.double, "channel_hold_back", 1)
		rows = {r["external_rate_id"]: r for r in ari_snapshot(self.property, self.conn.name, days=1, start=day(1))}
		self.assertEqual(rows["rp-double-bar"]["days"][0], {"date": day(1), "available": 1, "rate": 144.0})
		self.assertEqual(rows["rp-twin-bar"]["days"][0]["rate"], 100.0)
		plain = ari_snapshot(self.property, None, days=1, start=day(1), mappings=_mappings(self.conn.name))
		double = next(r for r in plain if r["external_rate_id"] == "rp-double-bar")
		self.assertEqual(double["days"][0], {"date": day(1), "available": 4, "rate": 120.0})

	def test_negative_terms_are_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.set_terms("rp-twin-bar", markup_type="Percent", markup_value=-5)
		with self.assertRaises(frappe.ValidationError):
			self.set_terms("rp-twin-bar", max_rooms=-1)


class ChannelTermsOutboxTestCase(_AriWorkerMixin, IntegrationTestCase):
	BASELINE_DAYS = 3

	def test_markup_change_is_sent_and_remembered_marked_up(self):
		"""What Channex gets and Channel ARI State keeps (the rate parity
		check compares against it) is the marked-up price."""
		doc = frappe.get_doc("Channel Room Mapping", {"connection": self.conn.name,
		                                              "external_rate_id": "rp-twin-bar"})
		doc.markup_type, doc.markup_value = "Percent", 15
		doc.save(ignore_permissions=True)
		self.flush()
		self.assertEqual(self.sent("restrictions", "rp-twin-bar")[day(1)]["rate"], "115.00")
		self.assertEqual(self.sent("restrictions", "rp-twin-bb")[day(1)]["rate"], "120.00")
		posted = {v["rate"] for call in self.fake.posts("restrictions") for v in call
		          if v["rate_plan_id"] == "rp-twin-bar" and "rate" in v}
		self.assertEqual(posted, {"115.00"})

	def test_hold_back_change_queues_availability(self):
		rt = frappe.get_doc("Room Type", self.twin)
		rt.channel_hold_back = 3
		rt.save(ignore_permissions=True)
		self.flush()
		self.assertEqual(self.sent("availability", "rt-twin")[day(1)]["availability"], 5)
