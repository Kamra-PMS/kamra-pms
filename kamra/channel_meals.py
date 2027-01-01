"""Meal plans on the channels.

A Channel Room Mapping can say which meal plan its provider rate plan includes
(EP, CP, MAP or AP). Kamra then sends the room and the meal as one price, and a
booking that comes back is saved with that meal plan, its meal taken out of the
channel's total. Only mappings with a meal plan are touched."""

from __future__ import annotations

from decimal import Decimal

import frappe


def meal_plan_of(property: str, code: str | None) -> str | None:
	"""The property's meal plan with this code. One that is switched off still
	counts: the channel goes on selling it, and never without its price."""
	if not (property and code):
		return None
	return frappe.db.get_value("Meal Plan", {"property": property, "code": code}, "name")


def meal_in_price(property: str, meal_plan: str, adults, children=0,
                  rate_plan: str | None = None) -> Decimal:
	"""What one night of the meal comes to inside a price that holds it, as a
	channel's does: with its tax, and with the levy where the property's own
	prices hold the levy. At the meal price of `rate_plan`, when that plan moves
	meals too."""
	from kamra.pricing import extra_reading, levy_extras_percent, levy_is_taxed, meal_night_net
	from kamra.tax_split import meal_rate, meal_split
	plan = frappe.get_cached_doc("Meal Plan", meal_plan)
	reading = extra_reading(property)
	net = meal_night_net(property, plan, adults, children, reading, rate_plan)
	tax = Decimal(str(meal_rate(property, meal_split(property, plan)))) / 100
	levy = Decimal(0)
	if reading["levy_included"]:
		levy = net * Decimal(str(levy_extras_percent(frappe.get_cached_doc("Property", property)))) / 100
	return net * (1 + tax) + levy * ((1 + tax) if levy_is_taxed(property) else 1)


def meal_to_send(property: str, code: str, adults, rate_plan: str | None,
                 room_sent, room_gst) -> Decimal | None:
	"""The meal part of a price going out, on the same footing as the room part:
	what the channel (or the mapping's markup) adds to the room for tax brings
	the meal back to the price the guest pays for it. `room_sent` is what is sent
	for a room worth 1 before tax. None when the property has no such plan: the
	night is then not sold, rather than sold with a meal nobody charged."""
	from kamra.pricing import room_displayed_rate
	meal_plan = meal_plan_of(property, code)
	if not meal_plan:
		return None
	guest_pays = room_displayed_rate(property, 1, room_gst, tax_included=True)
	return meal_in_price(property, meal_plan, adults, rate_plan=rate_plan) \
		* Decimal(str(room_sent)) / guest_pays


KEEP_MEAL_PRICE = "Keep breakfast price"
SHARE_DISCOUNT = "Share the discount"


def link_event(conn, e: dict) -> dict:
	"""What a booking's provider rate plan is in Kamra: {"rate_plan", "meal_plan"},
	the latter only when its mapping says which meals it includes. Empty when no
	mapping has the id. A derived provider plan is found by its parent's id."""
	ids = e.get("external_rate_ids") or [e.get("external_rate_id")]
	for rate_id in filter(None, ids):  # nosemgrep: frappe-no-functional-code -- drops empty ids
		m = frappe.db.get_value("Channel Room Mapping",
			{"connection": conn.name, "external_rate_id": str(rate_id)},
			["rate_plan", "meal_plan_code"], as_dict=True)
		if m:
			out = {"rate_plan": m.rate_plan or None}
			meal_plan = meal_plan_of(conn.property, m.meal_plan_code)
			if meal_plan:
				out["meal_plan"] = meal_plan
			return out
	return {}


def note_of_event(e: dict, linked: dict) -> str | None:
	"""For staff, when Kamra cannot tell the meal plan: what the channel wrote
	about meals, if it wrote anything."""
	said = e.get("meal_text")
	if linked.get("meal_plan") or not isinstance(said, str) or not said.strip():
		return None
	return f"Meals, from {e.get('channel') or 'the channel'}: {said.strip()[:200]}"


class MealsInTotal:
	"""Takes a stay's meals out of a channel's nightly prices. The guest pays the
	channel's price, whatever the split."""

	def __init__(self, doc):
		from kamra.folio import booking_reading
		from kamra.pricing import meal_night_net
		from kamra.settings import get_setting
		from kamra.tax_split import meal_split
		self.doc = doc
		plan = frappe.get_cached_doc("Meal Plan", doc.meal_plan)
		self.split = meal_split(doc.property, plan)
		self.net = round(float(meal_night_net(
			doc.property, plan, doc.adults or 1, doc.children, booking_reading(doc),
			doc.plan_on_price())), 6)
		self.full = self.guest_pays(meal=self.net)
		self.share = get_setting(doc.property, "ota_discount_meals") == SHARE_DISCOUNT

	def guest_pays(self, room=0, gst=0, meal=0) -> float:
		return sum(self.doc._night_money(frappe._dict(
			rate=room, gst_rate=gst, meal_amount=meal, meal_tax_split=self.split), on_top=False))

	def nights_billed_whole(self) -> set[str]:
		"""Nights on the bill with the meal inside the room line, charged before the
		meal plan was known. A meal line for them now would charge it twice."""
		from kamra.folio import _charge_posted, charged_nights
		if self.doc.is_new():
			return set()
		return {night for night in charged_nights(self.doc.name)
		        if not _charge_posted(self.doc.name, "Meal Plan", night)}

	def normal_price(self, date) -> float:
		"""What the hotel asks for this night, room and meal, with no channel
		markup; 0 when it cannot be priced."""
		from frappe.utils import add_days

		from kamra.pricing import quote
		doc = self.doc
		try:
			q = quote(doc.property, doc.room_type, str(date), str(add_days(date, 1)),
			          adults=int(doc.adults or 1), children=doc.billable_children(),
			          rate_plan=doc.rate_plan or None, check_restrictions=False, booking_window=False)
			return self.guest_pays(float(q["room_total"]), q["nightly"][0]["gst_rate"], self.net)
		except Exception:
			return 0.0

	def of_night(self, date, gross: float) -> tuple[float, float]:
		"""(the meal before tax, what the guest pays for it) inside a night sold
		at `gross`. The full meal price, unless the hotel shares a channel's
		discount between room and meal, or the night was sold for no more than
		the meal alone."""
		if self.full <= 0:
			return 0.0, 0.0
		part = 1.0
		if self.share or self.full >= gross:
			normal = self.normal_price(date)
			if normal > gross:
				part = gross / normal
			elif self.full >= gross:  # no price to compare with: one line, as before
				return 0.0, 0.0
		net = round(self.net * part, 6)
		return net, self.guest_pays(meal=net)
