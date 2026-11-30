#!/usr/bin/env node
/** Pure regression checks for the dishes the till asks about at Settle. */
import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"

const load = (path) => {
  const code = ts.transpileModule(fs.readFileSync(new URL(path, import.meta.url), "utf8"), {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
      esModuleInterop: true,
    },
  }).outputText
  const mod = {}
  new Function("exports", code)(mod)
  return mod
}
const { unsentItems } = load("../src/lib/unsentItems.ts")

const line = (row, kot_status, voided = 0) => ({ row, item_name: row, qty: 1, kot_status, voided })
const bill = (status, items) => ({ status, items })
const waiting = [{ key: "c1", item_name: "Water", qty: 2 }]

assert.deepEqual(
  unsentItems(bill("Preparing", [line("Nasi", "Fired"), line("Teh", "New")]), waiting),
  [{ key: "Teh", name: "Teh", qty: 1 }, { key: "c1", name: "Water", qty: 2 }],
  "saved but never sent, then what still waits on the till",
)
assert.deepEqual(
  unsentItems(bill("Confirmed", [line("Nasi", "New")]), []),
  [{ key: "Nasi", name: "Nasi", qty: 1 }],
  "a held bill has never been sent",
)
assert.deepEqual(
  unsentItems(bill("Preparing", [line("a", "Fired"), line("b", "Prepared"), line("c", "New", 1)]), []),
  [],
  "sent, ready and voided dishes are not asked about",
)
for (const status of ["Delivered", "Cancelled"]) {
  assert.deepEqual(unsentItems(bill(status, [line("x", "New")]), waiting), [],
    `${status}: a closed bill takes no more dishes`)
}
assert.deepEqual(unsentItems(null, waiting), [], "a new order is sent as before, without asking")

console.log("unsent-check: ok")
