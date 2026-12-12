"""Rate parity and content push (#559). No HTTP: a FakeChannex stands in for
channex._send and answers the documented endpoints (GET /restrictions, GET /
PUT /properties/:id and /room_types/:id, GET .../facilities/options)."""

import copy
from decimal import Decimal
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from kamra import channel_manager
from kamra.channels import channex
from kamra.tests.test_channex_outbox import FakeChannex, _AriFixture, day


class ContentChannex(FakeChannex):
	def __init__(self):
		super().__init__()
		self.rates: dict = {}
		self.photos = {"properties/cx-test": [{"id": "old-1", "url": "https://cdn.channex/old.jpg"}]}
		self.refuse: dict = {}

	def __call__(self, conn, method, path, *, params=None, payload=None):
		if method == "GET" and path == "restrictions":
			self.calls.append((method, path, copy.deepcopy(params), None))
			return {"data": self.rates}, {}
		if path.endswith("facilities/options"):
			self.calls.append((method, path, None, None))
			titles = ["Free WiFi", "Parking"] if path.startswith("property") else ["Air conditioning"]
			return {"data": [{"id": f"f-{t}", "attributes": {"id": f"f-{t}", "title": t}} for t in titles]}, {}
		if path.startswith(("properties/", "room_types/")) and method in ("GET", "PUT"):
			self.calls.append((method, path, None, copy.deepcopy(payload)))
			if method == "PUT":
				body = next(iter(payload.values()))
				refused = self.refuse.get(path)
				if refused and refused[0] in (body.get("content") or {}):
					raise channex.ChannexError(422, refused[1])
			return {"data": {"id": path.split("/")[1], "attributes": {
				"content": {"photos": self.photos.get(path, [])}}}}, {}
		return super().__call__(conn, method, path, params=params, payload=payload)

	def puts(self, path):
		return [p for m, pth, _, p in self.calls if m == "PUT" and pth == path]


class RateParityTestCase(_AriFixture, IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.fake = ContentChannex()
		from kamra import channel_ari
		channel_ari._remember(self.conn.name, "restrictions", {
			"rp-twin-bar": {day(0): {"rate": Decimal("100.00")}, day(1): {"rate": Decimal("100.00")},
			                day(2): {"stop_sell": True}},
			"rp-double-bar": {day(0): {"rate": Decimal("120.00")}}})

	def parity(self, **kw):
		with patch.object(channex, "_send", side_effect=self.fake):
			return channel_manager.rate_parity(self.conn.name, date_from=day(0), days=3, **kw)

	def test_lists_a_different_rate_and_a_missing_one(self):
		self.fake.rates = {"rp-twin-bar": {day(0): {"rate": "100.00"}, day(1): {"rate": "95.50"},
		                                   day(2): {"rate": "80.00"}}}
		out = self.parity()
		self.assertTrue(out["supported"])
		self.assertEqual(out["checked"], 3)  # stop-sell and never-sent days are not compared
		got = {(b["external_rate_id"], b["date"]): (b["kamra_rate"], b["channel_rate"]) for b in out["breaks"]}
		self.assertEqual(got, {("rp-twin-bar", day(1)): (100.0, 95.5), ("rp-double-bar", day(0)): (120.0, None)})
		self.assertEqual(out["breaks"][0]["room_type"], self.double)  # by date, then room type
		params = self.fake.calls[0][2]
		self.assertEqual((params["filter[property_id]"], params["filter[restrictions]"],
		                  params["filter[date][gte]"], params["filter[date][lte]"]), ("cx-test", "rate", day(0), day(2)))

	def test_equal_rates_written_differently_are_no_break(self):
		self.fake.rates = {"rp-twin-bar": {day(0): {"rate": "100"}, day(1): {"rate": "100.0"}},
		                   "rp-double-bar": {day(0): {"rate": "120.00"}}}
		self.assertEqual(self.parity()["breaks"], [])

	def test_a_provider_without_a_rate_read_says_so(self):
		frappe.db.set_value("Channel Manager Connection", self.conn.name, "provider", "AioSell")
		out = channel_manager.rate_parity(self.conn.name)
		self.assertFalse(out["supported"])
		self.assertIn("AioSell", out["detail"])


class ContentPushTestCase(_AriFixture, IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.fake = ContentChannex()
		prop = frappe.get_doc("Property", self.property)
		prop.showcase_description = "<p>By the sea.</p>"
		prop.property_amenities = "Free WiFi, Parking, Helipad"
		prop.hero_image = "/files/hero.jpg"
		prop.append("gallery", {"url": "/private/files/secret.jpg", "caption": "Private"})
		prop.save(ignore_permissions=True)
		frappe.db.set_value("Room Type", self.twin, {"description": "Two beds", "amenities": "Air conditioning",
		                                             "image": "https://img.example/twin.jpg"})

	def push(self):
		with patch.object(channex, "_send", side_effect=self.fake):
			return channel_manager.push_content(self.conn.name)

	def test_reports_each_item_and_replaces_photos(self):
		out = self.push()
		self.assertTrue(out["supported"])
		rows = {(r["target"], r["item"], r["status"]) for r in out["report"]}
		self.assertIn(("property", "description", "accepted"), rows)
		self.assertIn(("property", "photos", "accepted"), rows)
		self.assertIn(("property", "amenities", "accepted"), rows)
		self.assertIn(("property", "amenities", "rejected"), rows)  # Helipad: no such facility
		self.assertIn(("property", "photos", "rejected"), rows)  # the private file
		self.assertIn((self.twin, "description", "accepted"), rows)
		self.assertIn((self.twin, "amenities", "accepted"), rows)
		self.assertNotIn(self.double, {r["target"] for r in out["report"]})  # nothing to send for it

		puts = self.fake.puts("properties/cx-test")
		self.assertIn({"property": {"content": {"description": "By the sea."}}}, puts)
		self.assertIn({"property": {"facilities": ["f-Free WiFi", "f-Parking"]}}, puts)
		photos = next(p["property"]["content"]["photos"] for p in puts if "photos" in str(p))
		self.assertEqual(photos[0], {"id": "old-1", "url": "https://cdn.channex/old.jpg", "is_removed": True})
		self.assertTrue(photos[1]["url"].endswith("/files/hero.jpg") and photos[1]["url"].startswith("http"))
		self.assertEqual(len(photos), 2)  # the private file is not sent
		self.assertIn({"room_type": {"content": {"description": "Two beds"}}}, self.fake.puts("room_types/rt-twin"))
		self.assertEqual(out["accepted"] + out["rejected"], len(out["report"]))

	def test_a_refused_item_does_not_stop_the_others(self):
		self.fake.refuse = {"properties/cx-test": ("description", "{'description': ['too long']}")}
		out = self.push()
		rows = {(r["target"], r["item"]): r for r in out["report"] if not r.get("url")}
		self.assertEqual(rows[("property", "description")]["status"], "rejected")
		self.assertIn("too long", rows[("property", "description")]["detail"])
		self.assertEqual(rows[("property", "photos")]["status"], "accepted")
		self.assertEqual(rows[(self.twin, "description")]["status"], "accepted")

	def test_a_provider_without_a_content_api_says_so(self):
		frappe.db.set_value("Channel Manager Connection", self.conn.name, "provider", "STAAH")
		out = channel_manager.push_content(self.conn.name)
		self.assertFalse(out["supported"])
		self.assertEqual(out["report"], [])
