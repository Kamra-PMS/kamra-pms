#!/usr/bin/env node
/** Local synthetic UI checks. No login, live backend, portal or guest data. */
import assert from "node:assert/strict"
import fs from "node:fs"
import os from "node:os"
import path from "node:path"
import { fileURLToPath } from "node:url"
import { createServer } from "vite"
import tailwindcss from "@tailwindcss/vite"
import { chromium } from "playwright"

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const output = path.join(os.tmpdir(), "travigo-rr4-ui-evidence")
fs.mkdirSync(output, { recursive: true })
const fixture = `
import React from "react"
import { createRoot } from "react-dom/client"
import RR4Register from "/src/screens/RR4Register.tsx"
import { setCurrentProperty } from "/src/lib/api"
import "/src/index.css"
localStorage.setItem("kamra-lang", "th")
setCurrentProperty("SYNTHETIC HOTEL · โรงแรมตัวอย่าง")
const base = { property: "SYNTHETIC HOTEL · โรงแรมตัวอย่าง", reservation: "SYNTHETIC-STAY", source_key: "primary", registration_id: "SYNTHETIC-UUID", revision: 1, full_name: "ตัวอย่าง ผู้พักหนึ่ง", identity_type: "Passport", identity_number: "••••0001", nationality: "Thai", room: "101", check_in: "2026-11-26T10:00:00+07:00", current_address: "SYNTHETIC ADDRESS ONLY", current_country: "Thailand", occupation: "SYNTHETIC OCCUPATION", arrived_from: "SYNTHETIC ORIGIN", arrived_from_country: "Thailand", departing_to: "SYNTHETIC DESTINATION", departing_to_country: "Thailand", completion_due_at: "2026-11-27T10:00:00+07:00", completion_overdue: false, state: "draft", errors: [] }
let rows = [
  {...base, name: "SYNTHETIC-READY"},
  {...base, name: "SYNTHETIC-MISSING", full_name: "ตัวอย่าง รอเติมข้อมูล", room: "102", errors: [{field:"nationality",code:"required",message:"กรุณาระบุสัญชาติจากข้อมูลผู้พัก"}], completion_overdue:true},
  {...base, name: "SYNTHETIC-ACCEPTED", full_name: "ตัวอย่าง รับแล้ว", room: "103", state:"accepted"},
  {...base, name: "SYNTHETIC-REJECTED", full_name: "ตัวอย่าง ต้องแก้ไข", room: "104", state:"rejected"},
  {...base, name: "SYNTHETIC-PENDING-A", full_name: "ตัวอย่าง รอผลหนึ่ง", room: "105", state:"exported"},
  {...base, name: "SYNTHETIC-PENDING-B", full_name: "ตัวอย่าง รอผลสอง", room: "106", state:"exported"},
]
let batches = [{name:"SYNTHETIC-EXPORTED-BATCH",status:"exported",revision:1,created_at:"2026-11-26T11:00:00+07:00",rows:rows.slice(-2).map(r=>({registration:r.name, revision:r.revision,full_name:r.full_name,room:r.room,check_in:r.check_in,outcome:"pending"}))}]
let manager = true
let schedule = {mode:"weekly",instruction:"ส่งสำเนาทะเบียนรายวันทุกสัปดาห์ หรือตามระยะที่นายทะเบียนแจ้ง",due_at:null,revision:0}
window.__rr4Synthetic = {exports:0,range:0,saves:0,results:[],schedule:null,setManager:(value)=>{manager=value}}
const api = {
 register: async(property,start_date,end_date)=>structuredClone({property,start_date,end_date,capabilities:{can_edit:true,can_manage:manager,can_configure_schedule:manager},export_gate:{allowed:false,reasons:["ยังไม่มีไฟล์เทมเพลตกรมที่ตรวจยืนยันรุ่น", "ยังไม่มีตารางรหัสกรมที่ตรงรุ่น"]},schedule,rows,batches,summary:{}}),
 registration:async(name)=>({...rows.find(r=>r.name===name),identity_number:"SYNTHETIC-PASSPORT-001"}),
 save:async(name,rev,values)=>{window.__rr4Synthetic.saves++;const row=rows.find(r=>r.name===name);if(row.revision!==rev)throw Error("revision conflict");Object.assign(row,values,{identity_number:"••••0001",revision:rev+1,errors:[]});return structuredClone(row)},
 sync:async()=>({created:0}),
 syncRange:async()=>{window.__rr4Synthetic.range++;return {reservations:2,created:0}},
 createBatch:async(property,start_date,end_date,selected)=>{if(selected.some(r=>r.state!=="draft"||r.errors.length))throw Error("invalid draft");const batch={name:"SYNTHETIC-DRAFT-BATCH",status:"draft",revision:1,created_at:"2026-11-26T12:00:00+07:00",rows:selected.map(r=>({registration:r.name,revision:r.revision,full_name:r.full_name,room:r.room,check_in:r.check_in,outcome:"pending"}))};batches=[batch,...batches.filter(b=>b.name!==batch.name)];return structuredClone(batch)},
 exportBatch:async()=>{window.__rr4Synthetic.exports++;throw Error("Official template is not verified")},
 recordResult:async(name,rev,outcomes,evidence)=>{if(!evidence)throw Error("Evidence review required");window.__rr4Synthetic.results=outcomes;const batch=batches.find(b=>b.name===name);if(batch.revision!==rev)throw Error("revision conflict");for(const result of outcomes){const row=rows.find(r=>r.name===result.registration);row.state=result.outcome;Object.assign(batch.rows.find(r=>r.registration===result.registration),result)}batch.status="partial";batch.revision++;return structuredClone(batch)},
 correction:async(name,rev)=>{const row=rows.find(r=>r.name===name);if(row.state!=="rejected"||row.revision!==rev)throw Error("Rejected revision required");Object.assign(row,{state:"draft",revision:rev+1});return structuredClone(row)},
 saveSchedule:async(property,rev,mode,instruction,due_at)=>{if(rev!==schedule.revision)throw Error("revision conflict");window.__rr4Synthetic.schedule={mode,instruction,due_at};schedule={mode,instruction,due_at,revision:rev+1};return schedule},
}
createRoot(document.getElementById("root")).render(React.createElement("main", {className:"mx-auto min-h-screen max-w-6xl bg-zinc-50 p-4 sm:p-6"}, React.createElement(RR4Register, {api})))
`
const virtualId = "\0rr4-synthetic-fixture.tsx"
const server = await createServer({
  root, configFile: false, envFile: false,
  plugins: [tailwindcss(), {
    name: "rr4-synthetic-fixture",
    resolveId(id) { if (id === "/__rr4_fixture.tsx") return virtualId },
    load(id) { if (id === virtualId) return fixture },
    configureServer(server) {
      server.middlewares.use("/__rr4_synthetic", (_request, response) => {
        response.setHeader("Content-Type", "text/html; charset=utf-8")
        response.end('<!doctype html><html lang="th"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>RR4 synthetic UI check</title><body><div id="root"></div><script type="module" src="/@vite/client"></script><script type="module" src="/__rr4_fixture.tsx"></script></body></html>')
      })
    },
  }],
  server: { host: "127.0.0.1", port: 0 },
})
let browser
const errors = []
const blocked = []
try {
  await server.listen()
  const address = server.httpServer.address()
  const baseUrl = `http://127.0.0.1:${address.port}`
  browser = await chromium.launch({ channel: process.env.RR4_BROWSER_CHANNEL || undefined, headless: true })
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, locale: "th-TH" })
  await context.route("**/*", async route => {
    const url = new URL(route.request().url())
    if (url.hostname !== "127.0.0.1" || url.pathname.startsWith("/api/")) {
      blocked.push(url.origin + url.pathname)
      return route.abort()
    }
    return route.continue()
  })
  const page = await context.newPage()
  page.on("pageerror", error => errors.push(error.message))
  await page.goto(baseUrl + "/__rr4_synthetic")
  await page.getByRole("heading", { name: "ทะเบียนผู้พัก ร.ร.4", exact: true }).waitFor()
  await page.getByText("สัญชาติ: กรุณาระบุข้อมูล", { exact: true }).waitFor()
  assert.equal(await page.getByRole("checkbox", { name: "เลือกผู้พัก ตัวอย่าง รับแล้ว", exact: true }).isDisabled(), true)
  await page.getByRole("checkbox", { name: "เลือกผู้พัก ตัวอย่าง ผู้พักหนึ่ง", exact: true }).check()
  await page.getByRole("button", { name: "ตรวจทาน (1)", exact: true }).click()
  await page.getByRole("heading", { name: "ตรวจทานรอบส่ง", exact: true }).waitFor()
  assert.equal(await page.locator("#rr4-batch-title").evaluate(element => element === document.activeElement), true, "Review heading receives keyboard focus")
  assert.equal(await page.getByRole("button", { name: "ส่งออก Excel สำหรับยื่นกรม", exact: true }).isDisabled(), true)
  await page.getByRole("checkbox", { name: /ฉันตรวจทานข้อมูลในรอบนี้แล้ว/ }).check()
  assert.equal(await page.getByRole("button", { name: "ส่งออก Excel สำหรับยื่นกรม", exact: true }).isDisabled(), true, "Manager review cannot bypass missing template")
  await page.screenshot({ path: path.join(output, "desktop-review.png"), fullPage: true })
  await page.getByRole("button", { name: "ปิดรอบส่ง", exact: true }).click()
  const readyCard = page.getByRole("article", { name: "ตัวอย่าง ผู้พักหนึ่ง", exact: true })
  await readyCard.getByRole("button", { name: "ตรวจและเติมข้อมูล", exact: true }).click()
  await page.getByRole("heading", { name: "ตรวจและเติมข้อมูลผู้พัก", exact: true }).waitFor()
  await page.getByLabel("อาชีพ", { exact: true }).fill("SYNTHETIC UPDATED OCCUPATION")
  await page.getByRole("button", { name: "บันทึกฉบับร่าง", exact: true }).click()
  await page.waitForFunction(() => window.__rr4Synthetic.saves === 1)
  await page.getByRole("button", { name: "ดึงผู้พักในช่วงนี้", exact: true }).click()
  await page.waitForFunction(() => window.__rr4Synthetic.range === 1)
  await page.waitForFunction(() => !document.querySelector('[aria-busy="true"]'))
  await page.getByRole("button", { name: "ตั้งค่ารอบส่ง", exact: true }).click()
  await page.getByLabel("รูปแบบรอบส่ง", { exact: true }).selectOption("registrar")
  await page.getByLabel("ข้อกำหนดหรือคำสั่งเรื่องรอบส่ง", { exact: true }).fill("SYNTHETIC registrar instructions only")
  await page.getByLabel(/กำหนดถัดไป เวลาไทย/).fill("2026-12-02T13:00")
  await page.getByRole("button", { name: "บันทึกรอบส่ง", exact: true }).click()
  await page.waitForFunction(() => window.__rr4Synthetic.schedule !== null)
  assert.equal(await page.evaluate(() => window.__rr4Synthetic.schedule.due_at), "2026-12-02T13:00:00+07:00")
  await page.getByRole("button", { name: /SYNTHETIC-EXPORTED-BATCH/ }).click()
  await page.getByLabel("ผลของ ตัวอย่าง รอผลหนึ่ง", { exact: true }).selectOption("accepted")
  await page.getByLabel("ผลของ ตัวอย่าง รอผลสอง", { exact: true }).selectOption("rejected")
  await page.getByLabel("เหตุผลที่ไม่รับ", { exact: true }).selectOption("missing_data")
  assert.equal(await page.getByRole("button", { name: "ยืนยันผลตามหลักฐาน", exact: true }).isDisabled(), true)
  await page.getByRole("checkbox", { name: "ฉันตรวจหลักฐานรับแบบและผลของทุกรายการแล้ว", exact: true }).check()
  await page.getByRole("button", { name: "ยืนยันผลตามหลักฐาน", exact: true }).click()
  await page.waitForFunction(() => window.__rr4Synthetic.results.length === 2)
  assert.equal(await page.getByRole("checkbox", { name: "เลือกผู้พัก ตัวอย่าง รอผลหนึ่ง", exact: true }).isDisabled(), true, "Accepted result cannot be selected again")
  const rejectedCard = page.getByRole("article", { name: "ตัวอย่าง รอผลสอง", exact: true })
  await rejectedCard.getByRole("button", { name: "สร้างฉบับแก้ไข", exact: true }).click()
  await page.waitForFunction(() => !document.querySelector('article[aria-label="ตัวอย่าง รอผลสอง"] input').disabled)
  await page.getByLabel("วันเข้าพัก ตั้งแต่", { exact: true }).focus()
  // Native date controls expose platform-specific day/month/year segments.
  // Walk their normal Tab sequence rather than assuming one segment per field.
  for (let index = 0; index < 8; index++) {
    await page.keyboard.press("Tab")
    if (await page.getByLabel("ถึงวันที่", { exact: true }).evaluate(element => element === document.activeElement)) break
  }
  assert.equal(await page.getByLabel("ถึงวันที่", { exact: true }).evaluate(element => element === document.activeElement), true, "Date filters support natural keyboard order")
  await page.evaluate(() => window.scrollTo(0, 0))
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth), false)
  await page.screenshot({ path: path.join(output, "desktop-register.png"), fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => window.scrollTo(0, 0))
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth), false, "Mobile has no horizontal page overflow")
  assert.ok((await page.getByLabel("วันเข้าพัก ตั้งแต่", { exact: true }).boundingBox()).width >= 140, "Mobile date inputs remain readable instead of shrinking around action buttons")
  await page.screenshot({ path: path.join(output, "mobile-register.png"), fullPage: true })
  await page.evaluate(() => window.__rr4Synthetic.setManager(false))
  await page.getByRole("button", { name: "โหลดใหม่", exact: true }).click()
  await page.waitForFunction(() => !document.querySelector('[aria-busy="true"]'))
  assert.equal(await page.getByRole("checkbox", { name: "เลือกผู้พัก ตัวอย่าง ผู้พักหนึ่ง", exact: true }).isDisabled(), true, "Staff cannot prepare a manager batch")
  assert.equal(await page.getByRole("button", { name: "เลือกที่พร้อมทั้งหมด", exact: true }).isDisabled(), true)
  assert.equal(await page.getByRole("button", { name: "ตั้งค่ารอบส่ง", exact: true }).count(), 0)
  assert.equal(await page.getByRole("article", { name: "ตัวอย่าง ผู้พักหนึ่ง", exact: true }).getByRole("button", { name: "ตรวจและเติมข้อมูล", exact: true }).isEnabled(), true, "Staff can still complete authorized draft data")
  assert.equal(await page.evaluate(() => window.__rr4Synthetic.exports), 0, "No export transport or portal request was made")
  assert.deepEqual(errors, [], "No browser runtime errors")
  assert.deepEqual(blocked, [], "No remote service or real backend was requested")
  console.log(`RR4 synthetic UI checks passed; screenshots: ${output}`)
} finally {
  await browser?.close()
  await server.close()
}
