"""A blocked or Out of Order room takes no guest: not by assignment, not by a
date change and not at check-in."""

from __future__ import annotations

import frappe

from kamra import api
from kamra.tests.audit_fixtures import (
	PROP_A,
	TODAY,
	AuditTestCase,
	d,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)


class RoomOutOfServiceTestCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_A, business_date=TODAY)
		self.rt = make_room_type(PROP_A, "STD", base_price=1000)
		self.room = make_room(PROP_A, self.rt, "101")
		make_room(PROP_A, self.rt, "102")  # so the category is not what refuses

	def stay(self, start=0, end=2, **kw):
		return make_reservation(PROP_A, self.rt, d(start), d(end), **kw)

	def block(self, start, end):
		return frappe.get_doc({"doctype": "Room Block", "property": PROP_A, "room": self.room,
		                       "from_date": d(start), "to_date": d(end),
		                       "block_status": "Active", "reason": "Maintenance"}
		                      ).insert(ignore_permissions=True)

	def refused(self, fn):
		with self.assertRaises(frappe.ValidationError):
			fn()

	def test_a_blocked_room_is_not_taken_for_its_dates(self):
		self.block(0, 2)
		self.refused(lambda: self.stay(room=self.room))
		loose = self.stay()
		loose.room = self.room
		self.refused(loose.save)
		# the night the block ends is free
		self.stay(2, 3, room=self.room)

	def test_dates_cannot_move_onto_a_block(self):
		stay = self.stay(0, 2, room=self.room)
		self.block(2, 4)
		stay.check_out_date = d(3)
		self.refused(stay.save)

	def test_an_out_of_order_room_is_not_taken_or_checked_in_to(self):
		waiting = self.stay(room=self.room)
		api.set_housekeeping_status(self.room, "Out of Order")
		self.refused(lambda: api.check_in(waiting.name))
		self.refused(lambda: self.stay(5, 6, room=self.room))
		# another edit of the stay already on the room still saves
		waiting.reload()
		waiting.special_requests = "Late arrival"
		waiting.save(ignore_permissions=True)

	def test_a_room_with_a_held_booking_is_not_blocked(self):
		self.stay(room=self.room, status="Held")
		self.refused(lambda: self.block(0, 2))
