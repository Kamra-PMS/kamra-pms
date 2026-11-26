# Apartment

Apartment is a staff workspace for mixed daily and long-term accommodation in
one PMS property. It changes PMS inventory only. It does not establish that
Travigo Stay, Agoda, Beds24 or another channel has received an availability update.

## Contracts and inventory

- The 1, 6 and 12 month choices are shortcuts. Custom dates and month counts
  support longer terms, including 18, 24 and 37 months. There is no 30-night or
  silent 366-night truncation. Calendar dates are ISO dates in years 1-9999.
- Contract end is exclusive. Billing cadence is independently 1, 6 or 12 months.
  A 24-month contract can therefore have 24 monthly periods or four half-year periods.
- Billing boundaries are anchored to the original start day. January 31 recovers
  to March 31 after February; February 29 recovers in the next leap year.
- The declared proration policy is actual days in the anniversary month, with
  half-up rounding to two currency decimals per bill. Schedule estimates do not
  themselves create invoices or record money received.
- Renewal and an actual room move retain the same lease and its deposit facts.
  Original terms, room segments, actor, date and reason remain in append-only history.
- Moving ends tenant occupancy of the old unit but retains its separate inventory
  hold. Staff must inspect cleaning and confirm handover for that vacated segment
  before the old unit returns to PMS daily availability. Releasing that segment
  leaves the active lease's new unit held. Final closure also refuses outstanding
  earlier unit handovers.
- An active lease owns a Room Block ending at the explicit open-hold boundary
  9999-12-31. Contract expiry and closing the tenant's stay do not free the room.
  The block remains until staff confirm physical handover and readiness for sale.
  A current-unit cleaning job must have been inspected after move-out, and
  unresolved relevant work prevents handover. Cancellation before occupancy does
  not require cleaning a room that the tenant never used.

All inventory writers serialize on the Property row and use current reads after
the lock. Room assignments, unassigned bookings, blocks, group holds and
whole-property/individual-unit competition share the inventory guards. Long
holds are checked using interval boundaries rather than one loop per day to 9999.
Lease-owned blocks cannot be edited, released or deleted through generic Room
Block APIs or direct DocType writes.

## Billing, received money and deposits

Apartment billing uses the existing Account Folio and City Ledger writers.
Finance or Hotel Admin must first bind an explicitly selected existing
same-property payer account. An unbound lease cannot post bills or payments.
The binding does not create tenant login identities, bank connections or a second
financial ledger.

Posting rent or a named charge with its existing transaction/revenue code is
separate from recording money already received outside this system. Receipts
require exact allocations to this lease's invoices, support partial payment and
multiple bills, and reject overpayment. The existing payment reference and
receipt primitive remain authoritative; Apartment operation records provide
provenance and retry protection, not another receipt sequence.

Apartment deposit entries record external receipt, withholding, application and
confirmed refund facts with references, reasons and optional evidence. They do
not post Folio payments, GL entries or bank transfers. Their totals are explicitly
recorded facts, not independent bank verification. A reference cannot be reused
to record the same event twice under a fresh idempotency key. Renewal and room
moves do not recreate these entries.

The legacy pending security-deposit refund queue reads the authoritative
Security Deposit balance. Fully refunded or applied amounts must not be queued
again, and multiple folios must not duplicate one deposit.

Meter records are immutable initial, period and final water/electricity readings
for the occupied unit segment. Readings cannot fall or be moved outside tenant
occupancy. Final readings may be recorded at move-out while the separate cleaning
hold continues. Tariffs, automatic utility billing and meter replacement/reset
are outside this checkpoint.

## Work approval and permissions

Room issue/cleaning request -> pending approval -> approved/rejected -> assigned
-> in progress -> ready for inspection -> inspected and closed.

Operational approvers are Hotel Admin, Finance and Front Desk, within their
permitted property. Financial approval is limited to Hotel Admin and Finance.
Priority orders work and targets; it does not skip approval. Work approval never
approves an expense, creates AP or marks expenditure paid. An external manual
expense-request reference can be retained without duplicating the separate
expense workflow.

Request and completion photos are sanitized JPG/PNG images stored as immutable
private evidence objects scoped to the exact work order. Photo bytes are returned
only after authorizing that parent object; no public File URL is created. Completion
photos must belong to the assigned worker and the current work order. Each photo
is limited to 1 MiB and each order to ten photos. The office still performs its
inspection before closure and room readiness.

Assigned staff can update only their authorized work objects. Worker views omit
lease billing and tenant financial data. Apartment API and generic REST/list
permissions require explicit Property User Permissions, even when the older
site-wide strict-property option is off. IT roles acquire no implicit Apartment
financial approval or cross-property access.

## Migration and tenant portal checkpoints

Migration requires a validated dry-run, duplicate/overlap checks, control totals,
the reviewed fingerprint and explicit staff apply. Supported records use the same
guarded lease, deposit-evidence and meter writers in one atomic operation.
The checkpoint references existing rooms. It does not silently create unidentified
rooms, login identities or financial opening balances.

Nonzero opening receivables block the complete import until a safe approved
opening-balance primitive is bound. A batch cannot apply its occupancy half while
claiming its financial balances reconciled. Importing an external deposit receipt
is a nonposting fact and must not also post a duplicate receipt to hotel accounts.

The tenant portal remains closed until verified tenant identity and per-object
authorization exist. No public tenant data links, guest endpoints, outgoing
notifications or automatically provisioned tenant credentials are provided.
Internal attention data can identify upcoming contract ends and handover work;
unpaid totals must come from the bound billing ledger, never from schedule estimates.

## Verification and release gates

`python -B scripts/apartment_check.py` runs the synthetic server suites with
network connections disabled. `node frontend/scripts/apartment-check.mjs` checks
date/cadence contracts. The browser check mocks every API and blocks external and
socket traffic; it exercises the menu, draft invalidation, create, renew, move,
recorded facts, close/handover and property changes.

Native Frappe/MariaDB installation, generic permissions and concurrent-transaction
tests require an explicitly opted-in disposable test site. A passing synthetic
suite does not demonstrate database lock behavior. Never point tests or migration
at a live tenant database. No merge, migration or deployment is part of this PR.

The existing backend CI also creates a separate `test_apartment.test` site and
runs the native Apartment controller cases with exact site opt-in. Those cases
cover installed schema, property grants, long-range availability and handover;
they do not yet prove simultaneous database transactions or every financial writer.

The business Admin role here is Hotel Admin. Apartment approval endpoints do not
turn an IT role or Frappe's synthesized Administrator role list into a financial
approval. Existing site-owner/framework privileges are not redefined by this module.

The generated frontend assets in this PR were built from source commit
[`f2786a839bfc327619d9073f16eeef972029f38c`](https://github.com/champ6803/travigo-pms/tree/f2786a839bfc327619d9073f16eeef972029f38c),
based on canonical `develop` commit `b5c48e5a3a99d2ba3409d2ae376961d102f94e21`.
All 323 frontend source files matched that candidate by Git blob SHA before the
build. TypeScript, the production build and the mocked menu/lease browser flow
passed. The 205 generated files have verified hashes and 1,164 resolved local JS
imports; generated assets are kept in a separate commit. A successful frontend
build and a Draft PR do not establish native financial integration or simultaneous
database transaction correctness, and do not constitute a production deployment.
