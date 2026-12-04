#!/usr/bin/env node
/** Pure regression checks for the shared nationality list and its tidying:
 * the register and Form C need the list's spelling, not whatever was typed. */
import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"

const filename = new URL("../src/lib/nationalities.ts", import.meta.url)
const code = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText
const mod = {}
new Function("exports", code)(mod)
const { NATIONALITIES, normalizeNationality: tidy } = mod

const names = NATIONALITIES.map(([n]) => n)
assert.equal(new Set(names).size, names.length, "no nationality twice")
const keys = NATIONALITIES.flatMap(([n, c]) => [n.toLowerCase(), c.toLowerCase()])
assert.equal(new Set(keys).size, keys.length, "no name means two nationalities")
assert.deepEqual([...names].sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase())), names, "sorted by nationality")

for (const [typed, want] of [
  ["india", "Indian"], ["India", "Indian"], [" INDIAN ", "Indian"], ["IND", "IND"],
  ["usa", "American"], ["britain", "British"], ["northern ireland", "British"],
  ["cote d'ivoire", "Ivorian"], ["Côte d'Ivoire", "Ivorian"],
  ["Democratic Republic of the Congo", "Congolese (DRC)"], ["drc", "Congolese (DRC)"], ["congo", "Congolese"],
  ["dominica", "Dominican (Dominica)"], ["dominican republic", "Dominican"],
  ["lesotho", "Mosotho"], ["saint kitts and nevis", "Kittitian"],
  ["saint vincent and the grenadines", "Vincentian"], ["sao tome and principe", "Santomean"],
  ["myanmar", "Burmese"], ["burma", "Burmese"], ["eswatini", "Swazi"], ["kiribati", "I-Kiribati"],
  ["Atlantean", "Atlantean"], ["", ""],
]) assert.equal(tidy(typed), want, `${JSON.stringify(typed)} tidies to ${want}`)
console.log(`nationality: ok (${names.length})`)
