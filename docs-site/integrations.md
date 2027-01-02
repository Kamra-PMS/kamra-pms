# Integrations

::: tip The Kamra integration promise
**API access on day one, no extra fee.** Every screen in Kamra runs on the
same REST API you can call. You don't need an "interface licence" or a
partner agreement. Your hotel, your developer or your vendor can connect
on day one, without Kamra staff.
:::

Kamra is open source and runs on Frappe. Each integration below uses the
same governed functions as the front desk. The rules are the same however
a call arrives:

- role checks;
- property scope;
- prices and tax decided by the server;
- the audit log.

## At a glance

| Integration | Direction | How | Set up in |
| --- | --- | --- | --- |
| [REST API keys](#rest-api) | in | `POST /api/method/kamra.*` with a token | Developers |
| [AI agents (MCP)](#ai-agents-mcp) | in | `/mcp` with OAuth, or the stdio sidecar | Settings → AI access (MCP) |
| [Outbound webhooks](#outbound-webhooks) | out | Signed JSON `POST` per event | Settings → Webhooks |
| [External POS room charges](#external-pos-room-charges) | in | `kamra.pos_interface.*` | Staff & access + Developers |
| [Channel manager (OTAs)](#channel-manager) | both | Channex, Nestiz, STAAH, AioSell adapters | Revenue → Channel Manager |
| [Payment links](#payments) | both | Gateway API out, gateway webhook in | Settings → Payments |
| [Door locks](#door-locks) | out | Adapter interface (bring a connector) | Settings → Front Desk |
| [Phone systems (PBX)](#phone-systems-pbx) | both | Adapter interface out (Asterisk built in), `kamra.pbx_api.*` in | Phones → Phone system |
| [Accounting export](#accounting-export) | out | Closed invoices with tax columns | Finance → Accounting Export |
| [ERPNext / Frappe HR](/self-hosting/erpnext-hr) | both | Same site, same database | - |

## REST API

Every whitelisted function is an endpoint:

```
POST https://YOUR-SITE/api/method/kamra.api.front_desk_snapshot
Authorization: token <api_key>:<api_secret>
Content-Type: application/json

{"property": "Your Property"}
```

An API key belongs to a user and acts with exactly that user's roles and
properties. For a service integration:

1. Create a user for it.
2. Give the user only the role it needs.
3. Limit the user to its property under Settings → Staff & access.

IT then issues the key on the **Developers** page.

See [REST API basics](/api) and the full [REST API reference](/api-reference).

## AI agents (MCP)

Staff connect Claude, or any MCP client, to `https://YOUR-SITE/mcp`. They
sign in with OAuth as themselves. The agent sees only the tools their role
and the property's modules allow. Every write goes through the same
function as the UI. See [Connect your AI](/ai-and-mcp) and the
[MCP tool reference](/mcp-tools).

## Outbound webhooks

Use webhooks so another system hears about changes as they happen,
instead of asking Kamra for them on a timer. Examples:

- a door-lock middleware;
- a CRM;
- a data warehouse;
- a housekeeping app;
- a revenue tool.

**Set up:** a Hotel Admin (or IT) opens **Settings → Webhooks**, then:

1. Click **Add webhook**.
2. Enter an `https://` URL.
3. Pick the events.
4. Copy the **signing secret**. It is shown once. You can rotate it any
   time.

**Send test** sends a signed `ping` and shows the result.

Subscriptions are **per property**. An endpoint only receives events for
its own property.

### Events

| Event | Fires when |
| --- | --- |
| `reservation.created` | A booking is made from any source: desk, booking engine, OTA, AI agent or import. CSV imports are muted. |
| `reservation.modified` | Any of these change: dates, room, room type, party size, rate, meal or rate plan, guest name, company, or status (for example Confirmed to No Show). The payload lists `changes` as `[old, new]`. |
| `reservation.cancelled` | A booking is cancelled. |
| `guest.checked_in` | A stay is checked in. |
| `guest.checked_out` | A stay is checked out. |
| `folio.posted` | A charge is posted to a guest, company or group folio. This covers desk charges, POS, external POS, laundry, banquet billing and deposit withholds. The night audit's room nights are summed in `night_audit.closed` instead. |
| `night_audit.closed` | The night audit closes a business date. |
| `folio.charge_voided` | A charge line is voided off an open folio. Carries the line as it was and the reason. |
| `folio.discount_applied` | A discount, promo code or allowance posts to a folio. One event per line (a discount over several tax rates posts several lines). An allowance waiting for approval sends `approval.requested` first and this one once it is approved. |
| `folio.refunded` | Money is refunded on a folio: an over-payment, an advance or a security deposit. |
| `rate.overridden` | A rate is typed in by hand: a stay's nightly rate on a room move (`scope: "stay"`), or a room type's rate for dates set by a Revenue Manager (`scope: "room_type"`; the Rate calendar sends one for each night it sets, with `start_date` equal to `end_date`, and for a percentage `rate` is what that percentage makes of the BAR), or the nights a Revenue Manager priced one by one on a new booking (`scope: "night"`). |
| `approval.requested` | An allowance or discount above the approval line waits for a manager. When a [connected app takes over approvals](/connected-apps#take-over-approvals), also a POS void (`type: pos_void`), a till variance (`cash_variance`) or a vendor bill (`vendor_bill`) waiting for that app. |
| `approval.decided` | A manager approves or rejects it. `status` is `Approved` or `Rejected`. |
| `deposit.received` | An advance or a security deposit is taken. |
| `deposit.refunded` | An advance still held for an arrival, or a security deposit, is refunded. `folio.refunded` fires for the same refund too. |
| `ar.bill_created` | A bill moves to a company's city ledger account: a checkout to the company or a direct AR invoice. |
| `ar.payment_recorded` | A company's payment is recorded on its account, with what it paid. |
| `ar.payment_reversed` | A company's payment is reversed (a bounced cheque, money put on the wrong account). The bills it paid are owed again (`reopened`). |
| `cashier.session_closed` | A cashier counts the drawer and closes the till. |
| `group.block_released` | A group's cutoff passes and its unpicked rooms go back on sale. |

Every event is sent once, from the one function that makes the change,
inside the same transaction. A change that rolls back sends nothing.
Amounts are in the property's currency (`currency`) and always positive;
the event name says which way the money moved.

### Payload

```json
{
  "id": "evt_6f1c9b0e0c4a4d8f9a7f3f5b2a1c0d9e",
  "event": "guest.checked_in",
  "api_version": 1,
  "created_at": "2026-10-19T14:02:11",
  "property": "Kamra Demo Palace",
  "data": {
    "reservation": "RES-2026-00042",
    "status": "Checked In",
    "guest_name": "Asha Rao",
    "room_type": "Kamra Demo Palace-DLX",
    "room": "Kamra Demo Palace-204",
    "room_number": "204",
    "check_in_date": "2026-10-19",
    "check_out_date": "2026-10-21",
    "nights": 2, "adults": 2, "children": 0,
    "amount_after_tax": 11800.0, "currency": "INR",
    "changes": {"status": ["Confirmed", "Checked In"]}
  }
}
```

### Sample payloads

Only `data` is shown; the envelope is the same for every event.

`folio.charge_voided`

```json
{"folio": "FOL-2026-00311", "folio_type": "Guest", "reservation": "RES-2026-00042",
 "charge": {"row": "a1b2c3d4e5", "posting_date": "2026-10-19", "charge_type": "Minibar",
            "description": "Minibar", "amount": 450.0, "tax_rate": 18.0},
 "reason": "Posted to the wrong room", "currency": "INR", "balance": 11800.0}
```

`folio.discount_applied`

```json
{"folio": "FOL-2026-00311", "folio_type": "Guest", "reservation": "RES-2026-00042",
 "amount": 1000.0, "tax_rate": 12.0, "reason": "Discount 10%: repeat guest",
 "serial": "ALW-2026-00017", "approved_by": "manager@hotel.example",
 "allowance_request": "ALR-2026-00017", "currency": "INR", "balance": 10680.0}
```

`folio.refunded`, `deposit.received`, `deposit.refunded`

```json
{"folio": "FOL-2026-00311", "folio_type": "Guest", "reservation": "RES-2026-00042",
 "payment": {"row": "f6e5d4c3b2", "kind": "Refund", "mode": "Cash",
             "posting_date": "2026-10-21", "amount": 2000.0,
             "reference": "Security deposit refund SD-2026-00008"},
 "currency": "INR", "balance": 0.0}
```

For `deposit.received`, `payment.kind` is `Advance` or `Security Deposit`.

`rate.overridden`

```json
{"scope": "stay", "reservation": "RES-2026-00042", "room_type": "Kamra Demo Palace-STE",
 "room": "Kamra Demo Palace-301", "rate": 7500.0, "start_date": "2026-10-19",
 "end_date": "2026-10-21", "previous_amount": 11800.0, "amount_after_tax": 16800.0,
 "reason": "Upgrade agreed with the guest", "currency": "INR"}
```

```json
{"scope": "night", "reservation": "RES-2026-00043", "room_type": "Kamra Demo Palace-DLX",
 "room": "Kamra Demo Palace-204", "start_date": "2026-12-01", "end_date": "2026-12-03",
 "nights": [{"date": "2026-12-01", "price": 120.0}], "amount_after_tax": 230.0,
 "reason": null, "currency": "INR"}
```

```json
{"scope": "room_type", "season": "SEAS-00031", "room_type": "Kamra Demo Palace-DLX",
 "rate": 6200.0, "start_date": "2026-12-24", "end_date": "2026-12-31",
 "days_of_week": null, "reason": "Holiday demand", "currency": "INR"}
```

`approval.requested`, `approval.decided`

```json
{"approval": "ALR-2026-00017", "type": "allowance", "status": "Approved",
 "folio": "FOL-2026-00311", "reservation": "RES-2026-00042", "amount": 1000.0,
 "tax_rate": 12.0, "reason": "Service recovery", "reason_code": "SVC",
 "requested_by": "desk@hotel.example", "channel": "Desk",
 "decided_by": "manager@hotel.example", "decision_note": null,
 "serial": "ALW-2026-00017", "currency": "INR"}
```

On `approval.requested`, `status` is `Pending` and the decision fields are null.

`ar.bill_created`

```json
{"account": "CLA-00004", "company": "Acme Travel", "folio": "FOL-2026-00311",
 "folio_type": "Company", "reservation": "RES-2026-00042",
 "invoice_date": "2026-10-21", "due_date": "2026-11-20", "amount": 11800.0,
 "account_balance": 45200.0, "currency": "INR"}
```

`ar.payment_recorded`

```json
{"account": "CLA-00004", "company": "Acme Travel", "payment": "CLE-2026-00123",
 "posting_date": "2026-11-05", "mode": "Bank Transfer", "reference": "UTR 88231",
 "amount": 20000.0,
 "applied": [{"folio": "FOL-2026-00311", "amount": 11800.0},
             {"folio": "FOL-2026-00290", "amount": 8200.0}],
 "unapplied": 0.0, "account_balance": 25200.0, "currency": "INR"}
```

`ar.payment_reversed`

```json
{"account": "CLA-00004", "company": "Acme Travel", "payment": "CLE-2026-00123",
 "reversal": "CLE-2026-00131", "posting_date": "2026-11-09",
 "reference": "UTR 88231", "reason": "REV-BOUNCE: Cheque returned unpaid",
 "amount": 20000.0,
 "reopened": [{"folio": "FOL-2026-00311", "amount": 11800.0},
              {"folio": "FOL-2026-00290", "amount": 8200.0}],
 "unapplied_removed": 0.0, "account_balance": 45200.0, "currency": "INR"}
```

`cashier.session_closed`

```json
{"session": "CS-2026-00201", "business_date": "2026-10-21",
 "user": "desk@hotel.example", "closed_by": "desk@hotel.example",
 "opened_at": "2026-10-21 07:01:12", "closed_at": "2026-10-21 15:04:40",
 "opening_float": 5000.0, "expected_cash": 18450.0, "counted_cash": 18400.0,
 "variance": -50.0, "variance_status": null, "currency": "INR"}
```

`group.block_released`

```json
{"group_booking": "GRP-2026-00012", "group_name": "Annual Offsite",
 "check_in_date": "2026-12-10", "check_out_date": "2026-12-12",
 "cutoff_date": "2026-11-25", "rooms_released": 6,
 "blocks": [{"room_type": "Kamra Demo Palace-DLX", "rooms_released": 4},
            {"room_type": "Kamra Demo Palace-STE", "rooms_released": 2}]}
```

A payload contains only the record of the subscription's own property.
Webhooks **never** send guest phone numbers, emails, ID documents or
check-in tokens. If you need guest details, fetch them with the REST API
under a key whose role allows it.

### Headers and signature

| Header | Value |
| --- | --- |
| `X-Kamra-Event` | The event name |
| `X-Kamra-Event-Id` | `id` from the body. It stays the same across retries and resends, so use it to drop duplicates. |
| `X-Kamra-Delivery` | The delivery-log row |
| `X-Kamra-Timestamp` | Unix seconds when this attempt was sent |
| `X-Kamra-Signature` | `sha256=` followed by the HMAC-SHA256 of `"{timestamp}.{raw body}"`, keyed with your secret |

To verify a delivery:

1. Compute the signature over the **raw** request body. Don't parse the
   JSON and re-serialise it first.
2. Compare the signatures in constant time.
3. Reject timestamps older than 5 minutes.

```python
import hashlib, hmac, time

def verify(secret: str, body: bytes, timestamp: str, signature: str) -> bool:
    if abs(time.time() - int(timestamp)) > 300:
        return False
    expected = "sha256=" + hmac.new(
        secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature)
```

```js
// Node.js (Express: use express.raw({ type: "application/json" }))
const crypto = require("crypto")
function verify(secret, rawBody, timestamp, signature) {
  if (Math.abs(Date.now() / 1000 - Number(timestamp)) > 300) return false
  const expected = "sha256=" + crypto.createHmac("sha256", secret)
    .update(`${timestamp}.`).update(rawBody).digest("hex")
  return expected.length === signature.length &&
    crypto.timingSafeEqual(Buffer.from(expected), Buffer.from(signature))
}
```

### Delivery, retries and the log

The event is recorded in the same database transaction as the change.
Kamra sends it after that change is saved. A booking that fails to save
never sends an event, and a slow receiver never slows the front desk.

Reply with any **2xx** within **10 seconds**. Anything else counts as a
failure and is retried:

- **Counted as a failure:** another status, a timeout, a network error, or
  a redirect (redirects are not followed).
- **Retry schedule:** after 1 min, 5 min, 30 min, 2 h and 6 h. That is 6
  attempts over about 8.5 hours.
- **After the last attempt:** the delivery is marked **Failed**.

**Settings → Webhooks → Delivery log** shows, for each delivery:

- the event and its status;
- the HTTP code;
- the number of attempts;
- the last error;
- the exact payload.

**Resend** sends a delivery again with the same event id.

### Security

- **HTTPS only.** Plain `http://` is accepted only on a developer-mode site.
- **No internal addresses.** Kamra refuses URLs whose host resolves to a
  private, loopback, link-local (cloud metadata), CGNAT, multicast or
  reserved address. It also refuses credentials in the URL. It checks
  when you save the URL and again before every send, so a DNS change
  can't redirect deliveries into your network.
- **Protected secret.** The secret is stored encrypted, shown once and
  never written to logs.
- **Managed by admins only.** Only Hotel Admin and System Manager can
  manage webhooks. A Hotel Admin limited to some properties sees only
  those properties' webhooks.

Self-hosters testing with a receiver on the same machine can set
`"kamra_webhooks_allow_private": 1` in `site_config.json`. **Never** set it
in production.

## External POS room charges

Use this when a restaurant, bar or spa runs its own POS, not Kamra's. It
lets the POS post a ticket to an in-house guest's bill. The charge goes
through the same posting function as the front desk, with the same rules:

- the company billing rules pick the folio;
- the country pack decides the tax;
- alcohol (`is_alcohol: 1`) **always** goes to the guest's own folio,
  never a Company or Group folio.

**Set up:**

1. In **Settings → Staff & access**, create a user for the POS. Give it
   only the **POS Integrator** role, and limit it to this property.
2. IT issues the user's API key on **Developers**.
3. Optional: set a ceiling per ticket in **Settings → F&B → External
   POS**.

**Find the guest.** Only checked-in guests are returned, with the minimum
a cashier needs to confirm the charge:

```
POST /api/method/kamra.pos_interface.pos_room_lookup
{"property": "Your Property", "room": "204"}
→ [{"reservation": "RES-2026-00042", "room_number": "204",
    "guest_name": "Asha Rao", "check_out_date": "2026-10-21",
    "corporate": false, "room": "Your Property-204"}]
```

Search by `room` (number or id), `last_name` (2 or more letters), or both.
Kamra never returns the whole in-house list.

**Post the ticket:**

```
POST /api/method/kamra.pos_interface.pos_post_room_charge
{"property": "Your Property", "room": "204", "ticket_id": "BAR-1042",
 "amount": 1450, "description": "Rooftop bar", "charge_type": "Food & Beverage",
 "is_alcohol": 1, "outlet_name": "Rooftop bar"}
→ {"ok": true, "duplicate": false, "folio": "FOLIO-2026-00077",
   "folio_type": "Guest", "amount": 1450.0, "balance": 9120.0, ...}
```

- **`ticket_id` is the idempotency key** for the property.
  - Sending the same ticket again returns the first posting with
    `"duplicate": true`. Nothing is charged twice, even if two requests
    arrive at the same moment.
  - Reusing a ticket number for a different amount or stay is refused.
- **`charge_type`** must be one of: `Food & Beverage`, `Minibar`,
  `Laundry`, `Spa`, `Misc`. Room nights, fees and allowances stay with the
  hotel.
- **These are refused:**
  - a guest who is not checked in;
  - a room at another property;
  - an amount of zero or less;
  - a tax rate the country doesn't use;
  - an amount over the property's limit.
- **Every posting** appears as an *External POS Charge* record and in the
  Activity log, with the POS user who sent it. Subscribers also get a
  `folio.posted` webhook.

MCP clients have the same pair as the `pos_room_lookup` and
`pos_post_room_charge` tools.

## Channel manager

Kamra pushes availability and rates to OTAs, and receives their bookings,
through Channex.io, Nestiz, STAAH or AioSell. See
[Channel manager (OTA sync)](/channel-manager).

## Payments

Advances and folio balances can be paid by payment link. This is
available where the country pack supports a gateway, for example
Razorpay or Cashfree in India, or Mercado Pago in Argentina. The gateway calls Kamra back with a signed
webhook, and Kamra records the payment on the folio. Set it up in
**Settings → Payments**.

## Door locks

Kamra does not ship a lock vendor connector yet. It defines the interface
one plugs into, `kamra/door_lock.py`:

```python
from kamra.door_lock import DoorLockAdapter, KeyRequest, KeyResult

class AcmeAdapter(DoorLockAdapter):
    key = "acme"
    label = "Acme Locks (cloud)"
    supports_mobile_keys = True

    def issue_key(self, request: KeyRequest) -> KeyResult:
        # request.room_number, request.valid_from / valid_to, request.key_count
        ...
        return KeyResult(ok=True, adapter=self.key, key_ids=["card-881"])

    def revoke_keys(self, property, reservation, room) -> KeyResult:
        ...
        return KeyResult(ok=True, adapter=self.key)
```

Register the connector from your own Frappe app's `hooks.py`:

```python
kamra_door_lock_adapters = {"acme": "acme_kamra.locks.AcmeAdapter"}
```

Then pick it under **Settings → Front Desk → Door locks**. The built-in
`manual` adapter is the default: staff encode cards at the vendor's
encoder, and the desk gets an instruction to show.

A connector must follow these rules:

- **It never decides who gets a key.** Kamra calls it after check-in.
- **It gets only what it needs:** the room, the stay window and a key
  count. It never gets guest contact details or ID documents.
- **Credentials stay in its own encrypted settings.**
- **A failure comes back as a result**, `KeyResult(ok=False, message=...)`.
  It must never raise into check-in.

If you'd rather not run code inside Kamra, build the connector as
middleware outside it instead. Subscribe it to the `guest.checked_in` and
`guest.checked_out` webhooks.

## Phone systems (PBX)

Kamra runs a hotel's phones the way a PMS does with a hotel phone system: Kamra decides, the phone system obeys and
reports back. Staff work in the **Phones** app: the Phone board, wake-up calls, calls and charges, call rates,
extensions and emergency calls. The meanings follow the PMS-to-PBX practice most hotel phone systems speak: a stay's
call permission (internal only, local, national, international), do not disturb, message waiting, wake-up results and
charges posted to the stay.

**Out to the phone system** goes through an adapter, `kamra/pbx.py`. Kamra ships `none` and `asterisk`
(`kamra/pbx_asterisk.py`, over ARI; the Asterisk files a hotel needs are on [Asterisk for Kamra](/phones-asterisk)).
Another phone system plugs in the way a door lock does:

```python
from kamra.pbx import PbxAdapter, PbxResult, RoomLine, ExtensionLine, WakeupRing

class AcmeAdapter(PbxAdapter):
    key = "acme"
    label = "Acme PBX"

    def apply_room(self, line: RoomLine) -> PbxResult:
        # line.extension, line.display_name, line.level (0-3), line.dnd, line.reset (a new stay)
        ...
        return PbxResult(True, self.key)

    def apply_extension(self, line: ExtensionLine) -> PbxResult: ...   # staff and departments
    def ring_wakeup(self, ring: WakeupRing) -> PbxResult: ...          # one attempt; the result comes back in
```

```python
# your app's hooks.py
kamra_pbx_adapters = {"acme": "acme_kamra.pbx.AcmeAdapter"}
```

Pick it under **Phones → Phone system**. The rules are the door lock's: the adapter is called after Kamra has
decided and never changes a stay; it gets only what a phone needs; its credentials stay on the encrypted Phone System
record; a failure comes back as `PbxResult(ok=False, message=...)` and never stops a check-in. An adapter may refuse
settings it can't use safely with a classmethod `check_system(system)` that calls `frappe.throw`; it runs when the Phone
System is saved.

**The phone system's address** is set by IT (System Manager) alone, as are the phone options, since Kamra's server
connects to that address. It is `http://` or `https://` with no login, `?` or `#` in it, and Kamra refuses this
server itself (loopback), link-local and cloud metadata addresses, when the address is saved and again at every
connect, so a name that later resolves elsewhere is refused too. An error reply is shown by its status alone. A
private address (`10.x`, `172.16-31.x`, `192.168.x`, `fc00::/7`) is refused too, unless the server is the hotel's own and
says so: `"kamra_pbx_allow_private": 1` in `site_config.json` (`bench --site <site> set-config kamra_pbx_allow_private 1`),
the usual case, since a hotel's phone system is on its own network. Never set it on a server that runs other hotels.

**In from the phone system**: an API key for a user with only the **PBX Integrator** role and access to the property.

| Call | What the phone system reports |
| --- | --- |
| `kamra.pbx_api.call_finished` | A finished call: `linkedid` (its own id, one record per call), `extension`, `number`, `answered_seconds`, `started_at`. An answered outside call from a room with a stay is priced from the call rates and posted to the stay as **Telephone**; a repeat posts nothing. |
| `kamra.pbx_api.wakeup_result` | One wake-up attempt: `wakeup`, `result` (`answered`, `busy`, `no_answer`, `failed`). |
| `kamra.pbx_api.emergency` | An emergency number was dialled: `extension`, `number`, and `linkedid` or `started_at` (the phone system's own time of the call), which a retry sends again. The desk is alerted with the room and guest, once: a report sent again is the same alert, and with neither id nor time, the same extension and number within two minutes is the same call. |
| `kamra.pbx_api.set_dnd` | Do not disturb set or cleared at a room's phone. |
| `kamra.pbx_api.resync_request` | The phone system has started: Kamra gives it every room and department again. |

## Accounting export

The **Accounting Export** screen (Finance, under Books) gives every
closed invoice in a date range as rows you can download. The API call is
`kamra.accounting.export_invoices`. The tax columns come from the country
pack: CGST/SGST in India, a single tax column in VAT countries. The rows
are ready for your books, for example Tally, Zoho Books or ERPNext. If ERPNext
is installed on the same site, see [ERPNext & Frappe HR](/self-hosting/erpnext-hr).

## Asking for an integration

Can't find what you need in **Marketplace**? Search for it, then press
**Request this integration**. Say what you need, which vendor, why, how
soon, and whether your hotel would pay for it. If another property on your
site already asked, press **Me too** instead.

The request goes to the Kamra team at kamrapms.com with your name and
email, the property name and country, your plan and your Kamra version.
A copy stays in the Activity log. If kamrapms.com can't be reached, the
request waits on your site and is sent again every 15 minutes. The card
then shows how many hotels asked and where it stands: Received, Planned,
In progress or Available.

To keep requests on your own server, turn off **Send integration requests
to the Kamra team** in Marketplace. A request then opens a prefilled
GitHub issue instead, and nothing is sent until you submit it there.
