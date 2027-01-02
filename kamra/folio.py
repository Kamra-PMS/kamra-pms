"""Folio lifecycle: open at check-in, post nightly charges, settle, close.

All amounts flow from the deterministic pricing engine. GST is carried
per line so a folio can mix rates (room 5/18%, F&B 5%) and still produce
a correct multi-rate invoice - the PRD's FR-60.
"""

import json
from decimal import Decimal

import frappe
from frappe.utils import add_days, getdate, now_datetime, nowdate

FNB_GST = 5.0  # F&B / meal-plan GST rate (India default; kept for imports)

# the folio line for a voucher's discount on the room and meals (one for each
# tax), the one for the meals' share where no room night has their tax, and how
# the line for its share of the room levy starts
VOUCHER_LINE = "Booking discount (voucher)"
VOUCHER_ON_MEALS = VOUCHER_LINE + " · meal plan"
VOUCHER_ON_LEVY = VOUCHER_LINE + " on "

# SQL on `tabFolio Charge` fc: a line that is neither voided nor a void's
# reversal. Both stay on the folio (void_charge) and net to zero, so sums
# need nothing; counts of rooms sold and "already posted" checks do.
NOT_VOIDED = """(IFNULL(fc.reversal_of, '') = '' AND NOT EXISTS (
	SELECT 1 FROM `tabFolio Charge` v
	WHERE v.parent = fc.parent AND v.reversal_of = fc.name))"""

# SQL on `tabFolio Charge` fc: a line that stands on its own posting date,
# for the day's statistics and audit checks. A line voided the same day
# drops out with its reversal; one voided on a later business date still
# stands on its own date, and its reversal is an adjustment on the void
# date (OPERA dates the adjustment of a past revenue date on the current
# business date: the closed day is not restated). A reversal line is never
# a room sold. Sums need nothing: each day's lines add up on their own.
STANDS_ON_ITS_DATE = """(IFNULL(fc.reversal_of, '') = '' AND NOT EXISTS (
	SELECT 1 FROM `tabFolio Charge` v
	WHERE v.parent = fc.parent AND v.reversal_of = fc.name
	  AND v.posting_date = fc.posting_date))"""


def _fnb_gst(property):
	from kamra.localization import fnb_tax_rate, pack_for
	return fnb_tax_rate(pack_for(property), property)


def _recalculate(folio):
	charges = tax = Decimal(0)
	from kamra.tax_split import effective_rate, line_split, split_tax
	for c in folio.charges:
		amount = Decimal(str(c.amount or 0))
		parts = line_split(c)
		if parts:
			line_tax = split_tax(amount, parts)
			c.gst_rate = float(effective_rate(parts))
		else:
			rate = Decimal(str(c.gst_rate or 0))
			line_tax = amount * rate / 100
		c.gst_amount = float(line_tax)
		c.total = float(amount + line_tax)
		charges += amount
		tax += line_tax
	paid = sum(Decimal(str(p.amount or 0)) for p in folio.payments)
	raw = charges + tax
	# the bill is a whole number of the currency's unit; the difference is its
	# own line, outside the tax base. An issued invoice keeps what it had.
	if folio.get("status") == "Closed":
		adj = Decimal(str(folio.get("rounding_adjustment") or 0))
	else:
		from kamra.ledger import rounding_for
		adj = rounding_for(folio.get("property"), raw)
	folio.charges_total = float(charges)
	folio.tax_total = float(tax)
	folio.rounding_adjustment = float(adj)
	folio.grand_total = float(raw + adj)
	folio.payments_total = float(paid)
	from kamra.ledger import payable_balance
	folio.balance = payable_balance(folio.get("property"), raw + adj - paid)


def open_folio(reservation) -> str:
	"""Open (or return) the folio for a reservation. Called at check-in."""
	existing = frappe.db.get_value(
		"Folio", {"reservation": reservation.name, "folio_type": "Guest"}
	)
	if existing:
		_post_addons(reservation, existing)
		_post_pet_charge(reservation, existing)
		return existing
	folio = frappe.get_doc({
		"doctype": "Folio",
		"property": reservation.property,
		"reservation": reservation.name,
		"guest": reservation.guest,
		"status": "Open",
		"opened_on": now_datetime(),
	})
	if reservation.discount_amount:
		for line in _voucher_lines(reservation):
			if line["off"]:
				folio.append("charges", _voucher_charge(line, line["off"], nowdate()))
	_recalculate(folio)
	from kamra.ledger import save_folio
	save_folio(folio)
	if reservation.flags.get("carried_forward"):
		# an in-house guest moved over at go-live: the old system billed
		# the one-time fees, and they arrive inside the opening balance
		return folio.name
	_post_addons(reservation, folio.name)
	_post_cleaning_fee(reservation, folio.name)
	_post_pet_charge(reservation, folio.name)
	return folio.name


def _voucher_on_room(reservation) -> tuple[float, float, float]:
	"""(what the voucher takes off the room, the room price it takes it off,
	what it takes off the meals), as quoted. A voucher discounts the room and
	the meal plan together."""
	discount = float(reservation.discount_amount or 0)
	room = meal = 0.0
	snap = getattr(reservation, "quote_snapshot", None)
	if snap:
		try:
			data = json.loads(snap) if isinstance(snap, str) else snap
			room, meal = float(data.get("room_total") or 0), float(data.get("meal_total") or 0)
		except (ValueError, TypeError):
			room = meal = 0.0
	if room + meal > 0:
		return discount * room / (room + meal), room, discount * meal / (room + meal)
	# no usable snapshot: the whole discount is the room's unless there is a meal
	# plan. Their shares are not known then, so the meals get no line of their own
	room = sum(float(r.rate or 0) for r in reservation.get("night_rates") or [])
	return (0.0 if reservation.get("meal_plan") else discount), room, 0.0


def voucher_room_share(reservation) -> float:
	"""The share (0 to 1) a voucher takes off the room price."""
	if float(reservation.discount_amount or 0) <= 0:
		return 0.0
	off, room, _meals = _voucher_on_room(reservation)
	return off / room if room else 0.0


def _quoted_nights(reservation) -> list[tuple[str, float, float]]:
	"""(night, room price, tax %) of each night as quoted. A voucher is taken off
	these, a night the bill holds at an older price or tax included."""
	room = _voucher_on_room(reservation)[1]
	try:
		quoted = frappe.parse_json(reservation.get("quote_snapshot") or "{}") or {}
		nights = [(str(n["date"]), float(n["rate"]), float(n["gst_rate"]))
		          for n in quoted.get("nightly") or []]
	except (ValueError, TypeError, KeyError, AttributeError):
		nights = []
	total = sum(rate for _night, rate, _tax in nights)
	if total and room:
		# a rate plan works on the stay's total: each night takes its share
		return [(night, rate * room / total, tax) for night, rate, tax in nights]
	# no usable quote: the nights locked on the booking, or the first night's tax
	return _locked_nights(reservation) or [
		(str(reservation.check_in_date), room or 1.0, _room_gst(reservation))]


def _locked_nights(reservation) -> list[tuple[str, float, float]]:
	"""(night, room price, tax %) of each night as the booking holds it."""
	return [(str(r.stay_date), float(r.rate or 0), float(r.gst_rate or 0))
	        for r in reservation.get("night_rates") or []]


def _by_tax(amount: float, nights: list[tuple[float, float]], digits: int) -> dict[float, float]:
	"""{tax %: part of `amount`}, shared over nights of (tax %, price). The first
	part takes the rounding, so they add up to `amount`."""
	prices: dict[float, float] = {}
	for tax, price in nights:
		tax = next((known for known in prices if _same_tax(known, tax)), tax)
		prices[tax] = prices.get(tax, 0.0) + price
	first, *others = prices
	total = sum(prices.values())
	parts = {tax: round(amount * prices[tax] / total, digits) if total else 0.0 for tax in others}
	return {first: amount - sum(parts.values()), **parts}


def _levied_nights(reservation) -> list[tuple[float, float]]:
	"""(tax %, room price) of each night, the price 0 where the night carries no
	% levy: an exempt stay's, but a billed night keeps what the bill holds."""
	billed = charged_nights(reservation.name) if reservation.get("name") else {}
	# a billed night carries a levy when one was ever posted for it: a levy the
	# desk voided is not an exemption (as Reservation.hold_charged_nights)
	with_levy = {str(r.stay_date or r.posting_date) for r in frappe.get_all(
		"Folio Charge", fields=["posting_date", "stay_date"],
		filters={"reservation": reservation.name, "charge_type": "Room Levy",
		         "reversal_of": ["is", "not set"]})} if billed else set()
	exempt = reservation.get("levy_exempt")
	# an exempt stay was quoted no levy: what it has is what its nights were billed
	nights = (exempt and _locked_nights(reservation)) or _quoted_nights(reservation)
	return [(tax, rate if (night in with_levy if night in billed else not exempt) else 0.0)
	        for night, rate, tax in nights]


def _voucher_levy_discount(reservation) -> tuple[dict[float, float], str]:
	"""({tax %: amount}, label) of the voucher's share of the room levy.

	The quote takes a voucher off the room and then charges the levy (service
	charge, city tax) on what is left; the nights post the levy on the full
	room rate, so without this line the bill comes to more than the booked
	total by the voucher's share of the levy and its tax. Only a levy that is a
	percentage of the room rate follows the discount; a fixed or per-person levy
	does not, as in the quote. Only the room's share of the voucher carries a
	levy, and only on nights that are billed one."""
	from kamra.pricing import levy_digits, levy_is_percent, levy_is_taxed
	prop = frappe.get_cached_doc("Property", reservation.property)
	pct = float(prop.get("room_levy_percent") or 0)
	if not pct or not levy_is_percent(prop):
		return {}, ""
	nights = _levied_nights(reservation)
	if not levy_is_taxed(reservation.property):
		nights = [(0.0, price) for _tax, price in nights]
	digits = levy_digits(reservation.property)
	off, room, _meals = _voucher_on_room(reservation)
	# 0 with no voucher now: one posted before is taken back
	amount = round(off * pct / 100 * sum(price for _tax, price in nights) / (room or 1.0), digits)
	return _by_tax(amount, nights, digits), (prop.get("room_levy_label") or "Room levy").lower()


def _voucher_lines(reservation) -> list[dict]:
	"""What a voucher takes off the bill, a line for each tax: the room's nights
	with the meals where they are taxed alike, the meals alone where no night has
	their tax, and its share of the room levy. As the quote, which lowers the tax
	of every night and of the meals in the same proportion."""
	from kamra.pricing import levy_digits, room_rate_digits
	from kamra.tax_split import meal_rate, meal_split
	digits = room_rate_digits(reservation.property)
	meals = round(_voucher_on_room(reservation)[2], digits) if reservation.get("meal_plan") else 0.0
	nights = [(tax, rate) for _night, rate, tax in _quoted_nights(reservation)]
	lines = [{"description": VOUCHER_LINE, "gst_rate": tax, "off": off, "digits": digits}
	         for tax, off in _by_tax(
		float(reservation.discount_amount or 0) - meals, nights, digits).items()]
	if meals:
		locked = reservation.get("night_rates")
		# the last night: one billed before a change can keep an older split
		split = locked[-1].get("meal_tax_split") if locked else meal_split(
			reservation.property, frappe.get_cached_doc("Meal Plan", reservation.meal_plan))
		tax = float(meal_rate(reservation.property, split))
		line = _line_at(lines, tax)
		if line:
			line["off"] += meals
		else:
			lines.append({"description": VOUCHER_ON_MEALS, "gst_rate": tax, "off": meals,
			              "tax_split": split or None, "digits": digits})
	levy, label = _voucher_levy_discount(reservation)
	return lines + [
		{"description": VOUCHER_ON_LEVY + label, "gst_rate": tax, "off": off,
		 "digits": levy_digits(reservation.property)} for tax, off in levy.items()]


def _same_tax(one: float, other: float) -> bool:
	"""A billed night's tax is read back at 2 decimals (charged_nights), so 13.88
	is 13.875."""
	return abs(one - other) < 0.01


def _line_at(lines: list[dict], tax: float) -> dict | None:
	"""The line taxed at `tax` %."""
	return next((line for line in lines if _same_tax(line["gst_rate"], tax)), None)


def _voucher_charge(line: dict, off: float, date) -> dict:
	"""The folio line that takes `off` more off the bill for one of `_voucher_lines`."""
	return {"posting_date": date, "charge_type": "Discount",
	        "description": line["description"], "qty": 1, "rate": -off, "amount": -off,
	        "gst_rate": line["gst_rate"], "tax_split": line.get("tax_split"),
	        "auto_posted": 1}


def sync_voucher_discount(reservation):
	"""The voucher's discount goes on the bill once, when the folio opens: a
	line for each tax of the room and meals, and of its share of the levy. When
	the stay is priced again after that (a Percent voucher follows the new price,
	#842) or its levy exemption changes, post the difference at each tax, so the
	bill still comes to the booked total."""
	from kamra.business_date import get_business_date
	folio = frappe.db.get_value(
		"Folio", {"reservation": reservation.name, "folio_type": "Guest"})
	if not folio:
		return
	posted = frappe.db.sql(
		"""
		SELECT fc.description, fc.tax_split, SUM(fc.amount) AS amount,
		       fc.gst_rate + IFNULL(fc.tax_exempted_rate, 0) AS gst_rate
		FROM `tabFolio Charge` fc JOIN `tabFolio` f ON fc.parent = f.name
		WHERE f.reservation = %(res)s AND fc.charge_type = 'Discount'
		  AND (fc.description IN %(own)s OR fc.description LIKE %(levy)s)
		  AND """ + NOT_VOIDED + " GROUP BY 1, 2, 4",
		{"res": reservation.name, "own": (VOUCHER_LINE, VOUCHER_ON_MEALS),
		 "levy": VOUCHER_ON_LEVY + "%"}, as_dict=True)
	lines = _voucher_lines(reservation)
	on_levy = [line for line in lines if line["description"].startswith(VOUCHER_ON_LEVY)]
	on_room = lines[:len(lines) - len(on_levy)]
	for row in posted:
		same = on_levy if row.description.startswith(VOUCHER_ON_LEVY) else on_room
		if not same:
			continue  # no % levy here now, so nothing to compare its line with
		line = _line_at(same, row.gst_rate)
		if not line:  # nothing is taxed like this now: back off as it was posted
			line = {**row, "digits": same[0]["digits"], "off": 0.0}
			same.append(line)
		line["off"] += float(row.amount or 0)
	day = get_business_date(reservation.property)
	lines = [_voucher_charge(line, off, day) for line in on_room + on_levy
	         if (off := round(line["off"], line["digits"]))]
	if not lines:
		return
	if frappe.db.get_value("Folio", folio, "status") == "Closed":
		folio = target_folio(reservation, "Room")
	doc = frappe.get_doc("Folio", folio)
	for line in lines:
		doc.append("charges", line)
	save_folios({folio: doc})


def _post_cleaning_fee(reservation, folio_name: str):
	"""Post one-time cleaning fee from quote snapshot / property (ADR-008)."""
	fallback = float(
		frappe.db.get_value("Property", reservation.property, "cleaning_fee") or 0
	)
	_post_stay_fee(reservation, folio_name, "cleaning_fee", "Cleaning Fee",
	               "Cleaning fee", fallback)


def _post_pet_charge(reservation, folio_name: str):
	"""Post the pet charge once per stay, at what the guest was quoted."""
	pets = int(reservation.get("pets") or 0)
	if pets <= 0:
		return
	from frappe.utils import date_diff

	from kamra.pricing import pet_charge_amount
	prop = frappe.get_cached_doc("Property", reservation.property)
	# a property that has since stopped taking pets must not block check-in;
	# the quoted line in the snapshot still posts
	fallback = float(pet_charge_amount(
		prop, pets,
		date_diff(reservation.check_out_date, reservation.check_in_date),
	)) if prop.get("pets_allowed") else 0.0
	_post_stay_fee(reservation, folio_name, "pet_charge", "Pet Charge",
	               f"Pets × {pets}", fallback)


def _post_stay_fee(reservation, folio_name: str, component: str,
                   charge_type: str, description: str, fallback: float):
	"""Post a one-time stay fee at the amount and tax in the booking's quote
	snapshot, so a later price change never re-bills the guest. Without a
	snapshot line it posts `fallback` untaxed. Idempotent per folio."""
	amount = 0.0
	tax_rate = 0.0
	snap = getattr(reservation, "quote_snapshot", None)
	if snap:
		try:
			data = json.loads(snap) if isinstance(snap, str) else snap
			for li in data.get("line_items") or []:
				if li.get("component") == component:
					amount = float(li.get("amount") or 0)
					tax = float(li.get("tax_amount") or 0)
					tax_rate = (tax / amount * 100) if amount else 0
					break
		except Exception:
			pass  # snapshot unreadable; fall back to the property's current fee
	reading = booking_reading(reservation)
	if amount <= 0 and fallback > 0:
		amount = fallback
		if reading["levy_on_extras"]:
			# the property's fee is the shown price: take the levy out of it
			from kamra.pricing import extra_net
			amount = round(float(extra_net(reservation.property, fallback, 0,
			                               reading)), 6)
	if amount <= 0:
		return
	if frappe.db.exists(
		"Folio Charge",
		{"parent": folio_name, "charge_type": charge_type, "auto_posted": 1},
	):
		return
	doc = frappe.get_doc("Folio", folio_name)
	if doc.status == "Closed":
		return
	line = {
		"posting_date": nowdate(),
		"charge_type": charge_type,
		"description": description,
		"qty": 1,
		"rate": amount,
		"amount": amount,
		"gst_rate": tax_rate,
		"auto_posted": 1,
	}
	levy = levy_line(reservation.property, line, reading["levy_included"],
	                 stay=reservation.name) if reading["levy_on_extras"] else None
	doc.append("charges", line)
	if levy:
		doc.append("charges", levy)
	_recalculate(doc)
	from kamra.ledger import save_folio
	save_folio(doc)


def addon_row(property: str, experience: str, qty: float) -> dict | None:
	"""A Stay Addon row priced from the Experience. Where extras carry the
	levy, the levy is kept on the row, as it was sold; tax goes on top."""
	from kamra.pricing import extra_net, listed_reading
	exp = experience and frappe.db.get_value(
		"Experience", experience, ["experience_name", "price", "gst_rate", "posts_as"], as_dict=True)
	if not exp or exp.posts_as == "Credit":  # credits are given on the folio (post_addon), never sold
		return None
	reading = listed_reading(property)
	rate, levy_percent = float(exp.price or 0), 0
	if reading["levy_on_extras"]:
		rate = round(float(extra_net(property, rate, exp.gst_rate or 0, reading)), 6)
		levy_percent = frappe.get_cached_value("Property", property, "room_levy_percent")
	return {
		"experience": experience,
		"description": exp.experience_name,
		"qty": qty,
		"rate": rate,
		"amount": qty * rate,
		"gst_rate": float(exp.gst_rate or 0),
		"levy_percent": levy_percent,
	}


def _post_addons(reservation, folio_name: str):
	"""Post booking-time add-ons (experiences) that haven't hit the folio
	yet. Idempotent via the row's posted flag."""
	pending = [a for a in reservation.get("addons") or [] if not a.posted]
	if not pending:
		return
	doc = frappe.get_doc("Folio", folio_name)
	if doc.status == "Closed":
		return
	for a in pending:
		line = {
			"posting_date": nowdate(),
			"charge_type": "Misc",
			"reservation": reservation.name,
			"description": a.description or a.experience,
			"qty": a.qty or 1,
			"rate": a.rate,
			"amount": a.amount,
			"gst_rate": a.gst_rate,
			"auto_posted": 1,
		}
		six = _finer_than_money(reservation.property, a.amount)
		levy = levy_line(reservation.property, line, six, a.levy_percent) \
			if a.get("levy_percent") else None
		doc.append("charges", line)
		if levy:
			doc.append("charges", levy)
		frappe.db.set_value("Stay Addon", a.name, "posted", 1,
		                    update_modified=False)
		a.posted = 1
	_recalculate(doc)
	from kamra.ledger import save_folio
	save_folio(doc)


def open_group_folio(group_booking: str) -> str:
	"""Open (or return) the group's master folio - one consolidated bill
	for everything the company (or the main room) pays across all rooms of
	the group. It is anchored to the group's main room when one is set,
	else its first reservation, so invoicing and printing work unchanged."""
	existing = frappe.db.get_value(
		"Folio", {"group_booking": group_booking, "folio_type": "Group",
		          "status": "Open"})
	if existing:
		return existing
	filters = {"group_booking": group_booking,
	           "status": ("not in", ("Cancelled", "No Show"))}
	master = frappe.db.get_value("Group Booking", group_booking,
	                             "master_reservation")
	if master:
		filters["name"] = master
	lead = frappe.get_all(
		"Reservation", filters=filters,
		fields=["name", "property", "guest"],
		order_by="creation asc", limit=1)
	if not lead and master:  # the main room was cancelled: first live room
		del filters["name"]
		lead = frappe.get_all(
			"Reservation", filters=filters,
			fields=["name", "property", "guest"],
			order_by="creation asc", limit=1)
	if not lead:
		frappe.throw(f"Group {group_booking} has no active reservations.")
	lead = lead[0]
	folio = frappe.get_doc({
		"doctype": "Folio",
		"property": lead.property,
		"reservation": lead.name,
		"guest": lead.guest,
		"folio_type": "Group",
		"group_booking": group_booking,
		"status": "Open",
		"opened_on": now_datetime(),
	})
	_recalculate(folio)
	folio.insert(ignore_permissions=True)
	return folio.name


def open_company_folio(reservation) -> str:
	"""Open (or return) the Company folio of a corporate stay."""
	existing = frappe.db.get_value(
		"Folio",
		{"reservation": reservation.name, "folio_type": "Company",
		 "status": "Open"},
	)
	if existing:
		return existing
	return split_folio(reservation.name, "Company")


# What a credit company pays when it has NO billing rules of its own - the
# property's `default_company_billing` setting. "Room" means the stay as sold:
# the room night, its meal plan, the levies on it, early/late fees, the
# cleaning fee, the extra beds agreed on it and any discount against it.
# Alcohol is filtered out before any of this (target_folio), so no option can
# bill liquor to a company.
_ROOM_CHARGES = frozenset({
	"Room", "Meal Plan", "Room Levy", "Early Check-in", "Late Checkout", "Early Departure",
	"Cleaning Fee", "Extra Guests", "Discount", "Rate Adjustment",
})
COMPANY_BILLING_DEFAULTS = {
	"Room and F&B (liquor to guest)": _ROOM_CHARGES | {"Food & Beverage"},
	"Room only": _ROOM_CHARGES,
	"Everything except liquor": None,  # every charge type
	"Nothing (guest pays unless rules say so)": frozenset(),
}
DEFAULT_COMPANY_BILLING = "Room and F&B (liquor to guest)"


def default_company_billing(property: str | None) -> str:
	from kamra.settings import get_setting
	value = get_setting(property, "default_company_billing")
	return value if value in COMPANY_BILLING_DEFAULTS else DEFAULT_COMPANY_BILLING


def _company_pays(company: str, charge_type: str,
                  property: str | None = None) -> bool:
	"""Does the company pay this charge type? Its own billing rules decide
	when it has any; the room's levy and rate corrections follow the "Room"
	rule (an extra's levy goes with its extra and is never asked about here:
	it carries a levy_link). A credit company with none falls back to the
	property's default; a company without credit pays nothing by default."""
	rules = frappe.get_all(
		"Company Billing Rule",
		filters={"parent": company},
		fields=["charge_type", "pay_by"])
	if rules:
		# no rule can name these: they are part of what the room costs
		if charge_type in ("Room Levy", "Rate Adjustment"):
			charge_type = "Room"
		return any(r.charge_type == charge_type and r.pay_by == "Company"
		           for r in rules)
	if not frappe.db.get_value("Corporate Account", company, "credit_allowed"):
		return False
	covered = COMPANY_BILLING_DEFAULTS[default_company_billing(property)]
	return covered is None or charge_type in covered


def target_folio(reservation, charge_type: str, is_alcohol: int = 0) -> str:
	"""Route a charge to the right folio of the stay.

	Group stays route company-payable charge types to the ONE group
	master folio (company pays the stay for every room, each guest pays
	their own extras). Individual corporate stays route to the stay's
	Company folio. The company's billing rules pick the charge types; a
	credit company with no rules uses the property's default
	(`default_company_billing`). Alcohol never bills to a company -
	Indian corporates won't settle it and most travel policies prohibit it.

	A group with a main room (`master_reservation`) and no paying company
	routes what `master_pays` covers to the same master folio, unless the
	room opted out (`pays_own_charges`). Alcohol stays with the guest.
	"""
	payer = _payer(reservation, charge_type, is_alcohol)
	if payer == "group":
		return open_group_folio(reservation.group_booking)
	if payer == "company":
		return open_company_folio(reservation)
	return open_folio(reservation)


def _payer(reservation, charge_type: str, is_alcohol: int = 0) -> str | None:
	"""target_folio's choice without opening anything: "group", "company", or
	None for the guest's own folio."""
	if not is_alcohol:
		group = reservation.get("group_booking")
		if group:
			g = frappe.db.get_value(
				"Group Booking", group,
				["company", "master_reservation", "master_pays"], as_dict=True)
			if g.company and _company_pays(
					g.company, charge_type, reservation.get("property")):
				return "group"
			if g.master_reservation and not reservation.get("pays_own_charges"):
				covered = COMPANY_BILLING_DEFAULTS.get(g.master_pays, frozenset())
				if covered is None or charge_type in covered:
					return "group"
		if reservation.get("company") and _company_pays(
				reservation.company, charge_type, reservation.get("property")):
			return "company"
	return None


def invoice_company(folio) -> str | None:
	"""The company a folio's invoice is made out to, or None when it is the
	guest's (the printed bill, the books export and the e-invoice all ask here).

	A company's own bill names the company. The guest's own bill names the
	guest once the company pays part of the stay on a bill of its own; when
	the guest pays everything it keeps the company's name and tax ID, which
	they need to claim it back. An issued invoice keeps what it was issued
	with, whatever happens to the stay's company afterwards."""
	closed = folio.status == "Closed"
	if closed and folio.get("billed_to_guest"):
		return None
	if closed and folio.get("billed_company"):
		return folio.billed_company
	if folio.folio_type == "Account":
		# billed to the account it was raised on
		return _ledger_company(folio.name)
	if folio.get("bill_to_name"):
		return None  # one guest's bill in a shared room
	if folio.folio_type == "Group" and folio.get("group_booking"):
		company = frappe.db.get_value(
			"Group Booking", folio.group_booking, "company")
		if company:
			return company
	company = folio.reservation and frappe.db.get_value(
		"Reservation", folio.reservation, "company")
	if folio.folio_type == "Company" or closed:
		# a company's bill, or one closed before the name was recorded
		return company
	# moved to a company's account: that company pays this very bill
	moved_to = _moved_to_account(folio)
	if moved_to or not company:
		return moved_to
	return None if _company_has_own_bill(folio.reservation) else company


def _moved_to_account(folio) -> str | None:
	"""The company whose account this bill is on now: moved there and not
	brought back (a reinstated check-out reverses the move)."""
	moves = [p for p in folio.get("payments") or [] if p.mode == "Company Credit"
	         and (p.reference or "").startswith(("city-ledger:", "city-ledger-back:"))]
	if sum(float(p.amount or 0) for p in moves) <= 0.0005:
		return None
	account = [p.reference for p in moves
	           if p.reference.startswith("city-ledger:")][-1].split(":", 1)[1]
	return frappe.db.get_value("City Ledger Account", account, "company")


def _ledger_company(folio_name: str) -> str | None:
	account = frappe.db.get_value(
		"City Ledger Entry", {"folio": folio_name, "kind": "Invoice"},
		"account", order_by="creation asc")
	return account and frappe.db.get_value(
		"City Ledger Account", account, "company")


def _company_has_own_bill(reservation_name: str) -> bool:
	"""Does a company pay part of this stay on a company or group bill?"""
	if frappe.db.sql(
		"""
		SELECT 1 FROM `tabFolio Charge` fc
		JOIN `tabFolio` f ON fc.parent = f.name
		LEFT JOIN `tabGroup Booking` g ON g.name = f.group_booking
		WHERE ((f.folio_type = 'Company' AND f.reservation = %(res)s)
		    OR (f.folio_type = 'Group' AND IFNULL(g.company, '') != ''
		        AND IFNULL(fc.reservation, f.reservation) = %(res)s))
		  AND """ + NOT_VOIDED + " LIMIT 1", {"res": reservation_name}):
		return True
	# before the first night is posted there is nothing on the company's bill
	# yet: go by who the room will be billed to
	if frappe.db.sql(
		"""
		SELECT 1 FROM `tabFolio Charge` fc
		JOIN `tabFolio` f ON fc.parent = f.name
		WHERE IFNULL(fc.reservation, f.reservation) = %(res)s
		  AND fc.charge_type = 'Room' AND """ + NOT_VOIDED + " LIMIT 1",
		{"res": reservation_name}):
		return False
	res = frappe.db.get_value(
		"Reservation", reservation_name,
		["property", "company", "group_booking", "status"], as_dict=True)
	if res.status in ("Checked Out", "Cancelled", "No Show"):
		return False  # no night is coming: a fee here is the guest's to pay
	group_company = res.group_booking and frappe.db.get_value(
		"Group Booking", res.group_booking, "company")
	return any(c and _company_pays(c, "Room", res.property)
	           for c in (res.company, group_company))


def _charge_posted(reservation_name: str, charge_type: str, date: str) -> bool:
	"""Has this charge type already been posted for this date on ANY folio
	of the stay? Routing can land a member's room night on the GROUP
	master (anchored to the lead reservation), so we match on the line's
	own provenance first and fall back to the folio's reservation for
	lines predating the provenance field. Only automated lines count: a
	charge the desk posted by hand (an extra bed asked for at check-in) is
	not the night's own posting and must not suppress it."""
	# a levy on an extra (it carries a levy_link) is not the room's levy, and a
	# later change to a night's levy (it carries a stay_date) is not the levy of
	# the day it was posted on
	own = (" AND IFNULL(fc.levy_link, '') = '' AND fc.stay_date IS NULL"
	       if charge_type == "Room Levy" else "")
	if charge_type == "Room":  # an extra bed's line is not the room's
		own = " AND IFNULL(fc.extra_bed, 0) = 0"
	return bool(frappe.db.sql(
		"""
		SELECT 1 FROM `tabFolio Charge` fc
		JOIN `tabFolio` f ON fc.parent = f.name
		WHERE fc.charge_type = %(ct)s AND fc.posting_date = %(date)s
		  AND fc.auto_posted = 1""" + own + """ AND """ + NOT_VOIDED + """
		  AND (fc.reservation = %(res)s
		       OR (IFNULL(fc.reservation, '') = '' AND f.reservation = %(res)s))
		LIMIT 1
		""",
		{"res": reservation_name, "ct": charge_type, "date": str(date)},
	))


def _bed_line_stands(reservation_name: str, date: str) -> bool:
	return bool(frappe.db.sql(
		"""SELECT 1 FROM `tabFolio Charge` fc
		   WHERE fc.reservation = %s AND fc.posting_date = %s AND fc.charge_type = 'Room'
		     AND fc.extra_bed = 1 AND """ + NOT_VOIDED + " LIMIT 1",
		(reservation_name, str(date))))


def _room_gst(reservation) -> float:
	"""Effective GST for this reservation's first night (used for policy
	fees, and for a voucher with no night to read). Slab-aware."""
	from kamra.pricing import room_gst_rate

	locked = locked_night(reservation, reservation.check_in_date)
	if locked is not None:
		return float(locked.gst_rate or 0)

	rt = frappe.get_doc("Room Type", reservation.room_type)
	rate = Decimal(str(_nightly_room_rate(reservation, reservation.check_in_date)))
	return float(room_gst_rate(reservation.property, rt, rate))


def locked_night(reservation, date):
	"""The rate confirmed for this night at booking (Reservation Night
	Rate), or None for a stay booked before rates were locked."""
	key = str(getdate(date))
	for row in reservation.get("night_rates") or []:
		if str(row.stay_date) == key:
			return row
	return None


def _nightly_room_rate(reservation, date) -> float:
	"""Taxable nightly rate as the guest was quoted it.

	A booking carries its confirmed nightly rates (`night_rates`, locked
	from the quote that priced it - demand premium included), and the folio
	bills exactly those: a later season, rate change or a drop in occupancy
	never re-prices a confirmed stay. Stays booked before rates were locked
	fall back to pricing the night now: seasons applied, tax backed out when
	the property configures tax-inclusive pricing, and the booking's rate
	plan applied the way pricing.quote applies it."""
	locked = locked_night(reservation, date)
	if locked is not None:
		return float(locked.rate or 0)
	rate = _plan_free_night_rate(reservation, date)
	plan = reservation.get("rate_plan")
	if plan:
		rate *= _rate_plan_factor(reservation, plan)
	return float(rate)


def _day_use_room_charge(reservation, date) -> tuple[float, float, str] | None:
	"""Taxable amount, GST rate and label for an hourly/block day-use stay.

	Uses elapsed hours from planned check-in to now (checkout), rounded by
	the property's day-use overstay rule. Returns None for overnight stays
	and for Nightly day-use plans (those keep the locked one-night rate)."""
	from kamra.day_use import (
		billable_units,
		overstay_rule,
		plan_billing,
		reservation_slot_hours,
	)
	from kamra.pricing import room_net_rate

	if not getattr(reservation, "is_day_use", 0):
		return None
	plan = plan_billing(reservation.get("rate_plan"))
	if not plan:
		return None
	elapsed, planned = reservation_slot_hours(reservation)
	from kamra.ledger import calc_digits
	units = billable_units(
		elapsed, plan,
		overstay=overstay_rule(reservation.property),
		planned_hours=planned,
		digits=calc_digits(reservation.property),
	)
	if units["full_day"]:
		# Overstay past planned ETD under "Full day": one card night.
		amount = float(_plan_free_night_rate(reservation, date))
		return amount, _nightly_gst(reservation, date), "day use · full day"
	gross = Decimal(str(units["amount"]))
	rt = frappe.get_doc("Room Type", reservation.room_type)
	net, gst_rate = room_net_rate(reservation.property, rt, gross,
	                              _over_cap_night(reservation),
	                              bed_holds_levy=booking_reading(reservation)["levy_on_extras"])
	gst, amount = float(gst_rate), float(net)
	if plan["billing_basis"] == "Hourly":
		label = f"day use · {units['hours']:g} h"
	else:
		label = (f"day use · {units['units']:g} × "
		         f"{plan['block_hours']:g}h")
	return amount, gst, label


def _rate_plan_factor(reservation, plan) -> Decimal:
	"""The stay's rate-plan factor, worked out once per loaded reservation:
	a plan that adds or fixes an amount works on the whole stay's total, so
	every night of the stay has to be priced to find one night's share."""
	from kamra.pricing import rate_plan_factor

	key = (plan, str(reservation.check_in_date), str(reservation.check_out_date),
	       reservation.adults, reservation.children, reservation.room_type,
	       reservation.get("over_capacity_charge"))
	flags = getattr(reservation, "flags", None)
	cache = flags.get("_kamra_plan_factor") if flags is not None else None
	if cache and cache[0] == key:
		return cache[1]
	start = getdate(reservation.check_in_date)
	nights = max((getdate(reservation.check_out_date) - start).days, 1)
	total = sum((_plan_free_night_rate(reservation, add_days(start, i))
	             for i in range(nights)), Decimal(0))
	factor = rate_plan_factor(plan, total)
	if flags is not None:
		flags["_kamra_plan_factor"] = (key, factor)
	return factor


def _plan_free_night_rate(reservation, date) -> Decimal:
	"""One night before the rate plan - the per-night step of pricing.quote."""
	from kamra.pricing import (
		active_season,
		own_price_plan,
		room_net_rate,
		seasoned_rate,
		small_group_allows_stay,
	)

	rt = frappe.get_doc("Room Type", reservation.room_type)
	rate = seasoned_rate(
		active_season(reservation.property, date, reservation.room_type,
		              own_price_plan(reservation.get("rate_plan"))),
		rt, reservation.adults, reservation.children, date,
		allow_small_group=small_group_allows_stay(
			rt, reservation.check_in_date, reservation.check_out_date))
	rate, _gst = room_net_rate(reservation.property, rt, rate,
	                           _over_cap_night(reservation),
	                           bed_holds_levy=booking_reading(reservation)["levy_on_extras"])
	return rate


def _over_cap_night(reservation) -> Decimal:
	"""The night's agreed extra-bed amount. It bills as its own line, but the
	slab reads the whole night's tariff, so it has to be in hand wherever the
	room's tax rate is worked out - matching pricing.quote."""
	return Decimal(str(reservation.get("over_capacity_charge") or 0))


def booking_reading(reservation, component: str | None = None) -> dict:
	"""How the booking's own quote read its extras (`pricing.extra_reading`), so
	changing a setting later bills what was quoted. A quote from before extras
	could carry the levy bills them without it, its extra beds
	(`component="over_capacity"`) as that quote read them and the rest as the
	settings do; a booking with no readable quote follows the settings."""
	from kamra.pricing import extra_reading
	now = extra_reading(reservation.property)
	try:
		snapshot = frappe.parse_json(reservation.get("quote_snapshot") or "{}")
	except ValueError:
		return now
	if not isinstance(snapshot, dict) or not snapshot:
		return now
	if "levy_on_extras" in snapshot:
		return {key: bool(snapshot.get(key))
		        for key in ("levy_on_extras", "tax_included", "levy_included")}
	taxed = now["tax_included"]
	if component:
		taxed = next((item["is_tax_inclusive"] for item in snapshot.get("line_items") or []
		              if item.get("component") == component and "is_tax_inclusive" in item),
		             taxed)
	return {"levy_on_extras": False, "tax_included": bool(taxed),
	        "levy_included": False}


def _finer_than_money(property: str, *amounts) -> bool:
	"""Whether a levy worked from these amounts has to keep 6 decimals: one of
	them is already finer than the currency's money (cents at least), as a price
	with the levy taken out of it is. Otherwise the levy is a charge on top,
	rounded to that money as the room levy is."""
	from kamra.ledger import calc_digits
	digits = calc_digits(property)
	return any(abs(float(a) - round(float(a), digits)) > 1e-9 for a in amounts)


def levy_line(property: str, line: dict, six_decimals: bool,
              percent: float | None = None, stay: str | None = None) -> dict | None:
	"""The levy line that goes with an extra's charge line, or None when there
	is no levy to add. Gives both the key that keeps them together. In the
	currency's own decimals (cents at least, kamra.ledger.calc_digits), unless
	the levy sat inside the price and has to add back to it exactly.
	A stay exempt from the levy (`stay`, or the line's reservation) gets no
	line, only the key, so lifting the exemption can post it."""
	from kamra.ledger import calc_digits
	from kamra.pricing import levy_extras_percent, levy_is_taxed
	prop = frappe.get_cached_doc("Property", property)
	pct = float((levy_extras_percent(prop) if percent is None else percent) or 0)
	amount = round(float(line["amount"]) * pct / 100,
	               6 if six_decimals else calc_digits(property))
	if not amount:
		return None
	line["levy_link"] = frappe.generate_hash(length=12)
	stay = line.get("reservation") or stay
	if stay and frappe.db.get_value("Reservation", stay, "levy_exempt"):
		return None
	label = f"{prop.get('room_levy_label') or 'Levy'} {pct:g}%"
	return {
		"posting_date": line["posting_date"],
		"charge_type": "Room Levy",
		"reservation": line.get("reservation"),
		"description": f"{label} · {line['description']}"[:140],
		"qty": 1,
		"rate": amount,
		"amount": amount,
		"gst_rate": line["gst_rate"] if levy_is_taxed(property) else 0,
		"auto_posted": line.get("auto_posted", 0),
		"levy_link": line["levy_link"],
	}


def _nightly_gst(reservation, date) -> float:
	locked = locked_night(reservation, date)
	if locked is not None:
		return float(locked.gst_rate or 0)
	from kamra.pricing import (
		active_season,
		own_price_plan,
		room_net_rate,
		seasoned_rate,
		small_group_allows_stay,
	)

	rt = frappe.get_doc("Room Type", reservation.room_type)
	gross = seasoned_rate(
		active_season(reservation.property, date, reservation.room_type,
		              own_price_plan(reservation.get("rate_plan"))),
		rt, reservation.adults, reservation.children, date,
		allow_small_group=small_group_allows_stay(
			rt, reservation.check_in_date, reservation.check_out_date))
	_net, gst = room_net_rate(reservation.property, rt, gross,
	                          _over_cap_night(reservation),
	                          bed_holds_levy=booking_reading(reservation)["levy_on_extras"],
	                          nights=reservation.get("nights") or 0)
	return float(gst)


def _append_charge(folios, reservation, charge_type, line, is_alcohol=0):
	"""Append a line to the routed folio, reusing loaded docs so a multi-
	night posting run saves each folio once."""
	if isinstance(folios, ProjectedFolios):
		name = folios.route(reservation, charge_type, is_alcohol)
	else:
		name = target_folio(reservation, charge_type, is_alcohol)
	if name not in folios:
		folios[name] = frappe.get_doc("Folio", name)
	folios[name].append("charges", line)
	return name


# lines that never carry a levy of their own
_NO_LEVY = ("Room Levy", "Discount", "Allowance", "Opening Balance", "Rate Adjustment")
# recovering a stolen or broken item is not a service: read like any extra, no levy
_LEVY_FREE = ("Stolen / Damaged Items",)


def add_extra_lines(folio, line: dict, levy: int | None,
                    tax_included: bool = False) -> int:
	"""Append a charge priced by hand or by a price list to a loaded folio, with
	its levy line where it carries one (`levy` as in api._post_folio_charge).
	`tax_included` reads the amount as the price with tax in it (#879): the
	tax is taken out so the line's total comes back to the typed figure.
	Returns how many lines were added."""
	from kamra.pricing import extra_net, listed_reading
	extra = None
	positive = float(line["amount"]) > 0
	reading = {**listed_reading(folio.property), "tax_included": bool(tax_included)}
	# a negative amount is a correction of money, not an extra: no levy
	carries = bool(levy and line["charge_type"] not in _NO_LEVY + _LEVY_FREE
	               and positive and reading["levy_on_extras"])
	if not carries:
		reading["levy_on_extras"] = reading["levy_included"] = False
	if positive and (reading["tax_included"] or reading["levy_included"]):
		net = extra_net(folio.property, line["amount"], line["gst_rate"], reading)
		line["rate"] = line["amount"] = round(float(net), 6)
	if carries:
		extra = levy_line(folio.property, line, reading["levy_included"],
		                  stay=folio.reservation)
	folio.append("charges", line)
	if extra:
		folio.append("charges", extra)
	return 2 if extra else 1


def _live_lines(folio) -> list:
	"""The lines of a loaded folio that still bill something: positive, not
	voided, not a void's or a correction's reversal, not replaced by a
	correction."""
	voided = voided_rows(folio)
	replaced = {c.get("corrects_row") for c in folio.charges if c.get("corrects_row")}
	return [c for c in folio.charges
	        if float(c.amount or 0) > 0 and not c.get("reversal_of")
	        and not voided.get(c.name) and c.name not in replaced]


def levy_partners(folio, row) -> list:
	"""The levy lines on this bill that go with an extra's charge line (none
	for a line that no longer bills anything)."""
	if row.charge_type == "Room Levy" or not row.get("levy_link"):
		return []
	live = _live_lines(folio)
	if row.name not in {c.name for c in live}:
		return []
	return [c for c in live
	        if c.charge_type == "Room Levy" and c.get("levy_link") == row.levy_link]


def _charge_of(folio, row):
	"""The charge an extra's levy line goes with; the line itself otherwise."""
	if row.charge_type != "Room Levy" or not row.get("levy_link"):
		return row
	return next((c for c in _live_lines(folio) if c.charge_type != "Room Levy"
	             and c.get("levy_link") == row.levy_link), row)


def with_levy_partners(folio, charge_rows: list) -> list:
	"""`charge_rows` of a loaded folio plus whatever belongs with them: a charge
	brings its levy and a levy its charge, each once."""
	by_name = {c.name: c for c in _live_lines(folio)}
	out: list = []
	for name in charge_rows:
		row = by_name.get(name)
		if row is None:
			out.append(name)  # the move itself reports it
			continue
		charge = _charge_of(folio, row)
		for line in [charge, *levy_partners(folio, charge), row]:
			if line.name not in out:
				out.append(line.name)
	return out


def repost_levy(folio_name: str, levy, old, new) -> None:
	"""After an extra's charge `old` was corrected to `new` and its levy line
	voided: the levy again, on the new amount at the percentage it was posted
	at, whatever the settings are now."""
	from kamra.business_date import get_business_date
	from kamra.ledger import calc_digits
	from kamra.pricing import levy_is_taxed
	folio = frappe.get_doc("Folio", folio_name)
	digits = (6 if _finer_than_money(folio.property, levy.amount, new.amount)
	          else calc_digits(folio.property))
	pct = float(frappe.get_cached_value(
		"Property", folio.property, "room_levy_percent") or 0)
	if abs(round(float(old.amount) * pct / 100, digits) - float(levy.amount)) < 1e-9:
		# posted at today's percentage: worked afresh, free of the old rounding
		amount = round(float(new.amount) * pct / 100, digits)
	else:
		amount = round(float(levy.amount) * float(new.amount) / float(old.amount),
		               digits)
	# taxed like its charge, it follows a corrected tax rate; untaxed, it stays
	# so. A charge posted at 0% cannot say which, so the setting does
	if float(old.gst_rate or 0):
		taxed_alike = float(levy.gst_rate or 0) == float(old.gst_rate)
	else:
		taxed_alike = levy_is_taxed(folio.property)
	if not amount or new.charge_type in _NO_LEVY + _LEVY_FREE:
		return
	folio.append("charges", {
		"posting_date": get_business_date(folio.property),
		"charge_type": "Room Levy",
		"reservation": levy.reservation,
		"description": f"{(levy.description or '').split(' · ')[0]} · {new.description}"[:140],
		"qty": 1,
		"rate": amount,
		"amount": amount,
		"gst_rate": new.gst_rate if taxed_alike else levy.gst_rate,
		"levy_link": levy.levy_link,
		"auto_posted": 0,
	})
	save_folios({folio.name: folio})
	from kamra.webhooks import emit_folio_posted
	emit_folio_posted(folio, folio.charges[-1])


def _append_extra(folios, reservation, charge_type, line, reading):
	"""An extra's line and, where the booking carries the levy on extras, its
	levy line on the same bill."""
	levy = levy_line(reservation.property, line, reading["levy_included"]) \
		if reading["levy_on_extras"] else None
	name = _append_charge(folios, reservation, charge_type, line)
	if levy:
		folios[name].append("charges", levy)


def _extra_bed_part(reservation, date, night_rate) -> float:
	"""What of a night's rate the guests above the base occupancy pay, for a
	stay with an extra bed: locked with the night at booking, else read off
	the rate card (an OTA's total, a booking from before it was kept). 0 when
	there is no bed or it costs nothing. Never changes the night's total."""
	if int(reservation.get("extra_beds") or 0) < 1 or getattr(reservation, "is_day_use", 0):
		return 0.0
	return extra_guests_part(reservation, date, night_rate)


def extra_guests_part(reservation, date, night_rate) -> float:
	"""The same part of a night's rate, with a bed or without. An agreed or
	typed price that extra guests do not pay on top of covers the whole party: 0."""
	locked = locked_night(reservation, date)
	if not int(reservation.get("extra_guest_on_top") or 0) and (
			float(reservation.get("agreed_rate") or 0) > 0
			or (locked is not None and float(locked.get("hand_price") or 0) > 0)):
		return 0.0
	from kamra.pricing import (
		active_season,
		extra_guests_share,
		own_price_plan,
		room_displayed_rate,
		room_rate_digits,
		small_group_allows_stay,
	)
	part = float(locked.get("extra_guest_rate") or 0) if locked is not None else 0.0
	if not part and night_rate:
		rt = frappe.get_doc("Room Type", reservation.room_type)
		part = float(night_rate) * float(extra_guests_share(
			active_season(reservation.property, date, reservation.room_type,
			              own_price_plan(reservation.get("rate_plan"))),
			rt, reservation.adults, reservation.billable_children(), date,
			room_displayed_rate(reservation.property, night_rate, _nightly_gst(reservation, date)),
			small_group_allows_stay(rt, reservation.check_in_date, reservation.check_out_date)))
	part = round(part, room_rate_digits(reservation.property))
	return part if 0 < part < float(night_rate) else 0.0


def post_room_night(reservation, date, folios=None) -> bool:
	"""Post one night's room (and meal plan) charge, routed by the
	company's billing rules. Skips dates already posted - safe to call
	from both audit and checkout. Pass `folios` (a dict) to batch saves
	across nights; when omitted the touched folios save immediately."""
	date = str(date)
	own_batch = folios is None
	if own_batch:
		folios = {}
	posted = False

	if not _charge_posted(reservation.name, "Room", date):
		room_no = (reservation.room or "").split("-")[-1]
		day_use = _day_use_room_charge(reservation, date)
		if day_use:
			night_rate, gst_rate, du_label = day_use
			desc = (f"Room {room_no} · {reservation.room_type.split('-')[-1]}"
			        f" · {du_label}")
		else:
			night_rate = _nightly_room_rate(reservation, date)
			gst_rate = _nightly_gst(reservation, date)
			desc = (f"Room {room_no} · {reservation.room_type.split('-')[-1]}"
			        + (" · day use" if getattr(reservation, "is_day_use", 0) else ""))
		beds = int(reservation.get("extra_beds") or 0)
		bed_part = _extra_bed_part(reservation, date, night_rate)
		if bed_part and _bed_line_stands(reservation.name, date):
			# the room's line was voided alone: only that one is posted again
			night_rate, bed_part = night_rate - bed_part, 0.0
		elif beds > 0 and not bed_part:  # a bed that costs nothing: a note
			desc += " · extra bed" if beds == 1 else f" · {beds} extra beds"
		_append_charge(folios, reservation, "Room", {
			"posting_date": date,
			"charge_type": "Room",
			"reservation": reservation.name,
			"description": desc,
			"qty": 1,
			"rate": round(night_rate - bed_part, 6),
			"amount": round(night_rate - bed_part, 6),
			"gst_rate": gst_rate,
			"auto_posted": 1,
		})
		posted = True
		bed = None
		if bed_part:
			# still a Room charge: it is room revenue, and whoever pays the room
			# pays it. Its own line, so the guest sees what the bed costs
			label = "Extra bed" if beds == 1 else f"{beds} extra beds"
			line = {
				"posting_date": date,
				"charge_type": "Room",
				"reservation": reservation.name,
				"description": f"{label} · Room {room_no}",
				"qty": 1,
				"rate": bed_part,
				"amount": bed_part,
				"gst_rate": gst_rate,
				"extra_bed": 1,
				"auto_posted": 1,
			}
			name = _append_charge(folios, reservation, "Room", line)
			bed = (name, {**line, "row": folios[name].charges[-1]})
		_post_room_levy(folios, reservation, date, night_rate, bed)

	# Its own charge type, not the shared Misc bucket: dedupe is by type and
	# date, so a sundry the desk had already typed as Misc that day would
	# otherwise make the night's extra-bed charge look posted and skip it.
	over_cap = float(reservation.get("over_capacity_charge") or 0)
	if over_cap > 0 and not _charge_posted(
			reservation.name, "Extra Guests", date):
		guests = int(reservation.get("over_capacity_guests") or 0)
		gst_rate = _nightly_gst(reservation, date)
		from kamra.pricing import extra_net
		reading = booking_reading(reservation, "over_capacity")
		net = round(float(extra_net(
			reservation.property, over_cap, gst_rate, reading)), 6)
		_append_extra(folios, reservation, "Extra Guests", {
			"posting_date": date,
			"charge_type": "Extra Guests",
			"reservation": reservation.name,
			"description": (f"{guests} extra guests by arrangement"
			                if guests else "Extra guests by arrangement"),
			"qty": 1,
			"rate": net,
			"amount": net,
			"gst_rate": gst_rate,
			"auto_posted": 1,
		}, reading)
		posted = True

	if reservation.meal_plan and not _charge_posted(
			reservation.name, "Meal Plan", date):
		mp = frappe.get_doc("Meal Plan", reservation.meal_plan)
		locked = locked_night(reservation, date)
		reading = booking_reading(reservation)
		if locked is not None:
			meal_amount = float(locked.meal_amount or 0)
			meal_split = locked.get("meal_tax_split")
		else:
			from kamra.pricing import meal_night_net
			from kamra.tax_split import meal_split as split_of
			meal_split = split_of(reservation.property, mp)
			meal_amount = round(float(meal_night_net(
				reservation.property, mp, *reservation.meal_party(), reading)), 6)
		if meal_amount:
			from kamra.tax_split import meal_rate
			_append_extra(folios, reservation, "Meal Plan", {
				"posting_date": date,
				"charge_type": "Meal Plan",
				"reservation": reservation.name,
				"description": f"{mp.label or mp.code} × " + (
					f"{eats} guest(s)" if (eats := int(reservation.get("meal_guests") or 0)) > 0
					else f"{reservation.adults} adult(s)"),
				"qty": 1,
				"rate": meal_amount,
				"amount": meal_amount,
				"gst_rate": float(meal_rate(reservation.property, meal_split)),
				"tax_split": meal_split or None,
				"auto_posted": 1,
			}, reading)

	if own_batch:
		save_folios(folios)
	return posted


def _post_room_levy(folios, reservation, date, night_rate, bed=None):
	"""The property's per-night levy on the room rate (municipality fee,
	city / tourism tax) - its own line so the invoice shows it and the
	ledger books it apart from room revenue. `bed` is (folio, line) of the
	night's extra bed: a % levy then has a line for the room and one for the
	bed, which together are the levy on the whole night."""
	from frappe.utils import date_diff

	from kamra.ledger import calc_digits
	from kamra.pricing import fixed_levy_night, levy_digits, levy_is_percent, levy_people
	if reservation.get("levy_exempt"):
		return  # quoted without it, a % levy as much as a fixed one
	prop = frappe.get_cached_doc("Property", reservation.property)
	label = prop.get("room_levy_label") or "Room levy"
	if levy_is_percent(prop):
		pct = float(prop.get("room_levy_percent") or 0)
		if not pct or not night_rate:
			return
		# the currency's own decimals, unless the levy is inside the displayed
		# price: then it has to add back to that price exactly
		levy = round(float(night_rate) * pct / 100, levy_digits(reservation.property))
		desc = f"{label} {pct:g}%"
	else:
		cap = int(prop.get("room_levy_max_nights") or 0)
		if cap > 0 and date_diff(date, reservation.check_in_date) >= cap:
			return  # past the nights the city taxes
		children = reservation.billable_children()  # as the quote counts them
		free = reservation.levy_free_children()  # over the exempt age only
		levy = round(float(fixed_levy_night(
			prop, reservation.adults, children, False, reservation.room_type, free)),
			calc_digits(reservation.property))
		desc = label
		if prop.get("room_levy_basis") == "Per person per night":
			desc = f"{label} × {levy_people(prop, reservation.adults, children, free)}"
	if not levy or _charge_posted(reservation.name, "Room Levy", date):
		return
	on_bed = 0.0
	if bed and levy_is_percent(prop):
		places = levy_digits(reservation.property)
		on_room = round((float(night_rate) - bed[1]["amount"]) * pct / 100, places)
		levy, on_bed = on_room, round(levy - on_room, places)
	line = {
		"posting_date": date,
		"charge_type": "Room Levy",
		"reservation": reservation.name,
		"description": desc,
		"qty": 1,
		"rate": levy,
		"amount": levy,
		"gst_rate": _nightly_gst(reservation, date)
		            if int(prop.get("room_levy_taxable") if prop.get("room_levy_taxable") is not None else 1)
		            else 0,
		"auto_posted": 1,
	}
	if levy:
		_append_charge(folios, reservation, "Room Levy", line)
	if on_bed:
		name, charge = bed
		link = frappe.generate_hash(length=12)
		to = _append_charge(folios, reservation, "Room Levy", {
			**line, "description": f"{desc} · {charge['description']}"[:140],
			"rate": on_bed, "amount": on_bed, "extra_bed": 1, "levy_link": link})
		if to == name:  # on one bill they are voided and moved together
			folios[to].charges[-1].levy_link = link
			charge["row"].levy_link = link
			# read as pairs: the room, its levy, the bed, its levy
			rows = folios[to].charges
			rows.remove(charge["row"])
			rows.insert(len(rows) - 1, charge["row"])
			for i, row in enumerate(rows, start=1):
				row.idx = i
		else:
			folios[to].charges[-1].levy_link = None


def posted_levy_lines(reservation_name: str) -> list:
	"""The stay's Room Levy lines still standing: [{folio, row, amount, status}]."""
	return frappe.db.sql(
		"""
		SELECT fc.parent AS folio, fc.name AS row, fc.amount, f.status
		FROM `tabFolio Charge` fc
		JOIN `tabFolio` f ON fc.parent = f.name
		WHERE fc.charge_type = 'Room Levy' AND """ + NOT_VOIDED + """
		  AND (fc.reservation = %(res)s
		       OR (IFNULL(fc.reservation, '') = '' AND f.reservation = %(res)s))
		""", {"res": reservation_name}, as_dict=True)


def post_missing_levy(reservation) -> int:
	"""Post the levy on every night and extra already charged without one (the
	stay was exempt when it was billed and no longer is). Call with the stay's
	`levy_exempt` already off. Returns the lines posted."""
	folios: dict = {}
	before = len(posted_levy_lines(reservation.name))
	for night, n in charged_nights(reservation.name).items():
		if not n["levy_base"]:
			_post_room_levy(folios, reservation, night, n["base"])
	save_folios(folios)
	_post_missing_extra_levies(reservation)
	return len(posted_levy_lines(reservation.name)) - before


def _post_missing_extra_levies(reservation):
	"""The levy of each extra billed while the stay was exempt (levy_line left
	its key and no levy line). One on an invoiced folio stays as invoiced."""
	from kamra.pricing import levy_is_taxed
	rows = frappe.db.sql(
		"""
		SELECT fc.parent, fc.name FROM `tabFolio Charge` fc
		JOIN `tabFolio` f ON fc.parent = f.name
		WHERE IFNULL(fc.levy_link, '') != '' AND fc.charge_type != 'Room Levy'
		  AND IFNULL(fc.extra_bed, 0) = 0  -- post_missing_levy has the whole night's
		  AND f.status != 'Closed' AND """ + NOT_VOIDED + """
		  AND (fc.reservation = %(res)s
		       OR (IFNULL(fc.reservation, '') = '' AND f.reservation = %(res)s))
		""", {"res": reservation.name})
	folios: dict = {}
	for parent, name in rows:
		folio = folios.get(parent) or frappe.get_doc("Folio", parent)
		row = next((c for c in _live_lines(folio) if c.name == name), None)
		if not row or row.charge_type in _NO_LEVY + _LEVY_FREE \
				or levy_partners(folio, row):
			continue
		line = {"posting_date": row.posting_date, "reservation": row.reservation,
		        "description": row.description, "amount": row.amount,
		        "gst_rate": row.gst_rate if levy_is_taxed(folio.property) else 0,
		        "auto_posted": row.auto_posted}
		# no exempt check: the stay is saved after this
		levy = levy_line(folio.property, {**line, "reservation": None},
		                 _finer_than_money(folio.property, row.amount))
		if levy:
			folio.append("charges", {**levy, "reservation": row.reservation,
			                         "levy_link": row.levy_link})
			folios[parent] = folio
	save_folios(folios)


# A posted night is never re-priced in place: a later rate change reaches it
# only through these lines (kamra.settings "charged_night_rate_change"),
# dated the business date, with the night they belong to in stay_date.
RATE_ADJUSTMENT = "Rate Adjustment"


def charged_nights(reservation_name: str, digits: int = 2) -> dict:
	"""What the folios hold for each night of the stay already charged: the
	room line(s) posted for the night plus every rate adjustment made to it
	since, and the night's levy with the changes made to that. {night: {base,
	tax, gst_rate, levy_base, levy_tax, folio, levy_bills}} - folio is where
	the night's room line went, levy_bills what each bill holds of its levy as
	(folio, levy, tax), the bill holding the most first."""
	rows = frappe.db.sql(
		"""
		SELECT IF(fc.charge_type IN (%(adj)s, 'Room Levy') AND fc.stay_date IS NOT NULL,
		          fc.stay_date, fc.posting_date) AS night,
		       fc.charge_type, fc.amount, fc.gst_rate, fc.parent
		FROM `tabFolio Charge` fc
		JOIN `tabFolio` f ON fc.parent = f.name
		WHERE (fc.reservation = %(res)s
		       OR (IFNULL(fc.reservation, '') = '' AND f.reservation = %(res)s))
		  AND """ + NOT_VOIDED + """
		  AND (fc.charge_type = 'Room'
		       OR (fc.charge_type = 'Room Levy'
		           AND (IFNULL(fc.levy_link, '') = '' OR fc.extra_bed = 1))
		       OR (fc.charge_type = %(adj)s AND fc.stay_date IS NOT NULL))
		ORDER BY fc.charge_type = 'Room' DESC, fc.amount DESC
		""", {"res": reservation_name, "adj": RATE_ADJUSTMENT}, as_dict=True)
	out: dict = {}
	levy_on: dict = {}  # {night: {folio: [levy it holds, the tax on it]}}
	for r in rows:
		key = str(r.night)
		amount = float(r.amount or 0)
		tax = amount * float(r.gst_rate or 0) / 100
		if r.charge_type == "Room Levy":
			if key in out:
				out[key]["levy_base"] += amount
				out[key]["levy_tax"] += tax
				held = levy_on.setdefault(key, {}).setdefault(r.parent, [0.0, 0.0])
				held[0] += amount
				held[1] += tax
			continue  # a levy with no room line is not a charged night
		n = out.setdefault(key, {"base": 0.0, "tax": 0.0, "levy_base": 0.0,
		                         "levy_tax": 0.0, "folio": r.parent,
		                         "levy_bills": []})
		n["base"] += amount
		n["tax"] += tax
	for key, bills in levy_on.items():
		out[key]["levy_bills"] = sorted(
			((folio, *held) for folio, held in bills.items()), key=lambda b: -b[1])
	for n in out.values():
		n["base"] = round(n["base"], digits)
		n["gst_rate"] = round(n["tax"] / n["base"] * 100, 2) if n["base"] else 0.0
	return out


def voided_levy_nights(reservation_name: str) -> set:
	"""The nights of the stay with a voided room levy line (a waiver)."""
	return {str(r[0]) for r in frappe.db.sql(
		"""
		SELECT IFNULL(fc.stay_date, fc.posting_date) FROM `tabFolio Charge` fc
		JOIN `tabFolio` f ON fc.parent = f.name
		WHERE fc.charge_type = 'Room Levy'
		  AND (IFNULL(fc.levy_link, '') = '' OR fc.extra_bed = 1)
		  AND EXISTS (SELECT 1 FROM `tabFolio Charge` v
		              WHERE v.parent = fc.parent AND v.reversal_of = fc.name)
		  AND (fc.reservation = %(res)s
		       OR (IFNULL(fc.reservation, '') = '' AND f.reservation = %(res)s))
		""", {"res": reservation_name})}


def post_rate_lines(reservation, lines: list) -> None:
	"""Post rate-change / rate-correction lines (from
	Reservation.hold_charged_nights) on the folio each night went to, dated
	the business date. Posted lines are never edited or deleted; a night
	whose folio has since been invoiced takes its line on the open folio. A
	line is a Rate Adjustment unless it says otherwise (the night's levy)."""
	from kamra.business_date import get_business_date
	day = get_business_date(reservation.property)
	folios: dict = {}
	for line in lines:
		name = line["folio"]
		charge_type = line.get("charge_type") or RATE_ADJUSTMENT
		if not name or frappe.db.get_value("Folio", name, "status") == "Closed":
			name = target_folio(reservation, charge_type)
		if name not in folios:
			folios[name] = frappe.get_doc("Folio", name)
		folios[name].append("charges", {
			"posting_date": day,
			"stay_date": line["night"],
			"charge_type": charge_type,
			"reservation": reservation.name,
			"description": line["description"],
			"qty": 1,
			"rate": line["amount"],
			"amount": line["amount"],
			"gst_rate": line["gst_rate"],
			"auto_posted": 1,
		})
	save_folios(folios)


def save_folios(folios: dict):
	"""Save each touched folio and post its new lines to the ledger."""
	from kamra.ledger import save_folio
	for doc in folios.values():
		_recalculate(doc)
		save_folio(doc)


def carried_forward_until(reservation_name: str):
	"""For a stay that was in house at go-live: the business date its
	opening balance was posted. Nights before it were billed by the old
	system and are inside that balance. None for every other stay."""
	cutoff = frappe.db.sql(
		"""
		SELECT MAX(fc.posting_date) FROM `tabFolio Charge` fc
		JOIN `tabFolio` f ON fc.parent = f.name
		WHERE fc.charge_type = 'Opening Balance' AND f.folio_type = 'Guest'
		  AND (fc.reservation = %(res)s
		       OR (IFNULL(fc.reservation, '') = '' AND f.reservation = %(res)s))
		""", {"res": reservation_name})[0][0]
	return getdate(cutoff) if cutoff else None


def post_remaining_nights(reservation, folios=None) -> int:
	"""At checkout: make sure every night of the stay is on its folio(s) -
	from go-live on, for a stay carried forward from the old system. Given a
	ProjectedFolios the nights are priced onto it and nothing is written."""
	dry = isinstance(folios, ProjectedFolios)
	if not dry:
		open_folio(reservation)  # guest folio always exists after checkout
		folios = {}
	posted = 0
	date = getdate(reservation.check_in_date)
	cutoff = carried_forward_until(reservation.name)
	if cutoff and cutoff > date:
		date = cutoff
	end = getdate(reservation.check_out_date)
	if getattr(reservation, "is_day_use", 0) and end == date:
		end = getdate(add_days(date, 1))  # day-use bills its one date
	while date < end:
		if post_room_night(reservation, date, folios):
			posted += 1
		date = getdate(add_days(date, 1))
	if not dry:
		save_folios(folios)
	return posted


class ProjectedFolios(dict):
	"""`folios` for pricing nights without writing: the guest's lines land on
	a loaded copy of their folio, what a company or group pays on a scratch
	folio nobody reads, and nothing is saved."""

	def __init__(self, guest: str):
		super().__init__()
		self.guest = guest

	def __eq__(self, other):
		return dict.__eq__(self, other) and getattr(other, "guest", None) == self.guest

	__hash__ = None  # a dict: never hashable

	def route(self, reservation, charge_type, is_alcohol=0) -> str:
		if _payer(reservation, charge_type, is_alcohol) is None:
			return self.guest
		if "" not in self:
			self[""] = frappe.new_doc("Folio")
		return ""


def project_remaining_nights(reservation) -> dict | None:
	"""post_remaining_nights as a read: {guest folio: its loaded doc with the
	nights check-out would post on it, totalled as its save would leave it}
	({} when none land there). None when getting there takes a write first -
	no guest folio yet, a booked add-on or pet charge still to post (open_folio
	does those) - and the caller posts and rolls back instead."""
	from kamra.tax_exempt import _rerate
	guest = frappe.db.get_value(
		"Folio", {"reservation": reservation.name, "folio_type": "Guest"})
	if not guest or any(not a.posted for a in reservation.get("addons") or []):
		return None
	if int(reservation.get("pets") or 0) > 0 and not frappe.db.exists(
			"Folio Charge", {"parent": guest, "charge_type": "Pet Charge",
			                 "auto_posted": 1}):
		return None
	folios = ProjectedFolios(guest)
	post_remaining_nights(reservation, folios)
	doc = folios.get(guest)
	if doc is None:
		return {}
	new = [c for c in doc.charges if not c.name]
	if doc.status == "Closed" and new:
		# the save would refuse it (Folio.guard_closed)
		frappe.throw(f"Folio {guest} is closed.")
	# what Folio.validate does to new lines (tax_exempt.bill_new_lines)
	exempt = bool(int(doc.get("tax_exempt") or 0))
	for c in new:
		_rerate(c, exempt)
	_recalculate(doc)
	return {guest: doc}


def split_folio(reservation: str, folio_type: str = "Extra") -> str:
	"""Open an additional folio for a stay (Extra or Company) so charges
	can be routed/split - e.g. 70/30 corporate vs personal.

	If an empty folio of this type already exists, reuse it rather than
	piling up blank duplicates - you only ever need one unused split open."""
	res = frappe.get_doc("Reservation", reservation)
	for f in frappe.get_all(
		"Folio",
		filters={"reservation": reservation, "folio_type": folio_type,
		         "status": "Open"},
		fields=["name", "grand_total", "payments_total"],
	):
		if not f.grand_total and not f.payments_total:
			return f.name
	folio = frappe.get_doc({
		"doctype": "Folio",
		"property": res.property,
		"reservation": res.name,
		"guest": res.guest,
		"folio_type": folio_type,
		"status": "Open",
		"opened_on": now_datetime(),
	})
	_recalculate(folio)
	folio.insert(ignore_permissions=True)
	return folio.name


def transfer_charge(from_folio: str, charge_row: str, to_folio: str):
	"""Move one charge line between two open folios of the same stay."""
	transfer_charges(from_folio, [charge_row], to_folio)


def _folio_group(folio) -> str | None:
	return folio.get("group_booking") or frappe.db.get_value(
		"Reservation", folio.reservation, "group_booking")


def _assert_same_stay(src, dst):
	"""Charges may move within a stay, or within a group - company pays
	some rooms' charges on the master, guests settle the rest."""
	if src.reservation == dst.reservation:
		return
	sg, dg = _folio_group(src), _folio_group(dst)
	if sg and sg == dg:
		return
	frappe.throw("Folios belong to different stays.")


def transfer_charges(from_folio: str, charge_rows: list, to_folio: str):
	"""Move several charge lines at once - one save per folio, so a
	corporate re-bill of a whole stay is a single operation."""
	src = frappe.get_doc("Folio", from_folio)
	dst = frappe.get_doc("Folio", to_folio)
	_assert_same_stay(src, dst)
	move_charges(src, dst, charge_rows)


def move_charges(src, dst, charge_rows: list, reservation: str | None = None,
                 key: str | None = None, with_payments: set | None = None):
	"""Take charge lines off one open folio and put them on another, ledger
	and all. Callers decide whose bill a line may move to: transfer_charges
	keeps it within a stay or group, pos.move_room_bill to the right room.
	`reservation` re-points the lines at another stay. `with_payments` are
	payment rows that just made the same move: their card surcharges may go,
	and stay tied to them."""
	if "Closed" in (src.status, dst.status):
		frappe.throw("Both folios must be open to transfer charges.")
	from kamra.card_surcharge import KEY_PREFIX, refuse_loose
	from kamra.ledger import ledger_charges, reverse_ledger_for_charge
	paid_by = {KEY_PREFIX + p for p in with_payments or ()}
	moved = []
	voided = voided_rows(src)
	# an extra and its levy stay on one bill
	charge_rows = with_levy_partners(src, charge_rows)
	for charge_row in charge_rows:
		row = next((c for c in src.charges if c.name == charge_row), None)
		if not row:
			frappe.throw(f"Charge {charge_row} not found on {src.name}.")
		if row.get("reversal_of") or voided.get(row.name):
			frappe.throw("A voided line and its reversal stay on the folio they were posted to.")
		goes_with_payment = row.get("idempotency_key") in paid_by
		if not goes_with_payment:
			refuse_loose(row)
		if row.get("is_alcohol") and dst.folio_type in ("Company", "Group"):
			frappe.throw("Alcohol cannot be billed to a company folio.")
		dst.append("charges", {
			"posting_date": row.posting_date,
			"stay_date": row.get("stay_date"),
			"charge_type": row.charge_type,
			"reservation": reservation or row.get("reservation"),
			"description": row.description,
			"qty": row.qty,
			"rate": row.rate,
			"amount": row.amount,
			"gst_rate": row.gst_rate,
			"tax_split": row.get("tax_split"),
			# moved onto a taxed bill, a line billed 0% for an exemption is taxed again
			"tax_exempted_rate": row.get("tax_exempted_rate"),
			"auto_posted": row.auto_posted,
			"is_alcohol": row.get("is_alcohol"),
			# the line keeps the codes it was posted with
			"transaction_code": row.get("transaction_code"),
			"gl_code": row.get("gl_code"),
			"idempotency_key": row.idempotency_key if goes_with_payment else key,
			"levy_link": row.get("levy_link"),
			"extra_bed": row.get("extra_bed"),
		})
		moved.append(dst.charges[-1])
		src.charges.remove(row)
		# the line leaves this folio's ledger and joins the target's
		reverse_ledger_for_charge(src.property, src.name, row.name,
		                          f"to {dst.name}", prefix="TRANSFER")
	_recalculate(src)
	_recalculate(dst)
	src.save(ignore_permissions=True)
	dst.save(ignore_permissions=True)
	ledger_charges(dst, moved)
	return moved


def split_charge(from_folio: str, charge_row: str, to_folio: str,
                 percent: float | None = None,
                 amount: float | None = None, credit: bool = False) -> dict:
	"""Split one charge line between two open folios of the same stay -
	the 70/30 corporate deal, the shared room, the disputed minibar.
	Give either a percent (of the line) or an absolute amount to move.
	An extra and its levy line are split together in the same proportion.
	Conservation is exact: source keeps base − part, target gets part.
	credit=True splits an allowance line instead (both parts stay
	negative); only the server does that, following the charges it wrote
	down."""
	doc = frappe.get_doc("Folio", from_folio)
	row = next((c for c in doc.charges if c.name == charge_row), None)
	if row and _charge_of(doc, row).name != row.name:
		frappe.throw(frappe._("Split the charge this levy belongs to: its levy "
		                      "goes with it."))
	if row:
		from kamra.card_surcharge import refuse_loose
		refuse_loose(row)
	levies = levy_partners(doc, row) if row else []
	if not levies:
		return _split_line(from_folio, charge_row, to_folio, percent, amount, credit)
	# the part that leaves is a pair of its own
	link = frappe.generate_hash(length=12)
	out = _split_line(from_folio, row.name, to_folio, percent, amount, credit, link)
	moved, kept = Decimal(str(out["moved"])), Decimal(str(out["kept"]))
	for levy in levies:
		base = Decimal(str(levy.amount))
		six = _finer_than_money(doc.property, levy.amount)
		from kamra.ledger import calc_digits
		step = Decimal(1).scaleb(-(6 if six else calc_digits(doc.property)))
		if base <= step:
			continue  # too small to cut: it stays with the part that is kept
		share = (base * moved / (moved + kept)).quantize(step)
		# each part keeps something, however uneven the split
		part = min(max(share, step), base - step)
		_split_line(from_folio, levy.name, to_folio, None, float(part), False, link,
		            places=step)
	return out


def _split_line(from_folio: str, charge_row: str, to_folio: str,
                percent=None, amount=None, credit: bool = False,
                link: str | None = None,
                places: Decimal | None = None) -> dict:
	"""Cut one line (see split_charge); `link` keys the part that leaves."""
	src = frappe.get_doc("Folio", from_folio)
	dst = frappe.get_doc("Folio", to_folio)
	if from_folio == to_folio:
		frappe.throw("Pick a different folio to split into.")
	_assert_same_stay(src, dst)
	if "Closed" in (src.status, dst.status):
		frappe.throw("Both folios must be open to split charges.")
	row = next((c for c in src.charges if c.name == charge_row), None)
	if not row:
		frappe.throw(f"Charge {charge_row} not found on {from_folio}.")
	if row.get("reversal_of") or voided_rows(src).get(row.name):
		frappe.throw("A voided line and its reversal can't be split.")
	base = Decimal(str(row.amount or 0))
	sign = -1 if credit else 1
	base *= sign  # work on the line's size; the sign goes back on below
	if base <= 0 or (credit and row.charge_type != "Allowance"):
		frappe.throw("Only positive charge lines can be split.")
	if places is None:
		from kamra.ledger import calc_digits
		places = Decimal(1).scaleb(-calc_digits(src.property))
	if percent:
		part = (base * Decimal(str(percent)) / 100).quantize(places)
	elif amount:
		part = abs(Decimal(str(amount))).quantize(places)
	else:
		frappe.throw("Give a percent or an amount to split off.")
	if part <= 0 or part >= base:
		from kamra.localization import money_text
		frappe.throw(f"Split must be between 0 and {money_text(src.property, base)} (exclusive).")
	if row.get("is_alcohol") and dst.folio_type in ("Company", "Group"):
		frappe.throw("Alcohol cannot be billed to a company folio.")

	remainder = (base - part) * sign
	part *= sign
	row.amount = float(remainder)
	row.rate = float(remainder)
	row.qty = 1
	dst.append("charges", {
		"posting_date": row.posting_date,
		"stay_date": row.get("stay_date"),
		"charge_type": row.charge_type,
		"reservation": row.get("reservation"),
		"description": f"{row.description} · split",
		"allowance_serial": row.get("allowance_serial"),
		"qty": 1,
		"rate": float(part),
		"amount": float(part),
		"gst_rate": row.gst_rate,
		"tax_split": row.get("tax_split"),
		"tax_exempted_rate": row.get("tax_exempted_rate"),
		"auto_posted": row.auto_posted,
		"is_alcohol": row.get("is_alcohol"),
		"transaction_code": row.get("transaction_code"),
		"gl_code": row.get("gl_code"),
		"levy_link": link or row.get("levy_link"),
		"extra_bed": row.get("extra_bed"),
	})
	part_row = dst.charges[-1]
	_recalculate(src)
	_recalculate(dst)
	src.save(ignore_permissions=True)
	dst.save(ignore_permissions=True)
	# the split-off part (with its tax) leaves the source line's ledger and
	# is posted on the target's
	from kamra.ledger import ledger_charges, reverse_ledger_for_charge
	reverse_ledger_for_charge(src.property, src.name, row.name,
	                          f"to {dst.name}", amount=float(part_row.total or 0),
	                          prefix="SPLIT")
	ledger_charges(dst, [part_row])
	return {"kept": float(remainder), "moved": float(part)}


def open_guest_bills(reservation: str, names: list | None = None) -> list[dict]:
	"""A separate bill for each guest sharing the room. The main guest keeps
	the stay's Guest folio; everyone else gets an Extra folio made out to
	them (bill_to_name), so each bill is invoiced in that guest's name.
	`names` defaults to the stay's other occupants. Asking twice for the
	same name returns the bill that is already open."""
	res = frappe.get_doc("Reservation", reservation)
	if res.status != "Checked In":
		frappe.throw(frappe._("Separate bills open once the guests are checked in."))
	main = (res.guest_name or "").strip().lower()
	if names is None:
		names = [o.full_name for o in res.get("occupants") or []]
	wanted = []
	for n in names:
		n = (n or "").strip()
		if n and n.lower() != main and n.lower() not in {w.lower() for w in wanted}:
			wanted.append(n)
	if not wanted:
		frappe.throw(frappe._("Add the other guests' names to the stay first."))
	out = []
	for n in wanted:
		existing = frappe.db.get_value(
			"Folio", {"reservation": res.name, "folio_type": "Extra",
			          "status": "Open", "bill_to_name": n})
		if not existing:
			folio = frappe.get_doc({
				"doctype": "Folio", "property": res.property,
				"reservation": res.name, "guest": res.guest,
				"folio_type": "Extra", "bill_to_name": n[:140],
				"status": "Open", "opened_on": now_datetime(),
			})
			_recalculate(folio)
			folio.insert(ignore_permissions=True)
			existing = folio.name
		out.append({"folio": existing, "name": n})
	return out


def share_charges(from_folio: str, charge_rows: list, to_folios: list,
                  shares: list | None = None) -> dict:
	"""Share charge lines (the room nights, usually) between the guests'
	bills: each line is cut into one part per target bill, evenly by
	default or by `shares` (a percent per target), and the source bill
	keeps the rest, rounding included. Every cut goes through split_charge,
	so each part keeps its line's tax rate and its own ledger legs."""
	to_folios = [f for f in to_folios if f and f != from_folio]
	if not to_folios or len(set(to_folios)) != len(to_folios):
		frappe.throw(frappe._("Pick the other guests' bills to share with."))
	# a line listed twice would be cut twice: more than its share leaves
	charge_rows = list(dict.fromkeys(charge_rows or []))
	if not charge_rows:
		frappe.throw(frappe._("Pick the charges to share."))
	if shares:
		shares = [Decimal(str(x)) for x in shares]
		if len(shares) != len(to_folios) or any(x <= 0 for x in shares) \
				or sum(shares) >= 100:
			frappe.throw(frappe._("Give each other bill a share above 0%; "
			                      "together under 100%."))
	else:
		shares = [Decimal(100) / (len(to_folios) + 1)] * len(to_folios)
	src = frappe.get_doc("Folio", from_folio)
	# an extra and its levy are shared as one: splitting the charge cuts both
	by_name = {c.name: c for c in src.charges}
	charge_rows = list(dict.fromkeys(
		_charge_of(src, by_name[r]).name if r in by_name else r for r in charge_rows))
	bases = {c.name: Decimal(str(c.amount or 0)) for c in src.charges}
	moved = Decimal(0)
	for row in charge_rows:
		if row not in bases:
			frappe.throw(frappe._("Charge {0} is not on {1}.").format(row, from_folio))
		if bases[row] <= 0:
			frappe.throw(frappe._("Only charges above zero can be shared."))
		left = bases[row]
		for target, pct in zip(to_folios, shares):
			from kamra.ledger import calc_digits
			digits = calc_digits(src.property)
			part = (bases[row] * pct / 100).quantize(Decimal(1).scaleb(-digits))
			# a line too small to cut for everyone (0.02 three ways): skip
			# the parts that would round to nothing or take all of it
			if 0 < part < left:
				split_charge(from_folio, row, target, amount=float(part))
				moved += part
				left -= part
	return {"lines": len(charge_rows), "moved": float(moved)}


def percent_fee(reservation, pct: float) -> float:
	"""₹ for a cancellation band expressed as a percentage of the stay.

	A tiered policy says "half back between three and seven days", which is
	neither one night nor the whole stay, so it cannot be said with a fee
	basis. Pre-tax; GST rides on the folio line.
	"""
	from kamra.ledger import calc_digits
	return round(float(reservation.amount_before_tax or 0)
	             * float(pct) / 100.0, calc_digits(reservation.property))


def policy_fee(reservation, basis: str, pct: float | None = None) -> float:
	"""₹ for a cancellation/no-show fee basis: 'First Night' or
	'Full Stay' (pre-tax; GST rides on the folio line).

	`pct` defers to percent_fee(), so a caller holding a tiered band can use
	the one entry point the posting path already calls.
	"""
	if pct is not None:
		return percent_fee(reservation, pct)
	if basis == "First Night":
		return float(_nightly_room_rate(reservation,
		                                reservation.check_in_date))
	if basis == "Full Stay":
		return float(reservation.amount_before_tax or 0)
	return 0.0


def post_policy_fee(reservation, basis: str, label: str,
                    pct: float | None = None,
                    posting_date: str | None = None,
                    charge_type: str = "Misc") -> float:
	"""Open the guest folio and post a policy fee (no-show / late
	cancellation). Returns the pre-tax amount posted.

	`pct` posts that percentage of the stay, for a tiered policy.
	`posting_date` is the business day the fee belongs to: the night audit
	passes the date it is closing; left out (a cancellation at the desk) it
	is the property's current business date - never the calendar, which
	runs a day ahead between midnight and the audit."""
	amount = policy_fee(reservation, basis, pct=pct)
	if amount <= 0:
		return 0.0
	folio = frappe.get_doc("Folio", open_folio(reservation))
	if folio.status == "Closed":
		return 0.0
	already = any(c.description == label for c in folio.charges)
	if already:
		return 0.0
	if not posting_date:
		from kamra.business_date import get_business_date
		posting_date = get_business_date(reservation.property)
	folio.append("charges", {
		"posting_date": str(posting_date),
		"charge_type": charge_type,
		"reservation": reservation.name,
		"description": label,
		"qty": 1,
		"rate": amount,
		"amount": amount,
		"gst_rate": _room_gst(reservation),
		"auto_posted": 1,
	})
	_recalculate(folio)
	from kamra.ledger import save_folio, transfer_advances_to_guest
	save_folio(folio)
	# the advance now pays the fee: it leaves the Deposit ledger (money held
	# for an arrival) for the Guest ledger, as at check-in. Left behind, a
	# no-show's advance showed as still held while its folio read settled.
	transfer_advances_to_guest(reservation.name, business_date=str(posting_date))
	return amount


def close_folio(folio_name: str) -> str:
	"""Close the folio and assign the GST invoice number.

	A folio closes only when it is settled: what the guest owes is paid, what
	the company owes has moved to the city ledger (transfer_to_city_ledger
	zeroes it with a Company Credit payment), and nothing is owed back.
	Closing with money on it was how a guest left owing."""
	folio = frappe.get_doc("Folio", folio_name)
	if folio.status == "Closed":
		return folio.invoice_number
	_recalculate(folio)
	balance = float(folio.balance or 0)
	from kamra.ledger import settle_tolerance
	if abs(balance) > settle_tolerance(folio.property):
		from kamra.localization import amount_digits, pack_for
		symbol = pack_for(folio.property).locale(
			frappe.get_cached_doc("Property", folio.property)).get(
			"currency_symbol", "")
		digits = amount_digits(folio.property, balance)
		if balance > 0:
			frappe.throw(frappe._(
				"Cannot close the folio: {0}{1:,.{digits}f} is still owed. Collect "
				"payment, or move the company's share to the city ledger, "
				"first.").format(symbol, balance, digits=digits))
		frappe.throw(frappe._(
			"Cannot close the folio: {0}{1:,.{digits}f} is owed back to the guest. "
			"Issue the refund first.").format(symbol, -balance, digits=digits))
	from kamra.deposit import kept_on
	kept = kept_on(folio.name)
	if kept:
		from kamra.checkout import group_bill_text
		frappe.throw(frappe._(
			"Cannot close the folio: a security deposit of {0} is still held on it. "
			"Refund it, keep it for damage, or move it to the room's bill first.").format(
			group_bill_text(folio.property, kept)))
	from frappe.model.naming import make_autoname

	# decided before it closes, and kept: nothing that happens to the stay
	# later may rename an issued invoice
	company = invoice_company(folio)
	folio.billed_to_guest = int(company is None)
	folio.billed_company = company
	folio.status = "Closed"
	folio.closed_on = now_datetime()
	# one series per property: each GSTIN must have its own unique
	# invoice series, and GST caps invoice numbers at 16 chars - a short
	# initials code keeps INV-KDP-26-00001 inside the limit
	code = "".join(w[0] for w in folio.property.split())[:3].upper()
	folio.invoice_number = make_autoname(f"INV-{code}-.YY.-.#####")
	_recalculate(folio)
	folio.save(ignore_permissions=True)
	# a company bill moved to the city ledger at checkout, before it had a
	# number: the account's bill takes the invoice number now
	frappe.db.set_value("City Ledger Entry", {
		"folio": folio.name, "kind": "Invoice", "invoice_number": ("is", "not set")},
		"invoice_number", folio.invoice_number)
	# statutory e-invoicing (ZATCA in Saudi Arabia) - the pack decides
	from kamra import localization as loc
	loc.emit_fiscal_event(
		loc.pack_for(folio.property), "invoice_issued", "Folio", folio.name,
		property=folio.property, reference=folio.invoice_number,
		department="Front Office")
	return folio.invoice_number


def _business_date(property: str) -> str:
	from kamra.business_date import get_business_date
	return str(get_business_date(property))


def post_allowance(folio_name: str, amount: float, reason: str,
                   gst_rate: float = 0, approver: str | None = None,
                   requested_by: str | None = None,
                   serial: str | None = None) -> str:
	"""A negative adjustment against a specific folio - the hotel writes off
	part of a charge (service recovery, dispute) WITHOUT touching the original
	line, so the trail stays honest. GST reverses at the same rate as the
	charge being adjusted."""
	folio = frappe.get_doc("Folio", folio_name)
	if folio.status == "Closed":
		frappe.throw("This folio is settled - pass the allowance on the "
		             "guest's open folio, or cancel the invoice first.")
	amount = abs(float(amount))
	if not amount:
		frappe.throw("Allowance amount is required.")
	if not (reason or "").strip():
		frappe.throw("An allowance needs a reason - it goes on the record.")
	folio.append("charges", {
		# the business date, like every other folio line: the calendar runs a
		# day ahead between midnight and the audit
		"posting_date": _business_date(folio.property),
		"charge_type": "Allowance",
		"description": reason.strip(),
		"allowance_serial": serial,
		"qty": 1,
		"rate": -amount,
		"amount": -amount,
		"gst_rate": float(gst_rate or 0),
	})
	_recalculate(folio)
	from kamra.ledger import save_folio
	save_folio(folio)
	from kamra.localization import money_text
	from kamra.savings import log_action
	log_action("post_allowance", "Folio", folio.name, folio.property,
	           rationale=f"Allowance {money_text(folio.property, amount)} - {reason.strip()}"
	                     + (f" (asked by {requested_by})"
	                        if requested_by and requested_by != frappe.session.user
	                        else ""),
	           approver=approver,
	           after_snapshot={"serial": serial} if serial else None)
	return folio.name


def void_charge(folio_name: str, charge_row: str, reason: str = "",
                record: bool = True, with_payment: bool = False,
                log_reason: str | None = None) -> dict:
	"""Void a wrong charge line on an OPEN folio - the correction path for
	a mis-posted bill (wrong amount, duplicate, wrong guest). The line stays
	on the folio and a line of the opposite sign follows it (same charge
	type and transaction code, the reason and who voided it), posted to the
	ledger like any other line, so the pair nets to zero and the bill keeps
	its trail (OPERA's adjustment). Once the folio is invoiced, use an
	allowance instead. Every void is logged with who and why (`log_reason`:
	the log's fuller wording of the reason)."""
	folio = frappe.get_doc("Folio", folio_name)
	if folio.status == "Closed":
		frappe.throw("This folio is settled - post an allowance to reverse a "
		             "charge, or cancel the invoice first.")
	if not (reason or "").strip():
		frappe.throw("A void needs a reason - it goes on the record.")
	row = next((c for c in folio.charges if c.name == charge_row), None)
	if not row:
		frappe.throw("That charge line is not on this folio.")
	if row.get("reversal_of"):
		frappe.throw("This line reverses a void and can't be voided. Post the "
		             "charge again if it was right.")
	if voided_rows(folio).get(row.name):
		frappe.throw("This line is already voided.")
	if not with_payment:  # only voiding its payment voids a card surcharge
		from kamra.card_surcharge import refuse_loose
		refuse_loose(row)
	levies = [levy.name for levy in levy_partners(folio, row)]
	removed = {"charge_type": row.charge_type, "description": row.description,
	           "amount": row.amount}
	line = {**removed, "row": row.name, "posting_date": row.posting_date,
	        "gst_rate": row.gst_rate, "reservation": row.get("reservation")}
	from kamra.business_date import get_business_date
	from kamra.ledger import _original_charge_entry, code_for_charge_type, record_charge_ledger
	folio.append("charges", {
		"posting_date": get_business_date(folio.property),
		"stay_date": row.get("stay_date"),
		"charge_type": row.charge_type,
		"transaction_code": row.get("transaction_code")
		or code_for_charge_type(row.charge_type),
		"reservation": row.get("reservation"),
		"description": f"VOID: {row.description or row.charge_type} - {reason.strip()}"[:140],
		"allowance_serial": row.get("allowance_serial"),
		"qty": row.qty,
		"rate": -float(row.rate or 0),
		"amount": -float(row.amount or 0),
		"gst_rate": row.gst_rate,
		"tax_split": row.get("tax_split"),
		"auto_posted": row.auto_posted,
		"is_alcohol": row.get("is_alcohol"),
		"reversal_of": row.name,
		"void_reason": reason.strip(),
		"voided_by": frappe.session.user,
		"levy_link": row.get("levy_link"),
		"extra_bed": row.get("extra_bed"),
	})
	_recalculate(folio)
	folio.save(ignore_permissions=True)
	# the reversal line's own ledger entry, linked to the original's; a line
	# that never reached the ledger (posted before it existed) takes none,
	# so the folio and its ledger stay equal
	first = _original_charge_entry(folio.name, row.name)
	if first:
		record_charge_ledger(folio, folio.charges[-1].as_dict(), reversal_of=first.name)
	reversal = folio.charges[-1].name
	for levy in levies:  # an extra's levy goes with it, as one action
		void_charge(folio.name, levy, reason, record=False)
	if levies:
		folio.reload()
	from kamra.webhooks import emit_charge_voided
	emit_charge_voided(folio, line, reason or "")
	from kamra.localization import money_text
	from kamra.savings import log_action
	if record:
		log_action("void_charge", "Folio", folio.name, folio.property,
		           rationale=f"Voided {removed['charge_type']} "
		                     f"{removed['description']} "
		                     f"{money_text(folio.property, removed['amount'])}"
		                     + f" - {log_reason or reason}")
	return {"folio": folio.name, "removed": removed, "reversal": reversal,
	        "balance": folio.balance}


def voided_rows(folio) -> dict:
	"""{voided line: its reversal line} on a loaded folio."""
	return {c.reversal_of: c.name for c in folio.charges if c.get("reversal_of")}


def part_settle(folio_name: str) -> dict:
	"""Interim invoice mid-stay: freeze the fully-paid folio with a real
	invoice number and open a fresh one so the stay keeps running - the
	long-stay pattern (guests settling every N days without checking out).
	The room stays occupied; only the bill closes."""
	from kamra.ledger import calc_digits
	folio = frappe.get_doc("Folio", folio_name)
	if folio.status == "Closed":
		frappe.throw("This folio is already settled.")
	_recalculate(folio)
	if round(folio.balance or 0, calc_digits(folio.property)) != 0:
		frappe.throw("Settle the balance first - an interim invoice needs "
		             "the folio fully paid.")
	if not folio.charges:
		frappe.throw("Nothing to invoice on this folio.")
	invoice = close_folio(folio.name)
	fresh = frappe.get_doc({
		"doctype": "Folio",
		"property": folio.property,
		"reservation": folio.reservation,
		"guest": folio.guest,
		"folio_type": folio.folio_type,
		"status": "Open",
		"opened_on": now_datetime(),
		"group_booking": folio.get("group_booking"),
	})
	_recalculate(fresh)
	fresh.insert(ignore_permissions=True)
	return {"invoice_number": invoice, "closed_folio": folio.name,
	        "new_folio": fresh.name}


def cancel_invoice(folio_name: str, reason: str) -> dict:
	"""Void a generated invoice the auditable way: the number goes to the
	Cancelled Invoice register (finance never loses a bill in the sequence,
	and the old bill stays printable), then the folio reopens so it can be
	corrected and re-closed under a fresh number."""
	folio = frappe.get_doc("Folio", folio_name)
	if folio.status != "Closed" or not folio.invoice_number:
		frappe.throw("Only a settled folio with an invoice can be cancelled.")
	if folio.folio_type == "Account":
		# reopened, an account invoice has no stay to correct it from and
		# nothing would reissue it: the AR way out is a credit note
		frappe.throw("An account invoice can't be cancelled - issue a credit "
		             "note against it instead.")
	if not (reason or "").strip():
		frappe.throw("A cancellation needs a reason - it goes on the record.")
	frappe.get_doc({
		"doctype": "Cancelled Invoice",
		"property": folio.property,
		"folio": folio.name,
		"invoice_number": folio.invoice_number,
		"grand_total": folio.grand_total,
		"cancelled_on": now_datetime(),
		"reason": reason.strip(),
	}).insert(ignore_permissions=True)
	old = folio.invoice_number
	# the company's account stops quoting the cancelled number; the bill
	# takes its new one when the folio closes again
	frappe.db.set_value("City Ledger Entry", {
		"folio": folio.name, "kind": "Invoice", "invoice_number": old},
		"invoice_number", None)
	folio.invoice_number = None
	folio.status = "Open"
	folio.closed_on = None
	frappe.flags.kamra_invoice_cancel = True
	try:
		folio.save(ignore_permissions=True)
	finally:
		frappe.flags.kamra_invoice_cancel = False
	# where the authority forbids cancelling (ZATCA), this issues the
	# credit note that reverses the invoice
	from kamra import localization as loc
	loc.emit_fiscal_event(
		loc.pack_for(folio.property), "invoice_cancelled", "Folio", folio.name,
		property=folio.property, reference=old, department="Front Office",
		invoice_number=old, reason=reason.strip())
	return {"cancelled": old, "folio": folio.name}


def apply_no_show(res, pol, decision, business_date) -> dict:
	"""Mark one stay No Show and apply the property's no-show fee policy
	(`decision` from kamra.no_show.audit_outcome): the fee is posted on
	the business date being closed, or waived for an OTA booking. Used by
	the night audit and by the End of Day "Mark no-show" action, so both
	charge the same way. Returns the audit pack's no-show row."""
	before = res.status
	frappe.db.set_value("Reservation", res.name, "status", "No Show")
	# a direct status write skips the Reservation doc events, so tell the
	# webhook subscribers here
	from kamra.webhooks import emit, reservation_payload
	emit("reservation.modified", res.property,
	     {**reservation_payload(res), "status": "No Show",
	      "changes": {"status": [before, "No Show"]}})
	# and the bell, the live desk screens and the channel push, for the same
	# reason: the room is free again, so OTAs should see it now, not at the
	# hourly push_all_ari
	from kamra.notifications import no_show
	no_show(res)
	from kamra.channel_manager import enqueue_property_push
	from kamra.realtime import notify
	notify(res, "on_update")
	enqueue_property_push(res.property)
	ns = {"reservation": res.name, "guest_name": res.guest_name,
	      "room_type": (res.room_type or "").split("-")[-1],
	      "check_in_date": str(res.check_in_date),
	      "source": res.get("channel") or res.get("source"),
	      "fee": decision.fee, "fee_amount": 0.0,
	      "outcome": "No show - no fee"}
	basis = decision.get("basis") or pol.charge
	if decision.fee == "waived":
		ns["outcome"] = f"No show - fee waived ({decision.reason})"
	elif decision.fee == "charge":
		fee = post_policy_fee(res, basis, f"No-show charge ({basis})",
		                      posting_date=business_date)
		ns["fee_amount"] = float(fee or 0)
		ns["outcome"] = f"No show - {basis.lower()} fee posted"
	elif decision.fee == "keep_first":
		# the first night stays sold: a room night at the booked rate, not a
		# fee; the nights after it are released with the room
		# ponytail: no meal plan or room levy on it, the guest never stayed
		fee = post_policy_fee(res, "First Night", "No show - first night kept",
		                      posting_date=business_date, charge_type="Room")
		ns["fee_amount"] = float(fee or 0)
		ns["outcome"] = "No show - first night kept, other nights voided"
	ns["credit"] = no_show_credit(res.name)
	return ns


NO_SHOW_FORFEIT = "Forfeited advance (no-show)"
CREDIT_ACTIONS = ("Refund", "Keep as forfeited deposit")


def no_show_credit(reservation: str) -> float:
	"""What a No Show's open guest folio holds for the guest after the fee:
	the advance paid beyond it. 0 when the folio is settled, owes, or does
	not exist."""
	from kamra.ledger import calc_digits
	row = frappe.db.get_value(
		"Folio", {"reservation": reservation, "folio_type": "Guest",
		          "status": ("!=", "Closed")}, "balance")
	prop = frappe.db.get_value("Reservation", reservation, "property")
	return round(max(0.0, -float(row or 0)), calc_digits(prop))


def settle_no_show_credit(res, action: str, reason: str, mode: str | None = None,
                          pin: str | None = None) -> dict:
	"""Refund a no-show's credit to the guest, or keep it as a forfeited
	deposit (a charge at the room's tax rate whose total is the credit, so
	the folio settles at zero). Either way the advance first leaves the
	Deposit ledger for the Guest ledger, as post_policy_fee does, so the
	refund or the forfeit charge clears the Guest ledger and nothing is left
	shown as held."""
	from kamra.ledger import calc_digits
	if res.status != "No Show":
		frappe.throw(frappe._("Only a No Show's credit is settled here (this one is {0}).")
		             .format(res.status))
	if action not in CREDIT_ACTIONS:
		frappe.throw(frappe._("Choose Refund or Keep as forfeited deposit."))
	if not (reason or "").strip():
		frappe.throw(frappe._("A reason is required."))
	credit = no_show_credit(res.name)
	if credit <= 0:
		frappe.throw(frappe._("This no-show has no credit on its folio."))
	folio = frappe.db.get_value(
		"Folio", {"reservation": res.name, "folio_type": "Guest",
		          "status": ("!=", "Closed")}, "name")
	from kamra.business_date import get_business_date
	from kamra.ledger import transfer_advances_to_guest
	bd = str(get_business_date(res.property))
	transfer_advances_to_guest(res.name, business_date=bd)
	if action == "Refund":
		from kamra.api import _refund_folio_payment
		_refund_folio_payment(folio, credit, mode or "Cash",
		                      f"No-show credit refund: {reason.strip()}", pin=pin)
	else:
		from kamra.api import _pin_guard, _post_folio_charge
		_pin_guard(folio, pin)
		gst = Decimal(str(_room_gst(res)))
		# pre-tax so that amount + tax is the credit; what rounding leaves
		# (under a cent) is inside close_folio's tolerance
		pre = (Decimal(str(credit)) * 100 / (100 + gst)).quantize(
			Decimal(1).scaleb(-calc_digits(res.property)))
		# the reason stays out of the description: words in it must not
		# re-tax the line (_resolve_charge_gst reads the description)
		_post_folio_charge(folio, "Misc", NO_SHOW_FORFEIT, float(pre),
		                   gst_rate=float(gst), posting_date=bd,
		                   reservation=res.name)
	from kamra.localization import money_text
	from kamra.savings import log_action
	log_action("no_show_credit", "Reservation", res.name, res.property,
	           rationale=f"{res.name} no-show credit {money_text(res.property, credit)}: "
	                     f"{action.lower()} - {reason.strip()[:500]}")
	return {"reservation": res.name, "action": action, "amount": credit,
	        "credit": no_show_credit(res.name)}


def audit_clock(property: str):
	"""When the audit is running, on the property's clock - what a late
	arrival's ETA is compared with. Its own function so tests can pin it."""
	from kamra.no_show import property_now
	return property_now(property)


def run_night_audit(property: str, business_date: str | None = None,
                    acknowledge=None, note: str | None = None,
                    mode: str | None = None) -> dict:
	"""Automated end-of-day: open missing folios, post the night's room
	charges for every in-house guest, flag no-shows. Closes only the
	property's current business date; a retry for a date that already
	closed returns ``already_ran`` instead of posting twice.

	The night audit checklist (kamra.night_audit) runs first:

	mode "manual" (Billing, REST, MCP): refused while a blocking check has
	  items, unless every one is listed in ``acknowledge`` with a ``note``
	  (the reason) - who acknowledged it and when is stored on the run.
	mode "scheduled" (the 15 minute tick): follows the property's
	  na_auto_audit_with_blockers - "Run and report exceptions" closes the
	  day and records the blockers as exceptions; "Hold and alert" leaves
	  the business date and alerts Hotel Admin and Finance.
	mode None (an internal call): never gated; open blockers are recorded
	  as exceptions.

	Every run saves its audit pack (night_audit.build_pack) on the record."""
	# In non-request contexts (the 3 AM scheduler, bench console) frappe.local.lang
	# is unset, which makes Frappe's number/currency formatting raise
	# UnboundLocalError. Default it so the audit runs everywhere.
	if not getattr(frappe.local, "lang", None):
		frappe.local.lang = "en"
	from kamra.business_date import ensure_business_date, get_business_date
	ensure_business_date(property)
	current = get_business_date(property)
	business_date = str(getdate(business_date or current))
	# look the run up per property AND date - a global per-date lookup would
	# make the second property's audit silently no-op every night. Checked
	# before the date guards so a retry after success answers already_ran.
	# an End of Day draft (status Draft) is the wizard's progress for the
	# date, not a closed day
	done = frappe.db.get_value(
		"Night Audit Run",
		{"property": property, "business_date": business_date,
		 "status": ("!=", "Draft")}, "name")
	if done:
		return {"already_ran": True, "audit": done}
	draft_name = frappe.db.get_value(
		"Night Audit Run",
		{"property": property, "business_date": business_date,
		 "status": "Draft"}, "name")
	# The audit only ever closes the property's current business date. A
	# different date would post into a closed day or skip days, and then
	# set the business date to that date + 1.
	if getdate(business_date) != getdate(current):
		frappe.throw(frappe._("Night audit can only close the current business date "
		               "({0}).").format(current))
	# A day can't be closed before it has happened. Without this, repeated
	# clicks rolled the business date into the future and charged in-house
	# guests a room night (and no-shows a fee) per click.
	if getdate(business_date) > getdate(nowdate()):
		frappe.throw(frappe._("Business date {0} is already ahead of today ({1}). "
		               "Night audit for it can run once that day has "
		               "started.").format(business_date, nowdate()))

	# the checklist, as it stands before anything is posted
	from kamra import night_audit as na
	run_at = audit_clock(property)
	# guests still in past their departure, with na_auto_extend on, stay one
	# more night before the checklist and the posting run (so it is posted)
	extended = na.auto_extend_departures(property, business_date)
	checks = na.run_checks(property, business_date, run_at)
	blockers = na.open_blockers(checks)
	acks: list[dict] = []
	if mode == "manual":
		# acknowledged in the End of Day wizard (each with its own reason)
		drafted = {a["key"]: a for a in na.draft_acknowledgements(draft_name)}
		keys = na.parse_keys(acknowledge)
		missing = [c for c in blockers
		           if c["key"] not in keys and c["key"] not in drafted]
		if missing:
			frappe.throw(
				frappe._("Night audit is blocked: {0}. Resolve them, or acknowledge "
				         "each with a reason to run anyway.").format(
					"; ".join(f"{c['title']} ({c['count']})" for c in missing)),
				title=frappe._("Night audit pre-checks"))
		fresh = [c for c in blockers if c["key"] not in drafted]
		if fresh and len((note or "").strip()) < 3:
			frappe.throw(frappe._("Give a reason for acknowledging the blocking "
			                      "checks."))
		acks = [drafted[c["key"]] for c in blockers if c["key"] in drafted] + \
			na.acknowledgement_rows(fresh, keys, (note or "").strip())
	elif mode == "scheduled" and blockers:
		from kamra.settings import get_setting
		if get_setting(property, "na_auto_audit_with_blockers") == na.HOLD_AND_ALERT:
			out = na.hold_and_alert(property, business_date, blockers)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- scheduler job persists the hold alert per property; reviewed as intentional
			return out
		acks = na.acknowledgement_rows(
			blockers, [c["key"] for c in blockers],
			"Scheduled audit: run and reported as exceptions", by="Administrator",
			auto=True)

	log_lines = []
	folios_opened = charges_posted = no_shows = 0
	amount_posted = Decimal(0)
	no_show_rows: list[dict] = []

	in_house = frappe.get_all(
		"Reservation",
		filters={
			"property": property,
			"status": "Checked In",
			"check_in_date": ("<=", business_date),
			"check_out_date": (">", business_date),
		},
		fields=["name"],
	)
	for row in in_house:
		res = frappe.get_doc("Reservation", row.name)
		if not frappe.db.get_value(
				"Folio", {"reservation": res.name, "folio_type": "Guest"}):
			folio_name = open_folio(res)
			folios_opened += 1
			log_lines.append(f"opened folio {folio_name} for {res.name}")
		if post_room_night(res, business_date):
			charges_posted += 1
			amount_posted += Decimal(str(_nightly_room_rate(res, business_date)))
			log_lines.append(f"posted room night {business_date} for {res.name}")

	# no-shows: closing day D ends D's arrivals too (Opera end of day), so
	# a confirmed stay due on or before the closed date that never checked
	# in is flagged AND charged per the property's policy - on the closed
	# date, like the room nights of the same run. The property's no-show
	# policy (kamra.no_show) can push that a day later, hold late arrivals
	# due on the closed date until the next audit, and waive the fee on OTA
	# bookings (the OTA collects under its own policy).
	from kamra import no_show
	pol = no_show.policy(property)
	cutoff = business_date if pol.timing != no_show.ONE_DAY_LATER \
		else str(add_days(business_date, -1))
	held_late: list[dict] = []
	fees_waived = 0
	stale = frappe.get_all(
		"Reservation",
		filters={
			"property": property,
			"status": "Confirmed",
			"check_in_date": ("<=", cutoff),
		},
		fields=["name"],
		order_by="check_in_date asc, name asc",
	)
	for row in stale:
		res = frappe.get_doc("Reservation", row.name)
		decision = no_show.audit_outcome(res, pol, business_date, run_at)
		if decision.outcome == "defer":
			continue
		if decision.outcome == "hold":
			held_late.append({"reservation": res.name,
			                  "guest_name": res.guest_name,
			                  "eta": res.get("eta") or None,
			                  "reason": decision.reason})
			log_lines.append(f"held late arrival: {res.name} ({decision.reason})")
			continue
		ns = apply_no_show(res, pol, decision, business_date)
		no_shows += 1
		no_show_rows.append(ns)
		log_lines.append(f"flagged no-show: {row.name}")
		if decision.fee == "waived":
			fees_waived += 1
			log_lines.append(
				f"no-show fee waived for {row.name}: {decision.reason}")
		if ns["fee_amount"]:
			from kamra.localization import amount_text
			amount_posted += Decimal(str(ns["fee_amount"]))
			log_lines.append(
				f"posted no-show charge {amount_text(property, ns['fee_amount'])} for {row.name}")

	# purge stale waitlist entries - two days after their requested departure
	from frappe.utils import add_days as _add_days
	purged = 0
	for wl in frappe.get_all("Reservation", filters={
			"property": property, "status": "Waitlist",
			"check_out_date": ("<=", _add_days(business_date, -2))}, pluck="name"):
		frappe.delete_doc("Reservation", wl, ignore_permissions=True, force=True)
		purged += 1
	if purged:
		log_lines.append(f"purged {purged} stale waitlist entries")

	for a in acks:
		log_lines.append(f"acknowledged {a['key']} ({a['count']}) by {a['by']}: "
		                 f"{a['note']}")
	for x in extended:
		log_lines.append(f"extended {x['reservation']} one night" if x["extended"]
		                 else f"could not extend {x['reservation']}: {x.get('error')}")
	unacked = [c for c in blockers if c["key"] not in {a["key"] for a in acks}]
	for c in unacked:
		log_lines.append(f"exception: {c['title']} ({c['count']})")
	trigger = {"manual": "Manual", "scheduled": "Scheduled"}.get(mode or "", "System")
	summary = {
		"room_charges_posted": charges_posted,
		"amount_posted": float(amount_posted),
		"no_shows_flagged": no_shows,
		"late_arrivals_held": len(held_late),
		"no_show_fees_waived": fees_waived,
		"folios_opened": folios_opened,
		"stays_extended": sum(1 for x in extended if x["extended"]),
		"trigger": trigger,
		"run_by": frappe.session.user,
		"exceptions": len(blockers),
		"notes": (frappe.db.get_value("Night Audit Run", draft_name,
		                              "auditor_notes") if draft_name else None),
	}
	report_pack = None
	for _ in range(2):  # one retry
		try:
			pack = na.build_pack(property, business_date, checks=checks,
			                     acknowledgements=acks, summary=summary,
			                     no_shows=no_show_rows, held_late=held_late)
			report_pack = json.dumps(pack, default=str)
			break
		except Exception:
			frappe.log_error(title=f"Night audit pack failed: {property}")
			report_pack = None

	values = {
		"status": "Completed with Warnings" if blockers else "Completed",
		"room_charges_posted": charges_posted,
		"amount_posted": float(amount_posted),
		"no_shows_flagged": no_shows,
		"late_arrivals_held": len(held_late),
		"no_show_fees_waived": fees_waived,
		"folios_opened": folios_opened,
		"run_trigger": trigger,
		"run_by": frappe.session.user,
		"exceptions": len(blockers),
		"acknowledgements": json.dumps(acks) if acks else None,
		"report_pack": report_pack,
		"log": "\n".join(log_lines) or "Nothing to do.",
		"eod_step": 11,
	}
	if draft_name:
		# the wizard's draft becomes the run: its notes and progress stay
		audit = frappe.get_doc("Night Audit Run", draft_name)
		audit.update(values)
		audit.save(ignore_permissions=True)
	else:
		audit = frappe.get_doc({"doctype": "Night Audit Run",
		                        "property": property,
		                        "business_date": business_date, **values})
		audit.insert(ignore_permissions=True)

	# Advance the front-office business date (Opera End of Day roll).
	from kamra.business_date import advance_business_date, ensure_business_date
	ensure_business_date(property)
	new_bd = advance_business_date(property, business_date)
	# the closed date's KPI snapshot (#542), after the roll so its figures
	# are the manager flash's for that date from now on. Never fails the audit.
	try:
		from kamra.reports import write_kpi_snapshot
		write_kpi_snapshot(property, business_date)
	except Exception:
		frappe.log_error(title=f"KPI snapshot failed: {property} {business_date}")
	# reports scheduled "After night audit" go out once this commits
	frappe.enqueue("kamra.custom_reports.send_after_night_audit",
	               property=property, business_date=business_date,
	               enqueue_after_commit=True)
	from kamra.erpnext_bridge import gl_posting_on
	if gl_posting_on(property):
		# the day's journal entry to ERPNext (#228); a failure never blocks
		frappe.enqueue("kamra.erpnext_bridge.after_night_audit",
		               property=property, business_date=business_date,
		               enqueue_after_commit=True)

	from kamra.savings import log_action
	log_action(
		action_type="night_audit",
		reference_doctype="Night Audit Run",
		reference_name=audit.name,
		property=property,
		minutes_saved=90,
		rationale=f"Posted {charges_posted} room nights, flagged {no_shows} "
		          f"no-shows, held {len(held_late)} late arrivals for "
		          f"{business_date}; business date → {new_bd}",
		agent_name="Night Audit",
		autonomy="Full",
		channel="API",
	)
	if acks and mode == "manual":
		log_action(
			action_type="night_audit_acknowledged",
			reference_doctype="Night Audit Run",
			reference_name=audit.name,
			property=property,
			rationale="Blocking checks acknowledged: "
			          + "; ".join(f"{a['title']} ({a['count']})" for a in acks)
			          + f" - {acks[0]['note']}",
			channel="MCP" if frappe.flags.get("kamra_agent_call") else "Desk",
			after_snapshot=acks,
		)
	from kamra.webhooks import emit_night_audit_closed
	emit_night_audit_closed(property, {
		"audit": audit.name, "status": audit.status,
		"business_date": business_date, "next_business_date": new_bd,
		"room_charges_posted": charges_posted,
		"amount_posted": float(amount_posted), "no_shows_flagged": no_shows,
		"exceptions": len(blockers)})
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- persists the completed operation before returning to an external/public caller; reviewed as intentional
	return {
		"audit": audit.name,
		"status": audit.status,
		"exceptions": len(blockers),
		"acknowledged": [a["key"] for a in acks],
		"has_pack": bool(report_pack),
		"room_charges_posted": charges_posted,
		"amount_posted": float(amount_posted),
		"no_shows_flagged": no_shows,
		"late_arrivals_held": len(held_late),
		"held_late_arrivals": held_late,
		"no_show_fees_waived": fees_waived,
		"folios_opened": folios_opened,
		"business_date": business_date,
		"next_business_date": new_bd,
	}


# The scheduler closes at most this many overdue days on its own. A
# property further behind gets an alert instead: weeks of unattended room
# nights and no-show fees need a person to check the stays first.
NIGHTLY_CATCH_UP_DAYS = 3


def audit_due_at(property: str, day):
	"""When the automatic audit is due on `day`, on the property's clock:
	night_audit_time plus the grace minutes."""
	from datetime import datetime, timedelta

	from kamra.settings import get_setting
	at = datetime.strptime(get_setting(property, "night_audit_time"), "%H:%M").time()
	grace = int(get_setting(property, "night_audit_grace_minutes") or 0)
	return datetime.combine(getdate(day), at) + timedelta(minutes=grace)


def scheduled_attempt_made(property: str, business_date, local_now, due) -> bool:
	"""The scheduler already tried this business date since today's due
	time and did not close it (held, skipped or failed). It then waits for
	tomorrow or for staff, instead of retrying and alerting every tick."""
	since = now_datetime() - (local_now - due)
	return bool(frappe.db.exists("Night Audit Log", {
		"property": property, "run_trigger": "Scheduled",
		"business_date": business_date, "status": ("!=", "Closed"),
		"started_at": (">=", since)}))


def nightly_audit_all_properties():
	"""Scheduler entry point, every 15 minutes. For each active property
	with night_audit_auto on, once its local clock is past night_audit_time
	(+ grace) and its business date is before the local calendar date,
	closes ONE business date. A property several days behind catches up
	one day per tick. Each property runs on its own; one failing never
	stops the rest."""
	from kamra.night_audit import record_run
	from kamra.settings import get_setting
	for p in frappe.get_all("Property", filters={"disabled": 0}, pluck="name"):
		try:
			if not get_setting(p, "night_audit_auto"):
				continue
			local_now = audit_clock(p)
			today = local_now.date()
			due = audit_due_at(p, today)
			if local_now < due:
				continue
			bd = frappe.db.get_value("Property", p, "business_date")
			if bd and getdate(bd) >= today:
				continue
			if bd and scheduled_attempt_made(p, bd, local_now, due):
				continue
			# a fresh snapshot, then a row lock on the property: a second
			# worker waits here and then sees the first one's date roll
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- releases the read snapshot before the per-property lock
			frappe.db.sql("SELECT name FROM `tabProperty` WHERE name = %s FOR UPDATE", p)
			record_run(p, "Scheduled", lambda p=p, today=today: _nightly_audit_property(p, today))
		except Exception:
			frappe.log_error(title=f"Night audit failed: {p}")


def _nightly_audit_property(property: str, today) -> dict | None:
	"""One scheduled attempt: None when there is nothing to do, else what
	happened (a run_night_audit result, or a skip with its reason)."""
	from frappe.utils import date_diff

	from kamra import night_audit as na
	from kamra.business_date import advance_business_date, ensure_business_date

	log = frappe.logger("kamra")
	bd = getdate(ensure_business_date(property))
	if bd >= today:
		log.info(f"Night audit skipped for {property}: business date {bd} "
		         f"is not before today ({today})")
		return None
	# A completed run for the open date whose roll did not stick. Without
	# this every night answered already_ran and the date never moved again.
	# Advance it like recover_stuck_business_date does; nothing is re-posted.
	stuck = na.stuck_business_date(property)
	if stuck:
		bd = getdate(advance_business_date(property, str(bd)))
		msg = (f"Business date was stuck on {stuck['business_date']} "
		       f"(audit {stuck['audit']}), moved to {bd}")
		log.warning(f"Night audit for {property}: {msg}")
		if bd >= today:
			return {"skipped": True, "business_date": stuck["business_date"],
			        "message": msg}
	behind = date_diff(today, bd)
	if behind > NIGHTLY_CATCH_UP_DAYS:
		name = frappe.db.get_value("Property", property, "property_name") or property
		msg = (f"The business date is {bd}, {behind} days behind today. The "
		       f"scheduled night audit only catches up {NIGHTLY_CATCH_UP_DAYS} "
		       f"days on its own. Check in-house stays and arrivals, then close "
		       f"the open days from End of Day.")
		log.warning(f"Night audit not run for {property}: {msg}")
		na.alert_staff(property, ("Hotel Admin", "Finance"),
		               f"Night audit behind - {name}", f"{name}: {msg}")
		return {"skipped": True, "business_date": str(bd), "message": msg}
	return run_night_audit(property, mode="scheduled")
