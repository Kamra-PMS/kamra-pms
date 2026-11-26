# Hotel Finance: counter income, OTA receivables and reconciliation

**Implementation status:** counter bills, OTA claims, manual upload/import/review/allocation, reports and source records are implemented on the isolated feature branch. The Draft PR remains subject to its disposable-site and browser CI checks. Deployment still requires migration and passing disposable Frappe endpoint/UI checks. This is a documented manual workflow; official Agoda statement compatibility and ERPNext GL mapping remain unverified.

Open **Finance → Books → Hotel Finance** (`/hotel-finance`). The tabs are **Daily close**, **OTA claims**, **Statements**, and **Match and review**. Select the hotel before starting. This workflow records evidence and accounting control movements. Bank/OTA connections, payment execution, accounting transmission, inventory and ร.ร.4 are outside this feature.

## Freeform income at the front desk

Open **Finance → Billing → New counter bill** (`/billing`). Enter the item name, such as laundry or parking, choose an existing active **Revenue Transaction Code** for the selected property, and enter the amount before tax. The category retains its original charge type and GL code. The workflow does not invent an unknown income category. The optional buyer name is for the existing invoice/receipt; it does not create a stay or lease. Buyer names are omitted from the daily-close workpaper.

Creating a counter bill posts one charge to a standalone **Counter Folio** through the existing Folio calculator and Guest ledger. It records an amount still owed and creates no cashier receipt. The staff member can collect later from the ordinary bill page. **Record payment** requires explicit confirmation that money was actually received, and uses the existing PIN, open-till, cashier and Folio Payment paths. Counter receipts accept only ordinary Payment in the bill's home currency; deposits, advances and FX need their own established workflows. Counter supply corrections/refunds remain a review gate; unsupported edit/void/refund actions are hidden rather than changing an immutable supply.

Each counter bill retains an immutable item label, category/GL mapping, currency, business date, request identity and payload digest. Retrying the same creation or receipt action does not create another charge or payment; changing the payload under the same accepted key is blocked. Direct resource edits cannot manufacture a counter charge or receipt. Actual receipts keep their original payment, till and ledger references. No bank connection or payment execution occurs.

Daily close shows counter charge/payment source details and the unpaid, partially paid or paid balance as of the selected property/business date. These details are informational: the existing sales calculation already includes the charge, and the cashier total already includes the actual receipt. They are never added a second time. A freeform item containing text such as `(ORD-` or `EVT-` remains included by explicit Counter Folio provenance; existing POS/banquet duplicate prevention remains in place. CSV/JSON workpapers retain the source/category/tax/balance references and protect freeform text against spreadsheet formulas.

## Standalone Counter income

Open **Billing → New counter bill → Create unpaid counter bill** (`/billing`, then `/billing/:folio`). Enter a freeform income description such as laundry service or parking, the amount before tax, and an existing income category. The category is an enabled Revenue Transaction Code for this property (or a shared category); its identifier, category label and stamped GL code are retained with the charge. Tax uses the selected category/default and supported property tax rates, with HALF_UP cents rounding. An optional buyer name stays on the source bill; close/export does not include it.

Creating the bill posts one immutable `Counter` folio charge and its existing Guest-ledger receivable. It records no payment, OTA receivable, deposit, room stay or bank transfer. Leave an unpaid bill open for later, or open its existing payment panel and choose **Confirm actual receipt** only after staff has checked money actually received. A normal receipt uses the existing cashier/payment ledger path; partial receipts and same-key retries are supported without receiving the amount twice. The first workflow accepts ordinary home-currency Payment receipts only. Counter refunds, charge edits and corrections require separate reviewed billing evidence.

| Synthetic Thai Counter step | Sales before tax | Counter balance | Recorded cashier receipt |
| --- | ---: | ---: | ---: |
| Laundry charge 10.50, VAT 7% = 0.74 | 10.50 | 11.24 | 0.00 |
| Staff confirms actual partial receipt 4.00 | 10.50 | 7.24 | 4.00 |
| Retry that receipt with the same accepted key | 10.50 | 7.24 | 4.00 |
| Staff confirms the remaining 7.24 | 10.50 | 0.00 | 11.24 |

**Hotel Finance → Daily close** includes informational Counter charge/receipt source references, description, category identifier/label, GL, posting date, amount/tax/total and unpaid/partial/paid balances. These amounts are already included once in the existing sales and cashier totals; the Counter source section is not added again. Historical balances come from the dated Guest ledger and payment sources, so tomorrow's receipt does not make yesterday's bill appear paid. Source-backed Counter descriptions containing `(ORD-` or starting with `EVT-` remain ordinary Counter income; existing POS/banquet duplicate-prevention rules still apply to their own postings. Formula-like descriptions and category labels are escaped in manual CSV exports.

## Collection and commission

A claim refers to an existing Agoda reservation, its exact `ota_ref`, a guest folio and already-posted room charges. It does not post room revenue again.

| Collection | Guest bill | OTA receivable | Commission |
| --- | --- | --- | --- |
| Agoda Collect, commission deducted | The existing room amount moves from Guest to AR using an `OTA Prepaid` transfer. This is **not money received**. | Gross amount less the explicitly evidenced deducted commission remains expected. | Deducted commission reduces AR once and creates no supplier bill. |
| Agoda Collect, separate commission | Same noncash transfer; no second guest receipt. | The gross amount remains expected. | Creates one existing Vendor Bill awaiting approval. |
| Property Collect | The guest still owes or pays through the existing bill/payment workflow. | No expected Agoda payout is created. | A separately payable commission uses the existing Vendor Bill awaiting approval. |

Choose `None` only when commission is zero. The reservation's Pay at Hotel flag, exact OTA reference, explicit collection model and written evidence must agree. Unknown/conflicting models are blocked.

The initial claim path accepts one complete, Room-only posted stay whose total exactly agrees with the reservation `amount_after_tax`, folio and Guest ledger. Only one claim is allowed per reservation/folio. Agoda Collect requires the full room amount to remain unpaid in the Guest ledger; no prior room payment or deposit applied to room charges is accepted. Verified prior security-deposit collections and Deposit-ledger refunds are allowed: each payment child must have matching Deposit-only ledger evidence in the same property/currency, the held deposit must remain nonnegative, AR must be zero, and the folio must agree with the existing calculator. The claim transfers the full room gross and leaves the held deposit untouched; the original deposit refund workflow remains in use. Mixed bills, discounts, meal plans, partial room postings, prior transfers and legacy prepaid receipts remain a review gate. Keep non-room extras on a separate guest folio. Claimed room sources and the full OTA transfer metadata become immutable; new Room or Rate Adjustment charges are blocked on every folio of that claimed reservation, including a second folio. This prevents a later edit from recharging the room or making the same transfer a cash refund.

The initial workflow supports the property's explicitly configured, supported two-decimal home currency. Ordinary decimal inputs retain cents exactly; NaN, exponent notation, extra decimals, unknown currencies and FX are rejected. Each input is limited to `999999999.99`. Currency exponents outside two decimals need a separate mapping to the established two-decimal ledger.

## Prepare manual statement CSVs

These are **Travigo manual templates**, not verified official Agoda or bank statement formats. No official Agoda source schema was supplied or verified. An unrecognized file/header is blocked. Finance must map its source statement into the documented template, retaining the original reference and evidence. Do not relabel an unknown downloaded format as one of these templates.

Use UTF-8 CSV (optional UTF-8 BOM), the exact column order and spelling, ISO dates, uppercase property currency, and ordinary decimals without thousands separators. Files are limited to 1 MiB and 2,000 data rows. Each source row/reference must be unique. Date must not exceed the property's open business date. Retrying the same accepted idempotency key with the identical payload returns the existing import without new rows. Duplicate content under a new key is blocked and points to the existing statement; reordered or renamed files cannot reuse an imported source reference. Upload retries reuse the private File before or after binding. Reusing an idempotency key for a different payload is blocked.

### Agoda manual template: `travigo-agoda-v1`

```csv
row_id,batch_ref,booking_ref,posting_date,currency,kind,amount
SYN-OTA-001,SYN-BATCH-001,SYN-BOOKING-001,2031-03-12,THB,Payout,850.00
```

| Field | Manual mapping and required evidence |
| --- | --- |
| `row_id` | A stable unique source line identifier; retain it when re-exporting. |
| `batch_ref` | The payout/batch identifier evidenced by the supplied source. |
| `booking_ref` | Exact reservation `ota_ref`; no fuzzy name/date matching. |
| `posting_date` | Source transaction date, independent from import/allocation business date. |
| `currency` | Property home currency; no inferred FX. |
| `kind` | Explicit `Payout`, `Refund`, `Adjustment`, `Offset` or `Commission`. |
| `amount` | Signed source amount using the manual semantics below. |

A `Payout` is positive. `Refund` and `Commission` rows are negative. `Adjustment` and `Offset` may have either sign. These signs are definitions of this manual template; they do not assert the sign conventions in an official Agoda file.

### Bank manual template: `travigo-bank-v1`

```csv
row_id,bank_ref,posting_date,currency,direction,amount
SYN-BANK-001,SYN-BANK-TRANSFER-001,2031-03-12,THB,Credit,850.00
```

`bank_ref` must identify one bank transaction uniquely across the selected property, including its bank accounts. If source IDs overlap across accounts, prepend an account identifier during manual normalization and retain the mapping to the original statement. `direction` is `Credit` or `Debit`; `amount` is always positive. The stored signed amount is positive for credit and negative for debit. Do not collapse separate bank transactions to reuse the same reference.

## Import, review and allocate

1. Upload the CSV as an owner-private, unattached file through the authorized upload workflow. The import service binds it to its OTA Statement Import record after validating access and property scope. Do not attach it to Property, where inherited read access could expose the statement. Public files, cross-property attachments and arbitrary remote URLs are not statement sources.
   Import refuses a source that already has an explicit File share, or another File record with the same URL or native content hash. Refusal leaves its owner, shares and bytes unchanged. Once bound, the source and aliases cannot receive new or updated File shares; ordinary unrelated File sharing and removal of shares keep their existing behavior. Protected byte references include previous URLs/hashes and thumbnails; pre-controller checks cover the native privacy-transition and deletion targets. Disposable native ordering fixtures use assertion sentinels, so no protected bytes are moved or deleted while checking the guard. Native read fixtures include revoked and other-property readers. If the file evidence is busy, admission fails with a retry message before changing owner, shares or financial records. Retry after the other file operation finishes.
2. Import with the explicit source kind and matching manual template. Importing creates evidence in **Pending Review** and creates no receipts, AR settlement or revenue.
3. Review the source and mapping; approve or reject with a note. Rejected and pending evidence remains visible. Approval alone still posts no money.
4. Select the claim, approved Agoda evidence and bank evidence. Review the kind, exact amount, currency, source reference and note before posting an allocation.
5. A bank credit can be allocated partially or across several claims. Each allocation consumes only its portion, and unallocated remainder stays visible. The same evidence cannot be consumed twice. Bank and Agoda rows show Unmatched, Partially Matched or Matched; a bank row used across claims is marked as a batch.

| Allocation | AR effect for a positive entered amount | Recorded bank cash |
| --- | --- | --- |
| Payout | Reduces AR | Positive; requires bank credit and approved payout evidence. |
| Refund | Reopens AR within the previously received amount | Negative; requires bank debit and approved refund evidence. |
| Adjustment | Increases AR | Zero; requires approved adjustment evidence and review note. Negative adjustments reduce AR. |
| Offset | Reduces AR | Zero; requires approved Offset evidence and review note. Negative offsets increase AR. |

Commission statement rows are visible as evidence only. Deducted commission is already accounted for by the claim and cannot be allocated again as an Offset.

Example: gross room bill 1,000, deducted commission 150 gives expected AR 850 and cash received zero. A reviewed adjustment of +50 increases AR to 900. A reviewed bank payout of 900 clears AR and records bank evidence of 900. Importing either statement by itself changes none of those ledger balances.

Claim cancellation and correction of claimed room sales are currently unsupported and require accounting review. Reconciliation Adjustment/Offset entries change AR only: they do not change sales, correct room revenue or issue a credit note.

Allocation records, source rows and initial claims are immutable. Use newly evidenced correcting entries rather than editing a posted amount. Each record retains property/currency, source identity, actor/time, business date and its ledger reference. Partial, unmatched, adjustment, refund and offset items remain reviewable rather than being silently dropped.

## Synthetic walkthrough

Use **Finance → Books → Hotel Finance** (`/hotel-finance`) with the synthetic THB fixture. Two room bills of 1,000 each have evidenced deducted commission of 150 each, so initial expected AR is 1,700. This example uses the existing `Offset` kind for a specifically evidenced settlement fee; it does not add a Fee type or reallocate commission.

| Step and menu | Reviewed action | OTA AR closing | Reviewed bank net |
| --- | --- | ---: | ---: |
| OTA claims | Two noncash claims: gross 2,000 less commission 300 | 1,700.00 | 0.00 |
| Statements | Import and approve Agoda/bank evidence only | 1,700.00 | 0.00 |
| Match and review | Adjustment +50 and known settlement-fee Offset 20 | 1,730.00 | 0.00 |
| Match and review | Allocate the shared bank credit: 600 + 800 to two claims | 330.00 | 1,400.00 |
| Match and review | Reviewed bank-debit refund 100 | 430.00 | 1,300.00 |
| Match and review | Reject an attempt to allocate the already deducted Commission row | 430.00 | 1,300.00 |
| Daily close | Review controls and export the same totals/digest | 430.00 | 1,300.00 |

The 1,500 credit retains a visible partial remainder of 100; another credit of 75 remains unmatched. Recorded cashier receipts stay zero throughout. Import/review creates evidence only: after the initial noncash claim transfers, AR movements post only through reviewed allocations. Original room sales are unchanged. The rejected double-commission attempt leaves report totals and source digest unchanged.

## Daily close and manual export

Choose a property and business date on **Daily close**.

- Sales reuse the existing night audit revenue calculation across folio/POS/banquet sources, before tax, including its existing duplicate-prevention rules. Claims, imports and payouts do not create sales.
- Movement totals and journal/cashier entries use the selected business date. Claim balances, statement review state and unmatched/partial backlog are **as of** that date.
- Expected payouts and OTA AR are separate from recorded cashier receipts and reviewed bank allocations. Import totals are not added to cash. Legacy Folio Payment rows without cashier evidence remain outside the cashier receipt total.
- The original bank/statement date is retained as evidence. An allocation posts on the property's current business date, so backdated bank evidence does not silently rewrite a closed day. Adjustment/offset summary amounts use signed AR reductions: a negative summary increases AR.
- OTA AR opening + debits − credits = closing. Closing must agree with the sum of the claim controls; each claim is checked against its ledger sources. Any mismatch is visible under checks.
- A source digest covers the dated source rows, totals and checks. Regeneration with unchanged sources yields the same digest. CSV/JSON exports carry the same totals and digest as the report; references and other untrusted text are protected against spreadsheet formulas.

**CSV** is a scoped review workpaper with section names and source references. **JSON** retains the full workpaper. Neither is a validated import format for a specific accounting package or an automatic journal transmission. Existing **Finance → Accounting Export** (`/accounting-export`, closed invoice/calendar-date export) remains available and has a different purpose.

The existing End of Day/night audit pack stores a **ledger-only Hotel Finance summary**: opening/debit/credit/closing controls, source digest and check counts. Night audit packs are readable by a wider operational audience, so private statement files, rows, bank details, claim references and review notes are excluded. Authorized Finance users can regenerate/export the full workpaper from Hotel Finance; the underlying financial evidence remains immutable. Historical import review uses the review business date rather than applying today's approval status to yesterday.

## Permissions, implementation and review gates

Claims and statement evidence require their own read permission. Claim creation and statement upload/import/review/allocation currently require `OTA Finance Claim:create_claim`; they do not implement separate maker/checker roles. Public report/export endpoints also require source read access in addition to the existing finance report/accounting-export permission. Explicit property checks apply even when a record ID is supplied. The new records cannot be created/edited/deleted through ordinary resource writes. Statements remain private.

The financial posting boundary is the established `kamra.ledger.write_ledger_entry` / `record_payment_ledger`, with the existing Guest and AR ledgers. The workflow adds evidence and allocation records, not a second ledger. Separate commission bills use `kamra.payables.create_vendor_bill` and await the existing approval workflow; Hotel Finance does not approve, pay or transmit them.

**ERPNext review gate:** the manual workpaper has no verified ERPNext GL mapping. `kamra/erpnext_bridge.py` rejects daily journal preview/post for a property/business date containing `OTA Finance Claim` or `OTA Finance Allocation` postings with `OTA_FINANCE_GL_REVIEW`, before accounting transmission. It also blocks supplier-bill/payment sync for the exact separate commission Vendor Bill linked by `OTA Finance Claim.vendor_bill`. These explicit guards protect affected OTA days/bills even when bridge settings are enabled; ordinary bridge days and unrelated supplier bills retain their existing behavior. A reviewed mapping and implementation are required before lifting the gate.

| Area | Code/menu |
| --- | --- |
| Standalone counter charge and actual receipt | `kamra/counter_income.py`, existing `kamra/api.py::add_folio_payment`; Finance → Billing → New counter bill / existing bill |
| Counter charge-only bill and confirmed receipts | `kamra/counter_income.py`, existing `kamra/api.py` payment path; Billing → New counter bill |
| Claim evidence and noncash transfer | `kamra/ota_finance.py`; Hotel Finance → OTA claims |
| Exact amounts and service-only writes | `kamra/ota_finance_money.py` |
| Manual CSV schema | `kamra/ota_finance_templates.py` |
| Original private-file protection | `kamra/ota_finance_file.py` cooperative File extension; guards run before native move/delete effects |
| Imports/review/allocations | `kamra/ota_finance_reconciliation.py`; Statements / Match and review |
| Close and export | `kamra/hotel_finance_reports.py`, `kamra/hotel_finance_export.py`; Daily close |
| Historical review projection | `kamra/hotel_finance_history.py`; later review metadata is excluded from past workpapers |
| Saved existing night audit section | `kamra/night_audit.py::build_pack`; Finance → End of Day → Audit history |
| Existing invoice export | `kamra/accounting.py`; Finance → Accounting Export |
| OTA ERPNext mapping gate | `kamra/erpnext_bridge.py`; affected days and linked commission bills are blocked |

Remaining operational gates are official source-schema verification; real statement mapping review; mixed/legacy bill mapping; FX/other currency precision; and a reviewer-approved accounting-package mapping. The disposable Frappe and browser CI checks must pass on the PR before merge; their recorded results are the verification evidence. No live hotel files, transactions, bank/OTA API calls, payments, accounting transmissions, merge or deployment are part of fixture verification.

Coordination boundaries: Apartment owns deposits/security-deposit corrections and leases. The manual payout task owns payment requests/approval/evidence. This feature uses existing Vendor Bill creation and does not duplicate either workflow. Shared navigation, hooks, permission registration and billing guards require conflict review when those branches are combined.

## Branch integration review

The original work started from develop `2bb7867`; the final publication preserves the later `2565fbd` version/health changes and rebuilds the shipped frontend. Review the shared-file hunks when combining sibling work; no sibling feature is copied into this branch.

- [Manual payout PR #6](https://github.com/champ6803/travigo-pms/pull/6): retain this branch's four property-scoped finance DocTypes and `ProtectedStatementFile` extension. Preserve payout's hook append loops so both File validation/deletion/rename guards and payout permission hooks remain. In `sync_vendor_bill`, retain payout's early `is_manual_payout` return and this branch's OTA commission guard before supplier/account mapping, plus the OTA daily-journal gates.
- [RR4 PR #5](https://github.com/champ6803/travigo-pms/pull/5) and [quota PR #4](https://github.com/champ6803/travigo-pms/pull/4): combine their additive navigation/API/hooks changes with Hotel Finance; keep each route, endpoint and property-scope registration.
- Apartment owns deposit calculations and lease changes. This branch only verifies existing Deposit ledger evidence and preserves the existing collection/refund writers while transferring the unpaid room gross.

## Fixture verification

Offline safety checks:

```bash
python -B -m unittest kamra.tests.test_ota_finance_templates kamra.tests.test_hotel_finance_export kamra.tests.test_hotel_finance_history kamra.tests.test_hotel_finance_entrypoints kamra.tests.test_ota_finance_resource_guards kamra.tests.test_ota_finance_reconciliation_entrypoints -v
```

On a disposable, migrated Frappe test site, run the normal endpoint fixtures:

```bash
bench --site SYNTHETIC_TEST_SITE run-tests --app kamra --module kamra.tests.test_ota_finance_claims
bench --site SYNTHETIC_TEST_SITE run-tests --app kamra --module kamra.tests.test_ota_finance_reconciliation
bench --site SYNTHETIC_TEST_SITE run-tests --app kamra --module kamra.tests.test_hotel_finance_reports
bench --site SYNTHETIC_TEST_SITE run-tests --app kamra --module kamra.tests.test_counter_income
```

The report fixture invokes ordinary Counter bill/payment and claim/upload/import/review/allocation/report/export functions, uses synthetic hotels, fixed 2031 dates and per-test rollback, and removes only the private upload paths it created. It checks no second sales/cash receipt, two claims sharing a partly allocated bank credit, unmatched evidence, adjustment/offset/refund AR controls, Commission visibility without reallocation, source digest, property restrictions, actual later-review cutoffs, Counter charge-only/partial/paid receipt states and replay, freeform category/GL references, formula-safe source labels, buyer-name omission, and identical download totals. The isolated-site suite must pass before merge. The offline CSV checks alone do not verify Frappe permissions, database concurrency or HTTP routing.

CI runs these installed fixtures on disposable `test.localhost` before the existing backend harness. Frontend CI builds the normal SPA, installs Playwright Chromium and runs `frontend/scripts/hotel-finance-check.mjs` with intercepted synthetic HTTP fixtures; it never points that test at DEV or an operational hotel. The lightweight client contract check is `node frontend/scripts/hotel-finance-contract-check.mjs`; the Counter equivalents are `frontend/scripts/counter-income-contract-check.mjs` and `frontend/scripts/counter-income-check.mjs`.
