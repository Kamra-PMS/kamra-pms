"""An outlet whose menu prices already include its tax and / or its levy.

The two switches read like the room ones (Displayed rates include tax / the
levy). A bill keeps its lines before tax and levy, so reports, refunds and the
room bill read as before; the menu price sits beside each line, and with tax
inside the price the guest pays exactly what the menu says.
"""

from __future__ import annotations

import frappe

from kamra import (
	cashier, checkout, inventory, menu_modifiers, pos, pos_prices, pos_refunds, settings)
from kamra.printing import escpos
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


class PricesIncludeCase(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_A, business_date=TODAY, currency="INR")
		frappe.cache().hdel(settings.CACHE_KEY, PROP_A)
		self.addCleanup(frappe.cache().hdel, settings.CACHE_KEY, PROP_A)
		self.outlet = frappe.get_doc({
			"doctype": "POS Outlet", "property": PROP_A, "outlet_name": "UT Nett Cafe",
			"outlet_type": "Restaurant", "gst_rate": 10, "levy_label": "Service charge",
			"levy_percent": 10, "levy_taxable": 1,
		}).insert(ignore_permissions=True).name

	def switches(self, tax=1, levy=1, **fields):
		doc = frappe.get_doc("POS Outlet", self.outlet)
		doc.update({"prices_include_tax": tax, "prices_include_levy": levy, **fields})
		doc.save(ignore_permissions=True)

	def dish(self, price, name=None):
		name = name or f"UT Nett {price}"
		found = frappe.db.get_value("Menu Item", {"outlet": self.outlet, "item_name": name})
		return found or frappe.get_doc({
			"doctype": "Menu Item", "property": PROP_A, "outlet": self.outlet,
			"item_name": name, "category": "Food", "price": price,
			"available": 1, "prep_station": "Kitchen",
		}).insert(ignore_permissions=True).name

	def order(self, *lines, **kw):
		"""lines: (menu price, quantity)"""
		kw.setdefault("order_type", "Takeaway")
		return pos.create_order(
			self.outlet, [{"menu_item": self.dish(p), "qty": q} for p, q in lines], **kw)["order"]

	def doc(self, order):
		return frappe.get_doc("POS Order", order)

	def total(self, order):
		return pos.bill_data(order)["grand_total"]


class TestTheFourWays(PricesIncludeCase):
	def test_the_switches_read_like_the_room_switches(self):
		for tax, levy, pays in ((1, 1, 100000), (1, 0, 110000), (0, 1, 110000), (0, 0, 121000)):
			with self.subTest(tax=tax, levy=levy):
				self.switches(tax, levy)
				self.assertAlmostEqual(self.total(self.order((100000, 1))), pays, places=2)

	def test_with_both_off_a_bill_is_exactly_as_before(self):
		self.switches(0, 0)
		doc = self.doc(self.order((35000, 1)))
		self.assertEqual((doc.subtotal, doc.levy_amount, doc.order_total), (35000, 3500, 38500))
		self.assertEqual((doc.items[0].rate, doc.items[0].menu_rate, doc.menu_total), (35000, 0, 0))

	def test_the_lines_are_kept_before_tax_and_levy_beside_the_menu_price(self):
		self.switches(1, 1)
		doc = self.doc(self.order((50000, 1)))
		line = doc.items[0]
		self.assertEqual((line.menu_rate, doc.menu_total), (50000, 50000))
		self.assertAlmostEqual(line.rate, 41322.31405, places=5)
		self.assertAlmostEqual(doc.subtotal + doc.levy_amount, doc.order_total, places=6)
		self.assertAlmostEqual(doc.order_total, 50000 / 1.1, places=6)
		bill = pos.bill_data(doc.name)
		self.assertEqual(bill["grand_total"], 50000)
		self.assertAlmostEqual(sum(p["amount"] for p in bill["tax_parts"]), 4545.45, places=1)

	def test_the_total_is_exactly_the_menu_price_at_any_rates(self):
		# the last two came out a cent off when tax was worked out on the rounded base
		cases = [(18, 10, 0, ((612760, 1),)), (25, 15, 1, ((644.14, 1),))]
		basket = ((50000, 1), (60000, 3), (22000, 7), (12345, 2), (1999, 1))
		for tax in (5, 7, 11, 18):
			for levy in (0, 5, 7, 12.5):
				for taxable in (1, 0):
					cases.append((tax, levy, taxable, basket))
		cents = ((6.95, 3), (14.95, 1), (0.55, 9))
		cases += [(t, lv, 1, cents) for t, lv in ((8, 10), (7.5, 12.5), (5, 7))]
		for tax, levy, taxable, lines in cases:
			with self.subTest(tax=tax, levy=levy, taxable=taxable, lines=lines):
				self.switches(1, 1, gst_rate=tax, levy_percent=levy, levy_taxable=taxable)
				shown = sum(p * q for p, q in lines)
				order = self.order(*lines)
				self.assertEqual(self.total(order), round(shown, 2))
				doc = self.doc(order)
				self.assertAlmostEqual(doc.subtotal + doc.levy_amount, doc.order_total, places=6)

	def test_other_currencies(self):
		for currency, price in (("JPY", 800), ("USD", 14.95), ("KWD", 1.25), ("IDR", 22000)):
			with self.subTest(currency=currency):
				frappe.db.set_value("Property", PROP_A, "currency", currency)
				frappe.clear_document_cache("Property", PROP_A)
				self.switches(1, 1)
				self.assertEqual(self.total(self.order((price, 3))), round(price * 3, 2))

	def test_an_outlet_without_tax_or_levy_keeps_the_price(self):
		self.switches(1, 1, gst_rate=0, levy_percent=0)
		order = self.order((35000, 2))
		bill = pos.bill_data(order)
		self.assertEqual((bill["grand_total"], bill["tax_parts"], bill["levy"]), (70000, [], None))
		self.assertEqual(self.doc(order).items[0].rate, 35000)

	def test_choices_are_part_of_the_menu_price(self):
		self.switches(1, 1)
		dish = self.dish(22000, "UT Nett Americano")
		group = menu_modifiers.save_modifier_group(
			self.outlet, "UT Shot", [{"option_name": "Extra", "price": 5000}], items=[dish])["name"]
		option = frappe.db.get_value("Menu Modifier Option", {"modifier_group": group})
		order = pos.create_order(self.outlet, [{"menu_item": dish, "qty": 2, "modifiers": [option]}],
		                         order_type="Takeaway")["order"]
		self.assertEqual(self.doc(order).items[0].menu_rate, 27000)
		self.assertEqual(self.total(order), 54000)


class TestAnOpenBill(PricesIncludeCase):
	def test_saving_again_changes_nothing_and_a_new_round_is_converted_once(self):
		self.switches(1, 1)
		order = self.order((50000, 1))
		first = self.doc(order).items[0].rate
		self.doc(order).save()
		pos.add_items(order, [{"menu_item": self.dish(22000), "qty": 1}])
		doc = self.doc(order)
		doc.save()
		self.assertEqual(doc.items[0].rate, first)
		self.assertEqual([i.menu_rate for i in doc.items], [50000, 22000])
		self.assertEqual(self.total(order), 72000)

	def test_a_discount_is_money_off_what_the_menu_says(self):
		self.switches(1, 1)
		order = self.order((50000, 1))
		pos.apply_discount(order, 5000, "regular")
		self.assertEqual(self.total(order), 45000)
		doc = self.doc(order)
		self.assertEqual(doc.menu_discount, 5000)
		self.assertAlmostEqual(doc.discount_amount, 5000 / 1.21, places=5)
		doc.save()
		self.assertEqual(self.total(order), 45000)
		pos.apply_discount(order, 10000, "regular")
		self.assertEqual(self.total(order), 40000)
		pos.apply_discount(order, 0, "")
		self.assertEqual(self.total(order), 50000)

	def test_a_discount_larger_than_the_bill_stops_at_the_bill(self):
		self.switches(1, 1)
		order = self.order((50000, 1))
		pos.apply_discount(order, 90000, "all of it")
		self.assertEqual((self.total(order), self.doc(order).menu_discount), (0, 50000))

	def test_a_new_bill_sent_with_a_discount(self):
		self.switches(1, 1)
		out = pos.send_order(self.outlet, [{"menu_item": self.dish(50000), "qty": 1}],
		                     order_type="Takeaway", discount=5000)
		self.assertEqual(self.total(out["order"]), 45000)

	def test_a_bill_keeps_the_switches_it_was_started_with(self):
		self.switches(1, 1)
		inside = self.order((50000, 1))
		self.switches(0, 0)
		on_top = self.order((50000, 1))
		pos.add_items(inside, [{"menu_item": self.dish(22000), "qty": 1}])
		self.assertEqual(self.total(inside), 72000)
		self.switches(1, 1)
		pos.add_items(on_top, [{"menu_item": self.dish(22000), "qty": 1}])
		self.assertAlmostEqual(self.total(on_top), 72000 * 1.21, places=2)

	def test_the_percentages_follow_the_outlet_while_the_bill_is_open(self):
		self.switches(1, 1)
		order = self.order((50000, 1))
		self.switches(1, 1, gst_rate=11, levy_percent=5)
		self.doc(order).save()
		self.assertEqual(self.total(order), 50000)
		self.assertAlmostEqual(self.doc(order).items[0].rate, 50000 / (1.05 * 1.11), places=5)

	def test_a_rate_changed_before_payment_leaves_the_bill_as_it_was_priced(self):
		for tax, levy, pays in ((1, 1, 100000), (1, 0, 110000)):
			with self.subTest(tax=tax, levy=levy):
				self.switches(tax, levy, gst_rate=10, levy_percent=10)
				order = self.order((100000, 1))
				self.switches(tax, levy, gst_rate=11, levy_percent=5)  # nothing saves the bill
				shown = pos.order_detail(order)
				self.assertAlmostEqual(shown["order_total"] + shown.get("menu_tax", 0), pays, places=2)
				pos.pay_order(order, "Cash")
				bill = pos.bill_data(order)
				self.assertEqual((bill["gst_rate"], bill["grand_total"], self.doc(order).paid_amount),
				                 (10, pays, pays))
				self.assertAlmostEqual(sum(p["amount"] for p in bill["tax_parts"]),
				                       bill["taxable"] * 0.10, places=1)

	def test_a_cancelled_bill_does_not_report_its_menu_total_as_tax(self):
		self.switches(1, 1)
		order = self.order((100000, 2))
		pos.cancel_order(order, "Guest left before ordering")
		# what is left on a cancelled bill reads as on any other outlet's
		self.assertAlmostEqual(pos.bill_data(order)["grand_total"],
		                       self.doc(order).order_total * 1.1, places=1)

	def test_a_client_cannot_set_or_change_a_bills_price_basis(self):
		self.switches(0, 0)
		doc = frappe.get_doc({
			"doctype": "POS Order", "property": PROP_A, "outlet": self.outlet,
			"prices_include_tax": 1, "prices_include_levy": 1, "menu_total": 1,
			"items": [{"menu_item": self.dish(35000), "item_name": "x", "qty": 1, "rate": 35000}],
		}).insert(ignore_permissions=True)
		self.assertEqual((doc.prices_include_tax, doc.menu_total, doc.items[0].rate), (0, 0, 35000))
		self.switches(1, 1)
		order = self.order((50000, 1))
		doc = self.doc(order)
		doc.update({"prices_include_tax": 0, "prices_include_levy": 0, "menu_total": 1})
		doc.save()
		self.assertEqual((doc.prices_include_tax, doc.prices_include_levy), (1, 1))
		self.assertEqual(self.total(order), 50000)

	def test_a_split_keeps_menu_prices_and_the_bills_switches(self):
		self.switches(1, 1)
		order = self.order((50000, 1), (22000, 2), table_no="T1")
		self.switches(0, 0)
		row = self.doc(order).items[1].name
		new = pos.split_order(order, [row])["new_order"]
		self.assertEqual((self.total(order), self.total(new)), (50000, 44000))
		self.assertEqual(self.doc(new).items[0].menu_rate, 22000)

	def test_a_complimentary_bill_is_zero(self):
		self.switches(1, 1)
		order = self.order((50000, 1))
		pos.mark_nc(order, "Chef", "birthday")
		self.assertEqual((self.total(order), self.doc(order).levy_amount), (0, 0))
		pos.mark_nc(order, "", undo=1)
		self.assertEqual(self.total(order), 50000)


class TestMoneyAfterwards(PricesIncludeCase):
	def room(self, number="101"):
		rt = make_room_type(PROP_A, "STD", base_price=1000)
		room = make_room(PROP_A, rt, number)
		return room, make_reservation(PROP_A, rt, d(-1), d(1), status="Checked In", room=room)

	def test_the_room_bill_gets_the_menu_price(self):
		for taxable, number in ((1, "101"), (0, "102")):
			with self.subTest(taxable=taxable):
				self.switches(1, 1, levy_taxable=taxable)
				room, _res = self.room(number)
				order = self.order((50000, 3), room=room, order_type="Room Service")
				pos.deliver_order(order)
				lines = frappe.get_all("Folio Charge", filters={"description": ["like", f"%({order})"]},
				                       fields=["amount", "gst_rate"])
				self.assertEqual(len(lines), 2, lines)
				self.assertAlmostEqual(sum(r.amount * (1 + r.gst_rate / 100) for r in lines), 150000, delta=0.0005)

	def test_check_out_asks_for_the_menu_price(self):
		# the last is an outlet as today, with an untaxed levy: 50.000 + 5.000 + 5.000
		cases = ((1, 1, 1, 50000), (1, 1, 0, 50000), (0, 0, 0, 60000))
		for number, (tax, levy, taxable, pays) in enumerate(cases, start=101):
			with self.subTest(tax=tax, levy=levy, taxable=taxable):
				self.switches(tax, levy, levy_taxable=taxable)
				room, res = self.room(str(number))
				order = self.order((50000, 1), room=room, order_type="Room Service")
				row = next(r for r in checkout._pending_bills(res, ["Cash"]) if r["name"] == order)
				self.assertEqual(row["amount"], pays)

	def rounding(self, on):
		frappe.db.set_value("Property", PROP_A, {"currency": "JPY", "round_bill_total": on})
		frappe.clear_document_cache("Property", PROP_A)
		frappe.cache().hdel(settings.CACHE_KEY, PROP_A)

	def test_an_inclusive_bill_is_payable_and_closes_at_check_out(self):
		"""A yen menu price with a fraction: the guest pays whole yen, unless
		the property keeps every decimal."""
		self.switches(1, 1)
		for on, pays, number in ((1, 1000, "101"), (0, 1000.4, "102")):
			with self.subTest(round_bill_total=on):
				self.rounding(on)
				room, res = self.room(number)
				order = self.order((1000.4, 1), room=room, order_type="Room Service")
				row = next(r for r in checkout._pending_bills(res, ["Cash"]) if r["name"] == order)
				self.assertEqual(row["amount"], pays)
				self.assertEqual(self.total(order), pays)
				self.assertRaises(frappe.ValidationError, checkout.assert_no_open_bills, res)
				pos.pay_order(order, "Cash")
				doc = self.doc(order)
				self.assertAlmostEqual(doc.paid_amount, pays, places=6)
				self.assertAlmostEqual(doc.order_total + doc.paid_tax, pays, places=5)
				checkout.assert_no_open_bills(res)

	def test_the_till_takes_the_menu_price_and_refunds_give_it_back(self):
		settings.save_settings(PROP_A, "finance", {"use_cashier_tills": 1})
		cashier.open_session(PROP_A, opening_float=0)
		self.switches(1, 1)
		order = self.order((50000, 1), (22000, 1))
		pos.pay_order(order, "Cash")
		self.assertEqual(frappe.db.get_value("Cashier Transaction", {"pos_order": order}, "amount"), 72000)
		self.assertEqual(self.doc(order).paid_amount, 72000)
		row = self.doc(order).items[1].name
		one = pos_refunds.refund_quote(order, "items", lines=[{"row": row, "qty": 1}])
		self.assertEqual(one["amount"], 22000)
		self.assertEqual(pos_refunds.refund_quote(order, "whole")["amount"], 72000)

	def test_a_paid_bill_keeps_its_figures(self):
		self.switches(1, 1)
		order = self.order((50000, 1))
		pos.pay_order(order, "Cash")
		self.switches(1, 1, gst_rate=11, levy_percent=5)
		before = self.doc(order)
		self.doc(order).save()
		after = self.doc(order)
		self.assertEqual((after.order_total, after.items[0].rate), (before.order_total, before.items[0].rate))
		self.assertEqual(self.total(order), 50000)

	def test_the_network_printer_bill_shows_the_levy_so_it_adds_up(self):
		self.switches(1, 1)
		order = self.order((50000, 1))
		ticket = dict(pos.bill_data(order), kind="Bill", at=TODAY, outlet="UT Nett Cafe", copies=1)
		text = escpos(ticket).decode("latin-1")
		self.assertRegex(text, r"Service charge 10%\s+4132\.23")
		self.assertRegex(text, r"TOTAL\s+50000\.00")

	def test_recipe_margin_is_worked_on_the_price_before_tax_and_levy(self):
		self.switches(1, 1)
		dish = self.dish(121000)
		self.assertAlmostEqual(inventory.menu_recipe(dish)["price"], 100000, places=5)
		row = next(r for r in inventory.recipe_overview(PROP_A) if r["name"] == dish)
		self.assertAlmostEqual(row["price"], 100000, places=5)
		self.switches(0, 0)
		self.assertEqual(inventory.menu_recipe(dish)["price"], 121000)


class TestTheSettings(PricesIncludeCase):
	def test_the_till_is_told_the_switches_and_both_start_off(self):
		row = next(o for o in pos.outlets(PROP_A) if o["name"] == self.outlet)
		self.assertEqual((row["prices_include_tax"], row["prices_include_levy"]), (0, 0))

	def test_an_outlet_without_a_tax_figure_is_costed_as_it_is_billed(self):
		# bills take the default 5% where the rate was never set
		row = {"prices_include_tax": 1, "gst_rate": None, "levy_percent": 0, "levy_taxable": 1}
		self.assertAlmostEqual(pos_prices.before_charges(row, 105), 100, places=5)

	def test_not_where_every_bill_is_e_invoiced(self):
		prop = "UT Nett Riyadh"
		make_property(prop, country="Saudi Arabia", currency="SAR", gstin="310122393500003")
		self.addCleanup(frappe.clear_document_cache, "Property", prop)
		for field in ("prices_include_tax", "prices_include_levy"):
			with self.subTest(field=field), self.assertRaisesRegex(frappe.ValidationError, "e-invoic"):
				frappe.get_doc({
					"doctype": "POS Outlet", "property": prop, "outlet_name": f"UT {field}",
					"outlet_type": "Restaurant", "gst_rate": 15, field: 1,
				}).insert(ignore_permissions=True)
