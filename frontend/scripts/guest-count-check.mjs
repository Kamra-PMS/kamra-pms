#!/usr/bin/env node
/** Pure regression checks for typing a guest or night count on a tablet:
 * deleting the 1 to type 2 must not put the 1 straight back. */
import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"

const filename = new URL("../src/lib/occupancy.ts", import.meta.url)
const code = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText
const mod = {}
new Function("exports", code)(mod)
const { typedCount } = mod

assert.equal(typedCount("", 1, 3), null, "an emptied box waits for the next digit")
assert.equal(typedCount("  ", 1, 3), null, "spaces count as empty")
assert.equal(typedCount("2", 1, 3), 2, "1 deleted, 2 typed: 2 adults")
assert.equal(typedCount("12", 1, 3), 3, "more than the room sleeps is held at its cap")
assert.equal(typedCount("0", 1, 3), 1, "adults never go below one")
assert.equal(typedCount("0", 0, 1), 0, "children may be none")
assert.equal(typedCount("9", 1, 0), 9, "no cap set: any count")
assert.equal(typedCount("2.7", 1, 0), 2, "whole guests only")
assert.equal(typedCount("-", 0, 2), null, "a half-typed sign waits")
console.log("guest-count: ok")
