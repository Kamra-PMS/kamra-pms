#!/usr/bin/env node
/** Compare font-family/loading with exact pre-PR59 dba23f through the real AppShell.
 * Set PMS_FONT_MARK_BASELINE to that worktree's frontend, then run this script.
 * PMS_FONT_MARK_BUILT=1 serves existing generated output; it never builds.
 * PMS_FONT_MARK_ARTIFACTS overrides the Git-dir artifact directory.
 * PMS_FONT_MARK_REQUIRE_WEBFONT=1 requires the actual Google webfont to load.
 * All API responses are synthetic reads. Only the unchanged Google font CSS and
 * Noto Sans Thai font binaries may use external read-only HTTP, cached once so
 * baseline and candidate render the same bytes. Sizes/weights are not compared.
 */
import assert from "node:assert/strict"
import { spawn, execFileSync } from "node:child_process"
import { createServer } from "node:http"
import { existsSync, readFileSync, mkdirSync, writeFileSync } from "node:fs"
import { createHash } from "node:crypto"
import path from "node:path"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"

const frontend = fileURLToPath(new URL("..", import.meta.url))
assert.ok(process.env.PMS_FONT_MARK_BASELINE, "Set PMS_FONT_MARK_BASELINE to the unchanged dba23f frontend")
const baselineFrontend = path.resolve(process.env.PMS_FONT_MARK_BASELINE)
const baselineHead = execFileSync("git", ["rev-parse", "HEAD"], { cwd: baselineFrontend, encoding: "utf8" }).trim()
assert.equal(baselineHead, "dba23f8d3e536fc51fb832512fba7f85276d3e04", "Use the exact pre-PR59 baseline")
assert.equal(execFileSync("git", ["diff", "--name-only", "HEAD", "--", ".", "../frontend/index.html"], { cwd: baselineFrontend, encoding: "utf8" }).trim(), "", "Baseline frontend must remain unchanged")
const built = process.env.PMS_FONT_MARK_BUILT === "1"
const variant = built ? "built" : "source"
const gitDir = execFileSync("git", ["rev-parse", "--absolute-git-dir"], { cwd: frontend, encoding: "utf8" }).trim()
const artifacts = path.resolve(process.env.PMS_FONT_MARK_ARTIFACTS || path.join(gitDir, "pms-font-mark-artifacts"))
const targets = [
  { label: "pre59", frontend: baselineFrontend, port: 4230, built: false },
  { label: variant, frontend, port: built ? 4232 : 4231, built },
]
const FONT_URL = "https://fonts.googleapis.com/css2?family=Noto+Sans+Thai:wght@300;400;500;600;700&display=swap"
const DATE = "2031-03-12"
const shift = (date, n) => new Date(Date.parse(date + "T00:00:00Z") + n * 86400000).toISOString().slice(0, 10)
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const sha256 = (data) => createHash("sha256").update(data).digest("hex")
let assertions = 0, browser, page, activeServer, activeTarget
const diagnostics = { variant, baselineHead, errors: [], unexpectedApi: [], unexpectedMutations: [], blockedExternal: [], methods: [], fontResponses: {}, fontFailures: [], samples: {}, marks: [], screenshots: [], limitations: [] }
const ok = (value, note) => { assert.ok(value, note); assertions++ }
const eq = (actual, expected, note) => { assert.deepEqual(actual, expected, note); assertions++ }
const thai = JSON.parse(readFileSync(path.join(frontend, "src/i18n/locales/th.json"), "utf8"))
const tr = (key, lang) => lang === "th" ? thai[key] || key : key
// Same synthetic AppShell/reservation fixtures as pms-design-check.mjs.
const reservation = (n, guest, status, room, source = "Direct") => ({
  name: "SYNTH-RES-" + n, guest_name: guest, guest: "SYNTH-GUEST-" + n,
  room_type: "SYNTH-DELUXE", room, status, source, channel: source === "OTA" ? "Agoda" : null,
  check_in_date: DATE, check_out_date: shift(DATE, 3), nights: 3, adults: 2, children: 0,
  special_requests: "Synthetic quiet room request", precheckin_status: "Not Started", eta: "14:30",
  precheckin_token: null, booked_by_name: null, booked_by_phone: null, booker_relation: null,
  contact_preference: "Guest", company: null, paid_total: 3000, balance_due: 1500,
  amount_after_tax: 4500, advance_paid: 3000, booking_type: "Individual", modified: DATE + " 08:00:00",
})
const stays = [
  reservation("1001", "Emma Rivers", "Confirmed", "SYNTH-ROOM-101"),
  reservation("1002", "Arun Design", "Checked In", "SYNTH-ROOM-102", "OTA"),
  { ...reservation("1003", "Mali Fixture", "Checked In", "SYNTH-ROOM-201"), check_in_date: shift(DATE, -2), check_out_date: DATE },
  { ...reservation("1004", "Jonah Sample", "Requested", null), paid_total: 0, balance_due: 4500 },
]
const rooms = Array.from({ length: 8 }, (_, i) => ({
  name: "SYNTH-ROOM-" + [101, 102, 103, 104, 201, 202, 203, 204][i],
  room_number: String([101, 102, 103, 104, 201, 202, 203, 204][i]),
  room_type: i < 4 ? "SYNTH-DELUXE" : "SYNTH-SUITE", room_type_name: i < 4 ? "Deluxe" : "Suite",
  floor: i < 4 ? "Floor 1" : "Floor 2",
  housekeeping_status: ["Clean", "Inspected", "Dirty", "Clean", "Inspected", "Dirty", "Out of Order", "Inspected"][i],
  occupancy_status: [1, 4].includes(i) ? "Occupied" : "Vacant",
  block: i === 6 ? { name: "SYNTH-BLOCK-1", reason: "Maintenance", from_date: DATE, to_date: shift(DATE, 2), note: "Fixture maintenance" } : null,
}))
const board = {
  date: DATE, rooms: rooms.map((r) => ({ ...r,
    stay: r.name === stays[1].room || r.name === stays[2].room ? {
      reservation: r.name === stays[1].room ? stays[1].name : stays[2].name,
      guest_name: r.name === stays[1].room ? stays[1].guest_name : stays[2].guest_name,
      surname: null, check_in_date: DATE, check_out_date: shift(DATE, 2), departing_today: r.name === stays[2].room, day_use: false,
    } : null,
    arrival: r.name === stays[0].room ? { reservation: stays[0].name, guest_name: stays[0].guest_name, surname: null, eta: "14:30" } : null,
    task: r.housekeeping_status === "Dirty" ? { name: "SYNTH-TASK-" + r.room_number, type: "Cleaning", status: "Pending", priority: "Normal", assignee: "Housekeeping Fixture" } : null,
  })),
  room_types: [{ name: "SYNTH-DELUXE", room_type_name: "Deluxe" }, { name: "SYNTH-SUITE", room_type_name: "Suite" }],
  floors: [{ name: "Floor 1", sort_order: 1 }, { name: "Floor 2", sort_order: 2 }],
  can: { supervise: true, block: true, desk: true, money: true, tickets: true },
}
const layout = { top: ["kpis"], left: ["booking_requests", "arrivals", "departures"], right: ["room_board", "in_house", "housekeeping", "open_tasks"], hidden: ["open_tasks"] }
const claim = { name: "SYNTH-CLAIM-1", property: "SYNTH-DESIGN-A", reservation: stays[1].name, folio: "SYNTH-FOLIO-1", channel: "Agoda", currency: "THB", collection_mode: "Agoda Collect", commission_mode: "Deducted", gross_amount: "4500.00", commission_amount: "675.00", expected_amount: "3825.00", source_ref: "SYNTH-OTA-BOOKING", evidence: "Synthetic reviewed terms", business_date: DATE, status: "Open", allocated_amount: "0.00", outstanding_amount: "3825.00", ledger_refs: [], charge_refs: [] }
const closeReport = {
  property: "SYNTH-DESIGN-A", business_date: DATE, currency: "THB", version: 1,
  generated_at: DATE + " 08:00:00", generated_by: "design.fixture@example.invalid", source_digest: "SYNTH-DESIGN-FINANCE-DIGEST",
  totals: { sales: "8400.00", ota_expected_created: "3825.00", ota_ar_opening: "12500.00", ota_ar_debits: "4500.00", ota_ar_credits: "675.00", ota_ar_closing: "16325.00", ota_bank_received: "2400.00", ota_refunds: "0.00", ota_adjustments: "0.00", ota_offsets: "0.00", bank_unmatched: "1500.00", imports_pending: 1 },
  claims: [claim], statement_rows: [], allocations: [],
  journal: [{ name: "SYNTH-LEDGER-1", business_date: DATE, folio: "SYNTH-FOLIO-1", ledger: "AR", debit: "4500.00", credit: "0.00", source_doctype: "OTA Finance Claim", source_name: claim.name }],
  cashier: { net: "7600.00", by_mode: [{ mode: "Cash", receipts: "6400.00", refunds: "0.00", net: "6400.00", count: 4 }, { mode: "Card", receipts: "1200.00", refunds: "0.00", net: "1200.00", count: 3 }], source_refs: [], excluded_noncash: [] },
  checks: [{ key: "ar_bridge", ok: true, detail: "OTA AR movement agrees with the ledger." }],
}
// This is a full-access synthetic actor, using the app registry's actual capabilities.
const registry = readFileSync(path.join(frontend, "src/lib/apps.ts"), "utf8")
const maxCan = {}
const grant = (doctype, ...permissions) => { maxCan[doctype] = [...new Set([...(maxCan[doctype] || []), ...permissions])] }
for (const match of registry.matchAll(/\bid:\s*"([^"]+)"/g)) grant("Property", "app_" + match[1].replace(/-/g, "_"))
for (const match of registry.matchAll(/perm:\s*\[\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\]/g)) grant(match[1], match[2])
for (const [doctype, permissions] of Object.entries({
  Property: ["read", "write"], Reservation: ["read", "write", "create", "handle_stays"],
  Room: ["read", "view_board", "view_tape"], Guest: ["read", "handle_guests"],
  "OTA Finance Claim": ["read", "create_claim"], "OTA Statement Import": ["read"],
  "OTA Statement Row": ["read"], "OTA Finance Allocation": ["read"],
  "City Ledger Entry": ["view_financials"], "Folio Ledger Entry": ["export_books"],
  "Cashier Session": ["read", "manage_cash_office", "view_cash_summary"],
})) grant(doctype, ...permissions)
const common = {
  "kamra.api.whoami": { user: "design.fixture@example.invalid", full_name: "Design Fixture", roles: ["Hotel Admin", "System Manager", "Finance", "Front Desk"], can: maxCan },
  "kamra.api.my_properties": [{ name: "SYNTH-DESIGN-A", property_name: "Sora Design Hotel", city: "Fixture City" }, { name: "SYNTH-DESIGN-B", property_name: "Second Fixture Hotel", city: "Fixture City" }],
  "kamra.api.enabled_modules": [],
  "kamra.languages.enabled_ui_languages": { enabled: ["en", "th"] },
  "kamra.api.property_locale": { currency: "THB", currency_symbol: "THB ", locale: "en-GB", tax_label: "Tax", tax_id_label: "Tax ID", tax_rates: [7], id_types: [], id_type_hints: {}, payment_modes: ["Cash", "Card"], instant_payment_modes: [], outlet_payment_modes: ["Cash", "Card"], default_nationality: "Thailand", adult_age: 18, minor_ids: "foreign", integrations: { payment_gateways: [], tax_return: false, verify_tax_id: false, verify_guest_id: false } },
  "kamra.api.cashier_pin_status": { required: false, has_pin: false, must_reset: false, locked: false, unlocked: true },
  "kamra.notifications.bell": { modules: ["front-desk", "finance"], unread: 2, items: [{ name: "SYNTH-NOTICE-1", module: "front-desk", subject: "Synthetic arrival updated", route: "/reservations", age: -60 }] },
  "kamra.public_api.site_info": { demo_mode: false, version: "test", brand_name: "Sora Design Hotel", brand_logo: null },
  "kamra.onboarding.setup_checklist": { percent: 100, done: 10, total: 10 },
  "kamra.apps.my_apps": [],
  "kamra.assistant.assistant_status": { enabled: false },
  "kamra.settings.settings_schema": { modules: [], enabled_modules: [], is_admin: true, is_it_admin: true },
  "kamra.api.localization_countries": [{ country: "Thailand" }],
  "kamra.api.front_desk_snapshot": { date: DATE, business_date: DATE, arrivals: [stays[0]], departures: [stays[2]], in_house: [stays[1], stays[2]], rooms, minutes_saved_30d: 245 },
  "kamra.dashboards.property_dashboard": { figures_hidden: false, revenue_today: 8400, room_revenue_today: 6000, revpar: 857, collections_today: 7600, occupancy_now: { occupied: 2, sellable: 7 }, finance: { outstanding: 16325, open_folios: 7 }, statistics: { adr: 4200, revpar: 3500, mtd_occupancy_pct: 72 }, housekeeping: { open_tasks: 3, overdue_tasks: 1, room_status: { Clean: 2, Dirty: 2, Inspected: 3, "Out of Order": 1 } }, forecast: Array.from({ length: 30 }, (_, i) => ({ date: shift(DATE, i), booked: 3 + i % 4, held: i % 3 === 0 ? 1 : 0, available: 3, occupancy_pct: 45 + i % 4 * 10, occupancy_with_holds_pct: 60 })) },
  "kamra.today_layout.get_today_layout": { layout, source: "default", property_default: layout, built_in: layout, can_set_default: true },
  "kamra.booking_requests.booking_requests": { holds_inventory: false, count: 1, requests: [{ ...stays[3], room_type_name: "Deluxe", rooms_free: 3, can_accept: true }] },
  "kamra.rooms.rooms_board": board,
  "kamra.monthly_quota.list_monthly_quotas": [],
  "kamra.ota_finance.list_claims": { rows: [claim] },
  "kamra.ota_finance_reconciliation.list_statements": { imports: [{ name: "SYNTH-IMPORT-1", kind: "Bank", template: "synthetic-bank-v1", status: "Approved", row_count: 2 }], rows: [], allocations: [] },
  "kamra.hotel_finance_reports.daily_close": closeReport,
  "kamra.cashier.current_session": { open: true, name: "SYNTH-DESIGN-TILL", terminal: "Front Desk Counter", cashier_terminal: "SYNTH-TERMINAL-1", property_name: "Sora Design Hotel", business_date: DATE, cashier_id: "design.fixture@example.invalid", user: "design.fixture@example.invalid", user_full_name: "Design Fixture", opened_at: DATE + " 07:00:00", status: "Open", opening_float: 2000, system_cash: 6400, system_card: 1200, system_upi: 0, system_other: 0, paid_outs: 200, drops: 3000, petty_cash: 0, expected_cash: 5200, counted_cash: null, variance: null, denominations: [1000, 500, 100, 50, 20], totals: { Cash: 6400, Card: 1200 }, transactions: [{ name: "SYNTH-PAYMENT-1", kind: "Receipt", mode: "Cash", amount: 1500, folio: "SYNTH-FOLIO-1", reference: "DESIGN-RECEIPT-001", posted_at: DATE + " 08:00:00" }] },
  "kamra.cashier.terminals": [{ name: "SYNTH-TERMINAL-1", terminal_name: "Front Desk Counter", kind: "Front Desk", default_float: 2000, open_session: { name: "SYNTH-DESIGN-TILL", user: "design.fixture@example.invalid", user_full_name: "Design Fixture", opened_at: DATE + " 07:00:00", expected_cash: 5200 } }],
}

const fontCache = new Map()
async function serve(target) {
  const origin = "http://127.0.0.1:" + target.port
  let server, vite, output = ""
  if (target.built) {
    const root = path.resolve(target.frontend, "../kamra/public/frontend")
    assert.ok(existsSync(path.join(root, "index.html")), "Build the candidate before built verification")
    server = createServer((request, response) => {
      const url = new URL(request.url, origin), prefix = "/assets/kamra/frontend/"
      if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/socket.io")) { response.writeHead(502); response.end("Fixture boundary bypassed"); return }
      const relative = url.pathname.startsWith(prefix) ? decodeURIComponent(url.pathname.slice(prefix.length)) : "index.html"
      const file = path.resolve(root, relative)
      if (!file.startsWith(root + path.sep) || !existsSync(file)) { response.writeHead(404); response.end(); return }
      const type = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".svg": "image/svg+xml", ".woff2": "font/woff2" }[path.extname(file)] || "application/octet-stream"
      response.writeHead(200, { "Content-Type": type, "Cache-Control": "no-store" }); response.end(readFileSync(file))
    })
    await new Promise((resolve, reject) => { server.once("error", reject); server.listen(target.port, "127.0.0.1", resolve) })
  } else {
    vite = spawn(process.execPath, [path.join(target.frontend, "node_modules/vite/bin/vite.js"), "--host", "127.0.0.1", "--port", String(target.port), "--strictPort"], { cwd: target.frontend, stdio: ["ignore", "pipe", "pipe"] })
    vite.stdout.on("data", (data) => { output += data.toString() }); vite.stderr.on("data", (data) => { output += data.toString() })
    for (let i = 0; i < 100; i++) {
      if (vite.exitCode !== null) throw new Error("Vite exited: " + output.slice(-1600))
      try { if ((await fetch(origin)).ok) break } catch { /* starting */ }
      if (i === 99) throw new Error("Vite startup timed out: " + output.slice(-1600))
      await pause(100)
    }
  }
  return { origin, stop: async () => { if (vite) vite.kill("SIGTERM"); if (server) await new Promise((resolve) => server.close(resolve)) } }
}
async function fontResponse(route, url) {
  if (!fontCache.has(url.href)) fontCache.set(url.href, (async () => {
    try {
      const response = await route.fetch({ timeout: 15000, maxRetries: 0 }), body = await response.body()
      diagnostics.fontResponses[url.href] = { status: response.status(), bytes: body.length, sha256: sha256(body), type: response.headers()["content-type"] }
      if (!response.ok()) throw new Error("HTTP " + response.status())
      const headers = { ...response.headers() }; delete headers["content-encoding"]; delete headers["content-length"]
      return { status: response.status(), headers, body }
    } catch (error) { diagnostics.fontFailures.push({ url: url.href, error: error.message }); return null }
  })())
  const cached = await fontCache.get(url.href)
  return cached ? route.fulfill(cached) : route.abort()
}
async function contextFor(target, lang, { logo = null, theme = "light" } = {}) {
  const origin = "http://127.0.0.1:" + target.port
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, locale: lang === "th" ? "th-TH" : "en-GB", colorScheme: "light", serviceWorkers: "block" })
  await context.addInitScript(({ lang, theme }) => {
    if (!sessionStorage.getItem("font-mark-fixture")) {
      localStorage.setItem("kamra-lang", lang); localStorage.setItem("kamra-theme", theme); localStorage.setItem("kamra_property", "SYNTH-DESIGN-A")
      sessionStorage.setItem("font-mark-fixture", "1")
    }
    window.kamra_site = "synthetic-font-mark.localhost"; window.csrf_token = "synthetic-font-mark-csrf"
  }, { lang, theme })
  if (typeof context.routeWebSocket === "function") await context.routeWebSocket("**/*", (socket) => socket.close())
  await context.route("**/*", async (route) => {
    const request = route.request(), url = new URL(request.url())
    if (url.href === FONT_URL || (url.hostname === "fonts.gstatic.com" && url.pathname.startsWith("/s/notosansthai/") && /\.(?:woff2?|ttf)$/.test(url.pathname))) {
      if (request.method() !== "GET") { diagnostics.unexpectedMutations.push(url.href); return route.abort() }
      return fontResponse(route, url)
    }
    if (url.origin !== origin) { if (!diagnostics.blockedExternal.includes(url.href)) diagnostics.blockedExternal.push(url.href); return route.abort() }
    if (url.pathname.startsWith("/socket.io")) return route.abort()
    if (!url.pathname.startsWith("/api/")) {
      if (!["GET", "HEAD"].includes(request.method())) { diagnostics.unexpectedMutations.push(url.href); return route.abort() }
      return route.continue()
    }
    if (url.pathname.startsWith("/api/resource/")) {
      const doctype = decodeURIComponent(url.pathname.slice("/api/resource/".length))
      if (request.method() !== "GET") { diagnostics.unexpectedMutations.push({ doctype, verb: request.method() }); return route.abort() }
      if (doctype === "Reservation") return route.fulfill({ contentType: "application/json", body: JSON.stringify({ data: stays }) })
      diagnostics.unexpectedApi.push(url.pathname); return route.fulfill({ status: 501, body: "Unmocked font/mark resource" })
    }
    const method = decodeURIComponent(url.pathname.split("/").at(-1)); diagnostics.methods.push(method)
    if (!(method in common)) { diagnostics.unexpectedApi.push(method); return route.fulfill({ status: 501, body: "Unmocked font/mark method" }) }
    const message = logo && method === "kamra.public_api.site_info" ? { ...common[method], brand_logo: logo } : common[method]
    return route.fulfill({ contentType: "application/json", body: JSON.stringify({ message }) })
  })
  return context
}
async function visit(route, marker) {
  await page.goto("http://127.0.0.1:" + activeTarget.port + route, { waitUntil: "domcontentloaded" })
  await page.locator("main").getByText(marker, { exact: false }).first().waitFor({ state: "attached" })
  await settle()
}
async function settle() {
  await page.evaluate(async () => {
    await document.fonts.ready
    await Promise.all(document.getAnimations().filter((a) => a.effect?.getTiming().iterations !== Infinity).map((a) => a.finished.catch(() => undefined)))
  })
}
async function screenshot(name) {
  const file = path.join(artifacts, activeTarget.label + "-" + name + ".png")
  await page.mouse.move(1, 999); await page.screenshot({ path: file, fullPage: false }); diagnostics.screenshots.push(file)
}
const FONT_NODES = { html: "html", body: "body", button: "main button[data-font-mark-text-button]", input: "main input", select: "header select", sidebar: "aside.pms-chrome nav a[href='/reservations']", heading: "main h1, main h2, main h3, main [role=heading]", table: "main table", tableHeader: "main table th", tableCell: "main table td" }
async function fontSample(context) {
  await page.locator("main").evaluate((main) => { const button = [...main.querySelectorAll("button")].find((e) => e.textContent.trim() && e.getClientRects().length); if (button) button.setAttribute("data-font-mark-text-button", "true") })
  const load = await page.evaluate(async () => {
    const counts = await Promise.all([400, 700].map(async (weight) => { try { return (await document.fonts.load(weight + ' 16px "Noto Sans Thai"', "ภาษาไทย Travigo")).length } catch { return 0 } }))
    await document.fonts.ready
    const faces = [...document.fonts].filter((face) => face.family.replace(/["']/g, "") === "Noto Sans Thai").map((face) => ({ family: face.family, weight: face.weight, status: face.status }))
    const links = [...document.querySelectorAll('link[rel="stylesheet"]')].filter((link) => link.href.startsWith("https://fonts.googleapis.com/")).map((link) => link.href)
    const preconnect = [...document.querySelectorAll('link[rel="preconnect"]')].filter((link) => /fonts\.(googleapis|gstatic)\.com/.test(link.href)).map((link) => ({ href: link.href, crossOrigin: link.getAttribute("crossorigin") }))
    return { counts, faces, links, preconnect }
  })
  eq(load.links, [FONT_URL], "exact pre-PR59 Google Fonts stylesheet is linked")
  const styles = {}, platform = {}, client = await context.newCDPSession(page)
  await client.send("DOM.enable"); await client.send("CSS.enable")
  const { root } = await client.send("DOM.getDocument", { depth: 0, pierce: true })
  for (const [name, selector] of Object.entries(FONT_NODES)) {
    const element = page.locator(selector).first(); await element.waitFor({ state: "attached" })
    styles[name] = await element.evaluate((e) => {
      const s = getComputedStyle(e)
      return { family: s.fontFamily, features: s.fontFeatureSettings, variations: s.fontVariationSettings, numeric: s.fontVariantNumeric, kerning: s.fontKerning, optical: s.fontOpticalSizing }
    })
    const { nodeId } = await client.send("DOM.querySelector", { nodeId: root.nodeId, selector })
    platform[name] = nodeId ? (await client.send("CSS.getPlatformFontsForNode", { nodeId })).fonts : []
  }
  await client.detach()
  const actualWebfont = platform.heading.some((font) => font.isCustomFont && /Noto\s*Sans\s*Thai/i.test(font.familyName))
  if (process.env.PMS_FONT_MARK_REQUIRE_WEBFONT === "1") ok(actualWebfont, "actual heading glyphs use the loaded Noto Sans Thai webfont")
  if (!actualWebfont) diagnostics.limitations.push(activeTarget.label + ": Google webfont unavailable; computed stacks still compared, actual font recorded")
  const platformUsage = Object.fromEntries(Object.entries(platform).map(([node, fonts]) => [node, [...new Set(fonts.filter((font) => font.glyphCount > 0).map((font) => font.familyName + (font.isCustomFont ? " (webfont)" : " (system)")))].sort()]))
  return { styles, platform, platformUsage, load, actualWebfont }
}
const sidebar = () => page.getByTestId("pms-desktop-sidebar")
const drawer = () => page.getByTestId("pms-mobile-drawer")
async function imageState(locator) {
  await locator.waitFor(); return locator.evaluate(async (image) => { await image.decode(); const box = image.getBoundingClientRect(); return { source: image.getAttribute("src"), width: image.naturalWidth, height: image.naturalHeight, renderedWidth: box.width, renderedHeight: box.height } })
}
async function defaultMark(lang) {
  await visit("/", "Emma Rivers")
  const logo = sidebar().locator(".pms-sidebar-brand img").first(), toggle = page.getByTestId("pms-sidebar-toggle")
  let state = await imageState(logo)
  ok(state.source.endsWith("travigo-pms-logo.png"), "expanded sidebar retains the full default wordmark")
  eq([state.width, state.height], [2048, 682], "expanded wordmark keeps its original image")
  await screenshot(lang + "-expanded-1440")
  await toggle.click(); await settle(); eq(await toggle.getAttribute("aria-expanded"), "false", "actual header toggle collapses the sidebar")
  state = await imageState(logo)
  ok(state.source.endsWith("travigo-pms-symbol.png"), "collapsed default branding uses the TP-only asset")
  eq([state.width, state.height], [408, 303], "TP crop has the exact original-pixel dimensions")
  const bytes = await page.evaluate(async (source) => [...new Uint8Array(await (await fetch(source)).arrayBuffer())], state.source)
  eq(sha256(Buffer.from(bytes)), "919277449035e3ec31b30e71dc2eed395939f5277048cd6f57be63331127b008", "served TP bytes match the reviewed exact original-image crop")
  diagnostics.marks.push({ target: activeTarget.label, lang, kind: "collapsed", ...state })
  ok(state.renderedWidth >= 46 && state.renderedWidth <= 48.5 && Math.abs(state.renderedHeight / state.renderedWidth - 303 / 408) < .01, "collapsed TP mark fills the rail inner width without distortion")
  await screenshot(lang + "-collapsed-1440")
  await page.reload(); await page.locator("main").getByText("Emma Rivers", { exact: false }).first().waitFor({ state: "attached" }); await settle()
  eq(await toggle.getAttribute("aria-expanded"), "false", "collapsed state survives reload")
  ok((await imageState(logo)).source.endsWith("travigo-pms-symbol.png"), "reloaded compact sidebar keeps the TP-only asset")
  eq(await page.evaluate(() => localStorage.getItem("kamra-theme")), "light", "mark selection does not change theme")
  await toggle.click(); await settle(); ok((await imageState(logo)).source.endsWith("travigo-pms-logo.png"), "expanding restores the full wordmark")
  await page.setViewportSize({ width: 390, height: 844 }); await page.getByTestId("pms-mobile-menu-toggle").click(); await drawer().waitFor(); await settle()
  state = await imageState(drawer().locator("img").first())
  ok(state.source.endsWith("travigo-pms-logo.png"), "responsive drawer retains the full wordmark")
  eq([state.width, state.height], [2048, 682], "mobile wordmark keeps its original image")
  await screenshot(lang + "-drawer-390")
  await page.keyboard.press("Escape"); await drawer().waitFor({ state: "detached" })
}
async function tenantMark() {
  const logo = "data:image/svg+xml," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="240" height="64"><rect width="240" height="64" rx="8" fill="#0b6b5d"/><text x="120" y="41" fill="white" font-size="25" text-anchor="middle">Sora Fixture Hotel</text></svg>')
  const context = await contextFor(activeTarget, "en", { logo }); page = await context.newPage()
  page.on("pageerror", (error) => diagnostics.errors.push(error.message)); await page.clock.setFixedTime(new Date(DATE + "T08:00:00Z"))
  await visit("/", "Emma Rivers")
  const image = sidebar().locator(".pms-sidebar-brand img").first()
  eq((await imageState(image)).source, logo, "expanded tenant branding uses its provided asset")
  await page.getByTestId("pms-sidebar-toggle").click(); await settle()
  eq((await imageState(image)).source, logo, "collapsed tenant branding preserves its asset rather than substituting TP")
  const tenant = await imageState(image)
  eq([tenant.width, tenant.height], [240, 64], "wide tenant wordmark retains its natural aspect ratio")
  eq(await image.evaluate((e) => getComputedStyle(e).objectFit), "contain", "tenant wordmark keeps the existing undistorted containment")
  await page.reload(); await page.locator("main").getByText("Emma Rivers", { exact: false }).first().waitFor({ state: "attached" }); await settle()
  eq((await imageState(image)).source, logo, "tenant mark survives compact reload")
  await page.setViewportSize({ width: 390, height: 844 }); await page.getByTestId("pms-mobile-menu-toggle").click(); await drawer().waitFor(); await settle()
  eq((await imageState(drawer().locator("img").first())).source, logo, "mobile drawer preserves the tenant asset")
  await context.close()
}
async function otherThemeMarks() {
  for (const theme of ["dark", "hybrid"]) {
    const context = await contextFor(activeTarget, "en", { theme }); page = await context.newPage()
    page.on("pageerror", (error) => diagnostics.errors.push(error.message)); await page.clock.setFixedTime(new Date(DATE + "T08:00:00Z"))
    await visit("/", "Emma Rivers"); await page.getByTestId("pms-sidebar-toggle").click(); await settle()
    ok((await imageState(sidebar().locator(".pms-sidebar-brand img").first())).source.endsWith("travigo-pms-symbol.png"), theme + " compact sidebar uses the TP mark")
    eq(await page.evaluate(() => localStorage.getItem("kamra-theme")), theme, theme + " saved mode remains unchanged")
    await context.close()
  }
}
try {
  mkdirSync(artifacts, { recursive: true })
  browser = await chromium.launch({ headless: true, args: ["--no-sandbox", "--disable-dev-shm-usage"] })
  diagnostics.browser = browser.version()
  for (const target of targets) {
    activeTarget = target; activeServer = await serve(target)
    diagnostics.samples[target.label] = {}
    for (const lang of ["en", "th"]) {
      const context = await contextFor(target, lang); page = await context.newPage()
      page.on("pageerror", (error) => diagnostics.errors.push(error.message)); await page.clock.setFixedTime(new Date(DATE + "T08:00:00Z"))
      await visit("/reservations", "SYNTH-RES-1001")
      const sample = await fontSample(context); diagnostics.samples[target.label][lang] = sample
      eq(await page.locator("html").getAttribute("lang"), lang, "real AppShell language is active")
      if (target.label !== "pre59") {
        const base = diagnostics.samples.pre59[lang]
        eq(sample.styles, base.styles, lang + " html/body/controls/sidebar/heading/table font family and features match exact pre59")
        eq(sample.load.preconnect, base.load.preconnect, "Google font preconnect/loading configuration matches pre59")
        eq(sample.platformUsage, base.platformUsage, lang + " actual platform font families match pre59 on all sampled text-bearing nodes")
        eq(sample.actualWebfont, base.actualWebfont, "baseline and candidate use the same actual webfont availability")
      }
      await screenshot(lang + "-reservations-fonts-1440")
      if (target.label !== "pre59") await defaultMark(lang)
      await context.close()
      console.log("pms-font-mark-check: " + target.label + "/" + lang + " passed; actual Noto webfont=" + sample.actualWebfont)
    }
    if (target.label !== "pre59") { await tenantMark(); await otherThemeMarks() }
    await activeServer.stop(); activeServer = null
  }
  eq(diagnostics.unexpectedApi, [], "every API request remains an explicit synthetic read")
  eq(diagnostics.unexpectedMutations, [], "no live preferences, mutations, or external writes occur")
  eq(diagnostics.errors, [], "actual AppShell has no uncaught errors")
  eq(diagnostics.blockedExternal, [], "only the expected Google font resources use external HTTP")
  writeFileSync(path.join(artifacts, variant + "-font-mark-results.json"), JSON.stringify({ assertions, ...diagnostics }, null, 2))
  console.log("pms-font-mark-check (" + variant + "): " + assertions + " assertions passed; exact pre59 fonts, real loaded-font trace, TP-only compact mark, full expanded/mobile wordmark, tenant branding")
} catch (error) {
  if (page) await page.screenshot({ path: path.join(artifacts, variant + "-font-mark-failure.png"), fullPage: false }).catch(() => undefined)
  writeFileSync(path.join(artifacts, variant + "-font-mark-failure.json"), JSON.stringify({ assertions, ...diagnostics }, null, 2))
  console.error("pms-font-mark-check failure", JSON.stringify({ assertions, target: activeTarget?.label, url: page?.url(), errors: diagnostics.errors, unexpectedApi: diagnostics.unexpectedApi, unexpectedMutations: diagnostics.unexpectedMutations, blockedExternal: diagnostics.blockedExternal, fontFailures: diagnostics.fontFailures }, null, 2))
  throw error
} finally {
  if (browser) await browser.close()
  if (activeServer) await activeServer.stop()
}
