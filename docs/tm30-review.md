# TM30 arrival review (draft, review only)

Thai: **Front Desk > ตรวจทาน ตม.30**. English: **Front Desk > TM30 review**.
Route: `/tm30` under the existing SPA base. Select a property and Bangkok arrival
dates, then **Show review / แสดงรายการตรวจทาน**. Opening the page alone does not
query guest records.

This reviews existing actual arrivals. It does not file TM30, certify filing
completeness, produce an Immigration import file, or replace Thai hotel R.R.3/R.R.4.
No RR4 source, schema, behavior or permissions change. No migration, government
account, credential store or submission integration is added.

## Official-source evidence and export decision

Public, unauthenticated research on **2026-11-28**:

| Evidence | Observation | Limit |
| --- | --- | --- |
| [Sakon Nakhon Immigration announcement](https://sakonnakhon.immigration.go.th/index.php/en/news/advertise/847-2023-09-19-01-27-41) | The official office identifies the replacement portal introduced on 15 September 2023 and links an operator manual. | Establishes a published official portal link, not current bulk-import compatibility. |
| [Official TM30 portal](https://tm30.immigration.go.th/tm30/#/login) | Public fetch returned HTTP 403. No login attempted. | Current screens, mandatory fields and validation rules were not inspected. |
| [Manual linked by that announcement](https://drive.google.com/file/d/1jPTDmtyaXbBewXZS9k20yIjJ40NYHz-h/view?usp=drivesdk) | Official provenance of the manual link established. | Current workbook bytes, version and matching reference codebooks were not independently retrieved and verified. |
| Candidate `/template/Template-InformAccom-ImportExcel.xls` on the portal host | Public fetch returned HTTP 403. | A filename/path does not establish current acceptance. Not shipped or represented as compatible. |

Official public guidance found during research discusses accommodation notification
under section 38 and a 24-hour period ([Nakhon Nayok Immigration](https://nakhonnayok.immigration.go.th/index.php/2016-06-05-07-26-37/2016-06-05-07-29-51/135-2018-08-18-06-00-49)).
Its full page was unavailable to the public fetch. Current legal applicability,
exceptions, repeat-stay treatment, mandatory portal fields and importer rules
are **not verified by this work**. No deadline calculator or legal eligibility
determination is implemented.

**Government submission export fails closed.** `export_official` always returns
`allowed: false`, `code: official_format_unverified`, `review_only: true`.
No setting or request argument can enable an official Immigration submission
format, notification receipt or government network call.

**Internal review Excel download (`export_excel`).** Staff with
`Guest.handle_guests` (and explicit Property User Permission) can export a
review-only `.xlsx` spreadsheet of the reviewed arrivals for internal checking.
It is not an Immigration upload template, does not submit TM30, and neutralizes
spreadsheet formula prefixes (`=`, `+`, `-`, `@`) and filenames before download.

Before a separate export change, obtain the current official workbook, record
its date/version/hash and independently verify sheets, columns/order, mandatory
values, date/cell formats, length/character rules, matching reference codebooks
and importer validation. Use synthetic cases. An upload manual/video alone is
not enough. Export also needs its own explicit permission and audit tests.

## Access and privacy

Every endpoint requires existing `Guest.handle_guests` and
`Reservation.view_stays` capabilities plus an **explicit Property User Permission**
for the selected Thailand property. No implicit Administrator/System Manager
bypass, even when legacy strict-property scoping is off. No roles, capabilities
or property permissions are granted. Unauthorized properties are rejected before
loading stays/guests, and source ownership is rechecked.

The list masks names and shows at most four trailing passport characters (short
values are fully masked). It returns source references, room, arrival, nationality
classification and review issues. One-person detail additionally requires
`Guest.verify_id`, rechecking the property, stay, source key, date, arrival and
retention. No arbitrary Guest ID lookup. The existing activity log records access
counts and an opaque source digest, not names/passports. Audit failure blocks output.

Responses use `Cache-Control: no-store, private`. The client bypasses offline
cache/replay and never persists these rows/details in local/session storage.
Sensitive details clear on property/date/auth changes, leaving the tab, unmount
or two minutes. Stale requests cannot restore another property's data.

Discarded stays never reload the shared Guest profile. Checked-out stays on
`Verify & Discard` are also unavailable even without the discarded flag. This
prevents later-visit identity from repopulating older discarded stays. Other
primary-guest details are the **current shared profile**, not a historical
identity snapshot; the screen cannot certify a historical filing.

## Review selection and limitations

- Bangkok inclusive calendar dates, maximum 31 days. Naive timestamps use the
  site's configured timezone; SQL boundaries convert from Bangkok.
- Only `Checked In` / `Checked Out` stays with an actual, nonfuture check-in.
  Uses the staying Guest, never booker fields or invented people from headcounts.
- Child `Stay Occupant` rows must belong to the same Reservation/occupants table
  and have their own valid arrival. Later arrivals are selected even when the
  primary arrived before the range. No minimum age exclusion.
- Missing actual arrivals, invalid/reversed occupant timestamps and future
  arrivals are excluded. Absence from this screen proves no legal conclusion.
- Known Thai spellings are excluded. Country names/codes and conservative
  aliases classify foreign candidates; these are **not Immigration codes**.
  Blank, misspelled, mixed or unsupported nationality remains explicitly unknown,
  never inferred from passport possession.
- Missing name, passport/type, room, redaction and control characters are issues,
  without claiming official completeness.
- More than 500 candidate stays or 1,000 people fails with a shorter-range
  message, never a misleading partial list.

## Synthetic verification

From repository root:

```sh
python -B -m unittest kamra.tests.test_tm30 kamra.tests.test_rr4_policy kamra.tests.test_rr4_api_mock
ruff check --no-cache kamra/tm30.py kamra/tm30_policy.py kamra/tests/test_tm30.py
python docs-site/gen_api.py
python docs-site/gen_mcp_tools.py
```

From `frontend/`:

```sh
npm run i18n:check
npm run languages:check
npm run build
node scripts/tm30-ui-check.mjs
```

The browser check uses Playwright's installed Chromium or a local
`TM30_CHROMIUM` executable. It serves the **actual built SPA** on localhost,
opens the real Front Desk menu/route, and intercepts all API calls with synthetic
fixtures. External font requests are fulfilled locally; unexpected requests fail.
It checks Thai/English desktop/mobile, masked rows, sensitive access/focus/storage,
property switching during a pending request, date clearing, denied refresh and
role denial. Local screenshots/results go to `qa-evidence/tm30/`.

Observed: **87 Python tests passed** (23 TM30 and 64 existing RR4), **36 built-SPA
assertions passed**, TypeScript/Vite build, i18n/language checks and Ruff passed.
API/MCP docs regenerated and rebuilt assets included. CI adds TM30 synthetic
tests and actual-route checks; the existing Frappe eval harness gains a
closed-export/permission check.

**Not verified locally:** installed Frappe/MariaDB dispatch and real SQL, complete
bench eval harness, live DEV deployment, real guest records, current government
template/codebooks, import acceptance or submission. No Frappe bench is available.
Draft review retains these limits; existing CI can run the installed harness.
No merge/deploy is part of this change.

