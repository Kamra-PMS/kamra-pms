#!/usr/bin/env node
/** Actual built SPA, menu and /tm30 route; all API responses are synthetic.
 * No live URL, login, government session or external connection is permitted.
 */
import assert from "node:assert/strict"
import { createServer } from "node:http"
import { readFileSync, existsSync, mkdirSync, writeFileSync } from "node:fs"
import path from "node:path"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"

const root = fileURLToPath(new URL("../../kamra/public/frontend/", import.meta.url))
const output = fileURLToPath(new URL("../../qa-evidence/tm30/", import.meta.url))
mkdirSync(output, { recursive: true })
const seen = [], errors = [], unexpected = [], blockedFonts = []
let checks = 0, browser
const check = (value, message) => { assert.ok(value, message); checks++ }
const server = createServer((req, res) => {
  const name = new URL(req.url, "http://127.0.0.1").pathname
  if (name.startsWith("/api/")) { res.writeHead(502); res.end("Unintercepted API"); return }
  const target = path.resolve(root, name.startsWith("/assets/kamra/frontend/") ? name.slice(23) : "index.html")
  if (!target.startsWith(root) || !existsSync(target)) { res.writeHead(404); res.end(); return }
  const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png" }
  res.writeHead(200, { "Content-Type": types[path.extname(target)] || "application/octet-stream", "Cache-Control": "no-store" })
  res.end(readFileSync(target))
})
await new Promise(resolve => server.listen(0, "127.0.0.1", resolve))
const origin = `http://127.0.0.1:${server.address().port}`
let canReview = true, sensitive = true, deny = false, slowDetail = false, releaseDetail
const baseRow = { key: "synthetic-key", reservation: "SYNTHETIC-STAY", person_key: "primary", name: "••••", passport: "••••1234", nationality: "French", nationality_state: "foreign", room: "SYNTHETIC-101", arrived_at: "2026-11-28T10:00:00+07:00", issues: [], review_only: true }
const fixtures = {
  "kamra.api.my_properties": [{ name: "SYNTH-A", property_name: "Synthetic Hotel A" }, { name: "SYNTH-B", property_name: "Synthetic Hotel B" }],
  "kamra.api.enabled_modules": [],
  "kamra.languages.enabled_ui_languages": { enabled: ["en", "th"] },
  "kamra.api.property_locale": { currency: "THB", currency_symbol: "฿", locale: "en-GB", tax_rates: [7], id_types: ["Passport"], id_type_hints: {}, payment_modes: ["Cash"], instant_payment_modes: [], outlet_payment_modes: ["Cash"], default_nationality: "Thai", adult_age: 18, integrations: {} },
  "kamra.api.cashier_pin_status": { required: false, unlocked: true },
  "kamra.notifications.bell": { modules: [], unread: 0, items: [] },
  "kamra.public_api.site_info": { demo_mode: false, version: "synthetic-test", brand_name: "Synthetic Hotel", brand_logo: null },
  "kamra.onboarding.setup_checklist": { percent: 100, done: 1, total: 1 },
  "kamra.apps.my_apps": [],
  "kamra.assistant.assistant_status": { enabled: false },
  "kamra.api.guests_with_stats": [],
}

async function contextFor(lang) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, serviceWorkers: "block" })
  await context.addInitScript(lang => {
    localStorage.setItem("kamra-lang", lang)
    localStorage.setItem("kamra_property", "SYNTH-A")
    window.csrf_token = "SYNTHETIC-CSRF"
    window.kamra_site = "synthetic.localhost"
  }, lang)
  await context.routeWebSocket("**/*", socket => socket.close())
  await context.route("**/*", async route => {
    const request = route.request(), url = new URL(request.url())
    // The existing shell requests web fonts. Fulfil locally; never contact Google.
    if (url.origin === "https://fonts.googleapis.com" || url.origin === "https://fonts.gstatic.com") {
      blockedFonts.push(url.origin)
      return route.fulfill({ contentType: "text/css", body: "" })
    }
    if (url.origin !== origin) { unexpected.push(url.origin); return route.abort() }
    if (url.pathname.startsWith("/socket.io")) return route.abort()
    if (!url.pathname.startsWith("/api/")) return route.continue()
    const method = url.pathname.split("/").at(-1)
    const params = request.postDataJSON() || {}
    seen.push({ method, params })
    const send = message => route.fulfill({ contentType: "application/json", headers: { "Cache-Control": "no-store" }, body: JSON.stringify({ message }) })
    if (method === "kamra.api.whoami") return send({ user: "fixture@example.invalid", full_name: "Synthetic Reviewer", roles: ["Front Desk"], can: { Property: ["app_front_desk"], Guest: canReview ? ["handle_guests", ...(sensitive ? ["verify_id"] : [])] : [], Reservation: ["view_stays"] } })
    if (method === "kamra.tm30.get_review") {
      if (deny) return route.fulfill({ status: 403, contentType: "application/json", body: JSON.stringify({ exception: "PermissionError: tm30_property_denied" }) })
      return send({ property: params.property, start_date: params.start_date, end_date: params.end_date, timezone: "Asia/Bangkok", can_view_sensitive: sensitive,
        export_gate: { allowed: false, code: "official_format_unverified", review_only: true },
        rows: [baseRow, { ...baseRow, key: "unknown", nationality: "", nationality_state: "unknown", passport: "", issues: ["nationality_unknown", "passport_missing_or_redacted"] },
          { ...baseRow, key: "discarded", name: "", nationality: "", passport: "", nationality_state: "unknown", issues: ["privacy_unavailable"] }] })
    }
    if (method === "kamra.tm30.get_person") {
      if (slowDetail) await new Promise(resolve => { releaseDetail = resolve })
      return send({ ...baseRow, name: "SYNTHETIC FULL NAME", passport: "SYNTHETIC1234" })
    }
    if (method === "kamra.tm30.export_excel") return route.fulfill({ status: 200, contentType: "application/octet-stream", headers: { "Cache-Control": "no-store" }, body: "SYNTHETIC-XLSX" })
    if (method in fixtures) return send(fixtures[method])
    unexpected.push(method)
    return route.fulfill({ status: 501, body: JSON.stringify({ exception: "Unexpected synthetic API" }) })
  })
  return context
}

try {
  browser = await chromium.launch({ executablePath: process.env.TM30_CHROMIUM || undefined, headless: true })
  for (const lang of ["en", "th"]) {
    canReview = true; sensitive = true; deny = false
    const context = await contextFor(lang), page = await context.newPage()
    page.on("pageerror", e => errors.push(e.message))
    const th = lang === "th", label = th ? "ตรวจทาน ตม.30" : "TM30 review"
    await page.goto(origin + "/guests")
    await page.getByRole("link", { name: label, exact: true }).click()
    await page.getByRole("heading", { name: label, exact: true }).waitFor()
    check(new URL(page.url()).pathname === "/tm30", "Actual sidebar opens the registered route")
    const exportButton = page.getByRole("button", { name: th ? "ส่งออกไฟล์ Excel ตม.30" : "Export TM30 Excel", exact: true })
    check(!(await exportButton.isDisabled()), "Excel export is enabled for the review range")
    const exported = page.waitForResponse(r => r.url().includes("/api/method/kamra.tm30.export_excel"))
    await exportButton.click()
    check((await exported).ok(), "Excel export responds with a file")
    check(seen.some(r => r.method === "kamra.tm30.export_excel" && r.params.property === "SYNTH-A"), "Excel export uses the selected property")
    const show = page.getByRole("button", { name: th ? "แสดงรายการตรวจทาน" : "Show review", exact: true })
    await show.click()
    await page.getByText("SYNTHETIC-101", { exact: false }).first().waitFor()
    check(!(await page.textContent("body")).includes("SYNTHETIC FULL NAME"), "List never contains full name")
    check(!(await page.textContent("body")).includes("SYNTHETIC1234"), "List never contains full passport")
    check(await page.getByText(th ? /ยังระบุสัญชาติไม่ได้/ : /Nationality is unknown:/).count() === 1, "Unknown nationality is explicit")
    check(await page.getByText(th ? /ข้อมูลของการพักนี้ถูกลบ/ : /This stay's details are unavailable/).count() === 1, "Privacy unavailable state")
    const reveal = page.getByRole("button", { name: th ? "ตรวจข้อมูลเฉพาะราย" : "Review this guest", exact: true }).first()
    await reveal.click()
    await page.getByText("SYNTHETIC FULL NAME", { exact: true }).waitFor()
    check(await page.locator("#tm30-detail-title").evaluate(e => e === document.activeElement), "Sensitive heading gets focus")
    const storage = await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))
    check(!storage.includes("SYNTHETIC1234") && !storage.includes("SYNTHETIC FULL NAME"), "No sensitive browser storage")
    await page.getByRole("button", { name: th ? "ซ่อนข้อมูลเฉพาะราย" : "Hide individual details", exact: true }).click()
    check(await reveal.evaluate(e => e === document.activeElement), "Close restores focus")
    await page.screenshot({ path: path.join(output, `${lang}-desktop.png`), fullPage: true })
    slowDetail = true
    await reveal.click()
    await page.waitForFunction(() => document.querySelector('main[aria-busy="true"]'))
    for (let i = 0; i < 50 && !releaseDetail; i++) await new Promise(r => setTimeout(r, 20))
    check(!!releaseDetail, "Synthetic detail request is pending")
    await page.locator("header select").filter({ has: page.locator('option[value="SYNTH-B"]') }).selectOption("SYNTH-B")
    releaseDetail(); releaseDetail = undefined; slowDetail = false
    await page.waitForTimeout(100)
    check(!(await page.textContent("body")).includes("SYNTHETIC FULL NAME"), "Stale response cannot cross properties")
    check(await page.locator("article").count() === 0, "Switching property clears previous rows")
    sensitive = false
    await show.click()
    await page.locator("article").first().waitFor()
    check(await page.getByRole("button", { name: th ? "ตรวจข้อมูลเฉพาะราย" : "Review this guest", exact: true }).count() === 0, "Sensitive permission hides reveal actions")
    await page.getByLabel(th ? "วันเข้าพัก ตั้งแต่" : "Arrival date from", { exact: true }).fill("2026-11-27")
    check(await page.locator("article").count() === 0, "Date edits clear previous review")
    await show.click(); await page.locator("article").first().waitFor()
    await page.setViewportSize({ width: 390, height: 844 })
    check(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "Mobile has no horizontal overflow")
    await page.screenshot({ path: path.join(output, `${lang}-mobile.png`), fullPage: true })
    deny = true
    await show.click()
    await page.getByRole("alert").filter({ hasText: th ? /ไม่มีสิทธิ์ตรวจทานข้อมูลผู้พัก/ : /permission to review guests/ }).waitFor()
    check(await page.locator("article").count() === 0, "Denied refresh clears stale rows")
    await context.close()
  }
  deny = false; canReview = false
  const context = await contextFor("en"), page = await context.newPage()
  await page.goto(origin + "/tm30")
  await page.getByRole("alert").filter({ hasText: "You do not have permission to review guests." }).waitFor()
  check(await page.getByRole("link", { name: "TM30 review", exact: true }).count() === 0, "No unauthorized navigation item")
  check(!seen.some(r => r.method === "kamra.tm30.export_official"), "No government export called")
  check(errors.length === 0, `No browser errors: ${errors}`)
  check(unexpected.length === 0, `No unexpected API or external requests: ${unexpected}`)
  await context.close()
  writeFileSync(path.join(output, "result.json"), JSON.stringify({ checks, errors, unexpected, blockedFonts, scope: "Built SPA with synthetic intercepted API only", methods: [...new Set(seen.map(r => r.method))] }, null, 2))
  console.log(`TM30 built SPA: ${checks} assertions passed; Thai/English desktop/mobile and privacy gates. ${output}`)
} finally {
  if (browser) await browser.close()
  await new Promise(resolve => server.close(resolve))
}
