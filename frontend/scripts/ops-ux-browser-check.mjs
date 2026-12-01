import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"

const frontend = fileURLToPath(new URL("..", import.meta.url))
const port = Number(process.env.OPS_UX_PORT || 4199)
const origin = `http://127.0.0.1:${port}`
const pause = (ms) => new Promise((r) => setTimeout(r, ms))

const PROPERTY = "Travigo Bangkok Test"
const BD = "2026-12-01"
const LONG_THAI_GUEST = "นางสาวศิริกัญญา พัฒนากิจไพศาลเจริญสุขสวัสดิ์มงคล"

function startVite() {
  const child = spawn("npx", ["vite", "--port", String(port), "--host", "127.0.0.1", "--strictPort"], {
    cwd: frontend,
    stdio: "pipe",
  })
  return child
}

async function waitForServer(url, timeoutMs = 20000) {
  const start = Date.now()
  while (Date.now() - start < timeoutMs) {
    try {
      const r = await fetch(url)
      if (r.ok) return
    } catch {
      /* retry */
    }
    await pause(250)
  }
  throw new Error(`Vite did not start on ${url}`)
}

async function installApiMock(page, state) {
  await page.route("**/api/method/**", async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const method = url.pathname.split("/api/method/")[1]
    let body = {}
    try {
      body = req.postDataJSON() || {}
    } catch {
      body = Object.fromEntries(url.searchParams.entries())
    }
    const ok = (message) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ message }),
      })

    if (method === "kamra.api.whoami") {
      return ok({
        user: "desk@travigo.test",
        full_name: "Front Desk Test",
        roles: ["Front Desk", "Finance", "Housekeeping Supervisor", "Hotel Admin", "System Manager"],
      })
    }
    if (method === "kamra.api.my_properties") {
      return ok([{ name: PROPERTY, property_name: PROPERTY, city: "Bangkok" }])
    }
    if (method === "kamra.api.enabled_modules") return ok([])
    if (method === "kamra.languages.enabled_ui_languages") return ok({ enabled: ["th", "en"] })
    if (method === "kamra.notifications.bell") return ok({ modules: ["front-desk", "finance"], unread: 0, items: [] })
    if (method === "kamra.public_api.site_info") return ok({ demo_mode: false, version: "test", brand_name: PROPERTY, brand_logo: null })
    if (method === "kamra.onboarding.setup_checklist") return ok({ percent: 100, done: 1, total: 1 })
    if (method === "kamra.apps.my_apps") return ok([])
    if (method === "kamra.assistant.assistant_status") return ok({ enabled: false })
    if (method === "kamra.rates.rate_options") return ok({ nights: [], plans: [], tax_inclusive: false })
    if (method === "kamra.api.property_locale") {
      return ok({
        country: "Thailand",
        currency: "THB",
        currency_symbol: "฿",
        locale: "th-TH",
        tax_label: "VAT",
        tax_id_label: "Tax ID",
        tax_rates: [7],
        payment_modes: ["Cash", "Bank Transfer", "Card"],
        instant_payment_modes: ["Bank Transfer"],
        id_types: ["Passport", "National ID"],
        id_type_hints: {},
        default_nationality: "Thai",
        integrations: { payment_gateways: [] },
      })
    }
    if (method === "kamra.ui_languages.get_ui_language") return ok({ language: "th", enabled: ["th", "en"] })
    if (method === "kamra.desk_theme.get_desk_theme") return ok({ theme: "light", accent: "emerald" })
    if (method === "kamra.notifications.unread_count") return ok({ count: 0 })
    if (method === "kamra.notifications.list_notifications") return ok([])
    if (method === "kamra.api.cashier_pin_status") return ok({ required: false, has_pin: false, unlocked: true })
    if (method === "kamra.cashier.current_session" || method === "kamra.cashier.my_till") {
      return ok({ open: true, required: false, session: "CS-1", can_open: true, business_date: BD })
    }
    if (method === "kamra.ledger.list_exchange_rates") return ok({ business_date: BD, rates: [] })
    if (method === "kamra.payment_methods.get_property_payment_settings") {
      return ok({ promptpay_enabled: false, kshop_enabled: false, bank_transfer_enabled: true })
    }

    // Item 1: Rooms & Maintenance
    if (method === "kamra.rooms.rooms_board") {
      return ok({
        date: BD,
        rooms: [
          {
            name: "RM-101",
            room_number: "101",
            room_type: "RT-DLX",
            room_type_name: "ดีลักซ์ วิวสวนขนาดพิเศษชั้นหนึ่ง",
            floor: "1",
            housekeeping_status: state.room101Hk,
            occupancy_status: "Vacant",
            stay: null,
            arrival: null,
            block: state.room101Blocks[0] || null,
            task: null,
          },
        ],
        room_types: [{ name: "RT-DLX", room_type_name: "ดีลักซ์ วิวสวนขนาดพิเศษชั้นหนึ่ง" }],
        floors: [{ name: "1", sort_order: 1 }],
        can: { supervise: true, block: true, desk: true, money: true, tickets: true },
      })
    }
    if (method === "kamra.rooms.room_detail") {
      return ok({
        date: BD,
        room: {
          name: "RM-101",
          property: PROPERTY,
          room_number: "101",
          room_type: "RT-DLX",
          room_type_name: "ดีลักซ์ วิวสวนขนาดพิเศษชั้นหนึ่ง",
          floor: "1",
          housekeeping_status: state.room101Hk,
          occupancy_status: "Vacant",
          notes: null,
        },
        room_type: { name: "RT-DLX", room_type_name: "ดีลักซ์ วิวสวนขนาดพิเศษชั้นหนึ่ง", adults_capacity: 2 },
        photos: [],
        stay: null,
        next_arrival: null,
        blocks: state.room101Blocks,
        tasks: [],
        can: { supervise: true, block: true, desk: true, money: true, tickets: true },
      })
    }
    if (method === "kamra.tickets.ticket_assignees") {
      return ok([{ user: "tech@travigo.test", name: "ช่างสมชาย ซ่อมบำรุง" }])
    }
    if (method === "kamra.api.report_maintenance_and_block") {
      state.maintCalls.push(body)
      if (state.forceMaintConflict) {
        return ok({
          ok: false,
          conflicts: [
            {
              name: "RES-CONFLICT-1",
              guest_name: LONG_THAI_GUEST,
              status: "Confirmed",
              check_in_date: "2026-12-02",
              check_out_date: "2026-12-04",
              room: "RM-101",
            },
          ],
          block_conflicts: [],
          error: "This room has overlapping reservations or blocks.",
        })
      }
      state.room101Hk = "Out of Order"
      state.room101Blocks = [
        {
          name: "BLK-M-1",
          reason: "Maintenance",
          from_date: body.from_date,
          to_date: body.to_date,
          note: body.subject,
          current: true,
          service_ticket: "TKT-00101",
          ticket: {
            name: "TKT-00101",
            subject: body.subject,
            status: "Open",
            priority: body.priority || "High",
            due_by: body.due_by || null,
            assigned_to_user: body.assigned_to_user || null,
            assigned_to_name: "ช่างสมชาย ซ่อมบำรุง",
            resolved_on: null,
          },
          expiring_unverified: true,
        },
      ]
      return ok({ ok: true, room_block: "BLK-M-1", ticket: "TKT-00101", from_date: body.from_date, to_date: body.to_date })
    }
    if (method === "kamra.api.verify_and_release_maintenance_block") {
      state.room101Blocks = []
      state.room101Hk = body.mark_hk_status || "Dirty"
      return ok({ ok: true, name: body.name, block_status: "Released", housekeeping_status: state.room101Hk })
    }

    // Item 2: Folio
    if (method === "kamra.api.folio_invoice") {
      return ok({
        folio: {
          name: "FOL-1001",
          property: PROPERTY,
          status: "Open",
          folio_type: "Guest",
          invoice_number: null,
          guest_name: LONG_THAI_GUEST,
          charges: [{ name: "CHG-1", posting_date: BD, charge_type: "Room", description: "Room 101", qty: 1, rate: 850, amount: 850, gst_rate: 0, gst_amount: 0, total: 850 }],
          payments: state.folioPayments,
          charges_total: 850,
          tax_total: 0,
          grand_total: 850,
          payments_total: state.folioPayments.reduce((s, p) => s + p.amount, 0),
          balance: Math.max(0, 850 - state.folioPayments.reduce((s, p) => s + p.amount, 0)),
        },
        property: { name: PROPERTY, legal_name: PROPERTY, logo_url: null, address: "Bangkok", state: null, gstin: null, phone: null, email: null, sac: null, place_of_supply: null },
        business_date: BD,
        stay: { reservation: "RES-1001", check_in: BD, check_out: "2026-12-02", arrival: null, departure: null, nights: 1, adults: 2, children: 0, pax: 2, meal_plan: null, room_type: "RT-DLX", room: "101", company: null, group_booking: null, booked_by_name: null, booked_by_phone: null, contact_preference: null },
        gst_summary: [],
        bill_to: null,
        document: { title: "Provisional Bill", is_final: false, number: "FOL-1001", date: BD, amount_in_words: "", footer: null, service_code_label: "SAC" },
        lines: [{ row: "CHG-1", posting_date: BD, charge_type: "Room", description: "Room 101", qty: 1, rate: 850, amount: 850, gst_rate: 0, gst_amount: 0, total: 850, service_code: null }],
      })
    }
    if (method === "kamra.api.reservation_folios") return ok([])
    if (method === "kamra.api.linked_records") return ok({ folios: [], orders: [], reservations: [], invoices: [] })
    if (method === "kamra.api.correct_charged_nights") return ok({ nights: [] })
    if (method === "kamra.api.reason_codes") return ok([])
    if (method === "kamra.api.list_transaction_codes") return ok([])
    if (method === "kamra.api.add_folio_payment") {
      state.folioPayCalls.push(body)
      state.folioPayments.push({
        name: `PAY-${state.folioPayCalls.length}`,
        posting_date: BD,
        mode: body.mode,
        kind: body.kind || "Payment",
        amount: Number(body.amount),
        reference: body.reference || null,
      })
      return ok({ ok: true })
    }

    // Item 3: Daily receipts
    if (method === "kamra.daily_cashbook.daily_receipts") {
      return ok({
        property: PROPERTY,
        business_date: body.business_date || BD,
        property_business_date: BD,
        summary: {
          receipts_total: 300,
          security_deposits_total: 500,
          refunds_total: 100,
          net_operating_receipts: 200,
          total_money_in_net: 700,
          excluded_noncash_total: 2000,
        },
        by_mode: [
          { mode: "Cash", receipts: 300, security_deposits: 500, refunds: 0, net: 800, count: 2 },
          { mode: "Bank Transfer", receipts: 0, security_deposits: 0, refunds: 100, net: -100, count: 1 },
        ],
        items: [
          {
            source: "cashier",
            source_ref: "CT-1",
            business_date: BD,
            mode: "Cash",
            kind: "Payment",
            amount: 300,
            payer_name: LONG_THAI_GUEST,
            description: "Folio FOL-1001 (จ่ายบางส่วน)",
            folio: "FOL-1001",
            reservation: "RES-1001",
            pos_order: null,
            reference: "REC-001",
            posted_by: "desk@travigo.test",
            posted_at: "2026-12-01 10:00:00",
            bill_total: 1000,
            bill_balance: 700,
          },
        ],
        security_deposits: [
          {
            source: "cashier",
            source_ref: "CT-2",
            business_date: BD,
            mode: "Cash",
            kind: "Security Deposit",
            amount: 500,
            payer_name: LONG_THAI_GUEST,
            description: "เงินประกันกุญแจ",
            folio: "FOL-1001",
            reservation: "RES-1001",
            pos_order: null,
            reference: null,
            posted_by: "desk@travigo.test",
            posted_at: "2026-12-01 10:05:00",
            bill_total: 1000,
            bill_balance: 700,
          },
        ],
        refunds: [
          {
            source: "cashier",
            source_ref: "CT-3",
            business_date: BD,
            mode: "Bank Transfer",
            kind: "Refund",
            amount: -100,
            payer_name: "นายธนพล คืนเงิน",
            description: "คืนเงินค่ามัดจำ",
            folio: "FOL-1002",
            reservation: "RES-1002",
            pos_order: null,
            reference: "REF-100",
            posted_by: "desk@travigo.test",
            posted_at: "2026-12-01 11:00:00",
            bill_total: 500,
            bill_balance: 0,
          },
        ],
        excluded_noncash: [
          {
            source: "cashier",
            source_ref: "CT-4",
            business_date: BD,
            mode: "OTA Prepaid",
            kind: "Payment",
            amount: 2000,
            payer_name: "Agoda Collect Guest",
            description: "Folio FOL-1003",
            folio: "FOL-1003",
            reservation: "RES-1003",
            pos_order: null,
            reference: null,
            posted_by: "desk@travigo.test",
            posted_at: null,
            bill_total: 2000,
            bill_balance: 0,
          },
        ],
      })
    }

    // Item 8: Daily cashbook
    if (method === "kamra.daily_cashbook.daily_cashbook") {
      return ok({
        property: PROPERTY,
        property_business_date: BD,
        from_date: "2026-12-01",
        to_date: "2026-12-02",
        days: [
          {
            business_date: "2026-12-01",
            receipts_total: 2050,
            security_deposits_total: 0,
            refunds_total: 0,
            paid_outs_total: 50,
            petty_cash_total: 0,
            drops_total: 0,
            outflows_total: 50,
            net_flow: 2000,
            by_mode: [
              { mode: "Cash", receipts: 850, security_deposits: 0, refunds: 0, net: 850, count: 1 },
              { mode: "Card", receipts: 1200, security_deposits: 0, refunds: 0, net: 1200, count: 1 },
            ],
            receipts: [
              { source_ref: "CT-D1", mode: "Cash", kind: "Payment", amount: 850, description: "Folio FOL-1001", folio: "FOL-1001" },
            ],
            security_deposits: [],
            refunds: [],
            outflows: [
              { source_ref: "CT-PO-1", mode: "Cash", kind: "Paid Out", amount: -50, reference: "ซื้อน้ำแข็ง", session: "CS-1" },
            ],
            cash_drawer: {
              has_data: true,
              opening_cash: 1000,
              expected_cash: 1800,
              counted_cash: null,
              variance: null,
              all_closed: false,
              open_sessions: 1,
              closed_sessions: 0,
              sessions: [
                {
                  name: "CS-1",
                  cashier_id: "DESK-1",
                  user: "desk@travigo.test",
                  status: "Open",
                  business_date: "2026-12-01",
                  opened_at: "2026-12-01 08:00:00",
                  closed_at: null,
                  opening_cash: 1000,
                  expected_cash: 1800,
                  counted_cash: null,
                  variance: null,
                },
              ],
            },
          },
          {
            business_date: "2026-12-02",
            receipts_total: 0,
            security_deposits_total: 0,
            refunds_total: 0,
            paid_outs_total: 0,
            petty_cash_total: 0,
            drops_total: 0,
            outflows_total: 0,
            net_flow: 0,
            by_mode: [],
            receipts: [],
            security_deposits: [],
            refunds: [],
            outflows: [],
            cash_drawer: {
              has_data: false,
              opening_cash: null,
              expected_cash: null,
              counted_cash: null,
              variance: null,
              all_closed: false,
              open_sessions: 0,
              closed_sessions: 0,
              sessions: [],
            },
          },
        ],
        period_totals: {
          receipts_total: 2050,
          security_deposits_total: 0,
          refunds_total: 0,
          paid_outs_total: 50,
          petty_cash_total: 0,
          drops_total: 0,
          outflows_total: 50,
          net_flow: 2000,
          by_mode: [
            { mode: "Cash", receipts: 850, security_deposits: 0, refunds: 0, net: 850, count: 1 },
            { mode: "Card", receipts: 1200, security_deposits: 0, refunds: 0, net: 1200, count: 1 },
          ],
          cash_drawer: {
            has_data: true,
            opening_cash: 1000,
            closing_expected_cash: 1800,
            closing_counted_cash: null,
            closing_variance: null,
            all_closed: false,
            open_sessions: 1,
            closed_sessions: 0,
          },
        },
      })
    }

    // Items 4, 5, 6: Booking, TapeChart, Apartment
    if (method === "kamra.api.booking_options" || method === "kamra.api.get_booking_options") {
      return ok({
        property: { name: PROPERTY, country: "Thailand", currency: "THB", checkin_time: "14:00:00", checkout_time: "12:00:00" },
        room_types: [{ name: "RT-DLX", room_type_name: "ดีลักซ์", base_rate: 2000, adults_capacity: 2, children_capacity: 1 }],
        meal_plans: [],
        rate_plans: [],
        companies: [{ name: "CMP-1", company_name: "บริษัท ทดสอบ จำกัด" }],
        travel_agents: [],
        experiences: [],
        ota_channels: ["Agoda", "Booking.com"],
        ota_commission: { Agoda: 15 },
      })
    }
    if (method === "kamra.api.available_rooms") {
      return ok([{ name: "RM-101", room_number: "101", housekeeping_status: "Clean" }])
    }
    if (method === "kamra.api.get_quote") {
      return ok({
        nights: 1,
        room_total: 2000,
        meal_total: 0,
        tax_amount: 0,
        amount_after_tax: 2000,
        discount_amount: 0,
        available: 2,
        nightly: [{ date: BD, rate: 2000 }],
      })
    }
    if (method === "kamra.api.guest_search") return ok([])
    if (method === "kamra.api.guest_alert") return ok({ blacklisted: false })
    if (method === "kamra.api.check_room_bookable") return ok({ available: true, sellable: 2 })
    if (method === "kamra.api.create_booking") {
      state.bookingCalls.push(body)
      return ok({ reservation: "RES-NEW-2000", room: "RM-101", amount_after_tax: 2000 })
    }
    if (method === "kamra.api.reservation_detail") {
      return ok({
        reservation: "RES-NEW-2000",
        amount_after_tax: 2000,
        folio: state.depositPaid > 0 ? "FOL-NEW-2000" : null,
        deposit: {
          pct: 25,
          expected: 500,
          paid: state.depositPaid,
          due: Math.max(0, 500 - state.depositPaid),
          link_url: null,
          link_amount: null,
          can_take: true,
        },
      })
    }
    if (method === "kamra.api.record_advance") {
      state.depositPaid += Number(body.amount)
      return ok({
        folio: "FOL-NEW-2000",
        status: "Confirmed",
        deposit: {
          pct: 25,
          expected: 500,
          paid: state.depositPaid,
          due: Math.max(0, 500 - state.depositPaid),
          link_url: null,
          link_amount: null,
          can_take: true,
        },
      })
    }
    if (method === "kamra.apartment.options") {
      return ok({
        property: PROPERTY,
        today: BD,
        currency: "THB",
        currency_symbol: "฿",
        can_manage: true,
        rooms: [{ name: "RM-101", room_number: "101", room_type_name: "ดีลักซ์" }],
      })
    }
    if (method === "kamra.apartment.list_leases") return ok([])

    return ok({})
  })
}

async function checkNoHorizontalOverflow(page, label) {
  const res = await page.evaluate(() => ({
    scrollW: document.documentElement.scrollWidth,
    innerW: window.innerWidth,
  }))
  assert(
    res.scrollW <= res.innerW + 2,
    `${label}: horizontal overflow detected (scrollWidth=${res.scrollW} > innerWidth=${res.innerW})`,
  )
}

const vite = startVite()
const pageErrors = []

try {
  await waitForServer(origin)
  const browser = await chromium.launch()
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } })
  const page = await context.newPage()
  page.setDefaultTimeout(10000)
  await page.addInitScript((prop) => {
    localStorage.setItem("kamra_property", prop)
    localStorage.setItem("kamra_ui_lang", "th")
  }, PROPERTY)
  page.on("pageerror", (err) => pageErrors.push(err.message))

  const state = {
    room101Hk: "Clean",
    room101Blocks: [],
    forceMaintConflict: true,
    maintCalls: [],
    folioPayments: [],
    folioPayCalls: [],
    bookingCalls: [],
    depositPaid: 0,
  }
  await installApiMock(page, state)

  // --- TEST 1: Maintenance & Close Sale in RoomDrawer ---
  await page.goto(`${origin}/room-board`, { waitUntil: "networkidle" })
  await page.getByText("101").first().click()
  await page.getByRole("button", { name: /แจ้งซ่อมและปิดขาย|Report maintenance & close sale/i }).click()
  await page.getByPlaceholder(/แอร์น้ำหยด|Air conditioner/i).fill("แอร์น้ำหยดและไม่เย็น")
  await page.getByRole("button", { name: /สร้างใบงานและปิดขายห้อง|Create ticket & close room/i }).click()
  // Conflict must be displayed with Move room button!
  await page.getByText("RES-CONFLICT-1").waitFor({ state: "visible" })
  await page.getByRole("button", { name: /ย้ายห้อง|Move room/i }).waitFor({ state: "visible" })

  // Now clear conflict and submit maintenance & block
  state.forceMaintConflict = false
  await page.getByRole("button", { name: /สร้างใบงานและปิดขายห้อง|Create ticket & close room/i }).click()
  await page.getByText("TKT-00101").first().waitFor({ state: "visible" })
  // Expiring unverified banner should be visible
  await page.getByText(/ใกล้หมดช่วงปิดขาย|Block ends soon/i).waitFor({ state: "visible" })
  // Verify & release early
  await page.getByRole("button", { name: /ตรวจผ่านและปลดบล็อกก่อนกำหนด|Verify & release early/i }).click()
  await page.getByRole("button", { name: /ยืนยันตรวจผ่านและปลดบล็อก|Confirm verify & release/i }).click()
  await page.getByText(/ตรวจงานซ่อมผ่าน|Maintenance verified/i).waitFor({ state: "visible" })

  // --- TEST 2: Cash change in FolioView ---
  await page.goto(`${origin}/billing/FOL-1001`, { waitUntil: "networkidle" })
  const modeSelect = page.locator("[data-folio-pay-mode]")
  try {
    await modeSelect.waitFor({ state: "visible", timeout: 4000 })
  } catch (err) {
    console.error("PAGE ERRORS:", pageErrors)
    console.error("BODY TEXT:", (await page.locator("body").innerText()).slice(0, 600))
    throw err
  }
  await modeSelect.selectOption("Cash")
  await page.locator("[data-cash-change='folio']").waitFor({ state: "visible" })
  const tenderedInput = page.locator("[data-cash-tendered]")
  // 850 tendered 1000 -> change 150
  await tenderedInput.fill("1000")
  const changeText1 = await page.locator("[data-cash-change-due]").textContent()
  assert(changeText1?.includes("150"), `Expected 150 change, got ${changeText1}`)
  // 850 tendered 500 -> insufficient alert & Record disabled
  await tenderedInput.fill("500")
  await page.locator("[data-cash-insufficient]").waitFor({ state: "visible" })
  // Switch to Bank Transfer -> cash change hidden
  await modeSelect.selectOption("Bank Transfer")
  assert.equal(await page.locator("[data-cash-change='folio']").count(), 0)
  // Switch back to Cash, tendered 1000, submit -> server receives 850 (NOT 1000!)
  await modeSelect.selectOption("Cash")
  await page.locator("[data-cash-tendered]").fill("1000")
  await page.locator("[data-folio-pay-submit]").click()
  await pause(300)
  assert.equal(Number(state.folioPayCalls[0]?.amount), 850, "Must post 850, never 1000 tendered!")

  // --- TEST 3: Daily Receipts ---
  await page.goto(`${origin}/daily-receipts`, { waitUntil: "networkidle" })
  const recTotal = await page.locator("[data-receipts-total]").textContent()
  assert(recTotal?.includes("300"), `Expected 300 receipts, got ${recTotal}`)
  const depTotal = await page.locator("[data-deposits-total]").textContent()
  assert(depTotal?.includes("500"), `Expected 500 deposits, got ${depTotal}`)
  const refTotal = await page.locator("[data-refunds-total]").textContent()
  assert(refTotal?.includes("100"), `Expected 100 refunds, got ${refTotal}`)
  await page.getByText(/700/).first().waitFor({ state: "visible" })

  // --- TEST 8: Daily Cashbook & Closing ---
  await page.goto(`${origin}/daily-cashbook`, { waitUntil: "networkidle" })
  const bdText = await page.locator("[data-property-business-date]").textContent()
  assert.equal(bdText?.trim(), BD)
  const countedText = await page.locator("[data-counted-cash]").first().textContent()
  assert(countedText?.includes("ยังไม่ปิดกะ") || countedText?.includes("Not counted"), `Open shift must not show expected as counted: ${countedText}`)
  await page.locator("[data-no-drawer-data]").waitFor({ state: "visible" })

  // --- TEST 4, 5, 6: New Booking -> Daily / Monthly / Fast Flow + Booking Done ---
  await page.getByRole("button", { name: /New booking|จองใหม่/i }).click()
  // Monthly option exists and navigates to /apartment?create=1 without creating lease
  await page.getByRole("radio", { name: /รายเดือน|Monthly/i }).click()
  await page.waitForURL(/\/apartment/)
  await page.getByText(/สร้างสัญญา|Create lease|Preview/i).first().waitFor({ state: "visible" })

  // Open New booking again for fast daily booking + Item 4 done screen
  await page.getByRole("button", { name: /New booking|จองใหม่/i }).click()
  // More details collapsed by default
  const moreToggle = page.locator("[data-more-details-toggle]")
  assert.equal(await moreToggle.getAttribute("aria-expanded"), "false")
  await page.getByLabel(/ชื่อผู้เข้าพัก|Guest name/i).first().fill(LONG_THAI_GUEST)
  await page.getByRole("button", { name: /Confirm booking|ยืนยันการจอง|Book now|จองเลย/i }).first().click()
  await page.getByText("RES-NEW-2000").waitFor({ state: "visible" })
  // Check View charge details & Booking confirmation button
  await page.getByRole("button", { name: /ดูรายละเอียดค่าใช้จ่าย|View charge details/i }).click()
  await page.getByRole("button", { name: /ใบจอง|Booking confirmation/i }).waitFor({ state: "visible" })
  // Close booking done dialog
  await page.getByRole("button", { name: /Done|เสร็จสิ้น/i }).click()

  // --- TEST 2b: Cash change in Walk-in ---
  await page.getByRole("button", { name: /New booking|จองใหม่/i }).click()
  await page.getByRole("radio", { name: /Walk-in|วอล์กอิน|โดยไม่จองล่วงหน้า/i }).click()
  await page.getByLabel(/ชื่อผู้เข้าพัก|Guest name/i).first().fill("คุณทดสอบ วอล์กอิน")
  // Walk-in pay amount defaults to grandTotal; override to 850 and verify change 150 / insufficient 500
  const walkPayAmount = page.locator("input[type='number'][inputmode='decimal']").first()
  await walkPayAmount.waitFor({ state: "visible" })
  await walkPayAmount.fill("850")
  await page.locator("[data-cash-change='walkin']").waitFor({ state: "visible" })
  await page.locator("[data-cash-change='walkin'] [data-cash-tendered]").fill("1000")
  const walkChange = await page.locator("[data-cash-change='walkin'] [data-cash-change-due]").textContent()
  assert(walkChange?.includes("150"), `Expected 150 walk-in change, got ${walkChange}`)
  await page.locator("[data-cash-change='walkin'] [data-cash-tendered]").fill("500")
  await page.locator("[data-cash-change='walkin'] [data-cash-insufficient]").waitFor({ state: "visible" })
  await page.getByRole("radio", { name: /Bank Transfer|โอนเงิน/i }).click()
  assert.equal(await page.locator("[data-cash-change='walkin']").count(), 0)
  await page.keyboard.press("Escape")

  // --- RESPONSIVE VIEWPORT MATRIX (320, 375, 390, 430, 667x375 landscape, 768, 1280 + 200% zoom) ---
  const viewports = [
    { name: "320-mobile", width: 320, height: 568 },
    { name: "375-mobile", width: 375, height: 812 },
    { name: "390-mobile", width: 390, height: 844 },
    { name: "430-mobile", width: 430, height: 932 },
    { name: "667x375-landscape", width: 667, height: 375 },
    { name: "768-tablet", width: 768, height: 1024 },
    { name: "1280-desktop", width: 1280, height: 800 },
  ]
  for (const vp of viewports) {
    await page.setViewportSize({ width: vp.width, height: vp.height })
    for (const route of ["/daily-receipts", "/daily-cashbook", "/billing/FOL-1001"]) {
      await page.goto(`${origin}${route}`, { waitUntil: "networkidle" })
      await checkNoHorizontalOverflow(page, `${vp.name} ${route}`)
    }
  }

  // 200% zoom simulation on 1280 -> effective 640px CSS width
  await page.setViewportSize({ width: 640, height: 400 })
  await page.goto(`${origin}/daily-cashbook`, { waitUntil: "networkidle" })
  await checkNoHorizontalOverflow(page, "200%-zoom /daily-cashbook")

  assert.equal(pageErrors.length, 0, `Unexpected page errors: ${pageErrors.join("; ")}`)
  await browser.close()
  console.log("ops-ux-browser-check: ALL flows & viewports passed!")
} finally {
  vite.kill("SIGTERM")
}
