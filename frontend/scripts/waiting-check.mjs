#!/usr/bin/env node
/** Pure regression checks for the unsent items the till keeps with each open bill. */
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
const { readWaiting, readAllWaiting, saveWaiting, countWaiting, notYetSent, putBack, waitingOrder, newLineKey, browserStore,
  billWithWaiting, withStored } =
  load("../src/lib/waitingItems.ts")

/** What the browser's storage does, no more. */
const fakeStore = () => {
  const data = new Map()
  return {
    data,
    get length() { return data.size },
    key: (i) => [...data.keys()][i] ?? null,
    getItem: (k) => data.get(k) ?? null,
    setItem: (k, v) => data.set(k, String(v)),
    removeItem: (k) => data.delete(k),
  }
}
const line = (key, qty = 1) => ({
  key, menu_item: `dish-${key}`, item_name: key, price: 100, is_veg: 1, qty, instructions: "", options: [], group_ids: [],
})

// kept per bill, and forgotten once there is nothing left
const store = fakeStore()
saveWaiting(store, "ORD-1", { outlet: "Cafe", lines: [line("a", 2)] })
saveWaiting(store, "ORD-2", { outlet: "Bar", lines: [line("b")] })
assert.deepEqual(readWaiting(store, "ORD-1"), { outlet: "Cafe", lines: [line("a", 2)] }, "read back as saved")
assert.deepEqual(Object.keys(readAllWaiting(store)).sort(), ["ORD-1", "ORD-2"])
saveWaiting(store, "ORD-1", { outlet: "Cafe", lines: [] })
assert.equal(readWaiting(store, "ORD-1"), null, "no lines: no entry")
assert.equal(store.data.size, 1, "the other bill is untouched")

// rubbish, other apps' keys and half lines are ignored, never thrown
store.setItem("pos_print_kot", "1")
store.setItem("kamra.pos.waiting.BAD", "{not json")
store.setItem("kamra.pos.waiting.SHAPE", JSON.stringify({ outlet: "Cafe", lines: "x" }))
store.setItem("kamra.pos.waiting.HALF", JSON.stringify({ outlet: "Cafe", lines: [line("ok"), { key: "x" }, null, line("zero", 0)] }))
const all = readAllWaiting(store)
assert.deepEqual(Object.keys(all).sort(), ["HALF", "ORD-2"])
assert.deepEqual(all.HALF.lines, [line("ok")])

// whatever is stored, a line handed to the till has everything the screen reads
store.setItem("kamra.pos.waiting.OLD", JSON.stringify({ outlet: "Cafe", lines: [
  { key: "k1", menu_item: "dish-1", qty: 2 },
  { key: "k2", menu_item: "dish-2", qty: "2" },
  { key: "k3", menu_item: "dish-3", qty: 1.5 },
  { key: "k1", menu_item: "dish-4", qty: 1 },
  { key: "k5", menu_item: "dish-5", qty: 1, options: ["a", 7, null], group_ids: "g", price: "free", instructions: 3 },
] }))
assert.deepEqual(readWaiting(store, "OLD").lines, [
  { key: "k1", menu_item: "dish-1", item_name: "dish-1", price: 0, is_veg: 0, qty: 2, instructions: "", options: [], group_ids: [] },
  { key: "k5", menu_item: "dish-5", item_name: "dish-5", price: 0, is_veg: 0, qty: 1, instructions: "", options: ["a"], group_ids: [] },
], "missing or mistyped fields are made safe; no whole quantity or a repeated id drops the line")
store.removeItem("kamra.pos.waiting.OLD")

// a blocked or full store leaves the till working
const broken = {
  get length() { throw new Error("blocked") },
  key() { throw new Error("blocked") },
  getItem() { throw new Error("blocked") },
  setItem() { throw new Error("full") },
  removeItem() { throw new Error("blocked") },
}
for (const s of [broken, null]) {
  assert.deepEqual(readAllWaiting(s), {})
  assert.equal(readWaiting(s, "ORD-1"), null)
  assert.doesNotThrow(() => saveWaiting(s, "ORD-1", { outlet: "Cafe", lines: [line("a")] }))
  assert.doesNotThrow(() => saveWaiting(s, "ORD-1", { outlet: "Cafe", lines: [] }))
}
assert.equal(browserStore(), null, "no window here: no store")

assert.equal(countWaiting({ outlet: "Cafe", lines: [line("a", 2), line("b")] }), 3, "items, not lines")
assert.equal(countWaiting(undefined), 0)

// while the server takes lines they are held back; what was added meanwhile stays
assert.deepEqual(notYetSent([line("a", 2), line("b")], [line("a", 2), line("b")]), [])
assert.deepEqual(notYetSent([line("c"), line("a", 3)], [line("a", 2)]), [line("c"), line("a", 1)],
  "a new line, and one more of a dish already on its way")
assert.deepEqual(notYetSent([line("a")], undefined), [line("a")])

// a send refused after the till moved on: what was added meanwhile and what went both come back
assert.deepEqual(putBack([line("c"), line("a", 1)], [line("a", 2), line("b")]), [line("a", 3), line("b"), line("c")])
assert.deepEqual(putBack([], [line("a")]), [line("a")])

// which bill another tab's change is about
assert.equal(waitingOrder("kamra.pos.waiting.ORD-1"), "ORD-1")
assert.equal(waitingOrder("pos_print_kot"), null)
assert.equal(waitingOrder(null), null)

// ids stay unique after a reload, when a counter would start again
const keys = new Set(Array.from({ length: 2000 }, () => newLineKey()))
assert.equal(keys.size, 2000)
assert.ok(!keys.has("line-1"))
const reloaded = load("../src/lib/waitingItems.ts")
assert.ok(!keys.has(reloaded.newLineKey()), "a fresh load never repeats an id")

// an open bill's total with the waiting lines on it, priced as the server will
const cafe = { gst_rate: 5, levy_percent: 10, levy_taxable: 1 }
const item = (qty, rate, voided = 0) => ({ qty, rate, voided })
const added = (qty, unit) => ({ qty, unit })
const saved = { items: [item(1, 100), item(2, 999, 1)], discount_amount: 0 } // a voided line costs nothing
const near = (got, want, why) => {
  for (const [name, value] of Object.entries(want)) {
    assert.ok(Math.abs(got[name] - value) < 1e-9, `${why}: ${name} ${got[name]}, not ${value}`)
  }
}
near(billWithWaiting(saved, [added(1, 50)], cafe), { base: 150, levy: 15, tax: 8.25, total: 173.25 }, "levy and tax")
near(billWithWaiting(saved, [added(2, 25), added(1, 25)], { ...cafe, levy_taxable: 0 }),
  { levy: 17.5, tax: 8.75, total: 201.25 }, "untaxed levy")
near(billWithWaiting({ ...saved, discount_amount: 20 }, [added(1, 50)], cafe),
  { discount: 20, base: 130, levy: 13, total: 150.15 }, "discount")
near(billWithWaiting({ ...saved, discount_amount: 500 }, [added(1, 50)], cafe),
  { discount: 150, base: 0, levy: 0, total: 0 }, "all discounted")
near(billWithWaiting({ ...saved, nc: 1 }, [added(1, 50)], cafe), { base: 0, levy: 0, tax: 0, total: 0 }, "complimentary")
near(billWithWaiting(saved, [added(1, 50)], { gst_rate: 0 }), { levy: 0, tax: 0, total: 150 }, "no levy, no tax")
near(billWithWaiting(saved, [added(1, 50)], {}), { levy: 0, tax: 7.5, total: 157.5 }, "an outlet with no tax figure takes 5%")
near(billWithWaiting({ items: [item(1, 100000)], discount_amount: 0 }, [added(1, 35000)], { ...cafe, gst_rate: 10 }),
  { levy: 13500, tax: 14850, total: 163350 }, "no decimals")
near(billWithWaiting({ items: [item(1, 1.25)], discount_amount: 0 }, [added(1, 0.005)], cafe),
  { levy: 0.13 }, "two decimals: the levy is cut to cents, as the server cuts it")
// a dinar's levy keeps the fils, and an exact half fil goes to the even one
const fils = (rate, percent) => billWithWaiting({ items: [item(1, rate)], discount_amount: 0 }, [],
  { gst_rate: 0, levy_percent: percent }, 3)
near(fils(0.7, 17), { levy: 0.119, total: 0.819 }, "a dinar levy keeps the fils")
near(fils(0.5, 12.5), { levy: 0.062 }, "an exact half fil, even below")
near(fils(1.5, 12.5), { levy: 0.188 }, "an exact half fil, even above")
// half a cent goes the server's way: by the figure as the machine holds it, and to the even cent on an exact half
near(billWithWaiting({ items: [item(3, 14.95)], discount_amount: 10 }, [added(1, 6.95), added(9, 0.55)], cafe),
  { levy: 4.67 }, "just under half a cent")
near(billWithWaiting({ items: [item(2, 35000)], discount_amount: 5000 }, [added(3, 22000), added(1, 12345)],
  { gst_rate: 0, levy_percent: 12.5 }), { levy: 17918.12, total: 161263.12 }, "an exact half cent, even below")
near(billWithWaiting({ items: [item(1, 100)], discount_amount: 0 }, [added(1, 3)],
  { gst_rate: 0, levy_percent: 12.5 }), { levy: 12.88 }, "an exact half cent, even above")

for (const flag of ["prices_include_tax", "prices_include_levy"]) {
  assert.equal(billWithWaiting({ ...saved, [flag]: 1 }, [added(1, 50)], cafe), null, `${flag}: never charged twice`)
}

// after a send, lines stored for the bill meanwhile (another tab, an earlier
// visit's failed send) are kept; what was sent does not come back
const keys_of = (lines) => lines.map((l) => `${l.key}x${l.qty}`)
const sent = [line("a", 2)]
assert.deepEqual(keys_of(withStored([], [line("cake")], sent)), ["cakex1"], "added in another tab")
assert.deepEqual(keys_of(withStored([line("b", 3)], [line("b"), line("cake")], sent)), ["bx3", "cakex1"],
  "this till's own figure wins")
assert.deepEqual(keys_of(withStored([line("a")], [line("a", 2)], sent)), ["ax1"], "what was sent stays sent")
assert.deepEqual(withStored([], [], sent), [])

console.log("waiting-check: ok")
