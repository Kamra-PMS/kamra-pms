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
const { readWaiting, readAllWaiting, saveWaiting, countWaiting, notYetSent, putBack, waitingOrder, newLineKey, browserStore } =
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

console.log("waiting-check: ok")
