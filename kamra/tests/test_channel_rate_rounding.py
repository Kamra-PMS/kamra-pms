"""The price sent to a channel is rounded once, after its markup.

Kamra keeps the exact pre-tax rate and the mapping's markup goes on top of it.
Cut to cents before the markup, a 550,000 night went out as 549,999.99 and a
100.00 one as 99.99. Checked for currencies with none, two and three decimals,
on each adapter's own output."""

import re
from decimal import Decimal
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from kamra import channel_manager as cm
from kamra.channels import aiosell, channex, staah
from kamra.tests.test_channel_parity_content import ContentChannex
from kamra.tests.test_channex_outbox import _AriWorkerMixin, day


class ChannelPriceRoundingTestCase(UnitTestCase):
	def test_rounded_once_half_up(self):
		pct = {"markup_type": "Percent", "markup_value": 21}
		exact = Decimal(550000) / Decimal("1.21")
		self.assertEqual(cm.channel_price(exact, pct), Decimal(550000))
		self.assertEqual(cm.channel_price(Decimal("100.125"), {}), Decimal("100.13"))

	def test_a_half_cent_is_not_lost_in_the_division(self):
		"""65.00 with 10% tax inside, plus 39.15%, is 82.225 exactly; backing
		the tax out and putting it on again gives 82.22499999999999."""
		net = float(Decimal(65) / Decimal("1.1"))
		self.assertEqual(cm.channel_price(net, {"markup_type": "Percent", "markup_value": 39.15}),
		                 Decimal("82.23"))


class SentPriceTestCase(_AriWorkerMixin, IntegrationTestCase):
	"""Indonesia's room tax is a flat 10% and the levy 10%, so a price with
	both inside is net x 1.21 and a 21% markup puts the shown price back."""

	BASELINE_DAYS = 3

	def hotel(self, currency, price, markup=0, kind="Percent", tax=1, levy=1, levy_taxable=1):
		frappe.db.set_value("Property", self.property, {
			"country": "Indonesia", "currency": currency, "rates_include_tax": tax,
			"rates_include_levy": levy, "room_levy_percent": 10 if levy else 0,
			"room_levy_taxable": levy_taxable})
		frappe.clear_document_cache("Property", self.property)
		frappe.db.set_value("Room Type", self.twin, "base_price", price)
		frappe.clear_document_cache("Room Type", self.twin)
		self.markup(markup, kind)

	def markup(self, value, kind="Percent"):
		frappe.db.set_value("Channel Room Mapping", self.bar(), {
			"markup_type": kind if value else "", "markup_value": value})

	def bar(self):
		return frappe.db.get_value("Channel Room Mapping", {
			"connection": self.conn.name, "external_rate_id": "rp-twin-bar"})

	def channex_sends(self, forget=True):
		"""The Twin BAR price of day 1, as posted to Channex."""
		if forget:
			self.ari._forget(self.conn.name, "restrictions", "rp-twin-bar")
		self.fake.calls.clear()
		self.ari._queue(self.conn.name, self.property, day(1), day(1), "restrictions", "test", False)
		self.flush()
		return [v.get("rate", v.get("rates")) for call in self.fake.posts("restrictions") for v in call
		        if v["rate_plan_id"] == "rp-twin-bar" and ("rate" in v or "rates" in v)]

	def snapshot(self):
		return [r for r in cm.ari_snapshot(self.property, self.conn.name, days=1, start=day(1))
		        if r["external_rate_id"] == "rp-twin-bar"]

	def aiosell_sends(self):
		_inv, rates = aiosell.build_push_bodies("H", self.snapshot())
		return rates[0]["rates"][0]["rate"]

	def staah_sends(self):
		self.conn.endpoint = "https://staah.test"
		with patch("kamra.webhooks.safe_post", return_value=frappe._dict(status_code=200)) as post:
			ok, detail = staah.push_ari(self.conn, self.snapshot())
		self.assertTrue(ok, detail)
		return re.search(r"<Rate>(.*?)</Rate>", post.call_args.kwargs["data"]).group(1)

	def test_the_shown_price_comes_back_whole(self):
		"""The markup that puts tax and levy back gives the price the hotel
		typed, in each currency. Channex gets the room alone (21% back on);
		the snapshot of AioSell and STAAH carries the levy (10% back on)."""
		for currency, price in (("IDR", 550000), ("IDR", 300000), ("IDR", 12500000), ("JPY", 10000),
		                        ("JPY", 18700), ("EUR", 100), ("EUR", 89.9), ("USD", 249), ("KWD", 25.5)):
			with self.subTest(currency=currency, price=price):
				self.hotel(currency, price, 21)
				self.assertEqual(self.channex_sends(), [f"{price:.2f}"])
				self.markup(10)
				self.assertEqual(self.aiosell_sends(), price)
				self.assertEqual(float(self.staah_sends()), price)

	def test_tax_inside_without_a_levy_and_an_untaxed_levy(self):
		self.hotel("EUR", 100, 10, levy=0)  # 90.909091 + 10%
		self.assertEqual(self.channex_sends(), ["100.00"])
		self.assertEqual(self.aiosell_sends(), 100)
		# 1.20 inside: net 250,000; the snapshot carries 250,000 + 25,000 / 1.10
		self.hotel("IDR", 300000, 20, levy_taxable=0)
		self.assertEqual(self.channex_sends(), ["300000.00"])
		self.markup(10)
		self.assertEqual(self.aiosell_sends(), 300000)

	def test_an_amount_on_top(self):
		self.hotel("IDR", 550000, 25000.5, "Amount")  # 454,545.454545 + 25,000.5
		self.assertEqual(self.channex_sends(), ["479545.95"])
		self.assertEqual(self.aiosell_sends(), 525000.5)

	def test_without_a_markup_the_price_is_the_one_sent_before(self):
		"""The pre-tax price keeps two decimals even where the currency has
		none: the channel puts the tax on it, and 9,091 yen would come to
		10,000.1 where 9,090.91 comes to 10,000."""
		for currency, price, channex_rate, seam_rate in (
				("IDR", 550000, "454545.45", 500000), ("JPY", 10000, "8264.46", 9090.91),
				("EUR", 100, "82.64", 90.91), ("KWD", 25.5, "21.07", 23.18)):
			with self.subTest(currency=currency):
				self.hotel(currency, price)
				self.assertEqual(self.channex_sends(), [channex_rate])
				self.assertEqual(self.aiosell_sends(), seam_rate)
				self.assertEqual(float(self.staah_sends()), seam_rate)

	def test_prices_before_tax_are_sent_as_typed(self):
		for currency, price, markup, sent in (("IDR", 550000, 0, "550000.00"), ("JPY", 12345, 0, "12345.00"),
		                                      ("USD", 99.99, 15, "114.99"), ("IDR", 550000, 21, "665500.00")):
			with self.subTest(currency=currency, markup=markup):
				self.hotel(currency, price, markup, tax=0, levy=0)
				self.assertEqual(self.channex_sends(), [sent])
				self.assertEqual(self.aiosell_sends(), float(sent))

	def test_each_occupancy_is_rounded_once(self):
		self.hotel("IDR", 550000, 21)
		frappe.db.set_value("Room Type", self.twin, "single_occupancy_price", 300000)
		frappe.clear_document_cache("Room Type", self.twin)
		frappe.db.set_value("Channel Room Mapping", self.bar(), "occupancies", "1,2")
		self.assertEqual(self.channex_sends(), [[{"occupancy": 1, "rate": "300000.00"},
		                                         {"occupancy": 2, "rate": "550000.00"}]])

	def test_dinars_go_out_with_two_decimals(self):
		"""10.255 dinars: no channel is known to take the fils."""
		self.hotel("KWD", 10.255, 21)
		self.assertEqual(self.channex_sends(), ["10.26"])
		self.assertEqual(self.channex_sends(forget=False), [])
		self.assertEqual(self.parity("10.26"), [])

	def parity(self, held):
		fake = ContentChannex()
		fake.rates = {"rp-twin-bar": {day(1): {"rate": held}}}
		with patch.object(channex, "_send", side_effect=fake):
			out = cm.rate_parity(self.conn.name, date_from=day(1), days=1)
		return [b for b in out["breaks"] if b["external_rate_id"] == "rp-twin-bar"]

	def test_after_the_update_only_a_price_that_differs_is_sent_again(self):
		"""Channel ARI State as the version before wrote it."""
		def remembered(rate):
			self.ari._remember(self.conn.name, "restrictions", {
				"rp-twin-bar": {day(1): {"rate": rate, "stop_sell": False}}})
		self.hotel("IDR", 550000, 21)
		remembered("549999.99")
		self.assertEqual(self.channex_sends(forget=False), ["550000.00"])
		self.assertEqual(self.channex_sends(forget=False), [])
		self.assertEqual(self.parity("550000"), [])
		self.assertEqual(len(self.parity("549999.99")), 1)
		for currency, price, markup, before in (("IDR", 550000, 0, "454545.45"), ("JPY", 10000, 0, "8264.46"),
		                                        ("KWD", 10.255, 0, "8.48"), ("USD", 121, 21, "121.00")):
			with self.subTest(currency=currency):
				self.hotel(currency, price, markup)
				remembered(before)
				self.assertEqual(self.channex_sends(forget=False), [])
