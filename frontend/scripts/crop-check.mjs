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
const { pointOn, boxBetween, bigEnough, cropPixels, cardBox, moveBox, scaleBox, stretchBox, readBox } = mod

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

// by keyboard
const near = (a, b, why) => { for (const k of ["x", "y", "w", "h"]) assert.ok(Math.abs(a[k] - b[k]) < 1e-9, `${why}: ${k} ${a[k]} is not ${b[k]}`) }
for (const [w, h] of [[1280, 720], [640, 480], [720, 1280], [3000, 600]]) {
  const card = cardBox(w, h)
  assert.ok(Math.abs((card.w * w) / (card.h * h) - 85.6 / 54) < 1e-9, `${w}x${h}: the shape of a card`)
  assert.ok(Math.abs(card.x * 2 + card.w - 1) < 1e-9 && Math.abs(card.y * 2 + card.h - 1) < 1e-9 && card.y >= 0, `${w}x${h}: in the middle`)
}
near(moveBox(box, 0.1, -0.1), { x: 0.35, y: 0.15, w: 0.5, h: 0.5 }, "moved")
near(moveBox(box, 9, -9), { x: 0.5, y: 0, w: 0.5, h: 0.5 }, "stops at the edge, same size")
near(scaleBox(box, 1.2), { x: 0.2, y: 0.2, w: 0.6, h: 0.6 }, "grows around its middle")
near(scaleBox({ x: 0, y: 0, w: 0.5, h: 0.25 }, 9), { x: 0, y: 0, w: 1, h: 0.5 }, "never outgrows the picture or loses its shape")
assert.ok(bigEnough(scaleBox(box, 0.0001)), "never too small to crop")
near(stretchBox(box, 0.1, 0), { ...box, w: 0.6 }, "only the right side moved")
near(stretchBox(box, 9, -9), { ...box, w: 0.75, h: 0.05 }, "a side stops at the edge")
near(readBox(JSON.stringify(box)), box, "kept box")
for (const bad of [null, "", "x", "[]", "{}", '{"x":0.9,"y":0,"w":0.5,"h":0.5}', '{"x":0,"y":0,"w":0,"h":0}', '{"x":"a","y":0,"w":1,"h":1}'])
  assert.equal(readBox(bad), null, `ignored: ${bad}`)
console.log("crop: ok")
