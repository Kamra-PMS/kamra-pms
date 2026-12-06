import { spawn } from "node:child_process"
import { mkdirSync } from "node:fs"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"

const frontend = fileURLToPath(new URL("..", import.meta.url))
const outDir = fileURLToPath(new URL("../../docs/tape-front-desk/after", import.meta.url))
mkdirSync(outDir, { recursive: true })

const port = Number(process.env.TAPE_UI_PORT || 4197)
const origin = `http://127.0.0.1:${port}`
const pause = (ms) => new Promise((r) => setTimeout(r, ms))

function isoOffset(days) {
  const d = new Date()
  d.setDate(d.getDate() + days)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
}

const d0 = isoOffset(0)
const d1 = isoOffset(1)
const d3 = isoOffset(3)
const d5 = isoOffset(5)

function buildDataset(roomCount = 8, dayCount = 15) {
  const dates = Array.from({ length: dayCount }, (_, i) => isoOffset(i))
  const rooms = []
  for (let i = 0; i < roomCount; i++) {
    const isSuite = i >= 6
    const rt = isSuite ? "RT-SUITE" : "RT-STD"
    const rtName = isSuite ? "Suite" : "Standard"
    const num = String(101 + i)
    const room = {
      name: `RM-${num}`,
      room_number: num,
      room_type: rt,
      room_type_name: rtName,
      floor: String(Math.floor(i / 4) + 1),
      housekeeping_status: i === 2 ? "Dirty" : i === 3 ? "Out of Order" : "Clean",
      bookings: [],
      blocks: [],
    }
    if (i === 0) {
      room.bookings.push({
        name: "RES-DAILY-1",
        room: room.name,
        room_type: rt,
        guest_name: "Alice Daily",
        status: "Confirmed",
        check_in_date: d1,
        check_out_date: d3,
        is_day_use: 0,
        vip: 0,
        source: "Direct",
      })
    }
    if (i === 1) {
      room.blocks.push({
        name: "BLK-MONTHLY-1",
        reason: "Other",
        from_date: d0,
        to_date: d5,
        apartment_lease: "LEASE-01",
        lease_tenant: "Somchai Monthly",
        category: "monthly",
      })
    }
    rooms.push(room)
  }
  const roomTypeSummary = [
    {
      room_type: "RT-STD",
      room_type_name: "Standard",
      total_rooms: rooms.filter((r) => r.room_type === "RT-STD").length,
      dates: dates.map((dt) => ({
        date: dt,
        sellable: 3,
        unassigned_bookings: 0,
        unassigned_monthly_quota: 0,
        monthly_quota: 0,
        monthly_assigned: 0,
      })),
    },
    {
      room_type: "RT-SUITE",
      room_type_name: "Suite",
      total_rooms: rooms.filter((r) => r.room_type === "RT-SUITE").length,
      dates: dates.map((dt) => ({
        date: dt,
        sellable: 2,
        unassigned_bookings: 0,
        unassigned_monthly_quota: 0,
        monthly_quota: 0,
        monthly_assigned: 0,
      })),
    },
  ]
  const position = dates.map((dt) => ({
    date: dt,
    sold: 2,
    capacity: roomCount,
    sellable: 5,
    occupancy: 25,
    limit: roomCount,
    overbooked: false,
    premium_pct: 0,
    min_rate: 0,
  }))
  return {
    start: d0,
    days: dayCount,
    dates,
    rooms,
    position,
    conflicts: [],
    unassigned_by_type: {},
    room_type_summary: roomTypeSummary,
    monthly_quotas: [],
  }
}

let vite
let browser
try {
  vite = spawn(
    process.execPath,
    [fileURLToPath(new URL("../node_modules/vite/bin/vite.js", import.meta.url)), "--host", "127.0.0.1", "--port", String(port), "--strictPort"],
    { cwd: frontend, stdio: ["ignore", "pipe", "pipe"] },
  )
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(origin)).ok) break
    } catch {}
    await pause(100)
  }
  const dataset = buildDataset()
  browser = await chromium.launch({ channel: process.env.TAPE_BROWSER_CHANNEL || "chrome", headless: true })
  const page = await browser.newPage({ viewport: { width: 1366, height: 900 } })
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url())
    if (url.origin !== origin) return route.abort()
    if (!url.pathname.startsWith("/api/")) return route.continue()
    const method = url.pathname.replace(/^\/api\/method\//, "")
    let body = {}
    try { body = route.request().postDataJSON() || {} } catch {
      for (const [k, v] of url.searchParams.entries()) body[k] = v
    }
    const ok = (message) => route.fulfill({ json: { message } })
    if (method === "kamra.api.whoami") return ok({ user: "desk@example.invalid", full_name: "Desk", roles: ["Front Desk", "Hotel Admin", "System Manager"] })
    if (method === "kamra.api.my_properties") return ok([{ name: "SYNTH-HOTEL", property_name: "Synth Hotel", city: "Bangkok" }])
    if (method === "kamra.api.enabled_modules") return ok([])
    if (method === "kamra.languages.enabled_ui_languages") return ok({ enabled: ["en", "th"] })
    if (method === "kamra.api.property_locale") {
      return ok({ currency: "THB", currency_symbol: "฿", locale: "th-TH", tax_label: "VAT", tax_id_label: "Tax ID", tax_rates: [7], id_types: [], id_type_hints: {}, payment_modes: ["Cash"], instant_payment_modes: [], outlet_payment_modes: ["Cash"], default_nationality: "Thailand", adult_age: 18, minor_ids: "foreign", integrations: {} })
    }
    if (method === "kamra.api.cashier_pin_status") return ok({ required: false, has_pin: false, must_reset: false, locked: false, unlocked: true })
    if (method === "kamra.notifications.bell") return ok({ modules: ["front-desk"], unread: 0, items: [] })
    if (method === "kamra.public_api.site_info") return ok({ demo_mode: false, version: "test", brand_name: "Synth Hotel", brand_logo: null })
    if (method === "kamra.onboarding.setup_checklist") return ok({ percent: 100, done: 1, total: 1 })
    if (method === "kamra.apps.my_apps") return ok([])
    if (method === "kamra.assistant.assistant_status") return ok({ enabled: false })
    if (method === "kamra.api.tape_chart") return ok(dataset)
    if (method === "kamra.api.tape_chart_hourly") return ok({ date: d0, start_hour: 6, end_hour: 22, rooms: dataset.rooms, unassigned_by_type: {}, room_type_summary: dataset.room_type_summary })
    if (method === "kamra.api.booking_options") {
      return ok({
        property: { sell_message: null, free_cancel_days: 1, cancellation_fee: "None", no_show_charge: "None", deposit_pct: 0, country: "Thailand", pets_allowed: 0, pet_charge: 0, pet_charge_basis: "Per night", checkin_time: "14:00", checkout_time: "12:00" },
        room_types: [
          { name: "RT-STD", room_type_name: "Standard", base_price: 1000, adults_capacity: 2, children_capacity: 1 },
          { name: "RT-SUITE", room_type_name: "Suite", base_price: 2000, adults_capacity: 3, children_capacity: 2 },
        ],
        meal_plans: [], rate_plans: [], companies: [], travel_agents: [], experiences: [], ota_channels: [], can_set_rate: false,
      })
    }
    if (method === "kamra.rates.rate_options") return ok({ nights: [], plans: [], tax_inclusive: false })
    if (method === "kamra.api.get_quote") {
      const nights = Math.max(1, Math.round((new Date(body.check_out_date) - new Date(body.check_in_date)) / 86400000))
      return ok({ nights, nightly: [], room_total: 1000 * nights, meal_total: 0, discount: 0, tax_percent: 7, tax_amount: Math.round(1000 * nights * 0.07), amount_after_tax: Math.round(1000 * nights * 1.07), available: 5 })
    }
    if (method === "kamra.api.guest_search") return ok([])
    if (method === "kamra.api.guest_alert") return ok({ blacklisted: 0 })
    if (method === "kamra.api.check_room_bookable") return ok({ available: true, sellable: 3, reason: null })
    if (method === "kamra.api.create_booking") return ok({ reservation: "RES-NEW-1", room: body.room || "RM-105", room_number: "105" })
    return ok({})
  })
  await page.addInitScript(() => {
    localStorage.setItem("kamra_property", "SYNTH-HOTEL")
    localStorage.setItem("kamra-lang", "th")
  })

  await page.goto(`${origin}/tape`)
  await page.getByTestId("tape-grid-scroll").waitFor()
  await page.screenshot({ path: `${outDir}/tape-desktop.png`, fullPage: false })

  for (const width of [320, 375, 390]) {
    await page.setViewportSize({ width, height: 720 })
    await pause(200)
    await page.screenshot({ path: `${outDir}/tape-mobile-${width}.png`, fullPage: false })
  }

  await page.setViewportSize({ width: 390, height: 720 })
  await page.locator(`[data-cell-room="RM-105"][data-cell-date="${d1}"]`).click()
  await page.getByRole("dialog").waitFor()
  await page.getByTestId("tape-booking-lock").waitFor()
  await page.screenshot({ path: `${outDir}/booking-mobile-390.png`, fullPage: false })
  await page.getByPlaceholder(/Type to find|พิมพ์/).fill("แขกทดสอบ")
  await page.getByRole("dialog").getByRole("textbox", { name: /Phone|โทรศัพท์/ }).fill("812345678")
  await page.getByPlaceholder(/Type to find|พิมพ์/).focus()
  await pause(200)
  await page.screenshot({ path: `${outDir}/booking-mobile-keyboard-sim.png`, fullPage: false })

  await page.setViewportSize({ width: 1366, height: 900 })
  await page.keyboard.press("Escape")
  await page.locator(`[data-cell-room="RM-105"][data-cell-date="${d1}"]`).click()
  await page.getByRole("dialog").waitFor()
  await page.screenshot({ path: `${outDir}/booking-desktop.png`, fullPage: false })

  console.log("Wrote screenshots to", outDir)
} finally {
  if (browser) await browser.close()
  if (vite) vite.kill()
}
