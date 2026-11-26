# Beds24 API V2

The Beds24 adapter connects a saved TravigoPMS property to one Beds24
property. Connection setup, room mapping and OTA activation are separate
steps. This implementation does not create a Beds24 account, activate an
OTA channel, change the provider name shown in an OTA, or switch on a
public booking page.

Open **Settings → Integrations → Beds24** at the in-app route
`/settings/integrations/beds24` for IT-only credential setup and checks.
Hotel administrators use **Revenue → Sales Channels** (`/sales-channels`)
for saved status and mock OTA requests. Guest communications remain on
their separate `/channels` screen. Deployments served under `/kamra`
prefix these routes with `/kamra`.

The protocol follows the [official API V2 specification](https://beds24.com/api/v2/apiV2.yaml).
See also [Beds24 API V2 guidance](https://help.beds24.com/hc/en-gb/articles/50944934190353-API-V2),
the [PMS and Booking.com connection guide](https://wiki.beds24.com/index.php/PMSs:_How_to_connect_to_Beds24_and_use_Booking.com_via_API_V2)
and [Agoda setup](https://wiki.beds24.com/index.php/Agoda.com).

## Bind the connection before adding credentials

An IT administrator creates a **PMS Company**, assigns the existing
**Property** to that company, then saves a **Channel Manager Connection**
with provider **Beds24**, the exact Company and Property, and Beds24's
numeric property ID. **PMS Company** is the tenant owner; **Corporate
Account** remains a guest-billing account.

The saved Company, Property, provider and external property ID form an
immutable credential binding. A connection with a missing, disabled or
mismatched binding is refused before a password is read or a request is
made. Create a separately reviewed connection to use a different binding;
do not repurpose an existing credential row. Legacy rows with secrets but
no binding need explicit migration, rather than an inferred tenant.

Hotel-facing requests and status need the **Hotel Admin** role and
explicit Frappe User Permissions for both the Company and Property.
The credential setup screen and preflight remain IT-only. Scope checks apply
to mappings, outbox state, booking inbox/state and DEV snapshots, even
when legacy strict property scoping is off. Background access is accepted
only from a Frappe worker job.

Store the credential only in the connection's encrypted Frappe Password
field. **API Key / Password** supports a read-only token; writes require
**Beds24 Refresh Token** with the appropriate inventory scope. The
adapter obtains short-lived tokens on the server, uses `expiresIn`, and
retries authentication once on a confirmed 401. Never put a credential in
a URL, frontend setting, fixture, log, email or support request.

Requests use only `https://beds24.com/api/v2`; endpoint overrides and
redirects are refused. Begin with property-scoped `read:properties`,
`read:inventory` and `read:bookings`. Add `write:inventory` only for an
approved publishing test. Personal or financial booking scopes are not
needed for the minimized DEV snapshot; do not grant broad account,
delete or write-booking access for this adapter.

## Check and map the property

An IT administrator runs the saved connection's **Read-only preflight**
before activating it; the Hotel Admin business role cannot run this check.
This performs Beds24 GETs and stores only the API-confirmed currency in
the local connection. It does not enable synchronization. Beds24 does
not supply a property time zone in the used response: confirm its IANA
time zone manually, and ensure it matches the TravigoPMS property.

Import the mapping preview and review each room and daily-price slot.
The external room ID is Beds24's numeric room ID. The external rate ID
is **`<roomId>:priceN`**, where N is 1 through 16; `price1` alone is not
unique across rooms. The mapped price must have the same occupancy basis
as the local rate, and linked prices require review. Preflight also
checks currency, room ownership, physical room count and capacity. A
successful property read alone does not establish these mappings.

### Publishing limits

- Dated, mapped nightly prices use the existing **Channel ARI Outbox**.
  Only fields and dates confirmed accepted are remembered. A known
  retryable remainder is retried separately; an unresolved write outcome
  stops for reconciliation instead of a blind repeat.
- **Inventory Contract Verified** defaults off. Leave it off until a
  controlled contract test proves how `numAvail` interacts with Beds24
  bookings and overrides. The adapter does not assume that a returned
  availability count can be subtracted or sent back unchanged.
- Stop-sell and room-wide restrictions need a separately verified
  contract. The adapter does not treat a null daily price as a reliable
  closure, or translate rate-plan restrictions into a whole-room blackout.
- Beds24 API credit headers pause work when the shared allowance is
  exhausted. Calendar payloads are bounded and reconciled against GETs
  after partial or uncertain responses.

Keep **Active**, **Enable Beds24 Booking Import** and the inventory
verification gate off until the corresponding DEV checks are complete.
This source change is not evidence of a live write or OTA certification.

## Booking receive, change and cancellation

The dedicated webhook is:

```text
POST /api/method/kamra.beds24_bookings.webhook?connection=CMC-XXXXX
X-Webhook-Secret: <configured server-side secret>
```

Configure the secret as a Beds24 custom header, not a query parameter.
The endpoint authenticates it with a constant-time comparison and queues
only booking IDs. It does not persist the raw body, guest details or
payment data. A worker GETs the canonical booking before applying it.
The legacy channel-manager webhook dispatches Beds24 to this same path.

Reservations use a namespaced reference
`B24:<beds24PropertyId>:<bookingId>`. Modified timestamps and snapshot
fingerprints make duplicates harmless and ignore older revisions.
Cancellation tombstones prevent an old booking from being reinstated;
automatic cancellation does not issue credits or refunds.

The repair poller uses explicit statuses `confirmed`, `new`, `request`,
`inquiry`, `cancelled` and `black`, with bounded `modifiedFrom` and
`modifiedTo` windows, overlap and complete-page checkpoints. Set
**Initial Booking Sync From (UTC)** deliberately before enabling import.
Unknown statuses, group or multi-room quantities, black bookings,
unmapped rooms, conflicting revisions and cancellations of a stay in
progress go to **NeedsReview**. Capacity refusal preserves a requested
reservation for staff review instead of silently dropping the booking.

## Minimized DEV preview and snapshot

The DEV helper is deliberately limited to Beds24 property **370692**.
It requires an isolated site with:

```json
{
  "developer_mode": 1,
  "beds24_dev_company": "<authorized PMS Company name>",
  "beds24_dev_property": "<authorized Property name>"
}
```

The values must exactly match the saved connection. An administrator
must verify that this is the intended DEV tenant; a similarly named
hotel or an external Admin DEV identifier is not a substitute for a
Frappe Property name. Configure the credential through the secure server
store, rather than pasting it into a command or a fixture.

Call `kamra.beds24_import.dry_run(connection, start, end, max_pages=3)`
for an inclusive window of at most seven days. The result reports each
dataset's actual outcome, including forbidden, unavailable, rate-limited
or truncated results. It does not assume that documented scopes have
been granted. The preview contains only:

| Dataset | Retained data |
| --- | --- |
| Token details | Scope names and property restriction, never a token |
| Property and room types | IDs, names, currency, quantities and capacities |
| Daily-price rules | Room and price-slot identity, occupancy basis and linkage |
| Calendar | Dated price slots and raw `numAvail` |
| Bookings | IDs, room IDs, status, dates, revision time and occupancy |

Each dataset is bounded to 500 records and at most three pages. Bookings
are selected by arrival in the requested window, not as a complete stay
ledger. No guest identity, contact, card, invoice or payment data is
included.

The response's separate `mapping_review` compares explicit saved links,
unmatched entries, conflicts and exact-name candidates. It also lists
canonical booking-reference collisions or replay candidates using only
reservation IDs and status. These are review hints, not automatic links
or proof that two booking revisions are equivalent. This local comparison
is excluded from the immutable snapshot and its digest.

To stage a reviewed preview, an IT administrator must separately enable
`beds24_dev_import_enabled`. **POST** `apply_preview` reauthorizes the binding,
re-reads the source and checks the canonical preview digest under a lock.
An unchanged digest creates one immutable **Beds24 DEV Snapshot**;
repeating it returns the existing snapshot. A changed source requires a
new preview.

**Staged is not an operational PMS import.** This path creates no Room
Types, physical Rooms, rates, inventory, reservations or outbound
mappings, and overwrites no existing PMS records. Daily prices cannot
establish a global BAR price; physical room numbers and the inventory
contract still require proof. Any later operational import needs a
reviewed mapping and deduplication plan first. The explicit DEV binding
also replaces guest identity with a synthetic name and blank contacts
if booking import is subsequently enabled for that same target.

## OTA requests and the booking engine

The Agoda/Booking.com onboarding form previews and simulates an
Operations request only. It validates saved mapping ownership and sends
nothing: its sole recipient is `operations@example.invalid`, with no
SMTP call, queue or persisted mail. The receipt is a **mock** receipt,
not evidence of an OTA connection or an Operations ticket. Actual OTA
provisioning remains a separately authorized provider-side workflow.

The existing [Booking Engine](/booking-engine) supplies direct search,
quote and booking flows. Beds24 setup does not activate it externally or
alter payment settings. Use synthetic bookings in an isolated test site
to prove capacity, replay and failure behavior before public activation.
This adapter does not import guest messaging, financial ledgers,
invoices, payments or F&B transactions. Existing PMS finance and F&B
features continue to use their own data and controls.

## Evidence required before production

Confirm the exact tenant and property, secure credential access, granted
scopes, all room and occupancy-price mappings, currency and manually
confirmed time zone. Then prove one bounded price write/readback,
inventory behavior, canonical new/change/cancel replay, webhook failure
repair and API-credit recovery in DEV. A historic Swagger read or a
mocked unit test does not verify this branch's live connection. OTA
channel activation and public booking activation require their own
explicit review.
