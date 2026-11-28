/** Actual editor, local browser fixture only: all network is blocked. */
import assert from "node:assert/strict"
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import path from "node:path"
import { fileURLToPath } from "node:url"
import { build } from "esbuild"
import { chromium } from "playwright"

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const artifacts = mkdtempSync(path.join(tmpdir(), "daily-room-allocation-ui-"))
const fixtureCss = process.env.QA_STYLESHEET ? readFileSync(process.env.QA_STYLESHEET, "utf8") : ""
const editor = path.join(frontend, "src/components/DailyRoomAllocationEditor.tsx")
const result = await build({
  stdin: {
    contents: `import React from "react"; import {createRoot} from "react-dom/client";
      import Editor from ${JSON.stringify(editor)};
      const root=createRoot(document.getElementById("root"));
      window.renderAllocation=(props)=>root.render(React.createElement(Editor,{...props,onSaved:()=>{window.savedCount++}}));`,
    resolveDir: frontend, sourcefile: "allocation-fixture.tsx", loader: "tsx",
  },
  bundle: true, write: false, format: "iife", platform: "browser", jsx: "automatic",
  define: { "process.env.NODE_ENV": '"production"' },
  plugins: [{
    name: "synthetic-module-boundaries",
    setup(builder) {
      builder.onResolve({ filter: /\/lib\/(api|i18n)$/ }, (args) => ({ path: args.path.endsWith("/api") ? "api" : "i18n", namespace: "fixture" }))
      builder.onResolve({ filter: /\/ui\/button$/ }, () => ({ path: "button", namespace: "fixture" }))
      builder.onLoad({ filter: /.*/, namespace: "fixture" }, ({ path: name }) => ({ loader: "js", resolveDir: frontend,
        contents: name === "api"
          ? "export async function call(method,args){window.calls.push({method,args:structuredClone(args)});return window.poolApi(method,args)}"
          : name === "i18n"
            ? "export const useUILanguage=()=> 'en'; export const t=(key,params={})=>key.replace(/\\{([^}]+)\\}/g,(_,name)=>String(params[name]??''));"
            : "import React from 'react';export function Button({variant,...props}){return React.createElement('button',props)}",
      }))
    },
  }],
})
const bundle = result.outputFiles[0].text
const executablePath = process.env.CHROMIUM_PATH || undefined
const browser = await chromium.launch({ executablePath, headless: true, args: ["--no-sandbox", "--disable-dev-shm-usage"] })
const report = { environment: "local actual-component fixture", cases: [], blocked_network: [], safety: { live_api: false, provider_calls: false, credentials: false, real_data: false } }

const daily = (name, room_type = "TYPE-A") => ({ name, room_number: name, room_type, rental_mode: "Daily", eligible: true, reason: "" })
const config = (patch = {}) => ({
  connection: "CONN-A", property: "PROP-A", scope: "Legacy Room Type", revision: "revision-A1",
  can_manage: true, editable: true, blocked_reasons: [],
  candidates: [daily("DAILY-A"), daily("DAILY-B"),
    { name: "MONTHLY", room_number: "MONTHLY", room_type: "TYPE-A", rental_mode: "Monthly", eligible: true, reason: "Monthly room" },
    { name: "UNSPECIFIED", room_number: "UNSPECIFIED", room_type: "TYPE-A", rental_mode: null, eligible: false, reason: "Classify this room first" }],
  allocations: [], ...patch,
})

async function fixture(data, configure) {
  const context = await browser.newContext({ viewport: { width: 1000, height: 900 }, serviceWorkers: "block" })
  await context.route("**/*", (route) => { report.blocked_network.push(route.request().url()); return route.abort() })
  if (context.routeWebSocket) await context.routeWebSocket("**/*", (socket) => socket.close())
  const page = await context.newPage()
  page.setDefaultTimeout(5000)
  await page.setContent('<!doctype html><html><body><div id="root"></div></body></html>')
  if (fixtureCss) await page.addStyleTag({ content: fixtureCss })
  await page.evaluate((data) => {
    window.calls = []; window.savedCount = 0; window.currentConfig = data
    window.poolApi = async (method, args) => {
      if (method.endsWith("get_config")) return structuredClone(window.currentConfig)
      if (method.endsWith("save_config")) {
        window.currentConfig = { ...window.currentConfig, scope: args.scope, allocations: args.allocations, revision: "revision-A2" }
        return structuredClone(window.currentConfig)
      }
      throw new Error("Unexpected fixture method")
    }
  }, data)
  if (configure) await configure(page)
  await page.addScriptTag({ content: bundle })
  await page.evaluate(() => window.renderAllocation({ connection: "CONN-A", property: "PROP-A" }))
  return { page, close: () => context.close() }
}
const selector = (page) => page.getByLabel("Inventory scope", { exact: true })
const save = (page) => page.getByRole("button", { name: "Save room allocation", exact: true })
const room = (page, name) => page.getByRole("checkbox", { name: `Allocate room ${name}`, exact: true })
const calls = (page) => page.evaluate(() => window.calls)
const saves = async (page) => (await calls(page)).filter((entry) => entry.method.endsWith("save_config"))
async function explicit(page) { await selector(page).waitFor(); await selector(page).selectOption("Explicit Daily Rooms") }
async function check(name, fn) {
  const entry = { id: name, status: "running" }; report.cases.push(entry)
  try { entry.actual = await fn(); entry.status = "pass" }
  catch (error) { entry.status = "fail"; entry.error = String(error.stack || error) }
  writeFileSync(path.join(artifacts, "report.json"), JSON.stringify(report, null, 2))
}

try {
  await check("explicit-opt-in-and-payload", async () => {
    const f = await fixture(config({ api_key: "TEST_SECRET_MUST_NOT_RENDER", nested: { token: "TEST_SECRET_MUST_NOT_RENDER" } }))
    try {
      await explicit(f.page)
      assert.equal(await room(f.page, "DAILY-A").isChecked(), false)
      assert.equal(await room(f.page, "MONTHLY").isDisabled(), true)
      assert.equal(await room(f.page, "UNSPECIFIED").isDisabled(), true)
      assert.equal(await save(f.page).isDisabled(), true)
      assert.equal((await saves(f.page)).length, 0)
      await room(f.page, "DAILY-A").check(); await save(f.page).click()
      await f.page.getByText("Room allocation saved. Review the connection checks before enabling synchronization.", { exact: true }).waitFor()
      const [posted] = await saves(f.page)
      assert.deepEqual(Object.keys(posted.args).sort(), ["allocations", "connection", "expected_revision", "scope"])
      assert.deepEqual(posted.args.allocations, [{ room_type: "TYPE-A", room: "DAILY-A" }])
      assert.equal(posted.args.expected_revision, "revision-A1")
      assert(!JSON.stringify(posted).includes("TEST_SECRET"))
      assert(!(await f.page.locator("body").innerText()).includes("TEST_SECRET"))
      assert((await calls(f.page)).every((entry) => ["kamra.channel_room_pool_config.get_config", "kamra.channel_room_pool_config.save_config"].includes(entry.method)))
      await f.page.screenshot({ path: path.join(artifacts, "explicit-allocation.png"), fullPage: true })
      return "No auto-selection; Monthly/Unspecified disabled; four-field payload; no sync or secrets"
    } finally { await f.close() }
  })
  for (const [name, patch] of [
    ["no-management-capability", { can_manage: false }],
    ["read-only-capability", { editable: false }],
    ["blocked-reason-overrides-editable", { blocked_reasons: ["Connection is active"] }],
  ]) await check(name, async () => {
    const f = await fixture(config(patch))
    try {
      await selector(f.page).waitFor(); assert(await selector(f.page).isDisabled())
      if (patch.can_manage === false) assert.equal(await save(f.page).count(), 0)
      else assert(await save(f.page).isDisabled())
      assert.equal((await saves(f.page)).length, 0)
      return "Explicit server capability blocks editing; no role fallback or save"
    } finally { await f.close() }
  })
  for (const [name, patch] of [
    ["foreign-property-response", { property: "FOREIGN-PROPERTY" }],
    ["foreign-connection-response", { connection: "FOREIGN-CONNECTION" }],
    ["duplicate-candidate-identity", { candidates: [daily("DUPLICATE"), daily("DUPLICATE", "TYPE-B")] }],
  ]) await check(name, async () => {
    const f = await fixture(config(patch))
    try {
      await f.page.getByRole("alert").waitFor()
      assert.equal(await selector(f.page).count(), 0); assert.equal((await saves(f.page)).length, 0)
      return "Ambiguous or crossed response rejected before rendering editable data"
    } finally { await f.close() }
  })
  await check("invalid-saved-rows-remain-for-review", async () => {
    const f = await fixture(config({ scope: "Explicit Daily Rooms", allocations: [
      { room_type: "TYPE-A", room: "MONTHLY" }, { room_type: "TYPE-A", room: "MISSING-ROOM" },
      { room_type: "WRONG-TYPE", room: "DAILY-A" }, { room_type: "WRONG-TYPE", room: "DAILY-A" },
    ] }))
    try {
      await selector(f.page).waitFor(); await room(f.page, "DAILY-B").check()
      assert(await save(f.page).isDisabled())
      assert((await f.page.locator("body").innerText()).includes("MISSING-ROOM"))
      assert((await f.page.locator("body").innerText()).includes("A room is selected more than once"))
      assert.equal((await saves(f.page)).length, 0)
      while (await f.page.getByRole("button", { name: "Remove unavailable room", exact: true }).count())
        await f.page.getByRole("button", { name: "Remove unavailable room", exact: true }).first().click()
      assert.equal(await save(f.page).isDisabled(), false)
      return "Monthly/missing/type-mismatch/duplicate rows are preserved and block saving until explicitly repaired"
    } finally { await f.close() }
  })
  await check("conflict-keeps-draft-and-requires-reload", async () => {
    const f = await fixture(config(), async (page) => page.evaluate(() => {
      window.failSave = true
      window.poolApi = async (method, args) => {
        if (method.endsWith("get_config")) return structuredClone(window.currentConfig)
        if (window.failSave) throw Object.assign(new Error("TEST_SECRET_MUST_NOT_RENDER"), { status: 409 })
        return { ...window.currentConfig, scope: args.scope, allocations: args.allocations, revision: "after-save" }
      }
    }))
    try {
      await explicit(f.page); await room(f.page, "DAILY-A").check(); await save(f.page).click()
      await f.page.getByRole("alert").waitFor()
      assert(await room(f.page, "DAILY-A").isChecked()); assert(await save(f.page).isDisabled())
      assert(!(await f.page.locator("body").innerText()).includes("TEST_SECRET"))
      assert.equal((await saves(f.page)).length, 1)
      assert.equal((await calls(f.page)).filter((entry) => entry.method.endsWith("get_config")).length, 1)
      await f.page.evaluate(() => { window.currentConfig.revision = "reviewed-new-revision"; window.failSave = false })
      await f.page.getByRole("button", { name: "Reload and discard draft", exact: true }).click()
      await explicit(f.page); await room(f.page, "DAILY-B").check(); await save(f.page).click()
      await f.page.getByText("Room allocation saved. Review the connection checks before enabling synchronization.", { exact: true }).waitFor()
      assert.equal((await saves(f.page))[1].args.expected_revision, "reviewed-new-revision")
      return "No auto-retry or revision refresh; explicit reload and new review required; error secret not rendered"
    } finally { await f.close() }
  })
  await check("late-get-does-not-cross-connection", async () => {
    const a = config(), b = config({ connection: "CONN-B", property: "PROP-B", revision: "revision-B1", candidates: [daily("B-ONLY")] })
    const f = await fixture(a, async (page) => page.evaluate(({ a, b }) => {
      window.poolApi = async (method, args) => {
        if (method.endsWith("get_config") && args.connection === "CONN-A") return new Promise((resolve) => { window.resolveOldGet = () => resolve(a) })
        if (method.endsWith("get_config")) return b
        return { ...b, scope: args.scope, allocations: args.allocations, revision: "revision-B2" }
      }
    }, { a, b }))
    try {
      await f.page.waitForFunction(() => typeof window.resolveOldGet === "function")
      await f.page.evaluate(() => window.renderAllocation({ connection: "CONN-B", property: "PROP-B" }))
      await selector(f.page).waitFor(); await f.page.evaluate(() => window.resolveOldGet())
      await explicit(f.page); await room(f.page, "B-ONLY").check(); await save(f.page).click()
      await f.page.getByText("Room allocation saved. Review the connection checks before enabling synchronization.", { exact: true }).waitFor()
      const [posted] = await saves(f.page)
      assert.equal(posted.args.connection, "CONN-B"); assert.equal(posted.args.expected_revision, "revision-B1")
      assert.equal(await room(f.page, "DAILY-A").count(), 0)
      return "Old connection/property response ignored; only B can be selected and saved"
    } finally { await f.close() }
  })
  await check("late-save-cannot-mark-new-connection-saved", async () => {
    const a = config(), b = config({ connection: "CONN-B", property: "PROP-B", revision: "revision-B1", candidates: [daily("B-ONLY")] })
    const f = await fixture(a, async (page) => page.evaluate(({ a, b }) => {
      window.poolApi = async (method, args) => {
        if (method.endsWith("get_config")) return args.connection === "CONN-A" ? a : b
        return new Promise((resolve) => { window.resolveOldSave = () => resolve({ ...a, scope: args.scope, allocations: args.allocations, revision: "late-A2" }) })
      }
    }, { a, b }))
    try {
      await explicit(f.page); await room(f.page, "DAILY-A").check(); await save(f.page).click()
      await f.page.waitForFunction(() => typeof window.resolveOldSave === "function")
      await f.page.evaluate(() => window.renderAllocation({ connection: "CONN-B", property: "PROP-B" }))
      await f.page.waitForFunction(() => window.calls.some((entry) => entry.method.endsWith("get_config") && entry.args.connection === "CONN-B"))
      await selector(f.page).waitFor(); await f.page.evaluate(() => window.resolveOldSave())
      await explicit(f.page); await room(f.page, "B-ONLY").waitFor()
      assert.equal(await room(f.page, "DAILY-A").count(), 0)
      assert.equal(await f.page.getByText("Room allocation saved. Review the connection checks before enabling synchronization.", { exact: true }).count(), 0)
      assert.equal(await f.page.evaluate(() => window.savedCount), 0)
      return "Late A save neither overwrites B nor emits B success/callback"
    } finally { await f.close() }
  })
  await check("explicit-empty-and-legacy-return", async () => {
    const f = await fixture(config({ scope: "Explicit Daily Rooms", allocations: [{ room_type: "TYPE-A", room: "DAILY-A" }] }))
    try {
      await selector(f.page).waitFor(); await room(f.page, "DAILY-A").uncheck()
      assert(await save(f.page).isDisabled()); assert.equal((await saves(f.page)).length, 0)
      await selector(f.page).selectOption("Legacy Room Type"); await save(f.page).click()
      await f.page.getByText("Room allocation saved. Review the connection checks before enabling synchronization.", { exact: true }).waitFor()
      assert.deepEqual((await saves(f.page))[0].args.allocations, [])
      await explicit(f.page); assert.equal(await room(f.page, "DAILY-A").isChecked(), false)
      return "Empty Explicit never falls back silently; explicit Legacy save clears allocations and never auto-selects on return"
    } finally { await f.close() }
  })
} finally {
  await browser.close()
  writeFileSync(path.join(artifacts, "report.json"), JSON.stringify(report, null, 2))
}
const failed = report.cases.filter((entry) => entry.status !== "pass")
console.log(JSON.stringify({ total: report.cases.length, passed: report.cases.length - failed.length, failed, artifacts, network_requests: report.blocked_network.length }, null, 2))
if (failed.length) process.exitCode = 1
