"""Settings hub - one registry for everything a property configures.

Each module (Front Desk, Housekeeping, F&B, ...) owns a page of settings.
A setting lives in one of three stores:

  property  - a field on the Property doc (identity, policies, tax slabs)
  kv        - a Property Setting row, for knobs that used to be constants
              (HK SLA minutes, PIN lockout, banquet margins, ...)
  turnover  - the property's default Turnover Profile

Code reads a value with `get_setting(property, key)`; the UI reads the
schema with `settings_schema` and writes with `save_settings`, which
checks the module's editor roles, validates against the registry and
logs every change to the Activity log. Nothing else should write these.
"""

import json
from dataclasses import dataclass, field

import frappe
from frappe import _

from kamra.authz import ADMIN, assert_property_access, require_perm

CACHE_KEY = "kamra_settings"


@dataclass(frozen=True)
class S:
	key: str
	label: str
	type: str = "text"  # text|number|time|check|select|textarea|image|email|password
	default: object = None
	store: str = "kv"  # property|kv|turnover|secret
	hint: str = ""
	options: tuple = ()
	options_source: str = ""  # countries|timezones - filled by the client
	min: float | None = None
	max: float | None = None
	unit: str = ""  # shown after a number input: min, %, days, x


@dataclass(frozen=True)
class Section:
	id: str
	title: str
	description: str
	settings: tuple
	countries: tuple = ()  # shown only for a property in one of these; empty = everywhere


@dataclass(frozen=True)
class Module:
	id: str  # = the app slug in enabled_modules where one exists
	title: str
	description: str
	editors: tuple  # roles that may change it (admins always may)
	sections: tuple = ()
	group: str = "modules"  # organisation|modules
	toggle: bool = False  # can be switched off in enabled_modules
	related: tuple = field(default_factory=tuple)  # (label, route)


P = "property"
HOTEL_MODES = ("Simple", "Advanced")
SLA_HINT = "Minutes from creation until the task counts as overdue."

MODULES: tuple[Module, ...] = (
	# --- organisation ------------------------------------------------------
	Module(
		"general", "Property", "Identity, location and contact details - printed on invoices and the GRC.",
		editors=("Hotel Admin",), group="organisation",
		sections=(
			Section("identity", "Identity", "", (
				S("property_name", "Property name", store=P,
				  hint="Renames the property everywhere. The booking page link follows it unless you set your own page address."),
				S("legal_name", "Legal name", store=P, hint="As registered - printed on invoices."),
				S("short_code", "Short code", store=P,
				  hint="2 to 6 letters or digits in allowance voucher numbers (ALW-SR-26-00001). Changing it starts a new voucher series. Invoice numbers keep their own series."),
				S("property_kind", "Property kind", "select", store=P, options=("Hotel", "Short Term Rental")),
				S("logo_url", "Logo", "image", store=P, hint="Square, 512px+ - PNG or SVG with transparency looks best."),
			)),
			Section("location", "Location & locale", "Country selects the tax and invoicing pack.", (
				S("country", "Country", "select", store=P, options_source="countries",
				  hint="Tax labels, ID types, payment methods and the guest phone code follow it."),
				S("currency", "Currency", store=P, hint="ISO code, e.g. SAR, AED, USD."),
				S("timezone", "Time zone", "select", store=P, options_source="timezones",
				  hint="Hotel local clock for the night audit and timestamps."),
				S("address_line", "Address", store=P),
				S("city", "City", store=P),
				S("state", "State / region", store=P),
				S("pincode", "Postal code", store=P),
			)),
			Section("contact", "Contact & registration", "", (
				S("phone", "Phone", store=P),
				S("email", "Email", "email", store=P),
				S("website", "Website", store=P),
				S("gstin", "Tax registration number", store=P, hint="GSTIN, VAT or TRN - printed on invoices."),
				S("permit_id", "Permit / registration ID", store=P,
				  hint="Short-term rental permit or city register number - shown on the public booking page."),
				S("invoice_footer", "Invoice footer", "textarea", store=P,
				  hint="Your own lines at the foot of every invoice - e.g. CIN, bank name, account number and IFSC."),
			)),
			Section("mode", "Simple or Advanced", "", (
				S("hotel_mode", "Mode", "select", "Advanced", options=HOTEL_MODES,
				  hint="Simple: a short menu for a small hotel, with bookings, housekeeping, billing, "
				       "the night audit and basic reports. Advanced: the full menu. Nothing is deleted "
				       "when you change it, and search still finds every page."),
			)),
			Section("menu", "Today page", "", (
				S("simple_menu", "Short Today page", "check", 0,
				  hint="On: Today opens with arrivals, departures and rooms, without the figures at the top. "
				       "Customize on the page brings them back."),
			)),
			Section("agent_engines", "Built-in engines", "", (
				S("agent_engines_paused", "Pause all built-in engines", "check", 0,
				  hint="On: no engine recommends or acts at this property, whatever its mode. "
				       "Decisions already made stay as they are."),
			)),
		),
	),
	Module(
		"policies", "Stay policies", "Times, minimum stay and the money rules quoted at booking and enforced by cancel and the night audit.",
		editors=("Hotel Admin", "Revenue Manager"), group="organisation",
		sections=(
			Section("times", "Check-in & check-out", "", (
				S("checkin_time", "Check-in time", "time", "14:00", P),
				S("checkout_time", "Check-out time", "time", "11:00", P),
				S("auto_check_in", "Check in arrivals automatically", "check", 0, P,
				  hint="For rentals without a reception. A Confirmed stay with a room is checked in on its "
				       "arrival date at the check-in time. A missing ID, registration or payment does not "
				       "block it; they stay open on the stay. The night audit then does not mark No Shows - "
				       "set those by hand."),
				S("auto_check_out", "Check out departures automatically", "check", 0, P,
				  hint="On the departure date at the check-out time. A stay with an open balance is not "
				       "checked out; it is left for staff and flagged."),
				S("minimum_nights", "Minimum stay", "number", 1, P, min=1, max=60, unit="nights"),
			)),
			Section("cancellation", "Cancellation & no-show", "", (
				S("free_cancel_days", "Free cancellation until", "number", 1, P, min=0, max=365, unit="days before",
				  hint="Cancellations earlier than this are always free."),
				S("cancellation_fee", "Late cancellation fee", "select", "First Night", P, options=("None", "First Night", "Full Stay")),
				S("no_show_charge", "No-show charge", "select", "First Night", P, options=("None", "First Night", "Full Stay"),
				  hint="Posted automatically by the night audit."),
				S("early_departure_fee", "Early departure charge", "select", "All Nights",
				  options=("None", "One Night", "All Nights"),
				  hint="A guest checking out before the booked date: the stay is shortened and the unused "
				       "nights are charged at none, one or all of them. Finance or a Hotel Admin can "
				       "change it for one stay, with a reason."),
				S("offer_day_use", "Sell day-use (hourly) stays", "check", 1,
				  hint="Off: the booking screen has no Day use option and every booking is overnight. "
				       "Day-use stays already booked are kept."),
				S("day_use_overstay", "Day-use overstay", "select", "Next hour",
				  options=("Next hour", "Next block", "Full day"),
				  hint="When a day-use guest stays past the planned checkout time: bill the next hour, "
				       "the next block on a block plan, or switch to a full daily rate."),
			)),
			Section("deposits", "Deposits", "", (
				S("deposit_pct", "Deposit expected at booking", "number", 0, P, min=0, max=100, unit="%"),
				S("security_deposit_amount", "Security deposit", "number", 0, P, min=0),
			)),
			Section("rate_changes", "Rate changes in house",
			        "Nights already charged to the folio are never re-priced in place.", (
				S("charged_night_rate_change", "When a stay's rate changes after nights are charged", "select",
				  "Keep charged nights",
				  options=("Keep charged nights", "Credit the difference", "Correct back-dated rates"),
				  hint="Keep charged nights: charged nights keep their rate, only the nights still to come take "
				       "the new one; give any difference back as an allowance. Credit the difference: when the "
				       "new rate is lower, Kamra posts a credit for each charged night, dated today. Correct "
				       "back-dated rates: as Keep, plus Finance or a Hotel Admin can correct charged nights to "
				       "the current rate with a reason and their PIN; each night is reversed and posted again."),
			)),
		),
	),
	Module(
		"privacy", "Privacy & data", "How long guest data is kept and who guests contact about it.",
		editors=("Hotel Admin",), group="organisation",
		sections=(
			Section("retention", "Retention", "", (
				S("id_retention", "Guest ID retention", "select", "Verify & Discard", P, options=("Store", "Verify & Discard"),
				  hint="Verify & Discard masks ID numbers to the last 4 digits and deletes ID photos at checkout."),
				S("guest_retention_months", "Erase guest data after", "number", 36, P, min=0, unit="months",
				  hint="Guests with no stay for this long are erased; bills stay for the books. 0 keeps them."),
				S("message_retention_days", "Clear message text after", "number", 90, P, min=0, unit="days",
				  hint="WhatsApp and AI chat text is cleared nightly; who, when and delivery status stay. 0 keeps them."),
			)),
			Section("contact", "Grievance contact", "", (
				S("privacy_contact", "Privacy contact", store=P,
				  hint="Email or phone for access, correction or erasure requests - shown on booking and check-in pages."),
			)),
		),
	),
	# --- modules -----------------------------------------------------------
	Module(
		"front-desk", "Front Desk", "Arrivals, holds, no-shows and the day view.",
		editors=("Hotel Admin",),
		related=(("Rooms", "/rooms"), ("Room types", "/room-types")),
		sections=(
			Section("arrivals", "Arrivals", "Getting guests checked in before they reach the desk.", (
				S("require_precheckin_for_access", "Require pre-check-in before access details", "check", 0, P),
				S("precheckin_full_details", "Online check-in asks every guest for full details", "check", 0,
				  hint="Gender, date of birth, nationality, address, ID and signature for each person "
				       "staying. Off keeps the short form."),
				S("access_instructions", "Access instructions", "textarea", store=P,
				  hint="Door codes, parking, Wi-Fi. Released only after payment, deposit and (if set) pre-check-in."),
			)),
			Section("foreign_guests", "Foreign guests",
			        "For Form III, the report on foreign guests (earlier Form C).", (
				S("precheckin_foreign_details", "Ask in online check-in", "select", "Optional",
				  options=("Off", "Optional", "Required"),
				  hint="A guest with a foreign nationality is asked for their visa, where they came from and "
				       "the purpose of the visit. Optional: they may leave it for the desk. Required: they "
				       "cannot finish online check-in without it."),
			), countries=("India",)),
			Section("guest_messages", "Guest messages",
			        "Sent by themselves at each step of the stay, once per stay on each channel. "
			        "In the text you can use {guest_name}, {property_name}, {booking_ref}, {check_in}, "
			        "{check_out}, {room}, {checkin_link} and {invoice_number}. On a Meta WhatsApp line, "
			        "WhatsApp sends the templates named on the WhatsApp connection instead of this text.", (
				S("msg_confirmation_email", "Booking confirmation by email", "check", 0),
				S("msg_confirmation_whatsapp", "Booking confirmation on WhatsApp", "check", 1),
				S("msg_confirmation_subject", "Booking confirmation: subject",
				  default="Your booking at {property_name} is confirmed"),
				S("msg_confirmation_text", "Booking confirmation: text", "textarea",
				  "Hello {guest_name},\n\nYour booking {booking_ref} at {property_name} is confirmed. "
				  "Arrival {check_in}, departure {check_out}.\n\nSave time at the desk: check in "
				  "online before you arrive: {checkin_link}\n\nWe look forward to welcoming you."),
				S("msg_prearrival_email", "Pre-arrival message by email", "check", 0),
				S("auto_send_checkin_links", "Pre-arrival message on WhatsApp", "check", 0, P),
				S("prearrival_horizon_days", "Send links this far ahead", "number", 2, min=1, max=14, unit="days",
				  hint="Guests arriving within this many days who have not checked in online yet get the "
				       "pre-arrival message each morning."),
				S("msg_prearrival_subject", "Pre-arrival: subject",
				  default="Check in online before you arrive at {property_name}"),
				S("msg_prearrival_text", "Pre-arrival: text", "textarea",
				  "Hello {guest_name},\n\nWe look forward to seeing you on {check_in}. Check in online "
				  "now and skip the queue at the desk: {checkin_link}"),
				S("msg_checkin_email", "Welcome at check-in by email", "check", 0),
				S("msg_checkin_whatsapp", "Welcome at check-in on WhatsApp", "check", 0),
				S("msg_checkin_subject", "Check-in welcome: subject", default="Welcome to {property_name}"),
				S("msg_checkin_text", "Check-in welcome: text", "textarea",
				  "Hello {guest_name},\n\nWelcome to {property_name}. You are in room {room}. "
				  "If you need anything during your stay, call the front desk or reply to this message."),
				S("msg_checkout_email", "Thank-you at check-out by email", "check", 0,
				  hint="The invoice is attached to the email."),
				S("msg_checkout_whatsapp", "Thank-you at check-out on WhatsApp", "check", 0),
				S("msg_checkout_subject", "Check-out thank-you: subject",
				  default="Thank you for staying at {property_name}"),
				S("msg_checkout_text", "Check-out thank-you: text", "textarea",
				  "Hello {guest_name},\n\nThank you for staying with us at {property_name}. We hope to "
				  "welcome you again soon."),
			)),
			Section("payment_requests", "Payment requests",
			        "Asks the guest for what is still owed before arrival, with a payment link, once per "
			        "booking, by email or WhatsApp. Needs an online payment gateway. OTA prepaid, company "
			        "and group bookings are skipped. In the text you can use {amount_due} and "
			        "{payment_link} besides the guest message placeholders. On a Meta WhatsApp line, the "
			        "payment request template is sent.", (
				S("msg_payreq_email", "Payment request by email", "check", 0),
				S("msg_payreq_whatsapp", "Payment request on WhatsApp", "check", 0),
				S("payreq_pct", "Ask for this share of the stay", "number", 100, min=1, max=100, unit="%",
				  hint="100 = everything still owed. A booking source can have its own share, in "
				       "Settings > Booking sources."),
				S("payreq_days", "Ask this many days before arrival", "number", 3, min=1, max=60, unit="days"),
				S("payreq_bookings", "Ask on", "select", "All bookings",
				  options=("All bookings", "Bookings with no deposit")),
				S("payreq_min_amount", "Only when at least this much is owed", "number", 0, min=0),
				S("payreq_reminder_days", "Remind once more this many days before arrival", "number", 0,
				  min=0, max=60, unit="days", hint="0 = no reminder. Sent only if it is still unpaid."),
				S("msg_payreq_subject", "Payment request: subject",
				  default="Your stay at {property_name}: {amount_due} to pay"),
				S("msg_payreq_text", "Payment request: text", "textarea",
				  "Hello {guest_name},\n\nWe look forward to welcoming you on {check_in}. "
				  "Please pay {amount_due} for booking {booking_ref} online here: {payment_link}"),
			)),
			Section("recreation_members", "Recreation members",
			        "A reminder to members before their recreation membership ends, once per "
			        "membership. In the text you can use {customer_name}, {plan_name}, {ends_on} "
			        "and {property_name}. The email goes to the customer's email, WhatsApp to their phone.", (
				S("rec_expiry_email", "Membership ending: email", "check", 0),
				S("rec_expiry_whatsapp", "Membership ending: WhatsApp", "check", 0),
				S("rec_expiry_days", "Send it this far ahead", "number", 7, min=1, max=60, unit="days"),
				S("rec_expiry_subject", "Membership ending: subject",
				  default="Your membership at {property_name} ends on {ends_on}"),
				S("rec_expiry_text", "Membership ending: text", "textarea",
				  "Hello {customer_name},\n\nYour {plan_name} membership at {property_name} ends on "
				  "{ends_on}. Renew it at the desk to keep coming in."),
			)),
			Section("door_locks", "Door locks", "How room keys are issued at check-in and cancelled at check-out.", (
				S("door_lock_adapter", "Door lock system", "select", "manual",
				  options=("manual",),
				  hint="Manual: staff encode key cards at the lock's own encoder. Lock vendor "
				       "connectors plug in here (see the integrations docs)."),
			)),
			Section("guest_info", "Guest info at check-in",
			        "Shown to the desk in the check-in steps, to tell the guest, print or send on WhatsApp.", (
				S("guest_wifi_name", "Wi-Fi name"),
				S("guest_wifi_password", "Wi-Fi password",
				  hint="Shown to the desk and given to guests. Never written to the activity log."),
				S("breakfast_hours", "Breakfast times", hint="For example: 7:00 to 10:30, ground floor restaurant."),
				S("emergency_number", "Emergency number", hint="Reception or duty manager, day and night."),
				S("guest_info_note", "Anything else for guests", "textarea",
				  hint="Pool hours, parking, quiet hours. Keep it short."),
			)),
			Section("guest_alerts", "Guest alerts", "Messages the guest gets on WhatsApp during the stay.", (
				S("room_charge_whatsapp", "WhatsApp the guest when a charge is posted to the room", "check", 0,
				  hint="Restaurant, laundry, minibar and desk charges, with the running balance. Needs the "
				       "room charge template on the WhatsApp connection. At most one message per bill "
				       "every 10 minutes; room nights and company bills never send one."),
			)),
			Section("after_stay", "After the stay",
			        "A thank-you the day after departure and a come-back message later, by WhatsApp or email.", (
				S("guest_outreach", "Thank-you and come-back messages", "select", "Off",
				  options=("Off", "Draft for review", "Send"),
				  hint="Only guests who agreed to marketing get them, one per stay. Draft for review: "
				       "they wait on Guests for staff to send or discard. WhatsApp needs the templates "
				       "on the WhatsApp connection; otherwise they go by email."),
				S("winback_months", "Send the come-back message after", "number", 6, min=1, max=36,
				  unit="months", hint="Counted from the guest's last stay. Not sent to a guest who is booked again."),
			)),
			Section("room_at_booking", "Room at booking",
			        "Whether a new reservation takes a specific room straight away.", (
				S("assign_room_on_booking", "Allow assigning room while making the reservation", "check", 1,
				  hint="On: a room is assigned when the reservation is made. Off: the reservation holds a "
				       "room type only, and the room is chosen at check-in. Walk-ins keep their room. "
				       "Availability still counts the stay against the room type."),
			)),
			Section("extra_beds", "Extra beds",
			        "When a booking has more guests than the room price covers.", (
				S("extra_bed_ticked", "Tick Request an extra bed by itself", "check", 1,
				  hint="On: when more guests stay than the room price covers, Request an extra bed is already "
				       "ticked and the desk unticks it when no bed is needed. "
				       "Off: the desk ticks it when the guest asks for one. "
				       "Housekeeping is told only when it is ticked."),
				S("extra_guests_on_top", "Charge extra guests on top of a typed or agreed price", "check", 0,
				  hint="Off: a typed or agreed price covers everyone in the room. On: it covers the guests "
				       "the room type includes, and each guest above that pays the extra guest price. "
				       "Bookings already made keep the rule they were sold under."),
			)),
			Section("holds", "Holds & selling", "", (
				S("hold_minutes", "Hold unconfirmed bookings for", "number", 120, P, min=5, max=10080, unit="min"),
				S("desk_hold_hours", "Hold desk enquiries for", "number", 24, min=1, max=720, unit="hours",
				  hint="How long an enquiry hold made in the booking dialog keeps its room. The desk can change "
				       "it for each hold. When it runs out the hold is released and the room goes back on sale."),
				S("sell_message", "Sell message", "textarea", store=P,
				  hint="Shown in the booking dialog and used by the AI agent as its upsell prompt."),
			)),
			Section("noshow", "Night audit & no-shows",
			        "When the night audit turns an arrival that never came into a No Show, and who pays for it. "
			        "The fee itself is the no-show charge under Stay policies.", (
				S("no_show_timing", "Mark no-shows", "select", "At audit for arrival date", P,
				  options=("At audit for arrival date", "One day later"),
				  hint="At audit for arrival date: the audit closing the arrival date marks it. "
				       "One day later: the arrival stays Due In until the next day's audit."),
				S("protect_late_arrivals", "Hold late arrivals until the next audit", "check", 1, P,
				  hint="An arrival due on the day being closed stays Due In if it is flagged Late arrival, "
				       "or its ETA is later than the moment the audit runs (property time; an ETA before "
				       "06:00 means after midnight). The next audit marks it a no-show if it still has not arrived."),
				S("waive_no_show_fee_for_ota", "No no-show fee on OTA bookings", "check", 1, P,
				  hint="Bookings from an OTA or channel are still marked No Show, but no fee is posted - "
				       "the OTA charges the guest under its own policy."),
				S("no_show_credit_default", "When a no-show paid more than the fee", "select", "Refund", P,
				  options=("Refund", "Keep as forfeited deposit"),
				  hint="What the desk is offered first for the rest of the advance after a no-show. "
				       "The desk still picks and gives a reason; the audit pack lists no-shows left in credit."),
				S("non_guaranteed_release_time", "Release non-guaranteed arrivals at", "time", None, P,
				  hint="Leave blank to never release. At this time, today's arrivals with no advance, "
				       "payment or deposit on the folio, and that are not an OTA or company booking, "
				       "are cancelled with no fee and the room goes back on sale. Late arrivals and "
				       "bookings made after this time are kept."),
			)),
			Section("nightaudit", "Automatic night audit",
			        "When the scheduler closes the business date. It runs on the property's "
			        "time zone (Property settings) and closes one day per run.", (
				S("night_audit_auto", "Run the night audit automatically", "check", 1,
				  hint="Off: the scheduler never closes this property; staff close the day "
				       "from End of Day."),
				S("night_audit_time", "Run at", "time", "03:00",
				  hint="Property local time. Checked every 15 minutes, so the audit starts "
				       "within 15 minutes of this time."),
				S("night_audit_grace_minutes", "Wait after that time", "number", 0,
				  min=0, max=120, unit="min",
				  hint="Extra delay, for a bar or restaurant still posting after the set time."),
				S("block_check_in_audit_pending", "Block check-in while the night audit is overdue", "check", 1,
				  hint="On: once the audit time has passed and the last business day is still open, "
				       "check-in is refused until End of Day closes it. A supervisor can approve one "
				       "check-in with their PIN. Walk-ins are never blocked."),
			)),
			Section("auditchecks", "Night audit checklist",
			        "Checks run before the night audit closes the day (Finance → End of Day). "
			        "A blocking check stops a manual run until it is resolved or a supervisor "
			        "acknowledges it with a reason; a warning is listed in the audit pack only.", (
				S("na_block_open_tills", "Open tills block the audit", "check", 1,
				  hint="Cashier sessions not yet closed (cash counted) for the business date. "
				       "Off: listed as a warning."),
				S("na_block_open_pos", "Open restaurant bills block the audit", "check", 1,
				  hint="POS bills still open, or served and neither paid nor posted to a room. "
				       "Off: listed as a warning."),
				S("na_block_departures", "Departures still in house block the audit", "check", 1,
				  hint="Guests due out on the business date who are still Checked In: check them "
				       "out or extend the stay. Off: listed as a warning."),
				S("na_auto_extend", "Extend unchecked-out departures one night", "check", 0,
				  hint="On: a guest still Checked In past their departure date is extended by one "
				       "night when the audit runs, and that night is posted like any other. A stay "
				       "that can't be extended (the room is booked) stays on the checklist."),
				S("na_high_balance_threshold", "Flag in-house folios owing more than", "number", 50000,
				  min=0, hint="0 turns the high-balance check off."),
				S("na_rate_variance_tolerance", "Rate variance tolerance", "number", 1.0,
				  min=0, max=100000,
				  hint="A room night posted more than this away from the booked (locked) "
				       "nightly rate is listed as a rate variance."),
				S("na_anomaly_checks", "Flag what is unusual for this property", "check", 1,
				  hint="Voids, allowances, till variances and room rates far outside this "
				       "property's own history, and sources whose guests often no-show. "
				       "Starts after 30 days of posted room nights. Listed as a warning."),
				S("na_auto_audit_with_blockers", "Scheduled audit when checks block", "select",
				  "Run and report exceptions",
				  options=("Run and report exceptions", "Hold and alert"),
				  hint="Run and report exceptions: the date always rolls; open items go in the "
				       "audit pack as exceptions. Hold and alert: the business date is not "
				       "rolled and Hotel Admin and Finance are alerted."),
			)),
			Section("dayview", "Hourly view", "The time window on the day-use / hourly tape.", (
				S("hourly_view_start", "Day starts", "time", "06:00", P),
				S("hourly_view_end", "Day ends", "time", "23:00", P),
			)),
			Section("desk_extras", "Desk extras", "Optional desk features. Each is off until you turn it on.", (
				S("turnaways_enabled", "Log turnaways", "check", 0,
				  hint="Record guests you could not take, with a reason. See them in Reports, Turnaways."),
				S("house_accounts_enabled", "House accounts", "check", 0,
				  hint="Bills with no stay, for walk-in sales and internal charges. Open them under Billing."),
				S("express_checkout_enabled", "Express check-out", "check", 0,
				  hint="Check out a paid-up guest in one step and send the invoice by email or WhatsApp."),
				S("loyalty_enabled", "Loyalty points", "check", 0,
				  hint="Guests earn points at check-out and can spend them as a credit on their bill."),
				S("loyalty_points_per_unit", "Points earned per 1 of currency spent", "number", 1.0,
				  min=0, max=1000, hint="Counted on the guest's bills before tax."),
				S("loyalty_point_value", "Value of 1 point", "number", 0.01,
				  min=0, max=100000, hint="The credit one point gives on the bill, in your currency."),
			)),
		),
	),
	Module(
		"housekeeping", "Housekeeping", "Task deadlines, room turnover and laundry pricing.",
		editors=("Hotel Admin", "Housekeeping Supervisor"), toggle=True,
		related=(("Laundry orders", "/laundry"), ("Room board", "/housekeeping-board"), ("Room Assets", "/room-assets")),
		sections=(
			Section("checkout", "Check-out", "What the front desk needs from housekeeping before a guest leaves.", (
				S("hk_room_check_before_checkout", "Require a room check before check-out", "check", 0,
				  hint="The front desk asks housekeeping to count the room's items from the check-out screen, "
				       "and the guest cannot be checked out until the count is saved. Only rooms on the "
				       "Room Assets sheet are asked for. Automatic check-out waits for the count too."),
				S("hk_room_check_alerts", "Alert housekeeping phones for room checks", "check", 0,
				  hint="Phones that turned alerts on in the housekeeping app ring once a minute until "
				       "someone takes the room, 10 times at most, then the front desk is told. Needs an "
				       "https address, and scheduler_tick_interval set to 60 on the server: Frappe's "
				       "default repeats every 4 minutes."),
			)),
			Section("sla", "Task deadlines", "How long a housekeeping task may stay open before it is overdue and escalates.", (
				S("hk_sla_urgent", "Urgent", "number", 20, min=1, max=1440, unit="min", hint=SLA_HINT),
				S("hk_sla_high", "High", "number", 45, min=1, max=1440, unit="min"),
				S("hk_sla_medium", "Medium", "number", 90, min=1, max=1440, unit="min"),
				S("hk_sla_low", "Low", "number", 180, min=1, max=2880, unit="min"),
			)),
			# Only knobs that code acts on live here. Clean duration, the
			# sellable buffer and same-day turns are fields on the Turnover
			# Profile, but nothing reads them yet - showing them would promise
			# behaviour that doesn't exist.
			Section("turnover", "Room turnover", "Inspection after checkout cleans.", (
				S("requires_inspection", "Inspect after every checkout clean", "check", 0, "turnover",
				  hint="When a checkout clean is done, a supervisor inspection task is created. "
				       "Passing it marks the room Ready."),
				S("inspect_duration_minutes", "Inspection takes", "number", 30, "turnover", min=5, max=480, unit="min",
				  hint="The inspection task is due this long after the clean is done."),
			)),
			Section("quality", "Room status and inspections", "", (
				S("hk_discrepancy_cases", "Room status cases", "check", 1,
				  hint="When the front office and housekeeping disagree on a room, open a case "
				       "with an owner on the Housekeeping Board and close it with a reason."),
				S("hk_quality_report", "Inspection pass rate and turn time", "check", 1,
				  hint="Supervisors can fail an inspection with a reason. The board shows the pass "
				       "rate and turn time by attendant and room type."),
			)),
			Section("bookings", "Bookings", "", (
				# read by kamra.authz (property_query_conditions, property_has_permission)
				S("hk_sees_bookings", "Housekeeping can see bookings (for room prep)", "check", 1,
				  hint="Housekeeping can list and open this property's bookings to get rooms ready. "
				       "ID scans, signatures, key cards and the self check-in link stay hidden either way."),
			)),
			Section("laundry", "Laundry", "", (
				S("laundry_express_multiplier", "Express price", "number", 1.5, min=1, max=5, unit="x regular",
				  hint="Used when a rate card line leaves its express price blank."),
			)),
		),
	),
	Module(
		"phones", "Phones", "Calls from rooms, wake-up calls, call charges and emergency numbers.",
		editors=("Hotel Admin",), toggle=True,
		related=(("Phone board", "/phones"), ("Call rates", "/phones/rates"), ("Phone system", "/phones/system")),
		sections=(
			Section("phone_calls", "Calls from rooms", "What a guest's phone may do. Reception can change a "
			        "stay's call permission on the Phone board.", (
				S("phone_default_permission", "A stay's call permission", "select", "International",
				  options=("Internal only", "Local", "National", "International"),
				  hint="Given at check-in. A room with no guest is always internal only: reception, the hotel's "
				       "departments and the emergency numbers."),
				S("phone_room_to_room", "Calls between rooms", "select", "Same booking",
				  options=("Same booking", "Allow", "Deny"),
				  hint="Same booking: rooms of one booking or group can call each other."),
				S("phone_caller_name", "Name a room's calls show", "select", "Guest name",
				  options=("Guest name", "Room number")),
				S("phone_emergency_numbers", "Emergency numbers",
				  hint="Comma-separated, for example 9999, 112. They always work from every phone, and reception "
				       "is alerted with the room at the same moment."),
			)),
			Section("phone_wakeups", "Wake-up calls", "How a wake-up call rings and what happens when it isn't "
			        "answered: after the last attempt the front desk is told.", (
				S("phone_wakeup_ring_seconds", "Ring for", "number", 30, min=10, max=120, unit="s"),
				S("phone_wakeup_attempts", "Attempts", "number", 3, min=1, max=5),
				S("phone_wakeup_retry_minutes", "Between attempts", "number", 5, min=1, max=30, unit="min"),
			)),
			Section("phone_charges", "Call charges", "Outside calls of a stay are priced from the call rates and "
			        "posted to the guest's bill as Telephone.", (
				S("phone_tax_rate", "Tax on calls", "number", 0, min=0, max=100, unit="%",
				  hint="One of the country's tax rates."),
				S("phone_closed_bill", "A charge whose bill is already closed", "select", "Duty manager decides",
				  options=("Duty manager decides", "Waive"),
				  hint="Duty manager decides: it waits under Calls and charges to be charged to an extra bill or "
				       "waived, with the reason."),
			)),
		),
	),
	Module(
		"operations", "Operations", "Guest request deadlines.",
		editors=("Hotel Admin",), toggle=True,
		related=(("Channels", "/channels"), ("SLA report", "/ops-sla")),
		sections=(
			Section("sla", "Guest request deadlines", "How long a guest request may stay open before it is overdue.", (
				S("ticket_sla_urgent", "Urgent", "number", 15, min=1, max=1440, unit="min"),
				S("ticket_sla_high", "High", "number", 30, min=1, max=1440, unit="min"),
				S("ticket_sla_medium", "Medium", "number", 60, min=1, max=1440, unit="min"),
				S("ticket_sla_low", "Low", "number", 240, min=1, max=2880, unit="min"),
			)),
		),
	),
	Module(
		"fnb", "F&B", "Restaurant outlets, the menu and table reservations.",
		editors=("Hotel Admin", "Finance", "F&B Manager"), toggle=True,
		related=(("Outlets", "/outlets"), ("Menu", "/menu-items"), ("Ingredients", "/ingredients"),
		         ("Kitchen inventory", "/inventory"),
		         ("Kitchen display", "/kitchen"), ("Printers", "/printers")),
		sections=(
			Section("kot", "Kitchen orders (KOT)", "What happens when a captain sends an order to the kitchen.", (
				S("pos_auto_kot", "Auto-accept and print KOT", "check", 0,
				  hint="On: sending an order prints the KOT and shows it on the kitchen display as "
				       "started, so nobody presses Start. Off: the kitchen presses Start and each till "
				       "chooses whether to print. An outlet can override this on its own record."),
				S("pos_kitchen_alerts", "Alert kitchen devices for new orders", "check", 0,
				  hint="Devices that turned alerts on from the Kitchen screen ring when an order is "
				       "sent, then once a minute until someone taps Start, 10 times at most, then F&B "
				       "is told. With auto KOT there is no Start to tap, so each order rings once. "
				       "Needs an https address, and scheduler_tick_interval set to 60 on the server: "
				       "Frappe's default repeats every 4 minutes."),
				S("pos_print_void_slips", "Print void slips in the kitchen", "check", 1,
				  hint="A line voided or an order cancelled after its KOT was sent prints a VOID "
				       "slip on the kitchen printer that had it, so the cook stops."),
				S("pos_unfired_alert_min", "Flag a bill not sent to the kitchen after", "number", 15,
				  min=1, max=240, unit="min",
				  hint="A bill with items that nobody sent to the kitchen turns red on the till "
				       "after this long, so a forgotten order gets sent or cancelled."),
			)),
			Section("tables", "Table reservations", "Which bookings show against a table on the POS floor.", (
				S("pos_reservation_before_min", "Show a reservation from", "number", 60, min=0, max=480, unit="min before"),
				S("pos_reservation_after_min", "Keep showing it until", "number", 240, min=0, max=720, unit="min after"),
			)),
			Section("stock", "Kitchen stock", "How an ingredient's cost follows its deliveries.", (
				S("stock_cost_method", "Ingredient cost", "select", "Last price paid",
				  options=("Last price paid", "Average of purchases"),
				  hint="Last price paid: each priced delivery replaces the cost. Average of purchases: "
				       "the cost becomes the weighted average of the stock held and what arrived."),
			)),
			Section("external_pos", "External POS", "A third-party POS posting room charges through the POS interface.", (
				S("pos_room_charge_limit", "Largest room charge from an external POS", "number", 0, min=0,
				  hint="One ticket above this is refused - settle it at the outlet. 0 means no limit."),
			)),
			Section("menu_masters", "Menu master lists",
			        "Labels used when adding a dish. Edit here once; every New Menu form and the kitchen use them.", (
				S("menu_allergen_tags", "Allergens & dietary tags", "textarea",
				  "Egg\nDairy\nNuts\nPeanuts\nGluten\nSoy\nShellfish\nFish\nSesame\nSulphites",
				  hint="One per line. Shown as chips on each menu item (Egg, Nuts, …). Matched against the guest's allergy note on the kitchen display."),
				S("menu_prep_stations", "Prep stations", "textarea",
				  "Kitchen\nTandoor\nGrill\nFryer\nBar",
				  hint="One per line. Which KOT a dish prints to, and how the kitchen display groups tickets."),
				S("menu_courses", "Courses", "textarea",
				  "Starter\nMain\nDessert\nDrink",
				  hint="One per line. Serving order on the kitchen display (starters before mains)."),
				S("menu_categories", "Menu categories", "textarea",
				  "Starters\nMains\nBreads\nRice\nDesserts\nBeverages\nBar",
				  hint="One per line. Suggestions when typing a category on a menu item - free text still allowed."),
			)),
		),
	),
	Module(
		"events", "Banquets & Groups", "Quotation margins, payment milestones and follow-ups for functions.",
		editors=("Hotel Admin", "Revenue Manager"), toggle=True,
		related=(("Halls & venues", "/venues"), ("Menus & services", "/banquet-catalogue")),
		sections=(
			Section("margins", "Quotation margins", "Function quotes are checked against these before they go out.", (
				S("banquet_target_margin", "Target margin", "number", 40, min=0, max=95, unit="%"),
				S("banquet_floor_margin", "Floor margin", "number", 25, min=0, max=95, unit="%",
				  hint="Quotes below this are flagged for approval."),
			)),
			Section("payments", "Default payment milestones", "Applied to a new function; each can be changed on the function.", (
				S("banquet_advance_pct", "Advance at confirmation", "number", 25, min=0, max=100, unit="%"),
				S("banquet_interim_pct", "Interim payment", "number", 50, min=0, max=100, unit="%"),
				S("banquet_interim_days", "Interim due", "number", 15, min=0, max=365, unit="days before"),
				S("banquet_refundable_deposit", "Refundable deposit on confirmation", "number", 0, min=0,
				  hint="Held against damage and settled at close-out. 0 asks for none."),
			)),
			Section("tasting", "Food tasting", "", (
				S("banquet_tasting_allowed", "Offer food tastings", "check", 1),
				S("banquet_tasting_pax", "People at a tasting", "number", 4, min=1, max=50,
				  hint="What the kitchen prepares portions for, unless the function says otherwise."),
			)),
			Section("followup", "Sales follow-up", "", (
				S("banquet_follow_up_days", "Follow up an enquiry after", "number", 2, min=0, max=60, unit="days"),
			)),
		),
	),
	Module(
		"revenue", "Revenue", "How far the house may oversell, plus demand pricing.",
		editors=("Hotel Admin", "Revenue Manager"), toggle=True,
		related=(("Rate plans", "/rate-plans"), ("Seasons", "/seasons"), ("Guardrails", "/guardrails")),
		sections=(
			Section("inventory", "Overbooking", "", (
				S("overbooking_pct", "Overbooking allowance", "number", 0, P, min=0, max=50, unit="%",
				  hint="0 never oversells. A room type can override this."),
			)),
			Section("channel_meals", "Meals on OTA bookings",
			        "For provider rate plans with a meal plan chosen in OTA Room Mappings.", (
				S("ota_discount_meals", "When an OTA sells at a discount", "select", "Keep breakfast price",
				  options=("Keep breakfast price", "Share the discount"),
				  hint="Keep breakfast price: the meals keep their full price on the bill and the room takes "
				       "the whole discount. Share the discount: room and meals go down by the same percent "
				       "from the hotel's own prices for the night. The guest pays the OTA's total either way. "
				       "For bookings that come in, or are changed by the OTA, from then on."),
			)),
		),
	),
	Module(
		"finance", "Finance", "Room tax, fees, company credit and cashier controls.",
		editors=("Hotel Admin", "Finance"), toggle=True,
		related=(("Currency desk", "/cashier/fx"), ("Ledgers", "/ledgers"),
		         ("Transaction codes", "/transaction-codes"), ("Reason codes", "/reason-codes")),
		sections=(
			Section("tax", "Room tax", "Tax on the room rate. Outlet and service rates come from the country pack.", (
				S("gst_mode", "Tax mode", "select", "Slab", P, options=("Slab", "Fixed"),
				  hint="Slab: the rate switches at the threshold per night."),
				S("gst_slab_threshold", "Slab threshold per night", "number", 7500, P, min=0),
				S("gst_rate_low", "Rate below threshold", "number", 5, P, min=0, max=100, unit="%"),
				S("gst_rate_high", "Rate above threshold", "number", 18, P, min=0, max=100, unit="%"),
				S("rates_include_tax", "Displayed rates include tax", "check", 0, P),
				S("no_tax", "No tax: this property does not charge VAT or GST", "check", 0, P,
				  hint="On: rooms, food and drink and guest services carry no tax, and bills show none. "
				       "A rate of 0 alone means your country's standard rate."),
			)),
			Section("payment_methods", "Payment methods",
			        "Ways to pay that your country pack does not list.", (
				S("other_payment_methods", "Other payment methods", "textarea", "",
				  hint="One per line, for example Alipay via Lakala. The desk can pick them when it "
				       "records or refunds a payment. They count as Other (not cash) in the till, "
				       "and the name stays on the payment."),
				S("card_surcharge_percent", "Overseas card surcharge", "number", 0, min=0, max=10, unit="%",
				  hint="0 = off. When the desk records a card payment and ticks Card issued overseas, "
				       "Kamra adds this percent of the amount as a Card Surcharge line on the bill, with "
				       "the tax set below, and charges the card the amount plus the surcharge and its "
				       "tax. Voiding the payment removes it; a refund leaves it, as the bank keeps its fee."),
				S("card_surcharge_tax_rate", "Tax on the card surcharge", "number", 0, min=0, max=100, unit="%",
				  hint="0 = no tax. Ask your accountant which rate applies."),
			)),
			Section("us_tax", "United States taxes",
			        "Rates vary by state, county and city: type the ones that apply at this address. "
			        "Each prints as its own line on the invoice. Room tax is the sales tax on rooms "
			        "plus the three lodging taxes; food and drink take the food and drink sales tax.", (
				S("us_room_sales_tax", "Sales tax on rooms", "number", 0, min=0, max=100, unit="%",
				  hint="State plus local sales tax, where your state taxes room rentals. 0 where it does not."),
				S("us_state_lodging_tax", "State lodging tax", "number", 0, min=0, max=100, unit="%",
				  hint="State hotel or occupancy tax."),
				S("us_county_lodging_tax", "County lodging tax", "number", 0, min=0, max=100, unit="%"),
				S("us_city_lodging_tax", "City lodging tax", "number", 0, min=0, max=100, unit="%",
				  hint="City hotel, occupancy or tourism tax."),
				S("us_fnb_sales_tax", "Sales tax on food and drink", "number", 0, min=0, max=100, unit="%",
				  hint="State plus local sales tax for restaurant meals."),
				S("us_long_stay_nights", "No room tax on a stay of at least", "number", 30, min=0, unit="nights",
				  hint="The permanent-resident exemption: 30 in many states, 90 for New York State. "
				       "0 = off. Applies to stays booked for at least this long."),
			), countries=("United States",)),
			Section("rounding", "Bill rounding",
			        "Every bill is a whole number of the currency's smallest unit (1 for yen and rupiah, "
			        "0.01 for dollars, 0.001 for dinar), so the guest can pay it in real money.", (
				S("round_bill_total", "Round the bill total", "check", 1,
				  hint="On: a Rounding line (nearest, half up) is added to the bill so the total is payable. "
				       "It sits outside the tax, which never changes, and posts to the Rounding transaction "
				       "code. Off: the bill keeps every decimal, except that a three-decimal currency is still rounded to the fil. Closed invoices never change."),
			)),
			Section("fees", "Fees & levies", "", (
				S("room_levy_label", "Levy name", store=P, hint="Municipality fee, city or tourism tax."),
				S("room_levy_basis", "Levy is charged", "select", "Percent of room rate", P,
				  options=("Percent of room rate", "Per person per night", "Per night"),
				  hint="City tax in much of Europe is a fixed amount per person and night."),
				S("room_levy_percent", "Levy", "number", 0, P, min=0, max=100, unit="%",
				  hint="Used when the levy is a percent."),
				S("room_levy_amount", "Levy amount", "number", 0, P, min=0,
				  hint="Used when the levy is per person per night or per night."),
				S("room_levy_max_nights", "Charge the levy for at most", "number", 0, P, min=0, unit="nights",
				  hint="0 = every night. E.g. 21 where the city taxes only the first 21 nights."),
				S("room_levy_children_exempt", "Children pay no levy", "check", 0, P,
				  hint="Per person levy: count adults only."),
				S("room_levy_child_exempt_age", "Children up to this age pay no levy", "number", 0, P,
				  min=0, max=17, unit="years",
				  hint="0 = off. Per person levy: a child at or under this age (from the ages on the stay's guests) is left out. "
				       "A different amount for one room type: set Levy amount on the Room Type."),
				S("room_levy_taxable", "Tax applies to the levy", "check", 1, P),
				S("rates_include_levy", "Displayed rates include the levy", "check", 0, P,
				  hint="On: your prices already contain the levy and Kamra backs it out. "
				       "Changing this changes what your prices mean for new quotes; "
				       "bookings already made keep their rates."),
				S("levy_room_only", "Levy applies to room only", "check", 1, P,
				  hint="On: the levy is added to room charges only. Off: it is also added to "
				       "extra guests, meal plans and other charges on the guest's bill, such as "
				       "mini bar and laundry. Café and banquet bills keep their own service charge. "
				       "Only for a levy that is a percent."),
				S("whole_price_follows_dates", "A booking priced as a whole follows new dates", "check", 1, P,
				  hint="On: when a booking sold at a total (an OTA total, an agent total, an amount "
				       "typed at the desk) is extended or shortened, Kamra adds or removes nights at "
				       "that day's rate and asks you to confirm the new total. Off: the booking keeps "
				       "its total. Bookings already made are not changed."),
				S("cleaning_fee", "Cleaning fee per stay", "number", 0, P, min=0),
				S("cleaning_fee_taxable", "Cleaning fee is taxable", "check", 1, P),
				S("pets_allowed", "Pets allowed", "check", 0, P,
				  hint="Shows a Pets count on the booking pages and the desk booking form."),
				S("sells_alcohol", "Sells alcohol", "check", 1,
				  hint="Off for a dry property: every alcohol field, tick box and label is hidden, in "
				       "every language. Nothing posted before changes."),
				S("pet_charge", "Pet charge", "number", 0, P, min=0,
				  hint="Per pet, taxed at the room's rate. 0 lets pets stay free."),
				S("pet_charge_basis", "Pet charge applies", "select", "Per stay", P,
				  options=("Per stay", "Per night")),
			)),
			Section("corporate", "Corporate billing",
			        "Who pays what on a credit company's stay when that company has no billing rules of its own. "
			        "A company's own rules always win, and liquor never bills to a company.", (
				S("default_company_billing", "When a credit company has no billing rules", "select",
				  "Room and F&B (liquor to guest)", P,
				  options=("Room and F&B (liquor to guest)", "Room only", "Everything except liquor",
				           "Nothing (guest pays unless rules say so)"),
				  hint="Room covers the room night, its meal plan, levies, early check-in / late checkout and the "
				       "cleaning fee. Laundry, minibar, spa and misc extras stay with the guest unless "
				       "'Everything except liquor' is chosen."),
			)),
			Section("credit", "Company credit",
			        "Payment terms and credit control for companies billed on the city ledger. "
			        "The check runs when a stay is booked on company billing and when a bill moves to the "
			        "city ledger at check-out. Set each company's credit limit and credit days on its "
			        "corporate account.", (
				S("default_credit_days", "Default payment terms", "number", 30, min=0, max=365, unit="days",
				  hint="Days after the invoice date a company bill is due, for companies set to use the property "
				       "default (the default for every company). 0 means due on the invoice date."),
				S("credit_control", "Credit control", "select", "Warn", options=("Off", "Warn", "Block"),
				  hint="Checks the credit limit and overdue bills. Warn: the desk sees a warning and can go "
				       "ahead. Block: refused unless Finance or a Hotel Admin overrides it with a reason, "
				       "which is logged. AI agents can never override."),
				S("credit_overdue_grace_days", "Overdue grace period", "number", 0, min=0, max=365, unit="days",
				  hint="A bill counts against the company only once it is this many days past its due date."),
				S("credit_reminders", "Email payment reminders", "check", 0,
				  hint="Each morning, email a company's billing contact 3 days before a bill is due, on the "
				       "due date and 15 days after, with its statement attached. Each reminder goes once per "
				       "bill, and Finance gets a notice of what was sent."),
				S("city_ledger_payment_pin", "Ask for a PIN on every company payment", "check", 0,
				  hint="On: the person recording a company payment confirms it with their own cashier PIN. "
				       "A payment an AI agent records always waits for a Finance user to confirm it with "
				       "their PIN, whatever this is set to."),
			)),
			Section("erpnext", "ERPNext books",
			        "Only when ERPNext is installed on this site. Night audit posts one journal entry per "
			        "business date to the ERPNext ledger, and approved supplier bills and their payments "
			        "post to the supplier's account. Kamra keeps working without ERPNext.", (
				S("erpnext_gl_posting", "Post the day to ERPNext at night audit", "check", 0,
				  hint="On: after each night audit, the day's ledger postings go to ERPNext as one "
				       "submitted journal entry, once per business date."),
				S("erpnext_company", "ERPNext company", "text", "",
				  hint="The ERPNext Company the entries are booked in, exactly as named there."),
				S("erpnext_cost_center", "Cost center", "text", "",
				  hint="Optional. Every line of the journal entry gets this ERPNext Cost Center."),
				S("erpnext_account_map", "Account map", "textarea", "",
				  hint="One per line: key = ERPNext account. Keys are a GL code or transaction code "
				       "(revenue, payments), a ledger (Guest, Deposit, AR, Package), Tax, and for supplier "
				       "bills an expense category, Purchase Tax, Creditors and Pay:<mode> (or Bank). "
				       "Example: 4000 = Room Revenue - HC"),
				S("erpnext_purchase_sync", "Post supplier bills to ERPNext", "check", 0,
				  hint="On: an approved supplier bill posts to the ERPNext supplier's account (the "
				       "supplier is created when missing), and each payment clears it."),
				S("erpnext_supplier_group", "Supplier group for new suppliers", "text",
				  "All Supplier Groups"),
			)),
			Section("cashier", "Cashier controls", "", (
				S("use_cashier_tills", "Take money through cashier tills", "check", 1,
				  hint="On: staff open their till (with an opening float) before taking or giving back "
				       "money, and close it with a cash count. Off, for a small place with no cash drawer: "
				       "payments and refunds are recorded without a till."),
				S("require_cashier_pin", "Require cashier PIN on money actions", "check", 0, P,
				  hint="Payments, invoices, allowances and settlements re-confirm who is acting. Agents are exempt."),
				S("pin_max_attempts", "Lock a PIN after", "number", 5, min=3, max=10, unit="wrong tries"),
				S("pin_lock_minutes", "Lock for / stay unlocked for", "number", 15, min=1, max=240, unit="min"),
				S("max_cash_refund", "Cash refund limit for new cashiers", "number", 5000, min=0),
				S("till_variance_tolerance", "Till variance that needs a manager", "number", 0, min=0,
				  hint="A till closed over or short by more than this is flagged for a manager to review. 0 turns the check off."),
				S("allowance_approval", "Allowances need a manager's approval", "select", "Off",
				  options=("Off", "Hotel Admin", "Hotel Admin or Finance"),
				  hint="Who approves an allowance the desk asks for. Until approved it stays off the bill. "
				       "A manager approves on the spot with their PIN, or later from Allowances to approve. "
				       "AI agents can ask, never approve."),
				S("allowance_approval_above", "Only allowances above", "number", 0, min=0,
				  hint="Smaller allowances post straight away. 0 means every allowance needs approval."),
			)),
			Section("fx", "Exchange rates",
			        "A guest paying in foreign money needs today's rate: typed in on the Currency Desk, "
			        "or fetched from an online market rate. A rate typed in by staff always wins over "
			        "a fetched one for the same day.", (
				S("fx_currencies", "Foreign currencies taken", "text",
				  "USD, EUR, GBP, AED, SAR, SGD, AUD, JPY",
				  hint="ISO codes, separated by commas. Fetch today's rates gets these."),
				S("fx_margin_pct", "Margin on the market rate", "number", 2.0, min=0, max=20, unit="%",
				  hint="Buy rate = market rate less this; sell rate = market rate plus this."),
				S("fx_auto_fetch", "Fetch rates automatically every day", "check", 0,
				  hint="Each business date, rates missing for these currencies are fetched online. "
				       "Off: Finance fetches or types them on the Currency Desk."),
			)),
			Section("stock_entries", "Kitchen stock entries", "How far back a stock entry can be dated.", (
				S("stock_backdate_days", "Back-date stock entries up to", "number", 0, min=0, max=3650,
				  unit="days",
				  hint="0: no limit. 1: yesterday at the earliest. Covers deliveries, stock takes, "
				       "wastage and made batches. Cancelling an entry is not affected."),
			)),
		),
	),
	Module(
		"booking-engine", "Booking Engine", "The public /book page: on or off, how it confirms and how guests pay.",
		editors=("Hotel Admin", "Revenue Manager"), toggle=True,
		related=(("Hotel profile", "/booking-settings/profile"), ("Photos", "/booking-settings/photos"),
		         ("FAQ", "/booking-settings/faq"), ("SEO", "/booking-settings/seo")),
		sections=(
			Section("page", "Booking page", "", (
				S("booking_engine_enabled", "Public booking page is live", "check", 1, P),
				S("booking_mode", "Booking mode", "select", "Instant", P, options=("Instant", "Request to Book")),
				S("booking_links", "Booking links with a source tag", "check", 1,
				  hint="Share links that open a room type, dates or plan. The link's src (or "
				       "utm_source) tag is kept on the booking."),
				S("api_key_skips_booking_limit", "No hourly booking limit for API key partners", "check", 0,
				  hint="The booking page takes at most 10 bookings and 10 rooms an hour from one IP address. "
				       "On: a partner calling with an API key that has access to this property (a booking "
				       "site or channel posting from one server) is not counted. Guests on the page still are."),
			)),
			Section("bot_check", "Booking check",
			        "Optional Cloudflare Turnstile on the last step of the public booking form. "
			        "Guests can still search and see rates without a check. Staff bookings, "
			        "OTA imports and channel managers are not affected.", (
				S("bot_check_enabled", "Ask guests to pass a booking check", "check", 0,
				  hint="Off by default. When on, the server checks the token before it creates a public booking."),
				S("bot_check_provider", "Check provider", "select", "Turnstile",
				  options=("Turnstile",),
				  hint="Turnstile is the first provider. Others can be added later."),
				S("bot_check_mode", "Widget", "select", "Managed",
				  options=("Managed", "Invisible"),
				  hint="Managed shows the check. Invisible stays out of the way unless Cloudflare asks the guest."),
				S("bot_check_site_key", "Site key",
				  hint="From the Turnstile widget. This key is public and is sent to the booking page."),
				S("bot_check_secret", "Secret key", "password", store="secret",
				  hint="Stored encrypted. Leave blank to keep the secret already saved. Never shown again."),
				S("bot_check_hosts", "Custom booking domains", "textarea",
				  hint="One hostname per line, for example book.hotel.example. The site's own host is always allowed. Add the same names on the Turnstile widget."),
			)),
			Section("location_search", "Search across properties",
			        "Only when more than one property has a live booking page: guests search all of them by place, dates and guests.", (
				S("location_search_radius", "Guests can search by distance", "check", 0,
				  hint="Adds a 5, 10, 25 or 50 km choice to the search on /book. Off: guests search by place name only."),
			)),
			Section("payment", "Guest payment", "", (
				S("booking_payment_mode", "Guests pay", "select", "Pay at hotel", P,
				  options=("Pay at hotel", "Advance percent", "Registration fee", "Full online")),
				S("advance_percent", "Advance", "number", 0, P, min=0, max=100, unit="%",
				  hint="Used when guests pay an advance percent."),
				S("registration_fee", "Registration fee", "number", 0, P, min=0,
				  hint="Used when guests pay a registration fee."),
			)),
		),
	),
)

BY_ID = {m.id: m for m in MODULES}
SETTINGS: dict[str, tuple[Module, S]] = {
	s.key: (m, s) for m in MODULES for sec in m.sections for s in sec.settings
}
assert len(SETTINGS) == sum(len(sec.settings) for m in MODULES for sec in m.sections), \
	"duplicate setting key in the registry"


# --- reading -----------------------------------------------------------------

def clear_cache(property: str | None = None):
	if property:
		frappe.cache().hdel(CACHE_KEY, property)
	else:
		frappe.cache().delete_key(CACHE_KEY)


def _kv_values(property: str) -> dict:
	cached = frappe.cache().hget(CACHE_KEY, property)
	if cached is not None:
		return cached
	rows = frappe.get_all("Property Setting", filters={"property": property},
	                      fields=["setting_key", "value"])
	out = {}
	for r in rows:
		try:
			out[r.setting_key] = json.loads(r.value)
		except (TypeError, ValueError):
			out[r.setting_key] = r.value
	frappe.cache().hset(CACHE_KEY, property, out)
	return out


def read_kv(property: str, key: str, default=None):
	"""A Property Setting value that is not a registry field (a structured
	value like the Today layout). Cached with the registry values."""
	val = _kv_values(property).get(key)
	return default if val is None else val


def write_kv(property: str, key: str, val):
	"""The one writer of a Property Setting row. Callers check roles and
	log the change; this stores the JSON value and nothing else. The
	caller clears the cache (clear_cache) once it is done writing."""
	name = frappe.db.get_value("Property Setting", {"property": property, "setting_key": key})
	if name:
		frappe.db.set_value("Property Setting", name, "value", json.dumps(val))
	else:
		frappe.get_doc({"doctype": "Property Setting", "property": property,
		                "setting_key": key, "value": json.dumps(val)}).insert(ignore_permissions=True)


def _turnover_name(property: str) -> str | None:
	if not frappe.db.exists("DocType", "Turnover Profile"):
		return None
	return frappe.db.get_value("Turnover Profile", {"property": property, "is_default": 1}, "name")


def fx_currencies_default(property: str) -> str:
	"""The country pack's usual foreign currencies (FX_CURRENCIES, else the
	generic list), less the property's own currency."""
	from kamra.ledger import home_currency
	from kamra.localization import generic, pack_for
	home = home_currency(property)
	codes = getattr(pack_for(property), "FX_CURRENCIES", generic.FX_CURRENCIES)
	return ", ".join(c for c in codes if c != home)


# ponytail: one setting whose default depends on the property; a callable
# field on S when a second one appears
def whatsapp_confirmation_default(property: str) -> int:
	"""On where the property's WhatsApp line is Meta's, as before guest
	messages existed; off on a gateway line, which may already send its own."""
	return int(bool(frappe.db.exists("Channel Provider Connection", {
		"property": property, "channel": "WhatsApp", "provider": "Meta Business", "active": 1})))


PROPERTY_DEFAULTS = {"fx_currencies": fx_currencies_default,
                     "msg_confirmation_whatsapp": whatsapp_confirmation_default}


def _default(property: str | None, spec: S):
	fn = PROPERTY_DEFAULTS.get(spec.key)
	if fn and property:
		try:
			return fn(property)
		except Exception:
			return spec.default
	return spec.default


def get_setting(property: str | None, key: str, default=None):
	"""The value of one registry setting for a property, or its default.
	Safe to call from anywhere (scheduler, hooks) - never raises on a
	missing property or row."""
	_, spec = SETTINGS[key]
	fallback = _default(property, spec) if default is None else default
	if not property:
		return fallback
	try:
		if spec.store == "kv":
			val = _kv_values(property).get(key)
		elif spec.store == "property":
			val = frappe.db.get_value("Property", property, key)
		elif spec.store == "secret":
			from kamra.bot_check import secret_is_set
			val = "********" if secret_is_set(property) else ""
		else:
			name = _turnover_name(property)
			val = frappe.db.get_value("Turnover Profile", name, key) if name else None
	except Exception:
		return fallback
	if val is None or val == "":
		return fallback
	return _coerce(spec, val)


def parse_list(raw) -> list[str]:
	"""Split a master-list setting (textarea: one per line, or commas) into
	trimmed unique labels, keeping first-seen order."""
	if raw is None or raw == "":
		return []
	if isinstance(raw, (list, tuple)):
		parts = [str(x) for x in raw]
	else:
		parts = str(raw).replace(",", "\n").splitlines()
	out, seen = [], set()
	for p in parts:
		label = p.strip()
		if not label:
			continue
		key = label.casefold()
		if key in seen:
			continue
		seen.add(key)
		out.append(label)
	return out


def list_setting(property: str | None, key: str) -> list[str]:
	"""A registry textarea/text setting as an ordered list of labels."""
	return parse_list(get_setting(property, key))


def _coerce(spec: S, val):
	if spec.type == "number":
		f = float(val)
		return int(f) if f.is_integer() and not isinstance(spec.default, float) else f
	if spec.type == "check":
		return 1 if val in (1, "1", True, "true") else 0
	if spec.type == "time":
		parts = str(val).split(":")
		return f"{int(parts[0]):02d}:{parts[1][:2] if len(parts) > 1 else '00'}"
	return val


def _values(property: str, module: Module) -> dict:
	keys = [s for sec in module.sections for s in sec.settings]
	prop_fields = [s.key for s in keys if s.store == P]
	prop = frappe.db.get_value("Property", property, prop_fields, as_dict=True) if prop_fields else {}
	turnover = None
	if any(s.store == "turnover" for s in keys):
		name = _turnover_name(property)
		turnover = frappe.db.get_value("Turnover Profile", name,
		                               [s.key for s in keys if s.store == "turnover"],
		                               as_dict=True) if name else {}
	kv = _kv_values(property)
	out = {}
	for s in keys:
		if s.store == "secret":
			from kamra.bot_check import secret_is_set
			out[s.key] = "********" if secret_is_set(property) else ""
			continue
		raw = (prop or {}).get(s.key) if s.store == P else \
			(turnover or {}).get(s.key) if s.store == "turnover" else kv.get(s.key)
		out[s.key] = _default(property, s) if raw is None or raw == "" else _coerce(s, raw)
	return out


# --- access ------------------------------------------------------------------

def _roles() -> set:
	return set(frappe.get_roles())


def can_edit(module: Module, roles: set | None = None) -> bool:
	roles = roles if roles is not None else _roles()
	return bool(roles & (set(ADMIN) | set(module.editors)))


def _enabled_modules(property: str) -> list:
	from kamra.api import running_modules
	return running_modules(property)


# --- endpoints ---------------------------------------------------------------

def _spec_json(s: S, property: str | None = None) -> dict:
	d = {"key": s.key, "label": s.label, "type": s.type, "default": _default(property, s),
	     "hint": s.hint, "store": s.store}
	for k in ("options", "options_source", "min", "max", "unit"):
		v = getattr(s, k)
		if v not in (None, "", ()):
			d[k] = list(v) if isinstance(v, tuple) else v
	return d


@frappe.whitelist()
@require_perm("Menu Item", "view_menu_lists")
def menu_masters(property: str) -> dict:
	"""Allergen tags, prep stations, courses and category suggestions for
	the Menu form and kitchen display. Edited under Settings → F&B → Menu
	master lists."""
	assert_property_access(property)
	return {
		"allergens": list_setting(property, "menu_allergen_tags"),
		"prep_stations": list_setting(property, "menu_prep_stations"),
		"courses": list_setting(property, "menu_courses"),
		"categories": list_setting(property, "menu_categories"),
	}


@frappe.whitelist()
@require_perm("Property", "view_settings")
def settings_schema(property: str) -> dict:
	"""Every settings page this user may see for the property, with current
	values. Pages they can't change come back read-only (can_edit=False)."""
	assert_property_access(property)
	roles = _roles()
	enabled = _enabled_modules(property)
	from kamra.api import plan_lock
	from kamra.cloud_billing import hub
	lock = plan_lock()
	country = frappe.db.get_value("Property", property, "country")
	modules = []
	for m in MODULES:
		editable = can_edit(m, roles)
		if not editable:
			continue
		modules.append({
			"id": m.id, "title": m.title, "description": m.description,
			"group": m.group, "toggle": m.toggle,
			"enabled": (m.id in enabled) if m.toggle else True,
			"locked": m.id in lock["locked"],
			"editors": list(m.editors), "can_edit": editable,
			"related": [{"label": a, "to": b} for a, b in m.related],
			"sections": [{"id": sec.id, "title": sec.title, "description": sec.description,
			              "settings": [_spec_json(s, property) for s in sec.settings]}
			             for sec in m.sections if not sec.countries or country in sec.countries],
			"values": _values(property, m),
		})
	return {
		"modules": modules,
		"enabled_modules": enabled,
		"unlock_url": lock["unlock_url"],
		"cloud": bool(hub()),      # Plan and billing exists only on Kamra Cloud
		"is_admin": bool(roles & set(ADMIN)),
		"is_it_admin": bool(roles & {"System Manager", "Administrator"}),
	}


def _validate(spec: S, val):
	if spec.type == "check":
		return 1 if val in (1, "1", True, "true") else 0
	if spec.type == "number":
		if val in (None, ""):
			return spec.default
		try:
			num = float(val)
		except (TypeError, ValueError):
			frappe.throw(_("{0} must be a number.").format(_(spec.label)))
		if spec.min is not None and num < spec.min:
			frappe.throw(_("{0} can't be below {1}.").format(_(spec.label), spec.min))
		if spec.max is not None and num > spec.max:
			frappe.throw(_("{0} can't be above {1}.").format(_(spec.label), spec.max))
		return int(num) if num.is_integer() and not isinstance(spec.default, float) else num
	if spec.type == "select" and spec.options and val not in spec.options and val not in ("", None):
		frappe.throw(_("{0}: pick one of {1}.").format(_(spec.label), ", ".join(spec.options)))
	if spec.type == "password":
		text = "" if val is None else str(val).strip()
		if text in ("", "********"):
			return ""
		if len(text) > 200:
			frappe.throw(_("{0} is too long.").format(_(spec.label)))
		return text
	if spec.type == "time" and val:
		try:
			h, mnt = str(val).split(":")[:2]
			assert 0 <= int(h) < 24 and 0 <= int(mnt) < 60
		except Exception:
			frappe.throw(_("{0} must be a time like 14:00.").format(_(spec.label)))
		return f"{int(h):02d}:{int(mnt):02d}"
	return "" if val is None else val


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "edit_settings")
def save_settings(property: str, module: str, changes) -> dict:
	"""Change some settings on one module page. Validates every key against
	the registry, refuses keys from another module, and writes one
	Activity log row with the before/after values."""
	assert_property_access(property)
	if isinstance(changes, str):
		changes = json.loads(changes or "{}")
	mod = BY_ID.get(module)
	if not mod:
		frappe.throw(_("Unknown settings page: {0}").format(module))
	if not can_edit(mod):
		frappe.throw(_("Your role can't change {0} settings.").format(_(mod.title)),
		             frappe.PermissionError)
	if not frappe.db.exists("Property", property):
		frappe.throw(_("Unknown property."))

	before_all = _values(property, mod)
	clean: dict = {}
	for key, val in (changes or {}).items():
		owner = SETTINGS.get(key)
		if not owner or owner[0].id != module:
			frappe.throw(_("{0} isn't a setting on this page.").format(key))
		clean[key] = _validate(owner[1], val)
	# The name is the property's ID (the doctype is named from this field), so
	# Frappe puts a plain edit back on every save. Rename it instead, last.
	new_name = clean.pop("property_name", None)
	if new_name is not None:
		new_name = " ".join(str(new_name).split())
		if not new_name:
			frappe.throw(_("Property name can't be empty."))
		if new_name == property:
			new_name = None
	if not clean and not new_name:
		return {"ok": True, "values": before_all}

	by_store: dict[str, dict] = {}
	for key, val in clean.items():
		by_store.setdefault(SETTINGS[key][1].store, {})[key] = val

	if by_store.get(P):
		doc = frappe.get_doc("Property", property)
		doc.update(by_store[P])
		doc.save(ignore_permissions=True)  # role checked above; controller validation still runs
	if by_store.get("turnover"):
		from kamra.turnover import ensure_default_profile
		name = ensure_default_profile(property)
		if name:
			tp = frappe.get_doc("Turnover Profile", name)
			tp.update(by_store["turnover"])
			tp.save(ignore_permissions=True)
	for key, val in (by_store.get("kv") or {}).items():
		write_kv(property, key, val)
	for key, val in (by_store.get("secret") or {}).items():
		if val:
			from kamra.bot_check import set_secret
			set_secret(property, val)
	clear_cache(property)
	if new_name:
		# ponytail: Frappe's own rename rewrites every link (all 73 are Link
		# fields). The screen reloads on `renamed_to`.
		from frappe.model.rename_doc import rename_doc  # frappe.rename_doc has no ignore_permissions
		rename_doc("Property", property, new_name, ignore_permissions=True, show_alert=False)
		clear_cache(property)
		property = new_name
		clear_cache(property)

	after_all = _values(property, mod)
	changed = {k: after_all[k] for k in clean if before_all.get(k) != after_all.get(k)}
	# a new secret is a change even though the stored value is never shown
	for key, val in clean.items():
		if SETTINGS[key][1].store == "secret" and val:
			changed[key] = "********"
	if changed:
		from kamra.savings import log_action
		labels = ", ".join(SETTINGS[k][1].label for k in changed)
		safe_before = {k: ("" if SETTINGS[k][1].store == "secret" else before_all.get(k))
		               for k in changed}
		safe_after = {k: ("" if SETTINGS[k][1].store == "secret" else changed[k])
		              for k in changed}
		log_action("settings_changed", "Property", property, property=property,
		           rationale=f"{mod.title} settings: {labels}",
		           before_snapshot=safe_before,
		           after_snapshot=safe_after)
	if "country" in changed or "currency" in changed:
		frappe.clear_cache()
	out = {"ok": True, "values": after_all, "changed": list(changed)}
	if new_name:
		out["renamed_to"] = new_name
	return out


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "configure")
def set_module_enabled(property: str, module: str, enabled) -> dict:
	"""Switch one module on or off for the property."""
	from kamra.api import set_enabled_modules
	mod = BY_ID.get(module)
	if not mod or not mod.toggle:
		frappe.throw(_("{0} can't be switched off.").format(module))
	on = str(enabled).lower() in ("1", "true")
	current = set(_enabled_modules(property))
	current = current | {module} if on else current - {module}
	res = set_enabled_modules(property, sorted(current))
	from kamra.savings import log_action
	log_action("module_enabled" if on else "module_disabled", "Property", property,
	           property=property, rationale=f"{mod.title} switched {'on' if on else 'off'}")
	return res


# --- copy settings to other properties (#1013) -----------------------------
# An explicit allowlist of Property fields that can sensibly be the same at
# several properties. A field not listed here is never copied, so a new
# Property field stays put until someone adds it on purpose. Identity,
# address, contact, tax IDs, images, page slug, tracking IDs, door/access
# text, MCP access and the business date are left out by design.
# ponytail: Property fields only; Property Setting (kv) rows, the turnover
# profile and child tables (cancellation tiers, FAQs) are a follow-up.
COPY_GROUPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
	("times", "Check-in & check-out", (
		"checkin_time", "checkout_time", "auto_check_in", "auto_check_out",
		"auto_send_checkin_links", "require_precheckin_for_access",
		"non_guaranteed_release_time", "hourly_view_start", "hourly_view_end")),
	("stay", "Minimum stay & booking mode", (
		"minimum_nights", "booking_mode", "hold_minutes", "overbooking_pct",
		"whole_price_follows_dates")),
	("fees", "Deposits & fees", (
		"security_deposit_amount", "deposit_pct", "cleaning_fee",
		"cleaning_fee_taxable", "registration_fee", "default_company_billing")),
	("tax", "Taxes & city tax", (
		"gst_mode", "gst_slab_threshold", "gst_rate_low", "gst_rate_high",
		"rates_include_tax", "no_tax", "room_levy_label", "room_levy_percent",
		"room_levy_basis", "room_levy_amount", "room_levy_max_nights",
		"room_levy_children_exempt", "room_levy_child_exempt_age",
		"room_levy_taxable", "rates_include_levy", "levy_room_only")),
	("cancellation", "Cancellation & no-show", (
		"free_cancel_days", "cancellation_fee", "no_show_charge", "no_show_timing",
		"protect_late_arrivals", "waive_no_show_fee_for_ota",
		"no_show_credit_default")),
	("payment", "Booking payment", ("booking_payment_mode", "advance_percent")),
	("house_rules", "House rules, pets, children & extra beds", (
		"house_rules", "pets_policy", "pets_allowed", "pet_charge",
		"pet_charge_basis", "children_policy", "extra_bed_policy")),
	("booking_engine", "Booking engine", (
		"booking_engine_enabled", "booking_language", "brand_accent", "sell_message")),
	("modules", "Modules", ("enabled_modules",)),
	("cashier", "Cashier", ("require_cashier_pin", "petty_cash_float")),
	("privacy", "Data retention", (
		"id_retention", "guest_retention_months", "message_retention_days")),
)
COPY_FIELDS = {f: g for g, _label, fields in COPY_GROUPS for f in fields}


def _shown(v):
	"""A value as JSON can carry it (Time fields come back as timedelta)."""
	return v if v is None or isinstance(v, (int, float, str)) else str(v)


def _copied_value(field, value):
	"""Front desk and admin stay on whatever the source runs, as in
	set_enabled_modules: without admin nobody could switch it back on.
	Empty means every module, so it stays empty."""
	if field != "enabled_modules" or not (value or "").strip():
		return value
	picked = {m.strip() for m in value.split(",") if m.strip()}
	return ",".join(sorted(picked | {"front-desk", "admin"}))


@frappe.whitelist()
@require_perm("Property", "edit_settings")
def copy_settings_groups() -> list:
	"""The groups and fields copy_property_settings may copy, with labels."""
	meta = frappe.get_meta("Property")
	return [{"id": g, "label": label,
	         "fields": [{"key": f, "label": meta.get_label(f)} for f in fields]}
	        for g, label, fields in COPY_GROUPS]


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "edit_settings")
def copy_property_settings(source: str, targets, fields=None, dry_run=1) -> dict:
	"""Copy allowlisted Property fields (all of them, or `fields`) from
	`source` to each of `targets` (a list, or "all" = every property the
	user may write). dry_run=1 returns, per target, field: old -> new for
	the fields that would change and writes nothing; dry_run=0 saves each
	target through the controller and logs the change."""
	assert_property_access(source)
	if not frappe.db.exists("Property", source) or not frappe.has_permission(
			"Property", "read", doc=source):
		frappe.throw(_("You can't read {0}.").format(source), frappe.PermissionError)
	if isinstance(fields, str):
		fields = json.loads(fields) if fields.strip() else None
	keys = list(fields) if fields else list(COPY_FIELDS)
	bad = [k for k in keys if k not in COPY_FIELDS]
	if bad:
		frappe.throw(_("These fields can't be copied: {0}").format(", ".join(bad)))
	if targets == "all":
		targets = [p for p in frappe.get_list("Property", filters={"disabled": 0},
		                                     pluck="name")
		           if frappe.has_permission("Property", "write", doc=p)]
	elif isinstance(targets, str):
		targets = json.loads(targets)
	targets = [t for t in dict.fromkeys(targets or []) if t != source]
	if not targets:
		frappe.throw(_("Pick at least one other property."))
	for t in targets:
		assert_property_access(t)
		if not frappe.db.exists("Property", t) or not frappe.has_permission(
				"Property", "write", doc=t):
			frappe.throw(_("You can't change {0}.").format(t), frappe.PermissionError)

	src = frappe.get_doc("Property", source)
	dry = str(dry_run).lower() not in ("0", "false")
	money = {f.fieldname for f in frappe.get_meta("Property").fields
	         if f.fieldtype == "Currency"}
	out, skipped = {}, {}
	for t in targets:
		doc = frappe.get_doc("Property", t)
		# an amount means a different sum in another currency: leave it
		other_currency = (doc.currency or "") != (src.currency or "")
		skipped[t] = [k for k in keys if other_currency and k in money]
		wanted = {k: _copied_value(k, src.get(k)) for k in keys
		          if k not in skipped[t]}
		diff = {k: {"old": _shown(doc.get(k)), "new": _shown(v)}
		        for k, v in wanted.items() if _shown(doc.get(k)) != _shown(v)}
		out[t] = diff
		if dry or not diff:
			continue
		doc.update({k: wanted[k] for k in diff})
		doc.save()  # write permission checked again, validation and version history run
		clear_cache(t)
		from kamra.savings import log_action
		log_action("settings_changed", "Property", t, property=t,
		           rationale=f"Settings copied from {source}: {', '.join(diff)}",
		           before_snapshot={k: v["old"] for k, v in diff.items()},
		           after_snapshot={k: v["new"] for k, v in diff.items()})
	return {"dry_run": dry, "source": source, "changes": out,
	        "skipped": {t: k for t, k in skipped.items() if k}}
