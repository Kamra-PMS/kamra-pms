#!/usr/bin/env node
/** Normal Billing/Folio routes with synthetic intercepted HTTP fixtures only.
 * No live Frappe, real income, actual receipt or external integration is used.
 */
import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"
const frontend = fileURLToPath(new URL("..", import.meta.url)), origin = `http://127.0.0.1:${Number(process.env.COUNTER_TEST_PORT || 4188)}`
const vite = spawn(process.execPath, [fileURLToPath(new URL("../node_modules/vite/bin/vite.js", import.meta.url)), "--host", "127.0.0.1", "--port", new URL(origin).port, "--strictPort"], { cwd: frontend, stdio: ["ignore", "pipe", "pipe"] })
let viteLog = "", browser, page
const diagnostics = { errors: [], console: [], requests: [] }
vite.stdout.on("data", (data) => { viteLog += data.toString() }); vite.stderr.on("data", (data) => { viteLog += data.toString() })
try {
  for (let attempt = 0; attempt < 100; attempt++) {
    if (vite.exitCode !== null) throw new Error(`Vite exited: ${viteLog.slice(-2000)}`)
    try { if ((await fetch(origin)).ok) break } catch { /* starting */ }
    if (attempt === 99) throw new Error(`Vite start timeout: ${viteLog.slice(-2000)}`)
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  browser = await chromium.launch({ ...(process.env.FINANCE_TEST_CHROMIUM ? { executablePath: process.env.FINANCE_TEST_CHROMIUM } : {}), headless: true, args: ["--no-sandbox", "--disable-dev-shm-usage"] })
  const context = await browser.newContext({ viewport: { width: 1440, height: 1100 } })
  await context.addInitScript(() => { if (!localStorage.getItem("kamra-lang")) localStorage.setItem("kamra-lang", "en"); if (!localStorage.getItem("kamra_property")) localStorage.setItem("kamra_property", "SYNTH-PROP-A") })
  page = await context.newPage()
  page.on("pageerror", (error) => diagnostics.errors.push(error.message))
  page.on("console", (message) => { if (["error", "warning"].includes(message.type())) diagnostics.console.push(message.text()) })
  let canBill = true, created = false, paid = false, closed = false
  const creates = [], receipts = []
  const description = '<img src=x onerror="window.SYNTH_EXECUTED=true"> Parking'
  const folio = () => ({ name: "SYNTH-COUNTER", property: "SYNTH-PROP-A", folio_type: "Counter", guest_name: "Synthetic buyer", status: closed ? "Closed" : "Open", invoice_number: closed ? "SYNTH-INVOICE" : null, charges_total: 120.25, tax_total: 0, grand_total: 120.25, payments_total: paid ? 120.25 : 0, balance: paid ? 0 : 120.25, charges: [{ name: "SYNTH-COUNTER-CHARGE", posting_date: "2031-03-12", charge_type: "Misc", description, amount: 120.25, gst_rate: 0, gst_amount: 0, total: 120.25 }], payments: paid ? [{ payment_kind: "Payment", posting_date: "2031-03-12", mode: "Bank Transfer", amount: 120.25, reference: "SYNTH-STAFF-RECEIPT" }] : [] })
  const invoice = () => ({ folio: folio(), property: { name: "Synthetic Hotel A", legal_name: null, logo_url: null, address: "Synthetic address", state: null, gstin: null, phone: null, email: null, sac: null, place_of_supply: null }, stay: { reservation: null, company: null }, bill_to: { name: "Synthetic buyer", gstin: null }, guest: { name: "Synthetic buyer", phone: null, email: null, nationality: null, address: "", id_type: null }, gst_summary: [], lines: [], summary_by_head: [], tax_summary: [], document: { title: closed ? "Invoice" : "Provisional Bill", is_final: closed, number: closed ? "SYNTH-INVOICE" : "SYNTH-COUNTER", date: "2031-03-12", amount_in_words: "Synthetic amount in words", footer: null, service_code_label: "Service code" } })
  await context.route("**/*", async (route) => {
    const request = route.request(), url = new URL(request.url())
    if (url.origin !== origin || url.pathname.startsWith("/socket.io")) return route.abort()
    if (!url.pathname.startsWith("/api/")) return route.continue()
    if (url.pathname.startsWith("/api/resource/")) return route.fulfill({ contentType: "application/json", body: JSON.stringify({ data: created ? [folio()] : [] }) })
    const method = decodeURIComponent(url.pathname.split("/").at(-1)); diagnostics.requests.push(method)
    let args = {}; try { args = request.postDataJSON() || {} } catch { /* GET */ }
    const reply = (message) => route.fulfill({ contentType: "application/json", body: JSON.stringify({ message }) })
    if (method === "kamra.languages.enabled_ui_languages") return reply({ enabled: ["en", "th"] })
    if (method === "kamra.api.whoami") return reply({ user: "synthetic.staff@example.invalid", full_name: "Synthetic staff", roles: ["Front Desk"], can: { Property: ["app_finance", "app_front_desk"], Folio: canBill ? ["read", "bill"] : ["read"] } })
    if (method === "kamra.api.my_properties") return reply([{ name: "SYNTH-PROP-A", property_name: "Synthetic Hotel A", city: "Fixture" }, { name: "SYNTH-PROP-B", property_name: "Synthetic Hotel B", city: "Fixture" }])
    if (method === "kamra.api.enabled_modules") return reply(["finance", "front-desk"])
    if (method === "kamra.apps.my_apps") return reply([])
    if (method === "kamra.notifications.bell") return reply({ modules: ["finance"], unread: 0, items: [] })
    if (method.endsWith("site_info")) return reply({ demo_mode: false, version: "synthetic", brand_name: "Synthetic Hotel" })
    if (method === "kamra.api.property_locale") return reply({ currency: "THB", currency_symbol: "฿", locale: "en", enabled_languages: ["en", "th"], default_language: "en", tax_rates: [0, 7], tax_label: "Tax", payment_modes: ["Cash", "Card", "Bank Transfer"], integrations: { payment_gateways: [], tax_return: false, verify_tax_id: false, verify_guest_id: false }, sells_alcohol: false })
    if (method === "kamra.api.cashier_pin_status") return reply({ required: true, has_pin: true, must_reset: false, locked: false, unlocked: true, unlock_minutes: 15 })
    if (method === "kamra.receivables.guests_owing" || method === "kamra.night_audit.night_audit_history" || method === "kamra.ledger.list_reason_codes") return reply([])
    if (method === "kamra.ledger.list_exchange_rates") return reply({ business_date: "2031-03-12", rates: [] })
    if (method === "kamra.api.allowance_requests") return reply({ requests: [], can_decide: false })
    if (method === "kamra.counter_income.counter_income_categories") { assert.ok(canBill); return reply({ currency: "THB", tax_rates: ["0.00", "7.00"], rows: [{ name: "SYNTH-MISC", description: "Incidental income", charge_type: "Misc", revenue_group: "Other", default_tax_rate: "0.00", gl_code: "SYNTH-INCOME" }] }) }
    if (method === "kamra.counter_income.create_counter_bill") {
      assert.ok(canBill); creates.push(args); assert.equal(args.amount, "120.25"); assert.equal(args.description, description); assert.equal(receipts.length, 0)
      if (creates.length === 1) return route.fulfill({ status: 409, contentType: "application/json", body: JSON.stringify({ exception: "frappe.exceptions.ValidationError: Synthetic counter retry" }) })
      created = true; return reply({ folio: "SYNTH-COUNTER", folio_type: "Counter", property: args.property, currency: "THB", business_date: "2031-03-12", amount: "120.25", tax_amount: "0.00", grand_total: "120.25", balance: "120.25", status: "Open", receipt_recorded: false })
    }
    if (method === "kamra.api.folio_invoice") return reply(invoice())
    if (method === "kamra.api.add_folio_payment") { assert.ok(canBill); receipts.push(args); assert.equal(args.kind, "Payment"); assert.equal(args.amount, "120.25"); assert.equal(args.mode, "Bank Transfer"); assert.equal(args.reference, "SYNTH-STAFF-RECEIPT"); paid = true; return reply(folio()) }
    if (method === "kamra.api.close_folio") { assert.ok(canBill && paid); closed = true; return reply(folio()) }
    return reply({})
  })
  const button = (name) => page.getByRole("button", { name, exact: true }), label = (name) => page.getByLabel(name, { exact: true })
  await page.goto(`${origin}/billing`); await button("New counter bill").click(); await label("Income description").fill("Draft for old property"); await label("Buyer name (optional)").fill("Old synthetic buyer")
  await label("Property").selectOption("SYNTH-PROP-B"); await button("New counter bill").click(); assert.equal(await label("Income description").inputValue(), ""); assert.equal(await label("Buyer name (optional)").inputValue(), "")
  await label("Property").selectOption("SYNTH-PROP-A"); await button("New counter bill").click(); await label("Income description").fill(description); await label("Amount before tax").fill("120.25"); await label("Income category").selectOption("SYNTH-MISC"); await label("Buyer name (optional)").fill("Synthetic buyer"); await label("Counter income tax rate").selectOption("0.00")
  await button("Create unpaid counter bill").click(); await page.getByRole("alert").filter({ hasText: "Synthetic counter retry" }).waitFor(); await button("Create unpaid counter bill").click()
  await page.getByRole("heading", { name: "Record actual receipt", exact: true }).waitFor(); assert.equal(creates.length, 2); assert.equal(creates[0].idempotency_key, creates[1].idempotency_key); assert.equal(receipts.length, 0, "charge-only creation leaves payment for later")
  assert.deepEqual(await label("Payment kind").locator("option").evaluateAll((options) => options.map((option) => option.value)), ["Payment"])
  assert.equal(await page.getByRole("heading", { name: "Post a charge", exact: true }).count(), 0); assert.equal(await button("Void").count(), 0); assert.equal(await button("Settle & continue stay").count(), 0); assert.equal(await button("Split folio").count(), 0); assert.equal(await button("Payment link").count(), 0)
  assert.equal(await page.locator('img[src="x"]').count(), 0); assert.equal(await page.evaluate(() => window.SYNTH_EXECUTED === true), false)
  await label("Payment method").selectOption("Bank Transfer"); await label("Payment amount").fill("120.25"); await label("Payment reference").fill("SYNTH-STAFF-RECEIPT")
  page.once("dialog", (dialog) => dialog.dismiss()); await button("Confirm actual receipt").click(); assert.equal(receipts.length, 0, "cancelled receipt confirmation posts nothing")
  page.once("dialog", (dialog) => dialog.accept()); const received = page.waitForResponse((response) => response.url().endsWith("kamra.api.add_folio_payment")); await button("Confirm actual receipt").click(); await received
  await page.waitForFunction(() => document.querySelector('[aria-label="Payment amount"]')?.value === ""); assert.equal(receipts.length, 1)
  await button("Close & generate invoice").click(); await button("Print invoice").waitFor(); assert.equal(closed, true)
  canBill = false; await page.goto(`${origin}/billing`); await page.getByRole("table").waitFor(); assert.equal(await button("New counter bill").count(), 0)
  paid = false; closed = false; await page.goto(`${origin}/billing/SYNTH-COUNTER`); await button("Print folio").waitFor(); assert.equal(await button("Confirm actual receipt").count(), 0); assert.equal(await button("Close & generate invoice").count(), 0)
  assert.deepEqual(diagnostics.errors, [])
  console.log("counter-income-check: normal Billing/Folio routes, freeform text safety, property draft reset, charge-only unpaid creation, scoped replay key, explicit cancelled/confirmed manual receipt, existing close/print path and bill-role boundaries passed (synthetic HTTP fixtures only)")
} catch (error) {
  console.error("counter-income-check diagnostics:", JSON.stringify({ url: page?.url(), body: page ? (await page.locator("body").innerText().catch(() => "Unavailable")).slice(0, 14000) : "Browser not opened", ...diagnostics, vite: viteLog.slice(-6000) }, null, 2)); throw error
} finally { if (browser) await browser.close(); vite.kill("SIGTERM") }
