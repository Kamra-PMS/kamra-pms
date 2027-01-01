# What's new

Stable releases ship from the `main` branch as `vX.Y.Z`. Kamra versions
**patch-first** (2.6.16 → 2.6.17): small features and fixes share one
minor line until maintainers deliberately cut a higher bump. Full notes:
[CHANGELOG.md](https://github.com/Kamra-PMS/kamra-pms/blob/main/CHANGELOG.md).

Install or upgrade: [Frappe Cloud Marketplace](/self-hosting/frappe-cloud)
or [self-hosting](/self-hosting/). After upgrade, open
**Admin → System Health** to confirm the site version.

## New: Apache-2.0

Announced 16 Nov 2026.

Kamra PMS core is moving to the Apache License 2.0. New releases after the
change are permissive: use, change, host and sell under Apache-2.0, including
in proprietary products, with attribution. Published AGPL releases stay as
they are. The free Community product and the [Open Pledge](https://kamrapms.com/open-pledge/)
do not change. Full note: [Kamra is Apache-2.0](/apache-2.0). Contributor
vote: [GitHub #591](https://github.com/Kamra-PMS/kamra-pms/issues/591).

## New: free video course

Released 27 Oct 2026.

A 27-part [video course](/video-course) on YouTube takes you through
Kamra from the first sign-in to night audit, reports and AI agents. Each
episode is about 8 minutes, with chapters, English captions and a link to
the matching guide. Updated 1 Nov 2026: the episodes now have a clearer
voice and cleaner audio. The first episodes are out now, and the rest follow
every Monday, Wednesday and Friday.
[Watch the playlist](https://www.youtube.com/playlist?list=PLcNTRQwzkzAs).

## Current stable: v2.8.2

Released 24 Nov 2026.
[GitHub release](https://github.com/Kamra-PMS/kamra-pms/releases/tag/v2.8.2).

- **Access control on Frappe's own permissions**
  ([#421](https://github.com/Kamra-PMS/kamra-pms/issues/421)).
  Desk actions and API calls check DocPerm permission types. Custom
  roles and Role Permission Manager work like the rest of the Frappe
  desk. [Roles and access](/roles-and-access)
- **Card network on payments**
  ([#694](https://github.com/Kamra-PMS/kamra-pms/issues/694)).
  Card collections record Visa, Mastercard and the other networks, and
  can be split by network in reports.
- **Room-type capacity on the booking engine**
  ([#692](https://github.com/Kamra-PMS/kamra-pms/issues/692)).
  Room type config exposes max total occupants; the public booking page
  formats that capacity clearly.
- **Code Quality.** Three GitHub Code Quality findings cleared
  ([#689](https://github.com/Kamra-PMS/kamra-pms/issues/689)).

## v2.8.1

Released 23 Nov 2026.
[GitHub release](https://github.com/Kamra-PMS/kamra-pms/releases/tag/v2.8.1).

- Swahili staff UI. AI guest booking through a `guest.booking` MCP scope.
  QRIS and Bank Transfer at the restaurant till. Displayed rates include
  the levy. Webhook `ar.payment_reversed`.
- Fixes: OTA bookings survive bad phone/email; early arrival moves the
  stay to today; out-of-service rooms show on the Today room board.

## v2.8.0

Released 21 Nov 2026.
[GitHub release](https://github.com/Kamra-PMS/kamra-pms/releases/tag/v2.8.0).

- **Apache-2.0.** Kamra core moves off AGPL.
  [What changed](/apache-2.0).
- **Channex sends only what changed** (thanks
  [@diegolweb](https://github.com/diegolweb),
  [#650](https://github.com/Kamra-PMS/kamra-pms/pull/650)). Availability
  and rates go out as date ranges, at most 10 calls a minute per
  endpoint. A full sync runs only when you ask for it. STAAH and
  AioSell keep the hourly push.
  [Channel manager](/channel-manager)
- **An in-house guest's own bill stays open** (thanks
  [@madhukarah](https://github.com/madhukarah),
  [#648](https://github.com/Kamra-PMS/kamra-pms/pull/648)).
  **Close & generate invoice** refuses that Guest folio. Use
  **Settle & continue stay** (`part_settle_folio`).
  [Close the folio](/billing#close-the-folio-and-print-the-invoice)
- **A country pack can supply the exchange rates** (thanks
  [@diegolweb](https://github.com/diegolweb),
  [#644](https://github.com/Kamra-PMS/kamra-pms/pull/644)).
  **Fetch today's rates** uses the pack's `market_rates` when the pack
  defines one. Otherwise the desk still uses Exchange Rate API.
  [Currency desk](/billing#fetch-todays-rates-online)
- **Languages.** German, Bahasa Indonesia, Filipino and Simplified
  Chinese are on the staff app. Simplified Chinese is refined (thanks
  [@baiyu0616a](https://github.com/baiyu0616a),
  [#618](https://github.com/Kamra-PMS/kamra-pms/pull/618),
  [#647](https://github.com/Kamra-PMS/kamra-pms/pull/647)). Missing
  Spanish strings are filled in (thanks
  [@diegolweb](https://github.com/diegolweb),
  [#651](https://github.com/Kamra-PMS/kamra-pms/pull/651)). Bahasa
  Indonesia is thanks to [@kentrick22](https://github.com/kentrick22),
  [#625](https://github.com/Kamra-PMS/kamra-pms/pull/625). Hotel Admin
  can switch languages off under **Settings → Languages**.
- **Germany and the Philippines.** Germany: 7% MwSt on lodging and
  restaurant food, 19% on drinks and services, EUR (requested in
  [#623](https://github.com/Kamra-PMS/kamra-pms/issues/623) by
  [@andreasnewuser](https://github.com/andreasnewuser)). Philippines:
  PhilSys and the other local IDs, GCash and Maya.
  [Country setup](/country-setup)
- **Type a night's price** on **New booking**. Revenue Manager and
  Hotel Admin can set each night under **Rates for these dates**. A
  typed night does not combine with a rate plan, a voucher, an OTA
  total or day use.
  [Make a booking](/reservations#make-a-booking)
- **Night audit.** **Ask Kamra Agent** uses the property you are
  auditing. An English screen keeps English dates when the country
  pack is Thai.
- **Install.** The Frappe `payments` app requirement is now v16
  (`>=16.0.0,<17.0.0`), thanks
  [@ankitxxdevil](https://github.com/ankitxxdevil),
  [#641](https://github.com/Kamra-PMS/kamra-pms/pull/641).

## Recent stables

### v2.7.10

Released 14 Nov 2026.
[GitHub release](https://github.com/Kamra-PMS/kamra-pms/releases/tag/v2.7.10).

- **Night Audit on one page** - only the checks that need you, each with
  its list and the buttons that clear it; one **Close** button; the audit
  pack opens on the same page. [Night audit](/night-audit)
- **Receivables work queues** - filters for overdue, over the credit
  limit, in house not billed and paid ahead; aging columns; email
  statements or month-end bills to many companies at once; a statement
  preview to print, save as PDF or email. Reverse, confirm and date company
  payments, and mark bills as disputed. [Bill a company](/billing#bill-a-company)
- **Books check** (was Ledgers) - one line says whether folios and
  ledgers agree; who makes up each ledger; the journal over a date range.
  [Check the books](/billing#check-the-books)
- **Export CSV everywhere** - every audit pack table and every list in the
  finance screens; cells that would run as spreadsheet formulas are made
  safe.
- **Front desk** - mark a no-show from Today or the reservation with a
  confirm; reverse a same-day check-in; settle a bill with several payment
  modes at check-out; check-out date and times in the booking dialog; a
  setting for assigning the room when a reservation is made.
- **Billing** - a void keeps the line and posts a signed reversal with the
  reason; GL code on every folio line; note-by-note till count; manager's
  flash and dashboards show allowances apart from revenue.
- **Connected apps** - connect an app in one step with a signed manifest
  and a one-time pairing code; scoped service accounts; webhook events for
  voids, discounts, refunds, rate overrides, approvals, deposits, AR, till
  close and group releases.
- **Agents (MCP)** - refund, correct and transfer folio charges.
- **Sign-in** - password reset from the login page and change password in
  the account menu.
- **Self-hosting** - Valkey is the default cache and queue; a public
  contract file and a breaking-change check in CI.

### v2.7.9

Released 12 Nov 2026. The agent books by the hour, takes advances and reads
outlets and expenses; monthly department revenue; the Receivables finance
overview; a stay is checked out only through Check out.

### v2.7.8

Released 10 Nov 2026. The agent knows room floors and formats amounts; AI
provider URLs matched by host.

### v2.7.7

Released 7 Nov 2026. Holiday packages with tiered occupancy pricing, extra
nights and OTA strategies; the Ask Kamra drawer on the docs site; one
account menu in the top bar; a phone menu for in-app navigation.

### v2.7.6

Released 6 Nov 2026. Guided desk tasks, food orders and voice input for the
agent; invoice footer for company and bank details; a notification bell for
each department; floors and room filters; fixes for races on bookings,
credit, tills and stock.

### v2.7.5

Released 2 Nov 2026. Folio discounts and promo codes, room import and night
audit options; Brazilian Portuguese hotel terms; untaxed bills print no tax
columns.

### v2.7.0 - v2.7.4

30 Oct to 1 Nov 2026. Groups (the main room pays, staggered check-in), the
Nicaragua country pack, a redesigned booking page, friendly crash and
offline screens, booking engine language and co-branding, and Frappe's
setup wizard kept shut on Kamra sites.

### v2.6.23

Released 28 Oct 2026. Booked via for multi-room and walk-ins with OTA
commission; company statements, due-date reminders and DSO; Portuguese
(thanks @SandroG1977) and the Brazil country pack; a night audit schedule
and run log per property; WhatsApp marketing consent.

### v2.6.22

Released 27 Oct 2026.
[GitHub release](https://github.com/Kamra-PMS/kamra-pms/releases/tag/v2.6.22).

- **Booked via an OTA** - key in Booking.com, Agoda, Airbnb and other
  sites with the OTA reference and the sold price.
- **Department report packs** - Engineering and Laundry packs; more
  datasets (tickets, laundry, POS items, shift handover, early
  departures); week-over-week comparison on pack emails.
- **MCP** - `city_ledger_aging` so agents can answer who owes money and
  how late.
- **Assistant** - chat amounts use the property's currency (thanks
  @ernestoruiz89).
- **Laundry** - stays under Housekeeping only; tidier house order cards.

### v2.6.21

Released 25 Oct 2026.

- **Spanish and Arabic** - the staff app and `/docs/es/`, `/docs/ar/`
  guides are complete (RTL for Arabic).
- **Custom reports and department packs** - save and email reports;
  group and drill down; Front Office, Housekeeping, F&B and Hotel
  Manager packs in the reader's language.
- **Date ranges** - From/To on manager flash, F&B dashboard, shift
  report, folio history, room insights and the banquet pipeline.
- **Front desk** - book from an empty tape cell; room-move rate
  choices; Today tiles with balance due and Extend stay; guest list
  CSV export.
- **Booking** - international guest phone prefixes (property country
  as default).
- **Finance** - past transaction dates need Finance or Hotel Admin.
- **MCP** - MCP Read / Manage roles, AI access admin, agents only see
  the reports each role may open.

### v2.6.20

Released 24 Oct 2026.

- **Check in now, finish later** - only the room has to be done before
  check-in. Other required steps can be finished after the guest is in,
  and the desk sees a reminder to complete them.
- **Guest photos and ID images** - take a webcam photo and attach ID and
  address images on the guest profile.
- **Night audit recovery** - a stuck business date recovers, and the
  printable audit pack can be rebuilt from the desk.
- **Fixes** - a waived security deposit no longer blocks check-in.

### v2.6.19

Released 21 Oct 2026.

- **POS till** - menu first with a category rail, the cart above the
  bill, an open-bills popup, and a settle sheet that can charge any bill
  to a room. **Order history** covers up to a year of bills with search,
  filters, totals and CSV export.
- **Guest documents** - ID type, number, issue and expiry dates, scans
  and address proof on the guest profile; check-in warns on expired,
  expiring or already-used documents.
- **Alerts** - an on-screen alert and sound for new bookings, service
  tickets and laundry orders made by someone else, with separate
  switches for alerts, sound and the POS and kitchen sound.
- **Tills** - several tills per property, a cash office, and bill or KOT
  printing per station.
- **Setup** - quick or guided property setup with modules, outlets and
  tills, and a finish-setup checklist.
- **Rates** - a rate calendar, and a rates panel on bookings with BAR
  shown.
- **Guest requests** - assignee, who solved it, a timeline, filters and a
  deeper SLA view.
- **Config** - Reason Codes, Transaction Codes, and menu lists for
  allergens, stations and courses.
- The build version shows in the navigation menu and on the login
  screen.

### v2.6.18

Released 20 Oct 2026. Guided check-in and check-out, villa party rules
(extra guests, child ages, group size, holiday seasons), the Rooms screen
with insights and a configurable Today, POS cancel and void by kitchen
state, and a Frappe API key on `/mcp` for unattended agents.

### v2.6.17

- **Company credit control** - payment terms, due-date aging, warn or
  block at booking and check-out (Finance override logged).
- **Kitchen printers** - route KOTs by outlet and station; auto-accept
  and print as an F&B setting.
- **Go-live import** - CSV for companies and opening balances, preview,
  then reconcile.
- **Integrations** - outbound webhooks, external POS room-charge API,
  door-lock adapter interface.
- **Self-host** - prebuilt image pull, `:stable` tag, quickstart compose.

### v2.6.16

Pet charge on booking pages, desk form and folio; extra guests above
capacity as their own folio line.

### v2.6.15

End of Day night-audit checklist with a saved **report pack** and a
**Night Auditor** role; corporate guests settle their own extras; POS
bills cannot close unpaid; advance deposits clear at check-in.

### v2.6.14

Request-to-Book inbox, per-property no-show policy, rate lock at booking,
security deposits, day use, city-ledger payments, a
complete ledger, and a lighter first page load.

### v2.6.13

Settings hub, tiered cancellation and peak-date rules, POS auto-KOT;
night audit cannot run ahead of the calendar; no-show balances read from
the folio; whole-villa check-in; `/hk` keeps staff signed in; balanced
city-ledger transfers; Kamra Agent books by room and meal-plan name
without double-booking on retries.

### v2.6.12

Per-head pricing for small parties in whole-place lets; weekend /
weekday rate guardrails; Void on the bill screen asks for a reason;
admins see a banner when a newer Kamra release is out.

### v2.6.9 - v2.6.11

India-only integrations in the India pack (Razorpay and Cashfree payment
links, GSTR-1, **Kamra Verify** GSTIN and guest ID checks); privacy
(guest contacts hidden from the AI provider; nightly clearing of old
WhatsApp text and AI chats; children by name and age only; guest privacy
notice in Hindi, Kannada, Tamil, Telugu, Malayalam, Marathi and Bengali);
marketplace / registry packaging fixes for Frappe Cloud.

### v2.6.5 - v2.6.8

Security: property scope on staff APIs, signed webhooks, Guest DocType
scoped for restricted users; deposits before arrival; room change from
the GRC; checkout only once every bill is settled; ERPNext Company and
stock alongside Kamra.

### v2.6.2 - v2.6.4

Opera-style cashier till, folio ledger, cashier PIN, System Health,
property time zone, AI provider presets, DPDP tooling (erasure, access
export, retention, notices).

## Channels

| Channel | Source | Audience |
| --- | --- | --- |
| Stable | `main` + tag `vX.Y.Z` | Production, Marketplace, demo.kamrapms.com |
| Nightly | `develop` | nightly.kamrapms.com, testing only |

Self-host production should stay on **stable** or a pinned `vX.Y.Z`. After
trying a newer tag, go back by pinning the previous release again
(`KAMRA_TAG=… install.sh update`) - there is no in-app Downgrade control.
See [Going back (downgrade)](/quickstart#going-back-downgrade).

## Docs versioning

The manual is versioned from **v2.6.16** onward:

| URL | What it is |
| --- | --- |
| [/docs/](https://kamrapms.com/docs/) | Latest docs (tracks `develop`, labelled with the current stable) |
| [/docs/vX.Y.Z/](https://kamrapms.com/docs/v2.6.17/) | Frozen snapshot taken when that GitHub Release was published |

Use the **version** control in the top nav to switch. Older snapshots show a
banner linking back to latest. Each new GitHub Release freezes a copy
automatically: the release workflow starts `.github/workflows/docs.yml`,
which builds the snapshot and lists it in the switcher.

How maintainers cut releases: [`RELEASING.md`](https://github.com/Kamra-PMS/kamra-pms/blob/main/RELEASING.md)
in the repo. How the pieces fit together: [How Kamra works](/how-it-works).
