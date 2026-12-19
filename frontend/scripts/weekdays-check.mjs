#!/usr/bin/env node
/** Regression checks for multilingual weekday parsing, canonical serialization, and locale formatting. */
import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"

const filename = new URL("../src/lib/weekdays.ts", import.meta.url)
const code = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText
const mod = {}
new Function("exports", code)(mod)
const { parseWeekdays, serializeWeekdays, weekdayLabel, formatWeekdays } = mod

assert.deepEqual(parseWeekdays(""), [])
assert.deepEqual(parseWeekdays(null), [])
assert.deepEqual(parseWeekdays("dom, seg, ter, qua"), ["mon", "tue", "wed", "sun"])
assert.deepEqual(parseWeekdays("qui, sex, sab"), ["thu", "fri", "sat"])
assert.deepEqual(parseWeekdays("lun, mié, sáb"), ["mon", "wed", "sat"])
assert.deepEqual(parseWeekdays("weekend"), ["sat", "sun"])
assert.deepEqual(parseWeekdays("weekday"), ["mon", "tue", "wed", "thu", "fri"])
assert.deepEqual(parseWeekdays("all"), [])

assert.equal(serializeWeekdays(["sat", "thu", "fri"]), "thu, fri, sat")
assert.equal(serializeWeekdays(["mon", "tue", "wed", "thu", "fri", "sat", "sun"]), "")
assert.equal(serializeWeekdays([]), "")

assert.equal(weekdayLabel("fri", "en", "short"), "Fri")
assert.ok(weekdayLabel("fri", "pt", "short").length >= 2)
assert.ok(weekdayLabel("fri", "es", "short").length >= 2)
assert.equal(formatWeekdays("", "pt", "Todos os dias"), "Todos os dias")
assert.notEqual(formatWeekdays("qui, sex, sab", "pt", "Todos os dias"), "Todos os dias")
console.log("weekdays: ok")
