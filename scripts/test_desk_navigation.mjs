// Offline browser contracts for the v16.25.0 and moving version-16 Desk DOM.
// Source selectors: frappe/www/desk.html, ui/sidebar/sidebar.html,
// ui/sidebar/dock.js and desk/page/desktop/desktop.html at those refs.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
const require = createRequire(new URL("../frontend/package.json", import.meta.url));
const { chromium } = require("playwright");
const js = readFileSync(new URL("../kamra/public/js/desk_navigation.js", import.meta.url), "utf8");
const css = readFileSync(new URL("../kamra/public/css/desk_navigation.css", import.meta.url), "utf8");
const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE;
const browser = await chromium.launch({ headless: true, executablePath, args: ["--no-sandbox"] });
let checks = 0;
const policy = { mode: "setup", links: [
  { label: "TravigoPMS", url: "/" },
  { label: "PMS Company", url: "/desk/kamra/pms-company" },
  { label: "Property", url: "/desk/kamra/property" },
] };
function fixture({ current = false, unknown = false } = {}) {
  if (unknown) return '<main class="main-section"><aside id="unknown-native">Native future navigation</aside></main>';
  return `<div class="body-sidebar-container"><div class="body-sidebar">
    <div class="${current ? "standard-items-band" : "standard-items-sections"}"><button id="search">Search</button></div>
    <a class="sidebar-header">Build</a>
    <div class="body-sidebar-top"><div class="sidebar-items"><a id="native-build" href="/desk/build">Build</a><a href="/desk/doctype">DocType</a><a href="/desk/customize-form">Customize Form</a></div></div>
    <div class="body-sidebar-cards">Technical promotions</div>
    <div class="body-sidebar-bottom"><div class="promotional-banners">Promotions</div><a class="onboarding-sidebar">Getting started</a><button id="avatar">User menu</button></div>
  </div></div>
  ${current ? '<div id="desk-dock"><div class="dock-items"><a id="dock-build">Build</a></div><div class="dock-user"><button id="dock-avatar">User menu</button></div></div>' : ''}
  <main class="main-section"><header></header><div id="body">
    <div class="desktop-wrapper"><header class="desktop-navbar"><button id="desktop-search">Search</button><button class="desktop-edit">Edit</button></header>
      <div class="desktop-container"><div class="icons-container"><a id="build-icon">Build</a><a>Settings</a></div></div>
      <div class="edit-mode-buttons"><button>Save layout</button></div>
    </div>
    <article id="maintenance">Direct Build / DocType / Customize Form / Scripts / Property view</article>
  </div></main>`;
}
async function open(opts = {}, value = policy, route = ["desktop"]) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  await page.route("**/*", route => route.abort());
  await page.setContent(fixture(opts));
  await page.addStyleTag({ content: css });
  await page.evaluate(({ value, route }) => {
    window.testRoute = route;
    window.routeHandlers = [];
    window.routeCalls = 0;
    const boot = { user: { name: "setup@example.test", roles: ["System Manager"], can_read: ["PMS Company", "Property", "DocType"] },
      workspaces: { pages: [{ name: "Build", title: "Build" }] }, page_info: { "customize-form": {} },
      workspace_sidebar_item: { build: { items: [{ link_to: "DocType" }] } },
      module_sidebars: { Core: { items: [{ link_to: "DocType" }] } },
      desktop_icons: [{ label: "Build" }], dock: { frappe: [{ link_to: "Build" }] },
      kamra_desk_navigation: value };
    window.originalBoot = JSON.stringify(boot);
    window.frappe = { boot, get_route: () => window.testRoute,
      set_route: () => { window.routeCalls++; throw Error("Unexpected redirect"); },
      router: { on: (event, handler) => window.routeHandlers.push(handler) } };
  }, { value, route });
  await page.addScriptTag({ content: js });
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  return page;
}
async function visible(page, selector, expected) {
  assert.equal(await page.locator(selector).isVisible(), expected, selector); checks++;
}
try {
  for (const current of [false, true]) {
    const page = await open({ current });
    assert.equal(await page.locator("#kamra-desk-navigation").count(), 1); checks++;
    assert.deepEqual(await page.locator("#kamra-desk-navigation a").evaluateAll(nodes => nodes.map(n => [n.textContent, n.getAttribute("href")])), policy.links.map(l => [l.label, l.url])); checks++;
    await visible(page, "#native-build", false);
    await visible(page, "#build-icon", false);
    await visible(page, "#search", true);
    await visible(page, "#avatar", true);
    await visible(page, "#desktop-search", true);
    if (current) { await visible(page, "#dock-build", false); await visible(page, "#dock-avatar", true); }
    // Router/permissions remain untouched, including direct maintenance routes.
    for (const route of [["build"], ["List", "DocType"], ["customize-form"], ["List", "Client Script"], ["List", "Server Script"], ["List", "User Permission"], ["permission-manager"], ["Form", "Property", "Synthetic hotel"]]) {
      await page.evaluate(route => { window.testRoute = route; window.routeHandlers.forEach(fn => fn()); }, route);
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(resolve)));
      await visible(page, "#maintenance", true);
      assert.deepEqual(await page.evaluate(() => window.testRoute), route); checks++;
      assert.equal(await page.evaluate(() => window.routeCalls), 0); checks++;
      assert.equal(await page.locator('.desktop-wrapper[data-kamra-desk-compact="desktop"]').count(), 0); checks++;
    }
    assert.equal(await page.evaluate(() => JSON.stringify(window.frappe.boot) === window.originalBoot), true); checks++;
    // A theme may reuse a recognized container with unknown menu markup.
    // Remove stale markers so the replacement native menus remain usable.
    await page.evaluate(() => {
      document.querySelector(".body-sidebar-top").innerHTML = '<a id="unknown-build">Native unknown menu</a>';
      const user = document.querySelector("#desk-dock .dock-user");
      if (user) user.className = "custom-dock-user";
    });
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    assert.equal(await page.locator('.body-sidebar-container[data-kamra-desk-compact]').count(), 0); checks++;
    await visible(page, "#unknown-build", true);
    await visible(page, "#search", true);
    await visible(page, "#avatar", true);
    if (current) {
      assert.equal(await page.locator('#desk-dock[data-kamra-desk-compact]').count(), 0); checks++;
      await visible(page, "#dock-build", true);
      await page.evaluate(() => { document.querySelector("#desk-dock .custom-dock-user").className = "dock-user"; });
    }
    // Dynamic re-renders retain one panel and filter replacement menu DOM.
    await page.evaluate(() => {
      document.querySelector(".body-sidebar-top").innerHTML = '<div class="sidebar-items"><a id="replacement-build">Build</a></div>';
      document.querySelector("#body").append(document.createElement("div"));
    });
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    assert.equal(await page.locator("#kamra-desk-navigation").count(), 1); checks++;
    await visible(page, "#replacement-build", false);
    if (current) await visible(page, "#dock-build", false);
    await page.setViewportSize({ width: 375, height: 812 });
    await visible(page, "#kamra-desk-navigation", true);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true); checks++;
    // Runtime rollback removes presentation markers and replacement panel.
    await page.evaluate(() => { delete window.frappe.boot.kamra_desk_navigation; window.routeHandlers.forEach(fn => fn()); });
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(resolve)));
    assert.equal(await page.locator("#kamra-desk-navigation").count(), 0); checks++;
    await visible(page, "#replacement-build", true);
    await page.close();
  }
  for (const value of [null, { mode: "technical", links: policy.links }, { mode: "setup", links: [] }, { mode: "product", links: [{ label: "Unsafe", url: "//external.test" }] }]) {
    const page = await open({}, value);
    assert.equal(await page.locator("#kamra-desk-navigation").count(), 0); checks++;
    assert.equal(await page.locator("[data-kamra-desk-compact]").count(), 0); checks++;
    await visible(page, "#native-build", true);
    await visible(page, "#build-icon", true);
    await page.close();
  }
  const unknown = await open({ unknown: true });
  await visible(unknown, "#unknown-native", true);
  assert.equal(await unknown.locator("[data-kamra-desk-compact]").count(), 0); checks++;
  await unknown.close();
  const hostile = await open({}, { mode: "product", links: [
    { label: '<img src=x onerror="window.injected=true">', url: "/" },
    { label: "Outside", url: "https://external.test" },
    { label: "Control URL", url: "/\t/external.test" },
    { label: "Backslash URL", url: "/\\external.test" },
  ] });
  assert.equal(await hostile.locator("#kamra-desk-navigation a").count(), 1); checks++;
  assert.equal(await hostile.locator("#kamra-desk-navigation img").count(), 0); checks++;
  assert.equal(await hostile.locator("#kamra-desk-navigation a").textContent(), '<img src=x onerror="window.injected=true">'); checks++;
  assert.equal(await hostile.evaluate(() => window.injected), undefined); checks++;
  await hostile.close();
  console.log(`Desk navigation: ${checks} offline browser assertions passed (v16.25/current DOM, mobile, direct routes, rollback).`);
} finally {
  await browser.close();
}
