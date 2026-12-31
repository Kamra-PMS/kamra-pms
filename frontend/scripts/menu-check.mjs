// No two rows a person sees together in the side menu share an icon or a name.
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
const src = readFileSync(new URL("../src/lib/apps.ts", import.meta.url), "utf8")
const everyday = Object.fromEntries([...src.match(/const EVERYDAY = \{([\s\S]*?)\n\}/)[1].matchAll(/(\w+): \[([^\]]*)\]/g)].map((m) => [m[1], m[2].match(/"[^"]+"/g).map((x) => x.slice(1, -1))]))
const unique = (where, rows) => {
  for (const k of ["icon", "label"]) {
    const seen = new Map()
    for (const r of rows) {
      assert.ok(!seen.has(r[k]), `${where}: "${r.label}" and "${seen.get(r[k])}" share the ${k} ${r[k]}`)
      seen.set(r[k], r.label)
    }
  }
}
const pageOf = new Map()
const modules = []
for (const block of src.split(/\n {4}id: "/).slice(1)) {
  const id = block.slice(0, block.indexOf('"'))
  const [, label, icon] = block.match(/name: "([^"]+)",\s*icon: (\w+)/)
  const rows = [...block.matchAll(/\{\s*(?:to|href): ["`]([^"`]+)["`],\s*label: "([^"]+)",\s*icon: (\w+)/g)].map(([, to, label, icon]) => ({ to, label, icon }))
  assert.ok(rows.length, `${id}: no pages read`)
  modules.push({ id, label, icon, rows })
  for (const r of rows) if (!pageOf.has(r.to)) pageOf.set(r.to, r)
}
for (const [who, list] of Object.entries(everyday)) {
  for (const to of list) assert.ok(pageOf.has(to), `${who}: ${to} is not a page`)
  const main = [...list.map((to) => pageOf.get(to)), ...modules]
  unique(`${who} main menu`, main)
  // an open module lists its pages between the others
  for (const m of modules) unique(`${who}, ${m.label} open`, [...list.map((to) => pageOf.get(to)), ...m.rows.filter((r) => !list.includes(r.to))])
}
// every page Simple mode keeps is a real page
const simple = src.match(/const SIMPLE_PAGES = \[([\s\S]*?)\n\]/)[1].match(/"[^"]+"/g).map((x) => x.slice(1, -1))
for (const to of simple) assert.ok(pageOf.has(to), `Simple: ${to} is not a page`)
assert.ok(simple.includes("/settings/general"), "Simple must keep Settings: it switches back to Advanced")
// every folding group has an icon (AppShell draws it without a fallback)
const groupIcons = src.match(/GROUP_ICONS[^{]*\{([\s\S]*?)\n\}/)[1]
for (const [, g] of src.matchAll(/group: "([^"]+)"/g)) assert.ok(groupIcons.includes(`"${g}":`) || groupIcons.includes(`\n  ${g}:`), `group "${g}" has no icon`)
console.log(`Menu checks passed: ${pageOf.size} pages, ${modules.length} modules`)
