#!/usr/bin/env node
/** Actual WorkOrders React UI; synthetic users/photos, every application API mocked. */
import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { createHash } from "node:crypto"
import { fileURLToPath } from "node:url"
import path from "node:path"
import { chromium } from "playwright"

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const port = Number(process.env.APARTMENT_WORK_TEST_PORT || 5203)
const origin = `http://127.0.0.1:${port}`
const vite = spawn(process.execPath, [path.join(root, "node_modules/vite/bin/vite.js"), "--host", "127.0.0.1", "--port", String(port), "--strictPort"], { cwd: root, stdio: ["ignore", "pipe", "pipe"] })
let output = "", browser, page, actor = "front", injectForeign = false
vite.stdout.on("data", value => { output += value })
vite.stderr.on("data", value => { output += value })
const calls = [], forbidden = [], pageErrors = [], handlerErrors = [], orders = [], photos = new Map(), keys = new Map()
const now = "2026-11-26 12:00:00"
// A generated 2x2 red JPEG and 1x1 PNG, never a photograph of a person or property.
const jpeg = "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAA0JCgsKCA0LCgsODg0PEyAVExISEyccHhcgLikxMC4pLSwzOko+MzZGNywtQFdBRkxOUlNSMj5aYVpQYEpRUk//2wBDAQ4ODhMREyYVFSZPNS01T09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT0//wAARCAACAAIDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDn6KKK8Y/ST//Z"
const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jVb0AAAAASUVORK5CYII=", "base64")
const pause = ms => new Promise(resolve => setTimeout(resolve, ms))
const user = () => actor === "worker" ? "hk" : actor === "other" ? "other" : "front"
const office = () => actor === "front"
const event = (order, action, note = "") => order.history.push({ action, by: user(), at: now, note, status: order.status })
const visible = order => office() || order.assigned_to === user() || order.requested_by === user()
function queue(params, propertyMode = false) {
  const caps = { can_request: office() && !propertyMode, can_approve_ops: office(), can_approve_finance: false, can_assign: office(), can_inspect: office() }
  return { ...(propertyMode ? { property: params.property } : { lease: params.lease }), capabilities: caps,
    assignees: office() ? [{ name: "hk", full_name: "Synthetic Housekeeper", kinds: ["cleaning", "issue"] }] : [],
    handover_blocked: orders.some(order => !["Closed", "Rejected"].includes(order.status)), handover_message: "",
    orders: orders.filter(visible).map(source => {
      const order = structuredClone(source)
      order.can_update = order.assigned_to === user() && ["Assigned", "InProgress"].includes(order.status)
      order.can_upload_evidence = (order.status === "InProgress" && order.assigned_to === user()) || (order.status === "PendingApproval" && office())
      if (injectForeign && order.status === "InProgress") order.attachments.push({ name: "FOREIGN", reference: "work-evidence:FOREIGN", purpose: "completion", uploaded_by: "hk", uploaded_at: now, sha256: "foreign", byte_length: 100 })
      return order
    }) }
}
function fail(route, message, status = 409) {
  return route.fulfill({ status, contentType: "application/json", body: JSON.stringify({ _server_messages: JSON.stringify([JSON.stringify({ message })]) }) })
}
async function api(route) {
  const request = route.request(), method = request.url().split("/api/method/")[1], params = request.postDataJSON() || {}
  calls.push({ method, params, actor })
  assert.ok(method.startsWith("kamra.apartment_work_orders."), `Forbidden API ${method}`)
  const action = method.split(".").at(-1)
  const fulfill = message => route.fulfill({ contentType: "application/json", body: JSON.stringify({ message }) })
  if (action === "list_orders") return fulfill(queue(params))
  if (action === "list_my_orders") return fulfill(queue(params, true))
  if (action === "create_order") {
    if (!office()) return fail(route, "Synthetic operations approval revoked.", 403)
    assert.equal(params.lease, "L1")
    assert.ok(params.idempotency_key.length > 20)
    if (!keys.has(params.idempotency_key)) {
      const order = { name: `W${orders.length + 1}`, lease: "L1", property: "P1", ...params, room: params.room || "101", room_number: params.room || "101",
        status: "PendingApproval", requested_by: "front", requested_at: now, assigned_to: "", work_note: "", evidence: "", history: [], attachments: [] }
      event(order, "request", order.description); orders.push(order); keys.set(params.idempotency_key, order.name)
    }
    return fulfill(queue({ lease: "L1" }))
  }
  const order = orders.find(order => order.name === params.order)
  assert.ok(order, "Unknown synthetic work order")
  if (!visible(order)) return fail(route, "Synthetic work order is not assigned to this staff member.", 403)
  if (action === "evidence_image") {
    const photo = photos.get(params.evidence)
    if (!photo || photo.order !== order.name) return fail(route, "Synthetic evidence belongs to another work order.", 403)
    return fulfill({ name: params.evidence, data_url: "data:image/jpeg;base64," + jpeg })
  }
  if (["approve_order", "assign_order", "inspect_order"].includes(action) && !office()) return fail(route, "Synthetic operations approval revoked.", 403)
  if (action === "approve_order") {
    assert.equal(order.status, "PendingApproval")
    order.status = params.decision === "approve" ? "Approved" : "Rejected"
    order.approval_reason = params.reason; event(order, params.decision, params.reason)
  } else if (action === "assign_order") {
    assert.ok(["Approved", "Assigned", "InProgress"].includes(order.status), "Approval cannot be bypassed")
    order.status = "Assigned"; order.assigned_to = params.assignee; event(order, "assign")
  } else if (action === "upload_evidence") {
    assert.equal(order.status, "InProgress"); assert.equal(order.assigned_to, user())
    assert.match(params.data, /^data:image\/png;base64,/)
    assert.ok(Buffer.from(params.data.split(",")[1], "base64").length <= 1024 * 1024)
    assert.ok(params.idempotency_key.length > 20)
    let meta = [...photos.values()].find(row => row.key === params.idempotency_key)?.meta
    if (!meta) {
      meta = { name: `E${photos.size + 1}`, reference: `work-evidence:E${photos.size + 1}`, purpose: "completion", uploaded_by: user(), uploaded_at: now,
        sha256: createHash("sha256").update(Buffer.from(jpeg, "base64")).digest("hex"), byte_length: Buffer.from(jpeg, "base64").length }
      photos.set(meta.name, { key: params.idempotency_key, order: order.name, meta }); order.attachments.push(meta); event(order, "evidence_upload")
    }
    return fulfill(meta)
  } else if (action === "update_order") {
    assert.equal(order.assigned_to, user(), "Only assigned workers can update")
    if (params.status === "InProgress") assert.equal(order.status, "Assigned")
    else {
      assert.equal(order.status, "InProgress"); assert.ok(params.evidence)
      const evidence = photos.get(params.evidence.replace("work-evidence:", ""))
      if (!evidence || evidence.order !== order.name) return fail(route, "Synthetic completion photo belongs to another work order.")
    }
    order.status = params.status; order.work_note = params.note; order.evidence = params.evidence; event(order, "work", params.note)
  } else if (action === "inspect_order") {
    assert.equal(order.status, "ReadyForInspection"); assert.ok(order.evidence)
    order.status = params.decision === "close" ? "Closed" : "Assigned"; order.inspection_note = params.note; event(order, "inspect", params.note)
  } else throw new Error(`Unexpected mutation ${method}`)
  return fulfill(queue({ lease: "L1" }))
}
const harness = `<!doctype html><html><head><meta charset="utf-8"></head><body><div id="root"></div><script type="module">
import RefreshRuntime from '/@react-refresh';RefreshRuntime.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>type=>type;window.__vite_plugin_react_preamble_installed__=true;
import React from '/node_modules/.vite/deps/react.js';import ReactDOM from '/node_modules/.vite/deps/react-dom_client.js';
const {default:WorkOrders}=await import('/src/components/ApartmentWorkOrders.tsx');localStorage.setItem('kamra-lang','en');
const root=ReactDOM.createRoot(document.getElementById('root'));let revision=0,activeLease,rooms=[{room:'101',room_number:'101'},{room:'102',room_number:'102'}];
const paint=()=>root.render(React.createElement(React.StrictMode,null,React.createElement(WorkOrders,{key:revision,lease:activeLease,property:'P1',rooms})));
window.renderWorkQueue=(lease)=>{activeLease=lease;revision++;paint()};window.setWorkRooms=(value)=>{rooms=value;paint()};
window.renderWorkQueue('L1');</script></body></html>`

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
  await context.route("**/*", async route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin) { forbidden.push(url.href); return route.abort() }
    if (url.pathname === "/__apartment_work_test__") return route.fulfill({ contentType: "text/html", body: harness })
    if (url.pathname.startsWith("/api/")) {
      try { return await api(route) } catch (error) { handlerErrors.push(error.message); return fail(route, error.message, 500) }
    }
    if (url.pathname.startsWith("/socket.io")) return route.abort()
    return route.continue()
  })
  page = await context.newPage()
  page.on("pageerror", error => pageErrors.push(error.message))
  await page.goto(`${origin}/__apartment_work_test__`)
  const region = page.getByRole("region", { name: "Apartment work orders" })
  await region.getByLabel("Title", { exact: true }).fill("Synthetic cleaning")
  await region.getByLabel("Work type", { exact: true }).selectOption("cleaning")
  await region.getByLabel("Queue priority", { exact: true }).selectOption("urgent")
  await region.getByLabel("Description", { exact: true }).fill("Clean the synthetic unit after move-out")
  await region.getByRole("button", { name: "Submit for office approval" }).click()
  const card = region.locator("article").filter({ hasText: "Synthetic cleaning" })
  await card.getByText("Pending office approval", { exact: true }).waitFor()
  assert.equal(await card.getByRole("button", { name: "Assign staff", exact: true }).count(), 0)
  assert.equal(orders[0].status, "PendingApproval")
  await card.getByLabel("Approval / rejection reason", { exact: true }).fill("Office reviewed the urgent cleaning request")
  await card.getByRole("button", { name: "Approve work", exact: true }).click()
  await card.getByText("Approved", { exact: true }).waitFor()
  await card.getByLabel("Assign staff", { exact: true }).selectOption("hk")
  await card.getByRole("button", { name: "Assign staff", exact: true }).click()
  await card.getByText("Assigned", { exact: true }).waitFor()
  assert.equal(await card.getByRole("button", { name: "Start work" }).count(), 0)

  actor = "other"; await page.evaluate(() => window.renderWorkQueue())
  await region.getByText("No work orders in this queue.", { exact: true }).waitFor()
  assert.equal(await region.locator("article").count(), 0)
  actor = "worker"; await page.evaluate(() => window.renderWorkQueue())
  await card.getByRole("button", { name: "Start work" }).waitFor()
  assert.equal(await region.getByLabel("Title", { exact: true }).count(), 0)
  assert.equal(await card.getByRole("button", { name: "Approve work" }).count(), 0)
  await card.getByLabel("Work note", { exact: true }).fill("Cleaning started")
  await card.getByRole("button", { name: "Start work" }).click()
  await card.getByText("In progress", { exact: true }).waitFor()
  await card.getByLabel("Work note", { exact: true }).fill("Cleaning complete; synthetic proof attached")
  assert.ok(await card.getByRole("button", { name: "Submit for inspection", exact: true }).isDisabled())
  assert.equal(calls.filter(row => row.method.endsWith(".evidence_image")).length, 0)
  await card.getByLabel("Attach completion photo", { exact: true }).setInputFiles({ name: "synthetic.png", mimeType: "image/png", buffer: png })
  await card.getByRole("button", { name: "Upload private photo" }).click()
  await card.getByRole("button", { name: "View private photo" }).waitFor()
  await page.waitForFunction(() => [...document.querySelectorAll("input")].some(element => element.value === "work-evidence:E1"))
  assert.equal(calls.filter(row => row.method.endsWith(".evidence_image")).length, 0)
  await card.getByRole("button", { name: "View private photo" }).click()
  await card.getByRole("img", { name: "Private work order evidence" }).waitFor()
  await page.waitForFunction(() => [...document.querySelectorAll("img")].some(image => image.naturalWidth === 2))
  await card.getByRole("button", { name: "Hide photo" }).click()
  assert.equal(calls.filter(row => row.method.endsWith(".evidence_image")).length, 1)

  injectForeign = true; await region.getByRole("button", { name: "Refresh", exact: true }).click()
  await page.waitForFunction(() => [...document.querySelectorAll("button")].filter(button => button.textContent === "View private photo").length === 2)
  await card.getByRole("button", { name: "View private photo" }).last().click()
  await card.getByText("Synthetic evidence belongs to another work order.", { exact: true }).waitFor()
  assert.equal(await card.getByRole("img").count(), 0)
  assert.equal(await card.getByLabel("Work note", { exact: true }).inputValue(), "Cleaning complete; synthetic proof attached")
  await card.getByRole("button", { name: "Submit for inspection", exact: true }).click()
  await region.getByText("Synthetic completion photo belongs to another work order.", { exact: true }).waitFor()
  assert.equal(orders[0].status, "InProgress")
  assert.equal(await card.getByLabel("Work note", { exact: true }).inputValue(), "Cleaning complete; synthetic proof attached")
  assert.ok(await card.getByRole("button", { name: "Submit for inspection", exact: true }).isDisabled())
  injectForeign = false; await region.getByRole("button", { name: "Refresh", exact: true }).click()
  await page.waitForFunction(() => [...document.querySelectorAll("input")].some(element => element.value === "work-evidence:E1"))
  await card.getByRole("button", { name: "Submit for inspection", exact: true }).click()
  await card.getByText("Ready for inspection", { exact: true }).waitFor()
  assert.equal(await card.getByRole("button", { name: "Inspection passed · close work" }).count(), 0)

  actor = "front"; await page.evaluate(() => window.renderWorkQueue("L1"))
  await card.getByLabel("Inspection note", { exact: true }).fill("Office inspected the completed synthetic room")
  await card.getByRole("button", { name: "Inspection passed · close work" }).click()
  await card.getByText("Inspected and closed", { exact: true }).waitFor()
  assert.equal(orders[0].status, "Closed")
  assert.equal(orders[0].evidence, "work-evidence:E1")

  await region.getByLabel("Title", { exact: true }).fill("Synthetic revoked request")
  await region.getByLabel("Unit for this work request", { exact: true }).selectOption("102")
  await page.evaluate(() => window.setWorkRooms([{ room: "101", room_number: "101" }]))
  await page.waitForFunction(() => document.querySelector('select[aria-label="Unit for this work request"]')?.value === "")
  assert.equal(await region.getByLabel("Title", { exact: true }).inputValue(), "Synthetic revoked request")
  await page.evaluate(() => window.setWorkRooms([{ room: "101", room_number: "101" }, { room: "102", room_number: "102" }]))
  await region.getByLabel("Unit for this work request", { exact: true }).selectOption("102")
  await region.getByLabel("Description", { exact: true }).fill("A second request for permission revocation coverage")
  await region.getByRole("button", { name: "Submit for office approval" }).click()
  const pending = region.locator("article").filter({ hasText: "Synthetic revoked request" })
  await pending.getByRole("heading", { name: "102 · Synthetic revoked request", exact: true }).waitFor()
  await pending.getByLabel("Approval / rejection reason", { exact: true }).fill("Preserve this review note")
  actor = "revoked"
  await pending.getByRole("button", { name: "Approve work", exact: true }).click()
  await region.getByText("Synthetic operations approval revoked.", { exact: true }).waitFor()
  assert.equal(orders[1].status, "PendingApproval")
  assert.equal(await pending.getByLabel("Approval / rejection reason", { exact: true }).inputValue(), "Preserve this review note")
  assert.ok(await pending.getByRole("button", { name: "Approve work", exact: true }).isDisabled())
  await region.getByRole("button", { name: "Refresh", exact: true }).click()
  await page.waitForFunction(() => ![...document.querySelectorAll("button")].some(button => button.textContent === "Approve work"))
  assert.equal(await region.getByRole("button", { name: "Approve work", exact: true }).count(), 0)
  assert.ok(calls.filter(row => row.actor === "worker").every(row => !row.method.endsWith(".list_orders")))
  assert.ok(calls.every(row => row.method.startsWith("kamra.apartment_work_orders.")))
  assert.deepEqual(forbidden, []); assert.deepEqual(pageErrors, []); assert.deepEqual(handlerErrors, [])
  console.log("apartment-work-browser-check: actual UI approval/assignment/worker progress, urgent approval gate, synthetic private photo upload + lazy view, foreign evidence failure preserves form, office inspection, worker-only API scope and live approval revocation passed (all APIs mocked)")
} catch (error) {
  console.error("Synthetic UI failure:", await page?.locator("body").innerText().catch(() => "page unavailable"))
  console.error("Recent mocked calls:", JSON.stringify(calls.slice(-8).map(({ method, actor, params }) => ({ method, actor, order: params.order, status: params.status, evidence: params.evidence }))))
  throw error
} finally {
  await browser?.close()
  vite.kill("SIGTERM")
}
