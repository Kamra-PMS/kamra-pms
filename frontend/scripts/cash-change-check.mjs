import assert from "node:assert/strict"
import { computeCashChange, currencyDecimals } from "../src/lib/cashChange.ts"

// 1. Pay 850, tendered 1,000 -> change 150, valid
const c1 = computeCashChange("850", "1000", "THB")
assert.equal(c1.valid, true)
assert.equal(c1.insufficient, false)
assert.equal(c1.change, 150)

// 2. Exact cash: 850 tendered 850 -> change 0, valid
const c2 = computeCashChange(850, 850, "THB")
assert.equal(c2.valid, true)
assert.equal(c2.insufficient, false)
assert.equal(c2.change, 0)

// 3. Insufficient cash: 850 tendered 500 -> invalid & insufficient
const c3 = computeCashChange("850", "500", "THB")
assert.equal(c3.valid, false)
assert.equal(c3.insufficient, true)
assert.equal(c3.change, 0)

// 4. Decimal precision without float drift: 123.45 tendered 200 -> 76.55
const c4 = computeCashChange("123.45", "200", "THB")
assert.equal(c4.valid, true)
assert.equal(c4.change, 76.55)

// 5. Zero-decimal currency (JPY)
assert.equal(currencyDecimals("JPY"), 0)
const c5 = computeCashChange("850", "1000", "JPY")
assert.equal(c5.valid, true)
assert.equal(c5.change, 150)
assert.equal(c5.decimals, 0)

// 6. Empty tendered -> allowed (exact cash assumed), change 0
const c6 = computeCashChange("850", "", "THB")
assert.equal(c6.valid, true)
assert.equal(c6.insufficient, false)
assert.equal(c6.change, 0)

console.log("cash-change-check: all assertions passed")
