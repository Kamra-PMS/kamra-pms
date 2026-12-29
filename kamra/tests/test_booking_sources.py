"""Settings > Booking sources: the list "Booked via" offers, direct and OTA."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from kamra.api import booking_options, change_booking_source, create_booking, walk_in
from kamra.booking_sources import find, seed
from kamra.no_show import is_ota_booking


class BookingSourcesTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		self.tag = frappe.generate_hash(length=6)
		self.property = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST SRC " + self.tag, "country": "Indonesia",
			"currency": "IDR"}).insert(ignore_permissions=True).name
		self.room_type = frappe.get_doc({"doctype": "Room Type", "property": self.property,
			"room_type_code": "STD", "room_type_name": "Standard", "base_price": 500000,
			"adults_capacity": 2}).insert(ignore_permissions=True).name
		for n in ("101", "102", "103", "104", "105", "106"):
			frappe.get_doc({"doctype": "Room", "property": self.property,
				"room_type": self.room_type, "room_number": n}).insert(ignore_permissions=True)

	def source(self, name, kind="Direct", pct=0, **kw):
		return frappe.get_doc({"doctype": "Booking Source", "source_name": name,
			"source_type": kind, "commission_pct": pct, **kw}).insert()

	def book(self, **kw):
		return frappe.get_doc("Reservation", create_booking(
			self.property, self.room_type, nowdate(), str(add_days(nowdate(), 2)),
			"Source Guest", **kw)["reservation"])

	def options(self):
		return booking_options(self.property)

	def by_source(self):
		from kamra.reports import contribution
		return {x["label"]: x["bookings"] for x in contribution(
			self.property, nowdate(), nowdate(), by="source")["rows"]}

	def test_a_direct_source_is_never_an_ota(self):
		name = "WhatsApp " + self.tag
		self.source(name)
		self.assertIn(name, self.options()["direct_sources"])
		self.assertNotIn(name, self.options()["ota_channels"])
		r = self.book(booked_via=name.upper(), ota_ref="X-1", ota_total=999, ota_commission_pct=20)
		self.assertEqual((r.source, r.direct_source, r.channel, r.ota_ref),
		                 ("Manual", name, None, None))
		self.assertFalse(is_ota_booking(r))
		self.assertEqual(float(r.commission_amount or 0), 0)
		# the price is the plain direct one, not the 999
		self.assertEqual(r.amount_after_tax, self.book().amount_after_tax)
		self.assertEqual(self.by_source(), {name: 1, "Manual": 1})

	def test_website_and_phone_use_kamras_own_word(self):
		if not find("Website"):
			self.source("Website")
		r = self.book(booked_via="Website")
		self.assertEqual((r.source, r.direct_source), ("Website", "Website"))
		self.assertFalse(is_ota_booking(r))
		self.book(source="Website")  # as the booking page writes it
		self.assertEqual(self.by_source(), {"Website": 2})
		if not find("Direct Phone"):
			self.source("Direct Phone")
		self.assertEqual(self.book(booked_via="Direct Phone").source, "Phone")

	def test_group_and_walk_in(self):
		from kamra.api import create_group_booking
		name = "Email " + self.tag
		self.source(name)
		out = create_group_booking(self.property, "G", nowdate(), str(add_days(nowdate(), 1)),
			[{"room_type": self.room_type, "count": 2}], "Source Guest",
			booked_via=name, ota_ref="G-1", ota_total=100)
		self.assertEqual(out["skipped"], [])
		for n in out["created"]:
			r = frappe.get_doc("Reservation", n)
			self.assertEqual((r.source, r.direct_source, r.ota_ref), ("Manual", name, None))
			self.assertGreater(r.amount_after_tax, 100)
		room = frappe.get_all("Room", filters={"property": self.property, "room_number": "106"}, pluck="name")[0]
		w = walk_in(self.property, self.room_type, room, str(add_days(nowdate(), 1)), "Walk",
		            booked_via=name, defer_check_in=1)["reservation"]
		self.assertEqual(frappe.db.get_value("Reservation", w, ["source", "direct_source"]), ("Walk-in", None))

	def test_change_source_both_ways(self):
		wa, ota = "WA " + self.tag, "Traveloka " + self.tag
		self.source(wa)
		self.source(ota, "OTA", 15)
		r = self.book()
		price = r.amount_after_tax
		change_booking_source(r.name, booked_via=wa)
		r.reload()
		self.assertEqual((r.source, r.direct_source, r.channel), ("Manual", wa, None))
		self.assertRaises(frappe.ValidationError, change_booking_source, r.name, booked_via=wa)
		change_booking_source(r.name, booked_via=ota, ota_ref="T" + self.tag)
		r.reload()
		self.assertEqual((r.source, r.direct_source, r.channel), ("OTA", None, ota))
		self.assertGreater(float(r.commission_amount), 0)
		change_booking_source(r.name, booked_via=wa)
		r.reload()
		self.assertEqual((r.source, r.direct_source, r.channel, r.ota_ref), ("Manual", wa, None, None))
		self.assertEqual(float(r.commission_amount), 0)
		change_booking_source(r.name)
		r.reload()
		self.assertEqual((r.source, r.direct_source), ("Manual", None))
		self.assertEqual(r.amount_after_tax, price)

	def test_commission_is_one_number(self):
		name = "Tiket " + self.tag
		s = self.source(name, "OTA", 12)
		self.assertEqual(self.options()["ota_commission"][name], 12)
		r = self.book(booked_via=name)
		self.assertAlmostEqual(float(r.commission_amount), float(r.amount_before_tax) * 0.12, delta=1)
		agent = frappe.get_doc({"doctype": "Travel Agent", "agent_name": name,
			"agent_type": "OTA", "commission_pct": 17}).insert()
		self.assertEqual(self.options()["ota_commission"][name], 17)
		s.reload()
		s.commission_pct = 14
		s.save()
		self.assertEqual(agent.reload().commission_pct, 14)
		agent.disabled = 1
		agent.save()
		self.assertEqual(self.options()["ota_commission"][name], 0)
		# a plain travel agent is no booking source
		frappe.get_doc({"doctype": "Travel Agent", "agent_name": "TA " + self.tag,
			"agent_type": "Travel Agent", "commission_pct": 5}).insert()
		self.assertIsNone(find("TA " + self.tag))

	def test_rename_hide_and_delete(self):
		d, o = "Insta " + self.tag, "Travloka " + self.tag
		ds, os_ = self.source(d), self.source(o, "OTA", 10)
		rd, ro = self.book(booked_via=d), self.book(booked_via=o)
		ds.source_name, os_.source_name = "Instagram " + self.tag, "Traveloka " + self.tag
		ds.save()
		os_.save()
		self.assertEqual(rd.reload().direct_source, "Instagram " + self.tag)
		self.assertEqual(ro.reload().channel, "Traveloka " + self.tag)
		os_.disabled = 1
		os_.save()
		self.assertNotIn(os_.source_name, self.options()["ota_channels"])
		self.assertEqual(self.options()["ota_commission"][os_.source_name], 10)
		for s in (ds, os_):
			self.assertRaises(frappe.ValidationError, s.delete)
			s.reload()
			s.source_type = "Direct" if s.source_type == "OTA" else "OTA"
			self.assertRaises(frappe.ValidationError, s.save)
		unused = self.source("Unused " + self.tag)
		unused.delete()
		self.assertIsNone(find("Unused " + self.tag))

	def test_names_are_checked(self):
		for bad in ("Walk-in", "direct", "OTA", "  ", "booking.COM"):
			self.assertRaises(frappe.ValidationError, self.source, bad)
		self.assertRaises(frappe.ValidationError, self.source, "Pct " + self.tag, "OTA", 101)
		agoda = frappe.get_doc("Booking Source", {"source_name": "Agoda"})
		agoda.source_name = "Agoda 2"
		self.assertRaises(frappe.ValidationError, agoda.save)
		self.assertRaises(frappe.ValidationError, agoda.reload().delete)

	def test_seed_keeps_what_was_offered(self):
		site = "Old Site " + self.tag
		r = self.book(booked_via=site)  # a site not in the list joins it
		self.assertEqual((r.source, r.channel), ("OTA", site))
		self.assertEqual(find(site).source_type, "OTA")
		frappe.db.delete("Booking Source", {"source_name": ["in", [site, "Agoda"]]})
		seed()
		seed()
		self.assertTrue(find(site) and find("Agoda"))
		self.assertEqual(self.options()["ota_channels"][:2], ["Booking.com", "Agoda"])

	def test_only_an_admin_edits_the_list(self):
		def user(role):
			email = f"src.{role.lower().replace(' ', '')}@test.local"
			if not frappe.db.exists("User", email):
				frappe.get_doc({"doctype": "User", "email": email, "first_name": role,
					"send_welcome_email": 0, "roles": [{"role": role}]}).insert(ignore_permissions=True)
			return email
		for role, may in (("Front Desk", False), ("Hotel Admin", True)):
			self.assertEqual(bool(frappe.has_permission("Booking Source", "write", user=user(role))), may)
			self.assertEqual(bool(frappe.has_permission("Booking Source", "create", user=user(role))), may)

	def test_ar_account_link(self):
		from kamra.checkin import _ota_account_for, _open_ota_account, _ota_offer
		def account(name, **kw):
			return frappe.get_doc({"doctype": "Corporate Account", "company_name": f"{name} {self.tag}",
				"credit_allowed": 1, **kw}).insert(ignore_permissions=True).name
		site = "Traveloka " + self.tag
		own, other = account("Traveloka"), account("PT Payout")
		s = self.source(site, "OTA", 10)
		self.assertEqual(_ota_account_for(site)[0], own)  # by its name while nothing is linked
		seed()
		self.assertEqual(s.reload().ar_account, own)
		s.ar_account = other
		s.save()
		seed()  # what a person picked stays
		self.assertEqual(s.reload().ar_account, other)
		r = self.book(booked_via=site)
		self.assertFalse(r.company)  # the booking itself bills as before
		offer = _ota_offer(r)
		self.assertEqual(offer["match"], other)
		self.assertEqual(_open_ota_account(r, offer), other)
		# a linked account switched off is said so, never swapped for the one by name
		frappe.db.set_value("Corporate Account", other, "disabled", 1)
		match, why = _ota_account_for(site)
		self.assertIsNone(match)
		self.assertIn(other, why)
		s.reload()
		s.commission_pct = 11
		s.save()  # the rest of the source can still be edited
		for bad in (account("Off", disabled=1), account("Cash", credit_allowed=0)):
			s.ar_account = bad
			self.assertRaises(frappe.ValidationError, s.save)
			s.reload()
		# an account opened at check-in is linked
		new = "Newsite " + self.tag
		r2 = self.book(booked_via=new)
		made = _open_ota_account(r2, _ota_offer(r2))
		self.assertEqual(find(new).ar_account, made)
		# a direct source has none
		self.assertFalse(self.source("Line " + self.tag, ar_account=own).ar_account)
