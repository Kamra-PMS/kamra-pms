"""/book search across properties (#868): place, radius, booking page off."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra import public_api
from kamra.public_api import catalog_index, check_place_lookup_url, search_properties, search_stay
from kamra.settings import clear_cache, write_kv

# a quiet spot in the South Pacific, so no other test property is near
BASE = (-30.0, -140.0)


class LocationSearchTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		self.town = "Zq" + frappe.generate_hash(length=8)
		self.ci, self.co = add_days(nowdate(), 5), add_days(nowdate(), 7)
		# A in the town; B about 9 km east of it (another town); C 300 km away
		self.a = self._property("A", self.town, BASE)
		self.b = self._property("B", "Elsewhere", (BASE[0], BASE[1] + 0.094))
		self.c = self._property("C", "Faraway", (BASE[0] + 2.7, BASE[1]))
		# a property with its booking page off, in the very same town
		self.off = self._property("Off", self.town, BASE, enabled=0)

	def tearDown(self):
		for p in (self.a, self.b, self.c, self.off):
			clear_cache(p)

	def _property(self, tag, city, point, enabled=1):
		name = frappe.get_doc({"doctype": "Property",
			"property_name": f"TEST LOC {tag} " + frappe.generate_hash(length=6),
			"city": city, "booking_engine_enabled": enabled,
			"latitude": point[0], "longitude": point[1]}).insert(ignore_permissions=True).name
		rt = frappe.get_doc({"doctype": "Room Type", "property": name,
			"room_type_code": "STD", "room_type_name": "Standard", "base_price": 1000,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": name, "room_type": rt,
			"room_number": "101"}).insert(ignore_permissions=True)
		return name

	def search(self, **kw):
		with patch.object(public_api, "_geocode", return_value=None):
			out = search_properties(self.ci, self.co, adults=2, **kw)
		mine = {self.a, self.b, self.c, self.off}
		return out, {r["property"]: r for r in out["results"] if r["property"] in mine}

	def test_place_matches_the_town_only(self):
		out, rows = self.search(place=self.town)
		self.assertEqual(set(rows), {self.a})
		row = rows[self.a]
		self.assertEqual(row["distance_km"], 0.0)
		# the same all-in price search_stay quotes
		quoted = search_stay(self.a, self.ci, self.co, 2, 0)[0]["quote"]["amount_after_tax"]
		self.assertEqual(row["amount_after_tax"], quoted)
		self.assertEqual((out["center"]["latitude"], out["center"]["longitude"]), BASE)

	def test_radius_adds_what_is_near_only_when_switched_on(self):
		_, rows = self.search(place=self.town, radius_km=10)
		self.assertEqual(set(rows), {self.a}, "radius is ignored until the operator switches it on")
		write_kv(self.a, "location_search_radius", 1)
		clear_cache(self.a)
		_, rows = self.search(place=self.town, radius_km=10)
		self.assertEqual(set(rows), {self.a, self.b})
		self.assertAlmostEqual(rows[self.b]["distance_km"], 9.1, delta=0.3)
		_, rows = self.search(place=self.town, radius_km=5)
		self.assertEqual(set(rows), {self.a})
		_, rows = self.search(place=self.town, radius_km=7)  # not one of 5/10/25/50
		self.assertEqual(set(rows), {self.a})

	def test_room_type_pin_wins_over_the_property(self):
		frappe.db.set_value("Room Type", {"property": self.c}, {
			"latitude": BASE[0], "longitude": BASE[1] + 0.03, "location_name": "Beach villa"})
		write_kv(self.a, "location_search_radius", 1)
		clear_cache(self.a)
		_, rows = self.search(place=self.town, radius_km=5)
		self.assertEqual(set(rows), {self.a, self.c})
		self.assertEqual(rows[self.c]["location_name"], "Beach villa")

	def test_booking_page_off_never_shows(self):
		_, rows = self.search(place=self.town)
		self.assertNotIn(self.off, rows)
		frappe.db.set_value("Property", self.off, "booking_engine_enabled", 1)
		frappe.db.set_value("Property", self.off, "disabled", 1)
		_, rows = self.search(place=self.town)
		self.assertNotIn(self.off, rows)
		_, rows = self.search()  # no place: every live property
		self.assertLessEqual({self.a, self.b, self.c}, set(rows))
		self.assertNotIn(self.off, rows)

	def test_geocoded_place_is_the_centre(self):
		with patch.object(public_api, "_geocode", return_value=(BASE[0], BASE[1] + 0.094)):
			out = search_properties(self.ci, self.co, place="Elsewhere")
		rows = {r["property"]: r for r in out["results"]}
		self.assertEqual(rows[self.b]["distance_km"], 0.0)

	def test_one_property_site_is_unchanged(self):
		only = [frappe._dict(name=self.a, property_name="x", page_slug=None, city=None, state=None,
		                     address_line=None, hero_image=None, latitude=0, longitude=0)]
		with patch.object(frappe, "get_all", return_value=only):
			with self.assertRaises(frappe.ValidationError):
				search_properties(self.ci, self.co, place=self.town)
		# a property's own page has no search across properties
		slug = public_api._property_payload(frappe.get_doc("Property", self.a))["property_slug"]
		self.assertNotIn("radius_km", catalog_index(property_slug=slug))

	def test_one_search_is_one_hit_on_the_limit(self):
		"""#932: quoting each property must not count against any limit, or
		the guest's second search comes back empty ("nothing available")."""
		n = int(frappe.generate_hash(length=4), 16)
		frappe.local.request_ip = f"198.19.{n // 256}.{n % 256}"  # a fresh per-IP counter
		frappe.local.request = object()
		self.addCleanup(delattr, frappe.local, "request")
		frappe.form_dict.cmd = "kamra.public_api.search_properties"
		frappe.set_user("Guest")  # nosemgrep: frappe-setuser -- test fixture
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.dict(frappe.conf, {"kamra_search_properties_rate_limit": 2,
		                              "kamra_search_rate_limit": 1}):
			for _ in range(2):
				_, rows = self.search()
				self.assertLessEqual({self.a, self.b, self.c}, set(rows))
			with self.assertRaises(frappe.RateLimitExceededError):
				self.search()

	def test_place_lookup_address_must_be_public(self):
		for bad in ("http://10.0.0.5/api", "https://localhost/search", "https://169.254.169.254/"):
			with self.assertRaises(frappe.ValidationError):
				check_place_lookup_url(bad)
		with patch.dict(frappe.local.conf, {"kamra_place_lookup_allow_private": 1}):
			self.assertEqual(check_place_lookup_url("http://photon:2322/api"), "http://photon:2322/api")

	def test_place_lookup_is_the_sites_choice_not_a_propertys(self):
		# a value one property's admin stored (as the old per-property setting
		# did) must not pick the geocoder every guest's search goes to
		write_kv(self.a, "place_lookup", "Photon")
		write_kv(self.a, "place_lookup_url", "https://evil.example.com/api")
		clear_cache(self.a)
		with patch.dict(frappe.local.conf, {"kamra_place_lookup": None, "kamra_place_lookup_url": None}):
			self.assertEqual(public_api._place_lookup(), ("None", ""))
			with patch.object(public_api, "_lookup_get") as get:
				self.assertIsNone(public_api._geocode("Panaji " + frappe.generate_hash(length=6)))
			get.assert_not_called()
		with patch.dict(frappe.local.conf, {"kamra_place_lookup": "Nominatim",
		                                    "kamra_place_lookup_url": " https://geo.example.com/search "}):
			self.assertEqual(public_api._place_lookup(), ("Nominatim", "https://geo.example.com/search"))
		with patch.dict(frappe.local.conf, {"kamra_place_lookup": "Other",
		                                    "kamra_place_lookup_url": "https://geo.example.com/search"}):
			self.assertEqual(public_api._place_lookup(), ("None", ""))
		# and a hotel's settings page has no such control any more
		from kamra.settings import save_settings
		with self.assertRaises(frappe.ValidationError):
			save_settings(self.a, "booking-engine", {"place_lookup_url": "https://evil.example.com/api"})

	def test_photon_and_nominatim_answers_are_read(self):
		for kind, answer in (
				("Photon", {"features": [{"geometry": {"coordinates": [73.8, 15.5]}}]}),
				("Nominatim", [{"lat": "15.5", "lon": "73.8"}])):
			place = "Panaji " + frappe.generate_hash(length=6)
			with patch.object(public_api, "_place_lookup", return_value=(kind, "https://geo.example.com/x")), \
					patch.object(public_api, "_lookup_get", return_value=answer) as get:
				self.assertEqual(public_api._geocode(place), (15.5, 73.8))
				self.assertEqual(public_api._geocode(place), (15.5, 73.8))
			self.assertEqual(get.call_count, 1, "the second ask comes from the cache")
		with patch.object(public_api, "_place_lookup", return_value=("None", "")):
			self.assertIsNone(public_api._geocode("Panaji"))
