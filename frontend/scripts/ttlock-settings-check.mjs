/** Actual TTLock Settings component in a local Chrome context; all APIs mocked. */
import assert from "node:assert/strict"
import fs from "node:fs/promises"
import { chromium } from "playwright"
import { createServer } from "vite"

const html = new URL("../.ttlock-check.html", import.meta.url)
const entry = new URL("../.ttlock-check.tsx", import.meta.url)
let server, browser
const property = "SYNTHETIC-HOTEL"
let saves = 0
const data = { company: "SYNTHETIC-TENANT", property, enabled: false, account_ref: "", service_user: "",
  token_expires_ms: "", mappings: [], site_enabled: false, guest_bridge_installed: false,
  credentials_configured: false, rooms: [{ name: "SYNTHETIC-HOTEL-101", room_number: "101" }], states: [] }
try {
  await fs.writeFile(html, '<html><body><div id="root"></div><script>localStorage.setItem("kamra_property","SYNTHETIC-HOTEL");localStorage.setItem("kamra_lang","en")</script><script type="module" src="/.ttlock-check.tsx"></script></body></html>')
  await fs.writeFile(entry, 'import React from "react"; import {createRoot} from "react-dom/client"; import TTLockPage from "./src/screens/settings/TTLockPage"; import "./src/index.css"; createRoot(document.getElementById("root")!).render(<main style={{maxWidth:900,margin:"24px auto",padding:16}}><TTLockPage/></main>);')
  server = await createServer({ server: { host: "127.0.0.1", port: 5198, strictPort: true } })
  await server.listen()
  browser = await chromium.launch({ channel: "chrome", headless: true })
  const page = await browser.newPage({ viewport: { width: 1280, height: 1000 } })
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url())
    if (url.origin !== "http://127.0.0.1:5198") return route.abort()
    if (!url.pathname.startsWith("/api/")) return route.continue()
    if (url.pathname.endsWith("get_settings")) return route.fulfill({ json: { message: data } })
    if (url.pathname.endsWith("save_settings")) {
      const body = route.request().postDataJSON()
      assert.equal(body.property, property)
      assert.equal(body.settings.enabled, 0)
      assert.equal(body.settings.client_id, undefined)
      assert.equal(body.settings.access_token, undefined)
      assert.equal(body.settings.mappings[0].room, data.rooms[0].name)
      assert.equal(body.settings.mappings[0].verified, false)
      Object.assign(data, body.settings)
      saves++
      return route.fulfill({ json: { message: { saved: true } } })
    }
    return route.fulfill({ json: { message: {} } })
  })
  await page.goto("http://127.0.0.1:5198/.ttlock-check.html")
  await page.getByText("Live provider calls are disabled on this server. Settings can be staged.").waitFor()
  await page.getByText("Verified guest identity and delivery are not configured. Guest PIN delivery is blocked.").waitFor()
  await page.getByLabel("Confirmed TTLock account reference (EU region)").fill("SYNTHETIC-OWNER")
  await page.getByRole("button", { name: "Add room mapping" }).click()
  await page.getByRole("combobox").selectOption(data.rooms[0].name)
  await page.getByLabel("TTLock lock ID").fill("900001")
  await page.getByRole("button", { name: "Save TTLock settings" }).click()
  await page.waitForFunction(() => document.querySelectorAll("select").length === 1)
  assert.equal(saves, 1)
  assert.equal(await page.getByLabel("Access token (write only)").inputValue(), "")
  await page.screenshot({ path: "ttlock-settings-desktop.png", fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: "ttlock-settings-mobile.png", fullPage: true })
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true)
  console.log("TTLock Settings UI: staged scoped mapping, blank secrets omitted, default-off gates and mobile layout passed (mock only).")
} finally {
  await browser?.close()
  await server?.close()
  await fs.rm(html, { force: true })
  await fs.rm(entry, { force: true })
}
