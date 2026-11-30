#!/usr/bin/env node
/** Full UI regression with synthetic local API fixtures; every API request is intercepted. */
import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { fileURLToPath } from "node:url"
import path from "node:path"
import { chromium } from "playwright"

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const port = Number(process.env.APARTMENT_TEST_PORT || 5197)
const origin = `http://127.0.0.1:${port}`
const vite = spawn(process.execPath, [path.join(root, "node_modules/vite/bin/vite.js"), "--host", "127.0.0.1", "--port", String(port), "--strictPort"], { cwd: root, stdio: ["ignore", "pipe", "pipe"] })
let serverOutput = ""
vite.stdout.on("data", (data) => { serverOutput += data })
vite.stderr.on("data", (data) => { serverOutput += data })
let browser
const calls = []
const forbidden = []
const businessDate = "2026-11-26"
let lease = null
let role = "Front Desk"
let permissionMode = "roles"
let financeDepositDenied = false
let debtMode = "unavailable"
let failClose = true
let unitInspectionReady = false
const workOrders = []
const position = { lease: "SYNTH-LEASE-1", property: "SYNTH-PROP-A", received: "0.00", withheld: "0.00", applied: "0.00", refunded: "0.00", held: "0.00", can_manage: true, nonposting: true, events: [] }
const meters = { readings: [], latest_deltas: [] }
const rows = [{ period_start: "2026-01-31", period_end: "2026-07-31", due_date: "2026-01-31", amount: "72000.00" }]
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const depositPosition = () => {
  const finance = role === "Finance" || role === "Hotel Admin"
  return { ...position, can_approve_finance: finance && !financeDepositDenied,
    allowed_event_types: [...(lease?.status === "Active" ? ["Receipt"] : []), ...(finance ? ["Withheld", "Applied", "RefundConfirmed"] : [])] }
}
const debtPosition = () => ({
  available: debtMode !== "unavailable", unlinked_lease_count: 2,
  outstanding: debtMode === "paid" ? "0.00" : "1500.00", overdue: debtMode === "paid" ? "0.00" : "500.00",
  unpaid_invoice_count: debtMode === "paid" ? 0 : 2, overdue_invoice_count: debtMode === "paid" ? 0 : 1,
  source: "existing_posted_city_ledger", currency: null, reason: debtMode === "unavailable" ? "Synthetic AR viewing is unavailable." : "",
  items: debtMode === "paid" ? [] : [{ lease: "SYNTH-LEASE-1", folio: "SYNTH-FOLIO-1", invoice_number: "SYNTH-POSTED-INV-1", due_date: "2026-11-01", outstanding: "500.00", currency: "THB", is_overdue: true }, { lease: "SYNTH-LEASE-1", folio: "SYNTH-FOLIO-2", invoice_number: "SYNTH-POSTED-INV-2", due_date: "2026-12-01", outstanding: "1000.00", currency: "THB", is_overdue: false }],
})

async function mock(route) {
  const request = route.request()
  const url = new URL(request.url())
  if (url.origin !== origin) { forbidden.push(request.url()); return route.abort() }
  const method = decodeURIComponent(url.pathname.split("/api/method/")[1] || "")
  if (!method) return route.fulfill({ json: { data: [] } })
  const params = request.postDataJSON() || {}
  calls.push({ method, params })
  let data = []
  if (method === "kamra.languages.enabled_ui_languages") data = { enabled: ["en"] }
  else if (method === "kamra.api.whoami") data = {
    user: "synthetic-staff@example.invalid", full_name: `Synthetic ${role}`, roles: [role],
    ...(permissionMode === "roles" ? {} : { can: { Property: ["app_front_desk"], "Apartment Lease": permissionMode === "read" ? ["read"] : [] } }),
  }
  else if (method === "kamra.api.my_properties") data = [{ name: "SYNTH-PROP-A", property_name: "Synthetic property A" }, { name: "SYNTH-PROP-B", property_name: "Synthetic property B" }]
  else if (method === "kamra.api.property_locale") data = { currency_symbol: "THB", currency: "THB", locale: "en-GB", tax_label: "Tax", id_types: [], payment_modes: [], instant_payment_modes: [], outlet_payment_modes: [], integrations: { payment_gateways: [] } }
  else if (method === "kamra.public_api.site_info") data = { demo_mode: true, version: "synthetic", brand_name: "Synthetic PMS" }
  else if (method === "kamra.api.enabled_modules") data = ["front-desk", "revenue", "finance", "housekeeping", "operations"]
  else if (method === "kamra.apartment.options") data = { today: businessDate, currency: "THB", currency_symbol: "THB", can_manage: role !== "Revenue Manager", rooms: [{ name: `${params.property}-101`, room_number: "101", room_type: "Synthetic type" }, { name: `${params.property}-102`, room_number: "102", room_type: "Synthetic type" }] }
  else if (method === "kamra.apartment.list_leases") data = lease && lease.property === params.property ? [lease] : []
  else if (method === "kamra.apartment_portal.attention") data = { property: params.property, as_of: businessDate, items: [], unpaid_status_available: debtMode !== "unavailable", unpaid_status: debtPosition(), unpaid_status_reason: debtPosition().reason }
  else if (method === "kamra.apartment_portal.capabilities") data = { property: params.property, portal_available: false, reason: "Verified identity is not configured." }
  else if (method === "kamra.apartment_import.preview_import") data = { property: params.property, normalized_rows: params.rows, totals: { rows: params.rows.length, deposit_total: params.reconciliation.deposit_total, opening_due_total: params.reconciliation.opening_due_total }, fingerprint: "SYNTH-IMPORT-FINGERPRINT", errors: [], can_apply: true, limitations: ["Rooms must already exist at this property; room creation is not supported."] }
  else if (method === "kamra.apartment_import.apply_import") data = { property: params.property, applied: [{ lease: "SYNTH-IMPORTED-LEASE-2" }] }
  else if (method === "kamra.apartment_billing.billing_status") data = { lease: params.lease, property: lease?.property || "SYNTH-PROP-A", account: null, linked: false, can_bind: false, can_post: false, can_receive: false, dependency: "Synthetic existing payer binding is required.", currency: "THB", tax_rates: ["0"], payment_modes: [], planned_schedule: [], bills: [], receipts: [], revenue_categories: [] }
  else if (method === "kamra.apartment_work_orders.create_order") {
    workOrders.push({ ...params, name: "SYNTH-CLEANING-OLD-101", property: lease.property, room: params.room || lease.room,
      room_number: params.room?.endsWith("101") ? "101" : lease.room_number, status: "PendingApproval", can_update: false,
      requested_by: "Synthetic staff", requested_at: businessDate, history: [], attachments: [] })
    data = { lease: params.lease }
  }
  else if (method === "kamra.apartment_work_orders.list_orders" || method === "kamra.apartment_work_orders.list_my_orders") data = {
    ...(params.lease ? { lease: params.lease } : { property: params.property }), orders: params.lease ? workOrders : [], assignees: [], handover_blocked: false, handover_message: "",
    capabilities: { can_request: !!params.lease && role !== "Revenue Manager", can_approve_ops: false, can_approve_finance: false, can_assign: false, can_inspect: false },
  }
  else if (method === "kamra.apartment.preview_schedule") data = { start_date: params.start_date, end_date: "2029-02-28", term_end: "2029-02-28", billing_interval_months: params.billing_interval_months, monthly_rent: params.monthly_rent, schedule: rows, total: "444000.00", proration_basis: "anniversary_month_actual_days" }
  else if (method === "kamra.apartment.create_lease") {
    lease = { ...params, name: "SYNTH-LEASE-1", room_number: "101", room_type: "Synthetic type", room_block: "SYNTH-BLOCK-101", effective_end_date: params.end_date, status: "Active", schedule: rows, schedule_total: "444000.00", history: [],
      occupancy_segments: [{ room: params.room, room_block: "SYNTH-BLOCK-101", from_date: params.start_date, to_date: "9999-12-31", handover_status: "Current" }], pending_unit_handovers: [] }
    data = lease
  } else if (method === "kamra.apartment.get_lease") data = lease
  else if (method === "kamra.apartment.renew_lease") {
    lease = { ...lease, end_date: params.end_date, effective_end_date: params.end_date, history: [...lease.history, { action: "Renew", reason: params.reason, recorded_at: businessDate, recorded_by: "Synthetic staff", old_end_date: lease.end_date, new_end_date: params.end_date }] }
    data = lease
  } else if (method === "kamra.apartment.move_lease") {
    const oldSegment = { ...lease.occupancy_segments.at(-1), to_date: params.move_date, handover_status: "Pending", vacated_on: `${businessDate} 08:00:00` }
    const currentSegment = { room: params.room, room_block: "SYNTH-BLOCK-102", from_date: params.move_date, to_date: "9999-12-31", handover_status: "Current" }
    lease = { ...lease, room: params.room, room_number: "102", room_block: "SYNTH-BLOCK-102", occupancy_segments: [...lease.occupancy_segments.slice(0, -1), oldSegment, currentSegment], pending_unit_handovers: [oldSegment],
      history: [...lease.history, { action: "Move", reason: params.reason, recorded_at: businessDate, recorded_by: "Synthetic staff", old_room: lease.room, new_room: params.room }] }
    data = lease
  } else if (method === "kamra.apartment.handover_unit") {
    if (!unitInspectionReady) return route.fulfill({ status: 409, json: { _server_messages: JSON.stringify([JSON.stringify({ message: "Synthetic previous-room cleaning inspection is still pending." })]) } })
    lease = { ...lease, occupancy_segments: lease.occupancy_segments.map((segment) => segment.room_block === params.room_block
      ? { ...segment, handover_status: "Ready", ready_date: params.ready_date, ready_reason: params.reason, ready_by: "Synthetic staff", ready_on: `${businessDate} 11:00:00` } : segment), pending_unit_handovers: [] }
    data = lease
  } else if (method === "kamra.apartment.close_lease") {
    if (failClose) {
      failClose = false
      return route.fulfill({ status: 409, json: { _server_messages: JSON.stringify([JSON.stringify({ message: "Synthetic conflict: reload current lease." })]) } })
    }
    lease = { ...lease, status: "Handover Pending", close_date: params.close_date, effective_end_date: params.close_date }
    data = lease
  } else if (method === "kamra.apartment.handover_lease") {
    assert.equal(lease.pending_unit_handovers.length, 0, "final handover requires prior-room handovers")
    lease = { ...lease, status: "Closed", ready_date: params.ready_date, occupancy_segments: lease.occupancy_segments.map((segment) => segment.handover_status === "Current" ? { ...segment, to_date: params.ready_date, handover_status: "Ready", ready_date: params.ready_date, ready_reason: params.reason } : segment) }
    data = lease
  } else if (method === "kamra.apartment_deposit.deposit_position") data = depositPosition()
  else if (method === "kamra.apartment_deposit.record_deposit_event") {
    const field = { Receipt: "received", Withheld: "withheld", Applied: "applied", RefundConfirmed: "refunded" }[params.event_type]
    position[field] = (Number(position[field]) + Number(params.amount)).toFixed(2)
    position.held = (Number(position.received) - Number(position.withheld) - Number(position.applied) - Number(position.refunded)).toFixed(2)
    position.events.push({ ...params, name: `SYNTH-EVENT-${position.events.length + 1}`, recorded_by: "Synthetic staff", recorded_at: businessDate })
    data = depositPosition()
  } else if (method === "kamra.apartment_meters.list_readings") data = meters
  else if (method === "kamra.apartment_meters.record_reading") {
    meters.readings.push({ ...params, name: `SYNTH-METER-${meters.readings.length + 1}`, property: lease.property, room: lease.room, room_number: lease.room_number, water_delta: null, electricity_delta: null, recorded_by: "Synthetic staff", recorded_at: businessDate })
    data = meters
  } else if (method === "kamra.apartment_moveout.get_moveout_summary") data = { lease: params.lease, property: lease?.property || "SYNTH-PROP-A", room: lease?.room || "SYNTH-ROOM-101", status: lease?.status || "Active", notice_date: null, scheduled_move_out_date: null, notice_period_days: 30, recommended_notice_days: 30, actual_move_out_date: lease?.close_date || null, inspection_status: "", inspection_note: "", inspection_evidence: "", deposit_received: "0.00", confirmed_deductions: "0.00", settlement_status: "", settlement_net_amount: "0.00", refund_due_days: 0, refund_due_date: null, settlement_paid_at: null, settlement_paid_reference: "" }
  else if (/^kamra\.apartment/.test(method)) throw new Error(`Unexpected Apartment endpoint ${method}`)
  return route.fulfill({ json: { message: data } })
}

try {
  let ready = false
  for (let i = 0; i < 100; i++) {
    if (vite.exitCode !== null) throw new Error(`Vite stopped: ${serverOutput}`)
    try { if ((await fetch(origin)).ok) { ready = true; break } } catch {}
    await pause(100)
  }
  assert.ok(ready, `Vite did not start: ${serverOutput}`)
  console.log("apartment-browser-check: launching local synthetic browser")
  browser = await chromium.launch({ ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}), headless: true, timeout: 30000, args: ["--no-sandbox", "--no-zygote", "--single-process"] })
  console.log("apartment-browser-check: browser ready")
  const context = await browser.newContext({ viewport: { width: 1440, height: 1100 } })
  await context.addInitScript(() => { localStorage.setItem("kamra_property", "SYNTH-PROP-A"); localStorage.setItem("kamra-lang", "en") })
  await context.route("**/*", (route) => {
    const url = new URL(route.request().url())
    if (url.hostname === "fonts.googleapis.com" || url.hostname === "fonts.gstatic.com") return route.fulfill({ contentType: "text/css", body: "" })
    if (url.origin !== origin) { forbidden.push(url.href); return route.abort() }
    if (url.pathname.startsWith("/api/")) return mock(route)
    if (url.pathname.startsWith("/socket.io")) return route.abort()
    return route.continue()
  })
  const page = await context.newPage()
  const errors = []
  page.on("pageerror", (error) => errors.push(error.message))
  await page.goto(`${origin}/apartment`)
  console.log("apartment-browser-check: app loaded")
  await page.getByRole("heading", { name: "Apartment", exact: true }).waitFor()
  await page.getByRole("link", { name: "Apartment", exact: true }).waitFor()
  await page.getByRole("button", { name: "New lease", exact: true }).click()
  const form = page.getByRole("region", { name: "New apartment lease" })
  await form.getByLabel("Room", { exact: true }).selectOption("SYNTH-PROP-A-101")
  await form.getByLabel("Tenant name", { exact: true }).fill("Synthetic tenant only")
  await form.getByLabel("Lease term", { exact: true }).selectOption("custom")
  await form.getByLabel("Number of lease months").fill("37")
  await form.getByLabel("Lease start date", { exact: true }).fill("2026-01-31")
  await form.getByLabel("Billing interval", { exact: true }).selectOption("6")
  await form.getByLabel("Monthly rent THB").fill("12000")
  await form.getByRole("button", { name: "Preview schedule" }).click()
  await form.getByRole("button", { name: "Create lease and block room" }).waitFor()
  const previewCall = calls.find((c) => c.method === "kamra.apartment.preview_schedule")
  assert.equal(previewCall.params.term_months, 37)
  assert.equal(previewCall.params.billing_interval_months, 6)
  assert.equal(previewCall.params.end_date, "")
  assert.equal(calls.filter((c) => c.method === "kamra.apartment.create_lease").length, 0)
  await form.getByLabel("Billing interval", { exact: true }).selectOption("12")
  assert.equal(await form.getByRole("button", { name: "Create lease and block room" }).count(), 0)
  await form.getByRole("button", { name: "Preview schedule" }).click()
  await form.getByRole("button", { name: "Create lease and block room" }).click()
  await page.getByRole("region", { name: "Lease details", exact: true }).waitFor()
  const create = calls.find((c) => c.method === "kamra.apartment.create_lease").params
  assert.equal(create.end_date, "2029-02-28")
  assert.equal(create.billing_interval_months, 12)
  assert.ok(create.idempotency_key.length > 20)
  const detail = page.getByRole("region", { name: "Lease details", exact: true })
  const deposit = page.getByRole("region", { name: "Deposit facts", exact: true })
  await deposit.getByText("Record a deposit fact", { exact: true }).click()
  assert.deepEqual(await deposit.getByLabel("Deposit event").locator("option").evaluateAll((options) => options.map((option) => option.value)), ["Receipt"], "Front Desk may record receipts but has no financial deposit options")
  await deposit.getByLabel("Deposit amount THB").fill("20000")
  await deposit.getByLabel("Transaction or document reference").fill("SYNTH-RECEIPT-1")
  await deposit.getByLabel("Deposit reason").fill("Synthetic receipt verified manually")
  await deposit.getByRole("checkbox").check()
  await deposit.getByRole("button", { name: "Record deposit fact", exact: true }).click()
  await deposit.getByText("Synthetic receipt verified manually", { exact: true }).waitFor()
  assert.equal(position.held, "20000.00")
  const meter = page.getByRole("region", { name: "Meter readings", exact: true })
  await meter.getByText("Add meter reading", { exact: true }).click()
  await meter.getByLabel("Reading date", { exact: true }).fill("2026-01-31")
  await meter.getByLabel("Water meter", { exact: true }).fill("10.125")
  await meter.getByLabel("Electricity meter", { exact: true }).fill("100.500")
  await meter.getByRole("checkbox").check()
  await meter.getByRole("button", { name: "Record meter reading", exact: true }).click()
  await meter.getByText("10.125", { exact: true }).waitFor()
  assert.equal(meters.readings[0].kind, "initial")
  assert.equal(meters.readings[0].lease, "SYNTH-LEASE-1")

  await detail.getByRole("button", { name: "Renew lease", exact: true }).click()
  let action = page.getByRole("form", { name: "Renew lease", exact: true })
  await action.getByLabel("New contract end (exclusive)").fill("2030-01-31")
  await action.getByLabel("Reason", { exact: true }).fill("Synthetic renewal")
  await action.getByRole("checkbox").check()
  await action.getByRole("button", { name: "Confirm change" }).click()
  await page.getByText("Synthetic renewal", { exact: true }).waitFor()
  assert.equal(lease.name, "SYNTH-LEASE-1")
  assert.equal(position.held, "20000.00")
  await detail.getByRole("button", { name: "Move room", exact: true }).click()
  action = page.getByRole("form", { name: "Move room", exact: true })
  await action.getByLabel("New room", { exact: true }).selectOption("SYNTH-PROP-A-102")
  await action.getByLabel("Reason", { exact: true }).fill("Synthetic actual room move")
  await action.getByRole("checkbox").check()
  await action.getByRole("button", { name: "Confirm change" }).click()
  await page.getByText("Synthetic actual room move", { exact: true }).waitFor()
  assert.equal(lease.room, "SYNTH-PROP-A-102")
  assert.equal(calls.find((c) => c.method === "kamra.apartment.move_lease").params.move_date, businessDate)
  const previousRooms = detail.getByRole("region", { name: "Pending previous-room handovers", exact: true })
  await previousRooms.getByText("Room 101", { exact: true }).waitFor()
  assert.equal(lease.occupancy_segments[0].handover_status, "Pending", "moving out does not release the prior unit")
  assert.equal(lease.occupancy_segments[1].handover_status, "Current")
  assert.equal(lease.occupancy_segments[1].to_date, "9999-12-31")
  const workQueue = detail.getByRole("region", { name: "Apartment work orders", exact: true })
  await workQueue.getByLabel("Unit for this work request", { exact: true }).selectOption("SYNTH-PROP-A-101")
  await workQueue.getByLabel("Work type", { exact: true }).selectOption("cleaning")
  await workQueue.getByLabel("Title", { exact: true }).fill("Synthetic old-room cleaning")
  await workQueue.getByLabel("Description", { exact: true }).fill("Synthetic cleaning request for the vacated room only")
  await workQueue.getByRole("button", { name: "Submit for office approval", exact: true }).click()
  await workQueue.getByRole("heading", { name: "101 · Synthetic old-room cleaning", exact: true }).waitFor()
  assert.equal(calls.find((c) => c.method === "kamra.apartment_work_orders.create_order").params.room, "SYNTH-PROP-A-101", "old-room work requests target the scoped previous unit")
  await previousRooms.getByRole("button", { name: "Confirm room 101 ready", exact: true }).click()
  let priorHandover = detail.getByRole("form", { name: "Previous-room handover", exact: true })
  await priorHandover.getByLabel("Previous-room ready date (exclusive)").fill(businessDate)
  await priorHandover.getByLabel("Previous-room handover reason").fill("Synthetic prior-room inspection complete")
  await priorHandover.getByRole("checkbox").check()
  await priorHandover.getByRole("button", { name: "Confirm previous-room handover", exact: true }).click()
  await page.getByText("Synthetic previous-room cleaning inspection is still pending.", { exact: true }).waitFor()
  assert.equal(await priorHandover.getByLabel("Previous-room handover reason").inputValue(), "Synthetic prior-room inspection complete")
  assert.equal(await priorHandover.getByRole("button", { name: "Confirm previous-room handover", exact: true }).isDisabled(), true)
  assert.equal(lease.occupancy_segments[0].handover_status, "Pending", "failed inspection keeps the old room blocked")
  unitInspectionReady = true
  workOrders[0] = { ...workOrders[0], status: "Closed", inspection_note: "Synthetic staff inspection complete" }
  await page.getByRole("button", { name: "Refresh leases", exact: true }).click()
  await previousRooms.getByRole("button", { name: "Confirm room 101 ready", exact: true }).click()
  priorHandover = detail.getByRole("form", { name: "Previous-room handover", exact: true })
  await priorHandover.getByLabel("Previous-room handover reason").fill("Synthetic prior-room inspection complete")
  await priorHandover.getByRole("checkbox").check()
  await priorHandover.getByRole("button", { name: "Confirm previous-room handover", exact: true }).click()
  await page.getByText("Previous room handover recorded. The current room stays blocked until its own handover.", { exact: true }).waitFor()
  assert.equal(await previousRooms.count(), 0)
  assert.equal(lease.occupancy_segments[0].handover_status, "Ready")
  assert.equal(lease.occupancy_segments[1].handover_status, "Current")
  assert.equal(lease.occupancy_segments[1].to_date, "9999-12-31", "separate prior-room handover leaves the new room blocked")
  assert.equal(lease.status, "Active")
  assert.equal(await workQueue.getByLabel("Unit for this work request", { exact: true }).locator('option[value="SYNTH-PROP-A-101"]').count(), 0, "a handed-over previous unit is no longer a new work-request target")
  assert.deepEqual(calls.find((c) => c.method === "kamra.apartment.handover_unit").params, {
    lease: "SYNTH-LEASE-1", room_block: "SYNTH-BLOCK-101", ready_date: businessDate, reason: "Synthetic prior-room inspection complete",
  })
  await detail.getByRole("button", { name: "Close lease", exact: true }).click()
  action = page.getByRole("form", { name: "Close lease", exact: true })
  await action.getByLabel("Close date (exclusive)").fill(businessDate)
  await action.getByLabel("Reason", { exact: true }).fill("Synthetic handover pending")
  await action.getByRole("checkbox").check()
  await action.getByRole("button", { name: "Confirm change" }).click()
  await page.getByText("The update result could not be confirmed. Refresh this lease before trying again.", { exact: true }).waitFor()
  assert.equal(await action.getByLabel("Reason", { exact: true }).inputValue(), "Synthetic handover pending")
  assert.equal(await action.getByRole("button", { name: "Confirm change" }).isDisabled(), true)
  await page.getByRole("button", { name: "Refresh leases", exact: true }).click()
  await detail.getByRole("button", { name: "Close lease", exact: true }).click()
  action = page.getByRole("form", { name: "Close lease", exact: true })
  await action.getByLabel("Close date (exclusive)").fill(businessDate)
  await action.getByLabel("Reason", { exact: true }).fill("Synthetic handover pending")
  await action.getByRole("checkbox").check()
  await action.getByRole("button", { name: "Confirm change" }).click()
  await detail.getByRole("button", { name: "Confirm handover ready", exact: true }).waitFor()
  assert.equal(lease.status, "Handover Pending")
  assert.equal(calls.filter((c) => c.method === "kamra.apartment.handover_lease").length, 0)
  assert.equal(await deposit.getByLabel("Deposit event").locator('option[value="Receipt"]').count(), 0)
  assert.equal(await deposit.getByText("Record a deposit fact", { exact: true }).count(), 0, "Front Desk has no deposit finance actions after close")
  role = "Finance"
  debtMode = "posted"
  await page.reload()
  await page.getByRole("button", { name: "Open", exact: true }).click()
  await detail.getByRole("button", { name: "Confirm handover ready", exact: true }).waitFor()
  const attention = page.getByRole("region", { name: "Apartment attention and import", exact: true })
  const postedDebt = attention.getByRole("region", { name: "Posted lease debt", exact: true })
  await postedDebt.getByText("SYNTH-POSTED-INV-1", { exact: true }).waitFor()
  assert.ok((await postedDebt.textContent()).includes("THB 1,500.00"), "null helper currency uses the property currency")
  assert.equal((await postedDebt.textContent()).includes("444,000.00"), false, "planned rent is not posted debt")
  await attention.getByText("2 leases have no confirmed payer link. Their rent is outside posted debt totals; a zero posted balance does not mean these leases are paid.", { exact: true }).waitFor()
  debtMode = "paid"
  await page.getByRole("button", { name: "Refresh leases", exact: true }).click()
  await postedDebt.getByText("THB 0.00", { exact: true }).first().waitFor()
  assert.equal(await postedDebt.getByText("SYNTH-POSTED-INV-1", { exact: true }).count(), 0)
  await attention.getByText("2 leases have no confirmed payer link. Their rent is outside posted debt totals; a zero posted balance does not mean these leases are paid.", { exact: true }).waitFor()
  debtMode = "unavailable"
  await page.getByRole("button", { name: "Refresh leases", exact: true }).click()
  await attention.getByText("Synthetic AR viewing is unavailable.", { exact: true }).waitFor()
  assert.equal(await postedDebt.count(), 0, "unavailable financial capability hides even fixture totals and invoice items")
  financeDepositDenied = true
  await deposit.getByRole("button", { name: "Refresh deposit", exact: true }).click()
  await deposit.getByText("Withholding, applying or confirming a refund of the deposit requires Finance or Hotel Admin approval.", { exact: true }).waitFor()
  assert.equal(await deposit.getByText("Record a deposit fact", { exact: true }).count(), 0, "Finance role cannot override explicit server denial")
  financeDepositDenied = false
  await deposit.getByRole("button", { name: "Refresh deposit", exact: true }).click()
  await deposit.getByText("Record a deposit fact", { exact: true }).click()
  assert.deepEqual(await deposit.getByLabel("Deposit event").locator("option").evaluateAll((options) => options.map((option) => option.value)), ["Withheld", "Applied", "RefundConfirmed"])
  for (const [eventType, amount, reference, reason] of [
    ["Withheld", "500", "SYNTH-REPAIR-1", "Synthetic documented repair deduction"],
    ["RefundConfirmed", "19500", "SYNTH-REFUND-1", "Synthetic actual refund confirmed manually"],
  ]) {
    await deposit.getByLabel("Deposit event").selectOption(eventType)
    await deposit.getByLabel("Deposit amount THB").fill(amount)
    await deposit.getByLabel("Transaction or document reference").fill(reference)
    await deposit.getByLabel("Deposit reason").fill(reason)
    await deposit.getByRole("checkbox").check()
    await deposit.getByRole("button", { name: "Record deposit fact", exact: true }).click()
    await deposit.getByText(reason, { exact: true }).waitFor()
  }
  assert.equal(position.held, "0.00")
  assert.equal(position.withheld, "500.00")
  assert.equal(position.refunded, "19500.00")
  await detail.getByRole("button", { name: "Confirm handover ready", exact: true }).click()
  action = page.getByRole("form", { name: "Confirm handover ready", exact: true })
  await action.getByLabel("Room ready date (exclusive)").fill(businessDate)
  await action.getByLabel("Reason", { exact: true }).fill("Synthetic inspection complete")
  await action.getByRole("checkbox").check()
  await action.getByRole("button", { name: "Confirm change" }).click()
  await detail.getByText("Handover complete", { exact: true }).waitFor()
  assert.equal(lease.status, "Closed")
  if (process.env.APARTMENT_SCREENSHOT) { await page.evaluate(() => window.scrollTo(0, 0)); await page.screenshot({ path: process.env.APARTMENT_SCREENSHOT, fullPage: true }) }

  await page.getByRole("button", { name: "New lease", exact: true }).click()
  await form.getByLabel("Tenant name", { exact: true }).fill("Draft that must not cross properties")
  await page.getByLabel("Property", { exact: true }).selectOption("SYNTH-PROP-B")
  await page.getByText("No apartment leases for this property.", { exact: true }).waitFor()
  assert.equal(await page.getByRole("region", { name: "Lease details", exact: true }).count(), 0)
  assert.equal(await page.getByRole("region", { name: "New apartment lease", exact: true }).count(), 0)
  await page.getByRole("button", { name: "New lease", exact: true }).click()
  assert.equal(await form.getByLabel("Tenant name", { exact: true }).inputValue(), "")
  assert.equal(await form.getByLabel("Room", { exact: true }).locator('option[value="SYNTH-PROP-A-101"]').count(), 0)
  assert.ok(calls.some((c) => c.method === "kamra.apartment.options" && c.params.property === "SYNTH-PROP-B"))
  role = "Revenue Manager"
  await page.reload()
  await page.getByRole("heading", { name: "Apartment", exact: true }).waitFor()
  await page.getByRole("link", { name: "Apartment", exact: true }).waitFor()
  assert.equal(await page.getByRole("button", { name: "New lease", exact: true }).count(), 0)
  await page.getByLabel("Property", { exact: true }).selectOption("SYNTH-PROP-A")
  await page.getByRole("button", { name: "Open", exact: true }).click()
  await page.getByRole("region", { name: "Deposit facts", exact: true }).waitFor()
  assert.equal(await page.getByText("Record a deposit fact", { exact: true }).count(), 0)
  assert.equal(await page.getByText("Add meter reading", { exact: true }).count(), 0)
  role = "Finance"
  await page.reload()
  await page.getByRole("link", { name: "Apartment", exact: true }).waitFor()
  await page.getByRole("button", { name: "New lease", exact: true }).waitFor()
  const imports = page.getByRole("region", { name: "Apartment attention and import", exact: true })
  await imports.getByText("Import existing tenancies", { exact: true }).click()
  await imports.getByLabel("Source CSV or JSON").setInputFiles({ name: "synthetic-opening.csv", mimeType: "text/csv", buffer: Buffer.from("external_id,room,tenant_name,start_date,end_date,monthly_rent,deposit_received,opening_due\nSYNTH-OPENING-2,SYNTH-PROP-A-101,Synthetic imported tenant,2026-01-01,2027-01-01,8000,0,0\n") })
  await imports.getByLabel("Source row count").fill("1")
  await imports.getByLabel("Source deposit total").fill("0")
  await imports.getByLabel("Source opening due total").fill("0")
  await imports.getByRole("button", { name: "Preview and reconcile import" }).click()
  await imports.getByRole("button", { name: "Apply reconciled opening facts" }).waitFor()
  assert.equal(calls.filter((call) => call.method === "kamra.apartment_import.apply_import").length, 0)
  await imports.getByLabel("Source row count").fill("2")
  assert.equal(await imports.getByRole("button", { name: "Apply reconciled opening facts" }).count(), 0)
  await imports.getByLabel("Source row count").fill("1")
  await imports.getByRole("button", { name: "Preview and reconcile import" }).click()
  await imports.getByRole("checkbox").check()
  await imports.getByRole("button", { name: "Apply reconciled opening facts" }).click()
  await imports.getByText("Applied 1 reconciled source rows.", { exact: true }).waitFor()
  assert.equal(calls.find((call) => call.method === "kamra.apartment_import.apply_import").params.preview_hash, "SYNTH-IMPORT-FINGERPRINT")
  role = "Front Desk"
  permissionMode = "read"
  await page.reload()
  await page.getByRole("link", { name: "Apartment", exact: true }).waitFor()
  assert.equal(await page.getByRole("button", { name: "New lease", exact: true }).count(), 0)
  permissionMode = "none"
  const beforeRevoked = calls.filter((c) => /^kamra\.apartment(?!_work_orders)/.test(c.method)).length
  await page.reload()
  await page.getByText("You do not have permission to view apartment leases.", { exact: true }).waitFor()
  assert.equal(calls.filter((c) => /^kamra\.apartment(?!_work_orders)/.test(c.method)).length, beforeRevoked)
  permissionMode = "roles"
  role = "Housekeeping"
  const beforeDenied = calls.filter((c) => /^kamra\.apartment(?!_work_orders)/.test(c.method)).length
  await page.reload()
  await page.getByText("You do not have permission to view apartment leases.", { exact: true }).waitFor()
  assert.equal(await page.getByRole("link", { name: "Apartment", exact: true }).count(), 0)
  assert.equal(calls.filter((c) => /^kamra\.apartment(?!_work_orders)/.test(c.method)).length, beforeDenied)
  await page.goto(`${origin}/apartment-work`)
  await page.getByRole("heading", { name: "Apartment work queue", exact: true, level: 1 }).waitFor()
  await page.getByText("No work orders in this queue.", { exact: true }).waitFor()
  assert.ok(calls.some((call) => call.method === "kamra.apartment_work_orders.list_my_orders" && call.params.property === "SYNTH-PROP-A"))
  assert.equal(calls.filter((c) => /^kamra\.apartment(?!_work_orders)/.test(c.method)).length, beforeDenied)
  assert.deepEqual(forbidden, [])
  assert.deepEqual(errors, [])
  assert.equal(calls.some((c) => /invoice|payout|bank_transfer|post_ledger/.test(c.method)), false)
  console.log("apartment-browser-check: menu, long-term/cadence preview, explicit create, server-scoped receipt/deduction/refund, posted/paid/unavailable debt with unlinked warnings, meter baseline, renew/move same lease, previous-unit cleaning request and inspection conflict, separate previous-unit handover with current unit still held, close conflict, final handover, reconciled import, worker-only queue, property switch and Finance/Revenue/read-denied roles passed (all APIs mocked)")
} finally {
  await browser?.close()
  vite.kill("SIGTERM")
}
