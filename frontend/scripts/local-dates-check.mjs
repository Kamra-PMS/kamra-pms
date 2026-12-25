#!/usr/bin/env node
/** Regression checks for the channel connection panel's dates, with the real translator and the real
 * dictionaries, and for the availability calendar's days on both sides of UTC:
 * `node scripts/local-dates-check.mjs`. */
import assert from "node:assert/strict"
import fs from "node:fs"
import path from "node:path"
import { createRequire } from "node:module"
import { fileURLToPath } from "node:url"
import ts from "typescript"

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const require = createRequire(import.meta.url)
const dictionaries = { en: {} }
for (const language of ["es", "pt", "ar"]) {
  dictionaries[language] = JSON.parse(fs.readFileSync(path.join(root, `src/i18n/locales/${language}.json`), "utf8"))
}
let language = "en"
function load(file, imports = {}) {
  const output = ts.transpileModule(fs.readFileSync(path.join(root, file), "utf8"), {
    fileName: file,
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText
  const api = {}
  new Function("require", "exports", output)((name) => {
    if (name in imports) return imports[name]
    throw new Error(`Unexpected import in ${file}: ${name}`)
  }, api)
  return api
}
const i18n = load("src/lib/i18n.ts", {
  react: require("react"),
  "./dir": { getLang: () => language },
  "./locales": { dictionaryFor: (key) => dictionaries[key] ?? {} },
})
const dates = load("src/lib/localDates.ts")
const { t } = i18n

const now = new Date(2026, 10, 17, 12, 0)
const synced = "2026-11-17 09:15:00"
const lastYear = "2025-12-30 23:05:59"
const ask = "The last full sync went out on {date} at {time}. The channel manager admits one a day: send another anyway?"

// Spanish and Portuguese: dd-mm (with the year only outside the current one) and hh:mm, no seconds.
assert.deepEqual(dates.momentParts(synced, "es", { now }), { date: "17-11", time: "09:15" })
assert.deepEqual(dates.momentParts(lastYear, "es", { now }), { date: "30-12-2025", time: "23:05" })
assert.deepEqual(dates.momentParts(synced, "pt", { now }), { date: "17-11", time: "09:15" })
assert.deepEqual(dates.momentParts("2026-11-17T09:15:00.123", "pt", { now }), { date: "17-11", time: "09:15" })
assert.equal(dates.momentParts("", "es", { now }), null)
assert.equal(dates.momentParts("ayer", "es", { now }), null)

language = "es"
assert.equal(t(ask, dates.momentParts(synced, language, { now })),
  "La última sincronización completa salió el 17-11 a las 09:15. El gestor de canales admite una al día: ¿desea enviar otra de todos modos?")
assert.equal(t("{date} at {time}", dates.momentParts(synced, language, { now })), "17-11 a las 09:15")

language = "pt"
assert.equal(t(ask, dates.momentParts(synced, language, { now })),
  "A última sincronização completa saiu no dia 17-11 às 09:15. O gerenciador de canais aceita uma por dia: enviar outra mesmo assim?")
assert.equal(t("{date} at {time}", dates.momentParts(synced, language, { now })), "17-11 às 09:15")

// English keeps the format Kamra already uses (RoomDrawer's useDates): day and short month, and hh:mm.
language = "en"
assert.deepEqual(dates.momentParts(synced, language, { locale: "en-GB", now }), { date: "17 Nov", time: "09:15" })
assert.equal(t(ask, dates.momentParts(synced, language, { locale: "en-GB", now })),
  "The last full sync went out on 17 Nov at 09:15. The channel manager admits one a day: send another anyway?")
// A moment outside the current year carries the year.
assert.deepEqual(dates.momentParts(lastYear, language, { locale: "en-GB", now }), { date: "30 Dec 2025", time: "23:05" })
const kamra = new Date(2026, 10, 17, 9, 15)
assert.deepEqual(dates.momentParts(synced, language, { now }), {
  date: kamra.toLocaleDateString(undefined, { day: "numeric", month: "short" }),
  time: kamra.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }),
})

// The screens show these formats, not the raw server value.
const source = (file) => fs.readFileSync(path.join(root, file), "utf8")
const actions = source("src/components/ChannelConnectionActions.tsx")
assert.match(actions, /const moment = [^]*?momentParts\(value, lang\)/, "moment() goes through momentParts")
assert.match(actions, /moment\(status\.last_full_sync\)/, "Last full sync goes through moment()")
assert.match(actions, /moment\(status\.last_push\)/, "Last push goes through moment()")
assert.match(actions, /momentParts\(confirmSince/, "The second full sync warning goes through momentParts")
assert.ok(!actions.includes("went out at {time}"), "The old warning key is gone")
assert.ok(!/field: "last_full_sync"/.test(source("src/screens/configs.ts")), "The raw last_full_sync field left the form")

// The availability calendar: each column is headed by its own date and the arrows move by 14 days.
const elements = (node, found = []) => {
  if (Array.isArray(node)) node.forEach((child) => elements(child, found))
  else if (node?.props) elements(node.props.children, (found.push(node), found))
  return found
}
const stay = load("src/lib/stay.ts")
for (const zone of ["America/New_York", "UTC", "Asia/Kolkata"]) {
  process.env.TZ = zone
  const states = [{ dates: ["2026-07-18", "2026-07-20"], room_types: [] }, "2026-07-20", false]
  const moves = []
  const { CalendarView } = load("src/components/CalendarView.tsx", {
    react: {
      useEffect: () => {},
      useState: () => {
        const value = states.shift()
        return [value, (next) => moves.push(typeof next === "function" ? next(value) : next)]
      },
    },
    "react/jsx-runtime": require("react/jsx-runtime"),
    "lucide-react": {},
    "../lib/api": {},
    "./ui/button": { Button: "button" },
    "./ui/card": {},
    "../lib/utils": { cn: (...names) => names.filter(Boolean).join(" ") },
    "../lib/money": { moneyLocale: () => "en-US" },
    "../lib/i18n": { t: (key) => key, useUILanguage: () => {}, uiDateLocale: (locale) => locale },
    "../lib/stay": stay,
  })
  const page = elements(CalendarView({ refreshKey: 0 }))
  const heads = page.filter((e) => e.type === "th" && e.key).map((e) => elements(e.props.children).map((d) => d.props.children))
  assert.deepEqual(heads, [["Sat", 18], ["Mon", 20]], `column heads in ${zone}`)
  assert.ok(page.some((e) => [e.props.children].flat().includes("Jul 18 - Jul 20, 2026")), `the range in ${zone}`)
  for (const label of ["Previous 14 days", "Next 14 days"]) page.find((e) => e.props["aria-label"] === label).props.onClick()
  assert.deepEqual(moves, ["2026-07-06", "2026-08-03"], `the arrows in ${zone}`)
}
console.log("local dates checks passed: es, pt and en, and the availability calendar")
