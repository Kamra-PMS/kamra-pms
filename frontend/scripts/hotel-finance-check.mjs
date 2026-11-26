#!/usr/bin/env node
/** Normal SPA route, synthetic intercepted HTTP fixtures only. No live Frappe,
 * private site, real statement or actual financial posting. All API/socket and
 * external requests are intercepted before Vite can proxy them.
 */
import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"
const frontend = fileURLToPath(new URL("..", import.meta.url))
const origin = `http://127.0.0.1:${Number(process.env.FINANCE_TEST_PORT || 4187)}`
const vite = spawn(process.execPath, [fileURLToPath(new URL("../node_modules/vite/bin/vite.js", import.meta.url)), "--host", "127.0.0.1", "--port", new URL(origin).port, "--strictPort"], { cwd: frontend, stdio: ["ignore", "pipe", "pipe"] })
let output = "", browser, diagnosticPage
const diagnostics = { pageErrors: [], console: [], failedRequests: [], apiMethods: [] }
vite.stdout.on("data", (data) => { output += data.toString() })
vite.stderr.on("data", (data) => { output += data.toString() })
try {
  for (let attempt = 0; attempt < 100; attempt++) {
    if (vite.exitCode !== null) throw new Error(`Vite exited: ${output.slice(-1200)}`)
    try { if ((await fetch(origin)).ok) break } catch { /* starting */ }
    if (attempt === 99) throw new Error(`Vite start timeout: ${output.slice(-1200)}`)
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  browser = await chromium.launch({ ...(process.env.FINANCE_TEST_CHROMIUM ? { executablePath: process.env.FINANCE_TEST_CHROMIUM } : {}), headless: true, args: ["--no-sandbox", "--disable-dev-shm-usage"] })
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true })
  await context.addInitScript(() => { if (!localStorage.getItem("kamra-lang")) localStorage.setItem("kamra-lang", "en"); if (!localStorage.getItem("kamra_property")) localStorage.setItem("kamra_property", "SYNTH-PROP-A") })
  const page = await context.newPage(), errors = [], creates = [], matches = []
  diagnosticPage = page
  page.on("pageerror", (error) => { errors.push(error.message); diagnostics.pageErrors.push(error.message) })
  page.on("console", (message) => { if (["error", "warning"].includes(message.type())) diagnostics.console.push(`${message.type()}: ${message.text()}`) })
  page.on("requestfailed", (request) => { if (request.url().startsWith(origin)) diagnostics.failedRequests.push({ url: request.url(), failure: request.failure()?.errorText }) })
  let uploaded = false, importCount = 0, reviewCount = 0, remaining = "850.00", reportAllowed = true, sourceAllowed = true
  const claim = { name: "SYNTH-CLAIM-1", property: "SYNTH-PROP-A", reservation: "SYNTH-RES-1", folio: "SYNTH-FOLIO-1", channel: "Agoda", currency: "THB", collection_mode: "Agoda Collect", commission_mode: "Deducted", gross_amount: "1000.00", commission_amount: "150.00", expected_amount: "850.00", source_ref: "SYNTH-BOOKING-1", evidence: "Synthetic verified terms", business_date: "2031-03-12", status: "Open", ledger_refs: ["SYNTH-LEDGER-AR"], charge_refs: ["SYNTH-CHARGE-1"] }
  const imports = [{ name: "SYNTH-IMP-AGODA", kind: "Agoda", template: "travigo-agoda-v1", status: "Approved", row_count: 1 }, { name: "SYNTH-IMP-BANK", kind: "Bank", template: "travigo-bank-v1", status: "Approved", row_count: 2 }], allocations = []
  const rows = () => [
    { name: "SYNTH-ROW-AGODA", statement_import: "SYNTH-IMP-AGODA", kind: "Agoda", row_id: "SYNTH-OTA-ROW", batch_ref: "SYNTH-BATCH-1", booking_ref: "SYNTH-BOOKING-1", posting_date: "2031-03-12", currency: "THB", entry_kind: "Payout", signed_amount: "850.00", allocated_amount: remaining === "850.00" ? "0.00" : "400.00", remaining_amount: remaining, status: remaining === "850.00" ? "Unmatched" : "Partial", source_ref: "SYNTH-OTA-SOURCE" },
    { name: "SYNTH-ROW-BANK", statement_import: "SYNTH-IMP-BANK", kind: "Bank", row_id: "SYNTH-BANK-ROW", posting_date: "2031-03-12", currency: "THB", entry_kind: "Credit", signed_amount: "850.00", allocated_amount: remaining === "850.00" ? "0.00" : "400.00", remaining_amount: remaining, status: remaining === "850.00" ? "Unmatched" : "Partial", source_ref: "SYNTH-BANK-TRANSFER", batch: false, claim_count: remaining === "850.00" ? 0 : 1, allocation_count: remaining === "850.00" ? 0 : 1 },
    { name: "SYNTH-ROW-BATCH", statement_import: "SYNTH-IMP-BANK", kind: "Bank", row_id: "SYNTH-BATCH-BANK-ROW", posting_date: "2031-03-12", currency: "THB", entry_kind: "Credit", signed_amount: "1500.00", allocated_amount: "1500.00", remaining_amount: "0.00", status: "Matched", source_ref: "SYNTH-BANK-BATCH-TRANSFER", batch: true, claim_count: 2, allocation_count: 2 },
  ]
  const report = (property, date) => ({ property, business_date: date || "2031-03-12", currency: "THB", version: 1, generated_at: "2031-03-12 18:00:00", generated_by: "synthetic.finance@example.invalid", source_digest: "SYNTH-SOURCE-DIGEST", totals: { sales: property === "SYNTH-PROP-B" ? "222.00" : date === "2031-03-10" ? "777.00" : "1000.00", ota_expected_created: "850.00", ota_ar_opening: "0.00", ota_ar_debits: "1000.00", ota_ar_credits: "150.00", ota_ar_closing: remaining, ota_bank_received: remaining === "850.00" ? "0.00" : "400.00", ota_refunds: "0.00", ota_adjustments: "0.00", ota_offsets: "0.00", bank_unmatched: remaining, imports_pending: 0 }, claims: [claim], statement_rows: rows(), allocations, journal: [{ name: "SYNTH-LEDGER-AR", business_date: date || "2031-03-12", folio: claim.folio, ledger: "AR", debit: "1000.00", credit: "0.00", source_doctype: "OTA Finance Claim", source_name: claim.name }], cashier: { net: "0.00", by_mode: [], source_refs: [], excluded_noncash: [] }, checks: [{ key: "ar_bridge", ok: true, detail: "OTA AR movement agrees with the ledger." }] })
  let releaseOld, seenOld
  const oldSeen = new Promise((resolve) => { seenOld = resolve }), oldGate = new Promise((resolve) => { releaseOld = resolve })
  await context.route("**/*", async (route) => {
    const request = route.request(), url = new URL(request.url())
    if (url.origin !== origin || url.pathname.startsWith("/socket.io")) return route.abort()
    if (!url.pathname.startsWith("/api/")) return route.continue()
    const method = decodeURIComponent(url.pathname.split("/").at(-1))
    diagnostics.apiMethods.push(method)
    let args = {}; try { args = request.postDataJSON() || {} } catch { /* multipart */ }
    const reply = (message) => route.fulfill({ contentType: "application/json", body: JSON.stringify({ message }) })
    if (method === "kamra.api.whoami") return reply({ user: "synthetic.finance@example.invalid", full_name: "Synthetic Finance", roles: ["Finance"], can: { Property: ["app_finance"], "OTA Finance Claim": ["read", "create_claim"], "OTA Statement Import": ["read"], "OTA Statement Row": ["read"], "OTA Finance Allocation": sourceAllowed ? ["read"] : [], "City Ledger Entry": reportAllowed ? ["view_financials"] : [], "Folio Ledger Entry": ["export_books"] } })
    if (method === "kamra.api.my_properties") return reply([{ name: "SYNTH-PROP-A", property_name: "Synthetic Hotel A", city: "Fixture" }, { name: "SYNTH-PROP-B", property_name: "Synthetic Hotel B", city: "Fixture" }])
    if (method === "kamra.api.enabled_modules") return reply(["finance"])
    if (method === "kamra.languages.enabled_ui_languages") return reply({ enabled: ["en", "th"] })
    if (method === "kamra.api.property_locale") return reply({ currency: "THB", currency_symbol: "฿", locale: "en", enabled_languages: ["en", "th"], default_language: "en" })
    if (method === "kamra.api.cashier_pin_status") return reply({ required: false, has_pin: false, unlocked: true })
    if (method === "kamra.notifications.bell") return reply({ modules: ["finance"], unread: 0, items: [] })
    if (method.endsWith("site_info")) return reply({ demo_mode: false, version: "synthetic", brand_name: "Synthetic Hotel" })
    if (method === "kamra.ota_finance.list_claims") return reply({ rows: args.property === "SYNTH-PROP-B" ? [] : [{ ...claim, status: remaining === "850.00" ? "Open" : "Partial", allocated_amount: remaining === "850.00" ? "0.00" : "400.00", bank_allocated_amount: remaining === "850.00" ? "0.00" : "400.00", outstanding_amount: remaining }] })
    if (method === "kamra.ota_finance.preview_claim") return reply({ folio: args.folio, source_ref: "SYNTH-BOOKING-2", gross_amount: "2500.01", currency: "THB", reservation: "SYNTH-RES-2", collection_mode: "Property Collect", eligibility: "Ready for verified source review" })
    if (method === "kamra.ota_finance.create_claim") {
      creates.push(args)
      if (creates.length === 1) return route.fulfill({ status: 409, contentType: "application/json", body: JSON.stringify({ exception: "frappe.exceptions.ValidationError: Synthetic retry with the same action key" }) })
      assert.equal(args.gross_amount, "2500.01"); assert.equal(args.commission_amount, "0.00"); assert.equal(args.collection_mode, "Property Collect")
      return reply({ ...claim, name: "SYNTH-CLAIM-2", ...args })
    }
    if (method === "kamra.ota_finance_reconciliation.list_statements") { assert.ok(sourceAllowed, "custom allocation-read denial blocks private evidence fetches"); return reply(args.property === "SYNTH-PROP-B" ? { imports: [], rows: [], allocations: [] } : { imports, rows: rows(), allocations }) }
    if (method === "kamra.ota_finance_reconciliation.upload_statement") {
      uploaded = true
      const multipart = request.postDataBuffer()?.toString() || ""
      assert.ok(multipart.includes("SYNTH-PROP-A")); assert.ok(!multipart.includes('name="doctype"'))
      return reply({ file: "SYNTH-PRIVATE-FILE", file_name: "statement-private.csv", size: 100 })
    }
    if (method === "kamra.ota_finance_reconciliation.import_statement") {
      importCount++; assert.ok(uploaded); assert.equal(args.file, "SYNTH-PRIVATE-FILE"); assert.equal(args.template, "travigo-agoda-v1")
      imports.push({ name: "SYNTH-IMP-PENDING", kind: "Agoda", template: args.template, status: "Pending Review", row_count: 1 })
      return reply({ name: "SYNTH-IMP-PENDING", status: "Pending Review", row_count: 1, duplicate: false })
    }
    if (method === "kamra.ota_finance_reconciliation.review_import") {
      reviewCount++; assert.equal(args.note, "Verified synthetic source totals")
      const item = imports.find((value) => value.name === args.statement_import); item.status = args.approve ? "Approved" : "Rejected"; item.review_note = args.note
      return reply({ name: item.name, status: item.status })
    }
    if (method === "kamra.ota_finance_reconciliation.allocate") {
      matches.push(args); assert.equal(args.amount, "400.00"); assert.equal(args.bank_row, "SYNTH-ROW-BANK"); assert.deepEqual(JSON.parse(args.statement_rows), [{ row: "SYNTH-ROW-AGODA", amount: "400.00" }])
      remaining = "450.00"
      const item = { ...args, name: "SYNTH-ALLOCATION-1", status: "Posted", currency: "THB", ledger_effect: "400.00", cash_amount: "400.00", business_date: "2031-03-12", ledger_ref: "SYNTH-LEDGER-ALLOCATION" }; allocations.push(item); return reply(item)
    }
    if (method === "kamra.hotel_finance_reports.daily_close") {
      assert.ok(reportAllowed && sourceAllowed, "reader lacking financial/source permission must not fetch a financial report")
      if (args.business_date === "2031-03-11") { seenOld(); await oldGate }
      return reply(report(args.property, args.business_date))
    }
    if (method === "kamra.hotel_finance_reports.export_close") return reply({ filename: `synthetic-close.${args.format}`, mime_type: "application/json", content: JSON.stringify(report(args.property, args.business_date)), source_digest: "SYNTH-SOURCE-DIGEST" })
    if (method === "kamra.apps.my_apps" || method.includes("connected_apps") || method.includes("list_apps")) return reply([])
    return reply({})
  })
  const button = (name) => page.getByRole("button", { name, exact: true }), label = (name) => page.getByLabel(name, { exact: true })
  await page.goto(`${origin}/hotel-finance`)
  await page.getByRole("heading", { name: "Hotel Finance", exact: true }).waitFor()
  await page.getByText("SYNTH-SOURCE-DIGEST", { exact: false }).waitFor()
  assert.equal(await page.getByRole("link", { name: "Hotel Finance", exact: true }).count(), 1)
  await button("OTA claims").click(); await label("Folio ID").fill("SYNTH-FOLIO-2"); await button("Inspect source folio").click()
  await page.waitForFunction(() => document.querySelector('[aria-label="Posted accommodation gross"]')?.value === "2500.01")
  assert.equal(await label("Agoda booking reference").inputValue(), "SYNTH-BOOKING-2")
  await label("Commission treatment").selectOption("None"); await label("Collection and commission evidence").fill("Verified synthetic property collect terms")
  await button("Record claim").click(); await page.getByRole("alert").filter({ hasText: "Synthetic retry" }).waitFor()
  await button("Record claim").click(); await page.getByRole("status").filter({ hasText: "OTA claim recorded" }).waitFor()
  assert.equal(creates.length, 2); assert.equal(creates[0].idempotency_key, creates[1].idempotency_key)
  await button("Statements").click()
  await label("Filter statement rows").selectOption("Batch")
  await page.getByText("Batch: 2 claims · 2 allocations", { exact: true }).waitFor()
  assert.equal(await page.locator("tbody").getByText("SYNTH-ROW-BATCH", { exact: true }).count(), 1)
  assert.equal(await page.locator("tbody").getByText("SYNTH-ROW-BANK", { exact: true }).count(), 0)
  await label("Filter statement rows").selectOption("all")
  await label("Private CSV file").setInputFiles({ name: "synthetic.csv", mimeType: "text/csv", buffer: Buffer.from("row_id,batch_ref,booking_ref,posting_date,currency,kind,amount\nSYNTH-ROW,SYNTH-BATCH,SYNTH-BOOKING-1,2031-03-12,THB,Payout,850.00") })
  await button("Upload privately and import").click(); await page.getByRole("status").filter({ hasText: "No receipt has been posted" }).waitFor(); assert.equal(importCount, 1)
  await label("Review note for SYNTH-IMP-PENDING").fill("Verified synthetic source totals"); await button("Approve statement").click(); await page.getByRole("status").filter({ hasText: "approved for matching" }).waitFor(); assert.equal(reviewCount, 1)
  await button("Match and review").click(); await label("OTA claim").selectOption("SYNTH-CLAIM-1"); await label("Approved bank row").selectOption("SYNTH-ROW-BANK"); await label("Amount to allocate").fill("400.00")
  await page.getByRole("checkbox").check(); await label("Evidence allocation for SYNTH-OTA-ROW").fill("400.00"); await label("Allocation review note").fill("Partial synthetic verified sources")
  await button("Confirm reviewed allocation").click(); await page.getByRole("status").filter({ hasText: "Reviewed allocation recorded" }).waitFor(); assert.equal(matches.length, 1)
  await page.getByText("SYNTH-LEDGER-ALLOCATION", { exact: true }).waitFor(); await button("Statements").click(); await label("Filter statement rows").selectOption("Partial")
  assert.equal(await page.locator("tbody").getByText("Partial", { exact: true }).count(), 2); assert.ok(await page.getByText("THB 450.00", { exact: true }).count())
  await button("Daily close").click(); const download = page.waitForEvent("download"); await button("Export audit JSON").click(); assert.equal((await download).suggestedFilename(), "synthetic-close.json")
  await label("Business date").fill("2031-03-11"); await oldSeen; await label("Business date").fill("2031-03-10"); await page.getByText("THB 777.00", { exact: true }).waitFor()
  const oldResponse = page.waitForResponse((response) => response.url().endsWith("kamra.hotel_finance_reports.daily_close") && response.request().postDataJSON()?.business_date === "2031-03-11"); releaseOld(); await oldResponse
  assert.equal(await label("Business date").inputValue(), "2031-03-10"); assert.equal(await page.getByText("THB 777.00", { exact: true }).count(), 1)
  await label("Property").selectOption("SYNTH-PROP-B"); await page.getByText("THB 222.00", { exact: true }).waitFor(); await button("OTA claims").click(); await page.getByText("No OTA claims have been recorded for this property.", { exact: true }).waitFor()
  assert.equal(await page.getByText("SYNTH-CLAIM-1", { exact: true }).count(), 0); assert.equal(await label("Folio ID").inputValue(), "")
  reportAllowed = false; await page.reload(); await page.getByText("Your role can review OTA records. Financial report access is required to view daily close.", { exact: true }).waitFor(); await button("OTA claims").click()
  await page.getByRole("heading", { name: "OTA claims · current property", exact: true }).waitFor()
  sourceAllowed = false; await page.reload(); await button("Statements").click()
  await page.getByText("Statement access is required to review or match private financial evidence.", { exact: true }).waitFor()
  assert.equal(await page.getByRole("button", { name: "Upload privately and import", exact: true }).count(), 0)
  sourceAllowed = true
  await page.evaluate(() => { localStorage.setItem("kamra-lang", "th") }); await page.reload()
  await page.getByRole("heading", { name: "การเงินโรงแรม", exact: true }).waitFor(); await button("ลูกหนี้ OTA").click(); await page.getByRole("heading", { name: "บันทึกเงื่อนไขเก็บเงิน OTA", exact: true }).waitFor()
  assert.deepEqual(errors, [])
  console.log("hotel-finance-check: normal SPA route/menu, decimal strings, replay keys, private upload/import/review, partial and batch visibility, audit download, stale-date guard, property isolation, report permission separation and Thai copy passed (synthetic HTTP fixtures only)")
} catch (error) {
  const body = diagnosticPage ? await diagnosticPage.locator("body").innerText().catch(() => "Unable to read body") : "Browser did not open"
  const state = diagnosticPage ? await diagnosticPage.evaluate(() => ({ language: document.documentElement.lang, storedLanguage: localStorage.getItem("kamra-lang"), property: localStorage.getItem("kamra_property") })).catch(() => ({})) : {}
  console.error("hotel-finance-check failure diagnostics:", JSON.stringify({ url: diagnosticPage?.url(), state, body: body.slice(0, 12000), ...diagnostics, vite: output.slice(-6000) }, null, 2))
  throw error
} finally { if (browser) await browser.close(); vite.kill("SIGTERM") }
