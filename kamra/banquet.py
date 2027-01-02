"""Banquets - the function business, from first phone call to final bill.

The shape of the work, and the shape of this module:

  prospect   someone calls about a wedding. `create_enquiry` opens a
             function sheet with a follow-up date, and it sits in the
             pipeline until it converts or dies with a reason.
  build      `add_menu` / `add_service` pull from the property's own
             catalogue - menu packages priced per plate, and a service
             list (LED wall, DJ, podium, stage, decor, laptop, alcohol)
             priced per event / hour / day / pax / unit. Every line
             carries a chargeable flag: complimentary items still print
             on the event order and the pack list, they just don't reach
             the quote.
  negotiate  `negotiate` moves rates and the headline discount, and
             snapshots what the quote was worth before and after, so the
             fourth revision of a wedding quote isn't a mystery. What is
             still unsettled lives as open items with a price impact.
  commit     `generate_quote` stamps a version. `set_status` moves the
             function tentative -> confirmed, and a confirmed function
             owns the hall (tentative holds don't block - they're meant
             to be pushed off by real business).
  deliver    `generate_beo` prints the event order for the banquet,
             kitchen and AV teams; `banquet_document(kind="pack_list")`
             prints what physically has to be carried to the hall.
  settle     receipts against payment terms, then `post_to_folio` when
             the function rides a group's master bill.

Pricing lives in the Venue Booking controller, not here - so a line
posted by an agent, the Desk or this API is taxed and totalled the same
way. See kamra/kamra/doctype/venue_booking/venue_booking.py.
"""

from decimal import Decimal

import frappe
from frappe import _
from frappe.utils import (
	add_days,
	add_to_date,
	escape_html,
	getdate,
	now_datetime,
	nowdate,
)

from kamra.activity import log_row, noted, quiet, room_number
from kamra.activity import record as record_change
from kamra.authz import require_perm
from kamra.kamra.doctype.venue_booking.venue_booking import SERVICE_CHARGE_TYPES
from kamra.localization import money_text
from kamra.settings import get_setting

# who sells and runs functions
BANQUET_ROLES = ("Front Desk", "Revenue Manager", "Kamra Agent")
# who may change what things cost
CATALOGUE_ROLES = ("Front Desk", "Revenue Manager", "Finance")
# who may see a function without being able to touch it. Housekeeping is
# in here because the floor needs the setup, the pack list and the indent.
READ_ROLES = (*BANQUET_ROLES, "Finance", "Housekeeping")

# ...but commercial reporting is a narrower room. What the pipeline is
# worth, what converted, what every client spends and the cash book are
# not the floor's business.
REPORT_ROLES = (*BANQUET_ROLES, "Finance")

OPEN = ("Enquiry", "Tentative", "Confirmed")
# what a function in each stage is likely worth, for the weighted forecast
PIPELINE_ODDS = {"Enquiry": 0.2, "Tentative": 0.5, "Confirmed": 1.0, "Completed": 1.0}
DEAD = ("Cancelled", "Lost")

# enquiry -> tentative -> confirmed -> completed, and out at any point.
# Reopening a dead function is deliberate, not a slip, so it's allowed
# back to Enquiry only. Completed is reached only through close_out (the
# covers, the damage and the deposit settle in the same motion) and left
# only through reopen_function (a reason, a narrower set of roles, a log).
TRANSITIONS = {
	"Enquiry": ("Tentative", "Confirmed", "Cancelled", "Lost"),
	"Tentative": ("Confirmed", "Enquiry", "Cancelled", "Lost"),
	"Confirmed": ("Tentative", "Cancelled"),
	"Completed": (),
	"Cancelled": ("Enquiry",),
	"Lost": ("Enquiry",),
}

# what a catalogue category becomes on the function sheet
_CATEGORY_TYPE = {
	"Audio Visual": "Audio Visual",
	"Decor": "Decor",
	"Entertainment": "Entertainment",
	"Furniture & Setup": "Furniture & Setup",
	"Staffing": "Staffing",
	"Beverage": "Food & Beverage",
	"Alcohol": "Alcohol",
	"Accommodation": "Accommodation",
	"Stationery": "Stationery",
	"Other": "Other",
}
_UOM_FROM_CATALOGUE = {
	"Per Event": "Lot", "Per Hour": "Hour", "Per Day": "Day",
	"Per Pax": "Pax", "Per Unit": "Unit",
}


def _fn(function: str):
	return frappe.get_doc("Venue Booking", function)


def _rows(value):
	"""A list of dicts, whether it arrived as JSON over the wire or as a
	real list from an in-process caller."""
	if isinstance(value, str):
		value = frappe.parse_json(value)
	return value or []


def _map(value) -> dict:
	"""Same, for the {row_name: value} shapes."""
	if isinstance(value, str):
		value = frappe.parse_json(value)
	return value or {}


# ══ the catalogue ════════════════════════════════════════════════════════

@frappe.whitelist()
@require_perm("Venue Booking", "view_functions")
def banquet_catalogue(property: str):
	"""What the property sells: the menu packages (with their courses) and
	the service list. This is the picker behind every line item."""
	menus = frappe.get_all(
		"Banquet Menu",
		filters={"property": property, "disabled": 0},
		fields=["name", "menu_name", "menu_code", "meal_period", "food_type",
		        "service_style", "cuisine", "rate_per_pax", "min_pax",
		        "gst_rate", "tax_split", "rates_include_tax", "inclusions", "exclusions"],
		order_by="meal_period, rate_per_pax")
	for m in menus:
		m["courses"] = frappe.get_all(
			"Banquet Menu Course", filters={"parent": m.name},
			fields=["name", "course", "dishes", "choice_of", "is_live_counter"],
			order_by="idx")
	services = frappe.get_all(
		"Banquet Service Item",
		filters={"property": property, "disabled": 0},
		fields=["name", "item_name", "category", "uom", "rate", "gst_rate", "tax_split",
		        "rates_include_tax", "chargeable", "is_alcohol",
		        "on_pack_list", "description", "stock_qty"],
		order_by="category, item_name")
	venues = frappe.get_all(
		"Venue", filters={"property": property, "disabled": 0},
		fields=["name", "venue_name", "venue_code", "venue_type", "capacity",
		        "min_capacity", "area_sqft", "base_price", "hourly_rate",
		        "min_hours", "gst_rate", "rates_include_tax", "setup_styles",
		        "amenities"],
		order_by="venue_name")
	packages = []
	for name in frappe.get_all("Banquet Package", filters={"property": property},
	                           pluck="name", order_by="package_name"):
		p = frappe.get_doc("Banquet Package", name)
		lines = [{"item_name": r.item_name, "item_type": r.item_type,
		          "uom": r.uom, "qty": r.qty, "rate": r.rate,
		          "chargeable": r.chargeable,
		          "rates_include_tax": r.rates_include_tax} for r in p.items]
		billed = [r for r in p.items if r.chargeable]
		packages.append({
			"name": p.name, "package_name": p.package_name,
			"description": p.description, "lines": lines,
			# the headline a salesperson quotes: per guest, plus the flat part
			"per_pax": sum(float(r.rate or 0) for r in billed if r.uom == "Pax"),
			"flat": sum(float(r.rate or 0) * float(r.qty or 1) for r in billed
			            if r.uom not in ("Pax", "Hour")),
			"rates_include_tax": bool(billed) and all(r.rates_include_tax for r in billed),
		})
	templates = []
	for t in frappe.get_all("Banquet Event Template", filters={"property": property},
	                        fields=["name", "template_name", "event_type", "venue", "setup"],
	                        order_by="template_name"):
		setup = frappe.parse_json(t.setup or "{}") or {}
		templates.append({
			"name": t.name, "template_name": t.template_name,
			"event_type": t.event_type, "venue": t.venue,
			"setup": {k: setup.get(k) for k in TEMPLATE_FIELDS if k in setup},
			"tasks": len(setup.get("tasks") or []),
			"lines": frappe.db.count("Banquet Function Item", {
				"parent": t.name, "parenttype": "Banquet Event Template"}),
		})
	return {"menus": menus, "services": services, "venues": venues,
	        "packages": packages, "templates": templates}


@frappe.whitelist(methods=["POST"])
@require_perm("Banquet Menu", "edit_catalogue", scope={"name": "Banquet Menu"})
def save_banquet_menu(property: str, menu_name: str, rate_per_pax: float,
                      courses=None, name: str | None = None, **kw):
	"""Add or edit one menu package. Courses replace wholesale - the grid
	the user is looking at is the truth."""
	if not (menu_name or "").strip():
		frappe.throw(_("The menu needs a name."))
	if float(rate_per_pax) < 0:
		frappe.throw(_("A plate price can't be negative."))
	doc = (frappe.get_doc("Banquet Menu", name) if name
	       else frappe.new_doc("Banquet Menu"))
	doc.update({
		"property": property,
		"menu_name": menu_name.strip()[:140],
		"rate_per_pax": float(rate_per_pax),
	})
	for field in ("menu_code", "meal_period", "food_type", "service_style",
	              "cuisine", "min_pax", "gst_rate", "tax_split", "rates_include_tax",
	              "inclusions", "exclusions", "disabled"):
		if field in kw and kw[field] is not None:
			doc.set(field, kw[field])
	if courses is not None:
		doc.set("courses", [])
		for c in _rows(courses):
			if not (c.get("course") or "").strip():
				continue
			doc.append("courses", {
				"course": c["course"].strip()[:140],
				"dishes": (c.get("dishes") or "").strip(),
				"choice_of": int(c.get("choice_of") or 0),
				"is_live_counter": 1 if c.get("is_live_counter") else 0,
			})
	doc.save(ignore_permissions=True)
	return {"ok": True, "name": doc.name}


@frappe.whitelist(methods=["POST"])
@require_perm("Banquet Menu", "delete_catalogue", scope={"name": "Banquet Menu"})
def delete_banquet_menu(name: str):
	frappe.delete_doc("Banquet Menu", name, ignore_permissions=True)
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
@require_perm("Banquet Menu", "edit_catalogue", scope={"name": "Banquet Service Item"})
def save_service_item(property: str, item_name: str, category: str,
                      rate: float = 0, uom: str = "Per Event",
                      name: str | None = None, **kw):
	"""Add or edit one service - a projector, an LED wall, a DJ, a podium,
	a stage, a decor package, bar service. `chargeable = 0` marks the ones
	the hotel throws in as standard; they still appear on the event order
	and the pack list."""
	if not (item_name or "").strip():
		frappe.throw(_("The service needs a name."))
	if category not in _CATEGORY_TYPE:
		frappe.throw(_("Unknown category: {0}").format(category))
	doc = (frappe.get_doc("Banquet Service Item", name) if name
	       else frappe.new_doc("Banquet Service Item"))
	doc.update({
		"property": property, "item_name": item_name.strip()[:140],
		"category": category, "rate": float(rate or 0), "uom": uom,
	})
	for field in ("gst_rate", "tax_split", "rates_include_tax", "chargeable", "is_alcohol",
	              "on_pack_list", "description", "disabled", "stock_qty"):
		if field in kw and kw[field] is not None:
			doc.set(field, kw[field])
	doc.save(ignore_permissions=True)
	return {"ok": True, "name": doc.name}


@frappe.whitelist(methods=["POST"])
@require_perm("Banquet Menu", "delete_catalogue", scope={"name": "Banquet Service Item"})
def delete_service_item(name: str):
	frappe.delete_doc("Banquet Service Item", name, ignore_permissions=True)
	return {"ok": True}


# ══ prospecting ══════════════════════════════════════════════════════════

@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def create_enquiry(property: str, venue: str, event_date: str,
                   customer_name: str, event_type: str | None = None,
                   attendees: int = 0, customer_phone: str | None = None,
                   customer_email: str | None = None,
                   company: str | None = None, end_date: str | None = None,
                   start_time: str | None = None, end_time: str | None = None,
                   source: str = "Phone", requirements: str | None = None,
                   follow_up_days: int | None = None, with_venue_line: int = 1,
                   sales_owner: str | None = None, session: str | None = None,
                   template: str | None = None):
	"""Open a function sheet from an enquiry. The hall's rack rental goes on
	as the first line (that's the number the conversation starts from), and
	a follow-up lands in the diary so the enquiry doesn't go quiet.

	session is how the hall is sold (Morning / Afternoon / Evening / Full
	Day): a named session sets the clock itself, so times sent alongside it
	are ignored. Custom Hours, or no session with times, keeps the times.

	template starts the function from a saved event template: its lines,
	setup, notes and checklist tasks, with anything sent here winning."""
	from kamra.kamra.doctype.venue_booking.venue_booking import (
		SESSION_HOURS, SESSIONS)

	if not (customer_name or "").strip():
		frappe.throw(_("Whose function is this? A customer name is required."))
	tpl = frappe.get_doc("Banquet Event Template", template) if template else None
	if tpl:
		if tpl.property != property:
			frappe.throw(_("That template belongs to another property."))
		setup = _template_setup(tpl)
		event_type = event_type or tpl.event_type
		session = session or setup.get("session")
		if session == "Custom Hours" and not (start_time and end_time):
			start_time, end_time = setup.get("start_time"), setup.get("end_time")
	event_type = event_type or "Wedding"
	session = (session or "").strip() or None
	if session and session not in SESSIONS:
		frappe.throw(_("Unknown session {0}. Pick one of: {1}.").format(
			session, ", ".join(SESSIONS)))
	if session in SESSION_HOURS:
		# the session decides the hours - and the hourly-rental test below
		start_time, end_time = (t[:5] for t in SESSION_HOURS[session])
	doc = frappe.get_doc({
		"doctype": "Venue Booking",
		"property": property, "venue": venue,
		"event_type": event_type or "Other",
		"status": "Enquiry",
		"enquiry_date": nowdate(),
		"follow_up_date": add_days(nowdate(), int(
			follow_up_days if follow_up_days not in (None, "")
			else get_setting(property, "banquet_follow_up_days"))),
		"source": source or "Phone",
		"sales_owner": sales_owner or frappe.session.user,
		"event_date": event_date, "end_date": end_date or None,
		"session": session,
		"start_time": start_time or None, "end_time": end_time or None,
		"customer_name": customer_name.strip()[:140],
		"customer_phone": customer_phone, "customer_email": customer_email,
		"company": company, "attendees": int(attendees or 0),
		"requirements": requirements,
	})
	if int(with_venue_line or 0):
		v = frappe.db.get_value(
			"Venue", venue, ["venue_name", "base_price", "hourly_rate",
			                 "gst_rate", "rates_include_tax"], as_dict=True)
		if v and (v.base_price or v.hourly_rate):
			hourly = bool(start_time and end_time and v.hourly_rate
			              and not v.base_price)
			doc.append("items", {
				"item_type": "Venue Rental",
				"item_name": _("{0} rental").format(v.venue_name or venue),
				"uom": "Hour" if hourly else "Lot",
				"qty": 0,  # the controller fills hours / 1
				"list_rate": float(v.hourly_rate if hourly else v.base_price),
				"rate": float(v.hourly_rate if hourly else v.base_price),
				"chargeable": 1,
				"gst_rate": float(v.gst_rate or 18),
				"rates_include_tax": 1 if v.get("rates_include_tax") else 0,
			})
	tasks = _apply_template(doc, tpl) if tpl else []
	doc.insert(ignore_permissions=True)
	_template_tasks(doc, tasks)
	from kamra.savings import log_action
	log_action("banquet_enquiry", "Venue Booking", doc.name, property,
	           minutes_saved=6,
	           rationale=f"{event_type} enquiry for {customer_name} "
	                     f"({attendees or '?'} pax) on {event_date}")
	return {"ok": True, "function": doc.name, "status": doc.status,
	        "grand_total": doc.grand_total}


@frappe.whitelist()
@require_perm("Venue Booking", "view_functions")
def function_sheet(function: str):
	"""One function, everything about it - the sheet the banquet screen
	renders and Kamra Agent reads."""
	doc = _fn(function)
	venue = frappe.db.get_value(
		"Venue", doc.venue, ["venue_name", "venue_type", "capacity",
		                     "base_price", "hourly_rate", "setup_styles",
		                     "amenities"], as_dict=True) or {}
	out = doc.as_dict()
	out["venue_detail"] = venue
	out["billable_pax"] = doc.billable_pax
	out["received_total"] = float(doc.advance_received or 0)
	out["scheduled_total"] = sum(
		float(t.amount or 0) for t in doc.payment_terms
		if t.status in ("Pending", "Overdue"))
	out["open_item_impact"] = sum(
		float(o.price_impact or 0) for o in doc.open_items
		if o.status == "Open")
	out["group_detail"] = None
	if doc.group_booking:
		out["group_detail"] = frappe.db.get_value(
			"Group Booking", doc.group_booking,
			["name", "group_name", "check_in_date", "check_out_date",
			 "status"], as_dict=True)
	out["next_actions"] = _function_alerts(doc)
	return out


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def update_function(function: str, fields):
	"""Edit the sheet's own fields (not its tables - those have their own
	calls, because each one means something different)."""
	editable = {
		"venue", "event_type", "event_name", "event_date", "end_date",
		"start_time", "end_time", "setup_style", "setup_notes", "setup_from",
		"teardown_by", "customer_name", "customer_phone", "customer_email",
		"company", "travel_agent", "billing_name", "gstin", "billing_address",
		"place_of_supply", "attendees", "pax_guaranteed", "pax_actual",
		"rate_basis", "source", "sales_owner", "follow_up_date",
		"tentative_until", "quote_valid_till", "contract_signed_on",
		"requirements", "beo_notes", "internal_notes", "payment_terms_note",
		"discount_amount", "group_booking", "session",
		"service_charge_percent", "refundable_deposit",
		"hall_deal", "minimum_fnb_spend",
		# tasting asked for, and the engineering & HR brief (#67)
		"tasting_status", "tasting_pax", "tasting_chef", "tasting_notes",
		"wifi_ssid", "wifi_password", "speed_test_mbps", "av_notes",
		"staff_male", "staff_female", "bar_setup",
	}
	fields = _map(fields)
	unknown = set(fields) - editable
	if unknown:
		frappe.throw(_("Not editable here: {0}").format(", ".join(sorted(unknown))))
	doc = _fn(function)
	_guard_closed(doc)
	if "group_booking" in fields and (fields["group_booking"] or None) != doc.group_booking:
		# the bill-routing link has its own checks (same property, not yet
		# billed, the group's back-link) - one path, whichever caller
		group = fields.pop("group_booking") or None
		_set_group_link(doc, group)
	for k, v in fields.items():
		doc.set(k, v)
	doc.save(ignore_permissions=True)
	record_change(doc)
	return {"ok": True, "grand_total": doc.grand_total,
	        "balance_due": doc.balance_due}


def _guard_closed(doc):
	if doc.status == "Completed":
		frappe.throw(_("This function is closed. Reopen it before editing."))


# ══ the group it rides with ══════════════════════════════════════════════

def _set_group_link(doc, group: str | None):
	"""Tie (or untie) a function to a group booking. Sets the field and the
	group's own `event` back-link; the caller saves the function."""
	was = doc.group_booking
	if group:
		g = frappe.db.get_value(
			"Group Booking", group, ["name", "property", "status", "event"],
			as_dict=True)
		if not g:
			frappe.throw(_("Group booking {0} not found.").format(group))
		if g.property != doc.property:
			frappe.throw(_("Group {0} belongs to another property - a "
			              "function can only ride a group at its own hotel.")
			             .format(group))
		if g.status == "Cancelled":
			frappe.throw(_("Group {0} is cancelled.").format(group))
		if g.event and g.event != doc.name:
			frappe.throw(_("Group {0} is already tied to function {1}. "
			              "Untie it there first.").format(group, g.event))
	if doc.posted_to_folio and group != was:
		frappe.throw(_("This function is already billed to {0} - its group "
		              "can't change now.").format(doc.folio))
	if was and was != group and frappe.db.get_value(
			"Group Booking", was, "event") == doc.name:
		frappe.db.set_value("Group Booking", was, "event", None)
	if group:
		frappe.db.set_value("Group Booking", group, "event", doc.name)
	doc.group_booking = group


@frappe.whitelist()
@require_perm("Venue Booking", "view_functions")
def linkable_groups(function: str):
	"""Group bookings this function could ride: same property, not
	cancelled, staying within a month either side of the event."""
	doc = _fn(function)
	day = getdate(doc.event_date)
	rows = frappe.get_all(
		"Group Booking",
		filters={"property": doc.property, "status": ("!=", "Cancelled"),
		         "check_out_date": (">=", add_days(day, -30)),
		         "check_in_date": ("<=", add_days(day, 30))},
		fields=["name", "group_name", "company", "check_in_date",
		        "check_out_date", "status", "event"],
		order_by="check_in_date asc", limit=100)
	if doc.group_booking and not any(r.name == doc.group_booking for r in rows):
		cur = frappe.db.get_value(
			"Group Booking", doc.group_booking,
			["name", "group_name", "company", "check_in_date",
			 "check_out_date", "status", "event"], as_dict=True)
		if cur:
			rows.insert(0, cur)
	return [{**r, "check_in_date": str(r.check_in_date),
	         "check_out_date": str(r.check_out_date),
	         "taken": bool(r.event and r.event != doc.name)} for r in rows]


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def link_group(function: str, group_booking: str | None = None):
	"""Tie a function to a group booking so its bill can ride the group's
	master folio (post_to_folio), or untie it (group_booking empty)."""
	doc = _fn(function)
	_guard_closed(doc)
	was = doc.group_booking
	group = (group_booking or "").strip() or None
	if group == was:
		return {"ok": True, "group_booking": was, "unchanged": True}
	_set_group_link(doc, group)
	doc.save(ignore_permissions=True)
	from kamra.savings import log_action
	log_action("banquet_group_link", "Venue Booking", doc.name, doc.property,
	           rationale=(f"{doc.customer_name}: tied to group {group}"
	                      if group else
	                      f"{doc.customer_name}: untied from group {was}"),
	           before_snapshot={"group_booking": was},
	           after_snapshot={"group_booking": group})
	return {"ok": True, "group_booking": group}


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def set_status(function: str, status: str, reason: str | None = None,
               tentative_until: str | None = None):
	"""Move the function along its pipeline. Confirming takes the hall -
	the controller refuses a clash with another confirmed function."""
	doc = _fn(function)
	if status == doc.status:
		return {"ok": True, "status": status, "unchanged": True}
	if status == "Completed" and doc.status == "Confirmed":
		frappe.throw(_("Close the function out instead - close-out counts the "
		              "covers, settles the deposit and then marks it "
		              "Completed."))
	if doc.status == "Completed":
		frappe.throw(_("This function is closed. Reopen it (with a reason) "
		              "before moving it."))
	allowed = TRANSITIONS.get(doc.status, ())
	if status not in allowed:
		frappe.throw(_("A {0} function can't go straight to {1}. From here: "
		              "{2}.").format(doc.status, status,
		                             ", ".join(allowed) or _("nowhere")))
	was = doc.status
	if status in DEAD:
		if not (reason or "").strip():
			frappe.throw(_("Say why - a cancelled or lost function needs a "
			              "reason so the pipeline stays honest."))
		doc.lost_reason = reason.strip()[:500]
	if status == "Tentative":
		doc.tentative_until = tentative_until or doc.tentative_until \
			or add_days(nowdate(), 7)
	if status == "Enquiry":
		doc.lost_reason = None
	doc.status = status
	doc.save(ignore_permissions=True)
	from kamra.savings import log_action
	log_action("banquet_status", "Venue Booking", doc.name, doc.property,
	           rationale=f"{doc.customer_name}: {was} → {status}"
	                     + (f" ({reason})" if reason else ""),
	           before_snapshot={"status": was},
	           after_snapshot={"status": status})
	confirm_fanout = None
	if status == "Confirmed" and was != "Confirmed":
		from kamra.banquet_ops import on_function_confirmed
		confirm_fanout = on_function_confirmed(doc)
	return {"ok": True, "status": doc.status, "from": was,
	        "grand_total": doc.grand_total,
	        "confirm_fanout": confirm_fanout}


# ══ building the function ════════════════════════════════════════════════

@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def add_menu(function: str, menu: str, qty=None, rate=None, chargeable: int = 1,
             notes: str | None = None):
	"""Put a menu package on the function. Left alone the quantity follows
	the pax rule (guaranteed, or actual if more turned up) and the price is
	the package's own plate price - pass `rate` when it's been negotiated."""
	doc = _fn(function)
	_guard_closed(doc)
	m = frappe.get_doc("Banquet Menu", menu)
	if m.property != doc.property:
		frappe.throw(_("That menu belongs to another property."))
	doc.append("items", {
		"item_type": "Menu",
		"item_name": f"{m.menu_name} ({m.meal_period})",
		"banquet_menu": m.name,
		"description": m.inclusions,
		"qty": float(qty) if qty else 0,
		"uom": "Pax",
		"list_rate": float(m.rate_per_pax or 0),
		"rate": float(rate) if rate is not None else float(m.rate_per_pax or 0),
		"cost_rate": _default_menu_cost(m),
		"chargeable": 1 if int(chargeable or 0) else 0,
		"gst_rate": float(m.gst_rate or 0),
		"tax_split": m.get("tax_split") or None,
		"rates_include_tax": 1 if m.get("rates_include_tax") else 0,
		"notes": notes,
	})
	doc.save(ignore_permissions=True)
	record_change(doc)
	return _line_result(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def add_service(function: str, service_item: str, qty=None, rate=None,
                chargeable=None, notes: str | None = None):
	"""Put a service on the function - projector, LED wall, DJ, podium,
	stage, decor, laptop, bar. The catalogue decides whether it's chargeable
	by default; pass `chargeable` to override for this function."""
	doc = _fn(function)
	_guard_closed(doc)
	s = frappe.get_doc("Banquet Service Item", service_item)
	if s.property != doc.property:
		frappe.throw(_("That service belongs to another property."))
	doc.append("items", {
		"item_type": _CATEGORY_TYPE.get(s.category, "Other"),
		"item_name": s.item_name,
		"service_item": s.name,
		"description": s.description,
		"qty": float(qty) if qty else 0,
		"uom": _UOM_FROM_CATALOGUE.get(s.uom, "Lot"),
		"list_rate": float(s.rate or 0),
		"rate": float(rate) if rate is not None else float(s.rate or 0),
		# the buy price rides along, or the margin on every hired LED wall
		# silently reads as 100%
		"cost_rate": float(s.cost_rate or 0),
		"chargeable": (1 if int(chargeable) else 0) if chargeable is not None
		              else (1 if s.chargeable else 0),
		"is_alcohol": 1 if s.is_alcohol else 0,
		"on_pack_list": 1 if s.on_pack_list else 0,
		"gst_rate": float(s.gst_rate or 0),
		"tax_split": s.get("tax_split") or None,
		"rates_include_tax": 1 if s.get("rates_include_tax") else 0,
		"notes": notes,
	})
	doc.save(ignore_permissions=True)
	record_change(doc)
	return _line_result(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def save_items(function: str, items):
	"""Replace the line grid wholesale - what the user is looking at is the
	truth. Rows keep their catalogue links so the event order can still
	print a menu's courses."""
	doc = _fn(function)
	_guard_closed(doc)
	doc.set("items", [])
	for r in _rows(items):
		if not (r.get("item_name") or "").strip():
			continue
		doc.append("items", _line_values(r))
	doc.save(ignore_permissions=True)
	record_change(doc)
	return _line_result(doc)


def _line_values(r) -> dict:
	"""One line as the sheet stores it, from whatever the caller sent. The
	controller prices it - so a line typed, pasted from a package or copied
	from a template is worth exactly the same."""
	return {
		"item_type": r.get("item_type") or "Other",
		"item_name": r["item_name"].strip()[:140],
		"banquet_menu": r.get("banquet_menu") or None,
		"service_item": r.get("service_item") or None,
		"description": r.get("description"),
		"qty": float(r.get("qty") or 0),
		"uom": r.get("uom") or "Lot",
		"list_rate": float(r.get("list_rate") or 0),
		"rate": float(r.get("rate") or 0),
		"cost_rate": float(r.get("cost_rate") or 0),
		"actual_qty": float(r.get("actual_qty") or 0),
		"is_supplementary": 1 if r.get("is_supplementary") else 0,
		"chargeable": 1 if r.get("chargeable", 1) else 0,
		"is_alcohol": 1 if r.get("is_alcohol") else 0,
		"on_pack_list": 1 if r.get("on_pack_list") else 0,
		"rates_include_tax": 1 if r.get("rates_include_tax") else 0,
		"tax_exempt": 1 if r.get("tax_exempt") else 0,
		"gst_rate": float(r.get("gst_rate") or 0),
		"notes": r.get("notes"),
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def remove_item(function: str, row: str):
	doc = _fn(function)
	_guard_closed(doc)
	doc.set("items", [r for r in doc.items if r.name != row])
	doc.save(ignore_permissions=True)
	record_change(doc)
	return _line_result(doc)


def _line_result(doc):
	return {
		"ok": True, "lines": len(doc.items),
		"subtotal": doc.subtotal, "tax_amount": doc.tax_amount,
		"grand_total": doc.grand_total, "balance_due": doc.balance_due,
		"non_chargeable_value": doc.non_chargeable_value,
	}


# ══ packages and templates (#67) ═════════════════════════════════════════
#
# Both are lines copied off a function sheet and pasted back onto another
# through _line_values, so the controller prices them exactly like lines
# typed by hand - per pax or flat, tax-inclusive or not, each at its own
# rate. Neither carries the hall: that comes from the venue the function
# is booked in.

# what a template keeps of a function besides its lines
TEMPLATE_FIELDS = (
	"session", "start_time", "end_time", "attendees", "setup_style",
	"setup_notes", "rate_basis", "hall_deal", "minimum_fnb_spend",
	"service_charge_percent", "requirements", "beo_notes",
	"payment_terms_note", "av_notes", "staff_male", "staff_female",
	"bar_setup",
)


def _reusable_lines(doc) -> list[dict]:
	"""The function's lines as something another function can take: no hall
	rental, no on-the-night extras, nothing this customer alone is owed.
	Quantities that follow the function (pax, hours) are left to follow
	the next one."""
	out = []
	for r in doc.items:
		if r.item_type == "Venue Rental" or r.is_supplementary:
			continue
		line = _line_values(r.as_dict())
		line.update({"actual_qty": 0, "tax_exempt": 0,
		             "notes": None if r.notes == "hall-waived" else r.notes})
		if line["uom"] in ("Pax", "Hour"):
			# ponytail: a deliberate partial count (50 kids' plates of 300)
			# resets to the full pax too; sales edits the line after applying
			line["qty"] = 0
		out.append(line)
	return out


def _copy_lines(target, lines) -> None:
	for r in lines:
		target.append("items", _line_values(r.as_dict() if hasattr(r, "as_dict") else r))


@frappe.whitelist(methods=["POST"])
@require_perm("Banquet Menu", "edit_catalogue")
def save_package(function: str, package_name: str, description: str | None = None):
	"""Save this function's lines as a catering package in the catalogue.
	Saving again under the same name replaces the package's lines."""
	package_name = (package_name or "").strip()[:140]
	if not package_name:
		frappe.throw(_("The package needs a name."))
	doc = _fn(function)
	lines = _reusable_lines(doc)
	if not lines:
		frappe.throw(_("Add a menu or a service first - the hall rental "
		              "alone isn't a package."))
	name = frappe.db.get_value("Banquet Package", {
		"property": doc.property, "package_name": package_name})
	pkg = (frappe.get_doc("Banquet Package", name) if name
	       else frappe.new_doc("Banquet Package"))
	pkg.update({"property": doc.property, "package_name": package_name})
	if description is not None:
		pkg.description = description
	pkg.set("items", [])
	_copy_lines(pkg, lines)
	pkg.save(ignore_permissions=True)
	return {"ok": True, "name": pkg.name, "replaced": bool(name)}


@frappe.whitelist(methods=["POST"])
@require_perm("Banquet Menu", "delete_catalogue", scope={"name": "Banquet Package"})
def delete_package(name: str):
	frappe.delete_doc("Banquet Package", name, ignore_permissions=True)
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions", scope={"package": "Banquet Package"})
def apply_package(function: str, package: str):
	"""Put a whole package on the function in one step. Its lines land as
	ordinary lines - edit, drop or re-rate them like any other."""
	doc = _fn(function)
	_guard_closed(doc)
	pkg = frappe.get_doc("Banquet Package", package)
	if pkg.property != doc.property:
		frappe.throw(_("That package belongs to another property."))
	_copy_lines(doc, pkg.items)
	doc.save(ignore_permissions=True)
	from kamra.savings import log_action
	log_action("banquet_package", "Venue Booking", doc.name, doc.property,
	           minutes_saved=4,
	           rationale=f"{doc.customer_name}: package {pkg.package_name} "
	                     f"({len(pkg.items)} lines)")
	return _line_result(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def save_event_template(function: str, template_name: str):
	"""Save this function's setup - lines, timings, setup and notes, and its
	checklist tasks - as a template a new enquiry can start from. Saving
	again under the same name replaces it."""
	template_name = (template_name or "").strip()[:140]
	if not template_name:
		frappe.throw(_("The template needs a name."))
	doc = _fn(function)
	setup = {}
	for k in TEMPLATE_FIELDS:
		v = doc.get(k)
		if v not in (None, ""):
			setup[k] = v if isinstance(v, int | float) else str(v)
	event = getdate(doc.event_date)
	setup["tasks"] = [
		{"department": t.department, "title": t.title,
		 "due_offset_days": (event - getdate(t.due_date)).days if t.due_date else 0}
		for t in frappe.get_all(
			"Banquet Function Task", filters={"venue_booking": doc.name},
			fields=["department", "title", "due_date"], order_by="creation")]
	name = frappe.db.get_value("Banquet Event Template", {
		"property": doc.property, "template_name": template_name})
	tpl = (frappe.get_doc("Banquet Event Template", name) if name
	       else frappe.new_doc("Banquet Event Template"))
	tpl.update({"property": doc.property, "template_name": template_name,
	            "event_type": doc.event_type, "venue": doc.venue,
	            "setup": frappe.as_json(setup)})
	tpl.set("items", [])
	_copy_lines(tpl, _reusable_lines(doc))
	tpl.save(ignore_permissions=True)
	return {"ok": True, "name": tpl.name, "replaced": bool(name)}


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions", scope={"name": "Banquet Event Template"})
def delete_event_template(name: str):
	frappe.delete_doc("Banquet Event Template", name, ignore_permissions=True)
	return {"ok": True}


def _template_setup(tpl) -> dict:
	return frappe.parse_json(tpl.setup or "{}") or {}


def _apply_template(doc, tpl) -> list[dict]:
	"""Fill a new function from a template: whatever the enquiry didn't say,
	plus the template's lines. Returns the checklist tasks to create once
	the function exists."""
	setup = _template_setup(tpl)
	for k in TEMPLATE_FIELDS:
		if k in setup and doc.get(k) in (None, "", 0):
			doc.set(k, setup[k])
	_copy_lines(doc, tpl.items)
	return setup.get("tasks") or []


def _template_tasks(doc, tasks: list[dict]) -> None:
	event = getdate(doc.event_date)
	for t in tasks:
		if not (t.get("title") or "").strip():
			continue
		frappe.get_doc({
			"doctype": "Banquet Function Task", "venue_booking": doc.name,
			"property": doc.property, "department": t.get("department") or "Sales",
			"title": t["title"].strip()[:140], "status": "Open",
			"due_date": add_days(event, -int(t.get("due_offset_days") or 0)),
		}).insert(ignore_permissions=True)


# ══ the signed contract ══════════════════════════════════════════════════

_CONTRACT_EXTS = frozenset(("pdf", "jpg", "jpeg", "png", "webp", "heic", "heif"))


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def record_contract(function: str, signed: int = 1, signed_on: str | None = None,
                    signed_by: str | None = None):
	"""The signed copy came back: mark it signed (when, who signed) and,
	when a file is posted with the call, keep the scan on the function.
	No e-signature service - the desk records what it received.
	`signed=0` takes the mark off again."""
	doc = _fn(function)
	if not int(signed or 0):
		doc.update({"contract_signed_on": None, "contract_signed_by": None,
		            "contract_file": None, "contract_recorded_by": None})
		doc.save(ignore_permissions=True)
		return {"ok": True, "signed": False}
	req = getattr(frappe.local, "request", None)
	upload = (getattr(req, "files", None) or {}).get("file") if req else None
	if upload:
		from kamra.api import _check_upload_ext
		_check_upload_ext(upload.filename, _CONTRACT_EXTS)
		content = upload.stream.read()
		if len(content) > 15 * 1024 * 1024:
			frappe.throw(_("The file is too large - keep the scan under 15 MB."))
		# a contract is the customer's paper: private, attached to the function
		saved = frappe.get_doc({
			"doctype": "File", "file_name": upload.filename, "content": content,
			"attached_to_doctype": "Venue Booking", "attached_to_name": doc.name,
			"attached_to_field": "contract_file", "is_private": 1,
		}).insert(ignore_permissions=True)
		doc.contract_file = saved.file_url
	if signed_on and getdate(signed_on) > getdate(nowdate()):
		frappe.throw(_("A contract can't be signed in the future."))
	doc.contract_signed_on = signed_on or doc.contract_signed_on or nowdate()
	doc.contract_signed_by = (signed_by or "").strip()[:140] or doc.contract_signed_by
	doc.contract_recorded_by = frappe.session.user
	doc.save(ignore_permissions=True)
	from kamra.savings import log_action
	log_action("banquet_contract", "Venue Booking", doc.name, doc.property,
	           rationale=f"{doc.customer_name}: contract signed "
	                     f"{doc.contract_signed_on}"
	                     + (f" by {doc.contract_signed_by}" if doc.contract_signed_by else ""))
	return {"ok": True, "signed": True, "contract_signed_on": str(doc.contract_signed_on),
	        "file_url": doc.contract_file}


# ══ negotiation ══════════════════════════════════════════════════════════

@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def negotiate(function: str, rows=None, discount_amount=None,
              note: str | None = None, venue_rental=None):
	"""The price moves. `rows` is {line_row_name: new_rate} - or pass
	`venue_rental` to move just the hall - and `discount_amount` is the
	headline reduction on the whole quote.

	Every move is snapshotted with what the quote was worth before and
	after, so the fourth revision of a wedding quote can be explained."""
	doc = _fn(function)
	from kamra.ledger import calc_digits
	digits = calc_digits(doc.property)
	_guard_closed(doc)
	before = float(doc.grand_total or 0)
	changes = []
	for row_name, new_rate in _map(rows).items():
		line = next((r for r in doc.items if r.name == row_name), None)
		if not line:
			frappe.throw(_("No such line on this function: {0}").format(row_name))
		if float(new_rate) < 0:
			frappe.throw(_("A rate can't be negative."))
		if float(line.rate or 0) != float(new_rate):
			changes.append(f"{line.item_name} {line.rate:,.0f}→{float(new_rate):,.0f}")
			line.rate = float(new_rate)
	if venue_rental is not None:
		line = next((r for r in doc.items if r.item_type == "Venue Rental"), None)
		if not line:
			frappe.throw(_("This function has no venue rental line to move."))
		if float(line.rate or 0) != float(venue_rental):
			changes.append(
				f"Hall {line.rate:,.0f}→{float(venue_rental):,.0f}")
			line.rate = float(venue_rental)
	if discount_amount is not None:
		if float(doc.discount_amount or 0) != float(discount_amount):
			changes.append(
				f"Discount {float(doc.discount_amount or 0):,.0f}"
				f"→{float(discount_amount):,.0f}")
		doc.discount_amount = float(discount_amount)
	doc.save(ignore_permissions=True)
	after = float(doc.grand_total or 0)
	_snapshot(doc, note or (", ".join(changes) if changes
	                        else _("Reviewed, no change")))
	from kamra.savings import log_action
	log_action("banquet_negotiate", "Venue Booking", doc.name, doc.property,
	           rationale=f"{doc.customer_name}: {before:,.0f} → {after:,.0f}"
	                     + (f" ({', '.join(changes)})" if changes else "") + noted(note),
	           before_snapshot={"grand_total": before},
	           after_snapshot={"grand_total": after})
	return {"ok": True, "was": before, "now": after,
	        "moved_by": round(after - before, digits), "changes": changes,
	        "version": doc.quote_version}


def _snapshot(doc, note: str):
	"""Pin what the quote was worth at this moment. Called after the save
	that changed it, so the row records the price that resulted - which is
	what "the number we sent on the 3rd" means."""
	doc.append("revisions", {
		"version": int(doc.quote_version or 0),
		"revised_on": now_datetime(),
		"revised_by": frappe.session.user,
		"grand_total": float(doc.grand_total or 0),
		"pax": doc.billable_pax,
		"change_note": (note or "")[:500],
	})
	doc.save()


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def save_open_items(function: str, rows):
	"""What is still unsettled while the price is being agreed - the
	sangeet stage, whether the bar is on consumption, who pays for the
	extra generator. Each carries what agreeing it would do to the price."""
	doc = _fn(function)
	_guard_closed(doc)
	doc.set("open_items", [])
	for r in _rows(rows):
		if not (r.get("title") or "").strip():
			continue
		doc.append("open_items", {
			"title": r["title"].strip()[:140],
			"detail": r.get("detail"),
			"owner_side": r.get("owner_side") or "Hotel",
			"due_date": r.get("due_date") or None,
			"price_impact": float(r.get("price_impact") or 0),
			"status": r.get("status") or "Open",
		})
	doc.save(ignore_permissions=True)
	record_change(doc)
	open_rows = [o for o in doc.open_items if o.status == "Open"]
	return {"ok": True, "open": len(open_rows),
	        "impact": sum(float(o.price_impact or 0) for o in open_rows)}


# ══ terms and money ══════════════════════════════════════════════════════

@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "bill_functions")
def set_payment_terms(function: str, terms, note: str | None = None):
	"""The schedule the customer signs up to. A term stated as a percentage
	follows the quote as it moves; one stated as an amount is a number both
	sides agreed and stays put."""
	doc = _fn(function)
	doc.set("payment_terms", [])
	for t in _rows(terms):
		if not (t.get("milestone") or "").strip():
			continue
		doc.append("payment_terms", {
			"milestone": t["milestone"].strip()[:140],
			"due_date": t.get("due_date") or None,
			"percent": float(t.get("percent") or 0),
			"amount": float(t.get("amount") or 0),
			"status": t.get("status") or "Pending",
			"received_on": t.get("received_on") or None,
			"reference": t.get("reference"),
		})
	if note is not None:
		doc.payment_terms_note = note
	doc.save(ignore_permissions=True)
	record_change(doc, note)
	scheduled = sum(float(t.amount or 0) for t in doc.payment_terms)
	from kamra.ledger import calc_digits
	digits = calc_digits(doc.property)
	return {"ok": True, "terms": len(doc.payment_terms),
	        "scheduled": scheduled,
	        "unscheduled": round(float(doc.grand_total or 0) - scheduled, digits)}


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "bill_functions")
def default_payment_terms(function: str, advance_percent: float | None = None,
                          interim_percent: float | None = None,
                          interim_days_before: int | None = None):
	"""The usual three-milestone schedule, dated off this function: an
	advance to hold the hall, a second call before the date, the rest on
	completion. Editable afterwards like any other term. Unset arguments
	come from Settings -> Banquets & Groups."""
	doc = _fn(function)

	def pick(val, key):
		return get_setting(doc.property, key) if val in (None, "") else val
	adv = float(pick(advance_percent, "banquet_advance_pct") or 0)
	mid = float(pick(interim_percent, "banquet_interim_pct") or 0)
	interim_days_before = int(pick(interim_days_before, "banquet_interim_days") or 0)
	if adv + mid > 100:
		frappe.throw(_("The advance and interim add up to more than the bill."))
	terms = [
		{"milestone": _("Booking advance"), "percent": adv,
		 "due_date": nowdate()},
		{"milestone": _("Before the function"), "percent": mid,
		 "due_date": add_days(doc.event_date, -interim_days_before)},
		{"milestone": _("On completion"), "percent": round(100 - adv - mid, 2),
		 "due_date": doc.end_date or doc.event_date},
	]
	return set_payment_terms(function, [t for t in terms if t["percent"] > 0])


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "bill_functions")
def record_receipt(function: str, amount: float, mode: str = "Bank Transfer",
                   kind: str = "Advance", reference: str | None = None,
                   receipt_date: str | None = None, settle_term: str | None = None):
	"""Money in against the function. Pass `settle_term` to tick off the
	payment-term row it pays, so the schedule and the ledger agree."""
	if float(amount) <= 0:
		frappe.throw(_("A receipt has to be a positive amount - use kind "
		              "'Refund' to give money back."))
	if kind not in ("Advance", "Payment", "Security Deposit", "Refund"):
		frappe.throw(_("Unknown receipt kind: {0}").format(kind))
	doc = _fn(function)
	from kamra.localization import assert_payment_mode
	assert_payment_mode(doc.property, mode)
	from kamra.business_date import assert_transaction_date
	rd = assert_transaction_date(doc.property, receipt_date, label="Receipt date")
	doc.append("receipts", {
		"receipt_date": rd,
		"kind": kind, "mode": mode, "amount": float(amount),
		"reference": reference, "received_by": frappe.session.user,
	})
	if settle_term:
		term = next((t for t in doc.payment_terms if t.name == settle_term), None)
		if not term:
			frappe.throw(_("No such payment term on this function."))
		term.status = "Received"
		term.received_on = rd
		term.reference = reference or term.reference
	doc.save(ignore_permissions=True)
	copy_to_bill(doc)
	tell_pack_of_receipt(doc, doc.receipts[-1])
	from kamra.savings import log_action
	log_action("banquet_receipt", "Venue Booking", doc.name, doc.property,
	           rationale=f"{kind} {money_text(doc.property, float(amount))} ({mode}) for "
	                     f"{doc.customer_name} - balance "
	                     f"{money_text(doc.property, round(doc.balance_due or 0))}")
	return {"ok": True, "received": doc.advance_received,
	        "balance_due": doc.balance_due}


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def assign_green_room(function: str, room: str | None = None,
                      from_date: str | None = None, to_date: str | None = None,
                      complimentary: int = 1, rate: float = 0):
	"""Hold a changing room for the wedding party. The controller puts a
	Room Block on it so it genuinely leaves the sellable inventory; pass
	`complimentary=0` (with a rate) to bill it as an Accommodation line."""
	doc = _fn(function)
	_guard_closed(doc)
	doc.green_room = room or None
	if room:
		doc.green_room_from = from_date or doc.event_date
		doc.green_room_to = to_date or doc.end_date or doc.event_date
	else:
		doc.green_room_from = doc.green_room_to = None
	doc.green_room_complimentary = 1 if int(complimentary or 0) else 0
	# keep the billing line in step with the decision
	doc.set("items", [r for r in doc.items
	                  if not (r.item_type == "Accommodation"
	                          and r.notes == "green-room")])
	if room:
		room_no = frappe.db.get_value("Room", room, "room_number") or room
		doc.append("items", {
			"item_type": "Accommodation",
			"item_name": _("Green room ({0})").format(room_no),
			"qty": 1, "uom": "Day",
			"list_rate": float(rate or 0), "rate": float(rate or 0),
			"chargeable": 0 if int(complimentary or 0) else 1,
			"notes": "green-room",
		})
	doc.save(ignore_permissions=True)
	record_change(doc)
	return {"ok": True, "green_room": doc.green_room,
	        "block": doc.green_room_block, "grand_total": doc.grand_total}


# ══ availability and the diary ═══════════════════════════════════════════

@frappe.whitelist()
@require_perm("Venue Booking", "view_functions")
def venue_availability(property: str, event_date: str,
                       end_date: str | None = None,
                       start_time: str | None = None,
                       end_time: str | None = None, pax: int = 0,
                       exclude: str | None = None):
	"""Which halls are free for these dates and hours. A confirmed function
	takes the hall; a tentative one is shown as a soft hold you can still
	sell over. Halls too small for the pax are flagged, not hidden."""
	from kamra.kamra.doctype.venue_booking.venue_booking import overlapping

	venues = frappe.get_all(
		"Venue", filters={"property": property, "disabled": 0},
		fields=["name", "venue_name", "venue_type", "capacity", "min_capacity",
		        "base_price", "hourly_rate", "min_hours", "setup_styles"],
		order_by="capacity")
	out = []
	for v in venues:
		hard = overlapping(property, v.name, event_date, end_date, start_time,
		                   end_time, exclude=exclude, statuses=("Confirmed",))
		soft = overlapping(property, v.name, event_date, end_date, start_time,
		                   end_time, exclude=exclude, statuses=("Tentative",))
		fits = not (pax and v.capacity and int(pax) > int(v.capacity))
		too_big = bool(pax and v.min_capacity and int(pax) < int(v.min_capacity))
		out.append({
			**v,
			"available": not hard,
			"fits": fits,
			"under_minimum": too_big,
			"conflicts": [dict(c, kind="confirmed") for c in hard]
			             + [dict(c, kind="tentative") for c in soft],
		})
	return {"date": event_date, "end_date": end_date,
	        "start_time": start_time, "end_time": end_time,
	        "pax": int(pax or 0), "venues": out}


@frappe.whitelist()
@require_perm("Venue Booking", "view_functions")
def banquet_calendar(property: str, start_date: str | None = None,
                     days: int = 31, status: str | None = None):
	"""The function diary - halls down the side, days across the top, every
	function in its cell with what it's worth and what's still owed.
	Multi-day functions appear on each of their days."""
	start = getdate(start_date or nowdate())
	days = max(1, min(int(days or 31), 62))
	last = add_days(start, days - 1)
	venues = frappe.get_all(
		"Venue", filters={"property": property, "disabled": 0},
		fields=["name", "venue_name", "venue_type", "capacity", "base_price"],
		order_by="venue_name")
	filters = {"property": property, "event_date": ("<=", str(last))}
	if status:
		filters["status"] = status
	rows = frappe.get_all(
		"Venue Booking", filters=filters,
		fields=["name", "venue", "event_type", "event_name", "status",
		        "event_date", "end_date", "start_time", "end_time",
		        "customer_name", "company", "attendees", "pax_guaranteed",
		        "pax_actual", "grand_total", "advance_received", "balance_due",
		        "setup_style", "sales_owner"],
		order_by="event_date, start_time")
	by_venue: dict[str, dict[str, list]] = {}
	for b in rows:
		first, final = getdate(b.event_date), getdate(b.end_date or b.event_date)
		if final < start:
			continue
		b["start_time"] = str(b.start_time or "")[:5]
		b["end_time"] = str(b.end_time or "")[:5]
		b["event_date"] = str(b.event_date)
		b["end_date"] = str(b.end_date) if b.end_date else None
		b["pax"] = b.pax_actual or b.pax_guaranteed or b.attendees or 0
		span = (final - first).days + 1
		for i in range(span):
			d = add_days(first, i)
			if start <= d <= last:
				cell = dict(b, day_index=i + 1, day_span=span)
				by_venue.setdefault(b.venue, {}).setdefault(
					str(d), []).append(cell)
	dates = [str(add_days(start, i)) for i in range(days)]
	for v in venues:
		cells = by_venue.get(v.name, {})
		v["bookings"] = [b for d in dates for b in cells.get(d, [])]
		v["by_date"] = cells
	return {"start": str(start), "days": days, "dates": dates,
	        "venues": venues}


# ══ month-wise tracking ══════════════════════════════════════════════════

@frappe.whitelist()
@require_perm("Venue Booking", "bill_functions")
def banquet_pipeline(property: str, from_date: str | None = None,
                     to_date: str | None = None, months: int = 6):
	"""The sales view: where the business is by month and by status, what
	converted, what died and why. Dated on the event, not the enquiry -
	a banquet team's month is the month the function happens."""
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	start = getdate(from_date) if from_date else getdate(nowdate()).replace(day=1)
	end = getdate(to_date) if to_date else add_to_date(
		start, months=int(months or 6), days=-1)
	rows = frappe.get_all(
		"Venue Booking",
		filters={"property": property,
		         "event_date": ("between", [str(start), str(end)])},
		fields=["name", "venue", "event_type", "status", "event_date",
		        "customer_name", "company", "attendees", "pax_guaranteed",
		        "pax_actual", "grand_total", "advance_received", "balance_due",
		        "source", "sales_owner", "lost_reason", "enquiry_date"],
		order_by="event_date")

	def bucket():
		return {"count": 0, "value": 0.0, "pax": 0}

	by_month: dict[str, dict] = {}
	by_status, by_type, by_venue, by_source = {}, {}, {}, {}
	for r in rows:
		month = str(r.event_date)[:7]
		value = float(r.grand_total or 0)
		pax = int(r.pax_actual or r.pax_guaranteed or r.attendees or 0)
		m = by_month.setdefault(month, {
			"month": month, "statuses": {},
			"confirmed_value": 0.0, "pipeline_value": 0.0,
			"lost_value": 0.0, "count": 0, "pax": 0,
			"received": 0.0, "outstanding": 0.0})
		m["count"] += 1
		m["pax"] += pax
		s = m["statuses"].setdefault(r.status, bucket())
		s["count"] += 1
		s["value"] += value
		s["pax"] += pax
		if r.status in ("Confirmed", "Completed"):
			m["confirmed_value"] += value
			m["received"] += float(r.advance_received or 0)
			m["outstanding"] += float(r.balance_due or 0)
		elif r.status in ("Enquiry", "Tentative"):
			m["pipeline_value"] += value
		else:
			m["lost_value"] += value
		for store, key in ((by_status, r.status), (by_type, r.event_type),
		                   (by_venue, r.venue), (by_source, r.source)):
			b = store.setdefault(key or "Unknown", bucket())
			b["count"] += 1
			b["value"] += value
			b["pax"] += pax

	won = sum(1 for r in rows if r.status in ("Confirmed", "Completed"))
	dead = sum(1 for r in rows if r.status in DEAD)
	decided = won + dead
	lost_reasons: dict[str, int] = {}
	for r in rows:
		if r.status in DEAD and r.lost_reason:
			key = r.lost_reason.strip().split("\n")[0][:60]
			lost_reasons[key] = lost_reasons.get(key, 0) + 1

	def listed(store):
		return sorted(
			({"key": k, **v} for k, v in store.items()),
			key=lambda x: -x["value"])

	return {
		"from": str(start), "to": str(end),
		"months": [by_month[k] for k in sorted(by_month)],
		"by_status": listed(by_status),
		"by_event_type": listed(by_type),
		"by_venue": listed(by_venue),
		"by_source": listed(by_source),
		"totals": {
			"functions": len(rows),
			"confirmed_value": sum(
				float(r.grand_total or 0) for r in rows
				if r.status in ("Confirmed", "Completed")),
			"pipeline_value": sum(
				float(r.grand_total or 0) for r in rows
				if r.status in ("Enquiry", "Tentative")),
			"outstanding": sum(
				float(r.balance_due or 0) for r in rows
				if r.status in ("Confirmed", "Completed")),
			"conversion_rate": round(won / decided * 100, 1) if decided else None,
			# ponytail: fixed stage odds; per-property odds from its own
			# conversion history when a hotel asks
			"weighted_value": round(sum(
				float(r.grand_total or 0) * PIPELINE_ODDS.get(r.status, 0)
				for r in rows), digits),
		},
		"lost_reasons": sorted(
			({"reason": k, "count": v} for k, v in lost_reasons.items()),
			key=lambda x: -x["count"]),
	}


# ══ reminders ════════════════════════════════════════════════════════════

def _function_alerts(doc):
	"""What this one function needs from somebody today."""
	today = getdate(nowdate())
	event = getdate(doc.event_date)
	days_out = (event - today).days
	out = []
	from kamra.banquet_ops import quote_no_response_alert, tasting_alert
	for alert in (quote_no_response_alert(doc), tasting_alert(doc)):
		if alert:
			out.append(alert)
	if doc.status in ("Enquiry", "Tentative") and doc.follow_up_date \
			and getdate(doc.follow_up_date) <= today:
		out.append({"kind": "follow_up", "urgency": "high",
		            "message": _("Follow-up was due {0}.").format(
			            doc.follow_up_date)})
	if doc.status == "Tentative" and doc.tentative_until \
			and getdate(doc.tentative_until) <= add_days(today, 3):
		out.append({"kind": "hold_expiring", "urgency": "high",
		            "message": _("The tentative hold on {0} runs out {1}.")
		            .format(doc.venue, doc.tentative_until)})
	for term in doc.payment_terms:
		if term.status in ("Pending", "Overdue") and term.due_date \
				and getdate(term.due_date) <= add_days(today, 3):
			out.append({"kind": "payment_due",
			            "urgency": "high" if term.status == "Overdue" else "normal",
			            "message": _("{0}: {1} due {2}.").format(
				            term.milestone,
				            frappe.format_value(float(term.amount or 0), "Currency"),
				            term.due_date)})
	if doc.status == "Confirmed":
		if 0 <= days_out <= 7 and not doc.beo_generated_on:
			out.append({"kind": "beo_missing", "urgency": "high",
			            "message": _("No event order yet and the function is "
			                        "in {0} days.").format(days_out)})
		if 0 <= days_out <= 3 and not doc.pax_guaranteed:
			out.append({"kind": "pax_missing", "urgency": "high",
			            "message": _("No guaranteed pax - the kitchen can't "
			                        "order.")})
		if 0 <= days_out <= 14 and not doc.contract_signed_on:
			out.append({"kind": "contract_unsigned", "urgency": "normal",
			            "message": _("The contract is still unsigned.")})
		if 0 <= days_out <= 14 and not float(doc.advance_received or 0):
			out.append({"kind": "no_advance", "urgency": "high",
			            "message": _("Nothing received yet against "
			                        "{0}.").format(frappe.format_value(
				            float(doc.grand_total or 0), "Currency"))})
		open_rows = [o for o in doc.open_items if o.status == "Open"]
		if open_rows and days_out <= 7:
			out.append({"kind": "open_items", "urgency": "normal",
			            "message": _("{0} open item(s) still unsettled.")
			            .format(len(open_rows))})
	if doc.status == "Confirmed" and days_out < 0:
		out.append({"kind": "close_it", "urgency": "normal",
		            "message": _("The function has passed - close it and "
		                        "settle the bill.")})
	return out


@frappe.whitelist()
@require_perm("Venue Booking", "view_functions")
def banquet_reminders(property: str, days: int = 30):
	"""Everything across the property that needs chasing - the banquet
	team's morning list."""
	horizon = add_days(nowdate(), int(days or 30))
	filters = {"property": property, "status": ("in", list(OPEN)),
	           "event_date": ("<=", horizon)}
	total_open = frappe.db.count("Venue Booking", filters)
	# each function is opened in full (its terms and open items decide what
	# it needs), so the window is capped rather than left unbounded
	names = frappe.get_all("Venue Booking", filters=filters, pluck="name",
	                       order_by="event_date", limit=250)
	out = []
	for name in names:
		doc = frappe.get_doc("Venue Booking", name)
		alerts = _function_alerts(doc)
		if alerts:
			out.append({
				"function": doc.name, "customer_name": doc.customer_name,
				"venue": doc.venue, "event_date": str(doc.event_date),
				"status": doc.status, "grand_total": doc.grand_total,
				"balance_due": doc.balance_due,
				"sales_owner": doc.sales_owner, "alerts": alerts,
			})
	out.sort(key=lambda x: (
		0 if any(a["urgency"] == "high" for a in x["alerts"]) else 1,
		x["event_date"]))
	return {"property": property, "count": len(out), "functions": out,
	        "scanned": len(names), "open_functions": total_open,
	        "truncated": total_open > len(names)}


def run_banquet_reminders():
	"""Scheduled: nudge whoever owns each function about what it needs.
	Follows the housekeeping escalation path - WhatsApp where a channel is
	wired, the activity log either way."""
	from kamra.housekeeping import _notify_role
	from kamra.savings import log_action

	for prop in frappe.get_all("Property", pluck="name"):
		try:
			board = banquet_reminders(prop, days=45)
		except Exception:
			frappe.log_error(title="banquet reminders", message=frappe.get_traceback())
			continue
		# the guest hears about a milestone falling due, with a pay link
		for f in board["functions"]:
			if any(a.get("kind") == "payment_due" for a in f["alerts"]):
				try:
					from kamra.banquet_ops import remind_guest_balance
					remind_guest_balance(frappe.get_doc("Venue Booking", f["function"]))
				except Exception:
					frappe.log_error(title="Banquet: guest balance reminder failed")
		urgent = [f for f in board["functions"]
		          if any(a["urgency"] == "high" for a in f["alerts"])]
		if not urgent:
			continue
		for f in urgent[:20]:
			body = _("Banquet: {0} at {1} on {2} - {3}").format(
				f["customer_name"], f["venue"], f["event_date"],
				"; ".join(a["message"] for a in f["alerts"]
				          if a["urgency"] == "high"))
			# Guest chase when the quote went quiet
			try:
				doc = frappe.get_doc("Venue Booking", f["function"])
				if any(a.get("kind") == "quote_no_response" for a in f["alerts"]):
					from kamra.banquet_ops import maybe_email_guest_quote_chase
					maybe_email_guest_quote_chase(
						doc, next(a for a in f["alerts"]
						          if a.get("kind") == "quote_no_response"))
			except Exception:
				# a chase email must never break the diary - record it instead
				frappe.log_error(title="Banquet: quote chase email failed")
			sent = False
			if f["sales_owner"]:
				mobile = frappe.db.get_value("User", f["sales_owner"], "mobile_no")
				if mobile:
					try:
						from kamra.agents_channels import send_outbound
						send_outbound(prop, "WhatsApp", mobile, body)
						sent = True
					except Exception:
						pass  # fall through to role notify when WhatsApp is unavailable
			if not sent:
				_notify_role(prop, "Front Desk", body)
			log_action("banquet_reminder", "Venue Booking", f["function"], prop,
			           minutes_saved=3, rationale=body)


# ══ documents ════════════════════════════════════════════════════════════

_DOC_KINDS = ("quote", "contract", "beo", "pack_list", "invoice")


@frappe.whitelist()
@require_perm("Venue Booking", "view_functions")
def banquet_document(function: str, kind: str = "quote"):
	"""The paper. One shape for every document so the front end can print
	them all the same way:

	  quote      what it costs, line by line, with the terms
	  contract   the quote plus the terms, the policy and signature blocks
	  beo        the banquet event order - the running sheet for the day
	  pack_list  what physically has to reach the hall, and by when
	  invoice    the bill, against what's already been received
	"""
	if kind not in _DOC_KINDS:
		frappe.throw(_("Unknown document: {0}").format(kind))
	doc = _fn(function)
	prop = frappe.db.get_value(
		"Property", doc.property,
		["property_name", "legal_name", "address_line", "city", "state",
		 "pincode", "country", "phone", "email", "website", "gstin",
		 "logo_url", "invoice_footer"], as_dict=True) or {}
	prop["address"] = ", ".join(filter(None, [  # nosemgrep: frappe-no-functional-code -- drops empty address parts
		prop.get("address_line"), prop.get("city"), prop.get("state"),
		prop.get("pincode")]))
	venue = frappe.db.get_value(
		"Venue", doc.venue, ["venue_name", "venue_type", "capacity"],
		as_dict=True) or {}

	from kamra import localization as loc

	pack = loc.pack_for(doc.property)
	ctx = pack.invoice_context(frappe.get_cached_doc("Property", doc.property))
	prop_doc = frappe.get_cached_doc("Property", doc.property)

	# the number a customer quotes back at you - each document has its own
	number = {
		"quote": doc.quote_number, "contract": doc.quote_number,
		"invoice": doc.invoice_number, "beo": doc.beo_number,
	}.get(kind) or doc.name
	issued = {
		"quote": doc.quote_sent_on, "contract": doc.contract_signed_on,
		"invoice": doc.invoice_date,
		"beo": str(doc.beo_generated_on or "")[:10] or None,
	}.get(kind)

	header = {
		"kind": kind,
		"title": {"quote": _("Quotation"), "contract": _("Function Contract"),
		          "beo": _("Banquet Event Order"), "pack_list": _("Pack List"),
		          "invoice": _(loc.invoice_title(pack))}[kind],
		"number": number,
		"is_final": bool(number != doc.name),
		"function": doc.name,
		"reference": doc.name,
		"issued_on": str(issued) if issued else None,
		"version": int(doc.quote_version or 0),
		"printed_on": str(now_datetime()),
		"valid_till": str(doc.quote_valid_till) if doc.quote_valid_till else None,
		"beo_number": doc.beo_number,
		"amount_in_words": loc.amount_in_words(pack, prop_doc, doc.grand_total),
		"service_code_label": (ctx.get("service_code") or {}).get("label", "SAC"),
		"footer": ctx.get("footer"),
		"invoice_footer": prop.get("invoice_footer"),
		"place_of_supply": ctx.get("place_of_supply"),
		"tax_label": ctx.get("tax_label"),
		"tax_id_label": ctx.get("tax_id_label"),
	}
	customer = {
		"name": doc.billing_name or doc.customer_name,
		"contact": doc.customer_name,
		"phone": doc.customer_phone, "email": doc.customer_email,
		"company": doc.company, "gstin": doc.gstin,
		"address": doc.billing_address,
		"place_of_supply": doc.place_of_supply,
	}
	event = {
		"event_name": doc.event_name, "event_type": doc.event_type,
		"venue": venue.get("venue_name") or doc.venue,
		"venue_type": venue.get("venue_type"),
		"event_date": str(doc.event_date),
		"end_date": str(doc.end_date) if doc.end_date else None,
		"start_time": str(doc.start_time or "")[:5],
		"end_time": str(doc.end_time or "")[:5],
		"hours": doc.billable_hours,
		"setup_style": doc.setup_style, "setup_notes": doc.setup_notes,
		"setup_from": str(doc.setup_from) if doc.setup_from else None,
		"teardown_by": str(doc.teardown_by) if doc.teardown_by else None,
		"pax_expected": doc.attendees, "pax_guaranteed": doc.pax_guaranteed,
		"pax_actual": doc.pax_actual, "billable_pax": doc.billable_pax,
		"rate_basis": doc.rate_basis,
		"green_room": room_number(doc.green_room) or None,
		"green_room_complimentary": bool(doc.green_room_complimentary),
	}

	def line(r):
		code = loc.service_code_for(pack, prop_doc, r.item_type)
		return {
			"row": r.name, "item_type": r.item_type, "item_name": r.item_name,
			"service_code": (code or {}).get("value"),
			"description": r.description, "qty": r.qty, "uom": r.uom,
			"list_rate": r.list_rate, "rate": r.rate,
			"chargeable": bool(r.chargeable), "is_alcohol": bool(r.is_alcohol),
			"on_pack_list": bool(r.on_pack_list),
			"amount": r.amount, "net_amount": r.net_amount,
			"rates_include_tax": bool(r.get("rates_include_tax")),
			"gst_rate": r.gst_rate, "gst_amount": r.gst_amount,
			"total": r.total, "notes": r.notes,
			"banquet_menu": r.banquet_menu,
		}

	chargeable = [line(r) for r in doc.items if r.chargeable]
	complimentary = [line(r) for r in doc.items if not r.chargeable]
	totals = {
		"subtotal": doc.subtotal, "discount": doc.discount_amount,
		"service_charge": doc.service_charge,
		"service_charge_percent": doc.service_charge_percent,
		"taxable": doc.taxable_amount, "tax": doc.tax_amount,
		"grand_total": doc.grand_total,
		"complimentary_value": doc.non_chargeable_value,
		"received": doc.advance_received, "balance_due": doc.balance_due,
		"tax_summary": _tax_summary(doc),
	}
	body = {
		"header": header, "property": prop, "customer": customer,
		"event": event, "totals": totals,
		"tax_breakup": _tax_breakup(doc, loc.tax_split(pack, prop_doc, doc.gstin)),
		"lines": chargeable, "complimentary": complimentary,
		"terms": [{"milestone": t.milestone,
		           "due_date": str(t.due_date) if t.due_date else None,
		           "percent": t.percent, "amount": t.amount,
		           "status": t.status, "reference": t.reference}
		          for t in doc.payment_terms],
		"terms_note": doc.payment_terms_note,
		"open_items": [{"title": o.title, "detail": o.detail,
		                "owner_side": o.owner_side, "status": o.status,
		                "due_date": str(o.due_date) if o.due_date else None,
		                "price_impact": o.price_impact}
		               for o in doc.open_items],
		"requirements": doc.requirements,
	}

	if kind in ("beo", "pack_list"):
		body["menus"] = _menu_detail(doc)
		body["notes"] = doc.beo_notes
	if kind == "pack_list":
		body["pack"] = _pack_list(doc)
	if kind == "contract":
		body["signatures"] = [
			{"for": prop.get("property_name") or doc.property,
			 "role": _("Authorised signatory")},
			{"for": customer["name"], "role": _("Client")},
		]
		body["signed_on"] = str(doc.contract_signed_on) \
			if doc.contract_signed_on else None
	if kind == "invoice":
		body["receipts"] = [
			{"date": str(r.receipt_date), "kind": r.kind, "mode": r.mode,
			 "amount": r.amount, "reference": r.reference}
			for r in doc.receipts]
	return body


def _tax_summary(doc):
	"""GST grouped by rate - what the invoice has to show line by rate. The
	service charge sits on the function rather than on a line, and is taxed at
	the rate of what it was charged on, so it is added to that rate."""
	from kamra.tax_split import parse_split, split_parts
	taxed = []
	for r in doc.items:
		if not r.chargeable:
			continue
		try:
			parts = parse_split(r.get("tax_split"))
		except (ValueError, TypeError, KeyError):
			parts = []
		if parts:
			for rate, taxable, tax in split_parts(r.net_amount or 0, parts):
				taxed.append((float(rate), float(taxable), float(tax)))
		else:
			taxed.append((float(r.gst_rate or 0), float(r.net_amount or 0),
			              float(r.gst_amount or 0)))
	service, service_rate = _service_charge_on(doc, doc.items)
	if service:
		taxed.append((service_rate, service, service * service_rate / 100))

	buckets: dict[float, dict] = {}
	for rate, taxable, tax in taxed:
		b = buckets.setdefault(rate, {"gst_rate": rate, "taxable": 0.0,
		                              "tax": 0.0})
		b["taxable"] += taxable
		b["tax"] += tax
	return [buckets[k] for k in sorted(buckets)]


def _tax_breakup(doc, split):
	"""Tax by rate, split into the parts the invoice has to name - CGST and
	SGST here, a single VAT line elsewhere. The country pack decides."""
	return [{
		"rate": b["gst_rate"], "taxable": b["taxable"], "total_tax": b["tax"],
		"parts": [{"label": label.upper(),
		           "rate": round(b["gst_rate"] * float(share), 4),
		           "amount": b["tax"] * float(share)}
		          for label, share in split],
	} for b in _tax_summary(doc)]


def _menu_detail(doc):
	"""The courses behind every menu line - what the kitchen actually cooks.

	Once the customer has chosen, their picks are the truth: the card that
	prints is the food they'll be served, not everything the package could
	have offered. Until then it falls back to the catalogue, so a menu is
	printable the day it's quoted."""
	chosen: dict = {}
	for s in doc.selections:
		chosen.setdefault(s.banquet_menu, {}).setdefault(
			s.course or "", []).append(s)

	out = []
	seen = set()
	for r in doc.items:
		if not r.banquet_menu or r.banquet_menu in seen:
			continue
		seen.add(r.banquet_menu)
		m = frappe.get_doc("Banquet Menu", r.banquet_menu)
		picks = chosen.get(m.name)
		if picks:
			courses = [{
				"course": course or _("Chosen"),
				"dishes": ", ".join(x.dish_name for x in rows),
				"choice_of": 0, "is_live_counter": False,
				"kitchen": rows[0].kitchen,
				"notes": "; ".join(x.note for x in rows if x.note) or None,
			} for course, rows in picks.items()]
		else:
			courses = [{"course": c.course, "dishes": c.dishes,
			            "choice_of": c.choice_of,
			            "is_live_counter": bool(c.is_live_counter),
			            "kitchen": None, "notes": None}
			           for c in m.courses]
		out.append({
			"row": r.name, "menu": m.name, "menu_name": m.menu_name,
			"menu_code": m.menu_code, "meal_period": m.meal_period,
			"food_type": m.food_type, "service_style": m.service_style,
			"cuisine": m.cuisine, "pax": r.actual_qty or r.qty,
			"chargeable": bool(r.chargeable),
			"chosen": bool(picks),
			"inclusions": m.inclusions, "exclusions": m.exclusions,
			"courses": courses,
		})
	return out


def _pack_list(doc):
	"""What has to be carried to the hall, grouped the way it gets loaded.
	Complimentary items are on it too - the podium still needs moving."""
	groups: dict[str, list] = {}
	for r in doc.items:
		if not r.on_pack_list:
			continue
		groups.setdefault(r.item_type, []).append({
			"item_name": r.item_name, "qty": r.qty, "uom": r.uom,
			"chargeable": bool(r.chargeable), "notes": r.notes,
			"description": r.description,
		})
	return {
		"deliver_by": str(doc.setup_from) if doc.setup_from
		              else f"{doc.event_date} {str(doc.start_time or '')[:5]}",
		"collect_after": str(doc.teardown_by) if doc.teardown_by else None,
		"venue": doc.venue,
		"groups": [{"group": k, "items": v} for k, v in sorted(groups.items())],
		"total_items": sum(len(v) for v in groups.values()),
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def generate_quote(function: str, valid_days: int = 15,
                   note: str | None = None):
	"""Stamp a quotation. Bumps the version, dates it, and snapshots what
	it was worth - so 'the price we sent on the 3rd' is answerable."""
	doc = _fn(function)
	if not doc.items:
		frappe.throw(_("There's nothing to quote yet - put some lines on it."))
	doc.quote_version = int(doc.quote_version or 0) + 1
	if not doc.quote_number:
		from frappe.model.naming import make_autoname
		doc.quote_number = make_autoname(f"QTN-{str(doc.event_date)[:4]}-.#####")
	doc.quote_sent_on = nowdate()
	doc.quote_valid_till = add_days(nowdate(), int(valid_days or 15))
	doc.save(ignore_permissions=True)
	_snapshot(doc, note or _("Quote v{0} issued").format(doc.quote_version))
	from kamra.savings import log_action
	log_action("banquet_quote", "Venue Booking", doc.name, doc.property,
	           minutes_saved=20,
	           rationale=f"Quote v{doc.quote_version} for {doc.customer_name}: "
	                     f"{money_text(doc.property, round(doc.grand_total or 0))} "
	                     f"({len(doc.items)} lines){noted(note)}")
	return banquet_document(function, "quote")


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def generate_beo(function: str):
	"""Issue the banquet event order - the sheet the banquet, kitchen and
	AV teams run the day from. Only a confirmed function gets one; the
	teams shouldn't be preparing for business that isn't sold."""
	doc = _fn(function)
	if doc.status not in ("Confirmed", "Completed"):
		frappe.throw(_("Only a confirmed function gets an event order - this "
		              "one is {0}.").format(doc.status))
	if not doc.beo_number:
		doc.beo_number = f"BEO-{str(doc.event_date)[:4]}-{doc.name.split('-')[-1]}"
	doc.beo_generated_on = now_datetime()
	doc.save(ignore_permissions=True)
	from kamra.savings import log_action
	log_action("banquet_beo", "Venue Booking", doc.name, doc.property,
	           minutes_saved=25,
	           rationale=f"Event order {doc.beo_number} for {doc.customer_name} "
	                     f"({doc.billable_pax} pax on {doc.event_date})")
	return banquet_document(function, "beo")


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "bill_functions")
def generate_invoice(function: str):
	"""Raise the tax invoice for a function.

	The number is assigned once and never moves - re-printing an invoice
	must give the same document, because the customer's books and ours
	have to agree on what it was called."""
	# locked, so two calls at once can't both take a number (a gap in the series)
	doc = frappe.get_doc("Venue Booking", function, for_update=True)
	if doc.status not in ("Confirmed", "Completed"):
		frappe.throw(_("Invoice a confirmed function, not a {0} one.")
		             .format(doc.status))
	if not doc.items:
		frappe.throw(_("There's nothing to invoice."))
	if doc.posted_to_folio and not doc.invoice_number:
		# the folio's own invoice is the tax invoice: a second one would double it
		frappe.throw(_("This function is billed on folio {0}; its invoice is the folio's.")
		             .format(doc.folio))
	if doc.issue_invoice():
		doc.save(ignore_permissions=True)
		from kamra.savings import log_action
		log_action("banquet_invoice", "Venue Booking", doc.name, doc.property,
		           minutes_saved=10,
		           rationale=f"Invoice {doc.invoice_number} for "
		                     f"{doc.customer_name}: "
		                     f"{money_text(doc.property, round(doc.grand_total or 0))}")
	return banquet_document(function, "invoice")


# ══ settlement ═══════════════════════════════════════════════════════════

_FOLIO_CHARGE_TYPE = {
	"Menu": "Food & Beverage",
	"Food & Beverage": "Food & Beverage",
	"Alcohol": "Food & Beverage",
	"Accommodation": "Room",
}


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "bill_functions")
def post_to_folio(function: str, folio: str | None = None):
	"""Push the chargeable lines, the service charge and the money already
	received onto a bill. A function tied to a group rides the group's
	master folio; otherwise pass one explicitly.

	The bill must be open and belong to the function's property. The
	response lists the lines posted and the payments copied.

	Alcohol is reported back rather than posted when the bill is a company
	or group folio - the same rule the folio itself enforces - so it can be
	settled separately instead of failing the whole post."""
	from kamra.api import _post_folio_charge

	# locked, so a second post waits here and then sees the first
	doc = frappe.get_doc("Venue Booking", function, for_update=True)
	if doc.posted_to_folio:
		frappe.throw(_("This function has already been billed to {0}.")
		             .format(doc.folio))
	if doc.invoice_number:
		# its own tax invoice is out: the bill's invoice would be a second one
		frappe.throw(_("This function already has invoice {0}. Settle it on that "
		              "invoice, not on a bill.").format(doc.invoice_number))
	if doc.status not in ("Confirmed", "Completed"):
		frappe.throw(_("Bill a confirmed function, not a {0} one.")
		             .format(doc.status))
	target = folio or doc.folio
	if not target and doc.group_booking:
		target = frappe.db.get_value(
			"Folio", {"group_booking": doc.group_booking, "folio_type": "Group",
			          "status": "Open"}, "name")
		if not target:
			from kamra.folio import open_group_folio
			target = open_group_folio(doc.group_booking)
	if not target:
		frappe.throw(_("There's no bill to post to. Tie the function to a "
		              "group booking, or pass a folio."))

	bill = frappe.db.get_value("Folio", target, ["property", "status", "folio_type"],
	                           as_dict=True, for_update=True)
	if not bill or bill.property != doc.property:
		frappe.throw(_("Bill {0} does not belong to {1}.").format(
			target, doc.property))
	if bill.status != "Open":
		frappe.throw(_("Bill {0} is closed. Pick an open bill.").format(target))
	folio_type = bill.folio_type
	posted, deferred, billed = [], [], []
	for r in doc.items:
		if not r.chargeable or not float(r.net_amount or 0):
			continue
		if r.is_alcohol and folio_type in ("Company", "Group"):
			deferred.append({"item_name": r.item_name,
			                 "amount": float(r.total or 0)})
			continue
		_post_folio_charge(
			target,
			_FOLIO_CHARGE_TYPE.get(r.item_type, "Misc"),
			f"{doc.name} · {r.item_name}"
			+ (f" ({r.qty:g} {r.uom})" if r.qty else ""),
			float(r.net_amount),
			gst_rate=float(r.gst_rate or 0),
			is_alcohol=1 if r.is_alcohol else 0,
			rate_is_final=True, key=_bill_key(doc, r.name))
		posted.append({"item_name": r.item_name, "amount": float(r.net_amount)})
		billed.append(r)

	# the service charge goes with the lines it was charged on; the share on
	# lines held back is settled with them
	service, rate = _service_charge_on(doc, billed)
	if service:
		label = _("Service charge ({0}%)").format(
			f"{float(doc.service_charge_percent):g}")
		_post_folio_charge(
			target, "Food & Beverage", f"{doc.name} · {label}", service,
			gst_rate=rate, rate_is_final=True,
			key=_bill_key(doc, "service-charge"))
		posted.append({"item_name": label, "amount": service})
	apart = float(doc.service_charge or 0) - service
	if deferred and apart > 0.000001:
		deferred.append({"item_name": _("Service charge"),
		                 "amount": apart * (1 + rate / 100)})

	doc.folio = target
	# the flag is the double-post guard, so it goes up the moment anything
	# reached the bill - alcohol lines that couldn't ride a company folio
	# are reported back, not silently left for a second run to duplicate
	doc.posted_to_folio = 1 if posted else 0
	if deferred:
		note = _("Settle separately (alcohol can't ride a company bill): "
		         "{0}").format(", ".join(d["item_name"] for d in deferred))
		doc.internal_notes = ((doc.internal_notes + "\n")
		                      if doc.internal_notes else "") + note
	doc.save(ignore_permissions=True)
	payments = follow_to_bill(doc)
	from kamra.savings import log_action
	log_action("banquet_billed", "Venue Booking", doc.name, doc.property,
	           minutes_saved=15,
	           rationale=f"{len(posted)} line(s) of {doc.customer_name}'s "
	                     f"function posted to {target}"
	                     + (f"; {len(deferred)} to settle separately"
	                        if deferred else ""))
	return {"ok": True, "folio": target, "posted": posted,
	        "payments": payments, "settle_separately": deferred,
	        "note": _("Alcohol can't ride a company bill - settle those lines "
	                  "separately.") if deferred else None}


def _bill_key(doc, part: str) -> str:
	"""Marks a bill line or payment as this function's, so it lands once."""
	return f"banquet:{doc.name}:{part}"


def _service_charge_on(doc, rows) -> tuple[float, float]:
	"""(the service charge that belongs to `rows`, the tax rate on it),
	worked out the way the function itself does (VenueBooking._totals)."""
	from kamra.ledger import calc_digits
	digits = calc_digits(doc.property)
	def basis(lines):
		return [r for r in lines
		        if r.chargeable and r.item_type in SERVICE_CHARGE_TYPES]

	everything = basis(doc.items)
	total = sum(float(r.net_amount or 0) for r in everything)
	if not total or not float(doc.service_charge or 0):
		return 0.0, 0.0
	share = sum(float(r.net_amount or 0) for r in basis(rows)) / total
	# to the cent, as VenueBooking._totals states the service charge
	part = Decimal(str(float(doc.service_charge) * share))
	return (float(part.quantize(Decimal(1).scaleb(-digits))),
	        max(float(r.gst_rate or 0) for r in everything))


def tell_pack_of_receipt(doc, row) -> None:
	"""The fiscal event for one receipt, however the money came in."""
	if row.kind == "Security Deposit":  # held to give back: not revenue
		return
	from kamra import localization as loc
	loc.emit_fiscal_event(
		loc.pack_for(doc.property),
		"banquet_refund" if row.kind == "Refund" else "banquet_payment",
		"Venue Booking", doc.name, property=doc.property,
		reference=row.name, department="Banquet", amount=float(row.amount),
		mode=row.mode, kind=row.kind, receipt_date=str(row.receipt_date))


def copy_to_bill(doc, ignore_permissions: bool = False) -> None:
	"""follow_to_bill for a receipt or a close-out: a bill that can't take it
	must not undo what was just recorded on the function."""
	frappe.db.savepoint("banquet_bill")
	try:
		follow_to_bill(doc, ignore_permissions=ignore_permissions)
	except (frappe.QueryDeadlockError, frappe.QueryTimeoutError):
		raise  # the transaction is gone: let the whole request be retried
	except Exception:
		frappe.db.rollback(save_point="banquet_bill")
		frappe.clear_messages()
		frappe.log_error(title="banquet bill update failed",
		                 reference_doctype="Venue Booking", reference_name=doc.name)
		frappe.msgprint(
			_("Recorded on the function, but bill {0} could not be updated. "
			  "Check the bill; it is tried again with the next receipt.").format(
				doc.folio), indicator="orange", alert=True)


def follow_to_bill(doc, ignore_permissions: bool = False) -> list[dict]:
	"""Keep a billed function's bill in step: copy over the money received on
	the function and a damage line added at close-out, each once. Called when
	the function is posted, takes a receipt or is closed out. Returns the
	payments added.

	The money was recorded on the function, so no till entry is written. It
	is booked on the business date; the reference keeps the day it came in.
	Security deposits stay off the bill; what a close-out keeps of one for
	damage goes on as a payment. A closed bill takes only money against what
	it already says is owed. A bill that did not get its lines from the
	current post_to_folio (no keyed line) is left alone.

	`ignore_permissions` is for a payment gateway's callback, which has no
	user behind it."""
	if not doc.posted_to_folio or not doc.folio:
		return []
	prefix = _bill_key(doc, "")
	if not frappe.db.exists("Folio Charge", {
			"parent": doc.folio, "idempotency_key": ("like", f"{prefix}%")}):
		return []
	from kamra.api import _post_folio_charge

	folio = frappe.get_doc("Folio", doc.folio, for_update=True)
	closed = folio.status == "Closed"
	missed = []
	on_bill = {c.idempotency_key for c in folio.charges}
	for r in doc.items:
		if r.notes != "damage-recovery" or _bill_key(doc, r.name) in on_bill:
			continue
		if closed:
			missed.append(r.item_name)
			continue
		_post_folio_charge(
			folio.name, "Misc", f"{doc.name} · {r.item_name}",
			float(r.net_amount), gst_rate=float(r.gst_rate or 0),
			rate_is_final=True, key=_bill_key(doc, r.name))
		folio = frappe.get_doc("Folio", doc.folio, for_update=True)

	# the close-out's Refund receipt returns the deposit, which never
	# reached the bill. (A re-close moves closed_out_on, so match on amount.)
	returned = next((
		r.name for r in reversed(doc.receipts)
		if r.kind == "Refund"
		and float(r.amount or 0) == float(doc.deposit_refunded or 0)), None)
	money = [(r.name, r.receipt_date, r.mode,
	          -float(r.amount) if r.kind == "Refund" else float(r.amount),
	          r.kind, r.reference, r.received_by)
	         for r in doc.receipts
	         if r.kind != "Security Deposit" and r.name != returned]
	kept = doc.kept_from_deposit()
	damage_billed = {c.idempotency_key for c in folio.charges}
	if kept and closed and not all(
			_bill_key(doc, r.name) in damage_billed
			for r in doc.items if r.notes == "damage-recovery"):
		missed.append(_("Kept from the security deposit"))
	elif kept:
		deposit = [r for r in doc.receipts if r.kind == "Security Deposit"][-1]
		money.append(("kept", getdate(doc.closed_out_on or nowdate()),
		              deposit.mode, kept, _("Kept from the security deposit"),
		              None, deposit.received_by))

	# alcohol held back from a company or group bill: money covers what is
	# on this bill, the rest stays against the lines settled separately
	cap = None
	if folio.folio_type in ("Company", "Group"):
		held = [r for r in doc.items if r.chargeable and r.is_alcohol]
		if held:
			service, rate = _service_charge_on(doc, held)
			cap = max(0.0, min(
				float(doc.advance_received or 0),
				float(doc.grand_total or 0) - service * (1 + rate / 100)
				- sum(float(r.total or 0) for r in held)))
	# on whichever bill it sits now: money carried over can be moved on
	copied = frappe.get_all(
		"Folio Payment", fields=["idempotency_key", "amount"],
		filters={"parenttype": "Folio", "idempotency_key": ("like", f"{prefix}%")})
	carried = sum(float(p.amount or 0) for p in copied)

	have = {p.idempotency_key for p in copied}
	added = []
	for part, date, mode, amount, kind, reference, received_by in money:
		key = _bill_key(doc, part)
		if key in have:
			continue
		note = " ".join(filter(None, [kind, str(getdate(date)), reference]))
		if cap is not None:
			room = cap - carried
			amount = min(amount, max(room, 0)) if amount > 0 \
				else max(amount, min(room, 0))
		if closed:
			owed = max(float(folio.balance or 0), 0)
			if amount < 0 or amount > owed + 0.000001:
				missed.append(note)
			amount = max(min(amount, owed), 0)
		if abs(amount) < 0.000001:
			continue
		carried += amount
		for row in _add_to_bill(doc, folio, key, mode, amount, note,
		                        ignore_permissions):
			added.append({"mode": mode, "amount": row.amount,
			              "reference": row.reference})
			from kamra.savings import log_action
			log_action("folio_payment", "Folio", folio.name, doc.property,
			           rationale=f"{row.payment_kind} "
			                     f"{money_text(doc.property, abs(row.amount))} by {mode} "
			                     f"from {doc.name}: {note}, received by {received_by}")
	if missed:
		frappe.msgprint(
			_("Bill {0} is closed, so this is not on it: {1}").format(
				folio.name, ", ".join(escape_html(m) for m in missed)),
			indicator="orange", alert=True)
	return added


def _add_to_bill(doc, folio, key: str, mode: str, amount: float, note: str,
                 ignore_permissions: bool) -> list:
	"""Write one receipt on the bill. A refund is set against the carried
	payments it undoes (refund_of), so the bill does not offer that money
	for refund again; over more than one payment it takes a row each."""
	from kamra.business_date import get_business_date
	from kamra.folio import _recalculate
	from kamra.ledger import record_payment_ledger

	parts = [(None, amount)]
	if amount < 0:
		mine = [p for p in folio.payments
		        if (p.idempotency_key or "").startswith(_bill_key(doc, ""))
		        and float(p.amount or 0) > 0]
		# same method first, newest first
		mine.sort(key=lambda p: (p.mode == mode, p.idx), reverse=True)
		parts, todo = [], -amount
		for pay in mine:
			left = float(pay.amount) + sum(
				float(p.amount or 0) for p in folio.payments
				if p.refund_of == pay.name)
			take = min(left, todo)
			if take > 0.000001:
				parts.append((pay.name, -take))
				todo -= take
		if todo > 0.000001:
			parts.append((None, -todo))

	rows = [folio.append("payments", {
		"posting_date": get_business_date(doc.property),
		# not "Advance": that would sit in the Deposit ledger and count
		# as a deposit on the group's rooms
		"payment_kind": "Payment" if value > 0 else "Refund",
		"mode": mode, "amount": value, "refund_of": undoes,
		"reference": f"{doc.name} · {note}"[:140],
		"idempotency_key": key if not i else f"{key}:{i}",
	}) for i, (undoes, value) in enumerate(parts)]
	_recalculate(folio)
	folio.save(ignore_permissions=ignore_permissions)
	for row in rows:
		record_payment_ledger(folio, row.as_dict(), ledger="Guest")
	return rows


# ══ the close-out ════════════════════════════════════════════════════════

@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "bill_functions")
def close_out(function: str, damage_amount: float = 0,
              damage_note: str | None = None, refund_deposit: int = 1,
              refund_mode: str = "Bank Transfer",
              pax_actual: int | None = None):
	"""Hand the hall back. The last ritual of a function, and the one that
	usually happens on a WhatsApp message and a scrap of paper: walk the
	room, count the actual covers, note what got broken, take that off the
	deposit and give the rest back.

	Doing it here means the deduction has a reason attached, the refund is
	a real ledger line, and the function closes in one motion instead of
	three people remembering to do three things.
	"""
	from kamra.ledger import calc_digits
	doc = _fn(function)
	if doc.status not in ("Confirmed", "Completed"):
		frappe.throw(_("Only a confirmed function can be closed out - this "
		              "one is {0}.").format(doc.status))
	if doc.closed_out_on and doc.status == "Completed":
		frappe.throw(_("This function was already closed out on {0}.")
		             .format(doc.closed_out_on))
	if doc.closed_out_on:
		# reopened after a close-out: the deposit and the damage were settled
		# the first time, so this close only re-counts covers and re-closes
		return _reclose(doc, damage_amount, refund_deposit, pax_actual)
	damage = float(damage_amount or 0)
	if damage < 0:
		frappe.throw(_("Damages can't be negative."))
	if damage and not (damage_note or "").strip():
		frappe.throw(_("Say what was damaged - a deduction the customer "
		              "can't see the reason for is a dispute waiting."))
	held = float(doc.deposit_held or 0)
	if damage > held and held:
		frappe.throw(_("Damages of {0} exceed the {1} held. Bill the "
		              "difference as a charge instead of over-deducting.")
		             .format(frappe.format_value(damage, "Currency"),
		                     frappe.format_value(held, "Currency")))
	if pax_actual is not None:
		doc.pax_actual = int(pax_actual)

	refund = 0.0
	if int(refund_deposit or 0) and held:
		refund = round(held - damage, calc_digits(doc.property))
		if refund > 0:
			doc.append("receipts", {
				"receipt_date": nowdate(), "kind": "Refund",
				"mode": refund_mode, "amount": refund,
				"reference": _("Deposit returned")
				             + (f" (less {damage:,.0f} damages)" if damage else ""),
				"received_by": frappe.session.user,
			})
	doc.damage_amount = damage
	doc.damage_note = (damage_note or "").strip()[:500] or None
	doc.deposit_refunded = float(doc.deposit_refunded or 0) + refund
	doc.closed_out_on = now_datetime()
	doc.closed_out_by = frappe.session.user
	if damage:
		# the hotel keeps the damage money: it's revenue, not a deposit
		doc.append("items", {
			"item_type": "Other", "item_name": _("Damage recovery"),
			"description": doc.damage_note, "qty": 1, "uom": "Lot",
			"rate": damage, "list_rate": damage, "chargeable": 1,
			"notes": "damage-recovery",
		})
	doc.status = "Completed"
	doc.save(ignore_permissions=True)
	copy_to_bill(doc)
	from kamra.savings import log_action
	log_action("banquet_close_out", "Venue Booking", doc.name, doc.property,
	           minutes_saved=10,
	           rationale=f"{doc.customer_name} closed out - "
	                     f"{doc.billable_pax} actual pax, "
	                     f"{money_text(doc.property, round(damage))} damages, "
	                     f"{money_text(doc.property, round(refund))} returned{noted(damage_note, 'Damage')}")
	return {"ok": True, "status": doc.status, "damage": damage,
	        "refunded": refund, "deposit_held": doc.deposit_held,
	        "balance_due": doc.balance_due, "grand_total": doc.grand_total}


def _reclose(doc, damage_amount, refund_deposit, pax_actual):
	"""Close a reopened function again. The money side of the first
	close-out stands - a second deduction or refund would double it - so
	only the covers can be re-counted here."""
	if float(damage_amount or 0):
		frappe.throw(_("Damages were settled at the first close-out ({0}). "
		              "Bill anything further as a charge on the function.")
		             .format(doc.closed_out_on))
	held = float(doc.deposit_held or 0)
	if int(refund_deposit or 0) and held > 0:
		frappe.throw(_("{0} of deposit is still held. Record the refund as a "
		              "receipt before closing again.")
		             .format(frappe.format_value(held, "Currency")))
	if pax_actual is not None:
		doc.pax_actual = int(pax_actual)
	doc.closed_out_on = now_datetime()
	doc.closed_out_by = frappe.session.user
	doc.status = "Completed"
	doc.save()
	from kamra.savings import log_action
	log_action("banquet_close_out", "Venue Booking", doc.name, doc.property,
	           rationale=f"{doc.customer_name} closed out again after a "
	                     f"reopen - {doc.billable_pax} actual pax")
	return {"ok": True, "status": doc.status, "damage": 0.0, "refunded": 0.0,
	        "reclosed": True, "deposit_held": doc.deposit_held,
	        "balance_due": doc.balance_due, "grand_total": doc.grand_total}


# who may undo a close-out: the people who answer for the numbers, not
# whoever is on the desk
REOPEN_ROLES = ("Revenue Manager", "Finance", "Hotel Admin")


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "reopen_function")
def reopen_function(function: str, reason: str):
	"""Reopen a closed (Completed) function so its sheet can be corrected.
	It goes back to Confirmed; receipts, refunds and the damage line stay
	as they were, and closing it again re-counts covers only. Needs a
	reason, and lands on the activity log."""
	doc = _fn(function)
	if doc.status != "Completed":
		frappe.throw(_("Only a closed (Completed) function can be reopened - "
		              "this one is {0}.").format(doc.status))
	if not (reason or "").strip():
		frappe.throw(_("Say why - reopening a closed function needs a reason."))
	if doc.posted_to_folio:
		frappe.throw(_("This function is already billed to {0}. Correct the "
		              "bill there (void / reverse) rather than reopening.")
		             .format(doc.folio))
	reason = reason.strip()[:500]
	doc.status = "Confirmed"
	note = _("Reopened by {0}: {1}").format(frappe.session.user, reason)
	doc.internal_notes = ((doc.internal_notes + "\n")
	                      if doc.internal_notes else "") + note
	doc.save(ignore_permissions=True)
	from kamra.savings import log_action
	log_action("banquet_reopen", "Venue Booking", doc.name, doc.property,
	           rationale=f"{doc.customer_name}: Completed → Confirmed ({reason})",
	           before_snapshot={"status": "Completed",
	                            "closed_out_on": str(doc.closed_out_on or "")},
	           after_snapshot={"status": "Confirmed"})
	return {"ok": True, "status": doc.status, "from": "Completed"}


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "bill_functions")
def receipt_document(function: str, receipt: str):
	"""One receipt, as a document the customer can keep. Every advance a
	banquet office takes needs a piece of paper against it - this is that
	piece of paper."""
	doc = _fn(function)
	row = next((r for r in doc.receipts if r.name == receipt), None)
	if not row:
		frappe.throw(_("No such receipt on this function."))
	prop = frappe.db.get_value(
		"Property", doc.property,
		["property_name", "legal_name", "address_line", "city", "state",
		 "pincode", "phone", "email", "gstin", "logo_url"], as_dict=True) or {}
	from kamra import localization as loc

	pack = loc.pack_for(doc.property)
	prop_doc = frappe.get_cached_doc("Property", doc.property)
	return {
		"header": {
			"kind": "receipt", "title": _("Receipt"),
			"reference": f"{doc.name}/{row.idx}",
			"receipt_no": row.name,
			"date": str(row.receipt_date),
			"printed_on": str(now_datetime()),
			"amount_in_words": loc.amount_in_words(pack, prop_doc, row.amount),
		},
		"property": prop,
		"customer": {
			"name": doc.billing_name or doc.customer_name,
			"contact": doc.customer_name, "phone": doc.customer_phone,
			"email": doc.customer_email, "company": doc.company,
			"gstin": doc.gstin, "address": doc.billing_address,
		},
		"event": {
			"function": doc.name, "event_type": doc.event_type,
			"event_name": doc.event_name, "venue": doc.venue,
			"session": doc.session, "event_date": str(doc.event_date),
			"pax": doc.billable_pax,
		},
		"receipt": {
			"kind": row.kind, "mode": row.mode, "amount": row.amount,
			"reference": row.reference, "received_by": row.received_by,
		},
		"running": {
			"grand_total": doc.grand_total,
			"received": doc.advance_received,
			"deposit_held": doc.deposit_held,
			"balance_due": doc.balance_due,
		},
	}


@frappe.whitelist()
@require_perm("Venue Booking", "view_functions")
def menu_card(function: str):
	"""The menu the customer signs off - what will actually be served,
	course by course, with nothing about money on it. The kitchen and the
	customer read the same sheet, which is the whole point."""
	doc = _fn(function)
	prop = frappe.db.get_value(
		"Property", doc.property,
		["property_name", "legal_name", "address_line", "city", "phone",
		 "logo_url"], as_dict=True) or {}
	return {
		"header": {"kind": "menu_card", "title": _("Selected Menu"),
		           "reference": doc.name,
		           "printed_on": str(now_datetime())},
		"property": prop,
		"event": {
			"customer": doc.customer_name, "phone": doc.customer_phone,
			"company": doc.company,
			"event_name": doc.event_name, "event_type": doc.event_type,
			"venue": doc.venue, "session": doc.session,
			"event_date": str(doc.event_date),
			"end_date": str(doc.end_date) if doc.end_date else None,
			"pax": doc.billable_pax,
			"setup_style": doc.setup_style,
		},
		"menus": _menu_detail(doc),
		# what's being served that isn't on a menu package: the bar, the
		# live counters bought as services, the cake
		"extras": [
			{"item_name": r.item_name, "description": r.description,
			 "qty": r.qty, "uom": r.uom, "chargeable": bool(r.chargeable)}
			for r in doc.items
			if r.item_type in ("Food & Beverage", "Alcohol") and not r.banquet_menu
		],
		"notes": doc.beo_notes,
		"signatures": [
			{"for": doc.customer_name, "role": _("Customer")},
			{"for": prop.get("property_name") or doc.property,
			 "role": _("Banquet manager")},
		],
	}


# ══ the month at a glance ════════════════════════════════════════════════

@frappe.whitelist()
@require_perm("Venue Booking", "view_functions")
def month_availability(property: str, month: str | None = None):
	"""Every hall × every session, across a whole month.

	The question a banquet office is actually asked - "do you have the
	14th of December?" - is about a hall and a session, not a range of
	hours. This is the grid that answers it in one look: halls down the
	side split by session, days across the top, and what's in each cell.
	"""
	from frappe.utils import get_first_day, get_last_day

	anchor = getdate(f"{month}-01") if month else getdate(nowdate())
	start, end = get_first_day(anchor), get_last_day(anchor)
	venues = frappe.get_all(
		"Venue", filters={"property": property, "disabled": 0},
		fields=["name", "venue_name", "venue_type", "capacity", "base_price"],
		order_by="venue_name")
	rows = frappe.get_all(
		"Venue Booking",
		filters={"property": property,
		         "event_date": ("<=", str(end)),
		         "status": ("in", list(OPEN) + ["Completed"])},
		fields=["name", "venue", "session", "status", "event_date", "end_date",
		        "customer_name", "event_type", "event_name", "grand_total",
		        "attendees", "pax_guaranteed", "pax_actual", "balance_due"])

	days = (end - start).days + 1
	dates = [str(add_days(start, i)) for i in range(days)]
	# venue -> session -> date -> [functions]
	cells: dict = {}
	for b in rows:
		first = getdate(b.event_date)
		last = getdate(b.end_date or b.event_date)
		if last < start:
			continue
		b["event_date"] = str(b.event_date)
		b["pax"] = b.pax_actual or b.pax_guaranteed or b.attendees or 0
		sessions = (["Morning", "Afternoon", "Evening"]
		            if b.session in ("Full Day", None, "")
		            else [b.session if b.session != "Custom Hours" else "Evening"])
		for i in range((last - first).days + 1):
			d = add_days(first, i)
			if not (start <= d <= end):
				continue
			for s in sessions:
				(cells.setdefault(b.venue, {}).setdefault(s, {})
				 .setdefault(str(d), []).append(dict(b, spans_day=(last > first))))

	out = []
	for v in venues:
		for s in ("Morning", "Afternoon", "Evening"):
			booked = cells.get(v.name, {}).get(s, {})
			out.append({
				"venue": v.name, "venue_name": v.venue_name,
				"venue_type": v.venue_type, "capacity": v.capacity,
				"base_price": v.base_price, "session": s,
				"by_date": booked,
				"sold_days": len(booked),
			})
	return {
		"month": str(start)[:7], "start": str(start), "end": str(end),
		"dates": dates, "rows": out, "venues": venues,
		"utilisation": round(
			sum(r["sold_days"] for r in out) / (len(out) * days) * 100, 1)
		if out and days else 0,
	}


# ══ the registers ════════════════════════════════════════════════════════

_REGISTERS = ("functions", "quotations", "enquiries", "receipts", "sales")


@frappe.whitelist()
@require_perm("Venue Booking", "bill_functions")
def banquet_register(property: str, register: str = "functions",
                     from_date: str | None = None, to_date: str | None = None):
	"""The listings a banquet office runs the week on - the same five books
	every hall has kept on paper forever, dated and totalled:

	  functions   every booking in the window, with pax, rate and value
	  quotations  what was quoted, and whether it converted
	  enquiries   what came in, and what happened to it
	  receipts    the cash book: every payment, by mode
	  sales       revenue by hall, event type and month
	"""
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	if register not in _REGISTERS:
		frappe.throw(_("Unknown register: {0}").format(register))
	start = getdate(from_date) if from_date else getdate(nowdate()).replace(day=1)
	end = getdate(to_date) if to_date else add_to_date(start, months=1, days=-1)

	base = {"property": property,
	        "event_date": ("between", [str(start), str(end)])}
	fields = ["name", "event_date", "end_date", "session", "status",
	          "customer_name", "company", "customer_phone", "venue",
	          "event_type", "event_name", "attendees", "pax_guaranteed",
	          "pax_actual", "subtotal", "discount_amount", "service_charge",
	          "tax_amount", "grand_total", "advance_received", "balance_due",
	          "quote_version", "quote_sent_on", "enquiry_date", "source",
	          "sales_owner", "lost_reason", "creation"]

	if register == "enquiries":
		filters = {"property": property,
		           "enquiry_date": ("between", [str(start), str(end)])}
	elif register == "quotations":
		filters = dict(base, quote_version=(">", 0))
	else:
		filters = base

	rows = frappe.get_all("Venue Booking", filters=filters, fields=fields,
	                      order_by="event_date, venue", limit=2000)
	for r in rows:
		r["pax"] = r.pax_actual or r.pax_guaranteed or r.attendees or 0
		r["rate_per_pax"] = round(
			float(r.grand_total or 0) / r["pax"], digits) if r["pax"] else 0
		r["event_date"] = str(r.event_date)
		r["end_date"] = str(r.end_date) if r.end_date else None

	title = {
		"functions": _("Function register"),
		"quotations": _("Quotations issued"),
		"enquiries": _("Enquiries received"),
		"receipts": _("Receipts"),
		"sales": _("Sales summary"),
	}[register]
	out = {"register": register, "title": title, "property": property,
	       "from": str(start), "to": str(end), "rows": rows,
	       "totals": {
		       "count": len(rows),
		       "pax": sum(r["pax"] for r in rows),
		       "value": sum(float(r.grand_total or 0) for r in rows),
		       "received": sum(float(r.advance_received or 0) for r in rows),
		       "outstanding": sum(float(r.balance_due or 0) for r in rows),
	       }}

	if register == "receipts":
		# the cash book reads by payment, not by function
		names = [r["name"] for r in rows] or [""]
		lines = frappe.get_all(
			"Banquet Receipt",
			filters={"parent": ("in", names),
			         "receipt_date": ("between", [str(start), str(end)])},
			fields=["name", "parent", "receipt_date", "kind", "mode", "amount",
			        "reference", "received_by"],
			order_by="receipt_date, creation", limit=5000)
		by_function = {r["name"]: r for r in rows}
		by_mode: dict = {}
		for line in lines:
			fn = by_function.get(line.parent, {})
			line["customer_name"] = fn.get("customer_name")
			line["venue"] = fn.get("venue")
			line["event_date"] = fn.get("event_date")
			signed = -float(line.amount or 0) if line.kind == "Refund" \
				else float(line.amount or 0)
			line["signed_amount"] = signed
			by_mode[line.mode] = by_mode.get(line.mode, 0.0) + signed
		out["rows"] = lines
		out["by_mode"] = sorted(
			({"mode": k, "amount": v} for k, v in by_mode.items()),
			key=lambda x: -x["amount"])
		out["totals"] = {"count": len(lines),
		                 "value": sum(x["signed_amount"] for x in lines)}

	if register == "sales":
		def roll(key):
			acc: dict = {}
			for r in rows:
				if r.status in DEAD:
					continue
				k = r.get(key) or "Unknown"
				slot = acc.setdefault(k, {"key": k, "count": 0, "pax": 0,
				                          "value": 0.0, "received": 0.0})
				slot["count"] += 1
				slot["pax"] += r["pax"]
				slot["value"] += float(r.grand_total or 0)
				slot["received"] += float(r.advance_received or 0)
			return sorted(acc.values(), key=lambda x: -x["value"])

		out["by_venue"] = roll("venue")
		out["by_event_type"] = roll("event_type")
		out["by_session"] = roll("session")
		out["by_source"] = roll("source")
		out["rows"] = [r for r in rows if r.status not in DEAD]
		out["totals"]["value"] = sum(
			float(r.grand_total or 0) for r in out["rows"])
	return out


# ══ the dish library and what a menu costs ═══════════════════════════════
# The sell side was always modelled; this is the buy side. A banquet dish
# carries a recipe against the SAME Ingredient master the restaurant uses,
# so one cost feed serves both kitchens and a function can finally answer
# "what did we make on it?".

def _dish_cost(doc) -> float:
	"""One portion, from the recipe."""
	total = 0.0
	for r in doc.recipe:
		cost = frappe.db.get_value("Ingredient", r.ingredient, "cost_per_unit")
		total += float(r.qty or 0) * float(cost or 0)
	return round(total, 4)


@frappe.whitelist()
@require_perm("Venue Booking", "view_functions")
def dish_library(property: str, course_type: str | None = None):
	"""Every dish the banquet kitchen can produce, with what it costs to
	make. This is the picker behind menu building and the spine of margin."""
	filters = {"property": property, "disabled": 0}
	if course_type:
		filters["course_type"] = course_type
	dishes = frappe.get_all(
		"Banquet Dish", filters=filters,
		fields=["name", "dish_name", "course_type", "food_type", "kitchen",
		        "portion_per_pax", "cost_per_portion", "allergens",
		        "description"],
		order_by="course_type, dish_name")
	for d in dishes:
		d["recipe"] = frappe.get_all(
			"Menu Item Ingredient",
			filters={"parent": d.name, "parenttype": "Banquet Dish"},
			fields=["name", "ingredient", "qty", "note"], order_by="idx")
	return dishes


@frappe.whitelist(methods=["POST"])
@require_perm("Banquet Menu", "edit_catalogue", scope={"name": "Banquet Dish"})
def save_dish(property: str, dish_name: str, recipe=None,
              name: str | None = None, **kw):
	"""Add or edit a dish. The recipe is what makes it cost something -
	without one the dish is free, and so is the margin it reports."""
	if not (dish_name or "").strip():
		frappe.throw(_("The dish needs a name."))
	doc = (frappe.get_doc("Banquet Dish", name) if name
	       else frappe.new_doc("Banquet Dish"))
	doc.update({"property": property, "dish_name": dish_name.strip()[:140]})
	for field in ("course_type", "food_type", "kitchen", "portion_per_pax",
	              "allergens", "description", "disabled"):
		if field in kw and kw[field] is not None:
			doc.set(field, kw[field])
	if recipe is not None:
		from kamra.inventory import check_ingredients
		rows = _rows(recipe)
		# strict for what the caller sends, old rows included
		check_ingredients(property, [r["ingredient"] for r in rows if r.get("ingredient")])
		doc.set("recipe", [])
		for r in rows:
			if not r.get("ingredient") or float(r.get("qty") or 0) <= 0:
				continue
			doc.append("recipe", {"ingredient": r["ingredient"],
			                      "qty": float(r["qty"]),
			                      "note": r.get("note")})
	doc.cost_per_portion = _dish_cost(doc)
	doc.save(ignore_permissions=True)
	return {"ok": True, "name": doc.name,
	        "cost_per_portion": doc.cost_per_portion}


@frappe.whitelist(methods=["POST"])
@require_perm("Banquet Menu", "delete_catalogue", scope={"name": "Banquet Dish"})
def delete_dish(name: str):
	frappe.delete_doc("Banquet Dish", name, ignore_permissions=True)
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
@require_perm("Banquet Menu", "edit_catalogue")
def recost_dishes(property: str):
	"""Ingredient prices moved - re-cost every dish. Run it after a delivery
	or a price revision, so quotes stop being priced off last season's
	onions."""
	changed = []
	for name in frappe.get_all("Banquet Dish", filters={"property": property},
	                           pluck="name"):
		doc = frappe.get_doc("Banquet Dish", name)
		was = float(doc.cost_per_portion or 0)
		now = _dish_cost(doc)
		if abs(now - was) > 0.001:
			doc.cost_per_portion = now
			with quiet():
				doc.save(ignore_permissions=True)
			changed.append({"dish": doc.dish_name, "was": was, "now": now})
	if changed:
		log_row("dishes_recosted", "Property", property, property,
		        f"{len(changed)} dish(es): " + ", ".join(c["dish"] for c in changed[:20]))
	return {"ok": True, "recosted": len(changed), "changes": changed[:50]}


def _default_menu_cost(menu_doc) -> float:
	"""What the package costs before anyone has chosen - its default dishes.
	Without this a fresh quote reads as pure margin until the menu is
	composed, which is the most flattering possible lie."""
	by_course = _dish_options(menu_doc)
	total = 0.0
	for c in menu_doc.courses:
		offered = by_course.get(c.course, [])
		picks = [d for d in offered if d.is_default] or offered
		if c.choice_of:
			picks = picks[: int(c.choice_of)]
		for d in picks:
			dish = frappe.db.get_value(
				"Banquet Dish", d.dish,
				["cost_per_portion", "portion_per_pax"], as_dict=True) or {}
			total += float(dish.get("cost_per_portion") or 0) * float(
				dish.get("portion_per_pax") or 1)
	return round(total, 4)


def _dish_options(menu_doc) -> dict:
	"""Course name -> the dishes it offers.

	They live on the MENU rather than inside each course row because Frappe
	has no nested child tables - a Table field on a child doctype never
	materialises. Each row names its course instead."""
	out: dict = {}
	for d in menu_doc.get("dish_options") or []:
		out.setdefault(d.course, []).append(d)
	return out


@frappe.whitelist()
@require_perm("Venue Booking", "view_functions")
def menu_cost(menu: str, pax: int = 0):
	"""What one plate of this menu costs to make, and what it earns.

	Costs the DEFAULT selection - one dish per choice where the course
	offers a choice, everything where it doesn't - so a menu can be judged
	before anyone has booked it."""
	from kamra.ledger import calc_digits
	digits = calc_digits(frappe.db.get_value("Banquet Menu", menu, "property"))
	m = frappe.get_doc("Banquet Menu", menu)
	courses, cost = [], 0.0
	by_course = _dish_options(m)
	for c in m.courses:
		offered = by_course.get(c.course, [])
		picks = [d for d in offered if d.is_default] or list(offered)
		if c.choice_of:
			picks = picks[: int(c.choice_of)]
		line = 0.0
		for d in picks:
			dish = frappe.db.get_value(
				"Banquet Dish", d.dish,
				["cost_per_portion", "portion_per_pax"], as_dict=True) or {}
			line += float(dish.get("cost_per_portion") or 0) * float(
				dish.get("portion_per_pax") or 1)
		cost += line
		courses.append({"course": c.course, "dishes": len(picks),
		                "cost_per_pax": round(line, digits),
		                "costed": bool(offered)})
	sell = float(m.rate_per_pax or 0)
	if int(m.get("rates_include_tax") or 0) and float(m.gst_rate or 0) > 0:
		sell = round(sell / (1 + float(m.gst_rate) / 100), digits)
	pax = int(pax or m.min_pax or 0)
	return {
		"menu": m.name, "menu_name": m.menu_name,
		"rate_per_pax": sell, "cost_per_pax": round(cost, digits),
		"rates_include_tax": bool(m.get("rates_include_tax")),
		"margin_per_pax": round(sell - cost, digits),
		"margin_percent": round((sell - cost) / sell * 100, 2) if sell else 0,
		"courses": courses,
		"uncosted_courses": [c["course"] for c in courses if not c["costed"]],
		"at_pax": {"pax": pax, "revenue": round(sell * pax, digits),
		           "cost": round(cost * pax, digits)} if pax else None,
	}


# ══ what the customer chose ══════════════════════════════════════════════

@frappe.whitelist()
@require_perm("Venue Booking", "view_functions")
def menu_choices(function: str, menu: str):
	"""The course-by-course picker for one menu on one function: what the
	course offers, how many the guest may take, and what's chosen so far."""
	doc = _fn(function)
	m = frappe.get_doc("Banquet Menu", menu)
	chosen = {(s.course, s.dish_name) for s in doc.selections
	          if s.banquet_menu == menu}
	by_course = _dish_options(m)
	out = []
	for c in m.courses:
		options = []
		for d in by_course.get(c.course, []):
			dish = frappe.db.get_value(
				"Banquet Dish", d.dish,
				["dish_name", "food_type", "kitchen", "cost_per_portion",
				 "portion_per_pax", "allergens"], as_dict=True) or {}
			options.append({
				"dish": d.dish, "dish_name": dish.get("dish_name"),
				"food_type": dish.get("food_type"),
				"kitchen": dish.get("kitchen"),
				"allergens": dish.get("allergens"),
				"cost_per_portion": dish.get("cost_per_portion"),
				"portion_per_pax": dish.get("portion_per_pax") or 1,
				"supplement_per_pax": d.supplement_per_pax,
				"is_default": bool(d.is_default),
				"chosen": (c.course, dish.get("dish_name")) in chosen,
			})
		out.append({
			"course": c.course, "choice_of": c.choice_of,
			"is_live_counter": bool(c.is_live_counter),
			"free_text": c.dishes, "options": options,
			"chosen_count": sum(1 for o in options if o["chosen"]),
		})
	return {"menu": m.name, "menu_name": m.menu_name,
	        "meal_period": m.meal_period, "courses": out}


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def compose_menu(function: str, menu: str, picks):
	"""Record what the customer actually chose - "one soup of these two, the
	paneer not the mushroom".

	The dish NAME is stored alongside the link on purpose: renaming a dish
	next season must not rewrite a menu card the customer already signed.
	Any supplement the choice carries goes on as its own line, because an
	upgrade is a price change and should be visible as one."""
	doc = _fn(function)
	from kamra.ledger import calc_digits
	digits = calc_digits(doc.property)
	_guard_closed(doc)
	if not frappe.db.exists("Banquet Menu", menu):
		frappe.throw(_("No such menu."))
	if frappe.db.get_value("Banquet Menu", menu, "property") != doc.property:
		frappe.throw(_("That menu belongs to another property."))
	rows = _rows(picks)
	from kamra.kamra.doctype.banquet_menu.banquet_menu import assert_dishes_of
	assert_dishes_of(doc.property, [r.get("dish") for r in rows])

	# the picks for THIS menu are replaced; other menus on the function stay
	doc.set("selections", [s for s in doc.selections if s.banquet_menu != menu])
	supplement = 0.0
	for r in rows:
		dish = frappe.db.get_value(
			"Banquet Dish", r.get("dish"),
			["dish_name", "food_type", "kitchen", "cost_per_portion",
			 "portion_per_pax"], as_dict=True) if r.get("dish") else None
		name = (dish or {}).get("dish_name") or r.get("dish_name")
		if not name:
			continue
		sup = float(r.get("supplement_per_pax") or 0)
		supplement += sup
		doc.append("selections", {
			"banquet_menu": menu, "course": r.get("course"),
			"dish": r.get("dish") or None, "dish_name": name,
			"food_type": (dish or {}).get("food_type"),
			"kitchen": (dish or {}).get("kitchen"),
			"cost_per_portion": (dish or {}).get("cost_per_portion") or 0,
			"portion_per_pax": (dish or {}).get("portion_per_pax") or 1,
			"supplement_per_pax": sup,
			"note": r.get("note"),
		})

	# the menu line now costs what these dishes cost, per head
	per_pax = sum(float(s.cost_per_portion or 0) * float(s.portion_per_pax or 1)
	              for s in doc.selections if s.banquet_menu == menu)
	for row in doc.items:
		if row.banquet_menu == menu:
			row.cost_rate = round(per_pax, 4)

	_sync_supplement(doc, menu, supplement)
	doc.save(ignore_permissions=True)
	record_change(doc)
	return {"ok": True,
	        "chosen": len([s for s in doc.selections if s.banquet_menu == menu]),
	        "cost_per_pax": round(per_pax, digits),
	        "supplement_per_pax": round(supplement, digits),
	        "grand_total": doc.grand_total,
	        "margin_percent": doc.margin_percent}


def _sync_supplement(doc, menu: str, per_pax: float):
	"""An upgraded dish is a price change; it belongs on the quote as its
	own line, not buried in the package rate. Its price is with or without
	tax as the menu's own price is."""
	tag = f"supplement:{menu}"
	doc.set("items", [r for r in doc.items if r.notes != tag])
	if per_pax <= 0:
		return
	m = frappe.db.get_value(
		"Banquet Menu", menu, ["menu_name", "rates_include_tax"], as_dict=True) or {}
	doc.append("items", {
		"item_type": "Menu", "banquet_menu": menu,
		"item_name": _("{0} - upgrades").format(m.get("menu_name") or menu),
		"qty": 0, "uom": "Pax", "list_rate": per_pax, "rate": per_pax,
		"rates_include_tax": 1 if m.get("rates_include_tax") else 0,
		"chargeable": 1, "notes": tag,
	})


# ══ the kitchen ══════════════════════════════════════════════════════════

def _issued_to(function: str, ingredients: list) -> dict:
	"""ingredient -> how much this function has already had off the shelf,
	from any outlet. Read from the ledger, so it is what actually moved."""
	if not ingredients:
		return {}
	out: dict = {}
	for r in frappe.get_all(
		"Ingredient Ledger Entry",
		filters={"ingredient": ("in", ingredients),
		         "reference_doctype": "Venue Booking",
		         "reference_name": function},
		fields=["ingredient", "qty_change"]):
		out[r.ingredient] = out.get(r.ingredient, 0.0) - float(r.qty_change or 0)
	return out


@frappe.whitelist()
@require_perm("Venue Booking", "view_functions")
def kitchen_indent(function: str, outlet: str | None = None):
	"""What the kitchen has to buy and pull for this function.

	The artifact that has always sat between the event order and the store
	room, written by hand: chosen dishes x portions x guaranteed pax,
	exploded through the recipes into ingredient quantities, checked against
	what's actually on the shelf. `issued` is what the function has already
	had; `to_issue` and `short_by` are about the rest.

	`outlet` counts that shelf only - the one the stock will be issued from.
	Without it `on_hand` adds up every outlet.
	"""
	from kamra.inventory import check_outlet

	doc = _fn(function)
	from kamra.ledger import calc_digits
	digits = calc_digits(doc.property)
	if outlet:
		check_outlet(doc.property, outlet)
	shelf = {"outlet": outlet} if outlet else {}
	pax = doc.billable_pax
	if not pax:
		frappe.throw(_("Set the guaranteed pax first - an indent without a "
		              "headcount is a guess."))

	dishes = [s for s in doc.selections if s.dish]
	if not dishes:
		frappe.throw(_("Nothing chosen yet. Compose the menu, then the "
		              "kitchen can be told what to pull."))

	recipes: dict = {}
	for r in frappe.get_all(
		"Menu Item Ingredient",
		filters={"parent": ("in", [s.dish for s in dishes]),
		         "parenttype": "Banquet Dish"},
		fields=["parent", "ingredient", "qty"], order_by="idx"):
		recipes.setdefault(r.parent, []).append((r.ingredient, float(r.qty or 0)))

	need: dict = {}
	uncosted = []
	for s in dishes:
		lines = recipes.get(s.dish)
		if not lines:
			uncosted.append(s.dish_name)
			continue
		portions = float(s.portion_per_pax or 1) * pax
		for ingredient, qty in lines:
			slot = need.setdefault(ingredient, {"ingredient": ingredient,
			                                    "qty": 0.0, "dishes": []})
			slot["qty"] += qty * portions
			if s.dish_name not in slot["dishes"]:
				slot["dishes"].append(s.dish_name)

	issued = _issued_to(doc.name, list(need))
	rows = []
	for ingredient, slot in need.items():
		meta = frappe.db.get_value(
			"Ingredient", ingredient,
			["ingredient_name", "uom", "cost_per_unit", "category"],
			as_dict=True) or {}
		on_hand = sum(float(x or 0) for x in frappe.get_all(
			"Ingredient Stock", filters={"ingredient": ingredient, **shelf},
			pluck="qty_on_hand"))
		qty = round(slot["qty"], 3)
		had = round(issued.get(ingredient, 0.0), 3)
		due = round(max(0.0, qty - had), 3)
		rows.append({
			"ingredient": ingredient,
			"ingredient_name": meta.get("ingredient_name"),
			"category": meta.get("category"), "uom": meta.get("uom"),
			"required": qty, "issued": had, "to_issue": due,
			"on_hand": round(on_hand, 3),
			# nothing left to pull is never short, whatever a stale count says
			"short_by": round(max(0.0, due - on_hand), 3) if due else 0.0,
			"cost": round(qty * float(meta.get("cost_per_unit") or 0), digits),
			"for_dishes": slot["dishes"],
		})
	rows.sort(key=lambda r: (-r["short_by"], r["ingredient_name"] or ""))

	by_kitchen: dict = {}
	for s in dishes:
		by_kitchen.setdefault(s.kitchen or "Main Kitchen", []).append({
			"dish": s.dish_name, "course": s.course,
			"food_type": s.food_type,
			"portions": round(float(s.portion_per_pax or 1) * pax, 1),
			"note": s.note,
		})

	return {
		"function": doc.name, "customer_name": doc.customer_name,
		"event_date": str(doc.event_date), "session": doc.session,
		"venue": doc.venue, "pax": pax,
		"ingredients": rows,
		"total_cost": round(sum(r["cost"] for r in rows), digits),
		"shortfall_lines": sum(1 for r in rows if r["short_by"] > 0),
		"by_kitchen": [{"kitchen": k, "dishes": v}
		               for k, v in sorted(by_kitchen.items())],
		"uncosted": uncosted,
	}


def _lock_function(function: str) -> None:
	"""Hold the function's row until this request commits, so a second issue
	for it waits here."""
	frappe.db.get_value("Venue Booking", function, "name", for_update=True)


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "issue_indent")
def issue_indent(function: str, outlet: str, rows=None):
	"""Pull the indent off the shelf. Writes real stock movements through
	the same single writer the restaurant uses, so the store room reflects
	a banquet the way it reflects a table.

	Without rows it takes only what the function still lacks: the indent less
	what it has already had, from any outlet. So a second press takes nothing
	and a bigger headcount takes the difference. A smaller one puts nothing
	back; a stock take does that. Rows named by the caller are issued as given.
	"""
	from kamra.inventory import _apply_move, check_ingredients, check_outlet

	# One issue at a time per function, and everything read after the lock. The
	# transaction this request has been reading in ends first: its snapshot
	# would not show an issue that committed while this one waited.
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- nothing written yet; the reads after the lock need a fresh snapshot
	_lock_function(function)
	doc = _fn(function)
	if doc.status not in ("Confirmed", "Completed"):
		frappe.throw(_("Issue against a confirmed function, not a {0} one.")
		             .format(doc.status))
	check_outlet(doc.property, outlet)
	if rows:
		wanted = [(r["ingredient"], float(r.get("required") or r.get("qty") or 0))
		          for r in _rows(rows)]
		check_ingredients(doc.property, [ing for ing, _qty in wanted])
	else:
		wanted = [(r["ingredient"], r["to_issue"])
		          for r in kitchen_indent(function)["ingredients"]]
	moved = []
	# sorted, like a KOT's deductions, so the two cannot deadlock
	for ingredient, qty in sorted(wanted):
		if qty <= 0:
			continue
		after = _apply_move(
			doc.property, outlet, ingredient, -qty, "Consumed",
			ref_dt="Venue Booking", ref_dn=doc.name,
			note=_("Banquet indent for {0}").format(doc.customer_name))
		moved.append({"ingredient": ingredient, "qty": qty,
		              "balance_after": after})
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	if moved:
		from kamra.savings import log_action
		log_action("banquet_indent", "Venue Booking", doc.name, doc.property,
		           minutes_saved=20,
		           rationale=f"{len(moved)} ingredient line(s) issued for "
		                     f"{doc.customer_name} ({doc.billable_pax} pax)")
	return {"ok": True, "issued": len(moved), "lines": moved}


# ══ during the event ═════════════════════════════════════════════════════

@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def record_consumption(function: str, rows=None, pax_actual: int | None = None):
	"""What was actually served, against what was quoted.

	The quote said 300 plates; 318 people ate and the bar went through
	another two cases. Until this is recorded the bill is a forecast -
	rows = {line_row_name: actual_qty}."""
	doc = _fn(function)
	_guard_closed(doc)
	if pax_actual is not None:
		doc.pax_actual = int(pax_actual)
	changes = []
	for row_name, qty in _map(rows).items():
		line = next((r for r in doc.items if r.name == row_name), None)
		if not line:
			frappe.throw(_("No such line on this function: {0}").format(row_name))
		if float(qty) < 0:
			frappe.throw(_("A served quantity can't be negative."))
		if float(line.qty or 0) != float(qty):
			changes.append(f"{line.item_name} {line.qty:g}→{float(qty):g}")
		line.actual_qty = float(qty)
	doc.save(ignore_permissions=True)
	from kamra.savings import log_action
	if changes:
		log_action("banquet_consumption", "Venue Booking", doc.name,
		           doc.property,
		           rationale=f"{doc.customer_name}: " + ", ".join(changes[:6]))
	return {"ok": True, "grand_total": doc.grand_total,
	        "balance_due": doc.balance_due, "changes": changes,
	        "margin_percent": doc.margin_percent}


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def add_supplementary(function: str, item_name: str, qty: float, rate: float,
                      item_type: str = "Food & Beverage",
                      uom: str = "Unit", cost_rate: float = 0,
                      is_alcohol: int = 0, notes: str | None = None):
	"""Something ordered on the night that wasn't on the quote - another
	round at the bar, twenty extra plates, a second cake. It bills on top
	and is marked so the final bill can show it apart from what was
	agreed."""
	doc = _fn(function)
	_guard_closed(doc)
	if float(qty) <= 0 or float(rate) < 0:
		frappe.throw(_("A supplementary needs a positive quantity."))
	doc.append("items", {
		"item_type": item_type, "item_name": (item_name or "").strip()[:140],
		"qty": float(qty), "uom": uom, "rate": float(rate),
		"list_rate": float(rate), "cost_rate": float(cost_rate or 0),
		"chargeable": 1, "is_supplementary": 1,
		"rates_include_tax": _hall_includes_tax(doc),
		"is_alcohol": 1 if int(is_alcohol or 0) else 0, "notes": notes,
	})
	doc.save(ignore_permissions=True)
	record_change(doc)
	return {"ok": True, "grand_total": doc.grand_total,
	        "supplementary_total": sum(
		        float(r.total or 0) for r in doc.items if r.is_supplementary)}


@frappe.whitelist()
@require_perm("Venue Booking", "view_functions")
def function_economics(function: str):
	"""The P&L of one function: what it sold, what it cost, what the input
	credit is worth, and what's left - plus where the quote and the night
	disagreed."""
	doc = _fn(function)
	from kamra.ledger import calc_digits
	digits = calc_digits(doc.property)
	lines = []
	for r in doc.items:
		quoted = float(r.qty or 0)
		served = float(r.actual_qty or 0)
		lines.append({
			"row": r.name, "item_name": r.item_name, "item_type": r.item_type,
			"uom": r.uom, "quoted_qty": quoted,
			"actual_qty": served or None,
			"variance": round(served - quoted, digits) if served else 0,
			"rate": r.rate, "amount": r.amount, "net_amount": r.net_amount,
			"cost_rate": r.cost_rate, "cost_amount": r.cost_amount,
			"input_tax": r.input_tax,
			"margin": round(float(r.net_amount or 0) - float(r.cost_amount or 0), digits),
			"chargeable": bool(r.chargeable),
			"is_supplementary": bool(r.is_supplementary),
		})
	supplementary = [x for x in lines if x["is_supplementary"]]
	return {
		"function": doc.name, "customer_name": doc.customer_name,
		"pax": doc.billable_pax,
		"revenue": {
			"subtotal": doc.subtotal, "discount": doc.discount_amount,
			"service_charge": doc.service_charge,
			"taxable": doc.taxable_amount, "tax": doc.tax_amount,
			"grand_total": doc.grand_total,
			"complimentary": doc.non_chargeable_value,
			"supplementary": round(sum(x["net_amount"] or 0
			                           for x in supplementary), digits),
		},
		"cost": {
			"food": doc.food_cost, "service": doc.service_cost,
			"total": doc.total_cost, "input_tax": doc.input_tax_credit,
			"itc_eligible": bool(doc.itc_eligible), "net": doc.net_cost,
		},
		"margin": {
			"gross": doc.gross_margin, "percent": doc.margin_percent,
			"per_pax": round(float(doc.gross_margin or 0) / doc.billable_pax, digits)
			if doc.billable_pax else 0,
		},
		"lines": lines,
		"uncosted_lines": [x["item_name"] for x in lines
		                   if x["chargeable"] and not x["cost_rate"]],
	}


# ══ the customer ═════════════════════════════════════════════════════════

@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def link_customer(function: str, guest: str | None = None):
	"""Tie the function to a real guest record instead of a name in a box.

	Without this a banquet customer is a string: no history, no notes, no
	'they complained about the AC last time'. With it, the banquet office
	sees the same person the front desk does."""
	doc = _fn(function)
	if guest:
		if not frappe.db.exists("Guest", guest):
			frappe.throw(_("No such guest."))
		doc.customer = guest
		doc.customer_name = frappe.db.get_value("Guest", guest, "full_name") \
			or doc.customer_name
	else:
		doc.customer = _find_or_create_guest(doc)
	doc.save(ignore_permissions=True)
	record_change(doc)
	return {"ok": True, "customer": doc.customer,
	        "customer_name": doc.customer_name}


def _find_or_create_guest(doc):
	"""Dedupe on the phone number, the way the front desk does: read with
	the property's country (#468), as typed when it can't be read."""
	from kamra import phone as phone_mod
	typed = (doc.customer_phone or "").strip()
	phone = phone_mod.for_property(typed, doc.property)[0]
	if phone:
		existing = frappe.db.get_value(
			"Guest", {"phone": phone_mod.matching(typed, doc.property)})
		if existing:
			return existing
	parts = (doc.customer_name or "Guest").strip().split(" ", 1)
	g = frappe.get_doc({
		"doctype": "Guest", "first_name": parts[0][:60],
		"last_name": (parts[1][:60] if len(parts) > 1 else None),
		"phone": phone or None, "email": doc.customer_email or None,
	})
	g.insert(ignore_permissions=True)
	return g.name


@frappe.whitelist()
@require_perm("Venue Booking", "bill_functions")
def customer_profile(property: str, guest: str | None = None,
                     phone: str | None = None):
	"""Everything the banquet office should know before picking up the
	phone: what this client has run with us, what they spent, what they
	usually book, and what's still owed."""
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	if not guest and phone:
		from kamra import phone as phone_mod
		guest = frappe.db.get_value("Guest", {"phone": phone_mod.matching(phone, property)})
	if not guest:
		return {"found": False}
	# a phone lookup resolves to a guest the decorator never saw
	from kamra.authz import assert_guest_access
	assert_guest_access(guest)
	g = frappe.db.get_value(
		"Guest", guest,
		["name", "full_name", "phone", "email", "vip", "guest_notes",
		 "guest_category", "city", "blacklisted", "blacklist_reason"],
		as_dict=True)
	if not g:
		return {"found": False}

	functions = frappe.get_all(
		"Venue Booking",
		filters={"property": property, "customer": guest},
		fields=["name", "event_date", "event_type", "event_name", "venue",
		        "session", "status", "grand_total", "balance_due",
		        "pax_actual", "pax_guaranteed", "attendees", "company"],
		order_by="event_date desc", limit=50)
	won = [f for f in functions if f.status in ("Confirmed", "Completed")]
	spend = sum(float(f.grand_total or 0) for f in won)
	pax = [int(f.pax_actual or f.pax_guaranteed or f.attendees or 0) for f in won]

	def commonest(key):
		counts: dict = {}
		for f in won:
			counts[f.get(key)] = counts.get(f.get(key), 0) + 1
		return max(counts, key=counts.get) if counts else None

	stays = frappe.db.count("Reservation", {"guest": guest})
	return {
		"found": True, "guest": g,
		"functions": [dict(f, event_date=str(f.event_date)) for f in functions],
		"stats": {
			"functions": len(functions), "won": len(won),
			"lifetime_value": round(spend, digits),
			"average_value": round(spend / len(won), digits) if won else 0,
			"average_pax": round(sum(pax) / len(pax)) if pax else 0,
			"outstanding": round(sum(float(f.balance_due or 0) for f in won), digits),
			"usual_venue": commonest("venue"),
			"usual_event": commonest("event_type"),
			"room_stays": stays,
			"last_event": str(won[0].event_date) if won else None,
		},
	}


# ══ before you send the price ════════════════════════════════════════════

# What a banquet is expected to hold. Below the floor a function is worth
# arguing about; below break-even it is worth refusing. Defaults - each
# property sets its own in Settings -> Banquets & Groups.
TARGET_MARGIN = 40.0
FLOOR_MARGIN = 25.0


def _margins(property: str | None) -> tuple[float, float]:
	"""(target, floor) margin percent for a property."""
	return (float(get_setting(property, "banquet_target_margin", TARGET_MARGIN)),
	        float(get_setting(property, "banquet_floor_margin", FLOOR_MARGIN)))


@frappe.whitelist()
@require_perm("Venue Booking", "bill_functions")
def quote_advisor(function: str, at_discount: float | None = None):
	"""Would this function make money at the price we're about to send?

	Margin after the event is an autopsy. The number that changes a
	decision is the one on screen while the discount is still being typed
	- so this answers, for the price as it stands: what's left, how much
	more could be given away before it stops being worth doing, and where
	the cost actually sits.

	`at_discount` prices a what-if without touching the quote.
	"""
	doc = _fn(function)
	from kamra.ledger import calc_digits
	digits = calc_digits(doc.property)
	discount = (Decimal(str(at_discount)) if at_discount is not None
	            else Decimal(str(doc.discount_amount or 0)))

	subtotal = Decimal(str(doc.subtotal or 0))
	if discount > subtotal:
		frappe.throw(_("That discount is more than the quote itself."))
	cost = Decimal(str(doc.net_cost or 0))
	revenue = subtotal - discount
	margin = revenue - cost
	pct = float(round(margin / revenue * 100, 2)) if revenue else 0.0

	# the most that can be given away and still clear each bar
	def headroom(target: float) -> float:
		if not cost:
			return float(subtotal)          # nothing costed: no honest answer
		keep = cost / (1 - Decimal(str(target)) / 100) if target < 100 else cost
		return float(max(Decimal(0), subtotal - keep))

	uncosted = [r.item_name for r in doc.items
	            if r.chargeable and not float(r.cost_rate or 0)]
	drivers = sorted(
		({"item_name": r.item_name, "cost": float(r.cost_amount or 0),
		  "share": round(float(r.cost_amount or 0) / float(cost) * 100, 1)
		  if cost else 0}
		 for r in doc.items if float(r.cost_amount or 0)),
		key=lambda x: -x["cost"])[:5]

	target_margin, floor_margin = _margins(doc.property)
	verdict, advice = _verdict(pct, bool(uncosted), cost,
	                           target_margin, floor_margin)
	return {
		"function": doc.name, "pax": doc.billable_pax,
		"subtotal": float(subtotal), "discount": float(discount),
		"revenue": float(revenue), "cost": float(cost),
		"margin": float(margin), "margin_percent": pct,
		"per_pax": {
			"revenue": round(float(revenue) / doc.billable_pax, digits)
			if doc.billable_pax else 0,
			"cost": round(float(cost) / doc.billable_pax, digits)
			if doc.billable_pax else 0,
			"margin": round(float(margin) / doc.billable_pax, digits)
			if doc.billable_pax else 0,
		},
		"break_even_price": float(cost),
		"max_discount": {
			"to_break_even": headroom(0),
			"to_floor": headroom(floor_margin),
			"to_target": headroom(target_margin),
		},
		"target_margin": target_margin, "floor_margin": floor_margin,
		"verdict": verdict, "advice": advice,
		"cost_drivers": drivers,
		"uncosted_lines": uncosted,
		"hall": {
			"deal": doc.hall_deal, "waived": bool(doc.hall_waived),
			"fnb_spend": doc.fnb_spend,
			"minimum": doc.minimum_fnb_spend,
			"short_by": max(0.0, float(doc.minimum_fnb_spend or 0)
			                - float(doc.fnb_spend or 0))
			if doc.hall_deal == "Hall free over a minimum spend" else 0,
		},
	}


def _verdict(pct: float, uncosted: bool, cost,
             target_margin: float = TARGET_MARGIN,
             floor_margin: float = FLOOR_MARGIN) -> tuple:
	if not cost:
		return "unknown", _(
			"Nothing on this quote carries a cost yet, so any margin shown "
			"is imaginary. Choose the menu's dishes and put cost rates on "
			"the services before trusting the number.")
	if pct < 0:
		return "loss", _(
			"This loses money at the current price.") + (
			" " + _("And some lines still cost nothing, so it loses more.")
			if uncosted else "")
	if uncosted:
		return "partial", _(
			"Some lines still cost nothing, so the real margin is lower "
			"than this. Treat it as a ceiling, not an answer.")
	if pct < floor_margin:
		return "thin", _(
			"Below the {0}% floor. Worth taking only for the rooms it "
			"brings, or a date that would otherwise sit empty.").format(
				floor_margin)
	if pct < target_margin:
		return "ok", _("Workable, though under the {0}% a banquet "
		              "normally holds.").format(target_margin)
	return "good", _("Comfortably profitable at this price.")


def _hall_includes_tax(doc) -> int:
	"""A line typed at the desk (a hall extra, something ordered on the night)
	is priced the way the hall is: with tax when the hall's prices hold it.
	The desk can change it per line on the quote."""
	return 1 if doc.venue and frappe.db.get_value(
		"Venue", doc.venue, "rates_include_tax") else 0


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def offer_amenities(function: str, amenities=None, as_open_items: int = 0):
	"""Put the hall's chargeable extras on the function.

	A hall's air-conditioning and generator come with it; its extra mics,
	its valet parking and its second generator do not. Those live on the
	venue, and this is how they reach a quote - either priced onto it, or
	parked as open items when the customer hasn't decided yet, which is
	where most of them actually sit while a wedding is being agreed.
	"""
	doc = _fn(function)
	_guard_closed(doc)
	wanted = set(_rows(amenities) or [])
	rows = frappe.get_all(
		"Venue Amenity",
		filters={"parent": doc.venue, "parenttype": "Venue", "included": 0},
		fields=["name", "amenity", "category", "rate", "uom", "note"])
	picked = [r for r in rows if not wanted or r.amenity in wanted]
	if not picked:
		return {"ok": True, "added": 0,
		        "note": _("This hall has no chargeable extras on it.")}

	for a in picked:
		if int(as_open_items or 0):
			doc.append("open_items", {
				"title": a.amenity,
				"detail": _("{0} on {1} - not yet agreed.").format(
					a.category, doc.venue),
				"owner_side": "Client", "status": "Open",
				"price_impact": float(a.rate or 0),
			})
		else:
			doc.append("items", {
				"item_type": _AMENITY_TYPE.get(a.category, "Other"),
				"item_name": a.amenity, "description": a.note,
				"qty": 0, "uom": _UOM_FROM_CATALOGUE.get(a.uom, "Lot"),
				"list_rate": float(a.rate or 0), "rate": float(a.rate or 0),
				"rates_include_tax": _hall_includes_tax(doc),
				"chargeable": 1, "notes": "hall-amenity",
			})
	doc.save(ignore_permissions=True)
	record_change(doc)
	return {"ok": True, "added": len(picked),
	        "as_open_items": bool(int(as_open_items or 0)),
	        "grand_total": doc.grand_total}


_AMENITY_TYPE = {
	"Audio Visual": "Audio Visual", "Climate": "Furniture & Setup",
	"Power": "Furniture & Setup", "Parking": "Staffing",
	"Service": "Staffing", "Access": "Other", "Kitchen": "Food & Beverage",
	"Safety": "Other", "Other": "Other",
}


@frappe.whitelist()
@require_perm("Venue Booking", "view_functions")
def venue_detail(venue: str):
	"""One hall in full: what it holds, what it comes with, what it costs
	to open, and which other spaces it shares its floor with."""
	from kamra.kamra.doctype.venue_booking.venue_booking import clashing_venues

	v = frappe.get_doc("Venue", venue)
	shares = [x for x in clashing_venues(v.property, venue) if x != venue]
	return {
		"venue": v.as_dict(),
		"amenities": [
			{"amenity": a.amenity, "category": a.category,
			 "included": bool(a.included), "rate": a.rate, "uom": a.uom,
			 "note": a.note}
			for a in v.get("amenities_list") or []],
		"sections": [{"section": s.section, "area_sqft": s.area_sqft,
		              "seats": s.seats} for s in v.get("sections") or []],
		"shares_floor_with": shares,
		"floor_plan": v.floor_plan,
	}
