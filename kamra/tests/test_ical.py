"""iCal sync: Airbnb-style calendars in and out."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate, nowdate

from kamra import ical


def _cal(*events):
	body = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Airbnb Inc//Hosting Calendar//EN"]
	for uid, start, end, summary in events:
		body += ["BEGIN:VEVENT", f"DTSTART;VALUE=DATE:{getdate(start):%Y%m%d}",
		         f"DTEND;VALUE=DATE:{getdate(end):%Y%m%d}", f"UID:{uid}",
		         f"SUMMARY:{summary}", "END:VEVENT"]
	return "\r\n".join(body + ["END:VCALENDAR"])


class ICalParseTestCase(IntegrationTestCase):
	def test_parse_folded_lines_times_and_cancelled(self):
		text = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nDTSTART;VALUE=DATE:20270105\r\n"
		        "DTEND;VALUE=DATE:20270108\r\nUID:abc@airbnb.com\r\nSUMMARY:Reserved\r\n"
		        "DESCRIPTION:Reservation URL: https://www.airbnb.com/hosting/reservations/de\r\n"
		        " tails/HM123\\nPhone Number (Last 4 Digits): 1234\r\nEND:VEVENT\r\n"
		        "BEGIN:VEVENT\r\nDTSTART:20270201T140000Z\r\nUID:x\r\nSUMMARY:Reserved\r\nEND:VEVENT\r\n"
		        "BEGIN:VEVENT\r\nDTSTART;VALUE=DATE:20270301\r\nDTEND;VALUE=DATE:20270302\r\n"
		        "STATUS:CANCELLED\r\nUID:y\r\nEND:VEVENT\r\nEND:VCALENDAR")
		ev = ical.parse(text)
		self.assertEqual(len(ev), 2)
		self.assertEqual((str(ev[0]["start"]), str(ev[0]["end"])), ("2027-01-05", "2027-01-08"))
		self.assertIn("details/HM123", ev[0]["description"])
		self.assertIn("\nPhone", ev[0]["description"])
		# no DTEND: one night
		self.assertEqual((str(ev[1]["start"]), str(ev[1]["end"])), ("2027-02-01", "2027-02-02"))

	def test_kind(self):
		self.assertEqual(ical.kind("Reserved"), "booking")
		self.assertEqual(ical.kind("Airbnb (Not available)"), "block")
		self.assertEqual(ical.kind("Blocked"), "block")
		self.assertEqual(ical.kind("Not available"), "block")
		self.assertEqual(ical.kind("CLOSED - Not available"), "ambiguous")

	def test_render_round_trips(self):
		text = ical.render("ICAL-1", [("2027-01-05", "2027-01-08")])
		ev = ical.parse(text)
		self.assertEqual((str(ev[0]["start"]), str(ev[0]["end"])), ("2027-01-05", "2027-01-08"))
		self.assertEqual(ical.kind(ev[0]["summary"]), "block")   # our own export never comes back as a booking


class ICalSyncTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		frappe.local.lang = "en"
		self.property = frappe.get_doc({"doctype": "Property",
			"property_name": "TEST ICAL " + frappe.generate_hash(length=8),
			"property_kind": "Short Term Rental",
			"country": "Uganda", "currency": "UGX"}).insert(ignore_permissions=True).name
		self.room_type = frappe.get_doc({"doctype": "Room Type", "property": self.property,
			"room_type_code": "APT", "room_type_name": "Sea View Apartment", "base_price": 5000,
			"adults_capacity": 4}).insert(ignore_permissions=True).name
		frappe.get_doc({"doctype": "Room", "property": self.property,
			"room_type": self.room_type, "room_number": "A1"}).insert(ignore_permissions=True)
		self.feed = frappe.get_doc({"doctype": "iCal Feed", "property": self.property,
			"room_type": self.room_type, "channel": "airbnb",
			"import_url": "https://www.airbnb.com/calendar/ical/1.ics?s=x"})
		with patch("kamra.webhooks.validate_target_url", side_effect=lambda u: u):
			self.feed.insert(ignore_permissions=True)
		self.d = lambda n: str(add_days(nowdate(), n))

	def sync(self, text):
		with patch("kamra.ical.fetch", return_value=text):
			return ical.sync_feed(self.feed.name)

	def mine(self):
		return frappe.get_all("Reservation", filters={"property": self.property},
			fields=["name", "status", "check_in_date", "check_out_date", "channel",
			        "source", "amount_after_tax"], order_by="check_in_date")

	def test_booking_lands_moves_and_is_released(self):
		out = self.sync(_cal(("u1", self.d(3), self.d(6), "Reserved"),
		                     ("u2", self.d(10), self.d(12), "Airbnb (Not available)")))
		self.assertEqual((out["booked"], out["skipped"]), (1, 1))
		[r] = self.mine()
		self.assertEqual((r.status, r.channel, r.source), ("Confirmed", "Airbnb", "OTA"))
		self.assertEqual(float(r.amount_after_tax or 0), 0)
		res = frappe.get_doc("Reservation", r.name)
		self.assertEqual([float(n.rate) for n in res.night_rates], [0, 0, 0])

		# same again: nothing changes
		self.assertEqual(self.sync(_cal(("u1", self.d(3), self.d(6), "Reserved")))["booked"], 0)
		# the guest changed dates on Airbnb
		self.assertEqual(self.sync(_cal(("u1", self.d(4), self.d(7), "Reserved")))["moved"], 1)
		[r] = self.mine()
		self.assertEqual(str(r.check_in_date), self.d(4))

		# an empty calendar keeps the booking
		self.sync(_cal())
		self.assertEqual(self.mine()[0].status, "Confirmed")
		# gone from a calendar that still has other bookings: released
		out = self.sync(_cal(("u9", self.d(20), self.d(22), "Reserved")))
		self.assertEqual(out["released"], 1)
		statuses = {str(r.check_in_date): r.status for r in self.mine()}
		self.assertEqual(statuses[self.d(4)], "Cancelled")
		self.assertEqual(statuses[self.d(20)], "Confirmed")

	def test_overlap_is_kept_for_the_desk(self):
		self.sync(_cal(("u1", self.d(3), self.d(6), "Reserved")))
		out = self.sync(_cal(("u1", self.d(3), self.d(6), "Reserved"),
		                     ("u2", self.d(4), self.d(5), "Reserved")))
		self.assertEqual(out["overbooked"], 1)
		self.assertIn("Requested", [r.status for r in self.mine()])

	def test_ambiguous_echo_is_skipped(self):
		self.sync(_cal(("u1", self.d(3), self.d(6), "Reserved")))
		# Booking.com sends our closed nights back as CLOSED
		out = self.sync(_cal(("u1", self.d(3), self.d(6), "Reserved"),
		                     ("b1", self.d(3), self.d(6), "CLOSED - Not available"),
		                     ("b2", self.d(8), self.d(9), "CLOSED - Not available")))
		self.assertEqual((out["skipped"], out["booked"]), (1, 1))

	def test_export_lists_closed_nights_only(self):
		self.sync(_cal(("u1", self.d(3), self.d(6), "Reserved")))
		self.assertIn((self.d(3), self.d(6)), ical.closed_ranges(self.property, self.room_type, 30))
		resp = ical.feed(self.feed.export_token)
		self.assertEqual(resp.status_code, 200)
		body = resp.get_data(as_text=True)
		self.assertIn(f"DTSTART;VALUE=DATE:{getdate(self.d(3)):%Y%m%d}", body)
		self.assertNotIn("guest", body.lower())
		self.assertEqual(ical.feed("wrong-token-but-long-enough-x").status_code, 404)

	def test_bad_link_is_reported_not_raised(self):
		with patch("kamra.ical.fetch", side_effect=ValueError("boom")):
			out = ical.sync_feed(self.feed.name)
		self.assertIn("error", out)
		self.assertIn("boom", frappe.db.get_value("iCal Feed", self.feed.name, "last_status"))

	def test_date_change_that_does_not_fit_is_kept_for_the_desk(self):
		self.sync(_cal(("u1", self.d(3), self.d(6), "Reserved"),
		               ("u2", self.d(10), self.d(12), "Reserved")))
		# the u1 guest moves onto u2's nights: no room, so it waits as Requested
		out = self.sync(_cal(("u1", self.d(10), self.d(12), "Reserved"),
		                     ("u2", self.d(10), self.d(12), "Reserved")))
		self.assertEqual((out["overbooked"], out["failed"]), (1, 0))
		moved = [r for r in self.mine() if r.status == "Requested"]
		self.assertEqual([str(r.check_in_date) for r in moved], [self.d(10)])
		# the next run has nothing left to do
		out = self.sync(_cal(("u1", self.d(10), self.d(12), "Reserved"),
		                     ("u2", self.d(10), self.d(12), "Reserved")))
		self.assertEqual((out.get("overbooked"), out.get("failed"), out.get("moved")), (0, 0, 0))


class ICalRealFormatsTestCase(IntegrationTestCase):
	"""Calendars as the sites really write them."""

	def test_vrbo(self):
		text = ("BEGIN:VCALENDAR\r\nPRODID:-//HomeAway.com, Inc.//EN\r\nVERSION:2.0\r\n"
		        "CALSCALE:GREGORIAN\r\nBEGIN:VEVENT\r\nUID:6f1b0b3e-1c2d@vrbo.com\r\n"
		        "DTSTAMP:20261201T101500Z\r\nDTSTART;VALUE=DATE:20270110\r\n"
		        "DTEND;VALUE=DATE:20270114\r\nSUMMARY:Reserved - Priya\r\nEND:VEVENT\r\n"
		        "BEGIN:VEVENT\r\nUID:9a0c@vrbo.com\r\nDTSTART;VALUE=DATE:20270201\r\n"
		        "DTEND;VALUE=DATE:20270203\r\nSUMMARY:Blocked\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
		ev = ical.parse(text)
		self.assertEqual([ical.kind(e["summary"]) for e in ev], ["booking", "block"])
		self.assertEqual((str(ev[0]["start"]), str(ev[0]["end"])), ("2027-01-10", "2027-01-14"))

	def test_booking_com(self):
		text = ("BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//admin.booking.com//EN\n"
		        "BEGIN:VEVENT\nUID:1734567890abcdef@booking.com\nDTSTAMP:20261201T000000Z\n"
		        "DTSTART;VALUE=DATE:20270305\nDTEND;VALUE=DATE:20270307\n"
		        "SUMMARY:CLOSED - Not available\nEND:VEVENT\nEND:VCALENDAR\n")
		[e] = ical.parse(text)
		self.assertEqual(ical.kind(e["summary"]), "ambiguous")
		self.assertEqual(e["uid"], "1734567890abcdef@booking.com")

	def test_airbnb_with_timezone_times(self):
		text = ("BEGIN:VCALENDAR\r\nPRODID;X-RICAL-TZSOURCE=TZINFO:-//Airbnb Inc//Hosting Calendar 1.0//EN\r\n"
		        "BEGIN:VEVENT\r\nDTEND;TZID=Asia/Kolkata:20270412T110000\r\n"
		        "DTSTART;TZID=Asia/Kolkata:20270409T140000\r\nUID:1418fb94e984-0b8c@airbnb.com\r\n"
		        "SUMMARY:Reserved\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
		[e] = ical.parse(text)
		self.assertEqual((str(e["start"]), str(e["end"])), ("2027-04-09", "2027-04-12"))
