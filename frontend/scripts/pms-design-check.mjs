#!/usr/bin/env node
/** Actual AppShell entry with synthetic read-only fixtures. Never contacts a live site.
 * node scripts/pms-design-check.mjs
 * PMS_DESIGN_BUILT=1 checks committed output after the root builds it.
 * PMS_DESIGN_BASELINE=1 skips new shell contracts and captures the preserved base.
 * PMS_DESIGN_FRONTEND may point at that base worktree's frontend directory.
 * Screenshots/diagnostics default to .git/pms-design-artifacts; override with
 * PMS_DESIGN_ARTIFACTS. All accounts, guests, bookings and money are test data.
 */
import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { createServer } from "node:http"
import { existsSync, readFileSync, mkdirSync, writeFileSync } from "node:fs"
import path from "node:path"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"

const ownFrontend = fileURLToPath(new URL("..", import.meta.url))
const frontend = path.resolve(process.env.PMS_DESIGN_FRONTEND || ownFrontend)
const built = process.env.PMS_DESIGN_BUILT === "1"
const baseline = process.env.PMS_DESIGN_BASELINE === "1"
const paletteOnly = process.env.PMS_DESIGN_PALETTE_ONLY === "1"
const onlyRoute = process.env.PMS_DESIGN_ROUTE || null
const onlyWidth = Number(process.env.PMS_DESIGN_WIDTH || 1440)
const variant = baseline ? paletteOnly ? "before-palette" : "before" : built ? "after-built" : "after-vite"
const port = Number(process.env.PMS_DESIGN_PORT || (baseline ? 4215 : built ? 4217 : 4216))
assert.ok(port >= 1024 && port <= 65535, "Use a local unprivileged test port")
const origin = "http://127.0.0.1:" + port
const outputRoot = path.resolve(frontend, "../kamra/public/frontend")
const artifacts = path.resolve(process.env.PMS_DESIGN_ARTIFACTS || path.join(ownFrontend, "../.git/pms-design-artifacts"))
const thai = JSON.parse(readFileSync(path.join(frontend, "src/i18n/locales/th.json"), "utf8"))
const tr = (key, lang) => lang === "th" ? thai[key] || key : key
const DATE = "2031-03-12"
const shift = (date, n) => new Date(Date.parse(date + "T00:00:00Z") + n * 86400000).toISOString().slice(0, 10)
let assertions = 0, browser, vite, server, page, serverOutput = ""
const diagnostics = { variant, frontend, errors: [], unexpectedApi: [], unexpectedMutations: [], blockedExternal: [], methods: [], screenshots: [], states: [], palettes: {} }
const ok = (value, note) => { assert.ok(value, note); assertions++ }
const eq = (actual, expected, note) => { assert.deepEqual(actual, expected, note); assertions++ }
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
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
// A separate restricted actor below checks that the redesigned menu still hides denied routes.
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
function tape(args) {
  const start = args.start_date || DATE, dates = Array.from({ length: 14 }, (_, i) => shift(start, i))
  return { start, dates, rooms: rooms.map((r, i) => ({ ...r, bookings: i === 0 ? [{ ...stays[0], check_in_date: start, check_out_date: shift(start, 3), is_day_use: 0 }] : i === 1 ? [{ ...stays[1], check_in_date: shift(start, -1), check_out_date: shift(start, 2), is_day_use: 0 }] : [], blocks: r.block ? [{ ...r.block, category: "maintenance" }] : [] })), position: dates.map((date, i) => ({ date, sold: 2 + i % 3, capacity: 7, sellable: 7, occupancy: 40 + i % 3 * 10, limit: 7, overbooked: false, premium_pct: 0, min_rate: 1500 })), conflicts: [], unassigned_by_type: {}, monthly_quotas: [], room_type_summary: [] }
}
async function startServer() {
  if (built) {
    assert.ok(existsSync(path.join(outputRoot, "index.html")), "Build first; the harness does not generate assets")
    server = createServer((request, response) => {
      const url = new URL(request.url, origin)
      if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/socket.io")) { response.writeHead(502); response.end("Fixture boundary bypassed"); return }
      const prefix = "/assets/kamra/frontend/"
      const relative = url.pathname.startsWith(prefix) ? decodeURIComponent(url.pathname.slice(prefix.length)) : "index.html"
      const target = path.resolve(outputRoot, relative)
      if (!target.startsWith(outputRoot + path.sep) || !existsSync(target)) { response.writeHead(404); response.end(); return }
      const mime = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" }[path.extname(target)] || "application/octet-stream"
      response.writeHead(200, { "Content-Type": mime, "Cache-Control": "no-store" }); response.end(readFileSync(target))
    })
    await new Promise((resolve, reject) => { server.once("error", reject); server.listen(port, "127.0.0.1", resolve) })
  } else {
    vite = spawn(process.execPath, [path.join(frontend, "node_modules/vite/bin/vite.js"), "--host", "127.0.0.1", "--port", String(port), "--strictPort"], { cwd: frontend, stdio: ["ignore", "pipe", "pipe"] })
    vite.stdout.on("data", (data) => { serverOutput += data.toString() }); vite.stderr.on("data", (data) => { serverOutput += data.toString() })
    for (let i = 0; i < 100; i++) {
      if (vite.exitCode !== null) throw new Error("Vite exited: " + serverOutput.slice(-1600))
      try { if ((await fetch(origin)).ok) return } catch { /* starting */ }
      if (i === 99) throw new Error("Vite startup timed out: " + serverOutput.slice(-1600))
      await pause(100)
    }
  }
}
async function contextFor(lang, width, { restricted = false, brandLogo = null, denyBooking = false } = {}) {
  const context = await browser.newContext({ viewport: { width, height: width > 600 ? 1000 : 844 }, locale: lang === "th" ? "th-TH" : "en-GB", colorScheme: "light", serviceWorkers: "block" })
  await context.addInitScript(({ lang }) => {
    if (!sessionStorage.getItem("pms-design-fixture-seeded")) {
      localStorage.setItem("kamra-lang", lang); localStorage.setItem("kamra_property", "SYNTH-DESIGN-A"); localStorage.setItem("kamra-theme", "light")
      sessionStorage.setItem("pms-design-fixture-seeded", "1")
    }
    window.kamra_site = "synthetic-design.localhost"; window.csrf_token = "synthetic-design-csrf"
  }, { lang })
  if (typeof context.routeWebSocket === "function") await context.routeWebSocket("**/*", (socket) => socket.close())
  await context.route("**/*", async (route) => {
    const request = route.request(), url = new URL(request.url())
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
      diagnostics.unexpectedApi.push(url.pathname); return route.fulfill({ status: 501, contentType: "application/json", body: JSON.stringify({ exception: "Unmocked design resource: " + doctype }) })
    }
    const method = decodeURIComponent(url.pathname.split("/").at(-1)); diagnostics.methods.push(method)
    let args = {}; try { args = request.postDataJSON() || {} } catch { /* GET read */ }
    let message
    if (restricted && method === "kamra.api.whoami") message = { user: "restricted.design@example.invalid", full_name: "Restricted Design Fixture", roles: ["Front Desk"], can: { Property: ["app_front_desk"], Reservation: ["read"], Room: ["read", "view_board"] } }
    else if (restricted && method === "kamra.dashboards.property_dashboard") message = { figures_hidden: true, occupancy_now: { occupied: 2, sellable: 7 }, housekeeping: common[method].housekeeping }
    else if (denyBooking && method === "kamra.api.whoami") message = { ...common[method], can: { ...maxCan, Reservation: maxCan.Reservation.filter((permission) => permission !== "handle_stays") } }
    else if (brandLogo && method === "kamra.public_api.site_info") message = { ...common[method], brand_logo: brandLogo }
    else if (method in common) message = common[method]
    else if (method === "kamra.api.tape_chart") message = tape(args)
    else { diagnostics.unexpectedApi.push(method); return route.fulfill({ status: 501, contentType: "application/json", body: JSON.stringify({ exception: "Unmocked design API: " + method }) }) }
    return route.fulfill({ contentType: "application/json", body: JSON.stringify({ message }) })
  })
  return context
}
const routes = [
  { id: "today", path: "/", marker: "Emma Rivers" },
  { id: "reservations", path: "/reservations", marker: "SYNTH-RES-1001" },
  { id: "room-board", path: "/room-board", marker: "101" },
  { id: "tape", path: "/tape", marker: "Emma Rivers" },
  { id: "finance", path: "/hotel-finance", marker: "SYNTH-DESIGN-FINANCE-DIGEST" },
  { id: "cashier", path: "/cashier", marker: "Front Desk Counter" },
]
const side = () => page.getByTestId("pms-desktop-sidebar")
const toggle = () => page.getByTestId("pms-sidebar-toggle")
const mobileToggle = () => page.getByTestId("pms-mobile-menu-toggle")
const drawer = () => page.getByTestId("pms-mobile-drawer")
async function settled() {
  await page.evaluate(async () => {
    await document.fonts.ready
    await Promise.all(document.getAnimations().filter((a) => a.effect?.getTiming().iterations !== Infinity).map((a) => a.finished.catch(() => undefined)))
  })
}
async function visit(item) {
  await page.goto(origin + item.path)
  await page.locator("main").getByText(item.marker, { exact: false }).first().waitFor({ state: "attached" })
  await settled()
}
async function colors(locator) {
  return locator.evaluate((element) => {
    const canvas = document.createElement("canvas"), ctx = canvas.getContext("2d", { willReadFrequently: true })
    canvas.width = canvas.height = 1
    const rgba = (color) => { ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = color; ctx.fillRect(0, 0, 1, 1); const a = ctx.getImageData(0, 0, 1, 1).data; return [a[0], a[1], a[2], a[3] / 255] }
    const over = (a, b) => [0, 1, 2].map((i) => a[i] * a[3] + b[i] * (1 - a[3])).concat(1)
    const chain = []; for (let n = element; n; n = n.parentElement) chain.push(rgba(getComputedStyle(n).backgroundColor))
    let bg = [255, 255, 255, 1], surrounding = bg; for (const a of chain.reverse()) { surrounding = bg; bg = over(a, bg) }
    const s = getComputedStyle(element)
    return { background: bg, foreground: over(rgba(s.color), bg), outline: s.outlineStyle, outlineWidth: parseFloat(s.outlineWidth), outlineColor: rgba(s.outlineColor), surrounding, shadow: s.boxShadow }
  })
}
const luminance = (v) => v.slice(0, 3).map((x) => x / 255).map((x) => x <= .04045 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4).reduce((sum, x, i) => sum + x * [.2126, .7152, .0722][i], 0)
const contrast = (a, b) => (Math.max(luminance(a), luminance(b)) + .05) / (Math.min(luminance(a), luminance(b)) + .05)
async function readable(locator, note, minimum = 4.5) { const c = await colors(locator); ok(contrast(c.foreground, c.background) >= minimum, note + " contrast " + contrast(c.foreground, c.background).toFixed(2)) }
async function screenshot(name) {
  mkdirSync(artifacts, { recursive: true }); const target = path.join(artifacts, variant + "-" + name + ".png")
  await page.screenshot({ path: target, fullPage: false }); diagnostics.screenshots.push(target)
}
async function semanticPalette(item) {
  const selectors = item.id === "room-board" ? {
    clean: 'main button.bg-emerald-50', inspected: 'main button.bg-sky-50', dirty: 'main button.bg-amber-50',
    occupied: 'main button.bg-brand-700', blocked: 'main button.bg-rose-50',
  } : item.id === "tape" ? {
    confirmed: '[data-stay="SYNTH-RES-1001"]', checkedIn: '[data-stay="SYNTH-RES-1002"]', maintenance: '[data-block-category="maintenance"]',
  } : null
  if (!selectors) return
  const palette = {}
  for (const [status, selector] of Object.entries(selectors)) {
    const target = page.locator(selector).first(); await target.waitFor({ state: "attached" })
    palette[status] = await target.evaluate((element) => {
      const style = getComputedStyle(element), canvas = document.createElement("canvas"), ctx = canvas.getContext("2d", { willReadFrequently: true })
      canvas.width = canvas.height = 1
      const rgba = (color) => { ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = color; ctx.fillRect(0, 0, 1, 1); return [...ctx.getImageData(0, 0, 1, 1).data] }
      return { background: rgba(style.backgroundColor), foreground: rgba(style.color), border: rgba(style.borderColor), image: style.backgroundImage }
    })
  }
  diagnostics.palettes[item.id] = palette
  if (!baseline && semanticReference[item.id]) eq(palette, semanticReference[item.id], item.id + " keeps the base semantic room/status colors")
}
// Values captured through the untouched 9050ed1 AppShell with these same fixtures.
const semanticReference = {
  "room-board": {
    "clean": {
      "background": [
        236,
        253,
        245,
        255
      ],
      "foreground": [
        0,
        79,
        59,
        255
      ],
      "border": [
        94,
        233,
        181,
        255
      ],
      "image": "none"
    },
    "inspected": {
      "background": [
        240,
        249,
        255,
        255
      ],
      "foreground": [
        2,
        74,
        112,
        255
      ],
      "border": [
        116,
        212,
        255,
        255
      ],
      "image": "none"
    },
    "dirty": {
      "background": [
        255,
        251,
        235,
        255
      ],
      "foreground": [
        123,
        51,
        6,
        255
      ],
      "border": [
        255,
        210,
        48,
        255
      ],
      "image": "none"
    },
    "occupied": {
      "background": [
        0,
        128,
        114,
        255
      ],
      "foreground": [
        255,
        255,
        255,
        255
      ],
      "border": [
        0,
        128,
        114,
        255
      ],
      "image": "none"
    },
    "blocked": {
      "background": [
        255,
        241,
        242,
        255
      ],
      "foreground": [
        139,
        8,
        54,
        255
      ],
      "border": [
        255,
        99,
        126,
        255
      ],
      "image": "none"
    }
  },
  "tape": {
    "confirmed": {
      "background": [
        0,
        132,
        209,
        255
      ],
      "foreground": [
        255,
        255,
        255,
        255
      ],
      "border": [
        255,
        255,
        255,
        255
      ],
      "image": "none"
    },
    "checkedIn": {
      "background": [
        0,
        160,
        144,
        255
      ],
      "foreground": [
        255,
        255,
        255,
        255
      ],
      "border": [
        255,
        255,
        255,
        255
      ],
      "image": "none"
    },
    "maintenance": {
      "background": [
        0,
        0,
        0,
        0
      ],
      "foreground": [
        139,
        8,
        54,
        255
      ],
      "border": [
        255,
        99,
        126,
        255
      ],
      "image": "repeating-linear-gradient(45deg, rgb(254, 226, 226) 0px, rgb(254, 226, 226) 6px, rgb(254, 202, 202) 6px, rgb(254, 202, 202) 12px)"
    }
  }
}
async function primaryContrast() {
  const candidates = page.locator("main .pms-button-primary")
  for (const button of await candidates.all()) {
    if (!await button.isVisible() || !await button.isEnabled()) continue
    await readable(button, "primary action")
    await button.focus(); await page.keyboard.press("Tab"); await page.keyboard.press("Shift+Tab"); await settled()
    const c = await colors(button)
    ok(c.outline !== "none" && c.outlineWidth >= 2, "primary action has a visible keyboard focus outline")
    ok(contrast(c.outlineColor, c.surrounding) >= 3, "primary action focus outline contrast is at least 3:1")
    await button.evaluate((e) => e.blur())
    break
  }
}
async function pageChecks(lang, width, item) {
  eq(await page.locator("html").getAttribute("lang"), lang, "actual UI language")
  eq(await page.evaluate(() => localStorage.getItem("kamra-theme")), "light", "Light preference preserved")
  eq(await page.locator("html").evaluate((e) => e.classList.contains("dark") || e.classList.contains("hybrid")), false, "Light remains the active palette")
  const overflow = await page.evaluate(() => ({ width: document.documentElement.clientWidth, scroll: document.documentElement.scrollWidth }))
  diagnostics.states.push({ route: item.path, lang, width, ...overflow })
  if (!baseline && overflow.scroll > overflow.width + 1) diagnostics.overflowElements = await page.locator("main").evaluate((main) => {
    const width = document.documentElement.clientWidth
    return [...main.querySelectorAll("*")].filter((e) => {
      if (e.getBoundingClientRect().right <= width + 1) return false
      for (let p = e.parentElement; p && p !== main; p = p.parentElement) {
        if (getComputedStyle(p).overflowX !== "visible" && p.getBoundingClientRect().right <= width + 1) return false
      }
      return true
    }).slice(0, 20).map((e) => { const b = e.getBoundingClientRect(); return { tag: e.tagName, className: e.className, text: (e.textContent || "").slice(0, 100), x: b.x, width: b.width, right: b.right } })
  })
  if (!baseline) ok(overflow.scroll <= overflow.width + 1, item.id + " avoids page-level horizontal overflow at " + width + "/" + lang)
  const main = page.locator("main").first()
  ok(luminance((await colors(main)).background) > .7, "Light content background on " + item.id)
  const heading = main.getByRole("heading").first()
  if (await heading.count()) await readable(heading, item.id + " heading")
  if (lang === "en" && width === 1440) await semanticPalette(item)
  if (!baseline && lang === "en" && width === 1440 && item.id === "today") {
    const logo = side().locator("img").first(); await logo.waitFor()
    const size = await logo.evaluate(async (e) => { await e.decode(); const box = e.getBoundingClientRect(); return { width: e.naturalWidth, height: e.naturalHeight, ratio: box.width / box.height, source: e.getAttribute("src") } })
    eq([size.width, size.height], [2048, 682], "default brand image loads with its actual PNG dimensions")
    ok(size.ratio > 2.9 && size.ratio < 3.1, "default brand image keeps its natural aspect ratio")
    ok(size.source.endsWith("travigo-pms-logo.png"), "default branding uses the repository asset")
  }
  if (!baseline) await primaryContrast()
  if (!baseline && ["finance", "cashier"].includes(item.id)) {
    eq(await main.getByRole("button", { name: tr("New booking", lang), exact: true }).count(), 0, "Finance/Cashier content has no unrelated booking row")
    await bookingMenu(lang, true)
  }
  if (!baseline && width === 1440) {
    await side().waitFor()
    if (item.id === "finance") {
      const image = await side().locator(".pms-sidebar-brand img").first().boundingBox(), sidebar = await side().boundingBox()
      ok(image && sidebar && image.y >= sidebar.y - 1, "long Finance accordion leaves the entire default brand image inside the sidebar")
    }
    const nav = side().getByRole("navigation").first()
    const links = await nav.locator('a[href^="/"]').evaluateAll((all) => all.map((a) => a.getAttribute("href")))
    eq(new Set(links).size, links.length, "navigation routes are not duplicated")
    const active = nav.locator('a[aria-current="page"]')
    eq(await active.count(), 1, "one active route in desktop navigation")
    await readable(active, "active navigation")
    const expanded = side().locator('[data-nav-group][aria-expanded="true"]')
    ok(await expanded.count() <= 1, "at most one group expanded")
    const group = await active.evaluate((e) => e.closest('[id]')?.id || "")
    ok((await active.getAttribute("href")) === item.path, "active route agrees with the actual screen")
    void group
  }
}
async function navigationContracts() {
  const nav = side().getByRole("navigation").first()
  const pinned = await nav.locator(':scope > div').first().locator('a[href]').evaluateAll((all) => all.map((a) => a.getAttribute("href")))
  const all = [...pinned], groups = nav.locator('[data-nav-group]')
  const controls = await groups.evaluateAll((all) => all.map((button) => button.getAttribute("aria-controls")))
  eq(new Set(controls).size, controls.length, "each desktop group controls a distinct submenu")
  let previous
  for (let index = 0; index < await groups.count(); index++) {
    const group = groups.nth(index), id = await group.getAttribute("aria-controls")
    ok(Boolean(await group.getAttribute("aria-label")), "navigation group has an accessible name")
    if (await group.getAttribute("aria-expanded") !== "true") await group.click()
    const panel = page.locator('[id="' + id + '"]'); await panel.waitFor()
    eq(await nav.locator('[data-nav-group][aria-expanded="true"]').count(), 1, "exploring a group opens only that submenu")
    if (previous && previous !== id) eq(await page.locator('[id="' + previous + '"]').count(), 0, "closed submenu leaves the DOM and keyboard order")
    all.push(...await panel.locator('a[href]').evaluateAll((links) => links.map((a) => a.getAttribute("href"))))
    previous = id
  }
  eq(new Set(all).size, all.length, "all permitted navigation destinations are deduplicated across pinned links and every group")
  ok(all.includes("/tape") && all.includes("/hotel-finance") && all.includes("/cashier"), "full capability actor exposes Tape, Finance and Cashier")
  await visit(routes[0])
}
async function compactAlerts(lang) {
  const trigger = side().getByRole("button", { name: tr("Alerts and sound", lang), exact: true })
  const panel = page.getByRole("dialog", { name: tr("Alerts and sound", lang), exact: true })
  await trigger.click(); await panel.waitFor(); await settled()
  const bounds = await panel.boundingBox()
  ok(bounds.x >= 0 && bounds.y >= 0 && bounds.x + bounds.width <= 1441 && bounds.y + bounds.height <= 1001, "compact alerts popover stays in the viewport")
  ok(await panel.evaluate((e) => e.contains(document.activeElement)), "compact alerts receives keyboard focus")
  await screenshot(lang + "-compact-alerts-1440")
  await page.keyboard.press("Escape"); await panel.waitFor({ state: "detached" })
  ok(await trigger.evaluate((e) => e === document.activeElement), "alerts Escape restores trigger focus")
  await trigger.click(); await panel.waitFor()
  await page.locator("main").getByRole("heading").first().click()
  await panel.waitFor({ state: "detached" })
  const restored = await trigger.evaluate(async (e) => { for (let i = 0; i < 20; i++) { if (e === document.activeElement) return true; await new Promise((resolve) => setTimeout(resolve, 25)) } return false })
  if (!restored) diagnostics.outsideFocus = await page.evaluate(() => document.activeElement?.outerHTML.slice(0, 1000))
  ok(restored, "alerts outside click restores trigger focus")
  await trigger.click(); await panel.waitFor()
  await toggle().click(); await panel.waitFor({ state: "detached" }); await settled()
  eq(await toggle().getAttribute("aria-expanded"), "true", "outside header control keeps its intended action")
  ok(await toggle().evaluate((e) => e === document.activeElement), "interactive outside click keeps focus on its clicked control")
  await toggle().click(); await settled()
  await trigger.click(); await panel.waitFor()
  await page.setViewportSize({ width: 390, height: 844 }); await panel.waitFor({ state: "detached" })
  await page.setViewportSize({ width: 1440, height: 1000 }); await settled()
  assertions++ // resizing away from its hidden compact trigger closes the popover
}
async function desktopNavigation(lang) {
  await visit(routes[0]); await toggle().waitFor()
  await navigationContracts()
  eq(await toggle().getAttribute("aria-expanded"), "true", "desktop starts expanded in a fresh context")
  await screenshot(lang + "-sidebar-expanded-1440")
  const wide = (await side().boundingBox()).width
  await toggle().focus(); await page.keyboard.press("Enter"); await settled()
  eq(await toggle().getAttribute("aria-expanded"), "false", "header toggle works with Enter")
  const narrow = (await side().boundingBox()).width
  ok(narrow < wide - 50, "desktop collapse reduces sidebar width")
  ok(/sidebar|navigation/i.test((await toggle().getAttribute("aria-label")) || "") || lang === "th", "toggle has an accessible name")
  await page.reload(); await side().waitFor(); await settled()
  await screenshot(lang + "-sidebar-collapsed-1440")
  const nav = side().getByRole("navigation").first()
  await nav.locator('a[href="/reservations"]').click(); await page.waitForURL("**/reservations")
  await page.locator("main").getByText("SYNTH-RES-1001", { exact: false }).first().waitFor()
  const today = nav.locator('a[href="/"]')
  await today.focus(); await page.keyboard.press("Tab"); await page.keyboard.press("Shift+Tab"); await settled()
  const tooltip = today.locator(".pms-nav-tooltip")
  eq(await tooltip.evaluate((e) => Number(getComputedStyle(e).opacity)), 1, "collapsed pinned link reveals its visual tooltip on keyboard focus")
  const tooltipBounds = await tooltip.boundingBox()
  ok(tooltipBounds && tooltipBounds.x >= 0 && tooltipBounds.y >= 0 && tooltipBounds.x + tooltipBounds.width <= 1441 && tooltipBounds.y + tooltipBounds.height <= 1001, "collapsed pinned tooltip stays inside the viewport")
  await page.keyboard.press("Enter"); await page.waitForURL(origin + "/")
  await page.locator("main").getByText("Emma Rivers", { exact: false }).first().waitFor({ state: "attached" })
  await page.locator("main").getByRole("heading", { name: tr("Front Desk Overview", lang), exact: true }).waitFor()
  eq(await today.getAttribute("aria-current"), "page", "collapsed Today link navigates by keyboard and becomes active")
  await compactAlerts(lang)
  console.log("pms-design-check: compact Alerts static/interactive outside, Escape, focus and resize passed (" + lang + ")")
  eq(await toggle().getAttribute("aria-expanded"), "false", "desktop collapse persists through reload")
  eq(await page.evaluate(() => localStorage.getItem("kamra-theme")), "light", "collapse leaves theme untouched")
  await page.setViewportSize({ width: 390, height: 844 })
  await mobileToggle().click(); await drawer().waitFor(); await settled()
  ok((await drawer().locator("aside").first().boundingBox()).width > narrow + 60, "mobile drawer is independent of desktop compact width")
  await page.keyboard.press("Escape"); await drawer().waitFor({ state: "detached" })
  await page.setViewportSize({ width: 1440, height: 1000 }); await settled()
  eq(await toggle().getAttribute("aria-expanded"), "false", "mobile drawer leaves desktop collapse preference unchanged")
  await page.goto(origin + "/settings/appearance")
  const select = page.getByText(tr("Theme", lang), { exact: true }).locator("..").locator("select"); await select.waitFor()
  await select.selectOption("hybrid"); await select.selectOption("light")
  eq(await toggle().getAttribute("aria-expanded"), "false", "theme changes leave desktop collapse preference unchanged")
  await toggle().focus(); await page.keyboard.press("Space"); await settled()
  eq(await toggle().getAttribute("aria-expanded"), "true", "header toggle works with Space")
  const hoverGroup = side().locator('[data-nav-group="housekeeping"]')
  const normal = await colors(hoverGroup); await hoverGroup.hover(); await settled()
  const hovered = await colors(hoverGroup)
  await readable(hoverGroup, "hovered navigation group")
  ok(JSON.stringify(normal.background) !== JSON.stringify(hovered.background) || JSON.stringify(normal.foreground) !== JSON.stringify(hovered.foreground), "navigation group has visible hover feedback")
  const finance = side().locator('[data-nav-group="finance"]')
  await finance.focus(); const initial = await finance.getAttribute("aria-expanded"); await page.keyboard.press("Enter")
  eq(await finance.getAttribute("aria-expanded"), initial === "true" ? "false" : "true", "group toggles with Enter")
  await page.keyboard.press("Space"); eq(await finance.getAttribute("aria-expanded"), initial, "group toggles with Space")
  if (initial !== "true") await finance.click()
  const financeLink = side().locator('a[href="/hotel-finance"]')
  await financeLink.waitFor({ state: "visible" }); await financeLink.click(); await page.waitForURL("**/hotel-finance")
  await page.locator("main").getByText("SYNTH-DESIGN-FINANCE-DIGEST", { exact: false }).waitFor()
  eq(await finance.getAttribute("aria-expanded"), "true", "route opens its parent group")
  await financeLink.focus(); await page.keyboard.press("Tab"); await page.keyboard.press("Shift+Tab")
  const focused = await colors(financeLink)
  ok((focused.outline !== "none" && focused.outlineWidth >= 1) || focused.shadow !== "none", "keyboard navigation has a visible focus indicator")
  ok(contrast(focused.outlineColor, focused.surrounding) >= 3, "navigation focus outline contrast is at least 3:1")
  await toggle().click(); await settled(); await finance.click()
  await financeLink.waitFor({ state: "visible" })
  ok(await page.locator(".pms-nav-flyout").evaluate((e) => e.contains(document.activeElement)), "compact group moves keyboard focus into its flyout")
  await page.keyboard.press("Escape"); await page.locator(".pms-nav-flyout").waitFor({ state: "detached" })
  ok(await finance.evaluate((e) => e === document.activeElement), "compact group Escape restores trigger focus")
  await finance.click()
  const collapsedCashier = side().locator('a[href="/cashier"]')
  await collapsedCashier.waitFor({ state: "visible" }); await collapsedCashier.click(); await page.waitForURL("**/cashier")
  await page.locator("main").getByText("Front Desk Counter", { exact: false }).first().waitFor()
  assertions++ // a different child route proves real navigation from the compact flyout
  if ((await toggle().getAttribute("aria-expanded")) !== "true") await toggle().click()
  await settled()
}
async function mobileNavigation(lang, width) {
  await visit(routes[0])
  const opener = mobileToggle()
  await opener.focus(); await page.keyboard.press("Enter"); await drawer().waitFor(); await settled()
  const dialog = drawer()
  eq(await dialog.getAttribute("role"), "dialog", "mobile navigation is an announced dialog")
  eq(await dialog.getAttribute("aria-modal"), "true", "mobile navigation is modal")
  ok(await dialog.evaluate((e) => e.contains(document.activeElement)), "opening the drawer moves focus inside")
  for (let i = 0; i < 8; i++) { await page.keyboard.press("Tab"); ok(await dialog.evaluate((e) => e.contains(document.activeElement)), "drawer traps keyboard focus") }
  const focusables = 'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex="0"]'
  await dialog.evaluate((e, selector) => {
    const items = [...e.querySelectorAll(selector)].filter((item) => item.getClientRects().length && item.tabIndex >= 0)
    items.at(-1).focus()
  }, focusables)
  await page.keyboard.press("Tab")
  ok(await dialog.evaluate((e, selector) => {
    const items = [...e.querySelectorAll(selector)].filter((item) => item.getClientRects().length && item.tabIndex >= 0)
    return document.activeElement === items[0]
  }, focusables), "Tab from the last drawer control wraps to the first")
  await page.keyboard.press("Shift+Tab")
  ok(await dialog.evaluate((e, selector) => {
    const items = [...e.querySelectorAll(selector)].filter((item) => item.getClientRects().length && item.tabIndex >= 0)
    return document.activeElement === items.at(-1)
  }, focusables), "Shift+Tab from the first drawer control wraps to the last")
  await screenshot(lang + "-drawer-" + width)
  await page.keyboard.press("Escape"); await dialog.waitFor({ state: "detached" })
  ok(await opener.evaluate((e) => e === document.activeElement), "Escape restores focus to menu toggle")
  await opener.click(); await drawer().waitFor()
  await drawer().getByRole("button", { name: tr("Close", lang), exact: true }).click(); await drawer().waitFor({ state: "detached" })
  ok(await opener.evaluate((e) => e === document.activeElement), "close button restores focus")
  await opener.click(); await drawer().waitFor()
  await page.mouse.click(width - 4, 80); await drawer().waitFor({ state: "detached" })
  ok(await opener.evaluate((e) => e === document.activeElement), "backdrop dismissal restores focus")
  await opener.click(); await drawer().waitFor()
  await page.setViewportSize({ width: 1440, height: 1000 }); await drawer().waitFor({ state: "detached" })
  eq(await page.locator("body").evaluate((e) => e.style.overflow === "hidden"), false, "resize releases the drawer's scroll lock")
  eq(await page.locator("main").evaluate((e) => e.inert), false, "resize releases the main content's inert state")
  await page.setViewportSize({ width, height: 844 })
  await opener.click(); await drawer().waitFor(); await drawer().locator('a[href="/reservations"]').click()
  await page.waitForURL("**/reservations"); await drawer().waitFor({ state: "detached" })
  ok(await opener.evaluate((e) => e === document.activeElement), "navigation closes drawer and restores focus")
}
async function bookingMenu(lang, allowed) {
  const account = page.getByRole("button", { name: tr("Account menu", lang), exact: true })
  await account.click(); await page.getByRole("menu").waitFor()
  const booking = page.locator(".pms-booking-menu-item")
  eq(await booking.count(), allowed ? 1 : 0, "account menu booking item follows handle_stays permission")
  if (allowed) ok(await booking.isVisible(), "Light account menu keeps global booking available")
  await account.click(); await page.getByRole("menu").waitFor({ state: "detached" })
}
async function deniedBookingMenu() {
  for (const width of [1440, 390]) {
    const context = await contextFor("en", width, { denyBooking: true }); page = await context.newPage()
    page.on("pageerror", (e) => diagnostics.errors.push(e.message))
    await page.clock.setFixedTime(new Date(DATE + "T08:00:00Z")); await visit(routes.find((item) => item.id === "finance"))
    await bookingMenu("en", false)
    eq(await page.locator("header .pms-global-booking").count(), 0, "denied handle_stays actor has no global booking control despite its admin roles")
    await context.close()
  }
}
async function tenantBranding() {
  const logo = "data:image/svg+xml," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="80" height="80" viewBox="0 0 80 80"><rect width="80" height="80" rx="12" fill="#0b6b5d"/><text x="40" y="50" fill="white" font-size="28" text-anchor="middle">SF</text></svg>')
  const context = await contextFor("en", 1440, { brandLogo: logo }); page = await context.newPage()
  page.on("pageerror", (e) => diagnostics.errors.push(e.message))
  await page.clock.setFixedTime(new Date(DATE + "T08:00:00Z")); await visit(routes[0])
  const tenantLogo = side().locator(".pms-sidebar-brand img").first()
  eq(await tenantLogo.getAttribute("src"), logo, "tenant-provided logo remains the selected desktop image")
  eq(await tenantLogo.evaluate(async (e) => { await e.decode(); return e.naturalWidth }), 80, "synthetic tenant logo loads")
  ok(await side().getByText("Sora Design Hotel", { exact: true }).isVisible(), "tenant name remains visible with its override logo")
  await page.setViewportSize({ width: 390, height: 844 }); await mobileToggle().click(); await drawer().waitFor(); await settled()
  eq(await drawer().locator("img").first().getAttribute("src"), logo, "tenant override remains the mobile drawer image")
  ok(await drawer().getByText("Sora Design Hotel", { exact: true }).isVisible(), "mobile drawer preserves the tenant name")
  await page.keyboard.press("Escape"); await context.close()
}
async function restrictedNavigation() {
  const context = await contextFor("en", 1440, { restricted: true }); page = await context.newPage()
  page.on("pageerror", (e) => diagnostics.errors.push(e.message))
  await page.clock.setFixedTime(new Date(DATE + "T08:00:00Z")); await visit(routes[0])
  eq(await side().locator('a[href="/tape"]').count(), 0, "missing Room:view_tape permission hides the pinned Tape route")
  eq(await side().locator('[data-nav-group="finance"]').count(), 0, "missing Property:app_finance permission hides Finance navigation")
  const financialReads = () => diagnostics.methods.filter((method) => /kamra\.(ota_finance|hotel_finance)/.test(method)).length
  const before = financialReads()
  await page.goto(origin + "/hotel-finance")
  await page.locator("main").getByText("You do not have access to hotel finance.", { exact: false }).waitFor()
  eq(financialReads(), before, "denied direct Finance route never requests private financial fixtures")
  await context.close()
}
async function themeSmoke() {
  const context = await contextFor("en", 1440); page = await context.newPage()
  page.on("pageerror", (e) => diagnostics.errors.push(e.message)); await page.clock.setFixedTime(new Date(DATE + "T08:00:00Z"))
  await page.goto(origin + "/settings/appearance")
  const select = page.getByText("Theme", { exact: true }).locator("..").locator("select"); await select.waitFor()
  for (const mode of ["dark", "hybrid"]) {
    await select.selectOption(mode); await page.reload(); await select.waitFor()
    eq(await select.inputValue(), mode, "saved " + mode + " still loads")
    await visit(routes[0])
    ok(luminance((await colors(page.locator("header.pms-chrome"))).background) < .15, mode + " header remains dark")
    const mainDark = luminance((await colors(page.locator("main").first())).background) < .15
    eq(mainDark, mode === "dark", mode + " central palette remains correct")
    ok(await page.locator("header .pms-global-booking").isVisible(), mode + " preserves the existing header booking control")
    const account = page.getByRole("button", { name: "Account menu", exact: true })
    await account.click(); await page.getByRole("menu").waitFor()
    eq(await page.locator(".pms-booking-menu-item").isVisible(), false, mode + " hides the Light-only account booking item")
    await account.click(); await page.getByRole("menu").waitFor({ state: "detached" })
    await page.goto(origin + "/settings/appearance"); await select.waitFor()
  }
  await context.close()
}
try {
  await startServer()
  browser = await chromium.launch({ ...(process.env.PMS_DESIGN_CHROMIUM ? { executablePath: process.env.PMS_DESIGN_CHROMIUM } : {}), headless: true, args: ["--no-sandbox", "--disable-dev-shm-usage"] })
  diagnostics.browser = browser.version()
  for (const lang of paletteOnly || onlyRoute ? ["en"] : ["en", "th"]) for (const width of onlyRoute ? [onlyWidth] : paletteOnly ? [1440] : [1440, 390, 320]) {
    const context = await contextFor(lang, width); page = await context.newPage()
    page.on("pageerror", (e) => diagnostics.errors.push(e.message))
    await page.clock.setFixedTime(new Date(DATE + "T08:00:00Z"))
    for (const item of onlyRoute ? routes.filter((item) => item.path === onlyRoute) : paletteOnly ? routes.filter((item) => ["room-board", "tape"].includes(item.id)) : routes) { await visit(item); await pageChecks(lang, width, item); await screenshot(lang + "-" + item.id + "-" + width) }
    if (!baseline && !paletteOnly && !onlyRoute) { if (width === 1440) await desktopNavigation(lang); else await mobileNavigation(lang, width) }
    await context.close()
    console.log("pms-design-check: " + variant + " " + lang + "/" + width + " complete")
  }
  if (!baseline && !paletteOnly && !onlyRoute) { await deniedBookingMenu(); await tenantBranding(); await restrictedNavigation(); await themeSmoke() }
  eq(diagnostics.unexpectedApi, [], "all API requests stay within explicit read-only fixtures")
  eq(diagnostics.unexpectedMutations, [], "no mutation or non-API network write is allowed")
  eq(diagnostics.errors, [], "actual routes have no uncaught application errors")
  mkdirSync(artifacts, { recursive: true }); writeFileSync(path.join(artifacts, variant + "-results.json"), JSON.stringify({ assertions, ...diagnostics }, null, 2))
  console.log("pms-design-check (" + variant + "): " + assertions + " assertions passed; " + (onlyRoute ? onlyRoute + " route diagnostic" : paletteOnly ? "baseline Room Board/Tape semantic palette" : "real AppShell, Today/Reservations/Room Board/Tape/Finance/Cashier, 1440/390/320, Thai/English") + ", isolated synthetic HTTP only")
} catch (error) {
  mkdirSync(artifacts, { recursive: true })
  if (page) { await page.screenshot({ path: path.join(artifacts, variant + "-failure.png"), fullPage: false }).catch(() => undefined) }
  console.error("pms-design-check failure", JSON.stringify({ assertions, ...diagnostics, palettes: Object.keys(diagnostics.palettes), methods: [...new Set(diagnostics.methods)], body: page ? (await page.locator("body").innerText().catch(() => "")).slice(0, 8000) : "", url: page?.url(), server: serverOutput.slice(-2000) }, null, 2))
  throw error
} finally {
  if (browser) await browser.close()
  if (vite) vite.kill("SIGTERM")
  if (server) await new Promise((resolve) => server.close(resolve))
}
