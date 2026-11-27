#!/usr/bin/env node
/** Real SPA Appearance entry; authentication and APIs use synthetic fixtures.
 * Run: node scripts/theme-ui-check.mjs
 * After npm run build: THEME_UI_BUILT=1 node scripts/theme-ui-check.mjs
 * After automatic DEV release: THEME_UI_DEPLOYED=https://travigo-pms-dev.travigo.tech node scripts/theme-ui-check.mjs
 * Optional THEME_UI_ARTIFACTS saves test-data screenshots and diagnostics.
 * Deployed mode reads only DEV documents/assets. No existing authenticated
 * session, native Desk preference or real preference API is touched.
 */
import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { createServer } from "node:http"
import { existsSync, readFileSync, mkdirSync, writeFileSync } from "node:fs"
import path from "node:path"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"

const frontend = fileURLToPath(new URL("..", import.meta.url))
const built = process.env.THEME_UI_BUILT === "1"
const deployed = process.env.THEME_UI_DEPLOYED || ""
if (deployed && !/^https:\/\/travigo-pms-dev\.travigo\.tech\/?$/.test(deployed)) throw new Error("Deployed mode permits only the exact authorized HTTPS DEV host")
if (deployed && built) throw new Error("Choose built output or deployed DEV, not both")
const variant = deployed ? "deployed" : built ? "built" : "vite"
const outputRoot = path.resolve(frontend, "../kamra/public/frontend")
const origin = deployed ? "https://travigo-pms-dev.travigo.tech" : `http://127.0.0.1:${Number(process.env.THEME_UI_PORT || (built ? 4199 : 4198))}`
const artifactRoot = process.env.THEME_UI_ARTIFACTS ? path.resolve(process.env.THEME_UI_ARTIFACTS) : null
const diagnostics = { mode: variant, pageErrors: [], unexpectedApi: [], unexpectedWrites: [], apiMethods: [], blockedExternal: [], states: [] }
let assertions = 0, browser, vite, server, page, serverOutput = ""
const eq = (actual, expected, note) => { assert.deepEqual(actual, expected, note); assertions++ }
const ok = (value, note) => { assert.ok(value, note); assertions++ }
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const themeSelect = () => page.getByText("Theme", { exact: true }).locator("..").locator("select")
const chromeHeader = () => page.locator("header.pms-chrome")
const desktopSidebar = () => page.locator("aside.pms-chrome").first()
const accountButton = () => page.getByRole("button", { name: "Account menu", exact: true })
const expectedDark = (mode, os) => mode === "dark" || (mode === "system" && os === "dark")
const general = { id: "general", title: "Property", description: "Synthetic property settings", group: "organisation", toggle: false, enabled: true, editors: [], can_edit: true, related: [], sections: [], values: { country: "Thailand" } }
const fixtures = {
  "kamra.api.whoami": { user: "theme.fixture@example.invalid", full_name: "Theme Fixture", roles: ["Hotel Admin", "System Manager"] },
  "kamra.api.my_properties": [{ name: "SYNTH-THEME-A", property_name: "Theme Test Hotel", city: "Fixture" }, { name: "SYNTH-THEME-B", property_name: "Second Test Hotel", city: "Fixture" }],
  "kamra.api.enabled_modules": [],
  "kamra.languages.enabled_ui_languages": { enabled: ["en", "th"] },
  "kamra.api.property_locale": { currency: "THB", currency_symbol: "THB ", locale: "en-GB", tax_label: "Tax", tax_id_label: "Tax ID", tax_rates: [7], id_types: [], id_type_hints: {}, payment_modes: ["Cash"], instant_payment_modes: [], outlet_payment_modes: ["Cash"], default_nationality: "Thailand", adult_age: 18, minor_ids: "foreign", integrations: { payment_gateways: [], tax_return: false, verify_tax_id: false, verify_guest_id: false } },
  "kamra.api.cashier_pin_status": { required: false, has_pin: false, must_reset: false, locked: false, unlocked: true },
  "kamra.notifications.bell": { modules: ["front-desk"], unread: 1, items: [{ name: "SYNTH-NOTIFICATION-1", module: "front-desk", subject: "Synthetic booking update", route: null, age: -60 }] },
  "kamra.public_api.site_info": { demo_mode: false, version: "test", brand_name: "Theme Test Hotel", brand_logo: null },
  "kamra.onboarding.setup_checklist": { percent: 100, done: 1, total: 1 },
  "kamra.apps.my_apps": [],
  "kamra.assistant.assistant_status": { enabled: false },
  "kamra.settings.settings_schema": { modules: [general], enabled_modules: [], is_admin: true, is_it_admin: true },
  "kamra.api.localization_countries": [{ country: "Thailand" }],
}

async function startServer() {
  if (deployed) return
  if (built) {
    ok(existsSync(path.join(outputRoot, "index.html")), "built mode requires the actual generated index")
    server = createServer((request, response) => {
      const pathname = decodeURIComponent(new URL(request.url, origin).pathname)
      if (pathname.startsWith("/api/") || pathname.startsWith("/socket.io")) {
        response.writeHead(502); response.end("Fixture interception was bypassed"); return
      }
      const prefix = "/assets/kamra/frontend/"
      const relative = pathname.startsWith(prefix) ? pathname.slice(prefix.length) : "index.html"
      const target = path.resolve(outputRoot, relative)
      if (!target.startsWith(outputRoot + path.sep) || !existsSync(target)) { response.writeHead(404); response.end(); return }
      const mime = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" }[path.extname(target)] || "application/octet-stream"
      response.writeHead(200, { "Content-Type": mime, "Cache-Control": "no-store" }); response.end(readFileSync(target))
    })
    await new Promise((resolve, reject) => { server.once("error", reject); server.listen(Number(new URL(origin).port), "127.0.0.1", resolve) })
  } else {
    vite = spawn(process.execPath, [fileURLToPath(new URL("../node_modules/vite/bin/vite.js", import.meta.url)), "--host", "127.0.0.1", "--port", new URL(origin).port, "--strictPort"], { cwd: frontend, stdio: ["ignore", "pipe", "pipe"] })
    vite.stdout.on("data", (data) => { serverOutput += data.toString() })
    vite.stderr.on("data", (data) => { serverOutput += data.toString() })
    for (let attempt = 0; attempt < 100; attempt++) {
      if (vite.exitCode !== null) throw new Error(`Vite exited: ${serverOutput.slice(-1500)}`)
      try { if ((await fetch(origin)).ok) return } catch { /* starting */ }
      if (attempt === 99) throw new Error(`Vite startup timed out: ${serverOutput.slice(-1500)}`)
      await pause(100)
    }
  }
}

async function fixtureContext(os) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, colorScheme: os, serviceWorkers: "block" })
  await context.addInitScript(() => {
    if (!localStorage.getItem("kamra-lang")) localStorage.setItem("kamra-lang", "en")
    if (!localStorage.getItem("kamra_property")) localStorage.setItem("kamra_property", "SYNTH-THEME-A")
    // A native Desk boot preference must not replace this SPA's browser preference.
    window.frappe = { boot: { desk_theme: "Hybrid" } }
    window.kamra_site = "synthetic-theme.localhost"
    window.csrf_token = "synthetic-theme-csrf"
    // Deliberately never seed/reset kamra-theme: reload must read the UI's saved value.
  })
  if (typeof context.routeWebSocket === "function") await context.routeWebSocket("**/*", (socket) => socket.close())
  await context.route("**/*", async (route) => {
    const request = route.request(), url = new URL(request.url())
    if (url.origin !== origin) { diagnostics.blockedExternal.push(url.href); return route.abort() }
    if (url.pathname.startsWith("/socket.io")) return route.abort()
    if (!url.pathname.startsWith("/api/")) {
      if (!["GET", "HEAD"].includes(request.method())) { diagnostics.unexpectedWrites.push({ url: url.href, verb: request.method() }); return route.abort() }
      return route.continue()
    }
    const method = decodeURIComponent(url.pathname.split("/").at(-1))
    diagnostics.apiMethods.push(method)
    if (!(method in fixtures)) { diagnostics.unexpectedApi.push({ method, verb: request.method() }); return route.fulfill({ status: 501, contentType: "application/json", body: JSON.stringify({ exception: `Unmocked theme test API: ${method}` }) }) }
    return route.fulfill({ contentType: "application/json", body: JSON.stringify({ message: fixtures[method] }) })
  })
  return context
}

async function appearance() {
  await page.goto(`${origin}/settings/appearance`)
  await themeSelect().waitFor()
  await chromeHeader().waitFor()
}
async function storage() { return page.evaluate(() => localStorage.getItem("kamra-theme")) }
async function select(mode) { await themeSelect().selectOption(mode); await page.waitForFunction((value) => localStorage.getItem("kamra-theme") === value, mode) }
async function reload() { await page.reload(); await themeSelect().waitFor() }

async function colors(locator) {
  return locator.evaluate((element) => {
    const canvas = document.createElement("canvas"); canvas.width = canvas.height = 1
    const ctx = canvas.getContext("2d", { willReadFrequently: true })
    const rgba = (value) => { ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = value; ctx.fillRect(0, 0, 1, 1); const d = ctx.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255] }
    const over = (a, b) => [0, 1, 2].map((i) => a[i] * a[3] + b[i] * (1 - a[3])).concat(1)
    const chain = []; for (let node = element; node; node = node.parentElement) chain.push(rgba(getComputedStyle(node).backgroundColor))
    let background = [255, 255, 255, 1]; for (const value of chain.reverse()) background = over(value, background)
    const style = getComputedStyle(element)
    return { background, foreground: over(rgba(style.color), background), outline: style.outlineStyle, outlineWidth: style.outlineWidth, outlineColor: rgba(style.outlineColor), stroke: style.stroke }
  })
}
const luminance = (color) => color.slice(0, 3).map((x) => x / 255).map((x) => x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4).reduce((sum, x, i) => sum + x * [0.2126, 0.7152, 0.0722][i], 0)
const ratio = (a, b) => (Math.max(luminance(a), luminance(b)) + 0.05) / (Math.min(luminance(a), luminance(b)) + 0.05)
async function contrast(locator, note) { const value = await colors(locator); ok(ratio(value.foreground, value.background) >= 4.5, `${note}: contrast ${ratio(value.foreground, value.background).toFixed(2)}`); return value }

async function resolved(mode, os, { stored = mode, mobile = false } = {}) {
  const dark = expectedDark(mode, os), chromeDark = dark || mode === "hybrid"
  await page.waitForFunction((expect) => document.documentElement.classList.contains("dark") === expect, dark)
  eq(await themeSelect().inputValue(), mode, `actual Appearance selection: ${mode}/${os}`)
  eq(await storage(), stored, `browser preference: ${mode}/${os}`)
  const main = await colors(page.locator("main").first()), header = await colors(chromeHeader())
  ok(dark ? luminance(main.background) < 0.1 : luminance(main.background) > 0.75, `central content palette: ${mode}/${os}`)
  ok(chromeDark ? luminance(header.background) < 0.1 : luminance(header.background) > 0.75, `top header palette: ${mode}/${os}`)
  if (!mobile) {
    const side = await colors(desktopSidebar())
    ok(chromeDark ? luminance(side.background) < 0.1 : luminance(side.background) > 0.75, `desktop sidebar palette: ${mode}/${os}`)
  }
  eq(await page.evaluate(() => window.frappe.boot.desk_theme), "Hybrid", "native Desk preference remains independent")
  diagnostics.states.push({ mode, os, mobile, main: main.background.slice(0, 3), header: header.background.slice(0, 3) })
}

async function accountToggle(expectedLabel) {
  if ((await accountButton().getAttribute("aria-expanded")) !== "true") await accountButton().click()
  const item = page.getByRole("menuitem", { name: expectedLabel, exact: false })
  await item.waitFor(); await item.click()
}
async function closeAccount() { if ((await accountButton().getAttribute("aria-expanded")) === "true") await accountButton().click() }

try {
  await startServer()
  browser = await chromium.launch({ ...(process.env.THEME_UI_CHROMIUM ? { executablePath: process.env.THEME_UI_CHROMIUM } : {}), headless: true, args: ["--no-sandbox", "--disable-dev-shm-usage"] })
  diagnostics.browser = browser.version()
  for (const os of ["light", "dark"]) {
    const context = await fixtureContext(os)
    page = await context.newPage()
    page.on("pageerror", (error) => diagnostics.pageErrors.push(error.message))
    await appearance()
    eq(await themeSelect().locator("option").evaluateAll((options) => options.map((option) => option.value)), ["light", "dark", "system", "hybrid"], "actual dropdown retains existing options and adds Hybrid")
    await resolved("light", os, { stored: null })
    for (const mode of ["hybrid", "dark", "light", "system"]) {
      await select(mode); await resolved(mode, os)
      await reload(); await resolved(mode, os) // catches dropdown-only Hybrid with the old rejecting validator
      const other = os === "dark" ? "light" : "dark"
      await page.emulateMedia({ colorScheme: other }); await resolved(mode, other)
      await page.emulateMedia({ colorScheme: os }); await resolved(mode, os)
    }
    await select("hybrid")
    // Nested settings rails/headings must retain the content's light palette.
    await contrast(page.locator("main h2").first(), "nested settings heading remains readable")
    ok(luminance((await colors(page.locator("main aside").first())).background) > 0.75, "nested settings sidebar stays light")
    await contrast(accountButton(), "Hybrid account button")
    await contrast(chromeHeader().getByRole("combobox", { name: "Property", exact: true }), "Hybrid property select")
    await desktopSidebar().getByRole("link", { name: "Settings", exact: true }).click()
    await page.waitForURL("**/settings/general")
    const active = desktopSidebar().getByRole("link", { name: "Settings", exact: true })
    await page.waitForFunction(() => document.querySelector('aside.pms-chrome a[href="/settings/general"]')?.getAttribute("aria-current") === "page")
    eq(await active.getAttribute("aria-current"), "page", "actual active sidebar state")
    await contrast(active, "Hybrid active navigation")
    const hover = desktopSidebar().getByRole("link", { name: "System Health", exact: true })
    await hover.hover(); await contrast(hover, "Hybrid hover navigation")
    await hover.focus(); await page.keyboard.press("Tab"); await page.keyboard.press("Shift+Tab")
    const focused = await colors(hover)
    ok(focused.outline !== "none" && parseFloat(focused.outlineWidth) >= 2, "Hybrid keyboard focus outline is visible")
    ok(ratio(focused.outlineColor, focused.background) >= 3, "Hybrid focus outline contrast")
    await appearance()
    await accountToggle("Switch to dark mode")
    await resolved("dark", os) // account menu -> mounted Appearance select sync
    await accountToggle("Switch to light mode")
    await resolved("light", os)
    await closeAccount(); await select("dark")
    await accountToggle("Switch to light mode") // Appearance -> account menu must use the current resolved mode
    await resolved("light", os)
    await closeAccount(); await select("system")
    await page.emulateMedia({ colorScheme: "dark" })
    if ((await accountButton().getAttribute("aria-expanded")) !== "true") await accountButton().click()
    await page.getByRole("menuitem", { name: "Switch to light mode", exact: false }).waitFor()
    await page.emulateMedia({ colorScheme: "light" })
    await page.getByRole("menuitem", { name: "Switch to dark mode", exact: false }).waitFor()
    await accountToggle("Switch to dark mode"); await resolved("dark", "light")
    await closeAccount(); await page.emulateMedia({ colorScheme: os }); await select("hybrid")
    if (artifactRoot && os === "light") { mkdirSync(artifactRoot, { recursive: true }); await page.screenshot({ path: path.join(artifactRoot, `hybrid-desktop-${variant}.png`), fullPage: true }) }
    await page.setViewportSize({ width: 390, height: 844 })
    for (const mode of ["hybrid", "light", "dark", "system"]) {
      await select(mode); await reload(); await resolved(mode, os, { mobile: true })
      await page.getByRole("button", { name: "Open menu", exact: true }).click()
      const dialog = page.getByRole("dialog", { name: "Navigation", exact: true })
      await dialog.waitFor()
      const drawer = dialog.locator("aside.pms-chrome")
      await drawer.evaluate(async (element) => { await Promise.all(element.getAnimations({ subtree: true }).map((animation) => animation.finished.catch(() => undefined))) })
      const dc = await colors(drawer)
      const shouldBeDark = expectedDark(mode, os) || mode === "hybrid"
      ok(shouldBeDark ? luminance(dc.background) < 0.1 : luminance(dc.background) > 0.75, `responsive drawer palette: ${mode}/${os}`)
      if (mode === "hybrid") {
        await contrast(drawer.getByRole("link", { name: "Settings", exact: true }), "Hybrid drawer navigation")
        await contrast(dialog.getByRole("button", { name: "Close", exact: true }), "Hybrid drawer close icon")
        if (artifactRoot && os === "light") await page.screenshot({ path: path.join(artifactRoot, `hybrid-mobile-${variant}.png`), fullPage: false })
      }
      await dialog.getByRole("button", { name: "Close", exact: true }).click(); await dialog.waitFor({ state: "detached" })
      await page.getByRole("button", { name: "Open menu", exact: true }).click(); await page.keyboard.press("Escape"); await dialog.waitFor({ state: "detached" })
      assertions++
    }
    await page.setViewportSize({ width: 1440, height: 1000 })
    // Preserve the existing fallback for an unknown stored value as well as no value.
    await page.evaluate(() => localStorage.setItem("kamra-theme", "unrecognized-legacy-value")); await reload()
    eq(await themeSelect().inputValue(), "light", "unknown stored mode keeps the existing Light fallback")
    eq(await storage(), "unrecognized-legacy-value", "boot does not rewrite unknown stored preferences")
    await context.close()
  }
  eq(diagnostics.unexpectedApi, [], "all API calls stay inside the declared synthetic fixture boundary")
  eq(diagnostics.pageErrors, [], "no uncaught application errors")
  eq(diagnostics.unexpectedWrites, [], "no non-API network writes leave isolated fixtures")
  console.log(`theme-ui-check (${deployed ? "deployed DEV assets, auth/API mocked" : built ? "built output" : "real Vite entry"}): ${assertions} assertions passed; actual Appearance selection/reload, original Light fallback, all modes/OS changes, scoped desktop/mobile chrome, contrast/focus and account synchronization; synthetic HTTP only`)
  if (artifactRoot) writeFileSync(path.join(artifactRoot, `theme-ui-${variant}.json`), JSON.stringify({ assertions, ...diagnostics }, null, 2))
} catch (error) {
  const body = page ? await page.locator("body").innerText().catch(() => "Page unavailable") : "Browser unavailable"
  console.error("theme-ui-check failure:", JSON.stringify({ ...diagnostics, apiMethods: [...new Set(diagnostics.apiMethods)], states: diagnostics.states.slice(-6), url: page?.url(), body: body.slice(0, 5000), server: serverOutput.slice(-2000) }, null, 2))
  throw error
} finally {
  if (browser) await browser.close()
  if (vite) vite.kill("SIGTERM")
  if (server) await new Promise((resolve) => server.close(resolve))
}
