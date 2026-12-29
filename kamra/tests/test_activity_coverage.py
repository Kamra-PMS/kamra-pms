"""What people change reaches the activity log: setup and price edits from
the generic screens, the reasons they type, and rows that used to be hidden."""

from __future__ import annotations

from unittest.mock import patch

import frappe
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from kamra import activity, api, cashier, enquiries, folio_tabs, housekeeping, laundry, ledger, pos, tickets
from kamra.agents_api import activity_feed
from kamra.tests.audit_fixtures import (
	PROP_A,
	PROP_B,
	TODAY,
	AuditTestCase,
	d,
	make_guest,
	make_property,
	make_reservation,
	make_room,
	make_room_type,
)

LOG = "Agent Action Log"


HAD: set = set()  # what the site's log held before the test


def rows(action: str, name: str | None = None) -> list:
	filters = {"action_type": action, "name": ("not in", list(HAD) or [""])}
	if name:
		filters["reference_name"] = name
	return frappe.get_all(LOG, filters=filters, order_by="creation desc, name desc",
	                      fields=["name", "property", "rationale", "reference_doctype", "reference_name",
	                              "before_snapshot", "after_snapshot"])


class ActivityCase(AuditTestCase):
	properties = (PROP_A, PROP_B)

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- test fixture
		make_property(PROP_A, business_date=TODAY)
		self.rt = make_room_type(PROP_A)
		self.room = make_room(PROP_A, self.rt, "101")
		HAD.clear()
		HAD.update(frappe.get_all(LOG, pluck="name", limit_page_length=0))

	def screen(self, path="/api/resource/Anything"):
		"""The request a generic screen makes."""
		return patch.object(frappe.local, "request", Request(EnvironBuilder(path=path).get_environ()),
		                    create=True)

	def last(self, action, name=None):
		found = rows(action, name)
		self.assertTrue(found, f"no {action} row")
		return found[0]

	def outlet(self):
		return frappe.get_doc({"doctype": "POS Outlet", "property": PROP_A, "outlet_name": "UT Cafe",
		                       "gst_rate": 0}).insert(ignore_permissions=True)

	def dish(self, outlet, name="UT Rice", price=100):
		return frappe.get_doc({"doctype": "Menu Item", "property": PROP_A, "outlet": outlet, "item_name": name,
		                       "category": "Food", "price": price, "available": 1}).insert(ignore_permissions=True)


class TestSetupEdits(ActivityCase):
	def voucher(self, **more):
		return frappe.get_doc({"doctype": "Discount Voucher", "property": PROP_A, "voucher_code": "UTWELCOME",
		                       "discount_type": "Percent", "value": 10, **more}).insert()

	def test_a_voucher_added_changed_and_deleted_is_logged_and_can_still_be_deleted(self):
		with self.screen():
			doc = self.voucher()
			added = self.last("discount_voucher_added", doc.name)
			self.assertIn("UTWELCOME", added.rationale)
			self.assertIn("Value 10", added.rationale)
			self.assertEqual(added.property, PROP_A)
			doc = frappe.get_doc("Discount Voucher", doc.name)
			doc.value = 20
			doc.save()
			changed = self.last("discount_voucher_changed", doc.name)
			self.assertIn("Value 10 → 20", changed.rationale)
			self.assertIn("20", changed.after_snapshot)
			frappe.delete_doc("Discount Voucher", doc.name)
		gone = self.last("discount_voucher_deleted")
		self.assertIn("UTWELCOME", gone.rationale)
		self.assertEqual(gone.property, PROP_A)
		self.assertFalse(rows("discount_voucher_changed", doc.name))  # kept, without the link
		self.assertTrue(rows("discount_voucher_changed"))

	def test_saving_without_a_change_writes_nothing(self):
		doc = self.voucher()
		with self.screen():
			frappe.get_doc("Discount Voucher", doc.name).save()
		self.assertFalse(rows("discount_voucher_changed"))

	def test_a_record_without_a_name_of_its_own_is_told_by_its_facts(self):
		rate = laundry.save_laundry_rate(PROP_A, "Shirt", "Dry Clean", 20)["name"]
		laundry.save_laundry_rate(PROP_A, "Shirt", "Dry Clean", 25, name=rate)
		text = self.last("laundry_rate_changed", rate).rationale
		self.assertIn("Item Shirt", text)
		self.assertIn("→ 25", text)
		laundry.delete_laundry_rate(rate)
		text = self.last("laundry_rate_deleted").rationale
		self.assertIn("Shirt", text)
		self.assertNotIn(rate, text)

	def test_a_save_by_kamras_own_code_is_not_a_second_row(self):
		self.voucher()
		self.assertFalse(rows("discount_voucher_added"))

	def test_room_type_price_and_menu_price(self):
		item = self.dish(self.outlet().name)
		self.assertIn("UT Rice", self.last("menu_item_added", item.name).rationale)
		with self.screen():
			rt = frappe.get_doc("Room Type", self.rt)
			rt.base_price = 1250
			rt.save()
		self.assertIn("→ 1,250", self.last("room_type_changed", self.rt).rationale)
		item.reload()
		item.price = 120
		item.save()
		self.assertIn("→ 120", self.last("menu_item_changed", item.name).rationale)

	def test_personal_and_secret_values_are_only_named(self):
		guest = make_guest("UT Private", phone="+6281100022233")
		with self.screen():
			doc = frappe.get_doc("Guest", guest)
			doc.update({"email": "private@example.com", "id_number": "X9988776"})
			doc.save()
		row = self.last("guest_changed", guest)
		said = f"{row.rationale}{row.before_snapshot}{row.after_snapshot}"
		self.assertIn("changed", row.rationale)
		for secret in ("private@example.com", "X9988776", "81100022233"):
			self.assertNotIn(secret, said)

	def test_a_key_or_password_field_is_never_shown_on_any_record(self):
		shown = []
		for dt in frappe.get_all("DocType", {"module": "Kamra", "istable": 0}, pluck="name", limit_page_length=0):
			doc = frappe.new_doc(dt)
			shown += [f"{dt}.{f.fieldname}" for f in activity._fields(doc) if not activity._named_only(doc, f)
			          and (f.fieldtype == "Password" or f.fieldname.endswith(
				("_secret", "_token", "_key", "password", "_phone", "_email", "_pin", "_url")))]
		self.assertEqual(shown, [])

	def test_quiet_and_a_failure_in_the_recorder_never_stop_the_save(self):
		with self.screen(), activity.quiet():
			self.voucher()
		self.assertFalse(rows("discount_voucher_added"))
		with self.screen(), patch("kamra.activity._facts", side_effect=ValueError("x")):
			self.voucher(voucher_code="UTSECOND")
		self.assertTrue(frappe.db.exists("Discount Voucher", {"voucher_code": "UTSECOND"}))

	def test_a_file_on_a_bill_added_and_removed(self):
		res = make_reservation(PROP_A, self.rt, TODAY, d(1), status="Checked In", room=self.room)
		folio = frappe.db.get_value("Folio", {"reservation": res.name})
		with self.screen("/api/method/upload_file"):
			f = frappe.get_doc({"doctype": "File", "file_name": "ut-po.txt", "content": b"PO", "is_private": 1,
			                    "attached_to_doctype": "Folio", "attached_to_name": folio}).insert()
		self.assertIn("ut-po", self.last("document_added", folio).rationale)
		with self.screen(f"/api/resource/File/{f.name}"):
			frappe.delete_doc("File", f.name)
		self.assertEqual(self.last("document_removed", folio).property, PROP_A)


class TestPropertyOfARow(ActivityCase):
	def test_a_row_about_a_bill_finds_its_hotel(self):
		res = make_reservation(PROP_A, self.rt, TODAY, d(1), status="Checked In", room=self.room)
		folio = frappe.db.get_value("Folio", {"reservation": res.name})
		from kamra.savings import log_action
		name = log_action("cancel_invoice", "Folio", folio, rationale="UT")
		self.assertEqual(frappe.db.get_value(LOG, name, "property"), PROP_A)
		self.assertIn(name, [r["name"] for r in activity_feed(property=PROP_A, limit=200)])

	def test_the_patch_fills_old_rows_and_only_those(self):
		from kamra.patches.v49.activity_log_rows_find_their_property import execute
		from kamra.savings import log_action
		res = make_reservation(PROP_A, self.rt, TODAY, d(1), status="Checked In", room=self.room)
		folio = frappe.db.get_value("Folio", {"reservation": res.name})
		old, other = (log_action("allowance", "Folio", folio, rationale="UT") for _ in range(2))
		frappe.db.set_value(LOG, old, "property", None)
		frappe.db.set_value(LOG, other, "property", PROP_B)
		execute()
		execute()
		self.assertEqual(frappe.db.get_value(LOG, old, "property"), PROP_A)
		self.assertEqual(frappe.db.get_value(LOG, other, "property"), PROP_B)

	def test_a_chain_row_shows_to_who_sees_every_hotel_only(self):
		from kamra.savings import log_action
		name = log_action("merge_guests", "Guest", make_guest("UT Chain"), rationale="UT")
		frappe.db.set_value(LOG, name, "property", None)
		self.assertIn(name, [r["name"] for r in activity_feed(property=PROP_A, limit=200)])
		with patch("kamra.authz.restricted_properties", return_value={PROP_A}):
			self.assertNotIn(name, [r["name"] for r in activity_feed(property=PROP_A, limit=200)])


class TestActions(ActivityCase):
	def test_a_booking_says_voucher_price_source_and_room(self):
		frappe.get_doc({"doctype": "Discount Voucher", "property": PROP_A, "voucher_code": "UTTEN",
		                "discount_type": "Percent", "value": 10}).insert()
		with patch("kamra.api.nowdate", return_value=TODAY):
			out = api.create_booking(PROP_A, self.rt, d(1), d(2), guest_name="UT Booker", phone="+628110007001",
			                         source="Phone", room=self.room, voucher_code="UTTEN")
		text = self.last("create_reservation", out["reservation"]).rationale
		for part in ("UT Booker", "UTTEN", "source Phone", "room 101", "900"):
			self.assertIn(part, text)

	def test_check_in_names_the_guest_and_room(self):
		res = make_reservation(PROP_A, self.rt, TODAY, d(1), status="Checked In", room=self.room)
		self.assertIn("room 101", self.last("check_in", res.name).rationale)

	def test_guest_names_and_stay_times(self):
		res = make_reservation(PROP_A, self.rt, d(1), d(2))
		api.add_occupant_names(res.name, "Ann Lee, Bob Ray")
		self.assertIn("Ann Lee, Bob Ray", self.last("guest_list_changed", res.name).rationale)
		api.set_stay_times(res.name, eta="15:00")
		self.assertIn("15:00", self.last("set_stay_times", res.name).rationale)

	def test_bill_actions_carry_the_reason(self):
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), status="Checked In", room=self.room)
		folio = frappe.db.get_value("Folio", {"reservation": res.name})
		folio_tabs.add_folio_note(folio, "Call the company first")
		self.assertIn("Call the company", self.last("folio_note", folio).rationale)
		ledger.record_folio_reprint(folio, reason="Guest lost it")
		self.assertIn("Guest lost it", self.last("folio_reprint", folio).rationale)
		extra = api.split_folio(res.name)["folio"]
		self.assertTrue(rows("folio_opened", extra))
		api.split_folio(res.name)
		self.assertEqual(len(rows("folio_opened", extra)), 1)
		api.delete_folio(extra)
		self.assertIn(extra, self.last("folio_deleted", res.name).rationale)

	def test_text_typed_beside_a_picked_reason_is_kept(self):
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), status="Checked In", room=self.room)
		folio = frappe.db.get_value("Folio", {"reservation": res.name})
		cashier.open_session(PROP_A, opening_float=1000)

		def charge(what, amount=100):
			api.add_folio_charge(folio, "Misc", what, amount)
			return next(c for c in reversed(frappe.get_doc("Folio", folio).charges) if c.description == what)

		line = charge("Tour").name
		api.void_folio_charge(folio, line, reason="Rained all day", reason_code="VOID-GUEST")
		self.assertIn("VOID-GUEST: Rained all day", self.last("void_charge", folio).rationale)
		# the line on the bill keeps the picked reason only
		reversal = next(c for c in frappe.get_doc("Folio", folio).charges if c.reversal_of == line)
		self.assertEqual(reversal.void_reason, "VOID-GUEST")
		self.assertNotIn("Rained", reversal.description)

		api.correct_folio_charge(folio, charge("Spa").name, amount=80, reason="Wrong price list",
		                         reason_code="VOID-ERR")
		self.assertIn("VOID-ERR: Wrong price list", self.last("correct_charge", folio).rationale)

		owed = frappe.db.get_value("Folio", folio, "balance")
		api.add_folio_payment(folio, "Cash", owed + 50)
		api.refund_folio_payment(folio, 50, "Cash", reason="Counted twice", reason_code="REF-OVER")
		self.assertIn("REF-OVER: Counted twice", self.last("folio_refund", folio).rationale)
		self.assertEqual(frappe.get_doc("Folio", folio).payments[-1].reference, "REF-OVER")

	def test_a_long_reason_is_kept_to_500_characters(self):
		long = "r" * 499 + "END"
		res = make_reservation(PROP_A, self.rt, TODAY, d(2), status="Checked In", room=self.room)
		folio = frappe.db.get_value("Folio", {"reservation": res.name})
		api.add_folio_charge(folio, "Misc", "Tour", 100)
		api.void_folio_charge(folio, frappe.get_doc("Folio", folio).charges[-1].name, reason=long)
		outlet = self.outlet().name
		order = pos.create_order(outlet, [{"menu_item": self.dish(outlet).name, "qty": 1}], table_no="4",
		                         order_type="Dine In")["order"]
		pos.cancel_order(order, reason=long)
		second = make_room(PROP_A, self.rt, "102")
		api.move_reservation(res.name, second, reason=long)
		for action, name in (("void_charge", folio), ("pos_cancel_order", order), ("room_move", res.name)):
			text = self.last(action, name).rationale
			self.assertIn("r" * 499 + "E", text, action)
			self.assertNotIn("END", text, action)
		activity.log_row("ut_long", "Folio", folio, PROP_A, "x" * 3000, "The reason")
		self.assertIn("The reason", self.last("ut_long", folio).rationale)

	def test_optional_notes_are_kept(self):
		outlet = self.outlet().name
		order = pos.create_order(outlet, [{"menu_item": self.dish(outlet).name, "qty": 1}], table_no="3",
		                         order_type="Dine In", notes="Birthday", allergy_note="Peanuts")["order"]
		text = self.last("pos_order", order).rationale
		self.assertIn("Note: Birthday", text)
		self.assertNotIn("Peanuts", text)  # about a guest's health: on the order, not in the log
		frappe.db.set_value("Room", self.room, "occupancy_status", "Occupied")
		case = housekeeping.open_room_discrepancy(PROP_A, self.room, note="Lights were on")["case"]
		self.assertIn("Lights were on", self.last("room_discrepancy_opened", case).rationale)

	def test_cash_desk(self):
		sess = cashier.open_session(PROP_A, opening_float=500)["name"]
		self.assertIn("500", self.last("till_opened", sess).rationale)
		cashier.open_session(PROP_A)
		self.assertEqual(len(rows("till_opened", sess)), 1)
		cashier.post_paid_out(PROP_A, 50, "Taxi for a guest", payee="Driver")
		self.assertIn("Taxi for a guest", self.last("paid_out", sess).rationale)
		out = cashier.post_petty_cash(PROP_A, 20, "Shop", "Miscellaneous", "Light bulbs")
		self.assertIn("Light bulbs", self.last("petty_cash", out["voucher"]).rationale)
		cashier.cash_drop(PROP_A, 100)
		self.assertTrue(rows("cash_drop", sess))
		cashier.close_session(sess, counted_cash=300, notes="Short, checking")
		text = self.last("till_closed", sess).rationale
		self.assertIn("Short, checking", text)
		self.assertIn("330", text)

	def test_restaurant_order_from_order_to_payment(self):
		outlet = self.outlet().name
		rice, tea = self.dish(outlet), self.dish(outlet, "UT Tea", 40)
		order = pos.create_order(outlet, [{"menu_item": rice.name, "qty": 2}], table_no="7",
		                         order_type="Dine In")["order"]
		self.assertIn("Table 7: 2 × UT Rice", self.last("pos_order", order).rationale)
		pos.add_items(order, [{"menu_item": tea.name, "qty": 1}])
		self.assertIn("1 × UT Tea", self.last("pos_add_items", order).rationale)
		line = next(i.name for i in frappe.get_doc("POS Order", order).items if i.menu_item == tea.name)
		pos.remove_item(order, line)
		self.assertIn("1 × UT Tea", self.last("pos_remove_item", order).rationale)
		pos.apply_discount(order, 20, "Long wait")
		self.assertIn("Long wait", self.last("pos_discount", order).rationale)
		pos.mark_nc(order, "Chef Wayan", "Owner's friend")
		text = self.last("pos_complimentary", order).rationale
		self.assertIn("Chef Wayan", text)
		self.assertIn("Owner's friend", text)
		pos.mark_nc(order, "", undo=1)
		cashier.open_session(PROP_A, opening_float=0)
		pos.pay_order(order, "Cash")
		self.assertIn("180", self.last("pos_payment", order).rationale)
		pos.change_payment_mode(order, "UPI", "Pressed the wrong one")
		text = self.last("pos_payment_mode", order).rationale
		self.assertIn("Cash → UPI", text)
		self.assertIn("Pressed the wrong one", text)

	def test_laundry_ticket_and_enquiry_reasons(self):
		order = laundry.request_pickup(PROP_A, order_type="House", house_label="Pool towels")["order"]
		laundry.cancel_laundry(order, "Machine broken")
		self.assertIn("Machine broken", self.last("laundry_cancelled", order).rationale)
		ticket = frappe.get_doc({"doctype": "Service Ticket", "property": PROP_A, "subject": "UT leak",
		                         "category": frappe.get_meta("Service Ticket").get_field("category").options.split("\n")[-1],
		                         }).insert().name
		tickets.start_ticket(ticket)
		tickets.resolve_ticket(ticket, "Fixed")
		tickets.reopen_ticket(ticket, "Leaks again")
		self.assertIn("Leaks again", self.last("ticket_reopened", ticket).rationale)
		with patch("kamra.business_date.get_business_date", return_value=TODAY):
			enquiry = enquiries.save_enquiry(PROP_A, "UT Asker", self.rt, d(3), d(4), phone="+628110007002")["enquiry"]
		self.assertTrue(rows("room_enquiry_added", enquiry))
		enquiries.drop_enquiry(enquiry, "Too expensive")
		self.assertIn("Too expensive", self.last("room_enquiry_dropped", enquiry).rationale)
		self.assertFalse(rows("room_enquiry_changed", enquiry))

	def test_room_block_and_cancel_notes(self):
		out = api.create_room_block(PROP_A, self.room, d(5), d(6), reason="Maintenance", note="New carpet")
		self.assertIn("New carpet", self.last("room_block", out["name"]).rationale)
		res = make_reservation(PROP_A, self.rt, d(8), d(9))
		api.cancel_reservation(res.name, reason="Guest request", note="Flight cancelled")
		self.assertTrue(any("Flight cancelled" in (r.rationale or "") for r in frappe.get_all(
			LOG, {"reference_name": res.name}, ["rationale"])))

	def test_a_till_difference_and_a_message_to_a_guest(self):
		from kamra import whatsapp
		with patch("kamra.cashier.get_setting", return_value=10):
			sess = cashier.open_session(PROP_A, opening_float=100)["name"]
			cashier.close_session(sess, counted_cash=40)
		cashier.approve_variance(sess, "Found in the drawer")
		self.assertIn("Found in the drawer", self.last("till_difference_approved", sess).rationale)
		with patch("kamra.whatsapp.send_text", return_value={"sent": True}):
			whatsapp.reply(PROP_A, "628110007009", "Your private words")
		row = self.last("whatsapp_reply")
		self.assertEqual(row.property, PROP_A)
		self.assertNotIn("private words", row.rationale)

	def test_a_refused_void_keeps_both_reasons(self):
		outlet = self.outlet().name
		order = pos.create_order(outlet, [{"menu_item": self.dish(outlet).name, "qty": 1}], table_no="2",
		                         order_type="Dine In")["order"]
		doc = frappe.get_doc("POS Order", order)
		app = frappe._dict(name="UT Approver", user="Administrator")
		with patch("kamra.approval_hook.handler", return_value=app), patch("kamra.approval_hook.tell"):
			with patch("kamra.approval_hook.is_app", return_value=False):
				pos._void_app(doc, list(doc.items), "Guest left", None, 0, False)
			with patch("kamra.approval_hook.is_app", return_value=True):
				pos._void_app(frappe.get_doc("POS Order", order), list(doc.items), "Already cooked", None, 0, False)
		text = self.last("pos_void_rejected", order).rationale
		self.assertIn("Guest left", text)
		self.assertIn("Already cooked", text)

	def test_a_booking_over_the_rooms_capacity_says_why(self):
		frappe.db.set_value("Room Type", self.rt, {"adults_capacity": 2, "max_extra_beds": 1})
		out = api.create_booking(PROP_A, self.rt, d(1), d(2), guest_name="UT Crowd", phone="+628110007003",
		                         adults=3, over_capacity_reason="Extra bed agreed")
		self.assertIn("over capacity: Extra bed agreed",
		              self.last("create_reservation", out["reservation"]).rationale)

	def test_amounts_follow_the_hotels_currency(self):
		from kamra.localization import amount_text
		for digits in (0, 2, 3):
			with patch("kamra.localization.amount_digits", return_value=digits):
				df = frappe.get_meta("Room Type").get_field("base_price")
				self.assertEqual(activity._shown(df, 1234.5, PROP_A), amount_text(PROP_A, 1234.5))
				self.assertEqual(activity._shown(df, 1234, PROP_A), f"{1234:,.{digits}f}")
