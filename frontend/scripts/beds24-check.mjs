#!/usr/bin/env node
/** Beds24 connection UI regressions. No network, Frappe, or real credentials. */
import assert from "node:assert/strict"
import fs from "node:fs"
import { createRequire } from "node:module"
import React from "react"
import { renderToStaticMarkup } from "react-dom/server"
import ts from "typescript"

const require = createRequire(import.meta.url)
function source(relative, imports = {}) {
  const code = ts.transpileModule(fs.readFileSync(new URL(relative, import.meta.url), "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText
  const output = {}
  new Function("require", "exports", code)((name) => {
    if (name in imports) return imports[name]
    if (name.startsWith("react")) return require(name)
    throw new Error(`Unexpected import in Beds24 UI test: ${name}`)
  }, output)
  return output
}

const { beds24PreflightResult } = source("../src/lib/beds24Preflight.ts")
const settings = source("../src/lib/beds24Settings.ts")
const { BEDS24_THAI, withBeds24Dictionary } = source("../src/i18n/beds24.ts")
for (const role of ["Hotel Admin", "Front Desk", "Revenue Manager", "Guest", "Administrator"])
  assert.equal(settings.isBeds24ITAdmin([role]), false, `${role} cannot manage Beds24`)
assert.equal(settings.isBeds24ITAdmin(["System Manager"]), true)
assert.ok(!settings.BEDS24_CONNECTION_FIELDS.some((field) => /token|secret|api_key|password/.test(field)), "setup lists must not request credentials")
const unsafeSaved = {
  name: "CMC-SYNTHETIC", provider: "Beds24", property: "SYNTHETIC", company: "SYNTHETIC-CO",
  external_property_id: "370692", beds24_timezone: "Asia/Bangkok", active: 0,
  api_key: "synthetic-never-render", beds24_refresh_token: "synthetic-never-render", webhook_secret: "synthetic-never-render",
}
const draft = settings.beds24SettingsDraft(unsafeSaved)
for (const key of ["api_key", "beds24_refresh_token", "webhook_secret"]) assert.equal(draft[key], "", "saved secrets must never hydrate into a form")
assert.ok(!JSON.stringify(settings.beds24SettingsPayload(draft, "SYNTHETIC", "SYNTHETIC-CO")).includes("synthetic-never-render"))
assert.ok(!("api_key" in settings.beds24SettingsPayload(draft, "SYNTHETIC", "SYNTHETIC-CO")), "blank secret keeps stored value")
assert.equal(settings.emptyBeds24Settings().active, 0)
assert.equal(settings.emptyBeds24Settings().beds24_inbound_enabled, 0)
assert.equal(settings.emptyBeds24Settings().beds24_inventory_verified, 0)
assert.equal(withBeds24Dictionary("th", { Property: "private-existing-translation" }).Property, "private-existing-translation", "private Thai dictionary must be preserved")
assert.equal(withBeds24Dictionary("en", {}).Beds24, undefined, "English uses source labels")
assert.equal(BEDS24_THAI["Sales Channels"], "ช่องทางขาย")
const parameters = (value) => [...new Set([...value.matchAll(/\{(\w+)\}/g)].map((match) => match[1]))].sort()
for (const [key, value] of Object.entries(BEDS24_THAI)) {
  assert.ok(value.trim(), `empty Thai translation: ${key}`)
  assert.deepEqual(parameters(key), parameters(value), `Thai placeholder mismatch: ${key}`)
}
let language = "en"
const translator = source("../src/lib/i18n.ts", {
  "./dir": { getLang: () => language },
  "./locales": { dictionaryFor: (code) => withBeds24Dictionary(code, {}) },
  "../i18n/apartment": source("../src/i18n/apartment.ts"),
})
assert.equal(translator.t("Save Beds24 settings"), "Save Beds24 settings")
language = "th"
assert.equal(translator.t("Save Beds24 settings"), "บันทึกการตั้งค่า Beds24")
assert.equal(translator.t("{created} to create, {updated} to update, {unmatched} unmatched.", { created: 2, updated: 1, unmatched: 0 }), "สร้าง 2 รายการ อัปเดต 1 รายการ และจับคู่ไม่ได้ 0 รายการ")
for (const relative of ["../src/screens/settings/Beds24Page.tsx", "../src/screens/SalesChannels.tsx"]) {
  const ast = ts.createSourceFile(relative, fs.readFileSync(new URL(relative, import.meta.url), "utf8"), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  function visit(node) {
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && node.expression.text === "t"
      && node.arguments[0] && ts.isStringLiteral(node.arguments[0]))
      assert.ok(Object.hasOwn(BEDS24_THAI, node.arguments[0].text), `new screen label missing Thai: ${node.arguments[0].text}`)
    ts.forEachChild(node, visit)
  }
  visit(ast)
}
const valid = {
  property_id: 370692, property_name: "Synthetic hotel", currency: "THB", timezone: "Asia/Bangkok",
  mapped_rooms: 6, room_count: 6, read_only: true,
  warnings: [{ code: "inventory_unverified", message: "Inventory test is pending." }],
  token: "synthetic-never-render", requestHeaders: { token: "synthetic-never-render" },
}
const safe = beds24PreflightResult(valid)
assert.equal(safe.property_id, "370692")
assert.deepEqual(safe.warnings, ["Inventory test is pending."])
assert.ok(!JSON.stringify(safe).includes("synthetic-never-render"), "unexpected credential fields must be discarded")
for (const change of [
  { read_only: false }, { property_id: "" }, { property_id: [370692] }, { property_name: "" }, { currency: "thb" },
  { timezone: "" }, { mapped_rooms: -1 }, { room_count: 1.5 },
]) assert.throws(() => beds24PreflightResult({ ...valid, ...change }), /incomplete response/)
for (const value of [null, undefined, [], "synthetic-never-render"]) {
  assert.throws(() => beds24PreflightResult(value), /incomplete response/)
}
assert.deepEqual(beds24PreflightResult({ ...valid, warnings: [{ token: "synthetic-never-render" }] }).warnings, [])

const { channelManagerConfig } = source("../src/screens/configs.ts", {
  "../components/ResourceScreen": { floorSource: {} },
  "../lib/money": { cur: () => "฿", locale: () => ({}), sellsAlcohol: () => true },
})
const visible = (provider) => channelManagerConfig.form.filter((field) => !field.dependsOn || field.dependsOn({ provider }))
const beds24 = visible("Beds24")
const channex = visible("Channex")
assert.ok(channelManagerConfig.filters.find((filter) => filter.field === "provider").options.includes("Beds24"))
assert.ok(beds24.find((field) => field.field === "provider").options.includes("Beds24"))
assert.ok(!beds24.some((field) => field.field === "endpoint"), "Beds24 must not offer an arbitrary API endpoint")
assert.ok(channex.some((field) => field.field === "endpoint"), "keep the other providers' endpoint setting")
assert.equal(beds24.find((field) => field.field === "beds24_refresh_token").type, "password")
assert.equal(beds24.find((field) => field.field === "api_key").type, "password")
assert.equal(beds24.find((field) => field.field === "beds24_currency").type, "readonly")
assert.equal(beds24.find((field) => field.field === "company").linkDoctype, "PMS Company")
assert.equal(beds24.find((field) => field.field === "company").required, true)
for (const name of ["beds24_inventory_verified", "beds24_inbound_enabled"]) {
  assert.equal(beds24.find((field) => field.field === name).defaultValue, 0, `${name} must start disabled`)
}
assert.equal(new Set(beds24.map((field) => field.field)).size, beds24.length, "one visible control per field")
assert.ok(!channex.some((field) => field.field.startsWith("beds24_")), "Beds24 controls must not leak into other providers")

const { default: Actions } = source("../src/components/ChannelConnectionActions.tsx", {
  "../lib/api": { call: () => { throw new Error("UI test must not use a network") } },
  "../lib/resource": { serverError: String, listResource: () => { throw new Error("UI test must not use a network") } },
  "./ui/button": { Button: ({ variant: _variant, ...props }) => React.createElement("button", props) },
  "../lib/i18n": { t: (text) => text, useUILanguage: () => "en" },
  "../lib/localDates": { momentParts: () => null },
  "../lib/beds24Preflight": { beds24PreflightResult },
  "../lib/auth": { useAuth: () => ({ roles: ["System Manager"] }) },
  "../lib/beds24Settings": settings,
})
const html = renderToStaticMarkup(React.createElement(Actions, { row: { name: "CMC-SYNTHETIC", provider: "Beds24", active: 0 }, reload() {} }))
assert.match(html, /Run read-only preflight/)
assert.match(html, /Sync rooms &amp; webhook/)
assert.doesNotMatch(html, /Preview room mapping|Import mapping/)
assert.match(html, /<button[^>]*disabled=""[^>]*>Full sync<\/button>/, "an inactive connection must not offer publishing")
assert.doesNotMatch(html, /synthetic-never-render/)
const other = renderToStaticMarkup(React.createElement(Actions, { row: { name: "CMC-SYNTHETIC", provider: "Channex", active: 1 }, reload() {} }))
assert.doesNotMatch(other, /Run read-only preflight|Sync rooms &amp; webhook/)
assert.match(other, /Import mapping/)

let roles = ["Hotel Admin"]
let seedState = null
let stateIndex = 0
let uiLanguage = "en"
const Noop = () => null
const passthrough = (tag) => ({ children, ...props }) => React.createElement(tag, props, children)
const noNetwork = () => { throw new Error("UI test must not use a network") }
const { default: Setup } = source("../src/screens/settings/Beds24Page.tsx", {
  react: { ...React, useState: (initial) => seedState ? [seedState[stateIndex++], () => {}] : React.useState(initial) },
  "react-router-dom": { Link: ({ to, children, ...props }) => React.createElement("a", { href: to, ...props }, children) },
  "lucide-react": { KeyRound: Noop, ShieldCheck: Noop },
  "../../lib/api": { getCurrentProperty: () => "SYNTHETIC" },
  "../../lib/auth": { useAuth: () => ({ roles }) },
  "../../lib/i18n": { useT: () => ({ t: (value) => uiLanguage === "th" ? BEDS24_THAI[value] ?? value : value }) },
  "../../lib/resource": { listResource: noNetwork, createResource: noNetwork, updateResource: noNetwork, serverError: String },
  "../../lib/beds24Settings": settings,
  "../../components/ChannelConnectionActions": { default: Noop },
  "../../components/ui/badge": { Badge: ({ tone: _tone, ...props }) => React.createElement("span", props) },
  "../../components/ui/button": { Button: passthrough("button") },
  "../../components/ui/card": { Card: passthrough("section"), CardContent: passthrough("div"), CardHeader: passthrough("header"), CardTitle: passthrough("h2") },
})
const staffSetup = renderToStaticMarkup(React.createElement(Setup))
assert.match(staffSetup, /Only an IT administrator/)
assert.doesNotMatch(staffSetup, /<input|refresh token|read-only token/)
roles = ["System Manager"]
seedState = [
  { name: "SYNTHETIC", property_name: "Synthetic hotel", company: "SYNTHETIC-CO", currency: "THB", timezone: "Asia/Bangkok" },
  [unsafeSaved], unsafeSaved.name, draft, false, false, false, null, null, 0,
]
const adminSetup = renderToStaticMarkup(React.createElement(Setup))
assert.match(adminSetup, /Connection and credentials/)
assert.match(adminSetup, /SYNTHETIC-CO/)
assert.equal((adminSetup.match(/type="password"/g) ?? []).length, 3)
assert.doesNotMatch(adminSetup, /synthetic-never-render|API endpoint override/)
assert.match(adminSetup, /Save Beds24 settings/)
assert.match(adminSetup, /sm:grid-cols-2/, "setup form must stack on narrow screens")
uiLanguage = "th"; stateIndex = 0
const thaiSetup = renderToStaticMarkup(React.createElement(Setup))
assert.match(thaiSetup, /บันทึกการตั้งค่า Beds24/)
assert.match(thaiSetup, /ผู้ดูแลไอที/)
assert.doesNotMatch(thaiSetup, /synthetic-never-render/)
const appSource = fs.readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8")
assert.match(appSource, /path="settings\/integrations\/beds24"/)
assert.match(appSource, /path="sales-channels"/)
const hub = fs.readFileSync(new URL("../src/screens/settings/SettingsHub.tsx", import.meta.url), "utf8")
assert.match(hub, /id: "integrations\/beds24", title: "Beds24", group: "integrations"/)
// Exercise the actual navigation predicate: canonical SettingsHub groups
// Beds24 and TTLock under the same IT gate rather than spelling two ifs.
const hubAst = ts.createSourceFile("SettingsHub.tsx", hub, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
let customPageFilter
function findCustomPageFilter(node) {
  if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression)
    && ts.isIdentifier(node.expression.expression) && node.expression.expression.text === "CUSTOM_PAGES"
    && node.expression.name.text === "filter") customPageFilter = node.arguments[0]
  ts.forEachChild(node, findCustomPageFilter)
}
findCustomPageFilter(hubAst)
assert.ok(customPageFilter && ts.isArrowFunction(customPageFilter), "settings navigation must filter custom integration pages")
const customPageCode = ts.transpileModule(`export const visible = ${customPageFilter.getText(hubAst)}`, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText
const navigationVisible = (schema, roles) => {
  const navigation = {}
  new Function("schema", "country", "verifyOn", "roles", "isBeds24ITAdmin", "exports", customPageCode)(schema, "", false, roles, settings.isBeds24ITAdmin, navigation)
  return navigation.visible
}
for (const [roles, expected] of [
  [["Hotel Admin"], false], [["Administrator"], false], [["Hotel Admin", "Administrator"], false],
  [["System Manager"], true], [["Hotel Admin", "System Manager"], true],
]) {
  assert.equal(navigationVisible({ is_admin: true }, roles)({ id: "integrations/beds24", group: "integrations" }), expected,
    `integrations/beds24 is visible only to System Manager (${roles.join(", ")})`)
}
for (const [roles, expected] of [[["Front Desk"], false], [["Hotel Admin"], true], [["System Manager"], true]]) {
  const is_admin = roles.some((role) => ["Hotel Admin", "System Manager", "Administrator"].includes(role))
  assert.equal(navigationVisible({ is_admin }, roles)({ id: "integrations/ttlock", group: "integrations" }), expected,
    `integrations/ttlock is visible to hotel and IT admins (${roles.join(", ")})`)
}
const configured = fs.readFileSync(new URL("../src/screens/ConfiguredScreen.tsx", import.meta.url), "utf8")
assert.match(configured, /config === "channelManagerConfig" && !isBeds24ITAdmin\(roles\)/, "generic credential drawer must not be reachable by hotel staff")
let configuredRoles = ["Hotel Admin"]
const { default: Configured } = source("../src/screens/ConfiguredScreen.tsx", {
  "../components/ResourceScreen": { ResourceScreen: () => React.createElement("div", null, "generic-credential-drawer") },
  "./configs": { channelManagerConfig, otherConfig: {} },
  "../lib/auth": { useAuth: () => ({ roles: configuredRoles }) },
  "../lib/beds24Settings": settings,
  "./SalesChannels": { default: () => React.createElement("div", null, "safe-hotel-channel-status") },
})
const hotelEntry = renderToStaticMarkup(React.createElement(Configured, { config: "channelManagerConfig" }))
assert.match(hotelEntry, /safe-hotel-channel-status/)
assert.doesNotMatch(hotelEntry, /generic-credential-drawer/)
assert.match(renderToStaticMarkup(React.createElement(Configured, { config: "otherConfig" })), /generic-credential-drawer/, "unrelated screens keep their existing entry point")
configuredRoles = ["System Manager"]
assert.match(renderToStaticMarkup(React.createElement(Configured, { config: "channelManagerConfig" })), /generic-credential-drawer/)
const salesSource = fs.readFileSync(new URL("../src/screens/SalesChannels.tsx", import.meta.url), "utf8")
assert.doesNotMatch(salesSource, /frappeFetch|api_key|refresh_token|webhook_secret|createResource|updateResource/)
assert.match(salesSource, /MOCK only: requests are not sent or saved/)
console.log("Beds24 UI checks passed: IT-only setup, safe saved DTOs, blank secrets, disabled sync defaults, separate OTA route, responsive form, Thai/English labels, preflight and mapping guards")
