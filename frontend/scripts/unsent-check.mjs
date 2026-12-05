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
const { unsentItems, billReady, settleStep } = load("../src/lib/unsentItems.ts")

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

// Settle and KOT wait for the picked bill: a till that has only its number must
// not take the dishes waiting on it for a new order
assert.equal(billReady(null, null), true, "a new order")
assert.equal(billReady(null, { name: "ORD-1" }), true, "a new order, whatever was open before")
assert.equal(billReady("ORD-2", null), false, "picked from a new bill, still loading")
assert.equal(billReady("ORD-2", { name: "ORD-1" }), false, "the bill before it is still on screen")
assert.equal(billReady("ORD-2", { name: "ORD-2" }), true, "loaded")

// what pressing Settle (or F4) does: (picked bill, bill on screen, dishes unsent,
// payment already open, lines on the till)
const up = { name: "ORD-2" }
assert.equal(settleStep("ORD-2", null, 0, false, 1), "wait",
  "a bill still loading, picked from a new order, never turns its waiting dish into a second order")
assert.equal(settleStep("ORD-2", { name: "ORD-1" }, 1, false, 1), "wait", "the bill before it is still on screen")
assert.equal(settleStep(null, null, 0, false, 2), "create", "a new order is sent, then paid")
assert.equal(settleStep(null, null, 0, false, 0), "nothing")
assert.equal(settleStep("ORD-2", up, 1, false, 1), "ask")
assert.equal(settleStep("ORD-2", up, 1, true, 1), "pay", "the question is not asked over the payment panel")
assert.equal(settleStep("ORD-2", up, 0, false, 0), "pay")

console.log("unsent-check: ok")
