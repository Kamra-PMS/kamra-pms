#!/usr/bin/env node
/** Pure checks for the till's figures on a bill still in the cart where the outlet's menu prices
 *  include tax or the levy (lib/posPrices.ts). The same cases as kamra/tests/test_pos_prices_include.py:
 *  the till must show what the server will charge. */
import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"

const filename = new URL("../src/lib/posPrices.ts", import.meta.url)
const code = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText
const mod = {}
new Function("exports", code)(mod)
const { includesCharges, menuBill } = mod

const near = (got, want, label, by = 0.00001) =>
  assert.ok(Math.abs(got - want) <= by, `${label}: ${got}, expected ${want}`)
const outlet = (tax, levy, more = {}) => ({
  gst_rate: 10, levy_percent: 10, levy_taxable: 1,
  prices_include_tax: tax, prices_include_levy: levy, ...more,
})
const one = (unit, qty = 1) => [{ unit, qty }]

assert.equal(includesCharges(undefined), false)
assert.equal(includesCharges({ gst_rate: 10 }), false, "an outlet saved before the switches")
assert.equal(includesCharges(outlet(0, 0)), false)
assert.equal(includesCharges(outlet(1, 0)), true)
assert.equal(includesCharges(outlet(0, 1)), true)

// the four ways read like the room switches
for (const [tax, levy, pays] of [[1, 1, 100000], [1, 0, 110000], [0, 1, 110000]])
  near(menuBill(outlet(tax, levy), one(100000), 0).total, pays, `include tax ${tax}, levy ${levy}`)

// lines before tax and levy, adding back to the menu price
const b = menuBill(outlet(1, 1), one(50000), 0)
near(b.lines[0], 41322.31405, "the line before tax and levy")
near(b.levy, 4132.231405, "the levy cut out", 0.0001)
near(b.tax, 4545.454545, "the tax cut out", 0.0001)
near(b.total, 50000, "the menu price", 0.000001)
near(b.lines[0] - b.discount + b.levy, b.base + b.levy, "lines, discount and levy add up")

// exact at any rates, a levy taxed or not
for (const [tax, levy, taxable, unit, qty] of [
  [18, 10, 0, 612760, 1], [25, 15, 1, 644.14, 1], [5, 0, 1, 12345, 2], [7.5, 12.5, 1, 6.95, 3], [11, 7, 0, 22000, 7],
]) near(menuBill(outlet(1, 1, { gst_rate: tax, levy_percent: levy, levy_taxable: taxable }), one(unit, qty), 0).total,
  unit * qty, `${tax}% tax, ${levy}% levy, taxable ${taxable}`, 0.000001)

// a discount is money off what the menu says, and stops at the bill
const off = menuBill(outlet(1, 1), one(50000), 5000)
near(off.total, 45000, "5.000 off", 0.000001)
near(off.discount, 5000 / 1.21, "the discount before tax and levy")
const all = menuBill(outlet(1, 1), one(50000), 90000)
near(all.total, 0, "given away", 0.000001)
near(all.levy, 0, "no levy on nothing")

// an outlet with neither charge keeps the price
const bare = menuBill(outlet(1, 1, { gst_rate: 0, levy_percent: 0 }), one(35000, 2), 0)
assert.deepEqual([bare.total, bare.levy, bare.tax, bare.lines[0]], [70000, 0, 0, 70000])

console.log("pos-prices-check passed")
