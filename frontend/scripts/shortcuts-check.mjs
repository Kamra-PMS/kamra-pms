#!/usr/bin/env node
/** Pure regression checks for the front desk's keyboard shortcuts. */
import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"

const code = ts.transpileModule(fs.readFileSync(new URL("../src/lib/shortcuts.ts", import.meta.url), "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText
const mod = {}
new Function("exports", code)(mod)
const asking = {}
new Function("exports", ts.transpileModule(fs.readFileSync(new URL("../src/lib/checkoutAsk.ts", import.meta.url), "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText)(asking)
const { ACTIONS, comboOf, showKeys, showBadge, refusal, clashes, withKeys, swapped, keysOf, tidyKeys, listens, forTyping, sameQuestion } = mod

const press = (key, code, held = "") => ({
  key, code, altKey: held.includes("a"), ctrlKey: held.includes("c"), metaKey: held.includes("m"), shiftKey: held.includes("s"),
})

// the built-in keys are allowed, and no two fight
for (const a of ACTIONS) {
  assert.equal(refusal(a.keys), null, `${a.id}: ${a.keys} may be used`)
  assert.deepEqual(clashes({}, a.id, a.keys), [], `${a.id}: ${a.keys} is free`)
}

// naming a press, on different keyboards
assert.equal(comboOf(press("p", "KeyP", "a"), false), "Alt+P")
assert.equal(comboOf(press("π", "KeyP", "a"), true), "Alt+P", "Option types a symbol on a Mac")
assert.equal(comboOf(press("Dead", "KeyI", "a"), true), "Alt+I", "Option+I waits for an accent on a Mac")
assert.equal(comboOf(press("a", "KeyQ", "a"), false), "Alt+A", "French keyboard: the letter printed on the key")
assert.equal(comboOf(press("з", "KeyP", "a"), false), "Alt+P", "Russian keyboard: the key's place")
assert.equal(comboOf(press("÷", "Slash", "a"), true), "Alt+/")
assert.equal(comboOf(press("/", "Digit7", "as"), false), "Alt+/", "German keyboard: / is typed with Shift")
assert.equal(comboOf(press("ñ", "Semicolon"), false), ";", "typing, which is refused below")
assert.equal(comboOf(press("Enter", "Enter", "c"), false), "Mod+Enter")
assert.equal(comboOf(press("Enter", "NumpadEnter", "m"), true), "Mod+Enter")
assert.equal(comboOf(press("ArrowRight", "ArrowRight", "a"), true), "Alt+ArrowRight")
assert.equal(comboOf(press("@", "KeyQ", "ac"), false), null, "AltGr types a character")
assert.equal(comboOf(press("Alt", "AltLeft", "a"), false), null)
assert.equal(comboOf(press("p", "KeyP"), false), "P")

// Option types accents and signs in a text box on a Mac: the box keeps those keys
const box = (tagName, type = "", isContentEditable = false) => ({ tagName, type, isContentEditable })
for (const k of ["Alt+P", "Alt+Shift+P", "Alt+7", "Alt+/", "Alt+Space"]) {
  assert.equal(forTyping(k, true, box("INPUT", "text")), true, `${k} is typed in a text box on a Mac`)
  assert.equal(forTyping(k, false, box("INPUT", "text")), false, `${k} types nothing on other computers`)
  assert.equal(forTyping(k, true, box("BUTTON", "button")), false, `${k} types nothing on a button`)
  assert.equal(forTyping(k, true, null), false)
}
for (const b of [box("TEXTAREA"), box("DIV", "", true), box("INPUT", "search"), box("INPUT", "email"), box("INPUT", "tel"), box("INPUT", "password")]) {
  assert.equal(forTyping("Alt+P", true, b), true, `${b.tagName} ${b.type} takes text`)
}
for (const type of ["number", "date", "time", "checkbox", "radio", "file"]) {
  assert.equal(forTyping("Alt+P", true, box("INPUT", type)), false, `a ${type} box takes no accents`)
}
for (const inputMode of ["decimal", "numeric"]) {
  assert.equal(forTyping("Alt+M", true, { ...box("INPUT", "text"), inputMode }), false, "an amount takes no accents")
}
// Option + arrow moves the cursor by a word there
for (const k of ["Alt+ArrowLeft", "Alt+ArrowRight", "Alt+Shift+ArrowLeft"]) {
  assert.equal(forTyping(k, true, box("INPUT", "text")), true, `${k} moves by a word in a text box on a Mac`)
  assert.equal(forTyping(k, false, box("INPUT", "text")), false, `${k} changes the step on other computers`)
  assert.equal(forTyping(k, true, box("BUTTON", "button")), false, `${k} changes the step from a button`)
  assert.equal(forTyping(k, true, box("INPUT", "number")), false, `${k} changes the step from an amount`)
}
for (const k of ["Mod+Enter", "Mod+K", "F8", "Mod+Alt+P"]) {
  assert.equal(forTyping(k, true, box("INPUT", "text")), false, `${k} types nothing`)
}

// a question is the same one only with the same amount in it
const asked = { ask: "Take this payment?", askText: "Cash: Rp 550.000" }
assert.equal(sameQuestion(asked, { ...asked }), true)
assert.equal(sameQuestion(asked, { ...asked, askText: "Cash: Rp 750.000" }), false, "another amount")
assert.equal(sameQuestion(asked, { ...asked, askText: undefined }), false)
assert.equal(sameQuestion(asked, { ...asked, ask: "Give this money back?" }), false, "another question")

assert.equal(showKeys("Mod+Enter", true), "⌘ + Enter")
assert.equal(showKeys("Mod+Enter", false), "Ctrl + Enter")
assert.equal(showKeys("Alt+ArrowLeft", false), "Alt + ←")
assert.equal(showBadge("Alt+P", true), "P")

for (const k of ["Mod+W", "Mod+R", "F5", "Alt+D", "Mod+Shift+T", "Mod+1", "Alt+F4"]) assert.equal(refusal(k), "browser", k)
for (const k of ["F2", "F4"]) assert.equal(refusal(k), "till", k)
for (const k of ["P", "7", "Shift+P", "Enter", "ArrowDown", "Escape", "Tab"]) assert.equal(refusal(k), "typing", k)
for (const k of ["Alt+Q", "Alt+7", "F8", "Mod+B", "Alt+Shift+P"]) assert.equal(refusal(k), null, k)

// changing, swapping
assert.deepEqual(clashes({}, "photo", "Alt+S").map((a) => a.id), ["scan"])
assert.deepEqual(clashes({}, "photo", "Alt+M"), [], "the payment step is in another window")
assert.deepEqual(clashes({}, "photo", "Alt+K").map((a) => a.id), ["skip"], "but Skip is in this one")
const s = swapped({}, "photo", "Alt+S")
assert.deepEqual([keysOf(s, "photo"), keysOf(s, "scan")], ["Alt+S", "Alt+P"])
assert.deepEqual(swapped(s, "photo", "Alt+P"), {}, "swapped back: nothing of one's own left")
assert.equal(swapped({ photo: "Alt+M" }, "photo", "Alt+K"), null, "Skip would get the payment key: no swap")
assert.deepEqual(withKeys({ photo: "Alt+Q" }, "photo", "Alt+P"), {})
assert.deepEqual(tidyKeys({ photo: "Alt+Q", gone: "Alt+Z", scan: "Mod+W", room: 4 }), { photo: "Alt+Q" })
assert.deepEqual(tidyKeys(null), {})

const at = (place) => ACTIONS.filter((a) => listens(a, place)).map((a) => a.id)
assert.deepEqual(at("camera"), [], "the camera has its own keys")
assert.deepEqual(at("ask"), [], "a question is answered first")
assert.deepEqual(at("room"), ["main"])
assert.deepEqual(at("other"), ["search", "mykeys"])
assert.ok(at("in").includes("photo") && at("in").includes("main") && !at("in").includes("method") && !at("in").includes("checkin"))

// the last step of a check-out names the guest and the room, and says what happens
const say = (text, vars = {}) => Object.entries(vars).reduce((s, [k, v]) => s.replaceAll(`{${k}}`, v), text)
const leaving = { guest: "Ana Silva", room: "204", balance: "Rp 0", invoice: false, notOnBill: [], groupUnpaid: null }
const out = (more = {}) => asking.checkOutQuestion({ ...leaving, ...more }, say)
assert.equal(out().title, "Check out Ana Silva from room 204?")
assert.equal(out({ room: null }).title, "Check out Ana Silva?", "a stay without a room")
assert.equal(out().text, "Guest's balance: Rp 0")
assert.equal(out({ invoice: true }).text, "Guest's balance: Rp 0\nThe invoice is issued now.")
assert.equal(out({ notOnBill: ["Laundry LO-7"] }).text, "Guest's balance: Rp 0\nNot on the bill: Laundry LO-7")
assert.equal(out({ groupUnpaid: "Rp 900" }).text, "Guest's balance: Rp 0\nThe group bill stays unpaid: Rp 900")

// "The invoice is issued now." only when it is
const bill = { side: "guest", status: "Open", has_charges: true }
assert.equal(asking.issuesInvoice(true, [bill]), true)
assert.equal(asking.issuesInvoice(false, [bill]), false, "the till is closed")
assert.equal(asking.issuesInvoice(true, [{ ...bill, side: "group" }]), false, "the group bill stays open")
assert.equal(asking.issuesInvoice(true, [{ ...bill, status: "Closed" }]), false, "already issued")
assert.equal(asking.issuesInvoice(true, [{ ...bill, has_charges: false }]), false, "nothing to invoice")

// an overseas card is charged more than the bill gets
const card = (more) => asking.paymentText([{ mode: "Card", amount: "100", overseas: true, ...more }], say, (n) => `$${n}`)
assert.equal(card({ overseas: false }), "Card: $100")
assert.equal(card({ quote: { amount: 100, total: 103.54 } }), "Card: $100, $103.54 with the card surcharge")
assert.equal(card({ quote: { amount: 90, total: 93 } }), "Card: $100 plus the card surcharge", "worked out for another amount")
assert.equal(card({}), "Card: $100 plus the card surcharge", "not worked out yet")

// an app's own actions
mod.addActions("Spa", [{ id: "spa_book", label: "Book the spa", keys: "Alt+Z" }])
assert.equal(refusal("Alt+Z"), null)
assert.deepEqual(clashes({}, "spa_book", "Alt+P").map((a) => a.id), ["photo"], "never the keys of a Kamra action")
assert.deepEqual(clashes({}, "photo", "Alt+Z").map((a) => a.id), ["spa_book"])
assert.deepEqual(tidyKeys({ spa_book: "Alt+Y" }), { spa_book: "Alt+Y" })
assert.ok(at("other").includes("spa_book") && at("in").includes("spa_book") && !at("camera").includes("spa_book") && !at("ask").includes("spa_book"))
console.log("shortcuts: ok")
