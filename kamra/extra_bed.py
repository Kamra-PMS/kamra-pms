"""The extra bed housekeeping brings, and the guest count of a saved booking.

`Reservation.extra_beds` says how many beds the stay needs. On the arrival day
(at once for a guest in house) it becomes one "Extra Bed" housekeeping task,
which follows the stay to another room and goes away when the bed is no longer
wanted. The bed has no price of its own: an extra guest pays the room type's
extra adult or child price, with a bed or without. With a bed, the bill shows
that part of the night as its own line (folio.post_room_night)."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import add_days, add_to_date, cint, flt, get_datetime, getdate, now_datetime

from kamra.authz import assert_property_access, require_perm

EXTRA_BED = "Extra Bed"
TASK = "Housekeeping Task"
OPEN = ("Pending", "In Progress")
ACTIVE = ("Confirmed", "Checked In")
# what a save has to change before the request is looked at again
_WATCHED = ("status", "room", "extra_beds", "check_in_date", "check_out_date")


# ── the request to housekeeping ──────────────────────────────────────────────

def beds_wanted(res) -> int:
	return max(cint(res.get("extra_beds")), 0) if res.status in ACTIVE else 0


def _bell(task_or_res, room: str | None, text: str, name: str | None = None) -> None:
	from kamra.notifications import record, room_no
	record(task_or_res.property, "housekeeping",
	       text + (f" - Room {room_no(room)}" if room else ""),
	       doctype=TASK if name else "Reservation", name=name or task_or_res.name,
	       route="/housekeeping" if name else "/room-board")


def label(beds: int) -> str:
	return f"{beds} extra beds" if cint(beds) > 1 else "Extra bed"


def _due(res, minutes: int):
	"""Before the guest arrives, and never sooner than the usual time allowed."""
	from kamra.no_show import property_now
	soonest = add_to_date(now_datetime(), minutes=minutes)
	if res.status != "Confirmed":
		return soonest
	at = res.get("planned_check_in_time") or frappe.db.get_value(
		"Property", res.property, "checkin_time")
	if not at:
		return soonest
	arrives = get_datetime(f"{getdate(res.check_in_date)} {at}")
	# the property's clock can differ from the site's: count from its own now
	return max(soonest, now_datetime() + (arrives - property_now(res.property)))


def _drop(res, task) -> None:
	# force: log rows about the task (assigned, overdue) must not keep the stay from being saved
	frappe.delete_doc(TASK, task.name, ignore_permissions=True, force=True)
	_bell(res, task.room, "Extra bed no longer needed")


def sync(res) -> None:
	"""Make the stay's request say what the booking says now. Safe to call at
	any time: it never leaves more than one open request."""
	from kamra.kamra.doctype.housekeeping_task.housekeeping_task import sla_minutes
	from kamra.no_show import property_now
	tasks = frappe.get_all(
		TASK, filters={"reservation": res.name, "task_type": EXTRA_BED},
		fields=["name", "room", "status", "extra_beds"], order_by="creation asc, name asc")
	open_ = [t for t in tasks if t.status in OPEN]
	done = [t for t in tasks if t.status not in OPEN and cint(t.extra_beds)]
	wanted = beds_wanted(res)

	if not wanted:
		for t in open_:
			_drop(res, t)
		if res.status == "Checked In":
			for t in done:
				# the bed is standing in the room: say so, and count it as gone,
				# so asking again later makes a new request
				frappe.db.set_value(TASK, t.name, "extra_beds", 0, update_modified=False)
				_bell(res, t.room, "Extra bed no longer needed")
		return
	early = res.status == "Confirmed" \
		and getdate(res.check_in_date) > property_now(res.property).date()
	if early or not res.room:
		for t in open_:  # moved to a later date, or the room was taken away
			_drop(res, t)
		return

	need = wanted - sum(cint(t.extra_beds) for t in done if t.room == res.room)
	keep = open_[0] if open_ and need > 0 else None
	for t in open_:
		if t is not keep:
			_drop(res, t)
	if need <= 0:
		return
	if keep:
		if keep.room == res.room and cint(keep.extra_beds) == need:
			return
		task = frappe.get_doc(TASK, keep.name)
		if task.room != res.room:
			# another room, for anyone to take
			task.update({"room": res.room, "status": "Pending",
			             "assigned_to_user": None, "assignment_status": "Unassigned"})
		task.extra_beds = need
		task.save(ignore_permissions=True)
		_bell(res, res.room, label(need), name=task.name)
		return
	priority = "High" if res.status == "Checked In" else "Medium"
	frappe.get_doc({
		"doctype": TASK, "property": res.property, "room": res.room,
		"reservation": res.name, "task_type": EXTRA_BED, "extra_beds": need,
		"priority": priority, "status": "Pending",
		"due_by": _due(res, sla_minutes(res.property, priority)),
	}).insert(ignore_permissions=True)  # its bell line: notifications.on_housekeeping_task_insert


def reservation_saved(res) -> None:
	"""Reservation.on_update."""
	# a new booking's after_insert reads the saved row back as the "before"
	before = None if res.flags.in_insert else res.get_doc_before_save()
	if before and all(str(before.get(f) or "") == str(res.get(f) or "") for f in _WATCHED):
		return
	if not before and not cint(res.get("extra_beds")):
		return
	sync(res)


def _tell_no_room_yet(res) -> None:
	"""Arriving today with no room chosen: housekeeping hears once, so a bed can
	be made ready; the task follows as soon as the room is known."""
	text = "Extra bed for an arrival today, room not chosen yet"
	if not frappe.db.exists("Kamra Notification", {
			"reference_name": res.name, "module": "housekeeping", "subject": ("like", f"{text}%")}):
		_bell(res, None, f"{text} - {res.guest_name}")


def request_todays_beds() -> None:
	"""Scheduler, every 15 minutes: arrivals whose day has come, and requests
	left behind by a stay that ended without a save."""
	from kamra.no_show import property_now
	due = frappe.get_all("Reservation", pluck="name", limit_page_length=0, filters={
		"status": "Confirmed", "extra_beds": (">", 0),
		"check_in_date": ("<=", add_days(now_datetime().date(), 1))})
	left = frappe.get_all(TASK, pluck="reservation", limit_page_length=0, filters={
		"task_type": EXTRA_BED, "status": ("in", OPEN)})
	for name in dict.fromkeys(due + [n for n in left if n]):
		try:
			# one at a time with a save of the same booking
			if not frappe.db.get_value("Reservation", name, "name", for_update=True):
				continue
			res = frappe.get_doc("Reservation", name)
			sync(res)
			if beds_wanted(res) and not res.room and res.status == "Confirmed" \
					and getdate(res.check_in_date) == property_now(res.property).date():
				_tell_no_room_yet(res)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit -- scheduled job, one booking at a time
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Extra bed request failed for {name}")


# ── the guest count of a saved booking ───────────────────────────────────────

def state(res) -> dict:
	"""What the booking page shows about how many sleep in the room. `included`
	is the party the price covers (Room Type base occupancy): above it the desk
	is offered an extra bed, already ticked or not as the property set it."""
	from kamra.settings import get_setting
	rt = (frappe.db.get_value("Room Type", res.room_type, [
		"base_occupancy", "adults_capacity", "children_capacity", "max_total_occupants"],
		as_dict=True) if res.room_type else None) or frappe._dict()
	plans = _meal_plans(res.property, res.meal_plan)
	return {"meal_plan": res.meal_plan or None, "meals": _eating(res), "meal_plans": plans,
	        "adults": cint(res.adults), "children": cint(res.children),
	        "infants": cint(res.get("infants")), "beds": cint(res.get("extra_beds")),
	        "included": cint(rt.base_occupancy) or 2, "max_adults": cint(rt.adults_capacity),
	        "max_children": cint(rt.children_capacity), "max_total": cint(rt.max_total_occupants),
	        "ticked": 1 if get_setting(res.property, "extra_bed_ticked") else 0}


def _meal_plans(property: str, current: str | None = None) -> list[dict]:
	"""The plans a guest pays for (not "Room only" at 0): those on sale, and the
	`current` one of a booking even where it has since been taken off sale."""
	return [p for p in frappe.get_all(
		"Meal Plan", filters={"property": property},
		or_filters={"disabled": 0, "name": current or ""},
		fields=["name", "code", "label", "price_per_adult", "price_per_child"],
		order_by="is_default desc, price_per_adult asc")
		if flt(p.price_per_adult) > 0 or flt(p.price_per_child) > 0]


def _pays_meals(res) -> bool:
	return bool(res.meal_plan) and any(
		flt(x) > 0 for x in frappe.get_cached_value(
			"Meal Plan", res.meal_plan, ["price_per_adult", "price_per_child"]))


def _eating(res) -> int:
	"""How many of the party the meal plan is for."""
	if not _pays_meals(res):
		return 0
	return cint(res.get("meal_guests")) or cint(res.adults) + cint(res.children)


def _set_meals(res, meals, meal_plan) -> None:
	"""Put how many eat on the loaded booking, its new party already on it. None
	leaves it: everyone stays everyone, a number stays that number."""
	if meals not in (None, ""):
		meals = cint(meals)
		if meals < 0:
			frappe.throw(_("The number of guests with meals must be zero or more."))
		if meals > cint(res.adults) + cint(res.children):
			frappe.throw(_("There can't be more guests with meals than guests staying."))
		if not meals:
			if _pays_meals(res):  # back to room only: no other plan at 0, its meals would be free
				res.meal_plan = frappe.db.get_value("Meal Plan", {
					"property": res.property, "disabled": 0, "code": "EP",
					"price_per_adult": 0, "price_per_child": 0})
		else:
			if meal_plan or not _pays_meals(res):
				plans = [p.name for p in _meal_plans(res.property, res.meal_plan)]
				meal_plan = meal_plan or next(iter(plans), None)
				if meal_plan not in plans:
					frappe.throw(_("Pick a meal plan of this property."))
				res.meal_plan = meal_plan
			res.meal_guests = meals
	res.settle_meal_guests()


def _above(s: dict) -> int:
	return max(0, s["adults"] + s["children"] - s["infants"] - s["included"])


def _card_nights(res) -> dict:
	"""{night: row} the rate card gives the party now, typed prices left out."""
	typed = {r.name: r.hand_price for r in res.get("night_rates") or [] if flt(r.get("hand_price")) > 0}
	for r in res.get("night_rates") or []:
		if r.name in typed:
			r.hand_price = 0
	try:
		return {str(getdate(n["stay_date"])): n for n in res.quote_night_rows(res.requote())}
	finally:
		for r in res.get("night_rates") or []:
			if r.name in typed:
				r.hand_price = typed[r.name]


def _priced_as_one(res) -> bool:
	"""A voucher, a fixed-amount plan or a package prices the stay as a whole:
	its nights cannot move one by one."""
	from kamra.pricing import active_holiday_package
	return bool(
		res.voucher
		or (res.rate_plan and frappe.db.get_value(
			"Rate Plan", res.rate_plan, "modifier_type") not in (None, "", "Percent"))
		or active_holiday_package(res.property, res.check_in_date, res.check_out_date, res.room_type))


def _change(res, adults, children, meals=None, meal_plan=None) -> dict:
	"""Put the new party on the loaded booking and return its price preview.
	Every night still to be billed keeps the price it was sold at and moves by
	what the rate card asks for the extra (or fewer) guests; a night on the bill
	stays as it is."""
	from kamra.api import _reprice_preview
	from kamra.folio import charged_nights
	from kamra.ledger import booked_total, calc_digits
	from kamra.pricing import room_displayed_rate, room_rate_digits
	if res.status not in ACTIVE:
		frappe.throw(_("Only a confirmed or in-house stay can change this."))
	adults, children = cint(adults), cint(children)
	if children < 0:
		frappe.throw(_("The number of children must be zero or more."))
	current = flt(res.amount_after_tax)
	out = {"current_amount": current, "new_amount": current, "difference": 0.0,
	       "auto_price": bool(res.get("auto_price")), "reprices": False,
	       "needs_confirmation": False, "nights": []}
	charged = charged_nights(res.name, room_rate_digits(res.property))
	out["kept_nights"] = len(charged)
	trial = frappe.copy_doc(res)
	trial.adults, trial.children = adults, children
	_set_meals(trial, meals, meal_plan)
	meal = (trial.meal_plan, trial.meal_guests)
	if (adults, children, *meal) == (cint(res.adults), cint(res.children),
	                                 res.meal_plan, cint(res.get("meal_guests"))):
		return out
	res.charge_extra_guests_on_top(convert=True)
	was = _card_nights(res)
	whole = not res.get("auto_price") and not res.hand_set_prices()
	open_ = [r for r in res.get("night_rates") or []
	         if str(getdate(r.stay_date)) in was and str(getdate(r.stay_date)) not in charged]

	def money():
		"""(before tax, tax) the bill still has to post for the open nights."""
		rows = [res._night_money(r) for r in open_]
		if open_:
			rows.append(res._fixed_levy_money(len(open_), open_[0].gst_rate))
		return sum(b for b, _t in rows), sum(t for _b, t in rows)

	from kamra.settings import get_setting
	on_top = get_setting(res.property, "extra_guests_on_top")
	old = money() if whole else None
	res.adults, res.children = adults, children
	res.meal_plan, res.meal_guests = meal
	res.validate_occupancy()
	now = _card_nights(res)
	digits = calc_digits(res.property)
	if whole or not _priced_as_one(res):
		held = set()
		for r in open_:
			night = str(getdate(r.stay_date))
			if night not in now:
				continue
			r.extra_guest_rate = flt(now[night].get("extra_guest_rate"))
			# meals follow the party on nights still to come; billed nights
			# are not in `open_` and keep the meal they were locked with. By the
			# difference: an OTA total holds its own guests' meals in the room price
			r.meal_amount = max(0.0, flt(r.meal_amount) + flt(now[night].get("meal_amount"))
			                    - flt(was[night].get("meal_amount")))
			more = flt(now[night]["rate"]) - flt(was[night]["rate"])
			if flt(r.hand_price) > 0:
				if cint(res.get("extra_guest_on_top")) or not on_top:
					continue  # the quote adds the guests, or the price covers everyone
				r.hand_price = round(flt(r.hand_price) + float(
					room_displayed_rate(res.property, more, r.gst_rate)), digits)
				continue
			r.rate = flt(r.rate) + more
			# a night whose tax rate the new price changes is priced again
			if abs(flt(r.gst_rate) - flt(now[night]["gst_rate"])) < 0.001:
				held.add(night)
		res.flags.hold_nights = held
	if not whole:
		return {**_reprice_preview(res), "kept_nights": len(charged)}
	# an OTA total or a typed amount: it moves with its nights
	new = money()
	base, tax = new[0] - old[0], new[1] - old[1]
	total = booked_total(res.property, round(current + base + tax, 3)) \
		if abs(base + tax) > 0.0005 else current
	if flt(res.amount_before_tax) or flt(res.tax_amount):
		res.amount_before_tax = round(flt(res.amount_before_tax) + base, 3)
		res.tax_amount = round(flt(res.tax_amount) + tax, 3)
	res.amount_after_tax = total
	return {**out, "new_amount": total, "difference": round(total - current, 3),
	        "reprices": total != current, "needs_confirmation": total != current}


@frappe.whitelist()
@require_perm("Reservation", "handle_stays")
def guests_preview(reservation: str, adults: int, children: int = 0,
                   meals: int | None = None, meal_plan: str | None = None):
	"""What another number of guests would do to the booking's total, before
	anything is saved. Extra adults and children pay the room type's own extra
	adult / child price. Nights already on the bill stay as they are
	(`kept_nights`). `meals`: how many of them the meal plan is for (left out:
	as it is), on `meal_plan` where the property sells more than one."""
	res = frappe.get_doc("Reservation", reservation)
	assert_property_access(res.property)
	return _change(res, adults, children, meals, meal_plan)


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation", "handle_stays")
def set_guests(reservation: str, adults: int, children: int = 0, beds: int = 0,
               expected_total: float | None = None, meals: int | None = None,
               meal_plan: str | None = None):
	"""Change how many adults and children stay on a confirmed or in-house
	booking, and whether they need extra beds (`beds`): housekeeping is asked on
	the arrival day, or at once for a guest in house. The bed itself costs
	nothing; the extra guest does. `meals`: how many of them eat (0: room only,
	left out: as it is). Call guests_preview first, show the new total, and send
	it as expected_total."""
	from kamra.api import _require_shown_total
	from kamra.savings import log_action
	res = frappe.get_doc("Reservation", reservation)
	assert_property_access(res.property)
	was = state(res)
	preview = _change(res, adults, children, meals, meal_plan)
	beds = cint(beds)
	if beds < 0 or beds > max(_above(state(res)), was["beds"]):
		frappe.throw(_("There can't be more extra beds than guests above the {0} the room price includes.").format(
			was["included"]))
	_require_shown_total(res.property, preview, expected_total)
	res.extra_beds = beds
	res.save()
	now = state(res)
	what = ", ".join(f"{k} {was[k]} → {now[k]}" for k in ("adults", "children", "beds", "meals") if was[k] != now[k])
	if what:
		res.add_comment("Comment", _("Guests changed: {0}").format(what))
		log_action("set_guests", "Reservation", res.name, res.property, rationale=what,
		           before_snapshot=was, after_snapshot=now)
	return {"ok": True, "previous_amount": preview["current_amount"],
	        "amount_after_tax": flt(res.amount_after_tax), **now}
