#!/usr/bin/env node
/** Counter charge client contracts; no server, private data or receipts. */
import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"
const calls = [], api = { call: async (method, params) => { calls.push({ method, params }); return { folio: "SYNTH-COUNTER", receipt_recorded: false } } }
const source = ts.transpileModule(fs.readFileSync(new URL("../src/lib/counterIncome.ts", import.meta.url), "utf8"), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText
const counter = {}
new Function("require", "exports", source)((name) => { assert.equal(name, "./api"); return api }, counter)
const draft = { ...counter.emptyCounterIncome(), description: '<img src=x onerror="synthetic()"> parking', amount: "120.25", income_category: "SYNTH-MISC", bill_to_name: "Synthetic buyer", tax_rate: "0.00" }
assert.equal(counter.counterIncomeIssue(draft), null)
for (const patch of [{ description: " " }, { description: "x\nline" }, { description: "x".repeat(141) }, { amount: "0.00" }, { amount: "1.001" }, { amount: "-1" }, { amount: "1e3" }, { amount: "NaN" }, { amount: "1000000000" }, { income_category: "" }, { bill_to_name: "x\tbuyer" }, { tax_rate: "Infinity" }]) assert.ok(counter.counterIncomeIssue({ ...draft, ...patch }), JSON.stringify(patch))
for (const amount of ["0.01", "1", "999999999.99"]) assert.equal(counter.counterIncomeIssue({ ...draft, amount }), null)
const key = counter.counterIncomeKey("SYNTH-PROP-A", draft)
assert.equal(counter.counterIncomeKey("SYNTH-PROP-A", { ...draft }), key)
for (const patch of [{ amount: "120.26" }, { description: "Laundry" }, { income_category: "SYNTH-LAUNDRY" }, { bill_to_name: "Other buyer" }, { tax_rate: "7.00" }]) assert.notEqual(counter.counterIncomeKey("SYNTH-PROP-A", { ...draft, ...patch }), key)
assert.notEqual(counter.counterIncomeKey("SYNTH-PROP-B", draft), key)
await counter.counterIncomeCategories("SYNTH-PROP-A")
assert.equal(calls.at(-1).method, "kamra.counter_income.counter_income_categories")
const result = await counter.createCounterBill("SYNTH-PROP-A", draft, "SYNTH-COUNTER-KEY")
assert.equal(result.receipt_recorded, false)
assert.deepEqual(calls.at(-1), { method: "kamra.counter_income.create_counter_bill", params: { property: "SYNTH-PROP-A", description: draft.description, amount: "120.25", income_category: "SYNTH-MISC", bill_to_name: "Synthetic buyer", tax_rate: "0.00", idempotency_key: "SYNTH-COUNTER-KEY" } })
assert.equal(calls.some((entry) => /payment|close_folio/.test(entry.method)), false, "creating an unpaid bill never records a receipt or closes an invoice")
assert.deepEqual(counter.counterIncomeParams("SYNTH-PROP-A", { ...draft, bill_to_name: " ", tax_rate: "" }), { property: "SYNTH-PROP-A", description: draft.description, amount: "120.25", income_category: "SYNTH-MISC" })
console.log("counter-income-contract-check: freeform literal labels, decimal precision/ranges, explicit categories, scoped retry identity, optional buyer/tax and charge-only creation passed (synthetic client checks only)")
