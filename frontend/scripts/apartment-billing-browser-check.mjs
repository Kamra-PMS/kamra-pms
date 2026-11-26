#!/usr/bin/env node
/** Actual billing component, synthetic API/books, no runtime or external requests. */
import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { fileURLToPath } from "node:url"
import path from "node:path"
import { chromium } from "playwright"

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const port = Number(process.env.APARTMENT_BILLING_TEST_PORT || 5202)
const origin = `http://127.0.0.1:${port}`
const vite = spawn(process.execPath, [path.join(root, "node_modules/vite/bin/vite.js"), "--host", "127.0.0.1", "--port", String(port), "--strictPort"], { cwd: root, stdio: ["ignore", "pipe", "pipe"] })
let output = "", browser
vite.stdout.on("data", value => { output += value })
vite.stderr.on("data", value => { output += value })
const calls = [], forbidden = [], errors = []
const positions = Object.fromEntries(["L1", "L2"].map(lease => [lease, {
  lease, property: lease === "L1" ? "P1" : "P2", linked: false, account: null,
  can_bind: lease === "L1", can_post: false, can_receive: false,
  dependency: "Finance must confirm an existing payer before posting.", currency: "THB", tax_rates: ["0", "7"],
  business_date: "2026-11-26", payment_modes: ["Cash", "Bank Transfer"], revenue_categories: [{ charge_type: "Laundry", label: "Laundry" }, { charge_type: "Misc", label: "Miscellaneous" }],
  planned_schedule: [{ period_start: "2026-01-31", period_end: "2026-02-28", due_date: "2026-01-31", amount: "1000.00" }, { period_start: "2026-02-28", period_end: "2026-03-31", due_date: "2026-02-28", amount: "1000.00" }],
  bills: [], receipts: [],
}]))
const seen = new Map()
let failChargeOnce = true
const pause = ms => new Promise(resolve => setTimeout(resolve, ms))
const text = value => JSON.stringify({ message: value })
const harness = `<!doctype html><html><head><meta charset="utf-8"></head><body><div id="root"></div><script type="module">
import RefreshRuntime from '/@react-refresh';
RefreshRuntime.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>type=>type;window.__vite_plugin_react_preamble_installed__=true;
import React from '/node_modules/.vite/deps/react.js';
import ReactDOM from '/node_modules/.vite/deps/react-dom_client.js';
const {default:ApartmentBilling}=await import('/src/components/ApartmentBilling.tsx');
localStorage.setItem('kamra-lang','en');
const root=ReactDOM.createRoot(document.getElementById('root'));
window.setSyntheticLease=(lease,canManage=true)=>root.render(React.createElement(React.StrictMode,null,React.createElement(ApartmentBilling,{lease,canManage})));
window.setSyntheticLease('L1');
</script></body></html>`

async function api(route) {
  const request = route.request(), method = request.url().split("/api/method/")[1]
  const params = request.postDataJSON() || {}
  calls.push({ method, params })
  if (!method?.startsWith("kamra.apartment_billing.")) throw new Error(`Unexpected API ${method}`)
  const position = positions[params.lease]
  if (!position) throw new Error("Unexpected lease")
  if (method.endsWith(".billing_status")) return route.fulfill({ contentType: "application/json", body: text(position) })
  if (method.endsWith(".bind_account")) {
    assert.equal(params.confirmed_payer, 1)
    position.linked = true; position.account = params.account
    position.can_post = true; position.can_receive = true; position.dependency = ""
  } else if (method.endsWith(".post_rent_bill") || method.endsWith(".post_charge")) {
    const prior = seen.get(params.idempotency_key)
    if (!prior) {
      seen.set(params.idempotency_key, true)
      const plan = position.planned_schedule.find(row => row.period_start === params.period_start)
      const folio = `F${position.bills.length + 1}`
      position.bills.push({ folio, invoice_number: `INV-${folio}`, kind: plan ? "Rent" : "Charge", period_start: plan?.period_start, period_end: plan?.period_end, description: plan ? `Rent ${plan.period_start}` : params.description, total: plan?.amount || Number(params.amount).toFixed(2), paid: "0.00", outstanding: plan?.amount || Number(params.amount).toFixed(2) })
      if (!plan && failChargeOnce) {
        failChargeOnce = false
        return route.fulfill({ status: 409, contentType: "application/json", body: JSON.stringify({ _server_messages: JSON.stringify([JSON.stringify({ message: "Synthetic uncertain charge result. Reload existing books." })]) }) })
      }
    }
  } else if (method.endsWith(".record_receipt")) {
    assert.ok(params.idempotency_key.length > 20)
    assert.equal(params.amount, params.allocations.reduce((sum, row) => sum + Number(row.amount), 0).toString())
    if (!seen.has(params.idempotency_key)) {
      seen.set(params.idempotency_key, true)
      for (const row of params.allocations) {
        const bill = position.bills.find(bill => bill.folio === row.folio)
        assert.ok(Number(row.amount) <= Number(bill.outstanding))
        bill.paid = (Number(bill.paid) + Number(row.amount)).toFixed(2)
        bill.outstanding = (Number(bill.total) - Number(bill.paid)).toFixed(2)
      }
      const payment = `PAY-${position.receipts.length + 1}`
      position.receipts.push({ payment, reference: params.reference, received_on: params.received_on, amount: Number(params.amount).toFixed(2), allocations: params.allocations, reversed: false, existing_document_url: `/printview?doctype=City%20Ledger%20Entry&name=${payment}` })
    }
  } else throw new Error(`Unexpected mutation ${method}`)
  return route.fulfill({ contentType: "application/json", body: text(position) })
}

try {
  let ready = false
  for (let i = 0; i < 100; i++) {
    if (vite.exitCode !== null) throw new Error(output)
    try { if ((await fetch(origin)).ok) { ready = true; break } } catch {}
    await pause(100)
  }
  assert.ok(ready, output)
  browser = await chromium.launch({ ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}), headless: true, args: ["--no-sandbox", "--no-zygote", "--single-process"] })
  const context = await browser.newContext()
  await context.route("**/*", route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin) { forbidden.push(url.href); return route.abort() }
    if (url.pathname === "/__apartment_billing_test__") return route.fulfill({ contentType: "text/html", body: harness })
    if (url.pathname.startsWith("/api/")) return api(route)
    if (url.pathname.startsWith("/socket.io")) return route.abort()
    return route.continue()
  })
  const page = await context.newPage()
  page.on("pageerror", error => { errors.push(error.message); console.error(error.message) })
  await page.goto(`${origin}/__apartment_billing_test__`)
  const billing = page.getByRole("region", { name: "Apartment bills and receipts" })
  await billing.getByRole("heading", { name: "Bills, money received and outstanding" }).waitFor()
  await billing.getByLabel("Existing payer account ID", { exact: true }).fill("SYNTHETIC-EXISTING-PAYER")
  await billing.getByLabel("Payer confirmation reason").fill("Finance checked the existing synthetic payer")
  assert.ok(await billing.getByRole("button", { name: "Confirm existing payer" }).isDisabled())
  await billing.getByLabel("I confirmed this existing account is the tenant's payer account at this property.").check()
  await billing.getByRole("button", { name: "Confirm existing payer" }).click()
  await billing.getByText("SYNTHETIC-EXISTING-PAYER", { exact: true }).waitFor()
  for (const [index, period] of ["2026-01-31", "2026-02-28"].entries()) {
    await billing.getByLabel("Service period", { exact: true }).selectOption(period)
    await billing.getByLabel("Property tax rate", { exact: true }).nth(0).selectOption("0")
    await billing.getByLabel("Posting reason", { exact: true }).nth(0).fill("Issue synthetic rent")
    await billing.getByLabel("Post this invoice only; no money received is recorded.").check()
    await billing.getByRole("button", { name: "Post rent invoice" }).click()
    await billing.getByText(`INV-F${index + 1}`, { exact: true }).waitFor()
  }
  assert.equal(positions.L1.receipts.length, 0)
  await billing.getByLabel("Charge name, for example laundry or parking").fill("Synthetic parking")
  await billing.getByLabel("Existing revenue category").selectOption("Misc")
  await billing.getByLabel("Amount before tax", { exact: true }).fill("80")
  await billing.getByLabel("Property tax rate", { exact: true }).nth(1).selectOption("0")
  await billing.getByLabel("Unique charge reference").fill("PARKING-REF-1")
  await billing.getByLabel("Posting reason", { exact: true }).nth(1).fill("Synthetic parking used")
  await billing.getByLabel("Post this charge only; collection is separate.").check()
  await billing.getByRole("button", { name: "Post charge invoice" }).click()
  await billing.getByText("Synthetic uncertain charge result. Reload existing books.", { exact: true }).waitFor()
  assert.ok(await billing.getByRole("button", { name: "Post charge invoice" }).isDisabled())
  assert.equal(await billing.getByLabel("Charge name, for example laundry or parking").inputValue(), "Synthetic parking")
  await billing.getByRole("button", { name: "Reload billing" }).click()
  await billing.getByText("INV-F3", { exact: true }).waitFor()
  await billing.getByRole("button", { name: "Post charge invoice" }).click()
  await billing.getByLabel("Charge name, for example laundry or parking").waitFor()
  await page.waitForFunction(() => document.querySelectorAll('td').length >= 15)
  const chargeCalls = calls.filter(row => row.method.endsWith(".post_charge"))
  assert.equal(chargeCalls.length, 2)
  assert.equal(chargeCalls[0].params.idempotency_key, chargeCalls[1].params.idempotency_key)
  assert.equal(positions.L1.bills.length, 3)

  async function receive(amount, parts, reference) {
    const expectedReceipt = positions.L1.receipts.length + 1
    await billing.getByLabel("Actual received amount", { exact: true }).fill(amount)
    await billing.getByLabel("Received by", { exact: true }).selectOption("Cash")
    await billing.getByLabel("Received date", { exact: true }).fill("2026-11-26")
    await billing.getByLabel("External receipt or bank-credit reference").fill(reference)
    for (const [folio, allocated] of parts) await billing.getByLabel(`Allocate to INV-${folio}`, { exact: true }).fill(allocated)
    await billing.getByLabel("I verified this money was received outside PMS and the allocations match. This does not initiate or approve a transfer.").check()
    await billing.getByRole("button", { name: "Record receipt and allocate" }).click()
    await billing.getByText(new RegExp(`PAY-${expectedReceipt}`)).waitFor()
  }
  await receive("500", [["F1", "500"]], "EXTERNAL-CASH-1")
  await billing.getByLabel("Actual received amount", { exact: true }).fill("1001")
  await billing.getByLabel("Allocate to INV-F1", { exact: true }).fill("1001")
  assert.ok(await billing.getByRole("button", { name: "Record receipt and allocate" }).isDisabled())
  await receive("1000", [["F1", "500"], ["F2", "500"]], "EXTERNAL-CASH-2")
  assert.equal(positions.L1.bills[0].outstanding, "0.00")
  assert.equal(positions.L1.bills[1].outstanding, "500.00")
  assert.equal(positions.L1.receipts.length, 2)
  assert.equal(await billing.getByRole("link", { name: "View existing payment document" }).count(), 2)

  await page.evaluate(() => window.setSyntheticLease("L1", false))
  await page.waitForFunction(() => [...document.querySelectorAll('button')].every(button => !/Post rent invoice|Post charge invoice|Record receipt and allocate/.test(button.textContent)))
  assert.equal(await billing.getByRole("button", { name: "Post rent invoice" }).count(), 0)
  assert.equal(await billing.getByRole("button", { name: "Record receipt and allocate" }).count(), 0)
  assert.equal(await billing.getByRole("link", { name: "View existing payment document" }).count(), 2)

  await page.evaluate(() => window.setSyntheticLease("L2"))
  await billing.getByText("Finance must confirm an existing payer before posting.", { exact: true }).waitFor()
  assert.equal(await billing.getByText("SYNTHETIC-EXISTING-PAYER", { exact: true }).count(), 0)
  assert.equal(await billing.getByRole("button", { name: "Confirm existing payer" }).count(), 0)
  assert.equal(await billing.getByRole("button", { name: "Record receipt and allocate" }).count(), 0)
  assert.deepEqual(forbidden, [])
  assert.deepEqual(errors, [])
  console.log("apartment-billing-browser-check: explicit payer, rent/adhoc posting separate from cash, uncertain retry key, partial/multiple bill allocation, overpayment prevention, existing receipt documents, live read-only revocation and property/lease reset passed (all APIs mocked)")
} finally {
  await browser?.close()
  vite.kill("SIGTERM")
}

