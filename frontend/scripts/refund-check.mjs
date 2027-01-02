#!/usr/bin/env node
/** Checks for the refund screens' pure helpers (lib/refunds.ts): what a refund window asks for, the
 *  bill's badge, and the printed slip. Pure Node. */
import assert from "node:assert/strict"
import fs from "node:fs"
import os from "node:os"
import path from "node:path"
import { fileURLToPath, pathToFileURL } from "node:url"
import { build } from "esbuild"

const lib = fileURLToPath(new URL("../src/lib/", import.meta.url))
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "refund-check-"))
await build({
  stdin: { contents: `export * from "./refunds"; export * from "./refundKeys"`, resolveDir: lib, loader: "ts" },
  bundle: true, format: "esm", platform: "node", outfile: path.join(dir, "refunds.mjs"), logLevel: "silent",
})
const { refundBadge, refundRequest, refundSlipHtml, newAttemptKey, refundApproval, refundClick, refundKeys } =
  await import(pathToFileURL(path.join(dir, "refunds.mjs")).href)

assert.equal(refundBadge(72600, 0), null)
assert.equal(refundBadge(72600, 30250), "partly")
assert.equal(refundBadge(72600, 72600), "full")
assert.equal(refundBadge(100, 99.999), "full", "a rounding hair is not a part refund")
// a dinar's screen passes a tenth of the tolerance: 4 fils short is a part refund
assert.equal(refundBadge(12.345, 12.341, 0.0005), "partly")
assert.equal(refundBadge(12.345, 12.345, 0.0005), "full")
assert.equal(refundBadge(0, 50), "partly", "no record of what was paid: never claim it is all back")

// the whole bill: only the back-to-stock ticks go with it
assert.deepEqual(refundRequest("whole", {}, { a: true, b: false }, ""),
  { kind: "whole", lines: [{ row: "a", qty: 0, back_to_stock: 1 }] })
assert.deepEqual(refundRequest("whole", {}, {}, ""), { kind: "whole", lines: [] })
// items: the quantities above zero, with their ticks
assert.deepEqual(refundRequest("items", { a: "1", b: "", c: "0", d: "2" }, { d: true, b: true }, ""),
  { kind: "items", lines: [{ row: "a", qty: 1, back_to_stock: 0 }, { row: "d", qty: 2, back_to_stock: 1 }] })
assert.equal(refundRequest("items", { a: "0" }, {}, ""), null)
// an amount
assert.deepEqual(refundRequest("amount", { a: "1" }, { a: true }, "10000"), { kind: "amount", amount: 10000 })
assert.equal(refundRequest("amount", {}, {}, ""), null)
assert.equal(refundRequest("amount", {}, {}, "-5"), null)

assert.notEqual(newAttemptKey(), newAttemptKey())
assert.ok(newAttemptKey().length >= 16)

// who has to prove what: the right to approve first, then the property's PIN setting
const who = (can_approve, pin_required = false, has_pin = false) => ({ can_approve, pin_required, has_pin })
const none = { supervisor: null, supervisor_pin: null }
// an approver where no PIN is asked: nothing to type
assert.deepEqual(refundApproval(who(true), "x@y.z", "1234"), { ask: "nothing", ready: true, args: none })
// an approver where PINs are asked: their own, once they have one
assert.deepEqual(refundApproval(who(true, true, false), "", ""), { ask: "set-pin", ready: false, args: none })
assert.deepEqual(refundApproval(who(true, true, true), "", ""), { ask: "own-pin", ready: false, args: none })
assert.deepEqual(refundApproval(who(true, true, true), "x@y.z", "1234"),
  { ask: "own-pin", ready: true, args: { supervisor: null, supervisor_pin: "1234" } })
// anyone else, with the setting on or off: an approver's name and PIN
for (const asks of [false, true]) {
  assert.deepEqual(refundApproval(who(false, asks, true), "", "1234"), { ask: "supervisor", ready: false, args: { supervisor: null, supervisor_pin: "1234" } })
  assert.equal(refundApproval(who(false, asks), "boss@y.z", "").ready, false)
  assert.deepEqual(refundApproval(who(false, asks), "boss@y.z", "2468"),
    { ask: "supervisor", ready: true, args: { supervisor: "boss@y.z", supervisor_pin: "2468" } })
}

// one tap must not pay: where nothing is typed, the first click asks
const asked = { what: "a", at: 1000 }
assert.equal(refundClick("nothing", null, "a", 1000), "ask")
assert.equal(refundClick("nothing", asked, "a", 1100), "ignore", "the second tap of a double tap")
assert.equal(refundClick("nothing", asked, "a", 1000 + 599), "ignore")
assert.equal(refundClick("nothing", asked, "a", 1000 + 600), "pay")
assert.equal(refundClick("nothing", asked, "b", 5000), "ask", "what was asked about has changed: ask again")
// a typed PIN is already the second step
for (const ask of ["own-pin", "set-pin", "supervisor"]) assert.equal(refundClick(ask, null, "a", 1000), "pay", ask)

// the slip says what, how, why and who - and escapes what staff typed
const slip = refundSlipHtml({
  title: "Refund", outlet: "Cafe <b>", bill: "ORD-1", when: "26 Nov 16:00", total: "30.250",
  lines: [{ name: "Latte & milk", qty: 1, amount: "30.250" }],
  rows: [["Given back as", "Cash"], ["Reason", "Wrong order <script>"], ["Approved by", "Budi"]],
  sign: "Received by",
})
for (const text of ["Refund", "ORD-1", "30.250", "Latte &amp; milk", "Cafe &lt;b&gt;", "Wrong order &lt;script&gt;", "Received by"])
  assert.ok(slip.includes(text), text)
assert.ok(!slip.includes("<script>"))

fs.rmSync(dir, { recursive: true, force: true })

// the check-out window: one key per refund, kept until the server no longer owes it
{
  let n = 0
  const keys = refundKeys(() => `k${++n}`)
  const bill = { kind: "folio", folio: "F1", amount: 20 }
  const deposit = { kind: "deposit", folio: "F1", amount: 20 }
  const first = keys.keyFor(bill, "Cash", "Overpaid")
  assert.equal(keys.keyFor({ ...bill }, "Cash", "Overpaid"), first, "pressed again: the same key")
  assert.notEqual(keys.keyFor(deposit, "Cash", "Overpaid"), first, "a deposit and a bill are two refunds")
  assert.notEqual(keys.keyFor(bill, "UPI", "Overpaid"), first, "another mode is another entry")
  assert.notEqual(keys.keyFor({ ...bill, amount: 25 }, "Cash", "Overpaid"), first)
  // the reply was lost and the refund may still be on its way: same key
  keys.listed([bill, deposit])
  assert.equal(keys.keyFor(bill, "Cash", "Overpaid"), first, "still owed: keep the key")
  // paid, but the list couldn't be read again: pressing again must not pay twice
  keys.paid(bill, "Cash", "Overpaid")
  assert.equal(keys.keyFor(bill, "Cash", "Overpaid"), first, "paid and not reloaded: same key")
  // the server no longer owes it: the same amount later is a new refund
  keys.listed([deposit])
  const later = keys.keyFor(bill, "Cash", "Overpaid")
  assert.notEqual(later, first, "owed again later: a new key")
  keys.paid(bill, "Cash", "Overpaid")
  keys.listed([bill, deposit])
  assert.notEqual(keys.keyFor(bill, "Cash", "Overpaid"), later, "paid and owed again: a new key")
}

console.log("refund checks passed")
