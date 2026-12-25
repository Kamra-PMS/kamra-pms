"""Desk extras (#535): turnaways, house accounts, loyalty points and
express check-out.

Each is off until the property turns it on (Settings > Front Desk > Desk
extras) and its endpoints refuse while it is off. None of them keeps money
of its own: a house account is a Folio (folio_type "House") that the usual
charge, payment, allowance and close endpoints work on; a points redemption
is an allowance on the guest's bill (kamra.api._post_allowance), so the
ledger, the voucher serial and the activity log are the ones every allowance
gets; express check-out is kamra.api.check_out and close_folio in one step.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from kamra.authz import assert_property_access, require_perm
from kamra.settings import SETTINGS, get_setting

FEATURES = {
	"turnaways": "turnaways_enabled",
	"house_accounts": "house_accounts_enabled",
	"express_checkout": "express_checkout_enabled",
	"loyalty": "loyalty_enabled",
}


def is_on(property: str | None, feature: str) -> bool:
	return bool(property and get_setting(property, FEATURES[feature]))


def _require(property: str | None, feature: str) -> None:
	if not is_on(property, feature):
		frappe.throw(_("{0} is off for this property. Turn it on in Settings, Front Desk, "
		               "Desk extras.").format(_(SETTINGS[FEATURES[feature]][1].label)))


@frappe.whitelist()
@require_perm("Property", "view_modules")
def desk_features(property: str) -> dict:
	"""Which desk extras the property has on, for the screens that offer them."""
	assert_property_access(property)
	out = {f: is_on(property, f) for f in FEATURES}
	out["loyalty_point_value"] = flt(get_setting(property, "loyalty_point_value"))
	return out


# --- turnaways ----------------------------------------------------------------

@frappe.whitelist(methods=["POST"])
@require_perm("Turnaway", "create")
def log_turnaway(property: str, arrival_date: str, reason: str, nights: int = 1,
                 room_type: str | None = None, rooms: int = 1, adults: int = 2,
                 children: int = 0, source: str = "Phone",
                 notes: str | None = None) -> dict:
	"""Record demand the hotel could not take: the stay that was asked for
	and why it was not sold. No guest details are kept. The Turnaways report
	(Reports) counts them by date, reason, source and room type."""
	assert_property_access(property)
	_require(property, "turnaways")
	if cint(nights) < 1 or cint(rooms) < 1:
		frappe.throw(_("Nights and rooms must be at least 1."))
	if cint(adults) < 0 or cint(children) < 0:
		frappe.throw(_("Guests can't be negative."))
	if room_type and frappe.db.get_value("Room Type", room_type, "property") != property:
		frappe.throw(_("Room type {0} is not at this property.").format(room_type))
	doc = frappe.get_doc({
		"doctype": "Turnaway", "property": property, "arrival_date": arrival_date,
		"nights": cint(nights), "rooms": cint(rooms), "room_type": room_type or None,
		"adults": cint(adults), "children": cint(children), "reason": reason,
		"source": source or None, "notes": (notes or "").strip()[:500] or None,
	}).insert(ignore_permissions=True)  # permission checked above
	return {"ok": True, "turnaway": doc.name}


# --- house accounts -----------------------------------------------------------

@frappe.whitelist()
@require_perm("Folio", "view_folio")
def house_accounts(property: str, status: str = "Open") -> list:
	"""The property's house accounts: bills with no stay, newest first."""
	assert_property_access(property)
	return frappe.get_all(
		"Folio",
		filters={"property": property, "folio_type": "House",
		         "status": "Closed" if status == "Closed" else "Open"},
		fields=["name", "guest_name", "status", "opened_on", "closed_on", "invoice_number",
		        "grand_total", "payments_total", "balance"],
		order_by="opened_on desc", limit=200)


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def open_house_account(property: str, account_name: str) -> dict:
	"""Open a bill with no stay - a walk-in sale, or internal charges such as
	staff meals. Charges, payments, allowances and closing it are the usual
	folio actions on the bill screen; closing needs a zero balance and issues
	the invoice."""
	assert_property_access(property)
	_require(property, "house_accounts")
	label = " ".join((account_name or "").split())[:140]
	if not label:
		frappe.throw(_("Give the house account a name."))
	from kamra.folio import _recalculate
	doc = frappe.get_doc({
		"doctype": "Folio", "property": property, "folio_type": "House",
		"guest_name": label, "status": "Open", "opened_on": now_datetime(),
	})
	_recalculate(doc)
	doc.insert(ignore_permissions=True)  # permission checked above
	from kamra.savings import log_action
	log_action("house_account_opened", "Folio", doc.name, property,
	           rationale=f"House account opened: {label}")
	return {"ok": True, "folio": doc.name}


# --- loyalty points -----------------------------------------------------------

def points_balance(property: str, guest: str) -> int:
	return cint(frappe.db.sql(
		"""SELECT COALESCE(SUM(points), 0) FROM `tabLoyalty Point Entry`
		WHERE property = %s AND guest = %s""", (property, guest))[0][0])


def _stay_earned(reservation: str) -> int:
	return cint(frappe.db.sql(
		"""SELECT COALESCE(SUM(points), 0) FROM `tabLoyalty Point Entry`
		WHERE reservation = %s AND kind = 'Earn'""", reservation)[0][0])


def _entry(property: str, guest: str, kind: str, points: int, **fields) -> str:
	return frappe.get_doc({
		"doctype": "Loyalty Point Entry", "property": property, "guest": guest,
		"kind": kind, "points": points, **fields,
	}).insert(ignore_permissions=True).name


def earn_for_stay(res) -> int:
	"""At check-out: points on what the guest's own bills charged before tax
	(company and group bills excluded; a points credit on the bill lowers it,
	so redeemed points earn nothing). Once per stay. Never stops a check-out."""
	from kamra.ledger import calc_digits
	digits = calc_digits(res.property)
	try:
		if not is_on(res.property, "loyalty") or not res.guest or _stay_earned(res.name):
			return 0
		spend = sum(flt(x) for x in frappe.get_all(
			"Folio", filters={"reservation": res.name, "folio_type": ("in", ("Guest", "Extra"))},
			pluck="charges_total"))
		# ponytail: round off float noise before flooring (2999.9999 is 3000)
		points = int(round(spend * flt(get_setting(res.property, "loyalty_points_per_unit")), 6))
		if points <= 0:
			return 0
		_entry(res.property, res.guest, "Earn", points, amount=round(spend, digits),
		       reservation=res.name, reason=_("Stay {0}").format(res.name))
		return points
	except Exception:
		frappe.log_error(title="Loyalty points not earned")
		return 0


def reverse_stay_points(res) -> None:
	"""A check-out undone: the points it earned go back, and are earned
	again at the next check-out."""
	earned = _stay_earned(res.name)
	if earned and res.guest:
		_entry(res.property, res.guest, "Earn", -earned, reservation=res.name,
		       reason=_("Check-out undone"))


@frappe.whitelist()
@require_perm("Folio", "view_folio", scope={"guest": "Guest"})
def loyalty_account(property: str, guest: str) -> dict:
	"""A guest's points at the property: balance, what a point is worth and
	the history, newest first."""
	assert_property_access(property)
	_require(property, "loyalty")
	return {
		"balance": points_balance(property, guest),
		"point_value": flt(get_setting(property, "loyalty_point_value")),
		"history": frappe.get_all(
			"Loyalty Point Entry", filters={"property": property, "guest": guest},
			fields=["name", "creation", "kind", "points", "amount", "reservation", "folio",
			        "allowance_serial", "reason"],
			order_by="creation desc", limit=200),
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def redeem_points(folio: str, points: int, pin: str | None = None) -> dict:
	"""Spend a guest's points as a credit on their open bill. The credit is
	an allowance (points x the property's point value) with a voucher serial,
	posted through the one allowance writer, so the ledger and the activity
	log record it like any other. It takes nothing off the tax already on the
	charges. It can't be more than the bill owes."""
	from kamra.ledger import calc_digits, cent_tol
	from kamra.api import _pin_guard, _post_allowance
	_pin_guard(folio, pin)
	doc = frappe.get_doc("Folio", folio)
	_require(doc.property, "loyalty")
	if doc.status == "Closed":
		frappe.throw(_("This bill is closed."))
	guest = doc.guest or (doc.reservation and frappe.db.get_value(
		"Reservation", doc.reservation, "guest"))
	if not guest:
		frappe.throw(_("This bill has no guest to take points from."))
	points = cint(points)
	if points <= 0:
		frappe.throw(_("Enter the points to redeem."))
	# one spend at a time per guest: a second one waits and sees this one
	frappe.db.get_value("Guest", guest, "name", for_update=True)
	have = points_balance(doc.property, guest)
	if points > have:
		frappe.throw(_("The guest has only {0} points.").format(have))
	d = calc_digits(doc.property)
	amount = round(points * flt(get_setting(doc.property, "loyalty_point_value")), d)
	if amount <= 0:
		frappe.throw(_("Set the value of a point in Settings first."))
	if amount > flt(doc.balance) + cent_tol(0.005, d):
		frappe.throw(_("{0} points are worth {1}, more than this bill owes ({2}).").format(
			points, amount, round(flt(doc.balance), d)))
	serial = _post_allowance(doc.name, amount, _("Loyalty points: {0} redeemed").format(points), 0)
	_entry(doc.property, guest, "Redeem", -points, amount=amount, folio=doc.name,
	       reservation=doc.reservation, allowance_serial=serial)
	return {"ok": True, "amount": amount, "serial": serial, "balance": have - points}


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "approve", scope={"guest": "Guest"})
def adjust_points(property: str, guest: str, points: int, reason: str) -> dict:
	"""A manager gives or takes points by hand, with a reason (logged). The
	balance can't go below zero."""
	assert_property_access(property)
	_require(property, "loyalty")
	points = cint(points)
	if not points:
		frappe.throw(_("Enter the points to add or take away."))
	if not (reason or "").strip():
		frappe.throw(_("A points adjustment needs a reason."))
	frappe.db.get_value("Guest", guest, "name", for_update=True)
	have = points_balance(property, guest)
	if have + points < 0:
		frappe.throw(_("The guest has only {0} points.").format(have))
	_entry(property, guest, "Adjust", points, reason=reason.strip()[:500])
	from kamra.savings import log_action
	log_action("loyalty_adjusted", "Guest", guest, property,
	           rationale=f"Loyalty points {points:+d}: {reason.strip()}")
	return {"ok": True, "balance": have + points}


# --- express check-out ----------------------------------------------------------

SEND_VIA = ("email", "whatsapp", "none")


def _invoice_html(folio) -> str:
	from kamra.credit import _symbol
	from kamra.custom_reports import _page_html, _table_html
	from kamra.localization import amount_text
	sym = _symbol(folio.property)

	def money(v):
		return f"{sym}{amount_text(folio.property, v)}"

	lines = {"columns": [{"id": i, "label": label} for i, label in (
		("date", "Date"), ("description", "Description"), ("amount", "Amount"),
		("tax", "Tax"), ("total", "Total"))],
		"rows": [{"date": str(c.posting_date), "description": c.description or c.charge_type,
		          "amount": money(c.amount), "tax": money(c.gst_amount),
		          "total": money(c.total)} for c in folio.charges]}
	lines["rows"].append({"description": _("Total"), "total": money(folio.grand_total)})
	paid = {"columns": [{"id": i, "label": label} for i, label in (
		("date", "Date"), ("mode", "Mode"), ("amount", "Amount"))],
		"rows": [{"date": str(p.posting_date), "mode": p.mode, "amount": money(p.amount)}
		         for p in folio.payments]}
	prop_name = frappe.db.get_value("Property", folio.property, "property_name") or folio.property
	meta = " · ".join(x for x in (prop_name, folio.guest_name, str(folio.closed_on or "")[:10]) if x)
	return _page_html(_("Invoice {0}").format(folio.invoice_number), meta,
	                  _table_html(lines) + f"<h2>{_('Payments')}</h2>" + _table_html(paid))


def _send_invoices(res, folios: list, send_via: str, email: str | None) -> dict:
	if send_via == "email":
		frappe.sendmail(
			recipients=[email],
			subject=_("Your invoice from {0}").format(
				frappe.db.get_value("Property", res.property, "property_name") or res.property),
			message=_("Thank you for staying with us, {0}. Your invoice is attached.").format(
				frappe.utils.escape_html(res.guest_name or "")),
			attachments=[{"fname": f"{f.invoice_number}.html",
			              "fcontent": _invoice_html(f).encode("utf-8")} for f in folios])
		return {"sent": True, "to": email}
	if send_via == "whatsapp":
		from kamra.credit import _symbol
		from kamra.localization import amount_text
		from kamra.whatsapp import _conn, send_template
		conn = _conn(res.property)
		phone = frappe.db.get_value("Guest", res.guest, "phone")
		prop_name = frappe.db.get_value("Property", res.property, "property_name") or res.property
		sent = [send_template(res.property, phone, conn.tpl_invoice,
		                      [res.guest_name or "Guest", f.invoice_number,
		                       f"{_symbol(res.property)}{amount_text(res.property, f.grand_total)}", prop_name],
		                      guest=res.guest, reservation=res.name) for f in folios]
		return {"sent": all(s.get("sent") for s in sent), "phone": phone}  # a contact key, so it is masked
	return {"sent": False}


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "check_in_out")
def express_check_out(reservation: str, send_via: str = "email",
                      email: str | None = None, pin: str | None = None) -> dict:
	"""Check out a guest whose bill is already paid, in one step: the usual
	check-out, then each settled bill closed with its invoice, sent to the
	guest by email (HTML attachment) or WhatsApp (the connection's invoice
	template), or not sent ("none"). Refused when anything is still owed or
	owed back, a company bill goes to the city ledger, the guest is leaving
	early, or anything else stops a check-out: use the full Check out then."""
	res = frappe.get_doc("Reservation", reservation)
	_require(res.property, "express_checkout")
	if send_via not in SEND_VIA:
		frappe.throw(_("Send the invoice by email, WhatsApp or not at all."))
	if res.status != "Checked In":
		frappe.throw(_("{0} is not in house.").format(res.guest_name))
	email = (email or frappe.db.get_value("Guest", res.guest, "email") or "").strip()
	if send_via == "email" and not frappe.utils.validate_email_address(email):
		frappe.throw(_("The guest has no email address. Type one, or send by WhatsApp."))
	if send_via == "whatsapp":
		from kamra.whatsapp import _conn
		conn = _conn(res.property)
		if not (conn and conn.get("tpl_invoice")):
			frappe.throw(_("No WhatsApp invoice template is set on the WhatsApp connection."))
		if not frappe.db.get_value("Guest", res.guest, "phone"):
			frappe.throw(_("The guest has no phone number."))
	from kamra.checkout import checkout_context
	from kamra.ledger import settle_tolerance
	ctx = checkout_context(reservation)
	tol = settle_tolerance(res.property)
	early = ctx.get("early_departure")
	if (not ctx.get("settled") or not ctx["actions"].get("can_checkout")
			or abs(flt(ctx["totals"].get("balance"))) > tol
			or ctx.get("city_ledger") or ctx.get("refunds") or ctx.get("blockers")
			or (early and not early.get("applied"))):
		frappe.throw(_("Express check-out is for a guest whose bill is paid in full. "
		               "Use Check out to settle it first."), title=_("Bill not settled"))
	from kamra import api
	api.check_out(reservation)
	folios = []
	for name in frappe.get_all("Folio", pluck="name", order_by="creation asc", filters={
			"reservation": reservation, "status": "Open", "folio_type": ("!=", "Group")}):
		f = frappe.get_doc("Folio", name)
		if f.charges and abs(flt(f.balance)) <= tol:
			api.close_folio(name, pin)
			folios.append(frappe.get_doc("Folio", name))
	sent = _send_invoices(res, folios, send_via, email) if folios else {"sent": False}
	if sent.get("sent"):
		# the invoice just went: the check-out thank-you (which carries it)
		# must not send it again on the same channel
		from kamra.guest_messages import mark_sent
		mark_sent(res, "Check-out", "Email" if send_via == "email" else "WhatsApp")
	from kamra.savings import log_action
	log_action("express_check_out", "Reservation", res.name, res.property,
	           rationale=f"{res.guest_name}: express check-out, invoice "
	                     f"{', '.join(f.invoice_number for f in folios) or '-'} via {send_via}")
	return {"ok": True, "reservation": res.name,
	        "invoices": [f.invoice_number for f in folios], "send": sent}
