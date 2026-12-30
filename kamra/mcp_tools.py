"""Shared MCP tool registry - one list for stdio, remote HTTP, and docs.

Each tool wraps a governed Kamra API endpoint. Money and availability stay
in the PMS; the model only calls these tools. Visibility is the intersection
of (1) the signed-in user's Frappe permissions via `require_perm` / `_kamra_perm`
and (2) the property's `enabled_modules` (tool `module` must be on).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from kamra.reservation_state import AGENT_DUPLICATE_WINDOW_MINUTES

# Tool group → Property.enabled_modules slug. None = always offered when
# role-allowed (briefings / onboarding stay available).
GROUP_MODULE: dict[str, str | None] = {
	"Front desk": "front-desk",
	"Ops": "operations",
	"Billing": "finance",
	"Revenue": "revenue",
	"Briefings": "front-desk",
	"Onboarding": "admin",
	"Night audit": "finance",
	"Groups": "front-desk",
	"Banquets": "events",
	"Housekeeping": "housekeeping",
	"F&B": "fnb",
	"Laundry": "fnb",
	"Channels": "booking-engine",
	# the built-in engines' recommendations (kamra.engines): any module
	"Agents": None,
}


@dataclass(frozen=True)
class ToolSpec:
	name: str
	dotted: str
	description: str
	parameters: dict[str, dict[str, Any]]
	required: tuple[str, ...] = ()
	inject_property: bool = False
	mutating: bool = False
	extra: dict[str, Any] = field(default_factory=dict)
	bool_as_int: tuple[str, ...] = ()
	group: str = "Front desk"
	module: str | None = None


def _p(typ: str, **extra: Any) -> dict[str, Any]:
	return {"type": typ, **extra}


# Booking references: the PMS resolves these to this property's IDs
# (kamra/booking_refs.py) and refuses unknown or ambiguous values with the
# list of valid options - it never guesses.
ROOM_TYPE_PARAM = _p(
	"string",
	description="Room type: its id (e.g. 'Kamra Demo Palace-DLX'), its code "
	"('DLX') or its exact name ('Deluxe'). See booking_options.",
)
MEAL_PLAN_PARAM = _p(
	"string",
	description="Optional meal plan: id, code ('CP') or exact label "
	"('Breakfast Included'). See booking_options.",
)
RATE_PLAN_PARAM = _p(
	"string",
	description="Optional rate plan: id, code ('BAR') or exact name. "
	"See booking_options.",
)
COMPANY_PARAM = _p(
	"string",
	description="Optional Corporate Account id (see booking_options). With no "
	"rate_plan, the company's negotiated rate plan prices the stay.",
)
IDEMPOTENCY_KEY_PARAM = _p(
	"string",
	description="Optional unique key for this booking (e.g. a UUID). Retrying "
	"with the same key returns the first booking instead of a duplicate. "
	"Reusing a key for a different booking is refused. Without a key, an "
	"identical booking (same guest, room type, dates, meal plan, rate plan "
	f"and party size) made in the last {AGENT_DUPLICATE_WINDOW_MINUTES} "
	"minutes is returned instead of booking twice; pass a new key to book a "
	"second identical room on purpose.",
)

CARD_NETWORK_PARAM = _p(
	"string",
	description="For a Card payment: the card network from the card machine slip "
	"(Visa, Mastercard, RuPay, American Express, Diners Club, Discover, JCB, "
	"UnionPay, Maestro, Mir, Elo or Other). Ask staff for it; leave it out for "
	"any other mode.",
)
CARD_LAST4_PARAM = _p(
	"string",
	description="Optional: the last 4 digits of the card, digits only. Never "
	"send a full card number.",
)

PAYMENT_KEY_PARAM = _p(
	"string",
	description="Optional unique key for this payment (e.g. a UUID), new for "
	"each payment you mean to take. Retrying with the same key returns the "
	"first result (idempotent_replay) instead of taking the money twice.",
)

ITINERARY_LEGS_PARAM = _p(
	"array",
	description="The stays, any order: each {property, room_type, "
	"check_in_date, check_out_date, adults?, children?, meal_plan?, "
	"rate_plan?}. property is the Property id; room_type, meal_plan and "
	"rate_plan accept the id, code or exact name at that property.",
	items=_p("object"),
)


def _t(
	name: str,
	dotted: str,
	description: str,
	parameters: dict[str, dict[str, Any]],
	*,
	required: tuple[str, ...] = (),
	property: bool = False,
	mutating: bool = False,
	extra: dict[str, Any] | None = None,
	bools: tuple[str, ...] = (),
	group: str = "Front desk",
	module: str | None = None,
) -> ToolSpec:
	return ToolSpec(
		name=name,
		dotted=dotted,
		description="\n".join(
			line.strip() for line in description.strip().splitlines()
		),
		parameters=parameters,
		required=required,
		inject_property=property,
		mutating=mutating,
		extra=extra or {},
		bool_as_int=bools,
		group=group,
		module=module if module is not None else GROUP_MODULE.get(group),
	)


TOOLS: tuple[ToolSpec, ...] = (
	_t(
		"front_desk_today",
		"api.front_desk_snapshot",
		"""Today's snapshot: arrivals, departures, in-house guests, room board
		and the hours-saved counter.""",
		{},
		property=True,
	),
	_t(
		"availability",
		"api.availability_calendar",
		"""Room availability and nightly rates per room type for the next N
		days. start_date YYYY-MM-DD (default today).""",
		{"start_date": _p("string"), "days": _p("integer")},
		property=True,
	),
	_t(
		"quote",
		"api.get_quote",
		"""Price a stay (deterministic: occupancy pricing, seasons, meal plan,
		voucher, GST). Use before every booking. Room type, meal plan and rate
		plan accept the id, code or exact name; an unknown or ambiguous value
		is refused with the valid options. For a same-day stay on an hourly or
		block rate plan, pass check_in_time / check_out_time (HH:MM).""",
		{
			"room_type": ROOM_TYPE_PARAM,
			"check_in_date": _p("string"),
			"check_out_date": _p("string"),
			"adults": _p("integer"),
			"children": _p("integer"),
			"meal_plan": MEAL_PLAN_PARAM,
			"rate_plan": RATE_PLAN_PARAM,
			"voucher_code": _p("string"),
			"company": COMPANY_PARAM,
			"check_in_time": _p("string"),
			"check_out_time": _p("string"),
		},
		required=("room_type", "check_in_date", "check_out_date"),
		property=True,
	),
	_t(
		"booking_options",
		"api.booking_options",
		"""Room types, meal plans, rate plans and corporate accounts available
		for booking at this property.""",
		{},
		property=True,
	),
	_t(
		"create_booking",
		"api.create_booking",
		"""Create a reservation. Dedupes the guest by phone, auto-assigns a
		free room, applies the voucher, prices via the engine. Room type,
		meal plan and rate plan accept the id, code or exact name. Safe to
		retry: a repeated call returns the existing booking (see
		idempotency_key) - check idempotent_replay in the result. Same-day
		dates are day-use; optional check_in_time / check_out_time (HH:MM)
		set the slot and price an hourly or block rate plan.""",
		{
			"guest_name": _p("string"),
			"room_type": ROOM_TYPE_PARAM,
			"check_in_date": _p("string"),
			"check_out_date": _p("string"),
			"phone": _p("string"),
			"adults": _p("integer"),
			"children": _p("integer"),
			"meal_plan": MEAL_PLAN_PARAM,
			"rate_plan": RATE_PLAN_PARAM,
			"voucher_code": _p("string"),
			"company": COMPANY_PARAM,
			"market_segment": _p("string", enum=[
				"Corporate", "Leisure", "Group", "MICE", "Government", "Wedding",
				"Long Stay", "Airline Crew", "Complimentary", "House Use"]),
			"check_in_time": _p("string"),
			"check_out_time": _p("string"),
			"idempotency_key": IDEMPOTENCY_KEY_PARAM,
		},
		required=("guest_name", "room_type", "check_in_date", "check_out_date"),
		property=True,
		mutating=True,
		extra={"source": "AI Agent"},
	),
	_t(
		"add_to_waitlist",
		"api.create_booking",
		"""Park a stay on the waitlist (no room) - for dates that are sold out or
		restricted. Promote it later with promote_waitlist when a room frees.""",
		{
			"guest_name": _p("string"),
			"room_type": ROOM_TYPE_PARAM,
			"check_in_date": _p("string"),
			"check_out_date": _p("string"),
			"phone": _p("string"),
			"adults": _p("integer"),
			"children": _p("integer"),
			"idempotency_key": IDEMPOTENCY_KEY_PARAM,
		},
		required=("guest_name", "room_type", "check_in_date", "check_out_date"),
		property=True,
		mutating=True,
		extra={"waitlist": 1, "source": "AI Agent"},
	),
	_t(
		"waitlist_ready",
		"api.waitlist_ready",
		"""Waitlisted stays that can NOW be booked - a room has freed up for their
		dates. Each item includes the guest name and phone, so you can proactively
		reach out. Poll this to catch openings the moment they appear - the wedge
		for turning a sold-out 'no' into a booking.""",
		{},
		property=True,
	),
	_t(
		"promote_waitlist",
		"api.promote_waitlist",
		"""Promote a waitlisted stay into a free room (Confirmed). Fails if no room
		is free for its dates.""",
		{"reservation": _p("string")},
		required=("reservation",),
		mutating=True,
	),
	_t(
		"cancellation_preview",
		"api.cancellation_preview",
		"""What cancelling would cost right now (policy window, fee basis,
		estimated fee). ALWAYS read this to the guest before cancelling.""",
		{"reservation": _p("string")},
		required=("reservation",),
	),
	_t(
		"cancel_booking",
		"api.cancel_reservation",
		"""Cancel a confirmed booking. The property's cancellation policy
		applies automatically - free outside the window, else the configured
		fee posts to the folio. A held or pending-payment booking (advance
		never paid) is released at no fee. Returns a cancellation number - always give
		it to the guest. Reasons: Guest request, Change of plans, Duplicate
		booking, Payment failed, Weather / travel disruption, Booked
		elsewhere, Other. Only waive the fee when a manager authorizes it;
		the waiver is logged. fee_option picks the charge explicitly:
		policy (default), one_night (the booked first night) or none (the
		same as waive_fee) - only leave the policy when the user says so.""",
		{
			"reservation": _p("string"),
			"reason": _p("string"),
			"note": _p("string"),
			"waive_fee": _p("boolean"),
			"fee_option": _p("string", enum=["policy", "one_night", "none"]),
		},
		required=("reservation",),
		mutating=True,
		bools=("waive_fee",),
	),
	_t(
		"quote_itinerary",
		"crs.quote_itinerary",
		"""Price a trip across several properties of the chain (e.g. 2 nights
		at one hotel, then 3 at another) before booking it: each leg priced by
		the same engine as quote, rooms free per leg, and the combined total
		(null when legs are in different currencies). Legs can't overlap; a
		leg may start the day the previous one ends.""",
		{
			"legs": ITINERARY_LEGS_PARAM,
			"adults": _p("integer"),
			"children": _p("integer"),
			"company": COMPANY_PARAM,
		},
		required=("legs",),
	),
	_t(
		"create_itinerary",
		"crs.create_itinerary",
		"""Book a multi-property trip in one call: one normal reservation per
		leg (each with its own folio and its own property's cancellation
		policy) under one itinerary reference (ITN-...) to give the guest.
		All legs book or none do. Always quote_itinerary first. Take the
		advance per leg, or once for the trip with record_trip_advance.""",
		{
			"legs": ITINERARY_LEGS_PARAM,
			"guest_name": _p("string"),
			"phone": _p("string"),
			"adults": _p("integer"),
			"children": _p("integer"),
			"company": COMPANY_PARAM,
			"booked_by_name": _p("string"),
			"booked_by_phone": _p("string"),
			"notes": _p("string"),
			"idempotency_key": _p("string", description="Optional unique key "
			                      "for this trip. Retrying with the same key "
			                      "returns the first itinerary instead of "
			                      "booking again."),
		},
		required=("legs", "guest_name"),
		mutating=True,
	),
	_t(
		"get_itinerary",
		"crs.get_itinerary",
		"""A trip (ITN-...) with its legs in date order: property, dates,
		status, price, advance %, advance required, paid and still due per
		leg, and the trip totals.""",
		{"itinerary": _p("string")},
		required=("itinerary",),
	),
	_t(
		"trip_advance_preview",
		"crs.trip_advance_preview",
		"""How one advance for a whole trip would be split across its legs:
		each leg up to its own advance still due (earliest stay first), any
		rest to the earliest leg up to its bill. Without an amount, the
		trip's advance still due. ALWAYS show this split to the staff
		member before record_trip_advance.""",
		{"itinerary": _p("string"), "amount": _p("number")},
		required=("itinerary",),
	),
	_t(
		"record_trip_advance",
		"crs.record_trip_advance",
		"""Take one advance payment for a whole trip. It is split as
		trip_advance_preview shows and each share posts as an Advance on
		that leg's folio at its own property. mode: one of the
		payment modes every leg's property accepts.
		Confirm the amount and the split with staff before calling.""",
		{
			"itinerary": _p("string"),
			"amount": _p("number"),
			"mode": _p("string"),
			"reference": _p("string"),
			"idempotency_key": PAYMENT_KEY_PARAM,
		},
		required=("itinerary", "amount"),
		mutating=True,
	),
	_t(
		"add_itinerary_leg",
		"crs.add_itinerary_leg",
		"""Add one more stay to an existing trip. It can't overlap a live leg.""",
		{
			"itinerary": _p("string"),
			"property": _p("string", description="Property id of this leg"),
			"room_type": ROOM_TYPE_PARAM,
			"check_in_date": _p("string"),
			"check_out_date": _p("string"),
			"adults": _p("integer"),
			"children": _p("integer"),
		},
		required=("itinerary", "property", "room_type", "check_in_date",
		          "check_out_date"),
		mutating=True,
	),
	_t(
		"cancel_itinerary_preview",
		"crs.cancel_itinerary_preview",
		"""What cancelling a whole trip would cost now: each leg's own
		cancellation terms and the total fee. ALWAYS read this to the guest
		before cancel_itinerary. To cancel one leg, use cancellation_preview
		and cancel_booking on that leg's reservation.""",
		{"itinerary": _p("string")},
		required=("itinerary",),
	),
	_t(
		"cancel_itinerary",
		"crs.cancel_itinerary",
		"""Cancel every confirmed leg of a trip, each under its own property's
		policy (fees post to that leg's folio). Returns a cancellation number
		per leg. Only waive fees when a manager authorizes it (logged).""",
		{
			"itinerary": _p("string"),
			"reason": _p("string"),
			"note": _p("string"),
			"waive_fee": _p("boolean"),
		},
		required=("itinerary",),
		mutating=True,
		bools=("waive_fee",),
	),
	_t(
		"booking_requests",
		"booking_requests.booking_requests",
		"""Pending Request-to-Book stays (status Requested) waiting for the
		host, with whether each can be accepted right now (rooms_free,
		blocker). A request holds NO room until it is accepted.""",
		{},
		property=True,
	),
	_t(
		"accept_booking_request",
		"booking_requests.accept_booking_request",
		"""Accept a Request-to-Book stay: confirms it and takes a room of its
		type (or the room given). Refused when the dates sold out meanwhile,
		the villa/room lockout applies or a group block holds the rooms -
		then decline it or offer other dates.""",
		{"reservation": _p("string"), "room": _p("string")},
		required=("reservation",),
		mutating=True,
	),
	_t(
		"decline_booking_request",
		"booking_requests.decline_booking_request",
		"""Decline a Request-to-Book stay. A reason is required and is sent
		to the guest (WhatsApp / email when the property has them set up).
		No cancellation fee - the stay was never confirmed.""",
		{"reservation": _p("string"), "reason": _p("string")},
		required=("reservation", "reason"),
		mutating=True,
	),
	_t(
		"check_in_readiness",
		"checkin.check_in_readiness",
		"""Read-only: the property's check-in steps for a stay (ID, who
		pays, room, deposit, registration card, keys...), which are done
		and by whom, and which REQUIRED steps are still open. check_in is
		refused until those are done by the front desk in the guided
		check-in; an agent cannot do or skip them. Accepts reservation ID,
		guest name, CPF/ID, phone, email, OTA ref, or room number.""",
		{"reservation": _p("string", description="Reservation ID (RES-...), guest name, CPF/government ID, phone, email, OTA ref, or room number.")},
		required=("reservation",),
		property=True,
	),
	_t(
		"check_in",
		"api.check_in",
		"""Check a guest in (opens their folio, marks the room occupied).
		Refused while a required check-in step is open; call
		check_in_readiness first and tell the desk what is missing.
		Also refused while the night audit is overdue: tell the desk to
		close the day in End of Day or have a supervisor approve it there.
		Accepts reservation ID (RES-...), guest name, CPF/government ID,
		phone, email, OTA ref, or room number (prefers today's Confirmed arrival).""",
		{"reservation": _p("string", description="Reservation ID (RES-...), guest name, CPF/government ID, phone, email, OTA ref, or room number."), "room": _p("string")},
		required=("reservation",),
		mutating=True,
		property=True,
	),
	_t(
		"group_check_in",
		"api.group_check_in",
		"""Check in every arrival of a group booking due today (or only the
		reservations listed). Rooms still unassigned get the suggested free
		room of the booked type. Returns who went in, who did not and why,
		and how many rooms still have IDs, deposit or the registration card
		to finish. Confirm with the user first.""",
		{"group_booking": _p("string"),
		 "reservations": _p("array", items={"type": "string"})},
		required=("group_booking",),
		mutating=True,
	),
	_t(
		"check_out",
		"api.check_out",
		"""Check a guest out (posts remaining nights to the folio, frees the
		room, queues housekeeping). Refused while any folio has a balance:
		collect payment or refund first. A corporate stay with credit moves
		to the city ledger automatically, after the property's credit
		control: over the credit limit or with overdue bills it either warns
		(credit_warnings in the result) or is refused with CREDIT_BLOCKED and
		the reason. An agent can never override a credit block - tell the
		user; Finance or a Hotel Admin can override it at the desk. The last
		room of a group in house is also refused while the group bill has a
		balance (checkout_context shows `group_bill`): collect it on the
		group bill first. An agent can never let a group leave unpaid either
		- tell the user; a Hotel Admin can at the desk. Confirm with the user
		first.

		Leaving before the booked date (checkout_context shows
		`early_departure`): call early_departure first so the stay is
		shortened and only the nights stayed are billed, settle, then check
		out. Passing early_reason here does both in one call, but is refused
		as a whole if the new bill is not settled.""",
		{"reservation": _p("string", description="Reservation ID (RES-...), guest name, CPF/government ID, phone, email, OTA ref, or room number."),
		 "early_reason": _p("string", description="Why the guest leaves before the booked date"),
		 "early_fee": _p("string", description="None, One Night or All Nights; leave out to apply the property's policy")},
		required=("reservation",),
		mutating=True,
		property=True,
	),
	_t(
		"early_departure",
		"api.early_departure",
		"""A guest in house leaves before the booked date: shorten the stay to
		today (availability, channel manager and price follow) and post the
		property's early-departure charge for the unused nights (None, One
		Night or All Nights of room rate). Give the guest's reason. An agent
		always applies the property's policy; only Finance or a Hotel Admin
		can change the charge for one stay. checkout_context shows the plan
		and amounts first. Confirm with the user first.""",
		{"reservation": _p("string"), "reason": _p("string")},
		required=("reservation", "reason"),
		mutating=True,
	),
	_t(
		"request_room_check",
		"room_assets.request_room_check",
		"""Ask housekeeping to count a room's items before the guest checks out.
		It shows on the housekeeping phone as a task; asking again keeps the one
		task. Use it when checkout_context shows `room_check` or check_out is
		refused for it, then tell the user and check out once the count is saved.
		An agent can never skip the check.""",
		{"reservation": _p("string")},
		required=("reservation",),
		mutating=True,
	),
	_t(
		"checkout_context",
		"api.checkout_context",
		"""Read-only: what stands between a stay and check-out, without
		changing anything. Balances per folio after the nights check-out would
		still post, totals owed by the guest and owed back to the guest, a
		held security deposit, what moves to the city ledger and its credit
		check, open restaurant orders, each folio's invoice, and `blockers`
		(every reason check_out would refuse). Use it before check_out to tell
		the user what to settle; collecting or refunding money is done at the
		desk.""",
		{"reservation": _p("string", description="Reservation ID (RES-...), guest name, CPF/government ID, phone, email, OTA ref, or room number.")},
		required=("reservation",),
		property=True,
	),
	_t(
		"find_reservations",
		"api.find_reservations",
		"""Find reservations by reservation ID, guest name (accent/typo-tolerant),
		CPF/government ID, visa number, phone, email, OTA booking ref, or room
		number - optionally filtered by status (Confirmed, Checked In, Checked Out,
		Cancelled, No Show, Waitlisted).""",
		{
			"query": _p("string", description="Guest name, CPF/DNI/passport/ID, phone, email, room number, reservation ID (RES-...), or OTA ref."),
			"status": _p("string"),
			"limit": _p("integer"),
		},
		property=True,
	),
	_t(
		"stay_detail",
		"api.reservation_detail",
		"""Full detail for one reservation: dates, room, guest + stay history,
		folio balance (paid/due), booker, and which actions are available.
		Accepts reservation ID, guest name, CPF/government ID, phone, email,
		OTA ref, or room number.""",
		{"reservation": _p("string", description="Reservation ID (RES-...), guest name, CPF/government ID, phone, email, OTA ref, or room number.")},
		required=("reservation",),
		property=True,
	),
	_t(
		"amend_stay_preview",
		"api.amend_stay_preview",
		"""What new dates would do to a stay's bill before anything changes:
		current and new totals, the difference and the new nightly rates,
		priced by the engine. Read-only. Call before amend_stay and tell the
		guest / staff the new price. For a guest in house, charged_nights
		shows what happens to nights already on the folio: kept at their
		charged rate (kept_difference can be given back as an allowance) or
		credited (credit_total).""",
		{
			"reservation": _p("string"),
			"check_in_date": _p("string"),
			"check_out_date": _p("string"),
		},
		required=("reservation", "check_in_date", "check_out_date"),
	),
	_t(
		"amend_stay",
		"api.amend_stay",
		"""Change a stay's dates (extend/shorten). An auto-priced stay is
		re-quoted and its nightly rates re-locked; when the total changes the
		call is refused unless confirm_price=1, so run amend_stay_preview
		first and confirm the new price with staff. Re-checks room overlaps.""",
		{
			"reservation": _p("string"),
			"check_in_date": _p("string"),
			"check_out_date": _p("string"),
			"confirm_price": _p("integer", description="1 = the new price from amend_stay_preview was confirmed."),
		},
		required=("reservation", "check_in_date", "check_out_date"),
		mutating=True,
	),
	_t(
		"move_room",
		"api.move_reservation",
		"""Move a stay to a different room (pre-arrival or mid-stay). Overlap
		guard re-runs; on a checked-in move the old room goes Dirty. A move to
		another room type re-prices an auto-priced stay: check
		room_move_preview and pass confirm_price=1 once the new price is
		agreed. A same-type move keeps the confirmed rates.""",
		{"reservation": _p("string"), "new_room": _p("string"),
		 "confirm_price": _p("integer", description="1 = the re-priced total was confirmed.")},
		required=("reservation", "new_room"),
		mutating=True,
	),
	_t(
		"room_move_preview",
		"api.room_move_preview",
		"""What moving a stay to a room would do to the bill: same type keeps
		the price; another type is re-quoted. Read-only.""",
		{"reservation": _p("string"), "new_room": _p("string")},
		required=("reservation", "new_room"),
	),
	_t(
		"assign_rooms_preview",
		"allocation.suggest_allocation",
		"""Propose a room for every confirmed arrival on a date (default today)
		that has none yet: a free room of the booked type, ready for the
		guest, matched to their requests and VIP flag, with no two arrivals
		given the same room. Lists arrivals no room can take, and why.
		Read-only: show the plan to the user, then call assign_rooms_apply
		with the pairs they agree to.""",
		{"date": _p("string", format="date")},
		property=True,
	),
	_t(
		"assign_rooms_apply",
		"allocation.apply_allocation",
		"""Assign rooms to arrivals: assignments is a list of
		{"reservation": id, "room": room id}, usually from
		assign_rooms_preview after the user agreed. Each pair is checked
		again (the stay still needs a room, the room is of the booked type
		and still free and ready); pairs that fail are returned in skipped
		with the reason, and nothing else is changed. Running it again with
		the same pairs changes nothing.""",
		{"assignments": _p("array", items={
			"type": "object",
			"properties": {"reservation": {"type": "string"},
			               "room": {"type": "string"}},
			"required": ["reservation", "room"],
		})},
		required=("assignments",),
		property=True,
		mutating=True,
	),
	_t(
		"set_late_arrival",
		"api.set_late_arrival",
		"""Flag a confirmed arrival as arriving late (late_arrival=1), with the
		guest's ETA if known, or clear the flag (late_arrival=0). With the
		property's late-arrival protection on, the night audit holds it as
		Due In instead of marking a no-show.""",
		{"reservation": _p("string"),
		 "late_arrival": _p("integer", description="1 = flag late, 0 = clear."),
		 "eta": _p("string", description="Optional ETA as the guest said it, e.g. 01:30.")},
		required=("reservation",),
		mutating=True,
	),
	_t(
		"guest_lookup",
		"api.guests_with_stats",
		"Find guests by name (accent/typo-tolerant), CPF/government ID, visa number, phone, email, or guest ID, with stay stats and lifetime value.",
		{"search": _p("string", description="Guest name, CPF/DNI/passport/ID, phone, email, or guest ID.")},
		required=("search",),
	),
	_t(
		"guest_journey",
		"api.guest_journey",
		"""A guest's full history: profile, stats, chronological timeline.
		Load this before talking to a returning guest.""",
		{"guest": _p("string")},
		required=("guest",),
	),
	_t(
		"update_guest_name",
		"api.update_guest_name",
		"""Correct or update a guest's name in place on an existing profile or
		reservation (works before and after check-in; keeps pre-check-in links,
		ID scans and stay history, and syncs open linked stays and open folios
		while leaving closed/invoiced folios and past stays intact).
		Use change_booking_guest only when transferring a booking to a different
		person.""",
		{
			"guest_name": _p("string"),
			"reservation": _p("string"),
			"guest": _p("string"),
			"reason": _p("string"),
		},
		required=("guest_name",),
		mutating=True,
	),
	_t(
		"create_ticket",
		"api.create_ticket",
		"""Log a guest request / issue as a tracked ticket. Categories:
		Housekeeping, Room Service, Maintenance, Front Desk, Concierge,
		Complaint, Other. Priority sets the SLA.""",
		{
			"subject": _p("string"),
			"category": _p("string"),
			"priority": _p("string"),
			"room": _p("string"),
			"description": _p("string"),
		},
		required=("subject", "category"),
		property=True,
		mutating=True,
		extra={"source": "AI Agent"},
		group="Ops",
	),
	_t(
		"list_tickets",
		"api.tickets_list",
		"Open service tickets with SLA/overdue status.",
		{"show_closed": _p("boolean")},
		property=True,
		bools=("show_closed",),
		group="Ops",
	),
	_t(
		"advance_ticket",
		"api.advance_ticket",
		"""Move a service ticket along: In Progress, Resolved, Closed, or
		Cancelled. Pass a resolution_note when resolving.""",
		{
			"ticket": _p("string"),
			"status": _p("string"),
			"resolution_note": _p("string"),
		},
		required=("ticket", "status"),
		mutating=True,
		group="Ops",
	),
	_t(
		"hk_queue",
		"api.hk_queue",
		"""Housekeeping phone view: prioritized task queue and room board.
		Checkout cleans for rooms with an arrival today jump the queue.""",
		{},
		property=True,
		group="Housekeeping",
	),
	_t(
		"hk_update_task",
		"api.hk_update_task",
		"""Start or complete a housekeeping task. Status: In Progress, Done,
		or Verified.""",
		{"task": _p("string"), "status": _p("string")},
		required=("task", "status"),
		mutating=True,
		group="Housekeeping",
	),
	_t(
		"hk_assign_task",
		"api.hk_assign_task",
		"Supervisor hands a task to a specific housekeeper (awaits accept).",
		{"task": _p("string"), "user": _p("string")},
		required=("task", "user"),
		mutating=True,
		group="Housekeeping",
	),
	_t(
		"hk_claim_task",
		"api.hk_claim_task",
		"Housekeeper takes an unassigned task from the pool for themselves.",
		{"task": _p("string")},
		required=("task",),
		mutating=True,
		group="Housekeeping",
	),
	_t(
		"set_room_hk_status",
		"api.set_housekeeping_status",
		"""Set a room's housekeeping status: Clean, Dirty, Inspected, Ready,
		or Out of Order.""",
		{"room": _p("string"), "status": _p("string")},
		required=("room", "status"),
		mutating=True,
		group="Housekeeping",
	),
	_t(
		"hk_bulk_update",
		"api.hk_bulk_update",
		"""Change many rooms at once. action: status (set every room to
		status: Clean, Dirty, Inspected, Ready or Out of Order), assign (hand
		each room's open housekeeping task to user) or unassign (clear who
		has it). Each room is checked like the single-room tool; the result
		lists the rooms done and, per room, why any were refused.""",
		{
			"rooms": _p("array", items=_p("string")),
			"action": _p("string", enum=["status", "assign", "unassign"]),
			"status": _p("string"),
			"user": _p("string"),
		},
		required=("rooms", "action"),
		mutating=True,
		group="Housekeeping",
	),
	_t(
		"hk_post_consumable",
		"api.hk_post_consumable",
		"""Housekeeping posts Minibar or Laundry found in a room onto the
		in-house guest's folio. Other charge types are refused.""",
		{
			"room": _p("string"),
			"charge_type": _p("string"),
			"description": _p("string"),
			"amount": _p("number"),
		},
		required=("room", "charge_type", "description", "amount"),
		mutating=True,
		group="Housekeeping",
	),
	_t(
		"get_folio",
		"api.get_folio",
		"The guest's bill: charge lines, payments, GST, balance. Accepts reservation ID, guest name, CPF/government ID, phone, email, OTA ref, or room number.",
		{"reservation": _p("string", description="Reservation ID (RES-...), guest name, CPF/government ID, phone, email, OTA ref, or room number.")},
		required=("reservation",),
		property=True,
		group="Billing",
	),
	_t(
		"add_folio_charge",
		"api.add_folio_charge",
		"""Post a charge to an open folio (F&B, minibar, laundry, late
		checkout…). Amount is pre-tax.""",
		{
			"folio": _p("string"),
			"charge_type": _p("string"),
			"description": _p("string"),
			"amount": _p("number"),
			"gst_rate": _p("number"),
		},
		required=("folio", "charge_type", "description", "amount"),
		mutating=True,
		group="Billing",
	),
	_t(
		"post_stay_charge",
		"api.post_stay_charge",
		"""Post a charge to a stay and let the company billing rules pick the
		folio - corporate room/meals go to the Company folio, alcohol and
		unruled charges to the guest. Prefer this over add_folio_charge when
		you don't know which folio should carry the line.""",
		{
			"reservation": _p("string"),
			"charge_type": _p("string"),
			"description": _p("string"),
			"amount": _p("number"),
			"gst_rate": _p("number"),
			"is_alcohol": _p("boolean"),
		},
		required=("reservation", "charge_type", "description", "amount"),
		mutating=True,
		bools=("is_alcohol",),
		group="Billing",
	),
	_t(
		"group_billing",
		"api.group_folios",
		"""A group's whole billing picture: the consolidated company (master)
		folio plus each member reservation's own folios with balances. Use
		split_folio_charge to move value between a member's bill and the
		master - company pays the stay, guests pay their extras.""",
		{"group_booking": _p("string")},
		required=("group_booking",),
		group="Groups",
	),
	_t(
		"split_folio_charge",
		"api.split_folio_charge",
		"""Split one charge line between two folios of the same stay - e.g.
		a 70/30 corporate deal or a shared room. Give percent OR amount (the
		part that moves to to_folio). Use get_folio first to find folio and
		charge row names.""",
		{
			"from_folio": _p("string"),
			"charge_row": _p("string"),
			"to_folio": _p("string"),
			"percent": _p("number"),
			"amount": _p("number"),
		},
		required=("from_folio", "charge_row", "to_folio"),
		mutating=True,
		group="Billing",
	),
	_t(
		"stay_folios",
		"api.reservation_folios",
		"""All folios of a stay (guest / extra / company / group) with
		balances - plus the group master when the stay is on a block.""",
		{"reservation": _p("string")},
		required=("reservation",),
		group="Billing",
	),
	_t(
		"record_payment",
		"api.add_folio_payment",
		"""Record money received on a folio. mode: one of the
		property's payment modes, or Payment Link. kind: Payment
		(default), Advance, or Security Deposit.
		Foreign money: pass currency (e.g. USD) and the foreign amount
		as amount, mode Cash or Bank Transfer; the PMS converts at the
		hotel's rate for today (see exchange_rates) and refuses if none
		is set. Confirm the amount and currency with staff before calling.""",
		{
			"folio": _p("string"),
			"mode": _p("string"),
			"amount": _p("number"),
			"reference": _p("string"),
			"kind": _p("string"),
			"currency": _p("string", description="Optional ISO code of "
			               "foreign money received. Leave out for the "
			               "hotel's own currency."),
			"idempotency_key": PAYMENT_KEY_PARAM,
			"card_network": CARD_NETWORK_PARAM,
			"card_last4": CARD_LAST4_PARAM,
			"overseas_card": _p("integer", description="Optional: 1 when staff say "
			                    "the card was issued overseas (Card mode, kind Payment). The "
			                    "PMS adds the property's card surcharge as its own "
			                    "line and records amount + surcharge. Never work the "
			                    "surcharge out yourself."),
		},
		required=("folio", "mode", "amount"),
		mutating=True,
		group="Billing",
	),
	_t(
		"exchange_rates",
		"ledger.list_exchange_rates",
		"""The hotel's exchange rates: latest buy and sell rate per foreign
		currency (home-currency units per 1 foreign unit), the date each
		was set, and its source: Manual (typed in by set_by) or Online
		(fetched market_rate with the hotel's margin). Foreign payments
		convert at the buy rate set for today's business date. Finance
		fetches or types missing rates; agents cannot. Read-only.""",
		{},
		property=True,
		group="Billing",
	),
	_t(
		"folio_in_currency",
		"ledger.folio_in_currency",
		"""A folio's total and balance shown in a foreign currency at
		today's rate, rounded up to the cent. Display only: the bill and
		tax invoice stay in the hotel's currency. Read-only.""",
		{"folio": _p("string"), "currency": _p("string")},
		required=("folio", "currency"),
		group="Billing",
	),
	_t(
		"void_charge",
		"api.void_folio_charge",
		"""Void a WRONG charge line on an open folio (duplicate, wrong
		amount, wrong guest): the line stays and a reversal line of the
		opposite sign, with the reason, follows it. Pass the folio and the
		charge line's id (`name` from get_folio). For settled/invoiced bills
		use apply_allowance.""",
		{
			"folio": _p("string"),
			"charge_row": _p("string"),
			"reason": _p("string"),
		},
		required=("folio", "charge_row"),
		mutating=True,
		group="Billing",
	),
	_t(
		"apply_allowance",
		"api.post_allowance",
		"""Credit back part of a bill on an open folio without deleting the
		original line (service recovery, dispute, agreed discount). Needs a
		reason (or an Adjust reason_code); it goes on the record. When the
		property wants a manager's approval the result is pending: true
		with a request id, and nothing is on the bill until a manager
		approves it. You can ask, never approve.""",
		{
			"folio": _p("string"),
			"amount": _p("number"),
			"reason": _p("string"),
			"gst_rate": _p("number"),
			"reason_code": _p("string", description="Optional Adjust reason code, e.g. ADJ-RATE"),
		},
		required=("folio", "amount", "reason"),
		mutating=True,
		group="Billing",
	),
	_t(
		"allowance_requests",
		"api.allowance_requests",
		"""Allowances waiting for a manager's approval (status Pending), or
		decided ones (Approved / Rejected) with who decided and why.""",
		{"status": _p("string"), "folio": _p("string")},
		property=True,
		group="Billing",
	),
	_t(
		"open_guest_bills",
		"api.open_guest_bills",
		"""A separate bill for each guest sharing a room: opens one folio per
		other occupant (or per name given), invoiced in that guest's name.
		The main guest keeps the stay's Guest folio. Then use
		share_folio_charges to share the room nights.""",
		{"reservation": _p("string"),
		 "names": _p("array", items=_p("string"))},
		required=("reservation",),
		mutating=True,
		group="Billing",
	),
	_t(
		"share_folio_charges",
		"api.share_folio_charges",
		"""Share charge lines (room nights) from one bill with the other
		guests' bills: evenly, or by shares (a percent per other bill, in
		the order of to_folios). The source bill keeps the rest.""",
		{
			"from_folio": _p("string"),
			"charge_rows": _p("array", items=_p("string")),
			"to_folios": _p("array", items=_p("string")),
			"shares": _p("array", items=_p("number")),
		},
		required=("from_folio", "charge_rows", "to_folios"),
		mutating=True,
		group="Billing",
	),
	_t(
		"change_stay_company",
		"api.change_stay_company",
		"""Change (or remove, company empty) the company a stay bills to.
		move=rules re-routes posted charges by the new company's billing
		rules; move=guest sends the company bill back to the guest.
		Refused once an invoice went to the old company. Runs credit
		control; an agent can't override a credit block. Confirm with
		staff first and give the reason.""",
		{
			"reservation": _p("string"),
			"company": _p("string", description="Corporate Account id, or empty for none"),
			"reason": _p("string"),
			"move": _p("string", enum=["rules", "guest"]),
		},
		required=("reservation", "reason"),
		mutating=True,
		group="Billing",
	),
	_t(
		"move_charges",
		"api.transfer_folio_charges",
		"""Move charge lines to another folio of the same stay or group.
		charge_rows is a list of charge line names from get_folio.""",
		{
			"from_folio": _p("string"),
			"charge_rows": _p("array", items=_p("string")),
			"to_folio": _p("string"),
		},
		required=("from_folio", "charge_rows", "to_folio"),
		mutating=True,
		group="Billing",
	),
	_t(
		"refund_payment",
		"api.refund_folio_payment",
		"""Give money back on an open folio, with a reason (or a Refund
		reason_code). payment_row (a payment line from get_folio) refunds
		that payment: to its own mode by default, or pass mode Cash to give
		cash back; amount defaults to what is left of it. Without
		payment_row give amount and mode. Refuses more than the guest is in
		credit. A security deposit is refunded with refund_deposit. Confirm
		the amount with staff first.""",
		{
			"folio": _p("string"),
			"payment_row": _p("string"),
			"amount": _p("number"),
			"mode": _p("string"),
			"reason": _p("string"),
			"reason_code": _p("string", description="Optional Refund reason code"),
			"idempotency_key": IDEMPOTENCY_KEY_PARAM,
		},
		required=("folio",),
		mutating=True,
		group="Billing",
	),
	_t(
		"correct_folio_charge",
		"api.correct_folio_charge",
		"""Correct a posted charge on an open folio: the original line stays,
		a reversal of it and a repost with the right amount (pre-tax),
		tax rate, charge type or description are added, both linked to it
		(corrects_row). Give only what changes. Needs a reason (or a Void
		reason_code). Room nights change through the stay's rate, not here;
		settled bills need a credit note.""",
		{
			"folio": _p("string"),
			"charge_row": _p("string"),
			"reason": _p("string"),
			"amount": _p("number"),
			"gst_rate": _p("number"),
			"charge_type": _p("string"),
			"description": _p("string"),
			"reason_code": _p("string", description="Optional Void reason code"),
			"idempotency_key": IDEMPOTENCY_KEY_PARAM,
		},
		required=("folio", "charge_row"),
		mutating=True,
		group="Billing",
	),
	_t(
		"folio_statement",
		"api.folio_invoice",
		"""One folio by its id, as the bill prints: lines with date, charge
		type, transaction code, GL code, tax and corrects_row; payments with
		mode, kind, GL code and refund_of; a dated statement with charges,
		credits and running balance; tax summary; company payments that
		cleared it (allocations). Read-only.""",
		{"folio": _p("string")},
		required=("folio",),
		group="Billing",
	),
	_t(
		"transfer_folio_charge",
		"api.transfer_folio_charges",
		"""Move charge lines (names from get_folio or folio_statement) off an
		open folio, ledger and all. Give ONE target: to_folio (another folio
		of the same stay or group), to_company=true (the stay's Company
		folio, opened if needed; alcohol never moves there) or
		to_reservation (another checked-in stay here: Finance or Hotel Admin
		only, reason required). Lines keep their GL code.""",
		{
			"from_folio": _p("string"),
			"charge_rows": _p("array", items=_p("string")),
			"to_folio": _p("string"),
			"to_company": _p("boolean"),
			"to_reservation": _p("string"),
			"reason": _p("string"),
			"idempotency_key": IDEMPOTENCY_KEY_PARAM,
		},
		required=("from_folio", "charge_rows"),
		mutating=True,
		bools=("to_company",),
		group="Billing",
	),
	_t(
		"list_cashier_sessions",
		"cashier.list_sessions",
		"""Till sessions, newest first, for a business date (or
		business_date to to_date), optionally status Open or Closed: cashier,
		terminal, system totals per method, expected, counted, variance and
		its review. Read-only.""",
		{"business_date": _p("string", format="date"),
		 "to_date": _p("string", format="date"),
		 "status": _p("string", enum=["Open", "Closed"]),
		 "limit": _p("integer")},
		property=True,
		group="Billing",
	),
	_t(
		"cashier_session_detail",
		"cashier.session_report",
		"""One till session for a reconciliation: system vs counted per
		method, the note-by-note cash count, every receipt and paid-out in
		time order, the cashier and the supervisor who approved a variance.
		Read-only.""",
		{"session": _p("string")},
		required=("session",),
		group="Billing",
	),
	_t(
		"close_folio",
		"api.close_folio",
		"""Close a settled folio and issue the invoice number. Balance must be
		zero. Refuses the Guest folio of a stay that is still checked in: use
		part_settle_folio (Settle & continue stay) so tonight's charges still
		have an open bill. Confirm with staff. Irreversible.""",
		{"folio": _p("string")},
		required=("folio",),
		mutating=True,
		group="Billing",
	),
	_t(
		"update_occupants",
		"api.update_occupants",
		"""Record everyone staying in the room (the legal hotel register,
		printed on the GRC). occupants = [{full_name, age, gender,
		nationality, id_type, id_number, phone, arrived_at, left_at}] -
		replaces the list. arrived_at / left_at ("YYYY-MM-DD HH:MM") are
		optional: a guest already on the register keeps their times, and
		one added while the stay is checked in arrived now. Set left_at
		when a guest leaves before the room checks out.""",
		{
			"reservation": _p("string"),
			"occupants": _p("array", items=_p("object")),
		},
		required=("reservation", "occupants"),
		mutating=True,
	),
	_t(
		"set_room_rate",
		"api.set_room_rate",
		"""Set the nightly rate for a room type over a date range (optionally
		restricted to specific days_of_week). Bounded by the owner's rate
		guardrails - the PMS rejects rates outside the floor/ceiling. Updates
		the rule this tool set earlier for the exact same room type, date
		range, and weekday set instead of creating duplicates; a season the
		owner made by hand is never changed. Always give a
		reason (it goes in the audit trail).""",
		{
			"room_type": ROOM_TYPE_PARAM,
			"start_date": _p("string"),
			"end_date": _p("string"),
			"rate": _p("number"),
			"days_of_week": _p(
				"string",
				description="Optional comma-separated weekdays (e.g. 'Mon,Tue,Wed', 'Fri,Sat', 'weekday', 'weekend'). Omit for all days.",
			),
			"reason": _p("string"),
		},
		required=("room_type", "start_date", "end_date", "rate"),
		property=True,
		mutating=True,
		group="Revenue",
	),
	_t(
		"bulk_update_rates",
		"rates.bulk_update",
		"""Set prices and stay restrictions for many room types and date
		ranges in one call, as the Rate calendar and the Stay restrictions
		screen do. Each row: room_type, start_date, end_date, optional
		days_of_week, then price (the night's price), percent (of the base
		price) or clear_price (back to the rate card), and/or min_nights,
		max_nights, closed_to_arrival, closed_to_departure, stop_sell (closes
		the nights for sale) with an optional rate_plan. Rates must fit the
		owner's rate guardrails and the busy-house minimum; at most 400 priced
		nights a call. All rows are saved or none: ok=false lists every bad
		row in errors. Pass dry_run=true to check without saving.""",
		{
			"rows": _p("array", items=_p("object")),
			"dry_run": _p("boolean"),
		},
		required=("rows",),
		property=True,
		mutating=True,
		bools=("dry_run",),
		group="Revenue",
	),
	_t(
		"channel_sync_issues",
		"channel_manager.sync_issues",
		"""Channel manager sync errors and warnings per connection over the
		last days (default 7, at most 30): failed pushes, changes the
		provider rejected, retries, rate-limit pauses and missing room
		mappings. Read-only.""",
		{"days": _p("integer")},
		property=True,
		group="Revenue",
	),
	_t(
		"list_hurdle_rates",
		"api.hurdle_rates",
		"""List active demand-based pricing / hurdle rate tiers for this
		property: occupancy_from (%), room_type (null means all room types),
		premium_pct (% surcharge), and min_rate (hurdle floor).""",
		{},
		property=True,
		mutating=False,
		group="Revenue",
	),
	_t(
		"save_hurdle_rate",
		"api.save_hurdle_rate",
		"""Create or update a demand-based pricing / hurdle rate tier. When
		forecast occupancy reaches occupancy_from (0-100%), quotes
		automatically add premium_pct (%) and enforce min_rate as a floor.
		Omit room_type (or pass null) to apply to all room types. Upserts any
		existing active tier with the same room_type and occupancy_from
		threshold instead of creating duplicates.""",
		{
			"occupancy_from": _p("number", description="Occupancy threshold percentage (0-100), e.g. 90 for >= 90% occupancy."),
			"premium_pct": _p("number", description="Percentage premium added to rates when threshold is reached (e.g. 15 for +15%)."),
			"min_rate": _p("number", description="Optional minimum sell rate (hurdle floor) enforced while the tier is active."),
			"room_type": _p("string", description="Optional room type ID, code, or name. Leave omitted/null to apply to all room types."),
			"name": _p("string", description="Optional existing Hurdle Rate document ID to edit explicitly."),
		},
		required=("occupancy_from",),
		property=True,
		mutating=True,
		group="Revenue",
	),
	_t(
		"delete_hurdle_rate",
		"api.delete_hurdle_rate",
		"""Delete an active demand-based pricing / hurdle rate tier either by
		its document name or by (occupancy_from, optional room_type).""",
		{
			"name": _p("string", description="Hurdle Rate document ID to delete (optional if occupancy_from is provided)."),
			"occupancy_from": _p("number", description="Occupancy threshold % of the tier to delete when name is not known."),
			"room_type": _p("string", description="Optional room type ID/name when deleting by occupancy_from (omit for all-types tier)."),
		},
		property=True,
		mutating=True,
		group="Revenue",
	),
	_t(
		"experience_sessions",
		"experiences.schedule",
		"""Experience sessions (tours, excursions, classes, transfers) from day
		(YYYY-MM-DD, default today) for days days (7 for a week), with places
		taken and left. Use before book_experience.""",
		{"day": _p("string"), "days": _p("integer"),
		 "experience": _p("string", description="Optional Experience id to list one only.")},
		property=True,
	),
	_t(
		"book_experience",
		"experiences.book",
		"""Book places on an experience session. For a hotel guest pass their
		reservation: it is charged to the room when they turn up. For a walk-in
		pass who (and phone). Refused when the session has too few places left.""",
		{
			"session": _p("string", description="Experience Session id from experience_sessions."),
			"adults": _p("integer"),
			"children": _p("integer"),
			"reservation": _p("string", description="The hotel guest's reservation id."),
			"who": _p("string", description="A walk-in's name."),
			"phone": _p("string"),
		},
		required=("session",),
		mutating=True,
	),
	_t(
		"list_holiday_packages",
		"api.list_holiday_packages",
		"""List all Holiday Packages (closed holiday packages like Reveillon,
		Carnaval, Pascoa) configured for this property, including package IDs,
		dates, package_nights, and tiered occupancy rates (price_1_pax through
		price_5_pax, extra_adult_price, child_price).""",
		{
			"include_disabled": _p("boolean", description="Include disabled packages (default false)."),
		},
		property=True,
		mutating=False,
		group="Revenue",
	),
	_t(
		"create_holiday_package",
		"api.create_holiday_package",
		"""Create a new Holiday Package (e.g. Semana Santa, Carnaval, Reveillon)
		for this property with date range, duration (package_nights), and
		tiered occupancy pricing (price_2_pax required as base rate). If an active
		package with the same name already exists and allow_duplicate_name is
		false, returns conflict: true with existing_packages without creating so
		the caller can ask the user whether to edit (update_holiday_package) or
		create a new one (allow_duplicate_name=true). Rejects exact duplicates.""",
		{
			"package_name": _p("string", description="Holiday Package name (e.g. Semana Santa, Carnaval, Reveillon)."),
			"start_date": _p("string", description="First night covered by the package (YYYY-MM-DD)."),
			"end_date": _p("string", description="Last night covered by the package inclusive (YYYY-MM-DD)."),
			"price_2_pax": _p("number", description="Package total price for 2 guests (Double / Base). Required."),
			"package_nights": _p("integer", description="Number of nights included in the package (defaults to inclusive date span)."),
			"room_type": _p("string", description="Optional Room Type code or name (blank applies to all room types)."),
			"price_1_pax": _p("number", description="Package total price for 1 guest (Single)."),
			"price_3_pax": _p("number", description="Package total price for 3 guests (Triple)."),
			"price_4_pax": _p("number", description="Package total price for 4 guests (Quadruple)."),
			"price_5_pax": _p("number", description="Package total price for 5 guests (Quintuple)."),
			"extra_adult_price": _p("number", description="Extra adult package rate."),
			"child_price": _p("number", description="Child package rate."),
			"extra_night_percent": _p("number", description="Extra night rate percentage (default 100)."),
			"extra_night_price": _p("number", description="Fixed override for extra night rate."),
			"ota_strategy": _p("string", description="OTA strategy: Markup (default), Stop Sell, or None."),
			"ota_daily_rate": _p("number", description="Nightly rate pushed to OTAs."),
			"advance_percent": _p("number", description="Advance deposit percentage (0-100, default 50)."),
			"non_refundable": _p("boolean", description="Non-refundable package (default true)."),
			"inclusions": _p("string", description="Package inclusions text."),
			"priority": _p("integer", description="Priority when overlapping seasons/packages (default 20)."),
			"disabled": _p("boolean", description="Create disabled (default false)."),
			"allow_duplicate_name": _p("boolean", description="Set true only after explicit confirmation to create a new package despite an existing active package with the same name (default false)."),
			"reason": _p("string", description="Reason for the audit log."),
		},
		required=("package_name", "start_date", "end_date", "price_2_pax"),
		property=True,
		mutating=True,
		group="Revenue",
	),
	_t(
		"update_holiday_package",
		"api.update_holiday_package",
		"""Update rates, duration (package_nights), dates, or terms of an
		existing Holiday Package (e.g. PKG-00013 / Revellion / Carnaval).
		Accepts either the package ID or package name (accent/spelling tolerant)
		and updates only the provided fields. Returns before and after values.""",
		{
			"package": _p("string", description="Holiday Package ID (e.g. PKG-00013) or package name (e.g. Revellion, Carnaval)."),
			"package_nights": _p("integer", description="Number of nights included in the package (e.g. 3)."),
			"price_1_pax": _p("number", description="Package total price for 1 guest (Single)."),
			"price_2_pax": _p("number", description="Package total price for 2 guests (Double / Base)."),
			"price_3_pax": _p("number", description="Package total price for 3 guests (Triple)."),
			"price_4_pax": _p("number", description="Package total price for 4 guests (Quadruple)."),
			"price_5_pax": _p("number", description="Package total price for 5 guests (Quintuple)."),
			"extra_adult_price": _p("number", description="Extra adult package rate."),
			"child_price": _p("number", description="Child package rate."),
			"extra_night_percent": _p("number", description="Extra night rate percentage."),
			"extra_night_price": _p("number", description="Fixed override for extra night rate."),
			"ota_daily_rate": _p("number", description="Nightly rate pushed to OTAs."),
			"advance_percent": _p("number", description="Advance deposit percentage (0-100)."),
			"start_date": _p("string", description="First night covered by the package (YYYY-MM-DD)."),
			"end_date": _p("string", description="Last night covered by the package inclusive (YYYY-MM-DD)."),
			"inclusions": _p("string", description="Package inclusions text."),
			"disabled": _p("boolean", description="Disable or enable the package."),
			"reason": _p("string", description="Reason for the audit log."),
		},
		required=("package",),
		property=True,
		mutating=True,
		group="Revenue",
	),
	_t(
		"occupancy_on_books",
		"api.occupancy_on_books",
		"""Occupancy on the books per night for a date range (both dates
		included, at most 90 nights): confirmed and in-house reservations
		over all rooms. Rooms already sold, not a forecast. Quote the
		figures as returned - never estimate or round them yourself.""",
		{"start_date": _p("string"), "end_date": _p("string")},
		required=("start_date",),
		property=True,
		group="Revenue",
	),
	_t(
		"owner_briefing",
		"api.owner_briefing",
		"""The owner's morning numbers: occupancy, yesterday's revenue/ADR/
		RevPAR, arrivals/departures, open tickets, next-7-day availability,
		agent hours saved. Turn this into a short, warm briefing - never
		change the figures.""",
		{"date": _p("string")},
		property=True,
		group="Briefings",
	),
	_t(
		"position_briefing",
		"api.position_briefing",
		"""The hotel-position briefing for the GM and front desk: today's
		occupancy against the overbooking ceiling, arrivals sorted by ETA,
		departures with ETDs and balances due, back-to-back room conflicts
		(incoming guest lands before the outgoing one leaves), the demand
		tier pricing is applying, and a 7-day occupancy outlook. Read it out
		as a crisp shift briefing - never change the figures.""",
		{"date": _p("string")},
		property=True,
		group="Briefings",
	),
	_t(
		"setup_property",
		"api.setup_property",
		"""Onboard a whole property in one call - the migration assistant's
		tool. Ask the hotel for their room list/rate card (any format), map
		it into: {property:{property_name, city, gstin?, phone?},
		room_types:[{code,name,base_price,adults?}], rooms:[{room_type_code,
		numbers:[..]}], meal_plans:[{code,price_per_adult}]}. Confirm the
		mapping with the user before calling.""",
		{"payload": _p("object")},
		required=("payload",),
		mutating=True,
		group="Onboarding",
	),
	_t(
		"import_bookings",
		"api.import_bookings",
		"""Migrate existing reservations from another PMS/spreadsheet. Each:
		{guest_name, phone?, room_type_code, check_in, check_out, adults?,
		amount_after_tax?, channel?, status?}. Fixed amounts are preserved;
		otherwise the pricing engine quotes. Returns per-row errors - report
		them to the user rather than silently dropping rows.""",
		{
			"bookings": _p("array", items=_p("object")),
			"property": _p("string"),
		},
		required=("bookings",),
		property=True,
		mutating=True,
		group="Onboarding",
	),
	_t(
		"send_payment_link",
		"api.folio_payment_link",
		"""Create an online payment link (the property's payment gateway) for a folio's outstanding balance,
		or for part of it with amount (more than zero, no more than the balance)
		(SMS/email to the guest when contact details exist).""",
		{"folio": _p("string"),
		 "amount": _p("number", description="Optional: less than the balance, e.g. a deposit")},
		required=("folio",),
		mutating=True,
		group="Billing",
	),
	_t(
		"send_deposit_link",
		"api.deposit_payment_link",
		"""Create a payment link for a booking's deposit before arrival - the
		deposit still due (the property's deposit %) unless an amount is
		given. When the guest pays, it posts to the folio as an Advance and
		confirms a held booking. Returns the link and a ready-to-send message.""",
		{"reservation": _p("string"), "amount": _p("number")},
		required=("reservation",),
		mutating=True,
		group="Billing",
	),
	_t(
		"company_credit_status",
		"credit.company_credit_status",
		"""A company's credit position before billing it more: its credit
		limit (0 = none), what it owes on the city ledger and on stays in
		house, bills overdue past the grace period, and whether billing
		`amount` more would be warned or blocked by the property's credit
		control. Read-only. Bookings on company billing and check-outs run
		the same check; an agent can't override a block.""",
		{"company": _p("string"), "amount": _p("number")},
		required=("company",),
		property=True,
		group="Billing",
	),
	_t(
		"city_ledger_aging",
		"ledger.city_ledger_aging",
		"""Every company's city-ledger (AR) balance at this property, aged by
		due date. Buckets per account and in totals: not due, 1 to 30 days,
		31 to 60, 61 to 90, and 90+ days overdue (plus their sum `overdue`).
		Read-only — use it to answer who owes money and how late.""",
		{},
		property=True,
		group="Billing",
	),
	_t(
		"ar_accounts",
		"receivables.ar_accounts",
		"""Every company account (AR) at this property: account number,
		billing contact, credit limit, payment terms, balance, overdue and
		whether it is restricted. Use the `name` it returns as `account` for
		ar_account_detail and create_ar_invoice. Read-only.""",
		{},
		property=True,
		group="Billing",
	),
	_t(
		"ar_account_detail",
		"ledger.city_ledger_account",
		"""One company account: balance, aging by due date, credit available
		under the limit (stays in house count against it), money paid ahead,
		each open bill with its due date and days late, and recent payments.
		Read-only.""",
		{"account": _p("string")},
		required=("account",),
		group="Billing",
	),
	_t(
		"company_monthly_bill",
		"statements.company_monthly_bill",
		"""A company's month-end bill for one account: every bill of the month
		(month as YYYY-MM) with its invoice number, taxable value and tax, the
		company's payments, and the balance brought and carried forward.
		Each stay keeps its own tax invoice; this is the monthly summary.
		Read-only.""",
		{"account": _p("string"), "month": _p("string")},
		required=("account", "month"),
		group="Billing",
	),
	_t(
		"create_ar_invoice",
		"receivables.create_ar_invoice",
		"""Bill a company account directly for something that was not a stay
		(meeting room, contract fee). `lines` is [{charge_type, description,
		amount, qty, gst_rate}]: amount is the unit price before tax,
		charge_type one of Room, Meal Plan, Food & Beverage, Minibar, Laundry,
		Spa, Misc (and the room fees); the PMS taxes F&B at the hotel's rate
		and refuses an unknown rate. Credit control runs as at check-out and
		an agent can't override a block. Refused on a restricted account.
		Confirm the lines and total with the user first.""",
		{"account": _p("string"),
		 "lines": _p("array", items=_p("object")),
		 "reference": _p("string")},
		required=("account", "lines"),
		mutating=True,
		group="Billing",
	),
	_t(
		"create_ar_account",
		"receivables.save_ar_account",
		"""Open a company account (AR) at this property, so the company can
		be billed on credit at check-out. `company` is the Corporate Account
		id. Payment terms: the property default unless
		use_default_credit_days is false, then credit_days. credit_limit 0
		means no limit. A restricted account needs restricted_reason and
		takes no new bills. One account per company per property. Needs a
		Finance or Hotel Admin user.""",
		{"company": _p("string"),
		 "account_number": _p("string"),
		 "credit_limit": _p("number"),
		 "use_default_credit_days": _p("boolean"),
		 "credit_days": _p("integer"),
		 "billing_address": _p("string"),
		 "restricted": _p("boolean"),
		 "restricted_reason": _p("string"),
		 "idempotency_key": _p("string", description="Optional unique key for "
		                       "this account. Retrying with the same key returns "
		                       "the account it opened (idempotent_replay).")},
		required=("company",),
		property=True,
		mutating=True,
		bools=("use_default_credit_days", "restricted"),
		group="Billing",
	),
	_t(
		"update_ar_account",
		"receivables.save_ar_account",
		"""Edit a company account (see ar_accounts): account number, credit
		limit, payment terms, billing address, or restrict it (with
		restricted_reason) and lift the restriction. Only the fields you pass
		change. Needs a Finance or Hotel Admin user.""",
		{"account": _p("string"),
		 "account_number": _p("string"),
		 "credit_limit": _p("number"),
		 "use_default_credit_days": _p("boolean"),
		 "credit_days": _p("integer"),
		 "billing_address": _p("string"),
		 "restricted": _p("boolean"),
		 "restricted_reason": _p("string"),
		 "idempotency_key": _p("string", description="Optional. An edit sets "
		                       "values, so repeating it changes nothing more.")},
		required=("account",),
		property=True,
		mutating=True,
		bools=("use_default_credit_days", "restricted"),
		group="Billing",
	),
	_t(
		"record_ar_payment",
		"ledger.city_ledger_settle",
		"""Record a payment a company made on its account (bank transfer,
		cheque). From an agent it does not post: it waits for a Finance user
		to confirm it with their PIN, and the result says pending with the
		request id and the bills it would clear (oldest first unless
		`allocations` [{folio, amount}] names them). received_on
		(YYYY-MM-DD) is the date the bank received it, the business date if
		left out. Confirm the amount and reference with the user first.
		An agent can't reverse a payment; Finance does that on the account.""",
		{"account": _p("string"),
		 "amount": _p("number"),
		 "mode": _p("string", description="Bank Transfer (default), Cheque, Card, Cash or Other."),
		 "reference": _p("string", description="UTR or cheque number."),
		 "allocations": _p("array", items=_p("object")),
		 "received_on": _p("string"),
		 "idempotency_key": PAYMENT_KEY_PARAM},
		required=("account", "amount"),
		mutating=True,
		group="Billing",
	),
	_t(
		"payables_aging",
		"payables.payables_aging",
		"""What the hotel owes each supplier (accounts payable), aged by due
		date: not due, 1 to 30, 31 to 60, 61 to 90 and 90+ days overdue, with
		totals. Read-only.""",
		{},
		property=True,
		group="Billing",
	),
	_t(
		"vendor_bills",
		"payables.vendor_bills",
		"""Supplier bills at this property, most urgent first: amount, tax,
		total, paid, still owed, due date and status. `status` is "open" (the
		default: not paid or cancelled), "all", or one of Awaiting Approval,
		Approved, Part Paid, Paid, Cancelled. Read-only.""",
		{"status": _p("string"), "vendor": _p("string", description="Vendor id (see payables_aging).")},
		property=True,
		group="Billing",
	),
	_t(
		"create_vendor_bill",
		"payables.create_vendor_bill",
		"""Enter a supplier's bill so it can be approved and paid. `vendor` is
		the vendor's id or exact name at this property. `amount` is before
		tax; the PMS works out the tax from `tax_rate` (%) and the due date
		from the vendor's terms unless `due_date` is on the bill. Dates are
		YYYY-MM-DD. The bill waits for a Hotel Admin to approve it; once
		approved, Finance or a Hotel Admin pays it in Payables. Agents cannot
		approve or pay.""",
		{
			"vendor": _p("string"),
			"bill_date": _p("string"),
			"amount": _p("number"),
			"tax_rate": _p("number"),
			"expense_category": _p("string", description="One of: " + ", ".join((
				"Food & Beverage Supplies", "Linen & Laundry", "Housekeeping Supplies",
				"Utilities", "Repairs & Maintenance", "Staff Costs", "Rent & Leases",
				"Commissions & Marketing", "Professional Fees", "Other"))),
			"bill_number": _p("string"),
			"due_date": _p("string"),
			"description": _p("string"),
		},
		required=("vendor", "bill_date", "amount"),
		property=True,
		mutating=True,
		group="Billing",
	),
	_t(
		"cash_forecast",
		"books.cash_forecast",
		"""Money expected in and out over the next 5, 15 or 30 days (`days`,
		default 5), day by day with weekly subtotals: company bills falling
		due, departing guests' balances and advance deposits in; supplier
		bills out, including draft bills still awaiting approval (flagged
		`draft`, totalled in `draft_out`). Overdue items count today.
		`opening` is today's cash and bank; without it, cash in open tills.
		Read-only.""",
		{"days": _p("integer", enum=[5, 15, 30]), "opening": _p("number")},
		property=True,
		group="Billing",
	),
	_t(
		"profit_and_loss",
		"books.profit_and_loss",
		"""Management P&L for a period (from_date, to_date as YYYY-MM-DD, a
		year at most): revenue by department before tax, less supplier bills
		by category and petty cash. Not statutory accounts. Read-only.""",
		{"from_date": _p("string"), "to_date": _p("string")},
		required=("from_date", "to_date"),
		property=True,
		group="Billing",
	),
	_t(
		"balance_sheet",
		"books.balance_sheet",
		"""What is owed to the hotel (guest ledger, city ledger, cash in open
		tills today) and what it owes (advance deposits, supplier bills) as of
		a date (default today). Not a full balance sheet: no bank, assets,
		loans or equity. Read-only.""",
		{"as_of": _p("string")},
		property=True,
		group="Billing",
	),
	_t(
		"security_deposit_status",
		"api.security_deposit",
		"""The stay's refundable security (damage) deposit: the property's
		policy amount, what is held, withheld and refunded, and whether it is
		still holding up check-out. Withholding and refunding are done by
		staff at the desk (cashier PIN) - not by an agent.""",
		{"reservation": _p("string")},
		required=("reservation",),
		group="Billing",
	),
	_t(
		"collect_security_deposit",
		"api.collect_security_deposit",
		"""Record a refundable security deposit the guest has paid (villas:
		the damage deposit). It is held on the guest folio as a liability,
		not revenue, and refunded or withheld at check-out. mode: one of the
		property's payment modes. Confirm the amount with staff first.
		Pass idempotency_key (new UUID per collect) so a retry does not post
		twice.""",
		{
			"reservation": _p("string"),
			"amount": _p("number"),
			"mode": _p("string"),
			"reference": _p("string"),
			"idempotency_key": PAYMENT_KEY_PARAM,
		},
		required=("reservation", "amount", "mode"),
		mutating=True,
		group="Billing",
	),
	_t(
		"waive_security_deposit",
		"api.waive_security_deposit",
		"""Waive the property's security deposit for one stay. A reason is
		required and goes on the record; refused once money was taken.""",
		{"reservation": _p("string"), "reason": _p("string")},
		required=("reservation", "reason"),
		mutating=True,
		group="Billing",
	),
	_t(
		"run_night_audit",
		"api.run_night_audit",
		"""Run the end-of-day for the property's current business date: post
		the night's room charges for in-house guests at their confirmed
		nightly rates, flag no-shows per the property's no-show policy, then
		roll the business date forward. Call night_audit_precheck first: the
		run is refused while a blocking check (open tills, open restaurant
		bills, departures still in house) has items. Resolve them, or - only
		when a staff member confirms and gives the reason - pass acknowledge
		(the blocking check keys) and note (the reason); who acknowledged it
		is recorded on the run. Late arrivals due on the closed date may be
		held as Due In (held_late_arrivals); OTA no-shows may carry no fee
		(no_show_fees_waived). Each run saves an audit pack (has_pack).
		business_date is optional; if given it must equal the current
		business date. A day that already closed returns already_ran.""",
		{
			"business_date": _p("string", description="Optional. Must equal the current business date."),
			"acknowledge": _p("array", items=_p("string"),
			                  description="Blocking check keys to acknowledge, e.g. open_tills."),
			"note": _p("string", description="Reason for acknowledging the blocking checks."),
		},
		property=True,
		mutating=True,
		group="Night audit",
	),
	_t(
		"night_audit_precheck",
		"night_audit.night_audit_precheck",
		"""The night audit checklist for the current business date, read-only.
		Checks: open_tills, open_pos_bills, departures_due (blocking by
		default), arrivals_pending (with what the no-show policy will do),
		rate_variance, pos_room_postings, high_balance, credit_limit and
		room_status. Each has severity (block | warn | info), count, items
		(reservation, folio, room, guest, amount, outlet / bill no) and a
		suggested action. blockers lists the checks stopping a manual run;
		can_run is true when there are none.""",
		{},
		property=True,
		group="Night audit",
	),
	_t(
		"rebuild_audit_pack",
		"night_audit.rebuild_audit_pack",
		"""Rebuild the printable night-audit pack for a completed Night Audit
		Run (when has_pack is false, or to refresh). Does not re-post charges
		or roll the business date. Pass the audit run name.""",
		{"audit": _p("string", description="Night Audit Run name, e.g. AUDIT-2026-10-22-PROP.")},
		required=("audit",),
		mutating=True,
		group="Night audit",
	),
	_t(
		"recover_stuck_business_date",
		"night_audit.recover_stuck_business_date",
		"""Advance the business date when a completed night audit exists for
		the current open date but the roll did not stick (restore / ops).
		Never re-posts room nights. Call only when stuck_date is set on the
		End of Day overview.""",
		{},
		property=True,
		mutating=True,
		group="Night audit",
	),
	_t(
		"create_group_block",
		"api.create_group_block",
		"""Draft a MICE piece of business in one call: a group booking with a room
		block (list of {room_type, rooms_blocked, block_rate}) and optionally its
		banquet event. The agent wedge: turn "30 rooms + a 200-pax wedding on
		Dec 12" into a live proposal. Starts Open; confirming it holds the rooms
		out of general sale until the cutoff date.""",
		{
			"group_name": _p("string"),
			"check_in_date": _p("string"),
			"check_out_date": _p("string"),
			"blocks": _p("array", items=_p("object")),
			"company": _p("string"),
			"cutoff_date": _p("string"),
			"venue": _p("string"),
			"event_type": _p("string"),
			"event_date": _p("string"),
			"attendees": _p("integer"),
			"customer_phone": _p("string"),
		},
		required=("group_name", "check_in_date", "check_out_date", "blocks"),
		property=True,
		mutating=True,
		group="Groups",
	),
	_t(
		"group_pickup_status",
		"api.group_detail",
		"""Group Rooms Control: the block, per-room-type pickup (blocked / picked
		up / remaining), rooming list (status, room, main room, pays own
		charges), tied event, the main room and the group bill with its
		balance.""",
		{"group_booking": _p("string")},
		required=("group_booking",),
		group="Groups",
	),
	_t(
		"create_group_booking",
		"api.create_group_booking",
		"""Book a group (corporate, wedding, event, tour) in one call: one
		reservation per room on the same dates. rooms = [{room_type, count,
		room?, guest_name?}]; unnamed rooms take guest_name. master_index
		picks the main room (default the first) whose guest pays what
		master_pays covers for every room on one group bill: "Room only"
		(room + tax, the default), "Room and F&B (liquor to guest)",
		"Everything except liquor". Rooms that cannot be booked are skipped
		and reported. Prices come from the rate card.""",
		{
			"group_name": _p("string"),
			"check_in_date": _p("string"),
			"check_out_date": _p("string"),
			"rooms": _p("array", items=_p("object")),
			"guest_name": _p("string"),
			"phone": _p("string"),
			"company": _p("string"),
			"group_type": _p("string", enum=["Corporate", "Wedding", "Event",
			                                 "Tour", "Other"]),
			"master_index": _p("integer"),
			"master_pays": _p("string"),
			"meal_plan": _p("string"),
		},
		required=("group_name", "check_in_date", "check_out_date", "rooms",
		          "guest_name"),
		property=True,
		mutating=True,
		group="Groups",
	),
	_t(
		"settle_group_bill",
		"api.settle_group_bill",
		"""Settle a group's bill (the main room's master folio): take a payment
		by mode (amount defaults to the whole balance) or, for a company group
		with credit, set to_city_ledger. The bill closes and is invoiced once
		its balance is 0. Check group_pickup_status for the balance first.""",
		{
			"group_booking": _p("string"),
			"mode": _p("string"),
			"amount": _p("number"),
			"to_city_ledger": _p("boolean"),
			"reference": _p("string"),
			"card_network": CARD_NETWORK_PARAM,
			"card_last4": CARD_LAST4_PARAM,
		},
		required=("group_booking",),
		mutating=True,
		bools=("to_city_ledger",),
		group="Groups",
	),
	_t(
		"pickup_group_room",
		"api.pickup_group_room",
		"""Name a guest into a group's room block - creates their reservation on
		the group's dates against the held inventory.""",
		{
			"group_booking": _p("string"),
			"room_type": ROOM_TYPE_PARAM,
			"guest_name": _p("string"),
			"phone": _p("string"),
			"adults": _p("integer"),
			"children": _p("integer"),
			"idempotency_key": _p(
				"string",
				description="Optional unique key for this pickup (e.g. a "
				"UUID). Retrying with the same key returns the first "
				"reservation; every call without a key books another room.",
			),
		},
		required=("group_booking", "room_type", "guest_name"),
		mutating=True,
		group="Groups",
	),
	# Banquets
	_t(
		"banquet_availability",
		"banquet.venue_availability",
		"""Which halls are free for a date, hours and pax. A confirmed function
		takes the hall; a tentative hold is shown as a soft hold you can still
		sell over. Two functions can share a hall morning and evening - only a
		real overlap in hours counts as taken. Run this before every enquiry.""",
		{
			"event_date": _p("string"),
			"end_date": _p("string"),
			"start_time": _p("string"),
			"end_time": _p("string"),
			"pax": _p("integer"),
		},
		required=("event_date",),
		property=True,
		group="Banquets",
	),
	_t(
		"banquet_catalogue",
		"banquet.banquet_catalogue",
		"""What the property sells at a function: menu packages priced per plate
		(with their courses), and the service list - LED wall, projector, DJ,
		podium, stage, decor, laptop, bar. Read this before quoting anything;
		never invent a price.""",
		{},
		property=True,
		group="Banquets",
	),
	_t(
		"banquet_enquiry",
		"banquet.create_enquiry",
		"""Open a function sheet from an enquiry. The hall's rack rental goes on
		as the first line and a follow-up is diarised, so the enquiry can't go
		quiet. Halls sell by session: pass session (Morning / Afternoon /
		Evening / Full Day) and the hours follow it, or session "Custom Hours"
		with start_time and end_time. Check banquet_availability first.""",
		{
			"venue": _p("string"),
			"event_date": _p("string"),
			"customer_name": _p("string"),
			"event_type": _p("string"),
			"attendees": _p("integer"),
			"customer_phone": _p("string"),
			"customer_email": _p("string"),
			"company": _p("string"),
			"end_date": _p("string"),
			"session": _p("string"),
			"start_time": _p("string"),
			"end_time": _p("string"),
			"source": _p("string"),
			"requirements": _p("string"),
		},
		required=("venue", "event_date", "customer_name"),
		property=True,
		mutating=True,
		group="Banquets",
	),
	_t(
		"banquet_sheet",
		"banquet.function_sheet",
		"""One function in full: dates, pax (expected / guaranteed / actual),
		every line item with its chargeable flag, the negotiation history,
		payment terms, receipts, and what it still needs from somebody.""",
		{"function": _p("string")},
		required=("function",),
		group="Banquets",
	),
	_t(
		"banquet_add_menu",
		"banquet.add_menu",
		"""Put a menu package on a function. Left alone the quantity follows the
		pax rule (guaranteed, or actual if more turned up) and the price is the
		package's own plate price. chargeable=0 gives it away - it still prints
		on the event order, it just leaves the quote.""",
		{
			"function": _p("string"),
			"menu": _p("string"),
			"qty": _p("number"),
			"rate": _p("number"),
			"chargeable": _p("integer"),
		},
		required=("function", "menu"),
		mutating=True,
		group="Banquets",
	),
	_t(
		"banquet_add_service",
		"banquet.add_service",
		"""Put a service on a function - projector, LED wall, DJ, podium, stage,
		decor, laptop, bar. The catalogue decides chargeable by default; pass
		chargeable=0 to throw it in for this function.""",
		{
			"function": _p("string"),
			"service_item": _p("string"),
			"qty": _p("number"),
			"rate": _p("number"),
			"chargeable": _p("integer"),
		},
		required=("function", "service_item"),
		mutating=True,
		group="Banquets",
	),
	_t(
		"banquet_negotiate",
		"banquet.negotiate",
		"""Move the price: a headline discount on the whole quote, or the hall
		rate on its own. Every move is snapshotted with what the quote was worth
		before and after, so the fourth revision stays explainable. Confirm the
		new total with the user before calling.""",
		{
			"function": _p("string"),
			"discount_amount": _p("number"),
			"venue_rental": _p("number"),
			"note": _p("string"),
		},
		required=("function",),
		mutating=True,
		group="Banquets",
	),
	_t(
		"banquet_payment_terms",
		"banquet.set_payment_terms",
		"""Set the payment schedule: [{milestone, due_date, percent | amount}].
		A term stated as a percentage follows the quote as it moves; one stated
		as an amount is a number both sides agreed and stays put.""",
		{
			"function": _p("string"),
			"terms": _p("array", items=_p("object")),
			"note": _p("string"),
		},
		required=("function",),
		mutating=True,
		group="Banquets",
	),
	_t(
		"banquet_record_receipt",
		"banquet.record_receipt",
		"""Record money in against a function (Advance / Payment / Security
		Deposit / Refund).""",
		{
			"function": _p("string"),
			"amount": _p("number"),
			"mode": _p("string"),
			"kind": _p("string"),
			"reference": _p("string"),
		},
		required=("function", "amount"),
		mutating=True,
		group="Banquets",
	),
	_t(
		"banquet_status",
		"banquet.set_status",
		"""Move a function along: Enquiry → Tentative → Confirmed, or out as
		Cancelled / Lost. Cancelling or losing needs a reason. Confirming takes
		the hall and will refuse a clash with another confirmed function. A
		confirmed function is completed with banquet_close_out, not here.""",
		{
			"function": _p("string"),
			"status": _p("string"),
			"reason": _p("string"),
		},
		required=("function", "status"),
		mutating=True,
		group="Banquets",
	),
	_t(
		"banquet_link_group",
		"banquet.link_group",
		"""Tie a function to a group booking at the same property so its bill
		rides the group's master folio when it is posted to the bill, or untie
		it by leaving group_booking empty. Refused once the function is billed.""",
		{
			"function": _p("string"),
			"group_booking": _p("string"),
		},
		required=("function",),
		mutating=True,
		group="Banquets",
	),
	_t(
		"banquet_quote",
		"banquet.generate_quote",
		"""Stamp a quotation - bumps the version, dates it, and returns the whole
		document so it can be read back or emailed.""",
		{"function": _p("string"), "valid_days": _p("integer")},
		required=("function",),
		mutating=True,
		group="Banquets",
	),
	_t(
		"banquet_event_order",
		"banquet.generate_beo",
		"""Issue the banquet event order - the running sheet the banquet, kitchen
		and AV teams work the day from, with the menus expanded into courses.
		Only a confirmed function gets one.""",
		{"function": _p("string")},
		required=("function",),
		mutating=True,
		group="Banquets",
	),
	_t(
		"banquet_document",
		"banquet.banquet_document",
		"""Fetch a function's paper without re-issuing it. kind: quote, contract,
		beo, pack_list, invoice. The pack list is what physically has to reach
		the hall, complimentary items included.""",
		{"function": _p("string"), "kind": _p("string")},
		required=("function",),
		group="Banquets",
	),
	_t(
		"banquet_pipeline",
		"banquet.banquet_pipeline",
		"""The banquet sales picture, month by month and by status: what's
		confirmed, what's still in play, what's outstanding, the conversion
		rate, and why business went away. Dated on the event, not the enquiry.""",
		{
			"from_date": _p("string"),
			"to_date": _p("string"),
			"months": _p("integer"),
		},
		property=True,
		group="Banquets",
	),
	_t(
		"banquet_reminders",
		"banquet.banquet_reminders",
		"""Everything that needs chasing: follow-ups gone quiet, tentative holds
		about to lapse, payments due, event orders missing before the date,
		functions confirmed with nothing received.""",
		{"days": _p("integer")},
		property=True,
		group="Banquets",
	),
	_t(
		"banquet_month",
		"banquet.month_availability",
		"""Every hall and every session across a whole month - the grid that
		answers "do you have the 14th of December?" in one look. Halls are sold
		by session (Morning / Afternoon / Evening), not by the hour, so a hall
		can take a morning conference and an evening wedding on the same day.
		month is YYYY-MM; omit for the current one.""",
		{"month": _p("string")},
		property=True,
		group="Banquets",
	),
	_t(
		"banquet_close_out",
		"banquet.close_out",
		"""Hand the hall back after the function. Records the covers actually
		served, deducts any damage from the refundable deposit - a reason is
		required, and you can't deduct more than is held - and returns the rest
		as a real refund line. Closes the function.""",
		{
			"function": _p("string"),
			"damage_amount": _p("number"),
			"damage_note": _p("string"),
			"pax_actual": _p("integer"),
			"refund_deposit": _p("integer"),
		},
		required=("function",),
		mutating=True,
		group="Banquets",
	),
	_t(
		"banquet_register",
		"banquet.banquet_register",
		"""The banquet office's books for a period. register is one of:
		functions (everything booked), quotations (what was quoted and whether
		it landed), enquiries (what came in), receipts (the cash book, by
		mode), sales (revenue rolled up by hall, event type, session and
		source).""",
		{
			"register": _p("string"),
			"from_date": _p("string"),
			"to_date": _p("string"),
		},
		property=True,
		group="Banquets",
	),
	_t(
		"banquet_menu_card",
		"banquet.menu_card",
		"""What will actually be served, course by course, with no prices on it
		 -  the sheet the customer signs off and the kitchen cooks from.""",
		{"function": _p("string")},
		required=("function",),
		group="Banquets",
	),
	_t(
		"banquet_receipt_document",
		"banquet.receipt_document",
		"""One receipt as a document the customer can keep, with the amount in
		words and the running balance on the function.""",
		{"function": _p("string"), "receipt": _p("string")},
		required=("function", "receipt"),
		group="Banquets",
	),
	# ── F&B / POS ────────────────────────────────────────────────────────
	_t(
		"pos_outlets",
		"pos.outlets",
		"List F&B outlets (restaurant, bar, room service) for this property.",
		{},
		property=True,
		group="F&B",
	),
	_t(
		"pos_menu",
		"pos.pos_menu",
		"Menu items for an outlet (with courses, prices, allergens).",
		{"outlet": _p("string")},
		required=("outlet",),
		group="F&B",
	),
	_t(
		"pos_table_map",
		"pos.table_map",
		"Floor plan: tables with occupancy, open checks, and reservations.",
		{"outlet": _p("string")},
		required=("outlet",),
		group="F&B",
	),
	_t(
		"pos_open_orders",
		"pos.open_orders",
		"Open POS checks at an outlet.",
		{"outlet": _p("string")},
		required=("outlet",),
		group="F&B",
	),
	_t(
		"pos_order_detail",
		"pos.order_detail",
		"""One POS order: items, KOTs, totals, payment state, who served it
		(served_by) and who settled it (cashier), and each line's kitchen
		times (fired_at, started_at, prepared_at, picked_up_at).""",
		{"order": _p("string")},
		required=("order",),
		group="F&B",
	),
	_t(
		"pos_create_order",
		"pos.create_order",
		"""Open a POS check. items = [{item, qty, notes?}]. Optionally bind
		table_no and/or a room/reservation for room charge.""",
		{
			"outlet": _p("string"),
			"items": _p("array", items=_p("object")),
			"table_no": _p("string"),
			"room": _p("string"),
			"reservation": _p("string"),
			"guests": _p("integer"),
			"customer_name": _p("string"),
			"customer_phone": _p("string"),
			"order_type": _p("string"),
			"notes": _p("string"),
		},
		required=("outlet", "items"),
		property=True,
		mutating=True,
		group="F&B",
	),
	_t(
		"pos_add_items",
		"pos.add_items",
		"Add items to an open POS order. items = [{item, qty, notes?}].",
		{
			"order": _p("string"),
			"items": _p("array", items=_p("object")),
		},
		required=("order", "items"),
		mutating=True,
		group="F&B",
	),
	_t(
		"pos_confirm_order",
		"pos.confirm_order",
		"Confirm a draft order so it can be fired to the kitchen.",
		{"order": _p("string")},
		required=("order",),
		mutating=True,
		group="F&B",
	),
	_t(
		"pos_fire_kot",
		"pos.fire_kot",
		"Fire a kitchen order ticket (whole check or one course).",
		{"order": _p("string"), "course": _p("string")},
		required=("order",),
		mutating=True,
		group="F&B",
	),
	_t(
		"pos_send_order",
		"pos.send_order",
		"""Open a new POS check and send it straight to the kitchen in one
		step (create, confirm and fire the KOT). Use this for a normal order;
		pos_create_order is for a check you will fire later. items = [{item,
		qty, notes?}]. Optionally bind table_no and/or a room/reservation.""",
		{
			"outlet": _p("string"),
			"items": _p("array", items=_p("object")),
			"table_no": _p("string"),
			"room": _p("string"),
			"reservation": _p("string"),
			"guests": _p("integer"),
			"order_type": _p("string"),
			"customer_name": _p("string"),
			"customer_phone": _p("string"),
			"delivery_address": _p("string"),
			"allergy_note": _p("string"),
			"notes": _p("string"),
			"waiter": _p("string", description="who serves the table; blank = the captain"),
		},
		required=("outlet", "items"),
		property=True,
		mutating=True,
		group="F&B",
	),
	_t(
		"pos_send_round",
		"pos.send_round",
		"Add another round to an open POS check and fire it to the kitchen in one step. items = [{item, qty, notes?}].",
		{
			"order": _p("string"),
			"items": _p("array", items=_p("object")),
		},
		required=("order", "items"),
		mutating=True,
		group="F&B",
	),
	_t(
		"pos_kitchen_queue",
		"pos.kitchen_queue",
		"KDS view of the property's kitchen tickets (optional outlet): open bills, "
		"paid, room-charged and complimentary ones with dishes still to make, and "
		"tickets made ready in the last 15 minutes. Each item's state is cooking, "
		"held, cancelled or done; a ticket with every item done is finished.",
		{"outlet": _p("string")},
		property=True,
		group="F&B",
	),
	_t(
		"pos_pay_order",
		"pos.pay_order",
		"""Settle a POS check. mode: a payment mode the property offers (Cash, Card, ...) or Room Charge.
		Confirm the total with staff before calling.""",
		{"order": _p("string"), "mode": _p("string"),
		 "card_network": CARD_NETWORK_PARAM, "card_last4": CARD_LAST4_PARAM},
		required=("order", "mode"),
		mutating=True,
		group="F&B",
	),
	_t(
		"pos_orders",
		"pos.orders_list",
		"""Bills at an outlet for a day (default today) or a date range of up
		to 31 days, newest first, each with its state: open (not sent to the
		kitchen), sent, paid, room (posted to a room folio), nc, closed or
		cancelled. Viewing today also lists bills still open from earlier
		days. q searches bill/KOT number, table, room and customer.""",
		{
			"outlet": _p("string"),
			"date": _p("string", description="YYYY-MM-DD; default today"),
			"to_date": _p("string", description="YYYY-MM-DD, end of a range"),
			"q": _p("string"),
			"state": _p("string", enum=["open", "sent", "paid", "room", "nc",
			                            "closed", "cancelled"]),
		},
		required=("outlet",),
		group="F&B",
	),
	_t(
		"pos_cancel_order",
		"pos.cancel_order",
		"""Cancel an open POS bill that has nothing sent to the kitchen yet,
		with a reason (kept on the bill and in the activity log; the table is
		freed). Refused once any item was fired: food the kitchen started is
		voided by a supervisor at the till, never by an agent. Check with
		pos_order_detail first (kitchen_lines must be 0).""",
		{"order": _p("string"), "reason": _p("string")},
		required=("order", "reason"),
		mutating=True,
		group="F&B",
	),
	_t(
		"pos_move_room_bill",
		"pos.move_room_bill",
		"""Move a restaurant bill that was charged to the wrong room onto the
		right in-house room, the same business day it was posted, with a
		reason. The charge leaves the first guest's bill and lands on the
		right guest's (liquor never on a company bill). Confirm the room with
		the user first.""",
		{"order": _p("string"), "room": _p("string"), "reason": _p("string")},
		required=("order", "room", "reason"),
		mutating=True,
		group="F&B",
	),
	_t(
		"pos_remove_item",
		"pos.remove_item",
		"""Remove one line that has not been sent to the kitchen from an open
		POS bill (row id from pos_order_detail). Lines the kitchen already has
		are refused, and so is the last line (cancel the bill instead).""",
		{"order": _p("string"), "item_row": _p("string")},
		required=("order", "item_row"),
		mutating=True,
		group="F&B",
	),
	# ── External POS (third-party till posting to a room) ────────────────
	_t(
		"pos_room_lookup",
		"pos_interface.pos_room_lookup",
		"""Find an in-house guest to charge: by room number and/or last name
		(2+ letters). Only checked-in stays at this property; returns room,
		guest name, reservation and departure date.""",
		{"room": _p("string"), "last_name": _p("string")},
		property=True,
		group="F&B",
	),
	_t(
		"pos_post_room_charge",
		"pos_interface.pos_post_room_charge",
		"""Post an outlet ticket (bar, spa, restaurant on another POS) to an
		in-house guest's bill. ticket_id is the POS check number and makes the
		call safe to retry: the same ticket is never posted twice. The billing
		rules pick the folio; alcohol (is_alcohol=true) always goes to the
		guest's own folio. Confirm the amount with staff before calling.""",
		{"ticket_id": _p("string"), "amount": _p("number"),
		 "description": _p("string"), "room": _p("string"),
		 "reservation": _p("string"),
		 "charge_type": _p("string", enum=["Food & Beverage", "Minibar",
		                                   "Laundry", "Spa", "Misc"]),
		 "is_alcohol": _p("boolean"), "outlet_name": _p("string")},
		required=("ticket_id", "amount", "description"),
		property=True,
		mutating=True,
		bools=("is_alcohol",),
		group="F&B",
	),
	# ── Laundry ──────────────────────────────────────────────────────────
	_t(
		"laundry_board",
		"laundry.laundry_board",
		"Laundry ops board: pickups, in-plant, ready, deliveries outstanding.",
		{},
		property=True,
		group="Laundry",
	),
	_t(
		"laundry_rates",
		"laundry.laundry_rates",
		"Rate card for laundry items and service types at this property.",
		{},
		property=True,
		group="Laundry",
	),
	_t(
		"laundry_collect",
		"laundry.collect_laundry",
		"""Collect guest laundry. items = [{item_name, service_type, qty}].
		Bills from the rate card; express=true for rush. Pass order to fill
		a prior pickup request.""",
		{
			"room": _p("string"),
			"items": _p("array", items=_p("object")),
			"express": _p("boolean"),
			"order": _p("string"),
			"notes": _p("string"),
		},
		required=("items",),
		property=True,
		mutating=True,
		bools=("express",),
		group="Laundry",
	),
	_t(
		"laundry_status",
		"laundry.laundry_status",
		"""Advance a laundry bag: Collected → In Process → Ready (one step
		at a time). Use laundry_deliver to finish.""",
		{"order": _p("string"), "status": _p("string")},
		required=("order", "status"),
		mutating=True,
		group="Laundry",
	),
	_t(
		"laundry_deliver",
		"laundry.deliver_laundry",
		"Mark laundry delivered to the guest/room; posts any final charges.",
		{"order": _p("string"), "shortage_note": _p("string")},
		required=("order",),
		mutating=True,
		group="Laundry",
	),
	_t(
		"rooms_board",
		"rooms.rooms_board",
		"""Every room today: housekeeping status, occupancy, the in-house
		guest, who arrives or leaves today, whether the room is held out of
		service, and its open housekeeping task. Read-only.""",
		{},
		property=True,
	),
	_t(
		"room_detail",
		"rooms.room_detail",
		"""One room right now: its type and features, housekeeping status,
		the guest in it (with balance), the next arrival, active out-of-service
		holds and open housekeeping tasks. room is the room id (see
		rooms_board). Read-only.""",
		{"room": _p("string")},
		required=("room",),
	),
	_t(
		"room_availability",
		"rooms.room_availability",
		"""One room night by night (up to 31 days): booked (by whom), held out
		of service, or free. Read-only.""",
		{"room": _p("string"), "start_date": _p("string", format="date"),
		 "days": _p("integer")},
		required=("room",),
	),
	_t(
		"room_history",
		"rooms.room_history",
		"""Who stayed in a room lately (nights, room revenue), who cleaned and
		inspected it and when, its service tickets, and guests moved in or out
		of it. Read-only.""",
		{"room": _p("string"), "limit": _p("integer")},
		required=("room",),
	),
	_t(
		"room_insights",
		"rooms.room_insights",
		"""Per-room numbers for the last 7, 30, 90, 180 or 365 nights: room
		nights and occupancy, posted room revenue, out-of-service nights and
		average cleaning time, with the most and least used rooms. Or pass
		from_date / to_date (up to 365 days) instead of days. Read-only.""",
		{"days": _p("integer"), "from_date": _p("string", format="date"),
		 "to_date": _p("string", format="date")},
		property=True,
	),
	_t(
		"manager_flash",
		"reports.manager_flash",
		"""The daily flash: yesterday's occupancy, ADR, RevPAR and revenue,
		month to date, today's movement, collections by mode and the 7-day
		outlook. date YYYY-MM-DD; pass from_date for a range ending on date.
		Read-only.""",
		{"date": _p("string", format="date"), "from_date": _p("string", format="date")},
		property=True,
		group="Briefings",
	),
	_t(
		"business_date",
		"reports.business_date",
		"""The property's open business date (the day the next night audit
		closes) and today's calendar date. Read-only.""",
		{},
		property=True,
		group="Briefings",
	),
	_t(
		"kpi_snapshots",
		"reports.kpi_snapshots",
		"""Daily KPI snapshots of closed business dates, written once at night
		audit and equal to the manager flash for each date: occupancy, ADR,
		RevPAR, revenue by group, collections by mode and the AR balance.
		from_date..to_date YYYY-MM-DD, both included, at most 366 days. A date
		not yet closed has no snapshot. Read-only.""",
		{"from_date": _p("string", format="date"), "to_date": _p("string", format="date")},
		required=("from_date",),
		property=True,
		group="Briefings",
	),
	_t(
		"night_audit_report",
		"audit_report.night_audit_report",
		"""The night audit report for a business date (default: the last one
		closed): room nights, occupancy, ADR, RevPAR, food and beverage apart,
		each outlet, banquets, meal plans and minibar, other income, for the
		day, month to date and year to date from the start of the property's
		financial year, and the guest, advance and city ledger balances
		brought and carried forward. Read-only.""",
		{"date": _p("string", format="date")},
		property=True,
		group="Briefings",
	),
	_t(
		"cashier_shift_report",
		"cashier.shift_report",
		"""What each cashier took on a business date (or business_date to
		to_date), by payment mode. Read-only.""",
		{"business_date": _p("string", format="date"),
		 "to_date": _p("string", format="date")},
		property=True,
		group="Billing",
	),
	_t(
		"voids_allowances_report",
		"reports.void_allowance_report",
		"""Every void and allowance in a date range, with who did it and why.
		Read-only.""",
		{"from_date": _p("string", format="date"),
		 "to_date": _p("string", format="date")},
		required=("from_date", "to_date"),
		property=True,
		group="Billing",
	),
	_t(
		"sla_report",
		"reports.sla_report",
		"""Guest request (ticket) SLA over a date range: resolution and breach
		rates by category and priority, and the overdue queue. Read-only.""",
		{"from_date": _p("string", format="date"),
		 "to_date": _p("string", format="date")},
		required=("from_date", "to_date"),
		property=True,
		group="Ops",
	),
	_t(
		"outlets",
		"pos.outlets",
		"""The property's restaurants, bars and other outlets. Call before
		outlet_dashboard or wastage_report to get an outlet id. Read-only.""",
		{},
		property=True,
		group="F&B",
	),
	_t(
		"outlet_dashboard",
		"pos.outlet_dashboard",
		"""One outlet's day: sales, bills, covers, average bill, by order type
		and tender, open bills, NC / voids / cancellations, kitchen times.
		Pass to_date for a range starting on date. Read-only.""",
		{"outlet": _p("string"), "date": _p("string", format="date"),
		 "to_date": _p("string", format="date")},
		required=("outlet",),
		group="F&B",
	),
	_t(
		"wastage_report",
		"inventory.wastage_report",
		"""Food cooked and then voided over the last N days (default 30), with
		its cost; optionally for one outlet. Read-only.""",
		{"outlet": _p("string"), "days": _p("integer")},
		property=True,
		group="F&B",
	),
	_t(
		"list_report_packs",
		"custom_reports.list_report_packs",
		"""Department report packs (Front Office, Housekeeping, F&B, Hotel
		Manager) with the sections this user's roles may see. Read-only.""",
		{},
		property=True,
		module="",
	),
	_t(
		"run_report_pack",
		"custom_reports.run_report_pack",
		"""Run a department pack (id from list_report_packs) for a date range;
		defaults to the last 7 days. format=json (default) or html.
		Read-only.""",
		{"pack": _p("string"), "from_date": _p("string", format="date"),
		 "to_date": _p("string", format="date"), "format": _p("string"),
		 "lang": _p("string")},
		required=("pack",),
		property=True,
		module="",
	),
	_t(
		"list_report_datasets",
		"custom_reports.list_report_datasets",
		"""Whitelisted custom-report datasets (arrivals, occupancy, payments,
		etc.) with allowed columns and filter ops. Use before save_custom_report
		or run_custom_report. Read-only.""",
		{},
		property=True,
		group="Billing",
		module="",  # each dataset checks its own module
	),
	_t(
		"list_custom_reports",
		"custom_reports.list_custom_reports",
		"""Saved custom reports for this property that the user can open.
		Read-only.""",
		{},
		property=True,
		group="Billing",
		module="",
	),
	_t(
		"save_custom_report",
		"custom_reports.save_custom_report",
		"""Create or update a saved custom report: title, dataset id, columns
		(JSON array of field ids), filters (JSON array of
		{field, op, value}), optional share/schedule/recipients. Pass name to
		update. Only catalog field ids - never invent SQL.""",
		{
			"title": _p("string"),
			"dataset": _p("string"),
			"columns": _p("string"),
			"filters": _p("string"),
			"is_shared": _p("integer"),
			"schedule_frequency": _p("string"),
			"schedule_time": _p("string"),
			"schedule_weekday": _p("string"),
			"recipients": _p("string"),
			"name": _p("string"),
		},
		required=("title", "dataset"),
		property=True,
		mutating=True,
		group="Billing",
		module="",
	),
	_t(
		"run_custom_report",
		"custom_reports.run_custom_report",
		"""Run a saved custom report (name) or an ad-hoc definition (dataset +
		columns/filters). from_date / to_date YYYY-MM-DD. format=json (default),
		csv, or html. Prefer json for agents. Read-only.""",
		{
			"name": _p("string"),
			"dataset": _p("string"),
			"from_date": _p("string", format="date"),
			"to_date": _p("string", format="date"),
			"columns": _p("string"),
			"filters": _p("string"),
			"format": _p("string"),
			"lang": _p("string"),
		},
		property=True,
		group="Billing",
		module="",
	),
	_t(
		"email_custom_report",
		"custom_reports.email_custom_report",
		"""Run a custom report and email a CSV (or HTML) attachment to
		comma-separated recipients. Pass name for a saved report, or dataset
		(+ columns/filters) for ad-hoc. from_date / to_date optional (defaults
		to yesterday).""",
		{
			"recipients": _p("string"),
			"name": _p("string"),
			"dataset": _p("string"),
			"from_date": _p("string", format="date"),
			"to_date": _p("string", format="date"),
			"columns": _p("string"),
			"filters": _p("string"),
			"attach_format": _p("string"),
			"lang": _p("string"),
		},
		required=("recipients",),
		property=True,
		mutating=True,
		group="Billing",
		module="",
	),
	# Guest reviews and channel messages (#537), through the channel manager
	_t(
		"list_guest_reviews",
		"guest_inbox.reviews",
		"""Guest reviews from the booking channels, newest first: source, score out
		of 10, text, the linked stay (reservation), reply_status (Not replied, Draft,
		Replied, Failed), the draft and the reply sent.""",
		{
			"reply_status": _p("string", enum=["Not replied", "Draft", "Replied", "Failed"]),
			"reservation": _p("string"),
			"limit": _p("integer"),
		},
		property=True,
	),
	_t(
		"draft_review_reply",
		"guest_inbox.draft_review_reply",
		"""Write a reply draft for a review in a style (formal, friendly or casual):
		topics from the review text, tone from the score, stay details from the
		linked reservation. Nothing is sent - show the draft to the user.""",
		{"review": _p("string"), "style": _p("string", enum=["formal", "friendly", "casual"])},
		required=("review",),
		mutating=True,
	),
	_t(
		"send_review_reply",
		"guest_inbox.send_review_reply",
		"""Send the reply to a review through the channel manager. Only after the
		user has read and approved the exact text; pass that text. Refused for the
		Kamra Agent: a person approves every reply.""",
		{"review": _p("string"), "text": _p("string")},
		required=("review", "text"),
		mutating=True,
	),
	_t(
		"list_channel_message_threads",
		"guest_inbox.message_threads",
		"""Guest conversations from the booking channels, one per stay: guest,
		channel, the last message and when.""",
		{},
		property=True,
	),
	_t(
		"read_channel_messages",
		"guest_inbox.reservation_messages",
		"""A stay's messages with the guest on its booking channel, oldest first.""",
		{"reservation": _p("string")},
		required=("reservation",),
	),
	_t(
		"send_channel_message",
		"guest_inbox.send_reservation_message",
		"""Send a message to the guest of a stay through the booking channel it
		came from. Confirm the text with the user first.""",
		{"reservation": _p("string"), "text": _p("string")},
		required=("reservation", "text"),
		mutating=True,
	),
	# Rate parity and content push (#559)
	_t(
		"list_channel_connections",
		"channel_manager.connection_status",
		"""This property's channel-manager connections (Channex, STAAH, AioSell):
		id, provider, active, mapped room types and the last availability push.
		Use the id with channel_rate_parity and push_channel_content.""",
		{},
		property=True,
		group="Channels",
	),
	_t(
		"channel_rate_parity",
		"channel_manager.rate_parity",
		"""Rate parity breaks on one channel-manager connection: per mapped room
		type, rate plan and day, the rate Kamra last sent against the rate the
		channel manager holds and sends on to the OTAs. A break has channel_rate
		null when the channel manager has no rate for that day. supported is
		false when the provider cannot report its rates (only Channex can).""",
		{
			"connection": _p("string", description="Connection id, e.g. CMC-00001 (see list_channel_connections)."),
			"date_from": _p("string", format="date", description="First day; default today."),
			"days": _p("integer", description="Days to check, 1-90; default 30."),
		},
		required=("connection",),
		group="Channels",
	),
	_t(
		"push_channel_content",
		"channel_manager.push_content",
		"""Send the property's and each mapped room type's description, photos
		and amenities to the channel manager. Kamra's photos replace the photos
		held there. Returns a report row per item with status accepted or
		rejected and the reason. supported is false when the provider has no
		content API (only Channex has one).""",
		{"connection": _p("string", description="Connection id, e.g. CMC-00001 (see list_channel_connections).")},
		required=("connection",),
		mutating=True,
		group="Channels",
	),
	# AI guest booking (#228): only a `guest.booking` service account sees
	# these (kamra.guest_booking); the booking engine prices and holds
	_t(
		"guest_search_stay",
		"guest_booking.search",
		"""Rooms free for a guest's stay with the real total per meal plan and what is
		due now under the hotel's payment policy. Always search before holding.""",
		{
			"check_in_date": _p("string", format="date"),
			"check_out_date": _p("string", format="date"),
			"adults": _p("integer"),
			"children": _p("integer"),
			"child_ages": _p("array", items=_p("integer")),
			"voucher_code": _p("string"),
		},
		required=("check_in_date", "check_out_date"),
		property=True,
		group="Channels",
	),
	_t(
		"guest_hold_booking",
		"guest_booking.hold",
		"""Book the stay for the guest (name and phone required). If nothing is due now the
		hotel confirms it at once; otherwise it is held until hold_expires_on - send
		guest_payment_link before then. Pass an idempotency_key so a retry can't book twice.""",
		{
			"room_type": _p("string"),
			"check_in_date": _p("string", format="date"),
			"check_out_date": _p("string", format="date"),
			"guest_name": _p("string"),
			"phone": _p("string"),
			"email": _p("string"),
			"adults": _p("integer"),
			"children": _p("integer"),
			"child_ages": _p("array", items=_p("integer")),
			"meal_plan": _p("string"),
			"special_requests": _p("string"),
			"voucher_code": _p("string"),
			"idempotency_key": IDEMPOTENCY_KEY_PARAM,
		},
		required=("room_type", "check_in_date", "check_out_date", "guest_name", "phone"),
		property=True,
		mutating=True,
		group="Channels",
	),
	_t(
		"guest_payment_link",
		"guest_booking.payment_link",
		"""A payment link (the hotel's gateway) for the advance still due on a booking this
		connection made. Paying it confirms the booking.""",
		{"reservation": _p("string")},
		required=("reservation",),
		mutating=True,
		group="Channels",
	),
	_t(
		"guest_confirm_booking",
		"guest_booking.confirm",
		"""Confirm a held booking - refused until the advance is paid (or nothing was due).""",
		{"reservation": _p("string")},
		required=("reservation",),
		mutating=True,
		group="Channels",
	),
	_t(
		"guest_booking_status",
		"guest_booking.status",
		"""Status, dates, total, advance paid and still due, and hold expiry of a booking
		this connection made.""",
		{"reservation": _p("string")},
		required=("reservation",),
		group="Channels",
	),
	_t(
		"agent_recommendations",
		"agents_api.decisions",
		"""What Kamra's built-in engines recommend (room allocation, demand
		pricing, come-back messages, cancellation risk, overbooking level,
		group pickup, receivables chase order), newest first, each with its reason,
		confidence, the records it read and its status. By default those
		waiting for a person (status Pending); status All lists every one. Read-only:
		show them to the user, then call agent_decide with their answer.""",
		{"status": _p("string", enum=["All", "Pending", "Executed", "Approved", "Rejected",
		                              "Reverted", "Superseded", "Failed"]),
		 "engine": _p("string", enum=["room_allocation", "demand_rate", "winback_draft",
		                              "cancellation_risk", "overbooking_level", "group_pickup",
		                              "receivables_chase"]),
		 "limit": _p("integer")},
		property=True,
		group="Agents",
	),
	_t(
		"agent_decision_detail",
		"agents_api.decision_detail",
		"""One engine decision: its inputs, the action, the reason, the records
		it read and what became of it.""",
		{"decision": _p("string")},
		required=("decision",),
		group="Agents",
	),
	_t(
		"agent_decide",
		"agents_api.decide",
		"""Approve (approve=1) or reject (approve=0) a pending engine
		recommendation, as the user asked. Approving carries it out now under
		the user's own rights, through the same check a person's change gets
		(a price inside the Rate Guardrails, a room still free); a refusal
		leaves the decision Failed with the reason. Approving a come-back
		message sends it to the guest. Only ever on the user's say-so.""",
		{"decision": _p("string"),
		 "approve": _p("integer", description="1 = approve and carry out, 0 = reject."),
		 "note": _p("string", description="Optional reason, kept with a rejection.")},
		required=("decision",),
		mutating=True,
		group="Agents",
	),
	_t(
		"cancellation_risk",
		"revenue_advice.cancellation_risk",
		"""Stays due to arrive in the next `days` (default 30), most likely to
		cancel first: each with its chance, the factors behind it (lead time,
		channel, deposit, returning guest, stay length) and their effect, and
		whether the rates come from the property's own history. Read-only.""",
		{"days": _p("integer")},
		property=True,
		group="Revenue",
	),
	_t(
		"overbooking_levels",
		"revenue_advice.overbooking_levels",
		"""Per night for the next `days` (default 30): rooms, stays on the books,
		how many may cancel or not turn up, the rooms safe to sell over
		capacity and the property's overbooking limit. Advice only: nothing
		changes. Read-only.""",
		{"days": _p("integer")},
		property=True,
		group="Revenue",
	),
	_t(
		"group_pickup_forecast",
		"revenue_advice.group_pickup",
		"""Each confirmed group block still to arrive: rooms blocked and picked
		up, expected final pickup from past groups, and the rooms to release
		before the cutoff. Read-only.""",
		{},
		property=True,
		group="Groups",
	),
	_t(
		"receivables_chase_order",
		"revenue_advice.receivables_chase",
		"""Company bills in the order to chase them: a 0-100 score out of amount
		overdue (40), age (30), credit limit used (15) and payment habit (15),
		with each part and a one-line reason. Read-only.""",
		{},
		property=True,
		group="Billing",
	),
)

BY_NAME: dict[str, ToolSpec] = {t.name: t for t in TOOLS}
TOOL_COUNT = len(TOOLS)
INSTRUCTIONS = (
	"You are operating a hotel through Kamra PMS. Money and "
	"availability are computed by the PMS, never estimate them "
	"yourself - always quote before booking. Confirm irreversible "
	"actions (checkout, cancelling a stay, closing a folio) with the "
	"user first. A quote's deposit_required is the refundable security "
	"deposit, collected at check-in; it never blocks a booking. To skip "
	"it, book first, then call waive_security_deposit with the user's "
	"reason."
)

def input_schema(spec: ToolSpec) -> dict[str, Any]:
	schema: dict[str, Any] = {"type": "object", "properties": spec.parameters}
	if spec.required:
		schema["required"] = list(spec.required)
	return schema


# Writes that can't simply be undone: MCP clients may ask before each one
DESTRUCTIVE = frozenset({
	"cancel_booking", "cancel_itinerary", "decline_booking_request", "check_out", "early_departure",
	"void_charge", "close_folio", "waive_security_deposit", "pos_cancel_order", "pos_remove_item",
	"pos_move_room_bill", "delete_hurdle_rate",
	"run_night_audit", "recover_stuck_business_date",
})
# Writes where the same call twice has the effect of one (idempotency keys,
# set-to-value, once per business date)
IDEMPOTENT = frozenset({
	"create_booking", "create_itinerary", "add_to_waitlist", "pickup_group_room", "set_late_arrival",
	"set_room_hk_status", "hk_bulk_update", "set_room_rate", "save_hurdle_rate", "update_holiday_package", "run_night_audit", "rebuild_audit_pack",
	"assign_rooms_apply", "open_guest_bills",
	"create_ar_account", "update_ar_account", "record_ar_payment",
	"request_room_check",
	"guest_hold_booking", "guest_confirm_booking", "update_guest_name",
})
# Tools that reach someone outside Kamra (a message to the guest)
OPEN_WORLD = frozenset({"send_payment_link", "send_deposit_link", "guest_payment_link",
                        # approving a come-back message sends it
                        "agent_decide"})
# Writes that record or move money: payments, refunds, deposits, waivers
MONEY = frozenset({
	"record_payment", "refund_payment", "record_trip_advance", "record_ar_payment",
	"settle_group_bill", "banquet_record_receipt", "pos_pay_order",
	"collect_security_deposit", "waive_security_deposit", "apply_allowance",
})
READ, WRITE, SENSITIVE_WRITE = "read", "write", "sensitive_write"
_TITLE_WORDS = {"hk": "HK", "pos": "POS", "kot": "KOT", "id": "ID", "ar": "AR"}


def tool_title(name: str) -> str:
	words = [_TITLE_WORDS.get(w, w) for w in name.split("_")]
	first = words[0] if words[0].isupper() else words[0].capitalize()
	return " ".join([first, *words[1:]])


def classification(spec: ToolSpec) -> str:
	"""read, write or sensitive_write. A tool that reads and writes is a
	write; a sensitive write can't simply be undone, reaches someone outside
	Kamra, or records or moves money, so a client should ask on every use."""
	if not spec.mutating:
		return READ
	if spec.name in DESTRUCTIVE or spec.name in OPEN_WORLD or spec.name in MONEY:
		return SENSITIVE_WRITE
	return WRITE


def annotations(spec: ToolSpec) -> dict[str, Any]:
	"""MCP tool annotations, so a client can let reads run and put writes,
	and the destructive ones above all, behind an approval."""
	return {
		"title": tool_title(spec.name),
		"readOnlyHint": not spec.mutating,
		"destructiveHint": spec.mutating and spec.name in DESTRUCTIVE,
		"idempotentHint": (not spec.mutating) or spec.name in IDEMPOTENT,
		"openWorldHint": spec.name in OPEN_WORLD,
	}


def mcp_tool_list(allowed: list[ToolSpec] | None = None) -> list[dict[str, Any]]:
	out = []
	for spec in allowed if allowed is not None else TOOLS:
		out.append(
			{
				"name": spec.name,
				"title": tool_title(spec.name),
				"description": spec.description,
				"inputSchema": input_schema(spec),
				"annotations": annotations(spec),
				"_meta": {"kamra/classification": classification(spec)},
			}
		)
	return out


def prepare_arguments(spec: ToolSpec, arguments: dict[str, Any], property: str) -> dict[str, Any]:
	"""Map MCP arguments onto the Kamra API kwargs."""
	clean: dict[str, Any] = dict(spec.extra)
	for key in spec.parameters:
		if key not in arguments:
			continue
		value = arguments[key]
		if value in ("", None):
			continue
		if key in spec.bool_as_int:
			value = 1 if value in (True, 1, "1", "true", "True") else 0
		clean[key] = value
	if spec.inject_property and "property" not in clean:
		clean["property"] = property
	elif spec.inject_property and not clean.get("property"):
		clean["property"] = property
	return clean


def resolve_endpoint(dotted: str):
	import importlib

	module, attr = dotted.split(".", 1)
	return getattr(importlib.import_module(f"kamra.{module}"), attr)


def tool_allowed(spec: ToolSpec, roles: set[str] | None = None) -> bool:
	"""The endpoint's own gate: for the signed-in user, Frappe's permission
	check on the endpoint's (doctype, permission type) - so Role Permission
	Manager edits change the tool list too; for an explicit role set (tests,
	previews), whether any of those roles holds that permission."""
	fn = resolve_endpoint(spec.dotted)
	perm = getattr(fn, "_kamra_perm", None)
	if roles is None and perm:
		import frappe

		return frappe.has_permission(*perm, ignore_share_permissions=True)
	allowed = getattr(fn, "_kamra_roles", None)
	if not allowed:
		return True
	if roles is None:
		import frappe

		roles = set(frappe.get_roles())
	return bool(set(roles) & set(allowed))


def module_allowed(spec: ToolSpec, modules: set[str] | None = None,
                   property: str | None = None) -> bool:
	"""Property.enabled_modules gate. Tools with module=None always pass."""
	if not spec.module:
		return True
	if modules is None:
		if not property:
			return True
		from kamra.api import enabled_modules

		modules = set(enabled_modules(property))
	return spec.module in modules


def allowed_tools(
	roles: set[str] | None = None,
	property: str | None = None,
	modules: set[str] | None = None,
) -> list[ToolSpec]:
	"""Tools visible to this identity: role ∩ property modules."""
	if modules is None and property:
		from kamra.api import enabled_modules

		modules = set(enabled_modules(property))
	return [
		spec
		for spec in TOOLS
		if tool_allowed(spec, roles) and module_allowed(spec, modules)
	]


def is_replay(result: Any) -> bool:
	"""True when a write returned an existing record instead of making one
	(idempotency-key replay or a caught duplicate): nothing was executed, so
	no "Executed" audit row is written for it."""
	return isinstance(result, dict) and bool(
		result.get("idempotent_replay") or result.get("duplicate_of_recent"))


def call_tool(spec: ToolSpec, arguments: dict[str, Any], property: str) -> Any:
	"""Run a tool as the current Frappe user. Mutating calls are logged."""
	import frappe

	from kamra.authz import assert_args_in_property
	from kamra.savings import log_action

	if not tool_allowed(spec):
		frappe.throw("Your role doesn't include this action.", frappe.PermissionError)
	if not module_allowed(spec, property=property):
		frappe.throw(
			f"This property does not have the '{spec.module}' module enabled.",
			frappe.PermissionError,
		)
	from kamra.guest_contact import drop_masked, for_viewer
	fn = resolve_endpoint(spec.dotted)
	kwargs = prepare_arguments(spec, drop_masked(arguments or {}), property)
	# the property switches were checked for the grant's property only
	assert_args_in_property(kwargs, property)
	# the channel doubles as the "agent call" flag the cashier PIN and the
	# booking duplicate guard read
	prev, frappe.flags.kamra_agent_call = frappe.flags.kamra_agent_call, "MCP"
	try:
		result = fn(**kwargs)
	finally:
		frappe.flags.kamra_agent_call = prev
	if spec.mutating and not is_replay(result):
		log_action(
			"mcp_" + spec.name,
			"Property",
			property,
			property,
			rationale=frappe.as_json(kwargs)[:400],
			agent_name="Claude (MCP)",
			channel="MCP",
		)
	# the reply travels as a JSON string the response hook can't see into
	return for_viewer(result)
