// Champ requested the TP symbol from the original uploaded PNG, without its
// wordmark. Extract pixels only: no resize, recolour, tracing or replacement.
import assert from "node:assert/strict"
import { createHash } from "node:crypto"
import { readFileSync } from "node:fs"
import { fileURLToPath } from "node:url"
import sharp from "sharp"

const source = fileURLToPath(new URL("../public/travigo-pms-logo.png", import.meta.url))
const target = fileURLToPath(new URL("../public/travigo-pms-symbol.png", import.meta.url))
assert.equal(createHash("sha256").update(readFileSync(source)).digest("hex"),
  "da2e166b81fd971399b6c2792fc7d8d22ba6f9a6d9bf13e431828946e9c6e3ba",
  "Crop coordinates belong to Champ's original 2048x682 PNG")
// First alpha-bearing column segment: x83..490; y191..493. The first
// wordmark pixel is x518, so no TravigoPMS lettering enters this rectangle.
const region = { left: 83, top: 191, width: 408, height: 303 }
await sharp(source).extract(region).png().toFile(target)
const expected = await sharp(source).extract(region).ensureAlpha().raw().toBuffer()
const actual = await sharp(target).ensureAlpha().raw().toBuffer()
assert.deepEqual(actual, expected, "Output must contain the exact original pixels")
console.log("TP crop: 408x303, unchanged pixels; SHA256 " + createHash("sha256").update(readFileSync(target)).digest("hex"))
