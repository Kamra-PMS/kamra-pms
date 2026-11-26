#!/usr/bin/env node
/** Synthetic contract checks. No server, credentials, invoices or real leases. */
import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"

const source = fs.readFileSync(new URL("../src/lib/apartment.ts", import.meta.url), "utf8")
const code = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText
const helpers = {}
new Function("exports", code)(helpers)
const { apartmentTermEnd, isApartmentDate, apartmentDraftIssue, apartmentDraftKey, apartmentPreviewParams, apartmentCreateParams } = helpers
const pendingSegment = { room: "SYNTH-ROOM-101", room_block: "SYNTH-BLOCK-101", from_date: "2026-01-31", to_date: "2026-11-26", handover_status: "Pending" }
const currentSegment = { room: "SYNTH-ROOM-102", room_block: "SYNTH-BLOCK-102", from_date: "2026-11-26", to_date: "9999-12-31", handover_status: "Current" }
assert.deepEqual(helpers.apartmentPendingUnits({ occupancy_segments: [pendingSegment, currentSegment] }), [pendingSegment])
assert.deepEqual(helpers.apartmentPendingUnits({ occupancy_segments: [pendingSegment], pending_unit_handovers: [] }), [], "explicit server handover list wins")
assert.deepEqual(helpers.apartmentPendingUnits({ occupancy_segments: [{ ...pendingSegment, handover_status: "Ready" }, currentSegment] }), [], "a completed prior-room handover never frees the current room")
assert.equal(helpers.apartmentAmount("999999999999999.99"), "999,999,999,999,999.99", "currency cents survive beyond Number precision")
const allDepositEvents = ["Receipt", "Withheld", "Applied", "RefundConfirmed"]
assert.deepEqual(helpers.apartmentDepositEvents(null, "Active"), [])
assert.deepEqual(helpers.apartmentDepositEvents({ can_manage: true }, "Active"), [], "missing capabilities fail closed")
assert.deepEqual(helpers.apartmentDepositEvents({ can_manage: true, allowed_event_types: allDepositEvents, can_approve_finance: false }, "Active"), ["Receipt"], "explicit finance denial wins even if event list is overbroad")
assert.deepEqual(helpers.apartmentDepositEvents({ can_manage: true, allowed_event_types: allDepositEvents, can_approve_finance: true }, "Active"), allDepositEvents)
assert.deepEqual(helpers.apartmentDepositEvents({ can_manage: true, allowed_event_types: allDepositEvents, can_approve_finance: true }, "Closed"), allDepositEvents.slice(1))
assert.deepEqual(helpers.apartmentDepositEvents({ can_manage: false, allowed_event_types: allDepositEvents, can_approve_finance: true }, "Active"), [])

for (const [start, months, end] of [
  ["2026-01-31", 1, "2026-02-28"],
  ["2024-01-31", 1, "2024-02-29"],
  ["2024-02-29", 12, "2025-02-28"],
  ["2026-01-31", 6, "2026-07-31"],
  ["2026-01-31", 18, "2027-07-31"],
  ["2026-01-31", 24, "2028-01-31"],
  ["2026-01-31", 37, "2029-02-28"],
  ["0001-01-31", 1, "0001-02-28"],
]) assert.equal(apartmentTermEnd(start, months), end)
for (const value of ["2026-02-29", "2026-13-01", "0000-01-01", "2026-1-01", "2026-01-01T00:00:00Z"])
  assert.equal(isApartmentDate(value), false)
for (const months of [0, -1, 1.5, NaN, Infinity, Number.MAX_SAFE_INTEGER])
  assert.equal(apartmentTermEnd("2026-01-31", months), "")
assert.equal(apartmentTermEnd("9999-12-01", 1), "")

const draft = { property: "SYNTH-PROP-A", room: "SYNTH-ROOM-101", tenant_name: "Synthetic tenant", start_date: "2026-01-31", end_date: "", term_months: 24, billing_interval_months: 6, monthly_rent: "12000.50" }
assert.equal(apartmentDraftIssue(draft), null)
assert.equal(apartmentDraftIssue({ ...draft, monthly_rent: "0" }), null)
for (const delta of [{ room: "" }, { tenant_name: " " }, { monthly_rent: "NaN" }, { monthly_rent: "-1" }, { monthly_rent: "1.234" }, { billing_interval_months: 3 }, { term_months: 0 }, { start_date: "2026-02-30" }])
  assert.ok(apartmentDraftIssue({ ...draft, ...delta }))
const custom = { ...draft, term_months: undefined, end_date: "2028-03-17" }
assert.equal(apartmentDraftIssue(custom), null)
assert.ok(apartmentDraftIssue({ ...custom, end_date: draft.start_date }))
assert.deepEqual(apartmentPreviewParams(draft), {
  property: draft.property, start_date: draft.start_date, end_date: "", term_months: 24,
  billing_interval_months: 6, monthly_rent: "12000.50",
})
assert.equal(apartmentPreviewParams(custom).end_date, "2028-03-17")
assert.ok(!("term_months" in apartmentPreviewParams(custom)))
const preview = { start_date: draft.start_date, end_date: "2028-01-30", term_end: "2028-01-31", billing_interval_months: 6, monthly_rent: "12000.50", schedule: [], total: "288012.00" }
assert.deepEqual(apartmentCreateParams(draft, preview, "SYNTH-IDEMPOTENCY"), {
  property: draft.property, room: draft.room, tenant_name: draft.tenant_name,
  start_date: draft.start_date, end_date: "2028-01-31", billing_interval_months: 6,
  monthly_rent: "12000.50", idempotency_key: "SYNTH-IDEMPOTENCY",
})
for (const delta of [{ property: "SYNTH-PROP-B" }, { room: "SYNTH-ROOM-102" }, { tenant_name: "Another synthetic tenant" }, { term_months: 18 }, { billing_interval_months: 12 }, { monthly_rent: "13000" }])
  assert.notEqual(apartmentDraftKey(draft), apartmentDraftKey({ ...draft, ...delta }), "edited or switched scope invalidates reviewed preview")
assert.equal(apartmentDraftKey({ ...draft, billing_interval_months: 1 }).includes("24"), true)

function loadPure(relative, imports = {}) {
  const compiled = ts.transpileModule(fs.readFileSync(new URL(relative, import.meta.url), "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText
  const api = {}
  new Function("require", "exports", compiled)((name) => {
    if (name in imports) return imports[name]
    throw new Error(`Unexpected test import ${name}`)
  }, api)
  return api
}
const migration = loadPure("../src/lib/apartmentImport.ts")
const header = "external_id,room,tenant_name,start_date,end_date,monthly_rent"
const imported = migration.parseApartmentCSV(`\uFEFF${header}\r\n00042,SYNTH-ROOM,"Synthetic, \"\"quoted\"\" tenant",2026-01-01,2028-01-01,999999999999999.99\r\n`)
assert.equal(imported[0].external_id, "00042")
assert.equal(imported[0].tenant_name, 'Synthetic, "quoted" tenant')
assert.equal(imported[0].monthly_rent, "999999999999999.99")
assert.throws(() => migration.parseApartmentCSV(`${header}\n00042,SYNTH-ROOM,"Unclosed,2026-01-01,2028-01-01,1`))
assert.throws(() => migration.parseApartmentCSV("room,room\nA,B"))
assert.throws(() => migration.parseApartmentCSV(`${header},unsupported\nA,B,C,2026-01-01,2028-01-01,1,X`))
assert.throws(() => migration.parseApartmentCSV(`${header}\n`))
assert.throws(() => migration.parseApartmentCSV(`${header}\n${Array.from({ length: 101 }, (_, i) => `${i},R,T,2026-01-01,2028-01-01,1`).join("\n")}`))
assert.deepEqual(migration.parseApartmentImport('[{"external_id":"00042"}]', "synthetic.json"), [{ external_id: "00042" }])
assert.throws(() => migration.parseApartmentImport('{"external_id":"00042"}', "synthetic.json"))

const dictionary = loadPure("../src/i18n/apartment.ts")
const variables = (value) => [...value.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort()
for (const [english, thai] of Object.entries(dictionary.APARTMENT_THAI)) assert.deepEqual(variables(thai), variables(english), `Thai placeholders: ${english}`)
let canonicalTranslations = {}
const translator = loadPure("../src/lib/i18n.ts", {
  react: {}, "./dir": { getLang: () => "th" }, "./locales": { dictionaryFor: () => canonicalTranslations }, "../i18n/apartment": dictionary,
})
assert.equal(translator.t("Apartment"), "อพาร์ตเมนต์")
assert.equal(translator.t("Every {n} months", { n: 6 }), "ทุก 6 เดือน")
canonicalTranslations = { Apartment: "คำแปลที่สถานที่ตั้งไว้" }
assert.equal(translator.t("Apartment"), "คำแปลที่สถานที่ตั้งไว้", "existing translations retain precedence")
console.log("apartment-check: calendar/cadence/long horizons, exact money, scope, source CSV/JSON and Thai interpolation passed")
