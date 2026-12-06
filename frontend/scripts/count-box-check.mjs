#!/usr/bin/env node
/** The Nights / Adults / Children boxes in New booking must never be squeezed until their number
 *  disappears. A count box is a - button, the number and a + button in one cell, so a cell narrower
 *  than about 8 rem leaves the number no room at all (2.8.6 shipped 5 columns in a 540 px form: the
 *  boxes showed nothing at 820, 1280, 1366 and 1440 px windows).
 *
 *  The form shares the sheet with the quote rail, so its width is not the window's width. The row
 *  therefore has to take its columns from the form (a container query), and every column count it
 *  can reach has to leave each cell wide enough for the count box. This reads the row's classes
 *  and checks that for every form width from a 320 px phone up to a very wide screen. */
import assert from "node:assert/strict"
import fs from "node:fs"

const src = fs.readFileSync(new URL("../src/components/BookingDialog.tsx", import.meta.url), "utf8")

// Tailwind's default container widths (rem * 16), the only ones the row may use
const SIZES = { "3xs": 256, "2xs": 288, xs: 320, sm: 384, md: 448, lg: 512, xl: 576, "2xl": 672, "3xl": 768, "4xl": 896, "5xl": 1024 }
const GAP = 12 // gap-3
// - button 34 + gap 4 + number + gap 4 + + button 34, the number box has 2 x 14 padding + 2 border
// before a single digit, and a digit is about 10 px wide
const NEEDS = 34 + 4 + 4 + 34 + 30
const TWO_DIGITS = NEEDS + 2 * 10
const NARROWEST_FORM = 320 - 48 // a 320 px phone minus the sheet's 24 px side padding

// ---- the form is the container the row asks about
assert.match(src, /className="@container [^"]*space-y-6"/, "the form column must be an @container")

// ---- the row: from "grid grid-cols-2 gap-3" up to the Check-in cell
const at = src.indexOf('"grid grid-cols-2 gap-3 ')
assert.ok(at > 0, "the dates / nights / guests row was not found")
const row = src.slice(at, src.indexOf('<Field label={t("Check-in")}>', at))
const tokens = [...row.matchAll(/(?:(@?[a-z0-9]+):)?grid-cols-(\d+)/g)].map((m) => ({ prefix: m[1] ?? "", cols: +m[2] }))
const viewportPrefix = tokens.find((t) => t.prefix && !t.prefix.startsWith("@"))
assert.equal(viewportPrefix, undefined,
  "the row's columns must follow the form (@md:, @3xl:), not the window (sm:, md:, lg:)")

// the columns the row can have: the base count, then one count per container step, widest step last.
// A step can name more than one count (overnight 5, day use 4): every combination is checked.
const byPrefix = new Map()
for (const t of tokens) byPrefix.set(t.prefix, [...(byPrefix.get(t.prefix) ?? []), t.cols])
const base = byPrefix.get("")?.[0]
assert.ok(base, "the base columns were not found")
const steps = [...byPrefix.keys()].filter(Boolean).sort((a, b) => SIZES[a.slice(1)] - SIZES[b.slice(1)])
assert.ok(steps.length >= 2 && steps.every((p) => SIZES[p.slice(1)]), "the row's container steps were not found")
const combos = steps.reduce((all, p) => all.flatMap((c) => byPrefix.get(p).map((n) => [...c, n])), [[]])

for (const combo of combos) {
  for (let form = NARROWEST_FORM; form <= 2400; form++) {
    let cols = base
    steps.forEach((p, i) => { if (form >= SIZES[p.slice(1)]) cols = combo[i] })
    const cell = (form - GAP * (cols - 1)) / cols
    assert.ok(cell >= TWO_DIGITS,
      `a ${form}px form gets ${cols} columns of ${cell.toFixed(0)}px; a count box needs ${TWO_DIGITS}px for two digits`)
  }
}
console.log("count-box: ok")
