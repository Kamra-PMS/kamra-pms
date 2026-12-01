import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { chromium } from "playwright"

const port = Number(process.env.CASHIER_CHECK_PORT || 4220)
const origin = `http://127.0.0.1:${port}`
const frontend = new URL("..", import.meta.url).pathname

const PROPERTY = "Travigo Bangkok Test"
const BD = "2026-12-01"
const LONG_COUNTER_1 = "ฟรอนต์ 1 (เคาน์เตอร์ต้อนรับหลักชั้นล่างฝั่งล็อบบี้ตะวันออก)"
const COUNTER_2 = "ฟรอนต์ 2"
const LONG_STAFF_1 = "นางสาวศิริกัญญา พัฒนากิจไพศาลเจริญสุขสวัสดิ์"
const LONG_STAFF_2 = "นายกิตติพงศ์ วัฒนากูลประเสริฐศรี"

function startVite() {
  return spawn("npx", ["vite", "--port", String(port), "--host", "127.0.0.1", "--strictPort"], {
    cwd: frontend,
    stdio: "pipe",
  })
}

async function waitForServer(url, timeoutMs = 20000) {
  const start = Date.now()
  while (Date.now() - start < timeoutMs) {
    try {
      const r = await fetch(url)
      if (r.ok) return
    } catch {}
    await new Promise((r) => setTimeout(r, 250))
  }
  throw new Error(`Vite did not start at ${url}`)
}

async function checkNoHorizontalOverflow(page, label) {
  const info = await page.evaluate(() => {
    const sw = document.documentElement.scrollWidth
    const iw = window.innerWidth
    const offenders = []
    if (sw > iw + 1) {
      for (const el of document.querySelectorAll("*")) {
        const r = el.getBoundingClientRect()
        if (r.right > iw + 1) {
          offenders.push(`${el.tagName}.${String(el.className || "").slice(0, 60)} right=${Math.round(r.right)} text=${(el.textContent || "").trim().slice(0, 40)}`)
        }
      }
    }
    return { scrollWidth: sw, innerWidth: iw, offenders: offenders.slice(0, 8) }
  })
  assert(
    info.scrollWidth <= info.innerWidth + 1,
    `${label}: horizontal overflow detected (scrollWidth=${info.scrollWidth} > innerWidth=${info.innerWidth}) offenders=${JSON.stringify(info.offenders)}`,
  )
}

const vite = startVite()
try {
  await waitForServer(`${origin}/`)
  const browser = await chromium.launch()
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } })
  const page = await context.newPage()
  const pageErrors = []
  page.on("pageerror", (err) => pageErrors.push(err.message))

  await page.addInitScript((prop) => {
    window.localStorage.setItem("kamra_property", prop)
    window.localStorage.setItem("kamra_lang", "th")
  }, PROPERTY)

  // Mutable mock state driving all Item 7 scenarios
  const state = {
    configured: false,
    raceRejectFront1: false,
    activeUser: "front1@test.local",
    front1Session: null,
    front2Session: {
      name: "CS-FRONT2-001",
      user: "front2@test.local",
      user_full_name: LONG_STAFF_2,
      cashier_id: "FRONT2",
      cashier_terminal: "TERM-F2",
      terminal: COUNTER_2,
      status: "Open",
      business_date: BD,
      opened_at: `${BD} 08:30:00`,
      opening_float: 2000,
      system_cash: 0,
      system_card: 0,
      system_upi: 0,
      system_other: 0,
      paid_outs: 0,
      drops: 0,
      petty_cash: 0,
      expected_cash: 2000,
      counted_cash: null,
      variance: null,
    },
    legacySession: {
      name: "CS-LEGACY-001",
      user: "legacy@test.local",
      user_full_name: "พนักงานกะเก่า (ไม่ระบุจุด)",
      cashier_id: "LEGACY",
      cashier_terminal: null,
      terminal: "",
      status: "Closed",
      business_date: BD,
      opened_at: `${BD} 06:00:00`,
      closed_at: `${BD} 08:00:00`,
      opening_float: 1000,
      system_cash: 500,
      expected_cash: 1500,
      counted_cash: 1500,
      variance: 0,
    },
    closedFront1: null,
  }

  await page.route("**/api/method/**", async (route) => {
    const url = new URL(route.request().url())
    const method = url.pathname.replace(/^\/api\/method\//, "")
    let body = {}
    if (route.request().method() === "POST") {
      try {
        body = route.request().postDataJSON() || {}
      } catch {}
    } else {
      for (const [k, v] of url.searchParams.entries()) body[k] = v
    }
    const ok = (message) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ message }),
      })
    const fail = (msg) =>
      route.fulfill({
        status: 417,
        contentType: "application/json",
        body: JSON.stringify({ _server_messages: JSON.stringify([JSON.stringify({ message: msg })]) }),
      })

    if (method === "kamra.api.whoami") {
      return ok({
        user: state.activeUser,
        full_name: LONG_STAFF_1,
        roles: ["Hotel Admin", "Front Desk", "Finance", "System Manager"],
      })
    }
    if (method === "kamra.api.my_properties") {
      return ok([{ name: PROPERTY, property_name: PROPERTY, city: "Bangkok" }])
    }
    if (method === "kamra.api.enabled_modules") return ok([])
    if (method === "kamra.languages.enabled_ui_languages") return ok({ enabled: ["th", "en"] })
    if (method === "kamra.ui_languages.get_ui_language") return ok({ language: "th", enabled: ["th", "en"] })
    if (method === "kamra.notifications.bell") return ok({ modules: ["front-desk", "finance"], unread: 0, items: [] })
    if (method === "kamra.public_api.site_info") return ok({ demo_mode: false, version: "test", brand_name: PROPERTY, brand_logo: null })
    if (method === "kamra.onboarding.setup_checklist") return ok({ percent: 100, done: 1, total: 1 })
    if (method === "kamra.apps.my_apps") return ok([])
    if (method === "kamra.assistant.assistant_status") return ok({ enabled: false })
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
        instant_payment_modes: ["PromptPay"],
        id_types: ["Thai National ID", "Passport"],
        id_type_hints: {},
        default_nationality: "Thai",
        integrations: { payment_gateways: [] },
      })
    }
    if (method === "kamra.api.cashier_pin_status") return ok({ required: false, has_pin: false, unlocked: true })
    if (method === "kamra.ledger.list_exchange_rates") return ok({ business_date: BD, rates: [] })
    if (method === "kamra.payment_methods.get_property_payment_settings") {
      return ok({ promptpay_enabled: false, kshop_enabled: false, bank_transfer_enabled: true })
    }
    if (method === "kamra.printing.printers" || method === "kamra.pos.outlets") return ok([])

    if (method === "kamra.cashier.terminals") {
      if (!state.configured) return ok([])
      return ok([
        {
          name: "TERM-F1",
          terminal_name: LONG_COUNTER_1,
          property_name: PROPERTY,
          kind: "Front Desk",
          outlet: null,
          bill_printer: null,
          default_float: 1000,
          disabled: 0,
          open_session:
            state.front1Session && state.front1Session.status === "Open"
              ? {
                  name: state.front1Session.name,
                  user: state.front1Session.user,
                  user_full_name: state.front1Session.user_full_name,
                  opened_at: state.front1Session.opened_at,
                  expected_cash: state.front1Session.expected_cash,
                }
              : null,
        },
        {
          name: "TERM-F2",
          terminal_name: COUNTER_2,
          property_name: PROPERTY,
          kind: "Front Desk",
          outlet: null,
          bill_printer: null,
          default_float: 2000,
          disabled: 0,
          open_session: {
            name: state.front2Session.name,
            user: state.front2Session.user,
            user_full_name: state.front2Session.user_full_name,
            opened_at: state.front2Session.opened_at,
            expected_cash: state.front2Session.expected_cash,
          },
        },
      ])
    }

    if (method === "kamra.cashier.current_session") {
      if (state.front1Session && state.front1Session.status === "Open") {
        return ok({
          open: true,
          property_name: PROPERTY,
          ...state.front1Session,
          open_tills: [
            {
              name: state.front1Session.name,
              cashier_terminal: "TERM-F1",
              terminal: LONG_COUNTER_1,
            },
          ],
          denominations: [1000, 500, 100, 50, 20],
        })
      }
      return ok({ open: false, business_date: BD, property_name: PROPERTY, cashier: "FRONT1" })
    }

    if (method === "kamra.cashier.open_session") {
      if (state.raceRejectFront1 && body.cashier_terminal === "TERM-F1") {
        // Simulate another device winning the FOR UPDATE lock right before us
        state.raceRejectFront1 = false
        state.front1Session = {
          name: "CS-FRONT1-OTHER",
          user: "other@test.local",
          user_full_name: "พนักงานอีกเครื่อง",
          cashier_id: "OTHER",
          cashier_terminal: "TERM-F1",
          terminal: LONG_COUNTER_1,
          status: "Open",
          business_date: BD,
          opened_at: `${BD} 09:00:00`,
          opening_float: 1000,
          expected_cash: 1000,
        }
        return fail(`${LONG_COUNTER_1} is already open under พนักงานอีกเครื่อง.`)
      }
      // Open Front 1 with Criterion 2 transactions already posted (1000 float + 850 cash + 500 transfer - 200 cash refund = 1650)
      state.front1Session = {
        name: "CS-FRONT1-001",
        user: state.activeUser,
        user_full_name: LONG_STAFF_1,
        cashier_id: "FRONT1",
        cashier_terminal: "TERM-F1",
        terminal: LONG_COUNTER_1,
        status: "Open",
        business_date: BD,
        opened_at: `${BD} 09:05:00`,
        opening_float: Number(body.opening_float ?? 1000),
        system_cash: 650,
        system_card: 0,
        system_upi: 0,
        system_other: 500,
        paid_outs: 0,
        drops: 0,
        petty_cash: 0,
        expected_cash: 1650,
        counted_cash: null,
        variance: null,
        totals: {
          opening_float: 1000,
          cash: 650,
          card: 0,
          upi: 0,
          other: 500,
          paid_outs: 0,
          drops: 0,
          petty_cash: 0,
          expected_cash: 1650,
        },
        transactions: [
          { name: "TX-1", kind: "Payment", mode: "Cash", amount: 850, folio: "FOL-1001", posted_at: `${BD} 09:10:00` },
          { name: "TX-2", kind: "Payment", mode: "Bank Transfer", amount: 500, folio: "FOL-1002", posted_at: `${BD} 09:15:00` },
          { name: "TX-3", kind: "Refund", mode: "Cash", amount: -200, folio: "FOL-1001", posted_at: `${BD} 09:20:00` },
        ],
      }
      return ok(state.front1Session)
    }

    if (method === "kamra.cashier.close_session") {
      const counted = Number(body.counted_cash)
      const variance = Math.round((counted - 1650) * 100) / 100
      state.closedFront1 = {
        ...state.front1Session,
        status: "Closed",
        counted_cash: counted,
        variance,
        closed_at: `${BD} 17:00:00`,
        closed_by: state.activeUser,
        closed_by_name: LONG_STAFF_1,
      }
      state.front1Session = null
      return ok(state.closedFront1)
    }

    if (method === "kamra.cashier.tills_board") {
      const f1Day = []
      if (state.closedFront1) f1Day.push(state.closedFront1)
      if (state.front1Session) f1Day.push(state.front1Session)
      return ok({
        business_date: BD,
        selected_date: body.business_date || BD,
        property_name: PROPERTY,
        is_manager: true,
        tills: [
          {
            name: null,
            terminal_name: "Default",
            kind: "Front Desk",
            outlet: null,
            bill_printer: null,
            is_default: true,
            sessions: [],
            day_sessions: [state.legacySession],
          },
          {
            name: "TERM-F1",
            terminal_name: LONG_COUNTER_1,
            kind: "Front Desk",
            outlet: null,
            bill_printer: null,
            is_default: false,
            sessions: state.front1Session ? [state.front1Session] : [],
            day_sessions: f1Day,
          },
          {
            name: "TERM-F2",
            terminal_name: COUNTER_2,
            kind: "Front Desk",
            outlet: null,
            bill_printer: null,
            is_default: false,
            sessions: [state.front2Session],
            day_sessions: [state.front2Session],
          },
        ],
        pending_transfers: [],
        variance_review: [],
      })
    }

    if (method === "kamra.cashier.list_sessions" || method === "kamra.cashier.shift_report") {
      const sessions = [
        ...(state.closedFront1 ? [state.closedFront1] : []),
        ...(state.front1Session ? [state.front1Session] : []),
        state.front2Session,
        state.legacySession,
      ]
      return ok({ business_date: BD, to_date: BD, sessions, journal: [] })
    }

    if (method === "kamra.cashier.session_report") {
      const pick = state.closedFront1 || state.front2Session
      return ok({
        ...pick,
        totals: {
          opening_float: pick.opening_float,
          cash: pick.system_cash || 0,
          card: 0,
          upi: 0,
          paid_outs: 0,
          drops: 0,
          petty_cash: 0,
          expected_cash: pick.expected_cash,
        },
        by_method: [],
        receipts: [],
        paid_outs: [],
      })
    }

    if (method === "kamra.cashier.my_till") {
      return ok({
        property: PROPERTY,
        property_name: PROPERTY,
        required: true,
        open: true,
        session: state.front2Session.name,
        cashier_terminal: "TERM-F2",
        terminal_name: COUNTER_2,
        can_open: true,
        who_can_open: ["Front Desk", "Finance", "Hotel Admin"],
        business_date: BD,
      })
    }

    if (method === "kamra.api.folio_invoice") {
      return ok({
        folio: {
          name: "FOL-1001",
          property: PROPERTY,
          guest_name: LONG_STAFF_1,
          status: "Open",
          folio_type: "Guest",
          charges: [{ name: "CH-1", posting_date: BD, description: "ค่าห้อง", amount: 850, gst_rate: 0, gst_amount: 0 }],
          payments: [],
          subtotal: 850,
          tax_total: 0,
          grand_total: 850,
          paid_total: 0,
          balance: 850,
        },
        property: { name: PROPERTY, property_name: PROPERTY, currency: "THB" },
        stay: { reservation: "RES-1001", room_number: "101", check_in_date: BD, check_out_date: "2026-12-02" },
        gst_summary: [],
        tax_summary: [],
        lines: [{ row: "CH-1", posting_date: BD, description: "ค่าห้อง", qty: 1, rate: 850, amount: 850, gst_rate: 0, gst_amount: 0, service_code: null }],
        document: { title: "Invoice" },
      })
    }
    if (method === "kamra.api.linked_records") return ok({ folios: [], orders: [], reservations: [], invoices: [] })
    if (method === "kamra.api.correct_charged_nights") return ok({ nights: [] })
    if (method === "kamra.api.reservation_folios" || method === "kamra.api.reason_codes" || method === "kamra.api.list_transaction_codes") return ok([])

    return ok({})
  })

  // 1. No terminals configured -> notice shown, no silent creation
  await page.goto(`${origin}/cashier`, { waitUntil: "networkidle" })
  await page.locator("[data-no-terminals-notice]").waitFor({ state: "visible" })

  // 2. Configure terminals (Front 1 available, Front 2 open by staff 2) -> race conflict on Front 1
  state.configured = true
  state.raceRejectFront1 = true
  await page.reload({ waitUntil: "networkidle" })
  // Only 1 available counter (Front 1) -> auto-selected while showing its name clearly
  await page.locator("[data-terminal-card='TERM-F1']").waitFor({ state: "visible" })
  await page.locator("[data-terminal-card='TERM-F2']").waitFor({ state: "visible" })
  assert.equal(await page.locator("[data-terminal-card='TERM-F2']").isDisabled(), true, "Front 2 is already open and must be disabled")
  await page.locator("[data-open-till-btn]").click()
  // Conflict error naming Front 1 appears and status refreshes!
  const errText = await page.locator("[data-cashier-error]").textContent()
  assert(errText?.includes("ฟรอนต์ 1"), `Conflict must name Front 1, got: ${errText}`)

  // 3. Normal open on Front 1 -> active banner + Criterion 2 math (1650 expected, 1600 counted -> Short 50)
  state.front1Session = null
  await page.reload({ waitUntil: "networkidle" })
  await page.locator("[data-opening-float]").fill("1000")
  await page.locator("[data-open-till-btn]").click()
  await page.locator("[data-active-till-banner]").waitFor({ state: "visible" })
  const bannerText = await page.locator("[data-active-till-banner]").textContent()
  assert(bannerText?.includes("ฟรอนต์ 1"), `Active banner must show Front 1, got: ${bannerText}`)

  await page.locator("[data-counted-cash-input]").fill("1600")
  const varText = await page.locator("[data-close-variance]").textContent()
  assert(varText?.includes("ขาด") && varText?.includes("50"), `Expected ขาด 50, got: ${varText}`)

  // Close Front 1
  await page.locator("[data-close-till-btn]").click()
  await page.locator("[data-terminal-card='TERM-F1']").waitFor({ state: "visible" })

  // 4. Admin Cashier Overview (/cashier/board)
  await page.goto(`${origin}/cashier/board`, { waitUntil: "networkidle" })
  // Front 1 (Closed): shows counted 1,600 and ขาด 50
  const f1Card = page.locator("[data-board-till='TERM-F1']")
  await f1Card.waitFor({ state: "visible" })
  const f1Var = await f1Card.locator("[data-session-variance]").textContent()
  assert(f1Var?.includes("ขาด") && f1Var?.includes("50"), `Board Front 1 must show ขาด 50, got: ${f1Var}`)

  // Front 2 (Still Open): expected 2,000 untouched, counted & variance = ยังไม่ปิดกะ (NOT 0!)
  const f2Card = page.locator("[data-board-till='TERM-F2']")
  await f2Card.waitFor({ state: "visible" })
  const f2Exp = await f2Card.locator("[data-session-expected]").textContent()
  const f2Cnt = await f2Card.locator("[data-session-counted]").textContent()
  const f2Var = await f2Card.locator("[data-session-variance]").textContent()
  assert(f2Exp?.includes("2,000"), `Front 2 expected must remain 2,000, got: ${f2Exp}`)
  assert(f2Cnt?.includes("ยังไม่ปิดกะ"), `Open shift counted must be ยังไม่ปิดกะ, got: ${f2Cnt}`)
  assert(f2Var?.includes("ยังไม่ปิดกะ"), `Open shift variance must be ยังไม่ปิดกะ, got: ${f2Var}`)

  // Legacy unspecified terminal shown separately
  const legCard = page.locator("[data-board-till='unspecified']")
  await legCard.waitFor({ state: "visible" })
  const legText = await legCard.textContent()
  assert(legText?.includes("ไม่ระบุเคาน์เตอร์"), `Legacy card must show ไม่ระบุเคาน์เตอร์, got: ${legText}`)

  // 5. Payment screen shows active counter badge
  await page.goto(`${origin}/billing/FOL-1001`, { waitUntil: "networkidle" })
  const payIndicator = await page.locator("[data-active-till-indicator]").textContent()
  assert(payIndicator?.includes(COUNTER_2), `Folio must show active counter ${COUNTER_2}, got: ${payIndicator}`)

  // 6. Responsive mobile checks (320, 375, 390, 430 px) across all Cashier screens
  for (const vp of [
    { name: "320px", width: 320, height: 568 },
    { name: "375px", width: 375, height: 812 },
    { name: "390px", width: 390, height: 844 },
    { name: "430px", width: 430, height: 932 },
  ]) {
    await page.setViewportSize({ width: vp.width, height: vp.height })
    for (const route of ["/cashier", "/cashier/board", "/cashier/sessions", "/cashier/shift-report"]) {
      await page.goto(`${origin}${route}`, { waitUntil: "networkidle" })
      await checkNoHorizontalOverflow(page, `${vp.name} ${route}`)
    }
  }

  assert.equal(pageErrors.length, 0, `Unexpected page errors: ${pageErrors.join("; ")}`)
  await browser.close()
  console.log("cashier-multi-terminal-check: ALL Item 7 flows & mobile viewports passed!")
} finally {
  vite.kill("SIGTERM")
}
