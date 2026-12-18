#!/usr/bin/env node
/** Pure regression checks for the nightly prices typed on New booking (#634). */
import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"

const filename = new URL("../src/lib/nightPrices.ts", import.meta.url)
const code = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022,
    esModuleInterop: true,
  },
}).outputText
const mod = {}
new Function("exports", code)(mod)
const { splitRoomTotal, parsePrice, typedNights, isOverride, maxPriceDigits, nightLabel, nightInMessage, samePrice, parsePercent, raisedPrice, cellsBetween, tapped, stayRatesVersion } = mod

const sum = (xs, d) => Math.round(xs.reduce((a, b) => a + b, 0) * 10 ** d)

// a typed total of 230.00 over 2 nights adds up to exactly 230.00
assert.deepEqual(splitRoomTotal(230, 2, 2), [115, 115])
// an odd unit goes to the first nights, and the sum never drifts
assert.deepEqual(splitRoomTotal(100, 3, 2), [33.34, 33.33, 33.33])
assert.deepEqual(splitRoomTotal(0.1 + 0.2, 3, 2), [0.1, 0.1, 0.1])
for (const [total, n, d] of [[999.99, 7, 2], [1000, 3, 0], [1234567.89, 11, 2], [0.07, 4, 2], [19.99, 3, 2]]) {
  assert.equal(sum(splitRoomTotal(total, n, d), d), Math.round(total * 10 ** d), `${total} over ${n}`)
}
// a zero-decimal currency splits in whole units
assert.deepEqual(splitRoomTotal(1000, 3, 0), [334, 333, 333])
assert.deepEqual(splitRoomTotal(0, 2, 2), [])
assert.deepEqual(splitRoomTotal(100, 0, 2), [])

// a typed price: above zero, and no more decimals than the currency has
assert.equal(parsePrice("120", 2), 120)
assert.equal(parsePrice(" 120.50 ", 2), 120.5)
assert.equal(parsePrice("120.505", 2), null)
assert.equal(parsePrice("120.5", 0), null)
assert.equal(parsePrice("0", 2), null)
assert.equal(parsePrice("-5", 2), null)
assert.equal(parsePrice("1e3", 2), null)
assert.equal(parsePrice("", 2), null)
assert.equal(parsePrice("abc", 2), null)
assert.equal(maxPriceDigits(3), 2)
assert.equal(maxPriceDigits(0), 0)

// only typed nights inside the stay are sent: night 1 typed, night 2 at BAR
const dates = ["2030-02-01", "2030-02-02"]
assert.deepEqual(typedNights({ "2030-02-01": 120 }, dates), [{ date: "2030-02-01", price: 120 }])
assert.deepEqual(typedNights({}, dates), [])
// a night that left the stay on a date change is dropped
assert.deepEqual(typedNights({ "2030-02-01": 120, "2030-02-05": 99 }, dates), [{ date: "2030-02-01", price: 120 }])

assert.equal(isOverride(120, 100, 2), true)
assert.equal(isOverride(100, 100, 2), false)
assert.equal(isOverride(undefined, 100, 2), false)


// a night reads as weekday, day and month; the date is read as written, not shifted by the time zone
for (const tz of ["UTC", "Pacific/Auckland", "America/Los_Angeles"]) {
  process.env.TZ = tz
  assert.match(nightLabel("2025-09-11", "en-GB"), /^Thu\b.*\b11\b.*\bSep/, tz)
  assert.match(nightLabel("2025-09-14", "en-GB"), /^Sun\b.*\b14\b/, tz)
}
assert.equal(nightLabel("not a date", "en-GB"), "not a date")

// the night a server message names, so its error can sit under that night
const nights = ["2030-02-01", "2030-02-02", "2030-02-03"]
assert.equal(nightInMessage("The night of 2030-02-02 is already on the bill, so its price cannot be changed here.", nights), "2030-02-02")
assert.equal(nightInMessage("The price for 2030-02-03 must be above zero.", nights), "2030-02-03")
assert.equal(nightInMessage("This booking has a rate plan.", nights), null)
assert.equal(nightInMessage("2030-03-09 is not a night of this booking.", nights), null)

// "same price every night": every open night takes it, a night already at that price stays untouched
const open = [{ date: "2030-02-01", price: 100 }, { date: "2030-02-02", price: 120 }, { date: "2030-02-03", price: 100 }]
assert.deepEqual(samePrice(100, open, 2), { "2030-02-02": 100 })
assert.deepEqual(samePrice(90, open, 2), { "2030-02-01": 90, "2030-02-02": 90, "2030-02-03": 90 })
assert.deepEqual(samePrice(90, [], 2), {})

// Rate calendar, several nights at once: a percentage as it is typed
assert.equal(parsePercent("10"), 10)
assert.equal(parsePercent(" +10 % "), 10)
assert.equal(parsePercent("-7.5"), -7.5)
for (const bad of ["", "0", "-100", "1001", "ten", "1e3", "10,5", "%"]) assert.equal(parsePercent(bad), null, bad)
// ...and the price it makes of a BAR, as a Percent season does: nothing rounded
// (the screen shows it through the same money formatter as the cells)
assert.equal(raisedPrice(389000, 10), 427900)
assert.equal(raisedPrice(330000, 7), 353100)
assert.equal(raisedPrice(425000, -10), 382500)
assert.equal(raisedPrice(89, 2.5), 91.225)
assert.ok(Math.abs(raisedPrice(389000, 7.333) - 417525.37) < 1e-6)
// ...with the busy-house rule on top where one applies: premium, then its minimum
const busy = { premium_pct: 20, min_rate: 400000 }
assert.equal(raisedPrice(389000, -10, busy), 420120)
assert.equal(raisedPrice(330000, -10, busy), 400000)
assert.equal(raisedPrice(389000, 10, null), 427900)

// a drag picks the block between where it started and where it is, either way round
assert.deepEqual(cellsBetween({ row: 1, col: 3 }, { row: 1, col: 1 }), [{ row: 1, col: 1 }, { row: 1, col: 2 }, { row: 1, col: 3 }])
assert.deepEqual(cellsBetween({ row: 1, col: 0 }, { row: 0, col: 1 }),
  [{ row: 0, col: 0 }, { row: 0, col: 1 }, { row: 1, col: 0 }, { row: 1, col: 1 }])
assert.deepEqual(cellsBetween({ row: 2, col: 2 }, { row: 2, col: 2 }), [{ row: 2, col: 2 }])

// a tap picks that night alone, and lets it go when it was the only one
assert.deepEqual(tapped([], "a", false), ["a"])
assert.deepEqual(tapped(["a", "b"], "a", false), ["a"])
assert.deepEqual(tapped(["a"], "a", false), [])
// picking several: a tap adds or takes that night and leaves the rest
assert.deepEqual(tapped(["a"], "b", true), ["a", "b"])
assert.deepEqual(tapped(["a", "b"], "a", true), ["b"])

// the nightly price box of a saved booking reloads when the booking itself moves
// (extend / shorten, status, room type, plans, guests, confirmed rates, total)
// and never for what does not change its nights (a payment, a note, the ID scan)
const stay = {
  status: "Confirmed", check_in_date: "2026-12-18", check_out_date: "2026-12-19", room_type: "STD",
  meal_plan: null, rate_plan: null, adults: 2, children: 0, amount_after_tax: 742975,
  night_rates: [{ date: "2026-12-18", rate: 742975, demand_premium_pct: 0 }],
}
const v0 = stayRatesVersion(stay)
assert.equal(stayRatesVersion({ ...stay }), v0)
const extended = {
  ...stay, check_out_date: "2026-12-20", amount_after_tax: 1485950,
  night_rates: [...stay.night_rates, { date: "2026-12-19", rate: 742975, demand_premium_pct: 0 }],
}
assert.notEqual(stayRatesVersion(extended), v0)
// either date alone, even when the total and the rates have not caught up yet
assert.notEqual(stayRatesVersion({ ...stay, check_out_date: "2026-12-20" }), v0)
assert.notEqual(stayRatesVersion({ ...stay, check_in_date: "2026-12-17" }), v0)
for (const change of [{ status: "Checked In" }, { status: "Cancelled" }, { room_type: "DLX" }, { meal_plan: "CP" },
  { rate_plan: "BAR" }, { adults: 3 }, { children: 1 }, { amount_after_tax: 800000 },
  { night_rates: [{ date: "2026-12-18", rate: 700000, demand_premium_pct: 0 }] }]) {
  assert.notEqual(stayRatesVersion({ ...stay, ...change }), v0, JSON.stringify(change))
}
// a booking sent without the rates reads the same as one with an empty list
assert.equal(stayRatesVersion({ ...stay, night_rates: undefined }), stayRatesVersion({ ...stay, night_rates: [] }))
// what does not touch the nights is no reason to reload (and wipe what the desk typed)
assert.equal(stayRatesVersion({ ...stay, special_requests: "quiet room", advance_paid: 100000, late_arrival: 1, eta: "21:00" }), v0)

console.log("night-prices-check: ok")
