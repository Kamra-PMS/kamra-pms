#!/usr/bin/env node
/** Pure regression checks for dragging a crop box over a picture. */
import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"

const filename = new URL("../src/lib/crop.ts", import.meta.url)
const code = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText
const mod = {}
new Function("exports", code)(mod)
const { pointOn, boxBetween, bigEnough, cropPixels } = mod

const rect = { left: 100, top: 50, width: 400, height: 200 }
assert.deepEqual(pointOn(rect, 200, 100), { x: 0.25, y: 0.25 }, "measured from the picture, not the window")
assert.deepEqual(pointOn(rect, 0, 900), { x: 0, y: 1 }, "a drag past the edge stops at the edge")
assert.deepEqual(pointOn({ ...rect, width: 0 }, 200, 100).x, 0, "a picture not laid out yet")

const box = { x: 0.25, y: 0.25, w: 0.5, h: 0.5 }
assert.deepEqual(boxBetween({ x: 0.25, y: 0.25 }, { x: 0.75, y: 0.75 }), box, "dragged down and right")
assert.deepEqual(boxBetween({ x: 0.75, y: 0.75 }, { x: 0.25, y: 0.25 }), box, "dragged up and left: same box")

assert.equal(bigEnough(box), true)
assert.equal(bigEnough({ x: 0.5, y: 0.5, w: 0, h: 0 }), false, "a click is not a crop")
assert.equal(bigEnough({ x: 0, y: 0, w: 1, h: 0.01 }), false, "nor is a thin line")

assert.deepEqual(cropPixels(box, 1280, 720), { x: 320, y: 180, w: 640, h: 360 })
assert.deepEqual(cropPixels({ x: 0, y: 0, w: 1, h: 1 }, 1280, 720), { x: 0, y: 0, w: 1280, h: 720 })
const edge = cropPixels({ x: 0.9995, y: 0.9995, w: 0.0005, h: 0.0005 }, 1280, 720)
assert.ok(edge.w >= 1 && edge.h >= 1 && edge.x + edge.w <= 1280 && edge.y + edge.h <= 720, "stays inside the picture")
console.log("crop: ok")
