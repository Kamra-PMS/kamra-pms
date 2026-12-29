// No two rows a person sees together in the side menu share an icon or a name.
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
const src = readFileSync(new URL("../src/lib/apps.ts", import.meta.url), "utf8")
const groupIcons = Object.fromEntries([...src.split("GROUP_ICONS")[1].split("\n}")[0].matchAll(/^ {2}"?([^":\n]+)"?: (\w+),$/gm)].map((m) => [m[1], m[2]]))
const everyday = src.match(/EVERYDAY_PAGES = \[([^\]]*)\]/)[1].match(/"[^"]+"/g).map((x) => x.slice(1, -1))
const unique = (where, rows) => {
  for (const k of ["icon", "label"]) {
    const seen = new Map()
    for (const r of rows) {
      assert.ok(!seen.has(r[k]), `${where}: "${r.label}" and "${seen.get(r[k])}" share the ${k} ${r[k]}`)
      seen.set(r[k], r.label)
    }
  }
}
const main = new Map([["/apps", { label: "All modules", icon: "LayoutGrid" }]])
let pages = 0
for (const block of src.split(/\n {4}id: "/).slice(1)) {
  const id = block.slice(0, block.indexOf('"'))
  const rows = [...block.matchAll(/\{\s*(?:to|href): ["`]([^"`]+)["`],\s*label: "([^"]+)",\s*icon: (\w+)(?:, group: "([^"]+)")?/g)].map(([, to, label, icon, group]) => ({ to, label, icon, group }))
  assert.ok(rows.length, `${id}: no pages read`)
  pages += rows.length
  for (const g of new Set(rows.map((r) => r.group).filter(Boolean))) {
    assert.ok(groupIcons[g], `${id}: group "${g}" has no icon`)
    rows.push({ label: g, icon: groupIcons[g] })
  }
  unique(id, rows)
  for (const r of rows) if (everyday.includes(r.to) && !main.has(r.to)) main.set(r.to, r)
}
assert.equal(main.size, everyday.length + 1)
unique("main menu", [...main.values()])
console.log(`Menu checks passed: ${pages} pages, ${Object.keys(groupIcons).length} groups`)
