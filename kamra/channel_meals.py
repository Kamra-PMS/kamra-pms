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
