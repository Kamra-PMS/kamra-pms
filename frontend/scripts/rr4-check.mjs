#!/usr/bin/env node
/** Synthetic-only regression checks for the manual RR4 review client. */
import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"

const code = ts.transpileModule(fs.readFileSync(new URL("../src/lib/rr4.ts", import.meta.url), "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText
const calls = []
const exports = {}
new Function("require", "exports", code)(() => ({ frappeFetch: async (path, init) => {
  calls.push({ path, init })
  return { message: { synthetic: true } }
} }), exports)
const { readyForReview, selectedReadyRows, canExport, validRange, localStamp, localToday, statusText, registrationIssueText, rr4Api } = exports
const row = (name, state = "draft", errors = []) => ({ name, revision: 4, state, errors })
const ready = row("SYNTHETIC-READY")
const incomplete = row("SYNTHETIC-MISSING", "draft", [{ field: "nationality", code: "required", message: "Required" }])
const accepted = row("SYNTHETIC-ACCEPTED", "accepted")
const exported = row("SYNTHETIC-EXPORTED", "exported")
const rejected = row("SYNTHETIC-REJECTED", "rejected")
assert.equal(readyForReview(ready), true)
for (const blocked of [incomplete, accepted, exported, rejected]) assert.equal(readyForReview(blocked), false)
assert.deepEqual(selectedReadyRows([ready, incomplete, accepted, exported, rejected], new Set([ready.name, accepted.name, incomplete.name, exported.name, rejected.name])), [ready], "Only complete drafts enter a new review batch; accepted records never repeat")
const batch = { name: "SYNTHETIC-BATCH", revision: 1, status: "draft", rows: [{ registration: ready.name }] }
const register = { capabilities: { can_edit: true, can_manage: true }, export_gate: { allowed: false, reasons: ["Official template has not been verified"] } }
assert.equal(canExport(batch, register), false, "No verified template means official export remains closed")
assert.equal(canExport(batch, { ...register, export_gate: { allowed: true, reasons: [] } }), true)
assert.equal(canExport({ ...batch, status: "exported" }, { ...register, export_gate: { allowed: true } }), false, "Exported batches are not exported again")
assert.equal(canExport(batch, { ...register, capabilities: { can_manage: false }, export_gate: { allowed: true } }), false, "Staff cannot export")
assert.equal(canExport({ ...batch, rows: [] }, { ...register, export_gate: { allowed: true } }), false)
assert.equal(validRange("2028-02-29", "2028-03-01"), true)
assert.equal(validRange("2026-02-29", "2026-03-01"), false)
assert.equal(validRange("2026-11-27", "2026-11-26"), false)
assert.equal(validRange("2026-11-26", ""), false)
assert.equal(localStamp("2026-11-26 00:05:00", "th"), "26/11/2569 00:05", "Property wall-clock date is retained around midnight")
assert.equal(localStamp("2026-11-26 23:55:00", "en"), "26/11/2026 23:55")
assert.equal(localStamp(null), "—")
assert.equal(localToday(new Date("2026-11-26T17:05:00Z")), "2026-11-27", "Default date follows Thailand rather than the browser timezone")
assert.equal(registrationIssueText({field:"nationality",code:"required",message:"This information is required."}, "th"), "สัญชาติ: กรุณาระบุข้อมูล")
assert.match(statusText("accepted", "en"), /Manager-confirmed/)
assert.match(statusText("exported", "en"), /pending/)
await rr4Api.register("SYNTHETIC-PROPERTY", "2026-11-26", "2026-11-26")
await rr4Api.createBatch("SYNTHETIC-PROPERTY", "2026-11-26", "2026-11-26", [ready])
await rr4Api.recordResult(batch.name, 1, [{ registration: ready.name, outcome: "rejected", reason_code: "missing_data" }], true)
assert.equal(calls.length, 3)
assert.equal(JSON.parse(calls[2].init.body).evidence_confirmed, true)
for (const call of calls) {
  assert.equal(call.init.method, "POST")
  assert.equal(call.init.cache, "no-store", "RR4 bypasses cached/offline-replayed API calls")
  assert.ok(call.path.startsWith("/api/method/kamra.rr4."))
}
assert.deepEqual(JSON.parse(calls[1].init.body).registrations, [{ name: ready.name, revision: 4 }], "Review preserves the optimistic revision")
assert.deepEqual(JSON.parse(calls[2].init.body).outcomes, [{ registration: ready.name, outcome: "rejected", reason_code: "missing_data" }])
console.log("RR4 synthetic client checks passed")
