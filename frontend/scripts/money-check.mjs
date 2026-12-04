#!/usr/bin/env node
/** Checks for fmtAmount (lib/money.ts) and tripMoney (lib/tripMoney.ts): an amount in another currency
 *  than the property's own (a stay at another property on a trip) is printed with that currency's
 *  decimals, and a trip's figures take their currency from the right stay. Pure Node: both are bundled with small stand-ins for React, the API client and the language module. */
import assert from "node:assert/strict"
import fs from "node:fs"
import os from "node:os"
import path from "node:path"
import { fileURLToPath, pathToFileURL } from "node:url"
import { build } from "esbuild"

const lib = fileURLToPath(new URL("../src/lib/", import.meta.url))
const stubs = {
  react: `export const useEffect = () => {}; export const useState = (v) => [v, () => {}]`,
  api: `export const call = async () => ({}); export const getCurrentProperty = () => ""`,
  dir: `export const adoptGuestLanguage = () => {}; export const applyEnabledLanguages = () => {}`,
}
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "money-check-"))
await build({
  entryPoints: { money: lib + "money.ts", tripMoney: lib + "tripMoney.ts", typedAmount: lib + "typedAmount.ts", pickedRate: lib + "pickedRate.ts" }, bundle: true, splitting: true, format: "esm", platform: "node", outdir: dir, logLevel: "silent",
  plugins: [{
    name: "stand-ins",
    setup(b) {
      b.onResolve({ filter: /^(react|\.\/api|\.\/dir)$/ }, (a) => ({ path: a.path.replace("./", ""), namespace: "stub" }))
      b.onLoad({ filter: /.*/, namespace: "stub" }, (a) => ({ contents: stubs[a.path], loader: "js" }))
    },
  }],
})
// money.ts remembers the locale in localStorage when there is one; there is none here
Object.defineProperty(globalThis, "localStorage", { value: undefined, configurable: true })
const { fmtAmount, fmtMoney, adoptUiLocale } = await import(pathToFileURL(path.join(dir, "money.js")).href)
const { tripMoney, moneyOf, amt, mixedCurrency, deskFirst } = await import(pathToFileURL(path.join(dir, "tripMoney.js")).href)

// until the desk's own currency is known, no stay is called foreign
const early = await import(pathToFileURL(path.join(dir, "tripMoney.js")).href)
assert.equal(early.amt(5000, early.moneyOf({ currency: "IDR", currency_symbol: "Rp" })), "Rp5,000")

// a property that keeps its books in rupees
adoptUiLocale({ currency: "INR", locale: "en-IN", currency_symbol: "₹" })
assert.equal(fmtAmount(5000), "5,000.00", "the property's own currency: 2 decimals")
assert.equal(fmtAmount(5000, undefined), "5,000.00")
assert.equal(fmtAmount(5000, null), "5,000.00", "no code means the property's currency")
assert.equal(fmtAmount(5000, ""), "5,000.00")
assert.equal(fmtAmount(5000, "INR"), "5,000.00")
// a stay at another property, billed in another currency: that currency's decimals
assert.equal(fmtAmount(5000, "IDR"), "5,000", "rupiah has none")
assert.equal(fmtAmount(1234567.5, "JPY"), "12,34,568", "yen has none (grouping is still the viewer's)")
assert.equal(fmtAmount(1234.5, "KWD"), "1,234.500", "dinar has three")
assert.equal(fmtAmount(1234.5, "USD"), "1,234.50")
assert.equal(fmtAmount(1234.5, "ZZZ"), "1,234.50", "an unknown code falls back to two")
assert.equal(fmtAmount(1234.5, "not a code"), "1,234.50", "so does one that is not a code at all")
assert.equal(fmtAmount(undefined, "IDR"), "0")
assert.equal(fmtMoney(5000), "₹5,000.00", "fmtMoney still uses the property's currency")

// a trip's header and confirmation: the symbol and code come from the stays the figures add up
const idr = (status) => ({ status, currency: "IDR", currency_symbol: "Rp" })
const usd = (status) => ({ status, currency: "USD", currency_symbol: "$" })
const header = (legs, n = 5000) => { const { live } = tripMoney(legs); return `${live.sym}${fmtAmount(n, live.code)}` }
assert.equal(header([idr("Confirmed"), idr("Confirmed")]), "Rp5,000", "an all-rupiah trip seen from a rupee desk: no cents")
assert.equal(header([usd("Cancelled"), idr("Confirmed")]), "Rp5,000", "a cancelled first stay in dollars does not label the live total")
assert.equal(header([usd("Cancelled"), idr("Checked In"), idr("Held")]), "Rp5,000", "Checked In and Held are live")
assert.equal(header([usd("No Show"), idr("Pending Payment")]), "Rp5,000", "a no-show is not live")
assert.equal(tripMoney([usd("Cancelled"), idr("Confirmed")]).held.code, "USD", "the advance held on cancelled stays takes the cancelled stay's currency")
assert.equal(tripMoney([usd("Cancelled"), idr("Confirmed")]).held.sym, "$")
assert.equal(tripMoney([idr("Confirmed")]).held.code, "IDR", "with none cancelled it falls back to the first stay")
assert.deepEqual(tripMoney([usd("Cancelled")]).live, { sym: "$", code: "USD" }, "with no live stay it falls back to the first stay")
assert.deepEqual(tripMoney([]).live, { sym: "", code: undefined }, "no stays, no symbol")
assert.deepEqual(tripMoney([{ status: "Confirmed" }]).live, { sym: "", code: undefined }, "a stay without a currency prints with the property's own")

// a property that keeps its books in rupiah, with a stay in dollars on the same trip
adoptUiLocale({ currency: "IDR", locale: "id-ID", currency_symbol: "Rp" })
assert.equal(fmtAmount(35000), "35.000")
assert.equal(fmtAmount(35000, "IDR"), "35.000")
assert.equal(fmtAmount(5.5, "USD"), "5,50", "dollars keep their cents next to a rupiah property")

// a stay in another currency than the desk's, or any stay of a trip that mixes currencies, is
// printed with its ISO code: "$" is shared by several dollars
const NB = "\u00a0" // the code never wraps away from its figure
const stay = (currency, currency_symbol) => moneyOf({ currency, currency_symbol })
adoptUiLocale({ currency: "INR", locale: "en-IN", currency_symbol: "₹" })
assert.equal(amt(5000, stay("INR", "₹")), "₹5,000.00", "the desk's own currency keeps its symbol")
assert.equal(amt(5000, stay("IDR", "Rp")), `IDR${NB}5,000`, "a rupiah stay seen from a rupee desk")
assert.equal(amt(1234.5, stay("USD", "$")), `USD${NB}1,234.50`)
assert.equal(amt(5000, stay("INR", "₹"), true), `INR${NB}5,000.00`, "on a mixed trip the desk's own stays show the code too")
assert.equal(amt(undefined, stay("IDR", "Rp")), `IDR${NB}0`)
assert.equal(amt(5000, stay(undefined, "")), "5,000.00", "a stay without a code prints as the property's own")
assert.equal(amt(5000, stay(null, "₹"), true), "₹5,000.00", "there is no code to show")
adoptUiLocale({ currency: "IDR", locale: "id-ID", currency_symbol: "Rp" })
assert.equal(amt(35000, stay("IDR", "Rp")), "Rp35.000")
assert.equal(amt(5.5, stay("USD", "$")), `USD${NB}5,50`)
assert.equal(mixedCurrency([idr("Confirmed"), idr("Cancelled")]), false)
assert.equal(mixedCurrency([idr("Confirmed"), usd("Cancelled")]), true, "a cancelled stay still shows on the trip")
assert.equal(mixedCurrency([idr("Confirmed"), { status: "Confirmed" }]), false, "a stay without a code adds none")
assert.equal(mixedCurrency([]), false)

// search results: the desk's own currency first, the rest in the order the server grouped them
const hotels = [{ property: "A", currency: "IDR" }, { property: "B", currency: "INR" }, { property: "C", currency: "USD" }, { property: "D", currency: "USD" }]
adoptUiLocale({ currency: "USD", locale: "en", currency_symbol: "$" })
assert.deepEqual(deskFirst(hotels).map((h) => h.property), ["C", "D", "A", "B"])
assert.deepEqual(hotels.map((h) => h.property), ["A", "B", "C", "D"], "the server's list is left as it was")

// typedAmount, an amount typed by hand (the housekeeping phone's "Post to room").
// "15.000" there was read as 15; the property's own number format decides, and anything
// unclear is refused.
const { typedAmount } = await import(pathToFileURL(path.join(dir, "typedAmount.js")).href)
const reads = (locale, digits, cases) => {
  for (const [text, want] of cases) assert.equal(typedAmount(text, locale, digits), want, `${locale} ${digits} "${text}"`)
}
// rupiah as Indonesians write it: dots group the thousands
reads("id-ID", 0, [
  ["15.000", 15000], ["15000", 15000], [" 1.250.000 ", 1250000], ["500", 500],
  ["15,000", null], ["15.00", null], ["1.2500", null], ["15.000,50", null], ["0.015", null],
])
reads("en-US", 2, [
  ["15,000", 15000], ["15,000.50", 15000.5], ["15000.5", 15000.5], ["15.50", 15.5],
  ["15.000", null], ["1,50", null], ["15,00", null], [",500", null],
])
reads("de-DE", 2, [["15,50", 15.5], ["15.000", 15000], ["15.000,50", 15000.5], ["15.5", 15.5], ["1,500", null]])
reads("en-IN", 2, [["1,50,000", 150000], ["15,000.25", 15000.25], ["150,000", 150000], ["1,5,000", null]])
reads("en-US", 3, [["1.500", 1.5], ["1,500", 1500], ["1.5005", null]]) // three-decimal currencies
reads("id-ID", 0, [["", null], ["0", null], ["-5000", null], ["Rp15.000", null], ["15rb", null], ["1e3", null], ["15 000", null]])
reads("", 2, [["15000", 15000], ["15.5", 15.5]]) // no locale yet
// pickedRate: the tax rate the bill's "Post a charge" shows and sends. The
// form starts at 5: where that is not a rate here the list showed 0% and 5 was sent.
const { pickedRate } = await import(pathToFileURL(path.join(dir, "pickedRate.js")).href)
assert.equal(pickedRate("5", [0, 10, 11, 12]), "", "a rate that is not the hotel's is not picked")
assert.equal(pickedRate("5", [0, 5, 12, 18]), "5", "kept where it is one of the rates")
assert.equal(pickedRate("0", [0, 10, 11, 12]), "0")
assert.equal(pickedRate("10", [0, 10, 11, 12]), "10")
assert.equal(pickedRate("5", [0]), "0", "a hotel with one rate has nothing to pick")
assert.equal(pickedRate("5", []), "", "rates not loaded yet")
assert.equal(pickedRate("", [0, 10]), "")
fs.rmSync(dir, { recursive: true, force: true })
console.log("money-check: ok")
