#!/usr/bin/env node
/** Lists and dropdowns show the number on a room's door, not its record ID
 *  ("Sea View-101"): src/lib/linkLabels.ts and the screens that use it. */
import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"

const read = (f) => fs.readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8")
const lib = {}
new Function("exports", ts.transpileModule(read("lib/linkLabels.ts"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText)(lib)
const { columnFields, columnValue, linkOpts } = lib

// a list asks for the number through the link and keeps the ID
const room = { field: "room", label: "Room", linkField: "room_number" }
const source = { field: "source", label: "Source", or: "direct_source" }
assert.deepEqual(columnFields([{ field: "name" }, room, source]),
  ["name", "room", "room.room_number as room__room_number", "source", "direct_source"])

// the cell and the export show it
const row = { name: "RES-1", room: "Sea View-101", room__room_number: "101", source: "OTA", direct_source: null }
assert.equal(columnValue(room, row), "101")
assert.equal(columnValue(room, { ...row, room: null, room__room_number: null }), null, "no room yet")
assert.equal(columnValue(room, { room: "Sea View-101", room__room_number: null }), "Sea View-101", "a deleted room")
assert.equal(columnValue(source, row), "OTA")
assert.equal(columnValue(source, { ...row, direct_source: "Website" }), "Website")
assert.equal(columnValue({ field: "amount" }, { amount: 0 }), 0)

// a dropdown: the number, and the hotel's name only where two hotels mix
const r = (property, room_number) => ({ name: `${property}-${room_number}`, property, room_number })
assert.deepEqual(linkOpts("Room", [r("Sea View", "101"), r("Sea View", "102")]),
  [{ value: "Sea View-101", label: "101" }, { value: "Sea View-102", label: "102" }])
assert.deepEqual(linkOpts("Room", [r("Sea View", "101"), r("Hill View", "101")]).map((o) => o.label),
  ["Sea View - 101", "Hill View - 101"])
assert.deepEqual(linkOpts("Room Type", [{ name: "Sea View-DLX", property: "Sea View", room_type_name: "Deluxe", room_type_code: "DLX" }]),
  [{ value: "Sea View-DLX", label: "Deluxe (DLX)" }])
assert.deepEqual(linkOpts("Guest", [{ name: "G-1" }]), [{ value: "G-1", label: "G-1" }])

// every list with a room column uses it
const columns = read("screens/configs.ts").split("\n")
  .filter((l) => /\{ field: "(room|found_in_room)", label:/.test(l) && !l.includes("type:"))
assert.equal(columns.length, 4, "reservations, housekeeping tasks, room blocks, lost & found")
for (const l of columns) assert.match(l, /linkField: "room_number"/, l.trim())

// the search box and the allowance requests get the number beside the ID
for (const f of ["components/CommandPalette.tsx", "components/AllowanceRequests.tsx"]) {
  const shown = read(f).split("\n").filter((l) => /\br\.room\b/.test(l))
  assert.ok(shown.length, `${f} shows a room`)
  for (const l of shown) assert.match(l, /r\.room_number \|\| r\.room\b/, `${f}: ${l.trim()}`)
}

console.log("room number check: ok")
