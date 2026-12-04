#!/usr/bin/env node
/** Pure regression checks for the booking screen's time dropdowns. */
import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"

const filename = new URL("../src/lib/timeChoices.ts", import.meta.url)
const code = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText
const mod = {}
new Function("exports", code)(mod)
const { timeChoices } = mod

const day = timeChoices()
assert.equal(day.length, 48, "every half hour of the day")
assert.equal(day[0], "00:00")
assert.equal(day[47], "23:30")
assert.ok(day.includes("14:00") && day.includes("11:00"), "the usual check-in and check-out times")
const odd = timeChoices("12:15")
assert.equal(odd.length, 49, "a property time between half hours is kept")
assert.equal(odd[odd.indexOf("12:15") - 1], "12:00", "and listed in order")
assert.equal(timeChoices("14:00:00").length, 48, "a server time with seconds is not added twice")
assert.equal(timeChoices("not a time").length, 48, "junk is not offered")
assert.equal(timeChoices("", 60).length, 24, "a coarser step")
console.log("time-choices: ok")
