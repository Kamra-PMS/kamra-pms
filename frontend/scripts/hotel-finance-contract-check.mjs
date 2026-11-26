#!/usr/bin/env node
/** Synthetic client contract checks; imports the real frontend API module.
 * Does not start or contact a Frappe server or post any financial records.
 */
import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"
const calls = [], uploads = []
let generated = 0
const api = {
  call: async (method, args) => { calls.push({ method, args }); return { fixture: true } },
  newIdempotencyKey: () => `synthetic-key-${++generated}`,
  postRaw: async (url, form) => { uploads.push({ url, fields: [...form.keys()], property: form.get("property") }); return new Response(JSON.stringify({ message: { file: "SYNTH-PRIVATE-FILE" } }), { headers: { "Content-Type": "application/json" } }) },
  serverError: () => "Sanitized server message",
}
const output = ts.transpileModule(fs.readFileSync(new URL("../src/lib/hotelFinance.ts", import.meta.url), "utf8"), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText
const finance = {}
new Function("require", "exports", output)((name) => { assert.equal(name, "./api"); return api }, finance)
const claim = { folio: "SYNTH-FOLIO", collection_mode: "Agoda Collect", gross_amount: "999999999999999.99", commission_amount: "0.01", commission_mode: "Deducted", source_ref: "SYNTH-BOOKING", evidence: "Synthetic verified terms" }
await finance.createClaim("SYNTH-PROP-A", claim, "SYNTH-IDEMPOTENCY")
assert.equal(calls.at(-1).method, "kamra.ota_finance.create_claim")
assert.equal(calls.at(-1).args.gross_amount, "999999999999999.99", "client preserves decimal text; server decides its allowed range")
assert.equal(calls.at(-1).args.commission_amount, "0.01")
const batchRow = { kind: "Bank", entry_kind: "Credit", status: "Matched", batch: true, claim_count: 2, allocation_count: 3 }
assert.equal(finance.statementRowMatches(batchRow, "Batch"), true, "one bank transfer covering distinct claims is discoverable independently of matching status")
assert.equal(finance.statementRowMatches({ ...batchRow, batch: false, claim_count: 1, allocation_count: 3 }, "Batch"), false, "repeated partial allocations on one claim are not a batch")
assert.equal(finance.statementRowMatches({ ...batchRow, kind: "Agoda" }, "Batch"), false, "an OTA batch reference is not itself a multi-claim bank batch")
assert.equal(finance.statementRowMatches(batchRow, "Matched"), true)
assert.equal(finance.statementRowMatches(batchRow, "Partial"), false)
assert.equal(finance.statementRowMatches(batchRow, "all"), true)
const allocation = { claim: "SYNTH-CLAIM", bank_row: "SYNTH-BANK", statement_rows: [{ row: "SYNTH-OTA", amount: "1234.01" }], amount: "1234.01", kind: "Payout", note: "Synthetic evidence review" }
await finance.allocate("SYNTH-PROP-A", allocation, "SYNTH-ALLOCATION-KEY")
assert.equal(calls.at(-1).method, "kamra.ota_finance_reconciliation.allocate")
assert.equal(calls.at(-1).args.amount, "1234.01")
assert.deepEqual(JSON.parse(calls.at(-1).args.statement_rows), allocation.statement_rows)
assert.equal(calls.at(-1).args.property, "SYNTH-PROP-A")
assert.equal(finance.templateFor("Agoda"), "travigo-agoda-v1")
assert.equal(finance.templateFor("Bank"), "travigo-bank-v1")
await finance.importStatement("SYNTH-PROP-A", "Bank", "SYNTH-PRIVATE-FILE", "SYNTH-IMPORT-KEY")
assert.equal(calls.at(-1).args.template, "travigo-bank-v1")
assert.equal(calls.at(-1).args.file, "SYNTH-PRIVATE-FILE")
await finance.reviewImport("SYNTH-PROP-A", "SYNTH-IMPORT", false, "Synthetic rejected evidence")
assert.equal(calls.at(-1).args.approve, 0)
assert.equal(await finance.uploadStatement("SYNTH-PROP-A", new File(["row_id,amount\nSYNTH,1.00"], "synthetic.csv", { type: "text/csv" })), "SYNTH-PRIVATE-FILE")
assert.deepEqual(uploads.at(-1), { url: "/api/method/kamra.ota_finance_reconciliation.upload_statement", fields: ["property", "file"], property: "SYNTH-PROP-A" }, "no broad Property attachment fields are sent")
await assert.rejects(() => finance.uploadStatement("SYNTH-PROP-A", new File(["x"], "synthetic.txt")), /UTF-8 CSV/)
await assert.rejects(() => finance.uploadStatement("SYNTH-PROP-A", new File([new Uint8Array(1024 * 1024 + 1)], "oversized.csv")), /1 MB/)
assert.equal(uploads.length, 1, "invalid files never leave the client")
const keys = finance.actionKeys(), payload = { property: "SYNTH-PROP-A", amount: "0.01" }
const original = keys.for(payload)
assert.equal(keys.for({ ...payload }), original, "same reviewed action reuses its key on retries")
assert.notEqual(keys.for({ ...payload, property: "SYNTH-PROP-B" }), original, "property scope is part of the action")
assert.notEqual(keys.for({ ...payload, amount: "0.02" }), original, "edited amount starts another action")
keys.done(payload)
assert.notEqual(keys.for(payload), original, "completed action releases its retry key")
assert.equal(finance.financeError({ status: 500, body: "Traceback private data" }), "Sanitized server message")
assert.equal(finance.financeError(new Error("Traceback unexpected private response")), "Sanitized server message")
const dictionaryCode = ts.transpileModule(fs.readFileSync(new URL("../src/i18n/hotelFinance.ts", import.meta.url), "utf8"), { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText
const dictionaries = {}
new Function("exports", dictionaryCode)(dictionaries)
const base = { "Existing private locale key": "คงข้อความเดิม" }, thai = dictionaries.withHotelFinanceDictionary("th", base)
assert.equal(thai["Hotel Finance"], "การเงินโรงแรม")
assert.equal(thai["Existing private locale key"], "คงข้อความเดิม")
assert.strictEqual(dictionaries.withHotelFinanceDictionary("th", base), thai)
assert.strictEqual(dictionaries.withHotelFinanceDictionary("en", base), base)
console.log("hotel-finance-contract-check: decimal text, scoped reviewed allocations, distinct-claim batch filtering, manual templates, private upload fields/limits, idempotent retries, safe errors and additive Thai dictionary passed (synthetic client checks only)")
