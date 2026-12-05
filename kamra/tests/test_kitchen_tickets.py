"""Which bills the kitchen display shows, and for how long.

- A closed bill (paid, room, complimentary) stays while a sent dish is not
  ready, or a voided one is not acknowledged. Unfinished dishes stay 12 hours.
  Dishes never sent do not show.
- Once everything is ready the ticket stays 15 minutes, open bill or closed,
  so a wrong tap can be undone.
- A bill refunded in full leaves. A cancelled bill behaves as before.
"""

from __future__ import annotations

import frappe
from frappe.utils import add_days, add_to_date, now_datetime

from kamra import pos
from kamra.tests.audit_fixtures import (
	PROP_A, TODAY, make_reservation, make_room, make_room_type)
from kamra.tests.test_pos_refunds import Refunding


class KitchenCase(Refunding):
	def setUp(self):
		super().setUp()
		frappe.db.set_value("POS Outlet", self.outlet, "kot_mode", "Kitchen presses Start")
		self.dosa = self.dish("UT Dosa", 20000, prep_station="Kitchen")
		self.lime = self.dish("UT Lime", 8000, prep_station="Bar")

	def sent(self, *dishes):
		return pos.send_order(
			self.outlet, [{"menu_item": d, "qty": 1} for d in dishes or (self.dosa,)],
			property=PROP_A, table_no="T1")["order"]

	def ticket(self, order, station=None):
		return next((t for t in pos.kitchen_queue(PROP_A, outlet=self.outlet, station=station)
		             if t["name"] == order), None)

	def states(self, order, station=None):
		ticket = self.ticket(order, station)
		return ticket and sorted(i["state"] for i in ticket["items"])

	def age(self, order, field, **ago):
		"""Set a time on every dish of the bill this far in the past (no delta clears it)."""
		when = add_to_date(now_datetime(), **ago) if ago else None
		for row in frappe.get_doc("POS Order", order).items:
			frappe.db.set_value("POS Order Item", row.name, field, when)


class TestWhatTheKitchenSees(KitchenCase):
	def test_a_paid_bill_stays_while_it_cooks(self):
		order = self.sent()
		pos.pay_order(order, "Cash")
		self.assertEqual(self.states(order), ["cooking"])
		# what the bill took is not the kitchen's business
		self.assertNotIn("paid_amount", self.ticket(order))
		self.assertNotIn("refunded_amount", self.ticket(order))

		free = self.sent()
		pos.mark_nc(free, "Chef")
		pos.deliver_order(free)
		self.assertEqual(self.states(free), ["cooking"])

	def test_a_bill_charged_to_a_room_stays(self):
		room_type = make_room_type(PROP_A, "UTK")
		room = make_room(PROP_A, room_type, "901")
		stay = make_reservation(
			PROP_A, room_type, TODAY, add_days(TODAY, 2), status="Checked In", room=room)
		order = self.sent()
		pos.charge_to_room(order, room)
		pos.deliver_order(order)
		self.assertEqual(
			frappe.db.get_value("POS Order", order, ["posted_to_folio", "reservation"]),
			(1, stay.name))
		self.assertEqual(self.states(order), ["cooking"])

	def test_a_ready_ticket_stays_15_minutes(self):
		for paid in (False, True):
			with self.subTest(paid=paid):
				order = self.sent()
				if paid:
					pos.pay_order(order, "Cash")
				pos.mark_prepared(order)
				self.assertEqual(self.states(order), ["done"])
				self.age(order, "prepared_at", minutes=-14)
				self.assertEqual(self.states(order), ["done"])
				self.age(order, "prepared_at", minutes=-16)
				self.assertIsNone(self.ticket(order))

	def test_unfinished_dishes_leave_a_closed_bill_after_12_hours(self):
		order = self.sent()
		pos.pay_order(order, "Cash")
		self.age(order, "fired_at", hours=-11)
		self.assertEqual(self.states(order), ["cooking"])
		self.age(order, "fired_at", hours=-13)
		self.assertIsNone(self.ticket(order))
		self.age(order, "fired_at")  # a line from before send times were kept
		self.assertIsNone(self.ticket(order))
		# an open bill keeps its ticket however old
		still_open = self.sent()
		self.age(still_open, "fired_at", hours=-13)
		self.assertEqual(self.states(still_open), ["cooking"])

	def test_unsent_dishes_do_not_show_on_a_closed_bill(self):
		order = self.sent(self.dosa)
		pos.add_items(order, [{"menu_item": self.lime, "qty": 1}])
		self.assertEqual(self.states(order), ["cooking", "held"])
		pos.pay_order(order, "Cash")
		ticket = self.ticket(order)
		self.assertEqual([i["item_name"] for i in ticket["items"]], ["UT Dosa"])
		self.assertEqual(ticket["held_courses"], [])
		never_sent = self.paid_bill("Cash", (self.dosa, 1))
		self.assertIsNone(self.ticket(never_sent))

	def test_a_void_waits_for_the_cook_on_a_closed_bill(self):
		order = self.sent(self.dosa, self.lime)
		row = self.row(order, self.lime)
		pos.void_item(order, row, "spilled")
		pos.pay_order(order, "Cash")
		self.assertEqual(self.states(order), ["cancelled", "cooking"])
		pos.acknowledge_void(order, row)
		self.assertEqual(self.states(order), ["cooking"])

	def test_a_station_sees_its_own_ready_ticket(self):
		order = self.sent(self.dosa, self.lime)
		pos.pay_order(order, "Cash")
		pos.mark_prepared(order, self.row(order, self.lime))
		self.assertEqual(self.states(order, "Bar"), ["done"])
		self.assertEqual(self.states(order, "Kitchen"), ["cooking"])
		self.assertEqual(self.states(order), ["cooking", "done"])

	def test_a_bill_refunded_in_full_leaves(self):
		order = self.sent()
		pos.pay_order(order, "Cash")
		self.refund(order, "amount", amount=1000)
		self.assertEqual(self.states(order), ["cooking"])
		self.refund(order)  # all that is left
		self.assertIsNone(self.ticket(order))

	def test_the_smallest_unit_still_unrefunded_keeps_the_ticket(self):
		# refunds are kept to the currency's own decimals, up to three
		self.addCleanup(frappe.clear_document_cache, "Property", PROP_A)
		for currency, unit in (("KWD", 0.001), ("INR", 0.01), ("IDR", 1)):
			with self.subTest(currency=currency):
				frappe.db.set_value("Property", PROP_A, "currency", currency)
				frappe.clear_document_cache("Property", PROP_A)
				order = self.sent()
				pos.pay_order(order, "Cash")
				paid = frappe.db.get_value("POS Order", order, "paid_amount")
				self.refund(order, "amount", amount=paid - unit)
				self.assertEqual(self.states(order), ["cooking"])
				self.refund(order)  # the last unit
				self.assertIsNone(self.ticket(order))

	def test_a_cancelled_bill_is_as_before(self):
		order = self.sent(self.dosa, self.lime)
		pos.cancel_order(order, "walked out")
		self.assertEqual(self.states(order), ["cancelled", "cancelled"])
		for row in frappe.get_doc("POS Order", order).items:
			pos.acknowledge_void(order, row.name)
		self.assertIsNone(self.ticket(order))


class TestAClosedBill(KitchenCase):
	def test_nothing_more_is_sent_from_a_closed_bill(self):
		# a second till that still shows the bill open must not send its dishes
		paid = self.sent(self.dosa)
		pos.add_items(paid, [{"menu_item": self.lime, "qty": 1}])
		pos.pay_order(paid, "Cash")
		cancelled = self.sent(self.dosa)
		pos.add_items(cancelled, [{"menu_item": self.lime, "qty": 1}])
		pos.cancel_order(cancelled, "walked out")
		for order in (paid, cancelled):
			before = self.states(order)
			with self.assertRaisesRegex(frappe.ValidationError, "already closed"):
				pos.fire_kot(order)
			self.assertEqual(self.states(order), before)


class TestUndo(KitchenCase):
	def line(self, order, row):
		return next(i for i in frappe.get_doc("POS Order", order).items if i.name == row)

	def refused(self, order, row=None):
		with self.assertRaisesRegex(frappe.ValidationError, "left the kitchen"):
			pos.recall_prepared(order, row)

	def test_undo_on_a_paid_bill_while_it_is_on_screen(self):
		order = self.sent()
		row = self.row(order, self.dosa)
		pos.pay_order(order, "Cash")
		pos.mark_prepared(order)
		pos.recall_prepared(order, row)
		self.assertEqual(self.states(order), ["cooking"])
		self.assertIsNone(self.line(order, row).prepared_at)
		pos.mark_prepared(order)
		self.age(order, "prepared_at", minutes=-16)
		self.refused(order, row)

		cancelled = self.sent()
		pos.cancel_order(cancelled, "walked out")
		self.refused(cancelled)

		refunded = self.sent()
		pos.pay_order(refunded, "Cash")
		pos.mark_prepared(refunded)
		self.refund(refunded)
		self.refused(refunded)

	def test_undo_never_makes_a_ticket_vanish(self):
		order = self.sent()
		row = self.row(order, self.dosa)
		pos.pay_order(order, "Cash")
		pos.mark_prepared(order)
		self.age(order, "fired_at", hours=-13)
		self.refused(order, row)
		self.assertEqual(self.line(order, row).kot_status, "Prepared")

	def test_undo_never_sends_an_unsent_dish(self):
		order = self.sent(self.dosa)
		pos.add_items(order, [{"menu_item": self.lime, "qty": 1}])
		pos.mark_prepared(order)
		row = self.row(order, self.lime)
		pos.recall_prepared(order, row)
		self.assertEqual(self.line(order, row).kot_status, "New")

	def test_ready_alert_on_a_paid_bill_with_an_unsent_dish(self):
		def alerts():
			return frappe.db.count("Kamra Notification",
				{"property": PROP_A, "subject": ["like", "Order ready%"]})

		order = self.sent(self.dosa)
		pos.add_items(order, [{"menu_item": self.lime, "qty": 1}])
		pos.pay_order(order, "Cash")
		self.assertEqual(alerts(), 0)
		self.assertTrue(pos.mark_prepared(order)["all_prepared"])
		self.assertEqual(alerts(), 1)

		# ready before paying, with a dish never sent: paying tells nobody again
		earlier = self.sent(self.dosa)
		pos.add_items(earlier, [{"menu_item": self.lime, "qty": 1}])
		pos.mark_prepared(earlier)
		pos.pay_order(earlier, "Cash")
		self.assertEqual(alerts(), 1)
