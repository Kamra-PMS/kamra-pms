# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

"""Guest QR ordering: a guest scans the QR on a table (or opens the outlet's
link from their stay page), sees the outlet's menu and sends an order.

The order lands in the POS as a bill nobody has sent to the kitchen yet
(status Placed, source QR). Staff check it and accept it, which is the
normal KOT send; or they cancel it with a reason. The page takes no
payment. A room order needs a checked-in stay, proved by the guest's own
stay link (precheckin_token) or by room number and last name. A room
number and last name can be learned by anyone, so such an order is flagged
`room_unverified` and the POS asks staff to confirm it with the room before
charging it; an outlet can refuse them (`qr_room_needs_stay_link`).

The QR links carry the outlet's `guest_order_code`, a random code set when
staff turn QR ordering on and cleared when they turn it off, so outlet
names can't be guessed into an ordering page.
"""

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, get_url

from kamra.activity import log_row
from kamra.activity import room_number as number_of
from kamra.authz import act_as, require_perm
from kamra.install import AGENT_EMAIL

MAX_LINES = 30
MAX_QTY = 20


def _url(code: str, table: str | None = None) -> str:
	from urllib.parse import quote
	url = f"{get_url()}/kamra/order/{code}"
	return f"{url}?table={quote(table, safe='')}" if table else url


def _tables(raw: str | None) -> list[str]:
	from kamra.pos import _parse_tables
	return [t for t, _seats, _area in _parse_tables(raw or "")]


def _outlet_by_code(code: str):
	if not code or len(code) < 16:
		frappe.throw(_("This ordering link is not valid."))
	name = frappe.db.get_value(
		"POS Outlet", {"guest_order_code": code, "disabled": 0}, "name")
	if not name:
		frappe.throw(_("This ordering link is not valid anymore. Ask the staff for the menu."))
	return frappe.get_doc("POS Outlet", name)


# ── staff ────────────────────────────────────────────────────────────────────

@frappe.whitelist(methods=["POST"])
@require_perm("POS Outlet", "write")
def set_guest_ordering(outlet: str, enable: int = 1):
	"""Turn guest QR ordering on (a new random code) or off (the code is
	cleared, so every printed QR for this outlet stops working)."""
	doc = frappe.get_doc("POS Outlet", outlet)
	code = (doc.guest_order_code or frappe.generate_hash(length=24)) if cint(enable) else None
	doc.db_set("guest_order_code", code)
	log_row("guest_ordering", "POS Outlet", outlet, doc.property,
	        f"{doc.outlet_name}: ordering by QR code {'on' if code else 'off'}")
	return guest_ordering_sheet(outlet)


@frappe.whitelist()
@require_perm("POS Outlet", "read")
def guest_ordering_sheet(outlet: str):
	"""What the printable QR sheet needs: the outlet's link and one per
	table, each with its QR code (an SVG data URI, drawn here, so no outside
	QR service sees the links)."""
	from kamra.zatca import qr_svg_data_uri
	doc = frappe.get_doc("POS Outlet", outlet)
	if not doc.guest_order_code:
		return {"enabled": False, "tables": []}
	url = _url(doc.guest_order_code)
	return {
		"enabled": True, "outlet_name": doc.outlet_name,
		"room_needs_stay_link": doc.qr_room_needs_stay_link,
		"url": url, "qr": qr_svg_data_uri(url),
		"tables": [{"table": t, "url": _url(doc.guest_order_code, t),
		            "qr": qr_svg_data_uri(_url(doc.guest_order_code, t))}
		           for t in _tables(doc.tables)],
	}


@frappe.whitelist(methods=["POST"])
@require_perm("POS Order", "take_orders")
def accept_guest_order(order: str):
	"""Staff accept a guest's QR order: it becomes theirs and goes to the
	kitchen exactly as a KOT sent from the till does (kamra.pos._fire)."""
	from kamra.pos import _dishes, _fire, _log, _money
	doc = frappe.get_doc("POS Order", order)
	if doc.source != "QR" or doc.status != "Placed" or doc.kot_fired:
		frappe.throw(_("This guest order was already accepted or closed."))
	doc.status = "Confirmed"
	doc.captain = frappe.session.user
	out = _fire(doc)
	_log(doc, "pos_guest_order_accepted", f"{_dishes(doc.items)}; total {_money(doc, doc.order_total)}")
	return out


# ── guest (no login) ─────────────────────────────────────────────────────────

@frappe.whitelist(allow_guest=True)
@rate_limit(limit=120, seconds=3600)
def guest_menu(code: str):
	"""The outlet's menu for the QR page: what is available now, with prices,
	and the outlet's tables to pick from."""
	from kamra.pos import menu_of
	from kamra.public_api import _public_locale
	outlet = _outlet_by_code(code)
	menu = menu_of(outlet.name)
	for cat in menu["categories"]:
		for it in cat["items"]:
			it.pop("stock_left", None)
			it.pop("prep_station", None)
	return {
		"outlet_name": outlet.outlet_name,
		"property_name": frappe.db.get_value("Property", outlet.property, "property_name"),
		"tables": _tables(outlet.tables),
		"room_needs_stay_link": outlet.qr_room_needs_stay_link,
		"categories": menu["categories"],
		"modifier_groups": menu["modifier_groups"],
		"ui_locale": _public_locale(outlet.property),
	}


@frappe.whitelist(allow_guest=True)
def guest_order_outlets(token: str):
	"""The outlets an in-house guest can order from, for their stay page."""
	from kamra.public_api import _res_by_token
	res = _res_by_token(token)
	if res.status != "Checked In":
		return []
	return [{"outlet_name": o.outlet_name, "url": f"{_url(o.guest_order_code)}?t={token}"}
	        for o in frappe.get_all(
	            "POS Outlet",
	            filters={"property": res.property, "disabled": 0,
	                     "guest_order_code": ("is", "set")},
	            fields=["outlet_name", "guest_order_code"], order_by="outlet_name")]


def _stay_for(property: str, room_number: str | None, last_name: str | None,
              token: str | None) -> tuple[str, str]:
	"""(room, reservation) of the checked-in stay the guest proved: their
	stay link, or room number + last name. One vague error for every miss,
	so the page can't be used to learn who is staying where."""
	nope = _("We could not find a checked-in stay for that room and last name. "
	         "Check them, or ask the staff.")
	if token:
		from kamra.public_api import _res_by_token
		res = _res_by_token(token)
		if res.status != "Checked In" or res.property != property or not res.room:
			frappe.throw(nope)
		return res.room, res.name
	room_number, last = (room_number or "").strip(), (last_name or "").strip().casefold()
	if not room_number or not last:
		frappe.throw(_("Give your room number and last name."))
	room = frappe.db.get_value("Room", {"property": property, "room_number": room_number})
	match = None
	for r in frappe.get_all("Reservation", filters={
			"property": property, "room": room or "-", "status": "Checked In"},
			fields=["name", "guest", "guest_name"]):
		names = {(r.guest_name or "").split(" ")[-1].casefold(),
		         (frappe.db.get_value("Guest", r.guest, "last_name") or "").casefold()}
		if last in names:
			match = r.name
			break
	if not match:
		frappe.throw(nope)
	return room, match


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=10, seconds=3600)
def place_guest_order(code: str, items, table: str | None = None,
                      room_number: str | None = None, last_name: str | None = None,
                      token: str | None = None, notes: str | None = None,
                      allergy_note: str | None = None):
	"""A guest sends an order from the QR page. It waits in the POS as an
	unsent bill until staff accept it; prices come from the menu, never from
	the page. To a table of this outlet, or to a checked-in room."""
	from kamra.pos import _build_order
	outlet = _outlet_by_code(code)
	lines = frappe.parse_json(items) if isinstance(items, str) else (items or [])
	if not isinstance(lines, list) or not lines or len(lines) > MAX_LINES:
		frappe.throw(_("Pick between 1 and {0} dishes.").format(MAX_LINES))
	on_menu = set(frappe.get_all("Menu Item", filters={
		"outlet": outlet.name, "available": 1}, pluck="name"))
	for line in lines:
		if not isinstance(line, dict) or line.get("menu_item") not in on_menu:
			frappe.throw(_("A dish you picked is not on the menu anymore. Reload the menu."))
		line["qty"] = min(max(1, cint(line.get("qty") or 1)), MAX_QTY)
	table = (table or "").strip() or None
	room = reservation = None
	if table:
		if table not in _tables(outlet.tables):
			frappe.throw(_("That table is not at {0}.").format(outlet.outlet_name))
	else:
		if not token and outlet.qr_room_needs_stay_link:
			frappe.throw(_("Room orders here are taken from your stay link only. "
			               "Open the menu from your stay page, or ask the staff."))
		room, reservation = _stay_for(outlet.property, room_number, last_name, token)
	with act_as(AGENT_EMAIL):
		doc = _build_order(
			outlet.name, lines, outlet.property, room=room, reservation=reservation,
			table_no=table, source="QR",
			notes=(notes or "").strip()[:300] or None,
			order_type="Dine In" if table else "Room Service",
			allergy_note=(allergy_note or "").strip()[:140] or None)
		# room number + last name prove nothing a stranger can't learn
		doc.room_unverified = 1 if room and not token else 0
		doc.insert(ignore_permissions=True)
	from kamra.savings import log_action
	log_action("guest_qr_order", "POS Order", doc.name, outlet.property,
	           rationale=f"Guest QR order at {outlet.outlet_name} for "
	                     f"{f'table {table}' if table else f'room {number_of(doc.room)}'}"
	                     f"{' (room charge not verified)' if doc.room_unverified else ''}, waiting for staff",
	           agent_name="Guest Self-Service", channel="API")
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the guest's order before answering a public caller
	return {"ok": True, "order": doc.name, "order_total": doc.order_total}
