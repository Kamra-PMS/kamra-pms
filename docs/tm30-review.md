# TM30 review and manual upload file

The `/tm30` screen reviews actual arrivals within the explicit selected property.
The internal review `.xlsx` retains its eight-column schema and masking rules.
A separate identity-privileged action checks completeness and downloads `.xls`
for authorized staff to inspect and manually upload. No government submission,
login, deadline determination, filing certification, RR4 change or migration.

## Verified template provenance

Champ supplied the current blank `Template-InformAccom-ImportExcel.xls` downloaded
from Immigration on 2026-12-03. The coordinating task materialized and parsed the
original with xlrd without executing macros: 75,264 bytes, SHA-256
`92e55c3e2cc0702f00d475450a1bcc257d37fb195e4ceb417f10f21619c9e680`.
The follow-up materialized the exact original on Windows and verified that hash
before parsing its BIFF records. `kamra/data/tm30-upload-template.xls` is derived
from those original records, not a reconstruction with a generic spreadsheet
writer. Its hash is pinned in `tm30_template.py`; tampering fails closed.
`tm30-original-layout.json` contains fingerprints derived directly from the original
for all workbook style records and each sheet's layout/format records.

The packaged template preserves four literal tabs in their original order:
`แบบแจ้งที่พัก Inform Accom`, `ตัวอย่างข้อมูล Ex`, `สัญชาติ Nationality`,
and `เพศ Gender ` (including its trailing space). Fonts, colors, borders,
alignment, number formats, column widths, row heights, visibility, panes,
selections, zoom and print records are retained. Only the first tab receives
exported guest rows. New rows use its original default text cell style and height, preserving existing
cell-specific styles and row heights. The template's formatted H5 blank remains
when there are fewer than four guest rows; it is not an extra guest.

Privacy exceptions are intentional: the five sample people's 25 nonblank
name/passport/date cells use explicit SYNTHETIC / EXAMPLE names, QA-prefixed passports and year 2000,
while retaining their exact styles, positions and date examples (including zeros).
Country/gender reference values and instructional text stay intact. Shared strings
that also serve as nationality codes are preserved for that reference use; sample
cells get distinct synthetic values. Original exclusive sample identity strings
are removed from the SST, not merely hidden. OLE author/document metadata is
omitted and the workbook WRITEACCESS author field is cleared. The original
unsanitized workbook is not committed or served.

Byte identity is not claimed: inserted guest strings/cells, dimensions, row records,
SST counts, absolute sheet/index offsets and OLE container allocations change.
Optional ExtSST is omitted. First-sheet row blocks and INDEX/DBCELL are rebuilt
according to MS-XLS (at most 32 rows per block). All INDEX pointers, including
DefColWidth, are recalculated. Support-sheet records otherwise remain
byte-identical to the sanitized template. No generic style recreation is involved.

The original is OLE BIFF8 **XLS**, not XLSX. First sheet is
`แบบแจ้งที่พัก Inform Accom`, with nine columns A–I: first name, middle name,
last name, gender, passport, nationality, birth date, check-out date, phone.
Headers occupy row 1; contiguous data starts at row 2; maximum 1,000 people.
All cells use text format `@`. First name, gender, passport and nationality
are mandatory. Gender is M/F; France FRA and USA are in the actual codebook.
Dates use Gregorian DD/MM/YYYY; optional missing dates stay empty. The source
Date field stores complete dates only; partial birth dates are not inferred.

The first-sheet-only import and portal-selected check-in date are corroborated
by the [published operator manual, page 12](https://cdn1.get-qr.com/files/667136ad6a7cbaf2207deee8/1719996660490-3ca75d2e7dc2487c4dc1c11895ab4d4a.pdf).
The export therefore requires a single Bangkok arrival day; staff must select
that same day in the portal. The portal imports the first tab; the other three
template tabs remain available as guidance. No external links, macros, formulas
or extra identification columns are added.

## Selection, completeness and permissions

Both review and export exclude Thai, unresolved/blank nationality, missing or
redacted passports, non-passport documents, and discarded identity records.
Eligibility is evaluated on the source before masking. Reviewers without
Guest.verify_id see masked eligible rows and cannot call the official preflight
or download endpoint. Every endpoint retains Guest.handle_guests,
Reservation.view_stays, explicit Property User Permission (including admins),
Thailand property, no-store headers, actual-arrival scope and audit controls.

Preflight exposes ready and aggregate exclusion/incomplete counts; only identity-privileged staff see the minimal source labels for required confirmations. The
export revalidates all sources and refuses the whole file if any otherwise
eligible candidate lacks required data; it never silently drops an incomplete
foreign candidate. SQL is bounded to 500 stays and processing to 1,000 people.
Audit must succeed before any file bytes are returned. Passport values retain
leading zeros; BIFF LABELSST cells store literal strings, including formula-like
text, never executable formulas.

Guest has structured first_name/last_name, gender and date_of_birth. Existing
MRZ parsing (`kamra/id_scan.py`) returns full_name, not separate given names;
`CheckInGuests.onOtherRead` and `update_occupants` persist only full_name for
additional guests. The existing occupant edit route cannot save a structured
first name. No scan is re-opened and no new document retention is introduced.

For eligible people missing structured names or supported gender, the privileged
preflight shows a source-specific document-confirmation form. Staff explicitly
enter first/middle/last names and/or M/F from that person's document, check an
attestation, and re-run readiness. These values apply only to the requested
workbook: no Guest/Reservation/occupant writeback or shared-flow schema changes.
They travel in uncached POST bodies, never URL or browser storage, and clear on
property/date/role changes, tab hiding and after two minutes. Server validation
binds them to the current eligible person and source modification revision,
rejects unknown/duplicate keys, stale sources, extra fields and existing-field
overrides. Confirmations cannot supply nationality/passport or revive discarded
records. Export re-reads sources and logs only aggregate confirmation counts.

Only recorded actual checkout/individual departure is exported, never a forecast.
Nationality conversion requires resolved review nationality, exact ISO name/code
matching and intersection with the original Immigration list. Thai, unknown,
stateless/refugee assumptions, fuzzy matches and historical conversions fail closed.

## Verification

Install test dependencies: openpyxl==3.1.5, xlwt==1.3.0, xlrd==2.0.1,
pycountry==24.6.1. Run `python -m unittest kamra.tests.test_tm30 kamra.tests.test_tm30_template`, Ruff on the
TM30 modules/tests, and `npm run build` in frontend. Then run
`node frontend/scripts/tm30-ui-check.mjs` with Playwright Chromium or
TM30_CHROMIUM pointing to a local Chrome executable.

The native-download harness uses the actual built SPA and synthetic intercepted
API only. It checks original-derived BIFF8 bytes, filename and download completion
in English/Thai, as well as internal XLSX, masking, property switching and roles.
The synthetic XLS fixture is generated by the real server exporter test with
France/USA; Thai/unknown/missing-passport rows are absent. Its regeneration is
explicit: `TM30_WRITE_FIXTURE=1 python -m unittest kamra.tests.test_tm30 kamra.tests.test_tm30_template`.

Not verified: installed Frappe/MariaDB dispatch, live deployment of this PR,
current portal importer acceptance or legal filing completeness. No government
upload was attempted. The existing DEV internal review download was independently
confirmed HTTP 200 and valid XLSX; it is unrelated to this new manual XLS feature.
No merge or deployment is authorized by this PR.

BIFF record construction follows Microsoft's [Cell Table](https://learn.microsoft.com/en-us/openspecs/office_file_formats/ms-xls/d690007d-d25c-4822-a650-b24c13288bb7), [DBCell](https://learn.microsoft.com/en-us/openspecs/office_file_formats/ms-xls/e08dc762-bf8a-457c-b3ba-39055bff423a), and [Index](https://learn.microsoft.com/en-us/openspecs/office_file_formats/ms-xls/67c20922-0427-4c2d-96cc-2267d3f09e8c) specifications. Regression checks resolve all pointers, not only cell values.
