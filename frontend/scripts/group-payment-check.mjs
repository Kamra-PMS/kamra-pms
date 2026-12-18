#!/usr/bin/env node
// Run from frontend with node scripts/group-payment-check.mjs.
import assert from "node:assert/strict"
import { fileURLToPath } from "node:url"
import { build } from "esbuild"

const { outputFiles } = await build({
  entryPoints: [fileURLToPath(new URL("../src/lib/groupPayment.ts", import.meta.url))],
  bundle: true, platform: "node", format: "esm", write: false,
})
const { changeGroupMode, groupPaymentDetails } = await import(
  "data:text/javascript;base64," + Buffer.from(outputFiles[0].contents).toString("base64")
)

const payment = { amount: "150", mode: "Bank Transfer", reference: "  Sample Bank / 0012  " }
for (const mode of ["Bank Transfer", "UPI", "QRIS", "Alipay", "WeChat Pay"]) {
  assert.deepEqual(groupPaymentDetails({ ...payment, mode }), { reference: "Sample Bank / 0012" })
}
assert.deepEqual(groupPaymentDetails({ ...payment, reference: "  " }), {})
assert.deepEqual(groupPaymentDetails({ ...payment, mode: "Cash" }), {})
const card = { ...payment, mode: "Card", reference: "TX-1", network: "Visa", last4: "0101" }
assert.deepEqual(groupPaymentDetails(card), { card_network: "Visa", card_last4: "0101", reference: "TX-1" })
const switched = changeGroupMode({ ...card, cityLedger: false }, "Bank Transfer")
assert.equal(switched.amount, payment.amount)
assert.equal(switched.cityLedger, false)
assert.equal(switched.reference, "")
assert.deepEqual(groupPaymentDetails(changeGroupMode(switched, "Card")), {})
console.log("Group payment reference checks passed")
