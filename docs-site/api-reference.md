---
outline: 2
---

# REST API reference

Every endpoint below is a whitelisted function - the same governed layer
the UI and the AI use. **761 endpoints**, generated from the source
(`docs-site/gen_api.py`), so this page always matches the code.

## Calling convention

```
POST https://<your-kamra>/api/method/kamra.<module>.<function>
Authorization: token <api_key>:<api_secret>
Content-Type: application/json
```

- Get keys from **Kamra Agent → Connect your AI** (Claude OAuth, role-scoped) or the
  dedicated agent user for services.
- Responses: `{"message": <return value>}`. Errors are HTTP 4xx with a
  readable reason.
- **Try it in Postman:** [download the collection](/kamra.postman_collection.json),
  set `base_url`, `api_key` and `api_secret` collection variables, go.
- Endpoints marked **public** are `allow_guest` (no token; rate-limited).
- What we promise not to break, and how a name is retired:
  [API stability](/api-stability) and the machine-readable
  [contract.json](/contract.json).


## Core (front desk, folios, guests, rooms)

### `kamra.api.plan_lock`

**GET/POST**

For the launcher and Settings: the plan's modules (None = no cap), the
modules it leaves locked, and where the owner unlocks them.

### `kamra.api.enabled_modules`

**GET/POST** · permission: `Property: view_modules` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`, `Night Auditor`, `F&B Manager`

Which parts of Kamra this property runs. Empty setting = all of
them, so an existing property keeps working untouched. Capped at the
Kamra Cloud plan (plan_modules).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.api.hotel_mode`

**GET/POST** · permission: `Property: view_modules` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`, `Night Auditor`, `F&B Manager`

Simple (a short menu for a small hotel) or Advanced (the full menu).
It only shapes the menu and Today: access and data stay the same.
Changed in Settings, Property.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.api.set_enabled_modules`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Turn parts of the product on or off for one property.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `modules` | yes |  |

### `kamra.api.csrf_token` <Badge type='tip' text='public' />

**GET/POST**

The session's current CSRF token. An open tab asks for it when its
page-load token went stale because someone signed in or out in another
tab (Frappe rotates the token on login). None for a guest. A GET, like
the boot page that already carries the token, and readable only by the
same origin.

### `kamra.api.whoami` <Badge type='tip' text='public' />

**GET/POST**

Current user + roles - drives which modules the UI shows.

allow_guest so the SPA's initial "am I logged in?" probe returns
{user: "Guest"} cleanly instead of a 403 in the console.

### `kamra.api.developer_info`

**GET/POST** · roles: `System Manager`, `Administrator`

REST base URL + whether the current user already has an API key.

Drives the on-site Developers page. The secret itself is never returned
here - Frappe stores it hashed; it's only shown once, at generation time.

### `kamra.api.generate_api_key`

**POST** · roles: `System Manager`, `Administrator`

Generate (or rotate) the current user's REST API key + secret.

Self-service: acts only on the signed-in user, so any authenticated staff
member can mint a key scoped to their own roles. The secret is returned
once here and stored hashed thereafter.

### `kamra.api.upload_room_image`

**GET/POST** · permission: `Property: upload_images` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Uploads an image file for room types / properties to public files.

### `kamra.api.set_room_rate`

**GET/POST** · permission: `Rate Plan: set_rates` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Kamra Agent`

Set the nightly rate for a room type over a date range - bounded by
the owner's Rate Guardrails (PRD FR-30). This is the Revenue Agent's
write tool: it can never price outside the rails.

Upserts the active Absolute Season this tool wrote earlier for the exact
same (property, room_type, start_date, end_date, canonical days_of_week) so
repeated adjustments do not accumulate duplicate rules. A season made by
hand on the same dates is left as it is.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room_type` | yes |  |
| `start_date` | yes |  |
| `end_date` | yes |  |
| `rate` | yes |  |
| `reason` | no | `''` |
| `agent` | no | `None` |
| `days_of_week` | no | `None` |

### `kamra.api.list_holiday_packages`

**GET/POST** · permission: `Rate Plan: view_rates` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

List Holiday Packages configured for a property (rates by occupancy, dates, nights, terms).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `include_disabled` | no | `False` |

### `kamra.api.create_holiday_package`

**POST** · permission: `Rate Plan: set_rates` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Kamra Agent`

Create a new Holiday Package for a property (e.g. Semana Santa, Carnaval, Reveillon).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `package_name` | yes |  |
| `start_date` | yes |  |
| `end_date` | yes |  |
| `price_2_pax` | yes |  |
| `package_nights` | no | `None` |
| `room_type` | no | `None` |
| `price_1_pax` | no | `None` |
| `price_3_pax` | no | `None` |
| `price_4_pax` | no | `None` |
| `price_5_pax` | no | `None` |
| `extra_adult_price` | no | `None` |
| `child_price` | no | `None` |
| `extra_night_percent` | no | `None` |
| `extra_night_price` | no | `None` |
| `ota_strategy` | no | `None` |
| `ota_daily_rate` | no | `None` |
| `advance_percent` | no | `None` |
| `non_refundable` | no | `None` |
| `inclusions` | no | `None` |
| `priority` | no | `None` |
| `disabled` | no | `None` |
| `allow_duplicate_name` | no | `False` |
| `reason` | no | `''` |

### `kamra.api.update_holiday_package`

**POST** · permission: `Rate Plan: set_rates` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Kamra Agent`

Update rates, duration, dates, or terms of an existing Holiday Package (e.g. PKG-00013 / Revellion).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `package` | yes |  |
| `price_1_pax` | no | `None` |
| `price_2_pax` | no | `None` |
| `price_3_pax` | no | `None` |
| `price_4_pax` | no | `None` |
| `price_5_pax` | no | `None` |
| `extra_adult_price` | no | `None` |
| `child_price` | no | `None` |
| `package_nights` | no | `None` |
| `extra_night_percent` | no | `None` |
| `extra_night_price` | no | `None` |
| `ota_daily_rate` | no | `None` |
| `advance_percent` | no | `None` |
| `start_date` | no | `None` |
| `end_date` | no | `None` |
| `inclusions` | no | `None` |
| `disabled` | no | `None` |
| `reason` | no | `''` |

### `kamra.api.owner_briefing`

**GET/POST** · permission: `Rate Plan: configure` · default roles: `System Manager`, `Hotel Admin`

Deterministic numbers for the owner's morning briefing (PRD FR-70).
An LLM turns this into prose; it never invents the figures.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `date` | no | `None` |

### `kamra.api.setup_property`

**GET/POST**

One-call property onboarding - the wizard's submit button and the
migration agent's tool. payload = {property:{property_name, city,
gstin?, phone?, ...}, room_types:[{code,name,base_price,adults?,
extra_adult_price?,tax_percent?}], rooms:[{room_type_code,
numbers:["101","102"]}], meal_plans:[{code,label?,price_per_adult}],
mode?: "Simple"|"Advanced" (Advanced when left out)}

| Param | Required | Default |
| --- | --- | --- |
| `payload` | yes |  |

### `kamra.api.import_bookings`

**GET/POST**

Bulk booking import - the switch-over tool. Each row: {guest_name,
phone?, room_type_code, check_in, check_out, adults?, children?,
amount_after_tax?, channel?, status?}. Rows with a fixed amount keep
it (auto_price off); others are priced by the engine.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `bookings` | yes |  |

### `kamra.api.registration_card`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Everything the printed GRC (guest registration card) needs.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.cash_summary`

**GET/POST** · permission: `Cashier Session: view_cash_summary` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `Night Auditor`, `Revenue Manager`

Collections: what the system says came in, per payment mode, taken
at a till or not (cashier.cash_summary_v2).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `date` | no | `None` |
| `to_date` | no | `None` |

### `kamra.api.record_advance`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Take a deposit / advance on a booking before arrival (#114). Opens
the guest folio early so the money sits on the stay from day one and
the balance at check-in is right; recorded through add_folio_payment,
so the till, cashier PIN and ledger see it like any other payment.
A Held / Pending Payment booking is confirmed by it.

Pass idempotency_key (one per "Take advance" press): a retry with the
same key returns the first result instead of posting again.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `amount` | yes |  |
| `mode` | no | `'Cash'` |
| `reference` | no | `None` |
| `pin` | no | `None` |
| `idempotency_key` | no | `None` |
| `card_network` | no | `None` |
| `card_last4` | no | `None` |

### `kamra.api.deposit_payment_link`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

A payment link for the booking deposit - the deposit still due by
default, or any amount the desk agrees with the guest. Paid through the
gateway, it posts to the folio as an Advance (settle_payment_link).

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `amount` | no | `None` |

### `kamra.api.simulate_payment_link`

**POST** · permission: `Security Deposit: refund_deposit` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`

Test mode only: act as the gateway and mark the outstanding link
paid - for demos and training, never on a live gateway.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.security_deposit`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

The stay's refundable security (damage) deposit: policy amount, what
is held, withheld and refunded, its history and which actions are open.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.collect_security_deposit`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Take a refundable security deposit (villas: the damage deposit). Lands
on the guest folio as a Security Deposit payment and in the Deposit
ledger - a liability held for the guest, never revenue. Cashier PIN and
open till as for any payment.

Pass idempotency_key (one per Collect press): a retry with the same key
returns the first result instead of posting again.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `amount` | yes |  |
| `mode` | no | `'Cash'` |
| `reference` | no | `None` |
| `pin` | no | `None` |
| `idempotency_key` | no | `None` |

### `kamra.api.waive_security_deposit`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Waive the property's security deposit for this stay (reason required).
Refused once money has been taken - refund it instead.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `reason` | yes |  |

### `kamra.api.withhold_security_deposit`

**POST** · permission: `Security Deposit: refund_deposit` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`

Keep all or part of the held deposit against damage (reason required).
The withheld part posts as a damage charge on the guest folio and moves
from the Deposit ledger to the Guest ledger to pay it.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `amount` | yes |  |
| `reason` | yes |  |
| `evidence` | no | `None` |
| `pin` | no | `None` |

### `kamra.api.refund_security_deposit`

**POST** · permission: `Security Deposit: refund_deposit` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`

Refund what is still held (all of it by default) through the folio
refund path - till, folio and a Deposit-ledger debit. Cashier PIN.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `amount` | no | `None` |
| `mode` | no | `None` |
| `note` | no | `None` |
| `pin` | no | `None` |
| `idempotency_key` | no | `None` |

### `kamra.api.release_access_instructions`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `force` | no | `0` |

### `kamra.api.confirm_pending_reservation`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Mark Held / Pending Payment / Requested as Confirmed (host or payment).

A Held enquiry is priced again first. If today's price differs from the
held one and `reprice` is not given, nothing changes: the answer has
price_changed=1 with held_total and current_total, and the desk calls
again with reprice=1 (book at today's price) or reprice=0 (keep the
held price). A hand-priced or OTA-priced hold is never re-priced.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `reprice` | no | `None` |

### `kamra.api.folio_payment_link`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

A link for the folio's balance, or for part of it (a deposit, one
night): amount must be more than zero and no more than the balance.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `amount` | no | `None` |

### `kamra.api.hk_queue`

**GET/POST** · permission: `Housekeeping Task: do_housekeeping` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

The housekeeper's phone view: prioritized task queue + room board.
Checkout cleans for rooms with an arrival today jump the queue.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.api.hk_update_task`

**GET/POST** · permission: `Housekeeping Task: do_housekeeping` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Start or complete a housekeeping task from the phone.

`expected` is the status the phone last saw - sent by a change queued
during an outage (#228). If the task moved on meanwhile it is refused,
never applied over someone else's change.

An Inspection is completed by passing it: Done on an inspection is taken
as Verified, which moves the room to Ready (inspection required by the
turnover profile) or Inspected - never back to plain Clean. Verifying -
an inspection or anyone's clean - is a supervisor's call, the same rule
set_housekeeping_status applies to Inspected / Ready.

| Param | Required | Default |
| --- | --- | --- |
| `task` | yes |  |
| `status` | yes |  |
| `expected` | no | `None` |

### `kamra.api.hk_upload_media`

**POST** · permission: `Housekeeping Task: do_housekeeping` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Attach a completion photo/video (proof of clean) to a housekeeping task.

Uploaded from the housekeeper's phone while the room is being serviced. Stored
private and attached to the task, so it stays with the record after the task
closes and drops out of the live queue; the viewers read it through the
session (File permission follows the task's, per property).

| Param | Required | Default |
| --- | --- | --- |
| `task` | yes |  |

### `kamra.api.hk_delete_media`

**POST** · permission: `Housekeeping Task: do_housekeeping` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Remove a completion photo/video from a housekeeping task.

| Param | Required | Default |
| --- | --- | --- |
| `task` | yes |  |
| `file_url` | yes |  |

### `kamra.api.hk_task_media`

**GET/POST** · permission: `Housekeeping Task: do_housekeeping` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Completion photos/videos attached to one housekeeping task (newest first).

| Param | Required | Default |
| --- | --- | --- |
| `task` | yes |  |

### `kamra.api.hk_room_media`

**GET/POST** · permission: `Room: update_rooms` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Photos/videos from the room's LATEST cleaning only - so the front desk
sees just the most recent clean, not older cycles. Lets reception confirm a
room is genuinely guest-ready.

| Param | Required | Default |
| --- | --- | --- |
| `room` | yes |  |

### `kamra.api.hk_staff`

**GET/POST** · permission: `Housekeeping Task: supervise` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Housekeeping Supervisor`

Who a supervisor can hand a housekeeping task to at this property.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.api.hk_assign_task`

**POST** · permission: `Housekeeping Task: do_housekeeping` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

A supervisor hands a task to a specific housekeeper (awaits accept).
Attendants take work from the pool with hk_claim_task; handing a task to
someone else is the supervisor's (or desk's) call, and only to a
housekeeper who can work this property.

| Param | Required | Default |
| --- | --- | --- |
| `task` | yes |  |
| `user` | yes |  |

### `kamra.api.hk_claim_task`

**POST** · permission: `Housekeeping Task: do_housekeeping` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

A housekeeper takes an unassigned task from the pool for themselves.

| Param | Required | Default |
| --- | --- | --- |
| `task` | yes |  |

### `kamra.api.hk_accept_task`

**POST** · permission: `Housekeeping Task: do_housekeeping` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

The assigned housekeeper accepts the task handed to them.

| Param | Required | Default |
| --- | --- | --- |
| `task` | yes |  |

### `kamra.api.hk_reject_task`

**POST** · permission: `Housekeeping Task: do_housekeeping` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Decline a task - it drops back into the pool for someone else,
keeping the reason on record.

| Param | Required | Default |
| --- | --- | --- |
| `task` | yes |  |
| `reason` | no | `''` |

### `kamra.api.hk_log_item`

**POST** · permission: `Room: update_rooms` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

A floor housekeeper logs a lost/found/missing/damaged item from the
phone. Lands in the Lost & Found register for the desk to reconcile.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `item_description` | yes |  |
| `condition` | no | `'Found'` |
| `room` | no | `None` |

### `kamra.api.hk_post_consumable`

**POST** · permission: `Room: update_rooms` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Housekeeping posts what they find in the room - minibar consumption or
laundry - onto the in-house guest's folio. Scoped to those two types so
the floor can't touch discounts, allowances or room charges.

| Param | Required | Default |
| --- | --- | --- |
| `room` | yes |  |
| `charge_type` | yes |  |
| `description` | yes |  |
| `amount` | yes |  |

### `kamra.api.create_ticket`

**GET/POST** · permission: `Service Ticket: handle_requests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Create a guest-request ticket. This is also the agent tool for
'guest wants towels / AC is broken' - PRD FR-42.

rooms: more rooms with the same problem (a floor's Wi-Fi, say). Each
room gets its own ticket, all linked to the first one.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `subject` | yes |  |
| `category` | yes |  |
| `priority` | no | `'Medium'` |
| `room` | no | `None` |
| `reservation` | no | `None` |
| `guest` | no | `None` |
| `description` | no | `None` |
| `source` | no | `'Manual'` |
| `rooms` | no | `None` |

### `kamra.api.tickets_list`

**GET/POST** · permission: `Service Ticket: handle_requests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `show_closed` | no | `0` |

### `kamra.api.advance_ticket`

**GET/POST** · permission: `Service Ticket: handle_requests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `ticket` | yes |  |
| `status` | yes |  |
| `resolution_note` | no | `None` |

### `kamra.api.get_folio`

**GET/POST** · permission: `Folio: view_folio` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

Folio for a reservation - opens one if the guest is checked in.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.add_folio_charge`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Post a charge typed at the desk. tax_inclusive=1 reads `amount` as the
price with the tax in it and takes the tax out; 0 adds the tax on top.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `charge_type` | yes |  |
| `description` | yes |  |
| `amount` | yes |  |
| `gst_rate` | no | `0` |
| `posting_date` | no | `None` |
| `is_alcohol` | no | `0` |
| `reservation` | no | `None` |
| `levy` | no | `None` |
| `tax_inclusive` | no | `0` |

### `kamra.api.add_folio_payment`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Record money received on the stay ledger. kind labels WHY it came
in - Payment (against the bill), Advance (collected before/at
check-in) or Security Deposit (held, refundable). Refunds go through
refund_folio_payment so they can never be entered by accident.

currency: leave out (or pass the home currency) for a normal payment.
A foreign code means `amount` is the foreign money received (cash or a
bank transfer); the server converts it at today's buy rate, posts the
home amount and keeps the foreign amount and rate on the row.
A retry with the same idempotency_key returns the folio without
posting again.

card_network / card_last4: for a Card payment, the network from the card
machine slip (Visa, RuPay, ...) and optionally the last 4 digits. Kept on
the payment and the till entry so collections can be split by network.

overseas_card=1 on a Card payment (kind Payment) adds the property's card
surcharge (kamra.card_surcharge): `amount` is what goes against the bill,
the surcharge posts as its own Card Surcharge line, and the payment is
recorded as amount + surcharge + its tax, what payment_quote showed and
the card machine charged.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `mode` | yes |  |
| `amount` | yes |  |
| `reference` | no | `None` |
| `pin` | no | `None` |
| `kind` | no | `'Payment'` |
| `currency` | no | `None` |
| `idempotency_key` | no | `None` |
| `card_network` | no | `None` |
| `card_last4` | no | `None` |
| `overseas_card` | no | `0` |

### `kamra.api.add_folio_payments`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Record several payments in one request: one guest settling a bill
part by cash, part by card, part by UPI.

`payments` is a list of {folio, mode, amount, reference?, kind?,
idempotency_key?, card_network?, card_last4?, overseas_card?}. Each row is posted exactly as add_folio_payment
posts it (till, ledger, activity log), and all rows share one
transaction, so if any row is refused none is kept and the folio is
never left half-paid. Returns the folios touched and how many rows
were posted.

| Param | Required | Default |
| --- | --- | --- |
| `payments` | yes |  |
| `pin` | no | `None` |

### `kamra.api.refund_folio_payment`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Give money back on an open folio - a held security deposit at
checkout, or an over-collected advance. Stored as a negative ledger
row so every balance still sums exactly; a reason is mandatory.

payment_row refunds against one payment line: mode defaults to that
payment's mode (pass Cash to give cash back instead) and amount to what
is left of it. A retry with the same idempotency_key returns the first
refund instead of paying out twice. A Cash refund above the cashier's
limit (Cashier.max_cash_refund) needs a supervisor: one signed in, or one
who approves on the spot (supervisor + supervisor_pin).

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `amount` | no | `None` |
| `mode` | no | `None` |
| `reason` | no | `''` |
| `pin` | no | `None` |
| `reason_code` | no | `None` |
| `supervisor_pin` | no | `None` |
| `payment_row` | no | `None` |
| `idempotency_key` | no | `None` |
| `supervisor` | no | `None` |

### `kamra.api.payment_void_approvers`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

What the Void payment box asks for: whether the signed-in user approves
for themselves, and the supervisors who can approve on the spot.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |

### `kamra.api.void_folio_payment`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Take back a payment posted in error (wrong folio, wrong amount, typed
twice) on the business day it was posted. The payment line stays and a
line of the opposite sign follows it (same kind and mode, linked through
refund_of, reference "VOID: reason"), so the folio, the till and the
ledger net to zero. A supervisor approves; the reason is required and
logged. After night audit, or for money a gateway captured, refund it.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `payment_row` | yes |  |
| `reason` | no | `''` |
| `pin` | no | `None` |
| `supervisor` | no | `None` |
| `supervisor_pin` | no | `None` |

### `kamra.api.set_actual_times`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Correct the recorded arrival/departure moments - early check-ins
and late checkouts should show what actually happened, not just when
the button was pressed. Early/late charges stay explicit folio lines.

Guarded: arrival only on a stay that has checked in and never in the
future. An arrival earlier than the moment Check-in was pressed (the
guest came at 09:00, the desk pressed Check-in at 12:15) needs a
written `reason` and the cashier PIN (`pin`, where the property asks
for one), and still can't be before the day before the booked arrival;
the reason goes to the action log. Departure only after checkout, not
in the future, and its only lower bound is the arrival: there is no
"Check-out pressed" floor, by design, since a late press never hides
an earlier departure the way a late Check-in hides an early arrival.
Day-use hours are billed from the booked time, so neither moves the bill.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `actual_check_in` | no | `None` |
| `actual_check_out` | no | `None` |
| `reason` | no | `None` |
| `pin` | no | `None` |

### `kamra.api.void_folio_charge`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Remove a wrong charge line from an open folio (the bill-correction
path): the line stays and a signed reversal line with the reason and
user follows it (folio.void_charge). PIN-guarded like other money
actions for humans; agents are accountable through the action log.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `charge_row` | yes |  |
| `reason` | no | `''` |
| `pin` | no | `None` |
| `reason_code` | no | `None` |
| `supervisor_pin` | no | `None` |

### `kamra.api.correct_folio_charge`

**POST** · roles: `Finance`, `Front Desk`, `Kamra Agent`

Correct a posted line on an open folio without editing it: a reversal
of the original and a repost with the right amount, tax rate or charge
type, both linked to the original (corrects_row). Same roles, PIN and
Void reason codes as void_folio_charge. A retry with the same
idempotency_key returns the first correction.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `charge_row` | yes |  |
| `reason` | no | `''` |
| `amount` | no | `None` |
| `gst_rate` | no | `None` |
| `charge_type` | no | `None` |
| `description` | no | `None` |
| `pin` | no | `None` |
| `reason_code` | no | `None` |
| `supervisor_pin` | no | `None` |
| `idempotency_key` | no | `None` |

### `kamra.api.post_stay_charge`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Post a charge to a stay letting the billing rules pick the folio -
corporate room/meals land on the Company folio, alcohol and anything
unruled lands on the guest. The agent-facing way to post charges.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `charge_type` | yes |  |
| `description` | yes |  |
| `amount` | yes |  |
| `gst_rate` | no | `0` |
| `is_alcohol` | no | `0` |
| `levy` | no | `None` |

### `kamra.api.set_billing_rules`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Replace a company's billing rules. rules = [{charge_type, pay_by}].

| Param | Required | Default |
| --- | --- | --- |
| `company` | yes |  |
| `rules` | yes |  |

### `kamra.api.get_billing_rules`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `company` | yes |  |

### `kamra.api.company_billing_default`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

What this company pays when it has no billing rules: the property's
`default_company_billing` for a credit company, nothing otherwise.
`charge_types` is None when every charge type (except liquor) is covered.

| Param | Required | Default |
| --- | --- | --- |
| `company` | yes |  |
| `property` | no | `None` |

### `kamra.api.add_occupant_names`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Add the other people staying to the stay's occupant register by name
(at booking, before anyone's ID is seen). Names already on the register
are left as they are; age and ID are filled at check-in.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `names` | yes |  |

### `kamra.api.update_occupants`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Replace the stay's occupant register.
occupants = [{full_name, age, gender, nationality, id_type, id_number, phone,
              arrived_at, left_at}]
Guests sharing a room can arrive and leave at different times: see
_occupant_times for how arrived_at / left_at are kept.
A child keeps name and age only: no phone, and ID details only where the
country's register needs them (see localization.minor_id_kept).

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `occupants` | yes |  |

### `kamra.api.split_folio`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `folio_type` | no | `'Extra'` |

### `kamra.api.delete_folio`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Remove an empty split/extra folio created by mistake.

Guards: never the primary Guest folio, and only when it carries no
charges and no payments - money is never dropped this way.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |

### `kamra.api.transfer_folio_charge`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `from_folio` | yes |  |
| `charge_row` | yes |  |
| `to_folio` | yes |  |

### `kamra.api.transfer_folio_charges`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Move charge lines and payments off one open folio, ledger and all. Give
one target: to_folio (another folio of the same stay or group), to_company=1
(the stay's Company folio, opened if needed) or to_reservation (the open
Guest folio of another in-house stay here; Finance or Hotel Admin, with a
reason; charge lines only). payment_rows are Folio Payment row names; each
takes with it the rows that belong to it, like its refunds. All move or
none. A retry with the same idempotency_key returns the first move.

| Param | Required | Default |
| --- | --- | --- |
| `from_folio` | yes |  |
| `charge_rows` | no | `None` |
| `to_folio` | no | `None` |
| `to_company` | no | `0` |
| `to_reservation` | no | `None` |
| `reason` | no | `None` |
| `idempotency_key` | no | `None` |
| `payment_rows` | no | `None` |
| `pin` | no | `None` |

### `kamra.api.split_folio_charge`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Split one charge line between two folios - by percent or amount.

| Param | Required | Default |
| --- | --- | --- |
| `from_folio` | yes |  |
| `charge_row` | yes |  |
| `to_folio` | yes |  |
| `percent` | no | `None` |
| `amount` | no | `None` |

### `kamra.api.open_guest_bills`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

A separate bill for each guest sharing the room: one Extra folio per
other occupant (or per name given), invoiced in that guest's name. The
main guest keeps the Guest folio.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `names` | no | `None` |

### `kamra.api.share_folio_charges`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Share charge lines (room nights) between the guests' bills: evenly,
or by a percent per other bill (`shares`); the source keeps the rest.

| Param | Required | Default |
| --- | --- | --- |
| `from_folio` | yes |  |
| `charge_rows` | yes |  |
| `to_folios` | yes |  |
| `shares` | no | `None` |

### `kamra.api.change_stay_company`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Change (or remove) the company a stay bills to, mid-stay or at
check-out. Charges posted from now on route by the new company's
billing rules. Charges already posted move too: `move="rules"` puts
each line where the new company's rules send it (company bill or the
guest's), `move="guest"` sends everything on the company bill back to
the guest. Refused once a bill was issued to the old company. Credit
control runs for the new company. The rate stays as booked; who and
why go on the record.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `reason` | yes |  |
| `company` | no | `None` |
| `move` | no | `'rules'` |
| `override_reason` | no | `None` |

### `kamra.api.reservation_folios`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

All folios of a stay (guest + splits) with balances - plus the
group master folio when the stay belongs to a group, so charges can
be moved between a guest's bill and the company's consolidated one.
group_rooms=1 adds the open folios of the group's other rooms, each
marked other_room with its room_number and guest_name, so the group's
bill can send lines and payments to any room.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `group_rooms` | no | `0` |

### `kamra.api.group_master_folio`

**GET/POST** · permission: `Group Booking: bill_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Get-or-create the group's consolidated company folio.

| Param | Required | Default |
| --- | --- | --- |
| `group_booking` | yes |  |

### `kamra.api.group_folios`

**GET/POST** · permission: `Group Booking: bill_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

The whole group's billing picture: the master folio plus every
member reservation's folios, with balances.

| Param | Required | Default |
| --- | --- | --- |
| `group_booking` | yes |  |

### `kamra.api.set_group_master`

**POST** · permission: `Group Booking: manage_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Make this room the group's main room: its guest pays for the group.
An open group bill moves with it (re-anchored to the new main room).

| Param | Required | Default |
| --- | --- | --- |
| `group_booking` | yes |  |
| `reservation` | yes |  |

### `kamra.api.set_pays_own_charges`

**POST** · permission: `Reservation: plan_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

Opt a group room out of the main room's bill (or back in). Affects new
charges only; move lines already posted with transfer_folio_charges.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `value` | no | `1` |

### `kamra.api.settle_group_bill`

**POST** · permission: `Group Booking: bill_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Settle the group's master bill: take a payment on it (`mode`, and
`amount`, default the whole balance) or, for a group whose company has
credit, move the balance to the city ledger. The bill closes (and is
invoiced) once nothing is left on it. Allowed while rooms are still in
house: the reply warns, and their later charges open a new group bill.

| Param | Required | Default |
| --- | --- | --- |
| `group_booking` | yes |  |
| `mode` | no | `None` |
| `amount` | no | `None` |
| `to_city_ledger` | no | `0` |
| `reference` | no | `None` |
| `pin` | no | `None` |
| `credit_override_reason` | no | `None` |
| `card_network` | no | `None` |
| `card_last4` | no | `None` |

### `kamra.api.close_folio`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Close a settled folio and issue its invoice number.

The Guest folio of a stay that is still checked in stays open, so
tonight's charges and the night audit have a bill to post to. Invoice
what is already paid with part_settle_folio (Settle & continue stay).
Any other folio, including a company folio, can still close while the
guest is in house.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `pin` | no | `None` |

### `kamra.api.post_allowance`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Write off part of a bill against a specific folio, with a reason.

When the property wants a manager's approval (Settings, Finance:
allowance_approval / allowance_approval_above) or the reason code needs
a supervisor, the allowance does not touch the folio yet: it becomes a
Pending Allowance Request ({"pending": True, "request": ...}) that a
manager approves on the spot with their PIN, or later from the list
(decide_allowance). A manager's own allowance posts at once, signed
with their own PIN (`pin`) whatever the property's cashier PIN setting.
AI agents can ask, never approve. Every allowance that posts gets a
voucher serial (allowance_voucher).

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `amount` | yes |  |
| `reason` | no | `''` |
| `gst_rate` | no | `0` |
| `pin` | no | `None` |
| `reason_code` | no | `None` |

### `kamra.api.addon_catalogue`

**GET/POST** · permission: `Folio: view_folio` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

The property's add-ons (Experience) the desk can put on this folio:
a Charge adds to the bill, a Credit comes off it (post_addon).

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |

### `kamra.api.post_addon`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Put an add-on from the catalogue on an open folio, `qty` of them.
A Charge add-on posts like a hand-posted extra (tax on top, the levy
where extras carry it). A Credit add-on (a voucher or package credit)
is an allowance of the same price: a minus line that reverses tax at
the add-on's rate, under the property's allowance approval, PIN and
voucher serial, exactly as Pass an allowance.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `experience` | yes |  |
| `qty` | no | `1` |
| `pin` | no | `None` |
| `reason_code` | no | `None` |

### `kamra.api.post_discount`

**POST** · roles: `Finance`, `Front Desk`, `Kamra Agent`

Give a discount on the room nights already on the bill: a percent, or
an amount for the whole stay or per room night. A promo code
(voucher_code, a Discount Voucher) sets the kind and value instead.

It posts as an allowance, so the property's allowance approval, the
voucher serial and the allowance report all apply: above the approval
line the desk only asks and a manager approves. preview=1 returns the
lines without posting.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `value` | no | `0` |
| `kind` | no | `'Percent'` |
| `basis` | no | `'Stay'` |
| `reason` | no | `''` |
| `reason_code` | no | `None` |
| `pin` | no | `None` |
| `voucher_code` | no | `None` |
| `preview` | no | `0` |

### `kamra.api.decide_allowance`

**POST** · permission: `Folio: handle_allowances` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`

Approve or reject a pending allowance. The approver is the signed-in
manager, or, on the spot at the desk, a manager who picks their name
and types their own PIN (supervisor + supervisor_pin). Approving posts
it on the folio; a rejection needs a note and is kept with who and why.
AI agents never decide.

| Param | Required | Default |
| --- | --- | --- |
| `allowance_request` | yes |  |
| `approve` | no | `1` |
| `note` | no | `''` |
| `pin` | no | `None` |
| `supervisor` | no | `None` |
| `supervisor_pin` | no | `None` |

### `kamra.api.allowance_requests`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Allowances waiting for a manager (or decided ones, by status), with
the stay they are for. can_decide says if the caller may approve.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `status` | no | `'Pending'` |
| `folio` | no | `None` |
| `city_ledger_account` | no | `None` |

### `kamra.api.allowance_voucher`

**GET/POST** · permission: `Folio: handle_allowances` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`

The printable allowance voucher for a posted allowance, by request
name or serial: who asked, the manager who approved it with their PIN,
and what it took off the bill. Rejected or waiting requests have none.

| Param | Required | Default |
| --- | --- | --- |
| `allowance_request` | yes |  |

### `kamra.api.allowance_approvers`

**GET/POST** · permission: `Folio: handle_allowances` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`

Managers who can approve an allowance on the spot here (role from
the property setting, cashier PIN set). Names only.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.api.part_settle_folio`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Interim invoice mid-stay: freeze the paid folio, open a fresh one.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `pin` | no | `None` |

### `kamra.api.cancel_invoice`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Void an invoice into the register and reopen the folio for correction.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `reason` | yes |  |
| `pin` | no | `None` |

### `kamra.api.folio_invoice`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Everything the bill needs to print itself.

A tax invoice is a legal document, not a screenshot of a table: the
service code belongs on each LINE (a room night, a restaurant cover
and a laundry bag are three different supplies), the tax has to be
named the way the country names it, the total has to appear in words,
and the guest wants a summary by what they bought before they read
forty lines. All of that is assembled here so every surface that
prints a bill - the folio screen, a PDF, an email - agrees.

Statement fields (stable for integrations):

- `lines`: each charge line: row, posting_date, stay_date,
  charge_type, description, qty, rate, amount (pre-tax), gst_rate,
  gst_amount, total, service_code, transaction_code, gl_code (as
  posted), corrects_row (a correction's original line), reservation,
  is_alcohol, auto_posted, extra_bed (1 on the extra bed's part of a
  room night and on the levy on it)
- `payments`: row, posting_date, payment_kind, mode, amount (refunds
  negative), reference, currency, fx_amount, exchange_rate,
  transaction_code, gl_code, refund_of (the payment a refund is against),
  move_group (payments sharing one move to another bill together; null
  for one that stays), deposit_of (the room and guest a security deposit
  line belongs to, when this bill isn't theirs; else null)
- `statement`: lines and payments in date order: date, row, kind
  (Charge or the payment kind), charge_type, description, reference,
  method, transaction_code, gl_code, charges, credits, tax, balance
  (running)
- `tax_summary`: per rate, taxable, total_tax and the country's parts
- `levy_total`: null where the bill carries no levy, else rows (the levy
  lines), totals (label, percent, amount, on) and subtotal
- `levy_combined`: this person reads bills with each levy as one total
- `allocations`: company payments that cleared this bill: payment,
  account, posting_date, reference, amount
- `folio`, `bill_to`, `guest`, `stay`, `property`, `document`

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |

### `kamra.api.run_night_audit`

**GET/POST** · permission: `Night Audit Run: run_audit` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

Close the current business date. Refused while a blocking pre-check
(kamra.night_audit.night_audit_precheck) has items, unless each is
listed in `acknowledge` (check keys) with a `note` giving the reason.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `business_date` | no | `None` |
| `acknowledge` | no | `None` |
| `note` | no | `None` |

### `kamra.api.gstr1_rows`

**GET/POST** · permission: `Night Audit Run: configure` · default roles: `System Manager`, `Hotel Admin`

Invoice-level rows for a GSTR-1 style export (v0: B2C summary).
Filter by property - each GSTIN files its own return. The return is the
India pack's: a property elsewhere is refused, and without a property
only the user's India properties are included.

| Param | Required | Default |
| --- | --- | --- |
| `from_date` | yes |  |
| `to_date` | yes |  |
| `property` | no | `None` |

### `kamra.api.guests_with_stats`

**GET/POST** · permission: `Guest: handle_guests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Guest list with stay stats - the CRM index.

| Param | Required | Default |
| --- | --- | --- |
| `search` | no | `None` |

### `kamra.api.guest_search`

**GET/POST** · permission: `Guest: handle_guests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Typeahead for attaching a booking to an existing profile.

| Param | Required | Default |
| --- | --- | --- |
| `q` | yes |  |

### `kamra.api.guest_alert`

**GET/POST** · permission: `Guest: handle_guests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Is the guest a booking would attach to blacklisted? The desk asks
before booking so the warning shows up front, not as a refusal at the
end. The chosen profile, else the profile with this phone number (which
create_booking reuses only when the typed name matches too).

| Param | Required | Default |
| --- | --- | --- |
| `guest` | no | `None` |
| `phone` | no | `None` |

### `kamra.api.set_guest_blacklist`

**POST** · permission: `Guest: configure` · default roles: `System Manager`, `Hotel Admin`

Blacklist a guest, or lift it. Hotel Admin only; a reason is required
either way and lands in the activity log with the before/after.

| Param | Required | Default |
| --- | --- | --- |
| `guest` | yes |  |
| `blacklisted` | yes |  |
| `reason` | yes |  |

### `kamra.api.merge_guests`

**GET/POST** · permission: `Guest: configure` · default roles: `System Manager`, `Hotel Admin`

Merge a duplicate profile into the surviving one: every record, log
entry and file that hangs from it is repointed, missing details are copied
over, and the duplicate is deleted. Money is untouched - folios keep their
lines and totals.

| Param | Required | Default |
| --- | --- | --- |
| `source` | yes |  |
| `target` | yes |  |

### `kamra.api.change_booking_guest`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

A different person turns up for a booking made under someone else's
name or number: move the booking to them, before check-in.

Pass `guest` (an existing profile) or `guest_name` + `phone` (a new
person). A new name and phone that match an existing profile reuse it, as
a booking does; otherwise a new profile is made. (A typed number that is
blacklisted is refused, without naming the profile to someone who may not
see it; a Hotel Admin's reason books the name typed.) The booking, and its own
folio, deposits, tickets and orders, now name the new guest and nothing
else changes: the old profile and its other stays are untouched, folio
lines and totals stay, the ID documents and photos stay with the old
profile, and WhatsApp messages already sent stay with the person they went
to. A pre-check-in link or form the old guest already used is cleared, and
so is the ID scan they uploaded for this booking (the file is deleted), so
their link stops working and the new guest starts again. People they listed
in online check-in are removed from the stay, unless the desk has since
confirmed one (an age, an ID scan or a photo).

Refused once the guest has checked in, checked out or the booking is
cancelled, and for a blacklisted guest unless a Hotel Admin gives a
reason (`blacklist_override_reason`). The change is commented on the
booking and logged.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `guest` | no | `None` |
| `guest_name` | no | `None` |
| `phone` | no | `None` |
| `reason` | no | `None` |
| `blacklist_override_reason` | no | `None` |

### `kamra.api.update_guest_name`

**POST** · permission: `Guest: handle_guests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Correct or update a guest's name in place on an existing profile.

Unlike ``change_booking_guest`` (which transfers a booking to a different
person before check-in), this edits the same Guest record without creating
a duplicate profile, wiping pre-check-in links/ID scans/companions, or
requiring check-in not to have happened. Open linked reservations, open
un-invoiced folios and other active records caching ``guest_name`` are
synced within the reservation's property (or the caller's accessible
properties on the guest-only path); closed or invoiced folios and past
stays are left untouched.

| Param | Required | Default |
| --- | --- | --- |
| `guest_name` | yes |  |
| `reservation` | no | `None` |
| `guest` | no | `None` |
| `reason` | no | `None` |

### `kamra.api.change_booking_source`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

The booking was keyed in under the wrong site, or as direct when it came
through one: correct where it came from, before check-in.

Pass `booked_via` (a name from Settings > Booking sources) and, for a
booking site, its `ota_ref`; or neither for a plain direct booking. Only
the source, the site, its reference and the site's commission change. The
price, the bill and who pays stay as they were (`company` in the answer
lets the desk check who pays).

Refused from check-in on, for a booking the channel manager brought in (its
changes and cancellations are matched on what it sent), and for a reference
another booking already holds. The change is commented on the booking and
logged.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `booked_via` | no | `None` |
| `ota_ref` | no | `None` |
| `reason` | no | `None` |

### `kamra.api.anonymize_guest`

**GET/POST** · permission: `Guest: configure` · default roles: `System Manager`, `Hotel Admin`

Right to erasure (DPDP s.12): see kamra.privacy.erase_guest. Stays
and bills stay for the books. Irreversible.

| Param | Required | Default |
| --- | --- | --- |
| `guest` | yes |  |

### `kamra.api.guest_journey`

**GET/POST** · permission: `Guest: handle_guests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

One guest's full story: profile, stats, chronological timeline.
This is the CRM detail view - and the context an AI concierge loads
before speaking to a returning guest.

| Param | Required | Default |
| --- | --- | --- |
| `guest` | yes |  |

### `kamra.api.my_properties`

**GET/POST**

Properties the current user may work with. frappe.get_list applies
User Permissions, so a property-restricted user sees only theirs.

### `kamra.api.front_desk_snapshot`

**GET/POST** · permission: `Property: view_snapshot` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`, `Kamra Agent`, `Night Auditor`

Everything the front desk needs for one day, in one call.

| Param | Required | Default |
| --- | --- | --- |
| `property` | no | `None` |
| `date` | no | `None` |

### `kamra.api.find_reservations`

**GET/POST** · permission: `Reservation: view_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`, `Kamra Agent`

Search reservations by guest name, room number, or reference - optionally
filtered by status. The way to resolve a room number or a name to an actual
reservation before acting on it.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `query` | no | `None` |
| `status` | no | `None` |
| `limit` | no | `20` |

### `kamra.api.find_invoices`

**GET/POST** · permission: `Folio: find_invoices` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Revenue Manager`

Resolve an invoice number (or partial) to its folio and stay, so the
command palette can jump straight from 'INV-KDP-26-00042' to the bill.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `query` | no | `None` |
| `limit` | no | `8` |

### `kamra.api.stay_instructions`

**GET/POST** · permission: `Reservation: follow_instructions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

The special instructions on a stay (a VIP amenity, a 6am wake-up, a
no-feather pillow) - each for one department, Open until someone marks
it Done.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.add_stay_instruction`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Add an instruction to a stay for one department. Written as its own
child row so it never re-saves (and re-validates) the whole booking.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `department` | yes |  |
| `instruction` | yes |  |

### `kamra.api.set_stay_instruction_status`

**POST** · permission: `Reservation: follow_instructions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Mark one instruction Done (stamping who and when), or reopen it.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `row` | yes |  |
| `status` | yes |  |

### `kamra.api.reservation_detail`

**GET/POST** · permission: `Reservation: view_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`, `Kamra Agent`

Everything about one booking in a single call - stay, money, guest,
booker and the actions currently available. Powers the reservation drawer.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.upload_id_document`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Capture the guest's ID at the counter, when they never uploaded one.

Same storage as the guest path, different gate: there the token proves
ownership, here @require_roles does. This exists so that "never block
check-in" has somewhere to go - the desk flags a missing document, then
fixes it in the same breath instead of turning the guest away.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `data` | yes |  |

### `kamra.api.save_id_to_profile`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

The desk confirms that the ID picture on this booking is the guest's
own, so their profile keeps it too. Asked when the guest has another room
for the same nights: upload_id_document then answers `ask_own_id`, and
`replaces_id` when the profile holds another picture.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.id_document_image`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

The ID scan as a data URL, for the desk to eyeball.

Why not just point an &lt;img> at the /private/files/ URL: Frappe would
authorise that through File.has_permission -> the Reservation's own
doctype permissions. On a site whose Custom DocPerm rows omit Front Desk
(as ours do - any custom perm on a doctype REPLACES all its standard
perms), that check says no, and the desk gets a broken image while a
Hotel Admin sees it. Kamra's authorization has always lived on the
endpoint rather than the doctype (see authz.py), so the image is served
the same way as everything else here: one gate, one rule, works for
every role the app actually grants.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.remove_id_document`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Delete the booking's ID scan for good: the wrong card, or a picture
that should not be kept. The booking then has no ID picture, as if none
had been taken, and the same picture goes from the guest's profile. Also
needs Guest: delete_id_picture.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.verify_precheckin`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

The desk has held the document against the human and agrees.

This is the write that finally makes precheckin_status="Verified" real -
the enum has existed since pre-arrival check-in shipped and no code path
ever set it. precheckin_submit already refuses to touch a Verified
booking, so the guest is locked out of rewriting a checked card the
moment this lands; that guard was clearly written for this.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.checkin_context`

**GET/POST** · permission: `Reservation: check_in_out` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Night Auditor`

Everything the check-in flow needs in one round trip: how complete
the guest's registration is, the assigned room - or the allocator's
suggestion plus every room the desk may hand over instead.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.check_in`

**GET/POST** · permission: `Reservation: check_in_out` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Night Auditor`

Check the guest in: the last step of the guided check-in.

Hard gate: a room must be assigned (or passed here). Soft-required
steps (ID, deposit, registration card, …) may still be open  -  the desk
is warned and finishes them later. kamra.checkin.check_in_readiness
lists hard blockers and pending backfill. Records who checked the guest
in and when; a connected door-lock system then makes the keys recorded
in the Keys step.

A stay booked to arrive after today is refused (EarlyArrival) unless
early_arrival=1: the arrival then moves to today, the nights it was
booked for keep their booked rate and the extra nights take today's
price. A stay with a voucher, an Amount or Absolute rate plan, or a
holiday package is re-quoted for all nights. Call amend_stay_preview
with early_arrival=1 first and pass confirm_price=1 when the total
changes. A fixed price stay (an OTA total, a hand-set amount) keeps that
price and adds the extra nights at today's price. One with no nightly
rates of its own, or a day-use stay, cannot arrive early here.

While the night audit is overdue (the last business day still open
after the audit time) check-in is refused unless a
supervisor approves: the caller, or supervisor + supervisor_pin. The
property setting block_check_in_audit_pending turns this off.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `room` | no | `None` |
| `early_arrival` | no | `0` |
| `confirm_price` | no | `0` |
| `supervisor` | no | `None` |
| `supervisor_pin` | no | `None` |

### `kamra.api.walk_in`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Walk-in in one step: book, register the ID, check into the chosen
room and take the money - the counter flow that used to be four screens.

defer_check_in=1 books, assigns the room and takes the money (as an
advance) but leaves the stay Confirmed, so the desk finishes it in the
guided check-in. Without it, check_in runs now (room is enough; other
soft-required steps stay as backfill). The walk-in records the steps it
does itself (room, who pays, the ID when given).

It is the same writers chained (create_booking → check_in →
add_folio_payment), inside one request, so it is all-or-nothing: a
refused PIN or a room that just sold rolls the booking back too.
Arrival is always today (calendar, like every new booking - a lagging
night audit must not turn walk-ins away); a future stay is a normal
booking, not a walk-in.

An OTA guest who books and arrives the same day is a walk-in booked
via that site: booked_via / ota_ref / ota_total / ota_commission_pct
work as in create_booking (the stay's source is then OTA). night_prices
books nights at the desk's own prices, as in create_booking, and so do
the extra guests by arrangement (over_capacity_*), pets and an exempt
stay (levy_exempt): the stay saved is the one the desk was quoted.
extra_beds asks housekeeping for that many beds (kamra.extra_bed).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room_type` | yes |  |
| `room` | yes |  |
| `check_out_date` | yes |  |
| `guest_name` | yes |  |
| `phone` | no | `None` |
| `guest` | no | `None` |
| `adults` | no | `2` |
| `children` | no | `0` |
| `meal_plan` | no | `None` |
| `voucher_code` | no | `None` |
| `company` | no | `None` |
| `id_type` | no | `None` |
| `rate_plan` | no | `None` |
| `id_number` | no | `None` |
| `nationality` | no | `None` |
| `payment_mode` | no | `None` |
| `payment_amount` | no | `0` |
| `payment_reference` | no | `None` |
| `pin` | no | `None` |
| `idempotency_key` | no | `None` |
| `payment_card_network` | no | `None` |
| `payment_card_last4` | no | `None` |
| `check_in_time` | no | `None` |
| `check_out_time` | no | `None` |
| `blacklist_override_reason` | no | `None` |
| `credit_override_reason` | no | `None` |
| `defer_check_in` | no | `0` |
| `booked_via` | no | `None` |
| `ota_ref` | no | `None` |
| `ota_total` | no | `0` |
| `ota_commission_pct` | no | `None` |
| `night_prices` | no | `None` |
| `over_capacity_reason` | no | `None` |
| `over_capacity_guests` | no | `0` |
| `over_capacity_charge` | no | `0` |
| `pets` | no | `0` |
| `levy_exempt` | no | `0` |
| `extra_beds` | no | `0` |

### `kamra.api.upload_occupant_id`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

ID document (kind "id") or face photo (kind "photo") for one
occupant on the stay register. Same security pipeline as every ID
image: decoded, re-encoded through PIL (the sanitisation boundary),
stored private, attached to the reservation so checkout retention
rules find it. Checkout discards the ID, never the photo.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `row` | yes |  |
| `image` | yes |  |
| `kind` | no | `'id'` |

### `kamra.api.occupant_picture`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

One occupant's ID picture or photo as a data URL, for the desk to
check. Served here for the same reason as id_document_image.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `row` | yes |  |
| `kind` | no | `'id'` |

### `kamra.api.remove_occupant_picture`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Delete one occupant's ID picture or photo for good. What was typed
about them stays. An ID picture also needs Guest: delete_id_picture.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `row` | yes |  |
| `kind` | no | `'id'` |

### `kamra.api.upload_guest_document`

**POST** · permission: `Guest: handle_guests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

The desk captures or replaces a guest's document while preparing
the GRC - walk-ins, or a newer copy over last visit's. kind is 'id'
or 'address'; stored privately, one current copy per slot. An ID picture
taken on a stay's card (`reservation`) is kept on that stay too.

| Param | Required | Default |
| --- | --- | --- |
| `guest` | yes |  |
| `kind` | yes |  |
| `image` | yes |  |
| `reservation` | no | `None` |

### `kamra.api.cancellation_preview`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

What cancelling right now would cost - shown before confirming.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.cancel_reservation`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Cancel a booking, applying the property's cancellation policy:
free outside the window, else the configured fee lands on the folio.
Issues a cancellation number the guest can hold on to. Pass
waive_fee=1 to cancel graciously (logged). fee_option picks the
charge explicitly: "policy" (default), "one_night" (the booked first
night, inside or outside the window) or "none" (waived, logged).

A Held or Pending Payment booking (the advance was never paid) is
released at no fee, so the room goes back on sale at once instead of
waiting for the hold to expire.

The cancellation is recorded in the action log.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `reason` | no | `'Guest request'` |
| `note` | no | `None` |
| `waive_fee` | no | `0` |
| `agent` | no | `None` |
| `issue_credit_note` | no | `0` |
| `fee_option` | no | `None` |

### `kamra.api.cancellation_letter`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Everything the printable cancellation confirmation needs.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.checkout_context`

**GET/POST** · permission: `Folio: view_folio` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

Everything the guided check-out needs in one round trip, without
changing anything: each folio with its lines and invoice, as it will
stand once check-out posts the remaining nights (worked out inside a
savepoint that is always rolled back), bills not on the folio yet (open
restaurant orders, laundry), a late check-out, what the guest owes
(`collect`) or is owed (`refunds`: a held security deposit first, through
its own refund path), what moves to the city ledger and its credit
check, whether a cashier PIN and an open till are needed, every refusal
check-out would give (`blockers`, each tied to its step) and the
property's check-out SOP. check_out judges the balances with the same
helper (kamra.checkout.settlement_position), so the two never disagree.
Safe to call again and again: opening the sheet writes nothing.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.reverse_check_in`

**POST** · roles: `Front Desk`

Undo a check-in made by mistake (wrong guest, wrong room), the same
business day and before anything is posted or paid. The stay goes back
to Confirmed (arrival) with its room; the room is released and marked
Dirty so housekeeping inspects it before it is sold again. From there
the desk checks the guest in again or cancels the booking.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `reason` | yes |  |
| `pin` | no | `None` |

### `kamra.api.reinstate_checkout`

**POST** · permission: `Reservation: reinstate_checkout` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`

Undo a checkout made by mistake, the same business day: before the
night audit runs. Each bill closed at checkout has its invoice
cancelled the auditable way (the number goes to the Cancelled Invoice
register; where the country needs it, a credit note is issued), a
company bill comes back off the company's account, and the guest is
in house again in the same room. Refused once the night audit has run,
when someone else is in the room, or when the company has paid.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `reason` | yes |  |
| `pin` | no | `None` |

### `kamra.api.check_out`

**GET/POST** · permission: `Reservation: check_in_out` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Night Auditor`

Check a guest out. What the company pays moves to the city ledger,
after the property's credit control: a warning comes back in
`credit_warnings`; a block refuses (CREDIT_BLOCKED) unless Finance or a
Hotel Admin passes `credit_override_reason` (logged). Agents can't
override.

The last room of a group in house is refused while the group bill has a
balance: collect it on the group bill (a company with credit has it moved
to the city ledger). A Hotel Admin can let the group leave by passing
`group_bill_override_reason` (logged). Agents can't override.

Leaving before the booked date: pass `early_reason` and the stay is
first shortened to today with the property's early-departure charge
(early_departure, below). Without it, a property whose charge is not
"All Nights" refuses, so unused nights are never billed by accident;
under "All Nights" every booked night is billed as before.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `credit_override_reason` | no | `None` |
| `early_reason` | no | `None` |
| `early_fee` | no | `None` |
| `group_bill_override_reason` | no | `None` |
| `room_check_skip_reason` | no | `None` |

### `kamra.api.early_departure`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

A guest in house is leaving before the booked date: shorten the stay
to today through the amend path (availability, channel manager and
price follow), post the property's early-departure charge for the
unused nights (None / One Night / All Nights) and log the reason. Then
settle and check out as usual. `fee` other than the property's policy
needs Finance or a Hotel Admin. checkout_context shows the plan
(`early_departure`) before anything changes.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `reason` | yes |  |
| `fee` | no | `None` |

### `kamra.api.set_housekeeping_status`

**POST** · permission: `Room: update_rooms` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Change a room's housekeeping status - role, property and DocPerm
checked (#99): an attendant can mark Clean / Dirty, only a supervisor
can pass a room or take it out of order, nobody can touch a room of a
property they aren't assigned to, and removing Write on Room in the
role permissions actually removes the ability. `expected` (a change
queued offline, #228): refused if the room's status moved on since.

| Param | Required | Default |
| --- | --- | --- |
| `room` | yes |  |
| `status` | yes |  |
| `expected` | no | `None` |

### `kamra.api.hk_bulk_update`

**POST** · permission: `Room: update_rooms` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Many rooms at once from the Housekeeping Board. action: `status` (set
every room to `status`), `assign` (hand each room's open task to `user`)
or `unassign` (clear who has each room's open task). Every room goes
through the single-room rules (set_housekeeping_status, hk_assign_task)
in its own savepoint, so a refused room does not stop the others: the
result lists the rooms done and, per room, why the rest were not.

| Param | Required | Default |
| --- | --- | --- |
| `rooms` | yes |  |
| `action` | yes |  |
| `status` | no | `None` |
| `user` | no | `None` |

### `kamra.api.room_board`

**GET/POST** · permission: `Room: view_board` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Housekeeping Supervisor`

Every room at a glance for the housekeeping supervisor: status,
occupancy, who is in it, and its open task - the board the desk has,
inside the Housekeeping module (#99).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.api.availability_calendar`

**GET/POST** · permission: `Room: view_tape` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Per room-type, per date: rooms available and the 2-adult rate.
Powers the calendar view and, later, the agent's availability tool.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `start_date` | no | `None` |
| `days` | no | `14` |

### `kamra.api.tape_chart`

**GET/POST** · permission: `Room: view_tape` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Rooms × dates grid with reservation bars - the front desk's home.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `start_date` | no | `None` |
| `days` | no | `14` |

### `kamra.api.send_precheckin_link`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Send the guest their self check-in link (mints a token if needed). Sends
over a connected channel when there is one; otherwise returns the link for
the desk to share. Marks when it went out so the arrivals board can show it;
a link nobody was sent is not marked.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `channel` | no | `'WhatsApp'` |

### `kamra.api.set_stay_times`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Set the planned arrival (ETA) and departure (ETD) times for any stay.
These drive the hotel-position view on the tape chart: back-to-back
rooms conflict when the incoming guest lands before the outgoing one
leaves, and the day's arrival flow is planned around them.

On a day-use stay the times also re-price an hourly or block rate plan
(same write path as booking  -  Reservation.save → apply_pricing).

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `eta` | no | `None` |
| `etd` | no | `None` |

### `kamra.api.set_day_use_times`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Set planned check-in/out times for a day-use booking (drives the hourly
tape view).

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `from_time` | yes |  |
| `to_time` | yes |  |

### `kamra.api.occupancy_on_books`

**GET/POST** · roles: `Revenue Manager`

Occupancy on the books per night, start_date to end_date (both
nights included, at most 90): confirmed and in-house reservations over
all rooms, as pricing's hurdle tiers see it. Rooms on the books, not a
forecast.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `start_date` | yes |  |
| `end_date` | no | `None` |

### `kamra.api.position_briefing`

**GET/POST** · permission: `Property: view_briefing` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

The GM / front-desk position briefing - what Kamra Agent reads out
at the morning meeting: today's occupancy against the overbooking
ceiling, arrivals with ETAs, departures with ETDs and balances,
back-to-back conflicts, the demand tier pricing is applying, and a
7-day outlook.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `date` | no | `None` |

### `kamra.api.hurdle_rates`

**GET/POST** · permission: `Hurdle Rate: manage_hurdles` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Revenue Manager`

The demand tiers: at each occupancy threshold, the premium applied
and the minimum sell rate enforced. A row with a room type applies to
that type only and beats the property-wide row at the same threshold.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.api.save_hurdle_rate`

**POST** · permission: `Hurdle Rate: manage_hurdles` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `occupancy_from` | yes |  |
| `premium_pct` | no | `0` |
| `min_rate` | no | `0` |
| `room_type` | no | `None` |
| `name` | no | `None` |

### `kamra.api.delete_hurdle_rate`

**POST** · permission: `Hurdle Rate: manage_hurdles` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `name` | no | `None` |
| `property` | no | `None` |
| `occupancy_from` | no | `None` |
| `room_type` | no | `None` |

### `kamra.api.tape_chart_hourly`

**GET/POST** · permission: `Room: view_tape` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Single-day, rooms x hours. Day-use bookings sit at their planned times;
an overnight stay covering this day shows as a full-width occupied band.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `date` | no | `None` |

### `kamra.api.venue_calendar`

**GET/POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Venues × dates with their bookings - the banquet/function diary. Shows
each venue's schedule so you can see availability and spot conflicts.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `start_date` | no | `None` |
| `days` | no | `14` |

### `kamra.api.move_reservation`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Room move / upgrade - mid-stay or before arrival. Overlap guard re-runs.
One writer for the tape chart, the reservation drawer and the GRC (#113).

The new room may be a DIFFERENT room type (e.g. Standard -> Suite): the
reservation's room type follows the room it moves into, so upgrades and
downgrades are allowed. If the booking auto-prices, the new type's rate
is quoted and locked - shown first by room_move_preview, and refused
unless confirm_price=1 when it changes the bill. A same-type move keeps
the locked nightly rates; a manually-priced booking keeps its amount.

rate_mode: "destination" (the new type's rate, above), "source" (keep
what the guest pays now; later changes of dates or meals keep the room
price of the nights already booked, and added nights take the new type's
rate) or "custom" (agreed_rate per night; Revenue Manager / admins only).

Also gives a room to a stay without one, or to a Held / Pending Payment
stay. When the room is taken the move is refused and the error answer
carries `free_rooms`: rooms free for the stay's dates, same type first
(free_rooms_instead).

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `new_room` | yes |  |
| `reason` | no | `None` |
| `confirm_price` | no | `0` |
| `rate_mode` | no | `'destination'` |
| `agreed_rate` | no | `None` |

### `kamra.api.stay_rates`

**GET/POST** · permission: `Reservation: view_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`, `Kamra Agent`

The nights of a booking for the desk's price box on the reservation
page: what the guest pays for each night now (`price`, tax and the levy
inside when the property's rates include them), the rate card's price for
that date today (`rate`), whether the night is already on the bill
(`posted`: its price is closed) and whether the desk typed it (`hand_set`).
Guests above the room's base occupancy pay on top of `price` and `rate`:
`extra` now, `extra_typed` once a price is typed for the night.
`editable` is false, with `why_not`, when something else sets the
booking's price; `can_set` says whether the caller may change it (a
Revenue Manager or Hotel Admin, as on a new booking). Not an agent tool.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.stay_prices_preview`

**GET/POST** · permission: `Reservation: plan_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

What new nightly prices ([{date, price}], the nights to change) would do
to a booking's bill, before anything changes: the current and new totals
and the new nightly rates, priced by the same code the save runs, plus
what the guest has paid so far (`paid`) and what they will still owe after
the change (`new_balance`, below zero when they are in credit; for an
in-house guest it is the guest folio's balance at check-out, extras
included, and null when that cannot be worked out). Nights not listed keep
their rate. set_stay_prices wants the new total back as expected_total. A
Revenue Manager or Hotel Admin only. Not an agent tool.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `night_prices` | no | `None` |

### `kamra.api.set_stay_prices`

**GET/POST** · permission: `Reservation: plan_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

Change the price of some nights of a confirmed or in-house booking
([{date, price}], tax included when the property's rates include tax, as
in create_booking). The nights listed take the typed price; every other
night keeps the rate it was booked at. A night already on the bill cannot
be changed here. The change is logged and commented on the booking. Call
stay_prices_preview first, show the new total, and pass it as
expected_total: the save is refused when the new total is not the one that
was shown (someone else changed the booking in between), and a change in
the total without it is refused too. A Revenue Manager or Hotel Admin
only. Not an agent tool.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `night_prices` | no | `None` |
| `expected_total` | no | `None` |

### `kamra.api.correct_stay_money`

**GET/POST** · permission: `Reservation: plan_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

Correct a wrong amount on a booking in any status: fields is
{fieldname: value} out of amount_before_tax, tax_amount, amount_after_tax,
auto_price, cancellation_fee and over_capacity_charge. A booking that is
still priced by the engine (auto_price 1) keeps its locked amounts until
what is sold changes; send auto_price 0 with the amounts to hold them. The
reason is required; the old and new values are commented on the booking
and logged. This replaces editing the record in Desk. A Revenue Manager or
Hotel Admin only. Not an agent tool.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `fields` | no | `None` |
| `reason` | no | `None` |

### `kamra.api.remove_stay_addon`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Take an add-on (an experience chosen at booking) off a booking before it
reaches the bill. An add-on already posted to the folio stays: correct it
on the bill. The reason is required; the removal is commented and logged.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `row` | yes |  |
| `reason` | no | `None` |

### `kamra.api.room_move_preview`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

What a move would do to the bill before the desk confirms it: a
same-type swap keeps the price (and the locked nightly rates); an
upgrade / downgrade on an auto-priced booking is re-quoted at the new
type's rate by the pricing engine, and move_reservation then needs
confirm_price=1.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `new_room` | yes |  |
| `rate_mode` | no | `'destination'` |
| `agreed_rate` | no | `None` |

### `kamra.api.movable_rooms`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Every room the booking could move into - across ALL room types, so the
front desk can upgrade (Standard -> Suite) as well as swap same-type. Each
room is flagged free/occupied for the dates and carries its type name; the
booking's current type is listed first.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `check_in_date` | no | `None` |
| `check_out_date` | no | `None` |

### `kamra.api.tape_chart_waiting`

**GET/POST** · permission: `Room: view_tape` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Stays in the tape chart's dates that still wait for the desk: confirmed
stays with no room, and enquiry holds (Held) and Pending Payment stays,
with or without a room. The desk gives one a room with move_reservation.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `start_date` | no | `None` |
| `days` | no | `14` |

### `kamra.api.amend_stay_preview`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

What new dates would do to the bill, before anything changes: the
current and new totals and the new nightly rates, priced by the engine
from today's rules. amend_stay needs confirm_price=1 when the total
changes. For a stay in house, `charged_nights` says what the property's
rate-change policy does to nights already on the folio: kept at their
charged rate (kept_difference is what the desk may give back as an
allowance) or credited (credit_total, posted by Kamra).

early_arrival=1 previews check_in(early_arrival=1) instead: the arrival
moves to today and the passed dates are not used.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `early_arrival` | no | `0` |

### `kamra.api.amend_stay`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Extend / shorten a stay; the overlap guard validates the new window.

An auto-priced stay is re-quoted for its new dates and its nightly
rates re-locked. A stay priced as a whole (an OTA total, a typed amount)
keeps that price: a night it gains is added at that day's rate and a
night it gives up comes off. Either way that changes what the guest pays,
so call amend_stay_preview first, show the new price, and pass
confirm_price=1; without it a change in the total is refused. Nights
already charged are never re-priced in place: the property's rate-change
policy keeps them or credits them (Reservation.hold_charged_nights).

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `confirm_price` | no | `0` |

### `kamra.api.set_levy_exempt`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Mark an existing stay exempt from the room levy (city tax), or lift it,
after booking. The stay is re-quoted without / with the levy, and the levy
lines already on the bill follow: marking it exempt voids each posted levy
line (a reversal line with the reason, as any void), lifting it posts the
levy on the nights billed without it. A reason is required and goes on
the record. Voiding posted lines needs the right to correct charges, and
is refused when a line sits on an invoiced folio (post an allowance
there). dry_run=1 only lists the posted lines.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `exempt` | yes |  |
| `reason` | no | `''` |
| `dry_run` | no | `0` |

### `kamra.api.set_tax_exempt`

**POST** · permission: `Folio: exempt_tax` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Mark a guest, a company (Corporate Account) or a stay (Reservation)
exempt from tax, or lift it: a diplomat, an SEZ unit or a government body,
an exempt organisation. The reason (or certificate number) is required
both ways; an exemption's reason prints on the invoice.

A guest or company's exemption is what their new stays start with; a stay
already booked is changed on its own. On a stay, every open bill follows
at once: each line bills 0% (or its rate again) and the Guest ledger takes
the difference. An invoiced bill keeps its tax: cancel the invoice first.
Levies stay; only tax goes. Needs Folio: exempt_tax (Hotel Admin and
Finance by default).

| Param | Required | Default |
| --- | --- | --- |
| `doctype` | yes |  |
| `name` | yes |  |
| `exempt` | yes |  |
| `reason` | no | `''` |

### `kamra.api.correct_charged_nights`

**POST** · permission: `Folio: correct_charges` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Correct the rate of nights already charged, for a hotel that fixed a
wrong tariff: each charged night whose rate differs from today's quote
is reversed and posted again at that rate (both lines dated the business
date, the night named in the description, each taxed at its own rate);
nights still to come take the rate directly. Posted lines are never
edited. Only when the property's rate-change policy is Correct
back-dated rates; needs a reason and the PIN of the Finance / Hotel
Admin user approving it (supervisor, default the caller). dry_run=1
lists the nights without changing anything. Not an agent tool.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `reason` | no | `None` |
| `pin` | no | `None` |
| `supervisor` | no | `None` |
| `dry_run` | no | `0` |

### `kamra.api.set_late_arrival`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Flag (or unflag) a confirmed arrival as arriving late, optionally with
the ETA the guest gave. With the property's late-arrival protection on,
the night audit holds a flagged arrival as Due In instead of marking it
a no-show; the next audit decides.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `late_arrival` | no | `1` |
| `eta` | no | `None` |

### `kamra.api.booking_options`

**GET/POST** · permission: `Rate Plan: quote` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Everything the booking form needs to render its dropdowns.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.api.get_quote`

**GET/POST** · permission: `Rate Plan: quote` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Price a stay. With a company and no rate plan, the company's
negotiated plan applies - the same plan create_booking stores.
check_in_time / check_out_time price an hourly or block day-use plan.

night_prices ([{date, price}], a Revenue Manager / Hotel Admin only)
prices those nights at the typed figure - tax included when the
property's rates include tax - and the rest at the rate card. A voucher,
rate plan, long-stay discount or holiday package with typed nights is
refused.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room_type` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `adults` | no | `2` |
| `children` | no | `0` |
| `meal_plan` | no | `None` |
| `rate_plan` | no | `None` |
| `voucher_code` | no | `None` |
| `over_capacity_charge` | no | `0` |
| `pets` | no | `0` |
| `company` | no | `None` |
| `check_in_time` | no | `None` |
| `check_out_time` | no | `None` |
| `night_prices` | no | `None` |
| `levy_exempt` | no | `0` |
| `agreed_rate` | no | `None` |
| `override_package` | no | `0` |

### `kamra.api.create_booking`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

One-call booking: attach to an existing guest profile when given,
else reuse a profile whose phone and full name both match (a
blacklisted phone always resolves to its profile) / create one.
Optional auto room assignment,
voucher applied, price computed by the engine.

waitlist=1 parks the stay with no room and status Waitlist - for dates
that are sold out or restricted; promote it later when a room frees.

status / idempotency_key / hold_expires_on support Instant public booking
(ADR-006 / ADR-007). Desk callers leave them unset → Confirmed.

status="Held" is a desk enquiry hold: it keeps the room until
hold_expires_on, then kamra.reservation_state.expire_holds releases it
like a cancel. hold_hours sets that time (default: the property's
desk_hold_hours setting). Confirm it with confirm_pending_reservation,
release it with cancel_reservation (no fee).

Day use: check_out_date == check_in_date books a same-day stay, priced
by the quote engine (one billable date). check_in_time / check_out_time
(HH:MM) are its slot - they place it on the hourly tape and tell
housekeeping when the room turns; on an overnight stay they are the
ETA / ETD.

A stay billed to a company on credit runs the property's credit control
(kamra.credit) for its amount: a warning comes back as `credit_warning`;
a block refuses (CREDIT_BLOCKED) unless Finance or a Hotel Admin passes
`credit_override_reason`, which is logged. Agents can't override.

night_prices ([{date, price}]) books those nights at the figure the desk
agreed (tax included when the property's rates include tax) and the rest
at the rate card; the booking is then priced by hand (auto_price off),
each typed night is locked in night_rates and logged. Only a Revenue
Manager or Hotel Admin may; a voucher, rate plan, company plan, OTA
total or group block rate with typed nights is refused.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room_type` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `guest_name` | yes |  |
| `phone` | no | `None` |
| `adults` | no | `2` |
| `children` | no | `0` |
| `meal_plan` | no | `None` |
| `rate_plan` | no | `None` |
| `voucher_code` | no | `None` |
| `booking_type` | no | `'Individual'` |
| `company` | no | `None` |
| `group_booking` | no | `None` |
| `source` | no | `'Manual'` |
| `assign_room` | no | `1` |
| `travel_agent` | no | `None` |
| `booked_by_name` | no | `None` |
| `booked_by_phone` | no | `None` |
| `booker_relation` | no | `None` |
| `contact_preference` | no | `None` |
| `guest` | no | `None` |
| `waitlist` | no | `0` |
| `addons` | no | `None` |
| `guest_category` | no | `None` |
| `stay_details` | no | `None` |
| `instructions` | no | `None` |
| `room` | no | `None` |
| `status` | no | `None` |
| `idempotency_key` | no | `None` |
| `hold_expires_on` | no | `None` |
| `hold_hours` | no | `None` |
| `over_capacity_reason` | no | `None` |
| `over_capacity_guests` | no | `0` |
| `over_capacity_charge` | no | `0` |
| `check_in_time` | no | `None` |
| `check_out_time` | no | `None` |
| `blacklist_override_reason` | no | `None` |
| `pets` | no | `0` |
| `levy_exempt` | no | `0` |
| `credit_override_reason` | no | `None` |
| `booked_via` | no | `None` |
| `ota_ref` | no | `None` |
| `ota_total` | no | `0` |
| `ota_commission_pct` | no | `None` |
| `marketing_consent` | no | `0` |
| `market_segment` | no | `None` |
| `night_prices` | no | `None` |
| `agreed_rate` | no | `None` |
| `override_package` | no | `0` |
| `package_override_reason` | no | `None` |

### `kamra.api.waitlist`

**GET/POST** · permission: `Reservation: plan_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

All waitlisted stays for the property, by arrival date.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.api.promote_waitlist`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Promote a waitlisted stay to Confirmed when a room is free for its
dates. Assigns the first free room; the overlap guard validates it.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.api.change_waitlist_room_type`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Move a waitlisted stay to another room type (an upgrade, or a type that
has rooms) before it is promoted. keep_rate=1 holds the rates it was
booked at, such as an OTA's contracted price; keep_rate=0 prices it
again for the new type. Only a Waitlist stay: a confirmed one moves
through Move room, which checks the price with the desk first. (#974)

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `room_type` | yes |  |
| `keep_rate` | no | `1` |

### `kamra.api.waitlist_ready`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Waitlisted stays that CAN now be accommodated - a room is free for
their dates. This is the signal the voice/WhatsApp agent watches so it
can proactively reach the guest the moment a room opens.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.api.create_group_booking`

**GET/POST** · permission: `Group Booking: book_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Create a Group Booking plus one reservation per requested room.
`stay_details` (as in create_booking, e.g. needs_connecting) goes on
every room.
`rooms` = [{"room_type": &lt;name>, "count": 2, "room": &lt;optional>,
"guest_name": &lt;optional>, "night_prices": &lt;optional>, "extra_beds":
&lt;optional, beds each room needs>}, ...] (JSON string ok). A row's `night_prices` ([{date, price}], as in create_booking) price
that row's rooms night by night; every row keeps its own.

`master_index` picks the main room (the index of the room as expanded
by count, default the first): its guest pays what `master_pays` covers
(a key of folio.COMPANY_BILLING_DEFAULTS, default "Room only") for every
room on one group bill. If that room could not be booked, the next one
made is the main room. Pass neither to keep a plain group.

Booked via an OTA (see create_booking): every room carries the site and
the one OTA reference, and the sold total (`ota_total`, tax included) is
split across the rooms in proportion to their rate-card prices, each
room locked to its share.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `group_name` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `rooms` | yes |  |
| `guest_name` | yes |  |
| `phone` | no | `None` |
| `company` | no | `None` |
| `meal_plan` | no | `None` |
| `rate_plan` | no | `None` |
| `booked_via` | no | `None` |
| `ota_ref` | no | `None` |
| `ota_total` | no | `0` |
| `ota_commission_pct` | no | `None` |
| `group_type` | no | `None` |
| `master_index` | no | `None` |
| `master_pays` | no | `None` |
| `stay_details` | no | `None` |

### `kamra.api.rooming_list_template`

**GET/POST** · permission: `Group Booking: rooming_template` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`

An Excel rooming list for the group booking screen to paste or
upload: Name, Phone, Room type (a dropdown of this property's room
types) and Other guests, with a sheet explaining how to fill it.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.api.create_group_with_rooming_list`

**POST** · permission: `Group Booking: book_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

The desk's group flow: group -> room blocks -> rooming list ->
reservations. A Confirmed group holds `blocks` ([{room_type,
rooms_blocked, block_rate, nightly_counts}]) off sale - nightly_counts
({"YYYY-MM-DD": rooms}) when the number differs night to night, and
block_rate the negotiated rate its rooms are billed. Each `guests` row
({room_type, guest_name, phone, others, check_in_date, check_out_date})
is booked now against that hold, on the group's dates or its own nights
inside them. Blocked rooms with no guest stay held until the cutoff.

`master_index` is the guests row whose room pays `master_pays` for the
group (omit both, or pass `company`, for a company-paid group).
`quotation_only` saves an Open group (a proposal): nothing is held or
booked until the block is confirmed. Everything is checked before the
group is made, so a refusal leaves nothing behind.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `group_name` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `blocks` | yes |  |
| `guests` | no | `None` |
| `phone` | no | `None` |
| `company` | no | `None` |
| `group_type` | no | `None` |
| `cutoff_date` | no | `None` |
| `master_index` | no | `None` |
| `master_pays` | no | `None` |
| `attrition_pct` | no | `0` |
| `deposit_due` | no | `0` |
| `quotation_only` | no | `0` |

### `kamra.api.inventory_availability`

**GET/POST** · permission: `Room: view_availability` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

Sellable Unit availability (ADR-003). Prefer this over ad-hoc room SQL.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `room_type` | no | `None` |
| `siu` | no | `None` |
| `include_reasons` | no | `0` |

### `kamra.api.available_rooms`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Rooms of a type with no overlapping live reservation - the same
logic the double-booking guard enforces, exposed as a query. Confirmed
group blocks hold their unsold rooms out of general sale; pass the
group to book against its own block.

A stay may start on another's departure date, so a room whose guest
departs today is "free" for a booking. Pass ready_now=1 when the guest
is being put in the room now (check-in, walk-in, allocation for today):
a room whose occupant is still Checked In is then left out until they
check out - the same rule Reservation.validate_room_vacant enforces.

accessible=1 keeps only rooms marked Accessible (#536).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room_type` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `group_booking` | no | `None` |
| `ready_now` | no | `0` |
| `accessible` | no | `0` |

### `kamra.api.rooms_to_sell`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

For each room type on sale, how many stays can still be sold for these
dates by the rules saving a booking applies. Stays with no room number
count, so a figure can be lower than the rooms available_rooms lists.
`without_room` is true when no room can be given for the whole stay but a
booking without a room number would still be accepted. Pass ready_now=1
for a guest taking the room now.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `ready_now` | no | `0` |

### `kamra.api.room_blocks`

**GET/POST** · permission: `Room Block: manage_blocks` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Rooms held out of sale (house use, VIP, maintenance).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `active_only` | no | `1` |

### `kamra.api.create_room_block`

**POST** · permission: `Room Block: manage_blocks` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Hold a room out of sale for a date range. Refused if the room is
already booked in that window (move the guest first).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room` | yes |  |
| `from_date` | yes |  |
| `to_date` | yes |  |
| `reason` | no | `'House Use'` |
| `note` | no | `None` |

### `kamra.api.release_room_block`

**POST** · permission: `Room Block: manage_blocks` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Free a held room before its end date (the room returns to sale).

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |

### `kamra.api.cashier_pin_status`

**GET/POST** · permission: `Cashier Session: use_pin` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Night Auditor`, `Housekeeping`, `Housekeeping Supervisor`, `Revenue Manager`, `F&B Manager`

Does this property demand a PIN on money actions, and does the
signed-in user have one set yet? Includes unlock / lockout state.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.api.set_cashier_pin`

**POST** · permission: `Cashier Session: use_pin` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Night Auditor`, `Housekeeping`, `Housekeeping Supervisor`, `Revenue Manager`, `F&B Manager`

Set or change your own cashier PIN (4-8 digits). Changing an existing
PIN needs the current one  -  unless must_reset was set by an admin.

| Param | Required | Default |
| --- | --- | --- |
| `pin` | yes |  |
| `current_pin` | no | `None` |

### `kamra.api.reset_cashier_pin`

**POST** · permission: `Cashier Session: configure` · default roles: `System Manager`, `Hotel Admin`

Admin reset: wipe the user's PIN and force re-enrollment.

| Param | Required | Default |
| --- | --- | --- |
| `user` | yes |  |

### `kamra.api.verify_cashier_pin`

**POST** · permission: `Cashier Session: use_pin` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Night Auditor`, `Housekeeping`, `Housekeeping Supervisor`, `Revenue Manager`, `F&B Manager`

PinPad unlock: validate PIN and open a 15-minute sliding window.
always=1 checks it even where the property doesn't require the PIN.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `pin` | yes |  |
| `always` | no | `0` |

### `kamra.api.group_price_preview`

**GET/POST** · permission: `Group Booking: manage_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

The price of a block before it is booked (New group booking).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `blocks` | yes |  |

### `kamra.api.group_quotation`

**GET/POST** · permission: `Group Booking: manage_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

The group's quotation / proforma: the hotel, the group, its rooms per
type and night with the rate and tax, the total, the deposit asked and
the terms (cutoff, allowed shortfall, who pays). Nothing is posted.

| Param | Required | Default |
| --- | --- | --- |
| `group_booking` | yes |  |

### `kamra.api.group_detail`

**GET/POST** · permission: `Group Booking: manage_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Everything Group Rooms Control needs: the block, per-type pickup,
the rooming list, the tied event and the master folio.

| Param | Required | Default |
| --- | --- | --- |
| `group_booking` | yes |  |

### `kamra.api.bulk_stays`

**POST** · roles: `Front Desk`, `Night Auditor`, `Kamra Agent`

Check in, check out or cancel several stays at once (a group, a busy
morning). Each stay goes through the same call as one at a time -
check_in, check_out, cancel_reservation - with its own roles, property
scope and checks, in its own savepoint: one that fails is rolled back
and reported with why, and the rest go on. Returns
{"results": [{"reservation", "done": 1, ...} | {"reservation", "error"}]}.

| Param | Required | Default |
| --- | --- | --- |
| `action` | yes |  |
| `reservations` | yes |  |
| `reason` | no | `'Guest request'` |

### `kamra.api.set_rooming_names`

**POST** · permission: `Group Booking: book_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Name the rooms of a group from the rooming list.
`names` = [{"reservation": ..., "guest_name": ..., "phone": ...}, ...].
Each named room gets its own guest profile (an existing one when the
phone matches) and its open guest folio follows. Rows left blank or
unchanged are skipped.

| Param | Required | Default |
| --- | --- | --- |
| `group_booking` | yes |  |
| `names` | yes |  |

### `kamra.api.group_assign_rooms`

**POST** · permission: `Group Booking: book_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Give every confirmed room of the group that has no room number a
free room of its type (the picked ones, or all).

| Param | Required | Default |
| --- | --- | --- |
| `group_booking` | yes |  |
| `reservations` | no | `None` |

### `kamra.api.group_cancel`

**POST** · permission: `Group Booking: book_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Cancel the group's confirmed rooms (the picked ones, or all), each
under the cancellation policy. When no active room is left the group
itself is marked Cancelled - unless nothing was cancelled here, or a
room has already stayed.

| Param | Required | Default |
| --- | --- | --- |
| `group_booking` | yes |  |
| `reservations` | no | `None` |
| `reason` | no | `'Guest request'` |
| `waive_fee` | no | `0` |

### `kamra.api.group_amend_dates`

**POST** · permission: `Group Booking: book_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Move the group's rooms (the picked ones, or all) to new dates. Each
stay is re-quoted as amend_stay does, so pass confirm_price=1 once the
desk has accepted that prices may change. A guest on their own nights
keeps them relative to the group's arrival, inside the new dates.

When every room moved, the group moves too: its rooms per night shift
with it, and the rooms it still holds must be free on the new dates, or
the whole change is refused.

| Param | Required | Default |
| --- | --- | --- |
| `group_booking` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `reservations` | no | `None` |
| `confirm_price` | no | `0` |

### `kamra.api.group_check_in`

**POST** · permission: `Group Booking: book_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Check in a group's arrivals in one go. Rooms still unassigned get
the same suggestion the tape chart makes; then each stay goes through
check_in, the same call as a single check-in. One stay that cannot go
in (no free room) does not stop the rest. IDs, deposits and the
registration card stay open per room to finish later, as with any
check-in. `reservations` limits it to some of the group.

| Param | Required | Default |
| --- | --- | --- |
| `group_booking` | yes |  |
| `reservations` | no | `None` |

### `kamra.api.save_group_blocks`

**POST** · permission: `Group Booking: manage_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Set the room block (list of {room_type, rooms_blocked, block_rate,
nightly_counts}) and optionally the cutoff/status, allowed shortfall %
and deposit due. Confirmed blocks hold inventory. A row sent without
nightly_counts keeps its rooms per night while its Rooms Blocked is
unchanged; a new Rooms Blocked makes every night that number.

| Param | Required | Default |
| --- | --- | --- |
| `group_booking` | yes |  |
| `blocks` | yes |  |
| `cutoff_date` | no | `None` |
| `status` | no | `None` |
| `attrition_pct` | no | `None` |
| `deposit_due` | no | `None` |

### `kamra.api.pickup_group_room`

**POST** · permission: `Group Booking: book_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Name a guest into the block: creates a reservation on the group's
dates against its held inventory. Every call books a room (a block is
several identical rooms for one party); pass idempotency_key to make a
retry safe.

| Param | Required | Default |
| --- | --- | --- |
| `group_booking` | yes |  |
| `room_type` | yes |  |
| `guest_name` | yes |  |
| `phone` | no | `None` |
| `adults` | no | `2` |
| `children` | no | `0` |
| `idempotency_key` | no | `None` |

### `kamra.api.create_group_block`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

One call drafts the whole piece of MICE business: the group, its room
block, and (optionally) the banquet event - the agent wedge: an inquiry
agent turns "30 rooms + a 200-pax wedding on Dec 12" into a proposal.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `group_name` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `blocks` | yes |  |
| `company` | no | `None` |
| `cutoff_date` | no | `None` |
| `venue` | no | `None` |
| `event_type` | no | `None` |
| `event_date` | no | `None` |
| `attendees` | no | `0` |
| `customer_phone` | no | `None` |
| `notes` | no | `None` |

### `kamra.api.my_connector_credentials`

**POST** · permission: `Property: use_settings` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

Personal MCP credentials for connecting Claude (or any MCP client)
AS YOURSELF. The key acts with exactly your roles - Frappe enforces the
same gates as the UI, so a front-desk connection can do front-desk
things and nothing more. Regenerating invalidates the old key.

The key works on /mcp only (kamra.mcp_http.connector_key_only_on_mcp):
it never asks for a two-step code, so on the REST API it would be a way
round two-step sign-in. It expires after 90 days, and a password change
or reset clears it (kamra.mcp_oauth.revoke_on_password_change).

Platform-wide / service keys stay on the Developers page (IT admin).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.api.linked_records`

**GET/POST** · permission: `Reservation: view_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`, `Kamra Agent`

The connective tissue: for any record, everything it's attached to -
guest, reservation(s), folio(s), company, group, event - so every screen
can offer one-tap paths to billing and editing. One endpoint, all types.

| Param | Required | Default |
| --- | --- | --- |
| `doctype` | yes |  |
| `name` | yes |  |

### `kamra.api.property_locale`

**GET/POST** · permission: `Property: view_locale` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`, `Night Auditor`, `F&B Manager`, `Kamra Service Account`

Currency, number locale and tax vocabulary for this property, from its
localization pack. Drives the frontend's money formatting and tax dropdowns
so no screen hardcodes ₹ or GST %. `integrations` says which country
integrations (gateways, tax return, ID checks) this property has.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.api.verify_tax_id`

**POST** · permission: `Property: verify_tax_id` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`

Check a buyer's tax ID before the invoice goes out, where the
property's country pack offers it.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `tax_id` | yes |  |
| `business_name` | no | `''` |

### `kamra.api.verify_guest_id`

**POST** · permission: `Guest: verify_id` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`

Read the guest's ID document on file into the profile, where the
property's country pack offers it. consent: the desk confirms the guest
was told.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `guest` | yes |  |
| `id_type` | yes |  |
| `consent` | no | `0` |

### `kamra.api.zatca_settings`

**GET/POST** · permission: `Night Audit Run: e_invoicing` · default roles: `System Manager`, `Hotel Admin`, `Finance`

The property's ZATCA (Saudi e-invoicing) settings, created from the
property on first use, plus what is still missing for a valid invoice
and where the invoice chain stands.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.api.zatca_invoice_xml`

**GET/POST** · permission: `Night Audit Run: e_invoicing` · default roles: `System Manager`, `Hotel Admin`, `Finance`

The UBL XML behind an issued invoice or credit note - for the
accountant, an auditor or a ZATCA query.

| Param | Required | Default |
| --- | --- | --- |
| `invoice_number` | yes |  |
| `property` | yes |  |
| `document_type` | no | `'Invoice'` |

### `kamra.api.localization_countries`

**GET/POST**

Countries with a dedicated tax & invoicing pack, with the currency,
time zone and tax vocabulary picking one sets up. Read-only reference
data for the setup wizard and Settings.

### `kamra.api.pending_deposit_refunds`

**GET/POST** · permission: `Security Deposit: view_refunds` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Returns a list of checked-out reservations with pending security deposit refunds
for NEFT processing (e.g. Tuesday/Saturday payout batches).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |


## Card surcharge (overseas cards)

> The quote shown on the payment form. The payment itself (add_folio_payment with overseas_card) works the surcharge out again.

### `kamra.card_surcharge.payment_quote`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

For the payment form: the surcharge on paying `amount` on a folio with
an overseas card, and the total to charge. `enabled` is false when the
property has no card surcharge (the form then hides the tick box). The
payment itself works the surcharge out again; nothing here is trusted.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `amount` | yes |  |


## Request to Book (accept / decline)

### `kamra.booking_requests.booking_requests`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Pending Request-to-Book stays (status Requested), oldest first, each
with whether it can be accepted right now. Requests hold no inventory
until accepted - rooms_free is live availability, not a reservation.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.booking_requests.accept_booking_request`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Accept a Request-to-Book stay: confirm it and take the inventory,
assigning a free room of its type (or `room`). Every booking rule runs
again - double-booking guard, villa &lt;-> room lockout, category capacity,
group-block holds - so a request whose dates sold in the meantime is
refused with the reason; decline it instead.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `room` | no | `None` |

### `kamra.booking_requests.decline_booking_request`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Decline a Request-to-Book stay with a reason (required). The stay is
cancelled with no cancellation fee - a request was never confirmed - and
any room it pointed at is freed. The guest is told by WhatsApp / email
when the property has them set up; otherwise the decline is just logged.
An OTA request must also be declined on the OTA's side.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `reason` | yes |  |


## Restaurant POS & kitchen

### `kamra.pos.outlets`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Open outlets, each with `auto_kot` already resolved against the F&B
setting, so the till never has to know where the answer came from.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.pos.pos_menu`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

The digital menu for an outlet: available items grouped by category.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |

### `kamra.pos.in_house_rooms`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Rooms with a checked-in guest, for the till's room picker: only these
can take a room charge. "101 · Guest Name". `room_charges_allowed` is the
check-in's decision; a blocked room is shown but cannot be charged.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.pos.charge_to_room`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Point a running bill (a dine-in table, say) at an in-house guest's
room, so Deliver posts it to their folio through the same controller
path as room service - billing rules and the alcohol rule included.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `room` | yes |  |

### `kamra.pos.move_room_bill`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

A bill charged to the wrong room: move it to the right one, the same
business day it was posted. The charge leaves the first guest's folio
(ledger reversed) and lands on the right guest's, by the same billing
rules as room service, so liquor never reaches a company bill. Later
than that day it is a correction for Finance (allowance, then repost).

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `room` | yes |  |
| `reason` | yes |  |
| `pin` | no | `None` |

### `kamra.pos.create_order`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Captain takes an order. A room (room service, or a dine-in guest
charging to their room) must have a checked-in stay: it is resolved now
so the bill posts to that folio on delivery. A room with nobody in house
is refused - take it as a walk-in bill instead. Takeaway and delivery
carry the customer's details instead of a table/room. `guest` ties the
bill to a guest profile (a walk-in found or added with find_customer or
attach_customer); a room bill takes the in-house guest by itself.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |
| `items` | yes |  |
| `property` | no | `None` |
| `room` | no | `None` |
| `reservation` | no | `None` |
| `table_no` | no | `None` |
| `source` | no | `'Manual'` |
| `notes` | no | `None` |
| `order_type` | no | `None` |
| `guests` | no | `None` |
| `customer_name` | no | `None` |
| `customer_phone` | no | `None` |
| `delivery_address` | no | `None` |
| `allergy_note` | no | `None` |
| `guest` | no | `None` |
| `waiter` | no | `None` |

### `kamra.pos.open_orders`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Every running tab at an outlet - the tables/rooms being served right
now, so a captain can juggle several at once. A bill nobody has sent to
the kitchen carries its age in minutes and turns `stale` after the F&B
setting's limit, so a forgotten order is sent or cancelled.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |

### `kamra.pos.table_map`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

The table view a captain starts from: every table at the outlet with
its live state - vacant, running (open bill), fired (KOT in the kitchen)
or ready (everything prepared, awaiting service/settle). A table holds
any number of bills (separate parties, split bills); the tile carries
them all and shows the most urgent state.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |

### `kamra.pos.reserve_table`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Reserve a table - it shows as Reserved on the map from an hour
before the time until it's seated, cancelled or marked a no-show.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |
| `table_no` | yes |  |
| `guest_name` | yes |  |
| `reserved_at` | yes |  |
| `phone` | no | `None` |
| `party_size` | no | `None` |
| `notes` | no | `None` |

### `kamra.pos.set_reservation`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Seat / cancel / no-show a table reservation.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `status` | yes |  |

### `kamra.pos.mark_table_clean`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Housekeeping done - the table goes back to vacant on the map.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |
| `table_no` | yes |  |

### `kamra.pos.recent_orders`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

The outlet's latest bills, newest first - open or settled - so a
captain can jump back to a running bill or reprint a settled one.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |
| `limit` | no | `8` |

### `kamra.pos.split_order`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Split a bill: move the chosen lines to a new bill on the same table
(or a named one) - separate bills for two parties sharing a table, or
one party paying separately. Fired lines keep their kitchen status, and
the two bills conserve the original total.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `item_rows` | yes |  |
| `table_no` | no | `None` |

### `kamra.pos.order_detail`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

One order's full contents - to load a running tab back into the till,
or to look at a closed one from the orders list. `kitchen_lines` counts
the live lines the kitchen already has: while it is zero the captain can
cancel the bill alone; after that a supervisor approves.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |

### `kamra.pos.add_items`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Add rounds to a running tab - new lines are priced from the menu and
start as New (a later fire_kot sends them to the kitchen).

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `items` | yes |  |

### `kamra.pos.confirm_order`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Captain confirmation for a Placed order that has no captain yet
(legacy guest QR). Sets the captain and moves Placed -> Confirmed.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |

### `kamra.pos.apply_discount`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

The guest-discount popup - a captain grants a discount with a reason.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `amount` | yes |  |
| `reason` | no | `''` |

### `kamra.pos.fire_kot`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Send the order to the kitchen: new lines become Fired and show on the
kitchen display. Stamps the KOT number (a daily sequence per outlet) and
returns just-fired lines so the till can print the thermal KOT ticket.

Pass a course to send only that course and hold the rest - the table
orders once, the kitchen cooks the mains when the starters are cleared.
Each line is stamped with the moment it was fired: that, not when the
captain opened the tab, is when the cook's clock starts.

With auto KOT on (the F&B setting, or the outlet's override) this also
accepts the ticket, so the kitchen does not press Start, and the
response tells the till to print.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `course` | no | `None` |

### `kamra.pos.send_order`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

A captain's new bill straight to the kitchen, in one call: what
create_order, apply_discount, confirm_order and fire_kot do one after
another, in one request and one transaction. The till waits for one
round trip instead of four, and the kitchen gets a single update.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |
| `items` | yes |  |
| `property` | no | `None` |
| `room` | no | `None` |
| `reservation` | no | `None` |
| `table_no` | no | `None` |
| `notes` | no | `None` |
| `order_type` | no | `None` |
| `guests` | no | `None` |
| `customer_name` | no | `None` |
| `customer_phone` | no | `None` |
| `delivery_address` | no | `None` |
| `allergy_note` | no | `None` |
| `discount` | no | `0` |
| `discount_reason` | no | `''` |
| `guest` | no | `None` |
| `waiter` | no | `None` |
| `allow_zero` | no | `0` |

### `kamra.pos.send_round`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Another round on a running bill, straight to the kitchen: add_items
and fire_kot in one call and one save.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `items` | yes |  |
| `allow_zero` | no | `0` |

### `kamra.pos.kitchen_queue`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

The kitchen display: fired orders the kitchen still has work on, and
those it finished in the last few minutes. Scope to one outlet (each
restaurant's own kitchen) and/or one station.

Each line carries a `state` the screen renders directly:
  cooking   - fired, still to make
  held      - a later course, or a round added to a running tab; the
              kitchen can see it coming but must not start it
  cancelled - voided after the KOT fired; the chef may be cooking it right
              now, so it stays on the ticket (loudly) until acknowledged
  done      - already prepared; kept for context and to allow a recall

A ticket is on the board while it has cooking, held or cancelled lines,
and for 15 minutes after the last line is marked ready, so a wrong tap
can be undone. Paying a bill, charging it to a room or making it
complimentary does not take it off: its sent lines stay until ready.
Unfinished lines of a closed bill drop off 12 hours after they were sent,
lines never sent do not show on it, and a bill refunded in full leaves.

`fired_at` per line is what the display ages against - a table that sat an
hour over drinks must not hand the kitchen a ticket that is already red.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `outlet` | no | `None` |
| `station` | no | `None` |

### `kamra.pos.mark_prepared`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Kitchen marks one line (or every cooking line) prepared. Voided lines
are never swept up by "all ready" - that food is cancelled, not cooked.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `item_row` | no | `None` |

### `kamra.pos.accept_ticket`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

The kitchen takes the ticket on. Until a ticket is accepted the floor
has no evidence anyone has seen it - a KOT can print to an empty pass.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |

### `kamra.pos.recall_prepared`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Undo a mark-prepared: the line goes back to Fired and reappears on the
display. A mis-tap on a greasy touchscreen must not be one-way. On a
closed bill this works while the bill is still on the display.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `item_row` | no | `None` |

### `kamra.pos.mark_picked_up`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

A waiter takes food from the pass: one prepared line, or every
prepared line still waiting there. Stamps picked_up_at; kot_status stays
Prepared so nothing that reads it changes.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `item_row` | no | `None` |

### `kamra.pos.set_waiter`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Name who serves this bill (a steward may have no login). Blank
clears it, and the bill shows the captain instead.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `waiter` | no | `''` |

### `kamra.pos.waiters`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Till suggestions: the outlet's active staff list first, then other
names typed as waiter here in the last 60 days, most used first.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |

### `kamra.pos.outlet_waiters`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

The outlet's waiter list (active and not), and whether this user
may change it.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |

### `kamra.pos.save_outlet_waiter`

**POST** · permission: `POS Outlet: manage_waiters` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

Add a name to the outlet's waiter list, or set it active / inactive.
A name already on the list (any case) is updated, never doubled.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |
| `waiter_name` | yes |  |
| `active` | no | `1` |

### `kamra.pos.acknowledge_void`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

The chef has seen that a fired line was cancelled and can stop cooking
it; drop it from the display. The void itself stays on the order.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `item_row` | yes |  |

### `kamra.pos.deliver_order`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Order served - moves to Delivered, which posts it to the room folio
(controller) when there's a linked stay.

A guest QR order flagged room_unverified posts to the room only with
room_confirmed=1 from a staff member (not an agent): they called the room.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `room_confirmed` | no | `0` |

### `kamra.pos.pay_order`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Settle a bill at the outlet (walk-ins, takeaway - or a guest who'd
rather pay now than post to the room). Records the payment mode and
closes the order without touching any folio. For a Card payment,
card_network / card_last4 record the network from the slip. Posts into the open
cashier session so FO + POS cash reconcile together.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `mode` | yes |  |
| `pin` | no | `None` |
| `card_network` | no | `None` |
| `card_last4` | no | `None` |

### `kamra.pos.change_payment_mode`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Correct the tender on a bill that was settled with the wrong mode (Card
pressed for Cash). The till keeps its history: a reversing entry for the
old mode and a new entry for the right one, same till session, with a
comment on the bill. Only while that till is still open - once it is
counted and closed, the day's cash is final and a manager must correct it
from the till screens. Changing to Card can carry the card network (and
last 4) from the slip; the old mode's card details always go with it.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `mode` | yes |  |
| `reason` | no | `''` |
| `pin` | no | `None` |
| `card_network` | no | `None` |
| `card_last4` | no | `None` |

### `kamra.pos.mark_nc`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Mark a bill NC (no charge / complimentary). Needs who authorized it
(captain, chef, GM, management…) and takes a free-text reference (the
occasion, the complaint ticket, the promise made). The items still fire
to the kitchen and print on the KOT - the bill just closes at zero and
never touches a folio. `undo=1` lifts it.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `authorized_by` | yes |  |
| `note` | no | `''` |
| `undo` | no | `0` |

### `kamra.pos.company_accounts`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Companies a bill can go to at this property: an open city ledger
account, on credit, not restricted.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.pos.bill_to_company`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Settle a bill to a company's city ledger account. A supervisor
approves (their own session, or `supervisor` + `supervisor_pin`). The
property's credit control runs on the bill's total with tax: over the
limit or overdue it warns, or blocks (CREDIT_BLOCKED) unless Finance or
a Hotel Admin gives `credit_override_reason`. Returns the invoice.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `account` | yes |  |
| `pin` | no | `None` |
| `supervisor` | no | `None` |
| `supervisor_pin` | no | `None` |
| `credit_override_reason` | no | `None` |

### `kamra.pos.cancel_order`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Cancel an open bill with a reason. Nothing sent to the kitchen yet: the
captain (or an agent) cancels alone. Items already sent: every live line
is voided rather than deleted, the kitchen gets a VOID slip and sees the
ticket as cancelled, and a supervisor approves (`supervisor` +
`supervisor_pin`, or a supervisor's own session). Paid, posted or
already cancelled bills are refused. Who, why and who approved are kept
on the bill and in the activity log; the table is freed. With a
connected app deciding voids (kamra.approval_hook) a bill the kitchen
has waits for it ({"pending": true}); `approve` is the app's answer.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `reason` | no | `''` |
| `reason_code` | no | `None` |
| `supervisor` | no | `None` |
| `supervisor_pin` | no | `None` |
| `approve` | no | `1` |

### `kamra.pos.void_item`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Void one line with a reason. The line stays on the order (struck
through, amount zero) so the KOT-vs-bill audit holds up. A line the
kitchen already has needs a supervisor's approval (see cancel_order) and
prints a VOID slip; a line never sent is simpler to remove_item.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `item_row` | yes |  |
| `reason` | no | `''` |
| `reason_code` | no | `None` |
| `supervisor` | no | `None` |
| `supervisor_pin` | no | `None` |
| `approve` | no | `1` |

### `kamra.pos.remove_item`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Take a line off a bill before it goes to the kitchen: a mis-tap or a
change of mind. No reason and no approval, because nothing was cooked.
A line the kitchen has is refused (void it instead), and so is the last
line (cancel the bill instead).

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `item_row` | yes |  |

### `kamra.pos.void_approvers`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Who can approve a void at this outlet's till: enabled Hotel Admin,
Finance and F&B Manager users with access to the property and a cashier PIN set. Names
only.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |

### `kamra.pos.orders_list`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

The outlet's bills for a day, or a range of up to a year, newest
first: open (not sent to the kitchen), sent, paid, posted to a room, NC,
closed or cancelled, with the table, who it was for, the amount and the
time. `q` searches the bill and KOT number, table, room, customer name
and phone, and the in-house guest's name. `state` keeps one state,
`order_type` one kind of order and `mode` one way of paying (Cash, Card,
the country's instant modes, Room). Pages come back `limit` at a time from `offset`; `total`,
`has_more`, `counts` and `totals` always cover every bill the filters
match, not only the page, so nothing is hidden by paging.
Looking at today also brings in bills still open from earlier days
(`carried`), so a forgotten order cannot hide. Only this outlet's bills.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |
| `date` | no | `None` |
| `to_date` | no | `None` |
| `q` | no | `None` |
| `state` | no | `None` |
| `limit` | no | `200` |
| `offset` | no | `0` |
| `order_type` | no | `None` |
| `mode` | no | `None` |

### `kamra.pos.orders_export`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

The outlet's bill history as CSV for a day or up to a year: every
bill with its state, payment mode, amount, discount, who it was for and
who cancelled it. Same search and state filters as the orders list;
`mode` keeps one payment mode (Cash, Card, ...) or Room. A phone number is masked
except to a supervisor, as on the till. Returns {filename, csv, rows}.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |
| `date` | no | `None` |
| `to_date` | no | `None` |
| `q` | no | `None` |
| `state` | no | `None` |
| `mode` | no | `None` |
| `order_type` | no | `None` |

### `kamra.pos.find_customer`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Find a guest profile for a bill by phone (4+ digits) or name (3+
letters): the same guest records the front desk uses. Each match says
how often they ate at this outlet and whether they are in house now.
Phones show their last digits only.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |
| `q` | yes |  |

### `kamra.pos.attach_customer`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Say who a walk-in bill is for: an existing guest profile (`guest`),
or a name and phone. A phone that matches a profile reuses it; otherwise
a lightweight guest profile is added (name and phone only), the same
record the front desk uses. Without `order` it only finds or adds the
profile, for a bill the till is about to create. `clear=1` takes the
customer off the bill. A room bill is always for its in-house guest.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |
| `order` | no | `None` |
| `guest` | no | `None` |
| `customer_name` | no | `None` |
| `phone` | no | `None` |
| `clear` | no | `0` |

### `kamra.pos.guest_panel`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Who a bill is for, without leaving the till. For a room bill: the
in-house guest, room, stay dates and whether the stay can take room
charges (the check-in's decision, which posting also enforces). For a
walk-in: the attached guest profile. Either way: VIP, the guest's notes
(preferences, allergies), the bill's allergy note, and their past bills
at this outlet. Pass `order`, or `guest` / `room` for a bill not created
yet.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |
| `order` | no | `None` |
| `guest` | no | `None` |
| `room` | no | `None` |

### `kamra.pos.bill_data`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Everything the thermal bill print needs: outlet and property names,
live lines, the discount, and the CGST/SGST split at the outlet's rate.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |

### `kamra.pos.outlet_dashboard`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

One shift at a glance: what the outlet sold, what's still open, the
exceptions that need a manager's eye (NC, voids, cancellations), and how
fast the kitchen is turning tickets. Defaults to today.

| Param | Required | Default |
| --- | --- | --- |
| `outlet` | yes |  |
| `date` | no | `None` |
| `to_date` | no | `None` |

### `kamra.pos.speed_check`

**GET/POST** · permission: `POS Order: manage_outlet` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Why does the POS feel slow here? Times what a till and a kitchen
display ask for on every refresh and reports the server's set-up, so
support can tell our code from the hosting in a minute. Read-only.

With echo=1 it also sends a realtime ping to the caller; the browser
times how long it takes to arrive, which proves live updates work.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `outlet` | no | `None` |
| `echo` | no | `0` |


## POS refunds (money back on a paid outlet bill)

> Refunds need the approve right, or an approver's user and cashier PIN; AI agents are refused. A repeated idempotency_key pays once.

### `kamra.pos_refunds.refund_options`

**GET/POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Everything the refund window needs: whether the bill can be refunded,
what is left, its lines, the ways money may go back, the reasons, who may
approve (and whether the caller can, and needs their own PIN to), and the
refunds so far.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |

### `kamra.pos_refunds.refund_quote`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

What a refund would give back, line by line, before anyone approves it.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `kind` | yes |  |
| `lines` | no | `None` |
| `amount` | no | `None` |

### `kamra.pos_refunds.refund_bill`

**POST** · permission: `POS Order: take_orders` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

Give money back on a paid bill: the whole of what is left ("whole"),
chosen items ("items", lines = [{row, qty, back_to_stock}]), or an amount
("amount"). The screen sends one idempotency_key per attempt, so a retried
request answers with the refund already made and pays nothing twice. It also
sends expected_amount, the figure it showed: if what would be recorded
differs (another refund came in between), nothing is paid. seen_refunded is
what the window showed as already given back: once that includes the refund
made for this key, pressing again is refused rather than answered with it.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `kind` | yes |  |
| `mode` | yes |  |
| `reason_code` | yes |  |
| `supervisor` | no | `None` |
| `supervisor_pin` | no | `None` |
| `idempotency_key` | no | `None` |
| `lines` | no | `None` |
| `amount` | no | `None` |
| `note` | no | `None` |
| `expected_amount` | no | `None` |
| `seen_refunded` | no | `None` |


## Setup checklist (finish setting up a property)

### `kamra.onboarding.setup_checklist`

**GET/POST** · permission: `Property: view_briefing` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

What is set up and what is still to do, for the Finish setup screen.
Only items that matter for the modules this property runs.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |


## Rates (rate calendar, what moves a rate)

> These explain a price; they never set one. The quote is the only source of a charge.

### `kamra.rates.rate_calendar`

**GET/POST** · permission: `Rate Plan: view_rates` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

Every room type's rate for each of the next `days` dates, with what
moved it. A room type's own days are read with the same functions the
quote uses; nothing here sets a price. `rate_plan`: the own nightly
prices of that plan (one listed in `own_price_plans`) instead.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `from_date` | no | `None` |
| `days` | no | `14` |
| `adults` | no | `2` |
| `children` | no | `0` |
| `rate_plan` | no | `None` |

### `kamra.rates.rate_options`

**GET/POST** · permission: `Rate Plan: view_rates` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

For the booking dialog: this stay night by night (BAR, season,
demand), the whole stay under each active rate plan against the plain
rate, and what the voucher would do. Each total is a real quote.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room_type` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `adults` | no | `2` |
| `children` | no | `0` |
| `meal_plan` | no | `None` |
| `voucher_code` | no | `None` |

### `kamra.rates.set_night_prices`

**POST** · permission: `Rate Plan: set_rates` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Kamra Agent`

Price one or many nights, each [{room_type, date}], with a Season named
for the night (setting it again changes it): either one `price` for all of
them, with the limits of a price typed on New booking (above zero, at most 2
decimals, below the ceiling), or a `percent` that goes on each night as a
Percent season, taken from its BAR. At most 400 nights, from the business
date up to 500 days ahead, inside the Rate Guardrails (and, for a price, the
hurdle minimum). Every night is checked before any is written. `applies`
says whether that season is the one pricing the night: a hotel season of the
same room type with a higher priority still wins. `rate_plan`: a plan
that keeps its own nightly prices; the price is that plan's, not the room
type's.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `nights` | yes |  |
| `price` | no | `None` |
| `percent` | no | `None` |
| `rate_plan` | no | `None` |

### `kamra.rates.clear_night_prices`

**POST** · permission: `Rate Plan: set_rates` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Kamra Agent`

Take nights back to what the room type's price and the hotel's own
seasons say: removes the Seasons set_night_prices made, and only those
(of `rate_plan`'s own prices when given). `cleared` counts the nights.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `nights` | yes |  |
| `rate_plan` | no | `None` |

### `kamra.rates.bulk_update`

**POST** · permission: `Rate Plan: set_rates` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Kamra Agent`

Set prices and stay restrictions for many room types and date ranges in
one call. `rows`: [{room_type, start_date, end_date, days_of_week?, and
price | percent | clear_price, and/or min_nights, max_nights,
closed_to_arrival, closed_to_departure, stop_sell, rate_plan?}]. A price or
percentage is checked exactly as set_night_prices checks it (Rate
Guardrails, hurdle minimum, business date to the channel horizon, at most
400 nights in the call); a restriction as the Stay restrictions screen
saves it. All rows are saved, or none: {"ok": false, "errors": [{row,
error}]} names every bad row (row counts from 0). dry_run=1 checks only.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `rows` | yes |  |
| `dry_run` | no | `0` |

### `kamra.rates.set_night_occupancy`

**POST** · permission: `Rate Plan: set_rates` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Kamra Agent`

Set the one-guest price and the price per adult beyond the base
occupancy for each of `nights` ([{room_type, date}]). A blank (or 0) one
keeps the room type's; both blank removes the night's own prices. Checked
as a typed night price is, for every night before any is written.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `nights` | yes |  |
| `single_occupancy_price` | no | `None` |
| `extra_adult_price` | no | `None` |

### `kamra.rates.set_night_restrictions`

**POST** · permission: `Rate Plan: set_rates` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Kamra Agent`

Set the stay restrictions of each of `nights` ([{room_type, date}]),
for every rate plan: min and max nights, closed to arrival or departure,
stop-sell, cut-off (hours before check-in) and max advance (days). They
replace what the calendar set on the night before; all empty takes the
night's back. A restriction made on the Stay restrictions screen still
applies, and the strictest wins. Every night is checked before any is
written.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `nights` | yes |  |
| `min_nights` | no | `0` |
| `max_nights` | no | `0` |
| `closed_to_arrival` | no | `0` |
| `closed_to_departure` | no | `0` |
| `stop_sell` | no | `0` |
| `cut_off_hours` | no | `0` |
| `max_advance_days` | no | `0` |

### `kamra.rates.simulate_demand`

**GET/POST** · permission: `Hurdle Rate: manage_hurdles` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Revenue Manager`

Try the busy-house rules (Hurdle Rate tiers) without saving anything:
for each date, the room type's rate for two adults before the rules,
the price at 0% occupancy and at each tier's threshold, and the price at
the occupancy on the books today. The prices come from the same
demand_adjust the quote uses. A price typed in the Rate calendar is
final, so the rules leave it alone (`typed_price`).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room_type` | yes |  |
| `from_date` | yes |  |
| `to_date` | no | `None` |


## Rate sheet (the Rate calendar as Excel)

> Export prices and stay restrictions to .xlsx; import shows every change first, and writes all or none.

### `kamra.rate_sheet.export_rate_sheet`

**GET/POST** · permission: `Rate Plan: view_rates` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

The Rate calendar from `from_date` (today) for `days` nights (at most
92), every room type, as an .xlsx to change and import again.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `from_date` | no | `None` |
| `days` | no | `31` |

### `kamra.rate_sheet.import_rate_sheet`

**POST** · permission: `Rate Plan: set_rates` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Kamra Agent`

Read an exported rate sheet (.xlsx or .csv, the first sheet) and return
what it changes: {"rows", "changes": [{row, room_type, date, field, from,
to}], "errors": [{row, error}]}. Rows count as in Excel (the header is 1).
dry_run=0 writes the changes when there is no error, all or none.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `dry_run` | no | `1` |


## Service tickets (assign, resolve, timeline)

### `kamra.tickets.tickets_search`

**GET/POST** · permission: `Service Ticket: work_requests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Tickets for a property with the filters a supervisor needs.

view: open (default), mine, unassigned, overdue, resolved, all. Old
tickets are never hidden: 'all' and 'resolved' go back as far as the
data does, and older_than_days narrows to the ones still open past that.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `view` | no | `'open'` |
| `category` | no | `None` |
| `priority` | no | `None` |
| `q` | no | `None` |
| `assignee` | no | `None` |
| `older_than_days` | no | `0` |
| `limit` | no | `200` |

### `kamra.tickets.ticket_detail`

**GET/POST** · permission: `Service Ticket: work_requests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

One ticket in full: its fields, SLA, and the timeline.

| Param | Required | Default |
| --- | --- | --- |
| `ticket` | yes |  |

### `kamra.tickets.ticket_assignees`

**GET/POST** · permission: `Service Ticket: work_requests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Staff a ticket can be handed to.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.tickets.assign_ticket`

**POST** · permission: `Service Ticket: work_requests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Hand a ticket to someone, or clear the assignee (user empty).

| Param | Required | Default |
| --- | --- | --- |
| `ticket` | yes |  |
| `user` | no | `None` |
| `note` | no | `None` |

### `kamra.tickets.claim_ticket`

**POST** · permission: `Service Ticket: work_requests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Take a ticket yourself.

| Param | Required | Default |
| --- | --- | --- |
| `ticket` | yes |  |

### `kamra.tickets.start_ticket`

**POST** · permission: `Service Ticket: work_requests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Begin work: moves it to In Progress and, if nobody has it, gives it to you.

| Param | Required | Default |
| --- | --- | --- |
| `ticket` | yes |  |

### `kamra.tickets.add_ticket_note`

**POST** · permission: `Service Ticket: work_requests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

A comment on the timeline (what was tried, who was called).

| Param | Required | Default |
| --- | --- | --- |
| `ticket` | yes |  |
| `note` | yes |  |

### `kamra.tickets.resolve_ticket`

**POST** · permission: `Service Ticket: work_requests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Mark a ticket solved, recording who did it and what was done.

| Param | Required | Default |
| --- | --- | --- |
| `ticket` | yes |  |
| `resolution_note` | no | `None` |
| `close` | no | `0` |

### `kamra.tickets.reopen_ticket`

**POST** · permission: `Service Ticket: work_requests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

A solved ticket that came back. Needs a reason; it is kept in the timeline.

| Param | Required | Default |
| --- | --- | --- |
| `ticket` | yes |  |
| `reason` | yes |  |


## Notification bell (what each department should know)

> Each person sees only the modules their roles open; their own actions are left out.

### `kamra.notifications.bell`

**GET/POST**

What this person hasn't opened yet, newest first, and how many. An
opened notification leaves the list (open_one); "Mark all read" clears
everything up to now (mark_read).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `limit` | no | `40` |

### `kamra.notifications.open_one`

**POST**

This person opened one notification: it leaves their list only.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `notification` | yes |  |

### `kamra.notifications.mark_read`

**POST**

Everything up to now counts as read for this person.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |


## ID scanner (passport strip, Aadhaar QR)

> Read only: turns what a scanner or camera read into guest fields. Nothing is saved.

### `kamra.id_scan.read_id_scan`

**POST** · permission: `Guest: handle_guests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Turn what an ID scanner (or a camera reading a QR) sent into guest
fields: name, ID type and number, date of birth, age, gender,
nationality, expiry, and an address where the ID carries one. Read
only: nothing is saved until the desk saves the guest.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `text` | yes |  |


## Guest documents (photo, ID and address proof images)

> Stored privately and served as data URLs to the desk. A property on Verify & Discard keeps no ID images.

### `kamra.guest_documents.save_guest_file`

**POST** · permission: `Guest: handle_guests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Keep a photo, ID image or address proof on the profile, replacing the
previous one. A property on Verify & Discard keeps no ID images, so only
the photo is accepted there (the check-in ID step verifies and discards).

| Param | Required | Default |
| --- | --- | --- |
| `guest` | yes |  |
| `kind` | yes |  |
| `data` | yes |  |

### `kamra.guest_documents.guest_file`

**GET/POST** · permission: `Guest: handle_guests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

One of the profile's images as a data URL.

| Param | Required | Default |
| --- | --- | --- |
| `guest` | yes |  |
| `kind` | yes |  |

### `kamra.guest_documents.remove_guest_file`

**POST** · permission: `Guest: handle_guests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Delete one of the profile's images for good. The ID also needs Guest:
delete_id_picture.

| Param | Required | Default |
| --- | --- | --- |
| `guest` | yes |  |
| `kind` | yes |  |

### `kamra.guest_documents.remove_all_id_pictures`

**POST** · permission: `Guest: handle_guests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Delete the guest's ID picture for good, from the profile and from every
stay of theirs (a guest who asks for it to be removed). The name, the stays,
the bills and the other pictures stay. Also needs Guest: delete_id_picture.

| Param | Required | Default |
| --- | --- | --- |
| `guest` | yes |  |


## Report on foreign guests (India: Form III)

> The country pack decides the questions and the printed layout. Kamra fills in the form; the hotel sends it to the authorities.

### `kamra.foreign_guests.foreign_guest_report`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

The country's report on foreign guests (India: Form III), filled in
from the stay, one form per foreign guest, ready to print or copy to the
government portal. None when the stay has no foreign guest or the country
has no such form.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.foreign_guests.save_foreign_guest_details`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Save the report's travel answers for the stay, and each foreign
guest's visa. visas = {occupant row, or "" for the main guest:
{visa_type, visa_number}}. Only what is passed changes; an empty visa
number keeps the one on file.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `answers` | no | `None` |
| `visas` | no | `None` |


## Kitchen printers (routing, print stations, print queue)

### `kamra.printing.print_bill`

**POST** · permission: `Kitchen Printer: print_tickets` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `F&B Manager`

Send a bill to the station set up to print bills. No bill printer
configured: nothing is queued and the till prints from its own device,
exactly as before.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `terminal` | no | `None` |

### `kamra.printing.claim_jobs`

**POST** · permission: `Kitchen Printer: print_tickets` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `F&B Manager`

A print station asks for its printer's work. Hands over every queued
job (and any claimed one nobody confirmed within a minute) and marks
them Printing. The station prints them and calls ack_jobs.

| Param | Required | Default |
| --- | --- | --- |
| `printer` | yes |  |

### `kamra.printing.ack_jobs`

**POST** · permission: `Kitchen Printer: print_tickets` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `F&B Manager`

The station's answer. Printed jobs are done; failed ones move to the
printer's fallback, or stay Failed for a reprint.

| Param | Required | Default |
| --- | --- | --- |
| `printer` | yes |  |
| `printed` | no | `None` |
| `failed` | no | `None` |
| `error` | no | `None` |

### `kamra.printing.printers`

**GET/POST** · permission: `Kitchen Printer: print_tickets` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `F&B Manager`

Every printer with its routes and whether it's online - for the
F&B Printers screen and for a kitchen screen choosing what to print for.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.printing.save_printer`

**POST** · permission: `Kitchen Printer: configure_printers` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

Add or change a printer and its routes. Logged to the Activity log.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `printer` | yes |  |
| `name` | no | `None` |

### `kamra.printing.delete_printer`

**POST** · permission: `Kitchen Printer: configure_printers` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |

### `kamra.printing.test_print`

**POST** · permission: `Kitchen Printer: configure_printers` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

Queue a test page on one printer.

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |

### `kamra.printing.reprint`

**POST** · permission: `Kitchen Printer: print_tickets` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `F&B Manager`

Print a job again - on its own printer or another one.

| Param | Required | Default |
| --- | --- | --- |
| `job` | yes |  |
| `printer` | no | `None` |

### `kamra.printing.order_print_status`

**GET/POST** · permission: `Kitchen Printer: print_tickets` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `F&B Manager`

Where an order's tickets went and whether they printed - for the till.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |


## Laundry (housekeeping)

### `kamra.laundry.laundry_rates`

**GET/POST** · permission: `Laundry Order: view_laundry` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Housekeeping`, `Housekeeping Supervisor`

The property's laundry price list (the card the attendant quotes
from). Grouped by item for the pickers.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.laundry.save_laundry_rate`

**POST** · permission: `Laundry Order: price_laundry` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Add or edit one line of the rate card.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `item_name` | yes |  |
| `service_type` | yes |  |
| `rate` | yes |  |
| `express_rate` | no | `None` |
| `name` | no | `None` |
| `disabled` | no | `0` |

### `kamra.laundry.delete_laundry_rate`

**POST** · permission: `Laundry Order: delete_rates` · default roles: `System Manager`, `Hotel Admin`, `Finance`

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |

### `kamra.laundry.import_laundry_rates`

**POST** · permission: `Laundry Order: price_laundry` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Bulk-load or bulk-update the rate card from a CSV - the same file
the Export button produces (item, service, rate, express rate).
Upserts by (item, service): existing rows update, new rows are
created, nothing is deleted. Headers are matched tolerantly.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `csv_text` | yes |  |

### `kamra.laundry.request_pickup`

**POST** · permission: `Laundry Order: handle_laundry` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Housekeeping`, `Housekeeping Supervisor`

Log that a guest wants laundry picked up - it lands on the floor
team's queue. Items are counted at the door, not here. A House order
(staff uniforms / hotel linen) needs no room or guest and is never billed.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room` | no | `None` |
| `notes` | no | `None` |
| `express` | no | `0` |
| `order_type` | no | `'Guest'` |
| `house_label` | no | `None` |

### `kamra.laundry.collect_laundry`

**POST** · permission: `Laundry Order: handle_laundry` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Housekeeping`, `Housekeeping Supervisor`

The attendant counts the bag with the guest. Prices come from the
rate card (express uses the express column, or 1.5x). Pass `order` to
fulfil a pickup request, or omit it to log a walk-up collection. A House
walk-up (uniforms / linen) needs no room or guest and is never billed.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room` | no | `None` |
| `items` | no | `None` |
| `order` | no | `None` |
| `express` | no | `None` |
| `notes` | no | `None` |
| `order_type` | no | `'Guest'` |
| `house_label` | no | `None` |
| `complimentary` | no | `0` |

### `kamra.laundry.laundry_status`

**POST** · permission: `Laundry Order: handle_laundry` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Housekeeping`, `Housekeeping Supervisor`

Move the bag along: Collected -> In Process -> Ready.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `status` | yes |  |

### `kamra.laundry.return_items`

**POST** · permission: `Laundry Order: handle_laundry` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Housekeeping`, `Housekeeping Supervisor`

Tick items back in as they return from the laundry. rows =
{child_row_name: returned_qty} - counts, not deltas.

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `rows` | yes |  |

### `kamra.laundry.deliver_laundry`

**POST** · permission: `Laundry Order: handle_laundry` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Housekeeping`, `Housekeeping Supervisor`

Hand the bag back and bill the stay. If pieces are still pending, a
shortage note is required - the discrepancy is recorded, never silent.
Posting rides the governed agent path (HK can only bill laundry).

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `shortage_note` | no | `None` |

### `kamra.laundry.cancel_laundry`

**POST** · permission: `Laundry Order: handle_laundry` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Housekeeping`, `Housekeeping Supervisor`

| Param | Required | Default |
| --- | --- | --- |
| `order` | yes |  |
| `reason` | yes |  |

### `kamra.laundry.laundry_board`

**GET/POST** · permission: `Laundry Order: view_laundry` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Housekeeping`, `Housekeeping Supervisor`

Everything the floor and the desk need at a glance: open bags by
status with piece counts and what's still pending, plus the last few
delivered ones for reprints/queries.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.laundry.laundry_revenue`

**GET/POST** · permission: `Laundry Order: price_laundry` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Delivered-laundry revenue over the last N days, with a per-service
breakdown. Only billed guest orders count as revenue; House and
complimentary bags are counted as volume but earn nothing.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `days` | no | `30` |


## Housekeeping (room status cases, inspection pass rate)

> Each part is behind its Housekeeping setting; switched off, the endpoints refuse or report enabled: false.

### `kamra.housekeeping.room_discrepancies`

**GET/POST** · roles: `Front Desk`, `Housekeeping`, `Hotel Admin`, `Kamra Agent`

Rooms where the front office and housekeeping disagree now (the night
audit's room status check) that have no open case yet, and the open
cases with their owner.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.housekeeping.open_room_discrepancy`

**POST** · roles: `Front Desk`, `Housekeeping`, `Hotel Admin`

Open a case for a room the front office and housekeeping disagree on,
with an owner (default: whoever opens it). One open case per room.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room` | yes |  |
| `owner` | no | `None` |
| `note` | no | `''` |

### `kamra.housekeeping.close_room_discrepancy`

**POST** · roles: `Front Desk`, `Housekeeping`, `Hotel Admin`

Close a room status case with what was found (the reason is required).

| Param | Required | Default |
| --- | --- | --- |
| `case` | yes |  |
| `reason` | yes |  |

### `kamra.housekeeping.hk_fail_inspection`

**POST** · roles: `Hotel Admin`

A supervisor fails an inspection: the room goes back to Dirty and a
re-clean is handed to the attendant whose clean failed. The reason is
kept; it counts against that attendant's pass rate.

| Param | Required | Default |
| --- | --- | --- |
| `task` | yes |  |
| `reason` | yes |  |

### `kamra.housekeeping.hk_quality`

**GET/POST** · roles: `Hotel Admin`, `Kamra Agent`

Inspection pass rate and checkout-clean turn time (task made to task
done, in minutes) by attendant and by room type, over inspections and
cleans completed between the dates (default: the last 30 days).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `from_date` | no | `None` |
| `to_date` | no | `None` |

### `kamra.housekeeping.hk_tick_checklist`

**POST** · permission: `Housekeeping Task: do_housekeeping` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Tick (or untick) one checklist step on an open clean.

| Param | Required | Default |
| --- | --- | --- |
| `task` | yes |  |
| `step` | yes |  |
| `done` | no | `1` |


## Guest count and extra beds of a booking

> Preview the new total first, then save with it. An extra bed asks housekeeping; the guest pays the room type's extra adult or child price.

### `kamra.extra_bed.guests_preview`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

What another number of guests would do to the booking's total, before
anything is saved. Extra adults and children pay the room type's own extra
adult / child price. Nights already on the bill stay as they are
(`kept_nights`).

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `adults` | yes |  |
| `children` | no | `0` |

### `kamra.extra_bed.set_guests`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Change how many adults and children stay on a confirmed or in-house
booking, and whether they need extra beds (`beds`): housekeeping is asked on
the arrival day, or at once for a guest in house. The bed itself costs
nothing; the extra guest does. Call guests_preview first, show the new
total, and send it as expected_total.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `adults` | yes |  |
| `children` | no | `0` |
| `beds` | no | `0` |
| `expected_total` | no | `None` |


## Room assets (rooms x items sheet, housekeeping counts, missing items at checkout)

> Items carry no price: the desk types the amount when it charges a missing item, and the charge posts through post_stay_charge.

### `kamra.room_assets.asset_sheet`

**GET/POST** · permission: `Housekeeping Task: do_housekeeping` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

The rooms x items sheet: every item in its group, every room with how
many of each it holds, and each room's last count (what was short).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.room_assets.save_asset_item`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Add an item to the hotel's list, or rename it / move it to another
group, and put `quantity` of it in every room of `room_type` and/or the
`rooms` listed. Those rooms join the sheet.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `item_name` | yes |  |
| `group_name` | no | `''` |
| `item` | no | `None` |
| `quantity` | no | `None` |
| `rooms` | no | `None` |
| `room_type` | no | `None` |

### `kamra.room_assets.add_asset_items`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Add several items at once into the same rooms: items = [{item_name,
group_name, quantity}]. All or nothing - one bad row (a name already on
the list, a missing count) saves none of them.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `items` | yes |  |
| `rooms` | no | `None` |
| `room_type` | no | `None` |

### `kamra.room_assets.remove_asset_item`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Take an item off the sheet. Past counts keep it.

| Param | Required | Default |
| --- | --- | --- |
| `item` | yes |  |

### `kamra.room_assets.set_room_assets`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Save edited cells of the sheet: [{room, item, quantity}].

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `changes` | yes |  |

### `kamra.room_assets.remove_asset_room`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Take a room off the sheet with its counts. Past counts are kept.

| Param | Required | Default |
| --- | --- | --- |
| `room` | yes |  |

### `kamra.room_assets.import_asset_sheet`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Fill the sheet from the hotel's own Excel/CSV checklist (the first
sheet in the file). Items are matched by name; a new name becomes a new
item. Rooms are matched by room number.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.room_assets.rooms_to_count`

**GET/POST** · permission: `Housekeeping Task: do_housekeeping` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Today's departures on the sheet, for housekeeping to count.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.room_assets.room_asset_list`

**GET/POST** · permission: `Housekeeping Task: do_housekeeping` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

One room's items in their groups, how many it should hold and what
the last count found - the list housekeeping counts against.

| Param | Required | Default |
| --- | --- | --- |
| `room` | yes |  |

### `kamra.room_assets.record_room_count`

**POST** · permission: `Housekeeping Task: do_housekeeping` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`

Housekeeping records what is still in the room after the guest leaves.

counts = {item: how many}. Every item the room holds on the sheet must be
checked. Fewer than the sheet is a missing item (the desk sees it at
checkout). The sheet itself is the admin's: a count never changes it, so
a count above it, or of an item the room does not hold, is refused.

| Param | Required | Default |
| --- | --- | --- |
| `room` | yes |  |
| `counts` | yes |  |
| `task` | no | `None` |

### `kamra.room_assets.request_room_check`

**POST** · permission: `Reservation: check_in_out` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Night Auditor`

The front desk asks housekeeping to count the room before check-out.
It shows on the phone as a task; asking twice keeps the one task.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.room_assets.group_room_checks`

**POST** · permission: `Reservation: check_in_out` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Night Auditor`

Ask for a room check on the group's rooms in house (the ones picked on
the rooming list, or all) before a group check-out.

| Param | Required | Default |
| --- | --- | --- |
| `group_booking` | yes |  |
| `reservations` | no | `None` |

### `kamra.room_assets.stay_asset_check`

**GET/POST** · permission: `Reservation: check_in_out` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Night Auditor`

What housekeeping's count of the room found, for the checkout screen:
missing items (fewer than before) with what the desk decided on each.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.room_assets.settle_missing_item`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Decide one missing item at checkout. Charging needs the confirmed
tick (the desk called the guest and it really is missing) and an amount
the desk types; it posts as "Stolen / Damaged Items" on the stay's bill.
Not charging just records the decision.

| Param | Required | Default |
| --- | --- | --- |
| `count` | yes |  |
| `line` | yes |  |
| `charge` | no | `0` |
| `confirmed` | no | `0` |
| `amount` | no | `None` |


## Banquets (functions, quotations, event orders)

### `kamra.banquet.banquet_catalogue`

**GET/POST** · permission: `Venue Booking: view_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

What the property sells: the menu packages (with their courses) and
the service list. This is the picker behind every line item.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.banquet.save_banquet_menu`

**POST** · permission: `Banquet Menu: edit_catalogue` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Finance`

Add or edit one menu package. Courses replace wholesale - the grid
the user is looking at is the truth.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `menu_name` | yes |  |
| `rate_per_pax` | yes |  |
| `courses` | no | `None` |
| `name` | no | `None` |

### `kamra.banquet.delete_banquet_menu`

**POST** · permission: `Banquet Menu: delete_catalogue` · default roles: `System Manager`, `Hotel Admin`, `Finance`

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |

### `kamra.banquet.save_service_item`

**POST** · permission: `Banquet Menu: edit_catalogue` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Finance`

Add or edit one service - a projector, an LED wall, a DJ, a podium,
a stage, a decor package, bar service. `chargeable = 0` marks the ones
the hotel throws in as standard; they still appear on the event order
and the pack list.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `item_name` | yes |  |
| `category` | yes |  |
| `rate` | no | `0` |
| `uom` | no | `'Per Event'` |
| `name` | no | `None` |

### `kamra.banquet.delete_service_item`

**POST** · permission: `Banquet Menu: delete_catalogue` · default roles: `System Manager`, `Hotel Admin`, `Finance`

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |

### `kamra.banquet.create_enquiry`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Open a function sheet from an enquiry. The hall's rack rental goes on
as the first line (that's the number the conversation starts from), and
a follow-up lands in the diary so the enquiry doesn't go quiet.

session is how the hall is sold (Morning / Afternoon / Evening / Full
Day): a named session sets the clock itself, so times sent alongside it
are ignored. Custom Hours, or no session with times, keeps the times.

template starts the function from a saved event template: its lines,
setup, notes and checklist tasks, with anything sent here winning.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `venue` | yes |  |
| `event_date` | yes |  |
| `customer_name` | yes |  |
| `event_type` | no | `None` |
| `attendees` | no | `0` |
| `customer_phone` | no | `None` |
| `customer_email` | no | `None` |
| `company` | no | `None` |
| `end_date` | no | `None` |
| `start_time` | no | `None` |
| `end_time` | no | `None` |
| `source` | no | `'Phone'` |
| `requirements` | no | `None` |
| `follow_up_days` | no | `None` |
| `with_venue_line` | no | `1` |
| `sales_owner` | no | `None` |
| `session` | no | `None` |
| `template` | no | `None` |

### `kamra.banquet.function_sheet`

**GET/POST** · permission: `Venue Booking: view_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

One function, everything about it - the sheet the banquet screen
renders and Kamra Agent reads.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |

### `kamra.banquet.update_function`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Edit the sheet's own fields (not its tables - those have their own
calls, because each one means something different).

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `fields` | yes |  |

### `kamra.banquet.linkable_groups`

**GET/POST** · permission: `Venue Booking: view_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

Group bookings this function could ride: same property, not
cancelled, staying within a month either side of the event.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |

### `kamra.banquet.link_group`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Tie a function to a group booking so its bill can ride the group's
master folio (post_to_folio), or untie it (group_booking empty).

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `group_booking` | no | `None` |

### `kamra.banquet.set_status`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Move the function along its pipeline. Confirming takes the hall -
the controller refuses a clash with another confirmed function.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `status` | yes |  |
| `reason` | no | `None` |
| `tentative_until` | no | `None` |

### `kamra.banquet.add_menu`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Put a menu package on the function. Left alone the quantity follows
the pax rule (guaranteed, or actual if more turned up) and the price is
the package's own plate price - pass `rate` when it's been negotiated.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `menu` | yes |  |
| `qty` | no | `None` |
| `rate` | no | `None` |
| `chargeable` | no | `1` |
| `notes` | no | `None` |

### `kamra.banquet.add_service`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Put a service on the function - projector, LED wall, DJ, podium,
stage, decor, laptop, bar. The catalogue decides whether it's chargeable
by default; pass `chargeable` to override for this function.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `service_item` | yes |  |
| `qty` | no | `None` |
| `rate` | no | `None` |
| `chargeable` | no | `None` |
| `notes` | no | `None` |

### `kamra.banquet.save_items`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Replace the line grid wholesale - what the user is looking at is the
truth. Rows keep their catalogue links so the event order can still
print a menu's courses.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `items` | yes |  |

### `kamra.banquet.remove_item`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `row` | yes |  |

### `kamra.banquet.save_package`

**POST** · permission: `Banquet Menu: edit_catalogue` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Finance`

Save this function's lines as a catering package in the catalogue.
Saving again under the same name replaces the package's lines.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `package_name` | yes |  |
| `description` | no | `None` |

### `kamra.banquet.delete_package`

**POST** · permission: `Banquet Menu: delete_catalogue` · default roles: `System Manager`, `Hotel Admin`, `Finance`

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |

### `kamra.banquet.apply_package`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Put a whole package on the function in one step. Its lines land as
ordinary lines - edit, drop or re-rate them like any other.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `package` | yes |  |

### `kamra.banquet.save_event_template`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Save this function's setup - lines, timings, setup and notes, and its
checklist tasks - as a template a new enquiry can start from. Saving
again under the same name replaces it.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `template_name` | yes |  |

### `kamra.banquet.delete_event_template`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |

### `kamra.banquet.record_contract`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

The signed copy came back: mark it signed (when, who signed) and,
when a file is posted with the call, keep the scan on the function.
No e-signature service - the desk records what it received.
`signed=0` takes the mark off again.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `signed` | no | `1` |
| `signed_on` | no | `None` |
| `signed_by` | no | `None` |

### `kamra.banquet.negotiate`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

The price moves. `rows` is {line_row_name: new_rate} - or pass
`venue_rental` to move just the hall - and `discount_amount` is the
headline reduction on the whole quote.

Every move is snapshotted with what the quote was worth before and
after, so the fourth revision of a wedding quote can be explained.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `rows` | no | `None` |
| `discount_amount` | no | `None` |
| `note` | no | `None` |
| `venue_rental` | no | `None` |

### `kamra.banquet.save_open_items`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

What is still unsettled while the price is being agreed - the
sangeet stage, whether the bar is on consumption, who pays for the
extra generator. Each carries what agreeing it would do to the price.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `rows` | yes |  |

### `kamra.banquet.set_payment_terms`

**POST** · permission: `Venue Booking: bill_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`

The schedule the customer signs up to. A term stated as a percentage
follows the quote as it moves; one stated as an amount is a number both
sides agreed and stays put.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `terms` | yes |  |
| `note` | no | `None` |

### `kamra.banquet.default_payment_terms`

**POST** · permission: `Venue Booking: bill_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`

The usual three-milestone schedule, dated off this function: an
advance to hold the hall, a second call before the date, the rest on
completion. Editable afterwards like any other term. Unset arguments
come from Settings -> Banquets & Groups.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `advance_percent` | no | `None` |
| `interim_percent` | no | `None` |
| `interim_days_before` | no | `None` |

### `kamra.banquet.record_receipt`

**POST** · permission: `Venue Booking: bill_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`

Money in against the function. Pass `settle_term` to tick off the
payment-term row it pays, so the schedule and the ledger agree.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `amount` | yes |  |
| `mode` | no | `'Bank Transfer'` |
| `kind` | no | `'Advance'` |
| `reference` | no | `None` |
| `receipt_date` | no | `None` |
| `settle_term` | no | `None` |

### `kamra.banquet.assign_green_room`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Hold a changing room for the wedding party. The controller puts a
Room Block on it so it genuinely leaves the sellable inventory; pass
`complimentary=0` (with a rate) to bill it as an Accommodation line.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `room` | no | `None` |
| `from_date` | no | `None` |
| `to_date` | no | `None` |
| `complimentary` | no | `1` |
| `rate` | no | `0` |

### `kamra.banquet.venue_availability`

**GET/POST** · permission: `Venue Booking: view_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

Which halls are free for these dates and hours. A confirmed function
takes the hall; a tentative one is shown as a soft hold you can still
sell over. Halls too small for the pax are flagged, not hidden.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `event_date` | yes |  |
| `end_date` | no | `None` |
| `start_time` | no | `None` |
| `end_time` | no | `None` |
| `pax` | no | `0` |
| `exclude` | no | `None` |

### `kamra.banquet.banquet_calendar`

**GET/POST** · permission: `Venue Booking: view_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

The function diary - halls down the side, days across the top, every
function in its cell with what it's worth and what's still owed.
Multi-day functions appear on each of their days.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `start_date` | no | `None` |
| `days` | no | `31` |
| `status` | no | `None` |

### `kamra.banquet.banquet_pipeline`

**GET/POST** · permission: `Venue Booking: bill_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`

The sales view: where the business is by month and by status, what
converted, what died and why. Dated on the event, not the enquiry -
a banquet team's month is the month the function happens.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `from_date` | no | `None` |
| `to_date` | no | `None` |
| `months` | no | `6` |

### `kamra.banquet.banquet_reminders`

**GET/POST** · permission: `Venue Booking: view_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

Everything across the property that needs chasing - the banquet
team's morning list.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `days` | no | `30` |

### `kamra.banquet.banquet_document`

**GET/POST** · permission: `Venue Booking: view_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

The paper. One shape for every document so the front end can print
them all the same way:

  quote      what it costs, line by line, with the terms
  contract   the quote plus the terms, the policy and signature blocks
  beo        the banquet event order - the running sheet for the day
  pack_list  what physically has to reach the hall, and by when
  invoice    the bill, against what's already been received

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `kind` | no | `'quote'` |

### `kamra.banquet.generate_quote`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Stamp a quotation. Bumps the version, dates it, and snapshots what
it was worth - so 'the price we sent on the 3rd' is answerable.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `valid_days` | no | `15` |
| `note` | no | `None` |

### `kamra.banquet.generate_beo`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Issue the banquet event order - the sheet the banquet, kitchen and
AV teams run the day from. Only a confirmed function gets one; the
teams shouldn't be preparing for business that isn't sold.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |

### `kamra.banquet.generate_invoice`

**POST** · permission: `Venue Booking: bill_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`

Raise the tax invoice for a function.

The number is assigned once and never moves - re-printing an invoice
must give the same document, because the customer's books and ours
have to agree on what it was called.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |

### `kamra.banquet.post_to_folio`

**POST** · permission: `Venue Booking: bill_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`

Push the chargeable lines, the service charge and the money already
received onto a bill. A function tied to a group rides the group's
master folio; otherwise pass one explicitly.

The bill must be open and belong to the function's property. The
response lists the lines posted and the payments copied.

Alcohol is reported back rather than posted when the bill is a company
or group folio - the same rule the folio itself enforces - so it can be
settled separately instead of failing the whole post.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `folio` | no | `None` |

### `kamra.banquet.close_out`

**POST** · permission: `Venue Booking: bill_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`

Hand the hall back. The last ritual of a function, and the one that
usually happens on a WhatsApp message and a scrap of paper: walk the
room, count the actual covers, note what got broken, take that off the
deposit and give the rest back.

Doing it here means the deduction has a reason attached, the refund is
a real ledger line, and the function closes in one motion instead of
three people remembering to do three things.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `damage_amount` | no | `0` |
| `damage_note` | no | `None` |
| `refund_deposit` | no | `1` |
| `refund_mode` | no | `'Bank Transfer'` |
| `pax_actual` | no | `None` |

### `kamra.banquet.reopen_function`

**POST** · permission: `Venue Booking: reopen_function` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Revenue Manager`

Reopen a closed (Completed) function so its sheet can be corrected.
It goes back to Confirmed; receipts, refunds and the damage line stay
as they were, and closing it again re-counts covers only. Needs a
reason, and lands on the activity log.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `reason` | yes |  |

### `kamra.banquet.receipt_document`

**POST** · permission: `Venue Booking: bill_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`

One receipt, as a document the customer can keep. Every advance a
banquet office takes needs a piece of paper against it - this is that
piece of paper.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `receipt` | yes |  |

### `kamra.banquet.menu_card`

**GET/POST** · permission: `Venue Booking: view_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

The menu the customer signs off - what will actually be served,
course by course, with nothing about money on it. The kitchen and the
customer read the same sheet, which is the whole point.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |

### `kamra.banquet.month_availability`

**GET/POST** · permission: `Venue Booking: view_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

Every hall × every session, across a whole month.

The question a banquet office is actually asked - "do you have the
14th of December?" - is about a hall and a session, not a range of
hours. This is the grid that answers it in one look: halls down the
side split by session, days across the top, and what's in each cell.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `month` | no | `None` |

### `kamra.banquet.banquet_register`

**GET/POST** · permission: `Venue Booking: bill_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`

The listings a banquet office runs the week on - the same five books
every hall has kept on paper forever, dated and totalled:

  functions   every booking in the window, with pax, rate and value
  quotations  what was quoted, and whether it converted
  enquiries   what came in, and what happened to it
  receipts    the cash book: every payment, by mode
  sales       revenue by hall, event type and month

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `register` | no | `'functions'` |
| `from_date` | no | `None` |
| `to_date` | no | `None` |

### `kamra.banquet.dish_library`

**GET/POST** · permission: `Venue Booking: view_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

Every dish the banquet kitchen can produce, with what it costs to
make. This is the picker behind menu building and the spine of margin.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `course_type` | no | `None` |

### `kamra.banquet.save_dish`

**POST** · permission: `Banquet Menu: edit_catalogue` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Finance`

Add or edit a dish. The recipe is what makes it cost something -
without one the dish is free, and so is the margin it reports.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `dish_name` | yes |  |
| `recipe` | no | `None` |
| `name` | no | `None` |

### `kamra.banquet.delete_dish`

**POST** · permission: `Banquet Menu: delete_catalogue` · default roles: `System Manager`, `Hotel Admin`, `Finance`

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |

### `kamra.banquet.recost_dishes`

**POST** · permission: `Banquet Menu: edit_catalogue` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Finance`

Ingredient prices moved - re-cost every dish. Run it after a delivery
or a price revision, so quotes stop being priced off last season's
onions.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.banquet.menu_cost`

**GET/POST** · permission: `Venue Booking: view_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

What one plate of this menu costs to make, and what it earns.

Costs the DEFAULT selection - one dish per choice where the course
offers a choice, everything where it doesn't - so a menu can be judged
before anyone has booked it.

| Param | Required | Default |
| --- | --- | --- |
| `menu` | yes |  |
| `pax` | no | `0` |

### `kamra.banquet.menu_choices`

**GET/POST** · permission: `Venue Booking: view_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

The course-by-course picker for one menu on one function: what the
course offers, how many the guest may take, and what's chosen so far.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `menu` | yes |  |

### `kamra.banquet.compose_menu`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Record what the customer actually chose - "one soup of these two, the
paneer not the mushroom".

The dish NAME is stored alongside the link on purpose: renaming a dish
next season must not rewrite a menu card the customer already signed.
Any supplement the choice carries goes on as its own line, because an
upgrade is a price change and should be visible as one.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `menu` | yes |  |
| `picks` | yes |  |

### `kamra.banquet.kitchen_indent`

**GET/POST** · permission: `Venue Booking: view_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

What the kitchen has to buy and pull for this function.

The artifact that has always sat between the event order and the store
room, written by hand: chosen dishes x portions x guaranteed pax,
exploded through the recipes into ingredient quantities, checked against
what's actually on the shelf. `issued` is what the function has already
had; `to_issue` and `short_by` are about the rest.

`outlet` counts that shelf only - the one the stock will be issued from.
Without it `on_hand` adds up every outlet.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `outlet` | no | `None` |

### `kamra.banquet.issue_indent`

**POST** · permission: `Venue Booking: issue_indent` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

Pull the indent off the shelf. Writes real stock movements through
the same single writer the restaurant uses, so the store room reflects
a banquet the way it reflects a table.

Without rows it takes only what the function still lacks: the indent less
what it has already had, from any outlet. So a second press takes nothing
and a bigger headcount takes the difference. A smaller one puts nothing
back; a stock take does that. Rows named by the caller are issued as given.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `outlet` | yes |  |
| `rows` | no | `None` |

### `kamra.banquet.record_consumption`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

What was actually served, against what was quoted.

The quote said 300 plates; 318 people ate and the bar went through
another two cases. Until this is recorded the bill is a forecast -
rows = {line_row_name: actual_qty}.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `rows` | no | `None` |
| `pax_actual` | no | `None` |

### `kamra.banquet.add_supplementary`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Something ordered on the night that wasn't on the quote - another
round at the bar, twenty extra plates, a second cake. It bills on top
and is marked so the final bill can show it apart from what was
agreed.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `item_name` | yes |  |
| `qty` | yes |  |
| `rate` | yes |  |
| `item_type` | no | `'Food & Beverage'` |
| `uom` | no | `'Unit'` |
| `cost_rate` | no | `0` |
| `is_alcohol` | no | `0` |
| `notes` | no | `None` |

### `kamra.banquet.function_economics`

**GET/POST** · permission: `Venue Booking: view_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

The P&L of one function: what it sold, what it cost, what the input
credit is worth, and what's left - plus where the quote and the night
disagreed.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |

### `kamra.banquet.link_customer`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Tie the function to a real guest record instead of a name in a box.

Without this a banquet customer is a string: no history, no notes, no
'they complained about the AC last time'. With it, the banquet office
sees the same person the front desk does.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `guest` | no | `None` |

### `kamra.banquet.customer_profile`

**GET/POST** · permission: `Venue Booking: bill_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`

Everything the banquet office should know before picking up the
phone: what this client has run with us, what they spent, what they
usually book, and what's still owed.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `guest` | no | `None` |
| `phone` | no | `None` |

### `kamra.banquet.quote_advisor`

**GET/POST** · permission: `Venue Booking: bill_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`

Would this function make money at the price we're about to send?

Margin after the event is an autopsy. The number that changes a
decision is the one on screen while the discount is still being typed
- so this answers, for the price as it stands: what's left, how much
more could be given away before it stops being worth doing, and where
the cost actually sits.

`at_discount` prices a what-if without touching the quote.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `at_discount` | no | `None` |

### `kamra.banquet.offer_amenities`

**POST** · permission: `Venue Booking: manage_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Revenue Manager`

Put the hall's chargeable extras on the function.

A hall's air-conditioning and generator come with it; its extra mics,
its valet parking and its second generator do not. Those live on the
venue, and this is how they reach a quote - either priced onto it, or
parked as open items when the customer hasn't decided yet, which is
where most of them actually sit while a wedding is being agreed.

| Param | Required | Default |
| --- | --- | --- |
| `function` | yes |  |
| `amenities` | no | `None` |
| `as_open_items` | no | `0` |

### `kamra.banquet.venue_detail`

**GET/POST** · permission: `Venue Booking: view_functions` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`

One hall in full: what it holds, what it comes with, what it costs
to open, and which other spaces it shares its floor with.

| Param | Required | Default |
| --- | --- | --- |
| `venue` | yes |  |


## Recreation (gym, pool, spa: visits, memberships, bookings, passes)

> Walk-in and membership money goes in the till with a receipt; a guest's paid access is on the folio.

### `kamra.recreation.desk`

**GET/POST**

Facilities, who is inside, plans and customers for the desk.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.recreation.save_facility`

**POST** · roles: `Hotel Admin`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `facility_name` | yes |  |
| `category` | no | `'Gym'` |
| `capacity` | no | `1` |
| `access` | no | `'Both'` |
| `price` | no | `0` |
| `status` | no | `'Open'` |
| `opens` | no | `None` |
| `closes` | no | `None` |
| `name` | no | `None` |
| `slot_minutes` | no | `None` |

### `kamra.recreation.save_plan`

**POST** · roles: `Hotel Admin`

`facilities` (a list) is the access the plan gives: those facilities
only. Leave it and `facility` blank for every facility.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `plan_name` | yes |  |
| `period` | no | `'Month'` |
| `price` | no | `0` |
| `visit_limit` | no | `0` |
| `facility` | no | `None` |
| `name` | no | `None` |
| `facilities` | no | `None` |
| `members_allowed` | no | `0` |
| `visit_limit_per` | no | `'Each person'` |

### `kamra.recreation.register_customer`

**POST**

An external customer. This is not a hotel guest and not a stay.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `full_name` | yes |  |
| `phone` | no | `None` |
| `email` | no | `None` |

### `kamra.recreation.sell_membership`

**POST**

`voucher_code` takes a Discount Voucher off the plan's price. Or
`discount` (an amount, or a percent with `discount_type` Percent) is
typed in at the desk, with a `discount_reason`, by staff allowed to
give one (Recreation Membership: Give discount).
`company` (a Corporate Account, Hotel Admin only) bills the membership
to the company's account instead of the desk taking money. `members`
(customers) share a family plan's visits with the holder.

| Param | Required | Default |
| --- | --- | --- |
| `customer` | yes |  |
| `plan` | yes |  |
| `starts_on` | no | `None` |
| `paid` | no | `1` |
| `mode` | no | `'Cash'` |
| `voucher_code` | no | `None` |
| `company` | no | `None` |
| `members` | no | `None` |
| `discount` | no | `0` |
| `discount_type` | no | `'Amount'` |
| `discount_reason` | no | `None` |

### `kamra.recreation.renew_membership`

**POST**

The same plan again, from the day after this one ends (or today,
when it has already lapsed).

| Param | Required | Default |
| --- | --- | --- |
| `membership` | yes |  |
| `paid` | no | `1` |
| `mode` | no | `'Cash'` |

### `kamra.recreation.freeze_membership`

**POST**

Pause (suspend) a membership: it covers no visits while frozen, and
unfreezing adds the frozen days to its end.

| Param | Required | Default |
| --- | --- | --- |
| `membership` | yes |  |
| `note` | no | `None` |

### `kamra.recreation.unfreeze_membership`

**POST**

| Param | Required | Default |
| --- | --- | --- |
| `membership` | yes |  |
| `note` | no | `None` |

### `kamra.recreation.extend_membership`

**POST** · roles: `Hotel Admin`

Add days to a membership without charging, e.g. to make up for a
closed pool. An expired one that now reaches today is active again.

| Param | Required | Default |
| --- | --- | --- |
| `membership` | yes |  |
| `days` | yes |  |
| `note` | no | `None` |

### `kamra.recreation.check_in`

**POST**

One person into a facility. In-house guests are a reservation that
is checked in. External customers are a recreation customer, usually
on a membership. Capacity and hours are enforced. A walk-in pays by
`mode` (Cash by default) into the till.

| Param | Required | Default |
| --- | --- | --- |
| `facility` | yes |  |
| `reservation` | no | `None` |
| `customer` | no | `None` |
| `complimentary` | no | `0` |
| `mode` | no | `'Cash'` |

### `kamra.recreation.check_out`

**POST**

| Param | Required | Default |
| --- | --- | --- |
| `visit` | yes |  |

### `kamra.recreation.verify`

**GET/POST**

What check_in would do, without doing it: who this is (a scanned
pass, a guest or a customer), their memberships and visits left,
whether one opens this facility, room left inside, how they pay, and
every reason to turn them away (`problems`).

| Param | Required | Default |
| --- | --- | --- |
| `facility` | yes |  |
| `customer` | no | `None` |
| `reservation` | no | `None` |
| `code` | no | `None` |
| `complimentary` | no | `0` |

### `kamra.recreation.find`

**GET/POST**

Desk search: in-house guests (name, room or booking number) and
recreation customers (name, phone or number).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `q` | yes |  |

### `kamra.recreation.overview`

**GET/POST** · roles: `Finance`

Today at a glance: visitors, who is inside, guests against outside
customers, memberships, today's treatments and sessions, revenue.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.recreation.revenue`

**GET/POST** · roles: `Finance`

What the desk took on one day: folio, cash and membership fees.
Cash and membership fees are operational totals. Folio amounts are
also on the guest bill.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `date` | no | `None` |

### `kamra.recreation.facility_slots`

**GET/POST**

| Param | Required | Default |
| --- | --- | --- |
| `facility` | yes |  |
| `day` | no | `None` |

### `kamra.recreation.book`

**POST**

Book a treatment (with a therapist, in a treatment room) or a pool /
court session. The end comes from the treatment's minutes or the
facility's session minutes unless given. `pending` books it
unconfirmed; it holds the place all the same. `addons` (add-on
treatments) add their minutes and price to the treatment. A therapist
is refused for a treatment they don't give, and outside their working
hours, on a break or on a day off.

| Param | Required | Default |
| --- | --- | --- |
| `facility` | yes |  |
| `starts_at` | yes |  |
| `reservation` | no | `None` |
| `customer` | no | `None` |
| `treatment` | no | `None` |
| `therapist` | no | `None` |
| `ends_at` | no | `None` |
| `pending` | no | `0` |
| `addons` | no | `None` |

### `kamra.recreation.arrive`

**POST**

The booked guest or customer is here: it becomes a visit, paid like
one (the treatment's price, else the facility's).

| Param | Required | Default |
| --- | --- | --- |
| `booking` | yes |  |
| `complimentary` | no | `0` |
| `mode` | no | `'Cash'` |

### `kamra.recreation.confirm_booking`

**POST**

| Param | Required | Default |
| --- | --- | --- |
| `booking` | yes |  |

### `kamra.recreation.cancel_booking`

**POST**

| Param | Required | Default |
| --- | --- | --- |
| `booking` | yes |  |
| `no_show` | no | `0` |

### `kamra.recreation.bookings`

**GET/POST**

Bookings from `day` for `days` days (a week view is 7), optionally
for one facility, one therapist or one status. `payment` is how the
visit was paid once they arrived (Folio, Cash, Membership,
Complimentary), empty before.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `day` | no | `None` |
| `days` | no | `1` |
| `facility` | no | `None` |
| `therapist` | no | `None` |
| `status` | no | `None` |

### `kamra.recreation.save_treatment`

**POST** · roles: `Hotel Admin`

`kind` Treatment, Package (`includes`: the treatments sold together,
its minutes are theirs added up, its price is its own) or Add-on (sold
on top of a treatment booking; may take 0 minutes).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `treatment_name` | yes |  |
| `duration` | no | `60` |
| `price` | no | `0` |
| `facility` | no | `None` |
| `name` | no | `None` |
| `disabled` | no | `0` |
| `category` | no | `None` |
| `kind` | no | `'Treatment'` |
| `includes` | no | `None` |

### `kamra.recreation.save_therapist`

**POST** · roles: `Hotel Admin`

`skills`: the treatments they give (none: every treatment). `hours`:
rows of {kind: Work, Break or Day off, weekday (blank: every day),
on_date (one date only), starts, ends}. No Work rows: no limits. Left
out (None), both stay as they are.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `therapist_name` | yes |  |
| `name` | no | `None` |
| `disabled` | no | `0` |
| `skills` | no | `None` |
| `hours` | no | `None` |

### `kamra.recreation.spa_setup`

**GET/POST**

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.recreation.entry_pass`

**GET/POST**

A member's or an in-house guest's pass: the code and its QR (data URI).

| Param | Required | Default |
| --- | --- | --- |
| `customer` | no | `None` |
| `reservation` | no | `None` |

### `kamra.recreation.check_in_by_pass`

**POST**

| Param | Required | Default |
| --- | --- | --- |
| `facility` | yes |  |
| `code` | yes |  |
| `complimentary` | no | `0` |

### `kamra.recreation.receipt`

**GET/POST** · roles: `Finance`

A walk-in's or a membership's receipt: the record's number is the
receipt number. An operational receipt, not a tax invoice. `amount` is
the price, `tax` what a walk-in paid on top of it (the tax on services,
and the levy where extras carry one), `rounding` the bill's rounding line,
`total` what was taken.

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |

### `kamra.recreation.report`

**GET/POST** · roles: `Finance`

Attendance, memberships, revenue by facility and by customer type,
and hotel-guest against outside use, for a date range (default: this
month so far).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `from_date` | no | `None` |
| `to_date` | no | `None` |

### `kamra.recreation.membership_ledger`

**GET/POST** · roles: `Finance`

Everything one customer bought and used, oldest first: each
membership (and renewal) with its fee, each visit against it with the
visits left, and what they paid at the desk.

| Param | Required | Default |
| --- | --- | --- |
| `customer` | yes |  |

### `kamra.recreation.therapist_day`

**GET/POST**

Each therapist's day: off or not, working hours, breaks, and their
appointments in time order.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `day` | no | `None` |

### `kamra.recreation.treatment_availability`

**GET/POST**

When a treatment can start on a day: its room is free, and (where
the property has therapists) a therapist who gives it is working, not
on a break and not booked. Each time lists those therapists.

| Param | Required | Default |
| --- | --- | --- |
| `treatment` | yes |  |
| `day` | no | `None` |
| `therapist` | no | `None` |

### `kamra.recreation.corporate_accounts`

**GET/POST** · roles: `Hotel Admin`

Companies a membership can be billed to: on credit and not disabled.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.recreation.add_family_member`

**POST**

Name one more person on a family membership, up to the plan's
people covered. They share its visits.

| Param | Required | Default |
| --- | --- | --- |
| `membership` | yes |  |
| `customer` | yes |  |
| `note` | no | `None` |

### `kamra.recreation.remove_family_member`

**POST**

| Param | Required | Default |
| --- | --- | --- |
| `membership` | yes |  |
| `customer` | yes |  |
| `note` | no | `None` |

### `kamra.recreation.transfer_membership`

**POST** · roles: `Hotel Admin`

Give the membership to another customer at the property, as it is:
same dates, visits used and family members. Manager only; the history
keeps who had it before.

| Param | Required | Default |
| --- | --- | --- |
| `membership` | yes |  |
| `customer` | yes |  |
| `note` | no | `None` |


## Recreation reports (attendance, utilisation, revenue, memberships, visit history)

> Each money line names its receipt or the guest folio it was posted to.

### `kamra.recreation_reports.get_report`

**GET/POST** · permission: `Recreation Visit: report` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `F&B Manager`, `Finance`

One recreation report. `rows` is the table; `lines` (revenue
reports) are the money records behind it; `totals` sums them. Dates
default to this month so far; a year at most.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `report` | yes |  |
| `from_date` | no | `None` |
| `to_date` | no | `None` |
| `facility` | no | `None` |
| `customer` | no | `None` |


## Experiences (tours, excursions, classes: sessions, bookings, the operator report)

> A hotel guest's booking goes on the room bill when they turn up; a walk-in pays into the till.

### `kamra.experiences.schedule`

**GET/POST** · permission: `Experience Booking: read` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `F&B Manager`, `Revenue Manager`, `Finance`, `Kamra Agent`

Sessions from `day` for `days` days (7 for a week), with places
taken and left.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `day` | no | `None` |
| `days` | no | `1` |
| `experience` | no | `None` |

### `kamra.experiences.save_session`

**POST** · permission: `Experience Session: create` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`

Add a session, or change one (`name`). `repeat_days` (0 Monday to 6
Sunday) with `repeat_until` adds the same time on those weekdays up to
that date. A session ends an hour after it starts unless `ends_at` says.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `experience` | yes |  |
| `starts_at` | yes |  |
| `ends_at` | no | `None` |
| `capacity` | no | `None` |
| `guide` | no | `None` |
| `operator` | no | `None` |
| `meeting_point` | no | `None` |
| `note` | no | `None` |
| `name` | no | `None` |
| `status` | no | `None` |
| `repeat_days` | no | `None` |
| `repeat_until` | no | `None` |

### `kamra.experiences.finish_session`

**POST** · permission: `Experience Booking: write` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `F&B Manager`

The session ran: whoever checked in is Completed, the rest No Show
(with the fee, as cancel does).

| Param | Required | Default |
| --- | --- | --- |
| `session` | yes |  |

### `kamra.experiences.book`

**POST** · permission: `Experience Booking: create` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `F&B Manager`

Book a hotel guest (charged to the room when they come) or a walk-in
(`pay_now` takes the money now, by `mode`).

| Param | Required | Default |
| --- | --- | --- |
| `session` | yes |  |
| `adults` | no | `1` |
| `children` | no | `0` |
| `reservation` | no | `None` |
| `who` | no | `None` |
| `phone` | no | `None` |
| `pay_now` | no | `0` |
| `mode` | no | `'Cash'` |

### `kamra.experiences.confirm`

**POST** · permission: `Experience Booking: write` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `F&B Manager`

| Param | Required | Default |
| --- | --- | --- |
| `booking` | yes |  |

### `kamra.experiences.pay`

**POST** · permission: `Experience Booking: write` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `F&B Manager`

A walk-in pays: the booking, or after a late cancellation the fee.

| Param | Required | Default |
| --- | --- | --- |
| `booking` | yes |  |
| `mode` | no | `'Cash'` |

### `kamra.experiences.check_in`

**POST** · permission: `Experience Booking: write` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `F&B Manager`

They came. A hotel guest's booking goes on the room bill now; a
walk-in who has not paid pays now, by `mode`.

| Param | Required | Default |
| --- | --- | --- |
| `booking` | yes |  |
| `mode` | no | `'Cash'` |

### `kamra.experiences.cancel`

**POST** · permission: `Experience Booking: write` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `F&B Manager`

Cancel, free inside the experience's window. Later, or a no-show,
costs its fee percent: on the room bill for a hotel guest, kept from a
walk-in's payment (the rest refunded) or owed by an unpaid walk-in.

| Param | Required | Default |
| --- | --- | --- |
| `booking` | yes |  |
| `no_show` | no | `0` |

### `kamra.experiences.bookings`

**GET/POST** · permission: `Experience Booking: read` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `F&B Manager`, `Revenue Manager`, `Finance`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `day` | no | `None` |
| `days` | no | `1` |
| `status` | no | `None` |
| `session` | no | `None` |

### `kamra.experiences.overview`

**GET/POST** · permission: `Experience Booking: read` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `F&B Manager`, `Revenue Manager`, `Finance`, `Kamra Agent`

Today: sessions, places booked and left, bookings and revenue.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.experiences.report`

**GET/POST** · permission: `Experience Booking: read` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `F&B Manager`, `Revenue Manager`, `Finance`, `Kamra Agent`

Revenue by experience and by operator, and what each operator is
owed after the hotel keeps its commission.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `from_date` | no | `None` |
| `to_date` | no | `None` |


## What's new tour (which tours a staff user has seen)

### `kamra.whats_new.unseen_tours`

**GET/POST**

Of the tour ids the app offers, the ones this user has not seen.

| Param | Required | Default |
| --- | --- | --- |
| `tours` | yes |  |

### `kamra.whats_new.tour_done`

**POST**

Finished or skipped: do not show this tour again, on any device.

| Param | Required | Default |
| --- | --- | --- |
| `tour` | yes |  |


## Migration (CSV import)

### `kamra.migrate.preview_import`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Dry run: how the file's columns map, which date convention was
detected, and every row that would be skipped - nothing is written.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `csv_text` | yes |  |
| `preset` | no | `'auto'` |

### `kamra.migrate.run_import`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Import the file (see _run_import). Migrated stays are not new
business, so they never reach outbound webhook subscribers.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `csv_text` | yes |  |
| `preset` | no | `'auto'` |


## Go-live data (companies, opening balances, reconciliation)

### `kamra.golive.csv_template`

**GET/POST** · permission: `Property: go_live` · default roles: `System Manager`, `Hotel Admin`, `Finance`

The header row of one of Kamra's go-live CSV templates.

| Param | Required | Default |
| --- | --- | --- |
| `kind` | yes |  |

### `kamra.golive.preview_companies`

**POST** · permission: `Property: go_live` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Dry run of the companies file: column mapping, which companies are
new and which already exist (they are updated, never duplicated).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `csv_text` | yes |  |

### `kamra.golive.run_companies`

**POST** · permission: `Property: go_live` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Create or update each company (an upsert, so a re-run changes
nothing) and, for a company on credit, its city ledger account at this
property with the credit limit.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `csv_text` | yes |  |

### `kamra.golive.preview_opening`

**POST** · permission: `Property: go_live` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Dry run of the opening-balance file: what each row matched, totals
per category, what is already posted (a re-run skips it) and every row
that can't be posted. Nothing is written.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `csv_text` | yes |  |

### `kamra.golive.run_opening`

**POST** · permission: `Property: go_live` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Post the opening balances. Each item is posted once: a re-run of the
same file finds it in Kamra and skips it (and says so). Company bills
go in before company credits, so a credit settles the oldest bill.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `csv_text` | yes |  |

### `kamra.golive.reconcile`

**POST** · permission: `Property: go_live` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Counts and totals in each go-live file against what is now in Kamra,
per category. `ready` is true only when every category matches and no
row of any file was left out - the gate before the hotel goes live.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `opening_csv` | no | `None` |
| `companies_csv` | no | `None` |
| `bookings_csv` | no | `None` |

### `kamra.golive.preview_rooms`

**POST** · roles: `Hotel Admin`

Dry run of the rooms file: which rooms are new, which already exist
(their type, floor and notes are updated, never duplicated).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `csv_text` | yes |  |

### `kamra.golive.run_rooms`

**POST** · roles: `Hotel Admin`

Create the file's rooms and update the ones that exist. Rows with a
problem are skipped and listed; the rest go in.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `csv_text` | yes |  |


## Inventory & recipes

### `kamra.inventory.ingredients`

**GET/POST** · permission: `Ingredient: view_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `F&B Manager`

The ingredient master - the picker behind the recipe editor. A made one
without a cost also names what in it still needs one (`missing`).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `active_only` | no | `1` |

### `kamra.inventory.menu_recipe`

**GET/POST** · permission: `Menu Item: view_recipes` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`

One dish's recipe, with each line's unit and what the dish's own outlet
has on hand right now - so the editor can say "you have 0.4 kg left". The
menu price and each ingredient's cost come with it only for people who can
see stock.

| Param | Required | Default |
| --- | --- | --- |
| `menu_item` | yes |  |

### `kamra.inventory.recipe_overview`

**GET/POST** · permission: `Ingredient: view_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `F&B Manager`

Every dish and whether it has a recipe yet. Dishes without one are not
a problem to be nagged about - most menus will only ever cost their big
movers - but you cannot decide that without seeing the list.

A dish with a recipe also says what one portion costs today and what is
left of its price; `uncosted` names the ingredients that stop that.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.inventory.save_recipe`

**POST** · permission: `Menu Item: edit_menu` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

Replace a dish's recipe wholesale. An empty list is valid and means
"this dish never touches inventory" - the optional in the requirement.

| Param | Required | Default |
| --- | --- | --- |
| `menu_item` | yes |  |
| `rows` | yes |  |

### `kamra.inventory.track_item_stock`

**POST** · permission: `Menu Item: edit_menu` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

Give a menu item its own stock: a stock item (a new one, or one that
exists, such as the same bottle sold at another outlet) behind a fixed
recipe of one. Receiving, counting, cost and reports then work on it as on
any ingredient. A dish already made of 1 x an ingredient can adopt it.

| Param | Required | Default |
| --- | --- | --- |
| `menu_item` | yes |  |
| `ingredient` | no | `None` |
| `ingredient_name` | no | `None` |
| `uom` | no | `None` |
| `cost_per_unit` | no | `None` |
| `buy_uom` | no | `None` |
| `buy_size` | no | `None` |

### `kamra.inventory.untrack_item_stock`

**POST** · permission: `Menu Item: edit_menu` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

Stop tracking: selling the item takes no stock from now on. The stock
item and its history stay.

| Param | Required | Default |
| --- | --- | --- |
| `menu_item` | yes |  |

### `kamra.inventory.save_ingredient`

**POST** · permission: `Ingredient: manage_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

Create or update one ingredient. A cost or buying unit that isn't sent is
left as it is: the cost follows deliveries, and editing something else must
not put an old figure back.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `ingredient_name` | yes |  |
| `uom` | yes |  |
| `category` | no | `None` |
| `cost_per_unit` | no | `None` |
| `gst_rate` | no | `None` |
| `is_active` | no | `1` |
| `name` | no | `None` |
| `buy_uom` | no | `None` |
| `buy_size` | no | `None` |

### `kamra.inventory.delete_ingredient`

**POST** · permission: `Ingredient: manage_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

Refuse if it is on a recipe or has history - deleting it would orphan a
recipe or punch a hole in the ledger. Deactivate instead.

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |

### `kamra.inventory.entry_limit`

**GET/POST** · permission: `Ingredient: manage_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

What the date fields of the stock screens allow: `earliest` is the first
day an entry may be dated, or null when there is no limit.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.inventory.receive_stock`

**POST** · permission: `Ingredient: manage_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

Goods in. rows = [{ingredient, qty, cost_per_unit?, note?, uom?,
in_buying_unit?, buy_uom?, buy_size?}]. qty and cost_per_unit are in the
unit chosen: the stock unit, or the buying unit with in_buying_unit
(buy_size changes the pack size for this delivery only; uom and buy_uom are
the units the screen showed, and a row is refused if either has changed
since). One batch_id ties the delivery together, which is why
this needs no Stock Receipt doctype: a receipt is just its ledger rows plus
a supplier and an invoice number. posted_at dates a delivery that happened
earlier; it is costed with the stock and cost as they are now.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `outlet` | yes |  |
| `rows` | yes |  |
| `supplier` | no | `None` |
| `invoice_no` | no | `None` |
| `posted_at` | no | `None` |

### `kamra.inventory.adjust_stock`

**POST** · permission: `Ingredient: manage_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

The stock take, and the escape hatch for everything this module cannot
know. rows = [{ingredient, counted_qty}] - COUNTS, not deltas, exactly
like laundry's return_items: a human reports what is physically on the
shelf and the system works out its own error.

The note is required on purpose. A write-off with no reason is precisely
the silence this module exists to remove - the same call laundry's
shortage guard makes when it refuses to deliver a short bag unexplained.

Every count is recorded, a count with no difference too: it fixes what was
on the shelf at that moment against anything dated earlier. posted_at says
when the shelf was counted; the difference is against that moment.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `outlet` | yes |  |
| `rows` | yes |  |
| `note` | yes |  |
| `posted_at` | no | `None` |

### `kamra.inventory.record_wastage`

**POST** · permission: `Ingredient: manage_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

Stock destroyed OUTSIDE a sale: a crate of tomatoes rots, a bottle
breaks. No POS line exists, so only a real ledger row can say it happened.

Note what this is NOT for: food that was cooked and then voided. That
already left the shelf at fire and already has its Consumed row - writing
a Wastage row too would deduct it twice. Use wastage_report() for those.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `outlet` | yes |  |
| `ingredient` | yes |  |
| `qty` | yes |  |
| `reason_note` | yes |  |
| `posted_at` | no | `None` |

### `kamra.inventory.produce`

**POST** · permission: `Ingredient: manage_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

Record a batch made at an outlet: the made ingredient goes into stock and,
in the recipe's proportion, what it is made from comes out (3 decimals). Too
little of something goes below zero, as everywhere. The new stock's row is
costed at what this batch used, each other row at that ingredient's cost now.
One batch_id, so a cancel takes back the whole batch.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `outlet` | yes |  |
| `ingredient` | yes |  |
| `qty` | yes |  |
| `posted_at` | no | `None` |
| `note` | no | `None` |

### `kamra.inventory.cancel_stock_entry`

**POST** · permission: `Ingredient: cancel_stock` · default roles: `System Manager`, `Hotel Admin`

Take back a delivery, a stock take or a wastage entry. `entry` is any
line of it: a delivery or a stock take goes as a whole. The lines stay in
history, marked cancelled, moving nothing on their date, and later
balances and stock takes are worked again. A cancelled delivery's price is
taken out of the cost only while that is safe; `cost_unchanged` names the
ingredients to check by hand.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `entry` | yes |  |
| `reason` | yes |  |

### `kamra.inventory.stock_list`

**GET/POST** · permission: `Ingredient: view_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `F&B Manager`

Everything this outlet holds. Stock is per outlet, so there is no such
thing as a merged total across outlets and this never offers one.

include_unstocked adds the active ingredients this outlet has never moved,
at zero and marked stocked = 0, for the receipt, count and wastage pickers:
a balance row only appears with the first movement, so without them a new
ingredient could never get one.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `outlet` | yes |  |
| `status` | no | `None` |
| `include_unstocked` | no | `0` |

### `kamra.inventory.ingredient_ledger`

**GET/POST** · permission: `Ingredient: view_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `F&B Manager`

Where did my paneer go? Newest first by when it happened, each row
carrying the balance it produced, so the history explains the number on the
shelf. Cancelled lines stay, saying who took them back and why;
batch_ingredients names everything in the line's entry.

purchases_only lists the deliveries alone, from every outlet of the
property (an ingredient has one cost), with their own limit: kitchen usage
would otherwise push them off the end.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `outlet` | yes |  |
| `ingredient` | yes |  |
| `limit` | no | `50` |
| `purchases_only` | no | `0` |
| `from_date` | no | `None` |
| `to_date` | no | `None` |

### `kamra.inventory.stock_summary`

**GET/POST** · permission: `Ingredient: view_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `F&B Manager`

For a period: what each ingredient started with, what came in and went
out by kind, and what was left - per outlet, never a merged total. Days are
the calendar days entries are dated, so a back-dated entry changes its past
period. A row shows with stock at the start or a standing movement in the
period; cancelled lines move nothing. low_only keeps what is at or below
its low-stock level now.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `from_date` | yes |  |
| `to_date` | yes |  |
| `outlet` | no | `None` |
| `search` | no | `None` |
| `low_only` | no | `0` |

### `kamra.inventory.stock_at`

**GET/POST** · permission: `Ingredient: view_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `F&B Manager`

What the outlet's shelf held at a moment, per ingredient: today's figure
less everything dated after it. The stock take screen compares against
this when the count is dated in the past.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `outlet` | yes |  |
| `at` | yes |  |

### `kamra.inventory.low_stock`

**GET/POST** · permission: `Ingredient: view_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `F&B Manager`

Everything at or under par, out, or negative - and, for each, the
dishes that use it. That last part is what makes the flag actionable:
"Paneer is out" means nothing until you know it takes Paneer Tikka with
it. We flag and offer; a human decides. Nothing is ever auto-86'd.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `outlet` | no | `None` |

### `kamra.inventory.wastage_report`

**GET/POST** · permission: `Ingredient: view_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `F&B Manager`

Food that was cooked and then binned: lines voided after they fired.

Derived, deliberately. The stock already left at the fire and the Consumed
row is the truth - a second Wastage row would deduct it twice, and a
compensating pair would churn the ledger without changing a balance. This
only asks which of those consumptions turned out to be waste, and what
they cost. reason="Wastage" in the ledger stays reserved for stock
destroyed outside a sale, so SUM(qty_change) always equals reality.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `outlet` | no | `None` |
| `days` | no | `30` |

### `kamra.inventory.set_menu_availability`

**POST** · permission: `Menu Item: edit_menu` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

86 a dish, or put it back. This is the ONLY thing that ever pulls an
item off the menu for stock reasons, and a human has to press it.

Nothing auto-86s on a zero balance, deliberately: the count is the least
trustworthy number in the building (see this module's docstring), and a
stale one would silently hide a dish the kitchen can actually cook. The
screen flags what is out and offers the button; the decision stays with
someone who can walk over and look at the shelf.

| Param | Required | Default |
| --- | --- | --- |
| `menu_item` | yes |  |
| `available` | yes |  |

### `kamra.inventory.set_par_level`

**POST** · permission: `Ingredient: manage_stock` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

Where LOW starts for this ingredient at this outlet. Zero = no par.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `outlet` | yes |  |
| `ingredient` | yes |  |
| `par_level` | yes |  |


## Menu bulk import

### `kamra.menu_import.preview_menu_import`

**POST** · permission: `Menu Item: edit_menu` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

Dry run: how the columns map, what would be created vs updated, and
every row that would be skipped. Nothing is written.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `csv_text` | yes |  |
| `outlet` | no | `None` |

### `kamra.menu_import.run_menu_import`

**POST** · permission: `Menu Item: edit_menu` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

Import the file. Upserts by (property, outlet, item_name): a dish
already on that outlet's menu is updated (price/flags), never duplicated.
One bad row never aborts the batch.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `csv_text` | yes |  |
| `outlet` | no | `None` |
| `update_existing` | no | `1` |

### `kamra.menu_import.menu_template`

**GET/POST** · permission: `Menu Item: edit_menu` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `F&B Manager`

The CSV headers + one sample row, so the file starts out right.


## Guest ID documents


## Central reservations (chain)

### `kamra.crs.crs_search`

**GET/POST** · permission: `Reservation: plan_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

Find a room across the chain: for every property the user can access,
the room types with space for these dates and their all-in rate.

| Param | Required | Default |
| --- | --- | --- |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `adults` | no | `2` |
| `children` | no | `0` |

### `kamra.crs.quote_itinerary`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Price a multi-property trip before booking it: each leg priced by
get_quote (the same engine create_booking uses), rooms free per leg,
and the combined total. legs: [{property, room_type, check_in_date,
check_out_date, adults?, children?, meal_plan?, rate_plan?}].

| Param | Required | Default |
| --- | --- | --- |
| `legs` | yes |  |
| `adults` | no | `2` |
| `children` | no | `0` |
| `company` | no | `None` |

### `kamra.crs.create_itinerary`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Book a trip across properties in one go: one reservation per leg
(each a normal booking at its own property, with its own folio) under
one itinerary reference. All legs book or none do. Quote first with
quote_itinerary. Take one advance for the trip with record_trip_advance,
or per leg with record_advance.

| Param | Required | Default |
| --- | --- | --- |
| `legs` | yes |  |
| `guest_name` | no | `None` |
| `phone` | no | `None` |
| `guest` | no | `None` |
| `adults` | no | `2` |
| `children` | no | `0` |
| `company` | no | `None` |
| `travel_agent` | no | `None` |
| `booked_by_name` | no | `None` |
| `booked_by_phone` | no | `None` |
| `notes` | no | `None` |
| `idempotency_key` | no | `None` |

### `kamra.crs.add_itinerary_leg`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Add one more stay to an existing trip. It can't overlap a live leg.

| Param | Required | Default |
| --- | --- | --- |
| `itinerary` | yes |  |
| `property` | yes |  |
| `room_type` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `adults` | no | `2` |
| `children` | no | `0` |
| `meal_plan` | no | `None` |
| `rate_plan` | no | `None` |

### `kamra.crs.get_itinerary`

**GET/POST** · permission: `Itinerary: view_trips` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

A trip with its legs in date order: each leg's property, dates,
status, price, advance paid and deposit still due, plus the combined
total (live legs) - what the combined confirmation prints.

| Param | Required | Default |
| --- | --- | --- |
| `itinerary` | yes |  |

### `kamra.crs.list_itineraries`

**GET/POST** · permission: `Itinerary: view_trips` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Recent trips the user can work with (every leg at a property they
may access), newest first, with their legs and status.

| Param | Required | Default |
| --- | --- | --- |
| `search` | no | `None` |
| `limit` | no | `50` |

### `kamra.crs.cancel_itinerary_preview`

**GET/POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

What cancelling the whole trip would cost now: each leg's own
cancellation_preview (its property's policy) and the total fee. Legs
already checked in or finished can't be cancelled and are listed apart.

| Param | Required | Default |
| --- | --- | --- |
| `itinerary` | yes |  |

### `kamra.crs.cancel_itinerary`

**POST** · permission: `Reservation: handle_stays` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Cancel every confirmed leg of a trip, each through cancel_reservation
so its own property's policy and fee apply (waive_fee=1 waives them all,
logged per leg). All legs cancel or none do. To cancel one leg, call
cancel_reservation on it.

| Param | Required | Default |
| --- | --- | --- |
| `itinerary` | yes |  |
| `reason` | no | `'Guest request'` |
| `note` | no | `None` |
| `waive_fee` | no | `0` |

### `kamra.crs.trip_advance_preview`

**GET/POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

How one advance for the whole trip would be split across its legs,
before taking it: each leg's advance % and amount still due, and its
share. Without an amount, the trip's advance still due. Show this to
the guest or staff, then call record_trip_advance with the same amount.

| Param | Required | Default |
| --- | --- | --- |
| `itinerary` | yes |  |
| `amount` | no | `None` |

### `kamra.crs.record_trip_advance`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Take one advance for the whole trip. The payment is split as
trip_advance_preview shows and each share is recorded through
record_advance on its leg, so every hotel's folio, till and books get
their own part (refunds and cancellation then follow that leg's own
policy). All shares post or none do. A retry with the same
idempotency_key returns the trip without posting again.

| Param | Required | Default |
| --- | --- | --- |
| `itinerary` | yes |  |
| `amount` | yes |  |
| `mode` | no | `'Cash'` |
| `reference` | no | `None` |
| `pin` | no | `None` |
| `idempotency_key` | no | `None` |


## Channel manager (mapping, ARI push, rate parity, content push)

> Rate parity and content push work where the provider has an API for them (Channex); the others answer supported: false.

### `kamra.channel_manager.sync_issues`

**GET/POST** · permission: `Channel Manager Connection: view_channels` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Front Desk`, `Kamra Agent`

Read-only: per connection, what did not reach the channel manager
(errors) and what went out only in part, is still retrying or is paused
(warnings), over the last `days` days (1-30). Errors: a failed last push,
outbox rows that gave up, the connection's Error Log titles. Warnings: no
room mappings, changes the provider rejected in part, rows waiting to
retry, kinds paused by the provider's rate limit.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `days` | no | `7` |

### `kamra.channel_manager.push_ari`

**GET/POST** · permission: `Channel Manager Connection: sync_channels` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Kamra Agent`

Push availability + rates for one connection, now. A connection whose
adapter takes changes (Channex) queues a full sync on its outbox instead:
one call per kind, through the same cap and retries (kamra.channel_ari).

| Param | Required | Default |
| --- | --- | --- |
| `connection` | yes |  |
| `days` | no | `None` |

### `kamra.channel_manager.webhook` <Badge type='tip' text='public' />

**POST**

One URL per connection:
/api/method/kamra.channel_manager.webhook?connection=CMC-00001
Authenticated by the connection's webhook secret, in the X-Webhook-Secret
header only: a secret in the URL or body ends up in access logs.

| Param | Required | Default |
| --- | --- | --- |
| `connection` | no | `None` |

### `kamra.channel_manager.import_room_mappings`

**GET/POST** · permission: `Channel Manager Connection: sync_channels` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Kamra Agent`

Property mapping, done once: pull the provider's room + rate-plan codes
(via the adapter's fetch_property_details) and map them onto this
property's room types.

Auto-matches a provider room to a Kamra Room Type by code or name, then
creates/updates a Channel Room Mapping (external_room_id = provider room id,
external_rate_id = the room's first rate plan). Anything it can't place is
returned under `unmatched` so you can map it by hand. Pass dry_run=1 to
preview without writing.

A provider that prices each rate plan (details["per_rate_plan"], Channex)
gets one mapping per provider rate plan instead, matched to a Kamra Rate
Plan by code or name; the one plan of a room left unmatched sells the
room type's base price. `warnings` lists what to check by hand: currency,
time zone, room counts, per-person plans and fixed-amount plans.

| Param | Required | Default |
| --- | --- | --- |
| `connection` | yes |  |
| `dry_run` | no | `0` |

### `kamra.channel_manager.connection_status`

**GET/POST** · permission: `Channel Manager Connection: view_channels` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Front Desk`, `Kamra Agent`

The sync-health card: connections, mappings, last push.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.channel_manager.rate_parity`

**GET/POST** · permission: `Channel Manager Connection: view_channels` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Front Desk`, `Kamra Agent`

Rate parity: the rate the channel manager holds for each mapped rate
plan and day (what it sends on to the OTAs) against the rate Kamra last
sent it (Channel ARI State). A break is a day whose two rates differ, or
that Kamra sent and the channel manager does not have. Days Kamra sent no
rate for (stop-sell, never sent) are not compared. `days` defaults to 30,
at most 90, from `date_from` (default today).

{"supported": False, "detail"} when the provider gives no way to read
the rates back.

| Param | Required | Default |
| --- | --- | --- |
| `connection` | yes |  |
| `date_from` | no | `None` |
| `days` | no | `None` |

### `kamra.channel_manager.push_content`

**GET/POST** · permission: `Channel Manager Connection: sync_channels` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Kamra Agent`

Send the property's and each mapped room type's description, photos
and amenities to the channel manager, and report per item what it
accepted: {"supported", "report": [{target, item, status: accepted |
rejected, detail}], "accepted", "rejected"}. Photos stored as private
files are left out (the channel manager cannot fetch them) and reported.
A provider without a content API answers supported False.

| Param | Required | Default |
| --- | --- | --- |
| `connection` | yes |  |


## AI guest booking (guest.booking scope)

> Only a service account with the guest.booking scope may call these; it sees only the bookings it made.

### `kamra.guest_booking.search`

**GET/POST**

Room types free for the stay, each with the real quoted total per
meal plan and what is due now under the property's payment policy.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `adults` | no | `2` |
| `children` | no | `0` |
| `child_ages` | no | `None` |
| `voucher_code` | no | `None` |

### `kamra.guest_booking.hold`

**POST**

Book the stay for the guest. Pay-at-hotel properties confirm it at
once; with an advance due it is held (Pending Payment) until
hold_expires_on - send the payment link before then.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room_type` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `guest_name` | yes |  |
| `phone` | yes |  |
| `email` | no | `''` |
| `adults` | no | `2` |
| `children` | no | `0` |
| `child_ages` | no | `None` |
| `meal_plan` | no | `''` |
| `special_requests` | no | `''` |
| `voucher_code` | no | `''` |
| `idempotency_key` | no | `''` |

### `kamra.guest_booking.payment_link`

**POST**

A payment link for the advance still due on this booking.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.guest_booking.confirm`

**POST**

Confirm the booking - only once the property's policy is met: the
advance is paid, or nothing was due now. Never on the model's say-so.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.guest_booking.status`

**GET/POST**

Where a booking this connection made stands.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |


## Guest reviews and channel messages (through the channel manager)

> Channex only today. A review reply is drafted by draft_review_reply and sent only by send_review_reply, which the Kamra Agent may not call.

### `kamra.guest_inbox.inbox_support`

**GET/POST** · permission: `OTA Message: read` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Per channel-manager connection: whether its reviews and messages reach
Kamra, and the last error reading them (a 403 from Channex means the
Messages & Reviews app is not on the property).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.guest_inbox.reviews`

**GET/POST** · permission: `Guest Review: read` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

The property's guest reviews, newest first: source, score (out of 10),
text, the linked stay, the reply status, the draft and the reply sent.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `reply_status` | no | `None` |
| `reservation` | no | `None` |
| `limit` | no | `100` |

### `kamra.guest_inbox.draft_review_reply`

**POST** · permission: `Guest Review: write` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

Make (or remake) the reply draft in a style: formal, friendly or
casual. Saved on the review for staff to edit; nothing is sent.

| Param | Required | Default |
| --- | --- | --- |
| `review` | yes |  |
| `style` | no | `'friendly'` |

### `kamra.guest_inbox.save_review_draft`

**POST** · permission: `Guest Review: write` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

Keep staff's edits to the draft without sending it.

| Param | Required | Default |
| --- | --- | --- |
| `review` | yes |  |
| `text` | yes |  |

### `kamra.guest_inbox.send_review_reply`

**POST** · permission: `Guest Review: write` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

Staff approve the reply and send it: `text` is the reply as they
approved it (the edited draft). It goes back through the channel
manager. The Kamra Agent may draft but never send.

| Param | Required | Default |
| --- | --- | --- |
| `review` | yes |  |
| `text` | yes |  |

### `kamra.guest_inbox.message_threads`

**GET/POST** · permission: `OTA Message: read` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

One row per stay with channel messages: guest, channel, the last
message and when. Messages not yet linked to a stay are grouped by thread.
all_properties=1 lists every property the user may see.

| Param | Required | Default |
| --- | --- | --- |
| `property` | no | `None` |
| `all_properties` | no | `0` |

### `kamra.guest_inbox.conversation`

**GET/POST** · permission: `OTA Message: read` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

The conversation row of a stay, also before anyone has written; None
when the stay has no channel to write to.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.guest_inbox.reservation_messages`

**GET/POST** · permission: `OTA Message: read` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

A stay's channel messages, oldest first (or one unlinked thread's).
`attachments` is how many files a message has (message_attachment reads
them); `details` is what an enquiry asks for (dates, guests, payout); a
message whose sender is `system` comes from the site, not from a person.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | no | `None` |
| `thread_id` | no | `None` |
| `property` | no | `None` |

### `kamra.guest_inbox.message_attachment`

**GET/POST** · permission: `OTA Message: read` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

One file of a channel message (n counts from 0), read from the channel
manager when it is opened. Kamra keeps the link, not a copy.

| Param | Required | Default |
| --- | --- | --- |
| `message` | yes |  |
| `n` | no | `0` |

### `kamra.guest_inbox.send_reservation_message`

**POST** · permission: `OTA Message: write` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Send a message to the guest through the channel the booking came
from (its thread, or the booking when the guest has not written yet).

| Param | Required | Default |
| --- | --- | --- |
| `text` | yes |  |
| `reservation` | no | `None` |
| `thread_id` | no | `None` |
| `property` | no | `None` |


## Guest email inbox (the property's own mailbox)

> A hotel admin connects the mailbox (mailbox, save_mailbox, test_mailbox, disconnect_mailbox); the password is never returned. Emails are read and answered with the guest inbox rights.

### `kamra.guest_email.mailbox`

**GET/POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

The property's guest mailbox: address, servers, on/off, when mail last
came in and the last fetch error. The password is never returned.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.guest_email.save_mailbox`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Connect (or change) the property's guest mailbox. Frappe tests the IMAP
and SMTP login on save and refuses one that fails. A blank password keeps
the stored one; SMTP host blank means the IMAP host.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `email_id` | yes |  |
| `imap_host` | yes |  |
| `password` | no | `None` |
| `imap_port` | no | `993` |
| `imap_ssl` | no | `1` |
| `smtp_host` | no | `None` |
| `smtp_port` | no | `587` |
| `enabled` | no | `1` |

### `kamra.guest_email.test_mailbox`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Log in to the mailbox's IMAP and SMTP servers now: ok, or the error.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.guest_email.disconnect_mailbox`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Stop reading the mailbox for this property. The Email Account is kept
(with incoming off), since it may also send other mail; emails already
in Kamra stay.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.guest_email.email_threads`

**GET/POST** · permission: `OTA Message: read` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

One row per stay (or per unknown sender) with guest email in the
property's mailbox: guest, subject, the last email as text, and when.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.guest_email.email_messages`

**GET/POST** · permission: `OTA Message: read` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

A conversation's emails, oldest first, as plain text.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `reservation` | no | `None` |
| `address` | no | `None` |

### `kamra.guest_email.send_email_reply`

**POST** · permission: `OTA Message: write` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Reply to the guest from the property's mailbox. Recorded as a sent
Communication on the stay (or the address's thread).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `text` | yes |  |
| `reservation` | no | `None` |
| `address` | no | `None` |


## Dashboards

### `kamra.dashboards.property_dashboard`

**GET/POST** · permission: `Property: view_dashboard` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`, `Kamra Agent`, `Night Auditor`

Everything one hotel's dashboard needs, by department. The year on
year comparison is heavy, so only the Dashboard screen asks for it.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `date` | no | `None` |
| `with_comparison` | no | `0` |

### `kamra.dashboards.portfolio_dashboard`

**GET/POST** · permission: `Property: view_performance` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Revenue Manager`, `Kamra Agent`

The chain's central view: headline metrics rolled up across every
property the signed-in user may access, plus a per-property table.

| Param | Required | Default |
| --- | --- | --- |
| `date` | no | `None` |

### `kamra.dashboards.owner_snapshot`

**GET/POST** · permission: `Property: view_flash` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Revenue Manager`, `Kamra Agent`, `Night Auditor`

The owner's phone view of one hotel: the flash for a day (or
from_date..date), what guests and companies still owe (as of now), and
the last few night audits. Read only; the same figures as the flash and
the ledgers. `period` (today, yesterday, month) counts from the
property's business date, never the phone's clock.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `date` | no | `None` |
| `from_date` | no | `None` |
| `period` | no | `None` |

### `kamra.dashboards.status_wall`

**GET/POST** · permission: `Room: view_board` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Housekeeping Supervisor`

The hotel status wall: one read-only screen for a TV in the back
office, the whole hotel at a glance the way the kitchen display is for
food. Room states, today's movement, open housekeeping tasks, guest
requests, work orders, food still cooking, what is late and what was
done today.

Open to whoever may see the housekeeping board. Requests and work orders
are only filled in for roles that handle Service Tickets, and food only
for roles that take POS orders; for anyone else those keys are None, so
the wall shows only what the person could already open. Reads only.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.dashboards.portfolio_performance`

**GET/POST** · permission: `Property: view_performance` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Revenue Manager`, `Kamra Agent`

Occupancy, ADR, RevPAR and room revenue for each property the user
may access and for the group, from_date..to_date (default month to
date), each against the same dates a year earlier. Posted room nights
and room revenue, as range_stats counts them for one hotel.

| Param | Required | Default |
| --- | --- | --- |
| `from_date` | no | `None` |
| `to_date` | no | `None` |


## Reports

### `kamra.reports.void_allowance_report`

**GET/POST** · permission: `Folio: audit_voids` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Audit trail of every void, allowance (with the manager who approved
it, when one had to) and invoice cancellation on a property, plus
allowances a manager rejected: who reversed what, when, and why. The compliance answer to
"show me every write-off" - read straight from the action log, so it
cannot drift from what actually happened.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `from_date` | no | `None` |
| `to_date` | no | `None` |

### `kamra.reports.manager_flash`

**GET/POST** · permission: `Property: view_flash` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Revenue Manager`, `Kamra Agent`, `Night Auditor`

The daily flash: yesterday's performance, month to date, today's
movement, collections by mode, and the 7-day outlook. With from_date,
the day figures, trend, movement and collections cover from_date..date.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `date` | no | `None` |
| `from_date` | no | `None` |

### `kamra.reports.business_date`

**GET/POST** · roles: `Front Desk`, `Finance`, `Revenue Manager`, `Night Auditor`, `Housekeeping`, `Kamra Agent`

The property's open business date (the day the night audit closes
next) and the calendar date, so a connected app dates what it posts.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.reports.kpi_snapshots`

**GET/POST** · roles: `Finance`, `Revenue Manager`, `Night Auditor`, `Kamra Agent`

The daily KPI snapshots of closed business dates from_date..to_date
(both included, at most 366 days), oldest first. A date with no
snapshot (not closed yet, or closed before snapshots existed) is
absent, never estimated.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `from_date` | yes |  |
| `to_date` | no | `None` |

### `kamra.reports.budget_vs_actual`

**GET/POST** · permission: `Property: view_performance` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Revenue Manager`, `Kamra Agent`

Monthly target vs actual: room revenue, occupancy %, ADR, RevPAR - with
variance. period is 'YYYY-MM' (defaults to the current month).

"Actual" is posted money: Room charges on folios, dated inside the month.
A room night reaches a folio when End of Day (night audit) posts it, so a
stay in-house tonight counts once its night is audited - not before.
Occupancy and RevPAR divide by the room nights elapsed so far (to the
business date), not the whole month, so a month-to-date figure compares
with a monthly occupancy target. `on_books_nights` / `unposted_nights`
say how many sold nights in the same window are still waiting for End
of Day, so a zero is explained rather than mysterious.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `period` | no | `None` |

### `kamra.reports.save_budget`

**POST** · permission: `Revenue Budget: set_budget` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Finance`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `period` | yes |  |
| `room_revenue_target` | no | `0` |
| `occupancy_target` | no | `0` |
| `adr_target` | no | `0` |
| `revpar_target` | no | `0` |

### `kamra.reports.contribution`

**GET/POST** · permission: `Property: view_performance` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Revenue Manager`, `Kamra Agent`

Who brings the business: revenue + room nights + share + the
commission paid for it (travel agent or OTA), grouped by booking source,
company, travel agent or OTA channel.
by = source | company | travel_agent | channel.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `from_date` | yes |  |
| `to_date` | yes |  |
| `by` | no | `'source'` |

### `kamra.reports.sla_report`

**GET/POST** · permission: `Service Ticket: handle_requests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Operations SLA health from Service Tickets over a window: overall
resolution and breach rates, a breakdown by category and by priority,
and the currently-overdue queue aged by how long it's past its due time.

Time-to-resolve is measured creation -> resolved_on; a ticket counts as
breached if it was resolved after due_by, or is still open past due_by.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `from_date` | yes |  |
| `to_date` | yes |  |

### `kamra.reports.booking_link_sources`

**GET/POST** · roles: `Revenue Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Bookings made from booking links, per source tag (#560): how many,
room nights and booked value, by the date the booking was made
(default: the last 90 days). Cancelled bookings are left out.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `from_date` | no | `None` |
| `to_date` | no | `None` |

### `kamra.reports.pickup`

**GET/POST** · permission: `Property: view_performance` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Revenue Manager`, `Kamra Agent`

Pickup: room nights and revenue (before tax) booked in the last 1, 7
and 30 days for stay dates from as_of on, next to the same point a year
earlier. `last_year` is None when the property has no booking that old.
Bookings since cancelled are left out.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `as_of` | no | `None` |

### `kamra.reports.booking_window`

**GET/POST** · permission: `Property: view_performance` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Revenue Manager`, `Kamra Agent`

How far ahead guests book: stays arriving from_date..to_date (default
the last 90 days), grouped by the days between booking and arrival.
Cancelled bookings and no-shows are left out.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `from_date` | no | `None` |
| `to_date` | no | `None` |


## Night audit report (day, MTD, YTD)

> Read only. Food and beverage come from the restaurant bills; the year starts where the country pack says.

### `kamra.audit_report.night_audit_report`

**GET/POST** · permission: `Property: view_flash` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Revenue Manager`, `Kamra Agent`, `Night Auditor`

The night audit report for a business date (default: the last one
closed): rooms, food and beverage separately, each outlet, banquets,
meal plans and minibar, other income, for the day, month to date and
year to date, plus each ledger's balance brought and carried forward.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `date` | no | `None` |


## Custom reports (builder, save, email)

> Whitelisted datasets only - no Desk Query Reports or free SQL. Saved definitions live on Kamra Custom Report; staff use Finance → Reports.

### `kamra.custom_reports.list_report_datasets`

**GET/POST** · permission: `Kamra Custom Report: run_reports` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`, `Kamra Agent`, `Night Auditor`, `F&B Manager`

Whitelisted datasets the current user may run on this property.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.custom_reports.list_report_packs`

**GET/POST** · permission: `Kamra Custom Report: run_reports` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`, `Kamra Agent`, `Night Auditor`, `F&B Manager`

Department packs with the sections this user may run here.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.custom_reports.run_report_pack`

**GET/POST** · permission: `Kamra Custom Report: run_reports` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`, `Kamra Agent`, `Night Auditor`, `F&B Manager`

Run a department pack (id from list_report_packs) for a date range.
format=json (sections of rows) or html (one printable page).
compare=1 (default) adds this-vs-previous totals on each section.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `pack` | yes |  |
| `from_date` | no | `None` |
| `to_date` | no | `None` |
| `format` | no | `'json'` |
| `lang` | no | `'en'` |
| `compare` | no | `1` |

### `kamra.custom_reports.list_custom_reports`

**GET/POST** · permission: `Kamra Custom Report: run_reports` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`, `Kamra Agent`, `Night Auditor`, `F&B Manager`

Saved reports visible to this user on the property.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.custom_reports.get_custom_report`

**GET/POST** · permission: `Kamra Custom Report: run_reports` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`, `Kamra Agent`, `Night Auditor`, `F&B Manager`

Full saved definition for the builder.

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |
| `property` | no | `None` |

### `kamra.custom_reports.save_custom_report`

**POST** · permission: `Kamra Custom Report: run_reports` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`, `Kamra Agent`, `Night Auditor`, `F&B Manager`

Create or update a saved custom report definition. lang (en, es, ar)
is the language its scheduled emails go out in.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `title` | yes |  |
| `dataset` | yes |  |
| `columns` | no | `None` |
| `filters` | no | `None` |
| `group_by` | no | `None` |
| `sort` | no | `None` |
| `is_shared` | no | `0` |
| `schedule_frequency` | no | `'Off'` |
| `schedule_time` | no | `'07:00'` |
| `schedule_weekday` | no | `'Mon'` |
| `recipients` | no | `''` |
| `name` | no | `None` |
| `lang` | no | `None` |

### `kamra.custom_reports.delete_custom_report`

**POST** · permission: `Kamra Custom Report: run_reports` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`, `Kamra Agent`, `Night Auditor`, `F&B Manager`

Delete a saved report the user can edit.

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |
| `property` | no | `None` |

### `kamra.custom_reports.run_custom_report`

**GET/POST** · permission: `Kamra Custom Report: run_reports` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`, `Kamra Agent`, `Night Auditor`, `F&B Manager`

Run a saved report or an ad-hoc definition. format=json|csv|html.
compare=1 adds this-vs-previous totals for number columns.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `dataset` | no | `None` |
| `from_date` | no | `None` |
| `to_date` | no | `None` |
| `columns` | no | `None` |
| `filters` | no | `None` |
| `group_by` | no | `None` |
| `sort` | no | `None` |
| `name` | no | `None` |
| `format` | no | `'json'` |
| `lang` | no | `'en'` |
| `compare` | no | `0` |

### `kamra.custom_reports.email_custom_report`

**POST** · permission: `Kamra Custom Report: run_reports` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`, `Kamra Agent`, `Night Auditor`, `F&B Manager`

Run a report and email it (CSV or HTML attachment).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `recipients` | yes |  |
| `name` | no | `None` |
| `dataset` | no | `None` |
| `from_date` | no | `None` |
| `to_date` | no | `None` |
| `columns` | no | `None` |
| `filters` | no | `None` |
| `group_by` | no | `None` |
| `sort` | no | `None` |
| `lang` | no | `'en'` |
| `attach_format` | no | `'csv'` |


## Ledgers (trial balance, city ledger / AR, FX desk)

### `kamra.ledger.ledger_balances`

**GET/POST** · permission: `City Ledger Entry: view_ledgers` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `Night Auditor`

Four-ledger trial balance for a property (optionally as-of a date).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `business_date` | no | `None` |

### `kamra.ledger.ledger_detail`

**GET/POST** · roles: `Finance`, `Front Desk`, `Hotel Admin`, `Night Auditor`, `Kamra Agent`

The drill-down under a ledger card: every folio with a balance in that
ledger as of the date (guest, booking, status, company), biggest first.
For AR the company the bill is billed to comes with it.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `ledger` | yes |  |
| `business_date` | no | `None` |
| `limit` | no | `2000` |

### `kamra.ledger.journal_by_transaction_code`

**GET/POST** · permission: `City Ledger Entry: view_ledgers` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `Night Auditor`

Ledger postings summed by transaction code: for one business date, or
from_date to to_date (both inclusive) when a range is given.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `business_date` | no | `None` |
| `from_date` | no | `None` |
| `to_date` | no | `None` |

### `kamra.ledger.financial_activity`

**GET/POST** · permission: `City Ledger Entry: view_financials` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `business_date` | no | `None` |
| `user` | no | `None` |

### `kamra.ledger.city_ledger_transfer`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Move a folio's unpaid balance to the company's city ledger. Runs the
property's credit control: over the credit limit or with overdue bills
it warns, or refuses (CREDIT_BLOCKED) unless Finance or a Hotel Admin
passes `credit_override_reason`. Agents can't override.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `company` | no | `None` |
| `pin` | no | `None` |
| `credit_override_reason` | no | `None` |

### `kamra.ledger.city_ledger_settle`

**POST** · permission: `City Ledger Account: settle_account` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Kamra Agent`

Record a company's payment against its city ledger account and clear
the AR it pays.

`withholdings` ([{folio, amount, tax, rate?, certificate_number?,
certificate_period?}], #521) is tax the company kept back from named
bills: it clears that part of each bill too and is tracked as tax
withheld until its certificate arrives (kamra.receivables). `tax` is a
code from the country pack's withholding taxes. By default it pays the oldest open bills first;
`allocations` ([{folio, amount}]) names the folios instead. Any excess
stays on the account as unapplied credit and settles the company's next
bill. `received_on` is the date the money arrived (the business date
when left out, never later).

An AI agent's payment is not posted: it waits as a Company Payment
Request ({"pending": True, ...}) until Finance confirms it with a PIN
(decide_city_ledger_payment). With the property's "PIN on company
payments" setting on, a desk payment asks for the user's PIN too.

Pass idempotency_key (one per "Record payment" press): a retry with the
same key returns the first result and posts nothing. Two payments on
one account at once run one after the other, so they never both clear
the same bill.

| Param | Required | Default |
| --- | --- | --- |
| `account` | yes |  |
| `amount` | yes |  |
| `mode` | no | `'Bank Transfer'` |
| `reference` | no | `None` |
| `allocations` | no | `None` |
| `idempotency_key` | no | `None` |
| `received_on` | no | `None` |
| `pin` | no | `None` |
| `withholdings` | no | `None` |

### `kamra.ledger.decide_city_ledger_payment`

**POST** · roles: `Finance`, `Hotel Admin`

Confirm or reject a company payment an agent recorded. Confirming
needs the Finance user's own PIN every time and posts exactly what was
proposed: the amount, mode, reference, received date and the bills it
clears. If one of those bills was paid since, it is refused; reject it
and record the payment again. A rejection needs a note. AI agents never
decide.

| Param | Required | Default |
| --- | --- | --- |
| `request` | yes |  |
| `approve` | no | `1` |
| `note` | no | `''` |
| `pin` | no | `None` |

### `kamra.ledger.reverse_city_ledger_payment`

**POST** · roles: `Finance`, `Hotel Admin`

Undo a company payment: a bounced cheque, or money put on the wrong
account. Posts the opposite AR leg for every bill the payment cleared
(those bills are owed again, with their old due dates), takes back any
credit it left unapplied, and logs the reason. A payment is reversed
once; AI agents can't reverse.

| Param | Required | Default |
| --- | --- | --- |
| `payment` | yes |  |
| `reason` | no | `None` |
| `reason_code` | no | `None` |
| `pin` | no | `None` |

### `kamra.ledger.set_city_ledger_dispute`

**POST** · roles: `Finance`, `Hotel Admin`

Mark a company bill as disputed (or clear it). A disputed bill gets no
payment reminders and does not count towards the overdue credit block;
it stays on the account, in aging and on statements, flagged.

| Param | Required | Default |
| --- | --- | --- |
| `account` | yes |  |
| `folio` | yes |  |
| `disputed` | no | `1` |
| `note` | no | `None` |

### `kamra.ledger.city_ledger_aging`

**GET/POST** · permission: `City Ledger Entry: view_ledgers` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `Night Auditor`

Every company's AR at the property, aged by due date (not_due,
d1_30, d31_60, d61_90, d90p and their sum `overdue`). The invoice-age
keys (current, b30, b60, b90, b90p) are kept for older callers.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.ledger.city_ledger_history`

**GET/POST** · roles: `Finance`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Everything that ever moved on one company's account, oldest first, with
the running balance: each bill (and the guest it was for), credit note,
adjustment and payment (with the bills it cleared).

| Param | Required | Default |
| --- | --- | --- |
| `account` | yes |  |

### `kamra.ledger.city_ledger_account`

**GET/POST** · permission: `City Ledger Account: view_account` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`

One company's city ledger: balance, aging, each open bill (oldest
first) and recent payments - what the payment screen needs.

| Param | Required | Default |
| --- | --- | --- |
| `account` | yes |  |

### `kamra.ledger.force_advance_bill`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Post future room (+ meal) charges ahead of night audit.

nights: 'tonight' | 'entire' | integer string of nights.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `nights` | no | `'entire'` |
| `pin` | no | `None` |

### `kamra.ledger.generate_proforma`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `notes` | no | `None` |

### `kamra.ledger.issue_credit_note`

**POST** · permission: `Folio: issue_credit_note` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `amount` | yes |  |
| `reason` | yes |  |
| `pin` | no | `None` |

### `kamra.ledger.record_folio_reprint`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `document` | no | `'Guest Folio'` |
| `reason` | no | `None` |

### `kamra.ledger.folio_history`

**GET/POST** · permission: `City Ledger Entry: view_ledgers` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `Night Auditor`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `query` | no | `None` |
| `status` | no | `None` |
| `from_date` | no | `None` |
| `to_date` | no | `None` |

### `kamra.ledger.batch_post_charge`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Post the same charge to many folios (group / event).

| Param | Required | Default |
| --- | --- | --- |
| `folios` | yes |  |
| `charge_type` | yes |  |
| `amount` | yes |  |
| `description` | no | `None` |
| `pin` | no | `None` |
| `levy` | no | `None` |

### `kamra.ledger.batch_print_folios`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `folios` | yes |  |

### `kamra.ledger.quick_checkout`

**POST** · permission: `Reservation: check_in_out` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Night Auditor`

Check out and close the guest folio in one step. check_out settles the
stay the one way: the company's folio (Company, or the group master)
moves to the city ledger when the company has credit, and the guest's
own folio must already be paid - liquor and extras are never billed to
the company.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `pin` | no | `None` |

### `kamra.ledger.group_checkout`

**POST** · permission: `Group Booking: book_group` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Quick-checkout every Checked In reservation on a group, or only the
`reservations` picked on the rooming list.

| Param | Required | Default |
| --- | --- | --- |
| `group` | yes |  |
| `pin` | no | `None` |
| `reservations` | no | `None` |

### `kamra.ledger.list_exchange_rates`

**GET/POST** · permission: `Exchange Rate: use_currency_desk` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.ledger.upsert_exchange_rate`

**POST** · permission: `Exchange Rate: set_rates` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Set today's (business date) rate for one foreign currency. Rates are
home-currency units per 1 foreign unit. A rate typed in here is Manual
and wins over a fetched (Online) one for the same day: a later fetch
leaves it alone.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `currency` | yes |  |
| `buy_rate` | yes |  |
| `sell_rate` | yes |  |
| `service_tax_pct` | no | `0` |
| `max_exchange` | no | `None` |

### `kamra.ledger.fetch_exchange_rates`

**POST** · permission: `Exchange Rate: set_rates` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Fetch today's market rates for the property's listed currencies
(Settings, Finance, Exchange rates) and store them for the business
date: buy = mid less the margin, sell = mid plus it. A Manual rate
already set for today is kept.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.ledger.currency_calculator`

**GET/POST** · permission: `Exchange Rate: use_currency_desk` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `currency` | yes |  |
| `fx_amount` | yes |  |
| `direction` | no | `'Buy'` |

### `kamra.ledger.post_exchange`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `currency` | yes |  |
| `fx_amount` | yes |  |
| `direction` | no | `'Buy'` |
| `folio` | no | `None` |
| `guest` | no | `None` |
| `pin` | no | `None` |

### `kamra.ledger.folio_in_currency`

**GET/POST** · permission: `Folio: view_folio` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

A folio's total and balance shown in another currency, at today's
rate. Display only: the bill and tax invoice stay in home currency.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `currency` | yes |  |

### `kamra.ledger.exchange_history`

**GET/POST** · permission: `Exchange Rate: use_currency_desk` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `business_date` | no | `None` |

### `kamra.ledger.list_reason_codes`

**GET/POST** · permission: `Reason Code: view_codes` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`, `F&B Manager`

| Param | Required | Default |
| --- | --- | --- |
| `category` | no | `None` |


## Folio notes, documents and audit

> Documents are Frappe Files attached to the Folio: upload them with Frappe's upload_file (doctype Folio, is_private 1).

### `kamra.folio_tabs.folio_tabs`

**GET/POST** · permission: `Folio: view_folio` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

Notes, documents and audit trail of one folio, newest first.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |

### `kamra.folio_tabs.add_folio_note`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

A staff note on the folio, kept with who wrote it and when.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `note` | yes |  |


## Company credit (payment terms, credit limit, overdue check)

> Credit control is enforced inside check_out, create_booking and city_ledger_transfer; these endpoints explain and configure it.

### `kamra.credit.company_credit_status`

**GET/POST** · permission: `Corporate Account: view_credit` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`, `Revenue Manager`

The credit check for billing `amount` more to a company, without
doing anything: what the booking dialog shows before a company stay is
booked. `applies` is False for a company not on credit.

| Param | Required | Default |
| --- | --- | --- |
| `company` | yes |  |
| `property` | yes |  |
| `amount` | no | `0` |

### `kamra.credit.checkout_credit_preview`

**GET/POST** · permission: `Folio: view_folio` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

Before check-out: the credit check for each company the stay's bills
would move to, so the desk can warn, or ask Finance / a Hotel Admin to
override a block. Check-out re-runs the same check itself.

Check-out first posts any night not yet on the folio, so the preview
does the same inside a savepoint it rolls back - the amounts match
what check-out will move, and nothing is written.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.credit.company_credit_terms`

**GET/POST** · permission: `Corporate Account: view_terms` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`

A company's credit terms at one property: limit, credit days and
what it owes (for the corporate account editor).

| Param | Required | Default |
| --- | --- | --- |
| `company` | yes |  |
| `property` | yes |  |

### `kamra.credit.set_company_credit_terms`

**POST** · permission: `Corporate Account: set_credit` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Set a company's credit limit (0 = no limit) and payment terms at one
property: `use_default_credit_days` 1 follows the property's default
payment terms; 0 uses `credit_days` as given (0 = due on the invoice
date). Creates its city ledger account if it has none. Logged with
before / after.

| Param | Required | Default |
| --- | --- | --- |
| `company` | yes |  |
| `property` | yes |  |
| `credit_limit` | no | `None` |
| `credit_days` | no | `None` |
| `use_default_credit_days` | no | `None` |


## Company statements (print, email; daily payment reminders)

### `kamra.statements.company_statement`

**GET/POST** · permission: `City Ledger Account: send_statements` · default roles: `System Manager`, `Hotel Admin`, `Finance`

One company's statement at its property: open bills with invoice
date, due date, days overdue and amounts, unapplied credit, recent
payments, totals and aging by due date. format=html returns the
printable page (print or save as PDF from the browser).

| Param | Required | Default |
| --- | --- | --- |
| `account` | yes |  |
| `format` | no | `'json'` |
| `lang` | no | `'en'` |

### `kamra.statements.email_company_statement`

**POST** · permission: `City Ledger Account: send_statements` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Email a company its statement (HTML attachment). Without recipients
it goes to the company's billing contact email.

| Param | Required | Default |
| --- | --- | --- |
| `account` | yes |  |
| `recipients` | no | `None` |
| `lang` | no | `'en'` |

### `kamra.statements.email_statements_bulk`

**POST** · roles: `Finance`, `Hotel Admin`

Email several companies at once: their statement (kind=statement) or
their month-end bill for `month` (kind=monthly). Each goes to the
company's billing contact through the single-account functions, so the
same checks and Activity log apply. Accounts with no billing email are
skipped and named; the sending runs in the background.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `accounts` | yes |  |
| `kind` | no | `'statement'` |
| `month` | no | `None` |
| `lang` | no | `'en'` |

### `kamra.statements.company_monthly_bill`

**GET/POST** · permission: `City Ledger Entry: view_financials` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Kamra Agent`

A company's month-end bill: every bill of the month with its invoice
number, taxable value and tax, the company's payments, and the balance
brought and carried forward. format=html returns the printable page.

| Param | Required | Default |
| --- | --- | --- |
| `account` | yes |  |
| `month` | yes |  |
| `format` | no | `'json'` |
| `lang` | no | `'en'` |

### `kamra.statements.email_monthly_bill`

**POST** · permission: `City Ledger Account: send_statements` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Email a company its month-end bill (HTML attachment). Without
recipients it goes to the company's billing contact email.

| Param | Required | Default |
| --- | --- | --- |
| `account` | yes |  |
| `month` | yes |  |
| `recipients` | no | `None` |
| `lang` | no | `'en'` |


## Post-stay and come-back messages (review list)

> Only guests who agreed to marketing; one message per guest, kind and stay. Approving a draft sends it.

### `kamra.guest_outreach.outreach_drafts`

**GET/POST** · permission: `Guest: handle_guests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Messages waiting for staff to send or discard (Draft for review).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.guest_outreach.approve_outreach`

**POST** · permission: `Guest: handle_guests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Staff approve a draft: it is sent now, and who approved is kept.

| Param | Required | Default |
| --- | --- | --- |
| `outreach` | yes |  |

### `kamra.guest_outreach.discard_outreach`

**POST** · permission: `Guest: handle_guests` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Drop a draft. It stays on record, so the guest is not asked again for
this stay.

| Param | Required | Default |
| --- | --- | --- |
| `outreach` | yes |  |


## Accounts receivable (account setup, invoices on an account, transfers)

> Bills land on the city ledger above; credit control runs on every new invoice.

### `kamra.receivables.ar_accounts`

**GET/POST** · permission: `City Ledger Account: view_account` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`

Every AR account at the property with its contact and position - the
receivables list. Aging and balance come from city_ledger_aging so the
two screens always agree.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.receivables.guests_owing`

**GET/POST** · roles: `Finance`, `Front Desk`, `Hotel Admin`, `Night Auditor`, `Kamra Agent`

Guest bills still owed after the stay ended: departed, no-show or
cancelled with a balance (a no-show fee, a bill left open).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.receivables.save_ar_account`

**POST** · permission: `City Ledger Account: manage_accounts` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Open a company's AR account at a property, or edit it (`account`).
One open account per company per property - checkout bills into it.
The account number is the company's reference on statements and must
be unique at the property. Opening an account puts the company on
credit (Corporate Account.credit_allowed), since that is what it is for.

On an edit, a field left out (None) keeps its value; an empty string
clears it. A create retried with the same `idempotency_key` returns the
account it opened instead of failing.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `company` | no | `None` |
| `account_number` | no | `None` |
| `credit_limit` | no | `None` |
| `use_default_credit_days` | no | `None` |
| `credit_days` | no | `None` |
| `billing_address` | no | `None` |
| `restricted` | no | `None` |
| `restricted_reason` | no | `None` |
| `account` | no | `None` |
| `idempotency_key` | no | `None` |
| `travel_agent` | no | `None` |

### `kamra.receivables.create_ar_invoice`

**POST** · permission: `City Ledger Account: settle_account` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Kamra Agent`

Bill a company directly, without a stay. `lines` is
[{charge_type, description, amount, qty, gst_rate}]: amount is the unit
price before tax, the tax rate must be one of the property's, and F&B or
alcohol lines take the hotel's own rate whatever is sent. Credit control
runs as at checkout. Returns the invoice number and the account's new
balance.

| Param | Required | Default |
| --- | --- | --- |
| `account` | yes |  |
| `lines` | yes |  |
| `reference` | no | `None` |
| `credit_override_reason` | no | `None` |

### `kamra.receivables.ar_invoice`

**GET/POST** · permission: `City Ledger Account: view_account` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Kamra Agent`

One AR bill's lines and totals, whether it came from a stay or was
raised on the account - what the invoice drawer shows and prints.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |

### `kamra.receivables.transfer_ar_invoice`

**POST** · permission: `City Ledger Account: manage_accounts` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Move what is still owed on one bill to another company's account at
the same property. What was already paid stays with the first account;
the bill keeps its invoice number and invoice date, so it ages from when
it was really raised. Credit control on the receiving company is not
re-run - finance is choosing who pays.

| Param | Required | Default |
| --- | --- | --- |
| `account` | yes |  |
| `folio` | yes |  |
| `to_account` | yes |  |
| `reason` | no | `None` |

### `kamra.receivables.write_off_ar_bill`

**POST** · roles: `Finance`, `Hotel Admin`, `Kamra Agent`

Write off part or all of what a bill still owes on a company's account
as bad debt, with a reason (an Adjust reason code and/or a note).

Above the property's allowance approval line (or with a supervisor
reason code) it becomes a pending request ({"pending": True, ...}) that a
manager approves with their PIN (kamra.api.decide_allowance), unless the
caller is that manager. An AI agent's write-off always waits.

| Param | Required | Default |
| --- | --- | --- |
| `account` | yes |  |
| `folio` | yes |  |
| `amount` | yes |  |
| `reason` | no | `''` |
| `reason_code` | no | `None` |
| `pin` | no | `None` |

### `kamra.receivables.record_withholding_certificate`

**POST** · roles: `Finance`, `Hotel Admin`

The payer's certificate for tax it withheld came in: keep its number
and period. The amount stays as recorded.

| Param | Required | Default |
| --- | --- | --- |
| `tax_withheld` | yes |  |
| `certificate_number` | yes |  |
| `certificate_period` | no | `None` |
| `received_on` | no | `None` |

### `kamra.receivables.withheld_tax`

**GET/POST** · roles: `Finance`, `Hotel Admin`, `Kamra Agent`

Tax companies withheld from their payments: by default the amounts
still waiting for a certificate, oldest first, with totals per tax.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `status` | no | `'Awaiting Certificate'` |
| `account` | no | `None` |


## Accounts payable (vendors, supplier bills, approval, payments)

> Finance and Hotel Admin enter vendors and bills; only Hotel Admin approves and pays.

### `kamra.payables.vendors`

**GET/POST** · permission: `Vendor Bill: view_payables` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Kamra Agent`

Every vendor at the property with what the hotel still owes them,
aged by due date - the payables list.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `include_disabled` | no | `0` |

### `kamra.payables.save_vendor`

**POST** · permission: `Vendor: manage_vendors` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Add a supplier at the property, or edit one (`vendor`). Names are
unique per property, so a bill can name its vendor by name.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `vendor_name` | yes |  |
| `expense_category` | no | `None` |
| `payment_terms_days` | no | `30` |
| `tax_id` | no | `None` |
| `contact_name` | no | `None` |
| `phone` | no | `None` |
| `email` | no | `None` |
| `notes` | no | `None` |
| `disabled` | no | `0` |
| `vendor` | no | `None` |

### `kamra.payables.create_vendor_bill`

**POST** · permission: `Vendor Bill: enter_bills` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Kamra Agent`

Enter a supplier's bill. `amount` is before tax; the tax is
amount x `tax_rate` %. The due date is the bill date plus the vendor's
payment terms unless `due_date` is given. The bill then waits for a
Hotel Admin to approve it.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `vendor` | yes |  |
| `bill_date` | yes |  |
| `amount` | yes |  |
| `tax_rate` | no | `0` |
| `expense_category` | no | `None` |
| `bill_number` | no | `None` |
| `due_date` | no | `None` |
| `description` | no | `None` |

### `kamra.payables.approve_vendor_bill`

**POST** · permission: `Vendor Bill: approve_bills` · default roles: `System Manager`, `Hotel Admin`

Approve a bill so it can be paid.

| Param | Required | Default |
| --- | --- | --- |
| `bill` | yes |  |

### `kamra.payables.pay_vendor_bill`

**POST** · permission: `Vendor Bill: pay_bills` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Record a payment against an approved bill: all of it or part. It
can't be more than the bill still owes. This records the payment; it
does not move money in a till (cash from the till is petty cash).

| Param | Required | Default |
| --- | --- | --- |
| `bill` | yes |  |
| `amount` | yes |  |
| `mode` | no | `'Bank Transfer'` |
| `reference` | no | `None` |
| `payment_date` | no | `None` |

### `kamra.payables.cancel_vendor_bill`

**POST** · permission: `Vendor Bill: pay_bills` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Cancel a bill entered by mistake. A bill with payments on it can't
be cancelled.

| Param | Required | Default |
| --- | --- | --- |
| `bill` | yes |  |
| `reason` | yes |  |

### `kamra.payables.vendor_bill`

**GET/POST** · permission: `Vendor Bill: view_payables` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Kamra Agent`

One bill with its payments.

| Param | Required | Default |
| --- | --- | --- |
| `bill` | yes |  |

### `kamra.payables.vendor_bills`

**GET/POST** · permission: `Vendor Bill: view_payables` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Kamra Agent`

Bills at the property, most urgent first. `status` is "open"
(not paid or cancelled, the default), "all", or one status.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `status` | no | `'open'` |
| `vendor` | no | `None` |
| `limit` | no | `500` |

### `kamra.payables.payables_aging`

**GET/POST** · permission: `Vendor Bill: view_payables` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Kamra Agent`

What the hotel owes each vendor, aged by due date: not_due, d1_30,
d31_60, d61_90, d90p and their sum `overdue`, plus totals.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |


## ERPNext bridge (daily journal, supplier bills, HR employee link)

> Opt-in, and only when ERPNext (and Frappe HR for the employee link) is on the same site.

### `kamra.erpnext_bridge.preview_daily_journal`

**GET/POST** · roles: `Finance`, `Hotel Admin`

The journal entry a closed business date would post, and the account
map keys it still needs. Works without ERPNext.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `business_date` | yes |  |

### `kamra.erpnext_bridge.post_daily_journal`

**POST** · roles: `Finance`, `Hotel Admin`

Post a closed business date to ERPNext (night audit does it on its
own when the setting is on). Refuses while any key is unmapped, so a
day never posts in part.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `business_date` | yes |  |

### `kamra.erpnext_bridge.reverse_daily_journal`

**POST** · roles: `Finance`, `Hotel Admin`

Cancel a business date's journal entry in ERPNext (it writes the
reversing GL), so the date can post again after a correction.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `business_date` | yes |  |
| `reason` | yes |  |

### `kamra.erpnext_bridge.sync_vendor_bills`

**POST** · roles: `Finance`, `Hotel Admin`

Post every approved supplier bill and payment not in ERPNext yet.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.erpnext_bridge.staff_employees`

**GET/POST** · roles: `Hotel Admin`

Kamra staff at this property with the HR Employee each is linked to
(Employee.user_id), and the Employees not linked to anyone yet.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.erpnext_bridge.link_employee`

**POST** · roles: `Hotel Admin`

Link a staff login to its HR Employee (or unlink with no employee).
The link is the Employee's own user_id, so HR and Kamra agree.

| Param | Required | Default |
| --- | --- | --- |
| `user` | yes |  |
| `employee` | no | `None` |


## Management books (next days of cash, P&L, balance sheet)

> Read-only management views. Not statutory accounts.

### `kamra.books.cash_forecast`

**GET/POST** · permission: `City Ledger Entry: view_financials` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Kamra Agent`

Money expected in and out over the next `days` days (5, 15 or 30;
default 5), day by day from today, with a running position and
subtotals by week.

In: company (city ledger) bills falling due, what departing guests
still owe, advance deposits due from arrivals. Out: supplier bills
falling due, drafts awaiting approval included and flagged `draft`.
Anything already overdue is counted today. `opening` is
the cash and bank to start from; without it, the cash in open tills.
Read-only.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `days` | no | `5` |
| `opening` | no | `None` |

### `kamra.books.profit_and_loss`

**GET/POST** · permission: `City Ledger Entry: view_financials` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Kamra Agent`

A management P&L for the period, before tax: revenue by department
(rooms, food and beverage, banquets, other, less allowances) and
expenses (approved supplier bills by category on their bill date, petty
cash by category, cash paid out from the tills). Credit notes on
closed bills count under allowances. Not statutory accounts: payroll, depreciation and anything
paid outside Kamra are not in it.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `from_date` | yes |  |
| `to_date` | yes |  |

### `kamra.books.balance_sheet`

**GET/POST** · permission: `City Ledger Entry: view_financials` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Kamra Agent`

What is owed to the hotel and what it owes, as of a date (default
today): guest ledger and city ledger against advance deposits and
supplier bills, plus cash in open tills when the date is today. Tax
collected this month is shown for reference, not in the totals: Kamra
does not record tax paid to the government. Not a full balance sheet:
the bank, fixed assets, loans and equity are not in Kamra.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `as_of` | no | `None` |


## Night audit (End of Day checklist, audit pack)

### `kamra.night_audit.night_audit_precheck`

**GET/POST** · permission: `Night Audit Run: run_audit` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

The night audit checklist for the property's current business date.
Read-only. Each check: key, title, severity (block | warn | info),
count, items (with reservation / folio / room / guest / amount /
outlet and bill no where they apply) and a suggested action. A manual
audit refuses while a blocking check has items, unless each one is
acknowledged with a reason (run_night_audit acknowledge=[keys], note).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.night_audit.night_audit_pack`

**GET/POST** · permission: `Night Audit Run: run_audit` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

The saved audit pack of one Night Audit Run. Missing packs answer
has_pack: false with a message; rebuild_audit_pack can recreate them.

| Param | Required | Default |
| --- | --- | --- |
| `audit` | yes |  |

### `kamra.night_audit.rebuild_audit_pack`

**POST** · permission: `Night Audit Run: run_audit` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

Rebuild and save the printable audit pack for a completed run.
Use when the automatic night left has_pack false, or to refresh the
pack. Does not re-post charges or roll the business date.

| Param | Required | Default |
| --- | --- | --- |
| `audit` | yes |  |

### `kamra.night_audit.recover_stuck_business_date`

**POST** · permission: `Night Audit Run: recover_date` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Kamra Agent`, `Night Auditor`

Advance the business date when a completed audit exists for the
current date but the roll did not stick. Never re-posts room nights.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.night_audit.night_audit_history`

**GET/POST** · permission: `Night Audit Run: run_audit` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

Night Audit Runs of a property, newest first, with whether each has a
saved audit pack. from_date/to_date narrow it to business dates in that
range (a year of nights fits under the cap).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `limit` | no | `20` |
| `from_date` | no | `None` |
| `to_date` | no | `None` |

### `kamra.night_audit.night_audit_schedule`

**GET/POST** · permission: `Night Audit Run: schedule_audit` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Night Auditor`

The automatic night audit at a glance: on or off, the next run on the
property clock (None = manual only), the business date and the last 30
runs, scheduled and manual, from the Night Audit Log.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.night_audit.eod_session`

**POST** · permission: `Night Audit Run: run_audit` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

Open (or resume) End of Day for the property's current business date:
the draft run that keeps the wizard's progress, every pre-check and
the step list with each step's status (pending, done, blocked). With
`audit`, a finished run is shown at its final reports.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `audit` | no | `None` |

### `kamra.night_audit.eod_progress`

**POST** · permission: `Night Audit Run: run_audit` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

Save the wizard's place: the current step (1-based), a step's status
(`key` + `status`: done | skipped | pending) and the manager notes.
A blocked step cannot be marked done - acknowledge it first.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `step` | no | `None` |
| `status` | no | `None` |
| `key` | no | `None` |
| `notes` | no | `None` |

### `kamra.night_audit.eod_acknowledge`

**POST** · permission: `Night Audit Run: run_audit` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

Acknowledge a blocking check with a reason so End of Day can go on.
Who and when are recorded on the run and in the Activity log.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `key` | yes |  |
| `reason` | yes |  |

### `kamra.night_audit.no_show_preview`

**GET/POST**

What marking this arrival a no-show will do, for the confirm step on
Today, the reservation and End of Day: the fee the policy posts (pre-tax
and with tax, the same numbers apply_no_show posts) or why there is none,
what is already paid, and the credit left for the guest afterwards with
the property's default for it (refund or keep).

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.night_audit.eod_mark_no_show`

**POST** · permission: `Reservation: check_in_out` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Night Auditor`

Mark an arrival that did not come a No Show now - from Today, the
reservation or End of Day - with the property's no-show fee policy
applied exactly as the audit applies it (fee posted on the business
date, or waived for an OTA booking). The room is free at once: the
channels get a push and open desk screens refresh. `credit` is what the
guest paid beyond the fee; settle it with settle_no_show_credit.

The desk may choose instead of the policy, with a reason:
fee_option "one_night" (the booked first night as a fee) or "none";
nights "keep_first" keeps the first night as a sold room night at the
booked rate (no fee on top) and voids the rest. The default, nights
"void_all" with fee_option "policy", is what the audit does.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `reason` | no | `None` |
| `fee_option` | no | `None` |
| `nights` | no | `None` |

### `kamra.night_audit.settle_no_show_credit`

**POST** · roles: `Front Desk`, `Finance`, `Hotel Admin`, `Kamra Agent`

A no-show paid more than its fee: refund the rest to the guest (the
refund writer, so till and ledger move) or keep it as a forfeited
deposit, with a reason. Same roles as a folio refund.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `action` | yes |  |
| `reason` | yes |  |
| `mode` | no | `None` |
| `pin` | no | `None` |

### `kamra.night_audit.eod_overview`

**GET/POST** · permission: `Night Audit Run: run_audit` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

Manage End of Day: one row per property the user can access - the
business date, the property's local time, arrivals and departures
pending, open cashiers and POS bills, and the number of blockers.


## Activity ledger

### `kamra.agents_api.activity_feed`

**GET/POST** · permission: `Agent Action Log: view_activity` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Revenue Manager`

The one ledger: every action anyone took - human or AI - newest first.
actor_kind filters to "human" or "agent"; actor (a user) or agent_name to
one of them. q searches every column, and the booking, guest and room a row
belongs to. from_date and to_date are both included. A row of the whole
chain (a guest profile, say) has no property: who may see every property
sees it under each of them.

| Param | Required | Default |
| --- | --- | --- |
| `property` | no | `None` |
| `actor_kind` | no | `None` |
| `action_type` | no | `None` |
| `limit` | no | `50` |
| `start` | no | `0` |
| `q` | no | `None` |
| `from_date` | no | `None` |
| `to_date` | no | `None` |
| `actor` | no | `None` |
| `agent_name` | no | `None` |

### `kamra.agents_api.activity_people`

**GET/POST** · permission: `Agent Action Log: view_activity` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Revenue Manager`

Everyone in this property's ledger, for the activity log's person
filter: a user as actor, or an AI or Kamra routine as agent_name.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.agents_api.activity_detail`

**GET/POST** · permission: `Agent Action Log: view_activity` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Revenue Manager`

Everything one ledger row knows  -  including the before/after
snapshots that are too heavy for the feed.

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |

### `kamra.agents_api.staff_sign_ins`

**GET/POST** · permission: `Agent Action Log: view_sign_ins` · default roles: `System Manager`, `Hotel Admin`, `Finance`

Who signed in to and out of Kamra, newest first: Frappe's own Login /
Logout records (Activity Log), limited to this property's staff. Only
what Frappe already stores is shown - who, when, in or out, and whether
the attempt worked. IP addresses are left out. q searches the person and
what happened; from_date and to_date are both included.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `limit` | no | `50` |
| `start` | no | `0` |
| `user` | no | `None` |
| `q` | no | `None` |
| `from_date` | no | `None` |
| `to_date` | no | `None` |

### `kamra.agents_api.sign_in_people`

**GET/POST** · permission: `Agent Action Log: view_sign_ins` · default roles: `System Manager`, `Hotel Admin`, `Finance`

This property's staff, for the sign-ins person filter.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.agents_api.engine_settings`

**GET/POST** · permission: `Agent Decision: view_decisions` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Front Desk`, `Finance`, `Kamra Agent`

Every built-in engine with its mode and threshold at this property.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.agents_api.set_engine_mode`

**POST** · permission: `Agent Decision: configure_engines` · default roles: `System Manager`, `Hotel Admin`

Set one engine's mode (off, manual, suggest or autopilot) and its
confidence threshold (0 to 1) for suggest mode.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `engine` | yes |  |
| `mode` | yes |  |
| `threshold` | no | `None` |

### `kamra.agents_api.decisions`

**GET/POST** · permission: `Agent Decision: view_decisions` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Front Desk`, `Finance`, `Kamra Agent`

The engines' decisions at a property, newest first: by default those
waiting for a person. status "All" (or empty) lists every status.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `status` | no | `'Pending'` |
| `engine` | no | `None` |
| `limit` | no | `50` |
| `start` | no | `0` |

### `kamra.agents_api.decision_detail`

**GET/POST** · permission: `Agent Decision: view_decisions` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Front Desk`, `Finance`, `Kamra Agent`

One decision: inputs, the action, the reason, the rows it read, and
what became of it.

| Param | Required | Default |
| --- | --- | --- |
| `decision` | yes |  |

### `kamra.agents_api.run_engines`

**POST** · permission: `Agent Decision: decide` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Front Desk`

Ask the engines that are not off for their recommendations now, and
let each act as far as its mode allows.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `engine` | no | `None` |

### `kamra.agents_api.decide`

**POST** · permission: `Agent Decision: decide` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Front Desk`

Approve (carry it out now, under your own rights) or reject
(approve=0) a pending recommendation.

| Param | Required | Default |
| --- | --- | --- |
| `decision` | yes |  |
| `approve` | no | `1` |
| `note` | no | `''` |

### `kamra.agents_api.reverse_decision`

**POST** · permission: `Agent Decision: decide` · default roles: `System Manager`, `Hotel Admin`, `Revenue Manager`, `Front Desk`

Undo a carried-out decision, where its action allows it (a night's
price, put back while nobody has changed it since).

| Param | Required | Default |
| --- | --- | --- |
| `decision` | yes |  |


## Settings hub (module settings)

### `kamra.settings.menu_masters`

**GET/POST** · permission: `Menu Item: view_menu_lists` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `F&B Manager`, `Night Auditor`

Allergen tags, prep stations, courses and category suggestions for
the Menu form and kitchen display. Edited under Settings → F&B → Menu
master lists.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.settings.settings_schema`

**GET/POST** · permission: `Property: view_settings` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`, `Housekeeping`, `Housekeeping Supervisor`, `F&B Manager`

Every settings page this user may see for the property, with current
values. Pages they can't change come back read-only (can_edit=False).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.settings.save_settings`

**POST** · permission: `Property: edit_settings` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Revenue Manager`, `Housekeeping Supervisor`, `F&B Manager`

Change some settings on one module page. Validates every key against
the registry, refuses keys from another module, and writes one
Activity log row with the before/after values.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `module` | yes |  |
| `changes` | yes |  |

### `kamra.settings.set_module_enabled`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Switch one module on or off for the property.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `module` | yes |  |
| `enabled` | yes |  |

### `kamra.settings.copy_settings_groups`

**GET/POST** · permission: `Property: edit_settings` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Revenue Manager`, `Housekeeping Supervisor`, `F&B Manager`

The groups and fields copy_property_settings may copy, with labels.

### `kamra.settings.copy_property_settings`

**POST** · permission: `Property: edit_settings` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Revenue Manager`, `Housekeeping Supervisor`, `F&B Manager`

Copy allowlisted Property fields (all of them, or `fields`) from
`source` to each of `targets` (a list, or "all" = every property the
user may write). dry_run=1 returns, per target, field: old -> new for
the fields that would change and writes nothing; dry_run=0 saves each
target through the controller and logs the change.

| Param | Required | Default |
| --- | --- | --- |
| `source` | yes |  |
| `targets` | yes |  |
| `fields` | no | `None` |
| `dry_run` | no | `1` |


## Room enquiries (keep a guest's details without holding the room)

> New booking reads enquiry_clashes before booking a room someone asked about; any booking that takes it marks the enquiry Room given away.

### `kamra.enquiries.save_enquiry`

**POST** · permission: `Room Enquiry: create` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

Keep a guest's enquiry without holding the room. The room stays on
sale; New booking warns whoever books it (see enquiry_clashes).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `guest_name` | yes |  |
| `room_type` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `phone` | no | `None` |
| `email` | no | `None` |
| `room` | no | `None` |
| `adults` | no | `2` |
| `children` | no | `0` |
| `source` | no | `'Phone'` |
| `note` | no | `None` |

### `kamra.enquiries.enquiry_clashes`

**GET/POST** · permission: `Room Enquiry: read` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`, `Night Auditor`, `Finance`

Open enquiries a booking of this room type (and room, when one is
picked) for these dates would take the room from. Read before booking:
the desk may still book, the enquiry is then marked Room given away.

- an enquiry for the picked room clashes;
- otherwise enquiries of the type clash only when the type has no more
  rooms free than there are enquiries waiting for it. With no room
  picked, Kamra may give any free room, so enquiries for a room count too.
`exclude` leaves out the enquiry being booked itself.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room_type` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `room` | no | `None` |
| `exclude` | no | `None` |

### `kamra.enquiries.list_enquiries`

**GET/POST** · permission: `Room Enquiry: read` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`, `Night Auditor`, `Finance`

The property's enquiries, soonest arrival first: Open (default), one
other status, or "all". A given-away one says who got the room.

Open and "all" include the enquiry holds, and "On hold" lists only them:
`name` is then the reservation, and `hold_seconds_left` says when the room
goes back on sale.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `status` | no | `OPEN` |

### `kamra.enquiries.drop_enquiry`

**POST** · permission: `Room Enquiry: write` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

The guest won't book (or can't be reached): close the enquiry.

| Param | Required | Default |
| --- | --- | --- |
| `enquiry` | yes |  |
| `reason` | no | `None` |

### `kamra.enquiries.mark_enquiry_booked`

**POST** · permission: `Room Enquiry: write` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

The guest booked: link the enquiry to their reservation. Called after
New booking saves a booking or a hold opened from the enquiry; saving it
may already have marked it Room given away to that same reservation. A
hold that is released or runs out opens the enquiry again (_reopen).

| Param | Required | Default |
| --- | --- | --- |
| `enquiry` | yes |  |
| `reservation` | yes |  |


## Desk extras (turnaways, house accounts, loyalty points, express check-out)

> Each is refused while its setting is off (Settings > Front Desk > Desk extras).

### `kamra.desk_extras.desk_features`

**GET/POST** · permission: `Property: view_modules` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`, `Night Auditor`, `F&B Manager`

Which desk extras the property has on, for the screens that offer them.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.desk_extras.log_turnaway`

**POST** · permission: `Turnaway: create` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Kamra Agent`

Record demand the hotel could not take: the stay that was asked for
and why it was not sold. No guest details are kept. The Turnaways report
(Reports) counts them by date, reason, source and room type.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `arrival_date` | yes |  |
| `reason` | yes |  |
| `nights` | no | `1` |
| `room_type` | no | `None` |
| `rooms` | no | `1` |
| `adults` | no | `2` |
| `children` | no | `0` |
| `source` | no | `'Phone'` |
| `notes` | no | `None` |

### `kamra.desk_extras.house_accounts`

**GET/POST** · permission: `Folio: view_folio` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

The property's house accounts: bills with no stay, newest first.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `status` | no | `'Open'` |

### `kamra.desk_extras.open_house_account`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Open a bill with no stay - a walk-in sale, or internal charges such as
staff meals. Charges, payments, allowances and closing it are the usual
folio actions on the bill screen; closing needs a zero balance and issues
the invoice.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `account_name` | yes |  |

### `kamra.desk_extras.loyalty_account`

**GET/POST** · permission: `Folio: view_folio` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

A guest's points at the property: balance, what a point is worth and
the history, newest first.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `guest` | yes |  |

### `kamra.desk_extras.redeem_points`

**POST** · permission: `Folio: bill` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`

Spend a guest's points as a credit on their open bill. The credit is
an allowance (points x the property's point value) with a voucher serial,
posted through the one allowance writer, so the ledger and the activity
log record it like any other. It takes nothing off the tax already on the
charges. It can't be more than the bill owes.

| Param | Required | Default |
| --- | --- | --- |
| `folio` | yes |  |
| `points` | yes |  |
| `pin` | no | `None` |

### `kamra.desk_extras.adjust_points`

**POST** · permission: `Folio: approve` · default roles: `System Manager`, `Hotel Admin`, `Finance`

A manager gives or takes points by hand, with a reason (logged). The
balance can't go below zero.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `guest` | yes |  |
| `points` | yes |  |
| `reason` | yes |  |

### `kamra.desk_extras.express_check_out`

**POST** · permission: `Reservation: check_in_out` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Night Auditor`

Check out a guest whose bill is already paid, in one step: the usual
check-out, then each settled bill closed with its invoice, sent to the
guest by email (HTML attachment) or WhatsApp (the connection's invoice
template), or not sent ("none"). Refused when anything is still owed or
owed back, a company bill goes to the city ledger, the guest is leaving
early, or anything else stops a check-out: use the full Check out then.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `send_via` | no | `'email'` |
| `email` | no | `None` |
| `pin` | no | `None` |


## UI languages (which languages sign-in, staff and guests are offered)

> The list is the whole site. English stays on. Nothing saved means every shipped language is on.

### `kamra.languages.enabled_ui_languages` <Badge type='tip' text='public' />

**GET/POST**

Language codes sign-in, the staff app and guest pages may offer, and
the one the staff app starts in.

English is always included. With nothing saved, every shipped language
is included.

### `kamra.languages.set_disabled_ui_languages`

**POST**

Switch UI languages off for the whole site. Hotel Admin.

`disabled` is a JSON list of language codes to hide. English is ignored.
A shipped language left off this list stays on, including one added
after the list was last saved.

| Param | Required | Default |
| --- | --- | --- |
| `disabled` | no | `None` |


## Rooms (room board, room detail and history, insights)

> Read-only. Room changes go through set_housekeeping_status, the room block endpoints, check_in / check_out and move_reservation.

### `kamra.rooms.rooms_board`

**GET/POST** · permission: `Room: view_rooms` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Finance`, `Kamra Agent`, `Housekeeping Supervisor`, `Night Auditor`

Every room of the property as a tile: housekeeping status, who is in
it, who arrives or leaves today, whether it is out of service, and its
open housekeeping task. One call, a fixed number of queries. "Today" is
the hotel's business date, as on In House, so the two agree until the
night audit rolls it.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.rooms.room_detail`

**GET/POST** · permission: `Room: view_rooms` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Finance`, `Kamra Agent`, `Housekeeping Supervisor`, `Night Auditor`

Everything about one room right now: what it is, its status, who is
in it (with the balance), who arrives next, whether it is held out of
service, and its open housekeeping work.

| Param | Required | Default |
| --- | --- | --- |
| `room` | yes |  |

### `kamra.rooms.room_availability`

**GET/POST** · permission: `Room: view_rooms` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Finance`, `Kamra Agent`, `Housekeeping Supervisor`, `Night Auditor`

This room, night by night: booked (by whom), held out of service, or
free. Same overlap rules as the tape chart and the block guard (the
check-out night is free; a day-use stay holds its own date).

| Param | Required | Default |
| --- | --- | --- |
| `room` | yes |  |
| `start_date` | no | `None` |
| `days` | no | `14` |

### `kamra.rooms.room_history`

**GET/POST** · permission: `Room: view_rooms` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Finance`, `Kamra Agent`, `Housekeeping Supervisor`, `Night Auditor`

Who stayed in this room lately (nights, room revenue), who cleaned
and checked it and when, its service tickets, and the guests moved in
or out of it.

| Param | Required | Default |
| --- | --- | --- |
| `room` | yes |  |
| `limit` | no | `15` |

### `kamra.rooms.room_insights`

**GET/POST** · permission: `Room: view_rooms` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Revenue Manager`, `Finance`, `Kamra Agent`, `Housekeeping Supervisor`, `Night Auditor`

Per-room numbers for the last `days` nights (7, 30, 90, 180 or 365,
up to yesterday): room nights sold and occupancy, room revenue posted to
folios, out-of-service nights, and how long cleans take. Cached for a
few minutes (refresh=1 recomputes); one query per measure, never one
per room.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `days` | no | `30` |
| `refresh` | no | `0` |
| `from_date` | no | `None` |
| `to_date` | no | `None` |


## Floors (Admin > Rooms: Add rooms)

> Hotel Admin. add_rooms with preview=1 only reports what it would create.

### `kamra.floors.add_rooms`

**GET/POST** · roles: `Hotel Admin`

Create rooms start..end on a floor (numbers that already exist are
skipped). preview=1 only reports what would happen. Admin > Rooms >
Add rooms.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `floor` | yes |  |
| `room_type` | yes |  |
| `start` | yes |  |
| `end` | yes |  |
| `prefix` | no | `''` |
| `preview` | no | `0` |


## Today layout (per-user widgets, hotel default)

### `kamra.today_layout.get_today_layout`

**GET/POST** · permission: `Property: use_console` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`, `Night Auditor`

The layout this person sees on Today, and where it came from
("user", "property" or "default").

| Param | Required | Default |
| --- | --- | --- |
| `property` | no | `None` |

### `kamra.today_layout.save_today_layout`

**POST** · permission: `Property: use_console` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`, `Night Auditor`

Save this person's own Today layout.

| Param | Required | Default |
| --- | --- | --- |
| `layout` | yes |  |
| `property` | no | `None` |

### `kamra.today_layout.reset_today_layout`

**POST** · permission: `Property: use_console` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Revenue Manager`, `Housekeeping`, `Kamra Agent`, `Housekeeping Supervisor`, `Night Auditor`

Drop this person's own layout: back to the hotel default.

| Param | Required | Default |
| --- | --- | --- |
| `property` | no | `None` |

### `kamra.today_layout.save_today_layout_default`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Hotel Admin: the layout everyone at this property sees until they
customise their own. Pass no layout to go back to the built-in one.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `layout` | no | `None` |


## Desk procedures (check-out, check-in and other SOPs)

### `kamra.sop.get_sop`

**GET/POST** · permission: `SOP Template: read_sops` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

Return evaluated SOP steps for a procedure.

context is optional JSON (checkout_context shape for key=checkout). When
omitted, steps return as todo with template tips only.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `key` | yes |  |
| `context` | no | `None` |

### `kamra.sop.list_sops`

**GET/POST** · permission: `SOP Template: read_sops` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`

List SOP templates for the settings editor.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.sop.get_sop_template`

**GET/POST** · permission: `SOP Template: configure` · default roles: `System Manager`, `Hotel Admin`

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |

### `kamra.sop.save_sop_template`

**POST** · permission: `SOP Template: configure` · default roles: `System Manager`, `Hotel Admin`

Create or update an SOP template and its steps.

| Param | Required | Default |
| --- | --- | --- |
| `name` | no | `None` |
| `property` | no | `None` |
| `key` | no | `None` |
| `title` | no | `None` |
| `active` | no | `1` |
| `steps` | no | `None` |

### `kamra.sop.seed_sop_templates`

**POST** · permission: `SOP Template: configure` · default roles: `System Manager`, `Hotel Admin`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |


## Guided check-in (steps, who did each, room-charges permission)

> kamra.api.check_in refuses until every check-in step the property marks required is done. check_in_readiness says what is missing.

### `kamra.checkin.checkin_flow`

**GET/POST** · permission: `Reservation: check_in_out` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Kamra Agent`, `Night Auditor`

Everything the guided check-in shows, in one round trip: the steps
(required or optional, done, skipped or to do, and who did them), plus
what each step screen needs.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.checkin.check_in_readiness`

**GET/POST** · permission: `Folio: view_folio` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Kamra Agent`, `Night Auditor`

Read-only: which check-in steps are done, whether check_in would go
through now (room assigned), and which soft-required steps are still
open to finish later. Agents read this; they cannot do the desk's
steps for it.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |

### `kamra.checkin.complete_checkin_step`

**POST** · permission: `Reservation: guided_check_in` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

The desk marks a step done (a confirm-only step, or the review of
what the guest sent online). Refused while what the step stands for is
not true yet - an ID still missing, a deposit not taken.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `step` | yes |  |
| `note` | no | `None` |

### `kamra.checkin.skip_checkin_step`

**POST** · permission: `Reservation: guided_check_in` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

Skip a step to finish later. Only the room cannot be skipped.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `step` | yes |  |
| `reason` | no | `None` |

### `kamra.checkin.save_guest_details`

**POST** · permission: `Reservation: guided_check_in` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

Correct the primary guest's contact and ID details at the desk, or
keep what an ID scan read. Only what is passed changes; an ID type must
be one the country recognises. A foreign guest's visa (or India OCI
card) is kept beside the ID  -  types come from the country pack.
foreign_details holds the answers to the country's report on foreign
guests (India: Form III): see kamra.foreign_guests.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `phone` | no | `None` |
| `email` | no | `None` |
| `id_type` | no | `None` |
| `id_number` | no | `None` |
| `nationality` | no | `None` |
| `date_of_birth` | no | `None` |
| `gender` | no | `None` |
| `id_expiry_date` | no | `None` |
| `address_line` | no | `None` |
| `city` | no | `None` |
| `visa_type` | no | `None` |
| `visa_number` | no | `None` |
| `visa_expiry_date` | no | `None` |
| `foreign_details` | no | `None` |

### `kamra.checkin.confirm_billing`

**POST** · permission: `Reservation: guided_check_in` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

The desk confirms who pays (OTA, guest, company, group).

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `payer` | yes |  |
| `note` | no | `None` |

### `kamra.checkin.bill_room_to_ota_account`

**POST** · permission: `Reservation: guided_check_in` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

The OTA collected the room: bill the room to the OTA's company account,
so the room goes to the account at check-out and the guest settles only
the extras. `company` picks an account that exists; `create` takes the
OTA's own account, opening it first when there is none (Finance or a Hotel
Admin). Only for a booking that says the OTA prepaid and has no company -
what that means for the bill is change_stay_company's job, which this
calls. Hands back the check-in flow, with Who pays recorded as Company.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `company` | no | `None` |
| `create` | no | `0` |

### `kamra.checkin.assign_checkin_room`

**POST** · permission: `Reservation: guided_check_in` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

Keep the assigned room, or put the guest in another free room of
the booked type. Upgrades and downgrades (a different type, maybe a
new price) go through the room move screen (room_move_preview +
move_reservation), which also records who assigned the room.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `room` | no | `None` |

### `kamra.checkin.sign_registration_card`

**POST** · permission: `Reservation: guided_check_in` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

The guest signs the registration card on screen (stored like the
online signature) or on the printed card (on_paper=1).

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `signature` | no | `None` |
| `on_paper` | no | `0` |

### `kamra.checkin.issue_keys`

**POST** · permission: `Reservation: guided_check_in` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

Record the keys handed to the guest, and who handed them. With a
connected lock system the keys are made by it as soon as the guest is
checked in (now, if already in house); with no lock system the desk
encodes the cards at the encoder and notes the card numbers here.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `key_count` | no | `1` |
| `key_cards` | no | `None` |

### `kamra.checkin.log_checkin_requests`

**POST** · permission: `Reservation: guided_check_in` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

Quick requests at check-in become service tickets (one each); a free
note is kept on the step and, if given alone, raised as one ticket.
`prices` ({request: amount}) bills a paid request (an extra bed, an
airport drop) to the stay, by the hotel's tax rules and billing rules.

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `requests` | no | `None` |
| `note` | no | `None` |
| `prices` | no | `None` |

### `kamra.checkin.set_room_charges`

**POST** · permission: `Reservation: set_room_charges` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Finance`, `Night Auditor`

May the guest charge outlets, laundry and minibar to the room? POS,
laundry and minibar postings check this flag. Changeable later in the
stay by the desk or finance (logged).

| Param | Required | Default |
| --- | --- | --- |
| `reservation` | yes |  |
| `allowed` | no | `1` |
| `reason` | no | `None` |


## Staff & access

### `kamra.staff.staff_roles`

**GET/POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

The roles a person can hold, and whether the caller may hand each out.

### `kamra.staff.list_staff`

**GET/POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Everyone with a Kamra role who can reach this property.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.staff.save_staff`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Add a person, or change an existing person's roles, property access,
job title and whether they can sign in. Your own record: name only.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `email` | yes |  |
| `full_name` | yes |  |
| `roles` | yes |  |
| `properties` | no | `None` |
| `enabled` | no | `1` |
| `send_welcome` | no | `0` |
| `job_title` | no | `None` |

### `kamra.staff.role_matrix`

**GET/POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

Per role, the settings pages it may change (admins: all of them).

### `kamra.staff.clone_role`

**POST** · permission: `Property: configure` · default roles: `System Manager`, `Hotel Admin`

A new role that may do on Kamra's doctypes what `source` may, with or
without seeing guest phone and email (Guest: View Contact). Written as
Role Permission Manager rules, so IT changes it there like any role.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `source` | yes |  |
| `role_name` | yes |  |
| `view_contact` | no | `1` |


## Outbound webhooks (subscriptions, delivery log)

> Hotel Admin / System Manager. Events are signed with HMAC-SHA256 - see the Integrations page.

### `kamra.webhooks.webhook_events`

**GET/POST** · permission: `Outbound Webhook: configure` · default roles: `System Manager`, `Hotel Admin`

The events a webhook can subscribe to.

### `kamra.webhooks.list_webhooks`

**GET/POST** · permission: `Outbound Webhook: configure` · default roles: `System Manager`, `Hotel Admin`

This property's webhook subscriptions (never the secrets).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.webhooks.save_webhook`

**POST** · permission: `Outbound Webhook: configure` · default roles: `System Manager`, `Hotel Admin`

Create or update a subscription. A new one gets a signing secret,
returned once in `secret` - store it on the receiving side now.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `url` | yes |  |
| `events` | yes |  |
| `label` | no | `None` |
| `active` | no | `1` |
| `name` | no | `None` |

### `kamra.webhooks.rotate_webhook_secret`

**POST** · permission: `Outbound Webhook: configure` · default roles: `System Manager`, `Hotel Admin`

Issue a new signing secret (returned once); the old one stops working.

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |
| `property` | no | `None` |

### `kamra.webhooks.delete_webhook`

**POST** · permission: `Outbound Webhook: configure` · default roles: `System Manager`, `Hotel Admin`

Remove a subscription and its delivery log.

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |
| `property` | no | `None` |

### `kamra.webhooks.webhook_deliveries`

**GET/POST** · permission: `Outbound Webhook: configure` · default roles: `System Manager`, `Hotel Admin`

The delivery log, newest first.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `webhook` | no | `None` |
| `status` | no | `None` |
| `limit` | no | `50` |

### `kamra.webhooks.delivery_detail`

**GET/POST** · permission: `Outbound Webhook: configure` · default roles: `System Manager`, `Hotel Admin`

One delivery with the exact payload that was (or will be) sent.

| Param | Required | Default |
| --- | --- | --- |
| `delivery` | yes |  |

### `kamra.webhooks.resend_delivery`

**POST** · permission: `Outbound Webhook: configure` · default roles: `System Manager`, `Hotel Admin`

Send a delivery again now - same event id, so the receiver can tell
it is the same event.

| Param | Required | Default |
| --- | --- | --- |
| `delivery` | yes |  |

### `kamra.webhooks.send_test_event`

**POST** · permission: `Outbound Webhook: configure` · default roles: `System Manager`, `Hotel Admin`

Send a signed `ping` to one endpoint right now and report the result.

| Param | Required | Default |
| --- | --- | --- |
| `name` | yes |  |
| `property` | no | `None` |


## External POS (room charges from a third-party POS)

> For a POS Integrator service user. ticket_id makes every posting idempotent.

### `kamra.pos_interface.pos_room_lookup`

**GET/POST** · permission: `Folio: post_from_pos` · default roles: `System Manager`, `Hotel Admin`, `Kamra Agent`, `POS Integrator`

In-house stays matching a room number and/or the guest's last name.
Only checked-in guests, only this property, only what a cashier needs to
confirm the charge: room, guest name, reservation and departure date.
Ask with a room or a last name (2+ letters) - never the whole list.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room` | no | `None` |
| `last_name` | no | `None` |

### `kamra.pos_interface.pos_post_room_charge`

**POST** · permission: `Folio: post_from_pos` · default roles: `System Manager`, `Hotel Admin`, `Kamra Agent`, `POS Integrator`

Post one POS ticket to an in-house guest's bill.

`ticket_id` is the idempotency key: the same ticket again returns the
first posting with duplicate=true. Name the stay by room (number or id)
and/or reservation. The billing rules choose the folio; anything with
alcohol (is_alcohol=1) always goes to the guest's own folio, never the
company's. Tax is the hotel's rule for the charge type, not the POS's.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `ticket_id` | yes |  |
| `amount` | yes |  |
| `description` | yes |  |
| `room` | no | `None` |
| `reservation` | no | `None` |
| `charge_type` | no | `'Food & Beverage'` |
| `is_alcohol` | no | `0` |
| `tax_rate` | no | `0` |
| `outlet_name` | no | `None` |


## Hotel phones (Phone board, wake-up calls, call charges, rates, extensions, emergency calls)

> The desk's side of the phone module. Numbers show partly hidden unless the user may settle calls.

### `kamra.phones.board`

**GET/POST** · permission: `Phone Extension: view_phones` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

Every room with a phone: the stay, permission, do not disturb, message
waiting, the next wake-up call (and a failed one), whether the room's
devices are online and on a call, and the last apply's result.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.phones.room_phone`

**GET/POST** · permission: `Phone Extension: view_phones` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

The room panel: the extension and its stay, the stay's wake-up calls
and this stay's calls.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room` | yes |  |

### `kamra.phones.set_room_phone`

**POST** · permission: `Phone Extension: handle_room_phones` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

Change a stay's call permission, do not disturb or message waiting,
and give the phone system the room at once.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room` | yes |  |
| `call_permission` | no | `None` |
| `dnd` | no | `None` |
| `message_waiting` | no | `None` |

### `kamra.phones.resync_room`

**POST** · permission: `Phone Extension: handle_room_phones` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room` | yes |  |

### `kamra.phones.resync`

**POST** · permission: `Phone Extension: manage_phones` · default roles: `System Manager`, `Hotel Admin`

Give the phone system everything again.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.phones.wakeups`

**GET/POST** · permission: `Phone Extension: view_phones` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

open: pending and calling, and failed ones nobody has handled; history: the rest.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `view` | no | `'open'` |
| `limit` | no | `200` |

### `kamra.phones.add_wakeup`

**POST** · permission: `Phone Extension: handle_room_phones` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

Book a wake-up call for a stay at the property's own time.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `reservation` | yes |  |
| `wake_at` | yes |  |
| `repeat` | no | `'Once'` |
| `note` | no | `''` |
| `source` | no | `'Desk'` |

### `kamra.phones.cancel_wakeup`

**POST** · permission: `Phone Extension: handle_room_phones` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `wakeup` | yes |  |

### `kamra.phones.mark_handled`

**POST** · permission: `Phone Extension: handle_room_phones` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

A missed wake-up call someone has dealt with (called or knocked).

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `wakeup` | yes |  |
| `note` | no | `''` |

### `kamra.phones.calls`

**GET/POST** · permission: `Phone Call: view_calls` · default roles: `System Manager`, `Hotel Admin`, `Finance`, `Front Desk`, `Night Auditor`

The call log, newest first. Numbers show their last four digits
hidden unless the user may settle calls.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `status` | no | `None` |
| `room` | no | `None` |
| `date_from` | no | `None` |
| `date_to` | no | `None` |
| `limit` | no | `300` |

### `kamra.phones.settle_call`

**POST** · permission: `Phone Call: settle_calls` · default roles: `System Manager`, `Hotel Admin`, `Finance`

A call left waiting (its bill was closed) or failed: charge it - to
the stay's open bill, or to an extra bill on the stay when the guest has
left - or waive it. Either way with the decision's reason.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `phone_call` | yes |  |
| `action` | yes |  |
| `note` | no | `''` |

### `kamra.phones.rates`

**GET/POST** · permission: `Phone Rate: manage_rates` · default roles: `System Manager`, `Hotel Admin`, `Finance`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.phones.save_rate`

**POST** · permission: `Phone Rate: manage_rates` · default roles: `System Manager`, `Hotel Admin`, `Finance`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `values` | yes |  |
| `phone_rate` | no | `None` |

### `kamra.phones.delete_rate`

**POST** · permission: `Phone Rate: manage_rates` · default roles: `System Manager`, `Hotel Admin`, `Finance`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `phone_rate` | yes |  |

### `kamra.phones.test_number`

**GET/POST** · permission: `Phone Rate: manage_rates` · default roles: `System Manager`, `Hotel Admin`, `Finance`

What a number is (zone, country), which rate it gets and what a call
of `seconds` answered seconds costs.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `number` | yes |  |
| `seconds` | no | `60` |
| `line` | no | `None` |

### `kamra.phones.extensions`

**GET/POST** · permission: `Phone Extension: view_phones` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.phones.save_extension`

**POST** · permission: `Phone Extension: manage_phones` · default roles: `System Manager`, `Hotel Admin`

Make or change an extension. A room or staff extension gets a SIP
password made by Kamra the first time.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `values` | yes |  |
| `phone_extension` | no | `None` |

### `kamra.phones.room_extensions`

**POST** · permission: `Phone Extension: manage_phones` · default roles: `System Manager`, `Hotel Admin`

An extension for every room that has none: its number is the room
number when that is digits only.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.phones.delete_extension`

**POST** · permission: `Phone Extension: manage_phones` · default roles: `System Manager`, `Hotel Admin`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `phone_extension` | yes |  |

### `kamra.phones.extension_secret`

**POST** · permission: `Phone Extension: manage_phones` · default roles: `System Manager`, `Hotel Admin`

The SIP password, to set up a device (a new one first with new=1,
which signs every device of the extension out). Logged.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `phone_extension` | yes |  |
| `new` | no | `0` |

### `kamra.phones.emergencies`

**GET/POST** · permission: `Phone Emergency Call: view_emergencies` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `open_only` | no | `0` |
| `limit` | no | `200` |

### `kamra.phones.acknowledge`

**POST** · permission: `Phone Emergency Call: view_emergencies` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `emergency_call` | yes |  |
| `note` | no | `''` |

### `kamra.phones.phone_system`

**GET/POST** · permission: `Phone Extension: manage_phones` · default roles: `System Manager`, `Hotel Admin`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.phones.save_phone_system`

**POST** · permission: `Phone Extension: manage_phones` · default roles: `System Manager`, `Hotel Admin`

The property's phone system: which connector, its address and login.
A blank password keeps the one stored. The address and the phone
options are IT's (System Manager): Kamra connects there from its own
server, and the options reach every phone.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `values` | yes |  |

### `kamra.phones.test_phone_system`

**POST** · permission: `Phone Extension: manage_phones` · default roles: `System Manager`, `Hotel Admin`

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |

### `kamra.phones.stays_in_house`

**GET/POST** · permission: `Phone Extension: view_phones` · default roles: `System Manager`, `Hotel Admin`, `Front Desk`, `Night Auditor`

In-house and arriving stays for the wake-up form's picker.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `query` | no | `''` |


## Hotel phones: what the phone system reports (calls, wake-up results, emergency calls, do not disturb)

> For a PBX Integrator service user. A call is keyed by the phone system's call id, so a repeat posts nothing.

### `kamra.pbx_api.call_finished`

**POST** · permission: `Phone Call: report_events` · default roles: `System Manager`, `PBX Integrator`

A finished call. Outgoing answered calls from a room with a stay are
priced and posted; the rest are recorded only.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `linkedid` | yes |  |
| `extension` | yes |  |
| `number` | yes |  |
| `answered_seconds` | no | `0` |
| `started_at` | no | `None` |
| `line` | no | `None` |
| `direction` | no | `'Outgoing'` |
| `disposition` | no | `''` |

### `kamra.pbx_api.wakeup_result`

**POST** · permission: `Phone Call: report_events` · default roles: `System Manager`, `PBX Integrator`

One wake-up attempt: answered, busy, no_answer or failed.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `wakeup` | yes |  |
| `result` | yes |  |
| `note` | no | `''` |

### `kamra.pbx_api.emergency`

**POST** · permission: `Phone Call: report_events` · default roles: `System Manager`, `PBX Integrator`

An emergency number was dialled. The phone system has already put
the call through; this tells the staff, with the room and guest. A
report sent again is the same alert: keyed by the call id (linkedid),
else by the extension, number and the phone system's own start time;
with neither, the same extension and number within two minutes is
the same call.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `extension` | yes |  |
| `number` | yes |  |
| `linkedid` | no | `None` |
| `started_at` | no | `None` |

### `kamra.pbx_api.set_dnd`

**POST** · permission: `Phone Call: report_events` · default roles: `System Manager`, `PBX Integrator`

Do not disturb set (1) or cleared (0) at a room's phone.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `extension` | yes |  |
| `on` | no | `1` |

### `kamra.pbx_api.resync_request`

**POST** · permission: `Phone Call: report_events` · default roles: `System Manager`, `PBX Integrator`

The phone system has just started and lost what Kamra gave it: queue a
resync (kamra.pbx.resync) so the rooms, departments and rules are back
within a minute, without waiting for the ten-minute check.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |


## Service accounts (scoped keys for connected apps)

> IT only. A key reaches only its scopes and properties; see Connected apps.

### `kamra.service_accounts.list_scopes`

**GET/POST** · roles: `System Manager`, `Administrator`

### `kamra.service_accounts.list_service_accounts`

**GET/POST** · roles: `System Manager`, `Administrator`

### `kamra.service_accounts.create_service_account`

**POST** · roles: `System Manager`, `Administrator`

A new service account. The secret is shown once, here.

| Param | Required | Default |
| --- | --- | --- |
| `account_name` | yes |  |
| `scopes` | yes |  |
| `properties` | yes |  |

### `kamra.service_accounts.rotate_service_account_key`

**POST** · roles: `System Manager`, `Administrator`

A new secret; the old one stops working now. Shown once.

| Param | Required | Default |
| --- | --- | --- |
| `account` | yes |  |

### `kamra.service_accounts.revoke_service_account`

**POST** · roles: `System Manager`, `Administrator`

Stop the account at once: its user is disabled and its secret
replaced, so the next call with the old key fails to sign in.

| Param | Required | Default |
| --- | --- | --- |
| `account` | yes |  |


## Connected apps (connect, pair, disconnect, property profile)

> pair is the one allow_guest endpoint here, rate-limited and logged; see Connected apps.

### `kamra.apps.preview`

**GET/POST**

The consent step: what the app is and what it asks for.

| Param | Required | Default |
| --- | --- | --- |
| `app_url` | yes |  |

### `kamra.apps.connect`

**POST**

Approve an app: a service account with exactly these scopes and
properties, a registry entry, its redirect address, and a one-time
pairing code (shown once).

| Param | Required | Default |
| --- | --- | --- |
| `app_url` | yes |  |
| `scopes` | yes |  |
| `properties` | yes |  |

### `kamra.apps.new_pairing_code`

**POST**

A fresh code for an app that has not paired yet; the old one stops.

| Param | Required | Default |
| --- | --- | --- |
| `app_id` | yes |  |

### `kamra.apps.disconnect`

**POST**

Off at once: the service account is revoked, the redirect address and
the staff tokens issued through it go, and the tile disappears.

| Param | Required | Default |
| --- | --- | --- |
| `app_id` | yes |  |

### `kamra.apps.list_apps`

**GET/POST**

### `kamra.apps.set_trust`

**POST** · roles: `System Manager`, `Administrator`

IT: allow unsigned (self-hosted) apps, replace the list of trusted
publisher keys (base64 Ed25519 public keys), and/or point Marketplace at
another signed catalog ("" for the default).

| Param | Required | Default |
| --- | --- | --- |
| `unsigned` | no | `None` |
| `keys` | no | `None` |
| `catalog_url` | no | `None` |

### `kamra.apps.pair` <Badge type='tip' text='public' />

**POST**

The one unauthenticated endpoint: the app trades its one-time code for
its key and secret. Every attempt that gets past the rate limit is in the
Agent Action Log. A refused attempt gets HTTP 403 and
{"error": "invalid_code"}.

| Param | Required | Default |
| --- | --- | --- |
| `code` | yes |  |
| `app_id` | yes |  |

### `kamra.apps.my_apps`

**GET/POST**

Paired apps in the switcher for the signed-in person: admins see every
one, staff the ones whose manifest names one of their roles. Apps whose
manifest sets "switcher": false are left out.

### `kamra.apps.property_profile`

**GET/POST**

Read-only branding and locale for one property: name, logo, address,
tax ID, currency, language, time zone, check-in and check-out times.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |


## Public (no auth - booking page, check-in)

> These are allow_guest endpoints: no token needed, rate-limited.

### `kamra.public_api.catalog_index` <Badge type='tip' text='public' />

**GET/POST**

Entry point for /book  -  how many properties, sites, or listings to show.

Several properties live: mode "properties" lists them, and the guest
picks one - /book?property=&lt;slug> (or /stay/&lt;slug>) calls back with
that property's slug and gets its own sites / listings / catalog.

| Param | Required | Default |
| --- | --- | --- |
| `property_slug` | no | `None` |

### `kamra.public_api.resolve_slug` <Badge type='tip' text='public' />

**GET/POST**

Resolve /stay/:slug to a listing or multi-listing site.

| Param | Required | Default |
| --- | --- | --- |
| `slug` | yes |  |

### `kamra.public_api.site_info` <Badge type='tip' text='public' />

**GET/POST**

Public site metadata for the login/boot screen.

demo_mode is true only on the seeded demo site (seed_demo sets the
`kamra_demo_mode` default), so a real install never advertises the
demo login accounts. The running version is public on purpose: it is
what a bug report and the login screen quote.

### `kamra.public_api.default_property` <Badge type='tip' text='public' />

**GET/POST**

Which Property the public booking engine (``/book``) should show.

Each Kamra deploy is single-tenant: one site = one hotel/villa. The
frontend used to hardcode the demo property name, which only worked
on the seeded demo site and broke the booking engine on every other
tenant (``Property &lt;name> not found`` / permission error for Guest).

Picks the Property with booking_engine_enabled=1; if none are flagged
(fresh install) or several are, falls back to the first Property so
the page still renders instead of hanging on a guest permission error.

### `kamra.public_api.showcase` <Badge type='tip' text='public' />

**GET/POST**

Everything the public booking page needs to render.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `listing_slug` | no | `None` |
| `location_slug` | no | `None` |

### `kamra.public_api.search_stay` <Badge type='tip' text='public' />

**GET/POST**

Availability + real quoted price per room type for the stay.

Each available row also carries `plans`: the stay quoted room only
(first) and with each meal plan, so the page lists real totals per plan. A valid
`voucher_code` discounts every quote, and each plan then keeps its
undiscounted `list_amount` for the strike-through; an invalid one is
ignored here (check_voucher tells the guest why).

`child_ages` (e.g. [3, 8, 13]) lets each room type's age bands decide who
is free, a child or an adult; without it `children` are all children.
Each row says whether the room type can take the party: `available`, a
`reason` when it cannot, and `needs_confirmation` when the party is above
what it sleeps but within the extra guests it allows by arrangement.
`rooms` ([{adults, children, child_ages}, ...]) evaluates multi-room availability.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `adults` | no | `2` |
| `children` | no | `0` |
| `listing_slug` | no | `None` |
| `location_slug` | no | `None` |
| `pets` | no | `0` |
| `child_ages` | no | `None` |
| `voucher_code` | no | `None` |
| `rooms` | no | `None` |

### `kamra.public_api.search_properties` <Badge type='tip' text='public' />

**GET/POST**

/book on a site with more than one live property: every room type that
can take the stay, with the same all-in price as search_stay.

`place` matches a property's name, city, state or address or a room
type's location (every word must appear). With a place lookup set up,
the place is also found on the map; without one, the first match is the
centre. `radius_km` (5/10/25/50, only when the operator switched it on)
adds everything that close to the centre. Coordinates come from the room
type, else its property. Properties with the booking page off never show.

| Param | Required | Default |
| --- | --- | --- |
| `check_in_date` | yes |  |
| `check_out_date` | yes |  |
| `place` | no | `None` |
| `adults` | no | `2` |
| `children` | no | `0` |
| `radius_km` | no | `None` |
| `child_ages` | no | `None` |

### `kamra.public_api.precheckin_info` <Badge type='tip' text='public' />

**GET/POST**

Stay summary for the pre-arrival check-in page.

| Param | Required | Default |
| --- | --- | --- |
| `token` | yes |  |

### `kamra.public_api.precheckin_submit` <Badge type='tip' text='public' />

**POST**

Retry a MariaDB snapshot conflict (1020), as create_booking does.

| Param | Required | Default |
| --- | --- | --- |
| `token` | yes |  |
| `id_type` | yes |  |
| `id_number` | yes |  |
| `email` | no | `''` |
| `nationality` | no | `''` |
| `address_line` | no | `''` |
| `city` | no | `''` |
| `eta` | no | `''` |
| `special_requests` | no | `''` |
| `signature` | no | `''` |
| `consent` | no | `0` |
| `id_image` | no | `''` |
| `address_image` | no | `''` |
| `occupants` | no | `''` |
| `gender` | no | `''` |
| `date_of_birth` | no | `''` |
| `postcode` | no | `''` |
| `country` | no | `''` |
| `foreign_details` | no | `''` |

### `kamra.public_api.precheckin_upload_id` <Badge type='tip' text='public' />

**POST**

The guest photographs their ID during pre-arrival check-in.

Deliberately NOT Frappe's upload_file. That endpoint would need the
site-wide `allow_guests_to_upload_files` setting, which opens
unauthenticated upload to the whole site; on its guest branch it sets
ignore_permissions and never sees a token, so it cannot tell whether this
guest owns this booking; and it takes is_private from the client - i.e.
it trusts the browser to protect an Aadhaar scan. Here the token is the
gate, the rate limit is real, and privacy is not negotiable.

Optional by design: nothing downstream requires a document. A guest with
a cracked camera or a bad lobby connection must still be able to
pre-register, so the submit gate never mentions this.

| Param | Required | Default |
| --- | --- | --- |
| `token` | yes |  |
| `data` | yes |  |

### `kamra.public_api.laundry_info` <Badge type='tip' text='public' />

**GET/POST**

Laundry price list + stay context for the in-stay guest page.
Read-only  -  the guest sees what things cost, never a folio.

| Param | Required | Default |
| --- | --- | --- |
| `token` | yes |  |

### `kamra.public_api.request_guest_laundry` <Badge type='tip' text='public' />

**POST**

In-house guest asks housekeeping to pick their laundry up. Written on
the guest's behalf by the governed agent  -  the guest never touches pricing
or the folio; staff count and price the bag at the door (status
'Requested', exactly where a staff-logged pickup lands).

| Param | Required | Default |
| --- | --- | --- |
| `token` | yes |  |
| `notes` | no | `''` |
| `express` | no | `0` |

### `kamra.public_api.guest_stay_info` <Badge type='tip' text='public' />

**GET/POST**

The guest's bill, the add-ons they can buy and the requests they sent,
for the self-service part of the check-in page.

| Param | Required | Default |
| --- | --- | --- |
| `token` | yes |  |

### `kamra.public_api.guest_pay` <Badge type='tip' text='public' />

**POST**

A gateway payment link for the balance, or a part of it. The money
posts to the folio when the gateway reports it paid (the payment-link
webhook), never on the page's word.

| Param | Required | Default |
| --- | --- | --- |
| `token` | yes |  |
| `amount` | no | `0` |

### `kamra.public_api.guest_add_addon` <Badge type='tip' text='public' />

**POST**

The guest buys an add-on from the catalogue. Priced from the catalogue
like an add-on chosen at booking, kept on the booking and posted to the
bill with its tax.

| Param | Required | Default |
| --- | --- | --- |
| `token` | yes |  |
| `experience` | yes |  |
| `qty` | no | `1` |

### `kamra.public_api.guest_book_session` <Badge type='tip' text='public' />

**POST**

The guest books places on an experience session from their stay link.
It is charged to their bill when they turn up, like the desk's booking.

| Param | Required | Default |
| --- | --- | --- |
| `token` | yes |  |
| `session` | yes |  |
| `adults` | no | `1` |
| `children` | no | `0` |

### `kamra.public_api.guest_request` <Badge type='tip' text='public' />

**POST**

The guest asks for something. It becomes a service ticket on the
Requests board, like one the desk logs.

| Param | Required | Default |
| --- | --- | --- |
| `token` | yes |  |
| `kind` | yes |  |
| `note` | no | `''` |

### `kamra.public_api.book` <Badge type='tip' text='public' />

**POST**

Create a Website booking. `source_tag` is the src / utm_source tag of
the booking link the guest came in on, kept on the reservation when the
property has booking links on (#560). An existing guest profile is reused when
both the phone and the full name match; staff verify at check-in.
The advance owed is computed from the property's
current payment policy and snapshotted onto the booking.

Instant mode (default): Confirmed when nothing is due now, else
Pending Payment with a hold window. Request to Book: Requested (no
inventory) until the host approves. A party above what the room sleeps,
within the extra guests it allows, is also Requested: the host confirms
the sleeping arrangement and agrees the price for them.

`rooms` ([{room_type, adults, children, meal_plan, child_ages}, ...])
supports booking multiple rooms in a single checkout transaction.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `room_type` | no | `''` |
| `check_in_date` | no | `''` |
| `check_out_date` | no | `''` |
| `guest_name` | no | `''` |
| `phone` | no | `''` |
| `email` | no | `''` |
| `adults` | no | `2` |
| `children` | no | `0` |
| `meal_plan` | no | `''` |
| `special_requests` | no | `''` |
| `addons` | no | `None` |
| `voucher_code` | no | `''` |
| `idempotency_key` | no | `''` |
| `pets` | no | `0` |
| `child_ages` | no | `None` |
| `marketing_consent` | no | `0` |
| `source_tag` | no | `''` |
| `rooms` | no | `None` |
| `bot_check_token` | no | `''` |

### `kamra.public_api.access_info` <Badge type='tip' text='public' />

**GET/POST**

Guest access instructions when gates pass (precheckin token).

| Param | Required | Default |
| --- | --- | --- |
| `token` | yes |  |

### `kamra.public_api.check_voucher` <Badge type='tip' text='public' />

**GET/POST**

Live promo-code feedback on the booking page. Never throws - returns
{ok, message, discount_type, value} so the guest sees a friendly note.

| Param | Required | Default |
| --- | --- | --- |
| `property` | yes |  |
| `code` | yes |  |
| `nights` | no | `1` |

### `kamra.public_api.hosting_enquiry` <Badge type='tip' text='public' />

**POST**

Hosting / implementation enquiry from kamrapms.com. Stored first (a lead is
never lost even without SMTP), then a best-effort email to the team.

Leads are System Manager-only and purged after
``hosting_enquiry_retention_months`` (default 24) unless status is Won.

Open only where site config ``kamra_hosting_enquiry`` is set (kamrapms.com):
a hotel's own site takes no leads for Kamra.

| Param | Required | Default |
| --- | --- | --- |
| `full_name` | yes |  |
| `email` | yes |  |
| `phone` | no | `''` |
| `property_name` | no | `''` |
| `rooms` | no | `0` |
| `city` | no | `''` |
| `message` | no | `''` |
| `country` | no | `''` |
| `interest` | no | `''` |

### `kamra.public_api.integration_request` <Badge type='tip' text='public' />

**POST**

The hub side of Marketplace requests (kamra.marketplace): a hotel asks
for an integration, votes "me too", or asks for Enterprise or a custom
build. One Hosting Enquiry per install and integration, tagged
integration-request; a second hotel asking for the same one is a vote.

Open only where site config ``kamra_hosting_enquiry`` is set, like
hosting_enquiry.

| Param | Required | Default |
| --- | --- | --- |
| `integration` | yes |  |
| `install_id` | yes |  |
| `full_name` | yes |  |
| `email` | yes |  |
| `title` | no | `''` |
| `kind` | no | `'Request'` |
| `vendor` | no | `''` |
| `why` | no | `''` |
| `urgency` | no | `''` |
| `would_pay` | no | `''` |
| `property_name` | no | `''` |
| `country` | no | `''` |
| `plan` | no | `''` |
| `version` | no | `''` |

### `kamra.public_api.integration_status` <Badge type='tip' text='public' />

**GET/POST**

Votes and status for up to 100 integration keys, for the cards.

| Param | Required | Default |
| --- | --- | --- |
| `integrations` | yes |  |
