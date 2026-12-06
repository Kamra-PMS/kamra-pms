import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"

const frontend = fileURLToPath(new URL("..", import.meta.url))
const port = Number(process.env.TAPE_UI_PORT || 4196)
const origin = `http://127.0.0.1:${port}`

const pause = (ms) => new Promise((r) => setTimeout(r, ms))

function isoOffset(days) {
  const d = new Date()
  d.setDate(d.getDate() + days)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
}

const d0 = isoOffset(0)
const d1 = isoOffset(1)
const d2 = isoOffset(2)
const d3 = isoOffset(3)
const d4 = isoOffset(4)
const d5 = isoOffset(5)
const d14 = isoOffset(14)

function buildDataset(roomCount = 4, dayCount = 15) {
  const dates = Array.from({ length: dayCount }, (_, i) => isoOffset(i))
  const rooms = []
  for (let i = 0; i < roomCount; i++) {
    const isSuite = i >= Math.ceil(roomCount * 0.7)
    const rt = isSuite ? "RT-SUITE" : "RT-STD"
    const rtName = isSuite ? "Suite" : "Standard"
    const num = String(101 + i)
    const room = {
      name: `RM-${num}`,
      room_number: num,
      room_type: rt,
      room_type_name: rtName,
      floor: String(Math.floor(i / 20) + 1),
      housekeeping_status: i === 2 ? "Out of Order" : "Clean",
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
    if (i === 3) {
      room.blocks.push({
        name: "BLK-HELD-1",
        reason: "VIP Hold",
        from_date: d2,
        to_date: d4,
        category: "held",
      })
    }
    rooms.push(room)
  }

  const unassignedByType = {
    "RT-STD": [
      {
        name: "RES-UNASSIGNED-1",
        room: null,
        room_type: "RT-STD",
        guest_name: "Unassigned Guest",
        status: "Confirmed",
        check_in_date: d1,
        check_out_date: d3,
        is_day_use: 0,
        vip: 0,
        source: "OTA",
      },
    ],
  }

  const stdTotal = rooms.filter((r) => r.room_type === "RT-STD").length
  const suiteTotal = rooms.filter((r) => r.room_type === "RT-SUITE").length

  const roomTypeSummary = [
    {
      room_type: "RT-STD",
      room_type_name: "Standard",
      total_rooms: stdTotal,
      dates: dates.map((dt) => ({
        date: dt,
        sellable: Math.max(0, stdTotal - 3),
        unassigned_bookings: dt >= d1 && dt < d3 ? 1 : 0,
        unassigned_monthly_quota: dt >= d0 && dt < d5 ? 2 : 0,
        monthly_quota: dt >= d0 && dt < d5 ? 3 : 0,
        monthly_assigned: dt >= d0 && dt < d5 ? 1 : 0,
      })),
    },
    ...(suiteTotal > 0
      ? [
          {
            room_type: "RT-SUITE",
            room_type_name: "Suite",
            total_rooms: suiteTotal,
            dates: dates.map((dt) => ({
              date: dt,
              sellable: suiteTotal,
              unassigned_bookings: 0,
              unassigned_monthly_quota: 0,
              monthly_quota: 0,
              monthly_assigned: 0,
            })),
          },
        ]
      : []),
  ]

  const position = dates.map((dt) => {
    const sellable = roomTypeSummary.reduce(
      (acc, rt) => acc + (rt.dates.find((x) => x.date === dt)?.sellable ?? 0),
      0,
    )
    return {
      date: dt,
      sold: Math.max(0, roomCount - sellable),
      capacity: roomCount,
      sellable,
      occupancy: roomCount ? Math.round(((roomCount - sellable) / roomCount) * 100) : 0,
      limit: roomCount,
      overbooked: false,
      premium_pct: 0,
      min_rate: 0,
    }
  })

  return {
    start: d0,
    days: dayCount,
    dates,
    rooms,
    position,
    conflicts: [],
    unassigned_by_type: unassignedByType,
    room_type_summary: roomTypeSummary,
    monthly_quotas: [
      {
        name: "MQ-01",
        property: "SYNTH-HOTEL",
        room_type: "RT-STD",
        room_type_name: "Standard",
        quota_rooms: 3,
        from_date: d0,
        to_date: d14,
        status: "Active",
        note: "Flexible monthly pool",
      },
    ],
  }
}

let vite
let browser
let serverOutput = ""

try {
  vite = spawn(
    process.execPath,
    [
      fileURLToPath(new URL("../node_modules/vite/bin/vite.js", import.meta.url)),
      "--host",
      "127.0.0.1",
      "--port",
      String(port),
      "--strictPort",
    ],
    { cwd: frontend, stdio: ["ignore", "pipe", "pipe"] },
  )
  vite.stdout.on("data", (d) => (serverOutput += d.toString()))
  vite.stderr.on("data", (d) => (serverOutput += d.toString()))
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(origin)).ok) break
    } catch {
      // starting
    }
    await pause(100)
  }

  browser = await chromium.launch({
    channel: process.env.TAPE_BROWSER_CHANNEL || "chrome",
    headless: true,
  })
  const page = await browser.newPage({ viewport: { width: 1366, height: 900 } })
  page.setDefaultTimeout(8000)
  const pageErrors = []
  page.on("pageerror", (e) => { pageErrors.push(e.message); console.error("PAGEERROR:", e.message) })
  page.on("console", (m) => { if (m.type() === "error") console.error("CONSOLE ERROR:", m.text()) })

  let dataset = buildDataset(6, 15)
  let createCalls = []
  let moveCalls = []
  let movePriceBumped = false
  let pricePreviewAmount = 2400

  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url())
    if (url.origin !== origin) return route.abort()
    if (!url.pathname.startsWith("/api/")) return route.continue()

    const method = url.pathname.replace(/^\/api\/method\//, "")
    let body = {}
    try {
      body = route.request().postDataJSON() || {}
    } catch {
      for (const [k, v] of url.searchParams.entries()) body[k] = v
    }
    const ok = (message) => route.fulfill({ json: { message } })

    if (method === "kamra.api.whoami") {
      return ok({
        user: "desk@example.invalid",
        full_name: "Desk Tester",
        roles: ["Front Desk", "Hotel Admin", "System Manager"],
      })
    }
    if (method === "kamra.api.my_properties") {
      return ok([{ name: "SYNTH-HOTEL", property_name: "Synth Hotel", city: "Bangkok" }])
    }
    if (method === "kamra.api.enabled_modules") return ok([])
    if (method === "kamra.languages.enabled_ui_languages") return ok({ enabled: ["en", "th"] })
    if (method === "kamra.api.property_locale") {
      return ok({
        currency: "THB",
        currency_symbol: "THB ",
        locale: "en-GB",
        tax_label: "VAT",
        tax_id_label: "Tax ID",
        tax_rates: [7],
        id_types: [],
        id_type_hints: {},
        payment_modes: ["Cash"],
        instant_payment_modes: [],
        outlet_payment_modes: ["Cash"],
        default_nationality: "Thailand",
        adult_age: 18,
        minor_ids: "foreign",
        integrations: {},
      })
    }
    if (method === "kamra.api.cashier_pin_status") {
      return ok({ required: false, has_pin: false, must_reset: false, locked: false, unlocked: true })
    }
    if (method === "kamra.notifications.bell") return ok({ modules: ["front-desk"], unread: 0, items: [] })
    if (method === "kamra.public_api.site_info") return ok({ demo_mode: false, version: "test", brand_name: "Synth Hotel", brand_logo: null })
    if (method === "kamra.onboarding.setup_checklist") return ok({ percent: 100, done: 1, total: 1 })
    if (method === "kamra.apps.my_apps") return ok([])
    if (method === "kamra.assistant.assistant_status") return ok({ enabled: false })
    if (method === "kamra.api.tape_chart") {
      const days = Math.min(Number(body.days || 15), 31)
      if (dataset.days !== days) {
        dataset = buildDataset(dataset.rooms.length || 6, days)
      }
      return ok(dataset)
    }
    if (method === "kamra.api.tape_chart_hourly") {
      return ok({
        date: body.date || d0,
        start_hour: 6,
        end_hour: 22,
        rooms: dataset.rooms.map((r) => ({
          ...r,
          bookings: r.bookings.map((b) => ({ ...b, overnight: 1 })),
        })),
        unassigned_by_type: dataset.unassigned_by_type,
        room_type_summary: dataset.room_type_summary,
      })
    }
    if (method === "kamra.monthly_quota.list_monthly_quotas") return ok(dataset.monthly_quotas)
    if (method === "kamra.api.booking_options") {
      return ok({
        property: {
          name: "SYNTH-HOTEL",
          property_name: "Synth Hotel",
          sell_message: null,
          free_cancel_days: 1,
          cancellation_fee: "None",
          no_show_charge: "None",
          deposit_pct: 0,
          country: "Thailand",
          pets_allowed: 0,
          pet_charge: 0,
          pet_charge_basis: "Per night",
          checkin_time: "14:00",
          checkout_time: "12:00",
        },
        room_types: [
          { name: "RT-STD", room_type_name: "Standard", base_price: 1000, adults_capacity: 2, children_capacity: 1 },
          { name: "RT-SUITE", room_type_name: "Suite", base_price: 2000, adults_capacity: 3, children_capacity: 2 },
        ],
        meal_plans: [],
        rate_plans: [],
        companies: [],
        travel_agents: [],
        experiences: [],
        ota_channels: [],
        can_set_rate: false,
      })
    }
    if (method === "kamra.rates.rate_options") {
      return ok({ nights: [], plans: [], tax_inclusive: false })
    }
    if (method === "kamra.api.get_quote") {
      const ci = new Date(body.check_in_date)
      const co = new Date(body.check_out_date)
      const nights = Math.max(1, Math.round((co - ci) / 86400000))
      return ok({
        nights,
        nightly: Array.from({ length: nights }, (_, i) => ({
          date: isoOffset(i),
          rate: 1000,
        })),
        room_total: 1000 * nights,
        meal_total: 0,
        discount: 0,
        tax_percent: 7,
        tax_amount: Math.round(1000 * nights * 0.07),
        amount_after_tax: Math.round(1000 * nights * 1.07),
        available: 5,
      })
    }
    if (method === "kamra.api.guest_search") return ok([])
    if (method === "kamra.api.guest_alert") return ok({ blacklisted: 0 })
    if (method === "kamra.deposits.deposit_status") {
      return ok({ required: 0, paid: 0, due: 0, lines: [] })
    }
    if (method === "kamra.api.check_room_bookable") {
      const target = dataset.rooms.find((r) => r.name === body.room)
      const okRoom = !!target && target.housekeeping_status !== "Out of Order"
      return ok({ available: okRoom, sellable: okRoom ? 3 : 0, reason: okRoom ? null : "room_occupied_or_blocked" })
    }
    if (method === "kamra.api.available_rooms") {
      return ok(
        dataset.rooms
          .filter((r) => r.room_type === body.room_type && r.housekeeping_status !== "Out of Order")
          .map((r) => ({ name: r.name, room_number: r.room_number, housekeeping_status: r.housekeeping_status })),
      )
    }
    if (method === "kamra.api.create_booking") {
      createCalls.push(body)
      return ok({ reservation: `RES-NEW-${createCalls.length}`, room: body.room || "RM-105", room_number: "105" })
    }
    if (method === "kamra.api.movable_rooms") {
      return ok(
        dataset.rooms.map((r) => ({
          name: r.name,
          room_number: r.room_number,
          room_type: r.room_type,
          room_type_name: r.room_type_name,
          floor: r.floor,
          housekeeping_status: r.housekeeping_status,
          free: r.housekeeping_status !== "Out of Order",
          same_type: r.room_type === "RT-STD",
          current: body.reservation === "RES-DAILY-1" && r.name === "RM-101",
        })),
      )
    }
    if (method === "kamra.api.room_move_preview") {
      return ok({
        same_type: body.new_room === "RM-105",
        new_room_type_name: body.new_room === "RM-106" ? "Suite" : "Standard",
        current_amount: 2000,
        new_amount: body.new_room === "RM-106" ? pricePreviewAmount : 2000,
        difference: body.new_room === "RM-106" ? pricePreviewAmount - 2000 : 0,
        auto_price: true,
        in_house: false,
        can_set_rate: false,
      })
    }
    if (method === "kamra.api.move_reservation") {
      moveCalls.push(body)
      if (body.reservation === "RES-DAILY-1" && body.new_room === "RM-106" && !movePriceBumped) {
        movePriceBumped = true
        pricePreviewAmount = 2600
        return route.fulfill({
          status: 417,
          json: {
            exc_type: "PriceConfirmationRequired",
            _server_messages: JSON.stringify([
              JSON.stringify({ message: "The stay total changed from 2,400.00 to 2,600.00 while confirming. Review the updated price and confirm again." }),
            ]),
          },
        })
      }
      if (body.reservation === "RES-UNASSIGNED-1") {
        dataset.unassigned_by_type["RT-STD"] = []
        const target = dataset.rooms.find((r) => r.name === body.new_room)
        if (target) {
          target.bookings.push({
            name: "RES-UNASSIGNED-1",
            room: target.name,
            room_type: target.room_type,
            guest_name: "Unassigned Guest",
            status: "Confirmed",
            check_in_date: d1,
            check_out_date: d3,
            is_day_use: 0,
          })
        }
      }
      return ok({ ok: true, room: body.new_room, room_type: "RT-SUITE" })
    }
    if (method === "kamra.rooms.rooms_board") {
      return ok({
        date: d0,
        rooms: dataset.rooms.map((r) => ({
          name: r.name,
          room_number: r.room_number,
          room_type: r.room_type,
          room_type_name: r.room_type_name,
          floor: r.floor,
          housekeeping_status: r.housekeeping_status,
          occupancy_status: r.bookings.length ? "Occupied" : "Vacant",
          stay: null,
          arrival: null,
          block: r.blocks[0] || null,
          task: null,
        })),
      })
    }
    return ok({})
  })

  await page.addInitScript(() => {
    localStorage.setItem("kamra_property", "SYNTH-HOTEL")
    localStorage.setItem("kamra-lang", "en")
  })

  // 1. Open Tape Chart (/tape) and verify categories, unassigned row, sellable, day spans
  await page.goto(`${origin}/tape`)
  await page.getByTestId("tape-grid-scroll").waitFor()
  assert.ok(await page.locator('[data-block-category="monthly"]').count() >= 1, "Monthly block rendered with category")
  assert.ok(await page.locator('[data-block-category="held"]').count() >= 1, "Held block rendered with category")
  assert.ok(await page.locator('[data-unassigned-row="RT-STD"]').count() === 1, "Unassigned row rendered for RT-STD")
  assert.ok(await page.getByTestId(`unassigned-mq-RT-STD-${d0}`).isVisible(), "Unassigned monthly quota badge shown")
  assert.ok(await page.getByTestId(`rt-sellable-RT-STD-${d0}`).isVisible(), "Sellable count shown")
  assert.ok(await page.getByTestId("tape-day-span").isVisible(), "Day span controls visible")
  await page.getByTestId("tape-span-7").click()
  await pause(200)
  assert.equal(dataset.days, 7, "7-day span reloads tape with 7 dates")
  await page.getByTestId("tape-span-15").click()
  await pause(200)
  assert.equal(dataset.days, 15, "15-day span restored")
  await page.getByTestId("tape-floor-filter").selectOption("1")
  await pause(100)
  assert.ok(await page.locator("[data-room]").count() >= 1, "Floor filter keeps rooms on floor 1")
  await page.getByTestId("tape-floor-filter").selectOption("")

  // 2. Drag empty cells on RM-105 from d1 -> d3 (checkout d3 = 2 nights) -> confirm booking
  const startCell = page.locator(`[data-cell-room="RM-105"][data-cell-date="${d1}"]`)
  const endCell = page.locator(`[data-cell-room="RM-105"][data-cell-date="${d3}"]`)
  const b1 = await startCell.boundingBox()
  const b3 = await endCell.boundingBox()
  await page.mouse.move(b1.x + b1.width / 2, b1.y + b1.height / 2)
  await page.mouse.down()
  await page.mouse.move(b3.x + b3.width / 2, b3.y + b3.height / 2, { steps: 5 })
  await page.mouse.up()

  await page.getByRole("dialog").waitFor()
  await page.getByTestId("tape-booking-lock").waitFor()
  assert.ok(await page.getByTestId("tape-locked-check-in").isVisible(), "Check-in locked from tape")
  const dialogText = await page.getByRole("dialog").innerText()
  assert.ok(dialogText.includes("105"), "BookingDialog prefilled room 105")
  await page.getByPlaceholder("Type to find or create").fill("Tape Guest")
  await page.getByRole("dialog").getByLabel("Phone", { exact: true }).fill("812345678")
  await page.getByRole("button", { name: /Confirm booking/i }).click()
  await page.getByText(/Booked · RES-NEW-/i).waitFor()
  assert.equal(createCalls.length, 1, "Confirm creates exactly one booking")
  assert.equal(createCalls[0].room, "RM-105", "Pinned room sent on create_booking")
  await page.getByRole("button", { name: /^Done$/i }).click()
  await pause(150)

  // 2b. Cancel path still creates 0 additional bookings
  await startCell.click()
  await page.getByRole("dialog").waitFor()
  await page.keyboard.press("Escape")
  await pause(150)
  assert.equal(createCalls.length, 1, "Cancelling Create Reservation creates no extra bookings")

  // 3. Keyboard cell menu + keyboard range selection (Shift+ArrowRight -> Enter)
  await startCell.focus()
  await page.keyboard.press("Enter")
  await page.getByTestId("tape-cell-menu").waitFor()
  await page.keyboard.press("Escape")
  assert.equal(await page.getByTestId("tape-cell-menu").count(), 0, "Escape closes keyboard cell menu")

  await startCell.focus()
  await page.keyboard.down("Shift")
  await page.keyboard.press("ArrowRight")
  await page.keyboard.press("ArrowRight")
  await page.keyboard.up("Shift")
  await page.getByTestId("tape-range-preview").waitFor()
  const previewText = await page.getByTestId("tape-range-preview").innerText()
  assert.ok(previewText.includes("2 nights"), `Expected 2 nights in range preview, got: ${previewText}`)
  await page.keyboard.press("Enter")
  await page.getByRole("dialog").waitFor()
  await page.keyboard.press("Escape")

  // 4. Drag existing booking bar RES-DAILY-1 to Suite room RM-106 -> price changes during confirm -> re-confirm succeeds
  const stayBar = page.locator('[data-stay="RES-DAILY-1"]')
  const targetRow = page.locator('[data-room="RM-106"]')
  const barBox = await stayBar.boundingBox()
  const rowBox = await targetRow.boundingBox()
  await page.mouse.move(barBox.x + barBox.width / 2, barBox.y + barBox.height / 2)
  await page.mouse.down()
  await page.mouse.move(barBox.x + barBox.width / 2, rowBox.y + rowBox.height / 2, { steps: 6 })
  await page.mouse.up()

  await page.getByRole("dialog", { name: "Change room" }).waitFor()
  await page.getByRole("button", { name: /Move to 106/ }).click()
  // Server bumped price from 2,400 to 2,600 -> re-confirm banner must appear!
  await page.getByText(/Price changed while confirming/).waitFor()
  assert.equal(moveCalls.length, 1, "First move attempt was rejected due to stale price")
  await page.getByRole("button", { name: /Confirm updated price & move to 106/ }).click()
  await pause(200)
  assert.equal(moveCalls.length, 2, "Second confirm sent updated expected_amount and succeeded")
  assert.equal(moveCalls[1].expected_amount, 2600, "Second confirm passed refreshed expected_amount")

  // 5. Assign unassigned reservation -> moves to real room row
  await page.locator('[data-unassigned-stay="RES-UNASSIGNED-1"]').click()
  const assignDialog = page.getByRole("dialog", { name: "Change room" })
  await assignDialog.waitFor()
  await assignDialog.getByRole("button", { name: /105/ }).first().click()
  await assignDialog.getByRole("button", { name: /Move to 105/ }).click()
  await pause(200)
  assert.equal(await page.locator('[data-unassigned-stay="RES-UNASSIGNED-1"]').count(), 0, "Unassigned stay removed from Unassigned row")
  assert.equal(await page.locator('[data-room="RM-105"] [data-stay="RES-UNASSIGNED-1"]').count(), 1, "Assigned stay now appears on real room 105")

  // 6. Filters: Hourly mode parity, status filter, Today button, Compact toggle
  await page.getByRole("button", { name: "Hourly", exact: true }).click()
  await page.getByTestId("tape-hourly-grid").waitFor()
  await page.getByTestId("tape-status-filter").selectOption("monthly")
  assert.ok(await page.getByTestId("tape-hourly-grid").innerText().then((t) => t.includes("102")), "Hourly monthly filter shows room 102")
  await page.getByTestId("tape-status-filter").selectOption("all")
  await page.getByRole("button", { name: "Days", exact: true }).click()
  await page.getByTestId("tape-today-btn").click()
  await page.getByTestId("tape-compact-toggle").click()
  assert.equal(await page.getByTestId("tape-compact-toggle").getAttribute("aria-pressed"), "true", "Compact toggle enabled")

  // 7. Scale test: 150 rooms (60-200 range) with sticky header & search
  dataset = buildDataset(150)
  await page.reload()
  await page.getByTestId("tape-grid-scroll").waitFor()
  const renderedRows = await page.locator("[data-room]").count()
  assert.equal(renderedRows, 150, "All 150 rooms rendered cleanly")
  await page.getByTestId("tape-search").fill("240")
  await pause(100)
  assert.equal(await page.locator("[data-room]").count(), 1, "Search narrows 150 rooms down to room 240")
  await page.getByTestId("tape-search").fill("")

  // 8. Room Board (/room-board) regression check
  await page.goto(`${origin}/room-board`)
  await page.getByRole("heading", { name: /Room board/i }).waitFor()
  assert.ok(page.url().endsWith("/room-board"), "Room Board URL preserved")
  assert.ok(await page.getByText("101").first().isVisible(), "Room Board displays room tiles")

  assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`)
  console.log("PASS tape-chart-ui-check (including 150-room scale & Room Board regression)")
} finally {
  if (browser) await browser.close()
  if (vite) vite.kill()
}
