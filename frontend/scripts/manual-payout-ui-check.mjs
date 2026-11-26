/** Synthetic-only browser regression for the real manual payout React screens. */
import assert from "node:assert/strict"
import fs from "node:fs/promises"
import path from "node:path"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"
import { createServer } from "vite"

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const html = path.join(root, ".manual-payout-check.html")
const entry = path.join(root, ".manual-payout-check.tsx")
const screenshotDir = process.env.PAYOUT_SCREENSHOTS || "/tmp/travigo-manual-payout-ui"
const properties = ["SYNTHETIC-HOTEL-A", "SYNTHETIC-HOTEL-B"]
const image = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jN2cAAAAASUVORK5CYII="
let server, browser, actor = "finance", createCalls = [], paymentCalls = [], proofCalls = 0
const records = [
  { name: "VB-SYNTHETIC-OWN", recipient_type: "Technician", recipient_name: "SYNTHETIC REQUESTER", description: "Synthetic work order", expense_category: "Repairs & Maintenance", total: 100, paid: 0, outstanding: 100, currency: "THB", status: "Awaiting Approval", source_reference: "SYNTH-WO-01", entered_by: "finance@example.invalid" },
  { name: "VB-SYNTHETIC-PARTIAL", recipient_type: "Housekeeper", recipient_name: "SYNTHETIC HOUSEKEEPER", description: "Synthetic linen work", expense_category: "Staff Costs", total: 100, paid: 30, outstanding: 70, currency: "THB", status: "Part Paid", source_reference: "SYNTH-WO-02", entered_by: "other@example.invalid", approved_by: "admin@example.invalid", payments: [{ name: "SYNTH-PAY-1", amount: 30, payment_date: "2026-01-01", mode: "Bank Transfer", reference: "SYNTH-TRANSFER-1", paid_by: "finance@example.invalid", recorded_on: "2026-01-01", has_evidence: true }] },
  { name: "VB-SYNTHETIC-OTHER", recipient_type: "Other", recipient_name: "SYNTHETIC OTHER", description: "Synthetic payable", expense_category: "Other", total: 10, paid: 0, outstanding: 10, currency: "JPY", status: "Awaiting Approval", source_reference: "SYNTH-WO-OTHER", entered_by: "other@example.invalid" },
].map((r) => ({ property: properties[0], reference_only: 0, creation: "2026-01-01", payments: [], ...r }))
const permitted = (r) => ({ ...r, can_approve: ["admin", "finance"].includes(actor) && r.entered_by !== `${actor}@example.invalid`, can_pay: ["admin", "finance"].includes(actor), can_cancel: ["admin", "finance"].includes(actor), audit: [{ event: "Requested", actor: r.entered_by, on: r.creation }] })
const tick = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
try {
  await fs.mkdir(screenshotDir, { recursive: true })
  await fs.writeFile(html, '<html><body><div id="root"></div><script>localStorage.setItem("kamra_property","SYNTHETIC-HOTEL-A");localStorage.setItem("kamra-lang","en")</script><script type="module" src="/.manual-payout-check.tsx"></script></body></html>')
  await fs.writeFile(entry, 'import React from "react"; import {createRoot} from "react-dom/client"; import {MemoryRouter} from "react-router-dom"; import {AuthProvider} from "./src/lib/auth"; import {setCurrentProperty} from "./src/lib/api"; import ManualPayouts from "./src/screens/ManualPayouts"; import Payables from "./src/screens/Payables"; import {setLang} from "./src/lib/dir"; import "./src/index.css"; window.syntheticSwitchProperty=setCurrentProperty; window.syntheticSetLang=setLang; const root=createRoot(document.getElementById("root")!); const render=(screen)=>root.render(<React.StrictMode><MemoryRouter><AuthProvider><main style={{maxWidth:1200,margin:"24px auto",padding:16}}>{screen}</main></AuthProvider></MemoryRouter></React.StrictMode>); window.syntheticOpenPayables=()=>render(<Payables/>); render(<ManualPayouts/>);')
  server = await createServer({ root, server: { host: "127.0.0.1", port: 5197, strictPort: true } })
  await server.listen()
  browser = await chromium.launch({ channel: process.env.PAYOUT_BROWSER_CHANNEL || undefined, headless: true })
  const page = await browser.newPage({ viewport: { width: 1280, height: 1000 } })
  const errors = []
  page.on("pageerror", (e) => errors.push(e.message))
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url())
    if (url.origin !== "http://127.0.0.1:5197") return route.abort()
    if (!url.pathname.startsWith("/api/")) return route.continue()
    const method = url.pathname.split(".").at(-1)
    const body = route.request().postDataJSON() || {}
    const reply = (message) => route.fulfill({ json: { message } })
    if (method === "whoami") return reply({ user: `${actor}@example.invalid`, full_name: "Synthetic Display Name", roles: [actor === "office" ? "Front Desk" : actor === "finance" ? "Finance" : "Other"], can: { "Vendor Bill": actor === "reader" ? ["view_payables"] : actor === "office" ? ["view_payables", "enter_bills", "approve_bills"] : ["view_payables", "enter_bills", "approve_bills", "pay_bills"], "Housekeeping Task": ["approve_work_orders"] } })
    if (method === "property_locale") return reply({ currency_symbol: "THB ", locale: "en-GB", currency: "THB", tax_label: "Tax", tax_rates: [] })
    if (method === "vendor_bills") return reply({ bills: [] })
    if (method === "vendors") return reply({ vendors: [], categories: [] })
    if (method === "payables_aging") return reply({ totals: { balance: 0, overdue: 0, not_due: 0, d1_30: 0, d31_60: 0, d61_90: 0, d90p: 0 } })
    if (method === "list_requests") return reply({ requests: records.filter((r) => r.property === body.property && (body.status === "all" || r.status === body.status)).map(permitted), categories: ["Repairs & Maintenance", "Staff Costs", "Other"], recipient_types: ["Technician", "Housekeeper", "Guest", "Other"], currencies: ["THB", "USD", "JPY"] })
    if (method === "detail") return reply(permitted(records.find((r) => r.name === body.bill)))
    if (method === "create_request") {
      createCalls.push(body)
      const existing = records.find((r) => r.request_key === body.request_key)
      if (existing) { assert.deepEqual(body, createCalls.find((r) => r.request_key === body.request_key)); return reply(permitted(existing)) }
      const record = { ...body, name: `VB-SYNTHETIC-${records.length + 1}`, total: Number(body.amount), paid: 0, outstanding: Number(body.amount), status: "Awaiting Approval", description: body.reason, entered_by: `${actor}@example.invalid`, creation: "2026-01-01", payments: [] }
      records.push(record)
      if (createCalls.length === 1) { await tick(350); return route.fulfill({ status: 503, json: {} }) }
      return reply(permitted(record))
    }
    if (method === "record_payment") {
      paymentCalls.push(body)
      const r = records.find((r) => r.name === body.bill)
      if (!r.payments.some((p) => p.payment_key === body.payment_key)) {
        r.payments.push({ ...body, name: `SYNTH-PAY-${r.payments.length + 1}`, amount: Number(body.amount), paid_by: `${actor}@example.invalid`, recorded_on: "2026-01-01", has_evidence: true })
        r.paid += Number(body.amount); r.outstanding -= Number(body.amount)
        if (paymentCalls.length === 1) { await tick(350); return route.fulfill({ status: 503, json: {} }) }
      }
      return reply(permitted(r))
    }
    if (method === "evidence") { proofCalls++; await tick(120); return reply({ data: `data:image/png;base64,${image}` }) }
    if (method === "approve") { const r = records.find((r) => r.name === body.bill); r.status = "Approved"; return reply(permitted(r)) }
    if (method === "cancel") { const r = records.find((r) => r.name === body.bill); r.status = "Cancelled"; return reply(permitted(r)) }
    assert.fail(`Unexpected API ${url.pathname}`)
  })
  await page.goto("http://127.0.0.1:5197/.manual-payout-check.html")
  await page.getByRole("button", { name: "Request payout" }).waitFor()
  await page.getByRole("row").filter({ hasText: "VB-SYNTHETIC-OWN" }).getByRole("button", { name: "Details" }).click()
  await page.getByText("Waiting for an authorized approver other than the requester.").waitFor()
  assert.equal(await page.getByRole("button", { name: "Approve payout", exact: true }).count(), 0)
  await page.keyboard.press("Escape")
  await page.getByRole("button", { name: "Request payout" }).click()
  await page.getByRole("button", { name: "Submit for approval" }).click()
  assert.equal(createCalls.length, 0, "invalid form never submits")
  await page.getByLabel("Recipient name", { exact: true }).fill("SYNTHETIC TECHNICIAN")
  await page.getByLabel("Reason for payout").fill("Synthetic repair only")
  await page.getByLabel("Currency", { exact: true }).selectOption("JPY")
  await page.getByLabel("Amount", { exact: true }).fill("1.25")
  await page.getByRole("button", { name: "Submit for approval" }).click()
  await page.getByText("JPY amounts must be whole numbers.").waitFor()
  assert.equal(createCalls.length, 0, "JPY fractional amounts are rejected")
  await page.getByLabel("Currency", { exact: true }).selectOption("THB")
  await page.getByLabel("Amount", { exact: true }).fill("50.00")
  await page.getByLabel("Supporting document reference").fill("SYNTH-WO-03")
  await page.getByRole("button", { name: "Submit for approval" }).evaluate((button) => { button.click(); button.click() })
  await page.getByRole("button", { name: "Saving…", exact: true }).waitFor()
  await page.keyboard.press("Escape")
  assert.equal(await page.getByRole("dialog").count(), 1, "Escape cannot discard in-flight idempotency key")
  await page.getByRole("button", { name: "Retry original request" }).waitFor()
  assert.equal(createCalls.length, 1, "double click performs one mutation")
  await page.getByRole("button", { name: "Retry original request" }).click()
  await page.getByRole("status").waitFor()
  assert.equal(createCalls.length, 2)
  assert.equal(createCalls[0].request_key, createCalls[1].request_key)
  assert.equal(records.filter((r) => r.source_reference === "SYNTH-WO-03").length, 1)

  await page.getByRole("button", { name: "Request payout" }).click()
  await page.getByLabel("Recipient type").selectOption("Guest")
  await page.getByLabel("Recipient name", { exact: true }).fill("SYNTHETIC GUEST")
  await page.getByLabel("Reason for payout").fill("Synthetic reference record")
  await page.getByLabel("Amount", { exact: true }).fill("20")
  await page.getByLabel("Supporting document reference").fill("SYNTH-REFUND-01")
  await page.getByRole("button", { name: "Submit for approval" }).click()
  assert.equal(createCalls.length, 2, "guest source and acknowledgment required")
  await page.getByLabel("Original record ID").fill("FOLIO-SYNTHETIC")
  await page.getByRole("checkbox").check()
  await page.screenshot({ path: path.join(screenshotDir, "guest-reference-desktop.png"), fullPage: true })
  await page.getByRole("button", { name: "Submit for approval" }).click()
  await page.getByRole("status").waitFor()
  assert.equal(createCalls.at(-1).reference_only, 1)
  assert.equal(createCalls.at(-1).source_doctype, "Folio")

  await page.getByRole("row").filter({ hasText: "VB-SYNTHETIC-PARTIAL" }).getByRole("button", { name: "Details" }).click()
  await page.getByRole("button", { name: "Record external payment", exact: true }).click()
  await page.getByLabel("Amount", { exact: true }).fill("71")
  await page.getByRole("button", { name: "Record completed payment" }).click()
  assert.equal(paymentCalls.length, 0, "UI rejects overpay before server")
  await page.getByLabel("Amount", { exact: true }).fill("40")
  await page.getByLabel("External transaction reference").fill("SYNTH-TRANSFER-2")
  await page.getByLabel("Payment proof", { exact: true }).setInputFiles({ name: "synthetic-proof.png", mimeType: "image/png", buffer: Buffer.from(image, "base64") })
  await page.getByRole("button", { name: "Record completed payment" }).evaluate((button) => { button.click(); button.click() })
  await page.getByRole("button", { name: "Saving…", exact: true }).waitFor()
  await page.keyboard.press("Escape")
  assert.equal(await page.getByRole("dialog").count(), 1)
  await page.getByRole("button", { name: "Retry original payment" }).waitFor()
  assert.equal(paymentCalls.length, 1)
  await page.getByRole("button", { name: "Retry original payment" }).click()
  await page.getByRole("status").waitFor()
  assert.equal(paymentCalls[0].payment_key, paymentCalls[1].payment_key)
  assert.equal(records[1].outstanding, 30)
  assert.equal(records[1].payments.length, 2, "uncertain retry records payment exactly once")
  await page.getByRole("row").filter({ hasText: "VB-SYNTHETIC-PARTIAL" }).getByRole("button", { name: "Details" }).click()
  await page.getByRole("button", { name: "View private proof" }).first().click()
  await page.getByAltText("Payment proof", { exact: true }).waitFor()
  await page.screenshot({ path: path.join(screenshotDir, "partial-payment-desktop.png"), fullPage: true })
  await page.getByRole("button", { name: "View private proof" }).first().click()
  await page.evaluate((property) => window.syntheticSwitchProperty(property), properties[1])
  await page.getByText("No manual payout requests here.").waitFor()
  assert.equal(await page.getByRole("dialog").count(), 0)
  assert.equal(await page.getByAltText("Payment proof", { exact: true }).count(), 0)
  assert.equal(await page.getByText("SYNTHETIC HOUSEKEEPER", { exact: true }).count(), 0)
  await tick(200)
  assert.equal(await page.getByAltText("Payment proof", { exact: true }).count(), 0, "late proof response is discarded after property change")
  assert.equal(proofCalls, 2)

  actor = "reader"
  await page.reload()
  await page.getByRole("row").filter({ hasText: "VB-SYNTHETIC-PARTIAL" }).waitFor()
  assert.equal(await page.getByRole("button", { name: "Request payout" }).count(), 0, "custom permissions govern create visibility")
  await page.getByRole("row").filter({ hasText: "VB-SYNTHETIC-PARTIAL" }).getByRole("button", { name: "Details" }).click()
  await page.getByText("Recorded payments", { exact: true }).waitFor()
  assert.equal(await page.getByRole("button", { name: "Record external payment", exact: true }).count(), 0)
  await page.keyboard.press("Escape")
  actor = "office"
  await page.reload()
  await page.getByRole("row").filter({ hasText: "VB-SYNTHETIC-OTHER" }).getByRole("button", { name: "Details" }).click()
  await page.getByText("Waiting for an authorized approver other than the requester.").waitFor()
  assert.equal(await page.getByRole("button", { name: "Approve payout", exact: true }).count(), 0, "Office work-order approval does not grant payout approval")
  await page.keyboard.press("Escape")
  actor = "finance"
  await page.reload()
  await page.getByRole("row").filter({ hasText: "VB-SYNTHETIC-OTHER" }).getByRole("button", { name: "Details" }).click()
  await page.getByRole("button", { name: "Approve payout", exact: true }).click()
  await page.getByRole("status").waitFor()
  assert.equal(records[2].status, "Approved", "Finance explicit custom financial permission allows approval")
  actor = "admin"
  await page.reload()
  await page.getByRole("row").filter({ hasText: "VB-SYNTHETIC-OWN" }).getByRole("button", { name: "Details" }).click()
  await page.getByRole("button", { name: "Approve payout", exact: true }).click()
  await page.getByRole("status").waitFor()
  assert.equal(records[0].status, "Approved")
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: path.join(screenshotDir, "requests-mobile.png"), fullPage: true })
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true, "table scroll stays inside mobile surface")
  await page.evaluate(() => window.syntheticOpenPayables())
  await page.getByRole("button", { name: "Manual payouts", exact: true }).click()
  await page.getByRole("button", { name: "Request payout" }).waitFor()
  await page.screenshot({ path: path.join(screenshotDir, "payables-tab-mobile.png"), fullPage: true })
  await page.evaluate(() => window.syntheticSetLang("th"))
  await page.waitForFunction(() => document.documentElement.lang === "th" && !Array.from(document.querySelectorAll("h2")).some((node) => node.textContent === "Manual payouts"))
  await page.setViewportSize({ width: 1280, height: 1000 })
  await page.screenshot({ path: path.join(screenshotDir, "payables-tab-thai-desktop.png"), fullPage: true })
  assert.deepEqual(errors, [])
  console.log(`Manual payout UI passed: StrictMode, own-approval gate, custom permissions, guest reference acknowledgment, duplicate clicks, uncertain request/payment retries, partial balance, scoped private proof clear, mobile width. Screenshots: ${screenshotDir}`)
} finally {
  await browser?.close(); await server?.close()
  await fs.rm(html, { force: true }); await fs.rm(entry, { force: true })
}
