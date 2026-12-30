# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from kamra import pos_prices
from kamra.localization import money_text


# what was paid, how, and what went back
PAYMENT_FIELDS = ("paid", "payment_mode", "paid_amount", "paid_tax", "refunded_amount")


class POSOrder(Document):
	def validate(self):
		self.guard_payment_fields()
		self.flags.charges = None  # the outlet's percentages, read once per save
		self.keep_price_basis()
		self.read_menu_prices()
		subtotal = 0.0
		for it in self.items:
			it.amount = 0.0 if it.voided else float(it.qty or 1) * float(it.rate or 0)
			subtotal += it.amount
		self.subtotal = subtotal
		# given away in full at menu prices: nothing is left before tax either
		if flt(self.menu_discount) and flt(self.menu_total) <= 0 and not self.nc:
			self.discount_amount = subtotal
		discount = min(float(self.discount_amount or 0), subtotal)
		self.discount_amount = discount
		# NC (no charge): the items stand for the kitchen and the audit,
		# but the bill is zero
		base = 0.0 if self.nc else subtotal - discount
		self.order_total = base + self.apply_levy(base)
		self.keep_menu_tax()
		self.guard_room_posting()
		self.guard_bill_close()
		self.stamp_cashier()

	def guard_payment_fields(self):
		"""The till's own code writes the payment (pay_order, a mode
		correction, a refund), saving with ignore_permissions or db_set. A
		client edit - REST, the desk - may not, or a bill could be marked paid
		with no money taken and then refunded."""
		if self.flags.ignore_permissions:
			return
		before = self.get_doc_before_save()
		for field in PAYMENT_FIELDS:
			if (self.get(field) or None) != ((before.get(field) if before else None) or None):
				frappe.throw(_("Payment details are set by the till, not by editing the bill."))

	def charged(self) -> bool:
		"""Paid, on a room or cancelled: what was charged stays charged."""
		return not self.is_new() and bool(
			self.paid or self.posted_to_folio or self.status == "Cancelled")

	def keep_price_basis(self):
		"""Whether this bill's menu prices include tax and the levy: the outlet's
		switches when the bill was started, kept for its life however the outlet
		is switched later. The server's alone: what a client sends is put back.
		A split hands the new bill the old one's (flags.price_basis)."""
		source = self.get_doc_before_save() or self.flags.price_basis or frappe.db.get_value(
			"POS Outlet", self.outlet, list(pos_prices.FLAGS), as_dict=True) or {}
		for field in pos_prices.FLAGS:
			self.set(field, cint(source.get(field)))

	def _line_tax_rate(self, item, outlet_rate) -> float:
		from kamra.tax_split import effective_rate, parse_split
		try:
			parts = parse_split(item.get("tax_split"))
		except (ValueError, TypeError, KeyError):
			parts = []
		return float(effective_rate(parts)) if parts else float(outlet_rate)

	def read_menu_prices(self):
		"""Where menu prices include tax or the levy, a line is kept before them:
		`menu_rate` is what the menu says and `rate` is worked from it at the
		outlet's percentages while the bill is open. A discount is typed off the
		menu prices and read the same way. Other bills carry neither figure."""
		if not pos_prices.included(self):
			self.menu_total = self.menu_discount = 0
			for it in self.items:
				it.menu_rate = 0
			return
		if self.charged():
			before = self.get_doc_before_save()
			for field in ("menu_total", "menu_discount", "menu_tax", "menu_tax_percent"):
				self.set(field, before.get(field))
			return
		charges = self.outlet_charges()
		menu_subtotal = 0.0
		for it in self.items:
			if not flt(it.menu_rate):
				it.menu_rate = flt(it.rate)  # a new line, priced from the menu
			divisor = pos_prices.divisor(
				self, self._line_tax_rate(it, charges.gst_rate),
				charges.levy_percent, charges.levy_taxable)
			it.rate = flt(flt(it.menu_rate) / divisor, pos_prices.LINE_DIGITS)
			if not it.voided:
				menu_subtotal += float(it.qty or 1) * flt(it.menu_rate)
		if self.is_new() and not flt(self.menu_discount):
			self.menu_discount = self.discount_amount  # sent along with the new bill
		self.menu_discount = max(0.0, min(flt(self.menu_discount), menu_subtotal))
		self.discount_amount = flt(self.menu_discount / divisor, pos_prices.LINE_DIGITS)
		self.menu_total = 0 if self.nc else flt(
			menu_subtotal - self.menu_discount, pos_prices.TOTAL_DIGITS)

	def keep_menu_tax(self):
		"""Where the menu prices include the tax, the tax is part of how the bill
		was priced, like its levy: kept on it, so a rate changed afterwards
		cannot split a bill one way and charge or print it another."""
		if not self.prices_include_tax:
			self.menu_tax = self.menu_tax_percent = 0
		elif not self.charged():
			rate = 0.0 if self.nc else self.outlet_charges().gst_rate
			if self.nc:
				self.menu_tax_percent = rate
				self.menu_tax = 0.0
			elif any((it.get("tax_split") or "").strip() for it in self.items if not it.voided):
				from kamra.pos import _bill_tax
				shown, tax = _bill_tax(self, payable=False)
				self.menu_tax_percent = shown
				self.menu_tax = tax
			else:
				self.menu_tax_percent = rate
				self.menu_tax = pos_prices.tax_inside(self, rate, self.levy_taxable)

	def give_discount(self, amount):
		"""A discount as the till types it: money off the bill, at menu prices
		where the menu includes tax or the levy."""
		self.set("menu_discount" if pos_prices.included(self) else "discount_amount",
		         flt(amount))

	def outlet_charges(self):
		"""The outlet's percentages as a bill is priced with them."""
		if self.flags.charges is None:
			row = frappe.db.get_value(
				"POS Outlet", self.outlet,
				["gst_rate", "levy_label", "levy_percent", "levy_taxable"],
				as_dict=True) or frappe._dict()
			row.gst_rate = pos_prices.tax_rate(row)
			row.levy_percent = float(row.levy_percent or 0)
			row.levy_taxable = 0 if row.levy_taxable == 0 else 1
			self.flags.charges = row
		return self.flags.charges

	def apply_levy(self, base: float) -> float:
		"""The outlet's levy (a service charge) on the bill after discount, as one
		amount added to the order total. Kamra then taxes, settles and posts the
		total as it is; `levy_taxable` says whether the tax is charged on the levy
		too (see pos._bill_tax_base). Worked out while the bill is new or open; once
		it is paid or on a room, what was charged stays charged. NC bills get none."""
		if self.charged():
			return float(self.levy_amount or 0)
		charges = self.outlet_charges()
		percent = charges.levy_percent
		self.levy_label = charges.levy_label or ""
		self.levy_percent = percent
		self.levy_taxable = charges.levy_taxable
		if percent <= 0 or base <= 0:
			self.levy_amount = 0.0
		elif pos_prices.included(self):
			# cut out of, or added to, the menu total, so the pieces add back to it
			total = pos_prices.total_before_tax(
				self, self.menu_total, base, charges.gst_rate, percent, charges.levy_taxable)
			self.levy_amount = flt(total - base, pos_prices.TOTAL_DIGITS)
		else:
			from kamra.ledger import calc_digits
			self.levy_amount = round(base * percent / 100, calc_digits(self.property))
		return self.levy_amount

	def stamp_cashier(self):
		"""The cashier on the bill: whoever closes it (pay_order, a room
		posting or an NC close all land here). Set once, on the close, and
		only here: a value sent by a client is put back. A user with no till
		role (Guest, Administrator, an integration account) leaves it blank."""
		previous = self.get_doc_before_save()
		self.settled_by = previous.settled_by if previous else None
		if self.status != "Delivered" or self.settled_by or \
				(previous and previous.status == "Delivered"):
			return
		from kamra.authz import ADMIN
		from kamra.pos import POS_ROLES
		user = frappe.session.user
		if user not in ("Guest", "Administrator") and \
				set(POS_ROLES + ADMIN) & set(frappe.get_roles(user)):
			self.settled_by = user

	def charges_to_room(self) -> bool:
		"""The bill is meant for a guest's room: room service, or any order
		(a dine-in one too) tied to a room or an in-house stay."""
		return bool(self.room or self.reservation
		            or self.order_type == "Room Service")

	def guard_room_posting(self):
		"""A room bill closes (Delivered) only two ways: it posts to a
		checked-in stay's folio, or it was paid at the outlet. Anything else
		was food served with nothing billed and nothing paid."""
		if self.status != "Delivered" or self.paid or self.nc \
		   or self.posted_to_folio or not self.charges_to_room():
			return
		previous = self.get_doc_before_save()
		if previous and previous.status == "Delivered":
			return
		if self.room and not self.reservation:
			# the guest may have checked in since the order was taken
			self.reservation = frappe.db.get_value(
				"Reservation", {"room": self.room, "status": "Checked In",
				                "property": self.property}, "name")
		status = self.reservation and frappe.db.get_value(
			"Reservation", self.reservation, "status")
		if status != "Checked In":
			where = (_("Room {0}").format(frappe.db.get_value(
				"Room", self.room, "room_number") or self.room)
				if self.room else _("this bill"))
			frappe.throw(_(
				"{0} has no checked-in guest to post to. Take payment at the "
				"outlet to close it.").format(where))
		# a QR order on room number + last name: staff confirm it with the
		# room first (pos.deliver_order room_confirmed=1), or the guest pays
		if self.room_unverified:
			frappe.throw(_(
				"This room order is not verified. Call the room to confirm it, "
				"then confirm it in the POS, or take payment at the outlet."))

	def guard_bill_close(self):
		"""Delivered means the BILL is closed, not that the food left the
		pass (the kitchen tracks that per line: kot_status Prepared). A bill
		closes only when it is settled one of three ways:

		- paid at the outlet (pay_order: Cash / Card / the country's instant modes),
		- signed to a checked-in guest's room (guard_room_posting checks the
		  stay; on_update posts it to the folio),
		- complimentary (NC) authorized through mark_nc.

		A bill with nothing left to charge (every line voided) also closes.
		Anything else was food served with nothing billed and nothing paid."""
		if self.status != "Delivered":
			return
		previous = self.get_doc_before_save()
		if previous and previous.status == "Delivered":
			return
		if self.paid:
			if not self.payment_mode:
				frappe.throw(_("A paid bill needs its payment mode."))
			return
		if self.nc:
			if not (self.nc_authorized_by or "").strip():
				frappe.throw(_("An NC (complimentary) bill needs who "
				              "authorized it before it can close."))
			return
		if self.posted_to_folio or self.charges_to_room():
			# room bills: guard_room_posting has already insisted on a
			# checked-in stay; on_update posts the bill to its folio
			return
		if not any(not it.voided for it in self.items):
			return
		frappe.throw(_(
			"This bill is not settled. Take payment at the outlet, "
			"charge it to an in-house guest's room, or mark it NC with "
			"an authorization before closing it."))

	def on_update(self):
		previous = self.get_doc_before_save()
		old_status = previous.status if previous else None
		if self.status != "Delivered" or old_status == "Delivered":
			return
		# the bill is closing, however it closes: unsent lines leave stock now
		from kamra.inventory import consume_unsent_lines
		consume_unsent_lines(self)
		from kamra.business_date import get_business_date
		self.db_set("business_date", get_business_date(self.property), update_modified=False)
		if self.posted_to_folio or not self.reservation:
			return
		# settled at the outlet (cash, card...) - never also post to the room
		if self.paid:
			return
		# complimentary - there is nothing to charge anywhere
		if self.nc:
			return
		# room-service charge routed by the company's billing rules; any
		# alcohol on the order forces the whole order to the guest folio
		from kamra.folio import _recalculate, target_folio

		res = frappe.get_doc("Reservation", self.reservation)
		lines = self.folio_lines(self.reservation)
		has_alcohol = bool(lines[0]["is_alcohol"])
		folio = frappe.get_doc(
			"Folio",
			target_folio(res, "Food & Beverage", is_alcohol=has_alcohol))
		if folio.status == "Closed":
			frappe.throw("Folio is closed — settle the order directly.")
		for line in lines:
			folio.append("charges", line)
		_recalculate(folio)
		from kamra.ledger import save_folio
		save_folio(folio)
		self.db_set("posted_to_folio", 1, update_modified=False)
		from kamra.webhooks import emit_folio_posted
		posted = folio.charges[-len(lines):]
		for line in posted:
			emit_folio_posted(folio, line)
		from kamra.whatsapp import queue_room_charge_alert
		# the guest is told the whole bill, levy included
		alert = posted[0].as_dict()
		alert["amount"] = float(self.order_total or 0)
		queue_room_charge_alert(folio, alert)

		detail = ", ".join(
			f"{it.item_name} ×{int(it.qty)}" for it in self.items if not it.voided)
		from kamra.savings import log_action
		log_action("post_pos_order", "POS Order", self.name, self.property,
		           minutes_saved=5 if self.source in ("AI Agent", "QR") else 0,
		           rationale=f"{money_text(self.property, round(self.order_total or 0))} {detail} → {folio.name}",
		           channel="API")

	def folio_lines(self, reservation=None) -> list[dict]:
		"""The bill as folio charges: the items, and - when the outlet has a
		levy - the levy as its own line, so the folio shows it and the tax can
		differ between them. Used for a room posting and a company bill."""
		# the outlet's own rate, 0 included (the field defaults new outlets to 5;
		# `or 5` here charged tax at a 0% outlet)
		gst = frappe.db.get_value("POS Outlet", self.outlet, "gst_rate")
		gst = 5 if gst is None else gst
		from kamra.business_date import get_business_date
		has_alcohol = any(
			frappe.db.get_value("Menu Item", it.menu_item, "is_alcohol")
			for it in self.items if it.menu_item and not it.voided
		)
		detail = ", ".join(
			f"{it.item_name} ×{int(it.qty)}" for it in self.items if not it.voided)
		posting_date = get_business_date(self.property)
		where = self.outlet.split('-')[-1]
		levy = float(self.levy_amount or 0)
		items_total = float(self.order_total or 0) - levy
		common = {"posting_date": posting_date, "charge_type": "Food & Beverage",
		          "reservation": reservation, "qty": 1, "auto_posted": 1,
		          "is_alcohol": 1 if has_alcohol else 0}
		split_lines = [it for it in self.items if not it.voided and (it.get("tax_split") or "").strip()]
		if split_lines:
			from kamra.tax_split import effective_rate, parse_split
			lines = []
			live = [it for it in self.items if not it.voided]
			weight = sum(float(it.amount or 0) for it in live) or 1.0
			for it in live:
				share = items_total * float(it.amount or 0) / weight
				raw = (it.get("tax_split") or "").strip()
				parts = parse_split(raw) if raw else []
				lines.append({**common,
				              "description": f"{where}: {it.item_name} ×{int(it.qty)} ({self.name})",
				              "rate": share, "amount": share,
				              "gst_rate": float(effective_rate(parts)) if parts else float(gst),
				              "tax_split": raw or None})
		else:
			lines = [{**common,
			          "description": f"{where}: {detail} ({self.name})",
			          "rate": items_total, "amount": items_total,
			          "gst_rate": float(gst)}]
		if levy > 0:
			label = self.levy_label or "Service charge"
			lines.append({**common,
			              # the bill's name stays in the text: move_room_bill finds its lines by it
			              "description": f"{where}: {label} {float(self.levy_percent or 0):g}% ({self.name})",
			              "rate": levy, "amount": levy,
			              "gst_rate": float(gst) if int(self.levy_taxable or 0) else 0.0})
		return lines
