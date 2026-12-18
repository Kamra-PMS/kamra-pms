"""Reservation saves take their locks in one order and touch few rows
(#984, #985)."""

from unittest.mock import patch

import frappe
from frappe.model.document import Document
from frappe.utils import add_days, nowdate

from kamra.kamra.doctype.reservation import reservation as res_mod
from kamra.tests.audit_fixtures import (PROP_A, AuditTestCase, make_property,
                                        make_reservation, make_room_type)


def day(n: int) -> str:
	return str(add_days(nowdate(), n))


class TestReservationLocking(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		make_property(PROP_A)
		self.rt = make_room_type(PROP_A)

	def test_a_save_locks_the_property_before_its_own_row(self):
		doc = frappe.get_doc("Reservation", make_reservation(PROP_A, self.rt, day(5), day(7)).name)
		order = []
		lock = res_mod.lock_property_for_inventory
		load = Document.load_doc_before_save

		def locking(prop):
			order.append("property")
			return lock(prop)

		def loading(this, **kw):
			order.append("row")
			return load(this, **kw)

		with patch.object(res_mod, "lock_property_for_inventory", locking), \
				patch.object(Document, "load_doc_before_save", loading):
			doc.special_requests = "lock order"
			doc.save(ignore_permissions=True)
		self.assertEqual(order[:2], ["property", "row"])

	def test_no_villa_scan_at_a_property_without_villas(self):
		make_reservation(PROP_A, self.rt, day(5), day(7))
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
			rows = res_mod.villa_lockout_bookings(PROP_A, self.rt, day(5), day(7),
			                                      for_update=True)
		self.assertEqual(rows, [])
		self.assertFalse(any("tabReservation" in str(c.args[0]) for c in sql.call_args_list))

	def test_a_villa_still_locks_out_its_rooms(self):
		villa = make_room_type(PROP_A, "VIL", base_price=5000, room_category="Villa")
		booked = make_reservation(PROP_A, villa, day(5), day(7)).name
		rows = res_mod.villa_lockout_bookings(PROP_A, self.rt, day(5), day(7))
		self.assertIn(booked, [r.name for r in rows])

	def test_the_locking_reads_have_indexes(self):
		res_mod.on_doctype_update()
		have = {}
		for r in frappe.db.sql("SHOW INDEX FROM `tabReservation`", as_dict=True):
			have.setdefault(r.Key_name, []).append((r.Seq_in_index, r.Column_name))
		cols = {tuple(c for _, c in sorted(v)) for v in have.values()}
		for want in (("room_type", "status", "check_in_date"),
		             ("room", "status", "check_in_date"),
		             ("property", "status", "check_in_date")):
			self.assertIn(want, cols)
