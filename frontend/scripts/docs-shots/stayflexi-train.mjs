// Docs images for the Stayflexi release train (Dec 2026): housekeeping bulk
// actions, payment link amount and void, the guest's check-in link, enquiry
// holds, tax exempt, guest messages, POS bill to company, rate calendar
// tabs, tape chart views and waiting list, pickup and booking window, OTA
// markup, folio tabs and credit add-ons, cancel/no-show fee choices,
// cleaning checklists, guest QR ordering, derived room types, early-bird,
// the rate sheet, and copying a role. Run billing-setup.mjs once first (it
// opens the till and sets the PIN). Set ONLY=name1,name2 for a subset.
// Run it on a throwaway site: it changes sample data (Deluxe follows
// Standard +20%, a payment gateway row with placeholder keys, a tax-exempt
// stay, a role without guest contact and a user who has it).
import { execFileSync } from "node:child_process"
import fs from "node:fs"
import os from "node:os"
import path from "node:path"
import { api, BASE, done, open, PROPERTY, session, shot } from "./lib.mjs"

const ONLY = (process.env.ONLY || "").split(",").filter(Boolean)
const want = (n) => !ONLY.length || ONLY.includes(n)
const room = (n) => `${PROPERTY}-${n}`
const PHONE = { width: 390, height: 844 }

const ctx = await session()
const page = await ctx.newPage()
const L = (doctype, fields, filters = {}, extra = {}) =>
  api(ctx, "frappe.client.get_list", { doctype, fields, filters, limit_page_length: 100, ...extra })
const folioOf = async (guest) =>
  (await L("Folio", ["name"], { property: PROPERTY, guest_name: guest, folio_type: "Guest", status: "Open" }))[0]?.name
const iso = (days) => {
  const d = new Date(Date.now() + days * 86400000)
  return d.toISOString().slice(0, 10)
}
/** Clip around an element with some padding (page coordinates). */
async function around(loc, pad = 10, extra = {}) {
  await loc.scrollIntoViewIfNeeded()
  const b = await loc.boundingBox()
  return {
    x: Math.max(0, b.x - pad), y: Math.max(0, b.y - pad),
    width: b.width + 2 * pad + (extra.w || 0), height: b.height + 2 * pad + (extra.h || 0),
  }
}
const card = (loc) => loc.locator("xpath=ancestor::div[contains(@class,'rounded')][1]")

const priya = await folioOf("Priya Nair")
const rohan = await folioOf("Rohan Mehta")

// --- 1. Housekeeping Board: select rooms, the bulk bar ------------------------
if (want("hk-bulk")) {
  await open(page, "/housekeeping-board", 2500)
  await page.getByRole("button", { name: "Select rooms" }).first().click()
  await page.waitForTimeout(400)
  for (const n of ["104", "105", "106"]) await page.getByRole("button", { name: new RegExp(`^${n}`) }).first().click()
  await page.waitForTimeout(500)
  await shot(page, "housekeeping/bulk-select", { clip: { x: 248, y: 60, width: 1176, height: 560 } })
}

// --- 2. Payment link amount box; void a payment --------------------------------
if (want("payment-link")) {
  await open(page, `/billing/${priya}`, 3000)
  await page.getByRole("button", { name: "Payment link" }).click()
  await page.getByLabel("Amount", { exact: true }).fill("500")
  await page.waitForTimeout(300)
  await shot(page, "billing/payment-link-amount", { clip: { x: 236, y: 72, width: 1192, height: 112 } })
}
if (want("void-payment")) {
  await open(page, `/billing/${priya}`, 3000)
  // the void link sits in the payments list, next to the amount
  await page.locator("li").filter({ hasText: "Cash" }).getByRole("button", { name: "Void", exact: true }).first().click()
  await page.getByPlaceholder("Why it was posted in error (required)").fill("Typed twice - same cash payment")
  await page.waitForTimeout(500)
  const head = await around(page.getByText("Payments", { exact: true }).last(), 0)
  const b = await around(page.getByRole("button", { name: "Void payment" }), 0)
  await shot(page, "billing/void-payment", { clip: { x: 252, y: head.y - 14, width: 1160, height: b.y + b.height + 50 - head.y } })
}

// --- 3. The guest's check-in link: bill, Pay online, add-ons, requests -------
if (want("guest-link")) {
  // a gateway row so Pay online shows (placeholder keys; nothing is charged)
  if (!(await L("Payment Gateway Settings", ["name"], { property: PROPERTY })).length)
    await api(ctx, "frappe.client.insert", { doc: {
      doctype: "Payment Gateway Settings", property: PROPERTY, gateway: "Razorpay", enabled: 1, test_mode: 1,
      key_id: "rzp_test_docs", key_secret: "docs", webhook_secret: "docs",
    } })
  const [res] = await L("Reservation", ["name", "precheckin_token"], { property: PROPERTY, guest_name: "Aarav Sharma", status: "Checked In" })
  let token = res.precheckin_token
  if (!token) {
    token = "docsguestlink" + Math.random().toString(36).slice(2, 12)
    await api(ctx, "frappe.client.set_value", { doctype: "Reservation", name: res.name, fieldname: "precheckin_token", value: token })
  }
  const aarav = await folioOf("Aarav Sharma")
  const [fo] = await L("Folio", ["balance"], { name: aarav })
  if (!(fo.balance > 0))
    await api(ctx, "kamra.api.add_folio_charge", { folio: aarav, charge_type: "Food & Beverage", description: "Room service - dinner", amount: 1400, gst_rate: 5 })
  const phone = await session({ viewport: PHONE })
  const p = await phone.newPage()
  await open(p, `/checkin/${token}`, 3000)
  const bill = p.getByText("Your bill", { exact: true }).first()
  // ponytail: show the first three add-ons only, so the card fits one image
  await p.locator("section ul.divide-y").first().evaluate((ul) =>
    [...ul.children].forEach((li, i) => { if (i >= 3) li.style.display = "none" }))
  await p.waitForTimeout(300)
  await shot(p, "front-desk/guest-link-self-service", { locator: bill.locator("xpath=ancestor::section[1]/..") })
  await phone.close()
}

/** Open a reservation's drawer from the Reservations list. */
async function openDrawer(ref) {
  await open(page, "/reservations", 2500)
  await page.getByPlaceholder("Search…").fill(ref)
  await page.waitForTimeout(1500)
  await page.locator("tr").filter({ hasText: ref }).first().click()
  await page.waitForTimeout(2500)
}

// --- 4 + 9. Tape chart: empty-cell menu, enquiry hold, waiting list, free rooms ---
/** The centre of a tape cell: room row `n`, `day` columns after the first. */
async function cell(p, n, day) {
  const row = await p.getByText(n, { exact: true }).first().boundingBox()
  const first = await p.locator("text=/^(Mon|Tue|Wed|Thu|Fri|Sat|Sun) \\d+$/").nth(day).boundingBox()
  return { x: first.x + first.width / 2, y: row.y + row.height / 2 }
}
if (want("tape-hold")) {
  // release the holds an earlier run left, so the flow starts clean
  for (const h of await L("Reservation", ["name"], { property: PROPERTY, guest_name: "Tara Fernandes", status: "Held" }))
    await api(ctx, "kamra.api.cancel_reservation", { reservation: h.name, reason: "Other", note: "Docs re-run" })
  await open(page, "/tape", 3000)
  const c = await cell(page, "204", 3)
  await page.mouse.click(c.x, c.y)
  await page.waitForTimeout(600)
  await shot(page, "reservations/tape-cell-menu", { clip: { x: c.x - 260, y: c.y - 120, width: 560, height: 300 } })
  {
    await page.getByRole("menuitem", { name: "New booking" }).click()
    const dlg = page.getByRole("dialog", { name: "New booking" })
    await dlg.waitFor()
    await page.waitForTimeout(800)
    await dlg.getByPlaceholder("Type to find or create").fill("Tara Fernandes")
    await page.waitForTimeout(1500)
    // a re-run finds the profile made last time: pick it, which closes the list
    const known = dlg.locator("li button").filter({ hasText: "Tara Fernandes" }).first()
    if (await known.isVisible().catch(() => false)) await known.click()
    await dlg.locator("input[type=tel]").first().fill("9810011051")
    await dlg.locator("label").filter({ hasText: "Nights" }).locator("input").fill("2")
    await page.waitForTimeout(2200)
    const hold = dlg.getByRole("button", { name: "Hold as enquiry" })
    await hold.scrollIntoViewIfNeeded()
    await page.waitForTimeout(400)
    await shot(page, "reservations/hold-as-enquiry", { clip: { x: 480, y: 0, width: 960, height: 900 } })
    await hold.click()
    await page.waitForTimeout(2500)
  }
  const [r] = await L("Reservation", ["name"], { property: PROPERTY, guest_name: "Tara Fernandes", status: "Held" })
  await openDrawer(r.name)
  // the reservation page shows the countdown with Confirm booking / Release hold
  const panel = page.getByRole("button", { name: "Release hold" }).locator("xpath=ancestor::div[contains(@class,'rounded')][1]")
  if (await panel.count()) await shot(page, "reservations/held-stay", { locator: panel.first() })
  else console.log("held-stay: open", r.name, "by hand to find the panel")
  await open(page, "/tape", 3000)
  const h = await cell(page, "204", 0)
  await shot(page, "reservations/tape-hold-bar", { clip: { x: 248, y: h.y - 110, width: 1168, height: 200 } })
}
if (want("tape-waiting")) {
  await open(page, "/tape", 3000)
  await page.getByRole("button", { name: /^Waiting for a room/ }).click()
  await page.waitForTimeout(1500)
  await shot(page, "reservations/tape-waiting")
}
if (want("tape-free-rooms")) {
  await open(page, "/tape", 3000)
  // drag Meera Pillai (203) onto 201, which Priya Nair has: the picker offers free rooms
  const bar = await page.getByText("Meera Pillai").first().boundingBox()
  const to = await page.getByText("201", { exact: true }).first().boundingBox()
  await page.mouse.move(bar.x + 20, bar.y + bar.height / 2)
  await page.mouse.down()
  for (let i = 1; i <= 10; i++) await page.mouse.move(bar.x + 20, bar.y + bar.height / 2 + (to.y - bar.y) * i / 10)
  await page.mouse.up()
  await page.waitForTimeout(1500)
  const free = page.getByText("Free instead:")
  await free.waitFor({ timeout: 8000 })
  await shot(page, "reservations/free-rooms", { locator: page.getByText("Change room", { exact: true }).locator("xpath=ancestor::div[contains(@class,'rounded')][1]") })
  await page.keyboard.press("Escape")
}

// --- 13. Today tiles; no-show and cancel fee choices; check-in while the audit is overdue ---
if (want("today-tiles")) {
  await open(page, "/", 3000)
  const t = await page.getByText("New bookings", { exact: true }).first().boundingBox()
  await shot(page, "front-desk/today-booking-tiles", { clip: { x: 240, y: t.y - 30, width: 1184, height: 128 } })
}
if (want("no-show")) {
  await open(page, "/", 3000)
  await page.getByRole("button", { name: "No-show" }).first().click()
  await page.waitForTimeout(1500)
  await page.getByText("Void all remaining nights").first().waitFor()
  await shot(page, "night-audit/no-show-choices", { locator: page.getByRole("dialog").last().locator("> div").last() })
  await page.keyboard.press("Escape")
}
if (want("cancel-fee")) {
  const [r] = await L("Reservation", ["name"], { property: PROPERTY, guest_name: "Arjun Singh", status: "Confirmed" })
  await openDrawer(r.name)
  await page.getByRole("button", { name: "Cancel this stay…" }).click()
  await page.waitForTimeout(1200)
  const panel = page.getByRole("button", { name: "Confirm cancellation" }).locator("xpath=ancestor::div[contains(@class,'space-y-3')][1]")
  await shot(page, "reservations/cancel-fee-choice", { clip: await around(panel, 16) })
}
if (want("audit-block")) {
  // the business date two days back makes the audit overdue; put back after
  const [prop] = await L("Property", ["business_date"], { name: PROPERTY })
  await api(ctx, "frappe.client.set_value", { doctype: "Property", name: PROPERTY, fieldname: "business_date", value: iso(-2) })
  try {
    await open(page, "/", 3000)
    await page.getByRole("button", { name: "Check in", exact: true }).nth(1).click()
    await page.waitForTimeout(2000)
    const skip = page.getByRole("button", { name: "Skip to check-in" })
    if (await skip.isVisible().catch(() => false)) { await skip.click(); await page.waitForTimeout(1500) }
    const msg = page.getByText(/has not run\. Check-in is blocked/).first()
    await msg.waitFor({ timeout: 10000 })
    const box = msg.locator("xpath=ancestor::div[contains(@class,'rounded')][1]")
    await shot(page, "night-audit/check-in-blocked", { clip: await around(box, 14) })
    await page.keyboard.press("Escape")
  } finally {
    await api(ctx, "frappe.client.set_value", { doctype: "Property", name: PROPERTY, fieldname: "business_date", value: prop.business_date || iso(0) })
  }
}

// --- 6. Settings → Front Desk → Guest messages -------------------------------
if (want("guest-messages")) {
  await open(page, "/settings/front-desk", 2500)
  const h = page.getByText("Guest messages", { exact: true }).last()
  await h.scrollIntoViewIfNeeded()
  await page.evaluate(() => window.scrollBy(0, -20))
  await page.waitForTimeout(300)
  const b = await h.boundingBox()
  await shot(page, "front-desk/guest-messages-settings", { clip: { x: b.x - 24, y: b.y - 16, width: 1440 - b.x, height: 900 - b.y + 16 } })
}

// --- 16. Copy a role; a guest's contact masked for a role without it -----------
const NO_CONTACT = "Front Desk (no guest contact)"
if (want("copy-role")) {
  await open(page, "/settings/staff", 2500)
  await page.getByRole("button", { name: "Copy a role" }).click()
  await page.waitForTimeout(800)
  const drawer = page.getByRole("dialog").last()
  await drawer.locator("select").first().selectOption("Front Desk")
  await drawer.getByPlaceholder("e.g. Front Desk (no guest contact)").fill(NO_CONTACT + " ")
  await drawer.getByRole("checkbox").first().uncheck()
  await page.waitForTimeout(300)
  await shot(page, "settings/copy-role", { clip: { x: 992, y: 0, width: 448, height: 380 } })
}
if (want("masked-contact")) {
  if (!(await L("Role", ["name"], { name: NO_CONTACT })).length)
    await api(ctx, "kamra.staff.clone_role", { property: PROPERTY, source: "Front Desk", role_name: NO_CONTACT, view_contact: 0 })
  const user = "desk.trainee@kamra.localhost", pwd = "DocsTrainee1!"
  if (!(await L("User", ["name"], { name: user })).length)
    await api(ctx, "frappe.client.insert", { doc: {
      doctype: "User", email: user, first_name: "Desk", last_name: "Trainee", send_welcome_email: 0,
      user_type: "System User", new_password: pwd, roles: [{ role: NO_CONTACT }],
    } })
  const g = (await L("Guest", ["name"], { full_name: "Rohan Mehta" }))[0].name
  const tctx = await session()
  await tctx.request.post(`${BASE}/api/method/logout`)
  const r = await tctx.request.post(`${BASE}/api/method/login`, { form: { usr: user, pwd } })
  if (!r.ok()) throw new Error(`trainee login ${r.status()}`)
  const p = await tctx.newPage()
  await open(p, `/guests/${g}`, 3000)
  const head = p.getByText("Rohan Mehta", { exact: true }).first().locator("xpath=ancestor::div[contains(@class,'rounded')][1]")
  await shot(p, "settings/masked-contact", { locator: head })
  await tctx.close()
}

// --- 8 + 15. Rate calendar: Occupancy and Restrictions tabs, Excel bar, import preview ---
/** Click one Rate calendar cell: room type row `rt`, `day` nights after the first. */
async function rcCell(rt, day) {
  // a derived room type has "Follows STD +20%" under its name
  await page.locator("tbody tr", { hasText: rt }).first().locator("td,th").nth(2 + day).click()
  await page.waitForTimeout(1200)
}
const rcPanel = () => page.getByRole("button", { name: "Restrictions", exact: true })
  .locator("xpath=ancestor::div[contains(@class,'rounded-xl')][1]")
/** The number box under a label in the Rate calendar panel. */
const rcBox = (label) => rcPanel().locator("label, div").filter({ hasText: new RegExp(`^${label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`) }).locator("input").first()
if (want("rate-occupancy")) {
  await open(page, "/rate-calendar", 3000)
  await rcCell("Deluxe", 2)
  await page.getByRole("button", { name: "Occupancy", exact: true }).click()
  await page.waitForTimeout(500)
  await rcBox("One guest").fill("3600").catch(() => {})
  await rcBox("Each extra adult").fill("1200").catch(() => {})
  await page.waitForTimeout(300)
  await shot(page, "revenue/rate-calendar-occupancy", { clip: { ...(await around(rcPanel(), 0)), width: 720 } })
}
if (want("rate-restrictions")) {
  await open(page, "/rate-calendar", 3000)
  await rcCell("Deluxe", 5)
  await page.getByRole("button", { name: "Restrictions", exact: true }).click()
  await page.waitForTimeout(500)
  await rcBox("Cut-off (hours)").fill("24").catch(() => {})
  await rcBox("Max advance (days)").fill("180").catch(() => {})
  await page.waitForTimeout(300)
  await shot(page, "revenue/rate-calendar-restrictions", { clip: { ...(await around(rcPanel(), 0)), width: 720 } })
}
if (want("rate-sheet")) {
  await open(page, "/rate-calendar", 3000)
  // export, change two prices and a minimum stay in the file, import: the preview
  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Export to Excel" }).click()])
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "kamra-sheet-"))
  const file = path.join(dir, "rate-sheet.xlsx")
  await dl.saveAs(file)
  execFileSync("python3", ["-c", `
import openpyxl, sys
wb = openpyxl.load_workbook(sys.argv[1]); ws = wb.active
head = [c.value for c in ws[1]]
pi, mi = head.index("Price"), head.index("Min nights")
for r, (price, mn) in {3: (4600, None), 4: (4600, None), 5: (None, 2)}.items():
    if price: ws.cell(r, pi + 1, price)
    if mn: ws.cell(r, mi + 1, mn)
wb.save(sys.argv[1])`, file])
  await page.locator("input[type=file]").setInputFiles(file)
  await page.waitForTimeout(2500)
  const apply = page.getByRole("button", { name: "Apply" })
  await apply.waitFor({ timeout: 10000 })
  await shot(page, "revenue/rate-sheet-preview", { locator: apply.locator("xpath=ancestor::div[contains(@class,'rounded')][1]") })
  fs.rmSync(dir, { recursive: true, force: true })
}

// --- 15. Room type follows another; early-bird screen. 11. rooms kept for direct sales ---
async function openRow(text) {
  await page.getByRole("cell", { name: text, exact: true }).first().click()
  await page.waitForTimeout(1200)
}
const sheet = () => page.getByRole("dialog").last()
if (want("room-type")) {
  await api(ctx, "frappe.client.set_value", { doctype: "Room Type", name: `${PROPERTY}-DLX`, fieldname: {
    parent_room_type: `${PROPERTY}-STD`, derived_adjustment_type: "Percent", derived_adjustment_value: 20, channel_hold_back: 2,
  } })
  await open(page, "/room-types", 2500)
  await openRow("Deluxe")
  const follows = sheet().getByText("Price follows room type", { exact: true }).first()
  const a = await around(follows, 0)
  const b = await around(sheet().getByText(/^Difference \(10 = more/).first(), 0)
  await shot(page, "revenue/room-type-follows", { clip: { x: 480, y: a.y - 16, width: 960, height: b.y - a.y + 84 } })
  const keep = sheet().getByText("Rooms kept for direct sales", { exact: true }).first()
  const k = await around(keep, 0)
  await shot(page, "channel-manager/room-type-direct-sales", { clip: { x: 946, y: k.y - 16, width: 494, height: 120 } })
  await page.keyboard.press("Escape")
}
if (want("early-bird")) {
  const have = await L("Booking Window Discount", ["name"], { property: PROPERTY })
  if (!have.length) {
    await api(ctx, "frappe.client.insert", { doc: { doctype: "Booking Window Discount", property: PROPERTY, rule: "Early bird", days: 30, discount_type: "Percent", value: 10 } })
    await api(ctx, "frappe.client.insert", { doc: { doctype: "Booking Window Discount", property: PROPERTY, rule: "Last minute", days: 3, discount_type: "Amount", value: 500, room_type: `${PROPERTY}-STE` } })
  }
  await open(page, "/booking-window", 2500)
  await shot(page, "revenue/early-bird", { clip: { x: 236, y: 75, width: 1192, height: 290 } })
}

// --- 11. OTA room mapping: channel markup and most rooms for sale -------------
if (want("ota-markup")) {
  let [conn] = await L("Channel Manager Connection", ["name"], { property: PROPERTY })
  if (!conn) conn = await api(ctx, "frappe.client.insert", { doc: { doctype: "Channel Manager Connection", property: PROPERTY, provider: "Channex" } })
  if (!(await L("Channel Room Mapping", ["name"], { room_type: `${PROPERTY}-DLX` })).length)
    await api(ctx, "frappe.client.insert", { doc: {
      doctype: "Channel Room Mapping", connection: conn.name, room_type: `${PROPERTY}-DLX`,
      external_room_id: "(Channex room_type_id)", external_rate_id: "(Channex rate_plan_id)",
      markup_type: "Percent", markup_value: 15, max_rooms: 3,
    } })
  await open(page, "/ota-mappings", 2500)
  await page.getByRole("cell", { name: "(Channex room_type_id)" }).first().click()
  await page.waitForTimeout(1200)
  const m = await around(sheet().getByText("Channel markup", { exact: true }).first(), 0)
  await shot(page, "channel-manager/room-mapping-markup", { clip: { x: 480, y: m.y - 16, width: 960, height: 200 } })
}

// --- 10. Pickup and Booking window; tier simulator; Group performance --------
if (want("pickup")) {
  await open(page, "/revenue-reports", 4000)
  for (const [title, name] of [["Pickup", "reports/pickup"], ["Booking window", "reports/booking-window"]]) {
    const t = page.getByText(title, { exact: true }).first()
    await shot(page, name, { locator: t.locator("xpath=ancestor::div[contains(@class,'rounded-xl')][1]") })
  }
}
if (want("tier-sim")) {
  await open(page, "/settings/revenue", 3000)
  const t = page.getByText("Try the tiers", { exact: true })
  await t.scrollIntoViewIfNeeded()
  await page.getByRole("button", { name: "Show prices" }).click()
  await page.waitForTimeout(2500)
  await shot(page, "revenue/tier-simulator", { clip: await around(t.locator("xpath=.."), 14) })
}
if (want("group-kpis")) {
  await open(page, "/dashboard", 3000)
  await page.getByRole("button", { name: "All properties" }).click()
  await page.waitForTimeout(3000)
  const t = page.getByText("Group performance", { exact: true }).first()
  await t.scrollIntoViewIfNeeded()
  await page.waitForTimeout(800)
  await shot(page, "reports/group-performance", { locator: t.locator("xpath=ancestor::div[contains(@class,'rounded-xl')][1]") })
}

// --- 7 + 14. POS: bill to a company; guest QR ordering -----------------------
const TERRACE = `${PROPERTY}-The Terrace Restaurant`
const menuItem = async (name) => (await L("Menu Item", ["name"], { outlet: TERRACE, item_name: name }))[0]?.name
  || (await L("Menu Item", ["name"], { outlet: TERRACE, available: 1 }))[0].name
const pickOutlet = async (p, label) => {
  const sel = p.locator("select").filter({ hasText: label }).first()
  for (let i = 0; i < 6; i++) {
    await sel.selectOption({ label })
    await p.waitForTimeout(1500)
    if (await sel.evaluate((el) => el.options[el.selectedIndex]?.text) === label) return
  }
}
if (want("pos-company")) {
  let [co] = await L("Corporate Account", ["name"], { company_name: "Northwind Analytics" })
  if (!co) co = await api(ctx, "frappe.client.insert", { doc: { doctype: "Corporate Account", company_name: "Northwind Analytics", contact_name: "Accounts desk" } })
  if (!(await L("City Ledger Account", ["name"], { company: co.name, property: PROPERTY })).length)
    await api(ctx, "kamra.receivables.save_ar_account", { property: PROPERTY, company: co.name, account_number: "NW-001", credit_limit: 200000 })
  const open_ = await api(ctx, "kamra.pos.open_orders", { outlet: TERRACE })
  if (!open_.some((o) => o.table_no === "T7"))
    await api(ctx, "kamra.pos.send_order", { outlet: TERRACE, table_no: "T7", guests: 4,
      items: JSON.stringify([{ menu_item: await menuItem("Paneer Tikka"), qty: 2 }, { menu_item: await menuItem("Butter Chicken"), qty: 2 }]) })
  await open(page, "/pos", 2500)
  await pickOutlet(page, "The Terrace Restaurant")
  await page.getByText("Table T7", { exact: false }).first().click()
  await page.waitForTimeout(1500)
  await page.getByRole("button", { name: "Back to till" }).click().catch(() => {})
  await page.waitForTimeout(1200)
  await page.keyboard.press("F4")
  await page.waitForTimeout(1500)
  const head = page.getByText("Bill to a company", { exact: true }).first()
  await head.scrollIntoViewIfNeeded()
  const sel = head.locator("xpath=ancestor::div[1]/following::select[1]")
  await sel.selectOption({ index: 1 }).catch(() => {})
  await page.waitForTimeout(500)
  await shot(page, "fnb/settle-bill-to-company", { locator: page.getByRole("dialog").last().locator("> div").last() })
  await page.keyboard.press("Escape")
}
if (want("qr-ordering")) {
  await open(page, "/outlets", 2500)
  await page.getByRole("cell", { name: "The Terrace Restaurant" }).first().click()
  await page.waitForTimeout(1500)
  let sheetQr = await api(ctx, "kamra.guest_ordering.guest_ordering_sheet", { outlet: TERRACE })
  const card = page.getByText("Guest QR ordering", { exact: true }).first().locator("xpath=ancestor::div[contains(@class,'border-t')][1]")
  if (!sheetQr.enabled) {
    await card.locator("button").first().click()
    await page.waitForTimeout(1500)
    sheetQr = await api(ctx, "kamra.guest_ordering.guest_ordering_sheet", { outlet: TERRACE })
  }
  await card.scrollIntoViewIfNeeded()
  // ponytail: show a hotel's address, not this dev server's, in the link text
  await card.locator("a").first().evaluate((a) => { a.textContent = a.textContent.replace(/^https?:\/\/[^/]+/, "https://hotel.example.com") })
  await shot(page, "fnb/outlet-qr-ordering", { clip: await around(card, 8) })
  await page.keyboard.press("Escape")
  // the guest's page at table T4, with two dishes picked
  const code = sheetQr.url.split("/order/")[1]
  const phone = await session({ viewport: PHONE })
  const p = await phone.newPage()
  await open(p, `/order/${code}?table=T4`, 3000)
  for (const dish of ["Masala Dosa", "Paneer Tikka"]) await p.getByRole("button", { name: `Add ${dish}` }).click()
  await p.waitForTimeout(600)
  await p.evaluate(() => window.scrollTo(0, 0))
  const send = await p.getByRole("button", { name: /^Send order/ }).boundingBox()
  await shot(p, "fnb/guest-order-page", { fullPage: true, clip: { x: 0, y: 0, width: 390, height: send.y + send.height + 32 } })
  await phone.close()
  // a QR order waiting in the POS
  const waiting = (await api(ctx, "kamra.pos.open_orders", { outlet: TERRACE })).find((o) => o.source === "QR")
  if (!waiting)
    await api(ctx, "kamra.guest_ordering.place_guest_order", { code, table: "T4",
      items: JSON.stringify([{ menu_item: await menuItem("Masala Dosa"), qty: 2 }, { menu_item: await menuItem("Gulab Jamun"), qty: 2 }]) })
  await open(page, "/pos", 2500)
  await pickOutlet(page, "The Terrace Restaurant")
  await page.getByText("Table T4", { exact: false }).first().click()
  await page.waitForTimeout(1800)
  await page.getByRole("button", { name: "Back to till" }).click().catch(() => {})
  await page.waitForTimeout(1500)
  const acc = page.getByRole("button", { name: "Accept and send" })
  await acc.waitFor({ timeout: 10000 })
  // the bill panel on the right of the till, with the QR note on top
  const b = await acc.boundingBox()
  await shot(page, "fnb/pos-qr-accept", { clip: { x: 852, y: b.y - 214, width: 588, height: 400 } })
}

// --- 14. Cleaning checklists, and the checklist on a phone card -------------
if (want("checklists")) {
  const STEPS = "Strip the beds and remake with fresh linen\nClean and disinfect the bathroom\nRestock toiletries and minibar\nVacuum and mop the floor\nCheck the AC, TV and lights"
  if (!(await L("Cleaning Checklist", ["name"], { property: PROPERTY, task_type: "Checkout Clean" })).length) {
    await api(ctx, "frappe.client.insert", { doc: { doctype: "Cleaning Checklist", property: PROPERTY, task_type: "Checkout Clean", items: STEPS } })
    await api(ctx, "frappe.client.insert", { doc: { doctype: "Cleaning Checklist", property: PROPERTY, task_type: "Checkout Clean", room_type: `${PROPERTY}-STE`,
      items: STEPS + "\nSet the welcome fruit platter" } })
    await api(ctx, "frappe.client.insert", { doc: { doctype: "Cleaning Checklist", property: PROPERTY, task_type: "Stayover Clean",
      items: "Make the beds\nReplace used towels\nEmpty the bins\nTop up water bottles" } })
  }
  await open(page, "/cleaning-checklists", 2500)
  // the list (a record's own title is its hashed name, so the form makes a poor picture)
  await shot(page, "housekeeping/cleaning-checklists", { clip: { x: 236, y: 75, width: 1192, height: 330 } })
  // a checkout clean of room 205 on the phone, two steps ticked
  let [t] = await L("Housekeeping Task", ["name"], { property: PROPERTY, room: room("205"), status: ["in", ["Pending", "In Progress"]] })
  if (!t) {
    await api(ctx, "kamra.api.set_housekeeping_status", { room: room("205"), status: "Dirty" })
    t = await api(ctx, "frappe.client.insert", { doc: { doctype: "Housekeeping Task", property: PROPERTY, room: room("205"), task_type: "Checkout Clean", priority: "High", status: "Pending" } })
    await api(ctx, "kamra.api.hk_assign_task", { task: t.name, user: process.env.KAMRA_DOCS_USER })
    await api(ctx, "kamra.api.hk_accept_task", { task: t.name })
    const steps = STEPS.split("\n")
    for (const step of steps.slice(0, 2)) await api(ctx, "kamra.housekeeping.hk_tick_checklist", { task: t.name, step })
  }
  const phone = await session({ viewport: PHONE })
  const p = await phone.newPage()
  await open(p, "/hk", 2500)
  const c = p.locator("li").filter({ has: p.getByText("205", { exact: true }) }).first()
  await c.scrollIntoViewIfNeeded()
  await shot(p, "housekeeping/hk-checklist", { locator: c })
  await phone.close()
}

// --- 5. Tax exempt: the control on a guest, and an exempt folio ---------------
if (want("tax-exempt")) {
  const g = (await L("Guest", ["name"], { full_name: "Sneha Iyer" }))[0]?.name
    || (await L("Guest", ["name"], { first_name: "Sneha" }))[0]?.name
  await open(page, `/guests/${encodeURIComponent(g)}`, 3000)
  await page.getByRole("button", { name: "Mark tax exempt" }).click()
  await page.getByPlaceholder("Reason (required)").fill("SEZ unit - LUT ARN AD290000000001")
  await page.waitForTimeout(300)
  // the Profile actions card, down to the open form (a tall viewport, so nothing scrolls)
  await page.setViewportSize({ width: 1440, height: 2200 })
  await page.waitForTimeout(400)
  const head = await page.getByText("Profile actions", { exact: true }).boundingBox()
  const btn = await page.getByRole("button", { name: "Cancel" }).boundingBox()
  await shot(page, "billing/tax-exempt-mark", { clip: { x: head.x - 21, y: head.y - 22, width: 380, height: btn.y + btn.height + 24 - head.y + 22 } })
  await page.setViewportSize({ width: 1440, height: 900 })
  // the stay itself: exempt folio, every line at 0%
  const sneha = await folioOf("Sneha Iyer")
  const [f] = await L("Folio", ["reservation", "tax_exempt"], { name: sneha })
  if (!f.tax_exempt) {
    for (const [charge_type, description, amount, gst_rate] of [
      ["Food & Beverage", "Dinner - Terrace restaurant", 1600, 5], ["Laundry", "Laundry - 3 shirts", 450, 18]])
      await api(ctx, "kamra.api.add_folio_charge", { folio: sneha, charge_type, description, amount, gst_rate })
    await api(ctx, "kamra.api.set_tax_exempt", { doctype: "Reservation", name: f.reservation, exempt: 1, reason: "Diplomatic mission - exemption cert. MEA/2026/0412" })
  }
  await open(page, `/billing/${sneha}`, 3000)
  await shot(page, "billing/tax-exempt-folio", { fullPage: true, clip: { x: 236, y: 175, width: 1192, height: 940 } })
}

// --- 12. Folio notes / documents / audit; add-on picker with a credit ---------
if (want("folio-tabs")) {
  const tabs = await api(ctx, "kamra.folio_tabs.folio_tabs", { folio: priya })
  if (!(tabs.notes || []).length)
    await api(ctx, "kamra.folio_tabs.add_folio_note", { folio: priya, note: "Company pays room only - spa and bar to the guest." })
  await open(page, `/billing/${priya}`, 3000)
  const c = page.getByText("Folio notes and history", { exact: true })
  await c.scrollIntoViewIfNeeded()
  await page.getByRole("tab", { name: "Audit" }).click()
  await page.waitForTimeout(1200)
  await shot(page, "billing/folio-audit", { locator: card(c) })
  await page.getByRole("tab", { name: "Notes" }).click()
  await page.waitForTimeout(800)
  await shot(page, "billing/folio-notes", { locator: card(c) })
}
if (want("addon-credit")) {
  const name = `${PROPERTY}-Gift voucher`
  if (!(await L("Experience", ["name"], { name })).length)
    await api(ctx, "frappe.client.insert", { doc: {
      doctype: "Experience", property: PROPERTY, experience_name: "Gift voucher", price: 1000, posts_as: "Credit",
    } })
  await open(page, `/billing/${priya}`, 3000)
  const sel = page.getByLabel("Add-on", { exact: true })
  await sel.scrollIntoViewIfNeeded()
  await sel.selectOption(name)
  await page.waitForTimeout(400)
  const block = sel.locator("xpath=ancestor::div[contains(@class,'border-t')][1]")
  await shot(page, "billing/addon-credit", { clip: await around(block, 14) })
}

await done()
