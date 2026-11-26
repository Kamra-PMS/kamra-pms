# Thailand R.R.4 manual preparation

This change adds a staff register and manager review flow at `/rr4`. It creates
no DOPA session, network request, submission job or portal receipt. The official
Excel action is unavailable on both the screen and the server until the current
workbook and matching codebooks can be verified. A prepared batch remains a draft.

## Evidence and separate deadlines

Reviewed on 26 November 2026:

| Action | Confirmed requirement | Product treatment |
| --- | --- | --- |
| R.R.3 guest card | Record when the guest arrives | Read the actual registered primary guest and named stay occupants, with their actual arrival times. Do not manufacture people from booking counts or use the booker as the occupant. |
| R.R.4 register | Complete within 24 hours after registration | Display the completion deadline and missing fields per person. This is a data-completion warning, not a daily filing deadline. |
| Delivery of daily register copies | Every week, or the specific period notified by the registrar | Show a separate delivery card. Managers may record the registrar's instruction and an optional reminder; the app does not force a weekday or refuse another permitted period. |
| Record retention | At least one year, inspectable | This draft preparation feature does not replace the hotel's statutory archive. Existing privacy erasure and Verify & Discard are honored, and incomplete/redacted identities cannot become ready. The property's lawful archive/retention policy must be reconciled before enabling official output. |

Sources:

- [Hotel Act B.E. 2547, DOPA-hosted Council of State copy](https://report.dopa.go.th/laws/document/1/34.pdf), sections 35-36, PDF pages 10-11. Section 35 permits one staying guest to sign the card; it does not require every person to sign a separate card. A person under 18 staying alone needs the manager/representative's countersignature.
- [DOPA electronic register guide supplied for this work](https://multi.dopa.go.th/ilab/assets/modules/work_manual/uploads/2d72d2784fffaa33afb0029778d1db9d57bbf56641cf9213455452888266266.pdf), PDF page 19: preparation field checklist. This older guide is not used to guess current spreadsheet columns or codes.
- [DOPA operator guide](https://multi.dopa.go.th/ilab/assets/modules/official_letter/uploads/5766e421004540e76cab43b3a6565219680714d943b1f774716879702870907.pdf), printed pages 11 and 13-15 (PDF pages 12, 14-16): download the country/nationality/occupation codebooks and template, upload Excel, inspect rows, then save. It explicitly distinguishes old data starting on row 4 from newer data starting on row 5.
- [Senate announcement, Royal Gazette, 17 November 2026, printed page 6](https://ratchakitcha.soc.go.th/documents/134439.pdf) refers the Hotel Act amendment bill for committee consideration. [House agenda, 25 November 2026, item 2.1(2)](https://pis.parliament.go.th/PARWeb/doc/meeting-agenda/MeetingAgendaDetailForQRCode?meetId=353866&meetingId=TunnA-tgkvCE3YndziY&openExternalBrowser=1) reports extension of consideration. The proposed 24-hour electronic filing rule is not treated as an enacted requirement.

The current official Excel file, its version/checksum and matching codebooks
were not obtained from a public official download. A screenshot, printed form,
older sample or third-party PMS export is insufficient to open the gate.

## Flow and controls

1. Staff select the property and actual arrival dates. Refresh from actual
   check-ins for that range, or read one existing reservation. Only actual named
   people are recorded; future arrivals and reversed check-ins are not ready.
2. Each person has a durable opaque registration ID, source link and revision.
   Missing fields explain readiness. Staff can save an incomplete draft and
   return later. No date of birth is inferred from age and no official country,
   nationality or occupation code is guessed.
   A changed source arrival blocks readiness until refresh corrects that time
   in a draft revision; it never rewrites an exported or accepted revision.
3. A manager selects ready rows and reviews the names, rooms, arrival times and
   revisions. Repeating Prepare for the same selection reuses the draft batch.
4. Official Excel export remains disabled. Calling the endpoint directly also
   refuses and leaves every record and batch in its existing state.
5. The outcome model separates `draft`, `exported`, and manager-confirmed
   `accepted`. Confirmation requires an exported batch, matching revisions and
   an explicit attestation that the manager reviewed the external result.
   A download or a draft can never imply acceptance. Partial outcomes keep the
   remaining rows pending. Rejections use a small internal reason-code list,
   without free-text guest data in the audit trail.
6. A rejected row can start an explicit correction revision. It must contain a
   real change before another batch is prepared. Accepted people and people
   awaiting a result cannot be requeued by profile edits. A protected occupant
   stays on the reservation with `left_at` rather than being removed/re-added
   under a new identity. Old batch revisions do not display corrected personal
   values as though they were the original snapshot.

`exported` fixtures in tests are synthetic internal states. There is no public
switch, setting or request parameter that enables the unverified exporter.

The page uses existing cards, badges, brand tokens and native form controls.
Desktop and mobile share the same queue; inline editing/review avoids a modal
keyboard trap. Labels, focus restoration, field error associations and status
announcements are covered by the synthetic browser check.

Synthetic UI evidence: [desktop queue](screenshots/rr4/desktop-queue.png),
[manager review](screenshots/rr4/desktop-review.png), and
[mobile queue](screenshots/rr4/mobile-queue.png). These images contain invented
hotel and guest details only.

## Access, privacy and verification

Capabilities are `RR4 Registration.view_register/edit_register`,
`RR4 Export Batch.manage_batches` and `RR4 Schedule.configure_schedule`.
Front Desk defaults to view/edit; Hotel Admin and System Manager also default
to batch/schedule management. Every service call checks property scope. Batch
IDs and registration IDs are resolved to their actual property rather than
trusting the property's name in a request. Custom capability revocation applies
to service actions; raw Desk/REST reads, lists and writes cannot bypass them.

Mutations serialize on the property row and check revisions. Source ingestion
also locks the reservation. The guest list's durable keys survive ordinary
child-row replacement. Batch rows hold opaque references, revisions, hashes
and outcomes rather than a second copy of personal details. Activity audit
contains action names, opaque references and counts only. RR4 requests bypass
the shared offline cache/replay queue and return `Cache-Control: no-store`.

RR4 drafts follow existing erasure and ID-discard controls. They are not a
hidden retained copy of an ID after checkout. Managers must see an incomplete
record if the full ID is unavailable, rather than a fabricated identifier.
Syncing a historical discarded stay creates an erased opaque entry, so a shared
Guest profile refilled on a later visit cannot restore that older stay's details.

Local checks use synthetic data only:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest kamra.tests.test_rr4_policy kamra.tests.test_rr4_api_mock
cd frontend
node scripts/rr4-check.mjs
node scripts/rr4-ui-check.mjs
npm run build
```

The repository eval harness includes a schema/closed-gate check for an isolated
Frappe test site. A full Frappe site migration, database integration suite and
concurrent database requests still need the isolated CI/test-site environment;
the local mocks do not claim to prove database engine locking or installation.

Before official output is implemented, retain the current template and
versioned codebooks with provenance/checksums, review every column/type/start
row and identity-as-text rule, verify retention against the property's policy,
and add workbook-level synthetic validation. No live filing is authorized by
this PR. Opening this draft does not merge or deploy it.
